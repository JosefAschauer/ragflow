# U14-V diff check, range C (L34-L57) at `fde54cfcd`

Tree `/home/jo/rf/ragflow_go-wp17` (HEAD `fde54cfcde`), read-only. Diff `3bc93af1a..fde54cfcd -- docs/develop/go_lab_rebase_prompt.md`,
hunks whose new-side start lies in doc lines 2775-4095 (L34 ... L57). Hunk-to-commit attribution from per-commit `git diff -U0 <c>~1 <c>`.

Impact checked: CodeGraph CLI `codegraph callers DeleteTx` (to confirm the admin path reaches
`service.UserDeletionService`; the CLI result listed only the canvas DAO homonyms, so the admin caller was confirmed by
`/usr/bin/grep`: `internal/admin/service.go:327`). Callers of `SeedSystemSettings`, `MigrateLegacy`/`migrateLegacy`,
`RunMigrations`, `ForkSettingsMode`, `folderObjectKey`, `newDocEngine`, `checkForkMode` were enumerated with
`/usr/bin/grep -rn` over `internal/` and `cmd/` (the claims are "only"/"its callers"/"runs in" claims, so the full
caller set was needed). Serena not activated.

Skipped per brief (lead already checked): L34 lines 2823-2826 (the `1e460aeab` rewrite) and L38-h (doc 3160-3167).

## L34

| UNIT | CLAIM | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|---|
| L34 doc 2822 | "Behaviour change (WP17 U3, F-R3-3; recorded in U14)" | HISTORY | attribution to a past unit, no rev named | - | none |
| L34 doc 2823-2826 | registry check order / cites | (skipped) | lead checked the `1e460aeab` hunk | brief "Already checked" | - |

## L38

| UNIT | CLAIM | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|---|
| L38 doc 3126 | `migrateModelTypeLayout` is the first step of `MigrateLegacy`'s non-SQLite branch, `database.go:737-741` | HOLDS | `} else {` at 737, comment 738-740, call at 741, before `RunMigrations` (749) and the AutoMigrate loop | `internal/dao/database.go:737-749` | none |
| L38 doc 3156 | server modes refuse on `NeedsMigration`, which only reads (`runner.go:53-73,131-145`) | HOLDS | 53-73 is `NeedsMigration` (readVersion + `forkStepsReady`), 131-145 is `readVersion`; `forkStepsReady` -> `dao.ForkStepsReady` (require* checks) and `RequireEnrichmentVerdictsMigrated` (`legacyRows`) read only; refusal at `cmd/ragflow_server.go:560-563` | `internal/migration/runner.go:53-73,131-145`; `internal/migration/fork_steps.go:38-48`; `internal/dao/fork_steps.go:38-51`; `internal/ingestion/forkrun/enrichment_migration.go:76-85` | none |
| L38 doc 3160-3167 (L38-h) | - | (skipped) | lead checked | brief | - |

## L39

| UNIT | CLAIM | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|---|
| L39 doc 3231 | fork detach is `detach_document_qdrant_ownership`, vendored `api/db/services/document_service.py:1023`; fields `source_doc_ids`, `source_id`, `doc_ids_kwd`; 1,000 per page | HOLDS | def at 1023; loop over the three fields; `page_size = 1000`; all pages read before writes | `vision_sidecar/vendor/api/db/services/document_service.py:1023,1039-1061` | none |
| L39 doc 3265 | admin user delete is `internal/service/user_delete.go` `deleteDatabaseRows`, `:921`; marker and build rows deleted there | HOLDS | func at 921 (to 1368); `dao.DeleteDatasetRows` in 1,000-id batches at 1280-1284 inside it; admin reaches it via `servicepkg.UserDeletionService{}` | `internal/service/user_delete.go:921,1276-1284`; `internal/admin/service.go:327` | none |
| L39 doc 3267-3268 | on qdrant the vg1 points go in the pre-stage per-dataset store drop (`preStageExternal`, `:245-249`) | HOLDS | `preStageExternal` (229) loops `data.datasets`, `DropChunkStore` when `GetType()=="qdrant"` at 245-249; called from `preStage` (221) from `DeleteTx` (163), before the row transaction | `internal/service/user_delete.go:163,221,229-249` | none |
| L39 doc 3268-3269 | other engines: after the commit in `deleteExternalData` (`:439`), non-qdrant branch `:537-538` | HOLDS | `deleteExternalData` at 439, called from `CleanupUserExternal` (270), documented as post-commit (260-266); `if docEngine.GetType() != "qdrant"` at 537, `dropUserChunkStore` at 538 | `internal/service/user_delete.go:260-270,439,536-541` | none |

## L40

