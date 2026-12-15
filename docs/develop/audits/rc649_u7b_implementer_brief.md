# RC-649 U7b implementer brief (lead, 2026-12-15, session 15f): the completion event in the completion transaction, and the stale repair pair

The work builds unit **U7b** of `audits/rc649_u7_enumeration_20261215.md` §4: design B2 (M1, M2), the `D, C` repair
pair of OQ-U7-1 (b′), and the B7 pins P1-P6c, P7, P8a-e and P11 of `audits/rc649_u7_design_20261214.md` (B2
`:229-299`, B5 `:392-407`, B6, B7 `:427-488`). **The design is the specification. This brief adds the hard facts, the
placement choices, the cells and the commands.** U7b calls U7a's seam (`EnqueueTx`, `EnsureScheduled`) and needs U7e1's
`locktest.rank` entry for its lock-order cells.

The work runs under the scripted-steps workflow. Run the fixed command list in order. Each gate command prints `ok`
lines or one `STOP step=<name>: <reason>` with a log path. Go back to reasoning only after a STOP, and then open only
the log it names.

**Challenge the brief.** Say so under "Brief challenges" in two cases: a hard fact below does not match the code, or a
prescribed assertion would still let a plausible wrong implementation pass. Fix it if the fix stays inside SCOPE;
otherwise stop and report it. An empty section is a valid answer.

**Code lookup rules.**
- CodeGraph first: `codegraph explore/node/callers/impact`, run in the worktree, which is indexed.
- Serena `find_referencing_symbols` for callbacks and method values. **Implementation step 1:** run it on
  `IngestionTaskService.MarkCompleted`, `IngestionTaskService.MarkCompletedIfGeneration`, `Ingestor.completeTask` and
  `Ingestor.deleteForkCompileStale`, and list every caller in the report. When the Serena tool is not available to you,
  say so in the report and give the CodeGraph list; the lead runs Serena at the re-check.
- Grep and Read for literals.

## Hard facts (verified by the lead on `c0d2d99842`; U7e1 touches none of the files below except as noted)

- **Worktree.** `/home/jo/rf/ragflow_go-u7`, branch `rc649/u7`. Base: **`9fbe41cb2f`** (U7e1 after its Terra r1 fold; set as
  `BASE` in the gate). CodeGraph-indexed, not bind-mounted. The worktree has untracked
  `.codegraph/` and `.serena/`: stage by name, never `git add -A`. U7b ends at **one commit** on `rc649/u7`.
- **The seam (U7a, `kc/event.go:179-246`, `kc/scheduler.go:404-458`).**
  - `EnqueueTx(tx, tenantID, datasetID, entries, opts) (after func(), err error)`: no publisher → no-op `after`, nil; a
    publisher without the `txEnqueuer` role → error. `after` is never nil.
  - `mysqlScheduler.EnqueueTx` runs only on `tx`: `FOR UPDATE First` of the kc row, then `appendLocked` (backlog
    insert, counter, state switch, `tx.Save(row)`). Missing row: no-op with `OnlyIfScheduled`, else
    `errDatasetNotScheduled`. It never creates the row.
  - `EnsureScheduled(ctx, tenantID, datasetID)`: one autocommit `INSERT … ON CONFLICT DO NOTHING` on **`s.db`**.
  - `appendLocked` (`scheduler.go:281`) inserts one backlog row per entry, in entry order, at counter+1…counter+n. **It
    does not coalesce** entries of the same (doc, type): `C, D, C` are three rows.
  - `FakeScheduler.EnqueueTx` (`scheduler.go:1105`) ignores `tx` and records the entries **at once**: a fake sees an
    enqueue even when the caller's tx then rolls back. `FakeScheduler.EnsureScheduled` creates the fake row.
    `PublishedCount()` counts the fake backlog, so it moves on `EnqueueTx` too.
  - Re-arm (U7a A5): `doc_completed` never re-arms a failed dataset; `doc_deleted` re-arms unless `NoRearm`.
