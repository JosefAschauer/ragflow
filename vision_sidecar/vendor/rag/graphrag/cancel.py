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
"""Cancellation for GraphRAG work: the Redis marker PLUS the durable task row.

The marker (`{task_id}-cancel`) is written with `REDIS_CONN.set`'s default
one-hour TTL, while a provider-outage wait can legitimately run for hours (the
default is six). Both stop paths leave a durable record: pause keeps the row
at `progress=-1` (`delete_index(wipe=False)`), and wipe DELETES the row —
the only deletion of a GraphRAG task row anywhere. A check reading only the
marker lets a paused-or-wiped build resume extraction once the marker expires
— writing graph rows while the task is stopped (or its artifacts already
deleted) (invariant #75, codex review 2026-08-10).

Every GraphRAG module imports `has_canceled` from HERE, never from
`api.db.services.task_service`, so all in-flight checks — index phase gates,
per-chunk extractor loops, entity resolution, community reports — share the
durable semantics.
"""

import logging

from api.db.db_models import DB
from api.db.services.task_service import TaskService
from api.db.services.task_service import has_canceled as redis_marker_present


def _read_task_progress(task_id: str):
    """(found, progress) for the task row, with DB errors RAISED.

    Not `TaskService.get_by_id`: that helper swallows query failures into
    `(False, None)`, which cannot tell "the wipe path deleted this row" apart
    from a transient blip. This read is strict so the caller can.
    """
    with DB.connection_context():
        row = TaskService.model.get_or_none(TaskService.model.id == task_id)
    return (row is not None, getattr(row, "progress", None))


def durably_stopped(task_id: str) -> bool:
    """True when the durable record says the task was stopped.

    Two durable stop states, both deliberate: `progress < 0` (the pause path
    keeps the row) and a MISSING row (the only deletion of a GraphRAG task
    row is the wipe path in `delete_index` — task "reuse" reuses chunks, never
    the row id). A row that cannot be READ answers False: cancelling a
    healthy multi-hour build on a transient blip is the worse direction, the
    marker still covers the first hour, and the next poll retries.
    """
    try:
        found, progress = _read_task_progress(task_id)
    except Exception:
        logging.warning("GraphRAG cancel check: could not read task %s; treating it as not stopped", task_id, exc_info=True)
        return False
    if not found:
        return True
    return (progress or 0) < 0


def has_canceled(task_id: str) -> bool:
    """Drop-in replacement for `task_service.has_canceled` on GraphRAG paths."""
    if not task_id:
        return False
    return redis_marker_present(task_id) or durably_stopped(task_id)
