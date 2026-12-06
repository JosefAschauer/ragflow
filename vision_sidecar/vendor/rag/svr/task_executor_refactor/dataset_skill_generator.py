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

"""Corpus → Skill tree generator.

Extracted from ``rag.svr.task_executor_refactor.task_handler`` where the
same pipeline previously lived as a set of ``_skill_*`` methods and one
``_corpus2skill`` orchestrator. The public entry point is
:func:`run_corpus2skill`; the module-level helpers are internal but
kept accessible so tests can exercise the individual phases.

Design notes:

* The pipeline is per-KB: given every parsed doc in a KB it produces a
  hierarchical "skill" tree by summarizing each doc, RAPTOR-clustering
  the summaries, summarizing each cluster, then repeating until the top
  fan-out is at or below :data:`SKILL_MAX_TOP_CLUSTERS`.
* Each node lands in ES twice: one per-node row under
  ``compile_kwd="skill"`` carrying markdown metadata + a leaf-vs-branch
  contents section, and one aggregate row under
  ``compile_kwd="skill_all"`` holding the whole recursive tree as JSON
  for cheap sidebar reads.
* The layout mirrors Corpus2Skill's ``SKILL.md`` / ``INDEX.md`` naming
  so a future on-disk export is a straight projection.

The extraction keeps the callable surface minimal:

    run_corpus2skill(ctx, embedding_model, load_chunks_for_doc)

``load_chunks_for_doc`` is injected rather than imported to keep the
module decoupled from ``TaskHandler``'s streaming chunk loader — any
async iterator that yields batches of ``{content_with_weight: str, ...}``
dicts will do. It must accept ``raise_errors=True`` and then raise a
store error instead of ending quietly (RC-443, invariant 308).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field
from typing import AsyncIterator, Callable, Dict, Optional

import numpy as np
import xxhash

from common import settings
from common.constants import LLMType
from common.misc_utils import gather_settled, thread_pool_exec
from common.token_utils import num_tokens_from_string
from rag.nlp import search
from rag.svr.task_executor_refactor.task_context import TaskContext


# ----- tunables ------------------------------------------------------
# Stop folding clusters once we've boiled the KB down to ≤ this many
# top-level nodes. Mirrors Corpus2Skill's default top-of-tree fan-out.
SKILL_MAX_TOP_CLUSTERS = 8
# Per-doc summary is built from a budget of this fraction of the chat
# model's context window. Stops adding chunks once cumulative tokens
# hit the cap.
SKILL_DOC_BUDGET_FRACTION = 0.5
# Concurrency caps for the two LLM-bound stages.
SKILL_DOC_SUMMARY_CONCURRENCY = 8
SKILL_LABEL_CONCURRENCY = 10
# Defensive cap on the clustering loop — a degenerate clustering that
# keeps returning N clusters for N inputs would otherwise loop forever.
SKILL_MAX_TREE_ITERATIONS = 12
# Page size for the streaming chunk reader used during per-doc
# summarization.
SKILL_CHUNK_BATCH = 64


# A ``load_chunks_for_doc`` callable takes ``(tenant_id, kb_id, doc_id,
# batch_size, raise_errors)`` and returns an async iterator of chunk-batch lists.
ChunkLoader = Callable[
    [str, str, str],  # positional: tenant_id, kb_id, doc_id
    AsyncIterator[list[dict]],
]


@dataclass
class SkillNode:
    """One node in the corpus → skill hierarchy.

    Leaves wrap a single doc; branch nodes wrap a cluster of child
    nodes plus the LLM summary of their summaries. ``doc_ids`` is the
    flattened leaf set under this node, so any branch can quickly
    report ``num_documents``. ``doc_texts`` carries first-page
    previews keyed by ``doc_id`` only for leaves whose markdown nav
    file needs the first-line title — branches inherit it as a no-op
    union so the dict is non-empty across the tree.
    """

    level: int
    label: str
    summary: str
    vec: np.ndarray
    doc_ids: list[str]
    doc_texts: dict[str, str] = field(default_factory=dict)
    children: list["SkillNode"] = field(default_factory=list)
    # The node's full path from its root (`skill-00-x/group-01-y`), unique per KB (RC-55, invariant 228).
    folder_name: str = ""


# ----- helpers -------------------------------------------------------


def skill_safe_name(text: str, max_len: int = 50) -> str:
    """Lowercase, hyphen-only, max-len-clamped slug. Mirrors
    Corpus2Skill ``_safe_name`` for cross-system stability of folder
    names. Keeps CJK (Chinese) characters so Chinese labels survive
    the slugification."""
    name = (text or "").lower().strip()
    name = re.sub(r"[^a-z0-9\s\u4e00-\u9fff-]", "", name)
    name = re.sub(r"\s+", "-", name)
    name = name.strip("-")[:max_len]
    return name


def assign_skill_folders(roots: list["SkillNode"]) -> None:
    """Folder naming: roots get ``skill-NN-<label>``; deeper nodes get ``group-NN-<label>`` keyed by their position
    in the parent's children list (mirrors Corpus2Skill's skill_builder). RC-55 (invariant 228): a node's
    folder_name is its full path under its root, so two same-label nodes at the same position under different
    parents keep distinct ids and skill_kwd."""

    def _assign(node: "SkillNode", idx: int, parent_path: str) -> None:
        slug = skill_safe_name(node.label)
        prefix = f"group-{idx:02d}" if parent_path else f"skill-{idx:02d}"
        segment = f"{prefix}-{slug}" if slug else prefix
        node.folder_name = f"{parent_path}/{segment}" if parent_path else segment
        for ci, child in enumerate(node.children):
            _assign(child, ci, node.folder_name)

    for ri, root in enumerate(roots):
        _assign(root, ri, "")


def skill_folder_segment(folder_name: str) -> str:
    """The node's own folder name: the last segment of its path (``skill_safe_name`` never emits ``/``)."""
    return (folder_name or "").rsplit("/", 1)[-1]


