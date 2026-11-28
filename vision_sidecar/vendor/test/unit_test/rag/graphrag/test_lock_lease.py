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
"""Owner-checked lease renewal for long GraphRAG write phases."""

import asyncio
import threading

import pytest

from rag.graphrag.general.extractor import GraphRAGExtractionError
from rag.graphrag.general.index import _RenewingLockLease, _new_graphrag_write_lock
from rag.graphrag.utils import _PERSISTENT_STORE_OPERATION_TRACKER, persistent_store_exec
import rag.utils.redis_conn as redis_conn_module
from rag.utils.redis_conn import RedisDistributedLock


def test_distributed_lock_renew_replaces_ttl_through_token_checked_lock():
    calls = []
    lock = object.__new__(RedisDistributedLock)
    lock.lock_key = "graphrag:test"
    lock.timeout = 1200
    lock.lock = type(
        "TokenCheckedLock",
        (),
        {"extend": lambda _self, seconds, replace_ttl=False: calls.append((seconds, replace_ttl)) or True},
    )()

    assert lock.renew() is True
    assert calls == [(1200, True)]


def test_renewal_prevents_a_concurrent_acquirer_after_original_expiry():
    async def scenario():
        loop = asyncio.get_running_loop()

        class ExpiringOwnedLock:
            timeout = 0.06

            def __init__(self):
                self.expires_at = loop.time() + self.timeout

            def renew(self):
                if loop.time() >= self.expires_at:
                    return False
                self.expires_at = loop.time() + self.timeout
                return True

            def competitor_acquire(self):
                return loop.time() >= self.expires_at

        lock = ExpiringOwnedLock()
        async with _RenewingLockLease(lock, "test lock", renewal_interval_seconds=0.01):
            await asyncio.sleep(0.15)
            assert lock.competitor_acquire() is False

    asyncio.run(scenario())


def test_lost_lease_cancels_the_writer_and_fails_closed():
    async def scenario():
        class LostLock:
            timeout = 1

            @staticmethod
            def renew():
                return False

        with pytest.raises(GraphRAGExtractionError, match="lost ownership"):
            async with _RenewingLockLease(LostLock(), "test lock", renewal_interval_seconds=0.01):
                await asyncio.sleep(60)

    asyncio.run(scenario())


def test_request_unique_graphrag_lock_tokens_cannot_evict_a_peer(monkeypatch):
    """Matching owner tokens are an acquire-time delete capability, not a label."""
    held = {}

    class _Connection:
        REDIS = object()

        @staticmethod
        def delete_if_equal(key, value):
            if held.get(key) != value:
                return False
            del held[key]
            return True

    class _Lock:
        def __init__(self, _redis, lock_key, *, timeout, blocking_timeout, thread_local):
            assert thread_local is False  # RC-284: the token must be visible on every worker thread
            self.lock_key = lock_key

        def acquire(self, *, token):
            if self.lock_key in held:
                return False
            held[self.lock_key] = token
            return True

    monkeypatch.setattr(redis_conn_module, "REDIS_CONN", _Connection())
    monkeypatch.setattr(redis_conn_module, "Lock", _Lock)

    owner = _new_graphrag_write_lock("kb-1", "subgraph:task-1:doc-1", timeout=1200)
    duplicate_delivery = _new_graphrag_write_lock("kb-1", "subgraph:task-1:doc-1", timeout=1200)

    assert owner.lock_value.startswith("subgraph:task-1:doc-1:")
    assert duplicate_delivery.lock_value.startswith("subgraph:task-1:doc-1:")
    assert owner.lock_value != duplicate_delivery.lock_value
    assert owner.acquire() is True
    assert duplicate_delivery.acquire() is False
    assert held[owner.lock_key] == owner.lock_value


