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
"""Visual graph, pass 1 (slice 1): pixel-native figure nodes and edges.

Design contract (docs/develop/visual_graph_pendant_plan.md, v2.1): figures —
region crops incl. text-source-less tables — become graph nodes; edges never
depend on extracted text. Two edge classes in this pass:

- ``adjacent``           same document, page distance within an operator-set
                         radius (layout structure; free).
- ``visually_similar``   MUTUAL top-k MaxSim neighbors of the stored late
                         multivectors, in-space (crop↔crop). Rank-based by
                         construction — absolute similarity on this space is
                         a rank artifact, mutual rank membership is not.

Cross-modal rail: every region point already persists its source text chunks
(``source_chunk_ids_kwd``); figure nodes carry them as an attribute so a
figure links to the text-born prose around it without OCRing the figure.

Retroactive by design: consumes only what ingestion persisted (payloads +
stored vectors). Documents with no region points degrade to page-level nodes
and are COUNTED, never silently upgraded.

Storage matches graphrag exactly (entity/relation chunk rows with
``knowledge_graph_kwd``), so KGSearch and the structure viewers see figure
nodes with zero structural work.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections import defaultdict
from contextlib import asynccontextmanager
from typing import Any, Callable

from rag.utils.vision_rag import (
    VISION_DENSE_VECTOR_NAME,
    VISION_SCOPE_FIELD,
    VISION_SCOPE_GROUP,
    VISION_SCOPE_REGION,
    VISION_SOURCE_CHUNK_IDS_FIELD,
    vision_index_name,
)
from rag.visual_graph_align import ALIGN_SOURCE_SHARED_SPACE

FIGURE_ENTITY_TYPE = "figure"
ADJACENT_REL = "adjacent"
VISUALLY_SIMILAR_REL = "visually_similar"

# Ownership marker on every row this module writes. Cleanup deletes ONLY
# marker-bearing rows, so a graphrag entity that happens to be typed "figure"
# or a relation sharing a keyword can never be collateral damage.
VISUAL_GRAPH_MARKER_FIELD = "visual_graph_kwd"
VISUAL_GRAPH_MARKER = "vg1"

DEFAULT_ADJACENCY_RADIUS = 1
DEFAULT_KNN_K = 6


def figure_node_name(doc_id: str, page: int, point_id: str) -> str:
    return f"fig:{doc_id}:{page}:{point_id}"


def _first_page(payload: dict) -> int:
    pages = payload.get("page_num_int")
    if isinstance(pages, (list, tuple)) and pages:
        try:
            return int(pages[0])
        except (TypeError, ValueError):
            return 0
    try:
        return int(pages or 0)
    except (TypeError, ValueError):
        return 0


def select_figure_points(points: list[dict]) -> tuple[list[dict], dict[str, int]]:
    """Split stored vision points into figure candidates and degraded docs.

    Region-scope points are figures (the layout model already decided they
    are structural units — no prose wordlist involved). Documents that have
    ONLY page-scope points degrade to page-level nodes; the count per doc is
    returned so the operator sees the degradation instead of a silent
    upgrade.
    """
    regions: list[dict] = []
    pages_by_doc: dict[str, list[dict]] = defaultdict(list)
    docs_with_regions: set[str] = set()
    for point in points:
        doc_id = str(point.get("doc_id") or "")
        if not doc_id:
            continue
        scope = str(point.get(VISION_SCOPE_FIELD) or "").strip().lower()
        if scope == VISION_SCOPE_GROUP:
            # A tier1 artifact-group GROUP is a retrieval artifact, not a figure or
            # a page — never mint a graph node from it (RFC §5).
            continue
        if scope == VISION_SCOPE_REGION:
            regions.append(point)
            docs_with_regions.add(doc_id)
        else:
            pages_by_doc[doc_id].append(point)

    degraded: dict[str, int] = {}
    figures = list(regions)
    for doc_id, page_points in pages_by_doc.items():
        if doc_id in docs_with_regions:
            continue
        figures.extend(page_points)
        degraded[doc_id] = len(page_points)
    return figures, degraded


def adjacency_edges(figures: list[dict], radius: int = DEFAULT_ADJACENCY_RADIUS) -> list[tuple[str, str, int]]:
    """Same-document page-window pairs: (point_id_a, point_id_b, page_delta).

    Pairs are emitted once (a < b by point id) and only within *radius*
    pages. Radius is operator configuration, not a hardcoded cliff.
    """
    by_doc: dict[str, list[tuple[int, str]]] = defaultdict(list)
    for fig in figures:
        by_doc[str(fig["doc_id"])].append((_first_page(fig), str(fig["id"])))

    edges: list[tuple[str, str, int]] = []
    for _doc_id, entries in by_doc.items():
        entries.sort()
        for i, (page_a, id_a) in enumerate(entries):
            for page_b, id_b in entries[i + 1 :]:
                delta = page_b - page_a
                if delta > radius:
                    break
                if id_a == id_b:
                    continue
                lo, hi = sorted((id_a, id_b))
                edges.append((lo, hi, delta))
    # De-duplicate same-page multi-region pairs emitted through sort ties.
    return sorted(set(edges))


def mutual_knn_edges(neighbor_ranks: dict[str, list[str]]) -> list[tuple[str, str, int]]:
    """Mutual top-k pairs: (id_a, id_b, worst_rank), rank 1 = closest.

    ``neighbor_ranks[x]`` is x's neighbor id list in rank order (self
    excluded). An edge exists only when each endpoint ranks the other —
    mutuality is the degeneracy guard: absolute scores never participate.
    """
    rank_of: dict[str, dict[str, int]] = {
        pid: {other: rank for rank, other in enumerate(neighbors, start=1)}
        for pid, neighbors in neighbor_ranks.items()
    }
    edges: dict[tuple[str, str], int] = {}
    for pid, ranks in rank_of.items():
        for other, rank in ranks.items():
            if other == pid:
                continue
            back_rank = rank_of.get(other, {}).get(pid)
            if back_rank is None:
                continue
            lo, hi = sorted((pid, other))
            worst = max(rank, back_rank)
            prev = edges.get((lo, hi))
            if prev is None or worst < prev:
                edges[(lo, hi)] = worst
    return sorted((a, b, r) for (a, b), r in edges.items())


def _node_meta(fig: dict) -> dict:
    doc_id = str(fig.get("doc_id") or "")
    page = _first_page(fig)
    docnm = str(fig.get("docnm_kwd") or "")
    layout = str(fig.get("doc_type_kwd") or "").strip() or "region"
    # The stored text (VLM expansion) is DESCRIPTION ONLY — a discounted
    # convenience for humans and lexical priors, never load-bearing.
    text = str(fig.get("content_with_weight") or "").strip()
    description = text or f"{layout} on page {page} of {docnm}".strip()
    return {
        "entity_type": FIGURE_ENTITY_TYPE,
        "description": description,
        "source_id": [doc_id],
        "doc_id": doc_id,
        "page": page,
        "layout": layout,
        "img_id": str(fig.get("img_id") or ""),
        "vision_point_id": str(fig.get("id") or ""),
        "adjacent_chunk_ids": list(fig.get(VISION_SOURCE_CHUNK_IDS_FIELD) or []),
    }


def _edge_meta(rel_type: str, detail: dict, source_ids: list[str]) -> dict:
    return {
        "description": json.dumps({"type": rel_type, **detail}, ensure_ascii=False),
        "keywords": [rel_type],
        "weight": detail.get("weight", 1),
        "source_id": source_ids,
        "relation_type": rel_type,
    }


def parse_figure_node_name(name: str) -> tuple[str, int, str] | None:
    """Inverse of :func:`figure_node_name` → (doc_id, page, point_id).

    Doc ids and point ids never contain ':' (uuid/hex), pages are ints; a
    non-figure entity name returns None so callers can filter mixed relation
    sets cheaply.
    """
    if not name or not name.startswith("fig:"):
        return None
    parts = name.split(":")
    if len(parts) != 4:
        return None
    _tag, doc_id, page_s, point_id = parts
    try:
        page = int(page_s)
    except ValueError:
        return None
    if not doc_id or not point_id:
        return None
    return doc_id, page, point_id


def neighbor_point_ids(
    retrieved: list[dict],
    relations: list[dict],
    *,
    max_per_hit: int,
) -> list[tuple[str, str, int]]:
    """Slice-2 neighbor expansion, pure part.

    ``retrieved`` are vision-branch candidate payloads (need doc_id,
    page_num_int, id); ``relations`` are visually_similar relation rows with
    ``from_entity_kwd``/``to_entity_kwd`` figure names and ``weight_int``.
    Returns (source_point_id, neighbor_point_id, weight_int) for neighbors
    NOT already retrieved, strongest edges first, at most ``max_per_hit``
    per retrieved crop (operator budget, not a hidden cap).
    """
    have = {str(r.get("id")) for r in retrieved}
    names = {}
    for r in retrieved:
        pid = str(r.get("id") or "")
        doc = str(r.get("doc_id") or "")
        if pid and doc:
            names[figure_node_name(doc, _first_page(r), pid)] = pid

    by_source: dict[str, list[tuple[int, str]]] = defaultdict(list)
    for rel in relations:
        frm = str(rel.get("from_entity_kwd") or "")
        to = str(rel.get("to_entity_kwd") or "")
        try:
            weight = int(rel.get("weight_int") or 0)
        except (TypeError, ValueError):
            weight = 0
        for a, b in ((frm, to), (to, frm)):
            if a not in names:
                continue
            parsed = parse_figure_node_name(b)
            if parsed is None:
                continue
            neighbor_pid = parsed[2]
            if neighbor_pid in have:
                continue
            by_source[names[a]].append((-weight, neighbor_pid))

    out: list[tuple[str, str, int]] = []
    for source_pid, entries in by_source.items():
        entries.sort()
        seen: set[str] = set()
        for neg_weight, neighbor_pid in entries:
            if neighbor_pid in seen:
                continue
            seen.add(neighbor_pid)
            out.append((source_pid, neighbor_pid, -neg_weight))
            if len(seen) >= max_per_hit:
                break
    # Strongest edges first GLOBALLY — the caller appends in this order and
    # RRF tail rank follows it, so a lexical sort would misrank neighbors.
    out.sort(key=lambda t: (-t[2], t[0], t[1]))
    return out


DEPICTED_IN_REL = "depicted_in"
# ALIGN_SOURCE_SHARED_SPACE is imported from the pure core (single definition);
# grounding provenance only exists on this side of the seam.
ALIGN_SOURCE_GROUNDING = "grounding"
FIGURE_CLUSTER_ENTITY_TYPE = "figure_cluster"
IN_VISUAL_CLUSTER_REL = "in_visual_cluster"

# Slice 6a: unified evidence graph — text chunks join under the SAME
# mechanics (operator premise: neighbors are neighbors regardless of source).
TEXT_CHUNK_ENTITY_TYPE = "text_chunk"
TEXT_SIMILAR_REL = "textually_similar"
# Slice 6b: direct SEMANTIC text–vision edges (budgeted; cross-document
# discovery — the structural rail already covers the same-page case).
CROSS_MODAL_SIMILAR_REL = "cross_modal_similar"
# How much of the 6b budget may fail to encode before the run is treated as a
# broken encoder rather than a few outsized chunks. The two cases are orders of
# magnitude apart — the measured outlier rate is 0.015% of the TCM KB's chunks,
# a dead encoder is ~100% — so the threshold only has to sit cleanly between
# them. 5% is ~300x the measured population rate and still nowhere near broken.
# It deliberately errs loose: every drop is named, while an abort discards hours
# of completed work, so the costs of the two mistakes are nothing alike.
MAX_ENCODE_SKIP_RATIO = 0.05
# Small budgets select the TOP-ranked chunks, which skew long, so a pure ratio
# would abort a small run on its first outlier.
MAX_ENCODE_SKIP_FLOOR = 3


def _abort_if_encoder_is_dead(skipped: dict[str, str], selected: list[str], stage: str = "6b") -> None:
    """Raise once the failures stop looking like outliers and start looking broken.

    The tolerance is ``5% of the budget``, floored at 3 so a small run survives
    its first outlier, and capped at half the budget so no run can drop a
    majority and still be called a graph. Worked examples: a budget of 4
    tolerates 2, of 300 tolerates 15, of 2000 tolerates 100.

    Checked after EVERY batch rather than once at the end, so a dead encoder
    aborts BEFORE the budget is exhausted — burning the whole budget to learn it
    is the same waste this change set out to remove, in the other direction. Not
    "from the first batch": the tolerance scales with the budget, so a 2000-chunk
    run aborts after ~4 batches and a 39,674-chunk one after ~62 (codex review
    2026-08-01).
    """
    if not skipped:
        return
    # Never a majority: the floor alone would let 3 of 4 chunks fail and still
    # call the result a graph (codex review 2026-07-31).
    tolerated = min(max(MAX_ENCODE_SKIP_FLOOR, MAX_ENCODE_SKIP_RATIO * len(selected)), len(selected) // 2)
    if len(skipped) > tolerated:
        raise RuntimeError(
            f"visual_graph {stage}: {len(skipped)}/{len(selected)} inputs failed to encode "
            f"(tolerance {tolerated:.0f}) — aborting before write. First: {next(iter(skipped.items()))}"
        )


def text_chunk_node_name(doc_id: str, page: int, chunk_id: str) -> str:
    return f"txt:{doc_id}:{page}:{chunk_id}"


def graph_scope(parser_config: dict | None) -> str:
    """``visual_graph_scope``: "dataset" (default) or "file", mirroring
    RAPTOR's switch. File scope constrains SIMILARITY nomination (visual and
    textual kNN) to the query point's own document, so mutual edges stay
    intra-document. Adjacency and structural edges are intra-document by
    construction; entity alignment rails are KB-level by definition and are
    not scoped."""
    return "file" if str((parser_config or {}).get("visual_graph_scope") or "dataset").strip().lower() == "file" else "dataset"


# Qdrant rejects an oversized REQUEST outright (HTTP 400, "JSON payload (N bytes)
# is larger than allowed"), and a late-interaction query grows with its input's
# token count — slice 6b encodes full chunk text, so 32 queries overflowed a 32
# MiB limit at once. The queries themselves must stay full: doc-side token
# pooling is standard, query-side pooling is not (see `vision_token_pool`), and
# MaxSim sums one maximum PER QUERY ROW, so collapsing those rows changes the
# ranking. So the batch adapts to the payload instead of the payload to the
# batch. Matches the server's own default; set this to whatever
# QDRANT__SERVICE__MAX_REQUEST_SIZE_MB is if the deployment raised it.
_QDRANT_MAX_REQUEST_MB_ENV = "QDRANT_MAX_REQUEST_MB"
_QDRANT_DEFAULT_MAX_REQUEST_MB = 32
# `ndarray.tolist()` yields Python floats, so each value serialises with full
# double repr — `0.10000000149011612`, not `0.1`. Measured on float32 unit-norm
# vectors: 21.7 bytes/value, and 23.9 for denormals; the longest repr observed
# was 23 characters. The bound is the format's, not a guess: repr(float) is at
# most 17 significant digits plus sign, point and exponent (24 chars), plus the
# separator. An over-estimate only means more, smaller requests; an
# under-estimate is the HTTP 400 this exists to prevent, so round up.
# `test_the_size_estimate_never_under_estimates` verifies this against real
# serialised output rather than trusting the number.
_JSON_FLOAT_BYTES = 25
# The filter, limits and JSON envelope ride along with the vectors; leave room
# rather than model them.
_PAYLOAD_HEADROOM = 0.8


def _query_payload_budget_bytes() -> int:
    raw = os.environ.get(_QDRANT_MAX_REQUEST_MB_ENV)
    limit_mb = _QDRANT_DEFAULT_MAX_REQUEST_MB
    if raw:
        try:
            parsed = int(raw)
            if parsed > 0:
                limit_mb = parsed
        except ValueError:
            logging.warning("visual_graph: ignoring non-integer %s=%r", _QDRANT_MAX_REQUEST_MB_ENV, raw)
    return int(limit_mb * 1024 * 1024 * _PAYLOAD_HEADROOM)


def estimated_query_bytes(vector) -> int:
    """Serialised size of one query vector — rows x dims for a multivector."""
    if vector is None:
        return 0
    shape = getattr(vector, "shape", None)
    if shape:
        floats = 1
        for dim in shape:
            floats *= int(dim)
    elif isinstance(vector, (list, tuple)):
        floats = sum(len(row) if isinstance(row, (list, tuple)) else 1 for row in vector) or len(vector)
    else:
        return 0
    return floats * _JSON_FLOAT_BYTES


def payload_bounded_slices(vectors, budget: int | None = None):
    """Yield (start, stop) index pairs whose combined query payload fits a request.

    A single vector larger than the whole budget still goes on its own — the
    content is never truncated to fit; an honest server error beats a silently
    shortened query.
    """
    budget = _query_payload_budget_bytes() if budget is None else budget
    start = 0
    used = 0
    for index, vector in enumerate(vectors):
        size = estimated_query_bytes(vector)
        if index > start and used + size > budget:
            yield start, index
            start, used = index, 0
        used += size
    if start < len(vectors):
        yield start, len(vectors)


def _scoped_knn_filter(base_filter, doc_id: str, scope: str, qmodels):
    """Per-point kNN filter: under file scope, nomination is restricted to
    the point's own document (on top of any base KB filter)."""
    if scope != "file" or not doc_id:
        return base_filter
    doc_cond = qmodels.FieldCondition(key="doc_id", match=qmodels.MatchValue(value=str(doc_id)))
    if base_filter is None:
        return qmodels.Filter(must=[doc_cond])
    return qmodels.Filter(must=list(getattr(base_filter, "must", None) or []) + [doc_cond], must_not=getattr(base_filter, "must_not", None))


