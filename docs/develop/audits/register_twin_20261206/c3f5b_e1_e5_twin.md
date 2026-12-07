# Twin record: prod C3-F5b items E1-E5 (re-parse cleanup raise, counters, RUNNING write), 2026-12-06 (r2, after advisor check)

Read-only enumeration. Lab tree `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`. Prod source:
`ragflow_p1` `3ce4ef4dd:docs/develop/audits/aftermath_cleanup_20261204/enumeration_c3f5b_compensation.md` (closed r3).
The prod text was read in full; its table W rows and "Pre-existing findings" are the source of every (a) line below.
Prod marks every settle outcome INFERRED; so do I. Vendored lines are the lab copy under `vision_sidecar/vendor/`
(older than prod: it has no `_settle_done_gate`; `release_reparse_counters` is present; line numbers differ).
No tests, builds, docker or network were run. INFERRED = reasoned from code that was read, not traced to the last call.
No lab classes are assigned (lead's job).

Register line numbers: `docs/develop/production_bug_register.md` is modified in the working tree and shifts while other
sessions edit it. The lines below are from a grep at the end of this run (RC-99 `:2711`, RC-338 `:5967` region, RC-472
`:8082`, RC-481 `:8391`, RC-482 `:8414`, RC-485 `:8476`, RC-486 `:8509`, RC-487 `:8528`, RC-488 `:8550`, F84 line `:8609`,
RC-491 `:8694`, RC-493 `:8723`, RC-495 `:8755`, RC-506 `:8985`, RC-511 `:9122`, RC-512 `:9156`, RC-520 `:9183`); the RC id
is the stable key. RC-338's entry sits inside a larger block (`:5967-5996` at first read); only its id is load-bearing.

## Common reach facts (lab, for the vendored half of every item)

All the E1-E5 writers are route handlers or an operator script. `codegraph callers` run for this record:

| Vendored symbol | Callers (all of them) |
|---|---|
| `DocumentService.clear_chunk_num_when_rerun` (`document_service.py:1285`) | `document_api._run_sync` (`:1661` ingest, `:1792` batch), `canvas_app.rerun` (`:359`), `agent_api.rerun_agent` (`:1315`) |
| `_delete_document_indexes_for_reparse` (`chunk_api.py:263`) | `chunk_api.parse` (`:369`), `chunk_api.stop_parsing` (`:426`) |
| `_delete_document_indexes_for_reparse` (`document_api.py:88`) | `_run_sync` at `:1671` (ingest), `:1797` (batch), `:1939` (stop) |
| `release_reparse_counters` (`document_counter_service.py:21`) | `reset_document_for_reparse` (`document_api_service.py:181`), `_run_sync` `:1921`, `_release_doc_counters` (`chunk_api.py:305`) |
| `_release_doc_counters` (`chunk_api.py:296`) | `parse` (`:366`), `stop_parsing` (`:423`) |
| `_run_sync` (`document_api.py:1601`, the ingest one) | `ingest` (`:1588`); the batch and stop `_run_sync` are nested in `parse_documents` / `stop_parse_documents` (`:1810`, `:1947`) |
| `rerun_agent` (`agent_api.py:1270`), `stop_parsing` (`chunk_api.py:395`) | none (Quart routes) |
| `audit_vision_image_refs.main` (`scripts/audit_vision_image_refs.py:70`) | none in the graph; the script's `__main__` (`:148`, read directly). The file is named only by `vendor_tool.py:26`, `test_vendor.py:651`, `manifest.json:4270` and the unit test `test_reparse_stops_additive_inv219.py:286`. No `canonical*.py`, `internal/`, `docker/` or `.sh` file names it (grep of py/go/sh/yml/yaml/json, docs excluded). `codegraph callers main` is name-wide; its output was filtered, so it is not the evidence. |

**Settle reach (walked to the roots, the advisor's point).** The vendored settle `_sync_progress` (`document_service.py:1675`)
has non-test callers `update_progress` (`:1660`) and `update_progress_immediately` (`:1671`):
- `update_progress` ← `vendor/api/ragflow_server.py:66`, the API server's loop (process entry).
- `update_progress_immediately` ← `PipelineOperationLogService.create` (`pipeline_operation_log_service.py:191`), whose
  callers are: `run_dataflow` in `rag/svr/task_executor.py` (`:2566`, `:2596`, `:2624`, `:2679`, `:2694`),
  `record_pipeline_operation` (`pipeline_operation_log_service.py:334`, ← `handle_task` `task_executor.py:3637`) and
  `DataflowService._record_pipeline_log` (`dataflow_service.py:396`, ← `DataflowService.run_dataflow` ← `TaskHandler._run_dataflow`
  ← `TaskHandler.handle`, `task_handler.py:283,287`), plus tests.
- The roots of those are the executor process: `task_manager` (`task_executor.py:3841`) → `handle_task` (`:3554`) →
  `do_handle_task` / `TaskManager.run_refactored_task` (`task_manager.py:58`) / `dry_run_task` (`:109`, ← `handle_task:3584`).
  One non-executor root: `harness/oracle_run.py:275` calls `run_refactored_task` (an offline harness, not a canonical mode).
- Canonical modes construct `TaskHandler(ctx)` and call only `_run_artifact_enrichment` (`canonical_enrich.py:992`),
  `_run_visual_graph` (`canonical_vg.py:455`) and `_build_toc` (`canonical_index.py:927`), plus `ChunkService.insert_chunks`
  and `EmbeddingService.embed_chunks` (`canonical_index.py:921-933`). They never call `handle`, `handle_task`, `run_dataflow` or
  `run_refactored_task`; the `.handle(` hits in `canonical*.py` are frame workers. A grep for `PipelineOperationLogService`
  in `task_handler.py`, `chunk_service.py`, `artifact_enrichment.py`, `embedding_service.py` finds nothing.
- Result: the settle is not reached from a canonical mode. Remaining gap: codegraph's `create` caller list is static; a
  dynamic call into `PipelineOperationLogService.create` from `run_vision_sidecar` (`executor.run_vision_sidecar`,
  `canonical_index.py:954`) was not separately walked, but `create` has no caller named `run_vision_sidecar` in the graph.

**Guards that stop a canonical mode reaching an `api.apps` route.**
- Read this session: `canonical_answer.py:308-309` refuses to run if any `api.apps*` module is loaded; `canonical_validate.py:50-88`
  runs only `ROUTE_FUNCTIONS` (dataset `create`, `update`, document `update_document`, cut by `ast` up to the model call)
  plus the exec'd helpers `get_request_json`, `_coerce_request_data`, `_normalize_legacy_raptor_config`. None of `parse`,
  `_run_sync`, `rerun`, `rerun_agent`, `stop_parsing` is extracted. `canonical_index.py:915-960` (the index mode body) was read.
- Taken from the earlier twin records, not re-read now (`twin_c3f5_class.md` "Canonical mode reach map"): bootstrap `Closed()`
  for `DocumentService` and friends (`canonical_bootstrap.py:601-608`); index mode replaces `cleanup_partial_document_index`
  (`canonical_index.py:515-533`); plan mode answers `get_tasks` with None (`canonical_plan.py:183-190`); the forkquery gateway
  admits no delete (`forkquery/gateway.go:142-158`).

Result of the walk: every E1-E5 writer ends at a route decorator or a script `__main__`. No canonical mode (`index`, `enrich`,
`plan`, `vg`, `abstain`, `query`, `answer`, `probe`, `validate`, `bootstrap`, `admit`) has a call path into any of them. A
missed site would be a Python caller reached by a canonical mode that is absent from the codegraph caller lists above (a
dynamic call, `getattr` or string dispatch). I found none and did not search for dynamic dispatch beyond the guards.

## Common Go twin facts (cited by several items)

- **Go writes no `document.run`.** `entity.Document` has no `Run` field. `dao/document.go:164-178` derives the status from the
  newest `ingestion_task` row and, when a document has **no task row** and the `document` table has a legacy `run` column,
  from that column (`'3'` reads COMPLETED, `'1'` RUNNING). The fallback is deliberate and read-only
  (`TestDocumentListFallsBackToReadOnlyLegacyRun`, `dao/document_test.go:248-294`). See the legacy-run caveat in E1.
- **Go re-parse entry:** `Ingest` (`document_ingest.go:40`, `documents.POST("/ingest")`, `router.go:318`) → `StartParseDocuments`
  (`document_parse.go:121`) → `clearParseResults` (`:416`) when `delete=true` → `IngestDocuments` → `CreateForDocuments`
  (`ingestion_task_service.go:204`) → `createAndEnqueueWithKBCache` (`:872`). Chunk parse `POST /datasets/:id/chunks`
  (`router.go:436`) → `ChunkService.Parse` (`chunk.go:802`) → `StartParseDocuments` with `RerunWithDelete: true` (`chunk.go:874`).
  Batch `POST /datasets/:id/documents/parse` (`router.go:438`) → `StartIngestionTask` (`handler/document.go:1498`) →
  `IngestDocuments` directly, **no clear**. Canvas `rerun` / agent `rerun_agent`: no Go route (`router.go` has no `rerun`;
  `internal/` `rerun` hits are comments or unrelated: `harness/core/react_graph.go:53`, `syncer/task_worker.go:177`,
  `ingestion/service/fork_document.go:429`).
- **`clearParseResults` order** (`document_parse.go:416-507`): refuse RUNNING/STOPPING (`:430`); take the fork run lease
  (`:436`); admit; `forkGuard.Purge()` (`:459`); `resetDocumentTasks` deletes the task rows (`:465`; body read `:528-563`:
  settle, then `DeleteIfTerminal`, then `purgeDeletedTaskState`, rounds bounded at 8); counters (`:468`); then generated
  chunks (`:488`), chunk images (`:491`), source chunks (`:494`), `PublishDeleted` (`:503`). Every error is returned; nothing
  is stamped before it.
- **Go counters are one transaction.** `releaseDocumentCounters` (`document_parse.go:570-609`) locks the document row
  `FOR UPDATE`, zeroes the document's counters and lowers the dataset by the row's own committed counts in the same
  transaction; all-zero returns early (`:578`). `resetDocumentForRun` (`ingestion_task_service.go:330-357`) is the same
  pattern, with the comment about double application on redelivery.
- **Go task status moves by compare-and-set.** `UpdateStatusIfCurrent` (`dao/ingestion_task.go:64-75`: `WHERE id = ? AND
  status IN (?)`, success only when `RowsAffected == 1`), used by `transitionFrom` / `transition`
  (`ingestion_task_service.go:821-863`) and `markScheduledAfterPublish` (`:963`). Read.

---

## E1 — the cleanup raises on a DONE document; it stays DONE over partly wiped stores (batch, canvas rerun, agent rerun)

**a. Defect (prod).** Table W rows W4 (batch, `document_api.py:1821`), W5 (canvas `canvas_app.py:343-356`), W6 (agent
`agent_api.py:1301-1315`) write no `run` before the cleanup, so a DONE prior stays DONE when the vision or metadata step
raises; stores are partly wiped and nothing settles it (DONE with `progress == 1` is not in the settle set). Prod: "DONE over
wiped text, silent and never settled" (E1; table X rows W4 × I and W5/W6 × any).

**b. Register dedupe.** None for the E1 shape. Related, not the same (all read):
- RC-491 (`:8694`): the C3-F5b class, but only the stamp-then-clean strand and the RUNNING-to-CANCEL compensation
  (`parse_stands`). It does not name the no-stamp DONE case. Lab: D provisional.
- RC-99 (`:2711`, 2026-11-04): chunk parse stamps RUNNING, then both error exits leave RUNNING. That is W1, not W4-W6. On the
  "Go owns the route" list (`:440`).
- RC-338 (FIXED in prod; lab: "no lab whole-row writer"): canvas/agent rerun write back the whole document dict. Different
  defect, same two functions.
- RC-472 (`:8082`, incl. the 2026-12-05 widening, read): the queue-swap and its reach list (it records that the bulk route
  always wipes and the single route only with `delete=true`, and that `chunk_api.parse` and the requeue script wipe first).
  It does not name E1.
- RC-485 (`:8476`, read): the reset deletes chunks before the image scan; RC-486 (`:8509`) and RC-487 (`:8528`) (read): the
  connector refresh has no run-state guard, and commits `content_hash` early. None names these three writers.
- RC-512 (`:9156`): the rerun's id delete and image objects; RC-513..RC-520: the queue-swap family. None names E1.
- RC-511 (`:9122`, lab Go, read): a failed `clearParseResults` loses the knowledge-product deletion event on retry. It is the
  nearest Go entry to "a raise in the clear step", see (d).
- RC-493 (`:8723`, lab Go): the fork purge before the row delete leaves a COMPLETED row over an emptied fork index.

**c. Vendored reach.** Not reached: the call paths end at routes and none is reachable from a canonical mode (common facts).
Vendored shapes: batch `document_api.py:1791-1799` (DONE: `clear_chunk_num_when_rerun` `:1792`; cleanup `:1797`; rows `:1798`;
`update_by_id` RUNNING `:1799`, so no `run` write before the cleanup, as in prod); canvas `canvas_app.py:343-355` (cleanup in a
try, error returned; counters and `update_by_id` after at `:359-360`); agent `agent_api.py:1297-1311` (the same, plus
`remove_dataset_nav_doc_sync` `:1298` inside the try).

**d. Go twin.**
- Re-parse with wipe: `Ingest(delete=true)` / chunk `Parse` → `clearParseResults`. For an upstream-kind document the task rows
  are deleted at `:465` before any store step, so a raise at `:477-503` leaves no task row, hence the **derived** status
  UNSTART (`dao/document.go:165,177`), counters already released (`:468`), stores partly wiped. The error reaches the caller
  (`document_ingest.go:178-181`, `chunk.go:874-876`). A retry runs the whole clear again by document id. (RC-511: the retry
  skips the deletion event; "converges" is INFERRED, not run.)
- **Legacy-run caveat (UNSETTLED).** After `resetDocumentTasks` removes the rows, the derived status comes from the legacy
  `document.run` column if it exists (`dao/document.go:166-178`). A document that stores `run='3'` would then read
  COMPLETED over wiped stores, which is the E1 shape. Facts: the sidecar's Peewee model defines `run`, default `"0"`
  (`vendor/api/db/db_models.py:1351`) and the schema is shared, so the column probably exists in the lab DB (INFERRED, not
  queried); the lab-data import drops `run` (`forkquery/labdata/columns.go:44`); Go writes no `run`; the vendored settle that
  would write `run='3'` is not reached (common facts). So a stored `'3'` can come only from data that predates the lab or
  an import that kept the column. Missing: a read-only `SELECT run, COUNT(*) FROM document GROUP BY run` on the lab MySQL
  (not run here: no docker). The same caveat applies to E2, E4 and E5 wherever this record says "UNSTART".
- Fork-profile documents: the fork output is purged (`:459`) before the rows go (`:465`); a failure in `resetDocumentTasks`
  leaves a COMPLETED task row over an emptied fork index. That is RC-493, the only Go state of the "DONE over wiped stores"
  kind that does not depend on the legacy column.
- Batch route: `StartIngestionTask` (`handler/document.go:1498-1554`) calls `IngestDocuments` and nothing else, so it deletes
  no store. `createAndEnqueueWithKBCache` refuses an existing COMPLETED task (`document id %s already exists, status:
  COMPLETED`, `ingestion_task_service.go:919-920`) per document. No cleanup step, so no raise. Whether this refusal is the
  intended parity (prod's bulk route always wipes) is not settled here.
- Canvas / agent rerun: no Go route; no twin.

FACTS: Vendored W4/W5/W6 are not reached from any canonical mode. In Go, an upstream-kind clear raise leaves no task row and
partly wiped stores; the derived status is UNSTART unless the document stores a legacy `run` (UNSETTLED, see above). A
fork-profile failure between purge and row delete leaves COMPLETED over an emptied fork index (RC-493). The Go batch route
wipes nothing.
OPEN: (1) the legacy-`run` read on the lab DB; (2) whether the Go batch route's refusal of COMPLETED documents is intended;
(3) "no task row, partial stores" after a Go clear raise is prod's R3 shape and has no register entry of its own beyond
RC-511 (the retry's event) and RC-481's row-before-chunk order (`:8391`); (4) the Go clear was read, not exercised.

---

## E2 — chunk parse and ingest `run=1 delete=true`: a cleanup raise lets the settle write DONE over the RUNNING stamp, chunk_num 0

**a. Defect (prod).** W1 (`chunk_api.py:370`): CAS `run != RUNNING` → RUNNING, progress 0, then `release_reparse_counters`
(`:367`), then the cleanup; the raise is caught and returned (`:371-373`); rows are not deleted. W2 (`document_api.py:1695`):
unconditional RUNNING write `:1693`, the cleanup raise is not caught. The prior rows remain, so the settle sees RUNNING with
complete rows, finishes, and writes DONE through `_settle_done_gate` (`:2046-2072`): DONE with document counters 0, over
wiped text after a vision/metadata raise. Cells W1/W2 × I, IA. With no rows the document is stranded RUNNING instead.

**b. Register dedupe.**
- RC-99 (`:2711`): same writer (chunk parse stamp-then-clean, both error exits). RC-99 concludes the document is stuck RUNNING
  and refused by `reparse_blocked`, "recovery path UNVERIFIED". Prod's later enumeration finds the settle turns a
  RUNNING-with-rows document into DONE (INFERRED) and a no-rows one stays RUNNING. RC-99's conclusion is incomplete against
  the new text; I did not edit it. RC-99 is on the "Go owns the route" list.
- RC-491 (`:8694`): the compensation plan for the same writers; says nothing of the DONE outcome.
- RC-481 (`:8391`) names `document_api.py:1693` as the RUNNING stamp in a different race (reset vs ingest).
- RC-472 (`:8082`) and RC-485..RC-487, RC-512..RC-520: none names the DONE-over-stamp outcome.
So the writer is registered (RC-99); the "DONE over the RUNNING stamp, chunk_num 0" outcome is not.

**c. Vendored reach.** Not reached. Vendored `chunk_api.parse` (`:315-377`): `reparse_blocked` `:348`, atomic stamp
`filter_update` `:355-362`, `_release_doc_counters` `:366`, cleanup in try `:368-372`, `delete_tasks_for_reparse` `:373`. Vendored
ingest `_run_sync` (`document_api.py:1601-1686`): `update_by_id(doc_id, info)` `:1669` (info has `run`, `progress`, and for
delete `chunk_num` 0 / `token_num` 0, `:1612-1617`), cleanup `:1671` uncaught, rows `:1672`. Settle half: `_settle_done_gate`
does not exist in the vendored `document_service.py`; the vendored settle `_sync_progress` is reached only from the roots
walked in the common facts (API server loop, the executor's pipeline-log write), none a canonical mode.

**d. Go twin.**
- Go writes no RUNNING stamp before the cleanup: `StartParseDocuments` → `clearParseResults` first (`document_parse.go:160-164`),
  `IngestDocuments` after (`:179`). A failed clear returns the error with the task row as it was (refusal or an early error
  before `:465`) or deleted (after `:465`); there is no RUNNING document state for a settle to turn into DONE. The worker moves
  the task CREATED/SCHEDULED → RUNNING by CAS (`ingestion_task_service.go:297`).
- `chunk_num` 0 with COMPLETED: counters are released after the rows are gone (`:468`), so the document reads UNSTART with
  0 counters, subject to the legacy-run caveat (E1 d). The earlier twin record reached "NO, by order" for the same shape
  (`twin_c3_family.md` item 9).
- Concurrent re-parse during a Go clear: `lockDocumentParse` (in-process mutex, `document_parse.go:45-62`), the fork run lease,
  and the RUNNING/STOPPING refusal (`:430`). Not re-analyzed.

FACTS: Vendored W1/W2 not reached. Go has no pre-cleanup RUNNING write, so the settle-over-stamp outcome has no twin; the
nearest Go states after a raise are "no task row" (UNSTART unless a legacy run is stored) or, for fork output, RC-493.
OPEN: (1) RC-99's "stuck RUNNING" versus prod's "settles to DONE" for the rows case: the lead decides whether to annotate RC-99
or register the DONE outcome; (2) prod's settle outcomes are INFERRED, not exercised; (3) the legacy-run read (E1).

---

## E3 — counters decremented twice: batch retry (`:1816` vs `:1823`); ingest delete=true zeroes the document but subtracts the dataset only from DONE

**a. Defect (prod).** W4: `clear_chunk_num_when_rerun` (dataset only) runs for a DONE document at `:1815-1816`, before the cleanup;
the document's own counters are zeroed only at the RUNNING write `:1823`, after the cleanup. A raise between them leaves the
document counters intact; a retry subtracts the same figures from the dataset again. Second half (prod F8): W2 zeroes the
document counters on every delete re-parse (`info` at `:1693`) but subtracts the dataset only when the stored run is DONE
(`:1684-1685`), so a FAIL / CANCEL / UNSTART document's counts stay in the dataset total.

**b. Register dedupe.** None. Searched the register untruncated (`rtk proxy grep -i "double|twice|decrement|clear_chunk_num|
release_reparse|counter"`): no entry covers either half. Hits read and rejected: RC-79 (`:2584`, ES timeout under-count in
`chunk_api`), RC-321 (`:5884`, `delete_user_data` and `doc_num`), RC-472 widening (`:8108`, "counters go to 0" after a text
delete with no raise), the RC-59 / RC-99 / reset text (counters released before an error exit), RC-511 (`:9126`, "clears counters"
in the Go clear order). Nothing about a double decrement.

**c. Vendored reach.** Not reached. Vendored batch `_run_sync` (`document_api.py:1791-1799`): DONE → `clear_chunk_num_when_rerun`
`:1792`, `info` sets `chunk_num`/`token_num` 0 (`:1794-1795`) but the write is `update_by_id` at `:1799`, after the cleanup `:1797`:
the defect shape holds in the lab copy. Vendored ingest (`:1660-1669`): `clear_chunk_num_when_rerun` only
`if all([rerun_with_delete, doc.run == DONE])` (`:1660`) while `info` zeroes the document counters for every delete re-parse
(`:1613-1617`): the second half holds too. `clear_chunk_num_when_rerun` (`document_service.py:1285-1297`) subtracts the document
row's current counts from the dataset with no lock and no document zero. Callers: the four route sites in the common table
(`canvas_app.py:359` and `agent_api.py:1315` call it after the cleanup and before the document write). No canonical mode
reaches any of them.

**d. Go twin.** The defect shape does not hold.
- The only Go re-parse counter path, `clearDocumentAndKBCountersForRerun` → `releaseDocumentCounters` (`document_parse.go:509-513`,
  `:570-609`), locks the document row `FOR UPDATE`, zeroes the document and lowers the dataset by the read figures in one
  transaction; a retry finds zeros and returns early (`:578`). It has no DONE condition, so there is no "dataset subtracted only
  from DONE".
- Pin: `TestClearDocumentParseResultsIsIdempotentForStaleDocSnapshot` (`document_test.go:3859-3887`) clears twice from a stale
  snapshot and requires zero document and dataset counters. (Read, not run.)
- Run-start path: `resetDocumentForRun` (`ingestion_task_service.go:330-357`), same transaction pattern.
- Adjacent: `DocumentService.clearKBChunkNumWhenRerun` (`document_parse.go:611-619`) subtracts a snapshot document's counts from the
  dataset without zeroing the document (the vendored shape). `codegraph callers`: none; a grep of `internal/` finds only the
  definition. Dead code (a deletion candidate under the "legacy is liability" rule), not a live defect.
- Other Go dataset-counter writers use clamped expressions (`ingestion_task_service.go:353-354`, `chunk.go:1898-1913`,
  `document_crud.go:191-192`); `DecreaseDocumentNum` (`dao/kb.go:461-469`) subtracts unclamped and was not traced to its callers
  (document delete; not a re-parse path).

FACTS: Vendored E3 (both halves) is not reached. Go's re-parse counter release is atomic, idempotent and pinned
(`document_test.go:3859`); one dead Go method has the vendored shape and no caller.
OPEN: (1) `clearKBChunkNumWhenRerun` has no caller: delete or keep; the lead decides (not a live defect); (2) `DecreaseDocumentNum`'s
unclamped subtract was not traced.

---

## E4 — `scripts/audit_vision_image_refs.py --requeue`: no refusal; counters change without a dataset release; rows deleted before stores; a raise leaves RUNNING with no rows

**a. Defect (prod).** W7, `audit_vision_image_refs.py:138-157`: no `reparse_blocked` check; unconditional RUNNING, progress 0,
`chunk_num`/`token_num` 0 on the document with no dataset release (`:149`); `delete_tasks_for_reparse` (`:153`) before the store
deletes (`:154-156`), and a strict `get_vision_generation` read at `:151-152` between; any raise exits the script leaving RUNNING,
no rows, counters 0, dataset counters not released, partial stores. Not in the settle set. Prod R3 P10.

**b. Register dedupe.**
- RC-506 (`:8985`): the same script, a different defect (`obj_exist(bucket=, filename=)` TypeError reads as "missing", so
  `--requeue` purges). Lab: D, "No canonical or Go caller".
- F84 line (`:8609`, in RC-488's lab block): the script `--requeue` delete behind the swallowed `index_exist`, D, root is the
  script's `__main__` (`:148`).
- RC-59 (`:2398` region, the 2026-11-02 update): lists the script among the re-parse entries that need the additive-run stop.
- The E4 defect itself (no refusal, no dataset release, rows before stores, stranded RUNNING): none.

**c. Vendored reach.** Not reached (no caller; operator tool). Vendored script (`vision_sidecar/vendor/scripts/audit_vision_image_refs.py`,
read whole): `main` `:70`; the `--requeue` body `:128-145`. The lab copy is older than prod's (no `get_vision_generation` read, no
`reparse_blocked`) but has the E4 shape: `update_by_id` RUNNING with `chunk_num`/`token_num` 0 at `:139`, `delete_tasks_for_reparse`
`:140`, then the text delete `:141-142` and `delete_vision_points_by_doc_id(raise_on_error=True)` `:143`, then `run` `:144`; no
dataset counter release; no refusal. No `canonical*.py`, Go, shell or compose file names the script.

**d. Go twin.** No requeue-on-missing-blob path exists (`twin_c3f5_class.md` row F84). The parts of the defect:
- No refusal: Go refuses RUNNING/STOPPING (`document_parse.go:430`) and takes the run lease in every clear.
- Counters: one atomic release (E3 d).
- Rows before stores: for upstream-kind documents the clear deletes the rows (`:465`) before the stores (`:488-503`) with no
  RUNNING stamp, so a raise leaves "no task row, partial stores" (E1 d, with the legacy-run caveat); for fork output the stores go
  before the rows (RC-493). RC-511 (`:9122`) is the register's note on the retry of this path (event lost).
- A document status stuck RUNNING with no rows cannot be written in Go (no RUNNING stamp), except through a stored legacy
  `run='1'` (UNSETTLED, E1 d).

FACTS: The vendored script is not reached and has no lab caller; its `--requeue` shape holds in the lab copy. Go has no twin of the
requeue; the counter and refusal parts are clean in Go; the rows-before-stores order exists in Go without a status stamp.
OPEN: whether prod's R3 P10 shape is tracked as one lab "no rows with partial stores" item across E1/E4 Go residuals (RC-511,
RC-481 residual); the lead decides.

---

## E5 — the ingest RUNNING write `document_api.py:1693` is unconditional, not a CAS

**a. Defect (prod).** W2 writes `update_by_id` RUNNING, progress 0, `chunk_num`/`token_num` 0 with no predicate. W1 (chunk parse
`:355-366`) uses `filter_update` with `run != RUNNING`. Two concurrent ingests of one document both proceed (E5). Only the
settle's gate and the refusal predicate (`:1650-1655`, `run == RUNNING` only) stand in front.

**b. Register dedupe.** None for E5. Related: RC-481 (`:8391`) cites `document_api.py:1693` as the RUNNING stamp that a reset's
unconditional UNSTART write overwrites (pre-commit half closed by prod C3). The finding that two ingests both proceed has no entry.
RC-482 (`:8414`) is about stale status writes after task-row updates, not the ingest stamp. RC-472 widening (`:8082` block) names
the ingest route's `delete` default, not the stamp.

**c. Vendored reach.** Not reached (route; common facts). Vendored ingest `_run_sync`: guard `:1627-1631` (refuses RUNNING or
SCHEDULE, and FAIL/CANCEL with prior rows), then `DocumentService.update_by_id(doc_id, info)` at `:1669`, unconditional. The `doc.run`
check at `:1627` reads the document loaded at `:1622`, so it is check-then-act in the lab copy too.

**d. Go twin.** The defect shape does not hold for a status write, because Go writes none.
- Status is the task row's. Task writers are compare-and-set (`UpdateStatusIfCurrent`, read). A second concurrent
  `createAndEnqueueWithKBCache` for the same document sees the first's row: CREATED re-enqueues the same task (`:882-891`),
  SCHEDULED or RUNNING falls to the default refusal (`:919-920`), FAILED/STOPPED re-queue through `transition` (a CAS, `:894`).
  (The no-row case: `Create` at `:924` has no unique-per-document guard I read; the `GetByDocumentID` check at `:873` is a read before
  the insert, so two first creates racing is INFERRED possible and not traced.)
- Fork-profile documents serialize on the run lease (`GuardForkDocuments`, `document_parse.go:436`), and every clear is serialized
  in-process by `lockDocumentParse` (`:131`, `document_ingest.go:225`).
- `Ingest` does write `document.progress = 0` through `UpdateByID` with no predicate: on the cancel path after `CancelDocParse`
  (`document_ingest.go:204-209`) and, for any `run` other than 1 and 2, after the optional delete-only clear (`:232-237`).
  `progress` is a document-level display counter, not the status. INFERRED, not traced: whether the worker's `markTerminalProgress`
  (`ingestion_service.go:997`, named by RC-482 d) can be overwritten by that write while a task is active (the delete-only clear
  refuses an active task, `:430`; the non-delete `run != 1` branch at `:232` has no active-task check).
- Cross-process residual: `documentParseLocks` is an in-process map (`document_parse.go:32-35`); upstream-kind datasets use no fork
  lease. That is the residual RC-481 already carries (`:8391`, C provisional, INFERRED).

FACTS: Vendored `:1669` is unconditional in the lab copy and not reached. Go has no document status write; task status changes are
CAS; the nearest unconditional write is `progress = 0` at `document_ingest.go:204-209` / `:232-237`.
OPEN: (1) whether the unconditional `progress = 0` write at `document_ingest.go:232-237` can overwrite an in-flight task's progress
when `run` is neither 1 nor 2 (not traced; display only); (2) two concurrent first creates for a document with no task row (`:873`
read, `:924` insert; not traced); (3) the multi-process `lockDocumentParse` residual (RC-481).

---

## Cross-item summary

| Item | Register | Vendored reach | Go twin |
|---|---|---|---|
| E1 | none for the DONE-over-wiped shape (RC-491 and RC-99 are the strand; RC-493 is the Go fork analogue; RC-511 the Go retry) | not reached (`_run_sync`, `rerun`, `rerun_agent`) | upstream-kind: no task row + partial stores, status UNSTART unless a legacy `run` is stored (UNSETTLED); fork output: RC-493; batch route wipes nothing; canvas/agent no route |
| E2 | writer in RC-99 and RC-491; DONE outcome not registered | not reached (`parse`, `_run_sync`; settle roots walked) | no pre-cleanup RUNNING write; same legacy-run caveat |
| E3 | none | not reached (both halves present in vendor) | no (atomic, idempotent, pinned); dead `clearKBChunkNumWhenRerun` has the vendored shape |
| E4 | RC-506 and the F84 line (other defects); E4 shape none | not reached (script, no caller) | no requeue path; rows-before-stores order exists without a stamp |
| E5 | none (RC-481 cites the line in another race) | not reached | no status write; task status is CAS; unconditional `progress = 0` noted |

## Impact checked

Run in `/home/jo/rf/ragflow_go`:
- `codegraph callers clear_chunk_num_when_rerun` (4: `_run_sync` x2, `rerun`, `rerun_agent`)
- `codegraph callers _delete_document_indexes_for_reparse` (2 definitions; `parse`, `stop_parsing`, `_run_sync` x3)
- `codegraph callers release_reparse_counters`, `_release_doc_counters`, `rerun_agent`, `stop_parsing`
- `codegraph callers stop_additive_runs_for_reparse` (16), `delete_tasks_for_reparse` (10; includes the audit script's `main`)
- `codegraph callers _run_sync` (3 definitions: ingest `:1601`, nested batch `:1766` and stop `:1889`)
- Settle roots: `codegraph callers update_progress_immediately` (1: `PipelineOperationLogService.create`), `_sync_progress` (9: tests,
  `update_progress`, `update_progress_immediately`), `update_progress` (4 definitions; the DocumentService one ← `ragflow_server.py:66`),
  `create --file vision_sidecar/vendor/api/db/services/pipeline_operation_log_service.py` (5), `record_pipeline_operation` (1: `handle_task`),
  `_record_pipeline_log` (1), `run_dataflow` (2 definitions), `handle_task`, `do_handle_task`, `_run_dataflow`, `dry_run_task`,
  `run_refactored_task`
- Go: `codegraph callers clearKBChunkNumWhenRerun` (0), `StartParseDocuments` (13: `Ingest`, sync document x3, chunk `Parse` via
  `startParse`, tests), `clearDocumentParseResults` (13: `Ingest` delete-only plus tests), `resetDocumentForRun` (1: `PrepareValidatedRun`),
  `UpdateByID` (15 definitions, not walked); `codegraph explore clearParseResults clearDocumentAndKBCountersForRerun StartParseDocuments`
  and `codegraph explore releaseDocumentCounters`
- codegraph misses callbacks and method values; the Go test-injected `startParseDocumentsFunc` / `prepareForkReparseFunc`
  (`chunk.go:846-868`) were read, not searched. Serena was not used.
- Reads: vendored `chunk_api.py:255-390`, `document_api.py:1598-1690,1760-1820`, `canvas_app.py:316-368`, `agent_api.py:1266-1331`,
  `scripts/audit_vision_image_refs.py` whole, `document_service.py:1278-1306`, `pipeline_operation_log_service.py:150-200`;
  `canonical_validate.py:36-105`, `canonical_index.py:915-960`; Go `document_ingest.go`, `document_parse.go:30-62,116-193,355-620,885-960`,
  `ingestion_task_service.go:200-250,286-357,821-970`, `dao/ingestion_task.go:64-75`, `chunk.go:802-890`, `dao/document.go:150-200`,
  `dao/document_test.go:225-294`, `dao/kb.go:455-470`, `handler/document.go:1490-1555`, `fork_document_update.go:466-495`; register
  RC-472 (incl. widening), RC-481, RC-482, RC-485..RC-487, RC-491, RC-493, RC-495, RC-506, RC-511, RC-99; prior twin records
  `twin_c3_family.md` and `twin_c3f5_class.md` (reused, not redone).
- Enumeration method for the register dedupe: reads of the named RC entries plus untruncated `rtk proxy grep` of the function names
  and the words double/twice/decrement/counter. A missed entry would use none of those names and describe the writer by route path only.

## Lead addendum (2026-12-06): the E1 UNSETTLED point is settled

- Read-only query on the lab MySQL (`ragflow-go-stack-mysql-go-1`, db `ragflow_go`):
  `SELECT run, COUNT(*) … FROM document …` → `ERROR 1054 (42S22): Unknown column 'run'`.
- The lab `document` table has no `run` column. So `buildDocumentListIngestionStatusExpression`
  (`internal/dao/document.go:166-168`) returns the task-status expression, and the legacy `run='3'` → COMPLETED
  fallback is never used.
- That fallback is also only the document-list status expression, not a status that any writer acts on.
- Verdict: E1 has no Go twin in the current lab schema. A deployment whose schema still carries `run` (an older
  database brought over) would re-open the question. No such import is planned
  (`project_go_lab_no_prod_data_migration`).
