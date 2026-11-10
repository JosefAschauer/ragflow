# WP3 enumeration: upstream retrieval entries over fork-profile datasets

v2: review r1 (sol) folded, R-1..R-9 (`review_wp3_enumeration_r1.md`).

Date 2026-11-10. Branch `spike/go-qdrant-rc1`. Scope: `readiness_plan.md:49` (WP3), rows A5 R13/R13b
(`status_A5.md:73-74`), A4 2d-1 (`status_A4.md:75`), A2 164(b) (`status_A2.md:98`), plus mindmap on chat and search,
Ask, search completions, dify, dataset navigation. Enumeration only: no design, no code. Read-only; no container, DB or
network was touched.

## 0. Surprises (read first)

1. **An entry outside the brief's list: the MCP `retrieval` tool.** `internal/mcp/server.go:53` →
   `ServiceConnector.Retrieval` (`internal/mcp/connector.go:100`) → `mcpRetrieval` (`internal/handler/mcp_retrieval.go:51`,
   wired at `internal/handler/mcp_server.go:51`) → `DatasetService.SearchDatasets` → guard `internal/service/dataset/search.go:143`.
   With no `dataset_ids` the tool expands to **every accessible dataset** (`mcp_retrieval.go:61-77`), so one fork dataset in
   the account refuses the whole call. No test pins the MCP refusal.
2. **The post-retrieval steps either do nothing on a seam answer or hit the Qdrant engine refusal. Which one happens
   depends on the key names (Q2).** The lab engine is Qdrant (`docker/compose.go-lab.yml:1` "Isolated Qdrant-only lab";
   `internal/engine/global.go:72-82`). On it every dataset created through the API is fork-profile (`ForkSettingsMode` =
   engine type `qdrant`, `internal/service/dataset/fork_routes.go:37-39`; create path `internal/handler/dataset.go:254-259` →
   `fork_routes.go:316`). `qdrant.DocEngine.Search` refuses every shape except a single-key `doc_id` filter on one dataset
   (`internal/engine/qdrant/docengine.go:355-367`, pinned by `TestSearchRefusalsNameTheForkRoute`,
   `internal/engine/qdrant/docengine_fork_test.go:14`). What the entries' post-retrieval steps actually do with a seam answer:
   - `nlp.RetrievalByChildren` (E4, E9-E12; the agent enhancer delegates to it, `retrievalbridge/enhancer.go:108-117`, E1-E3)
     groups a chunk under its parent only when it carries `mom_id` and a non-empty engine-name `doc_id`. Otherwise it keeps
     the chunk and reads nothing (`internal/service/nlp/retrieval.go:1113-1127`).
     - Seam keys passed through (`document_id`, `dataset_id`): no engine read, no warning. Parent chunks are silently
       never promoted.
     - Keys renamed back to engine names: the parent lookup `Search{Filter:{id, doc_id}}` (`:1139-1148`, two keys) is
       refused by Qdrant. The refusal is logged as a warning and the child chunk is kept.
   - `hydrateChunkVectors` (E4-E8) never reaches the engine on a seam answer. The seam strips `vector` from every chunk
     (`route.go:680-682`), so the dimension stays 0 and the function returns before `FetchChunkVectors`
     (`internal/service/chunk/chunk.go:558-569`). Vectors stay absent (surprise 6). There is no read and no refusal.
3. **Chunk key names differ between the seam and three consumers.** `Shell.Serve` answers API names via `keyMapping`
   (`internal/forkquery/route/route.go:286-294`: `id`, `content`, `document_id`, `document_keyword`, `dataset_id`,
   `important_keywords`, `questions`). Three consumers read engine names only: `translateChunk`
   (`internal/agent/tool/retrieval_nlp.go:610-627`: `chunk_id`, `content_with_weight`/`content_ltks`, `doc_id`, `docnm_kwd`,
   `kb_id`, `chunk_order_int`, `page_num_int`), `mindMapSections` (`internal/handler/mindmap.go:180`, `content_with_weight`
   only: a seam answer passed through unchanged yields an empty mind map without an error), dify
   (`internal/handler/dify_retrieval_handler.go:349,389,408-410`: `doc_id`, `similarity`, `docnm_kwd`, `content_with_weight`).
   `NewSourcedChunks` (Ask, search completions) has fallbacks for six of the keys but reads the document name only from
   `docnm_kwd` or `document_name` (`internal/service/chunk_types.go:205`). The seam sends `document_keyword` (`route.go:292`),
   so a seam answer passed through unchanged gives every Ask and search-completion reference an empty document name. No
   error is raised, and the empty name reaches the prompt and the references (`internal/service/kb_prompt.go:42,104`).
4. **Five of the seven entries consume `map[string]interface{}` chunks, not `runtime.RetrievalChunk`.** Only the agent
   path (`NLPRetrievalAdapter.Search` and its callers) consumes `runtime.RetrievalChunk`
   (`internal/agent/runtime/retrieval.go:33-63`). `RetrievalTest` (Ask, search completions, both mindmaps, searchbot
   retrieval), `SearchDatasets` (`/datasets/search`, `/datasets/:id/search`, MCP, upstream `/retrieval` when the fork route is
   off) and dify consume `nlp.RetrievalResult.Chunks []map[string]interface{}` (`nlp/retrieval.go:95-99`). The WP3 target
   "returning `runtime.RetrievalChunk`" fits one consumer family; see open question Q1.
5. **`runtime.RetrievalChunk` has no slot for the vision lane or the fork citation fields** (section 3, rows R-V*), and the
   golden shows `content` differs from `cited_content_with_weight` on a vision hit
   (`vision_sidecar/testdata/q1_retrieval_goldens.json`, chunk `vc1`: `content` "page 1 ocr text cold herb",
   `cited_content_with_weight` "Page one text on cold herb decoction."). Any consumer that picks `content` cites the OCR
   text, not the text inv-165 requires.
6. **The seam strips `vector`** (`route.go:680-682`). Ask's citation insertion needs chunk vectors
   (`internal/service/ask_service.go:282-287`, `ExtractChunkVectors` → `InsertCitations`). Without `vector`,
   `ExtractChunkVectors` returns one `nil` per chunk (`ask_service.go:305-319`), so the call still runs and still embeds
   the answer's sentences; every cosine against a nil vector is 0 (`citation.go:210-227`), and `findCitations` never
   accepts a row below 0.3 (`citation.go:249-269`). Result: Ask and search completions answer without `[ID:n]` markers,
   after a wasted embedder call. A behaviour change, not an error.
7. **Mixed calls are refused on both sides with opposite predicates.** Upstream refuses when **any** dataset has a profile
   (`dao.AnyForkProfile`, `internal/dao/fork_profile.go:408-414,440-456`); the seam refuses when **any** dataset lacks one
   (`RefuseProfile`, `internal/forkquery/route/datasets.go:14-26`). No path serves a mixed call today; on the Qdrant engine
   a non-fork dataset has no ranked retrieval at all (surprise 2).
