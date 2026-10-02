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

import json
from pathlib import Path

import pytest

from api.db.template_utils import is_canvas_template_payload, normalize_canvas_template_categories


@pytest.mark.p2
def test_normalize_canvas_template_categories_legacy_canvas_type():
    payload = {"id": 1, "canvas_type": "Recommended"}

    normalized = normalize_canvas_template_categories(payload)

    assert normalized["canvas_type"] == "Recommended"
    assert normalized["canvas_types"] == ["Recommended"]


@pytest.mark.p2
def test_normalize_canvas_template_categories_with_canvas_types_only():
    payload = {
        "id": 1,
        "canvas_types": ["Recommended", "Agent", "Agent", "  ", 1, None],
    }

    normalized = normalize_canvas_template_categories(payload)

    assert normalized["canvas_type"] == "Recommended"
    assert normalized["canvas_types"] == ["Recommended", "Agent"]


@pytest.mark.p2
def test_normalize_canvas_template_categories_merges_legacy_and_new_field():
    payload = {
        "id": 1,
        "canvas_type": "Marketing",
        "canvas_types": ["Recommended", "Marketing", "Agent"],
    }

    normalized = normalize_canvas_template_categories(payload)

    assert normalized["canvas_type"] == "Marketing"
    assert normalized["canvas_types"] == ["Marketing", "Recommended", "Agent"]


@pytest.mark.p2
def test_normalize_canvas_template_categories_no_valid_categories():
    payload = {"id": 1, "canvas_type": "   ", "canvas_types": [None, 3, "  "]}

    normalized = normalize_canvas_template_categories(payload)

    assert normalized["canvas_type"] is None
    assert normalized["canvas_types"] == []


@pytest.mark.p2
def test_agent_templates_have_unique_ids():
    repo_root = Path(__file__).resolve().parents[4]
    template_dir = repo_root / "agent" / "templates"
    seen: dict[int, str] = {}

    for template_path in sorted(template_dir.glob("*.json")):
        template = json.loads(template_path.read_text())
        if not is_canvas_template_payload(template):
            continue
        template_id = template.get("id")
        assert isinstance(template_id, int), f"{template_path.name} is missing an integer template id"
        assert template_id not in seen, (
            f"Template id collision: {template_id} is used by both {seen[template_id]} and {template_path.name}"
        )
        seen[template_id] = template_path.name


@pytest.mark.p2
def test_raw_pipeline_dsl_is_not_a_canvas_template():
    repo_root = Path(__file__).resolve().parents[4]
    compiler_dsl = json.loads((repo_root / "agent" / "templates" / "compiler.json").read_text())

    assert "components" in compiler_dsl
    assert not is_canvas_template_payload(compiler_dsl)
