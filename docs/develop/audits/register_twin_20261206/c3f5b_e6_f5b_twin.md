# Twin record: prod C3-F5b enumeration E6-E9 and plan items F5b-1, F5b-2 (lab reach + Go twin), 2026-12-06 (r2, after advisor check)

Read-only enumeration. Lab tree `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`. Prod sources read first-hand:
`enumeration_c3f5b_compensation.md` at `3ce4ef4dd` (closed r3) and `plan_c3f5b_compensation.md` at prod HEAD (closed r3 plus
Amendment A1). Vendored lines are the lab's `vision_sidecar/vendor/` copy (an older prod snapshot; its line numbers differ from
prod's). No tests, builds, docker or network. INFERRED = reasoned, not traced to the last call. No lab classes assigned.

## Answer first (one row per item; details below)

| Item | Register dedupe (RC id) | Vendored reach from a canonical mode | Go twin |
|---|---|---|---|
| E6 | related RC-491 (the `parse_stands` shape); E6's two extra facts are not recorded | **Not reached**: all three insert sites and the settle traced to non-canonical roots | none: purge deletes enrichment rows, a STOPPED parse abandons them, the lease refusal is retryable |
| E7 | already cited in RC-480 and RC-481 (the `reparse-dialog.tsx:54` GUI default) | n/a (web); the receiving routes are R-route | **lab UI always sends `delete: true` on run=1** (`web/src/services/document-ingest-adapter.ts:31`); the gap does not exist in the lab |
| E8 | adjacent RC-486 (opposite direction); E8 itself not recorded | **Not reached** (Python syncer process only) | no stamp-less window; a narrower cross-process race in `clearParseResults` for non-fork datasets (INFERRED) |
| E9 | same write as RC-482 (c); the CANCEL-overwrite variant is not stated there | **Not reached** (executor `main` only) | none: `validateTransition` plus CAS forbid STOPPING/STOPPED to FAILED |
| F5b-1 | extends RC-514 (same `status == VALID` settle filter) | **Not reached** (settle root `ragflow_server.py:66`) | none: Go selects and purges by task status only; `forkPurgeCandidates` has no document-status predicate |
| F5b-2 | none; nearest RC-520; not RC-513, not RC-517 | **Not present** (vendored tree predates RC-472); the older FAIL write is a recorder in plan mode | none: `settlePublishFailure` ends in a CAS that cannot overwrite STOPPED |

Register line numbers below are a **snapshot** taken at the end of this session; the register is being edited by another
session (uncommitted diff +17/-4 during the run), so anchor on the RC id: RC-480 `:8354`, RC-481 `:8391`, RC-482 `:8414`,
RC-486 `:8509`, RC-487 `:8528`, RC-491 `:8694`, RC-494 `:8741`, RC-513 `:9159`, RC-514 `:9163`, RC-517 `:9172`, RC-520 `:9183`.

## Reach facts used (provenance marked)
Re-checked this session by codegraph or grep (run order in "Impact checked"):
- Settle: vendored `DocumentService.update_progress` (`document_service.py:1657`) has one non-test caller,
  `vendor/api/ragflow_server.py:66`, a process entry. It calls `_resweep_artifact_enrichment` (`:1663`); `_sync_progress`
  (`:1675`) calls `_maybe_queue_artifact_enrichment` at `:1836`.
- Enrichment queue: all non-test callers of `_maybe_queue_artifact_enrichment` (`document_service.py:1889`) are `:1836`
  (settle DONE hook), `:2020` (`trigger_enrichment_backfill_on_config_change`, `:1995`, called by `api/apps/restful_apis/document_api.py:385`,
  a route handler) and `:2130` (`_resweep_artifact_enrichment`, `:2109`, called at `:1663`).
- Receipt: vendored `TaskService.get_task` (`task_service.py:201`) non-test callers are `task_executor.collect`
  (`task_executor.py:362,370`) and the offline harness `vision_sidecar/harness/oracle_run.py:267`. `collect` ← `handle_task` (`:3562`) ← `task_manager`
  (`:3841`) ← `main` (`:3920`), a process entry. A grep of `vision_sidecar/canonical*.py` for `handle_task` is empty.
