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
import json
import logging
import os
import time
from pathlib import Path

from quart import request

from api.apps import login_required
from api.apps.restful_apis.chunk_api import _resolve_kb_embedding_model_config
from api.db import TenantPermission
from api.db.db_models import DB, Knowledgebase
from api.db.services.doc_metadata_service import DocMetadataService
from api.db.services.llm_service import LLMBundle
from api.db.services.user_service import TenantService
from api.utils.api_utils import (
    add_tenant_id_to_kwargs,
    get_error_data_result,
    get_json_result,
    prune_finished_jobs,
    server_error_response,
)
from common import settings
from common.constants import RetCode, StatusEnum
from common.file_utils import get_project_base_directory
from common.misc_utils import thread_pool_exec
from rag.utils.corpus_coverage import ground_rank as _ground_rank
from rag.utils.corpus_coverage import load_symbol_map_probes as _load_probes
from rag.utils.corpus_coverage import load_symbol_map_vocabulary_gaps as _load_vocab_gaps
from rag.utils.corpus_coverage import probe_queries, select_symbol_map
from rag.utils.symbol_lexicon import list_symbol_map_files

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

# RC-237 (b) answers, shared verbatim with the lab (internal/forkeval/symbols).
READ_FAILURE = "Symbol-domain detection could not read the dataset's settings or documents. Try again."
CONFIG_UNREADABLE = "Symbol-domain detection cannot read this dataset's parser_config: it cannot be parsed as a JSON object."

# Invariant 254: every blocking coverage read runs off the event loop, on at
# most this many worker threads per process, whatever the (client-controlled)
# keys; further reads wait as coroutines.
COVERAGE_READ_SLOTS = int(os.environ.get("COVERAGE_READ_SLOTS", "4"))
_COVERAGE_READ_SLOTS = asyncio.Semaphore(COVERAGE_READ_SLOTS)
# Strong references to the detached read tasks (the loop holds tasks weakly).
_COVERAGE_READS: set[asyncio.Task] = set()
# One in-flight checked Auto resolution per (tenant_id, dataset_id). It holds
# read results only, never an access decision.
_AUTO_FLIGHTS: dict[tuple[str, str], asyncio.Task] = {}


def _read_dataset_row(dataset_id: str):
    """The dataset row, raising on a read error (unlike ``get_by_id``).

    A stored ``parser_config`` that is not JSON raises ``json.JSONDecodeError``.
    """
    with DB.connection_context():
        return Knowledgebase.get_or_none(Knowledgebase.id == dataset_id)


def _coverage_access(dataset_id: str, user_id: str) -> bool:
    """``KnowledgebaseService.accessible`` rule for rule, but a read error
    raises instead of answering a denial (RC-233, design U3). The parity pin
    holds the two together on every healthy cell."""
    with DB.connection_context():
        kb = (
            Knowledgebase.select(Knowledgebase.id, Knowledgebase.tenant_id, Knowledgebase.status, Knowledgebase.permission)
            .where(Knowledgebase.id == dataset_id)
            .first()
        )
    if kb is None:
        return False
    if kb.status != StatusEnum.VALID.value:
        return False
    if kb.tenant_id == user_id:
        return True
    if kb.permission != TenantPermission.TEAM.value:
        return False
    joined_tenants = TenantService.get_joined_tenants_by_user_id(user_id)
    return any(tenant["tenant_id"] == kb.tenant_id for tenant in joined_tenants)


def _resolve_auto(dataset_id: str):
    """Resolve one dataset's Auto map, and say why when it cannot (design U1).

    Returns ``(kind, value, row, path)``: ``("ok", map_name, row, map_path)``,
    ``("refused", reason, None, None)`` and ``("config", CONFIG_UNREADABLE, None,
    None)`` are permanent; ``("transient", READ_FAILURE, None, None)`` is a
    failed read. The map list is read here, off the loop, and the path comes
    from the same list as the name, so a request that joins this resolution
    never pairs it with another listing. Steps 3-4 compute what
    ``_detect_symbol_domains([dataset_id])`` computes on a healthy read; unlike
    it, no read error is read as "no domain".
    """
    try:
        maps = _available_symbol_maps()
    except Exception:
        logging.warning("coverage Auto: symbol map listing failed", exc_info=True)
        return "transient", READ_FAILURE, None, None
    kind, value, row = _classify_auto(dataset_id, maps)
    return kind, value, row, maps[value] if kind == "ok" else None


