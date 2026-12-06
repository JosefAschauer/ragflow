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
"""RC-171, RC-172, RC-126, RC-152 (fork): the row transactions of file delete, LOCAL link, upload, dataset delete and
dataset rename, and the File rows a user delete keeps.

Real models on a file-backed SQLite database (the harness of test_linked_files_rc146.py). SQLite has no ``FOR UPDATE``,
so the lock protocol is pinned by an event log: every locking read and every SQL statement in order. Records:
docs/develop/audits/prodbug_round4_20261025/rc171_*.md, rc172_*.md, rc126_*.md, rc152_*.md."""

import inspect
import warnings
from types import SimpleNamespace
from unittest.mock import MagicMock

warnings.filterwarnings("ignore")

import peewee
import pytest
from peewee import SqliteDatabase

from api.apps.restful_apis import file2document_api
from api.db import db_models
from api.db.db_models import Document, File, File2Document, Knowledgebase, Task, Tenant
from api.db.joint_services import user_account_service
from api.db.services import common_service, document_service, file2document_service, file_service, knowledgebase_service, task_service
from api.db.services.document_service import DocumentService
from api.db.services.file2document_service import File2DocumentService
from api.db.services.file_service import FileService
from api.db.services.knowledgebase_service import KnowledgebaseService
from api.db.services.task_service import TaskService
from common import settings
from common.constants import FileSource

SERVICES = (DocumentService, FileService, File2DocumentService, KnowledgebaseService, TaskService)


@pytest.fixture()
def db(monkeypatch, tmp_path):
    sqlite = SqliteDatabase(str(tmp_path / "rc171.db"))

    def _refuse(*_a, **_k):
        raise AssertionError("test reached the configured database server")

    monkeypatch.setattr(db_models.DB, "connect", _refuse)
    monkeypatch.setattr(peewee.Select, "for_update", lambda self, *_a, **_k: self)
    for module in (document_service, file_service, file2document_service, knowledgebase_service, common_service, task_service):
        monkeypatch.setattr(module, "DB", sqlite, raising=False)
    for service in SERVICES:
        for name, attr in inspect.getmembers(service):
            raw = inspect.getattr_static(service, name, None)
            # A method that opens its own connection (module DB, patched above) is left as it is, so its retry
            # decorator stays under test.
            if name not in ("update_dataset_and_rename_folders", "dataset_folder", "save_with_unique_name") and isinstance(raw, classmethod) and hasattr(raw.__func__, "__wrapped__"):
                monkeypatch.setattr(service, name, classmethod(sqlite.connection_context()(inspect.unwrap(raw.__func__))))
    models = [Document, Knowledgebase, Task, File, File2Document, Tenant]
    with sqlite.bind_ctx(models):
        sqlite.create_tables(models)
        try:
            yield sqlite
        finally:
            sqlite.close()


@pytest.fixture()
def events(db, monkeypatch):
    """Every SQL statement, and every ``for_update`` call with its model, in order."""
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
    """The data statements in order as ``(VERB, table)``; a locking read is ``("LOCK", Model)``."""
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


def _one_transaction(events):
    """One BEGIN, sent before the first data statement (the commit is not a statement on SQLite)."""
    sql = [text for kind, text in events if kind == "sql"]
    return [text for text in sql if text.split()[0] == "BEGIN"] == ["BEGIN"] and sql[0] == "BEGIN"


def _kb(kb_id, tenant="t-1", name=None):
    # RC-172 G-1: the rename locks the dataset's tenant row first, so every dataset here has one.
    Tenant.get_or_create(id=tenant, defaults={"llm_id": "", "embd_id": "", "asr_id": "", "img2txt_id": "", "rerank_id": "", "parser_ids": ""})
    Knowledgebase.create(id=kb_id, tenant_id=tenant, name=name or kb_id, embd_id="e", created_by="u", chunk_num=0, token_num=0, doc_num=0, parser_config={"chunk_token_num": 512})


def _doc_row(doc_id, kb_id, location="k"):
    return {"id": doc_id, "kb_id": kb_id, "parser_id": "naive", "parser_config": {}, "source_type": "local", "type": "pdf", "name": f"{doc_id}.pdf",
            "suffix": "pdf", "location": location, "size": 3, "created_by": "u"}


def _doc(doc_id, kb_id, location="k"):
    Document.create(**_doc_row(doc_id, kb_id, location), token_num=0, chunk_num=0, progress_msg="", process_duration=0.0, run="0", progress=0, status="1")


def _file(file_id, parent_id, tenant="t-1", name=None, ftype="pdf", source_type=FileSource.LOCAL, location="loc"):
    File.create(id=file_id, parent_id=parent_id, tenant_id=tenant, created_by=tenant, name=name or file_id, location=location, size=3, type=ftype, source_type=source_type)


def _folder(file_id, parent_id, tenant="t-1", name=None, source_type=FileSource.KNOWLEDGEBASE):
    _file(file_id, parent_id, tenant=tenant, name=name, ftype="folder", source_type=source_type, location="")


def _map(file_id, doc_id, map_id=None):
    File2Document.create(id=map_id or f"m-{file_id}-{doc_id}", file_id=file_id, document_id=doc_id)


def _ids(model):
    return sorted(row.id for row in model.select())


def _tree(tenant="t-1", user=None):
    """A user's root and ``.knowledgebase`` container; returns the container id."""
    user = user or tenant
    _folder(f"root-{user}", f"root-{user}", tenant=user, name="/", source_type="")
    _folder(f"kbroot-{user}", f"root-{user}", tenant=user, name=".knowledgebase")
    return f"kbroot-{user}"


# ── RC-171: file delete row step ────────────────────────────────────────────


def test_l1_row_step_deletes_the_read_mappings_and_the_file(db):
    _file("f", "folder"), _map("f", "d1"), _map("f", "d2"), _map("other", "d3")
    assert FileService.delete_file_row_unless_linked("f", ["m-f-d1", "m-f-d2"]) is True
    assert _ids(File) == [] and _ids(File2Document) == ["m-other-d3"]


def test_l2_a_mapping_the_caller_did_not_read_keeps_the_file_and_itself(db):
    # The late link: a mapping committed after the caller read its list.
    _file("f", "folder"), _map("f", "d1"), _map("f", "late")
    assert FileService.delete_file_row_unless_linked("f", ["m-f-d1"]) is False
    assert _ids(File) == ["f"]
    assert _ids(File2Document) == ["m-f-late"]  # the read mapping (its document is removed) still goes


def test_l2b_file_without_mappings_is_deleted(db):
    _file("f", "folder")
    assert FileService.delete_file_row_unless_linked("f", []) is True
    assert _ids(File) == []


def test_l5_row_step_locks_the_file_first_and_writes_by_primary_key(db, events):
    _file("f", "folder"), _map("f", "d1")
    del events[:]
    FileService.delete_file_row_unless_linked("f", ["m-f-d1"])
    assert _statements(events) == [("LOCK", "File"), ("SELECT", "file"), ("DELETE", "file2document"), ("SELECT", "file2document"), ("DELETE", "file")]
    deletes = [text for kind, text in events if kind == "sql" and text.startswith("DELETE")]
    assert '"file2document"."id" IN' in deletes[0] and "file_id" not in deletes[0]
    assert '"file"."id" =' in deletes[1]


# ── RC-171: LOCAL link ──────────────────────────────────────────────────────


def test_l6_link_writes_document_counter_and_mapping(db, events):
    _kb("B"), _file("f", "folder")
    del events[:]
    doc = FileService.link_local_file("f", _doc_row("d", "B"))
    assert _statements(events) == [("LOCK", "File"), ("SELECT", "file"), ("INSERT", "document"), ("UPDATE", "knowledgebase"), ("INSERT", "file2document")]
    assert _one_transaction(events)
    assert doc.id == "d" and _ids(Document) == ["d"] and Knowledgebase.get_by_id("B").doc_num == 1
    (link,) = File2Document.select()
    assert (link.file_id, link.document_id) == ("f", "d")


