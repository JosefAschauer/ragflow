# Twin audit: prod R3 candidates (1)-(5) against ragflow_go

Read-only auditor, 2026-12-06. Lab tree `spike/go-qdrant-rc1`. Source: prod `enumeration_r3_no_rows_wipe.md` (r2, d82631d91)
and `enumeration_r3_sol_r1.md`. Prod line numbers are the enumeration's (prod HEAD 00365f069). I did not re-read prod
source; the vendored copy is an older snapshot, so its lines differ. No tests, builds, docker or network.

## Common reach facts (all verified by codegraph callers plus reads)
- R-route: every vendored caller of the defective helpers is an `api.apps` route handler, the settle tick, a script, or
  the executor cleanup:
  - `_delete_document_indexes_for_reparse` (document_api.py:88): `_run_sync` at document_api.py:1671, :1797, :1939.
  - `_delete_document_indexes_for_reparse` (chunk_api.py:263): `parse` chunk_api.py:369, `stop_parsing` :426.
  - `delete_vision_points_by_doc_id` (vendor `document_service.py:92`): the two helpers above (document_api.py:96,
    chunk_api.py:267), `reset_document_for_reparse` (document_api_service.py:191), canvas `rerun` (canvas_app.py:346),
    `rerun_agent` (agent_api.py:1301), `rm_chunk` (chunk_api.py:1352), `scripts/audit_vision_image_refs.py:143`,
    `_purge_document_chunks` (document_service.py:1612), `cleanup_partial_document_index` (task_executor.py:533).
  - `delete_chunk_images` (document_service.py:791): `reset_document_for_reparse` (document_api_service.py:204),
    `rm_chunk` (chunk_api.py:1350), `_purge_document_chunks` (document_service.py:1602),
    `cleanup_partial_document_index` (task_executor.py:511).
  - `_purge_document_chunks` callers: `remove_document` (document_service.py:759, a route) and `_sync_progress` (:1770);
    `_sync_progress` is the settle tick under `update_progress`, whose only caller is `vendor/api/ragflow_server.py:66`
    (process entry, no canonical mode). Same as `twin_c3_family.md` R-settle.
- The one canonical path that reaches a defective function: `canonical_index.py:954` `executor.run_vision_sidecar` ->
  `vendor/rag/svr/task_executor.py:1845,1854` -> `cleanup_partial_document_index` (task_executor.py:508) ->
  `delete_chunk_images` / `delete_vision_points_by_doc_id`. GUARD: `canonical_index.py:533`
  (`executor.cleanup_partial_document_index = keep_partial_index`, `:517-520`, returns None) replaces the function by
  name before the call, and the module-global lookup resolves to the replacement. `do_handle_task` (:3542, the other
  caller) has no canonical caller (grep of `canonical*.py` for `do_handle_task`/`handle_task` finds nothing).
- No `canonical*.py` file calls `delete_chunk_images`, `delete_vision_points_by_doc_id`, `queue_dataflow`,
  `_delete_document_indexes_for_reparse`, `_purge_document_chunks` or `reset_document_for_reparse` (grep, supporting
  only: the reach argument is the call paths above).
- Go owns the routes (`internal/handler/document.go`, see `twin_c3_family.md` R-route), so each item needs a Go twin check.

## Go re-parse paths (the twin surface for items 1-5)
There is no separate Go chunk-route re-parse cleanup. The Go re-parse entry points:
- `StartParseDocuments` (`internal/service/document/document_parse.go:121`) -> `clearParseResults` (:416; call at :161).
  Other callers: `updateSyncDocument` (`sync_document.go:273`). `clearDocumentParseResults` (:371) also reaches it.
- Fork PATCH reset: `e.guard.Purge()` (`fork_document_update.go:405`).
- Both begin with `forkrun.GuardForkDocuments` (`document_parse.go:436`; `fork_document_update.go:303`). Its `Purge`
  (`forkrun/purge.go:491-498`) runs `EnginePurger.PurgeDocument` (`purge.go:78-160`) for each fork-profile target only; a
  dataset with no fork profile gets the no-op guard (`purge.go:501-503`).

---

## Item 1: re-parse routes never delete chunk images (RC-485 extension)

a. Prod: the re-parse routes (`chunk_api.py:372-374`; `document_api.py:1694-1696` delete=true; `:1820-1822` batch; canvas
   `rerun` `canvas_app.py:340-361`; `rerun_agent` `agent_api.py:~1300-1321`) delete text and vision by `doc_id` through the
   swallowing/raising helpers and never call `delete_chunk_images`. The image ids live in the rows just deleted, so the
   images become unfindable. Only `chunk_api.py:1355` (`rm_chunk` delete-all) calls it (enumeration Q1, r2 "Verdict" 3 and 4).

