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
"""RC-280 (fork): the dataset's ``parser_config.field_map`` goes with its last holder (a DONE or RUNNING table
document), decided in the row delete's transaction after the dataset row is locked, and by the run reset.

Real models on a file-backed SQLite database (the harness of test_file_dataset_integrity_rc171.py). SQLite has no
``FOR UPDATE``, so the lock protocol is pinned by an event log. Record:
docs/develop/audits/prodbug_round4_20261025/rc280_field_map_last_holder_20261128.md."""

import inspect
import warnings

warnings.filterwarnings("ignore")

import peewee
import pytest
from peewee import SqliteDatabase

from api.db import db_models
from api.db.db_models import Document, Knowledgebase, Task
from api.db.services import common_service, document_service, file2document_service, file_service, knowledgebase_service, task_service
from api.db.services.document_service import DocumentService
from api.db.services.file2document_service import File2DocumentService
from api.db.services.file_service import FileService
from api.db.services.knowledgebase_service import KnowledgebaseService
from api.db.services.task_service import TaskService

SERVICES = (DocumentService, KnowledgebaseService, FileService, TaskService)
FIELD_MAP = {"name_tks": "Name", "age_long": "Age"}


@pytest.fixture()
def db(monkeypatch, tmp_path):
    sqlite = SqliteDatabase(str(tmp_path / "rc280.db"))

    def _refuse(*_a, **_k):
        raise AssertionError("test reached the configured database server")

    monkeypatch.setattr(db_models.DB, "connect", _refuse)
    monkeypatch.setattr(peewee.Select, "for_update", lambda self, *_a, **_k: self)
    for module in (document_service, file_service, file2document_service, knowledgebase_service, common_service, task_service):
        monkeypatch.setattr(module, "DB", sqlite, raising=False)
    for service in SERVICES:
        for name, _attr in inspect.getmembers(service):
            raw = inspect.getattr_static(service, name, None)
            if isinstance(raw, classmethod) and hasattr(raw.__func__, "__wrapped__"):
                monkeypatch.setattr(service, name, classmethod(sqlite.connection_context()(inspect.unwrap(raw.__func__))))
    models = [Document, Knowledgebase, Task]
    with sqlite.bind_ctx(models):
        sqlite.create_tables(models)
        try:
            yield sqlite
        finally:
            sqlite.close()


@pytest.fixture()
def events(db, monkeypatch):
    log = []
    original_execute = db.execute_sql

    def _execute(sql, *args, **kwargs):
        log.append(("sql", " ".join(sql.split())))
        return original_execute(sql, *args, **kwargs)

    monkeypatch.setattr(db, "execute_sql", _execute)

    def _for_update(self, *_a, **_k):
        log.append(("for_update", self.model.__name__))
        return self

    monkeypatch.setattr(peewee.Select, "for_update", _for_update)
    return log


def _statements(events):
    out = []
    for kind, text in events:
        if kind == "for_update":
            out.append(("LOCK", text))
            continue
        verb = text.split()[0].upper()
        if verb not in ("SELECT", "INSERT", "UPDATE", "DELETE"):
            continue
        marker = {"SELECT": ' FROM "', "INSERT": 'INTO "', "UPDATE": 'UPDATE "', "DELETE": 'FROM "'}[verb]
        out.append((verb, text.split(marker, 1)[1].split('"', 1)[0]))
    return out


def _kb(kb_id="kb", field_map=True):
    parser_config = {"chunk_token_num": 512, "table_column_names": ["Name", "Age"]}
    if field_map:
        parser_config["field_map"] = dict(FIELD_MAP)
    Knowledgebase.create(id=kb_id, tenant_id="t-1", name=kb_id, embd_id="e", created_by="u", chunk_num=5, token_num=50, doc_num=0, parser_config=parser_config)


