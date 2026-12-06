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

from __future__ import annotations

import logging
import math
import re
from typing import Iterable

import xxhash

from common.doc_store.doc_store_base import SparseVector

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Named vector constants
# ---------------------------------------------------------------------------
VISION_COLLECTION_SUFFIX = "_vision"
VISION_DENSE_VECTOR_NAME = "vision_dense"
VISION_LATE_VECTOR_NAME = "vision_late"
VISION_GLOBAL_VECTOR_NAME = "vision_global"
VISION_DENSE_VECTOR_FIELD = "vision_dense_vec"
VISION_LATE_VECTOR_FIELD = "vision_late_vec"
VISION_GLOBAL_VECTOR_FIELD = "vision_global_vec"
VISION_SOURCE_CHUNK_IDS_FIELD = "source_chunk_ids_kwd"
VISION_SCOPE_FIELD = "vision_scope_kwd"
VISION_REGION_CHUNK_ID_FIELD = "vision_region_chunk_id_kwd"

VISION_SCOPE_PAGE = "page"
VISION_SCOPE_REGION = "region"
# A page payload's text joins every chunk touching the page (spill-over paragraphs of the
# neighbouring pages included), so it is not the cited chunk's text. Retrieval keeps the ranked
# chunk's own text here when a page payload replaces it; the prompt still reads the page text,
# `chunks_format` shows this one as the citation's `content`.
CITED_CONTENT_FIELD = "cited_content_with_weight"
# Tier1 artifact-group GROUP point (RFC §5). A GROUP is keyed by its
# artifact_group_id, NOT by page — so `_candidate_key` must branch on this scope
# before it falls back to the page key (else two GROUPs on page 0 collide).
VISION_SCOPE_GROUP = "group"

# Invariant 160: navigation content (table of contents / back-of-book index), as labelled by the
# parser's layout model (Docling `document_index`). Stamped on text chunks and vision points; ranked
# retrieval and prompt assembly exclude it — it points at content, it is not content.
NAVIGATION_KIND_FIELD = "navigation_kind_kwd"
NAVIGATION_KIND_DOCUMENT_INDEX = "document_index"


def is_navigation_chunk(chunk) -> bool:
    return isinstance(chunk, dict) and bool(chunk.get(NAVIGATION_KIND_FIELD))


def stamp_navigation_units(units: list[dict], chunks: list[dict]) -> int:
    """Invariant 160: a vision unit is navigation iff it has source chunks and EVERY one of them is a
    navigation chunk. A region inherits from its source chunk; a page unit (sources = all chunks of that
    page) is stamped only when the page holds nothing but navigation — positive evidence, no gap filling.
    Returns the number of stamped units."""
    kinds = {chunk.get("id"): chunk.get(NAVIGATION_KIND_FIELD) for chunk in chunks or () if chunk.get("id")}
    stamped = 0
    for unit in units or ():
        sources = [cid for cid in (unit.get(VISION_SOURCE_CHUNK_IDS_FIELD) or []) if cid]
        found = {kinds.get(cid) for cid in sources}
        if sources and None not in found and len(found) == 1:
            unit[NAVIGATION_KIND_FIELD] = next(iter(found))
            stamped += 1
    return stamped

# ---------------------------------------------------------------------------
# Sparse mode constants
# ---------------------------------------------------------------------------
VISION_SPARSE_MODE_OFF = "off"
VISION_SPARSE_MODE_BM25 = "bm25"
VISION_SPARSE_MODE_SENTENCE_TRANSFORMERS = "sentence_transformers"
VISION_SPARSE_MODE_FASTEMBED = "fastembed"  # legacy, kept for backward compat
VISION_SPARSE_MODE_MINICOIL = "minicoil"

# ---------------------------------------------------------------------------
# Pool strategy constants
# ---------------------------------------------------------------------------
VISION_POOL_AUTO = "auto"
VISION_POOL_ROW_MEAN = "row_mean"
VISION_POOL_GAUSSIAN = "gaussian"
VISION_POOL_CONV1D = "conv1d"
VISION_POOL_TILE_MEAN = "tile_mean"
_VALID_POOL_STRATEGIES = {
    VISION_POOL_AUTO,
    VISION_POOL_ROW_MEAN,
    VISION_POOL_GAUSSIAN,
    VISION_POOL_CONV1D,
    VISION_POOL_TILE_MEAN,
}

# ---------------------------------------------------------------------------
# Toolkit version range we've tested against
# ---------------------------------------------------------------------------
_TOOLKIT_MIN_VERSION = "0.2.0"
_TOOLKIT_MAX_VERSION = "0.3.0"  # exclusive