async def label_skill_node_one(
    summary: str,
    chat_mdl,
    semaphore: asyncio.Semaphore,
) -> str:
    """Generate a single fs-safe label: 2–5 word lowercase
    hyphenated label, max_tokens=20, sanitized to [a-z0-9-\u4e00-\u9fff],
    capped at 50 chars, falls back to "cluster" on any failure.
    """
    async with semaphore:
        try:
            cnt = await chat_mdl.async_chat(
                "You generate short filesystem-safe cluster labels. Reply with the label only.",
                [
                    {
                        "role": "user",
                        "content": (
                            "Generate a short (2-5 word) filesystem-safe label for this cluster. "
                            "Use lowercase(MUST be in the same language as 'Summary'), hyphens instead of spaces. No quotes.\n\n"
                            f"Summary: {(summary or '')[:500]}"
                        ),
                    }
                ],
                {"max_tokens": 20, "temperature": 0.0},
            )
            if (cnt or "").startswith("**ERROR**"):
                # Fork (Go-lab register, 2026-10-20): the model's error text is not a label.
                logging.warning("skill: label generation failed; using fallback: %s", cnt)
                return "cluster"
            raw = (cnt or "").strip().lower()
            label = re.sub(r"[^a-z0-9\u4e00-\u9fff-]", "-", raw)
            label = re.sub(r"-+", "-", label).strip("-")[:50]
            return label or "cluster"
        except Exception:
            logging.exception("skill: label generation failed; using fallback")
            return "cluster"


async def doc_summary_for_skill(
    doc_id: str,
    raptor,
    chat_mdl,
    ctx: TaskContext,
    load_chunks_for_doc: Callable[..., AsyncIterator[list[dict]]],
) -> Optional["SkillNode"]:
    """Concatenate chunks up to half the chat model's context budget,
    then summarize via RAPTOR's ``_summarize_texts`` (which also
    returns the embedding). Returns a leaf-shaped :class:`SkillNode`
    or ``None`` if the doc has no usable chunks."""
    max_ctx = int(getattr(chat_mdl, "max_length", 4096) or 4096)
    budget = max(512, int(max_ctx * SKILL_DOC_BUDGET_FRACTION))

    accumulated: list[str] = []
    running = 0
    # RC-443: a store error must fail this document, not look like "no chunks".
    async for batch in load_chunks_for_doc(
        ctx.tenant_id,
        ctx.kb_id,
        doc_id,
        batch_size=SKILL_CHUNK_BATCH,
        raise_errors=True,
    ):
        for chunk in batch:
            text = chunk.get("content_with_weight") or ""
            if not isinstance(text, str) or not text:
                continue
            t_tokens = num_tokens_from_string(text)
            if running + t_tokens > budget and accumulated:
                break
            accumulated.append(text)
            running += t_tokens
        else:
            continue
        break

    if not accumulated:
        return None

    result = await raptor._summarize_texts(accumulated, callback=None, task_id="")
    if result is None:
        return None
    title, summary_text, vec = result

    doc_preview = accumulated[0][:600] if accumulated else ""
    return SkillNode(
        level=0,
        label="",  # filled in phase 5
        summary=summary_text or title,
        vec=np.asarray(vec),
        doc_ids=[doc_id],
        doc_texts={doc_id: doc_preview},
        children=[],
        folder_name="",  # filled in phase 5
    )


