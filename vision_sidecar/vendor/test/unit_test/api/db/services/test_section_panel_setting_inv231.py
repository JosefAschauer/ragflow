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
"""Invariant 231 slice S-E (plan §4.7, RFC §10): the per-dialog ``vision_section_panel_max_pages`` setting ships its
default (3), its validation (an integer >= 1, else the default) and its resolver, with no production reader.

``chat_api.py`` cannot be imported alone (route decorators, Redis at import), so, like
``test_chat_llm_setting_put_inv214.py``, the default and the PUT merge are extracted from its AST."""

from __future__ import annotations

import ast
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from rag.utils.vision_rag import VISION_SECTION_PANEL_MAX_PAGES_DEFAULT, vision_section_panel_max_pages

_KEY = "vision_section_panel_max_pages"
_SRC = Path(__file__).resolve().parents[5] / "api" / "apps" / "restful_apis" / "chat_api.py"
_NAMES = {"_VISION_MODEL_PAIRS", "_merge_put_llm_setting", "_DEFAULT_LLM_SETTING", "_apply_llm_setting_defaults"}


def _namespace():
    ns = {"deepcopy": deepcopy, "LLMType": SimpleNamespace(VISION_RERANK="vision_rerank", IMAGE2TEXT="image2text")}
    nodes = [
        node for node in ast.parse(_SRC.read_text()).body
        if (isinstance(node, ast.FunctionDef) and node.name in _NAMES)
        or (isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id in _NAMES for t in node.targets))
    ]
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(_SRC), "exec"), ns)
    assert not _NAMES - set(ns), f"not found in chat_api.py: {_NAMES - set(ns)}"
    return ns


NS = _namespace()


def test_default_is_three_in_the_chat_defaults_and_the_resolver():
    assert NS["_DEFAULT_LLM_SETTING"][_KEY] == 3
    assert VISION_SECTION_PANEL_MAX_PAGES_DEFAULT == 3
    req = {"llm_setting": {}}
    NS["_apply_llm_setting_defaults"](req)
    assert req["llm_setting"][_KEY] == 3


@pytest.mark.parametrize("setting", [None, {}, {_KEY: None}])
def test_resolver_missing_or_null_is_the_default(setting):
    assert vision_section_panel_max_pages(setting) == 3


@pytest.mark.parametrize("value", [0, -1, "x", "", True, False, 2.5, float("inf"), float("nan"), "0", "-2", [], {},
                                   "5_0", " 5 ", "٥", "2.0"])
def test_resolver_rejects_values_that_are_not_an_integer_of_at_least_one(value):
    assert vision_section_panel_max_pages({_KEY: value}) == 3


@pytest.mark.parametrize("value, expected", [(5, 5), (1, 1), ("5", 5), (4.0, 4), (40, 40)])
def test_resolver_returns_a_valid_value_unclamped(value, expected):
    assert vision_section_panel_max_pages({_KEY: value}) == expected


def test_put_merge_keeps_a_stored_value_and_null_restores_the_default():
    # RC-37 (invariant 214): a web save that does not declare the key keeps it; a submitted null removes it, and the
    # next read fills the default again.
    kept = NS["_merge_put_llm_setting"]({_KEY: 5, "temperature": 0.1}, {"temperature": 0.3})
    assert kept[_KEY] == 5 and vision_section_panel_max_pages(kept) == 5
    removed = NS["_merge_put_llm_setting"]({_KEY: 5}, {_KEY: None})
    assert _KEY not in removed and vision_section_panel_max_pages(removed) == 3
    req = {"llm_setting": removed}
    NS["_apply_llm_setting_defaults"](req)
    assert req["llm_setting"][_KEY] == 3


def test_no_production_module_reads_the_setting():
    # Until U-S ships (RFC §7), only the resolver's own module and chat_api's default literal mention the key.
    root = Path(__file__).resolve().parents[5]
    hits = []
    for top in ("api", "rag"):
        for path in (root / top).rglob("*.py"):
            rel = path.relative_to(root).as_posix()
            if rel == "rag/utils/vision_rag.py":
                continue
            default_literal_allowed = rel == "api/apps/restful_apis/chat_api.py"
            for line in path.read_text(errors="replace").splitlines():
                if _KEY in line and not (default_literal_allowed and line.strip() == f'"{_KEY}": 3,'):
                    hits.append(f"{rel}: {line.strip()}")
    assert hits == []
