"""Corpus coverage probe — proactive, symbol-map-driven gap detection.

Answers "which concepts in this domain vocabulary is the dataset unable to
retrieve?" without waiting for real user questions. Seeds probes from a symbol
map (canonical names + aliases + glyphs), fires each concept at the live
retrieval path, and buckets every concept covered / weak / absent by LEXICAL
GROUNDING (best rank at which a retrieved chunk contains one of the concept's
own terms). Aliases are synonyms, so coverage is OR across a concept's
spellings. Works identically on text and vision KBs — grounding is
embedding-agnostic (a vision KB's similarity score is a rank artifact, so we
never score on it).

The full probe is slow (hundreds of retrievals), so it runs as an in-process
background job; the frontend starts it with POST and polls with GET.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path

from quart import request

from api.apps import login_required
from api.apps.restful_apis.chunk_api import _resolve_kb_embedding_model_config
from api.db.services.knowledgebase_service import KnowledgebaseService
from api.db.services.llm_service import LLMBundle
from api.utils.api_utils import (
    add_tenant_id_to_kwargs,
    get_error_data_result,
    get_json_result,
    prune_finished_jobs,
    server_error_response,
)
from common import settings
from common.file_utils import get_project_base_directory
from rag.utils.corpus_coverage import ground_rank as _ground_rank
from rag.utils.corpus_coverage import load_symbol_map_probes as _load_probes
from rag.utils.corpus_coverage import load_symbol_map_vocabulary_gaps as _load_vocab_gaps
from rag.utils.corpus_coverage import probe_queries, select_symbol_map

try:
    from rag.app.tag import label_question
except Exception:  # pragma: no cover - retrieval works without rank features
    label_question = None

COVERAGE_TOP_K = int(os.environ.get("COVERAGE_TOP_K", "10"))
# Zero means exhaustive. A positive operator override deliberately trades the
# all-forms presence guarantee for runtime cost.
COVERAGE_MAX_QUERIES = int(os.environ.get("COVERAGE_MAX_QUERIES", "0"))
COVERAGE_COVERED_RANK = int(os.environ.get("COVERAGE_COVERED_RANK", "3"))
COVERAGE_CONCURRENCY = int(os.environ.get("COVERAGE_CONCURRENCY", "8"))
# Finished jobs (and their result payloads) are dropped after this long.
COVERAGE_JOB_TTL_SECONDS = int(os.environ.get("COVERAGE_JOB_TTL_SECONDS", "3600"))

# In-process job store, keyed by (tenant_id, dataset_id, symbol_map).
_COVERAGE_JOBS: dict[tuple[str, str, str], dict] = {}


def _symbol_map_dirs() -> list[Path]:
    dirs = [Path(get_project_base_directory()) / "rag" / "res" / "symbol_maps"]
    dirs.append(Path("/config/symbol_maps"))
    for raw in os.environ.get("RAGFLOW_SYMBOL_MAP_PATHS", "").split(os.pathsep):
        raw = raw.strip()
        if raw and Path(raw).is_dir():
            dirs.append(Path(raw))
    seen, out = set(), []
    for d in dirs:
        key = str(d.resolve()) if d.exists() else str(d)
        if key not in seen:
            seen.add(key)
            out.append(d)
    return out


def _available_symbol_maps() -> dict[str, Path]:
    """name -> path. Later dirs override earlier (config beats bundled)."""
    maps: dict[str, Path] = {}
    for d in _symbol_map_dirs():
        if not d.exists():
            continue
        for p in sorted(d.glob("*.json")):
            maps[p.stem] = p
    return maps


async def _retrieve(question: str, embd_mdl, tenant_ids, kb_ids, kbs) -> list[dict]:
    rank_feature = None
    if label_question is not None:
        try:
            rank_feature = label_question(question, kbs)
        except Exception:
            rank_feature = None
    ranks = await settings.retriever.retrieval(
        question,
        embd_mdl,
        tenant_ids,
        kb_ids,
        1,
        COVERAGE_TOP_K,
        0.0,
        0.3,
        COVERAGE_TOP_K,
        None,
        rerank_mdl=None,
        highlight=False,
        rank_feature=rank_feature,
    )
    return ranks.get("chunks") or []


async def _probe_concept(sem, probe, embd_mdl, tenant_ids, kb_ids, kbs) -> dict:
    terms = probe["terms"]
    best_rank, best_term, best_q, best_branch = 0, "", "", ""
    # Every grounding hit's branch is collected across the alias queries that
    # ran anyway (no extra retrievals): a concept reachable ONLY through the
    # vision branch is a fragility signal, not the same finding as one both
    # branches cover.
    branches: set[str] = set()
    async with sem:
        for query in probe_queries(probe, COVERAGE_MAX_QUERIES):
            try:
                chunks = await _retrieve(query, embd_mdl, tenant_ids, kb_ids, kbs)
            except Exception as exc:
                logging.warning("coverage probe '%s' failed: %s", query, exc)
                continue
            rank, term, branch = _ground_rank(chunks, terms)
            if rank:
                branches.add(branch)
            if rank and (best_rank == 0 or rank < best_rank):
                best_rank, best_term, best_q, best_branch = rank, term, query, branch
            if best_rank and best_rank <= COVERAGE_COVERED_RANK:
                break
    return {
        "concept": probe["concept"],
        "query": best_q or probe["queries"][0],
        "best_rank": best_rank,
        "matched": best_term,
        "branch": best_branch,
        "branches": sorted(branches),
    }


async def _run_coverage_job(key, kb, tenant_id, vocab_path: Path):
    job = _COVERAGE_JOBS[key]
    try:
        probes = _load_probes(vocab_path)
        # Surfaces several concepts claim resolve to none and can never be
        # probed: report them as gaps in the vocabulary, not the corpus, so a
        # concept only reachable by a dropped spelling isn't chased as missing
        # content that no amount of ingestion could ever supply. Loaded up
        # front beside the probes: the same file parse, and a map edited away
        # mid-job must not discard a finished (expensive) probe run.
        vocab_gaps = _load_vocab_gaps(vocab_path)
        job["total"] = len(probes)
        embd_model_config = _resolve_kb_embedding_model_config(kb)
        embd_mdl = LLMBundle(kb.tenant_id, embd_model_config)
        tenant_ids = [kb.tenant_id]
        kb_ids = [kb.id]
        kbs = [kb]
        sem = asyncio.Semaphore(COVERAGE_CONCURRENCY)
        done = 0
        rows = []
        tasks = [asyncio.create_task(_probe_concept(sem, p, embd_mdl, tenant_ids, kb_ids, kbs)) for p in probes]
        for coro in asyncio.as_completed(tasks):
            rows.append(await coro)
            done += 1
            job["done"] = done
        buckets = {"absent": [], "weak": [], "covered": []}
        for r in rows:
            rank = r["best_rank"]
            if rank == 0:
                buckets["absent"].append(r)
            elif rank <= COVERAGE_COVERED_RANK:
                buckets["covered"].append(r)
            else:
                buckets["weak"].append(r)
        buckets["absent"].sort(key=lambda r: r["concept"])
        buckets["weak"].sort(key=lambda r: -r["best_rank"])
        buckets["covered"].sort(key=lambda r: r["best_rank"])
        branch_summary: dict[str, int] = {}
        for r in rows:
            if r["best_rank"]:
                branch_summary[r["branch"]] = branch_summary.get(r["branch"], 0) + 1
        job["result"] = {
            "summary": {k: len(v) for k, v in buckets.items()},
            "branch_summary": dict(sorted(branch_summary.items())),
            "buckets": buckets,
            "total": len(probes),
            "vocabulary_gaps": {surface: list(owners) for surface, owners in sorted(vocab_gaps.items())},
        }
        job["status"] = "done"
    except Exception as exc:
        logging.exception("coverage job failed")
        job["status"] = "error"
        job["error"] = str(exc)
    finally:
        job["finished_at"] = time.time()


@manager.route("/symbol_maps", methods=["GET"])  # noqa: F821
@login_required
def list_symbol_maps():
    try:
        return get_json_result(data=sorted(_available_symbol_maps().keys()))
    except Exception as exc:
        return server_error_response(exc)


@manager.route("/datasets/<dataset_id>/coverage", methods=["POST"])  # noqa: F821
@login_required
@add_tenant_id_to_kwargs
async def start_coverage(dataset_id, tenant_id):
    try:
        if not KnowledgebaseService.accessible(kb_id=dataset_id, user_id=tenant_id):
            return get_error_data_result(f"You don't own the dataset {dataset_id}.")
        ok, kb = KnowledgebaseService.get_by_id(dataset_id)
        if not ok:
            return get_error_data_result("Dataset not found.")
        body = await request.get_json(silent=True) or {}
        symbol_map = str(body.get("symbol_map") or "").strip()
        maps = _available_symbol_maps()
        if not symbol_map:
            # Default to the dataset's own domain via the same resolver the
            # chat path uses (parser_config.symbol_domain → per-document
            # 'domain' meta field; dataset-NAME matching removed 2026-07-17,
            # operator decision). The UI selector can override per run. No
            # resolved domain fails closed with an actionable reason — never
            # "probe every map".
            from api.db.services.vision_pipeline import _detect_symbol_domains

            symbol_map, reason = select_symbol_map(_detect_symbol_domains([dataset_id]), maps)
            if not symbol_map:
                return get_error_data_result(reason)
        elif symbol_map not in maps:
            return get_error_data_result(f"Unknown symbol_map '{symbol_map}'. Available: {sorted(maps)}")

        key = (tenant_id, dataset_id, symbol_map)
        prune_finished_jobs(_COVERAGE_JOBS, COVERAGE_JOB_TTL_SECONDS)
        existing = _COVERAGE_JOBS.get(key)
        if existing and existing.get("status") == "running":
            return get_json_result(data={"status": "running", "done": existing.get("done", 0), "total": existing.get("total", 0), "symbol_map": symbol_map})

        job = {
            "status": "running",
            "done": 0,
            "total": 0,
            "symbol_map": symbol_map,
            "started_at": time.time(),
        }
        _COVERAGE_JOBS[key] = job
        # Keep a strong reference: the event loop only holds tasks weakly, and a
        # fire-and-forget task can be garbage-collected mid-run.
        job["task"] = asyncio.create_task(_run_coverage_job(key, kb, tenant_id, maps[symbol_map]))
        return get_json_result(data={"status": "running", "done": 0, "total": 0, "symbol_map": symbol_map})
    except Exception as exc:
        return server_error_response(exc)


@manager.route("/datasets/<dataset_id>/coverage", methods=["GET"])  # noqa: F821
@login_required
@add_tenant_id_to_kwargs
def get_coverage(dataset_id, tenant_id):
    try:
        symbol_map = str(request.args.get("symbol_map") or "").strip()
        if symbol_map:
            job = _COVERAGE_JOBS.get((tenant_id, dataset_id, symbol_map))
        else:
            # The map is auto-scoped server-side, so the poller doesn't know
            # its name: return the dataset's most recently started job.
            jobs = [
                j
                for (tid, did, _m), j in _COVERAGE_JOBS.items()
                if tid == tenant_id and did == dataset_id
            ]
            job = max(jobs, key=lambda j: j.get("started_at") or 0, default=None)
        if not job:
            return get_json_result(data={"status": "none"})
        out = {
            "status": job["status"],
            "done": job.get("done", 0),
            "total": job.get("total", 0),
            "symbol_map": job.get("symbol_map"),
            "started_at": job.get("started_at"),
            "finished_at": job.get("finished_at"),
        }
        if job["status"] == "done":
            out.update(job["result"])
        elif job["status"] == "error":
            out["error"] = job.get("error")
        return get_json_result(data=out)
    except Exception as exc:
        return server_error_response(exc)
