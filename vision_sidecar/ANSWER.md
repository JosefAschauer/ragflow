# Answer mode wire contract (`fork-answer.v1`)

The fork's chat turn (`POST /api/v1/chats/<chat_id>/completions`, `session_completion`) in a long-lived worker
(`docs/develop/audits/vision_critical_path_20261018/w0_design_v3.md` §2-§3, `w2b_design.md` §3-§4). Go owns the
route shell (request decoding, authorization, the refusals, the session's turn-start and final writes) and the read
gateway; the worker reads the lab database as a SELECT-only user and writes nothing.

## Process

- Start: `/lab-python/bin/python -B /sidecar/canonical_answer.py`, cwd `/sidecar`, clean environment, the query
  mode's read-only mounts plus `/run/secrets/answer-db-password` and the operator symbol maps at
  `/config/symbol_maps` (D13). One request at a time per worker.
- Isolation: `canonical_bootstrap.isolate("answer")`: as query mode (QUERY.md "Process"), with `ANSWER_READS` (the
  database password and the admitted symbol maps) instead of the rerank key.
- Network: the start frame's `allow` endpoints and the database `host:port` (`allow_database`); every other socket
  is denied. No Redis.
- Order: dup fds 1/2 and send both to `/dev/null`; arm the input deadline; read the start frame; validate it
  (`read_answer_start`, then `read_database` and the query start validator for the endpoints to admit);
  `isolate("answer")`; `allow_endpoint` per `allow` entry and `allow_database(database.host, database.port)`;
  `AnswerWorker(start)` (loader steps 1-9, below); `ready`; then one `answer` frame at a time until EOF (exit 0).
- Budgets are the parent's: start-up budget, request deadline, RSS cap and kills. The worker never times itself.
- stdout carries frames only. stderr carries `canonical-answer: ready import_seconds=… rss_mib=… max_rss_mib=…`
  at `ready`, `canonical-answer: retired <code>` before a retirement exit 0, `canonical-answer: frame_write` when the
  frame stream breaks (exit 1), and `canonical-answer: <code>` after a `fatal` frame (exit 1).

## Frames

Framing and JSON rules as QUERY.md (4-byte big-endian length, one UTF-8 JSON object; duplicate keys,
`NaN`/`Infinity` and depth over 64 refused). Inbound frames ≤ 16 MiB, `event` frames ≤ 16 MiB, terminal and
`draining` frames ≤ 64 MiB.

### start (parent → worker, once)

```json
{"type": "start", "gateway_url": "http://127.0.0.1:9384", "allow": [["127.0.0.1", 9384], ["model-egress", 18080]],
 "settings": {"qdrant": {"sparse_model": "token", "sparse_vocab_size": 4294967296, "text_index_tokenizer": "multilingual"}},
 "database": {"host": "mysql-go", "port": 3306, "name": "ragflow_go", "user": "golab_answer", "max_connections": 4}}
```

Exact key set. `gateway_url`, `allow` and `settings` as QUERY.md; `database` is where the SELECT-only user connects
(`port` 1-65535, `max_connections` 1-64, `name`/`user` identifiers). No password travels: the worker reads it once
from `/run/secrets/answer-db-password` before `ready`.

### ready (worker → parent, once)

`{"type": "ready", "protocol": "fork-answer.v1", "import_seconds", "rss_bytes", "max_rss_bytes", "provenance":
{"fork_commit", "manifest_sha256", "symbol_maps": [{"name", "sha256"}]}, "masked": {"<table>": ["<column>", …]},
"executed": [...]}`. `masked` is the narrowing's result (loader step 4): with the worker's logs on `/dev/null`,
`ready` is where Go logs it.

### answer (parent → worker)

```json
{"type": "answer", "request_id": "a-1", "token": "<gateway token>", "chat_id": "…", "session_id": "…",
 "message_id": "<id of the stored question>", "tenant_ids": ["<sorted, distinct>"], "kbs": [<QUERY.md kb rows>],
 "conversation": {"id": "<session_id>", "dialog_id": "<chat_id>", "name": "…", "user_id": "…",
                  "message": [...], "reference": [...]},
 "request": {<the client's body>},
 "tenant_defaults": {"tenant_id": "<the dialog's tenant>", "values": {"llm_id": "…", "tenant_llm_id": null, …}},
 "dialog_columns": {"prompt_config": "<column text>", "llm_setting": "…", "meta_data_filter": null, "kb_ids": "…"}}
```

- Exact key set. `type` ≠ `answer` or an invalid `request_id` is a protocol error (`fatal`, exit 1).
- Everything else is checked per request and answered `boundary` (the worker stays): `token`, `tenant_ids`, `kbs`
  (as QUERY.md), `chat_id` / `session_id` / `message_id` (identifiers), `conversation` (lists `message` and
  `reference`, `id` = `session_id`, `dialog_id` = `chat_id`), `request` an object. A check that fails with an
  unexpected exception answers `boundary` `request_invalid`.
- `conversation` is the stored session after Go's turn-start writes: `message` already ends with the question.
- `request` is the client's body; the worker applies the route's pops and flags in the fork's order. Integers stay
  exact and floats parse as the fork's `request.json` parses them.
- There is no `documents` key: the document restriction is the gateway delegation Go registers; the fork's own
  `doc_ids` travel inside `request` (see "Recorded deviations").
- `tenant_defaults` is the dialog tenant's default models from its owner `user_tenant` row, where upstream's
  v1.0.0-rc3 migrate moved the tenant's default-model columns (D15 option A). `values` keys are the fork `Tenant`
  model's 14 columns (`llm_id`, `embd_id`, `asr_id`, `img2txt_id`, `rerank_id`, `tts_id`, `ocr_id` and their
  `tenant_*` twins), each a string or null (absent = null); anything else answers `boundary` `tenant_defaults`. It
  never travels inside `request` (an `llm_id` there is a model override). Golden:
  `testdata/answer_tenant_defaults.json` (Go `TestTenantDefaultsGolden`, Python `TenantDefaultsTests`).