async def _evidence_text_extension(
    *,
    client,
    text_index: str,
    kb_id: str,
    figures_by_id: dict[str, dict],
    text_k: int,
    scope: str,
    progress,
) -> tuple[dict[str, dict], list[tuple[str, str, int]], list[tuple[str, str]], dict[str, dict]]:
    """Slice 6a: text chunks enter the evidence graph, lazily.

    - STRUCTURAL text–vision: each figure's persisted ``source_chunk_ids``
      become real figure↔text edges (free; always when the graph builds).
    - text–text: mutual-kNN over the chunks' EXISTING dense vectors in the
      text collection — zero new model calls, identical
      nomination-then-mutual-rank mechanic, width ``text_k`` (0 = off).
    - LAZY materialization: only chunks that EARN an edge become nodes, so
      row growth follows connectivity, never corpus size.

    Returns (materialized text points by chunk id, text–text edges,
    structural (figure_pid, chunk_id) pairs, ALL scrolled text points by
    chunk id — the slice-6b budget-selection universe).
    """
    from qdrant_client import models as qmodels

    # The evidence graph is built over REAL source chunks only. Every DERIVED
    # row in this collection — RAPTOR summaries and the ``raptor_tree`` blob,
    # knowledge-compilation artifacts (``compile_kwd``: wiki pages, skills,
    # entities) — is model-written text with no page/bbox provenance, and none
    # of them carry ``knowledge_graph_kwd``. Without these guards they enter
    # the 6a/6b universe whenever their task happened to run BEFORE the visual
    # graph, so the built graph depends on task order and the 6b vision budget
    # is spent re-encoding generated prose. Non-retrievable rows go too, using
    # the ``< 1`` semantics `qdrant_conn` applies to ``available_int``
    # everywhere else. All three stay EXCLUSIONS: a row missing the field is
    # never matched, so no ingest path that omits one silently shrinks the
    # universe.
    #
    # RC-42: a chunk row WITHOUT evidence text is stored with no text vectors
    # (`has_evidence_text`, the single rule; image-only chunks are the common
    # case). It has nothing to contribute — no text for a structural edge or a
    # text node, nothing for 6b to encode — and querying it by id on `dense`
    # 404s, failing its whole kNN batch. Requiring the dense vector removes
    # exactly those rows: the store refuses any other row without one.
    from rag.utils.sparse_vector import DENSE_VECTOR_NAME

    chunk_filter = qmodels.Filter(
        must=[
            qmodels.FieldCondition(key="kb_id", match=qmodels.MatchAny(any=[str(kb_id)])),
            qmodels.IsEmptyCondition(is_empty=qmodels.PayloadField(key="knowledge_graph_kwd")),
            qmodels.IsEmptyCondition(is_empty=qmodels.PayloadField(key="compile_kwd")),
            qmodels.HasVectorCondition(has_vector=DENSE_VECTOR_NAME),
        ],
        must_not=[
            qmodels.FieldCondition(key="raptor_kwd", match=qmodels.MatchAny(any=["raptor", "raptor_tree"])),
            qmodels.FieldCondition(key="available_int", range=qmodels.Range(lt=1)),
        ],
    )
    text_points: dict[str, dict] = {}
    offset = None
    while True:
        kwargs = {
            "collection_name": text_index,
            "scroll_filter": chunk_filter,
            "limit": 512,
            "with_payload": ["id", "doc_id", "docnm_kwd", "page_num_int", "content_with_weight"],
            "with_vectors": False,
        }
        if offset is not None:
            kwargs["offset"] = offset
        batch_points, offset = client.scroll(**kwargs)
        for point in batch_points:
            payload = dict(getattr(point, "payload", None) or {})
            cid = str(payload.get("id") or "")
            if not cid:
                continue
            payload["_qdrant_id"] = getattr(point, "id", None)
            text_points[cid] = payload
        if not batch_points or offset is None:
            break
    if not text_points:
        return {}, [], [], {}

    structural: list[tuple[str, str]] = []
    for pid, fig in figures_by_id.items():
        for cid in fig.get(VISION_SOURCE_CHUNK_IDS_FIELD) or []:
            cid = str(cid)
            if cid in text_points:
                structural.append((pid, cid))
    # A figure whose persisted source_chunk_ids repeats an id would otherwise
    # double-count degree and over-report edge counts (rows dedupe via _row_id).
    structural = sorted(set(structural))

    text_edges: list[tuple[str, str, int]] = []
    if text_k > 0:
        ordered = sorted(text_points)
        neighbor_ranks: dict[str, list[str]] = {}
        failures = 0
        batch_size = 64
        for start in range(0, len(ordered), batch_size):
            chunk_ids = ordered[start : start + batch_size]
            requests = [
                qmodels.QueryRequest(
                    query=text_points[cid]["_qdrant_id"],
                    using=DENSE_VECTOR_NAME,
                    filter=_scoped_knn_filter(chunk_filter, str(text_points[cid].get("doc_id") or ""), scope, qmodels),
                    limit=text_k * 2 + 1,
                    with_payload=["id"],
                )
                for cid in chunk_ids
            ]
            try:
                responses = client.query_batch_points(collection_name=text_index, requests=requests, timeout=120)
            except Exception as exc:
                failures += len(chunk_ids)
                logging.warning("visual_graph 6a: text kNN batch failed at offset %d: %s", start, exc)
                continue
            for cid, res in zip(chunk_ids, responses):
                ranked: list[str] = []
                for hit in getattr(res, "points", None) or []:
                    hit_cid = str(((getattr(hit, "payload", None) or {}).get("id")) or "")
                    if hit_cid and hit_cid != cid and hit_cid in text_points:
                        ranked.append(hit_cid)
                neighbor_ranks[cid] = ranked[:text_k]
            progress(0.71 + 0.01 * min(1.0, (start + len(chunk_ids)) / len(ordered)), f"text kNN {start + len(chunk_ids)}/{len(ordered)}")
        if failures:
            raise RuntimeError(f"visual_graph 6a: {failures}/{len(ordered)} text kNN queries failed — aborting before write")
        text_edges = mutual_knn_edges(neighbor_ranks)

    # Lazy materialization: only edge-earning chunks become nodes. The full
    # chunk map is returned alongside so slice 6b can select its budget from
    # the WHOLE corpus and materialize its own edge-earners the same way.
    earning: set[str] = {cid for _pid, cid in structural}
    for a, b, _r in text_edges:
        earning.add(a)
        earning.add(b)
    return {cid: text_points[cid] for cid in earning}, text_edges, structural, text_points


def budget_ranked_chunk_ids(
    all_text_points: dict[str, dict],
    text_edges: list[tuple[str, str, int]],
    structural_pairs: list[tuple[str, str]],
    budget: int,
) -> list[str]:
    """Slice 6b budget selection: graph-native, no wordlist, no cliffs.

    Chunks are ranked by their slice-6a evidence-graph degree (structural
    figure↔text edges + textually_similar edges) — the most load-bearing
    evidence first — with the deterministic chunk-id tie-break. The budget is
    explicit operator consent to vision-tower cost; degree is one continuous
    signal, so trimming to the top N never introduces a threshold cliff.
    """
    if budget <= 0 or not all_text_points:
        return []
    degree: dict[str, int] = defaultdict(int)
    for a, b, _r in text_edges:
        degree[a] += 1
        degree[b] += 1
    for _pid, cid in structural_pairs:
        degree[cid] += 1
    ranked = sorted(all_text_points, key=lambda cid: (-degree.get(cid, 0), cid))
    return ranked[:budget]


async def _cross_modal_text_vision_edges(
    *,
    client,
    used_collection: str,
    all_text_points: dict[str, dict],
    text_edges: list[tuple[str, str, int]],
    structural_pairs: list[tuple[str, str]],
    figure_names_by_pid: dict[str, str],
    qdrant_to_payload: dict[str, str],
    vision_model,
    budget: int,
    tv_k: int,
    knn_filter,
    progress,
) -> tuple[list[tuple[str, str, int]], dict[str, str]]:
    """Slice 6b: budgeted semantic text–vision edges, alignment mechanics.

    Reuses the slice-3 pure core with budgeted CHUNKS in place of entities:
    each selected chunk's text is re-encoded through the vision tower
    (``encode_visual_query``, bounded concurrency), queried against the KB's
    ``vision_dense`` multivector kNN (the cheap pooled representation — full
    late MaxSim timed out at corpus scale), figure→chunk ranks derived by
    RANK-OF-RANK inversion, and only MUTUAL pairs survive. Fail-closed:
    kNN failures raise before any write. Returns
    ``((chunk_id, figure_pid, worst_rank) triples, {chunk_id: reason} skipped)``.

    Encode failures are the ONE exception to abort-on-error, because they are
    per-input and bounded — measured, not assumed. The rail drives the encoder
    32-wide, so the obvious worry is that one oversized chunk's OOM takes its
    in-flight siblings down with it and the drop set balloons. It does not:
    firing 8 concurrent requests with one 17,145-char chunk among seven ~2k ones
    returned 500 for the oversized chunk and 200 for all seven siblings (zero
    collateral, 2026-07-31), which matches both the original incident (exactly
    one 500 in the runtime log) and the runtime's design — `/pooling` runs a
    synchronous encode inside an `async def` with a batch size of 1, so requests
    serialise on the event loop rather than sharing a forward pass.

    They are bounded because: the encoder's memory scales with a chunk's token
    count, and this GPU is shared with a vLLM server holding a static 50%
    reservation, so the longest chunks in a corpus can exceed the headroom that
    remains. Measured on the TCM KB: 10,000 chars encode fine, 17,145 chars OOM,
    and 6 of 39,674 chunks (0.015%) are over 10,000. Aborting the whole build for
    those six threw away five hours of work five times over. So a failed chunk is
    dropped and NAMED, never silently, and the run still aborts once the failed
    fraction passes the tolerance in ``_abort_if_encoder_is_dead`` — a broken
    encoder fails everything
    and therefore still fails the build, which is what fail-closed is protecting.

    A drop is not purely subtractive, and the record must not imply that it is:
    each figure's back-list is truncated to its top ``tv_k`` rankers, so removing
    one chunk can PROMOTE another into that window and create a mutual edge a
    clean build would not have had (codex review 2026-07-31). The dropped ids are
    therefore the provenance for the whole 6b edge set, not just for the edges
    that are missing.
    """
    import asyncio

    from qdrant_client import models as qmodels

    from common.misc_utils import thread_pool_exec
    from rag.visual_graph_align import mutual_bipartite_edges

    selected = budget_ranked_chunk_ids(all_text_points, text_edges, structural_pairs, budget)
    if not selected:
        return [], {}

    chunk_to_figures: dict[str, list[str]] = {}
    skipped: dict[str, str] = {}
    batch = 32
    for start in range(0, len(selected), batch):
        batch_ids = selected[start : start + batch]
        # Full chunk text goes to the encoder — its own tokenizer limit is
        # the model's documented behavior, not a hidden cap of ours (codex
        # review 2026-07-19: a silent char cut would create/omit edges by
        # content position). Truncating to fit the GPU would be that same cut
        # by another name, so an unencodable chunk is dropped whole instead.
        vector_results = await asyncio.gather(
            *(
                thread_pool_exec(
                    vision_model.encode_visual_query,
                    str(all_text_points[cid].get("content_with_weight") or ""),
                )
                for cid in batch_ids
            ),
            return_exceptions=True,
        )
        chunk_ids: list[str] = []
        vectors = []
        for cid, result in zip(batch_ids, vector_results):
            if isinstance(result, BaseException) and not isinstance(result, Exception):
                # Structural, not a list of names: everything outside Exception is
                # control flow (cancellation, GeneratorExit, interpreter exit), and
                # none of it says anything about the chunk. An enumeration missed
                # GeneratorExit (codex review 2026-07-31).
                raise result
            if isinstance(result, BaseException):
                skipped[cid] = f"{type(result).__name__}: {result}"
                logging.warning("visual_graph 6b: chunk %s could not be encoded, dropping it: %s", cid, result)
                continue
            chunk_ids.append(cid)
            vectors.append(result[0])
        # Before the whole-batch-failure shortcut below, not after it: a dead
        # encoder fails every chunk, so that shortcut is exactly the path it
        # takes, and a guard placed past it would never run for the case it
        # exists to catch.
        _abort_if_encoder_is_dead(skipped, selected)
        if not vectors:
            progress(
                0.782 + 0.006 * min(1.0, (start + len(batch_ids)) / len(selected)),
                f"cross-modal queries {start + len(batch_ids)}/{len(selected)}",
            )
            continue
        requests = [
            qmodels.QueryRequest(
                query=vec.tolist() if hasattr(vec, "tolist") else vec,
                using=VISION_DENSE_VECTOR_NAME,
                filter=knn_filter,
                limit=tv_k * 2,
                with_payload=False,
            )
            for vec in vectors
        ]
        # Full chunk text means a query whose size tracks its token count, so the
        # REQUEST is split by payload rather than by a fixed count — one 40 MB
        # request is what broke a completed build.
        for lo, hi in payload_bounded_slices(vectors):
            sub_requests = requests[lo:hi]
            responses = client.query_batch_points(collection_name=used_collection, requests=sub_requests, timeout=120)
            if len(responses) != len(sub_requests):
                # zip would silently drop the unmatched chunks — a partially
                # degraded edge set written as success is exactly what the
                # fail-closed contract forbids (codex review 2026-07-19).
                raise RuntimeError(
                    f"visual_graph 6b: kNN batch returned {len(responses)}/{len(sub_requests)} responses — aborting before write"
                )
            for cid, response in zip(chunk_ids[lo:hi], responses):
                ranked: list[str] = []
                for hit in getattr(response, "points", None) or []:
                    pid = qdrant_to_payload.get(str(getattr(hit, "id", "")))
                    if pid is None or pid in ranked:
                        continue
                    ranked.append(pid)
                    if len(ranked) >= tv_k:
                        break
                chunk_to_figures[cid] = ranked
        progress(
            0.782 + 0.006 * min(1.0, (start + len(batch_ids)) / len(selected)),
            f"cross-modal queries {start + len(batch_ids)}/{len(selected)}",
        )

    # No guard here: `selected` is non-empty, so the loop always ran and the
    # in-batch check above already saw the final `skipped`. Total failure needs
    # no separate guard either — the tolerance is capped at half the budget, so
    # "everything failed" exceeds it at every budget size.

    # Invert by RANK-OF-RANK, never by score (same rule as entity alignment:
    # scores from different queries are not comparable on this space).
    per_figure: dict[str, list[tuple[int, str]]] = defaultdict(list)
    for cid, figs in chunk_to_figures.items():
        for rank, pid in enumerate(figs, start=1):
            per_figure[pid].append((rank, cid))
    figure_to_chunks = {
        pid: [cid for _rank, cid in sorted(entries)[:tv_k]]
        for pid, entries in per_figure.items()
    }
    edges = mutual_bipartite_edges(chunk_to_figures, figure_to_chunks)
    return [(cid, pid, r) for cid, pid, r in edges if pid in figure_names_by_pid], skipped


