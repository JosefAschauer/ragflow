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
"""RC-146/147 (invariant I1): linking a dataset file writes a dataset copy with its own File row; delete paths keep a
File (and object) that another document still uses. Design: docs/develop/rfc_rc146_147_linked_files_port.md.

Real SQL on a file-backed SQLite database. Every service method is ``@DB.connection_context()`` bound to the configured
server at import time, so each one is re-wrapped on the SQLite database; the configured server's ``connect`` is made to
raise so no test can reach it."""

import inspect
import warnings

warnings.filterwarnings("ignore")

import peewee
import pytest
from peewee import SqliteDatabase

from api.apps.restful_apis import file2document_api
from api.db import db_models
from api.db.db_models import Document, File, File2Document, Knowledgebase, Task
from api.db.services import common_service, document_service, file2document_service, file_service, knowledgebase_service, task_service
from api.db.services.document_service import DocumentService
from api.db.services.file2document_service import File2DocumentService
from api.db.services.file_service import FileService
from api.db.services.knowledgebase_service import KnowledgebaseService
from api.db.services.task_service import TaskService
from common import settings
from common.constants import FileSource

SERVICES = (DocumentService, FileService, File2DocumentService, KnowledgebaseService, TaskService)


class MemStorage:
    """In-memory storage; ``copy``/``put``/``rm`` behaviour is switchable to model silent backend failures."""

    def __init__(self, has_copy=True):
        self.objects = {}
        self.copy_calls = 0
        self.copy_returns_false = False
        self.put_silently_drops = False
        self.rm_silently_keeps = False
        if not has_copy:
            self.copy = None

    def obj_exist(self, bucket, key, *_a, **_k):
        return (bucket, key) in self.objects

    def get(self, bucket, key, *_a, **_k):
        return self.objects.get((bucket, key))

    def put(self, bucket, key, blob, *_a, **_k):
        if not self.put_silently_drops:
            self.objects[(bucket, key)] = blob

    def rm(self, bucket, key, *_a, **_k):
        if not self.rm_silently_keeps:
            self.objects.pop((bucket, key), None)

    def copy(self, src_bucket, src_key, dst_bucket, dst_key):  # noqa: F811 - replaced by None when has_copy=False
        self.copy_calls += 1
        if self.copy_returns_false or (src_bucket, src_key) not in self.objects:
            return False
        self.objects[(dst_bucket, dst_key)] = self.objects[(src_bucket, src_key)]
        return True


@pytest.fixture()
def db(monkeypatch, tmp_path):
    sqlite = SqliteDatabase(str(tmp_path / "rc146.db"))

    def _refuse(*_a, **_k):
        raise AssertionError("test reached the configured database server")

    monkeypatch.setattr(db_models.DB, "connect", _refuse)
    monkeypatch.setattr(peewee.Select, "for_update", lambda self, *_a, **_k: self)
    for module in (document_service, file_service, file2document_service, knowledgebase_service, common_service, task_service):
        monkeypatch.setattr(module, "DB", sqlite, raising=False)
    for service in SERVICES:
        for name, attr in inspect.getmembers(service):
            raw = inspect.getattr_static(service, name, None)
            if isinstance(raw, classmethod) and hasattr(raw.__func__, "__wrapped__"):
                monkeypatch.setattr(service, name, classmethod(sqlite.connection_context()(inspect.unwrap(raw.__func__))))
    models = [Document, Knowledgebase, Task, File, File2Document]
    with sqlite.bind_ctx(models):
        sqlite.create_tables(models)
        try:
            yield sqlite
        finally:
            sqlite.close()


@pytest.fixture()
def storage(monkeypatch):
    mem = MemStorage()
    monkeypatch.setattr(settings, "STORAGE_IMPL", mem)
    return mem


