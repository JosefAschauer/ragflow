# Review: inv199_enumeration.md (r1)

Reviewer: codex gpt-6-astra (profile: default), findings checked against the code and extended in-model
(F3, F6-F11 are from the in-model pass; F1, F2, F4, F5 were found by both). Codex left the tree unchanged: no
tracked file changed and no new `.pyc` under vision_sidecar/. During the run the untracked files
`r35_3b/tocstamp_design.md` and `review_tocstamp_design_r1.md` disappeared and `review_fset4_enum_r1.md` appeared
(another session; Codex ran `-s read-only`).

## Impact checked

- `forkRelay` (codegraph callers): `forkTurn` (chat_fork.go:145) <- `ChatCompletions` (chat_session.go:1277). Reads
  the worker's frames, sends events (streamCtx), keepalives and terminal/coded frames (turnCtx), calls `forkPersist`.
- `Service.Deadline` (codegraph): only `TestServiceDeadlines`; **CodeGraph misses the production call**
  chat_fork.go:177 (`answer.Deadline(answer.Clock())`, method on a value), found by grep. Its value feeds
  `Delegation.Deadline` (:181) and `forkTurnState.deadline` (:226).
- `Service.StreamContext` (codegraph): only the test; production call chat_fork_stream.go:65 by grep. No other
  `.Deadline`/`.StreamContext` method values in internal/.
- `startForkKeepalive` (codegraph): `forkRelay` and two tests (chat_fork_stream_test.go:406, :461).
- `DecodeTerminal` (codegraph): `CheckTerminal` (installed as `worker.Config.CheckTerminal` by `forkanswer.NewPool`,
  contract.go:244-248) and `PoolAnswerer.Stream` (:270). `DecodeEvent` is the event decoder (:188).
- Frame dispatch below the decoders: `Pool.Stream` -> `run` (pool.go:302-341, ctx bounds the idle-worker wait) ->
  `process.stream` -> `process.relay` (process.go:342-387: request_id, seq 1..n across events and terminal, type
  switch `event|final|error|refused|boundary`, anything else `ErrProtocol`) and `process.watch` (:227-250, ctx end
  -> `ErrDeadline`, SIGKILL of the process group, process_linux.go:15-19).
- `Registry` deadline readers: `Register`/`build` (registry.go:163 purge 1 h after deadline, :175 refuses a past
  deadline), `lookup` (:270, every gateway read), `Recheck` (:353; caller only the query route, route.go:689; not the
  chat path), `Gateway.bounded` (gateway.go:284-286; callers `forward` :289, `serveExists` :670, `serveObject` :717).
- Other deadline/timeout consumers checked: `sendBounded` (chat_session.go:1188-1200, bound = streamCtx for events,
  turnCtx for terminals and keepalives), `forkFailure` (chat_fork_stream.go:179-189, turnCtx), `forkPersist`
  (:194-221) and the question write (chat_fork.go:212) use the request ctx, not the deadline; no session lock on the
  fork path; API server `WriteTimeout` 180 s cleared for stream and non-stream (handler/chat_session.go:260, :296);
  gateway HTTP server `ReadTimeout/WriteTimeout = query.timeout` (fork_retrieval.go:93; 600 s per read in the lab);
  egress forwarders: only a 10 s dial timeout (tools/golabegress/main.go:68).
- Interface implementers of `Answerer.Stream`: `PoolAnswerer` (contract.go:270) and test doubles
  (`scriptedAnswerer` handler/chat_fork_test.go, the service fake chat_fork_test.go:262).
