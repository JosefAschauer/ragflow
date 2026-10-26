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
"""Writers of text similarity vectors (invariant 184, production bug register PB-3 remedy B).

Ported from the lab pins B1 (ragflow_go/vision_sidecar/test_prodbug_evidence_text.py) and B2, B3, B4, B8,
B10, B11, B12, B13, B14, B16 and class (b) of ragflow_go/vision_sidecar/test_prodbug_index_writers.py,
re-expressed with the real fork modules and stand-ins for the models and the store.

The rule: ``chunk_embedding_text`` is ``""`` for a chunk without evidence text (it was ``"None"``) and drops
questions that are blank once markup is stripped; ``has_evidence_text`` is its truthiness. Every writer decides by
it: a chunk without evidence text is not encoded and carries no dense or sparse vector. Readers never fabricate a
vector for it (``retrieval_by_toc`` / ``retrieval_by_children``), and it stays citable by its text.

The store side (``QdrantConnection`` writing ``vector={}`` and refusing vectors on such a row) is pinned in
test/unit_test/rag/utils/test_prodbug_text_vectors_store.py, not here.

Helpers the fix introduces (``has_evidence_text``, ``toc_source_row``, ``raptor_source_rows``,
``embed_upload_chunks``, ...) are imported inside the tests that target them, so this module collects before the
fix and every other pin reaches its assertion.
"""

import ast
import asyncio
import copy
import json
import logging
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np
import pytest

from common import settings
from common.string_utils import chunk_embedding_text, strip_markup
from rag.utils.sparse_vector import SPARSE_VECTOR_FIELD, TokenSparseEmbeddingModel, sparse_source_text

REPO_ROOT = Path(__file__).resolve().parents[5]


def run(coro):
    return asyncio.run(coro)


class Dense:
    """Dense model stand-in: records every encode call; vector = [len(text), 1, 1, 1]."""

    max_length = 8192

    def __init__(self, sparse=True):
        self.calls, self.sparse_inputs, self.sparse = [], [], sparse

    def encode(self, texts):
        self.calls.append(list(texts))
        return np.array([[float(len(t)), 1.0, 1.0, 1.0] for t in texts], dtype=np.float32), len(texts)

    def supports_sparse(self):
        return self.sparse

    def encode_sparse(self, texts):
        self.sparse_inputs.extend(texts)
        return [{"indices": [i + 1], "values": [1.0]} for i, _ in enumerate(texts)], 0


class Limiter:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class SparseSpy(TokenSparseEmbeddingModel):
    def __init__(self):
        super().__init__()
        self.inputs = []

    def encode(self, texts):
        self.inputs.extend(texts)
        return super().encode(texts)


@pytest.fixture(autouse=True)
def sparse_spy():
    # Invariant 172 idiom: the real token sparse model, no sparse service.
    spy = SparseSpy()
    with mock.patch("rag.svr.task_executor_refactor.embedding_utils.get_sparse_embedding_model", return_value=spy):
        yield spy


def chunk(cid, text, **fields):
    return dict({"id": cid, "doc_id": "d1", "docnm_kwd": "Book.pdf", "content_with_weight": text,
                 "content_ltks": " ".join(text.split()).lower() if "<" not in text else ""}, **fields)


def corpus():
    return [chunk("c1", "Alpha text about rivers."),
            chunk("c2", "<table><tr><td> </td></tr></table>"),
            chunk("c3", "", question_kwd=["What floods?"]),
            chunk("c4", "  \n "),
            chunk("c5", "&nbsp;<br>", artifact_label="Figure 2")]


EVIDENCE = {"c1", "c3", "c5"}


def dense_keys(row):
    return [k for k in row if k.startswith("q_") and k.endswith("_vec") and k != SPARSE_VECTOR_FIELD]


def assert_partitioned(docs, evidence=EVIDENCE):
    for d in docs:
        if d["id"] in evidence:
            assert dense_keys(d) == ["q_4_vec"], d["id"]
        else:
            assert dense_keys(d) == [], d["id"]
            assert SPARSE_VECTOR_FIELD not in d, d["id"]


def encoded(model, skip_title=True):
    calls = model.calls[1:] if skip_title else model.calls
    return [t for call in calls for t in call]


# --- B1: the rule ----------------------------------------------------------------------------------------

TABLE = ("<table><caption>Herbs</caption><thead><tr><th>Name</th><th>Dose</th></tr></thead>"
         "<tbody><tr><td>Ren Shen</td><td>3-9 g</td></tr><tr><td colspan=\"2\">see note</td></tr></tbody></table>")