- Plan mode: `update_by_id` is a recorder (`canonical_plan.py:171-175`), the installed class is `Documents(Closed)` (`:239`),
  and `ranges()` accepts only the exact empty-plan record (`:262-282`).
- `_stamp_fail_unless_in_flight`: no match anywhere under `vision_sidecar` (grep over `*.py`).
Relayed from `register_c3_relay_20261205/twin_c3_family.md` and `twin_c3f5_class.md`, not re-walked: route handlers
(`api.apps`) have no canonical root (twin_c3_family.md:25-31); the connector `duplicate_and_parse` has one root
`_run_sync_task_logic` in the Python syncer (`sync_data_source.py:234`; twin_c3_family.md:330-336); the lab compose files start
no Python syncer; the bootstrap closes `TaskService`/`DocumentService` (`canonical_bootstrap.py:607-608`).
Go state model (read this session): no `document.run` column and no settle tick. A document has one ingestion task row
(`entity.IngestionTask`); its run derives from the newest task (`ingestion_task_service.go:774-780`). Every task status write is
a CAS via `validateTransition` (`ingestion_task_service.go:782-806`: STOPPING allows only STOPPED; STOPPED and FAILED allow only
CREATED; RUNNING allows STOPPING, COMPLETED, FAILED) and `UpdateStatusIfCurrent` (`dao/ingestion_task.go:64-75`).

## What the prod plan binds (read at prod HEAD)
- E4, E7, E8, E9 "stay" as pre-existing register findings (plan, line "the register: E3 is closed ...; E4, E7, E8 and E9 stay").
  The plan has no E6 row; E6 is the enumeration's own finding, which the plan treats as a constraint.
- E8 (plan Decision 3): the concurrent connector parse "cannot be kept: the cleanup's `doc_id` deletes may already have removed
  its chunks"; refusing U at admission is rejected as a TOCTOU.
- E9 (plan C7): E9, `_fail_after_swap` (`task_service.py:719`) and `_stamp_fail_unless_in_flight`'s fallback (`:754`) also write
  FAIL over CANCEL; each leaves -1 rows, so the settle purges and "the outcome converges".
- F5b-1 (plan C6 then F4, A1-5): a disabled document keeps its ingestion rows with CANCEL; prod's accepted remaining risk is
  "purged once it is valid again, and until then a re-parse is refused"; A1-5 sends it to the lab as a pre-existing finding.
- F5b-2 (plan F5, A1-2, A1-5): prod guards the pre-swap stamp against CANCEL; A1-5 sends "the pre-swap FAIL stamp writes over
  CANCEL, SUSPECTED reachable today through a stop during a plain re-run" to the lab.

---

## E6 — CANCEL + complete ingestion rows + enrichment row is never purged; every re-parse refuses it

**a. Defect (prod).** `parse_stands` (every ingestion row complete and an additive row present) with `cancelled` keeps the
document CANCEL and skips the purge; `reparse_block_reason` (`document_api_service.py:148-156`) refuses CANCEL with any task row.
The producer needing no failed cleanup is `remove_document` (`document_service.py:816-818`); the way out is a delete retry once
the enrichment row is finished. `_maybe_queue_artifact_enrichment` (`document_service.py:2220-2271`) never re-reads `run`.
The enumeration's own E6 (`:195-196`) is the enrichment-only variant (the settle skips a document whose rows are all
enrichment, `:1838-1840`; with CANCEL it is refused for good, reachability SUSPECTED); both shapes are covered below.

