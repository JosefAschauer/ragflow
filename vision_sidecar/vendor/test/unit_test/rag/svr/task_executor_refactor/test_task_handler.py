#
#  Copyright 2024 The InfiniFlow Authors. All Rights Reserved.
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

"""
Unit tests for TaskHandler module.

Mock strategy: external boundaries (LLMBundle, model config services, settings)
are mocked so that ``handle()`` and ``_bind_embedding_model`` execute their
real logic.  Heavy orchestration methods (``_run_standard_chunking``,
``_run_raptor``, ``_run_graphrag``) are mocked since they are tested
exhaustively in the integration test suite.

Stable pure helpers (_build_toc) are tested directly.
"""

import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, AsyncMock, patch

import pytest

from common.constants import ARTIFACT_ENRICHMENT_ANALYSIS_VERSION
from rag.svr.task_executor_refactor.task_handler import TaskHandler


@pytest.fixture(autouse=True)
def _gc_probe_stub():
    """Invariant 318 (C3-F5 R2-4): the handler takes the GC's strict probes itself before the GC calls. These tests
    replace both GC functions, so the probe map is a stub here; the wiring is pinned in
    test_executor_guarded_probes_u4_inv318.py."""
    with patch("rag.svr.task_executor_refactor.task_handler.probe_group_gc_indexes", return_value={}) as probe:
        yield probe

# Reuse shared helpers from conftest
from test.unit_test.rag.svr.task_executor_refactor.conftest import (
    patch_embedding_binding,
    create_mock_settings,
    make_task_context,
)


@pytest.fixture(autouse=True)
def _isolate_tenant_model_lookup():
    """RC-166: the mock context's `tenant_embd_id` names no tenant model, so the id lookup raises LookupError and
    `_bind_embedding_model` takes its stale-binding recovery (the patched `resolve_model_config` /
    tenant default), as the database answered for it."""
    with patch(
        "rag.svr.task_executor_refactor.task_handler.get_model_config_by_id",
        side_effect=LookupError("Tenant Model not found"),
    ):
        yield


@pytest.fixture(autouse=True)
def _dataset_at_generation_zero():
    """RC-267: the enrichment run reads the dataset's vision generation strictly; the mock task is stamped 0."""
    with patch("rag.svr.task_executor_refactor.task_handler.KnowledgebaseService.get_vision_generation", return_value=0):
        yield


class TestTaskHandlerHandleTask:
    """Tests for the public handle_task() entry point."""

    @pytest.mark.asyncio
    async def test_handle_task_calls_handle(self):
        """Test handle_task delegates to handle()."""
        ctx = MagicMock()
        ctx.id = "task_1"
        ctx.tenant_id = "tenant_1"
        ctx.kb_id = "kb_1"
        ctx.doc_id = "doc_1"
        ctx.has_canceled_func = MagicMock(return_value=False)
        handler = TaskHandler(ctx=ctx)
        handler.handle = AsyncMock()
        await handler.handle_task()
        handler.handle.assert_called_once()

    @pytest.mark.asyncio
    async def test_handle_task_cancel_defers_cleanup_to_settle_barrier(self):
        """A page worker must not purge while sibling writers may be active."""
        cleanup = AsyncMock()
        monkey_module = SimpleNamespace(cleanup_partial_document_index=cleanup)
        original_task_executor = sys.modules.get("rag.svr.task_executor")
        sys.modules["rag.svr.task_executor"] = monkey_module
        try:
            ctx = MagicMock()
            ctx.id = "task_1"
            ctx.tenant_id = "tenant_1"
            ctx.kb_id = "kb_1"
            ctx.doc_id = "doc_1"
            # Standard chunking task: the cancel finalizer only runs full
            # partial-index cleanup for these (guard added with #16671).
            ctx.task_type = "chunk"
            ctx.has_canceled_func = MagicMock(return_value=True)
            ctx.recording_context = MagicMock()
            handler = TaskHandler(ctx=ctx)
            handler.handle = AsyncMock(side_effect=Exception("test error"))
            with pytest.raises(Exception, match="test error"):
                await handler.handle_task()
            cleanup.assert_not_awaited()
        finally:
            if original_task_executor is None:
                sys.modules.pop("rag.svr.task_executor", None)
            else:
                sys.modules["rag.svr.task_executor"] = original_task_executor

    @pytest.mark.asyncio
    async def test_handle_task_failure_defers_cleanup_to_settle_barrier(self):
        """Generic failures are purged once every document writer settles."""
        cleanup = AsyncMock()
        monkey_module = SimpleNamespace(cleanup_partial_document_index=cleanup)
        original_task_executor = sys.modules.get("rag.svr.task_executor")
        sys.modules["rag.svr.task_executor"] = monkey_module
        try:
            ctx = MagicMock()
            ctx.id = "task_1"
            ctx.tenant_id = "tenant_1"
            ctx.kb_id = "kb_1"
            ctx.doc_id = "doc_1"
            ctx.has_canceled_func = MagicMock(return_value=False)
            handler = TaskHandler(ctx=ctx)
            handler.handle = AsyncMock(side_effect=Exception("test error"))
            with pytest.raises(Exception, match="test error"):
                await handler.handle_task()
            cleanup.assert_not_awaited()
        finally:
            if original_task_executor is None:
                sys.modules.pop("rag.svr.task_executor", None)
            else:
                sys.modules["rag.svr.task_executor"] = original_task_executor

    @pytest.mark.parametrize("task_type", ["wiki", "artifact"])
    def test_wiki_task_names_are_not_treated_as_standard_chunking(self, task_type):
        assert TaskHandler._is_standard_chunking_task(task_type) is False

    def test_legacy_artifact_task_name_routes_to_wiki(self):
        assert TaskHandler._canonical_task_type("artifact") == "wiki"

    def test_artifact_enrichment_is_not_standard_chunking(self):
        # Slice 1 guard: the additive enrichment task must NOT be classified as
        # standard chunking, or handle()'s fall-through would re-chunk the doc.
        assert TaskHandler._is_standard_chunking_task("artifact_enrichment") is False
        # And it is not canonicalized to "wiki" (only "artifact" is).
        assert TaskHandler._canonical_task_type("artifact_enrichment") == "artifact_enrichment"


