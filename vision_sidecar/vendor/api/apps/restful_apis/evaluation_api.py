"""Dataset-canvas retrieval evaluation over a dataset's live gold set.

Each run reads `gold_set_service.get_gold_set(dataset_id)` LIVE so newly
captured correctness flags are always honored (no stale snapshot). For each
gold case, retrieval checks
  whether the gold-citation documents surface in the top-k (recall/precision/
  MRR); flagged-wrong documents that rank high are reported as false positives.
  This mode requires an explicit ``question`` and reports/skips turns-only
  cases because context-free retrieval cannot evaluate a referential final turn.

Managed gold cases are authored here (GET/PUT). Runs are in-process async jobs
(same pattern as the coverage probe) started with POST and polled with GET.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time

from quart import request

from api.apps import login_required
from api.apps.restful_apis.chunk_api import _resolve_kb_embedding_model_config
from api.db.services import abstain_eval_service
from api.db.services import artifact_gold_service
from api.db.services.gold_set_service import get_gold_set, read_managed_cases, write_managed_cases
from api.db.services.knowledgebase_service import KnowledgebaseService
from api.db.services.llm_service import LLMBundle
from api.db.services.vision_pipeline import _expand_query_with_symbols, detect_symbol_domains
from api.utils.api_utils import (
    add_tenant_id_to_kwargs,
    get_error_data_result,
    get_json_result,
    get_request_json,
    prune_finished_jobs,
    server_error_response,
)
from common import settings

try:
    from rag.app.tag import label_question
except Exception:  # pragma: no cover
    label_question = None

EVAL_TOP_K = int(os.environ.get("EVAL_TOP_K", "10"))
EVAL_CONCURRENCY = int(os.environ.get("EVAL_CONCURRENCY", "4"))
# Finished jobs (and their result payloads) are dropped after this long.
EVAL_JOB_TTL_SECONDS = int(os.environ.get("EVAL_JOB_TTL_SECONDS", "3600"))

# key = (tenant_id, dataset_id, mode)
_EVAL_JOBS: dict[tuple[str, str, str], dict] = {}


def _gold_docs(case: dict, key: str) -> set[str]:
    """Doc identifiers (name or id, lowercased) for a case's positives/negatives."""
    out: set[str] = set()
    for g in case.get(key) or []:
        doc = str((g or {}).get("doc") or "").strip().lower()
        if doc:
            out.add(doc)
    return out


def _gold_citations(case: dict, key: str) -> list[tuple[str, int | None, str]]:
    """(doc, page) pairs as the labeler recorded them.

    Captured verdicts carry the page whenever the cited chunk had one
    (`eval_feedback_service`), so the gold set has been page-precise all along —
    only the scorer was not, and "retrieved the right 200-page book" is a much
    lower bar than "retrieved the cited page"."""
    out: list[tuple[str, int | None, str]] = []
    for g in case.get(key) or []:
        doc = str((g or {}).get("doc") or "").strip().lower()
        if not doc:
            continue
        raw = (g or {}).get("page")
        try:
            page = int(raw) if raw is not None else None
        except (TypeError, ValueError):
            page = None
        out.append((doc, page, str((g or {}).get("region") or "").strip().lower()))
    # Dedup on the NORMALISED tuple. The callers dedup raw dicts, so
    # "Chopin.pdf" beside "chopin.pdf" for the same page survives them both and
    # would inflate the denominator while the numerator (a set of these tuples)
    # could never reach it — capping a perfect retrieval at 0.5.
    return list(dict.fromkeys(out))


def _normalized_title(name: str) -> str:
    """Filename → comparable title: lowercase, extension off, alnum only."""
    import re as _re

    stem = name.rsplit(".", 1)[0] if "." in name else name
    return _re.sub(r"[^a-z0-9]+", "", stem.lower())


