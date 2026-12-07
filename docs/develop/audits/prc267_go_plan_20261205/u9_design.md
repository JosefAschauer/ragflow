# U9 design: DONE gate, RC-544 record guard (P-RC267, lab Go)

Lead-written 2026-12-07 on `prc267/go` at `1001a4d0b`, worktree `/home/jo/rf/ragflow_go-prc267u0`. Inputs:
PLAN D7 and the U9 rows (`PLAN.md` §2 D7, §3 U9, §4 U9), the enumeration `u9_enum.md` (its "Review r1 corrections"
section wins over its body) and register RC-544/RC-545. Status: **r2b, review closed** (two rounds, the cap). Neon r1
(REVISE, F1-F6) applied, each marked "(neon r1 Fn)". Neon r2 (APPROVE WITH CHANGES, F1-F4) applied in r2b, each
marked "(neon r2 Fn)". r2b's own edits are unreviewed (§10).

This design changes PLAN D7 in C1-C5 (§2). It changes no other decision.

## 0. Hard facts (lead-read this session unless marked)

- **Completion path.** `runTask` (`internal/ingestion/service/ingestion_service.go:913`) calls `runDocumentTask`
  (`:944`) and then `completeTask(ctx, taskID)` (`:981`). `completeTask` wraps `completeOrSettle` in
  `backoff.Retry(…, WithMaxTries(3))` (`:1014-1019`). `completeOrSettle` calls `MarkCompleted` and, on a terminal
  transition error, `settleToTerminal`, which moves STOPPING to STOPPED and returns nil for any terminal status
  (`:1025-1066`).
  - After a nil `completeTask`, `runTask` writes the DONE pipeline log "Task completed." and publishes the compile and
    enrichment events (`:986-988`). It does this whatever status the task was settled to.
- **Message settlement** is by the database status: terminal → Ack, otherwise Nack (`settleMessage`/`safeGetTerminal`,
  `:1076-1138`).
- **Task service.** `MarkCompleted` (`internal/service/ingestion_task_service.go:584-598`) reads on `dao.DB` and
  returns nil for a terminal row. It transitions on `dao.DB` and emits "completed" inline. `stopUnstartedTask`
  (`:546-582`) is the own-transaction precedent: `GetByIDForUpdate(ctx, tx, …)`, then `UpdateStatusIfCurrent(ctx, tx,
  …)`, with the error built after the transaction. `emitLifecycleEvent` (`:172-191`) is unexported and reads on
  `dao.DB`, so it runs after the commit. `validateTransition` (`:782-806`) allows RUNNING → COMPLETED only.
- **The stamp exists.** `forkrun.Output.VisionGeneration *int32` is set on the only success return
  (`internal/ingestion/forkrun/runner.go:465`, from `ProfileSnapshot`). Ledger rows carry the same value
  (`runner.go:451-455`; `entity.Task.VisionGeneration`, `internal/entity/task.go:39`). Today the only reader is
  `createEnrichmentRow`, which skips the row on nil (`internal/ingestion/service/fork_enrichment.go:34-38`).
- **`ingestion_task` has no tenant column.** It has `DocumentID` and `DatasetID` (`internal/entity/ingestion_task.go:22-23`).
- **Side effects before the gate** (`fork_document.go:277-291`): `runner.Run` (points, text rows, objects, ledger),
  `createEnrichmentRow` (row insert), `replayForkMetadata`, `stagePendingCompileEvent` and `docState.apply` (document
  and dataset counts).
- **The purge sweep** (`fork_document.go:387-433`) selects every fork document that has a ledger row (`task_type = ''`)
  and whose ingestion task is FAILED or STOPPED. It takes the run lease, zeroes the counts (`ApplyDocCounts(…, 0, 0,
  …)`) and calls `Purger.PurgeDocument`, every 30 s (`forkSweepInterval`).
- **`PurgeDocument`** (`internal/ingestion/forkrun/purge.go:88-98`) reads the dataset's current `vision_generation`
  and calls the unexported `purgeDocumentAt` (`:115`). That purges the whole document: objects, text rows, vision
  points at one generation plus the legacy points, metadata, and the ledger, enrichment and purge-open rows (deleted
  last, `:188-197`; a failed step keeps the ledger). An absent per-dataset collection is skipped
  (`internal/engine/qdrant/vision_lifecycle.go:136-140`). The prior-run purge at run start calls the same method
  (`runner.go:419-438`).
- **backoff v5.0.3** (`~/go/pkg/mod/github.com/cenkalti/backoff/v5@v5.0.3`): `retry.go:93` returns the error as-is
  once `numTries >= MaxTries`; only before that, `:98-100` unwraps a `*PermanentError`. `PermanentError.Unwrap`
  exists (`error.go:29`), so `errors.Is` sees through it on every try.
- **L18 rank** (`internal/dao/locktest/locktest.go:23-31`): document, ingestion_task, knowledgebase,
  fork_dataset_profile, fork_object_inventory, fork_document_config, task. `locktest` records `clause.Locking` reads
  and writes in a transaction, on SQLite too (it reads the GORM clause, `:96-100`). `AssertFirstTouches` ignores a
  re-touch of a held table (`:186-204`).
