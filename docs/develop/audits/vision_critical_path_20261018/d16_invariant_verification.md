# D16 v1.0.0 merge — invariant verification (read-only)

Worktree /home/jo/rf/ragflow_go-v100, branch lab/d16-v100, HEAD eb7b95f5f (lab 4a3e80608 + upstream v1.0.0 db1cd5929,
base rc3 03c124615). Invariants: docs/develop/go_lab_rebase_prompt.md L1-L40. The merge did not change the prompt
(`git diff --stat 4a3e80608 HEAD -- docs/develop/go_lab_rebase_prompt.md` is empty), so its line numbers hold for both
the lab tip and HEAD. Method mirrors d15_invariant_verification.md.

## SUMMARY

Regressions: one, minor and unpinned (R1). `PUT /api/v1/documents/:id` (`DocumentService.UpdateDocument` ->
`validateDocumentName`) now checks a fork-profile document's new name against upstream #22020's 255-**character**
rule. The lab tip and the fork (`validation_utils.py:1427`) refuse anything over 255 **bytes**. The sidecar's
`check_source_name` (canonical.py:173-180, used in plan and admit modes) refuses over 255 bytes, so a fork document
renamed this way fails every later parse. Operator decision O-a ("the fork's 255-byte rule for fork-profile datasets")
was applied to the three upload routes only. No other invariant L1-L40 is broken.

Pins: every `Test*` the prompt cites exists at HEAD except six names and one pin file that were already absent at
4a3e80608 (the stale names D15 listed). `TestApplyDatasetParserConfigRefusesForkDatasets` is also absent, but L38
itself marks it "Superseded". The merge lost one lab test function, a rename the merge log records
(`TestListTenantAddedModels…` -> `TestListModelsForUserInTenant…`).

Guard sites: all 150 fork guard/refusal call sites at 4a3e80608 are present at HEAD (one site added: the O-a
`uploadNameRefusal`). The 36 L39 fence/bump/detach call sites are identical. Every new v1.0.0 entry I traced reaches
a fork guard before any engine read or fork-row write, or touches no fork data. Covered: cancel_all,
delete_all, keep-file engine cleanup, the SQL-retrieval scope, channel agent bindings, MCP retrieval, retrieval prune,
file-commit rename/delete, `migrateResourceUserIDs`, `migrateNameColumnWidths` and `SeedSystemSettings`. R1 is
not an unguarded write: it is a validator deviation on a path that the L31 rename probe still guards.

CHANGED-BY-DECISION (§5): U1 envelopes (`ForkJSONResult`, `RouteError.JSONResult`; L31, L35, L38), U2 ctx identity
(L29, L31, L32, L37), U3 `user_id` on lab writers (L18, L38), U4 InitDB/migrate (L18 :897-899, L38 :2578-2584 ->
marker `v1.0.0.1`), the provider owner rule (L25 :1350, L28 :1672, L30 route store), O-a name rule (L31, plus R1),
the O-b Upsert owner refusal (L32 :2093), O-d `modelTenantID` vision pairs (no anchor today), O-e channel agent path
(L30 :1810-1820), the tenant-name truncation (L33 :2240-2243) and `autoMigrateModels` naming (L18 :799).

Pre-existing gaps (true at 4a3e80608, §4): the D15 §4 items are unchanged at HEAD. Tenant chunk-store and
metadata-store drops are unguarded. The file-manager rename `renameLinkedDocuments` skips the L31 probe. wiki_query
and the knowledge compile have no fork guard. Chunk CRUD and the metadata summary are unguarded. OpenAI chat reads
fork metadata before the AsyncChat refusal. `RemoveDocumentKeepFile` searches the engine
(`documentKnowledgeCompileTypes`) before its fork guard (same order at the lab tip). There is also a file-manager →
fork-dataset name path that v1.0.0 widens (see N2).

UNVERIFIED: callback and method-value reach through Serena (not run; I grepped assignments and method values instead,
§3.3). Skill-space indexing on the qdrant DocEngine (an L17 shape, not fork data; it existed at rc3 and was not
traced). Whether the lab DB has connectors without `user_id` before the first v1.0.0 `--migrate` (OBS-2), and the D15
`repairDuplicateIngestionTasks` question, were not re-checked. I ran no pins (read-only brief); the brief states the
native unit tier passes. cancel_all on a live fork run is verified in code only (the merge log asks for a smoke test).

## 1. Pin inventory

