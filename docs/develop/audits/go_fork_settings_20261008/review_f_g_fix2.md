# Review — Gate F slice F-g fix round 2 (review_f_g_fix findings 1-5), uncommitted diff (2026-10-11)

Reviewer: codex gpt-6.1-sol (profile: default)

Scope: round-2 changes only (`fg3.diff`; `f_g_report.md` section "Fix round 2"): `stopUnstartedTask` and the detached
log context in `SupersedeUnstartedTask` (`internal/service/ingestion_task_service.go`), `IngestionTaskDAO.DeleteIfTerminal`
removal (`internal/dao/ingestion.go`), the four pins in `internal/service/document/fork_reset_supersede_test.go`.
Codex ran `-s read-only`; `git status --short` unchanged afterwards. Raw output: scratchpad `codex-fg3/codex.out`.
Findings re-verified in-model against the code. Pins re-run by the reviewer in the pinned builder
(`builder-test.sh ./internal/service/ ./internal/service/document/... -count=1 -run
'TestSupersede|TestResetTasks|TestIngestionTaskServiceRemove|TestForkReset|TestForkPatch|TestClearParseResults|TestDelete|TestRemoveDocument'`):
both packages `ok` (scratchpad `codex-fg3/tests.log`).

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low | `internal/service/ingestion_task_service.go:400` (status first read at `:360`) | The locked re-check requires the exact status `SupersedeUnstartedTask` read before the lock, so a CREATED → SCHEDULED move in between (`markScheduledAfterPublish`, `:657/683/703`, runs right after every publish) is a `TaskStatusConflictError`. The old path tolerated that interval (`transition` re-read the row and stopped from whatever unstarted status it found); the conflict window moved onto it instead of closing. `resetDocumentTasks` re-reads and is unaffected; `Remove`/`RemoveMany` and through `Remove` `deleteDocumentFull` (`document_crud.go:301`) and `RemoveDocumentKeepFile` (`:354`) return the conflict — for the two document deletes after `forkGuard.Purge` and `purgeTaskStateForCleanup` already ran, so a delete issued just after a parse request fails and must be retried. Same window size as before, not a new class; cheap to close since the row is locked. | Under the lock accept any unstarted status: `if locked.Status != CREATED && locked.Status != SCHEDULED { conflict }`, then `UpdateStatusIfCurrent(..., []string{locked.Status}, STOPPED)`. | VERIFIED (code path; no runtime repro) |
| 2 | Low | `internal/service/ingestion_task_service.go:396-399` | A row deleted between the first read and the locked read returns raw `gorm.ErrRecordNotFound`; the old `transition` path went through `GetTask`, which maps it to `common.ErrTaskNotFound`. Consumers: no caller tests `errors.Is(…, ErrTaskNotFound)` on a supersede/`Remove` error (`ingestion_service.go:511/534` test `GetTask`/`TransitionTaskToRunning` only); `RemoveMany` returns per-item strings (message text changes, nil batch error), `resetDocumentTasks` re-reads (nil row → done). Impact: error text/classification only, under a concurrent delete. | Map `gorm.ErrRecordNotFound` from the locked read to `common.ErrTaskNotFound`. | VERIFIED |
| 3 | Low (claim) | `internal/service/ingestion_task_service.go:384-385`; `f_g_report.md` Fix round 2 row 4 | The `supersedeLogTimeout` comment ("bounds the run-log writes after a supersede's stop") and the report row describe a 15 s bound that covers only the log advance and the terminal-event insert: `RecordTerminal` (`:1020-1044`) re-detaches with `context.WithoutCancel` and runs fold and trim synchronously without a deadline (pre-existing for every caller; Codex raised it as Medium, rejected as a regression below). | Narrow the comment and the report row to "the log advance and terminal-event insert", or record the unbounded fold/trim next to them. | VERIFIED |

Rejected (Codex finding 1, Medium): "the 15 s timeout does not bound `RecordTerminal`'s fold/trim" — `RecordTerminal`
(`:1020-1044`) detaches its fold and trim with `context.WithoutCancel` for every caller (`RequestStop`,
`TransitionTaskToRunning`, `settlePublishFailure`, workers); it did so on the old request/lease context too. Unchanged by
this round, not a regression; the round-2 bound covers what it claims to (the log advance and the terminal-event insert).
The overstated bound in the comment and report is finding 3.

## Verified clean

