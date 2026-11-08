# D16 silent-blend hunt (plan §6) — 2026-11-07

Scope: the non-test files of `d16_facts/silent.txt` (changed on both sides, merged by git without conflict) plus the
web files. Read-only audit. Pre = lab tip 4a3e80608; post = the uncommitted merged worktree. For every Go file the
`git diff 4a3e80608 -- <file>` line count equals `git diff 03c124615 db1cd5929 -- <file>` (upstream's own diff), so no
lab line was dropped by the textual merge; the hunt is therefore about guard order and semantic drift (§6 steps 2-4).

## Per file

- internal/agent/tool/dataset_navigation.go — checked, clean. Upstream only caps `maxDocs` (argument parsing, before
  the tenant/dataset check); the lab `forkGuard` (ErrForkRetrieval) still runs after `CheckCanvasDependencies` and
  before `NavService.Search`; the `errors.Is(err, dao.ErrForkRetrieval)` re-raise after the content-recall retrieval is intact.
- internal/service/dataset/search.go — checked, clean. Upstream: userID from ctx, `CheckResource` replaces
  `CheckDatasetAccess` inside the access loop, `GetDetail(ctx, searchID)`, model calls via `permission.WithTenantID`. All model
  construction (filter chat model, keyword chat model, embedding, rerank) stays after the lab `d.forkGuard(ctx, dao.DB, datasetIDs)`.
- internal/service/dataset/metadata.go — checked, clean. Both `refuseForkMetadataConfig` calls (merged :32, :128) still run
  before the only new upstream model lookup (`ResolveDefaultInfo`, :57, :170) and before the parser_config write.
- internal/agent/tool/retrieval_nlp.go — checked, clean (one note). Upstream now derives the caller from
  `permission.UserIDFromContext` + runtime `sys.user_id` and adds early returns `ErrIdentityMismatch` / `ErrUnauthenticated`
  and a `WithIdentity` ctx rewrite before `CheckCanvasDependencies`/`CheckResource`. All of these are identity/permission
  checks; the lab `a.forkGuard(ctx, db, datasets.kbIDs)` still follows the permission loop and precedes
  `validateEmbeddingModels`/`resolveEmbeddingModel` (no model call moved ahead of it). Lab `db == nil -> dao.DB` and
  `resolveDatasetEntries` intact. Note: an agent run with neither ctx identity nor `sys.user_id` now gets
  `ErrUnauthenticated` instead of `ErrForkRetrieval` on a fork dataset (permission-first, accepted by plan §3).
- internal/service/dataset/helpers.go — checked, clean. `DropUnscopedParserConfigKeys` now keeps only
  `common.IsComponentKey` keys (stricter than `contains ":"`); its callers are `ValidateParserConfig` (crud.go:166,
  update.go:144: upstream create/update, reached only outside `ForkSettingsMode`, handler/dataset.go:254/501) and
  `ValidateDocumentParserConfig` (handler/document.go:1769, the upstream PATCH branch, non-qdrant only). No fork path calls them.
  `extractorNodeMetadata(…, validConfig)` and `canvasAccessibleForUser(ctx, id)` have only upstream callers.
- internal/service/dataset/update.go — checked, clean (rename see S1). Lab side only removed a blank line in
  `lockAccessibleDatasetForUpdate`. Upstream: `UpdateDataset(ctx, id, req)` with identity from ctx, rune-limited name via
  `entity.DatasetNameLimit`, `renameDatasetFolder` inside the transaction, model checks via `permission.WithTenantID`,
  membership `TenantLLMID` preferred over `LLMID` for the parser_config llm_id. The function has no lab guard; with
  `ForkSettingsMode()` it is not reached (handler/dataset.go:501-517 sends every update to `UpdateForkDataset`).
- internal/service/file/file_delete.go — checked, clean. Upstream drops `userID` from `DeleteFiles`/`checkFileTreeAccess`
  and lower-cases four error strings; the lab L24 blocks in `deleteSingleFile`/`deleteFolderRecursive`
  (`forkrun.GuardDocumentsByID` -> `WithGuard`, before `removeFileObject`/`removeFolderObjectsRecursive`) are untouched and
  the permission loop still precedes them. (Message text change "File or Folder not found!" -> "file or Folder not found" is
  an upstream wire change on the file API; no lab guard depends on it.)
- internal/service/nlp/retrieval.go — checked, clean. New upstream early returns in `Retrieval` (caps on
  rerank_candidates_count 1024, knn_top_k 2048, knn_num_candidates 10000) are pure validation and run before `Search`,
  whose first statement is still the lab `guardFork` (merged :736). `PruneDeletedChunks` now also drops chunks with an empty
  `doc_id` and ghost ids (before: kept); it only runs on the upstream engine path (fork datasets are refused by `guardFork`
  first), and `isDatasetCompilationChunk` still keeps compilation artifacts. No lab caller of it.
- internal/service/connector.go — checked, clean. Upstream: identity from ctx (new `ErrUnauthenticated` early returns in
  Create/List/OAuth/ListLogs), `CheckResource`/`Scope` replace the lab-era helpers, connector `user_id` column written on
  create, name rune limit, Google `token_uri` pinned. `RebuildConnector`'s lab L24 sequence is intact in the merged body:
  permission checks -> list docs -> `deleteConnectorDocumentChunks` (`forkrun.GuardForkDocuments` + `Purge` before
  `DeleteChunks`) -> `defer forkGuard.Release()` -> `connectorDAO.RebuildConnector`. No new write ahead of the guard;
  Delete/Update connector add no document deletion.
- internal/service/chat_pipeline.go — checked, clean. Upstream: `userID` removed from `AsyncChat`/`AsyncChatSolo`/
  `agenticRag`/attachment helpers (identity from ctx), `validateChatDatasetAccess(ctx, kbIDs)`, and a large SQL-retrieval
  rewrite (`useSQL`, `addKBFilter`, aggregate chunks). The only pre-guard upstream lines are validation and the dataset
  access check; the lab `s.forkGuard(ctx, nil, kbIDs)` (ErrForkChat) still precedes the agentic dispatch, `AsyncChatSolo`
  and the goroutine; the SQL path runs inside the goroutine after it.
- internal/service/bot_completion.go — checked, clean. Upstream replaces `checkChatPermission` with `CheckResource` +
  `NormalizeHidden` (before the lab W2d B4 guard, permission-first), takes `userID` from ctx after it, and passes a new
  argument to `GetBySessionID(…, true)` after the guard. Lab guard still precedes the session row and the question write;
  the lab `CodedError` mapping after `AsyncChat` is intact.
- internal/service/ask_service.go — checked, clean. Only the `userID` parameter drop on `Retriever.RetrievalTest`/`Stream*`;
  the lab `errors.Is(err, dao.ErrForkRetrieval)` named-refusal text is intact.
- internal/service/document/document_parse.go — checked, clean for the lab blocks; one SUSPECTED below. The lab
  `StartParseDocuments` sequence (checkForkKB -> applyForkVisionToggle -> clearParseResults with L23/L24 guard + L32
  admission -> Publish -> applyForkKB -> IngestDocuments -> AfterEnqueue) is intact. Upstream adds a first-line
  `UserIDFromContext == "" -> ErrUnauthenticated` (before any write, so no guard-order issue). Its callers: the
  document_ingest request path (ctx identity) and three sync_document.go sites; sync_document.go:49 builds
  `permission.WithIdentity(ctx, ownerID, tenantID)` for the connector-sync upsert (merged-in adaptation), so the syncer
  path keeps an identity. `sortedExtractorKeys` -> `common.SortedExtractorKeys` in `applyKnowledgebaseParserConfig`,
  `resolveDatasetModularMetadata` and `resolveDatasetLLMID` is stricter (canonical `Extractor:<id>` only, not
  case-insensitive `extractor:`/`extractor_`); see the metadata_utils.go entry (no non-canonical key exists in the tree).
- internal/service/ingestion_task_service.go — checked, clean. Lab `resetDocumentForRun` (L16), `stopUnstartedTask`,
  detached `supersedeLogTimeout` settle are intact. Upstream: lifecycle event emitter (best-effort reads after each
  transition), `List`/`CreateForDocuments` take identity from ctx (`ErrUnauthenticated`), `MarkFailed(ctx, id, reason)`,
  `RequestStop` split into `stopActiveTask` + new `RequestStopScoped`, `Remove` now settles COMPLETED/FAILED ledgers too.
  The ingestor calls only GetTask/Mark*/PrepareValidatedRun/RecordTerminal/ReloadAndValidateRunIdentity/RequestStop/
  ScheduleCreatedTasks/TransitionTaskToRunning — none needs a request identity.
- internal/ingestion/service/ingestion_service.go — checked, clean. Upstream only threads a failure reason into
  `markFailed` and makes `recordTerminalPipelineLog` pass the run's own pipeline/version binding (without
  `PipelineBindingResolved`, so `pipeline_id` is left as the open row has it). All lab fields (pending enrichment,
  enrichment sweep/marker cursors, VG sweep) and their wiring are untouched.
