# Review: design_stage1.md r0 (commit b6f9e14d38)

Reviewer: codex gpt-6.2-sol (profile: default), Codex 0.175.0, `-s read-only`, exit 0; findings verified by the
codex-code-reviewer agent against source, plus additions marked [agent].

Impact checked: CodeGraph CLI `callers` for `pool_multivector_rows` / `pool_multivector_toolkit` (only in-file
callers; the ingest writers call through method values, found by literal grep): `task_executor.py:1669-1677`
(page/region writer: optional `pool_multivector_tokens`, then `pool_multivector_toolkit(strategy, max_rows)`),
`artifact_enrichment.py:1729-1743` (group writer). `_auto_pool_strategy` (`vision_retrieval_model.py:856-867`)
returns row_mean for jina-embeddings-v4 (design.md:41-44, goal doc :26-38). Harness `vision_filter`, `recheck`,
`point_record`, `_query`, `variant` (harness.py:127-267, 680-710); `run_harness.sh`; `qdrant_conn.py:204-216`
(storage id = uuid5 of payload id); `visual_rag/embedding/pooling.py` (smoother). U0 table recomputed from
`res/runs.jsonl`: all six cells reproduce; s1 sets are 128 unique ids for all 83 questions; (b)/(c) dropped = 0;
(c) has 3 TCM ties at cutoff; `res/emb/*.npy` rows are unit-norm (sampled 3). No container or Qdrant contacted.

## Findings

### F1. Hypothesis / decision rule: page survival does not discriminate H from H0
- VERDICT: BLOCKER
- REASON: Stage 1 is a fixed 128-slot competition. Any change that lowers region scores (E24 coarsens regions)
  hands slots to pages whether or not pooling ratio is the cause, so "page survival rises at k 128" is predicted
  under H0 too; the H0 cell "no gain over R32" for E24 is wrong. The "H refuted" rule uses page survival alone.
  Also H0 as written ("loses pages and regions alike") is already contradicted by U0 (TCM 0.007 vs 0.43), so the
  design must restate what alternative E24 is meant to exclude. G32 changes row directions and can move rankings
  under either hypothesis, so "G32 does not gain" is not a clean veto. "Beats" has no paired threshold
  (improved/equal/worse counts but no rule), questions with no (c) point in a scope are unhandled (they exist in
  runs.jsonl), and there is no "inconclusive" outcome (page survival up, Fidelity@20 flat or down).
- EVIDENCE: design_stage1.md:44-75; U0 table :26-30 (reproduced).
- SCOPE: H/H0 statement, candidate-table prediction cells, decision rule. Make total (c)-point survival /
  Fidelity@20 (not page survival) the primary discriminator; report within-scope rank/score change of (c)
  points separately from slot displacement; consider a region-only E24 arm (page rows frozen) so the page side is
  unchanged by construction; predeclare the paired rule and the inconclusive outcome.

### F2. E24 is a combined intervention, and pages are not unchanged
- VERDICT: FIX
- REASON: `ceil(n/24)` sets a row count; `pool_multivector_rows` then cuts at `round(i*n/rows)`. n 721-744 gives
  31 rows (pages at the 725-747 median are regrouped, roughly half of pages); 74 tokens gives 4 rows of 18-19;
  n 25-32 goes from n unpooled rows to 2 rows of 12-13; n <= 24 goes to 1 row. Tokens per row under E24 range
  about 12-24 for regions, and the number of rows in each MaxSim max changes too. "Pages of 745 tokens or more are
  unchanged" is true but hides the regrouping below 745.
- EVIDENCE: vision_retrieval_model.py:786-803; design_stage1.md:55.
- SCOPE: E24 definition and wording (e.g. leave pages on stored rows, change regions only), F1's region-only arm.

### F3. G3 needs a stated arithmetic and a float tolerance band at rank 128
- VERDICT: FIX
- REASON: Qdrant sums per-query-row max dot products on normalised rows in f32; a client numpy sum will differ in
  the last bits, so near-ties across rank 128 swap without being exact ties, and "flag exact ties only" makes G3
  fail spuriously. The vendored `maxsim_score` strips zero rows and re-normalises (:743-764), which is not
  Qdrant's arithmetic, so the client scorer must not reuse it blindly. M2 saved s1 ids without scores, so the
  boundary band needs fresh server scores (one s1 query per question with scores). Query normalisation is moot
  for the stored embeddings (unit norm, checked) but should be stated.
- EVIDENCE: design_stage1.md:93-95; vision_retrieval_model.py:743-764; harness.py:244-248, 697.
- SCOPE: G3 text; same band rule applies to E24/G32 cut-offs.

