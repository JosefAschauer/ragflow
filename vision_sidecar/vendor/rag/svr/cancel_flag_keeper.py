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
"""Keep the cancel flag of every task a live executor holds from expiring (RC-442, invariant 307).

A cancel writer sets `{id}-cancel` with a one-hour TTL, and the executor reads it only at its cancel checks. A phase
with no check that outlasts the TTL used to lose the cancel. While `handle_task` holds a task id, a daemon thread
re-arms `EXPIRE key ttl` for it every interval. EXPIRE on a missing key is a no-op, so renewal never creates a flag.

The thread never awaits and owns its own client (socket timeouts, no retry), so a blocked event loop, a stalled
reaper or a reconnect of the shared `REDIS_CONN` cannot delay or break it, and it never touches that shared client.
"""

import contextlib
import logging
import threading
from typing import Callable

DEFAULT_INTERVAL_SECONDS = 30.0


def make_keeper_client(params: dict, timeout: float):
    """A client owned by the keeper: one socket timeout bounds connect and each read, and no retry repeats it."""
    import valkey
    from valkey.backoff import NoBackoff
    from valkey.retry import Retry

    return valkey.StrictRedis(
        **params,
        socket_timeout=timeout,
        socket_connect_timeout=timeout,
        retry_on_timeout=False,
        retry=Retry(NoBackoff(), 0),
    )


class CancelFlagKeeper:
    def __init__(self, key_fn: Callable[[str], str], ttl: int, client_factory: Callable[[], object],
                 interval: float = DEFAULT_INTERVAL_SECONDS):
        self._key_fn = key_fn
        self._ttl = int(ttl)
        self._client_factory = client_factory
        self.interval = float(interval)
        self._lock = threading.Lock()
        self._holders: dict[str, int] = {}
        self._client = None

    # Holder count: one entry per held id, removed at zero. No I/O here; it runs on the event loop.
    def hold(self, task_id: str) -> None:
        with self._lock:
            self._holders[task_id] = self._holders.get(task_id, 0) + 1

    def release(self, task_id: str) -> None:
        with self._lock:
            count = self._holders.get(task_id)
            if count is None:
                logging.warning("CancelFlagKeeper: release of %s, which is not held; ignored", task_id)
                return
            if count <= 1:
                del self._holders[task_id]
            else:
                self._holders[task_id] = count - 1

    def held(self) -> list:
        with self._lock:
            return list(self._holders)

    @contextlib.contextmanager
    def holding(self, task_id: str):
        self.hold(task_id)
        try:
            yield
        finally:
            self.release(task_id)

    def _drop_client(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            try:
                client.close()
            except Exception:
                logging.debug("CancelFlagKeeper: closing the dropped client failed", exc_info=True)

    def tick(self) -> int:
        """Re-arm the flag of every held id; return how many flags existed. Never raises."""
        ids = self.held()
        if not ids:
            return 0
        try:
            if self._client is None:
                self._client = self._client_factory()
            with self._client.pipeline(transaction=False) as pipe:
                for task_id in ids:
                    pipe.expire(self._key_fn(task_id), self._ttl)
                results = pipe.execute()
            return sum(1 for r in results if r)
        except Exception as e:
            logging.warning("CancelFlagKeeper: renewal of %d held task(s) failed: %s", len(ids), e)
            self._drop_client()
            return 0

    def run(self, stop: threading.Event) -> None:
        while not stop.wait(self.interval):
            self.tick()
        self._drop_client()

    def start(self, stop: threading.Event) -> threading.Thread:
        thread = threading.Thread(target=self.run, args=(stop,), name="cancel-flag-keeper", daemon=True)
        thread.start()
        return thread
