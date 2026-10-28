# inv-199a implementation record (2026-10-28)

Implements `inv199a_design.md` under its "Frozen: requirements for the implementation" section (which overrides the
amendments), with `review_inv199a_design_r{1,2,3}.md` as the checklist. Branch `lab/inv199a`, worktree
`/home/jo/rf/ragflow_go-inv199a`. Stub-model turns only; no paid or live LLM call; no container or lab data touched.

## What changed

Worker (`vision_sidecar/canonical_answer.py`, `ANSWER.md` "Liveness frames"):
- Reviewed copies `_default_sse_idle_timeout` / `_sse_idle_timeout_for` (`chat_api.py:110-137`, `:140-144`; digests
  in `RouteCopyDriftTests`); the keepalive interval is read at call time (after `isolate()`), not at import.
- `Frames`: one `threading.Lock` over closed check, throttle, seq, encode and write of every frame; `closed` set by
  `draining` and the terminal. `reporting(llm_setting)` writes `bound` (idle 0 for negative/NaN/inf) and installs
  `liveness_reporter(self.alive)`; `alive` acquires non-blocking (a held lock drops the report), throttled to 1/s.
- `run_turn(…, reporting=None)`: the stream branch runs under `reporting(dia.llm_setting)` (lab lines; the fork's
  producer start). Non-stream turns carry neither `bound` nor `alive`.
