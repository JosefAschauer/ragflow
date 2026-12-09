# U14 invariant verification, range C: L34-L57 (read-only)

Tree: /home/jo/rf/ragflow_go-wp17, branch wp17/merge-v110, tip b3435a7e5 (BASE 72032afa8, TAG 43ee1ef65, merge 4d904b8ed).
Invariant document: docs/develop/go_lab_rebase_prompt.md lines 2717-3883 (L34-L57); L108 (4878-5116) read as context.

## SUMMARY

BROKEN (1, descriptive, merge-caused, no safety loss):
- L41: "`SeedSystemSettings` in the unlocked tail of both modes" is false at tip. The tag moved the seed inside
  `MigrateLegacy` (internal/dao/database.go:827), which runs only as the baseline of an unversioned database under the
  migrate lock (internal/migration/runner.go:104-116). At BASE it ran in `InitDB(ctx, migrateDB)` (72032afa8 database.go:316) after both its migrate and runtime branches, i.e. in every mode (:406).
  Fix: one text line in L41.

ANCHOR-STALE (6 sections; merge-caused unless marked pre-existing):
- L38: `internal/migration/runner.go:53-76,130-144` → `NeedsMigration` :53-73, `readVersion` :131-145 (cosmetic).
- L39: `admin/user_delete.go` `deleteDatabaseRows` → internal/service/user_delete.go:921 (the tag moved user delete). Text: "vg1 points went with `deleteExternalData`" is stale on qdrant (pre-stage store drop, user_delete.go:1276-1279).
  Pre-existing, fork side: `document_service.py:951-1023` (`detach_document_qdrant_ownership` is vendor :1023, p1 :1084).
- L40: pre-existing, fork side only: `document_service.py:1826-1830, :1842` (`_maybe_queue_visual_graph` is vendor
  :2155, p1 :2321).
- L41: `migrateNameColumnWidths` → `migrateColumnWidths` (internal/dao/migration.go:166, called at :87; renamed by the tag).
- L47: pre-existing: `moveDestinationKey` → `folderObjectKey` (internal/service/file/file_folder.go:922).
- L57: lost pin names `TestMainWiresForkModeAroundInitDB` → `TestRunServerWiresForkModeAroundInitDB`
  (cmd/fork_mode_wiring_test.go:190) and `TestCheckForkModeRunsInTheFourUpstreamProcesses` →
  `TestCheckForkModeRunsInTheServingProcesses` (cmd/fork_mode_test.go:55); the D2 process list now includes chatter
  and standalone (cmd/fork_mode.go:22-31); `admin/user_delete.go` → internal/service/user_delete.go:213-215, :241-275. The `admin` `*OffForkMode*` pin moved to internal/service/forkmode_off_test.go:123.
  Pre-existing: `crud.go:64, :869`, `document_dataset_update.go:600` as `ForkSettingsMode` callers.

Pins: every `Test*` name in L34-L57 exists at the tip (406 extracted tokens; prefix pins resolve; mid-wildcards `TestAgent*Fork*` 9, `TestDifyRetrieval*Fork*` 5, `TestModelTypeLayout*OnMySQL` 7; all 13 `TestForkApply<suffix>` names exist; cross-check: of the 287 Go test names present at BASE and absent at tip, only the two L57 names occur in lines 2717-3883), except the two L57
names above (renamed in the merge) and two the sections themselves mark gone (`TestApplyDatasetParserConfigRefusesForkDatasets`
L38 "Superseded", `TestLinkDatasetFileKeepsTheObjectWhenTheRollbackFails` L53 "replaces"). Sidecar pin classes:
vision_sidecar is unchanged (`git diff 72032afa8 b3435a7e5 -- vision_sidecar` empty).

Counts (24 sections): HOLDS 18 (L34-L37, L42-L46, L48-L56); HOLDS with ANCHOR-STALE 5 (L38, L39, L40, L47, L57);
BROKEN 1 (L41, also ANCHOR-STALE); UNVERIFIABLE 0. Regressions in behaviour: none found.

## Sections