8. **The Shell is not reachable from services today.** `startForkRetrieval` builds `shell` locally and returns only
   `gin.WrapH(routeHandler)` (`internal/server/api/fork_retrieval.go:83,163-176`); it exists only when
   `fork_sidecar.query` is enabled (`:86-87`; `router.go:342-343` registers upstream `SearchDatasets` on `/retrieval`
   otherwise). The only production caller of `Shell.Serve` is `Handler.ServeHTTP` (`route/handler.go:64`).
9. **`Shell.Serve` takes raw HTTP, not a typed request.** `route.Request{Method, ContentType, Body []byte, UserID, Deadline}`
   (`route.go:54-64`) and `route.Response{Status, Body []byte}` (`route/answers.go:13-16`); errors are fork envelopes
   (`code` 100/102/401 plus `message`, `answers.go:30-60,155-161`), never Go errors.
10. **`search_id` is refused by the seam** (`route.go:313-315`, `RefuseSearchID`) while three entries pass it through to
    `RetrievalTest`/`SearchDatasets`, which resolve `search_config` Go-side (`chunk.go:240-274`, `search.go:157-218`;
    search completions set `SearchID` in `BuildAskStreamOptions`, `internal/service/search.go:355`).

## 1. Impact checked

All CLI (`codegraph`), Serena LSP, then grep/read for literals.

| Command | Result (summary) |
|---|---|
| `grep ErrForkRetrieval\|NewForkGuard\|ForkGuard` (non-test) | 6 `NewForkGuard(ErrForkRetrieval)` constructions: 5 entry guards (`retrieval_nlp.go:161`, `dataset_navigation.go:100`, `chunk.go:132`, `dataset/service.go:56`, `dify_retrieval_handler.go:170`) and the nlp backstop (`nlp/retrieval.go:51`). One error check, not a construction: `ask_service.go:199`. 2 `ErrForkChat` constructions (`chat_pipeline.go:76`, `chat_channel.go:53`); `bot_completion.go:325` calls the pipeline's guard and does not construct one. 1 `ErrForkDocumentPatch` (`document_dataset_update.go:252`) |
| Serena `find_referencing_symbols NewForkGuard` (`dao/fork_profile.go`) | 9 non-test constructor sites (6 + 2 + 1), plus one test site (`chunk/retrieval_fork_test.go:53`). No method-value or callback use was missed by grep |
| `codegraph impact NewForkGuard` | 173 symbols; entry roots `NewDatasetNavigationByTreeWithDefaults`, `NewDifyRetrievalHandler`, `NewChunkService`/`RetrievalTest`, `NewRetrievalService`, `startServer` (`server/api/server.go:98`), chat pipeline |
| `codegraph callers guardFork` | only `nlp.RetrievalService.Search` (`nlp/retrieval.go:736`) |
| `codegraph callers RetrievalService::Search --file nlp/retrieval.go` | only `RetrievalService.Retrieval` (`:222`) plus tests |
| `codegraph callers RetrievalService::Retrieval --file nlp/retrieval.go --limit 100` (27; default limit showed 20) | non-test: `NLPRetrievalAdapter.Search` (`agent/tool/retrieval_nlp.go:302`), `ChatPipelineService.AsyncChat` (`chat_pipeline.go:803`, behind `ErrForkChat`), `ChunkService.RetrievalTest` (`chunk.go:446`), `DatasetService.SearchDatasets` (`dataset/search.go:331`), `DifyRetrievalHandler.Retrieval` (via `RetrievalServiceIface`, `dify_retrieval_handler.go:66,311`) |
| `codegraph callers RetrievalService::Search --file agent/runtime/retrieval.go` | `RetrievalTool.InvokableRun` (`tool/retrieval.go:238`), `AgenticSearchTool.InvokableRun` (`tool/agentic_search.go:136`), `DatasetNavigationByTree.InvokableRun` (`tool/dataset_navigation.go:250`), `agentic_rag.runLocateSearch` (`locate_search.go:141`), `searchOriginalChunksForQuestion` (`compiled_evidence.go:249`) |
| `codegraph callers ChunkService::RetrievalTest` + grep `.RetrievalTest(` | `AskService.run` (`ask_service.go:195`), `SearchBotHandler.RetrievalTest` (`handler/searchbot.go:209`), `runMindMap` (`handler/mindmap.go:63`) |
| Serena `find_implementations service.Retriever` | `ChunkService` only (plus test fakes) |
| `codegraph callers runMindMap` | `ChatHandler.MindMap` (`handler/chat.go:210`), `SearchBotHandler.MindMap` (`handler/searchbot.go:412`) |
| `codegraph callers SearchDatasets` | `DatasetsHandler.SearchDatasets` (routes `POST /datasets/search` `router.go:386`, `POST /retrieval` `router.go:343` when the fork route is nil), `SearchDataset` (`POST /datasets/:id/search`, `router.go:387`), `mcpRetrieval` (`mcp_retrieval.go:118`) |
| `codegraph callers DifyRetrievalHandler::Retrieval` | `POST`/`GET /api/v1/dify/retrieval` (`router.go:743-744`) |
| `codegraph callers NewServiceConnector` + read | `handler/mcp_server.go:59` (MCP API and standalone transports) |
| `codegraph callers Shell::Serve`, `codegraph impact Shell::Serve` | 35 symbols; only non-test caller `Handler.ServeHTTP` (`route/handler.go:64`) |
| `codegraph callers CreateForkDataset`; read `ForkSettingsMode` | dataset create goes to the fork route whenever the engine is `qdrant` |
| grep `GetGrepService()\|GetBm25Service()\|GetKgService()` + importers of `agentic_rag` | grep/BM25/KG tools reached only from `service/chat_pipeline.go`, `agentic_pipeline.go`, `chat.go` (behind `ErrForkChat`, `chat_pipeline.go:282-294`) |
| grep tests `ErrForkRetrieval` | 10 test files, plus the Qdrant pin `docengine_fork_test.go`, which names the route text and not the error (section 5) |
| grep `web/src` for `datasets/search`, `searchbots/*`, `chat/mindmap`, `searches/*/completions` | `web/src/utils/api.ts:269,323-324,453-456`; callers `services/knowledge-service.ts:170-218`, `pages/next-search/hooks.ts:85,160,210`, `hooks/use-knowledge-request.ts:155,1201,1245` |

Guard list completeness: the seven sites in the brief are complete for `ErrForkRetrieval`. They are six constructions
(five entry guards plus the nlp backstop `nlp/retrieval.go:51`, checked at `:736`) and one error check
(`ask_service.go:199`). A sweep of `ErrFork*`, `NewForkGuard`, `AnyForkProfile`, `forkProfileOf` and
`GuardForkDocuments` found no search-app-specific fork refusal: search apps are refused only through `RetrievalTest`
(and, on the seam side, `RefuseSearchID`). Brief correction: `TestRetrievalRoutesAnswerTheForkRefusal` is at
`internal/handler/searchbot_fork_test.go:133` (`:121` is inside the `forkAnswer` helper). `forkRefusals` (`service/chat_fork.go:325-346`) and `internal/forkanswer/laberror.go:66-93` are
chat-path refusals (WP4/WP5), not retrieval entries. `ErrForkChat` sites guard chat entries (out of WP3). Related-questions
(`searchbots/related-questions`, `GenerateRelatedQuestions`) and `chat/recommendation` do not call `RetrievalTest`,
`SearchDatasets` or nlp `Retrieval` (absent from every caller list above): not retrieval entries.

