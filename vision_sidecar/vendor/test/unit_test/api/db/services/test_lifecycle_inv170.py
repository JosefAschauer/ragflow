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
"""Invariant 170: document/task lifecycle bookkeeping.

Counters, recorded chunk ids, task rows and the last-task finalizer stay true
across reruns, failures, deletion and redelivery.
"""

import inspect
import warnings
from types import SimpleNamespace

warnings.filterwarnings("ignore")

import peewee
import pytest
from peewee import SqliteDatabase

from api.db import FileType
from api.db.db_models import Document, Knowledgebase, Task
from api.db.services import document_service, task_service
from api.db.services.document_service import DocumentService
from common.constants import TaskStatus


@pytest.fixture()
def sqlite_db(monkeypatch, tmp_path):
    """Real SQL for the counter helpers. SQLite has no FOR UPDATE, and the
    connection decorators are bound to the configured server, so re-wrap each
    body in the same ``connection_context`` on a file-backed SQLite database
    (in-memory would vanish on close). Keeping the decorator matters: nesting a
    decorated call inside a transaction closes the connection mid-transaction."""
    db = SqliteDatabase(str(tmp_path / "lifecycle.db"))
    monkeypatch.setattr(peewee.Select, "for_update", lambda self, *_a, **_k: self)
    monkeypatch.setattr(document_service, "DB", db)
    for name in ("reset_chunk_counts", "credit_task_chunks", "increment_chunk_num"):
        body = inspect.unwrap(getattr(DocumentService, name).__func__)
        monkeypatch.setattr(DocumentService, name, classmethod(db.connection_context()(body)))
    with db.bind_ctx([Document, Knowledgebase, Task]):
        db.create_tables([Document, Knowledgebase, Task])
        Knowledgebase.create(id="kb-1", tenant_id="t-1", name="kb", embd_id="e", created_by="u", chunk_num=0, token_num=0)
        Document.create(
            id="doc-1", kb_id="kb-1", parser_id="naive", parser_config={}, source_type="local", type="pdf",
            name="d", suffix="pdf", location="d", size=1, token_num=0, chunk_num=0, progress_msg="",
            process_duration=0.0, run=TaskStatus.RUNNING.value, progress=0, status="1", created_by="u",
        )
        Task.create(id="task-1", doc_id="doc-1", from_page=0, to_page=12, task_type="", progress=0.5, chunk_ids="")
        try:
            yield db
        finally:
            db.close()


def _counts():
    doc = Document.get_by_id("doc-1")
    kb = Knowledgebase.get_by_id("kb-1")
    return (doc.chunk_num, doc.token_num), (kb.chunk_num, kb.token_num)


def test_a_redelivered_task_credits_its_chunks_once(sqlite_db):
    DocumentService.credit_task_chunks("task-1", "doc-1", "kb-1", "chunking", 10, 100)
    DocumentService.credit_task_chunks("task-1", "doc-1", "kb-1", "toc", 1, 0)
    assert _counts() == ((11, 100), (11, 100))

    # Redelivery re-runs the task and credits the same work again: no change.
    DocumentService.credit_task_chunks("task-1", "doc-1", "kb-1", "chunking", 10, 100)
    DocumentService.credit_task_chunks("task-1", "doc-1", "kb-1", "toc", 1, 0)
    assert _counts() == ((11, 100), (11, 100))

    # A phase that wrote different work moves the counters by the difference only,
    # and never touches another phase's credit.
    DocumentService.credit_task_chunks("task-1", "doc-1", "kb-1", "chunking", 12, 90)
    assert _counts() == ((13, 90), (13, 90))
    assert Task.get_by_id("task-1").chunk_credit == {"chunking": [12, 90], "toc": [1, 0]}


def test_duration_is_added_once_per_phase(sqlite_db):
    DocumentService.credit_task_chunks("task-1", "doc-1", "kb-1", "chunking", 4, 40, 2.5)
    DocumentService.credit_task_chunks("task-1", "doc-1", "kb-1", "chunking", 4, 40, 2.5)  # replay
    assert Document.get_by_id("doc-1").process_duration == 2.5


def test_resetting_document_counters_moves_the_knowledge_base_totals(sqlite_db):
    DocumentService.credit_task_chunks("task-1", "doc-1", "kb-1", "chunking", 10, 100)
    Knowledgebase.update(chunk_num=Knowledgebase.chunk_num + 5, token_num=Knowledgebase.token_num + 50).execute()  # another document

    DocumentService.reset_chunk_counts("doc-1", 0, 0)
    assert _counts() == ((0, 0), (5, 50))

    DocumentService.reset_chunk_counts("doc-1", 3, 30)
    assert _counts() == ((3, 30), (8, 80))


