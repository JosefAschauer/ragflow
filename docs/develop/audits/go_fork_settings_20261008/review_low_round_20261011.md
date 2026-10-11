# Review: low-finding round (2026-10-11)

Reviewer: codex gpt-6.1-sol (profile: default), findings verified in-model against the tree.

Scope: uncommitted diff of `internal/dao/{connector.go,connector_lockorder_test.go,migrate_lock_mysql_integration_test.go,migrate_lock_name_test.go,migration.go}` and `low_round_20261011.md`. Other modified files (Gate F-g) are out of scope.

## Findings

None. No verifiable defect in scope.

## Verified clean

- 1060 classifier (`migration.go:285,304,317,324,374,581,1032`): every call site tests `db.Exec(...).Error` directly. Production opens `newMigrationAwareDialector` with `TranslateError: true` (`database.go:165-171`). The wrapper embeds `*mysql.Dialector` and inherits `Translate`. In gorm.io/driver/mysql v1.5.2, `error_translator.go` maps only 1062 and 1452 and returns any other `*mysql.MySQLError` as is. `mysqldriver` (`migration.go:35`) is github.com/go-sql-driver/mysql v1.7.0, the same module the driver uses, so `errors.As` matches. The old text classifiers were also MySQL-only, so no other dialect regresses. `database.go:412` (`autoMigrateSafely`) still matches by text; the round records this as left open.
- RebuildConnector (`connector.go:344-375`): before the document lock, the transaction writes only to `sync_logs`, `task`, `file2document` and `file`. None of these is ranked in L18. The ranked order is document (`FOR UPDATE`, sorted by id) -> knowledgebase -> `fork_document_config`. `deleteDocRecordWithCounters` (`service/document/document_crud.go:523`) locks a single document row and then the knowledgebase, so it cannot form a wait cycle with the rebuild. The locking read is a current read, so a delete committed while the rebuild waited drops out of `present`, and only the rows the rebuild still holds are decremented. If every document is gone, the rebuild skips the delete and the counter update. Config cleanup still uses the full id list, which is idempotent. Under MySQL, gap locks on missing ids are the same ones the old `DELETE ... IN` took.
- MySQL test hygiene: `t.Cleanup` runs in LIFO order. The DROP runs first, then the server pool closes. `DROP DATABASE IF EXISTS` before `CREATE` is safe because the database names are fixed and test-only (`forksettings_*_it`).

## Tests touched

- Ran `builder-test.sh ./internal/dao/ -run 'TestRebuildConnector|TestDuplicateColumnErrIsMySQL1060' -count=1 -v`: all PASS.
- The mutation results reported in `low_round_20261011.md` were not re-run.
- Not pinned: the case where every document vanished (correct by reading). On the unit tier, SQLite drops `FOR UPDATE`, so the MySQL locking read is not pinned. The round records this under "Left open".

## Verdict

SHIP.