| UNIT | CLAIM | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|---|
| L40 doc 3299 | `_maybe_queue_visual_graph` at vendored `document_service.py:2155`, called at `:1999` | HOLDS | def at 2155; `cls._maybe_queue_visual_graph(d)` at 1999 | `vision_sidecar/vendor/api/db/services/document_service.py:1999,2155` | none |

## L41

| UNIT | CLAIM | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|---|
| L41 doc 3447 | `migrateColumnWidths` is the tag's rename of `migrateNameColumnWidths`, `migration.go:166`, called at `:87` | HOLDS | def at 166, call at 87 (inside `RunMigrations`, 41-); v1.0.0 had `migrateNameColumnWidths` (v1.0.0 `migration.go:66,131`) | `internal/dao/migration.go:41,87,166`; `git show v1.0.0:internal/dao/migration.go` | none |
| L41 doc 3446-3448 | `migrateResourceUserIDs` after `migrateConversationReferences`, `migrateColumnWidths` "in `RunMigrations`" | FALSE (partial; wording carried from pre-U14 text, the changed line restates it) | read as all three in `RunMigrations`: only `migrateColumnWidths` is; the other two are called directly in `MigrateLegacy` (order holds: references 808, resource IDs 811). All three are still inside the migration lock (both functions run only under `migration.Migrate`) | `internal/dao/database.go:808,811`; `internal/dao/migration.go:87`; `RunMigrations` only caller `internal/dao/database.go:749` | L41 doc 3446-3447 wording: "in `MigrateLegacy` ... `migrateColumnWidths` in `RunMigrations`" |
| L41 doc 3449 | `SeedSystemSettings` (`database.go:827`) runs only in baseline `MigrateLegacy` | HOLDS | 827 is the only call site (def `internal/dao/system_settings_seed.go:51`); `MigrateLegacy`'s only caller is `migration.migrateLegacy` (`legacy.go:11-12`), passed as baseline at `runner.go:85` | `internal/dao/database.go:827`; `internal/migration/legacy.go:11-12`; `internal/migration/runner.go:85` | none (cite is the call site, consistent with "runs in") |
| L41 doc 3449-3450 | under the same lock (`runner.go:84-89`, `:104-116`) | HOLDS | `withMigrationLock` wraps `migrate` at 84-89; baseline only when `!initialized` at 104-116 | `internal/migration/runner.go:84-89,104-116` | none |
| L41 doc 3450-3452 | no unlocked tail: server modes refuse on `NeedsMigration`; standalone runs the same locked `migration.Migrate` (`cmd/ragflow_server.go:555-569`) | HOLDS | 555 `requireMigration` = standalone or migrate; 560-563 refusal for others; 564 `migration.Migrate`; no other `SeedSystemSettings`/`MigrateLegacy` caller in `cmd/` or `internal/` (non-test) | `cmd/ragflow_server.go:551-569` | none |
| L41 doc 3450 | "corrected in U14, 2026-12-09" | HISTORY | dated attribution | - | none |

## L47

| UNIT | CLAIM | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|---|
| L47 doc 3668-3669 | destination key from `folderObjectKey`: upload key function on the last `/`-segment, free of objects and File rows | HOLDS | used by upload (`file_upload.go:161`) and move (`file_folder.go:805`); last-segment base, `ObjectExists` and `File` `(parent_id, location)` count checks; `moveDestinationKey` no longer exists | `internal/service/file/file_folder.go:805,922-947`; `internal/service/file/file_upload.go:161` | none |

## L57