def test_task_credit_totals_prefers_the_recorded_credit():
    assert task_service.task_credit_totals({"chunk_credit": {"chunking": [10, 100], "toc": [1, 0]}, "chunk_ids": "a b"}) == (11, 100)
    # Rows from before invariant 170 have no credit: their recorded ids count.
    assert task_service.task_credit_totals({"chunk_credit": {}, "chunk_ids": "a b c"}) == (3, 0)


def test_reuse_carries_the_previous_tasks_credit():
    task = {"from_page": 0, "to_page": 12, "digest": "d1"}
    prev = [{"from_page": 0, "digest": "d1", "progress": 1.0, "chunk_ids": "c1 c2", "chunk_credit": {"chunking": [2, 40]}}]

    assert task_service.reuse_prev_task_chunks(task, prev, {}) == 2
    assert task["chunk_credit"] == {"chunking": [2, 40]}


def test_get_tasks_loads_the_credit_reuse_needs():
    fields = inspect.getsource(task_service.TaskService.get_tasks)
    assert "cls.model.chunk_credit" in fields


def test_only_mothers_no_surviving_chunk_points_at_are_orphaned(monkeypatch):
    rows = [
        {"id": "gone-1", "mom_id": "m-only-gone"},
        {"id": "gone-2", "mom_id": "m-shared"},
        {"id": "kept-1", "mom_id": "m-shared"},
        {"id": "kept-2", "doc_id": "doc-1"},
        {"id": "m-only-gone", "doc_id": "doc-1"},
    ]
    calls = []

    def chunk_list(doc_id, tenant_id, kb_ids, fields, retrieve_all):
        calls.append((doc_id, tenant_id, kb_ids, sorted(fields), retrieve_all))
        return rows

    monkeypatch.setattr(task_service.settings, "retriever", SimpleNamespace(chunk_list=chunk_list), raising=False)

    assert task_service._orphaned_mother_ids("doc-1", "t-1", "kb-1", ["gone-1", "gone-2"]) == ["m-only-gone"]
    # Every row must come back (doc_id is always present) or paging stops early.
    assert calls == [("doc-1", "t-1", ["kb-1"], ["doc_id", "mom_id"], True)]


def _queue_harness(monkeypatch, pages=20, prev_tasks=None, queue_ok=lambda message: True):
    record = SimpleNamespace(inserted=[], resets=[], updates=[], task_updates=[], begun=[], aborted=[], deleted=[], queued=[])
    monkeypatch.setattr(task_service.settings, "STORAGE_IMPL", SimpleNamespace(get=lambda *_args: b"pdf"))
    monkeypatch.setattr(task_service.PdfParser, "total_page_number", lambda *_args: pages, raising=False)
    monkeypatch.setattr(task_service.DocumentService, "get_chunking_config", lambda *_args: {"tenant_id": "t-1", "kb_id": "kb-1"})
    monkeypatch.setattr(task_service.TaskService, "get_tasks", lambda *_args: prev_tasks)
    monkeypatch.setattr(task_service.TaskService, "filter_delete", lambda *_args: None)
    # RC-267 (T1): the one strict dataset read: a non-vision dataset (reuse allowed) at vision generation 0.
    monkeypatch.setattr(task_service.KnowledgebaseService, "get_vision_state", classmethod(lambda cls, _kb: ({}, 0)))
    monkeypatch.setattr(task_service.DocumentService, "update_by_id", lambda doc_id, info: record.updates.append((doc_id, info)))
    monkeypatch.setattr(task_service.DocumentService, "reset_chunk_counts", lambda *args: record.resets.append(args))
    monkeypatch.setattr(task_service, "bulk_insert_into_db", lambda _model, tasks, _replace: record.inserted.extend(tasks))
    monkeypatch.setattr(task_service.DocumentService, "begin2parse", lambda doc_id: record.begun.append(doc_id))
    monkeypatch.setattr(task_service, "seed_doc_chunking_counter", lambda *_args: True)
    monkeypatch.setattr(task_service, "abort_doc_chunking_counter", lambda doc_id: record.aborted.append(doc_id))
    monkeypatch.setattr(task_service, "_orphaned_mother_ids", lambda *_args: ["mom-orphan"])
    monkeypatch.setattr(task_service.settings, "docStoreConn", SimpleNamespace(delete=lambda cond, *_a: record.deleted.append(cond)), raising=False)

    def queue_product(_queue, message):
        ok = queue_ok(message)
        if ok:
            record.queued.append(message["id"])
        return ok

    monkeypatch.setattr(task_service.REDIS_CONN, "queue_product", queue_product)

    class _Update:
        def __init__(self, info):
            self.info = info

        def where(self, condition):
            self.condition = condition
            return self

        def execute(self):
            record.task_updates.append(self.info)
            return 1

    class _TaskModel:
        id = Task.id

        @staticmethod
        def update(**info):
            return _Update(info)

    monkeypatch.setattr(task_service.TaskService, "model", _TaskModel)
    return record