def _classify_auto(dataset_id: str, maps: dict[str, Path]):
    from api.db.services.vision_pipeline import get_symbol_lexicon, known_symbol_domains

    try:
        row = _read_dataset_row(dataset_id)
    except json.JSONDecodeError:
        return "config", CONFIG_UNREADABLE, None
    except Exception:
        logging.warning("coverage Auto: dataset row read failed for %s", dataset_id, exc_info=True)
        return "transient", READ_FAILURE, None
    if row is None:
        # The access check ran first: a deletion between the two reads.
        return "refused", select_symbol_map(None, maps)[1], None
    parser_config = row.parser_config
    if not isinstance(parser_config, dict):
        # SQL NULL and "" already load as {}; anything else is stored text
        # that is not a JSON object (lab parity).
        return "config", CONFIG_UNREADABLE, None
    # R-10: a map directory that could not be listed leaves its domains unknown; that is a failed read, not
    # "no domain" (both lookups below read this one lexicon).
    lexicon = get_symbol_lexicon()
    if lexicon.listing_errors:
        logging.warning("coverage Auto: symbol map listing failed: %s", "; ".join(lexicon.listing_errors))
        return "transient", READ_FAILURE, None
    domains = known_symbol_domains(parser_config.get("symbol_domain"), lexicon)
    if not domains:
        try:
            metas = DocMetadataService.get_flatted_meta_by_kbs([dataset_id])
        except Exception:
            logging.warning("coverage Auto: domain meta read failed for %s", dataset_id, exc_info=True)
            return "transient", READ_FAILURE, None
        domains = known_symbol_domains(list((metas.get("domain") or {}).keys()), lexicon)
        # The meta read swallows a store outage (index_exist, an empty later
        # page, its outer except), so probe the store after every meta read,
        # whatever it found.
        try:
            settings.docStoreConn.health()
        except NotImplementedError:
            pass  # an unprobeable store is not a failure (it would poll forever)
        except Exception:
            logging.warning("coverage Auto: doc store probe failed for %s", dataset_id, exc_info=True)
            return "transient", READ_FAILURE, None
    symbol_map, reason = select_symbol_map(domains or None, maps)
    if symbol_map:
        return "ok", symbol_map, row
    return "refused", reason, None


def _settle_read(task: asyncio.Task) -> None:
    _COVERAGE_READS.discard(task)
    if task.cancelled():
        return
    exc = task.exception()  # retrieved even when no request awaits it any more
    if exc is not None:
        logging.warning("coverage read raised: %r", exc)


def _spawn_read(fn, *args) -> asyncio.Task:
    async def _run():
        async with _COVERAGE_READ_SLOTS:
            return await thread_pool_exec(fn, *args)

    task = asyncio.create_task(_run())
    _COVERAGE_READS.add(task)
    task.add_done_callback(_settle_read)
    return task


async def _offloop(fn, *args):
    """Run one blocking read off the loop. A cancelled request neither cancels
    the read nor waits for it on the loop thread."""
    return await asyncio.shield(_spawn_read(fn, *args))


async def _auto_resolution(tenant_id: str, dataset_id: str):
    """Join the in-flight U1 of (tenant_id, dataset_id), or start one."""
    key = (tenant_id, dataset_id)
    flight = _AUTO_FLIGHTS.get(key)
    if flight is None:
        flight = _spawn_read(_resolve_auto, dataset_id)
        _AUTO_FLIGHTS[key] = flight

        def _land(task, key=key):
            if _AUTO_FLIGHTS.get(key) is task:
                del _AUTO_FLIGHTS[key]

        flight.add_done_callback(_land)
    return await asyncio.shield(flight)


def _read_error(exc: BaseException):
    """A failed read outside U1: code 100, never ``server_error_response``
    (whose ``not_found`` -> 102 rule would end the web poll)."""
    return get_json_result(code=RetCode.EXCEPTION_ERROR, message=repr(exc))


def _job_answer(job: dict) -> dict:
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
    return out


def _configured_symbol_map_dirs() -> list[Path]:
    # R-10: every configured entry is listed, not probed with is_dir (False for a symlink loop or a missing path).
    return [Path(raw.strip()) for raw in os.environ.get("RAGFLOW_SYMBOL_MAP_PATHS", "").split(os.pathsep) if raw.strip()]


