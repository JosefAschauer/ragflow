"""Invariant 228 (RC-12 (b)) C2, C4 and C6 for the wiki_incremental tracking writers and the page refine.

``_wiki_update_doc_page_source`` and ``_wiki_update_plan_group`` write their complete row at ``available_int`` 0
(C2) through ``replace_rows`` over their kind-scoped lookup condition (C4/C6, code review r1 #2): a refused write
raises and removes nothing; a clean write inserts by the stable id and sweeps any other row of that scope (a legacy
plan group row would otherwise override the new membership on readback); neither ever updates by a bare
``doc_id``/``page_id``. ``_wiki_refine_page`` updates an existing page by its lookup's own condition, so the page's
refine-failure marker and wiki_entity row sharing the slug are not rewritten (C6).

This directory's conftest stubs ``_common.stable_row_id`` to return ""; each test installs a deterministic id so the
legacy-row cells discriminate on real ids."""

import asyncio
import sys
from types import ModuleType
from unittest.mock import AsyncMock, MagicMock, patch

import numpy as np
import pytest

from rag.utils.doc_store_replace import RowReplaceError

KB = "kb1"


@pytest.fixture
def wiki(monkeypatch):
    from rag.advanced_rag.knowlege_compile import wiki_incremental as module

    monkeypatch.setattr(module, "_stable_row_id", lambda *parts: "|".join(str(p) for p in parts))
    return module


class _ScopedStore:
    """A doc store holding rows in memory; search/get_doc_ids/delete honour exact list/scalar conditions, and
    get_fields keys rows by id, as the real adapters do."""

    def __init__(self, rows=(), insert_answer=None):
        self.rows = {r["id"]: dict(r) for r in rows}
        self.insert_answer = insert_answer
        self.inserted, self.deleted, self.searched, self.updated = [], [], [], []

    @staticmethod
    def _matches(row, condition):
        for key, value in condition.items():
            values = value if isinstance(value, list) else [value]
            if row.get(key) not in values:
                return False
        return True

    def index_exist(self, *_a):
        return True

    def search(self, fields, highlight, condition, match, order_by, offset, limit, index, kb_ids):
        self.searched.append(dict(condition))
        hits = [r for r in self.rows.values() if self._matches(r, condition)][offset:offset + limit]
        return {"hits": {"hits": [{"_id": r["id"], "_source": dict(r)} for r in hits]}}

    def get_doc_ids(self, res):
        return [h["_id"] for h in res["hits"]["hits"]]

    def get_fields(self, res, fields):
        return {h["_id"]: h["_source"] for h in res["hits"]["hits"]}

    def insert(self, rows, index, kb_id):
        self.inserted.append([dict(r) for r in rows])
        if self.insert_answer:
            return list(self.insert_answer)
        for r in rows:
            self.rows[r["id"]] = dict(r)
        return []

    def update(self, condition, value, index, kb_id):
        self.updated.append((dict(condition), dict(value)))
        return True

    def delete(self, condition, index, kb_id):
        self.deleted.append(dict(condition))
        gone = [i for i, r in self.rows.items() if self._matches(r, condition)]
        for i in gone:
            del self.rows[i]
        return len(gone)


def _install(monkeypatch, wiki, store):
    monkeypatch.setattr(wiki.settings, "docStoreConn", store, raising=False)
    return store


def _dps_id(wiki):
    return wiki._stable_row_id(wiki.WIKI_DOC_PAGE_SOURCE_COMPILE_KWD, KB, "doc_1")


def _pg_id(wiki):
    return wiki._stable_row_id(wiki.WIKI_PLAN_GROUP_COMPILE_KWD, KB, "concept/a")


def _run_dps(wiki):
    asyncio.run(wiki._wiki_update_doc_page_source("t1", KB, "doc_1", ["concept/a"], entity_names=["A"], map_checksum="m"))


def _run_pg(wiki, names=("A",)):
    asyncio.run(wiki._wiki_update_plan_group("t1", KB, "concept/a", list(names), 3))


# ---- _wiki_update_doc_page_source -------------------------------------------------------------------------------


def test_dps_c2_writes_the_complete_closed_set_row_and_never_updates(monkeypatch, wiki):
    store = _install(monkeypatch, wiki, _ScopedStore())
    _run_dps(wiki)
    (row,) = store.inserted[-1]
    assert row["id"] == _dps_id(wiki) and row["available_int"] == 0
    assert row["compile_kwd"] == wiki.WIKI_DOC_PAGE_SOURCE_COMPILE_KWD
    assert not store.updated


def test_dps_c4_refused_write_raises_and_removes_nothing(monkeypatch, wiki):
    old = {"id": "legacy-dps", "doc_id": "doc_1", "compile_kwd": wiki.WIKI_DOC_PAGE_SOURCE_COMPILE_KWD}
    store = _install(monkeypatch, wiki, _ScopedStore([old], insert_answer=["x:missing_dense_vector"]))
    with pytest.raises(RowReplaceError, match="wiki doc page source: store refused"):
        _run_dps(wiki)
    assert not store.deleted and "legacy-dps" in store.rows


def test_dps_c6_sweeps_only_its_own_kind_of_the_document(monkeypatch, wiki):
    kind = wiki.WIKI_DOC_PAGE_SOURCE_COMPILE_KWD
    rows = [
        {"id": "legacy-dps", "doc_id": "doc_1", "compile_kwd": kind},
        {"id": "chunk-1", "doc_id": "doc_1"},  # a source chunk sharing doc_id
        {"id": "map-1", "doc_id": "doc_1", "compile_kwd": "wiki_map_extract"},
        {"id": "other-doc-dps", "doc_id": "doc_2", "compile_kwd": kind},
    ]
    store = _install(monkeypatch, wiki, _ScopedStore(rows))
    _run_dps(wiki)
    assert set(store.rows) == {_dps_id(wiki), "chunk-1", "map-1", "other-doc-dps"}
    assert all(c.get("compile_kwd") == [kind] for c in store.deleted)
    assert not store.updated


