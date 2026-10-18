# W0 design v2: fork chat (Q2) and live models (Q3)

Repository `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`, 2026-10-18. Plan: `plan_v2.md`. Decisions:
`decisions.md`. v1 (`w0_design_v1.md`) was reviewed in round 1 (`review_w0_r1.md`, codex gpt-6-astra, REWORK, 18
findings, all verified against the code by the main agent); §11 maps each finding to its change. This is the
round-2 text (cap 2).

**Principle of v2.** Go keeps route, authorization, refusals, model resolution, delegation, recheck and the only
database writes. Everything the fork's chat route does to the request, the conversation object and the yields
between `async_chat` and the database runs in the worker, with the fork's own functions on a shadow conversation,
and comes back as the exact message and reference to persist. Go never reimplements a fork rule it can receive.

## 0. Hard facts (verified 2026-10-18 in this session)

- Lab: containers `ragflow-go-app-{api,admin,ingestor}-1` up; admin `network_mode: service:api`; api `mem_limit`
  12g; nothing published. `vision_sidecar/` is bind-mounted read-only and live at `/sidecar`.
- Lab conf `fork_sidecar.query`: workers 1, queue 4, timeout 600 s, max_rss_mib 3072, endpoints
  `["model-egress:18080"]`; admit 2240 MiB, validate 128 MiB.
- Lab DB `ragflow_go`: TCM dataset `415b04a62bad11f1b4cf95d41b044d0b` exists with production's id and tenant
  `18ae692a25c011f0b40b0242ac140007`; no dialog rows; 3 `tenant_model_instance` rows. Backup taken:
  `/home/jo/rf/ragflow-go-lab/backups/ragflow_go_20261018_pre_w1.sql.gz`.
- Production TCM dialog `7e44d1a33d9411f1b9f73b0066ccd637` (read-only SELECT, saved without keys): `llm_id`
  `qwen/qwen3-vl-235b-a22b-instruct@def@OpenAI-API-Compatible`, `rerank_id` `jinaai/jina-reranker-m0@default@VLLM`,
  `tenant_llm_id` `2c389cc2…`, `tenant_rerank_id` `2c38846c…`, top_n 50, top_k 1024, similarity_threshold 0.2,
  vector_similarity_weight 0.3, rerank_candidates_count 64, meta_data_filter `{"method": "disabled", "manual": []}`,
  kb_ids `["415b04a6…"]`, prompt_type simple. `llm_setting` holds `vision_grounding_id` (= the chat model),
  `vision_grounding_enabled` true, `vision_multimodal_answer` true, `vision_grounding_parallel_batches` 6,
  `vision_rerank_id` "", `answer_faithfulness_check` true (an extra model call per turn); no
  `tenant_vision_grounding_id`.
- Production instances: chat `1f41ff0e…` key length 73, extra `{"base_url": "https://openrouter.ai/api/v1",
  "region": "default"}`; rerank `29103927…` key length 1 (not whitespace), extra
  `{"base_url": "http://jina-reranker-m0:8000"}`. `jina-reranker-m0` runs on `rf_ragflow-network` only.
- Docker DNS answers a container's own alias with its own address (`getent ahostsv4 model-egress` in `jina-egress`
  → its own 172.23.0.3); `tools/golabegress` dials its target per connection. 172.31.250.0/24 is free apart from the
  never-created `cloud-chat` 172.31.250.0/29.
- Fork chat route `session_completion` (`vendor/api/apps/restful_apis/chat_api.py:1597-1830`): pops `chat_id`,
  `session_id`/`conversation_id`, `llm_id`, the generation keys (`pop_generation_config`,
  `_generation_params.py`), `messages`, `question`, `stream`; reads `legacy`, `pass_all_history_messages`,
  `store_history_messages`; appends the request's last message to `conv.message`, builds `msg`, filters empty
  references, sets `prior_reference`, appends `{"chunks": [], "doc_aggs": []}`, merges generation config, then calls
  `async_chat(dia, msg, True, session_id=…, **req)` (stream; legacy accumulates and shows
  `_extract_visible_answer(final.answer or legacy_answer)`; non-legacy extracts the final answer before
  `structure_answer`) or takes the **first** yield of `rag_agent(dia, msg, False, …)` (non-stream). Every yield goes
  through `structure_answer` (`conversation_service.py:187-235`), which formats chunks with the fork's
  `chunks_format` (idempotent, emits `vision_scope` on every chunk) and updates `conv.message[-1]` /
  `conv.reference[-1]` by its own rules. The stream path persists in `finally`, also after exceptions.
  `get_session` (`chat_api.py:1176-1190`) re-runs `chunks_format` on reload.
