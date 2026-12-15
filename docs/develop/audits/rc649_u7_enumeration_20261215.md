# RC-649 U7: pre-brief enumeration (lead, 2026-12-15)

This is the enumeration that comes before the U7 implementer brief (CLAUDE.md "First-shot discipline": the
enumeration is its own deliverable and is reviewed before any code). The design (`rc649_u7_design_20261214.md`, r2,
final) is the specification. Facts were read at `704f501b8d`.

## 0. Premise checks

- **Drift.** `git diff --stat 9c1f09ac32..704f501b8d -- internal vision_sidecar` is empty. The design's file:line
  facts (r1 read at `9c1f09ac32`) still hold.
- **RC-644 is fixed in the lab; the design's B2/B8 premise is stale.** `types.DatasetStructureSupported` admits
  `qdrant` (`internal/engine/types/structure.go:16`), so `engineWriter.DeleteStructureForDocs`
  (`internal/ingestion/knowledge_compile/writer.go:1029-1038`) passes its guard on the lab's Qdrant engine. The
  register records RC-644 as "FIXED, DONE in the lab" (deploy 2026-12-11, register line ≈12246). The r2 fold and
  the 12-14 operator line ("lab acceptance waits on RC-644's fix") were written from the RC-644 enumeration text,
  not from the code. Consequence: **B8's prerequisite is met.** The `replaced` path of the `D, C` pair writes on
  Qdrant. T6 (real Qdrant) and the B8 fork re-parse cell run as designed.
- **Sidecar schema.** The `knowledge_compile_docs` table is Go-only (design B1; no `vision_sidecar` reference). The
  counter column is not shared schema.

## 1. New failing guards and the writers they reach

Each guard that can fail a write or a request, with every production writer it reaches (codegraph callers, lead-run
2026-12-15; interface and method-value sites checked by grep, because codegraph misses interface dispatch).

| Guard (design) | Fails | Production writers reached (entry → path) |
|---|---|---|
| P2/P3: completion append fails → task stays RUNNING, error | M1/M2 completion | `runTask` (`ingestion/service/ingestion_service.go:1114`) → `completeTask` (`:1225`) → `completeOrSettle` (`:1246`) → `MarkCompletedIfGeneration` / `MarkCompleted`. Ingestor mode only. The retry and redelivery semantics are P6a-c |
| EnsureScheduled fails → the cause never starts (B1) | M1/M2 | same as the row above |
| T2: toggle append fails → status unchanged, error | M3/M4 | `PATCH`-style batch: router `router.go:391` → `DocumentHandler.BatchUpdateDocumentStatus` (`handler/document.go:518`) → `DocumentService.BatchUpdateDocumentStatus` (`service/document/document_dataset_update.go:41`). Single: router `:441` → `DocumentHandler.UpdateDatasetDocument` (`handler/document.go:1797`) → `UpdateDatasetDocument` (`document_dataset_update.go:292`, call at `:559`) → `updateDocumentStatusOnly` (`document_parse.go:1165`); and `UpdateForkDocument` (`fork_document_update.go:83`, call at `:210`) through `handler/document.go:94` |
| T4c/T4d: revert restore paths | M5 | internal to M3/M4 (`revertStatusToggle` ← `document_dataset_update.go:134,144,165`, `document_parse.go:1182,1189`) |
| D4a-D4d: row-delete append fails → row kept, error | M6 | (1) router `router.go:442` → `DocumentHandler.DeleteDocuments` (`handler/document.go:442`) → `DocumentService.DeleteDocuments` (`document_crud.go:249`) → `deleteDocuments` (`:263`) → `deleteDocumentFull` (`:363`). (2) `RemoveDocumentKeepFile` (`document_crud.go:439`) from `FileService.deleteSingleFileRecords` (`service/file/file_delete.go:181`, through the `DocRemover` interface `file.go:36`) ← `deleteSingleFile` (`:101`) / `deleteFolderRecordsRecursive` (`:279`) ← `DeleteFiles` (`:23`); and from `File2DocumentService.convertFiles` (`file2document.go:242`) ← `LinkToDatasets` (`:83`) ← `FileHandler.LinkToDatasets` (`handler/file.go:528`, router `:484`). (3) `DeleteDocumentsForRestore` (`document_crud.go:259`): **no production caller** (grep, 2026-12-15) |
| P10: installed publisher lacks `txEnqueuer` → `EnqueueTx` errors | all of M1-M6 | the rows above. Production installers: `InitializePublisher` (`cmd/ragflow_server.go:616`, every mode) and `Provision` (`kc/service.go:158`, ingestor), both `newScheduler` → `*mysqlScheduler`, which gains the role. No enterprise publisher in this tree (`//go:build ee` stubs only) |
| P9: start check refuses on a missing or low counter | every server start | `dao.ForkStepsReady` (`internal/dao/fork_steps.go:42-50`) runs the `require…` list; U7 adds its check there, next to `requireClaimAttempts` (`dao/knowledge_compile_claim_attempts_migration.go:22`). Its pending error must join the `errors.Is` list at `:45-46` so a pending step logs "Lab migrate step pending", not a failure. Migration: `MigrateForkSteps` (`dao/fork_steps.go:19`, the `migrateClaimAttempts` call at `:26` is the precedent) ← `migration/fork_steps.go:25` ← `runner.go:88` |
| B5/L1: both kc deletes move to the end of `deleteDatabaseRows` | admin user delete | `DeleteTx` (`service/user_delete.go`) ← `deleteDatabaseRows`. No new failure; a lock-order change only |