@pytest.fixture()
def folders(monkeypatch):
    """The upload's folder helpers are not under test; the copy's File row goes under the target's dataset folder."""
    monkeypatch.setattr(FileService, "get_root_folder", classmethod(lambda cls, tid: {"id": "root"}))
    monkeypatch.setattr(FileService, "init_knowledgebase_docs", classmethod(lambda cls, root_id, tid: None))
    monkeypatch.setattr(FileService, "get_kb_folder", classmethod(lambda cls, tid: {"id": "kbroot"}))
    # The offline repair script (scripts/repair_linked_files.py) still resolves the folder by name.
    monkeypatch.setattr(FileService, "new_a_file_from_kb", classmethod(lambda cls, tid, name, parent: {"id": f"folder-{name}"}))
    # RC-126 G-3: the dataset folder is resolved by dataset id (a dataset's name is its id in this file).
    monkeypatch.setattr(FileService, "dataset_folder", classmethod(lambda cls, kb_id, parent: {"id": f"folder-{kb_id}"}))


def _kb(kb_id, parser_config=None):
    Knowledgebase.create(id=kb_id, tenant_id="t-1", name=kb_id, embd_id="e", created_by="u", chunk_num=0, token_num=0, doc_num=0, parser_config=parser_config or {"chunk_token_num": 512})


def _doc(doc_id, kb_id, location, parser_config=None, source_type="local", content_hash=""):
    Document.create(
        id=doc_id, kb_id=kb_id, parser_id="naive", parser_config=parser_config or {}, source_type=source_type, type="pdf",
        name=f"{doc_id}.pdf", suffix="pdf", location=location, size=3, token_num=0, chunk_num=0, progress_msg="",
        process_duration=0.0, run="0", progress=0, status="1", created_by="u", content_hash=content_hash,
    )


def _file(file_id, location, source_type=FileSource.KNOWLEDGEBASE, parent_id="folder-A", ftype="pdf"):
    File.create(id=file_id, parent_id=parent_id, tenant_id="t-1", created_by="t-1", name=f"{file_id}.pdf", location=location, size=3, type=ftype, source_type=source_type)
    return File.get_by_id(file_id)


def _map(file_id, doc_id):
    File2Document.create(id=f"m-{file_id}-{doc_id}", file_id=file_id, document_id=doc_id)


def _owned(storage, kb="A", doc="dA", file="fA", key="book.pdf", **doc_kw):
    """An upload-shaped dataset document: Document first, then its own knowledgebase File and mapping, object at key."""
    _doc(doc, kb, key, **doc_kw)
    f = _file(file, key)
    _map(file, doc)
    storage.objects[(kb, key)] = b"SRC"
    return f


def _copies_in(kb_id):
    return [d for d in Document.select().where(Document.kb_id == kb_id)]


# ---------------------------------------------------------------- U1: link (RC-146)

def test_p2_link_writes_a_copy_with_its_own_file_row(db, storage, folders):
    _kb("A"), _kb("B")
    f = _owned(storage)
    assert FileService.link_dataset_file(f, Knowledgebase.get_by_id("B"), "u") == "linked"
    (copy,) = _copies_in("B")
    assert storage.objects[("B", copy.location)] == b"SRC"
    (link,) = File2Document.select().where(File2Document.document_id == copy.id)
    own = File.get_by_id(link.file_id)
    assert own.id != f.id and own.parent_id == "folder-B" and own.source_type == FileSource.KNOWLEDGEBASE
    assert len(File2DocumentService.get_by_file_id(f.id)) == 1  # the source File keeps exactly one mapping (I1)
    assert Knowledgebase.get_by_id("B").doc_num == 1
    assert File2DocumentService.get_storage_address(doc_id=copy.id) == ("B", copy.location)


def test_p1_target_object_at_the_same_key_is_not_touched(db, storage, folders):
    _kb("A"), _kb("B")
    f = _owned(storage)
    storage.objects[("B", f.name)] = b"TARGET-OWN"  # the probe starts at the linked name
    FileService.link_dataset_file(f, Knowledgebase.get_by_id("B"), "u")
    (copy,) = _copies_in("B")
    assert copy.location != f.name
    assert storage.objects[("B", f.name)] == b"TARGET-OWN"
    bucket, key = File2DocumentService.get_storage_address(doc_id=copy.id)
    assert storage.get(bucket, key) == b"SRC"


