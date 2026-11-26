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
"""Invariant 262 (RC-247): the six vision ingestion keys follow the dataset, and stages is a collection-schema setting.

U2 (operator ruling D-1, D-4, 2026-11-25): a change to 3 vision search stages is allowed only when the owner's per-KB
collection can hold the global vector (Qdrant cannot add a named vector to an existing collection). The collection is
read strictly; a read error refuses. U1: the six keys are dataset-owned (propagation, chunk-method carry). Design
record: docs/develop/audits/prodbug_round4_20261025/rc247_design_20261125.md (cells S1-S14, O9, O11).
"""

import importlib.util
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent


def _load(name):
    spec = importlib.util.spec_from_file_location(f"_rc247_{name}", _HERE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_F = _load("test_settings_prodbug_fixes")
_D = _load("test_dataset_api_service")

# The pins' own list (sol F10): never the production set, so dropping a key from it fails here.
SIX_KEYS = {"vision_use_toolkit": False, "vision_pool_strategy": "gaussian", "vision_pool_max_rows": 64,
            "vision_autocrop": False, "vision_autocrop_threshold": 0.5, "vision_search_stages": 3}

VISION = dict(_F.VISION, vision_search_stages=2)
TO_THREE = {"parser_config": {"vision_search_stages": 3}}
REFUSED_POPULATED = "Vision search stages cannot change to 3"


async def _update(monkeypatch, store, *, cfg=None, chunk_num=3, request=TO_THREE, caller="tenant-1", owner="tenant-1",
                  active=False):
    svc = _F._dataset_service(monkeypatch)
    kb = _F._kb(dict(VISION if cfg is None else cfg), chunk_num=chunk_num)
    kb.tenant_id = owner
    written = []
    _F._update_stubs(monkeypatch, svc, kb, store, written)
    monkeypatch.setattr(svc.DocumentService, "query",
                        lambda **k: [object()] if active and k.get("run") == svc.TaskStatus.RUNNING else [], raising=False)
    ok, message = await svc.update_dataset(caller, "kb-1", {k: dict(v) if isinstance(v, dict) else v for k, v in request.items()})
    return svc, ok, message, written


def _name(svc, tenant="tenant-1"):
    return svc.vision_index_name(tenant, "kb-1")


# ---- the U2 table, one cell per row (fake store) ----

@pytest.mark.asyncio
async def test_s1_a_read_error_refuses(monkeypatch):
    store = _F._Store(fail={"state"})
    svc, ok, message, written = await _update(monkeypatch, store)
    assert ok is False and "could not be read" in message and "qdrant down" in message
    assert written == [] and store.calls == [("state", _name(svc))]


@pytest.mark.asyncio
@pytest.mark.parametrize("active, expect_ok", [(True, False), (False, True)])
async def test_s2_s3_an_absent_collection_is_allowed_unless_a_parse_is_active(monkeypatch, active, expect_ok):
    store = _F._Store(exists=False)
    svc, ok, message, written = await _update(monkeypatch, store, active=active)
    assert ok is expect_ok, message
    assert ("drop", _name(svc)) not in store.calls
    if active:
        assert "being parsed" in message and written == []
    else:
        assert written and written[0]["parser_config"]["vision_search_stages"] == 3


@pytest.mark.asyncio
async def test_s4_a_collection_with_the_global_vector_is_allowed(monkeypatch):
    store = _F._Store(global_vector=True, points=40)
    svc, ok, message, written = await _update(monkeypatch, store, active=True)
    assert ok is True, message
    assert store.calls == [("state", _name(svc))] and written


@pytest.mark.asyncio
async def test_s5_an_empty_collection_without_the_vector_under_a_parse_refuses(monkeypatch):
    store = _F._Store(points=0, global_vector=False)
    svc, ok, message, written = await _update(monkeypatch, store, active=True)
    assert ok is False and "being parsed" in message
    assert ("drop", _name(svc)) not in store.calls and written == []


@pytest.mark.asyncio
async def test_s6_an_empty_collection_without_the_vector_is_dropped_then_allowed(monkeypatch):
    store = _F._Store(points=0, global_vector=False)
    svc, ok, message, written = await _update(monkeypatch, store)
    assert ok is True, message
    # The strict read, then the drop: the next ingest recreates it with the global vector.
    assert store.calls[:3] == [("state", _name(svc)), ("state", _name(svc)), ("drop", _name(svc))]
    assert written[0]["parser_config"]["vision_search_stages"] == 3


@pytest.mark.asyncio
async def test_s7_a_populated_collection_without_the_vector_refuses_and_saves_nothing(monkeypatch):
    store = _F._Store(points=12, global_vector=False)
    svc, ok, message, written = await _update(monkeypatch, store)
    assert ok is False and written == []
    assert message == (
        f"Vision search stages cannot change to 3: the dataset's vision collection {_name(svc)} was built without the "
        "global vector and holds 12 point(s), and Qdrant cannot add a vector to an existing collection. Empty the "
        "collection first (delete the dataset's documents; points left without a document need an operator "
        "cleanup), or create a new dataset with 3 stages.")
    assert ("drop", _name(svc)) not in store.calls


# ---- transitions that make no stages read ----

@pytest.mark.asyncio
async def test_s8_three_to_two_on_an_empty_dataset_with_points_is_allowed_without_a_read(monkeypatch):
    store = _F._Store(points=7)
    svc, ok, message, written = await _update(monkeypatch, store, cfg=dict(VISION, vision_search_stages=3), chunk_num=0,
                                              request={"parser_config": {"vision_search_stages": 2}})
    assert ok is True, message
    assert store.calls == [] and written[0]["parser_config"]["vision_search_stages"] == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("stages", [2, 3])
async def test_s9_another_key_at_unchanged_stages_makes_no_read(monkeypatch, stages):
    store = _F._Store(points=7)
    _, ok, message, _ = await _update(monkeypatch, store, cfg=dict(VISION, vision_search_stages=stages),
                                      request={"parser_config": {"vision_topk": 9, "vision_search_stages": stages}})
    assert ok is True, message
    assert store.calls == []


@pytest.mark.asyncio
async def test_s13_vision_off_together_with_three_stages_makes_no_read(monkeypatch):
    # The vision toggle is refused on a dataset with chunks, so the toggle cells run on an empty one.
    store = _F._Store(points=7)
    _, ok, message, _ = await _update(monkeypatch, store, chunk_num=0,
                                      request={"parser_config": {"enable_vision_rag": False, "vision_search_stages": 3}})
    assert ok is True, message
    assert not any(call[0] in ("state", "drop") for call in store.calls)


# The two-save path (advisor check): stages 3 saved while vision is off, then vision turned on. The effective stages
# go 2 -> 3 on the second save. On an empty dataset the F-SET-17 reset fires first (enable_vision_rag is a schema
# setting) and refuses a collection that still holds points; the stages step is the second line for the same state.
@pytest.mark.asyncio
@pytest.mark.parametrize("points", [0, 12])
async def test_turning_vision_on_at_three_stages_cannot_keep_a_collection_without_the_vector(monkeypatch, points):
    conn, name = _real_conn(points=points)
    _, ok, message, written = await _update(
        monkeypatch, conn, chunk_num=0, cfg=dict(VISION, enable_vision_rag=False, vision_search_stages=3),
        request={"parser_config": {"enable_vision_rag": True}})
    if points:
        assert ok is False and f"still holds {points} point(s)" in message and written == []
        assert conn.client.collection_exists(name)
    else:
        assert ok is True, message
        assert not conn.client.collection_exists(name), "recreated with the global vector at the next ingest"


def test_effective_stages_are_two_while_vision_is_off(monkeypatch):
    from rag.utils.vision_rag import vision_search_stages

    svc = _D._load_dataset_api_service_module(monkeypatch)
    assert svc._effective_vision_stages({"enable_vision_rag": False, "vision_search_stages": 3}, vision_search_stages) == 2
    assert svc._effective_vision_stages({"enable_vision_rag": True, "vision_search_stages": 3}, vision_search_stages) == 3


# ---- S10 (D-4): a team member's update names the owner's collections ----

@pytest.mark.asyncio
async def test_s10_a_team_members_update_reads_and_changes_the_owners_collections(monkeypatch):
    store = _F._Store(global_vector=True, points=3)
    svc, ok, message, _ = await _update(
        monkeypatch, store, caller="member-9", owner="owner-1",
        request={"parser_config": {"vision_search_stages": 3, "vision_quantization": "int8",
                                   "vision_sparse_mode": "sentence_transformers"}})
    assert ok is True, message
    assert store.calls == [("state", _name(svc, "owner-1")), ("quant", _name(svc, "owner-1"), "int8"),
                           ("sparse", _name(svc, "owner-1")), ("sparse", svc.vision_index_name("owner-1"))]


@pytest.mark.asyncio
async def test_s10_the_f_set_17_reset_uses_the_owners_collection_too(monkeypatch):
    store = _F._Store()
    svc, ok, message, _ = await _update(monkeypatch, store, chunk_num=0, caller="member-9", owner="owner-1",
                                        request={"parser_config": {"vision_retrieval_id": "other@x"}})
    assert ok is True, message
    assert store.calls == [("state", _name(svc, "owner-1")), ("drop", _name(svc, "owner-1"))]


# ---- S6, S11, S12, S14 and N1 through the real connector helpers (an in-memory Qdrant) ----

def _real_conn(*, global_vector=False, points=0, exists=True):
    from qdrant_client import QdrantClient, models

    from rag.utils.qdrant_conn import QdrantConnection

    conn = object.__new__(QdrantConnection)
    conn.client = QdrantClient(":memory:")
    import logging

    conn.logger = logging.getLogger("rc247")
    conn.counts = []
    real_count = conn.client.count
    conn.client.count = lambda **kw: conn.counts.append(kw.get("exact")) or real_count(**kw)
    name = "ragflow_tenant-1_kb-1_vision"
    if exists:
        vectors = {"vision_dense": models.VectorParams(size=2, distance=models.Distance.COSINE)}
        if global_vector:
            vectors["vision_global"] = models.VectorParams(size=2, distance=models.Distance.COSINE)
        conn.client.create_collection(name, vectors_config=vectors)
        if points:
            conn.client.upsert(name, points=[models.PointStruct(id=i + 1, vector={"vision_dense": [1.0, 0.0]}, payload={})
                                             for i in range(points)], wait=True)
    return conn, name


@pytest.mark.asyncio
@pytest.mark.parametrize("global_vector, points, expect_ok, expect_exists", [
    (False, 0, True, False),   # S6: dropped, then allowed
    (False, 4, False, True),   # S7: refused, nothing dropped
    (True, 4, True, True),     # S4: allowed, untouched
])
async def test_the_real_helpers_apply_the_table(monkeypatch, global_vector, points, expect_ok, expect_exists):
    conn, name = _real_conn(global_vector=global_vector, points=points)
    _, ok, message, written = await _update(monkeypatch, conn)
    assert ok is expect_ok, message
    assert conn.client.collection_exists(name) is expect_exists
    assert bool(written) is expect_ok
    assert conn.counts and all(exact is True for exact in conn.counts), "S14: the point count is exact"


@pytest.mark.asyncio
async def test_s11_the_f_set_17_reset_fires_first_and_the_stages_step_does_not_follow(monkeypatch):
    conn, name = _real_conn()
    reads = []
    real_state = conn.vision_collection_state
    monkeypatch.setattr(conn, "vision_collection_state", lambda n: reads.append(n) or real_state(n))
    _, ok, message, _ = await _update(monkeypatch, conn, chunk_num=0,
                                      request={"parser_config": {"vision_retrieval_id": "other@x", "vision_search_stages": 3}})
    assert ok is True, message
    assert reads == [name], "one strict read (the reset's); the stages step did not run after it"
    assert not conn.client.collection_exists(name)


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [TO_THREE, {"parser_config": {"vision_retrieval_id": "other@x"}}],
                         ids=["stages-step", "f-set-17"])
