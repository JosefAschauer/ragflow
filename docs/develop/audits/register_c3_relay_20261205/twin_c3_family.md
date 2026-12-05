# Twin audit: C3 family (prod-reported, pre-existing) against ragflow_go

Read-only auditor, 2026-12-05. Lab tree `spike/go-qdrant-rc1` @ 33d7fc2c3. Prod checkout HEAD is 83e4c6031,
not the e08592027 named in the brief. I used prod line numbers only as orientation and confirmed every
excerpt I relied on in prod source. No tests, builds, docker or network commands were run.

Note: the vendored sidecar tree is an older prod snapshot than e08592027. Examples: the vendored
`reset_document_for_reparse` is at `vision_sidecar/vendor/api/apps/services/document_api_service.py:140`,
and `_settle_done_gate` does not exist in the vendor tree. The reach statements below are about the
vendored code.

## Impact checked (codegraph)
- `codegraph callers` on these vendored Python symbols: reset_document_for_reparse, _sync_progress, update_progress
  (DocumentService + TaskService), update_chunk_ids, queue_dataflow, credit_task_chunks, handle_task,
  delete_chunk_images, reuse_prev_task_chunks, _settle_done_gate (not found in the vendor tree),
  duplicate_and_parse, FileService.upload_document, _run_sync_task_logic, DocumentService.run.
- `codegraph callers` on these Go symbols: clearParseResults, deleteSourceChunks, resetDocumentTasks,
  resetForkDocument, deleteDocumentChunkImages, clearDocumentAndKBCountersForRerun, IngestDocuments,
  DeleteIngestionTasksByDocIDs.
- `codegraph explore`: GuardForkDocuments, Guard.Purge, runForkDocument, sweepForkPurges (blast radius: Purge has
  11 callers, GuardForkDocuments has 9).
- Grep and Read were used for literals and bodies: UNSTART writers, the ingestion_task deleters, NATS consumer config,
  and sync_document.go / sync_runner.go.

## Common lab-reach facts (cited by several items)
- R-route: the vendored `reset_document_for_reparse` has only route-handler callers:
  `api/apps/restful_apis/document_api.py:390,400,403` (update_document) and `document_api_service.py:108,114`
  (update_chunk_method, whose caller is the same route). Every caller is under `api.apps`. canonical_answer refuses
  any `api.apps` import (`vision_sidecar/canonical_answer.py:308-309`). Go owns the route
  (`internal/handler/document.go:1746-1756` → `UpdateForkDocument`), so a Go-twin check is required (done per item).
- R-settle: the only caller of the vendored `DocumentService.update_progress` (the settle tick) is
  `vendor/api/ragflow_server.py:66`, a process entry. No canonical mode is its root, and the only `_sync_progress`
  callers are unit tests.
- R-index: index mode (`canonical_index.py:932-933` → ChunkService.insert_chunks) runs with these replacements:
  - `TaskService.update_chunk_ids` → gateway `PUT /task/chunk_ids` (`canonical_index.py:582-585,597`)
  - `TaskService.get_by_id` → gateway (`:589-594,596`)
  - `DocumentService.credit_task_chunks` → `CreditLedger.credit` (`:341-375,598`), which never raises LookupError
  - progress → `ProgressRecorder` (`:906`)

  The parse bootstrap denies `executor.set_progress` (`canonical_bootstrap.py:614,726`) and sets
  DocumentService/TaskService/KnowledgebaseService to `Closed()` (`:607-608`). The executor's
  `cleanup_partial_document_index` is replaced by `keep_partial_index` (`canonical_index.py:533`).
- R-plan: plan mode runs `queue_tasks` with `get_tasks` answering None (`canonical_plan.py:182-190`). The doc store is
  `DeniedDocStore` (`:237`), and the DocumentService surface is the four adapters (`:239-242`).

---

### Item 1 — C3: the reset keeps task rows → DONE over an empty index; C3-F2: an unchanged pipeline_id runs a full reset

**Lab reach of the vendored Python:** none. The reset is reached only through R-route, the settle tick only through
R-settle, and `reuse_prev_task_chunks` (called only from `_queue_tasks`, `vendor/api/db/services/task_service.py:799`)
is cut by R-plan: `get_tasks` returns None, so no reuse runs (`canonical_plan.py:183-190`).

