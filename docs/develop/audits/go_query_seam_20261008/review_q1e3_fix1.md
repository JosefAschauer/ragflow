# Review — Gate Q1-e3 fix round 1 (working tree on HEAD 107637749, 2026-10-13)

Reviewer: codex gpt-6.1-sol (profile: default), merged with an in-model pass. Every finding was re-checked against the
code; findings from the in-model pass alone are marked [in-model]. After Codex finished, `git status --short` showed the
same tree (Codex wrote no files).

Scope: `git diff` of vision_sidecar/harness/{q1e_driver,q1e_lab_window,q1e_prod_retrieval,q1e2_mutation_check,
q1e2b_mutation_check}.py, vision_sidecar/test_q1e_{driver,prod,window}.py, README.md, go_lab_rebase_prompt.md;
untracked q1e_data_gates.py, q1e3_mutation_check.py, test_q1e3.py; evidence q1e3/ (cases*.json, criteria*.json,
blocks.json, fix1/, r20261013t101454/compare_criteria_2/). Contract: q1e3_plan_v2_3.md on q1e3_plan.md, _v2, _v2_1,
_v2_2; previous review review_q1e3_step1.md.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High | vision_sidecar/harness/q1e_data_gates.py:627-643, 616-618 | v2.3 (finding 3) defines the fixed reference as the data-gates record **and** the previous phase's `after`. `run_reference` returns only the newest `resnapshot_after.json` that has a `doc`. It does this even when that `after` recorded problems. It falls back to the data-gates snapshot only when no phase has written an `after` yet. Scenario: P1's `after` shows a changed lab counter, universe or graph value, so P1 is marked failed with `data_gate`. The operator runs `blocks relabel --phase p1` and retries. The retry's `before` is compared with the drifted `after` and passes, and compare's `phases_ok` (`block_layout`, q1e_driver.py:3687-3708) reads only the P2/P3/P4 results under the current labels (it never reads P1's result). The drift is accepted, and the data-gates values are never asserted again after the first phase. Codex reproduced the selection with a no-write mock. | Compare every `before` against both the data-gates snapshot and the previous `after`, and never use an `after` with problems as a reference. Test: a drifted `after` followed by a retried phase must fail the retry's `before`. Add a mutant. | VERIFIED |
| 2 | Medium | q1e_data_gates.py:640-642; q1e_driver.py:1220-1247, 2166-2167, 3939-3961 | [in-model] No phase reads `data_gates.json` `stop`. When the data gates fail on the graph-row gate, the files, the lab selection or the recount, they exit 3 but still write the snapshot. `run_reference` then hands that snapshot to P1, whose `before` equals it, so P1 starts. P3 reads the same file for has_id without checking `stop`, and compare and acceptance never read it. v2.3 says the full matrix stops on a graph-row gate failure; today only the operator noticing exit code 3 enforces that. | `run_reference` (or `open_phase`) refuses when `data_gates.json` is missing or its `stop` is non-empty. Compare adds a per-run `data_gates` row, and the full-matrix verdict requires it. Test + mutant. | VERIFIED |
| 3 | Medium | q1e_driver.py:1816-1819, 1198-1204, 3897-3923, 4125-4141; evidence r20261013t101454/compare_criteria_2/summary.json | Concern B. Nothing binds a block or run to the cases file its P1 ran. `blocks add` records no sha256, every phase and compare call `load_cases(args.cases)` without a check, and `summary.json` records neither the path nor the hash. This round regenerated `cases.json` (sha256 `6c46a454…`; the TCM document_ids cases now name `9af98282…`/`f9478b05…`). The smoke ran `cases_step1.json` (`977823cb…`; `98f51b90…`/`69f1d25c…`), and its P1 response for `tcm-q1-doc-r0` names exactly those two documents. `compare_criteria_2` shows `lab_out_of_subset: []` and F-Q-16 `unexercised`, so it must have used `cases_step1.json`. Codex recomputed both: with `cases.json`, F-Q-16 becomes `failed`. The re-evaluation is correct, but only the report's prose says which file it used. Failure modes: (i) a compare against the wrong file recomputes X (`derive_filtered(lab_l, c)`) and the leak check (`fq16_row`) on a subset the run never sent, in either direction; (ii) a P2/P3/P4/derive-lf run against a different file than P1 sends production other document_ids than the lab saw, and gate (a) blames the difference on the wrong cause. | At `blocks add`, record `cases: {path, sha256}` per run/block. `open_phase`, `cmd_derive_lf`, `cmd_compare`, `cmd_acceptance` and `cmd_gate_c_vectors` refuse a `--cases` whose sha256 differs. Compare writes the path and sha256 into `summary.json`. Backfill the smoke entry in `blocks.json` with `cases_step1.json`'s sha256, and add the cases provenance to the `compare_criteria_2` record (or redo it with the binding). | VERIFIED |
| 4 | Medium | q1e_driver.py:3868-3895, 4213-4214 | Finding 9 is only partly fixed. `criteria_chain` checks the timing and ruling of amendments, but not the base file. Codex: a new base file registered after P1 with `gate_b.exact_tie_order: set`, with no amendment and no ruling, is accepted (no-write reproduction). In addition [in-model], `--criteria` is optional: a compare without it records `criteria: []` and applies the code default `exact`. A compare given only `criteria.json` while `criteria_2.json` exists is not detected. | Require the base file's `registered` to be earlier than every block's `first_phase_start`, and require it not to carry `amends`. Require `--criteria` for a non-partial compare. Test + mutant. | VERIFIED |
| 5 | Medium | vision_sidecar/test_q1e_prod.py:1163-1168; vision_sidecar/test_q1e3.py:59-64, 1071 | Concern A, a regression from step 1. `repo_tmp()` creates directories under the live repository's `.runtime/q1e-tests`. In the lab image `REPO` resolves to `/` (the sidecar is at `/sidecar`), so the tests need a writable container root. With `--read-only` they fail with `OSError: [Errno 30] Read-only file system: '/.runtime'` (main session: 27 errors; Codex reproduced it on 2 selected tests). Correction to the brief: the README's suite invocation (README.md:167-174) has no `--read-only` and runs as uid 0, so the recorded 164 OK is consistent with that invocation. The defect is the dependency on a writable live tree. Host runs also write into the real checkout. | Add a test base that points `drv.REPO` (and the derived module constants the tests touch: `STORE_ROOT`, `EVIDENCE_ROOT`, `INDEX_FILE`, `RETAIN_ROOT`) at a `tempfile.mkdtemp()` and restores them in tearDown. `resolve_rundir`/`block_of`/`index_add_block` read `REPO` at call time, so this is enough. The `../outside` skip at test_q1e3.py:1071 then goes. Also run the lab-runtime suite with `--read-only --tmpfs /tmp`. | VERIFIED |
| 6 | Low | q1e_driver.py:1003-1024 | Ruling 4 is "that number's share of d's figure entities". `cross_document_ranking`'s denominator counts only the figures that appear in some visually-similar relation row, not d's whole figure population. A document with 100 figures, one of them cross-document and the others without visually-similar edges, scores 1/1 and outranks one with 5/10. Codex: the code differs from the contract. It is not shown that the chosen pair (`9af98282…` 1,432/1,433, `f9478b05…` 2,029/2,032) would change. If the visual graph gives every figure ≥1 neighbour, the two denominators are equal. | Count the figure population from the figure entity rows (or document that the graph is kNN with every figure as an endpoint, and assert that). Add an isolated-figure test. | VERIFIED (code); impact SUSPECTED |
| 7 | Low | q1e_data_gates.py:331-356; q1e_driver.py:3194-3292 | Concern D. G0 runs once per `data-gates` call. Production's order comes from one SELECT and its DESCRIBE plan (PRIMARY range, no ORDER BY). The lab's order is assumed from code (`sorted(kbs)`), not observed. No phase or compare checks the consequence at run time. If either side took TCM's config on an all3 case, S24 would run over kb_ids that include music. The 3,484 production-only music relation rows would then show in gate (a) only as an S25 difference later in the sequence. The tightened rule could class that as downstream, and P4 would pass it (for non-document_ids cases F is an identity copy of L). The import gap would be hidden. Low likelihood, but the report's "neither side can select" rests on that single observation. | In compare, fail a case whose L or P store holds a relation scroll (text collection, `knowledge_graph_kwd` relation) whose kb_ids include a dataset outside the run's `graph_gate.datasets`. For the all3 block that means "no S24 on either side". Record it as a row. | VERIFIED (no runtime check); impact SUSPECTED |
| 8 | Low | q1e_data_gates.py:593-597, 657-661 | [in-model] `take_snapshot`'s default `gated` is `gated_datasets(m, None)`, which ignores G0. The data-gates snapshot uses the G0-extended set. Today both are `[TCM]`. If G0 ever adds music, every `before` fails with "graph changed" because the key sets differ, and music's rows are never re-checked. That fails closed but gives a misleading reason. | Pass the data-gates record's `graph_gate.datasets` into `phase_snapshot`/`take_snapshot`. | VERIFIED |
| 9 | Low | q1e_driver.py:4007-4010 (`amendment`, not `criteria_chain`) | Concern C. The chain walk opens each file twice per level with `json.loads(open(...).read())` and never closes it. Both test logs show the ResourceWarning. No functional failure (Codex does not count it as a defect). | Read through a helper that uses `with open(...)`. | VERIFIED |
| 10 | Low | vision_sidecar/test_q1e_prod.py:717-719 | Finding 12 is only partly fixed: the model-instance rewrite test still uses the legacy `"id": 98` / `increase_usage_by_id(98, …)` shape. It is a cleanup leftover, not a functional defect. | Use the provider-instance shape (no `id`). | VERIFIED |

## Previous findings (review_q1e3_step1.md)

| # | Status | Evidence |
|---|---|---|
| 1 graph rows / universe premise | FIXED | `graph_filter/graph_digest/graph_values/graph_problems`, `lab_visual_graph_sources` (q1e_data_gates.py:258-315), stop at 667-671. The literal/graph/plain/reachable counts go into every `before_after` (578-580). Docstring and `universe_rule` reworded. fix1 record: TCM 38,796 rows, digest `ada7b69e…` on both sides, stop `[]`. |
| 2 coverage | FIXED | `coverage_rows` + `coverage{}` (q1e_driver.py:3404-3410, 3455-3488), written to summary.json. compare_criteria_2: compared 5, missing 77, partial. |
| 3 snapshot anchoring | PARTIAL | Finding 1 above. |
| 4 lab selection | FIXED | `lab_snapshot` reads every document of the selected kbs; `lab_selection_problems` (q1e_data_gates.py:532-553). |
| 5 try/finally, exceptions | FIXED | `snapshotted` (q1e_driver.py:1238-1247); `phase_snapshot` catches `Exception` (q1e_data_gates.py:619-620). |
| 6 fq16 F gate before empty X | FIXED | q1e_driver.py:3174-3175; V3 killed. |
| 7 relative rundir | FIXED | `resolve_rundir`/`index_add_block` (586-596, 654-655); blocks.json is relative. |
| 8 window mutants, S0 | FIXED | W-a…W-e, S0 present and killed (verify/fix1/mutation_q1e3.log). |
| 9 criteria amendment route | PARTIAL | Finding 4 above; the tie rule is read from `gate_b.exact_tie_order` (3418), `tie_order_equal` (2898-2910). |
| 10 F provenance | FIXED | `f_provenance` (3183-3191): P4 refuses (2317-2319), and compare fails gate d (3263-3265). |
| 11 split_at_s25 boundary | FIXED | B1/B2 killed. |
| 12 superseded fixtures | PARTIAL | Finding 10 above. |
| 13 guard re-read before insert | FIXED | q1e_lab_window.py:787-790; W-e. |
| 14 proof label | FIXED | q1e_driver.py:659-661; R9. |

## Verified clean
- Tie rule: maximal equal-score runs, with the same score sequence, start positions and member sets. A tie group
  crossing the limit has different members and fails. Only an exact mismatch reaches the set check, and
  `tie_groups_reordered` is recorded. Under `exact` the old behaviour stays (K6).
- G0 inputs match the fork: `search.py:435-443` takes `parser_configs[0]` of the enabled kbs, and
  `canonical_query.py:469-478` sorts by id. fix1 `g0`: Psychology first on both sides, PRIMARY range plan, no S24.
- `cmd_cases` requires the TCM graph gate to have passed and `stop` to be empty before ranking (1148-1153).
  `ranked_subsets` keeps only documents with a cross-document figure.
- `s_db_change` re-reads the `default` guard before the first write. `resolve_prod_rerank` asserts exactly one row per
  lookup and the landing ids.
- Doc diffs (README.md, go_lab_rebase_prompt.md) describe the window's provider-instance rows, the guard and the
  landing check consistently with the code.

## Tests touched
test_q1e_driver.py, test_q1e_prod.py, test_q1e_window.py (modified); test_q1e3.py (new). Not re-run in full here. The
main session reports host 286 OK and mutation 65/65, 148/148, 102/102. Codex ran three targeted tie and boundary tests
(pass) and reproduced concern A on two tests under `--read-only`. That reproduction means Codex launched a throwaway
container from the lab image (`docker run --rm`, sidecar mounted read-only); it reports no lab-stack or production
access, and the working tree was unchanged afterwards.

## Verdict
REWORK. This follows the step-1 convention: a soundness gap in the data gate that blocks the full matrix means REWORK.
- Finding 1 (High) leaves step-1 finding 3 only partly fixed. Finding 2 means the data gates' `stop` is never enforced.
  These are the gaps v2.3 set out to close.
- Finding 3 leaves the compare input (the cases file) unbound, and finding 4 leaves step-1 finding 9 only partly fixed.
- Finding 5 breaks the `--read-only` test invocation.

The fixes are local to mechanisms that already exist, so a plan amendment is not needed. They need one more fix round
with tests and mutants and a short re-review before the commit and the full matrix. 6-10 are minor and can ride
along. Codex's independent verdict was also REWORK.