### L34 — pyvalue for Python repr/json.dumps text
VERDICT: HOLDS
- pyvalue calls in place at tip: `pythonStringListRepr` (internal/service/dataset/helpers.go:297-300, `pyvalue.StrRepr`) used by `ListDatasets` (crud.go:952, fork text without colon after `'ids'`); handler `parseDocumentListOptions` (internal/handler/document.go:782, `pyvalue.Repr(ids)`); type-error Value (document.go:1873-1874, JSONLoads + Str); agent `renderUserHistoryValue` (agent.go:3165-3170, JSONDumps for a dict, Str otherwise; caller :2506) and `pythonHistoryRepr` (agent.go:3242, caller :3073); REST connector `restAPIItemRepr`/`restAPIPyValue`/`coerceRestAPIToText` (rest_api.go:1727-1794), `pyvalue.ParseFloat` (:1480), `pyvalue.Strip` (:1523, :1614), `pyvalue.IsSpace` (:1838). `restAPIStableText` absent. rest_api.go merge diff (145 lines) touches no repr/float/json text path (only the validation-error return arity).
- v1.1.0 chunk_method bullet (written at the merge, tip lines): document_dataset_update.go:638 `if present["chunk_method"]`, :643-645 empty refusal, :647-649 `not supported yet`, :650-657 `registry.IsValid` + `unknown builtin parser_id: <trimmed>`; `validateDatasetDocumentUpdate` at :604, called at :277; `forkprofile.Guard(dao.ErrForkDocumentPatch)` at :283 (after the validation, as stated). `IsValid` trims at internal/ingestion/pipeline/builtin_registry.go:215-225. parser_mode.go:85 stores `strings.TrimSpace(*parserID)`. `TestUpdateDatasetDocumentPaddedChunkMethod` at document_dataset_update_r7_test.go:198; document_dataset_update_test.go:161 expects `not supported yet`. All cites exact.
- Metadata writers: Qdrant/SereneDB/Infinity pins exist (qdrant/docengine_test.go:631, serenedb/metadata_test.go:17,43, infinity/metadata_encode_test.go:16). Note (not a violation): the tag adds `internal/engine/opengauss` (absent at BASE); its `UpdateMetadata` (opengauss/metadata.go:142-152) also encodes before writing and is an upsert, so the "encode before overwrite" property holds there as well, though L34 does not name it.
- Pins: all 23 named pins exist at tip.

### L35 — answer-mode route copies; RC-21 `rerank_fallback`
VERDICT: HOLDS
- `git diff 72032afa8 b3435a7e5 -- vision_sidecar` is empty (0 lines): `canonical_answer.run_turn` (:561), `error_body` (:758), `AnswerWorker` (:325), `main` (:1024) unchanged; pin classes `RouteCopyDriftTests` (test_canonical_answer.py:2327), `AnswerWorkerTests` (:1666), `AnswerRetireTests` (:1911), `LabDatabaseTests` (:2156) present.
- Go side: internal/forkquery/route/frame.go:50 `decoder.DisallowUnknownFields()`, `WorkerResult.RerankFallback` `json:"rerank_fallback,omitempty"` at :176.

### L36 — v1.0.0-rc2 merge decisions
VERDICT: HOLDS
- Fork startup in internal/server/api/server.go: `startForkRetrieval` :114, `startForkAdmission` :131, `startForkValidate` :139, `startForkAnswer` :147 (range "114-147" exact), `router.NewRouter` :227, `r.SetForkRetrieval` :263. Admin `Bootstrap` at internal/admin/server.go:100 (cite 98-100 holds). Syncer L32 note at internal/syncer/server.go:58-62 (cite 59-61 holds).
- L30 guard: in `AsyncChat` the `forkGuard` call (chat_pipeline.go:423-436, call :433) precedes `selectAgenticEngine` (:450). New early returns from the tag before the guard: `compliance.WithOutputFilter`/`ValidateQuestion` (:375-397); in this tree both are `!ee` stubs returning nil/ctx.Err() (internal/compliance/stub.go:23-29), so they answer no fork data; an `ee` build's compliance refusal answers its own text without retrieval. `validateChatDatasetAccess` (:368) is the upstream permission check, allowed first by this section. Pin `TestAgenticChatIsRefusedBeforeTheAgent` at internal/service/chat_fork_test.go:77.
- Sync: `acquireSyncDocumentLock`, `sync_document_lock.go`, `dao/mysql_session.go` absent at tip. `commitSyncDocument` Skipped path at internal/service/document/sync_document.go:324-334 (exact).
- `ResolveForkIndexModel` internal/service/fork_index_model.go:41; `GetByNameAndKBID` internal/dao/fork_profile.go:632; `UpstreamParserConfig` internal/service/dataset/crud.go:330 with exactly the three named callers (upstream create crud.go:268, fork create fork_routes.go:313, lab-data importer forkquery/labdata/columns.go:501); `migrateIngestionParserConfigs` internal/dao/ingestion_parser_config_migration.go:247.

### L37 — fork chats in answer workers; Go owns route shell and writes
VERDICT: HOLDS
- Raw body read once (internal/handler/chat_session.go:174 `GetRawData`, :182 single `Decode`); channel bullet (tip lines, written at the merge): `HandleIncomingMessage` internal/service/chat_channel_rest.go:34-76 posts `/api/v1/chat/completions` with `channel_context`, agent channel `/api/v1/agents/chat/completions` at :63-66; `forkBody = nil` for a channel turn at handler/chat_session.go:283-286 (cite 280-286 holds); pin `TestChatCompletionsWithholdsTheForkBodyOnAChannelTurn` (internal/handler/chat_channel_fork_body_shape_test.go:16).
- Write-order re-check the section asks for on a merge: `ChatSessionService.ChatCompletions` (chat_session.go:1160) has only reads before `forkRoute` (:1288) and `forkTurn` (:1293); first write `UpdateByID` at :1401. `BotService.ChatbotCompletion` (bot_completion.go:292) runs `forkGuard` at :326 before its first write `chatDAO.Create` at :363. `PrepareChatChannelCompletion` (chat_channel_context.go:40) has only checks and reads before the `forkprofile.Guard(dao.ErrForkChat)` at :92-96 and `GetOrCreateForChannel` at :97 (cite 85-97 exact); called from handler/chat_session.go:250 (exact).
- RC-37: `mergePutLLMSetting` at internal/service/chat.go:1361; `TestChatPut*` (4) and `TestChatPatchKeepsItsMerge` present. Web half: `withRemovedLlmSettingKeys` callers are the same files at BASE and tip (web/src/pages/next-chats/chat/app-settings/chat-settings.tsx, chat-box/next-multiple-chat-box.tsx, llm-setting-put-body.ts), and the three jest files (`__tests__/llm-setting-put-body.test.ts`, `__tests__/chat-settings-save.test.tsx`, `chat-box/next-multiple-chat-box.test.tsx`) exist at tip. Not checked: whether the tag added another web PUT caller of the chat update.
- Pins: every named Go pin exists at tip (prefixes `TestForkSilence*` 8, `TestForkKeepalive*` resolved); sidecar `test_canonical_answer` unchanged (vision_sidecar diff empty).

