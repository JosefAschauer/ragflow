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
"""Invariant 318, C3-F5 unit U4: the executor's store probes are strict.

Plan: ``docs/develop/audits/aftermath_cleanup_20261204/plan_c3f5_guarded_deletes.md`` (Decisions 5-7, Closure R2-4,
Amendment R2-4a and its pin-cell table). A failed existence probe, and the swallows this unit removed, must fail the
task before the state it would otherwise save: the wiki mode and map commit, the enrichment GC and stamp, the
structure publish. A genuinely absent index still reads as "nothing there". The store doubles raise on ``index_exist``
wherever the site must use ``index_exist_strict``, so a swap back fails the cell.

The F59 cells that run through the skill generator's shapes (zero leaves, one failed document) are in
``test_skill_raptor_abort_inv308.py`` next to the shapes they reuse."""

import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from common import settings
from rag.advanced_rag.knowlege_compile import wiki_incremental as wi
from rag.svr.task_executor_refactor import artifact_enrichment as ae
from rag.svr.task_executor_refactor import dataset_wiki_generator as dwg
from rag.svr.task_executor_refactor import task_handler as th
from test.unit_test.rag.svr.task_executor_refactor.structure_merge_harness import FakeStore as MergeStore, Published, doc_row, final, run_merge

KB = "kb1"


async def _passthrough(fn, *args, **kwargs):
    return fn(*args, **kwargs)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for mod in (dwg, wi, ae):
        monkeypatch.setattr(mod, "thread_pool_exec", _passthrough)
    monkeypatch.setattr(dwg.search, "index_name", lambda _t: "idx")


def _use(monkeypatch, store):
    monkeypatch.setattr(settings, "docStoreConn", store, raising=False)
    return store


class WikiStore:
    """A doc store for the wiki helpers. ``probe`` is True, False or "raise". ``rows`` is the one search page every
    search returns; ``fail`` maps an operation to a predicate over its first argument."""

    def __init__(self, probe=True, rows=None, fail=None, delete_count=None, refuse_update=None):
        self.probe = probe
        self.rows = rows or {}
        self.fail = fail or {}
        self.delete_count = delete_count
        self.refuse_update = refuse_update  # predicate(cond) -> return False, as Qdrant's update does on a failure
        self.calls = []

    def index_exist(self, *_a):
        raise AssertionError("invariant 318: this site probes with index_exist_strict")

    def index_exist_strict(self, index, kb_id):
        self.calls.append(("probe", index))
        if self.probe == "raise":
            raise RuntimeError("probe: store down")
        return self.probe

    def _maybe_fail(self, op, arg):
        rule = self.fail.get(op)
        if rule and rule(arg):
            raise RuntimeError(f"{op}: store down")

    def search(self, fields, _hl, cond, _m, _order, offset, limit, index, kbs):
        self.calls.append(("search", cond, offset))
        self._maybe_fail("search", cond)
        return {} if offset else dict(self.rows)

    def get_fields(self, res, fields):
        return {rid: dict(row) for rid, row in res.items()}

    def delete(self, cond, index, kb_id):
        self.calls.append(("delete", cond))
        self._maybe_fail("delete", cond)
        if self.delete_count is not None and "id" in cond:
            return self.delete_count
        return len(cond.get("id", [])) or 1

    def update(self, cond, new_value, index, kb_id):
        self.calls.append(("update", cond, new_value))
        self._maybe_fail("update", cond)
        return not (self.refuse_update and self.refuse_update(cond))

    def ops(self, name):
        return [c for c in self.calls if c[0] == name]


# ---- F54 _wiki_delete_deleted_doc_state, with S3/S4/S5 and the shrink ----

DERIVED = {
    "r_orphan": {"source_doc_ids": ["dX"], "compile_kwd": "wiki_page", "slug_kwd": "s1", "page_type_kwd": "concept"},
    "r_shared": {"source_doc_ids": ["dX", "dKeep"], "compile_kwd": "wiki_page", "slug_kwd": "s2"},
}


@pytest.fixture
def history(monkeypatch):
    deleted = []
    fcs = SimpleNamespace(delete_page_history=lambda kb, page_type, slug: deleted.append(slug))
    monkeypatch.setitem(sys.modules, "api.db.services.file_commit_service", SimpleNamespace(FileCommitService=fcs))
    return deleted