def cluster_node_name(kb_id: str, level: int, community_id: str) -> str:
    return f"figcluster:{kb_id}:{level}:{community_id}"


def visual_clusters(
    figure_ids: list[str],
    similar: list[tuple[str, str, int]],
    *,
    knn_k: int,
    max_cluster_size: int,
) -> dict[int, dict[str, list[str]]]:
    """Hierarchical visual communities (slice 5, RAPTOR-shaped, no VLM).

    Communities form over the MUTUAL visually_similar graph only — adjacency
    edges would cluster by document, while the point of visual clusters is
    the cross-document theme (every printing of the same chart, all
    point-map variants). Primary clusterer: graphrag's leiden (hierarchical,
    weight-aware — weights are rank-derived, never similarity scores). Its
    import chain (graspologic→umap) proved TRANSIENTLY flaky once, so a
    dependency-free fallback remains: level 0 = connected components,
    level 1 = components split at their WEAKEST mutual edges until
    ≤ max_cluster_size. Singleton communities are dropped (a cluster of one
    says nothing); returns {level: {community_id: [figure point ids]}}.
    """
    import networkx as nx

    graph = nx.Graph()
    for pid in figure_ids:
        graph.add_node(pid, rank=1, weight=1)
    for id_a, id_b, worst_rank in similar:
        graph.add_edge(id_a, id_b, weight=max(1, knn_k + 1 - worst_rank))
    if graph.number_of_edges() == 0:
        return {}

    try:
        from rag.graphrag.general import leiden

        results = leiden.run(graph, {"max_cluster_size": max_cluster_size, "use_lcc": False})
        out: dict[int, dict[str, list[str]]] = {}
        for level, communities in (results or {}).items():
            kept = {
                str(community_id): sorted(info.get("nodes") or [])
                for community_id, info in communities.items()
                if len(info.get("nodes") or []) >= 2
            }
            if kept:
                out[int(level)] = kept
        if out:
            return out
    except Exception:
        logging.warning("visual_graph: leiden unavailable — falling back to component clustering", exc_info=True)

    components = [sorted(c) for c in nx.connected_components(graph) if len(c) >= 2]
    if not components:
        return {}
    out: dict[int, dict[str, list[str]]] = {0: {str(i): comp for i, comp in enumerate(sorted(components))}}

    def _split(nodes: list[str]) -> list[list[str]]:
        sub = graph.subgraph(nodes).copy()
        while True:
            parts = [sorted(c) for c in nx.connected_components(sub)]
            oversized = [p for p in parts if len(p) > max_cluster_size]
            if not oversized:
                return [p for p in parts if len(p) >= 2]
            for part in oversized:
                part_edges = sorted(sub.subgraph(part).edges(data="weight"), key=lambda e: ((e[2] or 0), str(e[0]), str(e[1])))
                if not part_edges:
                    return [p for p in parts if len(p) >= 2]
                weakest = part_edges[0]
                sub.remove_edge(weakest[0], weakest[1])

    level1: dict[str, list[str]] = {}
    needs_level1 = False
    for i, comp in enumerate(sorted(components)):
        if len(comp) <= max_cluster_size:
            continue
        needs_level1 = True
        for j, part in enumerate(_split(comp)):
            level1[f"{i}.{j}"] = part
    if needs_level1 and level1:
        out[1] = level1
    return out


def _cluster_description(members: list[dict]) -> str:
    """Structural aggregate — document/page spread, never extracted text."""
    by_doc: dict[str, list[int]] = defaultdict(list)
    layouts: dict[str, int] = defaultdict(int)
    for fig in members:
        by_doc[str(fig.get("docnm_kwd") or fig.get("doc_id") or "?")].append(_first_page(fig))
        layouts[str(fig.get("doc_type_kwd") or "region")] += 1
    doc_bits = ", ".join(f"{doc} (pages {min(pages)}-{max(pages)})" for doc, pages in sorted(by_doc.items())[:8])
    layout_bits = ", ".join(f"{count}x {layout}" for layout, count in sorted(layouts.items(), key=lambda kv: -kv[1]))
    return f"visual cluster of {len(members)} figures across {len(by_doc)} document(s): {doc_bits}; layouts: {layout_bits}"


def _alignment_drop_diagnostics(
    unusable_identity: dict[str, str],
    unencodable_entities: dict[str, str],
) -> dict[str, str]:
    """Keep store-row identities and entity names in disjoint namespaces."""
    return {
        **{f"store:{key}": reason for key, reason in unusable_identity.items()},
        **{f"entity:{key}": reason for key, reason in unencodable_entities.items()},
    }


async def _align_entities_to_figures(
    *,
    client,
    used_collection: str,
    tenant_id: str,
    kb_id: str,
    figure_names_by_pid: dict[str, str],
    qdrant_to_payload: dict[str, str],
    vision_model,
    align_k: int,
    knn_filter,
    progress,
    tolerate_dropped_entities: bool,
) -> tuple[list[tuple[str, str, int]], int, dict[str, str], dict[str, str]]:
    """Slice 3: shared-space entity↔figure alignment (NO VLM, rank-native).

    One batched set of entity→figure MaxSim queries in the shared jina-v4
    space; figure→entity ranks are derived by INVERTING those results (a
    score orders hits within its own query — that ordering IS the rank; no
    cross-query score comparison ever happens). Edges require mutual top-k
    membership, the same rule as every other visual-graph edge.

    Returns ``(edges, considered_entities, unencodable, unreadable_metadata)``.
    The count is not decoration: an empty edge list means "no mutual pair survived" to the build,
    which simply skips the rail, but means "delete the whole rail" to a REFRESH.
    Only the entity count separates that from "the text knowledge graph is not
    built yet", and a refresh must refuse in the second case rather than wipe a
    rail because graphrag had not run (codex review 2026-08-03).

    ``unreadable_metadata`` names every entity that will be matched on its bare
    NAME because its metadata could not supply a description. That is a
    DEGRADATION rather than a drop — the entity still participates and still
    produces edges — so BOTH callers proceed and report it.
    ``tolerate_dropped_entities`` deliberately does not gate it: that flag is
    about entities which produce NO edges, and a degraded entity produces a full
    set of weaker ones.

    A DROP has two causes, and the flag is named for the category rather than
    for either one: an entity that could not be ENCODED, and one whose
    ``entity_kwd`` is unusable as a graph identity. An earlier name
    (``tolerate_unencodable``) covered only the first and would have let a caller
    opt into the second without reading about it.

    ``tolerate_dropped_entities`` is REQUIRED because the right answer differs by
    caller, and the difference is cost, not taste. A BUILD that aborts over one
    outsized entity throws away hours of completed work, so it drops, names and
    keeps going until the failures stop looking like outliers. A REFRESH is
    cheap to re-run and its drops are DESTRUCTIVE: the dropped entity's existing
    ``depicted_in`` rows are deleted and never replaced, and because each
    figure's back-list is truncated to its top ``align_k`` rankers, the drop also
    promotes other entities into that window — so it does not merely omit edges,
    it fabricates different ones. Accuracy outranks convenience there, so the
    refresh fails closed and the operator re-runs.
    """
    import asyncio

    from common import settings
    from common.misc_utils import thread_pool_exec
    from rag.nlp import search
    from rag.visual_graph_align import mutual_bipartite_edges

    # Entities are read via paginated scroll — a fixed search size silently
    # excluded entity 10,001+ (no-hard-caps; codex review 2026-07-18).
    entity_texts: dict[str, str] = {}
    unreadable_metadata: dict[str, str] = {}
    # Kept apart from encode failures on purpose: `_abort_if_encoder_is_dead`
    # reasons about the ENCODER, and a corpus full of corrupt identities says
    # nothing about it. They are merged only in the returned drop list.
    unusable_identity: dict[str, str] = {}
    text_index = search.index_name(tenant_id)
    from qdrant_client import models as qmodels

    entity_filter = qmodels.Filter(
        must=[
            qmodels.FieldCondition(key="knowledge_graph_kwd", match=qmodels.MatchValue(value="entity")),
            qmodels.FieldCondition(key="kb_id", match=qmodels.MatchAny(any=[str(kb_id)])),
            # Align FOREIGN knowledge-graph entities only. Every node this module
            # writes carries the ownership marker, and the slice-6a `txt:` chunk
            # nodes are entity rows too — without this they were aligned as if
            # they were extracted concepts, producing `depicted_in: txt:… → fig:…`
            # rows that also inflated figure degree and therefore `rank_flt`. The
            # name-prefix checks below stay as a second line of defense, but the
            # marker is the ownership signal (invariant #71) and it cannot be
            # outgrown by a new node-name prefix (codex review 2026-08-03).
            qmodels.IsEmptyCondition(is_empty=qmodels.PayloadField(key=VISUAL_GRAPH_MARKER_FIELD)),
            # Invariant 229: structure-compile entity rows are kg `entity` rows too, but no extracted concept and
            # carry no `entity_kwd`; they belong to the structure API. Without this a refresh failed closed on them.
            qmodels.IsEmptyCondition(is_empty=qmodels.PayloadField(key="compile_kwd")),
        ]
    )
    offset = None
    while True:
        # `id` is projected because a rejected row has NO usable name to key its
        # diagnostic on. Without it every reject collapsed onto one placeholder
        # key and N corrupt rows reported as 1, identifying none of them — a
        # lossy counter inside the machinery built to stop losses (codex review
        # 2026-08-04, round 4).
        kwargs = {"collection_name": text_index, "scroll_filter": entity_filter, "limit": 512, "with_payload": ["id", "entity_kwd", "content_with_weight"], "with_vectors": False}
        if offset is not None:
            kwargs["offset"] = offset
        batch_points, offset = settings.docStoreConn.client.scroll(**kwargs)
        for point in batch_points:
            row = dict(getattr(point, "payload", None) or {})
            raw_name = row.get("entity_kwd")
            # An entity's NAME is its graph identity, so a degenerate one is a
            # DROP, not a degradation: it produces no edges at all. Both failure
            # modes were silent before (codex review 2026-08-04, round 3). A
            # falsy name was `continue`d with no counter — and on a refresh that
            # entity's existing shared-space rows are still classified as
            # replaceable from the STORE, so they were deleted with nothing to
            # replace them: precisely the drop this operation refuses over,
            # executed silently. A truthy NON-string was worse: `str()` FABRICATES
            # an identity (`["A"]` becomes `"['A']"`, `42` becomes `"42"`), which
            # is then written into `from_entity_kwd` and counted by
            # `degree_from_relations` into `rank_flt` — the same defect class as
            # the `txt:` leak that 5d exists to prevent, and the in-lock guard
            # validates only the `to` side of an edge.
            if not isinstance(raw_name, str) or not raw_name.strip():
                # Falls back to the STORE's point id when the payload has no
                # readable one, so two corrupt rows can never collapse onto a
                # single diagnostic key.
                # STORE point id FIRST: it is the only identifier the store
                # guarantees unique. Preferring the app-level payload `id` mixes
                # two namespaces, so a row whose payload id is "42" and a row
                # whose point id is 42 would collapse onto one key.
                #
                # Tested with `is not None`, NOT with `or`: a Qdrant point id may
                # be an unsigned integer and 0 is legal, so `or` would treat a
                # perfectly good store id as absent and fall through to the
                # payload — reintroducing exactly the collapse this ordering
                # exists to prevent. Same falsy-vs-absent trap this module
                # already guards at the rank_flt write (codex review 2026-08-04,
                # round 6).
                store_id = getattr(point, "id", None)
                payload_id = row.get("id")
                if store_id is not None:
                    reject_key = str(store_id)
                elif payload_id is not None:
                    reject_key = str(payload_id)
                else:
                    reject_key = f"<row {len(unusable_identity)}>"
                unusable_identity[reject_key] = f"entity_kwd is {raw_name!r}"
                logging.warning(
                    "visual_graph alignment: entity row %s has an unusable entity_kwd (%r) — it cannot be aligned",
                    reject_key, raw_name,
                )
                if not tolerate_dropped_entities:
                    # Known during the SCROLL, before a single vector is
                    # computed. Refusing here rather than at the call site saves
                    # the operator the whole alignment for a decision that was
                    # already made — the same reasoning the encode path states.
                    raise RuntimeError(
                        f"visual_graph alignment: entity row {reject_key} has an unusable entity_kwd "
                        f"({raw_name!r}), so it can produce no edges at all — aborting rather than refreshing a "
                        "rail that drops it. Its existing rows would be deleted with nothing to replace them."
                    )
                continue
            # NOT stripped: the stored rows were keyed on the exact name, so
            # normalising it here would derive a different row id and orphan them.
            name = raw_name
            if name.startswith(("fig:", "figcluster:", "txt:")):
                continue
            # ONE decision point for "this entity will be matched on its bare
            # name". Four different routes reach that state and every one of them
            # produces the same degraded query — `"TAIYANG"` instead of
            # `"TAIYANG: <merged description>"` retrieves different figures — so
            # recording only the exception route left three silent (codex review
            # 2026-08-04, round 2). A missing or empty `content_with_weight`, and
            # a parsed object without a `description`, are corruption rather than
            # normal states: graphrag's own writer indexes `meta["description"]`
            # unconditionally (`rag/graphrag/utils.py:426`), so it cannot emit an
            # entity row lacking one.
            raw = row.get("content_with_weight")
            description = ""
            degraded = ""
            if raw is None:
                degraded = "content_with_weight is absent"
            elif not isinstance(raw, (str, bytes)):
                degraded = f"content_with_weight is a {type(raw).__name__}, not JSON text"
            elif not raw.strip():
                degraded = "content_with_weight is empty"
            else:
                try:
                    parsed = json.loads(raw)
                except Exception as exc:
                    degraded = f"content_with_weight will not parse: {type(exc).__name__}: {exc}"
                else:
                    if not isinstance(parsed, dict):
                        degraded = f"content_with_weight is a {type(parsed).__name__}, not an object"
                    else:
                        candidate = parsed.get("description")
                        if candidate is None:
                            degraded = "content_with_weight carries no description"
                        elif not isinstance(candidate, str):
                            # `str()` here would embed a Python repr — "E: ['a']" —
                            # which is neither the description nor a bare-name match.
                            degraded = f"description is a {type(candidate).__name__}, not a string"
                        elif not candidate.strip():
                            # Whitespace-only is a bare-name match wearing a suit:
                            # "E:    " carries no more signal than "E".
                            degraded = "description is blank"
                        else:
                            description = candidate
            if degraded:
                # Named and counted, never swallowed — but NOT fatal, on either
                # caller.
                #
                # The reason is NOT "a degraded entity loses nothing". It does
                # lose something, and more than a drop does: it is removed from
                # its old figures' back-lists (promoting whoever ranked next) AND
                # inserted into different ones (demoting whoever sat at
                # `align_k`), so its blast radius is removal PLUS insertion,
                # where a drop's is removal only. Two other distinctions carry
                # the policy instead (codex review 2026-08-04, round 3):
                #
                # 1. COMPLETENESS. A drop leaves no row for the pair, so the loss
                #    is invisible in the rail and indistinguishable from "matched
                #    nothing". A degradation leaves a COMPLETE rail with one
                #    named weak input — reportable, and therefore not silent.
                # 2. SYSTEMIC EVIDENCE. An encode failure is evidence about the
                #    ENCODER, i.e. about every other entity in the same run,
                #    which is exactly why `_abort_if_encoder_is_dead` escalates.
                #    A metadata defect is confined to the rows that are corrupt
                #    and cannot grow during the run.
                #
                # Refusing would also defer rather than prevent the loss: the
                # escape it forces — a full build — reads the same corrupt row
                # and writes the identical bare-name edges.
                unreadable_metadata[name] = degraded
                logging.warning(
                    "visual_graph alignment: entity %s will be matched on its bare name — %s", name, degraded
                )
            # The WHOLE description goes to the encoder. This was capped at 512
            # CHARACTERS, which is ~128 tokens against this encoder's own
            # `encode_text(max_length=32768)` default (jina-embeddings-v4:
            # max_position_embeddings 128000, tokenizer model_max_length 131072)
            # — roughly 0.4% of the budget it will happily accept. GraphRAG
            # MERGES an entity's description across every chunk it appears in,
            # so the cap bit hardest on exactly the richest entities and then
            # matched them to figures on a prefix, silently changing which
            # figures they aligned to. Slice 6a removed the same `[:512]`/`[:120]`
            # cuts for the same reason (codex review 2026-07-18, commit
            # 9eec82e2b) and 6b states the rule: the encoder's own tokenizer
            # limit is the model's documented behavior, never a hidden cap of
            # ours, and an input that will not encode is dropped WHOLE and named
            # rather than quietly shortened.
            entity_texts[name] = f"{name}: {description}" if description else name
        if not batch_points or offset is None:
            break
    if not entity_texts:
        # Distinguish an EMPTY knowledge graph from one whose entities all have
        # unusable identities: "run graphrag first" is false advice for the
        # second, and the refresh's own empty-KG refusal reads this message.
        if unusable_identity:
            progress(
                0.75,
                f"alignment: none of the {len(unusable_identity)} entity row(s) has a usable entity_kwd — "
                "the knowledge graph is present but its identities are corrupt",
            )
        else:
            progress(0.75, "alignment: no text entities in the KG yet (run graphrag first) — skipping depicted_in")
        return [], 0, _alignment_drop_diagnostics(unusable_identity, {}), unreadable_metadata

    entity_names = sorted(entity_texts)
    entity_to_figures: dict[str, list[str]] = {}
    skipped: dict[str, str] = {}
    batch = 32
    for start in range(0, len(entity_names), batch):
        chunk_names = entity_names[start : start + batch]
        # Bounded-concurrency encoding: strictly serial awaits made the model
        # the task's dominant cost at entity counts in the thousands.
        #
        # Failures are per-ENTITY, exactly as 6b treats them per-chunk: encoder
        # memory scales with token count on a shared GPU, and now that the whole
        # merged description is sent, a single outsized entity would otherwise
        # kill an hours-long run outright (this gather had no
        # `return_exceptions`). A drop is named, and the run still aborts once
        # the failed fraction stops looking like outliers.
        vector_results = await asyncio.gather(
            *(thread_pool_exec(vision_model.encode_visual_query, entity_texts[name]) for name in chunk_names),
            return_exceptions=True,
        )
        encodable_names: list[str] = []
        vectors = []
        for name, result in zip(chunk_names, vector_results):
            if isinstance(result, BaseException) and not isinstance(result, Exception):
                # Everything outside Exception is control flow (cancellation,
                # GeneratorExit, interpreter exit) and says nothing about the
                # entity — structural, not an enumeration of names.
                raise result
            if isinstance(result, BaseException):
                if not tolerate_dropped_entities:
                    # Fail FAST, not after burning the rest of the encode budget:
                    # the caller is going to refuse this run anyway.
                    raise RuntimeError(
                        f"visual_graph alignment: entity {name!r} could not be encoded — aborting rather than "
                        "producing a rail that omits it. Dropping it here would DELETE its existing depicted_in "
                        "rows without replacing them and promote other entities into the figures' top-k, so the "
                        f"result would differ from a clean run in both directions. Underlying error: "
                        f"{type(result).__name__}: {result}"
                    ) from result
                skipped[name] = f"{type(result).__name__}: {result}"
                logging.warning("visual_graph alignment: entity %s could not be encoded, dropping it: %s", name, result)
                continue
            encodable_names.append(name)
            vectors.append(result[0])
        # Before the empty-batch shortcut, not after: a dead encoder fails every
        # entity, so that shortcut is exactly the path it takes.
        _abort_if_encoder_is_dead(skipped, entity_names, stage="alignment")
        if not vectors:
            progress(0.72 + 0.06 * min(1.0, (start + len(chunk_names)) / len(entity_names)), f"alignment queries {start + len(chunk_names)}/{len(entity_names)}")
            continue
        requests = [
            qmodels.QueryRequest(
                query=vec.tolist() if hasattr(vec, "tolist") else vec,
                # NOMINATE on the pooled dense vector, like every other kNN in
                # this file. Full late MaxSim is the known corpus-scale cost
                # (invariant #51 item 8, and the same lesson again in 6b); this
                # rail was the last one still paying it and it blew the Qdrant
                # read timeout on a 38,858-figure KB — after slice 6a had
                # already done its work. Edge QUALITY is unaffected: dense only
                # nominates candidates, and mutual rank matching is what
                # qualifies a `depicted_in` edge.
                using=VISION_DENSE_VECTOR_NAME,
                filter=knn_filter,
                limit=align_k * 2,
                with_payload=False,
            )
            for vec in vectors
        ]
        # Explicit timeout like every other batched query in this file. The
        # client's configured default is 10s, and this was the one call that
        # inherited it: measured on the 60k-point TCM collection, a batch of 32
        # costs 0.26s on the pooled dense vector but 6.0s on the late one — close
        # enough to 10s that a busy Qdrant tipped it over, which is how two full
        # builds died 30s after the structural-edge stage with "timed out".
        # Entity strings are short, so these batches rarely split — but the same
        # payload bound applies, because a description-rich entity set is the
        # same failure mode as 6b's full chunk text.
        for lo, hi in payload_bounded_slices(vectors):
            sub_requests = requests[lo:hi]
            responses = client.query_batch_points(collection_name=used_collection, requests=sub_requests, timeout=120)
            if len(responses) != len(sub_requests):
                raise RuntimeError(
                    f"visual_graph alignment: kNN batch returned {len(responses)}/{len(sub_requests)} responses — aborting before write"
                )
            for name, response in zip(encodable_names[lo:hi], responses):
                ranked: list[str] = []
                for hit in getattr(response, "points", None) or []:
                    pid = qdrant_to_payload.get(str(getattr(hit, "id", "")))
                    if pid is None or pid in ranked:
                        continue
                    ranked.append(pid)
                    if len(ranked) >= align_k:
                        break
                entity_to_figures[name] = ranked
        progress(0.72 + 0.06 * min(1.0, (start + len(chunk_names)) / len(entity_names)), f"alignment queries {start + len(chunk_names)}/{len(entity_names)}")

    # Invert by RANK-OF-RANK, never by score: for each figure, order the
    # entities that retrieved it by THEIR OWN rank of this figure (then name
    # for determinism). Scores from different entity queries are not
    # comparable on this space — an earlier score-sorted version was a
    # cross-query comparison in disguise (codex review 2026-07-18).
    per_figure: dict[str, list[tuple[int, str]]] = defaultdict(list)
    for entity, figs in entity_to_figures.items():
        for rank, pid in enumerate(figs, start=1):
            per_figure[pid].append((rank, entity))
    figure_to_entities = {
        pid: [entity for _rank, entity in sorted(entries)[:align_k]]
        for pid, entries in per_figure.items()
    }
    edges = mutual_bipartite_edges(entity_to_figures, figure_to_entities)
    # Keep only edges to figures we actually graphed this run.
    #
    # A drop is not purely subtractive, and the record must not imply that it is:
    # each figure's back-list is truncated to its top `align_k` rankers, so
    # removing one entity can PROMOTE another into that window and create a
    # mutual edge a clean run would not have had. The dropped names are therefore
    # provenance for the WHOLE rail, not only for the edges that are missing.
    # Both kinds of DROP travel together: an entity that could not be encoded and
    # one whose identity was unusable each produce no edges at all, and both must
    # make a refresh refuse. They stayed apart above only so that a corpus full of
    # corrupt identities cannot masquerade as a dead encoder.
    return (
        [(e, f, r) for e, f, r in edges if f in figure_names_by_pid],
        len(entity_names),
        _alignment_drop_diagnostics(unusable_identity, skipped),
        unreadable_metadata,
    )


