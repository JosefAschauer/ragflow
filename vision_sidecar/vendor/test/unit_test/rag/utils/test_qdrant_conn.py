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
import copy
import importlib.util
import math
import sys
import types
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest

from common.doc_store.doc_store_base import FusionExpr, MatchDenseExpr, MatchSparseExpr, MatchTextExpr, OrderByExpr, SparseVector


REPO_ROOT = Path(__file__).resolve().parents[4]
MODULE_PATH = REPO_ROOT / "rag" / "utils" / "qdrant_conn.py"


class _Distance:
    COSINE = "cosine"


class _VectorParams:
    def __init__(self, size, distance):
        self.size = size
        self.distance = distance


class _SparseIndexParams:
    def __init__(self, on_disk=None, full_scan_threshold=None, datatype=None):
        self.on_disk = on_disk
        self.full_scan_threshold = full_scan_threshold
        self.datatype = datatype


class _Modifier:
    IDF = "idf"


class _SparseVectorParams:
    def __init__(self, index=None, modifier=None):
        self.index = index
        self.modifier = modifier


class _SparseVector:
    def __init__(self, indices, values):
        self.indices = list(indices)
        self.values = list(values)


class _Range:
    def __init__(self, lt=None):
        self.lt = lt


class _MatchAny:
    def __init__(self, any):
        self.any = any


class _MatchValue:
    def __init__(self, value):
        self.value = value


class _FieldCondition:
    def __init__(self, key, match=None, range=None):
        self.key = key
        self.match = match
        self.range = range


class _Filter:
    def __init__(self, must=None, must_not=None, should=None):
        self.must = must or []
        self.must_not = must_not or []
        self.should = should or []


class _PayloadField:
    def __init__(self, key):
        self.key = key


class _HasVectorCondition:
    def __init__(self, has_vector):
        self.has_vector = has_vector


class _IsEmptyCondition:
    def __init__(self, is_empty):
        self.is_empty = is_empty


class _PointStruct:
    def __init__(self, id, vector, payload):
        self.id = id
        self.vector = vector
        self.payload = payload


class _PointIdsList:
    def __init__(self, points):
        self.points = list(points)


class _Prefetch:
    def __init__(self, query=None, using=None, filter=None, score_threshold=None, limit=None, **_kwargs):
        self.query = query
        self.using = using
        self.filter = filter
        self.score_threshold = score_threshold
        self.limit = limit
        self.prefetch = _kwargs.get("prefetch")


class _QuantizationSearchParams:
    def __init__(self, rescore=None, oversampling=None, **_kwargs):
        self.rescore = rescore
        self.oversampling = oversampling


class _SearchParams:
    def __init__(self, quantization=None, **_kwargs):
        self.quantization = quantization


class _ScalarType:
    INT8 = "int8"


class _ScalarQuantizationConfig:
    def __init__(self, type=None, always_ram=None, **_kwargs):
        self.type = type
        self.always_ram = always_ram


class _ScalarQuantization:
    def __init__(self, scalar=None, **_kwargs):
        self.scalar = scalar


class _BinaryQuantizationConfig:
    def __init__(self, always_ram=None, **_kwargs):
        self.always_ram = always_ram


class _BinaryQuantization:
    def __init__(self, binary=None, **_kwargs):
        self.binary = binary


class _Disabled:
    DISABLED = "Disabled"


class _VectorParamsDiff:
    def __init__(self, quantization_config=None, on_disk=None, **_kwargs):
        self.quantization_config = quantization_config
        self.on_disk = on_disk


class _Fusion:
    RRF = "rrf"


class _FusionQuery:
    def __init__(self, fusion):
        self.fusion = fusion


class _TextIndexType:
    TEXT = "text"


class _TokenizerType:
    PREFIX = "prefix"
    WHITESPACE = "whitespace"
    WORD = "word"
    MULTILINGUAL = "multilingual"


class _TextIndexParams:
    def __init__(self, type, tokenizer=None, lowercase=None, on_disk=None, **_kwargs):
        self.type = type
        self.tokenizer = tokenizer
        self.lowercase = lowercase
        self.on_disk = on_disk


class _PayloadSchemaType:
    KEYWORD = "keyword"
    INTEGER = "integer"
    BOOL = "bool"


class _FakeQdrantClient:
    def __init__(self, **kwargs):
        self.url = kwargs.get("url")
        self.collections = {}

    def get_collections(self):
        return SimpleNamespace(collections=[SimpleNamespace(name=name) for name in self.collections])

    def create_collection(self, collection_name, vectors_config, sparse_vectors_config=None, on_disk_payload=True):
        dense_cfg = vectors_config["dense"]
        self.collections[collection_name] = {
            "size": dense_cfg.size,
            "distance": dense_cfg.distance,
            "points": {},
            "sparse_vectors": copy.deepcopy(sparse_vectors_config or {}),
            "payload_indexes": {},
        }
        return True

    def update_collection(self, collection_name, sparse_vectors_config=None, **_kwargs):
        if sparse_vectors_config:
            self.collections[collection_name]["sparse_vectors"].update(copy.deepcopy(sparse_vectors_config))
        return True

    def create_payload_index(self, collection_name, field_name, field_schema=None, wait=True, timeout=None):
        self.collections[collection_name]["payload_indexes"][field_name] = field_schema
        self.last_index_timeout = timeout
        return True

    def delete_collection(self, collection_name):
        self.collections.pop(collection_name, None)
        return True

    def collection_exists(self, collection_name):
        return collection_name in self.collections

    def get_collection(self, collection_name):
        collection = self.collections[collection_name]
        vectors = {"dense": _VectorParams(collection["size"], collection["distance"])}
        sparse_vectors = copy.deepcopy(collection["sparse_vectors"])
        return SimpleNamespace(
            config=SimpleNamespace(params=SimpleNamespace(vectors=vectors, sparse_vectors=sparse_vectors)),
            payload_schema=copy.deepcopy(collection["payload_indexes"]),
        )

    def retrieve(self, collection_name, ids, with_payload=True, with_vectors=False):
        collection = self.collections[collection_name]
        result = []
        for point_id in ids:
            if point_id not in collection["points"]:
                continue
            stored = collection["points"][point_id]
            result.append(
                SimpleNamespace(
                    id=stored["id"],
                    payload=copy.deepcopy(stored["payload"]) if with_payload else None,
                    vector=self._select_vectors(stored["vector"], with_vectors),
                )
            )
        return result

    def upsert(self, collection_name, points, wait=False):
        collection = self.collections[collection_name]
        for point in points:
            self._validate_point_id(point.id)
            collection["points"][point.id] = {
                "id": point.id,
                "payload": copy.deepcopy(point.payload),
                "vector": copy.deepcopy(point.vector),
            }
        return True

    def overwrite_payload(self, collection_name, payload, points, wait=True):
        collection = self.collections[collection_name]
        for point_id in points:
            if point_id in collection["points"]:
                collection["points"][point_id]["payload"] = copy.deepcopy(payload)
        return True

    def delete(self, collection_name, points_selector, wait=True):
        collection = self.collections[collection_name]
        for point_id in points_selector:
            collection["points"].pop(point_id, None)
        return True

    def delete_vectors(self, collection_name, vectors, points, wait=True):
        assert wait is True
        collection = self.collections[collection_name]
        for point_id in points.points:
            stored = collection["points"].get(point_id)
            if stored is None:
                continue
            for vector_name in vectors:
                stored["vector"].pop(vector_name, None)
        return True

    def scroll(self, collection_name, scroll_filter=None, limit=256, with_payload=True, with_vectors=False, offset=None):
        collection = self.collections[collection_name]
        filtered = [
            point
            for point in collection["points"].values()
            if self._matches_filter(point["payload"], scroll_filter)
        ]
        start = int(offset or 0)
        end = start + limit
        batch = filtered[start:end]
        next_offset = end if end < len(filtered) else None
        points = [
            SimpleNamespace(
                id=stored["id"],
                payload=copy.deepcopy(stored["payload"]) if with_payload else None,
                vector=self._select_vectors(stored["vector"], with_vectors),
            )
            for stored in batch
        ]
        return points, next_offset

    def query_points(self, collection_name, query, prefetch=None, limit=10, with_payload=True, with_vectors=False, using=None, query_filter=None, score_threshold=None, **_kwargs):
        if isinstance(query, _SparseVector):
            return SimpleNamespace(
                points=self._sparse_search(
                    collection_name,
                    using,
                    query,
                    query_filter,
                    limit,
                    with_payload,
                    with_vectors,
                )
            )
        if isinstance(query, list):
            return SimpleNamespace(
                points=self._vector_search(
                    collection_name,
                    using,
                    query,
                    query_filter,
                    limit,
                    with_payload,
                    with_vectors,
                    score_threshold,
                )
            )
        assert query.fusion == _Fusion.RRF
        rankings = []
        for current in prefetch or []:
            if current.using == "dense":
                ranking = self._vector_search(
                    collection_name,
                    current.using,
                    current.query,
                    current.filter,
                    current.limit or limit,
                    with_payload,
                    with_vectors,
                    current.score_threshold,
                )
            else:
                ranking = self._sparse_search(
                    collection_name,
                    current.using,
                    current.query,
                    current.filter,
                    current.limit or limit,
                    with_payload,
                    with_vectors,
                )
            rankings.append(ranking)

        fused_scores = {}
        points_by_id = {}
        for ranking in rankings:
            for idx, point in enumerate(ranking):
                point_id = point.id
                fused_scores[point_id] = fused_scores.get(point_id, 0.0) + 1.0 / (60 + idx + 1)
                points_by_id[point_id] = point
        points = []
        for point_id, score in sorted(fused_scores.items(), key=lambda item: item[1], reverse=True)[:limit]:
            point = points_by_id[point_id]
            points.append(
                SimpleNamespace(
                    id=point.id,
                    payload=copy.deepcopy(point.payload) if with_payload else None,
                    vector=self._select_vectors(point.vector, with_vectors),
                    score=score,
                )
            )
        return SimpleNamespace(points=points)

    def _vector_search(self, collection_name, vector_name, query, query_filter, limit, with_payload, with_vectors, score_threshold=None):
        collection = self.collections[collection_name]
        result = []
        for stored in collection["points"].values():
            if not self._matches_filter(stored["payload"], query_filter):
                continue
            vector = stored["vector"].get(vector_name)
            if vector_name == "dense":
                score = self._cosine_similarity(query, vector)
            else:
                score = self._sparse_similarity(query, vector)
            if score_threshold is not None and score < score_threshold:
                continue
            result.append(
                SimpleNamespace(
                    id=stored["id"],
                    payload=copy.deepcopy(stored["payload"]) if with_payload else None,
                    vector=self._select_vectors(stored["vector"], with_vectors),
                    score=score,
                )
            )
        result.sort(key=lambda point: point.score, reverse=True)
        return result[:limit]

    def _sparse_search(self, collection_name, vector_name, query, query_filter, limit, with_payload, with_vectors):
        points = self._vector_search(collection_name, vector_name, query, query_filter, limit, with_payload, with_vectors)
        return [point for point in points if point.score > 0][:limit]

    @staticmethod
    def _select_vectors(vectors, with_vectors):
        if with_vectors is False:
            return None
        if with_vectors is True or with_vectors is None:
            return copy.deepcopy(vectors)
        if isinstance(with_vectors, list):
            return {name: copy.deepcopy(vectors[name]) for name in with_vectors if name in vectors}
        return None

    @staticmethod
    def _matches_condition(payload, condition):
        if isinstance(condition, _Filter):
            # A nested filter, as Qdrant evaluates it: every must, no must_not, one should when any are given.
            match = _FakeQdrantClient._matches_condition
            return (all(match(payload, c) for c in condition.must)
                    and not any(match(payload, c) for c in condition.must_not)
                    and (not condition.should or any(match(payload, c) for c in condition.should)))
        if isinstance(condition, _IsEmptyCondition):
            return payload.get(condition.is_empty.key) in (None, [])
        field_value = payload.get(condition.key)
        if condition.match is not None:
            if hasattr(condition.match, "any"):
                if isinstance(field_value, list):
                    return any(item in condition.match.any for item in field_value)
                return field_value in condition.match.any
            if isinstance(field_value, list):
                return condition.match.value in field_value
            return field_value == condition.match.value
        if condition.range is not None:
            value = field_value if field_value is not None else 0
            return value < condition.range.lt
        return True

    def _matches_filter(self, payload, query_filter):
        if query_filter is None:
            return True
        for condition in query_filter.must:
            if not self._matches_condition(payload, condition):
                return False
        for condition in query_filter.must_not:
            if self._matches_condition(payload, condition):
                return False
        return True

    @staticmethod
    def _cosine_similarity(left, right):
        numerator = sum(float(a) * float(b) for a, b in zip(left, right))
        left_norm = math.sqrt(sum(float(a) * float(a) for a in left))
        right_norm = math.sqrt(sum(float(b) * float(b) for b in right))
        if left_norm == 0 or right_norm == 0:
            return 0.0
        return numerator / (left_norm * right_norm)

    @staticmethod
    def _sparse_similarity(left, right):
        left_map = {int(i): float(v) for i, v in zip(left.indices, left.values)}
        right_indices = getattr(right, "indices", []) or []
        right_values = getattr(right, "values", []) or []
        score = 0.0
        for idx, value in zip(right_indices, right_values):
            score += left_map.get(int(idx), 0.0) * float(value)
        return score

    @staticmethod
    def _validate_point_id(point_id):
        if isinstance(point_id, int) and point_id >= 0:
            return
        if isinstance(point_id, str):
            UUID(point_id)
            return
        raise ValueError(
            f"{point_id} is not a valid point ID, valid values are either an unsigned integer or a UUID"
        )


