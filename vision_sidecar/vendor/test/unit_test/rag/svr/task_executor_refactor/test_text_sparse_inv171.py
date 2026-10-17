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

"""Invariant 171: every row the refactored executor writes carries its text sparse vector.

Upstream's refactored executor attached only dense vectors, so documents parsed by the default
executor were missing from the sparse half of hybrid retrieval. One canonical input at every
writer: ``sparse_source_text(row)`` of the row AS STORED, which is also what the inv-169
migration rebuilds from. Writers pinned here: ``EmbeddingService.embed_chunks``, the dataflow
path (after ``_process_chunks``), RAPTOR (list rows, tree row, PSI legacy rows), the tree rechunk
and the TOC row.

The pins run the REAL ``thread_pool_exec`` (a mocked one never runs the attach helper and would
keep a pin green with the fix deleted) and the REAL ``TokenSparseEmbeddingModel``.
"""

import json
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from rag.svr.task_executor_refactor.chunk_post_processor import rechunk_doc_by_tree
from rag.svr.task_executor_refactor.dataflow_service import DataflowService
from rag.svr.task_executor_refactor.embedding_service import EmbeddingService
from rag.svr.task_executor_refactor.raptor_service import RaptorService
from rag.svr.task_executor_refactor.task_handler import TaskHandler
from rag.utils import sparse_vector
from rag.utils.sparse_vector import SPARSE_VECTOR_FIELD, TokenSparseEmbeddingModel, sparse_source_text, sparse_vector_to_payload
from test.unit_test.rag.svr.task_executor_refactor.conftest import AsyncMockLimiter


class _SpyModel(TokenSparseEmbeddingModel):
    def __init__(self):
        super().__init__()
        self.inputs = []

    def encode(self, texts):
        self.inputs.extend(texts)
        return super().encode(texts)


@pytest.fixture
def spy():
    model = _SpyModel()
    with patch("rag.svr.task_executor_refactor.embedding_utils.get_sparse_embedding_model", return_value=model):
        yield model


def _expected(row):
    vectors, _ = TokenSparseEmbeddingModel().encode([sparse_source_text(row)])
    return sparse_vector_to_payload(vectors[0])


def _assert_canonical(rows):
    assert rows
    for row in rows:
        assert row[SPARSE_VECTOR_FIELD] == _expected(row)
        assert row[SPARSE_VECTOR_FIELD]["indices"]


class _DenseModel:
    max_length = 8192

    def encode(self, texts):
        return np.ones((len(texts), 4), dtype=np.float32), len(texts)


def _ctx():
    ctx = MagicMock()
    ctx.progress_cb = None
    ctx.embed_limiter = AsyncMockLimiter()
    ctx.has_canceled_func = MagicMock(return_value=False)
    return ctx


def _chunks():
    return [
        {"docnm_kwd": "Handbook.pdf", "content_with_weight": "plain body about gardens", "question_kwd": ["What grows in a garden?", "Which soil?"]},
        {"docnm_kwd": "Report.pdf", "content_with_weight": "<table><tbody><tr><td>alpha beta</td></tr></tbody></table>", "artifact_label": "Table 3"},
        {"docnm_kwd": "Blank.pdf", "content_with_weight": "   \n "},
    ]


def test_sparse_source_text_has_one_definition():
    from rag.utils import text_sparse_migration

    assert text_sparse_migration.sparse_source_text is sparse_vector.sparse_source_text


# --- embed_chunks -------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_pin_a_embed_chunks_attaches_canonical_sparse_on_every_doc(spy):
    docs = _chunks()
    await EmbeddingService(ctx=_ctx(), embedding_batch_size=2).embed_chunks(docs, _DenseModel())
    _assert_canonical(docs[:2])
    assert SPARSE_VECTOR_FIELD not in docs[2]  # no evidence text: no sparse vector (PB-3)
    assert len(docs) == 3