- `async_chat` entry (`dialog_service.py:1157-1340`) reads, outside the gateway: `resolve_model_type`,
  `get_model_config_by_id`, `resolve_model_config`, `get_tenant_default_model_by_type`, `get_models` (:520-590,
  includes the vision reranker from `vision_rerank_id` / `tenant_vision_rerank_id`),
  `KnowledgebaseService.get_field_map`, `ConversationService.query(id=session_id, dialog_id=…)` (conversation topic);
  `doc_ids` from kwargs (`.split(",")`, so the key must be absent or a string) and `messages[-1]["doc_ids"]` (wins);
  `prompt_config.parameters` (missing non-optional key → `KeyError`). The grounder (`vision_pipeline.py:5475-5525`)
  tries `tenant_vision_grounding_id` (IMAGE2TEXT by id) else `vision_grounding_id` (by name), each kept only if
  `_is_vlm_capable`, then the chat model if VLM-capable, then the tenant's IMAGE2TEXT default.
- The sidecar ORM guard raises `SideEffectDenied`, a `BaseException`: the fork's `except Exception` sites do not
  catch it, so an unadapted ORM call ends the request.
- `route/models.go` `buildConfig` (:151-160) refuses every non-http base_url (`modelEndpoint`), and `typeBits`
  (:23) covers chat, embedding, rerank, vision_retrieval.
- `worker.Pool.Call` → `process.call` → `exchange` is one frame each way, shared by the query, admit and validate
  pools. `Registry.Recheck` (`registry.go:281-310`) checks expiry, dataset access and delegated documents only.
- `ChatCompletions` writes the session row for a new session (`createSessionForCompletion` :1443) and the question
  (:1512) before `AsyncChat`; `ChatbotCompletion` writes its question at `bot_completion.go:442` before `AsyncChat`.
  `parseReferenceList` (:1327) and `initializeReference` (:2002) decode with plain `json.Unmarshal`. The HTTP
  handler passes the client body minus known keys as kwargs (`handler/chat_session.go:230-241`); the channel passes
  `{"quote": false}` (`chat_channel.go:308`).

## 1. Impact checked

| Symbol | Tool | Callers / reach | Effect |
|---|---|---|---|
| `ChatPipelineService.AsyncChat` (`chat_pipeline.go:212`) | codegraph callers | `ChatCompletions` (via `chatPipelineRunner`), `OpenAIChatCompletions`, `ChatbotCompletion`, tests | its fork guard stays for the refused callers; the served route never reaches it for fork chats (§4.1) |
| `ChatSessionService.ChatCompletions` (`chat_session.go:1365`) | codegraph callers, Serena (channel callback `channels/bootstrap.go:262`) | HTTP handler; `HandleIncomingMessage` | typed fork option from the handler only; predicate before :1443/:1512 |
| `ChatbotCompletion` (`bot_completion.go:296`, write :442) | codegraph | chatbot route | predicate moved before its question write |
| `buildSessionPayload` (:1234), `parseReferenceList` (:1327), `initializeReference` (:2002) | codegraph | 5 session responses; turn N+1 | fork-reference pass-through with number-preserving decode (§5.5) |
| `updateSessionMessages` / `ConversationHistoryUpdate` | codegraph | only `ChatCompletions` | one assistant/reference write per fork turn |
| `route.buildConfig` (`models.go:151`), `byID`, `providerInstance`, `typeBits` | read | Q1 resolver | gains an endpoint policy and the image2text type (§4.4) |
| `worker.Pool.Call` / `process.call` / `exchange` | codegraph impact | query, admit, validate | untouched; additive `Pool.Stream` |
| `Registry.Register` / `Recheck`, `route.recheckFailure` | read | Q1 route | reused; terminal scope and snapshot checks added in the answer package (§5.2) |

## 2. Process

- `vision_sidecar/canonical_answer.py`, mode `answer` (`canonical_bootstrap.isolate("answer")`): query mode's
  isolation, long-lived, one request at a time, parent-enforced budgets. Reuses `canonical_query`'s frame codec,
  validators, transport, `install_adapters` and `configure`; QUERY.md does not change.