def _row_id(kb_id: str, identity: str) -> str:
    import xxhash

    return xxhash.xxh64(f"visual_graph:{kb_id}:{identity}".encode("utf-8")).hexdigest()


def _depicted_in_row(
    kb_id: str,
    entity_name: str,
    fig_name: str,
    fig: dict,
    worst_rank: int,
    source: str,
    align_k: int,
) -> tuple[dict, str]:
    """One ``depicted_in`` row plus the text that must be embedded for it.

    Shared by the full build and the rail-scoped refresh, for the same reason
    `_load_vision_points` is shared: a refreshed rail that differed from a
    rebuilt one — by a weight, a keyword, an embed text — would be invisible
    until KGSearch ranked the two differently.

    The row id is derived from the PAIR alone, deliberately (upsert semantics),
    which is also why a caller replacing one provenance must exclude pairs owned
    by another: a same-pair row overwrites rather than coexists.
    """
    from rag.nlp import rag_tokenizer

    # Grounding anchors are the strongest tier regardless of align_k.
    weight = max(2, align_k + 1) if source == ALIGN_SOURCE_GROUNDING else max(1, align_k + 1 - worst_rank)
    meta = _edge_meta(
        DEPICTED_IN_REL,
        {"mutual_rank": worst_rank, "weight": weight, "source": source},
        [str(fig.get("doc_id") or "")],
    )
    row = {
        "id": _row_id(kb_id, f"{DEPICTED_IN_REL}:{entity_name}->{fig_name}"),
        "from_entity_kwd": entity_name,
        "to_entity_kwd": fig_name,
        "knowledge_graph_kwd": "relation",
        VISUAL_GRAPH_MARKER_FIELD: VISUAL_GRAPH_MARKER,
        "content_with_weight": json.dumps(meta, ensure_ascii=False),
        "content_ltks": rag_tokenizer.tokenize(meta["description"]),
        "important_kwd": meta["keywords"],
        "source_id": meta["source_id"],
        "weight_int": int(meta["weight"]),
        "kb_id": kb_id,
        "available_int": 0,
    }
    row["content_sm_ltks"] = rag_tokenizer.fine_grained_tokenize(row["content_ltks"])
    return row, f"{DEPICTED_IN_REL}: {entity_name} | {_node_meta(fig)['description']}"


