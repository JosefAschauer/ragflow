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
"""RC-252: BaiduYiyanChat.async_chat_streamly drains its provider stream in a worker thread.

Each provider chunk reports liveness from that thread (asyncio.to_thread copies the producer's context, so the
reporter ContextVar reaches it), and the answer is the concatenation of the stream's deltas, not the last one.
Record: docs/develop/audits/prodbug_round4_20261025/rc252_baidu_stream_20261128.md.
"""

import asyncio
import threading
import time

import pytest

from api.apps.restful_apis import chat_api
from api.db.services.llm_service import LLMBundle
from common import liveness
from rag.llm.chat_model import BaiduYiyanChat

pytestmark = pytest.mark.p1

HISTORY = [{"role": "user", "content": "q"}]
_DONE = object()


class _Resp:
    def __init__(self, body):
        self.body = body


class _Client:
    """A qianfan ChatCompletion stand-in: ``do(stream=True)`` returns the stream of delta bodies."""

    def __init__(self, deltas, gap=0.0, fail_after=None, events=None, stall_after=None):
        self.deltas, self.gap, self.fail_after, self.events = deltas, gap, fail_after, events
        self.stall_after, self.release, self.stalled = stall_after, threading.Event(), threading.Event()

    def do(self, **kwargs):
        assert kwargs["stream"] is True
        return self._stream()

    def _stream(self):
        for i, delta in enumerate(self.deltas):
            if self.fail_after is not None and i == self.fail_after:
                raise RuntimeError("provider dropped the stream")
            if self.stall_after is not None and i == self.stall_after:
                self.stalled.set()
                self.release.wait(10)  # the test releases the worker once the relay has cut
            if self.gap:
                time.sleep(self.gap)
            if self.events is not None:
                self.events.append(("chunk", i))
            yield _Resp({"result": delta, "usage": {"total_tokens": 10 + i}})


def _model(client):
    model = BaiduYiyanChat.__new__(BaiduYiyanChat)  # __init__ imports qianfan and builds a live client
    model.client = client
    model.model_name = "ernie"
    return model


def _collect(model, reporter=None):
    async def run():
        out = []
        if reporter is None:
            async for item in model.async_chat_streamly("sys", list(HISTORY), {}):
                out.append(item)
        else:
            with liveness.liveness_reporter(reporter):
                async for item in model.async_chat_streamly("sys", list(HISTORY), {}):
                    out.append(item)
        return out

    return asyncio.run(asyncio.wait_for(run(), timeout=10))


def test_b1_one_report_per_provider_chunk_from_the_worker_thread():
    events = []
    reports = []

    def reporter():
        events.append(("report", None))
        reports.append(threading.get_ident())

    main = threading.get_ident()
    out = _collect(_model(_Client(["a", "b", "c"], events=events)), reporter)
    assert len(reports) == 3
    assert all(t != main for t in reports)  # reported from the to_thread worker: the context reached it
    # Each chunk is followed by its report (the report is the first statement of the next loop pass or the drain end).
    assert [e[0] for e in events] == ["chunk", "report", "chunk", "report", "chunk", "report"]
    assert out[-1] == 12


def test_b2_the_answer_is_every_delta_not_the_last():
    """The last chunk carries an empty `result` with the usage, as a stream's terminal chunk does."""
    out = _collect(_model(_Client(["Hello", ", ", "world.", ""])))
    assert out == ["Hello, world.", 13]


def test_b3_a_provider_error_keeps_the_house_error_reply_and_reports_the_chunks_seen():
    reports = []
    out = _collect(_model(_Client(["a", "b"], fail_after=1)), lambda: reports.append(1))
    assert out == ["**ERROR**: provider dropped the stream", 0]
    assert len(reports) == 1


def test_b4_no_reporter_same_result():
    with_ = _collect(_model(_Client(["x", "y"])), lambda: None)
    without = _collect(_model(_Client(["x", "y"])))
    assert with_ == without == ["xy", 11]


@pytest.fixture
def _no_throttle(monkeypatch):
    monkeypatch.setattr(chat_api, "_LIVENESS_REPORT_MIN_INTERVAL_SECONDS", 0.0)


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


def _through_relay(client):
    async def scenario():
        queue = asyncio.Queue()
        bundle = _bundle(_model(client))

        async def producer():
            with liveness.liveness_reporter(chat_api._queue_liveness_reporter(queue)):
                answer = ""
                async for answer in bundle.async_chat_streamly("sys", list(HISTORY), {}):
                    pass
            queue.put_nowait(f"data:{answer}\n\n")
            queue.put_nowait(_DONE)

        task = asyncio.create_task(producer())
        try:
            frames = [f async for f in chat_api._relay_sse_with_keepalive(queue, _DONE, interval=0.02, producer=task,
                                                                          idle_timeout=0.5)]
        finally:
            # A stalled worker thread ends here (the relay cancels its awaiter, not the thread); asyncio.run would
            # otherwise wait for it when it shuts the default executor down.
            client.release.set()
        try:
            await task
        except asyncio.CancelledError:
            pass
        return frames, task.cancelled()

    return asyncio.run(asyncio.wait_for(scenario(), timeout=10))


def test_b5_a_stream_longer_than_the_relay_bound_is_not_cut(_no_throttle):
    """The chat REST producer behind the real relay: 8 chunks 0.1 s apart (~0.8 s), bound 0.5 s."""
    frames, cancelled = _through_relay(_Client([f"w{i} " for i in range(8)], gap=0.1))
    assert not cancelled and not any(f.startswith(": stream closed") for f in frames), frames
    assert "data:w0 w1 w2 w3 w4 w5 w6 w7 \n\n" in frames


def test_b6_a_stalled_stream_is_still_reaped(_no_throttle):
    """Control: chunks flow, then the provider stalls; progress-driven reports stop, so the relay cuts."""
    client = _Client([f"w{i} " for i in range(8)], gap=0.1, stall_after=3)
    frames, cancelled = _through_relay(client)
    assert client.stalled.is_set()
    assert any(f.startswith(": stream closed") for f in frames), frames
    assert cancelled
