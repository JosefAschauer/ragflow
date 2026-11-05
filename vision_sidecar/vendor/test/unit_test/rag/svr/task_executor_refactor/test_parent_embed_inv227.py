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
"""Invariant 227 (Go-lab register RC-11, decision D-B3 "embed parents"): a parent ("mother") row carries a dense
vector so Qdrant stores it. The four embed sites (standard and dataflow, both executors) encode each parent text with
the children's formula and carry the vector on the children under ``MOTHER_VECTOR_FIELD``; the one builder
``ChunkService._create_mother_chunks`` gives it to the parent, marks the parent with ``mom_kwd`` and pops the key from
every row. The document toggle and the chunk list exclude ``mom_kwd``. Design:
``docs/develop/audits/prodbug_round4_20261025/design_RC11.md``."""

import ast
import asyncio
import copy
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from unittest.mock import MagicMock

import numpy as np
import pytest

from rag.svr.task_executor_refactor import chunk_service as chunk_service_module
from rag.svr.task_executor_refactor.chunk_service import ChunkService
from rag.svr.task_executor_refactor.embedding_utils import (
    MOTHER_VECTOR_FIELD,
    attach_mother_vectors,
    mother_embedding_text,
    mother_texts_to_embed,
)
from rag.utils.chunk_identity import MOTHER_KIND, MOTHER_KIND_FIELD, mother_chunk_id

REPO_ROOT = Path(__file__).resolve().parents[5]
PARENT = "the parent text"
OTHER = "another parent"


class Dense:
    """Vector = [len(text), 1, 1, 1]; records every encode call."""

    max_length = 8192

    def __init__(self):
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def encode(self, texts):
        self.calls.append(list(texts))
        return np.array([[float(len(t)), 1.0, 1.0, 1.0] for t in texts], dtype=np.float32), len(texts)

    def supports_sparse(self):
        return False


class Limiter:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


def run(coro):
    return asyncio.run(coro)


def dense_keys(row):
    return [k for k in row if k.startswith("q_") and k.endswith("_vec")]


def encoded(model):
    return [t for call in model.calls for t in call]


def blended(text, title="Book.pdf", weight=0.1):
    return (weight * np.array([len(title), 1, 1, 1]) + (1 - weight) * np.array([len(text), 1, 1, 1])).tolist()


def standard_children():
    return [
        {"id": "c1", "doc_id": "d1", "docnm_kwd": "Book.pdf", "content_with_weight": "child one", "mom_with_weight": PARENT},
        {"id": "c2", "doc_id": "d1", "docnm_kwd": "Book.pdf", "content_with_weight": "child two", "mom_with_weight": PARENT},
        {"id": "c3", "doc_id": "d1", "docnm_kwd": "Book.pdf", "content_with_weight": "child three", "mom_with_weight": OTHER},
    ]


# --- helpers ---------------------------------------------------------------------------------------------


def test_parent_texts_are_distinct_in_first_seen_order_and_skip_carried_ones():
    rows = standard_children() + [{"id": "c4", "content_with_weight": "plain"}]
    assert mother_texts_to_embed(rows) == [PARENT, OTHER]
    rows[0][MOTHER_VECTOR_FIELD] = [9.0]
    assert mother_texts_to_embed(rows) == [OTHER], "a parent a sibling already carries a vector for is not re-encoded"
    assert mother_texts_to_embed([{"id": "x", "mom": "dataflow parent"}]) == ["dataflow parent"]


def test_attach_puts_the_vector_on_every_child_of_the_parent_and_keeps_a_carried_one():
    rows = standard_children()
    rows[1][MOTHER_VECTOR_FIELD] = [7.0]
    attach_mother_vectors(rows, [PARENT, OTHER], np.array([[1.0], [2.0]]))
    assert [r[MOTHER_VECTOR_FIELD] for r in rows] == [[1.0], [7.0], [2.0]]
    with pytest.raises(ValueError):
        attach_mother_vectors(rows, [PARENT], np.array([[1.0], [2.0]]))


def test_the_standard_parent_text_follows_the_childrens_rule_and_never_comes_out_empty():
    assert mother_embedding_text("<b>bold</b> text") == "bold text"
    empty_table = "<table><tr><td></td></tr></table>"
    assert mother_embedding_text(empty_table) == empty_table, "a stored parent always takes a vector"


# --- builder ---------------------------------------------------------------------------------------------


