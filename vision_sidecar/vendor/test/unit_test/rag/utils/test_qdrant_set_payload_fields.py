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
"""Slice 5a: §9 validated field-scoped payload writer on the Qdrant conn. Never a
vector touch, never a cross-(kb,doc) write, never a full-point upsert."""

import logging

import pytest

from rag.utils.qdrant_conn import QdrantConnection

VISION_IDX = "ragflow_tenant1_vision"  # _is_vision_index -> True -> lexical fence skipped


class _Rec:
    def __init__(self, pid, payload):
        self.id = pid
        self.payload = payload


class _FakeClient:
    def __init__(self, records):
        self._records = records
        self.set_calls = []
        self.delete_calls = []
        self.upsert_calls = []
        self.overwrite_calls = []
        self.update_vectors_calls = []

    def retrieve(self, collection_name, ids, with_payload, with_vectors):
        assert with_vectors is False  # payload-only fetch
        return list(self._records)

    def set_payload(self, collection_name, points, payload, wait):
        self.set_calls.append({"collection": collection_name, "points": points, "payload": payload})

    def delete_payload(self, collection_name, points, keys, wait):
        self.delete_calls.append({"collection": collection_name, "points": points, "keys": keys})

    # any of these being called would be a vector/full-point touch — must stay empty
    def upsert(self, *a, **k):
        self.upsert_calls.append((a, k))

    def overwrite_payload(self, *a, **k):
        self.overwrite_calls.append((a, k))

    def update_vectors(self, *a, **k):
        self.update_vectors_calls.append((a, k))


def _conn(records):
    conn = QdrantConnection.__new__(QdrantConnection)
    conn.client = _FakeClient(records)
    conn.logger = logging.getLogger("test-qdrant")
    return conn


def _point(kb="kb1", doc="d1", **extra):
    payload = {"kb_id": kb, "doc_id": doc}
    payload.update(extra)
    return _Rec("stored-uuid", payload)


def test_set_payload_fields_happy_path_is_payload_only():
    conn = _conn([_point(content="x")])
    prior = conn.set_payload_fields(VISION_IDX, "kb1", "member-1",
                                    {"artifact_group_id": "g1", "artifact_group_ord": 0}, "d1")
    assert conn.client.set_calls and conn.client.set_calls[0]["payload"] == {"artifact_group_id": "g1", "artifact_group_ord": 0}
    # never a vector / full-point write
    assert conn.client.upsert_calls == [] and conn.client.overwrite_calls == [] and conn.client.update_vectors_calls == []
    # prior values: both fields were absent
    assert prior == {"present": {}, "missing": ["artifact_group_id", "artifact_group_ord"]}


def test_set_payload_fields_returns_present_prior_values():
    conn = _conn([_point(artifact_group_id="old")])
    prior = conn.set_payload_fields(VISION_IDX, "kb1", "m", {"artifact_group_id": "new"}, "d1")
    assert prior == {"present": {"artifact_group_id": "old"}, "missing": []}


def test_set_payload_fields_refuses_cross_kb():
    conn = _conn([_point(kb="kb2")])  # point belongs to another KB in a shared collection
    assert conn.set_payload_fields(VISION_IDX, "kb1", "m", {"artifact_group_id": "g"}, "d1") is None
    assert conn.client.set_calls == []


def test_set_payload_fields_refuses_cross_doc():
    conn = _conn([_point(doc="d2")])
    assert conn.set_payload_fields(VISION_IDX, "kb1", "m", {"artifact_group_id": "g"}, "d1") is None
    assert conn.client.set_calls == []


def test_set_payload_fields_missing_point():
    conn = _conn([])
    assert conn.set_payload_fields(VISION_IDX, "kb1", "m", {"artifact_group_id": "g"}, "d1") is None
    assert conn.client.set_calls == []


def test_set_payload_fields_refuses_unscoped_write():
    conn = _conn([_point()])
    assert conn.set_payload_fields(VISION_IDX, "", "m", {"artifact_group_id": "g"}, "d1") is None
    assert conn.set_payload_fields(VISION_IDX, "kb1", "m", {"artifact_group_id": "g"}, "") is None
    assert conn.client.set_calls == []


@pytest.mark.parametrize("bad_key", [
    "id", "kb_id", "doc_id",          # identity — would re-home the point
    "q_0_vec", "sparse_vec",          # ordinary vectors
    "vision_late_vec", "vision_dense", "vision_late",  # named vision vectors + catch-all
])
def test_set_payload_fields_rejects_identity_and_vector_keys(bad_key):
    conn = _conn([_point()])
    with pytest.raises(ValueError):
        conn.set_payload_fields(VISION_IDX, "kb1", "m", {bad_key: "x"}, "d1")
    assert conn.client.set_calls == []


def test_delete_payload_fields_happy_and_scope():
    conn = _conn([_point(stale_key="v")])
    assert conn.delete_payload_fields(VISION_IDX, "kb1", "m", ["stale_key"], "d1") is True
    assert conn.client.delete_calls and conn.client.delete_calls[0]["keys"] == ["stale_key"]

    conn2 = _conn([_point(kb="kb2")])
    assert conn2.delete_payload_fields(VISION_IDX, "kb1", "m", ["stale_key"], "d1") is False
    assert conn2.client.delete_calls == []


def test_base_default_raises_not_implemented():
    from common.doc_store.doc_store_base import DocStoreConnection

    # the base method body only raises — call it unbound so we need no engine instance.
    with pytest.raises(NotImplementedError):
        DocStoreConnection.set_payload_fields(None, "i", "kb", "p", {"a": 1}, "d")
    with pytest.raises(NotImplementedError):
        DocStoreConnection.delete_payload_fields(None, "i", "kb", "p", ["a"], "d")