def test_lost_lease_drains_a_submitted_store_write_before_caller_release():
    """Cancellation cannot release a write lease while its executor call runs."""

    async def scenario():
        loop = asyncio.get_running_loop()
        write_started = asyncio.Event()
        draining_started = asyncio.Event()
        renewal_failed = asyncio.Event()
        allow_write_to_finish = threading.Event()
        events = []

        class _LostLock:
            timeout = 1

            @staticmethod
            def renew():
                loop.call_soon_threadsafe(renewal_failed.set)
                return False

            @staticmethod
            def release():
                events.append("release")

        def blocked_store_delete():
            events.append("delete-start")
            loop.call_soon_threadsafe(write_started.set)
            assert allow_write_to_finish.wait(timeout=1)
            events.append("delete-finish")

        lease = _RenewingLockLease(_LostLock(), "test lock", renewal_interval_seconds=0.01)
        drain = lease._drain_persistent_store_operations

        async def record_drain_start():
            draining_started.set()
            return await drain()

        lease._drain_persistent_store_operations = record_drain_start

        async def finish_after_drain_starts():
            await write_started.wait()
            await renewal_failed.wait()
            await draining_started.wait()
            assert "release" not in events
            allow_write_to_finish.set()

        finisher = asyncio.create_task(finish_after_drain_starts())
        with pytest.raises(GraphRAGExtractionError, match="lost ownership"):
            async with lease:
                await persistent_store_exec(blocked_store_delete)
        _LostLock.release()
        await finisher
        assert events == ["delete-start", "delete-finish", "release"]

    asyncio.run(scenario())


def test_cancellation_keeps_renewing_while_a_submitted_store_write_drains():
    """An ordinary cancellation must not let the lease expire during drain."""

    async def scenario():
        loop = asyncio.get_running_loop()
        write_started = asyncio.Event()
        draining_started = asyncio.Event()
        renewed_during_drain = asyncio.Event()
        allow_write_to_finish = threading.Event()

        class _RenewedLock:
            timeout = 1

            @staticmethod
            def renew():
                loop.call_soon_threadsafe(renewed_during_drain.set)
                return True

        def blocked_store_delete():
            loop.call_soon_threadsafe(write_started.set)
            assert allow_write_to_finish.wait(timeout=1)

        lease = _RenewingLockLease(_RenewedLock(), "test lock", renewal_interval_seconds=0.01)
        drain = lease._drain_persistent_store_operations

        async def record_drain_start():
            draining_started.set()
            return await drain()

        lease._drain_persistent_store_operations = record_drain_start

        async def writer():
            async with lease:
                await persistent_store_exec(blocked_store_delete)

        task = asyncio.create_task(writer())
        await write_started.wait()
        task.cancel()
        await draining_started.wait()
        task.cancel()  # A second caller cancellation must not interrupt drain.
        await asyncio.wait_for(renewed_during_drain.wait(), timeout=0.2)
        allow_write_to_finish.set()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())


def test_rc244_owner_cancel_during_the_renewal_wait_reaches_the_caller():
    """RC-244 P7b (invariant 259): ``__aexit__`` cancels the renewal task and waits for it. When the renewal is
    inside ``thread_pool_exec``, that wait lasts until the renew call ends. A cancel aimed at the lease owner in
    that window must reach the owner's caller as CancelledError, and the store-operation tracking must still be
    reset. (With ownership also lost, the caller's cancel still wins: RC-263, the cells below.)"""
    renew_started = threading.Event()
    renew_gate = threading.Event()
    state = {}

    class _BlockingRenewLock:
        timeout = 1

        @staticmethod
        def renew():
            renew_started.set()
            state["released_by_sibling"] = renew_gate.wait(5)
            return True

    async def scenario():
        lease = _RenewingLockLease(_BlockingRenewLock(), "test lock", renewal_interval_seconds=0.01)
        drain = lease._drain_persistent_store_operations
        aexit_started = asyncio.Event()

        async def record_exit_start():
            aexit_started.set()
            return await drain()

        lease._drain_persistent_store_operations = record_exit_start

        async def owner():
            try:
                async with lease:
                    assert await asyncio.to_thread(renew_started.wait, 5)
                state["owner_completed"] = True
            finally:
                state["tracker_after_exit"] = _PERSISTENT_STORE_OPERATION_TRACKER.get()

        task = asyncio.create_task(owner())
        async with asyncio.timeout(5):
            await aexit_started.wait()
        for _ in range(3):
            await asyncio.sleep(0)  # the owner left its body and waits for the renewal task
        assert not task.done()
        task.cancel()
        for _ in range(3):
            await asyncio.sleep(0)
        state["held_after_cancel"] = not task.done()  # the owner waits for the renew call (code review F2)
        renew_gate.set()
        async with asyncio.timeout(10):
            await asyncio.wait({task})
        return task.cancelled()

    assert asyncio.run(scenario()) is True
    assert state.get("released_by_sibling") is True
    assert state["held_after_cancel"] is True
    assert "owner_completed" not in state
    assert state["tracker_after_exit"] is None