def test_l7_link_to_a_deleted_file_writes_nothing(db):
    _kb("B")
    assert FileService.link_local_file("gone", _doc_row("d", "B")) is None
    assert _ids(Document) == [] and _ids(File2Document) == [] and Knowledgebase.get_by_id("B").doc_num == 0


def test_l8_link_into_a_deleted_dataset_rolls_the_document_back(db):
    _file("f", "folder")
    with pytest.raises(RuntimeError, match="Knowledgebase"):
        FileService.link_local_file("f", _doc_row("d", "no-such-kb"))
    assert _ids(Document) == [] and _ids(File2Document) == []


def test_l9_convert_skips_a_file_deleted_after_it_was_read(db, monkeypatch):
    # _convert_files read the File; the delete committed before the link's transaction.
    _kb("B"), _kb("C")
    stale = SimpleNamespace(id="f", type="pdf", name="f.pdf", location="loc", size=3, source_type=FileSource.LOCAL)
    monkeypatch.setattr(file2document_api.FileService, "get_by_id", classmethod(lambda cls, _id: (True, stale)))
    file2document_api._convert_files(["f"], ["B", "C"], "u", "add")
    assert _ids(Document) == [] and _ids(File2Document) == []


def test_l10_delete_after_a_committed_link_keeps_the_file_for_the_new_document(db):
    # The schedule of RC-171 in order: the delete read [m1], the link commits, the row step runs.
    _kb("B"), _file("f", "folder"), _map("f", "d-old", map_id="m1")
    read_by_the_delete = [m.id for m in File2DocumentService.get_by_file_id("f")]
    FileService.link_local_file("f", _doc_row("d-new", "B"))
    assert FileService.delete_file_row_unless_linked("f", read_by_the_delete) is False
    assert File2DocumentService.get_storage_address(doc_id="d-new") == ("folder", "loc")


# ── RC-172: document inserters ──────────────────────────────────────────────


def test_i1_upload_rows_are_one_transaction(db, events):
    _kb("A")
    del events[:]
    doc = FileService.insert_document_with_file(_doc_row("d", "A", location="book.pdf"), "folder-A", "t-1")
    assert _statements(events) == [("INSERT", "document"), ("UPDATE", "knowledgebase"), ("SELECT", "file2document"), ("INSERT", "file"), ("INSERT", "file2document")]
    assert _one_transaction(events)
    assert doc.id == "d" and Knowledgebase.get_by_id("A").doc_num == 1
    (link,) = File2Document.select()
    row = File.get_by_id(link.file_id)
    assert link.document_id == "d"
    assert (row.parent_id, row.tenant_id, row.created_by, row.name, row.location, row.size, row.source_type, row.type) == ("folder-A", "t-1", "t-1", "d.pdf", "book.pdf", 3, FileSource.KNOWLEDGEBASE, "pdf")


def test_i2_upload_into_a_deleted_dataset_writes_no_row(db):
    with pytest.raises(RuntimeError, match="Knowledgebase"):
        FileService.insert_document_with_file(_doc_row("d", "gone"), "folder-A", "t-1")
    assert _ids(Document) == [] and _ids(File) == [] and _ids(File2Document) == []


def test_i3_a_failing_mapping_insert_rolls_document_counter_and_file_back(db, monkeypatch):
    _kb("A")
    original = File2Document.save

    def failing_save(self, *a, **k):
        raise peewee.IntegrityError("mapping insert failed")

    monkeypatch.setattr(File2Document, "save", failing_save)
    with pytest.raises(peewee.IntegrityError):
        FileService.insert_document_with_file(_doc_row("d", "A"), "folder-A", "t-1")
    monkeypatch.setattr(File2Document, "save", original)
    assert _ids(Document) == [] and _ids(File) == [] and Knowledgebase.get_by_id("A").doc_num == 0


def test_i4_a_document_id_that_already_has_a_mapping_gets_no_second_file(db):
    _kb("A"), _map("old-file", "d")
    FileService.insert_document_with_file(_doc_row("d", "A"), "folder-A", "t-1")
    assert _ids(Document) == ["d"] and _ids(File) == [] and _ids(File2Document) == ["m-old-file-d"]


def test_i5_document_insert_into_a_deleted_dataset_leaves_no_document(db):
    with pytest.raises(RuntimeError, match="Knowledgebase"):
        DocumentService.insert(_doc_row("d", "gone"))
    assert _ids(Document) == []


def test_i6_document_insert_counts_on_the_dataset(db):
    _kb("A")
    assert DocumentService.insert(_doc_row("d", "A")).id == "d"
    assert _ids(Document) == ["d"] and Knowledgebase.get_by_id("A").doc_num == 1


# ── RC-172: dataset delete row step ─────────────────────────────────────────


def test_d4_row_step_deletes_the_row_and_only_the_datasets_own_folders(db):
    _kb("A", name="Shared"), _kb("A2", tenant="t-2", name="Shared")
    owner, member, other = _tree("t-1"), _tree("t-1", user="u-2"), _tree("t-2")
    _folder("own-1", owner, name="Shared"), _folder("own-2", member, name="Shared")  # one folder per uploading user
    _folder("foreign", other, tenant="t-2", name="Shared")  # RC-148: another tenant's dataset of the same name
    _folder("sibling", owner, name="Other")
    _folder("local-same-name", "root-t-1", name="Shared", source_type="")
    before = set(_ids(File))
    assert FileService.delete_dataset_rows("A") == "deleted"
    assert _ids(Knowledgebase) == ["A2"]
    assert before - set(_ids(File)) == {"own-1", "own-2"}


def test_d4b_a_dataset_named_like_the_container_never_deletes_the_container(db):
    _kb("A", name=".knowledgebase")
    container = _tree("t-1")
    _folder("own", container, name=".knowledgebase")
    _folder("orphan-container", "missing-root", name=".knowledgebase")
    assert FileService.delete_dataset_rows("A") == "deleted"
    assert "own" not in _ids(File) and container in _ids(File) and "orphan-container" in _ids(File)


def test_d4c_a_dataset_folder_directly_under_a_root_is_the_datasets(db):
    # Not created by the upload path today; the identity excludes only the container row itself.
    _kb("A", name="X")
    _folder("root-t-1", "root-t-1", name="/", source_type="")
    _folder("own", "root-t-1", name="X")
    assert FileService.delete_dataset_rows("A") == "deleted"
    assert _ids(File) == ["root-t-1"]


def test_d5_a_dataset_that_still_has_a_document_is_left_untouched(db):
    _kb("A")
    container = _tree("t-1")
    _folder("own", container, name="A"), _doc("late", "A")
    before = _ids(File)
    assert FileService.delete_dataset_rows("A") == "changed"
    assert _ids(Knowledgebase) == ["A"] and _ids(File) == before and _ids(Document) == ["late"]


def test_d6_missing_dataset(db):
    assert FileService.delete_dataset_rows("gone") == "missing"


def test_d7_row_step_locks_the_dataset_first_then_reads_documents_then_deletes_by_id(db, events):
    _kb("A")
    container = _tree("t-1")
    _folder("own", container, name="A")
    del events[:]
    FileService.delete_dataset_rows("A")
    assert _statements(events) == [("LOCK", "Knowledgebase"), ("SELECT", "knowledgebase"), ("SELECT", "document"), ("SELECT", "file"), ("DELETE", "file"), ("DELETE", "knowledgebase")]
    deletes = [text for kind, text in events if kind == "sql" and text.startswith("DELETE")]
    assert '"file"."id" IN' in deletes[0] and '"knowledgebase"."id" =' in deletes[1]
    assert _one_transaction(events)