def test_p16_key_named_by_a_target_document_without_object_is_skipped(db, storage, folders):
    _kb("A"), _kb("B")
    f = _owned(storage)
    _doc("dB-other", "B", f.name)  # names the key the probe starts at, no object there
    _file("fB-other", f.name, parent_id="folder-B")
    _map("fB-other", "dB-other")
    FileService.link_dataset_file(f, Knowledgebase.get_by_id("B"), "u")
    copy = [d for d in _copies_in("B") if d.id != "dB-other"][0]
    assert copy.location != f.name


def test_p3_missing_source_object_writes_nothing(db, storage, folders):
    _kb("A"), _kb("B")
    f = _owned(storage)
    del storage.objects[("A", "book.pdf")]
    assert FileService.link_dataset_file(f, Knowledgebase.get_by_id("B"), "u") == "copy-failed"
    assert _copies_in("B") == [] and Knowledgebase.get_by_id("B").doc_num == 0


@pytest.mark.parametrize("extra_mappings", [0, 2])
def test_p7_p8_source_without_a_single_owner_is_refused(db, storage, folders, extra_mappings):
    _kb("A"), _kb("B")
    f = _owned(storage)
    if extra_mappings == 0:
        File2Document.delete().execute()
    else:
        _doc("dX", "C", "x")
        _map(f.id, "dX")
    assert FileService.link_dataset_file(f, Knowledgebase.get_by_id("B"), "u") == "source-not-single-owner"
    assert _copies_in("B") == []


def test_p15_owner_created_after_its_file_is_refused(db, storage, folders):
    _kb("A"), _kb("B")
    f = _owned(storage)
    Document.update(create_time=f.create_time + 1000).where(Document.id == "dA").execute()
    assert FileService.link_dataset_file(f, Knowledgebase.get_by_id("B"), "u") == "source-not-single-owner"


def test_p15_r1_another_document_of_the_owner_dataset_naming_its_key_is_refused(db, storage, folders):
    _kb("A"), _kb("B")
    f = _owned(storage)
    _doc("dA-remnant", "A", "book.pdf")
    _file("fA-remnant", "book.pdf")
    _map("fA-remnant", "dA-remnant")
    assert FileService.link_dataset_file(f, Knowledgebase.get_by_id("B"), "u") == "source-not-single-owner"


def test_p9_target_is_the_owner_dataset(db, storage, folders):
    _kb("A")
    f = _owned(storage)
    assert FileService.link_dataset_file(f, Knowledgebase.get_by_id("A"), "u") == "skipped-owner-dataset"
    assert len(_copies_in("A")) == 1


def test_p10_virtual_source_is_copied_as_rows_only(db, storage, folders):
    _kb("A"), _kb("B")
    _doc("dA", "A", "")
    f = _file("fA", "")
    _map("fA", "dA")
    assert FileService.link_dataset_file(f, Knowledgebase.get_by_id("B"), "u") == "linked"
    (copy,) = _copies_in("B")
    assert copy.location == "" and storage.copy_calls == 0


def test_p11_connector_source_carries_hash_not_source_type(db, storage, folders):
    _kb("A"), _kb("B")
    f = _owned(storage, source_type="webdav/conn-1", content_hash="fp-123")
    FileService.link_dataset_file(f, Knowledgebase.get_by_id("B"), "u")
    (copy,) = _copies_in("B")
    assert copy.content_hash == "fp-123" and copy.source_type == "local"


