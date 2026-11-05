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

"""Invariants 172 (B) and 230: every document-store call in the structure merger fails loudly, and every
dataset-row write happens under the KB structure lease.

A failed store call raises (exception, a non-empty ``insert`` error list, ``False`` from ``refresh``). The task
then ends with ``progress(-1, ...)``, a refused insert deletes no stale row, and the published set is unchanged. A
lease that is held elsewhere, or lost, stops the build before its next guarded write; the task still settles -1.
Uses an in-memory fake store and the real ``thread_pool_exec`` and ``replace_rows``.
"""

import threading

import pytest

from rag.svr.task_executor_refactor import dataset_structure_merger as dsm
from test.unit_test.rag.svr.task_executor_refactor.structure_merge_harness import (
    FakeLease,
    FakeStore,
    Published,
    dataset_row,
    doc_row,
    final,
    run_merge,
    saved_kinds,
)

OLD = Published([{"template_id": "t9", "compile_kwd": "ck", "kind": "knowledge_graph"}])


def _old():
    return Published(OLD.entries)


def _assert_failed(progress):
    assert final(progress)[0] == -1, final(progress)


@pytest.mark.asyncio
async def test_clean_merge_builds_publishes_and_releases_the_lease():
    store = FakeStore([doc_row("apple")])
    progress, published = await run_merge(store)
    assert final(progress)[0] == 1.0, final(progress)
    (row,) = store.dataset_rows()
    assert row["structure_key_kwd"] == "apple" and row["compilation_template_kind_kwd"] == "knowledge_graph"
    assert published.pairs() == [("t1", "ck", "knowledge_graph")]
    (lease,) = FakeLease.instances
    assert lease.owner == "task1" and lease.released


@pytest.mark.asyncio
async def test_insert_error_list_fails_deletes_no_stale_row_and_publishes_nothing():
    stale = dataset_row("stale", key="zzz")
    store = FakeStore([doc_row("apple"), stale])
    store.refuse_insert = lambda rows: rows[0].get("scope_kwd") == "dataset"
    progress, published = await run_merge(store, published=_old())
    _assert_failed(progress)
    assert "stale" in store.rows, "an insert refusal must delete nothing stale (invariant 228)"
    assert published.writes == []


@pytest.mark.asyncio
async def test_stale_delete_failure_fails():
    store = FakeStore([doc_row("apple"), dataset_row("stale", key="zzz")])
    store.fail["delete"] = lambda cond: True
    progress, published = await run_merge(store, published=_old())
    _assert_failed(progress)
    assert published.writes == []


@pytest.mark.asyncio
async def test_source_scan_exception_fails_without_any_write():
    store = FakeStore([doc_row("apple")])
    store.fail["search"] = lambda cond: cond.get("scope_kwd") == ["doc"]
    progress, published = await run_merge(store, published=_old())
    _assert_failed(progress)
    assert not store.ops("insert") and not store.ops("delete") and published.writes == []


@pytest.mark.asyncio
async def test_pair_discovery_exception_ends_minus_one_not_no_rows():
    store = FakeStore([doc_row("apple")])
    store.fail["search"] = lambda cond: cond == {"knowledge_graph_kwd": ["entity", "relation"]}
    progress, published = await run_merge(store, published=_old())
    _assert_failed(progress)
    assert "No structure pairs" not in final(progress)[1]
    assert not store.ops("insert") and not store.ops("delete") and published.writes == []


@pytest.mark.asyncio
async def test_embedding_bind_failure_ends_minus_one_before_the_lease():
    store = FakeStore([doc_row("apple")])
    progress, _ = await run_merge(store, kb_found=False)
    _assert_failed(progress)
    assert FakeLease.instances == [] and not store.calls


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["false", "raise"])
async def test_refresh_failure_fails_and_publishes_nothing(mode):
    store = FakeStore([doc_row("apple")])
    if mode == "false":
        store.refresh_result = False
    else:
        store.fail["refresh"] = lambda _i: True
    progress, published = await run_merge(store, published=_old())
    _assert_failed(progress)
    assert published.writes == []


@pytest.mark.asyncio
async def test_one_failed_pair_does_not_stop_the_others_and_publishes_nothing():
    store = FakeStore([doc_row("apple"), doc_row("pear", template="t2", compile_kwd="ck2")])
    store.refuse_insert = lambda rows: rows[0].get("compile_kwd") == "ck" and rows[0].get("scope_kwd") == "dataset"
    progress, published = await run_merge(store, get_saved=saved_kinds({"t1": "knowledge_graph", "t2": "knowledge_graph"}), published=_old())
    _assert_failed(progress)
    assert "failed: ck/t1" in final(progress)[1]
    assert [r["compile_kwd"] for r in store.dataset_rows()] == ["ck2"]
    assert published.writes == [], "a failed build leaves the published set unchanged"


@pytest.mark.asyncio
async def test_template_lookup_exception_fails_the_build_with_nothing_built_or_emptied():
    store = FakeStore([doc_row("apple"), doc_row("pear", template="t2", compile_kwd="ck2"), dataset_row("old", template="t2", compile_kwd="ck2", key="old")])

    def _get_saved(template_id, tenant_id):
        if template_id == "t1":
            raise RuntimeError("template store down")
        return None  # t2 is invalidated: it would be emptied

    progress, published = await run_merge(store, get_saved=_get_saved, published=_old())
    _assert_failed(progress)
    assert "template lookup failed" in final(progress)[1]
    assert not store.ops("insert") and not store.ops("delete") and "old" in store.rows
    assert published.writes == []


