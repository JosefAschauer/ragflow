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
"""RC-59 (invariant 219): a re-parse stops the document's additive runs (artifact_enrichment, per-doc RAPTOR) before
it deletes the task rows they report to. Step A (`stop_additive_runs_for_reparse`) runs after each site's guard and
before its first mutation, sets the cancel flag of every additive row in flight and of the enrichment lease holder,
and answers False on any Redis failure, which the site turns into a refusal. Step B (`delete_tasks_for_reparse`)
flags the lease holder again and deletes the rows. Redis here is an in-memory fake, never the container's."""

import ast
import warnings
from pathlib import Path
from types import SimpleNamespace

import pytest

warnings.filterwarnings("ignore")

REPO = Path(__file__).resolve().parents[5]


class _Redis:
    """In-memory stand-in for REDIS_CONN: ``set`` answers ``set_ok``; ``REDIS.get`` returns the lease or raises."""

    def __init__(self, lease=None, set_ok=True, lease_error=None):
        self.flags = []
        self._set_ok = set_ok
        self._lease = lease
        self._lease_error = lease_error
        self.REDIS = SimpleNamespace(get=self._get)

    def _get(self, key):
        if self._lease_error:
            raise self._lease_error
        self.lease_key = key
        return self._lease

    def set(self, key, value, exp=3600):
        self.flags.append(key)
        return self._set_ok(key) if callable(self._set_ok) else self._set_ok

    def get(self, _key):  # RedisDB.get swallows errors; reading the lease through it is a mutant
        return None


def _harness(monkeypatch, rows, redis):
    from api.db.services import document_service, task_service

    queried, deleted = [], []

    class _DocId:
        def __eq__(self, other):
            return ("doc_id", other)

    monkeypatch.setattr(document_service, "REDIS_CONN", redis)
    monkeypatch.setattr(document_service, "Task", SimpleNamespace(doc_id=_DocId()))
    monkeypatch.setattr(
        task_service.TaskService, "query",
        staticmethod(lambda **k: queried.append(k) or [r for r in rows if r.doc_id == k["doc_id"]]),
    )
    monkeypatch.setattr(task_service.TaskService, "filter_delete", staticmethod(lambda filters: deleted.append(filters)))
    return document_service.DocumentService, queried, deleted


def _row(task_id, task_type, progress, doc_id="doc-1"):
    return SimpleNamespace(id=task_id, task_type=task_type, progress=progress, doc_id=doc_id)


_DOC = SimpleNamespace(id="doc-1", kb_id="kb-1")

_ROWS = [
    _row("enr-live", "artifact_enrichment", 0.5),
    _row("rap-new", "raptor", 0.0),
    _row("rap-none", "raptor", None),
    _row("enr-failed", "artifact_enrichment", -1),
    _row("enr-done", "artifact_enrichment", 1.0),
    _row("parse-live", "", 0.5),
    _row("other-doc", "artifact_enrichment", 0.5, doc_id="doc-2"),
]


# ---- step A ----

def test_step_a_flags_live_additive_rows_and_the_lease_holder(monkeypatch):
    redis = _Redis(lease=b"lease-task:uuid-1")
    svc, queried, _ = _harness(monkeypatch, _ROWS, redis)

    assert svc.stop_additive_runs_for_reparse(_DOC) is True
    assert sorted(redis.flags) == sorted(["enr-live-cancel", "rap-new-cancel", "rap-none-cancel", "lease-task-cancel"])
    assert queried == [{"doc_id": "doc-1"}]
    from rag.utils.vision_rag import artifact_enrichment_lock_key
    assert redis.lease_key == artifact_enrichment_lock_key("kb-1", "doc-1")


def test_step_a_accepts_a_dict_document_and_flags_a_lease_holder_once(monkeypatch):
    redis = _Redis(lease="enr-live:uuid-2")
    svc, _, _ = _harness(monkeypatch, _ROWS, redis)

    assert svc.stop_additive_runs_for_reparse({"id": "doc-1", "kb_id": "kb-1"}) is True
    assert sorted(redis.flags) == sorted(["enr-live-cancel", "rap-new-cancel", "rap-none-cancel"])


