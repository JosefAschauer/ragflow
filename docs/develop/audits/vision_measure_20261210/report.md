# M3 report: first measurement against `vision_rag_goal.md` (2026-12-10)

Unit M3 of `design.md` r2. Inputs: the M1 freeze (`2068594e40`), preflight PASS at 18:43Z (`res/preflight.json`),
and the M2 run at 18:45Z (`res/runs.jsonl`, `res/summary.json`, commit `7c72f52fa4`). The lab did not change between
preflight and run: no deploy, re-index or recreate (the app containers had been up for about an hour). The run only
read: qdrant-go read requests (`refused_requests` empty), the encoder, `/retrieval` as the owner, and SELECTs.
Review: codex-code-reviewer TIER regular (`review_m3_report_sol.md`), ACCEPT WITH FIXES; fixes #1-#5 and NITs #6-#9
folded.

## Result

**Stage 1 is the bottleneck of the live vision cascade on TCM and music, not on Psychology.** On TCM and music, the
live cascade (b) keeps about a third of the pages that exhaustive MaxSim (c) ranks in its top 20, and about a
quarter of (c)'s points survive stage 1. On Psychology (3,165 points) it keeps about 80 %.

- **C1 (stage-1 recall):** measured on all three datasets.
- **C2 (pooled alone vs cascade):** measured. The cascade is better than the pooled vector alone everywhere, but
  both are far from (c) on TCM and music.
- **C3 (captured labels, control only):** measured on music (n=11) and TCM (n=3). Psychology has no captured
  label.
- **C4 (corner gold set):** not measured. Blocked on the operator item.

## Run facts

| | TCM | music | Psychology |
|---|---|---|---|
| questions (Q-F) | 30 | 33 | 20 |
| failed calls, left out of every denominator | 0 | 0 | 0 |
| points dropped by the post-limit re-check, (a)/(b)/(c) | 0/0/0 | 0/0/0 | 0/0/0 |
| ties at rank 20 (`tie_at_cutoff`) | (a) 3 (cap-08, lead-tcm-07, lead-tcm-09), (c) 3 (cap-01, lead-tcm-07, lead-tcm-16) | 0 | 0 |
| (c) seconds, median / max (bound 300) | 10.9 / 13.0 | 0.20 / 0.79 | 0.14 / 0.61 |
| (b) seconds, median / max | 0.72 / 1.5 | 0.02 / 0.08 | 0.02 / 0.04 |

- Ties at rank 20 are checked and broken by hit id for (a) and (c) only (M1 review NIT #4): six ties among their 166
  lists. (b) keeps Qdrant's score order and is not tie-checked (`harness.py:259-263`, `tie_at_cutoff` None).
- (c) stayed far inside the bound on TCM, so TCM C1/C2 are available (design r2 F6 did not fire).

## C1 and C2: agreement with exhaustive MaxSim (label-free)

Fidelity@20 = |pages(x) ∩ pages(c)| / |pages(c)|, each side projected from its 20 points. Stage-1 survival is by
point: the share of (c)'s 20 points among the stage-1 128.

| dataset (points) | Fidelity@20 (b) vs (c) | Fidelity@20 (a) vs (c) | stage-1 survival |
|---|---|---|---|
| TCM (270,473) | **0.329** (median 0.33, range 0-0.75) | 0.222 | **0.225** (median 0.20, range 0-0.60) |
| music (4,103) | **0.307** (median 0.25, range 0-1.0) | 0.139 | **0.248** (median 0.20, range 0-0.95) |
| Psychology (3,165) | **0.808** (median 0.84, range 0.53-1.0) | 0.466 | **0.763** (median 0.80, range 0.40-1.0) |

n = all Q-F questions of the dataset. The means are `res/summary.json`; the spreads are `res/supplement.json` S2.

- **Fidelity is agreement with (c), not relevance.** It says how far the cascade departs from what MaxSim would
  return without stage 1. It does not say which list holds the right page. The relevance signals are C3 and the
  supplement's S1.
- **Stage 1 is what removes them.** Both vectors are scanned exactly (HNSW off), each dataset has one collection,
  and (b)'s stage 2 is the same `vision_late` MaxSim as (c) under the same filter. So a (c) top-20 point inside the
  stage-1 128 must stay in (b)'s top 20, barring a tie at rank 20. `supplement.py` asserts this on all 83 rows ((b)
  ⊆ stage 1, and every (c) point inside stage 1 is in (b)). That confirms the stage-1 replay equals the live
  prefetch; it is not a separate quality measurement of stage 2. Fidelity (b) and survival are the same loss seen by
  page and by point.
