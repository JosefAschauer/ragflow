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
import logging
from numbers import Integral
import re
import time
from uuid import NAMESPACE_URL, UUID, uuid5
from typing import Any

from qdrant_client import QdrantClient, models

from common import settings
from common.constants import PAGERANK_FLD, TAG_FLD
from common.string_utils import is_chunk_row, row_has_evidence_text
from common.doc_store.doc_store_base import DocStoreConnection, FusionExpr, MatchDenseExpr, MatchExpr, MatchMultiVectorExpr, MatchSparseExpr, MatchTextExpr, OrderByExpr, SparseVector
from rag.utils.sparse_vector import (
    DENSE_VECTOR_NAME,
    SPARSE_VECTOR_FIELD,
    SPARSE_VECTOR_NAME,
    dense_vector_field_name,
)
from rag.utils.text_lexical import (
    TEXT_LEXICAL_GENERATION,
    TEXT_LEXICAL_GENERATION_FIELD,
    TEXT_LEXICAL_SOURCE_FIELD_NAMES,
    TEXT_LEXICAL_VECTOR_NAME,
    build_text_lexical_vector,
)
from rag.utils.vision_rag import (
    VISION_COLLECTION_SUFFIX,
    VISION_DENSE_VECTOR_FIELD,
    VISION_DENSE_VECTOR_NAME,
    VISION_GLOBAL_VECTOR_FIELD,
    VISION_GLOBAL_VECTOR_NAME,
    VISION_LATE_VECTOR_FIELD,
    VISION_LATE_VECTOR_NAME,
)
from rag.nlp import is_english, rag_tokenizer

ATTEMPT_TIME = 2
INIT_ATTEMPT_TIME = 24
DEFAULT_SCROLL_BATCH_SIZE = 256
# RC-247: the collections a 3-stage query fell back to 2 stages for, so the warning is logged once per process.
# Only the warning is remembered; the schema is read on every query.
_VISION_GLOBAL_MISSING_WARNED: set[str] = set()
METADATA_VECTOR_SIZE = 1
METADATA_INDEX_PREFIX = "ragflow_doc_meta_"
DEFAULT_TEXT_TOKENIZER = "multilingual"
TEXT_INDEX_FIELDS = ("content_with_weight",)
VECTOR_FIELD_RE = re.compile(r"q_(\d+)_vec$")
# Invariant 200 (Go-lab register RC-10): payload indexes for the filter keys the retrieval legs, the section walk and
# artifact enrichment use, as (field, PayloadSchemaType name). `available_int` is filtered by range, so it is an
# integer index. Created with a NEW collection; existing collections get them from
# scripts/ensure_qdrant_filter_indexes.py (operator decision D-B2), never on a request.
TEXT_FILTER_INDEX_FIELDS = (
    ("kb_id", "KEYWORD"),
    ("doc_id", "KEYWORD"),
    ("available_int", "INTEGER"),
    ("artifact_group_kind", "KEYWORD"),
    ("navigation_kind_kwd", "KEYWORD"),
    ("compile_kwd", "KEYWORD"),
    ("knowledge_graph_kwd", "KEYWORD"),
    # RC-40: the owner fields `detach_document_qdrant_ownership` scrolls on in the failed-parse cleanup. Unindexed,
    # that scroll timed out on a large collection and stalled the server's settle loop.
    ("source_doc_ids", "KEYWORD"),
    ("source_id", "KEYWORD"),
    ("doc_ids_kwd", "KEYWORD"),
)
# The vision leg filters on kb_id too: `_build_filter` adds it for every non-metadata collection, and the legacy
# tenant-wide vision collection holds several datasets.
VISION_FILTER_INDEX_FIELDS = (
    ("kb_id", "KEYWORD"),
    ("doc_id", "KEYWORD"),
    ("available_int", "INTEGER"),
    ("artifact_group_kind", "KEYWORD"),
    ("navigation_kind_kwd", "KEYWORD"),
    ("vision_context_only_b", "BOOL"),
)
# Invariants 193 and 228: the closed set of vector-less rows lives in `rag.utils.vectorless_rows` (import-light, so
# the lexical encoder can use it too); re-exported here for the existing importers.
from rag.utils.vectorless_rows import VECTORLESS_BOOKKEEPING_KINDS, is_vectorless_bookkeeping_row  # noqa: E402,F401


