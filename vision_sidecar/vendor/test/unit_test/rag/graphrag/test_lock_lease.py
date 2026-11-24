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
        def __init__(self, _redis, lock_key, *, timeout, blocking_timeout):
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
    reset. (With ownership also lost, ``_lost_error`` takes precedence, as before RC-244.)"""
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