- `dialog_columns` is the text of the four dialog columns Go's refusals read (`forkRoute`, `forkRefusals`):
  `prompt_config`, `llm_setting`, `meta_data_filter` and `kb_ids`, each the column text as Go's refusal read of the
  dialog returned it (same statement, `status` valid), or null for SQL NULL. Exactly these keys (otherwise
  `boundary` `envelope_fields`); a value that is neither a string nor null answers `boundary` `dialog_columns`.
  `run_turn` sets the four attributes of the dialog it loads to the column's own `JSONField.python_value` of the
  text (empty or null: the field's default value, `{}` for all four), right after `get_by_id` and before the
  `llm_id` default and `merge_generation_config`; a decode error is a setup error. Every other dialog column is the
  worker's own read. The texts count toward the 16 MiB request frame cap. Golden:
  `testdata/answer_dialog_columns.json` (Go `TestDialogColumnsGolden`, Python `DialogColumnsTests`).

### event (worker → parent, 0..n per answer)

`{"type": "event", "request_id", "seq", "data": <the route's payload data, after _sanitize_json_floats>}`, written
as soon as the route yields it. `seq` starts at 1 per request and goes up by 1 across events, the liveness frames
below and the terminal frame; a seq is consumed only by a frame that was written. An event that does not encode (`output_nonfinite`,
`output_encoding`, `output_type`) or is over 16 MiB (`output_limit`) raises `SideEffectDenied(<code>)` inside the
route; the turn ends with a `boundary` frame of that code at the failed event's seq, and the worker retires.

### Liveness frames (inv-199a: the fork's per-unit silence bound)

The fork's stream relay (`chat_api.py:182-232`) cuts a producer that stays silent longer than the dialog's bound and
counts the producer's liveness reports (`common/liveness.py`) as activity. Go is the relay here; the worker tells it
the bound and relays the reports. One lock in `Frames` serialises every frame write (closed check, throttle, seq,
encode, write), so a report from a worker thread and an event from the loop never interleave.

| frame | when |
|---|---|
| `{"type": "bound", "request_id", "seq", "idle_timeout", "keepalive_interval"}` | stream turns only, once, after setup (the dialog found and its generation config merged, `stream` read), before the first `async_chat` iteration: the fork's producer start (`chat_api.py:1878`, `:1909`) |
| `{"type": "alive", "request_id", "seq"}` | stream turns only, after `bound`: a liveness report of the turn's work, at most once per second |
| `{"type": "draining", "request_id", "seq", "kind", <the terminal's values>}` | every non-retiring turn (`final`, `error` phase "setup", a bare `boundary`), before the drain |

- `idle_timeout` is `_sse_idle_timeout_for(dia.llm_setting)` (reviewed copies of `chat_api.py:111-148`,
  `SSE_IDLE_TIMEOUT_SECONDS` overriding, 0 = never cut): seconds ≥ 0; a negative, NaN or infinite value is sent as
  0 (the fork's relay never cuts on them). `keepalive_interval` is `SSE_KEEPALIVE_INTERVAL_SECONDS` (15 by
  default). Both read the worker's environment, which `isolate()` sets to the fixed isolation environment: the
  bound is the fork's default (the chat clients read the same `LLM_TIMEOUT_SECONDS`).
- The reporter is installed with `bound` (`liveness_reporter`, a ContextVar that worker threads started with
  `thread_pool_exec` inherit) and bound to that turn's `Frames`. A report that finds the lock held is dropped (the
  holder is writing a frame itself, or is a finaliser on the same thread); one within a second of the last `alive`
  is dropped. `closed` is set when `draining` or the terminal is written: a later report (a sibling task or a thread
  that outlived the turn) writes nothing, also not into the next turn.