- Secret reads admitted in mode `answer`: `/run/secrets/model-api-key`, `/run/secrets/rerank-model-api-key`,
  `/run/secrets/chat-model-api-key` (chat and grounder), read once before `ready`; no key in a frame.
- The route-level steps of `session_completion` that run between the request and `async_chat` / after each yield
  (§3.3) are a reviewed copy in `canonical_answer.py` with line citations, calling the fork's own helpers
  (`pop_generation_config`, `merge_generation_config`, `_get_bool_request_flag`, `structure_answer`,
  `_extract_visible_answer`); the copy is recorded as a vendored lab change.
- Config `fork_sidecar.answer.{workers, queue, startup_budget, timeout, max_rss_mib, endpoints}`; `cmd/fork_answer.go`
  on `build.sh`'s list. Workers 1, queue 2; timeout and max_rss_mib from W2a measurements. A second worker or a
  `mem_limit` raise is a recorded topology change (existing caps about 5.4 GiB of 12).

## 3. Frames `fork-answer.v1` (future `vision_sidecar/ANSWER.md`)

Framing as QUERY.md. Request ≤ 16 MiB, event ≤ 16 MiB, terminal ≤ 64 MiB. Every JSON number Go sends or receives
is decoded with number preservation (`json.Decoder.UseNumber`) on the fork path.

### 3.1 start / ready

As QUERY.md with protocol `fork-answer.v1`; `allow` = the gateway plus `fork_sidecar.answer.endpoints` (lab:
`model-egress:18080`, `jina-reranker-m0:8000`, `openrouter.ai:443`).

### 3.2 answer (parent → worker)

```json
{"type": "answer", "request_id": "a-1", "token": "<gateway token>", "message_id": "<Go's assistant message id>",
 "tenant_ids": ["…"], "kbs": [<QUERY.md kb rows plus field_map>], "documents": ["…"] | null,
 "dialog": {<the dialog row columns async_chat and get_models read, as Go read them at turn start>},
 "conversation": {"id": "…", "dialog_id": "…", "name": "…", "message": [...], "reference": [...]} | null,
 "request": {<the client's JSON body as received>},
 "models": {"catalogue": [{"lookup": "<kind>", "key": "<key>", "config": <cfg> | null,
                           "lookup_error": "<text>" | null, "model_types": ["chat", "image2text", …],
                           "vlm_capable": true}],
            "embedding": <cfg>, "vision": <cfg> | {"lookup_error": "…"} | null, "sparse": <cfg> | null}}
```

- `conversation` is the stored session row **after** Go's turn-start writes (so `message` already ends with the
  question Go stored), or null when `store_history_messages` is false. The worker does not append the question
  again; it applies the fork's message filter and reference steps to this object. W2a checks the stored question
  against the fork's `deepcopy(request_msg[-1])` field by field.
- `request` is the body as the client sent it. The worker applies the route's pops and flags in the fork's order.
  Keys Go refuses (§6) never reach the worker because the request is refused first.
- `models.catalogue` answers every model lookup the fork can make for this dialog: `resolve_model_type` and
  `resolve_model_config` / `get_model_config_by_id` / `get_text_generation_model_config_by_name` /
  `get_tenant_default_model_by_type` for the keys `dialog.llm_id`, `dialog.tenant_llm_id`, `dialog.rerank_id`,
  `dialog.tenant_rerank_id`, `llm_setting.vision_grounding_id`, `llm_setting.tenant_vision_grounding_id`, the
  tenant's chat and IMAGE2TEXT defaults. Go resolves each; a failed resolution travels as `lookup_error` and the
  worker raises the fork's `LookupError` (an `Exception`, so the fork's own fallbacks run). A lookup whose
  (kind, key) is not in the catalogue is the boundary `model_lookup`. `vlm_capable` is what `_is_vlm_capable`
  computes from the model row and factory tags; the adapter answers it from the catalogue. The rerank entry carries
  `needs_key`. Chat and grounder configs may name `https` endpoints (§4.4).
- `kbs[i].field_map` answers `KnowledgebaseService.get_field_map`; `conversation.name` answers
  `ConversationService.query(id=…, dialog_id=…)` (one row, or none when `conversation` is null). Any other ORM call
  stays denied (boundary). W2a's inventory may add frame fields or gateway shapes, never silent adapters.

