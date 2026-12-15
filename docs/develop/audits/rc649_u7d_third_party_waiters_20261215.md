# RC-649 U7d: third-party waiters of the delete transaction's held rows (explorer, 2026-12-15, HEAD d918ad8d5a)

Scope: production (non-test) `.go` under `internal/` and `cmd/` in worktree `/home/jo/rf/ragflow_go-u7` (branch rc649/u7, HEAD d918ad8d5a). Read-only. Nothing was changed except this file.

## Answer

- Every production statement that takes a row lock on the dataset row (A), the document row (B), or file2document / fork_document_config rows (C) is listed below with file:line, lock kind, and entry point.
- Same-dataset waiters on the kb row (A) are the dominant group. Almost all of them can run concurrently with a delete of a document in that dataset.
- Only two in-process paths exclude a status write, parse start, sync write, or clear on a document: `lockDocumentParse` (document_parse.go:63) and the fork run guard `forkrun.GuardForkDocuments`. Neither covers the status toggle, progress writes, ingestion completion, dataset update, chunk stats, parser-config apply, connector rebuild, or user delete (section 0).
- `lockDocumentParse` is process-local. Syncer, ingestor and admin are separate server modes (cmd/ragflow_server.go), so their writes are not excluded by it (INFERRED from the mode list, not traced in code).
- The one S lock on the kb row in production is `VisionGenerationForShare` (dao/kb.go:433), used by `MarkCompletedIfGeneration` (ingestion_task_service.go:838). It conflicts with the delete's X on the kb row at step 3.
- Five kb-row and document-row writers have no production caller: `AtomicIncreaseDocNumByID` (0 callers), `DecreaseDocumentNum` (tests only), `IncrementCounts` (0), `DocumentDAO.Delete` (0), `clearKBChunkNumWhenRerun` (0). They are not waiters in practice.

## Method

- Lock sites: `grep` over non-test `.go` under `internal/` and `cmd/` for `clause.Locking`, `FOR UPDATE`, `FOR SHARE`. Result: 150+ lock sites; the kb, document, file2document and fork_document_config ones are listed below. Others (task, file folder, profile, canvas, tenant) are out of scope and not listed.
- Write sites: `grep` for `Model(&entity.Knowledgebase{})`, `Model(&entity.Document{})`, `Model(&entity.File2Document{})`, `Table("knowledgebase"|"document"|"file2document"|"fork_document_config")`, `Delete(&entity.Document|File2Document|Knowledgebase)`, `Save(`, and raw SQL `(update|delete from|insert into) <table>`. Raw SQL search found no document/file2document/fork_document_config writes outside GORM (only a comment at fork_routes.go:856).
- Callers: `codegraph callers <sym> -l N`, non-test rows read. Where codegraph reports a symbol has no non-test callers, that is stated. Entry points beyond 2 levels are marked INFERRED or "route not traced".
- Coverage gap: the lock grep matches the literal `clause.Locking` / `FOR UPDATE|SHARE` forms. A locking read written through a helper with a different spelling would be missed. The helper bodies I read (dao/kb.go:431, dao/document.go:58, dao/fork_profile.go:431, dao/file2document.go:99-124) are the only ones with that shape in the set.
- The `codegraph callers` for `UpdateByID` is ambiguous across types; the typed name `KnowledgebaseDAO::UpdateByID` and `DocumentDAO::UpdateByID` were queried separately.

## 0. Delete-path facts (read)

