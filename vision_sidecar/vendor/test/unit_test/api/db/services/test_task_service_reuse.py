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
import inspect
import re
import warnings

warnings.filterwarnings("ignore")


def test_executor_completion_has_an_atomic_stopped_state_guard():
    from api.db.services.task_service import TaskService

    guarded = TaskService._progress_update_condition(1.0, respect_stopped=True)
    query = TaskService.model.update(progress=1.0).where((TaskService.model.id == "task-1") & guarded)
    sql, params = query.sql()

    assert "progress" in sql
    assert "!=" in sql
    assert -1 in params

    assert TaskService._progress_update_condition(1.0, respect_stopped=False) is True


def test_queue_tasks_gates_task_reuse_on_vision(monkeypatch):
    """PINNING (2026-07-02): vision-enabled docs must NEVER reuse prior task
    rows in queue_tasks. reuse_prev_task_chunks trusts any prev row with
    progress==1.0 + matching digest WITHOUT checking the index, so after any
    doc-wide wipe a resume marks the doc DONE while the index only holds the
    re-executed window (observed live: DONE, chunk_num=685, 19 text points for
    pages 265-276 of a ~540-page book). Static pin (same style as the P14
    no-call contract): the reuse loop must be guarded by the vision gate."""
    from api.db.services import task_service

    src = inspect.getsource(task_service._queue_tasks)  # the body; queue_tasks wraps it (F-L-8)
    # The reuse call must exist (upstream optimization stays for text docs)...
    assert "reuse_prev_task_chunks(" in src
    # ...and must be reachable only behind the vision gate.
    gate_pos = src.find("is_vision_enabled_for_doc")
    reuse_pos = src.find("reuse_prev_task_chunks(")
    assert gate_pos != -1, "queue_tasks lost the vision reuse-gate (is_vision_enabled_for_doc check)"
    assert gate_pos < reuse_pos, "the vision gate must be evaluated before the reuse loop"
    assert re.search(r"if\s+not\s+vision_doc\s*:", src), "reuse loop must be guarded by `if not vision_doc:`"


def test_reuse_prev_task_chunks_trusts_rows_without_index_check():
    """Documents WHY the gate exists: reuse marks a task done purely from the
    prev row (progress==1.0 + digest), never consulting the index. If this
    changes upstream (an index-aware reuse), the gate can be reconsidered."""
    from api.db.services.task_service import reuse_prev_task_chunks

    task = {"from_page": 0, "to_page": 12, "digest": "d1"}
    prev = [{"from_page": 0, "to_page": 12, "digest": "d1", "progress": 1.0, "chunk_ids": "c1 c2 c3"}]
    reused = reuse_prev_task_chunks(task, prev, {})

    assert reused == 3
    assert task["progress"] == 1.0, "reuse marks the task done from the row alone — no index check"
    assert task["chunk_ids"] == "c1 c2 c3"


