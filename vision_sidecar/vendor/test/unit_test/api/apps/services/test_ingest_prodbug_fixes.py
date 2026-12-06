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
"""Invariant 183, API side: F-L-4 (deletes while a document settles), F-L-8 (queue failures before task
rows exist), F-V-2 and F-T-1 (document availability toggles). Each test failed before its fix."""

import asyncio
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

import common.settings  # noqa: F401
from api.apps.services import document_api_service as das
from api.apps.services import file_api_service as fas
from common.constants import TaskStatus

HERE = Path(__file__).resolve().parent


# ---- F-L-4: a file delete keeps the file while its document is still settling ----

def _file_stubs(monkeypatch, removed_ok, row_deleted=lambda: True):
    calls = []
    file = SimpleNamespace(id="f1", tenant_id="t1", parent_id="folder", location="blob", type="pdf", source_type="", name="a.pdf")
    folder = SimpleNamespace(id="folder", tenant_id="t1", parent_id="root", location=None, type="folder", source_type="", name="dir")
    files = {"f1": file, "folder": folder}
    monkeypatch.setattr(fas.FileService, "get_by_id", lambda fid: (fid in files, files.get(fid)))
    monkeypatch.setattr(fas.FileService, "list_all_files_by_parent_id", lambda pid: [file] if pid == "folder" else [])
    monkeypatch.setattr(fas.FileService, "delete", lambda f: calls.append(("delete_row", f.id)))
    monkeypatch.setattr(fas, "check_file_team_permission", lambda f, uid: True)
    monkeypatch.setattr(fas.File2DocumentService, "get_by_file_id", lambda fid: [SimpleNamespace(id="m1", document_id="d1")])
    # RC-171: the mappings read above and the File row go in one row transaction.
    monkeypatch.setattr(fas.FileService, "delete_file_row_unless_linked", lambda fid, mapping_ids: calls.append(("delete_rows", fid, tuple(mapping_ids))) or row_deleted())
    monkeypatch.setattr(fas.DocumentService, "get_by_id", lambda did: (True, SimpleNamespace(id=did)))
    monkeypatch.setattr(fas.DocumentService, "get_tenant_id", lambda did: "t1")
    monkeypatch.setattr(fas.DocumentService, "remove_document", lambda doc, tid: removed_ok)
    monkeypatch.setattr(fas.DocumentService, "removal_failure_reason", lambda did: "is still being processed; retry the delete shortly")
    monkeypatch.setattr(fas.settings, "STORAGE_IMPL", SimpleNamespace(rm=lambda b, n: calls.append(("rm_blob", n)),
                                                                     remove_bucket=lambda b: calls.append(("rm_bucket", b))), raising=False)

    async def run_sync(fn, *a, **k):
        return fn(*a, **k)

    monkeypatch.setattr(fas, "thread_pool_exec", run_sync)
    return calls


@pytest.mark.parametrize("target", ["f1", "folder"])
def test_a_settling_document_keeps_its_file_blob_links_and_folder(monkeypatch, target):
    calls = _file_stubs(monkeypatch, removed_ok=False)
    ok, result = asyncio.run(fas.delete_files("t1", [target]))
    assert ok is False
    assert any("still being processed" in e for e in result["errors"])
    assert calls == []


def test_a_file_listed_directly_and_in_its_folder_still_keeps_the_folder(monkeypatch):
    calls = _file_stubs(monkeypatch, removed_ok=False)
    ok, _ = asyncio.run(fas.delete_files("t1", ["f1", "folder"]))
    assert ok is False
    assert calls == []


@pytest.mark.parametrize("unfinished, expected", [(True, "still being processed"), (False, "could not be removed")])
def test_the_delete_message_names_settling_or_failure(monkeypatch, unfinished, expected):
    from api.db.services import document_service, task_service

    progress = 0.5 if unfinished else 1.0
    monkeypatch.setattr(task_service.TaskService, "query", lambda **_k: [SimpleNamespace(progress=progress)])
    # RC-166: "d1" has no document row (None), as the database answered, so no enrichment lease is read.
    monkeypatch.setattr(document_service.DocumentService.model, "get_or_none", classmethod(lambda cls, *_a, **_k: None))
    assert expected in document_service.DocumentService.removal_failure_reason("d1")