- `draining`: `kind` is `final`, `error` or `boundary`, followed by exactly that terminal kind's values (no
  `retire`), `rerank_fallback` as of the drain's start. The drain's own fallback records join the terminal only. A
  `draining` frame that does not encode becomes `{"kind": "boundary", "code": <encode code>}`, as a terminal does.
  When the drain outlives `fork_sidecar.answer.drain_timeout` (default 120 s), Go kills the worker and answers from
  this frame through the path of its kind, phase and mode.
- Order (strict, Go's `PoolAnswerer`): at most one `bound`, before any `alive`; nothing but the terminal after
  `draining`; any other order, an unknown key or a value outside its domain is a protocol error. The query, admit
  and validate pools admit none of these frames.

### Terminal frames (exactly one per answer)

| outcome | frame |
|---|---|
| success | `{"type": "final", "request_id", "seq", "data": <non-stream: the answer; stream: null>, "persist": {"message", "reference"} \| null, "rerank_fallback": [...], "retire"}` |
| route exception | `{"type": "error", "request_id", "seq", "phase": "setup" \| "generate", "data", "http_status", "persist", "rerank_fallback": [...], "retire"}` (below) |
| gateway refusal (`GatewayRefused` escaped) | `{"type": "refused", "request_id", "seq", "retire"}` |
| lab boundary | `{"type": "boundary", "request_id", "seq", "code", ["detail"], "retire"}` |

- `persist` is the shadow state the fork's stream `finally` would save: `conversation.message[-1]` and
  `conversation.reference[-1]`, null without an assistant message.
- `boundary`: request validation, an adapter or boundary denial (`SideEffectDenied`: `model_endpoint`,
  `kb_scope`, …), `run_turn`'s own refusals before its first await (`client_tools`, `pass_all_history`,
  `no_store_history`, `chat_model_override`, `conversation`, `request`), an event or a terminal frame that does not encode. `detail` is
  present only for `schema_divergent` and names the masked column (`<table>.<column>`, `[a-z_]+\.[a-z_]+`).
- A terminal frame that does not encode (for example `persist` over 64 MiB) is replaced by `boundary` with the
  encode code, keeping its `retire` value. Never `fatal`.
- `rerank_fallback` (RC-21): the fork's post-fusion rerank fallback WARNINGs of this request
  (`{"kind": "multimodal" | "cross_encoder", "error": str}`), on `final` and `error`; `[]` when nothing fell back.
  The recorder is reset at the start of the request and taken before the drain (for `draining`) and after it.
- Nothing is persisted on `refused` / `boundary`. Events already sent stay sent; Go discards the turn.

#### error bodies (reviewed copies of the fork's response helpers)

