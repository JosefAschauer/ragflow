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
"""Pin invariant 202 (f): every deprecated route in api/apps/backward_compat.py delegates to a function that exists.

Upstream removed `dataset_api.delete_knowledge_graph` (ff685d313) while the deprecated DELETE knowledge_graph route
still called it, so the route raised AttributeError. Static (AST) check over every `<module>.<function>(` call, so a
future removal fails here, not in production."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
COMPAT = ROOT / "api" / "apps" / "backward_compat.py"
MODULE_DIRS = {"restful_apis": ROOT / "api" / "apps" / "restful_apis", "services": ROOT / "api" / "apps" / "services"}


def _imported_modules(tree):
    modules = {}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module in ("api.apps.restful_apis", "api.apps.services"):
            folder = MODULE_DIRS[node.module.rsplit(".", 1)[1]]
            for alias in node.names:
                modules[alias.asname or alias.name] = folder / f"{alias.name}.py"
    return modules


def _top_level_functions(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}


def test_every_delegation_target_exists():
    tree = ast.parse(COMPAT.read_text(encoding="utf-8"))
    modules = _imported_modules(tree)
    assert "dataset_api" in modules
    calls = {
        (node.func.value.id, node.func.attr)
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name) and node.func.value.id in modules
    }
    assert ("dataset_api_service", "delete_knowledge_graph") in calls  # the historical envelope (review r1 #2)
    missing = sorted(f"{m}.{f}" for m, f in calls if f not in _top_level_functions(modules[m]))
    assert not missing, f"deprecated routes call functions that no longer exist: {missing}"
