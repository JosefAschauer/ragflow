# First measurement against `vision_rag_goal.md`: design r2 (2026-12-10)

r1 folds the sol r1 review (`review_design_sol_r1.md`, REVISE, F1-F9; the lead checked F1, F2, F5 and F8 at
`search.py:596-612`, `696-716`, `1208-1232`, `348-371`).

r2 folds M0 (`inputs/m0_enum.md`, verdict "shape differs"):
- X1: the worker's INFO candidate lines are neither emitted nor collectable, so the F5 reference becomes R-a.
- X2: the eval job returns no page list and the lab eval store is empty, so the fused entry point becomes E-a,
  `/retrieval`.
- X3: `EvalTopK` is a template value. The eval job is no longer used.

The r2 text also folds the round-2 sol review (`review_m0_r2_sol.md`: Codex REVISE, Claude reviewer ACCEPT WITH FIXES,
F1-F8; the lead checked F1, F5, F6 and F8 in source). That review used the cap: there is no third round, and the
remaining risks below bind M1.

- **Remaining risks:**
  - Live-lane equivalence cannot be observed (worker output goes to /dev/null), so R-a proves fixed-input
    equivalence only.
  - Live and harness encoding are equal by construction, not by observation.
  - A region spanning pages counts by `page_num_int` in (b) and by `positions` in the fused path (r1 F8, accepted).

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
- **Settings** (`fork_dataset_profile.parser_config`, the route's only config source, M0 §2; all three datasets):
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
- **Runner (M0 X2, X3):** the lab's fork evaluation job (`internal/forkeval/jobs/runner.go`) retrieves through
  `route.Shell.RetrieveLegs`, but this measurement does not use it:
  - it runs only gold cases with citations, and the lab eval store holds none;
  - it returns scores and five `top_docs` labels, not pages;
  - its knn depth is `top_k` = `EvalTopK` = 10, with a backend text window of 70; changing `EvalTopK` is a template
    change plus a recreate.
- **Optional lanes (M0 §2):**
  - `page_sparse` (SPLADE, top 24) is configured on all three datasets and joins RRF only. Whether it loads in the
    worker is UNVERIFIED.
  - TCM has `visual_graph_enabled` true with `neighbor_k` 2, but is inert: 0 relation rows in
    `ragflow_{tenant}`.
  - The chat-only vision rerank is off on `/retrieval`.
  - Grounding is on and does not reorder.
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
  reported twice: the vision lane alone, and fused with the text lanes through the real runtime path, `/retrieval`
  (E-a below).
- **(c) exhaustive:** MaxSim on `vision_late` over all points, with no prefetch. This is a full scan, so time one TCM
  query first and put every call under `timeout`. If a TCM call exceeds the bound, TCM C1/C2 are reported as
  **unavailable** (F6). A pages-only comparison, if run at all, runs every variant on pages only and is reported apart.
- Optional lanes, as M0 recorded them (F3). The run states each one as on or off:
  - `vision_score_threshold` is 0.0, so no threshold is set.
  - `page_sparse` joins RRF in the fused path only. Preflight needs positive evidence that it loaded; without that it
    is recorded as "unknown", not "off". A missing `page_sparse` label proves nothing, because merged keys carry the
    `vision` or `vision+text` label (r2 review F3, `search.py:2652-2684`).
  - The visual-graph neighbour append is enabled on TCM but inert; preflight re-counts the relation rows. If any
    exist, the run stops and the design is amended, because R-a's list would then carry appended neighbours.
  - The chat-only vision rerank is off on `/retrieval`.

## Controls

- **One query encoding per question, shared by all variants.**
  - It comes from the lab's own model object, `HuggingFaceVisionRetrieval.encode_visual_query`, which goes through the
    remote runtime at `http://model-egress:18080` (M0 §3). It is not a re-implementation.
  - It is never called through `LLMBundle`, which writes token usage to MySQL.
  - M1 checks that two encodings of one question are identical. If they are not, the embedding is computed once and
    stored.
- **Cross-check reference (F5, M0 X1), R-a:**
  - The live worker's candidate log reaches no one. The reference is therefore the vendored
    `Dealer._vision_branch_candidates` itself, run in a sibling process: a throwaway lab-app-image container with
    the same mounts and networks as M1.
  - It gets the real Qdrant, the dataset's stored `parser_config`, the owner's scope (`doc_ids` None) and an encoder
    double that returns the stored embedding.
  - **Substitutions (r2 review F2), each listed in the report:**
    - the encoder: a double returning the stored embedding, so R-a never tests live encoding;
    - the Qdrant path: direct, not through the Go gateway (`gateway.go:144-206`);
    - the kb rows and `get_vision_generations`: read from MySQL, not from the frame adapters
      (`canonical_query.py:531-559`);
    - `sparse_model=None` (F4): the sparse path can call `update_collection` (`qdrant_conn.py:887-896`), and
      `page_sparse` does not enter the vision list.
  - R-a records its effective inputs (collections, condition, `topk` and `candidate_k`, generation) beside the
    harness's. The claim is "**fixed-input** equivalence of the harness to the vendored lane code", not equivalence
    to the live worker.
  - Its returned list is post-dedup. With neighbours inert, it is also the pre-neighbour list.
  - On one query per dataset, (b) direct must match it key for key and in order before any number counts. A mismatch
    stops the run.
  - The report states that the reference is the same code in a sibling process, not the live worker.
  - If M1 cannot construct the vendored Dealer outside a worker without editing `vision_sidecar/`, the run stops
    before M2 and goes back to the design. No change to `vision_sidecar/` or to the Go stderr grammar is allowed for
    this measurement.
- **Live-consistency check (R-b, necessary, not sufficient):** in one `/retrieval` answer per dataset, the chunks
  with a vision payload must each map to a (`doc_id`, page) or `source_chunk_ids` entry in (b)'s list. A missing one
  stops the run.
  - **No order clause (r2 review F1):** RRF lets a vision rank-2 candidate that also has a text hit outrank vision
    rank 1 (`search.py:1429-1444`).
  - Zero vision chunks is **inconclusive**, not a pass.
  - Whether Go's result decode keeps `source_branch` and `positions` is a preflight item. If it does not, R-b is
    recorded as unavailable and R-a alone gates.
- **The fused entry point is one, E-a:** `POST /api/v1/retrieval` (the query pool) as the dataset owner, with these
  parameters pinned:
  - `dataset_ids [kb]`, `page 1`, `page_size 20`;
  - `top_k` absent (the route default, 1024);
  - `similarity_threshold 0.0`, `vector_similarity_weight 0.3`;
  - no `rerank_id`, no `doc_ids`.

  It applies `retrieval_by_children` (inert today: 0 `mom_id` points in all three datasets, r2 review F7; re-counted
  in preflight) and no symbol legs. The text window is `max(30, ceil(64/20)*20)` = 70 (`search.py:2742-2743`), and the
  knn depth is 1024. The report names it as the interactive path, not the eval job (M0 §4 and its addendum).
- **Filter placement (r2 review F6):** live (b) attaches the condition to the prefetch only
  (`qdrant_conn.py:791-822`). The single-stage (a) and (c) attach it to their only query.
- Results are scored by page identity and rank only, never by similarity. Vision similarity is rank-derived
  (`reference_vision_kb_retrieval_similarity_degenerate`). Vision payloads give the page by `page_num_int`; fused
  chunks give it by `positions[*][0]` (F8), and a chunk spanning pages counts for each page it spans.
- **Same condition as live (F2), as built (M0 §1):**
  - `available_int` is `must_not range(lt 1)`, which also admits points without the field;
  - `must_not vision_context_only_b == true`;
  - `IsEmpty` on `artifact_group_kind` and on `navigation_kind_kwd`;
  - `kb_id MatchAny [kb]`;
  - no `doc_id`: the owner's scope is nil, because every document is valid and readable (`route.go:761-786`).
  - The harness also applies the post-limit re-check (`qdrant_conn.py:1683-1699`) and counts anything it drops.
  - The collections are the ones the live lane resolves (`search.py:283-306`): the per-KB generation-0 name, then the
    legacy `ragflow_{tenant}_vision`, which does not exist in qdrant-go today. Preflight re-lists them.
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
| M1 | Harness: audit-local script run in a throwaway lab-app-image container (`--volumes-from api` for mounts, **plus** the api's networks `qdrant-go-private` and the encoder's egress, `compose.go-app.yml:46-51`, `80-82`; `python3 -B`), only reads: no `LLMBundle`, no lab-state write. Preflight: <ul><li>qdrant-go is reachable and the collections are re-listed;</li><li>the encoder answers through the model object;</li><li>encoding is deterministic;</li><li>the relation rows are still 0;</li><li>`page_sparse` loads or is recorded off;</li><li>R-a constructs;</li><li>one `/retrieval` per dataset as the owner is non-empty;</li><li>the `mom_id` count is still 0;</li><li>the `/retrieval` result keeps `source_branch` and `positions`;</li><li>R-a and R-b pass on one query per dataset.</li></ul> | `harness.py`, frozen `inputs/queries_*.json` | A preflight or the cross-check fails: stop before M2 | M0, design review |
| M2 | Runs: Q-F and Q-C on all three datasets | `res/*.jsonl` plus a summary table | A failed call (encoder, Qdrant, fused) is recorded per question and **left out of every denominator**, with its count reported. (c) over the bound: TCM C1/C2 unavailable (F6) | M1 |
| M3 | Report: the C1-C3 numbers with denominators and exclusions, confounders (open vision-path RC items), and the goal doc's "where the lab stands" update; ledger checkpoint | `report.md` | Partial M2: report only the datasets and claims with a complete run, name the rest as not measured | M2 |

## Operator item

A corner gold set: questions whose answer sits in a caption, a margin note or one part of a diagram, with the right
page labelled. Proposal: the lead drafts about 30 candidates per dataset from stored region points with small boxes
near the page edge (geometry from `position_int`), and the operator confirms or relabels them. This does not block
M0-M3.