- **SQLite drops `clause.Locking`** (enumeration §3.7). Unit tests run on SQLite, so every blocking or order cell
  needs MySQL (integration tier).
- **Lab MySQL** (`ragflow-go-stack-mysql-go-1`): 8.4.5, REPEATABLE-READ, `innodb_lock_wait_timeout = 50`. The live
  schema has **no** `vision_generation` column yet (U1's `--migrate` runs at U12; the EXPLAIN query failed with 1054).
- **Gateway refusal path.** `visionSettingsGate` (`internal/ingestion/forkrun/sidecar.go:541-568`) returns `Record`'s
  error as is. `Gateway.checkVisionSettings` (`internal/ingestion/forkindex/visiongateway.go:233-245`) turns a
  non-verdict error into a `backendError` (502, `recordBackend`, text only) and a verdict into a refusal (403,
  `refuseErr`). The index call folds a refusal into `callErr` with `%w` and a backend failure with `%s`, both only
  when the lease was not lost (`sidecar.go:347-364`). Enrichment returns `Refusal` and `Backend` separately in
  `EnrichCall` (`enrich.go:383-385`) and classifies `ErrSettingsChanged` in `enrich_failure.go:339`.
- **Codegraph indexes the main tree.** Branch-only symbols (U1-U8 additions) can be missing from it. Serena has no
  index in this worktree. Method values were checked by grep.

## 1. Impact (codegraph `impact`, run from the worktree; grep for method values)

| Symbol | Change | Reach |
|---|---|---|
| `Ingestor.completeTask` | gains the stamp argument | `runTask` only in production; tests `complete_task_not_found_test.go`, `run_task_test.go` (7 tests), `fork_document_test.go:292`, `nil_database_guard_test.go`, `redelivery_counter_test.go:89,112` (neon r1 F6.1) |
| `Ingestor.completeOrSettle` | dispatches to the gate for a stamped task | `completeTask` only |
| `IngestionTaskService.MarkCompletedIfGeneration` | new | `completeOrSettle` only |
| `Ingestor.runForkDocument` | refuses a nil stamp; sets the slot | `defaultRunDocumentTask` only |
| `Ingestor.createEnrichmentRow` | takes the stamp as `int32`; its nil branch goes | `runForkDocument` only; test `TestCreateEnrichmentRowRefusesAnOutputWithoutAVisionGeneration` (`fork_vision_generation_test.go:49`) is replaced by the run-level pin |
| `EnginePurger.purgeDocumentAt` | deletes vision points at every ledger generation too (C1) | `PurgeDocument` → the prior-run purge, the sweep, reparse and delete purges (31 symbols, mostly `purge_test.go`). `Purger` interface unchanged |
| `forkrun.Store.RecordVisionSettings` | gains `settingsGeneration int64` | `visionAttempt` (`runner.go:1061`; it gains a `settingsGeneration int64` parameter, passed from `indexRange` at `:1016`, neon r1 F6.2), `PrepareEnrich` (`enrich.go:213`), `SQLStore` (`store.go:105`), test fakes `recordingStore` (`record_manual_test.go:137`) and `fakeStore` (`runner_test.go:248`, neon r1 F6.1) |
| `ForkProfileDAO.SetVisionSettings` | unchanged; after U9 its only caller is the importer (V3) | `labdata/importer.go:660`; tests |
| `ForkProfileDAO.RecordVisionSettingsAt` | new | `SQLStore.RecordVisionSettings` only |

## 2. Changes to PLAN D7

- **C1. No stamped purge in the ingestor; the purge covers the ledger's generations.** D7 has `runTask`'s mismatch
  branch run a whole-document purge at the stamp before `markFailed`. That needs a new `Purger` method (13 test
  fakes), a counts reset first (the purge deletes the ledger, so the sweep would never zero the counts that
  `docState.apply` wrote), and a lease-lost guard. It also leaves D7's recorded orphan gap: a STOPPING mismatch, a
  failed stamped purge or a crash before it all leave points in the stamped generation.
  - Instead, `purgeDocumentAt` deletes vision points and reads image ids at the current generation **and at every
    distinct `vision_generation` of the document's ledger and enrichment rows** (`task_type IN ('',
    EnrichmentTaskType)`: the rows the purge deletes at `purge.go:195-196`; enrichment rows carry the verdict's
    generation, `forkrun/enrichment.go:260,329`), plus legacy, as now. The enrichment rows close a corner: an
    enrichment attempt after a W4 lapse can write group points in a generation that neither the parse ledger nor the
    current value names (neon r1 F6.5).
  - The mismatch branch then only marks the task FAILED. The sweep selects the document (ledger + FAILED), zeroes the
    counts and purges every generation the run wrote. A STOPPING mismatch is swept the same way (ledger + STOPPED). A
    crash before `markFailed` leaves the task RUNNING: the redelivery's prior-run purge sees the ledger.
  - D7's prior-run orphan gap closes. The one remaining case is a ledger lost while its points stay, which no purge
    path allows: the ledger is deleted last and kept on any failed step (`purge.go:188-197`).
  - **Cost:** the mismatched run's text rows stay searchable until the sweep (≤ one sweep interval, 30 s, plus the
    sweep's own time). Any FAILED fork run has this today. Its vision points are in a generation no search reads.
- **C2. Lock order: the task row first, then `knowledgebase`** (L18; enumeration §3.5 and correction F2.1). D7's
  kb-first order would invert L18 against admin user delete and the fork apply-parser-config.
- **C3. The dataset id comes from the locked task row.** The signature is
  `MarkCompletedIfGeneration(ctx, taskID string, stamp int32) error`. A caller-supplied `kbID` could disagree with
  the row the gate locked.
- **C4. Cells D7 lacks:** an absent task row, an absent `knowledgebase` row, and an unstarted (CREATED or SCHEDULED)
  row (§3).
- **C5. The lost-compare-and-set cell is removed from the table.** Under the task row's `FOR UPDATE` no other
  writer can move the row between the read and the update, so `UpdateStatusIfCurrent` returning false is unreachable
  on MySQL and cannot be mutation-checked. The code still turns `false` into a `TaskStatusConflictError` built from
  the locked status, which `completeOrSettle` settles as today. It is not pinned.

## 3. The gate

### 3.1 The stamp's path (D7 as written, with the enumeration's corrections)

1. `runForkDocument` checks `out == nil || out.VisionGeneration == nil` (neon r1 F6.3) right after `runner.Run`
   returns. Either returns
   `errNoVisionGeneration`. This happens before `createEnrichmentRow`, so a successful fork run without a stamp is
   impossible. `createEnrichmentRow` takes the `int32` and loses its nil branch.
2. Before returning nil, it stores the stamp in `pendingVisionStamp map[string]int32` (by task id, under its own
   mutex, next to `pendingEnrichment`; made in `NewIngestor` with the other two, `ingestion_service.go:224-225`). At its start it clears the task's entry, as `createEnrichmentRow` clears
   `pendingEnrichment` (`fork_enrichment.go:30`).
3. `runTask` **takes** the entry (read and delete) right after `runDocumentTask` returns nil, and passes it to
   `completeTask(ctx, taskID, stamp *int32)`. Take-on-read leaves nothing to clear on the completion-failure and
   mismatch branches.
4. **Clear sites:**
   - the `runDocumentTask` failure branch (`:944-946`) clears all three slots;
   - the completion-failure branch (`:981-985`) clears `pendingEnrichment` and also `pendingCompileEvents`. The latter
     is missing today, a pre-existing leak for non-fork tasks (enumeration §1.4), fixed here because the line is on
     U9's path;
   - `settleMessage`'s panic recovery clears all three for the task id (today it clears none), first, before its
     `markFailed` and pipeline-log calls, so a panic inside those cannot skip the clears (neon r1 F6.3);
   - the mismatch branch clears `pendingCompileEvents` and `pendingEnrichment`.
5. A nil stamp at `completeOrSettle` means a non-fork task: `MarkCompleted`, unchanged.

### 3.2 `MarkCompletedIfGeneration(ctx, taskID string, stamp int32) error`

This lives in the task service, with its own `dao.DB.WithContext(ctx).Transaction`:

0. `dao.DB == nil` → `errors.New("ingestion task: nil database")`, the same guard `GetTask` has (`:725-731`), which
   `TestRunTaskToleratesNilDatabase` relies on (neon r1 F4).
1. `ingestionTaskDAO.GetByIDForUpdate(ctx, tx, taskID)` (`clause.Locking{Strength: "UPDATE"}`, primary key).
   `gorm.ErrRecordNotFound` → `common.ErrTaskNotFound`, as `stopUnstartedTask` maps it (`:551-553`; neon r1 F4).
2. By the locked status:
   - COMPLETED, STOPPED or FAILED → return nil, no write;
   - any other status except RUNNING → `InvalidTaskTransitionError{From: status, To: COMPLETED}`;
   - RUNNING → step 3.
3. `kbDAO` reads `vision_generation` of `knowledgebase WHERE id = <locked row's DatasetID>`. The read uses
   `clause.Locking{Strength: "SHARE"}` and the primary key. It is a new DAO method; no raw SQL, so `locktest` records
   it and SQLite drops the clause.
