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
"""Invariant 158: catalog evidence mode needs an ENUMERATION request, not just a scattered
result shape. The structural signal only makes a turn a catalog candidate; the classified
answer shape decides; an unresolved shape keeps the structural decision (logged)."""

import asyncio
import time

import pytest

from api.db.services import dialog_service, vision_pipeline

# Same shapes as test_dialog_service_prompt_sanitization's structural tests.
DIVERSE = [
    {"doc_id": "doc-1", "page_num": p, "vision_scope": "region", "vision_hit": True, "source_branch": "vision+text", "image_id": f"region-{p}"}
    for p in (25, 28, 31, 34)
]
DENSE = [
    {"doc_id": "doc-1", "page_num": 142, "vision_scope": "page", "vision_hit": True, "source_branch": "vision+text"},
    {"doc_id": "doc-1", "page_num": 142, "vision_scope": "region", "vision_hit": True, "source_branch": "vision+text", "image_id": "region-142"},
    {"doc_id": "doc-1", "page_num": 142, "vision_scope": "region", "vision_hit": True, "source_branch": "vision+text", "image_id": "region-142b"},
    {"doc_id": "doc-2", "page_num": 72, "vision_scope": "region", "vision_hit": True, "source_branch": "vision+text", "image_id": "region-72"},
]
TERMS_DIVERSE = {"figures", "spherical", "division"}
TERMS_DENSE = {"accupuncture", "points", "used", "nausea"}


def _mode(chunks, terms, **kw):
    return dialog_service._structural_prompt_selection_mode(chunks, max_chunks=4, symbol_sensitive_query=False, query_terms=terms, **kw)


@pytest.mark.p2
@pytest.mark.parametrize("shape,expected", [(None, "catalog"), ("enumerate", "catalog"), ("focused", "ranked"), ("unresolved", "ranked")])
def test_scattered_results_enter_catalog_only_for_an_enumeration_request(shape, expected):
    assert _mode(DIVERSE, TERMS_DIVERSE, answer_shape=shape) == expected


@pytest.mark.p2
@pytest.mark.parametrize("shape", [None, "enumerate", "focused", "unresolved"])
def test_shape_never_widens_catalog_entry(shape):
    # A coherent result window stays ranked whatever the request shape …
    assert _mode(DENSE, TERMS_DENSE, answer_shape=shape) == "ranked"
    # … and the planner's follow-up gate still blocks catalog for a continuation.
    assert _mode(DIVERSE, TERMS_DIVERSE, follow_up_mode="local_expand", answer_shape=shape) == "ranked"


@pytest.mark.p2
def test_catalog_candidate_is_the_structural_decision_alone():
    kw = {"symbol_sensitive_query": False, "max_chunks": 4}
    assert vision_pipeline.catalog_candidate(DIVERSE, query_terms=TERMS_DIVERSE, **kw) is True
    assert vision_pipeline.catalog_candidate(DENSE, query_terms=TERMS_DENSE, **kw) is False
    assert vision_pipeline.catalog_candidate(DIVERSE, query_terms=TERMS_DIVERSE, follow_up_mode="compare", **kw) is False
    assert vision_pipeline.catalog_candidate([], query_terms=TERMS_DIVERSE, **kw) is False


@pytest.mark.p2
def test_a_focused_request_keeps_the_ranked_order():
    selected, mode = vision_pipeline._select_prompt_evidence(
        DIVERSE, symbol_sensitive_query=False, max_chunks=4, query_terms=TERMS_DIVERSE, answer_shape="focused")
    assert mode == "ranked"
    assert [c["image_id"] for c in selected] == [c["image_id"] for c in DIVERSE]


# --- the classifier ---------------------------------------------------------------------------

class _Chat:
    llm_name = "fake-chat"
    max_length = 8192

    def __init__(self, replies, delay=0.0):
        self.replies = list(replies)
        self.delay = delay
        self.calls = 0

    async def async_chat(self, system, history, gen_conf=None):
        self.calls += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        return self.replies.pop(0) if self.replies else "not json"


@pytest.fixture
def _no_llm_cache(monkeypatch):
    import rag.graphrag.utils as gu

    monkeypatch.setattr(gu, "get_llm_cache", lambda *a, **k: None)
    monkeypatch.setattr(gu, "set_llm_cache", lambda *a, **k: None)


@pytest.mark.p2
def test_classifier_returns_the_validated_shape_and_its_cost(_no_llm_cache):
    from rag.prompts.generator import classify_answer_shape

    chat = _Chat(['{"shape": "focused"}'])
    shape, info = asyncio.run(classify_answer_shape("What does chapter 5.1 say?", [], chat, timeout_s=5))
    assert shape == "focused"
    assert info["outcome"] == "ok" and info["attempts"] == 1 and info["cache_hit"] is False


