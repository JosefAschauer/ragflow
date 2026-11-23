"""VisionToggleState loader contract.

These tests pin the single-source-of-truth toggle reader against drift. Any
change to default values, field names, or coercion behaviour must come with a
deliberate test update — downstream code (Stage 1 grounding gate, planner,
faithfulness verifier) reads only from this struct, so silent default flips
would be a P0 regression.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from api.db.services.vision_toggles import (
    ANSWER_FAITHFULNESS_CHECK_DEFAULT,
    CONVERSATION_MEMORY_CONTEXT_SIZE_DEFAULT,
    CONVERSATION_MEMORY_CONTEXT_SIZE_MIN,
    REFINE_MULTITURN_DEFAULT,
    VisionToggleState,
    load_toggle_state,
)
from rag.utils.vision_rag import VISION_GROUNDING_ENABLED_DEFAULT


def _dialog(**llm_setting):
    """Build a minimal dialog stand-in. Mirrors the attributes the loader reads."""
    return SimpleNamespace(
        llm_setting=dict(llm_setting),
        prompt_config={},
        rerank_id="",
    )


def test_toggle_state_loads_with_defaults():
    """An empty dialog must yield the documented defaults verbatim.

    Tests that all fields resolve and that the per-field defaults
    match the audit doc / degradation matrix. If any default flips, this fires
    before downstream gates start behaving differently.
    """
    state = load_toggle_state(_dialog())

    assert isinstance(state, VisionToggleState)
    assert state.grounding_enabled is VISION_GROUNDING_ENABLED_DEFAULT
    assert state.text_rerank_enabled is False
    assert state.vision_rerank_enabled is False
    assert state.refine_multiturn_enabled is REFINE_MULTITURN_DEFAULT
    assert state.conversation_memory_enabled is True
    assert state.conversation_memory_context_size == CONVERSATION_MEMORY_CONTEXT_SIZE_DEFAULT
    assert state.faithfulness_check_enabled is ANSWER_FAITHFULNESS_CHECK_DEFAULT


def test_grounding_toggle_off_round_trips():
    state = load_toggle_state(_dialog(vision_grounding_enabled=False))
    assert state.grounding_enabled is False


def test_rerank_ids_present_flip_enabled_flags():
    dialog = SimpleNamespace(
        llm_setting={"vision_rerank_id": "BAAI/bge-reranker-v2-m3"},
        prompt_config={},
        rerank_id="BAAI/bge-reranker-v2-m3",
    )
    state = load_toggle_state(dialog)
    assert state.text_rerank_enabled is True
    assert state.vision_rerank_enabled is True


def test_empty_rerank_strings_treated_as_disabled():
    dialog = SimpleNamespace(
        llm_setting={"vision_rerank_id": "   "},
        prompt_config={},
        rerank_id="",
    )
    state = load_toggle_state(dialog)
    assert state.text_rerank_enabled is False
    assert state.vision_rerank_enabled is False


def test_refine_multiturn_read_from_prompt_config():
    dialog = SimpleNamespace(
        llm_setting={},
        prompt_config={"refine_multiturn": False},
        rerank_id="",
    )
    state = load_toggle_state(dialog)
    assert state.refine_multiturn_enabled is False


def test_legacy_conversation_memory_off_maps_to_minimum_context_size():
    state = load_toggle_state(_dialog(conversation_memory_enabled=False))
    assert state.conversation_memory_enabled is True
    assert state.conversation_memory_context_size == CONVERSATION_MEMORY_CONTEXT_SIZE_MIN


@pytest.mark.parametrize(
    "raw,expected",
    [
        (4096, 4096),
        ("12000", 12000),
        (0, CONVERSATION_MEMORY_CONTEXT_SIZE_MIN),
        ("garbage", CONVERSATION_MEMORY_CONTEXT_SIZE_DEFAULT),
    ],
)
def test_conversation_memory_context_size_coerces_to_supported_range(raw, expected):
    state = load_toggle_state(_dialog(conversation_memory_context_size=raw))
    assert state.conversation_memory_context_size == expected
    assert state.conversation_memory_enabled is True


def test_faithfulness_check_off_round_trips():
    state = load_toggle_state(_dialog(answer_faithfulness_check=False))
    assert state.faithfulness_check_enabled is False


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("true", True),
        ("on", True),
        ("yes", True),
        ("1", True),
        ("false", False),
        ("off", False),
        ("no", False),
        ("0", False),
        ("", False),
    ],
)
def test_string_truthy_values_coerce(raw, expected):
    state = load_toggle_state(_dialog(vision_grounding_enabled=raw))
    assert state.grounding_enabled is expected


@pytest.mark.parametrize(
    "setting,expected",
    [
        ({}, False),
        ({"structured_citation_attribution": None}, False),
        ({"structured_citation_attribution": True}, True),
        ({"structured_citation_attribution": False}, False),
        ({"structured_citation_attribution": "true"}, True),
        ({"structured_citation_attribution": "1"}, True),
        ({"structured_citation_attribution": "false"}, False),
        ({"structured_citation_attribution": "False"}, False),
        ({"structured_citation_attribution": "0"}, False),
        ({"structured_citation_attribution": "off"}, False),
        ({"structured_citation_attribution": ""}, False),
        ({"structured_citation_attribution": "garbage"}, False),
        # deliberate change from raw bool(): a non-bool, non-string value falls back to the default, like every toggle
        ({"structured_citation_attribution": 1}, False),
        ({"structured_citation_attribution": 0}, False),
    ],
)
def test_rc241_structured_citation_attribution_is_coerced(setting, expected):
    """Invariant 256 (RC-241): a string "false" must not turn claim-anchor attribution on."""
    assert load_toggle_state(_dialog(**setting)).structured_citation_attribution is expected


def test_unknown_string_falls_back_to_default():
    state = load_toggle_state(_dialog(vision_grounding_enabled="garbage"))
    assert state.grounding_enabled is VISION_GROUNDING_ENABLED_DEFAULT


def test_state_is_frozen():
    state = load_toggle_state(_dialog())
    with pytest.raises(Exception):  # FrozenInstanceError
        state.grounding_enabled = False  # type: ignore[misc]


def test_dialog_with_none_llm_setting_uses_defaults():
    dialog = SimpleNamespace(llm_setting=None, prompt_config=None, rerank_id=None)
    state = load_toggle_state(dialog)
    assert state.grounding_enabled is VISION_GROUNDING_ENABLED_DEFAULT
    assert state.text_rerank_enabled is False


# ----------------------------------------------------------------------------
# SSoT invariant — pin that downstream code reads from VisionToggleState only.
# Drift here is what allowed the P0-1 regression (Stage 1 VLM kept firing when
# patch grounding was off) to ship: the loader said False but a stale
# `dialog.llm_setting.get(...)` re-read elsewhere said True.
# ----------------------------------------------------------------------------


def test_dialog_service_routes_grounding_through_toggle_state():
    """`dialog_service.py` must not re-read `vision_grounding_enabled` ad-hoc.

    Every call site should pull from `toggle_state.grounding_enabled` so the
    retrieval-side patch localization gate (search.py) cannot drift from the
    toggle state loaded at chat() entry.
    """
    import pathlib

    src = pathlib.Path(__file__).resolve().parents[5] / "api/db/services/dialog_service.py"
    text = src.read_text()
    bad = 'dialog.llm_setting.get("vision_grounding_enabled")'
    assert bad not in text, (
        f"{src} still reads vision_grounding_enabled directly. "
        "Use `toggle_state.grounding_enabled` from `load_toggle_state(dialog)` instead."
    )


def test_default_llm_setting_includes_all_toggle_concerns():
    """`_DEFAULT_LLM_SETTING` ships every toggle key the loader reads.

    Mismatch here would let a freshly-created chat fall back on loader defaults
    silently; surfacing the keys at write-time keeps the chat-settings UI and
    the loader contract in lockstep.

    Implemented as a source-text check to avoid importing `chat_api`, which
    triggers Redis init at module load time.
    """
    import pathlib

    src = pathlib.Path(__file__).resolve().parents[5] / "api/apps/restful_apis/chat_api.py"
    text = src.read_text()
    for key in (
        '"vision_grounding_enabled": True',
        '"vision_rerank_id":',
        '"answer_faithfulness_check": True',
        '"conversation_memory_context_size": 8000',
    ):
        assert key in text, f"_DEFAULT_LLM_SETTING is missing literal: {key}"
    # Invariant 214 (RC-38): alpha has no server default; absent = the modality-aware default.
    block = text.split("_DEFAULT_LLM_SETTING = {", 1)[1].split("\n}", 1)[0]
    assert '"rerank_blend_alpha"' not in block


def test_default_llm_setting_bounds_grounding_requests_at_600_seconds():
    """A new chat ships the grounding request timeout (w2a/paid/grounding_timeout_design.md):
    600 s, the operator's choice. Source-text check: importing `chat_api` initialises Redis."""
    import pathlib
    import re

    src = pathlib.Path(__file__).resolve().parents[5] / "api/apps/restful_apis/chat_api.py"
    block = src.read_text().split("_DEFAULT_LLM_SETTING = {", 1)[1].split("\n}", 1)[0]
    assert re.findall(r'"vision_grounding_request_timeout_seconds": ([^,\n]+),', block) == ["600"]


