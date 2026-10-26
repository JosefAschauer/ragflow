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
"""Invariant 184 (Go-lab register PB-3, remedy B): the store side.

A tokenized chunk row (``content_with_weight`` and ``content_ltks`` both strings,
no ``compile_kwd``) without evidence text carries no text similarity vectors
(dense, sparse, text_lexical). Pins ported from the lab (B0, B5, B6, B9, B9b,
fq21_remedy_b_plan.md section 4) and re-expressed for the fork:

- B0/B5 ``QdrantConnection._make_point`` / ``insert``;
- B6 ``QdrantConnection.update``;
- B9/B9b the sparse re-encode migration and the lexical backfill;
- the heading-prefix sparse reconciler;
- the one-off ``scripts/migrate_pb3_text_vectors.py``.

Names introduced by invariant 184 (``common.string_utils.is_chunk_row`` and the
script) are imported inside the tests that need them, so every other pin still
runs against the pre-fix sources.
"""

import copy
import importlib
import json
import logging
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from qdrant_client import QdrantClient, models

from rag.utils.heading_prefix_sparse_reconcile import HeadingPrefixSparseReconciler
from rag.utils.qdrant_conn import QdrantConnection
from rag.utils.sparse_vector import SPARSE_RECREATED_FIELD, SPARSE_SPACE_FIELD, TokenSparseEmbeddingModel, sparse_source_text
from rag.utils.text_lexical import TEXT_LEXICAL_GENERATION, TEXT_LEXICAL_GENERATION_FIELD, TEXT_LEXICAL_VECTOR_NAME
from rag.utils.text_lexical_migration import TextLexicalMigrator
from rag.utils.text_sparse_migration import TextSparseSpaceMigrator
from rag.utils.vision_rag import VISION_DENSE_VECTOR_FIELD, VISION_DENSE_VECTOR_NAME, VISION_LATE_VECTOR_FIELD

TEXT = "ragflow_tenant1"
VISION = "ragflow_tenant1_kb1_vision"
META = "ragflow_doc_meta_tenant1"
LOGGER = "test.prodbug.text_vectors_store"
DENSE = [0.1, 0.2, 0.3, 0.4]
SPARSE = {"indices": [3, 7], "values": [0.5, 0.25]}
TARGET = 2**32


# --------------------------------------------------------------------------- fixtures


class FakeClient:
    """Captures every write; ``upsert`` and ``overwrite_payload`` write back into the stored points so a
    sequence of updates sees the result of the previous one (the wiki sequence depends on it)."""

    def __init__(self, stored):
        self.calls = []
        self.stored = stored

    def upsert(self, **kwargs):
        self.calls.append(("upsert", kwargs))
        for point in kwargs["points"]:
            self.stored[point.id] = SimpleNamespace(id=point.id, payload=copy.deepcopy(point.payload),
                                                    vector=copy.deepcopy(point.vector))

    def overwrite_payload(self, **kwargs):
        self.calls.append(("overwrite_payload", kwargs))
        for pid in kwargs["points"]:
            self.stored[pid].payload = copy.deepcopy(kwargs["payload"])


class Conn(QdrantConnection):
    """A QdrantConnection without network or SQL: the text lexical fence and readiness are stubbed."""

    def __init__(self, points=(), client=None):
        self.logger = logging.getLogger(LOGGER)
        self.stored = {p.id: p for p in points}
        self.client = client if client is not None else FakeClient(self.stored)

    def _assert_text_lexical_writable(self, collection_name):
        pass

    def _assert_text_lexical_ready(self, collection_name):
        pass

    def index_exist(self, index_name, dataset_id=None):
        return True

    def _ensure_text_indexes(self, collection_name):
        pass

    def _ensure_sparse_schema(self, collection_name):
        if isinstance(self.client, QdrantClient):
            return super()._ensure_sparse_schema(collection_name)

    def _collection_has_text_lexical_vector(self, collection_name):
        if isinstance(self.client, QdrantClient):
            return super()._collection_has_text_lexical_vector(collection_name)
        return not self._is_vision_index(collection_name) and not self._is_metadata_index(collection_name)

    def _collection_dense_size(self, collection_name):
        return 4

    def _scroll_points(self, collection_name, condition, dataset_ids, with_vectors):
        return copy.deepcopy(list(self.stored.values()))