- `handle`: `rerank_fallback = fallback + recorder.take()` before the drain; `draining` (kind final/error/boundary,
  the terminal's values) before `drain(loop)` for every non-retiring turn; the drain's own records join the terminal.
  A `draining` that does not encode downgrades to `{"kind": "boundary", "code"}` (r3 F8).

Go:
- `worker.Config.StreamFrames` (answer pool: `bound`, `alive`, `draining`; others none, frozen 8) relayed to the
  stream callback under the result limit; `Config.QueueTimeout` → `ErrQueueTimeout` (wait only); `contextFailure`:
  `ErrDeadline` for a deadline or a bare cancel, else the cancel cause (frozen 3), in `watch` and both `run` paths.
- `forkanswer`: `Activity`, strict `DecodeBound` (idle ≥ 0, keepalive > 0, ≤ 1e9 s), `DecodeAlive`, `DecodeDraining`
  (rebuilt as that kind's terminal through `DecodeTerminal`, retire set; frozen 4); `PoolAnswerer` enforces the order
  (one `bound`, `alive` after it, nothing but the terminal after `draining`; L8). `Answerer.Stream` gains
  `onActivity`. `Service.StreamContext` removed; `Service.DrainTimeout`/`Drain()`.
- `forkquery.Registry.Extend`; `lookup`, `Recheck` and `Gateway.bounded` (`remaining`) read the deadline under `r.mu`
  (frozen 2; no zero sentinel: bound 0 extends to now + 100 years).
- `forkRelay`: `context.WithCancelCause` stream context; outer cap `time.AfterFunc(answer.timeout)` stopped by
  `bound`/`draining` (fired first = deadline); `forkSilence` armed by `bound`, reset by `event`/`alive`, checked on
  the keepalive tick only (fork's clock), cut → `errForkSilent`; `draining` stops clock and cap, extends to drain +
  margin, starts `drain_timeout` → `errForkDrainTimeout`, answered from the held draining terminal through the
  existing kind/phase/mode paths; post-stream frames under `WithTimeout(ctx, margin)`; dispatch: client gone >
  gateway refusal > silent > drain timeout > deadline (frozen 3). Each keepalive send is bounded by one interval,
  so a client that stopped reading cannot stall the next check (L10).
- Config `fork_sidecar.answer.timeout` default 3600 s (outer cap), `queue_timeout` 900 s, `drain_timeout` 120 s.

## Shape table → pins

| # | pin |
|---|---|
| L1 | `TestForkSilenceL1AliveKeepsTheTurn` (70 alive-only units of 15 s, bound 20 s, 1050 s) |
| L2, L9 | `TestForkSilenceL2L9CutOnTheKeepaliveClock` (ticks 15/30/45, alive at 25: not cut at 30, cut at 45; fork comment, no end frame, no persist) |
| L4 | `TestForkSilenceL4NoBound`; worker `test_inv199a_a_stream_turn_announces_its_bound_and_a_non_stream_turn_none` (`grounding-off` → 0) |
| L5 | withdrawn (r2 am. 5) |
| L6 | worker `test_inv199a_l6_reports_are_throttled`; unit `test_alive_is_throttled_dropped_when_the_lock_is_held_and_after_close` |
| L7 | worker `test_inv199a_l7_a_report_after_the_terminal_writes_nothing`, `test_inv199a_no_report_after_draining` |
| L8 | `TestPoolAnswererLivenessProtocol` (16 cells), `TestStreamLivenessFrames` (query-shaped pool refuses) |
| L10 | `TestForkSilenceL10BlockedClient` |
| L11 | `TestStreamQueueTimeout` (queued → `ErrQueueTimeout`; leased computation past it → served) |
| L12 | `TestForkSilenceOuterCap` (no bound: today's turn; cap fired before a late bound → deadline) |
| thread report while the loop blocks (r1 am. 3) | worker `test_inv199a_a_report_from_a_thread_while_the_loop_is_blocked_reaches_go` |
| draining values / kinds (r3 F3, F7, F8) | worker `test_inv199a_draining_carries_the_terminal_values_as_of_the_drain`, `test_inv199a_setup_errors_and_bare_boundaries_drain_with_their_values`, `test_a_terminal_over_the_output_limit_…`, unit `test_a_draining_frame_that_does_not_encode_becomes_boundary`; Go `TestDecodeDrainingKinds` |
| drain stops the clock, drain timeout completion (r3 F2, F3, F9) | `TestForkDrainingStopsTheClock`, `TestForkDrainTimeoutAnswersFromDraining` (stream final, stream setup error, non-stream final, non-stream error, boundary) |
| precedence | `TestForkSilencePrecedence` (client gone, refusal over silent), existing `TestForkRefusalOutranksTheDeadline` |
| bound in a non-stream turn | `TestForkSilenceBoundInANonStreamTurn` |
| Extend, sentinel at the readers, race (r3 F1, r2 F3) | `TestRegistryExtend`, `TestRegistryExtendConcurrentReads` (`-race`) |
| causes in the pool | `TestStreamCancelCause` |
| delegation extension | `TestForkSilenceExtendsTheDelegation` |

## Mutation checks

Go (mutated file overlaid read-only in the builder; scratch script `mut/run.py`): all KILLED —
M1 no reset on alive (L1), M2 reset on keepalive send (L2/L9), M5 check on activity instead of the tick (L2/L9,
after the pin gained the extend count), M6 event send under the request context (L10), M6b keepalive send
unbounded (L10, after the pin ordered its ticks), M8 draining keeps the clock, M9 drain timeout ignores draining,
M12 bound 0 keeps the cap deadline (L4), M13 fallback not stopped by bound (L4, after the check moved inside the
turn), M10 pool admits any frame, M11 queue timeout off, M14 cause collapsed to ErrDeadline, M15 second bound
admitted, M16 Extend no-op, M17 lookup reads the deadline unlocked (`-race`).

Worker (mutated `canonical_answer.py` overlaid in the lab image; scratch `mut/pyrun.py`): all KILLED — P1 throttle
off (L6), P2 `closed` ignored by `alive` (L7), P3 `draining` leaves the stream open, P4 `draining` without the
recorder's pre-drain records (after the pin gained the `setup-fallback` error cell: a stream final's records are
already taken inside `run_turn`, an error turn's are not), P5 no `draining`, P6 no `bound`, P7 reporter not
installed (thread report).

## Runs

- `bash docker/go-lab-test.sh -count=1` (GO_LAB_BUILD build-rc2) over forkanswer, forkquery/..., service/...,
  handler/..., server/...: all ok. `TestForkSilence*|TestForkDrain*` `-count=3`: ok. Registry pins `-race`: ok.
- `revendor_r35/suite_run.sh <worktree> test_canonical_answer`: Ran 102, OK (skipped 2: the lab-database cells).
- `gofmt -l internal/`: clean. `python3 -B` throughout; no `.pyc` under `vision_sidecar/`.

## Recorded deviations and remaining risk

- No Go-side send timeout (frozen 1): no nginx in front of the lab API, so the fork's effective 60 s `send_timeout`
  is not reproduced. A blocked event send ends with the silence cut (bound > 0) or the outer cap (no bound yet); with
  bound 0 it is held until the client's connection ends.
- A stream turn cut for silence persists nothing (inv-199b); no 2 s incremental persist.
- The cut outcome is `silent` also when the stall was the client's (a blocked send stops frame reads).
- A drain timeout loses records a sibling adds during the cut drain.
- An always-alive stream turn holds the single answer worker (fork parity under D6).
- `isolate()` sets the worker's environment: `fork_sidecar.env` timeouts reach neither fork code nor the bound helper.

## Deploy (2026-10-28 11:09 UTC)

0 RUNNING `ingestion_task` (COMPLETED 116 / FAILED 9 / STOPPED 2). Backup
`ragflow-go-lab/backups/ragflow_go_20261028_pre_inv199a.sql.gz` (dump completed). Binary built from the worktree on
`build-rc2` (sha256 `660a637d…`), `--api/--admin/--ingestor/--syncer --help` print usage in `ragflow-go-lab-app:local`;
previous binary kept as `build/bin/ragflow_server.9aa4f.bak`. Merge `2cd50cdcd` into main (the sidecar mount), binary
in place, api/admin/ingestor recreated at once (the mixed window was the seconds between merge and recreate). Smoke:
4 workers ready, TCM/Psychology/music 30 chunks, reranked top 0.8947/0.8406/0.8359, log scan 0 in all three.
Live pairing on the stub dialog `4fd968f6…` (strict stub, no paid call): non-stream HTTP 200 (23.0 s) and stream HTTP
200 (21.7 s: a keepalive, the final frame, `data: true`); `fork answer turn` both `outcome final`, `retire false`,
`refusals []`; no answer-worker replacement after the turns (the strict relay admitted `bound` and `draining` from
the real worker). Lab config comment updated (backup `service_conf.go-lab.yaml.20261028_pre_inv199a`).

## Diff review r1 (`review_inv199a_diff_r1.md`, gpt-6-astra, SHIP WITH FIXES)

All four findings verified and fixed: (1) `worker.ErrQueueTimeout` → `FailDeadline` (the answer the turn budget
gave a queue wait before), row in `TestForkPoolErrors`; (2) `DecodeBound` refuses a null `idle_timeout` (pointer
decode; cell "bound null"); (3) `DecodeDraining` re-encodes without HTML escaping, so the relayed `Data` is the
worker's bytes (`TestDecodeDrainingKinds` with `<think>a&b`); (4) `w2d_design.md` A3/§6.3 point to the new bounds.
Pins (2) and (3) mutation-checked (KILLED). Touched packages re-run: all ok.

## Diff review r2 (`review_inv199a_diff_r2.md`, gpt-6.1-sol, SHIP; review cap reached)

r1 findings 1-4 verified resolved. R2-1 (Low): the re-encoder still escaped U+2028/U+2029 in the drained `Data`;
fixed by taking `Data` from the draining frame's raw bytes after the strict decode (pin: `TestDecodeDrainingKinds`
with a raw U+2028, mutant KILLED). Remaining risk: the recorded deviations above; `worker.ErrStopped` → `FailWorker`
is pre-existing and out of scope.