@pytest.mark.p2
def test_an_over_long_conversation_never_cuts_the_latest_question():
    # message_fit_in keeps a PREFIX; the conversation is fitted oldest-first so the question survives.
    from rag.prompts.generator import _answer_shape_prompt, num_tokens_from_string

    turns = [f"USER: earlier question {n} " + "filler " * 200 for n in range(30)]
    prompt, kept = _answer_shape_prompt("What does section 5.1 say about preparation?", turns, budget_tokens=2000)
    assert "What does section 5.1 say about preparation?" in prompt
    assert num_tokens_from_string(prompt) <= 2000
    assert 0 <= kept < len(turns)
    assert "earlier question 29" in prompt or kept == 0  # the most recent turns are the ones kept
    assert "earlier question 0 " not in prompt


@pytest.mark.p2
def test_a_request_longer_than_the_budget_keeps_its_beginning_and_its_end():
    # Resolved, not given up: the classifier sees the request's head AND tail within the budget —
    # message_fit_in alone would keep only the head and lose what is asked at the end.
    from rag.prompts.generator import _answer_shape_prompt, num_tokens_from_string

    question = "OPENING words here. " + "background detail " * 800 + "Please list every figure CLOSING."
    prompt, kept = _answer_shape_prompt(question, ["USER: older"], budget_tokens=600)
    assert num_tokens_from_string(prompt) <= 600
    assert "OPENING" in prompt and "CLOSING" in prompt and "[…]" in prompt
    assert kept == 0  # prior turns go first


@pytest.mark.p2
def test_the_classifier_never_touches_the_blocking_llm_cache(monkeypatch):
    # The LLM cache is a synchronous Redis call; a stalled Redis would block the event loop outside
    # the classifier's asyncio deadline. The classifier bypasses it.
    import rag.graphrag.utils as gu
    from rag.prompts.generator import classify_answer_shape

    def _forbidden(*_a, **_k):
        raise AssertionError("classifier must not use the LLM cache")

    monkeypatch.setattr(gu, "get_llm_cache", _forbidden)
    monkeypatch.setattr(gu, "set_llm_cache", _forbidden)
    shape, info = asyncio.run(classify_answer_shape("q", [], _Chat(['{"shape": "enumerate"}']), timeout_s=5))
    assert shape == "enumerate" and info["outcome"] == "ok" and info["cache_hit"] is False


@pytest.mark.p2
def test_invalid_classifier_output_is_unresolved_after_its_retry(_no_llm_cache):
    from rag.prompts.generator import classify_answer_shape

    chat = _Chat(['{"shape": "maybe"}', '{"nope": 1}'])
    shape, info = asyncio.run(classify_answer_shape("q", [], chat, timeout_s=5))
    assert shape is None and info["outcome"] == "invalid_output" and info["attempts"] == 2


@pytest.mark.p2
def test_a_slow_classifier_is_cut_at_its_deadline(_no_llm_cache):
    from rag.prompts.generator import classify_answer_shape

    chat = _Chat(['{"shape": "enumerate"}'], delay=3.0)
    started = time.monotonic()
    shape, info = asyncio.run(classify_answer_shape("q", [], chat, timeout_s=0.3))
    assert shape is None and info["outcome"] == "timeout"
    assert time.monotonic() - started < 1.5  # bounded by the deadline, not the provider


@pytest.mark.p2
def test_deadline_setting(monkeypatch):
    from rag.prompts import generator

    monkeypatch.delenv(generator._ANSWER_SHAPE_TIMEOUT_ENV, raising=False)
    assert generator.answer_shape_timeout_s() == 20.0
    monkeypatch.setenv(generator._ANSWER_SHAPE_TIMEOUT_ENV, "7.5")
    assert generator.answer_shape_timeout_s() == 7.5
    for bad in ("soon", "inf", "nan", "-3", "0"):
        monkeypatch.setenv(generator._ANSWER_SHAPE_TIMEOUT_ENV, bad)
        assert generator.answer_shape_timeout_s() == 20.0, bad


# --- the answer-stage trace --------------------------------------------------------------------

@pytest.mark.p2
def test_answer_evidence_status_reports_only_what_the_answer_used():
    chunks = [{"chunk_id": f"c{i}"} for i in range(4)]
    status = dialog_service._answer_evidence_status
    # grounded: only chunks whose [Evidence i] survived grounding
    assert status("grounded", chunks, {1, 3}) == {"c1": "in_grounded_evidence", "c3": "in_grounded_evidence"}
    # a fixed grounding-failure reply used no evidence at all
    assert status("direct_failure_answer", chunks, {0, 1}) == {}
    assert status("text", chunks[:2], set()) == {"c0": "in_answer_prompt", "c1": "in_answer_prompt"}
    assert status("extraction", chunks[:1], set()) == {"c0": "sent_to_grounder"}
    assert status("grounded", chunks, {9}) == {}  # an out-of-range index is not a chunk
    # condensed fallback: only the ID blocks the budget packing kept, with their kept status
    kept = {0: "in_answer_prompt", 2: "in_answer_prompt_trimmed"}
    assert status("condensed_fallback", chunks, set(), kept) == {"c0": "in_answer_prompt", "c2": "in_answer_prompt_trimmed"}
    assert status("condensed_fallback", chunks, set(), {}) == {}
