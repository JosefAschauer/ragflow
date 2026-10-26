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
"""Invariant 204 (RC-27, review r2 #1): QdrantConnection.get answers a missing collection with None, at once.

ES returns None on NotFoundError, and OB and GaussDB check the table first; Qdrant's `retrieve` raised 404 after two
1 s retries (production probe, 2026-10-25). Doc-metadata reads no longer create the tenant's collection, so the
per-document read meets a missing one. Every other error is still retried and raised."""

import pytest

import test_qdrant_conn as harness


class _Http404(Exception):
    status_code = 404


class _Http503(Exception):
    status_code = 503


class _GrpcNotFound(Exception):
    def code(self):
        return type("StatusCode", (), {"name": "NOT_FOUND"})()


def _conn(monkeypatch, error):
    module = harness._load_qdrant_module(monkeypatch)
    sleeps = []
    monkeypatch.setattr(module.time, "sleep", lambda *_a: sleeps.append(1))
    conn = module.QdrantConnection()
    calls = []

    def retrieve(**_kwargs):
        calls.append(1)
        raise error

    conn.client.retrieve = retrieve
    return conn, calls, sleeps


@pytest.mark.parametrize("error", [_Http404("Not found: Collection"), _GrpcNotFound("NOT_FOUND")], ids=["rest", "grpc"])
def test_a_missing_collection_is_none_without_retry(monkeypatch, error):
    conn, calls, sleeps = _conn(monkeypatch, error)
    assert conn.get("doc-1", "ragflow_doc_meta_tenant-x", []) is None
    assert calls == [1] and sleeps == []


def test_any_other_error_is_retried_and_raised(monkeypatch):
    conn, calls, _ = _conn(monkeypatch, _Http503("Service Unavailable"))
    with pytest.raises(_Http503):
        conn.get("doc-1", "ragflow_doc_meta_tenant-x", [])
    assert len(calls) > 1


def test_a_missing_point_in_an_existing_collection_is_none(monkeypatch):
    module = harness._load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    assert conn.get("absent", "ragflow_tenant", ["kb-1"]) is None
