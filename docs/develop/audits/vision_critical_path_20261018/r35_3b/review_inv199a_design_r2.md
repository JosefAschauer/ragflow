# Review: inv199a_design.md, amendments after r1 (r2, final round)

Reviewer: codex gpt-6-astra (profile: default), exit 0, plus an in-model verification pass. Scope: the section
"Amendments after review r1" (items 1-15) of `inv199a_design.md` at HEAD 7a5255407; the amendment diff
7e1918e25..7a5255407 is in `/tmp/ragflow-go-review-inv199a-r2.patch`, Codex's output in
`/tmp/ragflow-go-codex-review-inv199a-r2.out`. Codex left the tree unchanged (`git status --short` equals the start
state; no new `.pyc` under vision_sidecar/). One stdlib probe ran (`python3 -B -I /tmp/inv199a-r2-probe/probe.py`,
outside the tree, no fork imports). Every finding below was re-read against the cited code.

## Impact checked

CodeGraph is initialized (CLI explore/node/callers/callees/impact; Serena where CodeGraph misses interface calls).

- `Registry.Extend`: proposed, absent. Its writes reach every reader of `Delegation.Deadline`:
  `Registry.build` (registry.go:175, input check, unpublished), the purge in `Register` (:163, under `r.mu`),
  `lookup` (:270, read after `r.mu.Unlock()`), `Recheck` (:353, read after unlock; caller route.go:689, the query
  Shell, not the answer path) and `Gateway.bounded` (gateway.go:285, unlocked; callers `forward`, `serveExists`,
  `serveObject`). `forkTurnState.deadline` (chat_fork_stream.go:32) is a value copy made at chat_fork.go:230; it
  feeds `turnCtx` (:63) and `StreamContext` (:65). `Release` is deferred in `forkTurn` (chat_fork.go:186).
- `forkRelay`: one caller `forkTurn` <- `ChatCompletions`. `startForkKeepalive`: `forkRelay` (:73, under `turnCtx`)
  and two tests. `sendBounded` (chat_session.go:1188, closure): every fork send.
- `Pool.run`/`Pool.Stream` (pool.go:293-346): `PoolAnswerer.Stream` via `Streamer`; shared with query/admit/validate.
  Lease wait and computation share one `ctx`. `process.stream`/`watch` (process.go:227-256, :305-336): the watchdog
  ends a request only on `ctx.Done()` (ErrDeadline) or RSS. `process.relay` (:342-387; CodeGraph misses its caller
  `stream`, Serena confirms): sequential reads, `onEvent` synchronous.
- Worker: `Frames` (canonical_answer.py:719-764) built per request in `handle` (:300-366); `frame()` reads `seq`,
  `write()` increments it after the pipe write. `handle` drains (:359-361) **before** writing the terminal (:365).
  `main` (:860-884) calls `isolate("answer")` before `AnswerWorker`; `isolate` (canonical_bootstrap.py:287-300)
  runs `os.environ.clear()`. `liveness_reporter`/`report_liveness` (vendor/common/liveness.py): a ContextVar;
  `report_liveness` calls the callback synchronously in whatever thread and context it runs in.