async def _build_rows(
    kb_id: str,
    embedding_model,
    by_id: dict[str, dict],
    names: dict[str, str],
    adj: list[tuple[str, str, int]],
    similar: list[tuple[str, str, int]],
    *,
    radius: int,
    knn_k: int,
    depicted: list[tuple[str, str, int, str]] | None = None,
    align_k: int = 0,
    clusters: dict[int, dict[str, list[str]]] | None = None,
    text_nodes: dict[str, dict] | None = None,
    text_edges: list[tuple[str, str, int]] | None = None,
    structural_pairs: list[tuple[str, str]] | None = None,
    text_k: int = 0,
    cross_edges: list[tuple[str, str, int]] | None = None,
    tv_k: int = 0,
) -> list[dict]:
    """Graphrag-shaped entity/relation rows with three deliberate deviations:

    - DETERMINISTIC ids (upsert semantics — duplicates impossible on rerun);
    - an ownership marker so cleanup can never touch foreign graph rows;
    - the embedded text is the node's DESCRIPTION (or the edge's endpoint
      summary), batched — embedding one synthetic "fig:..." id per call was
      both meaningless for KGSearch ranking and the build's bottleneck.
    """
    from rag.nlp import rag_tokenizer

    rows: list[dict] = []
    texts: list[str] = []

    # KGSearch ranks entities by sim * rank_flt (pagerank analogue) — a zero
    # would make every figure permanently invisible there. Degree centrality,
    # normalized to (0, 1], is the continuous structural equivalent: a figure
    # connected to many crops/entities is corpus-central the same way a
    # high-pagerank entity is.
    degree: dict[str, int] = defaultdict(int)
    for id_a, id_b, _x in adj:
        degree[id_a] += 1
        degree[id_b] += 1
    for id_a, id_b, _x in similar:
        degree[id_a] += 1
        degree[id_b] += 1
    for _entity, pid, _x, _src in depicted or []:
        degree[pid] += 1
    for a, b, _x in text_edges or []:
        degree[a] += 1
        degree[b] += 1
    for pid, cid in structural_pairs or []:
        degree[pid] += 1
        degree[cid] += 1
    for cid, pid, _x in cross_edges or []:
        degree[cid] += 1
        degree[pid] += 1
    max_degree = max(degree.values(), default=1)

    for pid, fig in sorted(by_id.items()):
        name = names[pid]
        meta = _node_meta(fig)
        description = meta["description"]
        row = {
            "id": _row_id(kb_id, name),
            "important_kwd": [name],
            "title_tks": rag_tokenizer.tokenize(name),
            "entity_kwd": name,
            "knowledge_graph_kwd": "entity",
            "entity_type_kwd": FIGURE_ENTITY_TYPE,
            VISUAL_GRAPH_MARKER_FIELD: VISUAL_GRAPH_MARKER,
            "content_with_weight": json.dumps(meta, ensure_ascii=False),
            "content_ltks": rag_tokenizer.tokenize(description),
            "source_id": meta["source_id"],
            "rank_flt": max(1, degree.get(pid, 0)) / max_degree,
            "n_hop_with_weight": json.dumps([], ensure_ascii=False),
            "kb_id": kb_id,
            "available_int": 0,
        }
        row["content_sm_ltks"] = rag_tokenizer.fine_grained_tokenize(row["content_ltks"])
        rows.append(row)
        texts.append(description)

    def _edge_row(id_a: str, id_b: str, rel_type: str, detail: dict, source_ids: list[str]) -> tuple[dict, str]:
        meta = _edge_meta(rel_type, detail, source_ids)
        name_a, name_b = names[id_a], names[id_b]
        row = {
            "id": _row_id(kb_id, f"{rel_type}:{name_a}->{name_b}"),
            "from_entity_kwd": name_a,
            "to_entity_kwd": name_b,
            "knowledge_graph_kwd": "relation",
            VISUAL_GRAPH_MARKER_FIELD: VISUAL_GRAPH_MARKER,
            "content_with_weight": json.dumps(meta, ensure_ascii=False),
            "content_ltks": rag_tokenizer.tokenize(meta["description"]),
            "important_kwd": meta["keywords"],
            "source_id": meta["source_id"],
            "weight_int": int(meta["weight"]),
            "kb_id": kb_id,
            "available_int": 0,
        }
        row["content_sm_ltks"] = rag_tokenizer.fine_grained_tokenize(row["content_ltks"])
        # Embed the human meaning of the edge, not its serialized ids.
        desc_a = _node_meta(by_id[id_a])["description"]
        desc_b = _node_meta(by_id[id_b])["description"]
        return row, f"{rel_type}: {desc_a} | {desc_b}"

    for id_a, id_b, delta in adj:
        row, text = _edge_row(id_a, id_b, ADJACENT_REL, {"page_delta": delta, "weight": max(1, radius + 1 - delta)}, [str(by_id[id_a].get("doc_id") or "")])
        rows.append(row)
        texts.append(text)
    for id_a, id_b, worst_rank in similar:
        weight = max(1, knn_k + 1 - worst_rank)
        source_ids = sorted({str(by_id[id_a].get("doc_id") or ""), str(by_id[id_b].get("doc_id") or "")})
        row, text = _edge_row(id_a, id_b, VISUALLY_SIMILAR_REL, {"mutual_rank": worst_rank, "weight": weight}, source_ids)
        rows.append(row)
        texts.append(text)

    # depicted_in: ENTITY -> figure. The from-side is an existing KG entity
    # name (not one of ours), so the edge row is built directly.
    for entity_name, pid, worst_rank, source in depicted or []:
        row, text = _depicted_in_row(kb_id, entity_name, names[pid], by_id[pid], worst_rank, source, align_k)
        rows.append(row)
        texts.append(text)

    # Slice 5: hierarchical visual clusters (RAPTOR-shaped). One entity row
    # per community per level + membership edges figure -> cluster. Cluster
    # rank_flt is normalized member count (bigger themes rank like
    # higher-pagerank entities in KGSearch).
    for level, communities in sorted((clusters or {}).items()):
        max_members = max((len(m) for m in communities.values()), default=1)
        for community_id, member_pids in sorted(communities.items()):
            members = [by_id[pid] for pid in member_pids if pid in by_id]
            if len(members) < 2:
                continue
            cname = cluster_node_name(kb_id, level, community_id)
            description = _cluster_description(members)
            meta = {
                "entity_type": FIGURE_CLUSTER_ENTITY_TYPE,
                "description": description,
                "source_id": sorted({str(m.get("doc_id") or "") for m in members}),
                "level": level,
                "member_count": len(members),
            }
            row = {
                "id": _row_id(kb_id, cname),
                "important_kwd": [cname],
                "title_tks": rag_tokenizer.tokenize(cname),
                "entity_kwd": cname,
                "knowledge_graph_kwd": "entity",
                "entity_type_kwd": FIGURE_CLUSTER_ENTITY_TYPE,
                VISUAL_GRAPH_MARKER_FIELD: VISUAL_GRAPH_MARKER,
                "content_with_weight": json.dumps(meta, ensure_ascii=False),
                "content_ltks": rag_tokenizer.tokenize(description),
                "source_id": meta["source_id"],
                "rank_flt": len(members) / max_members,
                "n_hop_with_weight": json.dumps([], ensure_ascii=False),
                "kb_id": kb_id,
                "available_int": 0,
            }
            row["content_sm_ltks"] = rag_tokenizer.fine_grained_tokenize(row["content_ltks"])
            rows.append(row)
            texts.append(description)
            for pid in member_pids:
                if pid not in by_id:
                    continue
                edge_meta = _edge_meta(IN_VISUAL_CLUSTER_REL, {"level": level, "weight": len(members)}, [str(by_id[pid].get("doc_id") or "")])
                edge_row = {
                    "id": _row_id(kb_id, f"{IN_VISUAL_CLUSTER_REL}:{names[pid]}->{cname}"),
                    "from_entity_kwd": names[pid],
                    "to_entity_kwd": cname,
                    "knowledge_graph_kwd": "relation",
                    VISUAL_GRAPH_MARKER_FIELD: VISUAL_GRAPH_MARKER,
                    "content_with_weight": json.dumps(edge_meta, ensure_ascii=False),
                    "content_ltks": rag_tokenizer.tokenize(edge_meta["description"]),
                    "important_kwd": edge_meta["keywords"],
                    "source_id": edge_meta["source_id"],
                    "weight_int": int(edge_meta["weight"]),
                    "kb_id": kb_id,
                    "available_int": 0,
                }
                edge_row["content_sm_ltks"] = rag_tokenizer.fine_grained_tokenize(edge_row["content_ltks"])
                rows.append(edge_row)
                texts.append(f"{IN_VISUAL_CLUSTER_REL}: {_node_meta(by_id[pid])['description']} | {description}")

    # Slice 6a: text-chunk nodes (lazy — only edge-earners arrive here) plus
    # structural figure↔text and textually_similar edges. Text chunks are
    # text-born, so their own content IS the reliable description.
    def _text_name(cid: str) -> str:
        chunk = (text_nodes or {})[cid]
        return text_chunk_node_name(str(chunk.get("doc_id") or ""), _first_page(chunk), cid)

    for cid, chunk in sorted((text_nodes or {}).items()):
        tname = _text_name(cid)
        snippet = str(chunk.get("content_with_weight") or "").strip()
        description = snippet or f"text chunk on page {_first_page(chunk)} of {chunk.get('docnm_kwd') or chunk.get('doc_id') or '?'}"
        meta = {
            "entity_type": TEXT_CHUNK_ENTITY_TYPE,
            "description": description,
            "source_id": [str(chunk.get("doc_id") or "")],
            "doc_id": str(chunk.get("doc_id") or ""),
            "page": _first_page(chunk),
            "chunk_id": cid,
        }
        row = {
            "id": _row_id(kb_id, tname),
            "important_kwd": [tname],
            "title_tks": rag_tokenizer.tokenize(tname),
            "entity_kwd": tname,
            "knowledge_graph_kwd": "entity",
            "entity_type_kwd": TEXT_CHUNK_ENTITY_TYPE,
            VISUAL_GRAPH_MARKER_FIELD: VISUAL_GRAPH_MARKER,
            "content_with_weight": json.dumps(meta, ensure_ascii=False),
            "content_ltks": rag_tokenizer.tokenize(description),
            "source_id": meta["source_id"],
            "rank_flt": max(1, degree.get(cid, 0)) / max_degree,
            "n_hop_with_weight": json.dumps([], ensure_ascii=False),
            "kb_id": kb_id,
            "available_int": 0,
        }
        row["content_sm_ltks"] = rag_tokenizer.fine_grained_tokenize(row["content_ltks"])
        rows.append(row)
        texts.append(description)

    def _plain_edge_row(from_name: str, to_name: str, rel_type: str, detail: dict, source_ids: list[str], embed_text: str) -> None:
        meta = _edge_meta(rel_type, detail, source_ids)
        row = {
            "id": _row_id(kb_id, f"{rel_type}:{from_name}->{to_name}"),
            "from_entity_kwd": from_name,
            "to_entity_kwd": to_name,
            "knowledge_graph_kwd": "relation",
            VISUAL_GRAPH_MARKER_FIELD: VISUAL_GRAPH_MARKER,
            "content_with_weight": json.dumps(meta, ensure_ascii=False),
            "content_ltks": rag_tokenizer.tokenize(meta["description"]),
            "important_kwd": meta["keywords"],
            "source_id": meta["source_id"],
            "weight_int": int(meta["weight"]),
            "kb_id": kb_id,
            "available_int": 0,
        }
        row["content_sm_ltks"] = rag_tokenizer.fine_grained_tokenize(row["content_ltks"])
        rows.append(row)
        texts.append(embed_text)

    for pid, cid in structural_pairs or []:
        if pid not in by_id or cid not in (text_nodes or {}):
            continue
        _plain_edge_row(
            names[pid],
            _text_name(cid),
            ADJACENT_REL,
            {"cross_modal": True, "page_delta": 0, "weight": radius + 1},
            [str(by_id[pid].get("doc_id") or "")],
            f"{ADJACENT_REL}: {_node_meta(by_id[pid])['description']} | {str((text_nodes or {})[cid].get('content_with_weight') or '').strip()}",
        )
    for a, b, worst_rank in text_edges or []:
        if a not in (text_nodes or {}) or b not in (text_nodes or {}):
            continue
        weight = max(1, text_k + 1 - worst_rank)
        chunk_a, chunk_b = (text_nodes or {})[a], (text_nodes or {})[b]
        _plain_edge_row(
            _text_name(a),
            _text_name(b),
            TEXT_SIMILAR_REL,
            {"mutual_rank": worst_rank, "weight": weight},
            sorted({str(chunk_a.get("doc_id") or ""), str(chunk_b.get("doc_id") or "")}),
            f"{TEXT_SIMILAR_REL}: {str(chunk_a.get('content_with_weight') or '').strip()} | {str(chunk_b.get('content_with_weight') or '').strip()}",
        )

    # Slice 6b: semantic text→figure edges. Weight is the mutual-rank tier
    # (like depicted_in); the embed text carries BOTH endpoints — chunk
    # content AND figure description — per the 6a codex finding #1 lesson:
    # KGSearch retrieves relations by dense similarity on this text.
    for cid, pid, worst_rank in cross_edges or []:
        if pid not in by_id or cid not in (text_nodes or {}):
            continue
        weight = max(1, tv_k + 1 - worst_rank)
        chunk = (text_nodes or {})[cid]
        _plain_edge_row(
            _text_name(cid),
            names[pid],
            CROSS_MODAL_SIMILAR_REL,
            {"mutual_rank": worst_rank, "weight": weight},
            sorted({str(chunk.get("doc_id") or ""), str(by_id[pid].get("doc_id") or "")}),
            f"{CROSS_MODAL_SIMILAR_REL}: {str(chunk.get('content_with_weight') or '').strip()} | {_node_meta(by_id[pid])['description']}",
        )

    _assert_unique_row_ids(rows)
    await _embed_rows(rows, texts, embedding_model)
    return rows


def _assert_unique_row_ids(rows: list[dict]) -> None:
    """Duplicate ids would each carry a correct vector, yet the store derives one
    storage id from the row id, so one silently overwrites the other while the
    insert count reports both (codex review 2026-08-02).

    Checked BEFORE any encoding: moving it after would still abort, but only
    after paying for every vector.
    """
    seen: dict[str, int] = {}
    for index, row in enumerate(rows):
        row_id = str(row.get("id") or "")
        if row_id in seen:
            raise RuntimeError(
                f"visual_graph: rows {seen[row_id]} and {index} share id {row_id!r} — "
                "one would silently overwrite the other; aborting"
            )
        seen[row_id] = index


async def _embed_rows(rows: list[dict], texts: list[str], embedding_model) -> None:
    """Attach one dense vector per row, in place. Shared with the rail refresh so
    both paths get the same length and width guards."""
    from common.misc_utils import thread_pool_exec

    expected_dim = 0
    for start in range(0, len(texts), 64):
        batch = texts[start : start + 64]
        vectors, _ = await thread_pool_exec(embedding_model.encode, batch)
        # A short result would pair vectors with the wrong rows and leave the
        # tail with none — rows that exist and simply never match a query.
        if len(vectors) != len(batch):
            raise RuntimeError(
                f"visual_graph: embedder returned {len(vectors)} vectors for {len(batch)} rows — "
                "aborting rather than writing rows with mismatched vectors"
            )
        for offset, vector in enumerate(vectors):
            width = len(vector)
            if width == 0 or (expected_dim and width != expected_dim):
                raise RuntimeError(
                    f"visual_graph: embedder returned a width-{width} vector where {expected_dim or 'a non-empty one'} "
                    "was expected — aborting rather than writing rows the store cannot match"
                )
            expected_dim = expected_dim or width
            rows[start + offset]["q_%d_vec" % width] = vector


# One build per KB at a time. The window that matters is delete-then-insert:
# two builds can each pass an "is one running?" check, both finish deleting and
# verifying, and then interleave their 64-row upserts — which are issued with
# `wait=False` — so both report success while the stored graph holds rows from
# two different builds (codex review 2026-08-02).
VISUAL_GRAPH_BUILD_LEASE_SECONDS = 300


class _BuildLease:
    """A held lease that knows when it has stopped being trustworthy.

    `owned()` on the raw lock only reports whether the TTL has lapsed YET, so a
    lease whose renewals are failing still reads as owned right up to the moment
    it expires — long enough for a write to start and run on past another build
    acquiring the key. A failed renewal therefore poisons the lease immediately
    (codex review 2026-08-02).
    """

    def __init__(self, lock, lease_seconds: float):
        self.lock = lock
        self.lease_seconds = lease_seconds
        self.last_renewed = time.monotonic()
        self.inflight: set = set()

    def renewed(self) -> None:
        self.last_renewed = time.monotonic()

    def owned(self) -> bool:
        # A transient Redis error must not permanently poison an otherwise
        # healthy build: one failed renewal among many would otherwise abort it
        # after the delete, destroying a graph for nothing. The lease is only
        # untrustworthy once enough time has passed that it could actually have
        # lapsed (codex review 2026-08-02).
        if time.monotonic() - self.last_renewed >= self.lease_seconds:
            return False
        try:
            return bool(self.lock.lock.owned())
        except Exception:
            # Fail closed on an unreadable lock, but only within the window above.
            return False

    async def store_call(self, fn, *args):
        """Run a store operation so it can never outlive the lease.

        `run_in_executor` cannot cancel a worker that has already started, so a
        cancelled build would release the lease while its delete or upsert was
        still executing — and a second build could acquire it mid-write. The
        future is tracked so the lease waits for it before releasing.
        """
        from common.misc_utils import thread_pool_exec

        task = asyncio.ensure_future(thread_pool_exec(fn, *args))
        self.inflight.add(task)
        try:
            return await asyncio.shield(task)
        finally:
            if task.done():
                self.inflight.discard(task)

    async def drain(self) -> None:
        """Wait for every in-flight store call to SETTLE, whatever ended the build.

        No timeout, deliberately. `asyncio.wait(timeout=...)` returns its pending
        set rather than raising, so a bounded wait silently gave up and released
        the lease with a worker still writing (codex review 2026-08-02) — and any
        bounded wait has that flaw, because releasing early is exactly the thing
        this prevents. Tracking is kept until settlement, and cancellation of the
        drain itself does not stop it: handing the KB to another build mid-write
        is worse than a slow shutdown.
        """
        while True:
            pending = [task for task in self.inflight if not task.done()]
            self.inflight = {task for task in self.inflight if not task.done()}
            if not pending:
                return
            try:
                await asyncio.wait(pending)
            except BaseException:
                # Cancelled while draining: keep waiting. `asyncio.wait` does not
                # cancel what it waits on, so the workers are still settling.
                logging.warning(
                    "visual_graph: drain interrupted with %d store call(s) still running; continuing to wait",
                    len(pending),
                )


@asynccontextmanager
async def _kb_build_lock(kb_id: str):
    """Hold a renewed per-KB lease across the WRITE path — delete, insert, verify.

    Deliberately not across the preceding computation or `_build_rows`, which
    embeds every row and takes hours; see invariant #72.

    FAIL-CLOSED: if another build holds the lease we refuse rather than proceed.
    Two graphs interleaved into one KB is not something a later run repairs — the
    rows are individually valid, so nothing downstream can tell they came from
    different builds.

    The lease is short and renewed rather than long, so a crashed worker frees
    the KB in minutes instead of blocking it for the length of a build (these run
    for hours).
    """
    from rag.utils.redis_conn import RedisDistributedLock

    lock = RedisDistributedLock(
        f"visual_graph_build:{kb_id}", timeout=VISUAL_GRAPH_BUILD_LEASE_SECONDS, blocking_timeout=0
    )
    if not lock.acquire():
        raise RuntimeError(
            f"visual_graph: another build already holds the lease for KB {kb_id} — refusing to run a second one"
        )

    # Renew ON THE ACQUIRING THREAD. The underlying Valkey `Lock` is built with
    # `thread_local=True`, so the ownership token lives in the thread that
    # acquired it — a helper thread has no token and cannot extend at all. An
    # earlier version renewed from a `threading.Thread` and therefore never
    # renewed anything, while the suite stayed green (codex review 2026-08-02).
    #
    # An asyncio task is safe only because the insert loop AWAITS each batch, so
    # the loop is never starved for a whole lease period. Both halves are
    # load-bearing: making the inserts blocking again silently disables this.
    lease = _BuildLease(lock, VISUAL_GRAPH_BUILD_LEASE_SECONDS)

    async def _renew():
        while True:
            await asyncio.sleep(VISUAL_GRAPH_BUILD_LEASE_SECONDS / 3)
            try:
                lock.lock.extend(VISUAL_GRAPH_BUILD_LEASE_SECONDS, replace_ttl=True)
                lease.renewed()
            except Exception:
                # Poison the lease rather than only logging: the build re-checks
                # ownership before every destructive step and will now refuse
                # there, which is the place that can fail safely.
                logging.warning("visual_graph: could not renew the build lease for KB %s", kb_id, exc_info=True)

    renewer = asyncio.create_task(_renew())
    try:
        yield lease
    finally:
        # Drain BEFORE cancelling the renewer and releasing: a cancelled build
        # must not hand the KB to another build while its own write is still
        # running in a worker thread.
        try:
            await lease.drain()
        except BaseException:
            logging.warning("visual_graph: could not drain in-flight store calls for KB %s", kb_id, exc_info=True)
        renewer.cancel()
        try:
            await renewer
        except BaseException:
            pass
        try:
            lock.release()
        except Exception:
            logging.warning("visual_graph: could not release the build lease for KB %s", kb_id, exc_info=True)