- internal/service/document/document_crud.go:368 — `deleteDocumentFull` calls `lockDocumentParse(docID)`, then `forkrun.GuardForkDocuments` (:374), `cleanupDocumentTask` (:391), then `deleteDocRecordWithCounters(ctx, doc, kb.ID, true)` (:409).
- internal/service/document/document_crud.go:444 — `RemoveDocumentKeepFile` calls `lockDocumentParse` and then `deleteDocRecordWithCounters(..., false)` (:486).
- The other `lockDocumentParse` call sites are document_ingest.go:302 (only around `clearDocumentParseResults`, released at :304 before the document UpdateByID at :309), document_parse.go:152 (`StartParseDocuments`, held over the parse start), sync_document.go:165, :301, :440.
- Not reached by `lockDocumentParse` (grep over `internal/`): BatchUpdateDocumentStatus / writeStatusTx, UpdateRunState, ApplyDocCounts, ApplyDatasetParserConfig (both fork and non-fork), chunk add/remove stats, RebuildConnector, dataset update and delete, user delete, linked-file repair, ingestion completion and progress, enrichment WriteVersion, file move / rename, LinkToDatasets / convertFiles, UpdateDatasetDocument and UpdateDocument (rename), UpdateForkDocument commit path, fork reset.
- document_ingest.go:277 — `Ingest` writes the document row (progress 0, restored_version nil) on the RUNNING/cancel branch, outside `lockDocumentParse` (the lock at :302 is only in the `req.Delete` branch).
- Fork run guard: `GuardForkDocuments` (internal/ingestion/forkrun/purge.go:440) is taken by delete (document_crud.go:374, dataset/crud.go:617, connector.go:1367), by fork PATCH (fork_document_update.go:304), by parse clear (document_parse.go:462). Whether two guards exclude each other is INFERRED from the delete comment (L24: "a live fork run refuses the delete"); not verified in purge.go.
- Parse and sync entries call `StartParseDocuments`, which takes `lockDocumentParse`, so those are excluded in-process. Status toggle, progress, and the ingestion completion path are not.

Lock kinds: X = `FOR UPDATE` or an UPDATE/DELETE row lock. S = `FOR SHARE`.

## A. knowledgebase row (dataset row the delete holds X on at step 3)

Each row: file:line — function — lock — entry — same dataset concurrent with delete?

A1. internal/dao/kb.go:148-149 — `KnowledgebaseDAO.UpdateByID` — X (UPDATE). Only caller: `UpdateMetadataConfig` (internal/service/dataset/metadata.go:175) ← `DatasetsHandler.UpdateMetadataConfig` ← PUT /:dataset_id/metadata/config (router.go:435). Yes.

A2. internal/dao/kb.go:419-447 — `BumpVisionGeneration` / `bumpVisionGeneration` (`UPDATE ... WHERE id=? AND vision_generation=?`) — X. Caller: `applyInTx` (internal/service/dataset/fork_vision_settings.go:427) ← `updateForkDatasetPass` (fork_routes.go:618) ← `updateForkDataset` (fork_routes.go:532) ← `UpdateForkDataset` (fork_routes.go:467) ← handler `UpdateDataset` (handler/dataset.go:559) ← PUT /datasets/:dataset_id (router.go:379). Yes. Also `updateForkDatasetVision` (fork_vision_settings.go:283, 293) reaches `updateForkDataset`.

A3. internal/dao/kb.go:431-441 — `VisionGenerationForShare` — S (`FOR SHARE`, by id). Caller: `MarkCompletedIfGeneration` (internal/service/ingestion_task_service.go:838). `MarkCompletedIfGeneration` is called by `completeOrSettle` (internal/ingestion/service/ingestion_service.go:1302) ← `completeTask` (ingestion_service.go:1255) ← `runTask` (ingestion_service.go:1130). Entry: ingestor (INFERRED: internal/ingestion/service is the ingestor mode). Yes: the same task's dataset. Order in the transaction: task row X (ingestion_task_service.go:823), then kb S (:838). It conflicts with the delete's kb X at step 3.

A4. internal/service/document/document_crud.go:189-194 — `DocumentService.ApplyDocCounts` (kb UPDATE, delta on chunk_num/token_num, after doc X at :164 and doc UPDATE at :174) — X. Callers: `docStateSvc.apply` (internal/ingestion/service/doc_state.go:107) and `purgeForkDocument` (internal/ingestion/service/fork_document.go:654) ← `sweepForkPurges` (fork_document.go:537, 547). Entry: ingestor (INFERRED from file location). Yes.

