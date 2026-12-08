# U3 layer 2 report (implementer; saved by the lead, with the lead check)

**Packages:** `dao`, `engine` (+ `qdrant`, `infinity`, `kvrocks`), `migration`. 26 files, +1170/−819 against
`refs/wp17/u3-l1`.

**`internal/dao` needs one overlay until layer 3.** The upstream `package dao_test` file
`ingestion_parser_config_runtime_test.go` imports `internal/service`, which does not compile before layer 3
(`bot_completion.go:323` `forkGuard`; `ingestion_task_service.go:814` `emitLifecycleEvent` arity). The overlay replaces
it with a stub (`package dao_test`), copy at `build-wp17/tmp/excl_ingestion_parser_config_runtime_test.go`. Its tests
run first in layer 3.

## Work list
- **C31: done.** `common.VectorColumnName` at `qdrant/chunkstore.go:159`, `chunkstore_search.go:110,621` and
  `docengine.go:559`. It returns the same `q_%d_vec` string. `TestNoInlineVectorColumnVocabulary` is green.
- **C12, dao half: done.** The mapped branch of `FileDAO.addFileFromKB` is one transaction: `LockParentFolder`, then the
  updates on `tx`. `kbFileRows` is in layer 4b.
- **P-M2b compile: done.** The arity is fixed. `TestDAOAddFileFromKBWaitsForTheFolderLockOnMySQL` passes on MySQL.
- **C35: done.** `modelTypeStringToBit` takes `decision`/`scoring` from the entity constants. D2 pin.
- **C46: done.** `dao/file_commit.go` is restored, byte-identical to HEAD.
  - `server/bootstrap` is now blocked only by `internal/service` (layer 3).
  - The `service/file` test files are layer 4.
- **C42 `DeleteMany`:** `kvrocks.Client.DeleteMany` already exists (`redis.go:989`). The `chunkcache` side is layer 5.
- **C32: done.** The text of `errForkSettingsNotBackfilled` now names `ragflow_server --migrate`.
- **U1:** the `infinity/metadata.go:217-219` comment is reworded.
- **C11 owner re-check: done (narrow).** The unexported `mergeDuplicateFolders`/`mergeDuplicateFoldersTx` take an
  optional `owned` predicate.
  - Only `newAFileFromDataset` passes one. It is re-checked on the locked keep and dup rows.
  - The exported `MergeDuplicateFolders` passes nil: `.knowledgebase` and skills are unchanged.
- **G1-b lock pins:** re-targeted to `internal/migration` (MySQL).
- **P-M6c, migration half: done.** `TestMigrateWaitsForTheMigrateLockOnMySQL`. **The cmd half is layer 6:**
  `runServer --migrate` still gates `Migrate` behind `NeedsMigration` (`cmd/ragflow_server.go:536-549`).
- **G1-a pin:** `TestSecondMigrateAppliesAPendingLabStep`.
- **`TestMigrateFreshSQLite`/glebarez `Nullable()`:** it passes, so glebarez does report `Nullable()`.
- **`migrate_lock_name_test.go`:**
  - the name test is deleted (the name is pinned through `migrateLockNameOf`);
  - `TestDuplicateColumnErrIsMySQL1060` is kept, in `duplicate_column_err_test.go`.
- **`file_object_test.go:550` arity: done.** The fixture gains a knowledgebase row and `source_type`.
- **P17 `TestModelTypeLayoutConcurrentMigratesDecideOnceOnMySQL`: stopped** and deleted from the staged tree. The
  original is in `refs/wp17/u3-l1`. The lead ruling is below.

