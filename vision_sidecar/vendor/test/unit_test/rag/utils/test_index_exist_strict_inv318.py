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
"""Invariant 318 (C3-F5, unit U0): ``DocStoreConnection.index_exist_strict`` on every engine.

The strict probe answers True when the index is present and False only when the store reports it absent; any failed
check raises, so a guarded delete cannot read an unreachable store as "nothing to delete". ``index_exist`` keeps its
swallow (operator contract), and its own engine-specific cells stay pinned here.

Engines are stub-tested (runtime on non-Qdrant engines UNVERIFIED). Instances are built with ``object.__new__`` so no
store is contacted. Cells per engine: present → True, absent → False, error → raises; plus each engine's unchanged
``index_exist`` cells. The coverage pin asserts every concrete ``DocStoreConnection`` subclass overrides the base.
"""

import importlib.util
import inspect
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

import common.settings  # noqa: F401  (import order: the connector modules import settings, which imports them)
import common.doc_store.es_conn_base as es_base
import memory.utils.es_conn  # noqa: F401
import memory.utils.gaussdb_conn as mem_gauss_mod
import memory.utils.infinity_conn  # noqa: F401
import memory.utils.ob_conn  # noqa: F401
import rag.utils.es_conn  # noqa: F401
import rag.utils.gaussdb_conn  # noqa: F401
import rag.utils.infinity_conn  # noqa: F401
import rag.utils.ob_conn  # noqa: F401
import rag.utils.opensearch_conn as os_mod
import rag.utils.qdrant_conn  # noqa: F401
import rag.utils.serenedb_conn  # noqa: F401
from common.doc_store.doc_store_base import DocStoreConnection

import psycopg2.errors
from infinity.common import InfinityException
from infinity.errors import ErrorCode

_HERE = Path(__file__).resolve().parent
_SPEC = importlib.util.spec_from_file_location("_inv318_qdrant_loader", _HERE / "test_qdrant_conn.py")
_LOADER = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_LOADER)

KB = "kb-1"


class StoreDown(Exception):
    pass


def _subclasses(cls):
    for sub in cls.__subclasses__():
        yield sub
        yield from _subclasses(sub)


def _engine(qualname: str):
    """The engine class itself: several modules export a ``@singleton`` factory function under the class name."""
    matches = [c for c in _subclasses(DocStoreConnection) if f"{c.__module__}.{c.__name__}" == qualname]
    assert len(matches) == 1, qualname
    return matches[0]


ESConnection = _engine("rag.utils.es_conn.ESConnection")
MemoryESConnection = _engine("memory.utils.es_conn.ESConnection")
InfinityConnection = _engine("rag.utils.infinity_conn.InfinityConnection")
MemoryInfinityConnection = _engine("memory.utils.infinity_conn.InfinityConnection")
OBConnection = _engine("rag.utils.ob_conn.OBConnection")
MemoryOBConnection = _engine("memory.utils.ob_conn.OBConnection")
GaussDBConnection = _engine("rag.utils.gaussdb_conn.GaussDBConnection")
GaussDBMemoryConnection = _engine("memory.utils.gaussdb_conn.GaussDBMemoryConnection")
SereneDBConnection = _engine("rag.utils.serenedb_conn.SereneDBConnection")
OSConnection = _engine("rag.utils.opensearch_conn.OSConnection")


class _Log:
    def __init__(self):
        self.calls = []

    def exception(self, *args, **kwargs):
        self.calls.append(("exception", args))

    def warning(self, *args, **kwargs):
        self.calls.append(("warning", args))

    def info(self, *args, **kwargs):
        self.calls.append(("info", args))


# ---------------------------------------------------------------- coverage


