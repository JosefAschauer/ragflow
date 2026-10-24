# W2d slice A — implementation note

Worktree `/home/jo/rf/ragflow_go-w2d`, branch `lab/w2d`, commit `d1f43c69e` on `0fda1738e`, 2026-10-23. Design:
`w2d_design.md` §4.1 (A1-A6), §5.1, §6, §7 slice A; reviews r1/r2 (N3 applied to the retire fixture). Slices B, C, L
not started. Nothing deployed; no container touched; `vision_sidecar/` unchanged.

## Files changed

| File | Change |
|---|---|
| `internal/forkquery/worker/pool.go` | `Config.CheckTerminal`; `Call`'s lease loop moved into private `run(ctx, request, use)`; `Call` = `run` + its result-frame check (unchanged); `Pool.Stream` (additive); `streamHead`; `Ready.Masked` logged at ready |
| `internal/forkquery/worker/process.go` | watchdog extracted as `watch`/`settle`/`stop`/`killed` (used by `call` unchanged and `stream`); `process.stream` + `relay`; `Ready.Masked`; grammar `retired [a-z_]{1,64}`; `exchange` untouched |
| `internal/forkquery/worker/frame.go` | `MaxEventFrame = 16 MiB` |
| `internal/forkquery/worker/pool_test.go`, `stream_test.go` (new) | fake worker's `answer` branch keyed on `chat_id`; pins A-P1..A-P10, A-P12 |
| `internal/forkanswer/contract.go` (new), `contract_test.go` | `Start`, `Database`, `AnswerFrame`/`Conversation` + `Encode`, `Event`, `Terminal`, `Persist`, `DecodeTerminal`/`CheckTerminal`/`DecodeEvent`, `NewPool`, `Answerer`, `PoolAnswerer` |
| `internal/server/config/fork_sidecar_config.go`, test | `ForkAnswerConfig`, `parseForkAnswer`, requirement checks in `parseForkSidecarConfig` |
| `internal/server/api/fork_retrieval.go` | returns `*forkGateway{registry, port}` (nil when query is off) |
| `internal/server/api/fork_answer.go` (new), test | `startForkAnswer`, `forkAnswerPoolConfig` |
| `internal/server/api/server.go` | `startForkAnswer` after `startForkValidate`, `defer stop` |
| `docker/compose.go-app.yml` | api joins `chat-stub`; `answer-db-password` mounted at `/run/secrets/answer-db-password` (file edit only; `docker compose config -q` passes) |

## Impact checked

CodeGraph CLI in the worktree (`codegraph callers`/`impact`): `Pool.Call` → `route.PoolWorker.Retrieve` (`route/frame.go:36`),
`visioncanonical` `Call`/`CallAdmit` (`admit.go:108, 116`), `validate` `Call`/`Validate` (`validate.go:173, 197`), tests
`pool_test.go` `callCtx`, `validate_test.go:204`; `process.call` → `Pool.Call` only; `process.exchange` → `call` only;
`stderrGrammar` → `spawn` only; `Ready` → `spawn`, `slot` log; `startForkRetrieval` → `startServer` (`server.go:98`, the
only caller, re-checked after the signature change); `ForkSidecarConfig` → `parseForkSidecarConfig`, the three
`startFork*`, `forkAdmitPoolConfig`, `forkValidatePoolConfig`, `forkAdmissions`, tests; `parseForkSidecarConfig` →
`ParseDocEngineConfig`, config tests. Method values of `Pool.Call`: none (grep for `.Call` not followed by `(` on pool or
worker receivers). Serena was not reachable from this agent (no MCP tool exposed); the method-value check is the grep.
Consumer suites run after the change (all `ok`): `visioncanonical`, `forksettings/...`, `ingestion/forkrun`,
`service/...`, `handler/...`.

## Shape table (row shapes × code paths, one pin each)

