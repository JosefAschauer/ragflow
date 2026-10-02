import importlib.util
import sys
import types
from pathlib import Path
from types import SimpleNamespace


def _load_tenant_llm_service(monkeypatch, providers):
    path = Path(__file__).resolve().parents[5] / "api/db/services/tenant_llm_service.py"

    api_pkg = types.ModuleType("api")
    api_pkg.__path__ = []
    api_db_pkg = types.ModuleType("api.db")
    api_db_pkg.__path__ = []
    api_db_services_pkg = types.ModuleType("api.db.services")
    api_db_services_pkg.__path__ = []
    common_pkg = types.ModuleType("common")
    common_pkg.__path__ = []

    fake_settings = types.ModuleType("common.settings")
    fake_settings.FACTORY_LLM_INFOS = [{"name": p} for p in providers]

    fake_constants = types.ModuleType("common.constants")
    fake_constants.LLMType = SimpleNamespace(
        CHAT=SimpleNamespace(value="chat"),
        IMAGE2TEXT=SimpleNamespace(value="image2text"),
        EMBEDDING=SimpleNamespace(value="embedding"),
    )
    for attr in (
        "MINERU_DEFAULT_CONFIG",
        "MINERU_ENV_KEYS",
        "OPENDATALOADER_DEFAULT_CONFIG",
        "OPENDATALOADER_ENV_KEYS",
        "PADDLEOCR_DEFAULT_CONFIG",
        "PADDLEOCR_ENV_KEYS",
    ):
        setattr(fake_constants, attr, {})

    fake_peewee = types.ModuleType("peewee")
    fake_peewee.IntegrityError = type("IntegrityError", (Exception,), {})

    fake_langfuse = types.ModuleType("langfuse")
    fake_langfuse.Langfuse = object

    fake_db_models = types.ModuleType("api.db.db_models")
    fake_db_models.DB = SimpleNamespace(connection_context=lambda: (lambda fn: fn))
    fake_db_models.LLMFactories = object
    fake_db_models.TenantLLM = object

    fake_common_service = types.ModuleType("api.db.services.common_service")
    fake_common_service.CommonService = object

    fake_langfuse_service = types.ModuleType("api.db.services.langfuse_service")
    fake_langfuse_service.TenantLangfuseService = object

    fake_user_service = types.ModuleType("api.db.services.user_service")
    fake_user_service.TenantService = object

    fake_rag_llm = types.ModuleType("rag.llm")
    for name in (
        "ChatModel",
        "CvModel",
        "EmbeddingModel",
        "OcrModel",
        "RerankModel",
        "Seq2txtModel",
        "TTSModel",
        "VisionRetrievalModel",
        "VisionRerankModel",
    ):
        setattr(fake_rag_llm, name, {})
    fake_rag_pkg = types.ModuleType("rag")
    fake_rag_pkg.__path__ = []

    for name, module in (
        ("api", api_pkg),
        ("api.db", api_db_pkg),
        ("api.db.services", api_db_services_pkg),
        ("common", common_pkg),
        ("common.settings", fake_settings),
        ("common.constants", fake_constants),
        ("peewee", fake_peewee),
        ("langfuse", fake_langfuse),
        ("api.db.db_models", fake_db_models),
        ("api.db.services.common_service", fake_common_service),
        ("api.db.services.langfuse_service", fake_langfuse_service),
        ("api.db.services.user_service", fake_user_service),
        ("rag", fake_rag_pkg),
        ("rag.llm", fake_rag_llm),
    ):
        monkeypatch.setitem(sys.modules, name, module)

    monkeypatch.setattr(common_pkg, "settings", fake_settings, raising=False)

    module_name = "ragflow_p1_test_tenant_llm_service"
    sys.modules.pop(module_name, None)
    spec = importlib.util.spec_from_file_location(module_name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_three_part_id_drops_instance_when_provider_known(monkeypatch):
    mod = _load_tenant_llm_service(monkeypatch, ["OpenAI-API-Compatible"])
    pure, fid = mod.TenantLLMService.split_model_name_and_factory(
        "deepseek-V4-Pro@default@OpenAI-API-Compatible"
    )
    assert (pure, fid) == ("deepseek-V4-Pro", "OpenAI-API-Compatible")


def test_three_part_id_with_slash_model_name(monkeypatch):
    mod = _load_tenant_llm_service(monkeypatch, ["HuggingFace"])
    pure, fid = mod.TenantLLMService.split_model_name_and_factory(
        "jinaai/jina-embeddings-v4@default@HuggingFace"
    )
    assert (pure, fid) == ("jinaai/jina-embeddings-v4", "HuggingFace")


def test_three_part_id_unknown_provider_keeps_legacy_reading(monkeypatch):
    mod = _load_tenant_llm_service(monkeypatch, ["OpenAI-API-Compatible"])
    pure, fid = mod.TenantLLMService.split_model_name_and_factory(
        "weird@model@name"
    )
    assert (pure, fid) == ("weird@model", "name")


def test_two_part_id_known_provider(monkeypatch):
    mod = _load_tenant_llm_service(monkeypatch, ["VLLM"])
    pure, fid = mod.TenantLLMService.split_model_name_and_factory("minicpm-v@VLLM")
    assert (pure, fid) == ("minicpm-v", "VLLM")


def test_two_part_id_unknown_provider_treated_as_name(monkeypatch):
    mod = _load_tenant_llm_service(monkeypatch, ["VLLM"])
    pure, fid = mod.TenantLLMService.split_model_name_and_factory("gpt-4@2024")
    assert (pure, fid) == ("gpt-4@2024", None)


def test_single_segment_name(monkeypatch):
    mod = _load_tenant_llm_service(monkeypatch, ["VLLM"])
    pure, fid = mod.TenantLLMService.split_model_name_and_factory("text-embedding-3")
    assert (pure, fid) == ("text-embedding-3", None)


def test_empty_or_non_string(monkeypatch):
    mod = _load_tenant_llm_service(monkeypatch, ["VLLM"])
    assert mod.TenantLLMService.split_model_name_and_factory("") == ("", None)
    assert mod.TenantLLMService.split_model_name_and_factory(None) == (None, None)