def row(**fields):
    base = {"id": "c1", "doc_id": "d1", "docnm_kwd": "Book.pdf", "content_with_weight": "Real text.",
            "content_ltks": "real text", "title_tks": "book"}
    base.update(fields)
    return {k: v for k, v in base.items() if v is not None}


def blank(**fields):
    """A chunk row whose content is markup only."""
    return row(**{"content_with_weight": "<table><tr><td> </td></tr></table>", "content_ltks": "", **fields})


def make(conn, doc, index=TEXT, lexical=True):
    return conn._make_point(index, copy.deepcopy(doc), "kb1", include_text_lexical=lexical)[2]


def stored(pid="c1", vector=None, **payload):
    base = dict({"kb_id": "kb1", "id": pid, "doc_id": "d1", "docnm_kwd": "Book.pdf"}, **payload)
    return SimpleNamespace(id=QdrantConnection._to_qdrant_point_id(pid), payload=base,
                           vector=vector if vector is not None else {})


def full_vectors():
    sparse = models.SparseVector(indices=[3, 7], values=[0.5, 0.25])
    return {"dense": list(DENSE), "sparse": sparse, TEXT_LEXICAL_VECTOR_NAME: sparse}


def written(conn):
    upserts = [kw["points"] for name, kw in conn.client.calls if name == "upsert"]
    return upserts[-1][0] if upserts else None


# --------------------------------------------------------------------------- B5 _make_point / insert


@pytest.mark.parametrize("doc", [
    row(content_with_weight="", content_ltks=""),
    row(content_with_weight="  \n"),
    blank(),
    blank(artifact_label="<br>"),
    blank(question_kwd=["", "<br>"]),
], ids=["empty", "whitespace", "markup_only", "markup_only_label", "blank_questions"])
def test_b5_a_chunk_row_without_evidence_text_has_no_vectors_and_the_marker(doc):
    point = make(Conn(), doc)
    assert point.vector == {}
    assert point.payload[TEXT_LEXICAL_GENERATION_FIELD] == TEXT_LEXICAL_GENERATION
    assert point.payload["content_with_weight"] == doc["content_with_weight"]


def test_b5_without_text_lexical_schema_no_marker_and_still_no_vectors():
    point = make(Conn(), blank(), lexical=False)
    assert point.vector == {}
    assert TEXT_LEXICAL_GENERATION_FIELD not in point.payload


@pytest.mark.parametrize("doc", [row(), blank(question_kwd=["What is shown?"]), blank(artifact_label="Figure 1")],
                         ids=["content", "question", "label"])
def test_b5_evidence_text_without_dense_is_missing_dense_vector(doc):
    """Preservation: a row with evidence text still needs its dense vector."""
    with pytest.raises(ValueError, match="missing_dense_vector"):
        make(Conn(), doc)


@pytest.mark.parametrize("extra", [{"q_4_vec": list(DENSE)}, {"q_sparse_vec": dict(SPARSE)}], ids=["dense", "sparse"])
def test_b5_a_vector_on_a_row_without_evidence_text_is_refused(extra):
    with pytest.raises(ValueError, match="unexpected_text_vector"):
        make(Conn(), blank(**extra))


def test_b5_a_mixed_batch_with_a_refused_row_upserts_nothing():
    conn = Conn()
    errors = conn.insert([row(id="c1", q_4_vec=list(DENSE)), blank(id="c2", q_4_vec=list(DENSE))], TEXT, "kb1")
    assert errors and "unexpected_text_vector" in errors[0]
    assert conn.client.calls == []


def test_b5_a_batch_with_a_row_without_evidence_text_inserts_and_logs_once(caplog):
    conn = Conn()
    caplog.set_level(logging.INFO, logger=LOGGER)
    errors = conn.insert([row(id="c1", q_4_vec=list(DENSE)), blank(id="c2")], TEXT, "kb1")
    assert errors == []
    name, kwargs = conn.client.calls[-1]
    assert name == "upsert"
    assert [p.vector == {} for p in kwargs["points"]] == [False, True]
    records = [r for r in caplog.records if r.name == LOGGER and "without text vectors" in r.getMessage()]
    assert len(records) == 1 and "without text vectors=1" in records[0].getMessage()