@pytest.mark.asyncio
async def test_pin_c_embed_chunks_input_is_the_migration_input(spy):
    docs = _chunks()
    await EmbeddingService(ctx=_ctx(), embedding_batch_size=2).embed_chunks(docs, _DenseModel())
    assert spy.inputs == [sparse_source_text(d) for d in docs if sparse_source_text(d)]
    assert spy.inputs[0] == "Handbook.pdf\nWhat grows in a garden?\nWhich soil?"  # question_kwd wins over content
    assert sparse_source_text(docs[2]) == ""  # whitespace-only: no evidence text, not encoded (PB-3)
    # artifact label first, markup stripped
    assert spy.inputs[1].startswith("Report.pdf\nTable 3") and "<" not in spy.inputs[1] and "alpha beta" in spy.inputs[1]


@pytest.mark.asyncio
async def test_pin_d_sparse_disabled_attaches_nothing_and_dense_is_unaffected():
    docs = _chunks()
    with patch("rag.svr.task_executor_refactor.embedding_utils.get_sparse_embedding_model", return_value=None):
        _, vector_size = await EmbeddingService(ctx=_ctx(), embedding_batch_size=2).embed_chunks(docs, _DenseModel())
    assert vector_size == 4
    for doc in docs:
        assert SPARSE_VECTOR_FIELD not in doc
    assert ["q_4_vec" in doc for doc in docs] == [True, True, False]  # whitespace-only: no vectors (PB-3)


# --- dataflow -----------------------------------------------------------------------------


async def _run_dataflow(task_context, pipeline_chunks):
    task_context._task["task_type"] = "dataflow"
    task_context._task["dataflow_id"] = "dataflow_test"
    task_context._task["tenant_id"] = "tenant_test"
    task_context._task["kb_id"] = "kb_test"
    task_context._task["doc_id"] = "doc_test"
    task_context._task["name"] = "Flow.pdf"
    task_context._write_interceptor = None

    @contextmanager
    def _bundle(*_a, **_k):
        yield _DenseModel()

    kb = MagicMock()
    kb.embd_id = "embd"
    kb.tenant_embd_id = None
    pipeline = MagicMock()
    pipeline.run = MagicMock()
    inserted = {}

    async def _insert(task_id, tenant_id, kb_id, chunks):
        inserted["chunks"] = chunks
        return True

    async def _run(*_a, **_k):
        return {"chunks": pipeline_chunks, "embedding_token_consumption": 0}

    pipeline.run = _run
    with (
        patch("rag.svr.task_executor_refactor.dataflow_service.UserCanvasService") as canvas,
        patch("rag.svr.task_executor_refactor.dataflow_service.Pipeline", return_value=pipeline),
        patch.object(DataflowService, "_get_kb_by_id", return_value=(True, kb)),
        patch("rag.svr.task_executor_refactor.dataflow_service.resolve_model_config", return_value=MagicMock()),
        patch("api.db.services.llm_service.LLMBundle", _bundle),
        patch.object(DataflowService, "_insert_chunks", side_effect=_insert),
        patch.object(DataflowService, "_update_document_metadata"),
        patch.object(DataflowService, "_record_pipeline_log"),
        patch("api.db.services.document_service.DocumentService.credit_task_chunks"),
    ):
        canvas.get_by_id.return_value = (True, MagicMock(dsl='{"id": "test"}'))
        await DataflowService(ctx=task_context, embedding_batch_size=2).run_dataflow()
    return inserted["chunks"]


@pytest.mark.asyncio
async def test_pin_b_dataflow_inserted_rows_carry_canonical_sparse(task_context, spy):
    """Processing rewrites docnm_kwd/content_with_weight/question_kwd, so the vector must be built after it."""
    rows = await _run_dataflow(
        task_context,
        [{"text": "alpha beta"}, {"text": "body", "questions": "Why alpha?\nWhy beta?"}, {"summary": "only a summary"}],
    )
    _assert_canonical(rows)
    assert all(r["docnm_kwd"] == "Flow.pdf" for r in rows)
    assert spy.inputs[0] == "Flow.pdf\nalpha beta"
    assert spy.inputs[1] == "Flow.pdf\nWhy alpha?\nWhy beta?"


@pytest.mark.asyncio
async def test_pin_b_dataflow_pipeline_embedded_rows_still_get_sparse(task_context, spy):
    rows = await _run_dataflow(task_context, [{"text": "alpha beta", "q_4_vec": [1.0, 1.0, 1.0, 1.0]}])
    _assert_canonical(rows)


