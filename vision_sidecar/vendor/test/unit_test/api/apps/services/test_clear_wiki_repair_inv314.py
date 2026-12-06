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
"""Invariant 314 (RC-462): ``clear_wiki`` deletes nothing when a marker repair fails.

``clear_wiki`` strips ``compile_kwd`` from source chunks that the old doc_id-wide upsert stamped as
``wiki_doc_page_source``, then deletes every wiki bucket by ``compile_kwd``. A backend reports a failed ``update`` as
``False``; such a row still carries the marker, and the bucket delete would delete the source chunk. Real
``clear_wiki`` and ``thread_pool_exec``; a stateful store; assertions on which rows survive.

Cells: K1 the last update fails; K2 the first update fails (all are attempted); K3 every update succeeds (control);
K4 no damaged row (control); K5 an update raises (kept); K6 the scan raises (kept); K7 every update fails; K8 a failure
past the scan's first 1000-row page; K9 an empty store (control).
"""

import asyncio
import copy
import logging

import pytest

from api.apps.services import dataset_api_service as svc
from api.db.services.file_commit_service import FileCommitService

KB = "kb1"
INDEX = "ragflow_t1"
ABORT = "Failed to repair legacy Wiki state before clearing"
MARKER = "wiki_doc_page_source"


class RepairStore:
    def __init__(self, rows, update_fails=(), update_raises=(), search_raises=False):
        self.rows = copy.deepcopy(rows)
        self.update_fails = set(update_fails)
        self.update_raises = set(update_raises)
        self.search_raises = search_raises
        self.updates = []
        self.deletes = []

    def search(self, fields, highlight, condition, match_exprs, order_by, offset, limit, index_names, kb_ids):
        if self.search_raises:
            raise RuntimeError("store down")
        kinds = condition.get("compile_kwd") or []
        ids = [rid for rid, row in self.rows.items() if row.get("compile_kwd") in kinds]
        return ids[offset : offset + limit]

    def get_fields(self, res, fields):
        return {rid: {f: self.rows[rid].get(f) for f in fields if f in self.rows[rid]} for rid in res}

    def update(self, condition, new_value, index_name, kb_id):
        rid = condition["id"]
        self.updates.append(rid)
        if rid in self.update_raises:
            raise RuntimeError("update raised")
        if rid in self.update_fails:
            return False
        self.rows[rid].pop(new_value["remove"], None)
        return True

    def delete(self, condition, index_name, kb_id):
        kind = condition["compile_kwd"]
        self.deletes.append(kind)
        gone = [rid for rid, row in self.rows.items() if row.get("compile_kwd") == kind]
        for rid in gone:
            del self.rows[rid]
        return len(gone)


def _damaged(text):
    return {"compile_kwd": MARKER, "content_with_weight": text}


TRACKING = {"compile_kwd": MARKER}
PAGE = {"compile_kwd": "wiki_page"}


@pytest.fixture
def run(monkeypatch):
    history = []

    def _run(store):
        monkeypatch.setattr(svc.settings, "docStoreConn", store)
        monkeypatch.setattr(svc.KnowledgebaseService, "accessible", lambda *_a, **_k: True)
        monkeypatch.setattr(svc.KnowledgebaseService, "get_by_id", lambda *_a, **_k: (True, type("Kb", (), {"tenant_id": "t1"})()))
        monkeypatch.setattr(svc, "_compiled_index_for_delete", lambda *_a, **_k: (INDEX, None))  # invariant 318
        monkeypatch.setattr(FileCommitService, "delete_all_page_history", lambda kb_id: history.append(kb_id) or 3)
        return asyncio.run(svc.clear_wiki(KB, "t1"))

    _run.history = history
    return _run


def test_k1_inv314_last_update_false_deletes_nothing(run):
    store = RepairStore({"a": _damaged("alpha"), "b": _damaged("beta"), "t": TRACKING, "p": PAGE}, update_fails={"b"})
    assert run(store) == (False, ABORT)
    assert store.rows["a"] == {"content_with_weight": "alpha"}
    assert store.rows["b"] == _damaged("beta")
    assert store.rows["t"] == TRACKING and store.rows["p"] == PAGE
    assert store.deletes == []
    assert run.history == []


