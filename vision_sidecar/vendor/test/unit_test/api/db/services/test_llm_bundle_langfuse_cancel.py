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
"""
Invariant 189 (Go-lab register RC-24): a cancelled LLMBundle call still ends its Langfuse generation.

The grounding request timeout cancels `LLMBundle.async_chat` (CancelledError), and a client that disconnects
closes a stream (GeneratorExit at the yield). Neither is an `Exception`, so a handler that catches only
`Exception` leaves the generation open.
"""

import asyncio

import pytest

from api.db.services.llm_service import LLMBundle

pytestmark = pytest.mark.p1


class _Generation:
    def __init__(self):
        self.updates = []
        self.ended = 0

    def update(self, **kwargs):
        self.updates.append(kwargs)

    def end(self):
        self.ended += 1


class _Model:
    def __init__(self, *, stall=False, fail=False):
        self.is_tools = False
        self.last_usage = {}
        self.stall = stall
        self.fail = fail

    async def async_chat(self, system, history, gen_conf, **kwargs):
        if self.fail:
            raise RuntimeError("provider down")
        if self.stall:
            await asyncio.Event().wait()
        return "answer", 3

    async def async_chat_streamly(self, system, history, gen_conf, **kwargs):
        yield "first "
        if self.stall:
            await asyncio.Event().wait()
        yield "second"
        yield 5


def _bundle(mdl, generation):
    bundle = LLMBundle.__new__(LLMBundle)
    bundle.mdl = mdl
    bundle.is_tools = False
    bundle.langfuse = object()
    bundle.trace_context = {}
    bundle.verbose_tool_use = True
    bundle.model_config = {"llm_name": "m"}
    bundle._start_langfuse_observation = lambda **_kwargs: generation
    bundle._report_usage = lambda _tokens: {}
    return bundle


def _chat_args():
    return ("system", [{"role": "user", "content": "hi"}], {})


def test_a_cancelled_async_chat_ends_its_generation():
    generation = _Generation()
    bundle = _bundle(_Model(stall=True), generation)

    async def run():
        task = asyncio.ensure_future(bundle.async_chat(*_chat_args()))
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())
    assert generation.ended == 1
    assert "error" in generation.updates[-1]["output"]


def test_a_timed_out_async_chat_ends_its_generation():
    """The grounding timeout's shape: asyncio.timeout around the call."""
    generation = _Generation()
    bundle = _bundle(_Model(stall=True), generation)

    async def run():
        with pytest.raises(TimeoutError):
            async with asyncio.timeout(0.01):
                await bundle.async_chat(*_chat_args())

    asyncio.run(run())
    assert generation.ended == 1


@pytest.mark.parametrize("method", ["async_chat_streamly", "async_chat_streamly_delta"])
def test_a_stream_closed_by_its_consumer_ends_its_generation(method):
    generation = _Generation()
    bundle = _bundle(_Model(), generation)

    async def run():
        stream = getattr(bundle, method)(*_chat_args())
        await stream.__anext__()
        await stream.aclose()

    asyncio.run(run())
    assert generation.ended == 1
    assert "error" in generation.updates[-1]["output"]


@pytest.mark.parametrize("method", ["async_chat_streamly", "async_chat_streamly_delta"])
def test_a_cancelled_stream_ends_its_generation(method):
    generation = _Generation()
    bundle = _bundle(_Model(stall=True), generation)

    async def consume():
        async for _ in getattr(bundle, method)(*_chat_args()):
            pass

    async def run():
        task = asyncio.ensure_future(consume())
        await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())
    assert generation.ended == 1


class _BrokenGeneration(_Generation):
    """Telemetry that fails: the call's own exception must still propagate, and end() still runs."""

    def __init__(self, *, fail_update=True, fail_end=True):
        super().__init__()
        self.fail_update = fail_update
        self.fail_end = fail_end

    def update(self, **kwargs):
        super().update(**kwargs)
        if self.fail_update:
            raise RuntimeError("langfuse update down")

    def end(self):
        super().end()
        if self.fail_end:
            raise RuntimeError("langfuse end down")


@pytest.mark.parametrize("fail_update,fail_end", [(True, False), (False, True), (True, True)])
def test_failing_telemetry_does_not_replace_a_timeout(fail_update, fail_end):
    """A telemetry error must not turn the grounding timeout's cancellation into an ordinary exception."""
    generation = _BrokenGeneration(fail_update=fail_update, fail_end=fail_end)
    bundle = _bundle(_Model(stall=True), generation)

    async def run():
        with pytest.raises(TimeoutError):
            async with asyncio.timeout(0.01):
                await bundle.async_chat(*_chat_args())

    asyncio.run(run())
    assert generation.ended == 1


@pytest.mark.parametrize("method", ["async_chat_streamly", "async_chat_streamly_delta"])
def test_failing_telemetry_does_not_break_closing_a_stream(method):
    generation = _BrokenGeneration()
    bundle = _bundle(_Model(), generation)

    async def run():
        stream = getattr(bundle, method)(*_chat_args())
        await stream.__anext__()
        await stream.aclose()  # raises if GeneratorExit was replaced by the telemetry error

    asyncio.run(run())
    assert generation.ended == 1


def test_failing_telemetry_keeps_the_provider_error():
    generation = _BrokenGeneration()
    bundle = _bundle(_Model(fail=True), generation)

    with pytest.raises(RuntimeError, match="provider down"):
        asyncio.run(bundle.async_chat(*_chat_args()))
    assert generation.ended == 1


def test_control_a_failing_async_chat_ends_its_generation_once_and_raises():
    generation = _Generation()
    bundle = _bundle(_Model(fail=True), generation)

    with pytest.raises(RuntimeError, match="provider down"):
        asyncio.run(bundle.async_chat(*_chat_args()))
    assert generation.ended == 1
    assert generation.updates[-1]["output"] == {"error": "provider down"}


@pytest.mark.parametrize("method", ["async_chat_streamly", "async_chat_streamly_delta"])
def test_control_a_completed_stream_ends_its_generation_once_with_the_answer(method):
    generation = _Generation()
    bundle = _bundle(_Model(), generation)

    async def run():
        return [item async for item in getattr(bundle, method)(*_chat_args())]

    asyncio.run(run())
    assert generation.ended == 1
    assert "output" in generation.updates[-1]["output"]
