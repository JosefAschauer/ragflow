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
"""RC-267 U8 (invariant 291; N-A, V2, V3): the settle gate on the transition into DONE.

SQLite stands in for MySQL (the locking reads become plain reads; their SQL and index use are checked on the lab
MySQL). Cells: equal stamps -> DONE; a bump committed before the gate -> FAIL with the purge; a re-parse between the
settle read and the gate (run changed, or new unfinished rows) -> nothing written; additive-row (RAPTOR) documents
keep today's outcome; the DONE hooks run only when the write matched; a lock error rolls back (periodic loop) or is
retried and then raised (virtual document, executor-side settle)."""

import inspect
import warnings
from types import SimpleNamespace

warnings.filterwarnings("ignore")

import peewee  # noqa: E402
import pytest  # noqa: E402
from peewee import SqliteDatabase  # noqa: E402

from api.db import FileType, db_models  # noqa: E402
from api.db.db_models import Document, Knowledgebase, Task  # noqa: E402
from api.db.services import document_service  # noqa: E402
from api.db.services.document_service import DocumentService, SettleGateLockError  # noqa: E402
from common.constants import TaskStatus  # noqa: E402

DONE, RUNNING, FAIL = TaskStatus.DONE.value, TaskStatus.RUNNING.value, TaskStatus.FAIL.value


@pytest.fixture()
def db(monkeypatch, tmp_path):
    sqlite = SqliteDatabase(str(tmp_path / "rc267_u8.db"))

    def _refuse(*_a, **_k):
        raise AssertionError("test reached the configured database server")

    monkeypatch.setattr(db_models.DB, "connect", _refuse)
    sqlite.lock_clauses = []

    def _record_lock(self, for_update=True, *_a, **_k):
        # SQLite has no row locks: record which clause each locking read asked for, then read plainly.
        sqlite.lock_clauses.append((self.model.__name__, for_update))
        return self

    monkeypatch.setattr(peewee.Select, "for_update", _record_lock)
    monkeypatch.setattr(document_service, "DB", sqlite)
    models = [Document, Knowledgebase, Task]
    with sqlite.bind_ctx(models):
        sqlite.create_tables(models)
        Knowledgebase.create(id="kb1", tenant_id="t1", name="kb", embd_id="e", created_by="u", vision_generation=1)
        Document.create(id="d1", kb_id="kb1", parser_id="naive", type="pdf", created_by="u", name="d.pdf", location="d.pdf",
                        size=1, suffix="pdf", run=RUNNING, progress=0.5)
        try:
            yield sqlite
        finally:
            sqlite.close()


def _task(tid, progress=1.0, stamp=1, task_type=""):
    Task.create(id=tid, doc_id="d1", progress=progress, task_type=task_type, vision_generation=stamp)


def _info():
    return {"run": DONE, "progress": 1, "progress_msg": "parsed"}


def test_equal_stamps_settle_done(db):
    _task("t1")
    _task("t2")
    assert DocumentService._settle_done_gate("d1", RUNNING, _info()) == ("done", None)
    assert Document.get_by_id("d1").run == DONE


def test_a_bump_before_the_gate_is_stale_and_writes_nothing_inside(db):
    _task("t1", stamp=1)
    _task("t2", stamp=0)  # queued before the bump
    assert DocumentService._settle_done_gate("d1", RUNNING, _info()) == ("stale", ([0, 1], 1))
    assert Document.get_by_id("d1").run == RUNNING


def test_a_run_change_since_the_settle_read_writes_nothing(db):
    _task("t1")
    Document.update(run=FAIL).where(Document.id == "d1").execute()  # e.g. a cancel or a FAIL settle in between
    assert DocumentService._settle_done_gate("d1", RUNNING, _info()) == ("changed", None)
    assert Document.get_by_id("d1").run == FAIL


def test_a_reparse_with_new_unfinished_rows_is_not_settled_done(db):
    """N-A: the settle read saw finished tasks; a re-parse replaced them with a new unfinished one before the gate.
    The gate decides from the rows it reads under the document lock."""
    _task("t-new", progress=0.0)
    assert DocumentService._settle_done_gate("d1", RUNNING, _info()) == ("changed", None)
    assert Document.get_by_id("d1").run == RUNNING


def test_additive_failed_row_keeps_the_parse_done(db):
    # RC-45: every ingestion row complete, a failed RAPTOR row: the parse stands (today's outcome).
    _task("t1")
    _task("r1", progress=-1, task_type="raptor", stamp=0)
    assert DocumentService._settle_done_gate("d1", RUNNING, _info()) == ("done", None)


