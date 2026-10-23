# W2b design: answer-mode frames and transport, `ANSWER.md`, RC-21 lab fix, pins (2026-10-22)

Inputs: `w0_design_v3.md` §2-§3, §5.3, §7, §9 (v3.3 with §15 write-backs), `plan_v2.md` W2b, `decisions.md`
D6-D19, `handover_s2d_w2b.md`. Route: design → codex-code-reviewer (TIER complex: wire contract) → implement in
`/home/jo/rf/ragflow_go-w2b` → implementation review (cap 2 rounds), as the W2a slices ran.

## 0. Hard facts (verified 2026-10-22 in this session)

- `vision_sidecar/canonical_answer.py` (542 lines, commits `1ff82cbb3`, `241b143f5`) already holds W0 §2.3 steps
  1-9 (`load_answer_modules`), `AnswerWorker` (start fields `gateway_url`, `allow`, `settings`, `database`), the
  turn binding `bound`, the §3.3 route copy `run_turn` (raises `TurnError(phase, error, persist)`), `persist_of`,
  and `RerankFallbackRecorder` (answer mode only). It has **no** `main`, no frame reader, no `answer` frame
  validator, no event/final/error emission and no `server_error_response` copy.
- Its only caller is the W2a harness: `harness/w2a_step0.py:922-950` builds `ca.AnswerWorker(config["start"],
  rewrite=…, sql_observer=…)` and awaits `ca.run_turn(worker.modules, spec["turn"], events.append)` in-process
  (CodeGraph: `run_turn` ← `run_turn_sync` only; `AnswerWorker` no indexed callers; grep finds the harness). No Go
  code, compose file or `build.sh` entry starts answer mode yet.
- Query mode (`canonical_query.py:703-756`): fds 1/2 → `/dev/null` after dup, `arm_input_deadline`, `read_start`,
  `isolate("query")`, `allow_endpoint` per entry, `ready`, stdin loop; `fatal` + exit 1 on any start-up or protocol
  failure; stderr line prefix `canonical-query:`. Frame codec: `read_frame(fd, limit=MAX_FRAME)` (16 MiB),
  `encode_frame` refuses non-finite / lone surrogate / non-JSON types / over `MAX_OUTPUT` (64 MiB,
  `canonical.py:23`) as `BoundaryError` codes.
- `canonical_bootstrap.py`: `isolate("answer")` exists (`ANSWER_MODE`, `ANSWER_READS` = the DB password secret
  plus the symbol-map reads), `allow_database(host, port)` exists (`:115`).
- Exceptions: `BoundaryError(Exception)`, `SideEffectDenied(BaseException)` (`canonical.py:31-36`); the gateway's
  refusal is `GatewayRefused(BaseException)`.
- Fork route, vendored `api/apps/restful_apis/chat_api.py`:
  - stream generate error (`:1781-1789`): `{"code": 500, "message": str(ex), "data": {"answer": "**ERROR**: " +
    str(ex), "reference": []}}`, then in `finally` the persist and the end frame `{"code": 0, "message": "",
    "data": true}`;
  - non-stream success (`:1810-1813`): `get_json_result(data=_sanitize_json_floats(answer))` =
    `{"code": 0, "message": "success", "data": …}` (message `"success"`, not `""`);
  - every other exception of the outer `try` (`:1816-1817`) → `server_error_response(ex)`.
- `server_error_response` (vendored `api/utils/api_utils.py:138-156`): `getattr(e, "code", None) == 401` or
  `"unauthorized"` / `"401"` in `repr(e).lower()` → `{"code": 401, "message": "Unauthorized", "data": null}`,
  status 401 (a failure inside the check is logged and skipped); `"index_not_found_exception"` in `repr(e)` →
  `{"code": 100, "message": "No chunk found, please upload file and parse it.", "data": null}`; `"not_found"` in
  `str(e)` → `get_error_data_result` = `{"code": 102, "message": "No chunk found! Check the chunk status please!"}`
  (no `data` key); else `{"code": 100, "message": repr(e), "data": null}`. `_safe_jsonify` is plain `jsonify`
  (`:57-60`), so every branch but 401 is HTTP 200. `RetCode`: `EXCEPTION_ERROR` 100, `DATA_ERROR` 102,
  `UNAUTHORIZED` 401 (`common/constants.py:48-57`).
- `RouteCopyDriftTests` (`test_canonical_answer.py:737-`) digests the **vendored** functions, not `run_turn`; an
  edit to `run_turn` does not move a digest, a new copied function adds one.