- **Astra F1 on U7a, now probed (lead, 2026-12-15, lab MySQL 8.4.5, `scripted_steps_20261212/u7a_p7d_probe.sh gap`).**
  A tx whose `FOR UPDATE` misses a kc row holds the gap: an insert of an id inside that gap waited and ended in 1205
  (3.04 s, B's 3 s lock wait); an insert outside it committed in 0.04 s. Binding for U7b:
  - keep every tx that calls `EnqueueTx(OnlyIfScheduled)` short: the repair pair's tx holds nothing else;
  - call `EnsureScheduled` **before** the completion's tx and **never inside** any tx. It uses `s.db`, so inside a tx
    that holds the row it self-blocks until 1205 on MySQL, and on the one-connection sqlite test DBs it **hangs**.
- **The completion today** (`internal/ingestion/service/ingestion_service.go`):
  - `runTask` (`:1049`) → `completeTask` (`:1114`, def `:1225`, `backoff.WithMaxTries(3)` `:1231`) → `completeOrSettle`
    (`:1246`): stamped → `MarkCompletedIfGeneration` (`:1248`), else `MarkCompleted` (`:1264`); a terminal
    transition error → `settleToTerminal` (`:1289`).
  - Error branch `:1115-1123`: logs "update status failed", `clearPendingEnrichment`, `clearPendingCompileEvent`,
    returns false (nack, redelivery).
  - DONE branch `:1134-1141`: `deleteForkCompileStale` (`:1137`) then `publishPendingCompileEvent` (`:1138`, def
    `:1693`: removes the staged event, `PublishCompleted`, logs a warning on failure). Non-DONE: clear + discard.
  - Staging: `stagePendingCompileEvent` (`:1670`), `clearPendingCompileEvent` (`:1687`), map under `compileEventsMu`;
    `pendingDocumentCompileEvent` (`:218`) holds `tenantID`, `variants`, `taskTypes`. Other clear sites: `:1071`,
    `:1160`.
- **`deleteForkCompileStale`** (`fork_document.go:429`): returns nothing. Empty `StaleIDs` or no slot → return;
  lease context done → `STALE-DELETE-SKIPPED` (`:435`); delete on a detached `forkCompileDiscardTimeout` (5 s, `:357`)
  context through the `forkCompileDeleter` var (`:351`); failure → `STALE-DELETE-FAILED` (`:443`).
  `TestRC650X5P59_SlotAndRecord` calls it as a statement six times: a bool return still compiles there.
- **itsvc** (`internal/service/ingestion_task_service.go`):
  - `MarkCompleted` (`:731`): `GetTask` (outside any tx), terminal early return, `transition` (`:1067`: `GetTask`,
    validate, `UpdateStatusIfCurrent(ctx, dao.DB, …)` autocommit, `newTaskStatusConflictError` on `!updated`), then
    `emitLifecycleEvent` (`:743`).
  - `MarkCompletedIfGeneration` (`:765`): one `dao.DB.Transaction` (`:771`): task `FOR UPDATE`, terminal → persisted,
    RUNNING → kb `FOR SHARE`, `UpdateStatusIfCurrent(ctx, tx, …)` (`:798`); emit after the commit (`:820`).
  - `newTaskStatusConflictError` (`:1033`) reads the task through `dao.DB`; `emitLifecycleEvent` (`:201`) spawns a
    goroutine. **Neither may run inside the new tx closure.**
  - `transition` is shared with `markFailed` / stop paths: it stays unchanged (design A3).
- **Callers of the two `Mark*` methods** (CodeGraph, 2026-12-15; `ingestionTaskSvc` is the concrete
  `*servicepkg.IngestionTaskService`, `ingestion_service.go:140`, no interface, no test implementer):
  - `MarkCompleted`: `completeOrSettle`; `ingestion_task_service_test.go:652, 674, 739, 1950`;
    `internal/ingestion/task/pipeline_e2e_test.go:322` (**tag `e2e`**; the gate compiles it, see `go`).
  - `MarkCompletedIfGeneration`: `completeOrSettle`; `ingestion_task_gate_test.go:132, 171, 189, 207, 224, 233, 257`;
    `runGate` in `ingestion_task_gate_mysql_integration_test.go:79` (tag `integration`, `mysqltest.Open`: it runs on the
    one-database lab runner).
  - `completeTask`: `runTask`; `fork_done_gate_test.go:588`; `complete_task_not_found_test.go:51`.
  - `publishPendingCompileEvent`: `runTask`; `rc650_x10_test.go:103`.
- **Test DBs are one connection.** `testutil.SetupTestDB` (`internal/ingestion/testutil/helpers.go:55`,
  `SetMaxOpenConns(1)` `:68`) and `setupServiceTestDB` (`internal/service/test_helpers_test.go:50`, `:69`). Neither
  creates the kc tables. A cell that needs the sqlite scheduler creates `KnowledgeCompileDataset`,
  `KnowledgeCompileBacklog` and `KnowledgeCompileInflight` itself (`db.Migrator().CreateTable`). Any `dao.DB` use inside
  the completion tx hangs such a test instead of failing it: the gate runs with a package timeout.
- **The sqlite scheduler** in another package: `knowledge_compile.SetScheduler(nil)` then
  `knowledge_compile.InitializePublisher(db, mq)`, restored in `t.Cleanup` (precedents
  `internal/service/dataset/compilation_retry_test.go:20`, `internal/service/document/rc649_notify_test.go:67`). With
  `mq == nil`, `notify` does nothing (`scheduler.go:965-968`); a cell that observes the notify passes a recording
  `engine.MessageQueue` (the `rc649_notify_test.go` queue is the precedent).
- **The consumer** (`kc/consumer.go:755-875`): a batch `C, D, C` of one document ends with a completion winner,
  `sawDeleted` set, so the document is classified `replaced` with the trailing C's variants (`:840`, `:858`). A
  `D, C` batch after a processed C is `replaced` too. P8e is therefore a GUARD.
- **Fakes that embed `FakeScheduler` and override `Publish`** (U7a's promoted `EnqueueTx` bypasses the override):
  - `x5Publisher` (`rc650_x5_test.go:53`, `Publish` `:62`; records variants, task types and `deletesAtPublish`):
    **re-mapped in U7b** (below).
  - `failingPublisher` (`rc650_x10_test.go:25`, `Publish` `:34`): **re-mapped in U7b** (below).
  - `rc653Publisher` (`rc653_u5_status_test.go:39`): reaches M3-M5 only; **U7c**, not here.
  - `exitScheduler` (`kc/rc649_exit_test.go:28`): no `Publish` override (Terra r1 F2 on the enumeration); unaffected.
- **Re-maps this unit owns** (each read by the lead):
  - `TestRC650X5P55_CompileAfterTheRun` success (`rc650_x5_test.go:180-195`) reads `r.pub.variants`, written only by
    the `Publish` override.
  - `TestRC650X5P59_DiscardAndStaleDelete` D11 (`:347-355`) asserts `deletesAtPublish == [1]`: the stale delete before
    the event. Under B2 the completion's C commits **before** the stale delete. The meaning inverts.
  - `TestRC650X5P511_ClearSiteInventory` (`:647-685`) counts call sites in source text; its last check (`:680`) wants
    `e.deleteForkCompileStale(` before `e.publishPendingCompileEvent(` in `runTask`. That function is deleted.
  - `TestRC650X10P105_PublishFailureIsLoggedNotRetried` (`rc650_x10_test.go:51`): flips (an enqueue failure now fails
    the completion); its second half calls `publishPendingCompileEvent` directly (`:103`).
  - Not re-maps, but cited (they must still PASS by name): G1 = `TestRunTask_PipelineSucceedsConcurrentStopSettlesStopped`,
    G2 = `TestRunTask_SuccessfulCompletion` (`run_task_test.go:303`, `PublishedCount() == 1` at `:332`: the fake's
    `EnqueueTx` keeps it at 1), G3 = `TestStampedRunCompletesAndPublishes` (`fork_done_gate_test.go:296`), G4 =
    `TestStoppingRunSettlesStoppedAndIsSwept` (`:725`), and `TestRunSlotsAreEmptyAfterEveryEnd` (`:547`).
- **Lock order.** `TestGateLockOrder` (`ingestion_task_gate_test.go:243`) asserts first touches `ingestion_task`,
  `knowledgebase` with no hook; it stays as is. With U7e1's rank (`knowledge_compile_docs` 7), a hooked completion
  records `… knowledge_compile_docs` last (cell L1g).
- **L18 prose.** `docs/develop/go_lab_rebase_prompt.md` §L18 names the DONE gate's order ("the DONE gate
  (`MarkCompletedIfGeneration`: the ingestion task `FOR UPDATE`, then the knowledgebase row `FOR SHARE`; P-RC267 U9)")
  and the pinning list. §L113 (`:5601-5630`) says "`deleteForkCompileStale` deletes `StaleIDs` under the same fence
  before the compile event is published". Both change in the same commit as the pins.
- **MySQL tier.** `internal/service/ingestion_task_gate_mysql_integration_test.go` opens through `mysqltest.Open` (`:35`)
  and uses `mysqltest.AwaitLockWait` (`:128`, `:163`); `mysqltest.DumpLockState` exists (`mysqltest.go:140`). P7 goes in
  a new file next to it.

## Prescribed change

1. **itsvc.**
   1. A hook type in `internal/service`: `type CompletionHook func(tx *gorm.DB) (after func(), err error)`.
   2. `MarkCompleted(ctx, taskID string, onCompleted CompletionHook) (string, func(), error)` and
      `MarkCompletedIfGeneration(ctx, taskID string, stamp int32, onCompleted CompletionHook) (string, func(), error)`.
      The returned `after` is **never nil**: every early return, a nil hook, an error and a terminal task return a
      no-op. The service never runs `after` itself.
   3. Gate: inside the existing tx, after `UpdateStatusIfCurrent` returned `updated == true` and before the closure
      returns, call the hook when non-nil; its error rolls the tx back and is returned as is. Order in the tx: task
      `FOR UPDATE`, kb `FOR SHARE`, CAS, hook (kc last).
   4. Unstamped: a new `transitionTx(ctx, taskID, from, to string, hook CompletionHook) (after func(), updated bool,
      err error)` runs the CAS (`UpdateStatusIfCurrent(ctx, tx, …)`) and, only when `updated`, the hook, in one
      `dao.DB.WithContext(ctx).Transaction`. `MarkCompleted` keeps its `GetTask`, its early return and
      `validateTransition` outside, calls `transitionTx`, builds the conflict error **after** the tx returned (when
      `!updated`), and emits after the commit as today. `transition` is unchanged.
   5. Nothing inside either closure touches `dao.DB`, `s.db` or another handle: only `tx`.
2. **Ingestor (`ingestion_service.go`).**
   1. `peekPendingCompileEvent(taskID) (pendingDocumentCompileEvent, bool)`: reads under the mutex, does not remove.
   2. In `runTask`, before `completeTask`: take the vision stamp (`stamp := e.takePendingVisionStamp(task.ID)`, moved
      out of the `completeTask` call so every exit below has taken it; review F6), then peek. With an event whose
      `variants` is non-empty, call
      `knowledge_compile.EnsureScheduled(ctx, event.tenantID, task.DatasetID)`; on error log
      `COMPLETE-ENQUEUE-FAILED: task <id> dataset <ds>: ensure: <err>` and take today's error branch (clear enrichment,
      clear the staged event, return false) **without** calling `completeTask`. With no event or empty variants: no
      ensure, a nil hook.
   3. The hook: `func(tx *gorm.DB) (func(), error)` calling `knowledge_compile.EnqueueTx(tx, event.tenantID,
      task.DatasetID, []knowledge_compile.BacklogEntry{{DocID: task.DocumentID, EventType: doc_completed, Variants,
      TaskTypes}}, knowledge_compile.EnqueueOptions{})`, wrapping its error as `COMPLETE-ENQUEUE-FAILED: %w`.
   4. `completeTask(ctx, taskID, stamp, hook) (entity.TaskStatus, func(), error)` and `completeOrSettle` pass the hook
      to the `Mark*` call; `settleToTerminal` returns a no-op `after`. The retry loop keeps the hook (the event is never
      consumed by a try).
   5. Error branch: unchanged otherwise (the wrapped error appears in today's "update status failed" log).
   6. DONE branch, in this order: `deleted := e.deleteForkCompileStale(ctx, task.ID)`; when `deleted` and an event with
      variants was staged, `pairAfter := e.enqueueStaleRepair(ctx, task, event)`; then the completion's `after()`, then
      `pairAfter()`; then `clearPendingCompileEvent`. Non-DONE branch: unchanged (clear, discard); the completion's
      `after` is a no-op there and is not called.
   7. Delete `publishPendingCompileEvent`.
3. **`deleteForkCompileStale`** returns `bool`: true only when `StaleIDs` was non-empty and `forkCompileDeleter`
   returned nil. No slot, empty, skipped and failed return false. The doc comment says what the bool means.
4. **`enqueueStaleRepair(ctx, task, event) (after func())`** (new, in **`fork_document.go`**, the one file of the
   package `internal/ingestion/arch_test.go:84` lets use `dao.DB`; review F7):
   - one `dao.DB.WithContext(rctx).Transaction` whose only statement group is `knowledge_compile.EnqueueTx(tx,
     event.tenantID, task.DatasetID, [{DocID: task.DocumentID, EventType: doc_deleted}, {DocID: task.DocumentID,
     EventType: doc_completed, Variants: event.variants, TaskTypes: event.taskTypes}], EnqueueOptions{OnlyIfScheduled:
     true, NoRearm: true})`. The D carries no variants and no task types.
   - `rctx = context.WithTimeout(context.WithoutCancel(ctx), staleRepairTimeout)`, `staleRepairTimeout = 60 *
     time.Second` (lead choice: above the lab's 50 s lock wait, so MySQL answers first; the stale delete it repairs is
     itself detached).
   - On error: log `STALE-REPAIR-FAILED: task <id> dataset <ds>: <err>` and return a no-op. Never fails the run.
   - Returns the `after` of `EnqueueTx` (never nil).
5. **Comments**: `runTask`'s DONE-branch comment (`:1135-1136`) and `deleteForkCompileStale`'s doc comment (`:425-428`)
   now say: the completion's event committed with COMPLETED; the stale delete follows; on a successful non-empty delete
   the `D, C` pair re-scopes the document (design B2 (b′)); the notify waits for both.
6. **Re-maps.**
   - `x5Publisher` gains an `EnqueueTx` override that records, per entry, the event type, variants, task types and
     `p.count()` at the call, then delegates to `p.FakeScheduler.EnqueueTx`. P55 success keeps its assertions (one
     completion with the variants and task types). D11 is renamed "D11 DONE deletes exactly StaleIDs; the event commits
     before it and the pair follows it" and asserts the recorded entries `[doc_completed@0, doc_deleted@1,
     doc_completed@1]` (deletes issued at each enqueue).
   - P511: the last check becomes: in `runTask`, `e.deleteForkCompileStale(` precedes `e.enqueueStaleRepair(`, which
     precedes `e.clearPendingCompileEvent(task.ID)` of the DONE branch; and `publishPendingCompileEvent` occurs nowhere
     in `ingestion_service.go`.
   - X10 P105 is renamed `TestRC650X10P105_EnqueueFailureFailsTheCompletion`. `failingPublisher` gains an `EnqueueTx`
     override that records the attempt and returns its error. Expected: `runTask` false, the task RUNNING, three attempts
     (one per backoff try), the staged event cleared, a `COMPLETE-ENQUEUE-FAILED` line logged. The direct
     `publishPendingCompileEvent` half (`:103-106`) is deleted.
   - Signature-only edits: the callers listed in the hard facts (pass `nil` and discard the `after`).
7. **L18 / L113** (`go_lab_rebase_prompt.md`):
   - L18, the DONE gate parenthetical: after "then the knowledgebase row `FOR SHARE`", add "; with a staged compile
     event, then the `knowledge_compile_docs` row `FOR UPDATE` and its backlog rows (RC-649 U7b)". After it add: "the
     unstamped completion (`MarkCompleted` → `transitionTx`: the task's status CAS, then the `knowledge_compile_docs`
     row; RC-649 U7b)". Add `TestRC649U7bL1g*` to the pinning list.
   - L113, the stale-delete sentence: replace "before the compile event is published" with "after the completion's
     `doc_completed` committed with COMPLETED (RC-649 U7b); a successful non-empty stale delete is followed by the
     non-re-arming `doc_deleted, doc_completed` pair (`enqueueStaleRepair`, `OnlyIfScheduled`), and the worker notify
     waits for both".

## Cells (one pin per cell; test names `TestRC649U7b<cell>_<Words>`)

Files: `internal/service/rc649_u7b_completion_test.go` (key `su`), `internal/ingestion/service/rc649_u7b_run_test.go`
(`isu`), `internal/ingestion/knowledge_compile/rc649_u7b_pair_test.go` (`kcu`),
`internal/service/rc649_u7b_completion_mysql_integration_test.go` (`si`, `//go:build integration`).

**`su` fixture:** `gateFixture` (or the same seeds) plus the kc tables, the sqlite scheduler on the same db
(`SetScheduler(nil)`, `InitializePublisher(db, nil)`), and the kc row of `kb-1` created with `EnsureScheduled` before the
call. The hook is a closure calling `knowledge_compile.EnqueueTx(tx, "tenant-1", "kb-1", [C(doc-1, variants ["tree"],
task types ["tree"])], {})` and counting its calls.

| Cell | Key | Input | Expected | Label |
|---|---|---|---|---|
| P1 | su | gate (stamp 4), RUNNING, hook | persisted COMPLETED; exactly one backlog row (`doc_completed`, doc-1, variants and task types as passed); `after` non-nil; the lifecycle event emitted once | NEW |
| P2 | su | gate, the backlog table dropped before the call | error returned; task RUNNING (read after); kc row counter 0; no lifecycle event (the `committedStatusEmitter` count stays 0); `after` non-nil | NEW |
| P3 | su | `MarkCompleted`, subtests (a) as P1 and (b) as P2 | as P1 / as P2 | NEW |
| P4 | su | task already COMPLETED, STOPPED, FAILED (subtests), both forms, hook | hook calls 0; no backlog row; `after` non-nil; persisted = the task's status. Also a nil hook on RUNNING: COMPLETED, `after` non-nil, no backlog row | NEW |
| P4c | su | `MarkCompleted` whose CAS loses: an `After("gorm:query")` callback on `ingestion_task` moves the row to STOPPING (on a new session, outside any tx) after `MarkCompleted`'s first read | a `*TaskStatusConflictError`; hook calls 0; no backlog row | NEW |
| L1g | su | `locktest.Record` on the db; (a) gate with hook; (b) `MarkCompleted` with hook | (a) `AssertSequence(t, "ingestion_task", "knowledgebase", "knowledge_compile_docs")`; (b) `AssertSequence(t, "ingestion_task", "knowledge_compile_docs")` | NEW |

**`isu` fixtures:** `newDoneGateFixture` / `run_task_test.go` seeds for task-level cells, `x5NewRun` for fork
completions with `StaleIDs`. Each cell names its publisher: **sqlite scheduler** = the kc tables created on the fixture
db plus `SetScheduler(nil)`, `InitializePublisher(db, q)` with a recording queue `q` where the notify is observed. The
staged event is `variants ["tree"]` (or the x5 fixture's `["wiki"]`), task types alike.

| Cell | Key | Input | Expected | Label |
|---|---|---|---|---|
| P5 | isu | sqlite scheduler; (a) the G1 shape (the run calls `RequestStop`, the task settles STOPPED); (b) the G4 shape (STOPPING before the gate, stamped) | no backlog row; run status STOPPED | NEW |
| P6a | isu | sqlite scheduler, unstamped; the first try fails **after the hook ran, in the same tx** (a one-shot `Before("gorm:create")` error on `knowledge_compile_docs_backlog`; review F1), the second succeeds | COMPLETED; exactly one backlog row with the staged variants | NEW |
| P6b | isu | sqlite scheduler, (a) unstamped and (b) stamped; the first try's commit succeeds and then reports an error (a wrapper on `dao.DB`'s `ConnPool` whose tx `Commit` commits and returns an error; GORM's `ConnPoolBeginner`/`TxCommitter`). Every single write outside a tx also commits through GORM's implicit transaction, so the wrapper is **armed only by an `After("gorm:update")` callback on `ingestion_task` that sees the COMPLETED update** and fires on the next commit, once (review F3); the retry finds COMPLETED | COMPLETED; exactly one backlog row | NEW |
| P6c | isu | sqlite scheduler, **unstamped and without a fork compile slot** (the `run_task_test.go` seeds through `handleAndExecute`); the same armed commit wrapper **panics** after the commit (the worker dies between the commit and the DONE branch); `settleMessage`'s recover ends it; a second delivery of the task. The recover's `discardForkCompileDetached` deletes a fork attempt's `NewIDs` even after a COMPLETED commit (pre-existing, RC-764): the cell must not run on a fork slot (review F2) | after the first delivery one backlog row and the task COMPLETED; the second delivery acks without a run; still one backlog row | RED (base enqueues after the settle: none) |
| N1 | isu | sqlite scheduler; (a) nothing staged; (b) staged with empty variants | COMPLETED; no kc row of the dataset; no backlog row | NEW |
| E1 | isu | sqlite scheduler; the kc table dropped before the run; staged event; (a) unstamped, (b) stamped (`newDoneGateFixture`) | `runTask` false; task RUNNING; no `ingestion_task` UPDATE issued (an `After("gorm:update")` recorder); `COMPLETE-ENQUEUE-FAILED` logged; staged event cleared; (b) `assertSlotsEmpty` (no stamp left; review F6) | NEW |
| P8a | isu | `x5NewRun` with the sqlite scheduler on its db and a recording queue; StaleIDs non-empty, the stale delete succeeds | backlog in queue order: `doc_completed` (variants, task types), `doc_deleted` (no variants, no task types), `doc_completed` (variants, task types); every notify the queue saw happened after the stale delete **and after the pair** (the recorder notes `r.deleteCount()` and the backlog row count at each notify: all deletes ≥ 1 and all backlog counts 3, at least one notify; review F4); staged event cleared | NEW |
| N2 | isu | as P8a (StaleIDs non-empty, the stale delete succeeds, the kc row present) but the run stages **no** compile event | no backlog row; the stale delete ran (review F8) | NEW |
| P8b | isu | as P8a, the stale delete fails | backlog `doc_completed` only; `STALE-DELETE-FAILED` logged; a notify after the delete attempt | NEW |
| P8c | isu | as P8a, empty `StaleIDs` | backlog `doc_completed` only | NEW |
| P8d | isu | as P8a, the kc row seeded failed (`state` failed, `claim_attempts` 3) | after the run the row is still failed with attempts 3; three backlog rows | NEW |
| P11 | isu | as P8a: (a) the pair's insert fails (a `Before("gorm:create")` callback on `knowledge_compile_docs_backlog` that errors once a flag is set; the test's `forkCompileDeleter` sets the flag); (b) the slot's lease context done before the DONE branch (the `STALE-DELETE-SKIPPED` path) | (a) `STALE-REPAIR-FAILED` logged, backlog `doc_completed` only, task COMPLETED, `runTask` true, one notify; (b) `STALE-DELETE-SKIPPED` logged, backlog `doc_completed` only, no panic | NEW |

| Cell | Key | Input | Expected | Label |
|---|---|---|---|---|
| P8e | kcu | consumer with the package's fake writer (the `rc672_u4b_test.go` / `rc653_u5_test.go` precedents): (a) one batch `C, D, C` of d1; (b) a processed `C` batch, then a `D, C` batch | d1 classified `replaced` in (a) and in (b)'s second batch: its structure contribution stripped, then merged | GUARD |
| P7 | si | MySQL (`mysqltest.Open`), the real scheduler (`SetScheduler(nil)`, `InitializePublisher(db, nil)`), the kc row ensured; a second connection holds the kc row (`SELECT … FOR UPDATE` in an open tx); the gate with the hook runs in a goroutine | `mysqltest.AwaitLockWait` sees the wait; while it waits, `performance_schema.data_locks` shows the completion's thread holding the `ingestion_task` row's X lock; the holder commits; the completion returns COMPLETED with one backlog row; no 1213 | NEW |

The cited tests (gate `CITED`, PASS by name): `su` `TestGateLockOrder`, `TestGateCompletesAtTheRunsGeneration`,
`TestIngestionTaskServiceMarkCompletedUpdatesTaskStatus`; `isu` G1-G4 above, `TestRunSlotsAreEmptyAfterEveryEnd`,
`TestStampedCompletionOfAMissingTaskRetries`, `TestCompleteTaskRetriesThenReturnsNotFound`,
`TestRC650X5P55_CompileAfterTheRun`, `TestRC650X5P59_DiscardAndStaleDelete`, `TestRC650X5P511_ClearSiteInventory`,
`TestRC650X10P105_EnqueueFailureFailsTheCompletion`; `si` the four `ingestion_task_gate_mysql_integration_test.go`
tests.

## Fixed command list

`S=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212`, `WT=/home/jo/rf/ragflow_go-u7`,
`EV=/home/jo/rf/ragflow-go-lab/build-wp17/u7b-evidence`, `G="bash $S/u7b_gate.sh"`, `B=<BASE in the gate>`.

| # | Command / action | Guard (stop when) |
|---|---|---|
| 1 | `bash $S/wt_setup.sh $WT $B $S/u7b_anchors.txt`; then the step-1 references (Code lookup rules) | no `DONE` line |
| 2 | Stubs: the new signatures with today's behaviour (the hook accepted and ignored, `after` a no-op, `deleteForkCompileStale` returning false, `enqueueStaleRepair` a no-op, `publishPendingCompileEvent` still called), the signature-only caller edits, then every cell. `$G unit su`, `$G unit isu`, `$G unit kcu`, `$G it si`: expect RED on P1, P2, P3, L1g, P6c, E1, P8a, P8d, P11 (its (a) half) and P7; the others (P4, P4c, P5, P6a, P6b, N1, N2, P8b, P8c, P8e) may pass on the stubs, because base behaviour satisfies them or they are GUARDs. Copy the FAIL lines | an existing test fails: fix (three cycles at most), then stop |
| 3 | The production change, the re-maps and the L18/L113 edits; then `$G go`, `$G unit` (all keys), `$G it` | any STOP: fix, rerun 3 |
| 4 | Commit, staged by name: "fix(ingest): RC-649 U7b the completion event in the completion transaction, and the stale repair pair". The body names the hook, `transitionTx`, `EnsureScheduled` before the tx, the pair and `staleRepairTimeout`, the deleted `publishPendingCompileEvent`, and the re-maps. Trailers below | the worktree is not clean after the commit |
| 5 | Write the mutants (table below; `git -C $WT diff > $EV/mutants/<id>.patch; git -C $WT checkout -- .`). `$G mutants` | SURVIVED or PARTIAL: strengthen the pin, amend, rerun 3-5 |
| 6 | Report | none |

Every commit ends with these trailers:

```
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_018hJjBY6qbskfo5SUtJFEh3
```

**Stop rule.**
- At most three fix-and-rerun cycles on one step; then stop and report in the fixed shape: UNIT, VERDICT, REASON,
  EVIDENCE (log lines), SCOPE.
- Never edit the gate script. Never merge or push.
- Never touch the main checkout, the production containers, the lab app containers or `localhost:6333`.
- `$G mutants` needs a clean HEAD; amending the U7b commit is allowed. The mutants subcommand runs
  `git clean -fq -- internal` after each patch, so every pin file must be committed first.
- A test that hangs (the one-connection DBs) is reported with the statement it waited on, not retried.

## Mutants (ids are the gate's `MUT_CELLS`; each must make every listed cell fail)

| id | Mutation | Cells |
|---|---|---|
| `su-u7b-gate-hook-dropped` | the gate never calls the hook | P1, L1g |
| `su-u7b-gate-hook-after-commit` | the gate calls the hook in its own `dao.DB` tx after the commit | P2 |
| `su-u7b-gate-error-swallowed` | the gate logs the hook's error and commits | P2 |
| `su-u7b-m2-hook-dropped` | `MarkCompleted` never calls the hook | P3, L1g |
| `su-u7b-m2-hook-outside-tx` | `MarkCompleted` runs `transition` (autocommit CAS), then the hook in its own tx | P3 |
| `su-u7b-hook-on-terminal` | the gate calls the hook on its terminal branch | P4 |
| `su-u7b-hook-without-cas` | `transitionTx` calls the hook also when `!updated` | P4c |
| `su-u7b-nil-after` | the terminal early returns return a nil `after` | P4 |
| `isu-u7b-hook-on-settle` | `settleToTerminal` enqueues the staged event | P5 |
| `isu-u7b-event-taken-first-try` | the hook takes (removes) the staged event when it runs | P6a |
| `isu-u7b-enqueue-on-retry-early-return` | `MarkCompleted` and the gate call the hook when the task is already COMPLETED | P6b |
| `isu-u7b-enqueue-after-commit` | the completion's C is enqueued in the DONE branch in its own tx (no hook) | P6c |
| `isu-u7b-unconditional-ensure` | `EnsureScheduled` runs whatever is staged | N1 |
| `isu-u7b-ensure-error-ignored` | the ensure error is logged and `completeTask` runs | E1 |
| `isu-u7b-notify-before-stale` | the completion's `after` runs right after `completeTask` | P8a |
| `isu-u7b-pair-dropped` | no `enqueueStaleRepair` call | P8a |
| `isu-u7b-notify-before-pair` | the completion's `after` runs between the stale delete and the pair | P8a |
| `isu-u7b-pair-without-event` | the pair is enqueued on `deleted` alone (variants nil when nothing is staged) | N2 |
| `isu-u7b-pair-after-failed-delete` | `deleteForkCompileStale` returns true after a failed delete | P8b |
| `isu-u7b-unconditional-pair` | the pair is enqueued whatever `deleted` is | P8c |
| `isu-u7b-pair-rearms` | the pair without `NoRearm` | P8d |
| `isu-u7b-pair-after-skip` | `deleteForkCompileStale` returns true when skipped | P11 |
| `isu-u7b-repair-failure-fails-run` | a pair failure makes `runTask` return false | P11 |
| `si-u7b-kc-before-task` | the gate calls the hook before the task's `FOR UPDATE` read | P7 |

## Scope

The gate's `ALLOW` list (`u7b_gate.sh`):
- production: `internal/service/ingestion_task_service.go`, `internal/ingestion/service/ingestion_service.go`,
  `internal/ingestion/service/fork_document.go`;
- new pin files: `internal/service/rc649_u7b_*_test.go`, `internal/ingestion/service/rc649_u7b_*_test.go`,
  `internal/ingestion/knowledge_compile/rc649_u7b_*_test.go`;
- re-maps: `internal/ingestion/service/rc650_x5_test.go`, `internal/ingestion/service/rc650_x10_test.go`;
- signature-only: `internal/service/ingestion_task_service_test.go`, `internal/service/ingestion_task_gate_test.go`,
  `internal/service/ingestion_task_gate_mysql_integration_test.go`, `internal/ingestion/task/pipeline_e2e_test.go`,
  `internal/ingestion/service/fork_done_gate_test.go`, `internal/ingestion/service/complete_task_not_found_test.go`.

One docs file changes as well: `docs/develop/go_lab_rebase_prompt.md` (§L18 and §L113 only); the gate's scope check
skips `docs/`. Every other file stays unchanged; a needed change elsewhere is a design change: stop and report it. The
regression keys run whole packages; a red test there is a STOP, not a fix.

## Report

- Fixed shape per failure.
- Otherwise: the commit id; the step-1 reference lists; the RED lines of step 2; the gate's `ok` lines of step 3,
  verbatim; the mutant table; "Brief challenges"; trial numbers (tool calls, wall time, pins and cells, mutants, STOPs).

## Dry run

Done (lead, session 15f) on `BASE` = `9fbe41cb2f`, `CHECK_NAMES=0`, evidence `build-wp17/u7b-dryrun/`:
- `go`: `ok step=touched none (dry run)`. The e2e compile was run by hand before the F5 fold: `ok
  ragflow/internal/ingestion/task [no tests to run]`.
- `unit su`: ok, cited PASS 3. `unit kcu`: ok. `it si`: ok, the four gate MySQL tests PASS, 12 SKIP.
- `unit isu`: package ok, 0 FAIL. The only miss is the cited `TestRC650X10P105_EnqueueFailureFailsTheCompletion`,
  the re-map's new name, which exists only after step 3. In step 2 a STOP naming only that test is expected: go on.

## Review record

Terra r1 (`audits/rc649_u7b_brief_review_terra_r1.md`), REWORK. Codex gpt-6.1-terra high, through the
`codex-code-reviewer` agent. The lead checked F2 and F6 against the code before folding:
- F1 (High): P6a's failure moved after the hook (the design's P6a input had the same gap).
- F2: P6c on a non-fork fixture; the recover's discard of a COMPLETED attempt's rows registered as RC-764.
- F3: the commit wrapper armed by the COMPLETED update only.
- F4: P8a checks the notify after the pair; mutant `isu-u7b-notify-before-pair`.
- F5: the gate's `go` runs the e2e compile also in the dry run.
- F6: the stamp is taken before the ensure; E1 stamped with `assertSlotsEmpty`.
- F7: `enqueueStaleRepair` in `fork_document.go`.
- F8: cell N2 and mutant `isu-u7b-pair-without-event`.
No round 2 (prose; the dry run and the implementer's step-2 RED lines are the next checks).