def test_f7_copy_carries_only_the_ocr_override(db, storage, folders):
    _kb("A"), _kb("B", parser_config={"chunk_token_num": 256, "artifact_enrichment_enabled": False})
    src_cfg = {"ocr_override": {"mode": "explicit", "languages": ["en"]}, "artifact_enrichment_enabled": True, "chunk_token_num": 999}
    f = _owned(storage, parser_config=src_cfg)
    kb_b = Knowledgebase.get_by_id("B")
    FileService.link_dataset_file(f, kb_b, "u")
    (copy,) = _copies_in("B")
    assert copy.parser_config["ocr_override"] == {"mode": "explicit", "languages": ["en"]}
    assert copy.parser_config["artifact_enrichment_enabled"] is False and copy.parser_config["chunk_token_num"] == 256
    assert "ocr_override" not in kb_b.parser_config  # the dataset instance passed in is not mutated (deep copy)


@pytest.mark.parametrize("source_override", [None, "absent", "en", {"mode": "inherit"}, {"mode": "INHERIT", "languages": []}])
def test_f7b_an_inactive_source_override_never_replaces_the_target(db, storage, folders, source_override):
    target_override = {"mode": "explicit", "languages": ["de"]}
    _kb("A"), _kb("B", parser_config={"ocr_override": target_override})
    src_cfg = {} if source_override == "absent" else {"ocr_override": source_override}
    f = _owned(storage, parser_config=src_cfg)
    FileService.link_dataset_file(f, Knowledgebase.get_by_id("B"), "u")
    (copy,) = _copies_in("B")
    assert copy.parser_config["ocr_override"] == target_override


def test_f8_storage_without_copy_falls_back_to_get_put(db, monkeypatch, folders):
    mem = MemStorage(has_copy=False)
    monkeypatch.setattr(settings, "STORAGE_IMPL", mem)
    _kb("A"), _kb("B")
    f = _owned(mem)
    assert FileService.link_dataset_file(f, Knowledgebase.get_by_id("B"), "u") == "linked"
    (copy,) = _copies_in("B")
    assert mem.objects[("B", copy.location)] == b"SRC"


def test_f13_copy_returning_false_with_source_present_falls_back(db, storage, folders):
    _kb("A"), _kb("B")
    f = _owned(storage)
    storage.copy_returns_false = True
    assert FileService.link_dataset_file(f, Knowledgebase.get_by_id("B"), "u") == "linked"


def test_f15_fallback_put_that_writes_nothing_is_copy_failed(db, storage, folders):
    _kb("A"), _kb("B")
    f = _owned(storage)
    storage.copy_returns_false = True
    storage.put_silently_drops = True
    assert FileService.link_dataset_file(f, Knowledgebase.get_by_id("B"), "u") == "copy-failed"
    assert _copies_in("B") == []


def test_f14_missing_target_dataset_rolls_back_every_row_and_the_object(db, storage, folders):
    _kb("A"), _kb("B")
    f = _owned(storage)
    kb_b = Knowledgebase.get_by_id("B")
    Knowledgebase.delete().where(Knowledgebase.id == "B").execute()
    assert FileService.link_dataset_file(f, kb_b, "u") == "rows-failed"
    assert _copies_in("B") == [] and File.select().where(File.parent_id == "folder-B").count() == 0
    assert [k for k in storage.objects if k[0] == "B"] == []


def test_f14b_link_resolves_the_target_folder_by_dataset_id_and_refuses_a_deleted_dataset_before_the_copy(db, storage, folders, monkeypatch):
    # RC-126 G-3: the folder comes from the dataset's row lock (by id), never from the name on the caller's copy.
    _kb("A"), _kb("B")
    f = _owned(storage)
    kb_b = Knowledgebase.get_by_id("B")
    kb_b.name = "a name from before a rename"
    seen = []

    def by_name(cls, *args):
        raise AssertionError(f"the dataset folder was resolved by name: {args}")

    monkeypatch.setattr(FileService, "new_a_file_from_kb", classmethod(by_name))
    monkeypatch.setattr(FileService, "dataset_folder", classmethod(lambda cls, kb_id, parent: seen.append((kb_id, parent)) or {"id": "folder-B"}))
    assert FileService.link_dataset_file(f, kb_b, "u") == "linked"
    assert seen == [("B", "kbroot")] and File.select().where(File.parent_id == "folder-B").count() == 1

    _kb("C")
    monkeypatch.setattr(FileService, "dataset_folder", classmethod(lambda cls, kb_id, parent: None))
    assert FileService.link_dataset_file(f, Knowledgebase.get_by_id("C"), "u") == "rows-failed"
    assert _copies_in("C") == [] and [k for k in storage.objects if k[0] == "C"] == []


