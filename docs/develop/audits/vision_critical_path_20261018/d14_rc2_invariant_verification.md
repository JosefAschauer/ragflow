# SUMMARY (read first)
No invariant is BROKEN by the rc2 merge. No regression found beyond the three the main agent already fixed.
Pre-existing gaps (present at rc1 / c38ed47c8, belong in the production bug register or lab follow-ups, not regressions):
 1. L24/L23: DELETE /api/v1/tenant/chunk_store {kb_id} (and /tenant/metadata_store) drops a fork dataset's text points / doc-meta with no forkrun guard, lease, counter or ledger handling (service/tenant.go:281-296 -> qdrant DropChunkStore docengine.go:595).
 2. L31: file-manager rename (file_folder.go:570 -> renameLinkedDocuments :617-633) renames linked fork documents without the fork_rename_indexed probe; L31's "every rename caller on qdrant refuses" is false.
 3. L30: agent tool wiki_query has no fork guard; qdrant refuses its search and the error is swallowed -> empty answer instead of a named refusal (no model call).
 4. knowledge_compile consumer has no fork-profile guard; D6/L4 hold only because qdrant refuses contributions.Get ({id,type_kwd,available_int}) before any LLM/write. Recommend an explicit refusal.
Latent (new in rc2, unreachable for fork datasets today): L12 — internal/agentic_rag/tool_search_metadata.go renders raw metadata incl. `outline` (no DocumentAttributes); reachable only through agentic chat, which the fork chat guard refuses.
Open data risk: rc2 migrateTenantModelMaxTokens may add max_tokens to tenant_model.extra; VisionModelResolver and ResolveForkIndexModel read model extra first -> index-mode max_tokens may change (merge-log CHECK still open; query lab tenant_llm vs catalog before --migrate).
ANCHOR-STALE (doc updates): cmd/fork_retrieval.go, cmd/fork_admission.go, cmd/ragflow_server.go startServer/runSyncer, runAdmin/setLogger -> internal/server/{api,syncer,admin}; `cmd` pin location of TestForkAdmissionWiring/TestForkValidateWiring -> internal/server/api; build.sh file-list rule obsolete; L30 pin TestReasoningChatIsRefusedBeforeTheHarness -> TestAgenticChatIsRefusedBeforeTheAgent and L30 guard list lacks the agentic branch; L6 "Acquire is unchanged" false (now (bool,error)); L17 COVERAGE.md lacks the new language arg; pre-existing: L18 pin TestCreateDatasetStoresTheForksFullConfig never existed (nearest TestCreateForkDatasetStoresTheValidatedDump), L5 pin file fork_canonical_chain_test.go gone since L4.
Dead code noted: KnowledgebaseDAO.Accessible (test-only callers), sync_document_lock.go (no callers).

# D14 rc2 invariant verifier report (in progress)

Worktree /home/jo/rf/ragflow_go-d14-rc2 @ 080249e96 (merge 58fc184ee; base 14bb02ee4; lab pre-merge c38ed47c8).
Split: L30 enumeration -> scratchpad/l30.md (fork A); writers L2/L4/L15-L18/L23/L24/L27/L31/L32 -> scratchpad/writers.md (fork B);
the rest below (main). Final sections merged at the end.

## Pin inventory (all invariants)
- Every Test* name in go_lab_rebase_prompt.md checked against `func Test*` at HEAD (360 names, prefix patterns expanded).
- Lab-only Go tests (in c38ed47c8, not in rc1) missing at HEAD: exactly 4 —
  TestKnowledgebaseDAO_GetKBByNameSkipsInaccessibleDuplicates, TestKnowledgebaseDAO_GetKBByUserFollowsAccessible (lookups deleted upstream; logged),
  TestReasoningChatIsRefusedBeforeTheHarness (-> TestAgenticChatIsRefusedBeforeTheAgent), TestTenantCanReachProviderTenantFollowsJoinRule (-> TestModelTenantReachFollowsJoinRule). All four are in the merge log.
- Lab-only Python tests lost: none. vision_sidecar diff c38ed47c8..HEAD empty.
- Named pins that do not exist (stale names in the prompt):
  - L18 `TestCreateDatasetStoresTheForksFullConfig` — absent at HEAD AND at c38ed47c8 (pre-existing stale name; nearest: TestCreateForkDatasetStoresTheValidatedDump).
  - L30 `TestReasoningChatIsRefusedBeforeTheHarness` — renamed (merge log), prompt L30 pin list not updated (L36 names the new one).
  - L5 pin file `internal/ingestion/service/fork_canonical_chain_test.go` — absent at HEAD, c38ed47c8 and rc1 (pre-existing: deleted with ApplyForkCanonical per L4).

