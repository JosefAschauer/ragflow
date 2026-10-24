# Review W2d slice C r2 (final round under the cap)

Scope: lab/w2d 23841466f..519f66c88 (/home/jo/rf/ragflow_go-w2d)
Status: DONE. Reviewer: codex gpt-6-astra (profile: default); every finding re-verified in-model; raw output /tmp/ragflow-go-codex-review-w2dC-r2.out

## Findings (incremental)

### In-model pre-checks (while Codex runs)

- `-race -count=10 -run 'Fork|Keepalive|Relay' ./internal/service/` -> `ok ragflow/internal/service 12.747s`, no DATA RACE.
- Fork sends traced: events `in.send(streamCtx)` (chat_fork_stream.go:82); keepalive `send(ctx)` with ctx = WithCancel(turnCtx), cancelled by stop (:312, :331); final/error end frames and the setup frame via `send` = `in.send(turnCtx)` (:138, :153-157, :161); coded frame `in.send(turnCtx)` only when turnCtx alive (:172-174), Sent=true always on stream. Pre-relay `FailDelegation` (chat_fork.go:184) goes through ChatCompletions `fail` -> `sendOrCancel` (unbounded), but nothing has been sent yet so the 32-slot channel has room: cannot block. `sendSSECodedError` (dao.ErrForkChat) is a raw channel write on an empty channel: same.
- Pool.Stream (worker/pool.go:293-353): lease returned by `lend`'s defer when `use` returns; `use` returns once onEvent returns, which is bounded by streamCtx -> lease back by deadline - margin.
- #3 parity: forkPersist's UpdateByID payload equals updateSessionMessages:2071 (same ConversationHistoryUpdate fields, QuestionID = message id, Reference = latest map, AppendReference true); DAO sets update_time/update_date itself. Only divergence: the in-memory `session.Message/Reference` is no longer refreshed; `st.session` is not read after forkPersist (chat_fork.go:230 is the last use), so not observable.
- `forkTurnState.history` and `.question` are now written (chat_fork.go:231) and never read: dead fields.

## Findings