def test_every_concrete_engine_overrides_index_exist_strict():
    base = DocStoreConnection.index_exist_strict
    # Engines only: test modules define their own DocStoreConnection doubles.
    engines = [
        c
        for c in _subclasses(DocStoreConnection)
        if not inspect.isabstract(c) and c.__module__.split(".")[0] in {"rag", "memory", "common"}
    ]
    names = {f"{c.__module__}.{c.__name__}" for c in engines}
    # The survey's engine list; a new engine joins this set and the strict-probe contract together.
    assert {
        "rag.utils.qdrant_conn.QdrantConnection",
        "rag.utils.es_conn.ESConnection",
        "memory.utils.es_conn.ESConnection",
        "rag.utils.opensearch_conn.OSConnection",
        "rag.utils.infinity_conn.InfinityConnection",
        "memory.utils.infinity_conn.InfinityConnection",
        "rag.utils.ob_conn.OBConnection",
        "memory.utils.ob_conn.OBConnection",
        "rag.utils.gaussdb_conn.GaussDBConnection",
        "memory.utils.gaussdb_conn.GaussDBMemoryConnection",
        "rag.utils.serenedb_conn.SereneDBConnection",
    } <= names
    missing = [n for c, n in ((c, f"{c.__module__}.{c.__name__}") for c in engines) if c.index_exist_strict is base]
    assert missing == []


def test_base_method_is_not_abstract_and_raises():
    assert "index_exist_strict" not in DocStoreConnection.__abstractmethods__

    class _Bare(DocStoreConnection):
        pass

    for name in DocStoreConnection.__abstractmethods__:
        setattr(_Bare, name, lambda self, *a, **k: None)
    _Bare.__abstractmethods__ = frozenset()
    with pytest.raises(NotImplementedError):
        _Bare().index_exist_strict("idx", KB)


# ---------------------------------------------------------------- Qdrant (prod)


def _qdrant(monkeypatch):
    module = _LOADER._load_qdrant_module(monkeypatch)
    monkeypatch.setattr(module.time, "sleep", lambda *_a: None)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_present", KB, 3)
    return conn


def test_qdrant_present_absent(monkeypatch):
    conn = _qdrant(monkeypatch)
    assert conn.index_exist_strict("ragflow_present", KB) is True
    assert conn.index_exist_strict("ragflow_absent", KB) is False


def test_qdrant_error_raises_and_index_exist_still_swallows(monkeypatch):
    conn = _qdrant(monkeypatch)
    attempts = []

    def down(*_a, **_k):
        attempts.append(1)
        raise StoreDown("unreachable")

    monkeypatch.setattr(conn.client, "collection_exists", down)
    with pytest.raises(StoreDown):
        conn.index_exist_strict("ragflow_present", KB)
    assert len(attempts) == 2  # the shared retry, unchanged
    assert conn.index_exist("ragflow_present", KB) is False


# ---------------------------------------------------------------- Elasticsearch (rag + memory)


def _es(monkeypatch, cls, outcomes):
    """``Index(...).exists()`` returns or raises the queued outcomes in order."""
    conn = object.__new__(cls)
    conn.es = object()
    conn.logger = _Log()
    conn.reconnects = 0

    def reconnect():
        conn.reconnects += 1

    conn._connect = reconnect
    queue = list(outcomes)
    calls = []

    class FakeIndex:
        def __init__(self, name, client):
            pass

        def exists(self):
            calls.append(1)
            item = queue.pop(0) if queue else outcomes[-1]
            if isinstance(item, BaseException):
                raise item
            return item

    monkeypatch.setattr(es_base, "Index", FakeIndex)
    conn.sleeps = []
    monkeypatch.setattr(es_base.time, "sleep", lambda *a: conn.sleeps.append(a))
    return conn, calls


def _head(status):
    """What elasticsearch 8 ``indices.exists`` really returns: a HeadApiResponse, falsy on 404 but not ``False``."""
    from elastic_transport import ApiResponseMeta, HeadApiResponse, HttpHeaders, NodeConfig

    meta = ApiResponseMeta(status=status, http_version="1.1", headers=HttpHeaders(), duration=0.0,
                           node=NodeConfig("http", "localhost", 9200))
    return HeadApiResponse(meta=meta)


