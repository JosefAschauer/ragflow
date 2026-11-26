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
"""Invariant 262 (RC-247, U3): a vision query asks a collection only for vectors its points have.

The global vector is a collection-schema property, read on every query (never cached). A collection without it gets
the 2-stage shape; a collection with it gets the 3-stage cascade over the points that hold the vector plus a plain
stage-1 prefetch over the points that do not, disjoint by ``has_vector``. Design record:
docs/develop/audits/prodbug_round4_20261025/rc247_design_20261125.md (cells Q1-Q7, Q3m).
"""

import importlib.util
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from common.doc_store.doc_store_base import MatchDenseExpr, MatchMultiVectorExpr, MatchSparseExpr

_HERE = Path(__file__).resolve().parent
_SPEC = importlib.util.spec_from_file_location("_rc247_qdrant_loader", _HERE / "test_qdrant_conn.py")
_LOADER = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_LOADER)

_COL = "ragflow_tenant_kb_vision"


def _conn(monkeypatch, schemas):
    """A connection whose collections hold the named vectors in ``schemas`` (a dict: name -> list of names, or an
    exception to raise); records every query and every schema read."""
    module = _LOADER._load_qdrant_module(monkeypatch)
    module._VISION_GLOBAL_MISSING_WARNED.clear()
    conn = module.QdrantConnection()
    conn.queries, conn.schema_reads = [], []

    def get_collection(name):
        conn.schema_reads.append(name)
        schema = schemas[name]
        if isinstance(schema, Exception):
            raise schema
        return SimpleNamespace(config=SimpleNamespace(params=SimpleNamespace(vectors={v: object() for v in schema})))

    monkeypatch.setattr(conn.client, "get_collection", get_collection)
    monkeypatch.setattr(conn.client, "query_points", lambda **kw: conn.queries.append(kw) or SimpleNamespace(points=[]))
    return module, conn


def _multi(global_vector=(0.7, 0.8), **extra):
    options = {"global_prefetch_k": 19, **extra}
    if global_vector is not None:
        options["global_vector"] = list(global_vector)
    return MatchMultiVectorExpr("vision_late", [[0.1, 0.2]], "float", 7, prefetch_vector_name="vision_dense",
                                prefetch_vector=[0.5, 0.6], prefetch_topn=11, extra_options=options)


def _shape(value):
    """A request as plain data, so two requests compare by content."""
    if isinstance(value, list):
        return [_shape(v) for v in value]
    if isinstance(value, dict):
        return {k: _shape(v) for k, v in value.items()}
    if hasattr(value, "__dict__"):
        return {"__type__": type(value).__name__, **{k: _shape(v) for k, v in vars(value).items()}}
    return value


def _mentions_global(value) -> bool:
    return "vision_global" in repr(_shape(value))


def _query(conn, name=_COL, multi=None, sparse=None, condition=None):
    conn._query_points_multivector(name, multi or _multi(), None, sparse, condition if condition is not None else {"available_int": 1},
                                   ["kb-1"], False, 7)
    return conn.queries[-1]


# Q1 (the control): no global vector requested -> no schema read, and the request is today's 2-stage shape.
def test_q1_without_a_global_vector_the_request_is_unchanged_and_reads_no_schema(monkeypatch):
    _, conn = _conn(monkeypatch, {_COL: ["vision_dense", "vision_late", "vision_global"]})
    request = _query(conn, multi=_multi(global_vector=None))
    assert conn.schema_reads == []
    (only,) = request["prefetch"]
    assert (only.using, only.query, only.limit, only.prefetch) == ("vision_dense", [0.5, 0.6], 11, None)
    assert only.filter is not None and not _mentions_global(request)


