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
"""Invariant 197 (RC-21, retrieval half; operator decision D-C1): the shared search bot's
``POST /searchbots/retrieval_test`` answers a top-level ``"rerank_fallback": true`` beside
``code``/``message``/``data`` when the reranker failed; absent otherwise; never inside
``data``. The retriever stand-in runs the real post-fusion rerank helper."""

import asyncio
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import common.settings  # noqa: F401  (resolves the settings/redis import cycle first)
import rag.nlp.search as real_search  # the real module, imported before the loader installs its stubs

HERE = Path(__file__).resolve().parent


def _loader():
    name = "test_agentbots_access_control_loader"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, HERE / "test_agentbots_access_control.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


class StubReranker:
    def __init__(self, fail):
        self.fail = fail
        self.model_name = "stub-reranker"

    def supports_multimodal(self):
        return True

    def image_refusal(self, image):
        return None

    def score_multimodal(self, query, payloads):
        if self.fail:
            raise RuntimeError("stub /score failure")
        return [0.5 for _ in payloads], 3


class FallbackRetriever:
    def __init__(self, model):
        self.model = model

    async def retrieval(self, question, embd_mdl, tenant_ids, kb_ids, page, size, *args, rerank_mdl=None, **kwargs):
        cands = [
            {"name": "A", "score": 0.9, "ranked_chunk": {"chunk_id": "A", "content_with_weight": "alpha"}},
            {"name": "B", "score": 0.8, "ranked_chunk": {"chunk_id": "B", "content_with_weight": "beta"}},
        ]
        if rerank_mdl is not None:
            dealer = object.__new__(real_search.Dealer)
            with mock.patch.object(real_search.settings, "STORAGE_IMPL", SimpleNamespace(get=lambda **kw: None), create=True):
                await dealer._rerank_candidates_post_fusion(cands, question, self.model)
        return {"total": 1, "chunks": [{"id": "c1", "content_with_weight": "alpha", "vector": [0.1]}], "doc_aggs": []}


def _route(monkeypatch, fail):
    module = _loader()._load_bot_api(monkeypatch, accessible=True, calls={})
    kb = SimpleNamespace(id="kb-1", tenant_id="tenant-kb", embd_id="embd-1")
    monkeypatch.setattr(module, "RetCode", SimpleNamespace(SUCCESS=0, DATA_ERROR=102, OPERATING_ERROR=103))
    monkeypatch.setattr(module, "LLMType", SimpleNamespace(CHAT="chat", EMBEDDING="embedding", RERANK="rerank"))
    monkeypatch.setattr(module, "KnowledgebaseService", SimpleNamespace(accessible=lambda *_a, **_k: True, get_by_id=lambda _id: (True, kb)))
    monkeypatch.setattr(module, "LLMBundle", lambda *_args, **_kwargs: SimpleNamespace())
    monkeypatch.setattr(module, "resolve_model_config", lambda *_args, **_kwargs: {"llm_name": "m"})
    monkeypatch.setattr(module, "label_question", lambda *_args, **_kwargs: ["lbl"])
    monkeypatch.setattr(module, "_resolve_reference_metadata", lambda *_args, **_kwargs: (False, None), raising=False)
    monkeypatch.setattr(module.settings, "retriever", FallbackRetriever(StubReranker(fail=fail)), raising=False)

    async def request_json():
        return {"question": "q", "kb_id": ["kb-1"], "rerank_id": "rerank-1"}

    module.get_request_json = request_json
    return module


def test_a_failed_rerank_marks_the_searchbot_retrieval_envelope(monkeypatch):
    module = _route(monkeypatch, fail=True)
    res = asyncio.run(module.retrieval_test_embedded(tenant_id="tenant-1"))
    assert res["code"] == 0, res
    assert res["rerank_fallback"] is True, res
    assert "rerank_fallback" not in res["data"], res
    assert res["data"]["chunks"][0]["id"] == "c1", res


def test_a_healthy_rerank_leaves_the_searchbot_envelope_unmarked(monkeypatch):
    module = _route(monkeypatch, fail=False)
    res = asyncio.run(module.retrieval_test_embedded(tenant_id="tenant-1"))
    assert res["code"] == 0, res
    assert "rerank_fallback" not in res, res
