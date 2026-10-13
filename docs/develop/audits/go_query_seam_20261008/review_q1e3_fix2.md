# Review — Gate Q1-e3 fix round 2 and the v2.4 pair rule (working tree on HEAD 107637749, 2026-10-13)

Reviewer: codex gpt-6.1-sol (profile: default), merged with an in-model pass. Every finding below was re-checked
against the code; findings from the in-model pass alone are marked [in-model]. `git status --short` after Codex was
identical to before (Codex wrote no files).

Scope: `git diff` of vision_sidecar/harness/{q1e_driver,q1e_lab_window,q1e_prod_retrieval,q1e2_mutation_check,
q1e2b_mutation_check}.py, vision_sidecar/test_q1e_{driver,prod,window}.py, README.md, go_lab_rebase_prompt.md;
untracked q1e_data_gates.py, q1e3_mutation_check.py, test_q1e3.py; evidence q1e3/ (cases.json, cases_fix2.json,
blocks.json, precheck/, r20261013t101454/compare_criteria_2b/). Contract: q1e3_plan_v2_3.md and _v2_4.md over
q1e3_plan.md/_v2/_v2_1/_v2_2; previous review review_q1e3_fix1.md.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High | vision_sidecar/harness/q1e_driver.py:3463-3471 with 3821-3836 | `block_phases_ok` reads P4 through `block_layout`, which, once T4P's label differs from T4L's (a `blocks relabel --phase p4-prod` + `prod-rerun p4`), points only at the prod-rerun's `p4_<T4P>/prod/result.p4.json`. The windowed P4's own `p4_<T4L>/result.p4.json`, which carries the lab side's `ok` and its `data_gate.after` problems, is read by nothing. Scenario: lab counters drift during the windowed P4 (its `after` fails, `ok=false`), revert, and production is retried under a new T4P label. The retry's `before` passes against the data gates, its result is ok, and `phases_ok.p4` is true while compare still reads the T4L/T4M stores recorded under drift. Codex reproduced it without writes. | Report both P4 results when the labels split (`p4_lab` from `p4_<T4L>/result.p4.json`, `p4_prod` from the rerun) and keep the windowed result's `data_gate`. Test: a split-label retry over a failed windowed P4 must show a false entry. Mutant. | VERIFIED |
| 2 | High | q1e_driver.py:3564, 3603-3605, 3962-3978, 3844-3862 [in-model] | `phases_ok` is informational only. It is written to `compare/blocks.json`, but not to `summary.json`, and `coverage.full_matrix_verdict` requires only `names is None`, `missing == []` and the per-run data-gates rows. `acceptance_conditions` does not see it either: `phase_evidence` turns a missing or `aborted` result into `vacuous` (so a failed `before` on P2/P4 shows), but never reads `ok` or `data_gate.after`, so a failed `after` leaves every acceptance field passing. A phase whose `after` failed the data gate (`ok=false`, `data_gate.after` non-empty) therefore leaves the verdict true, and its stores are gated like any other. v2.3 says a change between phases stops the run, and fix1 #1 named `phases_ok` as the place compare would expose it. Nothing refuses the next phase either (`open_phase` does not read earlier results), so the only stop is a person reading blocks.json. | Make the verdict require every block's `phases_ok` to be true (after finding 1). Copy `phases_ok` (or a `phases_ok_all`) into `summary.json`. Test + mutant (the verdict ignoring a failed P1/P4). | VERIFIED |
| 3 | Medium | q1e_driver.py:3980-3995 (`first_phase_start`), used at 4003-4022 | `first_phase_start` reads only `phase_dir(block, "p1")`, the P1 directory of the *current* L label. After `blocks relabel --phase p1` and a retry, the block's first phase start becomes the retry's start. Scenario (Codex reproduced it without writes): the original P1 starts at 10:00, a new base criteria file with `gate_b.exact_tie_order: set` is registered at 11:00, P1 is relabelled and retried at 12:00. `criteria_chain` accepts the base with no amendment and no ruling. The same `starts` list also loosens the amendment ruling check. Fix1 #4 is therefore still partial. | Take the earliest start over every `p1_*` directory of the block (or record an immutable first start in the index at the first `open_phase`). Test: a relabelled P1 keeps the original start. Mutant. | VERIFIED |
| 4 | Low | q1e_driver.py:1064-1066 (`pair_ranking`) | The tie-break sorts on `share` after `round(..., 6)`. Two equal-score pairs whose shares differ below 1e-6 (Codex: 1000/2001 and 1001/2003 both give 0.49975) fall through to the doc-id order, against v2.4 ("the share, then the document ids"). The current selection is not affected: the top score 6,325 is unique (next 6,324). | Sort on the exact ratio (`leaving * other_pop` cross-multiplication or `fractions.Fraction`) and round only the recorded value. Test with a close-share fixture. | VERIFIED |
| 5 | Low | vision_sidecar/harness/q1e_data_gates.py:22-26 [in-model] | The module docstring still says a `before` is compared with "the previous phase's `after` of the run, else the data-gates record's snapshot". Since fix round 2 it is compared with both, always (`run_references`, 642-661). AGENTS.md requires doc comments to match the runtime path. | Reword to "the data-gates snapshot, always, and the run's latest clean `after`". | VERIFIED |
| 6 | Low | q1e_driver.py:1228-1232; evidence q1e3/precheck/document_ids_precheck.json `rule` [in-model] | The pre-check record's `rule` still describes every dataset's subset as "the 2 manifest documents with the most chunks…, then the next 2". TCM's candidates now come from `pair_ranking`. `cases.json` records the TCM rule correctly, but the pre-check evidence misdescribes how the TCM subset was chosen. | Write the per-dataset rule (`TCM_SUBSET_RULE` for TCM) into the pre-check record. Regenerating evidence is not needed; note it in the report. | VERIFIED |
| 7 | Low | q1e_driver.py:4071 (`cmd_acceptance`), 3779 (`cmd_gate_c_vectors`); vision_sidecar/test_q1e3.py, harness/q1e3_mutation_check.py [in-model] | The cases-binding checks in `acceptance` and `gate-c-vectors` exist but have no test and no mutant (no test calls either command; F2-5/F2-6 cover `open_phase` and `compare` only). Deleting either check passes every suite. | Add one test per command with a differing cases file, and a mutant each. | VERIFIED |
| 8 | Low | q1e_data_gates.py:652-658 [in-model + Codex] | `run_references` scans only `<rundir>/<dir>/resnapshot_after.json`. A production-only rerun of P4 writes its snapshots under `p4_<label>/prod/`, so its clean `after` is never a reference. It is not a soundness defect: every `before` is still compared with the data-gates snapshot, and a clean `after` equals that snapshot on every compared field (see "Snapshot anchoring" below), so the second reference is redundant by construction. | Walk `p4_*/prod/` too, or state in the docstring that the latest-after reference is informational. | VERIFIED |