### F4. G4/stage 2: HasId needs storage ids, s1_ids hold payload ids
- VERDICT: FIX
- REASON: `point_record` reports payload `id` (16-hex chunk id in runs.jsonl); the writer stores the point under
  `uuid5(NAMESPACE_URL, "ragflow:"+id)` when the id is not a UUID. `HasId` over s1_ids would match nothing. Keep
  both ids in the stream (S2 says "ids" without naming which). The HasId+condition replay is a valid equivalent of
  the live prefetch shape (prefetch results already satisfy the filter; outer query unfiltered), but G4's top-20
  order check needs a tie rule (Qdrant may order equal scores differently under a different plan), and the
  post-limit `recheck` must be applied as (b) applies it (after the late cutoff), not to the stage-1 set.
- EVIDENCE: harness.py:196-203, 222-245; qdrant_conn.py:204-216; design_stage1.md:62-63, 96-97, 107.
- SCOPE: G4, the stage-2 paragraph, S2 record schema.

### F5. P: size matching to D rungs is undefined, and TCM has no matching rung
- VERDICT: FIX
- REASON: [agent] TCM has 254,206 regions over 16,267 pages (design.md:30-34), about 16.6 points per page, so
  P's stage-2 set is about 2,100 points, above the top rung 2,048; set size also varies per question. Run R32 at
  k = |P set| per question (server call, cheap) instead of reading a rung. Group points are excluded by the live
  condition (group writer sets `artifact_group_kind`, filter requires it empty), so "page, region and group" is
  vacuous; say so. Define how a page's points are enumerated (doc_id + page_num_int under the live condition).
  [agent, SUSPECTED] `point_record` treats a missing `vision_scope_kwd` as page; a server filter
  `vision_scope_kwd == page` would drop such points; use the same default or show none lack the field.
- EVIDENCE: design_stage1.md:57-60; harness.py:136-143, 200; artifact_enrichment.py:616.
- SCOPE: P row, P/D reading rule, preflight count of scope-less points.

### F6. Feasibility: runner timeout, OOM failure state, partial-coverage rule
- VERDICT: FIX
- REASON: `run_harness.sh` defaults `HARNESS_TIMEOUT` to 7200 s, below the design's 3 h TCM bound, so timeout
  kills the run before the design's own failure state fires. qdrant-client REST decodes a whole batch into Python
  objects: 500 page points x 747 x 128 floats is about 1.5 GB of float objects before pydantic copies; music's
  262 MB batch is worse, and the "music pilot in full" has no stated batch size. An OOM kill is SIGKILL (no
  exception, no record); the running top-2048 is in memory only, so there is no resume. A skipped scroll batch
  invalidates every question's client ranking for that dataset, so the rule "a failed call is excluded per
  question" cannot apply to the stream. The 1 GiB tmpfs cannot spool. If TCM E24 is "unavailable", the decision
  rule (requires TCM and music) has no defined outcome. points_count is checked only before a multi-hour scan.
- EVIDENCE: run_harness.sh:17-21; design_stage1.md:38-40, 106-108, 68-69.
- SCOPE: S1/S2 failure states, batch sizing (by peak RSS on page-heavy batches), a checkpoint/resume or
  whole-dataset-invalid rule, timeout setting, decision rule when TCM E24 is unavailable, a post-scan count.

### F7. Hard facts and G5: toolkit fallback and provenance wording
- VERDICT: FIX
- REASON: `:849-853` logs a WARNING with traceback, it is not silent (the `:837` unavailable path is). G5's
  "differs on a sample" can pass while later points fall back per point, and the smoother returns n=1 inputs
  unchanged (`pooling.py` `if k == 1 or n == 1`), so equality on one-row points is legitimate. Call
  `weighted_row_smoothing_same_length` directly on the stored rows and fail on any captured WARNING. G5 should
  use `is_toolkit_available()` (it also checks a version range, vision_rag.py:661-673), not bare import. The
  pooling fact cites only the pooler body; the writer is `pool_multivector_toolkit` with auto -> row_mean for
  jina-v4 (task_executor.py:1675-1677, :856-867), and token pooling is `none` (design.md:41). Cite those.
- EVIDENCE: vision_retrieval_model.py:832-853; design_stage1.md:9-13, 34-37, 98-99.
- SCOPE: Hard facts lines 9-13 and 34-37, G5.

### F8. G2 claims more than it proves; G1 tie handling
- VERDICT: NIT
- REASON: Scrolled `vision_late` is Qdrant-normalised. G2 passing proves stored dense = pool(normalised late),
  which is the input E24 needs here because the Jina path normalises rows before ingest and token pool is none,
  and the goal doc found diff 0 on 20 points; state those prerequisites rather than "the same tokens the ingest
  pooled". G1: M2 breaks rank-20 ties among 21 fetched points only; 3 TCM questions tie at cutoff; say how tied
  references enter the analysis.