@pytest.mark.parametrize("cls", [ESConnection, MemoryESConnection])
def test_es_present_absent(monkeypatch, cls):
    conn, _ = _es(monkeypatch, cls, [_head(200)])
    assert conn.index_exist_strict("idx", KB) is True
    conn, _ = _es(monkeypatch, cls, [_head(404)])
    assert conn.index_exist_strict("idx", KB) is False
    # index_exist unchanged: it still hands back the raw response object.
    conn, _ = _es(monkeypatch, cls, [_head(404)])
    raw = conn.index_exist("idx", KB)
    assert not isinstance(raw, bool) and not raw


@pytest.mark.parametrize("cls", [ESConnection, MemoryESConnection])
def test_es_timeouts_exhausted(monkeypatch, cls):
    timeout = es_base.ConnectionTimeout("timed out")
    conn, calls = _es(monkeypatch, cls, [timeout])
    with pytest.raises(RuntimeError) as info:
        conn.index_exist_strict("idx", KB)
    assert info.value.__cause__ is timeout
    strict_shape = (len(calls), conn.reconnects, len(conn.logger.calls), conn.sleeps)
    n = es_base.ATTEMPT_TIME
    assert strict_shape == (n, n, n, [(3,)] * n)

    # index_exist unchanged: the same retries, reconnects, sleeps and logs, then False.
    conn, calls = _es(monkeypatch, cls, [timeout])
    assert conn.index_exist("idx", KB) is False
    assert (len(calls), conn.reconnects, len(conn.logger.calls), conn.sleeps) == strict_shape


@pytest.mark.parametrize("cls", [ESConnection, MemoryESConnection])
def test_es_non_timeout_error(monkeypatch, cls):
    err = StoreDown("boom")
    conn, calls = _es(monkeypatch, cls, [err])
    with pytest.raises(RuntimeError) as info:
        conn.index_exist_strict("idx", KB)
    assert info.value.__cause__ is err
    assert (len(calls), conn.reconnects, len(conn.logger.calls), conn.sleeps) == (1, 0, 1, [])

    conn, calls = _es(monkeypatch, cls, [err])
    assert conn.index_exist("idx", KB) is False
    assert (len(calls), conn.reconnects, len(conn.logger.calls), conn.sleeps) == (1, 0, 1, [])


@pytest.mark.parametrize("cls", [ESConnection, MemoryESConnection])
def test_es_timeout_then_recovery(monkeypatch, cls):
    conn, calls = _es(monkeypatch, cls, [es_base.ConnectionTimeout("t"), True])
    assert conn.index_exist_strict("idx", KB) is True
    assert len(calls) == 2


# ---------------------------------------------------------------- OpenSearch


def _os(monkeypatch, outcomes):
    conn = object.__new__(OSConnection)
    conn.os = object()
    log = _Log()
    monkeypatch.setattr(os_mod, "logger", log)
    queue = list(outcomes)
    calls = []

    class FakeIndex:
        def __init__(self, name, client):
            pass

        def exists(self):
            calls.append(1)
            item = queue.pop(0) if queue else outcomes[-1]
            if isinstance(item, BaseException):
                raise item
            return item

    monkeypatch.setattr(os_mod, "Index", FakeIndex)
    return conn, calls, log


def test_opensearch_present_absent(monkeypatch):
    conn, _, _ = _os(monkeypatch, [True])
    assert conn.index_exist_strict("idx", KB) is True
    conn, _, _ = _os(monkeypatch, [False])
    assert conn.index_exist_strict("idx", KB) is False


@pytest.mark.parametrize(
    ("error", "attempts"),
    [(StoreDown("request Timeout"), os_mod.ATTEMPT_TIME), (StoreDown("boom"), 1)],
    ids=["timeout-retried", "other-error-once"],
)
def test_opensearch_errors(monkeypatch, error, attempts):
    conn, calls, log = _os(monkeypatch, [error])
    with pytest.raises(RuntimeError) as info:
        conn.index_exist_strict("idx", KB)
    assert info.value.__cause__ is error
    assert (len(calls), len(log.calls)) == (attempts, attempts)

    conn, calls, log = _os(monkeypatch, [error])
    assert conn.index_exist("idx", KB) is False
    assert (len(calls), len(log.calls)) == (attempts, attempts)