# Q2: global requested on a collection without the vector -> the 2-stage shape, nothing names the vector;
# two calls give one warning (only the warning is remembered).
def test_q2_a_collection_without_the_vector_gets_the_two_stage_shape_and_one_warning(monkeypatch, caplog):
    _, conn = _conn(monkeypatch, {_COL: ["vision_dense", "vision_late"]})
    control = _shape(_query(conn, multi=_multi(global_vector=None)))
    with caplog.at_level(logging.WARNING):
        first = _query(conn)
        second = _query(conn)
    assert _shape(first) == control and _shape(second) == control
    assert not _mentions_global(first)
    assert conn.schema_reads == [_COL, _COL], "the schema is read on every query"
    warnings = [r for r in caplog.records if "falls back to 2 stages" in r.getMessage()]
    assert len(warnings) == 1


def _has_vector(conditions):
    return [c.has_vector for c in conditions or [] if hasattr(c, "has_vector")]


# Q3: a collection with the vector -> the cascade (has_vector in must, inner global) and a plain prefetch
# (has_vector in must_not); both keep the base filter as a nested must entry; the base filter is not mutated.
def test_q3_a_collection_with_the_vector_splits_the_stage_one_prefetch_by_has_vector(monkeypatch):
    module, conn = _conn(monkeypatch, {_COL: ["vision_dense", "vision_late", "vision_global"]})
    base = conn._build_filter({"available_int": 1}, ["kb-1"], _COL)
    before = _shape(base)
    seen = []
    real_build = conn._build_filter
    monkeypatch.setattr(conn, "_build_filter", lambda *a: seen.append(real_build(*a)) or seen[-1])
    request = _query(conn)
    cascade, plain = request["prefetch"]
    query_filter = seen[0]
    assert _shape(query_filter) == before, "the base filter is not mutated"

    assert cascade.filter is None and cascade.limit == 11 and cascade.using == "vision_dense"
    inner = cascade.prefetch
    assert (inner.using, inner.query, inner.limit) == ("vision_global", [0.7, 0.8], 19)
    assert inner.filter.must[0] is query_filter and _has_vector(inner.filter.must) == ["vision_global"]
    assert not inner.filter.must_not

    assert (plain.using, plain.query, plain.limit, plain.prefetch) == ("vision_dense", [0.5, 0.6], 11, None)
    assert plain.filter.must == [query_filter] and _has_vector(plain.filter.must_not) == ["vision_global"]
    assert plain.filter is not query_filter and inner.filter is not query_filter


# Q3n: the same with no base filter (_build_filter can return None).
def test_q3n_without_a_base_filter_each_branch_has_only_its_has_vector_clause(monkeypatch):
    _, conn = _conn(monkeypatch, {_COL: ["vision_dense", "vision_late", "vision_global"]})
    monkeypatch.setattr(conn, "_build_filter", lambda *_a: None)
    cascade, plain = _query(conn)["prefetch"]
    assert _has_vector(cascade.prefetch.filter.must) == ["vision_global"] and len(cascade.prefetch.filter.must) == 1
    assert not plain.filter.must and _has_vector(plain.filter.must_not) == ["vision_global"]


# Q4: a multi-collection search gets each collection's own shape, in both orders.
@pytest.mark.parametrize("order", [("with", "without"), ("without", "with")])
def test_q4_each_collection_gets_its_own_shape(monkeypatch, order):
    names = {"with": "ragflow_t_a_vision", "without": "ragflow_t_b_vision"}
    _, conn = _conn(monkeypatch, {names["with"]: ["vision_dense", "vision_late", "vision_global"],
                                  names["without"]: ["vision_dense", "vision_late"]})
    shapes = {kind: _query(conn, name=names[kind]) for kind in order}
    assert len(shapes["with"]["prefetch"]) == 2 and _mentions_global(shapes["with"])
    assert len(shapes["without"]["prefetch"]) == 1 and not _mentions_global(shapes["without"])


# Q4r: a collection recreated under the same name with the vector is read fresh (no presence cache).
def test_q4r_a_recreated_collection_is_read_fresh(monkeypatch):
    schemas = {_COL: ["vision_dense", "vision_late"]}
    _, conn = _conn(monkeypatch, schemas)
    assert len(_query(conn)["prefetch"]) == 1
    schemas[_COL] = ["vision_dense", "vision_late", "vision_global"]
    assert len(_query(conn)["prefetch"]) == 2
    schemas[_COL] = ["vision_dense", "vision_late"]
    assert len(_query(conn)["prefetch"]) == 1


