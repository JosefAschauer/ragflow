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
"""Pin invariant 193: vector-less bookkeeping rows are stored on Qdrant (Go-lab register RC-6, RC-5).

A deletion marker, a structure-merge build watermark, a dataset-graph meta row and the wiki map-state rows carry
no embedding. Qdrant needs a vector per point, so ``_make_point`` refused them (``missing_dense_vector``). Since
invariant 172 the writers raise on that refusal, so every document delete failed before its purge and every
structure merge fell back to a full rebuild. They are now stored like GraphRAG checkpoints: ``available_int=0``
and a zero dense vector. The closed set names exact (field, value) pairs; any other vector-less row, and a listed
kind that is retrievable, is still refused.
"""

import asyncio
from unittest.mock import patch

import pytest

from rag.utils.qdrant_conn import DENSE_VECTOR_NAME, QdrantConnection

DENSE = 8


def _conn():
    conn = QdrantConnection.__new__(QdrantConnection)  # bypass network __init__
    conn._is_metadata_index = lambda name: False
    conn._is_vision_index = lambda name: False
    conn._collection_dense_size = lambda name: DENSE
    return conn


class _MakePointStore:
    """A docStoreConn whose insert runs the real ``_make_point`` and reports refusals as an error list."""

    def __init__(self):
        self.conn = _conn()
        self.points = []

    def index_exist(self, *_a):
        return True

    def get(self, *_a):
        return None

    def insert(self, rows, index, kb_id):
        errors = []
        for row in rows:
            try:
                self.points.append(self.conn._make_point(index, row, kb_id)[2])
            except ValueError as e:
                errors.append(str(e))
        return errors

    def delete(self, *_a):
        return 0


# ---- the writers ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "row",
    [
        {"id": "doc_deleted:kb1:doc1", "kb_id": "kb1", "deleted_doc_id": "doc1", "knowledge_graph_kwd": "doc_deleted",
         "compile_kwd": "*", "create_timestamp_flt": 1.0, "available_int": 0},
        {"id": "m", "kb_id": "kb1", "doc_id": "kb1", "compile_kwd": "ck", "knowledge_graph_kwd": "kg_build_meta",
         "build_timestamp_flt": 123.0, "available_int": 0},
    ],
    ids=["legacy-deletion-marker", "legacy-build-watermark"],
)
def test_legacy_merger_bookkeeping_rows_stay_storable(row):
    # Invariant 230 retired their writers (the structure merger rebuilds every pair); rows already stored by an
    # older build stay in the closed set, pinned by the shape the retired writers wrote.
    point = _conn()._make_point("idx", row, "kb1")[2]
    assert point.vector[DENSE_VECTOR_NAME] == [0.0] * DENSE
    assert point.payload["available_int"] == 0


def test_wiki_map_state_rows_and_marker_are_stored():
    from common import settings
    from rag.advanced_rag.knowlege_compile import wiki

    store = _MakePointStore()

    async def _no_previous(*_a, **_k):
        return None

    with patch.object(settings, "docStoreConn", store, create=True), patch.object(
        wiki, "_wiki_load_active_map_generation", _no_previous
    ):
        asyncio.run(wiki._wiki_commit_active_map_state("tenant1", "kb1", {"c1": {"doc_id": "d1", "hash": "h1"}}))
    kinds = sorted(p.payload["compile_kwd"] for p in store.points)
    assert kinds == sorted([wiki.WIKI_MAP_STATE_COMPILE_KWD, wiki.WIKI_MAP_STATE_META_COMPILE_KWD])
    assert all(p.vector[DENSE_VECTOR_NAME] == [0.0] * DENSE for p in store.points)


def test_dataset_graph_meta_row_shape_is_stored():
    # The writer (structure.py dataset-graph build) also writes embedded entity rows, so its meta row is pinned by
    # shape: the same keys the writer sets.
    point = _conn()._make_point(
        "idx",
        {"id": "m1", "compile_kwd": "ck", "knowledge_graph_kwd": "dataset_graph", "scope_kwd": "dataset",
         "doc_id": "kb1", "available_int": 0, "compilation_template_ids": ["t1"]},
        "kb1",
    )[2]
    assert point.vector[DENSE_VECTOR_NAME] == [0.0] * DENSE


