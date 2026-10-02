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
"""Regression tests for the structured-output follow-up planner
(`gen_json_validated` + `FOLLOW_UP_PLAN_SCHEMA`).

## Why this exists

The carpal-tunnel follow-up regression (2026-05-20 logs) showed the planner
emitting `mode="fresh"` while its `reason` field articulated topic
continuation (e.g. "anchor the query with both concepts"). The downstream
gate at `dialog_service.py:977-991` only honors prior context for modes
`reuse`, `label_resolve`, `local_expand` — `fresh` falls through to
`gate_reason="no_prior_anchor"` and the follow-up's topic context is
dropped.

Root cause: `gen_json` parses whatever the LLM emits without semantic
validation. The LLM's free-form mode field can be any string, and only
`api/db/services/follow_up.py::_normalize_planner_result` discards it
after the fact — too late for the gate logic to recover the prior topic.

The fix in `gen_json_validated`:
1. Sends `response_format = {"type": "json_object"}` (widely-supported
   provider hint to force JSON output).
2. Validates the parsed result against a JSON Schema with `mode` as a
   strict enum.
3. On validation failure, retries with the specific error fed back so the
   LLM can self-correct.

These tests pin all three contracts.
"""

import pytest

# Local imports use the lightweight schema validators directly to avoid the
# heavy rag.prompts.generator __init__ chain (which pulls in models). The
# validator functions are pure Python with no external dependencies.
from rag.prompts.generator import (
    FOLLOW_UP_PLAN_SCHEMA,
    _matches_json_type,
    _validate_against_schema,
)


# ---------------------------------------------------------------------------
# Schema definition pinning
# ---------------------------------------------------------------------------


@pytest.mark.p2
def test_follow_up_plan_schema_mode_enum_matches_gate_logic():
    """The `mode` enum in FOLLOW_UP_PLAN_SCHEMA must match the set of modes
    the downstream gate logic in dialog_service.py recognizes. Adding a new
    mode here without wiring the gate breaks the contract."""
    mode_enum = FOLLOW_UP_PLAN_SCHEMA["properties"]["mode"]["enum"]
    # The five modes wired in dialog_service.py:977-991 (else branch = fresh).
    assert set(mode_enum) == {
        "fresh", "reuse", "local_expand", "label_resolve", "compare",
    }


@pytest.mark.p2
def test_follow_up_plan_schema_required_fields():
    """At minimum the planner must emit `mode` and `rewrite_query`. Other
    fields are optional (have sensible defaults in `_enrich_plan`)."""
    assert set(FOLLOW_UP_PLAN_SCHEMA["required"]) == {"mode", "rewrite_query"}


# ---------------------------------------------------------------------------
# _matches_json_type — minimal JSON Schema type validator
# ---------------------------------------------------------------------------


@pytest.mark.p2
def test_matches_json_type_handles_each_supported_type():
    """JSON Schema `type` field — we support string, boolean, number, integer,
    array, object, null (per FOLLOW_UP_PLAN_SCHEMA's needs)."""
    assert _matches_json_type("hello", "string")
    assert _matches_json_type(True, "boolean")
    assert _matches_json_type(1.5, "number")
    assert _matches_json_type(7, "integer")
    assert _matches_json_type([], "array")
    assert _matches_json_type({}, "object")
    assert _matches_json_type(None, "null")
    # Cross-type rejections
    assert not _matches_json_type("hello", "integer")
    assert not _matches_json_type(7, "string")
    assert not _matches_json_type(True, "integer")  # bools are NOT integers
    assert not _matches_json_type(None, "object")


@pytest.mark.p2
def test_matches_json_type_handles_union_types():
    """JSON Schema allows `type` to be a list (union). `prior_entity_ref` is
    declared as `["object", "null"]` so the planner can emit null when no
    prior entity ref is needed."""
    assert _matches_json_type({}, ["object", "null"])
    assert _matches_json_type(None, ["object", "null"])
    assert not _matches_json_type("string", ["object", "null"])


# ---------------------------------------------------------------------------
# _validate_against_schema — used by gen_json_validated post-parse
# ---------------------------------------------------------------------------


