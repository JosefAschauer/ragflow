# W0 design v1: fork chat (Q2) and live models (Q3)

Repository `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`, 2026-10-18. Plan: `plan_v2.md` (reviewed twice,
cap reached; §W0 lists what this document must settle). Decisions: `decisions.md` (D1-D5). Not yet reviewed.

The design covers: the `fork-answer.v1` frames (future `vision_sidecar/ANSWER.md`), the Go seam, the route table,
the stream loop with persistence and recheck (W3 and W4 together), the refusal list, the egress topology with keys,
the invariant text, and the shape table. W2a (read inventory under live models) fills in the gateway shapes; this
document fixes everything that does not depend on that inventory.

## 0. Hard facts (verified 2026-10-18 in this session)

- Lab: containers `ragflow-go-app-{api,admin,ingestor}-1` up; admin `network_mode: service:api`; api `mem_limit`
  12g; nothing published. `vision_sidecar/` is bind-mounted read-only and live at `/sidecar`.
- Lab conf `fork_sidecar.query`: workers 1, queue 4, timeout 600 s, max_rss_mib 3072, endpoints
  `["model-egress:18080"]`; admit 2240 MiB, validate 128 MiB.
- Lab DB `ragflow_go`: TCM dataset `415b04a62bad11f1b4cf95d41b044d0b` exists with production's id and tenant
  `18ae692a25c011f0b40b0242ac140007`; no dialog rows; 3 `tenant_model_instance` rows.
- Production TCM dialog `7e44d1a33d9411f1b9f73b0066ccd637` (read-only SELECT, saved without keys in the session
  scratchpad): `llm_id` `qwen/qwen3-vl-235b-a22b-instruct@def@OpenAI-API-Compatible`, `rerank_id`
  `jinaai/jina-reranker-m0@default@VLLM`, `tenant_llm_id` `2c389cc2…`, `tenant_rerank_id` `2c38846c…`, top_n 50,
  top_k 1024, similarity_threshold 0.2, vector_similarity_weight 0.3, rerank_candidates_count 64,
  meta_data_filter `{"method": "disabled", "manual": []}`, kb_ids `["415b04a6…"]`, prompt_type simple. The
  `vision_grounding_*` settings are keys of `llm_setting` (no such columns), among them `vision_grounding_enabled`
  true, `vision_grounding_parallel_batches` 6, `vision_multimodal_answer` true, `answer_faithfulness_check` true
  (an extra model call per turn).
- Production instances: chat instance `1f41ff0e…` key length 73, extra
  `{"base_url": "https://openrouter.ai/api/v1", "region": "default"}`; rerank instance `29103927…` key length 1,
  extra `{"base_url": "http://jina-reranker-m0:8000"}`. `jina-reranker-m0` runs on `rf_ragflow-network` only.