# RC-267 (invariant 291): the per-dataset collection carries the dataset's ``vision_generation``. The contract is the
# golden ``test/unit_test/rag/utils/rc267_vision_collection_name_golden.json`` (shared with the lab).
VISION_GENERATION_MAX = 2147483647  # the INT NOT NULL DEFAULT 0 columns
_PER_KB_VISION_RE = re.compile(r"^ragflow_([0-9a-f]{32})_([0-9a-f]{32})(?:_g([1-9][0-9]*))?_vision$")
_LEGACY_VISION_RE = re.compile(r"^ragflow_([0-9a-f]{32})_vision$")


def _checked_generation(generation) -> int:
    if isinstance(generation, bool) or not isinstance(generation, int):
        raise ValueError(f"vision generation must be an int, got {type(generation).__name__}")
    if not 0 <= generation <= VISION_GENERATION_MAX:
        raise ValueError(f"vision generation {generation} outside 0..{VISION_GENERATION_MAX}")
    return generation


def vision_index_name(tenant_id: str, kb_id: str = None, *, generation: int = None) -> str:
    """Return the Qdrant vision collection name.

    ``vision_index_name(t)`` (``kb_id`` None) is the legacy tenant-wide name ``ragflow_{t}_vision``, never generated.
    The per-dataset name is ``ragflow_{t}_{kb}_vision`` for generation 0 (the name before RC-267) and
    ``ragflow_{t}_{kb}_g{N}_vision`` for N >= 1. Fail closed: a ``kb_id`` (``""`` included) without a generation
    raises ``ValueError`` (golden R1), as does ``kb_id == ""`` with one, and a generation outside 0..2147483647. The
    ids are not checked for shape here; the parser is the strict side.
    """
    if kb_id is None:
        return f"ragflow_{tenant_id}{VISION_COLLECTION_SUFFIX}"
    if generation is None:
        raise ValueError("a per-dataset vision collection name needs the dataset's vision generation")
    if kb_id == "":
        raise ValueError("a per-dataset vision collection needs a dataset id")
    generation = _checked_generation(generation)
    if generation == 0:
        return f"ragflow_{tenant_id}_{kb_id}{VISION_COLLECTION_SUFFIX}"
    return f"ragflow_{tenant_id}_{kb_id}_g{generation}{VISION_COLLECTION_SUFFIX}"


def task_vision_generation(task) -> int:
    """RC-267 (invariant 291): the task row's ``vision_generation`` stamp (selected by ``TaskService.get_task``).
    Executor writers name their collection from it, never from the dataset's current value. A task dict without a
    stamp is refused, never read as 0: a guessed generation could write into another generation's collection."""
    generation = task.get("vision_generation") if isinstance(task, dict) else None
    if isinstance(generation, bool) or not isinstance(generation, int):
        raise RuntimeError(f"task {task.get('id') if isinstance(task, dict) else task!r} carries no vision_generation stamp")
    return generation


def parse_vision_collection_name(name: str) -> dict:
    """Classify a collection name (whole-string match): ``{"kind": "per_kb", "tenant_id", "kb_id", "generation"}``,
    ``{"kind": "legacy", "tenant_id"}`` or ``{"kind": "reject"}`` (anything else, a generation above the maximum
    included). Accepts only 32-character lowercase hex ids."""
    if not isinstance(name, str):
        return {"kind": "reject"}
    m = _PER_KB_VISION_RE.fullmatch(name)
    if m:
        digits = m.group(3)
        # Bound the digit count before int(): a name is untrusted input.
        if digits is not None and (len(digits) > len(str(VISION_GENERATION_MAX)) or int(digits) > VISION_GENERATION_MAX):
            return {"kind": "reject"}
        return {"kind": "per_kb", "tenant_id": m.group(1), "kb_id": m.group(2), "generation": int(digits or 0)}
    m = _LEGACY_VISION_RE.fullmatch(name)
    if m:
        return {"kind": "legacy", "tenant_id": m.group(1)}
    return {"kind": "reject"}


def owned_by(name: str, tenant_id: str, kb_id: str) -> bool:
    """True when the whole collection ``name`` belongs to dataset ``(tenant_id, kb_id)`` and may be dropped whole:
    a per-dataset name of any generation with exactly those ids. The legacy collection is owned by no dataset."""
    parsed = parse_vision_collection_name(name)
    return parsed["kind"] == "per_kb" and parsed["tenant_id"] == tenant_id and parsed["kb_id"] == kb_id


def is_vision_enabled(parser_config: dict | None) -> bool:
    return bool((parser_config or {}).get("enable_vision_rag"))


