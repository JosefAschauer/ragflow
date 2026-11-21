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
"""RC-232a (design `docs/develop/audits/prodbug_round4_20261025/design_RC232a.md`): with citations off
(`quote=False`) the grounded Stage-2 route asks for no citation channel and writes none; with citations on every
prompt is byte-identical to the pre-change render. Scripted models only. Each pin names the mutation that fails it."""

import hashlib
import logging
import os
import sys
from copy import deepcopy
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_dialog_service_final_answer as fa  # noqa: E402
import test_evidence_unit_stage2_inv231 as s2  # noqa: E402
import test_grounding_route_inv231 as routes  # noqa: E402

from api.db.services import dialog_service  # noqa: E402
from api.db.services.follow_up import FollowUpPlan  # noqa: E402
from rag.prompts.generator import (  # noqa: E402
    ANSWER_REVISION_PROMPT, GROUNDED_EVIDENCE_WITH_PRIOR_PROMPT, PROMPT_JINJA_ENV, VISION_GROUNDED_ANSWER_PROMPT,
)

pytestmark = pytest.mark.p2


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    s2._isolate(monkeypatch)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


# SHA-256 of the renders of the PRE-change templates (fork 545f27a75), computed in ragflow_test on 2026-11-20.
_GA_PRE = {
    (False, ""): "1c88fdf088ee6d746e031955aa3139617587da0e8471edb31ebc17c2284486a3",
    (False, "Section note X."): "369999f142bab27283f38ab8253c4e4a78a7b70f26b917961452bbfbf8ae72f9",
    (True, ""): "8341fdad620f7064610f9ef70933bf60a24a8b4e0fa47ea5dacac89bcda37e68",
    (True, "Section note X."): "a411e3ac535c210f1e89508538bf0042adf75e4fee80e03445fe98f5b95121d8",
}
_REV_PRE = "5c76941069534be33919ec83d99b88cde48c1517c04c84b7d4fac907f8c76d24"

# Every cite-mode instruction string; none may appear in a citations-off render (review r1 F0/F4).
_CITE_STRINGS = ("[ID:", "{{CLAIM", "CLAIM:", "claim_anchor_mode=", "Cite ", "cite each", "carry its",
                 "citation in rule G", "cited evidence", "cited sources", "cited material")


def _ga(**kwargs):
    return PROMPT_JINJA_ENV.from_string(VISION_GROUNDED_ANSWER_PROMPT).render(
        mode="qa", question="Q?", grounded_evidence="[Evidence 0, Page 1 | Identifier: MISSING] E.",
        domain_context="D", **kwargs)


def _rev(**kwargs):
    return PROMPT_JINJA_ENV.from_string(ANSWER_REVISION_PROMPT).render(
        answer="A [ID:0].", evidence="E", unsupported_claims="- x", ambiguous_claims="", **kwargs)


# --- P1/P2: the grounded answer and revision templates ------------------------------------------------------------


@pytest.mark.parametrize("flag", [{}, {"citations_off": False}], ids=["undefined", "false"])
@pytest.mark.parametrize("claim_anchor_mode,section_note", list(_GA_PRE))
def test_p1_cite_mode_grounded_prompt_is_byte_identical(flag, claim_anchor_mode, section_note):
    """Mutation: any edit to a cite-mode line, or a swap tag that leaves a newline → digest differs."""
    rendered = _ga(claim_anchor_mode=claim_anchor_mode, section_note=section_note, **flag)
    assert _sha(rendered) == _GA_PRE[(claim_anchor_mode, section_note)]


@pytest.mark.parametrize("flag", [{}, {"citations_off": False}], ids=["undefined", "false"])
def test_p1_cite_mode_revision_prompt_is_byte_identical(flag):
    assert _sha(_rev(**flag)) == _REV_PRE


@pytest.mark.parametrize("claim_anchor_mode", [False, True])
def test_p2_citations_off_grounded_prompt_asks_for_no_citation_channel(claim_anchor_mode):
    """Mutation: drop a variant (G/G1/G2, S, T, U1 examples, W, A, C2, I) → a cite string survives."""
    rendered = _ga(claim_anchor_mode=claim_anchor_mode, section_note="", citations_off=True)
    assert [s for s in _CITE_STRINGS if s in rendered] == []
    assert "Write the answer without citation markers, claim anchors, or a list of sources" in rendered
    assert "### Synthesis (composed from the sources)" in rendered


