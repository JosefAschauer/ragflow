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
"""Invariant 228 (RC-12 (b)) C1 + C3: the closed set of vector-less rows grows by the compile and community-report
kinds, and no closed-set row contributes lexical (IDF) statistics.

C1: each added kind at ``available_int`` 0 is stored by ``_make_point`` with a zero dense vector and an empty
``text_lexical``; at 1, missing, or the string "0" it is refused. C3: ``build_text_lexical_vector`` (shared by
``_make_point``, the Qdrant update path and the migrator) returns an empty vector for a closed-set row and a real one
for a chunk. The kinds are hard-coded here, not read from the constant, so dropping one from the set fails a pin."""

import copy
import logging
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from rag.utils.qdrant_conn import DENSE_VECTOR_NAME, QdrantConnection
from rag.utils.text_lexical import (
    TEXT_LEXICAL_GENERATION,
    TEXT_LEXICAL_GENERATION_FIELD,
    TEXT_LEXICAL_VECTOR_NAME,
    build_text_lexical_vector,
)
from rag.utils.text_lexical_migration import TextLexicalMigrator

DENSE = 8
TEXT = "ragflow_tenant1"

# Every compile_kwd value of the closed set (the two invariant-193 map-state kinds plus the 13 added by 228).
COMPILE_KINDS = [
    "wiki_map_state",
    "wiki_map_state_meta",
    "skill",
    "skill_all",
    "wiki_refine_failure",
    "wiki_doc_page_source",
    "wiki_plan_group",
    "wiki_map_extract",
    "wiki_reduce_result",
    "wiki_compilation_plan",
    "wiki_mode_meta",
    "wiki_entity",
    "wiki_relation",
    "raptor_graph",
    "wiki_commit_content",
]
# (field, value) cells: the 15 compile kinds and the added knowledge_graph kind.
KINDS = [("compile_kwd", k) for k in COMPILE_KINDS] + [("knowledge_graph_kwd", "community_report")]
KIND_IDS = [v for _f, v in KINDS]

# Lexical source fields a closed-set row may carry (wiki entities carry content_ltks; community reports carry all).
LEXICAL_FIELDS = {"title_tks": "report title", "important_kwd": ["alpha", "beta"], "content_ltks": "community report body"}


def _conn():
    conn = QdrantConnection.__new__(QdrantConnection)  # bypass network __init__
    conn._is_metadata_index = lambda name: False
    conn._is_vision_index = lambda name: False
    conn._collection_dense_size = lambda name: DENSE
    return conn


def _row(field, value, **extra):
    # content_with_weight carries prose: a row without compile_kwd and with string content_ltks is a chunk row, and
    # without evidence text it would take the PB-3 no-vector branch instead of the closed-set one.
    return {"id": "r1", field: value, "content_with_weight": "A stored body with real words.", **LEXICAL_FIELDS, **extra}


def _make(row):
    return _conn()._make_point(TEXT, row, "kb1", include_text_lexical=True)[2]


# ---- C1 ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("field, value", KINDS, ids=KIND_IDS)
def test_c1_listed_kind_at_zero_is_stored_with_zero_dense_and_empty_lexical(field, value):
    point = _make(_row(field, value, available_int=0))
    assert point.vector[DENSE_VECTOR_NAME] == [0.0] * DENSE
    assert point.vector[TEXT_LEXICAL_VECTOR_NAME].indices == []
    assert point.vector[TEXT_LEXICAL_VECTOR_NAME].values == []
    # The generation marker is still written (the migrator treats the point as done).
    assert point.payload[TEXT_LEXICAL_GENERATION_FIELD] == TEXT_LEXICAL_GENERATION


@pytest.mark.parametrize("field, value", KINDS, ids=KIND_IDS)
@pytest.mark.parametrize("flag", [1, "missing", "0"], ids=["one", "missing", "string-zero"])
def test_c1_listed_kind_not_numeric_zero_is_refused(field, value, flag):
    row = _row(field, value) if flag == "missing" else _row(field, value, available_int=flag)
    with pytest.raises(ValueError, match="missing_dense_vector"):
        _make(row)


def test_c1_community_report_with_lexical_fields_is_stored_with_empty_lexical():
    row = {
        "id": "cr1",
        "knowledge_graph_kwd": "community_report",
        "title_tks": "community title",
        "important_kwd": ["entity a", "entity b"],
        "content_ltks": "the community report text",
        "content_with_weight": "The community report text.",
        "available_int": 0,
    }
    point = _make(row)
    assert point.vector[DENSE_VECTOR_NAME] == [0.0] * DENSE
    assert point.vector[TEXT_LEXICAL_VECTOR_NAME].indices == []


def test_c1_negative_a_real_chunk_keeps_a_non_empty_lexical_vector():
    row = {
        "id": "c1",
        "doc_id": "d1",
        "content_with_weight": "Real chunk text about rivers.",
        "content_ltks": "real chunk text about rivers",
        "title_tks": "book",
        f"q_{DENSE}_vec": [0.1] * DENSE,
    }
    point = _make(row)
    assert point.vector[DENSE_VECTOR_NAME] == [0.1] * DENSE
    assert len(point.vector[TEXT_LEXICAL_VECTOR_NAME].indices) > 0


