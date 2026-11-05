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
"""Invariant 198 (register B1 RC-6 writers): the wiki map-state writer reads the document store's answer.
``insert`` reports failure as a non-empty error list and ``update`` as ``False`` (invariant 172 style); a refusal
raises instead of being credited silently. The dataset_graph meta writer (W4) was retired by invariant 230. Lives
next to ``test_qdrant_bookkeeping_rows.py``: the knowlege_compile test directory's conftest replaces ``structure``
in ``sys.modules`` with a stub."""

import asyncio
from unittest.mock import patch

import pytest

import common.settings  # noqa: F401  (resolves the settings/redis import cycle first)
from common import settings


class RefusingStore:
    """A docStoreConn whose insert/update answer as the real connectors do: an error list, a bool."""

    def __init__(self, refuse=(), existing=None, update_ok=True):
        self.refuse = set(refuse)
        self.existing = existing
        self.update_ok = update_ok
        self.inserted = []
        self.updated = []

    def get(self, *_args, **_kwargs):
        return self.existing

    def insert(self, rows, _index, _kb_id):
        self.inserted.append([dict(r) for r in rows])
        kinds = {r.get("compile_kwd") for r in rows} | {r.get("knowledge_graph_kwd") for r in rows}
        if kinds & self.refuse:
            return [f"{rows[0]['id']}:missing_dense_vector"]
        return []

    def update(self, _condition, payload, _index, _kb_id):
        self.updated.append(dict(payload))
        return self.update_ok

    def delete(self, *_args, **_kwargs):
        return 0


async def _no_previous(*_args, **_kwargs):
    return None


def _commit_wiki(store):
    from rag.advanced_rag.knowlege_compile import wiki

    with patch.object(settings, "docStoreConn", store, create=True), patch.object(wiki, "_wiki_load_active_map_generation", _no_previous):
        asyncio.run(wiki._wiki_commit_active_map_state("tenant1", "kb1", {"c1": {"doc_id": "d1", "hash": "h1"}}))


def test_wiki_state_rows_refused_raise_before_the_marker():
    from rag.advanced_rag.knowlege_compile import wiki

    store = RefusingStore(refuse={wiki.WIKI_MAP_STATE_COMPILE_KWD})
    with pytest.raises(RuntimeError, match="missing_dense_vector"):
        _commit_wiki(store)
    assert len(store.inserted) == 1, "the marker must not be written after a refused state batch"


def test_wiki_marker_refused_raises():
    from rag.advanced_rag.knowlege_compile import wiki

    store = RefusingStore(refuse={wiki.WIKI_MAP_STATE_META_COMPILE_KWD})
    with pytest.raises(RuntimeError, match="missing_dense_vector"):
        _commit_wiki(store)
    assert len(store.inserted) == 2


def test_dataset_graph_writer_is_retired():
    # Invariant 230: W5 is the only writer of dataset structure rows; the W4 dataset_graph writer is gone.
    from rag.advanced_rag.knowlege_compile import structure

    assert not hasattr(structure, "_struct_upsert_dataset_graph_json")
    assert not hasattr(structure, "rebuild_dataset_structure_graph_json")