def _doc_identity_match(gold: str, name: str, doc_id: str) -> bool:
    """Tolerant doc identity: exact id/name, or normalized-title prefix.

    Captured gold cases store the chat's DISPLAY name ("Neurobiology of
    Acupuncture.pdf") while the store's docnm_kwd is the library filename
    ("neurobiology of acupuncture_ in - zeng, bai-yun.pdf", often
    truncated) — exact equality scored a rank-1 hit as 0% recall (live,
    2026-07-18). Prefix works both ways because either side may be the
    truncated one.
    """
    if not gold:
        return False
    if gold == name or gold == doc_id:
        return True

    def _title_forms(value: str) -> list[str]:
        # Library filenames follow "title - author.pdf" (titles may be
        # truncated); comparing with the author segment attached defeats a
        # prefix match, so both the full name and the pre-" - " title part
        # participate. Structural filename convention, not content parsing.
        stem = value.rsplit(".", 1)[0] if "." in value else value
        forms = [stem]
        if " - " in stem:
            forms.append(stem.rsplit(" - ", 1)[0])
        return [n for n in (_normalized_title(f) for f in forms) if n]

    for gold_norm in _title_forms(gold):
        for name_norm in _title_forms(name):
            if name_norm.startswith(gold_norm) or gold_norm.startswith(name_norm):
                return True
    return False


def _chunk_docs(chunks: list[dict]) -> list[dict]:
    """Per-chunk identity: display label + both raw identifiers."""
    docs: list[dict] = []
    for c in chunks:
        name = str(c.get("docnm_kwd") or c.get("document_name") or "").strip().lower()
        did = str(c.get("doc_id") or c.get("document_id") or "").strip().lower()
        # A chunk covers EVERY page in its positions — text routinely runs across
        # a page break and a merged table can span more — so keep the whole set
        # and let a citation recorded against any one of them match.
        #
        # Read the names the RETRIEVER returns, not the ones the doc store
        # holds: retrieval yields `page_num` (plus `positions`, whose first
        # element is the page), while the raw payload field is `page_num_int`.
        # `eval_feedback_service._chunk_page` already reads all of them —
        # matching on the store's name alone silently found no pages at all and
        # scored a rank-1 hit on the cited page as a miss.
        pages: set[int] = set()
        for key in ("page_num", "page_num_int", "page"):
            raw = c.get(key)
            # A scalar here used to raise TypeError, which the runner turned
            # into an `error` row that every mean then excluded — a silently
            # shrinking denominator. A string would mis-parse per character.
            values = raw if isinstance(raw, (list, tuple, set)) else ([raw] if raw is not None else [])
            for value in values:
                try:
                    pages.add(int(value))
                except (TypeError, ValueError):
                    continue
        if not pages:
            for position in c.get("positions") or []:
                if isinstance(position, (list, tuple)) and position:
                    try:
                        pages.add(int(position[0]))
                    except (TypeError, ValueError):
                        continue
        region = str(c.get("image_id") or c.get("img_id") or "").strip().lower()
        docs.append({"label": name or did, "name": name, "doc_id": did, "pages": sorted(pages), "region": region})
    return docs


async def _retrieve(question: str, embd_mdl, tenant_ids, kb_ids, kbs, symbol_domains=None) -> list[dict]:
    """Mirror the chat retrieval path: fused text+vision (Dealer resolves the
    vision branch from the KB's parser_config on its own) plus the symbol-map
    contract legs (query expansion + equal-weight aliases). No reranker: this
    eval scores first-stage retrieval."""
    if symbol_domains:
        question = _expand_query_with_symbols(question, domains=symbol_domains)
    rank_feature = None
    if label_question is not None:
        try:
            rank_feature = label_question(question, kbs)
        except Exception:
            rank_feature = None
    ranks = await settings.retriever.retrieval(
        question, embd_mdl, tenant_ids, kb_ids, 1, EVAL_TOP_K, 0.0, 0.3, EVAL_TOP_K, None,
        rerank_mdl=None, highlight=False, rank_feature=rank_feature, symbol_domains=symbol_domains,
    )
    return ranks.get("chunks") or []


