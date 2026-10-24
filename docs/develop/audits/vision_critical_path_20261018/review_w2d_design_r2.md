# W2d design review, round 2 (final under the cap)

Target: docs/develop/audits/vision_critical_path_20261018/w2d_design.md (revised after r1; untracked, HEAD 0fda1738e)
Tier: regular (gpt-6.1-sol). Status: COMPLETE

Reviewer: codex gpt-6.1-sol (profile: default). Raw output: /tmp/ragflow-go-codex-review-w2d-r2.out (exit 0, tree untouched).
Every Codex finding re-checked against the design text and the code; R-notes are the reviewer's own.

## Impact checked
Codex: CodeGraph initialised; CLI explore/node/callers/callees/impact plus Serena find_referencing_symbols over handler and
service `ChatCompletions` (split chain), proposed `forkKBs`, `LabError`, `fail`, `sendSSECodedError` (single caller
`fail`, bare send :1747), `sendOrCancel` (:1171, already ctx-aware), keepalive (second producer on `streamChan`; the
handler goroutine stays the closer, handler :257), `ChatbotCompletion`/`forkGuard` (writers :353, :432, :515),
`HandleIncomingMessage` (caller `channels.startChannel`; `chatPipelineRunner` exposes only `AsyncChat`, :57-59),
`Pool.Stream`/lease extraction/`process.stream`, `Pool.Call` consumers (PoolWorker.Retrieve, CallAdmit, Validate, tests),
`Registry.Register`/`Refused`/`Release`, `updateSessionMessages`/DAO marshal. No new writer beyond the §2.3 table.
Reviewer: read `chat_session.go:1149-1305`, `:1736-1760`, handler `:158-303`, `pool.go:205-232`, `fork_profile.go:391-398`,
`chat_fork_test.go:20-27`, `completion_question.go:9-18`, W0 v3 §4.3.

## R1 dispositions
| # | Status | Evidence |
|---|---|---|
| 1 | RESOLVED (placement) | design :412-419 splits the chain; B-P1 :649 has existing/new × stream/non-stream. Code :1213-1234 confirms the two arms. Ordering side effect: see N1 |
| 2 | RESOLVED | design :521-530 goroutine before Stream, reset per event, stop+join before end/error frame and return; C-P11 (20 ms), C-P11b (-race, close after return). Handler `defer close(streamChan)` :257 |
| 3 | PARTIAL | C1 :515-520 correct, but B2 :437-438 still routes `LabError` via `fail` → `sendSSECodedError` (bare send :1747); see N2 |
| 4 | PARTIAL | B3 :464-466 and B-P10/B-P10b :660-661 correct; B2 :417 step (3) and B3 :460 ("in place of `pipeline.AsyncChat`", i.e. :1300, after :1226 and :1295) still put create before Register; see N1 |
| 5 | RESOLVED | B3 :467-481, §4.4, B-P9b :659 |
| 6 | RESOLVED | A5 :383-387, §3.3, §8.3; compose api networks :72-77 lack chat-stub, ingestor :105 has it |
| 7 | PARTIAL | A-P5 and C-P14 fixed; A-P7 :635 fixed but the A6 fixture :393 still says "final retire true, then exit 0"; see N3 |
| 8 | RESOLVED | C1 :543-553, C4 :571-576; `SuccessWithData(c, result, "")` at handler :302 |
| 9 | RESOLVED | B4 :485-492; `BotService.pipeline` concrete (`bot.go:51`), test injection `chat_fork_test.go:154`; channel needs its own field (interface :57-59) |
| 10 | RESOLVED | C2 :555-563, §4.4, §4.5 |
| 11 | RESOLVED | §6.4 R-9 |
| 12 | RESOLVED | B-P6 :655 per trigger source; `dialog_service.py:4956` |
| 13 | RESOLVED | B2 :420-426 |

