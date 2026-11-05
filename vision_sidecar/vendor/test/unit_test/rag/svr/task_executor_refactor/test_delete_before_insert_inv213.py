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
"""Invariant 213 (RC-12 data-loss slice): skill and wiki-draft rows are never deleted
before their replacement is stored, and every insert result is checked. Sites:
``dataset_skill_generator._persist_skill_rows`` (S*), ``wiki._wiki_persist_draft`` (W*).
``delete_skill`` (D*) is pinned in test/unit_test/api/apps/services/test_delete_skill_inv213.py."""

import asyncio
import logging

import pytest

from common import settings
from rag.advanced_rag.knowlege_compile import wiki
from rag.svr.task_executor_refactor import dataset_skill_generator as dsg


class FakeStore:
    """In-memory doc store with the adapters' answer shapes: insert answers an error list,
    delete answers a count, search/get_fields answer {id: row}."""

    def __init__(self, rows=()):
        self.rows = {r["id"]: dict(r) for r in rows}
        self.calls = []
        self.refuse = False  # insert answers an error list, writes nothing (Qdrant)
        self.insert_raises = False
        self.drop_silently = False  # insert answers [] but writes nothing (ES, every attempt timed out)
        self.delete_noop = False  # delete answers 0 and deletes nothing (ES swallowed error)
        self.delete_raises = False
        self.orders = []

    @staticmethod
    def _match(row, condition):
        for key, value in condition.items():
            values = value if isinstance(value, list) else [value]
            if row.get(key) not in values:
                return False
        return True

    def insert(self, rows, index, kb_id):
        self.calls.append(("insert", [r["id"] for r in rows]))
        if self.insert_raises:
            raise RuntimeError("store down")
        if self.refuse:
            return [f"{r['id']}:missing_dense_vector" for r in rows]
        if not self.drop_silently:
            for r in rows:
                self.rows[r["id"]] = dict(r)
        return []

    def delete(self, condition, index, kb_id):
        self.calls.append(("delete", dict(condition)))
        if self.delete_raises:
            raise RuntimeError("delete failed")
        if self.delete_noop:
            return 0
        if "id" in condition and not condition["id"]:
            raise AssertionError("delete with an empty id list deletes the whole KB on ES")
        hit = [i for i, r in self.rows.items() if self._match(r, condition)]
        for i in hit:
            del self.rows[i]
        return len(hit)

    def search(self, select_fields, highlight_fields, condition, match_expressions, order_by, offset, limit, index, kb_ids):
        self.orders.append(list(order_by.fields))
        hit = sorted((r for r in self.rows.values() if self._match(r, condition)), key=lambda r: (r.get("skill_kwd") or "", r["id"]))
        return hit[offset : offset + limit]

    def get_fields(self, res, fields):
        return {r["id"]: {f: r.get(f) for f in fields} for r in res}


@pytest.fixture
def store(monkeypatch):
    s = FakeStore()
    monkeypatch.setattr(settings, "docStoreConn", s, raising=False)

    async def _direct(fn, *a, **k):
        return fn(*a, **k)

    monkeypatch.setattr(dsg, "thread_pool_exec", _direct)
    monkeypatch.setattr(wiki, "thread_pool_exec", _direct)
    return s


def _skill(i, kind="skill"):
    return {"id": f"{kind}-{i}", "compile_kwd": kind, "skill_kwd": f"group-{i:02d}"}


def _old_tree(store):
    for row in [_skill(1), _skill(2), _skill(9), {"id": "all", "compile_kwd": "skill_all"}, {"id": "chunk-1", "doc_id": "d1"}]:
        store.rows[row["id"]] = row


def _run_persist(rows):
    seen = []
    ok = asyncio.run(dsg._persist_skill_rows(rows, "idx", "kb1", lambda prog, msg="": seen.append((prog, msg))))
    return ok, seen


NEW = [_skill(1), _skill(2), _skill(3), {"id": "all", "compile_kwd": "skill_all"}]


def test_s1_refused_insert_deletes_nothing(store):
    _old_tree(store)
    store.refuse = True
    ok, seen = _run_persist(NEW)
    assert not ok and seen[-1][0] == -1 and "refused 4 of 4" in seen[-1][1]
    assert not [c for c in store.calls if c[0] == "delete"]
    assert "skill-9" in store.rows


def test_s2_clean_insert_sweeps_only_the_stale_rows_in_scope(store):
    _old_tree(store)
    ok, seen = _run_persist(NEW)
    assert ok and seen == []
    deletes = [c[1] for c in store.calls if c[0] == "delete"]
    assert deletes == [{"id": ["skill-9"], "compile_kwd": ["skill", "skill_all"]}]
    assert set(store.rows) == {"skill-1", "skill-2", "skill-3", "all", "chunk-1"}


