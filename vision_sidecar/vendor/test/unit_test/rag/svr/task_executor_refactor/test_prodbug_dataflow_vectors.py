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
"""Dataflow vector writers (production bug register PB-3 remedy B, RC-13, RC-14(a), RC-15).

Ported from the lab pins B15, B17 (S1-S9) and B18 (N1-N4, Q1-Q8) of
ragflow_go/vision_sidecar/test_prodbug_index_writers.py. Both dataflow executors (the refactored
``DataflowService.run_dataflow`` and the legacy ``task_executor.run_dataflow``) run end to end with
stand-ins for the pipeline, the embedding model, the metadata service and the store; the inserted rows
then go through the real ``QdrantConnection.insert`` on a fake client.

- PB-3 remedy B: a chunk row (``content_with_weight`` and ``content_ltks`` both str) without evidence
  text takes no vectors; the store writes it with ``vector={}`` and refuses it (``unexpected_text_vector``)
  when it carries a dense or sparse vector.
- RC-13: every chunk that takes vectors and carries no ``q_<n>_vec`` is encoded, also when other
  chunks of the batch already carry one (no all-or-nothing gate).
- RC-14(a): a markdown/text/html pipeline output is one chunk whose text is the payload string.
- RC-15: the dataflow selector takes the first of questions/summary/text/content_with_weight with
  evidence text.

Invariant 172: the text sparse vector is attached after processing by
``EmbeddingUtils.attach_sparse_vectors`` (both executors), never inline during embedding; the dense
stand-in's ``encode_sparse`` must stay unused.

Helpers the fix introduces (``dataflow_chunk_takes_vectors``, ``embed_dataflow_chunks``, ...) are
imported inside the tests that target them, so this module collects before the fix.
"""

import ast
import asyncio
import contextlib
import copy
import logging
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np
import pytest

from rag.utils.sparse_vector import TokenSparseEmbeddingModel

REPO_ROOT = Path(__file__).resolve().parents[5]


@pytest.fixture(autouse=True)
def _real_sparse_space():
    # Invariant 172 idiom (test_text_sparse_inv172): the real token sparse model, no sparse service.
    with mock.patch("rag.svr.task_executor_refactor.embedding_utils.get_sparse_embedding_model", return_value=TokenSparseEmbeddingModel()):
        yield


def run(coro):
    return asyncio.run(coro)


class Dense:
    """Dense model stand-in: records every encode call; vector = [len(text), 1, 1, 1]. Usable directly or as a
    context manager (the refactored executor opens LLMBundle with ``with``)."""

    max_length = 8192

    def __init__(self):
        self.calls, self.sparse_inputs = [], []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def encode(self, texts):
        self.calls.append(list(texts))
        return np.array([[float(len(t)), 1.0, 1.0, 1.0] for t in texts], dtype=np.float32), len(texts)

    def supports_sparse(self):
        return True

    def encode_sparse(self, texts):
        self.sparse_inputs.extend(texts)
        return [{"indices": [i + 1], "values": [1.0]} for i, _ in enumerate(texts)], 0


class Limiter:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


def dense_keys(row):
    return [k for k in row if k.startswith("q_") and k.endswith("_vec") and k != "q_sparse_vec"]


# --- the store: the real QdrantConnection.insert on a fake client -------------------------------------


class FakeClient:
    def __init__(self):
        self.calls = []

    def upsert(self, **kwargs):
        self.calls.append(("upsert", kwargs))


def connection():
    """A QdrantConnection without a server (cf. test_qdrant_kg_checkpoint_vector): an ordinary text collection
    that exists, carries the text lexical vector and has dense size 4."""
    from rag.utils.qdrant_conn import QdrantConnection

    conn = QdrantConnection.__new__(QdrantConnection)
    conn.client = FakeClient()
    conn.logger = logging.getLogger("test.prodbug.dataflow")
    conn.index_exist = lambda index_name, dataset_id=None: True
    conn._ensure_sparse_schema = lambda name: None
    conn._ensure_text_indexes = lambda name: None
    conn._collection_has_text_lexical_vector = lambda name: True
    conn._assert_text_lexical_ready = lambda name: None
    conn._assert_text_lexical_writable = lambda name: None
    conn._collection_dense_size = lambda name: 4
    return conn