_SENTENCE_ENDINGS = "。！？!?；;"


def _strip_md_headings(text: str) -> str:
    """Convert ATX heading markers (``###`` at line start) into bold text,
    keeping the heading text and the line structure. e.g. ``### 客户服务``
    becomes ``**客户服务**``. Line breaks survive, so a multi-section
    summary keeps its readability inside the YAML ``description`` field."""
    if not text:
        return text
    return re.sub(r"^\s*#{1,6}\s+(.*?)\s*$", r"**\g<1>**", text, flags=re.MULTILINE)


def _truncate_at_sentence_end(text: str, limit: int = 300) -> str:
    """Clip ``text`` at the last sentence-ending punctuation (or line
    break) within ``limit``, so a clipped summary never ends mid-sentence.
    Falls back to a hard cut at ``limit`` when no good boundary occurs in
    the first half of the budget."""
    if len(text) <= limit:
        return text
    head = text[:limit]
    cut = max(head.rfind(p) for p in _SENTENCE_ENDINGS + "\n")
    if cut >= limit // 2:
        return head[: cut + 1]
    return head


def _escape_md_text(text: str) -> str:
    """Escape markdown metacharacters so a document name cannot break
    the emphasis / inline-code / link syntax it is embedded in."""
    return re.sub(r"([\\`*_\[\]])", r"\\\1", text)


def build_skill_md(node: "SkillNode", doc_names: Optional[Dict] = None) -> str:
    """SKILL.md (depth 0) / INDEX.md (deeper) text. Mirrors
    Corpus2Skill's ``_format_skill_md`` (skill_builder.py:193): YAML
    frontmatter (name / description / level / num_documents), then
    ``## Overview`` with the full summary, then ``## Contents`` —
    sub-groups for branches, ``- **doc_name** (`doc_id`): <first 120
    chars>`` for leaves. ``doc_names`` maps doc_id → display name; a
    missing entry falls back to the bare ``doc_id``.
    """
    depth = node.level
    name = skill_folder_segment(node.folder_name) or node.label or f"cluster-{depth}"
    desc = _truncate_at_sentence_end(_strip_md_headings(node.summary or ""))
    desc_block = "\n".join(f"  {ln}" if ln.strip() else "" for ln in desc.split("\n"))
    lines: list[str] = [
        "---",
        f"name: {name}",
        "description: |",
        desc_block,
        f"level: {depth}",
        f"num_documents: {len(node.doc_ids)}",
        "---",
        "",
        "## Overview",
        "",
        (node.summary or "").strip() or "(no summary)",
        "",
        "## Contents",
        "",
    ]
    if node.children:
        lines.append("### Sub-groups (directories)")
        lines.append("")
        for child in node.children:
            child_name = skill_folder_segment(child.folder_name) or child.label or "cluster"
            summary_snip = _truncate_at_sentence_end((child.summary or "").replace("\n", " ").strip(), limit=200)
            lines.append(f"- **{child_name}/** ({len(child.doc_ids)} docs): {summary_snip}")
        lines.append("")
    else:
        lines.append(f"### Documents ({len(node.doc_ids)} items)")
        lines.append("")
        for doc_id in node.doc_ids:
            preview = node.doc_texts.get(doc_id, "")
            first_line = _truncate_at_sentence_end((preview.split("\n", 1)[0] if preview else "").strip(), limit=120)
            doc_name = ((doc_names or {}).get(doc_id) or "").replace("\n", " ").strip()
            if doc_name:
                lines.append(f"- **{_escape_md_text(doc_name)}** (`{doc_id}`): {first_line}")
            else:
                lines.append(f"- `{doc_id}`: {first_line}")
        lines.append("")
    return "\n".join(lines)


