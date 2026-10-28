# 3b slice inv-199: per-unit silence bound for fork chat turns (enumeration, 2026-10-28)

Decided: port (handover r36 item 3). Enumeration only; reviewed before the design. Fork `/home/jo/rf/ragflow_p1` at
`5f8f78522` (read-only), main `979b44951`.

## 1. The fork (target)

- **Relay** `api/apps/restful_apis/chat_api.py:178-237` `_relay_sse_with_keepalive(queue, done, interval, producer,
  idle_timeout)`: two clocks. The keepalive (`: keepalive\n\n`) runs from the last frame **sent**; the silence bound
  runs from the producer's last **activity** (a payload or a liveness report). Past the bound: log warning, cancel the
  producer task (its `finally` still persists the partial answer), yield `": stream closed after producer went
  silent\n\n"` and end. `0` disables the bound.
- **Bound per dialog** (`:110-147`): `max(LLM_TIMEOUT_SECONDS (default 600), vision_grounding_request_timeout_seconds
  (llm_setting)) + _SSE_KEEPALIVE_INTERVAL_SECONDS (15)`; a grounder timeout of 0 (unbounded, `None`) → no bound;
  `SSE_IDLE_TIMEOUT_SECONDS` overrides (0 disables). `vision_grounding_request_timeout_seconds`:
  `vendor/rag/utils/vision_rag.py:503-…` (missing/boolean/non-numeric/non-finite → default, ≤0 → `None`).
- **Liveness** `common/liveness.py` (vendored at `vision_sidecar/vendor/common/liveness.py`): a ContextVar reporter;
  `report_liveness()` is a no-op without one. Reporters: `api/db/services/llm_service.py:697, :757` (stream chunks the
  relay does not see), `rag/llm/chat_model.py:600-626, :2545-2555` (each failed attempt and its back-off, each
  success), `rag/nlp/search.py:2629` (`@reports_liveness` on a retrieval unit). The route installs
  `liveness_reporter(_queue_liveness_reporter(out_queue))` around the producer (`chat_api.py:1824`); the reporter
  queues `_PRODUCER_ALIVE` at most once per second (`:153-175`), thread-safe (`call_soon_threadsafe`).
- **Scope:** stream mode only (`:1845-1859`). Non-stream (`:1861-1867`) runs `rag_agent` to its first answer with no
  silence bound and no total bound in the route.
- No total turn cap: a turn that keeps reporting runs as long as it works.

## 2. Go lab today

- **Turn budget** `fork_sidecar.answer.timeout`, default 900 s (`w2d_design.md` §6.3; lab conf
  `config_go/service_conf.go-lab.yaml:106-114` sets none, so 900 s). `forkanswer.Service.Deadline(now) = now + Timeout
  + Margin` (`internal/forkanswer/laberror.go:224-226`), computed once per turn at `internal/service/chat_fork.go:177`
  and used for: the delegation (`Delegation.Deadline`, `chat_fork.go:181`; the registry refuses reads after it,
  `internal/forkquery/registry.go:270, :353`), the turn context (`chat_fork_stream.go` `forkRelay`: `turnCtx` =
  deadline, `streamCtx` = deadline − margin, `laberror.go:230-232`), and the pool's request context (the pool kills
  the worker when `ctx` ends, `internal/forkquery/worker/pool.go` `Stream` :316-344, `ErrDeadline`).
- Applies to stream **and** non-stream turns (fork: stream only, idle only).
- **Keepalive** `startForkKeepalive` (`chat_fork_stream.go`, `forkKeepalive.signal()` on each relayed event): runs
  from the last frame sent, like the fork's first clock.
- **Worker** `vision_sidecar/canonical_answer.py:476-616` `run_turn`/`run_turn_sync`: drives the copied route lines
  (`async_chat`/`rag_agent`) and `emit`s each payload's `data` as an `event` frame (`ANSWER.md:74`). No
  `liveness_reporter` is installed, so every vendored `report_liveness()` is a no-op. `ANSWER.md:21`: "Budgets are
  the parent's … The worker never times itself."
- **Wire** `ANSWER.md:54-140`: worker→Go frames `event`, `final`, `error`, `refused`, `boundary`; no liveness frame.
  Go's decoder (`internal/forkanswer/contract.go`) is strict: an unknown frame type is a protocol failure.

## 3. Evidence for the port

- W2a paid steps 2-3 (`w2a/paid/step1_findings.md:126-134`): turns 309-724 s; turn 8 cut by the 900 s
  `turn_deadline` while four grounding calls each took 704-709 s (~6 tokens/s) and Stage 2 started at +771 s.
- RC-33 (`production_bug_register.md:1137-…`): grounding calls per TCM turn rose from 40-56 to 40-265 with
  invariant 201, so total turn time grows while each unit stays bounded.

## 4. What a port touches (for the design)