async def test_s12_an_existence_read_error_refuses_never_absent(monkeypatch, change):
    conn, name = _real_conn(points=0)
    monkeypatch.setattr("rag.utils.qdrant_conn.time.sleep", lambda _s: None)

    def broken(**_kw):
        raise RuntimeError("qdrant down")

    conn.client.collection_exists = broken
    _, ok, message, written = await _update(monkeypatch, conn, chunk_num=0, request=change)
    assert ok is False and "qdrant down" in message and written == []


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [TO_THREE, {"parser_config": {"vision_retrieval_id": "other@x"}}],
                         ids=["stages-step", "f-set-17"])
async def test_n1_a_drop_that_did_not_happen_refuses(monkeypatch, change):
    """sol r2 N1: drop_vision_idx_if_empty reads existence through index_exist, which answers False on an error.
    A False after the strict read proved the collection exists is not a success."""
    conn, name = _real_conn(points=0)
    monkeypatch.setattr(conn, "index_exist", lambda *_a, **_k: False)
    _, ok, message, written = await _update(monkeypatch, conn, chunk_num=0, request=change)
    assert ok is False and "it was not dropped" in message and written == []
    assert conn.client.collection_exists(name)


@pytest.mark.asyncio
async def test_n1_a_point_written_between_the_count_and_the_drop_refuses(monkeypatch):
    conn, name = _real_conn(points=0)
    real_drop = conn.drop_vision_idx_if_empty

    def drop_after_a_write(n):
        from qdrant_client import models

        conn.client.upsert(n, points=[models.PointStruct(id=99, vector={"vision_dense": [1.0, 0.0]}, payload={})], wait=True)
        return real_drop(n)

    monkeypatch.setattr(conn, "drop_vision_idx_if_empty", drop_after_a_write)
    _, ok, message, written = await _update(monkeypatch, conn)
    assert ok is False and "still holds 1 point(s)" in message and written == []


