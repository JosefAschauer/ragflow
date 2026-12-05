# Trace E3: where Go settles a fork document's DONE (read-only trace, HEAD b91015db0)

Headline: Go has NO document `run` column writer and no `run` field. `entity.Document` (internal/entity/document.go:22-48) declares no Run; the Go list query asserts it never adds the legacy column (internal/dao/document_test.go:243-245). A document is "DONE" in Go as the conjunction of (newest/only ingestion_task.status = COMPLETED) and (document.progress = 1). Nothing compares a task stamp with the dataset generation: IngestionTask has no generation stamp field (internal/entity/ingestion_task.go:20-48; only `pipeline_log_id` at :38), and ForkDatasetProfile.SettingsGeneration (internal/entity/fork_profile.go:33) is read by the runner and fenced at index time only.

## Q1. Every Go writer of document `run`

VERDICT: none in production Go. Zero struct-field, map-literal, UpdateColumn or raw-SQL writers of document.run exist.

ROWS: (none). Production hits for "run" are all READS or unrelated:
- internal/dao/document.go:166-178 buildDocumentListIngestionStatusExpression: SELECT-only CASE over `document.run`, used only when `db.Migrator().HasColumn(&entity.Document{}, "run")` (legacy column present in a migrated DB). Read-only.
- internal/dao/document.go:376 `case "run", "ingestion_status"`: ORDER BY mapping, read.
- internal/handler/document.go:758-760: query-param filter `run`/`run_status`/`ingestion_status`, read.
- internal/forkquery/labdata/{export.go:47,407,646; columns.go:250}: lab export tool reads `run` from a MySQL dump (`run != "3"` filter), no write.
- internal/ingestion/forkindex/enrichment.go:509-513: not a DB write; a synthetic JSON `{"run": "1"|"3"}` served to the sidecar by the enrichment gateway (see Q2).
- internal/ingestion/forkrun, internal/ingestion/service: no `run` write (matches E3 prior grep).
- Sidecar: vision_sidecar/canonical_enrich.py:532 builds `SimpleNamespace(run=body["run"])` from the gateway body; `update_by_id` only admits the version field (canonical_enrich.py:535-538). The vendored Python document_service.py (with `_sync_progress`) exists under vision_sidecar/vendor/api/db/services/ but is not on a Go-ingestor call path that writes `run` (not traced further; Go is the single mutation applier).

Test-only writers (listed, not counted): internal/dao/document_ingestion_status_test.go:43, internal/dao/document_test.go:290 (`UpdateColumn("run", ...)` seeding a legacy column).

EVIDENCE: grep over internal/ and cmd/ for `"run"`, `Run:`, `run =`, `UpdateColumn("run"` in non-test files; entity.Document fields read in full.

## Q2. What makes a fork document DONE after a successful run

VERDICT: derived at READ time, not written. Two derivations:

(a) Document list / status API (user-visible "ingestion_status"):
- handler mapDocumentListItem (internal/handler/document.go:1309-1345) takes `doc.IngestionStatus` ("COMPLETED" etc.) from the DAO row; `progress` is the stored document.progress.
- DAO: internal/dao/document.go:150-178 `latestIngestionTaskJoin` (LEFT JOIN of the newest ingestion_task per document) + `buildDocumentListIngestionStatusExpression`: `COALESCE(NULLIF(ingestion_task.status,''),'UNSTART')`; legacy `document.run` only as a fallback when no task row exists and the column exists. Also :187-204 DocumentIngestionStatus; :221-227 list; :271-302 filter counts.
- Task COMPLETED is written by the ingestor: internal/ingestion/service/ingestion_service.go:986 `completeTask` (defined :1014) -> `completeOrSettle` -> IngestionTaskService.MarkCompleted (internal/service/ingestion_task_service.go:584) -> `transition` (:842) -> IngestionTaskDAO.UpdateStatusIfCurrent (internal/dao/ingestion_task.go:64-75).
- Fork projection `projectForkDocumentList` (internal/handler/document.go:1371-1396; called :736) only adds fork config, chunk_method and artifact_enrichment_version; it does not set status.