def test_f16_mapping_insert_failure_rolls_back_document_file_and_count(db, storage, folders, monkeypatch):
    _kb("A"), _kb("B")
    f = _owned(storage)
    real_save = File2Document.save

    def failing_save(self, *a, **k):
        if self.document_id != "dA":
            raise RuntimeError("injected")
        return real_save(self, *a, **k)

    monkeypatch.setattr(File2Document, "save", failing_save)
    assert FileService.link_dataset_file(f, Knowledgebase.get_by_id("B"), "u") == "rows-failed"
    assert _copies_in("B") == [] and File.select().where(File.parent_id == "folder-B").count() == 0
    assert Knowledgebase.get_by_id("B").doc_num == 0
    assert [k for k in storage.objects if k[0] == "B"] == []


def test_f17_silent_rm_failure_is_reported_as_object_kept(db, storage, folders):
    _kb("A"), _kb("B")
    f = _owned(storage)
    kb_b = Knowledgebase.get_by_id("B")
    Knowledgebase.delete().where(Knowledgebase.id == "B").execute()
    storage.rm_silently_keeps = True
    assert FileService.link_dataset_file(f, kb_b, "u") == "rows-failed-object-kept"


def _convert(monkeypatch, file_ids, kb_ids, mode):
    monkeypatch.setattr(file2document_api.DocumentService, "get_tenant_id", classmethod(lambda cls, doc_id: "t-1"))
    monkeypatch.setattr(file2document_api.DocumentService, "remove_document", classmethod(lambda cls, doc, tid: Document.delete().where(Document.id == doc.id).execute() >= 0))
    file2document_api._convert_files(file_ids, kb_ids, "u", mode)


def test_p12_replace_mode_keeps_the_owner_of_a_dataset_file(db, storage, folders, monkeypatch):
    _kb("A"), _kb("B")
    _owned(storage)
    _convert(monkeypatch, ["fA"], ["B"], "replace")
    assert Document.get_or_none(Document.id == "dA") is not None
    assert len(_copies_in("B")) == 1


def test_p13_local_file_keeps_the_shared_row_path(db, storage, folders, monkeypatch):
    _kb("B")
    _file("fL", "user/doc.pdf", source_type=FileSource.LOCAL, parent_id="user-folder")
    _convert(monkeypatch, ["fL"], ["B"], "add")
    (doc,) = _copies_in("B")
    (link,) = File2Document.select().where(File2Document.document_id == doc.id)
    assert link.file_id == "fL" and storage.copy_calls == 0


# ---------------------------------------------------------------- U0 / U2 / U3: deletes (RC-147)

def _legacy_pair(storage):
    """Production shape before the repair: one knowledgebase File mapped from the owner in A and a linked doc in B;
    both objects present (the RC-146 workaround copy)."""
    f = _owned(storage)
    _doc("dB", "B", "book.pdf")
    _map(f.id, "dB")
    storage.objects[("B", "book.pdf")] = b"SRC"
    return f


def _stub_remove(monkeypatch):
    """remove_document (chunk and index purge) is not under test; delete_docs' folder bootstrap is the upload's."""
    monkeypatch.setattr(DocumentService, "remove_document", classmethod(lambda cls, doc, tid: Document.delete().where(Document.id == doc.id).execute() >= 0))
    monkeypatch.setattr(DocumentService, "get_tenant_id", classmethod(lambda cls, doc_id: "t-1"))
    monkeypatch.setattr(FileService, "get_root_folder", classmethod(lambda cls, tid: {"id": "root"}))
    monkeypatch.setattr(FileService, "init_knowledgebase_docs", classmethod(lambda cls, root_id, tid: None))


