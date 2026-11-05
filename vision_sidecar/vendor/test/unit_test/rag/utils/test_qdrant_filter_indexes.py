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
"""Pin invariant 200 (round 3 S6, Go-lab register RC-10): filter payload indexes on Qdrant.

Every retrieval leg filters on `kb_id`, `available_int` (a range) and is-empty conditions, and the section walk and
artifact enrichment filter on `doc_id`; none of those fields had a payload index, so Qdrant evaluated them from
on-disk payload (lab: 1.9 s -> 0.01 s per dense leg once indexed). A NEW collection now gets the indexes when it is
created. An existing collection gets them only from the operator script (decision D-B2), never lazily on a write,
because building an index on a large collection inside a request is the cost the script exists to schedule.
"""

import logging
from types import SimpleNamespace

import pytest

import test_qdrant_conn as harness

TEXT_FIELDS = {"kb_id": "keyword", "doc_id": "keyword", "available_int": "integer", "artifact_group_kind": "keyword",
               "navigation_kind_kwd": "keyword", "compile_kwd": "keyword", "knowledge_graph_kwd": "keyword",
               # RC-40: the owner fields the failed-parse cleanup filters on.
               "source_doc_ids": "keyword", "source_id": "keyword", "doc_ids_kwd": "keyword"}
# Review r1 #1: the vision leg filters on kb_id too (the legacy tenant-wide vision collection holds several datasets).
VISION_FIELDS = {"kb_id": "keyword", "doc_id": "keyword", "available_int": "integer", "artifact_group_kind": "keyword",
                 "navigation_kind_kwd": "keyword", "vision_context_only_b": "bool"}


def _conn(monkeypatch):
    module = harness._load_qdrant_module(monkeypatch)
    return module, module.QdrantConnection()


def test_a_new_text_collection_gets_the_filter_indexes(monkeypatch):
    _, conn = _conn(monkeypatch)
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    indexes = conn.client.collections["ragflow_tenant"]["payload_indexes"]
    assert {k: indexes.get(k) for k in TEXT_FIELDS} == TEXT_FIELDS
    assert "content_with_weight" in indexes and indexes["text_lexical_generation_kwd"] == "keyword"


def test_an_existing_collection_gets_no_index_on_the_request_path(monkeypatch):
    """D-B2 / plan review r1 #7: no lazy build on a large live collection."""
    _, conn = _conn(monkeypatch)
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    indexes = conn.client.collections["ragflow_tenant"]["payload_indexes"]
    for field in TEXT_FIELDS:
        indexes.pop(field)
    conn.create_idx("ragflow_tenant", "kb-2", 3)  # the existing, ready branch
    conn.insert([harness._make_doc("d1", [1.0, 0.0, 0.0], available_int=1)], "ragflow_tenant", "kb-2")
    assert not set(TEXT_FIELDS) & set(indexes)


def test_ensure_filter_indexes_builds_only_the_missing_ones(monkeypatch):
    _, conn = _conn(monkeypatch)
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    indexes = conn.client.collections["ragflow_tenant"]["payload_indexes"]
    indexes.pop("doc_id")
    calls = []
    real = conn.client.create_payload_index
    conn.client.create_payload_index = lambda **kw: calls.append(kw["field_name"]) or real(**kw)
    assert conn.ensure_filter_indexes("ragflow_tenant") == (["doc_id"], [])
    assert calls == ["doc_id"]
    assert conn.ensure_filter_indexes("ragflow_tenant") == ([], [])


def test_a_failed_index_build_is_reported_not_hidden(monkeypatch, caplog):
    _, conn = _conn(monkeypatch)
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    conn.client.collections["ragflow_tenant"]["payload_indexes"].pop("kb_id")

    def refuse(**kw):
        raise RuntimeError("disk full")

    conn.client.create_payload_index = refuse
    conn._retry = lambda fn, **kw: fn(**kw)
    with caplog.at_level(logging.WARNING):
        created, failed = conn.ensure_filter_indexes("ragflow_tenant")
    assert created == [] and failed == ["kb_id"]
    assert any("kb_id" in r.getMessage() and r.levelno == logging.WARNING for r in caplog.records)


