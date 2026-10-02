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
"""Durable GraphRAG cancellation, invariant #75 (codex review 2026-08-10).

The Redis cancel marker (`{task_id}-cancel`) is written with the default
one-hour TTL, while a provider-outage wait can legitimately run for hours.
Pause writes `progress=-1` to the task row (`delete_index(wipe=False)`); wipe
DELETES the row. Both are durable stop records, and every GraphRAG cancel
check must consult them through `rag.graphrag.cancel.has_canceled` —
otherwise a paused-or-wiped build silently resumes extraction once the marker
expires, writing graph rows for a stopped task.
"""

import ast
import pathlib
import types

import pytest

from common.exceptions import TaskCanceledException
from rag.graphrag import cancel as graphrag_cancel
from rag.graphrag.general import index as graphrag_index

_GRAPHRAG_PY = pathlib.Path("rag/graphrag")


def _stub_marker(monkeypatch, present: bool):
    monkeypatch.setattr(graphrag_cancel, "redis_marker_present", lambda _task_id: present)


def _stub_task_row(monkeypatch, row):
    """row: a SimpleNamespace (found), None (wiped — row deleted), or an
    Exception instance (the read itself fails)."""
    def fake_read(_task_id):
        if isinstance(row, Exception):
            raise row
        return (row is not None), getattr(row, "progress", None)

    monkeypatch.setattr(graphrag_cancel, "_read_task_progress", fake_read)


def test_a_paused_task_stays_cancelled_after_the_redis_marker_expires(monkeypatch):
    """Marker gone, row at progress=-1: in-flight work must still stop."""
    _stub_marker(monkeypatch, present=False)
    _stub_task_row(monkeypatch, types.SimpleNamespace(progress=-1))

    assert graphrag_cancel.has_canceled("task-1") is True
    with pytest.raises(TaskCanceledException):
        graphrag_index._has_cancel_and_exit("task-1", "cancelled while waiting")


def test_a_running_task_is_not_cancelled(monkeypatch):
    _stub_marker(monkeypatch, present=False)
    _stub_task_row(monkeypatch, types.SimpleNamespace(progress=0.42))

    assert graphrag_cancel.has_canceled("task-1") is False
    graphrag_index._has_cancel_and_exit("task-1", "must not fire")


def test_the_redis_marker_remains_the_fast_path(monkeypatch):
    """A live marker cancels even when the row still reads as running."""
    _stub_marker(monkeypatch, present=True)
    _stub_task_row(monkeypatch, types.SimpleNamespace(progress=0.42))

    assert graphrag_cancel.has_canceled("task-1") is True


def test_a_wiped_task_stays_cancelled_after_the_redis_marker_expires(monkeypatch):
    """The wipe path DELETES the task row — the only deletion of a GraphRAG
    task row anywhere — so a missing row is a definitive stop, not a blip.
    This is the upstream hole (`delete_index` deletes unconditionally since
    #14238) that the marker's one-hour TTL left open past expiry."""
    _stub_marker(monkeypatch, present=False)
    _stub_task_row(monkeypatch, None)

    assert graphrag_cancel.has_canceled("task-1") is True
    with pytest.raises(TaskCanceledException):
        graphrag_index._has_cancel_and_exit("task-1", "wiped mid-build")


def test_a_read_error_does_not_cancel_a_healthy_build(monkeypatch, caplog):
    """Fail open on a DB blip: cancelling a healthy multi-hour build on a
    transient failure is the worse direction, and it must be loud, never
    silently swallowed. The marker still covers the first hour; the next poll
    retries."""
    _stub_marker(monkeypatch, present=False)
    _stub_task_row(monkeypatch, RuntimeError("connection reset"))

    with caplog.at_level("WARNING"):
        assert graphrag_cancel.has_canceled("task-1") is False
    assert "could not read task" in caplog.text


def test_an_empty_task_id_never_queries_anything(monkeypatch):
    monkeypatch.setattr(
        graphrag_cancel,
        "redis_marker_present",
        lambda _task_id: pytest.fail("the marker must not be read for an empty task id"),
    )
    assert graphrag_cancel.has_canceled("") is False
    graphrag_index._has_cancel_and_exit("", "must not fire")


def test_every_graphrag_module_uses_the_durable_cancel_check():
    """Structural pin for invariant #75: no GraphRAG module may import the
    marker-only `has_canceled` from task_service — that import shape is exactly
    how the one-hour-TTL hole re-enters (round-2 codex review: the extractors
    kept their own marker-only checks after the index gate was fixed)."""
    offenders = []
    for path in _GRAPHRAG_PY.rglob("*.py"):
        if path.name == "cancel.py":
            continue
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "api.db.services.task_service":
                for alias in node.names:
                    if alias.name == "has_canceled":
                        offenders.append(f"{path}:{node.lineno}")
    assert not offenders, f"marker-only cancel imports: {offenders}"