def test_d8_an_upload_after_the_delete_writes_nothing(db):
    # The schedule of RC-172 in order: the delete commits, then the upload's transaction runs.
    _kb("A")
    container = _tree("t-1")
    _folder("own", container, name="A")
    assert FileService.delete_dataset_rows("A") == "deleted"
    with pytest.raises(RuntimeError, match="Knowledgebase"):
        FileService.insert_document_with_file(_doc_row("d", "A"), "own", "t-1")
    assert _ids(Document) == [] and _ids(File2Document) == [] and "own" not in _ids(File)


def test_d9_an_upload_before_the_delete_makes_it_refuse(db):
    _kb("A")
    container = _tree("t-1")
    _folder("own", container, name="A")
    FileService.insert_document_with_file(_doc_row("d", "A"), "own", "t-1")
    assert FileService.delete_dataset_rows("A") == "changed"
    assert File2DocumentService.get_storage_address(doc_id="d") == ("A", "k")


# ── RC-126: dataset rename ──────────────────────────────────────────────────


def _renamed(kb_id, data):
    updated, refusal = FileService.update_dataset_and_rename_folders(kb_id, data)
    return updated, refusal, Knowledgebase.get_by_id(kb_id).name


def _names(*file_ids):
    return [File.get_by_id(file_id).name for file_id in file_ids]


def test_r1_rename_renames_every_folder_of_the_dataset_and_nothing_else(db):
    _kb("A", name="Old"), _kb("A2", tenant="t-2", name="Old")
    owner, member, other = _tree("t-1"), _tree("t-1", user="u-2"), _tree("t-2")
    _folder("own-1", owner, name="Old"), _folder("own-2", member, name="Old")
    _folder("foreign", other, tenant="t-2", name="Old"), _folder("sibling", owner, name="Other")
    _file("child", "own-1", name="Old", source_type=FileSource.KNOWLEDGEBASE)  # a document's File named like the dataset
    assert _renamed("A", {"name": "New", "description": "d"}) == (1, None, "New")
    assert _names("own-1", "own-2", "foreign", "sibling", "child", owner) == ["New", "New", "Old", "Other", "Old", ".knowledgebase"]
    assert Knowledgebase.get_by_id("A").description == "d" and Knowledgebase.get_by_id("A2").name == "Old"


@pytest.mark.parametrize("where", ["same-parent", "other-users-container"])
def test_r2_a_leftover_folder_with_the_new_name_refuses_the_whole_update(db, where):
    _kb("A", name="Old")
    owner, member = _tree("t-1"), _tree("t-1", user="u-2")
    _folder("own", owner, name="Old")
    _folder("leftover", owner if where == "same-parent" else member, name="New")
    assert _renamed("A", {"name": "New", "description": "d"}) == (0, "Dataset folder name 'New' already exists", "Old")
    assert _names("own", "leftover") == ["Old", "New"] and Knowledgebase.get_by_id("A").description is None


def test_r2b_a_leftover_refuses_even_when_the_dataset_has_no_folder_yet(db):
    _kb("A", name="Old")
    _folder("leftover", _tree("t-1"), name="New")
    assert _renamed("A", {"name": "New"}) == (0, "Dataset folder name 'New' already exists", "Old")


def test_r2c_another_tenants_folder_with_the_new_name_does_not_refuse(db):
    _kb("A", name="Old")
    _folder("own", _tree("t-1"), name="Old"), _folder("foreign", _tree("t-2"), tenant="t-2", name="New")
    assert _renamed("A", {"name": "New"}) == (1, None, "New")


@pytest.mark.parametrize("ftype, source_type", [("folder", ""), ("pdf", ""), ("pdf", FileSource.KNOWLEDGEBASE)])
def test_r2d_any_row_with_the_new_name_beside_the_folder_refuses(db, ftype, source_type):
    # The upload's folder lookup matches by tenant, parent and name only: such a row would become a second "folder".
    _kb("A", name="Old")
    owner = _tree("t-1")
    _folder("own", owner, name="Old")
    _file("beside", owner, name="New", ftype=ftype, source_type=source_type)
    assert FileService.dataset_folder_name_taken("t-1", "Old", "New") is True
    assert _renamed("A", {"name": "New"}) == (0, "Dataset folder name 'New' already exists", "Old")
    assert _names("own") == ["Old"]


def test_r2e_a_row_with_the_new_name_elsewhere_does_not_refuse(db):
    _kb("A", name="Old")
    owner = _tree("t-1")
    _folder("own", owner, name="Old")
    _file("elsewhere", "root-t-1", name="New")  # not beside the dataset folder
    _file("other-tenant", owner, tenant="t-2", name="New")
    assert _renamed("A", {"name": "New"}) == (1, None, "New")


def _flaky_row_update(monkeypatch, error):
    original, calls = KnowledgebaseService.update_by_id_in_transaction, []

    def flaky(kb_id, data):
        calls.append(kb_id)
        if len(calls) == 1:
            raise error
        return original(kb_id, data)

    monkeypatch.setattr(KnowledgebaseService, "update_by_id_in_transaction", flaky)
    monkeypatch.setattr(common_service.time, "sleep", lambda _seconds: None)
    return calls


def test_r12_a_deadlock_victim_retries_the_whole_transaction(db, monkeypatch):
    _kb("A", name="Old")
    _folder("own", _tree("t-1"), name="Old")
    calls = _flaky_row_update(monkeypatch, peewee.OperationalError(1213, "Deadlock found when trying to get lock"))
    assert _renamed("A", {"name": "New"}) == (1, None, "New")
    assert len(calls) == 2 and _names("own") == ["New"]


def test_r12b_any_other_database_error_is_not_replayed(db, monkeypatch):
    # A lost reply can hide a commit; repeating the transaction could undo a later rename (code review r2, A8).
    _kb("A", name="Old")
    _folder("own", _tree("t-1"), name="Old")
    calls = _flaky_row_update(monkeypatch, peewee.OperationalError(2013, "Lost connection to MySQL server during query"))
    with pytest.raises(peewee.OperationalError):
        FileService.update_dataset_and_rename_folders("A", {"name": "New"})
    assert len(calls) == 1 and Knowledgebase.get_by_id("A").name == "Old" and _names("own") == ["Old"]


def test_r13_a_failing_folder_update_rolls_the_name_back(db, monkeypatch):
    _kb("A", name="Old")
    _folder("own", _tree("t-1"), name="Old")
    def failing_update(cls, *_a, **_k):
        raise RuntimeError("folder update failed")

    with monkeypatch.context() as patch:
        patch.setattr(File, "update", classmethod(failing_update))
        with pytest.raises(RuntimeError, match="folder update failed"):
            FileService.update_dataset_and_rename_folders("A", {"name": "New"})
    assert Knowledgebase.get_by_id("A").name == "Old" and _names("own") == ["Old"]


def test_r3_a_dataset_without_a_folder_creates_none(db):
    _kb("A", name="Old")
    container = _tree("t-1")
    before = _ids(File)
    assert _renamed("A", {"name": "New"}) == (1, None, "New")
    assert _ids(File) == before and container in before


def test_r4_case_only_rename_renames_the_folder(db):
    _kb("A", name="Old")
    _folder("own", _tree("t-1"), name="Old")
    assert _renamed("A", {"name": "old"}) == (1, None, "old")
    assert _names("own") == ["old"]


def test_r5_the_current_name_sent_again_touches_no_folder(db, events):
    _kb("A", name="Old")
    _folder("own", _tree("t-1"), name="Old")
    stamp = File.get_by_id("own").update_time
    del events[:]
    assert _renamed("A", {"name": "Old", "description": "d"}) == (1, None, "Old")
    assert [s for s in _statements(events) if s[1] == "file"] == []
    assert File.get_by_id("own").update_time == stamp and Knowledgebase.get_by_id("A").description == "d"


