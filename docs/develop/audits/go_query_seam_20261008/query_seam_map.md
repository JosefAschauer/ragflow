# Query seam map (research for the L11 "retrieval / query seam" gate)

Read-only research, 2026-10-08. Anchors are `path:line`. `P1:` = `/home/jo/rf/ragflow_p1` (production fork, HEAD 2d3c63ea4); `go:` = `/home/jo/rf/ragflow_go` (branch spike/go-qdrant-rc1); `vendor:` = `go:vision_sidecar/vendor` (manifest `source_head` 3ce39fb; the manifest lists `dialog_service.py`, `search.py`, `qdrant_conn.py`, `vision_pipeline.py`, `follow_up.py`, `citation_attribution.py`, `answer_faithfulness.py`, `section_evidence.py`, `rerank_model.py`, `vision_retrieval_model.py`, `generator.py` and their unit tests, so the whole fork query stack is already vendored). Production evidence is SELECT-only on `rf-mysql-1` (db `rag_flow`) and GET-only on production Qdrant `localhost:6333`; lab evidence is SELECT-only on `ragflow-go-stack-mysql-go-1` (db `ragflow_go`). No model, store write, container action or live query was made. Credentials were read from config files / container files into shell variables and never printed or written here.

Only this file was written.

## Summary

1. The RFC already decided the owner: Python (the copied fork) owns "retrieval fusion, reranking, grounding, answer construction, and final citation/reference attribution"; Go validates the terminal event and persists the answer/reference exactly (`go:docs/develop/rfc_go_vision_seam.md:17,29`). The Gate D ruling repeats it: "Retrieval goes through the Python query seam in the RFC, not `DocEngine.Search`" (`go:docs/develop/go_migration_execution.md:22`). A transport draft exists (`go:spikes/visioncontract/query-stream.v1.schema.json`) but is a proposal; nothing is implemented and the sidecar has no query mode (modes are `canonical`, `index`, `plan`: `go:vision_sidecar/canonical_bootstrap.py:148`).
2. Today a fork-profile dataset in the lab cannot be queried at all: the Qdrant `DocEngine.Search` refuses every ranked or matched request with `ErrUnsupported` (`go:internal/engine/qdrant/docengine.go:319-324`), and Go's chat, `/retrieval`, dataset search, searchbot, Dify, agent-retrieval and TOC-enhance paths all end in `docEngine.Search`. The lab has 0 chats and no rerank model, grounding VLM or cloud chat model (section 3.5); it can encode text and vision queries through the jina runtime.
3. The fork query path is two retrieval branches (Qdrant dense text, optional vision late-interaction + SPLADE page sparse), unweighted-or-configured RRF, one post-fusion cross-encoder rerank blended with RRF (alpha), then a long LLM/VLM-heavy answer pipeline inside `async_chat` (2,548 lines, `P1:api/db/services/dialog_service.py:1157-3704`): follow-up planner, selection modes, section routing, region-budget VLM grounding, answer, citation finalization, faithfulness check, saved `turn_state` reference.
4. Production uses almost exactly one shape: vision-enabled chat dialogs with jina-reranker-m0, Qwen3-VL/Gemini grounding, structured citation attribution OFF, faithfulness ON (7 of the 9 active vision dialogs set it explicitly; the toggle defaults to ON). 7 dialogs hold 318 of 352 conversations; the single "TCM" dialog holds 180. Search apps: 0 rows. Agent canvases with a Retrieval component: 5, none edited in 90 days. `toc_enhance`, `use_kg`, `keyword`, `reasoning`, web search, metadata filter: all off or unset on every active dialog.
5. The natural Go insertion points exist: `chatPipelineRunner.AsyncChat` (`go:internal/service/chat_session.go:58-60`) returns a channel of `AsyncChatResult` that mirrors the fork's yielded dicts (`go:internal/service/chat_pipeline.go:89-105`), and `nlp.NewRetrievalService` is constructed at five sites (section 3.4).
6. Five facts that change the plan are in sections 7 and the final list: the lab cannot reach the reranker or any VLM (L14 egress is one destination, `jina-hf-runtime:8080`); `text_lexical` is not queried when an embedding model is present (production queries dense + token `sparse` instead, and the lab cannot index that vector); `vector_similarity_weight` is inert on Qdrant; ANN indices built separately differ; the fork's own `/chats/<id>/completions` route used by rf-chat does not exist in Go.

---

## 1. What the RFC and the ledger already decided

| Decision | Quote / anchor |
| --- | --- |
| Python owns the mixed query | "During the mixed-query trial Python would own retrieval fusion, reranking, grounding, answer construction, and final citation/reference attribution; Go would persist the terminal answer/reference without rewriting its evidence." `go:docs/develop/rfc_go_vision_seam.md:17`. "Go must not replace Python citation attribution or retrieval fusion in this seam." `:25` |
| Query and stream contract | "Go issues a short-lived, scoped delegation after current user and dataset authorization. It carries allowed ordered datasets, authorization epoch, immutable model/settings snapshot, candidate access and budgets, prior turns/reference/follow-up state, object capabilities and cancellation. Python may return a sequenced stream with one terminal answer/reference and explicit side-effect intents, including visual-graph harvest. Go rechecks revocation, membership, cited chunk scope and snapshot identity before accepting the terminal event; it stores the reference exactly and keeps one history writer. ... A supplied dataset ID alone conveys no authority." `:29` |
| Transport drafts are proposals | `:21`; schema `go:spikes/visioncontract/query-stream.v1.schema.json` (request fields: delegation, generation, question, candidate_access, snapshot (settings, models, sha256), history (prior_turns, prior_reference, follow_up_state), source_objects, cancel_token, side_effect_policy; events: delta, terminal, cancelled, error, with `sequence`, `snapshot_sha256`, one terminal with answer + reference + side_effect_intents). Ownership table: `go:spikes/visioncontract/OWNERSHIP.md:26-29`. |
| Gate D engine route C | "Retrieval goes through the Python query seam in the RFC, not `DocEngine.Search`." `go:docs/develop/go_migration_execution.md:22`. L17: "Refused with `ErrUnsupported`: ... retrieval search (query seam, later gate)" `go:docs/develop/go_lab_rebase_prompt.md:407`. |
| Working-stack acceptance | Query/answer streaming must "persist and reload exact canonical evidence, and pass cancel/rerun, delete, restart and two-user authorization checks through the public API and direct backend"; a test-model smoke "may satisfy only the transport/plumbing portion; real-model behavior and the complete Phase 6 parity matrix remain separate gates." `go:docs/develop/rfc_go_vision_seam.md:37` |
| Stop conditions | Stop Go-primary if "saved citations/rf-chat behavior cannot be preserved", authorization can be bypassed, or a single applier cannot be enforced. `:51` |
| Fail closed until admitted | Vision, TOC, RAPTOR, structure compile each in their own gate (`go:docs/develop/go_migration_execution.md:30-33`); vision (Gate V) and TOC (Gate T) are done on the write side, RAPTOR refused (Gate R, ledger `:121-135`), "Next: structure compile (L11 order)". "retrieval of vision points (query-seam gate)" is listed as not yet done (ledger `:198-201`, "Retrieval and the query/stream seam" `:245`). |
| Operator constraints that bind the seam | L11 (full fork parity, sidecar side when necessary) `go:docs/develop/go_lab_rebase_prompt.md:238`; L14 model egress = single destination raw TCP forwarder to `jina-hf-runtime:8080` `:295`; L15/L26 gateway pattern (Go-validated mutations, credential-free model configs resolved by Go) `:315`, `:731-830`; L18 fork configuration lives in fork-owned tables `:438`; L22 sidecar is a local child process of the Go ingestor with an endpoint allowlist `:544`; operator rule 2026-10-07: cloud chat is wired but "never used to build test products (later allowed for grounding and chat tests)" (ledger `:22`). |
| Inventory placement | `go:docs/develop/fork_parity_inventory.md:19-20`: "There is no query-time (retrieval/chat/grounding/citation) transport yet, so every `sidecar` placement in the retrieval / chat-answer / citation layers is a decision that still needs a transport, not a statement of current wiring." Chat streaming plumbing, auth, persistence, settings storage = `go-port`; vision fusion, rerank, grounding, citation attribution, symbol lexicon, follow-up = `sidecar`. |

Open items the documents leave:
- The transport is not settled: canonical JSON/numeric representation, auth and object capabilities, error codes, replay/sequence rules, cancellation, validation in both languages (RFC `:21`).
- Who reads Qdrant, SQL, Redis and MinIO for the query path (the sidecar denies SQL/Redis and replaces `docStoreConn` by `Closed()`: `go:vision_sidecar/canonical_bootstrap.py:271-288,362-372,414`).
- Whether the non-chat retrieval routes (`/retrieval`, `/datasets/search`, searchbots) are in the first gate or only the chat stream.
- Visual-graph harvest side effect (`emit_intent`) and the Go-only `chats/.../citation_feedback` and gold/coverage routes.
- Oracle design for retrieval; the D6 precedent (read-only production export, ledger `:42-44`) covers ingestion only.

---

## 2. The fork query path (P1)

### 2.1 Entry points