def assert_inserts(rows, takes):
    """The whole batch inserts; exactly the rows outside `takes` are written without vectors (PB-3 remedy B)."""
    conn = connection()
    assert conn.insert(copy.deepcopy(rows), "ragflow_tenant1", "kb1") == []
    points = conn.client.calls[-1][1]["points"]
    assert [p.vector == {} for p in points] == [r["id"] not in takes for r in rows]


# --- corpora -------------------------------------------------------------------------------------------


def dataflow_corpus():
    """Dataflow output chunks. TAKES_DF are those the dataflow writers encode: every chunk except one that will be
    stored as a chunk row (string content_with_weight and content_ltks; processing tokenizes a summary into
    content_ltks) without evidence text. "h" and "j" carry no content_ltks: not chunk rows, so they keep their
    vector (a full_text-skipped or embedding-only Tokenizer row)."""
    return [
        dict({"id": "a", "text": "Real text."}, content_ltks="real text"),
        dict({"id": "b", "text": "<br>"}, content_ltks=""),
        dict({"id": "c", "text": "  ", "summary": "Sum"}, content_ltks="sum"),
        dict({"id": "d", "text": "", "summary": "Sum"}, content_ltks="sum"),
        dict({"id": "e", "text": "<td></td>", "questions": "Why?"}, content_ltks=""),
        dict({"id": "f", "text": "x", "content_with_weight": "<br>"}, content_ltks=""),
        dict({"id": "g", "text": "<br>", "questions": "Q", "question_tks": "q", "question_kwd": ["Q"]}, content_ltks=""),
        {"id": "h", "text": "<br>"},
        {"id": "i", "text": "", "summary": ""},
        {"id": "j", "text": "Real json text."},
    ]


TAKES_DF = {"a", "d", "e", "g", "h", "j"}


def b17_corpus():
    """The B15 corpus plus a json row with empty text ("k") and an embedding-only row with table-tag text ("l"),
    neither with content_ltks. The flow tokenizer embeds a, g, h, j; it skips d and e (no "text" to embed) and k, l
    (empty after its table-tag cleanup), which take vectors all the same."""
    return dataflow_corpus() + [{"id": "k", "text": ""}, {"id": "l", "text": "<td></td>"}]


TAKES_B17 = TAKES_DF | {"k", "l"}
W1_EMBEDDED = {"a", "g", "h", "j"}
# the texts each executor encodes for the rows the tokenizer skipped, in batch order
FILLED_TEXTS = ["Sum", "Why?", "", "<td></td>"]


# --- the flow tokenizer (W1) ---------------------------------------------------------------------------


def flow_tokenize(chunks, model=None):
    from rag.flow.tokenizer import tokenizer as tk

    tok = tk.Tokenizer.__new__(tk.Tokenizer)
    tok._param = tk.TokenizerParam()
    tok._canvas = SimpleNamespace(_kb_id=None, _tenant_id="t1")
    tok.callback = lambda *a, **k: None
    model = model or Dense()
    with (
        mock.patch.object(tk, "get_tenant_default_model_by_type", lambda *a, **k: {}),
        mock.patch.object(tk, "LLMBundle", lambda *a, **k: model),
        mock.patch.object(tk, "embed_limiter", Limiter()),
    ):
        out, _ = run(tok._embedding("Book.pdf", chunks))
    return out


# --- both executors end to end -------------------------------------------------------------------------


class FakePipeline:
    """Pipeline stand-in: its output is {"chunks": <the given chunks>} (the tokenizer already ran)."""

    output = None

    def __init__(self, *a, **k):
        pass

    async def run(self, **_k):
        return {"chunks": copy.deepcopy(FakePipeline.output)}

    def __str__(self):
        return "pipeline"


class RawPipeline(FakePipeline):
    """Pipeline stand-in whose output is the given pipeline output itself ({"markdown": ...}, {"chunks": [...]})."""

    async def run(self, **_k):
        return copy.deepcopy(FakePipeline.output)


def outcome():
    return SimpleNamespace(model=Dense(), progress=[], kb_lookups=0, inserted=None, logged=0, metadata=[])