def test_p2_citations_off_revision_prompt_asks_for_no_markers():
    rendered = _rev(citations_off=True)
    assert "Preserve existing valid" not in rendered
    assert "Write the revised answer without citation markers." in rendered


# --- P3: the prior-excerpt composition (moved out of Python) ------------------------------------------------------


def test_p3_prior_heading_template_matches_the_old_fstring_and_drops_the_cite_ask_when_off():
    """Mutation: a heading change in cite mode, or the cite ask kept when off → fails."""
    old = ("[Prior turn excerpt — context only, do not cite; use it to recognise continuation or comparison]\n"
           "PP\n\n[Current turn grounded evidence — cite with [ID:N] markers]\nCC")
    template = PROMPT_JINJA_ENV.from_string(GROUNDED_EVIDENCE_WITH_PRIOR_PROMPT)
    assert template.render(prior_text="PP", current="CC", citations_off=False) == old
    assert template.render(prior_text="PP", current="CC") == old
    assert template.render(prior_text="PP", current="CC", citations_off=True) == old.replace(
        "[Current turn grounded evidence — cite with [ID:N] markers]", "[Current turn grounded evidence]")


# --- P4, P7, P8: turn-level wiring through the real async_chat -----------------------------------------------------


def _region_grounder():
    return fa._ScriptedGrounder(lambda regions, attempt: fa._region_reply(regions))


@pytest.mark.parametrize("stream", [True, False], ids=["stream", "non-stream"])
@pytest.mark.parametrize("structured", [False, True], ids=["ids", "claim-anchors"])
def test_p4_quote_off_stage2_prompt_has_no_citation_channel(monkeypatch, stream, structured):
    """Mutation: the `citations_off` kwarg dropped at `_render_grounded` → the [ID:N]/claim rules are sent."""
    _, answer_mdl = fa._rc25_drive(monkeypatch, _region_grounder(), chunk_texts=["Passage 0."], batched=False,
                                   setting={"structured_citation_attribution": structured}, quote=False, stream=stream)
    prompt = answer_mdl.prompts[-1]
    assert "Grounded region 0 text." in fa._stage2(answer_mdl)
    assert [s for s in _CITE_STRINGS if s in prompt] == []


def test_p4_quote_on_stage2_prompt_still_asks_for_ids(monkeypatch):
    _, answer_mdl = fa._rc25_drive(monkeypatch, _region_grounder(), chunk_texts=["Passage 0."], batched=False)
    assert "`[ID:N]`" in answer_mdl.prompts[-1]


class _SpyEnv:
    """PROMPT_JINJA_ENV that records the `citations_off` each render of the grounded answer template receives."""

    def __init__(self, real, calls):
        self._real, self._calls = real, calls

    def from_string(self, source):
        template = self._real.from_string(source)
        if source is not VISION_GROUNDED_ANSWER_PROMPT:
            return template
        calls = self._calls

        class _Recording:
            def render(self, **kwargs):
                calls.append(kwargs.get("citations_off", "MISSING"))
                return template.render(**kwargs)

        return _Recording()

    def __getattr__(self, name):
        return getattr(self._real, name)


@pytest.mark.parametrize("quote", [False, True])
def test_p4_both_render_sites_receive_the_flag(monkeypatch, quote):
    """Review r1 F2: the budget render (`:2907`) and `_render_grounded` both get `citations_off = not quote`.
    Mutation: the kwarg dropped at either site → a 'MISSING' entry."""
    calls: list = []
    monkeypatch.setattr(dialog_service, "PROMPT_JINJA_ENV", _SpyEnv(dialog_service.PROMPT_JINJA_ENV, calls))
    fa._rc25_drive(monkeypatch, _region_grounder(), chunk_texts=["Passage 0.", "Passage 1."], batched=True,
                   setting={"vision_grounding_parallel_batches": 2}, quote=quote)
    assert len(calls) >= 2 and set(calls) == {not quote}


