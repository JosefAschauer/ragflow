"""RC-210 + RC-212 (invariant 243): a stream attempt is retried only while the call has sent no visible output.

design_RC210_212.md v2. Pins cover the matrix writer (W1 Base stream, W2 Base tools stream, W3 LiteLLM stream, W4
LiteLLM tools stream) x failure point x error class. Each pin asserts the request count, the exact visible sequence (no
duplicate), the envelope class and, for the tool streams, the tool call count.

Not pinned:
- W4: a flushed sanitizer tail followed by a failure. A later request needs a tool round, which commits on its own.
- A consumer closing or cancelling the stream: that path is unchanged, and GeneratorExit/CancelledError bypass
  `except Exception`.

The Base pins run the real AsyncOpenAI client over an httpx MockTransport serving SSE, so the stream, its in-body
errors and its mid-body transport errors are the SDK's own. The LiteLLM pins replace ``litellm.acompletion``.
"""

import json
from types import SimpleNamespace

import httpx
import litellm
import openai
import pytest
from openai import AsyncOpenAI

from rag.llm import SupportedLiteLLMProvider, chat_model
from rag.llm.chat_model import ERROR_PREFIX, LENGTH_NOTIFICATION_EN, Base, LiteLLMBase, LLMErrorCode, OpenAI_APIChat

pytestmark = pytest.mark.p1

HISTORY = [{"role": "user", "content": "question"}]
TOOLS = [{"type": "function", "function": {"name": "lookup", "parameters": {"type": "object", "properties": {}}}}]


def _texts(items):
    return [item for item in items if isinstance(item, str) and item]


def _assert_envelope(text, code):
    assert text.startswith(f"{ERROR_PREFIX}: {code} - "), text


class _Session:
    def __init__(self):
        self.calls = 0

    async def tool_call_async(self, name, args):
        self.calls += 1
        return "tool result"


# ---- Base (W1, W2): SSE over the real SDK client ---------------------------------------------------------------

def _chunk(content=None, finish=None, reasoning=None, tool=False):
    delta = {}
    if content is not None:
        delta["content"] = content
    if reasoning is not None:
        delta["reasoning_content"] = reasoning
    if tool:
        delta["tool_calls"] = [{"index": 0, "id": "t1", "type": "function",
                                "function": {"name": "lookup", "arguments": "{}"}}]
    choice = {"index": 0, "delta": delta, "finish_reason": finish}
    return {"id": "c", "object": "chat.completion.chunk", "created": 0, "model": "m", "choices": [choice]}


class _Body(httpx.AsyncByteStream):
    """Sends the scripted SSE items, then either ends the stream or fails mid-body with ``error``."""

    def __init__(self, items, error):
        self.items, self.error = items, error

    async def __aiter__(self):
        for item in self.items:
            yield f"data: {json.dumps(item)}\n\n".encode()
        if self.error is not None:
            raise self.error
        yield b"data: [DONE]\n\n"

    async def aclose(self):
        return None