async def _f54(store):
    await dwg._wiki_delete_deleted_doc_state("t1", KB, {"dX"})


@pytest.mark.asyncio
async def test_f54_clean_cleanup_deletes_drops_and_shrinks(monkeypatch, history):
    store = _use(monkeypatch, WikiStore(rows=DERIVED))
    await _f54(store)
    assert [c[1] for c in store.ops("delete")] == [{"compile_kwd": ["wiki_doc_page_source"], "doc_id": ["dX"]}, {"id": ["r_orphan"]}]
    assert store.ops("update") == [("update", {"id": "r_shared"}, {"source_doc_ids": ["dKeep"]})]
    assert history == ["s1"]


@pytest.mark.asyncio
async def test_f54_probe_raises_before_any_delete(monkeypatch, history):
    store = _use(monkeypatch, WikiStore(probe="raise", rows=DERIVED))
    with pytest.raises(RuntimeError, match="probe"):
        await _f54(store)
    assert store.calls == [("probe", "idx")]


@pytest.mark.asyncio
async def test_f54_absent_index_is_nothing_to_clean(monkeypatch, history):
    store = _use(monkeypatch, WikiStore(probe=False, rows=DERIVED))
    await _f54(store)
    assert store.calls == [("probe", "idx")]


@pytest.mark.asyncio
async def test_f54_s3_page_source_delete_failure_still_cleans_then_raises(monkeypatch, history):
    store = _use(monkeypatch, WikiStore(rows=DERIVED, fail={"delete": lambda c: "compile_kwd" in c}))
    with pytest.raises(RuntimeError, match="failed 1 time") as info:
        await _f54(store)
    assert "delete: store down" in str(info.value.__cause__)
    assert [c[1] for c in store.ops("delete")][1:] == [{"id": ["r_orphan"]}], "the derived cleanup still ran"
    assert store.ops("update") and history == ["s1"]


@pytest.mark.asyncio
async def test_f54_s4_derived_scan_failure_raises(monkeypatch, history):
    store = _use(monkeypatch, WikiStore(rows=DERIVED, fail={"search": lambda c: True}))
    with pytest.raises(RuntimeError, match="search"):
        await _f54(store)
    assert len(store.ops("delete")) == 1 and not store.ops("update") and history == []


@pytest.mark.asyncio
async def test_f54_s5_orphan_delete_failure_skips_history_shrinks_then_raises(monkeypatch, history):
    store = _use(monkeypatch, WikiStore(rows=DERIVED, fail={"delete": lambda c: "id" in c}))
    with pytest.raises(RuntimeError, match="failed 1 time"):
        await _f54(store)
    assert history == [], "a row whose delete failed keeps its page history"
    assert store.ops("update"), "the shrink loop still ran"


@pytest.mark.asyncio
async def test_f54_s5_short_count_skips_history_without_raising(monkeypatch, history):
    store = _use(monkeypatch, WikiStore(rows=DERIVED, delete_count=0))
    await _f54(store)
    assert history == [] and store.ops("update")


@pytest.mark.asyncio
async def test_f54_shrink_failure_raises_after_the_loop(monkeypatch, history):
    rows = dict(DERIVED, r_shared2={"source_doc_ids": ["dX", "dOther"], "compile_kwd": "wiki_page", "slug_kwd": "s3"})
    store = _use(monkeypatch, WikiStore(rows=rows, fail={"update": lambda c: c == {"id": "r_shared"}}))
    with pytest.raises(RuntimeError, match="failed 1 time"):
        await _f54(store)
    assert [c[1] for c in store.ops("update")] == [{"id": "r_shared"}, {"id": "r_shared2"}], "the loop finished first"


@pytest.mark.asyncio
async def test_f54_shrink_refused_by_a_false_return_raises(monkeypatch, history):
    """Qdrant's ``update`` swallows its own failure and returns False (sol U4 r1 F1): that False must raise too, or
    the map commit drops the deleted document while the row keeps it as an owner."""
    store = _use(monkeypatch, WikiStore(rows=DERIVED, refuse_update=lambda c: True))
    with pytest.raises(RuntimeError, match="failed 1 time") as info:
        await _f54(store)
    assert "shrink" in str(info.value.__cause__)


# ---- F55 / F56 / F57 ----

MODE_ROW = {"wiki_mode_meta_kb1": {"mode_kwd": "topic", "embedding_model_kwd": "f:e"}}


