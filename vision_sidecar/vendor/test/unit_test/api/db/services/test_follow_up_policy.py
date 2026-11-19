#
#  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
from __future__ import annotations

import pytest

from api.db.services.follow_up import (
    ArtifactRef,
    EvidenceLedger,
    FOLLOW_UP_INTENT_LABELS,
    FollowUpPlan,
    FollowUpPolicy,
    PriorEntityRef,
    _artifact_ref_variants,
    _apply_prior_cluster_bias,
    _build_legacy_turn_state,
    _chunk_image_id,
    _compute_prior_weight,
    _enrich_plan,
    _merge_chunk_lists_local,
    _planner_prior_turn_summary,
    _prior_image_ids,
    _query_has_trailing_backreference,
    _resolve_artifact_ref_chunks,
    _rewrite_dropped_latest_tokens,
    build_follow_up_plan,
    build_conversation_context,
    build_kbinfos_from_prior_state,
    build_turn_state,
    follow_up_retrieval_questions,
    carry_forward_prior_chunks,
    enforce_follow_up_prompt_candidates,
    follow_up_policy,
    load_prior_turn_state,
    resolve_plan_prior_chunks,
)


@pytest.mark.p2
@pytest.mark.parametrize(
    "text",
    [
        "do you have more on accupuncture regarding this?",
        "anything else about that",
        "can you expand on these?",
        "give me more like those.",
        "how do they compare to the former?",
    ],
)
def test_trailing_backreference_matches_demonstrative_anaphora(text):
    assert _query_has_trailing_backreference(text) is True


@pytest.mark.p2
@pytest.mark.parametrize(
    "text",
    [
        # Same-turn antecedent: bare object pronoun binds to an entity named in
        # this very turn, so the override SHOULD still be able to fire.
        "switching topics to gout, what treatments help it?",
        "i found a paper on vitamin B6 for neuropathy; summarize it.",
        # "IT" acronym under IGNORECASE must not read as a back-reference.
        "what is the budget for IT?",
        # Genuine new-entity topic shifts (no trailing deictic).
        "what about gout?",
        "how to help with osteoporosis?",
        "",
    ],
)
def test_trailing_backreference_excludes_bare_pronoun_and_new_topics(text):
    assert _query_has_trailing_backreference(text) is False


@pytest.mark.p2
def test_policy_table_covers_all_labels():
    for label in FOLLOW_UP_INTENT_LABELS:
        policy = follow_up_policy(label)
        assert isinstance(policy, FollowUpPolicy)


@pytest.mark.p2
def test_policy_continuation_rewrites_and_pins():
    policy = follow_up_policy("continuation")
    assert policy.rewrite is True
    assert policy.pin_prior is True
    assert policy.scope_to_prior_docs is False


@pytest.mark.p2
def test_policy_extraction_pins_without_rewriting():
    policy = follow_up_policy("extraction")
    assert policy.rewrite is False
    assert policy.pin_prior is True
    assert policy.allow_skip_retrieval is True


@pytest.mark.p2
def test_policy_label_reference_scopes_to_prior_docs():
    policy = follow_up_policy("label_reference")
    assert policy.scope_to_prior_docs is True
    assert policy.pin_prior is True


@pytest.mark.p2
def test_policy_topic_shift_drops_prior_pin():
    policy = follow_up_policy("topic_shift")
    assert policy.pin_prior is False
    assert policy.scope_to_prior_docs is False


@pytest.mark.p2
def test_policy_unknown_label_falls_back_to_topic_shift():
    fallback = follow_up_policy("nonsense")
    assert fallback == follow_up_policy("topic_shift")


class _StubChatModel:
    def __init__(self, reply: str):
        self._reply = reply
        self.llm_name = "stub-follow-up"
        self.max_length = 8192

    async def async_chat(self, system, messages, gen_conf=None):
        return self._reply


class _SequenceChatModel:
    def __init__(self, replies: list[str]):
        self._replies = list(replies)
        self.llm_name = "stub-follow-up-seq"
        self.max_length = 8192

    async def async_chat(self, system, messages, gen_conf=None):
        assert self._replies, "unexpected extra async_chat call"
        return self._replies.pop(0)


@pytest.mark.asyncio
@pytest.mark.p2
async def test_classifier_returns_topic_shift_when_single_user_turn():
    from rag.prompts.generator import classify_follow_up_intent

    result = await classify_follow_up_intent(
        messages=[{"role": "user", "content": "what is X?"}],
        chat_mdl=_StubChatModel("continuation"),
    )
    assert result == "topic_shift"


@pytest.mark.parametrize("label", list(FOLLOW_UP_INTENT_LABELS))
@pytest.mark.asyncio
@pytest.mark.p2
async def test_classifier_parses_each_label(label):
    from rag.prompts.generator import classify_follow_up_intent

    messages = [
        {"role": "user", "content": "first question"},
        {"role": "assistant", "content": "first answer"},
        {"role": "user", "content": "follow-up"},
    ]
    result = await classify_follow_up_intent(
        messages=messages,
        chat_mdl=_StubChatModel(label),
    )
    assert result == label


@pytest.mark.asyncio
@pytest.mark.p2
async def test_classifier_falls_back_to_topic_shift_on_unparseable_reply():
    from rag.prompts.generator import classify_follow_up_intent

    messages = [
        {"role": "user", "content": "q1"},
        {"role": "assistant", "content": "a1"},
        {"role": "user", "content": "q2"},
    ]
    result = await classify_follow_up_intent(
        messages=messages,
        chat_mdl=_StubChatModel("I don't know"),
    )
    assert result == "topic_shift"


class _RaisingChatModel:
    async def async_chat(self, system, messages, gen_conf=None):
        raise RuntimeError("llm unavailable")


@pytest.mark.p2
def test_prior_image_ids_collects_across_fields():
    prior = [
        {"doc_id": "d1", "page_num": 5, "image_id": "img-A"},
        {"doc_id": "d1", "page_num": 6, "img_id": "img-B"},
        {"doc_id": "d1", "page_num": 7, "expansion_image_id": "img-C"},
        {"doc_id": "d1", "page_num": 8},  # no image
    ]
    assert _prior_image_ids(prior) == {"img-A", "img-B", "img-C"}


@pytest.mark.p2
def test_prior_image_ids_empty_for_none_or_empty():
    assert _prior_image_ids(None) == set()
    assert _prior_image_ids([]) == set()


@pytest.mark.p2
def test_chunk_image_id_prefers_image_id_over_img_id_over_expansion():
    assert _chunk_image_id({"image_id": "A", "img_id": "B", "expansion_image_id": "C"}) == "A"
    assert _chunk_image_id({"img_id": "B", "expansion_image_id": "C"}) == "B"
    assert _chunk_image_id({"expansion_image_id": "C"}) == "C"
    assert _chunk_image_id({}) is None


@pytest.mark.p2
def test_apply_prior_cluster_bias_prefers_pinned_image_on_shared_page():
    """On the same page with two images, the prior-pinned image must win."""
    prior = [{"doc_id": "d1", "page_num": 5, "image_id": "img-A"}]
    chunks = [
        # Unpinned image, same page, higher initial rank
        {"doc_id": "d1", "page_num": 5, "image_id": "img-B", "content_with_weight": "B"},
        # Pinned image, same page, lower initial rank
        {"doc_id": "d1", "page_num": 5, "image_id": "img-A", "content_with_weight": "A"},
    ]
    prior_weight = _compute_prior_weight(chunks, prior)
    biased = _apply_prior_cluster_bias(chunks, prior, prior_weight=prior_weight)
    assert biased[0]["image_id"] == "img-A", "prior-pinned image should be ranked first"


@pytest.mark.p2
def test_apply_prior_cluster_bias_does_not_require_same_page_for_image_match():
    """Even if the pinned image moved to another page, it still wins."""
    prior = [{"doc_id": "d1", "page_num": 5, "image_id": "img-A"}]
    chunks = [
        {"doc_id": "d1", "page_num": 5, "image_id": "img-B", "content_with_weight": "B"},
        {"doc_id": "d1", "page_num": 12, "image_id": "img-A", "content_with_weight": "A"},
    ]
    prior_weight = _compute_prior_weight(chunks, prior)
    biased = _apply_prior_cluster_bias(chunks, prior, prior_weight=prior_weight)
    assert biased[0]["image_id"] == "img-A"


@pytest.mark.p2
def test_apply_prior_cluster_bias_no_image_in_prior_is_soft_page_bias():
    """With no prior image to pin, page bias is soft — initial rank still matters."""
    prior = [{"doc_id": "d1", "page_num": 5}]
    # Equal-rank tie → same-page chunk should win via locality bonus.
    chunks = [
        {"doc_id": "d1", "page_num": 5, "content_with_weight": "near"},
        {"doc_id": "d1", "page_num": 20, "content_with_weight": "far"},
    ]
    prior_weight = _compute_prior_weight(chunks, prior)
    biased = _apply_prior_cluster_bias(chunks, prior, prior_weight=prior_weight)
    # The same-page chunk stays at or near the top; concrete equality check
    # verified by locality dominating over the distant-page candidate.
    assert biased[0]["page_num"] == 5


@pytest.mark.asyncio
@pytest.mark.p2
async def test_classifier_falls_back_to_topic_shift_on_llm_error():
    from rag.prompts.generator import classify_follow_up_intent

    messages = [
        {"role": "user", "content": "q1"},
        {"role": "assistant", "content": "a1"},
        {"role": "user", "content": "q2"},
    ]
    result = await classify_follow_up_intent(
        messages=messages,
        chat_mdl=_RaisingChatModel(),
    )
    assert result == "topic_shift"


@pytest.mark.asyncio
@pytest.mark.p2
async def test_build_follow_up_plan_uses_structured_planner_when_valid():
    messages = [
        {"role": "user", "content": "Show me figure 3."},
        {"role": "assistant", "content": "Here is Figure 3."},
        {"role": "user", "content": "Explain that figure."},
    ]
    prior_reference = {
        "turn_state": {
            "selected_chunks": [
                {
                    "chunk_id": "ck1",
                    "doc_id": "d1",
                    "page_num": 5,
                    "image_id": "img-A",
                    "content_with_weight": "Figure 3 explains the meridian.",
                }
            ],
            "selected_doc_aggs": [{"doc_id": "d1"}],
            "selected_chunk_ids": ["ck1"],
            "selected_doc_ids": ["d1"],
            "selected_image_ids": ["img-A"],
        }
    }
    chat_mdl = _StubChatModel(
        '{"mode":"reuse","rewrite_query":"Explain Figure 3 meridian diagram","skip_retrieval":true,"artifact_refs":[{"kind":"figure","label":"Figure 3"}],"need_multimodal":true,"reason":"direct follow-up on the same figure"}'
    )

    plan = await build_follow_up_plan(
        messages=messages,
        prior_reference=prior_reference,
        latest_question="Explain that figure.",
        refine_multiturn=True,
        chat_mdl=chat_mdl,
    )

    assert plan.mode == "reuse"
    assert plan.skip_retrieval is True
    assert plan.hard_doc_ids == ()
    assert plan.must_include_image_ids == ("img-A",)
    assert plan.need_multimodal is True
    assert plan.fallback_intent == "planner"