| Route (P1) | Anchor | Path | Evidence of use |
| --- | --- | --- | --- |
| `POST /api/v1/chat/completions` (+ deprecated `POST /api/v1/chats/<chat_id>/completions`, forwards to the same function) | `P1:api/apps/restful_apis/chat_api.py:1597`; `P1:api/apps/backward_compat.py:105-120` | `session_completion` -> `async_chat` (stream) or `rag_agent` (non-stream) | web UI `completionUrl` (`P1:web/src/utils/api.ts:333`); rf-chat posts to `/api/v1/chats/{chat_id}/completions` (`rf-chat/rf_chat/web/app.py:487,1629,1800`) |
| `POST /api/v1/datasets/search`, `POST /api/v1/datasets/<id>/search` | `P1:api/apps/restful_apis/dataset_api.py:521,547` -> `P1:api/apps/services/dataset_api_service.py:1709,2110` | retrieval test (Dealer.retrieval + optional TOC/KG/children) | web `retrievalTest` (`api.ts:274`) |
| `POST /api/v1/retrieval` | `P1:api/apps/restful_apis/chunk_api.py:389-590` | SDK/API retrieval; `rerank_id`, `toc_enhance`, `use_kg`, `cross_languages`, `keyword`, `meta_data_filter`, `metadata_condition`, `include_knowledge_compilation`, `highlight`, `knn_top_k`, `knn_num_candidates`, `rerank_candidates_count`. Does NOT pass any `vision_*` or `rerank_blend_alpha` argument, so the vision branch runs on KB defaults whenever the KB has vision enabled (`search.py:2504`). | rf-chat / SDK / evaluation |
| `POST /api/v1/openai/<chat_id>/chat/completions` | `P1:api/apps/restful_apis/openai_api.py:243,325,342` | `async_chat` | none seen |
| `POST /api/v1/searches/<id>/completions` | `P1:api/apps/restful_apis/search_api.py:200-238` | `async_ask` (`dialog_service.py:4420`) | 0 rows in `search` |
| `POST /api/v1/searchbots/{ask,retrieval_test,related_questions,mindmap}`, `/chatbots/<id>/completions`, `/agentbots/<id>/completions` | `P1:api/apps/restful_apis/bot_api.py:70,171,310,350,495,560` | share-link bots | no evidence |
| `POST /api/v1/agents/chat/completions` + Retrieval tool | `P1:api/apps/restful_apis/agent_api.py:1460`; `P1:agent/tools/retrieval.py:183-225` | retrieval + toc + children + KG | 5 canvases contain a Retrieval component, none updated in the last 90 days |
| `POST /api/v1/dify/retrieval` | `P1:api/apps/restful_apis/dify_retrieval_api.py:111,270-287` | retrieval + children + KG | no evidence |
| `POST /api/v1/chats/<id>/sessions/<sid>/messages/<mid>/citation_feedback`, `POST /api/v1/eval/citation_feedback`, `GET/PUT /datasets/<id>/gold_cases`, `/datasets/<id>/evaluation`, `/datasets/<id>/abstain_eval`, `/datasets/<id>/coverage`, `/symbol_maps` | `P1:api/apps/restful_apis/chat_api.py:1373,1412`; `evaluation_api.py:373-453`; `coverage_api.py:204-263` | evaluation / corpus-gap / citation feedback | rf-chat uses `eval/citation_feedback` and `gold_cases` |
| Deep-research / `rag_agent` | `P1:api/db/services/dialog_service.py:4763` | reasoning level != 0 -> agentic harness; else `async_chat` | `reasoning` false on all 22 dialogs |

Streaming shell (`chat_api.py`): `_generate_and_persist` runs detached and persists in `finally` (`:1757-1790`); the response only relays a queue (`:1796-1805`); `_relay_sse_with_keepalive` emits `: keepalive` frames and bounds silence by `LLM_TIMEOUT_SECONDS*(1+GROUNDING_MAX_CALLS)` (`:108-145`, inv 66/76y); `prior_reference` is the last stored `conv.reference` (`:1662-1671`, inv 17); `_extract_visible_answer` strips internal markers from the final (`:1743,1752`); `legacy` mode re-accumulates the answer and `<think>` markers (`:1704-1748`).

### 2.2 Dealer / Qdrant search (the retrieval core)

Call chain: `async_chat` -> `Dealer.retrieval` (`P1:rag/nlp/search.py:2397-2722`) -> `Dealer.search` (`:1417-1616`) -> `QdrantConnection.search` (`P1:rag/utils/qdrant_conn.py:1328-1541`).

- Text branch (Qdrant). `Dealer.search` builds a `MatchTextExpr` (`qryr.question`, `min_match=0.3`, symbol aliases `:1495-1496`) and, with an embedding model, a `MatchDenseExpr` from `get_vector` (`:1527`, `get_vector` `:1218`). The Qdrant connection ignores the text expression for ranking when a dense expression exists: it runs `_search_points` = pure dense `query_points(using="dense", score_threshold=similarity)` (`qdrant_conn.py:1421-1448,580-595`). Only when the embedding model `supports_sparse()` is a hybrid dense + `sparse` RRF prefetch run (`search.py:1540-1548`; `qdrant_conn.py:601-639`, server-side `Fusion.RRF`). The deterministic `text_lexical` sparse vector is queried only when `emb_mdl is None` (`search.py:1497-1513`). Production runs the hybrid branch: its running config has `qdrant.sparse_model: 'token'` (`ragflow_test:/ragflow/conf/service_conf.yaml`, `sparse_vocab_size 4294967296`), and `get_sparse_embedding_model()` is enabled for `token`/`builtin` when the engine is Qdrant (`P1:rag/utils/sparse_vector.py:37,86-106`), so `supports_sparse()` is true, the query gets a token-sparse vector and `backend_ranked=True` (the post-fusion `similarity_threshold` is then not applied, `search.py:2572`; the dense prefetch still carries `score_threshold`, `qdrant_conn.py:622`). Point coverage of the model `sparse` vector is partial: in a 2,000-point scroll sample it is non-empty on 44/44 (`119fa2d4`) and 144/144 (`476a19c4`) points but only 145/1,353 (`415b04a6`, the TCM dataset), 21/191 (`44a6b434`) and 8/141 (`fb3d6b9e`); `text_lexical` is non-empty on the sampled points. The lab's index mode refuses to run with that config (`go:vision_sidecar/canonical_index.py:509-514`, `BoundaryError("qdrant_sparse_config")`), so lab-ingested points carry an empty `sparse` ("the model sparse vector is empty, as on the fork's live path", `go:docs/develop/audits/go_applier_20261003/d6-first-live-run.md:22-23`); a query sidecar must run with `sparse_model: token` to behave as production. The `FusionExpr("weighted_sum", ... "0.05,0.95")` at `:1550,1559` is only read for `topn` by the Qdrant connection (`qdrant_conn.py:1422`).
- Candidate window: `RERANK_LIMIT` = `rerank_candidates_count` (dialog column, default 64) else `top`/`top_k` with a reranker else `max(30, ceil(64/page_size)*page_size)` (`search.py:2449-2462`); `knn_top_k` = `dialog.top_k` (1024 in all prod dialogs), `knn_num_candidates` 2048 (`:2429-2430,2475-2476`). Empty result retries with `min_match=0.1` and `similarity` 0.17 (`:1567-1585`). Availability filter `available_int=1`; GROUP and navigation points excluded store-side (`:2478`, inv 157/160). Deleted docs pruned via MySQL (`_prune_deleted_chunks` `:1271`).
- Score/threshold: on Qdrant `sim = _score` plus rank-feature (pagerank/tag) (`search.py:2518-2523`, `qdrant_conn.py:909-928`); `post_threshold = similarity_threshold` unless the result is `backend_ranked` (sparse/hybrid) or `vector_similarity_weight <= 0` (`:2572`). `vector_similarity_weight` therefore does not enter Qdrant ranking; it matters for Infinity fusion and for `insert_citations` weights (`dialog_service.py:3170-3171`).
- Vision branch: `_resolve_vision_context` (`search.py:424-459`) - only on Qdrant, only KBs with `enable_vision_rag`, requires a single `vision_retrieval_id` and consistent sparse settings across the selected KBs, else "Skip Vision RAG" with a warning (inv 2 says a vision failure must surface; here a mismatch silently drops the branch). `_vision_branch_candidates` (`:486-616`): `encode_visual_query` (model call) -> `MatchMultiVectorExpr` over `vision_late` with prefetch on `vision_dense`, `vision_topk` (parser_config default 20), `vision_candidate_k` (128), optional `score_threshold`, quantization `rescore`/`oversampling=2.0`, 3-stage global vector only if `vision_search_stages>=3` and toolkit available (prod: stages 2, so off); optional SPLADE page-sparse search (`vision_sparse_topk`, default 24, model `sentence_transformers`/`naver/splade-v3-distilbert`); `vision_context_only_b` excluded; `_expand_visual_neighbors` (`:618`).
- `_apply_vision_branch` (`:2255-2395`): optional vision rerank (`vision_rerank_mdl`, `vision_rerank_min_relative` default 0.85; `_rerank_vision_candidates` `:711`), then patch grounding `_ground_page_candidates` (`:791`; IoU on stored patch vectors via `retrieve_vision_vectors` `qdrant_conn.py:1194`; `vision_grounding_enabled` default True, `vision_grounding_topk` default 12), then `_weighted_rrf_candidates` (`:1132-1216`): weights from `vision_rrf_weights` ("text,sparse,vision"; unset = 1/3 each), `vision_rrf_k` 60; candidate keys per page/region/GROUP (`_candidate_key` `:157`); hydration of non-text hits from the text collection (`_fetch_text_chunks_by_ids` `:884`, `_hydrate_non_text_candidate` `:904`).
- Rerank: post-fusion `_rerank_candidates_post_fusion` (`:1916-2227`): window = caller `rerank_window` else `max(page_size*5, 50)` (`:2641-2655`, no 200 cap, inv F11); blend `alpha*CE_norm + (1-alpha)*RRF_norm`, alpha = `rerank_blend_alpha` else 0.7 when vision fusion ran, 1.0 for text-only (`_default_blend_alpha` `:1903`, `:2666-2679`); a multimodal reranker (`supports_multimodal()`, jina-reranker-m0) scores vision candidates with stored images loaded from object storage via `score_multimodal` (`:2054,2098`), a text reranker scores OCR text via `similarity` (`:2146`). `RERANK_TOKEN_LIMIT_MODE=passthrough` (`P1:rag/llm/rerank_model.py:67`).
- Page: `begin = global_offset % RERANK_LIMIT`, `page_candidates = fused[begin:end]` (`search.py:2581-2687`), `annotate_group_displays` (`:1055`), `doc_aggs` by count (`:2698-2718`).
- Post-retrieval helpers: `retrieval_by_toc` (`search.py:2816-2884`; filter-only `{doc_id, toc_kwd:"toc"}` search, then LLM `relevant_chunks_with_toc` `generator.py:2083`, fetches missing chunks by id); `retrieval_by_children` (`:2886`, parent substitution via `mom_id`); `settings.kg_retriever.retrieval` (GraphRAG; KG chunk inserted first).