@pytest.mark.asyncio
@pytest.mark.parametrize("loader, want", [("_wiki_load_mode", "topic"), ("_wiki_load_embedding_fingerprint", "f:e")])
async def test_f55_f56_read_the_meta_row(monkeypatch, loader, want):
    _use(monkeypatch, WikiStore(rows=MODE_ROW))
    assert await getattr(dwg, loader)("t1", KB) == want


@pytest.mark.asyncio
@pytest.mark.parametrize("loader", ["_wiki_load_mode", "_wiki_load_embedding_fingerprint"])
async def test_f55_f56_absent_index_is_none(monkeypatch, loader):
    store = _use(monkeypatch, WikiStore(probe=False, rows=MODE_ROW))
    assert await getattr(dwg, loader)("t1", KB) is None and not store.ops("search")


@pytest.mark.asyncio
@pytest.mark.parametrize("loader", ["_wiki_load_mode", "_wiki_load_embedding_fingerprint"])
@pytest.mark.parametrize("where", ["probe", "search"])
async def test_f55_f56_failures_raise(monkeypatch, loader, where):
    store = WikiStore(rows=MODE_ROW, probe="raise" if where == "probe" else True, fail={"search": lambda c: where == "search"})
    _use(monkeypatch, store)
    with pytest.raises(RuntimeError, match=where):
        await getattr(dwg, loader)("t1", KB)


@pytest.mark.asyncio
async def test_f57_resets_present_index_and_skips_absent(monkeypatch):
    store = _use(monkeypatch, WikiStore())
    await dwg._wiki_reset_all_wiki_state("t1", KB)
    data, markers = (c[1]["compile_kwd"] for c in store.ops("delete"))
    assert "wiki_page" in data and "wiki_refine_failure" in data
    assert set(markers) == {dwg.WIKI_MAP_STATE_COMPILE_KWD, dwg.WIKI_MAP_STATE_META_COMPILE_KWD, "wiki_mode_meta"}
    assert not set(markers) & set(data), "the change markers go only in the last delete"
    store = _use(monkeypatch, WikiStore(probe=False))
    await dwg._wiki_reset_all_wiki_state("t1", KB)
    assert not store.ops("delete")


@pytest.mark.asyncio
@pytest.mark.parametrize("where", ["probe", "delete"])
async def test_f57_failures_raise(monkeypatch, where):
    store = WikiStore(probe="raise" if where == "probe" else True, fail={"delete": lambda c: where == "delete"})
    _use(monkeypatch, store)
    with pytest.raises(RuntimeError, match=where):
        await dwg._wiki_reset_all_wiki_state("t1", KB)
    assert len(store.ops("delete")) == (where == "delete"), "a failed data delete issues no marker delete"


@pytest.mark.asyncio
async def test_run_level_a_failed_mode_reset_saves_no_mode(monkeypatch):
    """F57 at run level: the mode changed, the reset's data delete fails, so the run fails before
    ``_wiki_save_mode``. The map state and the mode meta are deleted only after the data, so they survive here and
    the next run detects the change and retries the reset."""
    from api.db.services.document_service import DocumentService

    store = _use(monkeypatch, WikiStore(rows=MODE_ROW, fail={"delete": lambda c: "compile_kwd" in c}))
    save = AsyncMock()
    monkeypatch.setattr(dwg, "_wiki_save_mode", save)
    monkeypatch.setattr(dwg, "_wiki_existing_map_doc_ids", AsyncMock(return_value={"d1"}))
    monkeypatch.setattr(dwg, "_wiki_eligible_docs", lambda *_a, **_k: [])
    monkeypatch.setattr(dwg, "_wiki_load_active_map_state", AsyncMock(return_value={}))
    monkeypatch.setattr(dwg, "_wiki_scan_current_chunk_state", AsyncMock(return_value={}))
    monkeypatch.setattr(DocumentService, "get_by_kb_id", lambda **_k: ([{"id": "d1"}], 1))
    ctx = SimpleNamespace(tenant_id="t1", kb_id=KB, progress_cb=MagicMock())
    with pytest.raises(RuntimeError, match="delete"):
        # Fingerprint "f:e" equals the stored one, so only the mode changed (sol U4 r2 R2-F1).
        await dwg.run_wiki_incremental(ctx, SimpleNamespace(model_config={"llm_factory": "f"}, llm_name="e"), AsyncMock(), mode="entity")
    save.assert_not_called()
    assert store.ops("delete"), "the reset was reached"


