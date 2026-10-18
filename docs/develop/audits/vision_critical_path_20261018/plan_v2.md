# Vision critical path: scope and effort estimate (plan v2)

Repository `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`, 2026-10-18. Read-only planning. Inferences are marked [I].

v2 folds in the operator decisions (`decisions.md`, D1-D5) and review round 1 (`review_plan_v1_r1.md`, codex
gpt-6-astra, verdict REWORK, 14 findings, all verified against the code by the main agent). The change log
is §6. Review round 2 (`review_plan_v2_r2.md`, ACCEPT WITH CHANGES, 4 findings) is folded in as §7; the review cap
is reached.

## 0. Summary

- **What is missing.** Retrieval works. The rest of the critical path is:
  - live models (Q3);
  - fork chat through the sidecar (Q2), with citation persistence and streaming;
  - a frontend the lab can actually serve.
- **Effort.**
  - Full plan: about **179–316 h** including contingency (D1 adds W6 f3b; review r1 adds the reload path, the
    route table and the caller refusals).
  - Lean plan: about **171–302 h** (see §4).
- **Biggest item.** The fork's `async_chat` runs from `vendor/api/db/services/dialog_service.py:1157` to 3703, about 2,550 lines, and pulls in `vision_pipeline.py` (5,957 lines), `follow_up.py` and `citation_attribution.py`. It cannot be ported to Go. RFC `rfc_go_vision_seam.md:17,25,29` also forbids Go replacing Python answer construction and citation attribution. Q2 is therefore a new sidecar answer mode, with Go as the only writer of history.
- **The brief is wrong about rerank.** It says rerank is "already done". Outside the Q1-e oracle window the api reaches only `model-egress:18080` → `jina-hf-runtime:8080`:
  - `docker/compose.go-egress.yml:42-69`;
  - lab conf `fork_sidecar.query.endpoints: ["model-egress:18080"]` (`/home/jo/rf/config_go/service_conf.go-lab.yaml:87`).

  The jina-reranker-m0 forwarder `q1e-rerank-egress` exists only under `profiles: ["q1e"]` (`compose.go-egress.yml:165-193`) and is removed after each window (:120-133). Live TCM chat therefore needs **two** new standing egress destinations from the api: OpenRouter and the reranker (D2: approved, always on while the lab is up).
