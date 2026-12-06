"""RC-261: a Redis lease held across long work is renewed, and its loss stops the work (rag/utils/lock_lease.py).

Cells (what the renewal answers x what the owner is doing):
  T1  renewals succeed, body runs past several intervals      -> renewed each interval, body completes
  T2  a renewal answers False while the body awaits            -> body cancelled, LockLeaseLost, nothing after runs
  T3  a renewal raises                                         -> the same as a loss
  T4  loss while the body is inside thread_pool_exec           -> LockLeaseLost only after the worker ended
  T5  caller cancel, no loss                                   -> CancelledError, renewal stopped
  T6  caller cancel AND loss                                   -> CancelledError (the caller's), cancel count intact
  T7  loss inside asyncio.timeout                              -> LockLeaseLost, not TimeoutError; the count is back
  T8  after the block                                          -> no further renewal
  T9  body exception, no loss                                  -> propagates unchanged
  T10 a real valkey Lock (thread-local token)                  -> the lease's renewal succeeds: it runs on the loop thread
  T11 the default interval                                     -> a third of the lock's timeout
  T12 caller cancel pending (undelivered) at entry, then loss  -> CancelledError at entry, the body never starts
  T13 the entry renewal answers False or raises                -> LockLeaseLost, the body never starts, no task left
"""

import asyncio
import threading
import time

import pytest
from valkey.lock import Lock

from common.misc_utils import thread_pool_exec
from rag.utils.lock_lease import LockLeaseLost, RenewingLockLease

_TICK = 0.02


class _Lock:
    """Answers each renewal from ``script`` (then True); records the thread of every call."""

    timeout = 30

    def __init__(self, *script):
        self.script = list(script)
        self.calls = 0
        self.threads = set()

    def renew(self):
        self.calls += 1
        self.threads.add(threading.get_ident())
        answer = self.script.pop(0) if self.script else True
        if isinstance(answer, Exception):
            raise answer
        return answer


def _lease(lock):
    return RenewingLockLease(lock, "test lock", renewal_interval_seconds=_TICK)


@pytest.mark.asyncio
async def test_t1_t8_the_lease_is_renewed_while_the_body_runs_and_not_after():
    lock = _Lock()
    async with _lease(lock) as lease:
        await asyncio.sleep(_TICK * 6)
    assert lock.calls >= 3 and not lease.lost
    assert lock.threads == {threading.get_ident()}, "renewals run on the loop thread"
    calls = lock.calls
    await asyncio.sleep(_TICK * 4)
    assert lock.calls == calls, "T8: no renewal after the block"


@pytest.mark.parametrize("answer", [False, RuntimeError("redis down")], ids=["T2-false", "T3-raises"])
@pytest.mark.asyncio
async def test_t2_t3_a_failed_renewal_stops_the_body_and_raises_lease_lost(answer):
    lock = _Lock(True, True, answer)  # the entry proof, one interval, then the failure
    after = []
    with pytest.raises(LockLeaseLost, match="test lock"):
        async with _lease(lock):
            await asyncio.sleep(1)
            after.append("the body went on")
    assert after == [] and lock.calls == 3
    assert asyncio.current_task().cancelling() == 0, "the lease withdrew its own cancel request"


@pytest.mark.asyncio
async def test_t4_a_loss_during_an_executor_call_surfaces_after_the_worker_ended():
    lock = _Lock(True, False)
    ended = []

    def worker():
        time.sleep(_TICK * 5)
        ended.append(time.monotonic())

    with pytest.raises(LockLeaseLost):
        async with _lease(lock):
            await thread_pool_exec(worker)
    assert ended, "the block was left only after the worker ended"


@pytest.mark.asyncio
async def test_t5_a_caller_cancel_without_a_loss_propagates_as_cancelled():
    lock = _Lock()
    started = asyncio.Event()

    async def owner():
        async with _lease(lock):
            started.set()
            await asyncio.sleep(1)

    task = asyncio.create_task(owner())
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    calls = lock.calls
    await asyncio.sleep(_TICK * 4)
    assert lock.calls == calls


