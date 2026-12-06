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
"""RC-267 step 3: the vision collection name golden shared with the lab.

The golden (``rc267_vision_collection_name_golden.json``) is the contract; the lab vendors it and asserts its Go
side against the same rows. This file asserts what the fork can assert today:

* the golden is consistent with its own patterns (every row, both directions);
* the rows bound ``fork-today`` (the legacy name, generation 0) equal the fork's ``vision_index_name``.

Rows bound ``step4`` (generation >= 1, the fail-closed refusals) are only checked against the patterns until RC-267
step 4 gives ``vision_index_name`` a generation; step 6 then asserts them against the producer.
"""

import json
import re
from pathlib import Path

import pytest

from rag.utils.vision_rag import VISION_COLLECTION_SUFFIX, vision_index_name

_GOLDEN = json.loads((Path(__file__).resolve().parent / "rc267_vision_collection_name_golden.json").read_text(encoding="utf-8"))
_RULES = _GOLDEN["rules"]
_PER_KB = re.compile(_RULES["per_kb_pattern"])
_LEGACY = re.compile(_RULES["legacy_pattern"])
_GEN_MIN, _GEN_MAX = _RULES["generation_range"]
# The design's literal (rc267_vision_collection_fence_20261128.md, "Name format") and the INT column range (V6/N-B).
_DESIGN_PER_KB = "^ragflow_([0-9a-f]{32})_([0-9a-f]{32})(?:_g([1-9][0-9]*))?_vision$"
_DESIGN_LEGACY = "^ragflow_([0-9a-f]{32})_vision$"
_INT_MAX = 2147483647


def _parse(name):
    m = _PER_KB.fullmatch(name)
    if m:
        generation = int(m.group(3) or 0)
        if not _GEN_MIN <= generation <= _GEN_MAX:
            return {"kind": "reject"}
        return {"kind": "per_kb", "tenant_id": m.group(1), "kb_id": m.group(2), "generation": generation}
    m = _LEGACY.fullmatch(name)
    if m:
        return {"kind": "legacy", "tenant_id": m.group(1)}
    return {"kind": "reject"}


def _owns(tenant_id, kb_id, name):
    parsed = _parse(name)
    return parsed["kind"] == "per_kb" and parsed["tenant_id"] == tenant_id and parsed["kb_id"] == kb_id


def test_rules_equal_the_design():
    assert _RULES["per_kb_pattern"] == _DESIGN_PER_KB
    assert _RULES["legacy_pattern"] == _DESIGN_LEGACY
    assert _RULES["generation_range"] == [0, _INT_MAX]


def test_row_ids_are_unique():
    ids = [row["id"] for key in ("encode", "encode_refused", "parse", "owns") for row in _GOLDEN[key]]
    assert len(ids) == len(set(ids))


def test_encode_rows_parse_back_to_their_inputs():
    for row in _GOLDEN["encode"]:
        parsed = _parse(row["name"])
        if row["kb_id"] is None:
            assert parsed == {"kind": "legacy", "tenant_id": row["tenant_id"]}, row["id"]
        else:
            assert _GEN_MIN <= row["generation"] <= _GEN_MAX, row["id"]
            assert parsed == {
                "kind": "per_kb",
                "tenant_id": row["tenant_id"],
                "kb_id": row["kb_id"],
                "generation": row["generation"],
            }, row["id"]
        assert row["name"].endswith(VISION_COLLECTION_SUFFIX), row["id"]


def test_parse_rows_match_the_patterns():
    for row in _GOLDEN["parse"]:
        assert _parse(row["name"]) == row["result"], row["id"]


def test_accepted_names_keep_the_vision_suffix_last():
    for row in _GOLDEN["parse"]:
        if row["result"]["kind"] != "reject":
            assert row["name"].endswith(VISION_COLLECTION_SUFFIX), row["id"]
            if row["result"]["kind"] == "per_kb":
                assert _GEN_MIN <= row["result"]["generation"] <= _GEN_MAX, row["id"]


def test_ownership_rows_follow_the_rule():
    for row in _GOLDEN["owns"]:
        assert _owns(row["tenant_id"], row["kb_id"], row["name"]) is row["owns"], row["id"]


def test_refused_rows_are_outside_the_encodable_set():
    for row in _GOLDEN["encode_refused"]:
        gen = row["generation"]
        assert gen == "absent" or row["kb_id"] == "" or not _GEN_MIN <= gen <= _GEN_MAX, row["id"]


def test_every_encode_row_equals_vision_index_name():
    """RC-267 step 4: every row is bound to the producer (step 3 bound only E1/E2)."""
    assert {row["bound"] for row in _GOLDEN["encode"]} == {"fork-today", "step4"}
    for row in _GOLDEN["encode"]:
        if row["kb_id"] is None:
            assert vision_index_name(row["tenant_id"]) == row["name"], row["id"]
        else:
            assert vision_index_name(row["tenant_id"], row["kb_id"], generation=row["generation"]) == row["name"], row["id"]


def test_every_refused_row_raises():
    for row in _GOLDEN["encode_refused"]:
        kwargs = {} if row["generation"] == "absent" else {"generation": row["generation"]}
        with pytest.raises(ValueError):
            vision_index_name(row["tenant_id"], row["kb_id"], **kwargs)


def test_the_step4_decisions_closed_the_open_items():
    assert _RULES["open"] == [] and len(_RULES["decided"]) == 2
    ids = {row["id"] for row in _GOLDEN["encode_refused"]}
    assert {"R1-kb-without-generation", "R4-empty-kb-without-generation", "R5-empty-kb-with-generation"} <= ids
