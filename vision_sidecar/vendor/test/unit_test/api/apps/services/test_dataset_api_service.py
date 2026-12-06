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
import importlib.util
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest


def _load_dataset_api_service_module(monkeypatch):
    path = Path(__file__).resolve().parents[5] / "api/apps/services/dataset_api_service.py"

    api_pkg = types.ModuleType("api")
    api_pkg.__path__ = []
    api_db_pkg = types.ModuleType("api.db")
    api_db_pkg.__path__ = []
    api_db_services_pkg = types.ModuleType("api.db.services")
    api_db_services_pkg.__path__ = []
    api_db_joint_pkg = types.ModuleType("api.db.joint_services")
    api_db_joint_pkg.__path__ = []
    api_utils_pkg = types.ModuleType("api.utils")
    api_utils_pkg.__path__ = []
    common_pkg = types.ModuleType("common")
    # Keep the REAL package search path. An empty `__path__` makes every
    # `common.X` submodule unimportable, so this module only loaded when some
    # earlier test happened to leave one in sys.modules — the suite passed or
    # failed on collection order alone. The stubbed attributes below still
    # override; only genuine submodule resolution is restored.
    import common as _real_common

    common_pkg.__path__ = list(getattr(_real_common, "__path__", []))
    rag_pkg = types.ModuleType("rag")
    import rag as _real_rag

    rag_pkg.__path__ = list(getattr(_real_rag, "__path__", []))
    rag_utils_pkg = types.ModuleType("rag.utils")
    rag_utils_pkg.__path__ = []

    fake_constants = types.ModuleType("common.constants")
    fake_constants.PAGERANK_FLD = "pagerank"
    fake_constants.FileSource = SimpleNamespace(KNOWLEDGEBASE="knowledgebase")
    fake_constants.LLMType = SimpleNamespace(
        CHAT=SimpleNamespace(value="chat"),
        EMBEDDING=SimpleNamespace(value="embedding"),
        VISION_RETRIEVAL=SimpleNamespace(value="vision_retrieval"),
    )
    fake_constants.RetCode = SimpleNamespace(NOT_EFFECTIVE=101)
    fake_constants.StatusEnum = SimpleNamespace(VALID=SimpleNamespace(value="valid"))
    fake_constants.TaskStatus = SimpleNamespace(SCHEDULE="schedule", RUNNING="running", CANCEL="cancel")

    fake_settings = types.ModuleType("common.settings")
    fake_settings.docStoreConn = SimpleNamespace(
        delete_sparse_vectors_by_kb=lambda *_args, **_kwargs: 0,
        delete=lambda *_args, **_kwargs: None,
    )

    fake_db_models = types.ModuleType("api.db.db_models")
    fake_db_models.Connector2Kb = object
    fake_db_models.Document = object
    fake_db_models.File = object
    fake_db_models.SyncLogs = object

    fake_document_service = types.ModuleType("api.db.services.document_service")
    fake_document_service.DocumentService = SimpleNamespace()
    fake_document_service.queue_raptor_o_graphrag_tasks = lambda *_args, **_kwargs: None

    fake_file2document_service = types.ModuleType("api.db.services.file2document_service")
    fake_file2document_service.File2DocumentService = object

    fake_file_service = types.ModuleType("api.db.services.file_service")
    fake_file_service.FileService = object

    fake_knowledgebase_service = types.ModuleType("api.db.services.knowledgebase_service")
    fake_knowledgebase_service.KnowledgebaseService = SimpleNamespace(
        get_kb_by_id=lambda *_args, **_kwargs: [],
        get_or_none=lambda **_kwargs: None,
        update_by_id=lambda *_args, **_kwargs: True,
        get_by_id=lambda *_args, **_kwargs: (False, None),
        bumps=[],
    )
    fake_knowledgebase_service.KnowledgebaseService.update_dataset_locked = _locked_save(fake_knowledgebase_service.KnowledgebaseService)
    fake_knowledgebase_service.validate_dataset_embedding_models = lambda *_args, **_kwargs: (True, None)

    # RC-357: after a committed save the route imports the converge module lazily (inside the writer's thread).
    # api.db.services is a stubbed package here, so the module is a stub: no converge step runs in this harness.
    fake_converge = types.ModuleType("api.db.services.vision_quantization_converge")
    def _converged(_dataset_id):
        from concurrent.futures import Future

        future = Future()
        future.set_result(SimpleNamespace(state="CONVERGED", mode=None, read=None, reason="stub"))
        return future

    fake_converge.submit_vision_converge = _converged

    fake_connector_service = types.ModuleType("api.db.services.connector_service")
    fake_connector_service.Connector2KbService = SimpleNamespace(link_connectors=lambda *_args, **_kwargs: [])
    fake_connector_service.SyncLogsService = SimpleNamespace()

    fake_task_service = types.ModuleType("api.db.services.task_service")
    fake_task_service.GRAPH_RAPTOR_FAKE_DOC_ID = "fake-doc-id"
    fake_task_service.TaskService = SimpleNamespace(get_by_id=lambda *_args, **_kwargs: (False, None))

    fake_user_service = types.ModuleType("api.db.services.user_service")
    fake_user_service.TenantService = SimpleNamespace(get_by_id=lambda *_args, **_kwargs: (False, None))
    fake_user_service.UserService = object
    fake_user_service.UserTenantService = object

    fake_tenant_model_service = types.ModuleType("api.db.joint_services.tenant_model_service")
    fake_tenant_model_service.get_composite_model_name_by_ids = lambda *_args, **_kwargs: []
    fake_tenant_model_service.get_model_config_from_provider_instance = lambda *_args, **_kwargs: {"id": 1, "llm_name": "vision", "llm_factory": "test", "model_type": "vision_retrieval"}
    fake_tenant_model_service.get_model_config_by_id = lambda *_args, **_kwargs: {"id": 1, "model_type": "vision_retrieval"}
    fake_tenant_model_service.get_model_config_by_type_and_name = lambda *_args, **_kwargs: {"id": 1, "llm_name": "vision", "llm_factory": "test", "model_type": "vision_retrieval"}
    fake_tenant_model_service.get_vision_model_config_by_name = lambda *_args, **_kwargs: {"id": 1, "llm_name": "vision", "llm_factory": "test", "model_type": "vision_retrieval"}
    fake_tenant_model_service.resolve_model_config = lambda *_args, **_kwargs: {"id": 1}
    fake_tenant_model_service.resolve_model_id = lambda *_args, **_kwargs: "model-1"
    fake_tenant_model_row_service = types.ModuleType("api.db.services.tenant_model_service")
    fake_tenant_model_row_service.TenantModelService = SimpleNamespace(get_by_id=lambda *_args, **_kwargs: (True, object()))
    fake_tenant_llm_service = types.ModuleType("api.db.services.tenant_llm_service")
    fake_tenant_llm_service.TenantLLMService = object

    fake_tenant_utils = types.ModuleType("api.utils.tenant_utils")
    fake_tenant_utils.ensure_tenant_model_id_for_params = lambda _tenant_id, req: req

    fake_api_utils = types.ModuleType("api.utils.api_utils")
    fake_api_utils.deep_merge = lambda left, right: {**(left or {}), **(right or {})}
    fake_api_utils.get_parser_config = lambda *_args, **_kwargs: {}
    fake_api_utils.remap_dictionary_keys = lambda data: data
    fake_api_utils.verify_embedding_availability = lambda *_args, **_kwargs: (True, None)

    fake_misc_utils = types.ModuleType("common.misc_utils")

    async def _thread_pool_exec(func, *args, **kwargs):
        return func(*args, **kwargs)

    fake_misc_utils.thread_pool_exec = _thread_pool_exec
    fake_misc_utils.thread_pool_exec_long_time = _thread_pool_exec

    fake_vision_rag = types.ModuleType("rag.utils.vision_rag")
    # RC-267: the per-dataset name carries the generation (keyword), as the real producer's golden rows.
    fake_vision_rag.vision_index_name = lambda tenant_id, kb_id=None, *, generation=None: (
        (f"ragflow_{tenant_id}_{kb_id}_g{generation}_vision" if generation else f"ragflow_{tenant_id}_{kb_id}_vision")
        if kb_id else f"ragflow_{tenant_id}_vision")
    # F16: update_dataset's vision-quantization hook resolves these from vision_rag.
    fake_vision_rag.vision_quantization = lambda parser_config=None: "none"
    fake_vision_rag.vision_token_pool = lambda parser_config=None: "none"
    # The dataset-owned vision key list, shared with the executor's merge. Taken
    # from the real module rather than restated, so this stub cannot drift from
    # the surface it is standing in for.
    from rag.utils.vision_rag import VISION_PARSER_CONFIG_KEYS as _real_vision_keys
    from rag.utils.vision_rag import vision_search_stages as _real_vision_search_stages

    fake_vision_rag.VISION_PARSER_CONFIG_KEYS = _real_vision_keys
    # RC-247 (invariant 262): the store step's stages guard resolves stages like ingest does.
    fake_vision_rag.vision_search_stages = _real_vision_search_stages

    fake_checkpoints = types.ModuleType("rag.graphrag.checkpoints")
    fake_checkpoints.advance_checkpoint_generation = lambda *_args, **_kwargs: 1
    fake_checkpoints.graphrag_write_lock_key = lambda kb_id: f"graphrag_task_{kb_id}"
    fake_wiki = types.ModuleType("rag.advanced_rag.knowlege_compile.wiki")
    fake_wiki.WIKI_PAGE_COMPILE_KWD = "wiki_page"
    fake_redis_conn = types.ModuleType("rag.utils.redis_conn")

    class _UnlockedRedisDistributedLock:
        def __init__(self, *_args, **_kwargs):
            pass

        @staticmethod
        def acquire():
            return True

        @staticmethod
        def release():
            return None

    fake_redis_conn.RedisDistributedLock = _UnlockedRedisDistributedLock
    fake_redis_conn.REDIS_CONN = SimpleNamespace(set=lambda *_args, **_kwargs: True)
    fake_phase_markers = types.ModuleType("rag.graphrag.phase_markers")
    fake_phase_markers.clear_phase_markers = lambda *_args, **_kwargs: None
    fake_nlp = types.ModuleType("rag.nlp")
    fake_nlp.search = SimpleNamespace(index_name=lambda tenant_id: f"index_{tenant_id}")
    fake_visual_graph = types.ModuleType("rag.visual_graph")
    fake_visual_graph.VISUAL_GRAPH_MARKER_FIELD = "visual_graph_kwd"
    # Invariant 229: the structure-row exclusion contract is import-light, so the real module is loaded from its file.
    structure_rows_spec = importlib.util.spec_from_file_location(
        "rag.utils.structure_rows", Path(__file__).resolve().parents[5] / "rag/utils/structure_rows.py"
    )
    structure_rows_mod = importlib.util.module_from_spec(structure_rows_spec)
    structure_rows_spec.loader.exec_module(structure_rows_mod)

    for name, module in (
        ("api", api_pkg),
        ("api.db", api_db_pkg),
        ("api.db.services", api_db_services_pkg),
        ("api.db.joint_services", api_db_joint_pkg),
        ("api.utils", api_utils_pkg),
        ("common", common_pkg),
        ("common.constants", fake_constants),
        ("common.settings", fake_settings),
        ("common.misc_utils", fake_misc_utils),
        ("api.db.db_models", fake_db_models),
        ("api.db.services.document_service", fake_document_service),
        ("api.db.services.file2document_service", fake_file2document_service),
        ("api.db.services.file_service", fake_file_service),
        ("api.db.services.knowledgebase_service", fake_knowledgebase_service),
        ("api.db.services.vision_quantization_converge", fake_converge),
        ("api.db.services.connector_service", fake_connector_service),
        ("api.db.services.task_service", fake_task_service),
        ("api.db.services.user_service", fake_user_service),
        ("api.db.services.tenant_llm_service", fake_tenant_llm_service),
        ("api.db.services.tenant_model_service", fake_tenant_model_row_service),
        ("api.db.joint_services.tenant_model_service", fake_tenant_model_service),
        ("api.utils.tenant_utils", fake_tenant_utils),
        ("api.utils.api_utils", fake_api_utils),
        ("rag", rag_pkg),
        ("rag.utils", rag_utils_pkg),
        ("rag.utils.redis_conn", fake_redis_conn),
        ("rag.utils.vision_rag", fake_vision_rag),
        ("rag.utils.structure_rows", structure_rows_mod),
        ("rag.graphrag.checkpoints", fake_checkpoints),
        ("rag.graphrag.phase_markers", fake_phase_markers),
        ("rag.advanced_rag.knowlege_compile.wiki", fake_wiki),
        ("rag.nlp", fake_nlp),
        ("rag.visual_graph", fake_visual_graph),
    ):
        monkeypatch.setitem(sys.modules, name, module)

    monkeypatch.setattr(common_pkg, "settings", fake_settings, raising=False)

    module_name = "ragflow_p1_dataset_api_service"
    sys.modules.pop(module_name, None)
    spec = importlib.util.spec_from_file_location(module_name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    # RC-267: no Document model behind the stub; a test of the bump refusal under a running parse patches this.
    module._dataset_parse_active = lambda _dataset_id: False
    return module


def _locked_save(kb_service):
    """RC-267: the fake ``KnowledgebaseService.update_dataset_locked``, with production's contract: ``prepare`` runs on
    the "locked" row (``get_or_none``'s dataset, generation from its ``vision_generation`` or 0), a refusal writes
    nothing, the write goes through ``update_by_id`` (looked up at call time, as tests patch it) and a bump is recorded
    in ``kb_service.bumps``."""

    def update_dataset_locked(kb_id, data, prepare):
        kb = kb_service.get_or_none(id=kb_id)
        if kb is None:
            return 0, None, None
        row = SimpleNamespace(id=kb_id, name=getattr(kb, "name", ""), tenant_id=getattr(kb, "tenant_id", ""),
                              parser_config=getattr(kb, "parser_config", None), vision_generation=getattr(kb, "vision_generation", 0))
        data, refusal, bump_from = prepare(row, dict(data))
        if refusal:
            return 0, refusal, row
        if bump_from is not None:
            kb_service.bumps.append((kb_id, bump_from))
        return kb_service.update_by_id(kb_id, data), None, row

    return update_dataset_locked


def test_vision_selection_resolves_uuid_with_tenant_and_model_type(monkeypatch):
    dataset_api_service = _load_dataset_api_service_module(monkeypatch)
    calls = []
    model_id = "1234567890abcdef1234567890abcdef"

    monkeypatch.setattr(
        dataset_api_service,
        "get_model_config_by_id",
        lambda tenant_id, model_type, model_ref: calls.append(
            (tenant_id, model_type, model_ref)
        )
        or {
            "id": model_ref,
            "llm_name": "vision-model",
            "llm_factory": "Provider",
            "model_type": "vision_retrieval",
        },
    )
    parser_config = {
        "enable_vision_rag": True,
        "tenant_vision_retrieval_id": model_id,
    }

    assert (
        dataset_api_service._verify_vision_retrieval_selection(
            "tenant-1",
            parser_config,
        )
        is None
    )
    assert calls == [
        (
            "tenant-1",
            dataset_api_service.LLMType.VISION_RETRIEVAL,
            model_id,
        )
    ]


@pytest.mark.asyncio
async def test_create_dataset_persists_parser_extension_runtime_fields(monkeypatch):
    dataset_api_service = _load_dataset_api_service_module(monkeypatch)
    captured = {}

    normalized = dataset_api_service._merge_parser_config(
        {
            "chunk_token_num": 128,
            "ext": {"chunk_token_num": 128, "image_context_size": 64},
            "raptor": {
                "scope": "dataset",
                "ext": {"scope": "file", "psi_branching": 4},
            },
        },
        {"chunk_token_num": 512, "image_context_size": 384},
    )
    assert normalized["chunk_token_num"] == 512
    assert normalized["image_context_size"] == 384
    assert normalized["raptor"]["scope"] == "dataset"
    assert normalized["raptor"]["ext"] == {"psi_branching": 4}
    assert "ext" not in normalized

    def create_with_name(**kwargs):
        captured.update(kwargs)
        return True, {
            "id": "kb-1",
            "name": kwargs["name"] + "(1)",  # the candidate of the unlocked suffix rule
            "embd_id": "embedding@test",
            "parser_config": kwargs["parser_config"],
        }

    monkeypatch.setattr(
        dataset_api_service.KnowledgebaseService,
        "create_with_name",
        create_with_name,
        raising=False,
    )
    monkeypatch.setattr(
        dataset_api_service.KnowledgebaseService,
        "save_with_unique_name",
        # RC-172 G-1: the row is saved under the tenant lock, with the requested name for the suffix rule.
        lambda payload, name=None: captured.update(saved=(payload["id"], name)) or (True, name),
        raising=False,
    )
    monkeypatch.setattr(
        dataset_api_service.KnowledgebaseService,
        "get_by_id",
        lambda _id: (True, SimpleNamespace(to_dict=lambda: {"id": "kb-1"})),
        raising=False,
    )
    monkeypatch.setattr(
        dataset_api_service.TenantService,
        "get_by_id",
        lambda _id: (True, SimpleNamespace(embd_id="embedding@test")),
        raising=False,
    )

    ok, _result = await dataset_api_service.create_dataset(
        "tenant-1",
        {
            "name": "context-window-create",
            "parser_id": "naive",
            "parser_config": {
                "ext": {
                    "image_table_context_window": 384,
                    "image_context_size": 384,
                    "table_context_size": 384,
                }
            },
        },
    )

    assert ok is True
    assert captured["saved"] == ("kb-1", "context-window-create")
    assert captured["parser_config"]["image_context_size"] == 384
    assert captured["parser_config"]["table_context_size"] == 384
    assert "ext" not in captured["parser_config"]


def test_vision_selection_accepts_uuid_emitted_in_name_field(monkeypatch):
    dataset_api_service = _load_dataset_api_service_module(monkeypatch)
    model_id = "1234567890abcdef1234567890abcdef"
    monkeypatch.setattr(
        dataset_api_service,
        "get_model_config_by_id",
        lambda tenant_id, model_type, model_ref: {
            "id": model_ref,
            "llm_name": "vision-model",
            "llm_factory": "Provider",
            "model_type": "vision_retrieval",
        },
    )
    parser_config = {
        "enable_vision_rag": True,
        "vision_retrieval_id": model_id,
        "tenant_vision_retrieval_id": "stale-id",
    }

    assert dataset_api_service._verify_vision_retrieval_selection("tenant-1", parser_config) is None
    assert parser_config["vision_retrieval_id"] == model_id
    assert parser_config["tenant_vision_retrieval_id"] == model_id


@pytest.mark.parametrize(
    ("index_type", "expected_task_type"),
    [
        ("wiki", "wiki"),
        ("artifact", "wiki"),
        ("structure_graph", "structure_graph"),
        ("structure_mindmap", "structure_mindmap"),
        ("timeline", "timeline"),
        ("session_graph", "session_graph"),
        ("session_essence", "session_essence"),
        ("structure", "structure"),
    ],
)
def test_run_index_queues_wiki_and_structure_rebuilds(monkeypatch, index_type, expected_task_type):
    dataset_api_service = _load_dataset_api_service_module(monkeypatch)
    queued = []
    kb = SimpleNamespace(
        id="kb-1",
        wiki_task_id=None,
        structure_graph_task_id=None,
        structure_mindmap_task_id=None,
        timeline_task_id=None,
        session_graph_task_id=None,
        session_essence_task_id=None,
        structure_task_id=None,
    )
    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "accessible", lambda *_args: True, raising=False)
    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "get_by_id", lambda *_args: (True, kb), raising=False)
    recorded = []
    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "update_by_id", lambda *args: recorded.append(args) or True, raising=False)
    monkeypatch.setattr(
        dataset_api_service.DocumentService,
        "get_by_kb_id",
        lambda **_kwargs: ([{"id": "doc-1", "status": "1"}], 1),
        raising=False,
    )
    monkeypatch.setattr(
        dataset_api_service,
        "queue_raptor_o_graphrag_tasks",
        lambda **kwargs: queued.append(kwargs) or "task-1",
    )

    ok, result = dataset_api_service.run_index("kb-1", "tenant-1", index_type)

    assert ok is True
    assert result == {"task_id": "task-1"}
    # Invariant 230 (P8): the per-kind task id is still recorded, so trace, guard and pause are unchanged.
    assert recorded == [("kb-1", {f"{'wiki' if index_type == 'artifact' else index_type}_task_id": "task-1"})]
    assert queued == [
        {
            "sample_doc": {"id": "doc-1", "status": "1"},
            "ty": expected_task_type,
            "priority": 0,
            "fake_doc_id": "fake-doc-id",
            "doc_ids": ["doc-1"],
        }
    ]


