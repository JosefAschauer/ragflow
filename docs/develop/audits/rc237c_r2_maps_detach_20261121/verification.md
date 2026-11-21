# RC-237 (c) verification (2026-11-21)

Worktree `/home/jo/rf/ragflow_go-rc237c`, branch `lab/rc237c-maps-detach`.

Every run went through `docker/go-lab-test.sh` with `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm` (that is,
`build.sh --test` in the offline builder).

## Test runs

| Run | Packages | Result |
|-----|----------|--------|
| t1 | `./internal/forkquery/route/... ./internal/handler/...` | ok |
| t2 | `./internal/forkeval/... ./internal/server/api/... ./internal/forkquery/... ./internal/handler/...` | ok (16 packages) |
| t3 | route + handler, `-race -count=20 -run 'Await\|RefreshAsync\|RefreshAfterFailure\|StartCoverage\|GetCoverageAuto'` | ok, no race reported |

## Mutants (each applied alone, then the file was restored from the commit)

| Mutant | Break | Killed by |
|--------|-------|-----------|
| M1 request-bound | `Await` calls `c.Get(ctx)` on the caller's context | P3, P4, P5, P6, P6b, P8, P9 (7 tests) |
| M2 no wait cap | R2 calls `Await(c.Request.Context())` | H3 `TestStartCoverageWaitIsBounded` |
| M3 own flight | `refresh()` never joins the flight in progress | P6 `…AwaitSingleFlight`, P6b `…AwaitJoinsRefreshAsync` |
| M4 no re-read | `Await` skips the cache re-read when ctx ends | P9 `…AwaitServesACacheFilledMeanwhile` |
| M5 R3 waits | R3 Auto calls `Await` after `RefreshAsync` | H4 `TestGetCoverageAutoProbe`, `TestGetCoverageAutoRefreshIsDetached` |

M2's first attempt failed to build because the mutant left `ctx` unused. It was re-run with `_ = ctx` and killed.

## Pin map

- P1 and P2: `TestSymbolMapsCacheAwaitHitAndMiss`.
- P3: `…AwaitCallerEndKeepsTheCall`.
- P4: `…AwaitDeadlineBoundsTheWait`.
- P5: `…AwaitFailedRefresh`.
- P6: `…AwaitSingleFlight`.
- P6b: `…AwaitJoinsRefreshAsync`.
- P7: `…AwaitZeroBudget`.
- P8: `…AwaitStaleGeneration`.
- P9: `…AwaitServesACacheFilledMeanwhile`.
- H1: `TestStartCoverageRequestEndNeverEndsTheProbeCall`.
- H2: `TestStartCoverageProbeCache`, whose busy retries now run under `RefreshBudget`.
- H3: `TestStartCoverageWaitIsBounded`.
- H4: the `awaits` counter in the G6b and G9 pins.