def test_step_a_answers_false_when_a_flag_is_not_written(monkeypatch):
    redis = _Redis(set_ok=lambda key: key != "rap-new-cancel")
    svc, _, _ = _harness(monkeypatch, _ROWS, redis)

    assert svc.stop_additive_runs_for_reparse(_DOC) is False


def test_step_a_answers_false_when_the_lease_flag_is_not_written(monkeypatch):
    redis = _Redis(lease=b"lease-task:uuid-1", set_ok=lambda key: key != "lease-task-cancel")
    svc, _, _ = _harness(monkeypatch, [], redis)

    assert svc.stop_additive_runs_for_reparse(_DOC) is False


def test_step_a_answers_false_when_the_lease_cannot_be_read(monkeypatch):
    redis = _Redis(lease_error=ConnectionError("redis down"))
    svc, _, _ = _harness(monkeypatch, _ROWS, redis)

    assert svc.stop_additive_runs_for_reparse(_DOC) is False


def test_step_a_without_rows_or_lease_is_true_and_writes_nothing(monkeypatch):
    redis = _Redis()
    svc, _, _ = _harness(monkeypatch, [], redis)

    assert svc.stop_additive_runs_for_reparse(_DOC) is True
    assert redis.flags == []


# ---- step B ----

def test_step_b_flags_the_lease_holder_then_deletes_by_doc_id(monkeypatch):
    redis = _Redis(lease=b"late-run:uuid-3")
    svc, _, deleted = _harness(monkeypatch, _ROWS, redis)

    svc.delete_tasks_for_reparse(_DOC)
    assert redis.flags == ["late-run-cancel"]
    assert deleted == [[("doc_id", "doc-1")]]


@pytest.mark.parametrize("redis", [
    _Redis(lease=b"late-run:uuid-3", set_ok=False),
    _Redis(lease_error=ConnectionError("redis down")),
    _Redis(),
], ids=["flag-fails", "lease-read-fails", "no-lease"])
def test_step_b_always_deletes(monkeypatch, redis):
    svc, _, deleted = _harness(monkeypatch, _ROWS, redis)

    svc.delete_tasks_for_reparse({"id": "doc-1", "kb_id": "kb-1"})
    assert deleted == [[("doc_id", "doc-1")]]


def test_step_a_never_flags_ingestion_or_dataflow_rows(monkeypatch):
    redis = _Redis()
    rows = [_row("df-live", "dataflow", 0.5), _row("none-type", None, 0.5), _row("empty-type", "", 0.0)]
    svc, _, _ = _harness(monkeypatch, rows, redis)

    assert svc.stop_additive_runs_for_reparse(_DOC) is True
    assert redis.flags == []


@pytest.mark.parametrize("lease", ["late-run:uuid-3", b"late-run:uuid-3"], ids=["str", "bytes"])
def test_step_b_flags_before_it_deletes(monkeypatch, lease):
    redis = _Redis(lease=lease)
    svc, _, deleted = _harness(monkeypatch, _ROWS, redis)
    events = []
    monkeypatch.setattr(redis, "set", lambda key, _v, exp=3600: events.append(("flag", key)) or True)
    from api.db.services import task_service
    monkeypatch.setattr(task_service.TaskService, "filter_delete", staticmethod(lambda filters: events.append(("delete", filters))))

    svc.delete_tasks_for_reparse(_DOC)
    assert events == [("flag", "late-run-cancel"), ("delete", [("doc_id", "doc-1")])]


def test_a_lease_without_a_task_id_flags_nothing(monkeypatch):
    redis = _Redis(lease=b":uuid-4")
    svc, _, deleted = _harness(monkeypatch, [], redis)

    assert svc.stop_additive_runs_for_reparse(_DOC) is True
    svc.delete_tasks_for_reparse(_DOC)
    assert redis.flags == []
    assert deleted == [[("doc_id", "doc-1")]]