# ---- F39 / F40 ----

@pytest.mark.asyncio
@pytest.mark.parametrize("loader", [
    lambda: wi._load_canonical_entities("t1", KB),
    lambda: wi._search_existing_pages("t1", KB, ["slug_kwd"]),
], ids=["F39", "F40"])
@pytest.mark.parametrize("where", ["probe", "search"])
async def test_f39_f40_failures_raise(monkeypatch, loader, where):
    monkeypatch.setattr(wi.search, "index_name", lambda _t: "idx")
    _use(monkeypatch, WikiStore(probe="raise" if where == "probe" else True, fail={"search": lambda c: where == "search"}))
    with pytest.raises(RuntimeError, match=where):
        await loader()


@pytest.mark.asyncio
@pytest.mark.parametrize("loader", [
    lambda: wi._load_canonical_entities("t1", KB),
    lambda: wi._search_existing_pages("t1", KB, ["slug_kwd"]),
], ids=["F39", "F40"])
async def test_f39_f40_absent_index_is_empty(monkeypatch, loader):
    monkeypatch.setattr(wi.search, "index_name", lambda _t: "idx")
    store = _use(monkeypatch, WikiStore(probe=False))
    assert await loader() == {} and not store.ops("search")


# ---- F59 TaskHandler._load_chunks_for_doc (Decision 5) ----

class LoaderStore(WikiStore):
    def __init__(self, probe=True, lenient=True):
        super().__init__(probe=probe)
        self.lenient = lenient

    def index_exist(self, index, kb_id):
        self.calls.append(("lenient", index))
        return self.lenient

    def search(self, *a):
        self.calls.append(("search",))
        return {}

    def get_fields(self, res, fields):
        return res


async def _drain(raise_errors):
    return [b async for b in th.TaskHandler._load_chunks_for_doc("t1", KB, "doc1", raise_errors=raise_errors)]


@pytest.mark.asyncio
async def test_f59_raise_errors_probe_is_strict(monkeypatch):
    monkeypatch.setattr(th.search, "index_name", lambda _t: "idx")
    store = _use(monkeypatch, LoaderStore(probe="raise"))
    with pytest.raises(RuntimeError, match="probe"):
        await _drain(True)
    assert ("lenient", "idx") not in store.calls
    store = _use(monkeypatch, LoaderStore(probe=False))
    assert await _drain(True) == [] and store.calls == [("probe", "idx")]


@pytest.mark.asyncio
async def test_f59_default_probe_stays_lenient(monkeypatch):
    monkeypatch.setattr(th.search, "index_name", lambda _t: "idx")
    store = _use(monkeypatch, LoaderStore(probe="raise", lenient=False))
    assert await _drain(False) == []
    assert store.calls == [("lenient", "idx")], "the non-raising branch never takes the strict probe"


# ---- F45 load_ordered_chunks_for_enrichment ----

@pytest.mark.asyncio
async def test_f45_config_gate_comes_before_the_probe(monkeypatch):
    monkeypatch.setattr(ae.search, "index_name", lambda _t: "idx")
    store = _use(monkeypatch, WikiStore(probe="raise"))
    monkeypatch.setattr(ae, "enrichment_ungrouped_by_config", lambda _cfg: True)
    assert await ae.load_ordered_chunks_for_enrichment("t1", KB, "doc1", {}) == []
    assert store.calls == []


@pytest.mark.asyncio
async def test_f45_absent_index_is_ungrouped_and_a_failed_probe_raises(monkeypatch):
    monkeypatch.setattr(ae.search, "index_name", lambda _t: "idx")
    monkeypatch.setattr(ae, "enrichment_ungrouped_by_config", lambda _cfg: False)
    store = _use(monkeypatch, WikiStore(probe=False))
    assert await ae.load_ordered_chunks_for_enrichment("t1", KB, "doc1", {}) == []
    assert store.calls == [("probe", "idx")]
    _use(monkeypatch, WikiStore(probe="raise"))
    with pytest.raises(RuntimeError, match="probe"):
        await ae.load_ordered_chunks_for_enrichment("t1", KB, "doc1", {})


# ---- F47 / F48: probes hoisted before the first GROUP delete (R2-4) ----

