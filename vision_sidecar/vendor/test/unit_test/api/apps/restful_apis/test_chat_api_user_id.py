"""Pins the fork gap-filler that lets a single API key host isolated per-end-user
chat history (rebase-invariant #38).

Upstream's create_session hardcodes user_id=current_user.id, so one API key
cannot serve many end-users with separate history. `_effective_session_user_id`
honors an explicit request `user_id` ONLY for API/beta-token callers (a trusted
server-side portal), never for JWT/browser sessions. If a rebase reverts this,
the external chat portal silently collapses everyone into one shared history.
"""
import types

import pytest

from api.apps.restful_apis import chat_api


def _set_ctx(monkeypatch, auth_type, tenant_id="TENANT"):
    monkeypatch.setattr(chat_api, "current_user", types.SimpleNamespace(id=tenant_id))
    monkeypatch.setattr(chat_api, "g", types.SimpleNamespace(auth_type=auth_type))


def test_effective_session_user_id_api_token_honors_explicit(monkeypatch):
    _set_ctx(monkeypatch, chat_api.AUTH_API)
    assert chat_api._effective_session_user_id({"user_id": "alice@x"}) == "alice@x"
    _set_ctx(monkeypatch, chat_api.AUTH_BETA)
    assert chat_api._effective_session_user_id({"user_id": "bob@x"}) == "bob@x"


def test_effective_session_user_id_jwt_ignores_explicit(monkeypatch):
    # A browser/JWT session can never set another identity.
    _set_ctx(monkeypatch, "JWT")
    assert chat_api._effective_session_user_id({"user_id": "victim@x"}) == "TENANT"


def test_effective_session_user_id_defaults_to_current_user(monkeypatch):
    _set_ctx(monkeypatch, chat_api.AUTH_API)
    assert chat_api._effective_session_user_id({}) == "TENANT"
    assert chat_api._effective_session_user_id(None) == "TENANT"
    assert chat_api._effective_session_user_id({"user_id": ""}) == "TENANT"


def test_effective_session_user_id_truncates(monkeypatch):
    _set_ctx(monkeypatch, chat_api.AUTH_API)
    assert len(chat_api._effective_session_user_id({"user_id": "x" * 500})) == 255


@pytest.mark.asyncio
async def test_normalize_vision_model_pairs_persists_nested_tenant_ids(monkeypatch):
    calls = []

    async def normalize(setting, tenant_id, name_field, id_field, model_type):
        calls.append((tenant_id, name_field, id_field, model_type))
        setting[id_field] = f"resolved-{name_field}"

    monkeypatch.setattr(chat_api, "_normalize_model_pair", normalize)
    request_data = {
        "llm_setting": {
            "vision_rerank_id": "reranker-uuid",
            "vision_grounding_id": "grounder-uuid",
        }
    }

    assert await chat_api._normalize_vision_model_pairs(request_data, "tenant-1") is None
    assert request_data["llm_setting"]["tenant_vision_rerank_id"] == "resolved-vision_rerank_id"
    assert request_data["llm_setting"]["tenant_vision_grounding_id"] == "resolved-vision_grounding_id"
    assert [call[1:3] for call in calls] == [
        ("vision_rerank_id", "tenant_vision_rerank_id"),
        ("vision_grounding_id", "tenant_vision_grounding_id"),
    ]


@pytest.mark.asyncio
async def test_changed_model_selection_wins_over_stale_tenant_id(monkeypatch):
    async def run_sync(func, *args, **kwargs):
        return func(*args, **kwargs)

    def get_by_id(_tenant_id, _model_type, model_id):
        if model_id == "new-uuid":
            return {"id": model_id}
        raise LookupError(model_id)

    monkeypatch.setattr(chat_api, "thread_pool_exec", run_sync)
    monkeypatch.setattr(chat_api, "get_model_config_by_id", get_by_id)
    req = {"model": "new-uuid", "tenant_model": "stale-uuid"}

    error = await chat_api._normalize_model_pair(
        req, "tenant-1", "model", "tenant_model", "vision"
    )

    assert error is None
    assert req == {"model": "new-uuid", "tenant_model": "new-uuid"}


@pytest.mark.asyncio
async def test_model_pair_accepts_legacy_integer_id_only(monkeypatch):
    async def run_sync(func, *args, **kwargs):
        return func(*args, **kwargs)

    monkeypatch.setattr(chat_api, "thread_pool_exec", run_sync)
    monkeypatch.setattr(chat_api, "get_model_config_by_id", lambda *_args: {"id": 22})
    monkeypatch.setattr(chat_api, "get_composite_model_name_by_id", lambda model_id: f"legacy@{model_id}")
    req = {"tenant_model": 22}

    error = await chat_api._normalize_model_pair(
        req, "tenant-1", "model", "tenant_model", "vision"
    )

    assert error is None
    assert req == {"model": "legacy@22", "tenant_model": 22}


@pytest.mark.asyncio
async def test_cleared_model_selection_removes_stale_tenant_id():
    req = {"model": "", "tenant_model": "stale-uuid"}

    error = await chat_api._normalize_model_pair(
        req, "tenant-1", "model", "tenant_model", "vision"
    )

    assert error is None
    assert req == {"model": "", "tenant_model": None}
