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
"""RC-262: ``_run_verification`` lets a cancel aimed at its caller propagate.

Before, every CancelledError became ``(False, "... verification aborted.")``, so
a cancelled request (client disconnect, enclosing timeout) went on to verify the
next model type and could still persist a provider instance.

One cell per input shape of the real ``_run_verification``.
"""

import asyncio
import importlib

import pytest

pytestmark = pytest.mark.p2


@pytest.fixture
def service():
    return importlib.import_module("api.apps.services.provider_api_service")


def test_v1_success_returns_the_result(service):
    async def probe():
        return "pong"

    assert asyncio.run(service._run_verification("model(x)", probe(), 5)) == (True, "pong")


def test_v2_probe_exception_is_a_failure_tuple(service):
    async def probe():
        raise RuntimeError("bad key")

    assert asyncio.run(service._run_verification("model(x)", probe(), 5)) == (False, "\nFail to access model(x).bad key")


def test_v3_inner_timeout_is_a_failure_tuple_and_the_probe_is_settled(service):
    state = {}

    async def probe():
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            state["probe_cancelled"] = True
            raise

    async def scenario():
        result = await service._run_verification("model(x)", probe(), 0.02)
        # read before the loop shuts down: shutdown would cancel an abandoned probe as well
        return result, asyncio.current_task().cancelling(), dict(state)

    assert asyncio.run(scenario()) == ((False, "\nTimeout accessing model(x)."), 0, {"probe_cancelled": True})


@pytest.mark.parametrize("deadline", [0, -1])
def test_v3c_an_expired_deadline_never_starts_the_probe(service, deadline):
    """``LLM_TIMEOUT_SECONDS=0`` (or below): the probe is cancelled before its first step, as with ``wait_for``."""
    started = []

    async def probe():
        started.append("probe")
        return "pong"

    def blocking_call():
        started.append("thread")

    async def scenario():
        first = await service._run_verification("model(x)", probe(), deadline)
        second = await service._run_verification("model(x)", asyncio.to_thread(blocking_call), deadline)
        await asyncio.sleep(0.02)
        return first, second

    timeout_tuple = (False, "\nTimeout accessing model(x).")
    assert asyncio.run(scenario()) == (timeout_tuple, timeout_tuple)
    assert started == []


def test_v3b_timeout_error_raised_by_the_probe_is_reported_as_a_timeout(service):
    async def probe():
        raise TimeoutError()

    assert asyncio.run(service._run_verification("model(x)", probe(), 5)) == (False, "\nTimeout accessing model(x).")


def test_v4_outer_cancel_propagates_after_the_probe_settled(service):
    """The RC-262 cell: a cancel of the caller leaves ``_run_verification`` as CancelledError, and only after the
    probe (which absorbs its cancel for a while) has ended; the probe sees exactly one cancel."""
    state = {"probe_cancels": 0}

    async def scenario():
        started = asyncio.Event()
        release = asyncio.Event()

        async def probe():
            started.set()
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                state["probe_cancels"] += 1
                await release.wait()
                raise

        async def caller():
            state["result"] = await service._run_verification("model(x)", probe(), 30)

        task = asyncio.create_task(caller())
        await started.wait()
        task.cancel()
        for _ in range(5):
            await asyncio.sleep(0)
        state["held_while_probe_runs"] = not task.done()
        release.set()
        async with asyncio.timeout(5):
            await asyncio.wait({task})
        return task.cancelled()

    assert asyncio.run(scenario()) is True
    assert "result" not in state
    assert state["held_while_probe_runs"] is True
    assert state["probe_cancels"] == 1


def test_v5_probe_that_cancels_itself_is_a_failure_tuple(service):
    """A CancelledError the probe raised on its own (no cancel of the caller) stays the "aborted" tuple."""

    async def probe():
        raise asyncio.CancelledError()

    async def scenario():
        return await service._run_verification("model(x)", probe(), 5)

    assert asyncio.run(scenario()) == (False, "\nmodel(x) verification aborted.")


def test_v6_enclosing_timeout_expiry_is_a_timeout_at_the_enclosing_scope(service):
    async def probe():
        await asyncio.sleep(60)

    async def scenario():
        try:
            async with asyncio.timeout(0.02):
                return await service._run_verification("model(x)", probe(), 30)
        except TimeoutError:
            return "enclosing TimeoutError"

    assert asyncio.run(scenario()) == "enclosing TimeoutError"


def test_v7_stale_cancel_count_does_not_turn_a_self_cancelled_probe_into_a_caller_cancel(service):
    """The caller handled an earlier cancel (its cancel count stays 1). A probe that then cancels itself is still
    the "aborted" tuple, not a cancel of the caller."""

    async def probe():
        raise asyncio.CancelledError()

    async def scenario():
        entered = asyncio.Event()

        async def caller():
            try:
                entered.set()
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                pass  # handled, not withdrawn
            return await service._run_verification("model(x)", probe(), 5), asyncio.current_task().cancelling()

        task = asyncio.create_task(caller())
        await entered.wait()
        task.cancel()
        return await task

    assert asyncio.run(scenario()) == ((False, "\nmodel(x) verification aborted."), 1)


def test_v8_cancelled_verify_api_key_starts_no_further_probe(service, monkeypatch):
    """The effect RC-262 had: after the cancel was swallowed, ``verify_api_key`` went on to the next model. A cancel
    during the first probe now ends ``verify_api_key`` as cancelled with exactly one probe started."""
    probes = []

    class _Chat:
        def __init__(self, _key, model_name, **_kwargs):
            self.model_name = model_name

        async def async_chat_streamly(self, *_args, **_kwargs):
            probes.append(self.model_name)
            started.set()
            await asyncio.sleep(60)
            yield "never"

    monkeypatch.setattr(service, "FACTORY_LLM_INFOS", [{"name": "OpenAI", "llm": []}])
    monkeypatch.setattr(service, "ChatModel", {"OpenAI": _Chat})
    monkeypatch.setattr(service.TenantModelProviderService, "get_by_id", lambda _provider: (False, None))
    started = None

    async def scenario():
        nonlocal started
        started = asyncio.Event()
        task = asyncio.create_task(
            service.verify_api_key(
                "OpenAI",
                "secret",
                "http://runtime",
                model_info=[{"model_name": "m1", "model_type": ["chat"]}, {"model_name": "m2", "model_type": ["chat"]}],
            )
        )
        async with asyncio.timeout(5):
            await started.wait()
        task.cancel()
        async with asyncio.timeout(5):
            await asyncio.wait({task})
        return task.cancelled()

    assert asyncio.run(scenario()) is True
    assert probes == ["m1"]