| Input shape | Path | Pin | Test |
|---|---|---|---|
| 3 events then `final` (literal spaced bytes, int > 2^53, `1.50`) | relay happy path, same pid next | A-P1 | `TestStreamRelaysEventsThenTerminal` |
| seq 1, 3 | head: seq | A-P2 | `TestStreamProtocolViolationsReplaceTheWorker/seq_gap` |
| event with foreign `request_id` | head: id | A-P3 | `…/foreign_id` |
| `fatal` (own id, seq 2) after one event | head: kind | A-P3 | `…/fatal_mid-stream` |
| unknown kind (`result`) after one event | head: kind | A-P3 | `…/unknown_type` |
| 17 MiB event, then `final` | event bound | A-P4 | `…/oversize_event` |
| 65 MiB terminal | frame bound | A-P4 | `…/oversize_terminal` |
| `final` with an unknown key, `CheckTerminal` set | strict terminal | A-P10 | `…/reject_me` |
| silent before the first frame, ctx 1 s | watchdog | A-P5 | `TestStreamDeadline/silent` (10 s hang guard) |
| one event then silent, ctx 1 s | watchdog | A-P5 | `TestStreamDeadline/sleep_mid-stream` |
| RSS over cap after `final` (RSS interval 1 h) | post-terminal RSS | A-P6 | `TestStreamMemoryAfterTheTerminal` |
| `final` retire true, fake sleeps until killed | retire | A-P7 | `TestStreamRetireReplacesTheWorker` |
| `onEvent` error on event 2 | consumer error | A-P8 | `TestStreamConsumerError` |
| exit 1 after one event, stderr `worker_crash` | crash | A-P9 | `TestStreamCrash` |
| `error`, `refused`, `boundary` terminals | terminal kinds | A6 | `TestStreamTerminalKinds` |
| existing `Call` cells | `Call` via `run` | A-P11 | all pre-existing `pool_test.go` tests |
| stderr `canonical-answer: retired final` | grammar | A-P12 | `TestStderrGrammarReadsRetirement` |
| answer block: 65 / 0 connections, unknown key, bad/long/non-string db_user, no endpoints, no db_user, bad endpoint, negative workers, zero timeout/RSS; workers without query; without python/dir; disabled block | config | A-C1 | `TestParseForkAnswerConfig` |
| `Start.Frame()` | contract | A-C2 | `TestStartFrame`, `TestForkAnswerWiring` |
| composed pool config + start frame (gateway first, db user, no api password) | startup | A-C2 | `TestForkAnswerWiring` |
| absent answer block | startup | A-S1 | `TestForkAnswerWiring` |
| terminal frames of every kind, 13 malformed shapes | strict decode | A2 | `TestDecodeTerminal` |
| answer frame keys, raw bytes kept, no HTML escaping | encode | A2 | `TestAnswerFrameEncode` |
| event data bytes through `PoolAnswerer`; malformed event | answerer | A2 | `TestPoolAnswerer` |

## Commands and results