### 3.3 What the worker runs (copy of `session_completion` from the request to the database)

1. Pops and flags on `request` as the route: `chat_id`, `session_id` / `conversation_id`, `llm_id` (absent: refused
   by Go), `pop_generation_config` → `merge_generation_config(dia, …)`, `messages`, `question`, `stream`, `legacy`.
2. With `conversation`: the fork's `msg` build over `conversation.message`, `reference = [r for r in reference if
   r]`, `prior_reference` from the last entry if the request has none, append `{"chunks": [], "doc_aggs": []}`.
   Without: `msg` = the request messages (`pass_all_history_messages`).
3. Mode `stream`: `async_chat(dia, msg, True, session_id=…, **req)`; non-legacy: final answer through
   `_extract_visible_answer` then `structure_answer`; legacy: the route's accumulation and its displayed final.
   Mode `non_stream`: the first yield of `rag_agent(dia, msg, False, session_id=…, **req)` through
   `structure_answer`, then the generator is closed.
4. `structure_answer(shadow_conv, ans, message_id, session_id)` on every yield, exactly as the route calls it.

### 3.4 event / final / error

- `event` `{"type": "event", "request_id", "seq", "data": <the route's SSE data object for this yield>}`: what the
  fork's route would put after `data:` (the structured yield, legacy accumulation included), so Go forwards it
  without rebuilding. `seq` from 1, step 1; a gap or a foreign `request_id` is a protocol error.
- `final` `{"type": "final", "request_id", "seq", "data": <the route's last data object> | null,
  "persist": {"message": <shadow conv.message[-1]>, "reference": <shadow conv.reference[-1]>} | null,
  "cited": {"chunk_ids": [...], "doc_ids": [...], "dataset_ids": [...]}}`: `persist` is null without a
  conversation. `cited` lists every id in `persist.reference` (chunks and `doc_aggs`) for the terminal check.
- `error`: an exception inside the route copy or `async_chat`, with `persist` (the shadow state the fork's
  `finally` would save) and the route's error data object (`code` 500, `**ERROR**: <str>`), so Go can mirror the
  fork's error-path save (§5.3); `refused` / `boundary` / `fatal` as QUERY.md, nothing to persist.

## 4. Go seam

### 4.1 Decision point

One predicate `forkChatRoute(ctx, chat, served bool)` built on `AnyForkProfile`:
- no fork dataset → upstream path, unchanged;
- fork datasets, `served` false → `dao.ErrForkChat`;
- fork datasets, `served` true, a non-fork dataset among them → refusal `fork_profile`;
- all fork datasets, `served` true → the fork answer path.

Callers, each **before** its first write:
- `ChatCompletions` gains a typed parameter `served bool` (a field of its request struct, never a kwargs key; the
  handler deletes any client key with the same name). Only `ChatSessionHandler.ChatCompletions` (both routes) sets
  it; `HandleIncomingMessage` passes false. The predicate runs before `createSessionForCompletion` (:1443) and the
  question write (:1512); on the fork path `ChatCompletions` calls `ForkAnswerService` instead of `AsyncChat`.
- `ChatbotCompletion` calls the predicate with false before its question write (:442).
- `OpenAIChatCompletions` keeps the guard inside `AsyncChat` (it writes nothing first).
- `AsyncChat`'s own guard stays as the backstop: a fork chat reaching it is always refused.

### 4.2 Route table

| Surface | Fork chats |
|---|---|
| `POST /api/v1/chat/completions`, `POST /api/v1/chats/:chat_id/completions` (W6 f3) | served: stream, legacy stream, non-stream, store and no-store |
| Chat channels | `fork_profile_chat`, before any write |
| OpenAI-compatible | `fork_profile_chat` (unchanged envelope) |
| Chatbot | `fork_profile_chat`, now before its question write |
| Agent bot, canvases | unchanged, `ErrForkRetrieval` |

### 4.3 Turn start, in order

1. Existing session and ownership checks.
2. Predicate (§4.1); refusals (§6) on effective values (request over config).
3. Model catalogue (§3.2) and retrieval models (as the Q1 route derives them); endpoint check (§4.4).
4. Snapshot hash: SHA-256 of the dialog row columns sent, the catalogue entries and the kb rows.
5. Deadline `D` = now + queue budget + answer timeout + recheck margin (one value); `Register` the delegation with
   deadline `D`, datasets, `documents` = the fork's scope (`messages[-1].doc_ids` if present, else request
   `doc_ids` split on commas, else null), `Vision` / `VisualGraph` as the route.
