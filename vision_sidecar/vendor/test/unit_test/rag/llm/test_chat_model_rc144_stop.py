"""RC-144 (invariant 242): the runaway-repetition stop inside a model attempt (design_RC144.md U2-U4, r2 R1-R7).

Runs the real AsyncOpenAI client over an httpx MockTransport serving SSE, so the stream, its in-body errors and its
close are the SDK's own.
"""

import asyncio
import json

import httpx
import pytest
from openai import AsyncOpenAI

from api.db.services.llm_service import LLMBundle
from common.llm_call_kind import TurnTrace, turn_trace
from common.text_repetition import trim_runaway
from rag.llm import chat_model
from rag.llm.chat_model import (
    LENGTH_NOTIFICATION_EN,
    Base,
    LiteLLMBase,
    OpenAI_APIChat,
    ProviderReplyError,
    stop_on_repetition_supported,
)

pytestmark = pytest.mark.p1

PREFIX = "The sources name these items for the question asked, in the order given by the evidence:\n"
GROUP = "- First item with its use and dosage [ID:3]; second item and its source [ID:4]; "
LOOP = PREFIX + GROUP * 30
HISTORY = [{"role": "user", "content": "List the items the evidence names."}]


def _chunk(content=None, finish=None):
    choice = {"index": 0, "delta": {"content": content} if content is not None else {}, "finish_reason": finish}
    return {"id": "c", "object": "chat.completion.chunk", "created": 0, "model": "m", "choices": [choice]}


def _usage_chunk(prompt=11, completion=7):
    return {"id": "c", "object": "chat.completion.chunk", "created": 0, "model": "m", "choices": [],
            "usage": {"prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": prompt + completion}}


def _pieces(text, size=17):
    return [text[i:i + size] for i in range(0, len(text), size)]


class _Stream(httpx.AsyncByteStream):
    def __init__(self, events, parts, *, close_error=False, stall_after=None):
        self.events, self.parts, self.close_error, self.stall_after = events, parts, close_error, stall_after
        self.sent = 0

    async def __aiter__(self):
        for i, part in enumerate(self.parts):
            if self.stall_after is not None and i == self.stall_after:
                await asyncio.Event().wait()
            self.sent += 1
            yield part.encode()

    async def aclose(self):
        self.events.append("closed")
        if self.close_error:
            raise RuntimeError("close failed")


class _Provider:
    """Serves one scripted SSE reply per request; records request bodies and stream events."""

    def __init__(self, *replies, close_error=False, stall_after=None, status=200):
        self.replies = list(replies)
        self.bodies, self.events, self.streams = [], [], []
        self.close_error, self.stall_after, self.status = close_error, stall_after, status

    def handler(self, request):
        self.bodies.append(json.loads(request.content))
        reply = self.replies.pop(0)
        if isinstance(reply, int):
            return httpx.Response(reply, json={"error": {"message": "nope", "code": reply}})
        parts = [f"data: {json.dumps(item)}\n\n" for item in reply] + ["data: [DONE]\n\n"]
        stream = _Stream(self.events, parts, close_error=self.close_error, stall_after=self.stall_after)
        self.streams.append(stream)
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=stream)


def _model(provider, name="m", cls=OpenAI_APIChat):
    model = cls("k", name, "https://example.test/v1", max_retries=1, retry_interval=0)
    model.async_client = AsyncOpenAI(api_key="k", base_url="https://example.test/v1", max_retries=0,
                                     http_client=httpx.AsyncClient(transport=httpx.MockTransport(provider.handler)))
    return model


def _loop_reply(text=LOOP, finish="length"):
    return [_chunk(p) for p in _pieces(text)] + [_chunk("", finish), _usage_chunk()]


# ---- U2: the guarded non-stream attempt -------------------------------------------------------------------------

