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
import sys
import types
import warnings
import asyncio

import pytest

# This unit imports `task_executor`, which pulls optional OCR/model runtimes at
# module import time. Those dependencies emit environment-specific warnings
# (CUDA provider unavailable, Hugging Face deprecations, pkg_resources
# deprecation) before the test can monkeypatch the behavior under test. Suppress
# import-time dependency warnings here; assertions below still fail normally.
warnings.filterwarnings("ignore")

_pipeline_module = types.ModuleType("api.db.services.pipeline_operation_log_service")
_pipeline_module.PipelineOperationLogService = type(
    "PipelineOperationLogService",
    (),
    {"record_pipeline_operation": staticmethod(lambda **_kwargs: None)},
)
_graphrag_index_module = types.ModuleType("rag.graphrag.general.index")
_graphrag_index_module.run_graphrag_for_kb = lambda *args, **kwargs: None
_graphrag_utils_module = types.ModuleType("rag.graphrag.utils")
_graphrag_utils_module.get_llm_cache = lambda *args, **kwargs: None
_graphrag_utils_module.set_llm_cache = lambda *args, **kwargs: None
_graphrag_utils_module.get_tags_from_cache = lambda *args, **kwargs: None
_graphrag_utils_module.set_tags_to_cache = lambda *args, **kwargs: None
# get_embed_cache/set_embed_cache/GraphChange are imported by the knowledge-compile
# raptor (rag/advanced_rag/knowlege_compile/raptor.py) and sibling modules that
# task_executor pulls in; the fake must expose them or collection fails.
_graphrag_utils_module.get_embed_cache = lambda *args, **kwargs: None
_graphrag_utils_module.set_embed_cache = lambda *args, **kwargs: None
_graphrag_utils_module.GraphChange = type("GraphChange", (), {})
_graphrag_utils_module.chat_limiter = types.SimpleNamespace(__aenter__=lambda self: None, __aexit__=lambda self, exc_type, exc, tb: None)
_raptor_module = types.ModuleType("rag.raptor")
_raptor_module.RecursiveAbstractiveProcessing4TreeOrganizedRetrieval = object
_raptor_module.RAPTOR_TREE_BUILDER = {}
_IMPORT_STUBS = {
    "api.db.services.pipeline_operation_log_service": _pipeline_module,
    "rag.graphrag.general.index": _graphrag_index_module,
    "rag.graphrag.utils": _graphrag_utils_module,
    "rag.raptor": _raptor_module,
    "scholarly": types.SimpleNamespace(scholarly=object()),
}
_INSERTED_IMPORT_STUBS = []
for _module_name, _module_stub in _IMPORT_STUBS.items():
    if _module_name not in sys.modules:
        sys.modules[_module_name] = _module_stub
        _INSERTED_IMPORT_STUBS.append(_module_name)

from rag.svr import task_executor

# The stubs are needed only while importing task_executor. Leaving them in the
# process makes later test modules observe fake GraphRAG/provider surfaces.
for _module_name in _INSERTED_IMPORT_STUBS:
    if sys.modules.get(_module_name) is _IMPORT_STUBS[_module_name]:
        del sys.modules[_module_name]


@pytest.fixture(autouse=True)
def _enabled_documents(monkeypatch):
    """run_vision_sidecar reads the document's enabled flag (invariant 183, F-V-1); unit tests
    must not reach the database. A test that needs a disabled document patches it itself."""
    monkeypatch.setattr(task_executor, "_document_disabled", lambda _doc_id: False)


@pytest.fixture(autouse=True)
def cleanup_asyncio_loop():
    yield
    try:
        loop = asyncio.get_event_loop_policy().get_event_loop()
        if not loop.is_running() and not loop.is_closed():
            loop.close()
    except RuntimeError:
        pass


def test_task_executor_import_exposes_default_consumer_name():
    assert task_executor.CONSUMER_NAME == "task_executor_0"


def test_artifact_enrichment_task_type_wiring():
    """Slice 1 guard T6: the enrichment task_type is a first-class pipeline type
    in BOTH VALID sets and maps to ARTIFACT_ENRICHMENT (never defaulting to
    PARSE, which would re-chunk the doc)."""
    from common.constants import (
        ARTIFACT_ENRICHMENT_TASK_TYPE,
        PipelineTaskType,
        VALID_PIPELINE_TASK_TYPES as VALID_CONSTANTS,
    )
    from api.db import VALID_PIPELINE_TASK_TYPES as VALID_APIDB

    assert PipelineTaskType.ARTIFACT_ENRICHMENT.value == "ArtifactEnrichment"
    assert ARTIFACT_ENRICHMENT_TASK_TYPE == "artifact_enrichment"
    # Both divergent copies must accept it or log/validation rejects the type.
    assert PipelineTaskType.ARTIFACT_ENRICHMENT in VALID_CONSTANTS
    assert PipelineTaskType.ARTIFACT_ENRICHMENT in VALID_APIDB
    # Explicit map entry -> not the PARSE default.
    mapped = task_executor.TASK_TYPE_TO_PIPELINE_TASK_TYPE[ARTIFACT_ENRICHMENT_TASK_TYPE]
    assert mapped == PipelineTaskType.ARTIFACT_ENRICHMENT
    assert mapped != PipelineTaskType.PARSE
    # Never route through the legacy "artifact" -> wiki alias.
    assert ARTIFACT_ENRICHMENT_TASK_TYPE != "artifact"


def test_parse_task_executor_args_accepts_legacy_positional_consumer_suffix():
    args = task_executor._parse_task_executor_args(["98d7581b5693_0"])

    assert args.type == "common"
    assert args.index == "98d7581b5693_0"
    assert args.consumer_name == "task_executor_98d7581b5693_0"


def test_parse_task_executor_args_preserves_flagged_saas_consumer_name():
    args = task_executor._parse_task_executor_args(["-i", "98d7581b5693_0", "-t", "common"])

    assert args.type == "common"
    assert args.index == "98d7581b5693_0"
    assert args.consumer_name == "task_executor_common_98d7581b5693_0"


def test_heartbeat_queue_name_tracks_task_type(monkeypatch):
    monkeypatch.setattr(task_executor, "TASK_TYPE", "graphrag")

    assert task_executor._heartbeat_queue_name() == "te.0.graphrag"


def test_executor_completion_writes_respect_a_concurrent_pause(monkeypatch):
    updates = []
    monkeypatch.setattr(task_executor, "has_canceled", lambda _task_id: False)
    monkeypatch.setattr(task_executor.TaskService, "update_progress", lambda task_id, info: updates.append((task_id, info)))
    monkeypatch.setattr(task_executor, "close_connection", lambda: None)

    task_executor.set_progress("task-1", prog=1.0, msg="done")

    assert updates[0][1]["progress"] == 1.0
    assert updates[0][1]["respect_stopped"] is True


@pytest.mark.asyncio
async def test_collect_rejects_a_durably_stopped_task_before_receipt(monkeypatch):
    class _Message:
        acked = False

        @staticmethod
        def get_message():
            return {"id": "paused-task", "doc_id": "fake-doc", "task_type": "graphrag"}

        def ack(self):
            self.acked = True

    message = _Message()
    monkeypatch.setattr(task_executor.settings, "get_svr_queue_names", lambda _task_type: ["te.0.graphrag"])
    monkeypatch.setattr(task_executor.REDIS_CONN, "queue_consumer", lambda *_args: message)
    monkeypatch.setattr(
        task_executor.TaskService,
        "get_by_id",
        lambda _task_id: (True, types.SimpleNamespace(progress=-1)),
    )
    monkeypatch.setattr(
        task_executor.TaskService,
        "get_task",
        lambda *_args, **_kwargs: pytest.fail("a stopped task must not be marked received"),
    )

    task, redis_message = await task_executor.collect()

    assert task is None
    assert redis_message is None
    assert message.acked is True