- internal/ingestion/task/pipeline_executor.go — checked, clean. Lab `stampDocumentAvailability` extraction intact.
  Upstream: `persistResolvedPipeline` before `runPipelineFunc` (non-debug), `LoadCanvasVersionDSL` returns the resolved
  version, and `recordPipelineLog` no longer back-fills `pipeline_id` from the document (writes it only with
  `PipelineBindingResolved`). Only two writers exist (pipeline_executor.go:1064, ingestion_service.go:1416); the fork
  runner writes neither directly.
- internal/service/user.go — checked, clean. Lab U+2018 tenant name intact. Upstream: nickname rune limit on register
  and settings, root folder `user_id`, `GetUserByID(string)`, removal of `SetTenantInfo`/`UserTenantService` (no lab caller
  survives; tree compiles).
- internal/service/document/file2document.go — checked, clean. Lab `InsertDocument(ctx, doc, nil)` call intact. Upstream:
  identity from ctx, background conversion now on `context.WithoutCancel(ctx)` (keeps the request identity the
  converter's `UserIDFromContext` needs; before it was `context.Background()` + explicit userID), document `user_id` set.
- internal/dao/kb.go — checked, clean. Lab `Accessible`/`AccessibleE` intact; upstream `Create` defaults `UserID` to
  `CreatedBy`. Both lab dataset writers go through it (crud.go:261, fork_routes.go:306); the lab importer sets
  `UserID: resourceOwner(...)` itself (forkquery/labdata/columns.go:216).
- internal/dao/user_tenant.go — checked, clean (one note). Lab `IsJoinedTenant`/`GetJoinedTenantIDsByUserID` intact.
  Upstream `GetOwnerByTenantID` no longer returns `gorm.ErrRecordNotFound`: with no owner row it returns a synthetic
  `{UserID: tenantID, TenantID: tenantID}`. Lab readers: `dao.TenantDefaultModels` (its `errors.Is(err, ErrRecordNotFound)`
  branch, tenant_defaults.go:19, is now unreachable; the result differs only by `UserID`, which no caller reads — forkrun
  store.go:31, fork_routes.go:228, migration.go:1561 use `LLMID`) and the merge-added `TenantProviderByName` (its comment
  "gorm.ErrRecordNotFound when the tenant has no owner row" is now only true when no provider row has `user_id = tenantID`).
  Cleanup only, no behaviour risk.
- internal/entity/dataset.go, internal/entity/document.go — checked, clean. Lab `BuiltinParserAliases`/`GoParserID`/
  `LegacyParserID`, `StructurePublished`, `ArtifactEnrichmentVersion` intact. Upstream adds `user_id` (NOT NULL DEFAULT '',
  indexed) to knowledgebase and document. No Go code reads either column (grep: only writers dao/kb.go:131,
  document_crud.go:398, sync_document.go:149); the sidecar's Peewee models lack the column, and the DB default covers any
  sidecar insert. Non-unique index, so the shared-index rule (AGENTS.md) does not require a Peewee counterpart.
- internal/engine/kvrocks/redis.go — checked, clean. Lab `luaRenewIfEqual`, `NewClient`, `NewLock`, `AcquireWithin`,
  `Renew`, `Owned` intact; upstream only deletes `GetOrCreateKey` (no caller in the merged tree).
- internal/router/router.go — checked, clean. Lab `forkRetrieval` (apiNoAuth `/retrieval` + `/retrieval/`, the POST
  fallback only when nil, `/symbol_maps`, `noRoute`) intact. Upstream only swaps `GET /models` to
  `ListModelsForUserInTenant` (per-user providers) and a comment.
- internal/server/api/server.go — checked, clean. Lab fork wiring (wireForkModels, startForkRetrieval + embedding check
  key, startForkAdmission, startForkValidate, startForkAnswer -> `SetForkAnswer`, `r.SetForkRetrieval`) intact and in the
  same order. Upstream: `UserTenantService` construction, `NewModelCallService()`, retrieval adapter constructors via
  `permission.WithTenantID`, `channels.Start(ctx, agentService)`, `bootstrap.SetIngestLog`. None sits between the fork
  starters or changes what they receive.
- internal/server/config.go, internal/server/config/environments.go — checked, clean. Lab qdrant export, redaction
  rewrite, `SaveConfig`, the qdrant doc-engine case and the removed default-superuser env block are intact; upstream only
  adds the `vastbase` meta-database case in both files.
- internal/common/metadata_utils.go — checked, clean. Lab L7 `SplitCombinedMetadataValues` (Python-str dedupe) intact.
  Upstream `ExtractorMetadataConfig` now uses `SortedExtractorKeys`, which accepts only the canonical `Extractor:<id>`
  (before: case-insensitive `extractor:` / `extractor_`). No Go source, template or web file in the tree writes a
  non-canonical extractor key (grep), and fork-profile datasets do not use extractor nodes.
- internal/storage/minio.go — checked, clean. Lab `ObjectSize` intact; upstream rewrites `Health` to a `BucketExists`
  probe (AccessDenied counts as alive).
- go.mod — checked, clean. Lab direct `golang.org/x/sys v0.49.0` kept (go.mod:88). Upstream: office_oxide 0.1.16 (native
  lib must match; already a D16 plan item), `mscfb` direct, `gorm.io/driver/postgres`, infinity replace bump.

### F1 — build.sh enterprise-tag comment contradicts this tree
- UNIT: build.sh (EXTRA_GO_TAGS block)
- VERDICT: FINDING (upstream-inherited, plan §2: log as upstream; documentation only, not a merge action item)
- REASON: upstream rewrote the comment to "This tree carries the enterprise sources, so RAGFLOW_GO_TAGS=ee selects them";
  this tree carries no `*_ee.go` file (`git ls-files | grep _ee` is empty) and AGENTS.md "Enterprise stubs" says
  enterprise code lives only downstream. The pre-merge comment ("'ee' is rejected below") was already wrong: no rejection
  code exists in either version.
- EVIDENCE: build.sh:28-31 (post) vs `git show 4a3e80608:build.sh` same block; `git ls-files | grep '_ee\(_test\)\?\.go$'` -> empty.
- SCOPE: the comment lines only (state that ee builds need the downstream sources). Lab `--migrate` before run
  (build.sh:1161-1162) is intact.

### F2 — dead not-found branch and stale comment after upstream's `GetOwnerByTenantID` change
- UNIT: internal/dao/tenant_defaults.go (lab file; `TenantProviderByName` added during the merge)
- VERDICT: FINDING (cleanup; no behaviour risk)
- REASON: upstream's silent change to `GetOwnerByTenantID` (user_tenant.go:160-162) returns a synthetic
  `{UserID: tenantID, TenantID: tenantID}` instead of `gorm.ErrRecordNotFound` when the tenant has no owner row. The lab's
  `TenantDefaultModels` branch `errors.Is(err, gorm.ErrRecordNotFound)` can no longer fire, and the `TenantProviderByName`
  doc ("The error is gorm.ErrRecordNotFound when the tenant has no owner row") now describes a lookup by
  `user_id = tenantID`. Results used by the fork are unchanged: `TenantDefaultModels` callers (forkrun store.go:31,
  fork_routes.go:228, migration.go:1561) read only `LLMID`; `TenantProviderByName` callers (forkquery route/store.go:192
  via `absent`, which maps `gorm.ErrRecordNotFound` to nil at :79-84; forkrun/chatmodel.go:208; forkrun/visionmodel.go:81)
  now get the provider DAO's `ErrRecordNotFound` for a tenant without an owner row (unless a provider has
  `user_id = tenantID`, the personal-tenant fallback) instead of the membership DAO's — same sentinel, same outcome.
