# U6-DIFF-01 fix review r1

Reviewer: codex gpt-6.2-sol (profile: default)

Scope: uncommitted working tree on prc267/go at 072467749 (`git diff` of
u6_implementation.md, user_delete_vision_test.go, crud_vision_delete_test.go, plus the untracked
internal/ingestion/testutil/commit.go). Test-only. Codex ran `-s read-only`, rc 0, verdict SHIP, no
findings (raw output /tmp/ragflow-go-codex-review-diff01.out). Every Codex claim below was re-checked
against source by the Claude wrapper; wrapper-only additions are marked "(wrapper)".

## Impact checked (written first)

- `dropVisionCollectionsAfterDelete`: `codegraph callers` -> 1 caller, `deleteDataset` (internal/service/dataset/crud.go:756). `git grep` agrees (only :756 and the definition :774).
- `dropDatasetVisionAfterDelete`: `codegraph callers` -> 1 caller, `deleteUserData` (internal/admin/user_delete.go:175). `git grep` agrees.
- `CancelAtCommit` (new): `git grep` -> used only by the two U6-R2-03 pins; no non-test importer of `internal/ingestion/testutil`.
- `onList` (removed): `git grep` -> no remaining use in admin/dataset; the unrelated forkrun test world (vision_lifecycle_generation_test.go:157) keeps its own.
- ConnPool type probes reachable from the wrapped db: internal/dao/tenant_model_instance.go:57 (`interface{Commit;Rollback}`, still true for the wrapped tx), internal/dao/migration.go:1419 (`*sql.Conn`, migration only), `dao.DB.DB()` at internal/admin/service.go:783/807 and dao/database.go:366 (root pool: `GetDBConn` returns the *sql.DB).

## Verification notes (own reading, before Codex output)