def _doc(doc_id, kb_id="kb", parser_id="table", run="3"):
    Document.create(id=doc_id, kb_id=kb_id, parser_id=parser_id, parser_config={}, source_type="local", type="doc", name=f"{doc_id}.csv",
                    suffix="csv", location=doc_id, size=3, created_by="u", token_num=10, chunk_num=1, progress_msg="", process_duration=0.0,
                    run=run, progress=1, status="1")
    Knowledgebase.update(doc_num=Knowledgebase.doc_num + 1).where(Knowledgebase.id == kb_id).execute()


def _config(kb_id="kb"):
    return Knowledgebase.get_by_id(kb_id).parser_config


# ── delete path (every deleter: remove_document -> delete_document_and_update_kb_counts) ──────────────────


def test_d1_deleting_one_of_two_done_table_documents_keeps_the_map(db):
    _kb(), _doc("t1"), _doc("t2")
    assert DocumentService.delete_document_and_update_kb_counts("t1") is True
    assert _config()["field_map"] == FIELD_MAP


def test_d2_deleting_the_last_done_table_document_drops_only_the_map(db):
    _kb(), _doc("t1"), _doc("t2")
    DocumentService.delete_document_and_update_kb_counts("t1")
    DocumentService.delete_document_and_update_kb_counts("t2")
    assert _config() == {"chunk_token_num": 512, "table_column_names": ["Name", "Age"]}
    kb = Knowledgebase.get_by_id("kb")
    assert (kb.doc_num, kb.chunk_num, kb.token_num) == (0, 3, 30)


def test_d3_a_non_table_done_survivor_does_not_hold_the_map(db):
    _kb(), _doc("t1"), _doc("n1", parser_id="naive")
    DocumentService.delete_document_and_update_kb_counts("t1")
    assert "field_map" not in _config()


@pytest.mark.parametrize("run, held", [("1", True), ("0", False), ("4", False), ("2", False)], ids=["running", "unstart", "fail", "cancel"])
def test_d4_a_running_table_survivor_holds_the_map_others_do_not(db, run, held):
    _kb(), _doc("t1"), _doc("t2", run=run)
    DocumentService.delete_document_and_update_kb_counts("t1")
    assert ("field_map" in _config()) is held


def test_d5_deleting_a_non_table_document_leaves_the_map_and_takes_no_dataset_lock(events):
    _kb(), _doc("n1", parser_id="naive")
    events.clear()
    DocumentService.delete_document_and_update_kb_counts("n1")
    assert _config()["field_map"] == FIELD_MAP
    assert ("LOCK", "Knowledgebase") not in _statements(events)


def test_d6_the_count_runs_after_the_dataset_lock_in_the_delete_transaction(events):
    _kb(), _doc("t1")
    events.clear()
    DocumentService.delete_document_and_update_kb_counts("t1")
    sql = [text for kind, text in events if kind == "sql"]
    assert sql[0] == "BEGIN" and [t for t in sql if t.split()[0] == "BEGIN"] == ["BEGIN"]
    assert _statements(events) == [
        ("LOCK", "Document"),
        ("SELECT", "document"),
        ("DELETE", "document"),
        ("UPDATE", "knowledgebase"),
        ("LOCK", "Knowledgebase"),
        ("SELECT", "knowledgebase"),
        ("SELECT", "document"),  # the holder count: first plain read, after the dataset row is locked
        ("UPDATE", "knowledgebase"),
    ]


def test_d7_a_dataset_without_a_map_is_not_counted_or_written(events):
    _kb(field_map=False), _doc("t1")
    events.clear()
    DocumentService.delete_document_and_update_kb_counts("t1")
    assert _statements(events)[-2:] == [("LOCK", "Knowledgebase"), ("SELECT", "knowledgebase")]