def test_p7_quote_off_stage2_keeps_the_penalties(monkeypatch, caplog):
    """D-2 / U5. Mutation: `final_answer_cites = True` restored on Stage-2 → penalties stripped."""
    with caplog.at_level(logging.INFO):
        _, answer_mdl = fa._rc25_drive(monkeypatch, _region_grounder(), chunk_texts=["Passage 0."], batched=False,
                                       setting=dict(fa._PENALTIES), quote=False)
    assert "Grounded region 0 text." in fa._stage2(answer_mdl)
    assert [{k: conf.get(k) for k in fa._PENALTIES} for conf in answer_mdl.gen_confs] == [fa._PENALTIES]


@pytest.mark.parametrize("quote", [False, True])
def test_p8_structured_attribution_suppresses_the_stream_only_with_citations_on(monkeypatch, quote):
    """U6 / review r1 F5: the answer model is streamed (raw deltas) with citations off and called whole (finished
    events) with them on. Mutation: the `and citations_requested` term removed → a quote-off turn is not streamed."""
    methods: list = []

    class Model(fa._RecordingAnswerModel):
        async def async_chat_streamly_delta(self, system_prompt, messages, gen_conf, **kwargs):
            methods.append("stream")
            async for delta in super().async_chat_streamly_delta(system_prompt, messages, gen_conf, **kwargs):
                yield delta

        async def async_chat(self, system_prompt, messages, gen_conf, **kwargs):
            methods.append("whole")
            return await super().async_chat(system_prompt, messages, gen_conf, **kwargs)

    monkeypatch.setattr(fa, "_RecordingAnswerModel", Model)
    fa._rc25_drive(monkeypatch, _region_grounder(), chunk_texts=["Passage 0."], batched=False,
                   setting={"structured_citation_attribution": True}, quote=quote)
    assert methods[-1] == ("whole" if quote else "stream")


# --- P5: prior-turn excerpts in the Stage-2 window ----------------------------------------------------------------


def _prior_turn(monkeypatch, caplog, *, quote):
    """s2._prior_turn with the request's `quote`."""
    plan = FollowUpPlan(mode="local_expand", rewrite_query="What do the images say?", skip_retrieval=False,
                        pin_prior=False, carry_prior_to_prompt=True, hard_doc_ids=(), soft_doc_ids=(),
                        must_include_chunk_ids=(), must_include_image_ids=(), artifact_refs=(),
                        need_multimodal=False, reason="continuation")

    async def build_plan(**_kwargs):
        return plan

    prior = s2._prior_state(s2._PRIOR_BLOCKS, s2._PRIOR_SELECTED)
    monkeypatch.setattr(dialog_service, "build_follow_up_plan", build_plan)
    monkeypatch.setattr(dialog_service, "derive_prompt_budget", lambda *_a, **_k: 200000)
    real_chat = dialog_service.async_chat
    monkeypatch.setattr(dialog_service, "async_chat",
                        lambda d, m, stream=True, **kw: real_chat(d, m, stream, prior_reference=prior, **kw))
    s2._answer_model(monkeypatch, s2._LONG_ANSWER)
    with caplog.at_level(logging.INFO):
        _, answer_mdl = fa._rc25_drive(monkeypatch, routes._grounder(), chunk_texts=["Passage 0."], batched=True,
                                       quote=quote)
    return answer_mdl


@pytest.mark.parametrize("quote", [False, True])
def test_p5_prior_excerpt_heading_follows_the_flag(monkeypatch, caplog, quote):
    """Review r1 F2/F3 (U2). Mutation: the md template rendered without `citations_off` → the cite ask is sent."""
    prompt = _prior_turn(monkeypatch, caplog, quote=quote).prompts[-1]
    assert "Prior block 0." in prompt
    assert ("cite with [ID:N] markers" in prompt) is quote
    if not quote:
        assert "[Current turn grounded evidence]" in prompt


# --- P6: the opt-in revision writes no markers with citations off ------------------------------------------------


