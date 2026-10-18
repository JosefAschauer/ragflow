# Vision critical path: scope and effort estimate (plan v1)

Repository `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`, 2026-10-18. Read-only planning. Suggested save path: `docs/develop/audits/vision_critical_path_20261018/plan_v1.md`. Inferences are marked [I].

## 0. Summary

- **What is missing.** Retrieval works. The rest of the critical path is:
  - live models (Q3);
  - fork chat through the sidecar (Q2), with citation persistence and streaming;
  - a frontend the lab can actually serve.
- **Effort.**
  - Full plan: about **140–250 h** including contingency.
  - Lean plan: about **115–195 h** (see §4).
- **Biggest item.** The fork's `async_chat` runs from `vendor/api/db/services/dialog_service.py:1157` to 3703, about 2,550 lines, and pulls in `vision_pipeline.py` (5,957 lines), `follow_up.py` and `citation_attribution.py`. It cannot be ported to Go. RFC `rfc_go_vision_seam.md:17,25,29` also forbids Go replacing Python answer construction and citation attribution. Q2 is therefore a new sidecar answer mode, with Go as the only writer of history.
- **The brief is wrong about rerank.** It says rerank is "already done". Outside the Q1-e oracle window the api reaches only `model-egress:18080` → `jina-hf-runtime:8080`:
  - `docker/compose.go-egress.yml:42-69`;
  - lab conf `fork_sidecar.query.endpoints: ["model-egress:18080"]` (`/home/jo/rf/config_go/service_conf.go-lab.yaml:87`).

  The jina-reranker-m0 forwarder `q1e-rerank-egress` exists only under `profiles: ["q1e"]` (`compose.go-egress.yml:165-193`) and is removed after each window (:120-133). Live TCM chat therefore needs **two** new standing egress destinations from the api: OpenRouter and the reranker.
- **The lab has no UI.** There is no web service in `docker/compose.go-app.yml`, and the api, admin and ingestor publish no ports. "Frontend in scope" has no deployment target yet (§5, decision D4).
- **The lab web lacks the fork's vision UI.** `web/` is upstream rc1. `diff -rq web/src ../ragflow_p1/web/src` reports 549 differences. The fork's vision and citation UI (`citation-crop-image.tsx`, `citation-utils.ts`, `document-preview/evidence-jump.ts`, vision fields in `dataset/setting/python/form-schema.ts`, 16 files carrying `vision_*` or `canonical_image_id`) is absent from the lab web. rf-chat (`/home/jo/rf/rf-chat`, its own repo) already renders fork citations, but it calls `POST /api/v1/chats/{chat_id}/completions`, which Go does not register (`internal/router/router.go:328-355`).

## 1. Target definition: "vision works fully in the Go lab"

This is derived from RFC :37 (working-stack acceptance), RFC :35 (full product gate: UI controls, rf-chat rendering, saved and reloaded references) and the operator's frontend requirement. Stop rule (RFC :51): a stub or mock-model answer never counts.