# ---- connector refresh (site 9, FileService.upload_document) ----

class _File:
    def __init__(self, doc_id, fingerprint):
        self.id, self.filename, self.fingerprint = doc_id, f"{doc_id}.pdf", fingerprint

    def read(self):
        return b"blob"


def _refresh_harness(monkeypatch):
    from api.db.services import file_service

    svc = file_service.FileService
    docs = {
        d: SimpleNamespace(id=d, kb_id="kb-1", location=f"{d}.pdf", content_hash="old", size=1,
                           to_dict=lambda d=d: {"id": d, "kb_id": "kb-1", "name": f"{d}.pdf"})
        for d in ("d-refused", "d-ok", "d-same")
    }
    stopped, puts, updates = [], [], []
    monkeypatch.setattr(svc, "get_root_folder", classmethod(lambda cls, _u: {"id": "root"}))
    monkeypatch.setattr(svc, "init_knowledgebase_docs", classmethod(lambda cls, _p, _u: None))
    monkeypatch.setattr(svc, "get_kb_folder", classmethod(lambda cls, _u: {"id": "kb-root"}))
    monkeypatch.setattr(svc, "dataset_folder", classmethod(lambda cls, _kb_id, _p: {"id": "kb-folder"}))
    monkeypatch.setattr(file_service.DocumentService, "get_by_id", lambda doc_id: (True, docs[doc_id]))
    monkeypatch.setattr(file_service.DocumentService, "stop_additive_runs_for_reparse",
                        lambda doc: stopped.append(doc.id) or doc.id != "d-refused")
    monkeypatch.setattr(file_service.DocumentService, "update_by_id", lambda doc_id, _d: updates.append(doc_id))
    monkeypatch.setattr(file_service.settings, "STORAGE_IMPL", SimpleNamespace(put=lambda _b, loc, *_a: puts.append(loc)))

    def upload(**kwargs):
        kb = SimpleNamespace(id="kb-1", tenant_id="t1", name="kb", parser_config={})
        files = [_File("d-refused", "new"), _File("d-ok", "new"), _File("d-same", "old")]
        return svc.upload_document.__func__.__wrapped__(svc, kb, files, "u1", **kwargs)

    return upload, docs, stopped, puts, updates


def test_connector_refresh_refused_by_step_a_changes_nothing_and_is_retried(monkeypatch):
    upload, docs, stopped, puts, updates = _refresh_harness(monkeypatch)
    err, pairs = upload()

    assert err == ["d-refused.pdf: could not stop its enrichment run; retry the sync"]
    assert stopped == ["d-refused", "d-ok"]  # unchanged content is not re-parsed, so not stopped
    assert puts == ["d-ok.pdf", "d-same.pdf"] and updates == ["d-ok", "d-same"]
    assert docs["d-refused"].content_hash == "old"  # the next sync still sees a change
    assert [d["id"] for d, _ in pairs] == ["d-ok"]


def test_connector_refresh_without_reparse_stops_nothing(monkeypatch):
    upload, docs, stopped, puts, updates = _refresh_harness(monkeypatch)
    err, pairs = upload(reparse=False)

    assert err == [] and stopped == []
    assert puts == ["d-refused.pdf", "d-ok.pdf", "d-same.pdf"]
    assert docs["d-refused"].content_hash == "new"


def test_rc267_a_refresh_writes_only_size_and_hash(monkeypatch):
    """RC-267 (R5): the refresh never writes the whole row back (a stale `run` would overwrite a concurrent change)."""
    from api.db.services import file_service

    upload, _docs, _stopped, _puts, _updates = _refresh_harness(monkeypatch)
    written = []
    monkeypatch.setattr(file_service.DocumentService, "update_by_id", lambda doc_id, data: written.append((doc_id, dict(data))))
    upload(reparse=False)
    assert written and all(set(data) == {"size", "content_hash"} for _id, data in written)


