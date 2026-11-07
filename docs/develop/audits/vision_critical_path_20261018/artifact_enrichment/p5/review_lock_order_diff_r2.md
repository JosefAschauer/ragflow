# Lock-order fix round, diff review r2 (round 2 of 2, the cap)

Reviewer: codex gpt-6.1-sol (profile: default), findings verified in-model against the code.
Scope: `git diff d2c0206d3 719a443fd` (branch fix/lock-order-r2-4): astra #1 (W4 row-transaction retry on
MySQL 1213/1205) and sol #1 (L18 wording). Raw Codex output:
/tmp/claude-1000/-home-jo-rf-ragflow-go/a65a56b5-e316-4d81-b4ca-23edb48eaddb/scratchpad/codex_lockorder_diff_r2.out.
Nothing was run against a database; the MySQL pins remain unrun.

## Impact checked

- `retryLockConflicts`, `isLockConflict` (new): CodeGraph `impact`/`callers`/`callees` (Codex). The only caller is
  `Service.deleteUserData` (user_delete.go:103); `isLockConflict` is reached only from `retryLockConflicts`.
- `Service.deleteUserData` (changed): caller `Service.DeleteUser` (admin user-delete handler path); callees
  `loadUserDeletionData`, `refuseBlockedTasks`, `guardForkDocuments`, `deleteExternalData` (all outside the retry
  closure, run once), `deleteDatabaseRows` (inside it).
- `deleteDatabaseRows` (body unchanged, now re-entered): read for writes to shared state. It writes only to `result`
  (recreated per attempt, :104) and to transaction-local variables; `data` is only read (all `data.*` assignments are
  in `loadUserDeletionData`, :189-:270). Its writers through `tx`: `lockDeletedTasks` (:692), counters (:1029-:1037),
  `rangeLedgerDocuments` FOR SHARE (:1060), `dao.DeleteDatasetRows`, `dao.MarkVisualGraphDue` (visual_graph_ledger.go:164).
- Error-chain reachability for the retry classifier: `MarkVisualGraphDue` wraps with `%w` (visual_graph_ledger.go:171,174),
  `upsertMarkers` returns the GORM error raw, `removeIDs`/`rangeLedgerDocuments`/`lockDeletedTasks` wrap with `%w`.
  `dao.DB` uses `TranslateError: true` (dao/database.go:141), but gorm.io/driver/mysql v1.5.2 `Translate` maps only
  1062/1452, so a 1213/1205 `*mysql.MySQLError` reaches `errors.As` intact.

## Findings

| # | UNIT | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|---|
| 1 | Retry correctness (Q1) | PASS | Only the row transaction is in the closure; pre-check, fork guard and external deletes run once. `result` is rebuilt per attempt; `deleteDatabaseRows` holds no cross-attempt accumulator and never mutates `data`; counters and markers go through `tx` and roll back with it (GORM `Transaction` rolls back on a callback error, which also covers 1205's statement-only rollback). `errors.As` on `*mysql.MySQLError`, 1213/1205 only; 3 attempts; pause `i*50ms + rand.N(50ms)`; ctx checked during the pause; the helper returns the last error unchanged (outer `%w` wrapper as before). No double-apply found. | internal/admin/user_delete.go:100-113, :154-176, :739-:1153 | none |
| 2 | R2-4 refusal on retry (Q2) | PASS | Every attempt re-plucks the task ids (:834), re-locks them FOR UPDATE and re-applies the RUNNING/STOPPING refusal (:692-:729), and re-reads the range ledger FOR SHARE before refusing (:1060-:1066). Nothing is cached across attempts. | internal/admin/user_delete.go:834, :949, :1060 | none |
| 3 | Integration pin (c) proof strength (Q3) | GAP, Low, regression-free (new pin) | `transactions > 2` counts one FOR UPDATE on `ingestion_task` per attempt (2 tasks per user, one batch), so it does prove a lock-conflict retry happened (no other error is retried). It does not prove the cause was the task gap deadlock (1213) rather than another conflict, and the barrier releases silently after 30 s, so the post-hoc `<-both` check passes even when the two ledger reads did not overlap. In practice a non-overlap yields no retry and the `transactions` assertion fails, so the pin cannot pass falsely by the timeout alone. Determinism also assumes the server's default REPEATABLE READ (under READ COMMITTED no gap locks are taken, no deadlock occurs, and the pin fails); the DSN does not set the isolation level. | internal/admin/user_delete_mysql_integration_test.go:265-268, :296-:307 | Pin only: fail on the barrier timeout, optionally record the 1213 (e.g. a query/create callback capturing the error number) and set or assert `transaction_isolation=REPEATABLE-READ` in the DSN |
| 4 | Docs vs code (Q4) | PASS | Both rebase-prompt passages and the design deviation note state the surviving-dataset condition (matches `unpurgedCandidate`, :590-:594) and the retry exactly (transaction only, 1213/1205, three attempts, jittered pause, pre-check and external deletes once). | docs/develop/go_lab_rebase_prompt.md:850-:857, :2676-:2685; lock_order_r2_4_design.md:378-:393 | none |
| 5 | Code-comment drift | GAP, Low, pre-existing to this round (introduced when d2c0206d3 added the dataset condition) | The doc comment of `refuseBlockedTasks` and the task-phase comment still describe the refusal as "not COMPLETED on a document outside the delete" without "in a dataset that survives the delete". The code applies the condition via `unpurgedCandidate`. | internal/admin/user_delete.go:652-656, :1054-:1059 (blame f43283deb) | Comments only |

## Verified clean

- No production defect in the retry path. `math/rand/v2` `rand.N` with `time.Duration` is valid on the module's Go 1.27.
- A cancelled ctx during the pause returns the last lock-conflict error, not `ctx.Err()`: consistent with "final error
  unchanged".
- Under the barrier, the only inserts into `task` between the FOR SHARE read and commit are the due markers; every other
  write in the window is a delete (gap locks are mutually compatible), so the deadlock site the pin targets is the marker
  insert, as the test comment states.

## Tests touched

- `TestDeleteUserRetriesTheTransactionOnALockConflict` (unit, new): cells 1213 once, 1205 once, 1213 always (3 attempts,
  error unchanged, user kept), 1062 (no retry); asserts external deletes ran once. Not re-run by this reviewer; the
  invoker reports the suites green and six retry mutants killed.
- `TestConcurrentUserDeletesRetryAGapDeadlockOnMySQL` (integration, new) and the refactored
  `TestRunCreationRacingUserDeleteDoesNotDeadlockOnMySQL`: compile per the invoker; NOT run (no permitted DB).

## Remaining risk

- MySQL behaviour of the retry and of pin (c) is unobserved: pre-existing validation gap of this branch (the r1 MySQL pin
  is unrun too).
- Pin (c) proves a retry, not the specific 1213 gap deadlock, and depends on REPEATABLE READ: new gap in a new pin, not a
  product regression.
- A 1205 retry can hold the admin request (and the fork run leases, which are renewed) for up to three
  `innodb_lock_wait_timeout` periods: new latency bound introduced by this round, bounded, Low.
- If a retried attempt refuses under the lock (state changed), the external deletes already ran: pre-existing (the same
  holds for a first-attempt refusal since r1), documented by the pre-check/under-lock split.
- Comment drift (#5): pre-existing to this round.

## Verdict

SHIP WITH RECORDED GAPS (gaps #3 and #5 recorded; neither blocks).