# Inputs with evidence text: prose, CJK, markup tables, entities, prose with angle brackets, labels, questions
# (also mixed with blank ones, which strip_markup's line collapsing makes equal), and whitespace around content.
CORPUS = [
    (None, "Qi deficiency presents with fatigue and a weak pulse.", None),
    ([], "plain text", None),
    ([], "  padded content \n\n with blank lines \t ", None),
    (None, "气虚证见神疲乏力，脉弱。", None),
    (None, TABLE, None),
    (None, "<table><tr><td>a</td><td>b</td></tr><tr><td>c</td></tr></table>", None),
    (None, "<p>Qi &amp; Blood</p><div><span>nested</span> text</div>", None),
    (None, "if a < b and c > d", None),
    (None, "a List<T> generic and x <- y", None),
    (None, "<custom>not an element</custom> stays", None),
    (None, "", "Figure 1"),
    (None, "<td></td>", "Table 3: dosage"),
    (None, "body text", "Figure 2: the five phases"),
    (None, TABLE, "Table 1"),
    (["What is Qi?"], "ignored content", None),
    (["What is Qi?", "How is it tonified?"], "", None),
    (["What is Qi?", "", "  ", "How is it tonified?"], "content", None),
    (["What is Qi?", "<br>", "&nbsp;", "How is it tonified?"], "content", None),
    (["<p>What is Qi?</p>", "<td></td>"], "content", "Label"),
    (["<b>bold</b> question"], "", "Label"),
    (["q"], "", "</td>"),
    ("a b", "", None),
    (None, "&nbsp;x&nbsp;", None),
]
# No evidence text: "" now (the pre-fix rule said "None").
EMPTY = [
    (None, "", None),
    (None, None, None),
    ([], "   \n\t  ", None),
    (None, "<table><tr><td></td></tr></table>", None),
    (None, "<div> <span> </span> </div>", None),
    (None, "", "</td>"),
    (None, "  ", "<br/>"),
    ([""], "", None),
    (["", ""], "", None),
    ([" ", "\t"], "", None),
    (["", ""], "<td></td>", "<p></p>"),
    (["<br>"], "", None),
    (["&nbsp;"], "", None),
    (["<br>", "&nbsp;", "<td></td>"], "  ", None),
]


def pre_fix_chunk_embedding_text(questions, content, artifact_label=None):
    """``chunk_embedding_text`` as it was before invariant 184 (HEAD d6e3f9d53), on today's strip_markup."""
    text = "\n".join(questions or []) or (content or "")
    label = str(artifact_label or "")
    if label:
        text = f"{label}\n{text}"
    text = strip_markup(text)
    return text if text.strip() else "None"


@pytest.mark.parametrize("questions,content,label", EMPTY)
def test_b1_no_evidence_text_is_the_empty_string(questions, content, label):
    assert chunk_embedding_text(questions, content, label) == ""
    from common.string_utils import has_evidence_text

    assert has_evidence_text(questions, content, label) is False


def test_b1_blank_questions_fall_back_to_the_content():
    # N7: blank question strings are dropped before questions are chosen over content.
    assert chunk_embedding_text(["", ""], "real content", None) == "real content"
    assert chunk_embedding_text([""], "real content", None) == "real content"
    assert chunk_embedding_text([" ", "\t"], "real content", None) == "real content"
    assert chunk_embedding_text(["", ""], "<p>real</p>", "Fig") == "Fig\nreal"


@pytest.mark.parametrize("questions", [["<br>"], ["&nbsp;"], ["<br>", "&nbsp;"], ["<td></td>", " "]])
def test_b1_markup_or_entity_only_questions_fall_back_to_the_content(questions):
    assert chunk_embedding_text(questions, "real content", None) == "real content"
    assert chunk_embedding_text(questions, "", None) == ""


def test_b1_has_evidence_text_is_the_truthiness_of_the_embedding_text():
    from common.string_utils import has_evidence_text

    for questions, content, label in CORPUS + EMPTY:
        assert has_evidence_text(questions, content, label) is bool(chunk_embedding_text(questions, content, label)), (questions, content, label)
    assert has_evidence_text(["", ""], "real content") is True
    assert has_evidence_text(None, "x") is True


@pytest.mark.parametrize("questions,content,label", CORPUS)
def test_b1_preservation_text_with_evidence_is_unchanged_from_the_pre_fix_rule(questions, content, label):
    before = pre_fix_chunk_embedding_text(questions, content, label)
    assert before != "None"
    assert chunk_embedding_text(questions, content, label).encode() == before.encode()


def test_b1_row_helpers():
    from common.string_utils import is_chunk_row, row_has_evidence_text

    assert row_has_evidence_text({"content_with_weight": "<br>", "question_kwd": ["Why?"]}) is True
    assert row_has_evidence_text({"content_with_weight": "<br>", "artifact_label": "Figure 2"}) is True
    assert row_has_evidence_text({"content_with_weight": "<br>", "question_kwd": ["&nbsp;"]}) is False
    assert is_chunk_row({"content_with_weight": "x", "content_ltks": "x"}) is True
    assert is_chunk_row({"content_with_weight": "x", "content_ltks": "x", "compile_kwd": "wiki"}) is False
    assert is_chunk_row({"content_with_weight": "x"}) is False


# --- B2: the refactored executor (EmbeddingService.embed_chunks) ----------------------------------------


def service():
    from rag.svr.task_executor_refactor.embedding_service import EmbeddingService

    ctx = SimpleNamespace(embed_limiter=Limiter(), progress_cb=None, id="t1", has_canceled_func=lambda _id: False)
    return EmbeddingService(ctx=ctx, embedding_batch_size=2)