- The claim is **by point**: of the 745 (question, page) pairs that (c) finds and (b) misses, none has a (c) point
  inside stage 1. A page can still have another, lower-ranked point inside stage 1 that ranked below (b)'s 20 (at
  least 46 such pages, for example cap-01 doc `f9478b05…` p74; none is an S4 gold page). So: the point that put the
  page in (c)'s top 20 fell out at stage 1.
- **C2:** (a) is below (b) on every dataset, so the late-interaction rerank of the 128 does recover some of what
  the pooled vector ranks wrongly. The cascade is still bounded by the 128 that the pooled vector chose.
- Scope: these numbers hold for these collections at these sizes against `vision_candidate_k` 128, and do not
  transfer. `candidate_k` was not varied, so no cause is claimed. Music is small (4,103 points) and still loses as
  much as TCM, so collection size alone does not explain it (see the list composition below).

### List composition (supplement S3, a mechanism to test, not a finding)

The share of region points among each variant's 20 points, against the collection's base rate (design census):

| dataset | base rate (region share of points) | (a) pooled | (b) cascade | (c) exhaustive |
|---|---|---|---|---|
| TCM | 94.0 % | 100 % | 99.7 % | 51.3 % |
| music | 70.9 % | 97.4 % | 85.6 % | 40.5 % |
| Psychology | 53.6 % | 88.5 % | 60.8 % | 45.5 % |

- The pooled `vision_dense` stage 1 ranks region points above their base rate on all three datasets. (Corrected
  2026-12-10, see below: `vision_dense` is not one row-mean vector but up to 32 pooled rows per point.) Exhaustive MaxSim ranks page points above their base rate: well above on
  TCM (48.7 % against 6.0 %) and music (59.5 % against 29.1 %), modestly on Psychology (54.5 % against 46.4 %).
- S3 measures (a)'s top 20, not the 128 stage-1 candidates, so it describes stage 1's ranking, not its full set.
- Hypothesis, not tested: the row mean of a small region crop is a sharper vector than the row mean of a full
  page, so region crops win the stage-1 cosine. MaxSim, which takes each query token's best match, does not
  penalise a full page for its other content.
  - **Correction (2026-12-10, `design_stage1.md` "Hard facts"):** this sentence misreads the storage. `vision_dense`
    holds up to 32 rows per point, each the L2-normalised mean of one contiguous group of `vision_late` tokens
    (`pool_multivector_rows(late, max_rows=32)`), and stage 1 is MaxSim over those rows. A point with 32 tokens or
    fewer is stored unpooled. The mismatch is therefore one of tokens per pooled row: a page averages about 23 tokens
    per row, a small TCM region about 2. The restated hypothesis (H) was tested in `report_stage1.md`.
- If this holds, the stage-1 loss is mainly a **page-vs-region scoring mismatch**, not depth: raising `candidate_k`
  would treat the symptom. The goal's open candidates (a trained page vector, toolkit pooling, GLIE) are the
  matching comparisons. This must be tested before any decision; it does not count as a result here.

## C3: recovery of previously confirmed pages (control, not stage-1 proof)

Page recall@20 on Q-C: the distinct (`doc_id`, page) gold of each captured question. Design r2 F4b applies: the
labels came from prod's chat path, so this says nothing about stage 1.

