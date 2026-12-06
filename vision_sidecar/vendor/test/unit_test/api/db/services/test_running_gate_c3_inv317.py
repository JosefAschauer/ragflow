#
#  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
"""C3 (invariant 317): a stale settle tick never leaves a reset document RUNNING with no rows.

The reset writes UNSTART and deletes the task rows in one transaction. A settle tick that read the rows before that
commit computes RUNNING; its write is now a CAS on the ``run`` it read (any stored value but UNSTART and FAIL), and a
stored UNSTART goes through the RUNNING gate (document locked, rows re-read, RUNNING only while a settle row exists).
Cells: (a)/(b) stored UNSTART with the rows gone -> nothing written; (c) stored RUNNING, ``run`` moved to UNSTART ->
nothing; (d) stored DONE with an additive row in flight, ``run`` moved -> nothing; positive controls: a connector-window
settle (stored UNSTART, rows present) through the executor's immediate settle writes RUNNING, and an unchanged RUNNING
document still gets its progress write; FAIL stays the plain write (pre-existing, G3/S2-1). Pin 2: the DONE gate
refuses a document whose rows are gone. SQLite stands in for MySQL; the locking reads are recorded, not taken."""

import datetime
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
from api.db.services.task_service import TaskService  # noqa: E402
from common.constants import TaskStatus  # noqa: E402

UNSTART, RUNNING, DONE, FAIL = TaskStatus.UNSTART.value, TaskStatus.RUNNING.value, TaskStatus.DONE.value, TaskStatus.FAIL.value


@pytest.fixture()
def db(monkeypatch, tmp_path):
    sqlite = SqliteDatabase(str(tmp_path / "c3_inv317.db"))

    def _refuse(*_a, **_k):
        raise AssertionError("test reached the configured database server")

    monkeypatch.setattr(db_models.DB, "connect", _refuse)
    sqlite.lock_clauses = []

    def _record_lock(self, for_update=True, *_a, **_k):
        sqlite.lock_clauses.append((self.model.__name__, for_update))
        return self

    monkeypatch.setattr(peewee.Select, "for_update", _record_lock)
    monkeypatch.setattr(document_service, "DB", sqlite)
    models = [Document, Knowledgebase, Task]
    with sqlite.bind_ctx(models):
        sqlite.create_tables(models)
        Knowledgebase.create(id="kb1", tenant_id="t1", name="kb", embd_id="e", created_by="u", vision_generation=1)
        Document.create(id="d1", kb_id="kb1", parser_id="naive", type="pdf", created_by="u", name="d.pdf", location="d.pdf",
                        size=1, suffix="pdf", run=UNSTART, progress=0)
        try:
            yield sqlite
        finally:
            sqlite.close()


def _row(tid, progress, task_type=""):
    Task.create(id=tid, doc_id="d1", progress=progress, task_type=task_type, vision_generation=1)


def _t(progress, task_type=""):
    return SimpleNamespace(task_type=task_type, progress=progress, progress_msg="", priority=0)


def _set_run(run):
    Document.update(run=run).where(Document.id == "d1").execute()


def _sync(monkeypatch, *, stored_run, rows_read, immediate=False, doc_type="pdf"):
    """One settle pass: ``rows_read`` is what the tick's row read returned (possibly before the reset's commit),
    ``stored_run`` what its document read returned; the database holds the current state."""
    monkeypatch.setattr(TaskService, "query", classmethod(lambda cls, **_k: rows_read))
    doc = SimpleNamespace(id="d1", kb_id="kb1", run=stored_run, progress=0.0, type=doc_type)
    monkeypatch.setattr(DocumentService, "get_by_id", classmethod(lambda cls, _id: (True, doc)))
    monkeypatch.setattr(DocumentService, "_maybe_queue_visual_graph", classmethod(lambda cls, d: None))
    monkeypatch.setattr(DocumentService, "_maybe_queue_artifact_enrichment", classmethod(lambda cls, d, doc: None))
    monkeypatch.setattr(document_service, "get_queue_length", lambda _p: 0)
    raw = inspect.unwrap(DocumentService._sync_progress)
    raw(DocumentService, [{"id": "d1", "kb_id": "kb1", "process_begin_at": datetime.datetime.now()}], immediate=immediate)
    return Document.get_by_id("d1")


# --- stored UNSTART: the RUNNING gate -------------------------------------------------------------------------------

@pytest.mark.parametrize("label", ["a-already-unstart", "b-reset-between-row-and-document-read"])
def test_a_stale_running_tick_over_a_completed_reset_writes_nothing(db, monkeypatch, label):
    # The tick's row read saw an in-flight row; the reset then committed (UNSTART, rows deleted).
    doc = _sync(monkeypatch, stored_run=UNSTART, rows_read=[_t(0.5)])
    assert doc.run == UNSTART and doc.progress == 0


@pytest.mark.parametrize("immediate", [False, True], ids=["periodic", "executor-immediate"])
def test_a_connector_window_settle_still_writes_running(db, monkeypatch, immediate):
    # Positive control: rows inserted before the RUNNING stamp, the tick (or the executor's settle) stamps it.
    _row("t1", 0.3)
    doc = _sync(monkeypatch, stored_run=UNSTART, rows_read=[_t(0.3)], immediate=immediate)
    assert doc.run == RUNNING


