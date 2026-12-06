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
    monkeypatch.setattr(svc, "_dataset_parse_active", lambda _id: active)
    ok, message = await svc.update_dataset(caller, "kb-1", {k: dict(v) if isinstance(v, dict) else v for k, v in request.items()})
    return svc, ok, message, written


def _name(svc, tenant="tenant-1"):
    return svc.vision_index_name(tenant, "kb-1")


def _counts(svc, tenant="tenant-1"):
    """The two exact counts a decision makes: the current generation, and the legacy tenant-wide one filtered by kb."""
    return sorted([("count", _name(svc, tenant), None), ("count", svc.vision_index_name(tenant), "kb-1")])


def _no_destructive_call(store):
    return not any(call[0] in ("drop", "wipe") for call in store.calls)


# ---- the U2 table, one cell per row (fake store); RC-267: a bump replaces the drop ----

@pytest.mark.asyncio
async def test_s1_a_read_error_refuses(monkeypatch):
    store = _F._Store(fail={"count"})
    svc, ok, message, written = await _update(monkeypatch, store)
    assert ok is False and "could not be read" in message and "qdrant down" in message
    assert written == [] and ("count", _name(svc), None) in store.calls
    assert svc.KnowledgebaseService.bumps == [] and _no_destructive_call(store)


@pytest.mark.asyncio
@pytest.mark.parametrize("active, expect_ok", [(True, False), (False, True)])
async def test_s2_s3_an_absent_collection_bumps_unless_a_parse_is_active(monkeypatch, active, expect_ok):
    store = _F._Store(exists=False)
    svc, ok, message, written = await _update(monkeypatch, store, active=active)
    assert ok is expect_ok, message
    assert _no_destructive_call(store)
    if active:
        assert "being parsed" in message and written == [] and svc.KnowledgebaseService.bumps == []
    else:
        assert written and written[0]["parser_config"]["vision_search_stages"] == 3
        assert svc.KnowledgebaseService.bumps == [("kb-1", 0)]


@pytest.mark.asyncio
async def test_s4_a_collection_with_the_global_vector_is_allowed(monkeypatch):
    store = _F._Store(global_vector=True, points=40)
    svc, ok, message, written = await _update(monkeypatch, store, active=True)
    assert ok is True, message
    assert store.counts() == _counts(svc) and store.calls[2:] == [("global", _name(svc))] and written
    assert svc.KnowledgebaseService.bumps == [] and _no_destructive_call(store)


@pytest.mark.asyncio
async def test_s5_an_empty_collection_without_the_vector_under_a_parse_refuses(monkeypatch):
    store = _F._Store(points=0, global_vector=False)
    svc, ok, message, written = await _update(monkeypatch, store, active=True)
    assert ok is False and "being parsed" in message
    assert _no_destructive_call(store) and written == [] and svc.KnowledgebaseService.bumps == []


@pytest.mark.asyncio
async def test_s6_an_empty_collection_without_the_vector_is_bumped_not_dropped(monkeypatch):
    store = _F._Store(points=0, global_vector=False)
    svc, ok, message, written = await _update(monkeypatch, store)
    assert ok is True, message
    # The next ingest writes the new generation with the global vector; the old collection is left alone.
    assert store.calls and store.counts() == _counts(svc) and _no_destructive_call(store)
    assert not any(call[0] == "global" for call in store.calls), "an empty generation needs no schema read"
    assert svc.KnowledgebaseService.bumps == [("kb-1", 0)]
    assert written[0]["parser_config"]["vision_search_stages"] == 3


@pytest.mark.asyncio
async def test_s7_a_populated_collection_without_the_vector_refuses_and_saves_nothing(monkeypatch):
    store = _F._Store(points=12, global_vector=False)
    svc, ok, message, written = await _update(monkeypatch, store)
    assert ok is False and written == []
    assert message == (
        "Vision search stages cannot change to 3: the dataset's vision collection was built without the "
        "global vector and holds 12 point(s), and Qdrant cannot add a vector to an existing collection. Empty the "
        "collection first (delete the dataset's documents; points left without a document need an operator "
        "cleanup), or create a new dataset with 3 stages.")
    assert _no_destructive_call(store) and svc.KnowledgebaseService.bumps == []


