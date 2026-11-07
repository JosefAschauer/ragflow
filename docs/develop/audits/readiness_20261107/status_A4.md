# Readiness status A4: fork_parity_inventory.md lines 305-482 (Table 2, sections 2a-2d)

Audited 2026-11-07, lab = /home/jo/rf/ragflow_go (spike/go-qdrant-rc1). Read-only. "Called" = the lab web (`web/src`) or rf-chat
(`/home/jo/rf/rf-chat`) issues the request from live code (a hook or service that no component uses does not count).
Router evidence is `internal/router/router.go` (R) and `internal/router/agent_routes.go` (AR).

Two cross-cutting facts:
- The 2c `/v1/backward_compat/*` prefix is the script's guess. The fork mounts that blueprint at `/api/v1`
  (`ragflow_p1/api/apps/backward_compat.py:20-45`), so the real fork paths are e.g. `POST /api/v1/chats/<id>/completions`.
- `Plan_v2` section 3 parked `citation_feedback`, `gold_cases`, `evaluation`, `coverage` ("rf-chat must degrade gracefully",
  `audits/vision_critical_path_20261018/plan_v2.md:264`). Parked is not dropped: the operator named both features in the inventory
  ("Gold-set evaluation", "Dataset-gap finding", `fork_parity_inventory.md:483+`), so they stay MISSING, not N/A.

## 2a. Fork-only routes