def _score_retrieval(case: dict, retrieved_docs: list[dict]) -> dict:
    """Score one case at three nested granularities.

    A confirmed citation names the document, the page, and — for vision
    evidence — the crop, because the labeler's verdict covers the crop and its
    text together. Scoring only the document asks "did we retrieve the right
    book", which on a 200-page volume is nearly free and lets several citations
    into one book resolve on a single chunk.

    The three numbers are a LADDER by construction: region ⊆ page ⊆ doc. A
    matched crop also satisfies the page tier (it is the same evidence, known
    more precisely), so `recall` can never exceed `page_recall`, and every tier
    divides by the same citation count so the three stay comparable.

    Matching tolerates spans: a chunk covering pages 81-82 satisfies a citation
    recorded against either. Where evidence cannot be judged at a tier — a chunk
    carrying no page, or none carrying a crop — it is counted and reported
    rather than guessed in either direction.
    """
    positives = _gold_citations(case, "gold_citations")
    negatives = _gold_citations(case, "negatives")

    def _identity(gold, doc):
        return _doc_identity_match(gold[0], doc["name"], doc["doc_id"])

    def _page_ok(gold, doc):
        _doc_name, page, _region = gold
        if page is None:
            return True
        return bool(doc.get("pages")) and page in doc["pages"]

    def _region_ok(gold, doc):
        return bool(gold[2]) and gold[2] == doc.get("region")

    region_sat: set = set()
    page_sat: set = set()
    doc_sat: set = set()
    finest_positions: dict = {}
    unpaged_docs: set[int] = set()
    unregioned: set = set()

    for position, doc in enumerate(retrieved_docs):
        for gold in positives:
            if not _identity(gold, doc):
                continue
            doc_sat.add(gold)
            page_hit = _page_ok(gold, doc)
            region_hit = _region_ok(gold, doc)
            if gold[1] is not None and not doc.get("pages"):
                unpaged_docs.add(position)
            if gold[2] and not doc.get("region"):
                # The retrieved chunk carries no crop id at all, so the region
                # tier cannot judge it either way. Reported, never guessed:
                # a chunk's img_id differs by retrieval branch and page/block
                # units get fresh ids, so silence here is not disagreement.
                unregioned.add(gold)
            if region_hit:
                region_sat.add(gold)
            # A matched crop IS the cited page, known more precisely — without
            # this the tiers stop nesting and `recall` can exceed `page_recall`.
            if page_hit or region_hit:
                page_sat.add(gold)
            satisfied = region_hit if gold[2] else (page_hit if gold[1] is not None else True)
            if satisfied and gold not in finest_positions:
                finest_positions[gold] = position

    total = len(positives)

    def _satisfied_at_its_own_precision(gold) -> bool:
        """Each citation is judged at the granularity the labeler gave it — a
        text citation is never held to a crop it never had, and a confirmed
        crop is not satisfied by unrelated text sharing its page."""
        if gold[2]:
            return gold in region_sat
        if gold[1] is not None:
            return gold in page_sat
        return gold in doc_sat

    finest = sum(1 for gold in positives if _satisfied_at_its_own_precision(gold))
    hit_positions = sorted(set(finest_positions.values()))

    def _fp(gold, doc):
        """A negative is a false positive only where it can be JUDGED — an
        unjudgeable tier is not evidence of a wrong hit."""
        if not _identity(gold, doc):
            return False
        if gold[2]:
            return _region_ok(gold, doc)
        if gold[1] is None:
            return True
        return bool(doc.get("pages")) and gold[1] in doc["pages"]

    return {
        "question": case["question"],
        "gold": sorted(
            f"{doc}@{region}" if region else (f"{doc}#{page}" if page is not None else doc)
            for doc, page, region in positives
        ),
        "recall": (finest / total) if total else None,
        "page_recall": (len(page_sat) / total) if total else None,
        "doc_recall": (len(doc_sat) / total) if total else None,
        "precision": (len(hit_positions) / len(retrieved_docs)) if retrieved_docs and total else None,
        "mrr": (1.0 / (hit_positions[0] + 1)) if hit_positions else (0.0 if total else None),
        "gold_granularity": {
            "region": sum(1 for _d, _p, region in positives if region),
            "page": sum(1 for _d, page, region in positives if page is not None and not region),
            "doc": sum(1 for _d, page, region in positives if page is None and not region),
        },
        "retrieved_without_pages": len(unpaged_docs),
        "gold_region_unjudgeable": len(unregioned - region_sat),
        "false_positives": sorted({gold[0] for gold in negatives for doc in retrieved_docs if _fp(gold, doc)}),
        "top_docs": [d["label"] for d in retrieved_docs[:5]],
    }