def test_a_settled_document_deletes_everything(monkeypatch):
    calls = _file_stubs(monkeypatch, removed_ok=True)
    ok, _ = asyncio.run(fas.delete_files("t1", ["folder"]))
    assert ok is True
    # RC-171: the rows (only the mappings read, then the File) go before the object.
    assert calls == [("delete_rows", "f1", ("m1",)), ("rm_blob", "blob"), ("delete_row", "folder"), ("rm_bucket", "folder")]


def _raise_database_error():
    raise RuntimeError("deadlock")


@pytest.mark.parametrize("row_deleted, expected", [(lambda: False, "was linked to a dataset during the delete"), (_raise_database_error, "Failed to delete file record f1")])
@pytest.mark.parametrize("target", ["f1", "folder"])
def test_rc171_a_file_whose_row_step_did_not_delete_keeps_object_folder_and_bucket(monkeypatch, target, row_deleted, expected):
    """L3/L4: a link committed during the delete (the row step answers False), or the row step raised: the object is
    not removed, and the parent folder row and its bucket stay."""
    calls = _file_stubs(monkeypatch, removed_ok=True, row_deleted=row_deleted)
    ok, result = asyncio.run(fas.delete_files("t1", [target]))
    assert ok is False and result["success_count"] == 0
    assert any(expected in e for e in result["errors"])
    assert calls == [("delete_rows", "f1", ("m1",))]


def test_dataset_delete_keeps_a_dataset_whose_document_is_settling(monkeypatch):
    spec = importlib.util.spec_from_file_location("_ingest_dataset_loader", HERE / "test_dataset_api_service.py")
    loader = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loader)
    svc = loader._load_dataset_api_service_module(monkeypatch)
    dropped = []
    kb = SimpleNamespace(id="kb-1", tenant_id="t1", name="KB")
    monkeypatch.setattr(svc.KnowledgebaseService, "get_or_none", lambda **_k: kb, raising=False)
    monkeypatch.setattr(svc.KnowledgebaseService, "delete_by_id", lambda kb_id: dropped.append(("kb", kb_id)) or True, raising=False)
    monkeypatch.setattr(svc.SyncLogsService, "filter_update", lambda *_a: None, raising=False)
    monkeypatch.setattr(svc, "SyncLogs", SimpleNamespace(kb_id="kb_id", status=SimpleNamespace(in_=lambda _v: True)), raising=False)
    monkeypatch.setattr(svc.DocumentService, "query", lambda **_k: [SimpleNamespace(id="d1")], raising=False)
    monkeypatch.setattr(svc.DocumentService, "remove_document", lambda doc, tid: False, raising=False)
    monkeypatch.setattr(svc.DocumentService, "removal_failure_reason", lambda did: "is still being processed; retry the delete shortly", raising=False)
    monkeypatch.setattr(svc.settings, "docStoreConn", SimpleNamespace(delete_idx=lambda *a: dropped.append(("idx", a)),
                                                                      index_exist=lambda *a: True,
                                                                      delete=lambda *a: dropped.append(("del", a))), raising=False)
    ok, message = svc._delete_datasets_sync("t1", ["kb-1"])
    assert ok is False and "still being processed" in message
    assert dropped == []


# ---- F-V-2 / F-T-1: availability toggles ----

def _toggle_stubs(monkeypatch, text_ok=True, vision_ok=True):
    writes = []
    monkeypatch.setattr(das.DocumentService, "update_by_id", lambda did, info: writes.append(("sql", info)) or True)
    monkeypatch.setattr(das.settings, "docStoreConn",
                        SimpleNamespace(update=lambda cond, value, idx, kb: writes.append(("text", cond, value)) or text_ok), raising=False)
    # RC-267: the vision toggle names the dataset's current generation (read strictly by the caller).
    monkeypatch.setattr(das.KnowledgebaseService, "get_vision_generation", classmethod(lambda cls, kb_id: 4))
    monkeypatch.setattr(das.DocumentService, "update_vision_doc_availability",
                        lambda did, tid, kb, status, *, generation: writes.append(("vision", status)) or (generation == 4 and vision_ok))
    return writes


