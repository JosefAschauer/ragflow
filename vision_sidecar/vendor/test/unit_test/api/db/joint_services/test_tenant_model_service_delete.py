from types import SimpleNamespace

from api.db.joint_services import tenant_model_service


def test_delete_instance_model_without_type_deletes_all_model_rows(monkeypatch):
    provider = SimpleNamespace(id="provider-1")
    instance = SimpleNamespace(id="instance-1")
    model_rows = [
        SimpleNamespace(id="chat-row", model_type="chat"),
        SimpleNamespace(id="image-row", model_type="image2text"),
    ]
    deleted = []

    monkeypatch.setattr(
        tenant_model_service.TenantModelProviderService,
        "get_by_tenant_id_and_provider_name",
        lambda tenant_id, provider_name: provider
        if (tenant_id, provider_name) == ("tenant-1", "Provider")
        else None,
    )
    monkeypatch.setattr(
        tenant_model_service.TenantModelInstanceService,
        "get_by_provider_id_and_instance_name",
        lambda provider_id, instance_name: instance
        if (provider_id, instance_name) == ("provider-1", "default")
        else None,
    )
    monkeypatch.setattr(
        tenant_model_service.TenantModelService,
        "get_by_provider_id_and_instance_id_and_model_name",
        lambda provider_id, instance_id, model_name: model_rows
        if (provider_id, instance_id, model_name)
        == ("provider-1", "instance-1", "gemini-2.5-pro")
        else [],
    )
    monkeypatch.setattr(
        tenant_model_service.TenantModelService,
        "delete_by_id",
        lambda model_id: deleted.append(model_id),
    )

    tenant_model_service.delete_instance_model(
        "tenant-1",
        "Provider",
        "default",
        "gemini-2.5-pro",
        None,
    )

    assert deleted == ["chat-row", "image-row"]


def test_delete_instance_model_accepts_model_type_lists(monkeypatch):
    provider = SimpleNamespace(id="provider-1")
    instance = SimpleNamespace(id="instance-1")
    model_rows = [
        SimpleNamespace(id="chat-row", model_type="chat"),
        SimpleNamespace(id="image-row", model_type="image2text"),
        SimpleNamespace(id="rerank-row", model_type="rerank"),
    ]
    deleted = []

    monkeypatch.setattr(
        tenant_model_service.TenantModelProviderService,
        "get_by_tenant_id_and_provider_name",
        lambda *_args: provider,
    )
    monkeypatch.setattr(
        tenant_model_service.TenantModelInstanceService,
        "get_by_provider_id_and_instance_name",
        lambda *_args: instance,
    )
    monkeypatch.setattr(
        tenant_model_service.TenantModelService,
        "get_by_provider_id_and_instance_id_and_model_name",
        lambda *_args: model_rows,
    )
    monkeypatch.setattr(
        tenant_model_service.TenantModelService,
        "delete_by_id",
        lambda model_id: deleted.append(model_id),
    )

    tenant_model_service.delete_instance_model(
        "tenant-1",
        "Provider",
        "default",
        "gemini-2.5-pro",
        ["chat", "image2text"],
    )

    assert deleted == ["chat-row", "image-row"]
