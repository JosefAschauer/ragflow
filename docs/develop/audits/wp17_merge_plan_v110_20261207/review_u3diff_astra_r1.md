## Impact checked

Unit A of the U3 merged-diff review (`inputs/u3/u3_diff_review_brief.md`): lock and transaction scope only, the 23
production files of `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/review/astra_prod.tsv`, T3 `3e38ece76`
(`refs/wp17/u3-end` = `e18f828b2`) against HEAD `72032afa8` and tag `43ee1ef65`.

Reviewer: codex gpt-6-astra (profile: default), Codex app binary 0.175.0, `-s read-only -C /home/jo/rf/ragflow_go-wp17`,
exit 0. A separate in-model pass (Claude, the reviewer agent) ran alongside; every Codex finding was re-checked at
T3 and is marked VERIFIED or CODEX-ONLY, and items from the in-model pass are labelled as such.

CodeGraph CLI on the main checkout (pre-merge index), then every symbol re-read at T3 (worktree files or `git show
refs/wp17/u3-end:`). Symbols that exist only at T3 (upstream-added) were traced with `rg` at T3; that is named per
row as an index gap, not offered as a substitute.

| Symbol | Tool | Callers / writers / readers found (at T3) |
|---|---|---|
| `IngestionTaskService.MarkCompletedIfGeneration` (DONE gate) | CodeGraph + T3 read | `Ingestor.completeOrSettle` (`ingestion_service.go:1222`) only |
| `ensureTerminalEvent`, `insertEvent`, `insertEventOnDB` (the tag adds the task-row `FOR UPDATE`) | CodeGraph + T3 read | `RecordTerminal` (`ingestion_task_service.go:1583`) ← `Ingestor.recordTerminalPipelineLog` (`ingestion_service.go:1709`); `RecordLifecycle`/`RecordMessage` (`:1571,:1577`) |
| `ensureRunIdentity`; `retryWithFreshRunIdentity` (upstream, `rg`) | CodeGraph / `rg` | `createAndEnqueueWithKBCache` (`ingestion_task_service.go:1101,1113,1135`) |
| `TransitionTaskToRunning`, `FinalizeStoppingTask`, `MarkCompleted` | CodeGraph + `rg` | `handleAndExecute` (`ingestion_service.go:678`, after the lease), `finalizeStoppingTask` (`:1798`, under the lease), `completeOrSettle` (`:1238`) |
| `Ingestor.leaseForkRun`, `finalizeStoppingTask` and `sweepForkStoppingTasks` (both new at T3, `rg`) | CodeGraph + `rg` | `handleAndExecute` (`:666`), `recoverStoppingTasks` (`:1774`) → `finalizeStoppingTask` (`:1788`), fork purge sweep (`fork_document.go:374,384`) |
| Lease takers `HoldRunLease`, `GuardForkDocuments`, `forkrun.Guard` | `git grep` per file, HEAD vs T3 | per-file counts equal except the move `admin/user_delete.go` (4) → `service/user_delete.go` (5); the two new `ingestion_task_service.go` matches are `retryWithFreshRunIdentity` (pattern noise, not lease sites); the new stopping-task finalizer goes through `leaseForkRun`, which the pattern does not count. No lease site dropped |
| `UserDeletionService.DeleteTx` / `CleanupUserExternal` (tag names, lab body) | CodeGraph + `rg` | `admin.Service.DeleteUser` (`admin/service.go:328,334`, `dao.DB`); test helper `userDelete.DeleteUser` (`user_delete_test.go:159-171`) |
| `deleteDatabaseRows`, `lockDeletedTasks`, `rangeLedgerDocuments`, `lockReleasedObjects` | CodeGraph + T3 read | `DeleteTx` row transaction under `dao.RetryLockConflicts` (`user_delete.go:171-178`) |
| `DatasetService.deleteDataset` | CodeGraph + T3 read | `DeleteDatasets` |
| `deleteDocRecordWithCounters`, `InsertDocument` / `insertDocumentTx` | CodeGraph + T3 read | document delete, unlink and insert paths in `service/document` |
| `ensureKBFolder`, `addFileFromKB` (service and dao), `LockParentFolder` | CodeGraph + T3 read | uploads, sync, link, `InitDatasetDocs` |
| `acquireChunkEditLock` (upstream, `rg`), `acquireChunkImageLock`, `restoreChunkImage` | `rg` / CodeGraph | `UpdateChunk` (`chunk.go:1475`), `AddChunk` (`:2142`); restore at `:1641,:2221`, inside the edit lock |
| `migration.withMigrationLock` (new dialect split, `rg`); removed `dao.withMigrateLock` | CodeGraph (HEAD caller `dao/database.go:379`) + `rg` | T3: `Migrate` only (`migration/runner.go:84`): baseline, numbered steps and `migrateForkSteps` inside; `dao.InitDB` holds no schema write |
| `addColumnIfNotExists`, `isDuplicateColumnErr`, `columnExists` | CodeGraph + T3 read | bodies unchanged HEAD→T3 except `columnExists`' new SQLite branch |
| `Ingestor.settleMessage` | CodeGraph + T3 read | calls `body(taskCtx.Ctx)` at HEAD and T3 (identical apart from the tag's Nack on lease abandonment) |
| `AgentService.runMu`, `pipeline_executor` mutex | T3 diff vs tag | no lock line differs from the tag; the lab changed none |

Both parent diffs were filtered for lock and transaction lines over all 23 files (`git diff -U0 72032afa8|43ee1ef65
refs/wp17/u3-end`, removed and added lines). Every tag-side removal maps to a recorded ruling or to an equivalent at
T3: `user_delete.go` (the tag's `DeleteTx` transaction → `RetryLockConflicts` form, ruling DX-u), `dataset/crud.go`
(the tag's `DeleteDatasetTx` transaction → the lab's `deleteDataset`, ruling DX; its document-then-task-row locks
and the task-log delete are kept at `crud.go:745-781`), `document_crud.go` (the tag's `InsertDocument` transaction →
`insertDocumentTx` on the same `tx`, same statements), `migration/lock.go` (the tag's one-shot `GET_LOCK(...,0)` →
the lab's waiting lock; Postgres keeps the tag's try-lock), `pipeline_executor.go` and `minio.go` (no lock or
transaction content; noise of the filter).

## Findings

**A1** (Codex; re-checked: VERIFIED)
UNIT A | Medium as Codex graded it; reviewer disposition Low | UPSTREAM-OWN | REASON: the terminal-event writer locks
the run row before the task row (`ensureTerminalEvent` → `insertEventOnDB`, the task lock is new in v1.1.0), while
the user delete locks the task rows and then deletes the run rows, so a user delete racing a just-settled task's
terminal-event write can end in a 1213. | EVIDENCE: T3 `internal/service/ingestion_task_service.go:1617` (run row
`FOR UPDATE`), `:1630` → `:1679` (task row `FOR UPDATE`); `internal/service/user_delete.go:1123` (`lockDeletedTasks`,
task `FOR UPDATE`) then `:1197,:1200` (delete `pipeline_operation_log`). Tag: the same orders at
`ingestion_task_service.go:1459,1472,1521` and `user_delete.go:584` (task delete) before `:635` (run-log delete).
HEAD: `insertEventOnDB` took no task lock (`72032afa8:internal/service/ingestion_task_service.go:1424-1466`), so the
cycle arrives with the tag. Reachable: `runTask` commits COMPLETED first (`ingestion_service.go:1105`), then
`recordTerminalPipelineLog` (`:1118`); `lockDeletedTasks` does not refuse a COMPLETED or FAILED row. | SCOPE: take
the task row first in `ensureTerminalEvent` (task → run, as `ensureRunIdentity` orders document → task → run), keeping
its transaction and duplicate check, with a MySQL concurrency pin; or record it in the production bug register as
upstream behaviour. Not a merge fix. | VERIFIED (lock order read at T3 and at the tag; the deadlock was not run)

Disposition note: Codex graded Medium because the terminal writer does not retry and only logs
(`ingestion_service.go:1710-1711`). The reviewer grades it Low: if the user delete is the victim,
`RetryLockConflicts` runs it again; if the terminal writer is the victim, the winning user delete removes that
task's run and task rows anyway, so no row is left inconsistent. The lead decides between the two.

No other finding. No Critical or High; no MERGE-INTRODUCED finding.

## Recorded residuals (not findings)

- In-model pass, not Codex: `DeleteTx` keeps the tag's contract text ("DB mutations only", "or a transaction
  handle to join a larger unit of work", `user_delete.go:145-152`), while the merged body (ruling DX-u) purges and
  drops stores in the pre-stage, releases the fork leases when it returns (`:167`) and retries its row transaction
  with `RetryLockConflicts` (`:171-178`), none of which holds for a caller-supplied outer transaction. This is
  recorded: `inputs/res_G3.md:179` ("record, not a merge blocker ... only ee callers could do this"), the rebase
  prompt's guard paragraph (worktree `docs/develop/go_lab_rebase_prompt.md:1369-1377`) and the comment at
  `user_delete.go:609-615`. The only in-tree caller passes `dao.DB` (`admin/service.go:328`). What remains is the
  stale sentence of the `DeleteTx` comment, a comment-only item.
- The MySQL migrate lock name changed from HEAD's `ragflow_migrate:<database>` (`72032afa8:internal/dao/migration.go`,
  `withMigrateLock`) to the tag's `CONCAT('ragflow:migrate:', MD5(DATABASE()))`, so a HEAD binary's `--migrate`
  and a T3 binary's `--migrate` do not exclude each other. This matters only if both could run together; the deploy
  runs `--migrate` once (PLAN §6 step 6).
- Out of scope, for S1: the tag's retry branch (`retryWithFreshRunIdentity`) no longer clears the Redis cancel flag
  that the base and HEAD cleared (`clearCancelFlag`); the tag removed it. Not a lock or transaction item; not
  investigated.

## Named questions

- **C17, `internal/ingestion/service/fork_document.go:298`:** clean. `docState.apply` now returns its error and
  `runForkDocument` returns before `setPendingVisionStamp`, so a failed apply leaves no stamp, and `runTask` clears the
  compile-event, enrichment and stamp slots (`ingestion_service.go:1064-1067`). The run is inside the run lease:
  `leaseForkRun(taskRootCtx, current)` precedes `TransitionTaskToRunning` (`:666,:678`); the attempt context derives
  from `leaseCtx` (`:743`) and becomes `taskCtx.Ctx`; `executeTaskWithHeartbeat` is synchronous (`:967-1000`) and
  passes `taskCtx.Ctx` to the body through `settleMessage` (`body(taskCtx.Ctx)`, as at HEAD), so `forkrun.LeaseLost`
  sees a lost lease; `releaseRun` is deferred to the end of `handleAndExecute`. `recoverStoppingTasks` finalizes a
  fork task only under the lease (`:1774,:1788-1800`), re-driven by `sweepForkStoppingTasks`
  (`fork_document.go:394-416`).
- **The DONE gate's event lock is outside the gate's transaction.** `MarkCompletedIfGeneration`
  (`ingestion_task_service.go:761-818`) locks task, then knowledgebase (`FOR UPDATE`, then
  `VisionGenerationForShare`), writes COMPLETED through `tx`, commits, and only then calls `emitLifecycleEvent`, an
  asynchronous observability emit with no row lock (`:201-223`). The task-row `FOR UPDATE` that `insertEventOnDB`
  takes (`:1679`) runs later, in `RecordTerminal`'s own transaction (`ensureTerminalEvent`, `:1615`), after the gate
  has committed. The gate keeps rebase invariant L18's order (task before knowledgebase), the same order as the
  dataset delete (`crud.go:759-796`: documents, then task rows `FOR UPDATE`, then the knowledgebase delete) and the
  user delete (`user_delete.go:1111,1123,1205`).

## The three skipped MySQL lock pins (reading of the merged code only, not test passes)

| Pin | Supported by T3? |
|---|---|
| `TestAddColumnAcceptsAColumnAddedAfterItsCheckOnMySQL` | Yes. `addColumnIfNotExists` (`internal/dao/migration.go:1092-1113`) and `isDuplicateColumnErr` (`:1120-`) are identical to HEAD; the raced `ALTER` answers 1060 and is accepted, other errors propagate. The pin hooks `gorm:raw`, which the `Exec` still goes through. |
| `TestRunCreationRacingUserDeleteDoesNotDeadlockOnMySQL` | Yes. The row transaction deletes the document rows (`user_delete.go:1111`) before it locks the ingestion tasks (`:1123`); every earlier statement of `deleteDatabaseRows` is a plain read or a delete on an unranked table (`deleteEvaluationsEE` is a no-op stub in this build). Run creation locks document, then task (`ingestion_task_service.go:1377,1381`). For a dataset without a fork profile the pre-stage writes no ranked table, so the pin's pause still lands on the document delete. The pin drives `DeleteTx` and `CleanupUserExternal` through the test helper (`user_delete_test.go:159-171`), the same calls as `admin/service.go:328,334`. |
| `TestConcurrentUserDeletesRetryAGapDeadlockOnMySQL` | Yes. The range-ledger `FOR SHARE` read (`user_delete.go:1263`) and the due-marker writes stay inside the row transaction, which `dao.RetryLockConflicts` wraps (`:171-178`; `db` is `dao.DB` on the only caller); `RetryLockConflicts` is unchanged from HEAD (`internal/dao/lock_conflict.go:49`). The pin's counter (locking reads of `ingestion_task`) still sees one `lockDeletedTasks` per attempt. |

## Verified clean (lock and transaction scope)

`pipeline_executor.go` (the lab change is a status reload; the upstream mutex is the tag's), `ingestion_service.go`
(lease before the transition, stamp threaded through the tag's settled status, stopping tasks under the lease),
`dataset/crud.go` (fork datasets skip the unleased stop phase; folder, mappings, documents, task rows,
knowledgebase, fork rows, `task` rows), `agent.go` and `chat_pipeline.go` (no lock line differs from the tag),
`chunk/chunk.go` (edit lock outer, image lock inner, nothing takes them in reverse; the refused-write restore runs
inside the edit lock and the object key carries the chunk id), `migration/lock.go` and `dao/migration.go` (the lab's
waiting MySQL lock with its watcher is the only MySQL path; every step, the lab hook included, runs under it on the
lock's context), `cmd/ragflow_server.go`, `document_upload.go` (the ruled owner-normalization split, DK, kept; folder
lock on every write under the dataset folder), `document_crud.go` (mappings, document, knowledgebase, fork config in
one transaction, ruling DA's order), `dao/file.go` (the folder lock now covers the mapped-file moves),
`ingestion_task_service.go` (apart from A1), `minio.go`, `syncer/server.go`, `admin/server.go`,
`server/chatter/server.go`, `ingestor/server.go`, `chat_session.go`, `chat_channel_context.go`, `grep_service.go`
(the last eight carry no lock or transaction change; they matched the selection filter through `ctx.`).

## Tests touched

None. No test was run. The three MySQL pins skip in the MySQL tier as at HEAD, so their rows above are readings.
After the review: `git -C /home/jo/rf/ragflow_go-wp17 diff --quiet` rc 0, `write-tree` =
`3e38ece769197c678821e66a28105d976cd41188`.

## Verdict

Codex astra, verbatim: **ACCEPT-WITH-FIXES** ("fix the inherited terminal-event/user-delete lock inversion. No
unruled merge-introduced lock-scope or transaction-boundary defect was verified.").

Reviewer disposition: no merge fix is needed. The only finding, A1, is UPSTREAM-OWN and goes to the production bug
register or a later unit. If the lead takes that routing, the merge verdict is **ACCEPT**.