## Findings
| # | Sev | Design / code | Issue | Fix | Status |
|---|---|---|---|---|---|
| N1 | High | design :415-418, :460, :464-467; code `chat_session.go:1226`, `:1238`, `:1295`, `:1300`; W0 v3 :469-471 | Two sentences still place the session `Create` before `Register`: B2's split step (3) keeps `if session == nil && storeHistoryMessages {createSessionForCompletion}` after the predicate for every turn, and B3 says `forkTurn` is called "in place of `pipeline.AsyncChat`" (:1300, after create :1226, `appendSessionMessage` :1238 and the question write :1295). Followed literally, a new fork session gets its row (and question) before `Register`; a Register failure leaves both, which B-P10b forbids and W0 §4.3 orders against. | State that the fork branch dispatches to `forkTurn` at chain step (2) and returns; step (3), `appendSessionMessage`, LLM override (:1260-1284) and :1295/:1300 serve only the upstream path. Fix the B3 lead sentence accordingly; `forkTurn` also re-applies `ctx = common.WithSessionID(ctx, sessionID)` after its own `Create` (today :1230-1233) so turn logs keep the session id. | VERIFIED |
| N2 | Medium | design :437-438, :137 vs :515-520, :536-540; code `chat_session.go:1160-1169`, `:1747` | B2 adds `fail`'s `LabError` branch → `sendSSECodedError` (bare `streamChan <-`), contradicting C1's "every coded error through the ctx-aware send". Pre-stream refusals cannot block (nothing has been sent, 32-slot buffer empty), but if `forkTurn`'s post-stream failures (`refused`, pool error, ledger, a failed `updateSessionMessages`) are returned to `ChatCompletions` and pass through `fail`, the frame goes out bare (and possibly twice, once from `forkTurn`). After a disconnect with a full buffer this is the r1 #3 hang. | Say that `forkTurn` sends its own failure frames through the ctx-aware send (the existing `sendOrCancel`, :1171; C3 already uses that name, C1 calls it `send`) and returns an error `fail` does not re-send; give `fail`'s `LabError` branch the ctx-aware send too (format the `sendSSECodedError` envelope into a string, send via `sendOrCancel`). | VERIFIED (text); blocking only on the post-stream path |
| N3 | Medium | design :393 vs :635; code `pool.go:223-229`, `process.go:199` | A6's `retire` fixture still exits 0 after the retiring terminal; `serve` returns on `<-w.exited` (:226), so the "no kill on retire" mutant passes by timing and A-P7 does not bite. | A6 `retire` branch: sleep after the terminal until killed, matching A-P7. | VERIFIED |
| N4 | Low | design :521-525 | The keepalive `reset` channel's semantics are unspecified. If `onEvent` signals it with a blocking send and the keepalive goroutine has stopped selecting on it (e.g. returns after a failed ctx-aware send), `onEvent` blocks; `Pool.Stream` then waits on it while the watchdog kills the worker, and the turn hangs until `forkTurn` stops the goroutine. | Specify `reset` as buffered(1) with a non-blocking signal (`select { case reset <- struct{}{}: default: }`), and the goroutine leaves only on `stop`. | SUSPECTED (implementation hazard) |
| N5 | Low | design :433-439, :546-553; code `handler/chat_session.go:286-293` | B2 says the non-stream handler's `CodedError` branch "answers `labErr.Coded()`", but `LabError` is "a distinct type, not a `CodedError`" and the branch is `errors.As(err, &codedErr)` on `*common.CodedError`; the text names neither `LabError.Unwrap()` → coded error nor a handler `errors.As(err, &labErr)` arm (C1 adds arms only for `RouteSuccess`/`RouteError`). Implemented literally, every non-stream §6 refusal falls to the HTTP 500 branch (:293) instead of code 102. | State one mechanism: `ChatCompletions` returns `labErr.Coded()` on the non-stream path, or `LabError` implements `Unwrap() error` returning its coded error; B-P4/B-P7 non-stream cells assert HTTP 200 code 102. | VERIFIED (text vs handler) |

## Verified clean
- Keepalive stop/join order versus the handler's `defer close(streamChan)` (:257): with join before return no send can follow the close; C-P11b pins it.
- `sendOrCancel` already exists in `ChatCompletions` (:1171-1178) with the `select` the design requires.
- B4: `dao.ForkGuard` is `func(ctx, *gorm.DB, []string) error` (`fork_profile.go:391`); `s.pipeline.forkGuard(ctx, nil, kbIDs)` falls back to `dao.DB` (:396-398). `NewChatChannelService` (:38) builds its own `ChatSessionService`, so `forkBody` nil keeps the channel route unserved; `refusingChatGuard` exists (`chat_fork_test.go:22-27`).
- B-P5's `store_history_messages: false` survives the handler's `ResolveStoreHistoryMessages` (`completion_question.go:9-18`; any non-false value is a 400 before the service).
- No pin names a removed item; L37 numbering consistent (§4.6, D-10, §8.2).

## Tests touched
- A6 `retire` fixture: stay alive after the terminal (N3).
- B-P10/B-P10b: unchanged; they will fail an implementation following B2 step (3) literally (N1), which is the intent.
- C-P15: add one cell with the failure arriving after events filled the buffer and routed back through `ChatCompletions` (N2).
- C-P11: optionally a cell where `onEvent` fires while the keepalive goroutine is mid-send (N4).

## Remaining risk
- N1, N2, N3, N4, N5: regressions of the revision text (propagation gaps of accepted fixes); local text fixes.
- `Pool.Stream`, keepalive and the shared lease/watchdog extraction are unexecuted; `Pool.Call` cells (A-P11) and C-P11b are the gates (new code, regression risk).
- R-1 proxy cut of long SSE, R-3 silent citation degradation, R-6 reload rewrite until W3, D-5 no partial/detached save: pre-existing, recorded.
- R-2 memory headroom, R-8 `maxChains` reach, R-9 retire respawn latency: new, observe-first, recorded.

## Verdict
Codex: REVISE (r1 #3, #4, #7 PARTIAL). Reviewer: SHIP WITH FIXES. All three, plus N4 and N5, are text fixes local to sentences inside the existing
sections; no design decision changes, so a third review round is not needed if the planner applies N1-N3 and N5 as stated.