4. Equal → `UpdateStatusIfCurrent(ctx, tx, taskID, [RUNNING], COMPLETED)`.
   - Not equal, or no `knowledgebase` row → return `ErrVisionGenerationChanged` (exported, task service package).
     The transaction rolls back and nothing is written.
5. After `Transaction` returns nil with a COMPLETED write, emit "completed" with the locked row (status set to
   COMPLETED), as `MarkCompleted` does.

`completeOrSettle(ctx, taskID, stamp)` with a stamp calls the gate:

- `ErrVisionGenerationChanged` → `backoff.Permanent(err)`;
- an `InvalidTaskTransitionError` whose `From` is CREATED or SCHEDULED → `backoff.Permanent(err)`, without
  `settleToTerminal` (neon r1 F1). Such a row was reset by a retry after this run lost it (W4). A further try, or
  `settleToTerminal`'s unlocked read, could meet the replacement delivery's RUNNING or terminal row and complete,
  fail or Ack it on behalf of a stale run;
- any other terminal transition error (STOPPING; the conflict of C5) → `settleToTerminal`, as today;
- any other error → returned (retried).

**Residual (pre-existing, W4, not changed):** the gate cannot tell this run's RUNNING row from a replacement
delivery's RUNNING row. A stale run whose lease lapsed, but whose context has not yet seen the lapse, can complete or
fail the replacement's run on try 1. `MarkCompleted` has the same reach today. Comparing the locked row's
`PipelineLogID` with the run's would only catch a retried run (FAILED or STOPPED → CREATED gets a new log,
`ingestion_task_service.go:892-918`). A redelivery of the same RUNNING row keeps the log (`:319-320`, `:364-379`), so
excluding it needs a per-delivery fencing token (neon r2 F1). It is not taken here: the lease lapse it needs is W4,
the class every P-RC267 lease gap is filed under.