@pytest.mark.parametrize("doc", [
    {"id": "m1", "knowledge_graph_kwd": "kg_build_meta", "build_timestamp_flt": 1.0},
    {"id": "m2", "knowledge_graph_kwd": "doc_deleted", "deleted_doc_id": "d1"},
    {"id": "m3", "content_with_weight": "", "wiki_commit_kwd": "content"},
    {"id": "m4", "content_with_weight": "", "content_ltks": "", "compile_kwd": "wiki_page"},
    {"id": "m5", "content_with_weight": "", "content_ltks": "", "compile_kwd": "skill"},
], ids=["kg_build_meta", "doc_deleted", "no_content_ltks", "compile_wiki_page", "compile_skill"])
def test_b5_rows_that_are_not_chunk_rows_keep_missing_dense_vector(doc):
    """Preservation: a non-chunk row (no content_ltks, or a compiled row) without dense is refused, never ``{}``."""
    with pytest.raises(ValueError, match="missing_dense_vector"):
        make(Conn(), doc)


def test_b5_checkpoint_vision_and_metadata_are_unchanged():
    """Preservation: GraphRAG checkpoint zero vector, the metadata one-dimensional vector, vision vectors."""
    conn = Conn()
    checkpoint = make(conn, {"id": "g1", "knowledge_graph_kwd": "graph", "available_int": 0, "content_with_weight": "{}"})
    assert checkpoint.vector["dense"] == [0.0] * 4
    meta = make(conn, {"id": "x1", "meta_fields": {}}, index=META)
    assert meta.vector == {"dense": [0.0]}
    vision = make(conn, blank(**{VISION_DENSE_VECTOR_FIELD: [[0.1, 0.2]], VISION_LATE_VECTOR_FIELD: [[0.1, 0.2]]}),
                  index=VISION)
    assert VISION_DENSE_VECTOR_NAME in vision.vector
    with pytest.raises(ValueError, match="missing_vision_vector"):
        make(conn, blank(), index=VISION)


def test_b5_a_row_with_evidence_text_keeps_all_three_vectors():
    """Preservation."""
    point = make(Conn(), row(q_4_vec=list(DENSE), q_sparse_vec=dict(SPARSE)))
    assert set(point.vector) == {"dense", "sparse", TEXT_LEXICAL_VECTOR_NAME}


# --------------------------------------------------------------------------- B0 real Qdrant (in memory)


def test_b0_qdrant_stores_a_chunk_row_without_evidence_text_with_no_vectors_and_the_marker():
    client = QdrantClient(":memory:")
    client.create_collection(
        TEXT,
        vectors_config=QdrantConnection._named_vectors_config(4),
        sparse_vectors_config={"sparse": QdrantConnection._sparse_vector_params(),
                               TEXT_LEXICAL_VECTOR_NAME: QdrantConnection._sparse_vector_params()},
    )
    conn = Conn(client=client)
    errors = conn.insert([blank(id="c1"), row(id="c2", q_4_vec=list(DENSE), q_sparse_vec=dict(SPARSE))], TEXT, "kb1")
    assert errors == []
    ids = [QdrantConnection._to_qdrant_point_id(i) for i in ("c1", "c2")]
    records = {r.id: r for r in client.retrieve(TEXT, ids, with_payload=True, with_vectors=True)}
    without = records[ids[0]]
    assert (without.vector or {}) == {}
    assert without.payload[TEXT_LEXICAL_GENERATION_FIELD] == TEXT_LEXICAL_GENERATION
    assert set(records[ids[1]].vector) == {"dense", "sparse", TEXT_LEXICAL_VECTOR_NAME}


# --------------------------------------------------------------------------- B6 update()


def test_b6_a_blank_edit_writes_no_vectors():
    conn = Conn([stored(vector=full_vectors(), content_with_weight="Real text.", content_ltks="real text")])
    assert conn.update({"id": "c1"}, {"content_with_weight": "<br>", "content_ltks": ""}, TEXT, "kb1")
    point = written(conn)
    assert point.vector == {}
    assert point.payload[TEXT_LEXICAL_GENERATION_FIELD] == TEXT_LEXICAL_GENERATION