A5. internal/service/document/document_crud.go:537-541 — `insertDocumentTx` (kb `doc_num + 1`) — X. Callers: `InsertDocument` (document_crud.go:515) ← `UploadEmptyDocument` (document_upload.go:292), `UploadLocalDocuments` (document_upload.go:115), `UploadWebDocument` (document_upload.go:556), `insertSyncDocument` (sync_document.go:166); `copyDocumentToDataset` (document_upload.go:226) ← `linkDatasetFile` (file2document.go:440); `insertLinkedDocument` (file2document.go:326) ← `convertFiles` (file2document.go:278) ← `LinkToDatasets` (file2document.go:178) ← POST /link-to-datasets (router.go:484). Entries: upload handlers (handler/document.go:77-79, route not traced for POST uploads, INFERRED); sync (syncer, cross-process). Yes, same dataset.

A6. internal/service/document/document_parse.go:712-716 — `releaseDocumentCounters` (kb CASE-guarded decrement; doc FOR UPDATE at :688 and doc UPDATE at :698) — X. Callers: `clearDocumentAndKBCountersForRerun` (document_parse.go:625) ← `clearParseResults` (document_parse.go:511); `resetForkDocument` (fork_document_update.go:546) ← `Reset` (fork_document_update.go:442, route not traced, INFERRED fork reset). Yes.

A7. internal/service/document/document_parse.go:731-733 — `clearKBChunkNumWhenRerun` (kb UPDATE) — X. 0 non-test callers (codegraph). Not a waiter in practice.

A8. internal/service/chunk/chunk.go:2588-2593 — `incrementChunkStats` (kb UPDATE after doc UPDATE at :2574, no FOR UPDATE on doc) — X. Caller: `AddChunk` (chunk.go:2329) ← `chunkService.AddChunk` (handler/chunk.go:784) ← `ChunkHandler.AddChunk` (handler/chunk.go:712; route not traced, INFERRED POST /:dataset_id/documents/:document_id/chunks). Yes.

A9. internal/service/chunk/chunk.go:2623-2627 — `decrementChunkStats` (kb CASE-guarded decrement after doc UPDATE at :2609) — X. Callers: `RemoveChunks` (chunk.go:1892) ← `ChunkService.RemoveChunks` (chunk.go:1836) ← `ChunkHandler.RemoveChunks` (handler/chunk.go:630) ← DELETE /:dataset_id/documents/:document_id/chunks (router.go:458). Yes.

A10. internal/dao/connector.go:371-379 — `RebuildConnector` (kb `doc_num - N`, `token_num`, `chunk_num`; after doc rows locked at :355 and deleted at :368) — X. Callers: `connectorService.RebuildConnector` (internal/service/connector.go:1216) ← `ConnectorHandler.RebuildConnector` (handler/connector.go:407, 430) ← POST /:connector_id/rebuild (router.go:698). It takes `GuardForkDocuments` (service/connector.go:1367). Yes, the kb row of the same dataset.

A11. internal/service/dataset/crud.go:756-802 — `deleteDataset` (dataset delete): doc rows FOR UPDATE by kb_id at :756 (X), doc DELETE at :766 (X), kb DELETE at :802 (X), f2d DELETE at :737 (C). Callers: `DeleteDatasets` (internal/service/dataset/crud.go:458) ← `DatasetsHandler.DeleteDatasets` (handler/dataset.go:832, 892) ← DELETE route (router.go:420, path not captured). Yes, the same dataset. The dataset delete takes `GuardForkDocuments` (crud.go:617) and does not take `lockDocumentParse`.

A12. internal/service/dataset/update.go:741-745 — `lockAccessibleDatasetForUpdate` (kb FOR UPDATE by id, status valid) — X (locking read). Callers: `UpdateDataset` (update.go:212) ← `DatasetsHandler.UpdateDataset` (handler/dataset.go:520) ← PUT /datasets/:dataset_id (router.go:379); and `updateForkDatasetPass` (fork_routes.go:582). Yes.

A13. internal/service/dataset/update.go:545 — `UpdateDataset` (kb UPDATE by id under the lock at :743) — X. Same callers as A12. Yes.

A14. internal/service/dataset/fork_routes.go:759 — `updateForkDatasetPass` (kb UPDATE by id, under the lock at :582) — X. Callers: `updateForkDataset` (fork_routes.go:532) ← `UpdateForkDataset` (fork_routes.go:467) ← handler `UpdateDataset` (handler/dataset.go:559). Yes.

