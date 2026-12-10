# M3 report review (TIER regular)

Reviewer: codex gpt-6.2-sol (profile: default), exit 0, raw output /tmp/ragflow-go-codex-review.out; every finding re-verified
in-model against the files, plus in-model findings marked [own].

Scope: f7c118480a (supplement.py, res/supplement.json), aef1b76740 (report.md, vision_rag_goal.md bullet, ledger checkpoint).

## Impact checked
- supplement.py: `codegraph callers main` / `codegraph callers vision_pages` -> callers only inside supplement.py (Codex also ran
  callers/impact on all six functions: same). grep `import supplement|from supplement` over *.py/*.sh/*.go -> none. Standalone
  stdlib script, no runtime reach.
- Projection copies vs harness: supplement.py:31-59 == harness.py:206-214, 713-734 (same dedup key, same (doc_id, page) and
  `pages` projections). Mean reproduction assert supplement.py:113-114 vs harness.py:760-766.

## Findings

### 1. FIX (Codex graded BLOCKER; downgraded, see REASON) — page-level "fell out at stage 1"
- UNIT: M3 C1 + S4 wording; goal bullet; ledger.
- VERDICT: the asserted invariant is point-level; the report states it at page level.
- REASON: supplement.py:87-88 asserts (b) ids ⊆ s1 and every (c) id in s1 is in (b). That proves the (c) *points* of a missed page
  fell out at stage 1. For at least 46 of the 745 (c)-not-(b) question-pages, another point on the same page was inside stage 1
  but scored below (b)'s top 20 (lower bound: 5,354 s1 ids have no recorded page). None of the S4 gold pages is among the 46.
  Downgraded from BLOCKER because the conclusion "the loss is stage 1" still holds at the level of the page's best point: no
  (c) point that reached stage 1 was lost at stage 2 (page-level check: 0 of 745 missed pages has a (c) point in s1).
- EVIDENCE: report.md:51-53, 97-98; supplement.py:14-15; goal doc vision_rag_goal.md:43-44; ledger go_migration_execution.md:10-11.
  Recompute: `missed pages 745 with some s1 point on same page (lower bound) 46 example ('cap-01', ('f9478b05…', 74))`.
- SCOPE: wording only. Say "the (c) points by which (c) finds the page fell out at stage 1" (or "the page's best point").

### 2. FIX [own + Codex] — tie denominator includes 83 unchecked (b) lists
- UNIT: Run facts; ledger.
- VERDICT: "Six ties among 249 variant lists" is wrong; (b) is never tie-checked.
- REASON: harness.py:263 sets (b) `tie_at_cutoff` to None (live Qdrant order, limit 20, no 21st point); all 83 rows carry None.
  Ties are checked on 166 (a)/(c) lists only; "broken by hit id" applies to (a)/(c), not (b).
- EVIDENCE: report.md:28,32; go_migration_execution.md:5 ("6 ties at rank 20 broken by id"); harness.py:259-267.
- SCOPE: report Run facts row/bullet and ledger line: "6 ties among 166 (a)/(c) lists; (b) keeps Qdrant's order, ties not observed".

### 3. FIX [own] — double rounding of two 3-decimal cells
- UNIT: C1 table, C3 table.
- VERDICT: music stage-1 survival and music C3 (c) are rounded twice.
- REASON: survival = 164/660 = 0.24848 -> 0.248 (report 0.249 from stored 0.2485); C3 (c) = 0.43247 -> 0.432 (report 0.433 from
  stored 0.4325; Codex found the second). All other cells reconcile at displayed precision (checked unrounded: TCM 0.32889/0.22158/
  0.225, music 0.30681/0.13886, Psy 0.80764/0.46583/0.7625, music (a)/(b) 0.04113/0.13290, TCM (c) 0.08333).
- EVIDENCE: report.md:43, 86; res/summary.json music stage1_survival_by_point 0.2485, page_recall20_captured.c 0.4325.
- SCOPE: the two cells (or print 4 decimals as stored). Goal/ledger two-decimal values are correct.

### 4. FIX [own + Codex] — unconditional causal claim on depth contradicts the next sentence and S3
- UNIT: C1/C2 "Scope" bullet; S3 conclusion.
- VERDICT: "corpus size against vision_candidate_k 128 drives the loss" is asserted, then contradicted ("collection size alone does
  not explain it") and replaced by the S3 hypothesis. candidate_k was never varied, so neither cause is measured.
- REASON: the run holds candidate_k at 128; S3 measures the (a) top 20, not the 128 stage-1 candidates (supplement.py:97-100).
  report.md:75-76 is conditional ("If this holds") and labelled untested, which is acceptable; :56 is not.
- EVIDENCE: report.md:56-58, 72-77.
- SCOPE: rewrite :56 as scope only ("these collections at these sizes, candidate_k 128"); optionally note S3 is (a)'s top 20.

### 5. FIX [Codex, verified] — R-a substitutions the design requires the report to list are missing
- UNIT: "What this does not show", R-a.
- VERDICT: design r2 says the substitutions are "each listed in the report"; the report lists only the encoder double/sibling process.
- REASON: missing: direct Qdrant instead of the Go gateway; kb rows and `get_vision_generations` from MySQL instead of frame adapters;
  `sparse_model=None`.
- EVIDENCE: design.md:129-135; report.md:148-151.
- SCOPE: add the three items to the R-a bullet.

### 6. NIT [own] — "far/well above base rate" overstated in two cells
- UNIT: S3 prose; goal bullet.
- REASON: Psychology (c) page share 54.5 % vs base 46.4 % is not "well above"; goal bullet cites TCM 100 % without its 94.0 % base.
- EVIDENCE: report.md:70-71; vision_rag_goal.md:47-48; res/supplement.json S3; design.md:32-34.
- SCOPE: quote the base rates in the goal bullet; soften Psychology wording.

### 7. NIT [Codex, verified] — C3 fused gain described as a span without the page-base caveat
- UNIT: C3 fused bullet.
- REASON: the music gain is one cap-05 `vision` chunk with page_num [37], positions [37, 38]; report.md:92-93 calls it a two-page
  chunk while :129-131 leaves span vs off-by-one open for S1. Same caveat applies to C3. (The source pages of S1 are
  page_num_int of page points, sample_pages.py:4,45, so the fused-only hits are credit via positions, as the report says.)
- EVIDENCE: report.md:90-94, 128-131; res/runs.jsonl row cap-05.
- SCOPE: one clause in C3.

### 8. NIT [own] — goal bullet's "live" is (b), not the route output
- REASON: "against live 0.65 / 0.50" and "0.13 live" are (b); the route (fused, positions) gives 0.65 / 0.55 and 0.146.
- EVIDENCE: vision_rag_goal.md:45-46; report.md:86, 119-120.
- SCOPE: say "(b), the live cascade".

### 9. NIT [own] — supplement docstring vs report on S4 attribution
- REASON: supplement.py:8-9 "S4 only counts pages, it does not attribute them"; report.md:97-98 attributes them via the invariant.
  Consistent once finding 1 is applied (attribution is at point level, not label level); align the docstring.
- SCOPE: docstring or report sentence.

## Answers to the brief's questions
- Q1: all numbers match summary.json / supplement.json / runs.jsonl except findings 2 and 3. Timings, Q-F split (16/7/60), fused
  branch counts (1,513 vision / 147 vision+text, 0 multi-element page_num), base rates (94.0/70.9/53.6), S1-S5, tcm-007 anchor,
  cap-08 p300 all verified. Note report.md:138 "69 gold rows": the file has 105 page-bearing rows (116 rows, 11 without page) that
  dedup to 69 (doc_id, page) gold pairs — a wording slip (NIT, fold into finding 3's edit).
- Q2: supplement.py computes what its docstring says. The brief's premise "a (c) point inside s1 could fall outside (b)'s 20" does
  not hold here: both vectors are exact (HNSW off, design.md:36), one collection per dataset (record.md:76), same filter, and
  (b)'s stage 2 is the same vision_late MaxSim as (c). A point in the global top 20 is in the top 20 of any subset that contains it,
  except for ties at rank 20. So half 2 of the assert is a consistency check of the harness (s1 replay == live prefetch, same
  scoring), not an observation about stage-2 quality; consequently Fidelity (b) and survival are one quantity under two
  projections. The report's "asserts ... therefore" wording is accurate; it could state the conditions instead of leaning on the assert.
- Q3: F4b is respected (report.md:81-82, 98-99); "agreement, not relevance" is stated (:48-50); S3 labelled a hypothesis except
  :56 (finding 4); fused projection explanation correct with finding 7's caveat. Preflight page-base claim matches record.md:66-70.
- Q4: failed calls 0, re-check drops 0/0/0, Q-C exclusions listed and match queries_captured.json excluded_rows, n per cell given
  (30/33/20; C3 3/11/0; S1 20). Gaps: tie denominator (finding 2); R-a substitutions (finding 5).

## Tree state
`git status --short`: only this file added (AGENTS.md, .codegraph/, .serena/ pre-existing). `.serena/project.yml` md5
26876eb1f0c84ef9a0595b7e492d5eee (unchanged). No __pycache__ written.

## Verdict
ACCEPT WITH FIXES (findings 1-5 are wording/number edits in report.md, goal bullet and ledger; no re-run needed).
