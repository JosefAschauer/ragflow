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
"""Invariant 228 (RC-12 (b)) C7 and C5a (clear_wiki).

C7: a per-chunk write touches only that document's chunks. ``_chunk_write_refusal`` refuses a missing row, a row of
another document and a compiled row; ``switch_chunks`` checks every id before its first ``update``; ``update_chunk``
uses the same refusal. C5a: ``_WIKI_COMPILE_KWDS`` (the kinds ``clear_wiki`` deletes) includes the refine-failure
markers.

``chunk_api.py`` and ``dataset_api_service.py`` cannot be imported alone (route decorators, settings), so the
function is extracted from the AST and exec'd, and the orders and constants are checked on the AST."""

import ast
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[5]
_CHUNK_TREE = ast.parse((REPO / "api/apps/restful_apis/chunk_api.py").read_text())


def _func(tree, name):
    return next(n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name)


def _load_refusal():
    namespace: dict = {}
    exec(compile(ast.Module(body=[_func(_CHUNK_TREE, "_chunk_write_refusal")], type_ignores=[]), "chunk_api", "exec"),
         namespace)
    return namespace["_chunk_write_refusal"]


_refusal = _load_refusal()


@pytest.mark.parametrize(
    "chunk, expected",
    [
        (None, "not found"),
        ({"id": "c1", "doc_id": "other-doc"}, "not a chunk of this document"),
        ({"id": "c1", "document_id": "other-doc"}, "not a chunk of this document"),
        ({"id": "kg1", "knowledge_graph_kwd": "entity"}, "not a chunk of this document"),  # GraphRAG: no doc_id
        ({"id": "s1", "doc_id": "doc-1", "compile_kwd": "skill"}, "not a chunk"),
        ({"id": "r1", "doc_id": "doc-1", "compile_kwd": "raptor_graph"}, "not a chunk"),
        ({"id": "c1", "doc_id": "doc-1"}, ""),
        ({"id": "c1", "document_id": "doc-1"}, ""),
    ],
    ids=["missing", "foreign-doc", "foreign-document-id", "graphrag-row", "skill-row", "raptor-graph-row",
         "own-chunk", "own-chunk-document-id"],
)
def test_c7_chunk_write_refusal(chunk, expected):
    assert _refusal(chunk, "doc-1") == expected


def _calls(node, name):
    return [n for n in ast.walk(node) if isinstance(n, ast.Call) and getattr(n.func, "attr", getattr(n.func, "id", None)) == name]


def test_c7_switch_chunks_validates_every_id_before_the_first_update():
    switch = _func(_func(_CHUNK_TREE, "switch_chunks"), "_switch_sync")
    loops = [n for n in ast.walk(switch) if isinstance(n, ast.For) and ast.unparse(n.iter) == "req['chunk_ids']"]
    refusal_loops = [loop for loop in loops if _calls(loop, "_chunk_write_refusal")]
    update_loops = [loop for loop in loops if _calls(loop, "update")]
    assert len(refusal_loops) == 1 and len(update_loops) == 1
    (check,), (write,) = refusal_loops, update_loops
    assert check is not write
    # Every update in the function follows the whole validation loop.
    updates = _calls(switch, "update")
    assert updates and check.end_lineno < min(u.lineno for u in updates)
    # The refusal returns before any write, and reads the row with the adapter-neutral get.
    assert any(isinstance(n, ast.Return) for n in ast.walk(check))
    (call,) = _calls(check, "_chunk_write_refusal")
    assert isinstance(call.args[0], ast.Call) and getattr(call.args[0].func, "attr", None) == "get"
    assert ast.unparse(call.args[1]) == "document_id"


def test_c7_update_chunk_uses_the_refusal():
    update_chunk = _func(_CHUNK_TREE, "update_chunk")
    (call,) = _calls(update_chunk, "_chunk_write_refusal")
    assert ast.unparse(call.args[1]) == "document_id"
    writes = _calls(update_chunk, "update")
    assert not writes or call.lineno < min(w.lineno for w in writes)


def test_c5a_clear_wiki_kinds_include_the_refine_failure_marker():
    tree = ast.parse((REPO / "api/apps/services/dataset_api_service.py").read_text())
    (assign,) = [n for n in tree.body if isinstance(n, ast.Assign) and any(getattr(t, "id", None) == "_WIKI_COMPILE_KWDS" for t in n.targets)]
    kinds = ast.literal_eval(assign.value)
    assert "wiki_refine_failure" in kinds
    clear = _func(tree, "clear_wiki")
    assert any(isinstance(n, ast.For) and ast.unparse(n.iter) == "_WIKI_COMPILE_KWDS" for n in ast.walk(clear))
