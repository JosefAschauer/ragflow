**Outcome:** **SHIP.** All Round-1 code findings (1–6) are resolved and finding 7 is partly resolved (the options check is in place; the remaining optional items stay notes). None of the six new mechanisms can pass for the wrong reason, no high- or medium-severity surviving mutant remains on the guarded lines, and no normal or mutant-failure path hangs or leaks state into its package; only minor Low-severity edge cases (early-setup failure cleanup in P-M6c/P-M2b and narrow residual notes in M6 purge, P-M6c, and P-M5) remain.

*All runtime, mutant, and cleanup-race claims below are **INFERRED** from source inspection (no commands executed).*

---

## Round-1 Finding Resolution

| R1 # | Unit | Status | Resolution summary |
|---|---|---|---|
| **1** | M6 purge ([fork_delete_dataset_purge_test.go](file:///home/jo/rf/ragflow_go-wp17/internal/service/dataset/fork_delete_dataset_purge_test.go)) | **resolved** | Added `failing purge keeps the rows` (`errors.Is`, both rows kept) and `deletePurgeCall` assertions on `tenantID`, `kbID`, `docID`, `ctx.Err() == nil`, and `docRows == 1`. |
| **2** | P-M2b ([dao](file:///home/jo/rf/ragflow_go-wp17/internal/dao/fork_add_file_lock_mysql_integration_test.go), [service/document](file:///home/jo/rf/ragflow_go-wp17/internal/service/document/fork_add_file_lock_mysql_integration_test.go)) | **resolved** | Added `AND l.LOCK_MODE LIKE 'X%'`, single-`gorm.TxCommitter` callback recorder (`["lock file", "create file", "create file2document"]`), `.Error` checks on every `Count`, and hoisted `svc := testDocumentService(t)`. |
| **3** | P-M2b merge break note ([u0_report.md](file:///tmp/claude-1000/s/879824850687/scratchpad/u0_report.md#L201-L208)) | **resolved** | Documented both `addFileFromKB` `ownerUserID` signature breaks and `-tags integration` build requirement in `u0_report.md` §7. |
| **4** | P-M6c ([fork_init_db_migrate_lock_mysql_integration_test.go](file:///home/jo/rf/ragflow_go-wp17/internal/dao/fork_init_db_migrate_lock_mysql_integration_test.go)) | **resolved** | Tightened `PROCESSLIST` arm to `STATE = 'User lock'`, added pre-created `knowledgebase` + `LOCK TABLES ... WRITE` + `metadata_locks` `PENDING` wait + `IS_USED_LOCK` non-NULL check, and added LIFO cleanup waiting on `<-done` (2m bound) before restoring `dao.DB`, config, and cwd. |
| **5** | P-L6b ([fork_batch_metadata_lease_test.go](file:///home/jo/rf/ragflow_go-wp17/internal/service/document/fork_batch_metadata_lease_test.go)) | **resolved** | Added `lock unavailable` (`locks.unavailable = true`) across all 3 ops, added `last key delete` (`applied: {}`), and asserts `err == nil && code == common.CodeSuccess` on `lease held` controls. |
| **6** | P-M1 ([fork_graph_delete_permission_test.go](file:///home/jo/rf/ragflow_go-wp17/internal/handler/fork_graph_delete_permission_test.go)) | **resolved** | Added same-tenant `"normal"` member (`member-1`) against `permission="me"` dataset, killing tenant-membership-only replacements. |
| **7** | P-M5 ([fork_update_dataset_lock_test.go](file:///home/jo/rf/ragflow_go-wp17/internal/service/dataset/fork_update_dataset_lock_test.go)) | **partly** | Records `locking.Options` and `locking.Table.Name` (kills `NOWAIT` / `SKIP LOCKED` / `OF <table>`). Optional Round-1 notes (checking all updates rather than breaking on the first, upstream cross-table rename order) unchanged. |
| **8–9** | Docs (`go_lab_rebase_prompt.md`) | *out of scope* | Excluded for Round 2. |

---

## Assessment of New Mechanisms (Q1–Q3)

- **P-M6c** ([fork_init_db_migrate_lock_mysql_integration_test.go](file:///home/jo/rf/ragflow_go-wp17/internal/dao/fork_init_db_migrate_lock_mysql_integration_test.go#L40-L229)):
  - **(1) False green:** None (**INFERRED**). Step 1 pairs `metadata_locks` (`OBJECT_NAME = ?`, `LOCK_STATUS = 'PENDING'`) with `PROCESSLIST` (`STATE = 'User lock'`) plus `SHOW TABLES == ["knowledgebase"]`; Step 2 synchronously calls `release()` before polling `performance_schema.metadata_locks` for a `PENDING` table lock on `knowledgebase`, then verifies `IS_USED_LOCK(name)` is non-NULL; Step 3 unlocks and verifies `initErr == nil` and `HasTable("document")`. Nothing outside `migrateSchema` touches `knowledgebase` in `InitDB` ([database.go:406-440](file:///home/jo/rf/ragflow_go-wp17/internal/dao/database.go#L406-L440)), and `RunMigrations` hits `ALTER TABLE knowledgebase ADD COLUMN name_ci` ([migration.go:584](file:///home/jo/rf/ragflow_go-wp17/internal/dao/migration.go#L584)), which deterministically blocks on `LOCK TABLES knowledgebase WRITE`.
  - **(2) Surviving mutants:** Dropping `withMigrateLock`, releasing before `migrateSchema`, migrating before `withMigrateLock`, `GET_LOCK(..., 0)`, and skipping `migrateSchema` all fail (**INFERRED**). Passing `DB` instead of lock-watched `conn` at [database.go:380](file:///home/jo/rf/ragflow_go-wp17/internal/dao/database.go#L380) and shortening `migrateLockTimeout` to e.g. `1s` still survive (covered by `migrate_lock_mysql_integration_test.go`; note also `migrateSchema` currently overrides `conn`'s context with `db.WithContext(ctx)` on HEAD anyway).
  - **(3) Hang / leak:** Clean on pass and all mutant failures: LIFO cleanup releases both locks, cancels `ctx`, awaits `<-done`, closes `holder`/`tableHolder`, then closes/restores `dao.DB`, temp dir, `server` config, cwd, and `db`. One narrow abnormal-setup leak: if `LOCK TABLES` fails at line 108 before cleanup registration at line 130, `holder` leaks `GET_LOCK(name)` (see Finding 1).
- **P-M2b** ([dao/fork_add_file_lock_mysql_integration_test.go](file:///home/jo/rf/ragflow_go-wp17/internal/dao/fork_add_file_lock_mysql_integration_test.go#L19-L183), [service/document/fork_add_file_lock_mysql_integration_test.go](file:///home/jo/rf/ragflow_go-wp17/internal/service/document/fork_add_file_lock_mysql_integration_test.go#L20-L187)):
  - **(1) False green:** None (**INFERRED**). `holder`'s `FOR UPDATE` runs before callback registration so it is excluded from `events`; `events` retains live references to `events[0].pool` (`*sql.Tx`), preventing GC address reuse across separate transactions; `w.REQUESTING_ENGINE_LOCK_ID` with `l.LOCK_MODE LIKE 'X%'` checks the waiter's exclusive mode on `file`'s `PRIMARY` record.
  - **(2) Surviving mutants:** None of the guarded lines ([dao/file.go:656-664](file:///home/jo/rf/ragflow_go-wp17/internal/dao/file.go#L656-L664), [document_upload.go:345-353](file:///home/jo/rf/ragflow_go-wp17/internal/service/document/document_upload.go#L345-L353), [dao/file_object.go:252](file:///home/jo/rf/ragflow_go-wp17/internal/dao/file_object.go#L252)): autocommit lock, separate-tx lock, reordered statements, `FOR SHARE`, `NOWAIT`/`SKIP LOCKED`, wrong row, and un-transactional creates all fail (**INFERRED**).
  - **(3) Hang / leak:** Clean on pass and all mutant failures (all assert after `<-done`). On an abnormal early `t.Fatal` before `<-done`, cleanup races the still-running goroutine (see Finding 2).
- **M6 purge** ([fork_delete_dataset_purge_test.go](file:///home/jo/rf/ragflow_go-wp17/internal/service/dataset/fork_delete_dataset_purge_test.go#L16-L127)):
  - **(1) False green:** None (**INFERRED**). `deletePurgeCall` equality enforces exact `tenantID`, `kbID`, `docID`, `ctxErr == nil`, `docRows == 1`; failing-purger subtest enforces `errors.Is(err, injected)` and both `document` and `knowledgebase` rows preserved; non-fork control enforces 0 purges and rows removed.
  - **(2) Surviving mutants:** Error-swallowing, wrong `tenantID`/`kbID`, deleting rows before purge, and releasing the guard *before* `Purge()` all fail (**INFERRED**). Moving `defer forkGuard.Release()` ([crud.go:563](file:///home/jo/rf/ragflow_go-wp17/internal/service/dataset/crud.go#L563)) to an explicit `forkGuard.Release()` *immediately after* `forkGuard.Purge()` (before DB row deletion) still survives (see Finding 3).
  - **(3) Hang / leak:** Clean; all globals (`dao.DB`, storage, `forkrun.RunLocks`, `forkrun.Purgers`, VG keys) are restored in `t.Cleanup`.
- **P-L6b** ([fork_batch_metadata_lease_test.go](file:///home/jo/rf/ragflow_go-wp17/internal/service/document/fork_batch_metadata_lease_test.go#L19-L68)):
  - **(1) False green:** None (**INFERRED**). Each subtest copies `test.stored`, `len(got) == 0 && len(want) == 0` only relaxes nil-vs-empty when `want` is empty (`last key delete` + `lease held`), and `lease held` asserts `err == nil && code == common.CodeSuccess`.
  - **(2) Surviving mutants:** Nil-lease acceptance (`active.lease == nil`) and unleased clear on `len(after) == 0` are both killed (**INFERRED**). Only pre-existing `memoryLease` `Renew`/`Owned` coupling remains (covered in `engine/kvrocks/lock_test.go`).
  - **(3) Hang / leak:** Clean (per-test SQLite, `pushServiceDB` restores `dao.DB`).
- **P-M1** ([fork_graph_delete_permission_test.go](file:///home/jo/rf/ragflow_go-wp17/internal/handler/fork_graph_delete_permission_test.go#L51-L83)):
  - **(1) False green:** None (**INFERRED**). `communityPolicy` evaluates `CheckResource` from `UserIDFromContext` and DB membership ([policy.go:468-487,572-596](file:///home/jo/rf/ragflow_go-wp17/internal/permission/policy.go#L468-L487)), so `member-1` passes a tenant-membership check on `owner-1`'s tenant and is specifically refused by `permission="me"`.
  - **(2) Surviving mutants:** None that weaken authorization (**INFERRED**).
  - **(3) Hang / leak:** Clean (`setupArtifactGraphDB` closes SQLite pool and restores `dao.DB`).
- **P-M5** ([fork_update_dataset_lock_test.go](file:///home/jo/rf/ragflow_go-wp17/internal/service/dataset/fork_update_dataset_lock_test.go#L32-L104)):
  - **(1) False green:** None (**INFERRED**). Any non-empty `locking.Options` or `locking.Table.Name` (or non-`clause.Locking` expression) fails the exact `"UPDATE"` comparison.
  - **(2) Surviving mutants:** `NOWAIT`, `SKIP LOCKED`, `OF <table>`, and `SHARE` are killed (**INFERRED**). Unchanged Round-1 note items remain low-risk (see Finding 4).
  - **(3) Hang / leak:** Clean (callbacks removed and `dao.DB` restored in `t.Cleanup`).

---

## Findings

### 1. P-M6c: `holder` named lock leaks if `LOCK TABLES` fails before cleanup registration
- **UNIT:** `internal/dao/fork_init_db_migrate_lock_mysql_integration_test.go` (P-M6c)
- **VERDICT:** valid finding
- **SEVERITY:** Low
- **REASON:** `holder` acquires `GET_LOCK(name, 0)` at line 105, then `tableHolder` runs `LOCK TABLES knowledgebase WRITE` at line 108, and `t.Cleanup` is not registered until line 130. If line 108 fails (`t.Fatalf`), neither `release()` nor `holder.Close()` runs (**INFERRED**). Go's `(*sql.DB).Close()` (in `mysqltest.Open`'s cleanup) does not force-close checked-out `*sql.Conn` handles, so `holder`'s MySQL session keeps `GET_LOCK(name)` until the test binary exits, hanging any later test in the same `-p 1` run on the shared `FORKQUERY_TEST_MYSQL_DB` database.
- **EVIDENCE:** [fork_init_db_migrate_lock_mysql_integration_test.go:95-110,130-141](file:///home/jo/rf/ragflow_go-wp17/internal/dao/fork_init_db_migrate_lock_mysql_integration_test.go#L95-L110); [mysqltest.go:79-83](file:///home/jo/rf/ragflow_go-wp17/internal/dao/mysqltest/mysqltest.go#L79-L83).
- **SCOPE:** Optional: register `t.Cleanup` to release/close `holder` right after `GET_LOCK` (or register cleanup before `LOCK TABLES`), before `go InitDB` is launched.

### 2. P-M2b: early `t.Fatal` before `<-done` races the child goroutine during cleanup
- **UNIT:** `internal/dao/fork_add_file_lock_mysql_integration_test.go` and `internal/service/document/fork_add_file_lock_mysql_integration_test.go` (P-M2b)
- **VERDICT:** valid finding
- **SEVERITY:** Low
- **REASON:** Both tests run `addFileFromKB(context.Background(), ...)` in a goroutine without a `t.Cleanup` that rolls back `holder` and waits on `<-done`. If an unexpected SQL error trips `t.Fatal` in `await*FolderWait` (lines 36 / 37), `Count(&filesWhileHeld)` (lines 158 / 162), or `holder.Commit()` (lines 161 / 165), LIFO cleanup removes GORM callbacks (`db.Callback()...Remove`), rolls back `holder` (unblocking the goroutine), restores `dao.DB` (service test), and closes `db` concurrently with the live goroutine (**INFERRED**). Does not trigger on pass or on any mutant failure (which all occur after `<-done`).
- **EVIDENCE:** [dao/fork_add_file_lock_mysql_integration_test.go:36,86-89,140,148-167](file:///home/jo/rf/ragflow_go-wp17/internal/dao/fork_add_file_lock_mysql_integration_test.go#L140-L167); [service/document/fork_add_file_lock_mysql_integration_test.go:37,87-90,135,143,152-171](file:///home/jo/rf/ragflow_go-wp17/internal/service/document/fork_add_file_lock_mysql_integration_test.go#L135-L171).
- **SCOPE:** Optional: pass a cancellable `ctx` and register a `t.Cleanup` (after `record*Tx`) that rolls back `holder`, cancels `ctx`, and waits on `<-done`.

### 3. M6 purge: releasing `forkGuard` immediately after `Purge()` (before DB row delete) survives
- **UNIT:** `internal/service/dataset/fork_delete_dataset_purge_test.go` (M6 purge)
- **VERDICT:** note
- **SEVERITY:** Low
- **REASON:** `recordingDeletePurger` verifies `ctx.Err() == nil` during `PurgeDocument` (killing `Release()` *before* `Purge()`), but `freeRunLock.Release` is stateless. Replacing `defer forkGuard.Release()` ([crud.go:563](file:///home/jo/rf/ragflow_go-wp17/internal/service/dataset/crud.go#L563)) with an explicit `forkGuard.Release()` right after `forkGuard.Purge()` (before the row-delete transaction) leaves all three subtests green (**INFERRED**).
- **EVIDENCE:** [fork_delete_dataset_purge_test.go:31-36,60,92-116](file:///home/jo/rf/ragflow_go-wp17/internal/service/dataset/fork_delete_dataset_purge_test.go#L31-L36); [crud.go:556-566](file:///home/jo/rf/ragflow_go-wp17/internal/service/dataset/crud.go#L556-L566).
- **SCOPE:** None required for U0 (optional: record `docRows` inside a custom `Lock.Release` if pinning lease lifetime through row deletion).

### 4. P-M5 / P-M6c: unchanged low-risk residual mutant notes
- **UNIT:** `internal/service/dataset/fork_update_dataset_lock_test.go` (P-M5) and `internal/dao/fork_init_db_migrate_lock_mysql_integration_test.go` (P-M6c)
- **VERDICT:** note
- **SEVERITY:** Low
- **REASON:** (a) `requireLockBeforeKnowledgebaseUpdate` ([fork_update_dataset_lock_test.go:81-87](file:///home/jo/rf/ragflow_go-wp17/internal/service/dataset/fork_update_dataset_lock_test.go#L81-L87)) inspects only the first `knowledgebase` update event and `UpdateDataset` tests a description-only patch (not `renameDatasetFolder`). (b) Passing `DB` instead of lock-watched `conn` to `migrateSchema` ([database.go:380](file:///home/jo/rf/ragflow_go-wp17/internal/dao/database.go#L380)) or shortening `migrateLockTimeout` to e.g. `1s` still survives P-M6c (**INFERRED**; `withMigrateLock`'s loss watcher is pinned in `migrate_lock_mysql_integration_test.go`).
- **EVIDENCE:** [fork_update_dataset_lock_test.go:81-104](file:///home/jo/rf/ragflow_go-wp17/internal/service/dataset/fork_update_dataset_lock_test.go#L81-L104); [fork_init_db_migrate_lock_mysql_integration_test.go:154-215](file:///home/jo/rf/ragflow_go-wp17/internal/dao/fork_init_db_migrate_lock_mysql_integration_test.go#L154-L215); [database.go:379-381](file:///home/jo/rf/ragflow_go-wp17/internal/dao/database.go#L379-L381).
- **SCOPE:** None required for U0.

---

**SHIP**

