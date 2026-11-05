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
"""RC-65 (invariant 223): ``chunk_api.parse`` refuses a re-parse with the same guard as the parse and status routes
(``reparse_blocked``). Its atomic stamp refused only RUNNING, so a SCHEDULE document, or a FAIL/CANCEL one whose task
rows were still settling, had those rows deleted and its ingestion run orphaned."""

import ast
import warnings
from pathlib import Path
from types import SimpleNamespace

import pytest

from common.constants import TaskStatus

warnings.filterwarnings("ignore")

REPO = Path(__file__).resolve().parents[5]


@pytest.mark.parametrize(
    "run, has_rows, blocked",
    [
        (TaskStatus.RUNNING.value, False, True),
        (TaskStatus.RUNNING.value, True, True),
        (TaskStatus.SCHEDULE.value, False, True),
        (TaskStatus.FAIL.value, True, True),
        (TaskStatus.CANCEL.value, True, True),
        (TaskStatus.FAIL.value, False, False),
        (TaskStatus.CANCEL.value, False, False),
        (TaskStatus.DONE.value, True, False),
        (TaskStatus.UNSTART.value, False, False),
        (None, False, False),
    ],
)
def test_reparse_blocked_per_state(monkeypatch, run, has_rows, blocked):
    from api.apps.services import document_api_service

    rows = [SimpleNamespace(id="t1", doc_id="doc-1")] if has_rows else []
    monkeypatch.setattr(document_api_service.TaskService, "query", staticmethod(lambda **k: rows if k == {"doc_id": "doc-1"} else []))
    result = document_api_service.reparse_blocked(SimpleNamespace(id="doc-1", run=run))
    assert (result is not None) == blocked
    if blocked:
        assert result["code"] != 0 and result["message"].startswith("Document doc-1: ")  # names it within a batch


def _calls(func, name):
    return [n for n in ast.walk(func) if isinstance(n, ast.Call) and getattr(n.func, "attr", getattr(n.func, "id", None)) == name]


def test_chunk_api_parse_guard_precedes_step_a_and_every_write():
    tree = ast.parse((REPO / "api/apps/restful_apis/chunk_api.py").read_text())
    func = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "parse")
    parents = {child: parent for parent in ast.walk(func) for child in ast.iter_child_nodes(parent)}
    (guard,) = _calls(func, "reparse_blocked")
    assert ast.unparse(guard.args[0]) == "doc[0]"
    (step_a,) = _calls(func, "stop_additive_runs_for_reparse")
    writes = [
        n.lineno for name in ("filter_update", "_release_doc_counters", "_delete_document_indexes_for_reparse",
                              "delete_tasks_for_reparse", "run")
        for n in _calls(func, name)
    ]
    assert writes and guard.lineno < step_a.lineno < min(writes)
    # The refusal returns the guard's error and writes nothing.
    node = guard
    while not isinstance(node, ast.If):
        node = parents[node]
    assert isinstance(node.test, ast.NamedExpr) and node.test.value is guard
    assert [type(s) for s in node.body] == [ast.Return] and ast.unparse(node.body[0].value) == node.test.target.id
    # Same loop iteration as the stamp: a per-document check, not a one-off before the loop.
    loop = node
    while not isinstance(loop, ast.For):
        loop = parents[loop]
    assert any(n is step_a for n in ast.walk(loop))