@pytest.mark.asyncio
@pytest.mark.p2
async def test_build_follow_up_plan_uses_planner_query_for_contextual_multiturn_retrieval():
    messages = [
        {"role": "user", "content": "what treatments can I use for carpal tunnel syndrome?"},
        {
            "role": "assistant",
            "content": "The answer cited acupuncture and a daily herbal decoction for wrist pain.",
        },
        {"role": "user", "content": "do you have formulas for the Herbal decoction used?"},
    ]
    prior_reference = {
        "turn_state": {
            "selected_chunks": [
                {
                    "chunk_id": "ck-wrist",
                    "doc_id": "d1",
                    "content_with_weight": (
                        "The patient was given daily treatment with this herbal decoction. "
                        "She was also advised to warm her wrists with moxa."
                    ),
                }
            ],
            "selected_doc_ids": ["d1"],
            "selected_chunk_ids": ["ck-wrist"],
            "evidence_summary": "Daily herbal decoction for carpal tunnel syndrome wrist pain.",
        }
    }
    chat_mdl = _StubChatModel(
        '{"mode":"local_expand",'
        '"rewrite_query":"carpal tunnel syndrome wrist pain Traditional Chinese Medicine herbal decoction formula ingredients",'
        '"skip_retrieval":false,'
        '"artifact_refs":[],'
        '"topic_continuation":"high",'
        '"topic_anchor":"carpal tunnel syndrome wrist pain",'
        '"referenced_prior_evidence":["ck-wrist"],'
        '"need_multimodal":false,'
        '"reason":"same topic asks for the formula behind the prior decoction evidence"}'
    )

    plan = await build_follow_up_plan(
        messages=messages,
        prior_reference=prior_reference,
        latest_question="do you have formulas for the Herbal decoction used?",
        refine_multiturn=True,
        chat_mdl=chat_mdl,
    )

    assert plan.mode == "local_expand"
    assert "carpal tunnel" in plan.rewrite_query.lower()
    assert "decoction" in plan.rewrite_query.lower()
    assert plan.rewrite_query != "do you have formulas for the Herbal decoction used?"


@pytest.mark.p2
def test_follow_up_retrieval_questions_always_use_plan_rewrite_for_multiturn():
    plan = FollowUpPlan(
        mode="local_expand",
        rewrite_query="carpal tunnel syndrome wrist pain herbal decoction formula ingredients",
        skip_retrieval=False,
        pin_prior=True,
        carry_prior_to_prompt=True,
        hard_doc_ids=(),
        soft_doc_ids=(),
        must_include_chunk_ids=("ck-wrist",),
        must_include_image_ids=(),
        artifact_refs=(),
        need_multimodal=False,
        reason="planner",
    )

    questions = follow_up_retrieval_questions(
        ["what treatments can I use for carpal tunnel syndrome?", "do you have formulas for the Herbal decoction used?"],
        plan,
        latest_query="do you have formulas for the Herbal decoction used?",
    )

    assert questions == ["carpal tunnel syndrome wrist pain herbal decoction formula ingredients"]


@pytest.mark.asyncio
@pytest.mark.p2
async def test_build_follow_up_plan_uses_planner_query_for_fresh_mode():
    messages = [
        {"role": "user", "content": "what accupuncture points can be used for nausea?"},
        {"role": "assistant", "content": "Pericardium 6 (P6)."},
        {"role": "user", "content": "How to help with bone issues, eg Osteoporosis?"},
    ]
    # The structured planner/tool-call query is authoritative even for fresh
    # mode. The older standalone rewriter is user-turn-only fallback context,
    # not the primary retrieval decision.
    chat_mdl = _SequenceChatModel(
        [
            "How to help with bone issues, eg Osteoporosis?",
            '{"mode":"fresh","rewrite_query":"provide acupuncture points for bone issues like osteoporosis","skip_retrieval":false,"artifact_refs":[],"need_multimodal":false,"reason":"search new information"}',
        ]
    )

    plan = await build_follow_up_plan(
        messages=messages,
        prior_reference=None,
        latest_question="How to help with bone issues, eg Osteoporosis?",
        refine_multiturn=True,
        chat_mdl=chat_mdl,
    )

    assert plan.mode == "fresh"
    assert plan.rewrite_query == "provide acupuncture points for bone issues like osteoporosis"


@pytest.mark.asyncio
@pytest.mark.p2
async def test_build_follow_up_plan_preserves_fresh_planner_anchor_when_standalone_drops_it(monkeypatch):
    """`mode=fresh` can still be an anchored retrieval query. If the planner
    restores prior topic terms and the standalone rewrite did not, keep the
    planner rewrite instead of reducing retrieval to the bare latest turn.
    """
    from api.db.services import follow_up as follow_up_module

    monkeypatch.setattr(follow_up_module, "_query_distinct_token_count", lambda _text: None)

    messages = [
        {"role": "user", "content": "What is carpal tunnel syndrome?"},
        {"role": "assistant", "content": "Carpal tunnel syndrome compresses the median nerve."},
        {"role": "user", "content": "What treatments are used?"},
    ]
    prior_reference = {
        "turn_state": {
            "selected_chunks": [
                {
                    "chunk_id": "ck1",
                    "doc_id": "d1",
                    "content_with_weight": "Carpal tunnel syndrome compresses the median nerve.",
                }
            ],
            "selected_doc_ids": ["d1"],
            "selected_chunk_ids": ["ck1"],
            "evidence_summary": "Carpal tunnel syndrome compresses the median nerve.",
        }
    }
    chat_mdl = _SequenceChatModel(
        [
            "What treatments are used?",
            '{"mode":"fresh","rewrite_query":"What treatments are used for carpal tunnel syndrome?","skip_retrieval":false,"artifact_refs":[],"need_multimodal":false,"reason":"fresh retrieval with prior topic anchor"}',
        ]
    )

    plan = await build_follow_up_plan(
        messages=messages,
        prior_reference=prior_reference,
        latest_question="What treatments are used?",
        refine_multiturn=True,
        chat_mdl=chat_mdl,
    )

    assert plan.mode == "fresh"
    assert plan.pin_prior is False
    assert plan.rewrite_query == "What treatments are used for carpal tunnel syndrome?"


@pytest.mark.asyncio
@pytest.mark.p2
async def test_build_follow_up_plan_does_not_override_valid_planner_fresh_decision(monkeypatch):
    """Topic continuation is the planner's semantic decision.

    The backend must not convert a schema-valid planner `fresh` decision into
    `local_expand` through lexical overlap heuristics. If the planner gets this
    wrong, the fix belongs in the planner prompt/model output, not a wordlist or
    token-overlap override.
    """
    from api.db.services import follow_up as follow_up_module

    monkeypatch.setattr(follow_up_module, "_query_distinct_token_count", lambda _text: None)

    messages = [
        {"role": "user", "content": "What treatments can I use for carpal tunnel syndrome?"},
        {
            "role": "assistant",
            "content": "Acupuncture at PC-5 and PC-8 and herbal formulas were cited for carpal tunnel syndrome.",
        },
        {"role": "user", "content": "do you have more on acupuncture?"},
    ]
    prior_reference = {
        "turn_state": {
            "selected_chunks": [
                {
                    "chunk_id": "ck-acu",
                    "doc_id": "d1",
                    "content_with_weight": "Carpal tunnel syndrome acupuncture: PC-8 to PC-5 treatment protocol.",
                }
            ],
            "selected_doc_ids": ["d1"],
            "selected_chunk_ids": ["ck-acu"],
            "evidence_summary": "Carpal tunnel syndrome acupuncture: PC-8 to PC-5 treatment protocol.",
            "used_excerpts": "Acupuncture at PC-5 and PC-8 was used for carpal tunnel syndrome.",
            "conversation_context": {
                "root_user_query": "What treatments can I use for carpal tunnel syndrome?",
                "active_topic": "carpal tunnel syndrome treatments",
                "running_summary": "",
            },
        }
    }
    chat_mdl = _SequenceChatModel(
        [
            "do you have more on acupuncture?",
            (
                '{"mode":"fresh","rewrite_query":"more on acupuncture","skip_retrieval":false,'
                '"artifact_refs":[],"need_multimodal":false,"reason":"planner treated aspect as fresh"}'
            ),
        ]
    )

    plan = await build_follow_up_plan(
        messages=messages,
        prior_reference=prior_reference,
        latest_question="do you have more on acupuncture?",
        refine_multiturn=True,
        chat_mdl=chat_mdl,
        conversation_topic="New session",
    )

    assert plan.mode == "fresh"
    assert plan.rewrite_query == "more on acupuncture"
    assert "acupuncture" in plan.rewrite_query.lower()
    assert "carpal tunnel" not in plan.rewrite_query.lower()


@pytest.mark.asyncio
@pytest.mark.p2
async def test_build_follow_up_plan_context_allows_clean_topic_switch(monkeypatch):
    from api.db.services import follow_up as follow_up_module

    monkeypatch.setattr(follow_up_module, "_query_distinct_token_count", lambda _text: None)

    messages = [
        {"role": "user", "content": "What treatments can I use for carpal tunnel syndrome?"},
        {"role": "assistant", "content": "Acupuncture and herbal formulas were cited."},
        {"role": "user", "content": "how do I configure nginx as a reverse proxy?"},
    ]
    prior_reference = {
        "turn_state": {
            "selected_chunks": [
                {
                    "chunk_id": "ck-acu",
                    "doc_id": "d1",
                    "content_with_weight": "Carpal tunnel syndrome acupuncture and herbal formulas.",
                }
            ],
            "selected_doc_ids": ["d1"],
            "selected_chunk_ids": ["ck-acu"],
            "evidence_summary": "Carpal tunnel syndrome acupuncture and herbal formulas.",
            "conversation_context": {
                "root_user_query": "What treatments can I use for carpal tunnel syndrome?",
                "active_topic": "carpal tunnel syndrome treatments",
            },
        }
    }
    chat_mdl = _SequenceChatModel(
        [
            "how do I configure nginx as a reverse proxy?",
            (
                '{"mode":"fresh","rewrite_query":"configure nginx reverse proxy","skip_retrieval":false,'
                '"artifact_refs":[],"need_multimodal":false,"reason":"new infrastructure topic"}'
            ),
        ]
    )

    plan = await build_follow_up_plan(
        messages=messages,
        prior_reference=prior_reference,
        latest_question="how do I configure nginx as a reverse proxy?",
        refine_multiturn=True,
        chat_mdl=chat_mdl,
    )

    assert plan.mode == "fresh"
    assert plan.pin_prior is False
    assert "carpal tunnel" not in plan.rewrite_query.lower()