**b. Dedupe.** Related, not identical: **RC-491** records the `parse_stands` CANCEL-with-rows stuck state ("CANCEL from
`remove_document` with additive rows behaves the same") with lab D provisional and Go "none: enrichment rows never gate a
re-parse, and the purge deletes them (`forkrun/purge.go:151-160`)". Not in the register: (i) the `remove_document` producer
needs no failed cleanup, (ii) `_maybe_queue_artifact_enrichment` has no `run` re-check, (iii) the enrichment-only variant.
Lead decides: extend RC-491 or a new entry.

**c. Vendored reach: not reached.** The stuck shape: `_sync_progress` `document_service.py:1762-1766` (`parse_stands`, `cancelled`
stays CANCEL, no purge), `remove_document` CANCEL write `:749`, refusal `document_api_service.py:127` (`reparse_blocked`).
Roots: `_sync_progress` ← `update_progress` ← `ragflow_server.py:66` (process entry); `remove_document` ← `_delete_single_file`,
`_delete_datasets_sync`, `FileService.delete_docs`, `file2document_api._convert_files` (twin_c3f5_class.md:61, relayed, route
handlers); `reparse_blocked` ← route handlers. The insert side (`_maybe_queue_artifact_enrichment`) has exactly three non-test
call sites and all trace to non-canonical roots: `:1836` inside `_sync_progress` (settle root), `:2130` via
`_resweep_artifact_enrichment` ← `update_progress:1663` (settle root), `:2020` via `trigger_enrichment_backfill_on_config_change`
← `document_api.update_document:385` (route). The canonical enrich mode runs `_run_artifact_enrichment`, not the queueing
function (twin_c3f5_class.md:36).

**d. Go twin: none (the shape does not hold).**
- Go has no CANCEL-with-rows state that blocks a re-parse. A stop is STOPPING then STOPPED (`stopActiveTask`,
  `ingestion_task_service.go:401-430`); a re-parse refuses only RUNNING or STOPPING (`document_parse.go:430-432`); STOPPED and FAILED
  rows are re-queued in place (`createAndEnqueueWithKBCache`, `ingestion_task_service.go:892-918`) or reset and deleted
  (`resetDocumentTasks`, `document_parse.go:528-563`).
- Settle analogue for fork documents: `forkPurgeCandidates` (`internal/ingestion/service/fork_document.go:387-403`) selects a document with
  ledger rows (`task_type = ''`) and a FAILED or STOPPED ingestion task, or a purge-open row; `sweepForkPurges` (`:405-427`) and
  `purgeForkDocument` (`:433-455`) purge it under the run lease, re-checking the candidate under the lease. The purge deletes the document's
  enrichment `Task` rows with the ledger (`forkrun/purge.go:151-160`). Enrichment rows are not a selection criterion
  (comment at `purge.go:147-150`), so an enrichment-only document (the enumeration's variant) is never selected, and it never
  blocks anything: re-parse does not look at enrichment rows.
- A live enrichment holds the document's run lease (`HoldRunLease` callers: `ResolveMarker` `forkrun/enrichment_marker.go:151`,
  `sweepEnrichmentRow`, `leaseForkRun` `fork_document.go:333`); a re-parse then fails with a retryable "document is busy"
  (`HoldGuard`, `purge.go:403-420`), not a permanent refusal.
- A STOPPED or FAILED parse abandons the document's unpublished enrichment rows: `parseOutcome` (`forkrun/enrichment.go:428-437`);
  the sweep selects them for that (`SweepCandidates` `:603-650`, `sweepEligible` `:654-671`, no document-status join).
  Go's enrichment insert is keyed to the parse's generation (`parseGeneration`, `:452`), the opposite of prod's missing `run` re-check.
- Document delete refuses RUNNING/STOPPING and is retryable (`cleanupDocumentTask`, `document_parse.go:71-83`;
  `PrepareDocumentTaskForCleanup`, `ingestion_task_service.go:499-532`).

FACTS: the prod stuck state exists in the vendored settle (`document_service.py:1762-1766`, `:749`) with no canonical root on
the settle, the route or the insert sites; Go has no equivalent state; RC-491 already carries the prod shape and the Go "none".
OPEN: (1) whether E6's extra facts extend RC-491 (lead). (2) Go's enrichment insert paths other than the sweep and marker
(`EnrichmentRows.Create`, `enrichment.go:215`) were read for rules, not each caller.

---

## E7 — after chunk_num 0, the UI re-parse dialog sends run=1 without delete

**a. Defect (prod).** `reparse-dialog.tsx:54`, `:120-130`: the delete field is hidden and defaults to `chunk_num > 0`, so after a
cleanup zeroed `chunk_num` the UI's retry sends plain `/run` without `delete` and the stores are not wiped by `doc_id`.

**b. Dedupe.** The prod GUI default is already cited by RC-480 (widening, "the next GUI rerun skips the wipe") and RC-481 (C3-F2
widening, "the GUI default after the reset hides the delete box at `chunk_num` 0"). E7 is the same GUI fact reached from the
C3-F5b cleanup-raise cells; it adds a producer set to those entries and needs no new id.

**c. Vendored reach.** Not applicable as vendored Python (the UI is `web/`). The receiving vendored routes are R-route (no
canonical root). Whether `web/` files appear in `vision_sidecar/manifest.json` was not grepped (INFERRED no).

**d. Lab web and Go route: the shape does not hold in the lab.**
- Lab dialog `web/src/pages/dataset/dataset/reparse-dialog.tsx:30-40` seeds `delete: true` always ("Existing chunks are always
  dropped on re-ingest"); `:94-98` sends `delete: formValues.delete`. There is no `chunk_num > 0` default.
- With `chunk_count === 0` the dialog is skipped: `parsing-status-cell.tsx:171-199` (`needsParseConfirm = !isRunning && !isZeroChunk`)
  calls `handleOperationIconClick()` with no option, reaching `use-run-document.ts:77-81` as `run: 1, option: undefined`.
- The wire builder forces it: `web/src/services/document-ingest-adapter.ts:31` returns `{ ...payload, delete: true }` for every
  `run === 1`. Complete search (no truncation, `grep -rn "documentIngest\|buildDocumentIngestPayload" web/src`, 23 lines): the
  only non-test callers of `kbService.documentIngest` are `hooks/use-document-request.ts:311` (run 2, via the adapter) and
  `:551-552` (via the adapter); `utils/api.ts:282` is the URL, and a second grep for the literal `documents/ingest` finds only
  `utils/api.ts:282`. Upstream origin of the adapter's forced flag: commit `de989f225` (`git log` of the file).
- Go route `DocumentService.Ingest` (`document_ingest.go:98-184`): `delete: true` runs `StartParseDocuments` with `RerunWithDelete`
  (`:143`), i.e. `clearParseResults` wipes by `doc_id` (`document_parse.go:160-163`, `:416-507`). `delete` false or absent (API only, not the UI)
  starts a non-COMPLETED document without any clear (`:122-131`).
- Go's cleanup also leaves `chunk_num` 0 on a store failure (`clearDocumentAndKBCountersForRerun` `:468-470` runs before the store
  deletes `:476-495`), and the UI's retry still sends `delete: true`, so the retry wipes.

FACTS: the lab UI forces `delete: true` on every run=1 (`document-ingest-adapter.ts:31`); the Go route wipes by `doc_id` on that request;
E7's retry gap does not exist in the lab. The Go no-wipe path is API-only, as in RC-480.
OPEN: API clients that send `run=1` without `delete` are unchanged (not UI). A web call built outside these two names would be
missed by the grep.

---

## E8 (SUSPECTED) — connector auto-parse does not stamp RUNNING first, so re-parse routes can delete chunks beside a live connector parse

**a. Defect (prod).** `connector_service.py:598` runs `DocumentService.run` on auto-parse without a prior RUNNING stamp (the
"connector window", `document_service.py:1979-1980`). The refusal predicate and its four copies admit UNSTART/DONE/null with
unfinished rows, so a re-parse route (W1, W2, W4) runs its `doc_id` deletes beside a live `queue_tasks` and can delete the new
parse's chunks. Plan Decision 3 keeps this as a pre-existing finding.

**b. Dedupe.** Adjacent, opposite direction: **RC-486** (the connector refresh has no run-state guard and deletes the route's
in-flight rows). No entry records the route-deletes-the-connector's-chunks direction. The lead decides fold or new.

**c. Vendored reach: not reached.** The vendored call is `connector_service.py:599` (`DocumentService.run(tenant_id, doc, kb_table_num_map)`,
no stamp in `:590-599`). Its caller `duplicate_and_parse` (`:545`) has one root, the Python syncer entry (relayed: `sync_data_source.py:234`;
no lab compose file starts it). The route side (W1/W2/W4) is R-route.

**d. Go twin: the "no stamp" shape does not exist; a narrower cross-process race exists (INFERRED, SUSPECTED).**
- Complete list of Go parse starts (`codegraph callers StartParseDocuments`, 13 results): `DocumentService.Ingest`
  (`document_ingest.go:178`), `ChunkService.Parse` (`chunk/chunk.go:867`, `RerunWithDelete: true`, under a guard), the connector
  paths `insertSyncDocument` (`sync_document.go:187`, no clear), `updateSyncDocument` (`:273`, `RerunWithDelete`) and
  `ensureSyncDocumentPostWrite` (`:440`, no clear, only when the document has no task row, `:432-439`), plus tests. All of them
  create the task row (CREATED) in `IngestDocuments` (`document_parse.go:179`); there is no stamp-less window. A re-parse
  sees the row: queued rows are superseded (`PrepareDocumentTaskForCleanup`, `ingestion_task_service.go:507-509`), RUNNING and STOPPING are
  refused (`document_parse.go:430-432`, `:537-539`).
- Remaining race, the same lost-fence class as E8 but across processes: `clearParseResults` checks the task at its start
  (`:426-432`), settles and deletes the row in `resetDocumentTasks` (`:528-563`), and then runs the store deletes (`:476-495`) with no
  second look at the task. The in-process fence `lockDocumentParse` is a package-level map (`:32-65`), so it covers one process.
  A fork-profile document is covered across processes by the Kvrocks run lease: `GuardForkDocuments` (`purge.go:337-361`) holds it across
  the clear and a live worker holds the same lease (`leaseForkRun`, `fork_document.go:333`). For a dataset without a fork profile
  the guard is a no-op (`purge.go:345-347`). So an API re-parse whose `resetDocumentTasks` ran before a connector's task insert, and whose
  store delete runs after that task's worker has started writing, deletes the new run's chunks by `doc_id`; its own enqueue then fails
  ("already exists, status RUNNING", `createAndEnqueueWithKBCache` default case `ingestion_task_service.go:919-921`) and the
  connector's run completes over missing chunks. INFERRED from code reading, not run; the window is one re-parse's store-delete
  time; frequency unmeasured.
- That the syncer runs as a separate process from the API is INFERRED: the modes are selected by flag (`cmd/ragflow_server.go:399-406`
  `--api|--admin|--ingestor|--syncer|--deepdoc`); the lab compose service split was not read this session.

FACTS: no vendored root (syncer process); every Go connector start creates a task row, so the route refuses or supersedes it; the
only overlap is `clearParseResults`' unchecked store-delete after `resetDocumentTasks`, against a task started from another process, on a
non-fork dataset.
OPEN: (1) the worker's index step was not read for self-healing after chunks vanish. (2) Whether any other enqueue source (broker
redelivery of a SCHEDULED task) can start a worker inside the window was not traced. (3) Compose process split.