def test_a_kb_level_build_is_not_refused_because_one_document_is_disabled():
    """A KB-level task joins on `doc_ids[0]` — an arbitrary anchor picked only to
    reach a tenant. The build does not depend on that document, so the vision
    all-or-nothing rule (meant to stop a mid-document failure from bouncing the
    rest of THAT document's pages) must not apply to it.

    Observed live 2026-08-01: the History KB had 7 of 25 documents disabled
    (run=CANCEL) and one sat at index 0, so its visual_graph build could never
    start — reported to the operator as "Task could not be resolved (document
    gone?)". TCM only worked because its anchor happened to be healthy.
    """
    import ast
    import inspect
    import textwrap

    from api.db import KB_LEVEL_FAN_OUT_TASK_TYPES
    from api.db.services.task_service import TaskService

    assert "visual_graph" in KB_LEVEL_FAN_OUT_TASK_TYPES

    tree = ast.parse(textwrap.dedent(inspect.getsource(TaskService._receive_task)))  # get_task's receipt logic
    guards = [
        n.test for n in ast.walk(tree)
        if isinstance(n, ast.If) and "doc_run" in ast.unparse(n.test) and "TaskStatus" in ast.unparse(n.test)
    ]
    assert guards, "the failed/canceled-document skip is gone entirely"
    guard = ast.unparse(guards[0])
    assert "kb_level" in guard, (
        f"the skip still applies to KB-level tasks, so disabling one document blocks the whole build: {guard}"
    )
    assert guard.startswith("not kb_level"), f"KB-level tasks are not exempted first: {guard}"

    # ...and `kb_level` must actually be derived from the fan-out set, not from
    # something that happens to share the name.
    assigns = [
        n for n in ast.walk(tree)
        if isinstance(n, ast.Assign) and "kb_level" in ast.unparse(n.targets)
    ]
    assert assigns and "KB_LEVEL_FAN_OUT_TASK_TYPES" in ast.unparse(assigns[0].value), (
        "kb_level is not derived from KB_LEVEL_FAN_OUT_TASK_TYPES"
    )
    # `in`, not `not in`: inverting it exempts exactly the wrong half and the
    # assertions above stay green (codex review 2026-08-01).
    derivation = ast.unparse(assigns[0].value)
    membership = [n for n in ast.walk(assigns[0].value) if isinstance(n, ast.Compare)]
    assert membership and isinstance(membership[0].ops[0], ast.In), (
        f"kb_level uses the wrong membership test: {derivation}"
    )
    # RAPTOR is in the fan-out set but ALSO runs doc-scoped against a real
    # document (`queue_per_doc_raptor_task`). Only the executor's fake-document
    # branch passes `doc_ids`, so its presence — not the task type — is what
    # separates a KB-level receipt from a per-document one. Without this, a
    # doc-scoped RAPTOR task stops failing its own document (codex review
    # 2026-08-01).
    assert "doc_ids" in derivation, (
        f"kb_level does not require doc_ids, so doc-scoped RAPTOR is wrongly exempted: {derivation}"
    )
    # ...and required POSITIVELY. `not bool(doc_ids)` reverses both
    # classifications while still mentioning doc_ids (codex review 2026-08-01).
    assert "not bool(doc_ids)" not in derivation and "not doc_ids" not in derivation, (
        f"kb_level is inverted — per-document receipts would be treated as KB-level: {derivation}"
    )

    # ...and `task_type` must actually be selected, or `docs[0].get("task_type")`
    # is silently None, every task reads as not-KB-level, and the exemption is a
    # no-op that nothing above would catch.
    # (the select lives in `_task_view_rows`, shared by get_task and the read-only task_view)
    view_tree = ast.parse(textwrap.dedent(inspect.getsource(TaskService._task_view_rows)))
    selected = [
        n for n in ast.walk(view_tree)
        if isinstance(n, ast.Assign) and "fields" in ast.unparse(n.targets)
    ]
    assert selected and "task_type" in ast.unparse(selected[0].value), (
        "task_type is not among the selected fields, so kb_level can never be True"
    )


def test_an_abandoned_kb_level_task_does_not_fail_an_unrelated_document():
    """Retry exhaustion abandons the TASK, but for a KB-level task it must not
    write that failure onto `doc_ids[0]` — an arbitrary anchor chosen only to
    reach a tenant. Doing so flipped a deliberately-disabled document from CANCEL
    to FAIL and hung a chunking-abort marker on it (codex review 2026-08-01)."""
    import ast
    import inspect
    import textwrap

    from api.db.services.task_service import TaskService

    tree = ast.parse(textwrap.dedent(inspect.getsource(TaskService._receive_task)))  # get_task's receipt logic
    doc_writes = [
        n for n in ast.walk(tree)
        if isinstance(n, ast.Call)
        and "DocumentService.update_by_id" in ast.unparse(n)
        and "TaskStatus.FAIL" in ast.unparse(n)
    ]
    assert doc_writes, "the retry-exhaustion document write is gone entirely"

    guards = [
        ast.unparse(n.test) for n in ast.walk(tree)
        if isinstance(n, ast.If)
        and "DocumentService.update_by_id" in ast.unparse(n)
        and "TaskStatus.FAIL" in ast.unparse(n)
    ]
    assert any("not kb_level" in g for g in guards), (
        f"a KB-level task can still mark its anchor document failed: {guards}"
    )
    # abort_doc_chunking_counter targets the same anchor and must be guarded too.
    aborts = [
        n for n in ast.walk(tree)
        if isinstance(n, ast.If) and "abort_doc_chunking_counter" in ast.unparse(n)
    ]
    # `ast.walk` yields the outer retry-exhaustion `if` first, so check every
    # enclosing guard, not just the first one found.
    assert aborts and any("not kb_level" in ast.unparse(n.test) for n in aborts), (
        "the chunking-abort marker is still applied to a KB-level task's anchor"
    )


def test_an_abandoned_non_ingestion_task_does_not_fail_its_document():
    """Slice 3a: retry-exhaustion of a per-document NON-ingestion task
    (artifact_enrichment, per-doc raptor) must NOT FAIL-stamp / abort-counter the
    parsed document — its failure says nothing about the document. The
    retry-exhaustion doc-write must be guarded by is_document_ingestion_task, not
    only `not kb_level`."""
    import ast
    import inspect
    import textwrap

    from api.db.services.task_service import TaskService

    tree = ast.parse(textwrap.dedent(inspect.getsource(TaskService._receive_task)))  # get_task's receipt logic
    guards = [
        ast.unparse(n.test) for n in ast.walk(tree)
        if isinstance(n, ast.If)
        and "DocumentService.update_by_id" in ast.unparse(n)
        and "TaskStatus.FAIL" in ast.unparse(n)
    ]
    assert any("is_document_ingestion_task" in g for g in guards), (
        f"a failed non-ingestion (enrichment) task can still FAIL-stamp its document: {guards}"
    )
    aborts = [
        n for n in ast.walk(tree)
        if isinstance(n, ast.If) and "abort_doc_chunking_counter" in ast.unparse(n)
    ]
    assert aborts and any("is_document_ingestion_task" in ast.unparse(n.test) for n in aborts), (
        "the chunking-abort marker is still applied on a failed non-ingestion task"
    )