A15. internal/service/dataset/fork_routes.go:860 — `writeBackForkPagerank` (kb UPDATE by id and `pagerank = old`) — X. Caller: `forkPagerankNotApplied` (fork_routes.go:843); entry not traced (INFERRED: fork pagerank route). Yes.

A16. internal/service/dataset/fork_routes.go:353 — `CreateForkDataset` (kb UPDATE by `kb.ID`) — X on the newly created row. Cannot target a deleted dataset's row (new id). Not a waiter for this delete.

A17. internal/service/user_delete.go:1245 — `deleteDatabaseRows` (kb DELETE by id list) — X. Caller chain: `DeleteTx` (user_delete.go:195, 171) ← `admin Service.DeleteUser` (internal/admin/service.go:302, 328) ← DELETE /users/:username (internal/admin/router.go:70, admin mode). Cross-process (admin). Yes, for datasets of the deleted user.

A18. internal/service/user_delete.go:1270-1276 — `deleteDatabaseRows` (kb counter UPDATE for surviving datasets, by id) — X. Same chain as A17. Yes, for surviving datasets of the user's documents in other datasets.

A19. internal/service/ingestion_task_service.go:461-464 — `resetDocumentForRun` (kb CASE-guarded decrement after doc FOR UPDATE at :442 and doc UPDATE at :445) — X. Caller: `PrepareValidatedRun` (ingestion_task_service.go:477) ← ingestion_service.go:753 (ingestor run). Yes.

A20. internal/service/document/document_upload.go:321 is a file folder row FOR UPDATE, not a kb row. Excluded from the kb list.

A21. internal/service/document/document_apply_parser_config.go:66-67 — `ApplyDatasetParserConfig` (non-fork): kb FOR UPDATE by id and status — X. Entry: POST /:dataset_id/documents/apply-parser-config (router.go:392) → `DocumentHandler.ApplyDatasetParserConfig` (handler/document_apply_parser_config.go:13) → `ApplyDatasetParserConfig` (document_apply_parser_config.go:43). Yes. Not under `lockDocumentParse`. Lock order here: kb (:66) then docs (:111) then tasks (:126).

A22. internal/service/document/fork_apply_parser_config.go:95-96 — `applyForkDatasetParserConfig` (fork): kb FOR UPDATE by id — X. Reached from `ApplyDatasetParserConfig` (document_apply_parser_config.go:53). Yes. Lock order here: docs (:49), tasks (:82), kb (:95). The non-fork path (A21) takes kb first. This ordering difference is recorded, not judged.

A23. internal/dao/kb.go:433-434 is the only production S lock on the kb row (A3).

Reads on the kb row that take no lock (not waiters): kb.go:193 NameExists, :242 Count, :259 ListByResourceIDs, :332 GetOwnerFilterByQuery, :347 GetDetail, :375 DuplicateName, :475 GetAllIDs, :508, :520; dao/fork_vision_generation.go:17 DatasetVisionGeneration; dao/visual_graph_ledger.go:208 ReadFence (plain Count, no locking clause); permission/database_source.go:486, :973; forkquery/dataset_readable.go:29; forkquery/route/store.go:194.

Migration writes (dao/migration.go:782-791, 1610) are startup migrations, not request paths (INFERRED from the function names; not traced).

## B. document row (by id)

B1. internal/dao/document.go:58-62 — `DocumentDAO.GetByIDForUpdate` (doc FOR UPDATE by id) — X. Callers: `ensureRunIdentity` (ingestion_task_service.go:1442) ← `createAndEnqueueWithKBCache` (:1167, 1200) and `ScheduleCreatedTasks` (:1332); `retryWithFreshRunIdentity` (:1232) ← `createAndEnqueueWithKBCache` (:1178). Entry for `ScheduleCreatedTasks`: ingestor (ingestion_service.go:332). Yes: the parse-start path runs on the document being deleted, outside `lockDocumentParse`, unless it is reached from `StartParseDocuments` (document_parse.go:152, which holds the lock). INFERRED: `createAndEnqueueWithKBCache` is reached through `StartParseDocuments`, so the create-run path is excluded in-process; the ingestor scheduler path (:332) is not.

