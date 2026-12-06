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
"""RC-149 (fork): a file commit writes only rows it authorised on locked rows. Plan:
docs/develop/audits/rc149_file_commit_authz/plan.md §3, §7 (pin ids in the test names).

Real models on a file-backed SQLite database. SQLite has no ``FOR UPDATE``, so the lock protocol is pinned by an
event log: every locking read and every SQL statement in order. A two-site check (phase A and the locked phase B) has
an outcome pin plus a pin per site (§7 "Two-site checks"); the phase B sites are reached by a hook between the phases.
"""

import datetime
import inspect
import json
import warnings

warnings.filterwarnings("ignore")

import peewee
import pytest
from peewee import SqliteDatabase

from api.db import db_models
from api.db.db_models import File, FileCommit, FileCommitItem
from api.db.services import common_service, file_commit_service as fcs
from api.db.services.file_commit_service import CommitRefused, FileCommitService
from common import settings

DENIED = (102, "File or folder not found.")
NOT_FOLDER = (101, "A commit needs a folder.")
FOLDER_TARGET = (101, "A folder cannot be changed by a commit.")
NOT_LOCAL = (101, "Only uploaded files can be changed by a commit.")
LIVE_DELETE = (101, "Delete the file in the file manager first.")
RENAME = (101, "Invalid rename target.")
REQUEST = (101, "Invalid commit request.")
CHANGED = (103, "The folder changed during the commit. Retry.")
BUSY = (103, "The folder is busy. Retry.")


class CountingStorage:
    def __init__(self):
        self.puts = []

    def put(self, bucket, key, blob, *_a, **_k):
        self.puts.append((bucket, key, blob))

    def get(self, *_a, **_k):
        return b""

    def obj_exist(self, *_a, **_k):
        return False


@pytest.fixture()
def db(monkeypatch, tmp_path):
    sqlite = SqliteDatabase(str(tmp_path / "rc149.db"))

    def _refuse(*_a, **_k):
        raise AssertionError("test reached the configured database server")

    monkeypatch.setattr(db_models.DB, "connect", _refuse)
    monkeypatch.setattr(peewee.Select, "for_update", lambda self, *_a, **_k: self)
    for module in (fcs, common_service):
        monkeypatch.setattr(module, "DB", sqlite, raising=False)
    for name, _ in inspect.getmembers(FileCommitService):
        raw = inspect.getattr_static(FileCommitService, name, None)
        if isinstance(raw, classmethod) and hasattr(raw.__func__, "__wrapped__"):
            monkeypatch.setattr(FileCommitService, name, classmethod(sqlite.connection_context()(inspect.unwrap(raw.__func__))))
    models = [File, FileCommit, FileCommitItem]
    with sqlite.bind_ctx(models):
        sqlite.create_tables(models)
        try:
            yield sqlite
        finally:
            sqlite.close()


@pytest.fixture()
def storage(monkeypatch):
    mem = CountingStorage()
    monkeypatch.setattr(settings, "STORAGE_IMPL", mem)
    return mem


def _f(file_id, parent_id, tenant="u1", ftype="txt", source_type="", name=None):
    File.create(id=file_id, parent_id=parent_id, tenant_id=tenant, created_by=tenant, name=name or file_id, location="orig", size=7, type=ftype, source_type=source_type)


@pytest.fixture()
def tree(db, storage):
    """Caller u1: root R (self-parented), folder F under R, folder B under F. Other tenant u2."""
    _f("R", "R", ftype="folder")
    _f("F", "R", ftype="folder")
    _f("B", "F", ftype="folder")
    return db


@pytest.fixture()
def events(db, monkeypatch):
    log = []
    original_execute = db.execute_sql

    def _execute(sql, *args, **kwargs):
        log.append(("sql", sql))
        return original_execute(sql, *args, **kwargs)

    monkeypatch.setattr(db, "execute_sql", _execute)
    original_lock = fcs._lock_file_row

    def _lock(file_id):
        log.append(("lock", file_id))
        return original_lock(file_id)

    monkeypatch.setattr(fcs, "_lock_file_row", _lock)

    def _for_update(self, *_a, **_k):
        # SQLite cannot lock; the call itself is what production relies on (sol code review F2).
        log.append(("for_update", self.model.__name__))
        return self

    monkeypatch.setattr(peewee.Select, "for_update", _for_update)
    return log


