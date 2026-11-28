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
"""RC-259: ``gather_settled`` releases its caller only after every child has ended.

A default ``asyncio.gather`` lets its parent resume when the first child raises
(siblings keep running detached) or, on a parent cancel, when the first child
settles (siblings may still be inside ``thread_pool_exec`` workers). A parent
that holds something its children use then releases it under them.

One cell per input shape; every gate is a bounded wait.
"""

import asyncio
import logging
import threading

import pytest

from common.misc_utils import gather_settled, thread_pool_exec

pytestmark = pytest.mark.p2


class _Worker:
    """Blocking work for ``thread_pool_exec`` that ends only when released."""

    def __init__(self):
        self.started = threading.Event()
        self.gate = threading.Event()
        self.ended = threading.Event()
        self.released_by_test = None

    def __call__(self):
        self.started.set()
        self.released_by_test = self.gate.wait(5)
        self.ended.set()
        return "worker result"


async def _settle(task):
    async with asyncio.timeout(10):
        await asyncio.wait({task})
    if task.cancelled():
        return "cancelled", None
    if task.exception() is not None:
        return "raised", task.exception()
    return "returned", task.result()


async def _spin(turns=5):
    for _ in range(turns):
        await asyncio.sleep(0)


def test_g1_results_come_back_in_argument_order():
    async def child(value, turns):
        await _spin(turns)
        return value

    async def scenario():
        return await gather_settled(child("a", 3), child("b", 0), asyncio.ensure_future(child("c", 1)))

    assert asyncio.run(scenario()) == ["a", "b", "c"]


def test_g2_no_children_returns_an_empty_list():
    async def scenario():
        return await gather_settled()

    assert asyncio.run(scenario()) == []


def test_g3_first_error_is_raised_only_after_the_sibling_worker_ended():
    """The RC-259 error cell: one child raises while a sibling is inside a ``thread_pool_exec`` worker and a third
    waits on a semaphore. The parent gets the error only after the worker ended; the queued sibling never starts."""
    worker = _Worker()
    state = {"queued_started": False}

    async def scenario():
        sem = asyncio.Semaphore(1)

        async def in_worker():
            async with sem:
                return await thread_pool_exec(worker)

        async def queued():
            async with sem:
                state["queued_started"] = True

        async def failing():
            assert await asyncio.to_thread(worker.started.wait, 5)
            raise ValueError("first error")

        async def parent():
            try:
                await gather_settled(in_worker(), queued(), failing())
            finally:
                state["worker_ended_when_parent_resumed"] = worker.ended.is_set()

        task = asyncio.create_task(parent())
        assert await asyncio.to_thread(worker.started.wait, 5)
        await asyncio.sleep(0.05)  # the failing child has raised; the parent must still be held
        state["held"] = not task.done()
        worker.gate.set()
        return await _settle(task)

    kind, exc = asyncio.run(scenario())
    assert kind == "raised" and isinstance(exc, ValueError) and str(exc) == "first error"
    assert state["held"] is True
    assert state["worker_ended_when_parent_resumed"] is True
    assert worker.released_by_test is True
    assert state["queued_started"] is False


def test_g4_caller_cancel_is_raised_only_after_every_child_ended():
    """The RC-259 cancel cell: the parent is cancelled; one child settles at once, the other is inside a worker."""
    worker = _Worker()
    state = {}

    async def scenario():
        async def quick():
            await asyncio.sleep(60)

        async def parent():
            try:
                await gather_settled(quick(), thread_pool_exec(worker))
            finally:
                state["worker_ended_when_parent_resumed"] = worker.ended.is_set()

        task = asyncio.create_task(parent())
        assert await asyncio.to_thread(worker.started.wait, 5)
        task.cancel()
        await _spin(10)  # the quick child has settled; a default gather would have resumed the parent here
        state["held"] = not task.done()
        task.cancel()  # a second cancel must not release the parent early either
        await _spin(10)
        state["held_after_second_cancel"] = not task.done()
        worker.gate.set()
        return await _settle(task)

    kind, _ = asyncio.run(scenario())
    assert kind == "cancelled"
    assert state == {"held": True, "held_after_second_cancel": True, "worker_ended_when_parent_resumed": True}
    assert worker.released_by_test is True


