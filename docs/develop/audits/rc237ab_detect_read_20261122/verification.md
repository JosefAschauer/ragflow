# RC-237 (a)/(b) lab side: verification (2026-11-22)

Worktree `/home/jo/rf/ragflow_go-rc237ab`, branch `lab/rc237ab`, commit `e772073cc` (design r2 `bdb5c48f2`).
Every run went through `docker/go-lab-test.sh` with `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm` and
`LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision` (`build.sh --test` in the offline builder).

## Test runs

| Run | Packages | Result |
|-----|----------|--------|
| t1 | `./internal/forkeval/... ./internal/handler/... ./internal/server/api/...` | ok (11 packages) |
| t2 | symbols, jobs, handler, api; `-v -run 'TestDetect\|DetectReadError\|ConfigUnreadable\|TestStartForkEval'` | each new pin PASS; `TestDetectIsTheForks` (goldens) PASS |

The wp9 goldens are unchanged. gofmt is clean on the changed Go files.

## Pins

| Pin | Test |
|-----|------|
| S1 | `TestDetectIsTheForks` (error exactly on the two cells whose failing reader ran) |
| S2, S3 | `TestDetectJoinsReadErrors` |
| S4 | `TestForkEvalKBsConfigUnreadable` (`internal/server/api/fork_eval_kbs_test.go`) |
| H1, H2 | `TestStartCoverageAutoDetectReadError` |
| H3, H4 | `TestGetCoverageAutoDetectReadError` |
| H5 | `TestCoverageAutoConfigUnreadable` |
| J1 | `TestEvaluationDetectReadErrorKeepsDomains` |

## Mutants (each applied alone, then the file restored; script `mutants.py` beside this record)

| Mutant | Killed by |
|--------|-----------|
| M1 drop the KB read error | `TestDetectIsTheForks`, `TestDetectJoinsReadErrors` |
| M2 drop the meta read error | `TestDetectIsTheForks`, `TestDetectJoinsReadErrors` |
| M3 last error wins (no join) | `TestDetectJoinsReadErrors` |
| M4 always return an error | `TestDetectIsTheForks` |
| M5 `selectAutoMap` ignores the error | `TestStartCoverageAutoDetectReadError`, `TestGetCoverageAutoDetectReadError` |
| M6 `auto_ready` omitted on a transient error | `TestGetCoverageAutoDetectReadError` |
| M7 `RefreshAsync` on the error path | `TestGetCoverageAutoDetectReadError` |
| M8 config refusal answered as transient | `TestCoverageAutoConfigUnreadable` |
| M9 adapter forwards the refusal unwrapped | `TestForkEvalKBsConfigUnreadable` |
| M10 runner drops the domains on error | `TestEvaluationDetectReadErrorKeepsDomains` |
| M11 handler resolves domains before the error | the three handler tests |

## Sol diff review r1 (`review_sol_diff_r1.md`): SHIP WITH FIXES, both applied

- F1 (Low): `RefuseProfile` also covers invalid UTF-8, a lone surrogate, depth > 256 and malformed JSON, so "not a
  JSON object" was too narrow. `ConfigUnreadable` and `ErrConfigUnreadable` now say "cannot be parsed as a JSON
  object"; S4 adds an invalid-UTF-8 case. The classification is unchanged.
- F2 (Low): the `GetCoverage` doc and the `useCorpusCoverage` JSDoc now name the transient read error.
- t3 after the fixes: the t1 packages, ok (11 packages); gofmt clean.

## Not verified

- No live read failure: the transient and permanent answers are verified by pins only.
- RC-237 (a)'s text is unchanged; it lands with prod's commit through the vendor route.
