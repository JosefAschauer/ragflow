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
"""Pins the SSE keepalive relay (2026-07-13).

Vision grounding can run for minutes without producing a byte; proxies and
clients cut the idle stream and the user sees a dead request while the
answer keeps generating server-side. The completions relay must emit SSE
comment frames (": keepalive") during silent gaps — comment lines are
ignored by SSE clients per spec (and rf-chat's parser skips ':' lines).
"""
import asyncio

from api.apps.restful_apis.chat_api import _STREAM_DONE, _relay_sse_with_keepalive


async def test_keepalive_frames_fill_silent_gaps():
    queue: asyncio.Queue = asyncio.Queue()

    async def producer():
        await queue.put("data:one\n\n")
        await asyncio.sleep(0.25)  # silent gap >> interval
        await queue.put("data:two\n\n")
        await queue.put(_STREAM_DONE)

    task = asyncio.create_task(producer())
    frames = [f async for f in _relay_sse_with_keepalive(queue, _STREAM_DONE, interval=0.05)]
    await task
    assert frames[0] == "data:one\n\n"
    assert frames[-1] == "data:two\n\n"
    keepalives = [f for f in frames if f.startswith(":")]
    assert len(keepalives) >= 2  # the 0.25s gap produced comment frames
    assert all(f == ": keepalive\n\n" for f in keepalives)


async def test_relay_ends_on_sentinel_without_trailing_keepalive():
    queue: asyncio.Queue = asyncio.Queue()
    await queue.put("data:only\n\n")
    await queue.put(_STREAM_DONE)
    frames = [f async for f in _relay_sse_with_keepalive(queue, _STREAM_DONE, interval=0.05)]
    assert frames == ["data:only\n\n"]


async def test_a_wedged_producer_is_cancelled_when_the_silence_bound_trips(monkeypatch):
    """Codex review 2026-08-10: closing only the relay left the producer
    strongly retained in _PENDING_COMPLETION_TASKS forever. Past the operator's
    own worst-legitimate-silence bound the producer is wedged by definition, so
    the relay cancels it — cancellation still runs its finally, so the partial
    answer is persisted."""
    from api.apps.restful_apis import chat_api

    monkeypatch.setattr(chat_api, "_SSE_IDLE_TIMEOUT_SECONDS", 0.12)
    queue: asyncio.Queue = asyncio.Queue()
    finalised = asyncio.Event()

    async def wedged_producer():
        try:
            await asyncio.sleep(3600)  # never emits, never finishes
        finally:
            finalised.set()  # the persist path runs even under cancellation

    producer = asyncio.create_task(wedged_producer())
    frames = [f async for f in _relay_sse_with_keepalive(queue, _STREAM_DONE, interval=0.05, producer=producer)]
    assert frames[-1].startswith(": stream closed")
    await asyncio.wait_for(finalised.wait(), timeout=1)
    assert producer.cancelled()


async def test_a_live_producer_is_never_cancelled(monkeypatch):
    """The cancel is for the wedged case only: a producer that keeps emitting
    within the bound finishes normally."""
    from api.apps.restful_apis import chat_api

    monkeypatch.setattr(chat_api, "_SSE_IDLE_TIMEOUT_SECONDS", 30)
    queue: asyncio.Queue = asyncio.Queue()

    async def producer():
        await queue.put("data:one\n\n")
        await asyncio.sleep(0.1)
        await queue.put(_STREAM_DONE)

    task = asyncio.create_task(producer())
    frames = [f async for f in _relay_sse_with_keepalive(queue, _STREAM_DONE, interval=0.02, producer=task)]
    await task
    assert frames[0] == "data:one\n\n"
    assert all(f == ": keepalive\n\n" for f in frames[1:])  # the 0.1s gap is keepalive-filled, not cancelled
    assert not task.cancelled()
