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
"""A renewed Redis lease for work that can outlive the lock's timeout (RC-261).

``RedisDistributedLock`` is a lease: it expires after ``timeout`` seconds whether or not its holder is done.
A holder whose work can take longer must renew it, and must stop when it can no longer prove ownership;
otherwise a second holder enters while the first still writes.
"""

import asyncio
import logging

from common.misc_utils import cancel_and_wait


class LockLeaseLost(RuntimeError):
    """The holder can no longer prove it owns the lock; the work under it was stopped."""


class RenewingLockLease:
    """Keep an ACQUIRED ``RedisDistributedLock`` alive while the ``async with`` body runs; fail closed on loss.

        await lock.spin_acquire()
        try:
            async with RenewingLockLease(lock, "navigation tree lock of dataset X"):
                ...                      # the work; a lost lease cancels it at its next await
        finally:
            lock.release()               # token-checked, so safe after a loss too

    - **Renewal runs on the event loop thread.** Each renewal is one short, token-checked Redis call, as in the
      visual-graph lease. (The token is no longer thread-local since RC-284, so a renewal from a worker thread
      would also prove ownership; the loop thread keeps the renewal ordered with the body's awaits.)
    - **Loss** (a renewal answers False, or raises): the body's task is cancelled, and leaving the block raises
      :class:`LockLeaseLost`. A body inside ``thread_pool_exec`` is released only when its worker has ended
      (RC-244), so nothing after the block runs under a live worker; the worker's own call cannot be recalled.
    - **A caller's cancel takes precedence** over a loss: it propagates as ``CancelledError``, and the lease's own
      cancel request is withdrawn first, so an enclosing ``asyncio.timeout`` still sees only its own.
    - An event loop blocked for longer than the lease cannot renew; the next renewal then finds the lock gone and
      fails closed.
    """

    def __init__(self, lock, label: str, renewal_interval_seconds: float | None = None):
        self._lock = lock
        self._label = label
        self._interval = renewal_interval_seconds
        self._owner_task: asyncio.Task | None = None
        self._renewal_task: asyncio.Task | None = None
        self._owner_cancelling_at_enter = 0
        self._owner_cancel_sent = False
        self._lost: LockLeaseLost | None = None

    @property
    def lost(self) -> bool:
        return self._lost is not None

    async def __aenter__(self):
        # A cancellation checkpoint. A caller's cancel that is requested but not yet delivered would be
        # counted into the baseline below and, if the lease is lost as well, lose its precedence at exit
        # (astra review). It is delivered here instead, before the body starts; the holder's own
        # ``finally`` releases the lock.
        await asyncio.sleep(0)
        # Prove ownership before the body starts (sol r2): the lock was acquired before the checkpoint,
        # and a loop that stalled there for longer than the lease has already lost it to another holder.
        # This also gives the body a full lease to its first interval.
        try:
            owned = bool(self._lock.renew())
        except Exception as exc:
            raise LockLeaseLost(f"could not renew {self._label} ({exc!r}); the work under it was not started") from exc
        if not owned:
            raise LockLeaseLost(f"lost ownership of {self._label}; the work under it was not started")
        self._owner_task = asyncio.current_task()
        self._owner_cancelling_at_enter = self._owner_task.cancelling()
        self._renewal_task = asyncio.create_task(self._renew_loop())
        return self

    def _fail_closed(self, reason: str) -> None:
        self._lost = LockLeaseLost(f"{reason}; the work under it was stopped")
        logging.error("lock lease: %s", self._lost)
        if not self._owner_cancel_sent:
            self._owner_cancel_sent = self._owner_task.cancel()

    async def _renew_loop(self) -> None:
        interval = self._interval
        if interval is None:
            interval = max(0.05, float(self._lock.timeout) / 3.0)
        while True:
            await asyncio.sleep(interval)
            try:
                renewed = bool(self._lock.renew())
            except Exception as exc:
                self._fail_closed(f"could not renew {self._label} ({exc!r})")
                return
            if not renewed:
                self._fail_closed(f"lost ownership of {self._label}")
                return

    async def __aexit__(self, exc_type, exc, traceback):
        caller_cancelled = False
        try:
            await cancel_and_wait(self._renewal_task)
        except asyncio.CancelledError:
            # A cancel aimed at the owner while it waited; raised below, after the lease's own
            # cancel request is withdrawn.
            caller_cancelled = True
        except Exception as renewal_exc:
            # The renewal stopped without a verdict: ownership is not proven.
            logging.exception("lock lease: the renewal of %s failed", self._label)
            if self._lost is None:
                self._lost = LockLeaseLost(f"the renewal of {self._label} failed ({renewal_exc!r}); the work under it was stopped")
        unwinding_cancel = bool(exc_type and issubclass(exc_type, asyncio.CancelledError))
        if self._owner_cancel_sent:
            # Withdraw the lease's own request: the count left is the callers' alone.
            self._owner_cancel_sent = False
            self._owner_task.uncancel()
        if self._lost is not None:
            if self._owner_task.cancelling() > self._owner_cancelling_at_enter:
                logging.warning("lock lease: %s; a caller cancel takes precedence", self._lost)
                if unwinding_cancel:
                    return False
                raise asyncio.CancelledError() from self._lost
            raise self._lost from exc
        if caller_cancelled and not unwinding_cancel:
            raise asyncio.CancelledError
        return False
