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
"""RC-267 U2 (invariant 291): the fork's producer, parser and ownership test against every golden row.

The golden (``rc267_vision_collection_name_golden.json``) is the contract; ``test_rc267_vision_collection_name_golden``
checks the golden against its own patterns. This file binds the real ``rag.utils.vision_rag`` functions to it."""

import json
from pathlib import Path

import pytest

from rag.utils import vision_rag
from rag.utils.vision_rag import owned_by, parse_vision_collection_name, vision_index_name

_GOLDEN = json.loads((Path(__file__).resolve().parent / "rc267_vision_collection_name_golden.json").read_text(encoding="utf-8"))
_T = "0123456789abcdef0123456789abcdef"
_KB = "fedcba9876543210fedcba9876543210"


@pytest.mark.parametrize("row", _GOLDEN["encode"], ids=lambda r: r["id"])
def test_encode_rows(row):
    if row["kb_id"] is None:
        assert vision_index_name(row["tenant_id"]) == row["name"]
    else:
        assert vision_index_name(row["tenant_id"], row["kb_id"], generation=row["generation"]) == row["name"]


@pytest.mark.parametrize("row", _GOLDEN["encode_refused"], ids=lambda r: r["id"])
def test_encode_refused_rows(row):
    kwargs = {} if row["generation"] == "absent" else {"generation": row["generation"]}
    with pytest.raises(ValueError):
        vision_index_name(row["tenant_id"], row["kb_id"], **kwargs)


@pytest.mark.parametrize("row", _GOLDEN["parse"], ids=lambda r: r["id"])
def test_parse_rows(row):
    assert parse_vision_collection_name(row["name"]) == row["result"]


@pytest.mark.parametrize("row", _GOLDEN["owns"], ids=lambda r: r["id"])
def test_owns_rows(row):
    assert owned_by(row["name"], row["tenant_id"], row["kb_id"]) is row["owns"]


@pytest.mark.parametrize("bad", [True, False, 1.0, "1"])
def test_generation_must_be_a_plain_int(bad):
    with pytest.raises(ValueError):
        vision_index_name(_T, _KB, generation=bad)


def test_generation_is_keyword_only():
    with pytest.raises(TypeError):
        vision_index_name(_T, _KB, 1)


def test_empty_kb_id_with_a_generation_is_refused():
    with pytest.raises(ValueError):
        vision_index_name(_T, "", generation=0)
    with pytest.raises(ValueError):
        vision_index_name(_T, "", generation=3)


def test_encoder_does_not_check_the_id_shape():
    # Decision (step 4 plan): the encoder stays byte-equal to today's name for any id; the parser is the strict side.
    assert vision_index_name("t", "kb", generation=0) == "ragflow_t_kb_vision"
    assert vision_index_name("t", "kb", generation=2) == "ragflow_t_kb_g2_vision"
    assert parse_vision_collection_name("ragflow_t_kb_g2_vision") == {"kind": "reject"}


def test_every_generation_round_trips():
    for generation in (0, 1, 9, 10, 99, 100, 123456, vision_rag.VISION_GENERATION_MAX):
        name = vision_index_name(_T, _KB, generation=generation)
        assert parse_vision_collection_name(name) == {"kind": "per_kb", "tenant_id": _T, "kb_id": _KB, "generation": generation}
        assert owned_by(name, _T, _KB)


def test_non_string_name_is_a_reject():
    assert parse_vision_collection_name(None) == {"kind": "reject"}
    assert owned_by(None, _T, _KB) is False