- EVIDENCE: tenant_defaults.go:17-25, :28-37 (post); user_tenant.go:144-165 (post) vs `git show 4a3e80608:internal/dao/user_tenant.go`.
- SCOPE: tenant_defaults.go only (drop the dead branch, fix the comment). Pins that expected the not-found branch, if any,
  follow (dao tests).

### S1 — dataset rename does not rename the dataset folder on the fork-profile engine
- UNIT: internal/service/dataset/update.go `renameDatasetFolder` vs fork_routes.go `UpdateForkDataset`
- VERDICT: SUSPECTED (parity gap, not a merge regression)
- REASON: upstream v1.0.0 renames the dataset's `.knowledgebase/<name>` folder inside `UpdateDataset`'s transaction. With
  `ForkSettingsMode()` the handler sends every dataset update to `UpdateForkDataset` (handler/dataset.go:501-517), which
  has no folder rename, so after a rename the folder keeps the old name. The fork behaves the same: ragflow_p1
  `dataset_api_service.py` renames nothing and later deletes the folder by `File.name == kb.name` (:563), which after a
  rename misses the old folder. Pre-existing fork behaviour, not a merge regression.
- EVIDENCE: update.go:248-260 (rename call), :523-580 (`renameDatasetFolder`); handler/dataset.go:501; ragflow_p1
  api/apps/services/dataset_api_service.py:563.
