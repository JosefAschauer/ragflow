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
"""Invariant 180 (F-Q-17): bulk session delete refuses a null or malformed id.

DataBaseModel.query skips None filters, so `query(id=None, dialog_id=chat)` matched
every session of the chat: the ownership check passed, `delete_by_id(None)`
deleted nothing, and the route reported success. The stubs below keep that
None-skipping behaviour."""

import asyncio
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from api.apps.restful_apis import chat_api

HERE = Path(__file__).resolve().parent


def _real_query_semantics(owner_id):
    def query(**kwargs):
        filters = {k: v for k, v in kwargs.items() if v is not None}  # DataBaseModel.query skips None
        if filters.get("id", "s1") == "s1" and filters.get("dialog_id") == owner_id:
            return [SimpleNamespace(id="s1", message=[])]
        return []

    return query


@pytest.mark.parametrize("bad_id", [None, "", "  ", 7])
def test_chat_bulk_delete_refuses_a_null_or_malformed_id(monkeypatch, bad_id):
    deleted = []

    async def _owned(_chat_id):
        return True

    async def _request():
        return {"ids": [bad_id]}

    monkeypatch.setattr(chat_api, "_ensure_owned_chat", _owned)
    monkeypatch.setattr(chat_api, "get_request_json", _request)
    monkeypatch.setattr(chat_api, "check_duplicate_ids", lambda ids, _kind: (ids, []))
    monkeypatch.setattr(chat_api.ConversationService, "query", _real_query_semantics("chat-1"))
    monkeypatch.setattr(chat_api.ConversationService, "get_by_id", lambda sid: (False, None))
    monkeypatch.setattr(chat_api.ConversationService, "delete_by_id", lambda sid: deleted.append(sid) or True)

    from quart import Quart

    async def run():
        async with Quart(__name__).app_context():
            res = await chat_api.delete_sessions.__wrapped__("chat-1")
            return await res.get_json()

    body = asyncio.run(run())
    assert body["code"] != 0
    assert "Invalid session id" in body["message"]
    assert deleted == []


@pytest.mark.parametrize("bad_id", [None, "", 7])
def test_agent_bulk_delete_refuses_a_null_or_malformed_id(monkeypatch, bad_id):
    spec = importlib.util.spec_from_file_location("_agent_session_loader", HERE / "test_get_agent_session.py")
    loader = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loader)
    module, deleted = loader._load_agent_api(monkeypatch, get_by_id_result=(False, None))

    async def _request():
        return {"ids": [bad_id]}

    module.get_request_json = _request
    module.UserCanvasService = SimpleNamespace(query=lambda **_k: [SimpleNamespace(id="agent-1")], accessible=lambda *_a, **_k: True)
    module.API4ConversationService = SimpleNamespace(
        query=_real_query_semantics("agent-1"),
        delete_by_id=lambda sid: deleted.append(sid) or True,
    )

    result = asyncio.run(module.delete_agent_session("tenant-1", "agent-1"))
    assert "Invalid session id" in result["message"]
    assert deleted == []