- Worker: `handle` (canonical_answer.py:304-374: run_turn, drain, then the terminal), `Frames` (:719-765), `main`
  (:844-895, one loop for the worker's life).

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High | inv199_enumeration.md:61-62 (§4 "on expiry cancel the worker request"); chat_fork_stream.go:113-121; process.go:227-256 | The fork's cut cancels the producer task and its `finally` persists the partial answer (§1 says so); in Go, ending the request ctx SIGKILLs the worker group, no terminal (so no `persist`) arrives, and the deadline path writes nothing. A port that only "cancels and answers the comment" loses the partial assistant message the fork saves. | Enumerate the cut path's persistence: a worker-side cancel (new parent->worker frame, the worker cancels `run_turn` and writes its terminal with `persist`, bounded by a grace) or Go building the persist from relayed state; note no parent->worker channel exists mid-turn today (`main` reads stdin only between turns, canonical_answer.py:880-884, while `handle` blocks in `run_until_complete`), so a graceful cut first needs a stdin reader on the loop or a signal handler; a pin that a cut turn leaves the fork's stored history. Note also that the fork's 2 s incremental saves (chat_api.py:1822-1834) are skipped (ANSWER.md:155) but are not in ANSWER.md "Recorded deviations" (:178-186). | VERIFIED |
| 2 | High | inv199_enumeration.md:43-44, :57-58; process.go:342-387; contract.go:254-283 | The strict check that refuses an unknown frame is the pool's `process.relay` type switch (shared by every worker kind), before any forkanswer decoder; it also requires seq 1..n across all frames. The `Streamer`/`Answerer` callbacks carry only event bytes / `*Event`. §2 names only contract.go and §4 only "the Go decoder". | List together: the relay's admitted types and seq rule (does `alive` take a seq?), a second callback (or a typed frame) through `Pool.Stream`, `PoolAnswerer.Stream` and the `Answerer` interface with its test doubles, `DecodeAlive` strictness, MaxEventFrame. | VERIFIED |
| 3 | Medium | inv199_enumeration.md:55-57; canonical_answer.py:719-741, :329-366 | `Frames` is not thread-safe (`seq` incremented after an unlocked write) and run_turn's `emit` runs on the loop thread; the drain runs before the terminal (:359-365) and thread_pool_exec joins its thread, so no current reporter was found that fires after the terminal, but a reporter left installed in a copied context, or a `call_soon_threadsafe` callback queued late, would write a frame with the old request_id into the next request's stream (process.go:361 -> `ErrProtocol`, the next turn fails). | State the invariants: reporter marshals to the loop (`call_soon_threadsafe`, as the fork), writes through `Frames` only, and is closed (flag) before `frames.terminal`; pin a report from a thread and a report after the terminal (dropped). | VERIFIED (structure); late frame SUSPECTED |
| 4 | Medium | inv199_enumeration.md:62-64; gateway.go:284-289, :670, :717; registry.go:163, :175, :270 | §4 lists the registry's per-read checks but not `Gateway.bounded`, which captures `Deadline - now` when each Qdrant/document/object read starts, nor `Register`'s past-deadline refusal and 1 h purge. With renewal, a read begun before a renewal still ends at the old deadline. | Add these readers to the deadline inventory; the design picks renewal (each consumer re-reads) or one large outer cap. | VERIFIED |
| 5 | Medium | inv199_enumeration.md:63-65; pool.go:302-341; chat_fork_stream.go:58-70; chat_session.go:1185-1200; canonical_answer.py:359-361 | One deadline today bounds four phases the enumeration does not separate: the queue wait for a worker (the keepalive starts before `Stream`), the computation, the post-turn drain (no own bound), and a blocked client send (`sendBounded`'s bound). The fork has no queue and its producer is decoupled from the client. Remove the total cap without replacements and a queued turn waits behind an unbounded one, and a connected client that stops reading holds the worker lease indefinitely (worker blocks on its stdout pipe, so no activity reaches Go either). | Enumerate each phase's bound and its pin: where the silence clock starts (lease, not admission), the queue-wait cap, the drain, the send bound. | VERIFIED |
| 6 | Medium | inv199_enumeration.md:18-20 | The reporter list omits `@reports_liveness` on `LLMBundle.async_chat` (llm_service.py:619, fork and vendor), the unit that covers grounding, non-stream answers and verifier calls; and "each success" is wrong for chat_model.py:600-626/:2545-2555 (exception handlers: before/after the back-off and on giving up). | Correct the list; the throttling and thread pins should use the bundle call. | VERIFIED |
| 7 | Medium | inv199_enumeration.md:61; chat_fork_stream.go:113-121, :179-189 | Go's cut outcome is unspecified: expiry of a shared ctx surfaces as `FailDeadline` and `forkFailure` sends the lab's coded frame; the fork sends only `": stream closed after producer went silent\n\n"`, no end frame and no 500 payload (chat_api.py:204-218; the producer's queued frames are never relayed). | Distinguish the silence cut (e.g. `context.WithCancelCause`), define its frames (comment only), its log outcome and whether `Sent`/coded frames are suppressed; pin it. | VERIFIED |
| 8 | Low | inv199_enumeration.md:59-61; process.go:75; service_conf.go-lab.yaml:74; live `/proc/24/environ` of canonical_answer.py in ragflow-go-app-api-1 | The worker's environment is exactly `fork_sidecar.env` (lab `env: []`, observed empty), so it sees `LLM_TIMEOUT_SECONDS` unset -> 600; Go must read the three variables from `fork_sidecar.env`, not its own environment. `SSE_KEEPALIVE_INTERVAL_SECONDS` also enters the bound, while Go's keepalive is not configurable (`Service.KeepaliveInterval` exists, laberror.go:184-187, but nothing sets it; default :203). The fork parses `float()` in the bound but `int()` in the clients (chat_model.py:429). | Name the source (`fork_sidecar.env`) and the keepalive term; pin `SSE_IDLE_TIMEOUT_SECONDS=0` and a set `LLM_TIMEOUT_SECONDS`. | VERIFIED |
| 9 | Low | inv199_enumeration.md:15-16; vendor/rag/utils/vision_rag.py:503-520 | Go must reproduce `vision_grounding_request_timeout_seconds` on `dialog.LLMSetting` (bool -> default, numeric strings incl. whitespace/underscores via Python `float()`, nan/inf -> default, <=0 -> unbounded); Go's `strconv.ParseFloat` differs (underscores). The request cannot override it (`GENERATION_CONFIG_KEYS`, _generation_params.py). | One pin per input shape, or let the worker compute the bound and send it (single source). | VERIFIED |
| 10 | Low | inv199_enumeration.md:8-12; chat_api.py:204-231 | The fork checks silence only when a keepalive wait times out, so the cut lands at the first keepalive tick at or past the bound, and the clock starts when the relay starts (after setup). Pins written for "exactly at the bound" or a Go clock started at admission diverge. | Record the tick semantics and the clock start in §1. | VERIFIED |
| 11 | Low | inv199_enumeration.md:13, :29-30; docs | Citation drift: the bound spans :110-151 (the module default is :151); the lab answer section is service_conf.go-lab.yaml:112-115. Records the port must change: ANSWER.md:21 ("The worker never times itself") and the frame table, the r34 comment in test_canonical_answer.py `RouteCopyDriftTests` ("fixed turn budget"), C_answer_settings.md C7 / revendor_r34_enumeration.md:434 "recorded difference". | Fix the citations; list the records in §4. | VERIFIED |

## Verified clean

- Fork relay, two clocks, cancel-on-silence and `0` disables: chat_api.py:178-231 as stated. Bound formula,
  `SSE_IDLE_TIMEOUT_SECONDS` precedence and grounding-timeout-0 -> no bound: :110-151.
- Non-stream unbounded in the fork: Quart awaits the handler without a timeout and applies `RESPONSE_TIMEOUT` only
  to sending (`quart/asgi.py:107-118`); `sse_timeout.unbounded_event_streams` clears it for event streams.
  Outside the app, nginx `proxy_read_timeout 3600s` (docker/nginx/proxy.conf:7) drops a silent client connection.
  Production sets none of `LLM_TIMEOUT_SECONDS`, `QUART_*`, `SSE_*` (read-only printenv of ragflow_test).
- `common/liveness.py` vendored byte-identical; every fork reporter (chat_model.py:600-626, :2545-2555,
  search.py:2629, llm_service.py:619, :697, :757) present at the same lines in vision_sidecar/vendor at 979b44951.
- `thread_pool_exec` copies the context (vendor common/misc_utils.py:245-260) and joins its thread; raw
  `threading.Thread` bridges in llm_service.py (:575-614) do not copy it, so reports there are no-ops in the fork too.
- No reporter installed in the worker today: every `report_liveness()` is a no-op (canonical_answer.py has no
  `liveness_reporter`).
- Go turn deadline as stated in §2 (laberror.go:224-232, chat_fork.go:177-181, chat_fork_stream.go:58-70); it bounds
  stream and non-stream (both call `Answerer.Stream(streamCtx)`); keepalive clock = the fork's first clock.
- Persist and question writes use the request ctx; no session lock; egress forwarders and the API server impose no
  turn bound; gateway HTTP timeouts are per read.
- §3 evidence: step1_findings.md:126-134 and production_bug_register.md:1137 say what §3 cites.

## Tests touched

None (enumeration review; no tests run, no LLM call, no lab write).

## Verdict

Ready for design with fixes: correct §1's reporter list (F6), and add to §4 the cut-path persistence (F1), the
frame-dispatch layer (F2), the worker-side frame invariants (F3), the remaining deadline readers (F4), the phase
bounds (F5) and the cut outcome (F7).