# ---------------------------------------------------------------------------
# RC-263 / RC-264: one cell per exit shape of ``_RenewingLockLease.__aexit__``.
# The lease cancels its own owner on a loss, so the cells separate that cancel
# from a caller's. Every gate is a bounded wait, so a broken lease fails a cell
# instead of hanging it.
# ---------------------------------------------------------------------------


class _GatedLock:
    """``renew`` succeeds until ``lose()`` is called; then ownership is lost."""

    timeout = 1

    def __init__(self):
        self._lost = threading.Event()
        self.lost_reported = threading.Event()

    def lose(self):
        self._lost.set()

    def renew(self):
        if self._lost.is_set():
            self.lost_reported.set()
            return False
        return True


def _new_lease(lock, callback=None):
    return _RenewingLockLease(lock, "test lock", callback, renewal_interval_seconds=0.005)


def _record_drain_start(lease):
    """Return an Event that is set when ``__aexit__`` starts draining."""
    started = asyncio.Event()
    drain = lease._drain_persistent_store_operations

    async def record():
        started.set()
        return await drain()

    lease._drain_persistent_store_operations = record
    return started


async def _wait_until(predicate, seconds=5.0):
    async with asyncio.timeout(seconds):
        while not predicate():
            await asyncio.sleep(0.002)


async def _outcome(task):
    """Settle ``task`` and return ``("cancelled", None)``, ``("raised", exc)`` or ``("returned", value)``."""
    async with asyncio.timeout(10):
        await asyncio.wait({task})
    if task.cancelled():
        return "cancelled", None
    if task.exception() is not None:
        return "raised", task.exception()
    return "returned", task.result()


class _BlockedWrite:
    """A store write that blocks in its worker until ``release()``."""

    def __init__(self, loop):
        self.started = asyncio.Event()
        self._gate = threading.Event()
        self._loop = loop

    def __call__(self):
        self._loop.call_soon_threadsafe(self.started.set)
        assert self._gate.wait(timeout=5)

    def release(self):
        self._gate.set()


def test_rc264_normal_exit_resets_the_tracking():
    """L1: a normal exit raises nothing and resets the store-operation tracker."""

    async def scenario():
        async with _new_lease(_GatedLock()) as lease:
            assert _PERSISTENT_STORE_OPERATION_TRACKER.get() is lease
            await asyncio.sleep(0.02)
        return _PERSISTENT_STORE_OPERATION_TRACKER.get(), asyncio.current_task().cancelling()

    assert asyncio.run(scenario()) == (None, 0)


def test_rc264_body_exception_propagates_and_resets_the_tracking():
    """L2: the body's own exception propagates unchanged."""

    async def scenario():
        with pytest.raises(ValueError, match="body failed"):
            async with _new_lease(_GatedLock()):
                await asyncio.sleep(0.02)
                raise ValueError("body failed")
        return _PERSISTENT_STORE_OPERATION_TRACKER.get()

    assert asyncio.run(scenario()) is None


def test_rc263_lost_lease_withdraws_its_own_cancel_request():
    """L4: a loss alone raises the lease error, and the lease's own cancel request is withdrawn from the owner."""

    async def scenario():
        lock = _GatedLock()
        lock.lose()
        state = {}

        async def owner():
            task = asyncio.current_task()
            try:
                async with _new_lease(lock):
                    await asyncio.sleep(60)
            except GraphRAGExtractionError as exc:
                state["error"] = str(exc)
            state["cancelling"] = task.cancelling()
            state["tracker"] = _PERSISTENT_STORE_OPERATION_TRACKER.get()
            await asyncio.sleep(0)  # a leaked cancel request would surface at the next await
            return "owner continued"

        kind, value = await _outcome(asyncio.create_task(owner()))
        return kind, value, state

    kind, value, state = asyncio.run(scenario())
    assert (kind, value) == ("returned", "owner continued")
    assert "lost ownership" in state["error"]
    assert state["cancelling"] == 0
    assert state["tracker"] is None