@pytest.mark.asyncio
@pytest.mark.p2
async def test_build_follow_up_plan_context_does_not_anchor_new_substantive_term(monkeypatch):
    from api.db.services import follow_up as follow_up_module

    monkeypatch.setattr(follow_up_module, "_query_distinct_token_count", lambda _text: None)

    messages = [
        {"role": "user", "content": "What treatments can I use for carpal tunnel syndrome?"},
        {"role": "assistant", "content": "Acupuncture and herbal formulas were cited."},
        {"role": "user", "content": "acupuncture for nausea?"},
    ]
    prior_reference = {
        "turn_state": {
            "selected_chunks": [
                {
                    "chunk_id": "ck-acu",
                    "doc_id": "d1",
                    "content_with_weight": "Carpal tunnel syndrome acupuncture and herbal formulas.",
                }
            ],
            "selected_doc_ids": ["d1"],
            "selected_chunk_ids": ["ck-acu"],
            "evidence_summary": "Carpal tunnel syndrome acupuncture and herbal formulas.",
            "conversation_context": {
                "root_user_query": "What treatments can I use for carpal tunnel syndrome?",
                "active_topic": "carpal tunnel syndrome treatments",
            },
        }
    }
    chat_mdl = _SequenceChatModel(
        [
            "acupuncture for nausea?",
            (
                '{"mode":"fresh","rewrite_query":"acupuncture for nausea","skip_retrieval":false,'
                '"artifact_refs":[],"need_multimodal":false,"reason":"new condition"}'
            ),
        ]
    )

    plan = await build_follow_up_plan(
        messages=messages,
        prior_reference=prior_reference,
        latest_question="acupuncture for nausea?",
        refine_multiturn=True,
        chat_mdl=chat_mdl,
    )

    assert plan.mode == "fresh"
    assert plan.pin_prior is False
    assert "carpal tunnel" not in plan.rewrite_query.lower()


@pytest.mark.p2
def test_build_conversation_context_compacts_old_messages_and_uses_first_user_as_topic():
    messages = []
    messages.append({"role": "user", "content": "What treatments can I use for carpal tunnel syndrome?"})
    for idx in range(12):
        messages.append({"role": "assistant", "content": f"Prior answer detail {idx} about acupuncture, herbs, and wrist pain."})
        messages.append({"role": "user", "content": f"Follow-up question {idx} asking for more treatment detail."})

    context = build_conversation_context(
        messages=messages,
        prior_turn_state={"evidence_summary": "PC-5 and PC-8 acupuncture for carpal tunnel syndrome."},
        conversation_topic="New session",
        max_tokens=180,
    )

    assert context["active_topic"] == "What treatments can I use for carpal tunnel syndrome?"
    assert context["running_summary"]
    assert len(context["recent_messages"]) < len([m for m in messages if m["role"] in {"user", "assistant"}])


@pytest.mark.asyncio
@pytest.mark.p2
async def test_build_follow_up_plan_preserves_local_expand_planner_anchor_when_standalone_drops_it(monkeypatch):
    """`mode=local_expand` (continuation on the same evidence cluster) MUST
    keep the planner's anchor-restoring rewrite when the standalone rewrite
    would drop the prior topic.

    Production regression (2026-05-21 17:31): a follow-up "do you have more
    on herbal formulas to treat this?" after the carpal-tunnel turn was
    classified `local_expand` by the planner with a rewrite that included
    the carpal-tunnel anchor — but the rewrite was overwritten by the
    standalone rewriter's output ("more herbal formulas to treat this?")
    which dropped "carpal tunnel". Fresh retrieval then returned generic
    joint-pain herbs from unrelated documents.
    """
    from api.db.services import follow_up as follow_up_module

    monkeypatch.setattr(follow_up_module, "_query_distinct_token_count", lambda _text: None)

    messages = [
        {"role": "user", "content": "What treatments can I use for carpal tunnel syndrome?"},
        {"role": "assistant", "content": "Acupuncture at Pericardium 6 and several Chinese herbal formulas."},
        {"role": "user", "content": "do you have more on herbal formulas to treat this?"},
    ]
    prior_reference = {
        "turn_state": {
            "selected_chunks": [
                {
                    "chunk_id": "ck1",
                    "doc_id": "d1",
                    "content_with_weight": "Carpal tunnel syndrome — Pericardium 6 acupuncture, herbal formulas.",
                }
            ],
            "selected_doc_ids": ["d1"],
            "selected_chunk_ids": ["ck1"],
            "evidence_summary": "Carpal tunnel syndrome — Pericardium 6 acupuncture, herbal formulas.",
        }
    }
    # Standalone rewriter drops the anchor (real-world failure mode).
    # Planner emits a rewrite that restores it.
    chat_mdl = _SequenceChatModel(
        [
            "do you have more on herbal formulas to treat this?",
            '{"mode":"local_expand","rewrite_query":"more herbal formulas for carpal tunnel syndrome","skip_retrieval":false,"artifact_refs":[],"need_multimodal":false,"reason":"continuation on carpal tunnel herbal formulas"}',
        ]
    )

    plan = await build_follow_up_plan(
        messages=messages,
        prior_reference=prior_reference,
        latest_question="do you have more on herbal formulas to treat this?",
        refine_multiturn=True,
        chat_mdl=chat_mdl,
    )

    assert plan.mode == "local_expand"
    # The planner's anchored rewrite MUST be preserved — NOT replaced by the
    # standalone rewrite's "do you have more on herbal formulas to treat this?".
    assert "carpal tunnel" in plan.rewrite_query.lower()


@pytest.mark.asyncio
@pytest.mark.p2
async def test_build_follow_up_plan_preserves_compare_planner_anchor_when_standalone_drops_it(monkeypatch):
    """`mode=compare` (comparing prior entity with new one) MUST keep the
    planner's rewrite naming BOTH entities; the standalone rewriter has no
    way to know about the prior side, so it would drop it.
    """
    from api.db.services import follow_up as follow_up_module

    monkeypatch.setattr(follow_up_module, "_query_distinct_token_count", lambda _text: None)

    messages = [
        {"role": "user", "content": "What is the active compound in willow bark?"},
        {"role": "assistant", "content": "Salicin, a salicylic acid precursor."},
        {"role": "user", "content": "how does it compare to aspirin?"},
    ]
    prior_reference = {
        "turn_state": {
            "selected_chunks": [
                {
                    "chunk_id": "ck1",
                    "doc_id": "d1",
                    "content_with_weight": "Willow bark contains salicin.",
                }
            ],
            "selected_doc_ids": ["d1"],
            "selected_chunk_ids": ["ck1"],
            "evidence_summary": "Willow bark salicin pharmacology.",
        }
    }
    chat_mdl = _SequenceChatModel(
        [
            "how does it compare to aspirin?",
            '{"mode":"compare","rewrite_query":"comparison of willow bark salicin and aspirin","skip_retrieval":false,"artifact_refs":[],"need_multimodal":false,"reason":"compare prior salicin with aspirin"}',
        ]
    )

    plan = await build_follow_up_plan(
        messages=messages,
        prior_reference=prior_reference,
        latest_question="how does it compare to aspirin?",
        refine_multiturn=True,
        chat_mdl=chat_mdl,
    )

    assert plan.mode == "compare"
    assert "willow" in plan.rewrite_query.lower() or "salicin" in plan.rewrite_query.lower()
    assert "aspirin" in plan.rewrite_query.lower()


@pytest.mark.asyncio
@pytest.mark.p2
async def test_build_follow_up_plan_forces_fresh_on_exact_repeated_query():
    messages = [
        {"role": "user", "content": "what accupuncture points can be used for nausea?"},
        {"role": "assistant", "content": "Pericardium 6 (P6)."},
        {"role": "user", "content": "what accupuncture points can be used for nausea?"},
    ]
    prior_reference = {
        "turn_state": {
            "selected_chunks": [
                {
                    "chunk_id": "ck1",
                    "doc_id": "d1",
                    "page_num": 72,
                    "image_id": "img-A",
                    "content_with_weight": "Pericardium 6 helps with nausea.",
                }
            ],
            "selected_doc_ids": ["d1"],
            "selected_chunk_ids": ["ck1"],
            "selected_image_ids": ["img-A"],
            "evidence_summary": "Pericardium 6 helps with nausea.",
        }
    }
    chat_mdl = _StubChatModel(
        '{"mode":"reuse","rewrite_query":"what accupuncture points can be used for nausea?","skip_retrieval":true,"artifact_refs":[],"need_multimodal":true,"reason":"planner-reuse"}'
    )

    plan = await build_follow_up_plan(
        messages=messages,
        prior_reference=prior_reference,
        latest_question="what accupuncture points can be used for nausea?",
        refine_multiturn=True,
        chat_mdl=chat_mdl,
    )

    assert plan.mode == "fresh"
    assert plan.skip_retrieval is False
    assert plan.pin_prior is False
    assert plan.hard_doc_ids == ()
    assert "override:repeat_query" in plan.reason


def _fake_sparse_model(token_count: int):
    class _Vec:
        indices = list(range(token_count))

    class _Model:
        def encode_queries(self, _text: str):
            return _Vec(), 0

    return _Model()


@pytest.mark.asyncio
@pytest.mark.p2
async def test_build_follow_up_plan_falls_back_to_classifier_when_planner_is_invalid(monkeypatch):
    """Extraction must win over the sparse gate even for terse queries.

    Pins the PRODUCTION path: the sparse model is AVAILABLE (on qdrant it
    always is), so the gate is armed — and must still defer to the
    classifier's extraction intent. The unit-test environment used to have
    no sparse model, which silently disarmed the gate and let this test
    pass while production routed extraction to local_expand re-retrieval
    (gate-first ordering bug, fixed 2026-07-17 per operator decision:
    classifier first, gate guards only fresh-bound intents).
    """
    import api.db.services.follow_up as follow_up_module

    monkeypatch.setattr(follow_up_module, "get_sparse_embedding_model", lambda: _fake_sparse_model(3))

    messages = [
        {"role": "user", "content": "What is the prior example?"},
        {"role": "assistant", "content": "It is Figure 3."},
        {"role": "user", "content": "Extract that paragraph."},
    ]
    prior_reference = {
        "turn_state": {
            "selected_chunks": [
                {"chunk_id": "ck1", "doc_id": "d1", "page_num": 5, "content_with_weight": "Prior paragraph."}
            ],
            "selected_doc_aggs": [{"doc_id": "d1"}],
            "selected_chunk_ids": ["ck1"],
            "selected_doc_ids": ["d1"],
        }
    }
    # `gen_json_validated` retries on schema violation (max_retry=2 in
    # plan_follow_up_turn), so the planner consumes 2 chat_mdl replies on the
    # invalid-mode path. The legacy standalone fallback consumes 1 reply, and
    # the classifier consumes 1 more reply ("extraction"). Total: 4 replies.
    chat_mdl = _SequenceChatModel([
        '{"mode":"invalid"}',
        '{"mode":"invalid"}',
        "Extract that paragraph.",
        "extraction",
    ])

    plan = await build_follow_up_plan(
        messages=messages,
        prior_reference=prior_reference,
        latest_question="Extract that paragraph.",
        refine_multiturn=True,
        chat_mdl=chat_mdl,
    )

    assert plan.mode == "reuse"
    assert plan.skip_retrieval is True
    assert plan.fallback_intent == "extraction"
    assert plan.rewrite_query == "Extract that paragraph."


