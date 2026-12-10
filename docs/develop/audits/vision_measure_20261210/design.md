# First measurement against `vision_rag_goal.md`: design r1 (2026-12-10)

r1 folds the sol r1 review (`review_design_sol_r1.md`, REVISE, F1-F9; the lead checked F1, F2, F5 and F8 at
`search.py:596-612`, `696-716`, `1208-1232`, `348-371`).

This design comes before any code (CLAUDE.md "Measurements start with a one-page design"). Decision B (handover 08w,
PLAN §8 "U3 lead rulings") puts this measurement after U15 and before U7-U9. The scope is the **current** lab system
only. Encoder candidates, compression candidates and the answer stage are out of scope.

## Hard facts (read-only, checked this session)

- **Collections** on qdrant-go, reached at `172.20.0.2:6333`, never localhost:6333. Counts by `vision_scope_kwd`:

  | dataset | page points | region points |
  |---|---|---|
  | TCM `415b04a6…` | 16,267 | 254,206 |
  | Psychology `119fa2d4…` | 1,470 | 1,695 |
  | music `fb3d6b9e…` | 1,192 | 2,911 |

  - Each collection has `vision_dense` and `vision_late` as 128-d MAX_SIM multivectors with HNSW off (`m=0`).
  - None has `vision_global` and none quantizes. Only the small `b6d5…` test collections quantize, and two of them
    carry a global vector.
- **Settings** (`fork_dataset_profile.vision_settings`, all three datasets):
  - `vision_search_stages` 2, `vision_candidate_k` 128, `vision_topk` 20;
  - `vision_token_pool` none, `vision_quantization` none, `vision_pool_strategy` auto (row mean for jina-v4,
    `vision_rag_goal.md`), `vision_pool_max_rows` 32;
  - RRF `k` 60, weights `0.25,0.10,0.65`;
  - encoder `jinaai/jina-embeddings-v4`.
- **Consequence:** the goal's "detail loss at storage" question does not apply to these three datasets, because none
  pools tokens or quantizes. The census above is the answer to that question.
- **Captured labels** (prod `/ragflow_data/evaluation/eval_citation_feedback.jsonl`, read-only):
  - 133 rows: 118 verdict `correct` carry `gold_citations`, and 15 are `wrong`.
  - 107 of the 118 carry a page, 55 of them with a region.
  - They cover 17 distinct questions in lab datasets: 14 music, 3 TCM. One more row is in dataset `476a19…`, which is
    not in the lab, and one has no dataset.
  - All 12 cited `doc_id`s exist in the lab under the same id.
  - The label page equals `position_int[0][0]`, the base Qdrant stores in `page_num_int`.
- **tcm-007:** "anchor recall 0.5" is `evidence_anchor_recall` (prod `test/benchmark/run_eval_inprocess.py:187-215`).
  It is the share of 2 anchors (doc `77c108b5…` p242, doc `a55fc4cc…` p264) among the **answer's cited** chunks.
  - It is an answer-stage number. The lab chat model is a stub, so the lab cannot reproduce it.
  - This design uses the two anchors only as retrieval labels and does not claim to compare with 0.5.
- **Runner:** the lab has a fork evaluation job (`internal/forkeval/jobs/runner.go`), which retrieves through
  `route.Shell.RetrieveLegs` (the probe pool) and scores against the dataset's gold set.
- **Precedent:** audit-local Python scripts exist under `docs/develop/audits/*/` (for example `go_applier_20261003/`).

## Claims, and the number that proves each

| # | Claim the goal asks for | Number | Labels needed |
|---|---|---|---|
| C1 | Stage 1 drops pages that exhaustive MaxSim would rank high ("Stage 1 recall") | **Fidelity@20:** the share of (c)'s top-20 pages present in (b)'s vision top-20; and **stage-1 survival:** the share of (c)'s top-20 present in the stage-1 128 candidates | none |
| C2 | The pooled vector alone is worse than the cascade | Fidelity@20 of (a) against (c), beside (b) against (c) | none |
| C3 | The cascade finds the pages users confirmed | Page recall@20 under (a), (b), (c) and fused (b+text) on the captured labels and the tcm-007 anchors | captured (control only) |
| C4 | The cascade finds "answer in a corner" pages | Page recall@20 under (a), (b), (c), fused | **corner gold set (operator)** |

The captured labels are a **control, not proof for C1** (F4b). They came from prod's chat path, which can rewrite the
query, override `vision_topk` and `vision_candidate_k` per chat, rerank vision candidates and backfill regions
(`dialog_service.py:1636-1735`). A cited page may also have arrived through the text or `page_sparse` lane alone. So C3
reads: **recovery of previously confirmed pages under fused retrieval**, nothing about stage 1.

**Cutoff and projection (F1), one rule for every variant:**
- Each variant returns **20 points**, the live `vision_topk`. Points are then projected to pages: a region point counts
  for its page (`doc_id`, `page_num_int`). Live (b) dedups by `candidate_key` after the cutoff and does not refill
  (`search.py:226-240`, `641-663`), so it can yield fewer than 20 pages. The others are projected the same way.
- **Fidelity@20** = |pages(b or a) ∩ pages(c)| / |pages(c)|, both sides from their 20 points. Ties at rank 20 are
  broken by point id.
- **Stage-1 survival** = the share of (c)'s top-20 **points** whose point id is among the stage-1 128 points (F9: a
  separate exact `vision_dense` top-128 query with the identical condition; `query_points` does not return the
  prefetch set). It is reported by point, not by page.