@pytest.mark.parametrize("deleted, survivor, survivor_kb", [("dB", "dA", "A"), ("dA", "dB", "B")])
def test_f1_f2_f12_delete_docs_on_a_legacy_pair(db, storage, monkeypatch, deleted, survivor, survivor_kb):
    _kb("A"), _kb("B")
    f = _legacy_pair(storage)
    _stub_remove(monkeypatch)
    deleted_kb = "B" if deleted == "dB" else "A"
    assert FileService.delete_docs([deleted], "t-1") == ""
    assert File.get_or_none(File.id == f.id) is not None
    assert [m.document_id for m in File2DocumentService.get_by_file_id(f.id)] == [survivor]
    assert File2DocumentService.get_storage_address(doc_id=survivor) == (survivor_kb, "book.pdf")
    assert (survivor_kb, "book.pdf") in storage.objects
    assert (deleted_kb, "book.pdf") not in storage.objects  # F12: the deleted document's own object goes


def test_f23_delete_docs_on_an_i1_row_removes_file_and_object(db, storage, monkeypatch):
    _kb("A")
    f = _owned(storage)
    _stub_remove(monkeypatch)
    FileService.delete_docs(["dA"], "t-1")
    assert File.get_or_none(File.id == f.id) is None and ("A", "book.pdf") not in storage.objects


def test_p22_object_named_by_another_document_of_the_dataset_is_kept(db, storage, monkeypatch):
    _kb("A")
    _owned(storage)
    _doc("dA2", "A", "book.pdf")
    _file("fA2", "book.pdf")
    _map("fA2", "dA2")
    _stub_remove(monkeypatch)
    FileService.delete_docs(["dA"], "t-1")
    assert ("A", "book.pdf") in storage.objects


def test_p24_u0_error_keeps_the_object(db, storage, monkeypatch):
    _kb("A")
    _owned(storage)
    _stub_remove(monkeypatch)

    def boom(cls, *a, **k):
        raise RuntimeError("query failed")

    monkeypatch.setattr(DocumentService, "key_named_by_other_document", classmethod(boom))
    FileService.delete_docs(["dA"], "t-1")
    assert ("A", "book.pdf") in storage.objects


def test_f6_local_linked_document_does_not_name_the_key(db, storage, monkeypatch):
    _kb("A")
    _owned(storage)
    _doc("dL", "A", "book.pdf")  # LOCAL-linked document naming the same key; it reads the user's file
    _file("fL", "book.pdf", source_type=FileSource.LOCAL, parent_id="user-folder")
    _map("fL", "dL")
    assert DocumentService.key_named_by_other_document("A", "book.pdf", ("dA",)) is False
    _stub_remove(monkeypatch)
    FileService.delete_docs(["dA"], "t-1")
    assert ("A", "book.pdf") not in storage.objects


def test_f4_discard_orphaned_document_keeps_a_shared_file(db, storage):
    _kb("A")
    f = _owned(storage)
    _doc("dB", "B-gone", "book.pdf")
    _map(f.id, "dB")
    storage.objects[("B-gone", "book.pdf")] = b"SRC"
    assert FileService._discard_orphaned_document(Document.get_by_id("dB")) is True
    assert File.get_or_none(File.id == f.id) is not None
    assert [m.document_id for m in File2DocumentService.get_by_file_id(f.id)] == ["dA"]
    assert ("A", "book.pdf") in storage.objects and ("B-gone", "book.pdf") not in storage.objects


def test_f5_user_delete_keeps_a_file_a_surviving_document_still_maps(db, storage):
    _kb("A"), _kb("B")
    f = _legacy_pair(storage)
    _file("fL", "user/own.pdf", source_type=FileSource.LOCAL, parent_id="user-folder")
    _doc("dC", "B", "user/own.pdf")
    _map("fL", "dC")
    storage.objects[("user-folder", "user/own.pdf")] = b"OWN"
    removed, rows, mappings = FileService.release_files_of_deleted_user_documents(["dB", "dC"])
    assert [m.document_id for m in File2DocumentService.get_by_file_id(f.id)] == ["dA"]  # survivor keeps its mapping
    assert File.get_or_none(File.id == f.id) is not None and ("A", "book.pdf") in storage.objects
    assert File.get_or_none(File.id == "fL") is None and ("user-folder", "user/own.pdf") not in storage.objects
    assert (removed, rows, mappings) == (1, 1, 2)


