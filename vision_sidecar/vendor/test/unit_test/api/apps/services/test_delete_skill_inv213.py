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
"""Invariant 213 (RC-12 data-loss slice), ``delete_skill``: the subtree delete stays first (a
retry converges), and every rewrite after it checks the store's answer instead of reporting
success over a stale tree."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from test.unit_test.api.apps.services.test_dataset_api_service import _load_dataset_api_service_module


class _Store:
    def __init__(self):
        tree = [{"skill_kwd": "root", "children_kwd": [{"skill_kwd": "leaf", "children_kwd": []}]}]
        self.rows = {
            "all": {"id": "all", "compile_kwd": "skill_all", "skill_with_weight": json.dumps(tree)},
            "root": {"id": "root", "compile_kwd": "skill", "skill_kwd": "root", "children_kwd": ["leaf"]},
            "leaf": {"id": "leaf", "compile_kwd": "skill", "skill_kwd": "leaf", "children_kwd": []},
        }
        self.refuse_ids = set()
        self.raise_insert_ids = set()
        self.parent_read_raises = False
        self.inserted = []

    @staticmethod
    def _match(row, condition):
        return all(row.get(k) in (v if isinstance(v, list) else [v]) for k, v in condition.items())

    def search(self, **kw):
        if self.parent_read_raises and kw["condition"].get("skill_kwd"):
            raise RuntimeError("search failed")
        return [r for r in self.rows.values() if self._match(r, kw["condition"])][: kw["limit"]]

    def get_fields(self, res, fields):
        return {r["id"]: {f: r.get(f) for f in fields if f in r} | {"id": r["id"]} for r in res}

    def delete(self, condition, index, kb_id):
        hit = [i for i, r in self.rows.items() if self._match(r, condition)]
        for i in hit:
            del self.rows[i]
        return len(hit)

    def insert(self, rows, index, kb_id):
        row_id = rows[0]["id"]
        if row_id in self.raise_insert_ids:
            raise RuntimeError("store down")
        if row_id in self.refuse_ids:
            return [f"{row_id}:missing_dense_vector"]
        self.inserted.append(row_id)
        self.rows[row_id] = dict(rows[0])
        return []


@pytest.fixture
def svc(monkeypatch):
    module = _load_dataset_api_service_module(monkeypatch)
    store = _Store()
    monkeypatch.setattr(module.settings, "docStoreConn", store, raising=False)
    monkeypatch.setattr(module.KnowledgebaseService, "accessible", lambda *_a: True, raising=False)
    monkeypatch.setattr(module.KnowledgebaseService, "get_by_id", lambda *_a: (True, SimpleNamespace(tenant_id="t1")), raising=False)
    monkeypatch.setattr(module, "_compiled_index_for_delete", lambda *_a: ("idx", None))  # invariant 318
    return module, store


def _delete(module, kwd="leaf"):
    return asyncio.run(module.delete_skill("kb1", "t1", kwd))


def test_d1_refused_skill_all_rewrite_is_a_failure(svc):
    module, store = svc
    store.refuse_ids = {"all"}
    assert _delete(module) == (False, "Failed to update skill tree.")


def test_d2_refused_parent_rewrite_fails_before_the_tree_rewrite(svc):
    module, store = svc
    store.refuse_ids = {"root"}
    assert _delete(module) == (False, "Failed to update parent skill.")
    assert "all" not in store.inserted


def test_d3_parent_rewrite_raising_is_a_failure(svc):
    module, store = svc
    store.raise_insert_ids = {"root"}
    assert _delete(module) == (False, "Failed to update parent skill.")
    assert "all" not in store.inserted


def test_d4_clean_delete_rewrites_parent_and_pruned_tree(svc):
    module, store = svc
    assert _delete(module) == (True, {"deleted": 1})
    assert store.inserted == ["root", "all"]
    assert store.rows["root"]["children_kwd"] == []
    assert json.loads(store.rows["all"]["skill_with_weight"]) == [{"skill_kwd": "root", "children_kwd": []}]


def test_d5_failed_parent_read_is_a_failure(svc):
    module, store = svc
    store.parent_read_raises = True
    assert _delete(module) == (False, "Failed to update parent skill.")
    assert "all" not in store.inserted


def test_d6_missing_parent_row_still_rewrites_the_tree(svc):
    module, store = svc
    del store.rows["root"]
    assert _delete(module) == (True, {"deleted": 1})
    assert store.inserted == ["all"]


def test_retry_after_a_refused_tree_rewrite_converges(svc):
    module, store = svc
    store.refuse_ids = {"all"}
    assert _delete(module)[0] is False
    store.refuse_ids = set()
    assert _delete(module) == (True, {"deleted": 0})
    assert json.loads(store.rows["all"]["skill_with_weight"]) == [{"skill_kwd": "root", "children_kwd": []}]