def test_r6_missing_dataset_updates_nothing(db):
    assert FileService.update_dataset_and_rename_folders("gone", {"name": "New"}) == (0, None)


def test_r7_the_rename_is_decided_on_the_locked_row_not_on_the_callers_copy(db):
    # The caller read "Old"; another rename committed "Mid" before this transaction. The folders are "Mid" now.
    _kb("A", name="Mid")
    _folder("own", _tree("t-1"), name="Mid")
    assert _renamed("A", {"name": "New"}) == (1, None, "New")
    assert _names("own") == ["New"]


def test_r8_rename_locks_the_dataset_first_and_renames_by_primary_key(db, events):
    _kb("A", name="Old")
    _folder("own", _tree("t-1"), name="Old")
    del events[:]
    FileService.update_dataset_and_rename_folders("A", {"name": "New"})
    # RC-172 G-1: the tenant id is read before the transaction; inside it the tenant row is locked first, then the
    # dataset row, then the name check (the third knowledgebase SELECT) and the folder reads.
    assert _statements(events) == [
        ("SELECT", "knowledgebase"),
        ("LOCK", "Tenant"), ("SELECT", "tenant"),
        ("LOCK", "Knowledgebase"), ("SELECT", "knowledgebase"),
        ("SELECT", "knowledgebase"), ("SELECT", "file"), ("SELECT", "file"), ("SELECT", "file"),
        ("UPDATE", "knowledgebase"), ("UPDATE", "file"),
    ]
    updates = [text for kind, text in events if kind == "sql" and text.startswith("UPDATE")]
    assert '"knowledgebase"."id" =' in updates[0] and '"file"."id" IN' in updates[1]
    sql = [text for kind, text in events if kind == "sql"]
    assert [text for text in sql if text.split()[0] == "BEGIN"] == ["BEGIN"] and sql[1] == "BEGIN" and sql[0].startswith("SELECT")


def test_r9_name_taken_precheck(db):
    owner = _tree("t-1")
    _folder("own", owner, name="Old")
    assert FileService.dataset_folder_name_taken("t-1", "Old", "New") is False
    assert FileService.dataset_folder_name_taken("t-1", "Old", "Old") is False  # its own folder is not a collision
    _folder("leftover", owner, name="New")
    assert FileService.dataset_folder_name_taken("t-1", "Old", "New") is True
    assert FileService.dataset_folder_name_taken("t-2", "Old", "New") is False


def test_r10_rename_upload_delete_leaves_no_folder_of_the_dataset(db):
    # The register's pin: rename, upload, delete.
    _kb("A", name="Old")
    container = _tree("t-1")
    first = FileService.dataset_folder("A", container)
    assert _renamed("A", {"name": "New"}) == (1, None, "New")
    after_rename = FileService.dataset_folder("A", container)
    assert after_rename["id"] == first["id"] and after_rename["name"] == "New"  # the upload finds the renamed folder; no second folder
    assert FileService.delete_dataset_rows("A") == "deleted"
    assert _ids(File) == sorted([container, "root-t-1"])


def test_r11_update_by_id_and_its_transaction_form_write_the_same_statement(db, events):
    _kb("A")
    del events[:]
    assert KnowledgebaseService.update_by_id("A", {"description": "one"}) == 1
    with db.connection_context():
        assert KnowledgebaseService.update_by_id_in_transaction("A", {"description": "two"}) == 1
    first, second = [text for kind, text in events if kind == "sql" and text.startswith("UPDATE")]
    assert first == second and Knowledgebase.get_by_id("A").description == "two"


# ── RC-152: user delete, owned tenant ───────────────────────────────────────


class _Storage:
    def __init__(self):
        self.removed = []

    def rm(self, bucket, key, *_a, **_k):
        self.removed.append((bucket, key))

    def bucket_exists(self, _bucket):
        return False


def _deleted_users_files():
    """User X (tenant ``x``) is deleted. X's dataset ``KX`` held ``d-own``; another tenant's dataset ``KY`` holds
    ``d-survivor``, linked to X's LOCAL file ``shared``."""
    _kb("KY", tenant="y")
    _folder("x-root", "x-root", tenant="x", name="/", source_type="")
    _folder("x-dir", "x-root", tenant="x", source_type="")
    _file("shared", "x-dir", tenant="x", location="shared.pdf")
    _file("own-only", "x-dir", tenant="x", location="own.pdf")
    _file("unmapped", "x-dir", tenant="x")
    _file("dangling", "x-dir", tenant="x")
    _file("y-file", "y-dir", tenant="y")
    _doc("d-survivor", "KY", location="shared.pdf"), _doc("d-y", "KY")
    # d-own (X's document) is already deleted when the File step runs: its mappings name no Document.
    _map("shared", "d-own"), _map("shared", "d-survivor"), _map("own-only", "d-own"), _map("dangling", "d-never"), _map("y-file", "d-y")


def test_k1_a_file_a_surviving_document_maps_is_kept_with_its_mapping(db, monkeypatch):
    storage = _Storage()
    monkeypatch.setattr(settings, "STORAGE_IMPL", storage)
    _deleted_users_files()
    rows, mappings, kept = FileService.release_files_of_deleted_tenant("x", ["d-own"])
    assert (rows, mappings, kept) == (5, 3, 1)  # x-root, x-dir, own-only, unmapped, dangling; 2 by document + 1 dangling
    assert _ids(File) == ["shared", "y-file"]
    assert _ids(File2Document) == ["m-shared-d-survivor", "m-y-file-d-y"]
    assert File2DocumentService.get_storage_address(doc_id="d-survivor") == ("x-dir", "shared.pdf")
    assert storage.removed == []  # no object is removed in this step


def test_k2_without_documents_only_the_file_rule_runs(db, monkeypatch):
    monkeypatch.setattr(settings, "STORAGE_IMPL", _Storage())
    _deleted_users_files()
    rows, mappings, kept = FileService.release_files_of_deleted_tenant("x", [])
    # Nothing is deleted by document id; the mappings to the missing d-own on released Files go with their Files.
    assert kept == 1 and _ids(File) == ["shared", "y-file"]
    assert _ids(File2Document) == ["m-shared-d-own", "m-shared-d-survivor", "m-y-file-d-y"]
    assert (rows, mappings) == (5, 2)


def test_k3_a_tenant_without_survivors_loses_every_file_row(db, monkeypatch):
    monkeypatch.setattr(settings, "STORAGE_IMPL", _Storage())
    _folder("x-root", "x-root", tenant="x", name="/", source_type="")
    _file("f", "x-root", tenant="x"), _map("f", "d-own")
    assert FileService.release_files_of_deleted_tenant("x", ["d-own"]) == (2, 1, 0)
    assert _ids(File) == [] and _ids(File2Document) == []


def test_k6_a_link_committed_after_the_read_keeps_the_file_and_its_mapping(db, monkeypatch):
    """The interleaving of the lock review (F1): the release read its mappings; a LOCAL link of ``own-only`` commits;
    the row step then runs. The File and the new mapping stay, and the new document resolves its object."""
    monkeypatch.setattr(settings, "STORAGE_IMPL", _Storage())
    _deleted_users_files()
    original = FileService.delete_file_row_unless_linked
    linked = []

    def link_then_release(file_id, mapping_ids):
        if file_id == "own-only" and not linked:
            linked.append(FileService.link_local_file("own-only", _doc_row("d-late", "KY", location="own.pdf")))
        return original(file_id, mapping_ids)

    monkeypatch.setattr(FileService, "delete_file_row_unless_linked", link_then_release)
    rows, mappings, kept = FileService.release_files_of_deleted_tenant("x", ["d-own"])
    assert linked and (rows, mappings, kept) == (4, 3, 2)  # own-only is kept beside shared
    assert _ids(File) == ["own-only", "shared", "y-file"]
    assert sorted((m.file_id, m.document_id) for m in File2Document.select()) == [("own-only", "d-late"), ("shared", "d-survivor"), ("y-file", "d-y")]
    assert File2DocumentService.get_storage_address(doc_id="d-late") == ("x-dir", "own.pdf")


