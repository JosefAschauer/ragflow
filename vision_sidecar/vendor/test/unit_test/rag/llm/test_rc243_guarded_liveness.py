"""RC-243 (invariant 258): a provider stream read inside a non-stream call reports liveness per chunk.

On the stream-suppressed path the chat REST relay sees no deltas; the RC-144 guarded attempt and the qwq branch read
the provider as a stream inside a non-stream bundle call. Each chunk is progress, so the relay's silence bound covers
the gap between chunks, not the whole generation; a stalled stream is still reaped (rc243_design_20261123.md).

Runs the real AsyncOpenAI client over an httpx MockTransport serving SSE with a delay per part, through
LLMBundle.async_chat and the relay.
"""

import asyncio
import json

import httpx
import pytest
from openai import AsyncOpenAI

from api.apps.restful_apis import chat_api
from api.db.services.llm_service import LLMBundle
from common import liveness
from rag.llm.chat_model import OpenAI_APIChat

pytestmark = pytest.mark.p1

HISTORY = [{"role": "user", "content": "Explain the items the evidence names."}]
GAP = 0.1  # seconds between provider parts
# The relay's silence bound in these tests: well above one gap (and the first request's client set-up, which is not
# a chunk and reports nothing), below the whole reply (8+ gaps).
BOUND = 0.5
_DONE = object()


def _chunk(content=None, reasoning=None, finish=None):
    delta = {}
    if content is not None:
        delta["content"] = content
    if reasoning is not None:
        delta["reasoning_content"] = reasoning
    choice = {"index": 0, "delta": delta, "finish_reason": finish}
    return {"id": "c", "object": "chat.completion.chunk", "created": 0, "model": "m", "choices": [choice]}


def _usage_chunk(prompt=11, completion=7):
    return {"id": "c", "object": "chat.completion.chunk", "created": 0, "model": "m", "choices": [],
            "usage": {"prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": prompt + completion}}


def _content_reply(n=8):
    """n content pieces of distinct words (no repetition for the guard to stop), a finish chunk and usage."""
    words = ["alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta", "theta", "iota", "kappa", "lambda", "mu"]
    return [_chunk(f"{words[i % len(words)]}{i} ") for i in range(n)] + [_chunk("", finish="stop"), _usage_chunk()]


class _SlowStream(httpx.AsyncByteStream):
    def __init__(self, parts, gap, stall_after, reached):
        self.parts, self.gap, self.stall_after, self.reached = parts, gap, stall_after, reached

    async def __aiter__(self):
        for i, part in enumerate(self.parts):
            if self.stall_after is not None and i == self.stall_after:
                self.reached.append(i)
                await asyncio.Event().wait()
            if i:
                await asyncio.sleep(self.gap)
            yield part.encode()

    async def aclose(self):
        pass


class _Provider:
    def __init__(self, reply, gap=GAP, stall_after=None):
        self.reply, self.gap, self.stall_after = reply, gap, stall_after
        self.bodies, self.stalled_at = [], []

    def handler(self, request):
        self.bodies.append(json.loads(request.content))
        parts = [f"data: {json.dumps(item)}\n\n" for item in self.reply] + ["data: [DONE]\n\n"]
        return httpx.Response(200, headers={"content-type": "text/event-stream"},
                              stream=_SlowStream(parts, self.gap, self.stall_after, self.stalled_at))


def _model(provider, name="m"):
    model = OpenAI_APIChat("k", name, "https://example.test/v1", max_retries=0, retry_interval=0)
    model.async_client = AsyncOpenAI(api_key="k", base_url="https://example.test/v1", max_retries=0,
                                     http_client=httpx.AsyncClient(transport=httpx.MockTransport(provider.handler)))
    return model


def _bundle(model):
    bundle = LLMBundle.__new__(LLMBundle)
    bundle.mdl = model
    bundle.is_tools = False
    bundle.langfuse = None
    bundle.verbose_tool_use = True
    bundle.model_config = {"llm_name": model.model_name}
    bundle._clean_param = lambda fn, **kw: kw
    bundle._reset_last_usage = lambda: None
    bundle._report_usage = lambda tokens: {}
    return bundle