def test_g5_caller_cancel_during_the_settle_wait_wins_over_the_child_error(caplog):
    worker = _Worker()
    state = {}

    async def scenario():
        async def failing():
            assert await asyncio.to_thread(worker.started.wait, 5)
            raise ValueError("child error")

        async def parent():
            await gather_settled(thread_pool_exec(worker), failing())

        task = asyncio.create_task(parent())
        assert await asyncio.to_thread(worker.started.wait, 5)
        await asyncio.sleep(0.05)  # the child error arrived; the parent waits for the worker
        task.cancel()
        await _spin(10)
        state["held"] = not task.done()
        worker.gate.set()
        return await _settle(task)

    with caplog.at_level(logging.WARNING):
        kind, _ = asyncio.run(scenario())
    assert kind == "cancelled"
    assert state["held"] is True
    assert any("a child raised while its caller was cancelled" in record.getMessage() for record in caplog.records)


def test_g6_a_child_that_cancels_itself_ends_the_gather_cancelled_after_the_siblings_ended():
    worker = _Worker()
    state = {}

    async def scenario():
        async def self_cancelling():
            assert await asyncio.to_thread(worker.started.wait, 5)
            raise asyncio.CancelledError()

        async def parent():
            try:
                await gather_settled(thread_pool_exec(worker), self_cancelling())
            except asyncio.CancelledError:
                state["worker_ended_when_parent_resumed"] = worker.ended.is_set()
                state["parent_cancelling"] = asyncio.current_task().cancelling()
                return "saw CancelledError"

        task = asyncio.create_task(parent())
        assert await asyncio.to_thread(worker.started.wait, 5)
        await asyncio.sleep(0.05)
        state["held"] = not task.done()
        worker.gate.set()
        return await _settle(task)

    assert asyncio.run(scenario()) == ("returned", "saw CancelledError")
    assert state == {"held": True, "worker_ended_when_parent_resumed": True, "parent_cancelling": 0}


def test_g7_a_later_sibling_error_does_not_replace_the_first_and_is_retrieved():
    import gc

    unretrieved = []

    async def scenario():
        asyncio.get_running_loop().set_exception_handler(lambda _loop, context: unretrieved.append(context.get("message")))

        async def first():
            raise ValueError("first")

        async def second():
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                raise RuntimeError("second, while being cancelled") from None

        second_task = asyncio.ensure_future(second())
        with pytest.raises(ValueError, match="first"):
            await gather_settled(first(), second_task)
        await asyncio.sleep(0)  # the sibling's done-callback may run one turn after the helper raised
        # asyncio's own flag for "this task's exception was never read" (it drives the report at collection)
        still_unread = second_task._log_traceback
        del second_task
        gc.collect()
        await asyncio.sleep(0)
        return still_unread

    assert asyncio.run(scenario()) is False
    assert unretrieved == []


def test_g16_a_child_that_fails_at_once_in_its_cancel_cleanup_is_still_logged(caplog):
    """The caller is cancelled and the child raises immediately while it handles that cancel. The child has ended
    when the caller wakes, before its done-callback ran; its error must still be logged."""

    async def scenario():
        started = asyncio.Event()

        async def child():
            started.set()
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                raise OSError("cleanup failed") from None

        async def parent():
            await gather_settled(child())

        task = asyncio.create_task(parent())
        await started.wait()
        task.cancel()
        return await _settle(task)

    with caplog.at_level(logging.WARNING):
        kind, _ = asyncio.run(scenario())
    assert kind == "cancelled"
    logged = [record for record in caplog.records if "a child raised while its caller was cancelled" in record.getMessage()]
    assert len(logged) == 1 and isinstance(logged[0].exc_info[1], OSError)


def test_g15_a_caller_cancel_reaches_a_child_before_that_child_runs_again():
    """A child is made runnable and the caller is cancelled in the same loop turn. The child must get the cancel
    before it runs (as with ``asyncio.gather``): a queued store write must not start after its owner was cancelled."""
    state = {"child_ran_on": False}

    async def scenario():
        go = asyncio.Event()
        waiting = asyncio.Event()

        async def child():
            waiting.set()
            await go.wait()
            state["child_ran_on"] = True

        async def parent():
            await gather_settled(child())

        task = asyncio.create_task(parent())
        await waiting.wait()
        go.set()  # the child is runnable now ...
        task.cancel()  # ... and the caller is cancelled before the loop runs it
        return await _settle(task)

    assert asyncio.run(scenario())[0] == "cancelled"
    assert state == {"child_ran_on": False}


def test_g9_caller_cancel_in_the_same_turn_as_a_child_error_wins():
    """A child cancels the parent and raises in the same loop turn: the parent ends cancelled, not with the child's
    error (an enclosing timeout must see its own cancel)."""

    async def scenario():
        parent_task = None

        async def failing():
            await asyncio.sleep(0)
            parent_task.cancel("caller")
            raise ValueError("child error")

        async def sibling():
            await asyncio.sleep(60)

        async def parent():
            await gather_settled(sibling(), failing())

        parent_task = asyncio.create_task(parent())
        return await _settle(parent_task)

    assert asyncio.run(scenario())[0] == "cancelled"