B2. internal/dao/document.go:87-89 — `DocumentDAO.UpdateByID` (doc UPDATE by id) — X. Callers (codegraph, 12):
- `UpdateRunState` (document_crud.go:214) ← `docProgressSvc.flush` (internal/ingestion/service/progress_sink.go:179) and `ingestion_service.go:1236` (ingestor). Not under `lockDocumentParse`. Yes.
- `Ingest` (document_ingest.go:277 cancel/RUNNING branch, and :309 after the clear's `unlock()` at :304; both outside `lockDocumentParse`) ← handler `DocumentHandler.Ingest` (handler/document.go:1473, 1506) ← POST /ingest (router.go:329). Yes.
- `resetStoppedDocumentProgress` (ingestion_task_service.go:1862) ← `FinalizeStoppingTask` (:1824, :1842) ← `finalizeStoppingTask` (internal/ingestion/service/ingestion_service.go:1886) and fork_document.go:578 (ingestor). Yes.
- `writeStatusTx` (document_dataset_update.go:241) ← `BatchUpdateDocumentStatus` (document_dataset_update.go:126; :147, :169) ← POST /:dataset_id/documents/batch-update-status (router.go:391); and `updateDocumentStatusOnly` (document_parse.go:1175) ← `UpdateDatasetDocument` (document_dataset_update.go:655) and `UpdateForkDocument` (fork_document_update.go:210). `UpdateDatasetDocument` ← PATCH /:dataset_id/documents/:document_id (router.go:441). Yes. Not under `lockDocumentParse` (grep). This is the status toggle.
- `applyDocumentRename` (document_dataset_update.go:1244) ← `updateDocumentNameOnly` (:1168) ← `UpdateDocument` (document_crud.go:146) ← PUT /:id (router.go:327), and `UpdateDatasetDocument` (:632). Yes.
- `applyKnowledgebaseParserConfig` (document_parse.go:283) ← `StartParseDocuments` (document_parse.go:167), under `lockDocumentParse` (:152; INFERRED that the lock is held over :283, not read). Excluded in-process.
- `ensureSyncDocumentPostWrite` (sync_document.go:450) ← `Upsert` (sync_document.go:98); `lockDocumentParse` at :440 is in the same function. Excluded in-process; syncer is cross-process (internal/syncer/sync_runner.go:474 → Upsert).
- `updateSyncDocument` (sync_document.go:264, 295) and `insertSyncDocument` (sync_document.go:169) ← `Upsert` (sync_document.go:120, 122); `lockDocumentParse` at :301 and :165. Excluded in-process for the taking path; syncer is cross-process.
- `renameLinkedDocuments` (internal/service/file/file_folder.go:999) ← `moveIntoFolder` (file_folder.go:824) ← `MoveFiles` (file_folder.go:660) ← POST /move (router.go:483). Yes, when the moved file is linked to the document.

B3. internal/dao/document.go:92-96 `IncrementCounts` (doc UPDATE) — 0 non-test callers. Not a waiter in practice.
B4. internal/dao/document.go:103-104 `DocumentDAO.Delete` — 0 non-test callers.

B5. internal/service/document/document_crud.go:161-196 — `ApplyDocCounts`: doc FOR UPDATE by id and kb_id (:164, X), doc UPDATE (:174, X), kb UPDATE (:189, X). Callers: `docStateSvc.apply` (internal/ingestion/service/doc_state.go:107) and `purgeForkDocument` (fork_document.go:654) ← `sweepForkPurges` (fork_document.go:537, 547). Ingestor (INFERRED from location). Not under `lockDocumentParse`. Yes.

B6. internal/service/document/document_crud.go:201-215 — `UpdateRunState` (doc UPDATE via UpdateByID). Callers as in B2. Not under `lockDocumentParse`. Yes.

B7. internal/service/document/document_parse.go:688-698 — `releaseDocumentCounters` doc FOR UPDATE and doc UPDATE — X. Callers as in A6. Coverage: clear path (`clearParseResults` ← `clearDocumentParseResults`, document_parse.go:397) is reached from document_ingest.go:303 (under `lockDocumentParse`) and StartParseDocuments; the fork reset path (`resetForkDocument`) is not under `lockDocumentParse`, only under its fork guard (fork_document_update.go:304 pattern, INFERRED).

B8. internal/service/document/fork_document_update.go:482-499 — `commitReset` (doc FOR UPDATE by id and kb_id, then doc UPDATE). X. Caller: `forkPatchEffects.commitReset` ← `UpdateForkDocument` (fork_document_update.go:195) ← handler `UpdateForkDocument` (handler/document.go:94) ← `UpdateDatasetDocument` (handler/document.go:1825) ← PATCH (router.go:441). Under the fork guard `GuardForkDocuments` (fork_document_update.go:304), not `lockDocumentParse`. Yes.

B9. internal/service/document/fork_document_update.go:536-546 — `resetForkDocument` (doc FOR UPDATE by id and kb_id at :536, doc UPDATE at :543, then `releaseDocumentCounters` :546). X. Caller: `Reset` (fork_document_update.go:442); route not traced (INFERRED, fork reset endpoint). Not under `lockDocumentParse`.

B10. internal/service/document/fork_apply_parser_config.go:49-51 — doc FOR UPDATE by kb_id batches (X); :176 doc UPDATE parser_id by id (X). Caller: `applyForkDatasetParserConfig` (:40) ← ApplyDatasetParserConfig (document_apply_parser_config.go:53) ← POST /:dataset_id/documents/apply-parser-config (router.go:392). Yes. Not under `lockDocumentParse`.

B11. internal/service/document/document_apply_parser_config.go:111-112 — doc FOR UPDATE by kb_id batch (X); :178 doc UPDATE by `kb_id = ? AND id IN ?` (X). Same entry as B10. Yes. Not under `lockDocumentParse`.

B12. internal/service/document/document_apply_parser_config.go:126-127 — ingestion task rows FOR UPDATE (not doc/kb); listed for lock order only.

B13. internal/service/document/fork_document_update.go:542-546 — see B9.

B14. internal/service/document/fork_document_update.go:589 `BeforeWrites` → `applyDocumentRename` (document_dataset_update.go:1244) — same as B2 rename path. Reached from forksettings (internal/forksettings/document.go:353, 386). Route not traced (INFERRED fork PATCH).

B15. internal/service/ingestion_task_service.go:442-445 — `resetDocumentForRun`: doc FOR UPDATE by id (X) and doc UPDATE (X). Caller: `PrepareValidatedRun` (:477) ← ingestion_service.go:753 (ingestor). Yes.

B16. internal/service/ingestion_task_service.go:1862 — `resetStoppedDocumentProgress` doc UPDATE — see B2.

B17. internal/ingestion/forkrun/enrichment.go:499-500 — `EnrichmentRows.WriteVersion` (doc UPDATE by id, artifact_enrichment_version) — X. Callers: `PrepareEnrich` (internal/ingestion/forkrun/enrich.go:222, ingestor) and `serveEnrichmentVersion` (internal/ingestion/forkindex/enrichment.go:588) ← `serveEnrichment` (forkindex/enrichment.go:476), an HTTP gateway (route not traced). Yes. Not under `lockDocumentParse`.

B18. internal/service/chunk/chunk.go:2574-2580 — `incrementChunkStats` doc UPDATE (X, no FOR UPDATE). Callers as A8. Not under `lockDocumentParse`. Yes.

B19. internal/service/chunk/chunk.go:2609-2615 — `decrementChunkStats` doc UPDATE (X). Callers as A9. Not under `lockDocumentParse`. Yes.

B20. internal/service/document/sync_document.go:325-326 — `commitSyncDocument` doc UPDATE by id and location (X). Callers: `updateSyncDocument` (:287), `insertSyncDocument` (:161). Syncer, cross-process. `lockDocumentParse` at :301 is in the same sync flow; the in-process mutex does not cover the syncer's other process.

B21. internal/service/document/linked_file_repair.go:809-810 — `moveToOwnFileRow` doc UPDATE by id and location (X). Callers: `applyRepairEntry` (:590) and `copyThenMove` (:775) ← `applyLinkedFileRepair` (:311) ← `RepairLinkedFiles` (:179). Route not traced (INFERRED, admin or file repair endpoint). Not under `lockDocumentParse`.

B22. internal/service/dataset/crud.go:756 — `deleteDataset` doc FOR UPDATE by kb_id (X); :766 doc DELETE. See A11. Same dataset.

B23. internal/dao/connector.go:355-356 — `RebuildConnector` doc FOR UPDATE by id IN docIDs (X); :368 doc DELETE. See A10. Same document.

B24. internal/service/user_delete.go:1154 — `deleteDatabaseRows` doc DELETE by id list (X, no FOR). Chain as A17. Admin, cross-process.

B25. internal/dao/document.go:88-89 (UpdateByID) — see B2.

B26. internal/service/document/document_dataset_update.go:237-255 — `writeStatusTx` (doc UPDATE, X; plus `EnqueueTx` in the same tx). See B2. Not under `lockDocumentParse`.

Not waiters on the doc row (plain reads, no locking clause): forkrun.MarkEnrichmentDue (enrichment_marker.go:50) writes task rows, not doc rows; forkrun/enrichment.go:822 Pluck; dao/document.go many `Table("document")` list/count reads; permission/query_scope.go:99,158; permission/database_source.go:496, 956; forkquery/registry.go:411 (no locking clause, read or write by shape unverified); forkquery/gateway.go:683; forkquery/route/store.go:199; dataset/fork_vision_settings.go:466 (Pluck), :487 (Select).

## C. file2document rows and fork_document_config rows

C1. internal/dao/file2document.go:121-124 — `File2DocumentDAO.DeleteByDocumentID` (DELETE by document_id, row X on f2d rows) — X. Callers: `deleteDocRecordWithCounters` (document_crud.go:740, the delete transaction itself, on `tx`), and `convertFiles` (internal/service/document/file2document.go:246, a separate statement on `dao.DB`, not in the delete transaction) ← `LinkToDatasets` (file2document.go:178) ← POST /link-to-datasets (router.go:484). Yes, the same document (convertFiles calls RemoveDocumentKeepFile on the doc before it, file2document.go:242).

C2. internal/dao/file2document.go:99-106 — `File2DocumentDAO.DeleteByIDs` (DELETE by mapping id list, X). Caller: `deleteSingleFileRecords` (internal/service/file/file_delete.go:189) ← `deleteSingleFile` (file_delete.go:121) and `deleteFolderRecordsRecursive` (file_delete.go:289). Route not traced (INFERRED: file delete endpoint). Relevant if the mapping points at the document being deleted.

C3. internal/dao/connector.go:333-335 — `RebuildConnector` f2d DELETE by `document_id IN docIDs` (X). Same entry as A10. Yes.

C4. internal/service/dataset/crud.go:737-738 — `deleteDataset` f2d DELETE by `document_id IN docIDs` (X). Same entry as A11. Yes.

C5. internal/service/document/linked_file_repair.go:573 — f2d DELETE by mapping id (`requireOne(tx.Where("id = ?", e.MappingID).Delete(&entity.File2Document{}))`) — X. Caller: `applyRepairEntry` (:561) ← `applyLinkedFileRepair` (:311) ← `RepairLinkedFiles` (:179). Route not traced (INFERRED). Yes, if the mapping's document is being deleted.

C6. internal/service/document/linked_file_repair.go:817-818 — f2d UPDATE by `id = ? AND document_id = ?` (X). Caller: `moveToOwnFileRow` (:782) ← `applyRepairEntry` (:590) and `copyThenMove` (:775). Same entry as C5. Yes.

C7. internal/service/document/linked_file_repair.go:707 — `FOR UPDATE` on the file row (not f2d). Out of scope, listed for lock order.

C8. internal/service/document/file2document.go:330-334 — f2d INSERT for a new document (`Create`), inside `insertLinkedDocument` (:312) with file row FOR UPDATE at :318. The new mapping's document id is new, so it does not target the deleted document; the file row and the kb row (A5) are shared. Entry: LinkToDatasets (router.go:484).

C9. internal/dao/fork_profile.go:431-466 — `ForkProfileDAO.UpdateDocumentConfig`: fork_document_config FOR UPDATE by doc_id (X, :431), then UPDATE (:464, X). Callers:
- `applyForkKB` (internal/service/document/fork_document_update.go:618) ← `StartParseDocuments` (document_parse.go:195) (under `lockDocumentParse`, :152);
- `applyForkVisionToggle` (fork_document_update.go:719) ← `Ingest` (document_ingest.go:246, 288, 321; not under the lock, see B2) and `StartParseDocuments` (document_parse.go:177);
- `WriteParserConfig` (fork_document_update.go:560) ← `forksettings` `DocumentEffects.Execute` (internal/forksettings/document.go:396) ← fork PATCH (route not traced, INFERRED);
- `applyForkDatasetParserConfig` (fork_apply_parser_config.go:146) ← `ApplyDatasetParserConfig` (document_apply_parser_config.go:53) ← POST /:dataset_id/documents/apply-parser-config (router.go:392);
- `propagateForkVisionSettings` (internal/service/dataset/fork_vision_settings.go:511) ← `applyInTx` (:447) ← `updateForkDatasetPass` (fork_routes.go:618) ← PUT /datasets/:dataset_id (router.go:379). It writes the fork config of every document in the dataset (dataset-wide scope, so it can target the same document).
Yes for each, for the same document id.

C10. internal/dao/fork_profile.go:513-519 — `ForkProfileDAO.DeleteDocumentConfigs` (fork_document_config DELETE by doc_id IN, X). Callers: `deleteDocRecordWithCounters` (document_crud.go:770, the delete tx itself) and `RebuildConnector` (connector.go:382). Yes.

C11. internal/dao/fork_profile.go:502-509 — `ForkProfileDAO.DeleteByDataset` deletes fork_document_config rows `WHERE kb_id = ?` (X on those rows). Caller: `deleteDataset` (internal/service/dataset/crud.go:806) ← DELETE route (router.go:420) (see A11). Yes, the same dataset's fdc rows. (Note: the fdc row is also covered by the document's doc_id, so a same-document waiter.)