def test_d8_delete_docs_keeps_the_map_for_the_surviving_table_document(db, monkeypatch):
    """The reported defect end to end: the doc-delete API used to count the survivors and subtract one again."""
    _kb(), _doc("t1"), _doc("t2")
    monkeypatch.setattr(FileService, "get_root_folder", classmethod(lambda cls, _t: {"id": "root"}))
    monkeypatch.setattr(FileService, "init_knowledgebase_docs", classmethod(lambda cls, *_a: None))
    monkeypatch.setattr(FileService, "release_document_file", classmethod(lambda cls, *_a: None))
    monkeypatch.setattr(DocumentService, "get_tenant_id", classmethod(lambda cls, _d: "t-1"))
    monkeypatch.setattr(File2DocumentService, "get_storage_address", classmethod(lambda cls, **_k: ("b", "n")))
    monkeypatch.setattr(DocumentService, "remove_document", classmethod(lambda cls, doc, _t: cls.delete_document_and_update_kb_counts(doc.id)))
    assert FileService.delete_docs(["t1"], "t-1") == ""
    assert _config()["field_map"] == FIELD_MAP
    assert FileService.delete_docs(["t2"], "t-1") == ""
    assert "field_map" not in _config()


# ── run reset ──────────────────────────────────────────────────────────────────────────────────────────────


@pytest.fixture()
def run_doc(db, monkeypatch):
    queued = []
    monkeypatch.setattr(File2DocumentService, "get_storage_address", classmethod(lambda cls, **_k: ("b", "n")))
    monkeypatch.setattr(task_service, "queue_tasks", lambda doc, *_a, **_k: queued.append(doc["id"]))

    def _run(doc_id, batch):
        doc = Document.get_by_id(doc_id).to_dict()
        DocumentService.run("t-1", doc, batch)

    return _run, queued


def test_r1_run_reset_drops_the_map_when_only_a_naive_document_is_done(run_doc):
    _run, queued = run_doc
    _kb(), _doc("t1", run="1"), _doc("n1", parser_id="naive")
    _run("t1", {})
    assert "field_map" not in _config() and queued == ["t1"]


@pytest.mark.parametrize("run", ["3", "1"], ids=["done", "running"])
def test_r2_run_reset_keeps_the_map_another_table_document_holds(run_doc, run):
    _run, _queued = run_doc
    _kb(), _doc("t1", run="1"), _doc("t2", run=run)
    _run("t1", {})
    assert _config()["field_map"] == FIELD_MAP


@pytest.mark.parametrize("run", ["3", "1"], ids=["done", "running"])
def test_r3_the_document_being_run_does_not_hold_its_own_map(run_doc, run):
    _run, _queued = run_doc
    _kb(), _doc("t1", run=run)
    _run("t1", {})
    assert "field_map" not in _config()


def test_r4_the_reset_is_decided_once_per_dataset_and_batch(run_doc, events):
    _run, queued = run_doc
    _kb(), _doc("t1", run="1"), _doc("t2", run="3")
    batch = {}
    _run("t1", batch)  # t2 is DONE: kept
    events.clear()
    Document.update(run="1").where(Document.id == "t2").execute()
    _run("t2", batch)
    assert ("LOCK", "Knowledgebase") not in _statements(events)
    assert _config()["field_map"] == FIELD_MAP and queued == ["t1", "t2"]


@pytest.mark.parametrize("survivor", [None, "naive"], ids=["alone", "with_naive_done"])
def test_r6_a_run_that_may_reuse_its_task_chunks_keeps_its_map(run_doc, survivor):
    """Sol code r1 F1: a run without delete keeps the task rows, queue_tasks may reuse their chunks, and a reused
    table task does not publish its columns again."""
    _run, _queued = run_doc
    _kb(), _doc("t1", run="1")
    if survivor:
        _doc("n1", parser_id=survivor)
    Task.create(id="task-1", doc_id="t1", from_page=0, to_page=100000000, progress=1.0, digest="d", chunk_ids="c1")
    _run("t1", {})
    assert _config()["field_map"] == FIELD_MAP