def test_b2_only_chunks_with_evidence_text_are_encoded_and_carry_vectors(sparse_spy):
    docs = corpus()
    docs[1][SPARSE_VECTOR_FIELD] = {"indices": [9], "values": [1.0]}  # an inherited sparse vector is dropped
    model = Dense()
    _, size = run(service().embed_chunks(docs, model))
    assert size == 4
    assert model.calls[0] == ["Book.pdf"]  # the title, once
    assert encoded(model) == ["Alpha text about rivers.", "What floods?", "Figure 2"]
    assert_partitioned(docs)
    for d in docs:
        assert (SPARSE_VECTOR_FIELD in d) is (d["id"] in EVIDENCE), d["id"]
    assert sparse_spy.inputs == [sparse_source_text(d) for d in docs if d["id"] in EVIDENCE]


def test_b2_without_any_evidence_text_the_size_is_the_titles():
    docs = [chunk("c2", "<br>"), chunk("c4", " ")]
    model = Dense()
    _, size = run(service().embed_chunks(docs, model))
    assert (size, model.calls) == (4, [["Book.pdf"]])
    assert_partitioned(docs, evidence=set())


# --- B3: the legacy executor (task_executor.embedding) ---------------------------------------------------


def legacy_embedding(docs, model):
    from rag.svr import task_executor as ex

    with mock.patch.object(ex, "embed_limiter", Limiter()):
        return run(ex.embedding(docs, model, {}, callback=lambda **_k: None))


def test_b3_legacy_embedding_partitions_like_embed_chunks():
    docs = corpus()
    model = Dense()
    _, size = legacy_embedding(docs, model)
    assert size == 4
    assert model.calls[0] == ["Book.pdf"]
    assert encoded(model) == ["Alpha text about rivers.", "What floods?", "Figure 2"]
    # the inline model sparse vector only for the embedded rows, never title-only
    assert len(model.sparse_inputs) == 3
    assert "Book.pdf" not in model.sparse_inputs
    assert_partitioned(docs)


def test_b3_legacy_without_any_evidence_text_the_size_is_the_titles():
    docs = [chunk("c2", "<br>")]
    model = Dense()
    _, size = legacy_embedding(docs, model)
    assert (size, model.calls, model.sparse_inputs) == (4, [["Book.pdf"]], [])
    assert_partitioned(docs, evidence=set())


# --- B4: sparse source text, the attach helper, the TOC row ----------------------------------------------


def test_b4_sparse_source_text_is_empty_without_evidence_text():
    assert sparse_source_text({"docnm_kwd": "Book.pdf", "content_with_weight": "<br>"}) == ""
    assert sparse_source_text({"docnm_kwd": "Book.pdf", "content_with_weight": "", "question_kwd": [" "]}) == ""
    assert sparse_source_text({"docnm_kwd": "Book.pdf", "content_with_weight": "body"}) == "Book.pdf\nbody"


def test_fork_heading_prefix_is_not_evidence_text_for_the_sparse_source():
    # Fork-only decision: the inv-172 heading_prefix_kwd does not count as evidence text.
    assert sparse_source_text({"docnm_kwd": "Book.pdf", "content_with_weight": "<td>&nbsp;</td>", "heading_prefix_kwd": "Methods"}) == ""
    # preservation: with evidence text the heading still leads the sparse input
    assert sparse_source_text({"docnm_kwd": "Book.pdf", "content_with_weight": "body", "heading_prefix_kwd": "Methods"}) == "Book.pdf\nMethods\nbody"


def test_b4_attach_skips_and_pops_rows_without_source_text(sparse_spy):
    from rag.svr.task_executor_refactor.embedding_utils import EmbeddingUtils

    docs = corpus()
    stale = {"indices": [9], "values": [1.0]}
    for d in docs:
        d[SPARSE_VECTOR_FIELD] = dict(stale)
    EmbeddingUtils.attach_sparse_vectors(docs)
    assert len(sparse_spy.inputs) == 3
    for d in docs:
        assert (SPARSE_VECTOR_FIELD in d) is (d["id"] in EVIDENCE), d["id"]
        if d["id"] in EVIDENCE:
            assert d[SPARSE_VECTOR_FIELD] != stale


def test_b4_toc_source_row_is_the_last_row_with_a_dense_vector():
    from rag.svr.task_executor_refactor.embedding_utils import toc_source_row

    docs = [chunk("c1", "Alpha.", q_4_vec=[1.0] * 4), chunk("c2", "Beta.", q_4_vec=[2.0] * 4), chunk("c3", "<br>")]
    assert toc_source_row(docs) is docs[1]
    assert toc_source_row([chunk("c3", "<br>")]) is None


def test_b4_both_executors_take_the_toc_row_by_one_rule():
    from rag.svr import task_executor as ex
    from rag.svr.task_executor_refactor import embedding_utils, task_handler

    assert ex.toc_source_row is embedding_utils.toc_source_row
    assert task_handler.toc_source_row is embedding_utils.toc_source_row