**Out of scope by reach evidence (A2, unchanged):** `deleteCompiledProducts` re-parse cleanup, wiki dirty
`replaceDirtyWikiProducts`, `CleanupUserExternal`, dataset delete, connector rebuild (RC-750), `DocumentDAO.Delete`
(no caller), and the two rollbacks (`EnqueueTx` is not called; D5 pins this).

## 2. Publisher seam: implementers and installers

- **Global.** `defaultPublisher` / `defaultClaimer`, set only by `SetScheduler` (`kc/event.go:87-101`).
  `InitializePublisher` installs `newScheduler(...)` only when none is installed (`kc/service.go:125-129`).
- **Implementers of `Publisher.Publish`** (grep of the method signature, 2026-12-15):
  - production: `*mysqlScheduler` (`kc/scheduler.go:296`);
  - test support in the package: `*FakeScheduler` (`kc/scheduler.go:970`, exported, used by other packages);
  - test fakes: `x5Publisher` (`ingestion/service/rc650_x5_test.go:62`), `failingPublisher`
    (`ingestion/service/rc650_x10_test.go:34`), `dirtyWikiReconcilePublisher`
    (`ingestion/task/knowledge_compiler_wiki_reconcile_test.go:110`), `rc653Publisher`
    (`service/document/rc653_u5_status_test.go:47`), `rc649Publisher` (`service/document/rc649_cleanup_test.go:196`).
- Each test fake installed while a member path runs **must either gain the `txEnqueuer` role or be replaced by the
  sqlite scheduler**. Otherwise P10's rule turns the test's cause write into an error. Which tests that is, per test,
  is in §3.
- **Serena `find_referencing_symbols`** on `Publisher` and on the new role is for the implementer. The role does not
  exist yet, and the method-value sites of `Publisher` are the `SetScheduler` arguments listed above (a grep finds
  every `SetScheduler(` call). The brief keeps that as step 1 of the implementation.

## 3. Test re-map (explorer sweep)

Sweep: `rc649_u7_remap_sweep_20261215.md` (explorer, read-only, every test body read; tables per file). Lead fold,
each point checked against the code on 2026-12-15:

- **Reach per installing file** (member-reaching / tests): `fork_done_gate_test.go` 15/15 (M1; M2 only in
  `TestUnstampedTaskCompletesWithoutTheGate`); `run_task_test.go` 4/8; `rc650_x5_test.go` 2/4; `rc650_x10_test.go`
  1/1 (M2); `rc653_u5_status_test.go` 5/5 (M5, the S10 family); `rc650_x7_test.go` 10/15; `rc649_cleanup_test.go`
  7/12; `rc649_delete_fence_integration_test.go` 1/1 (M6, real `mysqlScheduler`). No reach in
  `ingestion/task/*` (four files), `compilation_retry_test.go`, `rc649_order_mysql_integration_test.go`, or
  `publisher_init_test.go`. About 80 more tests reach a member with **no** publisher installed. `EnqueueTx` is
  a no-op for them (B1 "no publisher installed"), so they are not re-maps (sweep §11).
- **G1-G4 are pin ids of `rc649_fix_design_20261211.md` (`:677-680`), not test labels.** G1 and G2 are in
  `run_task_test.go` (G2 = `TestRunTask_SuccessfulCompletion` with the recording publisher). G3 is
  `TestStampedRunCompletesAndPublishes` (`fork_done_gate_test.go:294-307`). G4 is the
  `TestStoppingRunSettlesStoppedAndIsSwept` fixture (`:722-751`). The brief names the real tests.