Qdrant collections in production (GET): one tenant text collection `ragflow_<tenant>` with 572,929 points, vector `dense` 2048-d cosine, sparse vectors `sparse` and `text_lexical`; eight per-dataset `ragflow_<tenant>_<kb>_vision` collections (2,968 / 60,561 / 11,440 / 25,332 / 1,134 / 70 / 81 / 3,626 points) with multivectors `vision_dense` and `vision_late` (128-d cosine) and sparse `sparse`; two `ragflow_doc_meta_*` collections (169 and 0 points). No legacy tenant-wide `ragflow_<tenant>_vision` collection exists any more (inv 4: code kept, data migrated).

### 2.3 The chat pipeline around retrieval (`async_chat`)

Order, with anchors in `P1:api/db/services/dialog_service.py` (LLM/VLM/embedding calls marked [M]):
1. Model resolution `get_models` (`:522`, returns kbs, embedding, rerank, chat, tts, vision-rerank), tenant/provider config, Langfuse (`:1169-1217`).
2. `doc_ids` scope from kwargs/message, `meta_data_filter` (`apply_meta_data_filter`, [M] only for auto/semi_auto) (`:1246-1259`).
3. SQL-over-table path when KBs have `field_map` (`use_sql` `:3704`, [M]) (`:1275-1310`).
4. Toggles `load_toggle_state` (`P1:api/db/services/vision_toggles.py:60-110`): `refine_multiturn` default True, `answer_faithfulness_check` default True, `vision_grounding_enabled` default True, `conversation_memory_context_size` default 8000 (1000-32000).
5. Follow-up plan `build_follow_up_plan` (`P1:api/db/services/follow_up.py:1834`, [M] planner; modes fresh / local_expand / reuse; carries prior chunks with `max_chunks=top_n`), retrieval gate (`_compute_retrieval_gate` `:973`), `prior_reference`/`turn_state` (`follow_up.py:824`).
6. `cross_languages` [M] (`prompt_config.cross_languages`, `generator.py:1195`), `keyword` extraction [M] (`:1419`), symbol domains from `parser_config.symbol_domain` and query expansion (`vision_pipeline.py:103,185`).
7. `retriever.retrieval(...)` with `dialog.top_n` as page size, `similarity_threshold`, `vector_similarity_weight`, `top_k`, `rerank_candidates_count`, `rerank_window`, `rerank_blend_alpha`, `vision_rrf_weights/k`, `vision_topk`, `vision_sparse_topk`, `vision_candidate_k`, `vision_rerank_mdl`, `vision_rerank_min_relative`, `vision_grounding_enabled/topk` (`:1515-1542`); fallbacks: raw-questions retry when empty under refine_multiturn (`:1543-1577`), visual backfill with `prefer_vision_regions=True` when a vision KB returned no vision hit and multimodal answer or expansion is requested (`:1578-1617`), `toc_enhance` (`:1623`), children collapse (`:1628`), web search (`:1631`), KG (`:1636`).
8. Prompt evidence selection (`_select_prompt_evidence` `vision_pipeline.py:1998`, modes ranked / catalog / factual / visual, `classify_answer_shape` [M] at most once per turn `dialog_service.py:1718-1759`), section page clustering (`_section_page_cluster` `vision_pipeline.py:773`), explicit section routing inv 162 (`resolve_section_references` `P1:api/db/services/section_evidence.py:241`, outline from `DocMetadataService` doc metadata `:126-138`), continuation pull-in, follow-up retry (`:1781-1850`), `kb_prompt` budget (`generator.py:621`).
9. Multimodal grounding (Stage 1) [M, VLM] when `vision_multimodal_answer`/`_multimodal_final_answer_enabled` (`vision_pipeline.py:2147`): region-budget map-reduce (`_select_grounding_regions` `:4376`, `vision_grounding_topk`, `vision_grounding_regions_per_batch`, `vision_grounding_parallel_batches`, `vision_grounding_budget_mode`, `vision_grounding_max_completion_tokens` default 2048), grounder model `_resolve_grounder_model` (`:5475`: `vision_grounding_id` -> chat VLM -> tenant img2txt), images read from object storage, provider image-cap shrink-retry (`dialog_service.py:2380-2600`).
10. Final answer [M, chat] streamed through `_stream_with_think_delta` (`:4334`, `:3663`); `decorate_answer` (`:3072`): locator -> `[ID:N]` rewrite, legacy `insert_citations` (embedding of answer sentences, `search.py:1622`) or lexical `align_citations_to_claims`/`attribute_answer_claims` (`citation_attribution.py:931`; with `structured_citation_attribution` false only lexical alignment runs), `repair_bad_citation_formats`, R2 vocabulary + figure-binding (`evidence_contract.py`), `sanitize_reference_for_persistence`, faithfulness check [M] (`answer_faithfulness.py:127`; REJECT shows the original answer plus a notice, `answer_revision` optional), visual-graph harvest of cited evidence when the KB opts in (`:3295-3320`), saved `refs` = `chunks`, `doc_aggs`, `turn_state`, `intent`, `citation_attribution`, `evidence_allocation_trace`, `faithfulness_verdict`, `citation_vocabulary`, `figure_binding`, `multimodal_prompt_image_specs`.

### 2.4 Settings that drive each stage

| Stage | Where the knob lives | Keys |
| --- | --- | --- |
| Core retrieval | `dialog` columns | `similarity_threshold`, `vector_similarity_weight`, `top_n`, `top_k`, `rerank_id` (+`tenant_rerank_id`), `rerank_candidates_count`, `kb_ids`, `meta_data_filter`, `llm_id`/`tenant_llm_id` |
| Prompt/answer | `dialog.prompt_config` | `system`, `parameters`, `quote`, `empty_response`, `refine_multiturn`, `cross_languages`, `keyword`, `use_kg`, `toc_enhance`, `reasoning`, `tts`, `reference_metadata`, `web_search_provider`, `vision_answer_expansion` (legacy) |
| Vision/rerank/grounding | `dialog.llm_setting` | `rerank_window`, `rerank_blend_alpha`, `vision_rrf_weights`, `vision_rrf_k`, `vision_topk`, `vision_sparse_topk`, `vision_candidate_k`, `vision_rerank_id` / `tenant_vision_rerank_id`, `vision_rerank_min_relative`, `vision_grounding_enabled`, `vision_grounding_topk`, `vision_grounding_id` / `tenant_vision_grounding_id`, `vision_grounding_parallel_batches`, `vision_grounding_regions_per_batch`, `vision_grounding_budget_mode`, `vision_grounding_max_completion_tokens`, `vision_multimodal_answer`, `vision_answer_expansion`, `answer_faithfulness_check`, `structured_citation_attribution`, `citation_fallback_max`, `conversation_memory_context_size`, plus temperature/top_p/penalties |
| Dataset side | `knowledgebase.parser_config` (lab: `fork_dataset_profile.parser_config` / `.vision_settings`, L18/L26) | `enable_vision_rag`, `vision_retrieval_id`, `vision_sparse_mode`, `vision_sparse_model_id`, `vision_quantization`, `vision_topk`, `vision_candidate_k`, `vision_rrf_*`, `vision_score_threshold`, `vision_search_stages`, `vision_use_toolkit`, `vision_token_pool`, `symbol_domain`, `toc_extraction`, `visual_graph_*`, `artifact_enrichment_*`, `graphrag`, `raptor` |
| Request | JSON body / kwargs | `prior_reference`, `doc_ids`, `internet`, `reasoning`, `legacy`, `stream`, `store_history_messages`, `pass_all_history_messages`, `llm_id`, generation config, `reference_metadata` |

---

## 3. The upstream Go query path in the lab

### 3.1 Routes the lab serves (go:`internal/router/router.go`)

