#
#  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
#  Unless required by applicable law or agreed to in writing, software
#  distributed under the License is distributed on an "AS IS" BASIS,
#  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.
#
"""Doc-store deletes never widen on an empty list, and ES-family/OB deletes report failures.

Invariant 225 (register RC-53): a delete condition whose top-level value is an empty
collection matches nothing on every engine, as on Qdrant. ES/OpenSearch dropped an
empty ``id`` list and OB/SereneDB/Infinity/memory GaussDB skipped any empty value, so
the delete fell back to the other keys or only the dataset scope. Memory ES turned an
empty ``id`` list into match_all over the tenant's message index.

Invariant 226 (register RC-54): ES, OpenSearch, memory ES and OB raise when a delete
fails (not_found still answers 0), and a 200 delete_by_query answer that reports
``timed_out`` or ``failures`` counts as failed.

The adapters are built with ``object.__new__`` on the class behind ``@singleton``; the
store clients are recording fakes, so a short-circuit is proven by "no store call".
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

import common.settings  # noqa: F401  (loads the adapter modules in a non-circular order)
from common.doc_store.doc_store_base import DocStoreConnection, PartialDeleteError
import common.doc_store.infinity_conn_base as infinity_base
import memory.utils.es_conn as memory_es_mod
import memory.utils.gaussdb_conn as memory_gauss_mod
import memory.utils.infinity_conn as memory_inf_mod
import memory.utils.ob_conn as memory_ob_mod
import rag.utils.es_conn as es_mod
import rag.utils.gaussdb_conn as gauss_mod
import rag.utils.infinity_conn as inf_mod
import rag.utils.ob_conn as ob_mod
import rag.utils.opensearch_conn as os_mod
import rag.utils.serenedb_conn as serene_mod
from elastic_transport import ApiResponseMeta, ConnectionTimeout, HttpHeaders, NodeConfig, ObjectApiResponse


def _cls(candidate):
    """``@singleton`` wraps a class in a closure; return the class itself."""
    if isinstance(candidate, type):
        return candidate
    for cell in getattr(candidate, "__closure__", None) or ():
        if isinstance(cell.cell_contents, type):
            return cell.cell_contents
    raise RuntimeError(f"no class behind {candidate!r}")


def _bare(candidate):
    conn = object.__new__(_cls(candidate))
    conn.logger = MagicMock()
    return conn


def _es_like(candidate, attr):
    conn = _bare(candidate)
    client = MagicMock()
    client.delete_by_query.return_value = {"deleted": 1}
    setattr(conn, attr, client)
    conn._connect = MagicMock()
    return conn, client.delete_by_query


def _ob(candidate):
    conn = _bare(candidate)
    conn._check_table_exists_cached = MagicMock(return_value=True)
    conn.client = MagicMock()
    conn.client.get.return_value.fetchall.return_value = [("x",)]
    return conn, conn.client.get


def _serene():
    conn = _bare(serene_mod.SereneDBConnection)
    conn.index_exist = MagicMock(return_value=True)
    conn._run = MagicMock(return_value=([(1,)], None))
    return conn, conn._run


def _infinity(candidate):
    conn = _bare(candidate)
    conn.connPool = MagicMock()
    conn.dbName = "db"
    # The store is reached through the pool; stop there once it has been reached.
    conn.connPool.get_conn.side_effect = RuntimeError("store reached")
    return conn, conn.connPool.get_conn


def _gauss():
    conn = _bare(gauss_mod.GaussDBConnection)
    conn.ddl = MagicMock()
    conn.ddl.qualified_name.side_effect = lambda name: name
    conn._build_where_clause = MagicMock(return_value=("id = %s", ["x"]))
    conn._execute_write = MagicMock(return_value=1)
    return conn, conn._execute_write


def _memory_gauss():
    conn = _bare(memory_gauss_mod.GaussDBMemoryConnection)
    conn.physical_table = MagicMock(side_effect=lambda name: name)
    conn._table_exists = MagicMock(return_value=True)
    conn.ddl = MagicMock()
    conn.ddl.qualified_name.side_effect = lambda name: name
    conn._build_where_clause = MagicMock(return_value=("id = %s", ["x"]))
    conn._execute_write = MagicMock(return_value=1)
    return conn, conn._execute_write


ADAPTERS = {
    "es": lambda: _es_like(es_mod.ESConnection, "es"),
    "opensearch": lambda: _es_like(os_mod.OSConnection, "os"),
    "memory_es": lambda: _es_like(memory_es_mod.ESConnection, "es"),
    "ob": lambda: _ob(ob_mod.OBConnection),
    "memory_ob": lambda: _ob(memory_ob_mod.OBConnection),
    "serenedb": _serene,
    "infinity": lambda: _infinity(inf_mod.InfinityConnection),
    "memory_infinity": lambda: _infinity(memory_inf_mod.InfinityConnection),
    "gaussdb": _gauss,
    "memory_gaussdb": _memory_gauss,
}


def _call_delete(conn, condition):
    try:
        return conn.delete(condition, "ragflow_tenant", "kb1")
    except RuntimeError as exc:
        if str(exc) == "store reached":
            return "store reached"
        raise


# --- invariant 225: the shared rule -------------------------------------------------


@pytest.mark.parametrize("empty", [[], (), set()], ids=["list", "tuple", "set"])
def test_empty_collection_matches_nothing(empty):
    assert DocStoreConnection.delete_matches_nothing({"doc_id": "d", "id": empty}) is True


@pytest.mark.parametrize(
    "condition",
    [
        {"available_int": 0},
        {"doc_id": ""},
        {"id": "chunk-1"},
        {"id": ["chunk-1"]},
        {"must_not": {"id": []}, "doc_id": "d"},
        {"exists": "compile_kwd"},
        {},
    ],
    ids=["available_int_0", "empty_string", "scalar_id", "non_empty_list", "nested_must_not", "exists", "no_condition"],
)
def test_other_values_are_left_to_the_builders(condition):
    assert DocStoreConnection.delete_matches_nothing(condition) is False


# --- invariant 225: every adapter ---------------------------------------------------


@pytest.mark.parametrize("adapter", sorted(ADAPTERS))
@pytest.mark.parametrize(
    "condition",
    [{"id": []}, {"doc_id": []}, {"id": ["x"], "doc_id": []}, {"id": ("x",), "doc_id": set()}],
    ids=["empty_id", "empty_doc_id", "one_empty_of_two", "tuple_and_empty_set"],
)
def test_empty_list_delete_touches_no_store(adapter, condition):
    conn, store = ADAPTERS[adapter]()
    before = dict(condition)

    assert _call_delete(conn, condition) == 0
    assert not store.called
    assert condition == before  # the caller's dict is not stamped with a kb scope


@pytest.mark.parametrize("adapter", sorted(ADAPTERS))
def test_non_empty_delete_reaches_the_store(adapter):
    conn, store = ADAPTERS[adapter]()

    _call_delete(conn, {"id": ["x"]})

    assert store.called


# --- invariant 226: ES-family failures raise ---------------------------------------

ES_FAMILY = {
    "es": (lambda: _es_like(es_mod.ESConnection, "es"), es_mod),
    "opensearch": (lambda: _es_like(os_mod.OSConnection, "os"), os_mod),
    "memory_es": (lambda: _es_like(memory_es_mod.ESConnection, "es"), memory_es_mod),
}


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    for _, mod in ES_FAMILY.values():
        monkeypatch.setattr(mod.time, "sleep", lambda _seconds: None)


def _timeout(adapter):
    if adapter == "opensearch":
        return Exception("ConnectionTimeout caused by ReadTimeoutError: timeout")
    return ConnectionTimeout("read timed out")


@pytest.mark.parametrize("adapter", sorted(ES_FAMILY))
def test_es_family_generic_error_raises(adapter):
    conn, delete_by_query = ES_FAMILY[adapter][0]()
    delete_by_query.side_effect = Exception("search_phase_execution_exception")

    with pytest.raises(Exception, match="search_phase_execution_exception"):
        conn.delete({"doc_id": "d"}, "ragflow_tenant", "kb1")


@pytest.mark.parametrize("adapter", sorted(ES_FAMILY))
def test_es_family_timeout_on_every_attempt_raises(adapter):
    conn, delete_by_query = ES_FAMILY[adapter][0]()
    delete_by_query.side_effect = _timeout(adapter)

    # The timeout itself is raised (not a TypeError from raising a forgotten None).
    with pytest.raises(Exception, match="time") as exc_info:
        conn.delete({"doc_id": "d"}, "ragflow_tenant", "kb1")
    assert not isinstance(exc_info.value, TypeError)
    assert delete_by_query.call_count == es_mod.ATTEMPT_TIME


def _client_response(adapter, body):
    """The shape each client really returns: ObjectApiResponse for Elasticsearch, a dict for OpenSearch."""
    if adapter == "opensearch":
        return body
    meta = ApiResponseMeta(status=200, http_version="1.1", headers=HttpHeaders(), duration=0.0, node=NodeConfig("http", "localhost", 9200))
    return ObjectApiResponse(body=body, meta=meta)


@pytest.mark.parametrize("adapter", sorted(ES_FAMILY))
@pytest.mark.parametrize(
    "body",
    [
        {"deleted": 0, "timed_out": True, "failures": []},
        {"deleted": 3, "timed_out": False, "failures": [{"cause": "x"}]},
        {"deleted": 2, "timed_out": False, "failures": [{"cause": {"type": "index_not_found_exception"}}]},
    ],
    ids=["timed_out", "failures", "failure_text_says_not_found"],
)
def test_es_family_partial_response_raises_without_retry(adapter, body):
    conn, delete_by_query = ES_FAMILY[adapter][0]()
    delete_by_query.return_value = _client_response(adapter, body)

    with pytest.raises(PartialDeleteError, match="delete_by_query incomplete"):
        conn.delete({"doc_id": "d"}, "ragflow_tenant", "kb1")
    # A retry would answer only its own count and lose the partial attempt's deletions.
    assert delete_by_query.call_count == 1


@pytest.mark.parametrize("adapter", sorted(ES_FAMILY))
def test_es_family_complete_client_response_answers_the_count(adapter):
    conn, delete_by_query = ES_FAMILY[adapter][0]()
    delete_by_query.return_value = _client_response(adapter, {"deleted": 5, "timed_out": False, "failures": []})

    assert conn.delete({"doc_id": "d"}, "ragflow_tenant", "kb1") == 5


@pytest.mark.parametrize("adapter", sorted(ES_FAMILY))
def test_es_family_not_found_answers_zero(adapter):
    conn, delete_by_query = ES_FAMILY[adapter][0]()
    delete_by_query.side_effect = Exception("index_not_found_exception")

    assert conn.delete({"doc_id": "d"}, "ragflow_tenant", "kb1") == 0


@pytest.mark.parametrize("adapter", sorted(ES_FAMILY))
def test_es_family_timeout_then_success_answers_the_count(adapter):
    conn, delete_by_query = ES_FAMILY[adapter][0]()
    delete_by_query.side_effect = [_timeout(adapter), {"deleted": 4, "timed_out": False, "failures": []}]

    assert conn.delete({"doc_id": "d"}, "ragflow_tenant", "kb1") == 4


# --- invariant 226: OceanBase -------------------------------------------------------


@pytest.mark.parametrize("candidate", [ob_mod.OBConnection, memory_ob_mod.OBConnection], ids=["ob", "memory_ob"])
def test_ob_client_error_raises(candidate):
    conn, get = _ob(candidate)
    get.side_effect = RuntimeError("ob unavailable")

    with pytest.raises(RuntimeError, match="ob unavailable"):
        conn.delete({"doc_id": "d"}, "ragflow_tenant", "kb1")


def test_ob_no_matching_rows_answers_zero():
    conn, get = _ob(ob_mod.OBConnection)
    get.return_value.fetchall.return_value = []

    assert conn.delete({"doc_id": "d"}, "ragflow_tenant", "kb1") == 0
    assert not conn.client.delete.called


def test_infinity_base_is_the_memory_infinity_delete():
    """Memory Infinity reaches the guarded base delete (no override of its own)."""
    assert _cls(memory_inf_mod.InfinityConnection).delete is infinity_base.InfinityConnectionBase.delete