@pytest.mark.asyncio
@pytest.mark.p2
async def test_sparse_gate_overrides_fresh_bound_intent_on_terse_continuation(monkeypatch):
    """The gate's protective job survives the reorder: a terse continuation
    the classifier misroutes to topic_shift (fresh) is expanded around the
    prior anchor instead of discarding it."""
    import api.db.services.follow_up as follow_up_module

    monkeypatch.setattr(follow_up_module, "get_sparse_embedding_model", lambda: _fake_sparse_model(3))

    messages = [
        {"role": "user", "content": "Which points treat nausea?"},
        {"role": "assistant", "content": "PC6 and ST36."},
        {"role": "user", "content": "more about those points?"},
    ]
    prior_reference = {
        "turn_state": {
            "selected_chunks": [
                {"chunk_id": "ck1", "doc_id": "d1", "page_num": 5, "content_with_weight": "PC6 nausea evidence."}
            ],
            "selected_doc_aggs": [{"doc_id": "d1"}],
            "selected_chunk_ids": ["ck1"],
            "selected_doc_ids": ["d1"],
        }
    }
    chat_mdl = _SequenceChatModel([
        '{"mode":"invalid"}',
        '{"mode":"invalid"}',
        "more about those nausea points?",
        "topic_shift",
    ])

    plan = await build_follow_up_plan(
        messages=messages,
        prior_reference=prior_reference,
        latest_question="more about those points?",
        refine_multiturn=True,
        chat_mdl=chat_mdl,
    )

    assert plan.mode == "local_expand"
    assert plan.skip_retrieval is False
    assert "sparse_continuation" in plan.reason


@pytest.mark.asyncio
@pytest.mark.p2
async def test_build_follow_up_plan_uses_planner_query_on_topic_shift():
    messages = [
        {"role": "user", "content": "what accupuncture points can be used for nausea?"},
        {"role": "assistant", "content": "Pericardium 6 (P6)."},
        {"role": "user", "content": "How to help with bone issues, eg Osteoporosis?"},
    ]
    # Sequence: standalone rewrite fallback context -> structured planner.
    # The planner query is authoritative for retrieval.
    chat_mdl = _SequenceChatModel(
        [
            "How to help with bone issues, eg Osteoporosis?",
            (
                '{"mode":"fresh","rewrite_query":"provide acupuncture points for bone issues like osteoporosis",'
                '"skip_retrieval":false,"artifact_refs":[],"need_multimodal":false,"reason":"new condition"}'
            ),
        ]
    )

    plan = await build_follow_up_plan(
        messages=messages,
        prior_reference=None,
        latest_question="How to help with bone issues, eg Osteoporosis?",
        refine_multiturn=True,
        chat_mdl=chat_mdl,
    )

    assert plan.mode == "fresh"
    assert plan.rewrite_query == "provide acupuncture points for bone issues like osteoporosis"


@pytest.mark.asyncio
@pytest.mark.p2
async def test_build_follow_up_plan_routes_pronoun_continuation_to_local_expand(monkeypatch):
    from api.db.services import follow_up as follow_up_module

    monkeypatch.setattr(follow_up_module, "_query_distinct_token_count", lambda _text: 4)
    messages = [
        {"role": "user", "content": "what accupuncture points can be used for nausea?"},
        {"role": "assistant", "content": "Pericardium 6 (P6)."},
        {"role": "user", "content": "any others as well?"},
    ]
    prior_reference = {
        "turn_state": {
            "selected_chunks": [
                {
                    "chunk_id": "ck1",
                    "doc_id": "d1",
                    "page_num": 72,
                    "image_id": "img-A",
                    "content_with_weight": "Pericardium 6 helps with nausea.",
                }
            ],
            "selected_doc_ids": ["d1"],
            "selected_chunk_ids": ["ck1"],
            "selected_image_ids": ["img-A"],
            "evidence_summary": "Pericardium 6 helps with nausea.",
        }
    }

    def _planner_should_not_run(**_kwargs):
        raise AssertionError("sparse-norm gate should bypass the LLM planner")

    monkeypatch.setattr(follow_up_module, "plan_follow_up_turn", _planner_should_not_run)

    plan = await build_follow_up_plan(
        messages=messages,
        prior_reference=prior_reference,
        latest_question="any others as well?",
        refine_multiturn=True,
        chat_mdl=None,
    )

    assert plan.mode == "local_expand"
    assert plan.pin_prior is True
    assert plan.carry_prior_to_prompt is True
    assert plan.reason.startswith("sparse_continuation:tokens=4")
    assert plan.fallback_intent == "continuation"
    # Soft-pin prior chunks + images at the snippet level. Never pin whole
    # documents — hard_doc_ids must stay empty so retrieval can still pull new
    # chunks from other docs.
    assert plan.must_include_chunk_ids == ("ck1",)
    assert plan.must_include_image_ids == ("img-A",)
    assert plan.hard_doc_ids == ()


@pytest.mark.asyncio
@pytest.mark.p2
@pytest.mark.parametrize(
    "latest", ["What about gout?", "And osteoporosis?", "How about hypertension?"]
)
async def test_build_follow_up_plan_short_topic_introducer_bypasses_sparse_gate(monkeypatch, latest):
    from api.db.services import follow_up as follow_up_module

    monkeypatch.setattr(follow_up_module, "_query_distinct_token_count", lambda _text: 3)

    async def _planner(**_kwargs):
        return {"mode": "fresh", "rewrite_query": _kwargs.get("messages", [])[-1]["content"]}

    monkeypatch.setattr(follow_up_module, "plan_follow_up_turn", _planner)

    async def _standalone(**kwargs):
        return kwargs.get("latest_question", "")

    monkeypatch.setattr(follow_up_module, "_compute_standalone_rewrite", _standalone)

    messages = [
        {"role": "user", "content": "what accupuncture points can be used for nausea?"},
        {"role": "assistant", "content": "Pericardium 6 (P6)."},
        {"role": "user", "content": latest},
    ]
    prior_reference = {
        "turn_state": {
            "selected_chunks": [
                {
                    "chunk_id": "ck1",
                    "doc_id": "d1",
                    "content_with_weight": "Pericardium 6 helps with nausea.",
                }
            ],
            "selected_doc_ids": ["d1"],
            "selected_chunk_ids": ["ck1"],
            "evidence_summary": "Pericardium 6 helps with nausea.",
        }
    }

    plan = await build_follow_up_plan(
        messages=messages,
        prior_reference=prior_reference,
        latest_question=latest,
        refine_multiturn=True,
        chat_mdl=None,
    )

    # Topic introducer + new salient term must bypass the sparse-continuation
    # gate so retrieval reopens for the new entity instead of inheriting the
    # prior turn's evidence.
    assert not plan.reason.startswith("sparse_continuation"), (
        f"sparse gate should be skipped for {latest!r}, got reason={plan.reason!r}"
    )


@pytest.mark.p2
def test_enrich_plan_local_expand_pins_prior_chunks_not_documents():
    prior_state = {
        "selected_chunks": [
            {"chunk_id": "ck1", "doc_id": "d1", "page_num": 5, "image_id": "img-A"},
            {"chunk_id": "ck2", "doc_id": "d2", "page_num": 9, "image_id": "img-B"},
        ],
        "selected_doc_ids": ["d1", "d2"],
        "selected_chunk_ids": ["ck1", "ck2"],
        "selected_image_ids": ["img-A", "img-B"],
    }

    plan = _enrich_plan(
        mode="local_expand",
        rewrite_query="more examples",
        skip_retrieval=False,
        artifact_refs=tuple(),
        need_multimodal=False,
        reason="planner",
        prior_turn_state=prior_state,
        fallback_intent="planner",
    )

    assert plan.mode == "local_expand"
    assert plan.must_include_chunk_ids == ("ck1", "ck2")
    assert plan.must_include_image_ids == ("img-A", "img-B")
    assert plan.hard_doc_ids == ()


@pytest.mark.p2
def test_enrich_plan_label_resolve_falls_back_to_chunk_ids_not_doc_ids():
    prior_state = {
        "selected_chunks": [
            {"chunk_id": "ck1", "doc_id": "d1", "page_num": 5, "image_id": "img-A"},
        ],
        "selected_doc_ids": ["d1"],
        "selected_chunk_ids": ["ck1"],
        "selected_image_ids": ["img-A"],
    }

    plan = _enrich_plan(
        mode="label_resolve",
        rewrite_query="Figure 99",
        skip_retrieval=False,
        artifact_refs=(ArtifactRef(kind="figure", label="Figure 99"),),
        need_multimodal=False,
        reason="planner",
        prior_turn_state=prior_state,
        fallback_intent="planner",
    )

    assert plan.mode == "label_resolve"
    # No artifact resolved → fall back to prior chunks/images, never to docs.
    assert plan.hard_doc_ids == ()
    assert plan.must_include_chunk_ids == ("ck1",)
    assert plan.must_include_image_ids == ("img-A",)


@pytest.mark.asyncio
@pytest.mark.p2
async def test_build_follow_up_plan_skips_sparse_gate_when_no_prior_state(monkeypatch):
    from api.db.services import follow_up as follow_up_module

    monkeypatch.setattr(follow_up_module, "_query_distinct_token_count", lambda _text: 2)
    messages = [
        {"role": "user", "content": "what accupuncture points can be used for nausea?"},
        {"role": "assistant", "content": "Pericardium 6 (P6)."},
        {"role": "user", "content": "any others?"},
    ]
    chat_mdl = _StubChatModel(
        '{"mode":"fresh","rewrite_query":"any others","skip_retrieval":false,"artifact_refs":[],"need_multimodal":false,"reason":"no prior state"}'
    )

    plan = await build_follow_up_plan(
        messages=messages,
        prior_reference=None,
        latest_question="any others?",
        refine_multiturn=True,
        chat_mdl=chat_mdl,
    )

    assert plan.mode == "fresh"
    assert plan.fallback_intent == "planner"