def test_f5b_user_delete_keeps_a_local_file_a_surviving_document_still_maps(db, storage):
    _kb("B"), _kb("C")
    _file("fL", "user/shared.pdf", source_type=FileSource.LOCAL, parent_id="user-folder")
    _doc("dMember", "B", "user/shared.pdf")
    _doc("dOwner", "C", "user/shared.pdf")
    _map("fL", "dMember"), _map("fL", "dOwner")
    storage.objects[("user-folder", "user/shared.pdf")] = b"OWN"
    FileService.release_files_of_deleted_user_documents(["dMember"])
    assert [m.document_id for m in File2DocumentService.get_by_file_id("fL")] == ["dOwner"]
    assert File.get_or_none(File.id == "fL") is not None and ("user-folder", "user/shared.pdf") in storage.objects
    assert File2DocumentService.get_storage_address(doc_id="dOwner") == ("user-folder", "user/shared.pdf")


def test_p14_other_source_file_keeps_the_shared_row_path(db, storage, folders, monkeypatch):
    _kb("B")
    _file("fS", "s3/key.pdf", source_type="s3", parent_id="s3-folder")
    _convert(monkeypatch, ["fS"], ["B"], "add")
    (doc,) = _copies_in("B")
    (link,) = File2Document.select().where(File2Document.document_id == doc.id)
    assert link.file_id == "fS" and storage.copy_calls == 0


# ---------------------------------------------------------------- U4a: one-time repair