def test_the_builder_gives_the_parent_its_vector_and_marker_and_pops_the_key_from_every_row():
    rows = standard_children() + [{"id": "c4", "doc_id": "d1", "content_with_weight": "plain", MOTHER_VECTOR_FIELD: [5.0]}]
    attach_mother_vectors(rows, [PARENT, OTHER], np.array([[1.0, 2.0], [3.0, 4.0]]))
    mothers = ChunkService._create_mother_chunks(rows)
    assert [m["id"] for m in mothers] == [mother_chunk_id(PARENT, "d1"), mother_chunk_id(OTHER, "d1")]
    assert [m["q_2_vec"] for m in mothers] == [[1.0, 2.0], [3.0, 4.0]]
    for m in mothers:
        assert m[MOTHER_KIND_FIELD] == MOTHER_KIND and m["available_int"] == 0
        assert "content_ltks" not in m and MOTHER_VECTOR_FIELD not in m
    assert all(MOTHER_VECTOR_FIELD not in r for r in rows), "the transient key reached a stored row"
    assert [r.get("mom_id") for r in rows] == [mothers[0]["id"], mothers[0]["id"], mothers[1]["id"], None]


def test_the_parent_takes_a_later_siblings_vector_when_the_first_carries_none():
    rows = standard_children()[:2]
    rows[1][MOTHER_VECTOR_FIELD] = [6.0, 6.0]
    (mother,) = ChunkService._create_mother_chunks(rows)
    assert mother["q_2_vec"] == [6.0, 6.0]


def test_a_parent_no_child_carries_a_vector_for_is_written_without_one():
    (mother,) = ChunkService._create_mother_chunks(standard_children()[:2])
    assert dense_keys(mother) == [], "inv-198 backstop: Qdrant refuses it and the task fails loudly"


def test_qdrant_stores_the_embedded_parent_and_still_refuses_a_vectorless_one():
    from rag.utils.qdrant_conn import QdrantConnection

    conn = QdrantConnection.__new__(QdrantConnection)
    conn._is_metadata_index = lambda name: False
    conn._is_vision_index = lambda name: False
    conn._collection_dense_size = lambda name: 4
    rows = standard_children()[:1]
    attach_mother_vectors(rows, [PARENT], np.array([[1.0, 2.0, 3.0, 4.0]]))
    (mother,) = ChunkService._create_mother_chunks(rows)
    conn._make_point("idx", mother, "kb1")
    (bare,) = ChunkService._create_mother_chunks(standard_children()[:1])
    with pytest.raises(ValueError, match="missing_dense_vector"):
        conn._make_point("idx", bare, "kb1")


# --- standard embed sites --------------------------------------------------------------------------------


def _embedding_service():
    from rag.svr.task_executor_refactor.embedding_service import EmbeddingService

    ctx = SimpleNamespace(id="task-1", progress_cb=None, embed_limiter=Limiter(), has_canceled_func=lambda _id: False)
    return EmbeddingService(ctx=ctx, embedding_batch_size=2)


def _legacy():
    with mock.patch.object(sys, "argv", ["task_executor"]):
        from rag.svr import task_executor
    return task_executor


@pytest.fixture(autouse=True)
def _no_sparse():
    with mock.patch("rag.svr.task_executor_refactor.embedding_utils.get_sparse_embedding_model", return_value=None):
        yield


def _standard_embedders():
    def refactored(rows, model):
        return run(_embedding_service().embed_chunks(rows, model, {}))

    def legacy(rows, model):
        return run(_legacy().embedding(rows, model, {}, lambda **_k: None))

    return [pytest.param(refactored, id="refactored"), pytest.param(legacy, id="legacy")]


@pytest.mark.parametrize("embed", _standard_embedders())
def test_standard_embedding_encodes_each_parent_once_with_the_childrens_title_blend(embed):
    model = Dense()
    rows = standard_children()
    embed(rows, model)
    parent_inputs = [mother_embedding_text(PARENT), mother_embedding_text(OTHER)]
    assert sum(encoded(model).count(t) for t in parent_inputs) == 2, "each distinct parent text is encoded once"
    assert rows[0][MOTHER_VECTOR_FIELD] == rows[1][MOTHER_VECTOR_FIELD] == pytest.approx(blended(parent_inputs[0]))
    assert rows[2][MOTHER_VECTOR_FIELD] == pytest.approx(blended(parent_inputs[1]))
    assert rows[0]["q_4_vec"] == pytest.approx(blended("child one")), "children keep their own vectors"


