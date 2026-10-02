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
"""Slice-3a: cancel/stop/abandon of a DONE document whose only in-flight work is
additive artifact_enrichment must NOT wipe its parsed chunks or FAIL-stamp it."""

import inspect
from types import SimpleNamespace

from common.constants import TaskStatus


# ---- scoped cancel primitive ----

def test_cancel_non_ingestion_tasks_of_scopes_to_enrichment(monkeypatch):
    from api.db.services import task_service

    tasks = [
        SimpleNamespace(id="t-chunk", task_type="chunk"),
        SimpleNamespace(id="t-enrich", task_type="artifact_enrichment"),
        SimpleNamespace(id="t-raptor", task_type="raptor"),
    ]
    cancelled = []
    aborted = []
    monkeypatch.setattr(task_service.TaskService, "query", staticmethod(lambda **_k: tasks))
    monkeypatch.setattr(task_service, "REDIS_CONN", SimpleNamespace(set=lambda k, v: cancelled.append(k)))
    monkeypatch.setattr(task_service, "abort_doc_chunking_counter", lambda _d: aborted.append(_d))

    task_service.cancel_non_ingestion_tasks_of("doc-1")

    # Only the non-ingestion tasks get a cancel flag; the parse (chunk) row does not.
    assert cancelled == ["t-enrich-cancel", "t-raptor-cancel"]
    assert aborted == []  # never aborts the doc chunking counter


# ---- single-doc cancel endpoint (_run_sync) ----

def _patch_run_sync(monkeypatch, doc, tasks):
    from api.apps.restful_apis import document_api as da

    calls = {"cancel_all": [], "cancel_non_ingestion": [], "delete_indexes": [], "update": []}
    monkeypatch.setattr(da.DocumentService, "accessible", staticmethod(lambda _d, _u: True))
    monkeypatch.setattr(da.DocumentService, "get_tenant_id", staticmethod(lambda _d: "t1"))
    monkeypatch.setattr(da.DocumentService, "get_by_id", staticmethod(lambda _d: (True, doc)))
    monkeypatch.setattr(da.DocumentService, "update_by_id", staticmethod(lambda _id, info: calls["update"].append(info)))
    monkeypatch.setattr(da.TaskService, "query", staticmethod(lambda **_k: tasks))
    monkeypatch.setattr(da, "cancel_all_task_of", lambda d: calls["cancel_all"].append(d))
    monkeypatch.setattr(da, "cancel_non_ingestion_tasks_of", lambda d: calls["cancel_non_ingestion"].append(d))
    monkeypatch.setattr(da, "_delete_document_indexes_for_reparse", lambda *a: calls["delete_indexes"].append(a))
    return da, calls


def test_run_sync_cancel_of_enrichment_only_does_not_wipe_or_mark_cancel(monkeypatch):
    doc = SimpleNamespace(id="doc-1", run=TaskStatus.DONE.value, progress=1.0, progress_msg="done",
                          kb_id="kb-1", parser_config={})
    tasks = [
        SimpleNamespace(progress=1.0, task_type="chunk"),
        SimpleNamespace(progress=0.5, task_type="artifact_enrichment"),
    ]
    da, calls = _patch_run_sync(monkeypatch, doc, tasks)
    da._run_sync("u1", {"run": TaskStatus.CANCEL.value, "doc_ids": ["doc-1"], "delete": True})

    assert calls["cancel_non_ingestion"] == ["doc-1"]  # only enrichment cancelled
    assert calls["cancel_all"] == []                    # parse tasks untouched
    assert calls["delete_indexes"] == []                # chunks NOT wiped (even with delete=True)
    assert calls["update"] == []                        # no run=CANCEL / progress=0 stamp


