import importlib.util
import asyncio
import sys
import types
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

def _load_provider_api_service(monkeypatch):
    path = Path(__file__).resolve().parents[5] / "api/apps/services/provider_api_service.py"

    common_pkg = types.ModuleType("common")
    common_pkg.__path__ = []
    fake_constants = types.ModuleType("common.constants")
    fake_constants.LLMType = SimpleNamespace(CHAT=SimpleNamespace(value="chat"))
    fake_constants.ActiveStatusEnum = SimpleNamespace(
        ACTIVE=SimpleNamespace(value="active"),
        INACTIVE=SimpleNamespace(value="inactive"),
        UNSUPPORTED=SimpleNamespace(value="unsupported"),
    )
    fake_constants.ModelVerifyStatusEnum = SimpleNamespace(
        UNKNOWN=SimpleNamespace(value="unknown"),
        SUCCESS=SimpleNamespace(value="success"),
        FAIL=SimpleNamespace(value="fail"),
    )
    fake_misc = types.ModuleType("common.misc_utils")
    fake_misc.get_uuid = lambda: "uuid-1"

    async def _cancel_and_wait(task):  # RC-262: imported by the service; these tests stub verify_api_key
        task.cancel()

    fake_misc.cancel_and_wait = _cancel_and_wait
    fake_settings = types.ModuleType("common.settings")
    fake_settings.FACTORY_LLM_INFOS = [
        {"name": "KnownProvider", "url": "https://known.example", "llm": []},
    ]

    api_pkg = types.ModuleType("api")
    api_pkg.__path__ = []
    api_db_pkg = types.ModuleType("api.db")
    api_db_pkg.__path__ = []
    api_db_joint_pkg = types.ModuleType("api.db.joint_services")
    api_db_joint_pkg.__path__ = []
    api_db_services_pkg = types.ModuleType("api.db.services")
    api_db_services_pkg.__path__ = []
    api_utils_pkg = types.ModuleType("api.utils")
    api_utils_pkg.__path__ = []
    rag_pkg = types.ModuleType("rag")
    rag_pkg.__path__ = []
    fake_rag_llm = types.ModuleType("rag.llm")
    fake_rag_llm.ChatModel = {}
    fake_rag_llm.CvModel = {}
    fake_rag_llm.EmbeddingModel = {}
    fake_rag_llm.RerankModel = {}
    fake_rag_llm.ModelMeta = {}
    fake_rag_llm.OcrModel = {}
    fake_rag_llm.Seq2txtModel = {}
    fake_rag_llm.TTSModel = {}
    fake_rag_llm.VisionRetrievalModel = {}
    fake_rag_llm.VisionRerankModel = {}

    fake_db_models = types.ModuleType("api.db.db_models")
    fake_db_models.DB = SimpleNamespace(atomic=lambda: nullcontext())

    model_bits = {
        "chat": 1,
        "embedding": 2,
        "rerank": 16,
        "vision_retrieval": 128,
        "vision_rerank": 256,
    }
    fake_model_utils = types.ModuleType("api.utils.model_utils")
    fake_model_utils.normalize_model_types = lambda value: (
        [value] if isinstance(value, str) else list(value or [])
    )
    fake_model_utils.calculate_model_type = lambda values: sum(
        model_bits.get(value, 0) for value in ([values] if isinstance(values, str) else values)
    )
    fake_model_utils.get_model_type_human = lambda value: [
        name for name, bit in model_bits.items() if value & bit
    ]
    api_utils_pkg.model_utils = fake_model_utils

    providers = [
        SimpleNamespace(id="provider-known", provider_name="KnownProvider"),
        SimpleNamespace(id="provider-manual", provider_name="ManualProvider"),
    ]
    instances = [
        SimpleNamespace(id="instance-known", provider_id="provider-known", instance_name="default", api_key="k", extra="{}", status="active", create_time=2),
        SimpleNamespace(id="instance-manual", provider_id="provider-manual", instance_name="manual", api_key="m", extra='{"base_url":"http://manual"}', status="active", create_time=1),
    ]
    models = [
        SimpleNamespace(provider_id="provider-known", instance_id="instance-known", model_name="known-chat", model_type=model_bits["chat"], status="active", extra="{}"),
        SimpleNamespace(provider_id="provider-known", instance_id="instance-known", model_name="known-rerank", model_type=model_bits["rerank"], status="active", extra="{}"),
        SimpleNamespace(provider_id="provider-manual", instance_id="instance-manual", model_name="manual-embedding", model_type=model_bits["embedding"], status="active", extra='{"max_tokens":1024}'),
        SimpleNamespace(provider_id="provider-manual", instance_id="instance-manual", model_name="manual-vision", model_type=model_bits["vision_retrieval"], status="active", extra="{}"),
    ]

    fake_joint = types.ModuleType("api.db.joint_services.tenant_model_service")
    fake_joint.get_model_config_from_provider_instance = lambda *_args, **_kwargs: {}
    fake_joint.resolve_model_config = lambda *_args, **_kwargs: {}
    fake_joint.delete_models_by_instance_ids = lambda _ids: None
    fake_joint.delete_instances_by_provider_ids = lambda _ids: None

    fake_tenant_llm_service = types.ModuleType("api.db.services.tenant_llm_service")
    fake_tenant_llm_service.TenantLLMService = SimpleNamespace(
        effective_runtime_model_name=lambda payload, fallback=None: (
            payload.get("runtime_model_name") or payload.get("llm_name") or fallback
        )
    )

    def _provider_by_name(_tenant_id, provider_name):
        return next((p for p in providers if p.provider_name == provider_name), None)

    fake_provider_service = types.ModuleType("api.db.services.tenant_model_provider_service")
    fake_provider_service.TenantModelProviderService = SimpleNamespace(
        list_provider_names_by_tenant_id=lambda _tenant_id: [p.provider_name for p in providers],
        get_by_tenant_id=lambda _tenant_id: providers,
        get_by_tenant_id_and_provider_name=_provider_by_name,
        get_by_tenant_id_and_provider_id=lambda _tenant_id, provider_id: next((p for p in providers if p.id == provider_id), None),
        get_by_id=lambda provider_id: (True, next((p for p in providers if p.id == provider_id), None)),
        insert=lambda **_kwargs: None,
        delete_by_tenant_id_and_provider_name=lambda *_args, **_kwargs: None,
    )

    def _instances_by_provider_ids(provider_ids):
        return [instance for instance in instances if instance.provider_id in provider_ids]

    def _instances_by_provider_id(provider_id):
        return [instance for instance in instances if instance.provider_id == provider_id]

    def _instance_by_name(provider_id, instance_name):
        return next(
            (
                instance
                for instance in instances
                if instance.provider_id == provider_id and instance.instance_name == instance_name
            ),
            None,
        )

    fake_instance_service = types.ModuleType("api.db.services.tenant_model_instance_service")

    def _update_instance_by_id(instance_id, values):
        instance = next((item for item in instances if item.id == instance_id), None)
        if not instance:
            return 0
        for key, value in values.items():
            setattr(instance, key, value)
        return 1

    fake_instance_service.TenantModelInstanceService = SimpleNamespace(
        get_by_provider_ids=_instances_by_provider_ids,
        get_by_provider_id=_instances_by_provider_id,
        get_all_by_provider_id=_instances_by_provider_id,
        get_by_provider_id_and_instance_name=_instance_by_name,
        get_by_provider_id_and_api_key=lambda *_args, **_kwargs: None,
        get_by_id=lambda instance_id: (
            True,
            next((i for i in instances if i.id == instance_id), None),
        ),
        create_instance=lambda **_kwargs: None,
        update_by_id=_update_instance_by_id,
        delete_by_ids=lambda _ids: None,
    )

    def _models_by_provider_and_instance(provider_ids, instance_ids):
        return [
            model
            for model in models
            if model.provider_id in provider_ids and model.instance_id in instance_ids
        ]

    def _models_by_instance(instance_id):
        return [model for model in models if model.instance_id == instance_id]

    fake_model_service = types.ModuleType("api.db.services.tenant_model_service")
    fake_model_service.TenantModelService = SimpleNamespace(
        get_models_by_provider_ids_and_instance_ids=_models_by_provider_and_instance,
        get_models_by_instance_id=_models_by_instance,
        get_by_provider_id_and_instance_id_and_model_name=lambda *_args, **_kwargs: None,
        batch_update_model_status=lambda *_args, **_kwargs: None,
        insert=lambda **_kwargs: None,
        update_model=lambda _id, _values: None,
        update_by_id=lambda _id, _values: None,
        delete_by_id=lambda _id: None,
        delete_by_ids=lambda _ids: None,
    )

    for name, module in (
        ("common", common_pkg),
        ("common.constants", fake_constants),
        ("common.misc_utils", fake_misc),
        ("common.settings", fake_settings),
        ("api", api_pkg),
        ("api.db", api_db_pkg),
        ("api.db.joint_services", api_db_joint_pkg),
        ("api.db.services", api_db_services_pkg),
        ("api.db.db_models", fake_db_models),
        ("api.utils", api_utils_pkg),
        ("api.utils.model_utils", fake_model_utils),
        ("rag", rag_pkg),
        ("rag.llm", fake_rag_llm),
        ("api.db.joint_services.tenant_model_service", fake_joint),
        ("api.db.services.tenant_model_provider_service", fake_provider_service),
        ("api.db.services.tenant_model_instance_service", fake_instance_service),
        ("api.db.services.tenant_model_service", fake_model_service),
        ("api.db.services.tenant_llm_service", fake_tenant_llm_service),
    ):
        monkeypatch.setitem(sys.modules, name, module)

    module_name = "ragflow_p1_test_provider_api_service"
    sys.modules.pop(module_name, None)
    spec = importlib.util.spec_from_file_location(module_name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_list_providers_uses_tenant_model_rows_when_factory_catalog_is_empty_or_missing(monkeypatch):
    provider_api_service = _load_provider_api_service(monkeypatch)

    success, providers = provider_api_service.list_providers("tenant-1")

    assert success is True
    assert providers == [
        {
            "has_instance": True,
            "model_types": ["chat", "rerank"],
            "name": "KnownProvider",
            "url": {"default": "https://known.example"},
        },
        {
            "has_instance": True,
            "model_types": ["embedding", "vision_retrieval"],
            "name": "ManualProvider",
            "url": {"default": ""},
        },
    ]


def test_list_instance_models_returns_manual_models_without_factory_catalog_entry(monkeypatch):
    provider_api_service = _load_provider_api_service(monkeypatch)

    success, models = asyncio.run(
        provider_api_service.list_instance_models(
            "tenant-1",
            "ManualProvider",
            "manual",
        )
    )

    assert success is True
    assert models == [
        {
            "name": "manual-embedding",
            "model_type": ["embedding"],
            "max_tokens": 1024,
            "status": "active",
            "verify": "unknown",
            "features": [],
            "rank": 500,
            "extra": {"max_tokens": 1024},
        },
        {
            "name": "manual-vision",
            "model_type": ["vision_retrieval"],
            "max_tokens": 8192,
            "status": "active",
            "verify": "unknown",
            "features": [],
            "rank": 500,
            "extra": {},
        },
    ]


def test_list_provider_instances_returns_base_url_from_instance_extra(monkeypatch):
    provider_api_service = _load_provider_api_service(monkeypatch)

    success, instances = provider_api_service.list_provider_instances("tenant-1", "ManualProvider")

    assert success is True
    assert instances == [
        {
            "api_key": "m",
            "base_url": "http://manual",
            "id": "instance-manual",
            "instance_name": "manual",
            "provider_id": "provider-manual",
            "region": "",
            "status": "active",
        }
    ]


def test_update_provider_instance_updates_identity_and_connection_fields(monkeypatch):
    provider_api_service = _load_provider_api_service(monkeypatch)

    success, message = provider_api_service.update_provider_instance_metadata(
        "tenant-1",
        "ManualProvider",
        "manual",
        new_instance_name="manual-renamed",
        api_key="updated-key",
        base_url="http://updated",
        region="eu",
    )

    assert success is True
    assert message == "success"

    success, instance = provider_api_service.show_provider_instance(
        "tenant-1",
        "ManualProvider",
        "manual-renamed",
    )
    assert success is True
    assert instance == {
        "api_key": "updated-key",
        "base_url": "http://updated",
        "id": "instance-manual",
        "instance_name": "manual-renamed",
        "provider_id": "provider-manual",
        "region": "eu",
        "status": "active",
    }


def test_create_provider_instance_verifies_then_atomically_creates_instance_and_model(monkeypatch):
    provider_api_service = _load_provider_api_service(monkeypatch)
    events = []

    async def verify_api_key(provider_name, api_key, base_url=None, region=None, model_info=None):
        events.append(("verify", provider_name, api_key, base_url, region, model_info))
        return True, "success", {"gemini-2.5-pro": "success"}

    def create_instance(**kwargs):
        events.append(("create_instance", kwargs))

    def add_model_to_instance(*args, **kwargs):
        events.append(("add_model", args, kwargs))
        return True, "success"

    monkeypatch.setattr(provider_api_service, "verify_api_key", verify_api_key)
    monkeypatch.setattr(
        provider_api_service.TenantModelInstanceService,
        "create_instance",
        create_instance,
    )
    monkeypatch.setattr(provider_api_service, "add_model_to_instance", add_model_to_instance)

    model_info = {
        "model_name": "gemini-2.5-pro",
        "model_type": ["chat", "image2text"],
        "max_tokens": 65536,
        "extra": {"is_tools": True},
    }

    success, message = asyncio.run(
        provider_api_service.create_provider_instance(
            "tenant-1",
            "KnownProvider",
            "default",
            {"api_key": "secret", "is_tools": True},
            "https://api.example.invalid/v1",
            "default",
            model_info,
        )
    )

    assert success is True
    assert message == "success"
    assert events[0] == (
        "verify",
        "KnownProvider",
        {"api_key": "secret", "is_tools": True},
        "https://api.example.invalid/v1",
        "default",
        model_info,
    )
    assert events[1][0] == "create_instance"
    assert events[1][1]["provider_id"] == "provider-known"
    assert events[1][1]["instance_name"] == "default"
    assert events[1][1]["api_key"] == '{"api_key": "secret", "is_tools": true}'
    assert events[2] == (
        "add_model",
        ("tenant-1", "KnownProvider", "default"),
        model_info,
    )


def test_create_provider_instance_does_not_persist_when_verification_fails(monkeypatch):
    provider_api_service = _load_provider_api_service(monkeypatch)
    events = []

    async def verify_api_key(*_args, **_kwargs):
        events.append("verify")
        return False, "bad credentials", {}

    monkeypatch.setattr(provider_api_service, "verify_api_key", verify_api_key)
    monkeypatch.setattr(
        provider_api_service.TenantModelInstanceService,
        "create_instance",
        lambda **_kwargs: events.append("create_instance"),
    )

    success, message = asyncio.run(
        provider_api_service.create_provider_instance(
            "tenant-1",
            "KnownProvider",
            "default",
            "secret",
            "",
            "default",
            {"model_name": "m", "model_type": ["chat"], "max_tokens": 128},
        )
    )

    assert success is False
    assert message == "bad credentials"
    assert events == ["verify"]


# --------------------------------------------------------------------------- #
# Model-factory bug fixes (2026-07-20).
# --------------------------------------------------------------------------- #
def test_normalize_provider_api_key_placeholder_for_openai_compatible_family(monkeypatch):
    """Bug 2: local OpenAI-compatible deployments (vLLM, LM Studio, …) run
    without auth, but the OpenAI SDK rejects an empty key. A blank key gets a
    harmless placeholder for the whole family — not just VLLM. Remote providers
    keep the blank key so they still fail with a clear auth error."""
    svc = _load_provider_api_service(monkeypatch)
    for name in ("VLLM", "OpenAI-API-Compatible", "LM-Studio", "New API"):
        assert svc._normalize_provider_api_key(name, "") == "x"
        assert svc._normalize_provider_api_key(name, "real") == "real"
    assert svc._normalize_provider_api_key("OpenAI", "") == ""


def test_list_provider_models_resolves_stored_instance_credentials(monkeypatch):
    """Bug 1: listing models for an EXISTING instance (view/edit mode hides the
    key and omits the base_url) must resolve the instance's stored base_url/
    api_key from instance_name — otherwise it hits the empty factory URL and
    returns nothing, forcing a brand-new instance each time."""
    import asyncio

    svc = _load_provider_api_service(monkeypatch)
    captured = {}

    class _FakeMeta:
        def __init__(self, api_key, base_url):
            captured["api_key"] = api_key
            captured["base_url"] = base_url

        async def get_model_list(self):
            return [{"name": "remote-1", "model_types": ["chat"], "max_tokens": 4096, "features": []}]

    monkeypatch.setattr(svc, "FACTORY_LLM_INFOS", [{"name": "ManualProvider", "url": "", "llm": []}])
    monkeypatch.setattr(svc, "ModelMeta", {"ManualProvider": _FakeMeta})

    # The UI sends the factory NAME (not an id) and the call is tenant-scoped —
    # resolution must still find provider-manual's instance "manual" (stored
    # base_url http://manual, api_key "m") for tenant-1.
    ok, models = asyncio.run(
        svc.list_provider_models("tenant-1", "ManualProvider", api_key=None, base_url=None, instance_name="manual")
    )
    assert ok is True
    assert captured["base_url"] == "http://manual"  # resolved from the instance, not the empty factory URL
    assert captured["api_key"] == "m"
    assert any(m["name"] == "remote-1" for m in models)


def test_list_provider_models_never_uses_another_tenants_stored_credentials(monkeypatch):
    """Security pin: when the (tenant, provider) lookup returns nothing, the
    instance-credential resolution must NOT run — so another tenant's stored
    api_key/base_url can never be used to probe an endpoint. The victim's
    instance ('manual' -> api_key 'm', base_url 'http://manual') must never
    reach the probe."""
    import asyncio

    svc = _load_provider_api_service(monkeypatch)
    captured = {}

    class _FakeMeta:
        def __init__(self, api_key, base_url):
            captured["api_key"] = api_key
            captured["base_url"] = base_url

        async def get_model_list(self):
            return []

    monkeypatch.setattr(svc, "FACTORY_LLM_INFOS", [{"name": "ManualProvider", "url": "", "llm": []}])
    monkeypatch.setattr(svc, "ModelMeta", {"ManualProvider": _FakeMeta})
    # Tenant lookups return nothing for this (tenant, provider) pair.
    monkeypatch.setattr(svc.TenantModelProviderService, "get_by_tenant_id_and_provider_id", lambda *_a, **_k: None)
    monkeypatch.setattr(svc.TenantModelProviderService, "get_by_tenant_id_and_provider_name", lambda *_a, **_k: None)

    asyncio.run(
        svc.list_provider_models("other-tenant", "ManualProvider", api_key=None, base_url=None, instance_name="manual")
    )
    # The probe (if made at all) uses EMPTY creds, never the victim's stored ones.
    assert captured.get("api_key") != "m"
    assert captured.get("base_url") != "http://manual"


def test_add_model_to_instance_upserts_context_on_existing_model(monkeypatch):
    """Bug 1 (context edit): re-selecting an already-configured model must
    UPDATE its stored context (max_tokens), not silently skip it — that is what
    lets an operator change a model's context by de-selecting and re-selecting."""
    import json

    svc = _load_provider_api_service(monkeypatch)
    existing = SimpleNamespace(id="row-1", model_type=2, extra='{"max_tokens":1024}')
    updated = {}

    monkeypatch.setattr(svc, "FACTORY_LLM_INFOS", [{"name": "ManualProvider", "url": "", "llm": []}])
    monkeypatch.setattr(
        svc.TenantModelService,
        "get_by_provider_id_and_instance_id_and_model_name",
        lambda *_a, **_k: existing,
    )
    monkeypatch.setattr(svc.TenantModelService, "update_model", lambda rid, vals: updated.update(id=rid, vals=vals))

    def _no_insert(**_kwargs):
        raise AssertionError("existing model must be updated, not inserted")

    monkeypatch.setattr(svc.TenantModelService, "insert", _no_insert)

    ok, _msg = svc.add_model_to_instance("tenant-1", "provider-manual", "manual", "manual-embedding", "embedding", max_tokens=8192)
    assert ok is True
    assert updated["id"] == "row-1"
    assert json.loads(updated["vals"]["extra"])["max_tokens"] == 8192