(b) Sidecar enrichment gateway view (the only place the literal run "3" appears):
- internal/ingestion/forkindex/enrichment.go:505-513 `serveEnrichmentDocument`: `run := "1"; if g.documentCurrent(doc) { run = "3" }`.
- internal/ingestion/forkindex/enrichment.go:485-487 `documentCurrent`: `doc.Completed && doc.Done && doc.Generation == g.attempt.Enrichment.Generation`.
- Inputs: internal/ingestion/forkrun/enrichment.go:462-483 `EnrichmentRows.LiveDocument` (Completed = ingestion task status COMPLETED; Generation = task.PipelineLogID via parseGeneration :452-457; Done = document.progress == 1; Version). Task read at :437-450 `ingestionTaskOf` (one task per document).
- `current()` at :479-481 is the same triple used by the marker/sweep (parseOutcome :425-435).
- Here "generation" is the PARSE generation (pipeline_log_id), not the dataset vision/settings generation.

The two document-row writes that make progress == 1 and the counts on success:
- progress: internal/ingestion/service/fork_document.go:262-280 runForkDocument creates `newProgressSink`, `sink.Close()` forces a final flush -> progressSink.flush (internal/ingestion/service/progress_sink.go:127-144) -> DocumentService.UpdateRunState (internal/service/document/document_crud.go:200-214) -> DocumentDAO.UpdateByID (internal/dao/document.go:84-86), `Updates({"progress": p, ["process_duration"]})`. p = runProgress.Percent() (internal/ingestion/service/progress_tracker.go:96-115), clamped to 1 once all steps done (forkrun runner.go:441-442 Total, :474-499 Step).
- counts: fork_document.go:280-290 -> `e.docState.apply` (internal/ingestion/service/doc_state.go:60-87) -> DocumentService.ApplyDocCounts (document_crud.go:160-195).

## Q3. Candidate sites for a "DONE only if every ingestion task stamp == dataset generation" gate (facts only)

VERDICT: three Go sites decide "done"; none runs in one transaction with a document-row lock plus a dataset-row share lock.

ROWS:
1. IngestionTaskService.MarkCompleted -> UpdateStatusIfCurrent. internal/service/ingestion_task_service.go:584-598, :842-863, dao/ingestion_task.go:64-75. Mode: --ingestor. Context: no transaction; plain `UPDATE ingestion_task SET status WHERE id = ? AND status IN (?)` (optimistic CAS, RowsAffected == 1) preceded by a separate GetTask read. No document lock, no dataset/profile read. Caller retries up to 3 times (ingestion_service.go:1014-1024).
2. progressSink final flush -> UpdateRunState. progress_sink.go:127-144, document_crud.go:200-214. Mode: --ingestor. Context: no transaction; a GetByID read then `UPDATE document SET progress, process_duration WHERE id = ?`. No row lock. Best-effort (errors logged only). Document progress == 1 is what `Done` reads.
3. docState.apply -> ApplyDocCounts. doc_state.go:60-87, document_crud.go:160-195. Mode: --ingestor. Context: HAS a transaction (`dao.DB.WithContext(ctx).Transaction`) with `SELECT ... FOR UPDATE` on the document row (clause.Locking UPDATE, :163-166) then a counter UPDATE on document and knowledgebase; best-effort (failure only warned, doc_state.go:83-85). No dataset-profile read.
4. Read-side `documentCurrent` / LiveDocument (forkindex/enrichment.go:485, forkrun/enrichment.go:462): plain reads, no tx, no lock; derives run "3" for the sidecar only.