- `phase` "setup" (both modes) and `phase` "generate" in non-stream mode: `data` = `server_error_response(e)`'s
  body (`api_utils.py:138-156`, copied as `error_body`): `getattr(e, "code") == 401` or `unauthorized`/`401` in
  `repr(e).lower()` → `{"code": 401, "message": "Unauthorized", "data": null}`, `http_status` 401 (a failure inside
  that check is logged and skipped); `index_not_found_exception` in `repr(e)` → `{"code": 100, "message": "No chunk
  found, please upload file and parse it.", "data": null}`; `not_found` in `str(e)` → `{"code": 102, "message":
  "No chunk found! Check the chunk status please!"}` (no `data` key); else `{"code": 100, "message": repr(e),
  "data": null}`. Every branch but 401 is HTTP 200. `persist` null.
- `phase` "generate", stream mode: `data` = `{"code": 500, "message": str(e), "data": {"answer": "**ERROR**: " +
  str(e), "reference": []}}`, `http_status` null, `persist` = the shadow state.
- Dialog missing: the route answers `get_data_error_result(message="Chat not found!")` without an exception →
  `error` phase "setup", `data` `{"code": 102, "message": "Chat not found!"}`, `http_status` 200.
- An exception of `run_turn`'s lines before its `try` (for example `pop_generation_config`, `chat_api.py:1722`,
  before the route's `try` at `:1724`; the app's `errorhandler(Exception)` answers it) → `error` phase "setup" with
  the `server_error_response` body.
- `str(e)` / `repr(e)` that raise become `"<unrepresentable>"`.
- Non-stream success: Go answers `{"code": 0, "message": "success", "data": final.data}` (the route's
  `get_json_result`).

### Drain and retirement

The fork's turn can leave work on the worker's event loop and threads (suspended `async_chat` generators and their
`asyncio.gather` siblings, the `aclose` task of a generator the route left with `break`, `thread_pool_exec` threads).
Each turn ends in one of two ways, decided before its terminal frame is written:

- **Retire** after `refused`, `error` phase "generate", and a `boundary` raised inside the route
  (`SideEffectDenied`, including a failed event encode): the terminal frame carries `"retire": true`, the worker
  writes `canonical-answer: retired <code>` (the boundary code, or `refused` / `error` / `final`) and calls
  `os._exit(0)` (no interpreter shutdown, which would join a thread still inside a gateway call).
- **Drain** after `final`, `error` phase "setup" and the pre-await boundaries: still bound to the request, the
  worker collects cyclic garbage (so a generator kept alive by a cycle is finalized now), then awaits every task
  left on its loop (one loop pass first, so a finalizer's `aclose` task exists), repeating until none remain. The
  loop's task factory records every task created during the turn. The turn retires as above (the terminal frame
  then carries `"retire": true`) when (a) a task other than the turn ended in a `BaseException` that is not an
  `Exception` (`SideEffectDenied`, `GatewayRefused`: a boundary crossed), whenever it ended, or (b) a drained task
  (still pending when the turn returned, or created after it: `aclose` tasks, tasks spawned while draining) ended
  in any exception other than `CancelledError`. A child's ordinary exception that ended before the turn returned
  is the route's to handle and does not retire (this also leaves a fire-and-forget child's early ordinary failure
  unjudged). Otherwise `"retire": false` and the worker reads the next frame. The drain has no bound of its own:
  Go bounds it from the `draining` frame (`drain_timeout`) and kills the worker past it.

`retire` is on every terminal frame, so the parent never sends to a retiring worker; the exit only confirms it.

A failed write of an `event` or terminal frame (parent gone, possibly mid-frame) is not a turn outcome: stderr
`canonical-answer: frame_write`, `os._exit(1)`, no `fatal` frame. A failed write of `ready` or `fatal` goes through
`main`'s start-up/protocol path instead: stderr `canonical-answer: <code>`, exit 1.

## What the worker runs