def test_g10_each_child_sees_exactly_one_cancel_and_finishes_its_cleanup():
    """On a caller cancel a quick sibling settles first; the slow child must not get a second cancel that would
    interrupt its cleanup."""
    state = {"cancels": 0, "cleanup_done": False}

    async def scenario():
        release = asyncio.Event()
        started = asyncio.Event()

        async def slow():
            started.set()
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                state["cancels"] += 1
                try:
                    await release.wait()  # cleanup that a second cancel would interrupt
                    state["cleanup_done"] = True
                except asyncio.CancelledError:
                    state["cancels"] += 1
                    raise
                raise

        async def quick():
            await asyncio.sleep(60)

        async def parent():
            await gather_settled(quick(), slow())

        task = asyncio.create_task(parent())
        await started.wait()
        task.cancel()
        await _spin(10)
        task.cancel()  # a second caller cancel is not passed on either
        await _spin(10)
        release.set()
        return await _settle(task)

    assert asyncio.run(scenario())[0] == "cancelled"
    assert state == {"cancels": 1, "cleanup_done": True}


def test_g11_a_late_caller_cancel_wins_over_a_child_that_cancelled_itself():
    worker = _Worker()

    async def scenario():
        async def self_cancelling():
            assert await asyncio.to_thread(worker.started.wait, 5)
            raise asyncio.CancelledError("self")

        async def parent():
            try:
                await gather_settled(thread_pool_exec(worker), self_cancelling())
            except asyncio.CancelledError as exc:
                return exc.args

        task = asyncio.create_task(parent())
        assert await asyncio.to_thread(worker.started.wait, 5)
        await asyncio.sleep(0.05)  # the child cancelled itself; the parent waits for the worker
        task.cancel("late caller")
        await _spin(10)
        worker.gate.set()
        return await _settle(task)

    assert asyncio.run(scenario()) == ("returned", ("late caller",))


def test_g12_without_cancel_on_error_the_sibling_runs_to_its_end_before_the_error_is_raised():
    state = {}

    async def scenario():
        release = asyncio.Event()
        failed = asyncio.Event()

        async def sibling():
            try:
                await release.wait()
                state["sibling_finished"] = True
            except asyncio.CancelledError:
                state["sibling_cancelled"] = True
                raise

        async def failing():
            failed.set()
            raise ValueError("first error")

        async def parent():
            await gather_settled(sibling(), failing(), cancel_on_error=False)

        task = asyncio.create_task(parent())
        await failed.wait()
        await _spin(10)
        state["held"] = not task.done()
        release.set()
        kind, exc = await _settle(task)
        return kind, str(exc)

    assert asyncio.run(scenario()) == ("raised", "first error")
    assert state == {"held": True, "sibling_finished": True}


def test_g13_without_cancel_on_error_a_caller_cancel_still_cancels_and_awaits_the_children():
    worker = _Worker()
    state = {}

    async def scenario():
        async def failing():
            assert await asyncio.to_thread(worker.started.wait, 5)
            raise ValueError("child error")

        async def parent():
            try:
                await gather_settled(thread_pool_exec(worker), failing(), cancel_on_error=False)
            finally:
                state["worker_ended_when_parent_resumed"] = worker.ended.is_set()

        task = asyncio.create_task(parent())
        assert await asyncio.to_thread(worker.started.wait, 5)
        await asyncio.sleep(0.05)  # the child error arrived; the parent waits for the worker to finish
        state["held_after_error"] = not task.done()
        task.cancel()
        await _spin(10)
        state["held_after_cancel"] = not task.done()
        worker.gate.set()
        return await _settle(task)

    assert asyncio.run(scenario())[0] == "cancelled"
    assert state == {"held_after_error": True, "held_after_cancel": True, "worker_ended_when_parent_resumed": True}


def test_g14_the_same_awaitable_twice_is_one_child():
    calls = []

    async def child():
        calls.append(1)
        return "once"

    async def scenario():
        coro = child()
        return await gather_settled(coro, coro)

    assert asyncio.run(scenario()) == ["once", "once"]
    assert calls == [1]


def test_g8_siblings_are_cancelled_on_the_first_error():
    """Unlike a default gather, the surviving siblings do not run on detached."""
    state = {}

    async def scenario():
        async def sibling():
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                state["sibling_cancelled"] = True
                raise

        async def failing():
            await asyncio.sleep(0)
            raise ValueError("boom")

        with pytest.raises(ValueError):
            await gather_settled(sibling(), failing())
        return dict(state)  # read before loop shutdown cancels leftovers

    assert asyncio.run(scenario()) == {"sibling_cancelled": True}