async def _run_retrieval_eval(key, kb):
    job = _EVAL_JOBS[key]
    try:
        positive_cases = [c for c in get_gold_set(kb.id) if c.get("gold_citations")]
        cases = [c for c in positive_cases if str(c.get("question") or "").strip()]
        skipped_multi_turn = len(positive_cases) - len(cases)
        job["total"] = len(cases)
        if not cases:
            note = "No gold cases with positive citations yet."
            if skipped_multi_turn:
                note = (
                    f"Skipped {skipped_multi_turn} multi-turn gold case(s) without an explicit question; "
                    "retrieval mode cannot evaluate them without conversation context."
                )
            job["result"] = {"summary": {"n": 0}, "cases": [], "note": note}
            job["status"] = "done"
            return
        embd_mdl = LLMBundle(kb.tenant_id, _resolve_kb_embedding_model_config(kb))
        symbol_domains = detect_symbol_domains([kb.id])
        sem = asyncio.Semaphore(EVAL_CONCURRENCY)
        rows: list[dict] = []
        done = 0

        async def one(case):
            nonlocal done
            question = str(case.get("question") or "").strip()
            async with sem:
                try:
                    chunks = await _retrieve(question, embd_mdl, [kb.tenant_id], [kb.id], [kb], symbol_domains)
                    row = _score_retrieval(case, _chunk_docs(chunks))
                except Exception as exc:
                    row = {"question": question, "error": str(exc)}
            rows.append(row)
            done += 1
            job["done"] = done

        await asyncio.gather(*(one(c) for c in cases))
        recs = [r["recall"] for r in rows if isinstance(r.get("recall"), (int, float))]
        page_recs = [r["page_recall"] for r in rows if isinstance(r.get("page_recall"), (int, float))]
        doc_recs = [r["doc_recall"] for r in rows if isinstance(r.get("doc_recall"), (int, float))]
        mrrs = [r["mrr"] for r in rows if isinstance(r.get("mrr"), (int, float))]
        job["result"] = {
            "summary": {
                "n": len(rows),
                "mean_recall": round(sum(recs) / len(recs), 3) if recs else None,
                "mean_page_recall": round(sum(page_recs) / len(page_recs), 3) if page_recs else None,
                "mean_doc_recall": round(sum(doc_recs) / len(doc_recs), 3) if doc_recs else None,
                "mean_mrr": round(sum(mrrs) / len(mrrs), 3) if mrrs else None,
                "cases_with_false_positive": sum(1 for r in rows if r.get("false_positives")),
            },
            "cases": sorted(rows, key=lambda r: (r.get("recall") if r.get("recall") is not None else 1)),
        }
        if skipped_multi_turn:
            job["result"]["note"] = (
                f"Skipped {skipped_multi_turn} multi-turn gold case(s) without an explicit question; "
                "retrieval mode cannot evaluate them without conversation context."
            )
        job["status"] = "done"
    except Exception as exc:
        logging.exception("retrieval eval failed")
        job["status"] = "error"
        job["error"] = str(exc)
    finally:
        job["finished_at"] = time.time()


@manager.route("/datasets/<dataset_id>/gold_cases", methods=["GET"])  # noqa: F821
@login_required
@add_tenant_id_to_kwargs
def list_gold_cases(dataset_id, tenant_id):
    try:
        if not KnowledgebaseService.accessible(kb_id=dataset_id, user_id=tenant_id):
            return get_error_data_result(f"You don't own the dataset {dataset_id}.")
        return get_json_result(data={
            "managed": read_managed_cases(dataset_id),
            "gold_set": get_gold_set(dataset_id),  # live union (managed + captured)
        })
    except Exception as exc:
        return server_error_response(exc)