def test_only_ingestion_stamps_are_compared(db):
    # A KB-level/additive row's stamp is informational: an old raptor stamp does not fail the parse.
    _task("t1", stamp=1)
    _task("r1", progress=1.0, task_type="raptor", stamp=0)
    assert DocumentService._settle_done_gate("d1", RUNNING, _info()) == ("done", None)


def test_the_gate_refuses_to_nest(db):
    # Inside an outer transaction its locks would be held until the outer commit, and its reads see the outer snapshot.
    with db.atomic():
        with pytest.raises(RuntimeError, match="outermost"):
            DocumentService._settle_done_gate("d1", RUNNING, _info())


def test_lock_order_is_document_then_dataset_then_tasks(db, monkeypatch):
    order = []
    for name in ("_gate_lock_document", "_gate_share_dataset", "_gate_task_rows"):
        real = getattr(DocumentService, name).__func__
        monkeypatch.setattr(DocumentService, name, classmethod(lambda cls, key, _r=real, _n=name: order.append(_n) or _r(cls, key)))
    _task("t1")
    DocumentService._settle_done_gate("d1", RUNNING, _info())
    assert order == ["_gate_lock_document", "_gate_share_dataset", "_gate_task_rows"]


def test_the_gate_locks_the_document_for_update_and_shares_the_dataset(db):
    _task("t1")
    DocumentService._settle_done_gate("d1", RUNNING, _info())
    assert db.lock_clauses == [("Document", True), ("Knowledgebase", "FOR SHARE")]


# --- _settle_into_done ----------------------------------------------------------------------------------------

def _doc(doc_type="pdf"):
    return SimpleNamespace(id="d1", kb_id="kb1", type=doc_type)


def test_stale_ends_fail_through_the_purge(db, monkeypatch):
    _task("t1", stamp=0)
    purged = []
    monkeypatch.setattr(DocumentService, "_purge_document_chunks", classmethod(lambda cls, doc, tenant: purged.append((doc.id, tenant)) or True))
    monkeypatch.setattr(DocumentService, "reset_chunk_counts", classmethod(lambda cls, *a: True))
    monkeypatch.setattr(document_service.KnowledgebaseService, "get_by_id", classmethod(lambda cls, kb: (True, SimpleNamespace(tenant_id="t1"))))
    assert DocumentService._settle_into_done(_doc(), RUNNING, _info()) is False
    row = Document.get_by_id("d1")
    assert row.run == FAIL and row.progress == -1 and "vision settings changed" in row.progress_msg
    assert purged == [("d1", "t1")]


def test_stale_fail_write_is_conditional_on_the_run_it_read(db, monkeypatch):
    """The FAIL write runs outside the gate; a run change in between (here a user cancel during the purge) wins."""
    _task("t1", stamp=0)

    def _purge(cls, doc, tenant):
        Document.update(run=TaskStatus.CANCEL.value).where(Document.id == "d1").execute()
        return False

    monkeypatch.setattr(DocumentService, "_purge_document_chunks", classmethod(_purge))
    monkeypatch.setattr(document_service.KnowledgebaseService, "get_by_id", classmethod(lambda cls, kb: (True, SimpleNamespace(tenant_id="t1"))))
    assert DocumentService._settle_into_done(_doc(), RUNNING, _info()) is False
    assert Document.get_by_id("d1").run == TaskStatus.CANCEL.value


def test_a_lock_error_rolls_back_and_the_next_cycle_retries(db, monkeypatch):
    def _deadlock(cls, doc_id):
        raise peewee.OperationalError(1213, "Deadlock found")

    monkeypatch.setattr(DocumentService, "_gate_share_dataset", classmethod(lambda cls, kb: _deadlock(cls, kb)))
    _task("t1")
    assert DocumentService._settle_into_done(_doc(), RUNNING, _info()) is False
    assert Document.get_by_id("d1").run == RUNNING


def test_a_virtual_document_is_retried_in_place_and_then_raises(db, monkeypatch):
    calls = []

    def _deadlock(cls, kb):
        calls.append(kb)
        raise peewee.OperationalError(1205, "Lock wait timeout exceeded")

    import tenacity

    monkeypatch.setattr(DocumentService, "_gate_share_dataset", classmethod(_deadlock))
    monkeypatch.setattr(tenacity.nap, "time", SimpleNamespace(sleep=lambda _s: None), raising=False)
    monkeypatch.setattr("time.sleep", lambda _s: None)
    _task("t1")
    with pytest.raises(SettleGateLockError):
        DocumentService._settle_into_done(_doc(FileType.VIRTUAL.value), RUNNING, _info(), immediate=True)
    assert len(calls) == 3