def test_rc263_lost_then_caller_cancel_during_the_drain_propagates_the_cancel():
    """L5: ownership is lost (the lease cancels its owner), then a caller cancels the owner while the lease drains a
    store write. The caller's cancel wins: CancelledError, with the loss as its cause."""

    async def scenario():
        lock = _GatedLock()
        write = _BlockedWrite(asyncio.get_running_loop())
        lease = _new_lease(lock)
        draining = _record_drain_start(lease)
        state = {}

        async def owner():
            try:
                async with lease:
                    await persistent_store_exec(write)
            except BaseException as exc:
                state["raised"] = exc
                raise
            finally:
                state["tracker"] = _PERSISTENT_STORE_OPERATION_TRACKER.get()

        task = asyncio.create_task(owner())
        async with asyncio.timeout(5):
            await write.started.wait()
            lock.lose()
            await draining.wait()  # the lease's own cancel unwound the body
        assert lease._lost_error is not None
        task.cancel()  # the caller's cancel
        await asyncio.sleep(0.01)
        state["held"] = not task.done()
        write.release()
        kind, _ = await _outcome(task)
        return kind, state

    kind, state = asyncio.run(scenario())
    assert state["held"] is True
    assert kind == "cancelled"
    assert isinstance(state["raised"], asyncio.CancelledError)
    assert state["tracker"] is None


def test_rc263_caller_cancel_then_loss_during_the_drain_propagates_the_cancel():
    """L6: a caller cancels the owner in the body; ownership is lost while the lease drains. Still CancelledError."""

    async def scenario():
        lock = _GatedLock()
        write = _BlockedWrite(asyncio.get_running_loop())
        lease = _new_lease(lock)
        draining = _record_drain_start(lease)

        async def owner():
            async with lease:
                await persistent_store_exec(write)

        task = asyncio.create_task(owner())
        async with asyncio.timeout(5):
            await write.started.wait()
            task.cancel()  # the caller's cancel
            await draining.wait()
        lock.lose()
        await _wait_until(lambda: lease._lost_error is not None)
        write.release()
        kind, _ = await _outcome(task)
        return kind

    assert asyncio.run(scenario()) == "cancelled"


def test_rc263_body_exception_then_loss_during_the_drain_raises_the_lease_error():
    """L8: the body raised X, then ownership is lost during the drain. No caller cancelled: the lease error wins,
    chained from X, and the owner is not left cancelled."""

    async def scenario():
        lock = _GatedLock()
        write = _BlockedWrite(asyncio.get_running_loop())
        lease = _new_lease(lock)
        draining = _record_drain_start(lease)
        state = {}

        async def owner():
            task = asyncio.current_task()
            try:
                async with lease:
                    pending_write = asyncio.ensure_future(persistent_store_exec(write))
                    state["pending_write"] = pending_write
                    await write.started.wait()
                    raise ValueError("body failed")
            except GraphRAGExtractionError as exc:
                state["cause"] = exc.__cause__
                state["cancelling"] = task.cancelling()
                return "lease error"

        task = asyncio.create_task(owner())
        async with asyncio.timeout(5):
            await draining.wait()
        lock.lose()
        await _wait_until(lambda: lease._lost_error is not None)
        write.release()
        kind, value = await _outcome(task)
        await asyncio.wait({state["pending_write"]})
        return kind, value, state

    kind, value, state = asyncio.run(scenario())
    assert (kind, value) == ("returned", "lease error")
    assert isinstance(state["cause"], ValueError)
    assert state["cancelling"] == 0


def test_rc263_enclosing_timeout_not_expired_sees_the_lease_error():
    """L9: a loss under an enclosing ``asyncio.timeout`` that has not expired raises the lease error."""

    async def scenario():
        lock = _GatedLock()
        lock.lose()
        with pytest.raises(GraphRAGExtractionError, match="lost ownership"):
            async with asyncio.timeout(30):
                async with _new_lease(lock):
                    await asyncio.sleep(60)
        return asyncio.current_task().cancelling()

    assert asyncio.run(scenario()) == 0


