# W2d slice C — implementation note

Worktree `/home/jo/rf/ragflow_go-w2d`, branch `lab/w2d`, parent `416a8675a` (slice B + review r1 fixes). Design:
`w2d_design.md` §4.3 (C1-C6), §4.4, §4.5, §5.3, §6, §7; binding dispositions r1 #2/#3/#8/#10, r2 N2/N4. Slice L (docs)
not started. Nothing deployed; no container touched; `vision_sidecar/` unchanged.

## Impact checked (before any edit)

CodeGraph CLI (`codegraph callers`) in the worktree; Serena not exposed (grep for method values: none).

| Symbol | Callers | Change |
|---|---|---|
| `ChatSessionService.forkTurn` (`chat_fork.go`) | `ChatCompletions` only | the `turn_relay` tail becomes the stream loop, persistence and outcome (C1-C5) |
| `ChatSessionService.updateSessionMessages` (`chat_session.go:2028`) | `ChatCompletions` (:1323, :1479 equivalents) | gains one caller: `forkTurn`'s persist write; body unchanged |
| `ChatSessionHandler.ChatCompletions` non-stream error branch | `router.go:344` | two `errors.As` arms before the `CodedError` branch: `RouteSuccess` → `c.Data(200)`, `RouteError` → `c.Data(status)` |
| `delegation.record` (`registry.go:270`) / `refuseHTTP` (`gateway.go:96`, 9 call sites) | gateway only | unchanged; a sibling `admit(name)` is called at the gateway's admission points (relay/serveChecked/serveNeighbours/answerIndex/serveExists/serveObject) |
| `Registry` (`registry.go`) | gateway, route shell, `forkanswer.Delegations` | additive `Admitted(token) map[string]int` (counters + `chains_pending`) |
| `forkanswer.LabError` / `Failure` | `forkTurn`, `fail` | `Sent` now set by `forkTurn`; new `RouteSuccess`, `RouteError` carriers; `FailRelay` removed |
| `fakeAnswerer`, `forkFixture` (tests) | `chat_fork_test.go` | scripted events/terminal/errors, delays, hooks |

Writers: the one new writer of the design, `updateSessionMessages` with `persist` (`final`; `error` phase `generate` in
stream mode), guarded by `ctx.Err() == nil`; every other outcome writes nothing (design §6.2). No gateway writer.

## Shape table (input shape × code path, one pin per cell)

Fixtures: the slice B fakes; `fakeAnswerer` now plays a script (events with optional delays, a terminal or an error,
hooks after each event), records `onEvent` returns; the stream channel is read by the test (or left undrained for the
disconnect cells).

