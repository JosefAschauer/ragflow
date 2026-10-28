# Review: inv199a_design.md, third amendment pass (r3, operator-approved under D24)

Reviewer: codex gpt-6-astra (profile: default), exit 0, plus an in-model verification pass. Scope: the section
"Amendments after review r2 (third pass, operator-approved under D24)" (items 1-10) of `inv199a_design.md` at HEAD
5498881f9; the amendment diff 5498881f9~1..5498881f9 is in `/tmp/ragflow-go-review-inv199a-r3.patch`, Codex's output
in `/tmp/ragflow-go-codex-review-inv199a-r3.out`. Codex left the tree unchanged (`git status --short` equals the start
state apart from this file; no new `.pyc` under vision_sidecar/). No pytest, no LLM call, no container touched. Every
finding below was re-read against the cited code; Codex findings that did not match a line were dropped.

## Impact checked

CodeGraph is initialized (CLI explore/node/impact/callers/callees; Serena for `process.stream -> relay` and the
interface calls CodeGraph misses).

- Delegation deadline readers and writers (`internal/forkquery/registry.go`, `gateway.go`): `build` :175 (refuses a
  deadline not after now), the purge in `Register` :162-166 (`now.Sub(old.Deadline) > ledgerRetention`, under `r.mu`),
  `lookup` :270 and `Recheck` :353 (`!now.Before(e.Deadline)`), `Release` :334 (delete), `Gateway.bounded` :284-286
  (`WithTimeout(ctx, e.Deadline.Sub(now))`; callers `forward`, `serveExists`, `serveObject`). `forkanswer.Delegations`
  (laberror.go:166-171) has no `Extend`: the interface and its fakes (`spyDelegations`, `stubDelegations`,
  `fakeDelegations`) gain it.
- Turn contexts (`internal/service/chat_fork_stream.go`): `turnCtx` :63 (`WithDeadline`), `StreamContext` :65
  (laberror.go:236-238, `WithDeadline` minus margin), keepalive under `turnCtx` :73, outcome order :103-123
  (`ctx.Err()` -> Refused -> `streamCtx.Err()` = FailDeadline -> pool error), `forkFailure` guard :182, `forkPersist`
  :194, `forkEndFrameFor` :246 / `forkSuccessBody` :255 read `terminal.RerankFallback`. Keepalive goroutine drops a
  failed send and continues (:319-322).
- Pool (`internal/forkquery/worker/process.go`): `watch` maps every `ctx.Done()` to `ErrDeadline` (:239-241);
  `relay` :342-387 admits only `event` and the four terminals (default :385 = ErrProtocol); shared by the query,
  admit and validate pools. `forkanswer.DecodeTerminal` / `terminalKeys` (contract.go:129-134): `final` and `error`
  require `rerank_fallback`.
- Client send: `sendBounded` closure (chat_session.go:1188-1200) is a send on the handler's `streamChan` (capacity
  32, handler/chat_session.go:266); the handler goroutine does the network `Write` (:278-285).
- Worker (`vision_sidecar/canonical_answer.py`): `handle` :303-370; kinds and `retire` fixed in the except chain
  :327-358; drain only when `not retire` (:359-361), so `refused`, the stream generate error and BaseException never
  drain, while a non-retiring bare `boundary` (:342-345), setup errors and non-stream finals do; `retire` can turn
  true after the drain (`tasks.unclean`, :361); `rerank_fallback` assigned only at :364; for `error` turns
  `fallback = []`, so all their records come from `recorder.take()` after the drain; `Frames.terminal` downgrades a
  non-encoding terminal to `boundary` (:754-764); a BoundaryError outside the turn's try reaches `main` as fatal
  (docstring :304-306).