class QdrantConnection(DocStoreConnection):
    def __init__(self):
        self.logger = logging.getLogger("ragflow.qdrant_conn")
        conf = getattr(settings, "QDRANT", {}) or {}
        scheme = "https" if self._to_bool(conf.get("https", False)) else "http"
        host = conf.get("host", "qdrant")
        http_port = int(conf.get("http_port", 6333))
        self.prefer_grpc = self._to_bool(conf.get("prefer_grpc", False))
        self.timeout = int(conf.get("timeout", 10))
        api_key = conf.get("api_key") or None
        self.url = conf.get("url") or f"{scheme}://{host}:{http_port}"
        self.client = QdrantClient(
            url=self.url,
            api_key=api_key,
            prefer_grpc=self.prefer_grpc,
            timeout=self.timeout,
        )
        self._wait_until_healthy()
        self.logger.info(f"Use Qdrant {self.url} as the doc engine.")

    def _wait_until_healthy(self):
        last_error = None
        for _ in range(INIT_ATTEMPT_TIME):
            try:
                self.client.get_collections()
                return
            except Exception as error:
                last_error = error
                self.logger.warning(f"{error}. Waiting Qdrant {self.url} to be healthy.")
                time.sleep(5)
        msg = f"Qdrant {self.url} is unhealthy in 120s."
        self.logger.error(msg)
        raise Exception(msg) from last_error

    @staticmethod
    def _to_bool(value: Any) -> bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "on"}
        return bool(value)

    @staticmethod
    def _is_metadata_index(index_name: str) -> bool:
        return index_name.startswith(METADATA_INDEX_PREFIX)

    @staticmethod
    def _is_vision_index(index_name: str) -> bool:
        return index_name.endswith(VISION_COLLECTION_SUFFIX)

    def _assert_text_lexical_writable(self, collection_name: str) -> None:
        """Reject ordinary TextRAG writes while its explicit backfill fence is active.

        The import is deferred to avoid making normal Qdrant startup import the
        SQL maintenance module, and to keep the migration tool independent from
        this connection implementation.  Vision and metadata collections never
        consult the TextRAG fence.
        """
        if self._is_vision_index(collection_name) or self._is_metadata_index(collection_name):
            return
        from rag.utils.text_lexical_migration import is_text_lexical_maintenance_fenced

        if is_text_lexical_maintenance_fenced(collection_name):
            raise RuntimeError(f"Text lexical migration is active for {collection_name}; ordinary writes are fenced until it completes")

    @staticmethod
    def _empty_response(agg_fields: list[str] | None = None):
        res = {"hits": {"total": {"value": 0, "relation": "eq", "scope": "exact"}, "hits": []}}
        if agg_fields:
            res["aggregations"] = {f"aggs_{fld}": {"buckets": []} for fld in agg_fields}
        return res

    @staticmethod
    def _get_attr(obj: Any, *names: str):
        cur = obj
        for name in names:
            if cur is None:
                return None
            if isinstance(cur, dict):
                cur = cur.get(name)
            else:
                cur = getattr(cur, name, None)
        return cur

    @staticmethod
    def _extract_payload(point: Any) -> dict:
        payload = getattr(point, "payload", None)
        if payload is None and isinstance(point, dict):
            payload = point.get("payload")
        return copy.deepcopy(payload or {})

    @staticmethod
    def _extract_point_id(point: Any):
        payload = QdrantConnection._extract_payload(point)
        if isinstance(payload, dict) and payload.get("id") is not None:
            return payload.get("id")
        return QdrantConnection._extract_storage_point_id(point)

    @staticmethod
    def _extract_storage_point_id(point: Any):
        if isinstance(point, dict):
            return point.get("id")
        return getattr(point, "id", None)

    @staticmethod
    def _to_qdrant_point_id(external_id: Any):
        if external_id is None:
            raise ValueError("missing_document_id")
        if isinstance(external_id, Integral) and not isinstance(external_id, bool):
            if int(external_id) < 0:
                raise ValueError(f"{external_id}:invalid_negative_id")
            return int(external_id)
        external_id = str(external_id).strip()
        try:
            UUID(external_id)
            return external_id
        except Exception:
            return str(uuid5(NAMESPACE_URL, f"ragflow:{external_id}"))

    @staticmethod
    def _extract_point_score(point: Any) -> float:
        if isinstance(point, dict):
            return float(point.get("score", 0.0) or 0.0)
        score = getattr(point, "score", 0.0)
        return float(score or 0.0)

    @staticmethod
    def _extract_vectors(point: Any):
        if isinstance(point, dict):
            return point.get("vector")
        return getattr(point, "vector", None)

    @classmethod
    def _extract_dense_vector(cls, payload: dict):
        for key in list(payload.keys()):
            if not VECTOR_FIELD_RE.fullmatch(key):
                continue
            vector = payload.pop(key)
            return key, vector
        return None, None

    @staticmethod
    def _extract_sparse_vector(payload: dict) -> SparseVector | None:
        raw = payload.pop(SPARSE_VECTOR_FIELD, None)
        if raw is None:
            return None
        if isinstance(raw, SparseVector):
            return raw
        if isinstance(raw, dict) and "indices" in raw:
            return SparseVector.from_dict(raw)
        raise ValueError(f"Invalid sparse vector payload for field `{SPARSE_VECTOR_FIELD}`.")

    @staticmethod
    def _extract_vision_vectors(payload: dict):
        dense_vector = payload.pop(VISION_DENSE_VECTOR_FIELD, None)
        late_vector = payload.pop(VISION_LATE_VECTOR_FIELD, None)
        global_vector = payload.pop(VISION_GLOBAL_VECTOR_FIELD, None)
        return dense_vector, late_vector, global_vector

    @staticmethod
    def _metadata_vector() -> list[float]:
        return [0.0] * METADATA_VECTOR_SIZE

    @staticmethod
    def _named_vectors_config(vector_size: int):
        vectors_config = {
            DENSE_VECTOR_NAME: models.VectorParams(size=vector_size, distance=models.Distance.COSINE),
        }
        # ColPali/ColQwen PR hook:
        # add a second named vector or switch to a multivector config here, e.g.
        # vectors_config[MULTIVECTOR_PLACEHOLDER_NAME] = models.VectorParams(
        #     size=page_vector_size,
        #     distance=models.Distance.COSINE,
        #     multivector_config=models.MultiVectorConfig(
        #         comparator=models.MultiVectorComparator.MAX_SIM,
        #     ),
        # )
        return vectors_config

    @staticmethod
    def _vision_quantization_config(mode: str):
        """Translate a vision_quantization mode into a Qdrant quantization config.

        int8 = scalar (4x, robust at any dim); binary = 1-bit (32x, best at high
        dim). None for 'none'. always_ram keeps the quantized copy in memory while
        the caller sets on_disk=True so full-precision vectors stay on disk for
        rescore. Lives here (a vision-owned method) to keep the upstream edit
        surface minimal and rebase-friendly.
        """
        if mode == "int8":
            return models.ScalarQuantization(
                scalar=models.ScalarQuantizationConfig(type=models.ScalarType.INT8, always_ram=True)
            )
        if mode == "binary":
            return models.BinaryQuantization(binary=models.BinaryQuantizationConfig(always_ram=True))
        return None

    @staticmethod
    def _vision_vectors_config(dense_vector_size: int, late_vector_size: int, *, global_vector_size: int = 0, quantization: str = "none"):
        # Quantization applies only to the MaxSim multivectors (the storage bulk).
        # mode 'none' -> quant=None, on_disk=False, i.e. byte-identical to legacy.
        quant = QdrantConnection._vision_quantization_config(quantization)
        on_disk = True if quant is not None else None
        cfg = {
            VISION_DENSE_VECTOR_NAME: models.VectorParams(
                size=dense_vector_size,
                distance=models.Distance.COSINE,
                multivector_config=models.MultiVectorConfig(comparator=models.MultiVectorComparator.MAX_SIM),
                hnsw_config=models.HnswConfigDiff(m=0),
                quantization_config=quant,
                on_disk=on_disk,
            ),
            VISION_LATE_VECTOR_NAME: models.VectorParams(
                size=late_vector_size,
                distance=models.Distance.COSINE,
                multivector_config=models.MultiVectorConfig(comparator=models.MultiVectorComparator.MAX_SIM),
                hnsw_config=models.HnswConfigDiff(m=0),
                quantization_config=quant,
                on_disk=on_disk,
            ),
        }
        if global_vector_size > 0:
            cfg[VISION_GLOBAL_VECTOR_NAME] = models.VectorParams(
                size=global_vector_size,
                distance=models.Distance.COSINE,
                hnsw_config=models.HnswConfigDiff(m=16),
            )
        return cfg

    @staticmethod
    def _default_named_vectors(dense_vector: list[float], sparse_vector: SparseVector | dict | None = None):
        vectors = {
            DENSE_VECTOR_NAME: list(dense_vector),
        }
        vectors[SPARSE_VECTOR_NAME] = QdrantConnection._to_qdrant_sparse_vector(sparse_vector)
        return vectors

    @staticmethod
    def _empty_sparse_vector():
        return models.SparseVector(indices=[], values=[])

    @staticmethod
    def _to_qdrant_sparse_vector(sparse_vector: SparseVector | dict | None):
        if sparse_vector is None:
            return QdrantConnection._empty_sparse_vector()
        if isinstance(sparse_vector, dict):
            sparse_vector = SparseVector.from_dict(sparse_vector)
        return models.SparseVector(indices=list(sparse_vector.indices), values=list(sparse_vector.values or []))

    @classmethod
    def _payload_with_vector_alias(cls, payload: dict, vector_name: str | None, vector: Any, score: float) -> dict:
        doc = copy.deepcopy(payload)
        if vector_name and vector is not None:
            doc[vector_name] = vector
        doc["_score"] = score
        return doc

    @staticmethod
    def _requested_vector_field(select_fields: list[str]) -> str | None:
        for field in select_fields:
            if VECTOR_FIELD_RE.fullmatch(field):
                return field
        return None

    @staticmethod
    def _parse_field_weight(field_name: str) -> tuple[str, float]:
        if "^" not in field_name:
            return field_name, 1.0
        base, weight = field_name.split("^", 1)
        try:
            return base, float(weight)
        except Exception:
            return base, 1.0

    @staticmethod
    def _normalize_text(value: Any) -> str:
        if value is None:
            return ""
        if isinstance(value, str):
            return value
        if isinstance(value, list):
            return " ".join(str(v) for v in value)
        return str(value)

    def _text_index_tokenizer(self):
        tokenizer = str((getattr(settings, "QDRANT", {}) or {}).get("text_index_tokenizer", DEFAULT_TEXT_TOKENIZER)).strip().lower()
        tokenizer_map = {
            "prefix": models.TokenizerType.PREFIX,
            "whitespace": models.TokenizerType.WHITESPACE,
            "word": models.TokenizerType.WORD,
            "multilingual": models.TokenizerType.MULTILINGUAL,
        }
        return tokenizer_map.get(tokenizer, models.TokenizerType.MULTILINGUAL)

    @staticmethod
    def _sparse_vector_params():
        return models.SparseVectorParams(
            index=models.SparseIndexParams(on_disk=True),
            modifier=models.Modifier.IDF,
        )

    def _text_index_params(self):
        return models.TextIndexParams(
            type=models.TextIndexType.TEXT,
            tokenizer=self._text_index_tokenizer(),
            lowercase=True,
            on_disk=True,
        )

    @classmethod
    def _query_terms(cls, match_expr: MatchTextExpr | None) -> tuple[str, list[str]]:
        if not match_expr:
            return "", []
        original = ""
        if isinstance(match_expr.extra_options, dict):
            original = match_expr.extra_options.get("original_query", "")
        alias_groups = getattr(match_expr, "symbol_alias_groups", None) or []
        original = original or match_expr.matching_text or ""
        tokens = []
        seen = set()
        for value in [original, *(alias for group in alias_groups for alias in group)]:
            for token in rag_tokenizer.tokenize(str(value)).split():
                key = token.casefold()
                if token and key not in seen:
                    seen.add(key)
                    tokens.append(token)
        return original, tokens

    @classmethod
    def _text_score(cls, payload: dict, match_expr: MatchTextExpr | None) -> float:
        if not match_expr:
            return 0.0
        original_query, query_terms = cls._query_terms(match_expr)
        if not original_query and not query_terms:
            return 0.0
        score = 0.0
        original_lc = original_query.lower().strip()
        for field in match_expr.fields:
            base_field, weight = cls._parse_field_weight(field)
            text = cls._normalize_text(payload.get(base_field)).lower()
            if not text:
                continue
            token_hits = sum(1 for term in query_terms if term.lower() in text)
            phrase_bonus = 1 if original_lc and original_lc in text else 0
            score += weight * (token_hits + phrase_bonus)
        return score

    @staticmethod
    def _rank_feature_score(payload: dict, rank_feature: dict | None) -> float:
        if not rank_feature:
            return 0.0
        score = 0.0
        for field, weight in rank_feature.items():
            if field == PAGERANK_FLD:
                value = payload.get(field, 0.0)
                try:
                    score += float(value) * float(weight)
                except Exception:
                    continue
                continue
            tag_values = payload.get(TAG_FLD, {})
            if not isinstance(tag_values, dict):
                continue
            try:
                score += float(tag_values.get(field, 0.0)) * float(weight)
            except Exception:
                continue
        return score

    @classmethod
    def _match_field_condition(cls, point_id: str, payload: dict, key: str, value: Any) -> bool:
        if key == "id":
            if isinstance(value, list):
                return point_id in value
            return point_id == value
        field_value = payload.get(key)
        if key == "available_int":
            try:
                # ES treats a missing availability flag as available because the
                # `must_not range lt 1` filter does not exclude missing fields.
                # Mirror that behavior here so legacy chunks without
                # `available_int` remain searchable under Qdrant.
                field_value_num = 1.0 if field_value is None else float(field_value)
                if value == 0:
                    return field_value_num < 1
                return field_value_num >= 1
            except Exception:
                return False
        if isinstance(value, list):
            if isinstance(field_value, list):
                return any(item in value for item in field_value)
            return field_value in value
        if isinstance(field_value, list):
            return value in field_value
        return field_value == value

    @classmethod
    def _matches_condition(cls, point_id: str, payload: dict, condition: dict) -> bool:
        for key, value in (condition or {}).items():
            # "exists"/"must_not" semantics mirror the store-side filter
            # (_build_filter): IsEmpty treats missing/None/[] alike, and
            # field:value rejection uses the same membership rules as
            # positive matching — one condition dict, ONE answer.
            if key == "exists":
                if payload.get(str(value)) in (None, []):
                    return False
                continue
            if key == "must_not":
                if not isinstance(value, dict):
                    continue
                for sub_key, sub_value in value.items():
                    if sub_key == "exists":
                        # str-or-list, mirroring _build_filter: reject the point if
                        # ANY listed field is present (each must be empty).
                        for _field in ([sub_value] if isinstance(sub_value, str) else list(sub_value)):
                            if payload.get(str(_field)) not in (None, []):
                                return False
                    elif cls._match_field_condition(point_id, payload, sub_key, sub_value):
                        return False
                continue
            if value is None:
                continue
            if not cls._match_field_condition(point_id, payload, key, value):
                return False
        return True

    @staticmethod
    def _sortable_value(value: Any):
        if value is None:
            return (1, None)
        if isinstance(value, list):
            return (0, tuple(value))
        return (0, value)

    @classmethod
    def _sort_hits(cls, hits: list[dict], order_by: OrderByExpr | None) -> list[dict]:
        if not order_by or not order_by.fields:
            return hits
        sorted_hits = hits
        for field, direction in reversed(order_by.fields):
            reverse = direction == 1
            sorted_hits = sorted(
                sorted_hits,
                key=lambda hit: cls._sortable_value(hit["_source"].get(field)),
                reverse=reverse,
            )
        return sorted_hits

    @classmethod
    def _highlight_hit(cls, payload: dict, highlight_fields: list[str], query_terms: list[str]) -> dict | None:
        if not highlight_fields or not query_terms:
            return None
        highlights = {}
        for field in highlight_fields:
            raw_text = cls._normalize_text(payload.get(field))
            if not raw_text:
                continue
            if not any(term.lower() in raw_text.lower() for term in query_terms):
                continue
            # Fork (F-Q-12): one pass over one alternation, longest term first, keeping the
            # matched text. Term-by-term re.sub nested markup (<em><em>herb</em>al</em>)
            # and matched inside earlier tags (a term "em").
            terms = sorted({term for term in query_terms[:16] if term}, key=lambda t: (-len(t), t))
            if not terms:
                continue
            pattern = re.compile("|".join(re.escape(term) for term in terms), re.IGNORECASE)
            highlighted = pattern.sub(lambda match: f"<em>{match.group(0)}</em>", raw_text)
            highlights[field] = [highlighted]
        return highlights or None

    def _build_filter(self, condition: dict, dataset_ids: list[str], index_name: str):
        must = []
        must_not = []
        if not self._is_metadata_index(index_name):
            if dataset_ids:
                condition = {**condition, "kb_id": dataset_ids}
        for key, value in (condition or {}).items():
            if value is None:
                continue
            # "exists"/"must_not" were silently dropped store-side while the
            # in-memory matcher honored them — same dict, two answers. Store
            # semantics mirror _matches_condition: "exists" keeps rows that
            # HAVE the field; must_not sub-conditions each reject on match.
            if key == "exists":
                must.append(models.Filter(must_not=[models.IsEmptyCondition(is_empty=models.PayloadField(key=str(value)))]))
                continue
            if key == "must_not":
                if isinstance(value, dict):
                    for sub_key, sub_value in value.items():
                        if sub_key == "exists":
                            # `exists` accepts a single field OR a list of fields
                            # (RFC §5 doc-scoped readers exclude BOTH compile_kwd
                            # AND artifact_group_kind). "must_not exist" = "must be
                            # empty", so each field is its own IsEmpty on `must`;
                            # an absent field is naturally empty (no-op), never an
                            # error. A bare string stays the legacy single-field path.
                            for _field in ([sub_value] if isinstance(sub_value, str) else list(sub_value)):
                                must.append(models.IsEmptyCondition(is_empty=models.PayloadField(key=str(_field))))
                        elif isinstance(sub_value, list):
                            must_not.append(models.FieldCondition(key=sub_key, match=models.MatchAny(any=sub_value)))
                        elif isinstance(sub_value, (str, int, float, bool)):
                            must_not.append(models.FieldCondition(key=sub_key, match=models.MatchValue(value=sub_value)))
                continue
            if key == "available_int":
                if value == 0:
                    must.append(models.FieldCondition(key=key, range=models.Range(lt=1)))
                else:
                    must_not.append(models.FieldCondition(key=key, range=models.Range(lt=1)))
                continue
            if isinstance(value, list):
                must.append(models.FieldCondition(key=key, match=models.MatchAny(any=value)))
            elif isinstance(value, (str, int, float, bool)):
                must.append(models.FieldCondition(key=key, match=models.MatchValue(value=value)))
            else:
                raise Exception(
                    f"Condition `{str(key)}={str(value)}` value type is {str(type(value))}, expected to be int, str or list."
                )
        if not must and not must_not:
            return None
        return models.Filter(must=must or None, must_not=must_not or None)

    def _search_points(self, collection_name: str, dense_expr: MatchDenseExpr, condition: dict, dataset_ids: list[str], with_vectors: bool, limit: int):
        query_filter = self._build_filter(condition, dataset_ids, collection_name)
        extra_options = dense_expr.extra_options or {}
        similarity = extra_options.get("similarity")
        kwargs = {
            "collection_name": collection_name,
            "query": list(dense_expr.embedding_data),
            "using": DENSE_VECTOR_NAME,
            "query_filter": query_filter,
            "limit": limit,
            "with_payload": True,
            "with_vectors": [DENSE_VECTOR_NAME] if with_vectors else False,
        }
        if similarity is not None:
            kwargs["score_threshold"] = similarity
        return self._response_points(self.client.query_points(**kwargs))

    @staticmethod
    def _response_points(query_response: Any):
        return QdrantConnection._get_attr(query_response, "points") or []

    def _query_points_hybrid(
        self,
        collection_name: str,
        dense_expr: MatchDenseExpr,
        sparse_expr: MatchSparseExpr,
        condition: dict,
        dataset_ids: list[str],
        with_vectors: bool,
        limit: int,
    ):
        query_filter = self._build_filter(condition, dataset_ids, collection_name)
        dense_options = dense_expr.extra_options or {}
        dense_similarity = dense_options.get("similarity")
        # ColPali/ColQwen PR hook:
        # route visual late-interaction retrieval through a sibling helper that
        # swaps this dense+sparse RRF prefetch for the multivector query path.
        prefetch = [
            models.Prefetch(
                query=list(dense_expr.embedding_data),
                using=DENSE_VECTOR_NAME,
                filter=query_filter,
                score_threshold=dense_similarity,
                limit=max(limit, dense_expr.topn, 1),
            ),
            models.Prefetch(
                query=self._to_qdrant_sparse_vector(sparse_expr.sparse_data),
                using=SPARSE_VECTOR_NAME,
                filter=query_filter,
                limit=max(limit, sparse_expr.topn, 1),
            ),
        ]
        return self.client.query_points(
            collection_name=collection_name,
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            prefetch=prefetch,
            limit=limit,
            with_payload=True,
            with_vectors=[DENSE_VECTOR_NAME] if with_vectors else False,
        )

    def _query_points_sparse(
        self,
        collection_name: str,
        sparse_expr: MatchSparseExpr,
        condition: dict,
        dataset_ids: list[str],
        with_vectors: bool,
        limit: int,
    ):
        query_filter = self._build_filter(condition, dataset_ids, collection_name)
        return self.client.query_points(
            collection_name=collection_name,
            query=self._to_qdrant_sparse_vector(sparse_expr.sparse_data),
            using=sparse_expr.vector_column_name,
            query_filter=query_filter,
            limit=limit,
            with_payload=True,
            with_vectors=[sparse_expr.vector_column_name] if with_vectors else False,
        )

    def _query_points_multivector(
        self,
        collection_name: str,
        multi_expr: MatchMultiVectorExpr,
        dense_expr: MatchDenseExpr | None,
        sparse_expr: MatchSparseExpr | None,
        condition: dict,
        dataset_ids: list[str],
        with_vectors: bool,
        limit: int,
    ):
        query_filter = self._build_filter(condition, dataset_ids, collection_name)
        # Extract 3-stage cascade + score threshold from extra_options.
        extra = multi_expr.extra_options or {}
        global_vector = extra.get("global_vector")
        global_prefetch_k = int(extra.get("global_prefetch_k", 512) or 512)
        score_threshold = float(extra.get("score_threshold", 0.0) or 0.0)
        # Quantized collections (vision_quantization int8/binary): oversample then
        # rescore the final MaxSim stage against the full-precision vectors to
        # recover accuracy. Inert (search_params=None) when rescore isn't requested,
        # so the quantization='none' path is byte-identical to legacy.
        search_params = (
            models.SearchParams(
                quantization=models.QuantizationSearchParams(
                    rescore=True,
                    oversampling=float(extra.get("oversampling", 2.0) or 2.0),
                )
            )
            if extra.get("rescore")
            else None
        )

        # Stage 1 candidate prefetch (pooled MAX_SIM or dense ANN).
        stage1_prefetch = []
        if dense_expr is not None:
            dense_options = dense_expr.extra_options or {}
            stage1_prefetch.append(
                models.Prefetch(
                    query=list(dense_expr.embedding_data),
                    using=dense_expr.vector_column_name,
                    filter=query_filter,
                    score_threshold=dense_options.get("similarity"),
                    limit=max(limit, dense_expr.topn, 1),
                )
            )
        elif multi_expr.prefetch_vector_name and multi_expr.prefetch_vector is not None:
            prefetch_query = multi_expr.prefetch_vector.tolist() if hasattr(multi_expr.prefetch_vector, "tolist") else multi_expr.prefetch_vector
            stage1_limit = max(limit, multi_expr.prefetch_topn or limit, 1)

            # RC-247 (invariant 262): ask a collection only for vectors its points have. The global vector is a
            # collection-schema property, read fresh on every call; a collection without it gets the 2-stage shape.
            if global_vector is not None and not self.collection_has_vision_global(collection_name):
                if collection_name not in _VISION_GLOBAL_MISSING_WARNED:
                    _VISION_GLOBAL_MISSING_WARNED.add(collection_name)
                    self.logger.warning(
                        "Vision collection %s has no %s vector: 3-stage search falls back to 2 stages for it. "
                        "Re-index its documents into a collection built for 3 stages to use the global vector.",
                        collection_name, VISION_GLOBAL_VECTOR_NAME,
                    )
                global_vector = None

            # 3-stage cascade: wrap stage-1 pooled prefetch inside a global ANN outer prefetch. Only points that
            # hold the global vector can pass it, so the points without it get a plain stage-1 prefetch beside it
            # (disjoint by has_vector; one late MaxSim stage ranks both, so the scores stay comparable).
            if global_vector is not None:
                has_global = models.HasVectorCondition(has_vector=VISION_GLOBAL_VECTOR_NAME)
                stage1_prefetch.append(
                    models.Prefetch(
                        query=prefetch_query,
                        using=multi_expr.prefetch_vector_name,
                        limit=stage1_limit,
                        prefetch=models.Prefetch(
                            query=global_vector,
                            using=VISION_GLOBAL_VECTOR_NAME,
                            filter=models.Filter(must=[query_filter, has_global] if query_filter is not None else [has_global]),
                            limit=max(global_prefetch_k, stage1_limit),
                        ),
                    )
                )
                stage1_prefetch.append(
                    models.Prefetch(
                        query=prefetch_query,
                        using=multi_expr.prefetch_vector_name,
                        filter=models.Filter(
                            must=[query_filter] if query_filter is not None else None,
                            must_not=[has_global],
                        ),
                        limit=stage1_limit,
                    )
                )
            else:
                stage1_prefetch.append(
                    models.Prefetch(
                        query=prefetch_query,
                        using=multi_expr.prefetch_vector_name,
                        filter=query_filter,
                        limit=stage1_limit,
                    )
                )

        if sparse_expr is not None:
            stage1_prefetch.append(
                models.Prefetch(
                    query=self._to_qdrant_sparse_vector(sparse_expr.sparse_data),
                    using=sparse_expr.vector_column_name,
                    filter=query_filter,
                    limit=max(limit, sparse_expr.topn, 1),
                )
            )

        query_vector = multi_expr.query_data.tolist() if hasattr(multi_expr.query_data, "tolist") else multi_expr.query_data
        return self.client.query_points(
            collection_name=collection_name,
            query=query_vector,
            using=multi_expr.column_name,
            prefetch=stage1_prefetch or None,
            limit=limit,
            with_payload=True,
            with_vectors=[multi_expr.column_name] if with_vectors else False,
            score_threshold=score_threshold if score_threshold > 0 else None,
            search_params=search_params,
        )

    def _iter_scroll_points(self, collection_name: str, condition: dict, dataset_ids: list[str], with_vectors: bool):
        q_filter = self._build_filter(condition, dataset_ids, collection_name)
        next_offset = None
        if with_vectors:
            if self._is_vision_index(collection_name):
                vector_spec = [VISION_DENSE_VECTOR_NAME, VISION_LATE_VECTOR_NAME, VISION_GLOBAL_VECTOR_NAME, SPARSE_VECTOR_NAME]
            elif self._is_metadata_index(collection_name):
                vector_spec = [DENSE_VECTOR_NAME]
            else:
                vector_spec = [DENSE_VECTOR_NAME, SPARSE_VECTOR_NAME, TEXT_LEXICAL_VECTOR_NAME]
        else:
            vector_spec = False
        while True:
            scroll_kwargs = {
                "collection_name": collection_name,
                "scroll_filter": q_filter,
                "limit": DEFAULT_SCROLL_BATCH_SIZE,
                "with_payload": True,
                "with_vectors": vector_spec,
            }
            if next_offset is not None:
                scroll_kwargs["offset"] = next_offset
            batch_points, next_offset = self.client.scroll(**scroll_kwargs)
            if not batch_points:
                break
            yield from batch_points
            if next_offset is None:
                break

    def _scroll_points(self, collection_name: str, condition: dict, dataset_ids: list[str], with_vectors: bool):
        return list(self._iter_scroll_points(collection_name, condition, dataset_ids, with_vectors))

    def _collection_dense_size(self, collection_name: str) -> int | None:
        info = self.client.get_collection(collection_name)
        vectors = self._get_attr(info, "config", "params", "vectors")
        if vectors is None:
            return None
        if isinstance(vectors, dict):
            dense = vectors.get(DENSE_VECTOR_NAME)
            if dense is None and vectors:
                dense = next(iter(vectors.values()))
            return self._get_attr(dense, "size")
        return self._get_attr(vectors, "size")

    def _collection_has_sparse_vector(self, collection_name: str, vector_name: str = SPARSE_VECTOR_NAME) -> bool:
        info = self.client.get_collection(collection_name)
        sparse_vectors = self._get_attr(info, "config", "params", "sparse_vectors")
        if isinstance(sparse_vectors, dict):
            return vector_name in sparse_vectors
        return bool(sparse_vectors)

    def _collection_has_text_lexical_vector(self, collection_name: str) -> bool:
        if self._is_vision_index(collection_name) or self._is_metadata_index(collection_name):
            return False
        return self._collection_has_sparse_vector(collection_name, TEXT_LEXICAL_VECTOR_NAME)

    def _assert_text_lexical_ready(self, collection_name: str) -> None:
        """Require compatible schema plus durable completed-generation state."""
        from rag.utils.text_lexical_migration import is_text_lexical_runtime_ready

        if not is_text_lexical_runtime_ready(self.client, collection_name):
            raise RuntimeError(f"Text lexical index is not ready for {collection_name}")

    def _ensure_sparse_schema(self, collection_name: str):
        if self._is_metadata_index(collection_name):
            return
        if self._collection_has_sparse_vector(collection_name):
            return
        self._retry(
            self.client.update_collection,
            collection_name=collection_name,
            sparse_vectors_config={SPARSE_VECTOR_NAME: self._sparse_vector_params()},
        )

    def _ensure_text_indexes(self, collection_name: str):
        if self._is_metadata_index(collection_name):
            return
        for field_name in TEXT_INDEX_FIELDS:
            try:
                self._retry(
                    self.client.create_payload_index,
                    collection_name=collection_name,
                    field_name=field_name,
                    field_schema=self._text_index_params(),
                    wait=True,
                )
            except Exception as error:
                # Invariant 200: a missing text index degrades every text leg, so it is visible (was DEBUG).
                # It does not fail the write that called this.
                self.logger.warning("Payload index %s on %s was not created: %s", field_name, collection_name, error)

    def _filter_index_fields(self, collection_name: str) -> tuple[tuple[str, str], ...]:
        if self._is_metadata_index(collection_name):
            return ()
        if self._is_vision_index(collection_name):
            return VISION_FILTER_INDEX_FIELDS
        return TEXT_FILTER_INDEX_FIELDS

    def ensure_filter_indexes(self, collection_name: str, *, build_timeout: int | None = None) -> tuple[list[str], list[str]]:
        """Create the missing filter payload indexes of *collection_name* (invariant 200).

        Returns (created, failed). A failure is logged at WARNING and does not raise: the index only speeds up
        filtering, the results are the same without it. *build_timeout* (seconds) is for a build on an existing,
        large collection: the request then waits that long, once, instead of the client's short timeout with a
        retry that would send a second build while the first still runs."""
        fields = self._filter_index_fields(collection_name)
        if not fields:
            return [], []
        try:
            existing = set((getattr(self.client.get_collection(collection_name), "payload_schema", None) or {}).keys())
        except Exception as error:
            self.logger.warning("Filter payload indexes on %s were not created: %s", collection_name, error)
            return [], [field for field, _schema in fields]
        created, failed = [], []
        for field_name, schema_name in fields:
            if field_name in existing:
                continue
            request = {"collection_name": collection_name, "field_name": field_name,
                       "field_schema": getattr(models.PayloadSchemaType, schema_name), "wait": True}
            try:
                if build_timeout is None:
                    self._retry(self.client.create_payload_index, **request)
                else:
                    self.client.create_payload_index(**request, timeout=build_timeout)
                created.append(field_name)
            except Exception as error:
                self.logger.warning("Filter payload index %s on %s was not created: %s", field_name, collection_name, error)
                failed.append(field_name)
        return created, failed

    def _ensure_text_lexical_marker_index(self, collection_name: str):
        if self._is_vision_index(collection_name) or self._is_metadata_index(collection_name):
            return
        self._retry(
            self.client.create_payload_index,
            collection_name=collection_name,
            field_name=TEXT_LEXICAL_GENERATION_FIELD,
            field_schema=models.PayloadSchemaType.KEYWORD,
            wait=True,
        )

    def _make_point(self, collection_name: str, row: dict, dataset_id: str, *, include_text_lexical: bool = True):
        assert "_id" not in row
        assert "id" in row
        payload = copy.deepcopy(row)
        payload["kb_id"] = dataset_id
        if not self._is_metadata_index(collection_name):
            payload.setdefault("available_int", 1)
        point_id = payload.get("id")
        storage_point_id = self._to_qdrant_point_id(point_id)
        vision_dense_vector, vision_late_vector, vision_global_vector = self._extract_vision_vectors(payload)
        vector_field, dense_vector = self._extract_dense_vector(payload)
        sparse_vector = self._extract_sparse_vector(payload)
        if self._is_vision_index(collection_name):
            if vision_dense_vector is None or vision_late_vector is None:
                raise ValueError(f"{point_id}:missing_vision_vector")
            vector = {
                VISION_DENSE_VECTOR_NAME: vision_dense_vector.tolist() if hasattr(vision_dense_vector, "tolist") else vision_dense_vector,
                VISION_LATE_VECTOR_NAME: vision_late_vector.tolist() if hasattr(vision_late_vector, "tolist") else vision_late_vector,
                SPARSE_VECTOR_NAME: self._to_qdrant_sparse_vector(sparse_vector),
            }
            if vision_global_vector is not None:
                vector[VISION_GLOBAL_VECTOR_NAME] = (
                    vision_global_vector.tolist() if hasattr(vision_global_vector, "tolist") else vision_global_vector
                )
            return point_id, VISION_DENSE_VECTOR_FIELD, models.PointStruct(id=storage_point_id, vector=vector, payload=payload)
        if not self._is_metadata_index(collection_name) and is_chunk_row(payload) and not row_has_evidence_text(payload):
            # PB-3: a tokenized chunk without evidence text carries no text similarity vectors
            # (no dense, sparse or text_lexical); a writer that attached one embedded no text.
            if dense_vector is not None or sparse_vector is not None:
                raise ValueError(f"{point_id}:unexpected_text_vector")
            if include_text_lexical:
                payload[TEXT_LEXICAL_GENERATION_FIELD] = TEXT_LEXICAL_GENERATION
            return point_id, vector_field, models.PointStruct(id=storage_point_id, vector={}, payload=payload)
        if dense_vector is None:
            if self._is_metadata_index(collection_name):
                dense_vector = self._metadata_vector()
            elif is_vectorless_bookkeeping_row(payload):
                # Bookkeeping rows (GraphRAG checkpoints, deletion markers, build
                # watermarks, dataset-graph meta, wiki map state) are vector-less
                # and stored with available_int=0 (never retrieved). Qdrant requires a
                # vector per point, so persist a zero dense vector sized to the
                # collection. ES/Infinity store them vector-less, which is why this
                # branch is Qdrant-only. Any OTHER vector-less chunk (entity,
                # relation, real content) still raises — that guard catches
                # embedding bugs and must not be softened.
                size = self._collection_dense_size(collection_name)
                if not size:
                    raise ValueError(f"{point_id}:missing_dense_vector")
                dense_vector = [0.0] * size
            else:
                raise ValueError(f"{point_id}:missing_dense_vector")
        # ColPali/ColQwen PR hook:
        # extend this vector builder with page/image vectors instead of replacing
        # the primary dense text vector branch.
        vector = {DENSE_VECTOR_NAME: list(dense_vector)} if self._is_metadata_index(collection_name) else self._default_named_vectors(dense_vector, sparse_vector)
        if include_text_lexical and not self._is_metadata_index(collection_name):
            vector[TEXT_LEXICAL_VECTOR_NAME] = self._to_qdrant_sparse_vector(build_text_lexical_vector(payload))
            payload[TEXT_LEXICAL_GENERATION_FIELD] = TEXT_LEXICAL_GENERATION
        return point_id, vector_field, models.PointStruct(id=storage_point_id, vector=vector, payload=payload)

    def _point_to_hit(self, point: Any, requested_vector_field: str | None, text_expr: MatchTextExpr | None, highlight_fields: list[str], rank_feature: dict | None = None):
        payload = self._extract_payload(point)
        point_id = self._extract_point_id(point)
        vectors = self._extract_vectors(point)
        dense_vector = None
        if isinstance(vectors, dict):
            dense_vector = vectors.get(DENSE_VECTOR_NAME) or vectors.get(VISION_DENSE_VECTOR_NAME)
        elif vectors is not None:
            dense_vector = vectors
        # ColPali/ColQwen PR hook:
        # map additional named vectors or page-level multivector summaries back
        # into response fields here when visual retrieval starts returning them.
        score = self._extract_point_score(point)
        score += self._rank_feature_score(payload, rank_feature)
        source = self._payload_with_vector_alias(payload, requested_vector_field, dense_vector, score)
        highlight = self._highlight_hit(source, highlight_fields, self._query_terms(text_expr)[1])
        hit = {"_id": point_id, "_score": score, "_source": source}
        if highlight:
            hit["highlight"] = highlight
        return hit

    def _aggregate_hits(self, hits: list[dict], agg_fields: list[str] | None):
        if not agg_fields:
            return None
        aggregations = {}
        for field in agg_fields:
            buckets = {}
            for hit in hits:
                value = hit["_source"].get(field)
                values = value if isinstance(value, list) else [value]
                for item in values:
                    if item in (None, ""):
                        continue
                    buckets[item] = buckets.get(item, 0) + 1
            aggregations[f"aggs_{field}"] = {
                "buckets": [{"key": key, "doc_count": count} for key, count in sorted(buckets.items(), key=lambda item: (-item[1], item[0]))]
            }
        return aggregations

    def _retry(self, func, *args, **kwargs):
        last_error = None
        for _ in range(ATTEMPT_TIME):
            try:
                return func(*args, **kwargs)
            except Exception as error:
                last_error = error
                self.logger.warning(f"Qdrant request failed: {error}")
                time.sleep(1)
                continue
        raise last_error

    def db_type(self) -> str:
        return "qdrant"

    def health(self) -> dict:
        info = self._retry(self.client.get_collections)
        collections = self._get_attr(info, "collections") or []
        return {
            "type": "qdrant",
            "status": "green",
            "url": self.url,
            "collections": len(collections),
        }

    def list_collection_names(self) -> list[str]:
        """RC-267: every collection name, strictly (an error propagates; a dataset delete or the generation sweep
        must not read a failed listing as "nothing to drop")."""
        info = self._retry(self.client.get_collections)
        return [self._get_attr(c, "name") for c in (self._get_attr(info, "collections") or [])]

    def get_cluster_stats(self):
        stats = self.health()
        stats["cluster_name"] = "qdrant"
        return stats

    def create_idx(self, index_name: str, dataset_id: str, vector_size: int, parser_id: str = None):
        from rag.utils.text_lexical_migration import TextLexicalMigrator, is_text_lexical_runtime_ready

        if self.index_exist(index_name, dataset_id):
            current_size = self._collection_dense_size(index_name)
            if current_size is not None and current_size != vector_size:
                raise Exception(
                    f"Qdrant collection {index_name} already exists with dense size {current_size}, but {vector_size} was requested."
                )
            if not self._collection_has_text_lexical_vector(index_name):
                raise RuntimeError(f"Text lexical migration is required for existing collection {index_name}")
            migrator = TextLexicalMigrator(self.client, index_name)
            if migrator.has_resumable_empty_collection_creation():
                migrator.ensure_schema()
                self._ensure_sparse_schema(index_name)
                self._ensure_text_indexes(index_name)
                self.ensure_filter_indexes(index_name)  # invariant 200: still an empty, new collection
                migrator.initialize_empty_collection()
                return True
            if not is_text_lexical_runtime_ready(self.client, index_name):
                # Existing collections must go through the explicit offline
                # migration.  In particular, do not add payload indexes or any
                # sparse schema here and accidentally make legacy data appear
                # query-ready.
                raise RuntimeError(f"Text lexical migration is required for existing collection {index_name}")
            self._ensure_sparse_schema(index_name)
            self._ensure_text_indexes(index_name)
            return True
        migrator = TextLexicalMigrator(self.client, index_name)
        migrator.begin_empty_collection_creation()
        created = self._retry(
            self.client.create_collection,
            collection_name=index_name,
            vectors_config=self._named_vectors_config(vector_size),
            sparse_vectors_config={
                SPARSE_VECTOR_NAME: self._sparse_vector_params(),
                TEXT_LEXICAL_VECTOR_NAME: self._sparse_vector_params(),
            },
            on_disk_payload=True,
        )
        self._ensure_text_indexes(index_name)
        self._ensure_text_lexical_marker_index(index_name)
        self.ensure_filter_indexes(index_name)  # invariant 200
        TextLexicalMigrator(self.client, index_name).initialize_empty_collection()
        return created

    def create_doc_meta_idx(self, index_name: str):
        if self.index_exist(index_name, ""):
            return True
        return self._retry(
            self.client.create_collection,
            collection_name=index_name,
            vectors_config=self._named_vectors_config(METADATA_VECTOR_SIZE),
            on_disk_payload=True,
        )

    def _vision_schema_matches(self, index_name: str, global_vector_size: int = 0, dense_vector_size: int = 0, late_vector_size: int = 0) -> bool:
        """Check if existing vision collection has multivector config on both named vectors.
        When ``global_vector_size > 0``, also verifies the global single-dense vector exists.
        Fork (F-SET-17): when sizes are given, a collection of another vision model's
        dimensions does not match (it was silently reused before)."""
        # A read error propagates (aftermath P1): reported as False it failed the document as a "stale
        # schema" with advice to drop the collection.
        info = self.client.get_collection(index_name)
        vectors = self._get_attr(info, "config", "params", "vectors")
        if not isinstance(vectors, dict):
            return False
        for name, wanted_size in ((VISION_DENSE_VECTOR_NAME, dense_vector_size), (VISION_LATE_VECTOR_NAME, late_vector_size)):
            vec_cfg = vectors.get(name)
            if vec_cfg is None:
                return False
            mv_cfg = self._get_attr(vec_cfg, "multivector_config")
            if mv_cfg is None:
                return False
            if wanted_size and self._get_attr(vec_cfg, "size") != wanted_size:
                return False
        if global_vector_size > 0 and VISION_GLOBAL_VECTOR_NAME not in vectors:
            return False
        return True

    def create_vision_idx(self, index_name: str, dense_vector_size: int, late_vector_size: int, global_vector_size: int = 0, quantization: str = "none"):
        if self.index_exist(index_name, ""):
            if self._vision_schema_matches(index_name, global_vector_size=global_vector_size, dense_vector_size=dense_vector_size, late_vector_size=late_vector_size):
                return True
            self.logger.warning(
                "Vision collection %s has a stale schema (missing multivector config, or vector sizes of another "
                "vision model than %s/%s). "
                "Drop and recreate the collection, then re-index your vision-enabled "
                "documents to repopulate it with the current schema. "
                "Skipping automatic deletion to avoid data loss.",
                index_name,
                dense_vector_size,
                late_vector_size,
            )
            return False
        created = self._retry(
            self.client.create_collection,
            collection_name=index_name,
            vectors_config=self._vision_vectors_config(dense_vector_size, late_vector_size, global_vector_size=global_vector_size, quantization=quantization),
            sparse_vectors_config={SPARSE_VECTOR_NAME: self._sparse_vector_params()},
            on_disk_payload=True,
        )
        if created:
            self.ensure_filter_indexes(index_name)  # invariant 200
        return created

    def set_vision_quantization(self, index_name: str, mode: str) -> None:
        """Change vision multivector quantization on an EXISTING collection in place.

        Qdrant rebuilds the quantized index from the stored full-precision vectors,
        so NO re-embedding / re-ingestion is needed. Fully reversible
        (none<->int8<->binary): the originals are always retained for rescore, so
        going back to 'none' just disables the quantized index.

        RC-357 (invariant 292, S2): ONE ``update_collection`` call, no existence pre-check and no retry; an error
        (a 404 included) propagates. The only caller is the converge step, which strict-reads the collection after
        every write (``vision_quantization_state``); a retried write would only add a delayed duplicate.
        """
        quant = self._vision_quantization_config(mode)
        quant_diff = quant if quant is not None else models.Disabled.DISABLED
        diff = models.VectorParamsDiff(quantization_config=quant_diff, on_disk=mode != "none")
        self.client.update_collection(
            collection_name=index_name,
            vectors_config={
                VISION_DENSE_VECTOR_NAME: diff,
                VISION_LATE_VECTOR_NAME: diff,
            },
        )

    @classmethod
    def _vision_quantization_mode(cls, quant) -> str | None:
        """RC-357: the mode a vector's quantization config names, or None for a config this code does not write
        (product, a non-int8 scalar, a multi-bit binary). Fields this code does not set (quantile, always_ram) are not
        compared: the mode is what the dataset row names."""
        if quant is None:
            return "none"
        scalar = cls._get_attr(quant, "scalar")
        if scalar is not None:
            scalar_type = cls._get_attr(scalar, "type")
            return "int8" if getattr(scalar_type, "value", scalar_type) == "int8" else None
        binary = cls._get_attr(quant, "binary")
        if binary is not None:
            encoding = cls._get_attr(binary, "encoding")
            return "binary" if getattr(encoding, "value", encoding) in (None, "one_bit") else None
        return None

    def vision_quantization_state(self, index_name: str) -> str | None:
        """RC-357 (invariant 292): strict read of a vision collection's quantization mode, for the converge step.

        ONE ``get_collection`` call. ``None`` only on a 404 (the collection does not exist); any other error raises
        (never read as absent). Per vector (``vision_dense``, ``vision_late``) the EFFECTIVE config is the vector's own,
        else the collection-level one; a vector whose effective config is a non-null collection-level config makes the
        result ``"unknown-collection-level"`` (a per-vector write cannot fix it). ``on_disk`` (``None`` read as false)
        must equal ``mode != "none"``. Both vectors agree and match -> that mode; otherwise ``"mismatch"``, which equals
        no row mode, so the converge step writes."""
        from qdrant_client.http.exceptions import UnexpectedResponse

        try:
            info = self.client.get_collection(collection_name=index_name)
        except UnexpectedResponse as error:
            if error.status_code == 404:
                return None
            raise
        vectors = self._get_attr(info, "config", "params", "vectors")
        collection_quant = self._get_attr(info, "config", "quantization_config")
        if not isinstance(vectors, dict):
            return "mismatch"
        own = {}
        for name in (VISION_DENSE_VECTOR_NAME, VISION_LATE_VECTOR_NAME):
            if name not in vectors:
                return "mismatch"
            own[name] = self._get_attr(vectors[name], "quantization_config")
            if own[name] is None and collection_quant is not None:
                return "unknown-collection-level"
        modes = set()
        for name in (VISION_DENSE_VECTOR_NAME, VISION_LATE_VECTOR_NAME):
            mode = self._vision_quantization_mode(own[name])
            if mode is None or bool(self._get_attr(vectors[name], "on_disk")) != (mode != "none"):
                return "mismatch"
            modes.add(mode)
        return modes.pop() if len(modes) == 1 else "mismatch"

    def vision_collection_state(self, index_name: str) -> dict | None:
        """Strict read of a vision collection (RC-247, invariant 262): None when it does not exist, else
        ``{"global_vector": bool, "points": int}`` with an exact count. A read error raises; it is never read as
        "absent" (``index_exist`` answers False on an error)."""
        if not self._is_vision_index(index_name):
            raise ValueError(f"{index_name} is not a vision collection")
        if not self._retry(self.client.collection_exists, collection_name=index_name):
            return None
        has_global = self._retry(self.collection_has_vision_global, index_name)
        count = self._retry(self.client.count, collection_name=index_name, exact=True).count
        return {"global_vector": bool(has_global), "points": int(count or 0)}

    def count_points_exact(self, collection_name: str, kb_id: str | None = None) -> int:
        """RC-267 (V5/N-E): ONE exact count, no retry (the caller bounds it by a wall-clock deadline under the dataset
        row lock). ``kb_id`` filters by the payload field (the legacy tenant-wide collection). Only a 404 means "absent"
        (0); every other error propagates and refuses the caller's change."""
        from qdrant_client.http.exceptions import UnexpectedResponse

        count_filter = None
        if kb_id is not None:
            count_filter = models.Filter(must=[models.FieldCondition(key="kb_id", match=models.MatchValue(value=str(kb_id)))])
        try:
            return int(self.client.count(collection_name=collection_name, count_filter=count_filter, exact=True).count or 0)
        except UnexpectedResponse as error:
            if error.status_code == 404:
                return 0
            raise

    def drop_vision_collection(self, collection_name: str) -> bool:
        """RC-267 (sol r1 F-A): drop one per-dataset vision collection strictly. A 404 on the delete means "already
        gone"; any other error propagates; the result is confirmed by a strict existence read (an error raises, never
        "absent"). ``True`` only when the collection is gone."""
        from qdrant_client.http.exceptions import UnexpectedResponse

        if not self._is_vision_index(collection_name):
            raise ValueError(f"{collection_name} is not a vision collection")
        try:
            self.client.delete_collection(collection_name=collection_name)
        except UnexpectedResponse as error:
            if error.status_code != 404:
                raise
        return not bool(self.client.collection_exists(collection_name=collection_name))

    def collection_has_vision_global(self, collection_name: str) -> bool:
        """Whether a collection's schema holds the 3-stage global vector. Read on every call, never cached: a
        collection can be recreated under the same name with another schema (RC-247)."""
        info = self.client.get_collection(collection_name)
        vectors = self._get_attr(info, "config", "params", "vectors")
        return isinstance(vectors, dict) and VISION_GLOBAL_VECTOR_NAME in vectors

    def drop_vision_idx_if_empty(self, index_name: str) -> bool:
        """Drop a vision collection that holds no points, so the next ingest recreates it
        with the dataset's current vision schema (F-SET-17). Returns False when it does not
        exist; raises when it still holds points (data is never dropped here)."""
        if not self._is_vision_index(index_name):
            raise ValueError(f"{index_name} is not a vision collection")
        if not self.index_exist(index_name):
            return False
        count = self._retry(self.client.count, collection_name=index_name, exact=True).count
        if count:
            raise ValueError(f"vision collection {index_name} still holds {count} point(s); delete them or re-parse first")
        self._retry(self.client.delete_collection, collection_name=index_name)
        return True

    def delete_sparse_vectors_by_kb(self, index_name: str, kb_id: str) -> int:
        """Delete the sparse vector from all points in a vision collection that belong to a given kb_id.

        Returns the number of points affected.
        """
        if not self.index_exist(index_name):
            return 0
        # Scroll through all points matching kb_id and delete their sparse vectors.
        scroll_filter = models.Filter(
            must=[models.FieldCondition(key="kb_id", match=models.MatchValue(value=kb_id))]
        )
        point_ids = []
        next_offset = None
        while True:
            scroll_kwargs = {
                "collection_name": index_name,
                "scroll_filter": scroll_filter,
                "limit": 500,
                "with_payload": False,
                "with_vectors": False,
            }
            if next_offset is not None:
                scroll_kwargs["offset"] = next_offset
            batch, next_offset = self._retry(self.client.scroll, **scroll_kwargs)
            point_ids.extend(p.id for p in batch)
            if next_offset is None:
                break
        if not point_ids:
            return 0
        for offset in range(0, len(point_ids), 500):
            self._retry(
                self.client.delete_vectors,
                collection_name=index_name,
                vectors=[SPARSE_VECTOR_NAME],
                points=models.PointIdsList(points=point_ids[offset : offset + 500]),
                wait=True,
            )
        self.logger.info("Deleted sparse vectors from %d points in %s for kb_id=%s", len(point_ids), index_name, kb_id)
        return len(point_ids)

    def delete_idx(self, index_name: str, dataset_id: str):
        if len(dataset_id) > 0:
            return
        if not self._is_vision_index(index_name) and not self._is_metadata_index(index_name):
            from rag.utils.text_lexical_migration import TextLexicalMigrator

            migrator = TextLexicalMigrator(self.client, index_name)
            migrator.begin_collection_deletion()
            exists = bool(self._retry(self.client.collection_exists, collection_name=index_name))
            if exists:
                self._retry(self.client.delete_collection, collection_name=index_name)
            migrator.clear_state_after_collection_delete()
            return True
        # Invariant 318 (C3-F5, F71): a failed probe raises; None means the collection is genuinely absent.
        if not self.index_exist_strict(index_name, dataset_id):
            return
        try:
            self._retry(self.client.delete_collection, collection_name=index_name)
            return True
        except Exception:
            self.logger.exception("QdrantConnection.delete_idx error %s" % index_name)
            return False

    def _collection_exists_strict(self, index_name: str) -> bool:
        """Invariant 315 (RC-464): the existence check that raises. A missing collection is False; a failed check
        (both retry attempts) raises, so a caller cannot read an unreachable store as "no rows"."""
        return bool(self._retry(self.client.collection_exists, collection_name=index_name))

    def index_exist_strict(self, index_name: str, dataset_id: str = None) -> bool:
        """Invariant 318 (C3-F5): the raising probe for guarded deletes."""
        return self._collection_exists_strict(index_name)

    def index_exist(self, index_name: str, dataset_id: str = None) -> bool:
        try:
            return self._collection_exists_strict(index_name)
        except Exception as error:
            self.logger.exception(error)
            return False

    @staticmethod
    def _is_missing_collection(error: Exception) -> bool:
        """A 404 (REST) or NOT_FOUND (gRPC) from a by-id read: the collection does not exist. A missing point id is
        an empty result, not an error."""
        if getattr(error, "status_code", None) == 404:
            return True
        code = getattr(error, "code", None)
        return callable(code) and getattr(code(), "name", None) == "NOT_FOUND"

    def get(self, data_id: str, index_name: str, dataset_ids: list[str]) -> dict | None:
        def retrieve():
            try:
                return self.client.retrieve(
                    collection_name=index_name,
                    ids=[self._to_qdrant_point_id(data_id)],
                    with_payload=True,
                    # Vision collections have no ordinary `dense` vector. This
                    # generic identity API returns their payload; callers needing
                    # late vectors use retrieve_vision_vectors explicitly.
                    with_vectors=False if self._is_vision_index(index_name) else [DENSE_VECTOR_NAME],
                )
            except Exception as error:
                # invariant 204: a missing collection is "not found" (None), as on ES, OB and GaussDB, and is not
                # retried; every other error is retried and raised.
                if self._is_missing_collection(error):
                    return []
                raise

        try:
            records = self._retry(retrieve)
            if not records:
                return None
            point = records[0]
            vector_field = None
            if not self._is_metadata_index(index_name):
                dense_size = len((self._extract_vectors(point) or {}).get(DENSE_VECTOR_NAME, [])) if isinstance(self._extract_vectors(point), dict) else None
                if dense_size:
                    vector_field = dense_vector_field_name(dense_size)
            doc = self._point_to_hit(point, vector_field, None, [])
            doc_source = doc["_source"]
            doc_source["id"] = self._extract_point_id(point)
            return doc_source
        except Exception as error:
            self.logger.exception(f"QdrantConnection.get({data_id}) got exception")
            raise error

    def retrieve_vision_vectors(self, point_ids: list[str], index_name: str) -> dict[str, dict]:
        """Retrieve vision_late multivectors for specific point IDs.

        Returns {point_id: {"vision_late": np.ndarray, ...}} for each found point.
        Used by patch grounding to compute per-patch relevance scores at query time.
        """
        if not point_ids or not self.index_exist(index_name, ""):
            return {}
        try:
            records = self._retry(
                self.client.retrieve,
                collection_name=index_name,
                ids=[self._to_qdrant_point_id(pid) for pid in point_ids],
                with_payload=True,
                with_vectors=[VISION_LATE_VECTOR_NAME],
            )
        except Exception:
            self.logger.exception("retrieve_vision_vectors failed for %s", index_name)
            return {}
        result = {}
        for point in records:
            pid = self._extract_point_id(point)
            vectors = self._extract_vectors(point) or {}
            late = vectors.get(VISION_LATE_VECTOR_NAME)
            if late is not None:
                result[pid] = {"vision_late": late}
        return result

    # Fields that must NEVER be written/removed through the field-scoped payload
    # path: identity keys (would re-home a point) and vector-shaped keys (a later
    # update()/_make_point pops these into named vectors). VECTOR_FIELD_RE only
    # matches q_N_vec, so the named vision/text vectors + a "_vec" catch-all are
    # listed explicitly (RFC §9: payload-only, never a vector touch).
    _UNSAFE_PAYLOAD_KEYS = frozenset({
        "id", "kb_id", "doc_id",
        SPARSE_VECTOR_FIELD,
        DENSE_VECTOR_NAME, SPARSE_VECTOR_NAME, TEXT_LEXICAL_VECTOR_NAME,
        VISION_DENSE_VECTOR_NAME, VISION_GLOBAL_VECTOR_NAME, VISION_LATE_VECTOR_NAME,
        VISION_DENSE_VECTOR_FIELD, VISION_GLOBAL_VECTOR_FIELD, VISION_LATE_VECTOR_FIELD,
    })

    def _reject_unsafe_payload_keys(self, keys) -> None:
        for key in keys:
            if key in self._UNSAFE_PAYLOAD_KEYS or VECTOR_FIELD_RE.fullmatch(str(key)) or str(key).endswith("_vec"):
                raise ValueError(f"{key}: identity/vector-shaped key cannot be written through the field-scoped payload path (RFC §9)")

    def _fetch_scoped_payload(self, index_name: str, knowledgebase_id: str, point_id: str, expect_doc_id: str):
        """Retrieve ONE point's payload (no vectors) and refuse unless it belongs to
        the expected (kb_id, doc_id). Returns (storage_id, payload) or (storage_id, None)."""
        storage_id = self._to_qdrant_point_id(point_id)
        records = self._retry(
            self.client.retrieve,
            collection_name=index_name,
            ids=[storage_id],
            with_payload=True,
            with_vectors=False,
        )
        if not records:
            return storage_id, None
        payload = self._extract_payload(records[0]) or {}
        # KB scope is mandatory: the legacy tenant-wide vision collection holds
        # multiple KBs' points, so a matching doc_id alone is not enough.
        if str(payload.get("kb_id")) != str(knowledgebase_id) or payload.get("doc_id") != expect_doc_id:
            return storage_id, None
        return storage_id, payload

    def set_payload_fields(self, index_name: str, knowledgebase_id: str, point_id: str, fields: dict, expect_doc_id: str):
        """Validated field-scoped PAYLOAD write (RFC §9). Qdrant ``set_payload``
        MERGES the given keys and leaves all named vectors intact — it is not
        ``update()`` (full ``overwrite_payload`` + vector re-derive) and not
        ``upsert``. Refuses (returns None) an unscoped write (empty kb/doc), a
        cross-(kb,doc) point, or a missing point. Returns the prior values as
        ``{"present": {...}, "missing": [...]}`` so a caller can restore exactly
        (set present, delete missing) — never a full-point restore."""
        if not fields:
            return None
        if not knowledgebase_id or not expect_doc_id:
            return None
        self._reject_unsafe_payload_keys(fields.keys())
        self._assert_text_lexical_writable(index_name)
        storage_id, payload = self._fetch_scoped_payload(index_name, knowledgebase_id, point_id, expect_doc_id)
        if payload is None:
            return None
        prior = {"present": {k: payload[k] for k in fields if k in payload}, "missing": [k for k in fields if k not in payload]}
        self._retry(self.client.set_payload, collection_name=index_name, points=[storage_id], payload=dict(fields), wait=True)
        return prior

    def delete_payload_fields(self, index_name: str, knowledgebase_id: str, point_id: str, keys: list, expect_doc_id: str) -> bool:
        """Validated field-scoped payload DELETE (RFC §9): remove ``keys`` from one
        point after the same-(kb,doc) check. Used to restore a prior-missing field
        and by remint-GC. Refuses (False) an unscoped/cross-doc/missing point."""
        if not keys:
            return False
        if not knowledgebase_id or not expect_doc_id:
            return False
        self._reject_unsafe_payload_keys(keys)
        self._assert_text_lexical_writable(index_name)
        storage_id, payload = self._fetch_scoped_payload(index_name, knowledgebase_id, point_id, expect_doc_id)
        if payload is None:
            return False
        self._retry(self.client.delete_payload, collection_name=index_name, points=[storage_id], keys=list(keys), wait=True)
        return True

    def get_points_payloads(self, point_ids: list[str], index_names: list[str]) -> dict[str, dict]:
        """Fetch payloads (no vectors) for specific points across vision collections.

        Visual-graph neighbor expansion resolves edge endpoints back to
        candidate payloads with this; a point found in an earlier collection
        is not re-fetched from later ones.
        """
        out: dict[str, dict] = {}
        remaining = list(dict.fromkeys(str(pid) for pid in point_ids if pid))
        for index_name in index_names:
            if not remaining or not self.index_exist(index_name, ""):
                continue
            try:
                records = self._retry(
                    self.client.retrieve,
                    collection_name=index_name,
                    ids=[self._to_qdrant_point_id(pid) for pid in remaining],
                    with_payload=True,
                    with_vectors=False,
                )
            except Exception:
                self.logger.exception("get_points_payloads failed for %s", index_name)
                continue
            for point in records:
                pid = str(self._extract_point_id(point))
                payload = dict(self._extract_payload(point) or {})
                payload.setdefault("id", pid)
                out[pid] = payload
            remaining = [pid for pid in remaining if pid not in out]
        return out

    def search(
        self,
        select_fields: list[str],
        highlight_fields: list[str],
        condition: dict,
        match_expressions: list[MatchExpr],
        order_by: OrderByExpr,
        offset: int,
        limit: int,
        index_names: str | list[str],
        knowledgebase_ids: list[str],
        agg_fields: list[str] | None = None,
        rank_feature: dict | None = None,
    ):
        if isinstance(index_names, str):
            index_names = index_names.split(",")
        assert isinstance(index_names, list) and len(index_names) > 0
        assert "_id" not in condition

        # Invariant 315 (RC-464): a failed existence check raises here. Through the swallowing index_exist it read as
        # "no collection", so an outage returned an empty result that scan-then-delete callers acted on.
        existing_indexes = [index_name for index_name in index_names if self._collection_exists_strict(index_name)]
        lexical_expr = next(
            (
                expr
                for expr in match_expressions
                if isinstance(expr, MatchSparseExpr) and expr.vector_column_name == TEXT_LEXICAL_VECTOR_NAME
            ),
            None,
        )
        if lexical_expr is not None and len(existing_indexes) != len(index_names):
            missing_indexes = [index_name for index_name in index_names if index_name not in existing_indexes]
            raise RuntimeError(f"Text lexical search requires every requested collection; missing: {missing_indexes}")
        if not existing_indexes:
            return self._empty_response(agg_fields)

        dense_expr = next((expr for expr in match_expressions if isinstance(expr, MatchDenseExpr)), None)
        multivector_expr = next((expr for expr in match_expressions if isinstance(expr, MatchMultiVectorExpr)), None)
        sparse_expr = next((expr for expr in match_expressions if isinstance(expr, MatchSparseExpr)), None)
        text_expr = next((expr for expr in match_expressions if isinstance(expr, MatchTextExpr)), None)
        fusion_expr = next((expr for expr in match_expressions if isinstance(expr, FusionExpr)), None)
        requested_vector_field = self._requested_vector_field(select_fields)
        need_vectors = requested_vector_field is not None

        if sparse_expr is not None and sparse_expr.vector_column_name == TEXT_LEXICAL_VECTOR_NAME:
            invalid_indexes = [name for name in existing_indexes if self._is_vision_index(name) or self._is_metadata_index(name)]
            if invalid_indexes:
                raise ValueError(f"{TEXT_LEXICAL_VECTOR_NAME} is only valid for ordinary text collections: {invalid_indexes}")
            for index_name in existing_indexes:
                if not self._collection_has_text_lexical_vector(index_name):
                    raise RuntimeError(f"Text lexical index is not ready for collection: {index_name}")
                self._assert_text_lexical_ready(index_name)

        all_hits = []
        original_condition = condition
        for index_name in existing_indexes:
            condition = original_condition
            if self._is_vision_index(index_name) and any(expr is not None for expr in (multivector_expr, dense_expr, sparse_expr, text_expr)):
                # Context images remain fetchable by identity for grounding and
                # document navigation, but cannot compete as answer evidence.
                condition = {**condition, "must_not": {**condition.get("must_not", {}), "vision_context_only_b": True}}
            if multivector_expr is not None:
                query_limit = max(limit + offset, multivector_expr.topn, dense_expr.topn if dense_expr else 0, sparse_expr.topn if sparse_expr else 0, 1)
                if sparse_expr is not None and not self._is_metadata_index(index_name):
                    self._ensure_sparse_schema(index_name)
                points = self._response_points(
                    self._retry(
                        self._query_points_multivector,
                        index_name,
                        multivector_expr,
                        dense_expr,
                        sparse_expr,
                        condition,
                        knowledgebase_ids,
                        need_vectors,
                        query_limit,
                    )
                )
                full_condition = {
                    **condition,
                    **(
                        {"kb_id": knowledgebase_ids}
                        if not self._is_metadata_index(index_name) and knowledgebase_ids
                        else {}
                    ),
                }
                index_hits = [
                    self._point_to_hit(point, requested_vector_field, text_expr, highlight_fields, rank_feature=rank_feature)
                    for point in points
                    if self._matches_condition(
                        self._extract_point_id(point),
                        self._extract_payload(point),
                        full_condition,
                    )
                ]
            elif dense_expr is not None:
                query_limit = max(limit + offset, dense_expr.topn, sparse_expr.topn if sparse_expr else 0, fusion_expr.topn if fusion_expr else 0, 1)
                if sparse_expr is not None and not self._is_metadata_index(index_name):
                    if sparse_expr.vector_column_name == SPARSE_VECTOR_NAME:
                        self._ensure_sparse_schema(index_name)
                        self._ensure_text_indexes(index_name)
                    points = self._response_points(
                        self._retry(
                            self._query_points_hybrid,
                            index_name,
                            dense_expr,
                            sparse_expr,
                            condition,
                            knowledgebase_ids,
                            need_vectors,
                            query_limit,
                        )
                    )
                else:
                    points = self._retry(
                        self._search_points,
                        index_name,
                        dense_expr,
                        condition,
                        knowledgebase_ids,
                        need_vectors,
                        query_limit,
                    )
                full_condition = {
                    **condition,
                    **(
                        {"kb_id": knowledgebase_ids}
                        if not self._is_metadata_index(index_name) and knowledgebase_ids
                        else {}
                    ),
                }
                index_hits = [
                    self._point_to_hit(point, requested_vector_field, text_expr, highlight_fields, rank_feature=rank_feature)
                    for point in points
                    if self._matches_condition(
                        self._extract_point_id(point),
                        self._extract_payload(point),
                        full_condition,
                    )
                ]
            elif sparse_expr is not None:
                query_limit = max(limit + offset, sparse_expr.topn, 1)
                if sparse_expr.vector_column_name == SPARSE_VECTOR_NAME and not self._is_metadata_index(index_name):
                    self._ensure_sparse_schema(index_name)
                points = self._response_points(
                    self._retry(
                        self._query_points_sparse,
                        index_name,
                        sparse_expr,
                        condition,
                        knowledgebase_ids,
                        need_vectors,
                        query_limit,
                    )
                )
                full_condition = {**condition, **({"kb_id": knowledgebase_ids} if not self._is_metadata_index(index_name) and knowledgebase_ids else {})}
                index_hits = [
                    self._point_to_hit(point, requested_vector_field, text_expr, highlight_fields, rank_feature=rank_feature)
                    for point in points
                    if self._matches_condition(
                        self._extract_point_id(point),
                        self._extract_payload(point),
                        full_condition,
                    )
                ]
                index_hits = sorted(index_hits, key=lambda hit: hit.get("_score", 0.0), reverse=True)
            else:
                points = self._retry(self._scroll_points, index_name, condition, knowledgebase_ids, need_vectors)
                index_hits = []
                for point in points:
                    payload = self._extract_payload(point)
                    point_id = self._extract_point_id(point)
                    full_condition = {**condition, **({"kb_id": knowledgebase_ids} if not self._is_metadata_index(index_name) and knowledgebase_ids else {})}
                    if not self._matches_condition(point_id, payload, full_condition):
                        continue
                    score = self._text_score(payload, text_expr)
                    if text_expr and score <= 0:
                        continue
                    hit = self._point_to_hit(point, requested_vector_field, text_expr, highlight_fields, rank_feature=rank_feature)
                    if text_expr:
                        hit["_score"] = score + self._rank_feature_score(payload, rank_feature)
                        hit["_source"]["_score"] = hit["_score"]
                    index_hits.append(hit)
                if text_expr:
                    index_hits = sorted(index_hits, key=lambda hit: hit.get("_score", 0.0), reverse=True)
                else:
                    index_hits = self._sort_hits(index_hits, order_by)
            all_hits.extend(index_hits)

        if dense_expr is not None or sparse_expr is not None or multivector_expr is not None or text_expr is not None:
            all_hits = sorted(all_hits, key=lambda hit: hit.get("_score", 0.0), reverse=True)
        elif order_by and order_by.fields:
            all_hits = self._sort_hits(all_hits, order_by)

        total = len(all_hits)
        candidate_scoped = dense_expr is not None or sparse_expr is not None or multivector_expr is not None or text_expr is not None
        if limit > 0:
            hits = all_hits[offset:offset + limit]
        else:
            hits = []

        res = {
            "hits": {
                "total": {
                    "value": total,
                    "relation": "gte" if candidate_scoped else "eq",
                    "scope": "candidate_window" if candidate_scoped else "exact",
                },
                "hits": hits,
            }
        }
        aggregations = self._aggregate_hits(all_hits, agg_fields)
        if aggregations is not None:
            aggregations["_meta"] = {"scope": "candidate_window" if candidate_scoped else "exact"}
            res["aggregations"] = aggregations
        return res

    def insert(
        self,
        documents: list[dict],
        index_name: str,
        knowledgebase_id: str = None,
        refresh: str | bool = "wait_for",
    ) -> list[str]:
        res = []
        points = []
        include_text_lexical = False
        self._assert_text_lexical_writable(index_name)
        if not self._is_metadata_index(index_name) and self.index_exist(index_name, knowledgebase_id):
            self._ensure_sparse_schema(index_name)
            if not self._is_vision_index(index_name):
                self._ensure_text_indexes(index_name)
                include_text_lexical = self._collection_has_text_lexical_vector(index_name)
                if not include_text_lexical:
                    return [f"Text lexical migration is required before writing ordinary collection {index_name}"]
                try:
                    self._assert_text_lexical_ready(index_name)
                except RuntimeError as error:
                    return [str(error)]
        try:
            for doc in documents:
                _, _, point = self._make_point(index_name, doc, knowledgebase_id, include_text_lexical=include_text_lexical)
                points.append(point)
        except Exception as error:
            return [str(error)]
        without_text = sum(1 for point in points if point.vector == {})
        if without_text:
            self.logger.info("QdrantConnection.insert %s: chunk rows without evidence text written without text vectors=%d",
                             index_name, without_text)

        for _ in range(ATTEMPT_TIME):
            try:
                # Qdrant has no refresh_idx visibility barrier. Accept the
                # cross-backend refresh contract, but keep inserts synchronous
                # even when bulk callers request refresh=False.
                self.client.upsert(collection_name=index_name, points=points, wait=True)
                # Invariant 303: stored, so no error, even after a failed earlier attempt.
                return []
            except Exception as error:
                res = [str(error)]
                self.logger.warning("QdrantConnection.insert got exception: " + str(error))
                time.sleep(1)
                continue
        return res

    def update(self, condition: dict, new_value: dict, index_name: str, knowledgebase_id: str) -> bool:
        doc = copy.deepcopy(new_value)
        doc.pop("id", None)
        full_condition = copy.deepcopy(condition)
        self._assert_text_lexical_writable(index_name)
        if not self._is_metadata_index(index_name) and knowledgebase_id:
            full_condition["kb_id"] = knowledgebase_id
        if not self._is_metadata_index(index_name) and not self._is_vision_index(index_name) and self.index_exist(index_name, knowledgebase_id):
            self._ensure_sparse_schema(index_name)
            self._ensure_text_indexes(index_name)
            if not self._collection_has_text_lexical_vector(index_name):
                raise RuntimeError(f"Text lexical migration is required before updating ordinary collection {index_name}")
            self._assert_text_lexical_ready(index_name)
        elif not self._is_metadata_index(index_name) and self._is_vision_index(index_name) and knowledgebase_id and self.index_exist(index_name, knowledgebase_id):
            # Preserve the existing Vision behavior: its optional sparse schema
            # was only ensured for KB-scoped updates, and it never consults the
            # TextRAG lexical lifecycle.
            self._ensure_sparse_schema(index_name)
        try:
            points = self._scroll_points(index_name, full_condition, [], True)
            matched = []
            for point in points:
                payload = self._extract_payload(point)
                point_id = self._extract_point_id(point)
                if not self._matches_condition(point_id, payload, full_condition):
                    continue
                matched.append(point)
            if not matched:
                return False if isinstance(condition.get("id"), str) else True

            updated_points = []
            payload_only_updates = []
            without_text_counts = {"written": 0, "to_without_text": 0, "to_with_text": 0}
            is_vision = self._is_vision_index(index_name)
            for point in matched:
                payload = self._extract_payload(point)
                old_payload = copy.deepcopy(payload)
                vectors = self._extract_vectors(point) or {}
                dense_vector = vectors.get(DENSE_VECTOR_NAME) if isinstance(vectors, dict) else vectors
                sparse_vector = vectors.get(SPARSE_VECTOR_NAME) if isinstance(vectors, dict) else None
                text_lexical_vector = vectors.get(TEXT_LEXICAL_VECTOR_NAME) if isinstance(vectors, dict) else None
                vision_dense = vectors.get(VISION_DENSE_VECTOR_NAME) if isinstance(vectors, dict) else None
                vision_late = vectors.get(VISION_LATE_VECTOR_NAME) if isinstance(vectors, dict) else None
                vision_global = vectors.get(VISION_GLOBAL_VECTOR_NAME) if isinstance(vectors, dict) else None
                vector_changed = False
                for key, value in doc.items():
                    if key == "remove":
                        if isinstance(value, str):
                            payload.pop(value, None)
                        elif isinstance(value, dict):
                            for rm_key, rm_val in value.items():
                                if isinstance(payload.get(rm_key), list):
                                    payload[rm_key] = [item for item in payload.get(rm_key, []) if item != rm_val]
                        continue
                    if key == "add":
                        if isinstance(value, dict):
                            for add_key, add_val in value.items():
                                payload.setdefault(add_key, [])
                                if isinstance(payload[add_key], list):
                                    payload[add_key].append(add_val.strip() if isinstance(add_val, str) else add_val)
                        continue
                    # An empty list/string or 0 is a value that clears or zeroes the
                    # field (as the ES connector writes it); only None means "no
                    # change". Vectors are never cleared through a payload update.
                    if not isinstance(key, str) or value is None:
                        continue
                    if VECTOR_FIELD_RE.fullmatch(key):
                        if value is not None and len(value):
                            dense_vector = list(value)
                            vector_changed = True
                        continue
                    if key == SPARSE_VECTOR_FIELD:
                        if value:
                            sparse_vector = self._to_qdrant_sparse_vector(value)
                            vector_changed = True
                        continue
                    payload[key] = value
                lexical_changed = any(payload.get(field) != old_payload.get(field) for field in TEXT_LEXICAL_SOURCE_FIELD_NAMES)
                text_row = not is_vision and not self._is_metadata_index(index_name)
                if text_row and is_chunk_row(payload):
                    # PB-3: a chunk row without evidence text carries no text similarity vectors;
                    # a change of that state (content, questions or label) rewrites the vectors.
                    has_text = row_has_evidence_text(payload)
                    flipped = has_text != row_has_evidence_text(old_payload)
                    if flipped:
                        without_text_counts["to_with_text" if has_text else "to_without_text"] += 1
                    lexical_changed = lexical_changed or flipped
                    if not has_text:
                        if vector_changed:
                            raise ValueError(f"{self._extract_point_id(point)}:unexpected_text_vector")
                        if not lexical_changed:
                            payload_only_updates.append((self._extract_storage_point_id(point), payload))
                            continue
                        payload[TEXT_LEXICAL_GENERATION_FIELD] = TEXT_LEXICAL_GENERATION
                        updated_points.append(models.PointStruct(id=self._extract_storage_point_id(point), vector={}, payload=payload))
                        without_text_counts["written"] += 1
                        continue
                if not vector_changed and not lexical_changed:
                    payload_only_updates.append((self._extract_storage_point_id(point), payload))
                    continue
                if is_vision and vision_dense is not None and vision_late is not None:
                    vector = {
                        VISION_DENSE_VECTOR_NAME: vision_dense if isinstance(vision_dense, list) else (vision_dense.tolist() if hasattr(vision_dense, "tolist") else list(vision_dense)),
                        VISION_LATE_VECTOR_NAME: vision_late if isinstance(vision_late, list) else (vision_late.tolist() if hasattr(vision_late, "tolist") else list(vision_late)),
                    }
                    if sparse_vector is not None:
                        vector[SPARSE_VECTOR_NAME] = sparse_vector
                    if vision_global is not None:
                        vector[VISION_GLOBAL_VECTOR_NAME] = vision_global if isinstance(vision_global, list) else (vision_global.tolist() if hasattr(vision_global, "tolist") else list(vision_global))
                else:
                    if dense_vector is None and text_row:
                        raise ValueError(f"{self._extract_point_id(point)}:missing_dense_vector")
                    vector = {DENSE_VECTOR_NAME: list(dense_vector or self._metadata_vector())}
                    if not self._is_metadata_index(index_name) and sparse_vector is not None:
                        vector[SPARSE_VECTOR_NAME] = sparse_vector
                    elif text_row:
                        # the shape _make_point writes: a text row always carries the sparse name
                        vector[SPARSE_VECTOR_NAME] = self._empty_sparse_vector()
                    if not self._is_metadata_index(index_name) and text_lexical_vector is not None and not lexical_changed:
                        vector[TEXT_LEXICAL_VECTOR_NAME] = text_lexical_vector
                    elif not self._is_metadata_index(index_name) and lexical_changed:
                        vector[TEXT_LEXICAL_VECTOR_NAME] = self._to_qdrant_sparse_vector(build_text_lexical_vector(payload))
                        payload[TEXT_LEXICAL_GENERATION_FIELD] = TEXT_LEXICAL_GENERATION
                updated_points.append(
                    models.PointStruct(
                        id=self._extract_storage_point_id(point),
                        vector=vector,
                        payload=payload,
                    )
                )
            for point_id, payload in payload_only_updates:
                self._retry(
                    self.client.overwrite_payload,
                    collection_name=index_name,
                    payload=payload,
                    points=[point_id],
                    wait=True,
                )
            if updated_points:
                self._retry(self.client.upsert, collection_name=index_name, points=updated_points, wait=True)
            if any(without_text_counts.values()):
                self.logger.info(
                    "QdrantConnection.update %s: chunk rows without evidence text written without text vectors=%d "
                    "(lost evidence text=%d, gained evidence text=%d)",
                    index_name, without_text_counts["written"], without_text_counts["to_without_text"],
                    without_text_counts["to_with_text"],
                )
            return True
        except Exception as error:
            self.logger.error("QdrantConnection.update got exception: " + str(error))
            return False

    def delete(self, condition: dict, index_name: str, knowledgebase_id: str) -> int:
        assert "_id" not in condition
        self._assert_text_lexical_writable(index_name)
        full_condition = copy.deepcopy(condition)
        if not self._is_metadata_index(index_name) and knowledgebase_id:
            full_condition["kb_id"] = knowledgebase_id
        try:
            point_ids = []
            for point in self._iter_scroll_points(index_name, full_condition, [], False):
                payload = self._extract_payload(point)
                point_id = self._extract_point_id(point)
                if self._matches_condition(point_id, payload, full_condition):
                    point_ids.append(self._extract_storage_point_id(point))
            if not point_ids:
                return 0
            for offset in range(0, len(point_ids), DEFAULT_SCROLL_BATCH_SIZE):
                self.client.delete(
                    collection_name=index_name,
                    points_selector=point_ids[offset : offset + DEFAULT_SCROLL_BATCH_SIZE],
                    wait=True,
                )
            remaining = self._iter_scroll_points(index_name, full_condition, [], False)
            if any(
                self._matches_condition(
                    self._extract_point_id(point),
                    self._extract_payload(point),
                    full_condition,
                )
                for point in remaining
            ):
                raise RuntimeError(
                    f"Qdrant delete verification failed for collection {index_name}"
                )
            return len(point_ids)
        except Exception as error:
            self.logger.warning("QdrantConnection.delete got exception: " + str(error))
            if re.search(r"(not_found)", str(error), re.IGNORECASE):
                return 0
            raise

    def get_total(self, res):
        if isinstance(res["hits"]["total"], dict):
            return res["hits"]["total"].get("value", 0)
        return res["hits"]["total"]

    def merge_search_results(self, results: list[dict], limit: int) -> dict:
        """One response from several ``search`` responses that one scorer ranked (RC-266): every hit by its
        own score, cut to ``limit``, as ``search`` merges the collections of one call. The sort is stable,
        so equal scores keep the order of ``results``."""
        hits = sorted((hit for res in results for hit in res["hits"]["hits"]), key=lambda hit: hit.get("_score", 0.0), reverse=True)
        return {
            "hits": {
                "total": {"value": sum(self.get_total(res) for res in results), "relation": "gte", "scope": "candidate_window"},
                "hits": hits[:limit] if limit > 0 else [],
            }
        }

    def get_scores(self, res) -> dict[str, float]:
        return {h["_id"]: h["_score"] for h in res["hits"]["hits"]}

    def get_doc_ids(self, res):
        return [doc["_id"] for doc in res["hits"]["hits"]]

    def _get_source(self, res):
        sources = []
        for hit in res["hits"]["hits"]:
            doc = copy.deepcopy(hit["_source"])
            doc["id"] = hit["_id"]
            doc["_score"] = hit["_score"]
            sources.append(doc)
        return sources

    def get_fields(self, res, fields: list[str]) -> dict[str, dict]:
        res_fields = {}
        if not fields:
            return {}
        for doc in self._get_source(res):
            if fields == ["*"]:
                res_fields[doc["id"]] = doc
                continue
            mapped = {name: doc.get(name) for name in fields if doc.get(name) is not None}
            for name, value in list(mapped.items()):
                if name == "vision_context_only_b" and isinstance(value, bool):
                    continue
                if name == "source_region_provenance" and isinstance(value, dict):
                    continue
                if isinstance(value, list):
                    continue
                if name == "available_int" and isinstance(value, (int, float)):
                    continue
                if not isinstance(value, str):
                    mapped[name] = str(value)
            if mapped:
                res_fields[doc["id"]] = mapped
        return res_fields

    @staticmethod
    def _raw_highlight_fallback(raw_text: str) -> str:
        if not raw_text:
            return ""
        raw_text = re.sub(r"[\r\n]+", " ", raw_text, flags=re.IGNORECASE | re.MULTILINE).strip()
        if len(raw_text) <= 280:
            return raw_text
        return raw_text[:280].rstrip() + "..."

    def get_highlight(self, res, keywords: list[str], field_name: str):
        ans = {}
        for hit in res["hits"]["hits"]:
            highlights = hit.get("highlight")
            if not highlights:
                continue
            txt = "...".join([part for part in list(highlights.items())[0][1]])
            if not is_english(txt.split()):
                ans[hit["_id"]] = txt
                continue
            raw_txt = hit["_source"].get(field_name, "")
            raw_txt = re.sub(r"[\r\n]", " ", raw_txt, flags=re.IGNORECASE | re.MULTILINE)
            txt_list = []
            for sentence in re.split(r"[.?!;\n]", raw_txt):
                for keyword in keywords:
                    sentence = re.sub(
                        r"(^|[ .?/'\"\(\)!,:;-])(%s)([ .?/'\"\(\)!,:;-])" % re.escape(keyword),
                        r"\1<em>\2</em>\3",
                        sentence,
                        flags=re.IGNORECASE | re.MULTILINE,
                    )
                if not re.search(r"<em>[^<>]+</em>", sentence, flags=re.IGNORECASE | re.MULTILINE):
                    continue
                txt_list.append(sentence)
            ans[hit["_id"]] = "...".join(txt_list) if txt_list else self._raw_highlight_fallback(raw_txt) or txt
        return ans

    def get_aggregation(self, res, field_name: str):
        agg_field = f"aggs_{field_name}"
        if "aggregations" not in res or agg_field not in res["aggregations"]:
            return []
        buckets = res["aggregations"][agg_field]["buckets"]
        return [(bucket["key"], bucket["doc_count"]) for bucket in buckets]

    def sql(self, sql: str, fetch_size: int, format: str):
        raise Exception(f"SQL error: Qdrant does not support SQL.\n\nSQL: {sql}")
