# U7a seed sweep: direct backlog seed, then real-scheduler append (read-only)

## Answer
Two tests match both conditions, both in `internal/ingestion/knowledge_compile`, both on the real `mysqlScheduler` (sqlite and MySQL), same dataset `orderKB`:
- TestRC649O3FoldKeepsOrderAgainstLowerBacklog (sqlite, untagged)
- TestRC649O4FoldPositionsBelowZeroOnMySQL (`//go:build integration`)

No match in internal/handler, internal/service/dataset, internal/service/document, internal/service, internal/service/... (other), internal/ingestion/service, internal/ingestion/task, internal/dao, internal/admin, or internal/migration: none.

## Table (a AND b)

| test | file:line | seed route | later real-scheduler append route | same dataset? |
|---|---|---|---|---|
| TestRC649O3FoldKeepsOrderAgainstLowerBacklog | internal/ingestion/knowledge_compile/rc649_order_test.go:367 | seedQueue on `&entity.KnowledgeCompileBacklog{}` at rc649_order_test.go:371 (create at :321) | `s.Publish(...)` at rc649_order_test.go:381 on `s := newSQLTestScheduler(t)` (rc649_order_test.go:368; returns `*mysqlScheduler`, scheduler_sql_test.go:15) | yes: `orderKB` in seed (:314) and Publish (:381) |
| TestRC649O4FoldPositionsBelowZeroOnMySQL | internal/ingestion/knowledge_compile/rc649_order_mysql_integration_test.go:49 (tag line 1) | seedQueue on backlog at rc649_order_mysql_integration_test.go:55 | `publish` closure calling `s.Publish` at :59, invoked at :79, :83, :85; `s := newScheduler(db, nil, "worker", time.Minute)` at :51 on MySQL | yes: `orderKB` (:55 seed, :59 publish) |

## Seed-then-Claim/fold only (no later append), one line each
- TestRC649O6AckLeavesTrailingSamePairInBacklog — internal/ingestion/knowledge_compile/rc649_order_test.go:400 (seedOrdered backlog :406; Claim :407; Ack :412)
- TestRC649FoldAbortRollsBackTheClaim — internal/ingestion/knowledge_compile/rc649_order_test.go:468 (seedQueue backlog :472; failing Claim :481)
- TestRC649O9PublishDuringTheClaimWindowOnMySQL — internal/ingestion/knowledge_compile/rc649_order_mysql_integration_test.go:113 (backlog via `appendQueueEntries` directly at :157, then TryClaim goroutine :139; the real Publish at :116 is BEFORE the seed, so it is not a later append)

## Seed then status read only (no Claim, no append), for completeness
- TestCompilationStatusHandler_FullOutput — internal/handler/compilation_status_test.go:165 (seed :178; status read only, no Publish)
- TestGetDatasetCompilationStatus_FullOutput — internal/service/dataset/compilation_status_test.go:126 (seed :146; status read only)
- TestRC649T21FailedStatusKeepsBacklogThenIdleForEmptyKind — internal/service/dataset/compilation_status_test.go:189 (seed :202; status read only)
- TestExpiredRestoreLeaseLetsTheSchedulerClaimAgain — internal/ingestion/knowledge_compile/restore_lease_test.go:182 (seed :184; findClaimableID :195, :208 only, no Claim, no Publish)

## Excluded (checked)
- TestRC649O7LeftoverLongerThanABatch (rc649_order_test.go:422): seeds inflight only (:426).
- TestRC649O12RestoreLeaseFoldsToHead (rc649_order_test.go:441): no direct backlog seed; uses real Publish/Claim (FIFO via publish only).
- TestRC649O10LeftoverDatasetNotStarvedOnMySQL (rc649_order_mysql_integration_test.go:177): no direct seed, only Publish.
- Inflight-only seeds: restore_lease_test.go:80 (TestRestoreLeaseOccupiesTheDatasetAndReleasesIt), not backlog.
- internal/dao tests: backlog table is touched by migration tests (knowledge_compile_queue_migration_test.go, migration_integration_test.go, knowledge_compile_status_test.go), but none of the dao `_test.go` files reference Publish, newScheduler, SetScheduler or Provision (checked by grep), so no real-scheduler append. Not a match.
- internal/migration/runner_test.go:46 only lists the backlog table for cleanup/checks.
- internal/service/document rc649_notify_test.go:51-80 and rc649_delete_fence_integration_test.go:61,140: AutoMigrate and Count/read only; no direct backlog insert found.

## Method and completeness
- Direct backlog writers located by git grep over `*_test.go` for `KnowledgeCompileBacklog`, `knowledge_compile_docs_backlog`, `seedQueue`, `seedOrdered`, `appendQueueEntries`, `backlogTable`/`TableName()` on the backlog entity. The only helper that writes backlog is `seedQueue` (rc649_order_test.go:310) and its wrapper `seedOrdered` (:346); both are unexported and package-local, so no other package can use them. The only other direct writers are the four listed seed sites plus the `appendQueueEntries` call at rc649_order_mysql_integration_test.go:157.
- Real-scheduler routes searched: `Publish(`, `newScheduler(`, `SetScheduler(`, `InitializePublisher`, `knowledge_compile.Provision`, and `PublishCompleted/Deleted/Enabled/Disabled`. Tests that use only Fake are not counted. Callers of `appendQueueEntries` (codegraph, 3 callers: scheduler.go:340 in publishEntry, scheduler.go:478 in claimRow, and the O9 test) show the backlog append is reached only via Publish, and Claim's fold path.
- Not verified: a test that reaches the backlog through a `Publish` issued by service code (e.g. document delete) after a direct seed in the same test. The seed-site enumeration above shows no such test (no direct backlog seed in any service or document test), so the result is complete for the direct-seed set. Callback or method-value routes to Publish were not checked with Serena; CodeGraph callers of `publishEntry` were used instead (INFERRED completeness for indirect callbacks).
- Scope of the grep: all `_test.go` in the repo, which includes the requested packages and any build tag (integration tests included).