def test_b6_a_blank_edit_with_a_vector_patch_fails(caplog):
    conn = Conn([stored(vector=full_vectors(), content_with_weight="Real text.", content_ltks="real text")])
    caplog.set_level(logging.ERROR, logger=LOGGER)
    ok = conn.update({"id": "c1"}, {"content_with_weight": "<br>", "content_ltks": "", "q_4_vec": DENSE}, TEXT, "kb1")
    assert ok is False
    assert any("unexpected_text_vector" in r.getMessage() for r in caplog.records)
    assert conn.client.calls == []


def test_b6_unblank_with_a_patch_writes_three_vectors():
    conn = Conn([stored(content_with_weight="<br>", content_ltks="")])
    assert conn.update({"id": "c1"}, {"content_with_weight": "New text.", "content_ltks": "new text",
                                      "q_4_vec": DENSE, "q_sparse_vec": SPARSE}, TEXT, "kb1")
    vector = written(conn).vector
    assert set(vector) == {"dense", "sparse", TEXT_LEXICAL_VECTOR_NAME}
    assert vector["dense"] == DENSE
    assert list(vector["sparse"].indices) == SPARSE["indices"]


def test_b6_unblank_with_a_dense_only_patch_gets_an_empty_sparse_vector():
    conn = Conn([stored(content_with_weight="<br>", content_ltks="")])
    assert conn.update({"id": "c1"}, {"content_with_weight": "New text.", "content_ltks": "new text",
                                      "q_4_vec": DENSE}, TEXT, "kb1")
    vector = written(conn).vector
    assert set(vector) == {"dense", "sparse", TEXT_LEXICAL_VECTOR_NAME}
    assert list(vector["sparse"].indices) == []


def test_b6_unblank_without_a_patch_on_a_vectorless_row_fails():
    conn = Conn([stored(content_with_weight="<br>", content_ltks="")])
    assert conn.update({"id": "c1"}, {"content_with_weight": "New text.", "content_ltks": "new text"},
                       TEXT, "kb1") is False
    assert conn.client.calls == []


def test_b6_a_question_only_flip_to_blank_takes_the_vector_branch(caplog):
    conn = Conn([stored(vector=full_vectors(), content_with_weight="<br>", content_ltks="", question_kwd=["Why?"])])
    caplog.set_level(logging.INFO, logger=LOGGER)
    assert conn.update({"id": "c1"}, {"question_kwd": []}, TEXT, "kb1")
    assert written(conn).vector == {}
    assert any("lost evidence text=1" in r.getMessage() for r in caplog.records)


def test_b6_a_question_only_flip_to_evidence_takes_the_vector_branch():
    conn = Conn([stored(content_with_weight="<br>", content_ltks="")])
    assert conn.update({"id": "c1"}, {"question_kwd": ["Why?"], "q_4_vec": DENSE}, TEXT, "kb1")
    point = written(conn)
    assert point.vector["dense"] == DENSE
    assert TEXT_LEXICAL_VECTOR_NAME in point.vector


def test_b6_a_payload_only_edit_of_a_row_without_text_stays_payload_only():
    """Preservation."""
    conn = Conn([stored(content_with_weight="<br>", content_ltks="")])
    assert conn.update({"id": "c1"}, {"available_int": 0}, TEXT, "kb1")
    assert [name for name, _ in conn.client.calls] == ["overwrite_payload"]


def test_b6_a_non_chunk_text_row_without_dense_never_gets_a_fabricated_vector(caplog):
    conn = Conn([stored(knowledge_graph_kwd="kg_build_meta", content_with_weight="")])
    caplog.set_level(logging.ERROR, logger=LOGGER)
    assert conn.update({"id": "c1"}, {"content_with_weight": "x", "q_sparse_vec": SPARSE}, TEXT, "kb1") is False
    assert any("missing_dense_vector" in r.getMessage() for r in caplog.records)
    assert conn.client.calls == []


def test_b6_non_chunk_rows_keep_todays_behaviour():
    """Preservation: payload-only edits of a meta row, a non-chunk row blanked with a vector patch keeps its
    vectors, and the metadata index keeps its one-dimensional vector."""
    conn = Conn([stored(knowledge_graph_kwd="kg_build_meta", build_timestamp_flt=1.0)])
    assert conn.update({"id": "c1"}, {"build_timestamp_flt": 2.0}, TEXT, "kb1")
    assert [name for name, _ in conn.client.calls] == ["overwrite_payload"]
    conn = Conn([stored(vector=full_vectors(), content_with_weight="x")])
    assert conn.update({"id": "c1"}, {"content_with_weight": "", "q_4_vec": DENSE}, TEXT, "kb1")
    assert written(conn).vector["dense"] == DENSE
    conn = Conn([stored(vector={}, meta_fields={})])
    assert conn.update({"id": "c1"}, {"q_4_vec": [0.5]}, META, "kb1")
    assert written(conn).vector == {"dense": [0.5]}


