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

"""Invariant 172 (C): heading-prefixed points and the remaining ordinary-text writers are canonical.

Real ``thread_pool_exec`` and the real ``TokenSparseEmbeddingModel`` (see test_text_sparse_inv171).
"""

from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from rag.svr.task_executor_refactor import artifact_enrichment as ae
from rag.utils.sparse_vector import SPARSE_VECTOR_FIELD, TokenSparseEmbeddingModel, sparse_source_text, sparse_vector_to_payload


@pytest.fixture(autouse=True)
def _real_sparse_space():
    with patch("rag.svr.task_executor_refactor.embedding_utils.get_sparse_embedding_model", return_value=TokenSparseEmbeddingModel()):
        yield


def _expected(row):
    vectors, _ = TokenSparseEmbeddingModel().encode([sparse_source_text(row)])
    return sparse_vector_to_payload(vectors[0])


# --- heading-prefix re-embed --------------------------------------------------------------


class _Store:
    def __init__(self, points):
        self.points = {p["id"]: dict(p) for p in points}

    async def get_point(self, cid):
        p = self.points.get(cid)
        return dict(p) if p is not None else None

    async def write_point(self, point):
        self.points[point["id"]] = dict(point)
        return []


async def _recompute(embed_text, evidence=None):
    return {"content_ltks": embed_text.lower(), "content_sm_ltks": embed_text.lower(), "q_8_vec": [float(len(embed_text))]}


def _heading_chunks():
    import test.unit_test.rag.svr.task_executor_refactor.test_artifact_enrichment as t

    return [t._heading("h1", 1, "Methods"), t._body("b1", 2, "We sampled sites.")]


@pytest.mark.asyncio
async def test_reembed_apply_writes_the_canonical_prefixed_sparse_vector():
    store = _Store([{"id": "b1", "doc_id": "d1", "docnm_kwd": "Book.pdf", "content_with_weight": "We sampled sites.", "heading_prefix_kwd": ""}])
    applied, _, _ = await ae.reembed_heading_prefixes(
        ordered_chunks=_heading_chunks(), doc_id="d1", enabled=True,
        get_point=store.get_point, write_point=store.write_point, recompute_embed=_recompute)
    assert applied == 1
    point = store.points["b1"]
    assert point["heading_prefix_kwd"] == "Methods"
    assert point[SPARSE_VECTOR_FIELD] == _expected(point)
    assert sparse_source_text(point) == "Book.pdf\nMethods\nWe sampled sites."


@pytest.mark.asyncio
async def test_reembed_rollback_writes_the_canonical_bare_sparse_vector():
    chunks = _heading_chunks()
    chunks[1]["heading_prefix_kwd"] = "Methods"
    stale = _expected({"docnm_kwd": "Book.pdf", "content_with_weight": "We sampled sites.", "heading_prefix_kwd": "Methods"})
    store = _Store([{"id": "b1", "doc_id": "d1", "docnm_kwd": "Book.pdf", "content_with_weight": "We sampled sites.", "heading_prefix_kwd": "Methods", SPARSE_VECTOR_FIELD: stale}])
    _, rolled, _ = await ae.reembed_heading_prefixes(
        ordered_chunks=chunks, doc_id="d1", enabled=False,
        get_point=store.get_point, write_point=store.write_point, recompute_embed=_recompute)
    assert rolled == 1
    point = store.points["b1"]
    assert point["heading_prefix_kwd"] == ""
    assert point[SPARSE_VECTOR_FIELD] == _expected(point) != stale


@pytest.mark.asyncio
async def test_reembed_sparse_disabled_writes_no_sparse_vector():
    store = _Store([{"id": "b1", "doc_id": "d1", "docnm_kwd": "Book.pdf", "content_with_weight": "We sampled sites.", "heading_prefix_kwd": ""}])
    with patch("rag.svr.task_executor_refactor.embedding_utils.get_sparse_embedding_model", return_value=None):
        await ae.reembed_heading_prefixes(
            ordered_chunks=_heading_chunks(), doc_id="d1", enabled=True,
            get_point=store.get_point, write_point=store.write_point, recompute_embed=_recompute)
    assert SPARSE_VECTOR_FIELD not in store.points["b1"]


# --- legacy task_executor.run_dataflow ------------------------------------------------------


class _Limiter:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class _Dense:
    max_length = 8192

    def encode(self, texts):
        return np.ones((len(texts), 4), dtype=np.float32), len(texts)


@pytest.mark.asyncio
async def test_legacy_run_dataflow_attaches_the_canonical_sparse_vector_after_stored_fields():
    from rag.svr import task_executor as te

    inserted = {}

    async def _insert(task_id, tenant_id, kb_id, chunks, progress_cb, **_kw):
        inserted["chunks"] = chunks
        return True

    async def _run(*_a, **_k):
        return {"chunks": [{"text": "alpha beta"}, {"text": "body", "questions": "Why alpha?\nWhy beta?"}], "embedding_token_consumption": 0}

    pipeline = MagicMock()
    pipeline.run = _run
    kb = MagicMock(embd_id="e", tenant_embd_id=None)

    task ={"id": "t1", "tenant_id": "ten", "kb_id": "kb", "doc_id": "doc", "dataflow_id": "df", "task_type": "dataflow", "name": "Flow.pdf", "language": "English"}
    with (
        patch("api.db.services.canvas_service.UserCanvasService.get_by_id", return_value=(True, MagicMock(dsl="{}"))),
        patch("rag.flow.pipeline.Pipeline", return_value=pipeline),
        patch.object(te.KnowledgebaseService, "get_by_id", return_value=(True, kb)),
        patch.object(te, "resolve_model_config", return_value=MagicMock()),
        patch.object(te, "LLMBundle", return_value=_Dense()),
        patch.object(te, "embed_limiter", _Limiter()),
        patch.object(te, "insert_chunks", side_effect=_insert),
        patch.object(te, "set_progress"),
        patch.object(te.DocumentService, "credit_task_chunks", return_value=None),
        patch.object(te.PipelineOperationLogService, "create", return_value=None),
    ):
        await te.run_dataflow(task)

    rows = inserted["chunks"]
    assert len(rows) == 2
    for row in rows:
        assert row["docnm_kwd"] == "Flow.pdf"
        assert row[SPARSE_VECTOR_FIELD] == _expected(row)
    assert sparse_source_text(rows[1]) == "Flow.pdf\nWhy alpha?\nWhy beta?"