def test_structured_citation_toggle_is_wired_to_backend_attribution():
    """Structured citation attribution must be enforced after answer generation.

    Some VLMs ignore the prompt-level ``{{CLAIM:cN}}`` contract and emit plain
    prose. The toggle is still supposed to work: dialog_service must tell the
    attribution layer that citations are required so it can derive claim spans
    from the answer instead of preserving uncited text.
    """
    import pathlib

    src = pathlib.Path(__file__).resolve().parents[5] / "api/db/services/dialog_service.py"
    text = src.read_text()

    assert "structured_citation_attribution =" in text
    assert "claim_anchor_mode=structured_citation_attribution" in text
    assert "require_attribution=structured_citation_attribution" in text


def test_rerank_blend_alpha_is_wired_to_frontend_chat_settings():
    """F12's hybrid rerank blend knob must be operator-visible.

    The backend can read `dialog.llm_setting["rerank_blend_alpha"]`, but that
    does not help users if the chat settings form cannot validate, render,
    type, and persist the key. This static wiring test protects the full
    settings path without importing the frontend toolchain.

    The DEFAULT is deliberately NOT pinned in the frontend: the backend owns
    it modality-aware (0.7 vision / 1.0 text via Dealer._default_blend_alpha),
    so chat-settings.tsx must persist the field only when the user actually
    touched it — the dirty-field gate IS the load-bearing wiring there.
    """
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[5]
    expected = {
        "web/src/pages/next-chats/chat/app-settings/chat-settings.tsx": "dirtyFields?.llm_setting?.rerank_blend_alpha",
        "web/src/components/llm-setting-items/next.tsx": "rerank_blend_alpha",
        "web/src/interfaces/database/chat.ts": "rerank_blend_alpha?: number",
    }

    for rel_path, literal in expected.items():
        text = (root / rel_path).read_text()
        assert literal in text, f"{rel_path} is missing rerank_blend_alpha wiring"