def _count_marker_rows(index_name: str, kb_id: str) -> int | None:
    """How many visual-graph rows the store actually holds for this KB.

    `None` means the count could not be taken, which skips verification rather
    than failing a good build on an unrelated store hiccup.
    """
    from common import settings

    client = getattr(settings.docStoreConn, "client", None)
    if client is None:
        return None
    try:
        from qdrant_client import models as qmodels

        return client.count(
            collection_name=index_name,
            count_filter=qmodels.Filter(
                must=[
                    qmodels.FieldCondition(key="kb_id", match=qmodels.MatchAny(any=[kb_id])),
                    qmodels.FieldCondition(
                        key=VISUAL_GRAPH_MARKER_FIELD, match=qmodels.MatchValue(value=VISUAL_GRAPH_MARKER)
                    ),
                ]
            ),
            exact=True,
        ).count
    except Exception:
        logging.warning("visual_graph: could not count written rows for KB %s; skipping the write check", kb_id, exc_info=True)
        return None


async def _await_written_rows(index_name: str, kb_id: str, expected: int) -> int | None:
    """Wait for the store to actually hold `expected` rows, then report the count.

    Upserts are issued with `wait=False`, so a count taken immediately races
    their visibility and would fail a perfectly good build. Poll instead, and
    only report a mismatch once the count has stopped moving toward the target.
    `None` means the count could not be taken at all, which skips verification
    rather than failing on an unrelated store hiccup.
    """
    stored = None
    for attempt in range(10):
        stored = _count_marker_rows(index_name, kb_id)
        if stored is None or stored >= expected:
            return stored
        await asyncio.sleep(0.5 * (attempt + 1))
    # Recount AFTER the last sleep: returning the pre-sleep count reports a write
    # that became visible during it as partial (codex review 2026-08-02).
    return _count_marker_rows(index_name, kb_id)


def _assert_still_owned(lock, kb_id: str, moment: str) -> None:
    """Refuse to touch the store if the lease has been lost.

    Checked immediately before each destructive step, not just at the start: a
    lease can expire mid-build (a long GC pause, a Redis blip), and by then
    another build may already own the KB.
    """
    if not lock.owned():
        raise RuntimeError(
            f"visual_graph: lost the build lease for KB {kb_id} before {moment} — aborting rather than "
            "writing into a KB another build may now own"
        )


def _load_vision_points(conn, tenant_id: str, kb_id: str, progress) -> tuple:
    """Scroll this KB's vision points, resolving the per-KB or legacy collection.

    Extracted so the alignment REFRESH derives its figure context from the same
    code as a full build. Two copies of this — the collection fallback, the
    legacy-collection kb_id filter, the `_qdrant_id` bookkeeping — would drift,
    and a refresh working from a slightly different figure set than the build
    that produced the rows is precisely the kind of divergence that shows up as
    unexplained missing edges.
    """
    from common import settings

    # Gate on the ENGINE, not on the presence of a `.client` attribute.
    # OceanBase also exposes `.client` (an ObVecClient), so an attribute check
    # passes there and fails later inside a Qdrant-specific collection call.
    # This belongs in the reusable loader: every current or future caller gets
    # the same fail-closed precondition without duplicating the old build guard.
    if not getattr(settings, "DOC_ENGINE_QDRANT", False):
        raise RuntimeError(
            f"visual_graph requires the Qdrant doc engine (DOC_ENGINE={getattr(settings, 'DOC_ENGINE', None)!r})"
        )

    client = getattr(conn, "client", None)
    if client is None:
        raise RuntimeError("visual_graph requires the Qdrant doc engine (no vision store client available)")

    # RC-267 (invariant 291): the dataset's current generation, read strictly at the start of the KB run.
    from api.db.services.knowledgebase_service import KnowledgebaseService

    generation = KnowledgebaseService.get_vision_generation(kb_id)
    if generation is None:
        raise RuntimeError(f"visual_graph: dataset {kb_id} not found")
    collection = vision_index_name(tenant_id, kb_id, generation=generation)
    legacy_collection = vision_index_name(tenant_id)
    points: list[dict] = []
    used_collection = None
    # A read error propagates (aftermath P1, invariant 302): counted as "absent" it fell back to the legacy
    # tenant-wide collection (a graph from the wrong source) or ended in "no vision collection found". Only a clean
    # False moves on to the legacy collection.
    for candidate in (collection, legacy_collection):
        if client.collection_exists(candidate):
            used_collection = candidate
            break
    if used_collection is None:
        raise RuntimeError(f"visual_graph: no vision collection found for KB {kb_id} — is Vision RAG enabled and ingested?")

    progress(0.05, f"scrolling vision points from {used_collection}")
    offset = None
    while True:
        kwargs = {
            "collection_name": used_collection,
            "limit": 256,
            "with_payload": True,
            "with_vectors": False,
        }
        if used_collection == legacy_collection:
            from qdrant_client import models as qmodels

            kwargs["scroll_filter"] = qmodels.Filter(must=[qmodels.FieldCondition(key="kb_id", match=qmodels.MatchValue(value=str(kb_id)))])
        if offset is not None:
            kwargs["offset"] = offset
        batch, offset = client.scroll(**kwargs)
        for point in batch:
            payload = dict(getattr(point, "payload", None) or {})
            payload.setdefault("id", str(getattr(point, "id", "")))
            payload["_qdrant_id"] = getattr(point, "id", None)
            points.append(payload)
        if not batch or offset is None:
            break
    return client, used_collection, legacy_collection, points


def _kb_knn_filter(used_collection: str, legacy_collection: str, kb_id: str):
    """Restrict kNN to this KB when sharing the legacy tenant-wide collection."""
    if used_collection != legacy_collection:
        return None
    from qdrant_client import models as qmodels

    return qmodels.Filter(must=[qmodels.FieldCondition(key="kb_id", match=qmodels.MatchValue(value=str(kb_id)))])


async def run_visual_graph_for_kb(
    *,
    tenant_id: str,
    kb_id: str,
    embedding_model,
    parser_config: dict | None = None,
    vision_model=None,
    callback: Callable[..., Any] | None = None,
) -> dict:
    """Build pass-1 of the visual graph for one KB. Idempotent: previous
    visual-graph rows are replaced atomically per run (delete-then-insert of
    rows tagged with our entity type / relation keyword)."""
    from common import settings
    from rag.nlp import search

    def progress(fraction: float, message: str) -> None:
        logging.info("visual_graph[%s]: %s", kb_id, message)
        if callback:
            callback(fraction, message)

    cfg = parser_config or {}
    try:
        radius = max(0, int(cfg.get("visual_graph_adjacency_radius", DEFAULT_ADJACENCY_RADIUS)))
    except (TypeError, ValueError):
        radius = DEFAULT_ADJACENCY_RADIUS
    try:
        knn_k = max(1, int(cfg.get("visual_graph_knn_k", DEFAULT_KNN_K)))
    except (TypeError, ValueError):
        knn_k = DEFAULT_KNN_K

    conn = settings.docStoreConn
    client, used_collection, legacy_collection, points = _load_vision_points(conn, tenant_id, kb_id, progress)

    figures, degraded = select_figure_points(points)
    if degraded:
        progress(0.15, f"{len(degraded)} document(s) have no region points — degraded to page-level nodes: " + ", ".join(f"{d}({n})" for d, n in sorted(degraded.items())[:10]))
    if not figures:
        raise RuntimeError(f"visual_graph: KB {kb_id} has no vision points to graph")

    progress(0.2, f"{len(figures)} figure node(s); computing adjacency (radius={radius})")
    adj = adjacency_edges(figures, radius)

    scope = graph_scope(cfg)
    progress(0.3, f"{len(adj)} adjacency edge(s); querying mutual kNN (k={knn_k}, scope={scope})")
    neighbor_ranks: dict[str, list[str]] = {}
    qdrant_to_payload = {str(f.get("_qdrant_id")): str(f["id"]) for f in figures if f.get("_qdrant_id") is not None}
    # On the legacy tenant-wide collection foreign KBs share the space: the
    # kNN query is filtered to this KB. Non-figure (page-scope) points of
    # region-bearing docs still occupy result slots, so overfetch 2x and trim
    # to k AFTER mapping hits back to known figures.
    knn_filter = _kb_knn_filter(used_collection, legacy_collection, kb_id)
    knn_failures = 0
    with_qid = [fig for fig in figures if fig.get("_qdrant_id") is not None]
    try:
        from qdrant_client import models as qmodels
    except Exception:  # pragma: no cover - qdrant client is a hard dep of this engine
        qmodels = None
    # kNN runs on the pooled DENSE multivector (the cheap prefetch
    # representation, ~32 rows) — full-late MaxSim per pair timed out at
    # scale (observed live: 0.8s/query sequential, batch timeouts). Mutual
    # rank membership stays the edge criterion, so the coarser candidate
    # metric only affects which pairs get CONSIDERED, never how they qualify.
    batch_size = 16
    for start in range(0, len(with_qid), batch_size):
        batch = with_qid[start : start + batch_size]
        requests = [
            qmodels.QueryRequest(
                query=fig["_qdrant_id"],
                using=VISION_DENSE_VECTOR_NAME,
                filter=_scoped_knn_filter(knn_filter, str(fig.get("doc_id") or ""), scope, qmodels),
                limit=knn_k * 2 + 1,
                with_payload=False,
            )
            for fig in batch
        ]
        try:
            responses = client.query_batch_points(collection_name=used_collection, requests=requests, timeout=120)
        except Exception as exc:
            knn_failures += len(batch)
            logging.warning("visual_graph: kNN batch failed at offset %d: %s", start, exc)
            continue
        for fig, res in zip(batch, responses):
            ranked: list[str] = []
            for hit in getattr(res, "points", None) or []:
                hit_id = qdrant_to_payload.get(str(getattr(hit, "id", "")))
                if hit_id and hit_id != str(fig["id"]):
                    ranked.append(hit_id)
            neighbor_ranks[str(fig["id"])] = ranked[:knn_k]
        if callback:
            progress(0.3 + 0.4 * min(1.0, (start + len(batch)) / max(1, len(with_qid))), f"kNN {start + len(batch)}/{len(with_qid)}")
    if knn_failures:
        # Fail closed BEFORE any write: a partially-similar graph reported as
        # success is exactly the silent degradation the contracts forbid.
        raise RuntimeError(f"visual_graph: {knn_failures}/{len(figures)} kNN queries failed — aborting before write; rerun when the store is healthy")

    similar = mutual_knn_edges(neighbor_ranks)
    progress(0.7, f"{len(similar)} mutual visually_similar edge(s)")

    by_id = {str(f["id"]): f for f in figures}
    names = {pid: figure_node_name(str(f.get("doc_id") or ""), _first_page(f), pid) for pid, f in by_id.items()}

    # Slice 6a before alignment: independent of it, and this keeps the
    # progress fractions monotone (align/harvest report 0.72-0.79).
    try:
        text_k = max(0, int(cfg.get("visual_graph_text_k", 0) or 0))
    except (TypeError, ValueError):
        text_k = 0
    progress(0.705, "evidence extension: scrolling text chunks (structural rail always; text kNN k=%d)" % text_k)
    text_nodes, text_edges, structural_pairs, all_text_points = await _evidence_text_extension(
        client=client,
        text_index=search.index_name(tenant_id),
        kb_id=kb_id,
        figures_by_id=by_id,
        text_k=text_k,
        scope=scope,
        progress=progress,
    )
    progress(0.72, f"{len(text_nodes)} text node(s), {len(text_edges)} textually_similar, {len(structural_pairs)} structural text-vision edge(s)")

    try:
        align_k = max(0, int(cfg.get("visual_graph_align_k", 0) or 0))
    except (TypeError, ValueError):
        align_k = 0
    depicted: list[tuple[str, str, int, str]] = []
    # Pre-initialised like every other conditionally-populated result field in
    # this function (`depicted` above, `cross_modal_skipped`, `harvested`,
    # `clusters` below). Binding it only inside the branch made the return dict
    # raise UnboundLocalError whenever alignment is off — which is the DEFAULT —
    # after every row had been written and after progress(1.0) had already
    # reported the graph as built, so a completed hours-long build was recorded
    # as a failed task (codex review 2026-08-04).
    align_skipped: dict[str, str] = {}
    align_unreadable: dict[str, str] = {}
    if align_k > 0:
        if vision_model is None:
            raise RuntimeError("visual_graph: alignment enabled (visual_graph_align_k>0) but no vision retrieval model was resolved")
        aligned, _considered, align_skipped, align_unreadable = await _align_entities_to_figures(
            client=client,
            used_collection=used_collection,
            tenant_id=tenant_id,
            kb_id=kb_id,
            figure_names_by_pid=names,
            qdrant_to_payload=qdrant_to_payload,
            vision_model=vision_model,
            align_k=align_k,
            knn_filter=knn_filter,
            progress=progress,
            # A build that aborts over one outsized entity throws away hours of
            # completed work; the drops are named and bounded instead.
            tolerate_dropped_entities=True,
        )
        depicted = [(e, f, r, ALIGN_SOURCE_SHARED_SPACE) for e, f, r in aligned]
        dropped = f", {len(align_skipped)} entity/entities dropped (unencodable or unusable identity)" if align_skipped else ""
        dropped += f", {len(align_unreadable)} matched on their bare name (unreadable metadata)" if align_unreadable else ""
        progress(0.78, f"{len(depicted)} mutual depicted_in edge(s){dropped}")

    # Slice 6b: budgeted semantic text–vision edges. The budget knob is the
    # rail's ONLY switch (0 = off, the default) — explicit operator consent
    # to vision-tower cost. The rank-list width reuses align_k when alignment
    # is configured (one shared-space width per KB), else the alignment
    # default.
    try:
        tv_budget = max(0, int(cfg.get("visual_graph_text_vision_budget", 0) or 0))
    except (TypeError, ValueError):
        tv_budget = 0
    cross_modal: list[tuple[str, str, int]] = []
    cross_modal_skipped: dict[str, str] = {}
    tv_k = 0
    if tv_budget > 0:
        if vision_model is None:
            raise RuntimeError("visual_graph: text-vision edges enabled (visual_graph_text_vision_budget>0) but no vision retrieval model was resolved")
        from rag.visual_graph_align import DEFAULT_ALIGN_K

        tv_k = align_k or DEFAULT_ALIGN_K
        cross_modal, cross_modal_skipped = await _cross_modal_text_vision_edges(
            client=client,
            used_collection=used_collection,
            all_text_points=all_text_points,
            text_edges=text_edges,
            structural_pairs=structural_pairs,
            figure_names_by_pid=names,
            qdrant_to_payload=qdrant_to_payload,
            vision_model=vision_model,
            budget=tv_budget,
            tv_k=tv_k,
            knn_filter=knn_filter,
            progress=progress,
        )
        # Cross-modal edges are earned edges: budgeted chunks that won a
        # mutual pair materialize as nodes exactly like 6a earners.
        for cid, _pid, _r in cross_modal:
            if cid not in text_nodes and cid in all_text_points:
                text_nodes[cid] = all_text_points[cid]
        dropped = f", {len(cross_modal_skipped)} chunk(s) unencodable" if cross_modal_skipped else ""
        progress(0.789, f"{len(cross_modal)} mutual cross_modal_similar edge(s) from {tv_budget} budgeted chunk(s){dropped}")

    # Slice 4: fold harvested grounding anchors (opt-in chat-side; the set is
    # pair-deduplicated). Rank 1 = the strongest tier — a VLM cited this crop
    # while answering a real question about this concept.
    harvested: list[tuple[str, str, int, str]] = []
    if str(cfg.get("visual_graph_harvest", "")).lower() in {"1", "true", "yes", "on"} or cfg.get("visual_graph_harvest") is True:
        from rag.visual_graph_harvest import read_harvest

        known = set(by_id)
        harvested = [(entity, pid, 1, ALIGN_SOURCE_GROUNDING) for entity, pid in read_harvest(kb_id) if pid in known]
        if harvested:
            # Grounding provenance WINS over shared-space alignment for the
            # same pair — a VLM cited that crop answering a real question.
            harvested_pairs = {(e, f) for e, f, _r, _s in harvested}
            depicted = [t for t in depicted if (t[0], t[1]) not in harvested_pairs] + harvested
            progress(0.79, f"folded {len(harvested)} harvested grounding anchor(s)")

    clusters: dict[int, dict[str, list[str]]] = {}
    if str(cfg.get("visual_graph_clusters", "")).lower() in {"1", "true", "yes", "on"} or cfg.get("visual_graph_clusters") is True:
        try:
            cluster_size = max(2, int(cfg.get("visual_graph_cluster_size", 12) or 12))
        except (TypeError, ValueError):
            cluster_size = 12
        clusters = visual_clusters(list(by_id), similar, knn_k=knn_k, max_cluster_size=cluster_size)
        progress(0.79, f"{sum(len(c) for c in clusters.values())} visual cluster(s) across {len(clusters)} level(s)")

    progress(0.8, "writing graph rows")
    # The delete-then-insert window is the one that must be exclusive: two
    # builds interleaving their upserts leave a KB holding rows from both, and
    # because every row is individually valid nothing downstream can tell.
    index_name = search.index_name(tenant_id)
    # Built OUTSIDE the lease: this is pure computation plus embedding and takes
    # hours. Holding the lease across it would block the dataset for that whole
    # time, and two builds computing concurrently is merely wasteful — the second
    # replaces the first's rows, leaving one complete graph. Only WRITING
    # concurrently is unrecoverable, so that is what the lease covers.
    chunks = await _build_rows(
        kb_id, embedding_model, by_id, names, adj, similar,
        radius=radius, knn_k=knn_k, depicted=depicted, align_k=align_k, clusters=clusters,
        text_nodes=text_nodes, text_edges=text_edges, structural_pairs=structural_pairs, text_k=text_k,
        cross_edges=cross_modal, tv_k=tv_k,
    )

    async with _kb_build_lock(kb_id) as build_lock:

        # Idempotency model: row ids are DETERMINISTIC (hash of kb + node/edge
        # identity), so inserts are upserts and duplicates are impossible even if
        # cleanup fails. Cleanup removes ONLY marker-bearing rows (ownership) and
        # verifies its own effect — a swallowed store failure must not masquerade
        # as success. A crash between delete and insert loses the old graph until
        # the next (idempotent) rerun; it can never leave a mixed/duplicated one.
        _assert_still_owned(build_lock, kb_id, "deleting the previous graph")
        # Awaited for the same reason as the insert: this scrolls every matching
        # row and its duration is unbounded relative to the lease, so running it
        # inline would starve the renewer through the whole delete.
        await build_lock.store_call(
            settings.docStoreConn.delete, {VISUAL_GRAPH_MARKER_FIELD: [VISUAL_GRAPH_MARKER]}, index_name, kb_id
        )
        leftover = await settings.retriever.search(
            {"fields": ["id"], "size": 1, VISUAL_GRAPH_MARKER_FIELD: [VISUAL_GRAPH_MARKER]},
            index_name,
            [kb_id],
        )
        if getattr(leftover, "ids", None):
            raise RuntimeError("visual_graph: stale-row cleanup did not take effect — aborting instead of writing a mixed graph")

        inserted = 0
        for start in range(0, len(chunks), 64):
            batch = chunks[start : start + 64]
            # Per batch, not once for the whole loop: a lease lost midway would
            # otherwise let the remaining batches interleave with another build.
            _assert_still_owned(build_lock, kb_id, "inserting the new graph")
            # Awaited so the event loop can run the lease renewer between
            # batches; a blocking insert starves it for the whole write.
            errors = await build_lock.store_call(settings.docStoreConn.insert, batch, index_name, kb_id)
            if errors:
                raise RuntimeError(f"visual_graph: doc-store insert reported errors: {errors}")
            inserted += len(batch)

        # Upserts are issued with `wait=False`, so "no errors" only means the
        # store accepted them — not that they are all present. Count what is
        # actually there before declaring the graph built, or a partial write
        # reports success and the missing rows simply never retrieve.
        _assert_still_owned(build_lock, kb_id, "verifying the written graph")
        stored = await _await_written_rows(index_name, kb_id, inserted)
        if stored is None:
            raise RuntimeError(
                "visual_graph: could not count the written rows, so the write is unverified — aborting rather "
                "than reporting an unconfirmed graph as built (the build is idempotent; re-run it)"
            )
        if stored != inserted:
            raise RuntimeError(
                f"visual_graph: wrote {inserted} rows but the store holds {stored} — "
                "aborting rather than reporting a partial graph as built"
            )

        if harvested:
            from rag.visual_graph_harvest import clear_harvest

            clear_harvest(kb_id)

    progress(
        1.0,
        f"visual graph built: {len(by_id)} figures, {len(adj)} adjacent, {len(similar)} visually_similar, "
        f"{len(depicted)} depicted_in ({len(harvested)} harvested), {len(cross_modal)} cross_modal_similar, "
        f"{sum(len(c) for c in clusters.values())} clusters ({inserted} rows)",
    )
    return {
        "figures": len(by_id),
        "adjacent_edges": len(adj),
        "visually_similar_edges": len(similar),
        "depicted_in_edges": len(depicted),
        "harvested_pairs": len(harvested),
        "clusters": {level: len(comms) for level, comms in clusters.items()},
        "text_nodes": len(text_nodes),
        "textually_similar_edges": len(text_edges),
        "structural_text_vision_edges": len(structural_pairs),
        "cross_modal_similar_edges": len(cross_modal),
        # Provenance, not decoration: a graph missing edges for a chunk must say
        # so, or the absence reads as "no match found". Non-empty also means the
        # SURVIVING cross-modal edges may differ from a clean build's — a drop
        # frees a slot in a figure's top-k that another chunk can take.
        "cross_modal_unencodable_chunks": sorted(cross_modal_skipped),
        # Same provenance contract as the 6b list: a dropped entity frees a slot
        # in a figure's top-k back-list, so the SURVIVING depicted_in edges may
        # differ from a clean run's.
        # Entities that produced NO edges: unencodable, or with an unusable
        # `entity_kwd` identity.
        "alignment_dropped_entities": sorted(align_skipped),
        # Degraded, not dropped: matched on the bare entity name because their
        # metadata would not parse, so they aligned to different figures than
        # their description would have chosen.
        "alignment_unreadable_entity_metadata": sorted(align_unreadable),
        "degraded_docs": degraded,
        "rows": inserted,
        "collection": used_collection,
    }