def test_rc263_enclosing_timeout_expiry_plus_loss_is_a_timeout():
    """L10: an enclosing ``asyncio.timeout`` expires (a caller cancel) and ownership is lost during the drain. The
    timeout must see its own CancelledError and convert it: TimeoutError, not the lease error. This also needs the
    lease to withdraw its own cancel request, or the timeout would not convert."""

    async def scenario():
        lock = _GatedLock()
        write = _BlockedWrite(asyncio.get_running_loop())
        lease = _new_lease(lock)
        draining = _record_drain_start(lease)

        async def owner():
            try:
                async with asyncio.timeout(0.05):
                    async with lease:
                        await persistent_store_exec(write)
            except TimeoutError:
                return "TimeoutError", asyncio.current_task().cancelling()

        task = asyncio.create_task(owner())
        async with asyncio.timeout(5):
            await draining.wait()  # the timeout fired and unwound the body
        lock.lose()
        await _wait_until(lambda: lease._lost_error is not None)
        write.release()
        return await _outcome(task)

    assert asyncio.run(scenario()) == ("returned", ("TimeoutError", 0))


def test_rc263_inner_timeout_expiry_plus_loss_raises_the_lease_error():
    """L15: a timeout INSIDE the lease body expires and withdraws its own cancel request before the lease exits;
    ownership is lost meanwhile. No caller cancel is left, so the lease error wins (a retry wrapper inside the
    lease must not go on under a lost lease)."""

    async def scenario():
        lock = _GatedLock()
        lease = _new_lease(lock)
        unwinding = asyncio.Event()

        async def owner():
            async with lease:
                try:
                    async with asyncio.timeout(0.02):
                        try:
                            await asyncio.sleep(60)
                        finally:
                            unwinding.set()
                            # still inside the timeout scope while the loss lands
                            await asyncio.shield(_wait_until(lambda: lease._lost_error is not None))
                except TimeoutError:
                    pass

        task = asyncio.create_task(owner())
        async with asyncio.timeout(5):
            await unwinding.wait()
        lock.lose()
        return await _outcome(task)

    kind, value = asyncio.run(scenario())
    assert kind == "raised"
    assert isinstance(value, GraphRAGExtractionError)


def test_rc263_a_cancel_handled_before_entry_is_not_taken_for_a_caller_cancel():
    """L16: the owner handled a cancel before it entered the lease (its cancel count stays at 1). A later loss alone
    is still the lease error: the count is compared with its value at entry, not with zero."""

    async def scenario():
        lock = _GatedLock()
        lock.lose()
        entered = asyncio.Event()

        async def owner():
            task = asyncio.current_task()
            try:
                entered.set()
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                pass  # handled, not withdrawn
            try:
                async with _new_lease(lock):
                    await asyncio.sleep(60)
            except GraphRAGExtractionError:
                return "lease error", task.cancelling()

        task = asyncio.create_task(owner())
        await entered.wait()
        task.cancel()
        return await _outcome(task)

    assert asyncio.run(scenario()) == ("returned", ("lease error", 1))


def test_rc264_progress_callback_failure_still_cancels_the_owner(caplog):
    """L11a: the progress callback raises while the loss is reported. The owner is still cancelled (it must not keep
    writing unfenced), the lease error is raised, the tracker is reset and the callback failure is logged."""

    seen = {}

    async def scenario():
        owner = asyncio.current_task()

        def failing_callback(msg=""):
            seen["owner_cancel_requested_before_the_callback"] = owner.cancelling() > 0
            raise RuntimeError("progress backend down")

        lock = _GatedLock()
        lock.lose()
        try:
            async with asyncio.timeout(5):  # an owner that is never cancelled would sit in the sleep
                async with _new_lease(lock, failing_callback):
                    await asyncio.sleep(60)
        except GraphRAGExtractionError as exc:
            return str(exc), _PERSISTENT_STORE_OPERATION_TRACKER.get()

    with caplog.at_level("ERROR"):
        message, tracker = asyncio.run(scenario())
    assert "lost ownership" in message
    assert tracker is None
    assert seen == {"owner_cancel_requested_before_the_callback": True}
    assert any("progress callback failed" in record.getMessage() for record in caplog.records)