- 563 distinct `Test*` tokens are cited in the prompt (`grep -oE '\bTest[A-Za-z0-9_]+\*?'`). I checked them against
  `^func Test*` at HEAD (Go) and against `def`/`class` names (Python). Every wildcard (`Foo*`) matches by prefix.
- Absent at HEAD (8 tokens):
  - `TestFailureDocument…` (:1124) is an ellipsis wildcard. `TestFailureDocumentCarriesTheForksMessage`
    (internal/visioncanonical/failure_test.go:61) matches it, so it is not missing.
  - `TestApplyDatasetParserConfigRefusesForkDatasets` (:2594): L38 cites it as "Superseded" (removed by the apply
    slice). It is absent at 4a3e80608 too. Not a gap.
  - Six names absent at 4a3e80608 as well (stale citations, already listed by D15 §1):
    `TestBootstrapPasswordFileWriteFailureStillCreatesTheAdmin` (:2253), `TestCreateDatasetStoresTheForksFullConfig`
    (:948), `TestDocumentStatusToggleLeavesTheTOCRowAvailableAfterDisableAndEnable` (:1701),
    `TestRefusedVisionBodyRecordsNoRegionStamp` (:1691), `TestTOCProvenanceMayBePresentOrAbsentButNeverOffShape`
    (:1692) and `TestTOCProvenanceEqualsTheSourceChunksRegionUnit` (:1693).
- Of the 22 test-file paths the prompt cites, one is absent: `internal/ingestion/service/fork_canonical_chain_test.go`
  (L5). It is absent at 4a3e80608 too (D15 L5 ANCHOR-STALE).
- The merge lost no pin. The replacement pins the merge log names exist at HEAD: `TestUploadNameRefusalFollowsTheEngine`,
  `TestCreateForkDatasetWritesTheUserID`, `TestImportedResourcesCarryTheirOwner`,
  `TestTenantProviderByNameReadsTheOwnersProvider`, `TestAutoMigrateModelsHoldsTheForkTablesAndUpstreams`,
  `TestForkCheckRouteAnswersInTheForksEnvelopes`, `TestForkRouteErrorEnvelopes`, and the three upstream sync tests.

## 2. Lab test funcs lost by the merge

- Go: 49 `func Test*` exist at 4a3e80608 and not at HEAD. 48 of them existed at rc3 and are gone in v1.0.0 (upstream
  deletions or renames); none of those 48 is in v1.0.0 and missing at HEAD. One is lab-only:
  `TestListTenantAddedModelsFiltersAndLabelsVisionTypes`. It was renamed
  `TestListModelsForUserInTenantFiltersAndLabelsVisionTypes` (internal/service/model_service_test.go:1668) along with
  upstream's `ListTenantAddedModels` -> `ListModelsForUserInTenant` (router.go `GET /models`). The merge log's
  service/handler adaptation records it. The prompt does not cite it.
