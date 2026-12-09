# U14 invariant verification B: L24-L33 (read-only)

Tree: /home/jo/rf/ragflow_go-wp17, branch wp17/merge-v110, tip b3435a7e5 (verified `git rev-parse HEAD`).
BASE 72032afa8, TAG 43ee1ef65. Document: docs/develop/go_lab_rebase_prompt.md lines 1328-2716; L108 (4878-5116) read as context.
`git diff --stat 72032afa8 b3435a7e5 -- vision_sidecar`: empty (sidecar unmoved).

## SUMMARY

BROKEN: none. No rule in L24-L33 is false at the tip; no merge regression found in this range.

ANCHOR-STALE (3 sections; behaviour holds, the text points at a renamed or deleted thing):
- L27 line 1860: `internal/admin/user_delete.go` → `internal/service/user_delete.go` (tag's `DeleteTx`, DX-u).
- L29 line 2031 (and 2036): present-tense `KnowledgebaseDAO.Accessible` (`internal/dao/kb.go`) is deleted at tip (U4;
  the section's own line 2101-2102 says so) → rule lives in `forkquery.DatasetReadable` + `policy.go:537-553` (M3).
  Minor: L29 `access.go:19-36` → `:20-38`.
- L30 line 2216: `ChatChannelService.HandleIncomingMessage` (gone) → `PrepareChatChannelCompletion`
  (`internal/service/chat_channel_context.go:40`, guard `:93`); line 2270 pin
  `TestChannelMessageRefusesForkChatBeforeTheSession` → `TestChannelCompletionRefusesForkChatBeforeTheSession`
  (`internal/service/chat_fork_test.go:1070`).

Counts: 10 sections; HOLDS 7 (L24, L25, L26, L28, L31, L32, L33); HOLDS, ANCHOR-STALE 3 (L27, L29, L30); BROKEN 0;
UNVERIFIABLE 0. Every v1.1.0 / U4 line cite added at the merge (L24 DL/DZ/DX/DY/DX-u, L29 D8/D4/M3, L32 R05/DS,
L33) was checked against the tip and is exact (two cites include the doc comment above the function).

Failure records (fixed shape):
- UNIT L27 | VERDICT ANCHOR-STALE | REASON user-delete file moved by the tag | EVIDENCE
  `git grep "DeleteDatasetLegacyVision(" b3435a7e5` → `internal/service/user_delete.go:238`, no `internal/admin/user_delete.go`
  | SCOPE doc line 1860 only.
- UNIT L29 | VERDICT ANCHOR-STALE | REASON lead paragraph names a deleted DAO function | EVIDENCE no
  `func ... Accessible|AccessibleE` in `internal/dao` at b3435a7e5; `codegraph callers DatasetReadable` → store.go:104,
  registry.go:394 | SCOPE doc lines 2031-2038 wording.
- UNIT L30 | VERDICT ANCHOR-STALE | REASON channel entry and its pin renamed by the merge | EVIDENCE
  `72032afa8:internal/service/chat_channel.go:298` vs tip `chat_channel_context.go:40,93`; `chat_fork_test.go:1070`
  | SCOPE doc lines 2216, 2270.

Not checked (out of the verifier's reach or scope): sidecar Python behaviour beyond "byte-unchanged"; the L30
"channel apology reply" clause (L37's); whether the gateway-backend-failure text in L26 now carries U10's redacted
class; no tests were run (read-only role).

## Pin sweep (all L24-L33)

Every `Test*` name in lines 1328-2716 was checked with `git grep -E "func (\(..\) )?Name\b" b3435a7e5`. Wildcard
names (`TestForkPatch*`, `TestRouter*`, `TestSync*`, ...) were checked as prefixes (each matches 2-48 functions).
One exact name is missing at the tip:
- L30 line 2270 `TestChannelMessageRefusesForkChatBeforeTheSession`: present at BASE
  (`internal/service/chat_fork_test.go:1052`), renamed by the merge to
  `TestChannelCompletionRefusesForkChatBeforeTheSession` (tip `internal/service/chat_fork_test.go:1070`; L37 line
  2991 already uses the new name). ANCHOR-STALE.

## L24 — run lease guards runs and purges: HOLDS

- Run side: `handleAndExecute` reads the task (`internal/ingestion/service/ingestion_service.go:655`), takes
  `leaseForkRun(taskRootCtx, current)` (`:666`; unavailable → renew `:667-669`, other error → nack `:671-674`) before
  `TransitionTaskToRunning` (`:678`); `claimTask` and `PrepareValidatedRun` follow under `runCtx` derived from
  `leaseCtx` (`:743-747`). DL: `leaseForkRun` (`fork_document.go:332-343`) returns `parent` (no DB, no profile) or
  `HoldRunLease(parent, ...)`: all three derive from `taskRootCtx`. DZ: `recoverStoppingTasks` `:1777`,
  `finalizeStoppingTask` `:1801-1816` (held lease → nil, nothing written; other error returned);
  `sweepForkStoppingTasks` `fork_document.go:395-417` (doc cite 390-417 includes its comment), called from
  `startForkPurgeSweep` `:364-387` at start and per tick. `FinalizeStoppingTask` `ingestion_task_service.go:1753` exact.
- Purge side: the set of production `forkrun.GuardForkDocuments/GuardDocumentsByID/HoldGuard/WithGuard` call sites
  is identical at BASE and tip, except admin user delete moved from `internal/admin/user_delete.go` to the tag's
  `internal/service/user_delete.go:654` (DX-u). Its only production caller is `internal/admin/service.go:328`
  (`DeleteTx`) then `:334` (`CleanupUserExternal`).
- Dataset delete (`internal/service/dataset/crud.go`): fork profile read `:577`, stop phase only without a profile
  `:586-590` (DY), guard `:611` + purge `:616` before any source object or bucket (`:626-690`), row tx `:715-833`
  incl. ingestion_task/log `:770-781`, post-commit drops `:835-841`, `deleteDatasetMetadataStatesEE` `:846`
  (stub `dataset/stub.go:44`), `dropVisionCollectionsAfterDelete` `:859` returns messages, `:878`/`:893` return none.
  All v1.1.0 cites exact.
- User delete (`internal/service/user_delete.go`): `DeleteTx` `:153-185`, refusal order `:210`, `:213-215`, `:217`;
  `preStageExternal` `:229-249` (qdrant per-dataset drop `:245-248`); `defer forkGuard.Release()` `:167`;
  `RetryLockConflicts` `:171`; `CleanupUserExternal` `:267-272`; `guardForkDocuments` `:616-654`, `EnginePurger{DB: dao.DB}`
  `:654`, residual comment `:608-615`; `DeleteChunks` by kb_id `:563`. All exact.
- `UpdateDatasetDocument` refuses by name at `document_dataset_update.go:283` (cite 280-285 holds), before any write.
- Pins: all 19 exist at tip.

## L25 — vision runs as fork code in index mode: HOLDS

- `git diff --stat 72032afa8 b3435a7e5` over `internal/ingestion/forkrun`, `internal/ingestion/forkindex`,
  `internal/visioncanonical`, `internal/entity/fork_profile.go`, `internal/dao/fork_profile.go`: only
  `forkindex/enrichment.go` (one header-comment line, the E-d digest re-record in `enrichment_recovery_test.go:100-103`)
  and `forkrun/vision_replay_manual_test.go` (`dao.InitDB()` signature). `vision_sidecar/` unmoved. No vision code path
  changed; the Python anchors are byte-identical to BASE.
- Every Go anchor symbol of L25 (`VisionSettings`, `validVisionSettings`, `planEnvelope`, `VisionModelConfig`,
  `validVisionFields`, `visionRun`, `visionAttempt`, `indexRange`, `VisionModelResolver`, `maxIndexRequest`,
  `IndexLimits`, `VisionConfig`, `ErrVisionAPIKey`, `ErrVisionKeyPayload`, `ErrVisionLegacyModel`) is defined at tip.
- Pins: all Go and Python names exist at tip.

## L26 — gateway admits vision by unit id; settings recorded; runtime lease and locks: HOLDS

- Same diff evidence as L25: gateway, runner, sidecar, slot lock, admission, budget, look-ahead and supervisor files
  unchanged by the merge. All anchor symbols defined at tip (`VisionRuntimeLease`, `VisionWait`,
  `ErrVisionRuntimeBusy`, `visionSettingsGate`, `RecordVisionSettings`, `GetVisionSettings`/`SetVisionSettings`,
  `VisionLock`, `CollectionLock`, `SlotLock`, `MaxSlots`, `Shared`, `answerEnsure`, `ErrSharedSchemaMutation`,
  `checkSettingsGeneration`, `ErrSettingsChanged`, `earlySettingsCheck`, `LargeSourceLease`, `LargeSourceWait`,
  `ErrLargeSourceBusy`, `CanonicalLookaheadLease`, `ChildBudget`, `ChildAdmission`, `errNoChildExclusion`,
  `ErrChildTooLarge`, `MaxVisionRangePages`, `qdrant.VisionName` `internal/engine/qdrant/vision_name.go:42`).
- Config keys (`fork_sidecar.index_slots`, `vision_slots`, `canonical_parallel`, `canonical_lookahead_slots`,
  `canonical_lookahead_children`, `child_sample_interval`) still parsed at `internal/server/config/fork_sidecar_config.go:45-67,404-419`
  (the tag's 95-line `ingestor_config.go` change does not touch them).
- Note (not a break): U10 changed Go Qdrant engine error text (`StatusError` without body); the "backend failure text
  kept and appended" rule (lines 1782-1786) lives in the unchanged forkindex/forkrun code and still holds; whether
  the appended text now carries a redacted class was not checked.
- Pins: all exist at tip.

## L27 — purge, dataset delete, user delete and status toggle cover vision: HOLDS, ANCHOR-STALE

- Purge/vision lifecycle code (`forkrun/purge.go` `SetVisionDocAvailability` :347, `DeleteDatasetLegacyVision` :367,
  `DropDatasetVisionCollections` :387; `internal/engine/qdrant/vision_lifecycle.go:209`) is unchanged by the merge.
- Dataset delete: legacy points by kb `crud.go:667` (before the row tx), `DropDatasetVisionCollections` after the commit
  `:862` (via `:835`).
- User delete moved to the tag's `internal/service/user_delete.go`. BASE had two legacy-vision loops
  (`internal/admin/user_delete.go:459` owned tenant, `:475` other tenants); tip has one loop over every
  `data.datasets` (`user_delete.go:234-240`), and `data.datasets` is every knowledgebase `created_by` the user, any
  tenant (`:325-329`): same coverage, including "datasets the user created in other tenants". Collections dropped
  after the commit over the same set (`dropDatasetVisionAfterDelete`, `:684-694`, called from `CleanupUserExternal` `:278`).
- Status toggle: batch path `document_dataset_update.go:131` `chunk_num > 0` guard, vision write `:163` after text
  `:141`, every revert through `revertStatusToggle` (`:134,144,165`; def `:215`, `WithoutCancel` + `WHERE id = ? AND
  status = ?` `:216-220`); single path `document_parse.go:1092,1097,1099`. Same call set as BASE.
- Stale anchor: line 1860 `internal/admin/user_delete.go` (file gone at tip) → `internal/service/user_delete.go`
  (`preStageExternal` :229-249, `dropDatasetVisionAfterDelete` :684).
- Pins: all exist at tip.

## L28 — TOC step in index mode: HOLDS

- `forkindex`, `visioncanonical`, `forkrun` unchanged by the merge (see L25); `vision_sidecar/` unmoved. Cited
  `forkindex/toc.go:384-387` is exact (the `source_region_provenance` refusal). Symbols `checkUpsert`,
  `surrogateString`, `IndexTOC` (`visioncanonical/index.go:135`), `validateTOC`, `checkTOCResult`, `ErrTOCMismatch`,
  `forkParserID` (`forkrun/runner.go:1083`) defined.
- Alias table: `pipeline.builtinAliases()` still returns `entity.BuiltinParserAliases()`
  (`internal/ingestion/pipeline/builtin_registry.go:150-152`; the upstream file did not reintroduce an inline map);
  `entity.BuiltinParserAliases` `internal/entity/dataset.go:72`, `LegacyParserID` `:101`.
- Joined-tenant chat provider: `forkrun/chatmodel.go:261` still uses `UserTenantDAO.IsJoinedTenant`.
- Status toggle leaves the TOC row alone: `isTOCRow` `internal/service/document/wiki_refresh.go:110-114`.
- Pins: all exist at tip.

## L29 — dataset access follows the fork's rule (v1.1.0 D8/D4, U4 M3, RV-1..RV-3): HOLDS, ANCHOR-STALE

- Fork-rule callers (codegraph): `codegraph callers DatasetReadable` → `route.DBStore.Accessible`
  (`internal/forkquery/route/store.go:104`) and `Registry.Recheck` (`internal/forkquery/registry.go:394`), plus the U4
  test. `DBStore.Accessible` production callers (`git grep "\.Accessible("`): `Shell.serve`
  (`route/route.go:437`), `Handler.Upstream` (`route/handler.go:127`), `forkEmbeddingCheck`
  (`service/dataset/fork_embedding_check.go:173`). `codegraph callers IsJoinedTenant` → exactly two production callers,
  `route.DBStore.JoinedTenant` (`store.go:287`) and `forkrun/chatmodel.go:261` (`byID`), as the section states.
- Deleted symbols: no `func ... Accessible`, `AccessibleE` or `GetJoinedTenantIDsByUserID` in `internal/dao`, and no
  call to `.AccessibleE(`/`.GetJoinedTenantIDsByUserID(` anywhere at tip.
- `DatasetReadable` (`internal/forkquery/dataset_readable.go:24-49`): blank id → false; reads by request id, checks
  the stored id with `permission.NewDatabaseChecker(db).CheckResource(..., OperationRead)` under
  `permission.WithIdentity(ctx, userID, ...)` (binds its own user); only denied / membership-not-found /
  not-found map to false, any other error is returned. Matches the text.
- M3: `resolveResourceForUser` (`internal/permission/policy.go:519`) owner branch `:537-553`: for dataset/document,
  owner access only with `TenantMember` membership; `ErrMembershipNotFound` drops to the non-owner path; any other
  error returned. `QueryScope` dataset-read owner arm `:200-212`: `(owner OR permission = team) AND EXISTS(valid
  user_tenant row, role owner/admin/normal)`. One predicate at both sites, as stated. `checkDependencyLoaded`
  `policy.go:460` exists.
- D8: `FileOwnerUserID` `internal/service/file/access.go:20-38` (cite 19-36, off by one at the end), owner check
  `:68` (cite 68-70 holds); `checkFileTreeAccess(..., OperationDelete)` `file_delete.go:44` exact; auto-parse
  `CheckDocumentWrite(ctx, docID, datasetID, permission.OperationRun, "")` `document_ingest.go:61` exact
  (`service/stub.go:87-98` exact); `database_source.go:1008-1014` exact (private/tenant visibility).
- D4: `lockAccessibleDatasetForUpdate` `internal/service/dataset/update.go:741-765` takes `FOR UPDATE` on the
  knowledgebase row then the tag's `NewDatabaseChecker(tx).CheckResource(..., OperationShare)`; callers exactly
  `update.go:212` and `fork_routes.go:582`.
- Stale anchor: line 2031 states in the present tense that `KnowledgebaseDAO.Accessible` (`internal/dao/kb.go`) grants
  team access by the fork's rule; that function is deleted at tip (line 2101-2102 says so). The rule now lives in
  `forkquery.DatasetReadable` + the tag's checker with M3 (`policy.go:537-553`). Same for line 2036
  (`GetKBByIDAndUserID`/`GetKBByNameAndUserID`, gone since rc2 per line 2054). Wording only; no behaviour gap found.
- Pins: all exist at tip (M3 `internal/permission/m3_lab_test.go`, U4 `internal/forkquery/route/u4_access_lab_test.go`,
  `internal/forkquery/u4_access_lab_test.go`, `internal/server/api/u4_retrieval_identity_lab_test.go`,
  `internal/service/dataset/u4_fork_access_lab_test.go`).

## L30 — fork `POST /api/v1/retrieval`; upstream retrieval/chat entries refuse fork datasets: HOLDS, ANCHOR-STALE

- Registration: `Router.SetForkRetrieval` `internal/router/router.go:81`; registered on `apiNoAuth` (`:184`, no auth
  middleware; `authorized.Use(AuthMiddleware())` is `:260-261`) for every method on `/retrieval` and `/retrieval/`
  (`:215-217`); `noRoute` `:806-811` sends `IsForkRetrievalPath` non-OPTIONS to the same handler. `server.go:263`
  passes `retrievalByKind(forkRetrieval, upstreamRetrievalIdentity(userService), ...)` (`fork_retrieval.go:263,282`);
  `startForkRetrieval` `:130`. Dispatch is the only handler behind both registrations and `noRoute`.
- `route.Handler.Upstream` (`internal/forkquery/route/handler.go:76`) checks `Store.Accessible` per id (`:127`), now
  `forkquery.DatasetReadable` (L29).
- Chat refusals: `sendSSECodedError(streamChan, dao.ErrForkChat)` `chat_session.go:1205-1206`; `BotService` guard
  `bot.go:67`; `ChatPipelineService` backstop `chat_pipeline.go:110`; channel: refused before the channel session in
  `PrepareChatChannelCompletion` (`internal/service/chat_channel_context.go:40`, guard `:87-95`, before
  `GetOrCreateForChannel` `:96`). Other named symbols (`WriteMethodNotAllowed`, `IsForkRetrievalPath`, `loadsColumn`,
  `checkMustNot`, `AnyForkProfile`, `NewDatasetNavigationByTreeWithDefaults`) defined.
- Stale anchors:
  - line 2216 `ChatChannelService.HandleIncomingMessage` (BASE `internal/service/chat_channel.go:298`) no longer
    exists; the tag moved channel turns to the chatter path → `PrepareChatChannelCompletion`
    (`internal/service/chat_channel_context.go:40`, guard `:93`). The "user gets the channel's apology reply" clause
    was not re-verified (L37 owns the channel path).
  - line 2270 pin `TestChannelMessageRefusesForkChatBeforeTheSession` → `TestChannelCompletionRefusesForkChatBeforeTheSession`
    (`internal/service/chat_fork_test.go:1070`).
- Pins: every other name / prefix exists at tip.

## L31 — fork settings on fork-profile datasets: HOLDS

- The merge changed nothing in the fork-settings code: `git diff --stat 72032afa8 b3435a7e5` over
  `internal/forksettings`, `service/dataset/fork_routes.go`, `fork_vision_settings.go`,
  `service/document/fork_document_update.go`, `server/api/fork_admission.go`, `handler/fork*.go`,
  `dao/fork_profile.go` shows one comment line (`forksettings.go`) and a test (`handler/forkmode_off_test.go`).
- Named symbols defined at tip: `startForkValidate`, `ForkSettingsMode`, `PlanDocumentPatch`, `UpdateDocumentConfig`,
  `forkVisionPending` (type, `fork_routes.go:533`), `CountActiveByDatasetID`, `SettingsLockWait`,
  `VisionChangeDecision`, `planForkVision`, `CheckReset`, `recheckWritten`, `resetForkDocument`,
  `resetDocumentTasks`, `SupersedeUnstartedTask`, `releaseDocumentCounters`, `dropEnrichmentTriggerOnReset`,
  `ServerErrorResponse`, `DatasetExtFields`, `CreateDatasetBlock`, `ApplyDatasetExt`, `GoParserID`,
  `AdmitDocumentAs`, `RunConfig`, `DocumentChunksIndexed`, `applyDocumentRename`.
- Rename probe: `checkRename` (`document_dataset_update.go:988`) runs before the SQL write in
  `updateDocumentNameOnly` (`:1025-1026`), in `RenameDocumentForRestore` (`:1100`, write `:1114`) and in the fork
  PATCH (`fork_document_update.go:175`). `codegraph callers updateDocumentNameOnly`: `UpdateDatasetDocument`
  (`:501`, after its fork refusal `:283`) and `UpdateDocument` (`document_crud.go:146`). The set of production
  document-name writers is the same shape at BASE and tip (one `UpdateByID(... "name" ...)` on documents); the
  file-manager `renameLinkedDocuments` gap is pre-existing (D16 §4) and not re-checked here.
- Pins: all names and prefixes exist at tip (`TestForkPatch*` 29, `TestUpdateForkDataset*` 42, `TestCreateForkDataset*` 10, ...).

## L32 — re-parse admitted before any purge; connector sync publishes after the clear: HOLDS

- Admission/guard call sites are identical at BASE and tip (`git grep` of `PrepareForkReparse(With)`,
  `AdmitDocuments(With)`, `.Holds(`, `BeforePurge`, `AfterEnqueue`, `Publish:` over non-test Go): `Ingest`
  (`document_ingest.go:231` `PrepareForkReparseWith`), `ChunkService.Parse` (`chunk.go:977` prepare → `:984` release →
  `:985` `WithGuard`), the clear's per-document admission (`document_parse.go` `forkGuard.Holds(doc.ID) &&
  !reparse.admission.Admits`), the sync hooks. `forkrun/admit.go` unchanged by the merge.
- v1.1.0 cites (R05, DS), all exact: `sync_document.go:194-206` (upload version + `FlushStates` after the hash commit,
  only for `DocumentActionAdded`), `datasetversion/stub.go:44` (`FlushStates`) and `:69`
  (`RecordContentVersionChangesOwnTx`) no-ops, equal-hash skip `:97-101`, `ensureSyncDocumentPostWrite` `:439-453` with
  the rename at `:449-452` under the `lockDocumentParse` taken at `:440` (no second lock), `syncSkipOwnsRow` `:442-445`
  and `:485-490`, auto-parse tail `:464-475`, unlock `:460`.
- `startForkAdmission` called in `Run` at `internal/server/api/server.go:131` (exact); `fork_admission_test.go:38`
  `TestForkAdmissionWiring` exact.
- Pins: all names and prefixes exist at tip.

## L33 — default superuser follows the fork's admin bootstrap: HOLDS

- `InitSuperUser`: `--admin` sets it (`cmd/ragflow_server.go:172`), the standalone admin service (`:724`); no
  `--init-superuser` flag anywhere in `cmd/` (kingpin parser `:73-101`). `Bootstrap(arguments.InitSuperUser)` at
  `internal/admin/server.go:100`, its error stops the server. Password-file write before the account, failure refuses
  (`internal/admin/bootstrap.go:306-314`, exact).
- One resolution path: the only readers of `DEFAULT_SUPERUSER_NICKNAME/EMAIL/PASSWORD` and `ADMIN_DEFAULT_PASSWORD`
  are `bootstrap.go:82,86,100` (the tag added the names as constants in `internal/common/environments.go:152-155`;
  no other reader); the env listings show only the email (`admin/service.go:1092-1095`, `service/system.go:430-436`).
  No `InitDefaultAdmin` at tip.
- Tenant name U+2018: `admin/service.go:1268` (`ownerTenantNameSuffix`, the v1.1.0 admin create path) and
  `service/user.go:180`; `TestCreateUserNickname` `internal/admin/user_create_test.go:21`, assertion `:87` exact.
- Deployment cites exact: `docker/.env:292` `ADMIN_DEFAULT_PASSWORD=admin`, `docker/docker-compose.yml:26`
  `command: []`, `:41-42` `env_file: .env`.
- Pins: all exist at tip.

## Impact checked

All from /home/jo/rf/ragflow_go-wp17 at b3435a7e5 (read-only):
- `codegraph callers GuardForkDocuments`, `GuardDocumentsByID`, `HoldGuard`, `DeleteTx`, `CleanupUserExternal`,
  `DatasetReadable`, `IsJoinedTenant`, `updateDocumentNameOnly`.
- `git grep` BASE vs tip of: `forkrun.(GuardForkDocuments|GuardDocumentsByID|HoldGuard|WithGuard)(`;
  `SetVisionDocAvailability(|revertStatusToggle(|DropDatasetVisionCollections(|DeleteDatasetLegacyVision(`;
  `PrepareForkReparse(With)?(|AdmitDocuments(With)?(|.Holds(|BeforePurge|AfterEnqueue|Publish:`;
  document/file `"name"` writers; `.Accessible(`; `ErrForkChat`; `EnvDefaultSuperuser*|EnvAdminDefaultPassword`;
  deleted symbols `Accessible|AccessibleE|GetJoinedTenantIDsByUserID|HandleIncomingMessage`.
- `git diff --stat 72032afa8 b3435a7e5 --` vision_sidecar; internal/ingestion/forkrun, forkindex, visioncanonical,
  fork_document.go, entity/dao fork_profile.go, engine/qdrant, server/config; forksettings, fork_routes.go,
  fork_vision_settings.go, fork_document_update.go, fork_admission.go, handler/fork*.go; internal/permission.
  `git diff` bodies of fork_document.go, forksettings.go, enrichment_recovery_test.go, vision_replay_manual_test.go,
  vision_quantization_test.go, forkindex/enrichment.go.
- `git show 72032afa8:internal/admin/user_delete.go` (BASE legacy-vision loops) and `:internal/service/chat_fork_test.go`.
- Pin sweep: every `Test*` token in doc lines 1328-2716 via `git grep -E "func (\(..\) )?Name\b" b3435a7e5`, prefixes counted.
- Line reads at tip for each cited span (ingestion_service.go, fork_document.go, dataset/crud.go, user_delete.go,
  document_dataset_update.go, update.go, access.go, file_delete.go, document_ingest.go, service/stub.go, policy.go,
  database_source.go, dataset_readable.go, route/store.go, registry.go, router.go, chat_channel_context.go,
  sync_document.go, server.go, fork_admission_test.go, datasetversion/stub.go, cmd/ragflow_server.go,
  admin/server.go, bootstrap.go, user_create_test.go, docker/.env, docker/docker-compose.yml, forkindex/toc.go,
  pipeline/builtin_registry.go).