| # | Acceptance item | Concrete check |
|---|---|---|
| A1 | Egress is bounded | The L14 probe script runs from the api container. Reachable: `model-egress:18080`, the rerank forwarder, and `openrouter.ai:443` through the cloud forwarder's static IP. Blocked: every production IP, host gateway, published port and other internet host. With the forwarders stopped, a chat answers a named model error and never an empty answer. |
| A2 | Lab models are exactly production's | A JSON diff between the lab dialog row and the production TCM dialog row (`7e44d1a3…`, read-only SELECT) is empty for `llm_id`, `llm_setting`, `prompt_config`, `rerank_id`, `vision_grounding_id` and `vision_grounding_enabled`. The lab model instance for `qwen/qwen3-vl-235b-a22b-instruct@def@OpenAI-API-Compatible` has base_url `https://openrouter.ai/api/v1`, max_tokens 262144, is_tools false. The api log shows real OpenRouter calls (response ids) and no request to `chat-stub`. |
| A3 | Fork dataset create and edit from the lab UI | In the browser: create a fork dataset with a chunk method and vision settings (vision on, collection settings). `GET /api/v1/datasets/:id` returns the fork profile and config. A page reload shows the same values. A value the backend refuses (Gate F refusal) appears in the form with the backend's text. |
| A4 | Ingestion of a recorded mixed document | A native plus scanned PDF fixture is uploaded and parsed from the UI. It produces chunks and vision points in `qdrant-go` and objects in the lab MinIO. A mutation audit is recorded (counts and ids). |
| A5 | Streaming chat answer over fork datasets | `POST /api/v1/chat/completions` (stream) on the TCM-equivalent dialog: SSE deltas, then one final event with a reference carrying the fork fields (`canonical_image_id`, `display_positions`, `vision_scope`, `vision_hit`, `members`, `group_display_*`, `turn_state`). The api log shows the answer worker's frames and the grounding batches (`vision_grounding_parallel_batches` 6). The same flow is repeated through rf-chat (D1). |
| A6 | Exact citations persist and reload | The persisted `conversation.reference[-1]` is byte-equal to the worker's terminal reference, which is `sanitize_reference_for_persistence` output (`reference_payload.py:104`; `dialog_service.py:3355,3555,4562`). `GET /chats/:id/sessions/:sid` returns the same bytes. Turn 2 sends `prior_reference = reference[-1]` (fork `chat_api.py:1664-1671`). Citation crops render through `/api/v1/documents/images/:image_id` (`router.go:249`). |
| A7 | Restart | Restart the api container. Completed sessions reload byte-equal and a new turn works. A turn in flight during the restart ends with a named error, with no partial reference stored. |
| A8 | Cancel and delete | A client disconnect mid-stream ends the worker call (worker killed and replaced, logged). Ingestion cancel and rerun of the fixture document succeed. After the document is deleted, a chat cannot cite it: the gateway refuses it as out of scope and no stale chunk appears. |
| A9 | Two users and revocation | User B on user A's private chat gets "no authorization" (`chat_session.go:1421-1422`). B as a Team member on a Team dataset may chat. Revoking B's membership mid-run makes the terminal recheck reject the answer, which is not persisted (RFC :29). Repeated over a direct API token. |
| A10 | Frontend wiring | Both halves of the frontend↔backend wire suite are green for the dataset slice and the chat slice. A Playwright `channel=chrome` run is recorded for A3, A5 and A6 in the UI. |
| A11 | Named refusals | Features not served on the chat path are refused by name before any model call: `use_kg`, the SQL/field_map path, web search, reasoning/deep research, keyword, cross_languages, toc_enhance, auto meta filter. Never a silent skip. |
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
  - the new L-invariant text (L14 amendment, new L entry for Q2).
- **Touches (impact-checked):**
  - `ChatPipelineService.AsyncChat` (`internal/service/chat_pipeline.go:212-269`, fork guard at :256-268); callers via `ChatSessionService.ChatCompletions` (`chat_session.go:1365`), `OpenAIChatService`, chatbot completions, `chat_channel.go`;
  - `dao.ErrForkChat` (`internal/dao/fork_profile.go:383-385`) and its 4 refusal tests (`chat_fork_test.go` and others);
  - `internal/forkquery/{registry,gateway,shapes}.go`;
  - `internal/forkquery/worker/{pool,process}.go`;
  - `cmd/fork_retrieval.go`.
- **Effort:** 8–14 h. **Reviews:** 2 rounds, complex tier. Range driven by the size of the read inventory (W2a).

### W1 (a) — Q3 egress and live models for the api (critical path)
- **Infra:**
  - Cloud forwarder for the api, modelled on `chat-cloud-egress` (`compose.go-egress.yml:71-117`): TLS end to end; `extra_hosts: ["openrouter.ai:<static ip>"]` on the **api** service; key mounted at `/run/secrets/chat-model-api-key` (already allowlisted in `canonical_bootstrap.py:140`; `decodeChatKey` keeps the key out of frames, `internal/ingestion/forkrun/chatmodel.go:231-253`).
  - A **standing** rerank forwarder `jina-reranker-m0:8000` joined to the api, plus a lab rerank instance base_url pointing at it.
  - Note: admin shares the api's network namespace (`compose.go-app.yml`, `network_mode: service:api`; L14 :402-404) and inherits this reach.
- **Go:**
  - allow https for the cloud chat host only, in query and answer endpoint validation: `RefuseModelEndpoint` (`internal/forkquery/route/answers.go:214`) and `ForkEndpoint` config (`internal/server/config/fork_sidecar_config.go:73,97,432`);
  - mirror index mode's `_model_endpoint(cfg, ("http","https"))` (`canonical_index.py:885`) for the new mode.
- **Data:** with a lab DB backup first, enroll the OpenAI-API-Compatible instance with the exact production model id. Create or align the lab TCM dialog to production's `llm_setting` and `prompt_config` (A2).
- **Fork behaviour to reproduce:**
  - `LLMBundle` chat and image2text construction from frame config (as in `canonical_index.py:716-772`);
  - `_resolve_grounder_model` in `vision_pipeline.py`, which reads `TenantLLMService.get_model_config`, `LLMService.query` and `split_model_name_and_factory`.