def _load_qdrant_module(monkeypatch):
    import common

    fake_settings = types.ModuleType("common.settings")
    fake_settings.QDRANT = {
        "host": "qdrant",
        "http_port": 6333,
        "grpc_port": 6334,
        "https": False,
        "prefer_grpc": False,
        "timeout": 10,
        "text_index_tokenizer": "multilingual",
    }
    monkeypatch.setitem(sys.modules, "common.settings", fake_settings)
    monkeypatch.setattr(common, "settings", fake_settings, raising=False)

    rag_pkg = types.ModuleType("rag")
    rag_pkg.__path__ = []
    utils_pkg = types.ModuleType("rag.utils")
    utils_pkg.__path__ = []
    sparse_mod = types.ModuleType("rag.utils.sparse_vector")
    sparse_mod.DENSE_VECTOR_NAME = "dense"
    sparse_mod.MULTIVECTOR_PLACEHOLDER_NAME = "colpali"
    sparse_mod.SPARSE_VECTOR_FIELD = "q_sparse_vec"
    sparse_mod.SPARSE_VECTOR_NAME = "sparse"
    text_lexical_mod = types.ModuleType("rag.utils.text_lexical")
    text_lexical_mod.TEXT_LEXICAL_VECTOR_NAME = "text_lexical"
    text_lexical_mod.TEXT_LEXICAL_GENERATION_FIELD = "text_lexical_generation_kwd"
    text_lexical_mod.TEXT_LEXICAL_GENERATION = "test-v2"
    text_lexical_mod.TEXT_LEXICAL_SOURCE_FIELD_NAMES = frozenset(
        {"content_ltks", "content_sm_ltks", "title_tks", "title_sm_tks", "important_kwd", "important_tks", "question_tks"}
    )
    def _fake_text_lexical(payload):
        terms = []
        for field in text_lexical_mod.TEXT_LEXICAL_SOURCE_FIELD_NAMES:
            value = payload.get(field)
            values = value if isinstance(value, list) else [value]
            for item in values:
                terms.extend(str(item).lower().split() if item else [])
        indices = sorted({abs(hash(term)) % 1000 for term in terms})
        return SparseVector(indices=indices, values=[1.0] * len(indices))

    text_lexical_mod.build_text_lexical_vector = _fake_text_lexical
    class _Migrator:
        def __init__(self, _client, _collection):
            pass
        def begin_empty_collection_creation(self):
            return {"phase": "creating"}
        def has_resumable_empty_collection_creation(self):
            return False
        def ensure_schema(self):
            return None
        def initialize_empty_collection(self):
            return {"phase": "complete"}
        def begin_collection_deletion(self):
            return {"phase": "deleting", "intent": "delete_collection"}
        def clear_state_after_collection_delete(self):
            return None
    migration_mod = types.ModuleType("rag.utils.text_lexical_migration")
    migration_mod.TextLexicalMigrator = _Migrator
    migration_mod.is_text_lexical_maintenance_fenced = lambda _collection: False
    migration_mod.is_text_lexical_runtime_ready = lambda _client, _collection: True
    sparse_mod.dense_vector_field_name = lambda size: f"q_{int(size)}_vec"
    nlp_mod = types.ModuleType("rag.nlp")
    nlp_mod.is_english = lambda _tokens: True
    nlp_mod.rag_tokenizer = SimpleNamespace(
        tokenize=lambda text: " ".join(str(text).lower().split()),
        fine_grained_tokenize=lambda text: " ".join(str(text).lower().split()),
    )
    vision_rag_mod = types.ModuleType("rag.utils.vision_rag")
    vision_rag_mod.VISION_COLLECTION_SUFFIX = "_vision"
    vision_rag_mod.VISION_DENSE_VECTOR_FIELD = "vision_dense_vec"
    vision_rag_mod.VISION_DENSE_VECTOR_NAME = "vision_dense"
    vision_rag_mod.VISION_LATE_VECTOR_FIELD = "vision_late_vec"
    vision_rag_mod.VISION_LATE_VECTOR_NAME = "vision_late"
    vision_rag_mod.VISION_GLOBAL_VECTOR_FIELD = "vision_global_vec"
    vision_rag_mod.VISION_GLOBAL_VECTOR_NAME = "vision_global"
    monkeypatch.setitem(sys.modules, "rag", rag_pkg)
    monkeypatch.setitem(sys.modules, "rag.utils", utils_pkg)
    monkeypatch.setitem(sys.modules, "rag.utils.sparse_vector", sparse_mod)
    monkeypatch.setitem(sys.modules, "rag.utils.text_lexical", text_lexical_mod)
    monkeypatch.setitem(sys.modules, "rag.utils.text_lexical_migration", migration_mod)
    monkeypatch.setitem(sys.modules, "rag.utils.vision_rag", vision_rag_mod)
    # Invariant 228: the closed set of vector-less rows is import-light, so the real module is loaded from its file.
    vectorless_spec = importlib.util.spec_from_file_location(
        "rag.utils.vectorless_rows", REPO_ROOT / "rag" / "utils" / "vectorless_rows.py"
    )
    vectorless_mod = importlib.util.module_from_spec(vectorless_spec)
    vectorless_spec.loader.exec_module(vectorless_mod)
    monkeypatch.setitem(sys.modules, "rag.utils.vectorless_rows", vectorless_mod)
    monkeypatch.setitem(sys.modules, "rag.nlp", nlp_mod)

    fake_models = SimpleNamespace(
        Distance=_Distance,
        VectorParams=_VectorParams,
        SparseVectorParams=_SparseVectorParams,
        SparseIndexParams=_SparseIndexParams,
        Modifier=_Modifier,
        SparseVector=_SparseVector,
        Range=_Range,
        MatchAny=_MatchAny,
        MatchValue=_MatchValue,
        FieldCondition=_FieldCondition,
        Filter=_Filter,
        PayloadField=_PayloadField,
        HasVectorCondition=_HasVectorCondition,
        IsEmptyCondition=_IsEmptyCondition,
        PointStruct=_PointStruct,
        PointIdsList=_PointIdsList,
        Prefetch=_Prefetch,
        SearchParams=_SearchParams,
        QuantizationSearchParams=_QuantizationSearchParams,
        ScalarType=_ScalarType,
        ScalarQuantizationConfig=_ScalarQuantizationConfig,
        ScalarQuantization=_ScalarQuantization,
        BinaryQuantizationConfig=_BinaryQuantizationConfig,
        BinaryQuantization=_BinaryQuantization,
        Disabled=_Disabled,
        VectorParamsDiff=_VectorParamsDiff,
        FusionQuery=_FusionQuery,
        Fusion=_Fusion,
        TextIndexParams=_TextIndexParams,
        TextIndexType=_TextIndexType,
        TokenizerType=_TokenizerType,
        PayloadSchemaType=_PayloadSchemaType,
    )
    fake_qdrant_client = types.ModuleType("qdrant_client")
    fake_qdrant_client.QdrantClient = _FakeQdrantClient
    fake_qdrant_client.models = fake_models
    monkeypatch.setitem(sys.modules, "qdrant_client", fake_qdrant_client)

    module_name = "test_qdrant_conn_under_test"
    spec = importlib.util.spec_from_file_location(module_name, MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    # Registered through monkeypatch so teardown restores sys.modules (sol, invariant 315 diff review).
    monkeypatch.setitem(sys.modules, module_name, module)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _make_doc(point_id, vector, sparse=None, **payload):
    doc = {
        "id": point_id,
        f"q_{len(vector)}_vec": vector,
        **payload,
    }
    if sparse is not None:
        doc["q_sparse_vec"] = sparse
    return doc


def _vector_snapshot(vector):
    return {
        name: {
            "indices": list(value.indices),
            "values": list(value.values),
        }
        if hasattr(value, "indices")
        else copy.deepcopy(value)
        for name, value in vector.items()
    }


@pytest.mark.p2
def test_collection_crud_and_health(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()

    assert conn.db_type() == "qdrant"
    assert conn.health()["status"] == "green"
    assert conn.create_idx("ragflow_tenant", "kb-1", 3) is True
    assert conn.index_exist("ragflow_tenant", "kb-1") is True
    assert conn.client.collections["ragflow_tenant"]["sparse_vectors"]["sparse"].modifier == _Modifier.IDF
    assert conn.client.collections["ragflow_tenant"]["sparse_vectors"]["text_lexical"].modifier == _Modifier.IDF
    assert "content_with_weight" in conn.client.collections["ragflow_tenant"]["payload_indexes"]
    assert conn.client.collections["ragflow_tenant"]["payload_indexes"]["text_lexical_generation_kwd"] == "keyword"
    assert conn.create_doc_meta_idx("ragflow_doc_meta_tenant") is True
    assert conn.index_exist("ragflow_doc_meta_tenant", "") is True

    conn.delete_idx("ragflow_tenant", "")
    assert conn.index_exist("ragflow_tenant", "") is False


@pytest.mark.p2
def test_insert_get_update_and_delete_document(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)

    errors = conn.insert(
        [
            _make_doc(
                "doc-1",
                [1.0, 0.0, 0.0],
                sparse={"indices": [1, 3], "values": [1.0, 0.5]},
                title_tks="alpha",
                content_ltks="alpha content",
                available_int=1,
                tag_kwd=["one", "two"],
            )
        ],
        "ragflow_tenant",
        "kb-1",
    )
    assert errors == []

    stored = conn.get("doc-1", "ragflow_tenant", ["kb-1"])
    assert stored["id"] == "doc-1"
    assert stored["kb_id"] == "kb-1"
    assert stored["q_3_vec"] == [1.0, 0.0, 0.0]

    assert conn.update({"id": "doc-1"}, {"title_tks": "beta", "remove": {"tag_kwd": "one"}}, "ragflow_tenant", "kb-1") is True
    updated = conn.get("doc-1", "ragflow_tenant", ["kb-1"])
    assert updated["title_tks"] == "beta"
    assert updated["tag_kwd"] == ["two"]

    assert conn.delete({"id": "doc-1"}, "ragflow_tenant", "kb-1") == 1
    assert conn.get("doc-1", "ragflow_tenant", ["kb-1"]) is None


def test_aftermath_insert_that_succeeds_on_retry_reports_no_error(monkeypatch):
    """Invariant 303: a write stored on a later attempt answers ``[]``, not the earlier attempt's error."""
    module = _load_qdrant_module(monkeypatch)
    monkeypatch.setattr(module.time, "sleep", lambda *_args: None)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    real_upsert = conn.client.upsert
    attempts = []

    def flaky_upsert(**kwargs):
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("transient upsert failure")
        return real_upsert(**kwargs)

    monkeypatch.setattr(conn.client, "upsert", flaky_upsert)
    assert conn.insert([_make_doc("doc-1", [1.0, 0.0, 0.0])], "ragflow_tenant", "kb-1") == []
    assert len(attempts) == 2
    assert conn.get("doc-1", "ragflow_tenant", ["kb-1"])["id"] == "doc-1"


def test_aftermath_insert_that_fails_every_attempt_reports_the_error(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    monkeypatch.setattr(module.time, "sleep", lambda *_args: None)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    monkeypatch.setattr(conn.client, "upsert", lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("upsert down")))
    errors = conn.insert([_make_doc("doc-1", [1.0, 0.0, 0.0])], "ragflow_tenant", "kb-1")
    assert errors and "upsert down" in errors[0]


def test_delete_propagates_transport_failure(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    assert conn.insert([_make_doc("doc-1", [1.0, 0.0, 0.0])], "ragflow_tenant", "kb-1") == []
    monkeypatch.setattr(
        conn.client,
        "delete",
        lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("transport failed")),
    )

    with pytest.raises(RuntimeError, match="transport failed"):
        conn.delete({"id": "doc-1"}, "ragflow_tenant", "kb-1")


def test_delete_verifies_matching_points_are_gone(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    assert conn.insert([_make_doc("doc-1", [1.0, 0.0, 0.0])], "ragflow_tenant", "kb-1") == []
    monkeypatch.setattr(conn.client, "delete", lambda **_kwargs: None)

    with pytest.raises(RuntimeError, match="delete verification failed"):
        conn.delete({"id": "doc-1"}, "ragflow_tenant", "kb-1")


@pytest.mark.p2
def test_insert_accepts_task_executor_refresh_contract(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    waits = []
    original_upsert = conn.client.upsert

    def record_upsert(*args, **kwargs):
        waits.append(kwargs.get("wait"))
        return original_upsert(*args, **kwargs)

    monkeypatch.setattr(conn.client, "upsert", record_upsert)

    assert conn.insert([_make_doc("doc-1", [1.0, 0.0, 0.0])], "ragflow_tenant", "kb-1", False) == []
    assert conn.insert([_make_doc("doc-2", [0.0, 1.0, 0.0])], "ragflow_tenant", "kb-1") == []
    assert waits == [True, True]


@pytest.mark.p2
def test_doc_id_lifecycle_cleanup_removes_entire_points_including_text_lexical(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    conn.insert(
        [
            _make_doc("chunk-1", [1.0, 0.0, 0.0], doc_id="doc-1", content_ltks="alpha"),
            _make_doc("chunk-2", [0.0, 1.0, 0.0], doc_id="doc-1", content_ltks="beta"),
            _make_doc("chunk-3", [0.0, 0.0, 1.0], doc_id="doc-2", content_ltks="gamma"),
        ],
        "ragflow_tenant",
        "kb-1",
    )
    points = conn.client.collections["ragflow_tenant"]["points"]
    assert all("text_lexical" in stored["vector"] for stored in points.values())

    assert conn.delete({"doc_id": "doc-1"}, "ragflow_tenant", "kb-1") == 2

    remaining = list(conn.client.collections["ragflow_tenant"]["points"].values())
    assert [stored["payload"]["id"] for stored in remaining] == ["chunk-3"]
    assert "text_lexical" in remaining[0]["vector"]


@pytest.mark.p2
def test_list_payload_filters_support_update_and_delete(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)

    errors = conn.insert(
        [
            _make_doc(
                "doc-1",
                [1.0, 0.0, 0.0],
                title_tks="alpha",
                content_ltks="alpha content",
                tag_kwd=["chunk-1", "chunk-2"],
                available_int=1,
            )
        ],
        "ragflow_tenant",
        "kb-1",
    )
    assert errors == []

    assert conn.update({"tag_kwd": ["chunk-2"]}, {"available_int": 0}, "ragflow_tenant", "kb-1") is True
    updated = conn.get("doc-1", "ragflow_tenant", ["kb-1"])
    assert updated["available_int"] == 0

    assert conn.delete({"tag_kwd": ["chunk-1"]}, "ragflow_tenant", "kb-1") == 1
    assert conn.get("doc-1", "ragflow_tenant", ["kb-1"]) is None


@pytest.mark.p2
def test_missing_available_flag_is_treated_as_available(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)

    errors = conn.insert(
        [
            _make_doc(
                "doc-1",
                [1.0, 0.0, 0.0],
                title_tks="alpha",
                content_ltks="alpha content",
            )
        ],
        "ragflow_tenant",
        "kb-1",
    )
    assert errors == []

    stored = conn.get("doc-1", "ragflow_tenant", ["kb-1"])
    assert stored["available_int"] == 1

    result = conn.search(
        select_fields=["title_tks", "available_int"],
        highlight_fields=[],
        condition={"available_int": 1},
        match_expressions=[],
        order_by=OrderByExpr(),
        offset=0,
        limit=10,
        index_names="ragflow_tenant",
        knowledgebase_ids=["kb-1"],
    )

    assert conn.get_doc_ids(result) == ["doc-1"]
    fields = conn.get_fields(result, ["available_int"])
    assert fields["doc-1"]["available_int"] == 1


@pytest.mark.p2
def test_string_ids_are_mapped_to_qdrant_uuids(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)

    raw_id = "8d6b7a4e2b9d9780"
    errors = conn.insert([_make_doc(raw_id, [1.0, 0.0, 0.0], title_tks="alpha")], "ragflow_tenant", "kb-1")

    assert errors == []
    stored_points = conn.client.collections["ragflow_tenant"]["points"]
    assert list(stored_points) != [raw_id]
    stored_point_id = next(iter(stored_points))
    UUID(str(stored_point_id))
    assert stored_points[stored_point_id]["payload"]["id"] == raw_id
    assert conn.get(raw_id, "ragflow_tenant", ["kb-1"])["id"] == raw_id


@pytest.mark.p2
def test_retrieve_vision_vectors_uses_payload_ids(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()

    raw_id = "vision-page-1"
    stored_point_id = module.QdrantConnection._to_qdrant_point_id(raw_id)
    conn.client.collections["ragflow_tenant_vision"] = {
        "size": 2,
        "distance": "cosine",
        "points": {
            stored_point_id: {
                "id": stored_point_id,
                "payload": {"id": raw_id},
                "vector": {"vision_late": [[1.0, 0.0], [0.0, 1.0]]},
            }
        },
        "sparse_vectors": {},
        "payload_indexes": {},
    }

    vectors = conn.retrieve_vision_vectors([raw_id], "ragflow_tenant_vision")

    assert list(vectors) == [raw_id]
    assert vectors[raw_id]["vision_late"] == [[1.0, 0.0], [0.0, 1.0]]


@pytest.mark.p2
def test_highlight_falls_back_to_raw_chunk_text(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()

    result = {
        "hits": {
            "hits": [
                {
                    "_id": "doc-1",
                    "_source": {
                        "content_with_weight": "Placidus conforms to our zeitgeist, which is characterized by relativity and perspectivism.",
                    },
                    "highlight": {
                        "content_ltks": [
                            "placidus conform to our zeitgeist which is character by relativ and perspectivu"
                        ]
                    },
                }
            ]
        }
    }

    highlight = conn.get_highlight(result, ["relativ"], "content_with_weight")

    assert "relativity" in highlight["doc-1"].lower()
    assert "perspectivism" in highlight["doc-1"].lower()
    assert "perspectivu" not in highlight["doc-1"].lower()


@pytest.mark.p2
def test_dense_retrieval_returns_ranked_hits(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    conn.insert(
        [
            _make_doc("doc-1", [1.0, 0.0, 0.0], title_tks="alpha"),
            _make_doc("doc-2", [0.0, 1.0, 0.0], title_tks="beta"),
        ],
        "ragflow_tenant",
        "kb-1",
    )

    result = conn.search(
        select_fields=["title_tks", "q_3_vec"],
        highlight_fields=[],
        condition={},
        match_expressions=[
            MatchDenseExpr("q_3_vec", [1.0, 0.0, 0.0], "float", "cosine", topn=2, extra_options={}),
        ],
        order_by=OrderByExpr(),
        offset=0,
        limit=2,
        index_names="ragflow_tenant",
        knowledgebase_ids=["kb-1"],
    )

    assert conn.get_total(result) == 2
    assert conn.get_doc_ids(result) == ["doc-1", "doc-2"]
    fields = conn.get_fields(result, ["title_tks", "q_3_vec"])
    assert fields["doc-1"]["title_tks"] == "alpha"
    assert fields["doc-1"]["q_3_vec"] == [1.0, 0.0, 0.0]


@pytest.mark.p2
def test_delete_sparse_vectors_by_kb_uses_current_qdrant_contract(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    conn.insert(
        [_make_doc("doc-1", [1.0, 0.0, 0.0], sparse={"indices": [7], "values": [2.0]})],
        "ragflow_tenant",
        "kb-1",
    )

    assert conn.delete_sparse_vectors_by_kb("ragflow_tenant", "kb-1") == 1
    point = next(iter(conn.client.collections["ragflow_tenant"]["points"].values()))
    assert "sparse" not in point["vector"]
    assert "dense" in point["vector"]
    assert "text_lexical" in point["vector"]


@pytest.mark.p2
def test_delete_sparse_vectors_by_kb_batches_transport_requests(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    conn.insert(
        [
            _make_doc(f"doc-{i}", [1.0, 0.0, 0.0], sparse={"indices": [7], "values": [2.0]})
            for i in range(501)
        ],
        "ragflow_tenant",
        "kb-1",
    )
    original_delete_vectors = conn.client.delete_vectors
    request_sizes = []

    def capture_delete_vectors(*args, **kwargs):
        request_sizes.append(len(kwargs["points"].points))
        return original_delete_vectors(*args, **kwargs)

    monkeypatch.setattr(conn.client, "delete_vectors", capture_delete_vectors)

    assert conn.delete_sparse_vectors_by_kb("ragflow_tenant", "kb-1") == 501
    assert request_sizes == [500, 1]


@pytest.mark.p2
def test_delete_batches_transport_requests_and_verifies_completion(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    docs = [_make_doc(f"doc-{i}", [1.0, 0.0, 0.0]) for i in range(module.DEFAULT_SCROLL_BATCH_SIZE + 1)]
    conn.insert(docs, "ragflow_tenant", "kb-1")
    original_delete = conn.client.delete
    request_sizes = []

    def capture_delete(*args, **kwargs):
        request_sizes.append(len(kwargs["points_selector"]))
        return original_delete(*args, **kwargs)

    monkeypatch.setattr(conn.client, "delete", capture_delete)

    assert conn.delete({"kb_id": "kb-1"}, "ragflow_tenant", "") == len(docs)
    assert request_sizes == [module.DEFAULT_SCROLL_BATCH_SIZE, 1]


@pytest.mark.p2
def test_hybrid_retrieval_uses_rrf(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    conn.insert(
        [
            _make_doc("doc-1", [1.0, 0.0, 0.0], title_tks="dense-first", sparse={"indices": [], "values": []}),
            _make_doc("doc-2", [0.8, 0.2, 0.0], title_tks="hybrid-first", sparse={"indices": [7], "values": [2.0]}),
            _make_doc("doc-3", [0.0, 1.0, 0.0], title_tks="other", sparse={"indices": [99], "values": [1.0]}),
        ],
        "ragflow_tenant",
        "kb-1",
    )

    result = conn.search(
        select_fields=["title_tks", "q_3_vec"],
        highlight_fields=[],
        condition={},
        match_expressions=[
            MatchDenseExpr("q_3_vec", [1.0, 0.0, 0.0], "float", "cosine", topn=3, extra_options={}),
            MatchSparseExpr("sparse", SparseVector(indices=[7], values=[1.0]), "dot", topn=3),
            FusionExpr("rrf", 3),
        ],
        order_by=OrderByExpr(),
        offset=0,
        limit=3,
        index_names="ragflow_tenant",
        knowledgebase_ids=["kb-1"],
    )

    assert conn.get_doc_ids(result)[:2] == ["doc-2", "doc-1"]


@pytest.mark.p2
def test_keyword_retrieval_uses_native_text_lexical_vector_without_scroll(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    conn.insert([_make_doc("doc-1", [1.0, 0.0, 0.0], content_ltks="alpha")], "ragflow_tenant", "kb-1")

    def _unexpected_scroll(*_args, **_kwargs):
        raise AssertionError("keyword retrieval must not scroll all points")

    monkeypatch.setattr(conn, "_scroll_points", _unexpected_scroll)
    monkeypatch.setattr(conn, "_ensure_sparse_schema", lambda *_args: pytest.fail("lexical reads must not mutate model-sparse schema"))
    result = conn.search(
        select_fields=["content_ltks"],
        highlight_fields=[],
        condition={},
        match_expressions=[
            MatchSparseExpr("text_lexical", SparseVector(indices=[abs(hash("alpha")) % 1000], values=[1.0]), "dot", topn=10),
        ],
        order_by=OrderByExpr(),
        offset=0,
        limit=10,
        index_names="ragflow_tenant",
        knowledgebase_ids=["kb-1"],
    )

    assert conn.get_doc_ids(result) == ["doc-1"]
    assert result["hits"]["total"] == {"value": 1, "relation": "gte", "scope": "candidate_window"}


@pytest.mark.p2
def test_dense_plus_text_lexical_read_does_not_mutate_model_sparse_schema(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    conn.insert([_make_doc("doc-1", [1.0, 0.0, 0.0], content_ltks="alpha")], "ragflow_tenant", "kb-1")

    monkeypatch.setattr(conn, "_ensure_sparse_schema", lambda *_args: pytest.fail("lexical reads must not mutate model-sparse schema"))
    monkeypatch.setattr(conn, "_ensure_text_indexes", lambda *_args: pytest.fail("lexical reads must not mutate payload schema"))
    result = conn.search(
        select_fields=["content_ltks"],
        highlight_fields=[],
        condition={},
        match_expressions=[
            MatchDenseExpr("q_3_vec", [1.0, 0.0, 0.0], "float", "cosine", topn=10, extra_options={}),
            MatchSparseExpr("text_lexical", SparseVector(indices=[abs(hash("alpha")) % 1000], values=[1.0]), "dot", topn=10),
            FusionExpr("rrf", 10),
        ],
        order_by=OrderByExpr(),
        offset=0,
        limit=10,
        index_names="ragflow_tenant",
        knowledgebase_ids=["kb-1"],
    )

    assert conn.get_doc_ids(result) == ["doc-1"]


def test_structured_symbol_aliases_participate_in_qdrant_highlighting(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    expr = MatchTextExpr(["content_ltks"], "jupiter", 10, {"original_query": "Jupiter"})
    expr.symbol_alias_groups = [["Jupiter", "木星"]]

    original, terms = module.QdrantConnection._query_terms(expr)
    highlighted = module.QdrantConnection._highlight_hit({"content_ltks": "木星 rules this passage"}, ["content_ltks"], terms)

    assert original == "Jupiter"
    assert terms.count("jupiter") == 1
    assert "木星" in terms
    assert "<em>木星</em>" in highlighted["content_ltks"][0]


@pytest.mark.p2
def test_keyword_preflights_every_collection_before_issuing_any_query(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    for name in ("ragflow_one", "ragflow_two"):
        conn.create_idx(name, "kb-1", 3)

    checked = []

    def _ready(name):
        checked.append(name)
        if name == "ragflow_two":
            raise RuntimeError("unmarked legacy point")

    monkeypatch.setattr(conn, "_assert_text_lexical_ready", _ready)
    monkeypatch.setattr(conn, "_query_points_sparse", lambda *_args, **_kwargs: pytest.fail("query ran before all preflights"))

    with pytest.raises(RuntimeError, match="unmarked"):
        conn.search(
            select_fields=["content_ltks"],
            highlight_fields=[],
            condition={},
            match_expressions=[MatchSparseExpr("text_lexical", SparseVector(indices=[1], values=[1.0]), "dot", topn=10)],
            order_by=OrderByExpr(),
            offset=0,
            limit=10,
            index_names=["ragflow_one", "ragflow_two"],
            knowledgebase_ids=["kb-1"],
        )

    assert checked == ["ragflow_one", "ragflow_two"]


@pytest.mark.p2
def test_keyword_multi_collection_search_fails_when_any_collection_is_missing(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_one", "kb-1", 3)
    monkeypatch.setattr(conn, "_query_points_sparse", lambda *_args, **_kwargs: pytest.fail("partial query must not run"))

    with pytest.raises(RuntimeError, match="missing.*ragflow_missing"):
        conn.search(
            select_fields=["content_ltks"],
            highlight_fields=[],
            condition={},
            match_expressions=[MatchSparseExpr("text_lexical", SparseVector(indices=[1], values=[1.0]), "dot", topn=10)],
            order_by=OrderByExpr(),
            offset=0,
            limit=10,
            index_names=["ragflow_one", "ragflow_missing"],
            knowledgebase_ids=["kb-1"],
        )


@pytest.mark.p2
def test_create_idx_does_not_mutate_existing_legacy_collection(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.client.collections["ragflow_legacy"] = {
        "size": 3,
        "distance": "cosine",
        "points": {},
        "sparse_vectors": {"sparse": _SparseVectorParams()},
        "payload_indexes": {},
    }
    monkeypatch.setattr(conn.client, "update_collection", lambda **_kwargs: pytest.fail("legacy schema mutated"))
    monkeypatch.setattr(conn.client, "create_payload_index", lambda **_kwargs: pytest.fail("legacy payload index mutated"))

    with pytest.raises(RuntimeError, match="migration is required"):
        conn.create_idx("ragflow_legacy", "kb-1", 3)

    assert set(conn.client.collections["ragflow_legacy"]["sparse_vectors"]) == {"sparse"}


@pytest.mark.p2
def test_create_idx_records_intent_before_collection_creation(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    migration_module = sys.modules["rag.utils.text_lexical_migration"]

    class _FailingIntentMigrator:
        def __init__(self, _client, _collection):
            pass

        def begin_empty_collection_creation(self):
            raise RuntimeError("first durable state write failed")

    monkeypatch.setattr(migration_module, "TextLexicalMigrator", _FailingIntentMigrator)

    with pytest.raises(RuntimeError, match="durable state write"):
        conn.create_idx("ragflow_new", "kb-1", 3)

    assert "ragflow_new" not in conn.client.collections


@pytest.mark.p2
def test_create_idx_repairs_only_durable_partial_creation_after_marker_failure(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    migration_module = sys.modules["rag.utils.text_lexical_migration"]
    state = {"phase": None}

    class _CreationMigrator:
        def __init__(self, _client, _collection):
            pass

        def begin_empty_collection_creation(self):
            state["phase"] = "creating"

        def has_resumable_empty_collection_creation(self):
            return state["phase"] in {"creating", "failed"}

        def ensure_schema(self):
            conn._ensure_text_lexical_marker_index("ragflow_partial")

        def initialize_empty_collection(self):
            state["phase"] = "complete"

    monkeypatch.setattr(migration_module, "TextLexicalMigrator", _CreationMigrator)
    original_create_payload_index = conn.client.create_payload_index
    fail_marker = {"enabled": True}

    def _create_payload_index(**kwargs):
        if fail_marker["enabled"] and kwargs["field_name"] == "text_lexical_generation_kwd":
            state["phase"] = "failed"
            raise RuntimeError("marker index failed")
        return original_create_payload_index(**kwargs)

    monkeypatch.setattr(conn.client, "create_payload_index", _create_payload_index)
    monkeypatch.setattr(module.time, "sleep", lambda *_args: None)

    with pytest.raises(RuntimeError, match="marker index failed"):
        conn.create_idx("ragflow_partial", "kb-1", 3)
    assert "ragflow_partial" in conn.client.collections
    assert state["phase"] == "failed"

    fail_marker["enabled"] = False
    assert conn.create_idx("ragflow_partial", "kb-1", 3) is True
    assert state["phase"] == "complete"


@pytest.mark.p2
def test_delete_idx_clears_matching_state_only_after_successful_collection_delete(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    migration_module = sys.modules["rag.utils.text_lexical_migration"]
    default_migrator = migration_module.TextLexicalMigrator
    cleared = []

    class _CleanupMigrator:
        def __init__(self, _client, collection):
            self.collection = collection

        def begin_collection_deletion(self):
            return {"phase": "deleting", "intent": "delete_collection"}

        def clear_state_after_collection_delete(self):
            cleared.append(self.collection)

    monkeypatch.setattr(migration_module, "TextLexicalMigrator", _CleanupMigrator)

    assert conn.delete_idx("ragflow_tenant", "") is True
    assert cleared == ["ragflow_tenant"]
    assert not conn.index_exist("ragflow_tenant", "")
    monkeypatch.setattr(migration_module, "TextLexicalMigrator", default_migrator)
    assert conn.create_idx("ragflow_tenant", "kb-1", 3) is True


@pytest.mark.p2
def test_delete_idx_failure_does_not_clear_durable_state(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    migration_module = sys.modules["rag.utils.text_lexical_migration"]
    cleared = []

    class _CleanupMigrator:
        def __init__(self, _client, _collection):
            pass

        def begin_collection_deletion(self):
            return {"phase": "deleting", "intent": "delete_collection"}

        def clear_state_after_collection_delete(self):
            cleared.append(True)

    monkeypatch.setattr(migration_module, "TextLexicalMigrator", _CleanupMigrator)
    monkeypatch.setattr(conn.client, "delete_collection", lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("delete failed")))
    monkeypatch.setattr(module.time, "sleep", lambda *_args: None)

    with pytest.raises(RuntimeError, match="delete failed"):
        conn.delete_idx("ragflow_tenant", "")
    assert cleared == []
    assert conn.index_exist("ragflow_tenant", "")


@pytest.mark.p2
def test_delete_idx_cleanup_failure_retries_after_collection_is_already_absent(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    migration_module = sys.modules["rag.utils.text_lexical_migration"]
    state = {"phase": "complete", "cleanup_calls": 0}

    class _CleanupMigrator:
        def __init__(self, _client, _collection):
            pass

        def begin_collection_deletion(self):
            if state["phase"] == "complete":
                state["phase"] = "deleting"
            return {"phase": state["phase"], "intent": "delete_collection"}

        def clear_state_after_collection_delete(self):
            state["cleanup_calls"] += 1
            if state["cleanup_calls"] == 1:
                raise RuntimeError("SQL cleanup failed")
            state["phase"] = None

    monkeypatch.setattr(migration_module, "TextLexicalMigrator", _CleanupMigrator)

    with pytest.raises(RuntimeError, match="SQL cleanup failed"):
        conn.delete_idx("ragflow_tenant", "")
    assert state["phase"] == "deleting"
    assert not conn.index_exist("ragflow_tenant", "")

    assert conn.delete_idx("ragflow_tenant", "") is True
    assert state == {"phase": None, "cleanup_calls": 2}


@pytest.mark.p2
def test_delete_idx_collection_exists_transport_failure_keeps_deleting_state(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    migration_module = sys.modules["rag.utils.text_lexical_migration"]
    state = {"phase": "complete", "cleared": False}

    class _CleanupMigrator:
        def __init__(self, _client, _collection):
            pass

        def begin_collection_deletion(self):
            state["phase"] = "deleting"

        def clear_state_after_collection_delete(self):
            state["cleared"] = True

    monkeypatch.setattr(migration_module, "TextLexicalMigrator", _CleanupMigrator)
    monkeypatch.setattr(conn.client, "collection_exists", lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("transport failed")))
    monkeypatch.setattr(module.time, "sleep", lambda *_args: None)

    with pytest.raises(RuntimeError, match="transport failed"):
        conn.delete_idx("ragflow_tenant", "")
    assert state == {"phase": "deleting", "cleared": False}


@pytest.mark.p2
def test_delete_idx_active_fence_refuses_before_qdrant(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    migration_module = sys.modules["rag.utils.text_lexical_migration"]

    class _FencedMigrator:
        def __init__(self, _client, _collection):
            pass

        def begin_collection_deletion(self):
            raise RuntimeError("active migration fence")

    monkeypatch.setattr(migration_module, "TextLexicalMigrator", _FencedMigrator)
    monkeypatch.setattr(conn.client, "collection_exists", lambda **_kwargs: pytest.fail("Qdrant touched after fence refusal"))

    with pytest.raises(RuntimeError, match="active migration fence"):
        conn.delete_idx("ragflow_tenant", "")


@pytest.mark.p2
def test_insert_and_update_refuse_schema_without_current_generation_state(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    migration_module = sys.modules["rag.utils.text_lexical_migration"]
    monkeypatch.setattr(migration_module, "is_text_lexical_runtime_ready", lambda *_args, **_kwargs: False)

    insert_errors = conn.insert([_make_doc("doc-1", [1.0, 0.0, 0.0], content_ltks="alpha")], "ragflow_tenant", "kb-1")
    assert insert_errors == ["Text lexical index is not ready for ragflow_tenant"]
    with pytest.raises(RuntimeError, match="not ready"):
        conn.update({"id": "doc-1"}, {"content_ltks": "beta"}, "ragflow_tenant", "kb-1")


@pytest.mark.parametrize("knowledgebase_id", ["", None])
def test_update_without_kb_id_still_requires_current_lexical_generation(monkeypatch, knowledgebase_id):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    migration_module = sys.modules["rag.utils.text_lexical_migration"]
    monkeypatch.setattr(migration_module, "is_text_lexical_runtime_ready", lambda *_args, **_kwargs: False)
    monkeypatch.setattr(conn, "_scroll_points", lambda *_args, **_kwargs: pytest.fail("update read before readiness check"))

    with pytest.raises(RuntimeError, match="not ready"):
        conn.update({"id": "doc-1"}, {"content_ltks": "beta"}, "ragflow_tenant", knowledgebase_id)


@pytest.mark.p2
def test_payload_only_update_preserves_all_normal_named_vectors(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    conn.insert(
        [_make_doc("doc-1", [1.0, 0.0, 0.0], sparse={"indices": [7], "values": [2.0]}, content_ltks="alpha", title_tks="old")],
        "ragflow_tenant",
        "kb-1",
    )
    point = next(iter(conn.client.collections["ragflow_tenant"]["points"].values()))
    before = _vector_snapshot(point["vector"])

    assert conn.update({"id": "doc-1"}, {"available_int": 0}, "ragflow_tenant", "kb-1") is True

    assert _vector_snapshot(point["vector"]) == before
    assert point["payload"]["available_int"] == 0


@pytest.mark.p2
def test_update_writes_empty_and_zero_values_but_never_clears_vectors(monkeypatch):
    # An empty list clears a field and 0 zeroes it, as the ES connector writes them;
    # only None means "no change" (invariant 168: clearing a chunk's keywords).
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    conn.insert(
        [_make_doc("doc-1", [1.0, 0.0, 0.0], sparse={"indices": [7], "values": [2.0]}, content_ltks="alpha",
                   important_kwd=["old"], pagerank_fea=0.5)],
        "ragflow_tenant",
        "kb-1",
    )
    point = next(iter(conn.client.collections["ragflow_tenant"]["points"].values()))
    dense_before = copy.deepcopy(point["vector"]["dense"])
    sparse_before = _vector_snapshot({"sparse": point["vector"]["sparse"]})["sparse"]

    assert conn.update(
        {"id": "doc-1"},
        {"important_kwd": [], "pagerank_fea": 0, "tag_kwd": None, "q_3_vec": [], "q_sparse_vec": None},
        "ragflow_tenant",
        "kb-1",
    ) is True

    point = next(iter(conn.client.collections["ragflow_tenant"]["points"].values()))
    assert point["payload"]["important_kwd"] == []
    assert point["payload"]["pagerank_fea"] == 0
    assert "tag_kwd" not in point["payload"]
    assert point["vector"]["dense"] == dense_before
    assert _vector_snapshot({"sparse": point["vector"]["sparse"]})["sparse"] == sparse_before


@pytest.mark.p2
def test_lexical_source_add_remove_and_replace_full_upsert_preserves_other_vectors(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    conn.insert(
        [_make_doc("doc-1", [1.0, 0.0, 0.0], sparse={"indices": [7], "values": [2.0]}, content_ltks="alpha", important_kwd=["old"])],
        "ragflow_tenant",
        "kb-1",
    )
    point = next(iter(conn.client.collections["ragflow_tenant"]["points"].values()))
    dense_before = copy.deepcopy(point["vector"]["dense"])
    sparse_before = _vector_snapshot({"sparse": point["vector"]["sparse"]})["sparse"]
    lexical_before = _vector_snapshot({"text_lexical": point["vector"]["text_lexical"]})["text_lexical"]

    assert conn.update({"id": "doc-1"}, {"add": {"important_kwd": "new"}}, "ragflow_tenant", "kb-1") is True
    point = next(iter(conn.client.collections["ragflow_tenant"]["points"].values()))
    assert point["vector"]["dense"] == dense_before
    assert _vector_snapshot({"sparse": point["vector"]["sparse"]})["sparse"] == sparse_before
    assert _vector_snapshot({"text_lexical": point["vector"]["text_lexical"]})["text_lexical"] != lexical_before

    assert conn.update({"id": "doc-1"}, {"remove": {"important_kwd": "old"}}, "ragflow_tenant", "kb-1") is True
    point = next(iter(conn.client.collections["ragflow_tenant"]["points"].values()))
    assert point["payload"]["important_kwd"] == ["new"]
    assert conn.update({"id": "doc-1"}, {"content_ltks": "omega"}, "ragflow_tenant", "kb-1") is True
    point = next(iter(conn.client.collections["ragflow_tenant"]["points"].values()))
    assert point["payload"]["text_lexical_generation_kwd"] == "test-v2"


@pytest.mark.p2
def test_dense_scores_remain_absolute_and_rank_features_resort(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    conn.insert(
        [
            _make_doc("weak", [0.1, 0.995, 0.0], pagerank_fea=0.0),
            _make_doc("boosted", [0.05, 0.999, 0.0], pagerank_fea=1.0),
        ],
        "ragflow_tenant",
        "kb-1",
    )
    result = conn.search(
        select_fields=["q_3_vec"],
        highlight_fields=[],
        condition={},
        match_expressions=[MatchDenseExpr("q_3_vec", [1.0, 0.0, 0.0], "float", "cosine", topn=2, extra_options={})],
        order_by=OrderByExpr(),
        offset=0,
        limit=2,
        index_names="ragflow_tenant",
        knowledgebase_ids=["kb-1"],
        rank_feature={"pagerank_fea": 0.2},
    )

    scores = conn.get_scores(result)
    assert conn.get_doc_ids(result)[0] == "boosted"
    assert 0.09 < scores["weak"] < 0.11
    assert 0.24 < scores["boosted"] < 0.26


@pytest.mark.p2
def test_vision_payload_update_preserves_exact_vision_vector_schema(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.client.collections["ragflow_tenant_vision"] = {
        "size": 2,
        "distance": "cosine",
        "points": {
            module.QdrantConnection._to_qdrant_point_id("page-1"): {
                "id": module.QdrantConnection._to_qdrant_point_id("page-1"),
                "payload": {"id": "page-1", "kb_id": "kb-1", "available_int": 1},
                "vector": {
                    "vision_dense": [[1.0, 0.0]],
                    "vision_late": [[0.0, 1.0]],
                    "vision_global": [0.5, 0.5],
                    "sparse": _SparseVector(indices=[3], values=[2.0]),
                },
            }
        },
        "sparse_vectors": {"sparse": _SparseVectorParams()},
        "payload_indexes": {},
    }
    point = next(iter(conn.client.collections["ragflow_tenant_vision"]["points"].values()))
    before = _vector_snapshot(point["vector"])

    assert conn.update({"id": "page-1"}, {"available_int": 0}, "ragflow_tenant_vision", "kb-1") is True

    assert _vector_snapshot(point["vector"]) == before
    assert "text_lexical" not in point["vector"]


@pytest.mark.parametrize("branch", ["dense", "sparse", "text", "multivector"])
def test_context_only_vision_points_are_not_ranked_but_remain_fetchable(monkeypatch, branch):
    from common.doc_store.doc_store_base import MatchMultiVectorExpr
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    collection = "ragflow_tenant_vision"
    conn.create_idx(collection, "kb-1", 3)
    rows = [
        _make_doc("context", [1., 0., 0.], sparse={"indices": [1], "values": [1.]}, content_ltks="alpha", vision_context_only_b=True),
        _make_doc("region", [1., 0., 0.], sparse={"indices": [1], "values": [1.]}, content_ltks="alpha", vision_context_only_b=False),
        _make_doc("legacy", [1., 0., 0.], sparse={"indices": [1], "values": [1.]}, content_ltks="alpha"),
    ]
    for row in rows:
        row.update(vision_dense_vec=[[1., 0., 0.]], vision_late_vec=[[1., 0., 0.]])
    assert conn.insert(rows, collection, "kb-1") == []
    # Exercise the generic dense-query branch as well as ordinary vision
    # sparse/text ranking; the fake client models one-dimensional dense vectors.
    for point in conn.client.collections[collection]["points"].values():
        point["vector"]["dense"] = [1., 0., 0.]
    expressions = {
        "dense": MatchDenseExpr("q_3_vec", [1., 0., 0.], "float", "cosine", 10),
        "sparse": MatchSparseExpr("sparse", SparseVector(indices=[1], values=[1.]), "dot", 10),
        "text": MatchTextExpr(["content_ltks"], "alpha", 10),
        "multivector": MatchMultiVectorExpr("vision_late", [[1., 0., 0.]], "float", 10),
    }
    if branch == "multivector":
        def query_multi(index, _expr, _dense, _sparse, condition, *args):
            query_filter = conn._build_filter(condition, ["kb-1"], index)
            assert any(item.key == "vision_context_only_b" for item in query_filter.must_not)
            # Return all payloads deliberately: the local matcher must enforce
            # the same exclusion even if a datastore returns an ineligible hit.
            return SimpleNamespace(points=[SimpleNamespace(id=p["id"], payload=p["payload"], score=1.)
                                           for p in conn.client.collections[index]["points"].values()])
        monkeypatch.setattr(conn, "_query_points_multivector", query_multi)
    condition = {"available_int": 1}
    result = conn.search([], [], condition, [expressions[branch]], OrderByExpr(), 0, 10, collection, ["kb-1"])
    assert set(conn.get_doc_ids(result)) == {"region", "legacy"}
    assert condition == {"available_int": 1}
    assert conn.get("context", collection, ["kb-1"])["vision_context_only_b"] is True


def test_get_vision_identity_never_requests_nonexistent_text_dense_vector(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    calls = []

    def retrieve(**kwargs):
        calls.append(kwargs)
        if kwargs["collection_name"].endswith("_vision"):
            assert kwargs["with_vectors"] is False
        else:
            assert kwargs["with_vectors"] == ["dense"]
        return [SimpleNamespace(id=conn._to_qdrant_point_id("page"), payload={"id": "page", "img_id": "kb-image"}, vector={})]

    monkeypatch.setattr(conn.client, "retrieve", retrieve)
    assert conn.get("page", "ragflow_tenant_vision", ["kb"])["img_id"] == "kb-image"
    assert conn.get("page", "ragflow_tenant", ["kb"])["img_id"] == "kb-image"
    assert len(calls) == 2


@pytest.mark.parametrize("context_only", [True, False])
def test_vision_audit_fields_keep_their_json_types_in_projection(monkeypatch, context_only):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    proof = {"kind": "ocr", "source_images": 1, "unresolved": False, "version": 1}
    result = {"hits": {"hits": [{"_id": "p", "_score": 1., "_source": {
        "vision_context_only_b": context_only, "source_region_provenance": proof}}]}}
    fields = conn.get_fields(result, ["vision_context_only_b", "source_region_provenance"])["p"]
    assert fields["vision_context_only_b"] is context_only
    assert fields["source_region_provenance"] == proof
    assert isinstance(fields["source_region_provenance"], dict)


@pytest.mark.p2
def test_tenant_isolation_filters_by_kb_id(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    conn.insert([_make_doc("doc-1", [1.0, 0.0, 0.0], title_tks="tenant-one")], "ragflow_tenant", "kb-1")
    conn.insert([_make_doc("doc-2", [1.0, 0.0, 0.0], title_tks="tenant-two")], "ragflow_tenant", "kb-2")

    result = conn.search(
        select_fields=["title_tks"],
        highlight_fields=[],
        condition={},
        match_expressions=[],
        order_by=OrderByExpr(),
        offset=0,
        limit=10,
        index_names="ragflow_tenant",
        knowledgebase_ids=["kb-1"],
    )

    assert conn.get_total(result) == 1
    assert conn.get_doc_ids(result) == ["doc-1"]


@pytest.mark.p2
def test_scroll_pagination_works_past_batch_boundary(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    conn.insert(
        [_make_doc(f"doc-{idx}", [1.0, 0.0, 0.0], sort_int=idx) for idx in range(300)],
        "ragflow_tenant",
        "kb-1",
    )

    order_by = OrderByExpr()
    order_by.asc("sort_int")
    result = conn.search(
        select_fields=["sort_int"],
        highlight_fields=[],
        condition={},
        match_expressions=[],
        order_by=order_by,
        offset=260,
        limit=20,
        index_names="ragflow_tenant",
        knowledgebase_ids=["kb-1"],
    )

    assert conn.get_total(result) == 300
    page = conn.get_fields(result, ["sort_int"])
    assert [page[f"doc-{idx}"]["sort_int"] for idx in range(260, 280)] == [str(idx) for idx in range(260, 280)]


@pytest.mark.p2
def test_bulk_upsert_overwrites_existing_documents(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)
    conn.insert(
        [
            _make_doc("doc-1", [1.0, 0.0, 0.0], title_tks="first"),
            _make_doc("doc-2", [0.0, 1.0, 0.0], title_tks="second"),
        ],
        "ragflow_tenant",
        "kb-1",
    )
    conn.insert(
        [
            _make_doc("doc-1", [0.5, 0.5, 0.0], title_tks="first-updated"),
            _make_doc("doc-3", [0.0, 0.0, 1.0], title_tks="third"),
        ],
        "ragflow_tenant",
        "kb-1",
    )

    result = conn.search(
        select_fields=["title_tks"],
        highlight_fields=[],
        condition={},
        match_expressions=[],
        order_by=OrderByExpr(),
        offset=0,
        limit=10,
        index_names="ragflow_tenant",
        knowledgebase_ids=["kb-1"],
    )

    assert conn.get_total(result) == 3
    fields = conn.get_fields(result, ["title_tks"])
    assert fields["doc-1"]["title_tks"] == "first-updated"
    assert fields["doc-3"]["title_tks"] == "third"


@pytest.mark.p2
def test_error_handling_matches_stage1_expectations(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    monkeypatch.setattr(module.time, "sleep", lambda *_args, **_kwargs: None)
    conn = module.QdrantConnection()
    conn.create_idx("ragflow_tenant", "kb-1", 3)

    with pytest.raises(Exception, match="dense size 3"):
        conn.create_idx("ragflow_tenant", "kb-1", 4)

    def _raise_upsert(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(conn.client, "upsert", _raise_upsert)
    errors = conn.insert([_make_doc("doc-1", [1.0, 0.0, 0.0], title_tks="alpha")], "ragflow_tenant", "kb-1")
    assert errors == ["boom"]

    with pytest.raises(Exception, match="Qdrant does not support SQL"):
        conn.sql("SELECT * FROM ragflow_tenant", 10, "json")


def test_vision_vectors_config_quantization_modes():
    """Per-dataset vision quantization: none == legacy (no quant/on_disk); int8
    == scalar; binary == binary; only the MaxSim multivectors are quantized, the
    global HNSW prefetch vector is never quantized."""
    from qdrant_client import models

    from rag.utils.qdrant_conn import (
        QdrantConnection,
        VISION_DENSE_VECTOR_NAME,
        VISION_GLOBAL_VECTOR_NAME,
        VISION_LATE_VECTOR_NAME,
    )

    multivecs = (VISION_DENSE_VECTOR_NAME, VISION_LATE_VECTOR_NAME)

    # none -> byte-identical to legacy: no quantization, on_disk unset.
    cfg = QdrantConnection._vision_vectors_config(128, 128)
    for name in multivecs:
        assert cfg[name].quantization_config is None
        assert not cfg[name].on_disk

    # int8 -> scalar INT8, full vectors on disk for rescore.
    cfg = QdrantConnection._vision_vectors_config(128, 128, quantization="int8")
    for name in multivecs:
        q = cfg[name].quantization_config
        assert isinstance(q, models.ScalarQuantization)
        assert q.scalar.type == models.ScalarType.INT8
        assert cfg[name].on_disk is True

    # binary -> binary quantization, on disk.
    cfg = QdrantConnection._vision_vectors_config(128, 128, quantization="binary")
    for name in multivecs:
        assert isinstance(cfg[name].quantization_config, models.BinaryQuantization)
        assert cfg[name].on_disk is True

    # The global single-vector prefetch (HNSW m=16) is never quantized.
    cfg = QdrantConnection._vision_vectors_config(128, 128, global_vector_size=128, quantization="binary")
    assert cfg[VISION_GLOBAL_VECTOR_NAME].quantization_config is None

    # Unknown mode falls back to none via the resolver contract.
    from rag.utils.vision_rag import vision_quantization

    assert vision_quantization({"vision_quantization": "bogus"}) == "none"
    assert vision_quantization({"vision_quantization": "INT8"}) == "int8"
    assert vision_quantization(None) == "none"


def test_query_points_multivector_rescores_only_when_requested(monkeypatch):
    """Quantized vision collections need oversample+rescore on the MaxSim stage;
    the 'none' path (no rescore in extra_options) must pass search_params=None so
    it is byte-identical to legacy."""
    from common.doc_store.doc_store_base import MatchMultiVectorExpr

    module = _load_qdrant_module(monkeypatch)
    # Use the SAME models namespace the reloaded module uses (the test fake), so
    # the isinstance check matches what production constructed under the fake.
    models = module.models
    conn = module.QdrantConnection()
    monkeypatch.setattr(conn, "_build_filter", lambda *a, **k: None)

    captured = {}

    def _fake_query_points(**kwargs):
        captured.clear()
        captured.update(kwargs)
        return SimpleNamespace(points=[])

    monkeypatch.setattr(conn.client, "query_points", _fake_query_points)

    # rescore requested (int8/binary path)
    expr = MatchMultiVectorExpr(
        "vision_late", [[0.1, 0.2]], "float", 5, extra_options={"rescore": True, "oversampling": 3.0}
    )
    conn._query_points_multivector("vis", expr, None, None, {}, ["kb-1"], False, 5)
    sp = captured["search_params"]
    assert isinstance(sp, models.SearchParams)
    assert sp.quantization.rescore is True
    assert sp.quantization.oversampling == 3.0

    # no rescore (quantization='none') -> search_params None
    expr2 = MatchMultiVectorExpr("vision_late", [[0.1, 0.2]], "float", 5, extra_options={})
    conn._query_points_multivector("vis", expr2, None, None, {}, ["kb-1"], False, 5)
    assert captured["search_params"] is None


def test_query_points_multivector_three_stage_sparse_contract_snapshot(monkeypatch):
    """Pin the complete Vision path while TextRAG gains its own sparse vector."""
    from common.doc_store.doc_store_base import MatchMultiVectorExpr

    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    captured = {}
    monkeypatch.setattr(conn.client, "query_points", lambda **kwargs: captured.update(kwargs) or SimpleNamespace(points=[]))
    # RC-247 (invariant 262): the collection's schema holds the global vector, so the 3-stage shape applies.
    monkeypatch.setattr(conn.client, "get_collection", lambda _name: SimpleNamespace(
        config=SimpleNamespace(params=SimpleNamespace(vectors={"vision_global": object()}))))

    multi = MatchMultiVectorExpr(
        "vision_late",
        [[0.1, 0.2], [0.3, 0.4]],
        "float",
        7,
        prefetch_vector_name="vision_dense",
        prefetch_vector=[0.5, 0.6],
        prefetch_topn=11,
        extra_options={
            "global_vector": [0.7, 0.8],
            "global_prefetch_k": 19,
            "score_threshold": 0.42,
            "rescore": True,
            "oversampling": 2.5,
        },
    )
    sparse = MatchSparseExpr("sparse", SparseVector(indices=[3], values=[1.5]), "dot", topn=13)
    conn._query_points_multivector("ragflow_tenant_kb_vision", multi, None, sparse, {"available_int": 1}, ["kb-1"], False, 7)

    assert captured["using"] == "vision_late"
    assert captured["query"] == [[0.1, 0.2], [0.3, 0.4]]
    assert captured["limit"] == 7
    assert captured["score_threshold"] == 0.42
    assert captured["with_vectors"] is False
    assert captured["search_params"].quantization.rescore is True
    assert captured["search_params"].quantization.oversampling == 2.5
    assert len(captured["prefetch"]) == 3

    pooled, plain, visual_sparse = captured["prefetch"]
    assert pooled.using == "vision_dense"
    assert pooled.query == [0.5, 0.6]
    assert pooled.limit == 11
    assert pooled.filter is None
    assert pooled.prefetch.using == "vision_global"
    assert pooled.prefetch.query == [0.7, 0.8]
    assert pooled.prefetch.limit == 19
    assert pooled.prefetch.filter is not None
    # RC-247: the points without the global vector get a plain stage-1 prefetch beside the cascade.
    assert (plain.using, plain.query, plain.limit, plain.prefetch) == ("vision_dense", [0.5, 0.6], 11, None)
    assert [c.has_vector for c in plain.filter.must_not] == ["vision_global"]
    assert visual_sparse.using == "sparse"
    assert visual_sparse.limit == 13
    assert visual_sparse.filter is not None


def test_text_lexical_name_is_structurally_absent_from_vision_contracts(monkeypatch):
    import inspect

    module = _load_qdrant_module(monkeypatch)
    assert "TEXT_LEXICAL" not in inspect.getsource(module.QdrantConnection._vision_vectors_config)
    assert "TEXT_LEXICAL" not in inspect.getsource(module.QdrantConnection._query_points_multivector)

    root = Path(__file__).resolve().parents[4]
    for relative in ("rag/utils/vision_rag.py", "rag/svr/task_executor.py"):
        assert "TEXT_LEXICAL_VECTOR_NAME" not in (root / relative).read_text(encoding="utf-8")


def test_create_vision_idx_keeps_only_existing_visual_sparse_schema(monkeypatch):
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    captured = {}
    monkeypatch.setattr(conn, "index_exist", lambda *_args, **_kwargs: False)
    monkeypatch.setattr(conn, "_vision_vectors_config", lambda *_args, **_kwargs: {"vision_dense": object(), "vision_late": object()})
    monkeypatch.setattr(conn.client, "create_collection", lambda **kwargs: captured.update(kwargs) or True)

    assert conn.create_vision_idx("ragflow_tenant_kb_vision", 2, 2) is True
    assert set(captured["sparse_vectors_config"]) == {"sparse"}


def test_set_vision_quantization_in_place_update(monkeypatch):
    """In-place quantization toggle on an existing collection (no re-embed):
    int8/binary set a per-named-vector quantization diff + on_disk; 'none' disables
    (Disabled) + on_disk False; reversible. RC-357 (S2): one update_collection call per
    write, no existence pre-check (the converge step reads strictly), returns None, and a
    failed call raises after that one attempt (no retry)."""
    module = _load_qdrant_module(monkeypatch)
    models = module.models
    from rag.utils.qdrant_conn import VISION_DENSE_VECTOR_NAME, VISION_LATE_VECTOR_NAME

    conn = module.QdrantConnection()
    monkeypatch.setattr(conn, "index_exist", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no pre-check")))

    captured = []

    def _fake_update(**kwargs):
        captured.append(kwargs)

    monkeypatch.setattr(conn.client, "update_collection", _fake_update)

    # int8 -> both named multivectors get a diff, on_disk True, scalar quant
    assert conn.set_vision_quantization("vis", "int8") is None
    assert len(captured) == 1
    vc = captured[-1]["vectors_config"]
    assert set(vc.keys()) == {VISION_DENSE_VECTOR_NAME, VISION_LATE_VECTOR_NAME}
    for d in vc.values():
        assert d.on_disk is True
        assert isinstance(d.quantization_config, models.ScalarQuantization)

    # none -> Disabled, on_disk False (reverse direction works)
    conn.set_vision_quantization("vis", "none")
    assert len(captured) == 2
    for d in captured[-1]["vectors_config"].values():
        assert d.on_disk is False
        assert d.quantization_config == models.Disabled.DISABLED

    # a failed call raises after one attempt
    def _failing_update(**kwargs):
        captured.append(kwargs)
        raise RuntimeError("qdrant down")

    monkeypatch.setattr(conn.client, "update_collection", _failing_update)
    with pytest.raises(RuntimeError, match="qdrant down"):
        conn.set_vision_quantization("vis", "int8")
    assert len(captured) == 3


@pytest.mark.p2
def test_build_filter_supports_must_not_and_exists_store_side(monkeypatch):
    """These were honored by the in-memory matcher but silently DROPPED in the
    store-side filter — same condition dict, two different result sets."""
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    models = sys.modules["qdrant_client"].models

    f = conn._build_filter(
        {"must_not": {"visual_graph_kwd": "vg1"}, "exists": "content_with_weight"},
        ["kb-1"],
        "ragflow_tenant",
    )
    assert f.must_not and f.must_not[0].key == "visual_graph_kwd"
    assert f.must_not[0].match.value == "vg1"
    exists_wrappers = [c for c in f.must if isinstance(c, models.Filter)]
    assert exists_wrappers and isinstance(exists_wrappers[0].must_not[0], models.IsEmptyCondition)
    assert exists_wrappers[0].must_not[0].is_empty.key == "content_with_weight"

    f2 = conn._build_filter({"must_not": {"exists": "compile_kwd"}}, [], "ragflow_tenant")
    empties = [c for c in f2.must if isinstance(c, models.IsEmptyCondition)]
    assert empties and empties[0].is_empty.key == "compile_kwd"

    f3 = conn._build_filter({"must_not": {"visual_graph_kwd": ["vg1", "vg2"]}}, [], "ragflow_tenant")
    assert f3.must_not and sorted(f3.must_not[0].match.any) == ["vg1", "vg2"]


@pytest.mark.p2
def test_in_memory_matcher_parity_with_store_filter(monkeypatch):
    """must_not/exists edge shapes: the in-memory matcher must answer like the
    store-side filter (membership for scalar-vs-array, empty-is-missing)."""
    module = _load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    m = conn._matches_condition

    # exists: present-but-empty counts as missing (IsEmpty semantics)
    assert m("p", {"f": "x"}, {"exists": "f"}) is True
    assert m("p", {"f": []}, {"exists": "f"}) is False
    assert m("p", {"f": None}, {"exists": "f"}) is False
    assert m("p", {}, {"exists": "f"}) is False

    # must_not exists: reject only rows that HAVE the field (non-empty)
    assert m("p", {"f": "x"}, {"must_not": {"exists": "f"}}) is False
    assert m("p", {"f": []}, {"must_not": {"exists": "f"}}) is True
    assert m("p", {}, {"must_not": {"exists": "f"}}) is True

    # must_not field:value — membership like MatchValue/MatchAny
    assert m("p", {"tags": ["blocked", "z"]}, {"must_not": {"tags": "blocked"}}) is False
    assert m("p", {"tags": ["z"]}, {"must_not": {"tags": "blocked"}}) is True
    assert m("p", {"k": "vg1"}, {"must_not": {"k": ["vg1", "vg2"]}}) is False
    assert m("p", {"k": "other"}, {"must_not": {"k": ["vg1", "vg2"]}}) is True
    assert m("p", {}, {"must_not": {"k": "vg1"}}) is True