def test_the_strict_read_refuses_a_non_vision_collection():
    conn, _ = _real_conn()
    with pytest.raises(ValueError, match="not a vision collection"):
        conn.vision_collection_state("ragflow_tenant-1")


# ---- U1: the six keys are dataset-owned ----

def test_o9_unparsed_documents_receive_the_six_keys(monkeypatch):
    # Through the loaded module (the real key list, stubbed services): importing the real service module directly
    # fails once another loader in the same process has stubbed its dependencies (the gate runs these together).
    svc = _D._load_dataset_api_service_module(monkeypatch)
    updates = {}
    docs = ([{"id": "d1", "chunk_num": 0, "progress": 0, "parser_config": {}}], 1)
    monkeypatch.setattr(svc.DocumentService, "get_by_kb_id", lambda *_a, **_k: docs, raising=False)
    monkeypatch.setattr(svc.DocumentService, "update_parser_config", lambda i, c: updates.__setitem__(i, c), raising=False)
    svc._propagate_vision_settings_to_unparsed_documents("kb", dict(SIX_KEYS))
    assert {k: updates["d1"].get(k) for k in SIX_KEYS} == SIX_KEYS


@pytest.mark.asyncio
async def test_o11_a_chunk_method_switch_carries_the_six_keys(monkeypatch):
    stored = await _D._rc239_switch(monkeypatch, {"enable_vision_rag": True, **SIX_KEYS}, {"parser_id": "book"},
                                    lambda method, _cfg: {"chunk_token_num": 512, "method": method})
    assert {k: stored.get(k) for k in SIX_KEYS} == SIX_KEYS


def test_the_six_keys_moved_out_of_the_method_independent_set(monkeypatch):
    svc = _D._load_dataset_api_service_module(monkeypatch)
    assert not (set(SIX_KEYS) & svc.METHOD_INDEPENDENT_FORK_KEYS)


def test_threshold_accessor_reads_a_stored_zero():
    """R1 (U1b): validation admits 0, so the accessor must read it as 0, not as the default."""
    from rag.utils.vision_rag import vision_autocrop_threshold

    cases = [({"vision_autocrop_threshold": 0}, 0.0), ({"vision_autocrop_threshold": None}, 0.95), ({}, 0.95),
             ({"vision_autocrop_threshold": "x"}, 0.95), ({"vision_autocrop_threshold": 1.5}, 1.0),
             ({"vision_autocrop_threshold": 0.4}, 0.4)]
    assert [vision_autocrop_threshold(cfg) for cfg, _ in cases] == [want for _, want in cases]