def test_b6_wiki_page_sequence_keeps_its_dense_vector():
    """Preservation (review finding 4): a compiled wiki page is never a chunk row. ``update_wiki_page`` writes
    ``content_with_weight`` without re-embedding; clearing and refilling it must keep the dense vector."""
    conn = Conn([stored(vector=full_vectors(), compile_kwd="wiki_page", content_with_weight="Old page.",
                        content_ltks="old page")])
    for content in ("New page text.", "", "Refilled page."):
        assert conn.update({"id": "c1"}, {"content_with_weight": content}, TEXT, "kb1") is True, content
        point = next(iter(conn.stored.values()))
        assert point.payload["content_with_weight"] == content
        assert point.vector.get("dense") == DENSE, content


# --------------------------------------------------------------------------- B9 / B9b migrations


def _sv(*pairs):
    return models.SparseVector(indices=[i for i, _ in pairs], values=[v for _, v in pairs])


def _sparse_collection(points):
    client = QdrantClient(":memory:")
    client.create_collection(
        TEXT,
        vectors_config={"dense": models.VectorParams(size=2, distance=models.Distance.DOT)},
        sparse_vectors_config={"sparse": models.SparseVectorParams()},
    )
    client.upsert(TEXT, [models.PointStruct(id=pid, payload=payload, vector=vector) for pid, payload, vector in points])
    return client


def _sparse_of(client, pid):
    record = client.retrieve(TEXT, [pid], with_vectors=["sparse"])[0]
    return (record.vector or {}).get("sparse")


@pytest.mark.parametrize("recreate_missing", [False, True])
def test_b9_reencode_empties_without_evidence_text_and_never_recreates(recreate_missing):
    client = _sparse_collection([
        (1, {"docnm_kwd": "B.pdf", "content_with_weight": "<br>", "content_ltks": ""},
         {"dense": [1.0, 0.0], "sparse": _sv((5, 1.0))}),
        (2, {"docnm_kwd": "B.pdf", "content_with_weight": " ", "content_ltks": ""}, {"dense": [1.0, 0.0]}),
        (3, {"docnm_kwd": "B.pdf", "content_with_weight": "body text", "content_ltks": "body text"},
         {"dense": [1.0, 0.0], "sparse": _sv((5, 1.0))}),
    ])
    migrator = TextSparseSpaceMigrator(client, TEXT, TARGET, recreate_missing=recreate_missing)
    migrator.apply(writes_paused=True)
    assert _sparse_of(client, 1) is None
    assert _sparse_of(client, 2) is None
    text_sparse = _sparse_of(client, 3)
    assert text_sparse is not None and list(text_sparse.indices) and list(text_sparse.indices) != [5]
    migrator.verify()


def _stamped_collection(blank_sparse):
    """Points already stamped by a completed re-encode (both markers), so ``verify`` reads every vector."""
    stamps = {SPARSE_SPACE_FIELD: TARGET, SPARSE_RECREATED_FIELD: True}
    payload_text = {"docnm_kwd": "B.pdf", "content_with_weight": "body text", "content_ltks": "body text", **stamps}
    canonical = TokenSparseEmbeddingModel(vocab_size=TARGET).encode_queries(sparse_source_text(payload_text))[0]
    blank_vector = {"dense": [1.0, 0.0]}
    if blank_sparse is not None:
        blank_vector["sparse"] = blank_sparse
    return _sparse_collection([
        (1, {"docnm_kwd": "B.pdf", "content_with_weight": "<br>", "content_ltks": "", **stamps}, blank_vector),
        (2, payload_text, {"dense": [1.0, 0.0],
                           "sparse": models.SparseVector(indices=list(canonical.indices), values=list(canonical.values))}),
    ])