- gorm v1.25.7 finisher_api.go:674-678: `commitCancelPool.BeginTx` returns `(gorm.ConnPool, error)` and shadows the embedded `*sql.DB.BeginTx`, so the pool is a `ConnPoolBeginner`, not a `TxBeginner`; Begin stores the `*commitCancelTx`.
- finisher_api.go:623: the root pool has no `Commit` (`*sql.DB` has none), so it is not a `TxCommitter`; Transaction takes the Begin path, not SavePoint.
- finisher_api.go:691-693: Commit dispatches to `commitCancelTx.Commit` (own `Commit`, promoted `Rollback`).
- Dataset: crud.go:665 `dao.DB.Transaction(...)` deletes the knowledgebase row at :727 (`tx.Where("id = ?").Delete(&entity.Knowledgebase{})` -> "DELETE FROM `knowledgebase` WHERE ..."), returns, then :756 drop. User: user_delete.go:161-165 transaction, row delete via `remove("users", &entity.User{}, ...)` at :1312 through `tx.WithContext(ctx)` (:856; same ConnPool), then :172-175 drops. No earlier transaction in either flow deletes those rows; `sync.Once` + first marked commit = the row transaction.
- glebarez/sqlite quotes with backticks (sqlite.go:146-155); the marker's closing backtick excludes `user_tenant` / `knowledgebase_*`.
- gorm callbacks/delete.go:157-167: a delete goes through `ExecContext` unless a RETURNING clause is set (then `QueryContext`, unmarked). Neither row delete sets one; if one ever did, the new `ctx.Err() == nil` assertion fails the pin loudly (fail-closed), so the marker cannot silently stop biting.
- (wrapper) User flow: `remove` (user_delete.go:855) and `remove("users", ...)` (:1312) both sit in `deleteDatabaseRows` (:849), which runs only inside the :165 transaction. The only other `Delete(&entity.User{})` sites are `UserDAO.Delete/HardDelete` (dao/user.go:208/213), not called from `deleteUserData`. The only `Delete(&entity.Knowledgebase{})` in internal/ is crud.go:727. Codex adds: the dataset flow's earlier fenced transaction only upserts purge markers (dao/visual_graph_ledger.go:182), so no earlier commit matches either marker.
- (wrapper) No `.DB()` call in internal/ingestion/forkrun or the row-transaction callees; `tx.DB()` on the wrapped transaction would return `ErrInvalidDB` (gorm.go:376-395), but nothing reaches it.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| R1-01 (wrapper) | Low | docs/develop/audits/prc267_go_plan_20261205/u6_implementation.md:389 | The markers are written as `` `DELETE FROM \`knowledgebase\`` `` inside single-backtick code spans; CommonMark does not process backslash escapes in code spans, so the span closes at `\` and the line renders garbled (record readability only). | Use double-backtick spans: ``` ``DELETE FROM `knowledgebase` `` ``` and ``` ``DELETE FROM `user` `` ```. | VERIFIED |

UNIT: U6-DIFF-01 record. VERDICT: pass with a cosmetic fix. REASON: as above. EVIDENCE: u6_implementation.md:389. SCOPE: that one line.

No Critical/High/Medium finding. No production defect. Codex reported none.

## Narrow questions

1. **Cancel at the commit, before either drop: PASS (VERIFIED).** gorm v1.25.7 finisher_api.go:674-678: `commitCancelPool.BeginTx` returns `(gorm.ConnPool, error)` and shadows the embedded `*sql.DB.BeginTx`, so the pool matches `ConnPoolBeginner`, not `TxBeginner`. The root pool has no `Commit`, so it is not a `TxCommitter` and Transaction (:623) takes Begin, not SavePoint. Commit (:691-693) calls `commitCancelTx.Commit`, which cancels synchronously after `sql.Tx.Commit` succeeds. Dataset: crud.go:665 transaction, :727 row delete, :756 drop. User: user_delete.go:161-166 (`RetryLockConflicts` returns at once on success, lock_conflict.go:52), then :172-175. `CancelAtCommit` swaps both `db.ConnPool` and `db.Statement.ConnPool` on the same `*gorm.DB` that `dao.DB` points at (pushServiceDB / ReplaceDBForTest), and `getInstance`/`Session` copy the pool from there on every call. Markers are sound: glebarez/sqlite quotes with backticks (sqlite.go:146-155); the closing backtick excludes `user_tenant` and the like; deletes go through `ExecContext` unless a RETURNING clause is set (callbacks/delete.go:157-167), and if that ever changed the new `ctx.Err() == nil` assertion fails the pin loudly. No earlier transaction matches (see Impact checked).
2. **Other behaviour: no change in these tests (VERIFIED).** Outside transactions every `ConnPool` method is the embedded `*sql.DB`'s; inside, `QueryContext`/`QueryRowContext`/`PrepareContext`/`Rollback` are the embedded `*sql.Tx`'s; only `ExecContext` is intercepted and it forwards unchanged. Root `db.DB()` works through `GetDBConn`. Neither fixture sets `PrepareStmt` (setup_test.go:20, helpers.go:58). tenant_model_instance.go:57 still sees the wrapped tx as in-transaction and the root as not; migration.go:1419 is the MySQL `*sql.Conn` path. Helper limitations (not reached, record only): `tx.DB()` inside a wrapped transaction returns `ErrInvalidDB`, and installing on a `PrepareStmt` db would silently drop the prepared-statement wrapper.
3. **§9 record: accurate except R1-01 rendering (VERIFIED against saved logs, not re-run).** Line refs :316, :322, :287 match the assertions. Lead's logs under /tmp/claude-1000/s/043873768149/scratchpad/u6diff01/: M36.log:121 `:322 drops []`; M37.log:149 `:287 drops []`; M25.log:121 `:316 ... could not be listed ... context canceled`; M29.log:149 `:287 drops []`; pkgs.log 31 `ok`. Codex counted 30 top-level passes in control.log. Tests were not re-run by this review.

## Verified clean

- commit.go (whole file); both pin rewrites incl. the new `ctx.Err() == nil` guard, which proves the cancel fired and that the marker matched; `onList` removal in both fake worlds (no remaining reader).
- Tree after Codex: only this file is new. `u7_design.md` shows as modified, mtime 03:38:10, after Codex exited (03:37:53) under `-s read-only`: concurrent lead work, not the reviewer.

## Tests touched

internal/service/dataset/crud_vision_delete_test.go (TestDeleteDatasetDropsAfterTheCommitUnderACancelledRequest), internal/admin/user_delete_vision_test.go (TestDeleteUserDropsAfterTheCommitUnderACancelledRequest), new helper internal/ingestion/testutil/commit.go.

## Verdict

SHIP (R1-01 is a cosmetic record fix, optional before commit).