def _between_phases(monkeypatch, hook):
    original = fcs._phase_a

    def _phase_a(*args, **kwargs):
        result = original(*args, **kwargs)
        hook()
        return result

    monkeypatch.setattr(fcs, "_phase_a", _phase_a)


def _commit(folder, files, message="m", caller="u1"):
    try:
        return FileCommitService.create_commit(folder, caller, message, files)
    except CommitRefused as refusal:
        return (refusal.code, refusal.message)


def _ok(result):
    assert isinstance(result, FileCommit), f"commit refused: {result}"
    return result


def _rows():
    return sorted((f.id, f.parent_id, f.tenant_id, f.name, f.location, f.size) for f in File.select())


def _assert_refused(result, expected, before, storage):
    assert result == expected
    assert storage.puts == []
    assert FileCommit.select().count() == before["commits"]
    assert FileCommitItem.select().count() == before["items"]
    assert _rows() == before["rows"]


def _state():
    return {"commits": FileCommit.select().count(), "items": FileCommitItem.select().count(), "rows": _rows()}


def _add(file_id, op="add", **extra):
    return {"file_id": file_id, "operation": op, "content": "x", **extra}


def _head(folder, tree_state, create_time=1, commit_id="h0"):
    FileCommit.insert(id=commit_id, folder_id=folder, parent_id=None, message="h", author_id="u1", file_count=0, tree_state=json.dumps(tree_state)).execute()
    FileCommit.update(create_time=create_time).where(FileCommit.id == commit_id).execute()


# ── Folder cells ────────────────────────────────────────────────────────────


def test_p_c0_owner_add_commits(tree, storage):
    _f("x", "F")
    commit = _commit("F", [_add("x")])
    assert commit.folder_id == "F"
    assert len(storage.puts) == 1
    row = File.get_by_id("x")
    assert row.location.startswith(".objects/") and row.size == 1


def test_p_c1_depth_two_modify(tree, storage):
    _f("x", "B")
    assert _commit("F", [_add("x", op="modify")]).folder_id == "F"


def test_p_c2_tenant_root_as_folder(tree, storage):
    _f("x", "R")
    assert _commit("R", [_add("x")]).folder_id == "R"


@pytest.mark.parametrize("folder", ["missing", "a-dataset-id"])
@pytest.mark.parametrize("with_target", [False, True])
def test_p_f1_missing_folder(tree, storage, folder, with_target):
    # files: [] is the cell that bites: with a target, the target walk denies the same way (sol r2 F3).
    _f("x", "F")
    before = _state()
    _assert_refused(_commit(folder, [_add("x")] if with_target else []), DENIED, before, storage)


@pytest.mark.parametrize("files", [[], [_add("y")]])
def test_p_f2_other_tenants_folder(tree, storage, files):
    _f("G", "R2", tenant="u2", ftype="folder")
    _f("y", "G", tenant="u2")
    before = _state()
    _assert_refused(_commit("G", files), DENIED, before, storage)


def test_p_f3_own_non_folder_as_folder(tree, storage):
    _f("doc", "F")
    before = _state()
    _assert_refused(_commit("doc", []), NOT_FOLDER, before, storage)


@pytest.mark.parametrize("ftype", ["txt", "folder"])
def test_p_f4_f5_share_never_grants_a_folder(tree, storage, monkeypatch, ftype):
    # The share branch of the predicate is made to grant everything: R1 is owner equality, not the predicate.
    import api.common.check_team_permission as ctp

    monkeypatch.setattr(ctp, "check_file_team_permission", lambda *_a, **_k: True)
    _f("G", "R2", tenant="u2", ftype=ftype)
    before = _state()
    _assert_refused(_commit("G", []), DENIED, before, storage)


# ── Target cells ────────────────────────────────────────────────────────────


def test_p_t1_own_file_outside_tree(tree, storage):
    _f("x", "R")
    before = _state()
    _assert_refused(_commit("F", [_add("x")]), DENIED, before, storage)


@pytest.mark.parametrize("op", ["add", "modify", "rename"])
def test_p_t2_other_tenants_file_outside(tree, storage, op):
    _f("victim", "elsewhere", tenant="u2")
    before = _state()
    change = _add("victim", op=op, new_name="pwned.txt")
    _assert_refused(_commit("F", [change]), DENIED, before, storage)