- **The lab has no UI.** There is no web service in `docker/compose.go-app.yml`, and the api, admin and ingestor publish no ports. "Frontend in scope" has no deployment target yet (§5, decision D4).
- **The lab web lacks the fork's vision UI.** `web/` is upstream rc1. `diff -rq web/src ../ragflow_p1/web/src` reports 549 differences. The fork's vision and citation UI (`citation-crop-image.tsx`, `citation-utils.ts`, `document-preview/evidence-jump.ts`, vision fields in `dataset/setting/python/form-schema.ts`, 16 files carrying `vision_*` or `canonical_image_id`) is absent from the lab web. rf-chat (`/home/jo/rf/rf-chat`, its own repo) already renders fork citations, but it calls `POST /api/v1/chats/{chat_id}/completions`, which Go does not register (`internal/router/router.go:328-355`). D1: **both** UIs are acceptance renderers (rf-chat lab instance, W6 f3, and the fork citation UI ported into `web/`, W6 f3b).
- **Go rewrites references in three more places than v1 named** (review r1 #2-#4): the session reload payload, the OpenAI-compatible and chatbot surfaces, and the stream path's stored answer text. §W0 adds a route table, §W3 the reload path and the save rule.

## 1. Target definition: "vision works fully in the Go lab"

This is derived from RFC :37 (working-stack acceptance), RFC :35 (full product gate: UI controls, rf-chat rendering, saved and reloaded references) and the operator's frontend requirement. Stop rule (RFC :51): a stub or mock-model answer never counts.

| # | Acceptance item | Concrete check |
|---|---|---|
| A1 | Egress is bounded | The L14 probe script runs from the api container (admin shares its namespace, D2). Reachable: `model-egress:18080`, the standing rerank forwarder (`jina-reranker-m0:8000`, §W1), and `openrouter.ai:443` through the cloud forwarder's static IP. Blocked: every production IP, host gateway, published port and other internet host. The forwarders are standing services (D2); a bounded fault-injection step stops one forwarder, shows that a chat answers a named model error and never an empty answer, restarts it and re-runs the probes. |
| A2 | Lab models are exactly production's | A JSON diff between the lab dialog row and the production TCM dialog row (`7e44d1a3…`, read-only SELECT) is empty for the columns `llm_id`, `rerank_id`, `top_n`, `top_k`, `similarity_threshold`, `vector_similarity_weight`, `rerank_candidates_count`, `meta_data_filter`, `kb_ids` and the JSON `llm_setting` (which carries `vision_grounding_id`, `vision_grounding_enabled` and the other `vision_*` keys; they are not dialog columns, production schema read 2026-10-18) and `prompt_config`. The lab model instance for `qwen/qwen3-vl-235b-a22b-instruct@def@OpenAI-API-Compatible` has base_url `https://openrouter.ai/api/v1`, max_tokens 262144, is_tools false. The lab rerank instance has base_url `http://jina-reranker-m0:8000` and carries production's stored key unchanged (non-empty, so Go sends `needs_key: true`, review r2 #2). The api log shows real OpenRouter calls (response ids) and no request to `chat-stub`. |
| A3 | Fork dataset create and edit from the lab UI | In the browser: create a fork dataset with a chunk method and vision settings (vision on, collection settings). `GET /api/v1/datasets/:id` returns the fork profile and config. A page reload shows the same values. A value the backend refuses (Gate F refusal) appears in the form with the backend's text. |
| A4 | Ingestion of a recorded mixed document | A native plus scanned PDF fixture is uploaded and parsed from the UI. It produces chunks and vision points in `qdrant-go` and objects in the lab MinIO. A mutation audit is recorded (counts and ids). |
| A5 | Streaming chat answer over fork datasets | `POST /api/v1/chat/completions` (stream) on the TCM-equivalent dialog: SSE deltas, then one final event with a reference carrying the fork fields (`canonical_image_id`, `display_positions`, `vision_scope`, `vision_hit`, `members`, `group_display_*`, `turn_state`). The api log shows the answer worker's frames and the grounding batches (`vision_grounding_parallel_batches` 6). The same flow is repeated stream and non-stream through rf-chat (`/api/v1/chats/:id/completions`, rf-chat sends `stream: False`, `app.py:483`) and in the lab web (D1). |
| A6 | Exact citations persist and reload | The persisted `conversation.reference[-1]` equals the worker's terminal reference (`sanitize_reference_for_persistence` output, `reference_payload.py:104`; `dialog_service.py:3355,3555,4562`) under the W0 comparison rule (JSON value equality: same keys, values, types and array order; Go re-serializes the stored map, so byte equality is not the criterion). The stored assistant message is the worker's final answer (with `insert_citations` markers), not the concatenated deltas. `GET /chats/:id/sessions/:sid` (and the other `buildSessionPayload` responses) returns the same reference with every fork field present (`canonical_image_id`, `display_positions`, `vision_scope`, `vision_hit`, `members`, `group_display_*`, `turn_state`). Turn 2 sends `prior_reference = reference[-1]` (fork `chat_api.py:1672-1676`). Citation crops render through `/api/v1/documents/images/:image_id` (`router.go:249`) in both UIs. |
| A7 | Restart | Restart the api container. Completed sessions reload equal under the A6 rule and a new turn works. For a turn in flight during the restart: no partial assistant message or reference is stored, and the next turn on that session works. |
| A8 | Cancel and delete | A client disconnect mid-stream ends the worker call (worker killed and replaced, logged). Ingestion cancel and rerun of the fixture document succeed. After the document is deleted, a chat cannot cite it: the gateway refuses it as out of scope and no stale chunk appears. |
| A9 | Two users and revocation | User B on user A's private chat gets "no authorization" (`chat_session.go:1421-1422`). B as a Team member on a Team dataset may chat. Revoking B's membership mid-run makes the terminal recheck reject the answer before the terminal event is accepted (RFC :29): the client receives a named error instead of the final event and its reference, and nothing is persisted. Deltas already streamed cannot be recalled (recorded). Repeated over a direct API token. |
| A10 | Frontend wiring | Both halves of the frontend↔backend wire suite are green for the dataset slice and the chat slice. A Playwright `channel=chrome` run is recorded for A3 in the lab web and for A5 and A6 in both rf-chat and the lab web (D1). |
| A11 | Named refusals | Features not served on the chat path are refused by name before any model call: `use_kg`, the SQL/field_map path, web search, reasoning/deep research, keyword, cross_languages, toc_enhance, auto meta filter. Fork chats on the surfaces the W0 route table keeps refused (OpenAI-compatible, chatbot, chat channels) answer `fork_profile_chat` by name; agent canvases and agent-bot keep their `ErrForkRetrieval` refusal ("fork datasets are retrieved through POST /api/v1/retrieval (Gate Q1)"). Never a silent skip. |
| A12 | Evidence | The acceptance report records the fixture, commands, image digests and binary sha, outputs, mutation audit and register entries. |

## 2. Work items in dependency order

Process for every item (CLAUDE.md, AGENTS.md):
1. impact analysis (CodeGraph);
2. design with a shape table;
3. `codex-code-reviewer` (tier named);
4. implementer in an indexed worktree (`codegraph init`);
5. diff review (cap 2);
6. merge;
7. a register entry with its production fix.

Go tests run via `bash build.sh --test ./…`; sidecar tests run in the lab image; `build.sh` must list every new `cmd/` file (L30).

**Effort anchor [I].** Q1 had about 3,500 lines of wire contract: route 913, gateway 691, shapes 861, registry 325, worker 748, plus goldens. That code landed in about 3 calendar days (commits 2026-10-08 to 10-10, 25 commits). The oracle and parity harness then took about 6 more days (10-11 to 10-18). The hour figures below assume about 8–10 agent-hours per such day [I]. This plan **does not** rebuild a Q1-e-style oracle for chat (D3).

### W0 — Q2/Q3 design and `ANSWER.md` contract (all lanes depend on it)
- **Builds:** a design document with a shape table:
  - `fork-answer.v1` frames;
  - the Go seam;
  - the persistence rule;
  - the refusal list;
  - the egress topology;
  - the new L-invariant text (L14 amendment, new L entry for Q2);
  - **the route table** (review r1 #3): one row per surface that reaches `AsyncChat`, each either fully served (stream
    and non-stream formatter, writer, terminal recheck) or keeping a named `fork_profile_chat` refusal moved to that
    caller. Proposed rows (the design confirms them):

    | Surface | Entry | Writer | Proposal |
    |---|---|---|---|
    | Session chat, HTTP | `POST /api/v1/chat/completions` → `ChatSessionService.ChatCompletions` (`chat_session.go:1365`) | `updateSessionMessages` (conversation) | **served**, stream and non-stream |
    | rf-chat alias | new `POST /api/v1/chats/:chat_id/completions` (W6 f3) → same `ChatCompletions` | same | **served** |
    | Chat channels | `ChatChannelService.HandleIncomingMessage` (`chat_channel.go:308`) → `ChatCompletions` non-stream | same | refused by name in the caller (parked) |
    | OpenAI-compatible | `OpenAIChatCompletions` (`openai_chat.go:342`), references via `formatChunks` (:665) | own | refused by name in the caller (parked) |
    | Chatbot | `ChatbotCompletion` (`bot_completion.go:445`), writes `api4_conversation` (:514-526, :661) without a terminal recheck | own | refused by name in the caller (parked) |
    | Agent bot | `AgentbotCompletion` (`handler/bot.go:141`) → `RunAgent`; never reaches `AsyncChat`; fork datasets refused by `ErrForkRetrieval` (`retrieval_nlp.go:229`, `dataset_navigation.go:99`) | — | unchanged |
    | Agent retrieval | own `ErrForkRetrieval` guards (`retrieval_nlp.go:165`, `dataset_navigation.go:99`) | — | unchanged |

  - **the recheck outcome** (review r2 #3): the terminal recheck runs before the final event is sent. On failure the
    client gets a named error instead of the final event and its reference, and nothing is persisted; deltas already
    streamed cannot be recalled (recorded deviation from "accepting the terminal event" in RFC :29 only for deltas).
  - **one stream-loop design for W3 and W4** (review r2 #4): the final-event handling (W4) and the save (W3) live in
    the same loop (`chat_session.go:1530-1623`); W0 designs them as one rewrite, implemented in S3 with W4.
  - **the persistence rule** (review r1 #4, #6): after the terminal recheck, Go stores the worker's final answer text
    and its terminal reference together, in one `updateSessionMessages` call; never the concatenated deltas. The
    reference is stored as the decoded map; equality with the worker frame is JSON value equality (decode both with
    number-preserving decoding; same keys, values, types and array order). A6/A7 use this rule.
  - **answer-worker sizing** (review r1 #10): the api `mem_limit` is 12 GiB and existing worker caps sum to about
    5.4 GiB (query 3072 + admit 2240 + validate 128 MiB). Start with one answer worker and a cap set from W2a's
    measured RSS; a second worker or a `mem_limit` raise is a recorded topology change.
- **Touches (impact-checked, codex r1 + main agent `codegraph callers`):**
  - `ChatPipelineService.AsyncChat` (`internal/service/chat_pipeline.go:212-269`, fork guard at :256-268); production callers: `ChatSessionService.ChatCompletions` through `chatPipelineRunner` (`chat_session.go:62/1365`), `OpenAIChatCompletions` (`openai_chat.go:342`), `ChatbotCompletion` (`bot_completion.go:445`); `ChatCompletions` is also reached from `chat_channel.go:308`;
  - `dao.ErrForkChat` (`internal/dao/fork_profile.go:383-385`, built at `chat_pipeline.go:73`, enveloped at `chat_session.go:1378`) and its 6 tests in `chat_fork_test.go` (4 `refusingChatGuard`, 2 `fakePipeline` at :90, :116; :150/:166 move with the route table);
  - the reference formatters: `ChatSessionService.chunksFormat` (`chat_session.go:2325`, non-stream), `chunksFormat` (`chat_pipeline.go:5074`, from `decorateAnswer` :3131 and `chunksOnlyReference` :3379), `formatReferenceChunks` → `formatChunks` (`chat_session.go:1341`, `openai_chat.go:665`) from `buildSessionPayload` (:1234; 5 callers incl. `GetSession` :326);
  - `internal/forkquery/{registry,gateway,shapes}.go`;
  - `internal/forkquery/worker/{pool,process}.go` — shared by the query, admit and validate pools, so a streaming
    change reaches all three (prefer an additive `exchangeStream` used only by the answer pool);
  - `cmd/fork_retrieval.go`.
- **Effort:** 9–16 h. **Reviews:** 2 rounds, complex tier. Range driven by the size of the read inventory (W2a).

### W1 (a) — Q3 egress and live models for the api (critical path)
- **Infra:**
  - Cloud forwarder for the api, modelled on `chat-cloud-egress` (`compose.go-egress.yml:71-117`): TLS end to end; `extra_hosts: ["openrouter.ai:<static ip>"]` on the **api** service; key mounted at `/run/secrets/chat-model-api-key` (already allowlisted in `canonical_bootstrap.py:140`; `decodeChatKey` keeps the key out of frames, `internal/ingestion/forkrun/chatmodel.go:231-253`).
  - Rerank key (review r2 #2): production's rerank instance stores a non-empty key (length 1, read 2026-10-18), so `storedKey` (`route/models.go:85-107`) makes `needs_key: true` and, without `/run/secrets/rerank-model-api-key`, every reranked fork retrieval is refused `rerank_model_key` (QUERY.md :83-91). W1 enrolls the key unchanged (A2) and mounts it at `/run/secrets/rerank-model-api-key` in the api. W0/W2b: answer mode needs read admission for both the chat and the rerank key (`canonical_bootstrap` `_MODE_READS`).
  - A **standing** rerank forwarder (`golabegress`, same hardening as `jina-egress`) listening on `:8000` with the network alias `jina-reranker-m0` on a lab internal network the api joins, target `jina-reranker-m0:8000` on `rf_ragflow-network`. The lab rerank instance then keeps production's base_url `http://jina-reranker-m0:8000` unchanged (A2). The existing `q1e-rerank-egress` (profile q1e, `:18080`, alias `q1e-rerank-egress`, `q1e-egress` network) is not reused.
  - Both forwarders are **standing services** (D2): no profile gating, started with the lab, not stopped after sessions. A spend cap on the OpenRouter key is recorded as a recommendation, not a gate.
  - Allow lists (review r1 #8): `Shell.reachable` (`internal/forkquery/route/route.go:581-583`, `modelEndpoint` checks) refuses a retrieval whose rerank `host:port` is not in `fork_sidecar.query.endpoints`. Add `jina-reranker-m0:8000` to `query.endpoints` (rerank is a retrieval model too) and to the new `answer.endpoints` (W2d); the answer list also carries `openrouter.ai:443`.
  - Note: admin shares the api's network namespace (`compose.go-app.yml`, `network_mode: service:api`; L14 :402-404) and inherits this reach; the L14 amendment states it.
- **Go and sidecar** (review r1 #7; the http-only checks are not where v1 said):
  - Go: the scheme check is in the route endpoint parser (`modelEndpoint`, `route.go` ~:747, called from `models.go:157`); `ForkEndpoint` is a plain `host:port` with no scheme (`fork_sidecar_config.go:80,430`). Add an answer-path endpoint parse that accepts `https` for the chat model only; leave the query path's http-only parser unchanged so QUERY.md and retrieval's reach stay as they are.
  - Python: the new answer mode calls `_model_endpoint(chat_cfg, ("http","https"))` for the chat and grounding models, as index mode does (`canonical_index.py:120,885`); `canonical_query.py:191` stays http-only.
  - W1 lands the egress, data and probes. The https endpoint parse is code on the answer path and lands with W2d (designed in W0).
- **Data:** with a lab DB backup first, enroll the OpenAI-API-Compatible instance with the exact production model id. Create or align the lab TCM dialog to production's `llm_setting` and `prompt_config` (A2).
- **Fork behaviour to reproduce:**
  - `LLMBundle` chat and image2text construction from frame config (as in `canonical_index.py:716-772`);
  - `_resolve_grounder_model` in `vision_pipeline.py`, which reads `TenantLLMService.get_model_config`, `LLMService.query` and `split_model_name_and_factory`.
- **Risks:**
  - OpenRouter's edge resolves to multiple IPs; the raw TCP forwarder targets the hostname, which is fine, but the probes must be re-run;
  - token spend on a 235B VLM with `vision_grounding_topk` 25 [I: tens of cents per turn];
  - L14 needs an amendment for two new destination classes (D2, always on).
- **Verification:** L14 probes from the api container (reachable and blocked lists of A1); a curl through each forwarder from the api (OpenRouter `GET /api/v1/models` with the key header read from the secret file, reranker `GET /health` or equivalent); the A2 JSON diff against the production dialog row (read-only SELECT); one fork retrieval per test dataset plus one reranked fork retrieval on the TCM dataset, and a log scan for `byte drift|traceback|panic`.
- **Effort:** 8–14 h. **Reviews:** 1–2, complex tier (topology and invariant).

### W2 (b) — Q2 fork chat: sidecar answer mode, Go seam, new gateway shapes (critical path, biggest)

**Decision: new sidecar answer mode with a separate worker pool. Not Go-side, and not a new frame type in the existing query pool.**
- **Not Go-side.** RFC :17/:25/:29 assign answer construction and final citation attribution to Python. Size argues the same way: `async_chat` is 2,550 lines on top of 5,957 lines of `vision_pipeline.py`.
- **Not the query pool.** The query pool is 1 worker with queue 4 and timeout 600 s (lab conf :81-88), and the worker protocol is strictly one request → one result frame (`internal/forkquery/worker/process.go:282-297` `exchange` reads exactly one frame; `call` :216-271). A multi-minute grounding turn would block retrieval. The allow list is fixed per worker by the start frame (QUERY.md), so adding the chat host to the query workers would widen retrieval's reach.
- **What is reused.** The new program `vision_sidecar/canonical_answer.py` imports `canonical_query`'s frame codec, gateway client, `configure()` (storage get included, `canonical_query.py:443,537-544`) and the `canonical_bootstrap.isolate` pattern. QUERY.md stays stable.
- **Persistence stays in Go.** Go remains the single writer of conversation and message rows.

**W2a — read inventory (first step):**
- Run vendored `async_chat` in the lab image with an instrumented gateway or recorder over about 10 recorded TCM questions, after W1, because path coverage depends on real model output (`classify_answer_shape`, follow-up planning).
- Known new reads to expect (each becomes a frame field or a gateway shape):
  - `ConversationService.query` (`dialog_service.py:1337-1338`) → frame (prior conversation and reference);
  - `TenantService.get_by_id`, `TenantLLMService` / `LLMService` lookups (`vision_pipeline.py`) → frame (dialog, tenant, chat, grounder and rerank configs);
  - `KnowledgebaseService.get_by_ids` → frame (as in the query mode);
  - `retriever.fetch_chunk_vectors`, used by `_hydrate_chunk_vectors` (`dialog_service.py:220`) → gateway shape;
  - `_fetch_source_chunk_fields` (`vision_pipeline.py:2814`, called at :786, :2805, :5260, :5300, :5425; `dialog_service.py:2220`) → gateway shape;
  - `section_evidence.py:72` direct `settings.retriever.dataStore`, plus `DocumentService.get_by_id` and `get_all_doc_ids_by_kb_ids` → gateway shapes or frame;
  - `DocMetadataService.get_flatted_meta_by_kbs` / `get_document_metadata_or_raise` → refuse by name unless the inventory shows it on the TCM path (TCM `reference_metadata.include` is false);
  - `TenantLangfuseService.filter_by_tenant` → inert (None).
- **Effort:** 4–8 h.

**W2b — sidecar `canonical_answer.py` plus `ANSWER.md` and tests in the lab image:**
- Decode the frame, build the dialog object from the frame, install frame-backed service stubs (SQL stays denied), run `async_chat(dialog, messages, stream=True, session_id=…, prior_reference=…)`, and emit `event` frames then one `final` frame or a named `error` frame.
- Fork behaviour to reproduce: `async_chat` (`dialog_service.py:1157`); grounding and multimodal answer (`dialog_service.py` about 2,190–2,400, `VISION_MULTIMODAL_GROUNDING_PROMPT`); `insert_citations` (:3165, :4553); reference sanitization (:3355, :3555, :4562).
- **Effort:** 24–40 h. **Reviews:** 2, complex tier.

**W2c — Go gateway shapes for the new reads:**
- New S-ids in `internal/forkquery/shapes.go`; delegation scoping in `registry.go` (datasets, documents, cited-chunk scope); refusal tests in `gateway_test.go`.
- **Effort:** 10–20 h (4–8 shapes [I]). **Reviews:** 2, complex tier.

**W2d — Go seam:**
- An answer pool. Either generalise `worker.Pool` / `process.call` to a reader of a multi-frame stream, or add an `exchangeStream`.
- Replace the fork-guard refusal in `AsyncChat` (:266) with a fork branch. It resolves models as `route/models.go` does, registers a delegation, streams worker events into `AsyncChatResult`, and maps the named refusals (A11).
- Move the `fork_profile_chat` refusal into the callers the W0 route table keeps refused (`OpenAIChatCompletions`, `ChatbotCompletion`, `ChatChannelService.HandleIncomingMessage`), each with a pin.
- The answer-path endpoint parse with `https` for the chat model (W1 note).
- Config `fork_sidecar.answer.{workers,queue,timeout,max_rss_mib,endpoints}`; startup in a new `cmd/fork_answer.go` (listed in `build.sh`).
- Update L30's text (the "Gate Q2 (lab refusal fork_profile_chat)" sentence, `go_lab_rebase_prompt.md:1529-1537`) and all six `ErrForkChat` tests in `chat_fork_test.go` (served surfaces get fork-branch tests; refused surfaces keep refusal tests at their caller).
- **Effort:** 17–30 h. **Reviews:** 2, complex tier.

**Risks and open questions for W2:**
- `vision_pipeline` may hit vendored code paths that open sockets or Redis outside the allow list. The isolation hook denies them, so they surface as named failures, good, but they need inventory loops.
- Memory: the answer worker holds the query worker's imports (about 1.5 GiB RSS, QUERY.md) plus `dialog_service`, `vision_pipeline` and image handling. The api `mem_limit` is 12 g (`compose.go-app.yml:20`) and existing worker caps already sum to about 5.4 GiB; W0's sizing rule starts with one answer worker capped from W2a's measured RSS.
- Turn latency: the deadline must cover grounding (`vision_grounding_max_completion_tokens` 4096, 6 parallel batches). Measure the production TCM turn time read-only from production logs before fixing the timeout [I: 2–6 min].
- **Detached generation.** The fork persists even after a client disconnects (`chat_api.py` `_generate_and_persist`, parity inventory #24/#45/#66). Go's `ChatCompletions` skips persistence when `ctx.Err() != nil` (`chat_session.go:1539,1695`). Proposal: cancel on disconnect as a recorded lab deviation; detached generation parked (§3).

### W3 (c) — Grounding and citation persistence, reload, terminal recheck (critical path)

**Go bugs this must avoid, found in the code (corrected by review r1 #2, #4, #14):**
- Non-stream path: `structureAnswerWithConv` (`chat_session.go:2263`) → `ChatSessionService.chunksFormat` (`chat_session.go:2325`) rebuilds every chunk as a fixed 14-key map and writes the result back into `reference[-1]` (~:2306) before the save at :1695. It would drop `canonical_image_id`, `display_positions`, `vision_scope`, `vision_hit`, `members`, `group_display_*` and `turn_state` (parity inventory #92, #94, #97, #98, #135, #157).
- Stream path: the final event passes `result.Reference` raw (:1610) and `structureAnswer` (:2193-2218) passes `reference[-1]` through. But at the final result the stream path stores the accumulated deltas (`fullAnswer`, :1530-1540); `compactSessionAssistant` (:1957) replaces them with the final answer only in memory, after the save. The fork stores the final answer (`conversation_service.py:214-217`), which carries the `insert_citations` markers the deltas lack.
- Reload path: `buildSessionPayload` (`chat_session.go:1234-1251`) rewrites every stored reference's chunks through `formatReferenceChunks` → `formatChunks` (`openai_chat.go:665`, a fixed struct) for `GetSession` and four other session responses. Correctly stored fork fields disappear on every reload.

**Builds:**
- For fork chats, the worker's terminal reference is stored and returned unchanged, never through `chunksFormat` or `formatChunks`, on the stream, non-stream and reload paths (`buildSessionPayload` passes fork references through). Store via `ConversationHistoryUpdate{Reference, AppendReference}` (:2241), together with the final answer text in the same call (W0 persistence rule). Pin: a final answer that differs from the concatenated deltas is what reloads.
- Turn N+1 frame carries `prior_reference = reference[-1]` after the fork's filter of empty entries (`chat_api.py:1664-1671`), and `messages` as Go stores them.
- Terminal recheck before persisting (RFC :29): delegation not revoked, membership still valid, every cited `chunk_id` / `doc_id` inside the delegated datasets and documents, model and settings snapshot unchanged.
- Fork `structure_answer` semantics for which reference updates persist (`conversation_service.py:225-233`).

**RC-1 (in scope, small):** `insert_citations` (`rag/nlp/search.py:1685`, `list(set(...))[:4]`) runs on the chat path (`dialog_service.py:3165`, :4553). The worker's cleared environment gives a random hash seed per worker, so citation choice varies between runs. Proposal: a lab fix (stable order), plus a register entry with its production fix (D5).

**Effort:** 12–20 h. **Reviews:** 2, complex tier (wire contract).

### W4 (d) — Streaming (critical path; overlaps W2d)
- **Builds:**
  - map worker `event` frames to Go SSE with the fork's semantics: fork `structure_answer` appends deltas (`conversation_service.py:212-224`), and `async_chat` yields `<retrieving>` / `</retrieving>` and think markers (`dialog_service.py:1488-1493`) and final events with `reference` (:2126, :2986, :3067);
  - keep Go's existing envelopes (legacy and non-legacy, `chat_session.go:1522-1687`);
  - extend handler write deadlines and keepalive for long grounding turns;
  - ctx end kills the worker call (`process.call` → `ErrDeadline`).
- **Effort:** 8–14 h. **Reviews:** 1–2, regular to complex tier.

### W5 (e) — Q3 retrieval refusals that would become servable: **PARKED**
- Covers meta filter auto, cross-language, keyword, TOC enhance (`answers.go:196-208`).
- TCM's `prompt_config` has keyword false, toc_enhance false, cross_languages [], and no auto meta filter, so none of them is on the TCM path.
- Becomes cheap after W1 (the chat endpoint is reachable): about 6–10 h later [I]. On the chat path the same features are refused by name (A11).

### W6 (f) — Frontend (UI lane; can run in parallel with W2–W4 after W0)

**f1 — serve the lab UI:**
- A lab web container: nginx with `docker/nginx/ragflow.conf.golang` adapted, proxying `/api` to `ragflow-api:9380` and `/api/v1/admin` to `:9381`, published on `127.0.0.1` only (D4; topology amendment recorded).
- **Effort:** 3–6 h. **Reviews:** 1, regular tier.

**f2 — fork dataset create and edit in the lab web:**
- The backend serves fork-shaped `POST /api/v1/datasets` and `PUT /datasets/:id` in fork-settings mode (`internal/handler/dataset.go:249-254,436-441` → `DatasetService.CreateForkDataset` / `UpdateForkDataset`, `internal/service/dataset/fork_routes.go:164`). The lab web's Go variant sends upstream shapes, which is why it is refused (ledger `go_migration_execution.md:252-253`).
- Port the fork dataset settings form (`ragflow_p1/web/src/pages/dataset/setting/python/form-schema.ts` 11.4K, `configuration/common-item.tsx`, `hooks/parser-config-utils.ts`, `chunk-method-dialog`) into the lab web's dataset setting dispatcher (`web/src/pages/dataset/setting/index.tsx`, `BackendVariant`). Follow `web/AGENTS.md`.
- Backend `ParserConfig` / `forksettings` is the source of truth; the Zod schema follows it.
- Both halves of the wire suite: Go golden of accepted and refused bodies, plus a frontend test of the payloads it sends.
- **Effort:** 16–28 h. **Reviews:** 2, complex tier (wire crossing).

**f3 — chat UI with citations: rf-chat lab instance (D1, first of two renderers):**
- Run a second rf-chat with `RAGFLOW_BASE_URL` / `RAGFLOW_API_KEY` pointed at the lab (`rf_chat/web/app.py:32-33`), on its own loopback port.
- Go additions it needs:
  - `POST /api/v1/chats/:chat_id/completions` (fork `backward_compat.py:105`; query_seam_map G2), forwarding to the same `ChatCompletions` with `chat_id`;
  - session `user_id` for API-key callers (`_effective_session_user_id`, `chat_api.py:377,1133`; inventory #38).
- Already present in Go: `/documents/images/:image_id` and `/documents/:id/preview` (`router.go:246-249`).
- rf-chat sends both `stream: True` and `stream: False` to this route (`app.py:479-487`, proxy :1613-1629), so the non-stream fork path is required.
- Parked: `/eval/citation_feedback` and `gold_cases`. rf-chat must tolerate their absence; check this.
- Also called by rf-chat and to check against `router.go` at the start of f3: the personal-assistant clone (`GET /api/v1/chats/{base_chat_id}` then create, `app.py:3258`; Go has `GET/PUT/PATCH /chats/:chat_id`, `router.go:334-336`), the dataset document routes (notes KB, `app.py:2907-3450`).
- **Effort:** 10–18 h. **Reviews:** 1–2.

**f3b — port the fork's citation UI into the lab web (D1, second renderer):**
- Port the fork's citation, crop and evidence-jump UI into `web/`: `citation-crop-image.tsx`, `citation-utils.ts`, `document-preview/evidence-jump.ts` and the 16 `vision_*` / `canonical_image_id` files, into the lab web's chat page. Follow `web/AGENTS.md`; port only what renders fork references, never wholesale.
- Depends on f1 (served UI) and W3 (the stored and reloaded reference shape). The backend reference (W3) is the source of truth; TS types follow it.
- Frontend test of the rendering against a recorded fork reference; Playwright A5/A6 in f4.
- **Effort:** 30–50 h [I]. **Reviews:** 2, complex tier (wire crossing).

**f4 — wiring tests:** Playwright `channel=chrome` for A3 in the lab web, and A5 and A6 in both rf-chat and the lab web (D1); both halves of the wire suite. **Effort:** 8–14 h. **Reviews:** 1, regular tier.

**Risks:**
- The lab web is upstream rc1 and diverges heavily from the fork web (549 differing files). Port only the settings page (f2) and the citation rendering (f3b), never wholesale.

### W7 (g) — End-to-end acceptance run (last on the critical path)
- Run A1–A12 in one recorded session:
  - fixture: the recorded mixed document;
  - two lab users;
  - restart and revocation steps;
  - L14 probes before and after, plus the A1 fault-injection step (stop one forwarder, observe the named error,
    restart it, re-probe); the forwarders stay up afterwards (D2).
- Write the acceptance report, the ledger checkpoint and the register entries.
- **Effort:** 10–18 h, plus **contingency for defects found in acceptance: 10–20 h**. **Reviews:** 1, regular tier (report).

## 3. Parking list (explicitly out of the critical path)

| Item | Reason |
|---|---|
| RC-19 (`api_utils.py:54` json.dumps patch) | Parked by the operator on 2026-10-18; resume steps are in its register entry. |
| W5: Q3 retrieval refusals | Not on the TCM path (prompt_config off); cheap after W1. |
| Q1-e report still DRAFT (`q1e_report.md:1`) | Documentation of a gate that already passed; no behaviour change. |
| Full matrix on criteria_4 | Run R (25 of 82) passed under criteria_4; a full rerun is evidence work, not a blocker. |
| TCM latency re-measurement after remedy B | Performance evidence. Re-measure opportunistically during W7. |
| RC-2 / RC-3 (silent image encode / `id2image` failures) | Retrieval already passes. Recommend a register note only; optionally a WARNING-log lab fix later (2–4 h). |
| RC-8 (1024 placeholder) | Already fixed in the lab under PB-3 remedy B (`vision_sidecar/test_prodbug_index_writers.py:479` `B11PlaceholderTests`). Only the production carry-over remains in the register. |
| https model endpoints at query time (general) | **Not parked in part:** https for the single cloud chat host is part of W1. General https endpoints (other providers) are out. |
| Detached generation and reconnect relay (inventory #24/#45/#66, rf-chat `STREAMING.md`) | Cancel on disconnect as a recorded lab deviation. Detached generation is out. |
| `citation_feedback`, `eval/citation_feedback`, `gold_cases`, `evaluation`, `coverage`, `symbol_maps` | Not needed to show vision working. rf-chat must degrade gracefully. |
| Q1-e-style record/replay oracle for chat | Budget; see D3. |
| `use_kg`, SQL/field_map, web search, reasoning, TTS on fork chats | Not in TCM's config; refused by name (A11). |
| Fork chats on the OpenAI-compatible, chatbot and chat-channel surfaces | Not needed by either acceptance UI (rf-chat calls only `/chats/:id/completions`); each keeps a named `fork_profile_chat` refusal in its caller (W0 route table). Agent canvases keep `ErrForkRetrieval`. |

## 4. Total estimate, critical path, session splits

| Item | Low h | High h | Reviews |
|---|---|---|---|
| W0 design and contracts (incl. route table) | 9 | 16 | 2 |
| W1 Q3 egress and models | 8 | 14 | 1–2 |
| W2a read inventory | 4 | 8 | 1 (in W0/W2 design) |
| W2b sidecar answer mode | 24 | 40 | 2 |
| W2c gateway shapes | 10 | 20 | 2 |
| W2d Go seam and pool (incl. caller refusals) | 17 | 30 | 2 |
| W3 citations, persistence, reload, recheck, RC-1 | 12 | 20 | 2 |
| W4 streaming | 8 | 14 | 1–2 |
| W6 f1 UI serving | 3 | 6 | 1 |
| W6 f2 dataset UI | 16 | 28 | 2 |
| W6 f3 rf-chat wiring | 10 | 18 | 1–2 |
| W6 f3b fork citation UI in `web/` (D1) | 30 | 50 | 2 |
| W6 f4 wiring tests (both UIs) | 8 | 14 | 1 |
| W7 acceptance | 10 | 18 | 1 |
| Contingency (acceptance defects) | 10 | 20 | — |
| **Total** | **179** | **316** | |

**Why the range is wide:** the size of the W2a inventory (number of new shapes), how many vendored chat-path surprises appear under isolation, the f3b port's size, and the number of review rounds at the cap.

**Lean option:** f2 limited to chunk method plus vision toggles only. This saves about 8–14 h [I], so about **171–302 h** with contingency. (v1's "refuse the non-stream fork chat" is dropped: rf-chat sends `stream: False`, review r1 #9.)

**Critical path:** W0 → W1 → W2a → W2b ∥ W2c → W2d → W3 → W4 → W6 f3 ∥ f3b → W6 f4 (chat half) → W7.
- Parallel lane: W6 f1 → f2 → f4 (dataset half), any time after W0. f3b's scaffolding can start after f1 against a
  recorded fork reference; its acceptance waits for W3.
- Sequencing constraint: `vision_sidecar` is live-mounted, so W2b merges must avoid running ingestion tasks.

**Session splits** (each ends with a handover document in `docs/develop/audits/vision_critical_path_20261018/`):

| Session | Scope | Handover document |
|---|---|---|
| S1 | W0 design, review; W1 egress and models live; L14 probes | `handover_s1_design_egress.md` |
| S2 | W2a inventory, W2b sidecar answer mode and `ANSWER.md` | `handover_s2_answer_mode.md` |
| S3 | W2c gateway shapes, W2d Go seam, W4 streaming with W3's stream-path save (one stream-loop rewrite) | `handover_s3_go_chat_stream.md` |
| S4 | W3 persistence, recheck, RC-1 plus register | `handover_s4_citations.md` |
| S5 (parallel lane) | W6 f1, f2 and dataset-half wire tests | `handover_s5_frontend_datasets.md` |
| S6 | W6 f3 rf-chat wiring, f4 chat half (rf-chat) | `handover_s6_chat_ui.md` |
| S6b (parallel lane after S5 and S4) | W6 f3b fork citation UI in `web/`, f4 chat half (lab web) | `handover_s6b_web_citations.md` |
| S7 | W7 acceptance run, report, ledger, register | `acceptance_report.md` |

## 5. Operator decisions (resolved 2026-10-18, `decisions.md`)

| id | Decision | Where it lands in v2 |
|---|---|---|
| D1 | Both UIs: rf-chat lab instance and the fork citation UI ported into `web/` | W6 f3 and f3b; A5, A6, A10 in both UIs; §4 total and S6b |
| D2 | OpenRouter :443 (TLS-preserving forwarder) and jina-reranker-m0 :8000 as an L14 amendment, always on; admin inherits the reach; spend cap is a recommendation | W1 (standing services, allow lists); A1 fault-injection step; W7 keeps forwarders up |
| D3 | No Q1-e-style chat oracle; live acceptance plus a structural comparison on about 10 production TCM questions | W7; answer quality is a separate gate |
| D4 | nginx lab web on 127.0.0.1 only | W6 f1 |
| D5 | Fix RC-1 in the lab with a register production fix | W3 |

Still open, resolved inside W0/W2a without operator input: the exact count of new gateway shapes; production TCM
turn latency (sets the answer timeout); answer-worker RSS (sets workers and cap, W0 sizing rule); whether rf-chat
tolerates the missing feedback and gold routes.

### Critical files for implementation
- `/home/jo/rf/ragflow_go/internal/service/chat_pipeline.go` (`AsyncChat` fork guard :256-268, `chunksFormat` :5074 for `decorateAnswer`/`chunksOnlyReference`)
- `/home/jo/rf/ragflow_go/internal/service/chat_session.go` (`ChatCompletions` :1365, stream save :1530-1540, `buildSessionPayload` :1234, `formatReferenceChunks` :1341, `structureAnswer` :2193, `updateSessionMessages` :2221, `structureAnswerWithConv` :2251, `chunksFormat` :2325)
- `/home/jo/rf/ragflow_go/internal/service/openai_chat.go` (`OpenAIChatCompletions` :342, `formatChunks` :665), `bot_completion.go` (`ChatbotCompletion` :445), `chat_channel.go` (:308)
- `/home/jo/rf/ragflow_go/internal/forkquery/worker/process.go` and `pool.go` (one-frame `exchange` :282; streaming generalisation), plus `/home/jo/rf/ragflow_go/internal/forkquery/shapes.go`, `gateway.go`, `registry.go`
- `/home/jo/rf/ragflow_go/vision_sidecar/canonical_query.py` (machinery to reuse) and `/home/jo/rf/ragflow_go/vision_sidecar/vendor/api/db/services/dialog_service.py` (`async_chat` :1157), `vision_pipeline.py` (:2814), `reference_payload.py` (:104)
- `/home/jo/rf/ragflow_go/docker/compose.go-egress.yml` (cloud-chat pattern :71-117, q1e rerank forwarder :165-193), `/home/jo/rf/ragflow_go/docker/compose.go-app.yml`, `/home/jo/rf/ragflow_go/internal/router/router.go` (:328-355), `/home/jo/rf/ragflow_go/web/src/pages/dataset/setting/index.tsx`

## 6. Change log v1 → v2

| Source | Change |
|---|---|
| D1 | W6 f3b added (30-50 h), A5/A6/A10 in both UIs, S6b, totals; v1's parking row for the fork chat UI port removed |
| D2 | Forwarders standing; A1 stopped-forwarder case is a bounded fault-injection step; W7 no longer stops them |
| D4 | Host-Vite alternative removed |
| r1 #1 (High) | = D1 above |
| r1 #2 (High) | W3 covers the reload path (`buildSessionPayload` → `formatReferenceChunks` → `formatChunks`); A6 checks fork fields on reload |
| r1 #3 (High) | W0 route table; W2d moves the refusal into the OpenAI-compatible, chatbot and chat-channel callers; A11 and parking list |
| r1 #4 (High) | W0 persistence rule and W3: store final answer and reference together; pin with final ≠ concatenated deltas |
| r1 #5 (Medium) | = D2 above |
| r1 #6 (Medium) | A6/A7: JSON value equality instead of byte equality (W0 rule) |
| r1 #7 (Medium) | W1/W2d: https parse on the answer path only (Go `modelEndpoint` stays http-only for query; Python answer mode uses `_model_endpoint(cfg, ("http","https"))`); code part moves to W2d |
| r1 #8 (Medium) | W1: rerank forwarder alias `jina-reranker-m0:8000`; added to `query.endpoints` and `answer.endpoints` |
| r1 #9 (Medium) | Lean option no longer refuses non-stream; A5 covers non-stream via rf-chat |
| r1 #10 (Medium, suspected) | W0 sizing rule: one answer worker, cap from W2a measurement |
| r1 #11 (Low) | A7 reworded to observable checks |
| r1 #12 (Low) | = D4 above |
| r1 #13 (Low) | Six `ErrForkChat` tests, not four |
| r1 #14 (Low) | W3 facts corrected (non-stream formatter is `chat_session.go:2325`; `structureAnswer` passes through) |
| main agent | W6 f3 lists the other rf-chat routes to check (clone, notes KB documents) |

## 7. Review round 2 changes (cap reached)

| Finding | Change | Regression or pre-existing |
|---|---|---|
| r2 #1 (Medium) | Route table splits Chatbot (refused in caller) from Agent bot (unchanged, `ErrForkRetrieval`); A11 and parking row follow | regression introduced by v2, fixed |
| r2 #2 (Medium) | W1 enrolls production's rerank key unchanged and mounts `/run/secrets/rerank-model-api-key`; reranked retrieval in W1 verification; answer mode reads both keys | pre-existing gap in v1, made blocking by the r1 #8 fix |
| r2 #3 (Low) | W0 recheck outcome and A9: named error instead of the final event; deltas cannot be recalled | pre-existing in v1 |
| r2 #4 (Low) | W3 stream-path save designed in W0 with W4 and implemented in S3 | pre-existing in v1 |
| main agent | A2 lists real dialog columns; `vision_grounding_*` are `llm_setting` keys (production schema read 2026-10-18). Note: `llm_setting.answer_faithfulness_check` is true in production, so each turn makes an extra model call (spend) | v1 fact error |

Remaining risk (operator decides): the lossy reference formatters and the stream-delta save are defects in the
current code, scheduled in W3/W4, not yet fixed; answer-worker RSS, gateway-shape count and production turn latency
are open measurements (W2a).
