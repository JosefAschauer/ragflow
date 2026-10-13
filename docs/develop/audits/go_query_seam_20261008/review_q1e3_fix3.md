# Review — Gate Q1-e3 fix round 3 (targeted re-check; working tree on HEAD 107637749, 2026-10-13)

Reviewer: codex gpt-6.1-sol (profile: default), merged with an in-model pass. Every finding was re-checked against the
code; findings from the in-model pass alone are marked [in-model]. `git status --short` after Codex was identical to
before (Codex wrote no files). In-model mutants were run in a scratch copy of `vision_sidecar/` (no file in the
repository changed).

Scope: the 8 findings of review_q1e3_fix2.md; the route "a phase failed (ok false, aborted, or a non-empty data_gate
before/after) -> full_matrix_verdict false and acceptance fails" for P1, P2, P3 (ro-only), derive-lf, P4 (same label
and split label) and probe-rerank; the probe's vacuous pass; the P4 "production side raised" caveat; F3-* mutants;
smoke compare_criteria_2c vs 2b. Contract: q1e3_plan_v2_3.md, _v2_4.md over the earlier plans; report section "Fix
round 3".

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low (Codex: High; downgraded, see note) | vision_sidecar/harness/q1e_driver.py:3610-3614, 3870-3893, 4153-4165 | `acceptance_conditions` covers only P2, P3 (ro-only) and P4 (both results when split). A failed P1, derive-lf or probe leaves `acceptance.all_pass` (and `summary.json` `acceptance_all_pass`, and `cmd_acceptance`'s exit code) true while `phases_ok`, `coverage.phases_pass` and `full_matrix_verdict` are false. Codex reproduced it with the real functions. | Not a soundness hole: q1e3_plan.md:120 defines acceptance as "`all_pass` for every production phase"; P1 and derive-lf are lab/host phases and the probe runs the host model server, none of which produces the production acceptance inputs. The stop route for those three is the verdict, which is complete (below). Fix: state it where acceptance is read: the `acceptance_conditions`/`cmd_acceptance` docstrings and the report say acceptance is production-scoped and that a block passes only with `phases_ok` and acceptance both true (`cmd_compare`'s stdout already prints `coverage`, which carries `phases_pass`). | VERIFIED |
| 2 | Low [in-model] | q1e_driver.py:3511-3515 (`block_phase_results`, same-label P4); vision_sidecar/test_q1e3.py:1352-1440 | No test fails the verdict on a same-label windowed P4 whose production side failed. Mutant M5 (`rows["p4"] = phase_result_row(windowed, side="lab")`, i.e. the verdict reads only the lab side) survives test_q1e3 + test_q1e_prod + test_q1e_driver. The acceptance would still catch it (phase_evidence reads the whole windowed result), but the verdict link is unpinned. | Subtest in `test_a_failed_after_fails_the_verdict_and_the_acceptance`: windowed `result.p4.json` with `ok` false, `prod.ok` false, clean gate, T4P = T4L -> `phases.p4.pass` false, verdict false. Mutant. | VERIFIED (mutant run) |
| 3 | Low [in-model] | q1e_driver.py:3486-3489 (`phase_result_row`, `side` fallback) | The stated caveat ("a windowed P4 whose production side raised has no `lab` key, so `p4_lab` never passes") is true in code (no `lab` key -> the result's own `ok` false and `aborted` "phase body raised" are read) but unpinned: the only no-`lab` fixture is the before-abort shape, whose non-empty `data_gate.before` fails the row anyway. Mutant M2 (no `lab` key reads as ok/not aborted when `side` is given) survives. | Fixture `{"ok": false, "aborted": "phase body raised: X", "cases": {}, "run_failures": [], "data_gate": {"before": [], "after": []}}` with T4P != T4L -> `p4_lab.pass` false. Mutant. | VERIFIED (mutant run) |
| 4 | Low [in-model] | q1e_driver.py:3490-3491 (`gate_clean`, gated branch) | "A missing data gate on a snapshotted phase never passes" (report) is true in code (`== []`) but unpinned. Mutant M1 (`not before and not after` for gated phases, so a result without `data_gate` passes) survives. Every snapshotted phase writes `data_gate` today, so no current evidence is affected. | Subtest: a P2 (or P1) result `{"ok": true, "aborted": null}` without `data_gate` -> row `pass` false, verdict false. Mutant. | VERIFIED (mutant run) |
| 5 | Low [in-model] | q1e_driver.py:3928-3929 (`phase_evidence`, `windowed`) | The intended recovery path (windowed P4 whose production side alone failed + clean prod-rerun) is pinned for the verdict but not for the acceptance: mutant M4 (`phase_result_row(spec["windowed"])` without `side="lab"`, which would make every split-label P4 fail acceptance) survives. Over-strict direction, not a hole. | In `test_a_split_label_p4_reads_the_windowed_result_too`, after the "production side alone failed" rewrite, assert the acceptance does not name "windowed P4 (lab side)". Mutant. | VERIFIED (mutant run) |
| 6 | Low [in-model] | q1e_driver.py:3946-3947 | `acceptance_conditions`'s docstring names `dry_run_layout, rerun_layout`, which no longer exist (`block_layout` is the only builder). The function was edited this round (ro-only problems, 3955-3957), so AGENTS.md's doc-comment rule applies; the report lists it as "unrelated, not fixed". | Reword to `block_layout`. | VERIFIED |

Mutant runs (scratch copy, suites test_q1e3 + test_q1e_prod + test_q1e_driver; the scratch copy excludes `vendor/`, so
the two VendoredAssertionTests fail in the baseline and are ignored): M1 survived, M2 survived, M4 survived, M5
survived; M6 (vacuous probe rule without `cases is not None`) killed by PhaseRouteTests and ScopeAndPhasesTests.

## Previous findings (review_q1e3_fix2.md)

| # | Status | Evidence |
|---|---|---|
| 1 split-label P4 | FIXED | `block_phase_results` (3510-3515): T4P == T4L -> `p4` from `p4_<T4L>/result.p4.json`; else `p4_lab` = that file's `lab` side with the file's own `data_gate`, `p4_prod` = `p4_<T4P>/prod/result.p4.json`. `block_layout` adds `windowed` (3890-3891), `phase_evidence` reads it (3928-3929). Test + F3-2/F3-3b/F3-3c. |
| 2 phases into verdict/summary/acceptance | FIXED for the verdict and summary; acceptance covers the production phases (finding 1) | `coverage.phases_pass` and `full_matrix_verdict` require every block's `phases_ok` (3654-3659); `split_compare` writes `phases`, `phases_ok` (4054-4055); `phase_evidence` reads `ok`, `aborted` and both gate lists for P2/P4 (3926-3927), ro-only P3 too (3955-3957). Test + F3-1/3/3d/3e/9/9b/10/11. |
| 3 relabelled P1 start | FIXED | `p1_directories` + `first_phase_start` take the earliest idle-check time over every `p1`/`p1_*` of the run (4060-4083); taking other blocks' P1s too is the stricter direction. Test + F3-4. |
| 4 rounded share | FIXED | Sort key `-Fraction` (1066-1069), recorded `round(float(share), 6)`. Test + F3-5. |
| 5 data-gates docstring | FIXED | q1e_data_gates.py:22-26 and `run_references` docstring (645-649). |
| 6 pre-check rule | FIXED in code | `precheck_record` (1091-1094) per dataset from `SUBSET_RULES`; the existing precheck evidence is not regenerated (stated). F3-6. |
| 7 binding tests | FIXED | `CasesBindingCommandTests` (both commands, production calls stubbed) + F3-7a/7b. |
| 8 prod-rerun after | FIXED | `run_references` walks `<dir>/prod/resnapshot_after.json` (656-657). Test + F3-8. |

## The route, phase by phase (verdict)

`compare` -> `block_phase_results(block, bcases)` -> `phases_pass` -> `phases_ok` -> `coverage.phases_pass` ->
`full_matrix_verdict` (3612-3659). `phase_result_row` passes only with `ok is True`, no `aborted`, and (gated) both
`data_gate` lists exactly `[]`; a missing file is `aborted: "result missing"`.
- P1, P2, P3, probe: the current label's directory (`phase_dir`/`block_paths`); a relabel moves the store labels with
  the directory (RELABEL, 562-564), so an older label's result is never a dependency of a compared store. A relabel
  without a retry leaves the result missing -> fails. P2 prod-rerun writes `result.p2.json` into `p2_<new P>` (finish
  name "p2"), read there.
- P3: XL and XP relabel together; one `result.p3.json`, doc-level `ok` = both sides, data gate its own.
- derive-lf: `gated=False` (it runs under no snapshot; its fixture has no `data_gate`); `ok` must be true. F staleness
  against L is re-checked at compare (`f_provenance`, 3270).
- P4 same label: whole windowed result (doc-level `ok` = lab and prod; after-drift sets doc `ok` false, 1308-1309).
- P4 split: windowed lab side + its data gate, and the rerun. A before-abort or a body that raised writes no `lab` key
  -> the doc's own failed `ok`/`aborted` are read -> never passes (finding 3 pins it). Relabelling `p4-prod` back to
  T4L's label simply returns to the windowed reading; `prod-rerun` then refuses the non-empty `p4_<T4L>/prod`.
- Data gate: a before-abort result has `{"before": [...]}` and `aborted`; an after drift has `after` non-empty and
  `ok` false. Both fail.
- Caller: `cmd_compare` is the only production caller of `compare`; it passes the bound cases file (sha-checked per
  block, 4132-4133) and `block_cases` refuses missing ids (634-641), so `bcases` is never None or short.

## Probe vacuous pass (design addition)

Safe. The vacuous branch (3506-3509) needs `cases is not None`, the result file missing (`ok` None, `aborted` "result
missing") and no case of the block with a truthy `rerank`. `probe_picks` selects on the same `c["rerank"]` truthiness
(2423), and `cmd_probe_rerank` raises `DriverAbort` before `snapshotted` when there is no pick (2463-2465), so a
no-rerank block can never have a probe result. A rerank-on block with a lost, relabelled-but-not-rerun or never-run
probe fails, and so does a rerank-on block whose M holds no rerank exchange (the probe aborts, the row stays missing):
conservative. A result file present but unreadable on a no-rerank block reads as missing and passes vacuously; that
block cannot produce a probe result at all, so nothing is laundered. F3-11 and the unknown-cases assertion pin it.

## P4 "production side raised" caveat

Conservative, not a hole. `snapshotted` (1305-1306) replaces the result with `{"ok": false, "aborted": "phase body
raised: ..."}` and no `lab` key, so `p4_lab` fails whatever the prod-rerun does; the T4L/T4M stores of that attempt
can only be accepted through a whole-P4 relabel and retry. Finding 3 asks for the pin.

## F3 mutants

Observed here: 17/17 F3 mutants killed. Each was applied (single-match anchor asserted) to a scratch copy of
`vision_sidecar/` and its named test(s) run; the 9 named tests pass unmutated (baseline OK), and every mutant fails
each of its named tests. Codex also read each anchor against its test. They break the real links for findings 1-8.
Gaps: findings 2-5 (M1, M2, M4, M5 survive).

## Smoke compare_criteria_2c vs 2b

13 gate/detail files byte-identical (`deviations`, `drift`, `fq16`, `fq16_drift`, `gate_a_encode`, `gate_a_qdrant`,
`gate_a_qdrant_p4`, `gate_b`, `gate_c`, `gate_d`, `gate_rerank_transcript_d`, `gate_s24_scope`, `v3_flags`).
`summary.json` differs only by added `coverage.phases_pass`, `phases`, `phases_ok` and the label; `blocks.json` only by
added `smoke.phases` and `phases_ok` changed from the old per-phase dict to `true`. 2b's files all carry mtime
2026-10-13 13:50:52 UTC (preservation cannot be proved beyond that without an earlier hash). 2c: every row passes, P4
read from `p4_smk2/result.p4.json` (T4L = T4P = SMK2), `phases_ok.smoke` true, `full_matrix_verdict` false (partial,
no graph-row gate), as the report states.

## Verified clean
- The verdict route for all six phases and both P4 shapes (above).
- `first_phase_start`, `criteria_chain` base/amendment checks against the earliest P1 start.
- `pair_ranking` exact order; `precheck_record`; `run_references` prod walk and docstrings.

## Tests touched
test_q1e3.py (PhaseRouteTests, CasesBindingCommandTests, PrecheckRecordTests, RankingTests, ReferenceTests),
test_q1e_prod.py (acceptance fixtures), q1e3_mutation_check.py (F3-1 ... F3-11). In-model: baseline of the three
suites in a scratch copy, 208 tests, only the two vendor-dependent tests fail (vendor excluded from the copy); five
extra mutants run as listed.

## Verdict
ACCEPT-WITH-FIXES under the plan's production-scoped acceptance (q1e3_plan.md:120); REWORK under the literal brief
wording "full_matrix_verdict false AND acceptance fails" for P1, derive-lf and the probe. The code evidence is the
same either way; the operator picks the contract. (Codex's independent verdict: REWORK, on finding 1 alone, rated
High.)
- The stop route "phase failed -> full_matrix_verdict false" is complete for P1, P2, P3, derive-lf, P4 (both shapes)
  and the probe; the acceptance fails for every production phase (P2, P3, P4 including the windowed lab side). The
  probe vacuous pass and the P4 caveat are conservative.
- Codex's High is downgraded because the plan scopes acceptance to production phases and the verdict already fails;
  the fix is a docstring/report statement that a block passes only with `phases_ok` and acceptance both true. If the
  operator instead wants acceptance itself to fail on P1/lf/probe, that is a contract change for the plan, not a
  defect of this round.
- Findings 2-5 are test/mutant pins for behaviour that is correct in code today; finding 6 is a stale docstring.
  None needs a new phase run.