def test_k2_inv314_first_update_false_still_attempts_the_rest(run, caplog):
    caplog.set_level(logging.WARNING)
    store = RepairStore({"a": _damaged("alpha"), "b": _damaged("beta"), "c": _damaged("gamma"), "t": TRACKING}, update_fails={"a"})
    assert run(store) == (False, ABORT)
    assert store.updates == ["a", "b", "c"]
    assert store.rows["a"] == _damaged("alpha")
    assert store.rows["b"] == {"content_with_weight": "beta"}
    assert store.rows["c"] == {"content_with_weight": "gamma"}
    assert store.rows["t"] == TRACKING
    assert store.deletes == []
    assert run.history == []
    text = caplog.text
    assert "repaired 2 source chunk(s)" in text
    assert "1 mislabeled source chunk(s) not repaired" in text


def test_k3_inv314_all_repaired_clears_every_kind(run):
    rows = {
        "a": _damaged("alpha"),
        "b": _damaged("beta"),
        "t": TRACKING,
        "p": PAGE,
        "r": {"compile_kwd": "wiki_refine_failure"},
    }
    store = RepairStore(rows)
    ok, result = run(store)
    assert ok is True
    assert store.rows == {"a": {"content_with_weight": "alpha"}, "b": {"content_with_weight": "beta"}}
    assert store.deletes == list(svc._WIKI_COMPILE_KWDS)
    assert result["deleted"][MARKER] == 1
    assert result["deleted"]["file_commit_history"] == 3
    assert run.history == [KB]


def test_k4_inv314_no_damaged_row_clears_without_updates(run):
    store = RepairStore({"t": TRACKING})
    ok, _ = run(store)
    assert ok is True
    assert store.updates == []
    assert store.rows == {}
    assert run.history == [KB]


def test_k5_inv314_update_raising_still_aborts(run):
    store = RepairStore({"a": _damaged("alpha"), "t": TRACKING}, update_raises={"a"})
    assert run(store) == (False, ABORT)
    assert store.deletes == []
    assert store.rows["a"] == _damaged("alpha")
    assert run.history == []


def test_k6_inv314_scan_raising_still_aborts(run):
    store = RepairStore({"a": _damaged("alpha"), "t": TRACKING}, search_raises=True)
    assert run(store) == (False, ABORT)
    assert store.updates == []
    assert store.deletes == []
    assert run.history == []


def test_k7_inv314_every_update_false_deletes_nothing(run, caplog):
    caplog.set_level(logging.WARNING)
    rows = {"a": _damaged("alpha"), "b": _damaged("beta"), "t": TRACKING}
    store = RepairStore(rows, update_fails={"a", "b"})
    assert run(store) == (False, ABORT)
    assert store.rows == rows
    assert store.deletes == []
    assert run.history == []
    assert "2 mislabeled source chunk(s) not repaired" in caplog.text
    assert "clear_wiki: repaired " not in caplog.text


def test_k8_inv314_a_failure_past_the_first_scan_page_deletes_nothing(run):
    rows = {f"d{i}": _damaged(f"text {i}") for i in range(1001)}
    rows["t"] = TRACKING
    store = RepairStore(rows, update_fails={"d1000"})
    assert run(store) == (False, ABORT)
    assert len(store.updates) == 1001
    assert all(store.rows[f"d{i}"] == {"content_with_weight": f"text {i}"} for i in range(1000))
    assert store.rows["d1000"] == _damaged("text 1000")
    assert store.deletes == []
    assert run.history == []


def test_k9_inv314_an_empty_store_clears_every_kind(run):
    store = RepairStore({})
    ok, _ = run(store)
    assert ok is True
    assert store.updates == []
    assert store.deletes == list(svc._WIKI_COMPILE_KWDS)
    assert run.history == [KB]