@pytest.mark.asyncio
async def test_t6_a_caller_cancel_takes_precedence_over_a_loss():
    lock = _Lock(True, False)
    started = asyncio.Event()
    seen = {}

    async def owner():
        try:
            async with _lease(lock):
                started.set()
                try:
                    await asyncio.sleep(1)
                except asyncio.CancelledError:
                    # The lease's cancel arrived; the caller's arrives while the body unwinds.
                    await asyncio.shield(asyncio.sleep(_TICK * 2))
                    raise
        finally:
            seen["cancelling"] = asyncio.current_task().cancelling()

    task = asyncio.create_task(owner())
    await started.wait()
    await asyncio.sleep(_TICK * 1.5)  # the lease has cancelled its owner
    task.cancel()  # the caller's cancel
    with pytest.raises(asyncio.CancelledError):
        await task
    assert seen["cancelling"] == 1, "only the caller's request is left"


@pytest.mark.asyncio
async def test_t12_a_cancel_pending_at_entry_is_not_turned_into_a_loss():
    """The astra schedule: the owner enters with a caller's cancel requested but not delivered; it reaches the
    body inside an executor call, the lease is lost while the worker drains, and the exit must not report the
    loss in place of the caller's cancel. The entry checkpoint delivers the cancel before the body starts."""
    lock = _Lock(True, False)
    started = []

    async def owner():
        asyncio.current_task().cancel()  # requested, not yet delivered
        async with _lease(lock):
            started.append("body")
            await thread_pool_exec(time.sleep, _TICK * 5)

    task = asyncio.create_task(owner())
    with pytest.raises(asyncio.CancelledError):
        await task
    assert started == [] and lock.calls == 0


@pytest.mark.asyncio
async def test_t7_a_loss_inside_a_timeout_is_not_reported_as_a_timeout():
    lock = _Lock(True, False)
    with pytest.raises(LockLeaseLost):
        async with asyncio.timeout(5):
            async with _lease(lock):
                await asyncio.sleep(1)
    assert asyncio.current_task().cancelling() == 0


@pytest.mark.asyncio
async def test_t9_a_body_exception_propagates_unchanged():
    with pytest.raises(ValueError, match="boom"):
        async with _lease(_Lock()):
            raise ValueError("boom")


class _Script:
    def __call__(self, keys=None, args=None, client=None):
        return 1


class _Server:
    """The valkey calls a Lock makes, answered as an owning server would."""

    def register_script(self, script):
        return _Script()

    def set(self, name, token, nx=False, px=None):
        return True

    def get_encoder(self):
        return type("Encoder", (), {"encode": staticmethod(lambda value: value.encode() if isinstance(value, str) else value)})()


class _RealTokenLock:
    """``RedisDistributedLock.renew`` over a real ``valkey.lock.Lock``, whose token is thread-local."""

    timeout = 30

    def __init__(self):
        self.lock = Lock(_Server(), "rc261", timeout=self.timeout, blocking_timeout=1)
        assert self.lock.acquire(token="owner")

    def renew(self):
        return bool(self.lock.extend(self.timeout, replace_ttl=True))


@pytest.mark.asyncio
async def test_t10_the_renewal_reaches_a_thread_local_token():
    lock = _RealTokenLock()
    # The control: the same renewal from an executor thread cannot see the token.
    with pytest.raises(AttributeError):
        await thread_pool_exec(lock.renew)
    async with _lease(lock) as lease:
        await asyncio.sleep(_TICK * 4)
    assert not lease.lost


@pytest.mark.asyncio
async def test_t11_the_default_interval_is_a_third_of_the_lock_timeout(monkeypatch):
    lock = _Lock()
    lock.timeout = 0.09
    async with RenewingLockLease(lock, "test lock"):
        await asyncio.sleep(0.2)
    assert 3 <= lock.calls <= 8


@pytest.mark.parametrize("answer", [False, RuntimeError("redis down")], ids=["false", "raises"])
@pytest.mark.asyncio
async def test_t13_ownership_is_proved_before_the_body_starts(answer):
    """sol r2: the lock was acquired before the entry checkpoint; a loop stalled there for longer than the
    lease has lost it. The body must not start on a lock it cannot renew."""
    lock = _Lock(answer)
    started = []
    with pytest.raises(LockLeaseLost, match="was not started"):
        async with _lease(lock):
            started.append("body")
    assert started == [] and lock.calls == 1
    await asyncio.sleep(_TICK * 3)
    assert lock.calls == 1, "no renewal task was left behind"