- Fork (`/home/jo/rf/ragflow_p1/api/apps/restful_apis/chat_api.py`, read only): relay :178-237 (silence checked on
  the keepalive clock, which alive reports do not reset), reporter installed inside the detached producer :1824,
  persist in its `finally` before the end frame and `_STREAM_DONE` (:1838-1841), siblings orphaned; non-stream
  :1862-1868 (no reporter, returns after the first answer). nginx (`docker/nginx/proxy.conf`): `proxy_read_timeout`
  and `proxy_send_timeout` 3600 s; no `send_timeout` set, so nginx's default 60 s applies.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High | inv199a_design.md:164-165 (am. 2); registry.go:163, :270, :353; gateway.go:285 | "No deadline" as `Extend(token, time.Time{})` inverts every reader that exists: the purge computes `now.Sub(zero)` (saturated, > 1 h) and deletes the live entry on the next `Register` of any other turn; `lookup` and `Recheck` see `!now.Before(zero)` and refuse with `token_expired`; `bounded` builds an already-expired context. Am. 3 names the readers only for locking, not for the zero rule; r2 F2's "purge must skip live entries" is not carried over. Scenario: a dialog with grounding timeout None (bound 0) -> the first gateway read fails immediately (or, after a concurrent turn registers, `token_unknown` with no ledger, so the refusal precedence is lost too). | State the sentinel explicitly (an `IsZero()` branch or a `noDeadline` flag) at all four readers plus am. 3's accessor: purge skips it, lookup/Recheck never expire it, `bounded` uses the caller's context only. State the ordering: `Register` keeps its future-deadline check with the 3600 s fallback deadline, then `Extend` to "none" on `bound` 0. Pins: bound 0 + gateway read after > margin; bound 0 + a second `Register` while the first turn is live. | VERIFIED |