| # | Severity | File:Line | Issue | Fix | Tag | Status |
|---|---|---|---|---|---|---|
| 1 | Medium | internal/service/chat_fork_stream.go:101-109 | The new `streamCtx.Err() != nil -> FailDeadline` check runs before the `Delegations.Refused(token)` check, so a turn whose gateway refused a call and whose worker then ran into the stream deadline is reported `worker_deadline` instead of `gateway_refused`. Violates w2d_design.md:564 ("Refused(token) ... takes precedence", route.go:647-652) and diverges from the Q1 route, which checks the ledger before `ErrDeadline` (route.go:631-643). Parent 23841466f reported `gateway_refused` (ErrDeadline went through the ledger check first). No write either way; the client's coded frame and the turn log `outcome` mislabel a refusal as a timeout. | Required: move the `streamCtx.Err()` check below the `Refused(token)` check (disconnect, ledger, deadline). Pin: refusal recorded + blocked send past the stream deadline -> `gateway_refused`. Optional, operator's call (contract change): gate it on a failed stream (`err != nil && streamCtx.Err() != nil`), so a `final` returned in the instant the stream deadline passes is served and persisted instead of discarded as `worker_deadline` (the implementer's contract is "ended stream ctx -> worker_deadline" unconditionally; the Q1 route classifies only by `err`). | regression (this commit) | VERIFIED (Codex finding, re-read in-model) |
| 2 | Low | internal/service/chat_fork_stream.go:181-209; chat_fork.go:231 | forkPersist no longer uses `st.history`/`st.question` (nor refreshes `st.session.Message/Reference` as updateSessionMessages did); the fields are written at chat_fork.go:231 and never read. The in-memory refresh is not observable (the session is not read after forkPersist). | Remove the two struct fields only. The local decodes in forkTurn stay: `stored` builds the frame's conversation (chat_fork.go:201, :209) and `question` is the question write (:217). | dead code from the r1 #3 fix | VERIFIED |

## Round-1 disposition

| r1 # | Status | Evidence |
|---|---|---|
| 1 High stalled reader | RESOLVED | events `in.send(streamCtx)` :82; keepalive child of turnCtx cancelled by stop :312/:331; end/error/setup frames `send`=turnCtx (:65) at :138/:153-154/:161; coded frame turnCtx :172-174, `Sent=true`. Pool.Stream: onEvent returns by D - margin -> `use` returns -> `lend` defer gives the lease back (pool.go:352-353); delegation Release after forkRelay (chat_fork.go:186). Remaining unbounded sends: pre-relay `FailDelegation` via `fail`->`sendOrCancel` (chat_session.go:1211) and `sendSSECodedError`/`sendSSEError` raw writes - each is the first and only frame into a fresh 32-slot channel, cannot block. |
| 2 Low marker | RESOLVED | :154 `forkEndFrameFor(terminal)`; error cell in TestForkRerankFallbackMarker (test :575). |
| 3 Low failed save | RESOLVED | UpdateByID payload identical to updateSessionMessages:2071 (Message, QuestionID=message id, Reference=latest map, AppendReference); DAO stamps update_time/update_date; neither path compacts. Only divergence: no in-memory session refresh (not observable, see #2). DAO error -> false -> worker_result; pin TestForkFailedSaveFailsTheTurn (stream + non-stream). |
| 4 Low flaky keepalive | RESOLVED | forkTimer injection; test ticks a fake clock; implementer reports C11a-e killed (not re-run here). |

## Verified clean

- `sendOrCancel` closure and its upstream call sites unchanged; only the fork's `forkTurn` call gets `sendBounded`.
- `Margin()` defaults to route.WriteMargin (30 s); `Deadline()` (laberror.go:225) and `StreamContext()` (:231) both use it. forkTurn computes D once (chat_fork.go:177) and passes it to Register (:180) and `forkTurnState.deadline` (:231); `StreamContext` has one caller (chat_fork_stream.go:63). route.WriteMargin's other users (route/handler.go:37, :61) are the Q1 route, untouched.
- TestForkKeepalive (test :354-401) read against C11a-c: a never-sending keepalive fails the frame sequence; no event reset leaves resets at 4 (< 5); a goroutine started at the first event leaves the lease-hook ticks untaken (2 s guard). C11d/e are in TestForkKeepaliveStopJoins / TestForkKeepaliveResetNeverBlocks. Read, not re-run as mutants.
- Keepalive stop cancels a send in flight and joins before every terminal frame and on defer; no goroutine leak found.
- `-race -count=10 -run 'Fork|Keepalive|Relay' ./internal/service/` -> ok 12.7 s, no DATA RACE (run by this reviewer; Codex could not reach Docker).

## Remaining risk

- #1 above: refusal vs deadline classification - regression, fix before merge (one-line move + pin).
- Terminal frames to a non-reading client can still block up to the write margin (30 s) after the stream ends - recorded-by-design.
- forkPersist's DB write uses the request ctx, not D: a slow DB can delay delegation Release past D - pre-existing (not a send hang).
- Early pre-relay error frames use sendOrCancel / raw writes - pre-existing, cannot block (first frame, empty buffer).
- TestForkKeepalive keeps 2 s wall-clock guards (tick hand-off, frame poll): not a flake source at that size, but "no timing" overstates it - recorded test gap.
- Deadline pin uses a fake answerer; real Pool lease recovery is argued from pool.go, not exercised - recorded test gap.

## Tests touched

internal/service/chat_fork_stream_test.go, internal/service/chat_fork_test.go.

## Verdict

SHIP WITH FIXES (#1 required: reorder the deadline check below the ledger check + pin; the err-gate is an optional operator decision; #2 cleanup). No third review round needed for a reorder + pin; the main session verifies.