def test_p_t3_other_tenants_file_inside(tree, storage):
    _f("victim", "F", tenant="u2")
    before = _state()
    _assert_refused(_commit("F", [_add("victim")]), DENIED, before, storage)


@pytest.mark.parametrize("op", ["add", "rename"])
def test_p_t4_folder_targets(tree, storage, op):
    _f("S", "F", ftype="folder", source_type="skill_space")
    before = _state()
    _assert_refused(_commit("F", [_add("B", op=op, new_name="n")]), FOLDER_TARGET, before, storage)
    _assert_refused(_commit("F", [_add("S", op=op, new_name="n")]), FOLDER_TARGET, before, storage)


def test_p_t5_folder_itself_as_target(tree, storage):
    before = _state()
    _assert_refused(_commit("F", [_add("F")]), FOLDER_TARGET, before, storage)


@pytest.mark.parametrize("source_type", ["knowledgebase", "s3"])
def test_p_t6_t7_non_local_targets(tree, storage, source_type):
    _f("x", "F", source_type=source_type)
    before = _state()
    _assert_refused(_commit("F", [_add("x")]), NOT_LOCAL, before, storage)


def test_p_t8_local_source_type(tree, storage):
    _f("x", "F", source_type="local")
    assert _commit("F", [_add("x")]).folder_id == "F"


@pytest.mark.parametrize("op", ["add", "rename"])
def test_p_t10_missing_target(tree, storage, op):
    _head("F", {"gone": {"hash": "h", "name": "gone"}})
    before = _state()
    for file_id in ("never", "gone"):
        _assert_refused(_commit("F", [_add(file_id, op=op, new_name="n")]), DENIED, before, storage)


@pytest.mark.parametrize("shape", ["cycle", "orphan", "other-root"])
def test_p_t11_broken_chains(tree, storage, shape, monkeypatch):
    if shape == "cycle":
        _f("c1", "c2", ftype="folder")
        _f("c2", "c1", ftype="folder")
        _f("x", "c1")
    elif shape == "orphan":
        _f("x", "no-such-parent")
    else:
        _f("R9", "R9", ftype="folder")
        _f("x", "R9")
    reads = []
    original = fcs._read_file_row

    def _counted(file_id):
        reads.append(file_id)
        assert len(reads) < 50, "the ancestry walk did not terminate"
        return original(file_id)

    monkeypatch.setattr(fcs, "_read_file_row", _counted)
    before = _state()
    _assert_refused(_commit("F", [_add("x")]), DENIED, before, storage)


def test_p_t12_own_file_under_foreign_folder_in_tree(tree, storage):
    # RC-193: denied. Before, ancestors between target and folder were not checked and this committed.
    _f("G", "F", tenant="u2", ftype="folder")
    _f("x", "G")
    before = _state()
    _assert_refused(_commit("F", [_add("x")]), DENIED, before, storage)


@pytest.mark.parametrize("op", ["add", "modify", "rename"])
@pytest.mark.parametrize("foreign", ["top", "middle", "parent"])
def test_rc193_foreign_folder_at_each_chain_position_is_denied(tree, storage, foreign, op):
    # F > top > middle > parent > x; exactly one of the three is another tenant's folder.
    chain = ["top", "middle", "parent"]
    for above, name in zip(["F"] + chain, chain):
        _f(name, above, tenant="u2" if name == foreign else "u1", ftype="folder")
    _f("x", "parent")
    before = _state()
    _assert_refused(_commit("F", [_add("x", op=op, new_name="n")]), DENIED, before, storage)


def test_rc193_own_deep_chain_commits(tree, storage):
    _f("top", "F", ftype="folder"), _f("middle", "top", ftype="folder"), _f("parent", "middle", ftype="folder")
    _f("x", "parent")
    _ok(_commit("F", [_add("x")]))
    assert len(storage.puts) == 1


def test_rc193_non_folder_row_in_between_is_denied(tree, storage):
    _f("notfolder", "F")  # the caller's own file used as a parent
    _f("x", "notfolder")
    before = _state()
    _assert_refused(_commit("F", [_add("x")]), DENIED, before, storage)


def test_rc193_denial_comes_before_a_kind_answer(tree, storage):
    # The target is a knowledgebase row (kind answer NOT_LOCAL) under a foreign folder: the denial wins.
    _f("G", "F", tenant="u2", ftype="folder")
    _f("kb", "G", source_type="knowledgebase")
    before = _state()
    _assert_refused(_commit("F", [_add("kb")]), DENIED, before, storage)