# ---- transitions that need no global-vector read ----

@pytest.mark.asyncio
async def test_s8_three_to_two_on_a_populated_collection_is_allowed_in_place_without_a_global_read(monkeypatch):
    # RC-267: stages is a V7 input, so the counts are read now (before, a downward change made no read at all).
    store = _F._Store(points=7)
    svc, ok, message, written = await _update(monkeypatch, store, cfg=dict(VISION, vision_search_stages=3), chunk_num=0,
                                              request={"parser_config": {"vision_search_stages": 2}})
    assert ok is True, message
    assert store.counts() == _counts(svc) and len(store.calls) == 2  # two counts, no global read, no store write
    assert written[0]["parser_config"]["vision_search_stages"] == 2
    assert svc.KnowledgebaseService.bumps == []


@pytest.mark.asyncio
@pytest.mark.parametrize("stages", [2, 3])
async def test_s9_another_key_at_unchanged_stages_makes_no_read(monkeypatch, stages):
    store = _F._Store(points=7)
    _, ok, message, _ = await _update(monkeypatch, store, cfg=dict(VISION, vision_search_stages=stages),
                                      request={"parser_config": {"vision_topk": 9, "vision_search_stages": stages}})
    assert ok is True, message
    assert store.calls == []


@pytest.mark.asyncio
async def test_s13_vision_off_together_with_three_stages_makes_no_global_read_and_no_bump(monkeypatch):
    # The vision toggle is refused on a dataset with chunks, so the toggle cells run on an empty one. Vision off means
    # effective stages 2, so the stages value 3 does not need the global vector.
    store = _F._Store(points=7)
    svc, ok, message, _ = await _update(monkeypatch, store, chunk_num=0,
                                        request={"parser_config": {"enable_vision_rag": False, "vision_search_stages": 3}})
    assert ok is True, message
    assert not any(call[0] in ("global", "drop", "wipe") for call in store.calls)
    assert svc.KnowledgebaseService.bumps == []


# The two-save path (advisor check): stages 3 saved while vision is off, then vision turned on. The effective stages
# go 2 -> 3 on the second save. RC-267: an empty generation is bumped (the next ingest builds the new one with the
# global vector); a populated one refuses, as the schema cannot grow.
@pytest.mark.asyncio
@pytest.mark.parametrize("points", [0, 12])
async def test_turning_vision_on_at_three_stages_cannot_keep_a_collection_without_the_vector(monkeypatch, points):
    conn, name = _real_conn(points=points)
    svc, ok, message, written = await _update(
        monkeypatch, conn, chunk_num=0, cfg=dict(VISION, enable_vision_rag=False, vision_search_stages=3),
        request={"parser_config": {"enable_vision_rag": True}})
    assert conn.client.collection_exists(name), "never dropped"
    if points:
        assert ok is False and "Vision search stages cannot change to 3" in message and "12 point(s)" in message
        assert written == [] and svc.KnowledgebaseService.bumps == []
    else:
        assert ok is True, message
        assert svc.KnowledgebaseService.bumps == [("kb-1", 0)] and written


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
        request={"parser_config": {"vision_search_stages": 3, "vision_quantization": "int8"}})
    assert ok is True, message
    # Counts, then the global-vector read: all on the OWNER's collections. RC-357: no quantization call under the lock
    # (the converge step C writes it after the commit, on the owner's collection too: it reads the row's tenant_id).
    assert store.counts() == _counts(svc, "owner-1")
    assert store.calls[2:] == [("global", _name(svc, "owner-1"))]