def test_rc264_progress_callback_user_stop_ends_the_owner_as_cancelled_task():
    """L11b: the progress callback raises ``TaskCanceledException`` (a user stop) while the loss is reported. The
    owner is cancelled and the stop signal is what leaves the lease, chained from the loss; the tracker is reset."""
    from common.exceptions import TaskCanceledException

    def stopping_callback(msg=""):
        raise TaskCanceledException("Task has been canceled.")

    async def scenario():
        lock = _GatedLock()
        lock.lose()
        try:
            async with asyncio.timeout(5):
                async with _new_lease(lock, stopping_callback):
                    await asyncio.sleep(60)
        except TaskCanceledException as exc:
            return exc.__cause__, _PERSISTENT_STORE_OPERATION_TRACKER.get(), asyncio.current_task().cancelling()

    cause, tracker, cancelling = asyncio.run(scenario())
    assert isinstance(cause, GraphRAGExtractionError)
    assert tracker is None
    assert cancelling == 0


def test_rc263_body_user_stop_then_loss_during_the_drain_stays_a_user_stop():
    """L17: the body raised ``TaskCanceledException`` (a user stop) and ownership is lost while the lease drains.
    The stop is what leaves the lease, so the executor ends the task as cancelled, not as failed."""
    from common.exceptions import TaskCanceledException

    async def scenario():
        lock = _GatedLock()
        write = _BlockedWrite(asyncio.get_running_loop())
        lease = _new_lease(lock)
        draining = _record_drain_start(lease)
        state = {}

        async def owner():
            try:
                async with lease:
                    state["pending_write"] = asyncio.ensure_future(persistent_store_exec(write))
                    await write.started.wait()
                    raise TaskCanceledException("Task has been canceled.")
            except TaskCanceledException:
                return "user stop", asyncio.current_task().cancelling(), _PERSISTENT_STORE_OPERATION_TRACKER.get()

        task = asyncio.create_task(owner())
        async with asyncio.timeout(5):
            await draining.wait()
        lock.lose()
        await _wait_until(lambda: lease._lost_error is not None)
        write.release()
        outcome = await _outcome(task)
        await asyncio.wait({state["pending_write"]})
        return outcome

    assert asyncio.run(scenario()) == ("returned", ("user stop", 0, None))


def _lease_with_failing_renewal_task():
    """A lease whose renewal task ends with an Exception (the loss report itself fails)."""
    lock = _GatedLock()
    lock.lose()
    lease = _new_lease(lock)

    def broken_report(error):
        raise RuntimeError("renewal task blew up")

    lease._fail_closed = broken_report
    return lease


def test_rc264_failed_renewal_task_does_not_replace_a_caller_cancel(caplog):
    """L12: the renewal task ended with an Exception and the owner is unwinding a caller cancel. The CancelledError
    propagates, the tracker is reset, and the renewal failure is logged instead of raised."""

    async def scenario():
        lease = _lease_with_failing_renewal_task()
        state = {}

        async def owner():
            try:
                async with lease:
                    await asyncio.sleep(60)
            finally:
                state["tracker"] = _PERSISTENT_STORE_OPERATION_TRACKER.get()

        task = asyncio.create_task(owner())
        await _wait_until(lambda: lease._renewal_task is not None and lease._renewal_task.done())
        task.cancel()
        kind, _ = await _outcome(task)
        return kind, state

    with caplog.at_level("ERROR"):
        kind, state = asyncio.run(scenario())
    assert kind == "cancelled"
    assert state["tracker"] is None
    assert any("renewal task for test lock failed" in record.getMessage() for record in caplog.records)


def test_rc264_failed_renewal_task_fails_closed_and_resets_the_tracking():
    """L13: the renewal task ended with an Exception and the body exits normally. Renewal stopped, so the lease is
    not proven: the lease error is raised (not the renewal task's exception) and the tracker is reset."""

    async def scenario():
        lease = _lease_with_failing_renewal_task()
        try:
            async with lease:
                await _wait_until(lambda: lease._renewal_task.done())
        except GraphRAGExtractionError as exc:
            return str(exc), type(exc.__cause__), _PERSISTENT_STORE_OPERATION_TRACKER.get()

    message, cause_type, tracker = asyncio.run(scenario())
    assert "renewal of test lock failed" in message
    assert tracker is None