- Chat: `POST /api/v1/chat/completions` -> `chatSessionHandler.ChatCompletions` (`:327`); `POST /api/v1/chat/{mindmap,recommendation,audio/*}` (`:328-331`); `POST /api/v1/openai/:chat_id/chat/completions` (`:333`); sessions CRUD and `PUT .../messages/:msg_id/feedback` (`:316-322`).
- Retrieval: `POST /api/v1/retrieval` and `POST /api/v1/datasets/search`, `POST /api/v1/datasets/:id/search` -> `datasetsHandler.SearchDatasets/SearchDataset` (`:334,373-374`); search apps `POST /searches/:id/completions` (`:427`); searchbots `retrieval_test`, `related_questions`, `mindmap` (`:205-209`); chatbots/agentbots completions (`:212,216`); Dify `POST/GET /dify/retrieval` (`:737-738`); agent `POST /agents/chat/completions` (`go:internal/router/agent_routes.go:96`).
- Not registered in Go (fork has them): `POST /api/v1/chats/<chat_id>/completions` (fork backward-compat, `P1:api/apps/backward_compat.py:105`; rf-chat calls it), `POST .../messages/<msg_id>/citation_feedback`, `POST /eval/citation_feedback`, `GET/PUT /datasets/<id>/gold_cases`, `/datasets/<id>/evaluation`, `/abstain_eval`, `/datasets/<id>/coverage`, `/symbol_maps` (grep of `go:internal/router`, no match). The fork frontend and rf-chat use several of them, so a Go-served stack needs them regardless of the retrieval engine.

### 3.2 Chat pipeline

`ChatPipelineService.AsyncChat` (`go:internal/service/chat_pipeline.go:204`, 5,377 lines) is a Go port of upstream `async_chat`, phase by phase: model config (`:261`), Langfuse, `getModels` (`:302`), questions/doc_ids/attachments (`:327`), SQL retrieval (`:409`), prompt parameters (`:488`), query refinement `refine_multiturn -> cross_languages -> meta_data_filter -> keyword` (`:574`), retrieval (`:663`), LLM request (`:1023`), drive LLM + `decorateAnswer` (`:1217`, `:3109`), citations via `kbPrompt`/`citation.go`. It is injected into the session service through the interface `chatPipelineRunner.AsyncChat(...) (<-chan AsyncChatResult, error)` (`go:internal/service/chat_session.go:58-60`); `ChatSessionService.ChatCompletions` (`:1349`) calls it at `:1497` and already persists progressively (`appendAssistantToSession` per delta, `compactSessionAssistant` at the end, `:1925-1945`), which is Go's analogue of fork inv 24 ("stream pinned to its chat"). Go has no `prior_reference`/`turn_state` concept (grep: no match in `internal/service`).

Non-reasoning retrieval (`chat_pipeline.go:871-1013`): `MetadataSvc.LabelQuestion` rank feature, `nlp.NewRetrievalService(engine.Get(), dao.NewDocumentDAO()).Retrieval(...)` with `PageSize=top_n`, `KNNTopK=chat.TopK`, threshold, vector weight, `RerankCandidatesCount`, `RerankModel`, `EmbeddingModel` (`:888-912`); then `NewTOCEnhancer(...).Enhance` when `toc_enhance` (`:944`), `nlp.RetrievalByChildren` (`:962`), web search, `graph.NewPipeline(...).Retrieval` for `use_kg` (`:987-995`). Reasoning level != 0 goes to the agentic harness (`retrieveViaHarness`, `:840`; `reasoningNeedsAgenticGraph` `:2210`) - the fork's `DeepResearcher` equivalent.

Settings: Go stores `llm_setting` and `prompt_config` as free-form JSON (`go:internal/entity/chat.go:31`; `internal/service/chat.go:237,529`; no vision key is read or stripped anywhere: grep for `vision`, `rerank_blend`, `faithful` in `service/chat.go`, `handler/chat.go`, `entity/chat.go`, `service/chat_session.go` returns nothing). The dialog columns round-trip, so a fork dialog row can be created and read in the lab; nothing in Go acts on the fork-only keys.

### 3.3 Retrieval core

`nlp.RetrievalService.Retrieval` (`go:internal/service/nlp/retrieval.go:94-...`) is upstream's: defaults `KNNTopK` 1024, `KNNNumCandidates` 2048, similarity 0.2, vector weight 0.3, `RerankCandidatesCount` 64 (`:100-136`), rejects pagination with a reranker (`:143`), builds a `types.SearchRequest` with match expressions and calls `docEngine.Search`, then `Rerank`/`RerankByModel`/`RerankStandard`/`RerankInfinityFallback` (`go:internal/service/nlp/reranker.go:55-300`). It has no vision branch, no RRF across branches, no blend alpha, no rerank window, no group/navigation exclusion, no sparse model, no `text_lexical`, no symbol aliases, no multimodal rerank. Other Go readers: `toc_enhancer.go` (`{doc_id, toc_kwd:"toc"}` search at `:278-287`, second search `:553`), `nlp/datasetnav.go`, `graph` pipeline.

### 3.4 Qdrant DocEngine and what a fork-profile dataset gets

- `DocEngine.Search` serves only "one text collection, one dataset, a doc_id condition and a payload projection": any `MatchExprs`, `RankFeature`, order, several collections/datasets, or a filter other than exactly `{doc_id}` returns `ErrUnsupported` (`go:internal/engine/qdrant/docengine.go:315-345`, COVERAGE.md row `Search`; `KNNScores`, `RunSQL`, content inserts: reject). So every call listed in 3.2-3.3 fails on a fork-profile dataset: chat ends in the `**ERROR**` answer branch (`chat_pipeline.go:933-940`), TOC enhance logs a warning (`:953`) and returns nothing because the `toc_kwd` filter is refused (`toc_enhancer.go:278-287` vs `docengine.go:329`), KG search likewise.
- The connector library has the primitives the fork query needs, tested only against a fake transport plus a gated live conformance run: `QueryPoints`, `QueryHybrid`, multivector MaxSim with global/pooled prefetch, `RetrieveVisionVectors`, `GetPointsPayloads`, `ScrollPoints` (`go:internal/engine/qdrant/COVERAGE.md` vision table; `query_advanced.go`, `vision.go`). They are not wired to any Go retrieval path.
- `nlp.NewRetrievalService` is constructed at five sites (the single replacement surface for non-chat routes): `go:internal/service/chat_pipeline.go:888,3006`, `internal/service/dataset/search.go:318`, `internal/service/chunk/chunk.go:446`, `internal/agent/tool/retrieval_nlp.go:171`, `cmd/ragflow_server.go:1130` (injected into the Dify handler as `RetrievalServiceIface`, `internal/handler/dify_retrieval_handler.go:64,279`).

### 3.5 Lab state (SELECT only)

- `ragflow_go`: 24 datasets (all oracle/gate fixtures: `o1-*`, `o2-*`, `gv-toc-*`, `s*`, `diag-*`, `fork-profile-*`; the biggest holds 58 chunks), 0 chats (`dialog` empty), `fork_dataset_profile` with columns `kb_id, profile, parser_config, vision_settings`. Models in `tenant_model`: `jinaai/jina-embeddings-v4` (HuggingFace provider instance `jina-runtime`) and `lab-chat-stub` (chat stub). `jinaai/jina-embeddings-v4` has `model_type` 130 = 128 (vision retrieval, L25) | 2 (embedding), so the lab can encode text and vision queries; there is no rerank model, no grounding VLM and no cloud chat model registered. The lab Qdrant (`qdrant-go`) was not queried (no HTTP client in the container; not needed).
- Network: the sidecar and the lab reach exactly `jina-hf-runtime:8080` (`/embed`, `/pooling`, `/score` in `P1:docker/jina_runtime/server.py:372,390,430`) through the L14 forwarder; the production reranker `jina-reranker-m0` (vLLM, host port 8002) and every cloud endpoint are unreachable from the lab by design.
- Query-time models needed by production dialogs and their lab reachability: embedding (jina v4 via jina-hf-runtime: reachable), vision query encoder (same runtime: reachable), SPLADE sparse (local sentence-transformers weights, sidecar-resident if staged), rerank (vLLM jina-reranker-m0: NOT reachable), grounding VLM (qwen3-vl-235b / gemini: NOT reachable), answer chat (deepseek-V4-Pro / qwen3-vl-235b: NOT reachable, only the scripted stub), faithfulness and follow-up planner (chat model: NOT reachable).

### 3.6 Where Go differs from the fork (query side)