- SCOPE: production_bug_register.md entry the same session (pre-existing; the fork's delete-by-name misses a renamed
  folder); the lab adopts upstream's rename in fork_routes.go `UpdateForkDataset`. Not part of the merge resolution.

### Note — new dataset-wide stop (`cancel_all`) reaches fork-profile documents
Upstream adds `POST /datasets/:id/documents/stop {cancel_all, run_statuses}` -> `StopParseDocumentsAll` ->
`RequestStopScoped` (document_parse.go:760-842, handler/document.go:1636-1648) and a web control (knowledge-service.ts
`stopAllDocuments`, use-document-request.ts). It applies the same `stopActiveTask` transition as the per-document
`CancelDocParse` -> `RequestStop`, which the lab never guarded either; fork runs see the same cancel flag. No guard-order
issue; listed so the D16 smoke covers one cancel-all on a fork-profile dataset.

## Web files (silent.txt)

- web/src/pages/dataset/setting/index.tsx — checked, clean. `settingPageOf` (index.tsx:58) still routes a detail with
  `fork_profile` to `ForkProfileDatasetSetting` and others to `UpstreamDatasetSetting` (:68-70); upstream only swaps the
  version-list hook inside `UpstreamDatasetSetting`.
- web/src/pages/dataset/dataset/use-dataset-table-columns.tsx — checked, clean. Lab enrichment-override gating on
  `fork_profile` intact; upstream adds `useDatasetEditButtonDisabled` from the `@/ee` seam (upstream #21908; the OSS stub
  returns false, web/src/ee/hooks/logic-hooks/use-permission.ts).