6. Existing writes (session row, question), then `Pool.Stream` with a context ending at `D` minus the margin.

### 4.4 Endpoints and model types

`buildConfig` gains an endpoint policy argument: `httpOnly` (every Q1 caller, unchanged behaviour) or `httpOrHTTPS`
(chat and grounder catalogue entries only; default port 443 for https). `typeBits` gains `image2text` for the
grounder tiers. Every resulting `(host, port)` must be in the answer allow list, else `model_endpoint`. Python
mirrors it: `_model_endpoint(cfg, ("http", "https"))` for chat and grounder entries only.

### 4.5 Pool streaming (additive)

`Pool.Stream(ctx, request, onEvent)` / `process.stream`: `Call`'s admission, lease, watchdog (ctx end →
`ErrDeadline` and kill; RSS every interval) and frame-head checks, reading until `final`, `error` or `fatal`, plus
`Call`'s RSS check after the terminal frame. An `onEvent` error kills the worker. `Call`, `call`, `exchange`
unchanged.

## 5. Stream loop, persistence, terminal check

### 5.1 Events

A fork-only loop in `ChatCompletions` forwards each event's `data` inside `{"code": 0, "message": "", "data": …}`
exactly as the fork's route does (number-preserving encode), with the existing end frame
(`{"code": 0, "message": "", "data": true}`). It does not use `AsyncChatResult`, `structureAnswer` or the upstream
envelope code. Non-stream returns the final `data` in the route's JSON envelope.

### 5.2 Terminal check (RFC :29), before the final event is sent

1. `Registry.Recheck(token)` (expiry, dataset access, delegated documents).
2. Scope: every `cited.dataset_ids` entry is a delegated dataset; with a document restriction every
   `cited.doc_ids` entry is delegated; every cited chunk id is checked through the gateway's chunk ownership read
   (dataset of the chunk ∈ delegated datasets).
3. Snapshot: re-read the dialog row, the catalogue's model rows and the kb rows; the hash equals §4.3 step 4.
4. Failure → one error frame in the route's envelope, split as `route.recheckFailure` (revocation / scope /
   snapshot → code 102 with the named text; database error → code 100), no final event, no assistant or reference
   write; deltas already sent cannot be recalled (recorded).

### 5.3 Persistence

- Success with a conversation: one `updateSessionMessages` call holding `persist.message` content and
  `persist.reference`, unchanged. Without a conversation: no write (as today for `store_history_messages` false).
- Worker `error` frame: the fork saves the shadow state in `finally`; the lab saves `persist` the same way **only
  after** the terminal check passes, else nothing (recorded: the check gates every assistant write).