def _doc(parser_config=None):
    return {"id": "doc-1", "kb_id": "kb-1", "name": "d.pdf", "type": FileType.PDF.value, "parser_id": "naive",
            "parser_config": parser_config or {"task_page_size": 12}}


def test_a_document_with_nothing_to_parse_fails_instead_of_running_forever(monkeypatch):
    record = _queue_harness(monkeypatch, pages=0)

    task_service.queue_tasks(_doc(), "bucket", "d.pdf", 0)

    assert record.inserted == [] and record.begun == [] and record.queued == []
    doc_id, info = record.updates[-1]
    assert doc_id == "doc-1"
    assert info["run"] == TaskStatus.FAIL.value and info["progress"] == -1
    assert "Nothing to parse" in info["progress_msg"]


def test_a_queueing_failure_settles_the_rows_that_never_reached_the_queue(monkeypatch):
    seen = []

    def second_message_fails(message):
        seen.append(message["id"])
        return len(seen) == 1

    record = _queue_harness(monkeypatch, pages=30, queue_ok=second_message_fails)

    with pytest.raises(AssertionError):
        task_service.queue_tasks(_doc(), "bucket", "d.pdf", 0)

    assert len(record.inserted) == 3 and len(record.queued) == 1
    assert record.aborted == ["doc-1"]
    # The two rows no worker will ever receive are settled failed, so the settle
    # loop can FAIL and purge the document once the queued sibling finishes.
    assert len(record.task_updates) == 1 and record.task_updates[0]["progress"] == -1
    assert "could not be queued" in record.task_updates[0]["progress_msg"]


def test_a_rerun_resets_counters_to_the_reused_chunks_and_drops_orphan_mothers(monkeypatch):
    # Learn the digest the first task gets, so exactly that one is reused.
    record = _queue_harness(monkeypatch, pages=20)
    task_service.queue_tasks(_doc(), "bucket", "d.pdf", 0)
    digest, from_page = record.inserted[0]["digest"], record.inserted[0]["from_page"]

    prev = [
        {"id": "old-1", "from_page": from_page, "digest": digest, "progress": 1.0, "chunk_ids": "r1 r2", "chunk_credit": {"chunking": [2, 40], "toc": [1, 0]}},
        {"id": "old-2", "from_page": 12, "digest": "stale", "progress": 1.0, "chunk_ids": "s1 s2 s3", "chunk_credit": {"chunking": [3, 60]}},
    ]
    record = _queue_harness(monkeypatch, pages=20, prev_tasks=prev)
    task_service.queue_tasks(_doc(), "bucket", "d.pdf", 0)

    reused = [t for t in record.inserted if t["progress"] >= 1.0]
    assert len(reused) == 1 and reused[0]["chunk_credit"] == {"chunking": [2, 40], "toc": [1, 0]}
    assert record.resets == [("doc-1", 3, 40)]
    assert record.deleted == [{"id": ["s1", "s2", "s3", "mom-orphan"]}]


def test_deleting_documents_keeps_the_task_rows_as_the_drain_barrier():
    from api.db.services.file_service import FileService

    src = inspect.getsource(FileService.delete_docs)
    assert "TaskService.filter_delete" not in src, "task rows must survive until remove_document has cancelled and drained the workers"
    assert "DocumentService.remove_document(" in src


def test_the_last_task_reruns_an_unfinished_finalizer_after_redelivery(monkeypatch):
    store = {}

    class _Redis:
        def set_if_absent(self, key, value, exp=None):
            if key in store:
                return False
            store[key] = value
            return True

        def get(self, key):
            return store.get(key)

        def set(self, key, value, exp=None):
            store[key] = value
            return True

        def decrby(self, key, amount):
            store[key] = str(int(store[key]) - amount)
            return int(store[key])

    monkeypatch.setattr(task_service, "REDIS_CONN", _Redis())
    store[task_service._doc_chunking_pending_key("doc-1")] = "2"

    assert task_service.credit_doc_chunking_task("doc-1", "task-a") == 1
    assert task_service.credit_doc_chunking_task("doc-1", "task-b") == 0
    # Redelivered before the finalizer cleared the counter: run it again.
    assert task_service.credit_doc_chunking_task("doc-1", "task-b") == 0
    # A redelivered task that was not last never finalizes.
    assert task_service.credit_doc_chunking_task("doc-1", "task-a") == 1
    # Once the finalizer completed (it clears the counter), never again.
    del store[task_service._doc_chunking_pending_key("doc-1")]
    assert task_service.credit_doc_chunking_task("doc-1", "task-b") == 1