@pytest.mark.parametrize(
    "row",
    [
        {"compile_kwd": "wiki_page", "available_int": 0},
        {"compile_kwd": "wiki_page_draft", "available_int": 0},
        {"compile_kwd": "wiki_canonical_entity", "available_int": 0},
        {"knowledge_graph_kwd": "entity", "available_int": 0},
        {"knowledge_graph_kwd": "relation", "available_int": 0},
        {"compile_kwd": "dataset_nav", "available_int": 0},
    ],
    ids=["wiki-page", "wiki-draft", "canonical-entity", "kg-entity", "kg-relation", "dataset-nav"],
)
def test_c1_unlisted_vectorless_kinds_stay_refused(row):
    with pytest.raises(ValueError, match="missing_dense_vector"):
        _make({"id": "r1", "content_with_weight": "x", **row})


# ---- C3 ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("field, value", KINDS, ids=KIND_IDS)
def test_c3_builder_is_empty_for_a_closed_set_row(field, value):
    vector = build_text_lexical_vector(_row(field, value, available_int=0))
    assert vector.indices == [] and vector.values == []


def test_c3_builder_is_non_empty_for_a_real_chunk():
    vector = build_text_lexical_vector({"content_ltks": "real chunk text", "title_tks": "book", "available_int": 1})
    assert len(vector.indices) > 0


def test_c3_builder_is_non_empty_for_a_listed_kind_that_is_retrievable():
    # The predicate, not the kind alone: a listed kind at 1 is not a closed-set row.
    vector = build_text_lexical_vector(_row("compile_kwd", "wiki_entity", available_int=1))
    assert len(vector.indices) > 0


def test_c3_migrator_default_builder_is_the_shared_builder():
    migrator = TextLexicalMigrator(MagicMock(), TEXT, state_store=object())
    assert migrator.vector_builder is build_text_lexical_vector


def test_c3_migrator_backfill_of_a_closed_set_row_writes_no_vector_only_the_marker():
    client = MagicMock()
    migrator = TextLexicalMigrator(client, TEXT, state_store=object())
    payload = {"compile_kwd": "wiki_entity", "available_int": 0, "content_ltks": "entity slug summary",
               "content_with_weight": "{}"}
    migrator._backfill_point(SimpleNamespace(id="p1", payload=payload))
    client.update_vectors.assert_not_called()
    assert client.set_payload.call_args.kwargs["payload"] == {TEXT_LEXICAL_GENERATION_FIELD: TEXT_LEXICAL_GENERATION}


def test_c3_migrator_backfill_of_a_real_chunk_writes_its_vector():
    client = MagicMock()
    migrator = TextLexicalMigrator(client, TEXT, state_store=object())
    payload = {"content_ltks": "real chunk text", "content_with_weight": "Real chunk text.", "title_tks": "book"}
    migrator._backfill_point(SimpleNamespace(id="p2", payload=payload))
    client.update_vectors.assert_called_once()


# ---- C3: the Qdrant update path ---------------------------------------------------------------------------------


class _FakeClient:
    def __init__(self, stored):
        self.stored = stored
        self.upserts = []

    def upsert(self, **kwargs):
        self.upserts.extend(kwargs["points"])

    def overwrite_payload(self, **kwargs):
        pass


class _UpdateConn(QdrantConnection):
    """A QdrantConnection without network or SQL (pattern: test_prodbug_text_vectors_store.Conn)."""

    def __init__(self, points):
        self.logger = logging.getLogger("test.inv228")
        self.stored = {p.id: p for p in points}
        self.client = _FakeClient(self.stored)

    def _assert_text_lexical_writable(self, collection_name):
        pass

    def _assert_text_lexical_ready(self, collection_name):
        pass

    def index_exist(self, index_name, dataset_id=None):
        return True

    def _ensure_text_indexes(self, collection_name):
        pass

    def _ensure_sparse_schema(self, collection_name):
        pass

    def _collection_has_text_lexical_vector(self, collection_name):
        return True

    def _collection_dense_size(self, collection_name):
        return DENSE

    def _scroll_points(self, collection_name, condition, dataset_ids, with_vectors):
        return copy.deepcopy(list(self.stored.values()))


def _stored(payload):
    return SimpleNamespace(
        id="00000000-0000-0000-0000-000000000001",
        payload={"id": "r1", "kb_id": "kb1", **payload},
        vector={DENSE_VECTOR_NAME: [0.0] * DENSE},
    )


def test_c3_update_rebuilding_lexical_gives_a_closed_set_row_an_empty_vector():
    conn = _UpdateConn([_stored({"compile_kwd": "wiki_entity", "available_int": 0, "content_ltks": "old"})])
    assert conn.update({"id": "r1"}, {"content_ltks": "a new entity summary"}, TEXT, "kb1")
    (point,) = conn.client.upserts
    assert point.vector[TEXT_LEXICAL_VECTOR_NAME].indices == []
    assert point.payload["content_ltks"] == "a new entity summary"


def test_c3_update_rebuilding_lexical_negative_a_retrievable_row_gets_a_real_vector():
    conn = _UpdateConn([_stored({"compile_kwd": "wiki_entity", "available_int": 1, "content_ltks": "old"})])
    assert conn.update({"id": "r1"}, {"content_ltks": "a new entity summary"}, TEXT, "kb1")
    (point,) = conn.client.upserts
    assert len(point.vector[TEXT_LEXICAL_VECTOR_NAME].indices) > 0