def test_rc193_foreign_folder_above_the_commit_folder_is_accepted(db, storage):
    # The commit folder's own ancestors are not judged.
    _f("R", "R", ftype="folder")
    _f("up", "R", tenant="u2", ftype="folder")
    _f("F", "up", ftype="folder")
    _f("x", "F")
    _ok(_commit("F", [_add("x")]))


@pytest.mark.parametrize("source_type", ["skill_space", "knowledgebase"])
def test_rc193_ancestor_source_type_is_not_judged(tree, storage, source_type):
    _f("S", "F", ftype="folder", source_type=source_type)
    _f("x", "S")
    _ok(_commit("F", [_add("x")]))


def test_rc193_chain_row_also_named_as_a_delete_id_is_read_from_the_locked_set(tree, storage):
    # G is on x's chain and is named as a delete id in the same commit (lab cell P26). G is foreign: denied, and the
    # denial is reached without a missing-row error.
    _f("G", "F", tenant="u2", ftype="folder")
    _f("x", "G")
    _head("F", {"G": {"hash": "h", "name": "G"}})
    before = _state()
    _assert_refused(_commit("F", [_add("x"), {"file_id": "G", "operation": "delete"}]), DENIED, before, storage)


@pytest.mark.parametrize("folder", ["R", "kbroot"])
def test_rc193_team_upload_chain_answers_the_denial_as_before(tree, storage, folder):
    # A member's upload into a team dataset builds: member root > .knowledgebase (member) > dataset folder (owner
    # tenant) > document File (owner tenant, knowledgebase). The target is another tenant's row, so C2 already denied
    # it before RC-193 (102); the answer is unchanged (the lab's 400 -> 404 change does not exist in the fork).
    _f("kbroot", "R", ftype="folder", source_type="knowledgebase", name=".knowledgebase")
    _f("ds", "kbroot", tenant="u2", ftype="folder", source_type="knowledgebase")
    _f("docfile", "ds", tenant="u2", source_type="knowledgebase")
    before = _state()
    _assert_refused(_commit(folder, [_add("docfile")]), DENIED, before, storage)


def test_rc193_phase_b_judges_the_locked_rows(tree, storage, monkeypatch):
    # The chain is the caller's own in phase A; the folder in between changes tenant before the locks.
    _f("G", "F", ftype="folder")
    _f("x", "G")
    _between_phases(monkeypatch, lambda: File.update(tenant_id="u2").where(File.id == "G").execute())
    result = _commit("F", [_add("x")])
    assert result == DENIED and storage.puts == []
    assert File.get_by_id("x").location == "orig"


def test_rc193_ancestor_check_adds_no_query(tree, storage, events):
    _f("top", "F", ftype="folder"), _f("x", "top")
    _ok(_commit("F", [_add("x")]))
    locks = [e for e in events if e[0] == "lock"]
    assert [file_id for _, file_id in locks] == ["F", "top", "x"]
    # Between the last locking read and the head read (where the checks run) no statement is sent at all.
    last_lock = max(i for i, e in enumerate(events) if e[0] == "for_update")
    after = [sql for kind, sql in events[last_lock + 1:] if kind == "sql"]
    assert 'FROM "file" ' in after[0] and '"file_commit"' in after[1]


def test_p_t13_denial_before_kind(tree, storage):
    _f("G", "F", tenant="u2", ftype="folder")
    _f("kb", "F", tenant="u2", source_type="knowledgebase")
    before = _state()
    _assert_refused(_commit("F", [_add("G")]), DENIED, before, storage)
    _assert_refused(_commit("F", [_add("kb")]), DENIED, before, storage)


# ── Delete cells ────────────────────────────────────────────────────────────


def test_p_d1_history_only_delete(tree, storage):
    _head("F", {"gone": {"hash": "h1", "location": ".objects/h1", "name": "gone"}})
    commit = _commit("F", [{"file_id": "gone", "operation": "delete"}])
    assert json.loads(commit.tree_state)["gone"]["status"] == "0"
    item = FileCommitItem.get(FileCommitItem.commit_id == commit.id)
    assert item.old_hash == "h1"
    assert storage.puts == []