- Fork: `_relay_sse_with_keepalive`/`_queue_liveness_reporter` (chat_api.py:153-237), reporter installed only in the
  stream producer (:1824); non-stream `rag_agent` has none (:1862-1868).

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High | inv199a_design.md:117 (am. 8); canonical_answer.py:359-365; process.go:227-256 | "The clock stops at `final`" cannot exclude the drain: the worker writes `final` only after `drain(loop)`, so Go sees nothing between the last event and `final`, and the silence cut fires during a drain longer than the bound after the whole answer streamed (no `final`, no persist: a lab-only cut, against am. 1). "The pool's existing kill bound" has no referent once am. 2 removes the stream request deadline: the watchdog only acts on `ctx.Done()`. r1 F7 stays open. | Add a worker frame marking generation done / drain started (e.g. `{"type":"draining"}`, seq-consuming, strict keys), stop the silence clock on it, and state the drain's bound explicitly (none, as the fork has no drain, or a named lab bound recorded as a deviation). Pin: answer streamed, sibling pending > bound, then `final` -> persisted, not cut. | VERIFIED (code); a drain that long SUSPECTED |
| 2 | High | inv199a_design.md:96-100 (am. 2) | The sliding rule `now + bound + margin` is undefined for `idle_timeout` 0 (the fork's "never cut", L4, am. 9): every `event`/`alive` would set the delegation to now + 30 s, so a silent unit > 30 s gets `token_expired` and the turn fails as FailGateway; if Extend only moves forward, the initial deadline expires instead. Also no transition is stated at the `bound` frame itself: a first unit with bound > remaining initial deadline expires before its first report; and the design says both that the pool context carries no deadline and that a no-`bound` turn keeps the 3600 s cap, without saying how one context does both (a `WithDeadline` context cannot be lifted when `bound` arrives). | Specify: on `bound` > 0, Extend to now+bound+margin and disarm the 3600 s timer (stream context = cancel-cause context plus a stoppable timer, not `WithDeadline`); on `bound` 0, the delegation's deadline becomes "until Release" (no expiry; purge must skip live entries); on no `bound`, the 3600 s cap. Pins: bound 0 + silent unit > margin with a gateway read; first unit longer than the initial cap but shorter than the bound. | VERIFIED |
| 3 | Medium | inv199a_design.md:97 (am. 2); registry.go:163, :262-272, :345-355; gateway.go:284-286 | Extend makes `Deadline` mutable, but `lookup` and `Recheck` read it after releasing `r.mu` and `bounded` reads it with no lock; `time.Time` is a multi-word struct, so a concurrent Extend is a data race (torn reads possible). Locking Extend with `e.mu` alone leaves the purge (under `r.mu`) unsynchronised. | Name one synchronisation for the field (e.g. an `atomic.Int64` of UnixNano, or `e.mu` for every reader incl. the purge, with lock order `r.mu` -> `e.mu`). Pin under `-race`: Extend concurrent with lookup, `bounded`, Register/purge and Release. | VERIFIED (design omission) |
| 4 | Medium | inv199a_design.md:114 (am. 7); chat_fork_stream.go:63, :73, :179-185; chat_fork.go:230 | The keepalive goroutine runs under `turnCtx` = `WithDeadline(ctx, st.deadline)`, a value copy of the **initial** deadline: in a stream turn that outlives it (allowed now: no total cap), keepalives stop in alive-only stretches, while the fork sends them for the whole stream. Am. 7 moves the post-stream frames off `turnCtx`; it should also name `forkFailure`'s `turnCtx.Err() == nil` guard (:182). | Run the keepalive under the stream lifetime (the relay's cancel, not a deadline); replace the `forkFailure` guard with am. 7's post-stream budget. Pin: stream turn alive past the initial deadline keeps receiving keepalives in an alive-only stretch. | VERIFIED |
| 5 | Medium | inv199a_design.md:31-33 (item 1), :120-122 (am. 9-10); canonical_bootstrap.py:287-300; canonical_answer.py:863 | The copied `_sse_idle_timeout_for` is to read "the worker's own environment", but `isolate("answer")` clears `os.environ` before `AnswerWorker` and every turn and restores only a fixed set; `SSE_IDLE_TIMEOUT_SECONDS`, `SSE_KEEPALIVE_INTERVAL_SECONDS` and `LLM_TIMEOUT_SECONDS` from `fork_sidecar.env` (process.go:75) never reach the helper. L5 cannot pass; the bound is always the default. | Capture these variables before `isolate` (or add them to the isolation environment by name, as `symbol_env`) and pass them to the copied helper; an unparsable value fails at start-up as the fork's import does. Pin L5 through the real start-up path (`main` -> `isolate` -> turn), not a patched-env helper call. | VERIFIED (clearing pre-existing; the new contract does not account for it) |
| 6 | Medium | inv199a_design.md:101-104 (am. 3); vendor/common/liveness.py `report_liveness`; canonical_answer.py:734-764 | With a non-reentrant `threading.Lock`, the callback can self-deadlock on the loop thread: if GC finalises an abandoned `reports_liveness` coroutine while `Frames.event`/`terminal` holds the lock (an allocation-triggered collection during `encode_frame`), its `finally: report_liveness()` runs synchronously in the current context (the turn's, reporter installed) and blocks forever on the held lock. Probe (`/tmp/inv199a-r2-probe/probe.py`, stdlib only): `['DEADLOCK(would block forever)']`. Codex found no reentrant path in the current encode/write code; this one is through the GC. | The callback takes the lock with `acquire(blocking=False)` and drops the report when it fails (a frame being written is itself activity), or uses an RLock plus an in-write flag. Pin: callback invoked while the lock is held on the same thread returns without a frame. | Mechanism VERIFIED (probe); reach in the answer path SUSPECTED |
| 7 | Low | inv199a_design.md:101-104 (am. 3); canonical_answer.py:728-742 | "A lock shared with event and terminal writes" is ambiguous: `frame()` reads `seq` before the write and `write()` increments it after, so a lock around `write` alone lets a thread and the loop build frames with the same seq (Go: protocol failure). The throttle state is also shared across threads. | State that the critical section spans the closed check, throttle check, seq allocation, encode, write and increment; `closed` is set and the terminal written inside one section. Pin L6 with two threads racing the loop: seq contiguous. | VERIFIED |
| 8 | Low | inv199a_design.md:96-97 (am. 2), :122 (am. 10) | The delegation slides to last + bound + margin (30 s), but the cut is taken on ticks, up to one keepalive interval after last + bound. With a keepalive interval > 30 s (am. 10 makes it configurable) a gateway read between the delegation's expiry and the cut is refused, and precedence (am. 6) then reports FailGateway instead of the fork's silent close. | Extend to now + bound + interval + margin. | VERIFIED (arithmetic) |
| 9 | Low | inv199a_design.md:91-95 (am. 1), :105-107 (am. 4), :126-129 (am. 12) | Non-stream turns are not specified on the wire: the `bound` insertion after `merge_generation_config` precedes both branches, so the worker sends `bound` (and, with the reporter installed there, `alive`) in non-stream turns, where the fork installs no reporter. Go's handling (accept and ignore, or protocol failure per L8) is unstated. | Either write `bound` and install the reporter only on the stream branch (fork parity), or state that Go accepts and ignores both in non-stream turns. Pin either way. | VERIFIED |
| 10 | Low | inv199a_design.md:114 (am. 7) | With `idle_timeout` 0, am. 7's send watchdog does not exist and am. 1 removed the outer cap, so event and keepalive sends to a connected client that stops reading block until the client's connection closes. The fork relies on its front proxy for this (nginx `proxy_buffering off`, default `send_timeout` 60 s); no lab compose file (docker/compose*.yml) has an nginx in front of the Go API. | State the bound-0 send behaviour (unbounded, or a named lab send timeout recorded as a deviation). | VERIFIED (design, lab compose); the fork's effective nginx `send_timeout` SUSPECTED (default assumed) |
| 11 | Low | inv199a_design.md:98 (am. 2); gateway.go:284-286 | `bounded` fixes each read's budget at its start, so a read that outlasts (last + bound + margin - start) is cancelled although alive frames keep extending the delegation. "Reads are short" is not enforced; with bound ≥ 615 s this needs a 10-minute gateway read. | Accept and record it, or bound answer-gateway reads by the turn's cancellation. | VERIFIED (code); reach SUSPECTED |
| 12 | Low | inv199a_design.md:132 (am. 14) | L9 with an injected clock still passes the tick-free mutant unless the activity lands after the nominal bound and before the next tick (r1 F8). | Bound 20 s, ticks at 15 s and 30 s, activity at 25 s: fork-style survives, a continuous check cuts at 20 s. | VERIFIED |

## Verified clean

- F1/F2 (am. 3-4): thread-direct writes and a per-turn `closed` flag on that turn's `Frames` remove the delayed and
  stale-report mechanisms; the ContextVar is copied into executor threads, so a stale thread holds the old turn's
  callback and `closed` stops it. Installing the reporter at the `bound` write matches chat_api.py:1824. Blocking
  `os.write` (no buffered stdout to flush); a full pipe blocks the reporting thread while holding the lock, and for
  bound > 0 the Go send watchdog ends it.
- F3/F9 (am. 1, 15): dropping the non-stream cut matches the fork. Non-stream fork turns are bounded only by nginx
  `proxy_read_timeout 3600s` (ragflow_p1 docker/nginx/proxy.conf:7): Quart's `RESPONSE_TIMEOUT` (600 s,
  api/apps/__init__.py:74; its comment "for slow LLM responses" is misleading) wraps sending the response, not the
  handler's computation: the fork venv's quart/asgi.py awaits `self.app.handle_request(request)` (:108) before
  `asyncio.wait_for(self._send_response(...), timeout=RESPONSE_TIMEOUT)` (:117).
  The lab's 3600 s `StreamContext` bounds queue, computation and drain of a non-stream turn; the API server's write
  timeout is cleared on the fork path.