def _through_relay(provider, name="m", stop_on_repetition=True):
    """Run one suppressed-path answer call as the chat REST producer, behind the relay. Returns (frames, cancelled)."""

    async def scenario():
        queue = asyncio.Queue()
        bundle = _bundle(_model(provider, name))

        async def producer():
            with liveness.liveness_reporter(chat_api._queue_liveness_reporter(queue)):
                answer = await bundle.async_chat("sys", list(HISTORY), {}, stop_on_repetition=stop_on_repetition)
            queue.put_nowait(f"data:{answer}\n\n")
            queue.put_nowait(_DONE)

        task = asyncio.create_task(producer())
        frames = [f async for f in chat_api._relay_sse_with_keepalive(queue, _DONE, interval=0.02, producer=task,
                                                                      idle_timeout=BOUND)]
        try:
            await task
        except asyncio.CancelledError:
            pass
        return frames, task.cancelled()

    # A hard deadline: a mutant that never stops reporting (a timer) makes the relay wait forever (sol r1 F3).
    async def bounded():
        return await asyncio.wait_for(scenario(), timeout=10)

    return asyncio.run(bounded())


@pytest.fixture(autouse=True)
def _no_throttle(monkeypatch):
    # The queue reporter sends at most one report per second; these bounds are far below that.
    monkeypatch.setattr(chat_api, "_LIVENESS_REPORT_MIN_INTERVAL_SECONDS", 0.0)


def _closed(frames):
    return any(f.startswith(": stream closed") for f in frames)


def test_p1_guarded_answer_longer_than_the_bound_is_not_cut():
    reply = _content_reply(8)  # 10 parts: ~1 s in total, each gap 0.1 s, bound 0.5 s
    frames, cancelled = _through_relay(_Provider(reply))
    assert not cancelled and not _closed(frames), frames
    answer = [f for f in frames if f.startswith("data:")]
    assert answer and answer[0].startswith("data:alpha0 beta1"), frames


def test_p2_reasoning_only_chunks_count_as_progress():
    reply = [_chunk(reasoning=f"step{i} ") for i in range(8)] + _content_reply(2)
    frames, cancelled = _through_relay(_Provider(reply))
    assert not cancelled and not _closed(frames), frames
    assert any(f.startswith("data:alpha0") for f in frames), frames


def test_p3_a_stalled_stream_is_still_reaped():
    provider = _Provider(_content_reply(8), stall_after=2)
    frames, cancelled = _through_relay(provider)
    assert provider.stalled_at == [2]  # the cut came at the stall, after chunks had flowed (code review F4)
    assert _closed(frames), frames
    assert cancelled


def test_p4_qwq_branch_reports_per_chunk():
    provider = _Provider(_content_reply(8))
    frames, cancelled = _through_relay(provider, name="qwq-32b", stop_on_repetition=False)
    assert not cancelled and not _closed(frames), frames
    assert any(f.startswith("data:alpha0") for f in frames), frames
    assert provider.bodies[0]["stream"] is True  # the qwq branch is the path under test


def test_p4b_qwq_with_the_guard_and_a_long_reasoning_phase_is_not_cut():
    """The real suppressed path passes stop_on_repetition, so the guard rides into the qwq stream; its long phase is
    reasoning-only chunks, which reach the consuming loop as empty deltas (sol r1 F4)."""
    provider = _Provider([_chunk(reasoning=f"step{i} ") for i in range(8)] + _content_reply(2))
    frames, cancelled = _through_relay(provider, name="qwq-32b", stop_on_repetition=True)
    assert not cancelled and not _closed(frames), frames
    assert any(f.startswith("data:alpha0") for f in frames), frames
    assert "stream_options" not in provider.bodies[0]  # the qwq stream, not the guarded attempt


