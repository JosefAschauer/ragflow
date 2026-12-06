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
"""RC-156 (fork): upload, create-folder and move put entries only under folders the caller owns. Plan:
docs/develop/audits/rc149_file_commit_authz/plan.md §4, §7 (pin ids in the test names).

Real FileService on a file-backed SQLite database; storage is an in-memory fake that records puts and moves."""

import asyncio
import inspect
import pathlib
import warnings

warnings.filterwarnings("ignore")

import pytest
from peewee import SqliteDatabase

from api.apps.services import file_api_service as svc
from api.db import db_models
from api.db.db_models import File, File2Document
from api.db.services import common_service, file_service, file2document_service
from api.db.services.file2document_service import File2DocumentService
from api.db.services.file_service import FileService
from common import settings

NAME_EXISTS = "Name already exists in the destination."
NOT_FOLDER = "Parent is not a folder."


class MemStorage:
    def __init__(self):
        self.objects = {}
        self.puts = []
        self.moves = []

    def obj_exist(self, bucket, key, *_a, **_k):
        return (bucket, key) in self.objects

    def put(self, bucket, key, blob, *_a, **_k):
        self.puts.append((bucket, key))
        self.objects[(bucket, key)] = blob

    def move(self, src_bucket, src_key, dst_bucket, dst_key):
        self.moves.append((src_bucket, src_key, dst_bucket, dst_key))
        self.objects[(dst_bucket, dst_key)] = self.objects.pop((src_bucket, src_key), b"")
        return True

    def rm(self, bucket, key, *_a, **_k):
        self.objects.pop((bucket, key), None)


class Upload:
    def __init__(self, filename, blob=b"data"):
        self.filename = filename
        self._blob = blob

    def read(self):
        return self._blob


@pytest.fixture()
def db(monkeypatch, tmp_path):
    sqlite = SqliteDatabase(str(tmp_path / "rc156.db"))

    def _refuse(*_a, **_k):
        raise AssertionError("test reached the configured database server")

    monkeypatch.setattr(db_models.DB, "connect", _refuse)

    async def _inline(func, *args, **kwargs):
        # Worker threads would each keep a SQLite connection open; the thread pool is not under test.
        return func(*args, **kwargs)

    monkeypatch.setattr(svc, "thread_pool_exec", _inline)
    for module in (file_service, common_service, file2document_service):
        monkeypatch.setattr(module, "DB", sqlite, raising=False)
    for service in (FileService, File2DocumentService):
        for name, _ in inspect.getmembers(service):
            raw = inspect.getattr_static(service, name, None)
            if isinstance(raw, classmethod) and hasattr(raw.__func__, "__wrapped__"):
                monkeypatch.setattr(service, name, classmethod(sqlite.connection_context()(inspect.unwrap(raw.__func__))))
    models = [File, File2Document]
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


def _f(file_id, parent_id, tenant="u1", ftype="txt", name=None, source_type=""):
    File.create(id=file_id, parent_id=parent_id, tenant_id=tenant, created_by=tenant, name=name or file_id, location=file_id, size=1, type=ftype, source_type=source_type)


@pytest.fixture()
def tree(db, storage):
    """u1: root R (self-parented), folders F and D under R. u2: folder G under its own root R2."""
    _f("R", "R", ftype="folder")
    _f("F", "R", ftype="folder")
    _f("D", "R", ftype="folder")
    _f("R2", "R2", tenant="u2", ftype="folder")
    _f("G", "R2", tenant="u2", ftype="folder")
    return db


def _run(coro):
    return asyncio.run(coro)


def _ids():
    return sorted(f.id for f in File.select())


def _named(name):
    return [f for f in File.select().where(File.name == name)]


# ── Upload / create-folder / move-destination ───────────────────────────────


def test_p_u0_controls(tree, storage, monkeypatch):
    ok, res = _run(svc.upload_file("u1", "F", [Upload("a.txt")]))
    assert ok and res[0]["parent_id"] == "F" and len(storage.puts) == 1
    ok, _ = _run(svc.create_folder("u1", "new", "F", "folder"))
    assert ok and _named("new")[0].parent_id == "F"
    monkeypatch.setattr(FileService, "get_root_folder", classmethod(lambda cls, tid: {"id": "R"}))
    ok, res = _run(svc.upload_file("u1", None, [Upload("b.txt")]))
    assert ok and res[0]["parent_id"] == "R"
    _f("m", "F")
    ok, _ = _run(svc.move_files("u1", ["m"], "D"))
    assert ok and File.get_by_id("m").parent_id == "D"