def test_s3_insert_raising_deletes_nothing(store):
    _old_tree(store)
    store.insert_raises = True
    ok, seen = _run_persist(NEW)
    assert not ok and seen[-1][0] == -1
    assert not [c for c in store.calls if c[0] == "delete"] and "skill-9" in store.rows


def test_s4_delete_answering_zero_is_a_failure(store):
    _old_tree(store)
    store.delete_noop = True
    ok, seen = _run_persist(NEW)
    assert not ok and seen[-1] == (-1, "skill: built, but 1 stale rows could not be removed")


def test_s5_no_stale_rows_no_delete_call(store):
    for row in NEW:
        store.rows[row["id"]] = dict(row)
    ok, _ = _run_persist(NEW)
    assert ok and not [c for c in store.calls if c[0] == "delete"]


def test_s6_insert_answering_empty_without_writing_deletes_nothing(store):
    _old_tree(store)
    store.drop_silently = True
    ok, seen = _run_persist(NEW)
    assert not ok and "1 new rows not found" in seen[-1][1]  # skill-3; the others predate the run
    assert not [c for c in store.calls if c[0] == "delete"] and "skill-9" in store.rows


def test_s7_listing_reads_every_page_with_an_explicit_sort(store, monkeypatch):
    monkeypatch.setattr(dsg, "_SKILL_LIST_PAGE", 2)
    _old_tree(store)
    for i in range(10, 15):
        store.rows[f"skill-{i}"] = _skill(i)
    ok, _ = _run_persist(NEW)
    assert ok
    assert set(store.rows) == {"skill-1", "skill-2", "skill-3", "all", "chunk-1"}  # stale rows on pages 2-5 too
    assert store.orders and all(order == [("skill_kwd", 0)] for order in store.orders)


def test_s8_delete_raising_is_a_failure(store):
    _old_tree(store)
    store.delete_raises = True
    ok, seen = _run_persist(NEW)
    assert not ok and "stale-row sweep failed" in seen[-1][1]


def _es_connection(bulk):
    """An ESConnection without a cluster (the class sits behind @singleton)."""
    from rag.utils import es_conn

    cls = next(c.cell_contents for c in es_conn.ESConnection.__closure__ if isinstance(c.cell_contents, type))
    conn = cls.__new__(cls)
    conn.es = type("_ES", (), {"bulk": staticmethod(bulk)})()
    conn.logger = logging.getLogger("test-es")
    conn._connect = lambda: None
    return conn


def test_es_insert_timing_out_on_every_attempt_answers_an_error(monkeypatch):
    # Code review finding 1: [] after exhausted retries passed the site's read-back whenever
    # every new id already existed, and the sweep then deleted rows the old tree still listed.
    from elastic_transport import ConnectionTimeout

    from rag.utils import es_conn

    monkeypatch.setattr(es_conn.time, "sleep", lambda _s: None)

    def _timeout(**_kw):
        raise ConnectionTimeout("timed out")

    errors = _es_connection(_timeout).insert([{"id": "a"}], "idx", "kb1")
    assert errors and "timed out" in errors[0]


def test_es_insert_timeout_then_success_answers_empty(monkeypatch):
    from elastic_transport import ConnectionTimeout

    from rag.utils import es_conn

    monkeypatch.setattr(es_conn.time, "sleep", lambda _s: None)
    calls = {"n": 0}

    def _bulk(**_kw):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ConnectionTimeout("timed out")
        return {"errors": False, "items": []}

    assert _es_connection(_bulk).insert([{"id": "a"}], "idx", "kb1") == []


def _draft():
    return {"slug": "page-a", "title": "Page A", "content_md": "body"}


def test_w1_refused_draft_keeps_the_previous_one_and_is_logged(store, caplog):
    row_id = wiki._wiki_draft_row_id("kb1", "page-a")
    store.rows[row_id] = {"id": row_id, "compile_kwd": wiki.WIKI_DRAFT_COMPILE_KWD, "wiki_slug_kwd": "page-a"}
    store.refuse = True
    with caplog.at_level(logging.ERROR):
        asyncio.run(wiki._wiki_persist_draft(_draft(), "t1", "kb1"))
    assert row_id in store.rows
    assert not [c for c in store.calls if c[0] == "delete"]
    assert "store refused the draft" in caplog.text


def test_w2_clean_draft_is_one_upsert_by_its_deterministic_id(store):
    asyncio.run(wiki._wiki_persist_draft(_draft(), "t1", "kb1"))
    assert store.calls == [("insert", [wiki._wiki_draft_row_id("kb1", "page-a")])]
