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
"""Rebase guards for multimodal grounding semantics."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[3]
DIALOG_SERVICE = REPO_ROOT / "api" / "db" / "services" / "dialog_service.py"
VISION_PIPELINE = REPO_ROOT / "api" / "db" / "services" / "vision_pipeline.py"
GROUNDING_PROMPT = REPO_ROOT / "rag" / "prompts" / "vision_multimodal_grounding.md"


def _function(tree: ast.Module, name: str) -> ast.FunctionDef | ast.AsyncFunctionDef:
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    raise AssertionError(f"function not found: {name}")


@pytest.mark.p2
def test_catalog_grounding_is_not_remapped_to_qa():
    source = DIALOG_SERVICE.read_text()

    assert (
        'grounding_mode = "qa" if multimodal_answer_mode == "ranked" else multimodal_answer_mode'
        in source
    )
    assert 'multimodal_answer_mode in ("catalog", "ranked")' not in source


@pytest.mark.p2
def test_crop_preferred_catalog_turns_build_locator_text():
    source = DIALOG_SERVICE.read_text()

    assert (
        'should_build_locator_text = multimodal_answer_mode != "catalog" or prefer_source_chunk_crops'
        in source
    )
    assert "_multimodal_locator_text_budget(" in source
    assert "locator_text_budget.token_limit" in source
    assert "locator_max_chars" not in source


@pytest.mark.p2
def test_multimodal_evidence_summary_has_no_default_truncation_cap():
    tree = ast.parse(VISION_PIPELINE.read_text(), filename=str(VISION_PIPELINE))
    helper = _function(tree, "_multimodal_evidence_summary")
    args = helper.args.args
    defaults = helper.args.defaults
    arg_defaults = dict(zip((arg.arg for arg in args[-len(defaults) :]), defaults))
    max_items_default = arg_defaults.get("max_items")

    assert isinstance(max_items_default, ast.Constant)
    assert max_items_default.value is None


@pytest.mark.p2
def test_grounding_prompt_has_explicit_catalog_breadth_contract():
    prompt = GROUNDING_PROMPT.read_text()

    assert "For `catalog` mode" in prompt
    assert "Do not stop after the first sufficient block" in prompt
    assert "Every `qa` or `catalog` block header MUST include an identifier state" in prompt