- Worker: install a reporter around `run_turn` that writes a new worker→Go frame (e.g. `{"type": "alive",
  "request_id", "seq"}`), throttled ≤ 1/s like the fork, safe from worker threads (`thread_pool_exec` copies the
  context; the frame writer must be serialised with `emit`). `ANSWER.md` frame table and the Go decoder change
  together (strict decoder; a version bump of `fork-answer.v1` or a new admitted type).
- Go relay: an idle timer reset by every `event` and `alive` frame, bound = the dialog's
  `max(LLM_TIMEOUT_SECONDS, grounding timeout) + keepalive` (Go must read the same `LLM_TIMEOUT_SECONDS` the worker's
  fork code reads, and the dialog's `llm_setting`); on expiry cancel the worker request and answer the fork's closing
  comment. Which clock still ends the turn absolutely: today one deadline serves the delegation, the stream context
  and the pool; a silence bound needs the delegation and the pool to outlive the 900 s (renewal, or a large outer
  cap), and the registry's per-read deadline check (`registry.go:270, :353`) has to follow.
- Non-stream turns: the fork has no bound; Go has 900 s. The design must choose (keep a cap, or the same idle bound).
- The keepalive clock is already the fork's.
- Pins: a stub turn whose units each stay under the bound but whose total exceeds 900 s completes; a silent unit past
  the bound is cut with the fork's comment; a dialog with grounding timeout 0 has no bound; `SSE_IDLE_TIMEOUT_SECONDS`
  override; throttling; liveness from a worker thread. All with the stub chat model (no paid call).
- Deploy: sidecar (`canonical_answer.py`, live mount; 0 RUNNING, and the answer pool respawns on api recreate) and the
  binary must change together (strict frame decoder).

## Amendments after review r1 (`review_inv199_enum_r1.md`, gpt-6-astra; F1, F2, F3, F6 re-checked by the main agent)

1. (F1, High) A cut loses the partial answer in Go: ending the request context SIGKILLs the worker's process group
   (`internal/forkquery/worker/process.go:227-256`); no terminal frame, the deadline path persists nothing
   (`chat_fork_stream.go:113-121`). The fork's producer `finally` persists the partial answer. The worker reads stdin
   only between turns (`canonical_answer.py:880-884`), so a persisting cut needs an in-turn cancel channel first
   (stdin reader or signal). The fork's 2 s incremental save is not in the lab and not in ANSWER.md's recorded
   deviations.
2. (F2, High) Unknown frame types are refused in the pool relay (`process.go:342-387`, seq 1..n over all frames),
   not only in `contract.go`; `Streamer`/`Answerer` callbacks carry events only. An `alive` frame touches the relay,
   `Pool.Stream`, `PoolAnswerer.Stream`, the `Answerer` interface and fakes, and needs a seq rule.
3. (F3) `Frames` (`canonical_answer.py:719-741`) is not thread-safe; the reporter must hand reports to the loop and
   be switched off before the terminal frame (a late report would carry the old request_id into the next stream;
   no current late path found).
4. (F4) More deadline readers: `Gateway.bounded` (`gateway.go:284`) fixes each read's budget at its start
   (`forward`, `serveExists`, `serveObject`); `Register` refuses a past deadline (`registry.go:175`) and purges 1 h
   after it (`:163`).
5. (F5) The one deadline bounds four phases: the worker queue wait, the computation, the post-turn drain and a
   blocked client send (`sendBounded`, `chat_session.go:1188`). Each needs a replacement bound.
6. (F6) Reporters: add `@reports_liveness` on `LLMBundle.async_chat` (`llm_service.py:619`, the grounding unit);
   `chat_model.py:600-626, :2545-2555` report in the exception/back-off handlers, not on success.
7. (F7) The cut's outcome must be defined: the fork sends only `": stream closed after producer went silent\n\n"`;
   Go today maps the deadline to `FailDeadline` and a coded frame (`forkFailure`, `:179-189`).
8. (F8) The worker's environment is exactly `fork_sidecar.env` (lab `env: []`, live worker environ empty → 600 s);
   Go reads `LLM_TIMEOUT_SECONDS`, `SSE_IDLE_TIMEOUT_SECONDS`, `SSE_KEEPALIVE_INTERVAL_SECONDS` from there.
9. (F9) The grounding timeout must parse as Python `float()` does, or the worker computes the bound and sends it.
10. (F10) The fork checks silence only on keepalive ticks, with the clock starting after setup; pins follow that.
11. (F11) Citations: bound `chat_api.py:110-151`; lab answer section `service_conf.go-lab.yaml:112-115`;
    `ANSWER.md:21` and the records change with the port.

Verified clean by the review: fork non-stream is unbounded (Quart awaits without a timeout; `RESPONSE_TIMEOUT`
covers sending only); production sets none of the timeout env vars; the vendored liveness module and reporters match
the fork; `thread_pool_exec` copies the context.