- Client gone, deadline, worker crash, `refused`, `boundary`: no assistant or reference write (recorded deviation:
  the fork's detached task saves after a disconnect).
- The session row and question written at turn start stay in every case (as the fork, which saves the question in
  `finally` too).

### 5.4 Turn N + 1

Go sends the stored row as `conversation` (§3.2); the worker derives `msg` and `prior_reference` with the fork's
code, so Go builds neither.

### 5.5 Reload

`buildSessionPayload` decodes the stored reference list with number preservation. A reference with at least one
chunk where every chunk carries `vision_scope` passes through unchanged. Every other reference keeps today's path,
which only sets `chunks` (a zero-chunk reference gets `chunks: []`, the same as the fork's `get_session`, which runs
`chunks_format` → `[]`). `parseReferenceList` and `initializeReference` switch to number-preserving decoding only
for this pass-through path, so upstream chats keep their bytes.

## 6. Refusals (before any write, by name, on effective values)

| Code | Trigger |
|---|---|
| `fork_profile` | a non-fork dataset among fork datasets |
| `use_kg` | `prompt_config.use_kg` truthy |
| `sql_retrieval` | a dataset with a non-empty `field_map` |
| `web_search` | `_should_use_web_search(prompt_config, request.internet)` true |
| `reasoning` | request key `reasoning` present with any truthy value (including "0"), or `prompt_config.reasoning` truthy and not 0/"0" |
| `keyword`, `cross_languages`, `toc_enhance` | `prompt_config` value truthy / non-empty |
| `meta_data_filter_auto` / `_manual` | method auto, semi_auto / manual with conditions |
| `reference_metadata` | effective include (request `reference_metadata` / `include_metadata` over config) truthy |
| `tts` | `prompt_config.tts` truthy |
| `chat_model_override` | request `llm_id` non-empty |
| `vision_rerank` | `llm_setting.vision_rerank_id` or `tenant_vision_rerank_id` non-empty |
| `tag_kb_ids` | a dataset with tag datasets |
| `attachments` | the last message carries `files` / images |

Forwarded unchanged (the worker applies them as the fork): `quote`, prompt parameters, generation keys and their
`*_enabled` flags, `legacy`, `pass_all_history_messages`, `store_history_messages`, `doc_ids`. TCM triggers none of
the refusals.

## 7. Egress topology and keys (W1)

Unchanged from v1 §7 (round 1 found it clean): standing `answer-chat-egress` (`ragflow-go-lab_answer-chat`
172.31.250.8/29, static .10, uplink bridge, `:443` → `openrouter.ai:443`) and `answer-rerank-egress`
(`ragflow-go-lab_answer-rerank` 172.31.250.16/29, static .18, `rf_ragflow-network`, `:8000` →
`jina-reranker-m0:8000`), `jina-egress` hardening, no target-name alias; api joins both networks with
`extra_hosts: ["openrouter.ai:172.31.250.10", "jina-reranker-m0:172.31.250.18"]`; secrets
`chat-model-api-key` and `rerank-model-api-key` (0640, group 1000, written straight from a `mysql -N -s` read into
the file under umask 077 then chmod) mounted in the api; api recreated; lab instances enrolled with production's
names, extras and stored keys; lab TCM dialog with production's columns and JSON; A2 diff excludes `id`, timestamps,
`tenant_llm_id`/`tenant_rerank_id` and keys; `query.endpoints` gains `jina-reranker-m0:8000`. Probes, curl checks,
reranked retrieval, per-dataset retrieval, log scan and the A1 fault injection as v1 §7.4.

## 8. Invariant text (drafts)

### L14 amendment (lands with W1)

As v1 §8, unchanged.

### L35 — fork chats run in the lab's answer workers (lands with W2d)

> When `fork_sidecar.answer.workers > 0`, session chats over fork-profile datasets (`/chat/completions` and
> `/chats/:chat_id/completions`, set by the handler as a typed option) run the fork's chat route steps and
> `async_chat` in long-lived answer workers (`vision_sidecar/canonical_answer.py`, contract
> `vision_sidecar/ANSWER.md`, children of the api). Go decides the route before any write, refuses unserved
> features by name, resolves the model catalogue, registers a delegation and is the only writer: the session row
> and question at turn start as today, and one assistant/reference write per turn holding the worker's `persist`
> unchanged, only after the terminal check (delegation recheck, cited-id scope, snapshot hash). A failed check
> sends a named error instead of the final event. Session reload passes fork references through with
> number-preserving decoding. Chat channels, chatbots (before their question write) and the OpenAI route keep
> `fork_profile_chat`; agents keep `ErrForkRetrieval`. A disconnect, deadline or worker failure writes no
> assistant message (recorded deviation from the fork's detached save). Keep `cmd/fork_answer.go` on `build.sh`'s
> list.

### L30 sentence (lands with W2d)

As v1 §8, plus: "`/chatbots/:dialog_id/completions` refuses before its question write."

## 9. Shape table (input × path; every pin fails on its named mutant first)

| # | Input | Path | Expected | Mutant |
|---|---|---|---|---|
| S1 | fork chat, stream non-legacy | handler → fork loop | events forwarded as `data`; one write = `persist` | forward via `AsyncChatResult` |
| S2 | stream legacy | same | legacy data objects; `persist` | use non-legacy final |
| S3 | non-stream, `empty_response` path (non-final then final) | same | first yield answered and persisted | take the last yield |
| S4 | final answer empty after deltas with `<think>` | same | `persist.message` = shadow state | store `visible_answer` |
| S5 | reference with fork fields and an int > 2^53 | write → GetSession → turn 2 frame | equal under `UseNumber` at all three points | plain `Unmarshal` in each reader (3 mutants) |
| S6 | membership revoked before final | terminal check | error 102, no final, no assistant write | persist before check |
| S7 | cited chunk outside delegated datasets | terminal check | error 102 scope | skip scope check |
| S8 | dialog llm_setting changed mid-turn | terminal check | error 102 snapshot | skip hash |
| S9 | database error in recheck | terminal check | code 100 | collapse to 102 |
| S10 | queue wait + answer near timeout | deadline | recheck passes | register deadline = timeout |
| S11 | client ctx ends mid-stream | pool | worker killed, no assistant write | write on ctx end |
| S12 | worker `error` frame with persist | error path | persist written after check; error data sent | drop persist / skip check |
| S13 | mixed fork + non-fork, served | predicate | `fork_profile`, no session/question write | predicate after :1512 |
| S14 | channel / chatbot / OpenAI with fork datasets | predicate false | `fork_profile_chat`, no write (×3) | channel passes served=true; chatbot guard after :442 |
| S15 | client body carries the option key | handler | key ignored | read option from kwargs |
| S16 | each §6 refusal, incl. request-over-config metadata and reasoning "0" | turn start | named refusal, no write | one per row |
| S17 | quote false, prompt parameter given / missing, generation keys with `*_enabled` false | worker route copy | fork behaviour | drop each forwarding |
| S18 | doc_ids absent / string / message-level | scope + worker | fork scope; no null key sent | send `doc_ids: null` |
| S19 | store_history_messages false + pass_all | worker | answer, no write | write anyway |
| S20 | https chat instance, full resolution | `buildConfig` policy | accepted for chat, refused for embedding | policy ignored |
| S21 | grounder tiers: tenant id / name non-VLM / chat VLM / tenant default | catalogue + worker | fork's choice | drop a tier |
| S22 | lookup not in catalogue | adapter | boundary `model_lookup` | raise LookupError instead |
| S23 | zero-chunk, doc_aggs-only, turn_state-only, upstream references on reload | §5.5 | as specified | pass all through |
| S24 | upstream chat on the session route | unchanged | today's bytes | — (existing tests) |
| S25 | Pool.Stream seq gap, foreign id, oversize event, RSS over cap after final | process.stream | protocol error / ErrMemory | omit post-final RSS check |
| S26 | query / admit / validate pools | Call | unchanged | — (existing tests) |
| P1 | answer frame: https on a non-chat entry, endpoint not in allow | sidecar validation | boundary | sidecar unit, accept it |
| P2 | yield sequences per mode | route copy + `structure_answer` | `event.data`, `persist` as the fork route | sidecar lab-runtime test, fork route run side by side on stub models |
| P3 | `get_field_map`, conversation topic, other ORM call | adapters | frame answers; other call boundary | sidecar unit |

## 10. Left to W2a (live models)

Gateway read inventory and its shapes; measured answer-worker RSS; production TCM turn latency (read-only logs);
the stored question vs the fork's appended message; any fork path the refusals or adapters miss.

## 11. Round-1 findings → changes

| # | Change |
|---|---|
| 1 | §4.4 `buildConfig` endpoint policy; S20 |
| 2 | §5.2 scope and snapshot checks; S7, S8 |
| 3 | §3.2 `conversation.name`, `kbs[].field_map`, model catalogue; S22, P3 |
| 4 | §3.2 `request` forwarded whole; §6 effective values; S16, S17 |
| 5 | §4.3 step 5 scope; worker gets `doc_ids` only as the client sent it; S18 |
| 6 | §3.3-3.4 worker runs the route copy and `structure_answer` on a shadow conversation; S3, S4 |
| 7 | §5.1 fork-only envelope loop; S1 |
| 8 | §5.5 number-preserving readers on the pass-through path; S5 |
| 9 | §3.2 catalogue with the grounder tiers and `vlm_capable`; `typeBits` image2text; S21 |
| 10 | generation keys forwarded and merged by the worker; S17 |
| 11 | §4.1 typed option from the handler, predicate before writes; S13-S15 |
| 12 | §4.3 single deadline with queue and margin; S10 |
| 13 | §5.3 "no assistant/reference write", error-path save behind the check, chatbot predicate before :442; S12 |
| 14 | §6 reasoning: any present truthy request value refused |
| 15 | §6 `vision_rerank` |
| 16 | §5.5 zero-chunk rule; S23 |
| 17 | §5.2 step 4 split; S9 |
| 18 | §9 every cell names a mutant |
