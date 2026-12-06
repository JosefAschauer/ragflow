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
"""Invariant 318 (C3-F5, F71): ``QdrantConnection.delete_idx`` on a metadata or vision collection probes strictly.

Present → dropped, True. Absent → None (nothing to drop). A failed probe raises before any drop, so a caller can no
longer read an unreachable store as "already gone" (before: ``index_exist`` swallowed to False → None).
"""

import importlib.util
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location("_inv318_f71_qdrant_loader", Path(__file__).resolve().parent / "test_qdrant_conn.py")
_LOADER = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_LOADER)


class StoreDown(Exception):
    pass


@pytest.fixture
def conn(monkeypatch):
    module = _LOADER._load_qdrant_module(monkeypatch)
    monkeypatch.setattr(module.time, "sleep", lambda *_a: None)
    return module.QdrantConnection()


@pytest.mark.parametrize("name", ["ragflow_doc_meta_t1", "ragflow_t1_vision"], ids=["metadata", "vision"])
@pytest.mark.parametrize(
    "exists, expected, dropped",
    [(True, True, True), (False, None, False), (StoreDown("unreachable"), StoreDown, False)],
    ids=["present", "absent", "probe-raises"],
)
def test_f71_delete_idx_probes_strictly(conn, monkeypatch, name, exists, expected, dropped):
    drops = []

    def collection_exists(collection_name):
        if isinstance(exists, Exception):
            raise exists
        return exists

    monkeypatch.setattr(conn.client, "collection_exists", collection_exists)
    monkeypatch.setattr(conn.client, "delete_collection", lambda collection_name: drops.append(collection_name) or True)
    if expected is StoreDown:
        with pytest.raises(StoreDown):
            conn.delete_idx(name, "")
    else:
        assert conn.delete_idx(name, "") is expected
    assert drops == ([name] if dropped else [])


@pytest.mark.parametrize("name", ["ragflow_doc_meta_t1", "ragflow_t1_vision"], ids=["metadata", "vision"])
def test_f71_a_failed_drop_returns_false(conn, monkeypatch, name):
    """S6 / S13 report ``is False``: the drop itself failing after a present probe."""

    def delete_collection(collection_name):
        raise StoreDown("drop failed")

    monkeypatch.setattr(conn.client, "collection_exists", lambda collection_name: True)
    monkeypatch.setattr(conn.client, "delete_collection", delete_collection)
    assert conn.delete_idx(name, "") is False