def test_run_sync_cancel_of_running_parse_still_cancels(monkeypatch):
    doc = SimpleNamespace(id="doc-1", run=TaskStatus.RUNNING.value, progress=0.5, progress_msg="parsing",
                          kb_id="kb-1", parser_config={})
    tasks = [SimpleNamespace(progress=0.5, task_type="chunk")]
    da, calls = _patch_run_sync(monkeypatch, doc, tasks)
    da._run_sync("u1", {"run": TaskStatus.CANCEL.value, "doc_ids": ["doc-1"]})

    assert calls["cancel_all"] == ["doc-1"]             # real parse cancel unchanged
    assert calls["cancel_non_ingestion"] == []
    assert calls["update"] and calls["update"][0]["run"] == TaskStatus.CANCEL.value


# ---- bulk stop route + task cancel (AST pins; async / request context) ----

def _scoped_cancel_branch_has_continue(func):
    """True iff some if/elif body that calls cancel_non_ingestion_tasks_of also
    contains a `continue` (so it can't fall through to the wipe)."""
    import ast
    import inspect
    import textwrap

    tree = ast.parse(textwrap.dedent(inspect.getsource(func)))
    for node in ast.walk(tree):
        if not isinstance(node, ast.If):
            continue
        for branch in (node.body, node.orelse):
            calls_scoped = any(
                "cancel_non_ingestion_tasks_of" in ast.unparse(n)
                for n in ast.walk(ast.Module(body=list(branch), type_ignores=[]))
                if isinstance(n, ast.Call)
            )
            has_continue = any(isinstance(n, ast.Continue) for n in ast.walk(ast.Module(body=list(branch), type_ignores=[])))
            if calls_scoped and has_continue:
                return True
    return False


def test_bulk_stop_scoped_cancel_branch_short_circuits_before_wipe():
    """Slice 3a: the bulk-stop enrichment branch must scoped-cancel AND `continue`
    — otherwise it falls through to cancel_all_task_of + the chunk wipe."""
    from api.apps.restful_apis import document_api as da

    src = inspect.getsource(da.stop_parse_documents)
    assert "is_document_ingestion_task" in src and "cancel_non_ingestion_tasks_of" in src
    assert _scoped_cancel_branch_has_continue(da.stop_parse_documents), (
        "bulk-stop enrichment branch does not `continue` after scoped cancel — it would still wipe"
    )


def test_task_cancel_scopes_enrichment_on_a_settled_doc():
    """Slice 3a: /tasks/<id>/cancel of a settled (non-RUNNING) doc must
    scoped-cancel enrichment, not cancel_all_task_of (which aborts the counter)."""
    from api.apps.restful_apis import task_api

    src = inspect.getsource(task_api)
    assert "cancel_non_ingestion_tasks_of" in src, (
        "task_api._cancel_task still cancels ALL tasks (aborts the chunking counter) on a settled doc (slice 3a)"
    )


def _orphan_branch_full_cancels(func):
    """True iff some `if not doc` / `elif not doc` branch calls
    cancel_all_task_of — the pre-slice-3a full-cancel is preserved when the
    task's document row is already gone (no chunks to protect)."""
    import ast
    import textwrap

    tree = ast.parse(textwrap.dedent(inspect.getsource(func)))
    for node in ast.walk(tree):
        if not isinstance(node, ast.If):
            continue
        test = node.test
        is_not_doc = (
            isinstance(test, ast.UnaryOp)
            and isinstance(test.op, ast.Not)
            and isinstance(test.operand, ast.Name)
            and test.operand.id == "doc"
        )
        if not is_not_doc:
            continue
        body_mod = ast.Module(body=list(node.body), type_ignores=[])
        if any(
            isinstance(n, ast.Call) and "cancel_all_task_of" in ast.unparse(n)
            for n in ast.walk(body_mod)
        ):
            return True
    return False


def test_task_cancel_of_orphaned_task_preserves_full_cancel():
    """Slice 3a residual: when the task's document row is already gone
    (doc is None) there are no chunks to protect, so the sibling rows must still
    get the pre-3a full cancel — not the scoped enrichment-only cancel."""
    from api.apps.restful_apis import task_api

    assert _orphan_branch_full_cancels(task_api._cancel_task), (
        "task_api._cancel_task no longer full-cancels an orphaned (doc is None) task's "
        "siblings — the else branch scoped-cancels a doc that no longer exists (slice 3a residual)"
    )