def skill_node_es_row(ctx: TaskContext, node: "SkillNode", parent_kwd: str = "", doc_names: Optional[Dict] = None) -> Dict:
    """Build the ES row for one tree node. Stable id from
    (kb_id, folder_name) so re-runs upsert cleanly."""
    kb_id_str = str(ctx.kb_id)
    row_id = xxhash.xxh64(
        f"skill:{kb_id_str}:{node.folder_name}".encode("utf-8", "surrogatepass"),
    ).hexdigest()
    return {
        "id": row_id,
        "kb_id": kb_id_str,
        "doc_id": kb_id_str,  # KB-scoped sentinel
        "compile_kwd": "skill",
        "skill_kwd": node.folder_name,
        "parent_kwd": parent_kwd,
        "depth_int": int(node.level),
        "children_kwd": [c.folder_name for c in node.children],
        "source_doc_ids": list(node.doc_ids),
        "md_with_weight": build_skill_md(node, doc_names),
        # Invariant 228: a vector-less closed-set row, read by kind, never by similarity.
        "available_int": 0,
    }


def _collect_skill_rows(ctx: TaskContext, node: "SkillNode", parent_kwd: str, out: list[dict], doc_names: Optional[Dict] = None) -> None:
    """Depth-first traversal: build one ``skill`` row per node, passing
    ``parent_kwd`` down so every non-root node records its parent."""
    out.append(skill_node_es_row(ctx, node, parent_kwd, doc_names))
    for child in node.children:
        _collect_skill_rows(ctx, child, node.folder_name, out, doc_names)


def skill_tree_md_snippet(node: "SkillNode", doc_names: Optional[Dict] = None) -> str:
    """Return only the frontmatter/preamble before the Overview body.

    The one-shot tree browser needs enough metadata to render the skill
    directory without loading every full node body up front.
    """
    md = build_skill_md(node, doc_names)
    return md.split("\n## Overview", 1)[0].strip()


def skill_tree_node(node: "SkillNode", doc_names: Optional[Dict] = None) -> Dict:
    return {
        "skill_kwd": node.folder_name,
        "md_with_weight": skill_tree_md_snippet(node, doc_names),
        "children_kwd": [skill_tree_node(child, doc_names) for child in node.children],
    }


def skill_all_es_row(ctx: TaskContext, roots: list["SkillNode"], doc_names: Optional[Dict] = None) -> Dict:
    """Build the aggregate tree row loaded by the Skills sidebar."""
    kb_id_str = str(ctx.kb_id)
    row_id = xxhash.xxh64(
        f"skill_all:{kb_id_str}".encode("utf-8", "surrogatepass"),
    ).hexdigest()
    return {
        "id": row_id,
        "kb_id": kb_id_str,
        "doc_id": kb_id_str,
        "compile_kwd": "skill_all",
        "skill_with_weight": json.dumps(
            [skill_tree_node(root, doc_names) for root in roots],
            ensure_ascii=False,
            indent=2,
        ),
        "available_int": 0,  # invariant 228
    }


# ----- main entry ----------------------------------------------------


_SKILL_ROW_KINDS = ["skill", "skill_all"]
_SKILL_LIST_PAGE = 500


async def _list_skill_row_ids(index: str, kb_id: str) -> set[str]:
    """Every ``skill``/``skill_all`` row id of the KB. The explicit sort lets ES page past
    10k rows with search_after (``id`` is not an ES sort key)."""
    from common.doc_store.doc_store_base import OrderByExpr

    ids: set[str] = set()
    offset = 0
    while True:
        res = await thread_pool_exec(
            settings.docStoreConn.search,
            ["id"],
            [],
            {"compile_kwd": _SKILL_ROW_KINDS},
            [],
            OrderByExpr().asc("skill_kwd"),
            offset,
            _SKILL_LIST_PAGE,
            index,
            [kb_id],
        )
        page = settings.docStoreConn.get_fields(res, ["id"])
        if not page:
            return ids
        ids.update(str(i) for i in page)
        if len(page) < _SKILL_LIST_PAGE:
            return ids
        offset += _SKILL_LIST_PAGE