def test_the_running_gate_ignores_artifact_enrichment_rows(db, monkeypatch):
    _row("e1", 0.0, "artifact_enrichment")
    assert DocumentService._settle_running_gate("d1", {"run": RUNNING}) is False
    assert Document.get_by_id("d1").run == UNSTART


def test_the_running_gate_writes_only_over_unstart(db):
    _row("t1", 0.3)
    _set_run(DONE)
    assert DocumentService._settle_running_gate("d1", {"run": RUNNING}) is False
    assert Document.get_by_id("d1").run == DONE


def test_the_running_gate_locks_only_the_document(db):
    _row("t1", 0.3)
    assert DocumentService._settle_running_gate("d1", {"run": RUNNING}) is True
    assert db.lock_clauses == [("Document", True)]  # no task-row lock: no cycle with the reset's lock order


def test_the_running_gate_refuses_to_nest(db):
    with db.atomic():
        with pytest.raises(RuntimeError):
            DocumentService._settle_running_gate("d1", {"run": RUNNING})


def _deadlock(*_a, **_k):
    raise peewee.OperationalError(1205, "Lock wait timeout exceeded")


def test_a_running_gate_lock_error_is_left_for_the_next_cycle(db, monkeypatch):
    monkeypatch.setattr(DocumentService, "_gate_lock_document", classmethod(lambda cls, doc_id: _deadlock()))
    assert DocumentService._settle_into_running(SimpleNamespace(id="d1", type="pdf"), {"run": RUNNING}) is False


def test_a_virtual_document_running_gate_retries_in_place_then_raises(db, monkeypatch):
    calls = []
    monkeypatch.setattr(DocumentService, "_gate_lock_document", classmethod(lambda cls, doc_id: calls.append(doc_id) or _deadlock()))
    monkeypatch.setattr("time.sleep", lambda _s: None)
    with pytest.raises(SettleGateLockError):
        DocumentService._settle_into_running(SimpleNamespace(id="d1", type=FileType.VIRTUAL.value), {"run": RUNNING}, immediate=True)
    assert len(calls) == 3


# --- other stored values: the CAS on the run read -------------------------------------------------------------------

def test_c_stored_running_with_run_moved_to_unstart_writes_nothing(db, monkeypatch):
    doc = _sync(monkeypatch, stored_run=RUNNING, rows_read=[_t(0.5)])
    assert doc.run == UNSTART and doc.progress == 0


def test_d_stored_done_with_an_additive_row_in_flight_and_run_moved_writes_nothing(db, monkeypatch):
    doc = _sync(monkeypatch, stored_run=DONE, rows_read=[_t(1.0), _t(0.4, "raptor")])
    assert doc.run == UNSTART and doc.progress == 0


def test_an_unchanged_running_document_still_gets_its_progress_write(db, monkeypatch):
    _set_run(RUNNING)
    doc = _sync(monkeypatch, stored_run=RUNNING, rows_read=[_t(0.5), _t(1.0)])
    assert doc.run == RUNNING and doc.progress == pytest.approx(0.75)


def test_a_stored_fail_keeps_the_plain_write(db, monkeypatch):
    # Pre-existing, not closed by C3 (G3 / sol r2 S2-1): FAIL cannot tell a reset from a concurrent purge.
    doc = _sync(monkeypatch, stored_run=FAIL, rows_read=[_t(0.5)])
    assert doc.run == RUNNING


def test_9b_a_stale_failed_tick_over_a_committed_reset_ends_fail_as_today(db, monkeypatch):
    # Pin 9b, the accepted pre-existing outcome (G3, registered, recoverable: reparse_blocked admits FAIL without
    # rows): the tick read only -1 ingestion rows before the reset's commit and the document after it, so it purges
    # and writes FAIL over UNSTART. The purge and the dataset read are stubs (the stores are production).
    purges = []
    monkeypatch.setattr(document_service.KnowledgebaseService, "get_by_id", classmethod(lambda cls, _id: (True, SimpleNamespace(tenant_id="t1"))))
    monkeypatch.setattr(DocumentService, "_purge_document_chunks", classmethod(lambda cls, doc, tenant: purges.append(doc.id) or True))
    monkeypatch.setattr(DocumentService, "reset_chunk_counts", classmethod(lambda cls, *_a: None))
    doc = _sync(monkeypatch, stored_run=UNSTART, rows_read=[_t(-1), _t(-1)])
    assert purges == ["d1"] and doc.run == FAIL


# --- pin 2: the DONE gate over a reset document ---------------------------------------------------------------------

def test_the_done_gate_refuses_a_document_whose_rows_the_reset_deleted(db):
    _set_run(RUNNING)
    assert DocumentService._settle_done_gate("d1", RUNNING, {"run": DONE, "progress": 1})[0] == "changed"
    assert Document.get_by_id("d1").run == RUNNING
