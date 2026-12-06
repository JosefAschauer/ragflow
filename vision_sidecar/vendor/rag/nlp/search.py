#
#  Copyright 2024 The InfiniFlow Authors. All Rights Reserved.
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
import contextvars
import json
import logging
import math
import re
import sys
import threading
import time
from copy import deepcopy
from collections import OrderedDict, defaultdict
from dataclasses import dataclass
from functools import partial

from rag.nlp import rag_tokenizer, query
import numpy as np
from common.doc_store.doc_store_base import MatchDenseExpr, FusionExpr, MatchMultiVectorExpr, MatchSparseExpr, OrderByExpr, DocStoreConnection
from common.liveness import reports_liveness
from rag.utils.sparse_vector import SPARSE_VECTOR_NAME, dense_vector_field_name
from rag.utils.text_lexical import TEXT_LEXICAL_VECTOR_NAME, build_text_lexical_query
from rag.utils.structure_rows import STRUCTURE_GRAPH_ROW_KINDS, warn_if_structure_exclusion_unexpressed  # noqa: F401  (invariant 229; re-exported)
from rag.utils.vision_rag import (
    CITED_CONTENT_FIELD,
    NAVIGATION_KIND_FIELD,
    is_navigation_chunk,
    VISION_DENSE_VECTOR_NAME,
    VISION_LATE_VECTOR_NAME,
    VISION_REGION_CHUNK_ID_FIELD,
    VISION_SCOPE_FIELD,
    VISION_SCOPE_GROUP,
    VISION_SCOPE_PAGE,
    VISION_SCOPE_REGION,
    VISION_SOURCE_CHUNK_IDS_FIELD,
    is_vision_enabled,
    parse_rrf_weights,
    vision_global_prefetch_k,
    vision_index_name,
    vision_quantization,
    vision_score_threshold,
    vision_search_stages,
    vision_sparse_mode,
    vision_sparse_model_id,
    vision_use_toolkit,
    is_toolkit_available,
)
from rag.utils.vision_sparse import get_vision_sparse_model
from rag.utils.vision_frame import VISION_CROP_VERSION_FIELD, VISION_FRAME_FIELD, frame_for_image, points_to_stored_pixels


def _parser_block_positions(chunk: dict) -> list[list[tuple[int, int, int, int, int]]]:
    """A text chunk's parser blocks as position lists: each ``source_blocks_json`` block, else ``position_int``."""

    def valid(positions) -> list[tuple[int, int, int, int, int]]:
        out = []
        for pos in positions or []:
            if isinstance(pos, (list, tuple)) and len(pos) >= 5:
                try:
                    page, left, right, top, bottom = (int(v) for v in pos[:5])
                except (TypeError, ValueError):
                    continue
                if right > left and bottom > top:
                    out.append((page, left, right, top, bottom))
        return out

    raw = chunk.get("source_blocks_json")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raw = None
    blocks = [valid(block.get("positions")) for block in raw if isinstance(block, dict)] if isinstance(raw, list) else []
    blocks = [positions for positions in blocks if positions]
    return blocks or [valid(chunk.get("position_int"))]
from common.string_utils import remove_redundant_spaces
from common.float_utils import get_float
from common.constants import PAGERANK_FLD, TAG_FLD
from common.tag_feature_utils import parse_tag_features
from common import settings

from common.misc_utils import thread_pool_exec
from rag.utils.base64_image import id2image


def build_fusion_expr(topn: int, vector_similarity_weight: float = 0.3) -> FusionExpr:
    """Build the Infinity weighted-sum expression from the vector weight."""
    term_similarity_weight = 1 - vector_similarity_weight
    return FusionExpr(
        "weighted_sum",
        topn,
        {"weights": f"{term_similarity_weight:g},{vector_similarity_weight:g}"},
    )


def index_name(uid):
    return f"ragflow_{uid}"


# RC-21 (invariant 197): a rerank call that fails falls back to the fused order; the
# fallback is recorded on the request so the response can carry a marker. The record
# is request-scoped (settings.retriever is one shared Dealer): an entry point opens a
# fresh list with begin_rerank_fallback_record() and closes it with the token. The
# default is None, so a caller that opened no record (the chat path today) collects
# nothing and nothing leaks between requests.
rerank_fallback_records: contextvars.ContextVar = contextvars.ContextVar("ragflow_rerank_fallback_records", default=None)


def begin_rerank_fallback_record() -> contextvars.Token:
    """Open a fresh per-request fallback record; pass the token to ``end_rerank_fallback_record``."""
    return rerank_fallback_records.set([])


def end_rerank_fallback_record(token: contextvars.Token) -> None:
    rerank_fallback_records.reset(token)


def rerank_fallbacks() -> list[dict]:
    """The fallbacks recorded on the current request, ``[{"kind", "error"}, ...]``; ``[]`` when none."""
    return list(rerank_fallback_records.get() or ())


def _record_rerank_fallback(kind: str, exc: BaseException) -> None:
    records = rerank_fallback_records.get()
    if records is not None:
        records.append({"kind": kind, "error": str(exc)})


# RC-266: a runtime-only entry of the vision context's config (never stored): {dataset id: wants the 3-stage
# cascade} for the vision-enabled datasets of one retrieval, present only when they disagree.
VISION_GLOBAL_KB_ROUTING_KEY = "_vision_global_kb_routing"


class VisionSettingsConflict(ValueError):
    """Vision-enabled datasets in one retrieval disagree on their vision settings (F-Q-4)."""