def refactored(chunks, pipeline=FakePipeline):
    """DataflowService.run_dataflow on the given pipeline output."""
    from rag.svr.task_executor_refactor import dataflow_service as dfs
    from rag.svr.task_executor_refactor.recording_context import NullRecordingContext

    res = outcome()
    ctx = SimpleNamespace(
        doc_id="d1", kb_id="kb1", tenant_id="t1", name="Book.pdf", id="t1", dataflow_id="flow", task_type="dataflow",
        language="English", file=None, embed_limiter=Limiter(), progress_cb=lambda **k: res.progress.append(k),
        has_canceled_func=lambda _id: False, recording_context=NullRecordingContext(), write_interceptor=None,
    )
    ds = dfs.DataflowService(ctx, embedding_batch_size=2, doc_bulk_size=4)

    def kb(cls, kb_id):
        res.kb_lookups += 1
        return True, SimpleNamespace(embd_id="e@x@F", tenant_embd_id=None)

    async def insert(self, task_id, tenant_id, kb_id, rows):
        res.inserted = rows
        return True

    def log(self, *a):
        res.logged += 1

    def metadata(self, doc_id, meta):
        res.metadata.append(meta)

    FakePipeline.output = chunks
    DS = dfs.DataflowService
    with (
        mock.patch.object(DS, "_load_dsl", new=mock.AsyncMock(return_value=({}, "flow"))),
        mock.patch.object(dfs, "Pipeline", pipeline),
        mock.patch.object(DS, "_update_document_metadata", metadata),
        mock.patch.object(DS, "_get_kb_by_id", classmethod(kb)),
        mock.patch.object(dfs, "resolve_model_config", lambda *a, **k: {}),
        mock.patch("api.db.services.llm_service.LLMBundle", lambda *a, **k: res.model),
        mock.patch.object(DS, "_insert_chunks", insert),
        mock.patch.object(DS, "_record_pipeline_log", log),
        mock.patch.object(dfs.DocumentService, "credit_task_chunks", lambda *a, **k: None),
    ):
        run(ds.run_dataflow())
    return res


def legacy(chunks, pipeline=FakePipeline):
    """The legacy run_dataflow (rag/svr/task_executor.py) on the given pipeline output."""
    from rag.svr import task_executor as ex

    res = outcome()
    task = {"dataflow_id": "flow", "doc_id": "d1", "id": "t1", "kb_id": "kb1", "task_type": "dataflow",
            "tenant_id": "t1", "name": "Book.pdf", "language": "English"}

    def kb(kb_id):
        res.kb_lookups += 1
        return True, SimpleNamespace(embd_id="e@x@F", tenant_embd_id=None)

    async def insert(task_id, tenant_id, kb_id, rows, callback, **_kw):
        res.inserted = rows
        return True

    def log(**_k):
        res.logged += 1

    meta = SimpleNamespace(document_metadata_lock=lambda _d: contextlib.nullcontext(),
                           get_document_metadata=lambda _d: {},
                           update_document_metadata=lambda _d, m: res.metadata.append(m) or True)
    FakePipeline.output = chunks
    with (
        mock.patch("rag.flow.pipeline.Pipeline", pipeline),
        mock.patch.object(ex, "DocMetadataService", meta),
        mock.patch("api.db.services.canvas_service.UserCanvasService.get_by_id", lambda *_a: (True, SimpleNamespace(dsl={}))),
        mock.patch.object(ex, "KnowledgebaseService", SimpleNamespace(get_by_id=kb)),
        mock.patch.object(ex, "resolve_model_config", lambda *a, **k: {}),
        mock.patch.object(ex, "LLMBundle", lambda *a, **k: res.model),
        mock.patch.object(ex, "embed_limiter", Limiter()),
        mock.patch.object(ex, "set_progress", lambda _tid, **k: res.progress.append(k)),
        mock.patch.object(ex, "insert_chunks", insert),
        mock.patch.object(ex.PipelineOperationLogService, "create", log),
        mock.patch.object(ex.DocumentService, "credit_task_chunks", lambda *a, **k: None),
    ):
        run(ex.run_dataflow(task))
    return res


EXECUTORS = {"refactored": refactored, "legacy": legacy}


def encoded(res):
    return [t for call in res.model.calls for t in call]


def assert_no_inline_sparse(res):
    # Invariant 172: the sparse vector is attached after processing, from the stored fields; never inline.
    assert res.model.sparse_inputs == []


# --- B15: the dataflow writers skip exactly the rows the store writes without vectors (PB-3 remedy B) --