# --- Rail-scoped `depicted_in` refresh ---------------------------------------
#
# Alignment is the one rail whose inputs change without the figures changing:
# `depicted_in` is derived from the TEXT knowledge graph, so every graphrag run
# invalidates it while the four pixel-native rails stay valid. Rebuilding the
# whole graph to pick that up costs hours of re-embedding for rows whose text
# did not change, so the refresh replaces exactly one rail and leaves the rest
# untouched.

# Relations whose BOTH endpoints are nodes this module owns, and which therefore
# add degree to both. Mirrors the degree loops in `_build_rows` exactly:
# `depicted_in` is absent because its from-side is a FOREIGN knowledge-graph
# entity (the build counts the figure only), and `in_visual_cluster` is absent
# because cluster rank_flt is normalized member count and those edges never
# enter degree. A rail missing from this set contributes nothing, so a future
# one that forgets to register lands as a visibly wrong count rather than a
# silently wrong ranking.
_TWO_SIDED_RELS = frozenset({ADJACENT_REL, VISUALLY_SIMILAR_REL, TEXT_SIMILAR_REL, CROSS_MODAL_SIMILAR_REL})
# Entity rows whose rank_flt is degree-derived, and therefore the only ones a
# rail refresh may rewrite. Cluster rows are excluded: their rank_flt is member
# count, which no edge change can alter.
_DEGREE_RANKED_ENTITY_TYPES = frozenset({FIGURE_ENTITY_TYPE, TEXT_CHUNK_ENTITY_TYPE})


def relation_row_kind(payload: dict) -> tuple[str, str]:
    """``(relation_type, alignment_source)`` for one stored visual-graph relation.

    Neither is a query-filterable field, so a provenance-scoped operation has to
    scroll and classify in Python rather than push a filter to the store.

    The type is read from ``important_kwd`` FIRST, because that is a real
    payload field while the alignment source exists only inside the serialized
    ``content_with_weight``. A row whose metadata blob is corrupt is then still
    recognized as a ``depicted_in`` row with an unreadable source — which the
    refresh preserves — instead of degrading to an unknown relation whose pair
    nothing protects.
    """
    keywords = payload.get("important_kwd")
    rel_type = str(keywords[0]) if isinstance(keywords, list) and keywords else ""
    try:
        meta = json.loads(payload.get("content_with_weight") or "{}")
    except (TypeError, ValueError):
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    rel_type = rel_type or str(meta.get("relation_type") or "")
    try:
        detail = json.loads(meta.get("description") or "{}")
    except (TypeError, ValueError):
        detail = {}
    source = str(detail.get("source") or "") if isinstance(detail, dict) else ""
    return rel_type, source


def degree_from_relations(relations: list[tuple[str, str, str]]) -> dict[str, int]:
    """Node degree from ``(relation_type, from_name, to_name)`` triples.

    The pure half of rank_flt recomputation: KGSearch ranks entities by
    ``similarity * rank_flt``, so a rail swap that leaves the old degrees behind
    is a silent ranking defect, not a cosmetic one.
    """
    degree: dict[str, int] = defaultdict(int)
    for rel_type, from_name, to_name in relations:
        if rel_type in _TWO_SIDED_RELS:
            degree[from_name] += 1
            degree[to_name] += 1
        elif rel_type == DEPICTED_IN_REL:
            degree[to_name] += 1
    return dict(degree)


def rank_flt_by_name(degree: dict[str, int], node_names) -> dict[str, float]:
    """Degree centrality normalized exactly as `_build_rows` normalizes it."""
    max_degree = max(degree.values(), default=1)
    return {name: max(1, degree.get(name, 0)) / max_degree for name in node_names}


def _scroll_marker_rows(client, index_name: str, kb_id: str, graph_kind: str, payload_fields: list[str]) -> list[dict]:
    """Every marker-owned row of one kind for this KB, payloads only.

    Blocking and unbounded in duration, so callers inside the build lease must
    route it through `_BuildLease.store_call` like every other store call.
    """
    from qdrant_client import models as qmodels

    scroll_filter = qmodels.Filter(
        must=[
            qmodels.FieldCondition(key="kb_id", match=qmodels.MatchAny(any=[str(kb_id)])),
            qmodels.FieldCondition(key=VISUAL_GRAPH_MARKER_FIELD, match=qmodels.MatchValue(value=VISUAL_GRAPH_MARKER)),
            qmodels.FieldCondition(key="knowledge_graph_kwd", match=qmodels.MatchValue(value=graph_kind)),
        ]
    )
    rows: list[dict] = []
    offset = None
    while True:
        kwargs = {
            "collection_name": index_name,
            "scroll_filter": scroll_filter,
            "limit": 512,
            "with_payload": payload_fields,
            "with_vectors": False,
        }
        if offset is not None:
            kwargs["offset"] = offset
        batch, offset = client.scroll(**kwargs)
        for point in batch:
            rows.append(dict(getattr(point, "payload", None) or {}))
        if not batch or offset is None:
            break
    return rows


_RELATION_PAYLOAD_FIELDS = ["id", "from_entity_kwd", "to_entity_kwd", "important_kwd", "content_with_weight"]
_ENTITY_PAYLOAD_FIELDS = ["id", "entity_kwd", "entity_type_kwd", "rank_flt"]


def classify_depicted_in(relation_rows: list[dict]) -> dict:
    """Split marker-owned relation rows into the rail to replace and what to keep.

    Pure, and deliberately so: the refresh runs this TWICE — once before the
    expensive alignment to shape its candidates, and once again under the build
    lease, where the answer is authoritative. Two copies of this classification
    would be two chances to disagree about which rows a delete owns.
    """
    kept: list[tuple[str, str, str]] = []
    replaceable: list[str] = []
    preserved_ids: set[str] = set()
    preserved_pairs: set[tuple[str, str]] = set()
    unreadable = 0
    for row in relation_rows:
        rel_type, source = relation_row_kind(row)
        from_name = str(row.get("from_entity_kwd") or "")
        to_name = str(row.get("to_entity_kwd") or "")
        if rel_type == DEPICTED_IN_REL:
            if source == ALIGN_SOURCE_SHARED_SPACE:
                replaceable.append(str(row.get("id") or ""))
                continue
            # Grounding provenance is preserved — a VLM cited that crop while
            # answering a real question — and so is anything whose provenance
            # cannot be read, because deleting a row it failed to classify is
            # the one mistake this operation must never make.
            if source != ALIGN_SOURCE_GROUNDING:
                unreadable += 1
            preserved_ids.add(str(row.get("id") or ""))
            # Row ids are derived from the PAIR alone, so a replacement row for
            # a preserved pair would overwrite it rather than sit beside it.
            preserved_pairs.add((from_name, to_name))
        kept.append((rel_type, from_name, to_name))
    return {
        "kept": kept,
        "replaceable": replaceable,
        "preserved_ids": preserved_ids,
        "preserved_pairs": preserved_pairs,
        "unreadable": unreadable,
    }