---

## E9 — the retry-exhaustion FAIL write has no CANCEL guard

**a. Defect (prod).** `task_service.py:432`: after the receipt UPDATE (`retry_count >= 3`, progress -1) the document is written
`run=FAIL` by id. The guard `doc_run in (FAIL, CANCEL)` was read once at the top of `get_task` (around `:383`); a CANCEL landing
after that read is overwritten with FAIL.

**b. Dedupe.** The same write is in **RC-482 (c)** (astra U6: "writes FAIL to the document by id only (`task_service.py:429-431`). A reset
committed in between gives FAIL over UNSTART with no rows"). E9's variant (CANCEL overwritten by FAIL) is the other lost update of
the same unguarded write and is not stated there. Prod's own plan (C7) accepts it as converging (-1 rows are purged). RC-513 and
RC-517 are different writes. Extends RC-482 (c) rather than a new write.

**c. Vendored reach: not reached.** Vendored write: `task_service.py:400` (`DocumentService.update_by_id(docs[0]["doc_id"], {"progress": -1,
"run": TaskStatus.FAIL.value, ...})`, inside `get_task`, `:373-400`); the receipt guard that is not re-checked is `:355-364`. Chain
and root as in "Reach facts": `get_task` ← `collect` ← `handle_task` ← `task_manager` ← `main` (process entry); `oracle_run.py:267` is offline.

**d. Go twin: none (the shape does not hold).**
- Go has no retry counter on the ingestion task and writes nothing at exhaustion (RC-494: `MaxDeliver: 16`, `engine/nats/nats.go:281`,
  the opposite defect). The FAIL writers are `Ingestor.markFailed` (`ingestion_service.go:900-908`; callers `:627`, `:967`, `:974`, `:1106`)
  and `IngestionTaskService.markFailed` (`ingestion_task_service.go:612-626`), ending in the CAS `transition` (`:842-863`) →
  `UpdateStatusIfCurrent` (`dao/ingestion_task.go:64-75`).
- CANCEL is STOPPING then STOPPED (`stopActiveTask`, `:415-426`). `validateTransition` allows no STOPPING→FAILED and no STOPPED→FAILED
  (`:792-803`); `markFailed` returns nil on STOPPED/FAILED/COMPLETED (`:617-619`); a stop landing between its read and its write makes the CAS
  miss and return a conflict (`:858-860`). A stop is never overwritten by FAIL. On the refusal `Ingestor.markFailed` returns false and the
  worker nacks; the redelivery finalizes STOPPING→STOPPED (`TransitionTaskToRunning`, `:302-318`).
- The one separate document write, `markTerminalProgress` (`ingestion_service.go:997`), runs while the task is still RUNNING/STOPPING under
  the lease (RC-482's Go note).
- Enrichment rows carry `retry_count` as a fence (`forkrun/enrichment_run.go:104-151`); their terminal write is the row's, not the
  document's (INFERRED: the document has no run column; exhaustion of an enrichment row was not traced).

FACTS: Go cannot overwrite STOPPING/STOPPED with FAILED; the vendored write at `task_service.py:400` has no canonical root; the same
write is RC-482 (c).
OPEN: fold E9's CANCEL variant into RC-482 (c) (lead). Enrichment-row exhaustion in Go not traced.

---

## F5b-1 (probably class B in prod) — a disabled document (status != VALID) at CANCEL with task rows is never settled

**a. Defect (prod).** The settle set requires `status == VALID` (`document_service.py:1149`), and every re-parse route refuses CANCEL
with rows. Reach: a stop on a disabled document. It purges once the document is re-enabled. Prod's plan accepts this as remaining
risk (F4) and sends it to the lab (A1-5).

**b. Dedupe.** Close relative: **RC-514** (a document disabled between the -1 commit and the purge leaves the settle set; stays FAIL with -1
rows until re-enabled; re-parse routes refuse it; lab D provisional). F5b-1 is the CANCEL-with-rows instance of the same cause (the
`status == VALID` filter), reached by a stop rather than a failure. Extend RC-514 (lead's decision).

**c. Vendored reach: not reached.** Vendored filter: `document_service.py:1076` (`cls.model.status == StatusEnum.VALID.value` in
`_unfinished_docs_query`, `:1063-1095`; the CANCEL-with-rows arm is `:1090`); other VALID filters at `:1047`, `:2097`, `:2354`. Root:
`_unfinished_docs_query` ← `update_progress` ← `ragflow_server.py:66` (settle root). Refusals: `reparse_blocked`
(`document_api_service.py:127`), route handlers.

**d. Go twin: none (the shape does not hold).**
- Go's settle analogue selects by task status, not document status: `forkPurgeCandidates` (`fork_document.go:387-403`) has no `d.status`
  predicate (SQL read in full: fork profile join, ledger rows plus a FAILED/STOPPED ingestion task, or a purge-open row). The enrichment sweep
  (`SweepCandidates`, `forkrun/enrichment.go:603-650`) has no document join, and `BackfillDoc` reads the document's `id` only
  (`:880-882`). A disabled document is purged and swept like an enabled one.
- Stop and re-parse read no document status: `StopParseDocuments` (`document_parse.go:668-708`) → `validateDocsInDataset` (`:859-886`,
  dataset membership only) → `CancelDocParse` (`:895-916`); `StopParseDocumentsAll` selects by derived ingestion status with no
  document-status predicate (`dao/document.go:308-345`); `Ingest` cancel branch `document_ingest.go:195-216`; documents are
  loaded by `GetByIDs` with no status filter (`dao/document.go:522-532`); `clearParseResults` and `cleanupDocumentTask` read the task only.
- Where Go reads `document.status`: chunk availability at index time (`forkrun/runner.go:960-973`, `DocumentStatus` `forkrun/store.go:105-114`) and the
  knowledge-compile loader (`ingestion/task/knowledge_compiler_wiring.go:94`). Neither gates task state or purge.
- Adjacent stub: `ParseDocuments` (`document_parse.go:621-663`) tests `*doc.Status != "0"` as "already parsed" and only builds
  error responses; it starts nothing (callers not traced; INFERRED dead).

FACTS: the prod settle filter exists in the vendored tree (`:1076`) with no canonical root; Go's purge sweep and task state have no
document-status predicate, so there is no disabled-document strand.
OPEN: extend RC-514 (lead). Callers of `ParseDocuments` not checked. Non-fork (upstream-profile) STOPPED documents are not swept at all
in Go (their results are cleared at the next re-parse or delete); that is a different, unrelated property, noted here only so it is not read as a strand.

---

## F5b-2 (SUSPECTED) — RC-472's pre-swap FAIL stamp has no CANCEL condition

**a. Defect (prod).** `_stamp_fail_unless_in_flight` (`task_service.py:738-755`) has no CANCEL condition. A failed `queue_tasks` start
after a concurrent stop writes FAIL over CANCEL, and the settle then writes DONE over wiped stores. Plan F5 and A1-2 add the guard
(`run == CANCEL` → write nothing; fallback conditional on `run`); A1-5 sends it to the lab as SUSPECTED, reachable "through a stop
during a plain re-run".

**b. Dedupe.** Searched RC-513 and RC-517 as asked, and the neighbours.
- **RC-513**: `DocumentService.run`'s FAIL guard counts additive rows (the "nothing queued" FAIL, `document_service.py ~2538`). A different write.
- **RC-517**: the step-5 compensation transaction itself fails (new rows stay at 0, document RUNNING). A different failure.
- **RC-520**: the empty-array path's unguarded FAIL write can FAIL-stamp a concurrent parse that inserted after the empty read. Nearest, still not F5b-2
  (a concurrent parse, not a stop; no CANCEL, no DONE-over-wiped-stores).
- RC-486's RC-472 extension: a stale step-5 compensation or an old `update_progress(-1)` can FAIL-stamp after the swap; also not the stop.
- Result: **none** records F5b-2; RC-520 is the nearest.

**c. Vendored reach: not present.** `_stamp_fail_unless_in_flight` does not exist under `vision_sidecar` (grep, no match); the vendored copy predates
RC-472 (RC-512 common facts: vendored `task_service.py`/`document_service.py` are at older bytes; R2 vendors at or after `f406f5400`). The older
precursor in the vendored `queue_tasks` is the unguarded FAIL write for "no rows inserted" (`task_service.py:655-661`) and the `Nothing to
parse` write (`:818-826`). It runs only in plan mode, where it is a recorder: `update_by_id` appends to `doc_updates` (`canonical_plan.py:171-175`),
the installed class is `Documents(Closed)` (`:239`) and `ranges()` returns `[]` only for the exact FAIL record (`:262-282`); no DB write occurs.
The DB-writing `queue_tasks` callers (`DocumentService.run`, route handlers, `connector_service.py:599`) have no canonical root. UNSETTLED for
the future: after R2 vendors `task_service.py` at or after `f406f5400`, whether the new stamp helper bypasses the plan-mode `update_by_id`
adapter has to be read in the revendored file.

**d. Go twin: none (the shape does not hold).**
- Go's analogue of "a failed start writes FAIL" is `settlePublishFailure` (`ingestion_task_service.go:1022-1034`), called after a failed
  `enqueueTask` (`:887-890`, `:914-917`, `:935-938`, `:1008-1010`). It calls `markFailed`, a CAS: a task stopped in the meantime is STOPPED and
  `markFailed` returns nil without writing (`:617-619`), or the CAS misses and returns a conflict error (`:858-860`). `validateTransition` allows
  CREATED/SCHEDULED→FAILED and →STOPPED but nothing from STOPPED to FAILED (`:782-806`). The stop survives.
- Go has no settle, so "DONE over wiped stores" cannot follow: a STOPPED task stays STOPPED until a re-parse resets it.
- Adjacent, log only (INFERRED; `RecordTerminal`'s dedupe not read): for an already-STOPPED task `markFailed` returns nil, and
  `settlePublishFailure` still sets `task.Status = FAILED`, runs `advanceOpenLog(... Fail)` (a no-op on a closed log) and
  `recordRunTerminal(... "Task publish failed.")` (`:1028-1033`), so a STOPPED task's ledger can gain a FAIL terminal event if the stop
  finalized before the publish failure. It touches no task status and no store.

FACTS: F5b-2 is a prod RC-472 branch construct with no vendored copy and no Go twin; the nearest register entry is RC-520; Go writes FAIL
only through a CAS that cannot overwrite STOPPED.
OPEN: (1) extend RC-520 or new (lead). (2) Re-check plan mode's reach after R2 vendors RC-472. (3) The `settlePublishFailure` log-only note needs
`RecordTerminal`'s dedupe read before it is called a defect.

---

## Impact checked
Run in `/home/jo/rf/ragflow_go` (CLI `codegraph`), full untruncated results unless noted:
- `codegraph callers StartParseDocuments` — 13 callers: test functions (`TestStartParseDocumentsSerializesConcurrentReruns`,
  `..._ApplyKBMergesDatasetParserConfig`, `..._EnqueuesIngestionTask`, `..._ApplyKBPersistFailureNamesDocument`,
  `..._FailsBeforeClearing`, `..._ApplyKBUsesDatasetDefaults`, `TestStartParseDocumentsSupersedesQueuedRun`), the test helper `startParse`
  (`document_reparse_test.go:362`), and production `updateSyncDocument` (`sync_document.go:273`), `insertSyncDocument` (`:187`), `Ingest`
  (`document_ingest.go:178`), `ensureSyncDocumentPostWrite` (`:440`), `ChunkService.Parse` (`chunk/chunk.go:867`, a reference).
- `codegraph callers HoldRunLease` (7), `codegraph callers GuardForkDocuments` (9), `codegraph callers DocumentService::Upsert` (4: three tests and
  `service/sync_document_sink.go:55`).
- `codegraph callers TaskService::get_task`, `... get_task --file vision_sidecar/vendor/api/db/services/task_service.py`, `callers collect --file
  ...task_executor.py`, `callers handle_task --file ...task_executor.py`, `callers task_manager` (one caller, `main` `:3920`).
- `codegraph callers DocumentService::update_progress` (one non-test caller, `ragflow_server.py:66`), `callers trigger_enrichment_backfill_on_config_change`
  (production caller `document_api.py:385`; the rest are tests), `callers DocumentService::_maybe_queue_artifact_enrichment`,
  `callers _resweep_artifact_enrichment` (the first output hid the production call sites under the test filter; the sites were then
  taken from `rtk grep -rn "_resweep_artifact_enrichment\|_maybe_queue_artifact_enrichment(" --include=*.py .` in `vision_sidecar/vendor`, excluding `/test`).
Grep/Read for literals: `_stamp_fail_unless_in_flight` (no match), `doc_updates` and `handle_task` in `canonical*.py`, `documentIngest`/`buildDocumentIngestPayload`
over `web/src` (23 lines, read in full), `documents/ingest` over `web/src`, VALID filters in vendored `document_service.py`, `MaxDeliver` in
`internal/engine/nats/nats.go`, the register headings for RC-480/481/482/486/487/491/494/513/514/517/520.
Not run: `codegraph impact` (nothing changed here), Serena `find_referencing_symbols`. Go writers of task status were enumerated by
`grep markFailed|MarkFailed` over `internal/` and read at each site; a status write through a method value would not appear in that grep
(none seen at the CAS helpers `transition`/`transitionFrom`).