- **S10 family:** `TestRC653S10*` = S10, S10c, S10d, S10f and S10g (`rc653_u5_status_test.go:155,227,248,281,302`).
  There is no S10b or S10e test, so the design's "S10c/S10e contexts gone" reads as S10c and S10d.
- **`rc649_order_mysql_integration_test.go:157`** calls `appendQueueEntries` directly (`scheduler.go:237`). That
  is the allocator the design's re-map means: U7a keeps `appendQueueEntries` for the inflight table only, so this
  cell must move to the counter allocator. It is not a member reach; it is a re-map of U7a.
- **`publishDocumentCleanup` is shared** with the non-member re-parse cleanup: `deleteCompiledProducts`
  (`document_parse.go:571-578`; from `clearParseResults` `:539` and the fork `Reset`,
  `fork_document_update.go:430`). U7d removes only M6's call (`document_crud.go:663`) and keeps the function for the
  re-parse path (A2: already durable). The re-parse-path tests (`rc650_x7` P75o/P76/P76b; `rc649_cleanup`
  R3/R5/R8d/R8f/R8i; `rc649_cleanup_qdrant` R1/R2; `rc649_notify` N1b) keep their meaning, but their publisher
  must still work when the same fixture also runs an M6 delete (next point).
- **Fakes and the role (brief hard fact).**
  - `rc649Publisher` (`rc649_cleanup_test.go:190`) and `dirtyWikiReconcilePublisher` implement `Publish` only.
    Under P10, a member cause in their fixtures fails. `dirtyWikiReconcilePublisher` reaches no member (0/15), so
    it is unaffected.
  - `x5Publisher` (`rc650_x5_test.go:53`), `failingPublisher` (`rc650_x10_test.go:25`) and `rc653Publisher`
    (`rc653_u5_status_test.go:39`) **embed `FakeScheduler` and override `Publish`**. If `FakeScheduler` gains
    `EnqueueTx`, the promoted method satisfies the role and **bypasses their `Publish` override**: a
    failure injection or recorder in the override silently stops seeing the event. Each of these fixtures must
    override `EnqueueTx` as well (with the same injection or recording), or move to the sqlite scheduler. The
    choice is per pin; the brief names it.


## 4. Unit split (proposal for the brief)

One reviewed design, five units, each its own commit on `rc649/u7` (worktree `/home/jo/rf/ragflow_go-u7`). One
long-lived Sonnet implementer builds them in order. A later unit reads an earlier unit's output (the seam), so there
is no parallel arm. The budget stop boundary is a unit commit.

| Unit | Job (design) | Input | Output | Pins | Re-maps | Named failure state |
|---|---|---|---|---|---|---|
| U7a | B1 seam: `EnqueueOptions`, `EnqueueTx`, the `txEnqueuer` role on `mysqlScheduler` and `FakeScheduler`, `appendLocked` shared with `publishEntry`, `EnsureScheduled`, the `last_queue_position` counter and allocator, the migration step and start check; the `locktest.rank` entry | design B1, §1 rows P9/P10 | the seam, no caller yet; `publishEntry` allocates from the counter | P7c, P7d, P9 (a-d + MySQL cell), P10 | `rc649_order_mysql_integration_test.go:157` (allocator) | any existing kc/dao test red → stop; no cause path changes in U7a, so a failure stays inside kc/dao |
| U7b | B2: M1/M2 in the completion tx, the `D, C` pair, notify after the stale delete | U7a | completion enqueues in its tx | P1-P6c, P7, P8a-e, P11 | X10 P105, G1-G4 recorder, `run_task_test.go` recorder | P2/P6 red after the fix → stop; the stale-delete outcome plumbing (`deleteForkCompileStale` returns nothing today) is the risky edit |
| U7c | B3: M3-M5 toggle and revert | U7a | toggle and revert enqueue in the status tx | T1-T4d, T3m, T4m, T5, T6, T7 | S10-S10g, rc653 U5 | T4c ordering (stores before the best-effort event) |
| U7d | B4: M6 delete | U7a | `doc_deleted` in the row-delete tx; best-effort D on the other exits | D1-D9, L1 document cells | R7, F1c, F1d, N1b, `document_delete_order_test.go:126`, `fork_snapshot_test.go:198` | D4a one-shot injection |
| U7e | B5: user delete's two kc deletes to the end of `deleteDatabaseRows`, the owner's by primary keys | U7b, U7d (P7b drives an M6 delete and an M1 completion) | lock order | P7b, L1 user-delete cell | `user_delete_lockorder_test.go:66` | P7b 1213 → stop (a lock-order defect, not a flake) |