@pytest.mark.asyncio
@pytest.mark.p2
async def test_build_follow_up_plan_forces_fresh_on_low_overlap_topic_shift():
    messages = [
        {"role": "user", "content": "what accupuncture points can be used for nausea?"},
        {"role": "assistant", "content": "Pericardium 6 (P6)."},
        {"role": "user", "content": "How to help with bone issues, eg Osteoporosis?"},
    ]
    prior_reference = {
        "turn_state": {
            "selected_chunks": [
                {
                    "chunk_id": "ck1",
                    "doc_id": "d1",
                    "page_num": 72,
                    "image_id": "img-A",
                    "content_with_weight": "Pericardium 6 helps with nausea and vomiting.",
                }
            ],
            "selected_doc_ids": ["d1"],
            "selected_chunk_ids": ["ck1"],
            "selected_image_ids": ["img-A"],
            "evidence_summary": "Pericardium 6 helps with nausea and vomiting.",
        }
    }
    # Sequence: rewrite -> planner attempt 1 (invalid) -> planner attempt 2
    # (invalid, schema-validated retry per gen_json_validated max_retry=2) ->
    # classifier (continuation). The classifier result then drives the fresh-
    # override based on low overlap with prior evidence.
    chat_mdl = _SequenceChatModel(
        [
            "How to help with bone issues, eg Osteoporosis?",
            '{"mode":"invalid"}',
            '{"mode":"invalid"}',
            "continuation",
        ]
    )

    plan = await build_follow_up_plan(
        messages=messages,
        prior_reference=prior_reference,
        latest_question="How to help with bone issues, eg Osteoporosis?",
        refine_multiturn=True,
        chat_mdl=chat_mdl,
    )

    assert plan.mode == "fresh"
    assert plan.skip_retrieval is False
    assert plan.pin_prior is False
    assert plan.hard_doc_ids == ()
    assert plan.soft_doc_ids == ()
    assert "override:topic_shift_low_overlap" in plan.reason


@pytest.mark.asyncio
@pytest.mark.p2
async def test_build_follow_up_plan_preserves_local_expand_on_deictic_backreference():
    """Production regression (2026-06-17): "do you have more on accupuncture
    regarding this?" is an anaphoric continuation, but the planner's rewrite kept
    the raw deictic (no anchor restored) and the new aspect was mistyped
    ("accupuncture"), so it shared no token with the prior carpal-tunnel evidence.
    The lexical topic_shift_low_overlap override then dropped the prior anchor and
    retrieval drifted to an unrelated book. The trailing back-reference ("...this?")
    must keep the override from firing so local_expand + prior pin survive."""
    messages = [
        {"role": "user", "content": "what treatments can I use for carpal tunnel syndrome?"},
        {"role": "assistant", "content": "Acupuncture points PC-8 to PC-5 and herbal formulas."},
        {"role": "user", "content": "do you have more on accupuncture regarding this?"},
    ]
    prior_reference = {
        "turn_state": {
            "selected_chunks": [
                {
                    "chunk_id": "ck1",
                    "doc_id": "d1",
                    "page_num": 241,
                    "image_id": "img-A",
                    "content_with_weight": "Carpal tunnel syndrome: needle PC-8 to PC-5; herbal formulas for wrist pain.",
                }
            ],
            "selected_doc_ids": ["d1"],
            "selected_chunk_ids": ["ck1"],
            "selected_image_ids": ["img-A"],
            "evidence_summary": "Carpal tunnel syndrome: needle PC-8 to PC-5; herbal formulas for wrist pain.",
        }
    }
    # The planner picks local_expand (correct intent) but leaves the deictic
    # unresolved in rewrite_query, and the standalone rewrite also fails to
    # restore the anchor — the exact production failure mode.
    raw = "do you have more on accupuncture regarding this?"
    chat_mdl = _SequenceChatModel(
        [
            raw,
            '{"mode":"local_expand","rewrite_query":"' + raw + '","skip_retrieval":false,'
            '"artifact_refs":[],"need_multimodal":false,"reason":"continuation on acupuncture"}',
        ]
    )

    plan = await build_follow_up_plan(
        messages=messages,
        prior_reference=prior_reference,
        latest_question=raw,
        refine_multiturn=True,
        chat_mdl=chat_mdl,
    )

    assert plan.mode == "local_expand"
    assert plan.pin_prior is True
    assert "override:topic_shift_low_overlap" not in plan.reason
    assert plan.must_include_chunk_ids == ("ck1",)


@pytest.mark.asyncio
@pytest.mark.p2
async def test_build_follow_up_plan_keeps_local_expand_when_standalone_rewrite_restores_overlap():
    messages = [
        {"role": "user", "content": "what accupuncture points can be used for nausea?"},
        {"role": "assistant", "content": "Pericardium 6 (P6)."},
        {"role": "user", "content": "any other treatments supporting the use of P6?"},
    ]
    prior_reference = {
        "turn_state": {
            "selected_chunks": [
                {
                    "chunk_id": "ck1",
                    "doc_id": "d1",
                    "page_num": 72,
                    "image_id": "img-A",
                    "content_with_weight": "Pericardium 6 helps with nausea and vomiting.",
                }
            ],
            "selected_doc_ids": ["d1"],
            "selected_chunk_ids": ["ck1"],
            "selected_image_ids": ["img-A"],
            "evidence_summary": "Pericardium 6 helps with nausea and vomiting.",
        }
    }
    standalone = "other treatments supporting the use of acupuncture point P6 (Neiguan) for nausea"
    chat_mdl = _SequenceChatModel(
        [
            standalone,
            (
                '{"mode":"local_expand","rewrite_query":"'
                + standalone
                + '","skip_retrieval":false,"artifact_refs":[],"need_multimodal":false,'
                '"reason":"User asks for additional evidence on the same point, expanding local thread."}'
            ),
        ]
    )

    plan = await build_follow_up_plan(
        messages=messages,
        prior_reference=prior_reference,
        latest_question="any other treatments supporting the use of P6?",
        refine_multiturn=True,
        chat_mdl=chat_mdl,
    )

    assert plan.mode == "local_expand"
    assert plan.rewrite_query == standalone
    assert "override:topic_shift_low_overlap" not in plan.reason


@pytest.mark.asyncio
@pytest.mark.p2
async def test_build_follow_up_plan_keeps_elided_local_expand_with_prior_evidence(monkeypatch):
    from api.db.services import follow_up as follow_up_module

    # Force the structured planner path. The sparse-token gate is a faster
    # deterministic path for short continuations; this test pins the fallback
    # planner behavior when sparse scoring is unavailable or inconclusive.
    monkeypatch.setattr(follow_up_module, "_query_distinct_token_count", lambda _text: None)

    messages = [
        {"role": "user", "content": "what treatments can I use for carpal tunnel syndrome?"},
        {
            "role": "assistant",
            "content": "Pericardium 6 and several herbs were mentioned for carpal tunnel syndrome.",
        },
        {"role": "user", "content": "do you have more on herbs?"},
    ]
    prior_reference = {
        "turn_state": {
            "selected_chunks": [
                {
                    "chunk_id": "ck-herbs",
                    "doc_id": "d1",
                    "page_num": 18,
                    "content_with_weight": (
                        "Ledebouriella Fang Feng, Cassia Gui Zhi, and Notopterygium "
                        "Qiang Huo are discussed near carpal tunnel syndrome evidence."
                    ),
                }
            ],
            "selected_doc_ids": ["d1"],
            "selected_chunk_ids": ["ck-herbs"],
            "evidence_summary": (
                "Pericardium 6 and herbs are prior evidence for carpal tunnel syndrome."
            ),
        }
    }
    chat_mdl = _SequenceChatModel(
        [
            "do you have more on herbs?",
            (
                '{"mode":"local_expand","rewrite_query":"do you have more on herbs?",'
                '"skip_retrieval":false,"artifact_refs":[],"need_multimodal":false,'
                '"reason":"User asks for additional herbs on the same treatment thread."}'
            ),
        ]
    )

    plan = await build_follow_up_plan(
        messages=messages,
        prior_reference=prior_reference,
        latest_question="do you have more on herbs?",
        refine_multiturn=True,
        chat_mdl=chat_mdl,
    )

    assert plan.mode == "local_expand"
    assert plan.pin_prior is True
    assert plan.must_include_chunk_ids == ("ck-herbs",)
    assert "override:topic_shift_low_overlap" not in plan.reason


@pytest.mark.p2
def test_load_prior_turn_state_preserves_expansion_image_id():
    prior_reference = {
        "turn_state": {
            "selected_chunks": [
                {
                    "chunk_id": "ck1",
                    "doc_id": "d1",
                    "page_num": 4,
                    "expansion_image_id": "img-expansion",
                    "content_with_weight": "caption",
                }
            ]
        }
    }

    state = load_prior_turn_state(prior_reference)

    assert state["selected_image_ids"] == ["img-expansion"]
    assert state["selected_chunks"][0]["expansion_image_id"] == "img-expansion"


@pytest.mark.p2
def test_build_legacy_turn_state_derives_selected_state_from_legacy_reference_chunks():
    legacy = _build_legacy_turn_state(
        {
            "chunks": [
                {
                    "chunk_id": "ck-1",
                    "doc_id": "d1",
                    "page_num": 7,
                    "image_id": "img-1",
                    "content_with_weight": "Legacy evidence",
                }
            ],
            "doc_aggs": [{"doc_id": "d1"}],
            "intent": {"selection_mode": "section_cluster"},
        }
    )

    assert legacy["selection_mode"] == "section_cluster"
    assert legacy["selected_chunk_ids"] == ["ck-1"]
    assert legacy["selected_doc_ids"] == ["d1"]
    assert legacy["selected_image_ids"] == ["img-1"]
    assert legacy["selected_page_keys"] == ["d1::7"]
    assert legacy["selected_doc_aggs"] == [{"doc_id": "d1"}]


@pytest.mark.p2
def test_planner_prior_turn_summary_is_compact_and_deduped():
    summary = _planner_prior_turn_summary(
        {
            "mode": "reuse",
            "selection_mode": " grounded ",
            "selected_doc_ids": ["d1", "d1", "d2"],
            "selected_image_ids": [["img-1"], "img-1", "img-2"],
            "selected_labels": [{"kind": "figure", "label": "Figure 3"}],
            "evidence_summary": "  prior evidence  ",
            "selected_chunks": [{"chunk_id": "ck-1"}],
            "used_excerpts": "  [Page 5] Key passage quoted from image.  ",
        }
    )

    assert summary == {
        "mode": "reuse",
        "selection_mode": "grounded",
        "selected_doc_ids": ["d1", "d2"],
        "selected_image_ids": ["img-1", "img-2"],
        "selected_labels": [{"kind": "figure", "label": "Figure 3"}],
        "evidence_summary": "prior evidence",
        "used_excerpts": "[Page 5] Key passage quoted from image.",
    }