| 2 | High | inv199a_design.md:158-163 (am. 1), :172-173 (am. 4); chat_fork_stream.go:103-123; process.go:239-241 | The design does not say how the relay tells the new cancel causes apart, and the existing code collapses them: with cancel contexts, the silent cut, the drain timeout, the 3600 s fallback timer and the send timeout all end `streamCtx`, the pool reports every one as `ErrDeadline`, and `forkRelay` maps `streamCtx.Err() != nil` to FailDeadline before any terminal handling. Scenario: answer fully streamed, sibling outlives 120 s, Go cancels -> FailDeadline, no persist, coded error frame: exactly r2 F1's failure, which am. 1 meant to fix. The send-timeout "client gone" (am. 8) leaves the request `ctx` alive, so the `ctx.Err()` branch (:103) does not catch it either. Am. 4's claim that the `forkFailure` guard "is reached only by the deadline cause" is not true of the code: `turnCtx.Err() == nil` is false for any cancellation, so whichever context the fallback timer cancels decides whether the coded deadline frame is sent (today it is, within the write margin). | Cancel with named causes (`context.WithCancelCause`: `errForkSilent`, `errForkDrainTimeout`, `errForkClientGone`, a deadline cause for the fallback timer) and dispatch on `context.Cause(streamCtx)` before the `err != nil` branch; extend r1 am. 6's precedence: client gone (request ctx or send timeout) > gateway refusal > drain timeout (handled as the held terminal) > silent > deadline. Say the fallback timer cancels the stream/pool context only, leaving the turn context for the post-stream budget. `AfterFunc.Stop() == false` (already fired) means the cap wins even if `bound` arrives in the same instant. Pins: one per cause, each asserting outcome, persist and frames. | VERIFIED |
| 3 | High | inv199a_design.md:159-163 (am. 1); canonical_answer.py:335-364; contract.go:129-134; chat_fork_stream.go:134-171 | The timeout path is specified only as "persist ... and end the stream normally (the answer was already streamed)", but the drain also follows non-stream finals and setup errors, and the `error` kind's `rerank_fallback` does not exist before :364. Scenario A: non-stream turn, answer computed, sibling > 120 s -> nothing was streamed; the answer exists only in the draining `data` and must become `RouteSuccess` (or `RouteError` for an error). Scenario B: a setup error drains (the stream generate error does not: it retires) -> its body/status must be sent, not an end frame. Scenario C: draining values copied from `values` at :359 lack `rerank_fallback`; reconstructing a `Terminal` through `DecodeTerminal` fails (required key), and an empty list loses the end frame's `rerank_fallback` marker (`forkEndFrameFor`) for records already made. | Specify: the draining frame carries the full terminal value set, with `rerank_fallback = fallback + recorder.take()` taken before the drain and the terminal carrying that list plus the drain's own records; on drain timeout Go completes exactly as for a terminal of that kind, phase and request mode (stream final, stream setup error, non-stream success/error). Admit `draining` with its own strict validator and the result-frame size limit (non-stream `data` is the whole answer), not the event decoder. | VERIFIED |
| 4 | Medium | inv199a_design.md:158-163 (am. 1), :178-181 (am. 6); fork chat_api.py:1824 | Frames after `draining` are unstated. The siblings the drain waits for are the ones still running fork code, and they inherited the reporter ContextVar (installed at the `bound` write, am. r1-4), so `alive` frames between `draining` and the terminal are expected; under the strict relay (L8 style) an unexpected frame is a protocol failure, which turns a fully streamed answer into FailResult. | Either set the `closed` flag (under the lock) when `draining` is written, so no `alive` follows it, or have Go admit and ignore `alive` after `draining` (no clock reset). Pin: a sibling reports during the drain. | VERIFIED (mechanism); a reporting sibling SUSPECTED |
| 5 | Medium | inv199a_design.md:183-184 (am. 8); chat_fork_stream.go:319-322 | The send timeout only ends the turn when an event send times out: the keepalive goroutine drops a failed send and continues. In an alive-only stretch (a long grounding or LLM unit) no event is sent, so a client that stopped reading holds the worker until the unit ends and the next event send times out; with bound 0 that is unbounded per unit. nginx's `send_timeout` applies to any write, keepalive comments included. | A keepalive send that times out cancels the turn with the client-gone cause (finding 2). Pin: alive-only stretch, client not reading -> turn ends within send_timeout + one interval. | VERIFIED |
| 6 | Medium | inv199a_design.md:183-184 (am. 8); handler/chat_session.go:266-285; chat_session.go:1188-1200 | "A single client send blocked longer than 60 s" is measured on the `streamChan` send (capacity 32), not on the network write: a slow but progressing client (the handler mid-`Write` of queued frames for > 60 s) is declared gone, the worker killed and the persist skipped, where nginx (inactivity between two successive writes) keeps such a client. | Measure write progress where the bytes are written (the handler's `Write` with a per-write deadline via `http.ResponseController.SetWriteDeadline`, or a progress timestamp the send timeout reads), or record the channel-wait measure as a lab deviation. | Mechanism VERIFIED; reach SUSPECTED (needs a client below the answer's token rate) |
| 7 | Low | inv199a_design.md:158-159 (am. 1); canonical_answer.py:342-345, :359-361 | A non-retiring bare `boundary` drains without a `draining` frame (`kind` is `final`/`error` only), so the silence clock keeps running through its drain and a long drain reports `silent` instead of FailBoundary. Reach is small (raised before run_turn's first await, so few siblings). | Write `draining` for every non-retiring kind, or state that a `boundary` drain stays under the clock. | VERIFIED (code); a long drain there SUSPECTED |
| 8 | Low | inv199a_design.md:158-159 (am. 1); canonical_answer.py:304-306, :754-764 | A draining frame whose values do not encode (over the result limit) raises a BoundaryError in `handle` outside the turn's try, which `main` treats as fatal (exit 1): Go sees a crashed worker (FailWorker) where today `Frames.terminal` writes a `boundary` with the encode code. | Encode `draining` with the terminal's fallback: on BoundaryError skip the draining frame (the terminal then downgrades to `boundary` as today). | VERIFIED (mechanism); a > 64 MiB answer SUSPECTED |
| 9 | Low | inv199a_design.md:166-167 (am. 2), :158-163 (am. 1) | A non-stream turn (no `bound`, am. 7) whose draining arrives near the 3600 s fallback: neither the timer nor the delegation deadline is said to cover the 120 s drain, so the cap or a gateway refusal can end an already computed answer as FailDeadline/FailGateway. | Say whether `draining` stops the fallback timer (and extends the delegation by drain_timeout + margin), or accept the edge. | VERIFIED (arithmetic) |

Findings 1-3 are design-text defects (the amendment is not implementable as written); 4-6 need a sentence each in
the design; 7-9 are precision for the implementer brief.

## Verified clean

- r2 F3 (am. 3): one lock (`r.mu`) for the deadline's reads and writes, the purge included, plus a `-race` pin
  closes the data race; `Release` needs no change (it deletes under `r.mu`; Extend after Release must no-op).
- r2 F4 keepalive lifetime (am. 4): under a cancel context the keepalive lives as long as the turn.
- r2 F5 (am. 5): withdrawing L5 and recording the cleared environment is accurate (canonical_bootstrap.py:287); the
  copied helper and the chat clients read the same (empty) environment, so the bound is the default and consistent.
- r2 F6/F7 (am. 6): non-blocking acquire removes the GC-finaliser self-deadlock; with the throttle check inside the
  lock a dropped report does not advance the throttle timestamp. "A later one follows within the bound" is not
  guaranteed (fork reporters fire at unit ends and back-off handlers), but a drop happens only while another
  writer holds the lock: an `event`/`alive` (itself activity Go reads), a throttle-suppressed `alive` (one was
  written < 1 s ago), or `draining`/terminal (clock stopped). While the holder is blocked on a full pipe Go is not
  reading frames either, so nothing Go would have seen is lost; the send timeout ends that case. No false cut.
- r2 F8: extension by bound + keepalive interval + margin covers the tick lag.
- r2 F9 (am. 7): `bound`/`alive` stream-only matches the fork (reporter inside the stream producer, :1824; none on
  the non-stream path); the guard must be the same `stream` value the route pops (`stream_mode`, :714-716).
- r2 F11 (am. 9): per-read budget recorded; with "no deadline" it becomes the caller's context (finding 1).
- r2 F12 (am. 10): bound 20 s, ticks 15/30/45 s, activity at 25 s: fork-style survives 30 s and cuts at 45 s; the
  continuous-check mutant cuts at 20 s; the reset-on-keepalive mutant survives 45 s. Holds because the check rides
  the keepalive timer, which `alive` must not reset (the fork's `last_frame` clock, chat_api.py:208-235).
- Drain-timeout persist parity: the fork persists in the producer's `finally` and orphans siblings, so persisting
  from the draining values on timeout matches it; killing the worker does not invalidate the captured persist.
- Register's future-deadline check (`build` :175) can stay: every turn registers with the fallback deadline first.

## Resolution of r2 findings

| r2 | Status |
|---|---|
| F1 drain cut | Partially: the frame and the named bound fix the timing; values, non-stream/setup completion, cause dispatch and post-draining frames open (findings 2-4, 7-8). |
| F2 bound 0 / contexts | Partially: the stoppable timer is implementable; the zero sentinel is not specified at the readers (finding 1). |
| F3 race | Resolved. |
| F4 keepalive | Partially: lifetime fixed; the `forkFailure` reasoning is wrong (finding 2). |
| F5 environment | Resolved as a recorded pre-existing limit. |
| F6 self-deadlock | Resolved. |
| F7 lock scope | Resolved. |
| F8 extension | Resolved. |
| F9 non-stream frames | Resolved for `bound`/`alive`; `draining` on non-stream is finding 3. |
| F10 bound-0 sends | Partially: bounded for event sends only and measured on the channel (findings 5-6). |
| F11 gateway budget | Resolved as recorded. |
| F12 L9 | Resolved. |

## Remaining risk

| Item | Kind |
|---|---|
| Finding 1 (zero sentinel at purge/lookup/Recheck/bounded) | Regression this design would introduce if implemented as written |
| Finding 2 (cause dispatch; drain timeout reported as FailDeadline) | Regression (re-creates r2 F1) |
| Finding 3 (non-stream / setup / rerank_fallback on drain timeout) | Regression (wrong or failed completion of computed answers) |
| Findings 4-6 | New in this design; 4 can fail fully streamed answers, 5-6 are send-timeout precision |
| Findings 7-9 | New, edge cases |
| No persist on client gone: pre-existing in kind (the fork's detached producer persists), but am. 8's 60 s send timeout makes it far more reachable than the old 900 s deadline | Pre-existing deviation, reach increased by this design |
| No partial persist on a cut (199b); no 2 s incremental persist | Pre-existing, recorded |
| Always-alive stream turn holds the single answer worker | Fork parity under D6 |
| Answer frame types admitted in the shared pool relay also admit them for query/admit/validate workers | New, low (no such worker emits them) |

## Verdict

Not implementable as written (Codex: DO NOT SHIP). Findings 1-3 each need a design sentence or two (the sentinel at
four readers, cause-tagged cancellation with the extended precedence, and kind/phase/mode-complete drain-timeout
completion with a full value set); 4-6 one sentence each. With those added the amendment is implementable; the
review cap is past, so the operator decides between a fourth text pass and carrying 1-9 into the implementer brief as
binding requirements.