async def refresh_depicted_in_for_kb(
    *,
    tenant_id: str,
    kb_id: str,
    embedding_model,
    vision_model,
    parser_config: dict | None = None,
    callback: Callable[..., Any] | None = None,
) -> dict:
    """Replace ONLY the shared-space ``depicted_in`` rail of one KB's visual graph.

    Everything else the graph holds — figure and text nodes, ``adjacent``,
    ``visually_similar``, ``textually_similar``, ``cross_modal_similar``,
    ``in_visual_cluster``, and grounding-provenance ``depicted_in`` rows — is
    left byte-identical. Only ``rank_flt`` on degree-ranked entity rows is
    rewritten, in place and without re-embedding, because the rail swap changes
    the degrees it is derived from.

    Fail-closed at every step: the rail is only declared refreshed once the
    store is observed to hold exactly the replacement rows and exactly the
    preserved ones.
    """
    from common import settings
    from rag.nlp import search

    def progress(fraction: float, message: str) -> None:
        logging.info("visual_graph refresh[%s]: %s", kb_id, message)
        if callback:
            callback(fraction, message)

    cfg = parser_config or {}
    try:
        align_k = max(0, int(cfg.get("visual_graph_align_k", 0) or 0))
    except (TypeError, ValueError):
        align_k = 0
    if align_k <= 0:
        # A no-op that reports success would read as "the rail is up to date".
        raise RuntimeError(
            "visual_graph refresh: alignment is off for this dataset (visual_graph_align_k=0), so there is no "
            "shared-space rail to refresh — set the width first, or run a full build to drop the rail"
        )
    if vision_model is None:
        raise RuntimeError(
            "visual_graph refresh: alignment needs the dataset's vision retrieval model, which was not resolved"
        )

    index_name = search.index_name(tenant_id)
    conn = settings.docStoreConn
    client, used_collection, legacy_collection, points = _load_vision_points(conn, tenant_id, kb_id, progress)
    figures, degraded = select_figure_points(points)
    if not figures:
        raise RuntimeError(f"visual_graph refresh: KB {kb_id} has no vision points to align")
    if degraded:
        # A document that lost its region points degrades to page-level nodes,
        # whose names do not match the stored figure names — so its whole rail
        # is replaced by nothing. Named, because a thinner graph must never be
        # indistinguishable from "no matches found".
        progress(0.08, f"{len(degraded)} document(s) have no region points — degraded to page-level nodes: " + ", ".join(f"{d}({n})" for d, n in sorted(degraded.items())[:10]))
    by_id = {str(f["id"]): f for f in figures}
    names = {pid: figure_node_name(str(f.get("doc_id") or ""), _first_page(f), pid) for pid, f in by_id.items()}

    progress(0.1, "reading the stored visual graph")
    entity_rows = _scroll_marker_rows(client, index_name, kb_id, "entity", _ENTITY_PAYLOAD_FIELDS)
    relation_rows = _scroll_marker_rows(client, index_name, kb_id, "relation", _RELATION_PAYLOAD_FIELDS)
    if not entity_rows:
        raise RuntimeError(
            f"visual_graph refresh: KB {kb_id} holds no visual-graph nodes — run a full build before refreshing a rail"
        )

    # Reported only, never acted on. NOTHING from this pre-lock read decides a
    # write: alignment below runs for minutes to hours, and both directions of
    # drift — a pair that becomes grounding, and one that becomes shared-space
    # again — are decided by the in-lock re-read.
    preview = classify_depicted_in(relation_rows)

    progress(
        0.2,
        f"{len(preview['replaceable'])} shared-space depicted_in row(s) to replace, "
        f"{len(preview['preserved_ids'])} preserved; aligning {len(by_id)} figure(s)",
    )
    knn_filter = _kb_knn_filter(used_collection, legacy_collection, kb_id)
    qdrant_to_payload = {str(f.get("_qdrant_id")): str(f["id"]) for f in figures if f.get("_qdrant_id") is not None}
    aligned, considered_entities, align_skipped, align_unreadable = await _align_entities_to_figures(
        client=client,
        used_collection=used_collection,
        tenant_id=tenant_id,
        kb_id=kb_id,
        figure_names_by_pid=names,
        qdrant_to_payload=qdrant_to_payload,
        vision_model=vision_model,
        align_k=align_k,
        knn_filter=knn_filter,
        progress=progress,
        # Destructive drops, cheap re-run: see the helper's docstring.
        tolerate_dropped_entities=False,
    )
    if align_skipped:
        # Structural backstop for the flag above. A refresh that reported success
        # while OMITTING an entity would delete that entity's existing edges and
        # never replace them, so the contract is asserted here too, independently
        # of what the helper was asked to do.
        #
        # Scoped to drops on purpose. Degraded metadata is REPORTED rather than
        # refused, for the completeness and systemic-evidence reasons set out at
        # the decision point in `_align_entities_to_figures` — not because
        # nothing is lost there, which is false.
        #
        # The escape is NAMED because it is not obvious and not "just re-run":
        # a description that is deterministically too long, or an `entity_kwd`
        # that is permanently corrupt, fails every retry. A full build tolerates
        # and names the same entity (`tolerate_dropped_entities=True`), so it is
        # the way forward — at the cost of the rebuild this operation exists to
        # avoid.
        raise RuntimeError(
            f"visual_graph refresh: {len(align_skipped)} entity/entities produced no edges — they could not be "
            "encoded, or their entity_kwd is unusable as a graph identity — aborting rather than refreshing a "
            "rail that omits them. If this is transient, re-run the refresh; if it is not (an over-long "
            "description, or a corrupt entity_kwd), fix the entity row or run a FULL build, which tolerates the "
            f"drop and names it. First: {next(iter(align_skipped.items()))}"
        )
    if align_unreadable:
        progress(
            0.79,
            f"{len(align_unreadable)} entity/entities will be matched on their bare name (unreadable metadata) — "
            "their edges differ from what a readable description would have chosen",
        )
    if not considered_entities:
        # To the BUILD an empty alignment means "skip the rail"; to a refresh the
        # same emptiness would mean "delete the rail". Refuse: a KB whose text
        # graph has not been built yet must not lose its existing alignment
        # because graphrag had not run (codex review 2026-08-03).
        raise RuntimeError(
            f"visual_graph refresh: KB {kb_id} has no text knowledge-graph entities to align — run graphrag first; "
            "refusing to delete the existing shared-space rail with nothing to replace it"
        )

    # A candidate is built for EVERY aligned edge. Filtering here against the
    # pre-lock snapshot would be the mirror of the bug that snapshot already
    # caused: a pair another provenance held when we started, but which is
    # shared-space again by the time we take the lease, would never get a
    # candidate — and the in-lock classify would then delete it and have nothing
    # to put back, with no counter naming the loss. The in-lock pass is the only
    # place a candidate may be rejected, so it is the only place that filters
    # (codex review 2026-08-03, round 2). The cost is embedding a handful of rows
    # that are then yielded.
    candidate_rows: list[dict] = []
    candidate_texts: list[str] = []
    for entity_name, pid, worst_rank in aligned:
        row, text = _depicted_in_row(kb_id, entity_name, names[pid], by_id[pid], worst_rank, ALIGN_SOURCE_SHARED_SPACE, align_k)
        candidate_rows.append(row)
        candidate_texts.append(text)
    _assert_unique_row_ids(candidate_rows)

    progress(0.85, f"embedding {len(candidate_rows)} replacement row(s)")
    await _embed_rows(candidate_rows, candidate_texts, embedding_model)

    async with _kb_build_lock(kb_id) as build_lock:
        # EVERYTHING that decides a delete is re-read here, under the lease.
        # The pre-lock snapshot is minutes to hours old, and row ids are derived
        # from the PAIR alone: a build that landed in that window and folded a
        # harvested grounding anchor for one of these pairs rewrote that row IN
        # PLACE, at the same id. Deleting by the old snapshot's ids would destroy
        # that grounding row and reinstate our stale shared-space replacement —
        # and every read-back afterwards would agree, because the totals, the
        # degrees and the rail ids would all still match (codex review
        # 2026-08-03).
        _assert_still_owned(build_lock, kb_id, "re-reading the graph under the lease")
        relations_now = await build_lock.store_call(
            _scroll_marker_rows, client, index_name, kb_id, "relation", _RELATION_PAYLOAD_FIELDS
        )
        entities_now = await build_lock.store_call(
            _scroll_marker_rows, client, index_name, kb_id, "entity", _ENTITY_PAYLOAD_FIELDS
        )
        if not entities_now:
            raise RuntimeError(
                f"visual_graph refresh: KB {kb_id} lost its visual-graph nodes while alignment ran — aborting"
            )
        current = classify_depicted_in(relations_now)
        replaceable_ids = current["replaceable"]
        preserved_depicted_ids = current["preserved_ids"]
        unreadable_provenance = current["unreadable"]
        figure_names_now = {
            str(row.get("entity_kwd") or "") for row in entities_now if row.get("entity_type_kwd") == FIGURE_ENTITY_TYPE
        }
        new_rows = []
        yielded = 0
        off_graph = 0
        for row in candidate_rows:
            pair = (row["from_entity_kwd"], row["to_entity_kwd"])
            if pair in current["preserved_pairs"]:
                yielded += 1
                continue
            # A refresh may not INVENT nodes: an edge to a figure the stored
            # graph does not hold would dangle, and materializing it is the full
            # build's job.
            if row["to_entity_kwd"] not in figure_names_now:
                off_graph += 1
                continue
            new_rows.append(row)
        if yielded or off_graph:
            progress(
                0.88,
                f"{yielded} replacement edge(s) belong to another provenance and were yielded; "
                f"{off_graph} point at figures the stored graph does not hold — run a full build to materialize them",
            )
        new_ids = {str(row["id"]) for row in new_rows}

        # rank_flt is degree-derived, and the rail swap changes degrees. Recompute
        # from the relations the store will actually hold, then rewrite ONLY the
        # entity rows whose value moved — the store's update path preserves
        # vectors, so nothing is re-embedded.
        kept_relations = list(current["kept"])
        for row in new_rows:
            kept_relations.append((DEPICTED_IN_REL, row["from_entity_kwd"], row["to_entity_kwd"]))
        degree = degree_from_relations(kept_relations)
        ranked_rows = {
            str(row.get("entity_kwd") or ""): row
            for row in entities_now
            if row.get("entity_type_kwd") in _DEGREE_RANKED_ENTITY_TYPES
        }
        recomputed = rank_flt_by_name(degree, ranked_rows)
        rerank_batches: dict[float, list[str]] = defaultdict(list)
        for name, value in recomputed.items():
            if not value:
                # The store's update path SKIPS falsy values, so a zero would be
                # accepted and silently not applied. Unreachable while the
                # numerator is `max(1, degree)`; kept so a future change to that
                # fails loudly.
                raise RuntimeError(f"visual_graph refresh: refusing to write a falsy rank_flt for {name!r}")
            try:
                stored_value = float(ranked_rows[name].get("rank_flt"))
            except (TypeError, ValueError):
                stored_value = None
            if stored_value != value:
                rerank_batches[value].append(str(ranked_rows[name].get("id") or ""))
        reranked = sum(len(ids) for ids in rerank_batches.values())
        expected_total = len(entities_now) + len(relations_now) - len(replaceable_ids) + len(new_rows)

        deleted = 0
        for start in range(0, len(replaceable_ids), 256):
            batch = replaceable_ids[start : start + 256]
            _assert_still_owned(build_lock, kb_id, "deleting the shared-space depicted_in rail")
            deleted += await build_lock.store_call(settings.docStoreConn.delete, {"id": batch}, index_name, kb_id)
        if deleted != len(replaceable_ids):
            raise RuntimeError(
                f"visual_graph refresh: deleted {deleted} of {len(replaceable_ids)} shared-space depicted_in row(s) — "
                "aborting rather than writing a rail mixed with the previous one"
            )

        inserted = 0
        for start in range(0, len(new_rows), 64):
            batch = new_rows[start : start + 64]
            _assert_still_owned(build_lock, kb_id, "inserting the replacement rail")
            errors = await build_lock.store_call(settings.docStoreConn.insert, batch, index_name, kb_id)
            if errors:
                raise RuntimeError(f"visual_graph refresh: doc-store insert reported errors: {errors}")
            inserted += len(batch)

        for value, ids in sorted(rerank_batches.items()):
            for start in range(0, len(ids), 256):
                batch = ids[start : start + 256]
                _assert_still_owned(build_lock, kb_id, "recomputing rank_flt")
                ok = await build_lock.store_call(
                    settings.docStoreConn.update, {"id": batch}, {"rank_flt": value}, index_name, kb_id
                )
                if not ok:
                    raise RuntimeError(
                        "visual_graph refresh: could not rewrite rank_flt for "
                        f"{len(batch)} entity row(s) — aborting with the rail replaced but its ranking stale"
                    )

        _assert_still_owned(build_lock, kb_id, "verifying the refreshed rail")
        # `wait=False` upserts are acknowledged, not applied; poll for the total
        # before reading the rail back, or the read races its own writes.
        stored = await _await_written_rows(index_name, kb_id, expected_total)
        if stored is None:
            raise RuntimeError(
                "visual_graph refresh: could not count the stored rows, so the refresh is unverified — aborting "
                "rather than reporting an unconfirmed rail as refreshed (the refresh is idempotent; re-run it)"
            )
        if stored != expected_total:
            raise RuntimeError(
                f"visual_graph refresh: expected {expected_total} visual-graph rows after the swap but the store "
                f"holds {stored} — aborting rather than reporting a partial rail as refreshed"
            )

        # The store's update path answers `True` when a LIST id condition matches
        # nothing, so "no error" does not mean "written". Read the ranks back.
        entities_after = await build_lock.store_call(
            _scroll_marker_rows, client, index_name, kb_id, "entity", _ENTITY_PAYLOAD_FIELDS
        )
        for row in entities_after:
            if row.get("entity_type_kwd") not in _DEGREE_RANKED_ENTITY_TYPES:
                continue
            name = str(row.get("entity_kwd") or "")
            expected_rank = recomputed.get(name)
            if expected_rank is None:
                raise RuntimeError(
                    f"visual_graph refresh: node {name!r} appeared during the swap — aborting rather than leaving "
                    "part of the graph ranked against a different edge set"
                )
            try:
                actual_rank = float(row.get("rank_flt"))
            except (TypeError, ValueError):
                actual_rank = None
            if actual_rank != expected_rank:
                raise RuntimeError(
                    f"visual_graph refresh: rank_flt for {name!r} is {actual_rank!r} where {expected_rank!r} was "
                    "written — aborting rather than leaving KGSearch ranking on stale degrees"
                )

        after = await build_lock.store_call(
            _scroll_marker_rows, client, index_name, kb_id, "relation", _RELATION_PAYLOAD_FIELDS
        )
        shared_after: set[str] = set()
        preserved_after: set[str] = set()
        for row in after:
            rel_type, source = relation_row_kind(row)
            if rel_type != DEPICTED_IN_REL:
                continue
            target = shared_after if source == ALIGN_SOURCE_SHARED_SPACE else preserved_after
            target.add(str(row.get("id") or ""))
        if shared_after != new_ids:
            raise RuntimeError(
                f"visual_graph refresh: the store holds {len(shared_after)} shared-space depicted_in row(s) where "
                f"{len(new_ids)} were written — aborting rather than reporting a mixed rail as refreshed"
            )
        if preserved_after != preserved_depicted_ids:
            raise RuntimeError(
                f"visual_graph refresh: {len(preserved_depicted_ids)} preserved depicted_in row(s) went in but "
                f"{len(preserved_after)} came out — the refresh damaged rows it does not own"
            )

    progress(
        1.0,
        f"depicted_in rail refreshed: {inserted} shared-space edge(s) replaced {deleted}, "
        f"{len(preserved_depicted_ids)} preserved, {reranked} rank_flt value(s) rewritten"
        # Named in the progress line, not only in the result: a graph written
        # before `source` existed classifies EVERY depicted_in row as unreadable,
        # which freezes every one of those pairs. An operator watching progress
        # would otherwise read a permanent partial refresh as a clean one.
        + (f" — {unreadable_provenance} edge(s) had unreadable provenance and were left frozen" if unreadable_provenance else "")
        + (
            f" — {len(align_unreadable)} entity/entities were matched on their bare name"
            if align_unreadable
            else ""
        ),
    )
    return {
        "figures": len(by_id),
        "replaced_edges": deleted,
        "depicted_in_edges": inserted,
        "preserved_edges": len(preserved_depicted_ids),
        # Provenance, not decoration: rows whose source could not be read were
        # preserved AND excluded from the new rail, so their pairs are frozen
        # until a full build rewrites them.
        "unreadable_provenance_edges": unreadable_provenance,
        "edges_off_graph": off_graph,
        # Pairs another provenance claimed while alignment was running.
        "edges_yielded_under_lease": yielded,
        "aligned_entities": considered_entities,
        # Entities matched on their bare name because their metadata carried no
        # readable description: their edges differ from what a clean KB would
        # produce, so the rail is reported as such rather than as pristine.
        "alignment_unreadable_entity_metadata": sorted(align_unreadable),
        "degraded_docs": degraded,
        "reranked_entities": reranked,
        "rows": expected_total,
        "collection": used_collection,
    }