@pytest.mark.p2
def test_enrich_plan_downgrades_reuse_without_selected_chunks_to_local_expand():
    plan = _enrich_plan(
        mode="reuse",
        rewrite_query="Explain that figure",
        skip_retrieval=True,
        artifact_refs=tuple(),
        need_multimodal=False,
        reason="planner",
        prior_turn_state={
            "selected_chunks": [],
            "selected_doc_ids": ["d1"],
            "selected_chunk_ids": [],
            "selected_image_ids": [],
        },
        fallback_intent="planner",
    )

    assert plan.mode == "local_expand"
    assert plan.skip_retrieval is False
    assert plan.hard_doc_ids == ()
    assert plan.soft_doc_ids == ()
    assert plan.carry_prior_to_prompt is True


@pytest.mark.p2
def test_enrich_plan_downgrades_label_resolve_without_prior_evidence_to_fresh():
    plan = _enrich_plan(
        mode="label_resolve",
        rewrite_query="Figure 3",
        skip_retrieval=False,
        artifact_refs=(ArtifactRef(kind="figure", label="Figure 3"),),
        need_multimodal=False,
        reason="planner",
        prior_turn_state={
            "selected_chunks": [],
            "selected_doc_ids": [],
            "selected_chunk_ids": [],
            "selected_image_ids": [],
        },
        fallback_intent="planner",
    )

    assert plan.mode == "fresh"
    assert plan.hard_doc_ids == ()
    assert plan.must_include_chunk_ids == ()
    assert plan.must_include_image_ids == ()


@pytest.mark.p2
def test_resolve_plan_prior_chunks_matches_label_reference_against_prior_selected_chunks():
    prior_state = {
        "selected_chunks": [
            {"chunk_id": "ck-a", "doc_id": "d1", "page_num": 5, "content_with_weight": "Figure 3 shows the meridian."},
            {"chunk_id": "ck-b", "doc_id": "d1", "page_num": 8, "content_with_weight": "Unrelated text."},
        ]
    }
    plan = FollowUpPlan(
        mode="label_resolve",
        rewrite_query="Figure 3",
        skip_retrieval=False,
        pin_prior=True,
        carry_prior_to_prompt=False,
        hard_doc_ids=("d1",),
        soft_doc_ids=("d1",),
        must_include_chunk_ids=(),
        must_include_image_ids=(),
        artifact_refs=(ArtifactRef(kind="figure", label="Figure 3"),),
        need_multimodal=False,
        reason="label ref",
        fallback_intent="planner",
    )

    matched = resolve_plan_prior_chunks(plan, prior_state)

    assert [chunk["chunk_id"] for chunk in matched] == ["ck-a"]


@pytest.mark.p2
def test_resolve_artifact_ref_chunks_prefers_semantic_chunk_text_over_filename_only_match():
    matched = _resolve_artifact_ref_chunks(
        (ArtifactRef(kind="figure", label="Figure 3"),),
        [
            {
                "chunk_id": "ck-filename",
                "doc_id": "d1",
                "page_num": 1,
                "document_name": "Atlas Figure 3 Appendix.pdf",
                "content_with_weight": "Unrelated introduction",
            },
            {
                "chunk_id": "ck-semantic",
                "doc_id": "d1",
                "page_num": 2,
                "content_with_weight": "Figure 3 shows the meridian layout.",
            },
        ],
    )

    assert [chunk["chunk_id"] for chunk in matched] == ["ck-semantic"]


@pytest.mark.p2
def test_resolve_artifact_ref_chunks_falls_back_to_filename_metadata_when_semantic_text_is_absent():
    matched = _resolve_artifact_ref_chunks(
        (ArtifactRef(kind="figure", label="Figure 3"),),
        [
            {
                "chunk_id": "ck-filename",
                "doc_id": "d1",
                "page_num": 1,
                "document_name": "Atlas Figure 3 Appendix.pdf",
                "content_with_weight": "Unrelated introduction",
            }
        ],
    )

    assert [chunk["chunk_id"] for chunk in matched] == ["ck-filename"]


@pytest.mark.p2
def test_enforce_follow_up_prompt_candidates_prepends_required_prior_artifact():
    prior_state = {
        "selected_chunks": [
            {"chunk_id": "ck-prior", "doc_id": "d1", "page_num": 5, "image_id": "img-A", "content_with_weight": "Pinned figure"}
        ]
    }
    prompt_candidates = [
        {"chunk_id": "ck-new", "doc_id": "d1", "page_num": 6, "image_id": "img-B", "content_with_weight": "Different figure"}
    ]
    plan = FollowUpPlan(
        mode="reuse",
        rewrite_query="Explain that figure",
        skip_retrieval=True,
        pin_prior=True,
        carry_prior_to_prompt=False,
        hard_doc_ids=("d1",),
        soft_doc_ids=("d1",),
        must_include_chunk_ids=("ck-prior",),
        must_include_image_ids=("img-A",),
        artifact_refs=(),
        need_multimodal=True,
        reason="reuse prior figure",
        fallback_intent="planner",
    )

    enforced = enforce_follow_up_prompt_candidates(prompt_candidates, plan, prior_state, max_chunks=2)

    assert [chunk["chunk_id"] for chunk in enforced] == ["ck-prior", "ck-new"]


@pytest.mark.p2
def test_enforce_follow_up_prompt_candidates_compare_mode_carries_prior_after_fresh_hits():
    prior_state = {
        "selected_chunks": [
            {"chunk_id": "ck-prior", "doc_id": "d1", "page_num": 5, "content_with_weight": "Prior figure"}
        ]
    }
    prompt_candidates = [
        {"chunk_id": "ck-new-1", "doc_id": "d2", "page_num": 1, "content_with_weight": "Fresh hit 1"},
        {"chunk_id": "ck-new-2", "doc_id": "d2", "page_num": 2, "content_with_weight": "Fresh hit 2"},
    ]
    plan = FollowUpPlan(
        mode="compare",
        rewrite_query="Compare with the previous figure",
        skip_retrieval=False,
        pin_prior=False,
        carry_prior_to_prompt=True,
        hard_doc_ids=(),
        soft_doc_ids=("d1",),
        must_include_chunk_ids=(),
        must_include_image_ids=(),
        artifact_refs=(),
        need_multimodal=False,
        reason="compare",
        fallback_intent="planner",
    )

    enforced = enforce_follow_up_prompt_candidates(prompt_candidates, plan, prior_state, max_chunks=2)

    assert [chunk["chunk_id"] for chunk in enforced] == ["ck-new-1", "ck-new-2", "ck-prior"]


@pytest.mark.p2
def test_build_kbinfos_from_prior_state_falls_back_to_reference_doc_aggs():
    kbinfos = build_kbinfos_from_prior_state(
        {
            "selected_chunks": [
                {
                    "chunk_id": "ck1",
                    "doc_id": "d1",
                    "page_num": 5,
                    "content_with_weight": "Prior evidence",
                }
            ],
            "selected_doc_aggs": [],
        },
        prior_reference={"doc_aggs": [{"doc_id": "d1", "count": 1}]},
    )

    assert kbinfos["total"] == 1
    assert kbinfos["doc_aggs"] == [{"doc_id": "d1", "count": 1}]
    assert kbinfos["chunks"][0]["content_with_weight"] == "Prior evidence"


@pytest.mark.p2
def test_artifact_ref_variants_cover_common_abbreviations():
    assert _artifact_ref_variants(ArtifactRef(kind="figure", label="Figure 3")) == {"figure 3", "fig. 3", "fig 3"}
    assert _artifact_ref_variants(ArtifactRef(kind="table", label="Table 2")) == {
        "table 2",
        "tab. 2",
        "tab 2",
        "tbl. 2",
        "tbl 2",
    }
    assert _artifact_ref_variants(ArtifactRef(kind="appendix", label="Appendix A")) == {
        "appendix a",
        "app. a",
        "app a",
    }
    assert _artifact_ref_variants(ArtifactRef(kind="equation", label="Equation 7")) == {
        "equation 7",
        "eq. 7",
        "eq 7",
        "eqn. 7",
        "eqn 7",
    }


@pytest.mark.p2
def test_merge_chunk_lists_local_dedupes_by_chunk_identity_and_preserves_runtime_fields():
    merged = _merge_chunk_lists_local(
        [
            {"chunk_id": "ck-1", "doc_id": "d1", "content_with_weight": "Primary", "vector": [1]},
            {"chunk_id": "ck-2", "doc_id": "d1", "content_with_weight": "Secondary"},
        ],
        [
            {"chunk_id": "ck-1", "doc_id": "d1", "content_with_weight": "Duplicate", "vector": [2]},
            {"chunk_id": "ck-3", "doc_id": "d2", "content_with_weight": "Tertiary", "content_ltks": [1, 2]},
        ],
    )

    assert [chunk["chunk_id"] for chunk in merged] == ["ck-1", "ck-2", "ck-3"]
    assert merged[0]["vector"] == [1]
    assert merged[2]["content_ltks"] == [1, 2]


@pytest.mark.p2
def test_build_turn_state_persists_selected_chunks_and_prompt_images():
    plan = FollowUpPlan(
        mode="reuse",
        rewrite_query="Explain Figure 3",
        skip_retrieval=True,
        pin_prior=True,
        carry_prior_to_prompt=False,
        hard_doc_ids=("d1",),
        soft_doc_ids=("d1",),
        must_include_chunk_ids=("ck1",),
        must_include_image_ids=("img-A",),
        artifact_refs=(ArtifactRef(kind="figure", label="Figure 3"),),
        need_multimodal=True,
        reason="reuse prior figure",
        fallback_intent="planner",
    )
    turn_state = build_turn_state(
        plan=plan,
        user_query="Explain that figure.",
        retrieval_query="Explain Figure 3",
        selection_mode="reuse",
        selected_chunks=[
            {
                "chunk_id": "ck1",
                "doc_id": "d1",
                "page_num": 5,
                "expansion_image_id": "img-expansion",
                "content_with_weight": "Figure 3 caption",
                "grounded_bbox": [1, 2, 3, 4],
            }
        ],
        selected_doc_aggs=[{"doc_id": "d1"}],
        prompt_image_ids=["img-expansion"],
        prompt_image_specs=[
            {
                "kind": "page-crop",
                "image_id": "img-page",
                "page_num": 5,
                "bbox": [10, 20, 110, 220],
            }
        ],
    )

    assert turn_state["selected_chunk_ids"] == ["ck1"]
    assert turn_state["selected_image_ids"] == ["img-expansion", "img-page"]
    assert turn_state["prompt_image_specs"] == [
        {"kind": "page-crop", "image_id": "img-page", "page_num": 5, "bbox": [10, 20, 110, 220]}
    ]
    assert turn_state["selected_chunks"][0]["expansion_image_id"] == "img-expansion"
    assert turn_state["selected_labels"][0]["label"] == "Figure 3"


