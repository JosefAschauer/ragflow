# U2 layer 2 report (implementer, 2026-12-08; condensed by the lead from the agent's reply)

**Result:** all 7 layer-2 paths are resolved and staged, and so is the layer-1 `config_getallconfigs_test.go` (ruling
(c)). `git rerere` recorded them. Nothing is stopped.
- The lead re-ran the layer check: no layer-1/2 path is unmerged, there are no markers in the touched files, and
  `git diff --cached --check` is clean.
- 93 paths stay unmerged.

## Resolutions
| File | Resolution |
|---|---|
| `dao/connector.go` | imports `forkmode` + `permission` + `slices` |
| `dao/file.go` | `newAFileFromDataset`: the tag's owner match picks the rows. L49 dedupe runs over those same-owner rows only (oldest kept, the rest to `MergeDuplicateFolders`, `LogDedupResult`). A legacy row is re-owned and returned. No match: create. (C11) |
| `dao/mysql_session.go`, `_test.go` | `git rm` (lab deletion kept); no references remain |
| `engine/global.go` | take-tag (`newDocEngine`). The lab `case "qdrant"` is re-seated in `backends_default.go` `newDocEngine` (`!desktop`) with the same client, timeout and `TextWriteFence`. Not in `backends_desktop.go`. |
| `engine/serenedb/metadata.go` | the tag's replace semantics with the lab's checked `metaFieldsJSON` encoding |
| `dao/database.go` | 1: fork tables + `CodexThreadMap`. 2: the tag's EE appends, with the D1 seam inlined as `&entity.FileCommit{}, &entity.FileCommitItem{}` (stub untouched; a U14 L-line). 3: the tag's split; `migrateModelTypeLayout` first in `MigrateLegacy` (non-sqlite), before `RunMigrations`. 4-6: take-tag; `migrateSchema` and `autoMigrateRuntimeModels` deleted. |

**Fork-table stop condition: not triggered.** The five fork entities are in `autoMigrateModels`
(`database.go:623-627`), which the baseline iterates on both branches.

**G1-a hook:**
- `internal/dao/fork_steps.go` holds `MigrateForkSteps` (settings generation → vision generation → settings backfill)
  and `ForkStepsReady`.
- `internal/migration/fork_steps.go` holds `migrateForkSteps` (+ `forkrun.MigrateLegacyEnrichmentVerdicts`) and
  `forkStepsReady` (+ `RequireEnrichmentVerdictsMigrated`).
- `runner.go`: `Migrate` runs `migrate` and then the hook, under the lock. `NeedsMigration` returns `!forkStepsReady`
  after the tag's version checks.

**G1-b lock:** `internal/migration/lock.go` is rewritten. `run func(ctx, *gorm.DB)`.
- MySQL: a blocking `GET_LOCK` (the tag's MD5 name, 30 min), the `IS_USED_LOCK = CONNECTION_ID()` watcher (2 s) that
  cancels with `errMigrateLockLost`, release on `WithoutCancel`, and the connection discarded on a failed release.
- The tag's pool raise replaces `errMigratePoolTooSmall`. The tag's sqlite and postgres branches are kept.
- The lab lock code and its constants are deleted from `dao/migration.go`.

## Unruled decisions: lead-accepted 2026-12-08
1. The sqlite branch and the postgres try-lock stay as the tag has them (res_G1 G1-b).
2. `migrateModelTypeLayout` does not run on sqlite (HEAD never did).
3. The FileCommit models are listed inline. `dao/file_commit.go` returns in U3 (C46).
4. The lock name is the tag's, as §1 G1-b rules. Old and new binaries do not exclude each other: the U13 deploy stops
   the app first (§6.3).
5. `internal/migration` now links `forkrun` (desktop build too). U3 compiles every tag.
6. The hook and the readiness check run on SQLite. U3: does `TestMigrateFreshSQLite` pass? Is glebarez `Nullable()`
   reported (ok=true)?

## Binding on layer 6 / U3
- **`ServerTypeMigrate` calls `migration.Migrate` unconditionally** (§1 G1-a: the hook runs on every `--migrate`).
  Today `runServer` gates it on `NeedsMigration`, and `requireVisionGeneration` only checks the column exists.
- `cmd/enrichment_verdicts.go`'s `migrateEnrichmentVerdicts` and the `InitDB(ctx, migrate)` calls in `cmd`
  (`:985`, `:1077`) are now duplicates or stale. Remove them in layer 6.
- Enrichment readiness inside `NeedsMigration` now refuses to start every server type, where HEAD refused only the
  ingestor. This is the ruling as written; record it in L58 (U14).
- **Dedupe owner race (new, U3):** `mergeDuplicateFoldersTx` re-checks parent, name and tenant under the lock, but
  not the owner. Add the owner re-check in U3, with a pin.
- Backfill-marker gap: on a versioned DB with no fork tables, the hook does not AutoMigrate, so `NeedsMigration` would
  stay true. That is unreachable after a baseline. Record it in L38 (U14).
- `migration/README.md`: document the lab hook (U14).

## Tests to re-target in U3
- `dao/migrate_lock_mysql_integration_test.go`: the 3 tests.
- `dao/fork_settings_test.go`: `TestMigrateLockRunsWithoutALockOffMySQL`.
- `dao/model_type_layout_mysql_integration_test.go`: `:163-280`, 3 tests.
- `dao/vision_generation_mysql_integration_test.go`: `:120`.
- `dao/migrate_lock_name_test.go`: delete it, or re-pin the tag's name.
- `dao/fork_init_db_migrate_lock_mysql_integration_test.go`: this is P-M6c, re-targeted per §2.
- `forkrun/vision_replay_manual_test.go`: C6.
- `cmd/enrichment_verdicts_test.go`.
- `dao/file_object_test.go:550`: 5-argument `newAFileFromDataset`.
- New pins: a second `--migrate` applies a lab step; the next step stops after the lock is lost.