def test_trace_graph_index_exposes_latest_structured_progress(monkeypatch):
    dataset_api_service = _load_dataset_api_service_module(monkeypatch)
    progress_msg = (
        "12:00:00 [GraphRAG progress] "
        '{"stage":"extract","documents":{"total":25,"completed":12,"active":4,"failed":0,'
        '"skipped":7,"full_checkpoint_hits":3},"chunks":{"total":1200,"completed":640,'
        '"checkpoint_hits":18},"elapsed_seconds":123.4}'
    )
    task = SimpleNamespace(
        to_dict=lambda: {
            "id": "task-1",
            "progress": 0.5,
            "progress_msg": progress_msg,
        }
    )
    kb = SimpleNamespace(graphrag_task_id="task-1")
    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "accessible", lambda *_args: True, raising=False)
    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "get_by_id", lambda *_args: (True, kb), raising=False)
    monkeypatch.setattr(dataset_api_service.TaskService, "get_by_id", lambda *_args: (True, task), raising=False)

    ok, result = dataset_api_service.trace_index("kb-1", "tenant-1", "graph")

    assert ok is True
    assert result["progress_detail"]["stage"] == "extract"
    assert result["progress_detail"]["documents"]["completed"] == 12
    assert result["progress_detail"]["chunks"]["completed"] == 640