@pytest.mark.p2
def test_validate_rejects_non_dict():
    """Schema validation refuses anything that isn't a JSON object."""
    assert _validate_against_schema([], FOLLOW_UP_PLAN_SCHEMA) is not None
    assert _validate_against_schema("string", FOLLOW_UP_PLAN_SCHEMA) is not None
    assert _validate_against_schema(42, FOLLOW_UP_PLAN_SCHEMA) is not None
    assert _validate_against_schema(None, FOLLOW_UP_PLAN_SCHEMA) is not None


@pytest.mark.p2
def test_validate_rejects_missing_required_field():
    """`mode` is required."""
    incomplete = {"rewrite_query": "what herbs?"}
    err = _validate_against_schema(incomplete, FOLLOW_UP_PLAN_SCHEMA)
    assert err is not None
    assert "mode" in err and "required" in err.lower()


@pytest.mark.p2
def test_validate_rejects_invalid_mode_enum():
    """The canonical bug this fix targets: LLM emits an invalid `mode` value.
    The schema rejects it, and the retry feedback tells the LLM what valid
    values are."""
    bad_plan = {
        "mode": "fresh_with_continuation",  # not in enum
        "rewrite_query": "what herbs?",
    }
    err = _validate_against_schema(bad_plan, FOLLOW_UP_PLAN_SCHEMA)
    assert err is not None
    assert "mode" in err
    # The error message includes the allowed enum so the retry feedback to the
    # LLM is self-documenting.
    assert "fresh" in err and "local_expand" in err


@pytest.mark.p2
def test_validate_accepts_minimal_valid_plan():
    """Just `mode` + `rewrite_query` is enough. Other fields are optional."""
    plan = {"mode": "fresh", "rewrite_query": "what herbs?"}
    assert _validate_against_schema(plan, FOLLOW_UP_PLAN_SCHEMA) is None


@pytest.mark.p2
def test_validate_accepts_full_valid_plan():
    """Full plan with all optional fields populated."""
    plan = {
        "mode": "local_expand",
        "rewrite_query": "what herbs for carpal tunnel syndrome?",
        "skip_retrieval": False,
        "artifact_refs": [],
        "prior_entity_ref": {"label": "carpal tunnel syndrome", "kind": "condition"},
        "need_multimodal": True,
        "reason": "User asks for herbs in context of the existing carpal tunnel topic; anchor on both.",
    }
    assert _validate_against_schema(plan, FOLLOW_UP_PLAN_SCHEMA) is None


@pytest.mark.p2
def test_validate_rejects_wrong_type_on_optional_field():
    """If the LLM emits a field with the wrong type (e.g. `skip_retrieval`
    as a string instead of boolean), validation catches it. Belt-and-suspenders
    against models that don't fully respect the JSON-object hint."""
    plan = {
        "mode": "fresh",
        "rewrite_query": "what herbs?",
        "skip_retrieval": "no",  # should be boolean
    }
    err = _validate_against_schema(plan, FOLLOW_UP_PLAN_SCHEMA)
    assert err is not None
    assert "skip_retrieval" in err and "boolean" in err


@pytest.mark.p2
def test_validate_accepts_null_for_union_type():
    """`prior_entity_ref` is union[object, null]. Null is valid (no prior ref)."""
    plan = {
        "mode": "fresh",
        "rewrite_query": "what herbs?",
        "prior_entity_ref": None,
    }
    assert _validate_against_schema(plan, FOLLOW_UP_PLAN_SCHEMA) is None