def is_vision_enabled_for_doc(doc_parser_config: dict | None, kb_parser_config: dict | None) -> bool:
    """Effective vision-enable for a single document (SSoT for the precedence).

    The KB toggle is the single source of truth EXCEPT an explicit doc-level
    opt-out (enable_vision_rag=False) wins — the per-document skip-vision
    backdoor. A document cannot force vision ON in a non-vision KB. This mirrors
    the enable resolution in task_executor._effective_vision_parser_config and
    gates the vision-only all-or-nothing hard-fail behavior (abort + purge);
    regular text docs and opted-out docs keep upstream retry/partial behavior.
    """
    doc_pc = doc_parser_config or {}
    kb_pc = kb_parser_config or {}
    if doc_pc.get("enable_vision_rag") is False:
        return False
    kb_val = kb_pc.get("enable_vision_rag")
    if kb_val is not None:
        return bool(kb_val)
    return bool(doc_pc.get("enable_vision_rag"))


def is_artifact_enrichment_enabled_for_doc(doc_parser_config: dict | None, kb_parser_config: dict | None) -> bool:
    """Effective artifact-group enrichment enable for a single document (SSoT).

    Mirrors ``is_vision_enabled_for_doc``: the KB toggle is the source of truth
    EXCEPT an explicit doc-level opt-out (``artifact_enrichment_enabled=False``)
    wins; a document cannot force enrichment ON in a KB that has it off/unset.
    Absent everywhere ⇒ the P4 ship default ``ARTIFACT_ENRICHMENT_DEFAULT_ON`` (RFC §9/§10 P4) —
    ``False`` today (opt-in per dataset), so unchanged; flipping that constant is the AUTH-gated
    rollout, and any explicit doc/KB value still wins over it.

    IMPORTANT (slice 3b-2 callers): pass the RAW document and KB parser configs,
    NOT the merged effective-vision dict from
    ``task_executor._effective_vision_parser_config`` — that merge lets the KB
    value clobber a doc-level False (the KB config is the authority there),
    which would defeat the per-document opt-out this helper encodes.
    """
    from common.constants import ARTIFACT_ENRICHMENT_DEFAULT_ON

    doc_pc = doc_parser_config or {}
    kb_pc = kb_parser_config or {}
    if doc_pc.get("artifact_enrichment_enabled") is False:
        return False
    kb_val = kb_pc.get("artifact_enrichment_enabled")
    if kb_val is not None:
        return bool(kb_val)
    doc_val = doc_pc.get("artifact_enrichment_enabled")
    if doc_val is not None:
        return bool(doc_val)
    # P4 ship default (AUTH-gated): nobody chose → the product default. False today, so this is
    # byte-identical to the prior behaviour; flipping the constant is the rollout.
    return ARTIFACT_ENRICHMENT_DEFAULT_ON


def artifact_enrichment_lock_key(kb_id, doc_id) -> str:
    """Redis key of the per-document enrichment single-flight lock (RFC §5e). One definition for
    the executor (acquire) and the settle scheduler (in-flight check), so they cannot drift."""
    return f"artifact_enrichment::{kb_id}::{doc_id}"


def artifact_enrichment_vlm_decisions_key(kb_id: str, doc_id: str) -> str:
    """Redis hash of the §3c lane's settled per-candidate decisions for one document: a retry re-asks
    only the candidates whose call failed (invariant 153e), and a re-enrichment reuses every answer
    whose candidate is unchanged (invariant 156 — kept after complete runs)."""
    return f"artifact_enrichment_vlm_decisions::{kb_id}::{doc_id}"


def artifact_enrichment_vlm_model_for_doc(doc_parser_config: dict | None, kb_parser_config: dict | None) -> str:
    """Effective §3c residual-VLM adjudicator model id for a doc (RFC §3c / P2): the DATASET's
    pick, always (operator decision 2026-09-23). A per-document ``artifact_enrichment_vlm_model``
    is ignored — document parser configs are copies taken at upload, so a stale copy kept four
    TCM Test books on a retired local model after the dataset moved to a hosted one. Empty/absent
    ⇒ ``""`` (the residual lane is OFF → deterministic P1 only). An explicit picker value — NEVER
    the tenant default VLM (user decision 2026-09-14). Meaningful only when enrichment is enabled
    for the doc; the caller gates on ``is_artifact_enrichment_enabled_for_doc`` first.
    ``doc_parser_config`` stays in the signature so callers need no change. (invariant 153)"""
    return str((kb_parser_config or {}).get("artifact_enrichment_vlm_model") or "").strip()