def test_update_progress_only_fail_stamps_the_document_for_ingestion_tasks():
    """Slice 3a: a task reporting progress=-1 must FAIL-stamp its DOCUMENT only
    when it is an ingestion (parse) task. After an enrichment-only cancel the doc
    stays run=DONE (not CANCEL), so the old `run != CANCEL` suppressor no longer
    fires — the FAIL-stamp must instead be gated on is_document_ingestion_task,
    or a failed/cancelled enrichment worker flips a DONE doc to FAIL."""
    import ast
    import inspect
    import textwrap

    from api.db.services.task_service import TaskService

    tree = ast.parse(textwrap.dedent(inspect.getsource(TaskService.update_progress)))
    fail_guards = [
        ast.unparse(n.test) for n in ast.walk(tree)
        if isinstance(n, ast.If)
        and "TaskStatus.FAIL" in ast.unparse(n)
        and "DocumentService.model.update" in ast.unparse(n)
    ]
    assert fail_guards, "the document FAIL-stamp on progress==-1 is gone entirely"
    assert all("is_document_ingestion_task" in g for g in fail_guards), (
        f"update_progress FAIL-stamps the document for a non-ingestion task: {fail_guards}"
    )


def test_the_jina_runtime_refuses_inference_when_its_device_is_unknown():
    """A fault that only annotates /health is passive: nothing polls this
    runtime's health and its compose service defines no healthcheck, so the
    process would keep answering from a model stranded on the CPU. Those vectors
    are compared by MaxSim against GPU-produced ones."""
    import ast
    import pathlib

    source = pathlib.Path("docker/jina_runtime/server.py").read_text()
    tree = ast.parse(source)

    gate = next(
        (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_ensure_serviceable"),
        None,
    )
    assert gate is not None, "there is no inference gate"
    assert "503" in ast.unparse(gate)
    # Assert the CONDITION, not that the name appears: inverting it to
    # `is None` left every token in place and the pin green (codex review
    # 2026-08-01).
    tests = [n.test for n in ast.walk(gate) if isinstance(n, ast.If)]
    assert tests, "the gate has no condition"
    condition = tests[0]
    assert isinstance(condition, ast.Compare) and isinstance(condition.ops[0], ast.IsNot), (
        f"the gate fires on the wrong condition: {ast.unparse(condition)}"
    )
    assert "RUNTIME_FAULT" in ast.unparse(condition.left)
    # Both operands, or `RUNTIME_FAULT is not RUNTIME_FAULT` passes and never
    # gates anything (codex review 2026-08-01).
    assert isinstance(condition.comparators[0], ast.Constant) and condition.comparators[0].value is None, (
        f"the gate does not compare against None: {ast.unparse(condition)}"
    )

    # EVERY inference endpoint must call it, not just some.
    endpoints = {"embed", "pooling", "score"}
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef) and node.name in endpoints:
            assert "_ensure_serviceable()" in ast.unparse(node), (
                f"/{node.name} still serves while the model's device is unknown"
            )
            endpoints.discard(node.name)
    assert not endpoints, f"endpoints not found to verify: {endpoints}"


def test_get_task_receives_through_the_pinned_logic_and_task_view_never_writes():
    """Invariant 160 backfill: get_task RECEIVES a task (progress / retry / message writes) — a read-only
    caller must use task_view. get_task must still run the receipt logic the tests above pin
    (_receive_task), and task_view must contain no write at all (a dry-run once flipped a DONE document
    to running by calling get_task)."""
    import ast
    import inspect
    import textwrap

    from api.db.services.task_service import TaskService

    get_task_src = inspect.getsource(TaskService.get_task)
    assert "cls._task_view_rows(task_id, doc_ids)" in get_task_src and "cls._receive_task(docs, doc_ids)" in get_task_src
    for fn in (TaskService.task_view, TaskService._task_view_rows):
        tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
        writes = [ast.unparse(n) for n in ast.walk(tree)
                  if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                  and n.func.attr in ("update", "update_by_id", "execute", "insert", "delete", "save")]
        assert not writes, f"{fn.__name__} writes: {writes}"