def _symbol_map_dirs() -> list[Path]:
    dirs = [Path(get_project_base_directory()) / "rag" / "res" / "symbol_maps"]
    dirs.append(Path("/config/symbol_maps"))
    dirs.extend(_configured_symbol_map_dirs())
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
    configured = set(_configured_symbol_map_dirs())
    for d in _symbol_map_dirs():
        # R-10: a directory that cannot be listed raises; glob read it as "no map". Only the built-in locations may
        # be absent: a configured one that is gone is a failed listing.
        try:
            files = list_symbol_map_files(d, missing_ok=d not in configured)
        except NotADirectoryError:
            if d in configured and d.is_file():
                continue  # a configured map file: this route lists directories only, as before
            raise
        for p in files:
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
        if not await _offloop(_coverage_access, dataset_id, tenant_id):
            return get_error_data_result(f"You don't own the dataset {dataset_id}.")
    except Exception as exc:
        logging.warning("coverage start: access read failed for %s", dataset_id, exc_info=True)
        return _read_error(exc)
    try:
        body = await request.get_json(silent=True) or {}
        symbol_map = str(body.get("symbol_map") or "").strip()
        if not symbol_map:
            # Default to the dataset's own domain (parser_config.symbol_domain
            # → per-document 'domain' meta field), read so that a failed read
            # is never taken for "no domain" (RC-237 (b)). The UI selector can
            # override per run. No resolved domain fails closed with an
            # actionable reason — never "probe every map".
            kind, value, kb, vocab_path = await _auto_resolution(tenant_id, dataset_id)
            if kind != "ok":
                return get_error_data_result(value)
            symbol_map = value
        else:
            try:
                kb = await _offloop(_read_dataset_row, dataset_id)
            except json.JSONDecodeError:
                return get_error_data_result(CONFIG_UNREADABLE)
            except Exception as exc:
                logging.warning("coverage start: dataset row read failed for %s", dataset_id, exc_info=True)
                return _read_error(exc)
            if kb is None:
                return get_error_data_result("Dataset not found.")
            maps = await _offloop(_available_symbol_maps)
            if symbol_map not in maps:
                return get_error_data_result(f"Unknown symbol_map '{symbol_map}'. Available: {sorted(maps)}")
            vocab_path = maps[symbol_map]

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
        job["task"] = asyncio.create_task(_run_coverage_job(key, kb, tenant_id, vocab_path))
        return get_json_result(data={"status": "running", "done": 0, "total": 0, "symbol_map": symbol_map})
    except Exception as exc:
        logging.exception("coverage start failed for %s", dataset_id)
        return _read_error(exc)


@manager.route("/datasets/<dataset_id>/coverage", methods=["GET"])  # noqa: F821
@login_required
@add_tenant_id_to_kwargs
async def get_coverage(dataset_id, tenant_id):
    """The caller's run of one map. Without ``symbol_map`` it is Auto: the map
    the dataset resolves to and that map's run, never another map's run
    (RC-233). Every answer the web polls on is code 0; a denial is 102
    (terminal) and a failed read is 100 (the poll keeps its last answer)."""
    try:
        if not await _offloop(_coverage_access, dataset_id, tenant_id):
            return get_error_data_result(f"You don't own the dataset {dataset_id}.")
    except Exception as exc:
        logging.warning("coverage read: access read failed for %s", dataset_id, exc_info=True)
        return _read_error(exc)
    try:
        symbol_map = str(request.args.get("symbol_map") or "").strip()
        if not symbol_map:
            kind, value, _row, _path = await _auto_resolution(tenant_id, dataset_id)
            if kind == "transient":
                return get_json_result(data={"status": "none", "auto_error": value, "auto_ready": False})
            if kind != "ok":
                return get_json_result(data={"status": "none", "auto_error": value})
            symbol_map = value
            job = _COVERAGE_JOBS.get((tenant_id, dataset_id, symbol_map))
            if not job:
                return get_json_result(data={"status": "none", "symbol_map": symbol_map})
            return get_json_result(data=_job_answer(job))
        job = _COVERAGE_JOBS.get((tenant_id, dataset_id, symbol_map))
        if not job:
            return get_json_result(data={"status": "none"})
        return get_json_result(data=_job_answer(job))
    except Exception as exc:
        logging.exception("coverage read failed for %s", dataset_id)
        return _read_error(exc)