@pytest.mark.p2
def test_evidence_ledger_round_trips_and_resolves_artifact_refs():
    indexed = (
        "[Evidence 0, Page 6 | Identifier: EXPLICIT:P6] "
        "Fig. 6 shows P6 settles Stomach Qi and directs it downward."
    )
    ledger = EvidenceLedger.from_indexed_evidence(
        indexed,
        [
            {
                "chunk_id": "ck-p6",
                "doc_id": "doc-a",
                "image_id": "img-p6",
                "page_num": 6,
            }
        ],
    )

    restored = EvidenceLedger.from_dicts(ledger.to_dicts())
    matches = restored.resolve_artifact_refs((ArtifactRef(kind="figure", label="Fig. 6"),))

    assert len(matches) == 1
    assert matches[0].identifier_state == "EXPLICIT"
    assert matches[0].identifier == "P6"
    assert matches[0].chunk_id == "ck-p6"


@pytest.mark.p2
def test_evidence_ledger_record_text_excludes_the_merge_separator():
    """The merged Stage-2 evidence joins units with KNOWLEDGE_SEPARATOR (`_merge_grounded_parts`); a ledger record's
    text ends before it, and a separator inside a block body is kept. Mutation: slice header to header as before →
    "Alpha. ------" → fails."""
    from api.db.services.vision_pipeline import _merge_grounded_parts

    merged, _ = _merge_grounded_parts([
        "[Evidence 0, Page 1 | Identifier: NOT_APPLICABLE] Alpha.",
        "[Evidence 1, Page 2 | Identifier: NOT_APPLICABLE] Beta.\n\n------\n\nGamma.",
        "[Evidence 2, Page 3 | Identifier: NOT_APPLICABLE] Delta.",
    ])
    ledger = EvidenceLedger.from_indexed_evidence(merged, [{"chunk_id": f"c{i}"} for i in range(3)])
    assert [record.text for record in ledger.records] == ["Alpha.", "Beta. ------ Gamma.", "Delta."]


@pytest.mark.p2
def test_evidence_ledger_resolves_conversation_local_fig_index():
    ledger = EvidenceLedger.from_indexed_evidence(
        "[Evidence 6, Page 72 | Identifier: EXPLICIT:Pericardium 6] "
        "Pericardium 6 treats nausea by settling Stomach Qi downward.",
        [
            {},
            {},
            {},
            {},
            {},
            {},
            {"chunk_id": "ck-p6", "doc_id": "doc-a", "image_id": "img-p6", "page_num": 72},
        ],
    )

    matches = ledger.resolve_artifact_refs((ArtifactRef(kind="figure", label="Fig. 6"),))

    assert len(matches) == 1
    assert matches[0].index == 6
    assert matches[0].identifier == "Pericardium 6"
    assert matches[0].chunk_id == "ck-p6"


@pytest.mark.asyncio
@pytest.mark.p2
async def test_build_follow_up_plan_forces_label_resolve_for_prior_conversation_fig_index():
    ledger = EvidenceLedger.from_indexed_evidence(
        "[Evidence 6, Page 72 | Identifier: EXPLICIT:Pericardium 6] "
        "Pericardium 6 treats nausea by settling Stomach Qi downward.",
        [
            {},
            {},
            {},
            {},
            {},
            {},
            {"chunk_id": "ck-p6", "doc_id": "doc-a", "image_id": "img-p6", "page_num": 72},
        ],
    )
    prior_reference = {
        "turn_state": {
            "selected_chunks": [
                {
                    "chunk_id": "ck-p6",
                    "doc_id": "doc-a",
                    "page_num": 72,
                    "image_id": "img-p6",
                    "content_with_weight": "Pericardium 6 treats nausea.",
                }
            ],
            "selected_chunk_ids": ["ck-p6"],
            "selected_doc_ids": ["doc-a"],
            "selected_image_ids": ["img-p6"],
            "evidence_ledger": ledger.to_dicts(),
        }
    }

    plan = await build_follow_up_plan(
        messages=[
            {"role": "user", "content": "what treatments can be used for nausea?"},
            {"role": "assistant", "content": "Acupuncture helps nausea Fig. 6."},
            {"role": "user", "content": "Explain Fig. 6 please"},
        ],
        prior_reference=prior_reference,
        latest_question="Explain Fig. 6 please",
        refine_multiturn=True,
        chat_mdl=_StubChatModel('{"mode":"fresh","rewrite_query":"wrong","artifact_refs":[]}'),
    )

    assert plan.mode == "label_resolve"
    assert plan.artifact_refs == (ArtifactRef(kind="figure", label="Fig. 6"),)
    assert plan.reason == "deterministic_prior_artifact_ref"
    assert plan.need_multimodal is True


@pytest.mark.p2
def test_resolve_plan_prior_chunks_prefers_evidence_ledger_identity():
    ledger = EvidenceLedger.from_indexed_evidence(
        "[Evidence 0, Page 6 | Identifier: EXPLICIT:P6] Fig. 6 names P6.",
        [
            {
                "chunk_id": "ck-p6",
                "doc_id": "doc-a",
                "image_id": "img-p6",
                "page_num": 6,
                "doc_type_kwd": "figure",
            }
        ],
    )
    plan = FollowUpPlan(
        mode="label_resolve",
        rewrite_query="Explain Fig. 6",
        skip_retrieval=False,
        pin_prior=True,
        carry_prior_to_prompt=False,
        hard_doc_ids=(),
        soft_doc_ids=(),
        must_include_chunk_ids=(),
        must_include_image_ids=(),
        artifact_refs=(ArtifactRef(kind="figure", label="Figure 6"),),
        need_multimodal=True,
        reason="figure follow-up",
    )

    chunks = resolve_plan_prior_chunks(
        plan,
        {
            "selected_chunks": [],
            "evidence_ledger": ledger.to_dicts(),
        },
    )

    assert chunks[0]["chunk_id"] == "ck-p6"
    assert chunks[0]["identifier"] == "P6"
    assert chunks[0]["image_id"] == "img-p6"


@pytest.mark.p2
def test_prior_entity_ref_returns_prior_ledger_candidates_without_substring_match():
    ledger = EvidenceLedger.from_indexed_evidence(
        "[Evidence 0, Page 6 | Identifier: EXPLICIT:P6] Pericardium 6 settles Stomach Qi.",
        [{"chunk_id": "ck-p6", "doc_id": "doc-a", "image_id": "img-p6", "page_num": 6}],
    )
    plan = FollowUpPlan(
        mode="local_expand",
        rewrite_query="What is the point mentioned?",
        skip_retrieval=False,
        pin_prior=True,
        carry_prior_to_prompt=True,
        hard_doc_ids=(),
        soft_doc_ids=(),
        must_include_chunk_ids=(),
        must_include_image_ids=(),
        artifact_refs=(),
        need_multimodal=False,
        reason="entity follow-up",
        prior_entity_ref=PriorEntityRef(kind="entity", description="the point you mentioned"),
    )

    chunks = resolve_plan_prior_chunks(plan, {"evidence_ledger": ledger.to_dicts()})

    assert [chunk["chunk_id"] for chunk in chunks] == ["ck-p6"]


@pytest.mark.p2
def test_rewrite_guard_flags_dropped_content_tokens():
    # Real failure case: rewriter compressed a 3-content-token question to one.
    dropped = _rewrite_dropped_latest_tokens(
        "so Danshen can be used to treat nausea?",
        "Danshen",
    )
    assert "treat" in dropped
    assert "nausea" in dropped


@pytest.mark.p2
def test_rewrite_guard_silent_when_all_salient_tokens_preserved():
    # Interrogatives ("what") and stopwords ("for", "can", "be") are filtered
    # by the salient-term layer; the rewrite keeps every remaining content
    # token (used, acupuncture, points, nausea).
    dropped = _rewrite_dropped_latest_tokens(
        "what acupuncture points can be used for nausea?",
        "acupuncture points used for nausea",
    )
    assert dropped == set()


@pytest.mark.p2
def test_rewrite_guard_silent_when_latest_is_too_vague():
    # Vague follow-ups (below the substantive-token floor) must not trigger
    # the guard; the rewriter is allowed to expand them freely.
    dropped = _rewrite_dropped_latest_tokens(
        "anything else?",
        "more acupuncture points for nausea",
    )
    assert dropped == set()


@pytest.mark.p2
def test_rewrite_guard_ignores_interrogatives_and_determiners():
    # "what", "is", "the", "of", "for" are filtered by _salient_query_terms.
    # The remaining salient tokens (standard, dosage, danshen, nausea) must
    # all be preserved in the rewrite.
    dropped = _rewrite_dropped_latest_tokens(
        "what is the standard dosage of Danshen for nausea?",
        "standard dosage Danshen nausea",
    )
    assert dropped == set()


@pytest.mark.p2
def test_headline_anchored_continuation_overrides_fresh():
    """Headline-anchored continuation guard (2026-06-19): when the planner
    returns mode=fresh but the latest question has high lexical overlap with
    the conversation headline (Conversation.name), the override MUST flip
    the plan to local_expand with the headline anchored in the rewrite query.

    Contract: a conversation has a persistent topic (the headline). Unless
    the latest question clearly introduces a different topic, follow-ups
    should stay within the topic and pull more evidence from the KB.
    local_expand always sets skip_retrieval=False, so the KB is never
    starved. This is language-agnostic (token overlap, no wordlists).
    """
    from api.db.services.follow_up import (
        _apply_fresh_turn_override,
        _enrich_plan,
    )

    plan = _enrich_plan(
        mode="fresh",
        rewrite_query="do you have more on carpal tunnel treatments",
        skip_retrieval=False,
        artifact_refs=tuple(),
        need_multimodal=False,
        reason="planner:fresh",
        prior_turn_state={},
        fallback_intent="topic_shift",
    )
    messages = [
        {"role": "user", "content": "what treatments can I use for carpal tunnel syndrome? Also include herbs and formulas."},
        {"role": "assistant", "content": "Treatment for carpal tunnel syndrome can involve..."},
        {"role": "user", "content": "do you have more on carpal tunnel treatments?"},
    ]
    prior_turn_state = {
        "selected_chunks": [{"doc_id": "d1", "content_with_weight": "carpal tunnel acupuncture"}],
        "evidence_summary": "carpal tunnel syndrome acupuncture treatments",
    }

    overridden = _apply_fresh_turn_override(
        plan,
        messages=messages,
        latest_question="do you have more on carpal tunnel treatments?",
        prior_turn_state=prior_turn_state,
        conversation_topic="what treatments can I use for carpal tunnel syndrome? Also include herbs and formulas.",
    )
    assert overridden.mode == "local_expand"
    assert overridden.skip_retrieval is False
    assert "carpal tunnel" in overridden.rewrite_query.lower()