def test_dataset_get_places_graphrag_diagnostics_at_top_level_and_handles_model_failure(monkeypatch):
    dataset_api_service = _load_dataset_api_service_module(monkeypatch)
    parser_config = {
        "llm_id": "indexer@default@Test",
        "graphrag": {
            "entity_extract_max_completion_tokens": 0,
            "entity_extract_max_prompt_tokens": 0,
            "entity_extract_max_concurrent_requests": 8,
        },
    }
    kb = SimpleNamespace(
        tenant_id="owner-tenant",
        parser_config=parser_config,
        to_dict=lambda: {"id": "kb-1", "parser_config": parser_config},
    )
    metadata_tenants = []
    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "accessible", lambda *_args: True, raising=False)
    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "get_by_id", lambda *_args: (True, kb), raising=False)
    monkeypatch.setattr(dataset_api_service.DocumentService, "get_total_size_by_kb_id", lambda *_args: 0, raising=False)
    monkeypatch.setattr(dataset_api_service.Connector2KbService, "list_connectors", lambda *_args: [], raising=False)
    monkeypatch.setattr(
        dataset_api_service,
        "get_model_config_from_provider_instance",
        lambda tenant_id, *_args: metadata_tenants.append(tenant_id) or {"max_tokens": 32768},
    )

    ok, result = dataset_api_service.get_dataset("kb-1", "member-tenant")

    assert ok is True
    assert result["graphrag_effective_limits"]["available"] is True
    assert result["graphrag_effective_limits"]["completion_tokens"]["mode"] == "auto"
    assert metadata_tenants == ["owner-tenant"]
    assert "graphrag_effective_limits" not in result["parser_config"]
    assert "graphrag_effective_limits" not in parser_config["graphrag"]

    monkeypatch.setattr(
        dataset_api_service,
        "get_model_config_from_provider_instance",
        lambda *_args: (_ for _ in ()).throw(LookupError("provider details must stay private")),
    )
    unavailable = dataset_api_service._graphrag_effective_limits(parser_config, "tenant-1")

    assert unavailable["available"] is False
    assert unavailable["reason"] == "model_metadata_unavailable"
    assert "provider" not in str(unavailable)


def test_graphrag_effective_limits_uses_tenant_default_llm_when_parser_llm_is_blank(monkeypatch):
    dataset_api_service = _load_dataset_api_service_module(monkeypatch)
    metadata_calls = []
    monkeypatch.setattr(
        dataset_api_service.TenantService,
        "get_by_id",
        lambda tenant_id: (True, SimpleNamespace(llm_id="tenant-default@default@Test")),
    )
    monkeypatch.setattr(
        dataset_api_service,
        "get_model_config_from_provider_instance",
        lambda tenant_id, model_type, llm_id: metadata_calls.append((tenant_id, model_type, llm_id)) or {"max_tokens": 32768},
    )

    limits = dataset_api_service._graphrag_effective_limits(
        {"llm_id": "", "graphrag": {"entity_extract_max_completion_tokens": 0}},
        "tenant-1",
    )

    assert limits["available"] is True
    assert limits["context"]["effective"] == 32768
    assert metadata_calls[-1][2] == "tenant-default@default@Test"


