"""PINNING: get_unfinished_docs must re-include a doc whose ingestion tasks all settled to -1
even when its run label is still RUNNING (the cancel-drop path writes the task row to -1 directly,
bypassing TaskService.update_progress's doc-FAIL propagation, so run never became FAIL). Otherwise
_sync_progress — the drain barrier that stamps FAIL and purges — never sees it and the doc is
stranded at run=RUNNING/progress<1 with orphan chunks, violating the failed-parse lifecycle
contract. A rebase re-narrowing the failed-doc clause to `& run==FAIL` would fail this test.
"""
import warnings

warnings.filterwarnings("ignore")

import pytest
from peewee import SqliteDatabase

from api.db.db_models import Document, Task
from common.constants import TaskStatus


@pytest.fixture()
def sqlite_db():
    db = SqliteDatabase(":memory:")
    with db.bind_ctx([Document, Task]):
        db.create_tables([Document, Task])
        try:
            yield db
        finally:
            db.close()


def _mk_doc(**kw):
    base = dict(
        id=kw["id"], kb_id="kb-1", parser_id="naive", parser_config={}, source_type="local",
        type="pdf", name=kw["id"], suffix="pdf", location=kw["id"], size=1, token_num=0, chunk_num=0,
        progress_msg="", process_duration=0.0, run=kw.get("run", TaskStatus.RUNNING.value),
        progress=kw["progress"], status="1", created_by="u",
    )
    Document.create(**base)


def _mk_task(doc_id, progress, i):
    Task.create(id=f"{doc_id}-t{i}", doc_id=doc_id, from_page=0, to_page=1, task_type="",
                progress=progress, progress_msg="", retry_count=0, digest="", chunk_ids="")


def test_running_doc_with_all_failed_tasks_is_resynced(sqlite_db):
    from api.db.services.document_service import DocumentService

    # The bug repro: run is still RUNNING but every ingestion task settled to -1.
    _mk_doc(id="limbo", run=TaskStatus.RUNNING.value, progress=-1)
    for i in range(3):
        _mk_task("limbo", -1, i)

    # A cleanly DONE doc must NOT be re-included.
    _mk_doc(id="done", run=TaskStatus.DONE.value, progress=1)
    _mk_task("done", 1, 0)

    ids = {d["id"] for d in DocumentService._unfinished_docs_query()}
    assert "limbo" in ids, "a RUNNING doc whose tasks all failed must be re-synced so _sync_progress can stamp FAIL + purge"
    assert "done" not in ids, "a DONE doc must not be re-synced"


def test_settle_rows_carry_kb_id_for_the_visual_graph_auto_queue(sqlite_db):
    # 2026-09-23: _sync_progress passes each row to _maybe_queue_visual_graph, which reads
    # d["kb_id"]. The query never selected it, so every settle raised KeyError (swallowed as
    # "non-fatal", 809 times in one hour) and the visual-graph auto-build never fired.
    from api.db.services.document_service import DocumentService

    _mk_doc(id="limbo", run=TaskStatus.RUNNING.value, progress=-1)
    _mk_task("limbo", -1, 0)
    rows = list(DocumentService._unfinished_docs_query())
    assert rows and all(r.get("kb_id") for r in rows)


def test_progress_zero_running_doc_with_failed_tasks_is_resynced(sqlite_db):
    # The limbo is also reachable at progress==0 (settle set exits at the 0->-1 task transition
    # before any -1 is written to the doc). The clause must catch progress<1, not only ==-1.
    from api.db.services.document_service import DocumentService

    _mk_doc(id="limbo0", run=TaskStatus.RUNNING.value, progress=0)
    for i in range(2):
        _mk_task("limbo0", -1, i)

    ids = {d["id"] for d in DocumentService._unfinished_docs_query()}
    assert "limbo0" in ids, "the progress==0 all-tasks-failed limbo must also be re-synced"


def test_a_reset_document_leaves_the_settle_set(sqlite_db):
    # C3 pin 1 (invariant 317): the reset deletes its task rows with the UNSTART write, so no settle pass picks the
    # reset document up and finishes it DONE over the wiped stores. Contrast: before C3 the rows stayed, and the
    # UNSTART document was in the settle set.
    from api.db.services.document_service import DocumentService

    _mk_doc(id="reset", run=TaskStatus.UNSTART.value, progress=0)
    _mk_doc(id="kept", run=TaskStatus.UNSTART.value, progress=0)
    _mk_task("kept", 1, 0)

    ids = {d["id"] for d in DocumentService._unfinished_docs_query()}
    assert "reset" not in ids
    assert "kept" in ids
