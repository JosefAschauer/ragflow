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
"""Invariant 315 (RC-464): ``QdrantConnection.search`` raises when its collection existence check fails.

Through the swallowing ``index_exist`` a failed check read as "no collection", so an outage returned an empty result,
and scan-then-delete callers acted on it. A missing collection is still ``False`` and still yields an empty result.
Real ``QdrantConnection`` on the fake client of ``test_qdrant_conn.py``; retry sleeps patched out.

Cells: P1 the check fails on both attempts; P2 page 1 succeeds and the next page's check fails; P3 a missing collection
(control); P4 multi-index, one missing (control); P5 multi-index, one check fails while a healthy collection has hits;
P6 the lexical missing-collection error is unchanged; P7 ``index_exist`` still swallows; P8 the second attempt recovers.
"""

import importlib.util
from pathlib import Path

import pytest

from common.doc_store.doc_store_base import OrderByExpr

_HERE = Path(__file__).resolve().parent
_SPEC = importlib.util.spec_from_file_location("_inv315_qdrant_loader", _HERE / "test_qdrant_conn.py")
_LOADER = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_LOADER)

KB = "kb-1"
HEALTHY = "ragflow_healthy"
DOWN = "ragflow_down"


class StoreDown(Exception):
    pass


def _conn(monkeypatch, collections=(HEALTHY,), docs=2):
    module = _LOADER._load_qdrant_module(monkeypatch)
    monkeypatch.setattr(module.time, "sleep", lambda *_a: None)
    conn = module.QdrantConnection()
    for name in collections:
        conn.create_idx(name, KB, 3)
        assert conn.insert([_LOADER._make_doc(f"{name}-d{i}", [1.0, 0.0, 0.0], title_tks="t") for i in range(docs)], name, KB) == []
    return module, conn


def _fail_checks(monkeypatch, conn, failing, attempts=None):
    """``collection_exists`` raises for names in ``failing``: always, or only ``attempts`` times when given."""
    real = conn.client.collection_exists
    remaining = [attempts]

    def collection_exists(collection_name):
        if collection_name in failing and (remaining[0] is None or remaining[0] > 0):
            if remaining[0] is not None:
                remaining[0] -= 1
            raise StoreDown(f"{collection_name} unreachable")
        return real(collection_name=collection_name)

    monkeypatch.setattr(conn.client, "collection_exists", collection_exists)


def _search(conn, index_names, offset=0, limit=10, match_expressions=()):
    return conn.search(["title_tks"], [], {}, list(match_expressions), OrderByExpr(), offset, limit, index_names, [KB])


def test_p1_inv315_a_failed_check_raises(monkeypatch):
    _, conn = _conn(monkeypatch)
    _fail_checks(monkeypatch, conn, {HEALTHY})
    with pytest.raises(StoreDown):
        _search(conn, HEALTHY)


def test_p2_inv315_a_later_page_whose_check_fails_raises(monkeypatch):
    _, conn = _conn(monkeypatch, docs=2)
    first = _search(conn, HEALTHY, offset=0, limit=1)
    assert len(conn.get_doc_ids(first)) == 1
    _fail_checks(monkeypatch, conn, {HEALTHY})
    with pytest.raises(StoreDown):
        _search(conn, HEALTHY, offset=1, limit=1)


def test_p3_inv315_a_missing_collection_is_still_empty(monkeypatch):
    _, conn = _conn(monkeypatch)
    result = _search(conn, "ragflow_never_created")
    assert conn.get_doc_ids(result) == [] and conn.get_total(result) == 0


def test_p4_inv315_a_missing_collection_beside_a_healthy_one_is_skipped(monkeypatch):
    _, conn = _conn(monkeypatch)
    result = _search(conn, [HEALTHY, "ragflow_never_created"])
    assert sorted(conn.get_doc_ids(result)) == [f"{HEALTHY}-d0", f"{HEALTHY}-d1"]


def test_p5_inv315_one_failed_check_beside_a_healthy_collection_raises(monkeypatch):
    _, conn = _conn(monkeypatch, collections=(HEALTHY, DOWN))
    _fail_checks(monkeypatch, conn, {DOWN})
    with pytest.raises(StoreDown):
        _search(conn, [HEALTHY, DOWN])


def test_p6_inv315_lexical_search_still_requires_every_collection(monkeypatch):
    module, conn = _conn(monkeypatch)
    lexical = module.MatchSparseExpr(module.TEXT_LEXICAL_VECTOR_NAME, {"indices": [1], "values": [1.0]}, "ip", 10)
    with pytest.raises(RuntimeError, match="Text lexical search requires every requested collection"):
        _search(conn, [HEALTHY, "ragflow_never_created"], match_expressions=[lexical])


def test_p7_inv315_index_exist_still_swallows(monkeypatch):
    _, conn = _conn(monkeypatch)
    _fail_checks(monkeypatch, conn, {HEALTHY})
    assert conn.index_exist(HEALTHY, KB) is False


def test_p8_inv315_a_check_that_recovers_on_retry_searches(monkeypatch):
    _, conn = _conn(monkeypatch)
    _fail_checks(monkeypatch, conn, {HEALTHY}, attempts=1)
    result = _search(conn, HEALTHY)
    assert sorted(conn.get_doc_ids(result)) == [f"{HEALTHY}-d0", f"{HEALTHY}-d1"]