def test_b9_verify_raises_on_a_stored_sparse_vector_without_evidence_text():
    client = _stamped_collection(_sv((5, 1.0)))
    with pytest.raises(RuntimeError, match="point 1 has no evidence text but a sparse vector"):
        TextSparseSpaceMigrator(client, TEXT, TARGET).verify()


@pytest.mark.parametrize("blank_sparse", [_sv(), None], ids=["empty_indices", "absent"])
def test_b9_verify_passes_without_a_sparse_vector_on_a_row_without_evidence_text(blank_sparse):
    client = _stamped_collection(blank_sparse)
    TextSparseSpaceMigrator(client, TEXT, TARGET, recreate_missing=True).verify()


def test_b9b_lexical_backfill_stamps_only_the_marker_without_evidence_text():
    client = MagicMock()
    migrator = TextLexicalMigrator(client, TEXT, state_store=object(), vector_builder=lambda payload: _sv((7, 1.0)))
    migrator._backfill_point(SimpleNamespace(id="p1", payload={"content_with_weight": "<br>", "content_ltks": "",
                                                               "title_tks": "book"}))
    client.update_vectors.assert_not_called()
    assert client.set_payload.call_args.kwargs["points"] == ["p1"]
    assert client.set_payload.call_args.kwargs["payload"] == {TEXT_LEXICAL_GENERATION_FIELD: TEXT_LEXICAL_GENERATION}


@pytest.mark.parametrize("payload", [{"content_with_weight": "body", "content_ltks": "body"},
                                     {"content_with_weight": "{}"}], ids=["evidence", "not_a_chunk_row"])
def test_b9b_lexical_backfill_keeps_the_vector_otherwise(payload):
    """Preservation."""
    client = MagicMock()
    migrator = TextLexicalMigrator(client, TEXT, state_store=object(), vector_builder=lambda payload: _sv((7, 1.0)))
    migrator._backfill_point(SimpleNamespace(id="p2", payload=payload))
    client.update_vectors.assert_called_once()
    client.set_payload.assert_called_once()


# --------------------------------------------------------------------------- heading-prefix reconcile


def test_reconcile_expected_is_empty_for_a_markup_only_row_and_never_encodes():
    reconciler = HeadingPrefixSparseReconciler(MagicMock(), TEXT, TARGET)
    reconciler.model = MagicMock()
    reconciler.model.encode_queries.return_value = [_sv((1, 1.0))]
    expected = reconciler._expected({"docnm_kwd": "Book.pdf", "heading_prefix_kwd": "Chapter 3",
                                     "content_with_weight": "<table><tr><td> </td></tr></table>", "content_ltks": ""})
    assert list(expected.indices) == []
    reconciler.model.encode_queries.assert_not_called()


def test_reconcile_expected_encodes_a_row_with_evidence_text():
    """Preservation."""
    reconciler = HeadingPrefixSparseReconciler(MagicMock(), TEXT, TARGET)
    reconciler.model = MagicMock()
    reconciler.model.encode_queries.return_value = [_sv((1, 1.0))]
    expected = reconciler._expected({"docnm_kwd": "Book.pdf", "heading_prefix_kwd": "Chapter 3",
                                     "content_with_weight": "body", "content_ltks": "body"})
    assert list(expected.indices) == [1]
    reconciler.model.encode_queries.assert_called_once_with("Book.pdf\nChapter 3\nbody")


# --------------------------------------------------------------------------- migration script (new tool)

T1 = "ragflow_tenant1"
T2 = "ragflow_tenant2"
BLANK = {"content_with_weight": "<br>", "content_ltks": ""}


@pytest.fixture
def script():
    return importlib.import_module("scripts.migrate_pb3_text_vectors")


def _p(pid, payload, vector, kb="kb1", doc="d1"):
    return models.PointStruct(id=pid, payload={"kb_id": kb, "doc_id": doc, "docnm_kwd": "Book.pdf", **payload},
                              vector=vector)