def refactored_toc(docs):
    from rag.svr.task_executor_refactor.task_handler import TaskHandler

    def _run(coro):
        coro.close()
        return [{"level": "1", "title": "Intro", "chunk_id": "0"}]

    ctx = SimpleNamespace(tenant_id="t", llm_id="chat@x@F", language="English")
    with (
        mock.patch("rag.svr.task_executor_refactor.task_handler.resolve_model_config"),
        mock.patch("rag.svr.task_executor_refactor.task_handler.LLMBundle"),
        mock.patch("rag.svr.task_executor_refactor.task_handler.asyncio.run", side_effect=_run),
    ):
        return TaskHandler._build_toc(ctx, docs, lambda **_k: None)


def legacy_toc(docs):
    from rag.svr import task_executor as ex

    async def run_toc_from_text(texts, chat_mdl, callback=None):
        return [{"level": "1", "title": "Intro", "chunk_id": "0"}]

    task = {"tenant_id": "t", "llm_id": "chat@x@F", "language": "English"}
    with (
        mock.patch.object(ex, "resolve_model_config", lambda *a, **k: {}),
        mock.patch.object(ex, "LLMBundle", lambda *a, **k: None),
        mock.patch.object(ex, "run_toc_from_text", run_toc_from_text),
    ):
        return ex.build_TOC(task, docs, lambda **_k: None)


def test_b4_refactored_toc_copies_the_last_row_with_vectors_and_keeps_its_own_sparse():
    stale = {"indices": [9], "values": [1.0]}
    docs = [chunk("c1", "Alpha.", q_4_vec=[1.0] * 4, page_num_int=[1], top_int=[0], **{SPARSE_VECTOR_FIELD: dict(stale)}),
            chunk("c2", "<br>", page_num_int=[2], top_int=[0])]
    row = refactored_toc(docs)
    assert row["toc_kwd"] == "toc"
    assert row["q_4_vec"] == [1.0] * 4
    from rag.utils.sparse_vector import sparse_vector_to_payload

    expected, _ = TokenSparseEmbeddingModel().encode([sparse_source_text(row)])
    assert row[SPARSE_VECTOR_FIELD] == sparse_vector_to_payload(expected[0])
    assert row[SPARSE_VECTOR_FIELD]["indices"] and row[SPARSE_VECTOR_FIELD] != stale
    assert sparse_source_text(row).startswith("Book.pdf\n")


def test_b4_refactored_toc_is_not_written_when_no_row_has_a_dense_vector():
    assert refactored_toc([chunk("c2", "<br>", page_num_int=[1], top_int=[0])]) is None


def test_b4_legacy_toc_copies_the_last_row_with_vectors():
    docs = [chunk("c1", "Alpha.", q_4_vec=[1.0] * 4, page_num_int=[1], top_int=[0]),
            chunk("c2", "<br>", page_num_int=[2], top_int=[0])]
    row = legacy_toc(docs)
    assert row["q_4_vec"] == [1.0] * 4
    assert row["toc_kwd"] == "toc"


def test_b4_legacy_toc_is_not_written_when_no_row_has_a_dense_vector():
    assert legacy_toc([chunk("c2", "<br>", page_num_int=[1], top_int=[0])]) is None


# --- B8: the chunk routes (api/apps/restful_apis/chunk_api.py) -------------------------------------------
# chunk_api imports only inside the app; its vector helpers are taken from the source by name and run against
# stand-ins (the lab's approach), and both routes are checked to call the helper.

CHUNK_API = REPO_ROOT / "api/apps/restful_apis/chunk_api.py"
CHUNK_HELPERS = ("_chunk_embedding_text", "_encode_chunk_dense", "_attach_chunk_sparse_vector", "_attach_chunk_vectors")


def chunk_api_defs():
    tree = ast.parse(CHUNK_API.read_text())
    return {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}


def chunk_api_helpers():
    from rag.utils import sparse_vector as sv

    defs = chunk_api_defs()
    module = ast.Module(body=[defs[n] for n in CHUNK_HELPERS], type_ignores=[])
    ns = {"chunk_embedding_text": chunk_embedding_text, "truncate": lambda t, n: t,
          "build_sparse_text": sv.build_sparse_text, "attach_sparse_vector": sv.attach_sparse_vector,
          "sparse_source_text": sv.sparse_source_text,
          "_encode_with_request_user": lambda mdl, texts, req: mdl.encode(texts)}
    exec(compile(module, str(CHUNK_API), "exec"), ns)
    return ns


@pytest.mark.parametrize("d", [{"content_with_weight": "<table><tr><td></td></tr></table>"},
                               {"content_with_weight": "&nbsp;", "question_kwd": ["<br>"]}])
def test_b8_markup_only_chunks_get_no_encode_and_no_vector_keys(d):
    ns = chunk_api_helpers()
    doc = SimpleNamespace(name="Book.pdf", parser_config={})
    model = Dense()
    tokens = ns["_attach_chunk_vectors"](model, {}, doc, d, ns["_chunk_embedding_text"](d), None)
    assert (tokens, model.calls, model.sparse_inputs, dense_keys(d)) == (0, [], [], [])
    assert SPARSE_VECTOR_FIELD not in d