def test_k7_release_takes_each_file_through_the_locked_row_step(db, monkeypatch, events):
    monkeypatch.setattr(settings, "STORAGE_IMPL", _Storage())
    _deleted_users_files()
    del events[:]
    FileService.release_files_of_deleted_tenant("x", ["d-own"])
    statements = _statements(events)
    assert statements.count(("LOCK", "File")) == 5  # every released File, none of the kept one
    deletes = [text for kind, text in events if kind == "sql" and text.startswith("DELETE")]
    # After the delete by document id, no statement deletes mappings by file id or File rows by a list of ids.
    assert all('"file2document"."id" IN' in d or '"file"."id" =' in d for d in deletes[1:]) and "document_id" in deletes[0]


def test_k5_a_tenant_whose_only_file_is_kept_deletes_nothing(db, monkeypatch):
    monkeypatch.setattr(settings, "STORAGE_IMPL", _Storage())
    _kb("KY", tenant="y"), _doc("d-survivor", "KY")
    _file("shared", "x-dir", tenant="x"), _map("shared", "d-survivor")
    assert FileService.release_files_of_deleted_tenant("x", []) == (0, 0, 1)
    assert _ids(File) == ["shared"] and _ids(File2Document) == ["m-shared-d-survivor"]


def test_d10_a_dataset_without_folder_rows_is_deleted(db):
    _kb("A")
    _tree("t-1")
    before = _ids(File)
    assert FileService.delete_dataset_rows("A") == "deleted"
    assert _ids(Knowledgebase) == [] and _ids(File) == before


def test_k4_delete_user_data_step_one_uses_the_rule(db, monkeypatch):
    """Wiring: the owned-tenant step calls the rule with the tenant's document ids and reports the kept count."""
    storage = _Storage()
    monkeypatch.setattr(settings, "STORAGE_IMPL", storage)
    monkeypatch.setattr(settings, "docStoreConn", MagicMock(), raising=False)
    _deleted_users_files()
    usr = SimpleNamespace(id="x", is_active="0", is_superuser=False)
    stubbed = ("UserService", "UserTenantService", "KnowledgebaseService", "DocumentService", "DocMetadataService", "TaskService", "MCPServerService", "SearchService",
               "TenantLangfuseService", "MemoryService", "MessageService", "TenantService")
    for name in stubbed:
        monkeypatch.setattr(user_account_service, name, MagicMock())
    monkeypatch.setattr(user_account_service.UserService, "filter_by_id", lambda _id: usr)
    monkeypatch.setattr(user_account_service.UserTenantService, "get_user_tenant_relation_by_user_id", lambda _id: [{"id": "ut", "tenant_id": "x", "role": "owner"}])
    monkeypatch.setattr(user_account_service.KnowledgebaseService, "get_kb_ids", lambda _id: ["KX"])
    monkeypatch.setattr(user_account_service.DocumentService, "get_all_doc_ids_by_kb_ids", lambda _ids: [{"id": "d-own", "kb_id": "KX"}])
    monkeypatch.setattr(user_account_service.MemoryService, "get_by_tenant_id", lambda _id: [])
    monkeypatch.setattr(user_account_service, "delete_user_agents", lambda _id: {"agents_deleted_count": 0, "version_deleted_count": 0})
    monkeypatch.setattr(user_account_service, "delete_user_dialogs", lambda _id: {"dialogs_deleted_count": 0, "conversations_deleted_count": 0, "api_token_deleted_count": 0, "api4conversation_deleted_count": 0})
    result = user_account_service.delete_user_data("x")
    assert result["success"] is True, result
    assert "- Deleted 5 file records." in result["message"] and "- Kept 1 file records in this step: a document outside the deleted datasets still uses them." in result["message"]
    assert "- Deleted 3 document-file relation records." in result["message"]
    assert _ids(File) == ["shared", "y-file"]
    assert File2DocumentService.get_storage_address(doc_id="d-survivor") == ("x-dir", "shared.pdf")


# ── RC-126: repair of folders left behind by renames made before the fix ────