### L38 — v1.0.0-rc3 merge decisions
VERDICT: HOLDS, ANCHOR-STALE (one cosmetic range)
- Tenant defaults: `dao.TenantDefaultModels` internal/dao/tenant_defaults.go:16; non-test callers forkrun/store.go, dataset/fork_routes.go, server/api/fork_answer.go, plus the migration files. Pins `TestTenantDefaultsGolden` (forkanswer/contract_test.go:272), sidecar `TenantDefaultsTests` (:1077), `LabTenantDefaultsTests` (:2124) present.
- Fork PATCH refusal: `TestForkPatchIsRefusedByName` (document_reparse_test.go:884); `checkForkKB` (fork_document_update.go:610); `TestIngestWithApplyKBWritesTheForkRow` (fork_document_update_test.go:344). `DocumentParserID` forksettings/apply_dataset.go:22. `SuccessNoMessage` common/http.go:746. `resetDocumentTasks` (document_parse.go:554) deletes through `DeleteIfTerminal` (:577).
- Model-type bits: entity/types.go:46-59 holds VisionRetrieval (1<<7), VisionRerank (1<<8), Decision (1<<9), Scoring (1<<10, :59). `modelTypeStringToBit` `decision`/`scoring` from entity constants at dao/model_migration.go:66-67 (exact); pin at dao/model_type_string_bit_test.go:13.
- Unit 8: `migrateModelTypeLayout` first on the non-SQLite branch of `MigrateLegacy` (database.go:719; sqlite branch :724, layout call :741, `RunMigrations` :749 after it; cite 724-741 holds). runner.go:104-116 is the `!initialized` baseline block (exact). `TestModelTypeLayoutRerunBaselineDecidesOnceOnMySQL` at model_type_layout_mysql_integration_test.go:216 inside the cited 208-218 (doc comment 206-215).
- L38-g: server-mode refusal on `NeedsMigration` at cmd/ragflow_server.go:551-566 (exact at tip after U11). Stale: `internal/migration/runner.go:53-76,130-144` → `NeedsMigration` is :53-73 and `readVersion` :131-145 (:130 is blank). Cosmetic; no rule change.
- arch_test whitelist: internal/ingestion/arch_test.go:81-85 lists the five lab fork files (exact).
- Pins: all named exist at tip; `TestApplyDatasetParserConfigRefusesForkDatasets` absent, as the section itself records (Superseded).

### L39 — fork purge moves the VG token under the fence; detach under a mutex
VERDICT: HOLDS, ANCHOR-STALE
- Merge touched none of forkrun/purge.go, forkrun/vg_lease.go, dao/visual_graph_ledger.go, engine/qdrant/visual_graph.go (`git diff --stat 72032afa8 b3435a7e5` over them empty); `PurgeDocument` bumps first (`BumpPurgeTokenUnderFence` forkrun/purge.go:182, def :239), detach under `detachUnderMutex` (:201, def :297). fork_document.go changed only `leaseForkRun(parent, …)` (DL), `docState.apply` error return and the new `sweepForkStoppingTasks` (DZ); `forkPurgeCandidates` untouched.
- Dataset delete (service/dataset/crud.go): bump with no document :625, `WipeVisualGraph` :673 before the row transaction :715; inside it the documents (:749-759), knowledgebase (:795), fork profile (:799), `task` rows (:808-813), then `dao.DeleteDatasetRows` :817 last; post-commit `wipeVisualGraphAfterDelete` :837 (def :893). Order as stated.
- User delete: rule holds in its new home. `deleteDatabaseRows` is now internal/service/user_delete.go:921 (the tag moved user delete out of `internal/admin`; L108 DX-u). `lockDeletedTasks` FOR UPDATE :874/:885 (called :1123), range-ledger read FOR SHARE :1263, `DeleteDatasetRows` in 1,000-id slices :1281, `MarkVisualGraphDue` :1286 (gated :1285); the transaction runs under `dao.RetryLockConflicts` (DeleteTx :153/:171). "After every L18-ranked row" holds: documents :1111, `lockDeletedTasks` :1123, ingestion tasks :1133, knowledgebases :1205, counters :1230, fork profiles :1240, then `DeleteDatasetRows` :1281. Where the deleted datasets' vg1 points go is now engine-dependent (code comment user_delete.go:1276-1279, not traced further): on qdrant with the pre-stage's per-dataset store drop (`preStageExternal` :229, before the row transaction), on other engines in `deleteExternalData` (:439) after the commit (L108 R01, L24). L39's "went with `deleteExternalData`'s per-dataset chunk delete" is therefore stale for qdrant (text only).
- Other writers: `IngestionTaskDAO.Delete` (dao/ingestion_task.go:102) refuses "status changed" (:164) and marks due (:167); fork dataset update marks due on `VisualGraphKeysChanged` (fork_routes.go:627-628); `assertNoLabWork` forkquery/labdata/importer.go:1423.
- STALE: `admin/user_delete.go` `deleteDatabaseRows` → `internal/service/user_delete.go:921` (file moved by the tag; merge-caused). Pre-existing, fork side: `document_service.py:951-1023` for `detach_document_qdrant_ownership` matches neither the vendor copy (vision_sidecar/vendor/api/db/services/document_service.py:1023) nor ragflow_p1 (:1084); unrelated to this merge (vision_sidecar unchanged).
- Pins: all named exist at tip.