def test_the_toggle_never_touches_the_toc_row_or_compiled_products(monkeypatch):
    writes = _toggle_stubs(monkeypatch)
    doc = SimpleNamespace(id="d1", status="0", kb_id="kb")
    assert das.update_document_status_only(1, doc, SimpleNamespace(tenant_id="t1")) is None
    text = [w for w in writes if w[0] == "text"][0]
    assert text[1] == {"doc_id": "d1", "must_not": {"exists": ["compile_kwd", "toc_kwd", "mom_kwd"]}}


def test_a_failed_vision_update_is_an_error_and_a_retry_reconciles(monkeypatch):
    from quart import Quart

    writes = _toggle_stubs(monkeypatch, vision_ok=False)

    async def run(doc):
        async with Quart(__name__).app_context():
            res = das.update_document_status_only(0, doc, SimpleNamespace(tenant_id="t1"))
            return None if res is None else await res.get_json()

    body = asyncio.run(run(SimpleNamespace(id="d1", status="1", kb_id="kb")))
    assert "Vision index updating failure" in body["message"]
    # The SQL status is already 0: the retry must still re-apply both stores.
    writes.clear()
    asyncio.run(run(SimpleNamespace(id="d1", status="0", kb_id="kb")))
    assert [w[0] for w in writes] == ["text", "vision"]


# ---- F-L-8: a failure before any task row exists fails the document ----

def _inv170_harness():
    spec = importlib.util.spec_from_file_location("_inv170_loader", HERE.parent.parent / "db/services/test_lifecycle_inv170.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_failure_before_task_rows_fails_the_document(monkeypatch):
    harness = _inv170_harness()
    record = harness._queue_harness(monkeypatch, pages=20)
    from api.db.services import task_service

    def broken(*_a):
        raise RuntimeError("storage unreachable")

    monkeypatch.setattr(task_service.DocumentService, "get_chunking_config", broken)
    with pytest.raises(RuntimeError, match="storage unreachable"):
        task_service.queue_tasks(harness._doc(), "bucket", "d.pdf", 0)
    doc_id, info = record.updates[-1]
    assert doc_id == "doc-1" and info["run"] == TaskStatus.FAIL.value and info["progress"] == -1
    assert "Could not start parsing: storage unreachable" in info["progress_msg"]


def test_a_storage_lookup_failure_in_run_fails_the_document(monkeypatch):
    from api.db.services import document_service, file2document_service, task_service

    updates = []

    def broken(doc_id):
        raise RuntimeError("no file link")

    monkeypatch.setattr(file2document_service.File2DocumentService, "get_storage_address", broken)
    monkeypatch.setattr(task_service.TaskService, "query", lambda **_k: [])
    monkeypatch.setattr(document_service.DocumentService, "update_by_id", lambda did, info: updates.append(info))
    with pytest.raises(RuntimeError, match="no file link"):
        document_service.DocumentService.run("t1", {"id": "d1", "parser_id": "naive"}, {})
    assert updates and updates[-1]["run"] == TaskStatus.FAIL.value
    assert "Could not start parsing: no file link" in updates[-1]["progress_msg"]


def test_a_begin2parse_failure_settles_the_inserted_rows(monkeypatch):
    harness = _inv170_harness()
    record = harness._queue_harness(monkeypatch, pages=20)
    from api.db.services import task_service

    def broken(_doc_id):
        raise RuntimeError("db down")

    monkeypatch.setattr(task_service.DocumentService, "begin2parse", broken)
    with pytest.raises(RuntimeError, match="db down"):
        task_service.queue_tasks(harness._doc(), "bucket", "d.pdf", 0)
    assert record.inserted and record.queued == []
    assert record.task_updates and record.task_updates[0]["progress"] == -1
    assert not any(info.get("run") == TaskStatus.FAIL.value for _d, info in record.updates)