class GCStore(WikiStore):
    def __init__(self, groups=None, probe_raises=(), existing=("idx", "vidx")):
        super().__init__()
        self.groups = groups or {}
        self.probe_raises = set(probe_raises)
        self.existing = set(existing)
        self.members = []

    def index_exist_strict(self, index, kb_id):
        self.calls.append(("probe", index))
        if index in self.probe_raises:
            raise RuntimeError(f"probe: {index}")
        return index in self.existing

    def search(self, fields, _hl, cond, _m, _o, offset, limit, index, kbs):
        self.calls.append(("search", index))
        if "artifact_group_id" in cond:
            want = set(cond["artifact_group_id"])
            return {m: {"artifact_group_id": g, "kb_id": KB, "doc_id": "d1"} for m, g in self.members if g in want} if not offset else {}
        rows = self.groups.get(index, [])[offset:offset + limit]
        return {pid: {"artifact_group_id": gid, "kb_id": KB, "doc_id": "d1"} for pid, gid in rows}

    def delete(self, cond, index, kb_id):
        self.calls.append(("delete", index))
        return len(cond.get("id", []))

    def delete_payload_fields(self, index, kb_id, point_id, keys, doc_id):
        self.calls.append(("clear", point_id))
        return True


@pytest.fixture
def gc_names(monkeypatch):
    monkeypatch.setattr(ae.search, "index_name", lambda _t: "idx")
    monkeypatch.setattr(ae, "vision_index_name", lambda _t, _k, *, generation: "vidx")


@pytest.mark.asyncio
async def test_f47_vision_probe_failure_deletes_nothing(monkeypatch, gc_names):
    store = _use(monkeypatch, GCStore(groups={"idx": [("p1", "g_old")], "vidx": [("p2", "g_v")]}, probe_raises={"vidx"}))
    with pytest.raises(RuntimeError, match="vidx"):
        await ae.gc_stale_group_points(tenant_id="t1", kb_id=KB, doc_id="d1", keep_gids=set(), vision_generation=0)
    assert not store.ops("delete") and not store.ops("search"), "both probes run before the text index is touched"


@pytest.mark.asyncio
async def test_f47_f48_take_the_probe_map_and_never_probe_again(monkeypatch, gc_names):
    store = _use(monkeypatch, GCStore(groups={"idx": [("p1", "g_old")], "vidx": [("p2", "g_v")]}, probe_raises={"idx", "vidx"}))
    store.members = [("m1", "g_old")]
    present = {"idx": True, "vidx": False}
    removed = await ae.gc_stale_group_points(tenant_id="t1", kb_id=KB, doc_id="d1", keep_gids=set(), vision_generation=0, present=present)
    cleared = await ae.gc_stale_member_stamps(tenant_id="t1", kb_id=KB, doc_id="d1", removed_gids=removed, present=present)
    assert removed == {"g_old"} and cleared == 1
    assert not store.ops("probe"), "a probe after the deletes could lose removed_gids"
    assert [c[1] for c in store.ops("delete")] == ["idx"], "an absent vision collection is skipped"


@pytest.mark.asyncio
async def test_f48_absent_text_index_clears_nothing(monkeypatch, gc_names):
    store = _use(monkeypatch, GCStore())
    store.members = [("m1", "g_old")]
    assert await ae.gc_stale_member_stamps(tenant_id="t1", kb_id=KB, doc_id="d1", removed_gids={"g_old"}, present={"idx": False}) == 0
    assert not store.ops("search")


@pytest.mark.asyncio
async def test_f48_direct_call_probes_strictly(monkeypatch, gc_names):
    store = _use(monkeypatch, GCStore(probe_raises={"idx"}))
    store.members = [("m1", "g_old")]
    with pytest.raises(RuntimeError, match="idx"):
        await ae.gc_stale_member_stamps(tenant_id="t1", kb_id=KB, doc_id="d1", removed_gids={"g_old"})
    assert not store.ops("search") and not store.ops("clear")


@pytest.mark.asyncio
async def test_f47_without_present_probes_both_indexes_before_any_delete(monkeypatch, gc_names):
    store = _use(monkeypatch, GCStore(groups={"idx": [("p1", "g_old")], "vidx": [("p2", "g_v")]}))
    removed = await ae.gc_stale_group_points(tenant_id="t1", kb_id=KB, doc_id="d1", keep_gids=set(), vision_generation=0)
    assert removed == {"g_old", "g_v"}
    kinds = [(c[0], c[1]) for c in store.calls if c[0] in ("probe", "delete")]
    assert kinds == [("probe", "idx"), ("probe", "vidx"), ("delete", "idx"), ("delete", "vidx")]


