import importlib.util
import sys
import types
from pathlib import Path
from types import SimpleNamespace


def _load_models_api_service(monkeypatch):
    path = Path(__file__).resolve().parents[5] / "api/apps/services/models_api_service.py"

    common_pkg = types.ModuleType("common")
    common_pkg.__path__ = []
    fake_constants = types.ModuleType("common.constants")
    fake_constants.ActiveStatusEnum = SimpleNamespace(
        ACTIVE=SimpleNamespace(value="active"),
        INACTIVE=SimpleNamespace(value="inactive"),
    )
    fake_constants.LLMType = SimpleNamespace(EMBEDDING=SimpleNamespace(value="embedding"))

    fake_settings = types.ModuleType("common.settings")
    fake_settings.FACTORY_LLM_INFOS = [
        {
            "name": "ProviderA",
            "llm": [
                {"llm_name": "vision-encoder", "model_type": "vision_retrieval"},
                {"llm_name": "vision-reranker", "model_type": "vision_rerank"},
            ],
        }
    ]

    api_pkg = types.ModuleType("api")
    api_pkg.__path__ = []
    api_apps_pkg = types.ModuleType("api.apps")
    api_apps_pkg.__path__ = []
    api_apps_services_pkg = types.ModuleType("api.apps.services")
    api_apps_services_pkg.__path__ = []
    api_db_pkg = types.ModuleType("api.db")
    api_db_pkg.__path__ = []
    api_db_joint_pkg = types.ModuleType("api.db.joint_services")
    api_db_joint_pkg.__path__ = []
    api_db_services_pkg = types.ModuleType("api.db.services")
    api_db_services_pkg.__path__ = []
    api_utils_pkg = types.ModuleType("api.utils")
    api_utils_pkg.__path__ = []
    fake_model_utils = types.ModuleType("api.utils.model_utils")
    model_bits = {
        "chat": 1,
        "embedding": 2,
        "vision_retrieval": 128,
        "vision_rerank": 256,
    }
    fake_model_utils.calculate_model_type = lambda values: sum(
        model_bits.get(value, 0) for value in ([values] if isinstance(values, str) else values)
    )
    fake_model_utils.get_model_type_human = lambda value: [
        name for name, bit in model_bits.items() if value & bit
    ]

    fake_joint = types.ModuleType("api.db.joint_services.tenant_model_service")
    fake_joint.ensure_mineru_from_env = lambda *_args, **_kwargs: None
    fake_joint.ensure_opendataloader_from_env = lambda *_args, **_kwargs: None
    fake_joint.ensure_paddleocr_from_env = lambda *_args, **_kwargs: None
    fake_joint.ensure_vision_retrieval_from_env = lambda *_args, **_kwargs: None
    fake_joint.resolve_model_id = lambda _tenant_id, model_type, _default_model: f"{model_type}-model-id"

    provider = SimpleNamespace(id="provider-1")
    instance = SimpleNamespace(id="instance-1")
    updates = []

    fake_provider_service = types.ModuleType("api.db.services.tenant_model_provider_service")
    fake_provider_service.TenantModelProviderService = SimpleNamespace(
        get_by_tenant_id_and_provider_name=lambda tenant_id, provider_name: provider
        if tenant_id == "tenant-1" and provider_name == "ProviderA"
        else None,
        get_by_tenant_id=lambda _tenant_id: [provider],
    )
    fake_instance_service = types.ModuleType("api.db.services.tenant_model_instance_service")
    fake_instance_service.TenantModelInstanceService = SimpleNamespace(
        get_by_provider_id_and_instance_name=lambda provider_id, instance_name: instance
        if provider_id == "provider-1" and instance_name == "default"
        else None,
    )
    fake_model_service = types.ModuleType("api.db.services.tenant_model_service")
    def _model_by_name(_provider_id, _instance_id, model_name):
        model_type = {
            "vision-encoder": model_bits["vision_retrieval"],
            "vision-reranker": model_bits["vision_rerank"],
        }.get(model_name)
        return SimpleNamespace(status="active", model_type=model_type) if model_type else None

    fake_model_service.TenantModelService = SimpleNamespace(
        get_by_provider_id_and_instance_id_and_model_type_and_model_name=lambda *_args, **_kwargs: None,
        get_by_provider_id_and_instance_id_and_model_name=_model_by_name,
    )
    legacy_models = {
        ("tenant-1", "legacy-embed@LegacyProvider", "embedding"): SimpleNamespace(
            status="1",
            llm_name="legacy-embed",
            llm_factory="LegacyProvider",
            model_type="embedding",
            api_key="legacy-key",
        )
    }
    fake_tenant_llm_service = types.ModuleType("api.db.services.tenant_llm_service")
    fake_tenant_llm_service.TenantLLMService = SimpleNamespace(
        get_api_key=lambda tenant_id, model_name, model_type=None: legacy_models.get((tenant_id, model_name, model_type)),
        query=lambda **_kwargs: [],
    )
    fake_user_service = types.ModuleType("api.db.services.user_service")
    tenant = SimpleNamespace(
        id="tenant-1",
        llm_id="",
        embd_id="",
        vision_retrieval_id="",
        img2txt_id="",
        asr_id="",
        rerank_id="",
        vision_rerank_id="",
        tts_id="",
        ocr_id="",
    )
    fake_user_service.TenantService = SimpleNamespace(
        get_by_id=lambda tenant_id: (tenant_id == "tenant-1", tenant),
        update_by_id=lambda tenant_id, values: updates.append((tenant_id, values)),
    )

    for name, module in (
        ("common", common_pkg),
        ("common.constants", fake_constants),
        ("common.settings", fake_settings),
        ("api", api_pkg),
        ("api.apps", api_apps_pkg),
        ("api.apps.services", api_apps_services_pkg),
        ("api.db", api_db_pkg),
        ("api.db.joint_services", api_db_joint_pkg),
        ("api.db.joint_services.tenant_model_service", fake_joint),
        ("api.db.services", api_db_services_pkg),
        ("api.utils", api_utils_pkg),
        ("api.utils.model_utils", fake_model_utils),
        ("api.db.services.tenant_model_provider_service", fake_provider_service),
        ("api.db.services.tenant_model_instance_service", fake_instance_service),
        ("api.db.services.tenant_model_service", fake_model_service),
        ("api.db.services.tenant_llm_service", fake_tenant_llm_service),
        ("api.db.services.user_service", fake_user_service),
    ):
        monkeypatch.setitem(sys.modules, name, module)

    monkeypatch.setattr(common_pkg, "settings", fake_settings, raising=False)

    module_name = "ragflow_p1_test_models_api_service"
    sys.modules.pop(module_name, None)
    spec = importlib.util.spec_from_file_location(module_name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    module._updates = updates
    module._tenant = tenant
    return module


def test_set_default_models_accepts_canonical_vision_model_types(monkeypatch):
    models_api_service = _load_models_api_service(monkeypatch)

    assert models_api_service.set_tenant_default_models(
        "tenant-1",
        "ProviderA",
        "default",
        "vision-encoder",
        "vision_retrieval",
    ) == (True, "success")
    assert models_api_service.set_tenant_default_models(
        "tenant-1",
        "ProviderA",
        "default",
        "vision-reranker",
        "vision_rerank",
    ) == (True, "success")

    assert models_api_service._updates == [
        (
            "tenant-1",
            {
                "vision_retrieval_id": "vision-encoder@default@ProviderA",
                "tenant_vision_retrieval_id": "vision_retrieval-model-id",
            },
        ),
        (
            "tenant-1",
            {
                "vision_rerank_id": "vision-reranker@default@ProviderA",
                "tenant_vision_rerank_id": "vision_rerank-model-id",
            },
        ),
    ]
