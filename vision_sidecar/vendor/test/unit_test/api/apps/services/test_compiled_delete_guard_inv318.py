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
"""Invariant 318 (C3-F5, F9): the six compiled-product delete sites guard with ``_compiled_index_for_delete``.

A failed existence check is an error result with nothing deleted (and, for ``generate_nav``, nothing rebuilt), never
"success, 0 deleted". An absent index still succeeds with nothing deleted. The read sites keep
``_compiled_index_or_none`` (operator contract: ``index_exist`` keeps its swallow).
"""

import asyncio
from types import SimpleNamespace

import pytest

from api.apps.services import dataset_api_service as svc

KB, TENANT = "kb1", "t1"
INDEX = "ragflow_t1"


class StoreDown(Exception):
    pass


class _Store:
    def __init__(self, exists):
        self.exists, self.calls = exists, []

    def index_exist(self, *_a, **_k):
        raise AssertionError("invariant 318: a delete site probes with index_exist_strict")

    def index_exist_strict(self, name, kb):
        self.calls.append(("exist", name, kb))
        if isinstance(self.exists, Exception):
            raise self.exists
        return self.exists

    def __getattr__(self, op):  # search / delete / update / get_fields: recorded, never reached on these cells
        def _record(*_a, **_k):
            self.calls.append((op,))
            return {}

        return _record


def _setup(monkeypatch, exists):
    store = _Store(exists)
    monkeypatch.setattr(svc.settings, "docStoreConn", store)
    monkeypatch.setattr(svc.KnowledgebaseService, "accessible", lambda *_a, **_k: True)
    monkeypatch.setattr(svc.KnowledgebaseService, "get_by_id", lambda *_a, **_k: (True, SimpleNamespace(id=KB, tenant_id=TENANT)))
    return store


def _generate_nav_stubs(monkeypatch):
    from api.db.joint_services import tenant_model_service
    from api.db.services import llm_service
    from rag.advanced_rag.knowlege_compile import dataset_nav

    upserts = []
    monkeypatch.setattr(svc, "_resolve_embd_mdl", lambda kb: object())
    monkeypatch.setattr(tenant_model_service, "get_tenant_default_model_by_type", lambda *_a: {})
    monkeypatch.setattr(llm_service, "LLMBundle", lambda *_a, **_k: object())

    async def _upsert(**kwargs):
        upserts.append(kwargs["doc_id"])

    monkeypatch.setattr(dataset_nav, "upsert_dataset_nav_doc", _upsert)
    return upserts


_SITES = {
    "delete_skills": (lambda: svc.delete_skills(KB, TENANT), {"deleted": 0}),
    "delete_skill": (lambda: svc.delete_skill(KB, TENANT, "leaf"), {"deleted": 0}),
    "delete_nav": (lambda: svc.delete_nav(KB, TENANT), {"deleted": 0}),
    "delete_nav_node": (lambda: svc.delete_nav_node(KB, TENANT, "node"), {"deleted": 0}),
    "clear_wiki": (lambda: svc.clear_wiki(KB, TENANT), {"deleted": {}}),
}


@pytest.mark.parametrize("site", sorted(_SITES))
def test_f9_a_failed_index_check_is_an_error_with_nothing_deleted(monkeypatch, site):
    store = _setup(monkeypatch, StoreDown("probe down"))
    call, _ = _SITES[site]
    assert asyncio.run(call()) == (False, svc._INDEX_CHECK_FAILED)
    assert store.calls == [("exist", INDEX, KB)]


@pytest.mark.parametrize("site", sorted(_SITES))
def test_f9_an_absent_index_succeeds_with_nothing_deleted(monkeypatch, site):
    store = _setup(monkeypatch, False)
    call, empty = _SITES[site]
    assert asyncio.run(call()) == (True, empty)
    assert store.calls == [("exist", INDEX, KB)]


def test_f9_generate_nav_a_failed_index_check_neither_clears_nor_rebuilds(monkeypatch):
    store = _setup(monkeypatch, StoreDown("probe down"))
    upserts = _generate_nav_stubs(monkeypatch)
    ok, message = asyncio.run(svc.generate_nav(KB, TENANT, documents=[{"doc_id": "d1", "summary": "s"}]))
    assert ok is False and "not rebuilt" in message
    assert store.calls == [("exist", INDEX, KB)] and upserts == []


def test_f9_generate_nav_an_absent_index_skips_the_clear_and_rebuilds(monkeypatch):
    store = _setup(monkeypatch, False)
    upserts = _generate_nav_stubs(monkeypatch)
    ok, result = asyncio.run(svc.generate_nav(KB, TENANT, documents=[{"doc_id": "d1", "summary": "s"}]))
    assert ok is True and result["deleted"] == 0
    assert store.calls[0] == ("exist", INDEX, KB) and ("delete",) not in store.calls
    assert upserts == ["d1"]


def test_f9_delete_skills_present_index_deletes(monkeypatch):
    store = _setup(monkeypatch, True)
    monkeypatch.setattr(svc.KnowledgebaseService, "update_by_id", lambda *_a, **_k: True)
    ok, _result = asyncio.run(svc.delete_skills(KB, TENANT))
    assert ok is True
    assert store.calls[0] == ("exist", INDEX, KB) and ("delete",) in store.calls


def test_f9_generate_nav_present_index_clears_then_rebuilds(monkeypatch):
    store = _setup(monkeypatch, True)
    upserts = _generate_nav_stubs(monkeypatch)
    monkeypatch.setattr(svc, "thread_pool_exec", _inline)
    ok, _result = asyncio.run(svc.generate_nav(KB, TENANT, documents=[{"doc_id": "d1", "summary": "s"}]))
    assert ok is True
    assert store.calls[0] == ("exist", INDEX, KB) and ("delete",) in store.calls
    assert upserts == ["d1"]


async def _inline(fn, *args, **kwargs):
    return fn(*args, **kwargs)


def test_f9_the_delete_guard_present_returns_the_index(monkeypatch):
    _setup(monkeypatch, True)
    index_nm, _search = svc._compiled_index_for_delete(TENANT, KB)
    assert index_nm == INDEX