@pytest.mark.asyncio
async def test_pin_d_dataflow_sparse_disabled(task_context):
    with patch("rag.svr.task_executor_refactor.embedding_utils.get_sparse_embedding_model", return_value=None):
        rows = await _run_dataflow(task_context, [{"text": "alpha beta"}])
    assert SPARSE_VECTOR_FIELD not in rows[0]
    assert "q_4_vec" in rows[0]


# --- RAPTOR -------------------------------------------------------------------------------


class _FakeRaptor:
    def __init__(self, *a, **k):
        pass

    async def __call__(self, raptor_input, seed, progress_cb, task_id, is_tree=False):
        if is_tree and _FakeRaptor.psi:
            raise NotImplementedError
        if is_tree:
            return {"text": "root summary", "children": []}, [(0, len(raptor_input))]
        n = len(raptor_input)
        return list(raptor_input) + [("Summary about gardens and soil", np.array([0.1, 0.2]), ["c1"], None)], [(0, n), (n, n + 1)]


def _raptor_ctx():
    ctx = MagicMock()
    ctx.name = "Book.pdf"
    ctx.id = "task1"
    ctx.kb_id = "kb"
    ctx.pagerank = 0
    return ctx


async def _generate_raptor(is_tree, psi=False):
    _FakeRaptor.psi = psi
    cfg = {"prompt": "p", "max_token": 100, "random_seed": 1}
    chunks = [("leaf text", np.array([0.1, 0.2]), "c1")]
    with patch("rag.advanced_rag.knowlege_compile.raptor.RecursiveAbstractiveProcessing4TreeOrganizedRetrieval", _FakeRaptor):
        res, _ = await RaptorService(_raptor_ctx())._generate_raptor(chunks, "doc1", cfg, MagicMock(), MagicMock(), "psi" if psi else "tree", "x", 1, {"doc1": {"name": "Book.pdf"}}, is_tree=is_tree)
    return res


@pytest.mark.asyncio
async def test_pin_raptor_list_rows_carry_canonical_sparse(spy):
    res = await _generate_raptor(is_tree=False)
    assert res[0]["raptor_kwd"] == "raptor"
    _assert_canonical(res)


@pytest.mark.asyncio
async def test_pin_raptor_tree_row_carries_canonical_sparse(spy):
    res = await _generate_raptor(is_tree=True)
    assert res[0]["raptor_kwd"] == "raptor_tree" and json.loads(res[0]["content_with_weight"])
    _assert_canonical(res)


@pytest.mark.asyncio
async def test_pin_raptor_psi_legacy_rows_carry_canonical_sparse(spy):
    res = await _generate_raptor(is_tree=True, psi=True)
    assert res[0]["raptor_kwd"] == "raptor"
    _assert_canonical(res)


@pytest.mark.asyncio
async def test_pin_d_raptor_sparse_disabled():
    with patch("rag.svr.task_executor_refactor.embedding_utils.get_sparse_embedding_model", return_value=None):
        res = await _generate_raptor(is_tree=False)
    assert SPARSE_VECTOR_FIELD not in res[0] and "q_2_vec" in res[0]


# --- tree rechunk -------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_pin_rechunk_merged_rows_carry_canonical_sparse(spy):
    handler = MagicMock()
    handler._task_context = MagicMock(tenant_id="t", kb_id="kb", doc_id="doc1")
    store = MagicMock()
    store.index_exist.return_value = True
    store.get_fields.return_value = {
        "a": {"doc_id": "doc1", "content_with_weight": "alpha first part", "docnm_kwd": "Book.pdf", "page_num_int": [1], "top_int": [0]},
        "b": {"doc_id": "doc1", "content_with_weight": "beta second part", "docnm_kwd": "Book.pdf", "page_num_int": [2], "top_int": [0]},
    }
    inserted = []
    store.insert.side_effect = lambda rows, *a, **k: inserted.extend(rows)
    tree = {"children": [{"source_chunk_ids": ["a"]}, {"source_chunk_ids": ["b"]}]}
    with patch("rag.svr.task_executor_refactor.chunk_post_processor.settings") as settings:
        settings.docStoreConn = store
        await rechunk_doc_by_tree(handler, tree, "tpl", _DenseModel())
    assert len(inserted) == 1 and inserted[0]["rechunk_kwd"] == "tree"
    assert "alpha first part" in inserted[0]["content_with_weight"]
    _assert_canonical(inserted)