# Q5 and Q6: a sparse expression keeps its prefetch beside them; score threshold and rescore are unchanged.
def test_q5_q6_sparse_threshold_and_rescore_are_kept(monkeypatch):
    _, conn = _conn(monkeypatch, {_COL: ["vision_dense", "vision_late", "vision_global"]})
    sparse = MatchSparseExpr("sparse", _LOADER.SparseVector(indices=[3], values=[1.5]), "dot", topn=13)
    request = _query(conn, multi=_multi(score_threshold=0.42, rescore=True, oversampling=2.5), sparse=sparse)
    cascade, plain, visual_sparse = request["prefetch"]
    assert (visual_sparse.using, visual_sparse.limit) == ("sparse", 13)
    assert request["score_threshold"] == 0.42
    assert request["search_params"].quantization.rescore is True and request["search_params"].quantization.oversampling == 2.5


# Q7: a schema read error propagates (search then fails the vision branch, as for a Qdrant outage).
def test_q7_a_schema_read_error_propagates(monkeypatch):
    _, conn = _conn(monkeypatch, {_COL: RuntimeError("qdrant down")})
    with pytest.raises(RuntimeError, match="qdrant down"):
        _query(conn)
    assert conn.queries == []


# A dense expression is the stage-1 prefetch: the global vector is not used there today, so no schema read.
def test_a_dense_stage_one_reads_no_schema(monkeypatch):
    _, conn = _conn(monkeypatch, {_COL: RuntimeError("must not be read")})
    dense = MatchDenseExpr("vision_dense", [0.5, 0.6], "float", "cosine", 5, {})
    conn._query_points_multivector(_COL, _multi(), dense, None, {"available_int": 1}, ["kb-1"], False, 7)
    assert conn.schema_reads == []


# Q3m: on a real (in-memory) Qdrant, a mixed collection returns points with and without the global vector, and a
# point outside the base filter stays out. The lab server measurement is cell B4 of the design record.
def test_q3m_a_mixed_collection_returns_both_kinds_of_point():
    from qdrant_client import QdrantClient, models

    from rag.utils.qdrant_conn import QdrantConnection

    client = QdrantClient(":memory:")
    multi_cfg = models.MultiVectorConfig(comparator=models.MultiVectorComparator.MAX_SIM)
    client.create_collection(_COL, vectors_config={
        "vision_dense": models.VectorParams(size=2, distance=models.Distance.COSINE, multivector_config=multi_cfg),
        "vision_late": models.VectorParams(size=2, distance=models.Distance.COSINE, multivector_config=multi_cfg),
        "vision_global": models.VectorParams(size=2, distance=models.Distance.COSINE)})

    def point(pid, kb, with_global):
        vector = {"vision_dense": [[1.0, 0.1]], "vision_late": [[1.0, 0.2], [0.9, 0.1]]}
        if with_global:
            vector["vision_global"] = [1.0, 0.0]
        return models.PointStruct(id=pid, vector=vector, payload={"kb_id": kb, "available_int": 1, "id": str(pid)})

    client.upsert(_COL, points=[point(1, "kb-1", True), point(2, "kb-1", False), point(3, "kb-2", True),
                                point(4, "kb-2", False)], wait=True)
    conn = object.__new__(QdrantConnection)
    conn.client = client
    conn.logger = logging.getLogger("rc247")
    multi = MatchMultiVectorExpr("vision_late", [[1.0, 0.2]], "float", 10, prefetch_vector_name="vision_dense",
                                 prefetch_vector=[[1.0, 0.1]], prefetch_topn=10,
                                 extra_options={"global_vector": [1.0, 0.0], "global_prefetch_k": 10})
    result = conn._query_points_multivector(_COL, multi, None, None, {}, ["kb-1"], False, 10)
    assert sorted(p.id for p in result.points) == [1, 2]