@pytest.mark.parametrize("embed", _standard_embedders())
def test_standard_embedding_without_parents_makes_no_extra_encode(embed):
    model = Dense()
    rows = [{k: v for k, v in r.items() if k != "mom_with_weight"} for r in standard_children()]
    embed(rows, model)
    assert sorted(encoded(model)) == sorted(["Book.pdf", "child one", "child two", "child three"])
    assert all(MOTHER_VECTOR_FIELD not in r for r in rows)


# --- dataflow embed sites --------------------------------------------------------------------------------


def _dataflow_embedders():
    def refactored(rows, model):
        from rag.svr.task_executor_refactor import dataflow_service as dfs

        ds = dfs.DataflowService.__new__(dfs.DataflowService)
        ds._task_context = SimpleNamespace(doc_id="d1", kb_id="kb1", tenant_id="t1", name="Book.pdf",
                                           embed_limiter=Limiter(), progress_cb=lambda **_k: None)
        ds._embedding_batch_size = 2
        built = []

        def bundle(*_a, **_k):
            built.append(model)
            return model

        with (
            mock.patch.object(dfs.DataflowService, "_get_kb_by_id", classmethod(lambda cls, kb: (True, SimpleNamespace(embd_id="e@x@F", tenant_embd_id=None)))),
            mock.patch.object(dfs, "resolve_model_config", lambda *a, **k: {}),
            mock.patch("api.db.services.llm_service.LLMBundle", bundle),
            mock.patch.object(dfs.DataflowService, "_progress", lambda self, **k: None),
        ):
            out, _ = run(ds._embed_chunks(rows, 0))
        assert out is rows
        return bool(built)

    def legacy(rows, model):
        ex = _legacy()
        if not (ex.dataflow_chunks_to_embed(rows) or ex.mother_texts_to_embed(rows)):  # run_dataflow's gate
            return False
        with mock.patch.object(ex, "set_progress", lambda *a, **k: None):
            run(ex.embed_dataflow_chunks("t1", rows, model))
        return True

    return [pytest.param(refactored, id="refactored"), pytest.param(legacy, id="legacy")]


def _dataflow_rows(pre_embedded, with_parent):
    rows = [{"id": "a", "text": "first child"}, {"id": "b", "text": "second child"}]
    for r in rows:
        if pre_embedded:
            r["q_4_vec"] = [0.0, 0.0, 0.0, 0.0]
        if with_parent:
            r["mom"] = PARENT
    return rows


def test_the_legacy_run_dataflow_gate_admits_parents():
    fn = _function("rag/svr/task_executor.py", "run_dataflow")
    gates = [ast.unparse(n.test) for n in ast.walk(fn) if isinstance(n, ast.If) and "dataflow_chunks_to_embed" in ast.unparse(n.test)]
    assert gates == ["dataflow_chunks_to_embed(chunks) or mother_texts_to_embed(chunks)"]


@pytest.mark.parametrize("embed", _dataflow_embedders())
def test_dataflow_encodes_the_parent_plainly(embed):
    model = Dense()
    rows = _dataflow_rows(pre_embedded=False, with_parent=True)
    assert embed(rows, model)
    assert encoded(model).count(PARENT) == 1
    assert rows[0][MOTHER_VECTOR_FIELD] == rows[1][MOTHER_VECTOR_FIELD] == [float(len(PARENT)), 1.0, 1.0, 1.0]


@pytest.mark.parametrize("embed", _dataflow_embedders())
def test_dataflow_with_pre_embedded_children_still_builds_the_model_for_the_parent(embed):
    model = Dense()
    rows = _dataflow_rows(pre_embedded=True, with_parent=True)
    assert embed(rows, model), "the parent needs the model even when every child arrives with a vector"
    assert encoded(model) == [PARENT]
    assert rows[0]["q_4_vec"] == [0.0, 0.0, 0.0, 0.0]
    assert rows[1][MOTHER_VECTOR_FIELD] == [float(len(PARENT)), 1.0, 1.0, 1.0]


def test_legacy_dataflow_reports_the_parent_dimension_when_only_parents_were_encoded():
    ex = _legacy()
    with mock.patch.object(ex, "set_progress", lambda *a, **k: None):
        tokens, size = run(ex.embed_dataflow_chunks("t1", _dataflow_rows(pre_embedded=True, with_parent=True), Dense()))
    assert (tokens, size) == (1, 4)


@pytest.mark.parametrize("embed", _dataflow_embedders())
def test_dataflow_children_needing_vectors_without_parent_encode_no_parent(embed):
    model = Dense()
    rows = _dataflow_rows(pre_embedded=False, with_parent=False)
    assert embed(rows, model)
    assert sorted(encoded(model)) == ["first child", "second child"]
    assert all(MOTHER_VECTOR_FIELD not in r for r in rows)


