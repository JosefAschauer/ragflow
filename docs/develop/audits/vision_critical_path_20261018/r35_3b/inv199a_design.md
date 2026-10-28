# 3b slice inv-199a: the fork's per-unit silence bound for fork chat turns (design, 2026-10-28)

From `inv199_enumeration.md` with its review r1 amendments (`review_inv199_enum_r1.md`). Split (advisor,
2026-10-28): **199a** = the bound, the liveness frames and the outer caps; **199b** = persisting the partial answer
on a cut (needs an in-turn cancel channel in the worker; its own enumeration). TIER complex (worker→Go wire contract).

## Hard facts (verified this session)

- Fork: relay `chat_api.py:178-237` (keepalive clock from the last frame sent; silence clock from the last payload
  or liveness report; checked on keepalive ticks only; past the bound: cancel the producer, send
  `": stream closed after producer went silent\n\n"`, end); bound `:110-151` (`max(LLM_TIMEOUT_SECONDS or 600,
  grounding timeout) + SSE_KEEPALIVE_INTERVAL_SECONDS (15)`, grounding timeout `None` → no bound,
  `SSE_IDLE_TIMEOUT_SECONDS` overrides, 0 disables); reporter `:153-175` (≤ 1/s, `call_soon_threadsafe`); reporters
  `llm_service.py:619` (`@reports_liveness async_chat`), `:697, :757`, `chat_model.py` exception/back-off handlers,
  `search.py:2629`. Stream only; non-stream unbounded. No total cap.
- Go: one deadline `now + answer.timeout (900 s) + margin` (`forkanswer/laberror.go:224-226`, `chat_fork.go:177`)
  bounds the delegation (`registry.go:175, :270, :353`), the gateway reads (`gateway.go:284` `bounded`), the pool
  request (queue wait and computation; the pool SIGKILLs the process group when the context ends,
  `worker/process.go:227-256`), the post-turn drain and every client send (`sendBounded`, `chat_session.go:1188`).
- Pool relay `process.go:342-387`: frames must have seq 1..n; types other than `event` and the terminals are a
  protocol failure. `forkanswer.Answerer`/`Streamer` (`contract.go:254-260`) carry events only.
- Worker `canonical_answer.py`: `Frames` (`:719-741`) is not thread-safe; `main` reads stdin only between turns
  (`:880-884`); the route module cannot be imported, so route code runs as reviewed copies whose digests are pinned
  (`test_canonical_answer.RouteCopyDriftTests`). The worker's environment is exactly `fork_sidecar.env` (lab: none).
- Keepalive (`chat_fork_stream.go:303-335`) exists for stream turns only.

## Design

### Worker (`vision_sidecar/canonical_answer.py`, `ANSWER.md`)

1. A reviewed copy of `_sse_idle_timeout_for` / `_default_sse_idle_timeout` (`chat_api.py:110-147`) with its digest
   pinned; it reads the worker's own environment and the dialog's `llm_setting`, so Go never re-parses either
   (review F8, F9).
2. After setup (the dialog is found and its model config merged, before the first `async_chat`/`rag_agent`), the
   worker writes one `{"type": "bound", "request_id", "seq", "idle_timeout": <seconds, 0 = none>}` frame.
3. `liveness_reporter` (vendored `common/liveness.py`) is installed around the turn with a callback that, at most
   once per second (monotonic), schedules on the worker loop (`call_soon_threadsafe`) the write of
   `{"type": "alive", "request_id", "seq"}`. Writes happen only on the loop thread, so they serialise with `emit`
   (review F3). A flag set before the terminal frame is written drops any later report.
4. Both frames consume seq numbers. `ANSWER.md`: frame table, the "bound"/"alive" rules, recorded deviations "no
   partial persist on a cut (199b)" and "no 2 s incremental persist during a turn" (review F1).

### Go

5. Pool relay (`process.go`): `bound` and `alive` are admitted with their exact key sets and consume seq; they reach
   a new activity callback. `Streamer.Stream`/`Answerer.Stream` gain it (an `onActivity func(Activity)` beside
   `onEvent`, `Activity{IdleTimeout *time.Duration}`), as do `PoolAnswerer` and the test fakes.
6. `forkRelay` silence clock: armed by the `bound` frame (fork: the clock starts with the producer; Go sees setup end
   — within one keepalive of the fork); reset by every `event` and `alive`; checked on a tick every keepalive
   interval in stream **and** non-stream turns (non-stream has no keepalive today: a tick without a send). Silent
   ≥ bound (bound > 0) → cut: cancel the stream context with cause `errForkSilent` (the pool kills the worker as on
   any cancel), outcome `silent`, stream: send `": stream closed after producer went silent\n\n"` and end (no
   `data: true`, as the fork); non-stream: a coded lab failure `FailSilent` (the fork has no bound there; recorded as
   a lab safeguard, reversible). No `FailDeadline` on this path (review F7).