@pytest.fixture
def store():
    client = QdrantClient(":memory:")
    dense = {"dense": models.VectorParams(size=2, distance=models.Distance.DOT)}
    client.create_collection(T1, vectors_config=dense, sparse_vectors_config={
        "sparse": models.SparseVectorParams(), TEXT_LEXICAL_VECTOR_NAME: models.SparseVectorParams()})
    client.create_collection(T2, vectors_config=dense, sparse_vectors_config={"sparse": models.SparseVectorParams()})
    client.create_collection(VISION, vectors_config=dense, sparse_vectors_config={"sparse": models.SparseVectorParams()})
    client.create_collection(META, vectors_config=dense)
    client.upsert(T1, [
        _p(1, BLANK, {"dense": [0.5, 0.25], "sparse": _sv((3, 1.5)), TEXT_LEXICAL_VECTOR_NAME: _sv((9, 2.0))}),
        _p(2, {**BLANK, "content_with_weight": ""}, {"dense": [0.75, 0.5]}, doc="d2"),
        _p(3, BLANK, {}),
        _p(4, BLANK, {"sparse": _sv()}),
        _p(5, {"content_with_weight": "", "content_ltks": "", "compile_kwd": "wiki_page"}, {"dense": [1.0, 0.0]}),
        _p(6, {"content_with_weight": "Real text.", "content_ltks": "real text"},
           {"dense": [0.0, 1.0], "sparse": _sv((4, 1.0)), TEXT_LEXICAL_VECTOR_NAME: _sv((8, 1.0))}),
        _p(7, {**BLANK, "question_kwd": ["<br>"]},
           {"dense": [0.25, 0.25], "sparse": _sv((2, 0.5)), TEXT_LEXICAL_VECTOR_NAME: _sv()}),
        _p(8, {"content_with_weight": ""}, {"dense": [1.0, 1.0]}),
    ])
    client.upsert(T2, [
        _p(11, BLANK, {"dense": [0.5, 0.5], "sparse": _sv((6, 1.0))}, kb="kb2"),
        _p(12, {"content_with_weight": "Real text.", "content_ltks": "real text"}, {"dense": [0.5, 0.5]}, kb="kb2"),
    ])
    client.upsert(VISION, [_p(21, BLANK, {"dense": [0.5, 0.5]})])
    client.upsert(META, [_p(31, BLANK, {"dense": [0.5, 0.5]})])
    return client


SELECTED = {T1: [1, 2, 7], T2: [11]}


def _state(client, collection, ids):
    return {r.id: (r.payload, r.vector or {}) for r in client.retrieve(collection, ids, with_payload=True,
                                                                         with_vectors=True)}


def _carried(vector):
    return {k: v for k, v in vector.items() if not (hasattr(v, "indices") and not list(v.indices))}


def test_script_dry_run_selects_exactly_the_vector_carrying_rows_without_evidence_text(script, store, tmp_path):
    selection = tmp_path / "sel.json"
    report = script.dry_run(store, str(selection), batch_size=2)
    assert report["counts"] == {T1: 3, T2: 1}
    rows = json.loads(selection.read_text())["rows"]
    assert {(r["collection"], r["id"]) for r in rows} == {(c, i) for c, ids in SELECTED.items() for i in ids}
    assert {r["doc_id"] for r in rows if r["id"] == 2} == {"d2"}


def test_script_dry_run_skips_a_row_without_kb_id_or_doc_id(script, store, tmp_path, capsys):
    # Review r1 (Low): the delete is scoped by kb_id and doc_id, so an unscoped row is reported, never selected.
    store.upsert(T1, [_p(41, BLANK, {"dense": [0.5, 0.5]}, doc=None), _p(42, BLANK, {"dense": [0.5, 0.5]}, kb="")])
    selection = tmp_path / "sel.json"
    script.dry_run(store, str(selection), [T1], batch_size=2)
    assert {r["id"] for r in json.loads(selection.read_text())["rows"]} == set(SELECTED[T1])
    err = capsys.readouterr().err
    assert '"id": 41' in err and '"id": 42' in err


def test_script_collection_vector_names_follow_the_schema(script, store):
    assert script.collection_vector_names(store, T1) == ["dense", "sparse", TEXT_LEXICAL_VECTOR_NAME]
    assert script.collection_vector_names(store, T2) == ["dense", "sparse"]


def test_script_apply_requires_writes_paused(script, store, tmp_path):
    selection = tmp_path / "sel.json"
    script.dry_run(store, str(selection))
    with pytest.raises(RuntimeError, match="writes_paused"):
        script.apply(store, str(selection), str(tmp_path / "b.jsonl"))
    with pytest.raises(RuntimeError, match="writes_paused"):
        script.restore(store, str(tmp_path / "b.jsonl"))