| Capability | Fork | Lab Go |
| --- | --- | --- |
| Qdrant text search (dense, optional sparse RRF) | `qdrant_conn.py:580-639,1328-1541` | `ErrUnsupported` (`docengine.go:319`) |
| Vision late-interaction + SPLADE page sparse + RRF + neighbor expansion + patch grounding | `search.py:486-880,1132,2255` | absent (connector primitives only) |
| Post-fusion blended rerank, multimodal rerank, rerank window | `search.py:1916-2227,2641-2679` | upstream `RerankByModel` only, text scores, no blend |
| Follow-up planner, `turn_state`, `prior_reference`, retrieval gate, reuse | `follow_up.py`, `dialog_service.py:1228-1400` | absent |
| Selection modes (ranked/catalog/factual/visual), answer-shape classifier, continuation, section routing (inv 162), outline-based groups | `vision_pipeline.py:1921-2140`, `section_evidence.py` | absent (`refine_multiturn` only) |
| VLM region-budget grounding (Stage 1), image-cap shrink-retry | `dialog_service.py:2193-3030` | absent (image attachments only, `gateImageAttachments` `chat_pipeline.go:2433`) |
| Citations: lexical alignment, vocabulary, figure binding, saved `citation_attribution`/`evidence_allocation_trace` | `citation_attribution.py`, `evidence_contract.py` | upstream `citation.go`/`decorateAnswer` (different reference payload) |
| Faithfulness check + notice | `answer_faithfulness.py` | absent |
| Symbol maps, domain expansion, answer guidance | `symbol_lexicon.py`, `vision_pipeline.py:103-185` | absent |
| Detached generation + persist, SSE keepalive, idle bound | `chat_api.py:1757-1805,108-145` | progressive persist (`chat_session.go:1925`); keepalive not checked |
| `/chats/<id>/completions`, citation feedback, gold/coverage/eval | fork routes | not registered |

---

## 4. Production usage evidence (read-only, 2026-10-08)

Method: `SELECT` on `rf-mysql-1` db `rag_flow` (tables `dialog`, `knowledgebase`, `conversation`, `search`, `api_4_conversation`, `user_canvas`, `api_token`) and GET on `localhost:6333`. "Active" = `dialog.status='1'`. Counts are rows; "vision dialog" = `llm_setting` carries the fork's vision keys (the UI writes all of them together).

### 4.1 Population

- 22 dialogs (18 active, 4 inactive), 25 datasets, 352 conversations (158 updated in the last 90 days, 70 in the last 30; newest 2026-10-05), 7 API tokens, 0 search apps, 154 `api_4_conversation` rows (newest 2026-04-22, 0 in 90 days), 6 canvases (5 agent canvases, 5 contain a Retrieval component, 0 updated in 90 days).
- Active dialogs split 9 vision / 9 plain. Conversations: vision dialogs with a reranker: 7 dialogs, 318 conversations (142 in 90 days, 1,139 stored messages); vision without reranker: 2 dialogs, 16 conversations; plain: 9 dialogs, 14 conversations, 0 in 90 days. Heaviest: "TCM" (qwen3-vl-235b, jina-m0, top_n 50, KB `415b04a6...`) 180 conversations (68 in 90 days); "test_qdrant" 64; "TCM Test grouping check" 45 (all in 90 days); "music" 29; "psychology" 12; "Tarot" 4. Four personal clones (`~p~` suffix, rf-chat) exist with 1 conversation in total.

### 4.2 Dialog columns (22 rows, 18 active)

| Setting | Values (rows) |
| --- | --- |
| `similarity_threshold` / `vector_similarity_weight` / `top_n` / `top_k` / `rerank_candidates_count` | 0.2/0.3/8/1024/64 x12; 0.2/0.3/50/1024/64 x5; 0.1/0.3/8 x2; 0.1/0.3/12 x1; 0.2/0.3/20 x1; 0.15/0.4/20 x1 (all `top_k` 1024, all candidates 64) |
| `rerank_id` | none 11 (active 10), `jinaai/jina-reranker-m0@default@VLLM` 10 (active 7), `cross-encoder/ms-marco-MiniLM-L-12-v2...` (OpenAI-API-compatible) 1 |
| `llm_id` | deepseek-V4-Pro 5, qwen/qwen3-vl-235b-a22b-instruct 5, Qwen3-8B-FP8 2, Qwen2.5-VL-3B 2, gemini-2.5-pro 1, grok-3-beta 1, grok-2-vision 1, Qwen3-14B-AWQ 2, Qwen3-VL-8B 1, llama3.2-vision 1, a bare tenant-model id 1 |
| `meta_data_filter` | null/`{}`/`{"method":"disabled"}` on all 22 (no active filter) |

### 4.3 `prompt_config` (active dialogs; none of the optional features is on)

`toc_enhance`: false 10, unset 8. `use_kg`: false 16, unset 2. `keyword`: false 18. `reasoning`: false 18. `refine_multiturn`: true 9, false 9. `cross_languages`: non-empty on 5 (`["Russian","German","English"]` x2 plus three other lists), empty or unset on 13. `quote`: true 18. `web_search_provider`: unset/"" 18. `reference_metadata`: `{"include":false}` or unset 18. `parameters`/`empty_response`/`prologue`/`tts` present on all.

### 4.4 `llm_setting` (the 9 active vision dialogs; the 9 plain dialogs carry only temperature/top_p/penalties)

| Key | Values |
| --- | --- |
| `rerank_blend_alpha` | 0.7 x9 |
| `vision_rrf_weights` | "0.25,0.10,0.65" x7, "0.2,0.2,0.6" x1, "1,1,1" x1 |
| `vision_rrf_k` / `vision_candidate_k` | 60 x9 / 128 x9 |
| `vision_topk` | 20 x6, 30 x3 |
| `vision_sparse_topk` | 24 x5, 50 x3, 10 x1 |
| `vision_rerank_min_relative` | 0.85 x5, 0.4 x4 |
| `vision_rerank_id` | empty on every dialog (no vision-specific reranker in use; jina-m0 as `rerank_id` scores both branches) |
| `vision_grounding_enabled` | true x9 |
| `vision_grounding_topk` | 12 x4, 25 x3, 30 x2 |
| `vision_grounding_id` | qwen3-vl-235b x4, gemini-2.5-pro x2 (+1 via openrouter), tenant-model id x1, empty x1 |
| `vision_grounding_regions_per_batch` / `_parallel_batches` | 1 x8, 0 x1 / 5 x4, 6 x4, 1 x1 |
| `vision_grounding_max_completion_tokens` | 2048 x4, 4096 x2 (absent on the others: default 2048) |
| `vision_multimodal_answer` | true x8, false x1 |
| `vision_answer_expansion` | false x9 |
| `answer_faithfulness_check` | true x7, false x2 (the 9 plain dialogs inherit the code default True) |
| `structured_citation_attribution` | false x9 |
| `conversation_memory_context_size` | 8000 x6, 9000 x3 |
| `model_type` of the chat model | `["chat","image2text"]` / `["image2text","chat"]` x6, `"chat"` x2, `["chat","vision"]` x1 |

### 4.5 Dataset side

- 9 datasets have `enable_vision_rag` true (8 with chunks); 8 populated vision collections exist. All use `vision_retrieval_id = jinaai/jina-embeddings-v4@default@HuggingFace` except one `vidore/colqwen2.5-v0.2`; `vision_sparse_mode` `sentence_transformers` on 8 (`off` on 1); `vision_search_stages` 2 and `vision_pool_strategy` auto on all 9; `vision_token_pool` none on 8; `vision_quantization` none x6, int8 x2; `vision_use_toolkit` true; `vision_autocrop` true; `artifact_enrichment_enabled` true x4; `visual_graph_enabled` true x2.
- Text embeddings: jina-embeddings-v4 (HuggingFace) on the vision datasets, Qwen3-VL-Embedding-2B (vLLM) on the large text/book datasets, siglip/bge on small ones. One shared 2048-d tenant text collection.
- `symbol_domain` set to "tcm" and "astrology" on two datasets; `toc_extraction` true on 3 datasets (one TOC point exists in the text collection, per the TOC map); GraphRAG finished on 3 datasets but no dialog enables `use_kg`; RAPTOR configured on many datasets but `raptor_task_finish_at` is null on all 25 (no RAPTOR output); no dataset has a `field_map`, so the SQL path is unused; structure compile never finished.

### 4.6 What actually fired, from 953 stored references (`conversation.reference`)

| Reference key | References | Conversations |
| --- | --- | --- |
| `chunks` / `doc_aggs` / `total` | 953 / 865 / 860 (860 non-empty) | 330 |
| `intent` (follow-up/selection trace) | 594 | 279 |
| `turn_state` | 531 | 251 |
| `multimodal_prompt_image_specs` (Stage-1 VLM grounding ran) | 395 | 210 |
| `citation_attribution` / `evidence_allocation_trace` | 313 | 181 |
| `faithfulness_verdict` | 265 | 159 |
| `citation_vocabulary` / `figure_binding` (R2) | 160 | 134 |
| `answer_revision` | 42 | 29 |
| `total_scope`/`aggregation_scope` (new scope metadata) | 108 | 100 |

- Follow-up mode x selection mode (531 turn states): fresh/ranked 352, fresh/catalog 122, local_expand/ranked 28, fresh/visual 22, reuse/ranked 4, local_expand/catalog 2, reuse/visual 1. Planner-driven reuse is rare (5); catalog (answer-shape) is common (124).
- Chunk provenance in references: 452 references include a `source_branch: vision` chunk, 171 a `page_sparse` chunk. The formatted reference payload (`chunks_format`) does not carry `toc_kwd` or `knowledge_graph_kwd`, so references cannot show whether TOC or KG chunks were used; the dialog settings (4.3) are the evidence for those, and both are off. `turn_state.grounding` (patch-grounding boxes) is non-empty in only 15 of 531 turn states.

### 4.7 Ranked importance (production)