def test_an_unreadable_collection_does_not_fail_its_creation(monkeypatch, caplog):
    _, conn = _conn(monkeypatch)

    def unreadable(_name):
        raise RuntimeError("not visible yet")

    conn.client.get_collection = unreadable
    with caplog.at_level(logging.WARNING):
        created, failed = conn.ensure_filter_indexes("ragflow_tenant")
    assert created == [] and set(failed) == set(TEXT_FIELDS)
    assert any("not visible yet" in r.getMessage() for r in caplog.records)


def test_a_failed_text_index_is_logged_at_warning(monkeypatch, caplog):
    _, conn = _conn(monkeypatch)
    conn.create_idx("ragflow_tenant", "kb-1", 3)

    def refuse(**kw):
        raise RuntimeError("disk full")

    conn.client.create_payload_index = refuse
    conn._retry = lambda fn, **kw: fn(**kw)
    with caplog.at_level(logging.WARNING):
        conn._ensure_text_indexes("ragflow_tenant")
    assert any("content_with_weight" in r.getMessage() and r.levelno == logging.WARNING for r in caplog.records)


def test_vision_and_metadata_collections_get_their_own_sets(monkeypatch):
    _, conn = _conn(monkeypatch)
    assert {k: v.lower() for k, v in conn._filter_index_fields("ragflow_tenant_kb-1_vision")} == VISION_FIELDS
    assert dict(conn._filter_index_fields("ragflow_doc_meta_tenant")) == {}


def test_a_new_vision_collection_gets_the_filter_indexes(monkeypatch):
    _, conn = _conn(monkeypatch)
    created = {}
    conn.index_exist = lambda *_a: False
    conn._vision_vectors_config = lambda *a, **k: {}
    conn._retry = lambda fn, **kw: fn(**kw)
    conn.client.create_collection = lambda **kw: created.setdefault(kw["collection_name"], {"payload_indexes": {}}) and True
    conn.client.get_collection = lambda name: SimpleNamespace(payload_schema=dict(created[name]["payload_indexes"]))
    conn.client.create_payload_index = lambda **kw: created[kw["collection_name"]]["payload_indexes"].__setitem__(kw["field_name"], kw["field_schema"]) or True
    assert conn.create_vision_idx("ragflow_tenant_kb-1_vision", 4, 4) is True
    assert created["ragflow_tenant_kb-1_vision"]["payload_indexes"] == VISION_FIELDS


@pytest.mark.parametrize("apply", [False, True], ids=["dry-run", "apply"])
def test_the_operator_script_lists_then_builds_the_missing_indexes(monkeypatch, apply, capsys):
    import importlib.util
    from pathlib import Path

    _, conn = _conn(monkeypatch)
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    conn.client.collections["ragflow_tenant"]["payload_indexes"].pop("doc_id")
    path = Path(__file__).resolve().parents[4] / "scripts" / "ensure_qdrant_filter_indexes.py"
    spec = importlib.util.spec_from_file_location("ensure_qdrant_filter_indexes", path)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    conn.client.collections["staging_other"] = {"payload_indexes": {}}  # not ours: never touched (review r1 #3)
    code = script.run(conn, apply=apply, build_timeout=1234)
    out = capsys.readouterr().out
    assert code == 0
    assert "ragflow_tenant" in out and "doc_id" in out and "staging_other" not in out
    assert ("doc_id" in conn.client.collections["ragflow_tenant"]["payload_indexes"]) is apply
    assert conn.client.collections["staging_other"]["payload_indexes"] == {}
    if apply:
        # Review r1 #2: the build waits the operator's timeout once, instead of the client's short timeout + retry.
        assert conn.client.last_index_timeout == 1234
