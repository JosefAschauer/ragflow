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
"""Invariant 228 (RC-12 (b)) C5 + C4 (RAPTOR): insert first, then sweep.

``rag.utils.doc_store_replace.replace_rows`` lists the scope, inserts, checks the error list, and only then deletes
the listed ids the insert did not rewrite. Pinned on the helper (H*) and on each writer that used to delete first
(W*): a refused insert issues no delete of the writer's scope and keeps the old rows."""

import asyncio
import logging
from types import SimpleNamespace

import pytest

from common import settings
from rag.advanced_rag.knowlege_compile import wiki, wiki_incremental
from rag.svr.task_executor_refactor import dataset_wiki_generator as dwg
from rag.svr.task_executor_refactor import raptor_service
from rag.utils import doc_store_replace as dsr


class FakeStore:
    """In-memory doc store with the adapters' answer shapes: insert answers an error list, delete a count,
    search/get_fields {id: row}. Records every call, search offsets and sort fields."""

    def __init__(self, rows=()):
        self.rows = {r["id"]: dict(r) for r in rows}
        self.calls = []
        self.refuse = False
        self.delete_noop = False
        self.searches = []

    @staticmethod
    def _match(row, condition):
        for key, value in condition.items():
            values = value if isinstance(value, list) else [value]
            if row.get(key) not in values:
                return False
        return True

    def insert(self, rows, index, kb_id):
        self.calls.append(("insert", [r["id"] for r in rows]))
        if self.refuse:
            return [f"{r['id']}:missing_dense_vector" for r in rows]
        for r in rows:
            self.rows[r["id"]] = dict(r)
        return []

    def delete(self, condition, index, kb_id):
        self.calls.append(("delete", dict(condition)))
        if "id" in condition and not condition["id"]:
            raise AssertionError("delete with an empty id list deletes the whole KB on ES")
        if self.delete_noop:
            return 0
        hit = [i for i, r in self.rows.items() if self._match(r, condition)]
        for i in hit:
            del self.rows[i]
        return len(hit)

    def search(self, select_fields, highlight_fields, condition, match_expressions, order_by, offset, limit, index, kb_ids):
        self.searches.append({"condition": dict(condition), "offset": offset, "limit": limit,
                              "order": list(getattr(order_by, "fields", []))})
        hit = sorted((r for r in self.rows.values() if self._match(r, condition)), key=lambda r: r["id"])
        return hit[offset : offset + limit]

    es_source_without_id = False

    def get_fields(self, res, fields):
        if self.es_source_without_id:
            # ES get_fields drops a hit whose `_source` lacks every requested field (es_conn.get_fields).
            fields = [f for f in fields if f != "id"]
        return {r["id"]: m for r in res if (m := {f: r.get(f) for f in fields if r.get(f) is not None})}

    def get_doc_ids(self, res):
        return [r["id"] for r in res]

    def deletes(self):
        return [c[1] for c in self.calls if c[0] == "delete"]

    def inserts(self):
        return [c[1] for c in self.calls if c[0] == "insert"]


async def _direct(fn, *a, **k):
    return fn(*a, **k)


@pytest.fixture
def store(monkeypatch):
    s = FakeStore()
    monkeypatch.setattr(settings, "docStoreConn", s, raising=False)
    for module in (dsr, wiki, wiki_incremental, dwg, raptor_service):
        monkeypatch.setattr(module, "thread_pool_exec", _direct)
    return s


SCOPE = {"compile_kwd": "k"}


def _replace(rows, scope=SCOPE, sort=("compile_kwd",)):
    return asyncio.run(dsr.replace_rows(scope, rows, sort, "idx", "kb1", "what"))


def _seed(store, *ids, **fields):
    for i in ids:
        store.rows[i] = {"id": i, "compile_kwd": "k", **fields}


# ---- the helper ---------------------------------------------------------------------------------------------------


def test_h1_refused_insert_never_deletes_and_keeps_the_old_rows(store):
    _seed(store, "old-1", "old-2")
    store.refuse = True
    with pytest.raises(dsr.RowReplaceError, match="refused 1 of 1"):
        _replace([{"id": "new-1", "compile_kwd": "k"}])
    assert store.deletes() == []
    assert set(store.rows) == {"old-1", "old-2"}