def _service():
    from rag.svr.task_executor_refactor import dataflow_service as dfs

    ds = dfs.DataflowService.__new__(dfs.DataflowService)
    ds._task_context = SimpleNamespace(doc_id="d1", kb_id="kb1", tenant_id="t1", name="Book.pdf",
                                       embed_limiter=Limiter(), progress_cb=lambda **_k: None)
    ds._embedding_batch_size = 2
    return ds


# PB-3 remedy B: the selection rule is decided from the stored view (what processing stores).
def test_b15_the_stored_view_is_what_processing_stores():
    from common.string_utils import is_chunk_row, row_has_evidence_text
    from rag.svr.task_executor_refactor.embedding_utils import dataflow_chunk_takes_vectors

    corpus = dataflow_corpus()
    rows = copy.deepcopy(corpus)
    _service()._process_chunks(rows)
    assert [not (is_chunk_row(r) and not row_has_evidence_text(r)) for r in rows] == [dataflow_chunk_takes_vectors(c) for c in corpus]
    assert {c["id"] for c in corpus if dataflow_chunk_takes_vectors(c)} == TAKES_DF


# Go-lab register RC-22: processing keeps compile_kwd, and a compiled row is never a chunk row (PB-4), so the stored
# view carries it. A compiled row without evidence text takes a vector; an empty compile_kwd is still a chunk row.
def test_rc22_the_stored_view_carries_compile_kwd():
    from common.string_utils import is_chunk_row, row_has_evidence_text
    from rag.svr.task_executor_refactor.embedding_utils import dataflow_chunk_takes_vectors

    corpus = [
        dict({"id": "s", "text": "", "compile_kwd": "wiki"}, content_ltks=""),
        dict({"id": "l", "text": "<br>", "compile_kwd": ["tree"]}, content_ltks=""),
        dict({"id": "e", "text": "", "compile_kwd": []}, content_ltks=""),
        dict({"id": "z", "text": "", "compile_kwd": ""}, content_ltks=""),
        dict({"id": "t", "text": "Page text.", "compile_kwd": "wiki"}, content_ltks="page text"),
    ]
    rows = copy.deepcopy(corpus)
    _service()._process_chunks(rows)
    assert [r.get("compile_kwd") for r in rows] == [c["compile_kwd"] for c in corpus]
    assert [not (is_chunk_row(r) and not row_has_evidence_text(r)) for r in rows] == [dataflow_chunk_takes_vectors(c) for c in corpus]
    assert {c["id"] for c in corpus if dataflow_chunk_takes_vectors(c)} == {"s", "l", "t"}


# PB-3 remedy B: DataflowService._embed_chunks encodes exactly the rows the store keeps vectors for.
def test_b15_embed_chunks_encodes_exactly_the_chunks_the_store_keeps_vectors_for():
    from rag.svr.task_executor_refactor import dataflow_service as dfs
    from rag.svr.task_executor_refactor.embedding_utils import EmbeddingUtils

    ds = _service()
    model = Dense()
    chunks = dataflow_corpus()
    with (
        mock.patch.object(dfs.DataflowService, "_get_kb_by_id", classmethod(lambda cls, kb: (True, SimpleNamespace(embd_id="e@x@F", tenant_embd_id=None)))),
        mock.patch.object(dfs, "resolve_model_config", lambda *a, **k: {}),
        mock.patch("api.db.services.llm_service.LLMBundle", lambda *a, **k: model),
        mock.patch.object(dfs.DataflowService, "_progress", lambda self, **k: None),
    ):
        out, _ = run(ds._embed_chunks(chunks, 0))
    assert {c["id"] for c in out if dense_keys(c)} == TAKES_DF
    assert sum(len(call) for call in model.calls) == len(TAKES_DF)
    assert model.sparse_inputs == []
    ds._process_chunks(out)
    EmbeddingUtils.attach_sparse_vectors(out)
    assert_inserts(out, TAKES_DF)


# PB-3 remedy B: the flow tokenizer never embeds a chunk row without evidence text.
def test_b15_the_flow_tokenizer_embeds_only_chunks_the_store_keeps_vectors_for():
    out = flow_tokenize(dataflow_corpus())
    # "b" and "f" (chunk rows without evidence text) are never embedded; "h" (no content_ltks: embedding-only
    # output) keeps its vector; "d" and "e" have no "text" to embed (the tokenizer's fields), as before
    assert {c["id"] for c in out if dense_keys(c)} == {"a", "g", "h", "j"}
    rows = [c for c in out if c["id"] in ("b", "h", "j")]
    _service()._process_chunks(rows)
    from rag.svr.task_executor_refactor.embedding_utils import EmbeddingUtils

    EmbeddingUtils.attach_sparse_vectors(rows)
    assert_inserts(rows, {"h", "j"})


