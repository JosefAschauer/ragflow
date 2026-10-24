# Review W2d slice C r1 (and slice B r1 fix commit)

Scope: lab/w2d dfce0949c..23841466f (416a8675a, 23841466f)
Status: DONE. Reviewer: codex gpt-6-astra (profile: default); raw output /tmp/ragflow-go-codex-review-w2dC.out; every finding re-verified in-model. Verdict: SHIP WITH FIXES

## Findings (incremental)

### In-model pre-checks (while Codex runs)

- Race probe: `go-lab-test.sh -race -count=5 -run 'Fork|Keepalive|Relay' ./internal/service/` -> ok (16.4 s), no DATA RACE.
- Deviation 2 (sendOrCancel ctx pre-check): every upstream call site ignores the bool (chat_session.go:1379-1511); upstream saves are gated by their own `ctx.Err()==nil`. Effect = frames to a gone client dropped earlier. No upstream behaviour change visible to a live client.
- Deviation 6: `stored` is decoded before the question write (chat_fork.go:195-218); DAO writes only messages[-1] with QuestionID (conversation_history.go:165-188). No duplicate question; in-memory session.Message = stored+question+assistant.
- Admitted counters: `admit` never called under e.mu; counters are log-only; gateway responses unchanged.
- Persistence table W0 §5.3 / w2d §6.2 vs forkRelay: all rows match (non-stream generate error: no write; stream generate: persist; setup: no write; refused/boundary/pool/ledger/disconnect: none).
- Keepalive: started before Stream, defer stop + explicit stop before any terminal frame; Go 1.27 timer Reset semantics (no stale tick).

## Findings

| # | Severity | File:Line | Issue | Fix | Tag | Status |
|---|---|---|---|---|---|---|
| 1 | High | internal/service/chat_fork_stream.go:71, :81, :139-146, :159, :276; forkquery/worker/process.go:371 | Fork sends watch only the request ctx: a client that stays connected but stops reading (handler write deadline cleared, chat_session.go handler) fills the 32-slot channel, `onEvent` blocks in `in.send`, and `process.relay` waits on `onEvent` synchronously, so the delegation deadline (`streamCtx`) and the watchdog kill cannot end `Pool.Stream`; the answer worker lease and the delegation token are held until the TCP stack gives up. Same hang via a keepalive blocked in send (`stop()` waits on `<-done`, `quit` cannot interrupt the send) and via the post-deadline coded frame. Slice A's open risk ("Pool.Stream's deadline holds only while onEvent returns") is therefore NOT closed. Trigger: a connected, non-reading (zero-window) client; a dead client recovers via ctx cancel once the write fails. Reach: single answer worker, 930 s delegation deadline, write deadline cleared. | Give the fork a send that also selects on `streamCtx.Done()` (event sends) and on the keepalive's quit (keepalive sends), e.g. `forkTurnInput.send func(ctx, data) bool` with `ChatCompletions` supplying `select { streamChan<-d; <-ctx.Done(); <-turnCtx.Done() }`; bound terminal/coded-frame sends by the same deadline. Leave the upstream closure as is. Not a one-liner: changes the send contract, onEvent, the keepalive goroutine, forkFailure's coded frame; needs the round-2 re-review. Pin: full channel, live parent ctx, expired child deadline -> turn returns `worker_deadline`, lease back; keepalive stuck in send + stop returns. | new-code defect (design gap: §4.3 makes sends ctx-aware only) | VERIFIED |
| 2 | Low | internal/service/chat_fork_stream.go:140 | `error`/`generate` stream branch sends the constant `forkEndFrame`, dropping the `rerank_fallback` marker that §4.3 C4 requires on `final` and `error`. | `in.send(forkEndFrameFor(terminal))`; add an error-terminal cell to `TestForkRerankFallbackMarker`. | new-code defect | VERIFIED |
| 3 | Low | internal/service/chat_fork_stream.go:192 with chat_session.go:2053-2056 | `forkPersist` returns true on a failed write: `updateSessionMessages` swallows the DAO error (Warn and return), so the client gets the served end frame / RouteSuccess with nothing saved (the fork's `finally` save would raise). | Surface the DAO error to `forkPersist` (writer returns error, or the fork path calls `chatSessionDAO.UpdateByID` with the same `ConversationHistoryUpdate`) and map it to `worker_result`; pin with a failing DAO fake. | new-code defect over pre-existing shared-writer behaviour (upstream swallows the same error) | VERIFIED |
| 4 | Low | internal/service/chat_fork_stream_test.go:352-394 | `TestForkKeepalive` asserts zero keepalives inside a 25 ms-gap train at a 100 ms interval: a >75 ms scheduler stall (full-suite `-race`, loaded CI) fails it. `-race -count=5` passed here. | Inject the timer (fake clock) into `startForkKeepalive`, or assert only "fewer than without reset". | test flakiness | VERIFIED (timing) |

## Verified clean

- Deviation 1 (disconnect -> `client_disconnected`, nothing sent/written): matches W0 §5.3 "client gone" and w2d §6.2.
- Deviation 2 (`sendOrCancel` ctx pre-check, shared with upstream): all upstream call sites ignore the bool; upstream saves gated on `ctx.Err()==nil` already; only frames to a gone client are dropped earlier. Acceptable; no need to make it fork-only.
- Deviation 6: no duplicated question; DAO writes only messages[-1] into the question's reserved slot.
- Keepalive: started before Stream, buffered(1) non-blocking reset, leaves only on stop, joined before every terminal frame and via defer on panic/early return (except the blocked-send case of #1). Go 1.27 timer Reset semantics.
- Persistence per terminal: final (stream/legacy/non-stream, null persist), error generate stream, error setup / non-stream generate, refused, boundary, pool errors, ledger, retire: all match w2d §6.2.
- Envelope bytes: concatenation + `addJSONSpacesOutsideStrings`, no re-marshal, no HTML escaping; RouteSuccess/RouteError via `c.Data` before the CodedError arm; statuses 200/401 per ANSWER.md.
- Refused(token) precedence before worker result; Admitted counters per-delegation, mutex-guarded, `admit` never under `e.mu`, log-only: no Q1 behaviour change.
- Slice B r1 #1-#6 resolved (spelling refusal, stream_flag, fork web-search predicate matches vendor web_search_conn.py, channel apology, decode before question write, single Decode).
- Mutants: C11d killed by `TestForkKeepaliveStopJoins` (read); C4 by `TestForkStreamErrorGenerate/persist` (asserts the write when persist != nil); C15b by `TestForkPostStreamFailureIsNotResent` (exactly event + one coded frame). Confirmed by reading the pins, not re-run.
- Tests: `go-lab-test.sh -race -count=5 -run 'Fork|Keepalive|Relay' ./internal/service/` ok, no DATA RACE.

## Tests touched

internal/forkanswer/laberror_test.go, internal/forkquery/gateway_test.go, internal/handler/chat_fork_test.go, internal/service/chat_fork_stream_test.go (new), internal/service/chat_fork_test.go.

## Verdict

SHIP WITH FIXES (#1 required before an answer block is enabled; #2-#4 small).