def test_a_normal_document_on_the_executor_side_is_retried_then_left_for_the_loop(db, monkeypatch):
    calls = []

    def _deadlock(cls, kb):
        calls.append(kb)
        raise peewee.OperationalError(1205, "Lock wait timeout exceeded")

    monkeypatch.setattr(DocumentService, "_gate_share_dataset", classmethod(_deadlock))
    monkeypatch.setattr("time.sleep", lambda _s: None)
    _task("t1")
    assert DocumentService._settle_into_done(_doc(), RUNNING, _info(), immediate=True) is False
    assert len(calls) == 3


# --- _sync_progress routes the transition and runs hooks only after a matched write ----------------------------

def _sync(monkeypatch, *, stored_run, gate_result, tasks):
    hooks = []
    gate_calls = []
    monkeypatch.setattr(document_service.TaskService if hasattr(document_service, "TaskService") else __import__("api.db.services.task_service", fromlist=["TaskService"]).TaskService,
                        "query", classmethod(lambda cls, **_k: tasks))
    doc = SimpleNamespace(id="d1", kb_id="kb1", run=stored_run, progress=0.5, type="pdf")
    monkeypatch.setattr(DocumentService, "get_by_id", classmethod(lambda cls, _id: (True, doc)))
    monkeypatch.setattr(DocumentService, "_settle_into_done", classmethod(lambda cls, d, run, info, immediate=False: gate_calls.append((run, info["run"], immediate)) or gate_result))
    monkeypatch.setattr(DocumentService, "_maybe_queue_visual_graph", classmethod(lambda cls, d: hooks.append("vg")))
    monkeypatch.setattr(DocumentService, "_maybe_queue_artifact_enrichment", classmethod(lambda cls, d, doc: hooks.append("enrich")))
    monkeypatch.setattr(document_service, "get_queue_length", lambda _p: 0)
    raw = inspect.unwrap(DocumentService._sync_progress)
    raw(DocumentService, [{"id": "d1", "kb_id": "kb1", "process_begin_at": __import__("datetime").datetime.now()}])
    return gate_calls, hooks


def _t(progress=1.0, task_type=""):
    return SimpleNamespace(task_type=task_type, progress=progress, progress_msg="", priority=0)


def test_sync_routes_the_transition_into_done_through_the_gate(db, monkeypatch):
    gate_calls, hooks = _sync(monkeypatch, stored_run=RUNNING, gate_result=True, tasks=[_t()])
    assert gate_calls == [(RUNNING, DONE, False)]
    assert hooks == ["vg", "enrich"]


def test_sync_runs_no_hooks_when_the_gate_did_not_write(db, monkeypatch):
    gate_calls, hooks = _sync(monkeypatch, stored_run=RUNNING, gate_result=False, tasks=[_t()])
    assert gate_calls and hooks == []


def test_sync_revisit_of_a_done_document_does_not_use_the_gate_and_never_overwrites_a_reparse(db, monkeypatch):
    Document.update(run=RUNNING).where(Document.id == "d1").execute()  # a re-parse flipped it after the read
    gate_calls, hooks = _sync(monkeypatch, stored_run=DONE, gate_result=True, tasks=[_t()])
    assert gate_calls == [] and hooks == []
    assert Document.get_by_id("d1").run == RUNNING


def test_sync_a_running_document_is_not_gated(db, monkeypatch):
    gate_calls, _hooks = _sync(monkeypatch, stored_run=RUNNING, gate_result=True, tasks=[_t(progress=0.3)])
    assert gate_calls == []


def test_immediate_settle_passes_the_flag(db, monkeypatch):
    gate_calls = []
    monkeypatch.setattr(DocumentService, "_sync_progress", classmethod(lambda cls, docs, immediate=False: gate_calls.append(immediate)))
    inspect.unwrap(DocumentService.update_progress_immediately)(DocumentService, [{"id": "d1"}])
    assert gate_calls == [True]


@pytest.mark.parametrize("cell", [
    ([_t()], True),
    ([_t(0.5)], False),
    ([_t(-1)], False),
    ([_t(), _t(-1, "raptor")], True),
    ([_t(-1), _t(1.0, "raptor")], False),
    ([_t(1.0, "raptor")], True),
    ([_t(1.0, "artifact_enrichment")], False),
    ([_t(), _t(0.0, "artifact_enrichment")], True),
])
def test_computes_done_matches_the_settle_rules(cell):
    tasks, expected = cell
    assert DocumentService._computes_done(tasks) is expected