def test_shared_dataset_diagnostics_use_owner_tenant_default_model(monkeypatch):
    dataset_api_service = _load_dataset_api_service_module(monkeypatch)
    metadata_calls = []
    tenant_calls = []
    parser_config = {"llm_id": "", "graphrag": {"entity_extract_max_completion_tokens": 0}}
    kb = SimpleNamespace(
        tenant_id="owner-tenant",
        parser_config=parser_config,
        to_dict=lambda: {"id": "kb-1", "parser_config": parser_config},
    )
    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "accessible", lambda *_args: True, raising=False)
    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "get_by_id", lambda *_args: (True, kb), raising=False)
    monkeypatch.setattr(dataset_api_service.DocumentService, "get_total_size_by_kb_id", lambda *_args: 0, raising=False)
    monkeypatch.setattr(dataset_api_service.Connector2KbService, "list_connectors", lambda *_args: [], raising=False)
    monkeypatch.setattr(
        dataset_api_service.TenantService,
        "get_by_id",
        lambda tenant_id: tenant_calls.append(tenant_id) or (True, SimpleNamespace(llm_id="owner-default@default@Test")),
    )
    monkeypatch.setattr(
        dataset_api_service,
        "get_model_config_from_provider_instance",
        lambda tenant_id, model_type, llm_id: metadata_calls.append((tenant_id, model_type, llm_id)) or {"max_tokens": 65536},
    )

    ok, result = dataset_api_service.get_dataset("kb-1", "member-tenant")

    assert ok is True
    assert result["graphrag_effective_limits"]["available"] is True
    assert result["graphrag_effective_limits"]["context"]["effective"] == 65536
    assert tenant_calls == ["owner-tenant"]
    assert metadata_calls[-1][0] == "owner-tenant"
    assert metadata_calls[-1][2] == "owner-default@default@Test"


def test_pause_index_is_fail_closed_and_preserves_the_task_row(monkeypatch):
    dataset_api_service = _load_dataset_api_service_module(monkeypatch)
    generation_advances = []
    monkeypatch.setattr(
        dataset_api_service,
        "advance_checkpoint_generation",
        lambda *args: generation_advances.append(args) or 1,
    )
    redis_mod = types.ModuleType("rag.utils.redis_conn")
    redis_result = {"ok": False}
    redis_mod.REDIS_CONN = SimpleNamespace(set=lambda *_args, **_kwargs: redis_result["ok"])
    monkeypatch.setitem(sys.modules, "rag.utils.redis_conn", redis_mod)

    pause_messages = []

    class _Field:
        def __add__(self, other):
            pause_messages.append(other)
            return self

        def __eq__(self, _other):
            return self

        def __ge__(self, _other):
            return self

        def __lt__(self, _other):
            return self

        def __and__(self, _other):
            return self

    updates = []

    class _Update:
        def where(self, *_args):
            return self

        def execute(self):
            return 1

    model = SimpleNamespace(
        id=_Field(),
        progress=_Field(),
        progress_msg=_Field(),
        update=lambda **values: (updates.append(values), _Update())[1],
    )
    deleted_tasks = []
    monkeypatch.setattr(dataset_api_service.TaskService, "model", model, raising=False)
    monkeypatch.setattr(dataset_api_service.TaskService, "delete_by_id", deleted_tasks.append, raising=False)

    kb = SimpleNamespace(id="kb-1", graphrag_task_id="task-1")
    kb_updates = []
    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "accessible", lambda *_args: True, raising=False)
    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "get_by_id", lambda _kb_id: (True, kb))
    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "update_by_id", lambda *args: kb_updates.append(args))

    ok, message = dataset_api_service.delete_index("kb-1", "tenant-1", "graph", wipe=False)
    assert ok is False
    assert message == "Failed to pause indexing task"
    assert updates == []
    assert kb_updates == []

    redis_result["ok"] = True
    ok, result = dataset_api_service.delete_index("kb-1", "tenant-1", "graph", wipe=False)

    assert ok is True
    assert result == {}
    assert deleted_tasks == [], "pause must retain the durable task row"
    assert updates and updates[0]["progress"] == -1
    assert pause_messages and "Task paused by user; resumable checkpoints preserved." in pause_messages[-1]
    assert kb_updates == [("kb-1", {"graphrag_task_id": "", "graphrag_task_finish_at": None})]
    assert generation_advances == [], "pause/resume must retain the checkpoint generation"


def test_full_graph_wipe_advances_the_generation_before_removing_artifacts(monkeypatch):
    dataset_api_service = _load_dataset_api_service_module(monkeypatch)
    deletes = []
    updates = []
    advances = []
    kb = SimpleNamespace(id="kb-1", tenant_id="owner-tenant", graphrag_task_id="")
    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "accessible", lambda *_args: True, raising=False)
    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "get_by_id", lambda *_args: (True, kb), raising=False)
    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "update_by_id", lambda *args: updates.append(args), raising=False)
    monkeypatch.setattr(
        dataset_api_service,
        "advance_checkpoint_generation",
        lambda *args: advances.append(args) or 1,
    )
    monkeypatch.setattr(
        dataset_api_service.settings,
        "docStoreConn",
        SimpleNamespace(delete=lambda *args: deletes.append(args)),
        raising=False,
    )

    lock_events = []
    phase_marker_module = sys.modules["rag.graphrag.phase_markers"]
    monkeypatch.setattr(
        phase_marker_module,
        "clear_phase_markers",
        lambda _kb_id, *_args, generation=0, **_kwargs: lock_events.append(("clear-superseded-markers", generation)),
    )

    class _RecordingLock:
        def __init__(self, key, **kwargs):
            lock_events.append(("init", key, kwargs))

        @staticmethod
        def acquire():
            lock_events.append(("acquire",))
            return True

        @staticmethod
        def release():
            lock_events.append(("release",))

    monkeypatch.setattr(dataset_api_service, "RedisDistributedLock", _RecordingLock)
    request_ids = iter(("request-one", "request-two"))
    monkeypatch.setattr(dataset_api_service, "uuid4", lambda: next(request_ids))
    generations = iter((1, 2))

    def advance(*args):
        generation = next(generations)
        advances.append(args)
        lock_events.append(("fence", generation))
        return generation

    monkeypatch.setattr(dataset_api_service, "advance_checkpoint_generation", advance)

    ok, result = dataset_api_service.delete_index("kb-1", "member-tenant", "graph", wipe=True)

    assert (ok, result) == (True, {})
    assert advances == [("owner-tenant", "kb-1")]
    assert deletes, "the graph artifact wipe runs only after the generation advance"
    assert deletes[-1][1] == "index_owner-tenant"
    assert updates == [("kb-1", {"graphrag_task_id": "", "graphrag_task_finish_at": None})]
    assert lock_events[0][1] == "graphrag_task_kb-1"
    assert lock_events[0][2]["blocking_timeout"] == dataset_api_service.GRAPHRAG_REBUILD_LOCK_BLOCKING_TIMEOUT_SECONDS
    assert lock_events[0][2]["lock_value"] == "rebuild:kb-1:request-one"
    assert lock_events.index(("acquire",)) < lock_events.index(("fence", 1)) < lock_events.index(("clear-superseded-markers", 0)) < lock_events.index(("release",))

    ok, result = dataset_api_service.delete_knowledge_graph("kb-1", "member-tenant")

    assert (ok, result) == (True, True)
    assert advances == [("owner-tenant", "kb-1"), ("owner-tenant", "kb-1")]
    lock_initializations = [event for event in lock_events if event[0] == "init"]
    assert lock_initializations[1][2]["lock_value"] == "rebuild:kb-1:request-two"
    assert lock_initializations[0][2]["lock_value"] != lock_initializations[1][2]["lock_value"]
    assert ("clear-superseded-markers", 1) in lock_events