## Variants (all from one query embedding per question)

- **(a) pooled only:** MaxSim on `vision_dense` alone, limit 20.
- **(b) live cascade:** the live query shape, `vision_dense` prefetch at 128 → `vision_late` MaxSim, limit 20. It is
  reported twice: the vision lane alone, and fused with the text lanes through the real runtime path (`RetrieveLegs`
  or `/retrieval`).
- **(c) exhaustive:** MaxSim on `vision_late` over all points, with no prefetch. This is a full scan, so time one TCM
  query first and put every call under `timeout`. If a TCM call exceeds the bound, TCM C1/C2 are reported as
  **unavailable** (F6). A pages-only comparison, if run at all, runs every variant on pages only and is reported apart.
- Optional lanes M0 must record per dataset, and the run states as on or off (F3): `vision_score_threshold` (0.0 here),
  the `page_sparse` lane (`vision_sparse_mode` is set here, so it joins RRF in the fused path), the visual-graph
  neighbour append (`visual_graph_enabled`, `neighbor_k`), and the chat-only vision rerank (0.85 relative gate; not on
  `/retrieval` or eval).

## Controls

- One query encoding per question, shared by all variants: the lab's `vision_bundle.encode_visual_query`, not a
  re-implementation. M1 checks that two encodings of one question are identical; if not, the embedding is computed once
  and stored.
- **Cross-check reference (F5):** the live worker logs every vision candidate after dedup and before the neighbour
  append (`search.py:701-705`, "Vision vision candidate: key=… page=…"). On one query per dataset, (b) direct must
  match that logged list key for key and in order before any number counts. A mismatch stops the run. If the lines
  cannot be collected from the probe process, the run stops before M2 and goes back to the design.
- **The fused entry point is one:** `RetrieveLegs` through the forkeval evaluation job, with its parameters pinned
  (`EvalTopK`, default 10 at `fork_sidecar_config.go:167`, raised to 20 for this run if the config allows it, else
  reported at 10; threshold 0.0; weight 0.3).
- Results are scored by page identity and rank only, never by similarity. Vision similarity is rank-derived
  (`reference_vision_kb_retrieval_similarity_degenerate`). Vision payloads give the page by `page_num_int`; fused
  chunks give it by `positions[*][0]` (F8), and a chunk spanning pages counts for each page it spans.
- **Same condition as live (F2):** `available_int` ≥ 1; `must_not` on `vision_context_only_b`, on an existing
  `artifact_group_kind` and on an existing `navigation_kind_kwd` (`search.py:596-601`, `1208-1232`); no doc filter
  (the eval route sets none; M0 confirms `implicitScope`, `route.go:701-708`). The collections are the ones the live
  lane resolves (`search.py:283-306`); today there is no legacy tenant-wide vision collection in qdrant-go.
- Results are scoped to the lab corpus. Stage-1 loss depends on corpus size against `candidate_k`, so a TCM number does
  not transfer to other sizes. Nothing runs against prod Qdrant.

## Query sets

- **Q-F** (label-free, C1 and C2):
  - the 17 captured questions;
  - the 7 TCM eval questions (`vision_chat_eval_tcm.json`);
  - per dataset, about 20 questions written by the lead from page content, so that Psychology is covered. Write them
    before any run and freeze them in `inputs/`. No LLM generates questions (paid; D6).
- **Q-C** (C3, F4a): frozen as the distinct (`doc_id`, page) gold per (question, dataset) from the `correct` rows
  that carry a page and a lab dataset. Excluded and counted in the report: rows without a page (11), the row in
  `476a19…`, the row with no dataset, and the 15 `wrong` rows. The 2 tcm-007 anchors are a separate set.
- **Q-G** (C4): blocked on the operator item below.

## Units

| Unit | Job | Output | Failure state | Depends on |
|---|---|---|---|---|
| M0 | Enumerate the live vision lane for the eval route: the effective collections, doc scope, condition and threshold; the optional lanes of §Variants with their values per dataset; the encoder entry point; the forkeval evaluation job's parameters and how to start it; where the worker's INFO candidate lines land | `inputs/m0_enum.md` with file:line | The shape differs from §Variants: the design is amended first | — |
| M1 | Harness: audit-local script run in the lab app image (`--volumes-from api` for mounts, **plus** the api's networks `qdrant-go-private` and the encoder's egress, `compose.go-app.yml:46-51`, `80-82`; `python3 -B`), only reads. Preflight: qdrant-go reachable, encoder answers, encoding deterministic, the log reference collectable | `harness.py`, frozen `inputs/queries_*.json` | A preflight or the cross-check fails: stop before M2 | M0, design review |
| M2 | Runs: Q-F and Q-C on all three datasets | `res/*.jsonl` plus a summary table | A failed call (encoder, Qdrant, fused) is recorded per question and **left out of every denominator**, with its count reported. (c) over the bound: TCM C1/C2 unavailable (F6) | M1 |
| M3 | Report: the C1-C3 numbers with denominators and exclusions, confounders (open vision-path RC items), and the goal doc's "where the lab stands" update; ledger checkpoint | `report.md` | Partial M2: report only the datasets and claims with a complete run, name the rest as not measured | M2 |

## Operator item

A corner gold set: questions whose answer sits in a caption, a margin note or one part of a diagram, with the right
page labelled. Proposal: the lead drafts about 30 candidates per dataset from stored region points with small boxes
near the page edge (geometry from `position_int`), and the operator confirms or relabels them. This does not block
M0-M3.