| dataset (n questions, gold pages) | (a) | (b) | (c) | fused, `positions` projection | fused, `page_num` projection |
|---|---|---|---|---|---|
| music (11, 63) | 0.041 | 0.133 | **0.432** | 0.146 | 0.133 |
| TCM (3, 6) | 0.0 | 0.0 | 0.083 | 0.0 | 0.0 |
| Psychology | no captured label | | | | |

- **Fused@20 is the vision set by construction (M1 record, "Facts for M2 and M3").** Projected by each chunk's
  `page_num`, the fused page set equals (b)'s page set on all 83 questions (`supplement.py` asserts it). The
  design's projection by `positions` credits a chunk to every page it spans, so fused gains pages only from vision
  chunks whose `positions` cover two pages: music 0.146 against 0.133 is that projection, not a text-lane gain. It
  comes from one cap-05 chunk with `page_num` [37] and `positions` [37, 38]. Whether such chunks truly span two pages
  or carry an off-by-one page base in `positions` was not checked (see S1).
  Every fused chunk in the run is `vision` (1,513) or `vision+text` (147). None comes from the text or sparse lane
  alone.
- **Music:** (c) recovers about three times as many confirmed pages as the live cascade. Post hoc (supplement S4):
  20 gold pages in 9 of the 11 questions are in (c)'s list and not in (b)'s. By the by-point rule above, the point
  that put each of them in (c)'s list fell out at stage 1. This is consistent with C1, but F4b still holds: a captured page may have reached prod's
  answer by another lane, so this is not stage-1 proof.
- **TCM:** n=3, with 1, 1 and 4 gold pages (cap-01, cap-06, cap-08). Only (c) finds one page (cap-08, doc
  `9a20eeb8…` p300). Too small to read.
- **The 0.0 TCM fused and live numbers are not a regression claim.** Prod answered these questions through its chat
  path (query rewrite, per-chat `vision_topk`/`candidate_k` override, vision rerank, region backfill,
  `dialog_service.py:1636-1735`), not through `/retrieval` at the template defaults.

### tcm-007 anchors (two anchor pages, retrieval labels only)

Only (c) finds an anchor: doc `a55fc4cc…` p264. (a), (b) and fused find neither. This is **not comparable** to the
goal's "anchor recall 0.5": that number is the share among the answer's cited chunks (`evidence_anchor_recall`), an
answer-stage number that the lab, with a stub chat model, cannot reproduce.

## Supplement S1: lead source-page hit@20 (post hoc, not a design claim)

Each lead question was written from one frozen page (`inputs/queries_lead_*.json`, `source_page`). The share of the
20 questions per dataset whose source page is in the variant's top-20 page list:

| dataset | (a) | (b) | (c) | fused (`positions`) |
|---|---|---|---|---|
| TCM | 0.55 | 0.65 | **0.90** | 0.65 |
| music | 0.30 | 0.50 | **0.85** | 0.55 |
| Psychology | 0.60 | 0.75 | 0.75 | 0.95 |

- This is the only relevance signal with Psychology in it, and the only one with more than 11 questions per
  dataset.
- Limits: post hoc (the design did not name it); n=20 per dataset; one known relevant page per question, while
  other pages may also answer it; the lead wrote the questions from the page's stored text, which favours pages with
  a text layer. Music's questions are German, against mostly Russian pages.
- The Psychology fused 0.95 against (b) 0.75 is the `positions` projection again: all four fused-only hits (lead-psy-07,
  -14, -15, -20; music has one more, lead-mus-02) are vision chunks with `page_num` N and `positions` [N, N+1], whose source page is N+1. Whether those chunks truly
  span two pages or carry an off-by-one page base in `positions` was not checked. The preflight page-base control
  found no mismatch on TCM Bensky pages 1109-1111.
- With that caveat, S1 points the same way as C1 on TCM and music: (c) finds the source page in 85-90 % of
  questions, and the live cascade in 50-65 %.

## Exclusions and denominators