@pytest.mark.parametrize("auto_parse,reparse", [(True, True), ("1", True), (False, False), ("0", False), (None, False)])
def test_connector_passes_its_parse_intent_to_the_refresh(monkeypatch, auto_parse, reparse):
    from api.db.services import connector_service, file_service

    seen = []
    monkeypatch.setattr(file_service.FileService, "upload_document",
                        staticmethod(lambda *_a, **k: seen.append(k["reparse"]) or ([], [])))
    src = [{"id": "d1", "semantic_identifier": "a", "extension": ".pdf", "blob": b""}]
    connector_service.SyncLogsService.duplicate_and_parse(SimpleNamespace(id="kb-1"), src, "t1", "src", auto_parse)
    assert seen == [reparse]


# ---- placement at every re-parse site (AST) ----

STEP_A, STEP_B = "stop_additive_runs_for_reparse", "delete_tasks_for_reparse"
MUTATIONS = {
    "update_by_id", "filter_update", "clear_chunk_num_when_rerun", "_delete_document_indexes_for_reparse",
    "_release_doc_counters", "remove_dataset_nav_doc_sync", "delete", "delete_vision_points_by_doc_id",
    "delete_document_metadata", "filter_delete", "run", "update_document_metadata", "update_parser_config",
    "queue_dataflow", "put", "update_document_name_only", "trigger_enrichment_backfill_on_config_change",
    "reset_document_for_reparse", "update_chunk_method", STEP_B,
}
# (site, file, function path, step B expected); site 9's scope is the refresh `try` around step A.
SITES = [
    ("1 status route", "api/apps/restful_apis/document_api.py", ["_run_sync"], True),
    ("2 parse route", "api/apps/restful_apis/document_api.py", ["parse_documents", "_run_sync"], True),
    ("3 chunk_api parse", "api/apps/restful_apis/chunk_api.py", ["parse"], True),
    ("4 agent rerun", "api/apps/restful_apis/agent_api.py", ["rerun_agent"], True),
    ("5 canvas rerun", "api/apps/canvas_app.py", ["rerun"], True),
    ("8 audit --requeue", "scripts/audit_vision_image_refs.py", ["main"], True),
    ("9 connector refresh", "api/db/services/file_service.py", ["FileService", "upload_document"], False),
    ("10 document PATCH reset", "api/apps/restful_apis/document_api.py", ["update_document"], False),
]


def _find(tree, path):
    node = tree
    for name in path:
        node = next(
            n for n in ast.walk(node)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.name == name and n is not node
        )
    return node


def _calls(func, name):
    return [n for n in ast.walk(func) if isinstance(n, ast.Call) and getattr(n.func, "attr", getattr(n.func, "id", None)) == name]


def _site(rel, path):
    tree = ast.parse((REPO / rel).read_text())
    func = _find(tree, path)
    parents = {child: parent for parent in ast.walk(func) for child in ast.iter_child_nodes(parent)}
    return func, parents


@pytest.mark.parametrize("site,rel,path,has_b", SITES, ids=[s[0] for s in SITES])
def test_step_a_precedes_every_mutation_and_is_refused_on_false(site, rel, path, has_b):
    func, parents = _site(rel, path)
    (step_a,) = _calls(func, STEP_A)
    scope = func
    if site.startswith("9 "):  # upload_document's other branches write other documents
        scope = step_a
        while not isinstance(scope, ast.Try):
            scope = parents[scope]
    mutation_lines = [
        n.lineno for n in ast.walk(scope)
        if isinstance(n, ast.Call) and getattr(n.func, "attr", getattr(n.func, "id", None)) in MUTATIONS
    ]
    assert mutation_lines and step_a.lineno < min(mutation_lines), site

    # The refusal: step A sits under `not` in an if-test whose body leaves the document untouched.
    node = step_a
    while not isinstance(node, ast.If):
        node = parents[node]
    assert isinstance(parents[step_a], ast.UnaryOp) and isinstance(parents[step_a].op, ast.Not), site
    assert any(isinstance(s, (ast.Return, ast.Continue)) for s in node.body), site
    assert not any(
        getattr(n.func, "attr", getattr(n.func, "id", None)) in MUTATIONS
        for s in node.body for n in ast.walk(s) if isinstance(n, ast.Call)
    ), site