def test_full_graph_wipe_fails_closed_without_artifacts_when_the_write_lock_is_unavailable(monkeypatch):
    dataset_api_service = _load_dataset_api_service_module(monkeypatch)
    advances = []
    deletes = []
    updates = []
    kb = SimpleNamespace(id="kb-1", tenant_id="tenant-1", graphrag_task_id="task-1")
    redis_mod = types.ModuleType("rag.utils.redis_conn")
    cancel_calls = []
    redis_mod.REDIS_CONN = SimpleNamespace(set=lambda *args: cancel_calls.append(args) or True)
    monkeypatch.setitem(sys.modules, "rag.utils.redis_conn", redis_mod)
    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "accessible", lambda *_args: True, raising=False)
    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "get_by_id", lambda *_args: (True, kb), raising=False)
    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "update_by_id", lambda *args: updates.append(args), raising=False)
    monkeypatch.setattr(dataset_api_service, "advance_checkpoint_generation", lambda *args: advances.append(args) or 1)
    monkeypatch.setattr(
        dataset_api_service.settings,
        "docStoreConn",
        SimpleNamespace(delete=lambda *args: deletes.append(args)),
        raising=False,
    )

    class _UnavailableLock:
        def __init__(self, *_args, **_kwargs):
            pass

        @staticmethod
        def acquire():
            return False

        @staticmethod
        def release():
            pytest.fail("an unacquired write lock must not be released")

    monkeypatch.setattr(dataset_api_service, "RedisDistributedLock", _UnavailableLock)
    deleted_tasks = []
    task_updates = []
    task_model = SimpleNamespace(
        update=lambda **values: task_updates.append(values) or pytest.fail("lock failure must not stop the live task"),
    )
    monkeypatch.setattr(dataset_api_service.TaskService, "model", task_model, raising=False)
    monkeypatch.setattr(dataset_api_service.TaskService, "delete_by_id", deleted_tasks.append, raising=False)

    assert dataset_api_service.delete_index("kb-1", "tenant-1", "graph", wipe=True) == (
        False,
        "Failed to acquire GraphRAG write lock",
    )
    assert advances == []
    assert deletes == []
    assert updates == []
    assert task_updates == []
    assert deleted_tasks == []
    assert cancel_calls == []


def test_full_graph_wipe_fails_closed_when_the_generation_fence_cannot_advance(monkeypatch):
    dataset_api_service = _load_dataset_api_service_module(monkeypatch)
    deletes = []
    updates = []
    kb = SimpleNamespace(id="kb-1", tenant_id="tenant-1", graphrag_task_id="")
    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "accessible", lambda *_args: True, raising=False)
    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "get_by_id", lambda *_args: (True, kb), raising=False)
    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "update_by_id", lambda *args: updates.append(args), raising=False)
    monkeypatch.setattr(
        dataset_api_service,
        "advance_checkpoint_generation",
        lambda *_args: (_ for _ in ()).throw(RuntimeError("Redis unavailable")),
    )
    monkeypatch.setattr(
        dataset_api_service.settings,
        "docStoreConn",
        SimpleNamespace(delete=lambda *args: deletes.append(args)),
        raising=False,
    )

    ok, result = dataset_api_service.delete_index("kb-1", "tenant-1", "graph", wipe=True)

    assert (ok, result) == (False, "Failed to invalidate GraphRAG checkpoints")
    assert deletes == []
    assert updates == []


def test_live_graph_wipe_stops_after_fence_then_deletes_the_task_once(monkeypatch):
    dataset_api_service = _load_dataset_api_service_module(monkeypatch)
    events = []
    messages = []
    deleted_tasks = []
    kb_updates = []
    kb = SimpleNamespace(id="kb-1", tenant_id="tenant-1", graphrag_task_id="task-1")

    redis_mod = types.ModuleType("rag.utils.redis_conn")
    redis_mod.REDIS_CONN = SimpleNamespace(set=lambda key, value: events.append(("cancel", key, value)) or True)
    monkeypatch.setitem(sys.modules, "rag.utils.redis_conn", redis_mod)
    monkeypatch.setattr(
        sys.modules["rag.graphrag.phase_markers"],
        "clear_phase_markers",
        lambda _kb_id, *_args, generation=0, **_kwargs: events.append(("clear-superseded-markers", generation)),
    )
    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "accessible", lambda *_args: True, raising=False)
    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "get_by_id", lambda *_args: (True, kb), raising=False)
    monkeypatch.setattr(
        dataset_api_service.KnowledgebaseService,
        "update_by_id",
        lambda *args: kb_updates.append(args) or events.append(("clear-task-identity",)),
        raising=False,
    )
    monkeypatch.setattr(
        dataset_api_service,
        "advance_checkpoint_generation",
        lambda *_args: events.append(("fence", 1)) or 1,
    )
    monkeypatch.setattr(
        dataset_api_service.settings,
        "docStoreConn",
        SimpleNamespace(delete=lambda *_args: events.append(("artifacts",))),
        raising=False,
    )
    monkeypatch.setattr(
        dataset_api_service.TaskService,
        "delete_by_id",
        lambda task_id: deleted_tasks.append(task_id) or events.append(("delete", task_id)),
        raising=False,
    )

    class _Field:
        def __add__(self, other):
            messages.append(other)
            return self

        def __eq__(self, _other):
            return self

        def __ge__(self, _other):
            return self

        def __lt__(self, _other):
            return self

        def __and__(self, _other):
            return self

    class _Update:
        def where(self, *_args):
            return self

        def execute(self):
            events.append(("stopped",))
            return 1

    monkeypatch.setattr(
        dataset_api_service.TaskService,
        "model",
        SimpleNamespace(
            id=_Field(),
            progress=_Field(),
            progress_msg=_Field(),
            update=lambda **_values: _Update(),
        ),
        raising=False,
    )

    ok, result = dataset_api_service.delete_index("kb-1", "tenant-1", "graph", wipe=True)

    assert (ok, result) == (True, {})
    assert ("cancel", "task-1-cancel", "x") in events
    assert messages and "GraphRAG checkpoints invalidated; rebuilding graph artifacts." in messages[-1]
    assert all("Task paused by user" not in message for message in messages)
    assert deleted_tasks == ["task-1"]
    assert (
        events.index(("fence", 1))
        < events.index(("clear-superseded-markers", 0))
        < events.index(("cancel", "task-1-cancel", "x"))
        < events.index(("stopped",))
        < events.index(("artifacts",))
        < events.index(("delete", "task-1"))
        < events.index(("clear-task-identity",))
    )
    assert kb_updates == [("kb-1", {"graphrag_task_id": "", "graphrag_task_finish_at": None})]


def test_live_graph_wipe_keeps_task_unchanged_when_the_fence_fails(monkeypatch):
    dataset_api_service = _load_dataset_api_service_module(monkeypatch)
    messages = []
    deleted_tasks = []
    deletes = []
    kb = SimpleNamespace(id="kb-1", tenant_id="tenant-1", graphrag_task_id="task-1")

    redis_mod = types.ModuleType("rag.utils.redis_conn")
    cancel_calls = []
    redis_mod.REDIS_CONN = SimpleNamespace(set=lambda *args: cancel_calls.append(args) or True)
    monkeypatch.setitem(sys.modules, "rag.utils.redis_conn", redis_mod)
    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "accessible", lambda *_args: True, raising=False)
    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "get_by_id", lambda *_args: (True, kb), raising=False)
    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "update_by_id", lambda *_args: pytest.fail("fence failure must not clear task identity"), raising=False)
    monkeypatch.setattr(
        dataset_api_service,
        "advance_checkpoint_generation",
        lambda *_args: (_ for _ in ()).throw(RuntimeError("Redis unavailable")),
    )
    monkeypatch.setattr(
        dataset_api_service.settings,
        "docStoreConn",
        SimpleNamespace(delete=lambda *_args: deletes.append(True)),
        raising=False,
    )
    monkeypatch.setattr(dataset_api_service.TaskService, "delete_by_id", deleted_tasks.append, raising=False)

    class _Field:
        def __add__(self, other):
            messages.append(other)
            return self

        def __eq__(self, _other):
            return self

        def __ge__(self, _other):
            return self

        def __lt__(self, _other):
            return self

        def __and__(self, _other):
            return self

    class _Update:
        def where(self, *_args):
            return self

        @staticmethod
        def execute():
            return 1

    monkeypatch.setattr(
        dataset_api_service.TaskService,
        "model",
        SimpleNamespace(
            id=_Field(),
            progress=_Field(),
            progress_msg=_Field(),
            update=lambda **_values: _Update(),
        ),
        raising=False,
    )

    ok, result = dataset_api_service.delete_index("kb-1", "tenant-1", "graph", wipe=True)

    assert (ok, result) == (False, "Failed to invalidate GraphRAG checkpoints")
    assert messages == []
    assert deleted_tasks == []
    assert deletes == []
    assert cancel_calls == []