def expected_artifact_enrichment_version(doc_parser_config: dict | None, kb_parser_config: dict | None) -> str:
    """The ``artifact_enrichment_version`` a doc should carry once enriched at the CURRENT code +
    config — the SSoT the §4 settle skip-queue (`document_service`) AND the handler stamp
    (`task_handler`) MUST both consult, or a mismatch would re-queue forever / stamp stale.

    Deterministic P1 output is versioned by ``ARTIFACT_ENRICHMENT_ANALYSIS_VERSION``. When the §3c
    residual-VLM lane is active for the doc (a model is selected AND enrichment is on), the version
    also encodes ``ARTIFACT_ENRICHMENT_VLM_VERSION`` + a short hash of the model id, so toggling the
    lane or changing the model re-enriches ONLY the docs that use it. A model-unset doc keeps the
    plain analysis version (byte-identical to P1 — existing enriched docs never re-enrich from a
    VLM-version bump). Kept short to fit the 32-char ``document.artifact_enrichment_version``
    column (the model id is HASHED, never stored verbatim)."""
    from common.constants import (
        ARTIFACT_ENRICHMENT_ANALYSIS_VERSION,
        ARTIFACT_ENRICHMENT_HEADING_PREFIX_VERSION,
        ARTIFACT_ENRICHMENT_VLM_VERSION,
    )

    version = ARTIFACT_ENRICHMENT_ANALYSIS_VERSION
    model = artifact_enrichment_vlm_model_for_doc(doc_parser_config, kb_parser_config)
    if model and is_artifact_enrichment_enabled_for_doc(doc_parser_config, kb_parser_config):
        model_hash = xxhash.xxh64(model.encode("utf-8", "surrogatepass")).hexdigest()[:10]
        version = f"{version}.vlm{ARTIFACT_ENRICHMENT_VLM_VERSION}.{model_hash}"  # e.g. "3.vlm1.1a2b3c4d5e"
    # P3 heading-prefix is INDEPENDENT of enrichment grouping — it re-embeds tier0 children whenever
    # enabled, so it advances the version on its own (toggling it re-embeds / rolls back the doc).
    if is_artifact_heading_prefix_enabled_for_doc(doc_parser_config, kb_parser_config):
        version = f"{version}.hp{ARTIFACT_ENRICHMENT_HEADING_PREFIX_VERSION}"  # e.g. "3.hp1" or "3.vlm1.<hash>.hp1"
    return version


def is_artifact_heading_prefix_enabled_for_doc(doc_parser_config: dict | None, kb_parser_config: dict | None) -> bool:
    """Effective P3 heading-prefix enable for a doc (RFC §10 P3). Mirrors
    ``is_artifact_enrichment_enabled_for_doc``: KB toggle is the SoT except an explicit doc-level
    opt-out wins; absent everywhere ⇒ False (off by default).

    P3 re-embeds tier0 children independent of GROUPING (a child need not be in any group). It is
    NOT independent of the enrichment ENABLE gate, though: the re-embed runs inside the enrichment
    task, and the §4 settle poll only queues that task when ``is_artifact_enrichment_enabled_for_doc``
    is true. So heading-prefix takes effect only while artifact enrichment is enabled for the doc —
    turning heading-prefix off (enrichment still on) rolls the prefixes back on the next run, but
    turning enrichment OFF entirely leaves any applied prefixes in place until enrichment is
    re-enabled or the doc is reparsed (a documented coupling, not a loop/corruption)."""
    doc_pc = doc_parser_config or {}
    kb_pc = kb_parser_config or {}
    if doc_pc.get("artifact_heading_prefix_enabled") is False:
        return False
    kb_val = kb_pc.get("artifact_heading_prefix_enabled")
    if kb_val is not None:
        return bool(kb_val)
    return bool(doc_pc.get("artifact_heading_prefix_enabled"))


def vision_sparse_mode(parser_config: dict | None) -> str:
    return str((parser_config or {}).get("vision_sparse_mode", VISION_SPARSE_MODE_OFF) or VISION_SPARSE_MODE_OFF).strip().lower()


def vision_sparse_model_id(parser_config: dict | None) -> str | None:
    value = (parser_config or {}).get("vision_sparse_model_id")
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def vision_quantization(parser_config: dict | None) -> str:
    """Per-dataset vision multivector storage quantization mode.

    'none' (float32, default — byte-identical to legacy), 'int8' (scalar, ~4x,
    robust at any dim), or 'binary' (~32x, best at high dim — pair with rescore).
    Kept here (Qdrant-agnostic) so the mode resolves the same everywhere; the
    Qdrant translation lives in qdrant_conn (a vision-owned method).
    """
    mode = str((parser_config or {}).get("vision_quantization", "none") or "none").strip().lower()
    return mode if mode in ("none", "int8", "binary") else "none"