## Previous findings (review_q1e3_fix1.md)

| # | Status | Evidence |
|---|---|---|
| 1 snapshot anchoring | FIXED for the data anchor; PARTIAL for failure accounting | `run_references` always returns the data-gates snapshot and skips any `after` with problems (q1e_data_gates.py:647-660). `snapshotted` returns before running the body when `before` has problems (q1e_driver.py:1287-1289), so no `after` follows a failed `before`. `block_phases_ok` covers P1, `lf` and the probe (3463-3471). Gaps: findings 1 and 2. |
| 2 data-gates `stop` | FIXED | `gates_record` raises on a missing record or non-empty/absent `stop` (q1e_data_gates.py:630-639). It is called from `open_phase` (q1e_driver.py:1258), which every block phase, `derive-lf` and `prod-rerun` use, and again in P3 (2223). Per-run row `run_gates_row` (3618-3625) is in `runs` and in `full_matrix_verdict` (3605). |
| 3 cases binding | FIXED | `index_add_block` refuses a block without `cases_file` (680-683); `cmd_blocks` passes `cases_binding(args.cases)` (4278-4279). `check_cases_binding` runs in `open_phase` (every phase and derive-lf), `cmd_compare` (every block, 4044-4045), `cmd_acceptance` (4071), `cmd_gate_c_vectors` (3779). `summary.json` records `cases_file` (3975). Smoke backfill: blocks.json binds `cases_step1.json`, sha256 `977823cb…`, matching the file. Test gap: finding 7. |
| 4 criteria base and `--criteria` | PARTIAL | The base must not carry `amends` and must precede every block's first phase (4009-4016); a non-partial compare exits without `--criteria` (4046-4047). Gap: finding 3. |
| 5 test isolation | FIXED | `test_q1e3.Isolated` and `test_q1e_prod.IsolatedRepo` patch `REPO`, `STORE_ROOT`, `EVIDENCE_ROOT`, `INDEX_FILE`, `RETAIN_ROOT`, `WINDOW_EVIDENCE`. In-model check: the four host suites (`test_q1e_driver test_q1e_window test_q1e_prod test_q1e3`, 247 tests, OK) were run in a scratch copy of the tree; no file under the copy changed. Residual reads only: the defaults `compare(root=STORE_ROOT)`, `load_index(path=INDEX_FILE)` etc. are bound at import and are not affected by the patch; they read, never write. |
| 6 figure denominator | FIXED, superseded by v2.4 | `figure_population` from the entity rows (1023-1032); the per-document ranking was replaced by `pair_ranking`. |
| 7 S24 scope at run time | FIXED | `relation_scroll_kbs` + `s24_scope_row` (3474-3515), fed per case from the L/P stores, with the run's `graph_gate.datasets`; coverage rows include `s24_scope`. compare_criteria_2b: `tcm-q1-doc-r0` failed ("no graph-row gate"), as the report states. |
| 8 gated datasets into the snapshot | FIXED | `run_references` returns `graph_gate.datasets` → `snapshotted` → `phase_snapshot(gated=…)` → `take_snapshot` (q1e_data_gates.py:612). |
| 9 unclosed reads | FIXED | `amendment` walks the chain with `read_json` (4149-4150), which uses `with open`. |
| 10 legacy fixture | FIXED | test_q1e_prod.py:717 has the provider-instance shape. The remaining `98` values at 215/230 belong to the usage-record tests, not the instance rewrite. |

