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
"""Pin invariant 199 (round 3 C7, register "the SSE relay's silence bound does not count grounding calls").

The relay cancels a producer that stays silent longer than its bound. Grounding, non-stream answers, verifier
calls and retrieval emit nothing to the relay, so the bound used to be `LLM_TIMEOUT_SECONDS x (1 +
GROUNDING_MAX_CALLS)`, a count no code reads. Now the producer reports liveness after every unit of silent work
(an LLM bundle call, a failed provider attempt after its back-off, a retrieval), and the bound only has to cover
one unit: the largest per-unit timeout of the dialog plus one keepalive interval.
"""

import asyncio
import os
from unittest.mock import patch

import pytest

from api.apps.restful_apis import chat_api
from common import liveness

_DONE = object()


def _drain(relay):
    async def run():
        return [frame async for frame in relay]

    return asyncio.run(run())


# ---- the relay ----------------------------------------------------------------------------------------------


def test_liveness_keeps_a_silent_producer_alive_and_sends_nothing():
    async def scenario():
        queue = asyncio.Queue()

        async def producer():
            for _ in range(6):  # 6 x 0.03 s of "silent work", longer than the 0.05 s bound in total
                await asyncio.sleep(0.03)
                queue.put_nowait(chat_api._PRODUCER_ALIVE)
            queue.put_nowait("data:answer\n\n")
            queue.put_nowait(_DONE)

        task = asyncio.create_task(producer())
        frames = [f async for f in chat_api._relay_sse_with_keepalive(queue, _DONE, interval=0.02, producer=task,
                                                                      idle_timeout=0.05)]
        await task
        return frames

    frames = asyncio.run(scenario())
    assert "data:answer\n\n" in frames
    assert not any(f.startswith(": stream closed") for f in frames)
    assert all(f.startswith("data:") or f == ": keepalive\n\n" for f in frames), frames


def test_frequent_liveness_does_not_starve_the_keepalive():
    """Review r1 #1: reports more often than the keepalive interval must not suppress the client's keepalive
    frames (they keep proxies from cutting an idle connection)."""

    async def scenario():
        queue = asyncio.Queue()

        async def producer():
            for _ in range(20):  # a report every 0.01 s for 0.2 s, interval 0.03 s
                await asyncio.sleep(0.01)
                queue.put_nowait(chat_api._PRODUCER_ALIVE)
            queue.put_nowait(_DONE)

        task = asyncio.create_task(producer())
        frames = [f async for f in chat_api._relay_sse_with_keepalive(queue, _DONE, interval=0.03, producer=task,
                                                                      idle_timeout=0.05)]
        await task
        return frames

    frames = asyncio.run(scenario())
    assert frames.count(": keepalive\n\n") >= 3, frames
    assert not any(f.startswith(": stream closed") for f in frames)


def test_without_liveness_the_silent_producer_is_still_reaped():
    async def scenario():
        queue = asyncio.Queue()

        async def producer():
            await asyncio.sleep(1)
            queue.put_nowait(_DONE)

        task = asyncio.create_task(producer())
        frames = [f async for f in chat_api._relay_sse_with_keepalive(queue, _DONE, interval=0.02, producer=task,
                                                                      idle_timeout=0.05)]
        await asyncio.sleep(0)
        return frames, task.cancelled() or task.cancelling()

    frames, cancelled = asyncio.run(scenario())
    assert frames[-1].startswith(": stream closed")
    assert cancelled


# ---- the bound ----------------------------------------------------------------------------------------------


def _bound(llm_setting, **env):
    base = {"LLM_TIMEOUT_SECONDS": "600"}
    with patch.dict(os.environ, {**base, **env}, clear=False):
        os.environ.pop("SSE_IDLE_TIMEOUT_SECONDS", None)
        return chat_api._sse_idle_timeout_for(llm_setting)


def test_the_bound_covers_one_unit_not_a_call_count():
    keepalive = chat_api._SSE_KEEPALIVE_INTERVAL_SECONDS
    assert _bound({}) == 600 + keepalive
    assert _bound({}, GROUNDING_MAX_CALLS="6") == 600 + keepalive  # the dead count no longer scales it


def test_the_bound_follows_the_dialogs_grounder_timeout():
    keepalive = chat_api._SSE_KEEPALIVE_INTERVAL_SECONDS
    assert _bound({"vision_grounding_request_timeout_seconds": 900}) == 900 + keepalive
    assert _bound({"vision_grounding_request_timeout_seconds": 120}) == 600 + keepalive


def test_an_unbounded_grounder_leaves_the_turn_unbounded():
    assert _bound({"vision_grounding_request_timeout_seconds": 0}) == 0


def test_a_verifier_timeout_does_not_widen_the_bound():
    # Verifier calls are bundle calls whose attempts report; their wall-clock timeout only shortens a unit.
    assert _bound({}, ANSWER_FAITHFULNESS_TIMEOUT_SECONDS="5000") == 600 + chat_api._SSE_KEEPALIVE_INTERVAL_SECONDS


def test_a_malformed_chat_timeout_falls_back_instead_of_breaking_the_import():
    assert _bound({}, LLM_TIMEOUT_SECONDS="ten minutes") == 600 + chat_api._SSE_KEEPALIVE_INTERVAL_SECONDS