# --- dataset structure merger -------------------------------------------------------------


@pytest.mark.asyncio
async def test_pin_structure_merger_entity_and_relation_rows_carry_canonical_sparse(spy):
    from rag.svr.task_executor_refactor.dataset_structure_merger import _merge_bucket, _merge_relations

    entities = [{"content_with_weight": json.dumps({"name": "Apple Inc", "type": "org", "description": "A tech company."}), "source_chunk_ids": ["c1"], "doc_id": "docA"}]
    relations = [{"content_with_weight": json.dumps({"from": "apple", "to": "iphone", "type": "produces"}), "source_chunk_ids": ["c1"], "doc_id": "docA"}]
    entity_rows = await _merge_bucket("tenant1", "kb1", "compile1", None, entities, None)
    relation_rows = await _merge_relations("tenant1", "kb1", "compile1", None, relations, None)

    assert entity_rows[0]["knowledge_graph_kwd"] == "entity" and relation_rows[0]["knowledge_graph_kwd"] == "relation"
    _assert_canonical(entity_rows)
    _assert_canonical(relation_rows)


@pytest.mark.asyncio
async def test_pin_d_structure_merger_sparse_disabled():
    from rag.svr.task_executor_refactor.dataset_structure_merger import _merge_bucket

    entities = [{"content_with_weight": json.dumps({"name": "Apple Inc", "type": "org"}), "source_chunk_ids": ["c1"], "doc_id": "docA"}]
    with patch("rag.svr.task_executor_refactor.embedding_utils.get_sparse_embedding_model", return_value=None):
        rows = await _merge_bucket("tenant1", "kb1", "compile1", None, entities, None)
    assert SPARSE_VECTOR_FIELD not in rows[0]


# --- TOC ----------------------------------------------------------------------------------


def test_pin_toc_row_recomputes_inherited_sparse(spy):
    ctx = MagicMock(tenant_id="t", llm_id="l", language="en")
    last = {"id": "chunk_0", "content_with_weight": "apples and orchards", "doc_id": "doc_1", "docnm_kwd": "Doc.pdf", "page_num_int": [1], "top_int": [0], "q_4_vec": [1.0, 1.0, 1.0, 1.0]}
    last[SPARSE_VECTOR_FIELD] = _expected(last)
    stale = dict(last[SPARSE_VECTOR_FIELD])

    def _run(coro):
        coro.close()
        return [{"chunk_id": "0", "title": "Section 1"}]

    with (
        patch("rag.svr.task_executor_refactor.task_handler.resolve_model_config"),
        patch("rag.svr.task_executor_refactor.task_handler.LLMBundle"),
        patch("rag.svr.task_executor_refactor.task_handler.asyncio.run", side_effect=_run),
    ):
        row = TaskHandler._build_toc(ctx, [last], MagicMock())
    assert row["toc_kwd"] == "toc"
    _assert_canonical([row])
    assert row[SPARSE_VECTOR_FIELD] != stale
    assert last[SPARSE_VECTOR_FIELD] == stale  # the source chunk is untouched


def test_pin_d_toc_sparse_disabled():
    ctx = MagicMock(tenant_id="t", llm_id="l", language="en")
    last = {"id": "c", "content_with_weight": "x", "doc_id": "d", "page_num_int": [1], "top_int": [0], "q_4_vec": [1.0] * 4}

    def _run(coro):
        coro.close()
        return [{"chunk_id": "0", "title": "S"}]

    with (
        patch("rag.svr.task_executor_refactor.task_handler.resolve_model_config"),
        patch("rag.svr.task_executor_refactor.task_handler.LLMBundle"),
        patch("rag.svr.task_executor_refactor.task_handler.asyncio.run", side_effect=_run),
        patch("rag.svr.task_executor_refactor.embedding_utils.get_sparse_embedding_model", return_value=None),
    ):
        row = TaskHandler._build_toc(ctx, [last], MagicMock())
    assert SPARSE_VECTOR_FIELD not in row