# --- API-side writers ------------------------------------------------------------------------


class _SparseBundle:
    """What LLMBundle exposes: document-side sparse encoding through the real token model."""

    def supports_sparse(self):
        return True

    def encode_sparse(self, texts):
        return TokenSparseEmbeddingModel().encode(texts)


def test_chunk_api_create_encodes_the_canonical_row():
    from api.apps.restful_apis import chunk_api

    d = {"docnm_kwd": "Book.pdf", "content_with_weight": "<b>body</b>", "question_kwd": ["why?"]}
    chunk_api._attach_chunk_sparse_vector(_SparseBundle(), d)
    assert d[SPARSE_VECTOR_FIELD] == _expected(d)
    assert sparse_source_text(d) == "Book.pdf\nwhy?"


def test_chunk_api_edit_encodes_the_stored_payload_merged_with_the_update():
    from api.apps.restful_apis import chunk_api

    stored = {"docnm_kwd": "Book.pdf", "content_with_weight": "old", "heading_prefix_kwd": "Chapter 3", "artifact_label": "Figure 2"}
    d = {"id": "c1", "content_with_weight": "edited body"}
    chunk_api._attach_chunk_sparse_vector(_SparseBundle(), d, stored=stored)
    merged = {**stored, **d}
    assert d[SPARSE_VECTOR_FIELD] == _expected(merged)
    assert sparse_source_text(merged) == "Book.pdf\nFigure 2\nChapter 3\nedited body"  # surviving heading honoured


def test_doc_upload_and_parse_attaches_the_canonical_sparse_vector():
    from api.db.services import document_service as ds

    inserted = []
    kb = MagicMock(id="kb", tenant_id="ten", tenant_embd_id=None, embd_id="e", language="English", parser_id="naive")
    files = [({"id": "doc1", "name": "Up.pdf", "parser_id": "naive"}, b"blob")]
    chunk_out = [{"content_with_weight": "alpha beta", "content_ltks": "alpha beta"}]

    class _Dense:
        def encode(self, texts):
            return np.ones((len(texts), 4), dtype=np.float32), len(texts)

    store = MagicMock()
    store.index_exist.return_value = True
    store.insert.side_effect = lambda rows, *a, **k: inserted.extend(rows) or []
    # The REAL module is imported: doc_upload_and_parse imports MindMapExtractor unguarded, and it used a
    # path that no longer exists (rag.graphrag.general.*), so the function raised ModuleNotFoundError
    # before indexing anything. Only the LLM call is replaced; its failure is one the function tolerates.
    with (
        patch(
            "rag.advanced_rag.knowlege_compile.mind_map_extractor.MindMapExtractor.__call__",
            side_effect=RuntimeError("no mind map in this test"),
        ),
        patch("api.db.services.conversation_service.ConversationService.get_by_id", return_value=(True, MagicMock(dialog_id="dlg"))),
        patch("api.db.services.dialog_service.DialogService.get_by_id", return_value=(True, MagicMock(kb_ids=["kb"]))),
        patch.object(ds.KnowledgebaseService, "get_by_id", return_value=(True, kb)),
        patch("api.db.joint_services.tenant_model_service.get_model_config_by_type_and_name", return_value=MagicMock()),
        patch("api.db.joint_services.tenant_model_service.get_tenant_default_model_by_type", return_value=MagicMock()),
        patch("api.db.services.llm_service.LLMBundle", side_effect=[_Dense(), MagicMock()]),
        patch("api.db.services.file_service.FileService.upload_document", return_value=([], files)),
        patch("api.db.services.user_service.TenantService.get_by_id", return_value=(True, MagicMock())),
        patch("rag.app.naive.chunk", MagicMock(return_value=chunk_out)),
        patch.object(ds.DocumentService, "increment_chunk_num"),
        patch.object(ds.settings, "docStoreConn", store, create=True),
    ):
        ds.doc_upload_and_parse("conv", [MagicMock()], "user")

    rows = [r for r in inserted if r.get("doc_id") == "doc1" and "mind_map" != r.get("knowledge_graph_kwd")]
    assert rows, inserted
    for row in rows:
        assert row[SPARSE_VECTOR_FIELD] == _expected(row)


def test_embedding_utils_attach_overwrites_an_inherited_vector_and_rejects_nothing_else():
    from rag.svr.task_executor_refactor.embedding_utils import EmbeddingUtils

    row = {"docnm_kwd": "Book.pdf", "content_with_weight": "new text", SPARSE_VECTOR_FIELD: _expected({"docnm_kwd": "Book.pdf", "content_with_weight": "old text"})}
    EmbeddingUtils.attach_sparse_vectors([row])
    assert row[SPARSE_VECTOR_FIELD] == _expected(row)
    assert row[SPARSE_VECTOR_FIELD] != _expected({"docnm_kwd": "Book.pdf", "content_with_weight": "old text"})