@pytest.mark.p2
def test_headline_anchored_continuation_allows_topic_switch():
    """When the latest question has LOW overlap with the headline, the
    headline-anchored continuation guard MUST NOT fire — the user really
    did switch topics, and fresh is correct.
    """
    from api.db.services.follow_up import (
        _apply_fresh_turn_override,
        _enrich_plan,
    )

    plan = _enrich_plan(
        mode="fresh",
        rewrite_query="how to configure nginx reverse proxy",
        skip_retrieval=False,
        artifact_refs=tuple(),
        need_multimodal=False,
        reason="planner:fresh",
        prior_turn_state={},
        fallback_intent="topic_shift",
    )
    messages = [
        {"role": "user", "content": "what treatments can I use for carpal tunnel syndrome?"},
        {"role": "assistant", "content": "Treatment for carpal tunnel..."},
        {"role": "user", "content": "how to configure nginx reverse proxy"},
    ]
    prior_turn_state = {
        "selected_chunks": [{"doc_id": "d1", "content_with_weight": "carpal tunnel"}],
    }

    overridden = _apply_fresh_turn_override(
        plan,
        messages=messages,
        latest_question="how to configure nginx reverse proxy",
        prior_turn_state=prior_turn_state,
        conversation_topic="what treatments can I use for carpal tunnel syndrome?",
    )
    # Low overlap with headline → no override → stays fresh
    assert overridden.mode == "fresh"


@pytest.mark.p1
def test_rewrite_anchor_gain_counts_prior_turn_terms():
    # baseline-mt-r7 tcm-mt-001 shape: rewrite drops the discourse particle
    # "well" but gains the prior turn's carpal-tunnel anchor. Gain must
    # strictly outnumber the drop so the caller keeps the rewrite.
    from api.db.services.follow_up import _rewrite_anchor_gain

    messages = [
        {"role": "user", "content": "What treatments can I use for carpal tunnel syndrome?"},
        {"role": "assistant", "content": "…"},
        {"role": "user", "content": "are there physical exercises as well?"},
    ]
    latest = "are there physical exercises as well?"
    rewrite = "What physical exercises can be used to treat carpal tunnel syndrome?"
    gain = _rewrite_anchor_gain(latest, rewrite, messages)
    dropped = _rewrite_dropped_latest_tokens(latest, rewrite)
    # terms are stemmed by _query_terms; assert on stable stems only
    assert {"carpal", "tunnel"} <= gain
    assert len(gain) > len(dropped)


@pytest.mark.p1
def test_rewrite_anchor_gain_zero_for_pure_compression():
    # The original over-compression failure gains no prior anchor — the
    # net-information rule must still revert it.
    from api.db.services.follow_up import _rewrite_anchor_gain

    messages = [
        {"role": "user", "content": "Tell me about Danshen."},
        {"role": "assistant", "content": "…"},
        {"role": "user", "content": "so Danshen can be used to treat nausea?"},
    ]
    latest = "so Danshen can be used to treat nausea?"
    rewrite = "Danshen"
    gain = _rewrite_anchor_gain(latest, rewrite, messages)
    dropped = _rewrite_dropped_latest_tokens(latest, rewrite)
    assert len(gain) <= len(dropped)


@pytest.mark.p1
def test_rewrite_anchor_gain_empty_without_prior_user_turns():
    from api.db.services.follow_up import _rewrite_anchor_gain

    messages = [{"role": "user", "content": "single turn question about herbs?"}]
    assert _rewrite_anchor_gain("single turn question about herbs?", "herbs overview", messages) == set()


def _r7_prior_state():
    # Prior turn: 3 selected chunks with full metadata; ledger records point at
    # two of them; only chunk 0 and 2 were cited.
    selected = [
        {"chunk_id": "ck-a", "doc_id": "d1", "docnm_kwd": "Pain Atlas.pdf", "page_num": 152, "content_with_weight": "Table of herpes patterns"},
        {"chunk_id": "ck-b", "doc_id": "d1", "docnm_kwd": "Pain Atlas.pdf", "page_num": 153, "content_with_weight": "Herb details"},
        {"chunk_id": "ck-c", "doc_id": "d2", "docnm_kwd": "Formulas.pdf", "page_num": 78, "content_with_weight": "Formula table"},
    ]
    ledger = EvidenceLedger.from_indexed_evidence(
        "[Evidence 0, Page 152 | Identifier: EXPLICIT:Table 3] Table of herpes patterns",
        [selected[0]],
    )
    return {
        "selected_chunks": selected,
        "evidence_ledger": ledger.to_dicts(),
        "cited_indices": [0, 2],
    }


def _r7_plan(mode):
    return FollowUpPlan(
        mode=mode,
        rewrite_query="please rebuild the table properly",
        skip_retrieval=True,
        pin_prior=True,
        carry_prior_to_prompt=True,
        hard_doc_ids=(),
        soft_doc_ids=(),
        must_include_chunk_ids=(),
        must_include_image_ids=(),
        artifact_refs=(ArtifactRef(kind="table", label="Table 3"),),
        need_multimodal=False,
        reason="rebuild table",
        prior_entity_ref=None,
    )


@pytest.mark.p1
def test_reuse_pin_hydrates_stored_metadata_and_unions_cited():
    # R7 leg 2 anchor (live session 7549a2cc): a redo turn must carry the FULL
    # cited evidence with real doc names/pages, not 4 metadata-stripped ledger
    # reconstructions.
    chunks = resolve_plan_prior_chunks(_r7_plan("reuse"), _r7_prior_state())
    ids = [c.get("chunk_id") for c in chunks]
    assert "ck-a" in ids and "ck-c" in ids  # ledger match + cited union
    by_id = {c.get("chunk_id"): c for c in chunks}
    assert by_id["ck-a"].get("docnm_kwd") == "Pain Atlas.pdf"  # hydrated, not reconstructed
    assert by_id["ck-a"].get("page_num") == 152


@pytest.mark.p1
def test_non_reuse_modes_keep_narrow_pin():
    # label_resolve keeps the focused artifact pin (no cited union).
    chunks = resolve_plan_prior_chunks(_r7_plan("label_resolve"), _r7_prior_state())
    ids = [c.get("chunk_id") for c in chunks]
    assert ids == ["ck-a"]


@pytest.mark.p1
def test_reuse_pin_lifts_carry_cap_to_full_cited_selection():
    state = _r7_prior_state()
    # 9 cited chunks — well past the default 4-chunk carry cap.
    state["selected_chunks"] = [
        {"chunk_id": f"ck-{i}", "doc_id": "d1", "docnm_kwd": "Pain Atlas.pdf", "page_num": 100 + i, "content_with_weight": f"row {i}"}
        for i in range(9)
    ]
    state["cited_indices"] = list(range(9))
    state["evidence_ledger"] = []
    chunks = resolve_plan_prior_chunks(_r7_plan("reuse"), state)
    assert len(chunks) == 9


def test_pinned_prior_chunk_capacity_follows_the_operator_evidence_budget():
    """dialog_service must derive the carry cap for pinned prior chunks from
    dialog.top_n, never from the module's fallback literal — a fixed cap
    silently starves pinning on dialogs tuned for wide evidence (no-hard-caps
    contract; the reuse-mode 27→4 starvation incident was the same disease)."""
    import pathlib

    src = pathlib.Path(__file__).resolve().parents[5] / "api/db/services/dialog_service.py"
    text = src.read_text()
    call = text.split("pinned_prior_chunks = resolve_plan_prior_chunks(", 1)
    assert len(call) == 2, "pinned prior chunk resolution site missing"
    assert "max_chunks=max(1, int(dialog.top_n or 1))" in call[1][:300], (
        "pinned_prior_chunks must pass a top_n-derived max_chunks"
    )


def _carry_plan(*, carry: bool, pin: bool) -> FollowUpPlan:
    return FollowUpPlan(
        mode="continuation" if pin else "fresh",
        rewrite_query="more on that figure",
        skip_retrieval=False,
        pin_prior=pin,
        carry_prior_to_prompt=carry,
        hard_doc_ids=("d1",),
        soft_doc_ids=("d1",),
        must_include_chunk_ids=("ck-prior",),
        must_include_image_ids=(),
        artifact_refs=(),
        need_multimodal=False,
        reason="test carry/pin tags",
        fallback_intent="planner",
    )


@pytest.mark.p1
def test_carry_forward_tags_survive_the_deepcopy_merge():
    prior_state = {
        "selected_chunks": [
            {"chunk_id": "ck-prior", "doc_id": "d1", "content_with_weight": "prior figure body"},
        ]
    }
    current = [{"chunk_id": "ck-new", "doc_id": "d1", "content_with_weight": "fresh body"}]
    carried = carry_forward_prior_chunks(current, _carry_plan(carry=True, pin=False), prior_state)
    by_id = {chunk["chunk_id"]: chunk for chunk in carried}
    assert by_id["ck-prior"]["_carried"] is True
    assert "_pinned" not in by_id["ck-prior"]
    assert "_carried" not in by_id["ck-new"]
    assert "_carried" not in prior_state["selected_chunks"][0]


@pytest.mark.p1
def test_pin_prior_tags_survive_the_deepcopy_merge():
    prior_state = {
        "selected_chunks": [
            {"chunk_id": "ck-prior", "doc_id": "d1", "content_with_weight": "prior figure body"},
        ]
    }
    current = [{"chunk_id": "ck-new", "doc_id": "d1", "content_with_weight": "fresh body"}]
    pinned = carry_forward_prior_chunks(current, _carry_plan(carry=False, pin=True), prior_state)
    assert pinned[0]["chunk_id"] == "ck-prior"
    assert pinned[0]["_pinned"] is True
    assert "_pinned" not in prior_state["selected_chunks"][0]


@pytest.mark.p1
def test_carry_forward_call_site_uses_the_operator_evidence_budget():
    import pathlib

    src = pathlib.Path(__file__).resolve().parents[5] / "api/db/services/dialog_service.py"
    text = src.read_text()
    call = text.split("kbinfos[\"chunks\"] = carry_forward_prior_chunks(", 1)
    assert len(call) == 2, "carry_forward_prior_chunks call site missing"
    assert "max_chunks=max(1, int(dialog.top_n or 1))" in call[1][:350]
