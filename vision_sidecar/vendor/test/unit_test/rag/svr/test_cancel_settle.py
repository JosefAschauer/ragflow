"""PINNING (RC-41): a task cancelled by a DIRECT `raise TaskCanceledException` (embedding, vision insert, GraphRAG
stages) skipped `set_progress`, so its row kept its last progress (0.95 in production). `_sync_progress` treated it as
unfinished and the parse endpoint refused the document forever. The executor loop's cancel branch now settles the
row to -1 while it is still non-terminal, keeping the task log, and still acks the message when the settle fails.

Shapes: cancel with a non-terminal row (settled, log kept); cancel whose row is already terminal (no-op, 1.0 and -1
untouched); settle raising (ack still runs); normal completion (no settle). That a -1 row is then picked up by
`_sync_progress` is pinned in test/unit_test/api/db/services/test_get_unfinished_docs.py.
"""
import sys
import types
import warnings

warnings.filterwarnings("ignore")
sys.modules.setdefault("xgboost", types.ModuleType("xgboost"))

import asyncio

import pytest
from peewee import SqliteDatabase

from api.db.db_models import Task
from common.exceptions import TaskCanceledException
from rag.svr import task_executor


class _Msg:
    def __init__(self):
        self.acked = 0

    def ack(self):
        self.acked += 1


class _FakeTaskService:
    def __init__(self, rows=1, raise_on_settle=False):
        self.calls = []
        self._rows = rows
        self._raise = raise_on_settle

    def settle_stalled_task(self, task_id, msg, append=False):
        self.calls.append((task_id, msg, append))
        if self._raise:
            raise RuntimeError("db down")
        return self._rows


def _run(monkeypatch, outcome, fake_ts):
    msg = _Msg()
    task = {"id": "t1", "task_type": "", "doc_id": "d1", "dataflow_id": "x"}

    async def collect():
        return msg, task

    async def run_refactored_task(*_a, **_k):
        if outcome is not None:
            raise outcome

    monkeypatch.setenv("TE_RUN_MODE", "0")
    monkeypatch.setattr(task_executor, "collect", collect)
    monkeypatch.setattr(task_executor.TaskManager, "run_refactored_task", run_refactored_task)
    monkeypatch.setattr(task_executor, "TaskService", fake_ts)
    return asyncio.run(task_executor.handle_task()), msg


def test_a_direct_cancel_settles_the_row_and_acks(monkeypatch):
    fake = _FakeTaskService(rows=1)
    done, msg = _run(monkeypatch, TaskCanceledException("stop"), fake)
    assert done is True and msg.acked == 1
    assert len(fake.calls) == 1
    task_id, text, append = fake.calls[0]
    assert task_id == "t1" and append is True and text.endswith("Task has been canceled. [Canceled]")


def test_a_cancel_on_an_already_terminal_row_is_a_noop(monkeypatch):
    fake = _FakeTaskService(rows=0)
    done, msg = _run(monkeypatch, TaskCanceledException("stop"), fake)
    assert done is True and msg.acked == 1 and len(fake.calls) == 1


def test_a_failing_settle_still_acks(monkeypatch):
    fake = _FakeTaskService(raise_on_settle=True)
    done, msg = _run(monkeypatch, TaskCanceledException("stop"), fake)
    assert done is True and msg.acked == 1 and len(fake.calls) == 1


def test_a_completed_task_is_not_settled(monkeypatch):
    fake = _FakeTaskService()
    done, msg = _run(monkeypatch, None, fake)
    assert done is True and msg.acked == 1 and fake.calls == []


@pytest.fixture()
def sqlite_db():
    db = SqliteDatabase(":memory:")
    with db.bind_ctx([Task]):
        db.create_tables([Task])
        try:
            yield db
        finally:
            db.close()


def _mk_task(task_id, progress, log):
    Task.create(id=task_id, doc_id="d1", from_page=0, to_page=1, task_type="", progress=progress,
                progress_msg=log, retry_count=0, digest="", chunk_ids="")


@pytest.mark.parametrize("progress,settled", [(0, True), (0.95, True), (1, False), (-1, False)])
def test_settle_appends_to_the_log_only_on_a_non_terminal_row(sqlite_db, progress, settled):
    from api.db.services.task_service import TaskService

    _mk_task("t1", progress, "10:00:00 Generate 12 chunks")
    rows = TaskService.settle_stalled_task("t1", "10:05:00 Task has been canceled. [Canceled]", append=True)
    row = Task.get_by_id("t1")
    if settled:
        assert rows == 1 and row.progress == -1
        assert row.progress_msg == "10:00:00 Generate 12 chunks\n10:05:00 Task has been canceled. [Canceled]"
    else:
        assert rows == 0 and row.progress == progress and row.progress_msg == "10:00:00 Generate 12 chunks"


@pytest.mark.parametrize("log", [None, "", "  \n"])
def test_settle_with_append_on_an_empty_log_writes_the_cancel_line(sqlite_db, log):
    from api.db.services.task_service import TaskService

    _mk_task("t1", 0.5, log)
    assert TaskService.settle_stalled_task("t1", "10:05:00 canceled", append=True) == 1
    assert Task.get_by_id("t1").progress_msg == "10:05:00 canceled"


def test_settle_with_append_on_a_missing_row_is_a_noop(sqlite_db):
    from api.db.services.task_service import TaskService

    assert TaskService.settle_stalled_task("gone", "10:05:00 canceled", append=True) == 0


def test_settle_without_append_replaces_the_log(sqlite_db):
    """The orphan reaper's call keeps its behaviour."""
    from api.db.services.task_service import TaskService

    _mk_task("t1", 0.5, "old")
    assert TaskService.settle_stalled_task("t1", "reaped") == 1
    assert Task.get_by_id("t1").progress_msg == "reaped"