def test_h1b_rows_whose_source_lacks_id_are_still_listed_and_swept(store):
    # Code review r1 #1: the listing reads row ids through `get_doc_ids` (ES `_id`), not `get_fields(["id"])`.
    _seed(store, "old-1", "old-2")
    store.es_source_without_id = True
    _replace([])
    assert store.deletes() == [{"compile_kwd": "k", "id": ["old-1", "old-2"]}]
    assert store.rows == {}


def test_h2_clean_insert_deletes_exactly_the_stale_ids_within_the_scope(store):
    _seed(store, "keep", "stale-b", "stale-a")
    store.rows["other"] = {"id": "other", "compile_kwd": "z"}
    _replace([{"id": "keep", "compile_kwd": "k"}, {"id": "new", "compile_kwd": "k"}])
    assert store.deletes() == [{"compile_kwd": "k", "id": ["stale-a", "stale-b"]}]
    assert set(store.rows) == {"keep", "new", "other"}


def test_h3_nothing_stale_issues_no_delete(store):
    _seed(store, "a")
    _replace([{"id": "a", "compile_kwd": "k"}, {"id": "b", "compile_kwd": "k"}])
    assert store.deletes() == []
    assert store.inserts() == [["a", "b"]]


def test_h4_empty_rows_make_no_insert_and_sweep_the_whole_scope(store):
    _seed(store, "a", "b")
    _replace([])
    assert store.inserts() == []
    assert store.deletes() == [{"compile_kwd": "k", "id": ["a", "b"]}]
    assert store.rows == {}


def test_h4b_empty_rows_and_empty_scope_touch_nothing(store):
    _replace([])
    assert store.calls == []


# ---- the check callback (invariant 230: a writer that lost its lease writes nothing further) --------------------


class _Lost(RuntimeError):
    pass


def _replace_checked(store, rows, fail_on_call):
    seen = []

    def check():
        seen.append(["search"] * len(store.searches) + [c[0] for c in store.calls])
        if len(seen) == fail_on_call:
            raise _Lost()

    with pytest.raises(_Lost):
        asyncio.run(dsr.replace_rows(SCOPE, rows, ("compile_kwd",), "idx", "kb1", "what", check=check))
    return seen


def test_c1_check_runs_after_the_listing_and_its_failure_inserts_nothing(store):
    _seed(store, "stale")
    seen = _replace_checked(store, [{"id": "new", "compile_kwd": "k"}], fail_on_call=1)
    assert seen == [["search"]], "the first check follows the listing"
    assert store.inserts() == [] and store.deletes() == []


def test_c2_check_runs_again_before_the_stale_delete(store):
    _seed(store, "stale")
    seen = _replace_checked(store, [{"id": "new", "compile_kwd": "k"}], fail_on_call=2)
    assert seen[1] == ["search", "insert"]
    assert store.inserts() == [["new"]] and store.deletes() == [] and "stale" in store.rows


def test_c3_an_empty_replacement_checks_before_its_delete(store):
    _seed(store, "stale")
    seen = _replace_checked(store, [], fail_on_call=1)
    assert seen == [["search"]]
    assert store.deletes() == [] and "stale" in store.rows


def test_c4_without_a_check_the_existing_callers_behave_as_before(store):
    import inspect

    assert inspect.signature(dsr.replace_rows).parameters["check"].default is None
    _seed(store, "stale")
    _replace([{"id": "new", "compile_kwd": "k"}])
    assert store.inserts() == [["new"]] and store.deletes() == [{"compile_kwd": "k", "id": ["stale"]}]


def test_h5_listing_pages_until_a_short_page(store, monkeypatch):
    monkeypatch.setattr(dsr, "REPLACE_LIST_PAGE", 2)
    _seed(store, "a", "b", "c", "d", "e")
    ids = asyncio.run(dsr.list_row_ids(SCOPE, ("slug_kwd", "to_kwd"), "idx", "kb1"))
    assert ids == {"a", "b", "c", "d", "e"}
    assert [s["offset"] for s in store.searches] == [0, 2, 4]
    assert all(s["limit"] == 2 for s in store.searches)
    assert all(s["order"] == [("slug_kwd", 0), ("to_kwd", 0)] for s in store.searches)
    assert all(s["condition"] == SCOPE for s in store.searches)