def test_live_graph_wipe_continues_when_post_fence_cancel_marker_fails(monkeypatch, caplog):
    dataset_api_service = _load_dataset_api_service_module(monkeypatch)
    events = []
    deleted_tasks = []
    kb_updates = []
    kb = SimpleNamespace(id="kb-1", tenant_id="tenant-1", graphrag_task_id="task-1")

    def reject_post_fence_cancel(key, value):
        events.append(("cancel", key, value))
        raise RuntimeError("Redis unavailable")

    redis_mod = types.ModuleType("rag.utils.redis_conn")
    redis_mod.REDIS_CONN = SimpleNamespace(set=reject_post_fence_cancel)
    monkeypatch.setitem(sys.modules, "rag.utils.redis_conn", redis_mod)
    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "accessible", lambda *_args: True, raising=False)
    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "get_by_id", lambda *_args: (True, kb), raising=False)
    monkeypatch.setattr(
        dataset_api_service.KnowledgebaseService,
        "update_by_id",
        lambda *args: kb_updates.append(args) or events.append(("clear-task-identity",)),
        raising=False,
    )
    monkeypatch.setattr(
        dataset_api_service,
        "advance_checkpoint_generation",
        lambda *_args: events.append(("fence", 1)) or 1,
    )
    monkeypatch.setattr(
        sys.modules["rag.graphrag.phase_markers"],
        "clear_phase_markers",
        lambda _kb_id, *_args, generation=0, **_kwargs: events.append(("clear-superseded-markers", generation)),
    )
    monkeypatch.setattr(
        dataset_api_service.settings,
        "docStoreConn",
        SimpleNamespace(delete=lambda *_args: events.append(("artifacts",))),
        raising=False,
    )
    monkeypatch.setattr(
        dataset_api_service.TaskService,
        "delete_by_id",
        lambda task_id: deleted_tasks.append(task_id) or events.append(("delete", task_id)),
        raising=False,
    )

    class _Field:
        def __add__(self, _other):
            return self

        def __eq__(self, _other):
            return self

        def __ge__(self, _other):
            return self

        def __lt__(self, _other):
            return self

        def __and__(self, _other):
            return self

    class _Update:
        def where(self, *_args):
            return self

        def execute(self):
            events.append(("stopped",))
            return 1

    monkeypatch.setattr(
        dataset_api_service.TaskService,
        "model",
        SimpleNamespace(
            id=_Field(),
            progress=_Field(),
            progress_msg=_Field(),
            update=lambda **_values: _Update(),
        ),
        raising=False,
    )

    ok, result = dataset_api_service.delete_index("kb-1", "tenant-1", "graph", wipe=True)

    assert (ok, result) == (True, {})
    assert "failed to set post-fence cancel flag" in caplog.text
    assert deleted_tasks == ["task-1"]
    assert kb_updates == [("kb-1", {"graphrag_task_id": "", "graphrag_task_finish_at": None})]
    assert (
        events.index(("fence", 1))
        < events.index(("clear-superseded-markers", 0))
        < events.index(("cancel", "task-1-cancel", "x"))
        < events.index(("stopped",))
        < events.index(("artifacts",))
        < events.index(("delete", "task-1"))
    )


@pytest.mark.p2
@pytest.mark.asyncio
async def test_update_dataset_sparse_change_on_an_empty_dataset_is_a_bump_and_wipes_nothing(monkeypatch):
    """RC-267 (N-F, V14): the route's sparse wipe is gone; on a dataset with 0 points a sparse change is a
    generation bump (the next writer creates the new generation with the new vocabulary)."""
    dataset_api_service = _load_dataset_api_service_module(monkeypatch)
    calls = []

    class _DocStoreConn:
        def delete_sparse_vectors_by_kb(self, index_name, kb_id):
            calls.append(("wipe", index_name, kb_id))
            return 1

        def count_points_exact(self, collection, kb_id=None):
            calls.append(("count", collection, kb_id))
            return 0

    kb = SimpleNamespace(
        id="kb-1",
        tenant_id="tenant-1",
        name="Vision KB",
        parser_id="naive",
        pipeline_id="",
        chunk_num=0,
        embd_id="embd-1",
        pagerank=0,
        parser_config={
            "enable_vision_rag": True,
            "vision_sparse_mode": "sentence_transformers",
            "vision_sparse_model_id": "old-model",
        },
        to_dict=lambda: {"id": "kb-1", "name": "Vision KB"},
    )

    monkeypatch.setattr(dataset_api_service.settings, "docStoreConn", _DocStoreConn(), raising=False)
    monkeypatch.setattr(dataset_api_service, "_verify_vision_retrieval_selection", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        dataset_api_service.KnowledgebaseService,
        "get_kb_by_id",
        lambda *_args, **_kwargs: [kb],
    )
    monkeypatch.setattr(
        dataset_api_service.KnowledgebaseService,
        "get_or_none",
        lambda **_kwargs: kb,
    )
    monkeypatch.setattr(
        dataset_api_service.KnowledgebaseService,
        "update_by_id",
        lambda *_args, **_kwargs: True,
    )
    monkeypatch.setattr(
        dataset_api_service.KnowledgebaseService,
        "get_by_id",
        lambda _kb_id: (True, kb),
    )

    ok, result = await dataset_api_service.update_dataset(
            "tenant-1",
            "kb-1",
            {
                "parser_config": {
                    "vision_sparse_mode": "bm25",
                    "vision_sparse_model_id": "new-model",
                }
            },
    )

    assert ok is True
    assert result["id"] == "kb-1"
    assert sorted(calls) == [("count", "ragflow_tenant-1_kb-1_vision", None), ("count", "ragflow_tenant-1_vision", "kb-1")]
    assert dataset_api_service.KnowledgebaseService.bumps == [("kb-1", 0)]


def test_wiping_the_text_graph_leaves_the_visual_graph_alone(monkeypatch):
    """Both graphs live in the same KG storage and share `knowledge_graph_kwd`
    values, so deleting by kwd alone destroyed the visual graph as a side effect
    of removing the text graph — inverted, since the visual graph is the primary
    artifact on a vision KB and the costlier one to rebuild.

    Executed against Qdrant's real `_matches_condition` rather than asserted on
    the condition dict: the entire bug class here is a filter that an engine
    accepts and then quietly ignores. (Qdrant's store-side filter builder and the
    ES/OpenSearch query shapes are covered by their own tests — this one is about
    the wipe's condition meaning what it says.)
    """
    dataset_api_service = _load_dataset_api_service_module(monkeypatch)
    dataset_api_service.settings.DOC_ENGINE = "qdrant"
    condition = dict(dataset_api_service.graphrag_row_delete_condition())
    monkeypatch.undo()

    from rag.utils.qdrant_conn import QdrantConnection
    from rag.visual_graph import VISUAL_GRAPH_MARKER, VISUAL_GRAPH_MARKER_FIELD

    condition["kb_id"] = "kb-1"

    visual_row = {"kb_id": "kb-1", "knowledge_graph_kwd": "entity", VISUAL_GRAPH_MARKER_FIELD: VISUAL_GRAPH_MARKER}
    text_row = {"kb_id": "kb-1", "knowledge_graph_kwd": "entity"}
    text_relation = {"kb_id": "kb-1", "knowledge_graph_kwd": "relation"}

    assert not QdrantConnection._matches_condition("a", visual_row, condition), "the text-graph wipe still matches a visual-graph row"
    assert QdrantConnection._matches_condition("b", text_row, condition), "the wipe no longer removes text entities"
    assert QdrantConnection._matches_condition("c", text_relation, condition), "the wipe no longer removes text relations"


def test_fixed_schema_engines_get_no_marker_predicate(monkeypatch):
    """Infinity and OceanBase/SeekDB declare their columns up front and have no
    `visual_graph_kwd`, so neither can EXPRESS the exclusion — Infinity asserts
    an `exists` target is a real column and raises, and OceanBase's filter
    builder silently drops an unrecognised one, leaving an unscoped wipe that
    looks scoped.

    Omission is safe there because of the builder's Qdrant-only gate, NOT because
    those engines cannot store the field: OceanBase keeps unknown fields in
    `extra` (codex review 2026-08-02)."""
    dataset_api_service = _load_dataset_api_service_module(monkeypatch)
    from rag.visual_graph import VISUAL_GRAPH_MARKER_FIELD

    def _excluded(condition):
        fields = (condition.get("must_not") or {}).get("exists") or []
        return [fields] if isinstance(fields, str) else list(fields)

    # Invariant 229: Infinity now carries the `compile_kwd` exclusion (a real column there), never the marker.
    for engine in ("infinity", "oceanbase", "seekdb"):
        dataset_api_service.settings.DOC_ENGINE = engine
        assert VISUAL_GRAPH_MARKER_FIELD not in _excluded(dataset_api_service.graphrag_row_delete_condition()), f"{engine} cannot express the marker predicate, but the wipe still sends it"
    for engine in ("elasticsearch", "opensearch", "qdrant"):
        dataset_api_service.settings.DOC_ENGINE = engine
        assert VISUAL_GRAPH_MARKER_FIELD in _excluded(dataset_api_service.graphrag_row_delete_condition()), f"{engine} can express the marker predicate but the wipe no longer sends it"