- Go decodes query `result` frames with `DisallowUnknownFields` (`internal/forkquery/route/frame.go:55-66`;
  `WorkerResult` :159-167); the pool's `CheckAnswer` uses the same decoder, and a rejected frame ends the worker.
  **A new key in a query result frame therefore needs the Go decoder in the same change.**
- `vision_sidecar/` is bind-mounted live into the lab api and ingestor; a merge into the main checkout needs no
  ingestion task RUNNING. Lab-runtime suite and host commands: `vision_sidecar/README.md` "Lab-runtime test suite".
- RC-24/25/26 are `lab_change` entries in `vision_sidecar/manifest.json` over vendored files; W2b changes no
  vendored file.

## 1. Impact checked

| Symbol | Change | Reach |
|---|---|---|
| `canonical_answer.run_turn` | signature unchanged; gains nothing but the shared recorder name | `run_turn_sync`, `harness/w2a_step0.py:950` |
| `canonical_answer.AnswerWorker` | unchanged constructor; new method `handle(frame, loop, out_fd)` | `harness/w2a_step0.py:927` |
| `canonical_answer.run_turn` (dialog-missing branch) | raises `SetupAnswer(body)` instead of `LookupError` | `RunTurnTests.dialog_missing` cell; harness step 0 (TCM dialog exists) |
| `RerankFallbackRecorder` | unchanged in W2b (answer mode only); moves to `canonical_query.py` in R1 | `load_answer_modules`, `test_canonical_answer.py:316/326/334`, probes `:511`, `:612` |
| R1 only: `canonical_query.Worker` (`__init__` via `load_query_modules`, `handle`) | recorder install, per-request reset, `rerank_fallback` on every `result` | `canonical_query.main`; Go `route.Shell.Serve`; exact frame asserts `test_canonical_query.py:952/980/1142` |
| R1 only: Go `route.WorkerResult`, `decodeResult` | new field | `CheckResult` (← `cmd/fork_retrieval.go:47`), `PoolWorker.Retrieve`, `Shell.Serve` (← `ServeHTTP`, golden runners with a fake worker) |

`internal/forkquery` is a fork seam package that upstream rc2 does not touch (D14 survey); R1 still lands after
the merge (D14 as written).

## 2. Scope

In W2b (sidecar only, D14 as written):
1. Answer-mode transport: `main()` and `AnswerWorker.handle`.
2. The `answer` frame validator and the terminal frames, incl. the reviewed copy of `server_error_response`.
3. RC-21 answer half on the worker side: `rerank_fallback` on `final` / `error` (no Go decoder reads answer
   frames yet, so nothing breaks).
4. `vision_sidecar/ANSWER.md`.
5. Pins: the worker-owned rows of W0 §9 (§6 below).

**RC-21 query half moves to "R1", the first slice after the D14 merge, before W2c** (review r1 #3, split taken
to keep D14 unamended): the query worker's `rerank_fallback` on every `result` frame, `QUERY.md`, Go's
`WorkerResult` field + WARNING + `/retrieval` envelope marker, one commit, because Go decodes query result frames
strictly (§0). Rollout for R1 (review r1 #2): build and restart the api from the R1 worktree first (its decoder
accepts the key present or absent), then merge into the bind-mounted checkout, then restart the api again so its
query workers load the merged sidecar (§12 item 1; rollback in the reverse order). §5 specifies R1 so it is
reviewed once here.

Not in W2b (W2c/W2d, after the D14 merge): the Go answer pool and stream reader (§4.4), the handler branch,
refusals S11-S17/S27-S29, persistence and reload (§5.3-§5.4), the answer half of RC-21 in Go (WARNING + chat
marker), gateway shapes S26/S27, `cmd/fork_answer.go`, L30/L35 text. The register's RC-21 entry says which half
landed when.

## 3. Process

- Start: `/lab-python/bin/python -B /sidecar/canonical_answer.py`, cwd `/sidecar`, clean environment, the query
  mode's mounts plus `/run/secrets/answer-db-password` and the symbol maps (D13).
- `main()` mirrors `canonical_query.main`: dup fds 1/2, send both to `/dev/null`; `arm_input_deadline`; read the
  start frame; `read_answer_start` (§4.1); `isolate("answer")`; `allow_endpoint` per `allow` entry and
  `allow_database(database.host, database.port)`; `AnswerWorker(start)`; `ready`; then one `answer` frame at a
  time until EOF (exit 0).