# The dataset-owned vision settings. ONE list, shared with the dataset service's
# snapshot propagation — an allowlist that exists in two places drifts, and this
# one already needed a manual repair once (`vision_adaptive_scope`).
VISION_PARSER_CONFIG_KEYS = frozenset(
    {
    "enable_vision_rag",
    "vision_retrieval_id",
    "tenant_vision_retrieval_id",
    "vision_sparse_mode",
    "vision_sparse_model_id",
    "vision_batch_size",
    "vision_page_dpi",
    "vision_candidate_k",
    "vision_topk",
    "vision_sparse_topk",
    "vision_rrf_k",
    "vision_rrf_weights",
    "vision_answer_expansion",
    "vision_quantization",
    "vision_token_pool",
    # Adaptive vision scope (2026-07-05): the KB-level flag must reach the
    # executor's effective config — first measurement run silently gated
    # nothing because this allowlist dropped it.
    "vision_adaptive_scope",
    # Artifact-group enrichment gate (RFC §9, slice 3b-1). Listed in THIS set
    # (not a sibling frozenset) so snapshot propagation + chunk-method-change
    # preservation carry it; a second copy is how vision_adaptive_scope was
    # once silently dropped. Inert in the vision path — nothing branches on it.
    "artifact_enrichment_enabled",
    "artifact_enrichment_vlm_model",
    "artifact_heading_prefix_enabled",
    # RC-247 (invariant 262): the ingestion keys follow the dataset like every other
    # vision setting. The query reads stages and toolkit from the dataset, so a stale
    # snapshot wrote points the query asked the wrong vectors of.
    "vision_use_toolkit",
    "vision_pool_strategy",
    "vision_pool_max_rows",
    "vision_autocrop",
    "vision_autocrop_threshold",
    "vision_search_stages",
    }
)

# RC-269: the keys a reader outside the parse takes from the DATASET with a default (the query: stages and
# toolkit; the settings route: stages). A dataset without a value means that default at ingest too, never
# the document snapshot's value: the parse would write vectors for stages the query and the settings route
<<<<<<< lab
# do not see. A subset of the list above.
VISION_DATASET_DEFAULTED_KEYS = frozenset({"vision_search_stages", "vision_use_toolkit"})
||||||| base
=======
# do not see. A subset of the list above. RC-357 (D5, invariant 292): ``vision_quantization`` too; the route and
# retrieval read it from the dataset row with the default ``none``, so the create-time writer must not take the
# document snapshot's mode.
VISION_DATASET_DEFAULTED_KEYS = frozenset({"vision_search_stages", "vision_use_toolkit", "vision_quantization"})
>>>>>>> fork


def vision_token_pool(parser_config: dict | None) -> str:
    """Per-dataset doc-side token pooling for the stored LATE multivector.

    'none' (default), 'mean_2' (~2x fewer tokens), 'mean_4' (~4x). Shrinks the
    stored multivector (the storage bulk); the query side stays full — standard
    ColBERT-style token pooling. Applies only to newly indexed documents.
    """
    mode = str((parser_config or {}).get("vision_token_pool", "none") or "none").strip().lower()
    return mode if mode in ("none", "mean_2", "mean_4") else "none"


def pool_multivector_tokens(vectors, mode: str):
    """Mean-pool consecutive doc-side token vectors by the factor implied by mode
    ('mean_2'->2, 'mean_4'->4); 'none'/unknown returns vectors unchanged.

    Skips pooling when there are too few tokens to pool. Preserves the per-token
    dimension (reduces token COUNT, not dim) so the Qdrant late_vector_size is
    unaffected. Returns a numpy array when pooling is applied.
    """
    factor = {"mean_2": 2, "mean_4": 4}.get(mode, 1)
    if factor == 1:
        return vectors
    import numpy as np

    arr = np.asarray(vectors, dtype=np.float32)
    if arr.ndim != 2 or arr.shape[0] <= factor:
        return vectors
    n = arr.shape[0]
    groups = [arr[i : i + factor].mean(axis=0) for i in range(0, n, factor)]
    return np.stack(groups)


# ---------------------------------------------------------------------------
# Toolkit feature flag + config helpers
# ---------------------------------------------------------------------------

def vision_use_toolkit(parser_config: dict | None) -> bool:
    """When False, bypass all visual-rag-toolkit calls and fall back to built-in pooling/2-stage search."""
    return bool((parser_config or {}).get("vision_use_toolkit", True))


def vision_pool_strategy(parser_config: dict | None) -> str:
    raw = str((parser_config or {}).get("vision_pool_strategy", VISION_POOL_AUTO) or VISION_POOL_AUTO).strip().lower()
    return raw if raw in _VALID_POOL_STRATEGIES else VISION_POOL_AUTO


def vision_pool_max_rows(parser_config: dict | None) -> int:
    try:
        val = int((parser_config or {}).get("vision_pool_max_rows", 32) or 32)
    except (TypeError, ValueError):
        val = 32
    return max(8, min(val, 128))