C12. internal/service/user_delete.go:1288-1294 — `removeIDs` DELETE of `ForkDocumentConfig` by `doc_id IN` (X) and by `kb_id IN` (X). Chain as A17 (admin, cross-process).

C13. internal/service/user_delete.go:130-136 — f2d read via JOIN (no locking clause). Not a waiter.

C14. internal/service/user_delete.go:1148-1151 — f2d DELETE by document_id IN and by file_id IN (X, no FOR). Chain as A17. Cross-process (admin).

Not waiters on f2d or fdc (plain reads): dao/file2document.go:79 UnmappedFileIDs; dao/file.go:661 `addFileFromKB` f2d Count; forkprofile/compile_binding.go:73; dao/migration.go:1636; service/document/linked_file_repair.go:377, 567, 578 (Count / Select).

## Not enumerated, and why

- Route paths not captured by the callers query (the handler sits above the service call chain I stopped at): the upload POSTs, the sync entry (syncer sink, internal/syncer/sync_runner.go:474), the fork reset endpoint, the linked-file repair endpoint, the chunk AddChunk route, the file delete endpoint, the DELETE /datasets route line (router.go:420 is the Setup line, not the path string). Each is marked INFERRED or "route not traced" above.
- Writers in `internal/ingestion/knowledge_compile` and `internal/ingestion/forkrun` that lock other tables (wiki_document_dirty, knowledge_compile_docs, restore leases, enrichment holds) are not document or kb row writers. Excluded by table, not by reading each statement.
- The ingestion task row locks (`GetByIDForUpdate`, `IngestionTaskDAO`) and the file folder row locks are not doc/kb rows. Excluded by table.

## Observations (not judged)

- Lock order differs between the two parser-config applies: the non-fork path locks kb (document_apply_parser_config.go:66) before documents (:111); the fork path locks documents (fork_apply_parser_config.go:49) before tasks and then kb (:95). Recorded, not judged.
- `propagateForkVisionSettings` (fork_vision_settings.go:487) reads document rows without a lock (comment at :476-478 says so); it locks fork_document_config rows FOR UPDATE through `UpdateDocumentConfig`.
- The delete transaction's kc wait (step 5) is outside this enumeration: the consumer closure that holds the kc row is not part of the kb/doc/f2d/fdc list.
