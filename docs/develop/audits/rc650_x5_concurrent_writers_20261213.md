> Lead note (13t): copied from the explorer's scratchpad (haiku explorer, read-only, codegraph + git grep, no Serena).
> Lead spot-checks at HEAD 3041499684: F-1 holds (`internal/service/chunk/chunk.go:1322` SwitchChunks and `:1784`
> RemoveChunks have no fork refusal and no guard; `refuseForkChunkWrite` is called only at `:1494`, `:1952`, `:2046`);
> F-3 holds (`document_dataset_update.go:41-160` has no fork gate: the only "fork" words there are a comment at
> `:159-160`); F-2's nil-guard leg holds (`Guard.Context` returns the plain ctx for a nil guard, `purge.go:623-628`;
> `CheckReset` alone sets `e.guard`, `fork_document_update.go:298-308`). F-2's "enabled is not a plan step"
> (`forksettings/document.go:540-587`) and F-4/F-5 are explorer-READ, not lead re-read. The path is
> `internal/service/chunk/chunk.go` (the report's `chunk.go`). Not yet reviewed: this enumeration needs its own
> regular-tier review before the X5/X6 briefs use it, and F-1..F-3 need a prod-twin read and a class before they are
> registered.

> Lead note (13u, after Terra r1 `rc650_x5_concurrent_writers_review_terra_r1.md`, ACCEPT-WITH-EDITS): the register
> mapping of F-1..F-3, lead-read at HEAD 5713261f04:
> - F-1 SwitchChunks: no overlap on fork datasets. The bounded engine refuses the switch outright
>   (`docengine.go:239-240`, `:640-641`), which is a parity defect, registered as **RC-720 (A, provisional)**.
> - F-1 RemoveChunks during a fork parse: already **RC-431 (C)**.
> - F-3, and F-2's enabled leg (`updateDocumentStatusOnly` from the fork PATCH): already RC-430's lab residual
>   (status toggles take no run lease, **C**). Prod's `batch_update_document_status` and `rm_chunk` take no lock
>   either (`chunk_api.py:1347`, `document_api.py:2259`).
> - F-2 rename leg: corrected by Terra (SQL-only on fork datasets). Prod twin not read, no new entry.
> - Row 3 (SwitchChunks) reads "NO today (refused, RC-720); YES once RC-720 is fixed". Row 24 (chat feedback) reads
>   "NO (refused by the bounded engine)", registered as **RC-721 (C, provisional)**.
> - **Not lead-verified, and blocking the X5 cell table:** Terra's R-7, R-8, R-9, C-1, C-2 and C-3, its could-not-settle
>   answers 1-3 and 5, and the corrected dirty-revision bump sites (`document_crud.go:634`, `:641`; `wiki_dirty.go:139`
>   via `chunk.go:2305`). The item-5 rule for X6 was premised on "only clearParseResults bumps" and must be re-derived.
>   C-3 (the run's own purge deletes D's metadata without `doc_metadata_<D>`) and R-8 (writes on a RUNNING document)
>   are X5-scope candidates, not outside writers. Still unresolved: item 6 (sidecar vision writes) and item 7 (nothing
>   executed).

> Lead note (13v, lead-read at HEAD 37fb7804e7; `internal/` unchanged since Terra's 5713261f04): Terra's added
> writers, one verdict each. "Holds" = the cited spans were read and say what Terra says.
> - **R-7 holds.** `WriteParserConfig` runs on `e.guard.Context(e.ctx)` (`fork_document_update.go:524`); the plan always
>   adds StepWriteConfig for a `parser_config` body and adds StepReset only for an OCR/template-group change, a
>   pipeline or a same-method chunk_method (`forksettings/document.go:552-584`). The unleased write and the
>   enrichment-due marker are by design (comment `:516-521`, S6 §2 W-a: the marker pass waits for no parse in flight).
>   New row 27, no register entry pending the twin read.
> - **R-8 holds** (status set: see gap list). Cancel branch `document_ingest.go:265-291`: `CancelDocParse`
>   (`document_parse.go:1019-1040`) passes for an active task (after `RequestStop`) and for STOPPED, then the route
>   writes `progress: 0`, `restored_version: nil` and the `enable_vision_rag` fork config (`applyForkVisionToggle`,
>   `fork_document_update.go:672-693`, own tx, no lease). toggleOnly (`:195-201`, `:245-249`) is COMPLETED-only, no
>   lease. The ingest `WithGuard` (`:239`) is `PrepareForkReparseWith`'s guard, `req.Delete` branch only (Q4.3 holds).
>   Row 16 splits; new row 28. **Not X5 scope**: nothing here touches the staged compile event; it only triggers the
>   run's user-cancel path (clear-sites A1c), which X5 already covers.
> - **R-9 pagerank holds**: `writeDatasetPagerankChunks` (`dataset/update.go:709-716`) writes `{kb_id}`/`{pagerank_fea}`
>   or `{exists}`/`{remove}`, both admitted (`docengine.go:627-639`), after the commit (`fork_routes.go:810-815`), no
>   lease. New row 29. **R-9 converge: refuted as a writer of D's points.** `runForkVisionConverge`
>   (`fork_vision_converge.go:131-158`) reads the profile row and calls `VisionQuantizationState` /
>   `SetVisionQuantization` on the collection: a collection-config write, no point write.
> - **C-1 holds as a writer** (`router.go:462`; handler `dataset_artifact.go:815-835`, permission only;
>   `datasetartifact/service.go:1680-1705` searches `doc_id=D, compiled_graph_kwd=graph` and deletes by id+kb_id through
>   `compileEngine()`). Prod has the twin route (`chunk_api.py:1176`, DELETE). **Superseded below: the delete matches no
>   row (RC-722), so it is not an overlap.** Row 30.
> - **C-2 holds.** The batch metadata routes (`router.go:463-464`) take `doc_metadata_<D>` per document
>   (`document_metadata.go:874-879`). Connector sync (`sync_document.go:218-310`) has two legs. auto_parse:
>   `StartParseDocuments` with RerunWithDelete; `Publish` (doc row name/location/size, file row, `writeSyncMetadata`)
>   runs after `clearParseResults` returned and released its guard (`document_parse.go:181-192`, `:461-465`) and
>   before the enqueue. Without auto_parse: publish + commit under `lockDocumentParse` only (`sync_document.go:300-305`).
>   `SetDocumentMetadata` takes `doc_metadata_<D>` itself (`document_metadata.go:44-49`). New rows 31, 32.
> - **C-3 holds, and it is a Go-only divergence: RC-723.** The run's purge (`runner.go:427-439` -> `purge.go:204-212`)
>   deletes the whole `{id: D}` metadata record without `doc_metadata_<D>`. It runs only when the ledger has prior
>   rows or a purge-open row (`runner.go:427-436`); a re-parse's clear already emptied the ledger, so this leg is a
>   redelivery or a run started without a clear (INFERRED: a FAILED/STOPPED restart with `delete=false`). It drops the
>   user's `meta_fields` with the run's prior output, and `replayForkMetadata` (`doc_state.go:344-360`) restores only
>   the run's own writes. Prod's executor never deletes metadata (`rag/svr/task_executor.py` uses only
>   `document_metadata_lock`, `get_`/`update_document_metadata`, `merge_extracted_metadata`); prod deletes it only in
>   the API reset (`document_api_service.py:285`), and RC-121 (fixed) orders the PATCH's metadata after that reset. A
>   locked writer racing the purge also differs from an unlocked one: the batch route re-reads and writes back under
>   the lock (`document_metadata.go:874-879`), so a purge landing between its read and its write is undone by the
>   write-back. Row 7 and row 17 cells change.
> - **Q4.1 holds**: `DeleteTx` defers `forkGuard.Release()` (`user_delete.go:167`) and the admin caller runs
>   `CleanupUserExternal` after it returns (`admin/service.go:328-334`), after the rows are committed as deleted.
>   **Q4.3 holds** (above). **Q4.5 holds**: the only non-test `UpsertDoc` / `RemoveDoc` calls are `consumer.go:2122`,
>   `:2144`, inside `withWriteLock` (`upsertNavLocked` :2116, `removeNavLocked` :2134).
> - **Q4.2**: `deleteDocumentFull`'s non-test callers are `document_crud.go:236` and `:331`; `purgeDocumentAt`'s only
>   caller is `PurgeDocument` (`purge.go:98`). `runDocumentTask` = `defaultRunDocumentTask` (`ingestion_service.go:272`,
>   called at `:1061`). See the gap list for the `PurgeDocument` callers.
> - **Dirty revision.** Sites read: `deleteDocEngineData` bumps before and after its sweep (`document_crud.go:634`,
>   `:641`; callers `:405` deleteDocumentFull, `:480` RemoveDocumentKeepFile, both under `forkrun_<D>`);
>   `MarkWikiDocumentDirty` creates the row or `Revision++` on an existing one (`wiki_dirty.go:84-158`, `:139`), with
>   non-test callers `chunk.go:2305` (`markWikiDirty`) and `wiki_refresh.go:271` (dead). `markWikiDirty` is called at
>   `chunk.go:1427` (SwitchChunks), `:1740` (UpdateChunk), `:1875` (RemoveChunks) and `:2275` (AddChunk). The run still
>   bumps nothing. Completeness: see the gap list.
>
> **Gaps closed (13v):**
> - R-8 status set: `IsActiveTaskStatus` = CREATED, SCHEDULED, RUNNING, STOPPING (`common/constants.go:78-84`); the
>   cancel branch writes after `RequestStop` for those and with no stop for STOPPED. It overlaps a run for RUNNING and
>   STOPPING (and a SCHEDULED task that starts meanwhile).
> - **C-1 is not an overlap; it is a parity defect, registered as RC-722.** `checkDocumentGraphWrite` is the `!ee`
>   stub returning nil (`handler/dataset_artifact_permission_stub.go:20`). The service filters on
>   `compiled_graph_kwd`, which no Go writer and no prod Python sets (`git grep` over `internal/`, non-test: the filter
>   at `datasetartifact/service.go:1688` is the only hit; prod grep: none). The web sends `{template_id}`
>   (`web/src/services/document-structure-service.ts:43-50`), which Go ignores; prod requires it and deletes by
>   `compile_kwd` / `compilation_template_ids` + `knowledge_graph_kwd` graph, entity, relation
>   (`chunk_api.py:1176-1227`). Go answers `{deleted: 0}` and deletes nothing. Row 30 overlap: NO (writes nothing).
> - C-2 batch routes: the shared `handleBatchUpdateDocumentMetadatas` (`handler/document.go:2025-2039`) and the
>   service (`document_metadata.go:774-960`) have no fork refusal or guard; the metadata verbs are the ones the run
>   itself uses on fork documents (`doc_state.go:335`, `:357`), so they are admitted.
> - C-2 sync with auto_parse: its Publish runs after the clear (INFERRED no overlap, row 32).
> - C-2 sync without auto_parse: no RUNNING or fork check on the publish (`sync_document.go:60-125`, `:237-305`): it
>   moves D's row to the new source while a run may parse the old one. The replaced objects are kept while D's task
>   is RUNNING or STOPPING (`retireSyncObjects` with `checkRun = !AutoParse`, `:359-370`), so the run's source
>   survives. Without auto_parse no re-parse is requested at all, so the run's output from the old source is what the
>   document would hold anyway. Designed overlap, no entry.
> - Q4.2: `PurgeDocument`'s non-test callers are `Guard.Purge` (`purge.go:612`, under the guard's lease),
>   `runner.go:438` (inside the run's lease) and the purge sweep (`fork_document.go:492`, on the `HoldRunLease`
>   context `held`). Each holds `forkrun_<D>`; `purgeDocumentAt` inherits it (Terra's correction holds).
> - Dirty revision, complete set (non-test `git grep` of the function names and `revision + 1`): the raw bump is only
>   `BumpWikiDocumentDirtyRevision` (`wiki_dirty.go:169-178`), reached only via `bumpDocumentWikiDirty`
>   (`document_parse.go:562-564`) from clearParseResults and deleteDocEngineData, both under `forkrun_<D>`;
>   `markWikiDocumentDirty`'s `Revision++` (`:139`) is reached from `MarkWikiDocumentDirty` (chunk `markWikiDirty`;
>   `wiki_refresh.go:271` is dead) and `MarkWikiDocumentDirtyNow` (no non-test caller). On a fork dataset only
>   RemoveChunks (`chunk.go:1875`) gets there: UpdateChunk (`:1740`) and AddChunk (`:2275`) are refused first
>   (`:1494`, `:1952`) and SwitchChunks (`:1427`) fails at the engine (RC-720). `knowledge_compiler_wiring.go:434`
>   is `revision = revision` (a row lock, not a bump).
> - **Item-5 premise re-derived for X6.** The old premise ("only clearParseResults bumps") was too narrow, but the
>   conclusion stands: the bumpers are clear and delete (both under `forkrun_<D>`) and a user chunk delete (no lease),
>   and **the run bumps nothing**. So the dirty revision never fences the dirty worker against the run's own new
>   sources. X6 must add that fence itself: either the run bumps D's revision when it commits its sources, or the
>   worker defers a claim while D has an active task or a held `forkrun_<D>`. The X6 brief chooses; the lead leans
>   to the run-side bump (it reuses the existing fence at `knowledge_compiler_wiring.go:447-453`).
> - Register dispositions (RC-430 and RC-431 entries read in full):
>   - R-8: prod twin read. `document_api.py:1642-1683` writes `{run, progress: 0}` and the stop marker on cancel
>     with no lock, as Go does. No entry. Go's `restored_version: nil` is a lab field.
>   - R-9 pagerank: prod twin read. `dataset_api_service.py:1091` updates `{kb_id}` with `pagerank_fea` with no lock.
>     No entry.
>   - R-7: prod twin not read. Its nearest class is RC-122 (a PATCH against a parse start, prod side). Open (Next).
>   - C-2 batch metadata: Go locks per document. Prod's batch route was not read. Open (Next).
>   - C-2 sync: designed (above).
>   - C-3: **RC-723**.
>   - C-1: **RC-722**.
>   - RC-430's lab residual (status toggle against the insert) and RC-431 (chunk delete during a fork parse) cover
>     rows 5, 6 and 4. None of rows 27-32 is a vision page-point RMW or a chunk delete, so none folds into them.
>
> **For the X5 table (ruling to confirm when the table is built; taken from the clear-sites header, not from the X5
> design):** none of R-7, R-8, R-9, C-1 or C-2 touches the staged compile event. R-8 is the trigger of the run's
> user-cancel path (clear-sites A1c), already in X5. C-3 needs one check at the table: whether the discard-context
> rule leans on the run-start purge for a redelivered attempt (A1a has no discard). Rows 27-32 below are otherwise
> inputs for X6 and for the parity census.

> Lead note (13w, HEAD 86e4fb213a, `internal/` unchanged): the 13v open dispositions, closed.
> - **R-7 → RC-123 leg (c)** (the config-only PATCH writes without a lock against a running parse; RC-123 records
>   prod's leg (c) as the same, prod session at `dc0f8ec53`). Note added to RC-123; no new entry.
> - **C-2 batch metadata: matches prod.** Prod's `batch_update_metadata` re-reads and writes each document under
>   `document_metadata_lock` (`api/db/services/doc_metadata_service.py:1385`, lock `:1523`), as Go does
>   (`document_metadata.go:874-879`). No entry.
> - **RC-723 restart trigger traced; narrowed to the redelivery leg.** With `delete=false` the ingest route starts a
>   FAILED or STOPPED document without a clear (`document_ingest.go:193-216`), and `POST …/documents/parse`
>   (`IngestDocuments`, `:37-72`) clears nothing; it restarts only a CREATED, FAILED or STOPPED task
>   (`ingestion_task_service.go:1106-1134`, the others are refused). Both reach the runner's purge. Prod deletes the
>   metadata in both cases too: the FAIL/CANCEL settle purge (`document_service.py:2758` → `:2386-2388`) and the parse
>   route's re-parse wipe (`document_api.py:1876` → `:103`). Only the redelivery leg diverges. RC-723 updated, class C.
> - **The discard-context rule does not lean on the run-start purge.** The purge's engine is the router
>   (`engine.Get()`, `fork_document.go:104`), so on a fork dataset its `{doc_id}` delete (`purge.go:189-192`) reaches
>   the bounded source store, never the compile view. A redelivered attempt's compile rows are replaced by X5's own
>   steps 4 and 7 (snapshot and reconcile). Where those return early it is residual (a). A1a needs no discard.
> - The ruling "none of R-7, R-8, R-9, C-1, C-2 or C-3 is an X5 fix row" is confirmed at the X5 cell table
>   (`rc650_x5_cell_table.md`, section "Writers").

# X5 concurrent writers for doc D (HEAD 3041499684), read-only enumeration

## Answer
- Fenced by the run lease `forkrun_<D>` (same key as runForkDocument): clearParseResults, deleteDocumentFull, RemoveDocumentKeepFile, parse/reparse (chunk Parse), connector delete, dataset delete, user-delete guard, file delete/move, enrichment writers, purge sweep, and the second run itself.
- NOT fenced by the run lease, so they CAN overlap runForkDocument for D (13v-corrected): RemoveChunks, BatchUpdateDocumentStatus, the enabled-only fork PATCH (no reset step), the fork PATCH config write without a reset (row 27), the fork PATCH rename (SQL name rows only) and metadata, the ingest cancel branch (row 28), the fork dataset pagerank PATCH (row 29), the batch metadata routes (row 31), connector sync without auto_parse (row 32, designed), the X6 dirty worker, the compile consumer (doc_deleted/completed batches) and nav writes. SwitchChunks (RC-720), chat feedback (RC-721) and the structure-graph delete (RC-722) write nothing on a fork dataset today.
- UpdateChunk, AddChunk and the non-fork status/metadata route are refused for fork datasets by a read-only profile check, so they cannot overlap.

## Lock facts (READ)
- Run lease: `forkrun_`+docID, lease.go:38 (RunLocks), HoldRunLease lease.go:43.
- HoldGuard takes HoldRunLease per target, owner `guard:<nanos>`, purge.go:507-540 (523). Same key, different owner, so a guard is refused (ErrLeaseUnavailable, purge.go:524-527) while a run holds it. Same key: YES.
- GuardForkDocuments purge.go:456-478 (only fork-profile kb). GuardDocumentsByID purge.go:585-607 (only docs joined to fork_dataset_profile, forkmode on). Both reuse an enclosing WithGuard (purge.go:471-474) or call holdConfiguredGuard (purge.go:492-493 -> HoldGuard).
- Guard.Context returns the PLAIN ctx when the guard is nil (purge.go:623-628). This matters for finding F-2 below.
- BumpPurgeTokenUnderFence fence key `forkvg_fence_`+kbID (vg_lease.go:82), kb-scoped, NOT the doc run lease (purge.go:249). Taken by purgeDocumentAt (purge.go:182), deleteDataset (crud.go:625), publish/snapshot (fork_visual_graph.go).
- FencedTransaction purge.go:278: no lock, only a timeout.
- Metadata lock `doc_metadata_`+D (metadata_lock.go:65-66, kvrocks, WithDocumentMetadataLock metadata_lock.go:76). NOT the run lease. Taken by replaceDocumentMetadata (document_metadata.go:686) and by the run's replayForkMetadata (doc_state.go:348).
- lockDocumentParse(D): a process-local sync mutex (document_parse.go:62-82). It does NOT fence the ingestor process.
- Consumer per-dataset claim lock: WithDatasetLock (scheduler.go:388 DB transaction on knowledge_compile_dataset) plus claim-token check withWriteLock (consumer.go:443-450). Dataset-scoped, NOT forkrun_<D>.
- Dirty row fence: revision + running + owner check in a DB tx (knowledge_compiler_wiring.go:430-456). Revision is bumped (13v-corrected) by bumpDocumentWikiDirty / BumpWikiDocumentDirtyRevision (wiki_dirty.go:169) from clearParseResults (document_parse.go:488, 546) and deleteDocEngineData (document_crud.go:634, 641), both under forkrun_<D>, and by markWikiDocumentDirty's `Revision++` (wiki_dirty.go:139) via MarkWikiDocumentDirty from chunk markWikiDirty (on a fork dataset only RemoveChunks reaches it). The run bumps nothing.
- Router (fork_qdrant_router.go:100-120): fork-profile dataset => surfaceBounded => r.bounded (*qdrant.DocEngine), i.e. the fork SOURCE store. Profile-less => upstream ChunkStore (r.store).
- compileStoreView (compile_store.go:35-64): text-collection verbs with a dataset id ALWAYS go to r.store (upstream ChunkStore), even for a fork dataset. So compile-store rows for D are in the upstream collection, source rows in the bounded engine.
- wiki_map_active row: doc_id is `"wiki_map_active:" + D` (wiki_map_store.go:85), NOT D. A `doc_id = D` filter does not match it. Only clearWikiActiveStates (knowledge_compiler_wiring.go:646-649, type_kwd wiki_map_active) removes it.

## Writer table (Process: api = gin handler in this binary; ing = ingestor process; the run itself is ing)

| # | Writer (func, file:line) | Process | Store and rows for D | Fence taken (call, file:line, key) | Same key as HoldRunLease? | Overlap with runForkDocument for D? |
|---|---|---|---|---|---|---|
| 1 | UpdateChunk (chunk.go:1463; UpdateChunks :1702); refused first at chunk.go:1494 via refuseForkChunkWrite (chunk.go:2334-2336) | api | fork source rows (router -> bounded) | NONE. Read-only refusal forkprofile.Guard (AnyForkProfile), no lock | NO | NO for fork datasets: refused before any write (READ) |
| 2 | AddChunk / PrecheckAddChunk (chunk.go:2122, 1952), InsertChunks chunk.go:2119 | api | fork source rows | NONE; refused by refuseForkChunkWrite (chunk.go:1952) | NO | NO (refused, READ) |
| 3 | SwitchChunks (chunk.go:1322; UpdateChunks :1404/:1448 via revertChunkSwitches :1438); route router.go:447, handler chunk.go:375 | api | fork source rows for D (available_int) by id+doc | NONE. No forkprofile refusal found (refuseForkChunkWrite callers do not include it) | NO | 13v: NO today (the bounded engine refuses the write, RC-720); YES once RC-720 is fixed |
| 4 | RemoveChunks (chunk.go:1784; DeleteChunks :1834 with doc_id cond :1826/:1829; tombstones :1870-1873; markWikiDirty :1875) | api | fork source rows doc_id=D; stats; version tombstones | NONE; CheckDocumentWrite (chunk.go:1803) is a permission check | NO | YES (READ: no fence; delete-all can race a run inserting) |
| 5 | BatchUpdateDocumentStatus (document_dataset_update.go:41; UpdateByID :125; updateDocumentChunkAvailability :141 -> wiki_refresh.go:41-62 UpdateChunks :52; SetVisionDocAvailability :163). Handler document.go:518-573; route router.go:391 | api | fork source availability for D; doc status row; vision points | NONE. No forkprofile refusal or guard on this path (forkprofile.Guard appears only at document_dataset_update.go:318) | NO | YES (READ) |
| 6 | UpdateForkDocument enabled write (fork_document_update.go:198-212): leased := effects.guard.Context(ctx) :205, then updateDocumentStatusOnly (document_parse.go:1121) -> updateDocumentChunkAvailability (wiki_refresh.go:41) and SetVisionDocAvailability (document_parse.go:1143) | api | fork source availability for D; doc row; vision points | CONDITIONAL. Guard exists only if CheckReset ran (fork_document_update.go:298-308). CheckReset runs only for a StepReset plan (forksettings/document.go:364-368). `enabled` is NOT a plan step (document.go:540-587), so an enabled-only PATCH has e.guard == nil and Guard.Context returns plain ctx (purge.go:623-628): NONE | YES when there is a reset step: forkrun_<D> via GuardForkDocuments (fork_document_update.go:303) = YES | NO if a reset step is present; YES for an enabled-only PATCH (FINDING F-2, READ code path, consequence INFERRED) |
| 7 | UpdateForkDocument BeforeWrites (fork_document_update.go:547-558): replaceDocumentMetadata (document_metadata.go:681-703) and applyDocumentRename (document_dataset_update.go:1148) -> UpdateChunks (document_dataset_update.go:1183) | api | metadata store doc_id=D; source chunk name field for D | metadata: doc_metadata_<D> via WithDocumentMetadataLock (document_metadata.go:686, metadata_lock.go:76) = NOT run lease. Rename chunks: guard.Context nil => NONE (same as row 6) | metadata: NO; rename chunks: NO | 13v: metadata YES: serialized against replayForkMetadata (doc_state.go:348) but not against the run's purge (purge.go:204-212, RC-723). Rename: YES on the SQL name rows only; source chunks are never written (refused when indexed, SQL-only otherwise; Terra R-4). Non-fork UpdateDatasetDocument (document_dataset_update.go:522) refused for fork datasets at :318 => NO |
| 8 | clearParseResults (document_parse.go:441-553): RUNNING/STOPPING refusal read :451-457; GuardForkDocuments :461; bumpDocumentWikiDirty :488, :546; forkGuard.Purge :491; deleteDocumentCompiledChunks :530, :549 (wiki_refresh.go:248); deleteDocumentGeneratedChunks :533 (wiki_refresh.go:254); deleteDocumentChunkImages :536 (document_parse.go:1045); deleteSourceChunks :539 (wiki_refresh.go:237 -> deleteDocumentRows :201 -> DeleteChunks :220); publishDocumentCleanup :527 | api (re-parse request) | source rows, compiled rows, generated rows, image objects, dirty row revision, doc_deleted event | forkrun_<D> via GuardForkDocuments -> HoldGuard -> HoldRunLease (purge.go:461, 523; lease.go:43) | YES | NO (run lease refused while held; the run cannot start under the guard) |
| 9 | deleteDocumentFull (document_crud.go:362; GuardForkDocuments :373; Purge :384; deleteDocEngineData :629 -> sweepDocumentChunks :673 -> DeleteChunks :675, retry :680) | api | source rows doc_id=D, objects | forkrun_<D> (document_crud.go:373) | YES | NO |
| 10 | RemoveDocumentKeepFile (document_crud.go:438; GuardForkDocuments :460; Purge :465; deleteDocEngineData :480) | api | same as 9 | forkrun_<D> (document_crud.go:460) | YES | NO |
| 11 | deleteDataset (dataset/crud.go:611 guard; Purge :616; BumpPurgeTokenUnderFence :625; deleteDatasetEngineData :660 -> DeleteChunks doc_id IN docIDs :1262) | api | source rows for each doc in the dataset | forkrun_<D> per doc (crud.go:611) plus kb fence forkvg_fence_<kb> (vg_lease.go:82) | YES | NO |
| 12 | deleteConnectorDocumentChunks (connector.go:1367 guard; Purge :1371; DeleteChunks doc_id=D :1382) | api | source rows doc_id=D | forkrun_<D> (connector.go:1367) | YES | NO |
| 13 | user-delete guardForkDocuments (user_delete.go:616, HoldGuard :654) and preStageExternal Purge (user_delete.go:229-230); deleteExternalData DeleteChunks :563 (kb-wide) and :587 (doc_id batch), deleteExternalData at user_delete.go:439 called from CleanupUserExternal (:270) | api | source rows doc_id in batch | forkrun_<D> via HoldGuard (user_delete.go:654). WHETHER CleanupUserExternal's deleteExternalData runs inside that guard scope: NOT SETTLED | YES for the guard; 13v: deleteExternalData runs after the guard's release (user_delete.go:167; admin/service.go:328-334) | 13v: NO (it runs after the rows are committed as deleted, and the fork rows were already dropped in preStage) |
| 14 | File delete / move: deleteSingleFile (file_delete.go:110, WithGuard :115), deleteFolderRecursive (file_delete.go:221, WithGuard :226), moveIntoFolder (file_folder.go:716) | api | document rows / chunks for docIDs | forkrun_<D> via GuardDocumentsByID (purge.go:585) | YES | NO |
| 15 | Chunk Parse (chunk.go:924; PrepareForkReparse guard document_reparse.go:39 = GuardDocumentsByID; WithGuard chunk.go:985) | api | re-parse clear and run start | forkrun_<D> (document_reparse.go:39 -> purge.go:585) | YES | NO |
| 16 | Ingest upload (document_ingest.go:239 WithGuard, :302 lockDocumentParse) | api | re-parse clear and run start (delete branch) | 13v: delete branch: forkrun_<D> via PrepareForkReparseWith (document_ingest.go:225-239); cancel branch and toggleOnly: NONE (row 28) | delete: YES; cancel/toggleOnly: NO | delete: NO; cancel: YES (row 28) |
| 17 | Fork run: leaseForkRun (fork_document.go:343), handleAndExecute HoldRunLease (ingestion_service.go:666, release :676) -> defaultRunDocumentTask (ingestion_service.go:1518, 1531) -> runForkDocument (fork_document.go:266). Run writes: prior-output purge when the ledger has rows (runner.go:427-439 -> purgeDocumentAt, incl. DeleteMetadata {id: D} without doc_metadata_<D>, purge.go:204-212; 13v, RC-723), replayForkMetadata (doc_state.go:344, lock doc_metadata_<D> :348), createEnrichmentRow (fork_enrichment.go:29), stagePendingCompileEvent (ingestion_service.go:1647) | ing | source chunks, enrichment rows, metadata, compile event | forkrun_<D> (ingestion_service.go:666, lead-verified) | YES | (this is the run) |
| 18 | Second ingestion task for D: same handleAndExecute path | ing | same as 17 | forkrun_<D> (ingestion_service.go:666): refused while the first holds it | YES | NO (second run refused by lease) |
| 19 | Fork purge sweep: purgeForkDocument (fork_document.go:476 HoldRunLease, same key), EnginePurger.purgeDocumentAt (purge.go:139-191; inventory delete :143, store delete :191 doc_id=D after BumpPurgeTokenUnderFence :182) | ing | object inventory, source chunks, vision points, objects | forkrun_<D> (fork_document.go:476) for the sweep; BumpPurgeTokenUnderFence = forkvg_fence_<kb> (purge.go:249) inside Guard.Purge (purge.go:610) | YES (sweep); kb fence is a different key | NO |
| 20 | Enrichment writers: handleForkEnrichment (fork_enrichment.go:97, HoldRunLease :132), sweepEnrichmentRow (fork_enrichment.go:299, HoldRunLease :300), ResolveMarker (enrichment_marker.go:151) | ing | enrichment rows for D; products | forkrun_<D> (fork_enrichment.go:132, :300; enrichment_marker.go:151) | YES | NO |
| 21 | X6 dirty worker: runWikiDirtyWorker (wiki_dirty.go:181) -> claimWikiDirty (wiki_dirty.go:210; DB SKIP LOCKED, restore-lease check, NO forkrun lease) -> processWikiDirty -> compileDirtyWikiDocument (knowledge_compiler_wiring.go:198; loadActiveSourceChunks reads source for D) -> replaceDirtyWikiProducts (:428) -> replaceLockedDirtyWikiProducts (:467) -> putWikiActiveStates (:707) / clearWikiActiveStates (:646) | ing | compiled/wiki rows for D (upstream compile store); wiki_map_active row doc_id "wiki_map_active:"+D; reads source rows for D | NONE forkrun. DB row fence: revision+state+owner tx (knowledge_compiler_wiring.go:447-453); claim SKIP LOCKED (wiki_dirty.go:219) | NO | YES (READ: the run does not bump the dirty revision; 13v: the bumpers are clear and delete, both leased, and RemoveChunks, so a dirty compile claimed before the run can write products from pre-run sources. Consequence INFERRED) |
| 22 | Wiki compile consumer processBatch (consumer.go:707) -> DeleteStructureForDocs (consumer.go:972; writer.go:1032), stripSources (writer.go:1381, via :1345/:1362), WriteMergedStructure (writer.go:695), DeleteMergedWikiPages (writer.go:169), DeleteMergedForVariant (writer.go:1970), wiki contribution Put/Delete (wiki_contribution.go:180, :244, doc_id keyed), PutWikiMapVersions / PutWikiMapActiveState (wiki_map_store.go:73, :220), nav upsert/remove (consumer.go:2117, :2142) | ing (the consumer; a separate worker, see doc_deleted from clearParseResults at document_parse.go:527) | compile store rows and wiki_map rows for D; nav index rows for D; structure rows | consumer claim token inside WithDatasetLock (consumer.go:443-450; scheduler.go:388), dataset-scoped | NO | YES (READ: async doc_deleted/completed batch can run after the lease releases, while a new run for D starts. INFERRED timing) |
| 23 | Nav doc writers: NavService UpsertDoc (datasetnav.go:1032) and RemoveDoc (:1869) -> deleteNavDoc (:1830), appendDocToCluster (:1766), cleanupEmptyCluster (:1236), maybeSplitCluster (:1357) | ing (reached via nav interface; callers not resolved) | nav index rows doc_id=D | consumer withWriteLock (consumer.go:2117, :2142) if reached via the consumer | NO | YES (INFERRED: the consumer path is the only caller found; interface dispatch not resolved) |
| 24 | Chat feedback updateChunkWeight (chat_session.go:957; UpdateChunks :1016 by chunk id; applyChunkFeedback :793; UpdateMessageFeedback :712, :720) | api | one source chunk of D, by chunk id | NONE seen | NO | 13v: NO (the bounded engine refuses `{id}` + `{pagerank_fea}`, RC-721) |
| 25 | Vision availability: SetVisionDocAvailability (purge.go:347; qdrant vision_lifecycle.go:209) callers document_parse.go:1143, document_dataset_update.go:163 | api | vision points for D | same as rows 5 and 6 | NO on those paths | YES on those paths |
| 26 | Vision sidecar (Python, vision_sidecar/) writes | ing/other | vision points | NOT INSPECTED in this pass | UNRESOLVED | UNRESOLVED |
| 27 | (13v, R-7) fork PATCH config write without a reset: WriteParserConfig (fork_document_update.go:523-540) | api | fork document config row; enrichment-due marker | row lock in UpdateDocumentConfig's tx only; guard nil => request ctx | NO | YES by design (S6 W-a); the run keeps the config it read at start |
| 28 | (13v, R-8) ingest cancel branch (document_ingest.go:265-291) and toggleOnly (:195-201, :245-249) | api | doc row progress, restored_version; fork config enable_vision_rag | NONE (CancelDocParse only reads the task and requests the stop) | NO | cancel: YES on RUNNING/STOPPING; toggleOnly: COMPLETED only, NO with a run of the same task |
| 29 | (13v, R-9) fork dataset PATCH pagerank: writeDatasetPagerankChunks (dataset/update.go:709-716) from fork_routes.go:810-815 | api | pagerank_fea on every source row of the dataset | NONE | NO | YES (dataset-wide payload write); the vision converge (:806-808) writes collection config only |
| 30 | (13v, C-1) structure-graph delete (router.go:462; datasetartifact/service.go:1680-1705) | api | none in practice (filter field no writer sets) | NONE | NO | NO: deletes nothing (RC-722) |
| 31 | (13v, C-2) batch metadata routes (router.go:463-464; document_metadata.go:774-960) | api | metadata store id=D | doc_metadata_<D> per document (:874-879) | NO | YES (lost to the run's purge if before it, C-3; serialized with replayForkMetadata) |
| 32 | (13v, C-2) connector sync update (sync_document.go:237-310) | syncer path in api | doc row name/location/size/type, file row, metadata, retired source objects | auto_parse: the clear's guard, released before Publish (document_parse.go:181-192); no auto_parse: lockDocumentParse only | auto_parse: NO at Publish; no auto_parse: NO | auto_parse: NO, INFERRED (the clear refused a RUNNING/STOPPING task; that it retires a CREATED/SCHEDULED one is not read); no auto_parse: YES by design (old objects kept while RUNNING/STOPPING, sync_document.go:359-370) |

## Findings to act on (for the lead)
- F-1 (READ): SwitchChunks (chunk.go:1322) and RemoveChunks (chunk.go:1784) write fork source rows for D with NO fork refusal and NO forkrun lease. Compare UpdateChunk, which is refused (chunk.go:1494).
- F-2 (READ, consequence INFERRED): an enabled-only fork PATCH (no reset step) runs the status write (fork_document_update.go:205-212) with effects.guard == nil. Guard.Context then returns the plain ctx (purge.go:623-628). The status and vision availability writes are therefore unfenced. The same nil-guard path covers BeforeWrites (fork_document_update.go:548, rename and metadata).
- F-3 (READ): BatchUpdateDocumentStatus (document_dataset_update.go:41-160) has no fork gate or lease, and its handler (document.go:518-573) has none either. It writes fork source availability and vision points.
- F-4 (READ): the X6 worker has no forkrun lease, and the run does not bump the wiki dirty revision (only clearParseResults does, document_parse.go:488, 546).
- F-5 (READ): the compile consumer and nav writers are fenced by the dataset claim, not forkrun_<D>.

## Impact checked
- codegraph callers/node on the writers and fences listed in the table (full list in the explorer's report: runForkDocument, HoldRunLease, HoldGuard, GuardForkDocuments, GuardDocumentsByID, BumpPurgeTokenUnderFence, RemoveChunks, UpdateChunk, SwitchChunks, DeleteChunks, clearParseResults, claimWikiDirty, compileDirtyWikiDocument, UpdateForkDocument, CheckReset, processBatch, updateChunkWeight, SetVisionDocAvailability and others).
- Serena find_referencing_symbols: NOT run. Method-value and callback sites are NOT covered.
- Literal sweeps by `git grep`: non-test callers of DeleteChunks/UpdateChunks/InsertChunks/AddChunks, of the guard functions, NewLock sites, the wiki_map_active literal. Missed-site shape: a write through a differently named engine method, raw SQL/Kvrocks keyed by doc_id, a vision-sidecar Python write, or an unresolved callback.

## Could not settle
1. Whether CleanupUserExternal's deleteExternalData (user_delete.go:439, :587) runs inside the guard taken at user_delete.go:229-230 / :654.
2. Full non-test caller lists of deleteDocumentFull, defaultRunDocumentTask and purgeDocumentAt (each guard sits inside its function, so callers inherit it).
3. The Ingest WithGuard source (document_ingest.go:239).
4. Fork gating of the chat-feedback chunk weight path (chat_session.go:957-1016).
5. The interface-dispatch callers of nav UpsertDoc/RemoveDoc (nav.go:116-119).
6. Whether the vision sidecar writes vision points for D outside the lease.
7. Runtime proof: nothing was executed. F-2 and F-3 are code-reading findings.