7. Outer caps (review F4, F5): `answer.timeout` becomes the outer cap, default **3600 s** (the fork's effective outer
   bound is nginx's 3600 s client read timeout); it still bounds the delegation, gateway reads and the pool request.
   New named bounds: queue wait for a worker `answer.queue_timeout` (default 900 s, the old turn budget); a blocked
   client send is bounded by the silence bound when one is armed (a client that stops reading cannot hold the worker
   past the bound), else by the outer cap; the post-turn drain keeps its current bound.
8. A turn whose `bound` never arrives (setup failure, old worker) keeps today's behaviour under the outer cap.

## Shape table (all stub-model turns; no paid call)

| # | turn | expected |
|---|---|---|
| L1 | units each < bound, total > 900 s (fake clock) | completes, `final` |
| L2 | one unit silent ≥ bound, stream | cut; fork comment; outcome `silent`; worker killed; no persist |
| L3 | same, non-stream | `FailSilent` |
| L4 | grounding timeout 0 | `idle_timeout` 0, no cut |
| L5 | `SSE_IDLE_TIMEOUT_SECONDS` in `fork_sidecar.env` | worker sends it; 0 disables |
| L6 | reports from a worker thread, 50 in 1 s | one `alive`; seq contiguous |
| L7 | report after the terminal | no frame |
| L8 | `alive`/`bound` with an extra key, wrong seq, before `bound`, second `bound` | protocol failure |
| L9 | silence check only on ticks | a unit ending between ticks is not cut |
| L10 | client stops reading, bound armed | send fails within the bound; worker released |
| L11 | queue wait > queue_timeout | today's busy/deadline answer within queue_timeout |
| L12 | worker without the change (no `bound`) | today's behaviour, outer cap |

Mutants: no reset on `alive` (L1); reset on keepalive sends (L2); throttle off (L6); flag off (L7); tick-free check
(L9); send unbounded (L10).

## Deploy

Sidecar and binary together (the strict relay): 0 RUNNING, DB backup, binary in place, api recreate (respawns the
answer pool from the live mount). No lab-data step.

## Amendments after review r1 (`review_inv199a_design_r1.md`, gpt-6-astra, SHIP WITH FIXES)

Decided under D6 (`decisions.md:32`, "we can remove safeguards"): the lab adds no bound the fork lacks.

1. (F9, F3) **No lab-only cut.** Non-stream turns get no silence bound (the fork has none); their outer bound is the
   fork's effective one, nginx's 3600 s read timeout (no byte flows in a non-stream turn, so it bounds the whole
   wait): `answer.timeout` default 3600 s for non-stream. Stream turns get **no total cap** (nginx's
   `proxy_read_timeout` bounds the gap between reads, which keepalives reset): the silence bound is their only
   bound. Design item 7's 3600 s stream cap is withdrawn.
2. (F3 → mechanics) For stream turns the delegation deadline **slides**: every `event`/`alive` extends it to `now +
   bound + margin` (`Registry.Extend(token, t)`; per-read checks `registry.go:270, :353` read the current value;
   `Gateway.bounded` keeps fixing each read's own budget at its start — reads are short). The pool request runs under
   a context cancelled by the cut or the client, not by a deadline. A stream turn without a `bound` frame (setup
   failure) keeps the 3600 s cap.
3. (F1) `alive` is written from the reporting thread under a lock shared with `event` and terminal writes
   (`Frames` gains the lock and a per-turn `closed` flag checked under it), not via the loop: a loop blocked in
   synchronous fork code must not hide reports Go would otherwise miss. Pin: a report from a thread while the loop
   is blocked reaches Go.
4. (F2) The reporter is installed when `bound` is written (the fork installs it after setup, `chat_api.py:1824`), and
   its callback is bound to that turn's `Frames`; `closed` is set before the terminal frame. Pin: a sibling thread's
   report after the turn ends writes nothing into the next turn.
5. (F4) Queue wait: a pool config `queue_timeout` (wait for a worker only; 0 = off; default 0 for the other pools,
   900 s for answer), its own error, the config key admitted by the strict parser (`fork_sidecar_config.go`), and a
   shape "worker acquired, computation runs past queue_timeout → not cut".
6. (F5) Cut control flow: the relay checks the cut's cause before the deadline branch; precedence client gone >
   gateway refusal > silent > deadline; a terminal frame that arrives before the cut wins (the cut is only taken
   when the stream context ends with cause `errForkSilent`). Shapes for each pair.
7. (F6) Sends: event sends are bounded by the silence bound through a watchdog that is reset when a frame is read
   and when a send completes; the frames after the stream (closing comment, coded frames, end frame) get a short
   fixed budget (the existing write margin), not `turnCtx`.
8. (F7) The drain after `final` is not under the silence bound (the fork has no drain; cutting after a streamed
   answer would lose the persist): the clock stops at `final`; the drain keeps the pool's existing kill bound.
   Pin.
9. (F10) `idle_timeout` domain: a finite number ≥ 0; the worker sends 0 for negative, NaN or infinite (the fork's
   "never cut"); Go refuses any other value as a protocol failure.
10. (F11) `bound` also carries `keepalive_interval` (the worker's `SSE_KEEPALIVE_INTERVAL_SECONDS`); Go ticks at it.
11. (F12) The protocol stays `fork-answer.v1` with the new frame types; sidecar and binary deploy together, so a mixed
    deploy is not supported (an old worker sends no `bound` → item 2's fallback; a new worker under an old binary is
    a protocol failure). L12 stays as the fallback pin.
12. (F13) The `bound` write is an insertion into the copied route after `merge_generation_config`
    (`_generation_params.py:42-47`, the fork's point `chat_api.py:1855`); `RouteCopyDriftTests` gains the copied
    bound helper's digest and the insertion is listed as a lab line; its comment at `test_canonical_answer.py:1657-1658`
    is rewritten.
13. (F14) Lab config: `/home/jo/rf/config_go/service_conf.go-lab.yaml` (mounted as `/ragflow-go/lab-conf/
    service_conf.yaml`), not a tree file.
14. (F8) Pins tightened: L1 with events suppressed (only `alive` keeps the turn), L9 with an injected clock, L10 with
    the cut disabled (the send bound alone ends it), L6 with an injected clock; new cells for items 3-8 and 9-10.
15. Rows L3 (non-stream cut) withdrawn; L2's "no persist" is the recorded deviation pending 199b.

## Status after review r2 (`review_inv199a_design_r2.md`, gpt-6-astra: DO NOT SHIP as written; review cap reached)

Operator decision pending: a third amendment pass on F1-F5, or proceed with them recorded as gaps. Open items:
- F1 (High): `final` is written after the drain (`canonical_answer.py:359-365`), so "the clock stops at final" does
  not exclude the drain; needs a `draining` frame that stops the clock and an explicit drain bound.
- F2 (High): sliding `now + bound + margin` with `idle_timeout` 0 expires the delegation 30 s after each frame (the
  fork never cuts); and one pool context cannot be both deadline-free and 3600 s-capped. Needs the Extend rule for
  bound 0 and the context construction stated.
- F3: a mutable `Deadline` is read without a lock (`registry.go:163, :270, :353`, `gateway.go:285`): one
  synchronisation rule and a `-race` pin.
- F4: the keepalive goroutine runs under `turnCtx` (initial deadline): keepalives stop in long stream turns.
- F5: `isolate()` clears the environment (`canonical_bootstrap.py:287`), so `fork_sidecar.env` timeouts never reach
  the copied helper; L5 cannot pass as written (the clearing is pre-existing).
- F6-F12 (precision): non-reentrant lock vs a GC-finalised `reports_liveness` (use a non-blocking acquire and drop),
  the lock's scope (closed check, throttle, seq, encode, write), Extend by bound + interval + margin, frames on
  non-stream turns, unbounded sends with bound 0 (no nginx in the lab), long gateway reads, the L9 pin timing.
Remaining risk: F1-F4 regressions this design would introduce; F5 pre-existing clearing; F6-F12 new; held worker on
an always-alive turn (D6 parity); no partial persist (199b) and no incremental persist; worker killed on client
disconnect (pre-existing).

## Amendments after review r2 (third pass, operator-approved under D24)

1. (r2 F1, drain) After the turn's result is known and before `drain(loop)` (`canonical_answer.py:359-361`), the
   worker writes `{"type": "draining", "request_id", "seq", "kind": "final"|"error", "values": <the terminal's
   values without retire>}`. Go stops the silence clock there and starts `answer.drain_timeout` (default 120 s, a lab
   structure: the fork never waits for a turn's sibling tasks). The terminal after the drain is used when it arrives;
   on drain timeout Go kills the worker (retire), persists from the `draining` values and ends the stream normally
   (the answer was already streamed), as the fork does when its siblings outlive the response.
2. (r2 F2, bound 0 and contexts) `bound` with `idle_timeout` 0 sets the delegation to "no deadline" (`Extend(token,
   time.Time{})` = no expiry until `Release`); with a bound > 0 every frame extends to `now + bound + keepalive
   interval + margin` (r2 F8). Contexts: the turn, stream and pool contexts are cancel contexts; the 3600 s fallback
   for a turn without `bound` is a stoppable timer (`time.AfterFunc` → cancel) stopped when `bound` arrives.
3. (r2 F3, race) The delegation's deadline lives in the registry entry and is read and written only under `r.mu`
   (`lookup`, `Recheck`, the purge; `Gateway.bounded` reads it through a registry accessor); a `-race` pin runs
   Extend against concurrent reads.
4. (r2 F4, keepalive) The keepalive goroutine runs under the turn's cancel context (item 2), not a deadline context,
   so it lives as long as the turn; the `forkFailure` guard (`chat_fork_stream.go:179-188`) is reached only by the
   deadline cause, which item 2 no longer sets for bounded stream turns.
5. (r2 F5, environment) `isolate()` clears the worker's environment (`canonical_bootstrap.py:287`), so no
   `fork_sidecar.env` value reaches fork code in the answer worker (pre-existing). The copied bound helper reads the
   same (cleared) environment as the fork code it bounds, so the bound and the chat clients' `LLM_TIMEOUT_SECONDS`
   agree (both defaults). Row L5 is withdrawn; recorded in ANSWER.md as a pre-existing limit.
6. (r2 F6, F7) `Frames` lock: acquired non-blocking by the reporter (a failed acquire drops the report — a later one
   follows within the bound), blocking by `event`/`draining`/terminal writes; the lock covers the closed check, the
   throttle, the seq allocation, encode, write and the seq increment.
7. (r2 F9) `bound`/`alive` are written for stream requests only (the fork installs the reporter only in the stream
   path); non-stream turns carry neither.
8. (r2 F10) A single client send blocked longer than `answer.send_timeout` (default 60 s, nginx's `send_timeout`
   default in front of the fork) ends the turn as "client gone"; with a bound armed the silence bound also applies.
9. (r2 F11) Gateway reads keep a per-read budget fixed at their start (short reads); recorded.
10. (r2 F12) L9: bound 20 s, ticks at 15/30 s, activity at 25 s → not cut at 30 s; cut at 45 s+ only without
    activity after 25 s.

## Frozen: requirements for the implementation (after r3, `review_inv199a_design_r3.md`; advisor 2026-10-28)

No further design-text pass: the remaining items are mechanical and are gated by the diff review, briefed with
r1-r3 as its checklist. These requirements override the amendments where they differ.

1. **Amendment 8 is withdrawn** (no Go-side 60 s send timeout): `sendBounded` measures the wait to enqueue into a
   32-slot channel, not socket inactivity, so it would cut a slow but receiving client that nginx keeps (r3 F6), and
   keepalive writes bypass it (F5). Recorded: no nginx in front of the lab API; the fork's effective 60 s send bound
   is not reproduced. A blocked send keeps today's bound (the turn context).
2. **No zero-time sentinel** (r3 F1): the turn registers with the 3600 s fallback deadline; `bound` with
   `idle_timeout` 0 extends it to a far-future time (`now + 100 years`); a bound > 0 extends on every frame to `now +
   bound + keepalive interval + margin`. Every reader (purge `registry.go:163`, `lookup :270`, `Recheck :353`,
   `Gateway.bounded gateway.go:285`) keeps its semantics; the deadline is read/written under `r.mu`.
3. **Causes** (r3 F2): turn, stream and pool contexts are `context.WithCancelCause`; the pool answers `ErrDeadline`
   only when `context.Cause(ctx)` is `context.DeadlineExceeded` (or the fallback cause), else propagates the cause;
   `forkRelay` dispatches on `context.Cause(streamCtx)` with precedence client gone > gateway refused > silent >
   drain timeout > deadline. The fallback `time.AfterFunc` cancels the turn context with a `fallbackDeadline` cause;
   firing before `Stop()` is the deadline outcome.
4. **`draining` values** (r3 F3): the frame carries `kind` and the terminal's values as of that moment,
   `rerank_fallback` included (records a sibling adds during the drain are lost on a drain timeout — recorded);
   non-stream and setup-error turns send it too; on a drain timeout Go answers from it through the same success /
   error paths it uses for terminals. `draining` has a strict decoder and the result-frame size limit.
5. (r3 F4, F7) `closed` is set when `draining` is written (no `alive` after it); a non-retiring bare `boundary` also
   writes `draining`.
6. (r3 F8) An encode failure of `draining` downgrades exactly as a terminal's does today.
7. (r3 F9) `drain_timeout` starts at `draining` for stream and non-stream turns; the 3600 s fallback covers
   non-stream turns that never reach it.
8. The pool relay admits `bound`/`alive`/`draining` for the answer protocol only (not for the query, admit and
   validate pools).
9. Stub-model turns only; deploy sidecar + binary together, 0 RUNNING first.