- web/src/hooks/use-llm-request.tsx, web/src/components/model-tree-select.tsx — checked, clean. Lab
  `useSelectLlmOptionsByModelType` and the `vision_retrieval_id`/`vision_rerank_id` type map intact. The lab hook reads
  `GET /models`, which upstream now serves by `ListModelsForUserInTenant` (router.go); the items keep `name`,
  `provider_name`, `instance_name`, `model_type` (model_service.go ListModelsForUserInTenant item map), so the hook's fields
  still resolve.
- web/src/hooks/use-knowledge-request.ts, web/src/services/knowledge-service.ts, web/src/utils/api.ts — checked, clean.
  Lab `useUpdateKnowledge` caller-built body, `listSymbolMaps`/`symbolMaps`, `ForkDocumentParserBody` intact; upstream
  removes `getMetaKeys` (metadata keys now derived from `useFetchKnowledgeMetadata`) and adds `stopAllDocuments`.
- web/src/hooks/use-document-request.ts — checked, clean. Lab `DocumentIngestOption` intact; upstream adds per-dataset
  list keys, status counts and the cancel-all mutation.
- web/src/interfaces/database/dataset.ts — checked, clean. Lab `fork_profile`/`fork_parser_config`/
  `graphrag_effective_limits` intact; upstream adds `operator_permission` (type only; no OSS runtime reader).
- web/src/pages/next-chats/chat/app-settings/{chat-settings,use-chat-setting-schema}.tsx,
  web/src/pages/next-chats/chat/chat-box/next-multiple-chat-box.tsx — checked, clean. Lab `withRemovedLlmSettingKeys`
  (inv-214), `rerank_blend_alpha` dirty rule, `ChatLlmSettingFieldSchema` intact; upstream adds the AnySearch provider and a
  virtualised message list.