def test_h5b_listing_an_exact_multiple_reads_one_empty_page(store, monkeypatch):
    monkeypatch.setattr(dsr, "REPLACE_LIST_PAGE", 2)
    _seed(store, "a", "b", "c", "d")
    ids = asyncio.run(dsr.list_row_ids(SCOPE, ("compile_kwd",), "idx", "kb1"))
    assert ids == {"a", "b", "c", "d"}
    assert [s["offset"] for s in store.searches] == [0, 2, 4]


def test_h5c_replace_sweeps_stale_rows_past_the_first_page(store, monkeypatch):
    monkeypatch.setattr(dsr, "REPLACE_LIST_PAGE", 2)
    _seed(store, "a", "b", "c", "d", "e")
    _replace([{"id": "a", "compile_kwd": "k"}])
    assert store.deletes() == [{"compile_kwd": "k", "id": ["b", "c", "d", "e"]}]
    assert set(store.rows) == {"a"}


def test_h6_stale_ids_still_listed_after_the_delete_raise(store):
    _seed(store, "a", "stale")
    store.delete_noop = True
    with pytest.raises(dsr.RowReplaceError, match="1 stale rows could not be removed"):
        _replace([{"id": "a", "compile_kwd": "k"}])
    # The re-list is scoped to the stale ids.
    assert store.searches[-1]["condition"] == {"compile_kwd": "k", "id": ["stale"]}


# ---- the writers: a refused insert issues no delete of the writer's scope ------------------------------------------


def _scope_deletes(store, kwd):
    return [c for c in store.deletes() if c.get("compile_kwd") in (kwd, [kwd])]


def test_w1_refine_failure_marker_refused_keeps_the_old_marker(store, monkeypatch):
    kwd = wiki_incremental.WIKI_REFINE_FAILURE_COMPILE_KWD
    store.rows["old"] = {"id": "old", "compile_kwd": kwd, "slug_kwd": "entity/a"}
    store.refuse = True
    asyncio.run(wiki_incremental._wiki_record_refine_failure("t1", "kb1", "entity/a", ["A"], "boom"))
    assert store.deletes() == []
    assert "old" in store.rows
    assert len(store.inserts()) == 1


def test_w1b_refine_failure_marker_clean_sweeps_only_that_slugs_stale_marker(store):
    kwd = wiki_incremental.WIKI_REFINE_FAILURE_COMPILE_KWD
    store.rows["old"] = {"id": "old", "compile_kwd": kwd, "slug_kwd": "entity/a"}
    store.rows["other"] = {"id": "other", "compile_kwd": kwd, "slug_kwd": "entity/b"}
    asyncio.run(wiki_incremental._wiki_record_refine_failure("t1", "kb1", "entity/a", ["A"], "boom"))
    assert store.deletes() == [{"compile_kwd": [kwd], "slug_kwd": ["entity/a"], "id": ["old"]}]
    assert "other" in store.rows


@pytest.mark.parametrize(
    "persist, kwd",
    [
        (wiki._wiki_persist_reduce, wiki.WIKI_REDUCE_COMPILE_KWD),
        (wiki._wiki_persist_plan, wiki.WIKI_PLAN_COMPILE_KWD),
    ],
    ids=["reduce", "plan"],
)
def test_w2_reduce_and_plan_refused_keep_the_old_row(store, persist, kwd, caplog):
    store.rows["old"] = {"id": "old", "compile_kwd": kwd}
    store.refuse = True
    with caplog.at_level(logging.ERROR):
        asyncio.run(persist({"x": 1}, "t1", "kb1", "h"))
    assert store.deletes() == []
    assert "old" in store.rows
    assert any(r.levelno == logging.ERROR for r in caplog.records)


@pytest.mark.parametrize(
    "persist, kwd",
    [
        (wiki._wiki_persist_reduce, wiki.WIKI_REDUCE_COMPILE_KWD),
        (wiki._wiki_persist_plan, wiki.WIKI_PLAN_COMPILE_KWD),
    ],
    ids=["reduce", "plan"],
)
def test_w2b_reduce_and_plan_clean_sweep_the_stale_row(store, persist, kwd):
    store.rows["old"] = {"id": "old", "compile_kwd": kwd}
    asyncio.run(persist({"x": 1}, "t1", "kb1", "h"))
    (new_id,) = store.inserts()[0]
    assert store.deletes() == [{"compile_kwd": kwd, "id": ["old"]}]
    assert set(store.rows) == {new_id}


