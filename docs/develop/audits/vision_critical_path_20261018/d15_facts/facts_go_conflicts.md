# Go conflict inventory (explorer, read-only, 2026-11-03; callers by rg; raw hunks in hunks.txt)

28 still-conflicted Go files, 56 hunks (excluding the files already resolved and document_dataset_update.go).

## Flagged
1. entity/types.go h1-h5: BIT COLLISION. Lab ModelTypeVisionRetrieval (1<<7), ModelTypeVisionRerank (1<<8)
   (cf43e46ec, D24a) vs rc3 ModelTypeDecision (1<<7, 5a6b09406). Lab tests pin stored values 130/272.
2. service/chat_session.go h2: rc3 sendSSEError(ctx, streamChan, msg); lab 2-arg calls at :1155 and :1217 (outside hunks).
3. dataset/crud.go h1: rc3 ErrPipelineVersionEmpty, resolvePipelineVersionID, 5-arg LoadPipelineDSL, BuildParserConfig
   returns (JSONMap, error), GetDefaultModelRefsForUser. Lab call sites outside hunks: crud.go:423, :429,
   internal/forkquery/labdata/columns.go:442.
4. dataset/crud.go h2: rc3 llmID from GetDefaultModelRefsForUser (early return on error); lab uses tenant.LLMID
   (field dropped in rc3 with the tenant default-model columns).
5. dataset/crud.go h4: rc3 Transaction + permission GrantResourceOwner around kbDAO.Create.
6. dataset/crud.go h5: datasetListItemToMap(latestByCanvas, kb) + operator_permission; lab 1-arg + forkDatasetKeys.
7. dataset/crud.go h6: DeleteMetadata filter: lab {"id": docIDs} fail-closed; base {"doc_id"} warn; rc3 {"kb_id": kb.ID} warn.
8. dataset/metadata.go h1: rc3 tenantDAO.GetByID early return before the lab's refuseForkMetadataConfig.
9-11. admin/service.go: rc3 ApplyDefaultTenantInviteEnabled before tenant create (h1, h4), superuserPasswordForNewAdmin()
   early return (h3), generated bootstrap password file + env fallbacks (h2) vs lab L33 bootstrap (23e7b724b); working
   tree has two addTenantForAdmin definitions.
12-13. dao/database.go h2/h3: rc3 migrate steps + else-branch early return ("knowledge compilation queues need
   migration") before autoMigrateRuntimeModels; rc3 uses global DB where lab migrateSchema uses the db param;
   initializeSystemSettingsEE(ctx, DB) early return. h4: lab fork models + rc3 removal of API4ConversationReference.
14. handler/searchbot.go h1/h2: rc3 `ok = h.sseWriter.Write(...)`, success frame gated `!hadError && ctx.Err()==nil`; lab `if hadError { return }`.
15. router/router.go h1: RegisterEENoAuthRouter(engine, apiNoAuth, r) (3-arg) + RegisterPublicAgentWebhookRoutes; lab fork /retrieval for every method.
16. document_parser_selection_test.go h1: insertSyncDocument lab 7-arg (staged) vs rc3 test 6-arg -> ours.
17. model_service_test.go h2: AlterProviderInstance now 10 args; lab test passes 9.

## Risk, not flagged
- ingestion/task/pipeline_executor.go h1: rc3 s.deps.DB vs lab dao.DB (injected deps; arch_test guard).
- ingestion/service/ingestion_service.go h2: rc3 injected deps field beside the lab fork runner fields.
- handler/document.go h1: PATCH answer lab SuccessNoMessage after projectForkPatchResponse vs rc3 SuccessWithData(..., "success") (wire).
- storage/oss.go, storage/s3.go h1: rc3 322b72682 moved bodies into shared s3Base; lab ObjectSize/headObjectSize (b804096c6, L21 plan-before-purge) must be ported.
- server/admin/server.go h1: rc3 scheduled validator task + lab Bootstrap after SetLogger -> both.
- chunk_types_test.go h1: rc3 TestGetFloat; getFloat may be gone (67137224a), not verified.
- environments.go: duplicate GetEnvDefaultSuperUserEmail/Nick defs in the tree; rc3 Nick fix.
- kb_prompt.go h2: lab DocumentAttributes (L12) vs rc3 sorted-key iteration -> combine.

## Straightforward (both/ours/theirs)
chat_session.go h1 imports both, h3 ours; handler/chat_session.go imports both; handler/document_test.go both;
indexdoc/process_test.go both; router h2 both; server/config.go both; config/base.go both; chat.go theirs (import);
chat_channel_test.go both (check helper clashes); tags_aggregate_test.go theirs; document_test.go h1 both, h2 theirs,
h3 manual (lab DAO arg + rc3 ctx), h4 both; kb_prompt.go h1 both; model_service_test.go h1 theirs.
Non-hunk breakage: crud.go:423/:429, chat_session.go:1217, forkquery/labdata/columns.go:442.
