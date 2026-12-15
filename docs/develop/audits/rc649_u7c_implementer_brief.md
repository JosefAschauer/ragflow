# RC-649 U7c implementer brief (lead, 2026-12-15, session 15g): the status event in the status transaction, and the revert

This brief covers unit **U7c** of `audits/rc649_u7_enumeration_20261215.md` §4: design B3 (members M3, M4 and M5) and
the B7 pins T1-T4d, T3m, T4m, T5, T6 and T7 of `audits/rc649_u7_design_20261214.md` (B3 `:301-352`, B5 `:392-407`, B7
`:427-488`). **The design is the specification.** This brief adds the hard facts, the placement choices, the cells and
the commands. U7c calls U7a's seam (`EnqueueTx`, `EnqueueOptions{OnlyIfScheduled}`) and needs U7e1's `locktest.rank`
entry for its lock-order cell. It reads nothing of U7b.

The work runs under the scripted-steps workflow. Run the fixed command list in order. Each gate command prints `ok`
lines or one `STOP step=<name>: <reason>` with a log path. Go back to reasoning only after a STOP, and then open only
the log it names.

**Challenge the brief.** Say so under "Brief challenges" in two cases:
- a hard fact below does not match the code;
- a prescribed assertion would still let a plausible wrong implementation pass.

Fix it if the fix stays inside SCOPE. Otherwise stop and report it. An empty section is a valid answer.

**Code lookup rules.**
- CodeGraph first: run `codegraph explore/node/callers/impact` in the worktree, which is indexed.
- Serena `find_referencing_symbols` for callbacks and method values.
  - **Implementation step 1:** run it on `DocumentService.revertStatusToggle`, `DocumentService.updateDocumentStatusOnly`,
    `DocumentService.publishKnowledgeCompileStatusChange`, `DocumentService.publishRevertedStatus`,
    `DocumentService.publishKnowledgeCompileStatusEvent`, `knowledge_compile.PublishEnabled` and
    `knowledge_compile.PublishDisabled`. List every caller in the report.
  - Without the Serena tool, say so and give the CodeGraph list; the lead runs Serena at the re-check.
- Grep and Read for literals.

## Hard facts (verified by the lead on `9fbe41cb2f`; U7b touches none of the files below)

- **Worktree.** `/home/jo/rf/ragflow_go-u7`, branch `rc649/u7`.
  - Base: **`39d1fa0c27`**, U7b reviewed (Astra r1 ACCEPT) with its F2 test fold on top.
  - RC-767 (Astra r1 F1): a cause transaction that waits on the kc row holds its own earlier rows for that long.
    U7c's cause transactions have the same shape (kc last), so it is a known residual here and not a finding. It
    binds the U7 deploy checklist, not this unit.
  - The worktree is CodeGraph-indexed and not bind-mounted.
  - It has untracked `.codegraph/` and `.serena/`: stage by name, never `git add -A`.
  - U7c ends at **one commit** on `rc649/u7`.
- **The seam (U7a).** `EnqueueTx(tx, tenantID, datasetID, entries, opts) (after func(), err error)`
  (`kc/event.go:217`).
  - With no publisher installed it is a no-op. A publisher without the `txEnqueuer` role is an **error**, not a
    no-op (`:221-224`). `after` is never nil.
  - `mysqlScheduler.EnqueueTx` (`kc/scheduler.go:412`) runs only on `tx`: `FOR UPDATE` on the kc row, then
    `appendLocked`. A missing row with `OnlyIfScheduled` is a no-op: it creates nothing and appends nothing.
  - `FakeScheduler.EnqueueTx` (`:1105`) ignores `tx` and records at once: it records even when the caller's tx then
    rolls back. A pin about rollback therefore uses the sqlite scheduler, never the fake.
  - `BacklogEntry` (`kc/scheduler.go:110`). The event types are `EventTypeEnabled` and `EventTypeDisabled`
    (`kc/event.go:52-53`); status `0` maps to disabled and any other status to enabled (today's
    `knowledge_compile_status.go:56-60`).
- **Astra F1 on U7a, probed** (lab MySQL, `u7a_p7d_probe.sh gap`): a tx whose `FOR UPDATE` misses a kc row holds the gap
  until it commits. Binding:
  - **one short status transaction per document** in the batch toggle; never one tx over the batch;
  - nothing else inside it but the status `UpdateByID` and the enqueue;
  - U7c never calls `EnsureScheduled` (design B3: the toggle never creates the row).