def vision_adaptive_scope(parser_config: dict | None) -> bool:
    """Read the legacy adaptive-scope preference without changing saved config.

    Source-provenance eligibility now excludes native prose with either value;
    layout="text" alone cannot distinguish OCR from born-digital prose. The
    former PDF layout-only optimisation is superseded by that mandatory contract.
    The preference still enables region-only sidecars for reflowable documents.
    Unknown and OCR evidence must not be discarded when this preference is on.
    """
    return bool((parser_config or {}).get("vision_adaptive_scope", False))


def vision_autocrop(parser_config: dict | None) -> bool:
    return bool((parser_config or {}).get("vision_autocrop", True))


def vision_autocrop_threshold(parser_config: dict | None) -> float:
    """The stored threshold; 0 is a valid value (RC-247). Missing, None or unparsable gives 0.95."""
    raw = (parser_config or {}).get("vision_autocrop_threshold")
    try:
        val = 0.95 if raw is None else float(raw)
    except (TypeError, ValueError):
        val = 0.95
    return max(0.0, min(val, 1.0))


def vision_search_stages(parser_config: dict | None) -> int:
    try:
        val = int((parser_config or {}).get("vision_search_stages", 2) or 2)
    except (TypeError, ValueError):
        val = 2
    return val if val in (2, 3) else 2


def vision_global_prefetch_k(parser_config: dict | None) -> int:
    try:
        val = int((parser_config or {}).get("vision_global_prefetch_k", 512) or 512)
    except (TypeError, ValueError):
        val = 512
    return max(64, min(val, 4096))


def vision_score_threshold(parser_config: dict | None) -> float:
    try:
        val = float((parser_config or {}).get("vision_score_threshold", 0.0) or 0.0)
    except (TypeError, ValueError):
        val = 0.0
    return max(0.0, min(val, 1.0))


def vision_iou_threshold(parser_config: dict | None) -> float:
    try:
        val = float((parser_config or {}).get("vision_iou_threshold", 0.3) or 0.3)
    except (TypeError, ValueError):
        val = 0.3
    return max(0.0, min(val, 1.0))


VISION_PATCH_PERCENTILE_DEFAULT = 90  # invariant 206: the measured box rule (RC-28 design §13)


def vision_patch_percentile(parser_config: dict | None) -> int:
    try:
        val = int((parser_config or {}).get("vision_patch_percentile", VISION_PATCH_PERCENTILE_DEFAULT) or VISION_PATCH_PERCENTILE_DEFAULT)
    except (TypeError, ValueError):
        val = VISION_PATCH_PERCENTILE_DEFAULT
    return max(50, min(val, 99))


def vision_patch_snap(parser_config: dict | None) -> bool:
    """Invariant 208: snap a patch box to the parser region it overlaps. Off until the §13 pilot shows better boxes."""
    return (parser_config or {}).get("vision_patch_snap") is True


# ---------------------------------------------------------------------------
# Grounding defaults (chat-level llm_setting)
# ---------------------------------------------------------------------------
VISION_GROUNDING_ENABLED_DEFAULT = True
VISION_GROUNDING_TOPK_DEFAULT = 12

# Late-interaction (MaxSim) rerank scores aren't bounded to [0,1] and scale
# with query length, so we gate by ratio against the top score rather than an
# absolute threshold. 0.85 means "drop any candidate scoring less than 85% of
# the top candidate"; this is the primary defence against off-topic vision
# pages contaminating the answer context for text-leaning questions.
# Tuned against jina-v4 MaxSim score distributions, which are tightly
# clustered (typical floor/top ratios around 0.85-0.90 on real corpora);
# a looser cut leaves the gate inert. 0.0 disables the gate.
VISION_RERANK_MIN_RELATIVE_DEFAULT = 0.85


def vision_grounding_enabled(llm_setting: dict | None) -> bool:
    val = (llm_setting or {}).get("vision_grounding_enabled")
    return val if val is not None else VISION_GROUNDING_ENABLED_DEFAULT


def vision_grounding_topk(llm_setting: dict | None) -> int:
    val = (llm_setting or {}).get("vision_grounding_topk")
    if val is not None:
        # Sanity floor only (>=1); no hidden upper cap. The GUI slider is the
        # user-facing range and the runtime min(final_limit, provider_cap) is the
        # physical bound — the backend must not silently clamp a value the GUI
        # allowed (contract: no untunable hard caps).
        return max(1, int(val))
    return VISION_GROUNDING_TOPK_DEFAULT


# Pages one stitched section panel glues together (invariant 231 slice S-E, RFC §10). It sizes one panel and never
# limits how much evidence passes. No production reader until the U-S panel presentation ships; the harness's U-S arm
# reads it through this resolver.
VISION_SECTION_PANEL_MAX_PAGES_DEFAULT = 3