@pytest.mark.parametrize("site,rel,path,has_b", SITES, ids=[s[0] for s in SITES])
def test_step_b_replaces_the_bare_task_row_delete(site, rel, path, has_b):
    func, _ = _site(rel, path)
    assert _calls(func, "filter_delete") == [], site
    assert len(_calls(func, STEP_B)) == (1 if has_b else 0), site


def test_status_route_runs_step_a_only_for_a_rerun_or_a_delete_after_the_cancel_branch():
    func, parents = _site("api/apps/restful_apis/document_api.py", ["_run_sync"])
    (step_a,) = _calls(func, STEP_A)
    gate = parents[parents[step_a]]
    assert isinstance(gate, ast.BoolOp) and isinstance(gate.op, ast.And)
    assert ast.unparse(gate.values[0]) == "str(req['run']) == TaskStatus.RUNNING.value or req.get('delete', False)"
    (cancel_scoped,) = _calls(func, "cancel_non_ingestion_tasks_of")
    assert step_a.lineno > cancel_scoped.lineno


def test_document_patch_runs_step_a_after_its_guard_only_when_it_resets():
    func, parents = _site("api/apps/restful_apis/document_api.py", ["update_document"])
    (step_a,) = _calls(func, STEP_A)
    (guard,) = _calls(func, "reparse_blocked")
    assert guard.lineno < step_a.lineno
    assert ast.unparse(parents[parents[step_a]].values[0]) == "reparse_needed"
    # The PATCH is the only caller of the reset; step A there would come after the PATCH's own writes.
    reset, _ = _site("api/apps/services/document_api_service.py", ["reset_document_for_reparse"])
    assert _calls(reset, STEP_A) == []


def test_the_reset_runs_step_b_split_around_its_transaction():
    # C3 (invariant 317): the reset is a step-B site through the split helpers. The lease flag (Redis) comes
    # before the transaction; the task rows are deleted inside it, with the UNSTART write; no bare or legacy step B.
    reset, _ = _site("api/apps/services/document_api_service.py", ["reset_document_for_reparse"])
    first_write, parents = _site("api/apps/services/document_api_service.py", ["_reset_run_and_delete_rows"])
    (flag,) = _calls(reset, "flag_lease_holder_for_reparse")
    (txn_call,) = _calls(reset, "_reset_run_and_delete_rows")
    assert flag.lineno < txn_call.lineno
    (delete,) = _calls(first_write, "delete_task_rows_in_transaction")
    (unstart,) = _calls(first_write, "update_by_id_in_transaction")
    node = delete
    while not isinstance(node, ast.With):
        node = parents[node]
    assert ast.unparse(node.items[0].context_expr) == "DB.atomic()"
    assert unstart.lineno < delete.lineno and node.lineno < unstart.lineno
    for func in (reset, first_write):
        assert _calls(func, "filter_delete") == [] and _calls(func, STEP_B) == []


def test_step_b_keeps_flagging_before_its_delete_through_the_split_helper():
    # C3: delete_tasks_for_reparse (the other six sites) is the flag helper followed by the bare delete.
    func, _ = _site("api/db/services/document_service.py", ["DocumentService", STEP_B])
    (flag,) = _calls(func, "flag_lease_holder_for_reparse")
    (delete,) = _calls(func, "filter_delete")
    assert flag.lineno < delete.lineno


def test_connector_refresh_stops_only_changed_content():
    func, parents = _site("api/db/services/file_service.py", ["FileService", "upload_document"])
    (step_a,) = _calls(func, STEP_A)
    assert [ast.unparse(v) for v in parents[parents[step_a]].values[:2]] == ["reparse", "new_hash != old_hash"]