@pytest.mark.parametrize("parent", ["missing", "G"])
def test_p_u1_u2_missing_or_foreign_parent(tree, storage, parent):
    _f("m", "F")
    before = _ids()
    assert _run(svc.upload_file("u1", parent, [Upload("a.txt")])) == (False, "Can't find this folder!")
    assert _run(svc.create_folder("u1", "n", parent, "folder")) == (False, "Parent Folder Doesn't Exist!")
    assert _run(svc.move_files("u1", ["m"], parent)) == (False, "Parent folder not found!")
    assert _ids() == before and storage.puts == [] and storage.moves == []
    assert File.get_by_id("m").parent_id == "F"


def test_p_u3_own_non_folder_parent(tree, storage):
    _f("doc", "F")
    _f("m", "F")
    before = _ids()
    assert _run(svc.upload_file("u1", "doc", [Upload("a.txt")])) == (False, NOT_FOLDER)
    assert _run(svc.create_folder("u1", "n", "doc", "folder")) == (False, NOT_FOLDER)
    assert _run(svc.move_files("u1", ["m"], "doc")) == (False, NOT_FOLDER)
    assert _ids() == before and storage.puts == []


def test_p_u4_path_through_foreign_folder(tree, storage):
    _f("a", "F", tenant="u2", ftype="folder")
    before = _ids()
    assert _run(svc.upload_file("u1", "F", [Upload("a/b.txt")])) == (False, "Can't find this folder!")
    assert _ids() == before and storage.puts == []


def test_p_u5_path_through_non_folder(tree, storage):
    _f("a", "F")
    before = _ids()
    assert _run(svc.upload_file("u1", "F", [Upload("a/b.txt")])) == (False, NOT_FOLDER)
    assert _ids() == before and storage.puts == []


def test_p_u6_own_knowledgebase_folder_accepted(tree, storage):
    _f("K", "R", ftype="folder", source_type="knowledgebase")
    ok, res = _run(svc.upload_file("u1", "K", [Upload("a.txt")]))
    assert ok and res[0]["parent_id"] == "K"


def test_p_u7_rename_without_destination_unchanged(tree, storage):
    _f("m", "F", name="m.txt")
    ok, _ = _run(svc.move_files("u1", ["m"], None, "n.txt"))
    assert ok and File.get_by_id("m").name == "n.txt" and storage.moves == []


def test_p_u8_routes_reach_the_guarded_functions():
    root = pathlib.Path(svc.__file__).resolve().parents[3]
    rest = (root / "api/apps/restful_apis/file_api.py").read_text()
    legacy = (root / "api/apps/backward_compat.py").read_text()
    assert "file_api_service.upload_file(" in rest and "file_api_service.create_folder(" in rest
    assert "file_api_service.move_files(" in rest
    for route, target in (
        ('"/file/create"', "file_api.create_or_upload("),
        ('"/file/upload"', "file_api.create_or_upload("),
        ('"/file/mv"', "file_api.move("),
        ('"/file/rename"', "file_api_service.move_files("),
    ):
        block = legacy[legacy.index(route) :]
        block = block[: block.index("@manager.route", 1)] if "@manager.route" in block[1:] else block
        assert target in block, route
    for writer in ("FileService.insert(", "FileService.create_folder("):
        assert writer not in rest


@pytest.mark.parametrize("bad", ["foreign", "non-folder"])
def test_p_u9_u10_whole_request_preflight(tree, storage, bad):
    _f("a", "F", tenant="u2" if bad == "foreign" else "u1", ftype="folder" if bad == "foreign" else "txt")
    before = _ids()
    ok, _ = _run(svc.upload_file("u1", "F", [Upload("first.txt"), Upload("p/q.txt"), Upload("a/b.txt")]))
    assert ok is False
    assert _ids() == before and storage.puts == []
    assert _named("first.txt") == [] and _named("p") == []


def test_p_u12_in_request_overlay(tree, storage):
    before = _ids()
    assert _run(svc.upload_file("u1", "F", [Upload("a"), Upload("a/b.txt")])) == (False, NOT_FOLDER)
    assert _ids() == before and storage.puts == []


@pytest.mark.parametrize(
    "existing, uploads",
    [
        ([], ["a", "a", "a(1)/b.txt"]),  # the loop stores the second "a" as "a(1)" (duplicate_name)
        (["a"], ["a", "a(1)/b.txt"]),
        ([], ["A", "a/b.txt"]),  # case-insensitive collation on file.name
        ([], ["é", "e/b.txt"]),  # accent-insensitive collation on file.name
    ],
)
def test_p_u13_overlay_follows_dedup_and_collation(tree, storage, existing, uploads):
    for name in existing:
        _f(f"pre-{name}", "F", name=name)
    before = _ids()
    assert _run(svc.upload_file("u1", "F", [Upload(u) for u in uploads])) == (False, NOT_FOLDER)
    assert _ids() == before and storage.puts == []


