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
"""Call-kind labels and the per-turn trace sink (invariant 231, Commit I).

Telemetry only. The answer path names each LLM call it makes (``call_kind``) at
the caller, before any task is created, so ``asyncio`` children inherit it.
``LLMBundle._report_usage`` reads the label; a call outside every scope reads
``other`` (a defect to classify, never hidden).

``turn_trace`` is an optional per-turn record sink. Production installs nothing,
so every ``trace_record`` call is a no-op; the evidence-unit harness installs a
``TurnTrace`` to read route labels, spec keys, partitions and per-call records.
"""

import contextvars
from contextlib import contextmanager

DEFAULT_CALL_KIND = "other"

llm_call_kind: contextvars.ContextVar = contextvars.ContextVar("ragflow_llm_call_kind", default=DEFAULT_CALL_KIND)
llm_call_attrs: contextvars.ContextVar = contextvars.ContextVar("ragflow_llm_call_attrs", default=None)


def current_call_kind() -> str:
    return llm_call_kind.get()


@contextmanager
def call_kind(kind: str, **attrs):
    """Label the LLM calls made inside this block (and in tasks created inside it)."""
    token = llm_call_kind.set(kind)
    attrs_token = llm_call_attrs.set(attrs or None)
    try:
        yield
    finally:
        llm_call_attrs.reset(attrs_token)
        llm_call_kind.reset(token)


class _KindScopedStream:
    """Async iterator that sets the call kind around each step of a streamed call
    only, so the label never leaks into the consumer between yields."""

    def __init__(self, kind: str, iterator, attrs: dict):
        self._kind = kind
        self._iterator = iterator
        self._attrs = attrs

    def __aiter__(self):
        return self

    async def __anext__(self):
        with call_kind(self._kind, **self._attrs):
            return await self._iterator.__anext__()

    async def aclose(self):
        close = getattr(self._iterator, "aclose", None)
        if close is not None:
            with call_kind(self._kind, **self._attrs):
                await close()


def call_kind_stream(kind: str, iterator, **attrs):
    return _KindScopedStream(kind, iterator, attrs)


class TurnTrace:
    """Per-turn record sink the harness installs; records are plain dicts."""

    def __init__(self):
        self.records: list[dict] = []

    def add(self, record_type: str, fields: dict) -> None:
        self.records.append({"type": record_type, **fields})

    def of_type(self, record_type: str) -> list[dict]:
        return [record for record in self.records if record["type"] == record_type]


turn_trace: contextvars.ContextVar = contextvars.ContextVar("ragflow_turn_trace", default=None)


def trace_enabled() -> bool:
    return turn_trace.get() is not None


def trace_record(record_type: str, **fields) -> None:
    """Add one record to the installed turn trace; a no-op when none is installed."""
    trace = turn_trace.get()
    if trace is None:
        return
    trace.add(record_type, fields)