def test_b8_preservation_a_chunk_with_text_gets_its_vectors():
    ns = chunk_api_helpers()
    doc = SimpleNamespace(name="Book.pdf", parser_config={})
    model = Dense()
    d = {"docnm_kwd": "Book.pdf", "content_with_weight": "Real text."}
    assert ns["_attach_chunk_vectors"](model, {}, doc, d, ns["_chunk_embedding_text"](d), None) == 2
    assert model.calls == [["Book.pdf", "Real text."]]
    assert dense_keys(d) == ["q_4_vec"]
    assert model.sparse_inputs == ["Book.pdf\nReal text."]
    assert SPARSE_VECTOR_FIELD in d


@pytest.mark.parametrize("route", ["add_chunk", "update_chunk"])
def test_b8_both_routes_go_through_the_helper(route):
    defs = chunk_api_defs()
    called = {n.func.id for n in ast.walk(defs[route]) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert "_attach_chunk_vectors" in called, route
    assert "_encode_chunk_dense" not in called, route


# --- B10 + B16: RAPTOR -----------------------------------------------------------------------------------


def test_b10_legacy_rows_without_evidence_text_are_counted_apart(caplog):
    from rag.svr import task_executor as ex

    rows = [{"content_with_weight": "Alpha.", "q_4_vec": [1.0] * 4},
            {"content_with_weight": "<br>"},
            {"content_with_weight": "", "question_kwd": [""]},
            {"content_with_weight": "Beta.", "q_8_vec": [1.0] * 8},
            {"content_with_weight": "Gamma.", "q_4_vec": None}]
    with caplog.at_level(logging.WARNING):
        chunks, missing, without_text = ex.raptor_source_chunks(rows, "q_4_vec", "d1")
    assert ([c[0] for c in chunks], missing, without_text) == (["Alpha."], 2, 2)
    assert len([r for r in caplog.records if r.levelno >= logging.WARNING]) == 2
    assert ex.RAPTOR_SOURCE_FIELDS[1:] == ["question_kwd", "artifact_label"]


def test_b16_both_executors_share_raptor_source_rows():
    from rag.svr import task_executor as ex
    from rag.svr.task_executor_refactor import raptor_service as rs

    assert ex.raptor_source_rows is rs.raptor_source_rows


def test_b16_legacy_loaders_use_the_shared_rule():
    # Both legacy loaders in run_raptor_for_kb (per-document and dataset-level) go through raptor_source_chunks
    # and select the evidence fields.
    tree = ast.parse((REPO_ROOT / "rag/svr/task_executor.py").read_text())
    fn = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "run_raptor_for_kb")
    calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "raptor_source_chunks"]
    assert len(calls) == 2
    chunk_lists = [n for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "chunk_list"]
    assert chunk_lists
    for call in chunk_lists:
        fields = next(k.value for k in call.keywords if k.arg == "fields")
        assert "RAPTOR_SOURCE_FIELDS" in {n.id for n in ast.walk(fields) if isinstance(n, ast.Name)}


class _RaptorRetriever:
    def __init__(self):
        self.fields = []

    def chunk_list(self, doc_id, tenant_id, kb_ids, fields=None, **_kw):
        self.fields.append(list(fields))
        return [{"id": f"{doc_id}-a", "content_with_weight": "Alpha.", "q_4_vec": [1.0] * 4},
                {"id": f"{doc_id}-b", "content_with_weight": "<br>"},
                {"id": f"{doc_id}-c", "content_with_weight": "Gamma."}]


def raptor_svc(messages):
    from rag.svr.task_executor_refactor import raptor_service as rs

    svc = rs.RaptorService.__new__(rs.RaptorService)
    svc._task_context = SimpleNamespace(tenant_id="t1", kb_id="kb1", progress_cb=lambda **k: messages.append(k.get("msg", "")))
    return svc


def test_b16_refactored_per_doc_loader_counts_rows_without_evidence_text_apart(monkeypatch):
    retriever, messages = _RaptorRetriever(), []
    monkeypatch.setattr(settings, "retriever", retriever, raising=False)
    chunks = raptor_svc(messages)._load_doc_chunks("d1", "q_4_vec")
    assert [c[2] for c in chunks] == ["d1-a"]
    assert {"question_kwd", "artifact_label"} <= set(retriever.fields[0])
    assert any("1 chunks without evidence text" in m for m in messages), messages
    assert any("Skipped 1 chunks without vector field" in m for m in messages), messages


def test_b16_refactored_dataset_loader_counts_rows_without_evidence_text_apart(monkeypatch):
    retriever, messages = _RaptorRetriever(), []
    monkeypatch.setattr(settings, "retriever", retriever, raising=False)
    chunks = raptor_svc(messages)._load_all_doc_chunks(["d1", "d2", "d3"], "q_4_vec", {"d3"})
    assert [c[2] for c in chunks] == ["d1-a", "d2-a"]
    assert len(retriever.fields) == 2
    for fields in retriever.fields:
        assert {"question_kwd", "artifact_label"} <= set(fields)
    assert any("2 chunks without evidence text" in m for m in messages), messages
    assert any("Skipped 2 chunks without vector field" in m for m in messages), messages