def test_script_apply_refuses_a_stale_predicate_digest(script, store, tmp_path):
    selection = tmp_path / "sel.json"
    script.dry_run(store, str(selection))
    data = json.loads(selection.read_text())
    data["predicate_sha256"] = "0" * 64
    selection.write_text(json.dumps(data))
    before = _state(store, T1, SELECTED[T1])
    with pytest.raises(RuntimeError, match="another version"):
        script.apply(store, str(selection), str(tmp_path / "b.jsonl"), writes_paused=True)
    assert _state(store, T1, SELECTED[T1]) == before


def test_script_apply_refuses_a_payload_changed_after_the_selection(script, store, tmp_path):
    selection = tmp_path / "sel.json"
    script.dry_run(store, str(selection))
    store.set_payload(T1, payload={"content_with_weight": " "}, points=[2], wait=True)  # still blank, new digest
    before = _state(store, T1, SELECTED[T1])
    with pytest.raises(RuntimeError, match="point 2 changed since the selection"):
        script.apply(store, str(selection), str(tmp_path / "b.jsonl"), batch_size=256, writes_paused=True)
    assert _state(store, T1, SELECTED[T1]) == before
    assert all(_carried(vector) for _payload, vector in before.values())


def test_script_apply_deletes_exactly_the_selection_and_restore_puts_it_back(script, store, tmp_path):
    selection, backup = tmp_path / "sel.json", tmp_path / "vectors.jsonl"
    script.dry_run(store, str(selection), batch_size=2)
    all_ids = {T1: [1, 2, 3, 4, 5, 6, 7, 8], T2: [11, 12]}
    before = {c: _state(store, c, ids) for c, ids in all_ids.items()}
    others = {VISION: _state(store, VISION, [21]), META: _state(store, META, [31])}

    report = script.apply(store, str(selection), str(backup), batch_size=2, writes_paused=True)
    assert report["deleted"] == {T1: 3, T2: 1}
    after = {c: _state(store, c, ids) for c, ids in all_ids.items()}
    for collection, ids in all_ids.items():
        for pid in ids:
            payload, vector = after[collection][pid]
            assert payload == before[collection][pid][0], (collection, pid)
            if pid in SELECTED[collection]:
                assert vector == {}, (collection, pid)
            else:
                assert vector == before[collection][pid][1], (collection, pid)
    assert {VISION: _state(store, VISION, [21]), META: _state(store, META, [31])} == others

    entries = [json.loads(line) for line in backup.read_text().splitlines()]
    assert {(e["collection"], e["id"]) for e in entries} == {(c, i) for c, ids in SELECTED.items() for i in ids}
    by_id = {e["id"]: e["vectors"] for e in entries}
    assert set(by_id[1]) == {"dense", "sparse", TEXT_LEXICAL_VECTOR_NAME}
    assert set(by_id[2]) == {"dense"}
    assert set(by_id[7]) == {"dense", "sparse"}  # the empty text_lexical is not carried
    assert set(by_id[11]) == {"dense", "sparse"}

    assert script.dry_run(store, str(tmp_path / "again.json"), batch_size=2)["counts"] == {}

    script.restore(store, str(backup), writes_paused=True)
    restored = {c: _state(store, c, ids) for c, ids in SELECTED.items()}
    for collection, ids in SELECTED.items():
        for pid in ids:
            assert restored[collection][pid][0] == before[collection][pid][0]
            assert _carried(restored[collection][pid][1]) == _carried(before[collection][pid][1]), (collection, pid)


def test_script_apply_refuses_to_overwrite_a_backup(script, store, tmp_path):
    selection, backup = tmp_path / "sel.json", tmp_path / "vectors.jsonl"
    script.dry_run(store, str(selection))
    backup.write_text("")
    with pytest.raises(RuntimeError, match="exists"):
        script.apply(store, str(selection), str(backup), writes_paused=True)


@pytest.mark.parametrize("argv", [
    ["--apply", "--selection", "sel.json", "--backup", "b.jsonl"],
    ["--restore", "b.jsonl"],
], ids=["apply", "restore"])
def test_script_main_refuses_writes_without_writes_paused(script, argv, capsys):
    with pytest.raises(SystemExit) as exc:
        script.main(argv)
    assert exc.value.code == 2
    assert "--writes-paused" in capsys.readouterr().err