def test_the_operator_override_still_wins_including_zero():
    with patch.dict(os.environ, {"SSE_IDLE_TIMEOUT_SECONDS": "42"}, clear=False):
        assert chat_api._sse_idle_timeout_for({"vision_grounding_request_timeout_seconds": 900}) == 42
    with patch.dict(os.environ, {"SSE_IDLE_TIMEOUT_SECONDS": "0"}, clear=False):
        assert chat_api._sse_idle_timeout_for({}) == 0


def test_session_completion_relays_with_the_dialogs_bound():
    import inspect

    src = inspect.getsource(chat_api.session_completion)
    assert "idle_timeout=_sse_idle_timeout_for(" in src
    assert "with liveness_reporter(" in src


# ---- the reporters ------------------------------------------------------------------------------------------


def test_report_liveness_calls_the_installed_reporter_and_is_a_no_op_otherwise():
    calls = []
    liveness.report_liveness()  # nothing installed: no error
    with liveness.liveness_reporter(lambda: calls.append(1)):
        liveness.report_liveness()
    liveness.report_liveness()
    assert calls == [1]


def test_the_decorator_reports_after_success_and_after_failure():
    calls = []

    @liveness.reports_liveness
    async def ok():
        return "x"

    @liveness.reports_liveness
    async def boom():
        raise ValueError("no")

    async def run():
        with liveness.liveness_reporter(lambda: calls.append(1)):
            assert await ok() == "x"
            with pytest.raises(ValueError):
                await boom()

    asyncio.run(run())
    assert calls == [1, 1]


def test_the_silent_units_are_wrapped():
    from api.db.services.llm_service import LLMBundle
    from rag.nlp.search import Dealer

    for fn in (LLMBundle.async_chat, Dealer.retrieval):
        assert getattr(fn, "__reports_liveness__", False), fn


def _failing_model(cls, retry):
    model = cls.__new__(cls)
    model.max_retries = 3
    model._get_delay = lambda attempt: 0
    model._classify_error = lambda e: "ERROR_RATE_LIMIT"
    model._should_retry = lambda code: retry
    model.provider = None
    model.model_name = "m"
    model.prefix = ""
    return model


@pytest.mark.parametrize("retry", [True, False], ids=["retry", "give-up"])
def test_a_failed_provider_attempt_reports_before_and_after_its_back_off(retry):
    """Review r1 #3: the failed attempt and the back-off are separate units, so each is reported."""
    from rag.llm.chat_model import Base, LiteLLMBase

    for cls in (Base, LiteLLMBase):
        model = _failing_model(cls, retry)
        calls = []

        async def run():
            with liveness.liveness_reporter(lambda: calls.append(1)):
                return await model._exceptions_async(RuntimeError("429"), 0)

        result = asyncio.run(run())
        assert (result is None) is retry
        assert calls == ([1, 1] if retry else [1]), cls


def test_the_sync_retry_handler_reports_too():
    from rag.llm.chat_model import Base

    model = _failing_model(Base, True)
    calls = []
    with liveness.liveness_reporter(lambda: calls.append(1)):
        assert model._exceptions(RuntimeError("429"), 0) is None
    assert calls == [1, 1]


def test_a_stream_reports_per_chunk():
    from api.db.services.llm_service import LLMBundle

    class _Model:
        is_tools = False
        last_usage = {}

        async def async_chat_streamly(self, system, history, gen_conf, **_kwargs):
            for piece in ("a", "b", "c"):
                yield piece
            yield 3

    bundle = LLMBundle.__new__(LLMBundle)
    bundle.mdl = _Model()
    bundle.is_tools = False
    bundle.langfuse = None
    bundle.verbose_tool_use = True
    bundle.model_config = {"llm_name": "m"}
    bundle._clean_param = lambda fn, **kw: kw
    bundle._reset_last_usage = lambda: None
    bundle._report_usage = lambda tokens: {}
    calls = []

    async def run():
        with liveness.liveness_reporter(lambda: calls.append(1)):
            return [d async for d in bundle.async_chat_streamly_delta("s", [], {})]

    assert asyncio.run(run()) == ["a", "b", "c"]
    assert len(calls) == 3


def test_the_queue_reporter_throttles_and_works_from_a_thread():
    import threading

    async def run():
        queue = asyncio.Queue()
        report = chat_api._queue_liveness_reporter(queue)
        worker = threading.Thread(target=lambda: [report() for _ in range(50)])
        worker.start()
        worker.join()
        await asyncio.sleep(0.01)
        return [queue.get_nowait() for _ in range(queue.qsize())]

    items = asyncio.run(run())
    assert items == [chat_api._PRODUCER_ALIVE]  # 50 reports within the throttle window -> one queued item


def test_a_reporter_installed_in_a_task_reaches_a_worker_thread():
    from common.misc_utils import thread_pool_exec

    calls = []

    async def run():
        with liveness.liveness_reporter(lambda: calls.append(1)):
            await thread_pool_exec(liveness.report_liveness)

    asyncio.run(run())
    assert calls == [1]
