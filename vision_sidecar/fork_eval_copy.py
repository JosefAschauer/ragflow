"""The fork's evaluation scorer and symbol-map name resolution for the probe worker's pure frames (PROBE.md).

A reviewed copy, statement for statement, of functions whose modules cannot be imported in the lab runtime
(api/apps/restful_apis/evaluation_api.py and coverage_api.py construct the app at import: KeyError 'hosts' under
load_query_modules, recorded in wp9_mutation.md U3):
- evaluation_api.py (vendored, fork 22bb64331): `_gold_citations` (:66-88), `_normalized_title` (:91-96),
  `_doc_identity_match` (:99-129), `_chunk_docs` (:132-169), `_score_retrieval` (:192-304);
- coverage_api.py (vendored, fork 317a1ee02; the three functions as R-10's fc9848db9 left them):
  `_configured_symbol_map_dirs` (:249-251), `_symbol_map_dirs` (:254-264), `_available_symbol_maps` (:267-282).
No structural deviation. Namespace: `os`, `Path`, `get_project_base_directory`, `list_symbol_map_files` (the module's
own imports the copied functions read), nothing else. test_canonical_probe.py pins each vendored function's digest
and the copy's statements against it (the fork_embedding_check.py pattern), and the copy's answers against the
vendored functions (testdata/probe_compute_goldens.json).
"""
from __future__ import annotations

import os
from pathlib import Path

from common.file_utils import get_project_base_directory
from rag.utils.symbol_lexicon import list_symbol_map_files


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