- Docker DNS answers a container's own network alias with its own address (checked: `getent ahostsv4
  model-egress` inside `jina-egress` returns its own 172.23.0.3). `tools/golabegress` dials `EGRESS_TARGET` on every
  accepted connection. A forwarder must therefore never carry its target's name as an alias.
- Subnets in use: 172.20-172.24/16 (lab), 172.30.40.0/29; 172.31.250.0/24 is free (the defined, never-created
  `cloud-chat` network claims 172.31.250.0/29).
- Fork chat route (`vendor/api/apps/restful_apis/chat_api.py:1620-1830`): stream calls
  `async_chat(dia, msg, True, session_id=…, **req)`; non-stream calls `rag_agent(dia, msg, False, …)`, which is
  `async_chat(…, stream=False)` when reasoning is off (`dialog_service.py:4763-4770`). Every yield goes through
  `structure_answer` (`conversation_service.py:187`), which replaces `reference["chunks"]` with the fork's
  `chunks_format` (`rag/prompts/generator.py:375`, idempotent, keeps every vision field). Stream non-legacy applies
  `_extract_visible_answer` (`dialog_service.py:4318`) to the final answer **before** `structure_answer`; legacy
  stores the raw final answer and shows the visible one; non-stream stores the single answer as yielded.
- `worker.Pool.Call` → `process.call` → `exchange` is one frame out, one frame in; shared by the query, admit and
  validate pools (`codegraph impact exchange`: `call`, `Pool.Call`).
- `forkquery.Registry` already has `Register`, `Recheck` (`ErrAccessRevoked`, `ErrDocumentGone`, expiry),
  `Refused`, `Release` (`internal/forkquery/registry.go:136-281`).
- The fork retrieval route refuses a request that mixes fork and non-fork datasets (`RefuseProfile`,
  `route.go:349-350`).

## 1. Impact checked

| Symbol | Tool | Callers / reach | Effect of this design |
|---|---|---|---|
| `ChatPipelineService.AsyncChat` (`chat_pipeline.go:212`) | codegraph callers | `chatPipelineRunner.AsyncChat` ← `ChatSessionService.ChatCompletions`; `OpenAIChatCompletions` (`openai_chat.go:342`); `ChatbotCompletion` (`bot_completion.go:445`); 6 tests | fork guard replaced by a fork branch reached only through a session-chat option (§4) |
| `ChatSessionService.ChatCompletions` (`chat_session.go:1365`) | codegraph callers | HTTP handler (`router.go:348`); `ChatChannelService.HandleIncomingMessage` (`chat_channel.go:308`) | fork stream loop and non-stream path (§5) |
| `buildSessionPayload` (`chat_session.go:1234`) | codegraph callers (r2) | `GetSession`, `CreateSession`, `UpdateSession`, `DeleteSessionMessage`, `UpdateMessageFeedback` | fork references pass through (§5.5) |
| `updateSessionMessages` (`:2221`) / `ConversationHistoryUpdate` (`dao/conversation_history.go:51,86`) | codegraph (r2) | only `ChatCompletions` (stream :1540, non-stream :1696); one transaction, message and reference at question position + 1 | one call per fork turn, at the terminal frame |
| `worker.Pool.Call`, `process.call`, `process.exchange` | codegraph impact | query, admit, validate pools | untouched; new additive `Pool.Stream` / `process.stream` (§3) |
| `dao.ErrForkChat` | codegraph callers | built `chat_pipeline.go:73`, enveloped `chat_session.go:1378`; 6 tests in `chat_fork_test.go` | moves to the refused callers (§4.2) |
| `route.modelEndpoint`, `Shell.reachable` (`route.go` ~:735-783, :581) | read | `buildConfig`, `reachable` | unchanged (http-only for query); answer path gets its own parse (§4.4) |
| `Registry.Register` / `Recheck` | read | Q1 route shell | reused for the answer delegation (§4.3) |

## 2. Process

- Program `vision_sidecar/canonical_answer.py`, mode `answer` in `canonical_bootstrap` (`isolate("answer")`):
  the query mode's isolation (audit hook, cleared environment, `RLIMIT_CORE` 0, `oom_score_adj` 1000, no
  process-lifetime alarm, no `RLIMIT_CPU`), long-lived, one request at a time, parent-enforced budgets.
- Reuse from `canonical_query.py` by import: frame codec (`read_frame`, `write_frame`, `encode_frame`), model
  config validators, `make_transport` (token transport, `GatewayRefused`), `install_adapters`, `configure`
  (settings contract, storage reader). QUERY.md does not change.
- Secret reads admitted in mode `answer` (`_MODE_READS`): `/run/secrets/model-api-key` (embedding, vision),
  `/run/secrets/rerank-model-api-key`, `/run/secrets/chat-model-api-key` (chat and grounding model). All read once
  before `ready`; a present but unreadable secret is a `fatal` start-up failure. No key travels in a frame.
- Config `fork_sidecar.answer.{workers, queue, startup_budget, timeout, max_rss_mib, endpoints}`; started by a new
  `cmd/fork_answer.go` (on `build.sh`'s file list, L30). Start values: workers 1, queue 2, timeout from production
  TCM turn latency (W2a measurement, read-only production logs), max_rss_mib from W2a's measured RSS. A second
  worker or a `mem_limit` raise is a recorded topology change (existing caps sum to about 5.4 GiB of 12).

## 3. Frames `fork-answer.v1` (future `vision_sidecar/ANSWER.md`)

Framing as QUERY.md (4-byte big-endian length, UTF-8 JSON object, duplicate keys / NaN / depth > 64 refused).
Request frames ≤ 16 MiB; event frames ≤ 16 MiB; terminal frames ≤ 64 MiB.

### start (parent → worker, once)

`{"type": "start", "gateway_url": "http://127.0.0.1:<port>", "allow": [[host, port], …], "settings": {"qdrant": …}}`

- `allow`: the gateway, `fork_sidecar.query.endpoints` entries the answer needs, plus `fork_sidecar.answer.endpoints`
  (lab: `model-egress:18080`, `jina-reranker-m0:8000`, `openrouter.ai:443`).

### ready (worker → parent, once)

As QUERY.md with `"protocol": "fork-answer.v1"`.

### answer (parent → worker)

```json
{"type": "answer", "request_id": "a-1", "token": "<gateway token>",
 "tenant_ids": ["…"], "kbs": [<QUERY.md kb rows, request order>], "documents": ["…"] | null,
 "dialog": {"id": "…", "tenant_id": "…", "kb_ids": ["…"], "llm_id": "…", "tenant_llm_id": "…" | null,
            "rerank_id": "…", "tenant_rerank_id": "…" | null, "llm_setting": {…}, "prompt_config": {…},
            "top_n": 50, "top_k": 1024, "similarity_threshold": 0.2, "vector_similarity_weight": 0.3,
            "rerank_candidates_count": 64, "meta_data_filter": {…}, "language": "…", "prompt_type": "simple"},
 "messages": [<the LLM-visible history Go builds, as the fork's msg list>],
 "mode": "stream" | "stream_legacy" | "non_stream",
 "kwargs": {"session_id": "…", "prior_reference": {…} | null, "doc_ids": "…" | null},
 "models": {"chat": <model cfg, api_base http|https>, "grounding": <model cfg> | null,
            "embedding": <cfg>, "vision": <cfg> | {"lookup_error": "…"} | null, "sparse": <cfg> | null,
            "rerank": <cfg + needs_key> | null}}
```

- `dialog` is the dialog row snapshot Go read at the turn start; the worker builds the fork's dialog object from it
  and installs frame-backed answers for `DialogService.get_by_id`, `TenantLLMService` / `LLMService` /
  `resolve_model_config` / `get_model_config_by_id` lookups (only the frame's models; any other lookup is the
  boundary `model_lookup`). SQL stays denied.
- `kwargs` is an allow list: only the three keys above reach `async_chat`. Every other request key the fork would
  pass through `**req` is either refused by Go by name (§6) or inert for TCM; W2a confirms the list.
- `mode` selects the fork route's behaviour: `stream` and `stream_legacy` run `async_chat(…, stream=True)`;
  `non_stream` runs `async_chat(…, stream=False)` (the fork's `rag_agent` with reasoning off; reasoning is refused).
- `models.chat` and `models.grounding` may use `https`; every model endpoint must be in `allow`.

### event (worker → parent, zero or more per answer)

`{"type": "event", "request_id": "a-1", "seq": 1, "ans": {<one async_chat yield after structure_answer>}}`

- The worker applies the fork's `structure_answer` steps that do not touch the conversation: `reference["chunks"] =
  chunks_format(reference)`, `id` = Go's message id, `session_id`. Go forwards `ans` in its envelope unchanged.
- `seq` starts at 1 and increases by 1; a gap or a frame for another request is a protocol error.

### final (worker → parent, exactly one per successful answer)

`{"type": "final", "request_id": "a-1", "seq": n, "ans": {<the final yield after structure_answer>},
  "visible_answer": "<_extract_visible_answer(ans.answer)>", "persist_answer": "<per mode, below>"}`

- `persist_answer`: `stream` → the visible answer (the fork extracts before `structure_answer`); `stream_legacy` →
  the raw final answer; `non_stream` → the single answer as yielded. Go stores `persist_answer` and
  `ans.reference` (§5.3); it never recomputes either.

### error / refused / boundary / fatal (terminal)

As QUERY.md's result outcomes, with `type` = `"error"`: exception inside `async_chat` (`type`, `repr`, `str`,
`code`), `refused: true` (gateway refusal escaped), `boundary: "<code>"` (frame validation, adapter denial,
`model_lookup`, `encode_frame` codes). `fatal` and exit 1 for protocol errors, as QUERY.md.

## 4. Go seam

### 4.1 Where the fork branch lives

`ChatPipelineService.AsyncChat` keeps one guard and gains one option. The guard asks `AnyForkProfile(kbIDs)`:
- no fork dataset → upstream pipeline, unchanged;
- fork datasets and the caller did not opt in → `dao.ErrForkChat` (the refused surfaces, §4.2);
- fork datasets, caller opted in, and any dataset without the fork profile → refusal `fork_profile` ("every dataset
  of the chat must carry the fork profile"), as the retrieval route;
- all fork datasets, opted in → `ForkAnswerService.Answer` (new, `internal/forkquery/answer`), which returns the
  same `<-chan AsyncChatResult` plus a terminal accessor (§5).

The opt-in is a kwarg set only by `ChatSessionService.ChatCompletions` when its entry is the HTTP handler
(`/chat/completions` and the new `/chats/:chat_id/completions` alias of W6 f3). This keeps the refusal on every other
caller without moving code into them, and one predicate decides.

### 4.2 Route table

| Surface | Entry | Fork chats |
|---|---|---|
| Session chat, HTTP | `POST /api/v1/chat/completions` → `ChatCompletions` | served, stream, legacy stream, non-stream |
| rf-chat alias | `POST /api/v1/chats/:chat_id/completions` → `ChatCompletions` (W6 f3) | served |
| Chat channels | `HandleIncomingMessage` (`chat_channel.go:308`) → `ChatCompletions` non-stream, no opt-in | `fork_profile_chat` refusal; the channel must refuse before the turn-start user-message write (:1512), so it calls the guard first |
| OpenAI-compatible | `OpenAIChatCompletions` → `AsyncChat`, no opt-in | `fork_profile_chat` (unchanged envelope) |
| Chatbot | `ChatbotCompletion` → `AsyncChat`, no opt-in | `fork_profile_chat` (unchanged envelope) |
| Agent bot, canvases | `AgentbotCompletion` → `RunAgent` | unchanged, `ErrForkRetrieval` |

The four `refusingChatGuard` tests stay (they exercise the refused callers); the two `fakePipeline` tests that
assert the session route refuses change to the fork-branch tests of §8.

### 4.3 Turn start (before any model call)

In order: the existing session and ownership checks of `ChatCompletions`; the guard (§4.1); the refusal list (§6);
model resolution with the Q1 route's resolver (`route/models.go`): chat (`dialog.llm_id`, tenant_llm_id first as the
fork does), grounding (`llm_setting.vision_grounding_id` when `vision_grounding_enabled`), embedding / vision / sparse
as the retrieval route derives them from the datasets, rerank (`dialog.rerank_id`, `needs_key` from `storedKey`);
the endpoint check (§4.4); delegation `Register` with the datasets, `documents` from `doc_ids`, `Vision` /
`VisualGraph` as the route sets them, and a deadline = answer timeout; then the turn-start user-message write
(unchanged) and the worker call.

### 4.4 Endpoints

New `answerEndpoint(base)` in the answer package: scheme `http` or `https` (default port 80 / 443), same host
grammar as `modelEndpoint`; used only for `models.chat` and `models.grounding`. All other models go through the
unchanged `modelEndpoint`. Every resulting `(host, port)` must be in the answer pool's allow list, else refusal
`model_endpoint`. Python mirrors it: `_model_endpoint(cfg, ("http", "https"))` for chat and grounding only.

### 4.5 Pool streaming (additive)

`Pool.Stream(ctx, request, onEvent func([]byte) error) (terminal []byte, err error)` and `process.stream`: the same
admission, lease, watchdog (ctx end → `ErrDeadline` and kill; RSS check every interval) and frame-head checks as
`Call`, but reading frames until a terminal type (`final`, `error`, `fatal`). Event frames go to `onEvent` in order;
an `onEvent` error kills the worker (the client is gone or Go refused the event). `Call`, `call` and `exchange` are
not changed, so the query, admit and validate pools keep their code path byte for byte.

## 5. Stream loop, persistence, recheck (W3 + W4 as one rewrite)

### 5.1 Events

Each `event` frame becomes one `AsyncChatResult` (answer delta, think markers, `reference` = the formatted reference
as sent) and goes through the existing legacy / non-legacy envelope code (`chat_session.go:1522-1687`). Deltas are
not persisted progressively (the current loop writes only at the final result; the fork's throttled incremental
save belongs to detached generation, parked).

### 5.2 Terminal frame

On `final`: (1) `Registry.Recheck(token)`; (2) on failure, send one named error frame in the route's envelope
(code 102, the recheck error's text, no `**ERROR**` answer) instead of the final event, persist nothing, release the
delegation; deltas already sent cannot be recalled (recorded); (3) on success, persist (§5.3), then send the final
event with `ans` (stream: `answer` replaced by `visible_answer`, as the fork's non-legacy route; legacy: the fork's
legacy final chunk), then the existing end frame.

On `error`: the Q1 mapping of error frames to the route's code and text, sent as the route's error frame; nothing
persisted. On ctx end (client gone): the pool kills the worker; nothing persisted (recorded deviation: the fork
persists after a disconnect, detached generation parked).

### 5.3 Persistence rule

One `updateSessionMessages` call per fork turn, after a successful recheck: message content = `persist_answer`,
reference = `ans.reference` decoded with number-preserving decoding (`json.Decoder.UseNumber`), stored through the
existing `ConversationHistoryUpdate{Message, QuestionID, Reference, AppendReference: true}`. Never `fullAnswer`,
never `chunksFormat`, never `compactSessionAssistant` for fork turns. Equality used by A6/A7: decode the worker's
frame and the stored row with `UseNumber`; the decoded values are deeply equal (same keys, values, JSON types, array
order).

### 5.4 Turn N + 1

`prior_reference` = the last non-empty entry of the stored reference list (the fork filters empty entries,
`chat_api.py:1672-1676`) or null. `messages` = the stored history built as the fork does (skip `system`, skip a
leading `assistant`), which is what `ChatCompletions` already builds for upstream chats; W2a checks it against the
fork for a two-turn session.

### 5.5 Reload

`buildSessionPayload` passes a reference through unchanged when it is a fork reference, else formats it as today.
A reference is a fork reference when each of its chunks carries the key `vision_scope` (the fork's `chunks_format`
always emits it, possibly null; Go's formatters never do). The fork's `get_session` re-runs `chunks_format`, which
is idempotent, so passing through equals the fork.

## 6. Refusals on the fork chat path (before any model call, by name)

| Code | Trigger | Text |
|---|---|---|
| `fork_profile` | a non-fork dataset among fork datasets | every dataset of the chat must carry the fork profile |
| `use_kg` | `prompt_config.use_kg` truthy | knowledge-graph retrieval is not served by the lab |
| `sql_retrieval` | a dataset with a `field_map` (the fork's SQL path) | SQL retrieval is not served by the lab |
| `web_search` | web search enabled (`_should_use_web_search` true) | web search is not served by the lab |
| `reasoning` | request or `prompt_config` reasoning truthy and not "0" | reasoning chats are not served by the lab |
| `keyword` | `prompt_config.keyword` truthy | keyword extraction is not served on the lab's chat path |
| `cross_languages` | `prompt_config.cross_languages` non-empty | cross-language rewriting is not served on the lab's chat path |
| `toc_enhance` | `prompt_config.toc_enhance` truthy | TOC enhancement is not served on the lab's chat path |
| `meta_data_filter_auto` | `meta_data_filter.method` auto or semi_auto | metadata filter generation is not served on the lab's chat path |
| `meta_data_filter_manual` | method manual with conditions | the document metadata store is not served by the lab |
| `reference_metadata` | `prompt_config.reference_metadata.include` truthy | the document metadata store is not served by the lab |
| `tts` | `prompt_config.tts` truthy | text-to-speech is not served by the lab |
| `chat_model_override` | request names a chat model or model config | per-request chat models are not served by the lab |
| `tag_kb_ids` | a dataset with tag datasets | as the retrieval route |
| `attachments` | the user message carries files or images | attachments are not served on the lab's chat path |

TCM's configuration triggers none of them (keyword false, toc_enhance false, cross_languages [], tts false,
meta_data_filter disabled, reference_metadata.include false). W2a may add rows; it never removes one without review.

## 7. Egress topology and keys (W1)

### 7.1 Services (in `docker/compose.go-egress.yml`, no profile: standing, D2)

| Service | Networks | Listen → target | Notes |
|---|---|---|---|
| `answer-chat-egress` | `ragflow-go-lab_answer-chat` (internal, 172.31.250.8/29, static 172.31.250.10); `ragflow-go-lab_answer-chat-uplink` (bridge, the only route out) | `:443` → `openrouter.ai:443` | raw TCP, TLS end to end (SNI and certificate match); `net.ipv4.ip_unprivileged_port_start=0` as `chat-cloud-egress` |
| `answer-rerank-egress` | `ragflow-go-lab_answer-rerank` (internal, 172.31.250.16/29, static 172.31.250.18); `rf_ragflow-network` | `:8000` → `jina-reranker-m0:8000` | no alias equal to its target (self-resolution) |

Both: the `jina-egress` hardening (read-only, uid 65534, `cap_drop: ALL`, no-new-privileges, 128m, pids 64, the
`.runtime/egress` binary mount). The `cloud-chat` profile service is not reused (it is the ingestor's TOC path,
L28) and stays as defined.

### 7.2 api service (`docker/compose.go-app.yml`)

- Networks: add `answer-chat` and `answer-rerank` (external). The ingestor joins neither.
- `extra_hosts: ["openrouter.ai:172.31.250.10", "jina-reranker-m0:172.31.250.18"]`. Admin shares the namespace and
  inherits both (stated in L14).
- Secrets (files under `/home/jo/rf/config_go/secrets/`, mode 0640, group 1000, written with a restrictive umask
  from a `mysql -N -s` read of the production column into the file directly, never through a filtering pipe):
  `chat-model-api-key` → `/run/secrets/chat-model-api-key`, `rerank-model-api-key` →
  `/run/secrets/rerank-model-api-key`.
- The api is recreated after the change (query workers read keys before `ready`); admin follows.

### 7.3 Lab data (after a `mysqldump` of `ragflow_go`)

- Enroll the chat instance and the rerank instance under tenant `18ae692a25c011f0b40b0242ac140007` with production's
  model names, extras and stored keys (the lab rows hold the real values: Go's `storedKey` reads the column to
  decide `needs_key`; the lab DB is local and holds no other copy). The rerank base_url stays
  `http://jina-reranker-m0:8000` (resolved by `extra_hosts`).
- Create the lab TCM dialog with production's columns and JSON (§0) on the lab TCM dataset. The A2 diff covers
  every column of §0 plus `llm_setting` and `prompt_config`; it excludes `id`, timestamps, `tenant_llm_id` /
  `tenant_rerank_id` (lab tenant_model ids differ) and every `api_key`.
- `fork_sidecar.query.endpoints` gains `jina-reranker-m0:8000` (reranked fork retrieval); the answer endpoints are
  added with W2d.

### 7.4 Probes (from the api container, `egress_probe.py`, TCP connect only)

- Reachable: `model-egress:18080`, `jina-reranker-m0:8000`, `openrouter.ai:443`.
- Blocked: `172.31.250.10:80`, `172.31.250.18:22`, `jina-reranker-m0:8001`, every production container address and
  port of the L14 list, the host gateway, published host ports, `1.1.1.1:443`, `openrouter.ai:80`, a second public
  host on :443 by IP.
- Through the forwarders: `GET https://openrouter.ai/api/v1/models` with the key header read inside the container
  from the secret file (prints status only); the reranker's health route; one reranked fork retrieval on the TCM
  dataset; one fork retrieval per test dataset; log scan `byte drift|traceback|panic`.
- Fault injection (A1, bounded): stop `answer-rerank-egress`, a reranked retrieval answers the named model error,
  start it, re-probe.

## 8. Invariant text (drafts; land in the same commit series as the change they describe)

### L14 amendment (Gate Q2/Q3, operator D2 2026-10-18; lands with W1)

> Two standing single-destination forwarders serve the api (and admin, which shares its network namespace):
> `answer-chat-egress` (`:443` → `openrouter.ai:443`, TLS end to end, internal network `ragflow-go-lab_answer-chat`
> at 172.31.250.10 plus an uplink bridge) and `answer-rerank-egress` (`:8000` → `jina-reranker-m0:8000` on
> `rf_ragflow-network`, internal network `ragflow-go-lab_answer-rerank` at 172.31.250.18). The api resolves both
> production names to the forwarders through `extra_hosts`; a forwarder never carries its target's name as an alias
> (Docker answers a container's own alias with its own address). They run while the lab is up and are not stopped
> between sessions. The ingestor joins neither. Keys: `/run/secrets/chat-model-api-key` and
> `/run/secrets/rerank-model-api-key` in the api only. Repeat the probes (reachable `model-egress:18080`,
> `jina-reranker-m0:8000`, `openrouter.ai:443`; production hosts, host gateway, published ports and other internet
> hosts blocked) after any topology change. A spend cap on the OpenRouter key is recommended, not enforced.

### L35 — fork chats run in the lab's answer workers (Gate Q2; lands with W2d)

> When `fork_sidecar.answer.workers > 0`, session chats over fork-profile datasets (`/chat/completions` and
> `/chats/:chat_id/completions`) run the fork's `async_chat` in long-lived answer workers
> (`vision_sidecar/canonical_answer.py`, contract `vision_sidecar/ANSWER.md`, children of the api). Go decides the
> route, refuses the unserved features by name before any model call, resolves models, registers a delegation and is
> the only writer of conversation rows: one write per turn after `Registry.Recheck`, holding the worker's
> `persist_answer` and formatted reference unchanged. A failed recheck sends a named error instead of the final event.
> Session reload passes fork references through. Chat channels, the OpenAI-compatible route and chatbots keep
> `fork_profile_chat`; agents keep `ErrForkRetrieval`. A client disconnect ends the worker call and persists nothing
> (the fork's detached generation is a recorded deviation). Keep `cmd/fork_answer.go` on `build.sh`'s list.

### L30 sentence (lands with W2d)

Replace "Chats over fork-profile datasets are refused by `ChatPipelineService.AsyncChat` (…)" with: "Chats over
fork-profile datasets are served by the answer workers on the session routes (L35); the OpenAI route,
`/chatbots/:dialog_id/completions` and chat channels refuse them with `dao.ErrForkChat` in the envelopes listed
here."

## 9. Shape table (input shapes × code paths; one pin per cell)

| # | Input shape | Code path | Expected | Pin (tier) |
|---|---|---|---|---|
| S1 | session chat, all fork datasets, stream non-legacy | ChatCompletions → fork branch → Pool.Stream | deltas forwarded; final event visible answer; one write: visible answer + formatted reference | Go unit, fake pool |
| S2 | same, legacy stream | same | legacy accumulated frames; stored raw final answer | Go unit |
| S3 | same, non-stream | same, non-stream | one JSON answer; stored single answer and reference | Go unit |
| S4 | final ≠ concatenated deltas | S1 | stored content = `persist_answer`, not deltas | Go unit (mutant: store `fullAnswer`) |
| S5 | reference with fork fields (members, group_display_*, display_positions, turn_state, ints > 2^53) | S1 → store → GetSession | decoded-equal with `UseNumber`; all fields present | Go unit (mutants: `chunksFormat`, no `UseNumber`, reload formatter) |
| S6 | recheck fails at final (membership revoked) | S1 | named error frame, no final event, no write | Go unit (mutant: persist before recheck) |
| S7 | client ctx ends mid-stream | S1 | worker killed (`ErrDeadline`), no write | Go unit |
| S8 | worker `error` frame | S1 / S3 | Q1 error mapping, no write | Go unit |
| S9 | mixed fork + non-fork datasets, opted in | guard | `fork_profile`, no model call, no user-message write | Go unit |
| S10 | fork datasets via OpenAI route / chatbot / channel | guard without opt-in | `fork_profile_chat` per envelope; channel before the user-message write | Go unit ×3 |
| S11 | each §6 refusal | turn start | named refusal before any model call | Go unit, one per row |
| S12 | chat endpoint https, host in allow list / not in list | answerEndpoint | accepted / `model_endpoint` | Go unit ×2 |
| S13 | rerank stored key non-empty, secret mounted / missing | resolver + worker | reranked / `rerank_model_key` | Go unit + lab check |
| S14 | turn 2 with stored reference list containing empty entries | §5.4 | `prior_reference` = last non-empty | Go unit |
| S15 | upstream (non-fork) chat on the session route | unchanged pipeline | byte-identical to today | existing tests stay green |
| S16 | Pool.Stream: event seq gap, frame for another request, oversize event, RSS over cap | process.stream | protocol error / ErrMemory, worker replaced | Go unit with a fake worker |
| S17 | query, admit, validate pools | Call/call/exchange | unchanged | existing worker tests |
| P1 | answer frame validation: unknown kwargs key, https on a non-chat model, model not in allow | canonical_answer.read_request | boundary codes | sidecar unit |
| P2 | `async_chat` yields → event/final mapping per mode | canonical_answer | `chunks_format` applied, `persist_answer` per mode | sidecar lab-runtime test with stub models |
| P3 | frame-backed model lookups outside the frame | adapters | boundary `model_lookup` | sidecar unit |

Each pin is shown to fail on its named mutant before it counts (repository rule).

## 10. Left to W2a (needs live models)

- The gateway read inventory (new S-ids for `fetch_chunk_vectors`, `_fetch_source_chunk_fields`,
  `section_evidence` reads, document lookups) and the extra frame fields it implies.
- Measured answer-worker RSS (sets `max_rss_mib`), production TCM turn latency (sets the timeout; read-only from
  production logs), and whether the fork path touches anything §6 does not refuse.
- Confirmation that `ChatCompletions`' history equals the fork's `msg` for a two-turn session.