def summarizer(reply):
    embedded = []

    async def chat(system, history, gen_conf):
        return reply

    async def encode(txt):
        embedded.append(txt)
        return np.ones(4, dtype=np.float32)

    fake = SimpleNamespace(_check_task_canceled=lambda *a: None, _llm_model=SimpleNamespace(max_length=4096), _max_token=256,
                           _prompt="{cluster_content}", _chat=chat, _embedding_encode=encode, _error_count=0, _max_errors=3)
    return fake, embedded


@pytest.mark.parametrize("reply", ["", "  \n", "<br>&nbsp;"])
def test_b16_a_summary_without_evidence_text_is_not_embedded(reply):
    from rag.advanced_rag.knowlege_compile.raptor import RecursiveAbstractiveProcessing4TreeOrganizedRetrieval as Raptor

    fake, embedded = summarizer(reply)
    assert run(Raptor._summarize_texts(fake, ["alpha", "beta"])) is None
    assert (embedded, fake._error_count) == ([], 0)


def test_b16_preservation_a_summary_with_text_is_embedded():
    from rag.advanced_rag.knowlege_compile.raptor import RecursiveAbstractiveProcessing4TreeOrganizedRetrieval as Raptor

    fake, embedded = summarizer("Title\nRivers flood.")
    assert run(Raptor._summarize_texts(fake, ["alpha", "beta"]))[1] == "Title\nRivers flood."
    assert embedded == ["Title\nRivers flood."]


# --- B11: readers give a vector-less chunk [] -------------------------------------------------------------


class FakeReadStore:
    def __init__(self, rows):
        self.rows = rows

    def get(self, cid, index, kb_ids):
        return copy.deepcopy(self.rows.get(cid))

    def search(self, *args, **kwargs):
        return "res"

    def get_fields(self, res, fields):
        return {"toc": {"content_with_weight": json.dumps([{"title": "Intro", "chunk_id": "0"}])}}


def dealer(rows):
    from rag.nlp.search import Dealer

    return Dealer(FakeReadStore(rows))


def test_b11_retrieval_by_toc_gives_a_chunk_without_vector_an_empty_one():
    from rag.nlp.search import Dealer

    rows = {"t1": {"content_ltks": "", "content_with_weight": "<br>", "kb_id": "kb1", "doc_id": "d1"},
            "t2": {"content_ltks": "x", "content_with_weight": "x", "kb_id": "kb1", "doc_id": "d1", "q_4_vec": [0.5] * 4}}

    async def identity(self, chunks, kb_ids):
        return chunks

    async def relevant(query, toc, chat_mdl, n):
        return [("t1", 0.9), ("t2", 0.8)]

    seed = [{"chunk_id": "s", "doc_id": "d1", "kb_id": "kb1", "similarity": 0.1, "vector": [0.1] * 4}]
    with (
        mock.patch.object(Dealer, "annotate_group_displays", identity),
        mock.patch("rag.prompts.generator.relevant_chunks_with_toc", relevant),
    ):
        out = run(dealer(rows).retrieval_by_toc("q", seed, ["t"], None, topn=6))
    vectors = {c["chunk_id"]: c["vector"] for c in out}
    assert (vectors["t1"], vectors["t2"]) == ([], [0.5] * 4)


def test_b11_retrieval_by_children_gives_a_parent_without_vector_an_empty_one_and_dim_is_real():
    import api.db.services.dialog_service as dialog

    rows = {"m1": {"content_with_weight": "Parent.", "kb_id": "kb1", "doc_id": "d1"}}
    children = [{"chunk_id": "k1", "mom_id": "m1", "kb_id": "kb1", "content_ltks": "", "similarity": 0.9},
                {"chunk_id": "k2", "kb_id": "kb1", "content_ltks": "y", "similarity": 0.5, "vector": [0.5] * 4}]
    out = dealer(rows).retrieval_by_children(children, ["t"])
    assert [c["vector"] for c in out] == [[], [0.5] * 4]
    # the dialog's citation hydration takes its dimension from the first real vector (N8)
    seen = {}

    class Retriever:
        async def fetch_chunk_vectors(self, ids, tenant_ids, kb_ids, dim):
            seen.update(ids=list(ids), dim=dim)
            return {}

    with (
        mock.patch.object(dialog.settings, "DOC_ENGINE_INFINITY", False, create=True),
        mock.patch.object(dialog.settings, "DOC_ENGINE_OCEANBASE", False, create=True),
        mock.patch.object(dialog.settings, "DOC_ENGINE_SERENEDB", False, create=True),
    ):
        run(dialog._hydrate_chunk_vectors(Retriever(), out, ["t"], ["kb1"]))
    assert seen == {"ids": ["m1"], "dim": 4}


# --- B12: upload and rechunk -----------------------------------------------------------------------------


def test_b12_upload_encodes_only_chunks_with_evidence_text():
    from api.db.services.document_service import embed_upload_chunks

    docs = corpus()
    model = Dense()
    size, tokens = embed_upload_chunks(model, docs, "Book.pdf")
    assert (size, tokens) == (4, 3)
    assert encoded(model, skip_title=False) == [d["content_with_weight"] for d in docs if d["id"] in EVIDENCE]
    assert_partitioned(docs)


