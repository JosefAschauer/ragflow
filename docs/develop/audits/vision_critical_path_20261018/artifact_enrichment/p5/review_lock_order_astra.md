# Review: lock order R2-4 diff (astra, one narrow concurrency pass)

Reviewer: codex gpt-6-astra (profile: default). Findings verified against the code by the Claude reviewer agent.
Scope: `git diff 4b9e1a10a d2c0206d3 -- internal/admin/user_delete.go internal/service/document/fork_apply_parser_config.go
internal/service/dataset/crud.go internal/dao/connector.go internal/service/dataset/fork_routes.go` (branch
fix/lock-order-r2-4). Read-only; the lab and the databases were not touched. Suites were not re-run (they were green
on HEAD per the brief). Isolation level is assumed REPEATABLE READ. MySQL 8 is assumed: `FOR SHARE` is MySQL 8 syntax,
and the dev base image is `mysql:8.0.40`. The lab image is pinned by digest (`GOLAB_MYSQL_IMAGE`) and its version was
not checked.

Question: under InnoDB REPEATABLE READ with next-key/gap locks, can any pair of W1, W2, W4, W5, W6, W14 still
deadlock, and can an interleaving get past W4's refusal?

## Impact checked

- Codex ran codegraph callers/callees/impact on the changed functions (`deleteUserData`, `refuseBlockedTasks`,
  `lockDeletedTasks`, `rangeLedgerDocuments`, `deleteDatabaseRows`, `applyForkDatasetParserConfig`, `deleteDataset`,
  `RebuildConnector`, `updateForkDatasetPass`) and on `ensureRunIdentity` and `CreateLedger`.
- Range-ledger (task_type '') writers: `CreateLedger` (forkrun/store.go:51, called only from runner.go:331, which
  runs after `TransitionTaskToRunning`, ingestion_service.go:596) inserts them. `CompleteRange` and
  `SetChunkIDs` update them. `PurgeDocument` (purge.go:153) and the deletes in W4, W5 and W6 remove them. No other
  production `entity.Task{` construction leaves `TaskType` empty for a document (grep for literals, confirmed by the
  agent).
- `ingestion_task.document_id` is a unique index (entity/ingestion_task.go:22), so each document has one ingestion
  task. The run's flip to RUNNING is a conditional autocommit UPDATE (`transitionFrom` →
  `UpdateStatusIfCurrent`, ingestion_task_service.go:687).
- Row ids are lowercase hex (`GenerateUUID`, common/token.go:144; `ledgerID`, runner.go:759). So `sort.Strings`
  byte order matches the InnoDB collation order of the id column.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | internal/admin/user_delete.go:1017 (FOR SHARE ledger read) then :1038 (`MarkVisualGraphDue` → `upsertMarkers`, internal/dao/visual_graph_ledger.go:152) | Two concurrent admin user deletes can deadlock on gaps in `task.doc_id`. Each W4's FOR SHARE read over candidate documents with no ledger rows keeps an S gap lock. Gap locks never conflict with each other. Each W4's later due-marker INSERT … ON DUPLICATE KEY (marker row absent) then needs an insert-intention lock in the gap the other holds. Result: MySQL 1213, and one admin delete fails after its external deletes. | Retry the `deleteDatabaseRows` transaction on 1213/1205 (bounded). The external deletes are idempotent (design lines 268-270). Alternative: run the ledger read at READ COMMITTED, which takes no gap lock. That is safe here: a new range insert for a candidate document needs that document's only ingestion task to be RUNNING, and W4 holds that task's row FOR UPDATE. Lock reordering inside rank 6 does not fix gap or insert-intention cycles, and FOR UPDATE does not fix it either (X gap locks coexist too). | VERIFIED (source plus InnoDB's documented lock compatibility; not reproduced at runtime) |
| 2 | Low | user_delete.go:1017 against forkrun/store.go:51-58 (`CreateLedger`, multi-row tx), and against W5's `DELETE task WHERE doc_id IN` (crud.go:481-485) | The same gap-lock class against other writers of the task table. W4's next-key S scan can wait on an uncommitted ledger row of an unrelated neighbouring document while that run's next insert lands in a gap W4 already locked. W5's next-key X delete scan and W4's marker insert can also wait on each other. Either way: 1213, with a parse or a dataset delete as the possible victim. Needs neighbouring random doc ids in the index and concurrent admin deletes. The class existed before through W4's `DELETE task WHERE doc_id IN` and the marker upsert. The FOR SHARE read adds new trigger keys. | Same as #1. A retry around W4 covers W4 as the victim. A victim run fails "write ledger" and is retried as a normal failed run. | SUSPECTED (not traced lock by lock) |

None of the five ranked tables, and none of W1, W2, W6 or W14, has a remaining inversion.

## Verified clean (interleavings the brief named)

- **Run flips status between W4's pre-check (user_delete.go:75) and its locked read (:906, FU at :660).** Reachable,
  but it does not get past the refusal. `lockDeletedTasks` re-reads the status with FOR UPDATE and refuses on
  RUNNING/STOPPING. A flip that comes after the lock waits on W4's X lock. Once W4 commits the delete, the flip
  matches 0 rows and the run gets a conflict error. The cost (external deletes done, then the transaction rolls back)
  is recorded in the design, lines 268-270 and 316, and a retry is idempotent.
- **A range lands after W4's snapshot (the pluck at :794) but before the ledger read.** The ledger read at :1017 is a
  locking (current) read inside the transaction, so it sees committed rows regardless of the snapshot, and it
  refuses.
- **CreateLedger for a candidate document after W4 has locked its task.** Not reachable. The runner writes the ledger
  only after `TransitionTaskToRunning` (ingestion_service.go:596). For a CREATED/SCHEDULED row that flip waits on W4
  and then fails. The unique `document_id` rules out a second task on the same document that could run unlocked.
- **`ensureRunIdentity` (W1).** It locks document → ingestion_task → pipeline_operation_log (via `CreateOpenLog`).
  W4 locks document (:894) → ingestion_task (:906) → ingestion_task_log → pipeline_operation_log (:955). Same order.
  W1 inserts no range rows.
- **W2 sorted chunks against W4 sorted loads.** W2 collects the task ids of all document pages and sorts the full list
  before slicing (fork_apply_parser_config.go:79). W4 sorts `ingestionTaskIDs` (:794) and `documentIDs` (:185)
  before chunking. Both take documents before tasks, each table in ascending id. Chunk boundaries do not break the
  global order. W2's unlocked pluck can miss a task created between the pluck and the lock only for a document W2
  already holds, and W1 waits for that document.
- **W5, W6 and W14 moves.** The task deletes now follow the rank 0-5 rows (crud.go:476-488, connector.go:376), and
  W14's marker follows `applyInTx` (fork_routes.go:497-517). Rank-conformant, no new cycle.

## Tests touched

None in scope (production files only). Neither #1 nor #2 has a pin. A MySQL integration pin for #1 would run two
W4 transactions with candidate docs and marker kb ids in one empty doc_id gap and assert no 1213 once the retry is in.

## Verdict

SHIP WITH FIXES. Fix #1 (bounded 1213 retry on the W4 transaction, or a READ COMMITTED ledger read). #2 is
pre-existing in class and is covered by the same retry where W4 is the victim. No path was found that gets past
W4's refusal.