def _pages():
    return [
        {"slug": "a", "summary": "A page", "outlinks": ["b"]},
        {"slug": "b", "summary": "B page", "outlinks": []},
    ]


def _ctx():
    return SimpleNamespace(kb_id="kb1", tenant_id="t1")


def test_w3_page_graph_refused_keeps_old_entities_and_relations(store):
    store.rows["old-e"] = {"id": "old-e", "compile_kwd": "wiki_entity", "slug_kwd": "z"}
    store.rows["old-r"] = {"id": "old-r", "compile_kwd": "wiki_relation", "from_kwd": "z", "to_kwd": "y"}
    store.refuse = True
    asyncio.run(dwg.persist_wiki_page_graph(_ctx(), _pages()))
    assert _scope_deletes(store, "wiki_entity") == [] and _scope_deletes(store, "wiki_relation") == []
    assert {"old-e", "old-r"} <= set(store.rows)


def test_w3b_page_graph_clean_sweeps_stale_rows_with_the_bucket_sort(store):
    store.rows["old-e"] = {"id": "old-e", "compile_kwd": "wiki_entity", "slug_kwd": "z"}
    store.rows["old-r"] = {"id": "old-r", "compile_kwd": "wiki_relation", "from_kwd": "z", "to_kwd": "y"}
    asyncio.run(dwg.persist_wiki_page_graph(_ctx(), _pages()))
    assert _scope_deletes(store, "wiki_entity") == [{"compile_kwd": "wiki_entity", "id": ["old-e"]}]
    assert _scope_deletes(store, "wiki_relation") == [{"compile_kwd": "wiki_relation", "id": ["old-r"]}]
    orders = {s["condition"]["compile_kwd"]: s["order"] for s in store.searches if "id" not in s["condition"]}
    assert orders == {"wiki_entity": [("slug_kwd", 0)], "wiki_relation": [("from_kwd", 0), ("to_kwd", 0)]}


def test_w3c_page_graph_emptied_makes_no_insert_and_sweeps_old_rows(store):
    store.rows["old-e"] = {"id": "old-e", "compile_kwd": "wiki_entity", "slug_kwd": "z"}
    store.rows["old-r"] = {"id": "old-r", "compile_kwd": "wiki_relation", "from_kwd": "z", "to_kwd": "y"}
    asyncio.run(dwg.persist_wiki_page_graph(_ctx(), []))
    assert store.inserts() == []
    assert "old-e" not in store.rows and "old-r" not in store.rows


def _raptor_rows(store):
    store.rows["s1"] = {"id": "s1", "raptor_kwd": "raptor", "doc_id": "d1", "raptor_layer_int": 1,
                        "content_with_weight": "a summary of layer one", "source_chunk_ids": ["c1"]}
    store.rows["old-g"] = {"id": "old-g", "compile_kwd": "raptor_graph", "doc_id": "d1"}
    store.rows["other-doc"] = {"id": "other-doc", "compile_kwd": "raptor_graph", "doc_id": "d2"}


def test_w4_raptor_graph_refused_keeps_the_old_graph_and_logs_no_success(store, caplog):
    _raptor_rows(store)
    store.refuse = True
    svc = raptor_service.RaptorService(_ctx())
    with caplog.at_level(logging.INFO):
        asyncio.run(svc._persist_raptor_graph_to_es("d1"))
    assert store.deletes() == []
    assert "old-g" in store.rows
    assert not [r for r in caplog.records if "raptor_graph: stored" in r.getMessage()]
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1 and "raptor_graph: insert failed" in errors[0].getMessage() and errors[0].exc_info


def test_w4b_raptor_graph_clean_sweeps_only_that_documents_stale_graph(store, caplog):
    _raptor_rows(store)
    svc = raptor_service.RaptorService(_ctx())
    with caplog.at_level(logging.INFO):
        asyncio.run(svc._persist_raptor_graph_to_es("d1"))
    assert store.deletes() == [{"compile_kwd": "raptor_graph", "doc_id": ["d1"], "id": ["old-g"]}]
    assert "other-doc" in store.rows
    assert [r for r in caplog.records if "raptor_graph: stored" in r.getMessage()]