@pytest.mark.asyncio
async def test_s10_the_bump_decision_reads_the_owners_collections_too(monkeypatch):
    store = _F._Store()
    svc, ok, message, _ = await _update(monkeypatch, store, chunk_num=0, caller="member-9", owner="owner-1",
                                        request={"parser_config": {"vision_retrieval_id": "other@x"}})
    assert ok is True, message
    assert store.calls and store.counts() == _counts(svc, "owner-1") and _no_destructive_call(store)
    assert svc.KnowledgebaseService.bumps == [("kb-1", 0)]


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

    def count(**kw):
        conn.counts.append(kw.get("exact"))
        if not conn.client.collection_exists(kw["collection_name"]):
            # The server answers 404 for an absent collection (the in-memory client raises ValueError instead).
            from httpx import Headers
            from qdrant_client.http.exceptions import UnexpectedResponse

            raise UnexpectedResponse(404, "Not Found", b"", Headers())
        return real_count(**kw)

    conn.client.count = count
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
    (False, 0, True, True),    # S6: bumped, the old collection is left in place
    (False, 4, False, True),   # S7: refused, nothing dropped
    (True, 4, True, True),     # S4: allowed, untouched
])
async def test_the_real_helpers_apply_the_table(monkeypatch, global_vector, points, expect_ok, expect_exists):
    conn, name = _real_conn(global_vector=global_vector, points=points)
    svc, ok, message, written = await _update(monkeypatch, conn)
    assert ok is expect_ok, message
    assert conn.client.collection_exists(name) is expect_exists
    assert bool(written) is expect_ok
    assert svc.KnowledgebaseService.bumps == ([("kb-1", 0)] if points == 0 else [])
    assert conn.counts and all(exact is True for exact in conn.counts), "S14: the point count is exact"


@pytest.mark.asyncio
async def test_s11_a_bump_does_not_read_the_global_vector_schema(monkeypatch):
    conn, name = _real_conn()
    reads = []
    real_has = conn.collection_has_vision_global
    monkeypatch.setattr(conn, "collection_has_vision_global", lambda n: reads.append(n) or real_has(n))
    svc, ok, message, _ = await _update(monkeypatch, conn, chunk_num=0,
                                        request={"parser_config": {"vision_retrieval_id": "other@x", "vision_search_stages": 3}})
    assert ok is True, message
    assert reads == [], "an empty generation is bumped before the schema is read"
    assert svc.KnowledgebaseService.bumps == [("kb-1", 0)]
    assert conn.client.collection_exists(name)


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [TO_THREE, {"parser_config": {"vision_retrieval_id": "other@x"}}],
                         ids=["stages-step", "model-change"])
async def test_s12_a_count_error_refuses_never_absent(monkeypatch, change):
    conn, name = _real_conn(points=0)

    def broken(**_kw):
        raise RuntimeError("qdrant down")

    conn.client.count = broken  # not a 404: it must refuse, never read as an empty collection
    svc, ok, message, written = await _update(monkeypatch, conn, chunk_num=0, request=change)
    assert ok is False and "qdrant down" in message and "could not be read" in message and written == []
    assert svc.KnowledgebaseService.bumps == []


@pytest.mark.asyncio
async def test_s12_a_404_is_an_absent_collection_not_an_error(monkeypatch):
    conn, name = _real_conn(exists=False)
    svc, ok, message, written = await _update(monkeypatch, conn, chunk_num=0)
    assert ok is True, message
    assert svc.KnowledgebaseService.bumps == [("kb-1", 0)] and written


@pytest.mark.asyncio
async def test_n1_a_populated_collection_is_never_bumped_or_emptied(monkeypatch):
    """RC-267 V4: a collection with a point is changed in place or refused; its point survives the save."""
    conn, name = _real_conn(global_vector=True, points=1)
    svc, ok, message, written = await _update(monkeypatch, conn, chunk_num=0)
    assert ok is True, message
    assert svc.KnowledgebaseService.bumps == [] and written
    assert conn.client.count(collection_name=name, exact=True).count == 1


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