### L40 — dataset visual-graph build in `fork-vg.v1` mode
VERDICT: HOLDS, ANCHOR-STALE (pre-existing, fork-side cite only)
- No anchored Go file changed in the merge except forkindex/enrichment.go (2 lines, not VG) and fork_document.go (above; the VG sweep `startForkVisualGraphSweep` in ingestion/service/fork_visual_graph.go untouched; the new STOPPING sweep runs in the purge goroutine, not the VG one). `IngestorConfig.VisualGraphSweep` `mapstructure:"visual_graph_sweep"` at server/config/ingestor_config.go:73. vision_sidecar unchanged (CANONICAL.md, canonical_plan.py, canonical_vg.py, canonical_index.py).
- Pre-existing, fork side: `document_service.py:1826-1830, :1842` for `_maybe_queue_visual_graph` does not match the vendor copy (def at vendor document_service.py:2155) or ragflow_p1 (:2321). Unrelated to this merge.
- Pins: all named Go pins exist at tip.

### L41 — v1.0.0 merge decisions (D16)
VERDICT: BROKEN (one descriptive clause, merge-caused, benign), ANCHOR-STALE (one symbol)
- Holds (bodies read): `uploadNameRefusal` (handler/document.go:1197-1212: fork dataset → `len(name) > 255` bytes, "File name must be 255 bytes or less."; else `ValidateNameRunes` 255 characters), called at :1095, :1172 (before `UploadEmptyDocument` :1182), :1225, the same three routes as at BASE; `DocumentService.validateDocumentName` (document_dataset_update.go:699-708: same byte/character split by `ForkDataset`); fork PATCH `validateDocumentName` forksettings/document.go:94. The D16 regression site (rename) keeps the fork byte rule; pins `TestUploadNameRefusalFollowsTheDataset` (handler/upload_name_limit_test.go), `TestRenameNameLimitFollowsTheDataset` (service/document/rename_name_limit_test.go). `dao.TenantProviderByName` dao/tenant_defaults.go:26. `syncDocumentParseContext` sync_document.go:41. `autoMigrateModels` database.go:570 with pin dao/automigrate_models_test.go:11. `migrateResourceUserIDs` after `migrateConversationReferences` (database.go:808, :811), both inside `MigrateLegacy`. `createOwnerTenant` truncates to `TenantNameLimit` 128 (admin/service.go:1273).
- STALE: `migrateNameColumnWidths` → renamed by the tag to `migrateColumnWidths` (internal/dao/migration.go:166, called in `RunMigrations` at :87; it now also widens the user_tenant model-reference columns for `gp-` group refs, upstream #22284).
- BROKEN (text): "`SeedSystemSettings` in the unlocked tail of both modes". At BASE it was called in `InitDB(ctx, migrateDB)` (72032afa8:internal/dao/database.go:316), after both the migrate and the runtime branch (:406), so in every mode. At tip its only call is inside `MigrateLegacy` (internal/dao/database.go:827), i.e. the baseline that `migration.Migrate` runs only on an unversioned database (internal/migration/runner.go:104-116, via migration/legacy.go:12), under the G1-b migrate lock; no server mode seeds. True at BASE, false at tip: a merge change (the tag's layout, 43ee1ef65:internal/dao/database.go:814). No safety loss (the seed is now locked, so the race the clause argues away cannot occur either way); consequence to note: a versioned database gets no re-seed unless a numbered step adds one.

UNIT: L41 | VERDICT: BROKEN (descriptive, merge-caused) | REASON: `SeedSystemSettings` no longer runs in an unlocked tail of both modes; it runs only inside the locked, unversioned-only baseline | EVIDENCE: internal/dao/database.go:827 (inside `MigrateLegacy` :719); 72032afa8:internal/dao/database.go:406; internal/migration/runner.go:104-116 | SCOPE: one-line text fix in L41 (go_lab_rebase_prompt.md:3376-3377); also rename `migrateNameColumnWidths` → `migrateColumnWidths` at :3375.

### L42 — upstream retrieval entries serve all-fork sets through `route.Shell.Retrieve`
VERDICT: HOLDS
- Dify order (tip lines, exact): access internal/handler/dify_retrieval_handler.go:261, `top_k` :275-281, classify :283, `case dao.ForkAll` :292, embedding model :305.
- v1.1.0 bullet (exact): `RetrievalService.Retrieval` internal/service/nlp/retrieval.go:189, narrowing condition :195, `ListReadableDocumentIDs` block :196-205, `s.Search` :299, `Search` :855 with the fork guard first (:855-858).
- "New entry must classify" re-check: non-test constructors/callers of nlp `Retrieval` at tip are the same set as at BASE (agent tool retrieval_nlp.go:165/331/361, api server.go:207 (agent wiring), chat_pipeline.go:991 and :3173 (behind the `AsyncChat` fork guard), chunk.go:504 (RetrievalTest), dataset/search.go:435 (SearchDatasets)); `git grep nlp.NewRetrievalService 72032afa8` gives the same six construction sites (agent tool, api server, chat_pipeline twice, chunk, dataset search). No new entry; the `Search` backstop also stays.
- forkquery/route changed in U4 (RV identity: `scope` replaces `docIDs` in `retrieve`), legs/Serve untouched. Pins all exist.

### L43 — fork evaluation, coverage, feedback; `--fork-abstain`
VERDICT: HOLDS
- internal/forkeval, internal/visioncanonical: no diff BASE→tip. forkquery/route diff (U4) touches identity/scope, not legs/probe (`git diff … route.go registry.go | grep legs|Probe` → only the `retrieve` scope argument). `--fork-abstain`, `--dataset`, `--doc-id`, `--model`, `--language` are kingpin flags at cmd/ragflow_server.go:89-96, validation :198-225 (R16 recorded in L108). vision_sidecar unchanged. Pins: all exist (prefix pins `TestRetrieveLegs*` 3, `TestProbe*` 6, `TestCheckStore*` 3, `TestExport*`, `TestAB*`, `TestAbstainAB*` resolve).

### L44 — folder-bucket objects removed only by `dao.ReleaseFileObject`
VERDICT: HOLDS
- `FileObjectNamed` dao/file_object.go:75, `LockFileObjectNamer` :113, `ReleaseFileObject` :186.
- Remover sweep (`git grep` of `.Remove(`/`.RemoveBucket(` non-test, storage package excluded, BASE vs tip): no new remover; differences are user delete moving from internal/admin/user_delete.go to internal/service/user_delete.go (same three dataset-bucket calls), chunk image removal keyed by object key, and the dropped document.go remover. New tag helper `storage.RemoveBlob` (internal/storage/remove.go) has seven callers, all on dataset buckets (`kb.ID`/`kbID`: document_upload.go:117,128,204,558,566; sync_document.go:383; document_crud.go:812, guarded by `LocationNamedInKB`), none on a folder bucket. Remaining folder-bucket removal is only `ReleaseFileObject` (file_object.go) and `RemoveEmptyBucket` (linked_file_repair.go, L50/L52).
- Pins exist.

### L45 — commit writes each object to its File's parent folder
VERDICT: HOLDS
- internal/service/file/file_commit.go (lab file, D1): `add`/`modify` bucket = `targets[change.FileID].ParentID` (:299), `Put(ctx, bucket, objKey…)` :307, `item.NewBucket` :314, tree entry `"bucket"` :327; `authorizeCommitFiles` :463, `lockFolderAncestry` :761, `ErrDeleteLiveFile` :73, `ErrDuplicateCommitFile` :95, `ErrCommitStorageUnavailable` :99; `fileTreeContains` absent. The other `Put` in the file (`storePageContent` :958) writes the dataset bucket for wiki page commits, not the commit folder. Pins exist (`TestCommitBucket_*` 12).

### L46 — history reads the item's bucket
VERDICT: HOLDS
- `GetCommitFileContent` file_commit.go:1660 refuses another folder's commit, takes old then new `(hash, bucket)`, answers `ErrCommitContentAddressUnknown` (:1654) without fallback, reads `(bucket, ".objects/"+hash)`. `GetUncommittedChanges` :1455; `computeLiveFileHash(ctx, file)` :1735 (no folder argument). Pins exist (`TestCommitReader_*` 7).

### L47 — a move is one transaction
VERDICT: HOLDS, ANCHOR-STALE (pre-existing)
- `MoveFiles` file_folder.go:525, `forkrun.GuardDocumentsByID` :716, `lockMoveRows` :843, destination key via `folderObjectKey` (:805, def :922), source release `dao.ReleaseFileObject` after the commit (:682). Storage interface (internal/storage/types.go) has no `Move`; no backend defines one. file_folder.go merge diff is the tag's access-owner parameters (`accessUserID`), not the mover body.
- STALE (pre-existing, absent at BASE too): `moveDestinationKey` → `folderObjectKey` (file_folder.go:922), as L48 already says.
- Pins exist (`TestMove_*` 17).

### L48 — every writer of a row under a folder holds the folder's row lock
VERDICT: HOLDS
- `LockParentFolder` callers: UploadFile file_upload.go:152; createFolderRecursive file_folder.go:426; CreateFolder :506; CreateSpace skill_space.go:333; copyDocumentToDataset document_upload.go:222; service addFileFromKB :433 (def :427) and :457; dao addFileFromKB dao/file.go:676 (def :659) and :726.
- v1.1.0 DK bullet (tip lines): document_upload.go:427-449, dao/file.go:664-689, `ensureKBFolder` :314-360, folder `Create` :418, `InitDatasetDocs` returns the mapped error at dao/file.go:590-591 (cite 588-590 covers the loop), `newAFileFromDataset` dedup at :612-637 (cite 622-637 holds). Exact enough; no stale cite.
- Writer sweep (File-row `Create` sites, BASE vs tip): the only change is `newAFileFromKB` creating its folder by `db.Create(folder)` instead of `fileDAO.Create` (document_upload.go:418, inside the knowledgebase transaction as the section says); no new upstream insert path.
- Pins exist (`TestUpload_UP1_*`, `UP2_*`, `UP4_*` resolve).

### L49 — duplicate-folder merges take the tenant root lock first
VERDICT: HOLDS
- `MergeDuplicateFolders` dao/file_object.go:281 → `mergeDuplicateFolders` :289 (root id read before the tx, :294-300) → `mergeDuplicateFoldersTx` :312 (root `FOR UPDATE` alone :314, then rows by id order :318). Callers: `initSkillsFolder` file_folder.go:206, `InitDatasetDocs` dao/file.go:554, `newAFileFromDataset` (:627, via the lowercase variant with the tag's owner predicate; same tx body). Folder-only cites exact: dao/file.go:543 and :604 carry `type = 'folder'`; file_folder.go:190-208; file_object.go:327 (kept row) and :333 (duplicate).
- Note (no rule change): the merge gained an optional ownership predicate (rows of another owner never merged), from the tag's D8 owner model.
- Pins exist.

### L50 — deletes remove rows first, then release
VERDICT: HOLDS
- file_delete.go unchanged by the merge: `deleteFileRow` :132, `releaseDeletion` :358, `ErrFolderNotEmpty` :71, `GuardDocumentsByID` :110/:221. `removeFileObject`, `removeFolderObjectsRecursive` absent; `SkillSpaceService.deleteFolderRecursive` absent (the remaining `deleteFolderRecursive` is `FileService`'s, file_delete.go:210). `CreateSpace` purge through `fileService.DeleteFiles` with the creator identity (skill_space.go:289), errors through `spaceWriteErrorCode` (:291, def :715). Pins exist (`TestDelete_*` 10).

### L51 — user delete and owner-gone repair: rows first, then release
VERDICT: HOLDS
- v1.1.0 cites (exact at tip): internal/service/user_delete.go commit-id read :1038-1043 (cite 1036-1043), `lockReleasedObjects` call :1140, commit items / commits / Files deleted :1143-1154, `releaseFileObjects` :1438 with the retained-count warning by :1456. Order: `DeleteTx` (:153) runs `deleteDatabaseRows` (:177) under `RetryLockConflicts`; `CleanupUserExternal` (:267) calls `releaseFileObjects` (:283) after it; the only production caller pair is admin/service.go:328 then :334. No other user-data delete path.
- Owner-gone repair: `releaseOwnerGone` linked_file_repair.go:653, `deleteOwnerGoneRow` :705 (row lock first).
- Pins exist.

### L52 — linked-file repair report to its own `--report` file
VERDICT: HOLDS
- Kingpin flags `repair-linked-files` (cmd/ragflow_server.go:90), `report` (:92); refusals `--report requires --repair-linked-files` (:251), `--repair-linked-files requires --report <path>` (:259). Report opened `O_WRONLY|O_CREATE|O_EXCL` (cmd/repair_linked_files.go:33). Pins `TestParseArgsRepairLinkedFiles`, `TestRepairLinkedFilesWritesTheReportToItsFile`, `TestRepairLinkedFilesRefusesAnExistingReport` in cmd/repair_linked_files_test.go.

### L53 — dataset-file link copy in one transaction, folder lock first
VERDICT: HOLDS
- `copyDocumentToDataset` (document_upload.go:167): `RetryLockConflicts` :219 → `LockParentFolder` :222 → `insertDocumentTx` :226 → `kbFileRows` :230; state `lock-conflict` :250. `InsertDocument` (document_crud.go:511) is a transaction around `insertDocumentTx` (:525). Document-insert sweep (`Create(doc…)` non-test, BASE vs tip): unchanged set (dao/document.go Create, importer, testutil, `insertDocumentTx`); no `DocumentDAO.Create` caller in either tree, so no upstream insert bypasses `insertDocumentTx`.
- `TestLinkDatasetFileKeepsTheObjectWhenTheRollbackFails` is absent, as the section states (replaced). Other pins exist.

### L54 — LOCAL file link in one transaction, file row lock first
VERDICT: HOLDS
- `convertFiles` file2document.go:192 → `insertLinkedDocument` (:278, def :312): `RetryLockConflicts` :314, File row `FOR UPDATE` :318, states `file-lock-failed` :315, `file-gone` :322, `mapping-failed` :329, `insertDocumentTx` :326. Pins exist.

### L55 — fork dataset create runs upstream's create checks in upstream's order
VERDICT: HOLDS
- Handler both routes call `datasetAppQuotaRefused` (handler/dataset.go:299 fork, :350 upstream). `CreateForkDataset` (fork_routes.go:228): `CheckTenant(…TenantMember)` :258, `CheckFeature("dataset", write)` :262, `GrantResourceOwner` in the tx :347, seam `forkCreateChecker` :217.
- Rule re-check: upstream `DatasetService.CreateDataset` checks are line-for-line the same at BASE and tip (name, tenant, `CheckTenant`, `CheckFeature`, ...; crud.go:79-195 vs 72032afa8 :78-194). Handler `CreateDataset` diff BASE→tip is only the tag's operation-log refactor (`StartOperationLog`/`FinishOperationLog`, `SetOperationResource(c, "dataset_id", id)` after the upstream create); no new check. Note: the fork branch does not set the `dataset_id` operation resource (audit detail, not a create check).

### L56 — fork update renames the dataset folder after the knowledgebase lock
VERDICT: HOLDS
- `updateForkDatasetPass` fork_routes.go:565: `lockAccessibleDatasetForUpdate` :582, profile `UpdateConfig` :601, `renameDatasetFolder` :658 with lock conflict → `datasetChangedMessage` (:662), server error → "Database operation failed", else the folder's code/message. Upstream `UpdateDataset` calls the same `renameDatasetFolder` (update.go:282, def :635) in the same position; the tag's only change there is wrapping the server-error text (`database operation failed: %w`, update.go:295), which the fork route keeps as the fork's constant. Pins exist.

### L57 — fork mode one process-wide signal; off fork mode no upstream path touches a fork table
VERDICT: HOLDS, ANCHOR-STALE (two lost pin names, process list, file move; plus pre-existing line cites)
- Rule holds: fork-table reference sweep (non-test, outside dao/forkprofile/labdata/entity; BASE 61 lines vs tip 63) adds only lab code: `removeDroppedChunks` via `forkProfileOf` → `forkprofile.Of` (doc_state.go:138; fork_document.go:40-41, mode-gated), `leaseForkRun(parent,…)`, and `sweepForkStoppingTasks`' `SELECT kb_id FROM fork_dataset_profile` subquery (fork_document.go), which runs only from `startForkPurgeSweep` under `startForkSweeps` (not started off fork mode). User delete's fork-row removals moved to internal/service/user_delete.go:1240-1252, still behind `forkmode.Enabled()` (:1239). No tag file references a fork table. A second sweep for `ForkDatasetProfile{` (outside dao) and for fork-table names inside internal/dao shows no new site except the user-delete move (`guardForkDocuments`' profile read :635, gated `!forkmode.Enabled()` at :617).
- Call-site gates read at tip: `insertDocumentTx` snapshot (document_crud.go:560), `deleteDocRecordWithCounters` (:678, gate :721), `dao.RebuildConnector` (dao/connector.go:297, gate :381), `IngestionTaskDAO.Delete`'s `MarkVisualGraphDue` (dao/ingestion_task.go:166), user delete's `MarkVisualGraphDue` (user_delete.go:1285; `DeleteDatasetRows` :1281 touches only the shared `task` table), `deleteDataset`'s `DeleteByDataset` (dataset/crud.go:798), `linkDatasetFile`'s source fork config (file2document.go:412), `forkRoute` (chat_fork.go:78). All gated.
- `*OffForkMode*` pins per package: BASE vs tip counts equal in service/nlp, service/chunk, service/dataset, service/document, service/file, agent/tool, handler, ingestion/service, ingestion/forkrun; the `admin` pin `TestDeleteUserOffForkModeTouchesNoForkTable` moved with user delete to internal/service/forkmode_off_test.go:123 (L57 still lists `admin`).
- Signal: `initForkMode()` cmd/ragflow_server.go:541 before `dao.InitDB` :547 (now in `runServer`, not `main`); `checkForkMode` :573 after the migration.
- STALE (merge-caused):
  - pin `TestMainWiresForkModeAroundInitDB` (BASE cmd/fork_mode_wiring_test.go:15) → `TestRunServerWiresForkModeAroundInitDB` (cmd/fork_mode_wiring_test.go:190; it reads `runServer`'s body, not `main`'s).
  - pin `TestCheckForkModeRunsInTheFourUpstreamProcesses` (BASE cmd/fork_mode_test.go:54) → `TestCheckForkModeRunsInTheServingProcesses` (cmd/fork_mode_test.go:55).
  - D2 text "refuses an api, ingestor, admin or syncer start": at tip `checkForkMode` covers api, ingestor, admin, syncer, chatter and standalone (cmd/fork_mode.go:22-31; L108 R15 records standalone, not chatter). Rule widened, not broken.
  - `admin/user_delete.go` (memory refusal, chunk-store drop; twice in L57) → internal/service/user_delete.go:213-215 (qdrant memory refusal) and :241-245/:275 (per-dataset store drop), still engine checks.
  - the `admin` entry of the `*OffForkMode*` package list → `service` (internal/service/forkmode_off_test.go:123).
- STALE (pre-existing, already wrong at BASE): `crud.go:64, :869`, `document_dataset_update.go:600` as `ForkSettingsMode` callers; at BASE and tip the callers are crud.go (`ListDatasets`, tip :1134), server/api/fork_models.go:22 and handler/dataset.go:286 (the unit-7 amendment in the same section already says so).

UNIT: L57 | VERDICT: ANCHOR-STALE | REASON: two cited pins renamed in the merge; process list and file path outdated | EVIDENCE: `git grep "func TestMainWiresForkModeAroundInitDB\|func TestCheckForkModeRunsInTheFourUpstreamProcesses" b3435a7e5` empty; cmd/fork_mode_wiring_test.go:190, cmd/fork_mode_test.go:55, cmd/fork_mode.go:22-31 | SCOPE: text of L57 (go_lab_rebase_prompt.md:3831-3832, 3854) only.

## Impact checked

Commands run (all read-only, from /home/jo/rf/ragflow_go-wp17 unless noted):
- Pins: extracted every `Test*` token from lines 2717-3883; `git grep -hoE '^func (…)?Test…' b3435a7e5 -- '*.go'` and `72032afa8` for the BASE set; `git grep '(class|def) Test…' b3435a7e5 -- '*.py'`; `comm -23`; prefix counts for `Foo*` pins.
- Cites: extracted all 45 `path:line` cites in the range; read each target line at tip with `sed -n`.
- `git diff --stat 72032afa8 b3435a7e5 -- vision_sidecar` (empty) and over: internal/forkeval, internal/forkquery, internal/visioncanonical, internal/ingestion/{forkindex,forkrun,service/fork_*}, internal/dao/visual_graph_ledger.go, internal/engine/qdrant, internal/service/file, internal/dao/file*.go, internal/storage, internal/service/skill_space.go, internal/service/document/{document_upload,file2document}.go, internal/handler/file*.go, internal/migration, cmd.
- `git diff 72032afa8 b3435a7e5` bodies for: internal/syncer/connector/rest_api.go, internal/service/dataset/helpers.go, internal/ingestion/service/fork_document.go, internal/forkquery/route/route.go + registry.go, internal/service/file/file_folder.go, internal/service/dataset/update.go; `git diff 4d904b8ed b3435a7e5 --stat` for post-merge edits of cmd/ and internal/migration.
- `codegraph callers "RetrievalService.Retrieval"` plus `git grep nlp.NewRetrievalService` at BASE and tip (L42 entry set).
- Writer/reader sweeps, BASE vs tip (`git grep` non-test, diffed): storage `Remove`/`RemoveBucket` callers (L44); `storage.RemoveBlob` callers; File-row `Create` sites (L48); Document `Create` sites and `DocumentDAO.Create` callers (L53); fork-table references outside dao/forkprofile/labdata/entity (L57); `ForkSettingsMode()` callers (L57); `SeedSystemSettings(` and `migrateNameColumnWidths` at BASE, TAG, tip (L41); `UpstreamParserConfig(` callers (L36); `LockParentFolder(` callers (L48); `MergeDuplicateFolders` callers (L49); `DeleteTx`/`CleanupUserExternal` callers (L39, L51).
- Function bodies read at tip: `AsyncChat` entry (chat_pipeline.go:355-470) and BASE `compliance`/guard positions; internal/compliance/stub.go; `ChatSessionService.ChatCompletions`, `BotService.ChatbotCompletion`, `PrepareChatChannelCompletion` write order; `HandleIncomingMessage`; handler `ChatCompletions` fork body; `NeedsMigration`/`Migrate`/`readVersion`; `MigrateLegacy` head and tail; `deleteDataset` transaction order; `DeleteTx`, `deleteDatabaseRows` cites, user delete fork-row gate; `mergeDuplicateFolders`; `newAFileFromDataset`; `CreateCommit` put/bucket; `GetCommitFileContent`; `insertDocumentTx`/`InsertDocument`; `insertLinkedDocument`; `CreateForkDataset` checks; upstream `CreateDataset` service and handler (BASE vs tip); `updateForkDatasetPass` and upstream `UpdateDataset` rename; `checkForkMode` BASE vs tip.
- Read-only fork reads: /home/jo/rf/ragflow_p1/api/db/services/document_service.py (def lines only).
Not done: no build or test run (read-only role); Serena not available; the "every lab reader of tenant defaults" (L38) and "identity before every fork guard" (L41) rules were checked by caller listing, not by a full call-path enumeration.
