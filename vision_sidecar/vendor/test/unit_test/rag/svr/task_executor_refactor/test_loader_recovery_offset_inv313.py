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
"""Invariant 313 (RC-461): the chunk loader runs its mislabel recovery only for a document with no clean rows.

``TaskHandler._load_chunks_for_doc`` (plan
``docs/develop/audits/aftermath_cleanup_20261204/plan_rc460_rc461_skill_clustering_and_loader_recovery.md``):

- an empty first page runs the recovery scan, which repairs and yields the mislabeled source rows, page by page
  (R3, R4, R7);
- an empty later page ends the stream: a document whose clean row count is an exact multiple of the batch size runs
  no recovery scan (R1, R5), and a raising caller is not failed by one (R6); other sizes never did (R2)."""

import asyncio

import pytest

from common import settings
from rag.svr.task_executor_refactor import task_handler as th

MARKER = "wiki_doc_page_source"


async def _direct(fn, *args, **kwargs):
    return fn(*args, **kwargs)


class RecoveryStore:
    """One document: ``clean`` source rows, plus ``mislabeled`` source rows that carry the old upsert's marker.

    The primary query (it carries ``must_not``) sees only the clean rows; the recovery query sees every available
    row. Both page by ``offset``/``limit``."""

    def __init__(self, clean, mislabeled=0, recovery_raises=False):
        self.recovery_raises = recovery_raises
        self.clean = [(f"c{i}", {"doc_id": "d0", "content_with_weight": f"clean {i}"}) for i in range(clean)]
        self.mislabeled = [(f"m{i}", {"doc_id": "d0", "content_with_weight": f"mislabeled {i}", "compile_kwd": MARKER, "available_int": 1}) for i in range(mislabeled)]
        self.queries = []
        self.updates = []

    def index_exist(self, index_name, kb_id):
        return True

    index_exist_strict = index_exist  # invariant 318: the probe under raise_errors

    def search(self, select_fields, highlight_fields, condition, match_expressions, order_by, offset, limit, index_names, kb_ids):
        kind = "primary" if "must_not" in condition else "recovery"
        self.queries.append((kind, offset))
        if kind == "recovery" and self.recovery_raises:
            raise RuntimeError("recovery query: store down")
        rows = self.clean if kind == "primary" else self.clean + self.mislabeled
        return dict(rows[offset : offset + limit])

    def get_fields(self, res, fields):
        return res

    def update(self, condition, new_value, index_name, kb_id):
        self.updates.append((condition["id"], new_value))


def _load(store, monkeypatch, batch_size, raise_errors=False):
    monkeypatch.setattr(settings, "docStoreConn", store, raising=False)
    monkeypatch.setattr(th, "thread_pool_exec", _direct)

    async def _collect():
        loader = th.TaskHandler._load_chunks_for_doc("t1", "kb1", "d0", batch_size=batch_size, raise_errors=raise_errors)
        return [b async for b in loader]

    batches = asyncio.run(asyncio.wait_for(_collect(), 10))
    return [r["id"] for b in batches for r in b]


@pytest.mark.parametrize("clean, batch_size", [(128, 64), (64, 64), (1, 1)], ids=["two-pages", "one-page", "batch-of-one"])
def test_r1_inv313_an_exact_multiple_runs_no_recovery_scan(clean, batch_size, monkeypatch):
    store = RecoveryStore(clean)
    ids = _load(store, monkeypatch, batch_size)
    assert ids == [f"c{i}" for i in range(clean)]
    assert store.queries == [("primary", o) for o in range(0, clean + 1, batch_size)], "an empty later page ends the stream"
    assert store.updates == []


def test_r2_inv313_a_short_last_page_ends_the_stream(monkeypatch):
    store = RecoveryStore(100)
    ids = _load(store, monkeypatch, 64)
    assert ids == [f"c{i}" for i in range(100)]
    assert store.queries == [("primary", 0), ("primary", 64)]


def test_r3_inv313_a_document_with_only_mislabeled_rows_is_recovered(monkeypatch):
    store = RecoveryStore(0, mislabeled=3)
    ids = _load(store, monkeypatch, 64)
    assert ids == ["m0", "m1", "m2"]
    assert store.queries == [("primary", 0), ("recovery", 0)]
    assert store.updates == [(f"m{i}", {"remove": "compile_kwd"}) for i in range(3)]


def test_r4_inv313_an_empty_document_runs_one_recovery_scan_and_yields_nothing(monkeypatch):
    store = RecoveryStore(0)
    assert _load(store, monkeypatch, 64) == []
    assert store.queries == [("primary", 0), ("recovery", 0)]
    assert store.updates == []


def test_r5_inv313_mislabeled_rows_beside_an_exact_multiple_are_left_to_clear_wiki(monkeypatch):
    # Before the fix these two rows were recovered only because 64 is a multiple of the batch size; at 65 clean rows
    # they never were. The loader leaves them alone. clear_wiki's KB-wide repair is the fallback (since invariant 314
    # it deletes nothing when an update reports failure); the decision rests on no such row existing in this
    # deployment (plan, U2 decision).
    store = RecoveryStore(64, mislabeled=2)
    ids = _load(store, monkeypatch, 64)
    assert ids == [f"c{i}" for i in range(64)]
    assert store.queries == [("primary", 0), ("primary", 64)]
    assert store.updates == []


def test_r6_inv313_a_raising_caller_finishes_an_exact_multiple_without_a_recovery_query(monkeypatch):
    # The skill caller passes raise_errors=True. Before the fix, a store error on the needless recovery query at the
    # empty last page failed a document whose chunks had all been loaded.
    store = RecoveryStore(64, recovery_raises=True)
    ids = _load(store, monkeypatch, 64, raise_errors=True)
    assert ids == [f"c{i}" for i in range(64)]
    assert store.queries == [("primary", 0), ("primary", 64)]


def test_r7_inv313_the_kept_recovery_pages_past_one_thousand_rows(monkeypatch):
    # The first-page recovery is kept unchanged, paging included (diff review, sol): 1001 stamped rows need two pages.
    store = RecoveryStore(0, mislabeled=1001)
    ids = _load(store, monkeypatch, 64)
    assert ids == [f"m{i}" for i in range(1001)]
    assert store.queries == [("primary", 0), ("recovery", 0), ("recovery", 1000)]
    assert len(store.updates) == 1001