The reviewed copy `run_turn` of the route's lines W0 §3.3 lists, in the fork's order, and the route helpers
`_get_bool_request_flag` and `_sanitize_json_floats`; the error bodies above are reviewed copies of
`api_utils.server_error_response`, `get_json_result`, `get_error_data_result` and `get_data_error_result` (the
originals build Quart responses). Skipped because Go has done them: `_normalize_completion_messages`,
`_ensure_owned_chat`, `ConversationService.get_by_id` and the dialog-match check, `_create_session_for_completion`,
the pass_all branch, `get_api_key`, `_generate_and_persist` and its saves, the SSE response and the keepalive relay
(Go relays, with the silence bound the worker's `bound` frame names; the copies `_default_sse_idle_timeout` and
`_sse_idle_timeout_for` compute it). The copies' sources are pinned by digest (`test_canonical_answer.RouteCopyDriftTests`).

## Read gateway

As QUERY.md ("Read gateway"), under the request's token. The answer path also reads document metadata through
`settings.docStoreConn` on `ragflow_doc_meta_<tenant>`: S26 (one document by id, `DocMetadataService.get`), S27
(every document of datasets, `get_flatted_meta_by_kbs`) and S28 (named documents of one dataset,
`get_metadata_for_documents`), which Go serves (W2c) scoped to the delegation's datasets only — no document
restriction, since S27 returns every document of the datasets and the fork's chat scope exceeds the request's
documents (`w2c_audit.md` §4). The service's creation of a missing doc-meta collection stays a refused write
(`route`, audit D3); the existence probe is relayed, `false` included.

## Settings contract and loader (`load_answer_modules`, W0 §2.3)

1. `lab_imports.activate`; `common.settings` only. 2. `settings.DATABASE` from the start frame and the password.
3. `FACTORY_LLM_INFOS` from `/lab-assets/conf/llm_factories.json` (never `init_settings()`, never `api.apps`).
4. `api.db.db_models` and its pool identity; one `information_schema.columns` SELECT; every fork model narrowed to
the lab columns (absent and relocated columns raise `SideEffectDenied("schema_divergent:<table>.<column>")`;
the dropped tenant default-model columns are `TenantDefaultColumn`s: an instance of the turn's `tenant_defaults`
tenant reads its value, every other access raises the same way, and the values end with the turn and its drain).
6. The retrieval core and the answer path, origin-checked; `_generation_params.py` by file path. 7. Adapters: kb rows
from the frame, `configure()` as query mode with `settings.docStoreConn` = the gateway-routed connection.
8. The endpoint check on every model construction (`SideEffectDenied("model_endpoint")`). 9. The RC-21 recorder.

## Recorded deviations the worker owns

- `persist` is null before any assistant message (the fork's `finally` saves the session as it stands).
- Non-stream and setup errors persist nothing (`persist` null).
- A terminal frame over 64 MiB becomes `boundary` and nothing is saved, where the fork's `finally` would save.
- A Go/fork document-scope mismatch surfaces as `refused` mid-turn, possibly after events went out (query mode
  checks `doc_ids == documents` up front; the fork derives `doc_ids` inside `async_chat`). Go discards such a turn.
- Retirement after unclean turns: the worker process ends after `refused`, `error` phase "generate" and route
  boundaries; the parent replaces it.
- inv-199a: a stream turn cut for silence persists nothing (the fork's producer `finally` saves the partial answer;
  inv-199b), and there is no 2 s incremental persist during a turn (the fork's `_COMPLETION_PERSIST_INTERVAL_SECONDS`).
- inv-199a: `isolate()` sets the worker's environment, so `fork_sidecar.env` values (`LLM_TIMEOUT_SECONDS`,
  `SSE_IDLE_TIMEOUT_SECONDS`, `SSE_KEEPALIVE_INTERVAL_SECONDS`) reach neither the fork code nor the bound helper.
- inv-199a: a drain that outlives `drain_timeout` is cut (the fork never waits for a turn's siblings); records a
  sibling adds to `rerank_fallback` during the cut drain are lost.

## Tests

`test_canonical_answer.py`: the start and answer validators, `handle`'s request errors, the error bodies, the
frame stream and the recorder on the host; in the lab runtime a real `main()` with the real loader (the schema
SELECT and the password replaced) and a scripted `async_chat` (`AnswerWorkerTests`: cells that stay;
`AnswerRetireTests`: cells that end the worker), and on the lab database network with the `golab_answer` secret
(`LabDatabaseTests`: the narrowed ORM against the lab schema and the real `main()` up to `ready`). Commands:
`vision_sidecar/README.md` "Lab-runtime test suite".