def _repair_module():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[5] / "scripts" / "repair_dataset_folder_orphans.py"
    spec = importlib.util.spec_from_file_location("repair_dataset_folder_orphans_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MODELS = {"Document": Document, "File": File, "File2Document": File2Document, "Knowledgebase": Knowledgebase}


def _doc_file(file_id, folder_id, doc_id, kb_id, tenant="t-1"):
    """A document of ``kb_id`` and its knowledgebase File under ``folder_id``."""
    _doc(doc_id, kb_id)
    _file(file_id, folder_id, tenant=tenant, source_type=FileSource.KNOWLEDGEBASE)
    _map(file_id, doc_id)


def _orphans(db):
    """Dataset A was renamed Old -> New before the fix. Its folders, one per state, each under its own container."""
    _kb("A", name="New"), _kb("B", name="Bee"), _kb("Y", tenant="t-2", name="Why")
    c1, c2, c3 = _tree("t-1"), _tree("t-1", user="u-2"), _tree("t-1", user="u-3")
    _folder("live", c1, name="Bee"), _doc_file("f-live", "live", "d-live", "B")  # a dataset's own folder: no finding
    _folder("o-empty", c1, name="Gone")
    _folder("o-renamed", c2, name="Old"), _doc_file("f-r", "o-renamed", "d-r", "A")
    _folder("o-split", c3, name="Old"), _doc_file("f-s", "o-split", "d-s", "A")
    _folder("new-own", c3, name="New"), _doc_file("f-n", "new-own", "d-n", "A")
    return c1, c2, c3


def test_o1_report_classifies_and_writes_nothing(db, events):
    repair = _repair_module()
    _orphans(db)
    del events[:]
    findings = {f["folder"]: f for f in repair.classify(MODELS)}
    assert {k: v["state"] for k, v in findings.items()} == {"o-empty": "empty", "o-renamed": "renamed", "o-split": "split"}
    assert findings["o-renamed"]["dataset"] == "A" and findings["o-renamed"]["dataset_name"] == "New"
    assert findings["o-split"]["target"] == "new-own" and findings["o-split"]["child_ids"] == ["f-s"]
    assert {verb for verb, _ in _statements(events)} == {"SELECT"}


@pytest.mark.parametrize("shape, reason", [
    ("unmapped", "a row without a mapped document"),
    ("document-missing", "a row without a mapped document"),
    ("two-datasets", "documents of more than one dataset"),
    ("other-tenant", "the documents' dataset is missing or of another tenant"),
    ("sub-folder", "a sub-folder"),
    ("local-row", "a row that is not a dataset File of the folder's tenant"),
    ("other-tenants-row", "a row that is not a dataset File of the folder's tenant"),
])
def test_o2_anything_else_is_reported_and_never_written(db, shape, reason):
    repair = _repair_module()
    _kb("A", name="New"), _kb("B", name="Bee"), _kb("Y", tenant="t-2", name="Why")
    _folder("o", _tree("t-1"), name="Old")
    if shape == "unmapped":
        _file("f", "o", source_type=FileSource.KNOWLEDGEBASE)
    elif shape == "document-missing":
        _file("f", "o", source_type=FileSource.KNOWLEDGEBASE), _map("f", "no-such-document")
    elif shape == "two-datasets":
        _doc_file("f1", "o", "d1", "A"), _doc_file("f2", "o", "d2", "B")
    elif shape == "other-tenant":
        _doc_file("f", "o", "d", "Y")
    elif shape == "local-row":
        # A LOCAL File's object is addressed by its parent id: moving the row would lose the object.
        _doc("d", "A"), _file("f", "o", source_type=FileSource.LOCAL), _map("f", "d")
    elif shape == "other-tenants-row":
        _doc_file("f", "o", "d", "A", tenant="t-2")
    else:
        _folder("sub", "o", name="sub", source_type="")
    (finding,) = repair.classify(MODELS)
    assert (finding["state"], finding["reason"]) == ("unresolved", reason)
    before = sorted((f.id, f.parent_id, f.name) for f in File.select())
    assert repair.apply_all([finding], MODELS, db) == {"o": "report-only"}
    assert sorted((f.id, f.parent_id, f.name) for f in File.select()) == before


def test_o3_the_container_and_a_live_datasets_folder_are_never_findings(db):
    repair = _repair_module()
    _kb("A", name="New")
    container = _tree("t-1")
    _folder("own", container, name="New")
    _folder("orphan-container", "missing-root", name=".knowledgebase")
    _folder("local-folder", "root-t-1", name="NoDataset", source_type="")
    assert repair.classify(MODELS) == []


def test_o4_apply_deletes_renames_and_moves(db):
    repair = _repair_module()
    c1, c2, c3 = _orphans(db)
    applied = repair.apply_all(repair.classify(MODELS), MODELS, db)
    assert applied == {"o-empty": "deleted", "o-renamed": "renamed", "o-split": "moved"}
    assert File.get_or_none(File.id == "o-empty") is None and File.get_or_none(File.id == "o-split") is None
    assert (File.get_by_id("o-renamed").name, File.get_by_id("o-renamed").parent_id) == ("New", c2)
    assert File.get_by_id("f-s").parent_id == "new-own" and File.get_by_id("f-r").parent_id == "o-renamed"
    assert File.get_by_id("f-live").parent_id == "live" and File.get_by_id("live").name == "Bee"
    assert _ids(File2Document) == ["m-f-live-d-live", "m-f-n-d-n", "m-f-r-d-r", "m-f-s-d-s"]
    assert repair.classify(MODELS) == []  # a second run finds nothing
    assert FileService.dataset_folder_name_taken("t-1", "Bee", "Old") is False  # the name is free for a rename again


def test_o7_two_leftovers_of_one_dataset_under_one_parent_never_become_two_folders(db):
    # Renamed twice before the fix: Old1 -> Old2 -> New, documents in both old folders, no folder named New.
    repair = _repair_module()
    _kb("A", name="New")
    container = _tree("t-1")
    _folder("o1", container, name="Old1"), _doc_file("f1", "o1", "d1", "A")
    _folder("o2", container, name="Old2"), _doc_file("f2", "o2", "d2", "A")
    first = repair.classify(MODELS)
    assert [(f["folder"], f["state"]) for f in first] == [("o1", "renamed"), ("o2", "unresolved")]
    assert repair.apply_all(first, MODELS, db) == {"o1": "renamed", "o2": "report-only"}
    second = repair.classify(MODELS)
    assert [(f["folder"], f["state"], f.get("target")) for f in second] == [("o2", "split", "o1")]
    assert repair.apply_all(second, MODELS, db) == {"o2": "moved"}
    folders = [f.id for f in File.select().where((File.parent_id == container) & (File.name == "New"))]
    assert folders == ["o1"] and File.get_by_id("f2").parent_id == "o1" and repair.classify(MODELS) == []


@pytest.mark.parametrize("state, change, answer", [
    ("empty", "dataset-created", "skipped: a dataset has this name now"),
    ("renamed", "row-beside", "skipped: a row with the dataset's name exists beside the folder now"),
    ("split", "target-gone", "skipped: the dataset's folder changed since the report"),
    ("split", "row-turned-local", "skipped: a row under the folder is not a dataset File of the folder's tenant"),
    ("renamed", "row-turned-foreign", "skipped: a row under the folder is not a dataset File of the folder's tenant"),
    ("empty", "child-added", "skipped: the folder is no longer empty"),
    ("empty", "renamed", "skipped: the folder changed since the report"),
    ("split", "child-added", "skipped: the folder's rows changed since the report"),
    ("renamed", "deleted", "skipped: the folder changed since the report"),
])
def test_o5_apply_skips_a_folder_that_changed_since_the_report(db, state, change, answer):
    repair = _repair_module()
    _orphans(db)
    finding = next(f for f in repair.classify(MODELS) if f["state"] == state)
    if change == "dataset-created":
        _kb("late-kb", name=finding["name"])
    elif change == "row-beside":
        _file("beside", finding["parent"], name=finding["dataset_name"])
    elif change == "target-gone":
        File.delete().where(File.id == finding["target"]).execute()
    elif change == "row-turned-local":
        File.update(source_type=FileSource.LOCAL).where(File.parent_id == finding["folder"]).execute()
    elif change == "row-turned-foreign":
        File.update(tenant_id="t-2").where(File.parent_id == finding["folder"]).execute()
    elif change == "child-added":
        _file("late", finding["folder"], source_type=FileSource.KNOWLEDGEBASE)
    elif change == "renamed":
        File.update(name="Other").where(File.id == finding["folder"]).execute()
    else:
        File.delete().where(File.id == finding["folder"]).execute()
    before = sorted((f.id, f.parent_id, f.name) for f in File.select())
    assert repair.apply_one(finding, MODELS, db) == answer
    assert sorted((f.id, f.parent_id, f.name) for f in File.select()) == before


def test_o6_apply_locks_the_folder_first_and_writes_by_primary_key(db, events):
    repair = _repair_module()
    _orphans(db)
    finding = next(f for f in repair.classify(MODELS) if f["state"] == "split")
    del events[:]
    repair.apply_one(finding, MODELS, db)
    assert _statements(events) == [("LOCK", "File"), ("SELECT", "file"), ("SELECT", "knowledgebase"), ("SELECT", "file"), ("SELECT", "file"), ("UPDATE", "file"), ("DELETE", "file")]
    writes = [text for kind, text in events if kind == "sql" and text.split()[0] in ("UPDATE", "DELETE")]
    assert '"file"."id" IN' in writes[0] and '"file"."id" =' in writes[1] and _one_transaction(events)


# ── RC-172 G-1: a dataset name is unique per tenant under the tenant row lock ──
# Record: docs/develop/audits/prodbug_round4_20261025/rc172_g1_dataset_name_unique_20261128.md


def _committed_while_waiting_for_the_tenant_lock(monkeypatch, write):
    """Run ``write`` at the moment the tenant lock is granted: what another holder committed just before."""
    original = KnowledgebaseService.lock_tenant_for_dataset_names

    def locked(tenant_id):
        granted = original(tenant_id)
        write()
        return granted

    monkeypatch.setattr(KnowledgebaseService, "lock_tenant_for_dataset_names", staticmethod(locked))


def test_n1_rename_to_another_datasets_name_is_refused_and_writes_nothing(db):
    _kb("A", name="Old"), _kb("B", name="Taken")
    _folder("own", _tree("t-1"), name="Old")
    assert _renamed("A", {"name": "Taken", "description": "d"}) == (0, "Dataset name 'Taken' already exists", "Old")
    assert _names("own") == ["Old"] and Knowledgebase.get_by_id("A").description is None


def test_n2_another_tenants_dataset_with_the_name_does_not_refuse(db):
    _kb("A", name="Old"), _kb("B", tenant="t-2", name="Taken")
    assert _renamed("A", {"name": "Taken"}) == (1, None, "Taken")


def test_n3_an_invalid_namesake_does_not_refuse(db):
    _kb("A", name="Old"), _kb("B", name="Taken")
    Knowledgebase.update(status="0").where(Knowledgebase.id == "B").execute()
    assert _renamed("A", {"name": "Taken"}) == (1, None, "Taken")


def test_n4_the_name_check_excludes_the_own_row_by_id(db, events):
    # MySQL compares the name case- and accent-insensitively, so the own row matches a case-only rename by name
    # (read-only prod probe in the record); SQLite cannot show that, the statement can.
    _kb("A", name="Old")
    del events[:]
    assert _renamed("A", {"name": "old"})[:2] == (1, None)
    checks = [text for kind, text in events if kind == "sql" and text.startswith("SELECT") and '"name" =' in text and 'FROM "knowledgebase"' in text]
    assert len(checks) == 1 and '"id" !=' in checks[0] and '"tenant_id" =' in checks[0] and '"status" =' in checks[0]


def test_n5_the_check_sees_a_name_committed_before_the_lock_was_granted(db, monkeypatch):
    # The caller's unlocked check saw the name free; another rename or create committed it while this one waited.
    _kb("A", name="Old")
    _folder("own", _tree("t-1"), name="Old")
    _committed_while_waiting_for_the_tenant_lock(monkeypatch, lambda: _kb("late", name="New"))
    assert _renamed("A", {"name": "New"}) == (0, "Dataset name 'New' already exists", "Old")
    assert _names("own") == ["Old"]


def test_n6_a_dataset_whose_tenant_row_is_gone_is_not_renamed(db, events):
    _kb("A", name="Old")
    Tenant.delete().where(Tenant.id == "t-1").execute()
    del events[:]
    assert _renamed("A", {"name": "New"}) == (0, "Tenant not found", "Old")
    assert ("LOCK", "Knowledgebase") not in _statements(events)


def test_n7_a_dataset_that_changed_tenant_between_the_read_and_the_lock_fails(db, monkeypatch):
    _kb("A", name="Old"), _kb("B", tenant="t-2")
    _committed_while_waiting_for_the_tenant_lock(monkeypatch, lambda: Knowledgebase.update(tenant_id="t-2").where(Knowledgebase.id == "A").execute())
    with pytest.raises(RuntimeError, match="changed its tenant"):
        FileService.update_dataset_and_rename_folders("A", {"name": "New"})
    assert Knowledgebase.get_by_id("A").name == "Old"


def test_n8_unlocked_name_check(db):
    _kb("A", name="Old"), _kb("B", name="Taken"), _kb("C", tenant="t-2", name="Elsewhere")
    assert KnowledgebaseService.dataset_name_taken("t-1", "Taken", exclude_id="A") is True
    assert KnowledgebaseService.dataset_name_taken("t-1", "Old", exclude_id="A") is False  # its own row
    assert KnowledgebaseService.dataset_name_taken("t-1", "Old") is True
    assert KnowledgebaseService.dataset_name_taken("t-1", "Elsewhere", exclude_id="A") is False
    assert KnowledgebaseService.dataset_name_taken("t-1", "Free", exclude_id="A") is False


def _payload(kb_id, name, tenant="t-1"):
    return {"id": kb_id, "tenant_id": tenant, "name": name, "embd_id": "e", "created_by": tenant, "parser_id": "naive", "parser_config": {"chunk_token_num": 512}}


def _tenant(tenant="t-1"):
    Tenant.get_or_create(id=tenant, defaults={"llm_id": "", "embd_id": "", "asr_id": "", "img2txt_id": "", "rerank_id": "", "parser_ids": ""})


def test_c1_create_keeps_a_free_name_and_inserts_the_payload(db):
    _tenant()
    assert KnowledgebaseService.save_with_unique_name(_payload("K", "Books")) == (True, "Books")
    row = Knowledgebase.get_by_id("K")
    assert (row.name, row.tenant_id, row.embd_id, row.parser_id, row.parser_config) == ("Books", "t-1", "e", "naive", {"chunk_token_num": 512})


def test_c2_two_creates_of_one_name_get_two_names(db):
    # The register's shape: both passed the unlocked suffix rule with "Books".
    _tenant()
    assert KnowledgebaseService.save_with_unique_name(_payload("K1", "Books"), "Books") == (True, "Books")
    assert KnowledgebaseService.save_with_unique_name(_payload("K2", "Books"), "Books") == (True, "Books(1)")
    assert KnowledgebaseService.save_with_unique_name(_payload("K3", "Books"), "Books") == (True, "Books(2)")
    assert sorted(k.name for k in Knowledgebase.select()) == ["Books", "Books(1)", "Books(2)"]


def test_c3_the_suffix_rule_runs_on_the_requested_name_not_on_the_unlocked_candidate(db):
    # The unlocked rule chose "Books(1)" while "Books" existed; that dataset was renamed since, so "Books" is free.
    _kb("old", name="Books(1)")
    assert KnowledgebaseService.save_with_unique_name(_payload("K", "Books(1)"), "Books") == (True, "Books")


def test_c4_the_name_is_chosen_after_the_lock_was_granted(db, monkeypatch):
    _tenant()
    _committed_while_waiting_for_the_tenant_lock(monkeypatch, lambda: _kb("late", name="Books"))
    assert KnowledgebaseService.save_with_unique_name(_payload("K", "Books"), "Books") == (True, "Books(1)")


def test_c5_create_locks_the_tenant_first_in_one_transaction(db, events):
    _tenant()
    del events[:]
    KnowledgebaseService.save_with_unique_name(_payload("K", "Books"), "Books")
    assert _statements(events) == [("LOCK", "Tenant"), ("SELECT", "tenant"), ("SELECT", "knowledgebase"), ("INSERT", "knowledgebase")]
    assert _one_transaction(events)
    lock = next(text for kind, text in events if kind == "sql" and 'FROM "tenant"' in text)
    assert '"id" =' in lock


def test_c6_create_for_a_missing_tenant_writes_nothing(db):
    assert KnowledgebaseService.save_with_unique_name(_payload("K", "Books"), "Books") == (False, "Tenant not found")
    assert _ids(Knowledgebase) == []


def test_c7_other_tenants_and_invalid_namesakes_do_not_suffix(db):
    _tenant(), _kb("other", tenant="t-2", name="Books"), _kb("dead", name="Books")
    Knowledgebase.update(status="0").where(Knowledgebase.id == "dead").execute()
    assert KnowledgebaseService.save_with_unique_name(_payload("K", "Books"), "Books") == (True, "Books")


def _flaky_insert(monkeypatch, error):
    original, calls = Knowledgebase.save, []

    def flaky(self, *a, **k):
        calls.append(self.id)
        if len(calls) == 1:
            raise error
        return original(self, *a, **k)

    monkeypatch.setattr(Knowledgebase, "save", flaky)
    monkeypatch.setattr(common_service.time, "sleep", lambda _seconds: None)
    return calls


def test_c8_a_deadlock_victim_retries_the_create(db, monkeypatch):
    _tenant()
    calls = _flaky_insert(monkeypatch, peewee.OperationalError(1213, "Deadlock found when trying to get lock"))
    assert KnowledgebaseService.save_with_unique_name(_payload("K", "Books"), "Books") == (True, "Books")
    assert len(calls) == 2 and _ids(Knowledgebase) == ["K"]


def test_c8b_any_other_database_error_is_not_replayed(db, monkeypatch):
    _tenant()
    calls = _flaky_insert(monkeypatch, peewee.OperationalError(2013, "Lost connection to MySQL server during query"))
    with pytest.raises(peewee.OperationalError):
        KnowledgebaseService.save_with_unique_name(_payload("K", "Books"), "Books")
    assert len(calls) == 1 and _ids(Knowledgebase) == []


# ── RC-126 G-3: the dataset folder is resolved under the knowledgebase row lock ──
# Record: docs/develop/audits/prodbug_round4_20261025/rc126_g3_upload_rename_20261128.md


def test_g1_an_existing_folder_is_returned_and_nothing_is_written(db, events):
    _kb("A", name="Books")
    container = _tree("t-1")
    _folder("own", container, name="Books")
    del events[:]
    assert FileService.dataset_folder("A", container)["id"] == "own"
    assert [s for s in _statements(events) if s[0] != "SELECT"] == [("LOCK", "Knowledgebase")]


def test_g2_a_missing_folder_is_created_with_the_rows_of_the_old_helper(db):
    _kb("A", name="Books")
    container = _tree("t-1")
    folder = FileService.dataset_folder("A", container)
    row = File.get_by_id(folder["id"])
    assert (row.parent_id, row.tenant_id, row.created_by, row.name, row.type, row.size, row.location, row.source_type) == (container, "t-1", "t-1", "Books", "folder", 0, "", FileSource.KNOWLEDGEBASE)
    assert [f.id for f in FileService._dataset_folders("t-1", "Books")] == [folder["id"]]
    assert FileService.dataset_folder("A", container)["id"] == folder["id"]  # a second resolution finds it


def test_g3_a_rename_committed_before_the_resolution_leaves_no_folder_with_the_old_name(db):
    # The gap's schedule: the upload read "Old", the rename committed, then the upload resolves its folder.
    _kb("A", name="Old")
    owner, member = _tree("t-1"), _tree("t-1", user="u-2")
    _folder("own", owner, name="Old")
    assert _renamed("A", {"name": "New"}) == (1, None, "New")
    assert FileService.dataset_folder("A", owner)["id"] == "own"  # the owner's renamed folder
    created = FileService.dataset_folder("A", member)  # the member had none: created with the name under the lock
    assert created["name"] == "New"
    assert sorted(f.name for f in File.select().where(File.type == "folder", File.source_type == FileSource.KNOWLEDGEBASE)) == [".knowledgebase", ".knowledgebase", "New", "New"]
    assert FileService.delete_dataset_rows("A") == "deleted"
    assert sorted(f.name for f in File.select()) == [".knowledgebase", ".knowledgebase", "/", "/"]


def test_g4_a_rename_after_the_resolution_keeps_the_folder_id_for_the_row_step(db):
    _kb("A", name="Old")
    container = _tree("t-1")
    folder = FileService.dataset_folder("A", container)
    assert _renamed("A", {"name": "New"}) == (1, None, "New")
    FileService.insert_document_with_file(_doc_row("d", "A"), folder["id"], "t-1")
    assert [f.id for f in FileService._dataset_folders("t-1", "New")] == [folder["id"]]
    assert list(FileService._dataset_folders("t-1", "Old")) == []


def test_g5_a_deleted_dataset_gets_no_folder(db):
    container = _tree("t-1")
    before = _ids(File)
    assert FileService.dataset_folder("gone", container) is None
    assert _ids(File) == before


def test_g6_resolution_locks_the_dataset_first_in_one_transaction(db, events):
    _kb("A", name="Books")
    container = _tree("t-1")
    del events[:]
    FileService.dataset_folder("A", container)
    assert _statements(events) == [("LOCK", "Knowledgebase"), ("SELECT", "knowledgebase"), ("SELECT", "file"), ("INSERT", "file")]
    assert _one_transaction(events)
    lookup = next(text for kind, text in events if kind == "sql" and text.startswith("SELECT") and 'FROM "file"' in text)
    assert all(part in lookup for part in ('"tenant_id" =', '"parent_id" =', '"name" =', '"source_type" =', '"type" ='))


@pytest.mark.parametrize("kind", ["local-folder", "knowledgebase-file", "other-container", "other-tenant"])
def test_g7_only_a_row_of_the_dataset_folder_identity_under_this_container_is_taken(db, kind):
    # A row the rename and the delete would not treat as the dataset's folder must not receive its documents.
    _kb("A", name="Books")
    container, other = _tree("t-1"), _tree("t-1", user="u-2")
    if kind == "local-folder":
        _folder("x", container, name="Books", source_type=FileSource.LOCAL)
    elif kind == "knowledgebase-file":
        _file("x", container, name="Books", source_type=FileSource.KNOWLEDGEBASE)
    elif kind == "other-container":
        _folder("x", other, name="Books")
    else:
        _folder("x", container, tenant="t-2", name="Books")
    folder = FileService.dataset_folder("A", container)
    assert folder["id"] != "x" and File.get_by_id(folder["id"]).parent_id == container


def test_g7b_a_users_namesake_beside_the_folder_does_not_refuse_a_case_only_rename(db, events):
    # The user's own "Books" beside the dataset folder equals "books" under MySQL's collation. It had the dataset's
    # name before the rename, so it is no new collision; SQLite compares case-sensitively, the statement shows the rule.
    _kb("A", name="Books")
    container = _tree("t-1")
    _folder("mine", container, name="Books", source_type=FileSource.LOCAL)
    folder = FileService.dataset_folder("A", container)
    del events[:]
    assert _renamed("A", {"name": "books"}) == (1, None, "books")
    assert _names(folder["id"], "mine") == ["books", "Books"]
    beside = [text for kind, text in events if kind == "sql" and text.startswith("SELECT") and 'FROM "file"' in text and '"parent_id" IN' in text]
    assert len(beside) == 1 and '"name" = ?' in beside[0] and '"name" != ?' in beside[0]


def test_g8_a_deadlock_victim_retries_the_resolution(db, monkeypatch):
    _kb("A", name="Books")
    container = _tree("t-1")
    original, calls = File.save, []

    def flaky(self, *a, **k):
        calls.append(self.id)
        if len(calls) == 1:
            raise peewee.OperationalError(1213, "Deadlock found when trying to get lock")
        return original(self, *a, **k)

    monkeypatch.setattr(File, "save", flaky)
    monkeypatch.setattr(common_service.time, "sleep", lambda _seconds: None)
    folder = FileService.dataset_folder("A", container)
    assert len(calls) == 2 and [f.id for f in FileService._dataset_folders("t-1", "Books")] == [folder["id"]]


def test_g9_first_listing_creates_each_dataset_folder_through_the_locked_resolution(db, monkeypatch):
    # init_knowledgebase_docs (P5): the container is new, every dataset of the tenant gets its folder and Files.
    _kb("A", name="Books"), _kb("B", name="Gone")
    _doc("d", "A"), _doc("d-gone", "B")
    _folder("root-t-1", "root-t-1", name="/", source_type="")
    seen, original = [], FileService.dataset_folder

    def resolve(kb_id, container_id):
        seen.append(kb_id)
        return None if kb_id == "B" else original(kb_id, container_id)  # "B" was deleted after the loop's read

    monkeypatch.setattr(FileService, "dataset_folder", resolve)
    FileService.init_knowledgebase_docs("root-t-1", "t-1")
    assert sorted(seen) == ["A", "B"]
    (folder,) = FileService._dataset_folders("t-1", "Books")
    assert list(FileService._dataset_folders("t-1", "Gone")) == []
    assert [f.parent_id for f in File.select().where(File.type == "pdf")] == [folder.id]


def test_g10_no_upload_path_resolves_the_dataset_folder_by_the_callers_name():
    # P1-P5 (source pin; the two routes of document_api.py have no runnable unit harness here).
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[5]
    service = (root / "api/db/services/file_service.py").read_text()
    routes = (root / "api/apps/restful_apis/document_api.py").read_text()
    assert "kb.name" not in "".join(line for line in (service + routes).splitlines() if "new_a_file_from_kb(" in line)
    assert routes.count('FileService.dataset_folder(kb.id, kb_root_folder["id"])') == 2 and "new_a_file_from_kb" not in routes
    # A deleted dataset: the web upload answers as its row transaction does, the empty upload has its own branch.
    assert 'if kb_folder is None:\n        # The dataset is gone: the answer the row transaction gives for it.\n        return server_error_response(RuntimeError("Database error (Knowledgebase)!"))' in routes
    assert 'if kb_folder is None:\n            # The dataset is gone: the answer the row transaction below gives for it.\n            raise RuntimeError("Database error (Knowledgebase)!")' in routes
    assert service.count('.dataset_folder(kb.id, kb_root_folder["id"])') == 2 and service.count('cls.dataset_folder(kb.id, folder["id"])') == 1