def test_seekdb_is_not_missed_by_a_deny_list(monkeypatch):
    """`DOC_ENGINE=seekdb` runs on the OceanBase connection but does NOT set
    `DOC_ENGINE_OCEANBASE`, so a deny-list keyed on that flag silently misses it.
    The capability list must be positive."""
    import ast
    import inspect

    dataset_api_service = _load_dataset_api_service_module(monkeypatch)

    source = inspect.getsource(dataset_api_service.graphrag_row_delete_condition)
    tree = ast.parse(__import__("textwrap").dedent(source))
    tests = [ast.unparse(n.test) for n in ast.walk(tree) if isinstance(n, ast.If)]
    assert any("ENGINES_THAT_CAN_EXCLUDE_VISUAL_ROWS" in t for t in tests), f"the engine gate is not driven by the positive capability list: {tests}"
    assert not any("DOC_ENGINE_OCEANBASE" in t or "DOC_ENGINE_INFINITY" in t for t in tests), "the gate uses a deny-list of fixed-schema flags, which misses DOC_ENGINE=seekdb"


def test_the_exclusion_is_expressed_as_an_exists_check(monkeypatch):
    """`exists` is the form every schemaless engine expresses, and it is exact:
    visual rows always set the marker, text rows never do.

    Historically this also protected against Elasticsearch's delete, which
    parsed only the `exists` sub-key and silently dropped field conditions — so
    the field form would have wiped the visual graph on the DEFAULT engine while
    passing on Qdrant. That asymmetry is fixed in `es_conn.delete` as part of the
    same change, but the `exists` form remains the right contract."""
    dataset_api_service = _load_dataset_api_service_module(monkeypatch)
    from rag.visual_graph import VISUAL_GRAPH_MARKER_FIELD

    dataset_api_service.settings.DOC_ENGINE = "elasticsearch"
    must_not = dataset_api_service.graphrag_row_delete_condition().get("must_not")
    # Invariant 229 adds `compile_kwd` to the same `exists` list.
    assert isinstance(must_not, dict) and set(must_not.get("exists") or []) == {"compile_kwd", VISUAL_GRAPH_MARKER_FIELD}, f"the exclusion is not expressed as an `exists` check and will be dropped by Elasticsearch: {must_not}"


def test_all_text_graph_wipe_routes_use_the_scoped_canonical_path(monkeypatch):
    """The deprecated path delegates to the single scoped wipe implementation.

    Asserts the CONDITION ARGUMENT of the canonical delete, not a substring.
    An earlier version accepted any call mentioning `id`, which every call does
    via `dataset_id`, so an unscoped condition passed in through a variable
    slipped straight through the check that named that exact regression (codex
    review 2026-08-02).
    """
    import ast
    import inspect

    dataset_api_service = _load_dataset_api_service_module(monkeypatch)

    tree = ast.parse(inspect.getsource(dataset_api_service))
    canonical = next((n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "delete_index"), None)
    deprecated = next((n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "delete_knowledge_graph"), None)
    assert canonical is not None
    assert deprecated is not None
    assert any(isinstance(n, ast.Call) and getattr(n.func, "id", "") == "delete_index" for n in ast.walk(deprecated)), "deprecated delete_knowledge_graph must delegate to the canonical wipe path"
    inline = [ast.unparse(n) for n in ast.walk(canonical) if isinstance(n, ast.Dict) and "knowledge_graph_kwd" in ast.unparse(n)]
    assert not inline, f"delete_index builds a graph-row delete condition inline: {inline}"
    deletes = [n for n in ast.walk(canonical) if isinstance(n, ast.Call) and "docStoreConn.delete" in ast.unparse(n.func)]
    assert any(c.args and ast.unparse(c.args[0]).startswith("graphrag_row_delete_condition(") for c in deletes), "delete_index never wipes graph rows through graphrag_row_delete_condition()"


@pytest.mark.asyncio
async def test_the_visual_graph_only_builds_on_qdrant():
    """The whole reason a fixed-schema engine can safely receive the bare wipe.

    NOT because its schema lacks the column — OceanBase keeps unknown fields in
    `extra`, so absence proves nothing. Visual rows exist on Qdrant alone because
    the builder refuses to run anywhere else.

    EXECUTED against a non-Qdrant connection that DOES expose `.client`: the old
    guard tested for that attribute and called it an engine check, but OceanBase
    exposes one too, so it passed the gate and failed later inside a
    Qdrant-specific call (codex review 2026-08-02). Searching the module for the
    error string could not catch that.
    """
    import pytest

    from common import settings
    from rag import visual_graph

    class _NotQdrantButHasAClient:
        client = object()

    original_engine, original_conn = settings.DOC_ENGINE_QDRANT, settings.docStoreConn
    settings.DOC_ENGINE_QDRANT = False
    settings.docStoreConn = _NotQdrantButHasAClient()
    try:
        with pytest.raises(RuntimeError, match="requires the Qdrant doc engine"):
            await visual_graph.run_visual_graph_for_kb(tenant_id="t", kb_id="kb", embedding_model=None, parser_config={})
    finally:
        settings.DOC_ENGINE_QDRANT, settings.docStoreConn = original_engine, original_conn


# Invariant 176 (F-SET-8): a top-level `ext` must not write server-owned dataset columns.


def _ext_update_stubs(monkeypatch, dataset_api_service, captured):
    kb = SimpleNamespace(
        id="kb-1",
        tenant_id="tenant-1",
        name="KB",
        parser_id="naive",
        pipeline_id="",
        chunk_num=5,
        embd_id="embd-1",
        pagerank=0,
        parser_config={},
        to_dict=lambda: {"id": "kb-1", "name": "KB"},
    )
    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "get_kb_by_id", lambda *_a, **_k: [kb])
    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "get_or_none", lambda **_k: kb)
    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "get_by_id", lambda _id: (True, kb))

    def update_by_id(_kb_id, data):
        captured.update(data)
        return True

    monkeypatch.setattr(dataset_api_service.KnowledgebaseService, "update_by_id", update_by_id)


@pytest.mark.asyncio
@pytest.mark.parametrize("ext", [
    {"tenant_id": "tenant-2"},
    {"chunk_num": 0},
    {"id": "x" * 32},
    {"created_by": "victim"},
    {"parser_config": {"chunk_token_num": 1}},
    {"similarity_threshold": 0.2, "status": "0"},
])
async def test_update_dataset_refuses_ext_keys_outside_the_allow_list(monkeypatch, ext):
    dataset_api_service = _load_dataset_api_service_module(monkeypatch)
    captured = {}
    _ext_update_stubs(monkeypatch, dataset_api_service, captured)

    ok, message = await dataset_api_service.update_dataset("tenant-1", "kb-1", {"ext": dict(ext)})

    assert ok is False
    assert "'ext' may only set" in message
    assert captured == {}


@pytest.mark.asyncio
async def test_update_dataset_accepts_the_tunable_ext_columns(monkeypatch):
    dataset_api_service = _load_dataset_api_service_module(monkeypatch)
    captured = {}
    _ext_update_stubs(monkeypatch, dataset_api_service, captured)

    ok, _ = await dataset_api_service.update_dataset(
        "tenant-1", "kb-1", {"ext": {"similarity_threshold": 0.25, "vector_similarity_weight": 1}}
    )

    assert ok is True
    assert captured["similarity_threshold"] == 0.25
    assert captured["vector_similarity_weight"] == 1.0
    assert "tenant_id" not in captured


@pytest.mark.asyncio
@pytest.mark.parametrize("value", [1.5, -0.1, "0.2", True, None])
async def test_update_dataset_refuses_an_out_of_range_ext_value(monkeypatch, value):
    dataset_api_service = _load_dataset_api_service_module(monkeypatch)
    captured = {}
    _ext_update_stubs(monkeypatch, dataset_api_service, captured)

    ok, message = await dataset_api_service.update_dataset("tenant-1", "kb-1", {"ext": {"similarity_threshold": value}})

    assert ok is False
    assert "between 0 and 1" in message
    assert captured == {}