| Command (from the worktree, `LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-rc2`) | Result |
|---|---|
| `bash docker/go-lab-test.sh -v ./internal/forkquery/... ./internal/forkanswer/... ./internal/server/config/... ./internal/server/api/...` | exit 0; 947 `--- PASS`, 0 `--- FAIL`, 0 `--- SKIP`; `ok` forkquery, labdata, route, worker, forkanswer, config, api |
| `bash docker/go-lab-test.sh -race -v ./internal/forkquery/worker/... ./internal/forkanswer/...` | `ok worker 43.366s`, `ok forkanswer 1.049s`, 28 `--- PASS`, no `DATA RACE` (go-lab-test.sh forwards go test flags, so `-race` is supported) |
| `bash docker/go-lab-test.sh ./internal/visioncanonical/... ./internal/forksettings/... ./internal/ingestion/forkrun/... ./internal/service/... ./internal/handler/...` | exit 0, every package `ok` |
| `bash build.sh --go` in `ragflow-go-lab-builder:local` (build-rc2 caches, output bin in the session scratchpad, not `build-rc2/bin` and not the live `build/bin`) | both binaries built; linker `Ubuntu LLD 20.1.8` |
| `ragflow_server --help` / `--api --help` | usage printed, exit 1 (the help's documented exit) |
| `docker compose -f docker/compose.go-app.yml config -q` | passes (no container touched) |

## Mutants (each applied once as a read-only BUILDER_EXTRA overlay; worktree never edited)

| Mutant | Pin | Result |
|---|---|---|
| events parsed and re-encoded in `relay` | A-P1 | KILLED `TestStreamRelaysEventsThenTerminal` |
| events delivered one frame late, terminal returned before the last event | A-P1 | KILLED `TestStreamRelaysEventsThenTerminal` |
| seq contiguity not checked | A-P2 | KILLED `…/seq_gap` |
| request id checked only on the terminal | A-P3 | KILLED `…/foreign_id` |
| `fatal` treated as terminal | A-P3 | KILLED `…/fatal_mid-stream` |
| unknown kind skipped | A-P3 | KILLED `…/unknown_type` |
| one 64 MiB bound for events and terminals | A-P4 | KILLED `…/oversize_event` |
| watchdog armed only after the first event | A-P5 | KILLED `TestStreamDeadline/silent` |
| post-terminal RSS check omitted | A-P6 | KILLED `TestStreamMemoryAfterTheTerminal` |
| no kill on retire | A-P7 | KILLED `TestStreamRetireReplacesTheWorker` (next turn ErrDeadline on the sleeping worker) |
| `onEvent` error ignored | A-P8 | KILLED `TestStreamConsumerError` |
| `CheckTerminal` not called | A-P10 | KILLED `…/reject_me` |
| grammar without `retired` | A-P12 | KILLED `TestStderrGrammarReadsRetirement` |
| `db_max_connections` bound dropped | A-C1 | KILLED `TestParseForkAnswerConfig` |
| unknown key admitted | A-C1 | KILLED |
| answer without query admitted | A-C1 | KILLED |
| endpoints not required | A-C1 | KILLED |
| db_user not required | A-C1 | KILLED |
| extra key (`documents`) in the start frame | A-C2 | KILLED `TestStartFrame`, `TestForkAnswerWiring` |
| api's mysql password in `database` | A-C2 | KILLED `TestForkAnswerWiring` |
| gateway last in `allow` | A-C2 | KILLED `TestForkAnswerWiring` |
| pool started regardless of the block | A-S1 | KILLED `TestForkAnswerWiring` |
| terminal key set not checked | A2 | KILLED `TestDecodeTerminal` |
| event data re-encoded in `PoolAnswerer` | A2 | KILLED `TestPoolAnswerer` |

24 of 24 killed. A-P9 and A-P11 have no mutant by design (confirming and regression cells).

## Deviations from the design

1. **`startForkAnswer`'s answerer is discarded in `server.go`** (`_, stopForkAnswer, err := …`). A4's
   `chatSessionService.SetForkAnswer(forkanswer.Service{…})` needs the service-side field and type that slice B adds
   (nothing in slice A reads it). Until B, a configured `answer` block would start a worker (up to 3.4 GiB) nobody
   calls; the lab conf has no `answer` block, so this is inert today, and slice B replaces the `_` with the
   `SetForkAnswer` call. The reversible alternative is to leave `startForkAnswer` uncalled from `server.go` until B;
   operator's choice.
2. **`forkanswer.NewPool(cfg, start Start)`** takes the start frame as a second argument: unlike `validate.Contract{}`,
   the answer contract carries runtime values (gateway port, database).
3. **Strict terminal decode requires each kind's full key set** (missing keys are rejected, not only unknown ones),
   checks `phase ∈ {setup, generate}`, a non-empty boundary `code`, `rerank_fallback` a list on `final`/`error` with
   kinds `multimodal|cross_encoder`, and `persist` null or exactly `{message, reference}`. Stricter than "DisallowUnknownFields
   per type"; matches what `canonical_answer.py` `handle`/`Frames.terminal` write.
4. **Retire versus RSS order:** `process.stream` checks the post-terminal RSS before honouring `retire`; a retiring
   worker over the bound fails the turn `ErrMemory` (killed either way).
5. **`startForkAnswer` also refuses an empty mysql host/port/name by name** (the start frame's `database` would
   otherwise fail every worker start in the worker's validator).
6. **A5 conf block not written:** `service_conf.go-lab.yaml` (`/home/jo/rf/config_go`, outside the repo, read by the
   live api on restart) is unchanged; adding the `answer` block is a deploy step after slice C.
7. **A-P5 test guard:** the deadline cells wrap `Stream` in a 10 s guard so the "watchdog after first frame" mutant
   fails instead of hanging the package.

## Open risks

- A panic inside `onEvent` propagates out of `Pool.Stream` without returning the lease (`run` sends `l.back` after
  `use` returns, as `Call` did); the slot would then hold the worker. Slice C's `onEvent` must not panic (it sends on
  a channel); pre-existing pattern, not exercised by `Call`.
- `Pool.Stream`'s deadline bound holds only while `onEvent` returns: the watchdog kills the worker on ctx end, but a
  `relay` blocked inside `onEvent` (a channel send after a disconnect) keeps `Stream` waiting. The A-P5 cells use an
  instantly returning `onEvent`. Slice C's ctx-aware `sendOrCancel` (r2 N2) covers it; C-P15/C-P11b are its pins.
- `Ready.Masked` logging has no pin (none in the design); `forkGateway.registry` is unread until slice B.
- `TestStreamProtocolViolationsReplaceTheWorker/unknown_type` under the "skip unknown kind" mutant takes 20 s (its
  context bound); suite time is unaffected on the real code.
- R-9 (retire respawn latency), R-2 (memory headroom) and R-8 (`maxChains`) remain observe-first deployment risks
  (design §6.4); nothing in slice A changes them.

## Review r1 fixes (commit `7a7d5cf5b`, `review_w2d_sliceA_r1.md` #1, #2)

Impact: the main session's Serena `find_referencing_symbols` on `Pool.Call` found direct calls only (`route/frame.go:40`,
`validate.go:231`, `admit.go:126`, tests), no method values; this closes the Serena gap recorded above.