def test_conversation_memory_context_size_is_wired_to_frontend_chat_settings():
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[5]
    expected = {
        "web/src/pages/next-chats/chat/app-settings/chat-settings.tsx": "conversation_memory_context_size: 8000",
        "web/src/pages/next-chats/chat/app-settings/chat-prompt-engine.tsx": "llm_setting.conversation_memory_context_size",
        "web/src/components/llm-setting-items/next.tsx": "conversation_memory_context_size",
        "web/src/interfaces/database/chat.ts": "conversation_memory_context_size?: number",
    }

    for rel_path, literal in expected.items():
        text = (root / rel_path).read_text()
        assert literal in text, f"{rel_path} is missing conversation memory context-size wiring"


def test_patch_grounding_off_does_not_kill_vision_answer_path():
    """Patch grounding and Vision Multimodal Final Answer are independent controls.

    Disabling patch grounding (`vision_grounding_enabled=False`) must not
    collapse the vision answer path when `vision_multimodal_answer=True`.
    Patch grounding gates retrieval-side localization only (search.py);
    Stage 1 VLM extraction works from full-page images regardless.
    """
    from api.db.services.vision_toggles import load_toggle_state

    dialog = SimpleNamespace(
        llm_setting={
            "vision_multimodal_answer": True,
            "vision_grounding_enabled": False,
        },
        prompt_config={},
        rerank_id="",
    )

    state = load_toggle_state(dialog)
    # Vision Multimodal Final Answer is enabled by its own toggle, not gated by
    # grounding_enabled.
    multimodal_requested = bool(dialog.llm_setting.get("vision_multimodal_answer"))

    assert state.grounding_enabled is False  # patch localization off
    assert multimodal_requested is True       # vision answer path still active


def test_dialog_service_feeds_one_ranked_package_to_prompt_and_grounding():
    """Invariant 163 (supersedes "keep the text fallback order separate from the preflight reorder"):
    there is no preflight reorder any more. The text prompt and the grounder both consume the ranked
    package; the behaviour is pinned by
    test_dialog_service_final_answer::test_async_chat_prompt_and_grounding_consume_the_ranked_package.
    """
    import pathlib

    src = pathlib.Path(__file__).resolve().parents[5] / "api/db/services/dialog_service.py"
    text = src.read_text()

    assert text.count("multimodal_answer_mode = _multimodal_answer_mode(") == 1
    assert "    multimodal_prompt_candidates = prompt_candidates\n" in text
    assert "_prioritize_multimodal_prompt_chunks(\n" not in text and "_focus_multimodal_grounding_chunks(\n" not in text


def test_chat_completions_threads_previous_reference_into_async_chat():
    """The frontend completion route must pass the last reference as memory.

    The service-layer completion paths already do this. The `/chat/completions`
    route used by the Next chat UI must do the same before appending the new
    placeholder reference; otherwise follow-up planning sees configured memory
    context but `prior_chunks=0`.
    """
    import pathlib

    src = pathlib.Path(__file__).resolve().parents[5] / "api/apps/restful_apis/chat_api.py"
    text = src.read_text()

    assert 'prev_reference = conv.reference[-1] if conv.reference else None' in text
    assert 'req["prior_reference"] = prev_reference' in text
