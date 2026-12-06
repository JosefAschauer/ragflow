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
"""Invariant 315 (RC-464) end to end: ``clear_wiki`` deletes nothing when Qdrant fails after its guard passed.

The real guard (``_compiled_index_for_delete`` since invariant 318) sees the collection; every later existence check fails. The real
``QdrantConnection.search`` then raises inside ``clear_wiki``'s repair scan, which aborts. Before invariant 315 the scan
read the failure as "no collection", found no mislabeled source chunk, and deleted every wiki bucket (RC-464).
"""

import asyncio
import importlib.util
from pathlib import Path

import pytest

from api.apps.services import dataset_api_service as svc
from api.db.services.file_commit_service import FileCommitService
from rag.nlp import search

_SPEC = importlib.util.spec_from_file_location(
    "_inv315_e1_qdrant_loader", Path(__file__).resolve().parents[3] / "rag" / "utils" / "test_qdrant_conn.py"
)
_LOADER = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_LOADER)

KB = "kb1"
TENANT = "t1"
ABORT = "Failed to repair legacy Wiki state before clearing"


class StoreDown(Exception):
    pass


def _store_with_a_mislabeled_chunk():
    # The harness replaces rag.* modules while it loads; restore them before clear_wiki imports rag.nlp.search.
    with pytest.MonkeyPatch.context() as mp:
        module = _LOADER._load_qdrant_module(mp)
        conn = module.QdrantConnection()
        index = search.index_name(TENANT)
        conn.create_idx(index, KB, 3)
        doc = _LOADER._make_doc("src-1", [1.0, 0.0, 0.0], compile_kwd="wiki_doc_page_source", content_with_weight="source text")
        assert conn.insert([doc], index, KB) == []
    return module, conn


def test_e1_inv315_clear_wiki_deletes_nothing_when_the_store_fails_after_the_guard(monkeypatch):
    module, conn = _store_with_a_mislabeled_chunk()
    monkeypatch.setattr(module.time, "sleep", lambda *_a: None)
    real = conn.client.collection_exists
    checks = []

    def collection_exists(collection_name):
        checks.append(collection_name)
        if len(checks) == 1:  # the guard in _compiled_index_for_delete (invariant 318)
            return real(collection_name=collection_name)
        raise StoreDown(f"{collection_name} unreachable")

    deletes, history = [], []
    monkeypatch.setattr(conn.client, "collection_exists", collection_exists)
    monkeypatch.setattr(conn, "delete", lambda condition, *_a, **_k: deletes.append(condition) or 1)
    monkeypatch.setattr(svc.settings, "docStoreConn", conn)
    monkeypatch.setattr(svc.KnowledgebaseService, "accessible", lambda *_a, **_k: True)
    monkeypatch.setattr(svc.KnowledgebaseService, "get_by_id", lambda *_a, **_k: (True, type("Kb", (), {"tenant_id": TENANT})()))
    monkeypatch.setattr(FileCommitService, "delete_all_page_history", lambda kb_id: history.append(kb_id) or 1)

    assert asyncio.run(svc.clear_wiki(KB, TENANT)) == (False, ABORT)
    assert len(checks) >= 2, "the repair scan reached the store after the guard"
    assert deletes == []
    assert history == []