# ---------------------------------------------------------------------------
# Integration: gen_json_validated retry-with-feedback
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_gen_json_validated_retries_on_invalid_mode_and_recovers(monkeypatch):
    """End-to-end: the LLM emits an invalid `mode` on attempt 1, the
    validation error is fed back, and attempt 2 emits a valid plan.
    Pins the retry-with-feedback contract."""
    from rag.prompts import generator as gen_module

    # Stub the cache so we don't touch Redis in tests.
    monkeypatch.setattr(
        "rag.graphrag.utils.get_llm_cache", lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        "rag.graphrag.utils.set_llm_cache", lambda *_args, **_kwargs: None,
    )

    class _StubChatMdl:
        llm_name = "stub"
        max_length = 4096

        def __init__(self):
            self.calls: list[tuple[str, list]] = []
            self.responses = [
                # First attempt: invalid mode value (the bug we're fixing)
                '{"mode": "fresh_with_continuation", "rewrite_query": "what herbs?"}',
                # Second attempt: valid plan after the retry feedback hint
                '{"mode": "local_expand", "rewrite_query": "what herbs?", "reason": "topic continuation"}',
            ]

        async def async_chat(self, system, history, gen_conf=None, **_kwargs):
            self.calls.append((system, history))
            return self.responses.pop(0)

    chat = _StubChatMdl()
    plan = await gen_module.gen_json_validated(
        "system",
        "user",
        chat,
        schema=gen_module.FOLLOW_UP_PLAN_SCHEMA,
        gen_conf={"temperature": 0.1},
        max_retry=3,
    )

    assert plan == {
        "mode": "local_expand",
        "rewrite_query": "what herbs?",
        "reason": "topic continuation",
    }
    assert len(chat.calls) == 2, "should have retried exactly once"
    # The retry user message must include the validation error so the LLM
    # can self-correct. Check that the second call's user content contains
    # the previous attempt's invalid output and an error mentioning `mode`.
    _, history = chat.calls[1]
    user_content = history[-1]["content"]
    assert "fresh_with_continuation" in user_content
    assert "mode" in user_content.lower()


@pytest.mark.asyncio
async def test_gen_json_validated_returns_none_on_retry_exhaustion(monkeypatch):
    """If every attempt fails validation, returns None — same contract as
    `gen_json`. Caller falls back to deterministic policy."""
    from rag.prompts import generator as gen_module

    monkeypatch.setattr("rag.graphrag.utils.get_llm_cache", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("rag.graphrag.utils.set_llm_cache", lambda *_args, **_kwargs: None)

    class _StubChatMdl:
        llm_name = "stub"
        max_length = 4096

        async def async_chat(self, *_args, **_kwargs):
            # Always emit an invalid mode
            return '{"mode": "invalid_mode_xyz", "rewrite_query": "?"}'

    plan = await gen_module.gen_json_validated(
        "system", "user", _StubChatMdl(),
        schema=gen_module.FOLLOW_UP_PLAN_SCHEMA, max_retry=2,
    )
    assert plan is None


@pytest.mark.asyncio
async def test_gen_json_validated_sets_response_format_hint(monkeypatch):
    """Provider hint: `response_format = {"type": "json_object"}` is added
    to gen_conf so OpenAI-compatible providers know to emit JSON.
    Doesn't override if the caller already set it (e.g. for OpenAI's strict
    json_schema mode in a future enhancement)."""
    from rag.prompts import generator as gen_module

    monkeypatch.setattr("rag.graphrag.utils.get_llm_cache", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("rag.graphrag.utils.set_llm_cache", lambda *_args, **_kwargs: None)

    captured_gen_conf: list[dict] = []

    class _StubChatMdl:
        llm_name = "stub"
        max_length = 4096

        async def async_chat(self, _system, _history, gen_conf=None, **_kwargs):
            captured_gen_conf.append(dict(gen_conf or {}))
            return '{"mode": "fresh", "rewrite_query": "ok"}'

    # No response_format passed by caller → helper adds the json_object hint.
    await gen_module.gen_json_validated(
        "system", "user", _StubChatMdl(),
        schema=gen_module.FOLLOW_UP_PLAN_SCHEMA, gen_conf={"temperature": 0.1},
    )
    assert captured_gen_conf[0].get("response_format") == {"type": "json_object"}

    # Caller-provided response_format is preserved (setdefault, not assignment).
    captured_gen_conf.clear()
    custom = {"type": "json_schema", "json_schema": {"name": "x", "schema": {}}}
    await gen_module.gen_json_validated(
        "system", "user", _StubChatMdl(),
        schema=gen_module.FOLLOW_UP_PLAN_SCHEMA,
        gen_conf={"temperature": 0.1, "response_format": custom},
    )
    assert captured_gen_conf[0].get("response_format") == custom