def test_b12_upload_without_any_evidence_text_the_index_size_is_the_titles():
    from api.db.services.document_service import embed_upload_chunks

    none = [chunk("c2", "<br>")]
    model = Dense()
    assert embed_upload_chunks(model, none, "Book.pdf")[0] == 4
    assert model.calls == [["Book.pdf"]]
    assert_partitioned(none, evidence=set())


class FakeRechunkStore:
    def __init__(self, rows):
        self.rows, self.inserted = rows, []

    def index_exist(self, *args):
        return True

    def search(self, *args, **kwargs):
        return "res"

    def get_fields(self, res, fields):
        return {r["id"]: {k: v for k, v in r.items() if k != "id"} for r in self.rows}

    def insert(self, rows, index, kb_id):
        self.inserted.extend(rows)
        return []

    def update(self, *args, **kwargs):
        return True


def test_b12_rechunk_encodes_only_evidence_rows_and_inserts_the_whole_batch():
    from rag.svr.task_executor_refactor.chunk_post_processor import rechunk_doc_by_tree

    rows = [{"id": "a", "doc_id": "d1", "docnm_kwd": "Book.pdf", "content_with_weight": "Alpha text.", "page_num_int": [1], "top_int": [1]},
            {"id": "b", "doc_id": "d1", "docnm_kwd": "Book.pdf", "content_with_weight": "Beta text.", "page_num_int": [1], "top_int": [2]},
            {"id": "c", "doc_id": "d1", "docnm_kwd": "Book.pdf", "content_with_weight": "<table><tr><td> </td></tr></table>", "page_num_int": [2], "top_int": [1]},
            {"id": "d", "doc_id": "d1", "docnm_kwd": "Book.pdf", "content_with_weight": "<br>", "page_num_int": [2], "top_int": [2]}]
    tree = {"children": [{"children": [{"source_chunk_ids": ["a"]}, {"source_chunk_ids": ["b"]}]},
                         {"children": [{"source_chunk_ids": ["c"]}, {"source_chunk_ids": ["d"]}]}]}
    store = FakeRechunkStore(rows)
    model = Dense()
    handler = SimpleNamespace(_task_context=SimpleNamespace(tenant_id="t1", kb_id="kb1", doc_id="d1"))
    with mock.patch("rag.svr.task_executor_refactor.chunk_post_processor.settings") as cpp_settings:
        cpp_settings.docStoreConn = store
        run(rechunk_doc_by_tree(handler, tree, "tpl", model))
    assert model.calls == [["x"], ["Alpha text.\n\nBeta text."]]  # the dimension probe, then the evidence row only
    assert len(store.inserted) == 2  # the row without evidence text is still inserted
    by_text = {r["content_with_weight"]: r for r in store.inserted}
    text_row = by_text["Alpha text.\n\nBeta text."]
    assert dense_keys(text_row) == ["q_4_vec"] and SPARSE_VECTOR_FIELD in text_row
    blank = next(r for r in store.inserted if r is not text_row)
    assert dense_keys(blank) == []
    assert SPARSE_VECTOR_FIELD not in blank


# --- B13: heading-prefix re-embed (artifact enrichment) --------------------------------------------------


def hp_chunk(cid, order, text, layout, **fields):
    return dict({"id": cid, "doc_id": "d1", "chunk_order_int": str(order), "chunk_sub_ord_int": "0", "content_with_weight": text,
                 "page_num_int": ["1"], "source_blocks_json": json.dumps([{"layout": layout, "matched_by_tag": True, "text": text}])}, **fields)


def test_b13_targets_require_evidence_text():
    from rag.svr.task_executor_refactor.artifact_enrichment import plan_heading_prefixes

    chunks = [hp_chunk("h1", 1, "Methods", "section_header"), hp_chunk("b1", 2, "We sampled ten sites.", "text"),
              hp_chunk("b2", 3, "&nbsp;", "text"), hp_chunk("b3", 4, "<td>&#160;</td>", "text")]
    assert plan_heading_prefixes(chunks) == [("b1", "Methods")]


def test_b13_preservation_a_child_whose_evidence_is_its_questions_stays_a_target():
    from rag.svr.task_executor_refactor.artifact_enrichment import plan_heading_prefixes

    chunks = [hp_chunk("h1", 1, "Methods", "section_header"), hp_chunk("b4", 2, "&nbsp;", "text", question_kwd=["What floods?"])]
    assert plan_heading_prefixes(chunks) == [("b4", "Methods")]


def test_b13_the_enrichment_select_fields_carry_the_questions():
    from rag.svr.task_executor_refactor.artifact_enrichment import ENRICHMENT_SELECT_FIELDS

    assert "question_kwd" in ENRICHMENT_SELECT_FIELDS


class FakeEnrichStore:
    def __init__(self, rows):
        self.rows, self.inserted = rows, []

    def get(self, cid, index, kb_ids):
        return copy.deepcopy(self.rows.get(cid))

    def insert(self, points, index, kb_id):
        self.inserted.extend(copy.deepcopy(points))
        return []