1. **onEvent panic.** `run` now lends the worker through `lend`, which returns the lease in a defer (otherwise
   identical for `Call`). `process.stream` defers a cleanup that, when `relay` did not return (a panic out of
   `onEvent`), kills the worker and stops the watchdog; the panic then continues to the caller. Pin
   `TestStreamOnEventPanicReturnsTheLease`: `onEvent` panics on event 1 under `context.Background()` (a context the
   caller cancels while unwinding would let the leaked watchdog kill the worker and hide the missing cleanup; the
   first mutant run with a cancelled context survived for that reason). The test recovers the panic, the worker is gone, the next `Stream` succeeds on a
   new pid, and `Stop` returns within 5 s. This removes the first open risk listed above.
2. **`retire` must be a bool.** `streamHead.Retire` is `*bool`; a terminal frame without a boolean `retire` is
   `ErrProtocol` in the pool. `DecodeTerminal` rejects a raw `retire` other than `true`/`false`. Pins:
   `TestStreamProtocolViolationsReplaceTheWorker/retire_null` and the `retire null` case of `TestDecodeTerminal`.

| Mutant | Pin | Result |
|---|---|---|
| `lend` without defer (lease returned after `use` only) | R1-P1 | KILLED `TestStreamOnEventPanicReturnsTheLease` (5.02 s) |
| `stream` without the panic cleanup defer | R1-P1 | KILLED `TestStreamOnEventPanicReturnsTheLease` (2.06 s) |
| pool admits a terminal frame with `retire: null` | R1-P2 | KILLED `…/retire_null` |
| `DecodeTerminal` admits `retire: null` | R1-P2 | KILLED `TestDecodeTerminal` |

Results (same environment variables as above):

- `go-lab-test.sh -race -v ./internal/forkquery/... ./internal/forkanswer/... ./internal/server/config/... ./internal/server/api/...`
  → exit 0, 949 PASS / 0 FAIL / 0 SKIP / 0 DATA RACE; `ok` forkquery 30.171s, labdata 9.746s, route 123.866s,
  worker 45.405s, forkanswer 1.070s, config 1.034s, api 1.110s.
- After the pin's context change (test-only): `-race -v ./internal/forkquery/worker/... ./internal/forkanswer/...` →
  exit 0, 45 PASS / 0 FAIL / 0 DATA RACE; `ok` worker 45.362s, forkanswer 1.046s.
- Consumers (`visioncanonical`, `forksettings/...`, `ingestion/forkrun`, `service/...`, `handler/...`) → exit 0, every
  package `ok`.