- **The toggle today (`internal/service/document/document_dataset_update.go`).**
  - `BatchUpdateDocumentStatus` (`:41`) loops over the documents.
  - Status write: `documentDAO.UpdateByID(ctx, dao.DB, …)` (`:125`, autocommit; `dao/document.go:87` takes a
    `*gorm.DB`, so `tx` fits).
  - With `ChunkNum > 0`:
    - nil engine → revert (`:134`, `false, false`);
    - text availability (`:141`), failing → revert (`:144`, `true, false`);
    - vision availability (`:163`), failing → revert (`:165`, `true, true`).
  - Then `publishKnowledgeCompileStatusChange` (`:177`): a compile-store lookup
    (`documentKnowledgeCompileTypes`), no event when it finds no product or fails, else `PublishEnabled/Disabled`,
    whose `publishEntry` **creates** a missing kc row.
  - `RecordDocumentStatusChangesEE` (`:191`) runs after the loop. It is a community no-op stub (`stub.go:162`) and
    unchanged.
- **The single toggle** `updateDocumentStatusOnly` (`document_parse.go:1165`):
  - equal-status early return;
  - `UpdateByID(dao.DB)` (`:1175`);
  - with an engine: text (`:1180`), then vision (`:1187`), each failing into a revert;
  - then the publish (`:1196`).
  - Callers: `UpdateDatasetDocument` (`document_dataset_update.go:559`) and `UpdateForkDocument`
    (`fork_document_update.go:210`, under the reset's leased context).
  - Tests: `document_vision_status_test.go:261,283,295,363,501` and `rc653_u5_status_test.go:120`.
- **The revert today** `revertStatusToggle` (`:228`):
  - one `restoreCtx` (`statusRevertTimeout`, 30 s, `:205`; `context.WithoutCancel`) for the SQL restore (`:232-234`,
    `WHERE id = ? AND status = <new>`) and the store restores;
  - `res.Error` → `publishRevertedStatus` with the **new** status (`:239`), then return the error;
  - `RowsAffected == 0` → nil;
  - nil engine → nil, no event (`:245`);
  - store restores, then `publishRevertedStatus(previous)` (`:264`).
  - `publishRevertedStatus` (`:283`) and `statusRevertPublishTimeout` (15 s, `:206`) go.
- **Helpers that go and helpers that stay.**
  - `publishKnowledgeCompileStatusChange` (`knowledge_compile_status.go:37`; callers `:177` and `:1196` only) and
    `publishKnowledgeCompileStatusEvent` (`:54`; callers `:47` and `:289` only) are deleted.
  - `knowledge_compile.PublishEnabled` / `PublishDisabled` (`kc/event.go:140,150`) have no other caller in the tree,
    tests included. They are deleted (AGENTS.md: no exported API without a current caller). The enterprise status
    restore moves to `EnqueueTx` by contract (L27 note below).
  - `documentKnowledgeCompileTypes` (`:67`) **stays**. Its other callers are `document_crud.go:402,454`,
    `document_parse.go:572` and `document_test.go:3938,3994`. The `compile_sites.tsv:145` row is unchanged.
- **Publisher installers that reach a toggle** (lead sweep: every test file that installs a publisher, crossed with
  every test file that calls a toggle):
  - `rc653_u5_status_test.go` and `rc653_u5_timeout_test.go` (the S10 family) install `rc653Publisher`
    (`rc653_u5_status_test.go:39`). It embeds `FakeScheduler` and overrides `Publish`. The promoted `EnqueueTx`
    would bypass its override: **re-mapped** (below).
  - `rc650_x7_test.go` installs `rc649Publisher` (`wrapX7`, `:262-267`; the type is at `rc649_cleanup_test.go:190`).
    It has `Publish` only. Under U7c, three x7 tests run toggles: `P78f` (`:659`), `P710p` (`:720`, expects success)
    and `P711t` (`:768`). Without the role their toggles fail on the role error. **Re-mapped** (below).
  - No other test file installs a publisher and toggles: the handler tests and the fork-update tests run with no
    publisher, so `EnqueueTx` is a no-op for them.
  - Only the rc653 tests assert status events. The other `publish doc_…` assertions in `rc649_cleanup_test.go` and
    `rc650_x7_test.go` are `doc_deleted` (M6, U7d).
- **The document package's test DB is not one connection.** `setupServiceTestDB` (`document_test.go:561`) opens a
  `cache=shared` in-memory database with the default pool. A `dao.DB` use inside the status tx does not hang as on
  the ingestion fixtures, but it is still wrong. On shared-cache sqlite a second connection that touches a table the tx
  wrote gets a lock error (not probed). Only `tx` goes inside the closures.
- **The sqlite scheduler on the document DB.** `EnqueueTx` runs on the caller's `tx`, so the kc tables must be **in the
  document DB itself**. The N1b precedent (`rc649_notify_test.go:41-67`) uses a separate scheduler DB and does not fit
  here. A cell that needs the scheduler does this on the seeded `dao.DB`:
  1. `AutoMigrate(&entity.KnowledgeCompileDataset{}, &entity.KnowledgeCompileBacklog{}, &entity.KnowledgeCompileInflight{})`;
  2. `knowledge_compile.SetScheduler(nil)`, then `knowledge_compile.InitializePublisher(dao.DB, q)`;
  3. restore the previous publisher in `t.Cleanup`;
  4. for a scheduled dataset, `knowledge_compile.EnsureScheduled(ctx, "tenant-1", "kb-1")` **before** the toggle.

  With `q == nil` the notify does nothing. A cell that observes the notify passes a recording `engine.MessageQueue`
  (the `failingNotifyQueue` precedent, `rc649_notify_test.go:19-27`).
- **Seeds.** `seedVisionStatusDoc(t, forkProfile)` (`document_vision_status_test.go:75`) seeds `kb-1` and `doc-1`
  (`chunk_num` 7) on a fresh `dao.DB`. The store doubles: `newVisionStatusEngine` (`:42`), `failingTextEngine`
  (`:430`), `visionRecorder` (`:28`). `rc653Seed` (`rc653_u5_status_test.go:87`) sets the start status.
- **Lock order.** `locktest.rank` (`dao/locktest/locktest.go:25-33`) ranks `document` 0 and `knowledge_compile_docs` 7.
  The status tx and the restore tx touch `document`, then `knowledge_compile_docs`.
- **MySQL tier.**
  - The document package's MySQL tests open through `mysqltest.Open` (`mysqltest.go:27`); precedent
    `lock_order_mysql_integration_test.go`.
  - `mysqltest.AwaitLockWait` (`:97`) and `DumpLockState` (`:140`) exist.
  - The `it` runner runs the whole package with tag `integration`. The qdrant-backed files in it skip without their
    env (the dry run confirms).
- **Consumer.** U7c changes no consumer code.
  - T5's harness is `newRC653Harness(t, products...)` (`kc/rc653_u5_test.go:47`), with `rc653Event` (`:117`).
  - T6 is the existing `TestRC653S8_StatusEventsReconcileOnQdrant` (`kc/rc653_u5_qdrant_integration_test.go:105`):
    opposite events, final status decides. It is a GUARD on unchanged code. The gate does not run it: the lead runs it
    once at the U7 merge on the qdrant runner.
- **Prose.** Two sections of `docs/develop/go_lab_rebase_prompt.md` change:
  - §L27's recorded deviation (`:1880-1895`): "No compile-status event is published for a failed toggle …" is stale.
  - §L18's lock-order writer list (`:948-968`) has no status-toggle writer.

## Prescribed change

1. **The status transaction** (new, `document_dataset_update.go`):
   `s.writeStatusTx(ctx context.Context, tenantID, datasetID, documentID, status string) (after func(), err error)`.
   - One `dao.DB.WithContext(ctx).Transaction`: `s.documentDAO.UpdateByID(ctx, tx, documentID, {"status": status})`,
     then `knowledge_compile.EnqueueTx(tx, tenantID, datasetID, []knowledge_compile.BacklogEntry{{DocID: documentID,
     EventType: <enabled|disabled by status>}}, knowledge_compile.EnqueueOptions{OnlyIfScheduled: true})`.
   - Variants and task types are nil (design B3: a status winner loads every product).
   - An enqueue error is wrapped as `STATUS-ENQUEUE-FAILED: %w` and rolls the tx back. An `UpdateByID` error is
     returned as is.
   - `after` is never nil: a no-op on every error.
   - One helper maps status to event type: `statusEventType(status int) knowledge_compile.EventType`.
2. **Batch toggle.**
   - `:125` becomes `after, err := s.writeStatusTx(ctx, kb.TenantID, doc.KbID, docID, status)`. The error branch is
     unchanged: `"Database error (Document update): " + err`, `hasError`, `continue`, no store write.
   - Every exit of the iteration after a committed status runs `after()` **once, last**: after the store writes, and
     on the revert branches after `revertStatusToggle` returned. This covers the nil-engine, text and vision branches
     and success.
   - Delete the publish at `:177` and its comment block `:173-176`. Keep the comment's point that no Wiki recompile is
     scheduled, moved to `writeStatusTx`'s doc comment.
3. **Single toggle.** `:1175` becomes `writeStatusTx` on the same `ctx`. The returned error keeps its
   `database error (Document update): %w` wrapping. `after()` runs once, after the store writes or after the revert, on
   every exit after the commit. Delete the publish at `:1196` and its comment.
4. **Revert** (`revertStatusToggle`, same signature, design B3 r1 shape):
   1. **Restore tx.** `rctx := context.WithTimeout(context.WithoutCancel(ctx), statusRevertTimeout)`. One
      `dao.DB.WithContext(rctx).Transaction`: the conditional restore on `tx` (today's `Where … Updates`). When
      `RowsAffected > 0`, `EnqueueTx(tx, …, [{doc, statusEventType(statusInt(previousStatus))}],
      {OnlyIfScheduled: true})`. The tx returns the rows count and the enqueue's `after`.
   2. **Fallback** when the restore tx returned an error: the conditional restore alone, autocommit
      (`dao.DB.WithContext(fctx)`), on a fresh `fctx` bounded by `statusRevertTimeout`. No kc access.
   3. **Both failed:** log as today, return `status restore failed (the document stays at status <new>): <errors
      joined>`. No event, no store restore.
   4. **`RowsAffected == 0`** (either form): return nil. No event, no store restore.
   5. **Store restores** (only with `s.docEngine != nil`, `textWritten` / `visionWritten` as today) on a fresh
      `sctx` bounded by `statusRevertTimeout`. The nil-engine early return goes: the restore tx's event is the
      revert's event whatever the engine.
   6. **Fallback event**, only when the fallback restored a row, after step 5: a best-effort
      `dao.DB.WithContext(ectx).Transaction` whose only statement group is the same `EnqueueTx` (`OnlyIfScheduled`).
      `ectx` is bounded by `statusRevertEventTimeout` (new variable, 10 s), detached. On error, Warn
      `REVERT-EVENT-FAILED` with `document_id` and the error, and go on: the revert's own result is unchanged.
   7. The `after` of step 1 or step 6 runs last, after the store restores.
   8. Return `errors.Join(store failures...)` as today.
   - Delete `publishRevertedStatus`, `statusRevertPublishTimeout`, `publishKnowledgeCompileStatusChange` and
     `publishKnowledgeCompileStatusEvent`; also delete `PublishEnabled` and `PublishDisabled` in `kc/event.go`.
     `knowledge_compile_status.go` keeps `documentKnowledgeCompileTypes` and its imports.
   - The `var` block holds `statusRevertTimeout` and `statusRevertEventTimeout`. Its comment says each step has its
     own bound (restore tx, fallback, store restores: `statusRevertTimeout` each; fallback event:
     `statusRevertEventTimeout`).
   - The doc comment of `revertStatusToggle` is rewritten to the steps above; drop the "every exit publishes one
     corrective event" paragraph.
5. **Re-maps.**
   - **`rc653_u5_status_test.go`, `rc653_u5_timeout_test.go` (S10 family).**
     - Delete `rc653Publish`, `rc653Publisher`, `installRC653Publisher`, `rc653WantOne` and `rc653WantNone`.
     - Add `installRC653Scheduler(t)`, the sqlite scheduler on the seeded `dao.DB` with `kb-1` ensured, and
       `rc653Backlog(t) []string`, the backlog rows of `doc-1` as `event_type` in queue order, each asserted to carry
       nil variants and nil task types.
     - Expected backlogs (the toggle's own event `wasNew` is now committed with the toggle):

       | Test | Expected backlog | Other expected |
       |---|---|---|
       | S10 text / vision | `[wasNew, restored]` | |
       | S10 `concurrent_status` | `[wasNew]` | |
       | S10 `nil_engine_batch` | `[wasNew, restored]` | the nil-engine special case is gone |
       | S10c | `[wasNew, restored]` | |
       | S10d | `[wasNew, restored]` | the restore error text |
       | S10e | `[wasNew, restored]` | `restoreExpired` true: the store restore expires on its own bound, and the event is already in the backlog |

     - S10f **flips**. Rename it `TestRC653S10f_BothRestoresFailLeaveNoRevertEvent`: the dropped `document` table fails
       the restore tx and the fallback. Expected: the backlog is `[wasNew]` and the error contains `status restore
       failed`.
     - **S10g is deleted.** Its input (a failing publisher) now fails the toggle itself: T2.
     - Update the file's header comment.
   - **`rc649_cleanup_test.go`: `rc649Publisher`** gains the role, a method pair beside `Publish`:
     - `EnqueueTx(_ *gorm.DB, _, _ string, entries []knowledge_compile.BacklogEntry, _ knowledge_compile.EnqueueOptions) (func(), error)`
       appends `"enqueue " + <event type>` to the shared log for each entry. With `p.err` set it returns that error;
       otherwise it records `docID/eventType/variants` in `p.events`. The returned func is a no-op.
     - `EnsureScheduled(context.Context, string, string) error` returns nil.
     - Nothing else in that file changes.
     - The x7 toggle tests keep their assertions, which filter the log by prefix. Check that each passes. A test that
       compares the **whole** log and now sees an `enqueue` line is a STOP: report it, do not widen.
6. **L27 / L18** (`go_lab_rebase_prompt.md`):
   - L27, the recorded deviation: replace "No compile-status event is published for a failed toggle, as on the
     text-failure branch." with:

     > The toggle's status event commits with the status (RC-649 U7c, `EnqueueTx`, `OnlyIfScheduled`). A reverted
     > toggle's restore commits the previous status's event in the same tx; when that tx fails, an autocommit
     > fallback restores the status and a best-effort event follows the store restores (`REVERT-EVENT-FAILED`).
     > Every restore step has its own `statusRevertTimeout` bound.

     Replace "It runs on `context.WithoutCancel` bounded to 30s" with "It runs on `context.WithoutCancel`, each step
     bounded".
   - Add one sentence for the enterprise build:

     > The enterprise status restore writes `document.status` and must enqueue its status events with `EnqueueTx` in
     > that transaction; `PublishEnabled`/`PublishDisabled` are gone (RC-649 U7c).
   - L18, the writer list: after the `InsertDocument` entry, add:

     > the status toggle (`writeStatusTx`, one transaction per document) and its revert's restore transaction: the
     > document row, then the `knowledge_compile_docs` row (RC-649 U7c)

     Add `TestRC649U7cL1t*` to the pinning list.

## Cells (one pin per cell; test names `TestRC649U7c<cell>_<Words>`)

Files: `internal/service/document/rc649_u7c_toggle_test.go` (key `du`),
`internal/service/document/rc649_u7c_toggle_mysql_integration_test.go` (`di`, `//go:build integration`),
`internal/ingestion/knowledge_compile/rc649_u7c_status_test.go` (`kcu`).

**`du` fixture:**
- `rc653Seed` / `seedVisionStatusDoc(t, true)` plus the sqlite scheduler (hard facts) on the seeded `dao.DB`;
- `kb-1` ensured unless the cell says "unscheduled";
- each cell names its toggle path: `batch` = `BatchUpdateDocumentStatus`, `single` = `updateDocumentStatusOnly`;
- for the revert cells, the call is `revertStatusToggle` directly, on a document whose status the test set to the new
  status first, with an empty backlog;
- the store doubles are the existing ones; a cell that needs an observation adds a thin wrapper type in its own file.

| Cell | Key | Input | Expected | Label |
|---|---|---|---|---|
| T1 | du | batch and single (subtests), `1→0` and `0→1`; the store double records `rc653Backlog` length at its first text write | status written; backlog exactly `[wasNew]`, nil variants; the store write saw 1 row | RED (base: no product, no event) |
| T2 | du | (a) single, the backlog insert fails (a `Before("gorm:create")` callback on `knowledge_compile_docs_backlog` returning an error); (b) batch of `doc-1`, `doc-2` (both in `kb-1`) with the callback failing only the **second** insert | (a) error contains `STATUS-ENQUEUE-FAILED`; status unchanged; backlog empty; no store write. (b) `doc-1` toggled with one event; `doc-2` unchanged, its result error contains `STATUS-ENQUEUE-FAILED`, partial-failure code, no store write for `doc-2`; a `locktest.Record` on `dao.DB` shows two separate transactions each `document, knowledge_compile_docs` (an outer tx with a savepoint per document fails; review F3). Never read through a second connection inside the failing insert: the shared-cache table lock fails it even on correct code | RED |
| T3 | du | **unscheduled** dataset; `doc-1` with `chunk_num` 0 (batch) and a doc engine whose compile lookup finds a compiled row of `doc-1` (the `rerunDeleteDocEngine` precedent, `rc649_notify_test.go:74`) | status written; no backlog row; **no** kc dataset row created | RED (base finds the product, publishes, `publishEntry` creates the row; the step-2 RED line is the fixture's proof) |
| L1t | du | `locktest.Record` on `dao.DB`; (a) batch toggle; (b) single toggle; (c) `revertStatusToggle` restore tx | each: `AssertSequence(t, "document", "knowledge_compile_docs")` | NEW |
| T4a | du | `revertStatusToggle` direct, `RowsAffected > 0`, `textWritten`; the text double records the backlog length at its restore write | backlog exactly `[restored]`; the restore write saw 1 row; status restored; returns nil | RED (base: event after the store restores) |
| T4b | du | `revertStatusToggle` direct, the status already changed by another request (`'2'`) | no backlog row; no store restore; status `'2'`; nil | GUARD |
| T4b2 | du | the restore tx fails once (one-shot backlog-insert error), and the status changes to `'2'` before the fallback runs (a `Before("gorm:update")` callback on `document`, armed after the first failure, that writes `'2'` on a new session before the fallback's statement; the callback disarms itself and writes with `Exec`; if shared-cache sqlite refuses it, stop and report: the lead moves the cell, since the gate fixes it in `du`; review F4) | no backlog row; no store restore; status `'2'`; nil | NEW |
| T4c | du | the restore tx fails once (one-shot backlog-insert error); everything else succeeds; the text double records the backlog length at its restore write | status restored (fallback); the store restore ran and saw 0 rows; backlog then exactly `[restored]`; nil | NEW |
| T4c2 | du | T4c with the backlog insert failing on every try | `REVERT-EVENT-FAILED` logged naming `doc-1`; status and the text store restored; backlog empty; nil | NEW |
| T4d | du | both restore forms fail (a `Before("gorm:update")` callback on `document` erroring while armed) | error contains `status restore failed`; status stays new; no backlog row; no store restore | RED (base publishes the new status on `res.Error`) |
| T7 | du | the sqlite scheduler with a recording queue `q` whose `PublishKnowledgeCompile` notes the store doubles' write count; (a) a successful batch toggle; (b) a single toggle whose text write fails (revert with `textWritten`) | exactly 1 notify in (a) and exactly 2 in (b) (the revert's, then the toggle's; review F2); at every notify the store writes of the toggle (a) or of the toggle and the restore (b) have all happened | NEW |
| T5 | kcu | `newRC653Harness(t)` with **no** products; `d1` at status `"1"`; one `doc_enabled` batch for `d1` | `process` nil (batch acked); `d1` not merged; the harness's store empty | GUARD |
| T3m | di | MySQL (`mysqltest.Open`), the real scheduler on that DB (`SetScheduler(nil)`, `InitializePublisher(db, nil)`), document `doc-1` of `kb-1` at status 1 with `chunk_num` 0 and no doc engine (with `chunk_num > 0` the nil-engine revert would add a `doc_enabled` row; review F5), **no** kc row. (i) A "completion" (`EnsureScheduled`, then one tx with `EnqueueTx` of `doc_completed`) commits first; then the batch toggle to 0. (ii) The toggle runs in a goroutine and is held inside its tx after the kc `FOR UPDATE` (an `After("gorm:query")` callback on `knowledge_compile_docs` that blocks on a channel); the completion's `EnsureScheduled` runs in another goroutine; `mysqltest.AwaitLockWait` sees it wait; the toggle is released and commits; the completion then commits its event | (i) backlog `[doc_completed, doc_disabled]`; (ii) the ensure waited; backlog `[doc_completed]` only (no status event: the toggle's missing-row read appended nothing); document status 0; no 1213 | NEW |
| T4m | di | MySQL as T3m, `kb-1` ensured; `statusRevertTimeout` and `statusRevertEventTimeout` set to 2 s. Single toggle 1→0 whose text write fails; inside that failing write, a second connection takes the kc row (`SELECT … FOR UPDATE` in an open tx) and holds it; the holder commits when the **fallback** starts (a `Before("gorm:update")` callback on `document`, armed after the restore tx failed). Reason (review F1): at the bound go-sql-driver closes the socket without `KILL QUERY`, so the dead restore tx keeps its `document` row lock until its kc wait ends; releasing at the store restore would starve the fallback | the restore tx fails at its bound; the fallback restores the status to 1; the text store restored; backlog `[doc_disabled, doc_enabled]` (the toggle's, then the best-effort event); no 1213 | NEW |

T6 is `TestRC653S8_StatusEventsReconcileOnQdrant` (GUARD, unchanged code). It is not run in this unit's gate; see the
hard facts.

The cited tests (gate `CITED`, PASS by name):
- `du`:
  - `TestRC653S10_RevertPublishesCorrectiveEvent`, `TestRC653S10c_EngineFailsAfterCommit`,
    `TestRC653S10d_RestoreFailsToo`, `TestRC653S10e_RestoreContextExpired`,
    `TestRC653S10f_BothRestoresFailLeaveNoRevertEvent`;
  - `TestRC650X7P78f_RevertRestoresBothStores`, `TestRC650X7P710p_OneStorePerPassOnASingleEngine`,
    `TestRC650X7P711t_ToggleReportsAFailedStoreSet`;
  - `TestDocumentStatusToggleMirrorsToVisionPoints`, `TestDocumentStatusToggleSkipsVisionForPlainDatasets`,
    `TestRC649N1bClearParseResultsSucceedsWhenOnlyNotifyFails`.
- `kcu`: `TestRC653S1_EnabledWinnerReadsDisabled`, `TestRC653S2_DisabledWinnerReadsEnabled`,
  `TestRC653S13_EnabledWinnerRoutesAllProducts`.

## Fixed command list

`S=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212`, `WT=/home/jo/rf/ragflow_go-u7`,
`EV=/home/jo/rf/ragflow-go-lab/build-wp17/u7c-evidence`, `G="bash $S/u7c_gate.sh"`, `B=<BASE in the gate>`.

| # | Command / action | Guard (stop when) |
|---|---|---|
| 1 | `bash $S/wt_setup.sh $WT $B $S/u7c_anchors.txt`; then the step-1 references (Code lookup rules) | no `DONE` line |
| 2 | Stubs: `writeStatusTx` and `statusEventType` with today's behaviour (the `UpdateByID` on `dao.DB`, no enqueue, a no-op `after`), `statusRevertEventTimeout` declared, the `rc649Publisher` role, then every cell and the re-mapped S10 tests. Run `$G unit du`, `$G unit kcu`, `$G it di` and copy the FAIL lines. RED is expected on T1, T2, T3, L1t, T4a, T4c, T4c2, T4d, T7, T3m and T4m, and on the re-mapped S10, S10c, S10d, S10e and S10f. T4b, T4b2 and T5 may pass. A STOP naming only the renamed `TestRC653S10f_…` as missing, or only the expected REDs, is expected: go on | an existing (non-re-mapped) test fails: fix (three cycles at most), then stop |
| 3 | The production change, the deletions and the L27/L18 edits; then `$G go`, `$G unit` (all keys), `$G it` | any STOP: fix, rerun 3 |
| 4 | Commit, staged by name, with the subject "fix(document): RC-649 U7c the status event in the status transaction, and the revert". The body names `writeStatusTx`, the per-document tx, `OnlyIfScheduled` in place of the compile-store lookup, the revert's four steps and `statusRevertEventTimeout`, the deleted publishers (`PublishEnabled`/`PublishDisabled` included), and the re-maps. Trailers below | the worktree is not clean after the commit |
| 5 | Write the mutants (table below; `git -C $WT diff > $EV/mutants/<id>.patch; git -C $WT checkout -- .`). `$G mutants` | SURVIVED or PARTIAL: strengthen the pin, amend, rerun 3-5 |
| 6 | Report | none |

Every commit ends with these trailers:

```
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_018hJjBY6qbskfo5SUtJFEh3
```

**Stop rule.**
- At most three fix-and-rerun cycles on one step. Then stop and report in the fixed shape: UNIT, VERDICT, REASON,
  EVIDENCE (log lines), SCOPE.
- Never edit the gate script. Never merge or push.
- Never touch the main checkout, the production containers, the lab app containers or `localhost:6333`.
- `$G mutants` needs a clean HEAD; amending the U7c commit is allowed. The mutants subcommand runs
  `git clean -fq -- internal` after each patch, so commit every pin file first.
- A test that hangs or deadlocks is reported with the statement it waited on, not retried.

## Mutants (ids are the gate's `MUT_CELLS`; each must make every listed cell fail)

| id | Mutation | Cells |
|---|---|---|
| `du-u7c-enqueue-after-commit` | `writeStatusTx` enqueues in its own tx after the status commit | T2 |
| `du-u7c-enqueue-after-stores` | the toggle's event is enqueued after the store writes (own tx), as base did | T1 |
| `du-u7c-enqueue-error-swallowed` | `writeStatusTx` logs the enqueue error and commits | T2 |
| `du-u7c-batch-one-tx` | the batch runs every document's status write and enqueue in one tx | T2 |
| `du-u7c-row-created` | `writeStatusTx` calls `EnsureScheduled` first and enqueues without `OnlyIfScheduled` | T3 |
| `du-u7c-kc-before-document` | `writeStatusTx` enqueues before the `UpdateByID` | L1t |
| `du-u7c-notify-at-commit` | the toggle's `after()` runs right after `writeStatusTx` returned | T7 |
| `du-u7c-revert-notify-before-stores` | the revert's `after()` runs right after the restore tx | T7 |
| `du-u7c-revert-event-outside-tx` | the restore tx restores only; the event goes in its own tx after the store restores | T4a |
| `du-u7c-revert-event-on-zero-rows` | the restore tx enqueues also when `RowsAffected == 0` | T4b |
| `du-u7c-fallback-event-on-zero-rows` | the fallback event runs also when the fallback restored no row | T4b2 |
| `du-u7c-no-fallback` | a failed restore tx returns its error with no fallback | T4c |
| `du-u7c-fallback-event-before-stores` | the fallback event runs before the store restores | T4c |
| `du-u7c-stores-skipped-on-event-failure` | the fallback event runs first, and its failure returns before the store restores | T4c2 |
| `du-u7c-event-on-both-failed` | both restore forms failed: enqueue the new status's event best effort | T4d |
| `di-u7c-toggle-read-without-lock` | `mysqlScheduler.EnqueueTx` reads the kc row without `FOR UPDATE` (no gap lock on a miss) | T3m |
| `di-u7c-shared-restore-ctx` | the fallback and the store restores reuse the restore tx's context | T4m |

## Scope

The gate's `ALLOW` list (`u7c_gate.sh`):
- production:
  - `internal/service/document/document_dataset_update.go`
  - `internal/service/document/document_parse.go`
  - `internal/service/document/knowledge_compile_status.go`
  - `internal/ingestion/knowledge_compile/event.go` (the two deletions only)
- new pin files:
  - `internal/service/document/rc649_u7c_*_test.go`
  - `internal/ingestion/knowledge_compile/rc649_u7c_*_test.go`
- re-maps:
  - `internal/service/document/rc653_u5_status_test.go`
  - `internal/service/document/rc653_u5_timeout_test.go`
  - `internal/service/document/rc649_cleanup_test.go` (`rc649Publisher` only)

One docs file changes as well: `docs/develop/go_lab_rebase_prompt.md` (§L27 and §L18 only). The gate's scope check
skips `docs/`. Every other file stays unchanged; a needed change elsewhere is a design change, so stop and report it.
The regression keys run whole packages; a red test there is a STOP, not a fix.

## Report

- A failure goes in the fixed shape.
- Otherwise report:
  - the commit id;
  - the step-1 reference lists;
  - the RED lines of step 2;
  - the gate's `ok` lines of step 3, verbatim;
  - the mutant table;
  - "Brief challenges";
  - trial numbers: tool calls, wall time, pins and cells, mutants, STOPs.

## Dry run

To do by the lead once U7b is committed. Set `BASE`, run `CHECK_NAMES=0` on `go`, `unit du`, `unit kcu` and `it di`,
and record the result here. Expected: the cited `TestRC653S10f_BothRestoresFailLeaveNoRevertEvent` is missing (the
re-map's new name); everything else is ok.

**Result (lead, 2026-12-15, `build-wp17/u7c-dryrun/dryrun.out`, base `39d1fa0c27`):**
- `wt_setup.sh`: clean; fast-forwarded to `39d1fa0c27`; codegraph synced; anchors 57/57.
- `go`: ok (touched none).
- `unit du`: package ok, fail 0; **the only miss is the expected `TestRC653S10f_BothRestoresFailLeaveNoRevertEvent`**.
- `unit kcu`: ok, 3 cited PASS.
- `it di`: ok, 19 SKIP, none of them a cell or a cited test.

As expected.

## Review record

Terra r1 (`audits/rc649_u7c_brief_review_terra_r1.md`), REWORK. Codex gpt-6.1-terra high, through the
`codex-code-reviewer` agent, which checked each finding against `9fbe41cb2f`. All folded by the lead:
- F1 (High, SUSPECTED): T4m's holder now releases when the fallback starts, not at the store restore.
- F2: T7 counts the notifies exactly.
- F3: T2(b) pins two separate transactions with `locktest`.
- F4: T4b2 cannot move to `di` on its own; stop and report instead.
- F5: T3m seeds `chunk_num` 0 with no engine.
Q2 (installer sweep), Q3 (deletions, revert steps) and Q4 (gate vs brief) were clean. No round 2: this is prose, and
the dry run and the step-2 RED lines are the next checks.