class TestTaskHandlerHandle:
    """Tests for the public handle() method.

    External boundaries (LLMBundle, model config services, settings) are mocked
    so that ``_bind_embedding_model`` and ``_init_kb`` execute their real logic
    through ``handle()``.  Only the heavy orchestration methods
    (``_run_standard_chunking``, ``_run_raptor``, ``_run_graphrag``) are mocked.
    """

    # ── Context factory: make_task_context from conftest — see import above

    @pytest.mark.asyncio
    async def test_handle_memory_task(self):
        """Test handle returns after dispatching memory task — no further processing."""
        ctx = make_task_context(task_type="memory")
        ctx.raw_task = {"memory_id": "mem_1", "id": "task_1"}

        with patch("rag.svr.task_executor_refactor.task_handler.handle_save_to_memory_task",
                   new_callable=AsyncMock) as mock_handle:

            handler = TaskHandler(ctx=ctx)
            handler._run_standard_chunking = AsyncMock()
            handler._run_dataflow = AsyncMock()
            await handler.handle()

            mock_handle.assert_called_once_with(ctx.raw_task)
            # After memory task, should return immediately — no further routing
            handler._run_standard_chunking.assert_not_called()
            handler._run_dataflow.assert_not_called()

    @pytest.mark.asyncio
    async def test_handle_artifact_enrichment_dispatches_to_enrichment_not_chunking(self):
        """Guard T1: an artifact_enrichment task dispatches to
        _run_artifact_enrichment and NEVER to _run_standard_chunking (which would
        re-chunk an already-parsed doc). Routed before embed-bind, so no binding
        is needed. Slice 3b-2: the handler stamps the analysis version on the
        still-DONE doc and completes at 1.0 (it builds no groups yet)."""
        ctx = make_task_context(task_type="artifact_enrichment", doc_id="doc_1")

        handler = TaskHandler(ctx=ctx)
        # Drive the REAL handler (not a mock) so the test pins its behavior — a
        # handler that fell through to chunking, or reported -1, would fail here.
        handler._run_standard_chunking = AsyncMock()
        # If the elif were missing/misplaced, dispatch would reach the bind path;
        # returning None makes that broken case exit without progress=1.
        handler._bind_embedding_model = AsyncMock(return_value=None)

        done_doc = SimpleNamespace(id="doc_1", run="3")  # TaskStatus.DONE.value
        with patch("rag.svr.task_executor_refactor.task_handler.DocumentService") as mock_ds, \
             patch("rag.svr.task_executor_refactor.task_handler.load_ordered_chunks_for_enrichment",
                   new=AsyncMock(return_value=[{"id": "c1"}, {"id": "c2"}])), \
             patch("rag.svr.task_executor_refactor.task_handler.gc_stale_group_points",
                   new=AsyncMock(return_value=set())), \
             patch("rag.svr.task_executor_refactor.task_handler.gc_stale_member_stamps",
                   new=AsyncMock(return_value=0)), \
             patch("rag.svr.task_executor_refactor.task_handler.RedisDistributedLock") as mock_lock:
            mock_lock.return_value.acquire.return_value = True
            mock_ds.get_by_id.return_value = (True, done_doc)
            mock_ds.update_by_id.return_value = 1
            await handler.handle()

        # Version stamped on the DONE doc, THEN progress 1.0 (order is load-bearing).
        mock_ds.update_by_id.assert_called_once_with("doc_1", {"artifact_enrichment_version": ARTIFACT_ENRICHMENT_ANALYSIS_VERSION})
        assert ctx.progress_cb.call_args[0][0] == 1.0
        handler._run_standard_chunking.assert_not_called()
        handler._bind_embedding_model.assert_not_called()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("moved_at", ["start", "before_gc"])
    async def test_rc267_a_generation_change_stops_enrichment_before_writes_and_gc(self, moved_at):
        """RC-267 N18/N19: the task is stamped 0. When the dataset is at another generation the run stops before the
        GROUP writers (start) or after them but before the GC (before_gc), never stamps the version, ends at -1."""
        ctx = make_task_context(task_type="artifact_enrichment", doc_id="doc_1")
        handler = TaskHandler(ctx=ctx)
        reads = iter([1] if moved_at == "start" else [0, 1])
        gc = AsyncMock(return_value=set())
        ordinary = AsyncMock(return_value=0)
        done_doc = SimpleNamespace(id="doc_1", run="3")
        groups = [{"artifact_group_id": "g1", "member_ids": ["c1"]}]
        with patch("rag.svr.task_executor_refactor.task_handler.KnowledgebaseService.get_vision_generation", side_effect=lambda _kb: next(reads)), \
             patch("rag.svr.task_executor_refactor.task_handler.DocumentService") as mock_ds, \
             patch("rag.svr.task_executor_refactor.task_handler.load_ordered_chunks_for_enrichment", new=AsyncMock(return_value=[{"id": "c1"}])), \
             patch("rag.svr.task_executor_refactor.task_handler.discover_artifact_groups", return_value=(groups, {})), \
             patch("rag.svr.task_executor_refactor.task_handler.build_and_index_ordinary_groups", new=ordinary), \
             patch("rag.svr.task_executor_refactor.task_handler.gc_stale_group_points", new=gc), \
             patch("rag.svr.task_executor_refactor.task_handler.gc_stale_member_stamps", new=AsyncMock(return_value=0)), \
             patch("rag.svr.task_executor_refactor.task_handler.RedisDistributedLock") as mock_lock:
            mock_lock.return_value.acquire.return_value = True
            mock_ds.get_by_id.return_value = (True, done_doc)
            handler._bind_embedding_model = AsyncMock(return_value=(MagicMock(), 8))
            await handler._run_artifact_enrichment()
        gc.assert_not_called()
        assert ordinary.called is (moved_at == "before_gc")
        mock_ds.update_by_id.assert_not_called()
        assert ctx.progress_cb.call_args.kwargs.get("prog") == -1
        assert "vision settings changed" in ctx.progress_cb.call_args.kwargs.get("msg")

    @pytest.mark.asyncio
    async def test_rc267_gc_receives_the_tasks_stamp(self):
        ctx = make_task_context(task_type="artifact_enrichment", doc_id="doc_1")
        ctx.raw_task["vision_generation"] = 6
        handler = TaskHandler(ctx=ctx)
        gc = AsyncMock(return_value=set())
        with patch("rag.svr.task_executor_refactor.task_handler.KnowledgebaseService.get_vision_generation", return_value=6), \
             patch("rag.svr.task_executor_refactor.task_handler.DocumentService") as mock_ds, \
             patch("rag.svr.task_executor_refactor.task_handler.load_ordered_chunks_for_enrichment", new=AsyncMock(return_value=[])), \
             patch("rag.svr.task_executor_refactor.task_handler.gc_stale_group_points", new=gc), \
             patch("rag.svr.task_executor_refactor.task_handler.gc_stale_member_stamps", new=AsyncMock(return_value=0)), \
             patch("rag.svr.task_executor_refactor.task_handler.RedisDistributedLock") as mock_lock:
            mock_lock.return_value.acquire.return_value = True
            mock_ds.get_by_id.return_value = (True, SimpleNamespace(id="doc_1", run="3"))
            mock_ds.update_by_id.return_value = 1
            await handler._run_artifact_enrichment()
        assert gc.call_args.kwargs["vision_generation"] == 6

    @pytest.mark.asyncio
    async def test_artifact_enrichment_does_not_stamp_a_reparsed_doc(self):
        """Slice 3b-2 H3: if the doc is no longer DONE (a reparse flipped it to
        RUNNING and begin2parse cleared the version), the stale enrichment worker
        must NOT re-stamp the version — it abandons (-1) so the new parse
        re-enriches."""
        ctx = make_task_context(task_type="artifact_enrichment", doc_id="doc_1")
        handler = TaskHandler(ctx=ctx)
        running_doc = SimpleNamespace(id="doc_1", run="1")  # RUNNING, not DONE
        with patch("rag.svr.task_executor_refactor.task_handler.DocumentService") as mock_ds:
            mock_ds.get_by_id.return_value = (True, running_doc)
            await handler._run_artifact_enrichment()
        mock_ds.update_by_id.assert_not_called()
        assert ctx.progress_cb.call_args.kwargs.get("prog") == -1

    @pytest.mark.asyncio
    async def test_artifact_enrichment_vlm_lane_failure_writes_groups_but_does_not_stamp(self):
        """Invariant 153: a grouping-VLM failure (e.g. the model is unreachable) must not be
        absorbed. The groups that exist are still written, but the version is NOT stamped and the
        task ends at -1 naming the failure, so the settle re-sweep retries the document."""
        from rag.svr.task_executor_refactor.artifact_enrichment import ResidualVlmLaneError

        ctx = make_task_context(
            task_type="artifact_enrichment", doc_id="doc_1",
            kb_parser_config={"artifact_enrichment_enabled": True, "artifact_enrichment_vlm_model": "hosted-vl"},
        )
        handler = TaskHandler(ctx=ctx)
        done_doc = SimpleNamespace(id="doc_1", run="3", process_begin_at="gen-1")
        # The model answered ONE candidate (c3+c4 merge) before the other calls failed.
        lane_error = ResidualVlmLaneError({frozenset({"c3", "c4"})}, {"error": 3, "abstain": 0}, "hosted-vl")
        det_group = {"artifact_group_id": "g-det", "member_ids": ["c1", "c2"], "artifact_group_kind": "section", "artifact_group_n": 2}
        vlm_group = {"artifact_group_id": "g-vlm", "member_ids": ["c3", "c4"], "artifact_group_kind": "paragraph", "artifact_group_n": 2}
        embed_model = MagicMock()
        with patch("rag.svr.task_executor_refactor.task_handler.DocumentService") as mock_ds, \
             patch("rag.svr.task_executor_refactor.task_handler.load_ordered_chunks_for_enrichment",
                   new=AsyncMock(return_value=[{"id": c} for c in ("c1", "c2", "c3", "c4")])), \
             patch("rag.svr.task_executor_refactor.task_handler.discover_artifact_groups", return_value=([det_group], {})), \
             patch("rag.svr.task_executor_refactor.task_handler.discover_abstain_candidates", return_value=[{"member_ids": ["c3", "c4"]}]), \
             patch("rag.svr.task_executor_refactor.task_handler.adjudicate_abstain_candidates",
                   new=AsyncMock(side_effect=lane_error)) as lane, \
             patch("rag.svr.task_executor_refactor.task_handler.build_groups_from_merges", return_value=[vlm_group]), \
             patch("rag.svr.task_executor_refactor.task_handler.merge_vlm_groups", side_effect=lambda g, v, _o: g + v), \
             patch("rag.svr.task_executor_refactor.task_handler.build_and_index_ordinary_groups",
                   new=AsyncMock(return_value=2)) as writer, \
             patch.object(TaskHandler, "_bind_embedding_model", new=AsyncMock(return_value=(embed_model, 1024))), \
             patch("rag.svr.task_executor_refactor.task_handler.gc_stale_group_points",
                   new=AsyncMock(return_value=set())) as gc, \
             patch("rag.svr.task_executor_refactor.task_handler.gc_stale_member_stamps",
                   new=AsyncMock(return_value=0)), \
             patch("rag.svr.task_executor_refactor.task_handler.RedisDistributedLock") as mock_lock:
            mock_lock.return_value.acquire.return_value = True
            mock_ds.get_by_id.return_value = (True, done_doc)
            mock_ds.update_by_id.return_value = 1
            await handler._run_artifact_enrichment()

        mock_ds.update_by_id.assert_not_called()  # no version stamp
        # 153e: the lane gets the doc id, so its settled answers are kept for the retry
        assert lane.await_args.kwargs.get("doc_id") == "doc_1"
        # The groups ARE written: the deterministic one AND the merge the model did answer.
        written = [g["artifact_group_id"] for g in writer.await_args.kwargs["groups"]]
        assert written == ["g-det", "g-vlm"]
        gc.assert_awaited()
        last = ctx.progress_cb.call_args
        assert last.kwargs.get("prog") == -1 and "hosted-vl" in last.kwargs.get("msg", "")
        assert all(c.args[:1] != (1.0,) for c in ctx.progress_cb.call_args_list)

    def _enrichment_patches(self, mock_ds_doc, writer_side_effect=None):
        """Patches for a run with one deterministic group and no VLM lane."""
        det_group = {"artifact_group_id": "g-det", "member_ids": ["c1", "c2"], "artifact_group_kind": "section", "artifact_group_n": 2}
        return [
            patch("rag.svr.task_executor_refactor.task_handler.load_ordered_chunks_for_enrichment",
                  new=AsyncMock(return_value=[{"id": "c1"}, {"id": "c2"}])),
            patch("rag.svr.task_executor_refactor.task_handler.discover_artifact_groups", return_value=([det_group], {})),
            patch("rag.svr.task_executor_refactor.task_handler.build_and_index_ordinary_groups",
                  new=AsyncMock(return_value=1, side_effect=writer_side_effect)),
            patch.object(TaskHandler, "_bind_embedding_model", new=AsyncMock(return_value=(MagicMock(), 1024))),
        ]

    @pytest.mark.asyncio
    async def test_artifact_enrichment_lost_lease_stops_before_gc_and_stamp(self):
        """Invariant 156d (gpt-6-astra review): a run longer than the lock lease let a second run
        start; the one finishing later GC'd the other's groups. A run whose lease can no longer be
        renewed stops before the GC and the stamp."""
        ctx = make_task_context(task_type="artifact_enrichment", doc_id="doc_1")
        handler = TaskHandler(ctx=ctx)
        done_doc = SimpleNamespace(id="doc_1", run="3", process_begin_at="gen-1")
        extra = self._enrichment_patches(done_doc)
        with patch("rag.svr.task_executor_refactor.task_handler.DocumentService") as mock_ds, \
             extra[0], extra[1], extra[2], extra[3], \
             patch("rag.svr.task_executor_refactor.task_handler.gc_stale_group_points",
                   new=AsyncMock(return_value=set())) as gc, \
             patch("rag.svr.task_executor_refactor.task_handler.RedisDistributedLock") as mock_lock:
            mock_lock.return_value.acquire.return_value = True
            mock_lock.return_value.renew.return_value = False  # another run owns the doc now
            mock_ds.get_by_id.return_value = (True, done_doc)
            await handler._run_artifact_enrichment()

        gc.assert_not_awaited()
        mock_ds.update_by_id.assert_not_called()
        last = ctx.progress_cb.call_args
        assert last.kwargs.get("prog") == -1 and "lost the document lock" in last.kwargs.get("msg", "")
        mock_lock.return_value.release.assert_called_once()

    @pytest.mark.asyncio
    async def test_artifact_enrichment_cancel_during_the_last_write_stops_before_gc(self):
        """Review 2026-09-24: a cancel arriving during the last GROUP write was only seen after
        the GC and the stamp. It is now checked right before both."""
        from common.exceptions import TaskCanceledException

        ctx = make_task_context(task_type="artifact_enrichment", doc_id="doc_1")
        canceled = {"on": False}
        ctx.has_canceled_func = MagicMock(side_effect=lambda _id: canceled["on"])

        def _progress(*a, **k):
            if canceled["on"]:
                raise TaskCanceledException(k.get("msg", ""))
        ctx.progress_cb = MagicMock(side_effect=_progress)

        async def _last_write(**_kw):
            canceled["on"] = True  # cancel lands while the last group is written
            return 1

        handler = TaskHandler(ctx=ctx)
        done_doc = SimpleNamespace(id="doc_1", run="3", process_begin_at="gen-1")
        extra = self._enrichment_patches(done_doc, writer_side_effect=_last_write)
        with patch("rag.svr.task_executor_refactor.task_handler.DocumentService") as mock_ds, \
             extra[0], extra[1], extra[2], extra[3], \
             patch("rag.svr.task_executor_refactor.task_handler.gc_stale_group_points",
                   new=AsyncMock(return_value=set())) as gc, \
             patch("rag.svr.task_executor_refactor.task_handler.RedisDistributedLock") as mock_lock:
            mock_lock.return_value.acquire.return_value = True
            mock_ds.get_by_id.return_value = (True, done_doc)
            with pytest.raises(TaskCanceledException):
                await handler._run_artifact_enrichment()

        gc.assert_not_awaited()
        mock_ds.update_by_id.assert_not_called()

    @pytest.mark.asyncio
    async def test_artifact_enrichment_cancel_during_a_long_stage_stops_the_run(self):
        """Invariant 153f: a cancel set while the run is inside a long stage (here the VLM lane)
        stops it there — the row goes -1 via progress_cb, nothing after the stage runs, no stamp.
        It used to be seen only at the final progress report, hours later."""
        from common.exceptions import TaskCanceledException

        ctx = make_task_context(
            task_type="artifact_enrichment", doc_id="doc_1",
            kb_parser_config={"artifact_enrichment_enabled": True, "artifact_enrichment_vlm_model": "hosted-vl"},
        )
        canceled = {"on": False}
        ctx.has_canceled_func = MagicMock(side_effect=lambda _id: canceled["on"])

        def _progress(*a, **k):
            if canceled["on"]:
                raise TaskCanceledException(k.get("msg", ""))
        ctx.progress_cb = MagicMock(side_effect=_progress)
        handler = TaskHandler(ctx=ctx)
        done_doc = SimpleNamespace(id="doc_1", run="3", process_begin_at="gen-1")

        async def _lane(**kw):
            canceled["on"] = True  # the operator cancels mid-lane
            kw["cancel_check"]()
            raise AssertionError("cancel_check must raise once the task is canceled")

        with patch("rag.svr.task_executor_refactor.task_handler.DocumentService") as mock_ds, \
             patch("rag.svr.task_executor_refactor.task_handler.load_ordered_chunks_for_enrichment",
                   new=AsyncMock(return_value=[{"id": "c1"}, {"id": "c2"}])), \
             patch("rag.svr.task_executor_refactor.task_handler.discover_abstain_candidates", return_value=[{"member_ids": ["c1", "c2"]}]), \
             patch("rag.svr.task_executor_refactor.task_handler.adjudicate_abstain_candidates", new=_lane), \
             patch("rag.svr.task_executor_refactor.task_handler.gc_stale_group_points",
                   new=AsyncMock(return_value=set())) as gc, \
             patch("rag.svr.task_executor_refactor.task_handler.RedisDistributedLock") as mock_lock:
            mock_lock.return_value.acquire.return_value = True
            mock_ds.get_by_id.return_value = (True, done_doc)
            with pytest.raises(TaskCanceledException):
                await handler._run_artifact_enrichment()

        assert ctx.progress_cb.call_args.kwargs.get("prog") == -1
        gc.assert_not_awaited()
        mock_ds.update_by_id.assert_not_called()
        mock_lock.return_value.release.assert_called_once()

    @pytest.mark.asyncio
    async def test_artifact_enrichment_fails_closed_if_version_stamp_not_persisted(self):
        """Slice 3b-2 H2: completing at 1.0 without a persisted version reopens the
        re-queue loop, so a failed stamp must raise (never report done)."""
        ctx = make_task_context(task_type="artifact_enrichment", doc_id="doc_1")
        handler = TaskHandler(ctx=ctx)
        done_doc = SimpleNamespace(id="doc_1", run="3")
        with patch("rag.svr.task_executor_refactor.task_handler.DocumentService") as mock_ds, \
             patch("rag.svr.task_executor_refactor.task_handler.load_ordered_chunks_for_enrichment",
                   new=AsyncMock(return_value=[])), \
             patch("rag.svr.task_executor_refactor.task_handler.gc_stale_group_points",
                   new=AsyncMock(return_value=set())), \
             patch("rag.svr.task_executor_refactor.task_handler.gc_stale_member_stamps",
                   new=AsyncMock(return_value=0)), \
             patch("rag.svr.task_executor_refactor.task_handler.RedisDistributedLock") as mock_lock:
            mock_lock.return_value.acquire.return_value = True
            mock_ds.get_by_id.return_value = (True, done_doc)
            mock_ds.update_by_id.return_value = 0  # nothing updated
            with pytest.raises(RuntimeError):
                await handler._run_artifact_enrichment()
        # never reported a successful completion
        assert all(c.args[:1] != (1.0,) for c in ctx.progress_cb.call_args_list)

    @pytest.mark.asyncio
    async def test_artifact_enrichment_vision_on_runs_vision_writer(self):
        """Slice 5d: a vision-ON doc mints vision-authoritative GROUPs (the vision
        writer), NOT the ordinary writer (no fallback here), binds the vision runtime
        not the embedding model, and stamps version "3"."""
        ctx = make_task_context(task_type="artifact_enrichment", doc_id="doc_1")
        handler = TaskHandler(ctx=ctx)
        handler._bind_embedding_model = AsyncMock()  # must NOT be called (no fallback)
        done_doc = SimpleNamespace(id="doc_1", run="3")
        group = {"artifact_group_id": "g1", "artifact_group_kind": "table",
                 "member_ids": ["m0", "m1"], "member_keys": ["m0", "m1"],
                 "artifact_group_n": 2, "artifact_group_ord": 0}
        with patch("rag.svr.task_executor_refactor.task_handler.DocumentService") as mock_ds, \
             patch("rag.svr.task_executor_refactor.task_handler.load_ordered_chunks_for_enrichment",
                   new=AsyncMock(return_value=[{"id": "m0"}, {"id": "m1"}])), \
             patch("rag.svr.task_executor_refactor.task_handler.discover_artifact_groups",
                   return_value=([group], {})), \
             patch("rag.svr.task_executor_refactor.task_handler.is_vision_enabled_for_doc", return_value=True), \
             patch("rag.svr.task_executor.resolve_vision_runtime",
                   new=AsyncMock(return_value=(MagicMock(), None))), \
             patch("rag.svr.task_executor_refactor.task_handler.build_and_index_vision_groups",
                   new=AsyncMock(return_value=(1, []))) as mock_vwriter, \
             patch("rag.svr.task_executor_refactor.task_handler.build_and_index_ordinary_groups",
                   new=AsyncMock()) as mock_owriter, \
             patch("rag.svr.task_executor_refactor.task_handler.gc_stale_group_points",
                   new=AsyncMock(return_value={"g_old"})) as mock_gc, \
             patch("rag.svr.task_executor_refactor.task_handler.gc_stale_member_stamps",
                   new=AsyncMock(return_value=0)) as mock_stamps, \
             patch("rag.svr.task_executor_refactor.task_handler.RedisDistributedLock") as mock_lock:
            mock_lock.return_value.acquire.return_value = True
            mock_ds.get_by_id.return_value = (True, done_doc)
            mock_ds.update_by_id.return_value = 1
            await handler._run_artifact_enrichment()

        mock_vwriter.assert_awaited_once()             # vision writer ran
        mock_owriter.assert_not_awaited()              # no ordinary fallback
        handler._bind_embedding_model.assert_not_awaited()
        # §5e: GROUP GC ran under the lock with the discovered group's id as the keep set;
        # §5e-2 member-stamp cleanup ran on the CONFIRMED-removed set from GROUP GC; then stamp.
        mock_gc.assert_awaited_once()
        assert mock_gc.await_args.kwargs["keep_gids"] == {"g1"}
        mock_stamps.assert_awaited_once()
        assert mock_stamps.await_args.kwargs["removed_gids"] == {"g_old"}  # fed the GROUP-GC result
        mock_lock.return_value.release.assert_called_once()  # lock always released
        mock_ds.update_by_id.assert_called_once_with("doc_1", {"artifact_enrichment_version": ARTIFACT_ENRICHMENT_ANALYSIS_VERSION})

    @pytest.mark.asyncio
    async def test_artifact_enrichment_single_flight_skips_when_lock_held(self):
        """§5e single-flight: if another worker holds this doc's enrichment lock, the
        run abandons (-1) WITHOUT GC or stamping — the in-flight owner does the work and
        the settle poll converges. Prevents a concurrent reparse run from GC-ing with a
        stale keep set."""
        ctx = make_task_context(task_type="artifact_enrichment", doc_id="doc_1")
        handler = TaskHandler(ctx=ctx)
        done_doc = SimpleNamespace(id="doc_1", run="3")
        with patch("rag.svr.task_executor_refactor.task_handler.DocumentService") as mock_ds, \
             patch("rag.svr.task_executor_refactor.task_handler.gc_stale_group_points",
                   new=AsyncMock()) as mock_gc, \
             patch("rag.svr.task_executor_refactor.task_handler.gc_stale_member_stamps",
                   new=AsyncMock()) as mock_stamps, \
             patch("rag.svr.task_executor_refactor.task_handler.load_ordered_chunks_for_enrichment",
                   new=AsyncMock()) as mock_load, \
             patch("rag.svr.task_executor_refactor.task_handler.RedisDistributedLock") as mock_lock:
            mock_lock.return_value.acquire.return_value = False  # another run holds it
            mock_ds.get_by_id.return_value = (True, done_doc)
            await handler._run_artifact_enrichment()
        mock_ds.update_by_id.assert_not_called()   # never stamp
        mock_gc.assert_not_awaited()               # never GC
        mock_stamps.assert_not_awaited()           # never clean member stamps
        mock_load.assert_not_awaited()             # never even discover
        assert ctx.progress_cb.call_args.kwargs.get("prog") == -1
        mock_lock.return_value.release.assert_not_called()  # never acquired -> never release

    @pytest.mark.asyncio
    async def test_artifact_enrichment_aborts_gc_and_stamp_if_reparsed_mid_run(self):
        """§5e P0: if a reparse advances process_begin_at (or flips run) between the
        under-lock discovery and the GC, the run abandons (-1) WITHOUT GC or stamp — never
        deletes the new parse's fresh GROUPs, never stamps over a reparse-clear. The version
        stays stale so the settle poll re-queues and the new parse's own run enriches it."""
        import datetime
        ctx = make_task_context(task_type="artifact_enrichment", doc_id="doc_1")
        handler = TaskHandler(ctx=ctx)
        t1 = datetime.datetime(2026, 9, 13, 10, 0, 0)
        t2 = datetime.datetime(2026, 9, 13, 10, 5, 0)  # a reparse bumped process_begin_at
        gen1 = SimpleNamespace(id="doc_1", run="3", process_begin_at=t1)
        gen2 = SimpleNamespace(id="doc_1", run="3", process_begin_at=t2)
        with patch("rag.svr.task_executor_refactor.task_handler.DocumentService") as mock_ds, \
             patch("rag.svr.task_executor_refactor.task_handler.load_ordered_chunks_for_enrichment",
                   new=AsyncMock(return_value=[{"id": "c1"}])), \
             patch("rag.svr.task_executor_refactor.task_handler.discover_artifact_groups",
                   return_value=([], {})), \
             patch("rag.svr.task_executor_refactor.task_handler.gc_stale_group_points",
                   new=AsyncMock()) as mock_gc, \
             patch("rag.svr.task_executor_refactor.task_handler.gc_stale_member_stamps",
                   new=AsyncMock()) as mock_stamps, \
             patch("rag.svr.task_executor_refactor.task_handler.RedisDistributedLock") as mock_lock:
            mock_lock.return_value.acquire.return_value = True
            # get_by_id: pre-lock check + under-lock re-check see gen1; the pre-GC re-check
            # sees gen2 (a reparse bumped process_begin_at during the run).
            mock_ds.get_by_id.side_effect = [(True, gen1), (True, gen1), (True, gen2)]
            await handler._run_artifact_enrichment()
        mock_gc.assert_not_awaited()               # never GC the reparsed doc
        mock_stamps.assert_not_awaited()           # never clean member stamps for the reparsed doc
        mock_ds.update_by_id.assert_not_called()   # never stamp over the reparse-clear
        assert ctx.progress_cb.call_args.kwargs.get("prog") == -1
        mock_lock.return_value.release.assert_called_once()  # lock released on the abort path

    @pytest.mark.asyncio
    async def test_artifact_enrichment_skips_stamp_when_canceled(self):
        """Slice 3b-2: a canceled enrichment task must not stamp the version."""
        ctx = make_task_context(task_type="artifact_enrichment", doc_id="doc_1")
        ctx.has_canceled_func = MagicMock(return_value=True)
        handler = TaskHandler(ctx=ctx)
        with patch("rag.svr.task_executor_refactor.task_handler.DocumentService") as mock_ds:
            await handler._run_artifact_enrichment()
        mock_ds.get_by_id.assert_not_called()
        mock_ds.update_by_id.assert_not_called()

    @pytest.mark.asyncio
    async def test_handle_dataflow_task(self):
        """Test handle dispatches dataflow tasks (after embedding binding + init_kb)."""
        ctx = make_task_context(task_type="dataflow", doc_id="doc_1")

        with patch_embedding_binding(), \
             patch("rag.svr.task_executor_refactor.task_handler.settings", create_mock_settings()), \
             patch("rag.svr.task_executor_refactor.task_handler.search.index_name", return_value="test_idx"):

            handler = TaskHandler(ctx=ctx)
            handler._run_dataflow = AsyncMock()
            await handler.handle()
            handler._run_dataflow.assert_called_once()

    @pytest.mark.asyncio
    async def test_handle_canceled_task(self):
        """Test handle returns early when task is canceled."""
        ctx = make_task_context(has_canceled_func=MagicMock(return_value=True))

        handler = TaskHandler(ctx=ctx)
        await handler.handle()
        ctx.progress_cb.assert_called_once_with(-1, msg="Task has been canceled.")

    @pytest.mark.asyncio
    async def test_handle_standard_chunking(self):
        """Test handle routes to standard chunking.

        ``_bind_embedding_model`` and ``_init_kb`` run their real code;
        only the external boundary (LLM API, settings) is mocked.
        """
        ctx = make_task_context()

        with patch_embedding_binding(), \
             patch("rag.svr.task_executor_refactor.task_handler.settings", create_mock_settings()), \
             patch("rag.svr.task_executor_refactor.task_handler.search.index_name", return_value="test_idx"):

            handler = TaskHandler(ctx=ctx)
            handler._run_standard_chunking = AsyncMock()
            await handler.handle()
            handler._run_standard_chunking.assert_called_once()

    @pytest.mark.asyncio
    async def test_handle_raptor_task(self):
        """Test handle routes to RAPTOR with real embedding binding."""
        ctx = make_task_context(task_type="raptor")

        with patch_embedding_binding(), \
             patch("rag.svr.task_executor_refactor.task_handler.settings", create_mock_settings()), \
             patch("rag.svr.task_executor_refactor.task_handler.search.index_name", return_value="test_idx"):

            handler = TaskHandler(ctx=ctx)
            handler._run_raptor = AsyncMock()
            await handler.handle()
            handler._run_raptor.assert_called_once()

    @pytest.mark.asyncio
    async def test_handle_graphrag_task(self):
        """Test handle routes to GraphRAG with real embedding binding."""
        ctx = make_task_context(task_type="graphrag")

        with patch_embedding_binding(), \
             patch("rag.svr.task_executor_refactor.task_handler.settings", create_mock_settings()), \
             patch("rag.svr.task_executor_refactor.task_handler.search.index_name", return_value="test_idx"):

            handler = TaskHandler(ctx=ctx)
            handler._run_graphrag = AsyncMock()
            await handler.handle()
            handler._run_graphrag.assert_called_once()

    @pytest.mark.asyncio
    async def test_handle_embedding_model_failure(self):
        """Test handle returns early when embedding model binding fails.

        ``LLMBundle`` is patched to raise, so ``_bind_embedding_model``
        itself raises — no need to mock the private method.
        """
        ctx = make_task_context()

        with patch("rag.svr.task_executor_refactor.task_handler.resolve_model_config") as mock_cfg, \
             patch("rag.svr.task_executor_refactor.task_handler.get_tenant_default_model_by_type") as mock_default, \
             patch("rag.svr.task_executor_refactor.task_handler.LLMBundle") as mock_bundle:

            mock_cfg.return_value = MagicMock()
            mock_default.return_value = MagicMock()
            mock_bundle.side_effect = RuntimeError("embedding service unavailable")

            handler = TaskHandler(ctx=ctx)
            with pytest.raises(RuntimeError, match="embedding service unavailable"):
                await handler.handle()

    @pytest.mark.asyncio
    async def test_handle_storage_binary_none_raises_file_not_found(self):
        """Verify that None binary from storage raises FileNotFoundError."""
        ctx = make_task_context()

        with patch_embedding_binding(), \
             patch("rag.svr.task_executor_refactor.task_handler.settings", create_mock_settings()), \
             patch("rag.svr.task_executor_refactor.task_handler.search.index_name", return_value="test_idx"), \
             patch("rag.svr.task_executor_refactor.task_handler.File2DocumentService.get_storage_address",
                   return_value=("bucket_test", "name_test")), \
             patch.object(TaskHandler, "_get_storage_binary", new_callable=AsyncMock, return_value=None):

            handler = TaskHandler(ctx=ctx)
            # Do NOT mock _run_standard_chunking — we want real code path for the check
            with pytest.raises(FileNotFoundError, match="Can not find file <test.pdf> from minio"):
                await handler.handle()