- F4 (am. 5): a lease-wait-only timer with 0 default leaves the other pools unchanged.
- F5/F6 (am. 6-7): precedence, terminal-wins, the independent send watchdog and short post-stream budgets close the
  r1 control-flow and send findings (except findings 4 and 10 above).
- F10-F14 (am. 9-13): domain normalisation, protocol stays v1 with joint deploy, the route-copy insertion and
  digest, the rendered config location. A stream turn kept alive forever has no time bound in either system
  (fork parity); its Go resources (delegation, lease, goroutines) are held, not leaked, and freed by the deferred
  Release on any exit.

## Remaining risk

| Item | Kind |
|---|---|
| Findings 1-4: the drain cut, bound-0 delegation expiry, the unsynchronised mutable deadline, keepalive under the initial deadline | Regressions this design would introduce (blockers) |
| Findings 5 (env cleared by isolate) | The clearing is pre-existing; the bound contract that ignores it is new |
| Findings 6-12 | New in this design; precision fixes for the implementer brief |
| A stream turn whose worker reports alive forever holds the single answer worker (and its delegation) indefinitely | Intentional fork parity under D6; recorded, not a defect |
| No partial persist on a cut (199b); no 2 s incremental persist; the lab kills the worker on client disconnect where the fork's producer finishes and persists | Pre-existing deviations (the disconnect one predates this slice) |
| Answer `queue_timeout` 900 s: the fork has no worker queue | Pre-existing lab structure, kept as a named bound |
| Gateway HTTP server `Read/WriteTimeout = query.Timeout` per request (fork_retrieval.go:93) | Pre-existing, independent of Extend |

## Verdict

DO NOT SHIP as written (Codex: DO NOT SHIP). Findings 1 and 2 break am. 1's own premise (no lab-only cut), 3 is a
data race and 4 a parity loss; all four need text changes in the design, not only in the implementer brief.
Findings 5-12 are precision fixes for the same amendment. This is the second and last round: the operator decides
between a third amendment pass on 1-5 (each is small and local to the design text) and moving on with them
recorded as gaps.