@pytest.mark.parametrize("embed", _dataflow_embedders())
def test_dataflow_pre_embedded_without_parent_builds_no_model(embed):
    model = Dense()
    assert not embed(_dataflow_rows(pre_embedded=True, with_parent=False), model)
    assert model.calls == []


# --- writers ---------------------------------------------------------------------------------------------


def _ctx():
    return SimpleNamespace(
        id="task-1", doc_id="d1", tenant_id="t-1", kb_id="kb-1",
        write_interceptor=None, has_canceled_func=lambda _task_id: False,
        progress_cb=MagicMock(), recording_context=MagicMock(),
    )


def _writer(monkeypatch):
    monkeypatch.setattr(chunk_service_module.TaskService, "get_by_id", lambda _id: (True, SimpleNamespace(chunk_ids="")))
    monkeypatch.setattr(chunk_service_module.TaskService, "update_chunk_ids", lambda *_args: None)
    monkeypatch.setattr(chunk_service_module.settings, "docStoreConn", SimpleNamespace(), raising=False)
    service = ChunkService(ctx=_ctx())
    monkeypatch.setattr(service, "_apply_document_availability", lambda _chunks: None)
    stored = []

    async def _store(chunks, *_args, **_kwargs):
        stored.extend(copy.deepcopy(chunks))
        return []

    monkeypatch.setattr(service, "_intercept_doc_store_insert", _store)
    return service, stored


async def _fake_toc(_texts, _mdl, _cb):
    return [{"title": "Chapter", "chunk_id": "0"}]


def _toc_refactored(monkeypatch, snapshot):
    from rag.svr.task_executor_refactor import post_processor as pp
    from rag.svr.task_executor_refactor import task_handler as th

    monkeypatch.setattr(th, "resolve_model_config", lambda *_a, **_k: {})
    monkeypatch.setattr(th, "LLMBundle", lambda *_a, **_k: Dense())
    monkeypatch.setattr(th, "run_toc_from_text", _fake_toc)
    ctx = SimpleNamespace(tenant_id="t-1", llm_id="llm", language="English")
    toc = th.TaskHandler._build_toc(ctx, snapshot, lambda **_k: None)
    service, stored = _writer(monkeypatch)
    monkeypatch.setattr(pp.DocumentService, "credit_task_chunks", lambda *_a: None)
    assert run(pp.PostProcessor(service._task_context).insert_toc_chunk(toc, service))
    return stored


def _toc_legacy(monkeypatch, snapshot):
    ex = _legacy()
    monkeypatch.setattr(ex, "resolve_model_config", lambda *_a, **_k: {})
    monkeypatch.setattr(ex, "LLMBundle", lambda *_a, **_k: Dense())
    monkeypatch.setattr(ex, "run_toc_from_text", _fake_toc)
    toc = ex.build_TOC({"tenant_id": "t-1", "llm_id": "llm", "language": "English"}, snapshot, lambda **_k: None)
    stored = []

    def _insert(chunks, *_args, **_kwargs):
        stored.extend(copy.deepcopy(chunks))
        return []

    monkeypatch.setattr(ex.settings, "docStoreConn", SimpleNamespace(insert=_insert), raising=False)
    monkeypatch.setattr(ex, "has_canceled", lambda _task_id: False)
    monkeypatch.setattr(ex.TaskService, "get_by_id", lambda _id: (True, SimpleNamespace(chunk_ids="")), raising=False)
    monkeypatch.setattr(ex.TaskService, "update_chunk_ids", lambda *_a: None, raising=False)
    monkeypatch.setattr(chunk_service_module.DocumentService, "get_by_id", lambda _id: (False, None))
    run(ex.insert_chunks("task-1", "t-1", "kb-1", [toc], lambda prog=None, msg=None: None, append_task_chunk_ids=True))
    return stored