- EVIDENCE: design_stage1.md:88-92; harness.py:261-267; vision_rag_goal.md:33-38.
- SCOPE: G1/G2 wording.

## Verified clean
- U0 table (all six cells), points_count total (16,267 + 254,206 = 270,473), pooling line cites :789-791 and
  :869-878, the 47 GB extrapolation (500-point sample is 6.4 % pages against 6.0 % in the collection),
  no legacy tenant-wide collection (record.md:76), stored query embeddings unit-norm.

## Verdict
REVISE: F1 must be rewritten (the decision rule is the design's purpose); F2-F7 are local fixes.

## Round 2 (r1, commit fe91fb56dc; final round)

Reviewer: codex gpt-6.2-sol (profile: default), Codex 0.175.0, `-s read-only`, exit 0; findings verified by the
codex-code-reviewer agent. Codex's own verdict was REVISE with D1 as BLOCKER; the agent rates D1 FIX because the
fix is local to the D1 paragraph and the interventions (the measured deliverable) no longer depend on it.

Impact checked: CodeGraph CLI (round 1 enumeration unchanged: `pool_multivector_rows`, `pool_multivector_toolkit`,
writers `task_executor.py:1669-1677`, `artifact_enrichment.py:1729-1743`); harness `point_record`, `vision_filter`,
`variant` (harness.py:136-267); scope constants `vision_rag.py:41-54` (page, region, group only, by grep of
`VISION_SCOPE_*`); `res/runs.jsonl` re-read: four TCM (b) lists tie at ranks 19/20 (cap-01, lead-tcm-09,
lead-tcm-17, lead-tcm-19). No container or Qdrant contacted.

### Status of F1-F8
| Round-1 finding | Status in r1 |
|---|---|
| F1 decision rule | Interventions: RESOLVED (total recovery, "beats" = higher mean and improved > worse on both primary measures, inconclusive outcome, scope-empty handling). New D1: see R2-1, R2-2. Depth "ties": R2-3 |
| F2 E24 | Pages frozen: RESOLVED. New wording defect: R2-4 |
| F3 G3 | Arithmetic stated: RESOLVED. Band fetch: R2-5 |
| F4 ids / G4 | Storage ids and post-cutoff recheck: RESOLVED. Tie rule: R2-6 |
| F5 P | RESOLVED (per-question D at P's size; `must_not region` is correct: vendored writers emit only page/region/group, groups are filtered out, and design.md:30-34 scope counts sum to points_count) |
| F6 failure states | Partly: R2-7 |
| F7 toolkit gate | RESOLVED |
| F8 wording | Partly: R2-8 |

### R2-1. D1 measures survival in a mixed cutoff, not the shortfall H names
- VERDICT: FIX
- REASON: H is stated as "a point's stage-1 score falls further below its MaxSim score the more tokens per row".
  D1 bins (c) region points but takes *survival* against the same mixed page+region top-128, so a bin's survival
  still depends on the competing pages' and regions' scores and on each point's margin to the cutoff; the
  "within scope, so no competition for slots" claim does not hold (regions compete with pages and with each other
  for the 128 slots). The `<=1` bin has zero shortfall by construction when G2 holds (dense = normalised late),
  so "survival falls across the bins" is partly guaranteed and H0's "flat" is not a real alternative there. The
  direct test is the per-point signed gap MaxSim(late) − MaxSim(R32 dense) for each (c) reference, by bin, with
  `<=1` as the zero control; both scores are client-computable from data the scan already reads.
- EVIDENCE: design_stage1.md:62-75; vision_retrieval_model.py:789-791.
- SCOPE: the D1 paragraph only (measure, prediction cells, bin edges).

### R2-2. D1 bins: edges, occupancy, and TCM token counts
- VERDICT: FIX
- REASON: Bins `<=1, 1-4, 4-12, >12` overlap at the edges; make them disjoint (`=1, (1,4], (4,12], >12`). `>12`
  needs n > 384 tokens; with a TCM region median of 74 it may be empty or near-empty (SUSPECTED, unverified); set a
  minimum count per bin and merge or report "unpopulated". Token counts of (c) points are not in runs.jsonl, and
  S2 keeps counts only for points in running top lists, so (c) misses lose them; if TCM's late scan is
  unavailable, dense rows give min(n,32) only. Collect counts keyed by every (c) reference id, or read those ~600
  TCM points' `vision_late` by id (bounded), else mark TCM D1 unavailable.
- EVIDENCE: design_stage1.md:70-71, 75, S2 row; harness.py:196-203.
- SCOPE: D1, S2 record schema.

### R2-3. "Ties" in the depth-equivalent rule is undefined
- VERDICT: FIX
- REASON: "The smallest D rung that beats or ties a helping candidate" has no definition of tie (equal means?
  equal paired counts? both measures?) nor whether the same rung must qualify on TCM and music.
- EVIDENCE: design_stage1.md decision rule, "The depth equivalent" bullet.
- SCOPE: that bullet.

### R2-4. "Re-pooling can only lower region scores" is false
- VERDICT: NIT
- REASON: A normalised group mean can score above every member: query (1,0), rows (0.6,0.8) and (0.6,-0.8) score
  0.6 each; their normalised mean (1,0) scores 1. E24 can raise or lower a region's stage-1 score. The design does
  not depend on the direction (total recovery decides), so this is wording only.
- EVIDENCE: design_stage1.md E24 row; vision_retrieval_model.py:792-803.
- SCOPE: E24 row text and the "per-scope survival" bullet's "coarser regions score lower".

### R2-5. G3 band cannot be established from a top-129 fetch
- VERDICT: FIX
- REASON: Ids within 1e-4 below the rank-128 score can sit at rank 130+ and are absent from a 129 fetch, so a
  legitimate band member chosen by the client cannot be verified (and an illegitimate one cannot be told apart).
  Fetch server results until the score falls below s128 − 1e-4. Also G3 at preflight needs the client's complete
  dense scan per dataset; for TCM the preflight has only a 2,000-point pilot, so TCM's G3 must run after the full
  dense scan (and gate the TCM numbers there).
- EVIDENCE: design_stage1.md G3 and S1 row.
- SCOPE: G3 text, S1/S2 ordering.

### R2-6. G4 "equal-score swaps" needs the membership case
- VERDICT: FIX
- REASON: Four TCM (b) lists tie at ranks 19/20 (verified). A permutation inside an equal-score block is
  checkable; a *different member* at rank 20 (a tie partner M2 did not save, since (b) kept 20 hits and no tie
  flag) is not. State: same members, order free within exact-score blocks; a rank-20 membership difference is
  allowed only if the replacement's score equals M2's rank-20 score. Use M2's saved s1_ids mapped to storage ids
  as G4's input, so a G3 band swap cannot change it.
- EVIDENCE: harness.py:255-259; res/runs.jsonl (cap-01, lead-tcm-09, -17, -19).
- SCOPE: G4 text.

### R2-7. S1/S2 failure states still incomplete
- VERDICT: FIX
- REASON: S1 sizes batches from the full music scan but states no starting batch size or OOM rule; at 500
  points music's 262 MB batch decodes to several GB of Python floats in a 6 GB container. S2 writes its file only
  after the scan and the server calls, so a late server failure or timeout discards a finished scan and an absent
  file cannot tell OOM from timeout from server error. Write a scan checkpoint (the top-2048 id lists and per-(c)
  token counts, small) before the server phase, and record phase status (start/end markers) outside the worker.
- EVIDENCE: design_stage1.md S1/S2 rows; run_harness.sh:17-21.
- SCOPE: S1/S2 rows.

### R2-8. G2 still says it confirms token pool none
- VERDICT: NIT
- REASON: Token pooling runs before both dense and late are derived (task_executor.py:1674-1677), so G2 holds
  whatever `vision_token_pool` was; the census (design.md:41) is the evidence for none, G2 is not.
- EVIDENCE: task_executor.py:1674-1677; design_stage1.md G2.
- SCOPE: G2 wording.

### Remaining risk
- D1 does not yet test H as stated (R2-1, R2-2): regression from r1 (new unit). The interventions' verdicts do not
  depend on D1.
- G3 band fetch and TCM G3 timing (R2-5): regression from r1 (new mechanism).
- S2 publish-after-server-phase (R2-7, second half): regression from r1; S1 start batch/OOM: pre-existing.
- Depth "ties" (R2-3), G4 membership ties (R2-6): pre-existing gaps, made visible by r1's sharper rules.
- E24 direction wording (R2-4), G2 wording (R2-8): pre-existing / regression wording only, no effect on numbers.
- Actual bin occupancy, band width and peak RSS are unverified until S1 runs.

### Verdict (round 2)
ACCEPT WITH FIXES. R2-1, R2-2, R2-3, R2-5, R2-6 and R2-7 are binding on the implementation (S1) and are local to
their paragraphs; no further review round is needed for them under the two-round cap. If D1 is not changed to the
score-gap measure, report D1 as descriptive only and make no H/H0 claim from it.