def vision_section_panel_max_pages(llm_setting: dict | None) -> int:
    """Per-dialog pages per section panel: an integer >= 1.

    A missing, null, boolean, non-numeric, non-integral or non-finite value, and any value below 1, uses the default;
    a string of ASCII digits only ("5"; not "5_0", " 5 " or other scripts' digits) parses.
    """
    val = (llm_setting or {}).get("vision_section_panel_max_pages")
    if isinstance(val, bool):
        pages = None
    elif isinstance(val, int):
        pages = val
    elif isinstance(val, float) and val.is_integer():
        pages = int(val)
    elif isinstance(val, str) and val.isascii() and val.isdigit():
        pages = int(val)
    else:
        pages = None
    return pages if pages is not None and pages >= 1 else VISION_SECTION_PANEL_MAX_PAGES_DEFAULT


# 0 = unlimited (provider default). The GUI default is 2048 so a runaway
# grounder cannot sit for 17 minutes unless the operator chooses 0.
VISION_GROUNDING_MAX_COMPLETION_TOKENS_DEFAULT = 2048


def vision_grounding_max_completion_tokens(llm_setting: dict | None) -> int:
    """Operator cap on Stage-1 grounder *output* tokens.

    ``0`` means do not send a completion cap. Missing key uses the documented
    GUI default (2048). There is no hidden backend maximum above the slider.
    """
    val = (llm_setting or {}).get("vision_grounding_max_completion_tokens")
    if val is None:
        return VISION_GROUNDING_MAX_COMPLETION_TOKENS_DEFAULT
    try:
        return max(0, int(val))
    except (TypeError, ValueError):
        return VISION_GROUNDING_MAX_COMPLETION_TOKENS_DEFAULT


# Wall-clock bound on one grounder request, the client's own retries included.
# W2a (2026-10-21): replies at the completion cap took up to ~710 s and two
# requests never answered.
VISION_GROUNDING_REQUEST_TIMEOUT_SECONDS_DEFAULT = 600


def vision_grounding_request_timeout_seconds(llm_setting: dict | None) -> float | None:
    """Operator bound, in seconds, on one Stage-1 grounder request.

    ``0`` (and a negative value, read as ``0``) means no bound, as ``0`` means
    no cap for the completion-token sibling: ``None``. A missing, boolean,
    non-numeric or non-finite value uses the default; a numeric string parses.
    """
    val = (llm_setting or {}).get("vision_grounding_request_timeout_seconds")
    if val is None or isinstance(val, bool):
        return float(VISION_GROUNDING_REQUEST_TIMEOUT_SECONDS_DEFAULT)
    try:
        seconds = float(val)
    except (TypeError, ValueError):
        return float(VISION_GROUNDING_REQUEST_TIMEOUT_SECONDS_DEFAULT)
    if not math.isfinite(seconds):
        return float(VISION_GROUNDING_REQUEST_TIMEOUT_SECONDS_DEFAULT)
    return seconds if seconds > 0 else None


def vision_grounding_budget_mode(llm_setting: dict | None) -> str:
    """Region-budget sizing mode (2026-07-05, GUI knob):

    - ``fixed`` (default): fill up to ``vision_grounding_topk`` slots.
    - ``relevance``: budget = candidates within the ``vision_rerank_min_relative``
      relevance bound of the top candidate, with topk as the CEILING — reuses
      the existing continuous dial, introduces no new number. Trade-off is
      explicit: fewer wasted grounder calls vs. possible breadth loss on
      queries whose relevant evidence scores low (the tcm-004 cross-book
      class) — which is why fixed stays the default until gold-set measured.
    """
    mode = str((llm_setting or {}).get("vision_grounding_budget_mode") or "fixed").strip().lower()
    return mode if mode in ("fixed", "relevance") else "fixed"


def vision_rerank_min_relative(llm_setting: dict | None) -> float:
    val = (llm_setting or {}).get("vision_rerank_min_relative")
    if val is None:
        return VISION_RERANK_MIN_RELATIVE_DEFAULT
    try:
        coerced = float(val)
    except (TypeError, ValueError):
        return VISION_RERANK_MIN_RELATIVE_DEFAULT
    return max(0.0, min(coerced, 1.0))


# ---------------------------------------------------------------------------
# Toolkit availability check
# ---------------------------------------------------------------------------
_toolkit_checked = False
_toolkit_available = False