@pytest.mark.parametrize("toc_path", [pytest.param(_toc_refactored, id="refactored"), pytest.param(_toc_legacy, id="legacy")])
def test_the_toc_snapshot_keeps_the_parent_vector_through_its_own_insert(monkeypatch, toc_path):
    service, _ = _writer(monkeypatch)
    rows = standard_children()
    for r in rows:
        r["q_4_vec"] = [1.0, 1.0, 1.0, 1.0]
    attach_mother_vectors(rows, [PARENT, OTHER], np.array([[1.0, 2.0, 3.0, 4.0], [5.0, 6.0, 7.0, 8.0]]))
    snapshot = [dict(c) for c in rows]  # task_handler / legacy: the TOC thread's snapshot, taken after embedding
    assert run(service.insert_chunks("task-1", "t-1", "kb-1", rows, doc_bulk_size=8))
    assert all(MOTHER_VECTOR_FIELD not in r for r in rows) and MOTHER_VECTOR_FIELD in snapshot[-1]
    stored = toc_path(monkeypatch, snapshot)  # the real builder deep-copies the last vectored chunk (c3, OTHER)
    mother = next(r for r in stored if r["id"] == mother_chunk_id(OTHER, "d1"))
    assert mother["q_4_vec"] == [5.0, 6.0, 7.0, 8.0], "the TOC insert rewrites the same parent with its vector"
    assert any(r.get("toc_kwd") == "toc" for r in stored)
    assert all(MOTHER_VECTOR_FIELD not in r for r in stored)


def test_the_main_insert_stores_no_transient_key(monkeypatch):
    service, stored = _writer(monkeypatch)
    rows = standard_children()
    attach_mother_vectors(rows, [PARENT, OTHER], np.array([[1.0, 2.0, 3.0, 4.0], [5.0, 6.0, 7.0, 8.0]]))
    assert run(service.insert_chunks("task-1", "t-1", "kb-1", rows, doc_bulk_size=8))
    assert all(MOTHER_VECTOR_FIELD not in r for r in stored)
    assert sum(1 for r in stored if r.get(MOTHER_KIND_FIELD) == MOTHER_KIND and dense_keys(r)) == 2


def test_the_legacy_writer_uses_the_shared_builder(monkeypatch):
    ex = _legacy()
    batches = []

    def _insert(chunks, *_args, **_kwargs):
        batches.append(copy.deepcopy(chunks))
        return []

    monkeypatch.setattr(ex.settings, "docStoreConn", SimpleNamespace(insert=_insert), raising=False)
    monkeypatch.setattr(ex, "has_canceled", lambda _task_id: False)
    monkeypatch.setattr(ex.TaskService, "update_chunk_ids", lambda *_a: None, raising=False)
    monkeypatch.setattr(chunk_service_module.DocumentService, "get_by_id", lambda _id: (False, None))
    builder = MagicMock(wraps=ChunkService._create_mother_chunks)
    monkeypatch.setattr(chunk_service_module.ChunkService, "_create_mother_chunks", builder)
    rows = standard_children()
    attach_mother_vectors(rows, [PARENT, OTHER], np.array([[1.0, 2.0, 3.0, 4.0], [5.0, 6.0, 7.0, 8.0]]))
    run(ex.insert_chunks("task-1", "t-1", "kb-1", rows, lambda prog=None, msg=None: None))
    builder.assert_called_once()
    mothers = batches[0]
    assert [m["q_4_vec"] for m in mothers] == [[1.0, 2.0, 3.0, 4.0], [5.0, 6.0, 7.0, 8.0]]
    assert all(m[MOTHER_KIND_FIELD] == MOTHER_KIND for m in mothers)
    assert all(MOTHER_VECTOR_FIELD not in r for batch in batches for r in batch)


# --- availability writers --------------------------------------------------------------------------------


def _function(path, name):
    tree = ast.parse((REPO_ROOT / path).read_text())
    return next(n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name)


def test_the_document_toggle_excludes_parent_rows():
    from api.apps.services.document_api_service import DOCUMENT_TOGGLE_EXCLUDED_FIELDS

    assert MOTHER_KIND_FIELD in DOCUMENT_TOGGLE_EXCLUDED_FIELDS


def test_the_chunk_list_never_offers_a_parent():
    fn = _function("api/apps/restful_apis/chunk_api.py", "list_chunks")
    query = next(n.value for n in ast.walk(fn) if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "query" for t in n.targets))
    must_not = next(v for k, v in zip(query.keys, query.values) if getattr(k, "value", None) == "must_not")
    excluded = must_not.values[0].elts
    assert any(isinstance(e, ast.Name) and e.id == "MOTHER_KIND_FIELD" for e in excluded), "the search branch lists parents"
    rejects = [n for n in ast.walk(fn) if isinstance(n, ast.If) and "compile_kwd" in ast.unparse(n.test)]
    assert rejects and "chunk.get(MOTHER_KIND_FIELD)" in ast.unparse(rejects[0].test), "the ?id= branch returns a parent"