@pytest.mark.parametrize("name,guard",[("m", True), ("qwq-32b", False)], ids=["guarded", "qwq"])
def test_p5_no_reporter_same_result(name, guard):
    async def call(with_reporter):
        model = _model(_Provider(_content_reply(4), gap=0), name)
        if with_reporter:
            with liveness.liveness_reporter(lambda: None):
                text, total = await model._async_chat(list(HISTORY), {}, stop_on_repetition=guard)
        else:
            text, total = await model._async_chat(list(HISTORY), {}, stop_on_repetition=guard)
        return text, total

    async def both():
        return await call(False), await call(True)

    without, with_ = asyncio.run(both())
    assert without == with_
    assert without[0] == "alpha0 beta1 gamma2 delta3"


def test_p6_every_chunk_reports_including_the_usage_chunk():
    reply = _content_reply(5)  # 5 content + finish + usage (choices: []) = 7 chunks
    calls = []

    async def run():
        bundle = _bundle(_model(_Provider(reply, gap=0)))
        with liveness.liveness_reporter(lambda: calls.append(1)):
            return await bundle.async_chat("sys", list(HISTORY), {}, stop_on_repetition=True)

    assert asyncio.run(run()).startswith("alpha0")
    assert len(calls) == len(reply) + 1  # one per chunk, plus the bundle's end-of-call report


# ---- tool rounds (sol r1 F1): a client body can bind tools, so a non-stream answer may run several rounds ----------

_ENVELOPE = {"id": "gen-1", "object": "chat.completion", "created": 1760950000, "model": "m",
             "usage": {"prompt_tokens": 40, "completion_tokens": 2, "total_tokens": 42}}
_TOOLS = [{"type": "function", "function": {"name": "lookup", "parameters": {"type": "object", "properties": {}}}}]


def _tool_reply(messages):
    if any(m.get("role") == "tool" for m in messages):
        return {**_ENVELOPE, "choices": [{"index": 0, "finish_reason": "stop",
                                          "message": {"role": "assistant", "content": "final answer"}}]}
    return {**_ENVELOPE, "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
        "role": "assistant", "content": None,
        "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "lookup", "arguments": "{}"}}]}}]}


class _Session:
    def __init__(self, events):
        self.events = events

    async def tool_call_async(self, name, args):
        self.events.append("tool")
        return "tool result"


def _tool_events(model, events):
    model.bind_tools(_Session(events), _TOOLS)
    model.max_rounds = 3

    async def run():
        with liveness.liveness_reporter(lambda: events.append("report")):
            return await model.async_chat_with_tools("s", [{"role": "user", "content": "q"}], {})

    text, _ = asyncio.run(run())
    return text, events


# Provider requests are recorded too, so a report moved from after the tool batch to after the next reply (no report
# between a slow batch and a slow round) changes the sequence (code review F2).
EXPECTED_TOOL_EVENTS = ["request", "report", "tool", "report", "request", "report"]


def test_p7_base_tool_rounds_report_per_reply_and_per_tool_batch():
    events = []

    def handle(request):
        events.append("request")
        return httpx.Response(200, json=_tool_reply(json.loads(request.content)["messages"]))

    from rag.llm.chat_model import Base

    model = Base("k", "m", "https://example.test/v1", max_retries=0)
    model.async_client = AsyncOpenAI(api_key="k", base_url="https://example.test/v1", max_retries=0,
                                     http_client=httpx.AsyncClient(transport=httpx.MockTransport(handle)))
    text, events = _tool_events(model, events)
    assert text.endswith("final answer")
    assert events == EXPECTED_TOOL_EVENTS  # reply 1, tool batch, reply 2


def test_p8_litellm_tool_rounds_report_per_reply_and_per_tool_batch(monkeypatch):
    import litellm

    from rag.llm import chat_model
    from rag.llm.chat_model import LiteLLMBase

    events = []

    async def _acompletion(**kwargs):
        events.append("request")
        return litellm.ModelResponse(**_tool_reply(kwargs["messages"]))

    monkeypatch.setattr(chat_model.litellm, "acompletion", _acompletion)
    text, events = _tool_events(LiteLLMBase("k", "m", provider="OpenAI", max_retries=0), events)
    assert text.endswith("final answer")
    assert events == EXPECTED_TOOL_EVENTS
