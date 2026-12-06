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
"""RC-267 U11 (invariant 291; V1, R3, R4): the settle gate is the only DONE writer.

The route modules register on a blueprint global (``manager``) and are not importable on their own, so the wiring is
checked on their AST: ``/documents/ingest`` refuses every ``run`` but RUNNING and CANCEL before it touches a document,
and the canvas and agent reruns write only the three keys they change, never the whole row they read (R5, the upload
refresh, is pinned by behaviour in ``test_reparse_stops_additive_inv219.py``)."""

import ast
from pathlib import Path

import pytest

from common.constants import TaskStatus

_ROOT = Path(__file__).resolve().parents[4]


def _function(path, name):
    tree = ast.parse((_ROOT / path).read_text(encoding="utf-8"))
    # Module level only: route bodies define nested helpers of the same name.
    (fn,) = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name]
    return fn


def test_ingest_refuses_any_other_run_value_before_the_document_loop():
    fn = _function("api/apps/restful_apis/document_api.py", "_run_sync")
    guard = next(s for s in fn.body if isinstance(s, ast.If) and "req.get('run')" in ast.unparse(s.test))
    assert ast.unparse(guard.test) == "str(req.get('run')) not in (TaskStatus.RUNNING.value, TaskStatus.CANCEL.value)"
    assert "RetCode.ARGUMENT_ERROR" in ast.unparse(guard.body[0])
    first_loop = next(s for s in fn.body if isinstance(s, ast.For))
    assert guard.lineno < first_loop.lineno
    assert (TaskStatus.RUNNING.value, TaskStatus.CANCEL.value) == ("1", "2")


@pytest.mark.parametrize("path, name", [("api/apps/canvas_app.py", "rerun"), ("api/apps/restful_apis/agent_api.py", "rerun_agent")])
def test_reruns_write_only_the_keys_they_change(path, name):
    fn = _function(path, name)
    writes = [n for n in ast.walk(fn) if isinstance(n, ast.Call) and ast.unparse(n.func) == "DocumentService.update_by_id"]
    assert len(writes) == 1
    payload = writes[0].args[1]
    assert isinstance(payload, ast.Dict)
    assert sorted(k.value for k in payload.keys) == ["chunk_num", "progress_msg", "token_num"]
