import json
import importlib.util
import asyncio
from pathlib import Path
from types import SimpleNamespace


def _load_provider_api_service():
    path = Path(__file__).resolve().parents[5] / "api/apps/services/provider_api_service.py"
    spec = importlib.util.spec_from_file_location("ragflow_p1_test_provider_api_service", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_update_provider_instance_updates_name_key_and_extra(monkeypatch):
    provider_api_service = _load_provider_api_service()
    provider = SimpleNamespace(id="provider-1")
    instance = SimpleNamespace(
        id="instance-1",
        instance_name="old",
        extra=json.dumps({"base_url": "http://old", "region": "default"}),
    )
    updates = []

    monkeypatch.setattr(
        provider_api_service.TenantModelProviderService,
        "get_by_tenant_id_and_provider_name",
        lambda tenant_id, provider_name: provider
        if (tenant_id, provider_name) == ("tenant-1", "Provider")
        else None,
    )

    def _get_instance(provider_id, instance_name):
        if provider_id == provider.id and instance_name == "old":
            return instance
        return None

    monkeypatch.setattr(
        provider_api_service.TenantModelInstanceService,
        "get_by_provider_id_and_instance_name",
        _get_instance,
    )
    monkeypatch.setattr(
        provider_api_service.TenantModelInstanceService,
        "get_by_provider_id_and_api_key",
        lambda _provider_id, _api_key: None,
    )
    monkeypatch.setattr(
        provider_api_service.TenantModelInstanceService,
        "update_by_id",
        lambda instance_id, values: updates.append((instance_id, values)),
    )

    success, message = provider_api_service.update_provider_instance_metadata(
        "tenant-1",
        "Provider",
        "old",
        new_instance_name="new",
        api_key="new-key",
        base_url="http://new",
        region="intl",
    )

    assert success is True
    assert message == "success"
    assert len(updates) == 1
    assert updates[0][0] == "instance-1"
    update_fields = updates[0][1]
    assert update_fields["instance_name"] == "new"
    assert update_fields["api_key"] == "new-key"
    assert json.loads(update_fields["extra"]) == {
        "base_url": "http://new",
        "region": "intl",
    }


def test_runtime_name_and_jina_profile_survive_provider_refactor(monkeypatch):
    service = _load_provider_api_service()
    monkeypatch.setattr(
        service.TenantLLMService,
        "effective_runtime_model_name",
        lambda payload, fallback: payload.get("runtime_model_name") or fallback,
    )

    runtime_name = service._effective_runtime_model_name(
        {"runtime_model_name": "jinaai/jina-embeddings-v4___HuggingFace"},
        "display-name",
    )

    assert runtime_name == "jinaai/jina-embeddings-v4"
    assert service._default_model_profile(
        "HuggingFace", ["embedding", "vision_retrieval"], runtime_name, None
    ) == "jina_v4_retrieval"


def test_add_model_persists_runtime_name_and_default_jina_profile(monkeypatch):
    service = _load_provider_api_service()
    service.FACTORY_LLM_INFOS = [{"name": "HuggingFace", "llm": []}]
    provider = SimpleNamespace(id="provider-1", provider_name="HuggingFace")
    instance = SimpleNamespace(id="instance-1", provider_id=provider.id)
    inserted = []

    monkeypatch.setattr(
        service.TenantModelProviderService,
        "get_by_tenant_id_and_provider_id",
        lambda tenant_id, provider_id: provider,
    )
    monkeypatch.setattr(
        service.TenantModelInstanceService,
        "get_by_id",
        lambda instance_id: (True, instance),
    )
    monkeypatch.setattr(
        service.TenantModelService,
        "get_by_provider_id_and_instance_id_and_model_name",
        lambda *_args: None,
    )
    monkeypatch.setattr(
        service.TenantModelService,
        "insert",
        lambda **values: inserted.append(values),
    )

    success, message = service.add_model_to_instance(
        "tenant-1",
        provider.id,
        instance.id,
        "jina-display-name",
        "embedding",
        extra={"runtime_model_name": "jinaai/jina-embeddings-v4___HuggingFace"},
    )

    assert success is True
    assert message == "success"
    persisted_extra = json.loads(inserted[0]["extra"])
    assert persisted_extra["runtime_model_name"] == "jinaai/jina-embeddings-v4"
    assert persisted_extra["profile"] == "jina_v4_retrieval"


def test_vision_probe_error_preserves_actionable_registration_hint():
    service = _load_provider_api_service()

    message = service._vision_probe_error_message(
        "VLLM",
        "vlm",
        Exception("image_url input: expected `text`"),
    )

    assert "Register the model as CHAT instead of VISION" in message


def test_owned_model_resolution_rejects_cross_provider_instance(monkeypatch):
    service = _load_provider_api_service()
    provider = SimpleNamespace(id="provider-owned")
    foreign_instance = SimpleNamespace(id="instance-foreign", provider_id="provider-foreign")
    monkeypatch.setattr(
        service.TenantModelProviderService,
        "get_by_tenant_id_and_provider_id",
        lambda tenant_id, provider_ref: provider,
    )
    monkeypatch.setattr(service.TenantModelInstanceService, "get_by_id", lambda _ref: (True, foreign_instance))
    monkeypatch.setattr(
        service.TenantModelInstanceService,
        "get_by_provider_id_and_instance_name",
        lambda _provider_id, _name: None,
    )

    resolved_provider, resolved_instance, resolved_model = service._resolve_owned_instance_model(
        "tenant", "provider-owned", "instance-foreign", "model"
    )

    assert resolved_provider is provider
    assert resolved_instance is None
    assert resolved_model is None


def test_disabling_catalog_model_creates_one_combined_bitmask_row(monkeypatch):
    service = _load_provider_api_service()
    service.FACTORY_LLM_INFOS = [
        {
            "name": "HuggingFace",
            "llm": [
                {
                    "llm_name": "jinaai/jina-embeddings-v4",
                    "model_type": ["embedding", "vision_retrieval"],
                    "max_tokens": 32768,
                }
            ],
        }
    ]
    provider = SimpleNamespace(id="provider-1", provider_name="HuggingFace")
    instance = SimpleNamespace(id="instance-1", provider_id=provider.id)
    inserted = []
    monkeypatch.setattr(
        service,
        "_resolve_owned_instance_model",
        lambda *_args: (provider, instance, None),
    )
    monkeypatch.setattr(
        service.TenantModelService,
        "insert",
        lambda **values: inserted.append(values),
    )

    success, message = service.update_model(
        "tenant-1",
        provider.id,
        instance.id,
        "jinaai/jina-embeddings-v4",
        {"status": "inactive"},
    )

    assert success is True
    assert message is None
    assert len(inserted) == 1
    assert inserted[0]["model_type"] == service.model_utils.calculate_model_type(
        ["embedding", "vision_retrieval"]
    )
    persisted_extra = json.loads(inserted[0]["extra"])
    assert persisted_extra["runtime_model_name"] == "jinaai/jina-embeddings-v4"
    assert persisted_extra["profile"] == "jina_v4_retrieval"


def test_verify_vision_retrieval_uses_runtime_name_and_jina_profile(monkeypatch):
    service = _load_provider_api_service()
    service.FACTORY_LLM_INFOS = [{"name": "HuggingFace", "llm": []}]
    calls = []

    class _VisionModel:
        def __init__(self, key, model_name, base_url="", profile=None):
            calls.append((key, model_name, base_url, profile))

        def check_available(self):
            return True, ""

    monkeypatch.setattr(service, "VisionRetrievalModel", {"HuggingFace": _VisionModel})
    monkeypatch.setattr(service.TenantModelProviderService, "get_by_id", lambda _provider: (False, None))

    success, message, verification = asyncio.run(
        service.verify_api_key(
            "HuggingFace",
            "secret",
            "http://runtime",
            model_info=[
                {
                    "model_name": "display-name",
                    "model_type": ["vision_retrieval"],
                    "extra": {
                        "runtime_model_name": "jinaai/jina-embeddings-v4___HuggingFace",
                    },
                }
            ],
        )
    )

    assert success is True
    assert message == "success"
    assert verification == {"display-name": "success"}
    assert calls == [
        (
            "secret",
            "jinaai/jina-embeddings-v4",
            "http://runtime",
            "jina_v4_retrieval",
        )
    ]