async def _persist_skill_rows(rows: list[dict], index: str, kb_id: str, progress) -> bool:
    """Write the new skill rows, then delete only the old rows they do not replace
    (invariant 213). The old rows are never deleted before the new ones are read back:
    the store answers a refused write with an error list rather than raising (Qdrant refuses
    the whole batch), so the list is checked, and the read-back catches a write answered as
    clean that did not land. Ends the task at -1 on any failure; True when the new tree is
    stored and no stale row is left."""
    new_ids = {str(r["id"]) for r in rows}
    try:
        errors = await thread_pool_exec(settings.docStoreConn.insert, rows, index, kb_id)
    except Exception as exc:
        logging.exception("skill: bulk insert failed (rows=%d)", len(rows))
        progress(-1, f"skill: storing {len(rows)} rows failed: {exc}")
        return False
    if errors:
        logging.error("skill: store refused %d of %d rows: %s", len(errors), len(rows), errors[:3])
        progress(-1, f"skill: store refused {len(errors)} of {len(rows)} rows: {errors[0]}")
        return False
    try:
        listed = await _list_skill_row_ids(index, kb_id)
        missing = new_ids - listed
        if missing:
            progress(-1, f"skill: {len(missing)} new rows not found after the insert; old rows kept")
            return False
        stale = sorted(listed - new_ids)
        if stale:
            # Never with an empty list: ES drops an empty id filter and deletes the whole KB.
            await thread_pool_exec(settings.docStoreConn.delete, {"id": stale, "compile_kwd": _SKILL_ROW_KINDS}, index, kb_id)
            left = await _list_skill_row_ids(index, kb_id) & set(stale)
            if left:
                progress(-1, f"skill: built, but {len(left)} stale rows could not be removed")
                return False
    except Exception as exc:
        logging.exception("skill: stale-row sweep failed")
        progress(-1, f"skill: built, but the stale-row sweep failed: {exc}")
        return False
    return True