| UNIT | CLAIM | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|---|
| L57 doc 3902-3903 | `ForkSettingsMode` of `DatasetService` at `fork_routes.go:41`, reads fork mode; `DocumentService`'s is gone | HOLDS | def at 41 returns `forkmode.Enabled()`; no `ForkSettingsMode` anywhere under `internal/service/document` | `internal/service/dataset/fork_routes.go:41-43` | none |
| L57 doc 3903-3904 | its callers: `crud.go` `ListDatasets` `:1134`, `handler/dataset.go:286`, `server/api/fork_models.go:22` | HOLDS | the three are the only non-test call sites; 1134 lies in `ListDatasets` (948-1174) | `internal/service/dataset/crud.go:948,1134`; `internal/handler/dataset.go:286`; `internal/server/api/fork_models.go:22` | none ("unchanged" is HISTORY) |
| L57 doc 3906 | memory refusal `user_delete.go:213-215`, per-dataset chunk-store drop `:245-249`, both engine checks | HOLDS | 213-215 `docEngine.GetType() == "qdrant"` memory refusal; 245-249 qdrant `DropChunkStore` per dataset | `internal/service/user_delete.go:213-215,245-249` | none |
| L57 doc 3907 | `dao.CheckForkProfiles` refuses api, ingestor, admin, syncer, chatter or standalone start (`checkForkMode`, after `dao.InitDB`) | HOLDS | switch lists API, Ingestion, Admin, FileSyncer, Chatter, Standalone; called at `ragflow_server.go:573` after `InitDB` (547) and after the migrate return (570-572) | `cmd/fork_mode.go:26-33`; `cmd/ragflow_server.go:547,570-575` | none |
| L57 doc 3929 | `cmd` pins `TestRunServerWiresForkModeAroundInitDB` (reads `runServer`'s body), `TestInitForkModeFollowsDocEngineOverServiceConf`, `TestCheckForkModeRunsInTheServingProcesses` | HOLDS | all three exist; the first parses `runServer` (`parseRunServer`) and checks initForkMode -> InitDB -> NeedsMigration -> Migrate -> checkForkMode order; `runServer` at `ragflow_server.go:441` | `cmd/fork_mode_wiring_test.go:292-293`; `cmd/fork_mode_test.go:22,55`; `cmd/ragflow_server.go:441` | none |
| L57 doc 3933 | `*OffForkMode*` pins in ... `ingestion/service`, `ingestion/forkrun` (admin dropped) | HOLDS | packages with `func Test*OffForkMode*`: agent/tool, dao, engine, forkprofile, handler, ingestion/forkrun, ingestion/service, service, service/chunk, service/dataset, service/document, service/file, service/nlp; none in `internal/admin` | `/usr/bin/grep -rln "func Test[A-Za-z]*OffForkMode" internal` | none |
| L57 doc 3952 | memory refusal and per-dataset chunk-store drop in `internal/service/user_delete.go` stay engine checks | HOLDS | as row 3906 | `internal/service/user_delete.go:213-215,245-249` | none |
| L57 doc 3973 | ES empty-Fields default at `internal/engine/internal/esoscommon/chunkfuncs.go`, titles `^10`/`^5` | HOLDS | file exists; default field list `title_tks^10`, `title_sm_tks^5` | `internal/engine/internal/esoscommon/chunkfuncs.go:73` | none |
| L57 doc 3974 | raw BM25 fallback `internal/agentic_rag/bm25_service.go` | HOLDS | file exists; leaves Fields nil ("engines apply their default tokenized field set") | `internal/agentic_rag/bm25_service.go:138` | none |
| L57 doc 4003 | `newDocEngine`'s qdrant case (`backends_default.go:73`) builds `forkQdrantRouter` | HOLDS | `case "qdrant":` at 73 returns `newQdrantEngine(...)` (84), which builds `newForkQdrantRouter(qdrant.NewDocEngine, qdrant.NewChunkStore)`; file is `//go:build !desktop`; `newDocEngine` is called from `engine/global.go:46` | `internal/engine/backends_default.go:17,52,73-86`; `internal/engine/fork_qdrant_router.go:61-66` | none |
| L57 doc 4034 | user delete is `service.UserDeletionService`, `internal/service/user_delete.go` | HOLDS | type at 53 | `internal/service/user_delete.go:52-53` | none |
| L57 doc 4046-4048 | `service` pins `TestDeleteUser*` (four) | HOLDS | all four in package `internal/service` | `internal/service/user_delete_router_order_test.go` | none |
| L57 doc 4054 | `TestDeepResearchRefusesGraphSearchFirst` in `service`; `service/datasetartifact` `TestWikiGraphKeywordSearchGate`; `service/wikisearch` next | HOLDS | `internal/service/feature_gate_test.go`; `internal/service/datasetartifact/feature_gate_test.go`; `TestQueryPagesRefusesUnservedWikiSearch` in `internal/service/wikisearch/feature_gate_test.go` | as listed | none |

## Counts

HOLDS 25, FALSE 1, STALE-CITE 0, HISTORY 2, UNVERIFIABLE 0 (skipped per brief: L34 2823-2826, L38-h).

Non-HOLDS rows:
- FALSE (partial, carried wording): L41 doc 3446-3448: "`migrateResourceUserIDs` after `migrateConversationReferences`, `migrateColumnWidths` ... in `RunMigrations`": only `migrateColumnWidths` runs in `RunMigrations` (`internal/dao/migration.go:87`); the other two are direct `MigrateLegacy` steps (`internal/dao/database.go:808,811`). The lock claim still holds for all three.
- HISTORY: L34 doc 2822 "Behaviour change (WP17 U3, F-R3-3; recorded in U14)".
- HISTORY: L41 doc 3450 "corrected in U14, 2026-12-09".
