# D16 conflict inventory: dao / admin / common / handler / dataset / chunk / web

Read-only enumeration, 2026-11-07. Worktree `/home/jo/rf/ragflow_go-v100`, branch `lab/d16-v100`, merge of
`v1.0.0` (db1cd5929) in progress, HEAD = lab `4a3e80608`, base = rc3 `03c124615`. Line numbers are those of the
conflicted working file (zdiff3 markers). "ours" = lab, "theirs" = v1.0.0. No hunk was resolved.

Resolution rules applied (D15): fork guards stay; upstream permission/validation runs first; lab invariant semantics
and fork wire formats win; upstream signatures are taken; one path.

## 1. internal/dao/database.go (5 hunks)

Upstream commits touching the file since base: 89199670f (#20913 Vastbase metadata DB), 527fd0722 (#21749 provider
catalog atomic pointer, drops `modelProviderManager`), 84705f75c (#21914 resource user ownership,
`migrateResourceUserIDs`), 535e8f6d1 (#21921 `SkillSpace` in AutoMigrate), 13a1974b9 (#21955 `SeedSystemSettings`
replaces `initializeSystemSettingsEE`; stub removed from `stub.go`).

Lab change since base: `InitDB` split; `migrateDB` path runs `migrateSchema(ctx, conn)` under `withMigrateLock`
(L18 "One migrator at a time ... `InitDB(ctx, true)` runs the schema migrate (`migrateSchema` ...) under the MySQL
named lock `ragflow_migrate:<database>`"), server path adds `requireForkSettingsBackfill` (L18 "Migrate first: a
server mode refuses to start over any database without the backfill row"), models list renamed `migrateModels()`,
`migrateSchema` ends with `migrateForkSettingsGeneration` + `migrateForkSettingsBackfill`; fork entities appended to
the model list and to `autoMigrateRuntimeModels`.

Structural fact: all five hunks are alignment artefacts of the lab's `migrateSchema` extraction colliding with
upstream's `InitDB` rewrite. Upstream deleted the base `InitDB` connection block (moved below `autoMigrateModels`);
the lab did not touch that block, so the deletion auto-applied. Hunk 1 "ours" therefore starts mid-function
(`if migrateDB {`) with no `func InitDB` header — the resolution must reassemble `InitDB` = theirs header
(hunk 2 theirs) + ours body (hunk 1 ours).

| # | Lines | Enclosing | ours vs base | theirs vs base | Invariant | Proposed | Risk |
|---|---|---|---|---|---|---|---|
| 1 | 215-321 | tail of `InitDB` (ours) / `buildVastbaseMetaDSN`+`autoMigrateModels` header (theirs) | lab `InitDB` body: locked `migrateSchema`, server-path checks + `requireForkSettingsBackfill`, unlocked tail (`initializeSystemSettingsEE`, conversation indexes, `migrateIngestionTaskPipelineLogID`, `SeedCanvasTemplates`, provider load incl. `modelProviderManager = models.GetProviderManager()`), then `func migrateModels()` header | adds `buildVastbaseMetaDSN`, renames list func to `autoMigrateModels()` (#20913) | L18 (migrate lock, start check) | **blend**: keep theirs `buildVastbaseMetaDSN`; keep ours body verbatim except (a) `initializeSystemSettingsEE(ctx, DB)` -> `SeedSystemSettings(ctx, DB)` + error text "failed to seed system settings" (#21955; the EE stub no longer exists in `stub.go`, so ours does not compile); (b) delete `modelProviderManager = models.GetProviderManager()` (#21749; var removed from `model_provider.go`, which auto-merged to theirs); (c) rename `migrateModels` -> `autoMigrateModels` (upstream `vastbase_meta_integration_test.go:97,103,250` call it) and update the call in `migrateSchema` | `SeedSystemSettings` runs on both start paths, outside the migrate lock, as Pluck-then-`Create` without `OnConflict` (`system_settings_seed.go:insertMissingSystemSettings`): two processes starting together on a DB missing a seed row race on the `name` PK and the loser's `InitDB` fails. Pre-existing pattern for the tail (L18 says the tail "runs unlocked, as in server mode"), new writer. |
| 2 | 384-459 | `migrateModels` end (ours) / `autoMigrateModels` end + new `InitDB` header (theirs) | `return append(append(models, permissionDataModelsEE()...), billingDataModelsEE()...)` | `return dataModels` + new `InitDB`: dialect switch (`vastbase` -> `newVastbaseDialector`, default MySQL `newMigrationAwareDialector`), pool from per-dialect `maxConnections/staleTimeout`, `dataModels := autoMigrateModels()` | none | **blend**: ours `return append(...)`; theirs `InitDB` header from `func InitDB` through `SetConnMaxLifetime`; drop theirs `dataModels := autoMigrateModels()` (ours body never uses a local list — `migrateSchema` calls the func) | `withMigrateLock` returns `fn(db)` unlocked when `Dialector.Name() != "mysql"`; the vastbase dialector reports `postgres`, so a vastbase `--migrate` runs unlocked. Lab is MySQL-only; record as gap, not a regression. |
| 3 | 461-647 | `migrateSchema` head (ours) / base `InitDB` migrate branch (theirs) | `migrateSchema(ctx, db)` with every step on `db` (lock connection pool) | same base step list on `DB` + new `migrateResourceUserIDs(ctx, DB)` after `migrateConversationReferences` (#21914) | L18 (all migrate steps on `db`), L38 ("All of it runs inside the L18 migrate lock") | **ours** + add `if err = migrateResourceUserIDs(ctx, db); err != nil { return fmt.Errorf("failed to backfill resource user IDs: %w", err) }` after `migrateConversationReferences(ctx, db)` and before the "Database schema migrated successfully" log (i.e. before the fork settings steps). Pass `db`, not `DB`. Drop theirs server branch (ours has it in `InitDB`). | Taking theirs would run every step on the global `DB` outside the lock and lose `requireForkSettingsBackfill`. |
| 4 | 649-687 | `migrateSchema` (ours) / `InitDB` tail (theirs) | `migrateIngestionLogRunIdentity(ctx, db)` | `SeedSystemSettings(ctx, DB)` + conversation indexes + `migrateIngestionTaskPipelineLogID(ctx, DB)` | L18 | **ours** (the tail lives in ours `InitDB`, hunk 1, with change (a)) | none |
| 5 | 694-709 | `migrateSchema` (ours) / provider-load tail (theirs) | AutoMigrate loop over `migrateModels()` on `db` + `migrateBillingSchemaEE(ctx, db)` | drops `modelProviderManager = ...` | L18 | **ours**, loop over `autoMigrateModels()` | none |

### New migrate steps v1.0.0 adds (database.go + migration.go + auto-merged dao files)

| Step | Where it runs | Inside the lab migrate lock on `db`? | DDL | Sidecar Peewee effect (`vision_sidecar/vendor/api/db/db_models.py`, read-only) |
|---|---|---|---|---|
| `migrateNameColumnWidths` (#22020, 6ece20514) | `RunMigrations` (first step of `migrateSchema`) | yes (RunMigrations gets `db`) | `migrator.AlterColumn` widens `pipeline_operation_log.pipeline_title` 32 -> 255 (`common.PipelineTitleLimit`) and `tenant.name` 100 -> 128 (`TenantNameLimit`; entity `size:128`, still nullable). Widen only, idempotent (skips when width >= target). Comment: MySQL may rebuild the table. | Peewee declares `pipeline_title max_length=32`, `tenant.name max_length=100`. No narrowing: Peewee `alter_column_type` is used only by `migrate_db`/`widen_model_reference_columns`, which no lab sidecar worker mode runs (L38: only `harness/oracle_run.py` and vendor server/init_data would). Widening is write-compatible. |
| `pipeline_operation_log.pipeline_version_id varchar(32) NULL` (#21916, 5b54cb0da) | inside `migrateIngestionLogRunIdentity` (auto-merged, `migration.go:518-524`) | **both**: inside the lock in `migrateSchema`, and *also* on the server start path (`InitDB(ctx,false)` calls `migrateIngestionLogRunIdentity(ctx, DB)` unlocked) | ADD COLUMN, nullable | Peewee `PipelineOperationLog` has no such column; nullable add is insert-compatible. |
| `SkillSpace` in AutoMigrate (#21921) | AutoMigrate loop | yes | creates `skill_spaces` if missing | not a Peewee table in the lab copy (not found by the column scan) |
| `user_id` columns on 13 resource tables (#21914) via AutoMigrate of entity `UserID ... size:32;not null;default:'';index` | AutoMigrate loop | yes | ADD COLUMN `user_id varchar(32) NOT NULL DEFAULT ''` + index on chat_channel, compilation_template(_group), connector, dialog, file, knowledgebase, memory, search, mcp_server, skill_spaces, document, evaluation_datasets. AutoMigrate on the server path (`autoMigrateRuntimeModels`) covers only runtime models. | Peewee models of these tables declare **no** `user_id`. Inserts omitting it get `''` (default), so writes do not fail. Semantic risk: any sidecar-written row keeps `user_id=''`; upstream readers that filter by `user_id` (v1.0.0 ownership) would not see it. Lab: Go is the single mutation applier for Go-owned rows; check whether the sidecar inserts any of these tables (open decision O3). |
| `migrateResourceUserIDs` (#21914) | must be placed in `migrateSchema` (hunk 3) | yes once placed with `db` | DML only: `UPDATE <t> SET user_id = COALESCE(NULLIF(owner,''), NULLIF(tenant_id,''), '') WHERE user_id IS NULL OR user_id=''`; errors out if `user_id` is missing after AutoMigrate. Marker `v1.0.0.1` on the shared `mysql_migration.database.version`. | touches `knowledgebase`, `document`, `file`, `dialog`, `search` rows the sidecar reads; values only in the new column. Fork tables untouched. Lab marker is at `v1.0.0-rc3.dev7` (L38); `parseMigrationVersion` maps `v1.0.0.1` to post-release `v1.0.0-1`, which sorts after `rc3.dev7` (`migration_version_test.go:57-58`), so the step runs once and then skips. |
| `knowledgebaseParserConfigTargetVersion` "v1.0.0-rc2" -> "v1.0.0-rc2.dev1" | constant | n/a | none | none (lab marker already past it, skip) |
| `modifyColumnTypes` early return on vastbase | RunMigrations | yes | none on MySQL | none |
| `SeedSystemSettings` (#21955) | InitDB tail, both modes | **no** (unlocked tail) | INSERT missing `system_settings` rows from `conf/system_settings.json` | `system_settings` is shared (Peewee `name` PK); insert-only, never overwrites; lab marker row `fork_settings.backfill` is not in the seed file. Race noted in hunk 1. |

No v1.0.0 step drops or renames a column or index.

Checked: `&entity.SkillSpace{}` is present in the merged shared model list (`database.go:361`); the
`//go:linkname daoModelProviderManager` in `internal/service/tenant_test.go` is gone after the auto-merge. Tagged
tier (L38): the new upstream `internal/dao/vastbase_meta_test.go` / `vastbase_meta_integration_test.go` call
`autoMigrateModels`, `isVastbaseMetaDB` and `openVastbaseMetaForSQL`; after resolution, typecheck them
(`build.sh --test-integration-go -run '^$' ./internal/dao/...`).

## 2. internal/dao/migration.go (1 hunk)

| # | Lines | Enclosing | ours vs base | theirs vs base | Invariant | Proposed | Risk |
|---|---|---|---|---|---|---|---|
| 1 | 564-588 | between `createIngestionLogIndexIfMissing` and `migrateKnowledgebaseNameUnique` | deleted `isDuplicateColumnError` (lab 3051d3254: "one 1060 classifier", every caller uses `isDuplicateColumnErr`, `errors.As` on `*mysql.MySQLError` Number 1060) | extends `isDuplicateColumnError` with `isPostgresDuplicateObjectErr` (#20913) | none named (review_f_e_fix2 decision) | **ours** (delete), plus two auto-merged fixups: `migration.go:521` (`pipeline_version_id` add, upstream) `isDuplicateColumnError` -> `isDuplicateColumnErr`; extend lab `isDuplicateColumnErr` to `... || isPostgresDuplicateObjectErr(err)` so the vastbase path keeps upstream's convergence (one classifier). Port upstream `migration_test.go:145` case table (auto-merged, calls `isDuplicateColumnError`) to `isDuplicateColumnErr`; its text-only 1060 cases must become `*mysql.MySQLError{Number:1060}` values. | Taking theirs reintroduces a second (text) classifier; leaving `migration.go:521` / `migration_test.go:145` unedited fails compilation. |

Non-conflicting upstream changes in migration.go that interact with lab guards: `migrateNameColumnWidths` and the
`pipeline_version_id` add (table above). `dsl_version_migration.go` auto-merged onto lab's `isDuplicateColumnErr`
(lines 37, 58) — fine.

## 3. internal/admin/service.go (2 hunks)

Upstream: 6ece20514 (#22020 name limits: `utility.TruncateRunes(..., common.TenantNameLimit)`), 84705f75c (#21914
root folder `UserID`, auto-merged at `service.go:323`), d554abaca (`ListUsers` moved to `user_list.go`), 89199670f
(vastbase status probe `pingDatabaseStatus`, auto-merged), 5fa1879de / d3ee290f5 (`ListAllModels` moved to the
model-provider service; auto-merged away).

| # | Lines | Enclosing | ours vs base | theirs vs base | Invariant | Proposed | Risk |
|---|---|---|---|---|---|---|---|
| 1 | 215-297 | `Service.CreateUser` step 2 | inline tenant build replaced by `createOwnerTenant(ctx, tx, userID, user.Nickname)`; default models moved to the owner `user_tenant` row (`withConfiguredDefaultModels`) | tenant name `utility.TruncateRunes(nickname+"'s Kingdom", common.TenantNameLimit)` | L38 ("Writers of the owner row: admin `createOwnerTenant` + `withConfiguredDefaultModels`"), L33 (U+2018 name) | **ours**; port the truncation into `createOwnerTenant` (`service.go:~1808`): `tenantName := utility.TruncateRunes(nickname+ownerTenantNameSuffix, common.TenantNameLimit)` (keep the `utility` import theirs adds) | Taking theirs puts default models back on `tenant` (columns dropped by rc3 `migrateTenantDefaultModels`) and the ASCII apostrophe back. |
| 2 | 1369-1803 | between `UpdateServer` caller and `createOwnerTenant` | `ownerTenantNameSuffix = "\U00002018s Kingdom"`; upstream bootstrap block (`adminBootstrapPasswordFile`, `configuredSuperuserNickname`, `InitDefaultAdmin`, `addTenantForAdmin`) deleted — lab's single implementation is `internal/admin/bootstrap.go` (`Service.Bootstrap`, `addTenantForAdmin(tx, ...)`) | only `addTenantForAdmin` tenant-name truncation | L33 ("`internal/admin/bootstrap.go`, the one implementation ... an upstream change to `InitDefaultAdmin` ... must not bring back a literal password or a second resolution path") | **ours** (the constant only). Truncation lands in `createOwnerTenant` (hunk 1 note), which `bootstrap.go:378` also uses. | Taking theirs revives a second bootstrap path (L33 violation) and duplicate `addTenantForAdmin` symbol (method vs lab func). Upstream `default_admin_password_test.go` is absent in the merged tree (lab deleted it; upstream did not touch it), so no test drags it back. |

Signature notes: none for lab callers (`createOwnerTenant` is lab-owned). `internal/service/user.go:176` (Register,
U+2018) is not truncated upstream either; no action.

## 4. internal/common/http.go (1 hunk)

Upstream: a26066c87 (#21858 "refine response data") moves the envelope to new `internal/common/response.go`
(`Respond`, `RespondSuccess`, `RespondError`, `RespondSuccessList`, `ResponseOptions{Total, Detail}`) and deletes
`SuccessWithData`, `SuccessWithDataAndTotal`, `SuccessNoData`, `SuccessWithMessage`, `ErrorWithCode`,
`ResponseWithCodeData`, `ResponseWithHttpCodeData`, `ResponseWithDetail`, `responseMessage`, `response`,
`errorResponse`. ba80c3de0 (#21949) makes `allowAnyHost()` read `ALLOW_ANY_HOST` (`AllowConfiguredPrivateHost`) and
deletes `AllowAnyHostForTest` (no lab user; `docker/.env:318 ALLOW_ANY_HOST=0`); auto-merged.

New wire semantics (`response.go:Respond`): `data` is `omitempty` and is emitted only for struct/array/non-nil
map/slice; scalars (`true`, `false`, strings, numbers) and nil are silently dropped. The fork's `get_json_result`
(`ragflow_p1/api/utils/api_utils.py:255`) always emits `{"code","message","data"}` with `data: null` by default.

| # | Lines | Enclosing | ours vs base | theirs vs base | Invariant | Proposed | Risk |
|---|---|---|---|---|---|---|---|
| 1 | 717-898 | response helpers block | base helpers + lab `noMessageResponse` / `SuccessNoMessage` (fork `get_result` success envelope) | block deleted (moved to `response.go`) | L38 ("`common.SuccessNoMessage` is the fork's `get_result` success envelope (no `message` key) on the fork wire") | **blend**: take theirs (delete the old helpers, one envelope path) and keep only `noMessageResponse` + `SuccessNoMessage` (move beside `response.go` or keep in http.go). Port the 8 lab files still calling deleted helpers (list below) to `RespondSuccess`/`RespondError`/`Respond` — except fork-wire sites, see O1. | Fork-wire sites that rely on `data: null` / `data: false` change shape under `Respond`. |

Lab call sites of deleted helpers in the merged tree (`grep 'common\.(SuccessWithData|ErrorWithCode|ResponseWithCodeData|ResponseWithHttpCodeData)('`):
`internal/handler/fork_settings.go:35,47,50`, `fork_embedding_check.go:98,112`, `error.go:80` (base side of the hunk
only), `document.go:718,1746,1748`, `chat_session.go:170-201`, `symbol_maps.go:70`, `dify_retrieval_handler.go:266,270`,
`document_apply_parser_config.go:35,37`. Several are in other inventories' conflicted files; all must compile against
`response.go`.

## 5. internal/handler/error.go (1 hunk)

| # | Lines | Enclosing | ours vs base | theirs vs base | Invariant | Proposed | Risk |
|---|---|---|---|---|---|---|---|
| 1 | 73-84 | `HandleNoRoute` MethodNotAllowed branch | adds the dataset-retrieval-path condition (`datasetRetrievalPath.MatchString(forkRulePath(...))`, not DELETE/OPTIONS) and answers with `route.WriteMethodNotAllowed(c.Writer)` (fork `server_error_response` bytes) — 4cfee9aa2/ee202f60e Gate Q1 | `ResponseWithCodeData(..., false, ...)` -> `RespondError(...)` (#21858): drops `data:false` | L30 ("every upstream retrieval path refuses fork datasets by name"; fork `/retrieval` wire) | **ours** | none; theirs would lose the retrieval-path branch and `data:false` parity. |

## 6. internal/handler/dataset.go (1 hunk)

Upstream: b955316c7 (#21822 log hooks, `operationLog.UserID`), 306541333 (#21831), a26066c87 (#21858), e9b1b6b48 /
42fc0bac4 / ff985091f / 7dd0164fb (identity from context), 5fa1879de (page_size max 100).

| # | Lines | Enclosing | ours vs base | theirs vs base | Invariant | Proposed | Risk |
|---|---|---|---|---|---|---|---|
| 1 | 250-270 | `DatasetsHandler.CreateDataset`, after `GetUser` | fork branch: `ForkSettingsMode()` -> `readForkSettingsBody` -> `CreateForkDataset(ctx, user.ID, ...)` -> `SuccessNoMessage` (a98fe32e9, Gate F F-e) | `operationLog.UserID = user.ID` | L31 ("Fork settings on fork-profile datasets: the fork's validators ... refusals before side effects"); L18 (qdrant engine: every dataset fork-profile) | **blend**: theirs `operationLog.UserID = user.ID` first, then ours fork branch unchanged. Optional: set `operationLog.Code/Error` in the fork branch's error path for audit parity. | Upstream's billing quota check (`billing.CheckResources`, Apps+1) sits *after* body parsing in the upstream path; the fork branch returns before it. In OSS `billing.Get()` is nil/disabled, so no effect; with `ee` tags the fork create bypasses the quota (O2). |

Non-conflicting upstream change that breaks a lab guard (silent mis-merge, compile failure):
- `DatasetsHandler.CheckEmbedding` (`dataset.go:~1029-1046`): upstream changed `user, errorCode, ... := GetUser(c)`
  to `_, errorCode, ...` and deleted `userID := strings.TrimSpace(user.ID)`; the lab fork branch
  `h.checkForkEmbedding(c, c.Param("dataset_id"), userID)` (lab `HEAD:dataset.go:978-992`) now references an
  undefined `userID`. Fix: restore `user` + the `userID` empty check before the fork branch, or use
  `permission.UserIDFromContext(c.Request.Context())`.
- `UpdateDataset` fork branch (`dataset.go:505`) auto-merged after `GetUser` + the user-id check — order as before.

## 7. internal/service/dataset/crud.go (1 hunk)

| # | Lines | Enclosing | ours vs base | theirs vs base | Invariant | Proposed | Risk |
|---|---|---|---|---|---|---|---|
| 1 | 55-75 | `DatasetService.CreateDataset` head | refusal on `ForkSettingsMode()` ("fork-profile datasets are created through the fork's settings route") before identity | signature drops `subject permission.Subject`; identity from `permission.UserIDFromContext` / `TenantIDFromContext`, tenant defaults to user (b9d814f24 #22005, 7dd0164fb #21923) | L18 ("On the qdrant engine every dataset is fork-profile"), L31 | **blend**: theirs signature + identity lines; ours refusal placed after the `tenantID == "" || userID == ""` Unauthorized check (upstream validation first), before any write | none (refusal precedes every write either way). |

Callers that must adapt (CodeGraph `callers CreateDataset --file crud.go`, 33 sites; all non-lab ones already pass
ctx only): handler `dataset.go:343` already `CreateDataset(ctx, &req)`; lab test
`create_test.go:633-647` (`TestCreateDataset_QdrantEngineWritesForkProfile`) still passes `testDatasetSubject("tenant-1")`,
which no longer exists — switch to `withDatasetTestContext(t.Context(), "tenant-1", "tenant-1")`
(`setup_test.go:104`). `permission.Subject` itself is gone in v1.0.0 (no `type Subject` under `internal/permission`);
lab files still using it (other inventories): `service/document/{document_dataset_update.go,
document_apply_parser_config.go, fork_apply_parser_config.go, fork_apply_mysql_integration_test.go,
lock_order_mysql_integration_test.go}`, `service/chat_channel_test.go`, `service/model_service_test.go`,
`handler/dify_retrieval_fork_test.go`.

Rest of the upstream crud.go diff: identity-from-context in `DeleteDatasets`/`ListDatasets`/`ListDatasetFilters`
(signatures drop `userID`), `UserID: userID` on the new knowledgebase row (#21914), default embedding/chat via
`ModelFactory.ResolveDefaultInfo(permission.WithTenantID(ctx, tenantID), ...)` (6aec415a3/#21740 line), name-limit
message text, `common.DefaultPage/DefaultPageSize`. All auto-merged; merged `crud.go` has no remaining `subject`
references outside the hunk. Lab `DeleteDatasets` fork steps (VG retirement, task rows last) follow the upstream
permission checks (merged `crud.go:422-470`).

## 8. internal/service/dataset/create_test.go (1 hunk)

| # | Lines | Enclosing | ours vs base | theirs vs base | Invariant | Proposed | Risk |
|---|---|---|---|---|---|---|---|
| 1 | 13-19 | imports | adds `ragflow/internal/forksettings/validate` (keeps `permission`) | drops `ragflow/internal/permission` | L18 pin `TestCreateDataset_QdrantEngineWritesForkProfile` | **blend**: keep `validate`, drop `permission` (unused once the lab test uses `withDatasetTestContext`); adapt lines 633-647 as in §7 | Test fails to compile if left as is. |

## 9. internal/service/chunk/chunk.go (4 hunks)

Upstream: b9d814f24 (#22005), 7dd0164fb (#21923), 42fc0bac4 (#21892), e9b1b6b48 (#21856), 6aec415a3 (#21740), 5fa1879de.

| # | Lines | Enclosing | ours vs base | theirs vs base | Invariant | Proposed | Risk |
|---|---|---|---|---|---|---|---|
| 1 | 91-101 | `ChunkService` fields | adds `forkGuard dao.ForkGuard` (Gate Q1, 4cfee9aa2) | `checkDatasetAccessFunc func(string) error` | L30 ("every upstream retrieval path refuses fork datasets by name") | **blend**: ours `forkGuard` + theirs `func(string) error` | none |
| 2 | 107-118 | `ChunkService` fields | adds `prepareForkReparseFunc` (L32 batch guard + admission, 5575cda07) | `startParseDocumentsFunc` drops `userID string` | L32 (re-parse guard/admission before the first clear) | **blend**: theirs `startParseDocumentsFunc` signature + ours `prepareForkReparseFunc` | Must match the resolved `DocumentService.StartParseDocuments` signature (`document_ingest.go`, other inventory). |
| 3 | 722-762 | before `checkDatasetAccess` | deletes `checkDuplicateIDs` (lab 22dd8faf9 moved callers to `service.CheckDuplicateIDs`, `chunk_types.go:108`) | keeps `checkDuplicateIDs`; `checkDatasetAccess(ctx, datasetID string, operation)` | none | **blend**: ours deletion + theirs `checkDatasetAccess` signature (no caller of `checkDuplicateIDs` in the merged tree) | none |
| 4 | 866-872 | `ChunkService.Parse` start loop | `startParse(ctx, doc, kb, userID, StartParseOptions{RerunWithDelete: true, Admission: admission})` | drops `userID` | L32 | **blend**: `startParse(ctx, doc, kb, document.StartParseOptions{RerunWithDelete: true, Admission: admission})` | Dropping `Admission` (theirs) would re-admit per document after the batch guard (L32 break). |

Guard order check: `RetrievalTest` runs upstream's per-dataset `CheckResource(..., OperationUse)` and kb load, then
`s.forkGuard` (merged `chunk.go:220-225`), before any model call — upstream permission first, fork refusal second. No
upstream early return was added in front of `prepareForkReparse` in `Parse` (permission check, doc lookup,
`AssertIngestionTasksTerminal`, then the L32 guard).

Lab tests to adapt: `chunk_image_restore_test.go:116` and `chunk_reparse_test.go:154` (`func(string, string) error`),
`chunk_reparse_test.go:155,207` (`startParseDocumentsFunc` with `userID string`).

## 10. web/src/pages/dataset/dataset/dataset-action-cell.tsx (1 hunk)

Upstream: d543182ea (#21908 ee seam layer: `DatasetActionCellProps`, `datasetEditButtonDisabled`,
`useDocumentActionCellOverrides`, `DocumentPrivilegeAction`).

| # | Lines | Enclosing | ours vs base | theirs vs base | Invariant | Proposed | Risk |
|---|---|---|---|---|---|---|---|
| 1 | 48-59 | `DatasetActionCell` props | adds `Partial<UseEnrichmentOverrideShowType>` and `const { t } = useTranslation()` (D24 slice B, b4ae5983e) | named `DatasetActionCellProps` type with `datasetEditButtonDisabled?` | none (D24 fork document dialogs) | **blend**: `DatasetActionCellProps = {record; datasetEditButtonDisabled?} & UseRenameDocumentShowType & Partial<UseEnrichmentOverrideShowType> & Pick<UseRowSelectionType,'setRowSelection'>`; destructure `datasetEditButtonDisabled`; keep `const { t } = useTranslation();` (used by the enrichment button title) | The lab enrichment-override button (merged file ~line 159) stays `disabled={isRunning}`; upstream's edit gate (`actionDisabled`) would not cover it. Proposed: `disabled={actionDisabled}` so the permission gate applies to the fork write too. |

## 11. web/src/pages/dataset/dataset/parsing-status-cell.tsx (1 hunk)

| # | Lines | Enclosing | ours vs base | theirs vs base | Invariant | Proposed | Risk |
|---|---|---|---|---|---|---|---|
| 1 | 170-185 | `ParsingStatusCell.handleOperationIconClick` | option type `DocumentIngestOption` (`@/services/document-ingest-adapter`), plus `enable_vision_rag` on `ReparseDialog` (auto-merged) | early `if (datasetEditButtonDisabled) return;` (#21908) | none | **blend**: `(option?: DocumentIngestOption) => { if (datasetEditButtonDisabled) { return; } handleRunDocumentByIds(record, isRunning, option); }` | none |

## Open decisions

- O1 (wire), narrowed per site. The old `response` struct had `json:"data"` without omitempty, so every old-helper
  site emitted `data: null`. Fork helpers (`ragflow_p1/api/utils/api_utils.py`): `get_json_result` always emits
  `data`; `get_result` emits `data` only on success when not None; `get_error_data_result` never emits `data`.
  - `fork_embedding_check.go:112` mirrors the fork's `check_embedding` result branch
    `get_json_result(code=result["code"], message=..., data=result["data"])`
    (`ragflow_p1/api/apps/restful_apis/dataset_api.py:1457ff`): `data` must stay present (also `null`). `Respond`
    drops it → needs a lab fork-envelope writer (`{"code","message","data"}` always) beside `SuccessNoMessage`.
  - `fork_embedding_check.go:98` (`embd_id` refusal) mirrors `get_error_data_result` (no `data` key): `RespondError`
    is *closer* to the fork than the old helper (which added `data: null`). Same expectation for the fork settings
    body/validation refusals (`fork_settings.go:35,47`) if they mirror `get_error_data_result`/`get_error_argument_result`
    — check against the fork-settings goldens before choosing.
  - `fork_settings.go:50` (generic server error), `dify_retrieval_handler.go:266,270` (lab fork-guard 500s): lab-own
    answers, not a fork byte contract → `Respond`/`RespondError`.
  - `document.go:1746/1748` (pydantic-style messages): other inventory; verify which fork helper answers them.
- O2 (ee only): fork dataset create bypasses upstream's billing app quota. OSS unaffected.
- O3 (schema): sidecar never writes `user_id` on the 13 resource tables (Peewee has no field; default `''`). Confirm no
  sidecar mode inserts `knowledgebase`/`document`/`file`/`dialog`/`search` rows, or such rows stay owner-less to
  upstream's `user_id` readers.
- O4: name of the model-list func — take upstream's `autoMigrateModels` (needed by `vastbase_meta_integration_test.go`).

## Failures

UNIT: dataset.go CheckEmbedding (auto-merged, outside the listed hunks) / VERDICT: FAIL (compile) / REASON: upstream
dropped `user` and `userID`; lab fork branch still uses `userID` / EVIDENCE: merged `internal/handler/dataset.go:1029`
(`_, errorCode, errorMessage := GetUser(c)`) vs `HEAD:internal/handler/dataset.go:979,991` / SCOPE: `CheckEmbedding` only.

UNIT: migration.go `pipeline_version_id` add + `migration_test.go:145` (auto-merged) / VERDICT: FAIL (compile once the
hunk takes ours) / REASON: call `isDuplicateColumnError`, deleted by lab 3051d3254 / EVIDENCE: merged
`internal/dao/migration.go:521`, `internal/dao/migration_test.go:145-146` / SCOPE: those two sites + `isDuplicateColumnErr`.

UNIT: database.go hunk 1 ours / VERDICT: FAIL (compile) as-is / REASON: `initializeSystemSettingsEE` removed from
`stub.go` by 13a1974b9; `modelProviderManager` removed by 527fd0722 / EVIDENCE: `grep initializeSystemSettingsEE
internal` hits only `database.go:243,652`; merged `internal/dao/model_provider.go:31-50` has no var / SCOPE: InitDB tail.

