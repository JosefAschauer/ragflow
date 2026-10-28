# Review: inv199a_design.md (r1)

Reviewer: codex gpt-6-astra (profile: default), exit 0. Every Codex finding was checked against the code and its
severity adjusted where the reach is unproven. F2, F5, F9, F10 and F12-F14 are from the in-model pass; F4, F6 and F7 merge both passes. Codex left
the tree unchanged: `git status` matched the start state and no new `.pyc` appeared under vision_sidecar/. The design
was read as committed in 7e1918e25, a commit another session made during the review; it is identical to the text
under review. The shared `/tmp/ragflow-go-review.patch` was overwritten by another session (it now holds
fset4_design.md), so it is not a record of this review.

## Impact checked

- `forkRelay` (CodeGraph callers/impact): one caller, `forkTurn` (chat_fork.go:145), which is called by
  `ChatCompletions`. It reads the Answerer's events and terminal, sends through `in.send` (= `sendBounded`), and calls
  `forkPersist`/`forkFailure`.
- `startForkKeepalive` (CodeGraph callers): `forkRelay` (chat_fork_stream.go:73) and the tests
  chat_fork_stream_test.go:406 and :461.
- `Pool.Stream` (pool.go:293; CodeGraph impact, then grep because `callers Stream` matches 148 definitions): production
  caller `PoolAnswerer.Stream` (contract.go:275); tests worker/stream_test.go:112 and :358. It calls
  `Pool.run` -> `process.stream`.
- `process.relay` (process.go:342): CodeGraph reports **0 callers**. That is a CodeGraph miss: `process.stream` calls it
  at process.go:313. `relay` calls `onEvent` synchronously, so a blocked client send stops the frame reads.
- `PoolAnswerer.Stream` / `Answerer` / `Streamer` (contract.go:254-287): CodeGraph misses the interface call. The
  `Answerer` implementations are `PoolAnswerer`, `fakeAnswerer` (service/chat_fork_test.go:152), and
  `scriptedAnswerer`/`stubAnswerer` (handler/chat_fork_test.go:94, :162, :173). The `Streamer` implementations are
  `worker.Pool` and `fakeStreamer` (forkanswer/contract_test.go:139). `worker.Pool` is shared with the query, admit
  and validate pools (fork_retrieval.go, fork_admission.go).
- `Service.Deadline` (laberror.go:224): CodeGraph finds only `TestServiceDeadlines`. Grep finds the production call
  chat_fork.go:177, which is written to `Delegation.Deadline` (:181) and `forkTurnState.deadline` (:230). The
  delegation's readers are `Registry.build` (registry.go:175, refuses a past deadline), the purge in `Register`
  (:163, 1 h `ledgerRetention` after the deadline), the reads at :270 and :353, and `Gateway.bounded` (gateway.go:284,
  used by `forward`, `serveExists` and `serveObject`).
- `StreamContext` (laberror.go:230): CodeGraph finds only its test. Grep finds chat_fork_stream.go:65. `streamCtx`
  bounds the pool request (queue wait, computation and drain, through the watchdog at process.go:227-256) and the event
  sends (:84). `turnCtx` (:63) bounds the terminal, coded and keepalive sends (:67, :73, :101/:183, :147, :162-169).
- `sendBounded` (chat_session.go:1188): a closure, not a symbol CodeGraph indexes. It is passed as
  `forkTurnInput.send` (chat_session.go:1277-1279) and reached by every fork-path send listed above.
- Shared contracts: the Python Shell has its own `Shell.Deadline` (route.go:116, used by handler.go:60 and
  route.go:104). It is independent and unaffected. `parseForkAnswer` (fork_sidecar_config.go:463-520) rejects unknown
  keys, `queue_timeout` included. `startForkAnswer` (fork_answer.go:47) never sets `KeepaliveInterval`.