b. Dedupe: partly. RC-485 (register line 8459) covers the reset's scan ORDER (`document_api_service.py:267-294`) and S9,
   not the re-parse routes that never scan. RC-492 (line 8695) and RC-495 (line 8752) cite RC-485 for the Go side. No
   entry names "re-parse routes never delete images". The gap is an extension of RC-485.

c. Vendored reach: NOT reached. The vendored helpers `_delete_document_indexes_for_reparse` (document_api.py:88-103,
   chunk_api.py:263-272) call no `delete_chunk_images` (read both bodies) and their callers are route handlers only
   (common facts, R-route). canvas `rerun` (canvas_app.py:340-366) and `rerun_agent` are `api.apps` handlers.
   Call path from a canonical mode: none found. No guard needed beyond R-route; Go twin below.

d. Go twin:
   - Fork-profile datasets: NO. `PurgeDocument` reads text image refs (`purge.go:255-272`, `imageRefs`, called at :86)
     and vision image ids (`VisionDocumentImageIDs`, `vision_lifecycle.go:155-190`, called at purge.go:93) BEFORE it removes
     objects (:118-122), the text rows (:123-127) and the vision points (:128-132).
   - Non-fork (upstream-kind) datasets: PARTIAL, already RC-485/RC-495. `clearParseResults` calls
     `deleteDocumentGeneratedChunks` (`document_parse.go:488`) before `deleteDocumentChunkImages` (:491), so hidden
     (`available_int < 1`) rows lose their images. The visible-row scan runs before `deleteSourceChunks` (:494). Registered
     under RC-485 (Go twin text) and RC-495. Not a new shape.
   - The Go reparse caller `updateSyncDocument` goes through `StartParseDocuments`, so it shares both of the above.

FACTS: vendored helpers never reach `delete_chunk_images`; no canonical path reaches them; Go fork purge reads image refs
before deleting; Go non-fork clear scans images but after the generated-row delete (RC-485/RC-495).
OPEN: whether the Go `deleteDocumentChunkImages` selects `display_img_id` (it selects `id,img_id,compile_kwd` only,
`document_parse.go:932`); a chunk with only `display_img_id` would leak. Not traced into `chunkImageStorageKey`
(document_parse.go:~972) and not checked against what the Go pipeline writes. UNSETTLED.

---

## Item 2: `delete_chunk_images` stops at the first image-less page

