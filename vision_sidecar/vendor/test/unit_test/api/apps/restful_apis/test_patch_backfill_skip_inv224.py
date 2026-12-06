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
"""RC-67 (invariant 224): a document PATCH that resets the document for a re-parse does not queue an enrichment
backfill. The document is still DONE when the trigger runs, so a run queued there escaped RC-59's step A (invariant
219) and enriched chunks the reset then wiped; the next parse enriches the new content."""

import ast
from pathlib import Path

REPO = Path(__file__).resolve().parents[5]


def _update_document():
    tree = ast.parse((REPO / "api/apps/restful_apis/document_api.py").read_text())
    func = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "update_document")
    parents = {child: parent for parent in ast.walk(func) for child in ast.iter_child_nodes(parent)}
    return func, parents


def _calls(func, name):
    return [n for n in ast.walk(func) if isinstance(n, ast.Call) and getattr(n.func, "attr", getattr(n.func, "id", None)) == name]


def test_backfill_trigger_runs_only_without_a_reset():
    func, parents = _update_document()
    (trigger,) = _calls(func, "trigger_enrichment_backfill_on_config_change")
    node = trigger
    while not isinstance(node, ast.If):
        node = parents[node]
    assert ast.unparse(node.test) == "not reparse_needed"
    assert node.orelse == []
    (assign,) = [n for n in ast.walk(func) if isinstance(n, ast.Assign) and any(getattr(t, "id", None) == "reparse_needed" for t in n.targets)]
    assert assign.lineno < trigger.lineno


def test_every_reset_in_the_patch_is_covered_by_reparse_needed():
    # The skip is safe only if each reset path is one reparse_needed predicts: the PATCH's own resets
    # (pipeline_id, template group / OCR override) and update_chunk_method's (method change or a pipeline to clear).
    func, _ = _update_document()
    (assign,) = [n for n in ast.walk(func) if isinstance(n, ast.Assign) and any(getattr(t, "id", None) == "reparse_needed" for t in n.targets)]
    assert isinstance(assign.value, ast.BoolOp) and isinstance(assign.value.op, ast.Or)  # any one term resets
    terms = {ast.unparse(v) for v in assign.value.values}
    assert terms == {
        "'pipeline_id' in req",
        "bool(chunk_method and (doc.parser_id.lower() != chunk_method.lower() or doc.pipeline_id))",
        "parser_config_template_group_changed",
        "parser_config_ocr_override_changed",
    }
    resets = _calls(func, "reset_document_for_reparse")
    assert len(resets) == 3 and len(_calls(func, "update_chunk_method")) == 1


def test_update_chunk_method_resets_exactly_on_the_chunk_method_term():
    # Term 2 above predicts update_chunk_method's resets: a method change, or a pipeline to clear.
    tree = ast.parse((REPO / "api/apps/services/document_api_service.py").read_text())
    func = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "update_chunk_method")
    resets = _calls(func, "reset_document_for_reparse")
    assert len(resets) == 2
    # RC-120 (invariant 232) computes the carried config first; the reset branch is the top-level If on the method.
    (branch,) = [n for n in func.body if isinstance(n, ast.If)
                 and ast.unparse(n.test) == "doc.parser_id.lower() != req['chunk_method'].lower()"]
    (flag,) = [n for n in func.body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == "resets"]
    assert ast.unparse(flag.value) == "doc.parser_id.lower() != req['chunk_method'].lower() or bool(doc.pipeline_id)"
    (elif_,) = branch.orelse
    assert isinstance(elif_, ast.If) and ast.unparse(elif_.test) == "doc.pipeline_id" and elif_.orelse == []
    assert any(n is resets[0] for n in ast.walk(ast.Module(body=branch.body, type_ignores=[])))
    assert any(n is resets[1] for n in ast.walk(ast.Module(body=elif_.body, type_ignores=[])))