@pytest.mark.asyncio
async def test_create_dataset_refuses_server_owned_ext_keys(monkeypatch):
    dataset_api_service = _load_dataset_api_service_module(monkeypatch)
    created = []
    monkeypatch.setattr(
        dataset_api_service.KnowledgebaseService,
        "create_with_name",
        lambda **kwargs: created.append(kwargs) or (True, kwargs),
        raising=False,
    )

    ok, message = await dataset_api_service.create_dataset(
        "tenant-1", {"name": "n", "parser_id": "naive", "ext": {"created_by": "victim", "chunk_num": 99}}
    )

    assert ok is False
    assert "refused: chunk_num, created_by" in message
    assert created == []


def test_create_with_name_keeps_server_owned_identity(monkeypatch):
    from api.db.services import knowledgebase_service

    service = knowledgebase_service.KnowledgebaseService
    monkeypatch.setattr(service, "query", lambda **_k: [], raising=False)
    monkeypatch.setattr(knowledgebase_service, "duplicate_name", lambda _q, name, **_k: name)
    monkeypatch.setattr(
        knowledgebase_service.TenantService, "get_by_id", lambda _id: (True, SimpleNamespace(llm_id="chat@x"))
    )
    monkeypatch.setattr(knowledgebase_service, "get_parser_config", lambda _p, cfg: dict(cfg or {}))

    # The undecorated body: no database connection in a unit test.
    create_with_name = service.__dict__["create_with_name"].__func__.__wrapped__
    ok, payload = create_with_name(
        service, name="n", tenant_id="tenant-1", parser_id="naive", id="x" * 32, created_by="victim", description="d"
    )

    assert ok is True
    assert payload["id"] != "x" * 32
    assert payload["created_by"] == "tenant-1"
    assert payload["tenant_id"] == "tenant-1"
    assert payload["description"] == "d"


# RC-239: a chunk-method switch sent without a parser_config rebuilds the config from the
# new method's defaults. Dataset-owned settings that do not depend on the method must survive.


_RC239_CARRIED = {
    "symbol_domain": "tcm",
    "visual_graph_enabled": False,  # a stored false must survive: the reader's off-state
    "visual_graph_neighbor_k": 4,
    "vision_score_threshold": 0.4,
    "vision_pool_strategy": "gaussian",
    "vision_autocrop": False,  # reader defaults to True, so a dropped False turns it on
    "ocr": {"mode": "force"},
    "enable_vision_rag": True,  # the shared vision set, carried before RC-239 too
}
_RC239_RESET = {"mineru_lang": "English", "tag_kb_ids": ["kb-tags"], "chunk_token_num": 128}


async def _rc239_switch(monkeypatch, stored, request, get_parser_config):
    dataset_api_service = _load_dataset_api_service_module(monkeypatch)
    captured = {}
    _ext_update_stubs(monkeypatch, dataset_api_service, captured)
    dataset_api_service.KnowledgebaseService.get_or_none().parser_config = stored
    monkeypatch.setattr(dataset_api_service, "get_parser_config", get_parser_config)
    monkeypatch.setattr(dataset_api_service, "_verify_vision_retrieval_selection", lambda *_a, **_k: None)
    ok, message = await dataset_api_service.update_dataset("tenant-1", "kb-1", request)
    assert ok is True, message
    return captured["parser_config"]


# The REST route turns a `{}` parser_config into None (UpdateDatasetReq), so these are its two shapes.
@pytest.mark.asyncio
@pytest.mark.parametrize("extra", [{}, {"parser_config": None}])
async def test_update_dataset_method_switch_keeps_method_independent_fork_keys(monkeypatch, extra):
    stored = await _rc239_switch(
        monkeypatch,
        {**_RC239_CARRIED, **_RC239_RESET},
        {"parser_id": "book", **extra},
        lambda method, _cfg: {"chunk_token_num": 512, "method": method},
    )

    for key, value in _RC239_CARRIED.items():
        assert key in stored and stored[key] == value, key
    # Method-dependent and upstream-owned keys reset: dropped or the new method's default.
    assert "mineru_lang" not in stored
    assert "tag_kb_ids" not in stored
    assert stored["chunk_token_num"] == 512
    assert stored["method"] == "book"


@pytest.mark.asyncio
async def test_update_dataset_method_switch_on_a_fresh_dataset_stores_exactly_the_defaults(monkeypatch):
    from api.utils.api_utils import get_parser_config as real_defaults

    fresh = {**real_defaults("naive", None), "llm_id": "chat@x"}
    # The real helper itself (not a wrapper), so a branch that passed the stored config as the
    # second argument would merge the old keys back in and fail here (sol code r1 F1).
    stored = await _rc239_switch(monkeypatch, fresh, {"parser_id": "qa"}, real_defaults)

    assert stored == real_defaults("qa", None)


def test_every_dropped_parser_config_field_is_classified(monkeypatch):
    """RC-239: a field that a chunk-method switch drops must be classified as carried or reset-by-design.
    Carried = METHOD_INDEPENDENT_FORK_KEYS (production constant); the reset list is the enumeration's B + C1 + C3."""
    from api.utils.api_utils import get_parser_config
    from api.utils.validation_utils import ParserConfig
    from rag.utils.vision_rag import VISION_PARSER_CONFIG_KEYS

    methods = ["naive", "qa", "tag", "resume", "manual", "table", "paper", "book", "laws", "presentation", "one",
               "knowledge_graph", "email", "picture", "audio"]
    in_defaults = set().union(*((get_parser_config(m, None) or {}).keys() for m in methods))
    dropped = set(ParserConfig.model_fields) - in_defaults - set(VISION_PARSER_CONFIG_KEYS)
    reset_by_design = {
        # B: depends on the chunk method
        "mineru_parse_method", "mineru_lang", "mineru_formula_enable", "mineru_table_enable",
        "table_column_mode", "table_column_names", "table_column_roles", "toc_extraction", "enable_children",
        # C1: upstream-owned; upstream's switch contract resets them (lab register candidate)
        "llm_id", "tenant_llm_id", "tag_kb_ids", "metadata", "enable_metadata", "built_in_metadata",
        "filename_embd_weight", "overlapped_percent", "pages", "compilation_template_group_id", "ext",
        "task_page_size",
        # C3: no backend reader (the web dialog maps it onto two method defaults)
        "image_table_context_window",
    }
    carried = _load_dataset_api_service_module(monkeypatch).METHOD_INDEPENDENT_FORK_KEYS

    assert not (carried & reset_by_design)
    assert dropped == carried | reset_by_design, {
        "unclassified": sorted(dropped - carried - reset_by_design),
        "stale": sorted((carried | reset_by_design) - dropped),
    }


def _load_api_test_configs(monkeypatch):
    # configs.py calls pytest.exit at import without these, which would end this whole session.
    for name in ("ZHIPU_AI_API_KEY", "SILICONFLOW_API_KEY"):
        monkeypatch.setenv(name, "unit-test")
    path = Path(__file__).resolve().parents[5] / "test/testcases/configs.py"
    spec = importlib.util.spec_from_file_location("_rc248_api_test_configs", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# RC-248: the API-tier switch tests (test_http_api and restful_api test_update/test_datasets) expect
# `with_fork_method_defaults` from test/testcases/configs.py. Tie it to the real helper and the real
# switch branch, with the two environment-driven keys set to values no default carries.
@pytest.mark.asyncio
async def test_api_tier_switch_expectation_matches_the_server(monkeypatch):
    monkeypatch.setenv("VISION_SPARSE_MODE", "rc248-mode")
    monkeypatch.setenv("VISION_SPARSE_MODEL", "rc248-model")
    from api.utils.api_utils import get_parser_config as real_defaults

    configs = _load_api_test_configs(monkeypatch)
    # The dataset was created under another environment, so a carried value differs from a re-defaulted one.
    fresh = {
        **real_defaults("naive", None),
        "llm_id": "chat@x",
        "vision_sparse_mode": "stored-mode",
        "vision_sparse_model_id": "stored-model",
    }
    stored = await _rc239_switch(monkeypatch, fresh, {"parser_id": "qa"}, real_defaults)
    upstream_qa = {
        "raptor": {"use_raptor": False},
        "graphrag": {"use_graphrag": False},
        "image_context_size": 0,
        "table_context_size": 0,
    }

    assert real_defaults("qa", None)["vision_sparse_mode"] == "rc248-mode"
    assert stored["vision_sparse_mode"] == "stored-mode"
    assert stored == configs.with_fork_method_defaults(upstream_qa, fresh)