a. Prod: `delete_chunk_images` ends on `if not fields: break` (`document_service.py:878-885`); `get_fields` drops hits with no
   `img_id`/`display_img_id` (`qdrant_conn.py:2102-2115`), so one full page of 1000 image-free chunks ends the scan and later
   images leak while `cleanup_ok` stays True (sol r1 #3, P4).

b. Dedupe: EXACT DUPLICATE. RC-496 (register line 8759; "Lab: D", sol r1 F1-F4 applied, `rc496_sol_r1.md`). It already covers
   vendored lines (`qdrant_conn.py:1981-2003`, scan loops `document_service.py:791-825`) and the Go twin. Index
   line 107 lists it too. Nothing to add.

c. Vendored reach: same code present (document_service.py:791-825 read: text loop `if not fields: break` at :803-804, vision
   loop at :820-821). Callers: route handlers, settle, `cleanup_partial_document_index`, and the only canonical hop is
   guarded: `canonical_index.py:954` -> `task_executor.py:1845,1854` -> `cleanup_partial_document_index`, replaced at
   `canonical_index.py:533`. Not reached.

d. Go twin: NO (per RC-496, re-read here).
   - `deleteDocumentChunkImages` (`document_parse.go:921-966`) stops on an empty RAW page (`len(result.Chunks)==0`, :945) or on
     `Total` (:963), never on a projection, and keeps scanning past rows with no image (`continue`, :950-956).
   - Fork `imageRefs` (`purge.go:255-272`) is one `Search` with `Limit: 1<<30` and no stop rule; `VisionDocumentImageIDs`
     scrolls to the cursor end (`vision_lifecycle.go:176`, `scrollMatching` :31-59).

FACTS: duplicate of RC-496; Go loops stop only on raw-empty or total.
OPEN: none new. (I did not re-verify RC-496's claim that `ChunkStore.Search` routes to `list`; that is RC-496's review.)

---

## Item 3 (SUSPECTED): legacy vision delete runs only when the kb_id delete returned 0

a. Prod: `delete_vision_points_by_doc_id` (`document_service.py:156-158`) retries the delete without `kb_id` on the legacy
   tenant-wide collection only when the `kb_id` delete returned 0. A legacy collection that holds points for the document both
   with and without `kb_id` keeps the kb-less ones, with no error (`qdrant_conn.py:2025-2055`). Incidence unmeasured.

b. Dedupe: none. grep of the register for `delete_vision_points_by_doc_id` finds no defect entry. Hits are only reach
   notes (lines 2821, 2994) and RC-485's text. No RC names the "== 0" gate.

c. Vendored reach: the code is present and identical in shape:
   `vendor/api/db/services/document_service.py:92-120`: `if current_deleted == 0 and collection_name == vision_index_name(tenant_id)`
   then `delete({"doc_id": doc_id}, collection_name, None)`. Every caller is a route, the settle tick, a script, or the
   executor cleanup (common facts). The one canonical hop (`canonical_index.py:954` -> `cleanup_partial_document_index`) is
   replaced at `canonical_index.py:533`. Not reached from a canonical mode. Also gated first on `settings.DOC_ENGINE_QDRANT`
   (:98).

d. Go twin: NO.
   - `DeleteVisionDocumentPoints` (`internal/engine/qdrant/vision_lifecycle.go:124-150`) deletes the per-dataset collection
     with a verified delete, then ALWAYS calls `DeleteLegacyDocumentPoints` (:148), which deletes by `doc_id` alone
     (:94-104, :103), with no dependence on the first count. `deleteMatching` reads back and errors on survivors (:64-88).
   - Its only caller is `EnginePurger.PurgeDocument` (`forkrun/purge.go:128-132`). Whether the Go side skips the delete
     entirely is a different matter: `engineVision` (`purge.go:56-66`) returns nil off fork mode, and the guard targets only
     fork-profile documents (`GuardForkDocuments`). The known fact `DropDatasetVision` (`purge.go:293-301`) skipping a dataset
     with no fork profile is the dataset-delete analogue and is not this shape. A non-fork dataset's re-parse does not touch
     vision points in Go (`clearParseResults` has no vision step).

FACTS: Go deletes legacy by `doc_id` unconditionally; vendored gate present but unreached.
OPEN: whether a non-fork dataset can own vision points in the lab (would be a missed vision delete on non-fork re-parse; not
the "== 0" shape). UNSETTLED, not investigated.

---

## Item 4: chunk route's reparse delete has no metadata delete

a. Prod: the chunk route has its own `_delete_document_indexes_for_reparse` (`chunk_api.py:263-273`) with text and vision
   deletes only. The document_api twin (`document_api.py:88-103`) also deletes metadata. After Phase B the chunk route still
   deletes the task rows over the metadata (sol r1 #4).

b. Dedupe: noted, not registered as a defect. RC-112 (register line 2806; 2821-2823) records "chunk_api.py:263-272 (text and
   vision only, no metadata delete; callers :369, :426)" as a reach fact for the owner-detach defect, not as its own defect.
   RC-123 (line 3022; 3041-3043) says every reset and `delete: true` re-parse deletes the user's `meta_fields` BY DESIGN and "check
   upstream intent before treating that as a defect". So the question whether metadata should survive a re-parse is open.
   No RC names the inconsistency between the two helpers.

c. Vendored reach: present. `vendor/api/apps/restful_apis/chunk_api.py:263-272` has no metadata delete (read);
   document_api.py:96-103 has it. Callers: `parse` (:369) and `stop_parsing` (:426) route handlers. Not reached from a
   canonical mode.

d. Go twin:
   - Fork-profile datasets: NO inconsistency. Every Go re-parse path goes through `guard.Purge()` -> `PurgeDocument`, which
     deletes the document metadata (`purge.go:136-145`, `DeleteMetadata({"id": docID}, tenantID)`).
   - Non-fork datasets: the shape HOLDS in the sense that `clearParseResults` (`document_parse.go:416-504`) never deletes
     metadata. (Grep: `DeleteMetadata` has no caller in `document_parse.go`; the only product callers are `purge.go:143`,
     `document_metadata.go:141`, `user_delete.go:527`, `dataset/crud.go:1108`.) But Go does this on EVERY re-parse path, so it
     is one consistent behaviour, not a route inconsistency. Whether it is a defect depends on the RC-123 intent question.
   - `internal/service/document/document_metadata.go:141` is the explicit "delete entire document metadata" operation, not a
     re-parse step.

FACTS: Go has one re-parse cleanup per dataset kind; fork deletes metadata, non-fork never does; no chunk-route twin exists.
OPEN: upstream intent (RC-123) for whether a re-parse keeps metadata, and whether the non-fork Go parse rewrites metadata on
the next run.

---

## Item 5: extension of the queue_dataflow entry (P9): rows deleted, no store delete

a. Prod: `queue_dataflow` (`task_service.py:1182-1184`) runs a bare `Task.delete()` by `doc_id`, then `begin2parse`, then the
   insert, and deletes no stores. A raise after the delete ends FAIL with no rows and the prior stores intact
   (`document_service.py:2534-2544`). On success the pipeline task writes beside the leftovers without `_queue_tasks`.
   Reached through `DocumentService.run` when the document has a `pipeline_id` (`document_service.py:2529-2531`), so also from
   `/run` without `delete`.

b. Dedupe: related, not covering. RC-484 (register line 8443) covers only the ignored failed enqueue (RUNNING forever), not
   the missing store delete or the FAIL-with-no-rows state. It also says "Check `queue_tasks`/`queue_dataflow` re-parse
   entries" in RC-100 (line 2403; a different gap, the enrichment cancel flag). No RC covers P9's shape.

c. Vendored reach: present. `vendor/api/db/services/task_service.py:974-1006`: `TaskService.model.delete().where(doc_id == doc_id).execute()`
   (:995), then `DocumentService.begin2parse` (:996), then `bulk_insert_into_db`, with no store delete. `DocumentService.run`
   (document_service.py:2193) calls it at :2211 when `pipeline_id` is set. The vendored `run` catches the exception and, if no
   unfinished task row remains, writes `run=FAIL, progress=-1` and re-raises (document_service.py:2213-2224).
   `queue_dataflow` callers (codegraph): canvas `rerun` (canvas_app.py:366), `rerun_agent` (agent_api.py:1322),
   `DocumentService.run` (:2211). `DocumentService.run` callers per `twin_c3_family.md` item 5: route handlers, the Python
   syncer (`connector_service.py:599`) and a script. In plan mode the DocumentService surface has no `run`
   (`canonical_plan.py:239-242`). Not reached from a canonical mode.

d. Go twin:
   - The P9 shape (a distinct dataflow path that deletes rows and no stores): NO. Go has one entry for every parse,
     `StartParseDocuments` -> `clearParseResults` (`document_parse.go:161`), pipeline or not, and it always clears the stores
     (fork: `forkGuard.Purge()` :459; non-fork: :488-494). The enqueue failure case is RC-484's Go row
     (`settlePublishFailure` -> `markFailed`).
   - A Go-native R3-shaped residual exists, pre-existing and partly registered: in `clearParseResults` the order is
     `resetDocumentTasks` (:465 region, after the `Purge` at :459) and counters, THEN (non-fork) the store deletes at :488-494.
     For non-fork datasets the rows go first, so a store-delete error leaves the document UNSTART with chunks left
     (`twin_c3_family.md` item 6 already records this; RC-472-class). For fork datasets the order is the reverse (RC-493).
     Both are already registered (RC-493 line 8705; the non-fork note is in `twin_c3_family.md` item 6 caveat).

FACTS: vendored `queue_dataflow` has no store delete, unreached; Go has no separate dataflow path and always clears stores.
OPEN: prod Q4 (does the dataflow executor wipe by `doc_id` before it writes); in the lab, the Go pipeline's write beside
leftovers on a non-fork dataset after a failed store clear was not traced.

---

## Impact checked
Run in `/home/jo/rf/ragflow_go`:
- `codegraph callers _delete_document_indexes_for_reparse`
- `codegraph callers delete_vision_points_by_doc_id`
- `codegraph callers delete_chunk_images`
- `codegraph callers queue_dataflow`
- `codegraph callers cleanup_partial_document_index`
- `codegraph callers _purge_document_chunks`
- `codegraph callers update_progress`
- `codegraph callers StartParseDocuments`
- `codegraph callers clearParseResults`
Grep/Read for literals: register entries (RC-485, 496, 484, 112, 123, 493), `canonical*.py` greps for the vendored function
names, Go `forkrun/purge.go`, `engine/qdrant/vision_lifecycle.go`, `service/document/document_parse.go`. A missed site would
be a callback or method-value reference (codegraph misses those); I saw `[references]` edges for `cleanup_partial_document_index`
and handled them.