@pytest.mark.parametrize("progress, chunk_ids", [(0.5, "c1"), (1.0, ""), (-1, "c1")], ids=["unfinished", "no_chunks", "failed"])
def test_r7_task_rows_that_cannot_be_reused_do_not_hold_the_map(run_doc, progress, chunk_ids):
    _run, _queued = run_doc
    _kb(), _doc("t1", run="1")
    Task.create(id="task-1", doc_id="t1", from_page=0, to_page=100000000, progress=progress, digest="d", chunk_ids=chunk_ids)
    _run("t1", {})
    assert "field_map" not in _config()


def test_r8_the_reparse_route_order_resets_the_map(run_doc, monkeypatch):
    """The parse routes delete the task rows (real delete_tasks_for_reparse) before run: the reset fires."""
    _run, _queued = run_doc
    monkeypatch.setattr(DocumentService, "_enrichment_lease_task_id", classmethod(lambda cls, *_a: None))
    _kb(), _doc("t1", run="1")
    Task.create(id="task-1", doc_id="t1", from_page=0, to_page=100000000, progress=1.0, digest="d", chunk_ids="c1")
    DocumentService.delete_tasks_for_reparse(Document.get_by_id("t1"))
    _run("t1", {})
    assert "field_map" not in _config()


def test_r5_the_run_reset_locks_the_dataset_before_counting(run_doc, events):
    _run, _queued = run_doc
    _kb(), _doc("t1", run="1")
    events.clear()
    _run("t1", {})
    stmts = _statements(events)
    lock = stmts.index(("LOCK", "Knowledgebase"))
    assert stmts[lock + 1 : lock + 4] == [("SELECT", "knowledgebase"), ("SELECT", "document"), ("UPDATE", "knowledgebase")]


# ── own-transaction entry (account cleanup) ────────────────────────────────────────────────────────────────


def test_a2_account_cleanup_checks_every_dataset_it_removed_documents_from(monkeypatch):
    """Wiring: delete_user_data's joined-team step calls the standalone entry once per dataset, after the counters."""
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from api.db.joint_services import user_account_service as uas
    from common import settings

    usr = SimpleNamespace(id="x", is_active="0", is_superuser=False)
    for name in ("UserService", "UserTenantService", "KnowledgebaseService", "DocumentService", "DocMetadataService", "TaskService", "FileService"):
        monkeypatch.setattr(uas, name, MagicMock())
    monkeypatch.setattr(settings, "docStoreConn", MagicMock(), raising=False)
    monkeypatch.setattr(uas.UserService, "filter_by_id", lambda _id: usr)
    monkeypatch.setattr(uas.UserTenantService, "get_user_tenant_relation_by_user_id", lambda _id: [{"id": "ut", "tenant_id": "team", "role": "normal"}])
    docs = [{"id": "d1", "kb_id": "KA", "tenant_id": "team", "token_num": 1, "chunk_num": 1},
            {"id": "d2", "kb_id": "KB", "tenant_id": "team", "token_num": 1, "chunk_num": 1}]
    monkeypatch.setattr(uas.DocumentService, "get_all_docs_by_creator_id", lambda _id: docs)
    monkeypatch.setattr(uas.FileService, "release_files_of_deleted_user_documents", lambda _ids: (0, 0, 0))
    order = []
    uas.KnowledgebaseService.decrease_document_num_in_delete.side_effect = lambda kb_id, _info: order.append(("counters", kb_id))
    uas.DocumentService.drop_field_map_without_holder.side_effect = lambda kb_id: order.append(("field_map", kb_id))
    result = uas.delete_user_data("x")
    assert result["success"] is True, result
    assert order == [("counters", "KA"), ("field_map", "KA"), ("counters", "KB"), ("field_map", "KB")]


def test_a1_standalone_entry_drops_a_map_without_holder_and_keeps_a_held_one(db):
    _kb("kb-a"), _kb("kb-b"), _doc("t-b", kb_id="kb-b")
    assert DocumentService.drop_field_map_without_holder("kb-a") is True
    assert DocumentService.drop_field_map_without_holder("kb-b") is False
    assert DocumentService.drop_field_map_without_holder("gone") is False
    assert "field_map" not in _config("kb-a") and _config("kb-b")["field_map"] == FIELD_MAP