- 42 v1.0.0 `func Test*` are absent at HEAD (`comm -23 v1.0.0 HEAD`). None is new in v1.0.0: all 42 existed at rc3 and
  were already absent at 4a3e80608 (lab deletions carried forward: D15 §1's 35 plus the 7 rc3 admin-password tests).
- Python: `test_nonpositive_page_is_unpaginated` and `test_nonpositive_page_size_is_unpaginated`
  (test/testcases/test_sdk_api/test_chat_assistant_management/test_list_chat_assistants.py:73/:87) exist at rc3 and
  4a3e80608. Upstream #22036 (5fa1879de, page_size 1..100) renamed them `..._is_rejected`, and a non-positive page is
  now refused. The lab never touched this file (03c124615..4a3e80608), so these are upstream tests, not lab pins.
- No vision_sidecar test changed: `git diff --stat 4a3e80608 HEAD -- vision_sidecar` is empty.

## 3. Guard sites and new v1.0.0 entries

### 3.1 Existing guard sites (lab tip vs HEAD)

- Pattern `NewForkGuard|forkGuard(|forkGuard.|ForkSettingsMode()|ErrFork*|forkrun.WithGuard|PrepareForkReparse|
  GuardForkDocuments|GuardDocumentsByID|HoldGuard|HoldRunLease|leaseForkRun|checkForkKB`, over non-test Go files. A
  diff by file and line content gives 150 sites at 4a3e80608 and 151 at HEAD, with none removed. The one added site is
  internal/handler/document.go:1144, `uploadNameRefusal` (O-a). It is called by all three upload routes
  (:1064 local, :1126 empty, :1167 web).
- L39 fence (`BumpPurgeTokenUnderFence|FencedTransaction|BumpPurgeToken|RaiseBumpPending|LowerBumpPending|
  detachUnderMutex|DetachDocumentOwner|MarkVisualGraphDue|PurgeDocument(`): 36 sites at both revisions, identical.
- The merge did not change these fork packages: vision_sidecar, internal/visioncanonical, forkindex, forkanswer,
  pyvalue, chat_fork_stream.go, kb_prompt.go, doc_state.go, document_metadata.go, utility/metadata.go, cache/kvrocks,
  tools/golabegress, compose.go-egress.yml. The packages it did change carry only the logged adaptations:
  - forkrun (4 files) and forkquery (4 files): `TenantProviderByName`, fixtures, `labdata` `UserID`.
  - qdrant: the `RunSQL` signature.
  - forksettings: `RouteError.JSONResult`.
  - ingestion/service: upstream `markFailed(reason)` and the run's pipeline binding on the terminal log.
  - common/metadata_utils.go: upstream's `SortedExtractorKeys` in `ExtractorMetadataConfig`, an upstream pipeline
    reader outside L7's merge/split functions.

### 3.2 New or changed v1.0.0 entries

Method: a sweep of every line v1.0.0 added (`git diff -U0 03c124615 db1cd5929 -- internal ':!*_test.go'`) for engine
touches (`engine.Get()`, `docEngine.`, `RunSQL`, `DeleteChunks`, `Search`, `Drop*Store`) and for writers of
document/knowledgebase/task/file rows. Each hit was traced to its entry at HEAD. The router diff is one route
(`GET /agents/versions`, a catalog with no dataset read) plus the `GET /models` rename.

| Unit | Entry | Reaches | Verdict |
|---|---|---|---|
| cancel_all | `POST /datasets/:id/documents/stop {cancel_all}` -> handler/document.go:1578-1585 -> `StopParseDocumentsAll` document_parse.go:760 | `RequestStopScoped` ingestion_task_service.go:440 -> `stopActiveTask` :396. That is the transition the per-document stop uses (`CancelDocParse` document_parse.go:905 -> `RequestStop` :389 -> `stopActiveTask`): CREATED/SCHEDULED -> STOPPED, RUNNING -> STOPPING plus the cancel key. No engine access, no fork row. | HOLDS. Same behaviour as a per-document stop of a fork run, which is unguarded by design at both revisions (the fork run polls the cancel key, L19). Smoke after deploy (merge log). |
| delete_all | `DELETE /datasets/:id/documents {delete_all}` -> `DeleteDocuments` document_crud.go:222 | loops over `deleteDocumentFull` :278, which runs `GuardForkDocuments` and `Purge` (:288-296) before the task cleanup, the engine data and the row | HOLDS |
| keep-file engine cleanup (#730f12ba4) | `RemoveDocumentKeepFile` document_crud.go:332 | v1.0.0 adds `deleteDocEngineData` (engine deletes plus `DeleteDocumentAllMetadata`). It runs after the guard and Purge (:347-354), as in the full delete. | HOLDS. The `documentKnowledgeCompileTypes` engine search before the guard (:339) is pre-existing (4a3e80608:337), see §4. |
| SQL-retrieval scope (`RunSQL`, chat_pipeline.go:3554/:3571/:3605/:4580) | `useSQL` (only caller `AsyncChat` :534); `fetchAggregateChunks` from `buildSQLReference` within `useSQL` | `AsyncChat` fork guard over chat.KBIDs at :283-293, before the agentic branch and Phase 6 | HOLDS |
| retrieval prune (`PruneDeletedChunks` nlp/retrieval.go:1254) | `RetrievalService.Retrieval` :227, after `Search` | `Search` calls `guardFork` at :736. Prune reads only the guarded result plus document rows. | HOLDS |
| MCP retrieval (handler/mcp_retrieval.go:51) | MCP tool | `DatasetService.SearchDatasets` guard dataset/search.go:140-143 | HOLDS |
| channel agent bindings (#22031, O-e) | platform message -> `handleIncomingMessage` chat_channel.go:322; an agent-bound channel returns at :341-345 before the dialog guard (:357-366) | `RunAgent` -> canvas retrieval tools -> `NLPRetrievalAdapter` guard retrieval_nlp.go:242-245 and `dataset_navigation_by_tree` :169-176. This is the reach `/agents/:id/run` and the webhook already have. | HOLDS (operator O-e: no new guard; L30's entry list must name it, §5) |
| dify retrieval (#21856) | handler/dify_retrieval_handler.go | `CheckResource`, then `forkGuard` :233-237, before the embedding model | HOLDS |
| file commit rename/delete (file_commit.go:257-307) | `POST /files/commits` | rename updates the `file` row only (present at 4a3e80608:195-205; v1.0.0 adds name normalization); delete only refuses a live file and writes the tombstone | No document or fork row. Not a finding. |
| dataset rename -> folder rename (dataset/update.go:551) | upstream `UpdateDataset` | on qdrant the handler routes to `UpdateForkDataset` (handler/dataset.go:501-517), so this path is unreachable for fork datasets | HOLDS. The orphaned `.knowledgebase` folder is RC-126 (fork and lab, merge log). |
| `migrateResourceUserIDs` (marker `v1.0.0.1`) | `--migrate`, database.go:508, inside `migrateSchema` under the L18 lock, before `migrateForkSettingsGeneration`/`Backfill` | backfills `user_id` on 13 shared tables (document, knowledgebase, file, dialog, connector, search, …) where it is NULL or '' | Not a guard gap: a Go-only column. The Peewee models do not declare `user_id` (db_models.py Document/Knowledgebase/File/Connector/Dialog/Search), and the sidecar inserts none of these rows (L3). Same class as L36's accepted `migrateIngestionParserConfigs`. |
| `migrateNameColumnWidths` | `RunMigrations` (migration.go:75), under the lock | widens `pipeline_operation_log.pipeline_title` and `tenant.name` (to 128; Peewee declares `max_length=100`) | Note: Go-only widening; Peewee never narrows. |
| `SeedSystemSettings` | InitDB tail database.go:402, unlocked, both modes | `system_settings` | No fork data. TEXT update for L18 :897-899 (the unlocked tail now seeds settings). |
| `ListModelsForUserInTenant` / provider per user (#21740) | `GET /models`; lab resolvers | the lab resolvers read the owner's provider through `dao.TenantProviderByName` (dao/tenant_defaults.go:26), used by forkquery/route/store.go:192, forkrun/chatmodel.go:208 and visionmodel.go:81 | CHANGED-BY-DECISION (§5) |
| skill index/search (skill_indexer.go, skill_search.go) | skill-space routes | DocEngine with skill-space index names, not datasets | No fork data. UNVERIFIED on qdrant (L17 contract). Existed at rc3. |

### 3.3 Guard wiring (stand-in for Serena)

- Every production constructor sets the guard: chat_pipeline.go:76, chunk/chunk.go:132, chat_channel.go:53 (both
  `NewChatChannelService` and `NewChatChannelServiceWithAgentService`, which wraps it), dataset/service.go:56,
  nlp/retrieval.go:51, retrieval_nlp.go:161, dataset_navigation.go:100, dify_retrieval_handler.go:170.
  `bot_completion.go:322` reads the pipeline's guard.
- Each holder fails closed on a nil guard (`… == nil` -> error).
- `SetForkGuard` (chat_pipeline.go:81, nlp/retrieval.go:55, retrieval_nlp.go:166) and every `forkGuard =` assignment
  have no non-test caller. I checked with `git grep '\bSetForkGuard\b|\.forkGuard\b'` over non-test files, which also
  catches method values.

### 3.4 R1 (regression)

- UNIT: fork-profile document rename through the legacy web route `PUT /api/v1/documents/:id`.
- VERDICT: REGRESSION (minor, unpinned, contrary to operator decision O-a).
- REASON:
  - v1.0.0 #22020 replaced `len([]byte(newName)) > 255` ("File name must be 255 bytes or less.", present at rc3 and
    4a3e80608:593) in `validateDocumentName` with `common.ValidateNameRunes(newName, 255)`. The merge took the change
    silently.
  - For a fork-profile document this route runs `validateDocumentName` and then `updateDocumentNameOnly` (the L31
    `checkRename` probe). It now accepts names of 256-1020 bytes that the fork refuses (`validate_document_name`,
    ragflow_p1 api/utils/validation_utils.py:1427).
  - The lab sidecar refuses such a name in plan and admit modes (`check_source_name`, vision_sidecar/canonical.py:173-180;
    canonical_admit.py:76), so every later parse of the renamed document fails.
  - Other paths are not affected:
    - The fork PATCH uses `forksettings.validateDocumentName` (bytes, internal/forksettings/document.go:94).
    - The upstream PATCH `validateDatasetDocumentUpdate` (:543) is unreachable on qdrant: the handler routes to the fork.
- EVIDENCE:
  - internal/service/document/document_dataset_update.go:596-599 (HEAD) vs 4a3e80608:592-594.
  - Call chain: document_crud.go:136 (`UpdateDocument`) <- handler/document.go:345/374 <- router.go:307
    (`documents.PUT("/:id")`).
  - No test pins either rule: `git grep '255 bytes or less'` over `*_test.go` matches only upload_name_limit_test.go.
- SCOPE: `validateDocumentName` only. Use the same discriminator as `uploadNameRefusal` (`ForkSettingsMode()`,
  engine-wide): the fork's byte rule and message on the fork-profile engine, the rune rule elsewhere. Add one pin per
  engine.

## 4. Pre-existing gaps (true at 4a3e80608 and at HEAD; not regressions)

1. L23/L24: `DELETE /api/v1/tenant/chunk-store` and `/tenant/metadata-store` (router.go:296/:298) ->
   `TenantService.DeleteChunkStore` service/tenant.go:244-255 (`DropChunkStore`) and `DeleteMetadataStore` :175-177.
   No forkrun guard, lease, counter or ledger (D14 #1). v1.0.0's tenant.go rewrite left these as they were.
2. L31: `FileService.renameLinkedDocuments` (file/file_folder.go:719; callers :674 rename and :825 move) still renames
   linked fork documents in SQL without the `fork_rename_indexed` probe (D14 #2). v1.0.0 added a 255-character check on
   `MoveFiles` (:605), where the lab tip had none, so it is stricter than before but still not the fork's byte rule.
3. L30: `wiki_query` (agent/tool/wiki_query.go) and the knowledge-compile wiring (ingestion/task/knowledge_compiler_wiring.go)
   have no fork reference (D14 #3/#4). The API process still runs `InitKnowledgeCompilerDeps`.
4. L17/L30: chunk CRUD and `GetMetadataSummary` (document_metadata.go:22) are unguarded on qdrant. OpenAI chat reads
   fork metadata before the `AsyncChat` refusal (openai_chat.go has no fork reference). D15 §3.
5. L24: `RemoveDocumentKeepFile` runs `documentKnowledgeCompileTypes` (an engine `Search` over the document's rows,
   knowledge_compile_status.go:58-75) before `GuardForkDocuments` (document_crud.go:339 vs :347). The order is the same
   at 4a3e80608:337/:344. It is read-only, its result feeds only the cleanup, and nothing is returned.
6. OBS-1 (astra r1): `common.SuccessNoMessage` writes `data:null` on nil data, where the fork's `get_result` omits the
   key. Unchanged since the lab tip, with no known nil-data success.
7. Stale pin names in the prompt (§1).
8. N2, widened by v1.0.0: the file-manager upload rule changed from 255 bytes (rc3 and 4a3e80608 file_upload.go:289)
   to 255 characters (HEAD :310). A file name of up to 1020 bytes can now be linked into a fork dataset (convert), and
   the sidecar then refuses it with `source_name`. The fork itself has no byte check on its file-manager upload:
   `file_api_service.py:78` only calls `filename_type`, which types a basename over 255 characters as OTHER
   (file_utils.py:53). Its byte check `check_doc_health` runs only on document upload (`upload_document`,
   file_service.py:642) and on the URL download path (:921). So the refusal comes from the lab boundary, not from a
   parity loss. O-a assigns the file manager upstream's rule. Recorded for the operator; not a regression of an invariant.

## 5. CHANGED-BY-DECISION: prompt anchors to update in a new L41

Line numbers refer to the prompt at HEAD (identical to 4a3e80608).

- **U1 envelopes.** L31 wire text (:2044-2056, pins list) and L38 :2572 (`SuccessNoMessage`): add
  `common.ForkJSONResult` (the fork's `get_json_result`: code, message and a data key always present) and
  `validate.RouteError.JSONResult`. `writeForkRouteError` answers JSONResult errors (401, index_not_found, generic) in
  `ForkJSONResult` with null data, and everything else through `Respond` with no data key (`get_error_data_result` /
  `get_result`). Further sites:
  - `fork_embedding_check.go`: success through `SuccessNoMessage`, `NotEffective` through `ForkJSONResult`, otherwise
    `RespondError`.
  - `symbol_maps.go`: `ForkJSONResult`.
  - The lab's own answers (document.go:718 projection, dify's two guard 500s): `Respond`.

  Pins: `TestForkCheckRouteAnswersInTheForksEnvelopes`, `TestForkRouteErrorEnvelopes`. L35 :2367 names
  `get_json_result` for the answer copies only; no change there. OBS-1 is pre-existing, not a decision.
- **U2 ctx identity** (upstream #21904/#22005: identity from `permission.UserIDFromContext`; `ModelAccess` and the
  `userID` arguments are gone).
  - L29 superseded bullet (:1740-1747): `lockAccessibleDatasetForUpdate` takes the identity from ctx.
  - L31 (F13, :1936): `fork_index_model.go` and `CreateForkDataset` resolve through `permission.WithTenantID(ctx,
    tenantID)`. The apply routes check the grant with the ctx identity, and the L38 re-check inside the fork
    transaction stays.
  - L32 anchor list (:2161-2162): `StartParseDocuments` takes 4 arguments with the identity in ctx. `Ingest(ctx, req)`.
    chunk `Parse` keeps `Admission`.
  - L37 (:2443, :2490): `forkTurnInput.userID` comes from the ctx identity, and `forkTurn` uses the 3-argument
    `createSessionForCompletion`. Upstream's identity check sits after the lab `fail`, before normalize, every write and
    the fork route (chat_session.go).
- **U3 `user_id`** (O-g). L18 create bullets (:822, :874-877) and L38's writer list (:2536-2538):
  - `CreateForkDataset` writes `UserID` (the creator: the handler passes `user.ID` as tenantID,
    handler/dataset.go:259; fork_routes.go:285).
  - `InsertDocument` defaults `doc.UserID = doc.CreatedBy` (document_crud.go:398-400).
  - The lab-data importer (`labdata/columns.go`) sets knowledgebase/file `UserID = created_by`, else `tenant_id`, and
    document `UserID = created_by`.

  Pins: `TestCreateForkDatasetWritesTheUserID`, `TestImportedResourcesCarryTheirOwner`.
- **U4 InitDB / migrate.**
  - L18 :799 "registered in both `InitDB` model lists" still holds: the lists are `autoMigrateModels` (database.go:247,
    the lab's `migrateModels` renamed to upstream's name, union of 58 entries) and `autoMigrateRuntimeModels` (:603).
    Name the functions. Pin `TestAutoMigrateModelsHoldsTheForkTablesAndUpstreams`.
  - L18 :897-899 (unlocked tail): now `SeedSystemSettings` (both modes) replaces `initializeSystemSettingsEE`; vastbase
    dialect header.
  - L38 :2578-2584: v1.0.0 `--migrate` (marker `v1.0.0.1`) adds `migrateResourceUserIDs` after
    `migrateConversationReferences` and before the fork settings steps, and `migrateNameColumnWidths` in `RunMigrations`
    (`tenant.name` 128 vs Peewee 100; `pipeline_title` 255). A second `--migrate` does not re-run the rc3 steps
    (`migration_version_test.go:56-58`).
- **Provider owner rule** (#21740: providers per user).
  - L25 :1348-1352: `VisionModelResolver` reads the tenant owner's provider through `dao.TenantProviderByName`
    (case-insensitive provider name; no owner row means `user_id = tenant_id`).
  - L28 :1672 deviation ("joined-tenant provider"): a member's same-named provider is never read.
  - L30 route store (`ProviderByTenantAndName`, forkquery/route/store.go:190-192) and forkrun `ChatModelResolver`
    (chatmodel.go:208).

  Pin: `TestTenantProviderByNameReadsTheOwnersProvider`. Fixtures seed the migrated shape (provider
  `user_id = tenant_id`, `user_tenant` present).
- **O-a name limits.** L31 (fork validators): the three upload routes use `uploadNameRefusal` (handler/document.go:1143):
  the fork's 255-byte rule and message on the fork-profile engine, upstream's 255 characters elsewhere. Pin
  `TestUploadNameRefusalFollowsTheEngine`. Fix R1 first, then record the rename route as well.
- **O-b Upsert owner refusal.** L32 `Upsert` bullet (:2093-2100) and anchor list (:2162): an `AutoParse` sync derives
  the connector owner's identity once at the top of `Upsert` (sync_document.go:57-67) and refuses before anything is
  staged. Insert, update and the skip path's re-enqueue (`ensureSyncDocumentPostWrite`) use that ctx. OBS-2: the skip
  path of an ownerless connector also refuses (upstream refuses only when it re-enqueues). Pins: the ported
  `TestSyncDocumentAutoParseRejectsMissingConnectorOwner`, `TestSyncDocumentReenqueuesParseWithConnectorOwner`, and
  `TestSyncDocumentParseContextUsesConnectorIdentity`.
- **O-d vision pairs.** No current anchor. Record in L41: `updateChatREST`'s vision-pair normalizer resolves in
  upstream's `modelTenantID` through `permission.WithTenantID(ctx, tenantID)` (internal/service/chat.go `normalizeModelPair` :1335,
  `access` :1351). This deviates from the fork's `current_user.id`. `llmSettingModelType` keeps the fork's `_validate_llm_id`.
- **O-e channel agent path.** L30 entry list (:1810-1820, the `ChatChannelService.HandleIncomingMessage` bullet): add
  that an agent-bound channel (#22031) skips the dialog guard (chat_channel.go:341-345). It runs the agent as the channel
  owner (`permission.WithIdentity(ctx, channel.TenantID, …)`, :337), and its retrieval is refused by the L30 adapter
  guards (retrieval_nlp.go:242-245, dataset_navigation.go:169-176), with the same text as the canvas retrieval tools.
- **L33 tenant name.** :2240-2243: `createOwnerTenant` now truncates `nickname + "‘s Kingdom"` to `TenantNameLimit` (128)
  runes (upstream #22020, ported into both the admin create and `addTenantForAdmin`). The fork does not truncate
  (Peewee `max_length=100`). This deviation is recorded by decision (merge log admin/service.go row).
- **cancel_all.** Not in any invariant. Record in L41 that a dataset-wide stop of fork documents uses the per-document
  stop transition (`stopActiveTask`), with a smoke test after deploy.
- **L38 :2590-2593 (tagged tiers).** `pipeline_e2e_test.go` is still broken in v1.0.0 itself (merge log).

## 6. Impact checked

- Pins: `Test*` tokens in the prompt vs `func Test*` (Go) and `def`/`class` (Python) at HEAD, 4a3e80608, 03c124615
  and db1cd5929 (`git grep`, `comm`); cited test-file paths vs `git ls-tree` at HEAD and 4a3e80608.
- Guards: sorted file+content diff of the guard and fence patterns at 4a3e80608 vs HEAD (§3.1), and
  `git diff --shortstat` of every invariant-anchored package.
- New entries: added-line sweep of `git diff -U0 03c124615 db1cd5929 -- internal` for engine touches and row writers.
  `codegraph callers` for useSQL, fetchAggregateChunks, buildSQLReference, PruneDeletedChunks, validateDocumentName,
  UpdateDocument and CreateCommit. Reads: StopParseDocumentsAll, RequestStop/RequestStopScoped/stopActiveTask,
  CancelDocParse, DeleteDocuments, deleteDocumentFull, RemoveDocumentKeepFile, documentKnowledgeCompileTypes,
  AsyncChat :233-560, handleIncomingMessage, mcpRetrieval, file_commit apply loop, migrateResourceUserIDs,
  migrateNameColumnWidths, migrateSchema step order (rc3 vs v1.0.0 vs HEAD), Upsert head, uploadNameRefusal,
  TenantProviderByName and CreateForkDataset.
- Fork source (read-only): ragflow_p1 `validation_utils.py:1406-1428`, `document_api.py:664/732/781`,
  `document_service.py:427`, and the file_api/file_service name checks (none found).
- Completeness of §3.2: I searched the added lines for new callers of the readers already known to be unguarded
  (`SearchMetadata|GetMetadataSummary|GetFlattedMetaByKBs|CompiledServeChunks|agenticRag(|DeleteChunkStore|DropChunkStore|
  renameLinkedDocuments|chunkService.`). The only hits are the existing chunk routes moving to the ctx identity
  (§4.4) and the existing `agenticRag` call in `AsyncChat`. `codegraph callers`: `agenticRag` has the single caller
  `AsyncChat` (chat_pipeline.go:324), and `CompiledServeChunks` has `AsyncChat` (:905) plus a manual test. No new
  entry reaches a §4 item.
- Serena: not run (grep for assignments and method values instead, §3.3).