class _Provider:
    """One scripted reply per request: ``(items, error)``; ``error`` None ends the stream normally."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = 0

    def handler(self, request):
        self.requests += 1
        items, error = self.replies.pop(0)
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=_Body(items, error))


def _base(provider, *, max_retries=1, tools=False, max_rounds=2):
    model = OpenAI_APIChat("k", "m", "https://example.test/v1", max_retries=max_retries, retry_interval=0)
    model.async_client = AsyncOpenAI(api_key="k", base_url="https://example.test/v1", max_retries=0,
                                     http_client=httpx.AsyncClient(transport=httpx.MockTransport(provider.handler)))
    session = _Session()
    if tools:
        model.bind_tools(session, TOOLS)
        model.max_rounds = max_rounds
    return model, session


async def _w1(model):
    return [item async for item in model.async_chat_streamly("", list(HISTORY), {})]


async def _w2(model):
    return [item async for item in model.async_chat_streamly_with_tools("", list(HISTORY), {})]


DONE = ([_chunk("clean answer", "stop")], None)


@pytest.mark.parametrize("error", [httpx.ReadError(""), httpx.ReadTimeout("")])
async def test_w1_transport_error_before_output_is_retried(error):
    provider = _Provider(([], error), DONE)
    out = await _w1(_base(provider)[0])
    assert _texts(out) == ["clean answer"] and provider.requests == 2


async def test_w1_empty_deltas_then_error_is_retried():
    provider = _Provider(([_chunk(""), _chunk("")], httpx.ReadError("")), DONE)
    out = await _w1(_base(provider)[0])
    assert _texts(out) == ["clean answer"] and provider.requests == 2


async def test_w1_error_after_text_is_not_retried():
    provider = _Provider(([_chunk("partial ")], httpx.ReadError("")), DONE)
    out = _texts(await _w1(_base(provider)[0]))
    assert out[0] == "partial " and len(out) == 2 and provider.requests == 1
    _assert_envelope(out[1], LLMErrorCode.ERROR_CONNECTION)


async def test_w1_error_after_reasoning_only_is_not_retried():
    provider = _Provider(([_chunk("", reasoning="thinking")], httpx.ReadTimeout("")), DONE)
    out = _texts(await _w1(_base(provider)[0]))
    assert out[:2] == ["<think>", "thinking"] and provider.requests == 1
    _assert_envelope(out[-1], LLMErrorCode.ERROR_TIMEOUT)


async def test_w1_error_after_length_notice_is_not_retried():
    provider = _Provider(([_chunk("", "length")], httpx.ReadError("")), DONE)
    out = _texts(await _w1(_base(provider)[0]))
    assert out[0] == LENGTH_NOTIFICATION_EN and provider.requests == 1
    _assert_envelope(out[-1], LLMErrorCode.ERROR_CONNECTION)


async def test_w1_failure_after_output_on_last_attempt_keeps_real_class():
    provider = _Provider(([], httpx.ReadError("")), ([_chunk("partial ")], httpx.ReadTimeout("")))
    out = _texts(await _w1(_base(provider, max_retries=1)[0]))
    assert out[0] == "partial " and len(out) == 2 and provider.requests == 2
    _assert_envelope(out[1], LLMErrorCode.ERROR_TIMEOUT)  # not MAX_RETRIES: nothing after the output was retried


async def test_w1_non_retryable_before_output_ends_as_today():
    provider = _Provider(([{"error": {"code": 400, "message": "bad"}}], None), DONE)
    out = _texts(await _w1(_base(provider)[0]))
    assert len(out) == 1 and provider.requests == 1
    _assert_envelope(out[0], LLMErrorCode.ERROR_INVALID_REQUEST)


def test_sdk_transport_types_are_classified_by_type():
    request = httpx.Request("POST", "https://example.test/v1/chat/completions")
    model = OpenAI_APIChat("k", "m", "https://example.test/v1")
    # A message carrying other classes' words must not decide: the type does.
    assert model._classify_error(openai.APIConnectionError(message="401 invalid key", request=request)) == LLMErrorCode.ERROR_CONNECTION
    assert model._classify_error(openai.APITimeoutError(request=request)) == LLMErrorCode.ERROR_TIMEOUT
    assert Base._classify_error(model, RuntimeError("")) == LLMErrorCode.ERROR_GENERIC


async def test_w2_transport_error_before_output_is_retried():
    provider = _Provider(([], httpx.ReadTimeout("")), DONE)
    model, session = _base(provider, tools=True)
    out = await _w2(model)
    assert _texts(out) == ["clean answer"] and provider.requests == 2 and session.calls == 0


async def test_w2_in_body_408_is_classified_and_retried():
    provider = _Provider(([{"error": {"code": 408, "message": "busy"}}], None), DONE)
    model, _ = _base(provider, tools=True)
    out = await _w2(model)
    assert _texts(out) == ["clean answer"] and provider.requests == 2


async def test_w2_error_after_a_tool_ran_is_not_retried():
    provider = _Provider(([_chunk(tool=True), _chunk(None, "tool_calls")], None), ([], httpx.ReadError("")), DONE)
    model, session = _base(provider, tools=True)
    out = _texts(await _w2(model))
    assert session.calls == 1 and provider.requests == 2
    assert out[:3] == ["<think>", "Running the lookup tool...", "</think>"]
    _assert_envelope(out[-1], LLMErrorCode.ERROR_CONNECTION)


async def test_w2_reasoning_only_round_makes_a_later_failure_terminal():
    provider = _Provider(([_chunk("", reasoning="thinking"), _chunk("", "stop")], None), ([], httpx.ReadError("")), DONE)
    model, session = _base(provider, tools=True)
    out = _texts(await _w2(model))
    assert out[:2] == ["<think>", "thinking"] and provider.requests == 2 and session.calls == 0
    _assert_envelope(out[-1], LLMErrorCode.ERROR_CONNECTION)


async def test_w2_fallback_error_before_output_is_retried():
    empty_round = ([_chunk("", "stop")], None)
    provider = _Provider(empty_round, ([], httpx.ReadError("")), empty_round, ([_chunk("fallback answer", "stop")], None))
    model, _ = _base(provider, tools=True, max_rounds=0)
    out = await _w2(model)
    assert _texts(out) == ["fallback answer"] and provider.requests == 4


async def test_w2_fallback_error_after_output_is_not_retried():
    empty_round = ([_chunk("", "stop")], None)
    provider = _Provider(empty_round, ([_chunk("fallback ")], httpx.ReadError("")), empty_round, DONE)
    model, _ = _base(provider, tools=True, max_rounds=0)
    out = _texts(await _w2(model))
    assert out[0] == "fallback " and len(out) == 2 and provider.requests == 2
    _assert_envelope(out[1], LLMErrorCode.ERROR_CONNECTION)


# ---- LiteLLM (W3, W4): scripted acompletion ---------------------------------------------------------------------

def _lchunk(content="", reasoning=None, finish=None, tool=False):
    tool_calls = None
    if tool:
        tool_calls = [SimpleNamespace(index=0, id="t1", type="function",
                                      function=SimpleNamespace(name="lookup", arguments="{}"))]
    delta = SimpleNamespace(content=content, reasoning_content=reasoning, reasoning=None, tool_calls=tool_calls)
    return SimpleNamespace(choices=[SimpleNamespace(delta=delta, finish_reason=finish)], usage=None)


def _connection_error():
    return litellm.APIConnectionError(message="peer reset", llm_provider="openai", model="m")


class _Script:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = 0

    async def acompletion(self, **_kwargs):
        self.requests += 1
        items, error = self.replies.pop(0)

        async def _iterate():
            for item in items:
                yield item
            if error is not None:
                raise error

        return _iterate()


def _litellm(monkeypatch, script, *, max_retries=1, provider=SupportedLiteLLMProvider.OpenAI, max_rounds=2):
    monkeypatch.setattr(chat_model.litellm, "acompletion", script.acompletion)
    model = LiteLLMBase.__new__(LiteLLMBase)
    model.model_name, model.provider = "m", provider
    model.api_key, model.base_url = "k", "https://example.test/v1"
    model.max_retries, model.base_delay, model.max_rounds, model.timeout = max_retries, 0, max_rounds, 1
    model.tools, model.toolcall_session = TOOLS, _Session()
    model.last_usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    return model


async def _w3(model):
    return [item async for item in model.async_chat_streamly("", list(HISTORY), {})]


async def _w4(model):
    return [item async for item in model.async_chat_streamly_with_tools("", list(HISTORY), {})]


LDONE = ([_lchunk("", reasoning="why"), _lchunk("clean answer", finish="stop")], None)


async def test_w3_error_before_output_is_retried_and_starts_clean(monkeypatch):
    script = _Script(([], _connection_error()), LDONE)
    out = await _w3(_litellm(monkeypatch, script))
    assert _texts(out) == ["<think>", "why", "</think>", "clean answer"] and script.requests == 2


async def test_w3_empty_deltas_then_error_is_retried(monkeypatch):
    script = _Script(([_lchunk(""), _lchunk("")], _connection_error()), LDONE)
    out = await _w3(_litellm(monkeypatch, script))
    assert _texts(out) == ["<think>", "why", "</think>", "clean answer"] and script.requests == 2


async def test_w3_error_after_text_is_not_retried(monkeypatch):
    script = _Script(([_lchunk("partial ")], _connection_error()), LDONE)
    out = _texts(await _w3(_litellm(monkeypatch, script)))
    assert out[0] == "partial " and len(out) == 2 and script.requests == 1
    _assert_envelope(out[1], LLMErrorCode.ERROR_CONNECTION)


async def test_w3_error_after_reasoning_only_is_not_retried(monkeypatch):
    script = _Script(([_lchunk("", reasoning="thinking")], _connection_error()), LDONE)
    out = _texts(await _w3(_litellm(monkeypatch, script)))
    assert out[:2] == ["<think>", "thinking"] and len(out) == 3 and script.requests == 1
    _assert_envelope(out[-1], LLMErrorCode.ERROR_CONNECTION)


async def test_w3_failure_after_output_on_last_attempt_keeps_real_class(monkeypatch):
    script = _Script(([], _connection_error()), ([_lchunk("partial ")], _connection_error()))
    out = _texts(await _w3(_litellm(monkeypatch, script, max_retries=1)))
    assert out[0] == "partial " and len(out) == 2 and script.requests == 2
    _assert_envelope(out[1], LLMErrorCode.ERROR_CONNECTION)


async def test_w3_non_retryable_before_output_ends_as_today(monkeypatch):
    script = _Script(([], ValueError("invalid parameter")), LDONE)
    out = _texts(await _w3(_litellm(monkeypatch, script)))
    assert len(out) == 1 and script.requests == 1
    _assert_envelope(out[0], LLMErrorCode.ERROR_INVALID_REQUEST)


async def test_w4_error_after_a_tool_ran_is_not_retried(monkeypatch):
    script = _Script(([_lchunk(tool=True), _lchunk(finish="tool_calls")], None), ([], _connection_error()), LDONE)
    model = _litellm(monkeypatch, script)
    out = _texts(await _w4(model))
    assert model.toolcall_session.calls == 1 and script.requests == 2
    assert out[:3] == ["<think>", "Running the lookup tool...", "</think>"]
    _assert_envelope(out[-1], LLMErrorCode.ERROR_CONNECTION)


async def test_w4_sanitizer_held_content_then_error_is_retried(monkeypatch):
    """MiniMax: the sanitizer holds back a trailing letter run, so nothing visible reached the caller yet."""
    script = _Script(([_lchunk("held")], _connection_error()), ([_lchunk("clean answer.", finish="stop")], None))
    model = _litellm(monkeypatch, script, provider=SupportedLiteLLMProvider.MiniMax)
    out = await _w4(model)
    assert "".join(_texts(out)) == "clean answer." and script.requests == 2


async def test_w4_reasoning_only_round_makes_a_later_failure_terminal(monkeypatch):
    script = _Script(([_lchunk("", reasoning="thinking"), _lchunk(finish="stop")], None), ([], _connection_error()), LDONE)
    model = _litellm(monkeypatch, script)
    out = _texts(await _w4(model))
    assert out[:2] == ["<think>", "thinking"] and script.requests == 2 and model.toolcall_session.calls == 0
    _assert_envelope(out[-1], LLMErrorCode.ERROR_CONNECTION)


async def test_w4_fallback_error_before_output_is_retried(monkeypatch):
    empty_round = ([_lchunk("", finish="stop")], None)
    script = _Script(empty_round, ([], _connection_error()), empty_round, ([_lchunk("fallback answer")], None))
    model = _litellm(monkeypatch, script, max_rounds=0)
    out = await _w4(model)
    assert _texts(out) == ["fallback answer"] and script.requests == 4


async def test_w1_give_up_envelope_is_a_transient_outage_for_graphrag():
    """Reader C11: GraphRAG classifies the envelope by its code; a drop after output must stay an outage, not GENERIC."""
    from rag.graphrag.general.extractor import is_transient_provider_error

    provider = _Provider(([_chunk("partial ")], httpx.ReadTimeout("")), DONE)
    out = _texts(await _w1(_base(provider)[0]))
    assert is_transient_provider_error("".join(out))


async def test_w3_give_up_envelope_is_a_transient_outage_for_graphrag(monkeypatch):
    from rag.graphrag.general.extractor import is_transient_provider_error

    script = _Script(([_lchunk("partial ")], _connection_error()), LDONE)
    out = _texts(await _w3(_litellm(monkeypatch, script)))
    assert is_transient_provider_error("".join(out))


async def test_w4_fallback_error_after_output_is_not_retried(monkeypatch):
    empty_round = ([_lchunk("", finish="stop")], None)
    script = _Script(empty_round, ([_lchunk("fallback ")], _connection_error()), empty_round, LDONE)
    model = _litellm(monkeypatch, script, max_rounds=0)
    out = _texts(await _w4(model))
    assert out[0] == "fallback " and len(out) == 2 and script.requests == 2
    _assert_envelope(out[1], LLMErrorCode.ERROR_CONNECTION)
