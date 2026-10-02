"""Proactive corpus-gap prober.

Answers "which knowledge is missing / not retrievable in this corpus?" WITHOUT
waiting for real user questions. Seeds probes from a domain vocabulary (a
symbol-map JSON: canonical concept names + aliases), fires each concept at the
live retrieval path, and buckets every concept by how well the corpus answers
it:

  absent   — no chunk retrieved at all               (likely a real content gap)
  weak     — chunks retrieved but below the score cut (present but hard to reach)
  covered  — a confident hit                          (fine)

It measures RETRIEVABILITY, not mere presence — a topic can sit in a PDF yet be
unreachable, and that is exactly what hurts RAG answers. Pair the "absent" list
(true gaps) with the "weak" list (chunking / embedding / phrasing problems).

Scoring is by LEXICAL GROUNDING, not by the similarity score: some KBs (notably
vision KBs) return a rank-artifact "similarity" that is identical across
queries, so an absolute-similarity cut is meaningless. Instead we fire the
concept as a query, retrieve top-k, and record the best rank at which a
retrieved chunk actually CONTAINS the concept (its name / an alias / its
glyph). A concept whose own vocabulary never surfaces in its own top-k results
is not retrievable, whatever the score says.

The reference of "what SHOULD be covered" is the vocabulary you pass in; without
one, missing-ness is undefined. The TCM symbol map (concept names + 1900+
aliases incl. Chinese) is a ready-made controlled vocabulary for that corpus.

Usage (host, talks to the RAGFlow API):
    RAGFLOW_BASE_URL=http://localhost:9380 RAGFLOW_API_KEY=... \
    python scripts/corpus_gap_probe.py \
        --dataset-id 415b04a6... \
        --vocab ~/rf/config/ragflow/symbol_maps/tcm.json \
        [--covered 0.55] [--weak 0.30] [--top-k 8] [--limit 0] \
        [--out gaps.json] [--html gaps.html]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from html import escape
from pathlib import Path

import httpx

from rag.utils.corpus_coverage import ground_rank as _ground_rank
from rag.utils.corpus_coverage import load_symbol_map_probes as load_probes
from rag.utils.corpus_coverage import load_symbol_map_vocabulary_gaps as load_vocab_gaps
from rag.utils.corpus_coverage import probe_queries


def retrieve_grounded(client: httpx.Client, base_url: str, api_key: str, dataset_id: str,
                      probe: dict, top_k: int, covered_rank: int, max_queries: int) -> dict:
    """OR across the concept's alias queries: fire the most-specific first and
    STOP as soon as one grounds at rank ≤ covered_rank (majority of covered
    concepts cost a single retrieval). Otherwise keep the best rank seen."""
    terms = probe["terms"]
    best_rank, best_term, best_q, best_branch = 0, "", "", ""
    branches: set[str] = set()
    for query in probe_queries(probe, max_queries):
        resp = client.post(
            f"{base_url}/api/v1/retrieval",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={"dataset_ids": [dataset_id], "question": query, "top_k": top_k,
                  "page_size": top_k, "similarity_threshold": 0.0},
        )
        resp.raise_for_status()
        chunks = (resp.json().get("data") or {}).get("chunks") or []
        rank, term, branch = _ground_rank(chunks, terms)
        if rank:
            branches.add(branch)
        if rank and (best_rank == 0 or rank < best_rank):
            best_rank, best_term, best_q, best_branch = rank, term, query, branch
        if best_rank and best_rank <= covered_rank:
            break  # covered — no need to try more aliases
    return {"best_rank": best_rank, "matched": best_term, "query": best_q,
            "branch": best_branch, "branches": sorted(branches)}


def render_html(dataset_id: str, buckets: dict[str, list[dict]], cfg: dict) -> str:
    def rows(items: list[dict], show_rank: bool) -> str:
        out = []
        for i in items:
            rank = i["best_rank"]
            rank_cell = f"<td>{rank if rank else '—'}</td>" if show_rank else ""
            matched = f"<td>{escape(i['matched'])}</td>" if show_rank else ""
            branch = f"<td>{escape(', '.join(i.get('branches') or []) or '—')}</td>" if show_rank else ""
            out.append(
                f"<tr><td>{escape(i['concept'])}</td><td>{escape(i['query'])}</td>{rank_cell}{matched}{branch}</tr>"
            )
        return "".join(out)
    total = sum(len(v) for v in buckets.values())
    def section(key: str, label: str, note: str, show_rank: bool = True) -> str:
        items = buckets[key]
        pct = (100 * len(items) / total) if total else 0
        head = "<th>Concept</th><th>Probe query</th>"
        if show_rank:
            head += "<th>Grounded @ rank</th><th>Matched term</th><th>Branch(es)</th>"
        return (
            f"<h2>{escape(label)} <span class='count'>{len(items)} / {total} ({pct:.0f}%)</span></h2>"
            f"<p class='note'>{escape(note)}</p>"
            f"<table><thead><tr>{head}</tr></thead>"
            f"<tbody>{rows(items, show_rank)}</tbody></table>"
        )
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Corpus gap probe</title>
<style>
:root {{ --bg:#fcfcfb; --fg:#0b0b0b; --dim:#52514e; --bd:#dddcd7; --card:#fff;
  --absent:#e34948; --weak:#eda100; --ok:#008300; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#1a1a19; --fg:#fff; --dim:#c3c2b7;
  --bd:#3a3a36; --card:#222221; --absent:#e66767; --weak:#c98500; --ok:#3a9d3a; }} }}
body {{ background:var(--bg); color:var(--fg); font:14px/1.5 -apple-system,Segoe UI,Roboto,sans-serif;
  margin:0; padding:24px; max-width:960px; }}
h1 {{ font-size:19px; margin:0 0 2px; }}
.sub {{ color:var(--dim); font-size:12.5px; margin-bottom:18px; }}
h2 {{ font-size:15px; margin:22px 0 2px; }}
h2 .count {{ color:var(--dim); font-weight:400; font-size:13px; }}
.note {{ color:var(--dim); font-size:12.5px; margin:0 0 8px; }}
table {{ border-collapse:collapse; width:100%; font-size:12.5px; margin-bottom:8px; }}
th,td {{ border:1px solid var(--bd); padding:4px 9px; text-align:left; }}
th {{ color:var(--dim); }}
td:nth-child(3),td:nth-child(4) {{ text-align:right; font-variant-numeric:tabular-nums; }}
</style></head><body>
<h1>Corpus gap probe</h1>
<div class="sub">dataset <code>{escape(dataset_id)}</code> · {total} concepts ·
grounded-covered @ rank&le;{cfg['covered_rank']} · top_k={cfg['top_k']} ·
generated {time.strftime('%Y-%m-%d %H:%M')}</div>
{section('absent', 'Absent — concept never grounded in top-k', 'The concept’s own terms appear in NONE of its top-k retrieved chunks: likely a real content gap (or notation-only, no prose).')}
{section('weak', 'Weak — grounded only at a low rank', 'The corpus contains the concept but surfaces it below the top matches: a chunking / embedding / phrasing reachability problem, not missing content.')}
{section('covered', 'Covered — grounded near the top', 'The concept’s terms appear in a top retrieved chunk; retrievable.', show_rank=True)}
</body></html>"""


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset-id", required=True)
    ap.add_argument("--vocab", required=True, type=Path)
    ap.add_argument("--base-url", default=os.environ.get("RAGFLOW_BASE_URL", "").rstrip("/"))
    ap.add_argument("--api-key", default=os.environ.get("RAGFLOW_API_KEY", ""))
    ap.add_argument("--covered-rank", type=int, default=3,
                    help="grounded at rank ≤ this = covered; grounded lower = weak; not grounded = absent")
    ap.add_argument("--top-k", type=int, default=10)
    ap.add_argument("--max-queries", type=int, default=0,
                    help="max equivalent forms probed per concept (0 = exhaustive OR across all forms)")
    ap.add_argument("--limit", type=int, default=0, help="probe only the first N concepts (0 = all)")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--html", type=Path)
    args = ap.parse_args()

    if not args.base_url or not args.api_key:
        sys.exit("Set RAGFLOW_BASE_URL and RAGFLOW_API_KEY (env or flags).")

    probes = load_probes(args.vocab)
    # Ambiguous surfaces resolve to no concept, so they can never be probed. Say so
    # up front: otherwise a concept only reachable by a dropped spelling reports as
    # a corpus gap, and no amount of ingestion would ever close it.
    vocab_gaps = load_vocab_gaps(args.vocab)
    if vocab_gaps:
        print(
            f"! {len(vocab_gaps)} unusable surface(s) in {args.vocab.name}: claimed by several "
            f"concepts, so they resolve to none. Fix the map, not the corpus.",
            file=sys.stderr,
        )
        for surface, owners in sorted(vocab_gaps.items()):
            print(f"    {surface!r} -> {list(owners)}", file=sys.stderr)
    if args.limit:
        probes = probes[: args.limit]
    print(f"Probing {len(probes)} concepts against dataset {args.dataset_id} …", file=sys.stderr)

    buckets: dict[str, list[dict]] = {"absent": [], "weak": [], "covered": []}
    with httpx.Client(timeout=60.0) as client:
        for i, probe in enumerate(probes):
            try:
                res = retrieve_grounded(client, args.base_url, args.api_key, args.dataset_id,
                                        probe, args.top_k, args.covered_rank, args.max_queries)
            except Exception as exc:
                print(f"  ! {probe['concept']}: {exc}", file=sys.stderr)
                res = {"best_rank": 0, "matched": "", "query": ""}
            row = {
                "concept": probe["concept"],
                "query": res["query"] or probe["queries"][0],
                "best_rank": res["best_rank"],
                "matched": res["matched"],
            }
            rank = res["best_rank"]
            if rank == 0:
                buckets["absent"].append(row)
            elif rank <= args.covered_rank:
                buckets["covered"].append(row)
            else:
                buckets["weak"].append(row)
            if (i + 1) % 25 == 0:
                print(f"  {i + 1}/{len(probes)}", file=sys.stderr)

    buckets["absent"].sort(key=lambda r: r["concept"])
    buckets["weak"].sort(key=lambda r: -r["best_rank"])   # worst (deepest) first
    buckets["covered"].sort(key=lambda r: r["best_rank"])

    total = len(probes)
    summary = {k: len(v) for k, v in buckets.items()}
    print(json.dumps({"dataset_id": args.dataset_id, "total": total, "summary": summary}, indent=2))
    print(
        f"\nabsent {summary['absent']}/{total} · weak {summary['weak']}/{total} · covered {summary['covered']}/{total}",
        file=sys.stderr,
    )

    cfg = {"covered_rank": args.covered_rank, "top_k": args.top_k}
    report = {
        "dataset_id": args.dataset_id,
        "vocab": str(args.vocab),
        "config": cfg,
        "total": total,
        "summary": summary,
        "buckets": buckets,
        "vocabulary_gaps": {surface: list(owners) for surface, owners in sorted(vocab_gaps.items())},
    }
    if args.out:
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Wrote {args.out}", file=sys.stderr)
    if args.html:
        args.html.write_text(render_html(args.dataset_id, buckets, cfg), encoding="utf-8")
        print(f"Wrote {args.html}", file=sys.stderr)


if __name__ == "__main__":
    main()