class TestTaskHandlerBuildToc:
    """Tests for _build_toc — stable pure helper (requires LLM mocking)."""

    def test_build_toc_with_empty_docs(self):
        """Test _build_toc returns None when run_toc_from_text returns empty."""
        ctx = MagicMock()
        ctx.tenant_id = "tenant_1"
        ctx.llm_id = "llm_1"
        ctx.language = "en"

        docs = [{"id": "chunk_1", "content_with_weight": "text", "page_num_int": [1], "top_int": [0]}]

        def mock_asyncio_run(coro):
            coro.close()
            return []

        with patch("rag.svr.task_executor_refactor.task_handler.resolve_model_config") as mock_cfg, \
             patch("rag.svr.task_executor_refactor.task_handler.LLMBundle") as mock_bundle, \
             patch("rag.svr.task_executor_refactor.task_handler.asyncio.run", side_effect=mock_asyncio_run):

            mock_cfg.return_value = MagicMock()
            mock_msg = MagicMock()
            mock_bundle.return_value.__enter__.return_value = mock_msg

            result = TaskHandler._build_toc(ctx, docs, MagicMock())
            assert result is None

    def test_build_toc_with_results(self):
        """Test _build_toc builds TOC chunk when results exist."""
        ctx = MagicMock()
        ctx.tenant_id = "tenant_1"
        ctx.llm_id = "llm_1"
        ctx.language = "en"

        # The TOC row copies the last chunk carrying a dense vector (invariant 184, toc_source_row).
        docs = [{"id": "chunk_0", "content_with_weight": "text", "doc_id": "doc_1", "page_num_int": [1], "top_int": [0], "q_4_vec": [1.0] * 4}]
        toc_result = [{"chunk_id": "0", "title": "Section 1"}]

        def mock_asyncio_run(coro):
            coro.close()
            return toc_result

        with patch("rag.svr.task_executor_refactor.task_handler.resolve_model_config") as mock_cfg, \
             patch("rag.svr.task_executor_refactor.task_handler.LLMBundle") as mock_bundle, \
             patch("rag.svr.task_executor_refactor.task_handler.asyncio.run", side_effect=mock_asyncio_run):

            mock_cfg.return_value = MagicMock()
            mock_msg = MagicMock()
            mock_bundle.return_value.__enter__.return_value = mock_msg

            result = TaskHandler._build_toc(ctx, docs, MagicMock())
            assert result is not None
            assert "toc_kwd" in result
            assert result["toc_kwd"] == "toc"
            assert result["available_int"] == 0


class TestTaskHandlerInit:
    """Tests for TaskHandler initialization."""

    def test_init_stores_context_and_hook(self):
        ctx = MagicMock()
        hook = MagicMock()
        handler = TaskHandler(ctx=ctx, billing_hook=hook)
        assert handler._task_context is ctx
        assert handler._billing_hook is hook

    def test_init_default_hook_none(self):
        ctx = MagicMock()
        handler = TaskHandler(ctx=ctx)
        assert handler._billing_hook is None