@manager.route("/datasets/<dataset_id>/gold_cases", methods=["PUT"])  # noqa: F821
@login_required
@add_tenant_id_to_kwargs
async def put_gold_cases(dataset_id, tenant_id):
    try:
        if not KnowledgebaseService.accessible(kb_id=dataset_id, user_id=tenant_id):
            return get_error_data_result(f"You don't own the dataset {dataset_id}.")
        req = await get_request_json()
        cases = req.get("cases")
        if not isinstance(cases, list):
            return get_error_data_result("`cases` must be a list")
        write_managed_cases(dataset_id, cases)
        return get_json_result(data={"managed": read_managed_cases(dataset_id)})
    except Exception as exc:
        return server_error_response(exc)


@manager.route("/datasets/<dataset_id>/abstain_eval", methods=["GET"])  # noqa: F821
@login_required
@add_tenant_id_to_kwargs
def get_abstain_eval(dataset_id, tenant_id):
    """RFC §10 P2-4b — abstain-adjudication gold summary + the latest stored A/B (replay).
    Read-only and NAMESPACED: it serves ONLY the abstain-candidate gold store + A/B result
    (`artifact_gold_service` / `abstain_eval_service`), never the retrieval/citation gold set,
    and never mutates KB state. Producing an A/B run is the offline `run_abstain_ab.py` step."""
    try:
        if not KnowledgebaseService.accessible(kb_id=dataset_id, user_id=tenant_id):
            return get_error_data_result(f"You don't own the dataset {dataset_id}.")
        return get_json_result(data={
            "summary": artifact_gold_service.gold_summary(dataset_id),
            "ab_result": abstain_eval_service.read_ab_result(dataset_id),
        })
    except Exception as exc:
        return server_error_response(exc)


@manager.route("/datasets/<dataset_id>/evaluation", methods=["POST"])  # noqa: F821
@login_required
@add_tenant_id_to_kwargs
async def start_evaluation(dataset_id, tenant_id):
    try:
        if not KnowledgebaseService.accessible(kb_id=dataset_id, user_id=tenant_id):
            return get_error_data_result(f"You don't own the dataset {dataset_id}.")
        ok, kb = KnowledgebaseService.get_by_id(dataset_id)
        if not ok:
            return get_error_data_result("Dataset not found.")
        req = await get_request_json()
        mode = str(req.get("mode") or "retrieval").strip()
        if mode != "retrieval":
            return get_error_data_result("Only mode='retrieval' is available so far.")
        key = (tenant_id, dataset_id, mode)
        prune_finished_jobs(_EVAL_JOBS, EVAL_JOB_TTL_SECONDS)
        existing = _EVAL_JOBS.get(key)
        if existing and existing.get("status") == "running":
            return get_json_result(data={"status": "running", "done": existing.get("done", 0), "total": existing.get("total", 0)})
        job = {"status": "running", "done": 0, "total": 0, "mode": mode, "started_at": time.time()}
        _EVAL_JOBS[key] = job
        # Keep a strong reference: the event loop only holds tasks weakly, and a
        # fire-and-forget task can be garbage-collected mid-run.
        job["task"] = asyncio.create_task(_run_retrieval_eval(key, kb))
        return get_json_result(data={"status": "running", "done": 0, "total": 0})
    except Exception as exc:
        return server_error_response(exc)


@manager.route("/datasets/<dataset_id>/evaluation", methods=["GET"])  # noqa: F821
@login_required
@add_tenant_id_to_kwargs
def get_evaluation(dataset_id, tenant_id):
    try:
        mode = str(request.args.get("mode") or "retrieval").strip()
        job = _EVAL_JOBS.get((tenant_id, dataset_id, mode))
        if not job:
            return get_json_result(data={"status": "none"})
        out = {k: job.get(k) for k in ("status", "done", "total", "mode", "started_at", "finished_at")}
        if job["status"] == "done":
            out.update(job["result"])
        elif job["status"] == "error":
            out["error"] = job.get("error")
        return get_json_result(data=out)
    except Exception as exc:
        return server_error_response(exc)
