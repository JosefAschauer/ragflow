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
"""Slice 5b-1: `must_not: {"exists": <str|list>}` on the Qdrant conn. A list
excludes points that have ANY of the fields (each must be empty), so a §5 reader
can drop BOTH compile_kwd AND artifact_group_kind. A bare string stays the legacy
single-field path. Absent field = naturally empty = no-op (never an error)."""

from qdrant_client import models

from rag.utils.qdrant_conn import QdrantConnection


# ---- _matches_condition (pure classmethod; the in-memory matcher) ----

def _matches(payload, condition):
    return QdrantConnection._matches_condition("pt", payload, condition)


def test_single_string_exists_still_excludes():
    cond = {"must_not": {"exists": "compile_kwd"}}
    assert _matches({"content": "x"}, cond) is True          # field absent -> kept
    assert _matches({"compile_kwd": "wiki"}, cond) is False   # present -> excluded


def test_list_exists_excludes_if_any_field_present():
    cond = {"must_not": {"exists": ["compile_kwd", "artifact_group_kind"]}}
    assert _matches({"content": "x"}, cond) is True                       # neither -> kept
    assert _matches({"compile_kwd": "wiki"}, cond) is False               # first -> excluded
    assert _matches({"artifact_group_kind": "table"}, cond) is False      # second -> excluded
    assert _matches({"compile_kwd": "w", "artifact_group_kind": "t"}, cond) is False


def test_list_exists_keeps_a_child_that_has_only_the_group_id():
    # Members carry artifact_group_id but NOT artifact_group_kind (RFC §3): a child
    # must survive the reader exclusion.
    cond = {"must_not": {"exists": ["compile_kwd", "artifact_group_kind"]}}
    assert _matches({"artifact_group_id": "g1", "content": "child"}, cond) is True


def test_empty_and_none_count_as_absent():
    cond = {"must_not": {"exists": ["artifact_group_kind"]}}
    assert _matches({"artifact_group_kind": None}, cond) is True
    assert _matches({"artifact_group_kind": []}, cond) is True


# ---- _build_filter (store-side query) ----

def _bare_conn():
    return QdrantConnection.__new__(QdrantConnection)


def _count_is_empty(flt):
    return sum(1 for c in (flt.must or []) if isinstance(c, models.IsEmptyCondition))


def test_build_filter_list_exists_emits_one_is_empty_per_field():
    conn = _bare_conn()
    flt = conn._build_filter(
        {"doc_id": ["d1"], "must_not": {"exists": ["compile_kwd", "artifact_group_kind"]}},
        [],
        "ragflow_t_kb_vision",
    )
    assert _count_is_empty(flt) == 2


def test_build_filter_string_exists_emits_one_is_empty():
    conn = _bare_conn()
    flt = conn._build_filter(
        {"doc_id": ["d1"], "must_not": {"exists": "compile_kwd"}},
        [],
        "ragflow_t_kb_vision",
    )
    assert _count_is_empty(flt) == 1