def is_toolkit_available() -> bool:
    """Check if visual-rag-toolkit is installed and within the tested version range."""
    global _toolkit_checked, _toolkit_available
    if _toolkit_checked:
        return _toolkit_available
    _toolkit_checked = True
    try:
        import visual_rag
        from packaging.version import Version
        ver = Version(visual_rag.__version__)
        if ver < Version(_TOOLKIT_MIN_VERSION) or ver >= Version(_TOOLKIT_MAX_VERSION):
            logger.warning(
                "visual-rag-toolkit %s is outside tested range [%s, %s). "
                "Falling back to built-in pooling.",
                visual_rag.__version__, _TOOLKIT_MIN_VERSION, _TOOLKIT_MAX_VERSION,
            )
            _toolkit_available = False
        else:
            logger.info(
                "visual-rag-toolkit %s available; toolkit pooling, autocrop, "
                "and 3-stage retrieval may be used when enabled.",
                visual_rag.__version__,
            )
            _toolkit_available = True
    except ImportError as exc:
        logger.warning(
            "visual-rag-toolkit is enabled but cannot be imported; install "
            "'visual-rag-toolkit[qdrant]>=%s,<%s' to use toolkit pooling, "
            "autocrop, and 3-stage retrieval. Falling back to built-in "
            "row-mean pooling and 2-stage search. Import error: %s",
            _TOOLKIT_MIN_VERSION,
            _TOOLKIT_MAX_VERSION,
            exc,
        )
        _toolkit_available = False
    except Exception:
        logger.warning("Failed to check visual-rag-toolkit version", exc_info=True)
        _toolkit_available = False
    return _toolkit_available


# ---------------------------------------------------------------------------
# Existing helpers
# ---------------------------------------------------------------------------

def parse_rrf_weights(weights: str | None) -> tuple[float, float, float]:
    # Vision-first default: vision is the primary retrieval signal (0.65),
    # text is a supplementary sidecar (0.25), sparse is a keyword hint (0.10).
    DEFAULT = "0.25,0.10,0.65"
    raw = (weights or DEFAULT).split(",")
    values = [float(part.strip()) for part in raw[:3]]
    while len(values) < 3:
        values.append(0.0)
    total = sum(values)
    if total <= 0:
        return 0.25, 0.10, 0.65
    return tuple(v / total for v in values[:3])


def combine_sparse_text(parts: Iterable[str]) -> str:
    return "\n".join(part for part in parts if part)


_NO_FLOW_KEY = object()


def _flow_sub_ordinal(chunk: dict):
    """The sibling sub-ordinal: a missing value counts as 0; a present but unparseable one gives no key."""
    value = chunk.get("chunk_sub_ord_int")
    if isinstance(value, (list, tuple)):
        value = value[0] if value else None
    if value is None:
        return 0
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return _NO_FLOW_KEY


def vision_page_order(chunks) -> list:
    """One page's chunks in chunk-start flow order (RC-410, invariant 298).

    When every chunk carries a parser flow ordinal, a stable sort on ``(ordinal, sub-ordinal)``; equal keys keep the
    input order. Otherwise the whole page keeps the input order: a page is never half-sorted. The key is the
    chunk's start ordinal, so this is chunk-start flow order, not exact reading order. Returns a new list.
    """
    from rag.utils.sections import chunk_ordinal  # sections imports this module

    chunks = list(chunks)
    keys = []
    for chunk in chunks:
        ordinal = chunk_ordinal(chunk)
        sub_ordinal = _flow_sub_ordinal(chunk)
        if ordinal is None or sub_ordinal is _NO_FLOW_KEY:
            return chunks
        keys.append((ordinal, sub_ordinal))
    order = sorted(range(len(chunks)), key=keys.__getitem__)
    return [chunks[i] for i in order]


def vision_page_text(chunks) -> str:
    """A page vision point's text: the full text of each chunk on the page, in
    the order given (the caller orders the page, see ``vision_page_order``), once
    per chunk id and once per distinct text. It never reorders: the edit-time
    resync of the points a chunk feeds (invariant 168) replays the stored source
    id order through it."""
    parts = []
    seen_chunk_ids = set()
    seen_text = set()
    for chunk in chunks:
        chunk_id = chunk.get("id")
        if chunk_id and chunk_id in seen_chunk_ids:
            continue
        if chunk_id:
            seen_chunk_ids.add(chunk_id)
        text = chunk.get("content_with_weight") or ""
        normalized = re.sub(r"\s+", " ", text).strip().lower()
        if not normalized or normalized in seen_text:
            continue
        seen_text.add(normalized)
        parts.append(text)
    return combine_sparse_text(parts)


def is_region_scope(payload: dict | None) -> bool:
    return str((payload or {}).get(VISION_SCOPE_FIELD, "") or "").strip().lower() == VISION_SCOPE_REGION


def sparse_vector_to_payload(sparse_vector: SparseVector | None) -> dict | None:
    if sparse_vector is None or not sparse_vector.indices:
        return None
    return sparse_vector.to_dict_old()
