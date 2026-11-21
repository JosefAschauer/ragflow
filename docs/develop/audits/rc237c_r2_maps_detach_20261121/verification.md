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

## Astra diff review (gpt-6-astra, one pass): SHIP WITH FIXES

Questions 1-4 came back clean: no wait-forever, no missed flight, no stale maps, safe clear-before-close, no
goroutine leak, no test race. Findings:
- **F1 (applied).** P6 and P6b could pass through a cache hit if the second goroutine was scheduled late.
  - Fix: the joining `Await` now runs synchronously with a 50 ms deadline while the flight is held. The cache cannot
    fill while the flight is held.
  - It must time out without its own probe call, and `inFlight()` must still be the same channel.
  - Re-run: route and handler under `-race -count=20`, ok. M3 run 5 times: killed 5/5 (`…AwaitSingleFlight`,
    `…AwaitJoinsRefreshAsync`).
- **F2 (accepted, recorded).** The detached flight's busy backoff doubles without a cap, up to 64 s within the
  120 s budget.
  - Effect: a worker that frees up during a long sleep goes unseen for up to about 57 s, longer than R2's 30 s wait.
  - `ErrBusy` needs the probe queue full: 2 deep, with no queue timeout (`fork_sidecar_config.go:155`,
    `pool.go:356`). A job holding the worker therefore normally leaves R2's call queued, not busy.
  - The backoff is shared with `RefreshAsync` (R3, pre-existing) and with the job gate. No cap was added.
- **F3 (no action).** This is the remaining-risk item of the design (budget deadline during an exchange).

The full astra report was in the session scratchpad; this section keeps its conclusions.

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