- **Q-F:** 83 questions (16 captured, 7 TCM eval, 60 lead). None excluded for a failed call.
- **Q-C** (`inputs/queries_captured.json`): 14 questions with page gold (music 11, TCM 3): 105 rows that carry a page, deduplicated to 69 gold pairs, that is
  (`doc_id`, page) per question. Excluded and counted in the file: 11 `correct` rows without a page, 1 row in
  dataset `476a19…` (not in the lab), 1 row with no dataset, 15 `wrong` rows. Census correction (M1 record): 16
  captured questions in lab datasets (13 music, 3 TCM), 15 cited doc ids, not 17 and 12. Two captured music
  questions carry no page gold and are in Q-F only.
- **tcm-007:** the 2 anchors, as a separate set.
- **C4:** not measured. No corner gold set yet.

## What this does not show (design r2 remaining risks, plus this run)

- **R-a proves fixed-input equivalence only.** The harness matches the vendored `Dealer._vision_branch_candidates`
  run in a sibling process with a stored-embedding double, key for key on one question per dataset. It does not
  observe the live worker, whose candidate log goes nowhere (M0 X1). Live and harness encoding are equal by
  construction (the same model object, deterministic, stored once), not by observation. R-a's substitutions (design
  r2 Controls, M1 record):
  - the encoder: a double returning the stored embedding, so R-a never tests live encoding;
  - Qdrant reached directly, not through the Go gateway (`gateway.go:144-206`);
  - the kb rows and `get_vision_generations` read from the frozen MySQL rows, not from the frame adapters;
  - `sparse_model=None`;
  - the worker's model-construction adapter, which applies to the harness encoder only.
- **`page_sparse` is unknown, not off.** It joins RRF only and cannot reach the first fused page (M1 RRF arithmetic),
  so its absence proves nothing.
- **Cross-page regions** count by `page_num_int` in (a)/(b)/(c) and by `positions` in fused (r1 F8, accepted). This
  report shows both fused projections.
- **The visual-graph neighbour append** (TCM) is inert: 0 relation rows at preflight. With relation rows the fused
  list would change.
- **Similarity is never used.** Every number is page identity and rank (`reference_vision_kb_retrieval_similarity_degenerate`).
- **Exhaustive (c) is a reference, not a proposal.** It costs about 11 s per TCM question against 0.7 s for (b) on
  this host. No latency budget was set.
- **Confounders (open vision-path register items, class C; an explorer sweep of the register by query-path
  keywords, which can miss an entry that names none of them):**
  - RC-312, RC-313 and RC-373 concern queries over several datasets (uniform cascade, first-config settings).
    Every query here names one dataset, so they do not apply.
  - RC-314 (duplicate points mix rank and payload in the vision fusion, `search.py:668-678`) sits in the vendored
    lane that R-a runs and the harness matches. It shapes (b) and fused exactly as live, so it is part of what was
    measured, not a bias between variants.
  - RC-28 (page points without image size are never grounded): grounding does not reorder (design r2), so no effect
    on page identity or rank.
  - RC-416, RC-423, RC-430 (stored page text or fields can be stale or overwritten): text payloads and fields, not
    `vision_dense`/`vision_late`. They can touch the text lane of `vision+text` merges, which only reorders within
    the vision set. Not measured.
  - RC-161, RC-162, RC-4, RC-311, RC-272: other encoders, the hosted rerank, empty or infinite stored configs. Not
    reached by these three datasets (jina-v4 through the remote runtime, stored configs read in M0).

## Next

- **Operator item (open):** the corner gold set (design "Operator item"). It is the only route to C4, and the only
  label set that measures stage 1 directly with relevance.
- **First candidate experiment, offline on the stored vectors, no re-encode:** a stage-1 comparison of
  today's row-mean `vision_dense` against a page-only stage 1 and against toolkit pooling. Score it as Fidelity@20
  and stage-1 survival against (c), plus S1. This tests the S3 hypothesis. It needs its own one-page design
  (CLAUDE.md "Measurements start with a one-page design").
- Then U7-U9 per decision B.