1. Chat completion stream with saved reference and `turn_state` round trip (rf-chat + web): every conversation.
2. Text dense retrieval from the shared 2048-d collection + vision branch (late-interaction + SPLADE) with RRF 0.25/0.10/0.65, k 60, vision_topk 20-30: the vision dialogs hold 90% of conversations.
3. Post-fusion jina-reranker-m0 blend at alpha 0.7, window `max(top_n*5, 50)`: 7 of 9 active vision dialogs.
4. Stage-1 VLM region-budget grounding (qwen3-vl-235b / gemini-2.5-pro) and multimodal final answer: 395 references.
5. Citation finalization + R2 vocabulary/figure-binding + saved citation payload; structured attribution OFF: 313 / 160 references.
6. Answer faithfulness check (+ optional revision): 265 / 42 references.
7. Answer-shape/selection modes (catalog 124, visual 23), continuation, section routing (inv 162; no counter in the reference; unmeasured).
8. Follow-up planner `refine_multiturn` (9 active dialogs; default True): fresh 496, local_expand 30, reuse 5.
9. `cross_languages` (5 active dialogs), symbol-domain expansion (2 datasets), patch grounding IoU (15 turns).
10. Evaluation/gold/coverage/citation-feedback routes (rf-chat), `/datasets/search` retrieval test (web).
11. Not used: `toc_enhance`, `use_kg`, `keyword`, `reasoning` (agentic), web search, metadata filter, search apps, searchbots, Dify, agent Retrieval (stale), SQL field_map path (no dataset has a `field_map`).

---

## 5. Determinism and oracle options

### 5.1 What is deterministic given fixed inputs

| Stage | Deterministic? | Needs a model call |
| --- | --- | --- |
| Query tokenization, `text_lexical` query vector (NFKC, tokenizer, BLAKE2b32 dims), token-sparse query vector, symbol alias expansion, filters (`available_int`, GROUP/navigation exclusion, `kb_id`), candidate keys, `_weighted_rrf_candidates`, `_default_blend_alpha`, blend arithmetic, `_unique_text_candidates`, page slicing, `doc_aggs` | yes (pure functions; many are pinned by the vendored tests: `vendor/test/unit_test/rag/nlp/test_search_qdrant_stage2.py`, `test_cross_modal_rerank.py`, `test_search_rerank.py`, `test_group_candidate_key.py`, `test_visual_neighbor_expansion.py`, `test_vision_rerank_gate.py`, `api/db/services/test_follow_up_policy.py`, `test_citation_attribution.py`, `test_mixed_evidence_grounding.py`, `test_section_evidence.py`) | no |
| Dense text query vector (`get_vector`, `search.py:1218`) and vision query multivector (`encode_visual_query`) | reproducible per model build; GPU floating point may differ in the last bits between runs | yes: `jina-hf-runtime` (reachable from the lab through the L14 forwarder) |
| Qdrant dense / sparse / RRF / MaxSim ranking | deterministic for a fixed collection and query vector, but HNSW is approximate: a collection re-built from the same points (lab re-ingest or copy) has a different graph, so ties and tail ranks can differ. The vision query uses `vision_dense` prefetch (`candidate_k` 128) then `vision_late` MaxSim. Neither the fork nor the connector sets `exact`. | no |
| Rerank (`jina-reranker-m0` via vLLM) | stable for fixed text/images in practice, not guaranteed bitwise | yes (not reachable from the lab) |
| Follow-up planner, `cross_languages`, answer-shape classifier, grounding VLM, final answer, faithfulness | no (LLM) | yes (cloud; fork caches some answers in Redis for 24 h: `gen_json`/LLM cache, F-T-3) |
| Lexical citation alignment, locator resolution, `repair_bad_citation_formats`, R2 vocabulary / figure binding, `chunks_format`, reference sanitization | yes given the model answer | no |
| Section routing (`resolve_section_references`) | yes given doc outlines | no |
| `retrieval_by_toc` | no (LLM) | yes |
| Saved-reference round trip | yes | no |

### 5.2 Oracle candidates (facts, with limits)

1. Production's own recorded outputs: `conversation.reference` holds, for 531 turns, `turn_state` (`user_query`, `retrieval_query`, `selected_chunk_ids`, `selected_page_keys`, `selected_region_ids`, `mode`, `selection_mode`, `cited_indices`, `evidence_ledger`) and for every chunk `similarity`/`vector_similarity`/`term_similarity`, `source_branch` (`vision`, `page_sparse`, `vision+text`), `vision_scope`, `grounded_bbox`, `document_id`, `dataset_id`. SELECT-only, no production touch, and enough to pin ranked chunk ids + scores for about 450 real queries. Limits: the corpus and settings have moved since each turn; only the post-selection page of `top_n` chunks is stored, not the 64-1024 candidate list; the stored `similarity` has mixed semantics (below), so the stored page pins which chunks were selected and their cited order, not ranks or scores; the lab has none of that corpus (the largest lab dataset holds 58 chunks).
2. Same data, read-only production Qdrant: a host-run harness that executes the vendored fork retrieval against `localhost:6333` with SQL/Redis/object adapters stubbed and a recording Qdrant client would compare request bodies and returned ids/scores with what the lab sidecar sends to its gateway for the same query vector. This verifies the seam, not the fork code (which is byte-identical by the manifest, L1). It must not use the fork's `LLMBundle` against the production tenant, because `LLMBundle` usage accounting writes token counts to `rag_flow` (the lab's `deny_usage_accounting` adapter exists for exactly this: `go:vision_sidecar/canonical_index.py:503`); running production's own `retrieval()` in `ragflow_test` is therefore a production write and is not an option.
3. Same points in the lab Qdrant: a read-only scroll export of a production dataset (D6 precedent, ledger `:42-44`) re-upserted into `qdrant-go`, with `vision_dense`/`vision_late` multivectors it is large (the TCM vision collection has 60,561 points); a doc-scoped subset (the fork accepts `doc_ids`) bounds the size but changes global ranking, so compare subset-to-subset (harness on prod subset query vs lab) and use brute-force `exact=true` recomputation on the lab side as the arbiter for ANN ties.
4. Stage-level replay, the Gate T method: scripted chat stub (hash-keyed fixtures, strict misses, equal request-hash multisets: `go:vision_sidecar/harness/chat_stub.py`, ledger `:38-43`), an embedding stub (8-dim deterministic vectors exist from the Oct 2 trials), and a deterministic rerank stub. Proves wiring and request equivalence; says nothing about model quality.

Stored-score semantics (checked with SELECTs over 860 non-empty references): `_rerank_candidates_post_fusion` overwrites `ranked_chunk["similarity"/"vector_similarity"/"term_similarity"]` with the blended min-max score (`search.py:2196-2198`), yet on the 790 references of reranker dialogs with two or more chunks, 521 have a maximum stored `similarity` below 0.05 (RRF scale, e.g. 0.0139) and 269 are on the unit scale (maximum exactly 1.0 in only 8). Stored order is not `similarity` order: 650 of the 790 are not monotone (on unit-scale references 257 of 269), because `_select_prompt_evidence`, continuation, grouping and carry-forward reorder the page. Cause of the RRF-scale majority not determined (candidates: reranker failure fallback `search.py:2110,2150`, visual-backfill merge `dialog_service.py:1615`, prior-chunk carry `:1656`, or a path that copies pre-rerank fields). Also recorded in the operator's memory as "/retrieval sim is a rank artifact on jina-v4 vision KB".

### 5.3 What a stub can and cannot cover

- Can cover: Go -> sidecar -> gateway -> Qdrant request bodies (byte equality), settings projection (dialog row -> fork `dialog` attributes), follow-up/state carry (`prior_reference` -> `turn_state` -> next turn), SSE frame order, terminal event validation, cancellation, two-user authorization, reference persistence/reload, error paths.
- Cannot cover: grounding image budgets and provider caps (`dialog_service.py:2380-2600`), `Too many images` shrink-retry, multimodal rerank image loading quality, answer quality, faithfulness verdicts, planner modes.
- Model calls per vision turn (inference from the code and the settings): follow-up planner 1, `cross_languages` 1 on 5 dialogs, answer-shape <= 1, grounding up to `vision_grounding_topk` (12-30) calls when `regions_per_batch` is 1 (8 of 9 vision dialogs), final answer 1, faithfulness 1 (+ revision), rerank 1 batch of `max(top_n*5, 50)` pairs with images: 17-35 chat/VLM calls plus a multimodal rerank per turn. A recorded fixture set for that needs image payloads in the hash.

---

## 6. Seam options (facts and options only)

### 6.1 What any option must supply to the vendored fork code

The fork query code touches, directly: Qdrant (`query_points` hybrid/multivector/sparse, `scroll`, `retrieve`, `get_points_payloads`, `index_exist`, `get_collection`), MySQL through peewee services (`KnowledgebaseService.get_by_ids/get_field_map/accessible`, `DocumentService` existence (`search.py:1234`, `section_evidence.py`), `DocMetadataService` (outline, flattened meta), `ConversationService` (topic name `dialog_service.py:1335`), `TenantLLM`/provider-instance model resolution, `LLMService` lookup `vision_pipeline.py:5465`), Redis (LLM cache, shape-classifier cache), object storage (`STORAGE_IMPL.get`: grounding and multimodal rerank images `search.py` x2, `vision_pipeline.py` x2), Langfuse (deny), and the models. The sidecar's present guards deny `peewee.Database.execute_sql`, Redis and `docStoreConn` (`canonical_bootstrap.py:271-288`); index mode replaces each side effect with a named adapter (L13, L25, L28). A query mode needs the read-side equivalents:

- Qdrant reads: a read gateway in the style of `forkindex` (L15) admitting only the fork's query REST shapes, with Go checking that every filter carries the delegated `kb_id` set and the collection names are `ragflow_<tenant>` / `ragflow_<tenant>_<kb>_vision` (the legacy tenant-wide vision collection no longer exists in production). The fork builds filters in `qdrant_conn.py:529-578` (`_build_filter`), which would need strict parsing like L15's. Alternative: a read-only Qdrant credential with network reach only to `qdrant-go`, leaving dataset scoping to the delegated query (weaker than the RFC's "candidate access" language).
- SQL: replace the service classes with adapters fed from a Go-built snapshot in the request (dataset rows incl. fork parser_config from `fork_dataset_profile`, document existence/names/metadata/outlines for the candidate documents, model configs), consistent with the RFC's "immutable model/settings snapshot ... snapshot sha256" and with `VisionModelResolver` (credential-free configs resolved by Go, keys injected from a key file, L25). Doc existence and outline reads depend on candidates the sidecar discovers, so these need a callback (read endpoint) rather than a pre-computed snapshot.
- Objects: `/objects/get` exists for index mode but admits only the range's canonical object keys (L26); a query-time variant must admit images by the retrieved chunk's `img_id`/`display_img_id`, scoped to the delegated datasets (inventory table `fork_object_inventory` knows the keys).
- LLM cache and chat: the Go scoped LLM cache route (`go:internal/ingestion/forkindex/llmcache.go`, L28) is the template; chat/VLM egress is a new destination class (cloud forwarder defined under a compose profile and never started, ledger `:22,46`).
- Config parity: `settings.QDRANT.sparse_model = 'token'`, `sparse_vocab_size`, `text_index_tokenizer: multilingual`, `DOC_ENGINE_QDRANT` true for the whole query (index mode flips it only around the vision step and forbids the sparse config, `canonical_index.py:506-521`).

### 6.2 Options

| Option | Shape | For | Against / unknown |
| --- | --- | --- | --- |
| A. Python query sidecar owns retrieval + chat answer for fork-profile chats (the RFC shape) | New `chatPipelineRunner` implementation for chats whose datasets all carry a fork profile (`fork_dataset_profile`, L18); sidecar runs the fork's `async_chat` (and `Dealer.retrieval` for non-chat routes) behind read adapters; Go relays frames as `AsyncChatResult` and persists via the existing `ChatSessionService` | Maximal parity by construction (code is the fork's own, byte-identical); all prompt files, follow-up, grounding, citations, faithfulness, symbol maps come with it; matches RFC and operator ruling | Sidecar is one-shot stdin->stdout today (`visioncanonical.Call`, `caller.go:67-78`), no streaming and no budget for a multi-minute, multi-model turn (`BUDGETS` has canonical 4,800 s, index 10,800 s, plan 150 s); per-turn Python start-up with ~1,230 vendored files is unmeasured; needs read gateways, adapters, new egress classes (reranker, VLM, chat); `dialog` ORM object and `async_chat` globals must be duck-typed |
| B. Port to Go | Re-implement `Dealer.retrieval`, vision branch, RRF, rerank blend, follow-up, grounding, citations in Go on the connector primitives | No sidecar latency; one runtime | About 20,000 fork lines plus 75 prompt files (search.py 2.9K, qdrant search ~1K, async_chat 2.5K, vision_pipeline 6K, follow_up 2.3K, citation_attribution 1.1K, generator 2.2K, symbol_lexicon 1.1K, sections/section_evidence 0.7K, vision_rag 0.6K, faithfulness 0.3K); the RFC says "Go must not replace Python citation attribution or retrieval fusion in this seam" (`:25`); parity would have to be proved algorithm by algorithm; conflicts with L11's "fork side when necessary" |
| C. Hybrid, staged | Q1: sidecar `retrieve` op only (`Dealer.retrieval` + `retrieval_by_toc/children`) behind the read gateway, wired at the five `NewRetrievalService` sites (3.4) so `/retrieval`, `/datasets/search`, searchbots, Dify and agent tool work; Q2: sidecar chat op (`async_chat`) via `chatPipelineRunner` with scripted stubs; Q3: real models | Q1 is deterministic given embeddings, needs only the jina runtime, has a free recorded oracle (5.2 item 1), and exercises the read gateway before the long-running chat stream; the RFC's ownership split is kept (Go: auth, routes, history/persistence, SSE, stores; Python: retrieval, fusion, rerank, grounding, answer, citations) | Q1 alone does not give chat parity (Go's own answer path would sit on Python retrieval, producing references that lack `turn_state`/`citation_*`); two code paths until Q2 lands (AGENTS.md: converge to one path) |
| D. Go routes for the missing fork endpoints regardless | `/chats/{id}/completions` alias, `citation_feedback`, `eval/citation_feedback`, `gold_cases`, `evaluation`, `abstain_eval`, `coverage`, `symbol_maps` | needed by rf-chat and the fork frontend whichever engine option is chosen | `coverage`/`evaluation` call `settings.retriever.retrieval` themselves (`coverage_api.py:97`, `evaluation_api.py:185`), so they depend on Q1 |

### 6.3 Calling and streaming (facts relevant to the transport)

- Go entry: `ChatSessionService.ChatCompletions` (`go:internal/service/chat_session.go:1349`) already owns session lookup/create, history assembly, progressive persistence, legacy vs standard framing and the SSE channel; it consumes `AsyncChatResult{Answer, Reasoning, Reference, AudioBinary, Prompt, CreatedAt, Final, StartToThink, EndToThink, ThinkEvent}` (`chat_pipeline.go:89-105`), whose fields correspond to the fork's yielded dict keys `answer/reference/prompt/audio_binary/final/start_to_think/end_to_think` (`dialog_service.py:2125,3667-3669`). Streaming plumbing is therefore a frame-to-struct mapping; the schema's `delta`/`terminal` events (`query-stream.v1.schema.json`) map to non-final and final results. The fork sends cumulative think markers and only the final carries `reference`.
- Persistence contract: Go must pass the previous stored reference back as `prior_reference` (fork `chat_api.py:1662-1671`, inv 17) and store the terminal `reference` verbatim, including `turn_state`, `intent`, `citation_*`, `multimodal_prompt_image_specs`, `faithfulness_verdict`; `sanitize_reference_for_persistence` is applied inside the fork. Go has no `prior_reference` plumbing today (3.2). The fork's `conv.reference` is a list aligned with messages; Go's session `reference` shape was not compared here (open item).
- Timing: the fork relay bounds silence with `LLM_TIMEOUT_SECONDS*(1+GROUNDING_MAX_CALLS)` (defaults 600 and 1, so 1,200 s) and emits `: keepalive` frames (`chat_api.py:108-145`); `unbounded_event_streams` lifts the response timeout (`api/apps/sse_timeout.py`). Any Go reverse proxy, gin server write timeout, child-process deadline and `BUDGETS` entry must respect that, or a grounded turn is cut.
- Cancellation and detachment: the fork detaches generation from the client and persists in `finally` (inv 24); Go's progressive persistence covers the answer text, but a Go-side client disconnect must not kill the sidecar mid-turn if the fork behaviour is to be kept; the schema's `cancelled` event and `cancel_token` are the explicit stop path.
- Side effects out of the query: visual-graph harvest after a grounded turn (`dialog_service.py:3295-3320`) is a write; the schema models it as `side_effect_intents` that Go applies (RFC `:29`). It is KB-opt-in (`visual_graph_harvest`), and `visual_graph_enabled` is true on 2 production datasets.

---

## 7. Gaps, risks and fork-defect candidates (report only)

### 7.1 Gaps