- web/src/locales/en.ts, web/AGENTS.md — checked, clean (disjoint additions: lab fork strings; upstream overflow guidance
  and new strings).

## Identity question: ingestor / forkrun / VG / syncer -> upstream services needing a request identity

Searched the merged tree for every call from internal/ingestion/** and internal/syncer/** into internal/service/**.
- Ingestor -> `IngestionTaskService`: GetTask, MarkCompleted, MarkFailed, MarkStopped, PrepareValidatedRun, RecordTerminal,
  ReloadAndValidateRunIdentity, RequestStop, ScheduleCreatedTasks, TransitionTaskToRunning; progress sink: RecordLifecycle,
  RecordMessage, UpdateComponentTotal. None reads `UserIDFromContext` (the identity-gated ones are `List` and
  `CreateForDocuments`, not called from the ingestor).
- Ingestor -> `DocumentService`: ApplyDocCounts, UpdateRunState, `GetDocumentStorageAddress` (forkrun SQLStore
  SourceAddress, fork_document.go:113); none identity-gated (document_crud.go:24-49 reads file2document/file rows only).
- Model resolution in the ingestor goes through `permission.WithTenantID` (knowledge_compiler_wiring.go:570-830,
  embedder.go:711) or the merge-adapted fork paths (`ResolveForkIndexModel`, `dao.TenantProviderByName`,
  `TenantDefaultModels`).
- Syncer -> `DocumentService.Upsert` (sync_runner.go:425): upstream's `syncDocumentParseContext` puts the connector owner
  into ctx before `StartParseDocuments` (sync_document.go:40-49); a connector without `user_id` is refused before staging.
  Existing rows are backfilled by upstream's `migrateResourceUserIDs` (dao/resource_user_id_migration.go:53: connector
  `user_id` from `tenant_id`; :56 knowledgebase from `created_by` else `tenant_id`; :61 document from `created_by`), so
  the lab's `--migrate` step covers pre-#21914 connectors, datasets and documents.
Result: no ingestor, forkrun or VG path reaches an identity-gated upstream service. The full list of identity-gated
service methods (grep `return .*permission.ErrUnauthenticated` under internal/service) has only request-path callers.

## Summary

FINDINGS: F1 (build.sh ee comment), F2 (tenant_defaults dead branch/comment). SUSPECTED: S1 (dataset folder rename
absent on the fork route; pre-existing fork behaviour). All other 30 Go files and 14 web files: clean. No lab line was
lost (per-file post-vs-lab diff equals upstream's own diff), no upstream write or model call was placed before a fork
guard, and no lab edge into forkrun/forkquery/leases/guards vanished.

## Impact checked

- `git diff 4a3e80608 -- <file>` vs `git diff 03c124615 db1cd5929 -- <file>` line counts for all 31 Go/build files
  (identical for every file), and `git diff 03c124615 4a3e80608 -- <file>` (lab side) read hunk by hunk.
- `codegraph callers StartParseDocuments | GetOwnerByTenantID | PruneDeletedChunks | DropUnscopedParserConfigKeys |
  deleteConnectorDocumentChunks` (pre-merge index).
- Method-value sweep (Serena-equivalent, grep `\.(StartParseDocuments|RequestStop|MarkFailed|GetOwnerByTenantID|
  StopParseDocumentsAll)\b[^(]`): only chunk.go's `startParseDocumentsFunc` field (signature already adapted).
- Caller sweeps: `ValidateParserConfig`, `ValidateDocumentParserConfig`, `extractorNodeMetadata`, `canvasAccessibleForUser`,
  `RecordPipelineLog`/`PipelineLogInput{`, `GetOwnerByTenantID`, `TenantDefaultModels`/`TenantProviderByName`,
  `StartParseDocuments(`, `StopParseDocumentsAll(`, `RequestStopScoped(`, `.UpdateDataset(`, `PruneDeletedChunks(`,
  writers/readers of `knowledgebase.user_id`/`document.user_id`, `operator_permission`, identity-gated service methods
  (`ErrUnauthenticated` returns) and ingestion/syncer imports of internal/service.
- Serena MCP was not called: codegraph + grep covered the method values above, and the non-test tree compiles, so any
  interface or method-value signature drift in these files would already have failed the build.