Related lock/fence facts:
- Per-document run lease: ingestion_service/fork_document.go `leaseForkRun` -> forkrun.HoldRunLease (internal/ingestion/forkrun/lease.go) held around the whole run; a lost lease leaves the task for redelivery (ingestion_service.go:944-950).
- Generation fence today: runner.go:445 `Output.SettingsGeneration = profile.SettingsGeneration` (read with run configuration); runner.go:985-986 `CurrentGeneration` re-reads via Store.SettingsGeneration(ctx, scope.KBID) for index-call fencing; settings route increments `fork_dataset_profile.settings_generation` under the tenant index lock (entity/fork_profile.go:28-33). Not consulted at task completion.
- ingestion_task is unique per document (uniqueIndex idx_ingestion_task_document_id, entity/ingestion_task.go:22); there is no per-task generation column to compare.
- Reset sites that write progress 0 and counters: DocumentService.resetForkDocument (internal/service/document/fork_document_update.go:485-515, document row FOR UPDATE then knowledgebase) and resetDocumentForRun (internal/service/document/... "ingestion_task_service.go:333-345" region: document row FOR UPDATE, progress 0, chunk/token 0, process_begin_at now, artifact_enrichment_version ""); document_ingest.go:205,233 progress 0 (no tx).

## Q4. FAIL on run failure; does the runner write document progress/run

VERDICT: The Go equivalent of FAIL is the TASK status FAILED (no document `run` write). forkrun/runner.go does not write document progress or run; it reports progress through the `Progress` interface (runner.go:176-180, :441-442, :474-499) and the ingestor's progressSink mirrors it into document.progress.

ROWS:
- Failure path: ingestion_service.go:975-980 `e.markFailed(...)` -> IngestionTaskService.MarkFailed (ingestion_task_service.go:604-625) -> transition to FAILED (UpdateStatusIfCurrent), emits lifecycle event; recordTerminalPipelineLog "FAIL". No tx.
- Timeout: ingestion_service.go:957-962 `markTerminalProgress` then markFailed("Task timed out."). Cancel: :952-958 markTerminalProgress then markStopped.
- markTerminalProgress (ingestion_service.go:997-1006) -> UpdateRunState(docID, -1): sets document.progress = -1 (no tx, no lock). Only the cancel/timeout paths and the early ctx-cancelled path (:921) call it; the plain failure branch (:975-980) calls only markFailed and relies on the progress sink's last flush (progress stays at the last percent, not -1).
- Runner-side document writes: none found in internal/ingestion/forkrun (only enrichment.go:494 WriteVersion = `artifact_enrichment_version` stamp, and :815 a kb_id read). Purge of FAILED/STOPPED fork documents: startForkPurgeSweep (internal/ingestion/service/fork_document.go ~:327-350, forkrun/purge.go); it works on ledger rows, not on document.run.

## Impact checked
Commands run (codegraph CLI and grep; no Go/sidecar edits):
- `codegraph callers UpdateByID` (15 definitions; DocumentDAO.UpdateByID callers confirmed via grep for the document map-literal writers)
- grep (literals/map-literal writers, which codegraph misses): `"run"`, `Run:`, `UpdateColumn("run"`, `column:run`, `"progress"`, `process_begin_at`, `UpdateRunState`, `documentCurrent`, `SettingsGeneration`, `vision_generation`, `entity.Document{}` / `Table("document")` in internal/ingestion/{forkrun,forkindex,service}
- Reads of: internal/entity/document.go, internal/dao/document.go, internal/service/document/document_crud.go, internal/ingestion/service/{ingestion_service,progress_sink,doc_state,fork_document}.go, internal/ingestion/forkindex/enrichment.go, internal/ingestion/forkrun/enrichment.go, internal/service/ingestion_task_service.go, internal/handler/document.go, vision_sidecar/canonical_enrich.py, and prod /home/jo/rf/ragflow_p1/api/db/services/document_service.py:2000-2031 (read only).
Caveats: service/ingestion_task_service.go resetDocumentForRun line numbers are approximate (:325-345 region); callers of UpdateByID on the document DAO were located via grep rather than a per-definition codegraph narrowing.