# ---- _wiki_update_plan_group ------------------------------------------------------------------------------------


def test_pg_c2_writes_the_complete_closed_set_row_and_never_updates(monkeypatch, wiki):
    store = _install(monkeypatch, wiki, _ScopedStore())
    _run_pg(wiki)
    (row,) = store.inserted[-1]
    assert row["id"] == _pg_id(wiki) and row["available_int"] == 0
    assert row["compile_kwd"] == wiki.WIKI_PLAN_GROUP_COMPILE_KWD
    assert not store.updated


def test_pg_c4_refused_write_raises_and_removes_nothing(monkeypatch, wiki):
    old = {"id": "legacy-pg", "page_id": "concept/a", "compile_kwd": wiki.WIKI_PLAN_GROUP_COMPILE_KWD}
    store = _install(monkeypatch, wiki, _ScopedStore([old], insert_answer=["x:missing_dense_vector"]))
    with pytest.raises(RowReplaceError, match="wiki plan group: store refused"):
        _run_pg(wiki)
    assert not store.deleted and "legacy-pg" in store.rows


def test_pg_c6_a_legacy_row_cannot_override_the_new_membership(monkeypatch, wiki):
    kind = wiki.WIKI_PLAN_GROUP_COMPILE_KWD
    rows = [
        {"id": "legacy-pg", "page_id": "concept/a", "compile_kwd": kind, "entity_names": '["Old"]'},
        {"id": "page-row", "page_id": "concept/a", "compile_kwd": "wiki_page"},  # another kind sharing page_id
    ]
    store = _install(monkeypatch, wiki, _ScopedStore(rows))
    _run_pg(wiki, names=("New",))
    groups = [r for r in store.rows.values() if r.get("compile_kwd") == kind and r.get("page_id") == "concept/a"]
    assert [g["entity_names"] for g in groups] == ['["New"]']
    assert "page-row" in store.rows and not store.updated
    assert store.searched[0] == {"compile_kwd": [kind], "page_id": ["concept/a"]}


# ---- _wiki_refine_page ------------------------------------------------------------------------------------------


def _store(monkeypatch, wiki, hits=(), insert=None, update=True):
    """A doc store whose get_fields keys rows by id, as the real adapters do."""
    store = MagicMock()
    store.index_exist = MagicMock(return_value=True)
    store.search = MagicMock(return_value={"hits": {"hits": [{"_source": dict(h)} for h in hits]}})
    store.get_fields = MagicMock(
        side_effect=lambda res, fields: {h["_source"]["id"]: h["_source"] for h in res["hits"]["hits"]}
    )
    store.insert = MagicMock(return_value=insert if insert is not None else [])
    store.update = MagicMock(return_value=update)
    monkeypatch.setattr(wiki.settings, "docStoreConn", store, raising=False)
    return store


class _Embedding:
    llm_name = "mock_embedding"
    max_length = 512

    def encode(self, texts):
        return np.ones((len(texts), 8), dtype=np.float32), 0


def test_refine_page_c6_existing_page_update_uses_the_lookup_condition(monkeypatch, wiki):
    store = _store(monkeypatch, wiki, hits=[{"id": "page-row", "slug_kwd": "entity/Apple"}])
    commit_module = ModuleType("api.db.services.file_commit_service")
    commit_module.FileCommitService = MagicMock()
    tokenizer = MagicMock()
    tokenizer.tokenize.side_effect = lambda text: text
    tokenizer.fine_grained_tokenize.side_effect = lambda text: text
    with (
        patch("rag.nlp.rag_tokenizer", tokenizer, create=True),
        patch.dict(sys.modules, {"api.db.services.file_commit_service": commit_module}),
        patch.object(wiki, "_chat_mdl_ask", new_callable=AsyncMock, return_value="SUMMARY: Apple\nApple is a company."),
    ):
        asyncio.run(
            wiki._wiki_refine_page(
                mode="modify",
                page_id="entity/Apple",
                page_title="Apple",
                existing_page={"slug_kwd": "entity/Apple", "md_with_weight": "old"},
                page_type_kwd="entity",
                source_chunks=[],
                claims=[],
                available_pages=[],
                chat_mdl=MagicMock(),
                embd_mdl=_Embedding(),
                tenant_id="t1",
                kb_id=KB,
                page_version=1,
                page_embedding=np.ones(8, dtype=np.float32),
            )
        )
    expected = {"compile_kwd": [wiki.WIKI_PAGE_COMPILE_KWD], "slug_kwd": ["entity/Apple"]}
    assert store.search.call_args.args[2] == expected
    condition = store.update.call_args.args[0]
    assert condition == expected
    assert store.update.call_args.args[1]["compile_kwd"] == wiki.WIKI_PAGE_COMPILE_KWD
    store.insert.assert_not_called()
    # Behaviour of that condition: of the rows sharing the slug, only the page matches.
    rows = {
        "page": {"compile_kwd": wiki.WIKI_PAGE_COMPILE_KWD, "slug_kwd": "entity/Apple"},
        "marker": {"compile_kwd": wiki.WIKI_REFINE_FAILURE_COMPILE_KWD, "slug_kwd": "entity/Apple"},
        "graph-node": {"compile_kwd": "wiki_entity", "slug_kwd": "entity/Apple"},
    }
    matched = {name for name, row in rows.items() if all(row.get(k) in v for k, v in condition.items())}
    assert matched == {"page"}