def test_p_d2_live_file_refused(tree, storage):
    _f("x", "F")
    _head("F", {"x": {"hash": "h", "name": "x"}})
    before = _state()
    _assert_refused(_commit("F", [{"file_id": "x", "operation": "delete"}]), LIVE_DELETE, before, storage)


def test_p_d3_moved_out_is_not_live(tree, storage):
    _f("x", "R")
    _head("F", {"x": {"hash": "h", "name": "x"}})
    rows = _rows()
    assert json.loads(_commit("F", [{"file_id": "x", "operation": "delete"}]).tree_state)["x"]["status"] == "0"
    assert _rows() == rows


def test_p_d4_d5_not_in_tree(tree, storage):
    _f("victim", "F", tenant="u2")
    _head("F", {})
    before = _state()
    for file_id in ("never", "victim"):
        _assert_refused(_commit("F", [{"file_id": file_id, "operation": "delete"}]), DENIED, before, storage)


def test_p_d6_delete_only_on_foreign_folder(tree, storage):
    _f("G", "R2", tenant="u2", ftype="folder")
    _head("G", {"gone": {"hash": "h"}})
    before = _state()
    _assert_refused(_commit("G", [{"file_id": "gone", "operation": "delete"}]), DENIED, before, storage)


# ── Request and rename cells ────────────────────────────────────────────────


def test_p_v1_missing_operation_is_modify(tree, storage):
    _f("x", "F")
    commit = _commit("F", [{"file_id": "x", "content": "x"}])
    assert FileCommitItem.get(FileCommitItem.commit_id == commit.id).operation == "modify"


@pytest.mark.parametrize("op", ["bogus", "a" * 17, None])
def test_p_v2_unknown_operation(tree, storage, op):
    _f("x", "F")
    before = _state()
    _assert_refused(_commit("F", [{"file_id": "x", "operation": op}]), REQUEST, before, storage)


def test_p_v3_empty_commit(tree, storage):
    assert _commit("F", []).file_count == 0


@pytest.mark.parametrize("files", [{}, "", None, ["not-an-object"]])
def test_p_v4_files_shape(tree, storage, files):
    before = _state()
    _assert_refused(_commit("F", files), REQUEST, before, storage)


@pytest.mark.parametrize("content", [None, 3, ["x"], {}])
def test_p_v5_content_type_after_a_valid_add(tree, storage, content):
    _f("x", "F")
    _f("y", "F")
    before = _state()
    _assert_refused(_commit("F", [_add("x"), {"file_id": "y", "operation": "add", "content": content}]), REQUEST, before, storage)


@pytest.mark.parametrize("op", ["add", "modify"])
def test_p_v9_missing_content_is_empty(tree, storage, op):
    _f("x", "F")
    _ok(_commit("F", [{"file_id": "x", "operation": op}]))
    assert storage.puts == [("F", ".objects/e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855", b"")]


@pytest.mark.parametrize("change", [{"file_id": ""}, {}, {"file_id": None}, {"file_id": "x" * 33}])
def test_p_v6_file_id_shape(tree, storage, change):
    before = _state()
    _assert_refused(_commit("F", [{"operation": "add", "content": "x", **change}]), REQUEST, before, storage)


@pytest.mark.parametrize("pair", [("add", "add"), ("rename", "add"), ("delete", "delete")])
def test_p_v7_duplicate_ids(tree, storage, pair):
    _f("x", "F")
    before = _state()
    files = [_add("x", op=op, new_name="n") for op in pair]
    _assert_refused(_commit("F", files), REQUEST, before, storage)


def test_p_v8_lengths(tree, storage):
    _f("x", "F")
    before = _state()
    _assert_refused(_commit("F", [_add("x")], message="m" * 513), REQUEST, before, storage)
    _assert_refused(_commit("F", [_add("x", op="rename", new_name="n", old_name="o" * 256)]), REQUEST, before, storage)


@pytest.mark.parametrize("message", [3, ["m"], None])
def test_p_v10_message_type(tree, storage, message):
    before = _state()
    _assert_refused(_commit("F", [], message=message), REQUEST, before, storage)


def test_p_n1_rename(tree, storage):
    _f("x", "F", name="old.txt")
    _head("F", {"x": {"hash": "h", "name": "old.txt"}})
    commit = _commit("F", [_add("x", op="rename", new_name="new.txt")])
    assert File.get_by_id("x").name == "new.txt"
    assert json.loads(commit.tree_state)["x"]["name"] == "new.txt"