**Go twin, C3 core: NO.** The prod reviewer's claim is refuted.
- `document_parse.go:425-440` (the reviewer's citation) is the RUNNING/STOPPING refusal (`:425-432`) and the
  fork run-lease acquisition (`:436-440`). It is not an UNSTART write. Go has no `document.run` column, and no Go code
  writes UNSTART to a document. UNSTART is derived when no ingestion_task row exists (`dao/document.go:165,177`).
- The Go reset deletes the rows. `resetDocumentTasks` (`document_parse.go:528-563`) supersedes a queued row,
  `DeleteIfTerminal`s a settled row (`dao/ingestion_task.go:316-325`, predicate
  `status IN (COMPLETED, STOPPED, FAILED)`), and loops until no row is left. A RUNNING or STOPPING row fails it. Both
  reset callers use it: the fork PATCH (`fork_document_update.go:408` → `resetForkDocument` `:494-496`) and the
  delete-ingest clear (`document_parse.go:465`).
- Go has no settle tick that turns a stored state into DONE. COMPLETED is written only by the worker's
  `MarkCompleted` (`ingestion_service.go:1014-1031`). Go has no `reuse_prev_task_chunks` (grep for reuse/prevTask over
  `internal/` finds nothing). A fork run purges the prior ledger and output before it writes
  (`forkrun/runner.go:404-418`).
- The non-fork upstream PATCH (`document_dataset_update.go:395-455`) never wipes the index. It writes the
  parser/pipeline fields only, so it cannot produce "COMPLETED over an emptied index".

**Go-native residual (new; not the prod shape):** the fork reset purges the stores before it deletes the rows.
- PATCH order: `e.guard.Purge()` (`fork_document_update.go:405`), then `resetForkDocument` → `resetDocumentTasks`
  (`:408`, `:494-496`).
- Clear order: `forkGuard.Purge()` (`document_parse.go:459`), then `resetDocumentTasks` (`:465`).
- If `resetDocumentTasks` fails after the purge, the newest ingestion_task row stays COMPLETED, so the displayed status
  is COMPLETED over an emptied fork index. The failure cases are:
  - a DB error;
  - a COMPLETED row whose run log does not settle (`:543-549`);
  - the 8-round bound (`:562`);
  - a lost lease.
- Recovery: the error goes back to the caller. A PATCH retry re-plans the same reset, because parser and pipeline are
  written last (`commitReset`, `:435-471`). Nothing repairs the state without a retry.
- There is also a transient window between the purge and the row delete (under the lease, so no run or enrichment can
  start in it).
- INFERRED: I found no sweep that flags COMPLETED with an empty ledger. `sweepForkPurges` only selects FAILED/STOPPED
  runs (`fork_document.go:353-365` comment).

**Go twin, C3-F2: YES (same shape).**
- `forksettings/document.go:557-567` adds `StepReset` whenever `pipeline_id` is in the body, whatever its value and
  whatever `doc.PipelineID` is. This is a faithful port of prod `document_api.py:372-373`.
- The consequence in Go is visible, not silent: the rows are deleted, so the status is UNSTART, and nothing can reuse
  the old rows. The user loses the index and must re-parse. There is no DONE over an empty index.

**Proposed class:**
- C3 core: **D**. Reach: R-route + R-settle + R-plan. Go twin refuted by `resetDocumentTasks` / `DeleteIfTerminal`,
  and Go has no settle or reuse.
- C3-F2: **C**. Trigger: prod merges a C3-F2 fix (a no-op reset when pipeline_id is unchanged); port it to
  `forksettings/document.go:557`.
- Purge-before-row-delete residual: **C**, as a new Go-native register entry. Trigger: any reset failure report, or
  the P-RC267 / C3 Go follow-up. The fix would be: delete or settle the rows (UNSTART) before `Guard.Purge`, under the
  same lease.

**Evidence:**
- `internal/service/document/document_parse.go:425-440, 459, 465, 528-563`
- `internal/service/document/fork_document_update.go:298-334, 405-408, 435-471, 494-512`
- `internal/dao/ingestion_task.go:316-325`
- `internal/dao/document.go:165-177`
- `internal/forksettings/document.go:557-567`
- `internal/service/document/document_dataset_update.go:395-455`
- `internal/ingestion/forkrun/runner.go:404-418`
- `vision_sidecar/canonical_plan.py:182-190, 237`
- `vision_sidecar/canonical_answer.py:308-309`
- prod `api/apps/restful_apis/document_api.py:348-373`

---

### Item 2 — G2: reset-vs-parse TOCTOU (stale doc.run; post-commit parse writes before the store deletes)

**Lab reach of the vendored Python:** none (R-route: `update_document` is an `api.apps` route handler).

**Go twin, fork-profile datasets: NO.**
- No stale state is read: `CheckReset` re-reads the ingestion_task row (`fork_document_update.go:314-320`) under
  the run lease, which it takes first (`:302-309`, `GuardForkDocuments` → `HoldRunLease`, `forkrun/purge.go:337-421`).
  It does not read the `doc` loaded at `:97`.
- A worker cannot move a task to RUNNING while the lease is held. `handleAndExecute` takes the same lease before
  `TransitionTaskToRunning`, and only renews the broker message on `ErrLeaseUnavailable`
  (`ingestion_service.go:577-597`).
- Every store purge, row delete, doc write and `commitReset` runs on the lease context
  (`fork_document_update.go:401-411, 449`), and `commitReset` re-checks RUNNING under a doc-row lock (`:449-470`).
- `IngestDocuments` (no lease) can queue a CREATED row mid-reset. That row is superseded by `resetDocumentTasks`, or,
  if queued after its last read, it runs only after the lease is released (documented at
  `fork_document_update.go:473-484`).
- The post-commit half is closed: no run starts before the purge ends.

**Go twin, non-fork (upstream-kind) datasets: partial, INFERRED.**
- `clearParseResults` gets a no-op guard (`purge.go:345-347`).
- Its serialization is the in-process `lockDocumentParse` (`document_parse.go:44-64`, taken in `StartParseDocuments`
  `:131-132`) plus the RUNNING refusals (`:425-432`, `:537-539`).
- Its order is: rows deleted first (`:465`), then the source chunks and images deleted (`:491-494`).
- `POST /ingestion/tasks` (`handler/document.go:1543`) calls `IngestDocuments` → `CreateForDocuments` without the parse
  lock. A task queued and started between the row delete and `deleteSourceChunks` could write chunks that the reset
  then deletes: the post-commit half, as COMPLETED over a partial index.
- INFERRED: not verified that the upstream pipeline does not itself clear doc chunks at run start. This is upstream Go
  behaviour, not fork code.

**Proposed class:**
- Fork datasets: **D** (reach R-route; Go twin closed by the run lease, with the citations above).
- Non-fork datasets: **C** (INFERRED). Trigger: upstream-kind datasets enter the go-live scope, or a report of a
  partial index after a delete-reparse. The fix would be taking `lockDocumentParse` (or a DB-level guard) in the
  `IngestDocuments` route.

**Evidence:**
- `internal/service/document/fork_document_update.go:298-334, 401-411, 435-471, 473-484`
- `internal/ingestion/forkrun/purge.go:337-421`
- `internal/ingestion/service/ingestion_service.go:577-616`
- `internal/service/document/document_parse.go:44-64, 121-182, 416-494`
- `internal/handler/document.go:1525-1556`
- `internal/service/document/document_ingest.go:21-28`

---

### Item 3 — G3 family: task -1 / doc FAIL writes separate from the task row

**Lab reach of the vendored Python:** none.
- (a) `TaskService.update_progress` callers: memory_message_service, `task_executor.set_progress` (`:302`) and
  `rag/flow/pipeline.py:102,139,176`. In the canonical parse/index runs `set_progress` is denied
  (`canonical_bootstrap.py:614,726`), TaskService is `Closed()` (`:607-608`), and progress goes to `ProgressRecorder`
  (`canonical_index.py:906`). The memory and flow callers have no canonical root: their caller trees end in
  route/worker entries. INFERRED for the full memory tree: callers were listed, not walked to the root.
- (b) The settle tick: R-settle.
- (c) The receipt (`TaskService.get_task`, prod `task_service.py:405-431`) is the Python worker's collect path. The
  canonical modes read tasks only through adapters (`canonical_index.py:589-596`; plan's `get_tasks` → None,
  `canonical_plan.py:183-190`).

**Go twin:**
- (a) No doc-level FAIL write exists; the status is the task row. `markFailed` is a CAS transition by task id that is
  a no-op on a terminal row (`ingestion_task_service.go:612-626`).
  - The one doc write separate from the task UPDATE is `markTerminalProgress` → `UpdateRunState(doc, -1)`, keyed by
    doc id with no predicate (`ingestion_service.go:997-1007`, `document_crud.go:200-214`).
  - It runs while the task is still RUNNING/STOPPING (before markFailed/markStopped, `:913-975`). Fork documents also
    hold the run lease at that point. Every reset refuses a RUNNING/STOPPING row (`document_parse.go:425-432, 537-539`;
    `fork_document_update.go:318-320`), so it cannot land over a reset.
  - Residual (cosmetic): if the terminal task write then fails, the doc shows progress -1 while the task is still
    RUNNING, until redelivery.
- (b) Go has no settle tick, so there is no stale RUNNING settle. `sweepForkPurges` re-checks under the lease (test
  `TestForkPurgeSweepRechecksUnderTheLease`). NO twin.
- (c) Go has no retry-exhaustion abandon write at all (opposite shape). The NATS consumer has `MaxDeliver: 16`
  (`internal/engine/nats/nats.go:281`). Nacks happen on DB or lease-check errors (`ingestion_service.go:579-616`), and
  after 16 deliveries the broker stops delivering.
  - The row then stays CREATED, SCHEDULED or RUNNING with no message. `ScheduleCreatedTasks` re-publishes only CREATED,
    and only at startup (`ingestion_task_service.go:975-1004`).
  - A stuck RUNNING row blocks every reset (RUNNING refusal) until a stop, and no worker finalizes STOPPING.
  - INFERRED: I found no reconciler for ingestion tasks. Grep for reconcile/requeue/stuck finds only the memory-task
    reconciler (`ingestion_service.go:310-346`).
  - This is a Go-native liveness gap, not the prod defect.

**Proposed class:**
- (a) and (b): **D** (reach as above; Go twin refuted by the task-row status model and the RUNNING refusals).
- (c): **C**, as a new Go-native entry (INFERRED). Trigger: a task observed stuck SCHEDULED/RUNNING after broker
  redelivery exhaustion, or before go-live if a NATS outage drill is in scope. The fix would be a terminal write on the
  last delivery (`NumDelivered >= MaxDeliver`), or a stale-row reconciler.

**Evidence:**
- `internal/service/ingestion_task_service.go:604-626, 975-1032`
- `internal/ingestion/service/ingestion_service.go:577-616, 900-1007`
- `internal/service/document/document_crud.go:200-214`
- `internal/engine/nats/nats.go:264-285`
- `vision_sidecar/canonical_bootstrap.py:607-614, 726`
- `vision_sidecar/canonical_index.py:906`
- prod `api/db/services/task_service.py:405-431`

---

### Item 4 — dead rollback after update_chunk_ids; a worker whose task row vanished keeps inserting

**Lab reach of the vendored Python: reached, but the defect is neutralised by the adapter.**
- Path: `canonical_index.py:932-933` → `ChunkService.insert_chunks` → `_insert_main_chunks`
  (`vendor/rag/svr/task_executor_refactor/chunk_service.py:459-511`) → `_update_task_chunk_ids` (`:537-552`) →
  `TaskService.update_chunk_ids`, replaced by the adapter at `canonical_index.py:582-585`.
- The adapter calls `gateway.set_chunk_ids` → `PUT /task/chunk_ids` (`:296-297`) → Go `serveCheckpoint`
  (`internal/ingestion/forkindex/state.go:128-165`) → `SQLTaskCheckpoint.SetChunkIDs`
  (`internal/ingestion/forkindex/sql.go:63-75`).
- `SetChunkIDs` counts the fork ledger row first and returns "task not found" when it is absent. The gateway answers
  500, and the sidecar raises `SideEffectDenied("gateway_refused")` (`canonical_index.py:283-286`). That is not
  `DoesNotExist`, so `_update_task_chunk_ids` does not swallow it: the range fails and the vendored "keep inserting"
  path does not continue.
- The dead `except DoesNotExist` rollback stays dead in the lab, but the missing-row case aborts the range instead of
  silently continuing.
- `credit_task_chunks` is `CreditLedger.credit` (no LookupError; `canonical_index.py:341-375`).
- `handle_task` (`task_executor.py:3548`) is not on any canonical path. Go owns claim, ack and terminal status
  (`fork_document.go:261-264` comment, `ingestion_service.go:517-659`).

**Go twin:** NO for the shape "row deleted under a live worker, worker acks without cleanup".
- The ledger rows (`task` table) are deleted only by `PurgeDocument` (`forkrun/purge.go:78-160`), under the run lease
  the running worker holds. A lost lease cancels the run (`purge.go:413-418`; `runTask` leaves a lease-lost task for
  redelivery, `ingestion_service.go:944-947`).
- Every live ingestion_task deleter is status-predicated and refuses RUNNING/STOPPING:
  - `DeleteIfTerminal` (`dao/ingestion_task.go:316-325`)
  - `IngestionTaskDAO.Delete`, via the remove-tasks route (`dao/ingestion_task.go:139-163`)
- `TaskDAO.DeleteIngestionTasksByDocIDs` (`dao/task.go:98-105`) is unconditional, but its callers are tests only (dead
  production code; see "Unrelated").
- INFERRED: the document-delete path (`deleteDocumentFull`) was not read for its ingestion_task delete.
- If a row did vanish under a running worker: `MarkCompleted` → not found is not a terminal-transition error
  (`ingestion_service.go:1036-1052`), so it is retried 3 times, `runTask` returns false, `safeGetTerminal` fails, and
  the message is nacked. The redelivery finds no task and acks (`:572-576`). Fork output stays tracked by its ledger,
  and the next run purges it (`runner.go:404-418`).

**Proposed class:** **D**. Reach is by call path, and the adapter turns the missing row into a range failure; Go
deleters are status-predicated or lease-serialized.

**Evidence:**
- `vision_sidecar/canonical_index.py:283-286, 296-297, 341-375, 582-598, 932-933`
- `vision_sidecar/vendor/rag/svr/task_executor_refactor/chunk_service.py:459-552`
- `internal/ingestion/forkindex/state.go:128-165`
- `internal/ingestion/forkindex/sql.go:63-75`
- `internal/dao/ingestion_task.go:139-163, 316-325`
- `internal/ingestion/service/ingestion_service.go:572-576, 1014-1052`

---

### Item 5 — queue_dataflow: rows deleted, RUNNING stamped, enqueue failure ignored → RUNNING forever

**Lab reach of the vendored Python:** none.
- `queue_dataflow` callers: `api/apps/canvas_app.py:366` (rerun), `api/apps/restful_apis/agent_api.py:1322`, and
  `DocumentService.run` (`document_service.py:2211`).
- `DocumentService.run` callers: `document_api.py:1684,1802`, `chunk_api.py:376` (all `api.apps`),
  `connector_service.py:599` (root `rag/svr/sync_data_source.py`, see item 7) and `scripts/audit_vision_image_refs.py`.
- In plan mode the DocumentService surface is the 4 adapters, with no `run` (`canonical_plan.py:239-242`), and
  `queue_tasks` does not call `queue_dataflow`. No canonical root.

**Go twin: NO.** Go has one enqueue for every pipeline or standard parse: `createAndEnqueueWithKBCache`
(`ingestion_task_service.go:872-939`).
- A publish failure runs `settlePublishFailure` → `markFailed` (FAILED + closed run log, `:1024-1036`), and the error
  is returned to the caller.
- `StartParseDocuments` checks the response (`document_parse.go:179-188`).
- If the FAILED write itself fails, the row stays CREATED, and startup `ScheduleCreatedTasks` re-publishes it
  (`:975-1004`).
- No RUNNING stamp exists before the publish (a CREATED row moves to SCHEDULED only after the publish, `:962-972`).
- Residual: a CREATED row is recovered only at a restart. Minor; already noted under item 3(c).

**Proposed class:** **D**.

**Evidence:**
- `internal/service/ingestion_task_service.go:872-1036`
- `internal/service/document/document_parse.go:179-188`
- `vision_sidecar/canonical_plan.py:239-242`

---

### Item 6 — the reset deletes text/vision chunks before delete_chunk_images scans them → leaked images

**Lab reach of the vendored Python:** none. `delete_chunk_images` callers are:
- `reset_document_for_reparse` (R-route);
- `rm_chunk` (`api/apps/restful_apis/chunk_api.py:1350`, route);
- `_purge_document_chunks` (settle, R-settle);
- `task_executor.cleanup_partial_document_index`, replaced in index mode (`canonical_index.py:533`).

**Go twin: NO.**
- Fork purge (`forkrun/purge.go:78-160`): it collects object refs from the inventory, the text-store image refs
  (`:93-99`) and the vision image ids (`:104-112`) **before** any delete. It then removes the objects (`:118-122`), the
  text rows (`:123-127`), the vision points (`:128-132`), the metadata, and last the inventory and ledger.
- Non-fork clear (`document_parse.go:488-494`): it deletes the generated (compile) chunks, then
  `deleteDocumentChunkImages` scans the still-present source chunks (`:921-960`; compile rows are skipped there
  anyway), then deletes the source chunks.

**S9 (added from prod plan_c3f5 Closure r3): the reset only logs a delete_chunk_images error and reports success**
(prod `document_api_service.py:290-294`).
- Lab reach: none, same route and settle reach as above.
- Go twin: **NO.** Both Go paths return the image-cleanup error to the caller:
  - Fork purge: `p.Objects.Remove` errors return "remove object ..." (`forkrun/purge.go:118-122`). This happens before
    the text, vision and ledger deletes, so a retry or the purge sweep can still find the objects. The purge-open
    row is finished on the next run (`runner.go:408-418`).
  - Non-fork clear: `deleteDocumentChunkImages` errors return "delete chunk images for document ..."
    (`document_parse.go:491-493`), and so does a search error inside it (`:941-944`). The request fails. Caveat: the
    task rows are already deleted (`:465`), so the document shows UNSTART with chunks and images left. That is a
    visible failure, not a reported success (RC-472-class leftovers, upstream-kind datasets only).

**Proposed class:** **D** for the image order and for S9.

**Evidence:**
- `internal/ingestion/forkrun/purge.go:78-160`
- `internal/service/document/document_parse.go:465, 488-494, 921-960`
- `internal/ingestion/forkrun/runner.go:404-418`
- `vision_sidecar/canonical_index.py:533`

---

### Item 7 — C1: connector refresh with no run-state guard; C2: content_hash written before the parse is queued, fingerprint bypass

**Lab reach of the vendored Python:** none.
- The full caller tree of `SyncLogsService.duplicate_and_parse` (`vendor/api/db/services/connector_service.py:545`) has
  one root: `_run_sync_task_logic` (`vendor/rag/svr/sync_data_source.py:234`, called from `:232`), the Python syncer
  process entry. The other caller is a unit test.
- `FileService.upload_document` callers: `duplicate_and_parse`, `doc_upload_and_parse` (document_service.py:2446) and
  `api.apps` route helpers.
- No canonical mode is a root. The lab compose files start no Python syncer or ragflow_server: grep over
  `docker/compose.go-lab.yml` and `docker/compose.go-stack.yml` for sync_data_source / ragflow_server / task_executor is
  empty. Go `--syncer` owns the sync.

**Go twin, C1: NO** with auto_parse.
- `updateSyncDocument` (`sync_document.go:211-292`) re-syncs through `StartParseDocuments` with RerunWithDelete
  (`:272-279`). That runs the RUNNING/STOPPING refusal and the fork lease before anything is written
  (`document_parse.go:425-440`).
- The hash is nulled in `BeforePurge`, after every refusal. The new source is written in `Publish`, after the clear.
  The hash is committed last, `commitSyncDocument` in `AfterEnqueue` (`sync_document.go:294-311`), fenced on the staged
  location.
- Without auto_parse, the publish runs under the parse lock only, with no run-state check (`:281-287`). It writes no
  row delete, but it changes location/size under a possibly running parse. INFERRED low impact: the fork runner
  re-checks size against the stored source (`forkrun/runner.go:338-341`).

**Go twin, C2:**
- (i) Hash before the queue: NO. The hash is committed only after a successful enqueue (`AfterEnqueue`,
  `document_parse.go:186-188`), and an enqueue failure returns before it.
- (ii) Hash committed although the run later fails, so the sync skips the doc forever: YES, same shape.
  - The hash is committed at enqueue, not at run success.
  - The next sync skips it twice over: `processDocument`'s fingerprint bypass (`internal/syncer/sync_runner.go:409-411`)
    and Upsert's hash match (`sync_document.go:96-101`).
  - `ensureSyncDocumentPostWrite` re-parses only when **no** task row exists (`:432-440`), and a FAILED row exists.
  - INFERRED that `StoredFingerprint` is the committed content_hash (the resolver was not read).
  - Whether "a failed parse is not retried by sync" is intended upstream behaviour is open.
- (iii) A raise skips the batch's later docs: NO. A per-doc error is recorded and the loop continues
  (`sync_runner.go:353-358`).

**Proposed class:**
- C1: **D**.
- C2 (i) and (iii): **D**.
- C2 (ii): **C**. Trigger: prod decides its C2 fix (hash committed at run success, or the sync re-parses FAILED
  documents). Port the same rule to `commitSyncDocument` / `ensureSyncDocumentPostWrite`.

**Evidence:**
- `internal/service/document/sync_document.go:85-120, 211-311, 416-441`
- `internal/syncer/sync_runner.go:340-362, 404-411`
- `internal/service/document/document_parse.go:160-188, 425-440`
- `vision_sidecar/vendor/rag/svr/sync_data_source.py:232-234, 284`
- prod `api/db/services/file_service.py:1105-1130`, prod `connector_service.py:570-599`

---

### Item 8 — RC-472 widening: total_page_number None → zero tasks → "Nothing to parse" after the row delete, artifacts untracked

**Lab reach of the vendored Python: plan mode reaches the zero-task verdict, but not the row delete.**
- `canonical_plan.py:3` runs the vendored `queue_tasks`, so a `PdfParser.total_page_number` of None produces an empty
  plan. This is INFERRED by call path: `queue_tasks` → page count, not walked line by line in the vendor tree.
- In plan mode `get_tasks` returns None and the doc store is denied (`canonical_plan.py:183-190, 237`), so no prior-row
  delete and no store work happen in Python.

**Go twin: an equivalent exit exists, but it runs after a full purge, so nothing is left untracked.**
- `Runner.run`: if the prior ledger is non-empty or a purge-open row exists, it calls `PurgeDocument` (points, vision
  points, objects, metadata, inventory and ledger; `forkrun/purge.go:78-160`) at `forkrun/runner.go:404-418`.
- Only then, if `len(plan.Ranges) == 0`, does it return `ErrNothingToParse` (`runner.go:419-429`), and the task is
  marked FAILED.
- A run with no prior ledger skips the purge. That is safe only if no output can exist without a ledger row. Here the
  ledger is created before any canonical range writes (`runner.go:437-440`), and objects are inventoried before they
  are stored (`runner.go:125` RecordObject).
- INFERRED: no writer of fork output without a ledger row was found.

**Proposed class:** **D** for the Go side; RC-472's lab residual is unchanged by this widening.

**Evidence:**
- `internal/ingestion/forkrun/runner.go:34-38, 395-440`
- `internal/ingestion/forkrun/purge.go:78-160`
- `vision_sidecar/canonical_plan.py:3, 183-190, 237`

---

## Unrelated findings (reported, not investigated further)
- `TaskDAO.DeleteIngestionTasksByDocIDs` (`internal/dao/task.go:98-105`) has no production caller (tests only:
  `dao/task_test.go:141-214`). It is an unconditional delete of ingestion_task by document ids, kept only as dead
  code, so it is a deletion candidate under the "legacy is liability" rule.

---

### Item 9 — C3-F5b (OPEN in prod): re-parse cleanup raising after the RUNNING stamp strands the document; CANCEL with rows refused

Prod shape (`plan_c3f5_guarded_deletes.md` Closure r3, prod 867d1a384):
- A re-parse route stamps RUNNING and then its cleanup raises (`chunk_api.py:370`, `document_api.py:1695/:1821`).
- The RUNNING→CANCEL compensation leaves an enriched DONE document stuck: `parse_stands` means settle never purges it,
  and re-parse refuses CANCEL with rows (`document_api.py:1798-1804`).
- The same applies to CANCEL from remove_document with additive rows (`document_service.py:809-812`).
- SUSPECTED: the chunk stop admits RUNNING without rows.

**Lab reach of the vendored Python:** none.
- `chunk_api.parse` and `document_api._run_sync` are `api.apps` route handlers (R-route; callers of
  `DocumentService.run` listed in item 5).
- `remove_document` and its settle are on the same route/settle roots (R-settle; not walked further: INFERRED).
- Go owns these routes, so the Go-twin check follows.

**Go twin, "cleanup fails after the run is stamped": NO, by order.**
- Go has no run stamp before cleanup. `StartParseDocuments` clears first (`document_parse.go:160-166`) and enqueues
  after (`:179-188`).
- The ingestion_task row moves to RUNNING only in the worker (`TransitionTaskToRunning`,
  `ingestion_task_service.go:290-301`).
- A failed clear returns an error with no RUNNING row written. Depending on the failed step, the document keeps its
  prior row or has none (UNSTART), and both are re-parseable.
- A failure inside a started run settles the row to FAILED or STOPPED (`ingestion_service.go:913-975`).

**Go twin, "re-parse refuses a terminal document with rows": NO.**
- The only re-parse refusals are an active task status or a busy run lease:
  - `IsActiveTaskStatus` = CREATED/SCHEDULED/RUNNING/STOPPING (`common/constants.go:73-80`);
  - `Ingest` skips active tasks (`document_ingest.go:117-121`);
  - `clearParseResults` refuses RUNNING/STOPPING (`document_parse.go:425-432`);
  - the fork PATCH `CheckReset` refuses active statuses (`fork_document_update.go:318-320`);
  - the lease is busy while a run, purge or enrichment holds it (`forkrun/purge.go:404-410`, transient).
- STOPPED (Go's CANCEL) and FAILED rows are re-queued in place (`ingestion_task_service.go:892-916`).
- Enrichment ("additive") rows are not ingestion_task rows. They never gate re-parse, and the fork purge deletes them
  (`forkrun/purge.go:151-160`).
- Go has no `parse_stands` / settle-purge analog to skip, and a fork run purges prior output itself
  (`runner.go:404-418`).

**Can a Go document still be stuck so that re-parse is refused? Yes, by one Go-native route: a STOPPING or RUNNING row
with no live broker message.**
- `RequestStop` moves RUNNING to STOPPING (`ingestion_task_service.go:415-426`). Only a worker or a redelivery
  finalizes STOPPING (`TransitionTaskToRunning` STOPPING→STOPPED, `:302-318`).
- If the message is gone (NATS `MaxDeliver: 16` exhausted, `engine/nats/nats.go:281`, or the message is lost), every
  re-parse, reset and remove refuses it: Remove refuses RUNNING/STOPPING (`dao/ingestion_task.go:141-163`).
- This is the same gap as item 3(c), INFERRED (no ingestion-task reconciler found). It is reached by broker
  exhaustion, not by a cleanup raise.
- The SUSPECTED chunk-stop case (RUNNING without rows) has no Go analog: a stop needs the task row (`RequestStop` →
  `GetTask`, `:389-394`).

**Proposed class:**
- C3-F5b shape: **D**. Go has no pre-cleanup run stamp and no terminal-with-rows refusal.
- The stuck STOPPING/RUNNING residual: **C**, the same entry as item 3(c). Trigger: a stuck task observed, or a NATS
  outage drill before go-live.

**Evidence:**
- `internal/service/document/document_parse.go:160-188, 425-432`
- `internal/service/ingestion_task_service.go:290-318, 389-426, 892-916`
- `internal/common/constants.go:70-80`
- `internal/service/document/document_ingest.go:117-121`
- `internal/service/document/fork_document_update.go:318-320`
- `internal/dao/ingestion_task.go:141-163`
- `internal/engine/nats/nats.go:281`
- `internal/ingestion/forkrun/purge.go:151-160, 404-410`