- stderr: `canonical-answer: ready import_seconds=… rss_mib=… max_rss_mib=…` and, on exit 1,
  `canonical-answer: <code>`. The prefix is the module name, as query mode's is; Go's W2d pool matches it per mode.
- The worker never times itself; the parent owns the start-up budget, request deadline, RSS cap and kills.

## 4. Frames `fork-answer.v1`

Framing and JSON rules as QUERY.md (4-byte length, one object, duplicate keys / NaN / depth > 64 refused).
Limits: inbound frames 16 MiB (`read_frame` default); `event` frames 16 MiB; terminal frames 64 MiB
(`MAX_OUTPUT`).

### 4.1 start / ready

`start` = query's start fields plus `database`: `{"type": "start", "gateway_url", "allow", "settings",
"database": {"host", "port", "name", "user", "max_connections"}}`, exact key set. `read_answer_start` checks
`type` and the exact key set and returns the four raw keys, which `main` passes to `AnswerWorker` unchanged
(`AnswerWorker` runs `cq.read_start` and `read_database` itself; review r1 #10). `main` takes the database
endpoint for `allow_database` from `read_database`'s result. `ready` = `{"type": "ready", "protocol":
"fork-answer.v1", "import_seconds", "rss_bytes", "max_rss_bytes", "provenance": {fork_commit, manifest_sha256,
symbol_maps}, "masked": {table: [columns]}, "executed": [...]}`. `masked` is the narrowing's result (W0 §2.3
step 4 "the worker logs the masked set"); with fds on `/dev/null`, `ready` is where Go can log it.

### 4.2 answer (parent → worker)

```json
{"type": "answer", "request_id": "a-1", "token": "<gateway token>", "chat_id": "…", "session_id": "…",
 "message_id": "…", "tenant_ids": ["…"], "kbs": [<QUERY.md kb rows>],
 "conversation": {"id", "dialog_id", "name", "user_id", "message": [...], "reference": [...]},
 "request": {<the client's body>}}
```

- Exact key set. `type` ≠ `answer` or an invalid `request_id` is a protocol error (`fatal`, exit 1), as query.
  Everything else is validated per request and answered `boundary` (the worker stays): `token` (`cq.TOKEN`),
  `tenant_ids` / `kbs` (`bound`), `chat_id` / `session_id` / `message_id` (`identifier`), `conversation`
  (`shadow_conversation`, and `id` = `session_id`, `dialog_id` = `chat_id`), `request` an object.
- **Change against W0 §3.2 (write-back):** no `documents` key. The document restriction is enforced by the
  gateway delegation Go registers; the fork's own `doc_ids` travel inside `request`. Trade-off (review r1 #14):
  query mode checks `params.doc_ids == documents` up front and answers `boundary`; answer mode cannot (the fork
  derives `doc_ids` from the request and message inside `async_chat`), so a Go/fork scope mismatch surfaces as
  `refused` mid-turn, possibly after events went out. Go discards such a turn (W2d). Recorded in ANSWER.md.
- `request` is the client's body as JSON. Python's decoder keeps integers exact and parses floats as the fork's
  `request.json` does, so the worker sees the values the fork route would (S14). Go forwards the raw bytes
  (W2d, §4.1 of W0).

### 4.3 event (worker → parent, 0..n per answer)

`{"type": "event", "request_id", "seq", "data": <the route's payload data, after _sanitize_json_floats>}`.
`seq` starts at 1 per request and goes up by 1 across events and the terminal frame. A seq is consumed only by a
frame that was encoded and written: a frame that fails to encode is replaced by a frame with the same seq (review
r1 #9). Each event is encoded and written as soon as the route yields it. An event that does not encode or
exceeds 16 MiB raises `SideEffectDenied(<encode code>)` inside `emit`, a `BaseException`, so neither the fork's
`except Exception` sites nor `run_turn`'s handlers turn it into an answer; the turn ends with a `boundary` frame.
A failed `os.write` on the frame stream (parent gone), in `emit` or for the terminal frame, possibly after a
partial frame, is not a turn outcome: the worker writes `canonical-answer: frame_write` to stderr and calls
`os._exit(1)`, with no `fatal` frame (the stream may be truncated; review r1 #11b, r2 #9).

### 4.4 Terminal frames (exactly one per answer)

| outcome | frame |
|---|---|
| success | `{"type": "final", "request_id", "seq", "data": <non-stream: the answer; stream: null>, "persist": {"message", "reference"} \| null, "rerank_fallback": [...]}` |
| `TurnError` | `{"type": "error", "request_id", "seq", "phase": "setup" \| "generate", "data", "http_status", "persist", "rerank_fallback": [...]}` (§4.5) |
| `GatewayRefused` escaped | `{"type": "refused", "request_id", "seq"}` |
| request validation, an adapter or boundary denial (`SideEffectDenied`, incl. `schema_divergent:<t>.<c>` and `model_endpoint`), a `BoundaryError` raised by `run_turn` before its `try` (`pass_all_history`, `no_store_history`, `chat_model_override`, `conversation`, `request`), an event or terminal that does not encode | `{"type": "boundary", "request_id", "seq", "code": "<code>"}` (`cq.boundary_code`; `schema_divergent:<t>.<c>` becomes code `schema_divergent` with `detail`, below) |

- A per-request validation that raises an unexpected `Exception` answers `boundary` `request_invalid`, as query
  mode (review r1 #11a).
- `boundary` carries `"detail"` only for `schema_divergent` (the `<table>.<column>` part, validated
  `[a-z_]+\.[a-z_]+`), so Go can name the column; other codes have no detail. A new `answer_boundary(error)`
  returns `(code, detail)`: `schema_divergent:<t>.<c>` → (`schema_divergent`, `<t>.<c>`), anything else →
  (`cq.boundary_code(error)`, none) (review r1 #12).
- **Drain and retirement (review r1 #1, r2 #1-#5).** The fork's turn can leave work on the worker's loop and
  threads: a `BaseException` leaves the suspended `async_chat` generator and its `asyncio.gather` siblings
  (grounding batches, `dialog_service.py:2746`) pending; an ordinary exception does not cancel `gather`
  siblings; the non-stream `break` out of `rag_agent` (and any early exit from an async generator) queues an
  `aclose` task (r2 #1, probed on the lab's CPython 3.13.11); `thread_pool_exec` threads cannot be cancelled.
  `handle` therefore ends every turn in one of two ways, decided **before** the terminal frame is written:
  - **Retire**: the turn ended in `refused`, in `error` phase "generate", or in a `boundary` raised from inside
    the route after its first await (any `SideEffectDenied`, incl. a failed event encode). The terminal frame
    carries `"retire": true`; the worker writes it, writes `canonical-answer: retired <code>` to stderr and calls
    `os._exit(0)` (no interpreter shutdown: `concurrent.futures` would join a sibling still inside a gateway call,
    r2 #2). No drain.
  - **Drain**: `final`, `error` phase "setup" (incl. `SetupAnswer`), and boundaries raised before the route's
    first await (request validation, `run_turn`'s own `pass_all_history` / `no_store_history` /
    `chat_model_override` / `conversation` / `request`; r2 #5). Still bound, `handle` awaits every task of the
    loop other than the finished turn with `gather(..., return_exceptions=True)`, repeating until none remain.
    A loop task factory (`TurnTasks`) records every task the turn creates. The turn retires as above (the
    terminal frame was not yet written, so it carries `"retire": true`) when (a) any recorded task other than the
    turn ended in a `BaseException` that is not an `Exception` (`SideEffectDenied`, `GatewayRefused`, …: a
    boundary crossed), whenever it ended (implementation review r1 #1), or (b) any drained task ended in an
    exception other than `CancelledError`. Drained tasks are those still pending when the turn returned plus every
    task created from then on (the finalizer's `aclose` tasks, tasks spawned while draining). An ordinary
    exception of a child that ended before the turn returned is the route's to await and handle (a gathered
    grounding batch inside `try/except Exception`, `dialog_service.py:2746/:2780`) and does not retire (impl r2
    #1). Accepted trade-off: a fire-and-forget child whose ordinary exception ends during the turn is not judged
    either. The drain starts with `gc.collect()` so cyclic async generators close inside this turn's binding.
    Otherwise the terminal frame carries
    `"retire": false` and the worker reads the next frame. `loop.shutdown_asyncgens()` is not used (it marks the
    loop closed for async generators). The drain has no bound of its own: an unwind through `thread_pool_exec`
    blocks in `ThreadPoolExecutor.__exit__`; the parent's request deadline and kill bound it.
  - `retire` is on every terminal frame, so the pool never sends to a retiring worker (r2 #3); exit 0 only
    confirms. Go's pool replaces it as it replaces a worker at EOF (W2d).
- Nothing is persisted on `refused` / `boundary` (W0 §3.4 last bullet). Events already sent stay sent; Go
  discards the turn (W2d).
- A terminal frame that fails `encode_frame` (e.g. `persist` over 64 MiB) is replaced by `boundary` with the
  encode code. Never a `fatal`: request content ends the worker only through retirement.
- `rerank_fallback`: the recorder's records for this request only (reset at the start, taken at the end, also on
  `error`).

### 4.5 error frame bodies (reviewed copy, W0 §3.4)

- `phase` "setup" (both modes) and `phase` "generate" in non-stream mode: `data` = `error_body(e)`, the reviewed
  copy of `server_error_response`'s branch choice (§0 above, incl. the logged-and-skipped failure of the 401
  check), `http_status` 401 for the 401 branch, else 200. `persist` null.
- `phase` "generate", stream mode: `data` = `{"code": 500, "message": str(e), "data": {"answer": "**ERROR**: " +
  str(e), "reference": []}}`, `http_status` null, `persist` = `TurnError.persist` (the shadow state the fork's
  `finally` saves; null before any assistant message: the recorded §5.3 deviation).
- Dialog missing (review r1 #5): the fork does not raise, it answers `get_data_error_result(message="Chat not
  found!")` = `{"code": 102, "message": "Chat not found!"}`, HTTP 200 (`chat_api.py:1632-1633`,
  `api_utils.py:123-135`). `run_turn` raises a new `SetupAnswer(Exception)` carrying the body, outside the setup `try` (r2 #6), instead of `LookupError`; `handle`
  answers `error` phase "setup" with that body, `http_status` 200, `persist` null. The empty-`llm_id`
  `LookupError` stays an exception (the fork raises it, `:1683`).
- `str(e)` / `repr(e)` that raise are replaced by `"<unrepresentable>"` (as `cq.error_frame`); the fork would
  fail inside its own handler there, which has no defined body.
- `RouteCopyDriftTests.REVIEWED` gains the digests of vendored `api_utils.server_error_response`,
  `get_json_result` and `get_error_data_result`. The copy is cited in its docstring.

### 4.6 What Go does with them (recorded for W2d; not implemented here)

Non-stream success: Go answers `{"code": 0, "message": "success", "data": final.data}` (the route's
`get_json_result`, message `"success"`; W0 §5.1 said only "the route's JSON envelope"). The rest is W0 §5.1/§5.3.

## 5. RC-21 (W0 §7)

W2b: answer mode only (recorder already installed by loader step 9; `final` / `error` carry the records,
A14). R1 (after the D14 merge, §2) is specified here:

- `RerankFallbackRecorder` and its two templates move to `canonical_query.py` unchanged. `canonical_query.Worker`
  installs one on the root logger at construction (after the modules load) and `answer` mode keeps its own install
  in `load_answer_modules` step 9 (one recorder per process either way; each mode builds one worker).
- Query `Worker.handle`: `reset()` before the request, `take()` into every `result` frame (`ok` true or false,
  refused and boundary too) as `"rerank_fallback": [{"kind": "multimodal" | "cross_encoder", "error": str}]`,
  always present (an empty list when nothing fell back). QUERY.md documents the key.
- Go (`internal/forkquery/route`): `WorkerResult.RerankFallback []RerankFallback` with `Kind` / `Error`
  (strict decode keeps rejecting any other key); `Serve` logs each non-empty list once at WARNING with the
  request id, kinds and errors (`common.Warn`, as the worker-call warning at `route.go:650`) on every outcome, and
  on the success envelope sets top-level `"rerank_fallback": true` next to `code` and `data` (the success
  `getResult` has no `message` key, `answers.go:31-41`; review r1 #16). The marker is
  never inside `data` and never stored. No marker on refusals and errors (they are not answers).
- R1 updates the exact result-frame asserts in `test_canonical_query.py` (:952, :980, :1142) and pins with a
  shared golden result frame carrying `rerank_fallback`, decoded by the Go test and produced by the worker test
  (cross-boundary golden), plus W0 §7's live cell: stop `answer-rerank-egress`, run one reranked TCM retrieval,
  see the WARNING and the marker; restart; re-run (review r1 #8).
- The register's RC-21 entry: W2b = answer-mode worker field; R1 = query half end to end; W2d = chat marker.

## 6. Pins

Each pin fails first on its named mutant (mutation check per pin, recorded in the implementation report).
Where: H = host `python3 -B -m unittest test_canonical_answer` (lab-runtime cells skip); L = lab-runtime suite;
(R1 adds G = `bash build.sh --test ./internal/forkquery/...`.)

| # | W0 §9 row | Input | Expected | Mutant | Where |
|---|---|---|---|---|---|
| A1 | S1 | stream non-legacy turn through `handle` with the scripted `async_chat` of `RUN_TURN_PROBE` | events seq 1..n carry the route's `data`; `final` seq n+1, `data` null, `persist` = shadow state | emit `ans` before `_format_answer` | L |
| A2 | S2 | legacy stream | accumulated legacy objects; `persist` | non-legacy final | L |
| A3 | S3 | non-stream with a non-final then final yield | `final.data` = first yield; no events; `retire` false and the worker answers a second frame (r2 #1) | last yield; retire after the `rag_agent` break (r2 #1: the queued `aclose` task) | L |
| A4 | S4 | final with an empty answer after `<think>` deltas | `persist.message.content` = the accumulated shadow content (`<think>…</think>visible`, `conversation_service.py:215-222`) | store the visible answer | L |
| A5 | S6 | stream, exception after a yield | `error` generate, 500 payload, `persist` set, `http_status` null | drop `persist` | L |
| A6 | S7 | stream, exception before a yield | `error` generate, 500 payload, `persist` null | question-only `persist` | L |
| A7 | S8 | non-stream generate exception: generic / `code == 401` / repr with "unauthorized" / `index_not_found_exception` / `not_found` / a 401 check that raises | bodies and statuses per §0 (100/200, 401/401, 401/401, 100/200, 102/200 without `data`, default branch) | stream payload in non-stream; `RET_CODE_TO_HTTP_STATUS` mapping; `data: null` on 102 | H (pure function) + L (one cell end to end) |
| A8 | S8b | setup `LookupError` (empty `llm_id` without tenant default) in both modes; dialog missing → `{"code": 102, "message": "Chat not found!"}` / 200 (`SetupAnswer`); synthetic 401-like setup error in both modes | `error` setup, `server_error_response` body, `http_status` 200 / 401 in both modes, `persist` null, no events | stream payload for setup; `http_status` null in stream | L |
| A9 | S14 | `request` with an int 2^53+1 in a prompt parameter, `temperature: 0.70`, `thinking: "enabled"` | the scripted `async_chat` receives the exact int and the strings unchanged via `**req`; `dia.llm_setting["temperature"]` is the float 0.7 (type and value) | decode the request with `parse_float=Decimal`; round-trip ints through float | L |
| A10 | S18 | quote false, prompt parameter, `*_enabled` false | forwarded as the fork does (existing `generation` cell plus quote/parameter cells) | drop each forwarding | L |
| A11 | S19 | `doc_ids` absent / string | absent stays absent (no `doc_ids: null` key); a string is passed through | inject `doc_ids: None` | L |
| A12a | P3 | `ConversationService.query(id=…, dialog_id=…)` on the narrowed ORM against the lab DB, a row Go wrote | returns the lab row's `name`; no 1054 | drop the `conversation.message` mask | L |
| A12 | S20 | `session_id` absent from `request`, frame `session_id` set | the route's `session_id` = frame's; `final`/events carry it | read `request["session_id"]` | L |
| A13 | S25 | answer mode: a turn whose scripted retrieval logs each fallback template from the vendored `search.py` path and function | `final.rerank_fallback` = one record per template with its error; also on `error` | drop the handler | L |
| A14 | S26 | image refusal WARNING (:2102) then text scoring; a fallback recorded in a turn that ends `boundary` before `take()`, then a healthy turn (r2 #7) | no record; the healthy turn's `final.rerank_fallback` = `[]` | match `funcName` only; no reset | H (recorder) + L |
| A16 | §4.2 | answer frame: missing key, extra key (`documents`), bad token, conversation id ≠ session_id, `request` not an object | `boundary` with the named code, worker answers the next frame | accept extra keys; fatal on a request error | H (validator) + L (worker stays) |
| A17 | §4.2 | `type` ≠ `answer`, bad `request_id` | `fatal`, exit 1 | answer `boundary` | L |
| A18 | §4.3 | an event over 16 MiB; an event with a lone surrogate | `boundary` `output_limit` / `output_encoding` at the failed event's seq, `retire` true, exit 0; no `error` frame | catch as `Exception` (becomes `error` generate); seq n+2 | L |
| A19 | §4.4 | `GatewayRefused` from the scripted `async_chat`; `SideEffectDenied("schema_divergent:tenant.vision_rerank_id")` | `refused`; `boundary` `schema_divergent` + `detail` | map both to `error` | L |
| A19b | §4.4 drain and retirement | `refused` mid-turn; `error` generate; a stream `final` with a pending sibling task that finishes cleanly; a sibling blocked in a `thread_pool_exec` call at `refused`; a setup error; `pass_all_history` | `retire` true + exit 0 promptly (first, second, fourth); `retire` false and the next frame answered (third, fifth, sixth) | never retire; retire on setup errors; `sys.exit` instead of `os._exit` (fourth hangs) | L |
| A20 | §3 | the real `main()` in the lab image against the lab DB as `golab_answer` (no `answer` frame) | `ready` with protocol, masked set = `EXPECTED_MASKED`, stderr `canonical-answer: ready`; EOF → exit 0 | `isolate("query")` (password read denied) | L |
| A21 | P1-P9 | existing `LoaderTests`, `NarrowingTests`, `EndpointCheckTests`, `RouteCopyDriftTests` (P1 and P4 were shown live in W2a step 0/paid) | unchanged, green | — | H + L |

Rows S5, S9-S13, S15-S17, S21-S24, S27-S35 are Go-owned (W2c/W2d). P6's "fork route side by side" stays the
scripted-`async_chat` comparison of `RunTurnTests` (A1-A12 extend it through `handle`).

The W2a harness keeps calling `run_turn` in-process; `test_w2a_step0` stays green unchanged.

## 7. Documentation

- `vision_sidecar/ANSWER.md`, laid out as QUERY.md: Process, Frames (§4), What the worker runs (W0 §3.3 by
  reference, with the skipped lines), Read gateway (as QUERY.md plus S26/S27 pending W2c), Settings contract
  (W0 §2.3 steps 1-9), Recorded deviations the worker owns (persist null before any assistant message;
  non-stream and setup errors persist nothing; a terminal frame over 64 MiB becomes `boundary` and nothing is
  saved where the fork's `finally` saves (review r1 #13); a doc-scope mismatch surfaces as `refused` mid-turn;
  retirement after unclean turns), Tests.
- `QUERY.md`: unchanged in W2b (R1 adds `rerank_fallback`).
- `README.md` lab-runtime list unchanged (same test modules); host line unchanged.
- Register RC-21: answer-mode worker field landed (commit); query half R1; chat marker W2d.
- Ledger `docs/develop/go_migration_execution.md`: W2b checkpoint.
- Rebase prompt: an invariant line for `ANSWER.md` / `canonical_answer.py` (copy digests) and for RC-21's
  `rerank_fallback` key (Go strict decode and worker change together).

## 8. Risks

- W2b changes no file a running lab process imports except `canonical_answer.py`, which nothing in the lab
  starts yet (the W2a harness runs it in its own container on demand). Merge needs no ingestion RUNNING (live
  mount rule) and no api restart. R1's coupling and order are in §2.
- `run_turn` buffers nothing; event writes are synchronous on the event loop. A slow parent stalls the turn; the
  parent's deadline covers it.
- Memory: `persist` holds the full reference (up to the 64 MiB terminal limit); TCM references measured in W2a
  are far below (to be quoted from the W2a evidence in the implementation report).

## 9. Review r1 findings → this revision (`review_w2b_design_r1.md`, ACCEPT WITH CHANGES)

| # | Resolution |
|---|---|
| 1 | retirement rule after unclean turns or pending tasks (§4.4); pin A19b |
| 2 | lapses for W2b (no Go decoder change); R1's rollout order stated (§2) |
| 3 | split taken, D14 unamended: answer-mode field in W2b, query half R1 after the merge (§2, §5) |
| 4 | A4 expects the accumulated shadow content; mutant = store the visible answer |
| 5 | `SetupAnswer` returns the fork's 102 "Chat not found!" body (§4.5); A8 |
| 6 | A9 asserts `dia.llm_setting["temperature"]` type and value |
| 7 | A12a pins P3 on the lab DB |
| 8 | R1 pins: cross-boundary golden + W0 §7 live cell (§5) |
| 9 | `read_answer_start` checks shape, `AnswerWorker` gets the raw keys (§4.1) |
| 10 | `request_invalid` catch-all (§4.4); write failure ends the worker (§4.3) |
| 11 | lapses with A15 (moved to R1; R1's mutant = a lenient record decoder) |
| 12 | impact table and marker text corrected (§1, §5) |
| 13 | reason corrected, trade-off recorded (§4.2) |
| 14 | seq consumed only by written frames (§4.3) |
| 15 | recorded deviation (§7) |
| 16 | `answer_boundary` named (§4.4) |

Numbers follow `review_w2b_design_r1.md` (r2 #8).

## 10. Review r2 findings (`review_w2b_design_r2.md`, ACCEPT WITH CHANGES, cap reached) → this revision

| # | Resolution |
|---|---|
| 1 | drain before the terminal frame on clean outcomes (§4.4); A3 asserts the worker stays |
| 2 | `os._exit(0)` on retirement; A19b blocked-sibling cell |
| 3 | `retire` on every terminal frame |
| 4 | A18 expects retirement; §4.4 wording |
| 5 | pre-await boundaries drain and stay |
| 6 | `SetupAnswer` raised outside the setup `try` |
| 7 | A14 leaves an untaken record before the healthy turn |
| 8 | §9 renumbered |
| 9 | any write failure → `os._exit(1)`, no `fatal` |

Remaining risk after the cap (operator, 2026-10-17 rule): the drain/retire contract and the write-failure paths
exist only as text until the implementation; the implementation review checks them in code (regression risk of
this design, not pre-existing). Pre-existing: none new.

## 11. Implementation reviews (cap reached)

r1 (gpt-6-astra, `review_w2b_impl_r1.md`, fix-then-merge): #1 drain judged only tasks still pending, so a sibling
that failed early or an `aclose` whose `finally` raised left the worker in service → `TurnTasks` + `gc.collect()`,
two pins; #2 `ANSWER.md` `frame_write` wording narrowed to event/terminal frames; #3 pins for the pre-`try`
setup error, retire-true encode fallback, terminal write failure, second drain pass, invalid start frame; #4 the
step-0 harness records `SetupAnswer` with phase "setup".

r2 (gpt-6.1-sol, `review_w2b_impl_r2.md`, merge-with-recorded-gaps). Remaining risk:
1. Resolved in fix round 2 (operator: one more round): the retire rule is narrowed (§4.4 (a)/(b)); a handled
   child failure no longer retires. Remaining gap of the narrowing: a fire-and-forget child whose ordinary
   exception ends while the turn runs is not judged (pinned as the accepted trade-off); a boundary crossing
   (`BaseException`) in any child still retires.
2. Resolved in fix round 2: the second-drain-pass pin uses a handshake (the child waits until the turn task is
   done, then two more loop steps) and a separate token for the follow-up turn; no wall clock.
3. Resolved in fix round 2: tasks pending when the drain starts are judged whether or not `TurnTasks` recorded
   them.
4. Pre-existing: an async generator collected between turns has its `aclose` run in the next turn's binding; the
   harness `run_turn` path has no drain/retire (harness only).
5. A12a's row-name half is unexercised (no lab `conversation` row).

## 12. R1 implementation review (2026-10-23, `review_r1_impl_r1.md`, gpt-6-astra, ACCEPT WITH CHANGES)

1. Rollout (§2) did not activate R1: the pool keeps workers until they die, so workers started by the first api
   restart keep the pre-merge sidecar. Order taken: install the R1 binary and restart the api; merge into the
   bind-mounted checkout (no ingestion RUNNING); restart the api again; then the §5 live cell.
   Rollback in the reverse order: revert the sidecar (and restart the api) before reinstalling a pre-R1 binary,
   whose strict decoder rejects every frame carrying `rerank_fallback` (r2 #2).
2. Records that do not encode no longer cost the answer: `Worker.encode` retries the frame with
   `rerank_fallback: []` before answering by name (host pins in `FrameTests.test_output_is_finite_json` for an
   unencodable and an oversized record; mutant "no retry" fails it).
3. Recorded gap: no worker-side pin for an `error` or `boundary` frame carrying records. The fake world has no
   post-rerank exception or denial (the S18 group lookup swallows a 500: probed, answers `ok` with the records);
   every exit goes through the same `reply`, and the mutant "records only on `ok` frames" fails the refused cell.
   Go pins those outcomes with synthetic frames (`TestRerankFallbackOnOtherOutcomes`).