- Worker: `main` creates one loop (canonical_answer.py:879) and reuses it for every turn. `handle` drives it with
  `run_until_complete` (:327) and then `drain` (:361, :823-834). The terminal is written at :365. `Frames`
  (:719-764) has no lock.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium (Codex: High) | inv199a_design.md:36-39; canonical_answer.py:327, :879 | Liveness frames are written only when the loop thread runs a callback. While that thread is inside synchronous fork code, reports from other threads queue up and nothing reaches Go. Go's timer keeps running and can cut a worker that did report. The fork's relay shares the blocked loop, so it cannot make that independent cut. The vendored sync `_exceptions` reports around `time.sleep(delay)` (chat_model.py, sync retry handler near :590-607); if that path runs on the loop thread, even its own reports are delayed. Codex's stdlib probe: 0 reports written during the block, 3 after it. | Write `alive` from the reporting thread under a `threading.Lock` that `Frames.event`/`terminal` also take, with a `closed` flag set under the lock before the terminal is written. Otherwise record the divergence in ANSWER.md and pin it. Add a shape: loop blocked in sync code while a thread reports. | Mechanism VERIFIED; a long sync on-loop unit in the answer path SUSPECTED |
| 2 | Medium | inv199a_design.md:36-39, :73; canonical_answer.py:371, :879-884; fork chat_api.py:1824 | The design installs the reporter "around the turn", but L8 makes an `alive` before `bound` a protocol failure. The fork installs the reporter only in the producer, after setup. A setup step that reaches a reporter (none today; a re-vendor could add one) would kill the worker. The drop flag must also be per turn and tested at write time: the loop is reused across turns, and sibling threads outlive a turn (comment at :371). A module-level flag that the next turn resets, or a test made only when the callback is scheduled, lets a stale turn-N report write turn N's request_id and seq into turn N+1's stream. | Install the reporter when the `bound` frame is written (generate phase, as the fork). Bind the flag to that turn's `Frames` and check it at write time. Add shapes: report during setup gives no frame; a stale report from turn N gives no frame in turn N+1. | VERIFIED |
| 3 | Medium (Codex: High) | inv199a_design.md:55-56; fork docker/nginx/proxy.conf:7 | `proxy_read_timeout 3600s` bounds the gap between two reads, not the whole response. Fork streams send a keepalive every 15 s, so a working stream turn has no total cap (enumeration §1: "No total turn cap"). The 3600 s cap is therefore a lab-only cut of working stream turns longer than 1 h, with no persist until 199b. For non-stream turns no byte flows until the end, so there the read timeout is a total, and 3600 s does match the fork. | Restate it as "stream: lab outer cap, recorded deviation; non-stream: equal to the fork's nginx read timeout". Add it to ANSWER.md's deviations and to the ledger. | VERIFIED |
| 4 | Medium | inv199a_design.md:57; pool.go:316-346; fork_sidecar_config.go:463-520 | `Pool.run` waits for a worker under the single request `ctx`. There is no separate queue deadline, `worker.Pool` is shared with three other pools, and the strict parser refuses `queue_timeout`. Passing a 900 s context to `Pool.Stream` would bring back the 900 s computation cap. | Specify `worker.Config.QueueTimeout` (0 = ctx only, so the other pools are unchanged), a lease-wait-only timer in `run`, its error (`ErrDeadline` -> `FailDeadline`, or a named one), the parse key with its default and range (≤ timeout?), and the w2d_design §6.3 text. Add a shape: a worker acquired before `queue_timeout`, then computation past it, completes. | VERIFIED |
| 5 | Medium | inv199a_design.md:50-54; chat_fork_stream.go:103-123, :179-188; process.go:322-336 | The cut's control flow is unspecified against the existing order. Today `err != nil && streamCtx.Err() != nil` gives `FailDeadline` plus a coded frame through `forkFailure`. The cut has to check `context.Cause(streamCtx) == errForkSilent` before that branch, and must return so that `ChatCompletions.fail` does not send again (`Sent`, or nil/nil). The precedence of client disconnect (:103) and gateway refusal (:110) over a cut is not stated. If the terminal frame wins the race with the cut (`settle` before the watchdog), `err` is nil and the final path persists and sends `data: true`; the closing comment must then not also be sent. | Write the precedence (disconnect > refusal > silent > deadline > pool error) and the race rule into the design. Add shapes: cut racing a terminal (the `afterAnswer` hook), a cut with a recorded refusal, and a cut after a client disconnect. | VERIFIED |
| 6 | Medium | inv199a_design.md:57-59; chat_fork_stream.go:63-67, :101, :147, :162-169, :183 | The blocked-send bound is not specified. Event sends are bounded only indirectly: `relay` blocks in `onEvent`, no frames are read, the clock is not reset, the cut cancels `streamCtx`, and the send returns false. That works only if the silence watchdog is a goroutine independent of the relay and the clock is reset when a frame is **read** (before the send). The closing comment, the coded frames and the end frame go through `turnCtx`, which now lasts 3600 s plus margin, so a non-reading client holds the request goroutine and the delegation for up to an hour. With `idle_timeout` 0, event sends also fall back to the outer cap. | State the mechanism (independent watchdog; atomic last-activity set when a frame is read). Bound every post-stream send (comment, coded, end frame) by a short send budget such as the write margin. Keep the outer-cap fallback for bound 0. | VERIFIED |
| 7 | Medium | inv199a_design.md:59; canonical_answer.py:359-365, :823-834; ANSWER.md:140 | "The post-turn drain keeps its current bound" has no referent. The drain has no bound of its own: ANSWER.md assigns it to the parent request deadline, which becomes 3600 s. Go cannot tell the drain from generation, so the silence clock covers the drain. The fork does not drain: its relay ends at `_STREAM_DONE`. A drain that waits on a sibling task longer than the bound gets cut after the whole answer was streamed, with no `final` and no persist. | State that the drain is under the silence bound and the outer cap. Record the difference from the fork, or have the worker leave the drain out of the silence clock (for example a frame marking the end of the turn). Add a drain shape. | Code VERIFIED; a drain that long SUSPECTED |
| 8 | Medium | inv199a_design.md:64-80 | Some mutants survive their pins as specified (Codex). L1: events reset the clock too, so "no reset on alive" passes unless L1 has an event-free stretch longer than the bound kept alive only by `alive`. L9: "a unit ending between ticks" passes the tick-free mutant unless the activity comes after the nominal bound and before the next tick. L10: the silence cut alone also ends the send, so "send unbounded" passes. L6: 50 reports "in 1 s" can straddle two throttle windows and give 2 frames, so it needs an injected monotonic clock. | Tighten L1, L6, L9 and L10. Add the cells from F1, F2, F4, F5, F7, F10 and F11. | VERIFIED |
| 9 | Medium | inv199a_design.md:53-54; decisions.md:32 (D6) | Non-stream `FailSilent` is a new safeguard that production lacks: the fork's non-stream turn has no bound and no reporter (the reporter lives only in `_generate_and_persist`). D6 says "do not add safeguards production doesn't have". With F3, the 3600 s outer cap is already the fork's effective non-stream bound. | Drop the non-stream silence cut (non-stream runs under the outer cap only; the worker need not report there), or cite an operator decision that overrides D6 for it. | VERIFIED |
| 10 | Low | inv199a_design.md:31-35; fork chat_api.py:140-151, :206; canonical_query.py:113-125 | The `idle_timeout` value domain is unspecified. The fork uses `float()` with no range check, so negative, NaN and inf all mean "never cut" (`0 < idle_timeout <= silent_for`). An unparsable `SSE_IDLE_TIMEOUT_SECONDS` raises at the fork's module import (`_SSE_IDLE_TIMEOUT_SECONDS = _sse_idle_timeout_for(None)`), so the fork API does not start. `encode_frame` uses `allow_nan=False`, so a NaN or inf bound becomes `output_nonfinite`. | The worker normalises ≤ 0 and non-finite values to 0. An unparsable value fails at start-up, as the fork's import does. Go rejects a negative or non-number value and caps it at `time.Duration`'s range. Add these cells to L5. | VERIFIED |
| 11 | Low (Codex: Medium) | inv199a_design.md:31-35, :49-50; fork_answer.go:47; laberror.go:202-210 | The worker's bound includes the environment's `SSE_KEEPALIVE_INTERVAL_SECONDS`, but Go ticks at a fixed 15 s (`KeepaliveInterval` is never configured). If the environment sets the interval, the bound and the check cadence disagree; the keepalive cadence itself already differs today. The lab and production set none. | Carry `interval` in the `bound` frame and tick on it, or record the gap. | VERIFIED |
| 12 | Low | inv199a_design.md:45-47, :77; contract.go:22 | The design does not decide whether the protocol stays `fork-answer.v1`. L12 (old worker, no `bound`) is possible only without a bump. With an old binary and a new worker, every turn would fail as a protocol violation and the worker would be killed; with a bump, the `ready` check refuses that pairing at start-up. | Decide: bump to v2 (and drop L12) or keep v1 and state the mixed-version failure mode. | VERIFIED |
| 13 | Low | inv199a_design.md:33-35; canonical_answer.py:538-544; test_canonical_answer.py:1655-1659 | The design does not name where `bound` is written. The only place that has `dia` after `merge_generation_config` is inside `run_turn`, so the copy gains a line the fork does not have. `RouteCopyDriftTests` pins the **fork's** source digests, not the copy, so it does not record that. Its comment at :1657-1658 ("Go owns the relay … fixed turn budget") becomes false. | Name the insertion point (after the setup `try`, so that an exception gives the same setup body as `server_error_response`). Add the two new copies to `REVIEWED`, rewrite the comment, and record the copy's lab line in ANSWER.md. | VERIFIED |
| 14 | Low | inv199_enumeration.md:30, :111 (cited by the design's hard facts) | `config_go/service_conf.go-lab.yaml:106-114` does not exist in the tree. The tracked `docker/config_go/service_conf.go-lab.yaml.tmpl` has no `answer:` block. | Cite the rendered lab config the answer pool actually reads. | VERIFIED (tree); its location SUSPECTED |

## Verified clean

- The fork facts in the design (relay clocks, comment text, stream only, bound formula, reporter throttle) match
  chat_api.py:100-237 and :1790-1867 at 5f8f78522. Codex confirmed that the fork's current checkout (6d9a2cb72) has no
  diff in those files.
- `bound` can be computed where the design says. `merge_generation_config` writes the merged `llm_setting` onto `dia`
  (_generation_params.py:42-47) before both stream branches and the non-stream `rag_agent`. This is the same point
  where the fork evaluates `_sse_idle_timeout_for(dia.llm_setting)` (chat_api.py:1855). The setup exits (SetupAnswer,
  setup TurnError, pre-await BoundaryError) end quickly without a `bound`, which item 8 covers.
- Seq: `bound` and `alive` consuming seq fits relay's 1..n rule (process.go:357-363), as long as `DecodeEvent`'s exact
  keys (contract.go:192) stay events-only and the new frames get their own strict decoders.
- Outer cap side effects: a delegation lives about 3600 s plus margin and is purged 1 h later, on a later `Register`.
  Memory stays bounded. The gateway's HTTP server keeps `ReadTimeout`/`WriteTimeout = query.Timeout` per request
  (fork_retrieval.go:93). The worker's model calls go direct to the endpoints, with no Go forwarder deadline.
- The API server's `WriteTimeout` (180 s, server.go:427) is cleared for fork stream and non-stream requests
  (handler/chat_session.go:260, :296), so it does not cut long turns.
- CANONICAL.md (ingestion budgets) is not affected.

## Tests touched (by the design)

- Go: laberror_test.go:60-72 and chat_fork_test.go:878 pin 900 s; the fakes fakeAnswerer (chat_fork_test.go:152),
  handler/chat_fork_test.go:94/:162/:173 and fakeStreamer (contract_test.go:139) need the new signature;
  worker/stream_test.go:112 and :358 plus its stub worker need `bound`/`alive`; chat_fork_stream_test.go:406 and :461
  cover the keepalive; the config parse tests need `queue_timeout`.
- Python: test_canonical_answer.py RouteCopyDriftTests (+2 digests, comment :1657-1658), the frame tests for `bound`
  and `alive`, and the reporter thread tests.
- Contracts: ANSWER.md:21 ("the worker never times itself"), the frame tables :72-87, the drain :140, and the recorded
  deviations (stream outer cap, drain under the silence bound, no partial persist, no 2 s persist); w2d_design §6.3;
  the defaults comment in fork_sidecar_config.go:200-207; the ledger; C_answer_settings.md C7.

## Verdict

SHIP WITH FIXES, at design level: amend the design before writing an implementer brief (Codex: DO NOT SHIP).
F1-F9 change the design itself: the delivery mechanism, the install point and flag, the cap's justification, the
queue bound, the cut's precedence, send bounds, the drain and the pins. F9 also needs an operator decision under D6.
F10-F14 are precision fixes for the same round.