## 2. Entry table

Common seam path for all rows: none today; every row answers `ErrForkRetrieval` ("fork datasets are retrieved through
POST /api/v1/retrieval (Gate Q1)", `dao/fork_profile.go:423`).

| # | Entry (file:line) | Reached by | Refusal site; test pin | Result type consumed and fields read | Parameters passed | Mixed / tenants |
|---|---|---|---|---|---|---|
| E1 | Agent `RetrievalTool.InvokableRun` (`agent/tool/retrieval.go:149-281`) via `GetRetrievalService().Search` → `RuntimeAdapter.Search` (`retrievalbridge/runtime_adapter.go:57`) → `NLPRetrievalAdapter.Search` (`retrieval_nlp.go:174`) | Canvas `Retrieval` component (`agent/component/universe_a_wrappers.go:160-171`), Agent tools `retrieval`/`search_my_dataset`/`search_my_dateset` (`agent/tool/registry.go:63-65`); agentbots `POST /agentbots/:id/completions` (`router.go:222`) | `retrieval_nlp.go:245` (`forkGuard` built `:161`); pins `TestNLPRetrievalAdapterRefusesForkProfileDatasets`, `TestAgentToolsCarryTheForkRefusal` (`tool/retrieval_fork_test.go:68,96`), `TestRuntimeAdapterCarriesTheForkRefusal`, `TestCanvasRunCarriesTheForkRefusal` | `[]runtime.RetrievalChunk`; reads `ID, Content, DocumentID, Score` (`retrieval.go:253-260`), `renderChunks`; references read `ID, Content, DocumentID, DocumentName, DatasetID, ImageID, Score, TermSimilarity, VectorSimilarity, URL, Positions` (`retrieval.go:532-567`); translation from map in `translateChunk` (`retrieval_nlp.go:610-627`) | `Query`, `DatasetIDs` (ids or names, `resolveDatasetEntries`), `TopN` (page size, default 8), `TopK` (else `4*TopN`), `RerankCandidatesCount`, `KeywordsSimilarityWeight` (→ vector weight `1-k`; `<0.01` VectorOnly; `>0.99` no embedding), `SimilarityThreshold`, `RerankID`, `CrossLanguages` (Go LLM rewrite), `MetaDataFilter` (Go → doc ids), `DocScope`, `RankFeature` (labels), `AllowDenseFallback=false`, `ExcludeCompiled`/`OnlyOriginalText` filters, `UseKG` refused (`ErrGraphRAGNotSupported`); no highlight (`false`), no page | single tenant only (`retrieval_nlp.go:199-201`); fork+non-fork refused by guard |
| E2 | Agent `AgenticSearchTool.InvokableRun` (`agent/tool/agentic_search.go:105-140`) via the same `NLPRetrievalAdapter.Search` | Agent tools `hybrid_search`/`vector_search`/`bm25_search` (`registry.go:43-45`) | same guard; pin `TestAgentHybridSearchCarriesTheForkRefusal` (`component/agent_fork_test.go:60`) | `RetrievalChunk`: `DocName/DocumentName, Score, Content, ID, DocumentID` (`agentic_search.go:347`) | `Query`+keywords, `DatasetIDs`, `TopN`, `TopK=4*TopN`, `SimilarityThreshold=0.2`, `KeywordsSimilarityWeight` = mode weight (0.3/1.0/0.0), `DocScope`, `ExcludeCompiled=true` | as E1 |
| E3 | Agent `DatasetNavigationByTree.InvokableRun` (`agent/tool/dataset_navigation.go:129-310`) | Agent tool `dataset_navigation_by_tree` (`registry.go:42`) | own guard `dataset_navigation.go:176` (built `:100`), checked again on the recall at `:262`; pin `TestDatasetNavigationIsRefusedBeforeTheNavSearch` (`tool/retrieval_fork_test.go:148`) | Primary path is the nav tree (`nav.GetNavService().Search`, `:223`), not retrieval; content-recall fallback reads only `RetrievalChunk.DocumentID` (`:275-289`) | recall: `Query`, `DatasetIDs`, `TopN=40`, `SimilarityThreshold=0.2` (`:45`), `KeywordsSimilarityWeight=0.7` (`1-0.3`), `DocScope`, `RetrievalFrom=dataset` | as E1 |
| E4 | `ChunkService.RetrievalTest` (`service/chunk/chunk.go:151-474`) via `POST /api/v1/searchbots/retrieval` (`router.go:213`, `handler/searchbot.go:167-220`) | Shared search page (`web/src/services/knowledge-service.ts:209`, `retrievalTestShare`), beta-token API | `chunk.go:211` (built `:132`); pins `TestRetrievalTestRefusesForkProfileDatasets` (`chunk/retrieval_fork_test.go:32`), `TestRetrievalRoutesAnswerTheForkRefusal` case "searchbot retrieval_test" (`handler/searchbot_fork_test.go:133`) | `RetrievalTestResponse{Chunks []map, DocAggs, Labels, Total}` returned as JSON unchanged (`searchbot.go:219`) | `kb_ids`, `question`, `page`, `size`, `doc_ids`, `use_kg` (warn-and-skip, `chunk.go:455-457`), `top_k`, `cross_languages`, `search_id`, `meta_data_filter`, `tenant_rerank_id`, `rerank_id`, `keyword`, `highlight`, `similarity_threshold`, `vector_similarity_weight`/`keywords_similarity_weight`, `rerank_candidates_count` (`searchbot.go:54-73`) | multi-tenant allowed (`chunk.go:183-207`); one embedding model across datasets (`:216-224`); fork+non-fork refused |
| E5 | `AskService.run` → `RetrievalTest` (`service/ask_service.go:153-294`) via `POST /searchbots/ask` (`router.go:214`, `searchbot.go:231-348`) | Shared search page `askShare` (`web/src/utils/api.ts:453`) | `ask_service.go:195-203` turns the error into an SSE error frame; pins `TestAskServiceNamesTheForkRefusal` (`service/ask_service_fork_test.go:20`), `TestSearchBotAskNamesTheForkRefusal` (`handler/searchbot_fork_test.go:64`) | `RetrievalTestResponse.Chunks` → `NewSourcedChunks` (`chunk_id|id`, `content_with_weight|content`, `doc_id|document_id`, `docnm_kwd|document_name`, `kb_id|dataset_id`, `image_id|img_id`, `positions|position_int` read **as string**, `url`, `similarity`, `vector_similarity`, `term_similarity`, `doc_type_kwd|doc_type`, `document_metadata`), `vector` (citations), `DocAggs` | `Datasets`, `Question`, `page=1`, `size=12`, `top_k=1024`, `similarity_threshold=0.1`, `vector_similarity_weight=0.3`, `rerank_candidates_count` default, and when a search app is named all of `DocIDs, UseKG, CrossLanguages, Filter, TenantRerankID, RerankID, Keyword, SearchID` (`ask_service.go:65-82,172-193`; `internal/service/ask_service.go:35-39`) | as E4 |
| E6 | Search completions `POST /api/v1/searches/:search_id/completions` (`router.go:439`, `handler/search.go:338-410`) → `AskService.StreamWithOptions` | In-app search page (`api.ts:323`) | as E5; pin `TestSearchCompletionNamesTheForkRefusal` (`handler/searchbot_fork_test.go:89`) | as E5 | as E5, datasets from `search_config.kb_ids` (`service/search.go:312-317`), options from `BuildAskStreamOptions` incl. `SearchID` (`search.go:355`) | as E4 |
| E7 | Chat mindmap `POST /api/v1/chat/mindmap` (`router.go:336`, `handler/chat.go:170-219`) → `runMindMap` → `RetrievalTest` | Web search page mindmap (`web/src/pages/next-search/hooks.ts:85-86`, `chatsMindmap`) | `RetrievalTest` guard; pin `TestRetrievalRoutesAnswerTheForkRefusal` case "chat mindmap" (code 103) | `RetrievalTestResponse.Chunks[*]["content_with_weight"]` only (`mindmap.go:174-185`), then an LLM step | `mindMapRetrievalRequest` (`mindmap.go:146-172`): `page=1`, `size=12`, `top_k` (cfg, 1024), `rerank_candidates_count` (cfg, 100), `similarity_threshold` (cfg, 0.2), `vector_similarity_weight` (cfg, 0.3), `doc_ids` (cfg), `meta_data_filter` (cfg), `search_id`, `rerank_id` (cfg); datasets = `search_config.kb_ids` ∪ request (`chat.go:204`) | as E4 |
| E8 | Searchbot mindmap `POST /api/v1/searchbots/mindmap` (`router.go:215`, `searchbot.go:359-431`) → `runMindMap` | Shared search page `mindmapShare` (`api.ts:454`, `next-search/hooks.ts:85`) | as E7; pin case "searchbot mindmap" | as E7 | as E7 (request `kb_ids` only) | as E4 |
| E9 | `DatasetService.SearchDatasets` (`service/dataset/search.go:28-355`) via `POST /api/v1/datasets/search` and `POST /api/v1/datasets/:dataset_id/search` (`router.go:386-387`, `handler/dataset.go:1216`) | **Lab web retrieval test** (`web/src/utils/api.ts:269`, `services/knowledge-service.ts:170-208`, `hooks/use-knowledge-request.ts:155,1201,1245`), in-app search page result list (`next-search/hooks.ts:160,210`), HTTP API | `search.go:143` (built `dataset/service.go:56`); pins `TestSearchDatasetsRefusesForkProfileDatasets` (`dataset/search_fork_test.go:15`), `TestRetrievalRoutesAnswerTheForkRefusal` case "dataset search" | `SearchDatasetsResponse{Chunks, DocAggs, Labels, Total}` returned as JSON; chunks already renamed with the same 7-key mapping as the seam (`search.go:357-380`) and floats in Python format (`:347`) | `dataset_ids`, `question`, `page`, `page_size`/`size`, `rerank_candidates_count` (64; 100 with search_id), `document_ids`/`doc_ids`, `use_kg` (warn-and-skip), `knn_top_k`/`top_k` (1..2048), `knn_num_candidates`, `cross_languages`, `search_id`, `metadata_condition` (→ manual filter), `meta_data_filter`, `rerank_id`, `keyword`, `highlight`, `similarity_threshold` (0.2), `vector_similarity_weight`/`keywords_similarity_weight` (0.3), `include_knowledge_compilation`, `knowledge_compilation_scope` (`service/dataset_types.go:42-66`); the web sends `chat_id` too (`knowledge-service.ts:200`) | multi-tenant allowed (`search.go:118-138`); same embedding model (`:147`) |
| E10 | MCP tool `retrieval` → `mcpRetrieval` (`handler/mcp_retrieval.go:51-210`) → `SearchDatasets` | MCP clients (API transport and standalone, `handler/mcp_server.go:42-61`) | `search.go:143`; **no pin** | `SearchDatasetsResponse.Chunks` re-shaped in `mcpRetrievalResult` (`mcp_retrieval.go:210-228`: `dataset_id|kb_id`, `document_keyword`, `document_id`) | `dataset_ids` (empty → all accessible, `:61-77`), `question`, `document_ids`, `page`, `page_size`, `top_k`, `similarity_threshold`, `vector_similarity_weight`, `rerank_id`, `rerank_candidates_count` = `mcpRerankCandidatesCount`, `keyword` (`mcp/server.go:30-31`) | the all-datasets default makes mixed calls the normal case |
| E11 | `POST /api/v1/retrieval` → `DatasetsHandler.SearchDatasets` only when the fork route is off (`router.go:342-344`) | HTTP API | `search.go:143` | as E9 | as E9 | as E9. With `fork_sidecar.query` on, this path is the fork's own (`router.go:196-198`) |
| E12 | Dify `POST`/`GET /api/v1/dify/retrieval` (`router.go:743-744`, `handler/dify_retrieval_handler.go:176-421`) | Dify external knowledge API | `dify_retrieval_handler.go:237` (built `:170`) answers HTTP 500 with `common.CodeServerError` (500, `common/error_code.go:53`) and the refusal text; pin `TestDifyRetrievalRefusesForkProfileDatasets` (`handler/dify_retrieval_fork_test.go:22`) | `nlp.RetrievalResult.Chunks` (map): `doc_id`, `similarity` (float64), `docnm_kwd`, `content_with_weight` (`:349,389,408-410`); docs re-read from `DocumentDAO.GetByIDs` (`:361`), metadata from `SearchMetadataByKBs` (`:372`) | one `knowledge_id`, `query`, `retrieval_setting.top_k` (1..1024 → `PageSize` and `KNNTopK`), `retrieval_setting.score_threshold` (→ `SimilarityThreshold`), `metadata_condition` (Go metadata → doc ids or `NoMatchDocIDSentinel`, `:272-284`), `use_kg` (Go KG pipeline on the doc engine, `:325-344`); `RerankCandidatesCount=max(pageSize,64)`, rank features | single dataset |
| E13 | nlp backstop `RetrievalService.Search` (`service/nlp/retrieval.go:735-737`, built `:51`) | every nlp `Retrieval` caller, incl. chat (`chat_pipeline.go:803`, already behind `ErrForkChat`) | `TestRetrievalSearchBackstopRefusesForkProfileDatasets` (`nlp/retrieval_fork_test.go:17`) | internal | internal | - |

Not entries (excluded with reach evidence): `agentic_rag` locate/compiled-evidence search and its grep/BM25/KG/list
tools reach fork datasets only from chat (importers `service/chat_pipeline.go`, `agentic_pipeline.go`, `chat.go`; guard
`chat_pipeline.go:282-294`, `ErrForkChat`) → WP4. Agent `wiki_query` (`registry.go:47`, `agent/tool/wiki_query.go`) has no
fork guard and reads wiki compile products (WP1/WP2).

## 3. Seam table

Seam input: a JSON body decoded by `decodeBody` (`route.go:297`), keys as below; identity `UserID`; `Deadline` (default
`now+600 s`, `route.go:35,103-105`). Seam output: `{code:0, data:{total, chunks[], doc_aggs[], total_scope,
total_relation, aggregation_scope}}` or a fork/lab error envelope; `rerank_fallback:true` beside `code`/`data` when the
rerank fell back (`route.go:706-710`). Chunk keys (union over the goldens): `id, content, content_ltks, dataset_id,
document_id, document_keyword, doc_type_kwd, image_id, important_keywords, positions, page_num` (list), `mom_id,
similarity, term_similarity, vector_similarity, highlight, modality, source_branch, vision_hit, vision_scope,
vision_crop_v, vision_region_chunk_id_kwd, display_image_id, display_positions, expansion_image_id,
expansion_positions, expansion_scope, expansion_source_chunk_ids, grounded_bbox, grounded_image_id,
group_display_highlight, group_display_image_id, group_display_kind, artifact_*` (6 keys), `cited_content_with_weight,
document_metadata, source_chunk_ids_kwd, source_pdf_sha256, source_region_provenance`. `doc_aggs` items `count, doc_id,
doc_name`.

### 3a. Request side

| Seam field (route.go line) | E1-E3 agent | E4-E8 RetrievalTest family | E9-E11 SearchDatasets family | E12 dify |
|---|---|---|---|---|
| `dataset_ids` list of strings, each `AccessibleE(kb, user)` (`:316-338`) | CONVERT: names resolved Go-side to ids first (`retrieval_nlp.go:459`) | MATCH | MATCH | CONVERT (one id → list) |
| every dataset fork-profile (`RefuseProfile`, `datasets.go:14-26`) | MISSING for mixed (none in the lab, surprise 7) | same | same; MCP default all-datasets is mixed whenever a non-fork dataset exists | single dataset: n/a |
| one embedding model (`embeddingAgreement`, `:352`) | MATCH (`validateEmbeddingModels`) | MATCH (`chunk.go:216-224`) | MATCH | n/a |
| `question` string, strip; empty or whitespace-only → empty success (`:355-372`) | MATCH for non-empty; an empty `Query` already returns nil, nil before the call (`retrieval_nlp.go:182-184`) | MATCH for non-empty. Empty input differs: `RetrievalTest` rejects an empty question without stripping, so whitespace passes (`chunk.go:175-177`), while the seam answers an empty success | MATCH for non-empty. Empty input differs: `SearchDatasets` rejects an empty question without stripping (`search.go:29-31`) | MATCH for non-empty. Empty input differs: an empty `query` gets HTTP 400 (`dify:213-215`) |
| `page` (default 1), `page_size` ≤ 100 (`:133-173`) | CONVERT: page=1, `page_size=TopN` (agent nav 40: OK) | MATCH (Ask/mindmap 12; searchbot `size` ≤ 100 by `common.ValidatePagination`, `searchbot.go:196`, `common/pagination.go:14,48-53`) | MATCH. The handlers check pagination (≤ 100) before the service (`handler/dataset.go:1264-1266` → `:1372-1376` `validateSearchParams` → `ValidatePagination`; MCP `mcp_retrieval.go:56`), so an over-100 page never reaches a seam | **MISSING**: `top_k` up to 1024 is the page size (`dify:251-258`) |
| `document_ids`/`doc_ids`, each owned by the datasets (`:373-395`) | CONVERT: `DocScope` + meta-filter result. When named manual conditions match nothing, `ApplyMetaDataFilter` returns `[NoMatchDocIDSentinel]` (`service/metadata_filter.go:758-761`) and the enhancer forwards it (`retrievalbridge/enhancer.go:74`). The seam then answers "The datasets don't own the document" instead of an empty answer | CONVERT, with the same sentinel error (`chunk.go:315-317`) | CONVERT, with the same sentinel error (`search.go:256-258`). In addition, SearchDatasets appends dataset ids into `DocIDs` for compilation scope (`search.go:326-329`), which gives the same error | CONVERT, but `NoMatchDocIDSentinel` (`:282`) gives the same error instead of an empty answer |
| `meta_data_filter` manual/auto/semi_auto, `metadata_condition` (`:401-426`) refused | CONVERT: applied Go-side before the call (`retrieval_nlp.go:262-272`); pass resulting doc ids only. Depends on Q5 | CONVERT (`chunk.go:302-320`) | CONVERT (`search.go:244-259`) | CONVERT (`:272-284`) |
| `similarity_threshold` (default 0.2, `:427`) | MATCH (agent value; nav 0.2, hybrid 0.2) | MATCH (0.0 searchbot default `chunk.go:479`, Ask 0.1, mindmap 0.2) | MATCH (0.2) | MATCH (`score_threshold`) — see R-S rows |
| `vector_similarity_weight` (default 0.3, `:431`) | CONVERT `1-KeywordsSimilarityWeight`; **MISSING** the VectorOnly leg (`retrieval_nlp.go:378`) and the no-embedding leg (`:408-410`) as distinct modes | MATCH | MATCH (handler resolves `keywords_similarity_weight`) | not passed (seam default 0.3; upstream nlp default) |
| `top_k`/`knn_top_k` > 0 (`:435-445`), `knn_num_candidates` ≥ top_k (`:446-456`) | CONVERT (`TopK` or `4*TopN`) | MATCH | MATCH (Go clamps 1..2048; seam does not clamp) | CONVERT (`top_k`) |
| `rerank_candidates_count` ≥ `page*page_size` (`:457-474`) | CONVERT (agent value or omitted) | MATCH. Defaults: searchbot retrieval 64, or the search app's value / 100 (`chunk.go:235-256`); Ask and search completions `DefaultAskRerankCandidatesCount` = 100 with or without a search app (`ask_service.go:36,167-170`); mindmap config-or-100 (`mindmap.go:150`) | MATCH | CONVERT: `max(pageSize,64)`; fails `page_size>100` first |
| `include_knowledge_compilation` bool (`:475-478`) | CONVERT for `ExcludeCompiled`; **MISSING** `OnlyOriginalText` (`available_int=1` + no compile, `retrieval_nlp.go:417-421`) as a distinct filter | n/a (not filtered) | CONVERT for `include_knowledge_compilation`; **MISSING** `knowledge_compilation_scope` (`scope_kwd`, `search.go:382-396`) | n/a |
| `highlight` (`:479-492`) | MATCH (false) | MATCH | MATCH | n/a |
| `rerank_id` string resolved against `kb.TenantID` (`:514-525`) | CONVERT: pass the ref, not `*models.RerankModel` | CONVERT; `tenant_rerank_id` has no seam key | CONVERT | n/a |
| embedding model: resolved by the seam from the kb row (`:510`) | CONVERT: entry's `EmbeddingModel` object dropped | same | same | same |
| `cross_languages` refused (`:526-528`) | CONVERT: rewrite Go-side, pass the question | CONVERT (`chunk.go:343-351`) | CONVERT (`search.go:263-270`) | n/a |
| `keyword` refused (`:529-531`) | n/a | CONVERT (`chunk.go:353-361`) | CONVERT (`search.go:271-283`) | n/a |
| rank features / `tag_kb_ids` refused per dataset config (`:532-537`) | **MISSING**: `RankFeature` labels (`retrieval_nlp.go:288`) have no seam key; tag datasets refused | same (`chunk.go:373-374`) | same (`search.go:286-287`) | same (`dify:290`) |
| `use_kg` refused (`:677-679`) | MISSING (agent refuses it already, `retrieval.go:178-183`) | MISSING (upstream warns and skips) | MISSING (same) | MISSING (upstream runs the Go KG pipeline) |
| `toc_enhance` refused (`:674-676`) | n/a | n/a | n/a | n/a |
| `search_id` refused (`:313-315`) | n/a | CONVERT: send resolved params, never the id (E4-E8) | CONVERT (E9 web in-app search) | n/a |
| `reference_metadata`/`include_metadata` enrichment refused (`:683-685`) | n/a | n/a | n/a | n/a (dify enriches Go-side, Q5) |
| model endpoints http-only allow list (`:572-574,733-813`, R14) | MISSING for https cloud models until WP4/R14 | same | same | same |
| identity `UserID` + `AccessibleE` (`dao/kb.go:380-400`) | CONVERT: user from ctx or canvas `sys.user_id` (`retrieval_nlp.go:204-227`) plus `CheckCanvasDependencies`; predicate differs (Q4) | CONVERT: `CheckResource(OperationUse)` (`chunk.go:186-192`); beta-token user (Q4) | CONVERT (`search.go:122`) | CONVERT (`dify:229`) |
| tenants: several allowed, first-appearance order (`:496-502`) | entry refuses several (`retrieval_nlp.go:199`) | MATCH | MATCH | single |
| `Deadline` (600 s) | CONVERT: agent ctx deadline | CONVERT: Ask/mindmap have their own (mindmap LLM 10 min `mindmap.go:74`) | CONVERT | CONVERT |

### 3b. Response side

| Seam output | `runtime.RetrievalChunk` (E1-E3) | map consumers (E4-E12) |
|---|---|---|
| `id` | CONVERT to `ID` (`translateChunk` reads `chunk_id`) | MATCH for E9-E11 (API names) and for `NewSourcedChunks` on `id`; CONVERT for dify (`doc_id`, `docnm_kwd`, `content_with_weight`) and mindmap (`content_with_weight`) |
| `content` | CONVERT to `Content`; but see `cited_content_with_weight` | as above |
| `cited_content_with_weight` (R-V0) | **MISSING** slot; inv-165 citation text differs from `content` on page-scope vision hits | passes through for E4/E9 JSON; `NewSourcedChunks` ignores it (picks `content`) → Ask cites OCR text |
| `document_id`, `document_keyword`, `dataset_id` | CONVERT to `DocumentID`, `DocumentName`, `DatasetID` | MATCH for E9-E11. CONVERT for dify (`doc_id`, `docnm_kwd`) and for Ask and search completions (E5, E6): `NewSourcedChunks` reads `document_id` and `dataset_id`, but not `document_keyword`, only `docnm_kwd|document_name` (`chunk_types.go:205`). Without the conversion the document name is empty (`kb_prompt.go:42,104`) |
| `image_id` | MATCH `ImageID` (page image id on vision hits) | MATCH |
| `positions` (list of `[page,x0,x1,y0,y1]`) | MATCH (`Positions any`) | MATCH JSON; Ask's `getStr` reads it as string → "" (pre-existing for upstream lists too) |
| `page_num` (list) | CONVERT/MISSING: `PageNum int` from `page_num_int` | passes through |
| `chunk_order_int` | **MISSING** (absent from every golden chunk) → `ChunkIndex` 0; deep-read sorting in `agentic_rag/helper.go:198-201` (chat only) | n/a |
| `mom_id` | MATCH `MomID` | MATCH. `RetrievalByChildren` then promotes nothing with seam keys (no engine-name `doc_id`), or calls the Qdrant engine and is refused if the keys are renamed back (surprise 2, Q2) |
| `url` | MISSING (not in the fork chunk) | MISSING |
| `doc_type_kwd` | MATCH `DocType` | MATCH |
| `similarity`, `term_similarity`, `vector_similarity` (R-S) | MATCH types, but vision similarity is rank-derived (golden `vc1`: 0.01639… = 1/61 on all three); `docs/develop/vision_rag_goal.md:43` "no threshold may rely on it" | same; dify returns it as `score` to Dify, which thresholds it client-side |
| `vector` | stripped by the seam (`route.go:680-682`); none of E1-E3 reads it | **MISSING** for Ask citations (E5/E6, `ask_service.go:282-287`); `hydrateChunkVectors` (E4-E8) returns before any engine read because no chunk carries a vector, so the dimension stays 0 (`chunk.go:558-569`) |
| `highlight` | no slot (agent passes highlight=false) | MATCH |
| vision lane: `vision_hit`, `vision_scope`, `vision_crop_v`, `vision_region_chunk_id_kwd`, `modality`, `source_branch` (R-V1) | **MISSING** slots | passes through E4/E9 JSON; dropped by `ChunksFormat` (Ask), dify, mindmap |
| display/expansion/grounding: `display_image_id`, `display_positions`, `expansion_image_id`, `expansion_positions`, `expansion_scope`, `expansion_source_chunk_ids`, `grounded_bbox`, `grounded_image_id`, `group_display_*` (R-V2) | **MISSING** slots; agent references (`retrieval.go:532-567`) carry none | passes through E4/E9; dropped by Ask/dify/mindmap |
| `artifact_*`, `source_chunk_ids_kwd`, `source_pdf_sha256`, `source_region_provenance`, `document_metadata` (R-V3) | MISSING slots | pass through E4/E9; `document_metadata` read by `NewSourcedChunks` |
| `doc_aggs[]{count, doc_id, doc_name}` | no slot (agent builds its own from chunks, `retrieval.go:571-600`) | MATCH keys (`RetrievalTestResponse.DocAggs`) |
| `total` | no slot | MATCH |
| `total_scope`, `total_relation`, `aggregation_scope` | extra | extra (not read) |
| `labels` | n/a | **MISSING** from the seam; `RetrievalTestResponse.Labels`/`SearchDatasetsResponse.Labels` are Go `LabelQuestion` output |
| error envelope (`code` 100/102/401 + `message`, lab `"lab refused <code>: …"` / `"lab failure <code>: …"`) | CONVERT to a Go error | CONVERT to each entry's envelope/SSE error |
| `rerank_fallback: true` | no slot | no slot (seam logs it, `route.go:715-723`) |

## 4. Writers and readers beyond retrieval exposed by a lift

| Path | What it does on a fork dataset | In/out of WP3 | Reach evidence |
|---|---|---|---|
| `nlp.RetrievalByChildren` (`nlp/retrieval.go:1092-1160`) | Depends on the key names (Q2). With seam keys (no engine-name `doc_id`) every chunk is kept and nothing is read (`retrieval.go:1113-1127`): parents are silently never promoted. With engine keys, the parent lookup `Search{Filter:{id,doc_id}}` is refused by Qdrant (2-key filter), logged as a warning, and the children are kept | **In** (runs inside E4, E9-E12 after the ranked call) | callers `chunk.go:460`, `search.go:342`, `dify:322`; engine rule `docengine.go:365-367` |
| `RetrieveByChildren` via the agent enhancer (`retrieval_nlp.go:310-312`) | delegates to `nlp.RetrievalByChildren` (`retrievalbridge/enhancer.go:108-117`), so the same dependency on key names applies | **In** (E1-E3) | `retrievalbridge.NewEnhancer` (`server/api/server.go:148`) |
| `hydrateChunkVectors` → `FetchChunkVectors` (`chunk.go:464,530-569`, `chunk/vector.go:78`) | No engine read on a seam answer: the seam strips `vector` from every chunk, so `dim` stays 0 and the function returns before `FetchChunkVectors` (`chunk.go:558-569`). Vectors stay absent and Ask loses its citations (surprise 6) | **In** (E4-E8), as a no-op to account for, not as a refusal | `chunk.go:464` |
| `MetadataService.GetFlattedMetaByKBs` / `ApplyMetaDataFilter` / `SearchMetadataByKBs` / `LabelQuestion` | Go metadata store and tag labels over fork datasets; the seam says the document metadata store "is not served by the lab" (`answers.go:207,221`) | **In** as an open question (Q5): decides whether the Go-side pre-steps are valid for fork datasets | `chunk.go:305-320,373-374`, `search.go:244-259,286-287`, `dify:272,290,372`, `retrieval_nlp.go:262-272,288` |
| Mindmap LLM step (`mindmap.go:71-95`) | Go `ModelFactory.NewChatModel` with `search_config.chat_id` or tenant default; prompt from chunk text | **In** for the input shape (`content_with_weight`); model egress is WP4/R14 (Q6) | `mindmap.go:80-87` |
| Ask/search-completion LLM step and `InsertCitations` (`ask_service.go:239-293`) | Go chat model stream; citations need vectors + Go embedder | **In** for the chunk input; LLM egress WP4 (Q6) | `ask_service.go:239,282-287` |
| Keyword/cross-language/meta-filter LLM calls (`chunk.go:276-361`, `search.go:221-283`, `retrieval_nlp.go:256-285`) | Go chat model before retrieval | Out of WP3 transport (WP4 egress); in WP3 as "pre-step stays Go-side" | same lines |
| Dify KG `graph.NewPipeline(...).Retrieval` (`dify:330-338`) | doc-engine KG reads on Qdrant | Out (KG/use_kg is WP2/WP4); stays refused or MISSING | `dify:325` |
| Dify document and metadata re-read (`dify:361,372`) | `DocumentDAO.GetByIDs`, `SearchMetadataByKBs` | In (reads MySQL rows that exist for fork documents; metadata per Q5) | `dify:358-384` |
| Chunk list and keyword chunk search (`GET .../documents/:doc/chunks`, `router.go:410` → `ChunkHandler.ListChunks` → `ChunkService.List`) | Refused by the engine on fork datasets. `List` never sends the filter-only `doc_id` shape: without keywords it sets an `OrderBy` (`chunk.go:865-870`), with keywords `MatchExprs` (`:876-878`), and the `Filter` always has two keys, `doc_id` and `must_not` (`:921-924`). `qdrant.DocEngine.Search` refuses all three (`docengine.go:355-357,365-367`). There is no fork route or `ForkSettingsMode` branch for it | Out of WP3: a listing read with no `ErrForkRetrieval` guard and not a retrieval entry. It belongs with the Go chunk list/get work (WP7, `readiness_plan.md` WP7 row "GROUP/compile point exclusion in Go chunk list/get") | `chunk.go:860-924`; `docengine.go:355-367` |
| Agent grep/BM25/list/outline/graph tools (`agentic_rag`) | direct doc-engine reads, unguarded, Qdrant refuses ranked shapes | Out: chat-only reach behind `ErrForkChat` (WP4) | section 1 |
| Agent `wiki_query` | unguarded wiki reads | Out (WP1/WP2) | `registry.go:47` |
| Canvas state `SetRetrievalReferences` (`retrieval.go:273-275`) → agent citation grounding | writes references from `RetrievalChunk` | **In**: only the fields in `referenceChunksFromRetrieval` survive (R-V rows MISSING) | `retrieval.go:532-567` |
| Dataset navigation nav tree (`nav.GetNavService().Search`, `dataset_navigation.go:223`) | reads nav rows written by the datasetnav builder through the doc engine | Out: the builder is WP1 (`readiness_plan.md:46`, `nlp/datasetnav.go:879,933,958,1331`); only the content-recall fallback is WP3 | `dataset_navigation.go:219-291` |

## 5. Existing tests pinning the refusal, and production usage

Pins that flip when the entries are served: the 10 test files that reference `ErrForkRetrieval`, plus the Qdrant
pin `docengine_fork_test.go`, which matches the route text:

| Test (file:line) | Entry | Flips when |
|---|---|---|
| `TestNLPRetrievalAdapterRefusesForkProfileDatasets` (`agent/tool/retrieval_fork_test.go:68`) | E1-E3 | the agent adapter serves fork datasets |
| `TestAgentToolsCarryTheForkRefusal` (`agent/tool/retrieval_fork_test.go:96`) | E1, E2 | same |
| `TestDatasetNavigationIsRefusedBeforeTheNavSearch` (`agent/tool/retrieval_fork_test.go:148`) | E3 | the tool's own guard is lifted |
| `TestAgentHybridSearchCarriesTheForkRefusal` (`agent/component/agent_fork_test.go:60`) | E2 | agent adapter |
| `TestCanvasRunCarriesTheForkRefusal` (`agent/canvas/fork_refusal_test.go:47`) | E1 via canvas | agent adapter |
| `TestRuntimeAdapterCarriesTheForkRefusal` (`agent/retrievalbridge/runtime_adapter_fork_test.go:21`) | runtime bridge | agent adapter |
| `TestRetrievalTestRefusesForkProfileDatasets` (`service/chunk/retrieval_fork_test.go:32`) | E4-E8 | `RetrievalTest` guard lifted |
| `TestAskServiceNamesTheForkRefusal` (`service/ask_service_fork_test.go:20`) | E5, E6 | the `errors.Is(ErrForkRetrieval)` branch (`ask_service.go:199-201`) loses its source |
| `TestSearchBotAskNamesTheForkRefusal`, `TestSearchCompletionNamesTheForkRefusal`, `TestRetrievalRoutesAnswerTheForkRefusal` (`handler/searchbot_fork_test.go:64,89,133`) | E5, E6, E7, E8, E4, E9 | use fakes returning `ErrForkRetrieval`; they keep passing as handler error-mapping tests unless removed with the error |
| `TestSearchDatasetsRefusesForkProfileDatasets` (`service/dataset/search_fork_test.go:15`) | E9-E11 | `SearchDatasets` guard lifted |
| `TestDifyRetrievalRefusesForkProfileDatasets` (`handler/dify_retrieval_fork_test.go:22`) | E12 | dify guard lifted |
| `TestRetrievalSearchBackstopRefusesForkProfileDatasets` (`service/nlp/retrieval_fork_test.go:17`) | E13 | only if the adapter replaces the nlp call path rather than bypassing it before nlp |
| `TestSearchRefusalsNameTheForkRoute` (`engine/qdrant/docengine_fork_test.go:14`) | engine | only if ranked search moves into the Qdrant engine (WP1 territory); a bypassing adapter leaves it |

No pin: E10 (MCP), E11 (`/retrieval` with the fork route off).

Production usage recorded in the audits: canvases 6, 3 with retrieval; lab none; search apps (Ask, search completions,
mindmaps) none (`docs/develop/go_migration_execution.md:1208-1211`, cited as GME:989-997/1061-1064 in `status_A5.md:73-74`,
line numbers since drifted). Dify, MCP, the web retrieval test and `/datasets/search`: **not recorded** in the readiness
audits (unknown, not zero).

## 6. Open questions for the design

| # | Question | Evidence |
|---|---|---|
| Q1 | One result type for two consumer families: `runtime.RetrievalChunk` (agent) vs `map` chunks (RetrievalTest, SearchDatasets, dify). Which layer does the adapter replace: nlp `Retrieval` (map in/out, `nlp/retrieval.go:124`), the agent `RetrievalService` (`runtime/retrieval.go:119-121`), or each entry? | Surprise 4; section 1 caller lists |
| Q2 | Key names: does the adapter answer engine names (`chunk_id`, `content_with_weight`, `doc_id`, `docnm_kwd`, `kb_id`) or API names (`route.go:286-294`)? SearchDatasets renames again (`search.go:357-380`); dify and mindmap read engine names only. Ask and search completions read the document name only as `docnm_kwd|document_name` (`chunk_types.go:205`). The answer also decides whether `RetrievalByChildren` silently skips or is refused (Q9). | Surprise 3 |
| Q3 | How does the adapter reach the Shell (built and hidden in `startForkRetrieval`, `fork_retrieval.go:163-176`), and what do entries answer when `fork_sidecar.query` is off (`fork_retrieval.go:86-87`)? Raw body in, envelope out (`route.go:54-64`, `answers.go:13-16`): serialise a body, or call below `serve` (Delegations + `Worker.Retrieve`, `route.go:618-628`)? | Surprises 8, 9 |
| Q4 | Authorization: seam = `AccessibleE` owner-tenant or team member on `UserID` (`dao/kb.go:380-400`); entries = `CheckResource(OperationUse)`, agent `CheckCanvasDependencies` and canvas `sys.user_id` reconciliation (`retrieval_nlp.go:204-241`), beta-token searchbots/agentbots (`router.go:207-224`) and MCP self-host identity (`mcp_server.go:66-84`). Which user id does each pass, and are the predicates equal for shared canvases and team datasets? | Section 3a identity row |
| Q5 | Are Go-side pre-steps valid on fork datasets: metadata filter and enrichment (`MetadataService`), tag labels (`LabelQuestion`)? The seam refuses manual metadata and enrichment because "the document metadata store is not served by the lab" (`answers.go:207,221`). | Section 4 metadata row |
| Q6 | Model egress of the Go-side LLM steps (mindmap, Ask, keyword, cross-language, auto meta filter) and of https embedding/rerank in the worker (R14, `route.go:750-752`; `status_A5.md:75`). WP3 depends on WP4/R14 for cloud models? | Section 3a endpoint row |
| Q7 | Thresholds on rank-derived vision scores: every entry passes a `similarity_threshold` (0.0 to 0.2; dify `score_threshold`); the seam applies it inside the fork; golden vision similarity is 1/61. Does the fork's vision lane exempt itself from the threshold, and must the adapter or Dify (which receives `score`) avoid thresholding it? | `vision_rag_goal.md:43`; golden `vc1`; section 3b R-S |
| Q8 | Vision and citation fields (R-V0..R-V3) have no slot in `runtime.RetrievalChunk` or in Ask's `ChunksFormat`. Which consumers must carry them (agent references for rf-chat/web citations, Ask references), and must `content` be replaced by `cited_content_with_weight` (inv-165)? | Surprise 5; `kb_prompt.go:31-55`; `retrieval.go:532-567` |
| Q9 | Parent promotion (`RetrievalByChildren`, `RetrieveByChildren`) on seam answers. With seam keys it silently promotes nothing; with engine keys (Q2) it is refused by Qdrant. Should it be skipped because the fork already handles `mom_id` (does the fork promote children?), or served through WP1? `hydrateChunkVectors` is not part of this question: it never reaches the engine on a seam answer (`chunk.go:558-569`). | Surprise 2; section 4; Q2 |
| Q10 | Ask citations need chunk vectors the seam strips (`route.go:680-682`): accept no markers (and skip the wasted sentence embedding), or carry vectors? | Surprise 6; `citation.go:68-80,249-269` |
| Q11 | Documents-scope mismatches: SearchDatasets appends dataset ids to `DocIDs` (`search.go:326-329`). Every metadata-filtering entry forwards `NoMatchDocIDSentinel` when named conditions match nothing: the agent enhancer, RetrievalTest, SearchDatasets and dify (`metadata_filter.go:758-761`; `enhancer.go:74`; `chunk.go:315-317`; `search.go:256-258`; `dify:282`). The seam rejects unowned ids (`route.go:381-395`), so each of these becomes an error instead of an empty answer. | Section 3a document_ids row |
| Q12 | Page/window limits: seam `page_size` ≤ 100 and `rerank_candidates_count ≥ page*page_size`; dify passes up to 1024 per page. Cap, page through, or refuse? | `route.go:135,169,466-473`; `dify:251-258` |
| Q13 | Modes without a seam key: agent VectorOnly and no-embedding (`retrieval_nlp.go:378,408-410`), `OnlyOriginalText`, `knowledge_compilation_scope`, rank features, `tenant_rerank_id`, `labels` in the response, `use_kg`. Refuse by name or map? | Section 3 MISSING rows |
| Q14 | Mixed fork/non-fork calls: the seam refuses them (`RefuseProfile`), upstream refuses them; MCP defaults to all datasets (`mcp_retrieval.go:61-77`). Keep a named refusal, split the call, or filter? On the Qdrant engine non-fork datasets cannot be searched at all. | Surprise 7 |
| Q15 | Multi-tenant: seam accepts several tenants (`route.go:496-502`), the agent adapter refuses them (`retrieval_nlp.go:199-201`). Keep the agent's single-tenant rule? | Section 3a tenants row |
| Q16 | Dataset navigation: only the content-recall fallback is retrieval; the primary nav-tree path needs nav rows the datasetnav builder writes through the doc engine (WP1). Is E3 in WP3 without WP1? | `dataset_navigation.go:219-291`; `readiness_plan.md:46` |
| Q17 | Error mapping: which entry answers which envelope for lab refusals/failures (dify answers HTTP 500 / `CodeServerError` for the guard today, `dify:237-239`; Ask an SSE error; agent a tool error)? | `answers.go:155-161`; section 2 refusal column |