# ---------------------------------------------------------------- Infinity (rag + memory)


def _infinity(cls, get_table=None, get_conn_error=None):
    conn = object.__new__(cls)
    conn.dbName = "db"
    conn.logger = _Log()
    released = []
    tables = []

    class Db:
        def get_table(self, name):
            tables.append(name)
            if isinstance(get_table, BaseException):
                raise get_table
            return object()

    class Pool:
        def get_conn(self):
            if get_conn_error is not None:
                raise get_conn_error
            return SimpleNamespace(get_database=lambda _name: Db())

        def release_conn(self, c):
            released.append(c)

    conn.connPool = Pool()
    return conn, released, tables


@pytest.mark.parametrize("cls", [InfinityConnection, MemoryInfinityConnection])
def test_infinity_present_absent_error(cls):
    conn, released, tables = _infinity(cls)
    assert conn.index_exist_strict("ragflow_t", KB) is True
    assert tables == [f"ragflow_t_{KB}"] and len(released) == 1

    conn, released, _ = _infinity(cls, get_table=InfinityException(ErrorCode.TABLE_NOT_EXIST, "no table"))
    assert conn.index_exist_strict("ragflow_t", KB) is False
    assert len(released) == 1

    other = InfinityException(ErrorCode.TABLE_NOT_EXIST + 1, "other")
    conn, released, _ = _infinity(cls, get_table=other)
    with pytest.raises(InfinityException):
        conn.index_exist_strict("ragflow_t", KB)
    assert len(released) == 1

    plain = StoreDown("network")
    conn, released, _ = _infinity(cls, get_table=plain)
    with pytest.raises(StoreDown):
        conn.index_exist_strict("ragflow_t", KB)
    assert len(released) == 1


@pytest.mark.parametrize("cls", [InfinityConnection, MemoryInfinityConnection])
def test_infinity_meta_table_name_and_pool_error(cls):
    conn, _, tables = _infinity(cls)
    assert conn.index_exist_strict("ragflow_doc_meta_t", KB) is True
    assert tables == ["ragflow_doc_meta_t"]

    conn, released, _ = _infinity(cls, get_conn_error=StoreDown("pool"))
    with pytest.raises(StoreDown):
        conn.index_exist_strict("ragflow_t", KB)
    assert released == []


@pytest.mark.parametrize("cls", [InfinityConnection, MemoryInfinityConnection])
def test_infinity_index_exist_unchanged(cls):
    conn, released, _ = _infinity(cls, get_table=StoreDown("network"))
    assert conn.index_exist("ragflow_t", KB) is False
    assert [c[0] for c in conn.logger.calls] == ["warning"] and len(released) == 1

    conn, _, _ = _infinity(cls, get_conn_error=StoreDown("pool"))
    with pytest.raises(StoreDown):  # get_conn sits outside its try today
        conn.index_exist("ragflow_t", KB)


# ---------------------------------------------------------------- SereneDB


def _serene(run_error=None, known=()):
    conn = object.__new__(SereneDBConnection)
    conn._known_tables = set(known)
    conn._known_lock = threading.Lock()
    queries = []

    def run(sql, params=None, fetch=True):
        queries.append(sql)
        if run_error is not None:
            raise run_error
        return [], []

    conn._run = run
    return conn, queries


def test_serenedb_strict():
    conn, queries = _serene()
    assert conn.index_exist_strict("ragflow_t", KB) is True
    assert "ragflow_t" in conn._known_tables and len(queries) == 1

    conn, queries = _serene(known=("ragflow_t",))
    assert conn.index_exist_strict("ragflow_t", KB) is True
    assert queries == []  # positive cache kept

    conn, _ = _serene(run_error=psycopg2.errors.UndefinedTable("relation does not exist"))
    assert conn.index_exist_strict("ragflow_t", KB) is False
    assert conn._known_tables == set()

    conn, _ = _serene(run_error=psycopg2.OperationalError("server closed the connection"))
    with pytest.raises(psycopg2.OperationalError):
        conn.index_exist_strict("ragflow_t", KB)
    assert conn._known_tables == set()