## Snapshot anchoring: is it sound for a single-window full matrix?

The data anchor is sound; the failure accounting at compare is not yet (findings 1-2).
- Every `before` is compared with the data-gates snapshot, always. A `before` with problems aborts the phase before
  its body runs and before any `after` is written.
- Every `after` is compared with its own `before`. An `after` with problems is never a reference (F2-1 kills the
  mutant). A clean `after` therefore equals its `before`, which equals the data-gates snapshot on every compared field
  (documents, counters, universe, graph, both sides). The "latest clean after" reference is redundant by construction:
  it cannot launder drift, whichever block, label or failed-for-other-reasons phase it comes from. Its ordering
  (`at`, then mtime) does not matter.
- Retried and relabelled phases: a persistent drift fails every later `before`; a drift that appeared inside a phase
  and reverted marks only that phase failed (its `after`). That result must then be visible to compare, which is
  where findings 1 and 2 sit.
- Coverage: P1, P2, P3, P4, prod-rerun and the probe are wrapped by `snapshotted`; derive-lf reads host files only
  and is not wrapped (it still passes `open_phase`'s data-gates and idle checks). Drift that appears and reverts
  between two boundaries is not seen, as the report states.
- Fields compared once only in the data gates, not per phase: the SPLADE/rag-res files and the lab's
  `visual_graph_sources`. The graph digest is re-checked per phase.

## v2.4 pair ranking
- Score `deg(a) + deg(b) - 2·w(a,b)` over cross-document figure edges equals the edges leaving the pair, either
  direction; within-document edges are dropped (`da == db`); each relation row counts once (reciprocal rows count as
  two edges, uniformly for all pairs). Share = figures of the pair's population with a partner other than the pair
  mate, over the population. Order: score, share, ids (modulo finding 4). Candidates: all 1,485 pairs of the 55
  manifest documents; the pre-check walks the ranking in order. Top 10 and the rule text are in `cases.json`
  `tcm_pair_ranking`.
- Evidence: `cases.json` sha256 `a9fb6285…`, `cases_fix2.json` `9158e52f…`, `cases_fix1.json` `6c46a454…`,
  `cases_step1.json` `977823cb…` (all match the report). Only the four `tcm-q*-doc-r*` cases differ between
  `cases.json` and `cases_fix2.json`; they name `69f1d25c…` + `9a20eeb8…` (score 6,325, share 0.853, 0 intra-pair
  edges). Pre-check: the first pair passed, 50 chunks for q1 and q2.
- Observation for the operator, not a defect: the top pair's score includes the edges from `9a20eeb8…` to its
  near-duplicate `9af98282…`, which stays outside the pair. Those S25 neighbours are out of the subset, which is
  what F-Q-16 needs to be exercised.

## Verified clean
- Data-gates `stop`, cases binding and criteria checks as tabled above. `cmd_compare` refuses an existing
  `summary.json` before computing; `cmd_data_gates` never overwrites `data_gates.json`.
- compare_criteria_2b `summary.json`: `cases_file` = `cases_step1.json` (`977823cb…`); criteria chain `criteria.json`
  (`ff18845a…`, registered 10:14:54Z, before P1's 10:19:02Z) + `criteria_2.json` (amends it, ruling present);
  `data_gates_pass` false (no graph-row gate, no snapshot); `full_matrix_verdict` false; partial, 5 of 82; (b) 15/15
  under `set`; `s24_scope` 1 failed. blocks.json `phases_ok` all true for the smoke.
- Doc diffs (README.md test list, go_lab_rebase_prompt.md window paragraph) match the code.
- No credentials in the scoped evidence (pattern scan for API keys, bearer/JWT tokens; the hits are field names such
  as `token_num`).

## Tests touched
test_q1e_driver.py, test_q1e_prod.py, test_q1e_window.py (modified); test_q1e3.py (new); q1e2/q1e2b/q1e3 mutation
checks. In-model: the four host suites ran in a scratch copy, 247 OK, no writes into the copy's tree. Codex ran
no suites (no-write reproductions only). Mutation checks not re-run here; the main session reports 65/65, 148/148
and 119/119.

## Verdict
REWORK (Codex's independent verdict was also REWORK).
- Findings 1 and 2 (High) are the half of fix1 #1 that is still open. That finding was rated High for exactly this
  compare-side gap: a phase whose `after` failed the data gate can reach a clean-looking compare. Through the split-label
  P4 retry it is hidden from `phases_ok` (finding 1). In every phase it is ignored by `full_matrix_verdict`, by
  `summary.json` and by the acceptance conditions (finding 2). This is the stop path v2.3 set out to close, so the
  step-1/fix-1 convention applies: a gap in the data gate's stop path means REWORK.
- Finding 3 leaves fix1 #4 partial.
- The data anchor itself is sound (see "Snapshot anchoring"). The other eight fix1 findings are fixed in code.
- Scheduling note for the operator: findings 1-3 sit in compare-side code (`block_phases_ok`, the verdict,
  `first_phase_start`). They read evidence the phases already write, so the fixes would not invalidate the phase
  evidence of a matrix run. Finding 4 does not change the current `cases.json`. Findings 4-8 can ride along. One
  short fix round with tests and mutants for 1-3, then a targeted re-check.