def test_remove_document_reaches_the_purge(monkeypatch):
    """The user-facing path: a delete reaches its purge, and (invariant 230) writes no deletion marker first."""
    from types import SimpleNamespace

    from api.db.services import document_service, task_service
    from rag.svr.task_executor_refactor import dataset_structure_merger as dsm

    store = _MakePointStore()
    purged = []
    monkeypatch.setattr(task_service, "cancel_all_task_of", lambda *_a: None)
    monkeypatch.setattr(task_service.TaskService, "query", classmethod(lambda cls, **_k: []))
    monkeypatch.setattr(dsm.settings, "docStoreConn", store, raising=False)
    monkeypatch.setattr(document_service.DocumentService, "_purge_document_chunks",
                        classmethod(lambda cls, doc, tenant_id: purged.append(doc.id) or False))
    remove = document_service.DocumentService.remove_document.__func__.__wrapped__  # skip the DB connection context
    doc = SimpleNamespace(id="doc1", kb_id="kb1", thumbnail=None)
    remove(document_service.DocumentService, doc, "tenant1")
    assert purged == ["doc1"]
    assert store.points == []


# ---- the guard stays closed -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "row",
    [
        {"knowledge_graph_kwd": "doc_deleted", "available_int": 1},
        {"knowledge_graph_kwd": "kg_build_meta"},  # no field: _make_point defaults it to 1
        {"knowledge_graph_kwd": "dataset_graph", "available_int": 1},
        {"compile_kwd": "wiki_map_state", "content_with_weight": "{}", "available_int": 1},
        {"compile_kwd": "wiki_map_state_meta", "content_with_weight": "{}"},
        {"knowledge_graph_kwd": "doc_deleted", "available_int": None},
        {"knowledge_graph_kwd": "doc_deleted", "available_int": 0.5},
        {"knowledge_graph_kwd": "doc_deleted", "available_int": "0"},
        {"knowledge_graph_kwd": "doc_deleted", "available_int": False},
    ],
    ids=["marker-retrievable", "watermark-no-field", "dataset-graph-retrievable", "wiki-state-retrievable",
         "wiki-marker-no-field", "flag-none", "flag-fraction", "flag-string", "flag-bool"],
)
def test_a_listed_kind_that_is_retrievable_still_raises(row):
    with pytest.raises(ValueError, match="missing_dense_vector"):
        _conn()._make_point("idx", {"id": "r1", **row}, "kb1")


@pytest.mark.parametrize(
    "row",
    [
        {"compile_kwd": "wiki", "content_with_weight": "a page", "available_int": 0},
        {"compile_kwd": "wiki_page", "content_with_weight": "a page", "available_int": 0},
        {"compile_kwd": "wiki_page_draft", "content_with_weight": "a draft", "available_int": 0},
        {"compile_kwd": "wiki_canonical_entity", "content_with_weight": "{}", "available_int": 0},
        {"knowledge_graph_kwd": "entity", "available_int": 0},
        {"knowledge_graph_kwd": "relation", "available_int": 0},
    ],
    ids=["wiki", "wiki-page", "wiki-draft", "canonical-entity", "entity", "relation"],
)
def test_other_vectorless_rows_still_raise(row):
    with pytest.raises(ValueError, match="missing_dense_vector"):
        _conn()._make_point("idx", {"id": "r2", **row}, "kb1")


def test_the_closed_set_names_the_writers_constants():
    from api.db.services import file_commit_service
    from rag.advanced_rag.knowlege_compile import wiki, wiki_incremental
    from rag.utils import qdrant_conn

    kinds = dict(qdrant_conn.VECTORLESS_BOOKKEEPING_KINDS)
    # Invariant 228 adds community reports. Invariant 230 retired the writers of doc_deleted / kg_build_meta; the
    # kinds stay so rows an older build stored remain readable and deletable.
    assert {"doc_deleted", "kg_build_meta", "dataset_graph", "subgraph", "graph", "community_report"} == set(
        kinds["knowledge_graph_kwd"]
    )
    # Invariant 228 adds the skill rows, the wiki state and page-graph rows, the RAPTOR graph blob and commit content.
    assert {
        wiki.WIKI_MAP_STATE_COMPILE_KWD,
        wiki.WIKI_MAP_STATE_META_COMPILE_KWD,
        "skill",
        "skill_all",
        wiki_incremental.WIKI_REFINE_FAILURE_COMPILE_KWD,
        wiki_incremental.WIKI_DOC_PAGE_SOURCE_COMPILE_KWD,
        wiki_incremental.WIKI_PLAN_GROUP_COMPILE_KWD,
        wiki.WIKI_MAP_COMPILE_KWD,
        wiki.WIKI_REDUCE_COMPILE_KWD,
        wiki.WIKI_PLAN_COMPILE_KWD,
        "wiki_mode_meta",
        "wiki_entity",
        "wiki_relation",
        "raptor_graph",
        file_commit_service._WIKI_ES_KWD,
    } == set(kinds["compile_kwd"])