- Serialization (finding 1 of review_f_g_fix): `ensureRunIdentity` (`:843-847`) locks the document row, then the task
  row `FOR UPDATE`, refuses a terminal row (`:852`) and binds in the same transaction. `stopUnstartedTask` locks the same
  task row (locking read, so it sees the latest committed binding under InnoDB RR / PG RC) and updates it in one
  transaction: a bind committed first is in `locked.PipelineLogID`; a bind attempted after sees STOPPED and fails (a
  fresh create is then rolled back by `rollbackCreatedTask`, no log row survives). The log cancelled is the stopped
  row's. A retry that later moves STOPPED → CREATED and clears the binding does not affect the captured id.
- Lock order: `stopUnstartedTask` takes only the task row; no writer holds a task-row lock and then waits for a document
  row (`ensureRunIdentity` is document → task; `resetDocumentForRun`/`releaseDocumentCounters` are document-only;
  claim (`TransitionTaskToRunning`), `markScheduledAfterPublish`, `rollbackRetriedTask`, `settlePublishFailure`
  (`MarkFailed`), `ClearPipelineLogID` and `IngestionTaskDAO.Delete` are single-row autocommit/short transactions).
  `resetDocumentTasks` runs outside any caller transaction (`resetForkDocument:423`, `clearParseResults`). No cycle.
- Conflict semantics: `resetDocumentTasks` (`document_parse.go:338-343`) re-reads on any supersede error and continues
  when the row changed or vanished — covers both conflict branches and the not-found case. RUNNING/STOPPING between
  first read and lock now yields `TaskStatusConflictError` instead of `InvalidTaskTransitionError`; both map to
  `CodeConflict` (`handler/error.go:104-110`) and the reset re-read then answers "started running".
- Detached log context: the advance and terminal insert run on `WithTimeout(WithoutCancel(ctx), 15s)` only after the
  stop transaction returned committed; `defer cancel()` scoped to the call.
- `DeleteIfTerminal`: no reference left in Go code (repo-wide grep; CodeGraph impact in `f_g_report.md`); only dated
  audit docs mention it historically.
- Pins: `TestSupersedeCancelsTheLogBoundToTheStoppedRow` stages the bind inside the stop's transaction before the
  locking read (SQLite keeps the `FOR` clause in `Statement.Clauses`); fails on the old snapshot `transition`, on a caller that cancels the first-read `task`'s log, and on a dropped
  `FOR UPDATE` (the update hook then fires after the plain read) — V1, V4, V3 below. `…WhenTheLeaseEnds` cancels before
  the first `pipeline_operation_log` update (V2).
  `TestResetTasksReReadsAfterASupersedeConflict` exercises the `!updated` branch (on SQLite the hook's FAILED write
  lands inside the stop's transaction; the `locked.Status != status` branch is behaviour-equivalent apart from
  `ActualCurrent`). `TestResetTasksStopsAfterItsRoundBound` asserts exactly `maxTaskResetRounds` rounds and the row kept.

## Tests touched

`fork_reset_supersede_test.go` (4 new pins); `ingestion_task_test.go` (`DeleteIfTerminal` test removed). Re-run green
(above). Mutations re-run by the reviewer in the builder with mutated copies mounted read-only (runner
`codex-fg3/mut.sh`, logs `codex-fg3/mut-V*.log`): V1 = R1 (snapshot `transition`) KILLED by
`TestSupersedeCancelsTheLogBoundToTheStoppedRow`; V2 = R2 (log writes on the request ctx) KILLED by
`…WhenTheLeaseEnds`; V3 (locked read replaced by plain `GetByID`) KILLED by `…BoundToTheStoppedRow`; V4 (advance on
the first-read `task` instead of `stopped`) KILLED by `…BoundToTheStoppedRow`. R3-R6 per `f_g_report.md` (author's run).

## Verdict

SHIP WITH FIXES — the round-2 fix closes review_f_g_fix findings 1 and 4 as claimed (serialized with the bind, no
lock-order hazard, pins pin), and review_f_g_fix finding 3 (`DeleteIfTerminal`) leaves no caller. Three Low items: accept either unstarted status under the
lock (finding 1, avoids a spurious conflict for `Remove` and the document deletes; a retried delete is safe — `Guard.Purge` and
`purgeTaskStateForCleanup` re-run as deletes, counters are released only by `deleteDocRecordWithCounters` after `Remove`),
keep the not-found sentinel (finding 2), narrow the bound claim (finding 3). None blocks; each is a one-line change. Codex's verdict: SHIP WITH FIXES (its Medium rejected above).