@pytest.mark.parametrize("new_name", ["", "n" * 256, 3, None])
def test_p_n2_n8_name_rules(tree, storage, new_name):
    _f("x", "F")
    before = _state()
    _assert_refused(_commit("F", [{"file_id": "x", "operation": "rename", "new_name": new_name}]), RENAME, before, storage)
    _assert_refused(_commit("F", [{"file_id": "x", "operation": "rename"}]), RENAME, before, storage)


def test_p_n3_slash_allowed(tree, storage):
    _f("x", "F")
    _ok(_commit("F", [_add("x", op="rename", new_name="a/b")]))
    assert File.get_by_id("x").name == "a/b"


def test_p_n4_n5_sibling_rule_is_exact_case(tree, storage):
    _f("x", "F", name="x.txt")
    _f("sib", "F", name="Taken.txt")
    before = _state()
    _assert_refused(_commit("F", [_add("x", op="rename", new_name="Taken.txt")]), RENAME, before, storage)
    _ok(_commit("F", [_add("x", op="rename", new_name="taken.txt")]))
    assert File.get_by_id("x").name == "taken.txt"


def test_p_n6_in_commit_collisions(tree, storage):
    _f("a", "F", name="a.txt")
    _f("b", "F", name="b.txt")
    before = _state()
    same = [_add("a", op="rename", new_name="c.txt"), _add("b", op="rename", new_name="c.txt")]
    swap = [_add("a", op="rename", new_name="b.txt"), _add("b", op="rename", new_name="a.txt")]
    _assert_refused(_commit("F", same), RENAME, before, storage)
    _assert_refused(_commit("F", swap), RENAME, before, storage)


def test_p_n7_own_current_name(tree, storage):
    _f("x", "F", name="x.txt")
    _ok(_commit("F", [_add("x", op="rename", new_name="x.txt")]))
    assert File.get_by_id("x").name == "x.txt"


def test_p_n9_name_under_another_parent(tree, storage):
    _f("x", "F", name="x.txt")
    _f("other", "B", name="y.txt")
    _ok(_commit("F", [_add("x", op="rename", new_name="y.txt")]))
    assert File.get_by_id("x").name == "y.txt"


# ── Previous-tree cells ─────────────────────────────────────────────────────


def test_p_s1_legacy_backfill_after_the_locks(tree, storage, events):
    _f("x", "F")
    _f("old", "B")
    _head("F", {"old": {"hash": "h", "name": "old"}})
    events.clear()
    commit = _commit("F", [_add("x")])
    assert json.loads(commit.tree_state)["old"]["parent_id"] == "B"
    events[:] = [e for e in events if e[0] != "for_update"]
    last_lock = max(i for i, e in enumerate(events) if e[0] == "lock")
    backfill = [i for i, e in enumerate(events) if e[0] == "sql" and '"file"' in e[1] and i > last_lock + 1]
    assert backfill, "the backfill read must come after the last lock"


@pytest.mark.parametrize("raw", ["{not json", "[1, 2]", '"text"'])
def test_p_s2_s3_corrupt_tree_resets(tree, storage, raw):
    _f("x", "F")
    FileCommit.insert(id="h0", folder_id="F", parent_id=None, message="h", author_id="u1", file_count=0, tree_state=raw).execute()
    commit = _commit("F", [_add("x")])
    assert set(json.loads(commit.tree_state)) == {"x"}


def test_p_s4_non_mapping_entry_delete(tree, storage):
    _head("F", {"odd": "not-a-mapping"})
    before = _state()
    _assert_refused(_commit("F", [{"file_id": "odd", "operation": "delete"}]), DENIED, before, storage)


# ── Batch and lock cells ────────────────────────────────────────────────────


def test_p_b1_any_refusal_before_the_first_put(tree, storage):
    _f("x", "F")
    _f("victim", "F", tenant="u2")
    _f("sib", "F", name="taken")
    _f("ren", "F", name="ren")
    _head("F", {})
    before = _state()
    for bad, expected in (
        (_add("victim"), DENIED),
        (_add("B"), FOLDER_TARGET),
        (_add("ren", op="rename", new_name="taken"), RENAME),
        ({"file_id": "nope", "operation": "delete"}, DENIED),
    ):
        _assert_refused(_commit("F", [_add("x"), bad]), expected, before, storage)


