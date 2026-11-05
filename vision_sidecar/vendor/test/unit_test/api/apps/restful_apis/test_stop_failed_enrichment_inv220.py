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

"""Invariant 220 (RC-62): "stop" never counts a failed (-1) additive row as in flight.

Both stop paths of ``document_api.py`` (the status route with ``run == CANCEL`` and the
stop-parsing route) decide with an ``enrichment_in_flight`` expression. The route module
needs the app to import, so the expressions are extracted from the source and evaluated.
"""

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

SOURCE = Path(__file__).resolve().parents[5] / "api" / "apps" / "restful_apis" / "document_api.py"


def _expressions():
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "enrichment_in_flight" for t in node.targets):
            found.append(compile(ast.Expression(node.value), str(SOURCE), "eval"))
    return found


def test_both_stop_paths_are_checked():
    assert len(_expressions()) == 2


@pytest.mark.parametrize(
    "rows, expected",
    [
        ([("artifact_enrichment", -1)], False),
        ([("artifact_enrichment", 1.0)], False),
        ([("artifact_enrichment", 0.0)], True),
        ([("artifact_enrichment", None)], True),
        ([("artifact_enrichment", 0.4)], True),
        ([("artifact_enrichment", -1), ("artifact_enrichment", 0.4)], True),
        ([("raptor", -1)], False),
        ([("raptor", 0.4)], True),
        ([("graphrag", 0.4)], True),
        ([("", 0.4)], False),
        ([("dataflow", 0.4)], False),
    ],
)
def test_failed_row_is_not_in_flight(rows, expected):
    # The real classifier, so the additive task kinds the routes see are the ones pinned.
    from api.db.services.task_service import is_document_ingestion_task

    tasks = [SimpleNamespace(task_type=task_type, progress=progress) for task_type, progress in rows]
    for code in _expressions():
        assert eval(code, {"is_document_ingestion_task": is_document_ingestion_task}, {"tasks": tasks}) is expected
