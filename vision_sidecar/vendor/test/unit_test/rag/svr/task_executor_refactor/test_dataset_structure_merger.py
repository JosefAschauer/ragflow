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
"""Invariant 230: W5 owns the dataset structure rows (design_RC12d_core.md §2 C1-C3, §4).

One pin per input shape: pair discovery (relation-only, dataset-only), rebuild or empty of every owned pair,
per-kind ownership including kind changes and invalidated templates, the published set, and the structure wipe
under the KB lease. Doc rows come from the real row constructor (real projection)."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from rag.svr.task_executor_refactor import dataset_structure_merger as dsm
from test.unit_test.rag.svr.task_executor_refactor.structure_merge_harness import (
    KB,
    FakeLease,
    FakeStore,
    Published,
    dataset_row,
    doc_row,
    final,
    reset_lease,
    run_merge,
    saved_kinds,
)

KG = "knowledge_graph"
MM = "mind_map"


def _kinds(rows):
    return {r.get("compilation_template_kind_kwd") for r in rows}


# ---- build: pairs, rebuild, empty -----------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_relation_only_pair_is_discovered_and_built():
    store = FakeStore([doc_row("founded", kind="relation", src="Alpha", tgt="Beta", description="Alpha founded Beta")])
    progress, published = await run_merge(store)
    assert final(progress)[0] == 1.0, final(progress)
    (row,) = store.dataset_rows()
    assert row["knowledge_graph_kwd"] == "relation" and row["structure_key_kwd"] == "alpha -> founded -> beta"
    assert published.pairs() == [("t1", "ck", KG)]


@pytest.mark.asyncio
async def test_a_dataset_only_pair_whose_sources_are_gone_is_emptied_and_unpublished():
    store = FakeStore([dataset_row("ds1", key="apple")])
    published = Published([{"template_id": "t1", "compile_kwd": "ck", "kind": KG}])
    progress, published = await run_merge(store, published=published)
    assert final(progress)[0] == 1.0
    assert store.dataset_rows() == [] and published.entries == []


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["invalidated", "tree"])
async def test_an_invalidated_or_tree_pair_is_emptied(case):
    compile_kwd = "tree" if case == "tree" else "ck"
    store = FakeStore([doc_row("apple", compile_kwd=compile_kwd), dataset_row("ds1", compile_kwd=compile_kwd, key="apple")])
    get_saved = saved_kinds({} if case == "invalidated" else {"t1": KG})
    progress, published = await run_merge(store, get_saved=get_saved)
    assert final(progress)[0] == 1.0
    assert store.dataset_rows() == [] and published.entries == []
    assert len(store.doc_rows()) == 1, "the doc rows are never touched"


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["no-name", "all-disabled"])
async def test_zero_output_with_sources_empties_the_pair(case):
    row = doc_row("apple")
    if case == "no-name":
        row.pop("name_kwd")
    store = FakeStore([row, dataset_row("ds1", key="apple")])
    progress, published = await run_merge(store, disabled={"d1"} if case == "all-disabled" else ())
    assert final(progress)[0] == 1.0
    assert store.dataset_rows() == [] and published.entries == []


@pytest.mark.asyncio
async def test_a_stale_dataset_row_is_removed_and_the_rebuilt_row_kept():
    store = FakeStore([doc_row("apple"), dataset_row("stale", key="zzz")])
    await run_merge(store)
    assert [r["structure_key_kwd"] for r in store.dataset_rows()] == ["apple"]


@pytest.mark.asyncio
async def test_a_relation_without_from_and_to_is_kept_with_its_description():
    store = FakeStore([doc_row("mentions", kind="relation", description="a loose link")])
    await run_merge(store)
    (row,) = store.dataset_rows()
    import json

    assert row["knowledge_graph_kwd"] == "relation"
    assert json.loads(row["content_with_weight"])["description"] == "a loose link"


@pytest.mark.asyncio
async def test_the_relation_description_is_kept():
    import json

    store = FakeStore(
        [
            doc_row("founded", kind="relation", src="Alpha", tgt="Beta", description="short"),
            doc_row("founded", kind="relation", src="Alpha", tgt="Beta", doc="d2", description="the longest description"),
        ]
    )
    await run_merge(store)
    (row,) = store.dataset_rows()
    assert json.loads(row["content_with_weight"])["description"] == "the longest description"
    assert row["doc_ids_kwd"] == ["d1", "d2"]


@pytest.mark.asyncio
async def test_disabled_document_rows_are_excluded():
    store = FakeStore([doc_row("apple", chunks=("c1",)), doc_row("apple", doc="d2", chunks=("c2",))])
    await run_merge(store, disabled={"d2"})
    (row,) = store.dataset_rows()
    assert row["source_chunk_ids"] == ["c1"] and row["doc_ids_kwd"] == ["d1"]


@pytest.mark.asyncio
async def test_the_replace_listing_sorts_on_the_unique_key_and_finds_a_legacy_row_without_it():
    legacy = dataset_row("legacy", key=None)
    store = FakeStore([doc_row("apple"), legacy])
    await run_merge(store)
    listings = [c for c in store.calls if c[0] == "search" and c[2] == ("structure_key_kwd",)]
    assert listings, "replace_rows lists the pair's scope sorted on structure_key_kwd"
    assert listings[0][1]["scope_kwd"] == ["dataset"] and listings[0][1]["compilation_template_ids"] == ["t1"]
    assert "legacy" not in store.rows


def test_the_unique_sort_lists_rows_past_a_page_boundary():
    import asyncio

    from rag.utils import doc_store_replace

    rows = [dataset_row(f"r{i:04d}", key=f"k{i:04d}") for i in range(doc_store_replace.REPLACE_LIST_PAGE + 3)]
    rows.append(dataset_row("legacy", key=None))
    store = FakeStore(rows)
    with patch.object(dsm.settings, "docStoreConn", store, create=True):
        ids = asyncio.run(doc_store_replace.list_row_ids(dsm._pair_scope(KB, "ck", "t1"), ("structure_key_kwd",), "idx", KB))
    assert ids == {r["id"] for r in rows}


@pytest.mark.asyncio
async def test_a_per_kind_task_keeps_other_kinds_and_other_scopes():
    store = FakeStore(
        [
            doc_row("apple"),
            doc_row("pear", template="t2", stamp=MM),
            dataset_row("mm", template="t2", stamp=MM, key="pear"),
        ]
    )
    progress, _ = await run_merge(store, task_type="structure_graph", get_saved=saved_kinds({"t1": KG, "t2": MM}))
    assert final(progress)[0] == 1.0
    assert "mm" in store.rows, "another kind's dataset rows stay"
    assert len(store.doc_rows()) == 2
    assert [r["structure_key_kwd"] for r in store.dataset_rows("t1")] == ["apple"]


@pytest.mark.parametrize(("tenant_embd_id", "expected"), [("te-1", "by-id"), (None, "by-name")])
def test_the_embedding_binds_tenant_embd_id_first_then_embd_id(tenant_embd_id, expected):
    from unittest.mock import MagicMock

    from test.unit_test.rag.svr.task_executor_refactor.structure_merge_harness import make_ctx

    kb = MagicMock(embd_id="e", tenant_embd_id=tenant_embd_id, tenant_id="tenant1")
    with (
        patch("api.db.services.knowledgebase_service.KnowledgebaseService.get_by_id", return_value=(True, kb)),
        patch("api.db.joint_services.tenant_model_service.get_model_config_by_id", return_value="by-id") as by_id,
        patch("api.db.joint_services.tenant_model_service.resolve_model_config", return_value="by-name") as by_name,
        patch("api.db.services.llm_service.LLMBundle", side_effect=lambda tenant, config, lang=None: config),
    ):
        assert dsm._resolve_embedding(make_ctx()) == expected
    if tenant_embd_id:
        assert by_id.call_args.args[2] == "te-1" and not by_name.called
    else:
        assert by_name.call_args.args[2] == "e"


# ---- ownership (C1.2) -------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("order", [("t1", "t2"), ("t2", "t1")])
async def test_a_valid_template_is_owned_by_its_current_kind_only(order):
    a, b = order
    store = FakeStore([doc_row("apple", template=a, stamp=KG), doc_row("pear", template=b, stamp=MM)])
    get_saved = saved_kinds({a: KG, b: MM})
    await run_merge(store, task_type="structure_mindmap", get_saved=get_saved)
    assert store.dataset_rows(a) == [] and len(store.dataset_rows(b)) == 1
    await run_merge(store, get_saved=get_saved)  # merge-all owns both, whatever the order
    assert len(store.dataset_rows(a)) == 1 and len(store.dataset_rows(b)) == 1


def _kind_changed_store():
    # Template t1 was k1 (mind_map) when its rows were written; it is now k2 (knowledge_graph).
    return FakeStore(
        [
            doc_row("apple", stamp=MM),
            doc_row("pear", stamp=MM),
            dataset_row("old-apple", stamp=MM, key="apple"),
            dataset_row("old-gone", stamp=MM, key="gone"),
        ]
    )


@pytest.mark.asyncio
async def test_kind_change_the_new_kind_task_rebuilds_the_whole_pair_stamped_new():
    store = _kind_changed_store()
    published = Published([{"template_id": "t1", "compile_kwd": "ck", "kind": MM}])
    progress, published = await run_merge(store, task_type="structure_graph", get_saved=saved_kinds({"t1": KG}), published=published)
    assert final(progress)[0] == 1.0
    assert _kinds(store.dataset_rows()) == {KG} and len(store.dataset_rows()) == 2
    assert published.pairs() == [("t1", "ck", KG)], "the k1 entry becomes k2 after the k2 build"


@pytest.mark.asyncio
async def test_kind_change_the_old_kind_task_leaves_the_pair_untouched():
    store = _kind_changed_store()
    before = {k: dict(v) for k, v in store.rows.items()}
    published = Published([{"template_id": "t1", "compile_kwd": "ck", "kind": MM}])
    progress, published = await run_merge(store, task_type="structure_mindmap", get_saved=saved_kinds({"t1": KG}), published=published)
    assert final(progress)[0] == 1.0
    assert store.rows == before and not store.ops("insert") and not store.ops("delete")
    assert published.pairs() == [("t1", "ck", MM)]


@pytest.mark.asyncio
async def test_kind_change_merge_all_leaves_only_new_kind_rows():
    store = _kind_changed_store()
    await run_merge(store, get_saved=saved_kinds({"t1": KG}))
    assert _kinds(store.dataset_rows()) == {KG}
    assert {r["structure_key_kwd"] for r in store.dataset_rows()} == {"apple", "pear"}


@pytest.mark.asyncio
async def test_an_invalidated_template_with_k1_rows_is_emptied_by_k1_and_left_by_k2():
    rows = [doc_row("apple", stamp=MM), dataset_row("ds", stamp=MM, key="apple")]
    published = Published([{"template_id": "t1", "compile_kwd": "ck", "kind": MM}])
    store = FakeStore(rows)
    _, published = await run_merge(store, task_type="structure_graph", get_saved=saved_kinds({}), published=published)
    assert "ds" in store.rows and published.pairs() == [("t1", "ck", MM)]
    _, published = await run_merge(store, task_type="structure_mindmap", get_saved=saved_kinds({}), published=published)
    assert store.dataset_rows() == [] and published.entries == []


@pytest.mark.asyncio
async def test_an_invalidated_template_with_no_stamped_row_is_emptied_only_by_merge_all():
    rows = [doc_row("apple", stamp=None), dataset_row("ds", stamp=None, key="apple", kind="relation")]
    store = FakeStore(rows)
    for task_type in ("structure_graph", "structure_mindmap", "timeline", "session_graph", "session_essence"):
        await run_merge(store, task_type=task_type, get_saved=saved_kinds({}))
        assert "ds" in store.rows, task_type
    await run_merge(store, get_saved=saved_kinds({}))
    assert store.dataset_rows() == []


@pytest.mark.asyncio
async def test_unstamped_rows_of_a_valid_template_follow_its_current_kind():
    store = FakeStore([doc_row("apple", stamp=None)])
    await run_merge(store, task_type="structure_mindmap", get_saved=saved_kinds({"t1": KG}))
    assert store.dataset_rows() == []
    await run_merge(store, task_type="structure_graph", get_saved=saved_kinds({"t1": KG}))
    assert _kinds(store.dataset_rows()) == {KG}


# ---- the published set (C3) ---------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_merge_all_replaces_the_set_with_exactly_its_non_empty_rebuilt_pairs():
    store = FakeStore([doc_row("apple"), doc_row("pear", template="t2", compile_kwd="ck2")])
    published = Published([{"template_id": "t9", "compile_kwd": "ck", "kind": KG}])  # absent from discovery
    _, published = await run_merge(store, get_saved=saved_kinds({"t1": KG}), published=published)  # t2 invalidated
    assert published.pairs() == [("t1", "ck", KG)]


@pytest.mark.asyncio
async def test_merge_all_with_no_pair_at_all_clears_the_set():
    published = Published([{"template_id": "t9", "compile_kwd": "ck", "kind": KG}])
    progress, published = await run_merge(FakeStore(), published=published)
    assert final(progress)[0] == 1.0 and published.entries == []


@pytest.mark.asyncio
async def test_a_per_kind_build_changes_only_the_entries_of_pairs_it_owns():
    store = FakeStore([doc_row("apple"), doc_row("pear", template="t2", stamp=MM)])
    published = Published(
        [
            {"template_id": "t2", "compile_kwd": "ck", "kind": MM},
            {"template_id": "t7", "compile_kwd": "ck", "kind": KG},  # not discovered, not owned: kept
        ]
    )
    _, published = await run_merge(store, task_type="structure_graph", get_saved=saved_kinds({"t1": KG, "t2": MM}), published=published)
    assert published.pairs() == [("t1", "ck", KG), ("t2", "ck", MM), ("t7", "ck", KG)]


@pytest.mark.asyncio
@pytest.mark.parametrize("task_type", ["structure_graph", "structure_mindmap"])
async def test_an_invalidated_pair_with_mixed_stored_kinds_is_emptied_by_either_kind(task_type):
    store = FakeStore([doc_row("apple", stamp=KG), dataset_row("ds", stamp=MM, key="apple")])
    published = Published([{"template_id": "t1", "compile_kwd": "ck", "kind": MM}])
    _, published = await run_merge(store, task_type=task_type, get_saved=saved_kinds({}), published=published)
    assert store.dataset_rows() == [] and published.entries == []


@pytest.mark.asyncio
async def test_the_published_set_is_written_only_under_the_lease():
    store = FakeStore([doc_row("apple")])
    events = []
    published = Published()
    original_set = published.set
    published.set = lambda kb_id, entries: events.append(("set", FakeLease.instances[0].renews)) or original_set(kb_id, entries)
    await run_merge(store, published=published)
    (lease,) = FakeLease.instances
    assert events and events[0][1] == lease.renews, "the last renew immediately precedes the published-set write"
    assert lease.released


# ---- the structure wipe under the KB lease (C2) -----------------------------------------------------------------


class _WipeWorld:
    def __init__(self, store, published, kb_task_id="task-old"):
        self.events = []
        self.store = store
        self.published = published
        self.kb = SimpleNamespace(id=KB, tenant_id="tenant1", structure_graph_task_id=kb_task_id, structure_task_id=kb_task_id)

    def run(self, index_type, *, acquire_ok=True, lose=None):
        from api.apps.services import dataset_api_service as das

        reset_lease(acquire_ok=acquire_ok, lose=lose, store=self.store)
        events = self.events
        original_renew = FakeLease.renew

        def _renew(lease):
            events.append("renew")
            return original_renew(lease)

        store = self.store
        original_delete = store.delete

        def _delete(cond, index, kb_id):
            events.append(("delete", tuple(cond.get("knowledge_graph_kwd") or ())))
            return original_delete(cond, index, kb_id)

        store.delete = _delete

        def _set(kb_id, entries):
            events.append("publish")
            self.published.set(kb_id, entries)

        task_field = f"{index_type}_task_id"
        with (
            patch.object(FakeLease, "renew", _renew),
            patch.object(dsm, "StructureLease", FakeLease),
            patch("rag.utils.redis_conn.REDIS_CONN.set", side_effect=lambda *a, **k: events.append("cancel") or True),
            patch.object(das.TaskService, "delete_by_id", side_effect=lambda tid: events.append(("task_delete", tid))),
            patch.object(das.KnowledgebaseService, "update_by_id", side_effect=lambda kid, d: events.append(("kb_reset", tuple(sorted(d))))),
            patch.object(das.KnowledgebaseService, "get_structure_published", side_effect=self.published.get),
            patch.object(das.KnowledgebaseService, "set_structure_published", side_effect=_set),
            patch.object(das.settings, "docStoreConn", store, create=True),
        ):
            return das._wipe_dataset_structure(
                self.kb, KB, index_type, getattr(self.kb, task_field, None), task_field, f"{index_type}_task_finish_at"
            )


def _wipe_store():
    return FakeStore(
        [
            dataset_row("kg", template="t1", stamp=KG, key="a"),
            dataset_row("mm", template="t2", stamp=MM, key="b"),
            {**dataset_row("meta", template="t1", stamp=KG), "knowledge_graph_kwd": "dataset_graph"},
        ]
    )


def _pub():
    return Published([{"template_id": "t1", "compile_kwd": "ck", "kind": KG}, {"template_id": "t2", "compile_kwd": "ck", "kind": MM}])


def test_a_wipe_refused_while_the_lease_is_held_changes_nothing():
    world = _WipeWorld(_wipe_store(), _pub())
    ok, msg = world.run("structure_graph", acquire_ok=False)
    assert ok is False and "cancel it first" in msg
    assert world.events == [], "no cancel, no task change, no delete, no published write"
    assert len(world.store.rows) == 3


def test_a_one_kind_wipe_takes_the_lease_first_renews_before_each_guarded_write_and_unpublishes_its_kind():
    world = _WipeWorld(_wipe_store(), _pub())
    ok, _ = world.run("structure_graph")
    assert ok is True
    assert world.events == [
        "cancel",
        "renew",
        ("delete", ("dataset_graph",)),
        "renew",
        ("delete", ("entity", "relation")),
        "renew",
        ("task_delete", "task-old"),
        "renew",
        ("kb_reset", ("structure_graph_task_finish_at", "structure_graph_task_id")),
        "renew",
        "publish",
    ]
    assert set(world.store.rows) == {"mm"}
    assert world.published.pairs() == [("t2", "ck", MM)]
    assert FakeLease.instances[0].released


def test_a_merge_all_wipe_clears_the_published_set():
    world = _WipeWorld(_wipe_store(), _pub())
    ok, _ = world.run("structure")
    assert ok is True and world.store.dataset_rows() == [] and world.published.entries == []


def test_a_lease_lost_between_the_two_deletes_stops_the_wipe():
    world = _WipeWorld(_wipe_store(), _pub())
    ok, msg = world.run("structure_graph", lose=lambda lease, store: lease.renews >= 2)
    assert ok is False and "Lost the dataset structure lease" in msg
    assert [e for e in world.events if isinstance(e, tuple)] == [("delete", ("dataset_graph",))]
    assert "publish" not in world.events and world.published.pairs() == _pub().pairs()


def test_a_lease_lost_before_the_task_delete_leaves_the_task_and_the_kb_fields():
    world = _WipeWorld(_wipe_store(), _pub())
    ok, _ = world.run("structure_graph", lose=lambda lease, store: lease.renews >= 3)
    assert ok is False
    kinds = [e[0] for e in world.events if isinstance(e, tuple)]
    assert kinds == ["delete", "delete"], "no task delete and no KB reset after the lease is lost"
    assert "publish" not in world.events


def test_delete_index_routes_a_structure_wipe_through_the_lease_and_a_pause_does_not():
    from api.apps.services import dataset_api_service as das

    seen = []
    kb = SimpleNamespace(id=KB, tenant_id="tenant1", structure_graph_task_id="t-1")
    with (
        patch.object(das.KnowledgebaseService, "accessible", return_value=True),
        patch.object(das.KnowledgebaseService, "get_by_id", return_value=(True, kb)),
        patch.object(das, "_wipe_dataset_structure", side_effect=lambda *a: seen.append(a) or (True, {})),
        patch("rag.utils.redis_conn.REDIS_CONN.set", return_value=True),
        patch.object(das.TaskService.model, "update"),
        patch.object(das.KnowledgebaseService, "update_by_id", return_value=1),
    ):
        assert das.delete_index(KB, "tenant1", "structure_graph", wipe=True) == (True, {})
        assert das.delete_index(KB, "tenant1", "structure_graph", wipe=False)[0] is True
    assert len(seen) == 1 and seen[0][2] == "structure_graph"