def test_p_l1_lock_set_and_order(tree, storage, events):
    _f("C", "B", ftype="folder")
    _f("x", "C")
    _f("y", "F")
    _ok(_commit("F", [_add("y"), _add("x")]))
    assert [e[1] for e in events if e[0] == "lock"] == sorted(["F", "B", "C", "x", "y"])
    # every locking read is a FOR UPDATE on File, issued inside that lock step
    steps = [(events[i][0], events[i + 1]) for i in range(len(events) - 1) if events[i][0] == "lock"]
    assert steps and all(nxt == ("for_update", "File") for _, nxt in steps), steps


def test_p_l2_no_plain_read_before_the_last_lock(tree, storage, events):
    _f("x", "B")
    _head("F", {"x": {"hash": "h", "name": "x"}})
    events.clear()
    _ok(_commit("F", [_add("x", op="rename", new_name="n")]))
    events[:] = [e for e in events if e[0] != "for_update"]  # P-L1 pins those; here only statements count
    begin = next(i for i, e in enumerate(events) if e == ("sql", "BEGIN"))
    last_lock = max(i for i, e in enumerate(events) if e[0] == "lock")
    window = events[begin + 1 : last_lock + 2]
    assert [e[0] for e in window] == ["lock", "sql"] * (len(window) // 2), window
    later = [e[1] for e in events[last_lock + 2 :] if e[0] == "sql"]
    assert any('"file_commit"' in s and "SELECT" in s for s in later)  # head read after the locks
    assert any("INSERT" in s and '"file_commit"' in s for s in later)


def test_p_l3_reparented_between_phases(tree, storage, monkeypatch):
    _f("x", "F")
    _between_phases(monkeypatch, lambda: File.update(parent_id="R").where(File.id == "x").execute())
    assert _commit("F", [_add("x")]) == CHANGED
    assert storage.puts == [] and FileCommit.select().count() == 0


def test_p_l4_deadlock_is_busy(tree, storage, monkeypatch):
    _f("x", "F")

    def _deadlock(_file_id):
        raise peewee.OperationalError(1213, "Deadlock found")

    monkeypatch.setattr(fcs, "_lock_file_row", _deadlock)
    before = _state()
    _assert_refused(_commit("F", [_add("x")]), BUSY, before, storage)


def test_p_l5_non_owner_takes_no_lock(tree, storage, events):
    _f("G", "R2", tenant="u2", ftype="folder")
    _f("y", "G", tenant="u2")
    for files in ([], [_add("y")]):
        events.clear()
        assert _commit("G", files) == DENIED
        assert [e for e in events if e[0] == "lock"] == []


def test_p_l6_locked_owner_check(tree, storage, monkeypatch):
    _f("y", "F", tenant="u2")
    _head("F", {"gone": {"hash": "h"}})
    _between_phases(monkeypatch, lambda: File.update(tenant_id="u2").where(File.id == "F").execute())
    for files in ([_add("y")], [{"file_id": "gone", "operation": "delete"}]):
        File.update(tenant_id="u1").where(File.id == "F").execute()  # phase A sees the owner; the hook flips it
        assert _commit("F", files) == DENIED
    assert storage.puts == [] and FileCommit.select().count() == 1


def test_p_l8_cycle_between_phases_terminates(tree, storage, monkeypatch):
    _f("C", "B", ftype="folder")
    _f("x", "C")
    original = fcs._walk_to_folder

    def _bounded(target_id, folder_id, get):
        calls = []

        def _get(file_id):
            calls.append(file_id)
            assert len(calls) < 50, "the locked re-walk did not terminate"
            return get(file_id)

        return original(target_id, folder_id, _get)

    monkeypatch.setattr(fcs, "_walk_to_folder", _bounded)
    _between_phases(monkeypatch, lambda: File.update(parent_id="C").where(File.id == "B").execute())
    assert _commit("F", [_add("x")]) == CHANGED
    assert storage.puts == []


def test_p_l11_case_variant_ids_are_canonical(tree, storage, events, monkeypatch):
    # Production compares File.id case-insensitively (utf8mb4_0900_ai_ci); SQLite does not, so the unlocked lookup is
    # made case-insensitive here. Locks, tree keys and the storage bucket must use the stored ids (astra A2).
    monkeypatch.setattr(fcs, "_read_file_row", lambda file_id: File.select().where(peewee.fn.LOWER(File.id) == file_id.lower()).first())
    _f("x", "B")
    commit = _ok(_commit("f", [_add("X")]))
    assert commit.folder_id == "F"
    assert set(json.loads(commit.tree_state)) == {"x"}
    assert {bucket for bucket, _key, _blob in storage.puts} == {"F"}
    assert [e[1] for e in events if e[0] == "lock"] == sorted(["F", "B", "x"])
    storage.puts.clear()
    before = _state()
    _assert_refused(_commit("F", [_add("x"), _add("X")]), REQUEST, before, storage)


def test_p_l9_target_deleted_between_phases(tree, storage, monkeypatch):
    _f("x", "F")
    _between_phases(monkeypatch, lambda: File.delete().where(File.id == "x").execute())
    assert _commit("F", [_add("x")]) == CHANGED
    assert storage.puts == []


@pytest.mark.parametrize("offset", [10_000_000, 0])
def test_p_l7_create_time_strictly_above_the_head(tree, storage, monkeypatch, offset):
    fixed = 1_800_000_000_000
    monkeypatch.setattr(fcs, "current_timestamp", lambda: fixed)
    _f("x", "F")
    _head("F", {}, create_time=fixed + offset)
    commit = _commit("F", [_add("x")])
    stored = FileCommit.get_by_id(commit.id)
    assert stored.create_time == fixed + offset + 1
    expected_date = datetime.datetime.fromtimestamp((fixed + offset + 1) / 1000).strftime("%Y-%m-%d %H:%M:%S")
    assert str(stored.create_date).startswith(expected_date)
    assert FileCommitService._get_latest_commit("F").id == commit.id


def test_p_l10_head_read_error_propagates(tree, storage, monkeypatch):
    _f("x", "F")
    original_first = peewee.ModelSelect.first

    def _first(self, *args, **kwargs):
        if self.model is FileCommit:
            raise peewee.OperationalError(2013, "Lost connection")
        return original_first(self, *args, **kwargs)

    monkeypatch.setattr(peewee.ModelSelect, "first", _first)
    with pytest.raises(peewee.OperationalError):
        FileCommitService.create_commit("F", "u1", "m", [_add("x")])
    monkeypatch.setattr(peewee.ModelSelect, "first", original_first)
    assert FileCommit.select().count() == 0 and storage.puts == []


def test_p_e1_predicate_owner_branch_first(db, monkeypatch):
    import api.common.check_team_permission as ctp

    def _boom(*_a, **_k):
        raise AssertionError("share lookup reached for the owner")

    monkeypatch.setattr(ctp.FileService, "get_kb_id_by_file_id", _boom)
    monkeypatch.setattr(ctp.KnowledgebaseService, "get_by_id", _boom)
    monkeypatch.setattr(ctp.TenantService, "get_joined_tenants_by_user_id", _boom)
    _f("x", "R")
    assert ctp.check_file_team_permission(File.get_by_id("x"), "u1") is True


# ── RC-157 ──────────────────────────────────────────────────────────────────


def test_p_r1_changes_scan_visits_each_folder_once(tree, storage, monkeypatch):
    _f("x", "R")
    _f("y", "B")
    calls = []
    original = fcs._collect_all_files_under

    def _counted(folder_id):
        calls.append(folder_id)
        return original(folder_id)

    monkeypatch.setattr(fcs, "_collect_all_files_under", _counted)
    monkeypatch.setattr(fcs, "_compute_file_hash", lambda *_a, **_k: "h")
    changes = FileCommitService.get_uncommitted_changes("R")
    assert {c["file_id"] for c in changes} == {"x", "y"}
    assert sorted(calls) == ["B", "F", "R"]


def test_aftermath_changes_scan_raises_on_a_read_error_instead_of_hiding_changes(tree, storage, monkeypatch):
    """A failed sub-folder read used to be swallowed: changes under it were left out of the list silently."""
    _f("x", "R")
    _f("y", "B")
    monkeypatch.setattr(fcs, "_compute_file_hash", lambda *_a, **_k: "h")
    _ok(_commit("R", [_add("x"), _add("y")]))
    original = fcs._collect_all_files_under

    def _failing(folder_id):
        if folder_id == "B":
            raise peewee.OperationalError("connection lost")
        return original(folder_id)

    monkeypatch.setattr(fcs, "_collect_all_files_under", _failing)
    with pytest.raises(peewee.OperationalError):
        FileCommitService.get_uncommitted_changes("R")