| Pin | Input shape | Path | Expected | Test |
|---|---|---|---|---|
| C-P1 | stream: 3 events (int > 2^53, `<think>` delta, `&` + non-ASCII, final event with reference), `final` with persist | loop + C2 | 3 `data:` frames whose data equals the event bytes after the one spacing canonicalization (digits, `<think>`, `&`, raw non-ASCII intact); end frame `{"code": 0, "message": "", "data": true}`; exactly one `UpdateByID` with `persist.message` (id = question id) and `persist.reference` | `TestForkStreamRelaysEventsAndSavesPersist` |
| C-P2 | legacy stream (body `legacy: true`), same script | loop | identical frames and write (no Go legacy branch) | same test (legacy cell) |
| C-P3 | non-stream `final` with `data` (int > 2^53, `<think>`, non-ASCII), persist | `RouteSuccess` + handler `c.Data` | service returns `*RouteSuccess` with body `{"code": 0, "message": "success", "data": <spaced>}`; handler HTTP 200, body bytes exact, `Content-Type: application/json`; persist written | `TestForkNonStreamFinal`, handler `TestChatCompletionsForkRouteBodies` |
| C-P4 | stream `error` generate after 2 events, persist non-null | error path | 2 event frames, persist written, then the frame's `data` as one `data:` frame, then the end frame | `TestForkStreamErrorGenerate/persist` |
| C-P5 | stream `error` generate, persist null | error path | no write; 500 frame; end frame | `TestForkStreamErrorGenerate/null` |
| C-P6 | non-stream `error` generate: generic/401/index_not_found/not_found bodies, http_status 200/401/200/200 | `RouteError` | body verbatim, status as given (null → 200); no write; handler writes status + body | `TestForkNonStreamError`, handler test |
| C-P7 | `error` setup: stream (200), non-stream (401) | setup path | stream: one `data:` frame with the body, no end frame; non-stream: `RouteError{401, body}`; no write | `TestForkSetupError` |
| C-P8 | `refused`; `boundary` (`schema_divergent`, detail); `Refused(token)` non-empty with a `final` | named failures | coded frame `lab failure gateway_refusal` / `worker_boundary` / `gateway_refusal` via `sendOrCancel`, returned `LabError{Sent: true}` (non-stream: the coded error, Sent false); no write; no end frame; `Release` called; a `final` with persist beside a ledger entry writes nothing | `TestForkNamedFailures` |
| C-P9 | pool errors `ErrBusy`, `ErrNotStarted`, `ErrDeadline`, `ErrMemory`, `ErrProtocol`, `ErrCrashed`, `ErrMalformedFrame` | named failures | codes `worker_busy`, `worker_start`, `worker_deadline`, `worker_memory`, `worker_result`, `worker`, `worker_result`; no write | `TestForkPoolErrors` |
| C-P10 | ctx cancelled after event 1 (hook) | disconnect | `onEvent` returns an error (the fake returns it as the kill), no write, nothing sent after the cancel, `Release` called | `TestForkDisconnectWritesNothing` |
| C-P11 | interval 20 ms; script: 100 ms silence, event, event, 100 ms silence, `final`; plus a 100 ms lease wait before the first frame | keepalive | `: keepalive\n\n` frames in the lease wait and both silences, none between the back-to-back events, none after the end frame | `TestForkKeepalive` |
| C-P11b | interval 1 ms, `final` immediately; 300× under `-race` | stop/join | `forkTurn` returns with the goroutine joined; the test closes `streamChan` after return (as the handler does): no panic, no send after return | `TestForkKeepaliveJoinedBeforeReturn` |
| C-P11c | keepalive mid-send on a full channel with ctx cancelled; `onEvent` signals reset | non-blocking reset | `onEvent` returns at once; goroutine exits only on stop; join completes | `TestForkKeepaliveResetNeverBlocks` |
| C-P12 | `final` with `rerank_fallback` `[{"kind":"multimodal","error":"x"}]`, stream and non-stream | RC-21 | WARN logged (observed through the fake's hook? — pinned on the envelope); end frame `{"code": 0, "message": "", "data": true, "rerank_fallback": true}`; non-stream body `…, "rerank_fallback": true}`; stored reference without the key | `TestForkRerankFallbackMarker` |
| C-P13 | `final` with `retire: true` | loop | identical frames and write | `TestForkStreamRelaysEventsAndSavesPersist/retire` |
| C-P14 | gateway: token A one S27 pair (`GET /exists` + first scroll page), token B two S26 reads, token C untouched | `Registry.Admitted` | A `{doc_meta_exists:1, doc_meta_scroll:1, chains_pending:…}`, B `{doc_meta_retrieve:2}`, C empty map; a refused request is not counted | `forkquery.TestAdmittedCounters` |
| C-P15 | stream channel capacity 1 undrained, ctx cancelled, then each of: an event, a `refused`, a pool error, the end frame (a `final`) | ctx-aware send | `forkTurn` returns within the test deadline; nothing sent after the first (filling) frame; `Release` called; no write | `TestForkCancelledSendsNeverBlock` |
| C-P15b | through `ChatCompletions`: 2 events fill a capacity-2 channel never drained, ctx cancelled, then `refused` | post-stream routing (N2) | returns the `LabError` within the deadline; the channel holds exactly the 2 event frames; `Release` called | `TestForkPostStreamFailureIsNotResent` |

Decisions the code forced (recorded below as deviations where they differ from the text).

## Files changed

| File | Change |
|---|---|
| `internal/service/chat_fork_stream.go` (new) | `forkRelay` (the loop: keepalive, `onEvent`, disconnect, ledger precedence, pool errors, terminal switch), `forkFailure` (coded frame via the ctx-aware send, `Sent`), `forkPersist` (one `updateSessionMessages`), `forkPoolFailure`, envelope/body builders, `forkKeepalive` (buffered(1) reset, non-blocking signal, idempotent stop+join) |
| `internal/service/chat_fork.go` | `forkTurn`'s `turn_relay` tail replaced by `forkRelay(ctx, in, forkTurnState{…})` |
| `internal/service/chat_session.go` | `sendOrCancel` returns false at once on an ended context (a ready buffer no longer wins the select after a disconnect) |
| `internal/forkanswer/laberror.go` | `RouteSuccess`, `RouteError` (error-position carriers), `FailDisconnect` (replaces `FailRelay`), `Delegations.Admitted`, `Service.KeepaliveInterval`/`Keepalive()` (default 15 s) |
| `internal/forkquery/registry.go` | `delegation.admitted`, `admit(name)`, `Registry.Admitted(token)` (+ `chains_pending`) |
| `internal/forkquery/gateway.go` | `admit` at every admission point (after the shape checks, before the backend): `<kind>_exists|info|query|scroll|retrieve`, `vision_neighbours`, `text_index`, `documents_exists`, `object`; `kindName` |
| `internal/handler/chat_session.go` | non-stream error branch: `RouteSuccess` → `c.Data(200, application/json)`, `RouteError` → `c.Data(status, …)`, before the `CodedError` arm |
| `internal/service/chat_fork_test.go` | scripted `fakeAnswerer` (lease wait, steps with delay/event/hook, terminal or error, records `onEvent` returns), `fakeDelegations.Refused/Admitted` from fields, fixture `chanCap`/`ctx`, `drain`, `assertServed`; the slice B served cells now assert the served outcome (stream: end frame last; non-stream: `RouteSuccess`); the fixed clock only in B-P13 |
| `internal/service/chat_fork_stream_test.go` (new) | C-P1..C-P13, C-P15, C-P15b and the stored-row check |
| `internal/handler/chat_fork_test.go` | `stubDelegations.Admitted`; `TestChatCompletionsForkRouteBodies` (C-P3/C-P6 through the handler) |
| `internal/forkquery/gateway_test.go` | `TestAdmittedCounters` (C-P14) |
| `internal/forkanswer/laberror_test.go` | `FailDisconnect` in the code list |

## Mutants (read-only `BUILDER_EXTRA` overlays, `-run <Test>`; the worktree never edited) — 33 of 33 killed

| # | Pin | Mutant | Result |
|---|---|---|---|
| C1a | C-P1 | event envelope HTML-escapes `<` (a re-marshal's effect) | KILLED `TestForkStreamRelaysEventsAndSavesPersist` |
| C1b | C-P1 | persist replaced by the turn's own state (last message the question) | KILLED same |
| C1c | C-P1 | two persist writes | KILLED same |
| C2 | C-P2 | a Go legacy branch (events dropped under `legacy`) | KILLED same (`legacy` cell) |
| C3a | C-P3 | non-stream `"message": ""` (SuccessWithData's) | KILLED `TestForkNonStreamFinal` |
| C3b | C-P3 | data not spaced | KILLED `TestForkNonStreamFinal` |
| C4 | C-P4 | persist dropped on error/generate | KILLED `TestForkStreamErrorGenerate/persist` |
| C5 | C-P5 | null persist treated as a write (nil guard removed) | KILLED (`TestForkStreamErrorGenerate/null` — the mutant panics on the nil persist; package FAIL) |
| C6a | C-P6, C-P7 | status always 200 | KILLED `TestForkNonStreamError/401`, `TestForkSetupError` |
| C6b | C-P6 | non-stream error as the coded envelope | KILLED `TestForkNonStreamError` |
| C7 | C-P7 | end frame after a setup error | KILLED `TestForkSetupError` |
| C8a | C-P8 | ledger not read | KILLED `TestForkNamedFailures/ledger_*` |
| C8b | C-P8 | `refused` falls to `worker_result` | KILLED `TestForkNamedFailures/refused_*` |
| C8c | C-P8 | persist role not checked (silent no-op write) | KILLED `TestForkNamedFailures/persist_not_an_assistant_message_*` |
| C9 | C-P9 | one code for every pool error | KILLED `TestForkPoolErrors` |
| C10 | C-P10 | disconnect not recognised (pool-error path) | KILLED `TestForkDisconnectWritesNothing` |
| C11a | C-P11 | keepalive never sends | KILLED `TestForkKeepalive` |
| C11b | C-P11 | not reset by events | KILLED `TestForkKeepalive` (after the script gained a six-event train half an interval apart; the first script's back-to-back events let it survive) |
| C11c | C-P11 | started only at the first event | KILLED `TestForkKeepalive` (lease-wait keepalives) |
| C11d | C-P11b | `stop` does not join the goroutine | KILLED `TestForkKeepaliveStopJoins` (added: the 300× `-race` close-after-return pin let it survive — the window is microseconds) |
| C11e | C-P11c | blocking reset signal | KILLED `TestForkKeepaliveResetNeverBlocks` |
| C12 | C-P12 | stream marker omitted | KILLED `TestForkRerankFallbackMarker` |
| C12b | C-P12 | non-stream marker omitted | KILLED `TestForkRerankFallbackMarker` |
| C13 | C-P13 | retire skips persistence | KILLED `…/retire` |
| C14 | C-P14 | counters global | KILLED `TestAdmittedCounters` |
| C14b | C-P14 | refused requests counted | KILLED `TestAdmittedCounters` |
| C15 | C-P15 | `sendOrCancel` ignores the context (bare send) | KILLED `TestForkCancelledSendsNeverBlock/event` (10 s guard) |
| C15b | C-P15b | `fail` ignores `Sent` | KILLED `TestForkPostStreamFailureIsNotResent` (second coded frame) |
| C15c | C-P15b | `Sent` not set | KILLED same |
| CH1 | C-P3 handler | `RouteSuccess` arm missing | KILLED `TestChatCompletionsForkRouteBodies` |
| CH2 | C-P6 handler | `RouteError` arm missing | KILLED `TestChatCompletionsForkRouteBodies` |

Not mutated (recorded): the `ctx.Err()` guard inside `forkPersist` is a backstop behind `forkRelay`'s disconnect branch
(unobservable while that branch exists); "marker stored in the reference" has no code path that could store it (the
reference written is `persist.reference` as decoded); C-P12's WARN log is not pinned (no log capture in the suite).

## Deviations from the design (slice C)

1. **Disconnect code.** A client gone before the terminal frame ends the turn `lab failure client_disconnected`
   (`forkanswer.FailDisconnect`, new) rather than a pool code: `Pool.Stream` may surface it as `ErrDeadline` (watchdog)
   or as `onEvent`'s error, and the log should name the cause. Nothing is sent on that path (the send would race a
   buffer with room), `Sent` is set so `fail` stays silent.
2. **`sendOrCancel` checks `ctx.Err()` first.** Go's `select` picks a ready send over `ctx.Done()` at random; after a
   disconnect with buffer room an event could still be enqueued. The pre-check makes "nothing after the cancel"
   deterministic; the upstream stream loop shares the closure (a gone client's frames are dropped a little earlier).
3. **Admission counters count admitted requests, not admitted answers:** incremented after the shape checks pass and
   before the backend is asked (a refused request is never counted; a backend 502 or a refused *answer* still counts
   the request). Names `<kind>_<action>` (`doc_meta_exists`, `doc_meta_scroll`, `doc_meta_retrieve`, `text_query`,
   `vision_neighbours`, `text_index`, `documents_exists`, `object`, …) plus `chains_pending`.
4. **Non-stream error body verbatim, success data spaced** (as the pins say): the fork's `server_error_response`
   body is forwarded as the worker wrote it; the success envelope's `data` gets the one spacing canonicalization.
5. **Persist that is not an assistant message object → `worker_result`**, no write (the design says the write "does
   nothing" through `updateSessionMessages`' role check; failing loud was chosen so a worker-side change cannot
   silently drop the save).
6. **`updateSessionMessages` receives the whole history** (stored + question + assistant) so the local session's
   `Message` stays consistent; the writer still uses only the last message and reference.
7. The turn log carries `refusals` and `admitted` (C5) through `forkanswer.Delegations.Admitted` (new interface
   method; the two test fakes implement it).
8. C-P11b's 300× `-race` pin is kept but does not kill "not joined" on its own; `TestForkKeepaliveStopJoins` is the
   pin that does.

## Commands and results

All from the worktree with `LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-rc2`.

| Command | Result |
|---|---|
| `bash docker/go-lab-test.sh -v ./internal/service/ ./internal/handler/ ./internal/forkanswer/... ./internal/forkquery/` (first run) | `TestForkKeepalive` failed `worker_deadline`: the fixture's fixed clock (B-P13) put the stream deadline in the past; the fixed clock now applies to B-P13 only; everything else `ok` |
| `bash docker/go-lab-test.sh -v -run 'Fork|Channel|Chatbot|OpenAI|ChatCompletions' ./internal/service/` | every fork pin `--- PASS`; `ok ragflow/internal/service 1.666s` |
| `bash docker/go-lab-test.sh -race -v ./internal/service/ ./internal/handler/ ./internal/forkanswer/... ./internal/forkquery/...` (run concurrently with the binary build) | 1606 PASS, 1 FAIL: `TestForkKeepalive` ("1 keepalives inside the event train": a 30 ms gap stretched past the 60 ms interval under contention); `ok handler 9.776s`, `ok forkanswer 1.076s`, `ok forkquery 29.517s`, `ok forkquery/labdata 9.932s`, `ok forkquery/route 124.582s`, `ok forkquery/worker 45.504s`, no `DATA RACE` |
| after widening the keepalive test's margins (interval 100 ms, gaps 25 ms, ten-event train): `bash docker/go-lab-test.sh -race -v -count=3 -run Fork ./internal/service/` | `ok ragflow/internal/service 10.604s` (3×, no flake) |
| `bash docker/go-lab-test.sh -race ./internal/service/ ./internal/handler/` | **`ok ragflow/internal/service 85.032s`, `ok ragflow/internal/handler 9.310s`**, no `DATA RACE` |
| `bash build.sh --go` in `ragflow-go-lab-builder:local` (build-rc2 caches, `bin` in the scratchpad, never `build/bin`) | both binaries built; `Linker: Ubuntu LLD 20.1.8`; `ragflow_server --help` and `--api --help` print usage (exit 1, documented) |
| `gofmt -l internal/` | clean |

`-race` set per brief: `service/`, `handler/`, `forkanswer/...`, `forkquery/...` (route, worker, labdata, the gateway
counters); `service/document` excluded (pre-existing race, registered by the main session).

## Commit

`23841466f` on `lab/w2d` — `feat(lab): W2d slice C — fork stream loop, stream-path save, keepalive`
(parent `416a8675a`). Worktree clean but for `.codegraph/`, `.serena/`; no mutant left in the tree.

## Open risks

- The keepalive pins are timing-based (100 ms interval, 25 ms gaps, 10 s turn guard): a host stalled for more than
  75 ms inside the event train fails `TestForkKeepalive`; `-count=3` under `-race` was stable. An injectable clock in
  the keepalive would remove the dependence (not in this slice).
- The turn log's `admitted` counters are read through the fake in the service tests (the real gateway is pinned in
  `TestAdmittedCounters`); the S33 cell (design §3.3) is the first end-to-end observation and is a deploy step.
- `RouteSuccess`/`RouteError` travel in the error position: a future caller of `ChatCompletions` in non-stream mode
  that treats every error as a failure would mis-handle a served fork turn (the handler and `HandleIncomingMessage`
  are the only callers; the channel passes `forkBody` nil and never reaches the fork branch).
- Deploy gates unchanged from slice A (A5 compose/conf, `answer` block absent in the lab conf): slice C landing was
  the merge gate recorded in slice B's note; slice L (docs) is still owed.

Notes: the `-race` lines for `forkanswer/...` and `forkquery/...` come from the first `-race` run (their files did not
change afterwards); `service/` and `handler/` from the final run. `handler/chat_fork_test.go` keeps `stubAnswerer`
(returns `nil, nil`) for the refusal test, where no served path reaches it; a served case must use `scriptedAnswerer`
(`nil, nil` is `worker_result` since C). Gates after C: A5 lab topology (compose/conf `answer` block, `chat-stub`
network, secret mount) and slice L (L30/L37, register text); the "slice C landed" merge gate of slice B's note is met.

## Review r1 fixes (`review_w2d_sliceC_r1.md`, codex gpt-6-astra SHIP WITH FIXES; dispositions by the main session)

Commit `519f66c88` on `lab/w2d` (on `23841466f`). Deviations 1, 2 and 6 kept as judged acceptable.

| # | Finding | Fix | Pin |
|---|---|---|---|
| 1 (High) | fork sends watched only the request context: a connected client that stops reading filled the channel and held the worker lease and the delegation until TCP gave up (slice A's open risk not closed) | the fork send takes a bound (`forkTurnInput.send func(bound context.Context, data string) bool`, `ChatCompletions`' `sendBounded`; the upstream `sendOrCancel` closure unchanged): events end on the stream context (deadline − margin), terminal and coded frames on `turnCtx` (the delegation deadline), keepalives on the keepalive's own cancellable context, which `stop()` cancels before joining; a stream context that ended is reported `worker_deadline`; `forkanswer.Service.WriteMargin` is injectable (default `route.WriteMargin`) | `TestForkTurnDeadlineEndsBlockedSends` (channel cap 1, live request ctx, 50 ms budget and margin: `worker_deadline` with `Sent`, only the filling frame, no write, `Release`, the next turn on the same service is served); `TestForkKeepaliveStopJoins/send_in_flight_ends_on_stop` (stop returns within 1 s and after the goroutine left) and `/stop_joins` (a context-ignoring send keeps stop waiting until released) |
| 2 (Low) | the generate-phase error's end frame dropped the `rerank_fallback` marker | `send(forkEndFrameFor(terminal))` | error cell in `TestForkRerankFallbackMarker` |
| 3 (Low) | a failed persist write was swallowed by `updateSessionMessages` | `forkPersist` calls `chatSessionDAO.UpdateByID` with the writer's `ConversationHistoryUpdate{Message, QuestionID, Reference, AppendReference}` and fails the turn `worker_result` on error; the upstream writer untouched | `TestForkFailedSaveFailsTheTurn` (the fake fails the second `UpdateByID`; stream and non-stream; one coded frame after the event, no served frame) |
| 4 (Low) | `TestForkKeepalive` timing-based | `forkTimer` interface (`C()/Reset/Stop`), `ChatSessionService.forkTimer` injection (nil = `time.NewTimer`); the test ticks a fake clock from the lease hook and the last train event's hook and asserts the exact frame sequence (2 keepalives, event, 10 events, 2 keepalives, event, end frame) and that the clock was reset by the ticks and at least one event (signals coalesce in the buffered(1) channel, by design) | `TestForkKeepalive` (deterministic; the first version asserted one reset per event and failed on the coalescing) |

| Mutant | Result |
|---|---|
| C11a keepalive never sends | KILLED `TestForkKeepalive` |
| C11b not reset by events | KILLED `TestForkKeepalive` |
| C11c started only at the first event | KILLED `TestForkKeepalive` (the lease ticks find no goroutine) |
| C11d stop does not join | KILLED `TestForkKeepaliveStopJoins/*` |
| C11e blocking reset | KILLED `TestForkKeepaliveResetNeverBlocks` |
| R1a event send unbounded (`context.Background()`) | KILLED `TestForkTurnDeadlineEndsBlockedSends` (10 s guard) |
| R1b coded frame unbounded | KILLED `TestForkTurnDeadlineEndsBlockedSends` |
| R1c stop does not cancel the send in flight | KILLED `TestForkKeepaliveStopJoins/send_in_flight_ends_on_stop` |
| R1d ended stream context reported as `worker` | KILLED `TestForkTurnDeadlineEndsBlockedSends` |
| R2 error end frame without the marker | KILLED `TestForkRerankFallbackMarker` |
| R3 failed save ignored | KILLED `TestForkFailedSaveFailsTheTurn` |

Results (worktree, `LAB_RUNTIME_VISION=… GO_LAB_BUILD=…/build-rc2`): plain `./internal/service/ ./internal/handler/ ./internal/forkanswer/... ./internal/forkquery/...` →
`ok ragflow/internal/service 6.037s`, `ok ragflow/internal/handler 1.430s`, `ok ragflow/internal/forkanswer 0.033s`, `ok ragflow/internal/forkquery 3.209s`,
`ok ragflow/internal/forkquery/labdata 1.671s`, `ok ragflow/internal/forkquery/route 10.674s`, `ok ragflow/internal/forkquery/worker 11.196s`;
`-race -count=5 -run 'Fork|Keepalive|Relay' ./internal/service/` → `ok ragflow/internal/service 6.896s`, no DATA RACE;
`-race ./internal/handler/ ./internal/forkanswer/... ./internal/forkquery/worker/...` → `ok ragflow/internal/handler 9.070s`, `ok ragflow/internal/forkanswer 1.049s`,
`ok ragflow/internal/forkquery/worker 45.208s`, no DATA RACE. `gofmt -l internal/` clean; no mutant left in the tree.

Open after r1: the deadline pin shortens `WriteMargin` to 50 ms through the new field (production keeps the route's 30 s);
a terminal frame to a non-reading client is therefore still written up to the margin after the stream ends, by design.
Slice A's open risk ("`Pool.Stream`'s deadline holds only while `onEvent` returns") is closed: `onEvent` returns at the
stream deadline at the latest.

## Review r2 fixes (`review_w2d_sliceC_r2.md`, codex gpt-6-astra SHIP WITH FIXES; final round, main session verifies)

| # | Finding | Fix | Pin | Mutant |
|---|---|---|---|---|
| 1 (Medium, regression of r1 #1) | the deadline check ran before `Refused(token)`, against design §4.3 and the Q1 route's order | outcome checks: disconnect → `Refused(token)` → the stream's own error | `TestForkRefusalOutranksTheDeadline`: recorded refusal + send blocked past the stream deadline → `gateway_refusal`, no write | R2a deadline before the ledger → KILLED |
| 2 (decision) | `worker_deadline` was classified whenever the stream context had ended, even with a `final` in hand | `worker_deadline` only when `err != nil` and the stream context ended (the Q1 route decides by err) | `TestForkFinalAtTheDeadlineIsServed`: `final` with nil err after the stream deadline → saved, end frame sent (within the write margin) | R2b unconditional deadline check → KILLED |
| 3 (cleanup) | `forkTurnState.history`/`.question` unread | removed; `forkTurn` keeps the decodes (the frame needs them) | — | — |

Deviation 9 (contract): a terminal frame that `Pool.Stream` returns with a nil error is served even when the stream
context has already ended; only a failed stream (`err != nil`) with an ended stream context is `worker_deadline`.
Safe because a failed event send makes `onEvent` return an error, so a nil-error terminal means every event reached
the channel; the end frame is bounded by the delegation deadline (the write margin).

Commit `0321f94a3` on `lab/w2d`. Results: plain `./internal/service/ ./internal/handler/` → `ok ragflow/internal/service 5.806s`,
`ok ragflow/internal/handler 1.133s`; `-race -count=5 -run 'Fork|Keepalive|Relay' ./internal/service/` → `ok ragflow/internal/service 7.524s`,
no DATA RACE; `gofmt -l internal/` clean; no mutant left in the tree.