## Stale file anchors
- `cmd/fork_retrieval.go`, `cmd/fork_admission.go` (L13 SV-c line 407, L30 1575-1579, L31 1689, L32 1867-1869/1942) -> internal/server/api/fork_{retrieval,admission}.go (+ fork_admission_test.go holds TestForkAdmissionWiring/TestForkValidateWiring; prompt says "`cmd` (TestForkValidateWiring)", "`cmd` (TestForkAdmissionWiring)").
- `cmd/ragflow_server.go` `startServer`/`runSyncer` (L32 1942) -> internal/server/api/server.go startServer (fork starts at :200-221, SetForkRetrieval :366), internal/server/syncer/server.go.
- `runAdmin` / `setLogger` (L33 1973, 2025, 2040) -> internal/server/admin/server.go + bootstrap.SetLogger.
- L30/L32 "build.sh compiles the server from an explicit file list: keep cmd/fork_*.go on it": obsolete. build.sh:797-798 lists cmd/ragflow_server.go cmd/deepdoc_server_ee.go only; fork startup is now an imported package (internal/server/api), so the list rule no longer applies to it (rule still valid for any new cmd/ main file).

## Per-invariant verdicts (main agent part)

- L1 HOLDS. `git diff c38ed47c8 HEAD -- vision_sidecar` empty; vendor_tool verify true (main agent). Pins in vision_sidecar/test_vendor.py present.
- L3 HOLDS. Sidecar unchanged; Go `validExecuted` at internal/visioncanonical/validate.go:166, index.go:283 (visioncanonical diff vs c38ed47c8 empty).
- L5 ANCHOR-STALE (pre-existing, not from rc2). Pin file internal/ingestion/service/fork_canonical_chain_test.go is absent at HEAD, c38ed47c8 and rc1 (deleted with ApplyForkCanonical, L4); L5 text still names it and ApplyForkCanonical. The chain itself is unchanged: doc_state.go and document_metadata.go have no diff vs c38ed47c8; the live pin is L19's TestForkRunOutlineReachesDocumentMetadata. Update L5's pin line.
- L6 HOLDS, text ANCHOR-STALE in one sentence. Doc-engine metadata writers outside the engines are the same five sites as c38ed47c8 (document_metadata.go:68/137, forkrun/purge.go:121, dataset/crud.go:795 (was :730), admin/user_delete.go:408); no new rc2 writer. AcquireWithin/Renew/Owned unchanged (redis.go:989/1022/1036). Stale: "Acquire is unchanged for its existing callers" — rc2 changed `DistributedLock.Acquire` to `(bool, error)` and SpinAcquire to surface SETNX errors (redis.go:951-975); its callers are upstream's (oceanbase/vastbase schema, syncer/connector_lock.go:73), none lab. Pins present (metadata_lock_test.go:179/210, kvrocks/lock_test.go, lock_integration_test.go, doc_state_test.go:121).
- L7 HOLDS. internal/utility/metadata.go, doc_state.go and their tests have no diff vs c38ed47c8. codegraph callers of UpdateMetadataTo: mergeDocMetadata, applyBuiltInMetadata, indexdoc/process.go mergeChunkMetadata (:172), forkrun foldMetadata — all the lab port; no rc2 replace-semantics merge remains. Pins TestSplitCombinedMetadataValues/TestPythonStr (common/metadata_utils_test.go:67/103) present.
- L8 HOLDS. `delimiterChild` validate.go:239/272; sidecar unchanged.
- L9, L10 HOLD (sidecar byte-identical; Python-only anchors).
- L11 goal statement, no anchor. See L12/L30 findings for new rc2 features (agentic RAG, compiled knowledge) that are not yet fork-parity-ported (they are refused or unguarded on fork datasets, see l30.md).
- L13 HOLDS, ANCHOR-STALE text: SV-c paragraph (line 407) names `cmd/fork_retrieval.go` -> internal/server/api/fork_retrieval.go (file content identical to c38ed47c8's cmd version except `package api`). Pins TestForkQdrantTextSparseConfig (server/config/fork_sidecar_config_test.go:235), TestTOCIndexRequestIsWhatTheSidecarReads (forkrun/toc_test.go:105), TestGatewayCheckpointRead* (3) present.
- L14 HOLDS (config): docker/compose.go-{app,app.q1e,egress,lab,stack}.yml unchanged vs c38ed47c8 (`git diff --stat` lists none of them). Note for operator rule D6: rc2 adds LLM-driven features that can reach the paid chat model through the api's extra_hosts (agentic RAG, knowledge_compile consumer in the ingestor, kg_service); whether they can run over fork datasets is in l30.md / writers.md.
- L19 HOLDS. Selector is the first branch of defaultRunDocumentTask (ingestion_service.go:1222-1227, before any pipeline/executor); ingestion_service.go diff vs c38ed47c8 is only utility->common renames. rc2's new canvas components (pdf_vision_dispatch.go, media_dispatch.go, vision_enhancement*.go) run only inside the executor after the selector. runForkDocument stages no compile event (fork_document.go:225, forkPipelineResult has no CompiledVariants). Pins present.
- L20, L21, L22, L25, L26, L28 HOLD. `git diff c38ed47c8 HEAD` is empty for internal/ingestion/forkrun, internal/ingestion/forkindex, internal/visioncanonical, tools/golabforkindex and vision_sidecar; every anchor symbol found (runProcess, VisionSettings, planEnvelope, validVisionFields, visionRun/visionAttempt/indexRange, VisionRuntimeLease/VisionWait/ErrVisionRuntimeBusy, earlySettingsCheck, checkSettingsGeneration, checkTOCResult, forkParserID, surrogateString, checkUpsert, IndexTOC/validateTOC). fork_document.go changes only ResolveForkIndexModel/ContextLength (merge log; max_tokens equality is in writers.md). L28 alias: pipeline.builtinAliases() returns entity.BuiltinParserAliases() (builtin_registry.go:141-143). rc2's ingestion_parser_config_migration.go:73-90 keys a target table by both "general" and "naive"; it maps stored parser ids to DSL node names (no parser id is produced), so it is not a second alias table for the three fork-bound sites.
- L29 HOLDS as amended by the operator decision (superseded bullet). codegraph: `AccessibleE` callers = forkquery registry.go:281 Recheck, forkquery/route/store.go:86, kb.go:371 (+tests); `IsJoinedTenant` only via AccessibleE. Observation: `KnowledgebaseDAO.Accessible` (kb.go:371) now has test callers only (AGENTS.md: dead production surface). Pins present.
- L33 HOLDS. internal/server/admin/server.go:95-99: SetLogger, then `adminService.Bootstrap(args.InitSuperUser)` with the error returned. No InitDefaultAdmin anywhere; rc2 diff of internal/admin and internal/server/admin adds no password/superuser code. Lab ports of cmd/ragflow_server.go (14bb02ee4..c38ed47c8: Bootstrap, L32 syncer note, three fork starts, SetForkRetrieval) all present in internal/server/{admin,syncer,api}. ANCHOR-STALE: `runAdmin`/`setLogger` (lines 1973, 2025, 2040) -> internal/server/admin/server.go `bootstrap.SetLogger`.
- L34 HOLDS. pyvalue in handler/document.go:751 (`pyvalue.Repr(ids)`), dataset/helpers.go pythonStringListRepr (pyvalue.StrRepr), agent.go pythonHistoryRepr/renderUserHistoryValue, document_dataset_update.go UnmarshalJSON:620 / ValidationValue:964, rest_api.go restAPIPyValue/restAPIItemRepr (29 pyvalue call sites in these files). Pins present (incl. the r7 file document_dataset_update_r7_test.go).
- L35 HOLDS (sidecar and internal/forkquery unchanged except forkquery/labdata importer, which is not the answer path).
- L12 HOLDS on the lab's paths; NEW rc2 render path that ignores the structural filter (conditional on reachability, see l30.md):
  internal/agentic_rag/tool_search_metadata.go (new in rc2; absent at rc1 and c38ed47c8): `metadataKnownFields` (:274-285) takes every key of
  `MetadataService.GetFlattedMetaByKBs`, which creates the field entry before its type switch (service/metadata.go:247-255), so a stored
  `outline` (a list of dicts) becomes a "known" key; `metadataContextDocs` (:310-340) then returns each matched document's raw metadata for
  those keys (`MetadataForDocIDs`, metadata.go:157, no `DocumentAttributes`) in the tool's JSON for the model — up to 20 documents' outlines.
  Outlines are stored only by fork runs (L5/L10), so this matters exactly when the agentic metadata tool can reach a fork-profile dataset.
  The lab paths are intact: AttachDocMetaToChunks (metadata.go:392/403 DocumentAttributes), formatChunkEntry (kb_prompt.go:109);
  chat_pipeline.go:2528 renders ck["document_metadata"], which only AttachDocMetaToChunks fills (metadata.go:415/418); OpenAI route enriches
  through EnrichChunksWithDocMetadata (openai_chat.go:715); MCP retrieval's raw attach (handler/mcp_retrieval.go:221) is pre-existing (rc1:224),
  JSON to the client, and behind SearchDatasets' fork guard.

### Impact checked (main agent)
- `codegraph callers AccessibleE`, `codegraph callers Accessible`, `codegraph callers IsJoinedTenant` (L29)
- `codegraph callers acquireSyncDocumentLock` -> 0 callers (L36)
- `codegraph callers UpdateMetadataTo` (L7)
- git grep for doc-engine metadata writers (UpdateMetadata/InsertMetadata/DeleteMetadata) at HEAD vs c38ed47c8 (L6)
- git grep for metadata render sites: `["document_metadata"] =`, DocumentAttributes, MetadataForDocIDs (L12)
- `git diff c38ed47c8 HEAD --stat` over every lab-owned anchor dir (forkrun, forkindex, visioncanonical, forkquery, forksettings, tools, admin/bootstrap, pyvalue, qdrant engine, metadata files, ingestion/service, docker lab compose)
- `git diff 14bb02ee4 c38ed47c8 -- cmd/ragflow_server.go` vs internal/server/* (lab cmd edits ported)
- Test-name inventory: func Test* at HEAD vs prompt names; lab-only tests (c38ed47c8 minus rc1) missing at HEAD
  L12 reachability (from l30.md): internal/agentic_rag is reached only via agentic_rag.Run <- ChatPipelineService.agenticRag (agentic_pipeline.go:185) <- AsyncChat (chat_pipeline.go:300), after the fork chat guard (:258-270). So the outline leak is LATENT for the lab (no fork dataset reaches the tool); it is a real L12 gap for any future path that opens agentic chat to fork datasets (Gate Q2 parity), and should get DocumentAttributes in metadataContextDocs or the "known" set when that lands.

---
# Part B: L30 (fork A, scratchpad/l30.md, merged verbatim)
# L30 fork findings (in progress)

## Facts established
- No HTTP route added rc1->rc2 (internal/router/router.go diff only removes routes: /v1/document/*, /v1/chunk/list|update, /v1/file/*, searches/:id/completion, tenant/list). So new reach is only inside existing entries.
- internal/rag/agentic-rag/** (incl. runtime tool_search/doc_fetch/kbinfos/...) and internal/agent/retrievalbridge/harness.go are DELETED in rc2. Replaced by internal/agentic_rag/* (new), reached only via agentic_rag.Run <- ChatPipelineService.agenticRag (service/agentic_pipeline.go:58,185) <- AsyncChat (chat_pipeline.go:300).
- AsyncChat callers (codegraph): ChatSessionService.AsyncChat (chat_session.go:58), OpenAIChatCompletions (openai_chat.go:142), BotService.ChatbotCompletion (bot_completion.go:296). AsyncChatSolo only from AsyncChat.
- AsyncChat fork guard: chat_pipeline.go:258-270, after hasKBs, BEFORE agentic branch (:297-301), before AsyncChatSolo and before the goroutine (models bound at Phase 4). Scope = chat.KBIDs; agentic Run uses chatDatasetIDs(chat) (agentic_pipeline.go:191). OK.

## Entry-point table (HEAD 080249e96)
Legend: method/shape on qdrant -> N = native (filter-only {doc_id}, one index, one kb; GetChunk), R = ErrUnsupported refusal.

| entry | reader / shape | fork guard (file:line) | engine | model call before refusal | verdict |
|---|---|---|---|---|---|
| POST /chats/:id/completions, sessions (ChatSessionService.AsyncChat chat_session.go:58) -> ChatPipelineService.AsyncChat | nlp.Retrieval, RunSQL (useSQL :3359, fetchAggregateChunks :4073), toc_enhancer, KG, FetchChunkVectors {id} | chat_pipeline.go:258-270 (before agentic branch :297, AsyncChatSolo :304, goroutine/Phase 4 models) | R | none | OK |
| NEW agentic chat (agent_mode / reasoning level agentic) -> agenticRag (agentic_pipeline.go:58) -> agentic_rag.Run(:185, DatasetIDs=chatDatasetIDs(chat)) -> tools grep_chunks/list_chunks (GrepAdapter: SearchByRegexp, qdrant does not implement regexpSearchable -> ErrRegexpNotSupported), search_bm25_chunks/doc_outline (Bm25Adapter.SearchBm25 bm25_service.go:132 match search -> R), graph_explore/kg (kg_service.go:401,445,527 -> R), search_chunks/locate_search/semantic (runtime.GetRetrievalService -> RuntimeAdapter -> NLPRetrievalAdapter guard), navigate_tree (nav router, embeds), navigate_structure/compiled_knowledge, citations fetchChunksByIDs (agentic_reference.go:155, after Run) | same AsyncChat guard, reached first | R/none | none (guard precedes Run and every tool) | OK |
| OpenAI route OpenAIChatCompletions (openai_chat.go:142) | -> AsyncChat | AsyncChat guard | | none | OK |
| /chatbots/:dialog_id/completions BotService.ChatbotCompletion (bot_completion.go:435) | -> AsyncChat; coded error keeps code (:437-440) | AsyncChat guard | | none (persistChatbotQuestion :432 precedes, same as pre-merge c38ed47c8:442) | OK |
| POST /datasets/search, /datasets/:id/search, MCP ragflow_retrieval (mcp_retrieval.go:67 -> SearchDatasets), dify? no | DatasetService.SearchDatasets -> nlp.Retrieval (search.go:327) | dataset/search.go:139-144 after CheckDatasetAccess, before ValidateDatasetEmbeddingModels / model resolve | R | none | OK |
| /searchbots/retrieval_test, both mindmaps (handler/mindmap.go:56), Ask (ask_service.go:195 via RetrievalTest), search app /searches/:id/completions (handler/search.go:393 -> AskService.StreamWithOptions; PrepareCompletion only reads model name) | ChunkService.RetrievalTest | chunk/chunk.go:204-209 after checkDatasetAccess (:185), before embedding/model factory use | R | none (Ask retrieves before LLM) | OK |
| dify /dify/retrieval | handler/dify_retrieval_handler.go | :227-231 after CheckAccess, before NewEmbeddingModel (:252) | R | none | OK |
| agent canvas Retrieval component, tools retrieval/search_my_dataset, hybrid/vector/bm25_search (agentic_search.go:111), runtime adapter | NLPRetrievalAdapter.Search | retrieval_nlp.go:230-235 after CheckCanvasDependencies + permission CheckResource, before validateEmbeddingModels / model resolve / metadata filter LLM / cross-language / LabelQuestion | R | none | OK |
| agent tool dataset_navigation_by_tree | nav search (embeds topic) + retrieval | dataset_navigation.go:167-176 after CheckCanvasDependencies, before ns.Search (:221) | | none | OK |
| backstop nlp.RetrievalService.Search | | nlp/retrieval.go:705 | R | n/a | OK |
| agent tool wiki_query (wiki_query.go:84, rc1 path, 7-line rc2 diff) | wikisearch AvailableFor Search Filter {type_kwd, available_int} | NONE | R -> AvailableFor false -> empty result `{"chunks":[]}` | none | no model call, but silent empty instead of a named refusal (pre-existing since rc1, not new) |
| dataset CheckEmbedding (dataset/embedding.go:40; rc1) | sample Search Filter {kb_id, available_int} | none | R before any embed API call (model only constructed :26) | none | OK (pre-existing) |
| chunk CRUD Get (chunk.go:574 GetChunk), List (chunk.go:835) | GetChunk N; List filter-only | none | N for doc-scoped list / get | none | management read, not retrieval; L17 lists GetChunk native by design (pre-existing) |
| nav clusters ListNavClusters/Children (dataset_artifact_service.go:979,993), GetKnowledgeGraph (handler/dataset.go:781), dataset_structure_graph, wiki artifacts | compiled-row reads, filtered on compile/graph kwd | none | R | none | pre-existing rc1, no model call |
| skills search, memory | own indexes | n/a | R (L17: memory, skills unsupported) | | out of dataset scope |

Other readers: KNNScores has no callers; RunSQL only from chat_pipeline (after guard); qdrant Client.QueryHybrid/QueryVisionCascade only via VisionStore (no non-test callers); ScrollPoints only engine-internal + fork_vision_settings.

## L30 "on a rebase" checklist
- Route outside AuthMiddleware: router.go:65-72,206 (SetForkRetrieval), registered internal/server/api/server.go:366 after router.NewRouter; startForkRetrieval/Admission/Validate at server.go:200/208/216. HOLDS.
- sendSSECodedError in ChatSessionService: chat_session.go:1162-1163, def :1738. HOLDS.
- BotService.ChatbotCompletion coded errors: bot_completion.go:437-440. HOLDS.
- Ask named text: ask_service.go:199. /searchbots/ask hadError rule: handler/searchbot.go:318-332. HOLDS.
- Guard fields set by constructors: chat_pipeline.go:73, chunk.go:131, dataset/service.go:50, retrieval_nlp.go:169, dataset_navigation.go:100, dify:164, nlp/retrieval.go:51. HOLDS.

## Pins
All L30/L36 pins present (internal/forkquery/route, forkquery, worker, router fork_retrieval_test.go, handler dify/searchbot/error tests, service chat_fork_test.go incl. TestAgenticChatIsRefusedBeforeTheAgent, ask_service_fork_test.go, agent/tool retrieval_fork_test.go, retrievalbridge, canvas, component, engine/qdrant docengine_fork_test.go, plus *RefusesForkProfileDatasets in chunk, dataset, nlp).
MISSING: TestReasoningChatIsRefusedBeforeTheHarness (harness.go deleted upstream; superseded by TestAgenticChatIsRefusedBeforeTheAgent, recorded in L36 but L30's pin list still names it).

## Stale anchors in L30 text
- go_lab_rebase_prompt.md:1575 `cmd/fork_retrieval.go (startForkRetrieval)` -> internal/server/api/fork_retrieval.go.
- :1577-1580 build.sh explicit-file-list rule: build.sh:797-798 now lists only cmd/ragflow_server.go cmd/deepdoc_server_ee.go; fork files are in package internal/server/api, so the rule is obsolete (also :1869 in L32).
- :1663 TestReasoningChatIsRefusedBeforeTheHarness -> TestAgenticChatIsRefusedBeforeTheAgent.
- (also L13 :407 `cmd/fork_retrieval.go`; L31 :1689 and L32 :1867,1942 `cmd/fork_admission.go`, `cmd/ragflow_server.go startServer/runSyncer` -> internal/server/api/fork_admission.go, internal/server/api/server.go, internal/server/syncer/server.go; pins TestForkAdmissionWiring/TestForkValidateWiring now in internal/server/api/fork_admission_test.go, not `cmd`.)
- L30 text should add the new agentic chat branch (agenticRag / internal/agentic_rag) to the guarded-entry list (L36 has it).

## L30 verdict: HOLDS (guards in place, no new bypass); ANCHOR-STALE for the cmd/ paths, the build.sh list rule and the harness pin name.
Pre-existing (not a regression): wiki_query agent tool has no fork guard; on qdrant it answers an empty result silently (engine refusal swallowed by AvailableFor), no model call.

## Impact checked
- codegraph callers AsyncChat; codegraph callers AsyncChatSolo
- codegraph callers Search --file internal/engine/engine.go --limit 60 (42 callers; each classified rc1 vs NEW via git grep at 14bb02ee4: NEW = agentic_rag kg_service graphRowsExist/kgSearchRaw/loadPassages, bm25_service SearchBm25, chunk.nextSourceChunkOrder (write path), forkrun imageRefs (lab))
- codegraph callers GetChunk --file internal/engine/engine.go
- codegraph callers KNNScores --file internal/engine/engine.go (none); codegraph callers RunSQL --file internal/engine/engine.go
- codegraph callers QueryHybrid; QueryVisionCascade; ScrollPoints
- codegraph callers HydrateChunkVectors; codegraph callers fetchChunksByIDs
- grep: ErrForkRetrieval|ErrForkChat|AnyForkProfile|ForkGuard (all guard sites); GetGrepService|GetBm25Service|GetKgService|GetRetrievalService users; files holding engine.DocEngine in agent/agentic_rag/service/handler; nav.GetNavService users; router diff rc1->rc2.

---
# Part C: writers L2/L4/L15-L18/L23/L24/L27/L31/L32 + knowledge_compile (fork B, scratchpad/writers.md, merged verbatim)
# Writers fork (L2 L4 L15 L16 L17 L18 L23 L24 L27 L31 L32)

## Running notes
- DocEngine interface rc1->rc2: only CreateChunkStore/InsertChunks gained `language`; RegexpSearchRequest type added (read path, parent's L30 scope). qdrant CreateChunkStore/InsertChunks/IndexDocument/BulkIndex/DeleteDocument/RunSQL/KNNScores = unsupported (docengine.go:81-101). L4/L15/L17 hold on the write surface.
- Upstream delete call sites using qdrant-native shapes ({id,kb_id}, {doc_id,kb_id,available_int}) exist in knowledge_compile, dataset_artifact_service, datasetnav, wiki_refresh; all pre-existing at rc1; ids come from Search reads that qdrant refuses unless the filter is doc_id-only. clearParseResults' tail deletes (document_parse.go:289-295) run after forkGuard.Purge under the guard.
- PRE-EXISTING gap (not rc2): FileService.renameLinkedDocuments (internal/service/file/file_folder.go:617-633, rc1 line 529) renames linked documents via documentDAO.UpdateByID without the L31 fork_rename_indexed probe; L31 says "every rename caller on qdrant refuses" -> false for file-manager rename of a linked fork document with points.
- PRE-EXISTING gap (rc1 had the route, router.go:306 / rc1 :289): `DELETE /api/v1/tenant/chunk_store {kb_id}` (handler/tenant.go:302, CheckAccess OperationUpdate) -> TenantService.DeleteChunkStore (service/tenant.go:282-296) -> qdrant DropChunkStore(kb) deletes the dataset's text points with no forkrun guard, no lease (L24), no SQL counter change, ledger/inventory/vision untouched. Same for `DELETE /tenant/metadata_store` (doc-meta collection). Marked "Internal API only for GO" but served on the authenticated v1 group.
- Connector rebuild (service/connector.go:1234 guard+purge before DeleteChunks; dao RebuildConnector deletes rows), sync prune (SyncPruneService -> DocumentService.DeleteDocument -> deleteDocumentFull, guarded), connector unlink (dao/connector.go:183-197 only drops connector2kb + cancels logs) all hold.
- acquireSyncDocumentLock: defined only in service/document/sync_document_lock.go:17, no caller (dead upstream helper; AGENTS.md would delete it). StartParseOptions BeforePurge/Publish/AfterEnqueue wired (sync_document.go:159, 247-251).
- L27: BatchUpdateDocumentStatus (document_dataset_update.go:29..) ChunkNum>0 guard + forkrun.SetVisionDocAvailability + revertStatusToggle on all branches; updateDocumentStatusOnly (document_parse.go:729) unconditional mirror + revert. HOLDS.
- Dataset/document metadata/config PUTs keep refuseForkMetadataConfig (service/dataset/metadata.go:33,128).
- rc2 migrations (run in migrateSchema before the fork migrations, database.go:309-316, shared marker mysql_migration v1.0.0-rc2): migrateIngestionParserConfigs rewrites only knowledgebase.parser_config / document.parser_config (ingestion_parser_config_migration.go:249-320); never touches fork_dataset_profile / fork_document_config. Fork readers use the profile/doc-config only: forkrun planConfigs (runner.go:605-619), forkquery store join (route/store.go:104-127), handler projectForkDocumentList (document.go:1301-1315). L2/L18 HOLD for parser_config.
- RISK (unverified data effect): migrateTenantModelMaxTokens (tenant_model_max_tokens_migration.go backfillTenantModelMaxTokens) adds max_tokens to tenant_model.extra where absent and the legacy tenant_llm value differs from the catalog. Both fork resolvers read model extra first: VisionModelResolver (forkrun/visionmodel.go:118 modelExtra["max_tokens"], else catalog) and ResolveForkIndexModel -> ContextLength (model_factory.go:374-376 extra.max_tokens, else catalog, :419+). On the lab DB the first rc2 --migrate can therefore change the vision/index-mode max_tokens sent to the sidecar vs production's resolution. Check: SELECT tenant_llm rows of the lab tenant with max_tokens != catalog, before the migrate. Merge-log open CHECK (index max_tokens == pre-merge) still open.

## knowledge_compile consumer (added scope from main agent)
- Pre-existing at rc1 (14bb02ee4 already has startDatasetKnowledgeCompile, documentKnowledgeCompileTypes, PublishDeleted in the parse clear); not an rc2 regression. No fork-profile guard anywhere in internal/ingestion/knowledge_compile or task/knowledge_compiler_wiring.go (grep -i fork: only an unrelated comment).
- Publishers vs L24 guard: clearParseResults publish (document_parse.go:304) inside the guard (defer Release at :238); RemoveDocumentKeepFile: variants read before the guard (document_crud.go:325, read-only), publish :369 under the guard (:332/:336); deleteDocEngineData (:472/:498) runs inside deleteDocumentFull's guard (:276/:280); status toggle publish (document_dataset_update.go:133, document_parse.go:760) has no guard (L27 toggle takes none by design); admin user delete publishes with nil variants after the SQL delete (user_delete.go:100-118), so its events carry no variant filter.
- What the consumer can do on qdrant for a fork dataset: processBatch (consumer.go:515) -> prepareWikiContributionDiff (wiki_contribution.go:281): LoadDocProducts is a doc_id-only Search (reader.go:163-170, NATIVE read on qdrant, read-only), then contributions.Get (wiki_contribution.go:65-77) searches with Filter {id, type_kwd, available_int} -> qdrant Search refuses (docengine.go:364, filter must be exactly {doc_id}) -> batch returns an error before any LLM, embedding or engine write. Only reportProgress SQL writes (dataset compile progress log) happen first. So today it is stopped by the engine contract by accident, not by a guard; any upstream change that lets a batch reach the LLM merge would bypass D6. Recommend an explicit fork-profile refusal at the consumer claim (or not publishing for fork-profile datasets). Not verified: RebuildDataset (consumer.go:326) entry points and whether a failed claim is retried in a tight loop (log noise).

## Verdicts
- L2 HOLDS (rc2 migrations never touch fork tables; runner/forkquery read profile/doc-config only).
- L4 HOLDS (qdrant InsertChunks/CreateChunkStore/IndexDocument/BulkIndex unsupported; no new route into chunkIndexWriter found).
- L15 HOLDS (no new content writer reaches qdrant; gateway untouched by merge).
- L16 HOLDS (resetDocumentForRun called in PrepareValidatedRun, ingestion_task_service.go:277/310).
- L17 HOLDS; ANCHOR-NOTE: COVERAGE.md does not mention the new `language` argument of CreateChunkStore/InsertChunks (both still refused). Anchors global.go:72, environments.go:154, config.go:216 present.
- L18 HOLDS (start check database.go:176; models in both lists database.go:273-275/384-386; deletes remove fork rows; errForkSettingsNotBackfilled names docker/entrypoint.sh; entrypoint.sh:117, launch_backend_service.sh:221, restart_ingestor.sh:34, build.sh:1139 migrate first). ANCHOR-STALE (pre-existing, not rc2): pin `TestCreateDatasetStoresTheForksFullConfig` does not exist at HEAD, at c38ed47c8 or rc1; nearest is `TestCreateForkDatasetStoresTheValidatedDump` (service/dataset/fork_routes_test.go:107). RISK: rc2 migrateTenantModelMaxTokens may change model extra max_tokens read by fork resolvers (see above).
- L23 HOLDS (guard sites unchanged: deleteDocumentFull, RemoveDocumentKeepFile, clearParseResults, UpdateDatasetDocument, deleteDataset, connector rebuild, file delete, admin user delete).
- L24 HOLDS for every listed path; PRE-EXISTING bypass: DELETE /api/v1/tenant/chunk_store (and /tenant/metadata_store) drops a fork dataset's points with no guard (see above). Sync prune goes through deleteDocumentFull (guarded).
- L27 HOLDS.
- L31 HOLDS (handler/dataset.go:251/442 and handler/document.go:1630 take the fork route before upstream's DropUnscopedParserConfigKeys at document.go:1694 / crud.go:128 / update.go:143; upstream create refuses at crud.go:25; metadata/config PUTs refused). PRE-EXISTING gap: file-manager rename (file_folder.go:570-573 -> renameLinkedDocuments :617-633) renames fork documents without the fork_rename_indexed probe. ANCHOR-STALE: `cmd/fork_admission.go` (startForkValidate) and pin location `cmd` (TestForkValidateWiring) moved to internal/server/api/fork_admission.go / fork_admission_test.go.
- L32 HOLDS (Upsert hooks wired; acquireSyncDocumentLock has no caller - dead file service/document/sync_document_lock.go). ANCHOR-STALE: `cmd/fork_admission.go`, `cmd/ragflow_server.go startServer/runSyncer`, pin `cmd (TestForkAdmissionWiring)` and the build.sh list rule -> internal/server/api/fork_admission.go (+_test), internal/server/{api,syncer}/server.go; build.sh:798 no longer lists fork files (they are a package now), so the "keep cmd/fork_*.go on build.sh's list" rule is obsolete.

## Impact checked
- codegraph callers -l 60 InsertChunks
- codegraph callers -l 60 GuardForkDocuments / GuardDocumentsByID / HoldGuard / WithGuard
- codegraph callers updateDocumentNameOnly; codegraph callers updateDocumentStatusOnly; codegraph callers RebuildConnector
- grep (interface methods codegraph misses): .InsertChunks/.CreateChunkStore/.BulkIndex/.IndexDocument/.UpdateChunks/.UpdateMetadata/.InsertMetadata/.CreateMetadataStore/.DeleteChunks/.DropChunkStore/.DeleteDocument( outside internal/engine; Delete(&entity.Document|Knowledgebase); documentDAO.Update*; Model(&entity.Document{}); "name" writes; publishers of knowledge_compile
- git diff 14bb02ee4 ac29b4b29 -- internal/engine/engine.go internal/engine/types; --name-status A-files under internal/cmd

Main-agent spot check of the L24 tenant chunk_store finding: service/tenant.go:281-296 calls DropChunkStore(ragflow_<tenant>, kbID) with no fork guard; qdrant DropChunkStore deletes every point with that kb_id (docengine.go:595-601); route existed at rc1 (router.go:288-291 at 14bb02ee4). Confirmed pre-existing.