def test_p_u11_concurrent_writer_refused_in_the_loop(tree, storage, monkeypatch):
    original = svc._preflight_upload

    def _then_foreign_folder(*args, **kwargs):
        result = original(*args, **kwargs)
        _f("a", "F", tenant="u2", ftype="folder")
        return result

    monkeypatch.setattr(svc, "_preflight_upload", _then_foreign_folder)
    ok, message = _run(svc.upload_file("u1", "F", [Upload("first.txt"), Upload("a/b.txt")]))
    assert (ok, message) == (False, "Can't find this folder!")
    assert len(_named("first.txt")) == 1  # the stated exception: earlier files of the request are written
    assert _named("b.txt") == [] and [p for p in storage.puts if p[0] == "a"] == []


# ── Move: effective destinations (OQ4, folder sources) ──────────────────────


def _source_folder():
    _f("S", "F", ftype="folder", name="S")
    _f("c", "S", name="c.txt")


def test_p_m0_folder_move_control(tree, storage):
    _source_folder()
    ok, _ = _run(svc.move_files("u1", ["S"], "D"))
    assert ok
    new_s = _named("S")[0]
    assert new_s.parent_id == "D" and new_s.tenant_id == "u1"
    assert File.get_by_id("c").parent_id == new_s.id


@pytest.mark.parametrize("clash", ["foreign-folder", "non-folder"])
def test_p_m1_m2_refused_before_any_write(tree, storage, clash):
    _source_folder()
    _f("X", "D", tenant="u2" if clash == "foreign-folder" else "u1", ftype="folder" if clash == "foreign-folder" else "txt", name="S")
    before = sorted((f.id, f.parent_id) for f in File.select())
    assert _run(svc.move_files("u1", ["S"], "D")) == (False, NAME_EXISTS)
    assert sorted((f.id, f.parent_id) for f in File.select()) == before and storage.moves == []


def test_p_m3_collation_variant_from_the_lookup(tree, storage, monkeypatch):
    _source_folder()
    _f("X", "D", tenant="u2", ftype="folder", name="s")
    original = FileService.query.__func__

    def _ci_query(cls, **kwargs):
        if kwargs.get("name") == "S" and kwargs.get("parent_id") == "D":
            return [File.get_by_id("X")]  # what a case-insensitive collation returns
        return original(cls, **kwargs)

    monkeypatch.setattr(FileService, "query", classmethod(_ci_query))
    assert _run(svc.move_files("u1", ["S"], "D")) == (False, NAME_EXISTS)
    assert File.get_by_id("c").parent_id == "S" and storage.moves == []


def test_p_m4_in_request_name_clash(tree, storage):
    _f("S1", "F", ftype="folder", name="X")
    _f("Bx", "R", ftype="folder")
    _f("S2", "Bx", ftype="folder", name="X")
    _f("file", "F", name="file.txt")
    assert _run(svc.move_files("u1", ["S1", "S2"], "D")) == (False, NAME_EXISTS)
    assert _run(svc.move_files("u1", ["S1", "file"], "D", "Y")) == (False, NAME_EXISTS)
    assert File.get_by_id("S1").parent_id == "F" and File.get_by_id("file").parent_id == "F"


def test_p_m5_into_current_parent(tree, storage):
    _source_folder()
    assert _run(svc.move_files("u1", ["S"], "F")) == (False, "The folder is already in the target location. There is no need to move it.")
    assert File.get_by_id("S").parent_id == "F"


def test_p_m6_row_created_after_the_preflight(tree, storage, monkeypatch):
    _source_folder()
    original = FileService.query.__func__
    calls = []

    def _query(cls, **kwargs):
        result = list(original(cls, **kwargs))
        if kwargs.get("name") == "S" and kwargs.get("parent_id") == "D":
            calls.append(1)
            if len(calls) == 1:
                _f("X", "D", tenant="u2", ftype="folder", name="S")  # appears after the preflight's lookup
        return result

    monkeypatch.setattr(FileService, "query", classmethod(_query))
    assert _run(svc.move_files("u1", ["S"], "D")) == (False, NAME_EXISTS)
    assert [f.id for f in File.select().where(File.parent_id == "X")] == []


def test_p_m7_file_half_of_oq4_unchanged(tree, storage):
    _f("m", "F", name="same.txt")
    _f("other", "D", name="same.txt")
    storage.objects[("D", "same.txt")] = b"x"
    ok, _ = _run(svc.move_files("u1", ["m"], "D"))
    assert ok and File.get_by_id("m").parent_id == "D"
    assert File.get_by_id("m").location == "same.txt_"


def test_p_m8_same_named_children_never_nest_under_a_file(tree, storage):
    _f("S", "F", ftype="folder", name="S")
    _f("fx", "S", name="x")
    _f("dx", "S", ftype="folder", name="x")
    _f("y", "dx", name="y.txt")
    ok, message = _run(svc.move_files("u1", ["S"], "D"))
    assert File.get_by_id("y").parent_id != "fx"
    assert ok or message == NAME_EXISTS