def _revision_turn(monkeypatch, *, quote, knowledges=("Evidence.",)):
    from common.llm_call_kind import current_call_kind

    chat_mdl = fa._StreamingChatModel("Original claim.")
    seen = {"attribution_kinds": [], "revise_citations_off": []}

    class FailedVerdict:
        passed = False
        skipped = False
        unfaithful_spans = ("Original claim.",)

        def to_trace(self):
            return {"passed": False, "reason": "force revision"}

    async def fake_verify(**_kwargs):
        return FailedVerdict()

    async def fake_revise(**kwargs):
        seen["revise_citations_off"].append(kwargs.get("citations_off", "MISSING"))
        return SimpleNamespace(revised=True, reason="fixed", revised_answer="Scripted revision.")

    async def fake_attribute(*, answer, **_kwargs):
        seen["attribution_kinds"].append(current_call_kind())
        cited = "Scripted revision. [ID:0]" if "Scripted revision." in answer else answer
        return SimpleNamespace(answer=cited, cited_indices={0}, fallback_used=False, verdicts=())

    monkeypatch.setattr(dialog_service, "resolve_model_type", lambda _tid, _llm_id: ["chat"])
    monkeypatch.setattr(dialog_service.TenantLLMService, "llm_id2llm_type", lambda _llm_id: "chat")
    monkeypatch.setattr(dialog_service, "resolve_model_config", lambda _tid, _type, _llm_id: fa._LLM_CONFIG)
    monkeypatch.setattr(dialog_service.TenantLangfuseService, "filter_by_tenant", lambda tenant_id: None)
    monkeypatch.setattr(dialog_service, "get_models", lambda _d, **_kw: ([fa._KB], chat_mdl, None, chat_mdl, None, None))
    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_field_map", lambda _kb_ids: {})
    monkeypatch.setattr(dialog_service.KnowledgebaseService, "get_by_ids", lambda _ids: [fa._KB])
    monkeypatch.setattr(dialog_service.DocMetadataService, "get_flatted_meta_by_kbs", lambda _ids: {})
    monkeypatch.setattr(dialog_service.settings, "retriever", fa._StubRetriever(), raising=False)
    monkeypatch.setattr(dialog_service, "label_question", lambda _q, _kbs: "")
    monkeypatch.setattr(dialog_service, "kb_prompt",
                        lambda _kbinfos, _max_tokens, **_kw: (list(knowledges), deepcopy(fa._KBINFOS["chunks"])))
    monkeypatch.setattr(dialog_service, "verify_answer_faithfulness", fake_verify)
    monkeypatch.setattr(dialog_service, "revise_unfaithful_answer", fake_revise)
    monkeypatch.setattr(dialog_service, "attribute_answer_claims", fake_attribute)

    dialog = fa._make_dialog(chat_mdl)
    dialog.llm_setting.update({"answer_faithfulness_check": True, "answer_revision_enabled": True,
                               "structured_citation_attribution": True})
    events = fa._collect(dialog_service.async_chat(dialog, [{"role": "user", "content": "revise"}],
                                                   stream=True, quote=quote))
    final = [e for e in events if e.get("final") is True][0]
    return final, seen


def test_p6_quote_off_revision_is_not_re_cited(monkeypatch):
    """U4/U7 / review r1 F1. Mutation: the `and citations_requested` gate removed → the revision attribution runs and
    writes [ID:0]; `citations_off` not passed to the reviser → 'MISSING'."""
    final, seen = _revision_turn(monkeypatch, quote=False)
    assert final["reference"]["answer_revision"]["revised"] is True
    assert "Scripted revision." in final["answer"] and "[ID:" not in final["answer"]
    assert "attribution.revision" not in seen["attribution_kinds"]
    assert seen["revise_citations_off"] == [True]


@pytest.mark.parametrize("knowledges", [("Evidence.",), ()], ids=["text-knowledge", "no-text-knowledge"])
def test_p6_quote_on_revision_is_re_cited(monkeypatch, knowledges):
    """Quote-on turns keep the pre-RC-232a path even without text knowledge (`citation_enabled` false, review r1 R1).
    Mutation: the revision flag or gate keyed on `citation_enabled` → the no-text-knowledge cell fails."""
    final, seen = _revision_turn(monkeypatch, quote=True, knowledges=knowledges)
    assert seen["attribution_kinds"].count("attribution.revision") == 1
    assert seen["revise_citations_off"] == [False]