class Dealer:
    # Short-lived cache of "doc_id exists in MySQL" used by _prune_deleted_chunks.
    # Every retrieval would otherwise hit MySQL per query (fan-out searches and the
    # ReAct native loop hammer the same doc_ids repeatedly), which exhausts the
    # connection pool under concurrency. Doc existence is stable within seconds, so
    # a short TTL lets us skip the DB round-trip for repeats.
    _DOC_EXISTS_TTL = 120.0

    def __init__(self, dataStore: DocStoreConnection):
        self.qryr = query.FulltextQueryer()
        self.dataStore = dataStore
        self._doc_exists_cache: OrderedDict = OrderedDict()
        self._doc_exists_lock = threading.Lock()

    @dataclass
    class SearchResult:
        total: int
        ids: list[str]
        query_vector: list[float] | None = None
        query_sparse_vector: object | None = None
        retrieval_vector_field: str | None = None
        field: dict | None = None
        highlight: dict | None = None
        aggregation: list | dict | None = None
        keywords: list[str] | None = None
        group_docs: list[list] | None = None
        backend_ranked: bool = False
        total_relation: str = "eq"
        total_scope: str = "exact"
        aggregation_scope: str = "exact"

    @staticmethod
    def _result_scope_metadata(res) -> tuple[str, str, str]:
        if not isinstance(res, dict):
            return "eq", "exact", "exact"
        total = (res.get("hits") or {}).get("total", {})
        if not isinstance(total, dict):
            total = {}
        aggregation_meta = (res.get("aggregations") or {}).get("_meta", {})
        if not isinstance(aggregation_meta, dict):
            aggregation_meta = {}
        total_scope = str(total.get("scope", "exact"))
        return (
            str(total.get("relation", "eq")),
            total_scope,
            str(aggregation_meta.get("scope", total_scope)),
        )

    @staticmethod
    def _page_num(value) -> int:
        if isinstance(value, list):
            if not value:
                return 0
            value = value[0]
        try:
            return int(value or 0)
        except Exception:
            return 0

    @classmethod
    def _page_key(cls, doc_id: str, page_num) -> str:
        return f"{doc_id}::{cls._page_num(page_num)}"

    @classmethod
    def _page_identity(cls, payload: dict) -> tuple[str, int]:
        return payload.get("doc_id", ""), cls._page_num(payload.get("page_num_int") or payload.get("page_num"))

    @staticmethod
    def _is_region_like_payload(payload: dict) -> bool:
        scope = str(payload.get(VISION_SCOPE_FIELD, "") or "").strip().lower()
        if scope == VISION_SCOPE_REGION:
            return True
        doc_type = str(payload.get("doc_type_kwd", "") or "").strip().lower()
        return bool(payload.get("img_id")) and doc_type in {"image", "figure", "table", "table_or_figure", "vision_image"}

    @classmethod
    def _candidate_key(cls, payload: dict, *, chunk_id: str | None = None, prefer_regions: bool = False) -> str:
        doc_id = payload.get("doc_id", "")
        scope = str(payload.get(VISION_SCOPE_FIELD, "") or "").strip().lower()
        # A tier1 GROUP point is identified by its artifact_group_id, not its page
        # (a GROUP has no meaningful page and would fall to page 0 — two GROUPs
        # would then collide on one candidate key). RFC §5 collapse key.
        if scope == VISION_SCOPE_GROUP:
            group_id = payload.get("artifact_group_id") or chunk_id
            if group_id:
                return f"{doc_id}::group::{group_id}"
        if scope == VISION_SCOPE_REGION or (prefer_regions and cls._is_region_like_payload(payload)):
            region_id = payload.get("img_id") or payload.get(VISION_REGION_CHUNK_ID_FIELD) or chunk_id
            if region_id:
                return f"{doc_id}::region::{region_id}"
        return cls._page_key(doc_id, payload.get("page_num_int"))

    @staticmethod
    def _base_chunk_fields():
        return [
            "docnm_kwd",
            "content_ltks",
            "kb_id",
            "img_id",
            "title_tks",
            "important_kwd",
            "position_int",
            "doc_id",
            "page_num_int",
            "top_int",
            "create_timestamp_flt",
            "knowledge_graph_kwd",
            "question_kwd",
            "question_tks",
            "doc_type_kwd",
            "artifact_label",
            "artifact_relation",
            "artifact_relation_ver",
            "artifact_boundary_json",
            "display_img_id",
            "display_position_int",
            "available_int",
            "content_with_weight",
            "mom_id",
            # Tier1 artifact-group GROUP fields (RFC §5) — on the ranked chunk so
            # `_candidate_key` can key a GROUP and §6 collapse can swap a member
            # for its parent. Absent on ordinary chunks (get_fields omits them).
            VISION_SCOPE_FIELD,
            "artifact_group_id",
            "artifact_group_kind",
            "artifact_group_region_ids",  # §8 card members[] hydration reads these off the ranked GROUP
            VISION_SOURCE_CHUNK_IDS_FIELD,
            NAVIGATION_KIND_FIELD,  # invariant 160: the candidate/prompt guards read it
            PAGERANK_FLD,
            TAG_FLD,
        ]

    @staticmethod
    def _vision_collection_names(tenant_ids: list[str], kb_ids: list[str]) -> list[str]:
        """Build vision collection names: per-KB (preferred) + legacy tenant-wide (fallback).

        The Qdrant search loop checks index_exist for each name, so
        non-existent collections are silently skipped.

        RC-267 (invariant 291): each dataset's per-KB name carries its current ``vision_generation``, from one strict
        select of the rows (a database error propagates; a dataset whose row is gone has no per-KB name).
        """
        from api.db.services.knowledgebase_service import KnowledgebaseService

        generations = KnowledgebaseService.get_vision_generations(kb_ids)
        names = []
        # Per-KB isolated collections (new)
        for tid in tenant_ids:
            for kb_id in kb_ids:
                if kb_id in generations:
                    names.append(vision_index_name(tid, kb_id, generation=generations[kb_id]))
        # Legacy tenant-wide collections (backward compat)
        for tid in tenant_ids:
            legacy = vision_index_name(tid)
            if legacy not in names:
                names.append(legacy)
        return names

    @staticmethod
    def _vision_fields():
        return [
            "doc_id",
            "docnm_kwd",
            "kb_id",
            "img_id",
            "page_num_int",
            "position_int",
            "content_with_weight",
            "content_ltks",
            "important_kwd",
            "doc_type_kwd",
            "artifact_label",
            "artifact_relation",
            "artifact_relation_ver",
            "artifact_boundary_json",
            "display_img_id",
            "display_position_int",
            VISION_SCOPE_FIELD,
            VISION_REGION_CHUNK_ID_FIELD,
            VISION_SOURCE_CHUNK_IDS_FIELD,
            # Tier1 artifact-group GROUP fields (RFC §5) — a vision GROUP is
            # vision-retrievable from 5d, so its keying + membership must survive
            # the vision select (get_fields drops unselected keys).
            "artifact_group_id",
            "artifact_group_kind",
            "artifact_group_region_ids",
            NAVIGATION_KIND_FIELD,  # invariant 160
            "available_int",
            "vision_context_only_b",
            "source_region_provenance",
            "source_pdf_sha256",
            "image_width",
            "image_height",
            # Invariant 208: a page's coordinate frame (snapping) and a structural crop's correct-cut marker.
            VISION_FRAME_FIELD,
            VISION_CROP_VERSION_FIELD,
        ]

    def _build_ranked_chunk(self, chunk_id: str, chunk: dict, similarity: float, vector_similarity: float, term_similarity: float, vector_column: str | None):
        zero_vector = [0.0] * len(chunk.get(vector_column, []) if vector_column else [])
        return {
            "chunk_id": chunk_id,
            "content_ltks": chunk.get("content_ltks", ""),
            "content_with_weight": chunk["content_with_weight"],
            "doc_id": chunk.get("doc_id", ""),
            "docnm_kwd": chunk.get("docnm_kwd", ""),
            "kb_id": chunk["kb_id"],
            "important_kwd": chunk.get("important_kwd", []),
            "image_id": chunk.get("img_id", ""),
            "similarity": float(similarity),
            "vector_similarity": float(vector_similarity),
            "term_similarity": float(term_similarity),
            "vector": chunk.get(vector_column, zero_vector) if vector_column else zero_vector,
            "positions": chunk.get("position_int", []),
            "doc_type_kwd": chunk.get("doc_type_kwd", ""),
            "artifact_label": chunk.get("artifact_label", ""),
            "artifact_relation": chunk.get("artifact_relation", ""),
            "artifact_relation_ver": chunk.get("artifact_relation_ver"),
            "artifact_boundary_json": chunk.get("artifact_boundary_json"),
            "display_image_id": chunk.get("display_img_id", ""),
            "display_positions": chunk.get("display_position_int", []),
            "mom_id": chunk.get("mom_id", ""),
            # Tier1 artifact-group fields (RFC §5) — a stamped member carries
            # artifact_group_id (its group), a GROUP point also carries it plus
            # vision_scope=group. Invariant 157: the member is ranked as itself and
            # annotate_group_displays keys on its stamp to attach the group panel.
            "artifact_group_id": chunk.get("artifact_group_id", ""),
            "source_chunk_ids_kwd": chunk.get(VISION_SOURCE_CHUNK_IDS_FIELD, []),
            # §8 card: the ordered vision region point ids members[] hydrates from
            # (empty for ordinary/native-text GROUPs → OCR-only card).
            "artifact_group_region_ids": chunk.get("artifact_group_region_ids", []),
            "modality": "text",
            "source_branch": "text",
            "vision_scope": chunk.get(VISION_SCOPE_FIELD) or (VISION_SCOPE_REGION if self._is_region_like_payload(chunk) else ""),
            # invariant 160: only a navigation chunk carries the key (the guards read it); every other
            # ranked chunk keeps its exact shape
            **({NAVIGATION_KIND_FIELD: chunk[NAVIGATION_KIND_FIELD]} if chunk.get(NAVIGATION_KIND_FIELD) else {}),
        }

    def _unique_text_candidates(self, sres, valid_idx, sim_np, tsim, vsim, *, prefer_regions: bool = False):
        candidates = []
        seen = set()
        vector_column = sres.retrieval_vector_field
        for i in valid_idx:
            doc_id = sres.ids[i]
            chunk = sres.field[doc_id]
            candidate_key = self._candidate_key(chunk, chunk_id=doc_id, prefer_regions=prefer_regions)
            if candidate_key in seen:
                continue
            seen.add(candidate_key)
            candidates.append(
                {
                    "candidate_key": candidate_key,
                    "source": "text",
                    "ranked_chunk": self._build_ranked_chunk(doc_id, chunk, sim_np[i], vsim[i], tsim[i], vector_column),
                }
            )
        return candidates

    def _best_region_candidates_by_page(self, vision_candidates: list[dict]) -> dict[tuple[str, int], dict]:
        best_regions = {}
        for candidate in vision_candidates:
            payload = candidate.get("payload") or {}
            scope = str(payload.get(VISION_SCOPE_FIELD, "") or "").strip().lower()
            if scope != VISION_SCOPE_REGION and not self._is_region_like_payload(payload):
                continue
            page_identity = self._page_identity(payload)
            best_regions.setdefault(page_identity, candidate)
        return best_regions

    def _apply_vision_payload(self, ranked_chunk: dict, payload: dict):
        """Keep a selected crop, its OCR and its geometry from the same evidence.

        Source text chunks may span several structural blocks. Their ID remains
        the attribution link, but their paragraphs and display companions must
        not be attached to a different region's image.
        """
        merged = dict(ranked_chunk)
        selected_evidence = bool(payload.get("img_id") or payload.get(VISION_SCOPE_FIELD) or "content_with_weight" in payload)
        changed_image = selected_evidence and payload.get("img_id", "") != ranked_chunk.get("image_id", "")
        # The page text replaces the ranked chunk's own text below (the prompt reads the page); the
        # citation keeps showing the chunk it names. Any other selected evidence brings its own text.
        if str(payload.get(VISION_SCOPE_FIELD) or "").strip().lower() == VISION_SCOPE_PAGE:
            own_text = ranked_chunk.get(CITED_CONTENT_FIELD) or ranked_chunk.get("content_with_weight") or ""
            if own_text and own_text != payload.get("content_with_weight"):
                merged[CITED_CONTENT_FIELD] = own_text
        elif selected_evidence:
            merged.pop(CITED_CONTENT_FIELD, None)
        if changed_image:
            for key, empty in (("content_with_weight", ""), ("content_ltks", ""),
                               ("doc_type_kwd", ""), ("positions", []),
                               ("display_image_id", ""), ("display_positions", []),
                               ("artifact_label", ""), ("artifact_relation", ""),
                               ("artifact_relation_ver", None), ("artifact_boundary_json", None), ("grounded_bbox", []),
                               ("grounded_image_id", ""), (VISION_CROP_VERSION_FIELD, None)):
                merged[key] = empty
        merged["image_id"] = payload.get("img_id", "") if selected_evidence else merged.get("image_id", "")
        if selected_evidence:
            merged["content_with_weight"] = payload.get("content_with_weight", "")
            merged["content_ltks"] = payload.get("content_ltks", "")
            merged["positions"] = payload.get("position_int", [])
            merged["doc_type_kwd"] = payload.get("doc_type_kwd", "")
        for field in ("source_pdf_sha256", "source_region_provenance"):
            if selected_evidence or field in payload:
                # Measurements belong to the selected source evidence. Never
                # inherit an older region's proof when the new payload lacks it.
                merged[field] = deepcopy(payload.get(field))
        merged["display_image_id"] = payload.get("display_img_id") or merged.get("display_image_id", "")
        merged["display_positions"] = payload.get("display_position_int") or merged.get("display_positions", [])
        merged["artifact_label"] = payload.get("artifact_label") or merged.get("artifact_label", "")
        merged["artifact_relation"] = payload.get("artifact_relation") or merged.get("artifact_relation", "")
        merged["artifact_relation_ver"] = payload.get("artifact_relation_ver")
        merged["artifact_boundary_json"] = payload.get("artifact_boundary_json") or merged.get("artifact_boundary_json")
        if merged["artifact_relation_ver"] is None:
            merged["artifact_relation_ver"] = None if changed_image else ranked_chunk.get("artifact_relation_ver")
        merged["page_num"] = payload.get("page_num_int", merged.get("page_num"))
        merged["vision_scope"] = payload.get(VISION_SCOPE_FIELD, merged.get("vision_scope", ""))
        for key in ("content_with_weight", "content_ltks", "doc_type_kwd"):
            if key in payload:
                merged[key] = payload[key]
        if "position_int" in payload:
            merged["positions"] = payload["position_int"]
        if payload.get("grounded_bbox"):
            merged["grounded_bbox"] = list(payload.get("grounded_bbox") or [])
            merged["grounded_image_id"] = payload.get("grounded_image_id", "")

        source_chunk_ids = payload.get(VISION_SOURCE_CHUNK_IDS_FIELD) or []
        if source_chunk_ids:
            merged[VISION_SOURCE_CHUNK_IDS_FIELD] = list(source_chunk_ids)
        if payload.get(VISION_REGION_CHUNK_ID_FIELD):
            merged[VISION_REGION_CHUNK_ID_FIELD] = payload[VISION_REGION_CHUNK_ID_FIELD]
        if payload.get(VISION_CROP_VERSION_FIELD):
            # Invariant 208: the marker travels with the crop it certifies; a changed image cleared it above.
            merged[VISION_CROP_VERSION_FIELD] = payload[VISION_CROP_VERSION_FIELD]
        if payload.get(NAVIGATION_KIND_FIELD):  # invariant 160: a navigation vision point stays marked
            merged[NAVIGATION_KIND_FIELD] = payload[NAVIGATION_KIND_FIELD]
        return merged

    def _merge_vision_payload_into_ranked_chunk(self, ranked_chunk: dict, vision_candidate: dict, best_region_by_page: dict[tuple[str, int], dict]):
        payload = vision_candidate.get("payload") or {}
        merged = self._apply_vision_payload(ranked_chunk, payload)
        merged["vision_hit"] = True
        merged["source_branch"] = "vision+text"

        supporting_region = best_region_by_page.get(self._page_identity(payload))
        if supporting_region and supporting_region is not vision_candidate:
            region_payload = supporting_region.get("payload") or {}
            region_image_id = region_payload.get("img_id", "")
            if region_image_id:
                merged["expansion_image_id"] = region_image_id
                merged["expansion_scope"] = region_payload.get(VISION_SCOPE_FIELD, VISION_SCOPE_REGION)
                merged["expansion_positions"] = region_payload.get("position_int", [])
                region_source_chunk_ids = region_payload.get(VISION_SOURCE_CHUNK_IDS_FIELD) or []
                if region_source_chunk_ids:
                    merged["expansion_source_chunk_ids"] = list(region_source_chunk_ids)

        return merged

    async def _resolve_vision_context(self, kb_ids: list[str]):
        if not settings.DOC_ENGINE_QDRANT:
            return None, None, None
        from api.db.services.knowledgebase_service import KnowledgebaseService
        from api.db.services.llm_service import LLMBundle

        kbs = KnowledgebaseService.get_by_ids(kb_ids)
        enabled_kbs = [kb for kb in kbs if is_vision_enabled(getattr(kb, "parser_config", None))]
        if not enabled_kbs:
            return None, None, None

        parser_configs = [kb.parser_config for kb in enabled_kbs]
        # A model is named by vision_retrieval_id or, for legacy configs, tenant_vision_retrieval_id
        # (_resolve_vision_model_config accepts either).
        vision_ids = {str(cfg.get("vision_retrieval_id") or cfg.get("tenant_vision_retrieval_id") or "") for cfg in parser_configs}
        if "" in vision_ids:
            raise VisionSettingsConflict("A selected dataset has Vision RAG enabled but no vision retrieval model.")
        sparse_modes = {vision_sparse_mode(cfg) for cfg in parser_configs}
        sparse_model_ids = {vision_sparse_model_id(cfg) or "" for cfg in parser_configs}
        if len(vision_ids) > 1 or len(sparse_modes) > 1 or len(sparse_model_ids) > 1:
            # Fork (F-Q-4): refuse instead of silently answering text-only. One query
            # vector cannot serve collections encoded by different vision models.
            raise VisionSettingsConflict(
                "The selected datasets cannot be searched together: their Vision RAG settings differ "
                f"(vision models {sorted(vision_ids) or ['<none>']}, sparse modes {sorted(sparse_modes)}, "
                f"sparse models {sorted(sparse_model_ids)}). Use datasets with the same vision settings."
            )

        parser_config = parser_configs[0]
        # RC-266: the 3-stage cascade is a per-dataset setting. When the selected datasets disagree, the
        # vision branch needs each dataset's answer, not the first one's; a uniform selection keeps the
        # dataset's own config object (one search, as before).
        wants_global = [vision_search_stages(cfg) >= 3 and vision_use_toolkit(cfg) for cfg in parser_configs]
        if len(set(wants_global)) > 1:
            parser_config = {**parser_config, VISION_GLOBAL_KB_ROUTING_KEY: {str(kb.id): flag for kb, flag in zip(enabled_kbs, wants_global)}}
        tenant_id = enabled_kbs[0].tenant_id
        try:
            vision_model_config = self._resolve_vision_model_config(tenant_id, parser_config)
            vision_bundle = LLMBundle(tenant_id, vision_model_config)
        except Exception as exc:
            logging.warning(
                "Skip Vision RAG because vision retrieval model %s could not be loaded: %s",
                parser_config.get("vision_retrieval_id"),
                exc,
            )
            return None, None, None
        sparse_mode_value = vision_sparse_mode(parser_config)
        sparse_model = None
        if sparse_mode_value != "off":
            sparse_model = get_vision_sparse_model(sparse_mode_value, vision_sparse_model_id(parser_config))
        return parser_config, vision_bundle, sparse_model

    @staticmethod
    def _resolve_vision_model_config(tenant_id: str, parser_config: dict):
        from api.db.joint_services.tenant_model_service import (
            get_model_config_by_id,
            get_vision_model_config_by_name,
        )
        from common.constants import LLMType

        # Name first: the stored model name is the KB's current selection;
        # tenant_vision_retrieval_id is a legacy tenant_llm int id that may be
        # a stale snapshot. Canonical model@instance@provider refs resolve via
        # the provider-instance tables.
        vision_model_name = parser_config.get("vision_retrieval_id")
        if vision_model_name:
            return get_vision_model_config_by_name(
                tenant_id,
                LLMType.VISION_RETRIEVAL,
                vision_model_name,
            )

        tenant_model_id = parser_config.get("tenant_vision_retrieval_id")
        if tenant_model_id:
            return get_model_config_by_id(tenant_id, LLMType.VISION_RETRIEVAL, str(tenant_model_id))
        raise LookupError("Vision retrieval model is missing from parser_config")

    async def _vision_branch_candidates(self, question: str, tenant_ids: list[str], kb_ids: list[str], parser_config: dict, vision_bundle, sparse_model, doc_ids, *, prefer_regions: bool = False, vision_topk_override: int | None = None, vision_sparse_topk_override: int | None = None, vision_candidate_k_override: int | None = None):
        if not vision_bundle:
            return [], [], None
        select_fields = self._vision_fields()
        topk = int(vision_topk_override or parser_config.get("vision_topk", 20) or 20)
        candidate_k = max(int(vision_candidate_k_override or parser_config.get("vision_candidate_k", 128) or 128), topk)
        logging.info(
            "Vision branch: q=%r topk=%d candidate_k=%d prefer_regions=%s sparse=%s",
            question[:80], topk, candidate_k, prefer_regions,
            "on" if sparse_model else "off",
        )
        # Invariant 157: vision GROUP points (they carry artifact_group_kind) never take a
        # late-interaction or sparse top-K slot; the same condition serves both searches.
        # Invariant 160: navigation (TOC/index) points are excluded by the same condition.
        condition = {"available_int": 1, "must_not": self._exclude_navigation_points(self._exclude_group_points({"vision_context_only_b": True}))}
        if doc_ids is not None:
            condition["doc_id"] = doc_ids

        vision_results = []
        query_multivector = None
        try:
            query_multivector, _ = await thread_pool_exec(vision_bundle.encode_visual_query, question)

            # Build extra_options for 3-stage cascade and score threshold.
            extra = {}
            score_thresh = vision_score_threshold(parser_config)
            if score_thresh > 0:
                extra["score_threshold"] = score_thresh
            # When the dataset's vision collection is quantized (int8/binary),
            # oversample + rescore the MaxSim stage against full-precision vectors
            # to recover accuracy. No-op for quantization='none'.
            if vision_quantization(parser_config) != "none":
                extra["rescore"] = True
                extra["oversampling"] = 2.0
            # RC-266: each dataset is searched with its own stages. `routing` is set only when the selected
            # datasets disagree; then the datasets that want the cascade and the rest are searched apart
            # (each with its own collections and kb filter, so the legacy tenant-wide collection is split
            # by dataset too) and the responses are merged by score below. A uniform selection is one search.
            routing = parser_config.get(VISION_GLOBAL_KB_ROUTING_KEY) or {}
            global_kb_ids = [kb_id for kb_id in kb_ids if routing.get(str(kb_id))]
            wants_global = bool(global_kb_ids) if routing else (vision_search_stages(parser_config) >= 3 and vision_use_toolkit(parser_config))
            global_vec = None
            if wants_global and is_toolkit_available():
                global_vec = vision_bundle.pool_multivector(query_multivector)
            if routing and global_vec:
                kb_groups = [(global_kb_ids, True), ([kb_id for kb_id in kb_ids if kb_id not in global_kb_ids], False)]
            else:
                kb_groups = [(kb_ids, bool(global_vec))]

            for group_kb_ids, use_global in kb_groups:
                if not group_kb_ids:
                    continue
                group_extra = dict(extra)
                if use_global:
                    group_extra["global_vector"] = global_vec
                    group_extra["global_prefetch_k"] = vision_global_prefetch_k(parser_config)
                multi_expr = MatchMultiVectorExpr(
                    VISION_LATE_VECTOR_NAME,
                    query_multivector,
                    "float",
                    topn=topk,
                    prefetch_vector_name=VISION_DENSE_VECTOR_NAME,
                    prefetch_vector=query_multivector,
                    prefetch_topn=candidate_k,
                    extra_options=group_extra or None,
                )
                group_collections = await thread_pool_exec(self._vision_collection_names, tenant_ids, group_kb_ids)
                vision_results.append(await thread_pool_exec(
                    self.dataStore.search,
                    select_fields,
                    [],
                    condition,
                    [multi_expr],
                    OrderByExpr(),
                    0,
                    topk,
                    group_collections,
                    group_kb_ids,
                ))
        except Exception as exc:
            logging.exception("Vision late-interaction branch failed")
            raise RuntimeError(f"Vision late-interaction branch failed: {exc}") from exc

        # RC-266: several searches become one response in the store, on each hit's own score (the id-keyed
        # accessors below cannot tell two hits of one point apart), exactly as one search merges its
        # collections. One late MaxSim scorer ranks every vision collection, so the scores compare.
        vision_res = None
        if len(vision_results) == 1:
            vision_res = vision_results[0]
        elif vision_results:
            vision_res = self.dataStore.merge_search_results(vision_results, topk)

        def to_candidates(res, source: str):
            ids = self.dataStore.get_doc_ids(res)
            fields = self.dataStore.get_fields(res, select_fields + ["_score"])
            candidates = []
            seen = set()
            for doc_id in ids:
                chunk = fields.get(doc_id) or {}
                if chunk.get("vision_context_only_b") is True:
                    continue
                scope = str(chunk.get(VISION_SCOPE_FIELD, "") or "").strip().lower()
                candidate_key = self._candidate_key(
                    chunk,
                    chunk_id=chunk.get(VISION_REGION_CHUNK_ID_FIELD) or doc_id,
                    prefer_regions=prefer_regions,
                )
                if candidate_key in seen:
                    logging.debug("Vision %s: dedup %s (key=%s)", source, doc_id, candidate_key)
                    continue
                seen.add(candidate_key)
                try:
                    score = float(chunk.get("_score", 0))
                except (TypeError, ValueError):
                    score = 0.0
                page = chunk.get("page_num_int")
                logging.info(
                    "Vision %s candidate: key=%s page=%s scope=%s score=%.4f img_id=%s",
                    source, candidate_key, page, scope or "page", score,
                    chunk.get("img_id", ""),
                )
                candidates.append(
                    {
                        "id": doc_id,
                        "candidate_key": candidate_key,
                        "source": source,
                        "payload": chunk,
                    }
                )
            return candidates

        sparse_candidates = []
        if sparse_model is not None:
            sparse_query, _ = await thread_pool_exec(sparse_model.encode_queries, question)
            sparse_topk = int(vision_sparse_topk_override or parser_config.get("vision_sparse_topk", 24) or 24)
            if sparse_query and getattr(sparse_query, "indices", None):
                sparse_collections = await thread_pool_exec(self._vision_collection_names, tenant_ids, kb_ids)
                sparse_res = await thread_pool_exec(
                    self.dataStore.search,
                    select_fields,
                    [],
                    condition,
                    [MatchSparseExpr(SPARSE_VECTOR_NAME, sparse_query, "dot", sparse_topk)],
                    OrderByExpr(),
                    0,
                    sparse_topk,
                    sparse_collections,
                    kb_ids,
                )
                sparse_candidates = to_candidates(sparse_res, "page_sparse")

        vision_candidates = to_candidates(vision_res, "vision") if vision_res else []
        vision_candidates = await self._expand_visual_neighbors(
            vision_candidates, tenant_ids, kb_ids, parser_config, prefer_regions=prefer_regions, doc_ids=doc_ids
        )
        return vision_candidates, sparse_candidates, query_multivector

    async def _expand_visual_neighbors(
        self,
        candidates: list[dict],
        tenant_ids: list[str],
        kb_ids: list[str],
        parser_config: dict,
        *,
        prefer_regions: bool,
        doc_ids: list[str] | None = None,
    ) -> list[dict]:
        """Visual-graph neighbor expansion (slice 2, opt-in, rank-native).

        When ``parser_config.visual_graph_neighbor_k`` > 0, the retrieved
        crops' MUTUAL visually_similar neighbors (visual-graph rows, marker
        scoped) are APPENDED after the genuine hits. Fusion is RRF, so tail
        ranks discount them continuously — no fabricated scores, no new
        branch, byte-identical retrieval when the knob is 0/unset. A failing
        expansion logs loudly and returns the genuine hits — an enrichment
        layer must not take down retrieval, but it must never fail silently.
        """
        # visual_graph_enabled is the MASTER runtime gate: turning it off must
        # stop chat-time graph use even when the graph rows still exist and
        # neighbor_k stays set ("really turned off but not deleted").
        if not (parser_config.get("visual_graph_enabled") or False):
            return candidates
        try:
            neighbor_k = int(parser_config.get("visual_graph_neighbor_k", 0) or 0)
        except (TypeError, ValueError):
            neighbor_k = 0
        if neighbor_k <= 0 or not candidates:
            return candidates
        try:
            from rag.visual_graph import (
                VISUAL_GRAPH_MARKER,
                VISUAL_GRAPH_MARKER_FIELD,
                VISUALLY_SIMILAR_REL,
                figure_node_name,
                neighbor_point_ids,
                parse_figure_node_name,
            )

            payloads = [dict(c.get("payload") or {}, id=c.get("id")) for c in candidates]
            names = [
                figure_node_name(str(p.get("doc_id") or ""), int((p.get("page_num_int") or [0])[0] if isinstance(p.get("page_num_int"), list) else p.get("page_num_int") or 0), str(p.get("id") or ""))
                for p in payloads
            ]
            relations: list[dict] = []
            for field in ("from_entity_kwd", "to_entity_kwd"):
                res = await self.search(
                    {
                        "fields": ["from_entity_kwd", "to_entity_kwd", "weight_int"],
                        "size": max(1024, len(names) * 64),
                        "knowledge_graph_kwd": ["relation"],
                        VISUAL_GRAPH_MARKER_FIELD: [VISUAL_GRAPH_MARKER],
                        "important_kwd": [VISUALLY_SIMILAR_REL],
                        field: names,
                    },
                    [index_name(tid) for tid in tenant_ids] if isinstance(tenant_ids, list) else index_name(tenant_ids),
                    kb_ids,
                )
                relations.extend((res.field or {}).get(rid) or {} for rid in res.ids)
            if doc_ids is not None:
                # Fork (F-Q-16): a document restriction is a scope contract. Drop edges to
                # figures outside it BEFORE choosing neighbours, so the slot is refilled
                # from in-scope edges (figure node names carry their doc id).
                allowed_docs = set(doc_ids)

                def _in_scope(name) -> bool:
                    parsed = parse_figure_node_name(str(name or ""))
                    return parsed is not None and parsed[0] in allowed_docs

                relations = [
                    rel for rel in relations
                    if _in_scope(rel.get("from_entity_kwd")) and _in_scope(rel.get("to_entity_kwd"))
                ]
            if not relations:
                return candidates

            expansion = neighbor_point_ids(payloads, relations, max_per_hit=neighbor_k)
            if not expansion:
                return candidates
            neighbor_ids = [neighbor for _src, neighbor, _w in expansion]
            neighbor_collections = await thread_pool_exec(self._vision_collection_names, tenant_ids, kb_ids)
            fetched = self.dataStore.get_points_payloads(neighbor_ids, neighbor_collections)
            seen = {c["candidate_key"] for c in candidates}
            # Assemble separately and extend ONCE at the end: a failure
            # mid-loop must leave the genuine hits untouched, not return a
            # partially-expanded list under a "genuine hits only" log line.
            appended: list[dict] = []
            for pid in neighbor_ids:
                chunk = fetched.get(pid)
                if not chunk or chunk.get("vision_context_only_b") is True:
                    continue
                if doc_ids is not None and chunk.get("doc_id") not in allowed_docs:  # F-Q-16 guard: fetched by id
                    logging.warning("visual_graph: dropped neighbor %s outside the requested documents", pid)
                    continue
                if is_navigation_chunk(chunk):  # invariant 160: fetched by id, bypasses the store filter
                    logging.info("visual_graph: skipped navigation neighbor %s", pid)
                    continue
                key = self._candidate_key(chunk, chunk_id=chunk.get(VISION_REGION_CHUNK_ID_FIELD) or pid, prefer_regions=prefer_regions)
                if key in seen:
                    continue
                seen.add(key)
                appended.append({"id": pid, "candidate_key": key, "source": "vision", "payload": dict(chunk, visual_graph_neighbor=1)})
            if appended:
                logging.info("visual_graph: appended %d neighbor candidate(s) at RRF tail (k=%d)", len(appended), neighbor_k)
            return candidates + appended
        except Exception:
            logging.warning("visual_graph neighbor expansion failed — continuing with genuine vision hits only", exc_info=True)
            return candidates

    async def _rerank_vision_candidates(
        self,
        question: str,
        candidates: list[dict],
        vision_rerank_mdl,
        min_relative_score: float | None = None,
    ):
        if not candidates or vision_rerank_mdl is None:
            return candidates

        loaded_candidates = []
        skipped_candidates = []
        storage_get = partial(settings.STORAGE_IMPL.get)
        for candidate in candidates:
            image = id2image(candidate["payload"].get("img_id"), storage_get)
            if image is None:
                skipped_candidates.append(candidate)
                continue
            loaded_candidates.append((candidate, image))

        if not loaded_candidates:
            return candidates

        try:
            scores, _ = await thread_pool_exec(
                vision_rerank_mdl.score_visual_query_images,
                question,
                [image for _, image in loaded_candidates],
            )
        finally:
            for _, image in loaded_candidates:
                try:
                    image.close()
                except Exception:
                    pass

        scores = np.asarray(scores, dtype=np.float64)
        reranked_candidates = []
        for index, (candidate, _) in enumerate(loaded_candidates):
            next_candidate = dict(candidate)
            next_candidate["vision_rerank_score"] = float(scores[index]) if index < len(scores) else 0.0
            reranked_candidates.append(next_candidate)

        reranked_candidates.sort(
            key=lambda candidate: candidate.get("vision_rerank_score", 0.0),
            reverse=True,
        )

        # Relative-score gate: late-interaction (MaxSim) scores aren't bounded
        # to [0,1] and scale with query length, so an absolute threshold is
        # brittle. A relative cut against the top score is robust and is the
        # primary defence against off-topic vision pages contaminating the
        # answer context for text-leaning questions.
        gated_count = 0
        if (
            min_relative_score is not None
            and min_relative_score > 0
            and reranked_candidates
        ):
            top_score = reranked_candidates[0].get("vision_rerank_score", 0.0)
            if top_score > 0:
                cutoff = top_score * float(min_relative_score)
                kept: list[dict] = []
                for candidate in reranked_candidates:
                    if candidate.get("vision_rerank_score", 0.0) >= cutoff:
                        kept.append(candidate)
                    else:
                        gated_count += 1
                reranked_candidates = kept

        logging.info(
            "Vision rerank: model=%s reranked=%d gated=%d skipped=%d min_relative=%s",
            vision_rerank_mdl.model_config.get("llm_name"),
            len(reranked_candidates),
            gated_count,
            len(skipped_candidates),
            min_relative_score,
        )
        return reranked_candidates + skipped_candidates

    @staticmethod
    def _set_query_language(kb_ids: list[str]) -> None:
        """Fork (F-Q-14): tokenise the query in the datasets' language, as ingest did.

        The setting is per context (rag_tokenizer, F-Q-15), so it applies to this
        request only. Datasets of different languages keep the English default and log
        it: one query string has one tokenisation.
        """
        if not kb_ids:
            return
        from api.db.services.knowledgebase_service import KnowledgebaseService

        languages = {str(getattr(kb, "language", "") or "") for kb in KnowledgebaseService.get_by_ids(kb_ids)}
        if len(languages) > 1:
            logging.warning("Retrieval over datasets of different languages %s: query tokenised with the English default.", sorted(languages))
            rag_tokenizer.tokenizer.set_language(None)
            return
        rag_tokenizer.tokenizer.set_language(next(iter(languages), None))

    @staticmethod
    def _payload_int(payload: dict, key: str) -> int:
        """A numeric payload field as int, 0 when absent or not numeric. get_fields
        returns stored scalars as strings, so a direct comparison with 0 would raise."""
        try:
            return int(float(payload.get(key) or 0))
        except (TypeError, ValueError):
            return 0

    async def _ground_page_candidates(
        self,
        candidates: list[dict],
        query_multivector,
        tenant_ids: list[str],
        kb_ids: list[str],
        max_ground: int = 5,
        parser_config: dict | None = None,
        patch_layout=None,
    ) -> list[dict]:
        """Run patch-to-structure IoU grounding on top page-level vision candidates.

        For each page candidate (not already a region), retrieves the full
        vision_late multivector and computes per-patch relevance to find the
        focus region.  Adds 'grounded_bbox' to the candidate payload when found.

        Invariant 206: ``patch_layout(width, height, num_tokens)`` is the query
        model's exact patch layout (``PatchLayout`` or None). Without one a page
        is not grounded: a guessed grid shears the box across the page.
        """
        from rag.utils.patch_grounding import ground_patches_to_region
        from rag.utils.vision_rag import vision_iou_threshold, vision_patch_percentile, vision_patch_snap

        page_candidates = [
            c for c in candidates
            if str(c["payload"].get(VISION_SCOPE_FIELD, "")).strip().lower() != "region"
            and self._payload_int(c["payload"], "image_width") > 0
            and self._payload_int(c["payload"], "image_height") > 0
        ][:max_ground]
        if not page_candidates or query_multivector is None:
            return candidates
        if patch_layout is None:
            logging.info("Patch grounding: 0/%d page candidates grounded, no patch layout for the vision model", len(page_candidates))
            return candidates

        query_mv = np.asarray(query_multivector, dtype=np.float32)
        if query_mv.ndim != 2:
            return candidates

        # Collect point IDs and resolve collection names
        point_ids = [c["id"] for c in page_candidates]
        collection_names = await thread_pool_exec(self._vision_collection_names, tenant_ids, kb_ids)

        # Retrieve vision_late multivectors across every matching collection.
        vectors_map = {}
        for cname in collection_names:
            missing_ids = [pid for pid in point_ids if pid not in vectors_map]
            if not missing_ids:
                break
            try:
                batch = await thread_pool_exec(
                    self.dataStore.retrieve_vision_vectors,
                    missing_ids,
                    cname,
                )
                vectors_map.update(batch)
            except Exception as exc:
                logging.warning("Patch grounding: vision vectors could not be read from %s: %s", cname, exc)

        if not vectors_map:
            return candidates

        snap = vision_patch_snap(parser_config)
        regions_by_candidate = await self._snap_regions_by_candidate(page_candidates, tenant_ids, kb_ids) if snap else {}
        grounded = 0
        no_layout = 0
        for candidate in page_candidates:
            vec_data = vectors_map.get(candidate["id"])
            if vec_data is None:
                continue
            late_vec = vec_data.get("vision_late")
            if late_vec is None:
                continue
            doc_mv = np.asarray(late_vec, dtype=np.float32)
            if doc_mv.ndim != 2:
                continue
            img_w = self._payload_int(candidate["payload"], "image_width")
            img_h = self._payload_int(candidate["payload"], "image_height")
            layout = patch_layout(img_w, img_h, doc_mv.shape[0])
            if layout is None:
                no_layout += 1
                continue

            # Invariant 208: parser regions are mapped into this image's pixels through its vision_frame, so a box can
            # snap to one. The §13 box rule was measured without snapping, so it stays off unless the knob is on.
            bbox = ground_patches_to_region(
                query_mv, doc_mv, img_w, img_h, layout,
                parser_regions=regions_by_candidate.get(candidate["id"]) or None,
                iou_threshold=vision_iou_threshold(parser_config),
                percentile=vision_patch_percentile(parser_config),
            )
            if bbox is not None:
                candidate["payload"]["grounded_bbox"] = list(bbox)
                # Invariant 207: the box is in pixels of this image; a crop is cut only from it.
                candidate["payload"]["grounded_image_id"] = candidate["payload"].get("img_id", "")
                grounded += 1

        if grounded or no_layout:
            logging.info("Patch grounding: localized %d/%d page candidates, %d without a patch layout",
                         grounded, len(page_candidates), no_layout)
        if snap:
            logging.info("Patch grounding: snapping on, %d/%d page candidates with mapped parser regions",
                         sum(1 for regions in regions_by_candidate.values() if regions), len(page_candidates))
        return candidates

    async def _snap_regions_by_candidate(self, page_candidates: list[dict], tenant_ids: list[str], kb_ids: list[str]) -> dict[str, list[tuple[int, int, int, int]]]:
        """Invariant 208: each framed page candidate's parser regions, in pixels of the candidate's image.

        The regions are the parser blocks of the page's own text chunks (``source_blocks_json`` positions, else the
        chunk's ``position_int``) on that page, mapped through the page's ``vision_frame``. A page without a frame
        has no regions, so it is never snapped.
        """
        framed: dict[str, tuple[dict, int, list[str]]] = {}
        for candidate in page_candidates:
            payload = candidate["payload"]
            frame = frame_for_image(payload.get(VISION_FRAME_FIELD), payload.get("img_id"))
            pages = payload.get("page_num_int") or []
            if frame is None or not pages:
                continue
            chunk_ids = [str(chunk_id) for chunk_id in payload.get(VISION_SOURCE_CHUNK_IDS_FIELD) or [] if chunk_id]
            framed[candidate["id"]] = (frame, int(pages[0]), chunk_ids)
        chunk_ids = list(dict.fromkeys(chunk_id for _, _, ids in framed.values() for chunk_id in ids))
        if not chunk_ids:
            return {}
        fields = ["position_int", "source_blocks_json"]
        res = await thread_pool_exec(
            self.dataStore.search, fields, [], {"id": chunk_ids, "available_int": 1}, [], OrderByExpr(),
            0, len(chunk_ids), [index_name(tid) for tid in tenant_ids], kb_ids,
        )
        chunks = self.dataStore.get_fields(res, fields) or {}
        regions_by_candidate: dict[str, list[tuple[int, int, int, int]]] = {}
        for candidate_id, (frame, page, ids) in framed.items():
            regions: list[tuple[int, int, int, int]] = []
            for chunk_id in ids:
                for positions in _parser_block_positions(chunks.get(chunk_id) or {}):
                    on_page = [pos for pos in positions if pos[0] == page]
                    if not on_page:
                        continue
                    box = (min(p[1] for p in on_page), min(p[3] for p in on_page),
                           max(p[2] for p in on_page), max(p[4] for p in on_page))
                    mapped = points_to_stored_pixels(box, frame)
                    if mapped is not None and mapped not in regions:
                        regions.append(mapped)
            regions_by_candidate[candidate_id] = regions
        return regions_by_candidate

    async def _fetch_text_chunks_by_ids(self, tenant_ids: list[str], kb_ids: list[str], chunk_ids: list[str], vector_column: str | None = None):
        if not chunk_ids:
            return {}
        fields = self._base_chunk_fields()
        if vector_column and vector_column not in fields:
            fields = fields + [vector_column]
        res = await thread_pool_exec(
            self.dataStore.search,
            fields,
            [],
            {"id": list(dict.fromkeys(chunk_ids)), "available_int": 1},
            [],
            OrderByExpr(),
            0,
            len(chunk_ids),
            [index_name(tid) for tid in tenant_ids],
            kb_ids,
        )
        return self.dataStore.get_fields(res, fields + ["_score"])

    def _hydrate_non_text_candidate(self, candidate: dict, text_chunk_map: dict, vector_column: str | None = None):
        payload = candidate["payload"]
        # A tier1 GROUP hit is ranked as ITSELF — chunk_id = artifact_group_id — never
        # as its first member (RFC §5/§6). Taking source_chunk_ids_kwd[0] would emit a
        # child id (breaks citations/collapse) and its joined OCR. Member crops/OCR
        # stay per-member for the grounder (§7). Never carry a mom_id on a GROUP: a
        # leftover mom_id would let live retrieval_by_children swap the GROUP back to a
        # stock parent.
        if str(payload.get(VISION_SCOPE_FIELD, "") or "").strip().lower() == VISION_SCOPE_GROUP:
            ranked = {
                "chunk_id": payload.get("artifact_group_id") or candidate["id"],
                "content_ltks": payload.get("content_ltks", ""),
                "content_with_weight": payload.get("content_with_weight", ""),
                "doc_id": payload.get("doc_id", ""),
                "docnm_kwd": payload.get("docnm_kwd", ""),
                "kb_id": payload.get("kb_id", ""),
                "important_kwd": payload.get("important_kwd", []),
                "image_id": "",
                "similarity": 0.0,
                "vector_similarity": 0.0,
                "term_similarity": 0.0,
                "vector": [],
                "positions": [],
                "page_num": payload.get("page_num_int"),
                "doc_type_kwd": payload.get("doc_type_kwd", ""),
                "mom_id": "",
                "modality": "vision",
                "source_branch": candidate["source"],
                "vision_scope": VISION_SCOPE_GROUP,
                "artifact_group_id": payload.get("artifact_group_id", ""),
                "artifact_group_kind": payload.get("artifact_group_kind", ""),
                "artifact_group_region_ids": payload.get("artifact_group_region_ids", []),
            }
            return self._apply_vision_payload(ranked, payload)
        for chunk_id in payload.get(VISION_SOURCE_CHUNK_IDS_FIELD, []) or []:
            chunk = text_chunk_map.get(chunk_id)
            if not chunk:
                continue
            ranked = self._build_ranked_chunk(chunk_id, chunk, 0.0, 0.0, 0.0, vector_column)
            ranked = self._apply_vision_payload(ranked, payload)
            ranked["modality"] = "vision"
            ranked["source_branch"] = candidate["source"]
            ranked["positions"] = payload.get("position_int", ranked.get("positions", []))
            ranked["page_num"] = payload.get("page_num_int", ranked.get("page_num"))
            ranked["vision_scope"] = payload.get(VISION_SCOPE_FIELD, ranked.get("vision_scope", ""))
            if payload.get("grounded_bbox"):
                ranked["grounded_bbox"] = list(payload.get("grounded_bbox") or [])
            return ranked
        ranked = {
            "chunk_id": candidate["id"],
            "content_ltks": payload.get("content_ltks", ""),
            "content_with_weight": payload.get("content_with_weight", ""),
            "doc_id": payload.get("doc_id", ""),
            "docnm_kwd": payload.get("docnm_kwd", ""),
            "kb_id": payload.get("kb_id", ""),
            "important_kwd": payload.get("important_kwd", []),
            "image_id": payload.get("img_id", ""),
            "similarity": 0.0,
            "vector_similarity": 0.0,
            "term_similarity": 0.0,
            "vector": [],
            "positions": payload.get("position_int", []),
            "page_num": payload.get("page_num_int"),
            "doc_type_kwd": payload.get("doc_type_kwd", ""),
            "mom_id": payload.get("mom_id", ""),
            "modality": "vision",
            "source_branch": candidate["source"],
            "vision_scope": payload.get(VISION_SCOPE_FIELD, ""),
            "grounded_bbox": list(payload.get("grounded_bbox") or []),
        }
        return self._apply_vision_payload(ranked, payload)

    @staticmethod
    def _is_group_point(chunk: dict) -> bool:
        """A tier1 GROUP point (ordinary or vision), never one of its members: a GROUP carries
        ``vision_scope == group`` and ``artifact_group_kind``; a member only carries its
        ``artifact_group_id``/``artifact_group_ord`` stamp."""
        scope = str(chunk.get(VISION_SCOPE_FIELD) or chunk.get("vision_scope") or "").strip().lower()
        return scope == VISION_SCOPE_GROUP or bool(chunk.get("artifact_group_kind"))

    @staticmethod
    def _exclude_group_points(must_not: dict | None) -> dict:
        """Invariant 157: GROUP points are display + link data, never retrieval units. Exclude them
        STORE-SIDE (they carry ``artifact_group_kind``; members do not) so they never take a
        bounded top-K slot. Composes with the caller's ``must_not`` (e.g. ``compile_kwd``)."""
        composed = dict(must_not or {})
        existing = composed.get("exists")
        fields = [existing] if isinstance(existing, str) else list(existing or [])
        if "artifact_group_kind" not in fields:
            fields.append("artifact_group_kind")
        composed["exists"] = fields[0] if len(fields) == 1 else fields
        return composed

    @staticmethod
    def _exclude_navigation_points(must_not: dict | None) -> dict:
        """Invariant 160: navigation content (TOC / back-of-book index, `navigation_kind_kwd`) points at
        content, it is not content — exclude it STORE-SIDE from ranked retrieval, composed with the
        caller's ``must_not`` (incl. the GROUP exclusion). Nothing is deleted: ``chunk_list`` and
        document views still read it."""
        composed = dict(must_not or {})
        existing = composed.get("exists")
        fields = [existing] if isinstance(existing, str) else list(existing or [])
        if NAVIGATION_KIND_FIELD not in fields:
            fields.append(NAVIGATION_KIND_FIELD)
        composed["exists"] = fields[0] if len(fields) == 1 else fields
        return composed

    @staticmethod
    def _exclude_structure_graph_rows(must_not: dict | None) -> dict:
        """Invariant 229: structure-compile entity/relation rows are read through the structure API only, never as
        ranked evidence. They are the only `knowledge_graph_kwd` entity/relation rows at `available_int` 1 (GraphRAG
        and visual-graph rows are 0). An equality, not `exists`: wiki pages and mind maps carry other
        `knowledge_graph_kwd` values and stay. Composed with the caller's ``must_not`` and the `exists` list."""
        composed = dict(must_not or {})
        existing = composed.get("knowledge_graph_kwd")
        kinds = [existing] if isinstance(existing, str) else list(existing or [])
        for kind in STRUCTURE_GRAPH_ROW_KINDS:
            if kind not in kinds:
                kinds.append(kind)
        composed["knowledge_graph_kwd"] = kinds
        return composed

    @staticmethod
    def _drop_navigation_candidates(candidates: list[dict]) -> list[dict]:
        """Invariant 160 guard behind the store-side exclusion (text ``ranked_chunk`` / vision
        ``payload``). A drop means the store filter missed a navigation point and is logged."""
        kept = [c for c in candidates if not is_navigation_chunk(c.get("ranked_chunk") or c.get("payload") or {})]
        if len(kept) != len(candidates):
            logging.warning("retrieval: %d navigation point(s) reached a candidate list despite the store-side exclusion; dropped",
                            len(candidates) - len(kept))
        return kept

    @classmethod
    def _drop_group_candidates(cls, candidates: list[dict]) -> tuple[list[dict], int]:
        """Invariant 157 guard behind the store-side exclusion: drop any GROUP point that still
        reached a candidate list (text ``ranked_chunk`` or pre-RRF vision ``payload``) and keep
        every member exactly where it ranked — members are never folded into their GROUP.
        Returns ``(kept, dropped)``; a drop means the store filter missed a GROUP and is logged."""
        kept = [c for c in candidates if not cls._is_group_point(c.get("ranked_chunk") or c.get("payload") or {})]
        dropped = len(candidates) - len(kept)
        if dropped:
            logging.warning("retrieval: %d GROUP point(s) reached a candidate list despite the store-side exclusion; dropped", dropped)
        return kept, dropped

    @staticmethod
    def _group_member_highlight(layout_json, member_id: str) -> dict | None:
        """The cited member's box inside its GROUP display panel, as fractions of the panel
        (``display_members_json`` is written by the panel stitch). None when the member has no
        crop in the panel (a text member) or the layout is absent/unreadable (logged)."""
        if not layout_json or not member_id:
            return None
        try:
            layout = json.loads(layout_json) if isinstance(layout_json, str) else layout_json
            width, height = float(layout["width"]), float(layout["height"])
            for member in layout.get("members") or []:
                if str(member.get("id")) == str(member_id) and width > 0 and height > 0:
                    return {
                        "left": 0.0,
                        "top": round(float(member["top"]) / height, 6),
                        "width": round(float(member["width"]) / width, 6),
                        "height": round(float(member["height"]) / height, 6),
                    }
        except Exception:
            logging.warning("annotate_group_displays: unreadable display_members_json for member %s", member_id, exc_info=True)
        return None

    async def annotate_group_displays(self, chunks: list[dict], kb_ids: list[str]) -> list[dict]:
        """Invariant 157: give every returned member of an artifact GROUP its group's display panel
        (``group_display_image_id``), the group kind, and the member's own box inside that panel
        (``group_display_highlight``) — for the citation hover only; the member stays the cited
        unit with its own crop. Batched per KB (one scoped lookup per store), enrichment-gated per
        KB, idempotent (an annotated chunk is skipped), so callers that rebuild chunk dicts after
        ``retrieval()`` (TOC / children substitution) may call it again. A missing group, an
        OCR-only group (no panel) or a failed lookup leaves the member exactly as without groups;
        failures are logged."""
        from api.db.services.knowledgebase_service import KnowledgebaseService
        from rag.utils.vision_rag import is_artifact_enrichment_enabled_for_doc

        targets = [
            c for c in chunks or []
            if isinstance(c, dict) and str(c.get("artifact_group_id") or "")
            and "group_display_image_id" not in c and not self._is_group_point(c)
        ]
        if not targets:
            return chunks
        try:
            kb_info = {
                str(kb.id): (kb.tenant_id, is_artifact_enrichment_enabled_for_doc(None, kb.parser_config or {}), int(kb.vision_generation))
                for kb in KnowledgebaseService.get_by_ids(kb_ids) or []
            }
        except Exception:
            logging.exception("annotate_group_displays: KB resolve failed; members stay unannotated")
            return chunks

        wanted: dict[str, dict[str, set]] = defaultdict(lambda: defaultdict(set))  # kb -> gid -> doc_ids
        for c in targets:
            wanted[str(c.get("kb_id") or "")][str(c["artifact_group_id"])].add(str(c.get("doc_id") or ""))
        fields = ["artifact_group_id", "kb_id", "doc_id", "display_img_id", "display_members_json", "artifact_group_kind", VISION_SCOPE_FIELD]
        groups: dict[tuple, dict] = {}
        for kb_id, gid_docs in wanted.items():
            tenant_id, enabled, vision_generation = kb_info.get(kb_id, (None, False, None))
            if not tenant_id or not enabled:
                continue
            remaining = set(gid_docs)
            doc_ids = sorted({d for docs in gid_docs.values() for d in docs})
            # Ordinary GROUPs live in the text index, vision GROUPs in the KB's vision collection (its current
            # generation, RC-267, from the rows read above).
            for idx in (index_name(tenant_id), vision_index_name(tenant_id, kb_id, generation=vision_generation)):
                if not remaining:
                    break
                try:
                    if not self.dataStore.index_exist(idx, kb_id):
                        continue
                    res = await thread_pool_exec(
                        self.dataStore.search, fields, [], {"id": sorted(remaining), "doc_id": doc_ids}, [],
                        OrderByExpr(), 0, len(remaining), idx, [kb_id],
                    )
                    found = self.dataStore.get_fields(res, fields) or {}
                except Exception:
                    logging.exception("annotate_group_displays: group lookup failed idx=%s kb=%s", idx, kb_id)
                    continue
                for pid, point in found.items():
                    gid = str(point.get("artifact_group_id") or pid)
                    if gid in remaining and str(point.get("kb_id")) == kb_id and self._is_group_point(point):
                        groups[(kb_id, gid)] = point
                        remaining.discard(gid)
            if remaining:
                logging.info("annotate_group_displays: %d group(s) not found kb=%s (remint race or deleted)", len(remaining), kb_id)

        for c in targets:
            point = groups.get((str(c.get("kb_id") or ""), str(c["artifact_group_id"])))
            if not point or point.get("doc_id") != c.get("doc_id"):
                continue  # never attach another document's panel
            panel = str(point.get("display_img_id") or "")
            if not panel:
                continue  # OCR-only group: nothing to show beyond the member itself
            c["group_display_image_id"] = panel
            # Its own key: artifact_group_kind marks a GROUP point and must never appear on a member.
            c["group_display_kind"] = point.get("artifact_group_kind", "")
            highlight = self._group_member_highlight(point.get("display_members_json"), c.get("chunk_id") or c.get("id"))
            if highlight:
                c["group_display_highlight"] = highlight
        return chunks

    def _weighted_rrf_candidates(
        self,
        text_candidates: list[dict],
        sparse_candidates: list[dict],
        vision_candidates: list[dict],
        parser_config: dict,
        rrf_weights: str | None = None,
        rrf_k: int | None = None,
    ):
        """Reciprocal Rank Fusion across text, sparse, vision branches.

        ## Why this is rank-based and unweighted by default

        RRF (Cormack et al. 2009) was invented to solve the cross-source score
        incomparability problem: raw scores from different retrieval branches
        live in different value spaces (sparse cosine vs ColPali MaxSim vs
        BM25) and cannot be directly summed or compared. RRF discards raw
        scores and works on ranks — rank-1 in any branch contributes the same
        ``1 / (k + 1)`` to the fused score, regardless of the underlying
        scoring function.

        For cross-modal fairness (text-only docs like epub/html competing with
        vision-bearing PDFs), per-branch weight tuning is the wrong tool: it
        cannot calibrate which branch's rank-1 is "better" because ranks aren't
        score-comparable to begin with. The correct calibration layer is the
        cross-encoder rerank applied AFTER fusion on the merged top-K — see
        ``Dealer.retrieval`` and the ``rerank_mdl`` integration.

        ## Defaults vs explicit overrides

        - **Default** (no ``rrf_weights`` arg, no ``vision_rrf_weights`` in
          parser_config): all branches receive equal weight ``1/3``. Unweighted
          RRF. This is the SOTA-defensible fallback and the correct input for
          the cross-encoder when one IS configured (the cross-encoder
          re-scores the merged top-K, so RRF weights become inconsequential).
        - **Explicit override**: when the caller or parser_config sets
          ``vision_rrf_weights``/``rrf_weights`` to a non-empty string, those
          weights are honored. Kept for KBs with pure-vision or pure-text
          corpora where a user has measured that manual weight tuning improves
          recall (no cross-modal comparability problem when only one modality
          exists). For mixed-modality KBs, configure a reranker instead.
        """
        explicit_override = rrf_weights or parser_config.get("vision_rrf_weights")
        if explicit_override:
            text_weight, sparse_weight, vision_weight = parse_rrf_weights(explicit_override)
        else:
            # Unweighted RRF default — all branches contribute on equal rank footing.
            equal = 1.0 / 3.0
            text_weight = sparse_weight = vision_weight = equal
        rrf_k = int(rrf_k or parser_config.get("vision_rrf_k", 60) or 60)
        logging.info(
            "RRF fusion: %d text, %d sparse, %d vision candidates; weights=%.2f/%.2f/%.2f k=%d override=%s",
            len(text_candidates), len(sparse_candidates), len(vision_candidates),
            text_weight, sparse_weight, vision_weight, rrf_k,
            bool(explicit_override),
        )
        merged = OrderedDict()

        def add_branch(candidates: list[dict], branch_name: str, weight: float):
            if not candidates or weight <= 0:
                return
            for rank, candidate in enumerate(candidates, start=1):
                candidate_key = candidate["candidate_key"]
                if candidate_key not in merged:
                    merged[candidate_key] = {"score": 0.0, "text": None, "page_sparse": None, "vision": None}
                merged[candidate_key]["score"] += weight / (rrf_k + rank)
                if merged[candidate_key][branch_name] is None:
                    merged[candidate_key][branch_name] = candidate

        add_branch(text_candidates, "text", text_weight)
        add_branch(sparse_candidates, "page_sparse", sparse_weight)
        add_branch(vision_candidates, "vision", vision_weight)

        fused = sorted(merged.values(), key=lambda item: item["score"], reverse=True)
        for i, entry in enumerate(fused[:10]):
            branches = [b for b in ("text", "page_sparse", "vision") if entry.get(b)]
            entry["rrf_score"] = entry.get("rrf_score", entry.get("score", 0.0))
            entry["retrieval_branches"] = entry.get("retrieval_branches", branches)
            key = (entry.get("text") or {}).get("candidate_key") or (entry.get("vision") or {}).get("candidate_key") or (entry.get("page_sparse") or {}).get("candidate_key") or "?"
            logging.info("RRF rank %d: score=%.6f branches=%s key=%s", i + 1, entry["score"], "+".join(branches), key)
        for entry in fused[10:]:
            branches = [b for b in ("text", "page_sparse", "vision") if entry.get(b)]
            entry["rrf_score"] = entry.get("rrf_score", entry.get("score", 0.0))
            entry["retrieval_branches"] = entry.get("retrieval_branches", branches)
        return fused

    async def get_vector(self, txt, emb_mdl, top_k=10, num_candidates=20, similarity=0.1):
        qv, _ = await thread_pool_exec(emb_mdl.encode_queries, txt)
        shape = np.array(qv).shape
        if len(shape) > 1:
            raise Exception(f"Dealer.get_vector returned array's shape {shape} doesn't match expectation(exact one dimension).")
        embedding_data = [get_float(v) for v in qv]
        vector_column_name = dense_vector_field_name(len(embedding_data))
        return MatchDenseExpr(
            vector_column_name,
            embedding_data,
            "float",
            "cosine",
            top_k,
            {"similarity": similarity, "num_candidates": num_candidates},
        )

    async def _existing_doc_ids(self, doc_ids: list[str]) -> set[str]:
        if not doc_ids:
            return set()

        unique_doc_ids = list(dict.fromkeys(doc_ids))
        now = time.time()

        # Fast path: serve every doc_id from the short-lived cache if it is fresh.
        with self._doc_exists_lock:
            cached = {d: v for d, v in self._doc_exists_cache.items() if now - v[0] < self._DOC_EXISTS_TTL}
            hit = {d for d in unique_doc_ids if d in cached and cached[d][1]}
            miss = [d for d in unique_doc_ids if d not in cached]

        if not miss:
            return hit

        # Run the existence check on the MAIN thread against the shared peewee pool.
        # Doing it through ``thread_pool_exec`` spins up a fresh thread per call; the
        # pooled MySQL connection gets bound to that (short-lived) thread's local pool
        # and, once the thread is torn down, stays locked in the dead thread — a leak
        # that exhausts the connection pool under fan-out / ReAct concurrency (hundreds
        # of MaxConnectionsExceeded). Reusing the main thread's pool keeps connections
        # returning properly; the query itself is small and the cache makes this rare.
        from api.db.services.document_service import DocumentService

        found = {row["id"] for row in DocumentService.get_by_ids(miss).dicts()}

        # Merge results; a missing doc is recorded as False so repeat queries skip it too.
        with self._doc_exists_lock:
            for d in miss:
                self._doc_exists_cache[d] = (now, d in found)
            # Bound the cache so it cannot grow unbounded across many documents.
            while len(self._doc_exists_cache) > 4096:
                self._doc_exists_cache.popitem(last=False)

        return hit.union(found)

    async def _prune_deleted_chunks(self, sres: SearchResult) -> SearchResult:
        # Temporary safety net:
        # Some delete paths can leave stale chunks in the doc store if the DB row
        # is removed but the vector record is not fully cleaned up. We filter those
        # chunks here so chat/retrieval does not surface content from deleted docs.
        # Keep this as a fallback, not as the primary delete mechanism.
        chunk_doc_ids = [chunk.get("doc_id") for chunk in sres.field.values() if chunk and chunk.get("doc_id")]
        if not chunk_doc_ids:
            return sres

        existing_doc_ids = await self._existing_doc_ids(chunk_doc_ids)
        if len(existing_doc_ids) == len(set(chunk_doc_ids)):
            return sres

        filtered_ids = []
        filtered_field = {}
        filtered_highlight = {} if sres.highlight else sres.highlight
        removed = 0

        for chunk_id in sres.ids:
            chunk = sres.field.get(chunk_id)
            if not chunk or chunk.get("doc_id") not in existing_doc_ids:
                removed += 1
                continue

            filtered_ids.append(chunk_id)
            filtered_field[chunk_id] = chunk
            if sres.highlight and chunk_id in sres.highlight:
                filtered_highlight[chunk_id] = sres.highlight[chunk_id]

        if removed:
            logging.warning("Pruned %s stale chunks whose documents no longer exist.", removed)

        return self.SearchResult(
            total=len(filtered_ids),
            ids=filtered_ids,
            query_vector=sres.query_vector,
            field=filtered_field,
            highlight=filtered_highlight,
            aggregation=sres.aggregation,
            keywords=sres.keywords,
            group_docs=sres.group_docs,
            backend_ranked=sres.backend_ranked,
            query_sparse_vector=sres.query_sparse_vector,
            retrieval_vector_field=sres.retrieval_vector_field,
            total_relation=sres.total_relation,
            total_scope=sres.total_scope,
            aggregation_scope=sres.aggregation_scope,
        )

    def get_filters(self, req):
        condition = dict()
        for key, field in {"kb_ids": "kb_id", "doc_ids": "doc_id"}.items():
            if key in req and req[key] is not None:
                condition[field] = req[key]
        # TODO(yzc): `available_int` is nullable however infinity doesn't support nullable columns.
        for key in ["id", "knowledge_graph_kwd", "available_int", "entity_kwd", "from_entity_kwd", "to_entity_kwd", "removed_kwd", "important_kwd", "visual_graph_kwd"]:
            if key in req and req[key] is not None:
                condition[key] = req[key]
        if isinstance(req.get("must_not"), dict):
            condition["must_not"] = req["must_not"]
        if req.get("exists"):
            condition["exists"] = req["exists"]
        return condition

    @staticmethod
    def _top_level_clause_count(query_text: str) -> int:
        """Number of top-level clauses a query_string query contributes to
        minimum_should_match: parenthesized groups and quoted phrases count
        as one clause each."""
        count, depth, in_quotes, in_token = 0, 0, False, False
        for ch in query_text:
            if ch == '"':
                in_quotes = not in_quotes
                in_token = True
            elif not in_quotes and ch == "(":
                depth += 1
                in_token = True
            elif not in_quotes and ch == ")":
                depth = max(0, depth - 1)
            elif ch.isspace():
                if depth == 0 and not in_quotes and in_token:
                    count += 1
                    in_token = False
            else:
                in_token = True
        return count + (1 if in_token else 0)

    def _augment_symbol_aliases(self, match_text, qst, symbol_domains):
        """Symbol-map contract: every alias of a concept mentioned in the query
        becomes a full-text search term at the SAME weight as the surface term
        the user typed (a hit on any spelling counts equally). Domain-scoped;
        no-op when no symbol domain is resolved. Additive to the FulltextQueryer
        output — never touches the hot query builder.

        Each concept's aliases are appended as ONE parenthesized group, and a
        fractional minimum_should_match is frozen at its pre-augmentation
        absolute clause floor: ES-family engines apply the percentage over ALL
        top-level clauses, so flat appended alias clauses silently raise the
        floor and drop documents that match only the user's original terms
        (verified on ES 9.2.2: a doc matching 2 of 6 clauses at 30% matched;
        +8 flat alias clauses at 30% dropped it; the absolute floor restored
        it)."""
        if not symbol_domains or match_text is None:
            return match_text
        try:
            from rag.utils.symbol_lexicon import get_symbol_lexicon

            pairs = get_symbol_lexicon().query_concept_aliases(qst, symbol_domains)
            if not pairs:
                return match_text
            frags: list[str] = []
            structured_groups: list[list[str]] = []
            for surface, aliases in pairs:
                try:
                    weights = self.qryr.tw.weights([surface], preprocess=True)
                    w = max((wt for _t, wt in weights), default=1.0)
                except Exception:
                    w = 1.0
                terms: list[str] = []
                group: list[str] = []
                for alias in [surface, *aliases]:
                    cleaned = re.sub(r'["^]', "", alias).strip()
                    if not cleaned:
                        continue
                    if cleaned not in group:
                        group.append(cleaned)
                    terms.append('"%s"^%.4f' % (cleaned, w) if " " in cleaned else "%s^%.4f" % (cleaned, w))
                if terms:
                    frags.append("(" + " ".join(terms) + ")")
                if group and group not in structured_groups:
                    structured_groups.append(group)
            if frags:
                base = match_text.matching_text or ""
                if match_text.extra_options is None:
                    match_text.extra_options = {}
                if isinstance(match_text.extra_options, dict):
                    msm = match_text.extra_options.get("minimum_should_match")
                    if isinstance(msm, float) and 0 < msm < 1:
                        match_text.extra_options["minimum_should_match"] = int(msm * self._top_level_clause_count(base))
                match_text.symbol_alias_groups = structured_groups
                match_text.matching_text = (base + " " + " ".join(frags)).strip()
        except Exception:
            logging.exception("symbol-alias equal-weight augmentation failed")
        return match_text

    async def search(self, req, idx_names: str | list[str], kb_ids: list[str], emb_mdl=None, highlight: bool | list | None = None, rank_feature: dict | None = None):
        if highlight is None:
            highlight = False

        filters = self.get_filters(req)
        orderBy = OrderByExpr()

        pg = int(req.get("page", 1)) - 1
        # Result pagination is independent of the KNN candidate pool size.
        ps = int(req.get("size", 30))
        offset, limit = pg * ps, ps

        knn_top_k = int(req.get("knn_top_k", 1024))
        knn_num_candidates = int(req.get("knn_num_candidates", 2048))

        src = req.get(
            "fields",
            [
                "docnm_kwd",
                "content_ltks",
                "kb_id",
                "img_id",
                "title_tks",
                "important_kwd",
                "position_int",
                "doc_id",
                "chunk_order_int",
                "page_num_int",
                "top_int",
                "create_timestamp_flt",
                "knowledge_graph_kwd",
                "question_kwd",
                "question_tks",
                "doc_type_kwd",
                "artifact_label",
                "artifact_relation",
                "artifact_relation_ver",
                "artifact_boundary_json",
                "display_img_id",
                "display_position_int",
                "available_int",
                "content_with_weight",
                "mom_id",
                # Tier1 artifact-group GROUP fields (RFC §5) — see _base_chunk_fields.
                VISION_SCOPE_FIELD,
                "artifact_group_id",
                "artifact_group_kind",
                VISION_SOURCE_CHUNK_IDS_FIELD,
                PAGERANK_FLD,
                TAG_FLD,
                "row_id()",
            ],
        )
        # Ordered: get_highlight marks keywords in list order, so a set made highlights
        # depend on the process hash seed.
        kwds = {}

        qst = req.get("question", "")
        q_vec = []
        q_sparse_vec = None
        retrieval_vector_field = None
        backend_ranked = False
        if not qst:
            if req.get("sort"):
                orderBy.asc("chunk_order_int")
                orderBy.asc("page_num_int")
                orderBy.asc("top_int")
                orderBy.desc("create_timestamp_flt")
            res = self.dataStore.search(src, [], filters, [], orderBy, offset, limit, idx_names, kb_ids)
            total = self.dataStore.get_total(res)
            logging.debug("Dealer.search TOTAL: {}".format(total))
        else:
            # Fork: keep engine-side highlight fields. The Qdrant adapter only
            # builds hit highlights for requested fields (upstream #19488 sets
            # this to [] because its ES/Infinity get_highlight regex the source).
            highlightFields = ["content_ltks", "title_tks"]
            if not highlight:
                highlightFields = []
            elif isinstance(highlight, list):
                highlightFields = highlight
            matchText, keywords = self.qryr.question(qst, min_match=0.3)
            matchText = self._augment_symbol_aliases(matchText, qst, req.get("symbol_domains"))
            if emb_mdl is None:
                if settings.DOC_ENGINE_QDRANT:
                    alias_groups = getattr(matchText, "symbol_alias_groups", None) or []
                    q_sparse_vec = build_text_lexical_query(qst, alias_groups)
                    backend_ranked = True
                    if not getattr(q_sparse_vec, "indices", None):
                        # Qdrant rejects empty sparse queries.  More importantly,
                        # falling back to local MatchText scoring would revive the
                        # prohibited full-collection scroll path.
                        res = {"hits": {"total": {"value": 0, "relation": "eq", "scope": "exact"}, "hits": []}}
                        total = 0
                    else:
                        matchExprs = [MatchSparseExpr(TEXT_LEXICAL_VECTOR_NAME, q_sparse_vec, "dot", knn_top_k)]
                        if matchText is not None:
                            matchExprs.insert(0, matchText)
                        res = await thread_pool_exec(self.dataStore.search, src, highlightFields, filters, matchExprs, orderBy, offset, limit, idx_names, kb_ids, rank_feature=rank_feature)
                        total = self.dataStore.get_total(res)
                else:
                    if matchText is None:
                        # A token-empty expression must not become a filter-only
                        # query on connectors that ignore unknown/None match
                        # expressions: that would return unrelated chunks.
                        res = {"hits": {"total": {"value": 0, "relation": "eq", "scope": "exact"}, "hits": []}}
                        total = 0
                    else:
                        matchExprs = [matchText]
                        res = await thread_pool_exec(self.dataStore.search, src, highlightFields, filters, matchExprs, orderBy, offset, limit, idx_names, kb_ids, rank_feature=rank_feature)
                        total = self.dataStore.get_total(res)
                logging.debug("Dealer.search TOTAL: {}".format(total))
            else:
                matchDense = await self.get_vector(qst, emb_mdl, top_k=knn_top_k, num_candidates=knn_num_candidates, similarity=req.get("similarity", 0.1))
                q_vec = matchDense.embedding_data
                # ES path no longer fetches chunk vectors here. The clean
                # cosine score is recovered later via a second KNN-only call
                # in retrieval(); chunk vectors are fetched on demand for
                # citations (see Dealer.fetch_chunk_vectors). OceanBase
                # still relies on local rerank against chunk vectors, so
                # keep pulling them for that backend.
                if settings.DOC_ENGINE_OCEANBASE or settings.DOC_ENGINE_SERENEDB:
                    src.append(f"q_{len(q_vec)}_vec")

                matchExprs = [expr for expr in (matchText, matchDense) if expr is not None]
                fusionExpr = None
                if settings.DOC_ENGINE_QDRANT and hasattr(emb_mdl, "supports_sparse") and emb_mdl.supports_sparse():
                    # ColPali/ColQwen PR hook:
                    # add the visual query object here and mark the result as a
                    # backend-ranked multimodal retrieval instead of text hybrid.
                    q_sparse_vec, _ = await thread_pool_exec(emb_mdl.encode_sparse_queries, qst)
                    if q_sparse_vec is not None and getattr(q_sparse_vec, "indices", None):
                        matchExprs.append(MatchSparseExpr(SPARSE_VECTOR_NAME, q_sparse_vec, "dot", knn_top_k))
                        fusionExpr = FusionExpr("rrf", knn_top_k)
                        backend_ranked = True
                    elif matchText is not None:
                        fusionExpr = FusionExpr("weighted_sum", knn_top_k, {"weights": "0.05,0.95"})
                elif matchText is not None and (settings.DOC_ENGINE_INFINITY or settings.DOC_ENGINE_GAUSSDB):
                    # Upstream v0.27.1: these engines fuse with the caller's vector_similarity_weight.
                    # The fork-authoritative merge (bab0de076) kept the fixed weights below for
                    # them too, leaving build_fusion_expr dead and the dialog weight ignored.
                    vector_similarity_weight = float(req.get("vector_similarity_weight", 0.3))
                    logging.debug("Dealer.search fusion: knn_top_k=%s vector_similarity_weight=%s", knn_top_k, vector_similarity_weight)
                    fusionExpr = build_fusion_expr(knn_top_k, vector_similarity_weight)
                elif matchText is not None:
                    fusionExpr = FusionExpr("weighted_sum", knn_top_k, {"weights": "0.05,0.95"})
                if fusionExpr is not None:
                    matchExprs.append(fusionExpr)

                res = await thread_pool_exec(self.dataStore.search, src, highlightFields, filters, matchExprs, orderBy, offset, limit, idx_names, kb_ids, rank_feature=rank_feature)
                total = self.dataStore.get_total(res)
                logging.debug("Dealer.search TOTAL: {}".format(total))

                # If result is empty, try again with lower min_match
                if total == 0:
                    if filters.get("doc_id"):
                        res = await thread_pool_exec(self.dataStore.search, src, [], filters, [], orderBy, offset, limit, idx_names, kb_ids)
                        total = self.dataStore.get_total(res)
                    else:
                        matchText, _ = self.qryr.question(qst, min_match=0.1)
                        matchText = self._augment_symbol_aliases(matchText, qst, req.get("symbol_domains"))
                        matchDense.extra_options["similarity"] = 0.17
                        retry_exprs = [expr for expr in (matchText, matchDense) if expr is not None]
                        if q_sparse_vec is not None and getattr(q_sparse_vec, "indices", None):
                            retry_exprs.append(MatchSparseExpr(SPARSE_VECTOR_NAME, q_sparse_vec, "dot", knn_top_k))
                        if fusionExpr is not None and len(retry_exprs) > 1:
                            retry_exprs.append(fusionExpr)
                        res = await thread_pool_exec(self.dataStore.search, src, highlightFields, filters, retry_exprs,
                                                    orderBy, offset, limit, idx_names, kb_ids,
                                                    rank_feature=rank_feature)
                        total = self.dataStore.get_total(res)
                    logging.debug("Dealer.search 2 TOTAL: {}".format(total))

            for k in keywords:
                kwds.setdefault(k)
                for kk in rag_tokenizer.fine_grained_tokenize(k).split():
                    if len(kk) < 2:
                        continue
                    if kk in kwds:
                        continue
                    kwds.setdefault(kk)

        logging.debug(f"TOTAL: {total}")
        ids = self.dataStore.get_doc_ids(res)
        keywords = list(kwds)
        highlightDic = self.dataStore.get_highlight(res, keywords, "content_with_weight") if highlight else {}
        aggs = self.dataStore.get_aggregation(res, "docnm_kwd")
        total_relation, total_scope, aggregation_scope = self._result_scope_metadata(res)
        return self.SearchResult(
            total=total,
            ids=ids,
            query_vector=q_vec,
            query_sparse_vector=q_sparse_vec,
            retrieval_vector_field=retrieval_vector_field,
            aggregation=aggs,
            highlight=highlightDic,
            field=self.dataStore.get_fields(res, src + ["_score"]),
            keywords=keywords,
            backend_ranked=backend_ranked,
            total_relation=total_relation,
            total_scope=total_scope,
            aggregation_scope=aggregation_scope,
        )

    @staticmethod
    def trans2floats(txt):
        return [get_float(t) for t in txt.split("\t")]

    def insert_citations(self, answer, chunks, chunk_v, embd_mdl, tkweight=0.1, vtweight=0.9):
        assert len(chunks) == len(chunk_v)
        if not chunks:
            return answer, set([])
        pieces = re.split(r"(```)", answer)
        if len(pieces) >= 3:
            i = 0
            pieces_ = []
            while i < len(pieces):
                if pieces[i] == "```":
                    st = i
                    i += 1
                    while i < len(pieces) and pieces[i] != "```":
                        i += 1
                    if i < len(pieces):
                        i += 1
                    pieces_.append("".join(pieces[st:i]) + "\n")
                else:
                    # Sentence boundary regex includes Arabic punctuation (، ؛ ؟ ۔)
                    pieces_.extend(re.split(r"([^\|][；。？!！،؛؟۔\n]|[a-z\u0600-\u06FF][.?;!،؛؟][ \n])", pieces[i]))
                    i += 1
            pieces = pieces_
        else:
            # Sentence boundary regex includes Arabic punctuation (، ؛ ؟ ۔)
            pieces = re.split(r"([^\|][；。？!！،؛؟۔\n]|[a-z\u0600-\u06FF][.?;!،؛؟][ \n])", answer)
        for i in range(1, len(pieces)):
            if re.match(r"([^\|][；。？!！،؛؟۔\n]|[a-z\u0600-\u06FF][.?;!،؛؟][ \n])", pieces[i]):
                pieces[i - 1] += pieces[i][0]
                pieces[i] = pieces[i][1:]
        idx = []
        pieces_ = []
        for i, t in enumerate(pieces):
            if len(t) < 5:
                continue
            idx.append(i)
            pieces_.append(t)
        logging.debug("{} => {}".format(answer, pieces_))
        if not pieces_:
            return answer, set([])

        ans_v, _ = embd_mdl.encode(pieces_)
        query_dim = len(ans_v[0])
        for i in range(len(chunk_v)):
            chunk_dim = len(chunk_v[i])
            if query_dim == chunk_dim:
                continue
            chunk_v[i] = [0.0] * query_dim
            if chunk_dim:
                logging.warning(
                    "The dimension of query and chunk do not match: {} vs. {}".format(query_dim, chunk_dim))

        assert len(ans_v[0]) == len(chunk_v[0]), "The dimension of query and chunk do not match: {} vs. {}".format(len(ans_v[0]), len(chunk_v[0]))

        chunks_tks = [rag_tokenizer.tokenize(self.qryr.rmWWW(ck)).split() for ck in chunks]
        cites = {}
        thr = 0.63
        while thr > 0.3 and len(cites.keys()) == 0 and pieces_ and chunks_tks:
            for i, a in enumerate(pieces_):
                sim, tksim, vtsim = self.qryr.hybrid_similarity(ans_v[i], chunk_v, rag_tokenizer.tokenize(self.qryr.rmWWW(pieces_[i])).split(), chunks_tks, tkweight, vtweight)
                mx = np.max(sim) * 0.99
                logging.debug("{} SIM: {}".format(pieces_[i], mx))
                if mx < thr:
                    continue
                # Chunk order; a set made which four ties survive depend on the hash seed.
                cites[idx[i]] = [str(ii) for ii in range(len(chunk_v)) if sim[ii] > mx][:4]
            thr *= 0.8

        res = ""
        seted = set([])
        for i, p in enumerate(pieces):
            res += p
            if i not in idx:
                continue
            if i not in cites:
                continue
            for c in cites[i]:
                assert int(c) < len(chunk_v)
            for c in cites[i]:
                if c in seted:
                    continue
                res += f" [ID:{c}]"
                seted.add(c)

        return res, seted

    def _tag_feature_scores(self, query_rfea, search_res):
        rank_fea = []
        if not query_rfea:
            return np.zeros(len(search_res.ids), dtype=float)

        q_denor = np.sqrt(np.sum([s * s for t, s in query_rfea.items() if t != PAGERANK_FLD]))
        if q_denor == 0:
            return np.zeros(len(search_res.ids), dtype=float)
        for i in search_res.ids:
            nor, denor = 0, 0
            if not search_res.field[i].get(TAG_FLD):
                rank_fea.append(0)
                continue
            tag_feas = parse_tag_features(search_res.field[i].get(TAG_FLD), allow_json_string=True, allow_python_literal=True)
            if not tag_feas:
                rank_fea.append(0)
                continue
            for t, sc in tag_feas.items():
                if t in query_rfea:
                    nor += query_rfea[t] * sc
                denor += sc * sc
            if denor == 0:
                rank_fea.append(0)
            else:
                rank_fea.append(nor / np.sqrt(denor) / q_denor)
        return np.array(rank_fea, dtype=float) * 10.0

    def _rank_feature_scores(self, query_rfea, search_res):
        ## For rank feature(tag_fea) scores.
        pageranks = np.array([search_res.field[chunk_id].get(PAGERANK_FLD, 0) for chunk_id in search_res.ids], dtype=float)
        return self._tag_feature_scores(query_rfea, search_res) + pageranks

    async def _knn_scores(self, sres: "Dealer.SearchResult", idx_names: str | list[str], kb_ids: list[str]) -> dict[str, float]:
        """
        Second-pass ES call that returns the cosine similarity between the
        query embedding and each candidate chunk's embedding, filtered to the
        chunk ids the original search already surfaced. We rely on ES to do
        the vector math so the chunk vectors never leave the engine.
        """
        if not sres.ids or not sres.query_vector:
            return {}
        dim = len(sres.query_vector)
        matchDense = MatchDenseExpr(
            f"q_{dim}_vec",
            sres.query_vector,
            "float",
            "cosine",
            len(sres.ids),
            {"similarity": 0.0},
        )
        condition = {"id": list(sres.ids)}
        res = await thread_pool_exec(
            self.dataStore.search,
            [],  # no _source fields needed; we only want _id and _score
            [],
            condition,
            [matchDense],
            OrderByExpr(),
            0,
            len(sres.ids),
            idx_names,
            kb_ids,
        )
        return self.dataStore.get_scores(res)

    async def fetch_chunk_vectors(self, chunk_ids: list[str], tenant_ids: str | list[str], kb_ids: list[str], dim: int) -> dict[str, list[float]]:
        """
        Citation-time helper: fetch only the embedding vectors for an
        explicit set of chunk ids. Used by callers that need to compute
        answer-vs-chunk similarity locally (e.g. insert_citations) so the
        main retrieval path can keep skipping vector transport.
        """
        if not chunk_ids:
            return {}
        if isinstance(tenant_ids, str):
            idx_names = [index_name(tid) for tid in tenant_ids.split(",")]
        else:
            idx_names = [index_name(tid) for tid in tenant_ids]
        vec_field = f"q_{dim}_vec"
        res = await thread_pool_exec(
            self.dataStore.search,
            [vec_field],
            [],
            {"id": list(chunk_ids)},
            [],
            OrderByExpr(),
            0,
            len(chunk_ids),
            idx_names,
            kb_ids,
        )
        fields = self.dataStore.get_fields(res, [vec_field])
        out: dict[str, list[float]] = {}
        zero = [0.0] * dim
        for cid, doc in fields.items():
            v = doc.get(vec_field)
            if isinstance(v, str):
                v = [get_float(x) for x in v.split("\t")]
            if not isinstance(v, list) or len(v) != dim:
                v = zero
            out[cid] = v
        return out

    def rerank_with_knn(self, sres, query, knn_scores: dict[str, float], tkweight=0.3, vtweight=0.7, cfield="content_ltks", rank_feature: dict | None = None):
        """
        Merge ES-side KNN cosine similarity with locally computed term
        similarity using the user-configured weights. Replaces the older
        local-only rerank() for the ES path, which depended on shipping
        chunk vectors back to the application.
        """
        _, keywords = self.qryr.question(query)

        for i in sres.ids:
            if isinstance(sres.field[i].get("important_kwd", []), str):
                sres.field[i]["important_kwd"] = [sres.field[i]["important_kwd"]]
        ins_tw = []
        for i in sres.ids:
            content_ltks = list(OrderedDict.fromkeys(sres.field[i].get(cfield, "").split()))
            title_tks = [t for t in sres.field[i].get("title_tks", "").split() if t]
            question_tks = [t for t in sres.field[i].get("question_tks", "").split() if t]
            important_kwd = sres.field[i].get("important_kwd", [])
            tks = content_ltks + title_tks * 2 + important_kwd * 5 + question_tks * 6
            ins_tw.append(tks)

        tksim = np.array(self.qryr.token_similarity(keywords, ins_tw), dtype=np.float64)
        vtsim = np.array([knn_scores.get(chunk_id, 0.0) for chunk_id in sres.ids], dtype=np.float64)
        rank_fea = self._rank_feature_scores(rank_feature, sres)
        sim = tkweight * tksim + vtweight * vtsim + rank_fea
        return sim, tksim, vtsim

    def rerank(self, sres, query, tkweight=0.3, vtweight=0.7, cfield="content_ltks", rank_feature: dict | None = None):
        _, keywords = self.qryr.question(query)
        if not sres.query_vector:
            return [], [], []
        vector_column = sres.retrieval_vector_field or dense_vector_field_name(len(sres.query_vector))
        zero_vector = [0.0] * len(sres.query_vector)
        ins_embd = []
        for chunk_id in sres.ids:
            vector = sres.field[chunk_id].get(vector_column, zero_vector)
            if isinstance(vector, str):
                vector = [get_float(v) for v in vector.split("\t")]
            ins_embd.append(vector)
        if not ins_embd:
            return [], [], []

        for i in sres.ids:
            if isinstance(sres.field[i].get("important_kwd", []), str):
                sres.field[i]["important_kwd"] = [sres.field[i]["important_kwd"]]
        ins_tw = []
        for i in sres.ids:
            content_ltks = list(OrderedDict.fromkeys(sres.field[i].get(cfield, "").split()))
            title_tks = [t for t in sres.field[i].get("title_tks", "").split() if t]
            question_tks = [t for t in sres.field[i].get("question_tks", "").split() if t]
            important_kwd = sres.field[i].get("important_kwd", [])
            tks = content_ltks + title_tks * 2 + important_kwd * 5 + question_tks * 6
            ins_tw.append(tks)

        ## For rank feature(tag_fea) scores.
        rank_fea = self._rank_feature_scores(rank_feature, sres)

        sim, tksim, vtsim = self.qryr.hybrid_similarity(sres.query_vector, ins_embd, keywords, ins_tw, tkweight, vtweight)

        return sim + rank_fea, tksim, vtsim

    def rerank_by_model(self, rerank_mdl, sres, query, tkweight=0.3, vtweight=0.7, cfield="content_ltks", rank_feature: dict | None = None):
        _, keywords = self.qryr.question(query)

        for i in sres.ids:
            if isinstance(sres.field[i].get("important_kwd", []), str):
                sres.field[i]["important_kwd"] = [sres.field[i]["important_kwd"]]
        ins_tw = []
        for i in sres.ids:
            # content_ltks = list(OrderedDict.fromkeys(sres.field[i][cfield].split()))
            content_ltks = sres.field[i].get(cfield, "").split()
            title_tks = [t for t in sres.field[i].get("title_tks", "").split() if t]
            question_tks = [t for t in sres.field[i].get("question_tks", "").split() if t]
            important_kwd = sres.field[i].get("important_kwd", [])
            # Unlike rerank()/rerank_with_knn(), the fields are not repeated here:
            # these tokens are joined back into `docs` for a cross-encoder, where
            # duplicating a field would distort the model's own scoring.
            tks = content_ltks + title_tks + important_kwd + question_tks
            ins_tw.append(tks)

        # if no content_ltks, use content_with_weight instead to avoid empty docs that might cause the reranker to fail with 400 error
        docs = [remove_redundant_spaces(" ".join(tks)) or str(sres.field[i].get("content_with_weight") or "") for i, tks in zip(sres.ids, ins_tw)]

        tksim = self.qryr.token_similarity(keywords, ins_tw)
        # rerank_mdl.similarity() returns scores normalized to [0, 1] for every
        # provider (see RerankModel.Base.similarity), so the blend below stays
        # on a single scale regardless of the configured reranker.
        vtsim, _ = rerank_mdl.similarity(query, docs)
        ## For rank feature(tag_fea) scores.
        rank_fea = self._rank_feature_scores(rank_feature, sres)

        return tkweight * np.array(tksim) + vtweight * vtsim + rank_fea, tksim, vtsim

    @staticmethod
    def _default_blend_alpha(has_vision_fusion: bool) -> float:
        """Modality-aware F12 default when the operator sets no
        ``rerank_blend_alpha`` (``None``).

        Vision fusion runs → 0.7: reranker-led with 30% RRF anchoring, which
        stops a multimodal reranker over-promoting figure/diagram pages over
        text-topical ones. Text-only retrieval → 1.0: pure cross-encoder (no
        figures to over-promote, so the conventional reranker-only order is the
        right default). An explicit operator override bypasses this entirely.
        Pinned by ``test_default_blend_alpha_is_modality_aware`` + invariant #36.
        """
        return 0.7 if has_vision_fusion else 1.0

    async def _rerank_candidates_post_fusion(
        self,
        candidates: list[dict],
        question: str,
        rerank_mdl,
        rerank_window: int | None = None,
        rerank_blend_alpha: float = 0.7,
    ) -> list[dict]:
        """SOTA cross-encoder rerank applied to the merged candidate pool.

        ## Why this is the calibration layer (not RRF weights)

        Per-branch retrieval (text dense+sparse, vision MaxSim, etc.) produces
        scores in incomparable spaces. RRF works around this by collapsing
        scores to ranks, but ranks themselves aren't comparable across
        branches either — rank-1 in a strong branch and rank-1 in a weak
        branch contribute the same to the fused score. RRF can't tell them
        apart.

        A cross-encoder reranker reads the (query, candidate) pair jointly
        and produces a calibrated relevance score in a single value space.
        This IS the cross-modal comparability solution. The fusion weights
        become inconsequential when this runs (so RRF defaults to unweighted
        in `_weighted_rrf_candidates`).

        ## Text-only vs multimodal reranker

        When ``rerank_mdl.supports_multimodal()`` is False (text-only model
        like BGE-reranker, Cohere Rerank 3.5, Jina Reranker v2): vision
        candidates are scored by their ``content_with_weight`` OCR text via
        ``rerank_mdl.similarity(query, [texts])``. Lower fidelity for figure
        / diagram / symbol-heavy pages whose OCR is incomplete, but works
        with any text cross-encoder.

        When ``rerank_mdl.supports_multimodal()`` is True (multimodal model
        like Jina Reranker M0): vision candidates have their image loaded
        from storage and passed alongside the text to
        ``rerank_mdl.score_multimodal(query, [{"text": ..., "image": ...}])``.
        The reranker scores by joint attention over text + image, giving
        the full SOTA multimodal precision.

        ## Rerank window (P0 cap)

        Cross-encoder rerank is O(N) in provider calls / model forwards.
        With the upstream ``top_k=1024`` default the fused pool routinely
        hits ~900-1000 unique candidates, which exceeds the 30s timeout of
        every external rerank HTTP adapter we've benchmarked (Cohere, Jina
        hosted, vLLM-served M0 on CPU). When the rerank times out we fall
        back to raw RRF order — defeating the SOTA calibration entirely.

        ``rerank_window`` caps how many top-RRF candidates are sent to the
        reranker. Candidates past the window keep their RRF order and sort
        after every reranked entry. The window is a cross-encoder
        architectural constraint, not a corpus-specific tuning knob: every
        production cross-encoder I am aware of recommends batch sizes in
        the 50-200 range for sub-second latency per batch.

        When ``rerank_window`` is None we leave the historical behavior
        (rerank everything) — callers that pass ``None`` explicitly want
        the wide pool. Callers should pass a derived value (typically
        ``max(page_size * 5, 50)`` clamped to 200) — see ``retrieval()``.

        ## Hybrid blend (F12, 2026-05-22)

        Pure cross-encoder rerank optimizes for *cross-modal* relevance
        but tends to over-promote visually-rich pages (figures, diagrams)
        and demote text-dense topical pages. For breadth-of-coverage
        queries against mixed-modality corpora (e.g. "what treatments
        for X" against a TCM book with both acupuncture diagrams AND
        herbal-formula tables), the multimodal cross-encoder silently
        pushes the herbal-formula text pages off the top-N, even when
        their RRF text-similarity score was strong.

        F12 blends the normalized cross-encoder score with the
        normalized pre-rerank RRF score::

            blended = α · CE_norm + (1 − α) · RRF_norm

        - α = 1.0 → pure cross-encoder (pre-F12 behavior)
        - α = 0.7 (default) → CE-led with 30% topical anchoring
        - α = 0.0 → pure RRF (no rerank effect)
        - Both signals are min-max normalized within the batch to
          handle scale differences (CE typically [0,1]; RRF ~0.01)

        The blended score is what downstream consumers see in
        ``candidate["score"]``; the raw CE score is preserved in
        ``candidate["rerank_score"]`` for inspection, and the
        pre-rerank RRF score in ``candidate["text_relevance_score"]``.

        Callers can override α via ``rerank_blend_alpha``. Operators
        configure via ``dialog.llm_setting["rerank_blend_alpha"]``.

        ## Behavior

        - Candidates with no text AND no image are placed at the end with
          no rerank_score (cannot be relevance-scored against the query).
        - Reranked candidates are re-sorted by rerank score descending.
        - Candidates past ``rerank_window`` keep RRF order and follow the
          reranked block.
        - Each candidate's ``score`` and ``ranked_chunk.similarity`` fields
          are updated so downstream consumers (page aggregations, citation
          flow) see the rerank score.
        - Reranker failure (provider down, network error, timeout, etc.)
          is logged and the candidates are returned in RRF order — never
          crashes retrieval.

        Returns the candidates list re-sorted by rerank score (descending).
        When ``rerank_mdl`` is None or the candidate list is empty, returns
        the input unchanged.
        """
        if not rerank_mdl or not candidates:
            return candidates

        # P0: bound rerank input. See docstring "Rerank window" section.
        if rerank_window is not None and rerank_window > 0 and len(candidates) > rerank_window:
            to_rerank = candidates[:rerank_window]
            rrf_tail = candidates[rerank_window:]
        else:
            to_rerank = candidates
            rrf_tail = []

        # F12 (2026-05-22): clamp blend α to [0, 1] defensively.
        try:
            blend_alpha = float(rerank_blend_alpha)
        except (TypeError, ValueError):
            blend_alpha = 0.7
        blend_alpha = max(0.0, min(1.0, blend_alpha))

        # F12: capture pre-rerank RRF score per candidate BEFORE we overwrite
        # candidate["score"] with the cross-encoder output. This is the topical
        # anchor signal we blend back in to keep text-heavy pages competitive
        # with visually-rich ones.
        pre_rerank_rrf_scores = [
            float(candidate.get("score") or 0.0) for candidate in to_rerank
        ]

        multimodal = False
        try:
            multimodal = bool(rerank_mdl.supports_multimodal())
        except Exception:
            multimodal = False

        # Build candidate payloads. For text-only rerankers, payloads are
        # plain text strings. For multimodal rerankers, payloads are dicts
        # with optional text + image fields.
        scored_positions: list[int] = []
        images_refused = 0
        refused_unscored = 0
        if multimodal:
            payloads: list[dict] = []
            storage_get = partial(settings.STORAGE_IMPL.get)
            image_refusal = getattr(rerank_mdl, "image_refusal", None)
            for idx, candidate in enumerate(to_rerank):
                ranked_chunk = candidate.get("ranked_chunk") or {}
                text = (
                    ranked_chunk.get("content_with_weight")
                    or ranked_chunk.get("content")
                    or ""
                )
                text = text.strip() if isinstance(text, str) else ""
                # Load image for vision candidates. Image lives in storage
                # under the chunk's `image_id`; for text-only candidates this
                # field is absent and the payload omits the image.
                image_id = ranked_chunk.get("image_id") or ranked_chunk.get("img_id") or ""
                image_obj = None
                if image_id:
                    try:
                        image_obj = id2image(image_id, storage_get)
                    except Exception as exc:
                        logging.warning(
                            "Post-fusion rerank: image load failed for %s (%s); falling back to text-only payload",
                            image_id, exc,
                        )
                        image_obj = None
                    else:
                        if image_obj is None:
                            # id2image swallows its own failures (missing or empty
                            # object, bad composite id) and answers None.
                            logging.warning(
                                "Post-fusion rerank: image %s could not be loaded; falling back to text-only payload",
                                image_id,
                            )
                if image_obj is not None and callable(image_refusal):
                    # The model's processor contract decides, before the request, whether
                    # the image can be sent at all (jina-reranker-m0 on vLLM refuses a
                    # whole /score batch for one image over the Qwen2-VL aspect bound).
                    try:
                        refusal = image_refusal(image_obj)
                    except Exception as exc:
                        # Fail safe: an image the contract cannot judge is not sent, so it
                        # can never turn the whole batch into a 400.
                        refusal = "refusal check failed: %s" % exc
                    if refusal:
                        images_refused += 1
                        logging.warning(
                            "Post-fusion rerank: image %s of candidate %d refused by the Qwen2-VL smart_resize "
                            "contract (%s)",
                            image_id, idx, refusal,
                        )
                        if hasattr(image_obj, "close"):
                            try:
                                image_obj.close()
                            except Exception:
                                pass
                        image_obj = None
                        if not text:
                            refused_unscored += 1
                if not text and image_obj is None:
                    # Cannot score: no payload. The final sort puts it at the end of the
                    # reranked block in RRF order, ahead of the RRF tail.
                    continue
                payloads.append({"text": text, "image": image_obj})
                scored_positions.append(idx)

            if not payloads:
                if images_refused:
                    logging.warning(
                        "Post-fusion rerank: nothing to score; images_refused=%d refused_unscored=%d",
                        images_refused, refused_unscored,
                    )
                return candidates

            try:
                scores, _token_usage = await thread_pool_exec(
                    rerank_mdl.score_multimodal, question, payloads,
                )
            except Exception as exc:
                # F2 (2026-05-22): rerank failure cascades into mode
                # selection — the catalog-vs-ranked decision is driven by
                # the top-N candidates' page distribution, so RRF-fallback
                # ordering yields a different mode than rerank-success
                # ordering. Logging at WARNING here AND tagging the message
                # so operators can correlate downstream mode flips with
                # the upstream rerank failure (the symptom from the
                # 2026-05-22 09:50 production trace).
                logging.warning(
                    "Post-fusion multimodal rerank failed (%s); falling back to RRF order. "
                    "Downstream mode selection may differ from rerank-success runs because "
                    "RRF top-N ordering is not cross-encoder calibrated. Fix the rerank "
                    "endpoint to restore consistent mode selection.",
                    exc,
                )
                _record_rerank_fallback("multimodal", exc)
                return candidates
            finally:
                # Best-effort cleanup of any PIL Image objects we loaded.
                for payload in payloads:
                    image = payload.get("image")
                    if image is not None and hasattr(image, "close"):
                        try:
                            image.close()
                        except Exception:
                            pass
        else:
            docs: list[str] = []
            for idx, candidate in enumerate(to_rerank):
                ranked_chunk = candidate.get("ranked_chunk") or {}
                text = (
                    ranked_chunk.get("content_with_weight")
                    or ranked_chunk.get("content")
                    or ""
                )
                text = text.strip() if isinstance(text, str) else ""
                if not text:
                    continue
                docs.append(text)
                scored_positions.append(idx)

            if not docs:
                return candidates

            try:
                scores, _token_usage = await thread_pool_exec(
                    rerank_mdl.similarity, question, docs,
                )
            except Exception as exc:
                logging.warning(
                    "Post-fusion cross-encoder rerank failed (%s); falling back to RRF order.",
                    exc,
                )
                _record_rerank_fallback("cross_encoder", exc)
                return candidates

        # F12: collect raw cross-encoder scores, then min-max normalize them
        # alongside the pre-rerank RRF scores so we can blend on comparable
        # scales. Candidates without scoreable content (no text + no image)
        # stay un-scored and sink to the end below.
        ce_scores_by_idx: dict[int, float] = {}
        for rank_idx, candidate_idx in enumerate(scored_positions):
            ce_scores_by_idx[candidate_idx] = (
                float(scores[rank_idx]) if rank_idx < len(scores) else 0.0
            )

        def _min_max_normalize(values: list[float]) -> list[float]:
            if not values:
                return values
            lo = min(values)
            hi = max(values)
            span = hi - lo
            if span <= 0:
                return [0.0] * len(values)
            return [(v - lo) / span for v in values]

        scored_ce_values = [ce_scores_by_idx[i] for i in scored_positions]
        scored_rrf_values = [pre_rerank_rrf_scores[i] for i in scored_positions]
        ce_norm = _min_max_normalize(scored_ce_values)
        rrf_norm = _min_max_normalize(scored_rrf_values)

        for local_idx, candidate_idx in enumerate(scored_positions):
            ce_raw = scored_ce_values[local_idx]
            rrf_raw = scored_rrf_values[local_idx]
            ce_n = ce_norm[local_idx] if local_idx < len(ce_norm) else 0.0
            rrf_n = rrf_norm[local_idx] if local_idx < len(rrf_norm) else 0.0
            blended = blend_alpha * ce_n + (1.0 - blend_alpha) * rrf_n
            candidate = to_rerank[candidate_idx]
            candidate["rerank_score"] = ce_raw
            candidate["text_relevance_score"] = rrf_raw
            candidate["blended_score"] = blended
            # Downstream consumers (page aggregations, citation flow, prompt
            # builder) sort by candidate["score"], so the blended value lives
            # there. The raw CE and RRF scores are preserved on the candidate
            # for inspection / debugging.
            candidate["score"] = blended
            ranked_chunk = candidate.get("ranked_chunk") or {}
            ranked_chunk["similarity"] = blended
            ranked_chunk["vector_similarity"] = blended
            ranked_chunk["term_similarity"] = blended
            candidate["ranked_chunk"] = ranked_chunk

        # Sort the reranked block by the blended score descending.
        # Candidates without scoreable content (no text + no image) stay at
        # the end of the reranked block in original RRF order. The RRF tail
        # (past ``rerank_window``) keeps its order and follows.
        to_rerank.sort(
            key=lambda c: c.get("blended_score", -1.0) if "blended_score" in c else -float("inf"),
            reverse=True,
        )
        candidates = to_rerank + rrf_tail

        top_blended = candidates[0].get("blended_score", 0.0) if candidates else 0.0
        top_ce = candidates[0].get("rerank_score", 0.0) if candidates else 0.0
        logging.info(
            "Post-fusion cross-encoder rerank: %d/%d candidates scored, "
            "top blended=%.4f (CE=%.4f, blend_alpha=%.2f) model=%s multimodal=%s rrf_tail=%d "
            "images_refused=%d refused_unscored=%d",
            len(scored_positions),
            len(to_rerank),
            top_blended,
            top_ce,
            blend_alpha,
            getattr(rerank_mdl, "model_name", type(rerank_mdl).__name__),
            multimodal,
            len(rrf_tail),
            images_refused,
            refused_unscored,
        )
        return candidates

    def hybrid_similarity(self, ans_embd, ins_embd, ans, inst):
        return self.qryr.hybrid_similarity(ans_embd, ins_embd, rag_tokenizer.tokenize(ans).split(), rag_tokenizer.tokenize(inst).split())

    @staticmethod
    def _rerank_window(page_size: int, top: int = 0) -> int:
        """Candidate-window size shared by retrieval's block fetch and slice.

        ``retrieval`` reuses this value BOTH as the backend block size and as
        the modulus for extracting a single page from a (re)ranked block::

            req["page"] = global_offset // window   # which block to fetch
            begin       = global_offset %  window   # where the page starts

        For those two to agree the window MUST be an exact multiple of
        ``page_size``; otherwise blocks and pages drift apart and deep
        pagination silently drops results and returns short pages.

        The window targets a provider-friendly pool of ~64 candidates, bounded
        by ``top`` when given (i.e. when an external reranker is active), and is
        always rounded UP to a whole number of pages to preserve the invariant.
        """
        if page_size <= 1:
            return min(30, top) if top > 0 else 30
        window = math.ceil(64 / page_size) * page_size
        if top > 0:
            window = min(window, math.ceil(top / page_size) * page_size)
        return window

    async def _apply_vision_branch(
        self,
        *,
        question,
        tenant_ids,
        kb_ids,
        doc_ids,
        text_candidates,
        sres,
        vision_parser_config,
        vision_bundle,
        vision_sparse_model,
        prefer_vision_regions,
        vision_topk,
        vision_sparse_topk,
        vision_candidate_k,
        vision_rerank_mdl,
        vision_rerank_min_relative,
        vision_grounding_enabled,
        vision_grounding_topk,
        vision_rrf_weights,
        vision_rrf_k,
    ):
        """Vision retrieval branch, extracted verbatim from retrieval() as a
        Tier-1 seam (behavior-preserving). Runs the vision late-interaction
        branch, optional vision rerank + IoU grounding, then RRF-fuses with the
        text/sparse candidates and merges vision payloads into the ranked chunks.

        Returns the fused candidate list, or None when there are no vision/sparse
        candidates (caller then falls back to text_candidates). Kept as a single
        call site so an upstream rewrite of retrieval() re-attaches one call
        instead of conflicting with this whole interleaved block.
        """
        fused_candidates = None
        vision_candidates, sparse_candidates, query_mv = await self._vision_branch_candidates(
            question,
            tenant_ids,
            kb_ids,
            vision_parser_config,
            vision_bundle,
            vision_sparse_model,
            doc_ids,
            prefer_regions=prefer_vision_regions,
            vision_topk_override=vision_topk,
            vision_sparse_topk_override=vision_sparse_topk,
            vision_candidate_k_override=vision_candidate_k,
        )
        if vision_candidates and vision_rerank_mdl is not None:
            from rag.utils.vision_rag import VISION_RERANK_MIN_RELATIVE_DEFAULT
            effective_min_relative = (
                vision_rerank_min_relative
                if vision_rerank_min_relative is not None
                else VISION_RERANK_MIN_RELATIVE_DEFAULT
            )
            vision_candidates = await self._rerank_vision_candidates(
                question,
                vision_candidates,
                vision_rerank_mdl,
                min_relative_score=effective_min_relative,
            )
        from rag.utils.vision_rag import VISION_GROUNDING_ENABLED_DEFAULT, VISION_GROUNDING_TOPK_DEFAULT
        grounding_on = vision_grounding_enabled if vision_grounding_enabled is not None else VISION_GROUNDING_ENABLED_DEFAULT
        if vision_candidates and query_mv is not None and grounding_on:
            ground_topk = vision_grounding_topk if vision_grounding_topk is not None else VISION_GROUNDING_TOPK_DEFAULT
            vision_candidates = await self._ground_page_candidates(
                vision_candidates, query_mv, tenant_ids, kb_ids,
                max_ground=ground_topk,
                parser_config=vision_parser_config,
                patch_layout=getattr(vision_bundle, "patch_layout", None),
            )
        # Invariant 157: GROUP points never vote in RRF. They are excluded store-side in
        # `_vision_branch_candidates`; this guard drops any that still arrive on either
        # pre-RRF list. Member regions stay where they ranked (never folded), so the
        # page-companion snapshot sees them as before.
        vision_candidates, _ = self._drop_group_candidates(vision_candidates)
        sparse_candidates, _ = self._drop_group_candidates(sparse_candidates)
        vision_candidates = self._drop_navigation_candidates(vision_candidates)  # invariant 160
        sparse_candidates = self._drop_navigation_candidates(sparse_candidates)
        best_region_by_page = self._best_region_candidates_by_page(vision_candidates)
        if vision_candidates or sparse_candidates:
            chunk_ids = []
            for candidate in vision_candidates + sparse_candidates:
                chunk_ids.extend(candidate["payload"].get(VISION_SOURCE_CHUNK_IDS_FIELD, []) or [])
            text_chunk_map = await self._fetch_text_chunks_by_ids(
                tenant_ids,
                kb_ids,
                chunk_ids,
                sres.retrieval_vector_field,
            )
            # Unweighted RRF fusion: cross-modal balance is calibrated by
            # the post-fusion cross-encoder rerank (see `_rerank_fused_candidates`
            # below). Fix A's per-candidate text-weight fairness is removed —
            # it tried to solve cross-modal comparability at the rank-fusion
            # stage, which is the wrong place (RRF works on ranks precisely
            # because ranks ARE comparable within each branch but not across
            # them; calibrated relevance must come from a cross-encoder that
            # scores query vs candidate directly).
            fused_candidates = self._weighted_rrf_candidates(
                text_candidates,
                sparse_candidates,
                vision_candidates,
                vision_parser_config,
                rrf_weights=vision_rrf_weights,
                rrf_k=vision_rrf_k,
            )
            # best_region_by_page was snapshotted from the pre-collapse vision list
            # above (folding removes member regions; the page-companion lookup must
            # see them).
            for candidate in fused_candidates:
                chosen = candidate.get("text")
                ranked_chunk = None
                if chosen is not None:
                    ranked_chunk = dict(chosen["ranked_chunk"])
                    vision_candidate = candidate.get("vision")
                    if vision_candidate is not None:
                        ranked_chunk = self._merge_vision_payload_into_ranked_chunk(
                            ranked_chunk,
                            vision_candidate,
                            best_region_by_page,
                        )
                    elif candidate.get("page_sparse") is not None:
                        ranked_chunk = self._apply_vision_payload(ranked_chunk, candidate["page_sparse"].get("payload") or {})
                        ranked_chunk["source_branch"] = candidate["page_sparse"]["source"]
                elif candidate.get("vision") is not None:
                    ranked_chunk = self._hydrate_non_text_candidate(
                        candidate["vision"],
                        text_chunk_map,
                        sres.retrieval_vector_field,
                    )
                elif candidate.get("page_sparse") is not None:
                    ranked_chunk = self._hydrate_non_text_candidate(
                        candidate["page_sparse"],
                        text_chunk_map,
                        sres.retrieval_vector_field,
                    )
                if ranked_chunk is None:
                    continue
                ranked_chunk["similarity"] = float(candidate["score"])
                ranked_chunk["vector_similarity"] = float(candidate["score"])
                ranked_chunk["term_similarity"] = float(candidate["score"])
                candidate["ranked_chunk"] = ranked_chunk
        return fused_candidates

    # Invariant 199: a retrieval is a unit of silent work for a streaming chat producer.
    @reports_liveness
    async def retrieval(
            self,
            question,
            embd_mdl,
            tenant_ids,
            kb_ids,
            page,
            page_size,
            similarity_threshold=0.2,
            vector_similarity_weight=0.3,
            top=1024,
            doc_ids=None,
            aggs=True,
            rerank_mdl=None,
            rerank_window: int | None = None,
            rerank_blend_alpha: float | None = None,
            highlight=False,
            rank_feature: dict | None = {PAGERANK_FLD: 10},
            vision_rrf_weights: str | None = None,
            vision_rrf_k: int | None = None,
            vision_topk: int | None = None,
            vision_sparse_topk: int | None = None,
            vision_candidate_k: int | None = None,
            vision_rerank_mdl=None,
            vision_rerank_min_relative: float | None = None,
            prefer_vision_regions: bool = False,
            vision_grounding_enabled: bool | None = None,
            vision_grounding_topk: int | None = None,
            symbol_domains: set[str] | None = None,
            trace_id=None,
            must_not: dict | None = None,
            rerank_candidates_count: int | None = None,
            knn_top_k: int | None = None,
            knn_num_candidates: int = 2048,
    ):
        ranks = {
            "total": 0,
            "chunks": [],
            "doc_aggs": {},
            "total_relation": "eq",
            "total_scope": "exact",
            "aggregation_scope": "exact",
        }
        _ = trace_id  # accepted for caller compat (async_ask); post-fusion path does not thread it
        if not question:
            return ranks
        self._set_query_language(kb_ids)

        # Candidate budget, most explicit wins: the caller's `rerank_candidates_count`
        # (chat and search pass the dialog / search-app setting, invariant 151d); else,
        # with a reranker, `top`/Top-K; else the historical page-aligned window. Do not
        # hide an additional provider-specific cap here. Provider limits belong in the
        # model adapter or settings surface where they are observable.
        RERANK_LIMIT = math.ceil(64 / page_size) * page_size if page_size > 1 else 1
        RERANK_LIMIT = max(30, RERANK_LIMIT)
        if rerank_mdl and top > 0:
            RERANK_LIMIT = max(page_size, int(top))
        if rerank_candidates_count is not None:
            RERANK_LIMIT = max(page_size, int(rerank_candidates_count))
        if knn_top_k is None:
            knn_top_k = top
        page = max(page, 1)
        if rerank_candidates_count is not None and page * page_size > rerank_candidates_count:
            raise Exception(
                f"rerank_candidates_count({rerank_candidates_count}) must be greater than "
                f"page * page_size({page * page_size}) to ensure correct pagination."
            )
        global_offset = (page - 1) * page_size
        req = {
            "kb_ids": kb_ids,
            "doc_ids": doc_ids,
            "page": global_offset // RERANK_LIMIT + 1,
            "size": RERANK_LIMIT,
            "question": question,
            "vector": True,
            "similarity": similarity_threshold,
            "available_int": 1,
            "vector_similarity_weight": vector_similarity_weight,
            "symbol_domains": symbol_domains,
            "knn_top_k": knn_top_k,
            "knn_num_candidates": knn_num_candidates,
        }
        req["must_not"] = self._exclude_structure_graph_rows(self._exclude_navigation_points(self._exclude_group_points(must_not if isinstance(must_not, dict) else None)))
        warn_if_structure_exclusion_unexpressed("ranked retrieval")
        logging.debug(
            "[Search] global_offset=%s candidate_window=%s page_size=%s page=%s knn_top_k=%s knn_num_candidates=%s",
            global_offset,
            RERANK_LIMIT,
            page_size,
            page,
            knn_top_k,
            knn_num_candidates,
        )

        if isinstance(tenant_ids, str):
            tenant_ids = tenant_ids.split(",")

        idx_names = [index_name(tid) for tid in tenant_ids]
        sres = await self.search(req, idx_names, kb_ids, embd_mdl, highlight, rank_feature=rank_feature)
        # Temporary retrieval-side guard: prune chunks whose parent document no
        # longer exists before reranking and returning results.
        sres = await self._prune_deleted_chunks(sres)
        ranks["total_relation"] = sres.total_relation
        ranks["total_scope"] = sres.total_scope
        ranks["aggregation_scope"] = sres.aggregation_scope

        # Resolve Vision before deciding that an empty text result is terminal:
        # a page/region can be visually relevant even when OCR/text retrieval
        # has no candidate at all.
        vision_parser_config, vision_bundle, vision_sparse_model = await self._resolve_vision_context(kb_ids)
        vision_available = bool(vision_parser_config and vision_bundle)
        if sres.total == 0 and not vision_available:
            ranks["doc_aggs"] = []
            return ranks

        # Pre-fusion text-branch rerank removed (SOTA architecture, 2026-05-21):
        # the cross-encoder rerank is the calibrated cross-modal relevance signal
        # and runs POST-fusion (see `_rerank_candidates_post_fusion`). Running it
        # twice — once on the text branch, once on the merged pool — would be
        # redundant compute and would also bias the threshold filter against
        # cross-encoder scores (which calibrate per query, not against a fixed
        # threshold tuned to a previous model). The threshold below now applies
        # against raw retrieval scores; the post-fusion rerank handles precision.
        if settings.DOC_ENGINE_INFINITY or settings.DOC_ENGINE_QDRANT:
            # Backend produces ranked _score directly; no local rerank needed.
            sim = [sres.field[id].get("_score", 0.0) for id in sres.ids]
            sim = [s if s is not None else 0.0 for s in sim]
            tsim = sim
            vsim = sim
        elif settings.DOC_ENGINE_OCEANBASE or settings.DOC_ENGINE_SERENEDB:
            # OceanBase still returns chunk vectors in the result; use
            # the historical local hybrid-similarity computation.
            sim, tsim, vsim = self.rerank(
                sres,
                question,
                1 - vector_similarity_weight,
                vector_similarity_weight,
                rank_feature=rank_feature,
            )
        elif settings.DOC_ENGINE_GAUSSDB:
            # GaussDB performs dense/text fusion in SQL. Preserve that score
            # and add only the local tag feature contribution.
            sql_scores = np.array(
                [sres.field[id].get("_score", 0.0) or 0.0 for id in sres.ids],
                dtype=np.float64,
            )
            sim = sql_scores + self._tag_feature_scores(rank_feature, sres)
            tsim = sql_scores
            vsim = sql_scores
        else:
            # ES path: ask ES for the clean cosine score via a second
            # KNN-only call filtered by the candidate ids, then merge it
            # with locally computed term similarity using the user's weight.
            knn_scores = await self._knn_scores(sres, idx_names, kb_ids)
            sim, tsim, vsim = self.rerank_with_knn(
                sres,
                question,
                knn_scores,
                1 - vector_similarity_weight,
                vector_similarity_weight,
                rank_feature=rank_feature,
            )

        sim_np = np.array(sim, dtype=np.float64)

        if sim_np.size == 0:
            if not vision_available:
                ranks["doc_aggs"] = []
                return ranks
            sorted_idx = np.array([], dtype=int)
            valid_idx = []
            filtered_count = 0
        else:
            # Use stable sort for deterministic ordering when scores are tied
            sorted_idx = np.argsort(sim_np * -1, kind='stable')

            # When vector_similarity_weight is 0, similarity_threshold is not meaningful for term-only scores.
            post_threshold = 0.0 if (vector_similarity_weight <= 0 or sres.backend_ranked) else similarity_threshold

            valid_idx = [int(i) for i in sorted_idx if sim_np[i] >= post_threshold]
            filtered_count = len(valid_idx)

            if filtered_count == 0 and not vision_available:
                ranks["doc_aggs"] = []
                return ranks

        begin = global_offset % RERANK_LIMIT
        end = begin + page_size
        text_candidates = self._unique_text_candidates(
            sres,
            valid_idx,
            sim_np,
            tsim,
            vsim,
            prefer_regions=prefer_vision_regions,
        )
        # Invariant 157 (supersedes the §6 F6 fold): tier0 members are ranked as
        # themselves; GROUP points are excluded store-side (`_exclude_group_points`)
        # and this guard drops any leak. The group panel is attached to the returned
        # page afterwards (`annotate_group_displays`), for display only.
        text_candidates, dropped_groups = self._drop_group_candidates(text_candidates)
        filtered_count -= dropped_groups
        kept_text = self._drop_navigation_candidates(text_candidates)  # invariant 160
        filtered_count -= len(text_candidates) - len(kept_text)
        text_candidates = kept_text
        # vision_parser_config, vision_bundle, vision_sparse_model already resolved above

        fused_candidates = None
        if vision_available:
            fused_candidates = await self._apply_vision_branch(
                question=question,
                tenant_ids=tenant_ids,
                kb_ids=kb_ids,
                doc_ids=doc_ids,
                text_candidates=text_candidates,
                sres=sres,
                vision_parser_config=vision_parser_config,
                vision_bundle=vision_bundle,
                vision_sparse_model=vision_sparse_model,
                prefer_vision_regions=prefer_vision_regions,
                vision_topk=vision_topk,
                vision_sparse_topk=vision_sparse_topk,
                vision_candidate_k=vision_candidate_k,
                vision_rerank_mdl=vision_rerank_mdl,
                vision_rerank_min_relative=vision_rerank_min_relative,
                vision_grounding_enabled=vision_grounding_enabled,
                vision_grounding_topk=vision_grounding_topk,
                vision_rrf_weights=vision_rrf_weights,
                vision_rrf_k=vision_rrf_k,
            )

        # Post-fusion cross-encoder rerank — the SOTA calibration layer.
        # Applied to whichever candidate list will be sliced into the user-
        # facing page. When `rerank_mdl` is None this is a no-op and the
        # candidates keep their RRF/raw-score ordering. See
        # `_rerank_candidates_post_fusion` for the architectural rationale.
        if rerank_mdl:
            # Default rerank window when caller did not pass one: rerank
            # enough top-RRF candidates to comfortably cover the requested
            # page (page_size * 5). F11 (2026-05-22): the previous 200
            # ceiling was a hidden hard cap that violated the no-hidden-
            # caps contract. Removed. The operator's `top_n` (which feeds
            # `page_size`) is now the sole control: top_n=50 → derive
            # rerank_window=250 and rerank all 250 candidates that could
            # plausibly be selected. Callers can still pass explicit
            # `rerank_window` to override the auto-derive.
            caller_supplied_window = rerank_window is not None
            effective_rerank_window = rerank_window
            if effective_rerank_window is None:
                effective_rerank_window = max(int(page_size) * 5, 50) if page_size else 100
                logging.info(
                    "Rerank window auto-derived from page_size: %d (page_size=%s × 5, floor=50). "
                    "Pass explicit `rerank_window=N` to retrieval() to override.",
                    effective_rerank_window,
                    page_size,
                )
            else:
                logging.info(
                    "Rerank window: caller-supplied=%d (explicit override of auto-derived default)",
                    effective_rerank_window,
                )
            # F12 (2026-05-22): the default blend α is MODALITY-AWARE. The 0.7
            # default (CE-led with 30% RRF/topical anchoring) was tuned for the
            # mixed-modality problem — a multimodal reranker over-promoting
            # figure/diagram pages over text-dense topical pages (see the
            # `_rerank_candidates_post_fusion` docstring). A text-only retrieval
            # (no vision fusion → `fused_candidates is None`) has no such pages,
            # so it defaults to pure cross-encoder (α=1.0, the conventional
            # reranker-only order). An explicit operator override (non-None,
            # from `dialog.llm_setting["rerank_blend_alpha"]`) applies verbatim
            # to whichever path runs.
            if fused_candidates is not None:
                fused_alpha = rerank_blend_alpha if rerank_blend_alpha is not None else self._default_blend_alpha(True)
                fused_candidates = await self._rerank_candidates_post_fusion(
                    fused_candidates, question, rerank_mdl,
                    rerank_window=effective_rerank_window,
                    rerank_blend_alpha=fused_alpha,
                )
            elif text_candidates:
                text_alpha = rerank_blend_alpha if rerank_blend_alpha is not None else self._default_blend_alpha(False)
                text_candidates = await self._rerank_candidates_post_fusion(
                    text_candidates, question, rerank_mdl,
                    rerank_window=effective_rerank_window,
                    rerank_blend_alpha=text_alpha,
                )
            _ = caller_supplied_window  # kept for future telemetry hooks

        if fused_candidates is None:
            ranks["total"] = int(filtered_count)
            page_candidates = text_candidates[begin:end]
        else:
            ranks["total"] = len(fused_candidates)
            page_candidates = fused_candidates[begin:end]

        for candidate in page_candidates:
            d = dict(candidate["ranked_chunk"])
            # Upstream #18981: a chunk without a highlight gets none, never a copy
            # of its whole body.
            if highlight and sres.highlight and d["chunk_id"] in sres.highlight:
                d["highlight"] = remove_redundant_spaces(sres.highlight[d["chunk_id"]])
            ranks["chunks"].append(d)
        await self.annotate_group_displays(ranks["chunks"], kb_ids)

        if aggs:
            agg_source = fused_candidates if fused_candidates is not None else text_candidates
            for candidate in agg_source:
                chunk = candidate["ranked_chunk"] if fused_candidates is not None else candidate["ranked_chunk"]
                dnm = chunk.get("docnm_kwd", "")
                did = chunk.get("doc_id", "")
                if dnm not in ranks["doc_aggs"]:
                    ranks["doc_aggs"][dnm] = {"doc_id": did, "count": 0}
                ranks["doc_aggs"][dnm]["count"] += 1

            ranks["doc_aggs"] = [
                {
                    "doc_name": k,
                    "doc_id": v["doc_id"],
                    "count": v["count"],
                }
                for k, v in sorted(
                    ranks["doc_aggs"].items(),
                    key=lambda x: x[1]["count"] * -1,
                )
            ]
        else:
            ranks["doc_aggs"] = []

        return ranks

    def sql_retrieval(self, sql, fetch_size=128, format="json"):
        tbl = self.dataStore.sql(sql, fetch_size, format)
        return tbl

    def chunk_list(self, doc_id: str, tenant_id: str,
                   kb_ids: list[str], max_count=1024,
                   offset=0,
                   fields=["docnm_kwd", "content_with_weight", "img_id"],
                   sort_by_position: bool = False,
                   retrieve_all: bool = False,
                   exclude_fields: tuple[str, ...] = (),
                   available_only: bool = False):
        """Return chunks for a document.

        By default, preserve the historical max_count cap. When retrieve_all is
        True, keep paging until the doc store returns fewer rows than requested.
        ``exclude_fields`` / ``available_only`` (fork, F-R-3) are opt-in: RAPTOR
        leaves exclude the TOC row and earlier summaries, and skip disabled rows.
        """
        # Exclude tier1 artifact-group GROUP points (RFC §5, slice 5b-2b): every
        # chunk_list consumer (RAPTOR, GraphRAG, agentic full-document, PageIndex)
        # is doc-scoped and must treat a GROUP as a derived artifact, never a
        # source chunk. Only artifact_group_kind — NOT compile_kwd, which these
        # callers deliberately still see today. Inert until GROUP points exist.
        excluded = ["artifact_group_kind", *exclude_fields]
        condition = {"doc_id": doc_id, "must_not": {"exists": excluded if exclude_fields else "artifact_group_kind"}}
        if available_only:
            condition["available_int"] = 1

        fields_set = set(fields or [])
        if sort_by_position:
            for need in ("page_num_int", "position_int", "top_int"):
                if need not in fields_set:
                    fields_set.add(need)
        fields = list(fields_set)

        orderBy = OrderByExpr()
        if sort_by_position:
            orderBy.asc("page_num_int")
            orderBy.asc("position_int")
            orderBy.asc("top_int")

        res = []
        bs = 128
        if retrieve_all and settings.DOC_ENGINE_QDRANT:
            # Fork (F-R-3 review): a Qdrant search without match expressions scrolls the whole
            # document and slices one page, so offset paging reads ~N²/bs points. Ask once.
            bs = sys.maxsize
        p = offset
        while retrieve_all or p < max_count:
            limit = bs if retrieve_all else min(bs, max_count - p)
            if limit <= 0:
                break
            es_res = self.dataStore.search(fields, [], condition, [], orderBy, p, limit, index_name(tenant_id), kb_ids)
            dict_chunks = self.dataStore.get_fields(es_res, fields)
            for id, doc in dict_chunks.items():
                doc["id"] = id
            if dict_chunks:
                res.extend(dict_chunks.values())
            chunk_count = len(dict_chunks)
            if chunk_count == 0 or chunk_count < limit:
                break
            p += limit
        else:
            # Fork (F-R-3): the cap is never silent. The loop ended on max_count with the
            # last page full, so the document may have more chunks than were returned.
            if not retrieve_all and len(res) >= max_count - offset:
                logging.warning("chunk_list: doc %s truncated at max_count=%d (more chunks may exist)", doc_id, max_count)
        return res

    def all_tags(self, tenant_id: str, kb_ids: list[str], S=1000):
        if not self.dataStore.index_exist(index_name(tenant_id), kb_ids[0]):
            return []
        res = self.dataStore.search([], [], {}, [], OrderByExpr(), 0, 0, index_name(tenant_id), kb_ids, ["tag_kwd"])
        return self.dataStore.get_aggregation(res, "tag_kwd")

    def all_tags_in_portion(self, tenant_id: str, kb_ids: list[str], S=1000):
        res = self.dataStore.search([], [], {}, [], OrderByExpr(), 0, 0, index_name(tenant_id), kb_ids, ["tag_kwd"])
        res = self.dataStore.get_aggregation(res, "tag_kwd")
        total = np.sum([c for _, c in res])
        return {t: (c + 1) / (total + S) for t, c in res}

    def tag_content(self, tenant_id: str, kb_ids: list[str], doc, all_tags, topn_tags=3, keywords_topn=30, S=1000):
        idx_nm = index_name(tenant_id)
        match_txt = self.qryr.paragraph(doc["title_tks"] + " " + doc["content_ltks"], doc.get("important_kwd", []), keywords_topn)
        res = self.dataStore.search([], [], {}, [match_txt], OrderByExpr(), 0, 0, idx_nm, kb_ids, ["tag_kwd"])
        aggs = self.dataStore.get_aggregation(res, "tag_kwd")
        if not aggs:
            return False
        cnt = np.sum([c for _, c in aggs])
        tag_fea = sorted([(a, round(0.1 * (c + 1) / (cnt + S) / max(1e-6, all_tags.get(a, 0.0001)))) for a, c in aggs], key=lambda x: x[1] * -1)[:topn_tags]
        doc[TAG_FLD] = {a.replace(".", "_"): c for a, c in tag_fea if c > 0}
        return True

    def tag_query(self, question: str, tenant_ids: str | list[str], kb_ids: list[str], all_tags, topn_tags=3, S=1000):
        if isinstance(tenant_ids, str):
            idx_nms = index_name(tenant_ids)
        else:
            idx_nms = [index_name(tid) for tid in tenant_ids]
        match_txt, _ = self.qryr.question(question, min_match=0.0)
        res = self.dataStore.search([], [], {}, [match_txt], OrderByExpr(), 0, 0, idx_nms, kb_ids, ["tag_kwd"])
        aggs = self.dataStore.get_aggregation(res, "tag_kwd")
        if not aggs:
            return {}
        cnt = np.sum([c for _, c in aggs])
        tag_fea = sorted([(a, round(0.1 * (c + 1) / (cnt + S) / max(1e-6, all_tags.get(a, 0.0001)))) for a, c in aggs], key=lambda x: x[1] * -1)[:topn_tags]
        return {a.replace(".", "_"): max(1, c) for a, c in tag_fea}

    async def retrieval_by_toc(self, query: str, chunks: list[dict], tenant_ids: list[str], chat_mdl, topn: int = 6):
        from rag.prompts.generator import relevant_chunks_with_toc  # moved from the top of the file to avoid circular import

        if not chunks:
            return []
        idx_nms = [index_name(tid) for tid in tenant_ids]
        ranks, doc_id2kb_id = {}, {}
        for ck in chunks:
            if ck["doc_id"] not in ranks:
                ranks[ck["doc_id"]] = 0
            ranks[ck["doc_id"]] += ck["similarity"]
            doc_id2kb_id[ck["doc_id"]] = ck["kb_id"]
        doc_id = sorted(ranks.items(), key=lambda x: x[1] * -1.0)[0][0]
        kb_ids = [doc_id2kb_id[doc_id]]
        es_res = self.dataStore.search(["content_with_weight"], [], {"doc_id": doc_id, "toc_kwd": "toc"}, [], OrderByExpr(), 0, 128, idx_nms, kb_ids)
        toc = []
        dict_chunks = self.dataStore.get_fields(es_res, ["content_with_weight"])
        for _, doc in dict_chunks.items():
            try:
                toc.extend(json.loads(doc["content_with_weight"]))
            except Exception as e:
                logging.exception(e)
        if not toc:
            return chunks

        ids = await relevant_chunks_with_toc(query, toc, chat_mdl, topn * 2)
        if not ids:
            return chunks

        id2idx = {ck["chunk_id"]: i for i, ck in enumerate(chunks)}
        for cid, sim in ids:
            if cid in id2idx:
                chunks[id2idx[cid]]["similarity"] += sim
                continue
            chunk = self.dataStore.get(cid, idx_nms[0], kb_ids)
            if not chunk:
                continue
            if is_navigation_chunk(chunk):  # invariant 160: fetched by id after ranking
                logging.info("retrieval_by_toc: skipped navigation chunk %s", cid)
                continue
            d = {
                "chunk_id": cid,
                "content_ltks": chunk["content_ltks"],
                "content_with_weight": chunk["content_with_weight"],
                "doc_id": doc_id,
                "docnm_kwd": chunk.get("docnm_kwd", ""),
                "kb_id": chunk["kb_id"],
                "important_kwd": chunk.get("important_kwd", []),
                "image_id": chunk.get("img_id", ""),
                "similarity": sim,
                "vector_similarity": sim,
                "term_similarity": sim,
                # no placeholder: a chunk without a stored vector (PB-3) must not set the citation dimension
                "vector": [],
                "positions": chunk.get("position_int", []),
                "doc_type_kwd": chunk.get("doc_type_kwd", ""),
                # invariant 157: a TOC-added group member keeps its stamp so it gets its panel below
                "artifact_group_id": chunk.get("artifact_group_id", ""),
            }
            for k in chunk.keys():
                if k[-4:] == "_vec":
                    d["vector"] = chunk[k]
                    break
            chunks.append(d)

        chunks = sorted(chunks, key=lambda x: x["similarity"] * -1)[:topn]
        # Idempotent: chunks annotated by retrieval() are skipped; only TOC-added members are looked up.
        return await self.annotate_group_displays(chunks, kb_ids)

    def _get_parent_chunk(self, chunk_id: str, idx_nms: list[str], kb_ids: list[str]):
        """Fork (F-Q-10): the parent from the first tenant index that has it. A failing
        later index (e.g. a tenant without a collection) does not hide a parent found in
        another; if no index answers and one failed, the first error is raised."""
        first_error = None
        for nm in idx_nms:
            try:
                found = self.dataStore.get(chunk_id, nm, kb_ids)
            except Exception as exc:
                logging.warning("retrieval_by_children: parent %s lookup in %s failed: %s", chunk_id, nm, exc)
                first_error = first_error or exc
                continue
            if found is not None:
                return found
        if first_error is not None:
            raise first_error
        return None

    def retrieval_by_children(self, chunks: list[dict], tenant_ids: list[str]):
        if not chunks:
            return []
        idx_nms = [index_name(tid) for tid in tenant_ids]
        mom_chunks = defaultdict(list)
        i = 0
        while i < len(chunks):
            ck = chunks[i]
            mom_id = ck.get("mom_id")
            if not isinstance(mom_id, str) or not mom_id.strip():
                i += 1
                continue
            mom_chunks[ck["mom_id"]].append(chunks.pop(i))

        if not mom_chunks:
            return chunks

        if not chunks:
            chunks = []

        for id, cks in mom_chunks.items():
            # Fork (F-Q-10): a parent lives in its own tenant's collection; look in each
            # tenant's index in request order (one lookup for a single-tenant request).
            kb_ids = [ck["kb_id"] for ck in cks]
            chunk = self._get_parent_chunk(id, idx_nms, kb_ids)
            if chunk is None:
                logging.warning(
                    "Parent chunk '%s' not found in the index; falling back to %d child chunk(s).",
                    id,
                    len(cks),
                )
                chunks.extend(cks)
                continue
            if is_navigation_chunk(chunk):  # invariant 160: the substituted parent is fetched by id
                logging.info("retrieval_by_children: skipped navigation parent %s (%d child chunk(s))", id, len(cks))
                continue
            d = {
                "chunk_id": id,
                "content_ltks": " ".join([ck["content_ltks"] for ck in cks]),
                "content_with_weight": chunk["content_with_weight"],
                "doc_id": chunk["doc_id"],
                "docnm_kwd": chunk.get("docnm_kwd", ""),
                "kb_id": chunk["kb_id"],
                "important_kwd": [kwd for ck in cks for kwd in ck.get("important_kwd", [])],
                "image_id": chunk.get("img_id", ""),
                "similarity": np.mean([ck["similarity"] for ck in cks]),
                "vector_similarity": np.mean([ck["similarity"] for ck in cks]),
                "term_similarity": np.mean([ck["similarity"] for ck in cks]),
                # no placeholder: a chunk without a stored vector (PB-3) must not set the citation dimension
                "vector": [],
                "positions": chunk.get("position_int", []),
                "doc_type_kwd": chunk.get("doc_type_kwd", ""),
            }
            for k in cks[0].keys():
                if k[-4:] == "_vec":
                    d["vector"] = cks[0][k]
                    break
            chunks.append(d)

        return sorted(chunks, key=lambda x: x["similarity"] * -1)