@pytest.mark.asyncio
async def test_handler_probes_both_indexes_before_the_gc_and_passes_the_map(monkeypatch, gc_names):
    """``_run_artifact_enrichment`` takes ``probe_group_gc_indexes`` once, before ``gc_stale_group_points``, and hands
    the same map to both GC functions."""
    from test.unit_test.rag.svr.task_executor_refactor.conftest import make_task_context

    order = []
    present = {"idx": True, "vidx": True}

    def _probe(**kw):
        order.append(("probe", kw["vision_generation"]))
        return present

    async def _gc(**kw):
        order.append(("gc", kw["present"]))
        return {"g_old"}

    async def _stamps(**kw):
        order.append(("stamps", kw["present"]))
        return 0

    ctx = make_task_context(task_type="artifact_enrichment", doc_id="doc_1")
    handler = th.TaskHandler(ctx=ctx)
    with patch.object(th.KnowledgebaseService, "get_vision_generation", return_value=0), \
         patch.object(th, "DocumentService") as mock_ds, \
         patch.object(th, "load_ordered_chunks_for_enrichment", new=AsyncMock(return_value=[])), \
         patch.object(th, "probe_group_gc_indexes", side_effect=_probe), \
         patch.object(th, "gc_stale_group_points", side_effect=_gc), \
         patch.object(th, "gc_stale_member_stamps", side_effect=_stamps), \
         patch.object(th, "RedisDistributedLock") as mock_lock:
        mock_lock.return_value.acquire.return_value = True
        mock_ds.get_by_id.return_value = (True, SimpleNamespace(id="doc_1", run="3"))
        mock_ds.update_by_id.return_value = 1
        await handler._run_artifact_enrichment()
    assert order == [("probe", 0), ("gc", present), ("stamps", present)]


@pytest.mark.asyncio
async def test_probe_map_raises_on_a_failed_probe(monkeypatch, gc_names):
    _use(monkeypatch, GCStore(probe_raises={"idx"}))
    with pytest.raises(RuntimeError, match="idx"):
        ae.probe_group_gc_indexes(tenant_id="t1", kb_id=KB, vision_generation=0)
    _use(monkeypatch, GCStore(existing=("idx",)))
    assert ae.probe_group_gc_indexes(tenant_id="t1", kb_id=KB, vision_generation=0) == {"idx": True, "vidx": False}


# ---- F51 / F52 structure merger ----

class ProbeFailMergeStore(MergeStore):
    """Strict probes succeed ``ok`` times, then raise."""

    def __init__(self, rows, ok):
        super().__init__(rows)
        self.ok = ok

    def index_exist(self, *_a):
        raise AssertionError("invariant 318: the merger probes with index_exist_strict")

    def index_exist_strict(self, *_a):
        if self.ok <= 0:
            raise RuntimeError("probe: store down")
        self.ok -= 1
        return True


def _old():
    return Published([{"compile_kwd": "ck", "template_id": "t1", "kind": "knowledge_graph"}])


@pytest.mark.asyncio
@pytest.mark.parametrize("ok", [0, 1], ids=["F52-probe", "F51-discovery-page"])
async def test_f52_discovery_probe_failure_ends_minus_one_and_publishes_nothing(ok):
    store = ProbeFailMergeStore([doc_row("apple")], ok=ok)
    progress, published = await run_merge(store, published=_old())
    assert final(progress)[0] == -1 and "Failed to scan structure rows" in final(progress)[1]
    assert not store.ops("insert") and not store.ops("delete") and published.writes == []


@pytest.mark.asyncio
async def test_f51_build_probe_failure_fails_the_pair_and_publishes_nothing():
    # The discovery takes two probes (_collect_structure_pairs, then one _index_search page); the build's first
    # source scan is the third.
    store = ProbeFailMergeStore([doc_row("apple")], ok=2)
    progress, published = await run_merge(store, published=_old())
    assert final(progress)[0] == -1 and "failed: ck/t1" in final(progress)[1]
    assert not store.ops("insert") and not store.ops("delete") and published.writes == []