`runTask` matches `errors.Is(err, servicepkg.ErrVisionGenerationChanged)`, which holds on every try (§0).

| Locked task status | Generation read | Write | Gate returns | `completeOrSettle` → `runTask` | Message |
|---|---|---|---|---|---|
| row absent | no | none | `common.ErrTaskNotFound` | retried 3×, then the completion-failure branch, as today (`complete_task_not_found_test.go`) | settled by the DB (no row: the in-memory `false`), as today |
| COMPLETED, STOPPED, FAILED | no | none | nil | nil → "Task completed." log and events, as today (§6 O1) | Ack |
| STOPPING | no | none | `InvalidTaskTransitionError` | `settleToTerminal` → `markStopped` → nil, as today. A mismatched run's points are swept (C1) | Ack |
| CREATED, SCHEDULED (W4 reuse) | no | none | `InvalidTaskTransitionError` | `Permanent`: one try, no `settleToTerminal` → the completion-failure branch (neon r1 F1) | by the DB status: Nack while CREATED or SCHEDULED |
| RUNNING | equal | RUNNING → COMPLETED | nil; "completed" emitted after the commit | DONE log, compile and enrichment events | Ack |
| RUNNING | different, or the `knowledgebase` row is absent | none | `ErrVisionGenerationChanged` | `Permanent`: one try → mismatch branch (§3.3) | FAILED → Ack; `markFailed` failing → Nack |
| any | lock wait timeout (1205), deadlock (1213) or another read error | none | the error | retried 3× → completion-failure branch | by the DB status (`safeGetTerminal`): Nack unless the row became terminal meanwhile (neon r1 F6.4) |

An absent `knowledgebase` row while the run lease is held needs W4: dataset delete takes every document's run lease
before its row transaction (`crud.go:559`). Mapping it to a mismatch ends the task FAILED. A retry could never
succeed, and the sweep's candidate query joins `knowledgebase`, so it skips the document. The dataset delete's
list-and-drop (D7, U6) owns the collections.

### 3.3 The mismatch branch in `runTask`

1. Clear `pendingCompileEvents` and `pendingEnrichment`. The enrichment row stays unpublished. Once the task is FAILED,
   `parseOutcome` abandons it (enumeration correction F4), and the sweep's purge deletes it.
2. `if forkrun.LeaseLost(ctx, err)` → return false, as the failure branch does (`:947-950`). A run whose lease lapsed
   must not mark a task FAILED that a newer delivery may own.
3. `e.markTerminalProgress(task)`, as the cancel and timeout branches do (`:957` before `markStopped`, `:966` before
   `markFailed`; the generic failure branch `:973-978` does not, neon r2 F4.1). The
   progress sink's `Close` has already forced progress 1.0 (`fork_document.go:279`, `progress_sink.go`). The sweep's
   `ApplyDocCounts` does not touch progress, and `progress > 0` reads as "parsed" to the vision propagation
   (`fork_vision_settings.go:476-481`) and the fork apply (`fork_apply_parser_config.go:144`) (neon r1 F3).