def test_serenedb_index_exist_unchanged(monkeypatch):
    import rag.utils.serenedb_conn as sdb_mod

    log = _Log()
    monkeypatch.setattr(sdb_mod, "logger", log)
    conn, queries = _serene(known=("ragflow_t",))
    assert conn.index_exist("ragflow_t", KB) is True and queries == []
    conn, _ = _serene(run_error=psycopg2.OperationalError("down"))
    assert conn.index_exist("ragflow_t", KB) is False
    assert log.calls == []  # silent False, as today


# ---------------------------------------------------------------- GaussDB (rag + memory): delegate to index_exist


def test_gaussdb_strict_delegates():
    def make(result):
        conn = object.__new__(GaussDBConnection)
        conn.ddl = SimpleNamespace(validate_identifier=lambda _n: None)
        conn.schema = "public"

        def fetch_one(_sql, _params):
            if isinstance(result, BaseException):
                raise result
            return result

        conn._fetch_one = fetch_one
        return conn

    assert make((1,)).index_exist_strict("ragflow_t", KB) is True
    assert make(None).index_exist_strict("ragflow_t", KB) is False
    with pytest.raises(StoreDown):
        make(StoreDown("down")).index_exist_strict("ragflow_t", KB)


def test_gaussdb_strict_pool_unavailable():
    """The real ``_fetch_one`` path: a failed pool checkout raises through the strict probe."""
    conn = object.__new__(GaussDBConnection)
    conn.ddl = SimpleNamespace(validate_identifier=lambda _n: None)
    conn.schema = "public"

    def no_conn():
        raise StoreDown("pool exhausted")

    conn.pool = SimpleNamespace(get_conn=no_conn)
    with pytest.raises(StoreDown):
        conn.index_exist_strict("ragflow_t", KB)


def test_gaussdb_memory_strict_delegates():
    def make(exists):
        conn = object.__new__(GaussDBMemoryConnection)
        conn.physical_table = lambda name: f"p_{name}"
        conn.ddl = SimpleNamespace(REGULAR_INDEXES=[], index_name=lambda table, suffix: f"{table}_{suffix}")

        def table_exists(_t):
            if isinstance(exists, BaseException):
                raise exists
            return exists

        conn._table_exists = table_exists
        conn._column_names = lambda _t: list(mem_gauss_mod.BASE_COLUMNS)
        conn._index_names = lambda table: [f"{table}_tokenized_ugin"]
        return conn

    assert make(True).index_exist_strict("mem", KB) is True
    assert make(False).index_exist_strict("mem", KB) is False
    with pytest.raises(StoreDown):
        make(StoreDown("down")).index_exist_strict("mem", KB)


# ---------------------------------------------------------------- OceanBase (rag + memory): delegate to index_exist


@pytest.mark.parametrize("cls", [OBConnection, MemoryOBConnection])
def test_oceanbase_strict_delegates(cls):
    def make(exists):
        conn = object.__new__(cls)
        conn._table_exists_cache = set()
        conn._table_exists_cache_lock = threading.RLock()

        def check(_name):
            if isinstance(exists, BaseException):
                raise exists
            return exists

        conn.client = SimpleNamespace(check_table_exists=check)
        return conn

    assert make(True).index_exist_strict("ragflow_doc_meta_t", KB) is True
    assert make(False).index_exist_strict("ragflow_doc_meta_t", KB) is False
    with pytest.raises(StoreDown):
        make(StoreDown("down")).index_exist_strict("ragflow_doc_meta_t", KB)
    # The chunk-table path wraps the failure in its own Exception and still raises.
    assert make(False).index_exist_strict("ragflow_t", None) is False
    with pytest.raises(Exception, match="_check_table_exists_cached"):
        make(StoreDown("down")).index_exist_strict("ragflow_t", None)