## Pin renames
| Old (dao) | New |
|---|---|
| `TestConcurrentMigratesRunOneAfterTheOtherOnMySQL` | same name, `internal/migration`. The backfill half is dropped (covered by the sqlite `TestMigrateOnAnEmptyDatabaseRecordsTheBackfill`). The one-connection-pool cell flips to "migrates, limit restored to 1" (the tag's pool raise, G1-b). |
| `TestMigrateStopsWhenItsLockSessionDies` | same name, `internal/migration` |
| `TestMigrateLockRunsWithoutALockOffMySQL` | `TestMigrationLockRunsInOneTransactionOnSQLite` |
| `TestInitDBMigrateWaitsForTheMigrateLockOnMySQL` (P-M6c) | `TestMigrateWaitsForTheMigrateLockOnMySQL` |
| `TestMigrateLockNameFitsAndNeverSharesAPrefix` | deleted |
| P17 | stopped |
| new | `TestMigrationAppliesNoStepAfterItsLockIsLostOnMySQL`, `TestSecondMigrateAppliesAPendingLabStep`, `TestAddFileFromKBMovesAMappedFileUnderTheFolderLock`, `TestDatasetFolderWriterMergesOnlyItsOwnersFolders`, `TestModelTypeStringToBitFollowsTheEntityLayout` |

## Mutants (read-only overlay; all red)
| Id | Mutation | Pin |
|---|---|---|
| M1 | drop `LockParentFolder` in the mapped branch | `TestAddFileFromKBMovesAMappedFileUnderTheFolderLock` (both cells) |
| M2 | update on `db`, not `tx` | same. It went red only through `no such table: file` (a second sqlite connection), **not** through the one-transaction assertion. Recorded as a weak kill. |
| M3, M4 | drop the dup / keep owner re-check | `TestDatasetFolderWriterMergesOnlyItsOwnersFolders` |
| M5, M13, M19 | nil predicate / `return true` / no legacy clause | same |
| M18 | no `.knowledgebase` merge in `InitDatasetDocs` | `TestDatasetFolderWritersMergeDuplicates` |
| M6 | `"scoring": 256` | `TestModelTypeStringToBitFollowsTheEntityLayout` |
| M7, M8 | `Migrate` without `migrateForkSteps` / `NeedsMigration` ignores `forkStepsReady` | `TestSecondMigrateAppliesAPendingLabStep` |
| M9 | sqlite lock without a transaction | `TestMigrationLockRunsInOneTransactionOnSQLite` |
| M10 (MySQL) | `run(ctx)`, not `runCtx` | `TestMigrationAppliesNoStepAfterItsLockIsLostOnMySQL` |
| M11 (MySQL) | the old lock name | `TestMigrateWaitsForTheMigrateLockOnMySQL` |
| M12 (MySQL) | `GET_LOCK(…, 0)` (the tag's try-lock) | `TestConcurrentMigratesRunOneAfterTheOtherOnMySQL` |
| M14 (MySQL) | the watcher never cancels | `TestMigrateStopsWhenItsLockSessionDies` |
| M15 (MySQL) | `MigrateLegacy` without `migrateModelTypeLayout` | P13a, P13b |
| M17 (MySQL) | `MigrateForkSteps` without `migrateVisionGeneration` | `TestMigrateSchemaConvergesNullableVisionGenerationOnMySQL` |

**Open cells:** the postgres lock branch, and readiness through `NeedsMigration` for vision generation and enrichment
verdicts (C5 pins partly left).

## Behaviour changes for U14
- `InitDatasetDocs`: a mapped document whose dataset folder is gone now fails with `ErrParentFolderGone`. This is the
  only writer the mapped-branch guard reaches (`service/file/file_folder.go:181`). The create branch already did this.
- Owner re-check residual: after a skipped merge, `newAFileFromDataset` still returns the `keep` it listed.

## Findings outside scope
- Some dao integration tests always skip in the lab MySQL tier: they need CREATE DATABASE, and the tier sets
  `FORKQUERY_TEST_MYSQL_DB`. Affected: AddColumn, APITokenLimit, DSL-version, ingestion-legacy, column-width and
  datetime `_Integration`, and Vastbase.
- `go_lab_rebase_prompt.md:996-1053,2862,2897` name `migrateSchema`, `withMigrateLock`, `migrateLockName`, the old pin
  names and P17 (U14). `migration/README.md` needs the lab hook (U14).

## Lead check (2026-12-08)
- `git diff` is empty. The staged stat against `u3-l1` is the 26 files listed.
- I read the `addFileFromKB` and `newAFileFromDataset` hunks.
- **Unit:** layers 1+2 with the dao overlay give rc 0, 29 `ok`.
- **MySQL:** the 4 `internal/migration` pins `--- PASS` (`ok ragflow/internal/migration`). The run's rc 1 comes only
  from `deepdoc/native` (known). Cleanup line present.
- **Snapshot:** `refs/wp17/u3-l2` = `e784315c5`.

## Lead rulings
- **P17:** (b), unless a current pin already covers it.
  - P17 guarded that the layout decision is made once. Under `Migrate`, the lock serialises migrators and a versioned DB
    skips the baseline. What can still happen is an interrupted fresh baseline: the DB is unversioned with the layout
    already decided, and the next `--migrate` re-runs `MigrateLegacy`. Re-converting the bit layout there would corrupt
    `model_type`.
  - Port P17 as a sequential MySQL pin: on a DB whose layout is already decided, a re-run of the baseline converts
    nothing. Give it a mutant that drops the "already decided" check.
  - If P13a/P13b or another pin already covers exactly this, cite it instead and drop P17.
- **M2:** accepted as a weak kill and recorded. The one-transaction property also rests on M1 and the code read.