def _repair_module():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[5] / "scripts" / "repair_linked_files.py"
    spec = importlib.util.spec_from_file_location("repair_linked_files_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MODELS = {"Document": Document, "File": File, "File2Document": File2Document, "Knowledgebase": Knowledgebase, "Task": Task}


def test_f10_repair_classifies_then_gives_the_linked_document_its_own_file(db, storage, folders):
    repair = _repair_module()
    _kb("A"), _kb("B")
    f = _legacy_pair(storage)
    _doc("dB2", "B", "other.pdf")  # a second pair on another shared File, with an open task: refused
    f2 = _file("fA2", "other-src.pdf")
    Document.update(create_time=f2.create_time - 1).where(Document.id == "dB2").execute()
    _doc("dA2", "A", "other-src.pdf")
    Document.update(create_time=f2.create_time - 2).where(Document.id == "dA2").execute()
    _map("fA2", "dA2"), _map("fA2", "dB2")
    Document.update(create_time=f2.create_time + 5).where(Document.id == "dB2").execute()
    storage.objects[("A", "other-src.pdf")] = b"X"
    storage.objects[("B", "other.pdf")] = b"X"
    Task.create(id="t-open", doc_id="dB2", from_page=0, to_page=1, task_type="", progress=0.5, chunk_ids="")

    first = repair.classify(storage, MODELS, DocumentService)
    second = repair.classify(storage, MODELS, DocumentService)
    assert first == second  # the dry run is repeatable
    by_doc = {r["document"]: r for r in first}
    assert by_doc["dB"]["state"] == "adopted" and by_doc["dB"]["owner"] == "dA"
    assert by_doc["dB2"]["state"] == "adopted"

    assert repair.apply_adopted(by_doc["dB"], storage, MODELS, FileService, db) == "repaired"
    assert repair.apply_adopted(by_doc["dB2"], storage, MODELS, FileService, db) == "refused-open-task"
    assert [m.document_id for m in File2DocumentService.get_by_file_id(f.id)] == ["dA"]
    owner_file = File.get_by_id(f.id)
    assert owner_file.parent_id == "folder-A"  # the owner's File row is untouched
    (own,) = File2Document.select().where(File2Document.document_id == "dB")
    assert File.get_by_id(own.file_id).parent_id == "folder-B"
    assert File2DocumentService.get_storage_address(doc_id="dB") == ("B", "book.pdf")
    assert repair.apply_adopted(by_doc["dB"], storage, MODELS, FileService, db) == "stale"  # a second run is a no-op
    assert storage.objects[("A", "book.pdf")] == b"SRC" and storage.objects[("B", "book.pdf")] == b"SRC"


def test_f11_repair_rolls_back_when_a_write_fails(db, storage, folders, monkeypatch):
    repair = _repair_module()
    _kb("A"), _kb("B")
    f = _legacy_pair(storage)
    (finding,) = [r for r in repair.classify(storage, MODELS, DocumentService) if r["document"] == "dB"]
    real_save = File2Document.save

    def failing_save(self, *a, **k):
        raise RuntimeError("injected")

    monkeypatch.setattr(File2Document, "save", failing_save)
    with pytest.raises(RuntimeError):
        repair.apply_adopted(finding, storage, MODELS, FileService, db)
    monkeypatch.setattr(File2Document, "save", real_save)
    assert sorted(m.document_id for m in File2DocumentService.get_by_file_id(f.id)) == ["dA", "dB"]
    assert File.select().where(File.parent_id == "folder-B").count() == 0


def test_f10b_repair_reports_other_states_and_never_applies_them(db, storage):
    repair = _repair_module()
    _kb("A"), _kb("B")
    f = _owned(storage)
    _doc("dB", "B", "book.pdf")
    _map(f.id, "dB")  # no object at (B, book.pdf): 'copied' (needs a copy, report only)
    (rec,) = [r for r in repair.classify(storage, MODELS, DocumentService) if r.get("document") == "dB"]
    assert rec["state"] == "copied"


def test_f10d_apply_writes_only_adopted_pairs(db, storage, folders):
    repair = _repair_module()
    _kb("A"), _kb("B")
    f = _legacy_pair(storage)
    storage.objects[("B", "book.pdf")] = b"DIFFERENT"  # the copy's bytes differ from the owner's: adopted-differs
    findings = repair.classify(storage, MODELS, DocumentService)
    assert [r["state"] for r in findings if r.get("document") == "dB"] == ["adopted-differs"]
    assert repair.apply_all(findings, storage, MODELS, FileService, db) == []
    assert sorted(m.document_id for m in File2DocumentService.get_by_file_id(f.id)) == ["dA", "dB"]
    assert File.select().where(File.parent_id == "folder-B").count() == 0


def test_f10c_repair_reports_dangling_mappings_and_old_unmapped_files(db, storage):
    repair = _repair_module()
    _kb("A")
    _owned(storage)
    _doc("dGone", "A", "gone.pdf")
    _map("missing-file", "dGone")  # mapping to a File row that does not exist
    old = _file("fOld", "old.pdf")  # knowledgebase row with no mapping
    fresh = _file("fFresh", "fresh.pdf")
    now = max(old.create_time, fresh.create_time)
    File.update(create_time=now - repair.UNMAPPED_FILE_MIN_AGE_MS - 1).where(File.id == "fOld").execute()
    states = {(r["state"], r.get("file")) for r in repair.classify(storage, MODELS, DocumentService, now_ms=now)}
    assert ("dangling-mapping", "missing-file") in states
    assert ("unmapped-file", "fOld") in states
    assert ("unmapped-file", "fFresh") not in states  # an upload's row is briefly unmapped


def test_f3_release_without_object_removal_keeps_every_object(db, storage):
    _kb("A"), _kb("B")
    f = _legacy_pair(storage)
    Document.delete().where(Document.id == "dB").execute()
    FileService.release_document_file("dB", "B", "B", "book.pdf", remove_object=False)
    assert File.get_or_none(File.id == f.id) is not None
    assert ("B", "book.pdf") in storage.objects and ("A", "book.pdf") in storage.objects
