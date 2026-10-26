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
"""Invariant 197 (Go-lab register RC-21, retrieval half): a rerank call that fails still
falls back to the fused (RRF) order, but the fallback is recorded on the request so the
response can carry a marker. The record is a ContextVar opened per request (default
``None``): outside an open record nothing is collected, which is the chat path today.
The two WARNING templates, the function name and the file stay byte-identical: the lab's
recorder matches ``record.msg``, ``funcName`` and ``pathname``."""

import asyncio
import logging
from types import SimpleNamespace
from unittest import mock

import common.settings  # noqa: F401  (resolves the settings/redis import cycle first)
from common import settings
from rag.nlp import search

MULTIMODAL_WARNING = (
    "Post-fusion multimodal rerank failed (%s); falling back to RRF order. "
    "Downstream mode selection may differ from rerank-success runs because "
    "RRF top-N ordering is not cross-encoder calibrated. Fix the rerank "
    "endpoint to restore consistent mode selection."
)
CROSS_ENCODER_WARNING = "Post-fusion cross-encoder rerank failed (%s); falling back to RRF order."


class StubReranker:
    """A reranker with the LLMBundle surface the post-fusion rerank reads; no network."""

    def __init__(self, multimodal, fail=False):
        self.multimodal = multimodal
        self.fail = fail
        self.model_name = "stub-reranker"

    def supports_multimodal(self):
        return self.multimodal

    def image_refusal(self, image):
        return None

    def score_multimodal(self, query, payloads):
        if self.fail:
            raise RuntimeError("stub /score failure")
        return [0.5 for _ in payloads], 3

    def similarity(self, query, docs):
        if self.fail:
            raise RuntimeError("stub similarity failure")
        return [0.5 for _ in docs], 3


def candidate(name, text, score):
    return {"name": name, "score": score, "ranked_chunk": {"chunk_id": name, "content_with_weight": text}}


def candidates():
    return [candidate("A", "alpha", 0.9), candidate("B", "beta", 0.8)]


async def rerank(model, cands=None):
    dealer = object.__new__(search.Dealer)
    with mock.patch.object(settings, "STORAGE_IMPL", SimpleNamespace(get=lambda **kw: None), create=True):
        return await dealer._rerank_candidates_post_fusion(candidates() if cands is None else cands, "question", model)


async def recorded(model, cands=None):
    token = search.begin_rerank_fallback_record()
    try:
        out = await rerank(model, cands)
        return out, search.rerank_fallbacks()
    finally:
        search.end_rerank_fallback_record(token)


def _fallback_records(caplog):
    return [r for r in caplog.records if "falling back to RRF order" in r.getMessage()]


def test_a_failing_multimodal_rerank_is_recorded_with_the_verbatim_warning(caplog):
    with caplog.at_level(logging.WARNING):
        out, records = asyncio.run(recorded(StubReranker(multimodal=True, fail=True)))
    assert [c["name"] for c in out] == ["A", "B"]
    assert records == [{"kind": "multimodal", "error": "stub /score failure"}]
    (record,) = _fallback_records(caplog)
    assert record.msg == MULTIMODAL_WARNING
    assert record.funcName == "_rerank_candidates_post_fusion"
    assert record.pathname.endswith("rag/nlp/search.py")
    assert record.levelno == logging.WARNING


def test_a_failing_cross_encoder_rerank_is_recorded_with_the_verbatim_warning(caplog):
    with caplog.at_level(logging.WARNING):
        out, records = asyncio.run(recorded(StubReranker(multimodal=False, fail=True)))
    assert [c["name"] for c in out] == ["A", "B"]
    assert records == [{"kind": "cross_encoder", "error": "stub similarity failure"}]
    (record,) = _fallback_records(caplog)
    assert record.msg == CROSS_ENCODER_WARNING
    assert record.funcName == "_rerank_candidates_post_fusion"
    assert record.pathname.endswith("rag/nlp/search.py")


def test_a_healthy_rerank_records_nothing():
    for multimodal in (True, False):
        out, records = asyncio.run(recorded(StubReranker(multimodal=multimodal)))
        assert len(out) == 2
        assert records == []


def test_without_an_open_record_a_fallback_is_logged_and_not_collected(caplog):
    # Read the var inside the task that ran the rerank: asyncio.run copies the context.
    async def fallback_in_a_request_that_opened_no_record():
        assert search.rerank_fallback_records.get() is None
        out = await rerank(StubReranker(multimodal=True, fail=True))
        return out, search.rerank_fallback_records.get(), search.rerank_fallbacks()

    with caplog.at_level(logging.WARNING):
        out, var_after, fallbacks_after = asyncio.run(fallback_in_a_request_that_opened_no_record())
    assert [c["name"] for c in out] == ["A", "B"]
    assert _fallback_records(caplog), "the operator-visible WARNING must stay"
    assert var_after is None
    assert fallbacks_after == []


def test_one_record_collects_every_fallback_of_the_request_and_ends_clean():
    async def two_calls_then_a_fresh_record():
        token = search.begin_rerank_fallback_record()
        await rerank(StubReranker(multimodal=True, fail=True))
        await rerank(StubReranker(multimodal=False, fail=True))
        collected = search.rerank_fallbacks()
        # A record opened while another is still open is fresh too (no list is ever reused).
        inner = search.begin_rerank_fallback_record()
        fresh_while_open = search.rerank_fallbacks()
        search.end_rerank_fallback_record(inner)
        search.end_rerank_fallback_record(token)
        after_end = (search.rerank_fallback_records.get(), search.rerank_fallbacks())
        token = search.begin_rerank_fallback_record()
        fresh = search.rerank_fallbacks()
        search.end_rerank_fallback_record(token)
        return collected, fresh_while_open, after_end, fresh

    collected, fresh_while_open, after_end, fresh = asyncio.run(two_calls_then_a_fresh_record())
    assert [r["kind"] for r in collected] == ["multimodal", "cross_encoder"]
    assert fresh_while_open == []
    assert after_end == (None, [])
    assert fresh == []


def test_concurrent_requests_do_not_share_a_record():
    async def request(model):
        token = search.begin_rerank_fallback_record()
        try:
            await rerank(model)
            await asyncio.sleep(0)
            return search.rerank_fallbacks()
        finally:
            search.end_rerank_fallback_record(token)

    async def both():
        return await asyncio.gather(
            request(StubReranker(multimodal=True, fail=True)),
            request(StubReranker(multimodal=True)),
        )

    failing, healthy = asyncio.run(both())
    assert [r["kind"] for r in failing] == ["multimodal"]
    assert healthy == []


def test_nothing_to_score_records_nothing():
    textless = [candidate("A", "", 0.9), candidate("B", "   ", 0.8)]
    out, records = asyncio.run(recorded(StubReranker(multimodal=True, fail=True), textless))
    assert [c["name"] for c in out] == ["A", "B"]
    assert records == []


def test_no_reranker_records_nothing():
    out, records = asyncio.run(recorded(None))
    assert [c["name"] for c in out] == ["A", "B"]
    assert records == []