| Row ref | Feature | Status | Evidence (file:line) | Size | Work if not done |
|---|---|---|---|---|---|
| 2a-1 | GET /api/v1/symbol_maps | DONE-VERIFIED | R:346 -> `internal/handler/symbol_maps.go:65`; test `internal/handler/symbol_maps_test.go:26`, `router_test.go:363`; ledger `go_migration_execution.md:216-225` (live: seven names) | - | - |
| 2a-2 | POST /datasets/{id}/coverage (corpus-gap probe job) | MISSING | no route in R; vendored `rag/utils/corpus_coverage.py` is not invoked by any Go path (inventory 483+ "route/job runner and UI not ported"); web has no corpus-gaps tab, D24 slice C "corpus coverage" deferred by name (`go_migration_execution.md:209-211`); neither web nor rf-chat calls it | L | Go route + job store + new sidecar mode running corpus_coverage/symbol_lexicon, plus the Corpus-gaps web tab |
| 2a-3 | GET /datasets/{id}/coverage (read probe result) | MISSING | as 2a-2 | S | read side of 2a-2 (counted separately; ships with 2a-2) |
| 2a-4 | GET /datasets/{id}/gold_cases | MISSING | no route in R; rf-chat calls it (`rf-chat/rf_chat/web/app.py:1369`) and degrades to `history_status: incomplete` on error (:1371-1372, :1393); `vision_sidecar/manifest.json` vendors gold_set_service.py but nothing invokes it ("not wired", inventory 483+) | M | Go route + managed/captured gold store (port `gold_set_service.py` 214 lines, JSONL journal under logs/) |
| 2a-5 | PUT /datasets/{id}/gold_cases (CRUD) | MISSING | as 2a-4; not called by web or rf-chat | S | write side of 2a-4 |
| 2a-6 | POST /datasets/{id}/evaluation (retrieval-gold run job) | MISSING | no route in R; no web/rf-chat caller; fork `evaluation_api.py` 469 lines | L | job runner over the lab's fork retrieval (`internal/forkquery`), scoring port, result store |
| 2a-7 | GET /datasets/{id}/evaluation | MISSING | as 2a-6 | S | read side of 2a-6 |
| 2a-8 | GET /datasets/{id}/abstain_eval (inv #140) | MISSING | no route in R; fork `abstain_eval_service.py` 151 lines; no caller | M | port the read-only A/B service + route |
| 2a-9 | POST /chats/{chat}/sessions/{sid}/messages/{msg}/citation_feedback (inv #87, #97) | MISSING | no route in R (chats group R:314-331 ends at `/feedback`); lab web has no citation chips; not called by rf-chat | S | thin route over the 2a-10 journal |
| 2a-10 | POST /eval/citation_feedback (direct, `accessible` gate, inv #43) | MISSING | no route; rf-chat calls it (`app.py:1298`) and returns the error to the UI; fork `eval_feedback_service.py` 244 lines (fsync file + dir, inv #111) | M | Go journal writer (fsync), accessible-dataset gate, route |

## 2b. Python-tree routes with no matched Go path

| Row ref | Feature | Status | Evidence (file:line) | Size | Work if not done |
|---|---|---|---|---|---|
| 2b-1a | GraphRAG run / trace / pause / delete (`/datasets/{id}/index?type=graph`, `DELETE /{id}/graph-type`) | MISSING | no GraphRAG build in Go or sidecar (`vision_sidecar/canonical_plan.py` has only a comment on graphrag; `internal/forksettings/graphrag.go` is settings only); route replaced by scheduler contract `GET /datasets/{id}/compilation/status` (R:361); web `runIndex`/`traceIndex` are dead exports (`web/src/services/knowledge-service.ts:372-376`, no caller) but `useUnBindTask` -> `DELETE /datasets/{id}/{type}` is wired to `GenerateLogButton` in the GraphRAG form (`web/src/hooks/use-dataset-generate.ts:161`, `web/src/components/generate-log-button.tsx:47`); inventory "Unclear" 5; lab safeguard D6 (no paid graph build) | XL | port or sidecar-host GraphRAG general/light (extraction, resolution, community reports), checkpoint/pause, a trigger route; hides the dead button if dropped |
| 2b-1b | RAPTOR run / trace (`?type=raptor`) | REFUSED | `vision_sidecar/canonical_plan.py:403-404` ("raptor" stage), `internal/ingestion/forkrun/runner.go:199-202` (`ErrNotAdmitted`); `audits/go_raptor_20261008/raptor_map.md` item 9: production has 0 raptor tasks and 0 raptor points | XL | port the UMAP/GMM RAPTOR run; low value because production never ran it (decide: drop) |
| 2b-1c | mindmap run / trace | N/A | upstream Go compile pipeline builds mindmaps (`internal/ingestion/component/knowledge_compiler/mindmap`) and reports through `GET /datasets/{id}/compilation/status` (R:361, `internal/handler/compilation_status_test.go`); web has no manual trigger (`use-knowledge-request.ts:912-925` rejects by design) | - | - |
| 2b-1d | visual_graph run / trace / pause (`?type=visual_graph`, inv #51, #77) | PARTIAL | build exists: `internal/ingestion/forkindex/visualgraph.go`, `vision_sidecar/canonical_vg.py` (`fork-vg.v1`), sweep `ingestor.visual_graph_sweep`; deployed flag off 2026-11-06 (`go_migration_execution.md:412-440`); TCM build armed 2026-11-06 17:25, acceptance pending (`audits/vision_critical_path_20261018/artifact_enrichment/p5/vg_flag_on/units5_7_tcm.md`); no manual run/trace/cancel/delete route (`p5/vg_followup_enumeration.md:336` item 10 still open) | M | record the no-route decision or add cancel/trace routes; finish TCM build acceptance |
| 2b-2 | GET/PUT/DELETE /datasets/{id}/tags (tag-set management) | N/A | no caller: `useFetchTagList`, `useRenameTag`, `useDeleteTag` are defined (`web/src/hooks/use-knowledge-request.ts:1096,1152,1169`) but no component uses them; `GET /datasets/tags/aggregation` (R:352) is the one used (chunk tag editor); tag table UI deferred by name (D24 slice C). Reopen if production uses tag KBs | - | - |
| 2b-3 | navigation: `GET /navigation/search`, `POST/DELETE /navigation`, `DELETE /navigation/{name}` | N/A | web calls only `GET /navigation` and `GET /navigation/{name}/children` (R:374-375; keywords query is read in `internal/handler/dataset_artifact.go`); `deleteNav`/`deleteNavNode` have no caller (`web/src/services/dataset-nav-service.ts:33-36`) | - | - |
| 2b-4a | `DELETE /datasets/{id}/artifacts`, `DELETE /artifacts/structure` | N/A | only dead hooks call them (`useClearWiki` `use-knowledge-request.ts:881`, `deleteArtifactsStructure` `knowledge-service.ts:575`); Go has the GET/HEAD/PUT variants (R:364-371) | - | - |
| 2b-4b | `HEAD /datasets/{id}/skills` (and HEAD artifacts) | DONE-UNVERIFIED | R:364 (artifacts), R:378 (skills); the inventory note "GET variants only" is stale; no HEAD-specific test found | - | add a HEAD pin (S) if wanted |
| 2b-5 | provider verbs: `PUT .../models`, `POST .../models/{name}`, `PATCH .../instances/{inst}`, `DELETE .../models/{name}` (inv #25, #27, #31) | N/A | the lab web uses verbs Go serves: instance edit = PUT (R:560, `web/src/services/llm-service.ts` `updateProviderInstance: put`), model patch = PATCH (R:563), add = POST models (R:564), delete = DELETE models with body (R:565); `editInstanceModel` (PUT .../models) is defined but no component uses it (`use-llm-request.tsx:470`); fork `POST .../models/{name}` is chat-to-model, which Go serves as `POST /chat/to-model` (R:571). Semantics of the full-sync (#25) are not reproduced; upstream provider layer applies (inventory Unclear 9) | - | - |
| 2b-6a | POST /llm/aimlapi/authorize/start | MISSING | no route in R; web calls it from the AIMLAPI provider dialog (`web/src/hooks/use-aimlapi-authorize.ts:137`, `.../instance-card/aimlapi-get-key-button.tsx:44`); `aimlapi` is in `conf/llm_factories.json`; convenience only (the key can be pasted) | M | port the RFC 8628 device-grant start/poll (fork `aimlapi_api.py` 198 lines) with server-side device-code store |
| 2b-6b | POST /llm/aimlapi/authorize/poll | MISSING | as 2b-6a | S | poll half of 2b-6a |
| 2b-7 | GET /system/gaussdb/status, /system/oceanbase/status | N/A | lab engine is Qdrant; no web or rf-chat caller (`web/src` has no such URL) | - | - |

## 2c. Raw script list, grouped by module

Rows covered by 2a/2b (coverage, evaluation/gold_cases, citation_feedback, symbol_maps, dataset index/navigation/tags/artifacts/skills, providers, aimlapi, system status, backward_compat run/trace graphrag/raptor) are not repeated; they follow 2a-x and 2b-x.

| Row ref | Feature | Status | Evidence (file:line) | Size | Work if not done |
|---|---|---|---|---|---|
| 2c-B1 | backward_compat `POST /chats/<id>/completions` (1 row); rf-chat's main call | MISSING | no `:chat_id/completions` in R (chats group R:314-331; only `POST /chat/completions` R:335); rf-chat calls it (`rf-chat/rf_chat/web/app.py:487,1629,1800`); operator decision Q2 2026-10-08 "add rf-chat's route" (`go_migration_execution.md:1014`); plan_v2 f3 (`plan_v2.md:222`); the ledger says rf-chat-go is not built yet (`go_migration_execution.md:562-563`) | S | register `POST /chats/:chat_id/completions` forwarding to `ChatSessionHandler.ChatCompletions` with `chat_id` injected, stream and non-stream; handler test |
| 2c-B2 | backward_compat openai/agent aliases: `chats_openai/<id>/chat/completions`, `agents_openai/<id>/chat/completions`, `agents/<id>/completions` (3 rows) | N/A | deprecated aliases; new paths exist: `POST /openai/:chat_id/chat/completions` (R:341), `POST /agents/chat/completions` (AR:95); no web/rf-chat caller. Fork chats on the OpenAI surface carry a named `fork_profile_chat` refusal (`plan_v2.md:267`) | - | - |
| 2c-B3 | backward_compat `PUT chats/<id>/sessions/<sid>`, `PUT datasets/<id>/documents/<doc>`, `PUT .../chunks/<chunk>` (3 rows) | N/A | PUT->PATCH aliases; Go serves PATCH (R:328, R:405, R:414); rf-chat defines a PUT proxy but nothing calls it (`rf-chat/frontend/src/api.ts` has no session PUT; its backend rename uses PATCH, `app.py:404`) | - | - |
| 2c-B4 | backward_compat `GET datasets/<id>/knowledge_graph` | PARTIAL | `GET /datasets/:id/graph` exists (R:355, `internal/handler/dataset.go:829`) but reads with a `kb_id`+`knowledge_graph_kwd` filter, which the Qdrant `Search` refuses (`internal/engine/qdrant/docengine.go:362-366`: only a lone `doc_id` filter); no test; no KG exists in the lab anyway | S | return the empty graph for datasets with no KG instead of an engine error |
| 2c-B5 | backward_compat `DELETE datasets/<id>/knowledge_graph` | MISSING | no DELETE in R (only R:355 GET); called by the lab web: `web/src/pages/dataset/knowledge-graph/use-delete-graph.ts:7` -> `knowledge-service.ts:341` | M | route + delete of KG rows; the Qdrant engine admits delete-by-id only (`go_migration_execution.md`/L17), so it needs a filter-delete path or a sidecar call |
| 2c-B6 | backward_compat `GET document/get/<id>`, `GET document/download/<id>` (2 rows) | N/A | legacy aliases of `GET /documents/:id/preview` (R:231) and `/agents/attachments/:id/download` (R:238); not called | - | - |
| 2c-B7 | backward_compat `file/*` (11 rows: list, get, create, upload, upload_info, convert, mv, rename, rm, root/parent/all_parent folder) | N/A | legacy aliases of `/files` (R:442-452) and `/documents/upload` (R:304); web uses the new family (`web/src/utils/api.ts` files/move etc.) | - | - |
| 2c-B8 | backward_compat `POST sessions/related_questions` | N/A | alias of `POST /chat/recommendation` (R:337); not called | - | - |
| 2c-C | `/v1/canvas_app/*` (26 rows: set, rm, list, get, completion, debug, rerun, reset, sessions, getsse, versions, templates, prompts, input_form, download, upload, test_db_connect, trace, setting, cancel) | N/A | legacy canvas API; web and Go use `/api/v1/agents*` (AR:43-96, R:605) and `/tasks/:session_id/cancel` (R:608); no caller of `/v1/canvas_app` (grep `web/src`, rf-chat) | - | - |
| 2c-D1 | agents CRUD, sessions (list/create/get/delete), versions, logs/<msg>, reset, component debug and input-form (about 20 rows) | DONE-VERIFIED | AR:48-81; `internal/router/agent_routes_test.go:39` (route table), handler tests `agent_test.go`, `agent_version_test.go`, `agent_logs_test.go`, `agent_pipeline_debug_test.go`. Route presence and upstream behaviour only; fork agent changes are outside this table | - | - |
| 2c-D2 | agents webhook (DELETE/GET/HEAD/PATCH/POST/PUT), webhook/test (6 methods), webhook/logs | DONE-VERIFIED | AR:82-87,106 (`registerAnyMethod`); `agent_routes_test.go:78`, `internal/handler/agent_webhook_test.go`, `agent_webhook_security_test.go`, `agent_webhook_trace_test.go` | - | - |
| 2c-D3 | agents `GET /prompts`, `GET /download` | DONE-VERIFIED | AR:44,59; `internal/handler/agent_download_test.go`; Prompts referenced by a handler test | - | - |
| 2c-D4 | agents `GET /tags`, `PUT /<id>/tags`, `GET /templates`, `GET /attachments/<id>/preview` | DONE-UNVERIFIED | AR:43,45,55,60; `UpdateAgentTags` is referenced by one test, the other three handlers have no named test | - | add pins (S) |
| 2c-D5 | agents `POST /chat/completions`, `POST /test_db_connection` | DONE-VERIFIED | AR:95-96 (Go path is `test-db-connection`; web calls the same, `web/src/utils/api.ts:356`); handler tests for `AgentChatCompletions` and `TestDBConnection` | - | - |
| 2c-D6 | agents `POST /rerun` | N/A | no Go route; no caller (the rerun button only logs, `web/src/pages/dataflow-result/components/rerun-button/index.tsx:18`) | - | - |
| 2c-E1 | memory messages `DELETE/PUT /messages/<memory>:<message>`, `GET .../content` (3 rows) | DONE-VERIFIED | R:515-517 route `/:memory_message`, parsed by `parseMemoryMessagePath` (`internal/handler/memory.go:641,675`); test `internal/handler/memory_message_test.go`; web builds `memory:message` paths (`web/src/utils/api.ts` deleteMemoryMessage) | - | - |
| 2c-E2 | `POST /tasks/<id>/cancel` | DONE-VERIFIED | AR:112-117 registered at R:608 (parameter is a session id); `internal/service/agent_cancel_test.go` | - | - |
| 2c-E3 | `PATCH /tasks/<id>` (`action: stop`) | N/A | web uses only POST cancel (`web/src/utils/api.ts:364,389`); no other caller | - | - |

## 2d. Behaviour deltas on routes that exist in Go

| Row ref | Feature | Status | Evidence (file:line) | Size | Work if not done |
|---|---|---|---|---|---|
| 2d-1 | POST /datasets/search, /datasets/{id}/search (inv #164b: highlight, doc_ids, symbol_domains) | REFUSED | both paths exist (R:386-387) but fork-profile datasets answer `ErrForkRetrieval` ("retrieved through POST /api/v1/retrieval", `internal/dao/fork_profile.go:423`); pinned by `TestRetrievalRoutesAnswerTheForkRefusal` (`internal/handler/searchbot_fork_test.go:121`); the fork's own `/retrieval` is served (R:196-199). The lab web retrieval test calls `/datasets/search` (`web/src/utils/api.ts:269`), so it is refused for fork datasets | M | route fork-profile datasets to the forkquery path from these handlers, or point the web retrieval test at `/retrieval` |
| 2d-2a | chat `prior_reference` (inv #17) | DONE-VERIFIED | `vision_sidecar/canonical_answer.py:611-612`; `vision_sidecar/test_canonical_answer.py:786`; paid non-stream turn 200 recorded (`go_migration_execution.md:306`) | - | - |
| 2d-2b | SSE keepalive and idle (silence) bound (inv #45, #66) | DONE-VERIFIED | `internal/service/chat_fork_stream.go:18-23,38-42` (keepalive, silence bound inv-199a); `chat_fork_silence_test.go`, `chat_fork_stream_test.go`. Applies to `POST /chat/completions` (R:335) only | - | - |
| 2d-2c | detached generation + queue relay (inv #24) | N/A | operator-parked, recorded lab deviation: cancel on disconnect, detached generation out (`plan_v2.md:263`); `TestForkDisconnectWritesNothing` (`chat_fork_stream_test.go:317`) pins the deviation | - | - |
| 2d-2d | session create honours `user_id` for API/beta-token callers (`_effective_session_user_id`, inv #38; rf-chat depends on it) | MISSING | `internal/service/chat_session.go:266` always stores the authenticated user (`UserID: &userID`), ignoring a body `user_id`; only the list filter exists (`internal/handler/chat_session.go:138`); rf-chat sends `user_id` on create (`app.py:1535`) and relies on per-user isolation; fork `chat_api.py:425-448` | S | honour body `user_id` only when the caller authenticated by API/beta token; pin both branches |
| 2d-3 | dataset create/update/get ParserConfig fork fields (22+ vision keys, symbol_domain, ocr, artifact_enrichment_*, visual_graph_*, graphrag/raptor fields, `chunk_token_num ge=0`, `ext`, unbounded `rerank_candidates_count`, tenant_* pair) | DONE-VERIFIED | Go ports `internal/forksettings/*` (`golden_test.go`, `ports_test.go`, `create_test.go`), `internal/service/dataset/fork_routes_integration_test.go`, validator worker `vision_sidecar/canonical_validate.py`; D24 slice A deployed with live saves (`go_migration_execution.md:214-232`); F-SET-4 deployed (`:177`, `:511`) | - | - |
| 2d-4 | document routes: reset keys, `ocr_override`, per-doc `enable_vision_rag`, config deep copy, metadata locking, `artifact_enrichment_version` in the list payload (inv #144) | PARTIAL | PATCH side done: `internal/forksettings/document.go`, `reset_config_test.go`, `document_patch_rc67_test.go`, `internal/service/document/fork_document_update.go`; the list payload has no `artifact_enrichment_version` (appears only in `forkrun/enrichment.go:159` and labdata columns); web does not read it | S | add the field to the document list DTO; pin |
| 2d-5 | chunk routes: vision availability on switch/update/remove, sparse attach, text-to-vision sync (inv #167, #168, #12) | REFUSED | Qdrant engine refuses content writes and ordered/matched lists by name (`unsupported ...`, `internal/engine/qdrant/docengine.go:355-366`, L17 `go_lab_rebase_prompt.md:749-764`); chunk service has no vision-availability code (`internal/service/chunk/chunk.go` has no vision reference); chunk add/update/list therefore fail on fork-profile datasets | L | sidecar-backed chunk list/add/update with vision-point and sparse sync (needs gateway admission), or record that lab chunk editing is out |
| 2d-6 | admin create-user `copy_default_models` (inv #37) | PARTIAL | `internal/admin/service.go:241,1303-1316` sets the tenant defaults from config (`withConfiguredDefaultModels`); no copy of the admin's provider instances and no `copy_default_models` flag (grep finds none) | S | copy the admin's model rows/instances when the flag is true (default true) |

## Tally

Rows: 49 (2a 10, 2b 12, 2c 18 group rows, 2d 9). Rows already covered by 2a/2b are not repeated in 2c.

By status:
- DONE-VERIFIED: 10
- DONE-UNVERIFIED: 2
- PARTIAL: 4 (2b-1d, 2c-B4, 2d-4, 2d-6)
- REFUSED: 3 (2b-1b, 2d-1, 2d-5)
- MISSING: 15
- N/A: 15

By size (rows not DONE-VERIFIED and not N/A; the 2 DONE-UNVERIFIED rows carry no size):
- S: 10
- M: 7
- L: 3 (2a-2 coverage probe, 2a-6 evaluation run, 2d-5 chunk routes)
- XL: 2 (2b-1a GraphRAG, 2b-1b RAPTOR)

Binding for the operator, regardless of size: 2c-B1 (rf-chat's `POST /chats/:id/completions`) and 2d-2d (session `user_id`) are
both S and block rf-chat against the lab.