- **Risks:**
  - OpenRouter's edge resolves to multiple IPs; the raw TCP forwarder targets the hostname, which is fine, but the probes must be re-run;
  - token spend on a 235B VLM with `vision_grounding_topk` 25 [I: tens of cents per turn];
  - L14 needs an amendment for two new destination classes (D2).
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
- Config `fork_sidecar.answer.{workers,queue,timeout,max_rss_mib,endpoints}`; startup in a new `cmd/fork_answer.go` (listed in `build.sh`).
- Update L30's text (the "Gate Q2 (lab refusal fork_profile_chat)" sentence, `go_lab_rebase_prompt.md:1529-1537`) and the four `refusingChatGuard` tests.
- **Effort:** 16–28 h. **Reviews:** 2, complex tier.

**Risks and open questions for W2:**
- `vision_pipeline` may hit vendored code paths that open sockets or Redis outside the allow list. The isolation hook denies them, so they surface as named failures, good, but they need inventory loops.
- Memory: the answer worker holds the query worker's imports (about 1.5 GiB RSS, QUERY.md) plus `dialog_service`, `vision_pipeline` and image handling. The api `mem_limit` is 12 g (`compose.go-app.yml:20`) [I: budget 2 answer workers at about 3 GiB].
- Turn latency: the deadline must cover grounding (`vision_grounding_max_completion_tokens` 4096, 6 parallel batches). Measure the production TCM turn time read-only from production logs before fixing the timeout [I: 2–6 min].
- **Detached generation.** The fork persists even after a client disconnects (`chat_api.py` `_generate_and_persist`, parity inventory #24/#45/#66). Go's `ChatCompletions` skips persistence when `ctx.Err() != nil` (`chat_session.go:1539,1695`). Proposal: cancel on disconnect as a recorded lab deviation; detached generation parked (§3).

### W3 (c) — Grounding and citation persistence, reload, terminal recheck (critical path)

**Go bugs this must avoid, found in the code:**
- Non-stream path: `structureAnswerWithConv` → `chunksFormat` (`chat_session.go:2263`; `chat_pipeline.go:5074-5096`) rebuilds every chunk as a fixed 14-key map. It would drop `canonical_image_id`, `display_positions`, `vision_scope`, `vision_hit`, `members`, `group_display_*` and `turn_state` (parity inventory #92, #94, #97, #98, #135, #157).
- Stream path: the final event already passes `result.Reference` raw (:1610), but `structureAnswer` (:2193-2219) rebuilds `refMap`.

**Builds:**
- For fork chats, the worker's terminal reference is stored and returned **verbatim**, never through `chunksFormat`. Store via `ConversationHistoryUpdate{Reference, AppendReference}` (:2241).
- Turn N+1 frame carries `prior_reference = reference[-1]` after the fork's filter of empty entries (`chat_api.py:1664-1671`), and `messages` as Go stores them.
- Terminal recheck before persisting (RFC :29): delegation not revoked, membership still valid, every cited `chunk_id` / `doc_id` inside the delegated datasets and documents, model and settings snapshot unchanged.
- Fork `structure_answer` semantics for which reference updates persist (`conversation_service.py:225-233`).

**RC-1 (in scope, small):** `insert_citations` (`rag/nlp/search.py:1685`, `list(set(...))[:4]`) runs on the chat path (`dialog_service.py:3165`, :4553). The worker's cleared environment gives a random hash seed per worker, so citation choice varies between runs. Proposal: a lab fix (stable order), plus a register entry with its production fix (D5).

**Effort:** 10–16 h. **Reviews:** 2, complex tier (wire contract).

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
- A lab web container: nginx with `docker/nginx/ragflow.conf.golang` adapted, proxying `/api` to `ragflow-api:9380` and `/api/v1/admin` to `:9381`, published on `127.0.0.1` only. Or a host Vite dev server against the api bridge IP (D4).
- **Effort:** 3–6 h. **Reviews:** 1, regular tier.

**f2 — fork dataset create and edit in the lab web:**
- The backend serves fork-shaped `POST /api/v1/datasets` and `PUT /datasets/:id` in fork-settings mode (`internal/handler/dataset.go:249-254,436-441` → `DatasetService.CreateForkDataset` / `UpdateForkDataset`, `internal/service/dataset/fork_routes.go:164`). The lab web's Go variant sends upstream shapes, which is why it is refused (ledger `go_migration_execution.md:252-253`).
- Port the fork dataset settings form (`ragflow_p1/web/src/pages/dataset/setting/python/form-schema.ts` 11.4K, `configuration/common-item.tsx`, `hooks/parser-config-utils.ts`, `chunk-method-dialog`) into the lab web's dataset setting dispatcher (`web/src/pages/dataset/setting/index.tsx`, `BackendVariant`). Follow `web/AGENTS.md`.
- Backend `ParserConfig` / `forksettings` is the source of truth; the Zod schema follows it.
- Both halves of the wire suite: Go golden of accepted and refused bodies, plus a frontend test of the payloads it sends.
- **Effort:** 16–28 h. **Reviews:** 2, complex tier (wire crossing).

**f3 — chat UI with citations: rf-chat lab instance (recommended, D1):**
- Run a second rf-chat with `RAGFLOW_BASE_URL` / `RAGFLOW_API_KEY` pointed at the lab (`rf_chat/web/app.py:32-33`), on its own loopback port.
- Go additions it needs:
  - `POST /api/v1/chats/:chat_id/completions` (fork `backward_compat.py:105`; query_seam_map G2), forwarding to the same `ChatCompletions` with `chat_id`;
  - session `user_id` for API-key callers (`_effective_session_user_id`, `chat_api.py:377,1133`; inventory #38).
- Already present in Go: `/documents/images/:image_id` and `/documents/:id/preview` (`router.go:246-249`).
- Parked: `/eval/citation_feedback` and `gold_cases`. rf-chat must tolerate their absence; check this.
- **Effort:** 10–18 h. **Reviews:** 1–2.
- Alternative (port the fork chat citation UI into the lab web): 30–50 h [I].

**f4 — wiring tests:** Playwright `channel=chrome` for A3, A5 and A6 in rf-chat and the lab web; both halves of the wire suite. **Effort:** 6–12 h. **Reviews:** 1, regular tier.

**Risks:**
- The lab web is upstream rc1 and diverges heavily from the fork web. Port only the settings page, never wholesale.
- The upstream lab web chat page will still render fork answers with upstream citation rendering (no crops, no group members). That is acceptable only if D1 makes rf-chat the acceptance renderer.

### W7 (g) — End-to-end acceptance run (last on the critical path)
- Run A1–A12 in one recorded session:
  - fixture: the recorded mixed document;
  - two lab users;
  - restart and revocation steps;
  - L14 probes before and after;
  - stop the forwarders afterwards.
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
| Porting the fork chat UI into the lab web | Replaced by rf-chat (D1). |
| `use_kg`, SQL/field_map, web search, reasoning, TTS on fork chats | Not in TCM's config; refused by name (A11). |

## 4. Total estimate, critical path, session splits

| Item | Low h | High h | Reviews |
|---|---|---|---|
| W0 design and contracts | 8 | 14 | 2 |
| W1 Q3 egress and models | 8 | 14 | 1–2 |
| W2a read inventory | 4 | 8 | 1 (in W0/W2 design) |
| W2b sidecar answer mode | 24 | 40 | 2 |
| W2c gateway shapes | 10 | 20 | 2 |
| W2d Go seam and pool | 16 | 28 | 2 |
| W3 citations, persistence, recheck, RC-1 | 10 | 16 | 2 |
| W4 streaming | 8 | 14 | 1–2 |
| W6 f1 UI serving | 3 | 6 | 1 |
| W6 f2 dataset UI | 16 | 28 | 2 |
| W6 f3 rf-chat wiring | 10 | 18 | 1–2 |
| W6 f4 wiring tests | 6 | 12 | 1 |
| W7 acceptance | 10 | 18 | 1 |
| Contingency (acceptance defects) | 10 | 20 | — |
| **Total** | **143** | **256** | |

**Why the range is wide:** the size of the W2a inventory (number of new shapes), how many vendored chat-path surprises appear under isolation, and the number of review rounds at the cap.

**Lean option:** f2 limited to chunk method plus vision toggles only, and the non-stream fork chat refused by name. This saves about 15–30 h. It is still about **115–195 h** with contingency [I].

**Critical path:** W0 → W1 → W2a → W2b ∥ W2c → W2d → W3 → W4 → W6 f3 → W6 f4 (chat half) → W7.
- Parallel lane: W6 f1 → f2 → f4 (dataset half), any time after W0.
- Sequencing constraint: `vision_sidecar` is live-mounted, so W2b merges must avoid running ingestion tasks.

**Session splits** (each ends with a handover document in `docs/develop/audits/vision_critical_path_20261018/`):

| Session | Scope | Handover document |
|---|---|---|
| S1 | W0 design, review; W1 egress and models live; L14 probes | `handover_s1_design_egress.md` |
| S2 | W2a inventory, W2b sidecar answer mode and `ANSWER.md` | `handover_s2_answer_mode.md` |
| S3 | W2c gateway shapes, W2d Go seam, W4 streaming | `handover_s3_go_chat_stream.md` |
| S4 | W3 persistence, recheck, RC-1 plus register | `handover_s4_citations.md` |
| S5 (parallel lane) | W6 f1, f2 and dataset-half wire tests | `handover_s5_frontend_datasets.md` |
| S6 | W6 f3 rf-chat wiring, f4 chat half | `handover_s6_chat_ui.md` |
| S7 | W7 acceptance run, report, ledger, register | `acceptance_report.md` |

## 5. Contradictions and unknowns needing an operator decision

1. **D1 — Chat UI target.**
   - Option A: rf-chat lab instance. Needs the Go alias `POST /api/v1/chats/:chat_id/completions` (upstream deletes it by design; query_seam_map G2) and API-key `user_id` sessions. 10–18 h.
   - Option B: port the fork's citation UI into the lab web. 30–50 h [I].
   - **Recommendation:** rf-chat as the acceptance renderer for citations. The lab web is used for datasets and basic chat only.
2. **D2 — Egress: two new standing destinations from the api, plus spend.** This contradicts the brief's "rerank already done": rerank reach exists only in the q1e window (`compose.go-egress.yml:165-193`; lab conf :87). The destinations are OpenRouter `:443` (TLS-preserving forwarder, `extra_hosts` on the api, so admin inherits it too) and `jina-reranker-m0:8000`.
   - **Recommendation:** approve both as an L14 amendment. Forwarders run only during work sessions and are stopped afterwards. Set an OpenRouter spend cap on the key.
3. **D3 — Parity depth for chat.**
   - **Recommendation:** no record/replay oracle like Q1-e (that took about 6 days for retrieval). Instead:
     - live acceptance with the real models (A1–A12);
     - a structural comparison on about 10 production TCM questions: reference field set, cited ids in scope, grounding batch counts versus production logs (read-only);
     - real-model answer quality treated as a separate gate (RFC :35).
4. **D4 — How the lab UI is served.** The lab currently publishes no ports.
   - **Recommendation:** an nginx lab web container published on `127.0.0.1` only (reproducible across restarts, needed for A7), recorded as a topology amendment.
   - Alternative: a host Vite dev server against the api's bridge IP, with no compose change but less durable.
5. **D5 — RC-1 on the chat path.** Fix it in the lab (stable citation order) with a register production fix, or keep fork behaviour and accept run-to-run citation variance.
   - **Recommendation:** fix it (small, inside W3). Otherwise rerun and restart comparisons cannot assert exact citations, and it is the same defect class as PB-2.

Also unknown, resolved inside W0/W2a without operator input: the exact count of new gateway shapes; production TCM turn latency (sets the answer timeout); answer-worker RSS; whether rf-chat tolerates the missing feedback and gold routes.

### Critical files for implementation
- `/home/jo/rf/ragflow_go/internal/service/chat_pipeline.go` (`AsyncChat` fork guard :256-268, `chunksFormat` :5074)
- `/home/jo/rf/ragflow_go/internal/service/chat_session.go` (`ChatCompletions` :1365, `structureAnswer` :2193, `structureAnswerWithConv` :2251, `updateSessionMessages` :2221)
- `/home/jo/rf/ragflow_go/internal/forkquery/worker/process.go` and `pool.go` (one-frame `exchange` :282; streaming generalisation), plus `/home/jo/rf/ragflow_go/internal/forkquery/shapes.go`, `gateway.go`, `registry.go`
- `/home/jo/rf/ragflow_go/vision_sidecar/canonical_query.py` (machinery to reuse) and `/home/jo/rf/ragflow_go/vision_sidecar/vendor/api/db/services/dialog_service.py` (`async_chat` :1157), `vision_pipeline.py` (:2814), `reference_payload.py` (:104)
- `/home/jo/rf/ragflow_go/docker/compose.go-egress.yml` (cloud-chat pattern :71-117, q1e rerank forwarder :165-193), `/home/jo/rf/ragflow_go/docker/compose.go-app.yml`, `/home/jo/rf/ragflow_go/internal/router/router.go` (:328-355), `/home/jo/rf/ragflow_go/web/src/pages/dataset/setting/index.tsx`