@pytest.mark.asyncio
async def test_do_handle_task_aborts_when_vision_indexing_fails(monkeypatch):
    progress_events = []
    cleanup_calls = []

    class _FakeEmbeddingBundle:
        def __init__(self, *_args, **_kwargs):
            pass

        @staticmethod
        def encode(_texts):
            return [[0.1, 0.2]], 0

    async def _fake_build_chunks(_task, _progress_callback):
        return [{"id": "chunk-1", "content_with_weight": "alpha"}], b"pdf-bytes"

    async def _fake_embedding(_chunks, _embedding_model, _parser_config, _progress_callback):
        return 5, 2

    async def _fake_insert_chunks(*_args, **_kwargs):
        return True

    async def _fake_resolve_vision_runtime(_task):
        return object(), None

    async def _fake_build_vision_points(*_args, **_kwargs):
        raise RuntimeError("vision boom")

    async def _fake_cleanup_partial_document_index(tenant_id, dataset_id, doc_id, *, vision_generation):
        cleanup_calls.append((tenant_id, dataset_id, doc_id, vision_generation))

    def _fake_set_progress(_task_id, _from_page, _to_page, prog=None, msg=""):
        progress_events.append((prog, msg))

    monkeypatch.setattr(task_executor, "LLMBundle", _FakeEmbeddingBundle)
    monkeypatch.setattr(task_executor, "resolve_model_config", lambda *_args, **_kwargs: {"id": 1})
    monkeypatch.setattr(task_executor, "get_vision_model_config_by_name", lambda *_args, **_kwargs: {"id": 1})
    monkeypatch.setattr(task_executor, "get_tenant_default_model_by_type", lambda *_args, **_kwargs: {"id": 1})
    monkeypatch.setattr(task_executor, "init_kb", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(task_executor, "build_chunks", _fake_build_chunks)
    monkeypatch.setattr(task_executor, "embedding", _fake_embedding)
    monkeypatch.setattr(task_executor, "insert_chunks", _fake_insert_chunks)
    monkeypatch.setattr(task_executor, "resolve_vision_runtime", _fake_resolve_vision_runtime)
    monkeypatch.setattr(task_executor, "build_vision_points", _fake_build_vision_points)
    monkeypatch.setattr(task_executor, "cleanup_partial_document_index", _fake_cleanup_partial_document_index)
    monkeypatch.setattr(task_executor, "set_progress", _fake_set_progress)
    monkeypatch.setattr(task_executor, "has_canceled", lambda *_args, **_kwargs: False)
    monkeypatch.setattr(task_executor.DocumentService, "increment_chunk_num", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(task_executor.DocumentService, "credit_task_chunks", lambda *_args, **_kwargs: None)
    # This test is about abort/cleanup behavior after a vision-indexing error.
    # The sidecar's production GC sweep can finalize unrelated pytest/asyncio
    # runtime resources before the injected failure path is asserted.
    monkeypatch.setattr(task_executor.gc, "collect", lambda: 0)

    task = {
        "id": "task-1",
        "task_type": "",
        "from_page": 0,
        "to_page": 0,
        "tenant_id": "tenant-1",
        "embd_id": "emb-1",
        "language": "English",
        "parser_config": {
            "enable_vision_rag": True,
            "vision_retrieval_id": "vision-1",
            "toc_extraction": False,
        },
        "kb_parser_config": {
            "enable_vision_rag": True,
            "vision_retrieval_id": "vision-1",
        },
        "llm_id": "chat-1",
        "kb_id": "kb-1",
        "doc_id": "doc-1",
        "name": "doc.pdf",
        "parser_id": "naive",
        "pagerank": 0,
        "type": "pdf",
        "location": "doc.pdf",
        "vision_generation": 5,
    }

    with pytest.raises(RuntimeError, match="vision boom"):
        await task_executor.do_handle_task(task)

    # RC-267 (N17): the executor's own cleanup acts on the task's stamped vision generation.
    assert cleanup_calls == [("tenant-1", "kb-1", "doc-1", 5)]
    assert any(msg == "Vision indexing failed: vision boom" for _prog, msg in progress_events)


@pytest.mark.asyncio
async def test_do_handle_task_indexes_unsupported_vision_doc_as_text_only(monkeypatch):
    progress_events = []

    class _FakeEmbeddingBundle:
        def __init__(self, *_args, **_kwargs):
            pass

        @staticmethod
        def encode(_texts):
            return [[0.1, 0.2]], 0

    async def _fake_build_chunks(_task, _progress_callback):
        return [{"id": "chunk-1", "content_with_weight": "alpha"}], b"epub-bytes"

    async def _fake_embedding(_chunks, _embedding_model, _parser_config, _progress_callback):
        return 5, 2

    async def _fake_insert_chunks(*_args, **_kwargs):
        return True

    async def _unexpected_vision_runtime(_task):
        raise AssertionError("unsupported EPUB must not resolve a vision runtime")

    async def _unexpected_vision_points(*_args, **_kwargs):
        raise AssertionError("unsupported EPUB must not build vision points")

    def _fake_set_progress(_task_id, _from_page, _to_page, prog=None, msg=""):
        progress_events.append((prog, msg))

    monkeypatch.setattr(task_executor, "LLMBundle", _FakeEmbeddingBundle)
    monkeypatch.setattr(task_executor, "resolve_model_config", lambda *_args, **_kwargs: {"id": 1})
    monkeypatch.setattr(task_executor, "get_vision_model_config_by_name", lambda *_args, **_kwargs: {"id": 1})
    monkeypatch.setattr(task_executor, "get_tenant_default_model_by_type", lambda *_args, **_kwargs: {"id": 1})
    monkeypatch.setattr(task_executor, "init_kb", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(task_executor, "build_chunks", _fake_build_chunks)
    monkeypatch.setattr(task_executor, "embedding", _fake_embedding)
    monkeypatch.setattr(task_executor, "insert_chunks", _fake_insert_chunks)
    monkeypatch.setattr(task_executor, "resolve_vision_runtime", _unexpected_vision_runtime)
    monkeypatch.setattr(task_executor, "build_vision_points", _unexpected_vision_points)
    monkeypatch.setattr(task_executor, "set_progress", _fake_set_progress)
    monkeypatch.setattr(task_executor, "has_canceled", lambda *_args, **_kwargs: False)
    monkeypatch.setattr(task_executor.DocumentService, "increment_chunk_num", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(task_executor.DocumentService, "credit_task_chunks", lambda *_args, **_kwargs: None)

    task = {
        "id": "task-1",
        "task_type": "",
        "from_page": 0,
        "to_page": 0,
        "tenant_id": "tenant-1",
        "embd_id": "emb-1",
        "language": "English",
        "parser_config": {
            "enable_vision_rag": True,
            "vision_retrieval_id": "vision-1",
            "toc_extraction": False,
        },
        "kb_parser_config": {
            "enable_vision_rag": True,
            "vision_retrieval_id": "vision-1",
        },
        "llm_id": "chat-1",
        "kb_id": "kb-1",
        "doc_id": "doc-1",
        "name": "book.epub",
        "parser_id": "naive",
        "pagerank": 0,
        "type": "doc",
        "location": "book.epub",
    }

    await task_executor.do_handle_task(task)

    assert any(
        "not available for .epub files" in msg and "indexed text-only" in msg
        for _prog, msg in progress_events
    )
    assert any(msg.startswith("Task done") for _prog, msg in progress_events)


@pytest.mark.asyncio
async def test_build_vision_points_raises_when_chunks_reference_pages_but_render_empty(monkeypatch):
    """Fail-closed contract: if `_render_vision_units` returns empty but
    chunks reference pages, indexing must fail rather than committing
    region-only output. Without this, retrieval-side derived page-context
    image_ids resolve to NoSuchKey for every region from this document."""

    async def _empty_renderer(_binary, _task):
        return []

    async def _inline_thread_pool_exec(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    monkeypatch.setattr(task_executor, "thread_pool_exec", _inline_thread_pool_exec)
    monkeypatch.setattr(task_executor, "_render_vision_units", lambda _binary, _task: ([], {}))

    chunks = [
        {"id": "c1", "page_num_int": [186], "position_int": [(186, 0, 0, 0, 0)]},
        {"id": "c2", "page_num_int": [72], "position_int": [(72, 0, 0, 0, 0)]},
    ]
    task = {"doc_id": "f9478b05a1cf759d821e6dc2856ab2d4", "kb_id": "kb-1", "tenant_id": "t1", "type": "pdf"}

    with pytest.raises(RuntimeError, match=r"no page units"):
        await task_executor.build_vision_points(task, b"pdf-bytes", chunks, vision_model=object(), sparse_model=None)


@pytest.mark.asyncio
async def test_build_vision_points_passes_through_when_no_chunks(monkeypatch):
    """The fail-closed check only fires when chunks reference pages. An empty
    chunks list (e.g. a vision-only flow that recovered no parser content)
    must not trip the new guard."""

    monkeypatch.setattr(task_executor, "_render_vision_units", lambda _binary, _task: ([], {}))

    async def _empty_load(*_args, **_kwargs):
        return [], set()

    async def _empty_region(*_args, **_kwargs):
        return []

    monkeypatch.setattr(task_executor, "_load_structural_region_vision_units", _empty_load)
    monkeypatch.setattr(task_executor, "_load_region_vision_units", _empty_region)

    task = {"doc_id": "doc-1", "kb_id": "kb-1", "tenant_id": "t1", "type": "pdf"}
    result = await task_executor.build_vision_points(task, b"pdf-bytes", chunks=[], vision_model=object(), sparse_model=None)
    assert result == []


async def test_cleanup_partial_document_index_leaves_task_rows_for_settle_purge(monkeypatch):
    """PINNING (2026-07-02, revised same day): the mid-flight cleanup must NOT
    delete task rows. _sync_progress needs them to settle the doc and run the
    doc-level purge (which catches late sibling inserts, zeroes chunk_num, and
    owns the reuse invalidation once all tasks settled). Deleting rows here
    starved that backstop — observed live: 90 vision points leaked and
    chunk_num stayed at 358 because the settle purge could never fire. Reuse
    safety is owned by the vision gate in task_service.queue_tasks instead."""
    from api.db.services.task_service import TaskService

    deleted_filters = []
    stamped = []
    monkeypatch.setattr(task_executor.DocumentService, "delete_chunk_images", lambda _doc, _tid, *, generation: stamped.append(("images", generation)))
    monkeypatch.setattr(task_executor.DocumentService, "delete_vision_points_by_doc_id", lambda *_a, **k: stamped.append(("points", k["generation"])))
    monkeypatch.setattr(task_executor.DocMetadataService, "delete_document_metadata", lambda *_a, **_k: True)
    monkeypatch.setattr(
        task_executor.settings,
        "docStoreConn",
        types.SimpleNamespace(delete=lambda *_a, **_k: None),
        raising=False,
    )
    monkeypatch.setattr(TaskService, "filter_delete", lambda filters: deleted_filters.append(filters))

    await task_executor.cleanup_partial_document_index("tenant-1", "kb-1", "doc-1", vision_generation=4)

    assert deleted_filters == [], "mid-flight cleanup must NOT drop task rows — the settle purge needs them to fire"
    # RC-267 (N17): both vision deletes name the task's stamp, not the dataset's current generation.
    assert stamped == [("images", 4), ("points", 4)]


def test_hard_ingestion_failure_cancels_siblings_without_writing_their_terminal_state(monkeypatch):
    """Cancellation markers stop sibling writers; their own worker/collector
    settles their SQL rows, so `_sync_progress` can observe the real drain.
    """
    from api.db.services import task_service

    markers = []
    progress_updates = []

    class _TaskModel:
        @staticmethod
        def get_by_id(_task_id):
            return types.SimpleNamespace(id="active", doc_id="doc-1", task_type="dataflow")

    monkeypatch.setattr(task_executor.TaskService, "model", _TaskModel)
    monkeypatch.setattr(
        task_executor.TaskService,
        "query",
        lambda **_kwargs: [types.SimpleNamespace(id="active"), types.SimpleNamespace(id="sibling")],
    )
    monkeypatch.setattr(
        task_service,
        "REDIS_CONN",
        types.SimpleNamespace(
            set=lambda key, value, **_kwargs: markers.append((key, value)),
            delete=lambda _key: None,
        ),
    )
    monkeypatch.setattr(task_executor, "has_canceled", lambda _task_id: False)
    monkeypatch.setattr(
        task_executor.TaskService,
        "update_progress",
        lambda task_id, info: progress_updates.append((task_id, info)),
    )

    task_executor.set_progress("active", prog=-1, msg="parse failed")

    assert ("active-cancel", "x") in markers
    assert ("sibling-cancel", "x") in markers
    # The active worker alone writes its terminal status.  Siblings retain
    # their current rows until they acknowledge cancellation at the drain.
    assert len(progress_updates) == 1
    assert progress_updates[0][0] == "active"
    assert progress_updates[0][1]["progress"] == -1
    assert progress_updates[0][1]["respect_stopped"] is True
    assert "[ERROR]parse failed" in progress_updates[0][1]["progress_msg"]


def test_effective_vision_parser_config_propagates_kb_quantization_and_pool():
    """Regression (F16 review #1): vision_quantization / vision_token_pool are
    KB(dataset)-level settings; they MUST be in the KB->doc merge set so a doc
    whose own parser_config lacks them still resolves the dataset setting at index
    time. Otherwise the collection is built unquantized/unpooled while search
    rescores — a silent per-dataset no-op."""
    from rag.utils.vision_rag import vision_quantization, vision_token_pool

    task = {
        "parser_config": {},  # doc-level lacks the keys
        "kb_parser_config": {
            "vision_quantization": "binary",
            "vision_token_pool": "mean_4",
        },
    }
    eff = task_executor._effective_vision_parser_config(task)
    assert eff["vision_quantization"] == "binary"
    assert eff["vision_token_pool"] == "mean_4"
    assert vision_quantization(eff) == "binary"
    assert vision_token_pool(eff) == "mean_4"


def test_effective_vision_parser_config_doc_optout_wins_over_kb():
    """Per-document skip-vision backdoor: an explicit doc-level
    enable_vision_rag=False must win over the KB toggle (opt-out), so a single
    document can be ingested text-only in a vision-enabled dataset."""
    task = {
        "parser_config": {"enable_vision_rag": False},
        "kb_parser_config": {"enable_vision_rag": True},
    }
    eff = task_executor._effective_vision_parser_config(task)
    assert eff["enable_vision_rag"] is False


def test_effective_vision_parser_config_doc_cannot_force_vision_on():
    """Opt-out only: a document cannot force vision ON when the KB has it OFF —
    the KB stays the single source of truth for enabling vision."""
    task = {
        "parser_config": {"enable_vision_rag": True},
        "kb_parser_config": {"enable_vision_rag": False},
    }
    eff = task_executor._effective_vision_parser_config(task)
    assert eff["enable_vision_rag"] is False


def test_render_vision_units_is_all_or_nothing_on_any_page_failure(monkeypatch):
    """No partial tolerance: ANY page that fails to render fails the whole vision
    task (the outer handler then runs cleanup). One render failure among several
    must raise, not silently skip the page."""
    import rag.utils.pdf_render_isolated as pri

    def _fake_render(binary, from_page=0, to_page=None, dpi=144, *, sideways_dpi=None, with_geometry=False):
        # 1 page rendered OK, 2 attempted, 1 failed -> PARTIAL failure
        return ([(1, b"\x89PNG", "text")], 2, [(2, "render boom")], {})

    monkeypatch.setattr(pri, "render_pdf_pages_isolated", _fake_render)

    task = {
        "doc_id": "doc-1", "kb_id": "kb-1", "tenant_id": "t1", "type": "pdf",
        "from_page": 0, "to_page": 2, "parser_config": {}, "kb_parser_config": {},
    }
    with pytest.raises(RuntimeError, match="all-or-nothing"):
        task_executor._render_vision_units(b"pdf-bytes", task)


@pytest.mark.p1
def test_positions_bbox_pads_extreme_aspect_ratio():
    # Regression (2026-07-03 reparse failure): a 1620x8 rule block produced an
    # aspect ratio ~202 crop; the jina/Qwen2-VL encoder hard-rejects >=200 and
    # the vision fail-closed contract cancelled the whole book. The bbox must
    # be padded on its short side, never dropped.
    positions = [(5, 24, 1644, 100, 108)]  # w=1620, h=8 → ratio 202.5 pre-pad
    bbox = task_executor._positions_bbox(positions, scale=1.0, page_size=(1700, 2200))
    left, top, right, bottom = bbox
    width, height = right - left, bottom - top
    assert width / height < 200
    assert height >= width / 199 - 1


@pytest.mark.p1
def test_positions_bbox_pads_tall_thin_crop_within_page():
    positions = [(5, 100, 106, 24, 2176)]  # w=6, h=2152 pre-margin
    bbox = task_executor._positions_bbox(positions, scale=1.0, page_size=(1700, 2200))
    left, top, right, bottom = bbox
    width, height = right - left, bottom - top
    assert height / width < 200
    assert 0 <= left and right <= 1700


@pytest.mark.p1
def test_positions_bbox_normal_crop_unchanged():
    positions = [(5, 100, 500, 100, 400)]
    bbox = task_executor._positions_bbox(positions, scale=1.0, page_size=(1700, 2200))
    assert bbox == (76, 76, 524, 424)  # only the existing 24px margin applied


@pytest.mark.p1
def test_pad_image_to_aspect_limit_pads_stored_slivers():
    # Regression (reparse attempt 3): a parser-extracted STORED image with
    # ratio 202.5 bypassed the bbox guard entirely — padding must happen at
    # the encoder handoff for every unit image.
    from PIL import Image

    sliver = Image.new("RGB", (1620, 8), (0, 0, 0))
    padded = task_executor._pad_image_to_aspect_limit(sliver)
    w, h = padded.size
    assert w / h < 200
    assert w == 1620  # long side untouched
    tall = Image.new("RGB", (8, 1620), (0, 0, 0))
    padded_tall = task_executor._pad_image_to_aspect_limit(tall)
    assert padded_tall.size[1] / padded_tall.size[0] < 200


@pytest.mark.p1
def test_pad_image_to_aspect_limit_noop_for_normal_images():
    from PIL import Image

    normal = Image.new("RGB", (800, 600))
    assert task_executor._pad_image_to_aspect_limit(normal) is normal


@pytest.mark.p1
def test_pad_unit_images_in_place():
    from PIL import Image

    units = [
        {"id": "u1", "image": Image.new("RGB", (1620, 8))},
        {"id": "u2", "image": None},
        {"id": "u3"},
    ]
    task_executor._pad_unit_images_to_aspect_limit(units)
    w, h = units[0]["image"].size
    assert w / h < 200


@pytest.mark.p1
def test_visual_block_gate():
    # R5 leg 2: only visual element types get their own crop unit; text blocks
    # stay metadata-only (the 7x unit-explosion fix, 2026-07-03).
    assert task_executor._is_visual_block({"layout": "caption"})
    assert task_executor._is_visual_block({"layout": "Table"})
    assert task_executor._is_visual_block({"layout": "formula"})
    assert not task_executor._is_visual_block({"layout": "text"})
    assert not task_executor._is_visual_block({"layout": "section_header"})
    assert not task_executor._is_visual_block({"layout": ""})
    assert not task_executor._is_visual_block({})


class _CapacityLimitedVisionModel:
    """Encodes vision batches up to ``limit`` images; larger batches raise."""

    def __init__(self, limit):
        self.limit = limit
        self.calls = []

    def encode_visual_pages(self, images):
        self.calls.append(len(images))
        if len(images) > self.limit:
            raise RuntimeError("500 Server Error: CUDA OOM")
        return [[[0.1, 0.2]] for _ in images], len(images)


def _patch_ladder_plumbing(monkeypatch):
    """Bypass thread-pool/loop machinery so the ladder logic runs hermetically
    (native async tests — asyncio.run inside sync tests trips the suite's
    shared-loop state under pytest-asyncio auto mode)."""
    import asyncio as aio

    orig_sleep = aio.sleep

    async def fast_sleep(*_a):
        await orig_sleep(0)

    async def direct_exec(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    monkeypatch.setattr(task_executor.asyncio, "sleep", fast_sleep)
    monkeypatch.setattr(task_executor, "thread_pool_exec", direct_exec)


@pytest.mark.p1
async def test_visual_batch_splits_on_persistent_failure(monkeypatch):
    _patch_ladder_plumbing(monkeypatch)
    model = _CapacityLimitedVisionModel(limit=2)
    vectors = await task_executor._encode_visual_batch_resilient(model, [object()] * 6)
    assert len(vectors) == 6  # order/count preserved through the split tree
    assert max(model.calls) == 6 and 2 in model.calls


@pytest.mark.p1
async def test_visual_single_image_failure_surfaces(monkeypatch):
    _patch_ladder_plumbing(monkeypatch)
    model = _CapacityLimitedVisionModel(limit=0)
    with pytest.raises(RuntimeError):
        await task_executor._encode_visual_batch_resilient(model, [object()])
    assert len(model.calls) == 5  # extended single-image attempts


@pytest.mark.p1
def test_textual_only_pages_classification():
    import json as _json

    def _chunk_with_blocks(blocks, img_id=None, positions=None):
        c = {"source_blocks_json": _json.dumps(blocks)}
        if img_id:
            c["img_id"] = img_id
            c["position_int"] = positions or []
        return c

    chunks = [
        # page 10: only textual blocks → textual
        _chunk_with_blocks([{"id": "b0", "text": "prose", "layout": "text", "positions": [(10, 1, 2, 3, 4)]}]),
        # page 11: has a caption block → visual
        _chunk_with_blocks([{"id": "b1", "text": "Fig. 1 x", "layout": "caption", "positions": [(11, 1, 2, 3, 4)]}]),
        # page 12: textual block BUT a FIGURE chunk (doc_type image) touches it → visual
        _chunk_with_blocks([{"id": "b2", "text": "prose", "layout": "text", "positions": [(12, 1, 2, 3, 4)]}]),
        {"img_id": "img-1", "doc_type_kwd": "image", "position_int": [(12, 5, 6, 7, 8)]},
        # page 14: textual block + prose chunk with a PROVENANCE crop (img_id
        # but no visual doc_type) → still textual (the 2026-07-05 finding:
        # docling attaches crops to ordinary prose chunks)
        _chunk_with_blocks([{"id": "b3", "text": "prose", "layout": "text", "positions": [(14, 1, 2, 3, 4)]}], img_id="crop-1", positions=[(14, 5, 6, 7, 8)]),
        # page 13: no block coverage at all → excluded (fail-open)
    ]
    textual = task_executor._textual_only_pages(chunks)
    assert 10 in textual
    assert 11 not in textual
    assert 12 not in textual
    assert 13 not in textual
    assert 14 in textual  # provenance crop must not mark the page visual


@pytest.mark.p1
def test_adaptive_scope_toggle_default_off():
    from rag.utils.vision_rag import vision_adaptive_scope

    assert vision_adaptive_scope(None) is False
    assert vision_adaptive_scope({}) is False
    assert vision_adaptive_scope({"vision_adaptive_scope": True}) is True


@pytest.mark.parametrize("kind, artifact, expected", [
    ("native", "", False), ("ocr", "", True), ("mixed", "", True),
    ("unknown", "", True), ("native", "image", True),
    ("native", "table", True), ("native", "formula", True),
])
def test_region_preview_does_not_override_measured_provenance(kind, artifact, expected):
    chunk = {"id": "c", "img_id": "kb-preview", "position_int": [(1, 0, 100, 0, 100)],
             "doc_type_kwd": artifact, "source_region_provenance": {"kind": kind}}
    assert bool(task_executor._region_chunk_candidates([chunk])) is expected


@pytest.mark.parametrize("adaptive", [False, True])
async def test_build_vision_points_native_prose_is_excluded_with_either_scope_setting(monkeypatch, adaptive):
    from PIL import Image
    from rag.utils import vision_provenance

    async def execute(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    monkeypatch.setattr(task_executor, "thread_pool_exec", execute)
    monkeypatch.setattr(task_executor, "_render_vision_units", lambda *_: ([(1, Image.new("RGB", (200, 200)), "vision_page", "native")], {}))
    monkeypatch.setattr(vision_provenance, "inspect_pdf_regions", lambda *_: {1: {
        "status": "measured", "glyphs": [((10, 10, 20, 20), 0)], "images": []}})
    chunk = {"id": "c", "img_id": "kb-preview", "position_int": [(1, 0, 100, 0, 100)],
             "content_with_weight": "native", "page_num_int": [1]}
    task = {"doc_id": "d", "type": task_executor.FileType.PDF.value,
            "parser_config": {"vision_adaptive_scope": adaptive}}
    points = await task_executor.build_vision_points(task, b"source", [chunk], object(), None)
    assert points == []
    assert chunk["source_region_provenance"]["kind"] == "native"


@pytest.mark.parametrize("mode, expected", [(0, {1}), (3, set()), (7, set())])
def test_native_prose_with_artifact_page_is_context_only(mode, expected):
    page = {1: {"status": "measured", "glyphs": [((10, 10, 20, 20), mode)], "images": [(100, 100, 150, 150)]}}
    chunks = [
        {"id": "text", "position_int": [(1, 0, 50, 0, 50)]},
        {"id": "image", "doc_type_kwd": "image", "position_int": [(1, 100, 150, 100, 150)]},
    ]
    assert task_executor._native_prose_context_pages(chunks, page, {1}) == expected
    assert task_executor._native_prose_context_pages(chunks, {}, {1}) == set()


def test_unlocated_prose_blocks_context_only_claim_until_page_ownership_is_known():
    pages = {page: {"status": "measured", "glyphs": [((10, 10, 20, 20), 0)], "images": []} for page in (1, 2)}
    native = [{"position_int": [(page, 0, 50, 0, 50)]} for page in (1, 2)]
    orphan = {"content_with_weight": "Unlocated prose may belong to either page"}
    assert task_executor._native_prose_context_pages(native + [orphan], pages, {1, 2}) == set()
    # Once the parser supplies explicit page ownership, only that page remains
    # unresolved. No geometry or textual proximity is guessed.
    orphan["page_num_int"] = [1]
    assert task_executor._native_prose_context_pages(native + [orphan], pages, {1, 2}) == {2}


@pytest.mark.parametrize("malformed", [None, 3, "bad", [], [1], ["bad", 1, 2, 3, 4], [1, None, 2, 3, 4]])
def test_malformed_source_positions_are_unknown_not_native_or_exception(malformed):
    import json

    pages = {1: {"status": "measured", "glyphs": [((10, 10, 20, 20), 0)], "images": []}}
    native = {"position_int": [(1, 0, 50, 0, 50)]}
    uncertain = {"page_num_int": [1], "source_blocks_json": json.dumps([
        {"id": "uncertain", "layout": "text", "text": "Unknown source geometry", "positions": [malformed]},
    ])}
    assert task_executor._native_prose_context_pages([native, uncertain], pages, {1}) == set()


@pytest.mark.parametrize("positions", [3, "bad", {"unexpected": 1}, None, [[1, 0, 50, 0, 50], [1]]])
def test_malformed_source_position_container_is_unknown(positions):
    import json

    pages = {1: {"status": "measured", "glyphs": [((10, 10, 20, 20), 0)], "images": []}}
    native = {"position_int": [(1, 0, 50, 0, 50)]}
    uncertain = {"page_num_int": [1], "source_blocks_json": json.dumps([
        {"layout": "text", "text": "Unknown geometry", "positions": positions},
    ])}
    assert task_executor._native_prose_context_pages([native, uncertain], pages, {1}) == set()


def test_valid_boxes_survive_without_erasing_malformed_sibling_uncertainty():
    chunk = {"source_blocks_json": [{"text": "Partially located", "layout": "text",
                                      "positions": [[1, 0, 50, 0, 50], [1]]}]}
    block = task_executor._parse_chunk_source_blocks(chunk)[0]
    assert block["positions"] == [(1, 0, 50, 0, 50)]
    assert block["positions_unresolved"] is True


@pytest.mark.parametrize("adaptive", [False, True])
@pytest.mark.parametrize("unknown_pages, expected_pages", [([1], {1}), (None, {1, 2})])
async def test_actual_sidecar_retains_unknown_prose_on_native_pages(monkeypatch, adaptive, unknown_pages, expected_pages):
    import numpy as np
    from PIL import Image
    from rag.utils import vision_provenance

    async def execute(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    async def encode(_model, images, **_kwargs):
        return [np.array([[1.0, 2.0]]) for _ in images]

    async def store_image(payload, _storage, identifier, kb):
        payload["img_id"] = f"{kb}-{identifier}"
        payload.pop("image").close()

    model = types.SimpleNamespace(pool_multivector_toolkit=lambda vector, **_: np.mean(vector, axis=0))

    async def runtime(_task):
        return model, None

    inserted = []
    monkeypatch.setattr(task_executor, "thread_pool_exec", execute)
    monkeypatch.setattr(task_executor, "_render_vision_units", lambda *_: ([
        (page, Image.new("RGB", (100, 100)), "vision_page", "Native page") for page in (1, 2)], {}))
    monkeypatch.setattr(vision_provenance, "inspect_pdf_regions", lambda *_: {
        page: {"status": "measured", "glyphs": [((10, 10, 20, 20), 0)], "images": []} for page in (1, 2)})
    monkeypatch.setattr(task_executor, "_encode_visual_batch_resilient", encode)
    monkeypatch.setattr(task_executor, "image2id", store_image)
    monkeypatch.setattr(task_executor, "vision_use_toolkit", lambda *_: False)
    monkeypatch.setattr(task_executor, "pool_multivector_tokens", lambda vector, _pool: vector)
    monkeypatch.setattr(task_executor, "resolve_vision_runtime", runtime)
    monkeypatch.setattr(task_executor, "has_canceled", lambda *_: False)
    monkeypatch.setattr(task_executor.gc, "collect", lambda: 0)
    monkeypatch.setattr(task_executor.settings, "STORAGE_IMPL", types.SimpleNamespace(get=lambda *_: b"", put=lambda *_a, **_kw: None))
    monkeypatch.setattr(task_executor.settings, "docStoreConn", types.SimpleNamespace(insert=lambda points, *_: inserted.extend(points)))
    chunks = [{"id": f"native-{page}", "page_num_int": [page], "position_int": [(page, 0, 50, 0, 50)],
               "content_with_weight": "Native prose"} for page in (1, 2)]
    unknown = {"id": "unknown", "content_with_weight": "Prose with unknown source geometry"}
    if unknown_pages is not None:
        unknown["page_num_int"] = unknown_pages
    chunks.append(unknown)
    task = {"id": "task", "doc_id": "doc", "name": "source.pdf", "kb_id": "kb", "tenant_id": "tenant", "vision_generation": 0,
            "type": task_executor.FileType.PDF.value,
            "parser_config": {"vision_adaptive_scope": adaptive, "vision_search_stages": 2}}
    await task_executor.run_vision_sidecar(task, b"source", chunks, lambda *a, **k: None,
        task_tenant_id="tenant", task_dataset_id="kb", task_doc_id="doc", inserted_text_chunks=False)
    assert unknown["source_region_provenance"]["kind"] == "unknown"
    assert {point["page_num_int"][0] for point in inserted} == expected_pages
    assert all(not point["vision_context_only_b"] for point in inserted)


@pytest.mark.parametrize("kind, artifact, adaptive, valid", [
    ("native", "", False, True), ("native", "", True, True),
    ("unknown", "", True, False), ("ocr", "", True, False),
    ("native", "image", True, False),
])
async def test_sidecar_empty_result_requires_positive_native_proof(monkeypatch, kind, artifact, adaptive, valid):
    async def runtime(_task):
        return object(), None

    async def build(*args):
        return []

    monkeypatch.setattr(task_executor, "resolve_vision_runtime", runtime)
    monkeypatch.setattr(task_executor, "build_vision_points", build)
    monkeypatch.setattr(task_executor.gc, "collect", lambda: 0)
    task = {"doc_id": "d", "type": "pdf", "parser_config": {"vision_adaptive_scope": adaptive}}
    chunks = [{"source_region_provenance": {"kind": kind}, "doc_type_kwd": artifact}]
    operation = task_executor.run_vision_sidecar(task, b"pdf", chunks, lambda *a, **k: None,
        task_tenant_id="t", task_dataset_id="kb", task_doc_id="d", inserted_text_chunks=False)
    if valid:
        await operation
    else:
        with pytest.raises(RuntimeError, match="no vision points"):
            await operation


@pytest.mark.p1
async def test_reflowable_stored_images_become_region_units(monkeypatch):
    # Adaptive-scope leg B: an EPUB/DOC chunk's stored embedded image becomes a
    # region vision unit keyed to the SAME pseudo-page as its sibling text, so
    # cluster selection groups text+figure of the same doc together.
    from PIL import Image

    async def fake_exec(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    monkeypatch.setattr(task_executor, "thread_pool_exec", fake_exec)
    monkeypatch.setattr(task_executor, "id2image", lambda img_id, getter: Image.new("RGB", (300, 200)))

    class _FakeStorage:
        def get(self, *a, **k):
            return b""

    monkeypatch.setattr(task_executor.settings, "STORAGE_IMPL", _FakeStorage())
    chunks = [
        {"id": "ck-img", "img_id": "kb-imgA", "position_int": [(7, 1, 2, 3, 4)], "content_with_weight": "figure caption text"},
        {"id": "ck-text", "content_with_weight": "sibling prose"},
    ]
    units = await task_executor._load_region_vision_units({"doc_id": "d1"}, chunks, set())
    assert len(units) == 1
    unit = units[0]
    assert unit["page_num_int"] == [7]  # pseudo-page consistency with the text sibling
    assert unit[task_executor.VISION_SOURCE_CHUNK_IDS_FIELD] == ["ck-img"]


def _artifact_companion_fixture():
    return {
        "artifact_label": "Actual introducing paragraph",
        "artifact_relation": "introducing_paragraph",
        "artifact_relation_ver": 4,
        "artifact_boundary_json": '[{"rule":"source_order","owner_ref":"#/texts/1"}]',
        "display_img_id": "kb-canonical.display.v1",
        "display_position_int": [[1, 10, 100, 10, 30], [1, 10, 100, 40, 100]],
    }


async def test_stored_region_preserves_all_companions_and_canonical_evidence(monkeypatch):
    from PIL import Image

    async def execute(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    monkeypatch.setattr(task_executor, "thread_pool_exec", execute)
    monkeypatch.setattr(task_executor, "id2image", lambda *_: Image.new("RGB", (90, 60)))
    monkeypatch.setattr(task_executor.settings, "STORAGE_IMPL", types.SimpleNamespace(get=lambda *_: b""))
    companions = _artifact_companion_fixture()
    chunk = {"id": "canonical", "img_id": "kb-canonical", "doc_type_kwd": "table",
             "position_int": [(1, 10, 100, 40, 100)], "content_with_weight": "Canonical table OCR",
             "content_ltks": "canonical tokens", **companions}
    units = await task_executor._load_region_vision_units({"doc_id": "doc"}, [chunk])
    assert len(units) == 1
    unit = units[0]
    assert {key: unit[key] for key in companions} == companions
    for key in ("img_id", "position_int", "content_with_weight", "content_ltks", "doc_type_kwd"):
        assert unit[key] == chunk[key]
    unit["image"].close()


# Invariant 208: a portrait, unrotated, uncropped page with horizontal lines; parser positions map onto its render.
_FRAME_PAGE_GEOMETRY = {"mediabox": [0.0, 0.0, 612.0, 792.0], "cropbox": None, "rotate": 0, "sideways": False}


async def test_full_vision_builder_preserves_owned_companions_without_parent_leakage(monkeypatch):
    import json
    import numpy as np
    from PIL import Image
    from rag.utils import vision_provenance

    async def execute(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    async def encode(_model, images, **_kwargs):
        return [np.array([[1.0, 2.0], [3.0, 4.0]]) for _ in images]

    writes = []

    async def store_image(payload, _storage, identifier, kb):
        writes.append(identifier)
        payload["img_id"] = f"{kb}-{identifier}"
        payload.pop("image").close()

    monkeypatch.setattr(task_executor, "thread_pool_exec", execute)
    monkeypatch.setattr(task_executor, "_render_vision_units", lambda *_: ([(1, Image.new("RGB", (400, 400)), "vision_page", "Page OCR")], {1: _FRAME_PAGE_GEOMETRY}))
    monkeypatch.setattr(vision_provenance, "inspect_pdf_regions", lambda *_: {})
    monkeypatch.setattr(task_executor, "id2image", lambda *_: Image.new("RGB", (90, 60)))
    monkeypatch.setattr(task_executor, "_encode_visual_batch_resilient", encode)
    monkeypatch.setattr(task_executor, "image2id", store_image)
    monkeypatch.setattr(task_executor, "vision_use_toolkit", lambda *_: False)
    monkeypatch.setattr(task_executor, "pool_multivector_tokens", lambda vector, _pool: vector)
    monkeypatch.setattr(task_executor.settings, "STORAGE_IMPL", types.SimpleNamespace(get=lambda *_: b"", put=lambda *_a, **_kw: None))
    monkeypatch.setattr(task_executor.settings, "docStoreConn", types.SimpleNamespace())
    companions = _artifact_companion_fixture()
    canonical = {"id": "canonical", "img_id": "kb-canonical", "doc_type_kwd": "table",
                 "page_num_int": [1], "position_int": [(1, 10, 100, 40, 100)],
                 "content_with_weight": "Canonical table OCR", "content_ltks": "canonical tokens", **companions}
    parent = {"id": "parent", "img_id": "kb-parent", "content_with_weight": "Unrelated parent paragraphs",
              "page_num_int": [1], "position_int": [(1, 150, 350, 120, 350)], **companions,
              "source_blocks_json": json.dumps([{"id": "caption", "layout": "caption", "text": "Child OCR",
                                                   "positions": [[1, 170, 310, 150, 180]]}])}
    task = {"id": "task", "doc_id": "doc", "kb_id": "kb", "tenant_id": "tenant", "name": "source.pdf", "vision_generation": 0,
            "type": task_executor.FileType.PDF.value, "parser_config": {"vision_search_stages": 2}}
    model = types.SimpleNamespace(pool_multivector_toolkit=lambda vector, **_: np.mean(vector, axis=0))
    points = await task_executor.build_vision_points(task, b"source bytes", [canonical, parent], model, None)
    assert len(points) == 3
    regions = {point.get(task_executor.VISION_REGION_CHUNK_ID_FIELD): point for point in points}
    owned = regions["canonical"]
    assert {key: owned[key] for key in companions} == companions
    for key in ("img_id", "position_int", "content_with_weight", "content_ltks", "doc_type_kwd"):
        assert owned[key] == canonical[key]
    child = regions["parent::caption::1"]
    assert child["content_with_weight"] == "Child OCR"
    assert child["position_int"] == [(1, 170, 310, 150, 180)]
    assert child["img_id"] != parent["img_id"]
    assert not set(companions).intersection(child)
    page = regions[None]
    assert page[task_executor.VISION_SCOPE_FIELD] == task_executor.VISION_SCOPE_PAGE
    assert not set(companions).intersection(page)
    assert owned["id"] not in writes
    assert set(writes) == {child["id"], page["id"]}


@pytest.mark.parametrize("path, rendered, stored", [
    ("plain", (300, 500), (300, 500)),
    ("autocropped", (300, 500), (220, 410)),
    ("aspect-padded", (4, 1000), (6, 1000)),
])
async def test_only_a_page_point_stores_its_encoder_image_size_inv206(monkeypatch, path, rendered, stored):
    """Invariant 206 (RC-28): patch grounding needs the size of the page image the point stores and encodes, after
    autocrop and aspect padding replaced the render. A region (own img_id) and a structural child crop are no page
    grid and carry none."""
    import json
    import numpy as np
    from PIL import Image
    from rag.utils import vision_provenance

    async def execute(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    encoded_sizes = []

    async def encode(_model, images, **_kwargs):
        encoded_sizes.extend(image.size for image in images)
        return [np.array([[1.0, 2.0], [3.0, 4.0]]) for _ in images]

    stored_sizes = {}

    async def store_image(payload, _storage, identifier, kb):
        payload["img_id"] = f"{kb}-{identifier}"
        image = payload.pop("image")
        stored_sizes[identifier] = image.size
        image.close()

    monkeypatch.setattr(task_executor, "thread_pool_exec", execute)
    monkeypatch.setattr(task_executor, "_render_vision_units", lambda *_: ([(1, Image.new("RGB", rendered), "vision_page", "Page OCR")], {1: _FRAME_PAGE_GEOMETRY}))
    monkeypatch.setattr(vision_provenance, "inspect_pdf_regions", lambda *_: {})
    monkeypatch.setattr(task_executor, "id2image", lambda *_: Image.new("RGB", (90, 60)))
    monkeypatch.setattr(task_executor, "_encode_visual_batch_resilient", encode)
    monkeypatch.setattr(task_executor, "image2id", store_image)
    monkeypatch.setattr(task_executor, "vision_use_toolkit", lambda *_: False)
    monkeypatch.setattr(task_executor, "pool_multivector_tokens", lambda vector, _pool: vector)
    monkeypatch.setattr(task_executor.settings, "STORAGE_IMPL", types.SimpleNamespace(get=lambda *_: b"", put=lambda *_a, **_kw: None))
    monkeypatch.setattr(task_executor.settings, "docStoreConn", types.SimpleNamespace())
    if path == "autocropped":
        def autocrop(units, _config):
            for unit in units:
                if unit[task_executor.VISION_SCOPE_FIELD] == task_executor.VISION_SCOPE_PAGE:
                    unit["image"] = unit["image"].crop((40, 30, 260, 440))

        monkeypatch.setattr(task_executor, "vision_use_toolkit", lambda *_: True)
        monkeypatch.setattr(task_executor, "is_toolkit_available", lambda: True)
        monkeypatch.setattr(task_executor, "_autocrop_vision_units", autocrop)
    region = {"id": "region", "img_id": "kb-region", "doc_type_kwd": "table", "page_num_int": [1],
              "position_int": [(1, 10, 100, 40, 100)], "content_with_weight": "Table OCR", "content_ltks": "table"}
    parent = {"id": "parent", "img_id": "kb-parent", "content_with_weight": "Paragraphs", "page_num_int": [1],
              "position_int": [(1, 150, 290, 120, 350)],
              # In points; the 144-dpi render (2 px per point) holds it inside the 300 x 500 page.
              "source_blocks_json": json.dumps([{"id": "caption", "layout": "caption", "text": "Child OCR",
                                                   "positions": [[1, 60, 120, 100, 130]]}])}
    task = {"id": "task", "doc_id": "doc", "kb_id": "kb", "tenant_id": "tenant", "name": "source.pdf", "vision_generation": 0,
            "type": task_executor.FileType.PDF.value, "parser_config": {"vision_search_stages": 2}}
    model = types.SimpleNamespace(pool_multivector_toolkit=lambda vector, **_: np.mean(vector, axis=0))
    points = await task_executor.build_vision_points(task, b"source bytes", [region, parent], model, None)
    by_region = {point.get(task_executor.VISION_REGION_CHUNK_ID_FIELD): point for point in points}
    page = by_region[None]
    assert page[task_executor.VISION_SCOPE_FIELD] == task_executor.VISION_SCOPE_PAGE
    assert (page["image_width"], page["image_height"]) == stored == stored_sizes[page["id"]] == encoded_sizes[0]
    assert type(page["image_width"]) is int and type(page["image_height"]) is int
    crops = [point for point in points if point is not page]
    assert by_region["region"] in crops
    if path != "aspect-padded":  # the sliver page is too narrow for the structural child's positions
        assert by_region["parent::caption::1"] in crops
    for crop in crops:
        assert "image_width" not in crop and "image_height" not in crop


@pytest.mark.p1
def test_sidecar_support_gates_reflowable_on_adaptive_flag(monkeypatch):
    monkeypatch.setattr(task_executor, "_effective_vision_parser_config", lambda task: task.get("_cfg", {}))
    assert task_executor._supports_vision_sidecar_indexing({"type": "pdf"}) is True
    assert task_executor._supports_vision_sidecar_indexing({"type": "doc"}) is False
    assert task_executor._supports_vision_sidecar_indexing({"type": "doc", "_cfg": {"vision_adaptive_scope": True}}) is True


@pytest.mark.p1
def test_kb_level_adaptive_scope_reaches_effective_config():
    # Regression: the KB-set flag was dropped by the vision-keys allowlist and
    # the first measurement reparse silently gated nothing.
    cfg = task_executor._effective_vision_parser_config(
        {"parser_config": {}, "kb_parser_config": {"vision_adaptive_scope": True}}
    )
    from rag.utils.vision_rag import vision_adaptive_scope

    assert vision_adaptive_scope(cfg) is True


@pytest.mark.parametrize("disabled, expected", [(True, 0), (False, 1)])
async def test_a_disabled_documents_vision_points_are_stored_unavailable(monkeypatch, disabled, expected):
    """Invariant 183 (F-V-1): vision points inherit the document's enabled flag like its text chunks."""
    async def runtime(_task):
        return object(), None

    async def build(*args):
        return [{"id": "p1", "available_int": 1}, {"id": "p2", "available_int": 1}]

    async def execute(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    inserted = []
    monkeypatch.setattr(task_executor, "resolve_vision_runtime", runtime)
    monkeypatch.setattr(task_executor, "build_vision_points", build)
    monkeypatch.setattr(task_executor, "thread_pool_exec", execute)
    monkeypatch.setattr(task_executor, "has_canceled", lambda *_: False)
    monkeypatch.setattr(task_executor.gc, "collect", lambda: 0)
    monkeypatch.setattr(task_executor, "_document_disabled", lambda doc_id: disabled)
    monkeypatch.setattr(task_executor.settings, "docStoreConn", types.SimpleNamespace(insert=lambda points, *_: inserted.extend(points)))
    task = {"id": "task", "doc_id": "d", "type": "pdf", "parser_config": {}, "vision_generation": 0}
    await task_executor.run_vision_sidecar(task, b"pdf", [], lambda *a, **k: None,
        task_tenant_id="t", task_dataset_id="kb", task_doc_id="d", inserted_text_chunks=False)
    assert [p["available_int"] for p in inserted] == [expected, expected]


def _sidecar_env(monkeypatch, inserted):
    async def runtime(_task):
        return object(), None

    async def build(*args):
        return [{"id": "p1", "available_int": 1}]

    async def execute(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    monkeypatch.setattr(task_executor, "resolve_vision_runtime", runtime)
    monkeypatch.setattr(task_executor, "build_vision_points", build)
    monkeypatch.setattr(task_executor, "thread_pool_exec", execute)
    monkeypatch.setattr(task_executor, "has_canceled", lambda *_: False)
    monkeypatch.setattr(task_executor.gc, "collect", lambda: 0)
    monkeypatch.setattr(task_executor.settings, "docStoreConn", types.SimpleNamespace(insert=lambda points, index, kb: inserted.append(index)))


async def test_rc267_the_sidecar_inserts_into_the_tasks_stamped_generation(monkeypatch):
    """RC-267 N16: the dataset may be at a newer generation; this task writes only the collection of its stamp."""
    inserted = []
    _sidecar_env(monkeypatch, inserted)
    task = {"id": "task", "doc_id": "d", "type": "pdf", "parser_config": {}, "vision_generation": 3}
    await task_executor.run_vision_sidecar(task, b"pdf", [], lambda *a, **k: None,
        task_tenant_id="t", task_dataset_id="kb", task_doc_id="d", inserted_text_chunks=False)
    assert inserted == ["ragflow_t_kb_g3_vision"]


async def test_rc267_a_task_without_a_stamp_inserts_nothing(monkeypatch):
    inserted = []
    _sidecar_env(monkeypatch, inserted)
    task = {"id": "task", "doc_id": "d", "type": "pdf", "parser_config": {}}
    with pytest.raises(RuntimeError, match="no vision_generation stamp"):
        await task_executor.run_vision_sidecar(task, b"pdf", [], lambda *a, **k: None,
            task_tenant_id="t", task_dataset_id="kb", task_doc_id="d", inserted_text_chunks=False)
    assert inserted == []


def test_rc267_the_collection_create_names_the_tasks_stamp():
    """N15: the one create_vision_idx call names vision_index_name(..., generation=task_vision_generation(task))."""
    import ast
    import inspect

    tree = ast.parse(inspect.getsource(task_executor._encode_vision_units))
    creates = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "create_vision_idx"]
    assert len(creates) == 1
    name_call = creates[0].args[0]
    assert ast.unparse(name_call.func) == "vision_index_name"
    (kw,) = [k for k in name_call.keywords if k.arg == "generation"]
    assert ast.unparse(kw.value) == "task_vision_generation(task)"


def test_document_disabled_reads_the_status(monkeypatch):
    monkeypatch.undo()  # the real helper; the autouse fixture replaces it for the other tests
    monkeypatch.setattr(task_executor.DocumentService, "get_by_id", lambda did: (True, types.SimpleNamespace(status="0")))
    assert task_executor._document_disabled("d") is True
    monkeypatch.setattr(task_executor.DocumentService, "get_by_id", lambda did: (True, types.SimpleNamespace(status="1")))
    assert task_executor._document_disabled("d") is False
    assert task_executor._document_disabled("") is False


# ---- P2b (p2b_crowding_design.md section 4): the derived vision key at both chunk-time merge sites ----

class _StopAfterMerge(Exception):
    pass


def _epub_task(parser_config, kb_parser_config):
    return {"id": "task", "doc_id": "doc", "kb_id": "kb", "tenant_id": "tenant", "name": "book.epub", "type": "doc",
            "location": "book.epub", "size": 10, "parser_id": "naive", "from_page": 0, "to_page": 100000000,
            "language": "English", "parser_config": parser_config, "kb_parser_config": kb_parser_config}


async def _legacy_chunk_config(monkeypatch, task):
    """The parser_config build_chunks hands the chunker (the legacy merge site)."""
    seen = {}

    async def binary(*_):
        return b"epub"

    async def execute(fn, *args, **kwargs):
        seen.update(kwargs)
        raise _StopAfterMerge()

    monkeypatch.setattr(task_executor.File2DocumentService, "get_storage_address", lambda **_: ("bucket", "name"))
    monkeypatch.setattr(task_executor, "get_storage_binary", binary)
    monkeypatch.setattr(task_executor, "thread_pool_exec", execute)
    monkeypatch.setattr(task_executor, "get_recording_context", lambda: types.SimpleNamespace(record=lambda *a, **k: None))
    with pytest.raises(_StopAfterMerge):
        await task_executor.build_chunks(task, lambda *a, **k: None)
    return seen["parser_config"]


async def _refactored_chunk_config(task):
    """The parser_config run_chunking hands the chunker (the refactored merge site, the lab's path)."""
    from unittest.mock import patch
    from rag.svr.task_executor_refactor import chunk_builder
    from test.unit_test.rag.svr.task_executor_refactor.conftest import make_task_context
    seen = {}

    async def execute(fn, *args, **kwargs):
        seen.update(kwargs)
        return []

    ctx = make_task_context(name=task["name"], kb_parser_config=task["kb_parser_config"])
    ctx.raw_task = task
    with patch.object(chunk_builder, "thread_pool_exec", execute):
        await chunk_builder.run_chunking(types.SimpleNamespace(chunk=None), b"epub", ctx)
    return seen["parser_config"]


ON_KB = {"enable_vision_rag": True, "vision_adaptive_scope": True}


@pytest.mark.p1
@pytest.mark.parametrize("name, doc, kb, expected", [
    ("P8a kb on, doc snapshot without the keys", {}, ON_KB, True),
    ("P8b kb wins over the doc snapshot", {"vision_adaptive_scope": False}, ON_KB, True),
    ("P8c doc opt-out", {"enable_vision_rag": False}, ON_KB, False),
    ("P8d doc value stands when the kb key is unset", dict(ON_KB), {}, True),
    ("text-only dataset", {}, {}, False),
])
async def test_p8_the_vision_key_at_both_merge_sites_equals_the_gate(monkeypatch, name, doc, kb, expected):
    task = _epub_task(doc, kb)
    legacy = await _legacy_chunk_config(monkeypatch, _epub_task(dict(doc), dict(kb)))
    refactored = await _refactored_chunk_config(task)
    assert task_executor.vision_sidecar_required(task) is expected, name
    # P8e: present at both sites and equal to the gate (the whole configs differ: grouping on the refactored one).
    assert legacy[task_executor.EPUB_VISION_INDEXES_KEY] is expected, name
    assert refactored[task_executor.EPUB_VISION_INDEXES_KEY] is expected, name


@pytest.mark.p1
@pytest.mark.parametrize("doc, kb", [({}, ON_KB), (dict(ON_KB), {}), ({"enable_vision_rag": False}, ON_KB)])
async def test_p8f_the_key_lives_on_the_merged_copy_never_on_the_task(monkeypatch, doc, kb):
    for site in ("legacy", "refactored"):
        task = _epub_task(dict(doc), dict(kb))
        own = task["parser_config"]
        before = dict(own)
        merged = await (_legacy_chunk_config(monkeypatch, task) if site == "legacy" else _refactored_chunk_config(task))
        assert task["parser_config"] is own and own == before, site
        assert task_executor.EPUB_VISION_INDEXES_KEY in merged and merged is not own, site


@pytest.mark.p1
def test_p8c_an_opted_out_epub_keeps_the_fallback_text_and_no_message():
    # The opted-out document's merged key (false) through the real chunker: today's fallback, no textless count.
    import io
    import zipfile
    from PIL import Image
    task = _epub_task({"enable_vision_rag": False}, ON_KB)
    config = task_executor.merge_vision_indexes_parser_config(task, {"chunk_token_num": 512, "delimiter": "\n"})
    assert config[task_executor.EPUB_VISION_INDEXES_KEY] is False
    png = io.BytesIO()
    Image.new("RGB", (40, 30)).save(png, format="PNG")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("META-INF/container.xml", '<?xml version="1.0"?><container xmlns="urn:oasis:names:tc:opendocument:'
                    'xmlns:container"><rootfiles><rootfile full-path="content.opf" media-type="application/oebps-'
                    'package+xml"/></rootfiles></container>')
        zf.writestr("content.opf", '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
                    '<manifest><item id="0" href="ch1.xhtml" media-type="application/xhtml+xml"/><item id="img0" '
                    'href="pic.png" media-type="image/png"/></manifest><spine><itemref idref="0"/></spine></package>')
        zf.writestr("ch1.xhtml", '<html><body><p>Preceding.</p><img src="pic.png"/><p>Following.</p></body></html>')
        zf.writestr("pic.png", png.getvalue())
    from rag.app import naive
    messages = []
    res = naive.chunk("book.epub", binary=buf.getvalue(), callback=lambda prog=None, msg="": messages.append(msg),
                      lang="English", parser_config=config)
    assert [d["content_with_weight"] for d in res if d.get("doc_type_kwd") == "image"] == ["Preceding."]
    assert not any("have no text" in m for m in messages), messages


# ---- P2b section 3b: region images skipped because their image cannot be read ----

def _region_chunks():
    return [
        {"id": "ck-a", "img_id": "kb-a", "position_int": [(1, 1, 2, 3, 4)], "content_with_weight": "caption a"},
        {"id": "ck-b", "img_id": "kb-b", "position_int": [(2, 1, 2, 3, 4)], "content_with_weight": ""},
        {"id": "ck-c", "img_id": "kb-c", "position_int": [(3, 1, 2, 3, 4)], "content_with_weight": "caption c"},
    ]


def _serve_images(monkeypatch, missing):
    from PIL import Image

    async def execute(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    monkeypatch.setattr(task_executor, "thread_pool_exec", execute)
    monkeypatch.setattr(task_executor, "id2image",
                        lambda img_id, getter: None if img_id in missing else Image.new("RGB", (300, 200)))
    monkeypatch.setattr(task_executor.settings, "STORAGE_IMPL", types.SimpleNamespace(get=lambda *a, **k: b""))


@pytest.mark.p1
async def test_p10a_a_skipped_region_image_is_counted(monkeypatch):
    _serve_images(monkeypatch, {"kb-b"})
    report = {}
    units = await task_executor._load_region_vision_units({"doc_id": "doc"}, _region_chunks(), set(), report)
    assert [u[task_executor.VISION_REGION_CHUNK_ID_FIELD] for u in units] == ["ck-a", "ck-c"]
    assert report == {"candidates": 3, "skipped": 1, "skipped_without_text": 1}


def _epub_vision_task():
    return {"id": "task", "doc_id": "doc", "kb_id": "kb", "name": "book.epub", "type": "doc",
            "parser_config": {"vision_adaptive_scope": True}, "vision_generation": 0}


class _VisionModel:
    def encode_visual_pages(self, images):
        import numpy
        return [numpy.ones((2, 4), dtype="float32") for _ in images], 0

    def pool_multivector_toolkit(self, late, **kwargs):
        import numpy
        return numpy.ones(4, dtype="float32")

    def pool_multivector(self, late):
        return [1.0] * 4


def _run_vision(monkeypatch, missing):
    async def runtime(_task):
        return _VisionModel(), None

    _serve_images(monkeypatch, missing)
    monkeypatch.setattr(task_executor, "resolve_vision_runtime", runtime)
    monkeypatch.setattr(task_executor, "_render_vision_units", lambda _binary, _task: ([], {}))
    monkeypatch.setattr(task_executor, "has_canceled", lambda *_: False)
    monkeypatch.setattr(task_executor, "_document_disabled", lambda doc_id: False)
    monkeypatch.setattr(task_executor.gc, "collect", lambda: 0)
    monkeypatch.setattr(task_executor.settings, "docStoreConn", types.SimpleNamespace(insert=lambda *a, **k: []))
    events = []

    def progress(prog=None, msg=""):
        events.append((prog, msg))

    operation = task_executor.run_vision_sidecar(_epub_vision_task(), b"epub", _region_chunks(), progress,
                                                 task_tenant_id="t", task_dataset_id="kb", task_doc_id="doc",
                                                 inserted_text_chunks=False)
    return operation, events


@pytest.mark.p1
async def test_p10b_a_skip_is_reported_logged_and_returned(monkeypatch, caplog):
    import logging
    operation, events = _run_vision(monkeypatch, {"kb-b"})
    with caplog.at_level(logging.WARNING):
        report = await operation
    message = "1 of 3 region images skipped: image unavailable (1 without text, unretrievable)"
    assert (None, message) in events, events
    warnings_ = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING and "region images skipped" in r.getMessage()]
    assert len(warnings_) == 1 and message in warnings_[0] and "img_id=kb-b" in warnings_[0], warnings_
    assert report == {"candidates": 3, "skipped": 1, "skipped_without_text": 1}


@pytest.mark.p1
async def test_p10b_no_skip_reports_nothing_and_returns_zeros(monkeypatch, caplog):
    import logging
    operation, events = _run_vision(monkeypatch, set())
    with caplog.at_level(logging.WARNING):
        report = await operation
    assert not any("region images skipped" in str(msg) for _prog, msg in events), events
    assert not any("region images skipped" in r.getMessage() for r in caplog.records)
    assert report == {"candidates": 3, "skipped": 0, "skipped_without_text": 0}


@pytest.mark.p1
async def test_p10b_the_warning_names_at_most_twenty_img_ids(monkeypatch, caplog):
    import logging
    chunks = [{"id": f"ck-{i}", "img_id": f"kb-{i}", "position_int": [(i + 1, 1, 2, 3, 4)], "content_with_weight": ""}
              for i in range(25)]
    _serve_images(monkeypatch, {c["img_id"] for c in chunks[:23]})
    report = {}
    with caplog.at_level(logging.WARNING):
        await task_executor._load_region_vision_units({"doc_id": "doc"}, chunks, set(), report)
    [warning] = [r.getMessage() for r in caplog.records if "region images skipped" in r.getMessage()]
    assert "23 of 25 region images skipped" in warning and warning.endswith("kb-19 (+3 more)"), warning
    assert "kb-20" not in warning
    assert report == {"candidates": 25, "skipped": 23, "skipped_without_text": 23}


@pytest.mark.p1
async def test_p10f_all_skipped_reports_before_the_failure_and_leads_the_error(monkeypatch):
    operation, events = _run_vision(monkeypatch, {"kb-a", "kb-b", "kb-c"})
    with pytest.raises(RuntimeError) as raised:
        await operation
    message = "3 of 3 region images skipped: image unavailable (1 without text, unretrievable)"
    assert str(raised.value).startswith(message) and "no vision points were generated" in str(raised.value)
    skip = events.index((None, message))
    failure = next(i for i, (prog, _msg) in enumerate(events) if prog == -1)
    assert skip < failure, events
    assert events[failure][1] == "Vision indexing failed: " + str(raised.value)


@pytest.mark.p1
async def test_p10f_a_later_failure_text_leads_with_the_skip_count(monkeypatch):
    operation, events = _run_vision(monkeypatch, {"kb-b"})
    monkeypatch.setattr(task_executor.settings, "docStoreConn", types.SimpleNamespace(insert=lambda *a, **k: ["boom"]))
    with pytest.raises(Exception, match="Insert vision point error"):
        await operation
    message = "1 of 3 region images skipped: image unavailable (1 without text, unretrievable)"
    failures = [msg for prog, msg in events if prog == -1]
    assert failures and all(message in msg for msg in failures), failures
    assert failures[-1] == f"Vision indexing failed: {message}; Insert vision point error: ['boom']"


@pytest.mark.p1
async def test_p10f_an_encode_failure_after_the_skip_is_reported_after_the_skip(monkeypatch):
    # The message is emitted where the regions are loaded, inside build_vision_points: a failure later in it
    # (here the encoder) cannot lose it, and the failure text leads with the count.
    operation, events = _run_vision(monkeypatch, {"kb-b"})

    def broken(self, images):
        raise RuntimeError("encoder down")
    monkeypatch.setattr(_VisionModel, "encode_visual_pages", broken)
    with pytest.raises(RuntimeError, match="encoder down"):
        await operation
    message = "1 of 3 region images skipped: image unavailable (1 without text, unretrievable)"
    skip = events.index((None, message))
    failure = next(i for i, (prog, _msg) in enumerate(events) if prog == -1)
    assert skip < failure, events
    assert events[failure][1] == f"Vision indexing failed: {message}; encoder down", events


@pytest.mark.p1
async def test_p10_a_later_failure_in_the_region_loop_keeps_the_earlier_skips(monkeypatch):
    # Review r1 F2: the report is filled as each skip happens; an exception in a later iteration keeps it, and
    # the failure text leads with it.
    from PIL import Image

    def load(img_id, getter):
        if img_id == "kb-a":
            return None
        if img_id == "kb-b":
            raise RuntimeError("storage down")
        return Image.new("RGB", (300, 200))

    operation, events = _run_vision(monkeypatch, set())
    monkeypatch.setattr(task_executor, "id2image", load)
    with pytest.raises(RuntimeError, match="storage down"):
        await operation
    failures = [msg for prog, msg in events if prog == -1]
    assert failures == ["Vision indexing failed: 1 of 3 region images skipped: image unavailable "
                        "(0 without text, unretrievable); storage down"], failures
    report = {}
    with pytest.raises(RuntimeError, match="storage down"):
        await task_executor._load_region_vision_units({"doc_id": "doc"}, _region_chunks(), set(), report)
    assert report == {"candidates": 3, "skipped": 1, "skipped_without_text": 0}