async def run_corpus2skill(
    ctx: TaskContext,
    embedding_model,
    load_chunks_for_doc: Callable[..., AsyncIterator[list[dict]]],
) -> None:
    """Build a hierarchical skill tree for the current KB and persist
    one ES row per node under ``compile_kwd="skill"`` plus a full
    recursive aggregate row under ``compile_kwd="skill_all"``.

    Always-rebuild semantics for v1: every parsed doc in the KB is
    re-summarized on each call. (Incremental "only changed docs" is a
    TODO — needs a per-doc content-hash similar to MAP's
    ``chunk_hash_kwd``.)
    """
    # Local imports so the module doesn't drag in the API service layer
    # at import time — that's a source of circular-import risk given how
    # much lives under ``api.db.services``.
    from api.db.services.document_service import DocumentService
    from api.db.services.llm_service import LLMBundle
    from api.db.joint_services.tenant_model_service import resolve_model_config
    from common.exceptions import TaskCanceledException
    from rag.advanced_rag.knowlege_compile.raptor import (
        RaptorAbortError,
        RecursiveAbstractiveProcessing4TreeOrganizedRetrieval as Raptor,
    )
    from rag.svr.task_executor_refactor.dataset_wiki_generator import _pipeline_compiler_llm_id

    progress = ctx.progress_cb
    progress(0.0, "skill: loading documents")

    all_docs, _ = await thread_pool_exec(
        DocumentService.get_by_kb_id,
        kb_id=ctx.kb_id,
        page_number=0,
        items_per_page=0,
        orderby="create_time",
        desc=False,
        keywords="",
        run_status=[],
        types=[],
        suffix=[],
    )
    eligible_docs = [d for d in (all_docs or []) if d.get("id")]
    doc_names = {d["id"]: (d.get("name") or "") for d in eligible_docs}
    if not eligible_docs:
        progress(1.0, "skill: no documents in KB")
        return

    # ---- Phase 0: chat models + RAPTOR instances for summarization/clustering.
    # Per-document summaries use each document's ingestion pipeline Compiler
    # model. The first document's model deterministically owns KB-wide cluster
    # summaries and labels.
    chat_models: dict[str, LLMBundle] = {}
    raptors: dict[str, Raptor] = {}
    doc_llm_ids: dict[str, str] = {}
    for doc in eligible_docs:
        doc_id = str(doc["id"])
        pipeline_id = str(doc.get("pipeline_id") or "").strip()
        if not pipeline_id:
            raise ValueError(f"Skill document {doc_id} must use a pipeline")
        llm_id = _pipeline_compiler_llm_id(pipeline_id)
        if not llm_id:
            raise ValueError(f"Skill document {doc_id} pipeline Compiler must configure an LLM")
        doc_llm_ids[doc_id] = llm_id
        if llm_id in chat_models:
            continue
        chat_model_config = resolve_model_config(ctx.tenant_id, LLMType.CHAT, llm_id)
        chat_models[llm_id] = LLMBundle(ctx.tenant_id, chat_model_config, lang=ctx.language)
        # Fork (RC-141 / RC-443, invariant 308): only keywords the fork's Raptor accepts.
        # The v0.27.1 merge took upstream's call (clustering_threshold, clustering_ratio)
        # but kept the fork's raptor.py, so every run raised TypeError here.
        raptors[llm_id] = Raptor(
            max_cluster=128,
            llm_model=chat_models[llm_id],
            embd_model=embedding_model,
            prompt="Please write a concise summary of the following texts:\n{cluster_content}",
            max_token=256,
            max_errors=3,
            threshold=0.1,
        )
    first_llm_id = doc_llm_ids[str(eligible_docs[0]["id"])]
    chat_mdl = chat_models[first_llm_id]
    raptor = raptors[first_llm_id]

    # ---- Phase 1: per-doc summaries.
    # Phase-1 gate: bail before spinning up N per-doc summarizations.
    if ctx.has_canceled_func(ctx.id):
        progress(-1, "skill: task has been canceled")
        return

    n_docs = len(eligible_docs)
    progress(0.05, f"skill: summarizing {n_docs} document(s)")
    doc_sem = asyncio.Semaphore(SKILL_DOC_SUMMARY_CONCURRENCY)
    # RC-443 (invariant 308): failures that ``_summarize_texts`` does not count
    # (loader errors, errors outside RAPTOR's counted ``try``).
    doc_failures = 0
    cluster_failures = 0
    # RC-460 (invariant 312): the layer whose clustering raised; the tree keeps that layer, the last one finished.
    clustering_failed_at: Optional[int] = None

    async def _summarize_doc(d: Dict) -> Optional[SkillNode]:
        nonlocal doc_failures
        async with doc_sem:
            try:
                llm_id = doc_llm_ids[str(d["id"])]
                return await doc_summary_for_skill(
                    d["id"],
                    raptors[llm_id],
                    chat_models[llm_id],
                    ctx,
                    load_chunks_for_doc,
                )
            except (RaptorAbortError, TaskCanceledException):
                raise
            except Exception:
                doc_failures += 1
                logging.exception(
                    "skill: doc summary failed for doc=%s",
                    d.get("id"),
                )
                return None

    # gather_settled: an abort cancels the sibling summaries and waits for them
    # before it reaches the caller (RC-443).
    leaf_results = await gather_settled(*(_summarize_doc(d) for d in eligible_docs))
    leaves: list[SkillNode] = [n for n in leaf_results if n is not None]
    # Post-Phase-1 gate: bail before the zero-leaf verdict and the clustering.
    # A cancel must win over the failure verdict below (RC-443 diff review).
    if ctx.has_canceled_func(ctx.id):
        progress(-1, "skill: task has been canceled")
        return
    if not leaves:
        # Every Raptor instance is new in this call; an error counted by
        # ``error_count`` is never also counted in ``doc_failures``.
        failures = doc_failures + sum(r.error_count for r in raptors.values())
        if failures > 0:
            raise RuntimeError(f"skill: no document summary was produced ({failures} failure(s))")
        progress(1.0, "skill: no doc summaries produced")
        return

    # ---- Phase 2-4: iterative clustering until ≤ MAX_TOP.
    current_layer = leaves
    level = 0
    for iteration in range(SKILL_MAX_TREE_ITERATIONS):
        # Per-iteration gate: caps the wasted LLM cost when the task is
        # canceled mid-way through a many-layer clustering run.
        if ctx.has_canceled_func(ctx.id):
            progress(-1, "skill: task has been canceled")
            return
        if len(current_layer) <= SKILL_MAX_TOP_CLUSTERS:
            break
        progress(
            0.3 + 0.4 * iteration / SKILL_MAX_TREE_ITERATIONS,
            f"skill: clustering layer {level} ({len(current_layer)} nodes)",
        )
        try:
            embeddings = np.asarray([n.vec for n in current_layer])
            n_clusters, labels = raptor.clustering(
                embeddings,
                random_state=0,
                task_id="",
            )
        except Exception:
            clustering_failed_at = level
            logging.exception("skill: clustering failed at level %d", level)
            break
        if n_clusters <= 0 or n_clusters >= len(current_layer):
            # No reduction → stop to avoid an infinite loop.
            logging.warning(
                "skill: clustering did not reduce node count (%d → %d); stopping",
                len(current_layer),
                n_clusters,
            )
            break

        cluster_buckets: dict[int, list[SkillNode]] = {}
        for idx, lbl in enumerate(labels):
            cluster_buckets.setdefault(int(lbl), []).append(current_layer[idx])

        async def _summarize_cluster(children: list[SkillNode]) -> Optional[SkillNode]:
            nonlocal cluster_failures
            texts = [c.summary for c in children if c.summary]
            if not texts:
                return None
            try:
                res = await raptor._summarize_texts(texts, callback=None, task_id="")
            except (RaptorAbortError, TaskCanceledException):
                raise
            except Exception:
                cluster_failures += 1
                logging.exception("skill: cluster summary failed")
                return None
            if res is None:
                return None
            title, summary_text, vec = res
            merged_doc_ids: list[str] = []
            seen: set[str] = set()
            merged_doc_texts: dict[str, str] = {}
            for c in children:
                for did in c.doc_ids:
                    if did and did not in seen:
                        seen.add(did)
                        merged_doc_ids.append(did)
                merged_doc_texts.update(c.doc_texts)
            return SkillNode(
                level=level + 1,
                label="",
                summary=summary_text or title,
                vec=np.asarray(vec),
                doc_ids=merged_doc_ids,
                doc_texts=merged_doc_texts,
                children=list(children),
                folder_name="",
            )

        parent_results = await gather_settled(
            *(_summarize_cluster(children) for children in cluster_buckets.values()),
        )
        next_layer = [p for p in parent_results if p is not None]
        if not next_layer:
            logging.warning("skill: no cluster summaries produced at level %d", level)
            break
        if len(next_layer) < len(parent_results):
            # RC-443: a bucket without a summary would drop its children's documents
            # from the tree. Keep the whole current layer instead.
            logging.warning(
                "skill: %d of %d cluster summaries missing at level %d; keeping this layer",
                len(parent_results) - len(next_layer),
                len(parent_results),
                level,
            )
            break
        current_layer = next_layer
        level += 1

    roots: list[SkillNode] = current_layer

    # ---- Phase 5: label every node (concurrent), then assign folders.
    all_nodes: list[SkillNode] = []

    def _collect(node: SkillNode) -> None:
        all_nodes.append(node)
        for c in node.children:
            _collect(c)

    for r in roots:
        _collect(r)

    progress(0.75, f"skill: labelling {len(all_nodes)} cluster node(s)")
    label_sem = asyncio.Semaphore(SKILL_LABEL_CONCURRENCY)
    labels_out = await asyncio.gather(
        *(label_skill_node_one(n.summary, chat_mdl, label_sem) for n in all_nodes),
        return_exceptions=False,
    )
    for n, lbl in zip(all_nodes, labels_out):
        n.label = lbl or "cluster"

    assign_skill_folders(roots)

    # Final gate before the bulk insert and the stale-row sweep. Without
    # it a late cancel would still replace the KB's existing
    # ``skill``/``skill_all`` rows with data the caller no longer wants.
    if ctx.has_canceled_func(ctx.id):
        progress(-1, "skill: task has been canceled")
        return

    # ---- Phase 6: bulk insert, then sweep the stale rows (invariant 213).
    rows: list[dict] = []
    for r in roots:
        _collect_skill_rows(ctx, r, "", rows, doc_names)
    rows.append(skill_all_es_row(ctx, roots, doc_names))
    if not rows:
        progress(1.0, "skill: nothing to persist")
        return

    if not await _persist_skill_rows(rows, search.index_name(ctx.tenant_id), ctx.kb_id, progress):
        return

    # RC-443: a partial result says so (computed here so Phase-2 failures count).
    # RC-460 (invariant 312): a clustering error is named first, so the summary count stays the suffix.
    total_failures = doc_failures + cluster_failures + sum(r.error_count for r in raptors.values())
    notes = []
    if clustering_failed_at is not None:
        notes.append(f"clustering failed at layer {clustering_failed_at}")
    if total_failures > 0:
        notes.append(f"{total_failures} summary failure(s)")
    failure_note = "".join(f"; {n}" for n in notes)
    progress(
        1.0,
        f"skill: built {len(roots)} top-level skill(s), {len(all_nodes)} total node(s), {len(leaves)} doc(s){failure_note}",
    )
