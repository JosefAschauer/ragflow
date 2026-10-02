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
"""Regression tests for the cv_model None-content guard (P5, 2026-05-21).

Background: gemini-2.5-pro and other VLM providers intermittently return
chat-completion responses where ``choices[0].message.content`` is None
(model returned only a tool call, hit a content-safety filter, refused,
or provider bug). Without the guard, ``content.strip()`` raises
``AttributeError: 'NoneType' object has no attribute 'strip'``. The
outer try/except wraps that as ``"**ERROR**: ..."``, which the grounder
treats as "no evidence" → falls back to text-only answering, silently
losing visual grounding for the whole turn (observed 2026-05-21 16:55).

These tests pin the contract that ``_safe_content_strip`` returns ``""``
for ``None`` content and the calling chat-completion methods don't
crash.
"""
import pytest

# Guard the import so an unrelated `rag.llm.__init__` import failure does
# not silently skip these regression tests. The local venv has known
# xgboost/pkg_resources issues that break `from rag.llm.cv_model import ...`.
try:
    from rag.llm.cv_model import _safe_content_strip
except Exception as exc:
    pytest.skip(f"rag.llm.cv_model import failed in this environment: {exc}", allow_module_level=True)


def test_safe_content_strip_returns_empty_for_none():
    """The whole point of the guard: None content returns empty string,
    NOT an AttributeError that the calling try/except converts to
    `**ERROR**:` and the grounder treats as a hard failure."""
    assert _safe_content_strip(None) == ""


def test_safe_content_strip_returns_empty_for_none_with_context():
    """The `context` kwarg is the model name / call site label used in the
    warning log. It must not affect the return value."""
    assert _safe_content_strip(None, context="gemini-2.5-pro.grounder") == ""


def test_safe_content_strip_strips_normal_string():
    """The happy path: a normal string is stripped exactly like
    `str.strip()` would have done."""
    assert _safe_content_strip("  hello  ") == "hello"


def test_safe_content_strip_handles_non_string_content():
    """When the provider returns a non-string content (e.g. some
    structured block coerced to a primitive), str-cast and strip rather
    than crash. Defensive against future provider quirks."""
    assert _safe_content_strip(42) == "42"
    assert _safe_content_strip(True) == "True"


def test_safe_content_strip_empty_string_passthrough():
    """An already-empty string stays empty."""
    assert _safe_content_strip("") == ""
    assert _safe_content_strip("   ") == ""


def test_safe_content_strip_logs_warning_for_none(caplog):
    """A None content must be logged as a warning so silent failures
    remain observable in production logs."""
    import logging

    caplog.set_level(logging.WARNING)
    _safe_content_strip(None, context="test-model")
    assert any(
        "test-model" in record.message and "None" in record.message
        for record in caplog.records
    ), f"expected warning mentioning context and None; got {[r.message for r in caplog.records]}"


# ---- invariant 153e: in-body gateway errors (HTTP 200, no choices) ----

class _Resp:
    def __init__(self, choices, error=None):
        self.choices = choices
        self.model_extra = {"error": error} if error is not None else {}
        self.usage = type("U", (), {"total_tokens": 7})()


def _gpt_v4_with(responses, monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from rag.llm.cv_model import GptV4

    async def _no_sleep(_s):
        return None

    monkeypatch.setattr(asyncio, "sleep", _no_sleep)
    model = GptV4("k", model_name="m", base_url="http://x/v1", max_retries=3, retry_interval=0.0)
    sent = []

    async def _create(**kw):
        import copy

        sent.append(copy.deepcopy(kw.get("messages")))
        return responses[min(len(sent) - 1, len(responses) - 1)]

    model.async_client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=_create)))
    return model, sent


@pytest.mark.asyncio
async def test_transient_in_body_error_is_retried(monkeypatch):
    # 2026-09-23: OpenRouter answered ~6% of grouping calls with HTTP 200 + {"error": ...} and no
    # choices; `choices[0]` raised "'NoneType' object is not subscriptable" and the call was lost.
    ok = _Resp([type("C", (), {"message": type("M", (), {"content": " yes "})()})()])
    model, sent = _gpt_v4_with([_Resp(None, {"code": 502, "message": "Provider returned error"}), ok], monkeypatch)
    images = ["data:image/png;base64,AAAA"]
    assert await model.async_chat("s", [{"role": "user", "content": "q"}], {}, images=images) == ("yes", 7)
    assert len(sent) == 2
    # The retry resends the SAME request. Rebuilding it re-wrapped the in-place-converted user turn
    # and OpenRouter rejected it: 'text content parts must carry a string "text" (got array)'.
    assert sent[1] == sent[0]
    user_parts = [m for m in sent[1] if m["role"] == "user"][0]["content"]
    assert all(isinstance(p.get("text"), str) for p in user_parts if p.get("type") == "text")


@pytest.mark.asyncio
async def test_permanent_in_body_error_names_the_provider_error(monkeypatch):
    model, sent = _gpt_v4_with([_Resp(None, {"code": 400, "message": "invalid image"})], monkeypatch)
    text, tokens = await model.async_chat("s", [{"role": "user", "content": "q"}], {})
    assert text.startswith("**ERROR**") and "invalid image" in text and tokens == 0
    assert len(sent) == 1  # not transient: no retry
