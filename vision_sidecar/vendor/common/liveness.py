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
"""Producer liveness for silent work (invariant 199).

A streaming chat answer is produced in a detached task and relayed to the client; the relay cancels a producer that
stays silent too long. Grounding, non-stream answers, verifier calls and retrieval emit nothing while they work, so
each such unit reports here when it ends, and the relay counts the report as activity. A non-stream call that reads
its provider as a stream (the RC-144 guarded attempt, the qwq branch) or runs tool rounds reports per decoded chunk
(per yielded delta on the qwq branch) and per round reply and tool batch (RC-243, invariant 258), so its unit is the gap between those, not the whole call.
SSE comment lines are not chunks: a provider that sends only comments still reports nothing. The reporter is a
ContextVar: it is installed by the producer and reaches everything it awaits, including worker threads started
with ``thread_pool_exec`` (which copies the context). Without a reporter every call is a no-op.
"""

import contextvars
import functools
import inspect
from contextlib import contextmanager
from typing import Callable

_reporter: contextvars.ContextVar[Callable[[], None] | None] = contextvars.ContextVar("ragflow_producer_liveness", default=None)


def report_liveness() -> None:
    """Tell the installed reporter that a unit of silent work has ended."""
    reporter = _reporter.get()
    if reporter is not None:
        reporter()


@contextmanager
def liveness_reporter(callback: Callable[[], None]):
    """Install *callback* as the reporter for the enclosed work."""
    token = _reporter.set(callback)
    try:
        yield
    finally:
        _reporter.reset(token)


def reports_liveness(fn):
    """Report liveness when the wrapped coroutine function returns or raises."""
    if not inspect.iscoroutinefunction(fn):
        raise TypeError(f"reports_liveness wraps coroutine functions, not {fn!r}")

    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        try:
            return await fn(*args, **kwargs)
        finally:
            report_liveness()

    wrapper.__reports_liveness__ = True
    return wrapper