def reembed_for_doc(monkeypatch, ordered, stored):
    from rag.svr import task_executor as ex
    from rag.svr.task_executor_refactor.artifact_enrichment import reembed_heading_prefixes_for_doc

    store = FakeEnrichStore(stored)
    monkeypatch.setattr(settings, "docStoreConn", store, raising=False)
    monkeypatch.setattr(ex, "embed_limiter", Limiter())
    model = Dense(sparse=False)
    counts = run(reembed_heading_prefixes_for_doc(tenant_id="t1", kb_id="kb1", doc_id="d1", docnm="Book.pdf", language="English",
                                                  parser_config={}, ordered_chunks=ordered, embedding_model=model, enabled=True))
    return counts, store, model


@pytest.mark.parametrize("evidence,probe", [({"question_kwd": ["What floods?"]}, "What floods?"),
                                            ({"artifact_label": "Figure 2"}, "Figure 2")])
def test_b13_rollback_reembeds_a_child_whose_evidence_is_its_questions_or_label(monkeypatch, evidence, probe):
    # A marked child with no heading in scope rolls back; its stored content is entity-only, so its evidence text
    # is its questions or label alone. The rollback must re-create ingestion's embedding of the stored row.
    ordered = [hp_chunk("b1", 1, "&nbsp;", "text", heading_prefix_kwd="Old Heading", **evidence)]
    stored = {"b1": dict({"id": "b1", "doc_id": "d1", "docnm_kwd": "Book.pdf", "content_with_weight": "&nbsp;", "content_ltks": "",
                          "heading_prefix_kwd": "Old Heading", "q_4_vec": [9.0] * 4}, **evidence)}
    counts, store, model = reembed_for_doc(monkeypatch, ordered, stored)
    assert counts == (0, 1, 0)
    texts = encoded(model)
    assert any(probe in t for t in texts), model.calls
    assert "None" not in texts
    (point,) = store.inserted
    assert dense_keys(point) == ["q_4_vec"] and point["q_4_vec"] != [9.0] * 4
    assert point["heading_prefix_kwd"] == "" and point["content_with_weight"] == "&nbsp;"


def test_b13_preservation_apply_embeds_the_heading_and_the_content(monkeypatch):
    ordered = [hp_chunk("h1", 1, "Methods", "section_header"), hp_chunk("b1", 2, "We sampled ten sites.", "text")]
    stored = {"b1": {"id": "b1", "doc_id": "d1", "docnm_kwd": "Book.pdf", "content_with_weight": "We sampled ten sites.",
                     "content_ltks": "we sampled ten sites", "heading_prefix_kwd": "", "q_4_vec": [9.0] * 4}}
    counts, store, model = reembed_for_doc(monkeypatch, ordered, stored)
    assert counts == (1, 0, 0)
    assert encoded(model) == ["Methods\nWe sampled ten sites."]
    (point,) = store.inserted
    assert point["heading_prefix_kwd"] == "Methods" and dense_keys(point) == ["q_4_vec"]
    assert point["content_with_weight"] == "We sampled ten sites."


# --- B14: a chunk without vectors stays citable by its text ----------------------------------------------


class _CiteModel:
    def encode(self, texts):
        return np.array([[1.0, 0.0, 0.0, 0.0] for _ in texts], dtype=np.float32), len(texts)


def cite(answer):
    from api.db.services.reference_payload import citation_text_for_chunk

    hydrated = {"content_with_weight": "", "vision_expansion": "Rivers flood the valley every spring season", "vector": []}
    other = {"content_with_weight": "Quantum lattices oscillate", "vector": [0.0, 1.0, 0.0, 0.0]}
    chunks = [hydrated, other]
    return dealer({}).insert_citations(answer, [citation_text_for_chunk(c) for c in chunks], [c["vector"] for c in chunks],
                                       _CiteModel(), tkweight=0.7, vtweight=0.3)


def test_b14_preservation_a_chunk_without_vectors_is_cited_by_its_text():
    _, idx = cite("Rivers flood the valley every spring season.\n")
    assert "0" in idx


def test_b14_preservation_without_overlap_it_is_not_cited():
    _, idx = cite("Mountain goats climb steep granite cliffs.\n")
    assert "0" not in idx


# --- class (b): constructions that make a chunk row's content carry evidence text ------------------------


@pytest.mark.parametrize("value", [{}, [], "", {"a": "<br>"}, {"a": "&nbsp;"}, [{"b": " "}], None])
def test_classb_json_content_always_has_evidence_text(value):
    from common.string_utils import has_evidence_text

    assert has_evidence_text(None, json.dumps(value, ensure_ascii=False))
    assert has_evidence_text([], json.dumps(value))


def test_classb_join_member_ocr_is_empty_or_has_evidence_text():
    from common.string_utils import has_evidence_text
    from rag.svr.task_executor_refactor.artifact_enrichment import _join_member_ocr

    by_id = {"a": {"content_with_weight": "<td>&nbsp;</td>"}, "b": {"content_with_weight": "Real-"}, "c": {"content_with_weight": "text"}}
    assert _join_member_ocr(["a"], by_id) == ""
    assert has_evidence_text(None, _join_member_ocr(["a", "b", "c"], by_id))