async def test_no_fire_is_today_attempt_parity():
    provider = _Provider([_chunk("  ok "), _chunk("answer \n", "stop"), _usage_chunk(11, 7)])
    model = _model(provider)
    ans, total = await model._async_chat(HISTORY, {"temperature": 0}, stop_on_repetition=True,
                                         extra_body={"seed": 1})
    assert ans == "ok answer"
    assert total == 18 and model.last_usage == {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18}
    body = provider.bodies[0]
    assert body["stream"] is True and body["stream_options"] == {"include_usage": True}
    assert body["seed"] == 1 and body["temperature"] == 0  # caller kwargs and gen_conf kept (R4 parity)
    assert "stop_on_repetition" not in body


async def test_not_guarded_sends_no_stream():
    provider_body = {}

    def handler(request):
        provider_body.update(json.loads(request.content))
        return httpx.Response(200, json={"id": "x", "object": "chat.completion", "created": 0, "model": "m",
                                         "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"},
                                                      "finish_reason": "stop"}]})

    model = OpenAI_APIChat("k", "m", "https://example.test/v1")
    model.async_client = AsyncOpenAI(api_key="k", base_url="https://example.test/v1", max_retries=0,
                                     http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    ans, _ = await model._async_chat(HISTORY, {})
    assert ans == "ok" and "stream" not in provider_body


async def test_fire_stops_closes_before_return_and_estimates_usage():
    provider = _Provider(_loop_reply())
    model = _model(provider)
    trace = TurnTrace()
    token = turn_trace.set(trace)
    try:
        ans, total = await model._async_chat(HISTORY, {}, stop_on_repetition=True)
    finally:
        turn_trace.reset(token)
    assert provider.events == ["closed"]  # closed in the attempt's own frame, before the call returned
    assert provider.streams[0].sent < len(provider.streams[0].parts)  # stopped reading early
    trimmed, hit = trim_runaway(ans)
    assert hit is not None and trimmed == PREFIX + GROUP  # the caller's trim reproduces the cut
    usage = model.last_usage
    assert usage["prompt_tokens"] > 0 and usage["prompt_tokens"] + usage["completion_tokens"] == total  # R5
    assert trace.of_type("answer.usage_estimated") and trace.of_type("answer.repetition_fired")


async def test_loop_cut_by_length_is_caught_by_final_check_without_length_notice():
    # The first chunk (no runaway yet) schedules the next doubling check beyond the full text, so only the final
    # check at the provider's length cut can see the loop.
    first, rest = PREFIX + GROUP * 2, GROUP * 2
    assert len(first) + len(rest) < 2 * len(first)
    provider = _Provider([_chunk(first), _chunk(rest, "length"), _usage_chunk()])
    ans, _ = await _model(provider)._async_chat(HISTORY, {}, stop_on_repetition=True)
    assert LENGTH_NOTIFICATION_EN not in ans
    assert trim_runaway(ans)[0] == PREFIX + GROUP


async def test_length_without_fire_keeps_the_length_notice():
    provider = _Provider([_chunk("A distinct answer that the provider cut.", "length"), _usage_chunk()])
    ans, _ = await _model(provider)._async_chat(HISTORY, {}, stop_on_repetition=True)
    assert ans.endswith(LENGTH_NOTIFICATION_EN)


async def test_empty_with_length_goes_to_check_empty_answer():
    provider = _Provider([_chunk("", "length"), _usage_chunk()])
    ans, _ = await _model(provider)._async_chat(HISTORY, {}, stop_on_repetition=True)
    assert ans == ""


async def test_empty_content_filter_raises():
    provider = _Provider([_chunk("", "content_filter"), _usage_chunk()])
    with pytest.raises(ProviderReplyError):
        await _model(provider)._async_chat(HISTORY, {}, stop_on_repetition=True)


async def test_usage_only_stream_is_no_choices():
    provider = _Provider([_usage_chunk()])
    with pytest.raises(ProviderReplyError):
        await _model(provider)._async_chat(HISTORY, {}, stop_on_repetition=True)


@pytest.mark.parametrize("code", [503, 429])
async def test_in_stream_error_keeps_status_and_is_retried(code):
    provider = _Provider([_chunk("partial text "), {"error": {"code": code, "message": "busy"}}],
                         [_chunk("clean answer", "stop"), _usage_chunk()])
    ans, _ = await _model(provider).async_chat("", list(HISTORY), {}, stop_on_repetition=True)
    assert ans == "clean answer"  # the failed attempt's partial text is discarded (r1 F2)
    assert len(provider.bodies) == 2


class _BrokenStream(httpx.AsyncByteStream):
    """Sends one chunk, then fails mid-body like a TCP reset or a read timeout (httpx error with an empty message)."""

    def __init__(self, error):
        self.error = error

    async def __aiter__(self):
        yield f"data: {json.dumps(_chunk('partial text '))}\n\n".encode()
        raise self.error

    async def aclose(self):
        return None


@pytest.mark.parametrize("error", [httpx.ReadError(""), httpx.ReadTimeout("")])
async def test_mid_body_transport_error_is_retried(error):
    """Code review F2: the non-stream call surfaced these as APIConnectionError/APITimeoutError (retried); read inside
    the guarded stream they must keep that classification, not fall to the keyword scan as ERROR_GENERIC."""
    requests = []

    def handler(request):
        requests.append(request)
        if len(requests) == 1:
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=_BrokenStream(error))
        body = "".join(f"data: {json.dumps(c)}\n\n" for c in [_chunk("clean answer", "stop"), _usage_chunk()])
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body + "data: [DONE]\n\n")

    model = OpenAI_APIChat("k", "m", "https://example.test/v1", max_retries=1, retry_interval=0)
    model.async_client = AsyncOpenAI(api_key="k", base_url="https://example.test/v1", max_retries=0,
                                     http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    ans, _ = await model.async_chat("", list(HISTORY), {}, stop_on_repetition=True)
    assert ans == "clean answer" and len(requests) == 2


async def test_completion_fire_keeps_provider_usage():
    """Code review F3: a fire at completion (the final check) happens after the usage chunk arrived; the provider's
    split is kept, not replaced by an estimate."""
    first, rest = PREFIX + GROUP * 2, GROUP * 2
    provider = _Provider([_chunk(first), _chunk(rest, "length"), _usage_chunk(11, 7)])
    model = _model(provider)
    ans, total = await model._async_chat(HISTORY, {}, stop_on_repetition=True)
    assert trim_runaway(ans)[1] is not None
    assert total == 18 and model.last_usage == {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18}


@pytest.mark.parametrize("code", [400, 401])
async def test_in_stream_client_error_is_terminal(code):
    provider = _Provider([_chunk("partial "), {"error": {"code": code, "message": "nope"}}],
                         [_chunk("never", "stop")])
    ans, _ = await _model(provider).async_chat("", list(HISTORY), {}, stop_on_repetition=True)
    assert ans.startswith("**ERROR**") and "partial" not in ans
    assert len(provider.bodies) == 1


async def test_rejected_stream_request_is_traced_and_ends_as_error():
    provider = _Provider(400)
    trace = TurnTrace()
    token = turn_trace.set(trace)
    try:
        ans, _ = await _model(provider).async_chat("", list(HISTORY), {}, stop_on_repetition=True)
    finally:
        turn_trace.reset(token)
    assert ans.startswith("**ERROR**")
    assert trace.of_type("answer.stream_request_rejected")[0]["status"] == 400


async def test_close_error_keeps_the_answer():
    provider = _Provider(_loop_reply(), close_error=True)
    ans, _ = await _model(provider)._async_chat(HISTORY, {}, stop_on_repetition=True)
    assert trim_runaway(ans)[1] is not None and provider.events == ["closed"]


async def test_cancellation_closes_the_stream():
    provider = _Provider([_chunk("first "), _chunk("second", "stop")], stall_after=1)
    task = asyncio.create_task(_model(provider)._async_chat(HISTORY, {}, stop_on_repetition=True))
    while not provider.streams or provider.streams[0].sent < 1:
        await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert provider.events == ["closed"]


async def test_qwq_branch_fire_goes_through_the_guarded_stream():
    provider = _Provider(_loop_reply())
    model = _model(provider, name="qwq-32b")
    ans, _ = await model._async_chat(HISTORY, {}, stop_on_repetition=True)
    assert provider.events == ["closed"]
    assert trim_runaway(ans)[0] == PREFIX + GROUP


# ---- U3: the guarded stream -------------------------------------------------------------------------------------

async def test_stream_fire_stops_deltas_and_closes():
    provider = _Provider(_loop_reply())
    model = _model(provider)
    deltas = [d async for d in model.async_chat_streamly("", list(HISTORY), {}, stop_on_repetition=True)]
    text = "".join(d for d in deltas if isinstance(d, str))
    assert len(text) < len(LOOP) and LENGTH_NOTIFICATION_EN not in text
    assert provider.events == ["closed"]
    assert trim_runaway(text)[0] == PREFIX + GROUP


async def test_stream_without_guard_is_unchanged():
    provider = _Provider([_chunk("plain "), _chunk("answer", "stop")])
    deltas = [d async for d in _model(provider).async_chat_streamly("", list(HISTORY), {})]
    assert "".join(d for d in deltas if isinstance(d, str)) == "plain answer"


# ---- U4: capability ----------------------------------------------------------------------------------------------

def test_capability_is_explicit_and_per_method():
    api = OpenAI_APIChat("k", "m", "https://example.test/v1")
    assert stop_on_repetition_supported(api, "chat") and stop_on_repetition_supported(api, "stream")
    for name in ("XinferenceChat", "MWSChat", "GoogleChat", "ReplicateChat", "BaiduYiyanChat"):
        cls = getattr(chat_model, name)
        inst = cls.__new__(cls)
        assert not stop_on_repetition_supported(inst, "chat"), name
        assert not stop_on_repetition_supported(inst, "stream"), name
    assert not stop_on_repetition_supported(LiteLLMBase.__new__(LiteLLMBase), "chat")  # R1

    class OverridesChat(OpenAI_APIChat):
        async def _async_chat(self, history, gen_conf, **kwargs):
            return "x", 0

    class OverridesPublicStream(OpenAI_APIChat):  # R3: the Replicate/Baidu shape
        async def async_chat_streamly(self, system, history, gen_conf=None, **kwargs):
            yield "x"

    assert not stop_on_repetition_supported(OverridesChat.__new__(OverridesChat), "chat")
    assert stop_on_repetition_supported(OverridesChat.__new__(OverridesChat), "stream")
    assert not stop_on_repetition_supported(OverridesPublicStream.__new__(OverridesPublicStream), "stream")
    assert isinstance(api, Base)


class _Recorder:
    def __init__(self, supported):
        self.is_tools = False
        self.last_usage = {}
        self.kwargs = []
        self.supported = supported

    async def async_chat(self, system, history, gen_conf, **kwargs):
        self.kwargs.append(kwargs)
        return "answer", 3

    async def async_chat_streamly(self, system, history, gen_conf, **kwargs):
        self.kwargs.append(kwargs)
        yield "answer"
        yield 3


def _bundle(mdl):
    bundle = LLMBundle.__new__(LLMBundle)
    bundle.mdl = mdl
    bundle.is_tools = False
    bundle.langfuse = None
    bundle.trace_context = {}
    bundle.verbose_tool_use = True
    bundle.model_config = {"llm_name": "m"}
    bundle._report_usage = lambda _tokens: {}
    return bundle


@pytest.mark.parametrize("supported", [True, False])
async def test_bundle_passes_the_flag_only_when_supported(monkeypatch, supported):
    import api.db.services.llm_service as llm_service

    monkeypatch.setattr(llm_service, "stop_on_repetition_supported", lambda _mdl, _method: supported)
    mdl = _Recorder(supported)
    bundle = _bundle(mdl)
    await bundle.async_chat("", list(HISTORY), {}, stop_on_repetition=True)
    [_ async for _ in bundle.async_chat_streamly_delta("", list(HISTORY), {}, stop_on_repetition=True)]
    assert all(("stop_on_repetition" in kw) is supported for kw in mdl.kwargs)