# PB-3 remedy B + RC-13: the legacy dataflow path takes the same selection rule and the same text selector.
def test_b15_the_legacy_dataflow_path_takes_the_same_rule():
    from rag.svr import task_executor as ex
    from rag.svr.task_executor_refactor import embedding_utils as eu

    model = Dense()
    chunks = dataflow_corpus()
    tokens, size = run(ex.embed_dataflow_chunks("t1", chunks, model))
    assert {c["id"] for c in chunks if dense_keys(c)} == TAKES_DF
    assert (tokens, size) == (len(TAKES_DF), 4)
    assert model.sparse_inputs == []  # invariant 172: no inline sparse
    assert ex.dataflow_chunks_to_embed is eu.dataflow_chunks_to_embed
    assert ex.EmbeddingUtils is eu.EmbeddingUtils
    assert not hasattr(ex, "dataflow_chunk_takes_vectors")
    tree = ast.parse((REPO_ROOT / "rag/svr/task_executor.py").read_text())
    fn = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "run_dataflow")
    called = {n.func.id for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert {"embed_dataflow_chunks", "dataflow_chunks_to_embed", "dataflow_chunk_content", "dataflow_chunk_questions"} <= called


# --- B17: both executors fill every row that takes vectors and has none (RC-13) ------------------------


def _assert_fills_every_skipped_row(executor):
    tokenized = flow_tokenize(b17_corpus())
    res = executor(tokenized)
    # S2a-d: the rows the tokenizer skipped are encoded, from the dataflow selector's text (RC-13)
    assert encoded(res) == FILLED_TEXTS
    rows = {r["id"]: r for r in res.inserted}
    assert [rows[i]["q_4_vec"][0] for i in ("d", "e", "k", "l")] == [float(len(t)) for t in FILLED_TEXTS]
    # S1: the tokenizer's vectors are kept, not re-encoded
    for c in tokenized:
        if dense_keys(c):
            assert rows[c["id"]][dense_keys(c)[0]] == c[dense_keys(c)[0]], c["id"]
    # S4 (b, c, f, i): rows without evidence text stay without vectors (PB-3 remedy B, also in the tokenizer)
    assert {c["id"] for c in tokenized if dense_keys(c)} == W1_EMBEDDED
    assert {i for i, r in rows.items() if dense_keys(r)} == TAKES_B17
    assert_no_inline_sparse(res)
    assert_inserts(res.inserted, TAKES_B17)


# RC-13 (S1, S2a-d, S4)
def test_b17_refactored_fills_every_row_the_tokenizer_skipped():
    _assert_fills_every_skipped_row(refactored)


# RC-13 (S1, S2a-d, S4)
def test_b17_legacy_fills_every_row_the_tokenizer_skipped():
    _assert_fills_every_skipped_row(legacy)


def _assert_s5(executor):
    # S5: no questions, summary or text: both executors encode the content (or "") and insert
    res = executor([{"id": "p", "content_with_weight": "x"}, {"id": "q", "answer": 42}])
    assert encoded(res) == ["x", ""]
    assert_inserts(res.inserted, {"p", "q"})


# RC-13 (S5; the refactored executor already embeds "")
def test_b17_refactored_s5_a_chunk_without_questions_summary_or_text():
    _assert_s5(refactored)


# RC-13 (S5; legacy KeyError 'text' in its inline selector)
def test_b17_legacy_s5_a_chunk_without_questions_summary_or_text():
    _assert_s5(legacy)


def _assert_s5b(executor):
    # S5b: an empty questions or summary falls through to the text
    res = executor([{"id": "r", "questions": "", "text": "T"}, {"id": "s", "summary": "", "text": "T"}])
    assert encoded(res) == ["T", "T"]
    assert_inserts(res.inserted, {"r", "s"})


# RC-13 (S5b)
def test_b17_refactored_s5b_an_empty_questions_or_summary_takes_the_text():
    _assert_s5b(refactored)


# RC-13 (S5b; legacy o.get("questions", ...) takes the empty value)
def test_b17_legacy_s5b_an_empty_questions_or_summary_takes_the_text():
    _assert_s5b(legacy)


def _assert_s6(executor):
    # S6: nothing to fill: no embedding progress, no model lookup, and the batch inserts
    chunks = [dict({"id": "a", "text": "Real text.", "content_ltks": "real text"}, q_4_vec=[3.0, 1.0, 1.0, 1.0]),
              {"id": "b", "text": "<br>", "content_ltks": ""}]
    res = executor(chunks)
    assert (encoded(res), res.kb_lookups) == ([], 0)
    assert not [p for p in res.progress if "Start to embedding" in str(p.get("msg"))]
    assert_inserts(res.inserted, {"a"})


# RC-13 (S6) + PB-3 remedy B (row "b" is written without vectors)
def test_b17_refactored_s6_nothing_to_fill_builds_no_model():
    _assert_s6(refactored)


# RC-13 (S6) + PB-3 remedy B
def test_b17_legacy_s6_nothing_to_fill_builds_no_model():
    _assert_s6(legacy)


# RC-13 (S7) + PB-3 remedy B: a vector on a row without evidence text is kept and still refused by the store
@pytest.mark.parametrize("name", ["refactored", "legacy"])
def test_b17_s7_a_vector_on_a_row_without_evidence_text_still_fails_the_insert(name):
    vec = [2.0, 2.0, 2.0, 2.0]
    res = EXECUTORS[name]([{"id": "m", "text": "<br>", "content_ltks": "", "q_4_vec": vec}, {"id": "k", "text": ""}])
    assert encoded(res) == [""]
    rows = {r["id"]: r for r in res.inserted}
    assert (dense_keys(rows["m"]), rows["m"]["q_4_vec"]) == (["q_4_vec"], vec)
    errors = connection().insert(copy.deepcopy(res.inserted), "ragflow_tenant1", "kb1")
    assert errors and "unexpected_text_vector" in errors[0], errors


# RC-13 (S8): a vector of another dimension is kept and not re-encoded; the other row is filled
@pytest.mark.parametrize("name", ["refactored", "legacy"])
def test_b17_s8_a_vector_of_another_dimension_is_kept_and_not_re_encoded(name):
    vec = [1.0] * 8
    res = EXECUTORS[name]([{"id": "o", "text": "Other dimension", "q_8_vec": vec}, {"id": "k", "text": ""}])
    assert encoded(res) == [""]
    rows = {r["id"]: r for r in res.inserted}
    assert (dense_keys(rows["o"]), rows["o"]["q_8_vec"], dense_keys(rows["k"])) == (["q_8_vec"], vec, ["q_4_vec"])


def _assert_s9(executor):
    # S9: a non-string questions without question_tks is an embedding error the executor catches: progress -1,
    # the pipeline log, no insert
    res = executor([{"id": "n", "questions": ["Why?"], "text": "T"}, {"id": "k", "text": ""}])
    assert res.inserted is None
    assert [p for p in res.progress if p.get("prog") == -1 and "[ERROR]" in str(p.get("msg"))]
    assert res.logged == 1


# RC-13 (S9)
def test_b17_refactored_s9_an_unreadable_chunk_is_a_caught_embedding_error():
    _assert_s9(refactored)


# RC-13 (S9)
def test_b17_legacy_s9_an_unreadable_chunk_is_a_caught_embedding_error():
    _assert_s9(legacy)


# --- B18: text shapes of the dataflow output (RC-14(a), RC-15) -----------------------------------------

# RC-15 selector cells (rc14_rc15_dataflow_text_design.md, "Input shapes x paths"): row, the text the selector gives
B18_SELECTOR = [
    ("Q1", {"questions": "<td></td>", "text": "Real"}, "Real"),
    ("Q2", {"questions": "<td></td>", "summary": "S", "text": "T"}, "S"),
    ("Q3", {"questions": "Why?", "text": "T"}, "Why?"),
    ("Q4", {"questions": "<b>Why?</b>", "text": "T"}, "<b>Why?</b>"),
    ("Q5", {"questions": "<td></td>", "content_with_weight": "x"}, "x"),
    ("Q6", {"questions": "<td></td>"}, "<td></td>"),
    ("Q6b", {"questions": "<td></td>", "content_ltks": ""}, "<td></td>"),
    ("Q6c", {"questions": "<td></td>", "summary": ""}, "<td></td>"),
    ("Q7", {"summary": "<td></td>", "text": "Real"}, "Real"),
    ("Q8", {"text": "<td></td>"}, "<td></td>"),
]
# the cells each executor runs end to end; Q6b and Q6c are chunk rows without evidence text: no vector
B18_EXECUTOR_ROWS = ("Q1", "Q6", "Q6b", "Q6c", "Q7")
B18_TAKES = {"Q1", "Q6", "Q7"}
B18_SCALARS = (("markdown", "# T\nbody"), ("text", "plain"), ("html", "<p>c</p>"))


def _assert_n1_n3(executor):
    for key, payload in B18_SCALARS:
        res = executor({key: payload}, pipeline=RawPipeline)
        assert encoded(res) == [payload], key
        assert res.inserted is not None, key
        assert [r["content_with_weight"] for r in res.inserted] == [payload], key
        assert_inserts(res.inserted, {r["id"] for r in res.inserted})


# RC-14(a) (N1-N3): a scalar output is one chunk whose text is the payload string, not a list
def test_b18_refactored_n1_n3_a_scalar_output_is_one_chunk_of_the_payload_string():
    _assert_n1_n3(refactored)


# RC-14(a) (N1-N3)
def test_b18_legacy_n1_n3_a_scalar_output_is_one_chunk_of_the_payload_string():
    _assert_n1_n3(legacy)


def _assert_n4(executor):
    for key, _ in B18_SCALARS:
        res = executor({key: ""}, pipeline=RawPipeline)
        assert (encoded(res), res.inserted) == ([], None), key


# RC-14(a) (N4): an empty scalar output is no chunk
def test_b18_refactored_n4_an_empty_scalar_output_is_no_chunk():
    _assert_n4(refactored)


# RC-14(a) (N4)
def test_b18_legacy_n4_an_empty_scalar_output_is_no_chunk():
    _assert_n4(legacy)


# RC-15 (Q1-Q8): the selector takes the first field with evidence text
def test_b18_q1_q8_the_selector_takes_the_first_field_with_evidence_text():
    from rag.svr.task_executor_refactor.embedding_utils import EmbeddingUtils

    texts = EmbeddingUtils.prepare_texts_for_dataflow_embedding([copy.deepcopy(row) for _, row, _ in B18_SELECTOR])
    assert dict(zip([c for c, _, _ in B18_SELECTOR], texts)) == {c: t for c, _, t in B18_SELECTOR}


def _assert_q_rows(executor):
    rows = {c: dict(row, id=c) for c, row, _ in B18_SELECTOR}
    res = executor({"chunks": [rows[c] for c in B18_EXECUTOR_ROWS]}, pipeline=RawPipeline)
    want = {c: t for c, _, t in B18_SELECTOR}
    assert encoded(res) == [want[c] for c in B18_EXECUTOR_ROWS if c in B18_TAKES]
    inserted = {r["id"]: r for r in res.inserted}
    assert set(inserted) == set(B18_EXECUTOR_ROWS)
    assert {c for c, r in inserted.items() if dense_keys(r)} == B18_TAKES
    assert_inserts(res.inserted, B18_TAKES)


# RC-15 (Q1, Q6, Q6b, Q6c, Q7 end to end) + PB-3 remedy B (Q6b, Q6c take no vector)
def test_b18_refactored_q1_q6_q7_end_to_end():
    _assert_q_rows(refactored)


# RC-15 (Q1, Q6, Q6b, Q6c, Q7 end to end) + PB-3 remedy B
def test_b18_legacy_q1_q6_q7_end_to_end():
    _assert_q_rows(legacy)


# RC-13 (fork cell, mutant M56): only a q_<n>_vec key is a dense text vector. A chunk that carries the
# sparse field alone (q_sparse_vec) still takes its dense vector; one with a dense vector is kept.
def test_b17_fork_a_sparse_only_chunk_is_still_filled():
    from rag.svr.task_executor_refactor.embedding_utils import dataflow_chunks_to_embed
    from rag.utils.sparse_vector import SPARSE_VECTOR_FIELD

    sparse_only = {"id": "s", "text": "Real text", SPARSE_VECTOR_FIELD: {"indices": [1], "values": [1.0]}}
    dense = {"id": "d", "text": "Real text", "q_4_vec": [1.0] * 4}
    assert [c["id"] for c in dataflow_chunks_to_embed([sparse_only, dense])] == ["s"]