1. G1. No Go route can query a fork-profile dataset (3.4). Exact failure surface: chat -> `**ERROR**` final (`chat_pipeline.go:933-940`); `/retrieval` and `/datasets/search` -> engine error; TOC enhance -> logged warning and no chunks; KG -> warning.
2. G2. Fork routes absent in Go: `/chats/<id>/completions` (rf-chat's chat call), `citation_feedback`, `eval/citation_feedback`, `gold_cases`, `evaluation`, `abstain_eval`, `coverage`, `symbol_maps` (3.1). Upstream Go drops the deprecated alias by design (AGENTS.md "delete legacy"), so this is an operator decision, not an oversight.
3. G3. The lab has no rerank, vision-retrieval-query, grounding or cloud chat model and one egress destination (3.5). The production reranker is a shared production container (`jina-reranker-m0`, host port 8002): pointing lab traffic at it is a new L14 destination and puts lab load on a production GPU service.
4. G4. Settings projection: Go stores chat `llm_setting`/`prompt_config` verbatim but the fork's dataset keys live in `fork_dataset_profile.parser_config`/`.vision_settings` (L18/L26), not `knowledgebase.parser_config`; `fork_document_config` per document. The fork code calls `is_vision_enabled(kb.parser_config)`, `symbol_domain`, `toc_extraction` on the KB object, so an adapter must present those. Production datasets also carry 70+ vision keys (4.5) of which the lab records only four (`vision_quantization`, `vision_sparse_mode`, `vision_sparse_model_id`, `vision_retrieval_id`) at create time (L26).
5. G5. Model identity: fork dual-resolver (inv 22: embedding/UI via provider-instance tables, chat and vision via legacy `tenant_llm`), 3-part `model@instance@provider` refs, `tenant_rerank_id`/`tenant_llm_id` snapshots. Lab has provider-instance tables only; `VisionModelResolver` is the existing precedent for chat/vision, and rerank/grounder resolvers do not exist yet.
6. G6. Vision query parity needs vision points in the lab: Gate V ingests them, but the lab holds 24 tiny fixtures; there is no corpus comparable to production's (TCM: 387,714 text points for one dataset, 60,561 vision points).
7. G7. Text sparse: production queries a token-sparse vector that only part of the points carry; the lab's index mode cannot write it (6.1 config parity, 2.2). Query-side hybrid behaviour on lab-ingested points would be dense-only unless the operator decides on the index-side config.
8. G8. Visual-graph harvest and `emit_intent` have no Go applier.
9. G9. `retrieval_by_toc`, `retrieval_by_children`, `annotate_group_displays`, `_hydrate_group_members` and `chunk_list` do store reads shapes the Qdrant `DocEngine` refuses (id lookups ok via `GetChunk`, but `{doc_id, toc_kwd}` filters and `exists` conditions are not); if Q1 keeps any read in Go these must be extended (and COVERAGE.md updated).
10. G10. No latency, memory or start-up measurements exist for the sidecar under query load (no query-mode trial; not measured here).

### 7.2 Fork-defect candidates (code read only; none exercised)

- F-Q-1. `vector_similarity_weight` is inert for Qdrant retrieval. The weighted-sum `FusionExpr` built at `search.py:1550,1559` is read only for `topn` by the Qdrant connection (`qdrant_conn.py:1422`), and the dense/hybrid path never uses the text expression for scoring. All 22 production dialogs set 0.3 (one 0.4); the UI slider has no effect on ranking, only on citation insertion weights (`dialog_service.py:3170-3171`). Needs a live check before reporting as a defect.
- F-Q-2. With an embedding model present, the mandatory `text_lexical` vector is never queried (`search.py:1497-1565`); it is written for every text point (inv 78) and fenced by the lexical-migration state machine, but ordinary chat/retrieval ranks with dense + token sparse. If inv 78's intent is native lexical retrieval for TextRAG, the branch that implements it is only reachable with `emb_mdl is None`.
- F-Q-3 (corrected by the main session, 2026-10-08: the empty vectors in the sample are points without
  `doc_id`; every document point carries a 2**32-space sparse vector after the inv-169 migration. The real
  defect is that the refactored executor writes none for new parses: `../fork_defects_for_production.md`
  F-Q-3.) Original note: the model `sparse` vector exists on only part of the production points (2.2 sample), so the same query ranks a dataset with and without the sparse leg depending on when it was ingested; `backend_ranked=True` then disables the post-fusion threshold for every dataset.
- F-Q-4. `_resolve_vision_context` returns "no vision" with only a warning when the selected datasets disagree on `vision_retrieval_id`, sparse mode or sparse model id (`search.py:439-441`), contradicting inv 2 ("never silently drops the vision branch"). A multi-dataset dialog with two vision datasets on different retrieval models would silently answer text-only.
- F-Q-5. The deep-research branch calls the retriever with hard-coded `similarity_threshold=0.2`, `vector_similarity_weight=0.3` (`dialog_service.py:1471-1472`), ignoring the dialog's own values (unused in production: `reasoning` false everywhere).
- F-Q-6. `answer_faithfulness_check` defaults to True when the key is absent (`vision_toggles.py:30,113-116`), so the 9 plain production dialogs, whose `llm_setting` never saved it, run a faithfulness LLM call on every turn without an operator having chosen it (`refine_multiturn` is saved on all 22 dialogs, so it is not affected).

- F-Q-7 (unverified). The saved chunk `similarity` is RRF-scale on 521 of 790 references of reranker dialogs although the rerank step writes the blended score back; either the rerank silently falls back for many turns (a `warning`-level log only, `search.py:2110,2150`), or a retrieval path (visual backfill, carry-forward) bypasses it. Needs the production log or a live turn to attribute; matters because the saved page is the only stored oracle.

### 7.3 Risks

1. R1. Parity-by-reimplementation. Go's `chat_pipeline.go` (5,377 lines) already implements a different `async_chat`; running both for fork-profile chats breaks AGENTS.md "one path". Chats mixing fork and non-fork datasets need a defined refusal.
2. R2. Model reachability and cost. Rerank, VLM grounding and chat are unreachable by design; the operator has allowed cloud models for grounding/chat tests only "later". A real parity run needs new egress classes and either production GPU load or a staged copy of jina-reranker-m0.
3. R3. Read-gateway design. Authorization must hold when the Python process builds the Qdrant filters (L15 strict-parse precedent), including image reads and doc-metadata reads, for two users with different dataset access; failure to bind `kb_id` is a cross-tenant read.
4. R4. Long-running streamed turn in a process model built for one-shot jobs (deadlines, cancel, child lifecycle, memory of a loaded vendor tree, keepalive and silence bounds).
5. R5. Verification quality. ANN indices differ between production and lab; model outputs are non-deterministic; the only free production oracle is the stored final page of 531 turns; stubs prove wiring only. Without a scoped, brute-force-backed comparison, parity claims would repeat the Oct 2 mistake of calling plumbing a stack.
6. R6. Drift and rebase: the vendored query modules are large (dialog_service 5,077 lines, vision_pipeline 5,957, follow_up 2,265) and move with every fork invariant; the re-vendor exception was granted once for invariant 170 (ledger `:25-28`). A query seam enlarges the re-vendor surface and the adapter set.
7. R7. Reference/persistence compatibility with rf-chat and the fork frontend (saved `turn_state`, `chunks_format` payload, image/display ids, citation feedback keys); Go's session store was built for upstream's reference shape.
8. R8. Counters and state shared with Go: usage accounting (`increase_usage_by_id`) is denied in the sidecar, so token/usage statistics for query turns will differ from production unless Go records them.

---

## Production usage summary

- 22 dialogs (18 active), 25 datasets, 352 conversations (158 in the last 90 days). 90% of conversations run on 7 active vision dialogs that use jina-reranker-m0 (blend 0.7), RRF 0.25/0.10/0.65 k=60, vision_topk 20-30, VLM region grounding (qwen3-vl-235b or gemini-2.5-pro, regions_per_batch 1, 5-6 parallel batches, top-k 12-30), structured citation attribution OFF, faithfulness ON. 531 saved turn states, 395 turns with Stage-1 grounding images, 313 with citation attribution traces, 265 with faithfulness verdicts.
- Text store: one 2048-d tenant collection (572,929 points), eight per-dataset vision collections (about 105k points), hybrid text (dense + token sparse, partial coverage), query models via the local jina runtime.
- Unused in production: `toc_enhance`, `use_kg`, `keyword`, `reasoning`/agentic, web search, metadata filter, search apps, searchbots, Dify, SQL field-map, RAPTOR output, structure compile.

## Sub-features ranked by production importance

1. Chat completion stream + saved reference/`turn_state` round trip (rf-chat and web).
2. Text + vision retrieval with RRF fusion (Qdrant dense/sparse/late-interaction).
3. Post-fusion jina-reranker-m0 blend (alpha 0.7, window `max(top_n*5, 50)`).
4. Stage-1 VLM region grounding and multimodal final answer.
5. Citation finalization, R2 vocabulary, figure binding, lexical alignment.
6. Faithfulness check (+ optional revision).
7. Selection modes / answer-shape classifier / continuation / section routing.
8. Follow-up planner and prior-evidence carry.
9. Cross-language rewriting, symbol-domain expansion, patch grounding.
10. Evaluation/gold/coverage/citation-feedback routes; dataset retrieval test.
11. (Unused) toc_enhance, KG, keyword, agentic reasoning, web search, search apps, bots, Dify.

## Top 5 risks

1. Lab cannot reach the production reranker, any VLM or chat model; the first parity run needs new operator-approved egress classes and touches a shared production GPU service.
2. A read gateway for a Python process that builds its own Qdrant filters and reads images/metadata must enforce dataset scope for two users; the RFC requires Go to be the authority and no such gateway exists.
3. The sidecar process model is one-shot and bounded to minutes; a grounded vision turn is a 17-35 model-call stream; the fork relay's silence bound is `LLM_TIMEOUT_SECONDS` (600) x (1 + `GROUNDING_MAX_CALLS`, default 1) = 1,200 s by default (`chat_api.py:108-132`), raisable by environment.
4. Verification: ANN indices, GPU models and LLMs are non-deterministic and the lab has no production-sized corpus; only stage-level replay, request-body equality and the 531 stored production turns are available as oracles.
5. Settings and identity projection: fork keys live in fork-owned tables and the fork's dual model resolvers (including `sparse_model: token`, which index mode forbids) must be reproduced exactly, or the same dialog row ranks differently in the lab.




## Not verified

- F-Q-1 to F-Q-7 are code reads (F-Q-7 plus SELECT statistics); none was exercised against a live service.
- The lab Qdrant (`qdrant-go`) was not read; lab collection contents and counts are unknown. Lab SQL was SELECT-only.
- No latency, memory or start-up measurement of the vendored tree under query load; no model, embedding, reranker or cloud call was made; no store was written.
- Why most saved `similarity` values on reranker dialogs are RRF-scale (5.2) is not attributed.
- The number of model calls per vision turn (5.3) is derived from the code and the stored settings, not measured.
- Production sparse-vector coverage (2.2) is a 2,000-point scroll sample, not a full count.