4. `markFailed(ctx, taskID, "the dataset's vision settings changed during this parse; re-parse")` (prod's text). On
   success, write the FAIL pipeline log with the same text and return true. On failure return false (Nack).
   - Usually the task stays RUNNING, and the redelivery's prior-run purge covers the recorded generations.
   - If a stop moved it to STOPPING between the gate's rollback and `markFailed`, `validateTransition` refuses
     STOPPING → FAILED. The task stays STOPPING, and the redelivery settles it STOPPED (`ingestion_task_service.go:302-318`).
     The sweep then purges it (neon r1 F6.4).
5. No "Task completed" log, and no compile or enrichment publish.

### 3.4 Lock order and waits

- **Gate:** `ingestion_task` (X, one row by primary key), then `knowledgebase` (S, one row by primary key). This is
  L18's order.
- **Against each path that locks both tables** (enumeration §3.5 and its corrections):
  - Admin user delete and the fork apply both lock `ingestion_task` before `knowledgebase`. They queue on the task row
    with the gate, so no cycle forms.
  - The non-fork apply (`document_apply_parser_config.go:53` kb, then `:113` task; L18's known exception) runs only
    for datasets without a fork profile (`applyParserConfigRoute`, `:43-48`). The gate runs only for a stamped
    (fork) run.
    - A profile is created with its dataset (`fork_routes.go:357`; the importer `labdata/importer.go:657`) and deleted
      only with it (`crud.go:731`, `user_delete.go:1199`).
    - So the two never meet on one `knowledgebase` row.
  - The fork route locks `knowledgebase` X and never an `ingestion_task` row. `ensureRunIdentity` locks a document
    and its task, with no `knowledgebase`. `resetDocumentForRun` locks a document, then `knowledgebase`, and no task.
    None holds `knowledgebase` while it waits for an `ingestion_task` row.
- **Waits the gate adds:**
  - It waits for `knowledgebase` S behind a route transaction on the same dataset (`fork_routes.go:581-790`, which
    includes the embedding check and folder rename) while it holds its task row X.
  - Meanwhile a stop request for this task, an autocommit `UpdateStatusIfCurrent` on the row, waits too.
  - The bound is `innodb_lock_wait_timeout` (50 s on the lab). Three exhausted tries cost about 150 s, then a Nack,
    and the redelivery runs the document again from the start.
  - Dataset counter writes on the same row (K5) wait behind the gate's S lock for the length of one short
    transaction.
- **The rebase prompt's L18 writer list** (`docs/develop/go_lab_rebase_prompt.md:901-939`) gains "the DONE gate
  (`MarkCompletedIfGeneration`: the ingestion task `FOR UPDATE`, then the knowledgebase row `FOR SHARE`)" and
  "the vision settings record (`RecordVisionSettingsAt`: the profile row only)". These go in the same commit as
  their lock-order pins.

## 4. RC-544: the record write checks the run's settings generation (taken)

**Decision:** take it in U9, as its own step and commit (§7 S4). The writer list is enumeration §4:

| # | Writer | Reached by the guard | Reason |
|---|---|---|---|
| V1 | index run: `visionAttempt`'s `Record` (`runner.go:1061-1063`) | **yes** | the closure binds the attempt's `SettingsGeneration` (the attempt is built at `runner.go:1005-1009`), so the gate closure keeps its signature (the `*VisionAttempt` gap of the register entry does not arise) |
| V1b | enrichment: `PrepareEnrich`'s `Record` (`enrich.go:213-215`) | **yes**, by the shared store method | binds `v.SettingsGeneration` (the verdict's, `enrich.go:216`). **Reach is narrow** (neon r1 F2): `Enrich` installs the settings gate only when the vision collection exists at `enrich.go:310-330`, and the gate records only when it does not (`sidecar.go:554`). So V1b records only if the collection is dropped between those two reads |
| V2 | route: `WriteVisionState` (`fork_profile.go:200-210`) | no | it is the writer that moves `settings_generation`, under kb X, profile X and the exclusive tenant lock; a guard on its own increment would be circular |
| V3 | lab-data import: `SetVisionSettings` (`importer.go:655-661`) | no | creation inside the import transaction, before any run can exist for the dataset; it keeps the unconditional `SetVisionSettings` |

**Shape.** `ForkProfileDAO.RecordVisionSettingsAt(ctx, db, kbID string, settingsGeneration int64, settings
map[string]string) error`, in its own transaction:

1. `SELECT settings_generation FROM fork_dataset_profile WHERE kb_id = ? FOR UPDATE`, through
   `clause.Locking{Strength: "UPDATE"}` on the primary key.
2. No row → "dataset %s has no fork profile" (today's text).
3. Generation ≠ `settingsGeneration` → `dao.ErrSettingsGenerationChanged` (new sentinel; `dao` cannot import
   `forkrun`).
4. Otherwise `UPDATE … SET vision_settings = ?`. Affected rows are not read: the row's existence is already proven,
   so the DSN's missing `clientFoundRows` does not matter.

`SQLStore.RecordVisionSettings(ctx, kbID, settingsGeneration, snapshot)` maps the sentinel to
`forkindex.Verdict(ErrSettingsChanged)`. Being a verdict, it reaches the index call as a gateway refusal folded in with
`%w` (`sidecar.go:347-355`), so `errors.Is(callErr, ErrSettingsChanged)` holds there. This needs the sidecar's call to
fail, and no earlier refusal in the same call. A plain error would be flattened to text as a backend failure.

- **Enrichment (V1b):** the refusal reaches `EnrichCall.Refusal`, and `ClassifyEnrichment` ends it as
  `EnrichmentRefused` / `CodeGatewayRefused` (`enrich_failure.go:355-361`), not as a settings-change requeue.
  - This is kept. The 403 with `ErrSettingsChanged` on V1b needs, all in one call:
    - the profile still present at a newer `settings_generation`, which needs a W4 tenant-lock lapse plus a bump;
    - the old-generation collection dropped between `enrich.go:310` and `sidecar.go:550` by something other than
      the settings route, which never drops collections (PLAN D1).
  - A dataset delete does not reach it: it deletes the profile inside its row transaction before the drop
    (`crud.go:730-777`). So the record write meets "no fork profile", a 502 backend failure (`EnrichCall.Backend`),
    not the refusal (neon r2 F3).
  - An `EnrichmentRefused` row is re-armed by the next config change or re-parse (`enrichment.go:278-294`).
  - So `enrich_failure.go` is not changed (neon r1 F2 offered the `errors.Is(call.Refusal, ErrSettingsChanged)`
    branch; not taken, for this reason).
  - The pin is on the closure's binding (P27), not on a full enrichment call.

**Outcome cells:**

- the lease held → the range fails with `ErrSettingsChanged` (the run fails as a settings change; the task FAILED with
  the fence's text);
- the lease lost → the lease error wins (`leaseError`, `LeaseLost` before the fold), and the task is left for
  redelivery, whose fresh snapshot then meets the run-start fence.

**Reach of the change.**

- The one-lapse case of the register entry now refuses B's write after the route's commit, instead of letting it
  land over the cleared record.
- The two-lapse case refuses B's overwrite of N's record.
- The guard adds no lock beyond the profile row X that `SetVisionSettings`' UPDATE already took. It is held for one
  short transaction, under the tenant lock that serialises records (enumeration §4 V1).

## 5. RC-545's two-failure residual: not taken in U9 (recorded)

**Reasons:**

- Both exclusions live on the dataset update route, not in the DONE gate. They share no code with U9.
  - A per-dataset serialisation of the post-commit store call would be a new Kvrocks lock held up to 30 s
    (`update.go:609-616`). It would need its own order against the tenant lock (`fork_vision_settings.go:268`) and
    its own lapse analysis.
  - An applied-value record would be a new `knowledgebase` column. Go owns the lab's update route, and prod Python owns
    prod's, so prod's fix decides its shape (neon r1 F6.6).
  - Either one is a new guard that needs a writer enumeration of its own.
- RC-545 is a fork-Python entry: prod owns the fix shape, and the lab follows it for parity. The amendment's relay to
  prod waits on the operator (handover 07m).
- The effect is Low: it needs two saves of different values on one dataset whose failed store calls overlap, and
  saving another value, then the wanted one, repairs it.

**Trigger:** prod's fix of RC-545 (port it then), or a reported PageRank mismatch. U11's records carry it.

## 6. Observations (pre-existing, not changed here)

- **O1.** After `settleToTerminal` settles a task to STOPPED, or finds it already FAILED or STOPPED, `completeTask`
  returns nil. `runTask` then writes the DONE pipeline log "Task completed." and publishes the compile and
  enrichment events (`ingestion_service.go:986-988`). So a run stopped at completion gets a DONE log line. This was
  read from code; whether a reader shows the log over the task status is UNVERIFIED. Filed as **RC-551** (lab, C, Low). U9 keeps it so the STOPPING row stays "as today".

## 7. Steps (one implementer, worktree `/home/jo/rf/ragflow_go-prc267u0`, branch `prc267/go`; pins first per step)

| Step | Job | Failure state |
|---|---|---|
| S1 | `purgeDocumentAt` covers the ledger's and enrichment rows' generations (C1); pins P1-P4, P33, P34 | a ledger read error fails the purge before any change (as the inventory read does) |
| S2 | task service gate + DAO reads (§3.2); L18 text; pins P5-P12, P35 | — |
| S3 | ingestor: the stamp slot, the nil-stamp refusal, `completeTask`/`completeOrSettle`, the mismatch branch, clear sites (§3.1, §3.3); pins P13-P22, P29-P32 | — |
| S4 | RC-544 (§4); L18 text; pins P23-P28, P27b (P23b MySQL) | if the verdict does not reach `errors.Is(callErr, ErrSettingsChanged)` on the index path (P25), stop and report; do not choose another mechanism unreviewed |

Each step is its own commit. Tests run only through `bash build.sh --test ./internal/<pkg>/...`, and the MySQL cells
through `--test-integration` (one package per prefix, per `reference_go_lab_test_from_worktree`). Every pin is
mutation-checked: break the line it guards and watch it fail.

## 8. Pins (input shape × path; tier)

| # | Cell | Tier |
|---|---|---|
| P1 | ledger at g0, current g1, points in g0 and g1 → both deleted, images of both read | unit (fake vision) |
| P2 | ledger and current both g1 → one generation, one call per method | unit |
| P3 | no ledger rows (purge-open only) → current generation only | unit |
| P4 | ledger generation's collection absent → skipped, the purge succeeds | unit |
| P5 | gate: RUNNING, equal → COMPLETED, "completed" emitted after the commit (emitter spy sees the committed row) | unit |
| P6 | gate: RUNNING, different → `ErrVisionGenerationChanged`, row still RUNNING, no event | unit |
| P7 | gate: RUNNING, `knowledgebase` row absent → `ErrVisionGenerationChanged`, no write | unit |
| P8 | gate: COMPLETED / STOPPED / FAILED → nil, no write, no event, no `knowledgebase` read | unit |
| P9 | gate: STOPPING, and CREATED → `InvalidTaskTransitionError`, no `knowledgebase` read | unit |
| P10 | gate: task row absent → `common.ErrTaskNotFound` | unit |
| P11 | gate lock order: `AssertFirstTouches([ingestion_task, knowledgebase])`; plus a GORM `DryRun` probe on the MySQL dialect showing `FOR UPDATE` on the task read and `FOR SHARE` on the kb read | unit |
| P12 | gate on MySQL: (a) a route-shaped transaction holding `knowledgebase` X makes the gate wait, and after its commit with a bump the gate returns the mismatch; (b) a transaction holding the task row X (user-delete order) and then taking `knowledgebase` X completes with the gate waiting, no 1213; (c) gate 1 is held open (paused after its `knowledgebase` read) while gate 2, on another document of the same dataset, takes its `FOR SHARE` and commits. Both complete; a `FOR UPDATE` mutant blocks gate 2 (neon r1 F6.7). The pause callback matches `tx.Statement.Table == "knowledgebase"`, not the SQL text, or the `FOR UPDATE` mutant skips the pause and survives (neon r2 F4.3) | integration (MySQL) |
| P13 | a fork run whose `Output` has no stamp → the task FAILED with the no-generation error, the gate not called | unit |
| P14 | a stamped run, equal → COMPLETED, DONE log, compile and enrichment publish | unit |
| P15 | a bump between the run and completion → FAILED with the re-parse text in the task event and the FAIL pipeline log, no "Task completed", no compile or enrichment publish (spies) | unit |
| P16 | mismatch is tried once: the gate called once, with a terminal row seeded for a hypothetical second try | unit |
| P17 | mismatch with the lease lost → no `markFailed`, `runTask` false | unit |
| P18 | mismatch with `markFailed` failing → `runTask` false, Nack; the redelivery runs with a fresh stamp (its own new stamp reaches the gate) | unit |
| P19 | slots: after the failure, completion-failure, mismatch and panic paths, none of the three maps holds the task id | unit |
| P20 | non-fork task (no slot entry) → `MarkCompleted` path, unchanged (`complete_task_not_found_test.go` and `run_task_test.go` pass as they are) | unit |
| P21 | the fork twin of `complete_task_not_found_test`: a stamped task whose row is gone → 3 tries, `ErrTaskNotFound` | unit |
| P22 | mismatch then sweep: the FAILED document is a sweep candidate; the sweep zeroes the counts and deletes points in the stamped and the current generation | unit |
| P23 | `RecordVisionSettingsAt`: equal generation → written; stale → `ErrSettingsGenerationChanged`, row unchanged; no profile → today's text | unit |
| P23b | the same value written again → nil, **on MySQL** (it reports 0 affected rows for an unchanged value, SQLite reports 1; a `RowsAffected == 0` mutant survives on SQLite only, neon r1 F6.7) | integration (MySQL) |
| P24 | its lock order: `AssertFirstTouches([fork_dataset_profile])` + DryRun `FOR UPDATE` | unit |
| P25 | index path, the guard as the firing site (neon r1 F2): the attempt's `CurrentGeneration` reader returns the run's generation, so the fences at `sidecar.go:274` and `:297` pass. The profile row in the database is one generation ahead, and the vision collection is absent, so the gateway's settings check calls `Record`. The sidecar call fails, and the run fails with `errors.Is(err, ErrSettingsChanged)`; the record is unchanged. Mutant: the generation compare in `RecordVisionSettingsAt` deleted → the record is overwritten and the run's error differs | unit |
| P26 | the same with the held lease lapsing before `Record` returns → the lease error, not `ErrSettingsChanged`. Order (neon r2 F4.2): the store's guarded write runs first and yields the verdict; then the lease lapses, and only after the cancellation is observed does `Record` return the verdict, so `gateway.Refusal()` carries `ErrSettingsChanged`. Lapsing before the write would turn it into a `context.Canceled` backend error, and a mutant deleting `!LeaseLost(held, callErr)` at `sidecar.go:349` would survive | unit |
| P27 | V1b binding: the `Record` closure that `PrepareEnrich` builds passes the verdict's `SettingsGeneration` to `RecordVisionSettings` (a store spy). Mutant: the closure passes 0 or the live value | unit |
| P27b | V1 binding (neon r2 F2): the `Record` closure `visionAttempt` builds passes the run's `SettingsGeneration` (> 0 in the fixture) to `RecordVisionSettings`; extend `TestVisionAttemptRoutes` (`vision_test.go:244-275`) with a store spy. Mutants: the closure passes 0, or the live value. P25 alone does not kill the 0 mutant | unit |
| P28 | importer (V3) still writes without a generation | unit (existing importer test) |
| P29 | try-3 mismatch: the gate fails twice with a transient error, then returns `ErrVisionGenerationChanged` (still wrapped in `PermanentError`) → the mismatch branch, FAILED. Mutant: `err == ErrVisionGenerationChanged` in place of `errors.Is` (neon r1 F5.1) | unit |
| P30 | stamped task through `runTask`, row STOPPING, generation equal and different → STOPPED via `settleToTerminal`, Ack; in the mismatched case the sweep then deletes the points in the stamped and the current generation (PLAN §4 U9; neon r1 F5.2) | unit |
| P31 | stamped task through `runTask`, row CREATED and SCHEDULED → one gate call, no `settleToTerminal` read, `runTask` false, Nack, the row unchanged (neon r1 F1, F5.2) | unit |
| P32 | the mismatch branch sets the document's progress to -1 before `markFailed` (neon r1 F3) | unit |
| P33 | S1: the ledger/enrichment generation read fails → the purge returns the error before `BumpPurgeTokenUnderFence` and before any delete (neon r1 F5.3) | unit |
| P34 | C1 corner: an enrichment row at a generation that neither the ledger nor the current value names → its points are deleted too (neon r1 F6.5) | unit |
| P35 | `MarkCompletedIfGeneration` with `dao.DB == nil` → the nil-database error, no panic (`TestRunTaskToleratesNilDatabase` covers a stamped task too) (neon r1 F4) | unit |

## 9. EXPLAIN (lab MySQL 8.4.5, 2026-12-07, read-only)

The live schema has no `vision_generation` until U12. The reads were explained with a substitute column on the same
predicate:

| Read | EXPLAIN | Existing row | Absent row (gap) and inserters into that gap |
|---|---|---|---|
| `ingestion_task WHERE id = ? FOR UPDATE` | `const`, key `PRIMARY` (len 130), rows 1 | record lock only (unique equality) | an absent id: "no matching row in const table"; REPEATABLE READ takes a gap lock on the primary key gap until the rollback. Inserters: `CreateAndEnqueue` (new task ids, random). The gate returns at once, so the wait is one short transaction |
| `knowledgebase WHERE id = ? FOR SHARE` (substitute: `pagerank`) | `const`, `PRIMARY`, rows 1 | record S lock only | dataset create (`kbDAO.Create`, importer). Reached only after W4 (§3.2), for one short transaction |
| `fork_dataset_profile WHERE kb_id = ? FOR UPDATE` (substitute: `settings_generation`) | `const`, `PRIMARY` (`kb_id`), rows 1 | record lock only | `ForkProfileDAO.Create` (dataset create, importer). The record write meets an absent profile only for a dataset without one, and rolls back at once |

**Binding on S2 and S4:** P12 re-runs the real statements in the MySQL tier after U1's migrate (the integration
harness migrates), and the implementation record carries their `EXPLAIN`.

## 10. Review

- This design: Neon r1, with a scoped brief and a hard-facts block (§0); a second round only if r1 finds a High. No
  astra on prose.
- **Neon r1** (agy `gemini-4-neon-high`, default mode + read-only allowlist, stream-json, tree unchanged; record
  `u9_design_neon_r1.md`): **REVISE**, F1 High, F2 High, F3-F5 Medium, F6 Low (7 items). The lead re-read the
  load-bearing claims:
  - F1: `settleToTerminal`'s default arm is a plain error, so it is retried (`ingestion_service.go:1064-1066`);
  - F2: `Enrich` installs the gate only on an existing collection (`enrich.go:310-330`), the gate records only on an
    absent one (`sidecar.go:554`), and `ClassifyEnrichment` maps any refusal to `EnrichmentRefused`
    (`enrich_failure.go:355-361`);
  - F3: the failure branches call `markTerminalProgress` (`:921`, `:957`, `:966`);
  - F4: `GetTask`'s nil guard (`ingestion_task_service.go:725-731`);
  - F6.5: enrichment rows carry `vision_generation` (`forkrun/enrichment.go:260,329`).
  - **Applied in r2, all marked "(neon r1 Fn)".** One departure: F2's proposed `ClassifyEnrichment` branch is not
    taken, with the reason in §4. F1 is applied as proposed. The wider W4 residual it points at (completing a
    replacement's RUNNING row) is recorded in §3.2 as pre-existing.
  - Both Highs change the text, not a decision of §2. The F1 fix adds one `Permanent` arm, and the F2 fix rewrites
    P25-P27. Per §10's rule a second round would follow the Highs. r2's own text is unreviewed.
- The diff: Neon, then one astra pass on S2 and S3 (state machine and locks), with a narrow question: is any cell of
  the §3.2 table reachable with a different outcome, and can the gate deadlock with an L18 writer?
- **Neon r2** (same setup; record `u9_design_neon_r2.md`; 590 s; the first attempt ended empty after 36 s on a
  denied `read_file` of the worktree's `.git`, re-run with the diff as a scratchpad file and `read_file` allow rules):
  **APPROVE WITH CHANGES**, every r1 finding resolved (its resolution table), F1-F2 Medium, F3-F4 Low. The lead
  re-read F4.1 (`ingestion_service.go:951-979`).
  - **Applied in r2b:**
    - F1: the W4 residual's fix shape (`PipelineLogID` does not separate redeliveries);
    - F2: pin P27b for V1's binding;
    - F3: V1b's reach rationale (a dataset delete meets the no-profile 502, not the refusal);
    - F4: the §3.3 citation, P26's order and P12(c)'s pause filter.
  - **Review cap reached.** No finding changes a decision of §2. The remaining risk:
    - the W4 residual of §3.2 (pre-existing);
    - r2b's own edits, which are pin and wording only.
  - The diff review (Neon, plus one astra pass on S2/S3) is the next check.