@pytest.mark.asyncio
async def test_cancel_after_a_failed_pair_ends_minus_one():
    calls = {"n": 0}

    def _canceled(_task_id):
        calls["n"] += 1
        return calls["n"] >= 2

    store = FakeStore([doc_row("apple"), doc_row("pear", template="t2", compile_kwd="ck2")])
    store.refuse_insert = lambda rows: rows[0].get("compile_kwd") == "ck" and rows[0].get("scope_kwd") == "dataset"
    progress, published = await run_merge(
        store, get_saved=saved_kinds({"t1": "knowledge_graph", "t2": "knowledge_graph"}), cancel=_canceled, published=_old()
    )
    _assert_failed(progress)
    assert "Cancelled" in final(progress)[1] and "failed:" in final(progress)[1]
    assert published.writes == []


@pytest.mark.asyncio
async def test_clean_cancel_publishes_nothing():
    store = FakeStore([doc_row("apple")])
    progress, published = await run_merge(store, cancel=lambda _t: True, published=_old())
    assert final(progress) == (1.0, "Cancelled after 0/1 dataset graph(s).")
    assert published.writes == [] and not store.ops("insert")


@pytest.mark.asyncio
async def test_a_cancel_during_the_last_pair_or_the_refresh_publishes_nothing():
    # Codex review r1 #1: the pair-boundary check alone missed a cancel that arrives after the last pair started.
    store = FakeStore([doc_row("apple")])
    progress, published = await run_merge(store, cancel=lambda _t: bool(store.ops("insert")), published=_old())
    assert store.dataset_rows(), "the pair itself was written"
    assert final(progress) == (1.0, "Cancelled after 1/1 dataset graph(s).")
    assert published.writes == []


@pytest.mark.asyncio
async def test_a_cancelled_merge_all_with_no_pair_does_not_clear_the_published_set():
    progress, published = await run_merge(FakeStore(), cancel=lambda _t: True, published=_old())
    assert published.writes == []


# ---- the KB structure lease (invariant 230) -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_held_lease_ends_the_task_minus_one_with_no_store_call():
    store = FakeStore([doc_row("apple")])
    progress, published = await run_merge(store, lease={"acquire_ok": False}, published=_old())
    _assert_failed(progress)
    assert "holds the lease" in final(progress)[1]
    assert not store.calls and published.writes == []


def _lose_when(predicate):
    return {"lose": lambda lease, store: predicate(store)}


@pytest.mark.asyncio
async def test_lease_lost_during_the_replace_listing_inserts_nothing():
    # The replace listing is the search sorted on structure_key_kwd; the next renew is the check before the insert.
    store = FakeStore([doc_row("apple"), dataset_row("stale", key="zzz")])
    lease = _lose_when(lambda s: any(c[0] == "search" and c[2] == ("structure_key_kwd",) for c in s.calls))
    progress, published = await run_merge(store, lease=lease, published=_old())
    _assert_failed(progress)
    assert "lost the dataset structure lease" in final(progress)[1]
    assert not store.ops("insert") and not store.ops("delete") and published.writes == []


@pytest.mark.asyncio
async def test_lease_lost_after_the_insert_deletes_no_stale_row():
    store = FakeStore([doc_row("apple"), dataset_row("stale", key="zzz")])
    lease = _lose_when(lambda s: bool(s.ops("insert")))
    progress, published = await run_merge(store, lease=lease, published=_old())
    _assert_failed(progress)
    assert store.ops("insert") and not store.ops("delete") and "stale" in store.rows
    assert published.writes == []


@pytest.mark.asyncio
async def test_lease_lost_on_an_empty_replacement_deletes_nothing():
    # t1 is invalidated: its pair is emptied with replace_rows(scope, []), whose only write is the stale delete.
    store = FakeStore([doc_row("apple"), dataset_row("stale", key="zzz")])
    lease = _lose_when(lambda s: any(c[0] == "search" and c[2] == ("structure_key_kwd",) for c in s.calls))
    progress, published = await run_merge(store, get_saved=saved_kinds({}), lease=lease, published=_old())
    _assert_failed(progress)
    assert not store.ops("delete") and "stale" in store.rows
    assert published.writes == []


@pytest.mark.asyncio
async def test_lease_lost_before_publication_writes_no_published_set_and_still_settles():
    store = FakeStore([doc_row("apple")])
    lease = _lose_when(lambda s: bool(s.ops("refresh")))
    progress, published = await run_merge(store, lease=lease, published=_old())
    _assert_failed(progress)
    assert store.dataset_rows(), "the rows were written under the lease"
    assert published.writes == [], "no published-set write after the lease is lost"
    assert FakeLease.instances[0].released


@pytest.mark.asyncio
async def test_acquire_every_renew_and_release_run_on_one_thread():
    # The real lock keeps its token thread-locally (valkey Lock, thread_local=True): a renew from another thread
    # raises "Cannot extend an unlocked lock".
    store = FakeStore([doc_row("apple"), doc_row("a", kind="relation", src="apple", tgt="pear")])
    progress, _ = await run_merge(store)
    assert final(progress)[0] == 1.0
    (lease,) = FakeLease.instances
    assert lease.renews >= 4
    assert set(lease.threads) == {threading.get_ident()}


def test_the_lease_key_and_value_shape():
    assert dsm.structure_dataset_lock_key("kbX") == "structure_dataset:kbX"
    lease = dsm.StructureLease("kbX", "task7", blocking_timeout=0)
    assert lease._lock.lock_key == "structure_dataset:kbX"
    assert lease._lock.lock_value.startswith("task7:") and len(lease._lock.lock_value) > len("task7:")
    assert lease._lock.blocking_timeout == 0
