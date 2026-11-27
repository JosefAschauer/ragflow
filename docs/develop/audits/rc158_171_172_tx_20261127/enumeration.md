# Transaction-group enumeration (read-only), HEAD 23a5bc7dc, repo /home/jo/rf/ragflow_go

Method: rg over internal/ (non-test) for entity.Document / File2Document / File / clause.Locking / FOR UPDATE / knowledgebase UPDATE sites; CodeGraph `callers` for insert helpers (insertDocumentTx, InsertDocument, addFileFromKB, GetLatestByFolderID, deleteSingleFileRecords, deleteFileRow, deleteDataset, RemoveDocumentKeepFile, deleteDocumentFull). Enclosing functions mapped with awk. Tags: VERIFIED = code read at the cited line; INFERRED = reasoning or untraced caller.

## 0. Lock primitives in use (VERIFIED)
- LockParentFolder: internal/dao/file_object.go:250-261 — `clause.Locking{UPDATE}` on the folder row, requires type folder.
- KB row lock as a locking read: document_upload.go:276 (ensureKBFolder, FOR UPDATE, `Take`).
- KB row write lock as an implicit X lock from `UPDATE knowledgebase SET doc_num=doc_num+1`: document_crud.go:426-428 (insertDocumentTx). No explicit FOR UPDATE on the KB row in that path.
- Profile row FOR UPDATE: fork_profile.go:164-170 (readProfileConfig, lock=true), used by LockProfileConfig (:198), SnapshotDocumentConfig (:283-285), UpdateConfig (:245-).
- fork_document_config row FOR UPDATE: fork_profile.go:319-321 (UpdateDocumentConfig).
- DocumentDAO.GetByIDForUpdate: dao/document.go:57-59 (callers: ingestion_task_service.go:1080; INFERRED: no other callers, grep-verified in non-test code).
- File row FOR UPDATE in file-link tx: service/document/file2document.go:289.
- Dataset delete tx (crud.go:604-665): NO Locking clause anywhere in the tx (VERIFIED by reading 604-665).

## A. Writers that INSERT a `document` row (entity.Document)
Only one constructor path, `insertDocumentTx` (document_crud.go:414-436), reached by:
- InsertDocument (document_crud.go:400-411): own tx `dao.DB.Transaction`; callers below.
  1. UploadLocalDocuments — document_upload.go:103 (InsertDocument), then addFileFromKB :112 (separate tx). Per-file.
     - Before it: ensureKBFolder tx (KB FOR UPDATE, document_upload.go:271-294, lock at :276) — committed separately, BEFORE InsertDocument. The KB lock is NOT held during the insert.
     - Existence check: RowsAffected==0 on the KB UPDATE returns "knowledgebase %s not found" (document_crud.go:427-431) → whole tx rollback. VERIFIED.
     - Dataset folder lock: taken only in addFileFromKB's own tx (document_upload.go:337 LockParentFolder). Not the same tx as the insert. VERIFIED.
     - Lock order inside insert tx: doc INSERT (no lock on existing rows) → KB UPDATE (X on KB row, :426) → grantDocumentOwnerEE (stub: service/document/stub.go:31, returns nil) → fork profile FOR UPDATE + fork_document_config INSERT (fork_profile.go:283-300) when forkmode enabled.
  2. UploadEmptyDocument — document_upload.go:258 (InsertDocument), addFileFromKB :262. Same shape as 1; no file upload.
  3. UploadWebDocument — document_upload.go:429 (InsertDocument), addFileFromKB :437. Same shape; ensureKBFolder called before fetching the URL (:~400).
  4. insertSyncDocument (connector/syncer path) — sync_document.go:138; ensureKBFolder :141ish (own tx, KB lock); `publish` closure: `InsertDocument` at sync_document.go:162 under `lockDocumentParse(doc.ID)` (in-process mutex, document_parse.go:45, not a DB lock); then UpdateByID location (plain, :166), then addFileFromKB :170. INFERRED: the syncer reaches Upsert (sync_document.go:53) through the service.DocumentUpsert interface; I did not trace the interface callers.
  5. updateSyncDocumentFile — sync_document.go:444-456 calls addFileFromKB (:456) to re-create a missing File row for an existing doc (no document INSERT).
- insertDocumentTx called directly (bypassing InsertDocument's own tx):
  6. copyDocumentToDataset — document_upload.go:140; ensureKBFolder :152 (own tx); then ONE tx at :186-206: LockParentFolder(kbFolder) :191 → insertDocumentTx :195 (doc INSERT, KB UPDATE, profile FOR UPDATE, config INSERT) → File INSERT :200 → f2d INSERT :203, wrapped in dao.RetryLockConflicts (:186). Called from linkDatasetFile (file2document.go:410). Folder lock BEFORE KB UPDATE here.
  7. insertLinkedDocument — file2document.go:283-310: tx: File FOR UPDATE :289 (file row first) → insertDocumentTx :297 (doc INSERT, KB UPDATE, profile, config) → f2d INSERT :301. No folder lock. Caller: convertFiles (file2document.go:264) for non-dataset source files. RetryLockConflicts. VERIFIED.
- Other document-row INSERT sites (all VERIFIED as non-runtime or non-dataset):
  8. dao.DocumentDAO.Create — dao/document.go:40-42 has ZERO callers (CodeGraph and rg, non-test). Dead code.
  9. forkquery/labdata/importer.go:667 `tx.Create(doc)` (lab data importer, phase1). Lab-only import tool; not a dataset write path under normal operation (INFERRED on the usage context).
  10. forkquery/retrievaltest/world.go:76 and ingestion/testutil/helpers.go:215 — test fixtures in non-test files (world.go is a harness). Not runtime writers.
  11. ingestion/task/debug.go:61 builds an in-memory entity.Document value (KbID "") for canvas debug; no INSERT (VERIFIED: value literal only).
  12. ingestion/forkrun/admit.go:199 — passes an existing doc to admission; no INSERT.
  13. Notes: no notes writer of document rows found (rg "note" in non-test file names: none).
  14. knowledge_compile, ingestor, connectors' own writers: none found inserting entity.Document (grep of Create/Save in knowledge_compile and forkrun: only task/ledger/queue rows).
- Repair CLI (not an API path): service/document/linked_file_repair.go:796-830 moveToOwnFileRow — NO document INSERT, but document UPDATE (location) and File INSERT under folder (see C). Invoked from applyLinkedFileRepair (:318) ← RepairLinkedFiles (:179) ← cmd/repair_linked_files.go:18 ← cmd/ragflow_server.go:710.

Per-site lock summary for A (the question "does it lock the KB row, when, does it check KB exists under that lock, does it lock the .knowledgebase folder row, order"):
| site | KB lock | KB exists check under lock | dataset folder row lock | order |
| UploadLocal/Empty/Web (document_upload.go:103/258/429) | ensureKBFolder FOR UPDATE in a PRIOR committed tx (:276); none during insert | insert tx: RowsAffected on KB UPDATE (document_crud.go:427) | separate later tx: LockParentFolder (:337) | KB(prior tx) → [doc, KB UPDATE, profile, config] tx → folder → File → f2d (3 txs, not atomic) |
| insertSyncDocument (sync_document.go:162) | same as above | same | addFileFromKB :170 separate tx | same 3-step shape, plus parse mutex |
| copyDocumentToDataset (document_upload.go:195) | prior ensureKBFolder tx | RowsAffected (inside insertDocumentTx) | FOR UPDATE on folder FIRST in the write tx (:191) | folder → doc → KB UPDATE → profile → config → File → f2d (ONE tx) |
| insertLinkedDocument (file2document.go:297) | none explicit; KB UPDATE only | RowsAffected | none | File FOR UPDATE (:289) → doc → KB UPDATE → profile → config → f2d (ONE tx) |
| repair moveToOwnFileRow (linked_file_repair.go:796-830) | ensureKBFolder called outside its tx (:788) | none | NONE (File INSERT with no LockParentFolder) | document Take (plain) → doc UPDATE → File INSERT → f2d UPDATE (ONE tx, no locking reads) |

## B. Writers that INSERT `file2document` (entity.File2Document)
- document_upload.go:203 (copyDocumentToDataset tx): after folder FOR UPDATE and File INSERT. VERIFIED.
- document_upload.go:343 (DocumentService.addFileFromKB tx, :328-347): after folder FOR UPDATE (:337) and File INSERT (:340). VERIFIED.
- file2document.go:301 (insertLinkedDocument): after File FOR UPDATE (:289) and doc insert. VERIFIED.
- dao/file.go:647-666 (FileDAO.addFileFromKB, legacy DAO path): f2d INSERT after LockParentFolder (:656) and File INSERT (:659). Reached by InitDatasetDocs (dao/file.go:519-567, addFileFromKB call :~560) ← FileService.initDatasetDocs (file_folder.go:207-209) ← listFiles (file_folder.go:86). Own tx; called on the list path with dao.DB. VERIFIED call chain via CodeGraph; INFERRED that it runs on every list (only when the dataset folder is absent or the doc has no mapping — read at dao/file.go:519-541).
- linked_file_repair.go:817-824: f2d UPDATE (file_id re-point), not an INSERT; in moveToOwnFileRow's tx (see A).
- forkquery/labdata/importer.go:683 (`tx.Create(f2d)`, lab import), :815.
- dao/file2document.go:79 is a read (UnmappedFileIDs / GetKBInfoByFileID, no lock).
NO f2d writer takes the Document or KB row FOR UPDATE; KB/doc rows are only touched through insertDocumentTx's UPDATE.

## C. Writers that INSERT a File row under a dataset's knowledgebase folder (source_type knowledgebase)
- document_upload.go:200 (copyDocumentToDataset tx): folder FOR UPDATE first (:191). VERIFIED.
- document_upload.go:340 (addFileFromKB tx, :328-347): folder FOR UPDATE (:337). VERIFIED.
- dao/file.go:656-659 (FileDAO.addFileFromKB): folder FOR UPDATE (:656). VERIFIED. Reached from InitDatasetDocs.
- dao/dataset_file_row.go:25-44 DatasetDocumentFile — builds a row (source knowledgebase). Callers: linked_file_repair.go:796 (moveToOwnFileRow, NO folder lock, see A) and labdata importer.go:812 (lab). VERIFIED.
- Folder-creators of the kb folder chain (source_type knowledgebase, type folder), no folder lock on parent:
  * newAFileFromKB — document_upload.go:296-322: called in ensureKBFolder's tx (KB FOR UPDATE :276 first) for kbRoot (under root, `.knowledgebase`) and the dataset folder (under kbRoot). Create at :319 with NO LockParentFolder on root or kbRoot. VERIFIED. Concurrent creators serialize only on the KB row (and the root/kbRoot lookup is a plain Query, :297).
  * dao/file.go:592-620 newAFileFromDataset (plain DB, dedupe-by-find, called from InitDatasetDocs with dao.DB, no tx): creates folder with no lock (file.go:~600 Create). VERIFIED.
  * dao/file.go:409-420 FileDAO.CreateFolder: callers createFolderRecursive (file_folder.go:427) under LockParentFolder (:423) and CreateFolder (file_folder.go:513) under LockParentFolder (:509).
- Non-kb-source File creators under a folder that may be the kb folder (not source knowledgebase, listed for completeness): file_upload.go:155 (LockParentFolder), skill_space.go:315-318 (LockParentFolder), file_folder.go:423/509.
- Create at dao/file.go:220 (GetRootFolder creates the root if absent): plain db, no lock (INFERRED: root creation is per-tenant, not in scope).

LockParentFolder callers (complete, rg non-test): dao/file.go:656; service/skill_space.go:315; service/file/file_upload.go:155; service/file/file_folder.go:423, :509; service/document/document_upload.go:191, :337.

## D. Other writers that lock or update KB rows or document rows (lock order judgement)
KB row, explicit locking read (FOR UPDATE):
- document_upload.go:276 — ensureKBFolder tx (:271-294). Then folder creates (no locks). Callers: UploadLocal/Empty/Web, copy, sync (:141), repair (:788).
- dataset/update.go:636 — lockAccessibleDatasetForUpdate (tx at :186). Then rename: renameDatasetFolder (update.go:535-~600; File entries read/updated :564; no LockParentFolder — INFERRED from grep: no LockParentFolder in dataset package) and KB UPDATE :470. Order: KB → folder rows.
- fork_routes.go:523-524 — updateForkDatasetPass tx: KB FOR UPDATE (via lockAccessibleDatasetForUpdate) → UpdateConfig (profile FOR UPDATE, :543) → KB UPDATE :588 (name uniqueness) and :700 → renameDatasetFolder :600. Order: KB → profile → folder.
- document/document_apply_parser_config.go:51-113 — ApplyDatasetParserConfig tx: KB FOR UPDATE (:53, first statement) → docs FOR UPDATE in pages of 200 (:98, by kb_id) → tasks FOR UPDATE (:113). Order: KB → docs → tasks. **Opposite to the L18 order the delete and insert comments state (docs → KB)**. VERIFIED.
- document/fork_apply_parser_config.go:44-176 — applyForkDatasetParserConfig tx: docs FOR UPDATE (:49, batches by kb_id) → tasks FOR UPDATE (:82) → KB FOR UPDATE (:95) → profile FOR UPDATE (:104 LockProfileConfig) → fork_document_config FOR UPDATE (:146 UpdateDocumentConfig) → doc UPDATE (:176). Order: docs → tasks → KB → profile → doc config (matches L18 comment). VERIFIED.
- Non-dataset KB-adjacent: fork_document_update.go:446-465 (commitReset tx: doc FOR UPDATE :448 with kb_id, then doc UPDATE :465), :500-509 (resetForkDocument: doc FOR UPDATE :502 → doc UPDATE :509). These do not touch KB row. VERIFIED.

KB row, implicit X via UPDATE (counter writers; no explicit lock on the KB row before the write):
- InsertDocument/insertDocumentTx — document_crud.go:426 (see A).
- deleteDocRecordWithCounters — document_crud.go:545-575: tx: doc DELETE :546 (no prior lock) → KB UPDATE doc_num/chunk_num/token_num :556 → fork config DELETE. Callers: deleteDocumentFull (document_crud.go:321), RemoveDocumentKeepFile (:380), rollbackAddFileFromKBError (:580), rollbackSyncInsert (sync_document.go:198). VERIFIED. Note: the doc is deleted BEFORE the KB row is touched (doc → KB order).
- ApplyDocCounts — document_crud.go:161-196: doc FOR UPDATE :163 → doc UPDATE → KB UPDATE :188 (only if delta != 0). Callers: ingestion/service/doc_state.go:78, ingestion/service/fork_document.go:430. VERIFIED. Order doc → KB.
- chunk.go incrementChunkStats (tx :1859, doc UPDATE then KB UPDATE :1880ish, no FOR UPDATE) — callers chunk.go:1641. decrementChunkStats (tx :1894, doc UPDATE then KB UPDATE :1909-1916) — caller chunk.go:1419. VERIFIED (no explicit lock; implicit X on each UPDATE, order doc → KB).
- releaseDocumentCounters — document_parse.go:570-606: doc FOR UPDATE :572 → doc UPDATE :582 → KB UPDATE :596. Callers: clearDocumentAndKBCountersForRerun tx (document_parse.go:509-512) and fork_document_update.go:512. VERIFIED. Order doc → KB.
- resetDocumentForRun — ingestion_task_service.go:330-~360 (tx :331): doc FOR UPDATE :333 → doc UPDATE → KB UPDATE :352. Caller ingestion_task_service.go:368. VERIFIED. Order doc → KB.
- ingestion_task_service.go:1079-1084 tx: docs.GetByIDForUpdate (dao/document.go:57) → task FOR UPDATE. No KB row. VERIFIED.
- connector.go RebuildConnector — dao/connector.go:298-~400 (tx :298): sync logs DELETE → f2d read + DELETE by document_id (:331-334) → File DELETE by predicate (source knowledgebase, :335-341) → docs FOR UPDATE (:353-356) → doc DELETE → KB UPDATE (:369-377) → fork configs → task DELETE → connector status UPDATE. Order: f2d → File → docs → KB → fork → tasks. VERIFIED. Caller: service/connector.go:1149.
- admin/user_delete.go:1166 — deleteDatabaseRows KB UPDATE (updates map); user-delete tx; no prior KB lock (not enumerated further, INFERRED: the user-delete path is a bulk tx).
- dao/kb.go:452 AtomicIncreaseDocNumByID and :462 DecreaseDocumentNum: ZERO callers (rg non-test). Dead.
- dao/migration.go:738-747 removeParserConfigKeys — migration, KB UPDATE.
- service/dataset/crud.go:257 (a tx; enclosing function not identified) — KB insert path (INFERRED).
- service/dataset/fork_routes.go:342-352 CreateForkDataset tx: KB UPDATE (ext columns) after KB insert; no lock.
- dao/visual_graph_ledger.go:208 ReadFence — KB COUNT read in a tx (no lock).

Other FOR UPDATE / SHARE on tables that may sit in the same transaction as a KB/doc writer (not KB/doc themselves):
- knowledge_compile/scheduler.go:290-722: KnowledgeCompileDataset / backlog rows by dataset_id FOR UPDATE (dataset row of the compile scheduler, not the knowledgebase row). INFERRED table name from the FirstOrCreate at :290-292 and the comment "the dataset row (SELECT ... FOR UPDATE)" (scheduler.go:322). No KB row lock in those txs (VERIFIED by absence in the Where clauses).
- forkrun/enrichment_run.go:319-323 lockHolds: fork_resource_hold rows FOR UPDATE in key order; ensureHolds (:309-316) INSERT ... ON CONFLICT DO NOTHING first. INFERRED: the guard path (purge.go:337 GuardForkDocuments, :466 GuardDocumentsByID) uses these holds; not traced further.
- ingestion/knowledge_compile/wiki_dirty.go:82, :138 (document_id / queue rows).
- ingestion_task_service.go:1319 (pipeline log run row).
- dao/fork_profile.go:167 (profile row, via readProfileConfig lock=true, in UpdateConfig/LockProfileConfig/SnapshotDocumentConfig). VERIFIED.
- dao/connector.go:418 (ResumeFailedSyncTask, sync_logs, skipped on sqlite).
- admin/user_delete.go:790, :1199 (SHARE on ledger rows), :1326 (File rows UPDATE FOR), :1351 (file_object rows).
- service/tenant.go:367/426/497 (tenant membership rows FOR UPDATE).
- dao/file_object.go:134/147 (SHARE on File rows, dataset move/copy helpers), :217 (bucket folder FOR UPDATE), :252 (LockParentFolder), :305/310 (root + moved rows FOR UPDATE) — file_folder moves.
- service/file/file_folder.go:856 (tenant root rows FOR UPDATE), :878 (moved file rows FOR UPDATE).
- service/file/file_delete.go:125 (File row, deleteFileRow), :276 (folder row, folder delete).
- service/file/file_commit.go:422 (folder FOR UPDATE), :630 (lockedCommitFiles).
- service/document/file2document.go:289 (File FOR UPDATE, insertLinkedDocument).
- service/document/linked_file_repair.go:707 (File FOR UPDATE, deleteOwnerGoneRow), :717 (File DELETE).

## E. file_commit rows: writers, deleters, head readers
Writers (INSERT):
- file_commit.go:260 — CreateCommit tx (dao.DB.Transaction at :250): `tx.Create(commit)` AFTER authorizeCommitFiles (folder FOR UPDATE :422 via authorize at :254; files FOR UPDATE :439→:630; ancestors via lockFolderAncestry :472→:639 and lockedCommitFiles :671). Order in tx: folder → target files → ancestors → commit INSERT → commit items → File UPDATE (location :308, name :345) → tree_state UPDATE :372. VERIFIED.
- file_commit.go:230 — commit struct built BEFORE the tx; ParentID from the pre-tx head read (:215), not re-read under lock. VERIFIED.
- file_commit.go:809 — RecordPageEdit tx (:808): commit INSERT + item INSERT; no lock; FolderID = dataset ID (`in.DatasetID`, :795-800); parent from GetLatestCommitIDByFileID (commit item DAO, plain, :789). VERIFIED.
- dao/file_commit.go:58 Create — used by? (rg: no call site other than the service's direct tx.Create). INFERRED: dao Create is unused.
UPDATE:
- file_commit.go:372 — tree_state UPDATE in CreateCommit tx.
- dao/file_commit.go:63-65 UpdateTreeState — ZERO callers (rg). Dead.
DELETE:
- service/file/file_delete.go:294-315 — folder delete tx (:273): folder FOR UPDATE :276 → children COUNT → folder DELETE → commit ids (:294) → commit items read/delete (:310) → commit DELETE (:315). Only deleter of commits in the file path. VERIFIED.
- admin/user_delete.go:953 (query by author_id) and :1085 removeIDs("file commits") — user deletion. VERIFIED.
- Dataset delete (crud.go:604-665) does NOT delete file_commit rows: grep for FileCommit{} non-test shows only file_delete.go:294-315 and user_delete.go:953/1085. VERIFIED. So commits of the KB folder survive a dataset delete; folder_id then points at a gone File row (INFERRED consequence).
Readers that choose the HEAD (GetLatestByFolderID, dao/file_commit.go:68-77):
- file_commit.go:215 — CreateCommit, `s.commitDAO.GetLatestByFolderID(ctx, dao.DB, folderID)`, BEFORE the tx at :250, on the pool (no tx, no lock). Result sets commit.ParentID (:238-241) and seeds tree_state (:218-226). VERIFIED.
- file_commit.go:1332 — GetUncommittedChanges, dao.DB, no tx. VERIFIED.
- (CodeGraph callers list: exactly these two.)
Other commit readers (plain dao.DB, not the head): ListByFolderID :1042, GetByID :1047/1053/1250/1425/1536/1584, ListByIDs :866.

## F. Callers of the named helpers
- deleteSingleFileRecords (file_delete.go:144): callers deleteSingleFile (:112, file path after DeleteFiles :61) and deleteFolderRecordsRecursive (:264, per child file). VERIFIED (CodeGraph).
- deleteFileRow (file_delete.go:120): only caller deleteSingleFileRecords (:169). VERIFIED.
- DeleteFiles (file_delete.go:23): handler/file.go:402; service/skill_space.go:271, :603, :608. VERIFIED. deleteSingleFile (:92) ← DeleteFiles :61. deleteFolderRecordsRecursive (:254) ← :203 (folder path) and itself (:261).
- deleteDataset (crud.go:503): ONLY caller DeleteDatasets (crud.go:490). DeleteDatasets (crud.go:409) ← handler/dataset.go:942 ← router/router.go:408 (DELETE /datasets). Test callers excluded. VERIFIED.
- RemoveDocumentKeepFile (document_crud.go:342): callers deleteSingleFileRecords (file_delete.go:157), convertFiles replace-mode (file2document.go:228). Interface method declared at service/file/file.go:36. VERIFIED.
- deleteDocumentFull (document_crud.go:281): callers DeleteDocument (:218, from handler/document.go:417) and DeleteDocuments (:268, from handler/document.go:526). VERIFIED.
- RemoveDocument (typescript-only enum) — no Go caller.
- DocumentService.Upsert (syncer path, sync_document.go:53): reached via service.DocumentUpsert interface; callers not traced (INFERRED).

## Dataset delete lock/write order (crud.go:503-700), VERIFIED
1. Plain read of docs by kb_id: crud.go:513 (dao.DB, no tx, no lock). Snapshot taken before the tx.
2. GuardForkDocuments(…docIDs): crud.go:522 (forkrun holds; see D).
3. Purge, fork profile read (forkprofile.Of) and BumpPurgeTokenUnderFence (forkrun/purge.go:172, VG fence, FencedTransaction).
4. Storage object removal, bucket removal, engine data, vision drop (outside the DB tx).
5. Tx at crud.go:604 (dao.DB.Transaction), in order:
   a. f2d read by document_id (:607, no lock)
   b. f2d DELETE by document_id (:612, X on matched rows, no prior lock)
   c. UnmappedFileIDs (dao/file2document.go:74, plain read on tx, no lock; VERIFIED by absence in the clause.Locking list)
   d. File DELETE id IN fileIDs AND source knowledgebase (:621, X on matched rows, no prior lock)
   e. Document DELETE id IN docIDs (~:627, X, no prior lock)
   f. KB-folder File DELETE by (source_type, type folder, name = kb.Name, tenant_id) (:632, predicate delete, no lock; the row is found by NAME, not by ID, and not via LockParentFolder)
   g. KB DELETE id (:641, X on KB row)
   h. ForkProfileDAO.DeleteByDataset (fork_profile.go:390-396: profile row, ForkObjectInventory rows) (:645)
   i. Task DELETE by datasetIndexTaskIDs (~:651), then Task DELETE by doc_id IN docIDs (~:657)
   j. dao.DeleteDatasetRows (visual_graph_ledger.go:414-420): Task DELETE by doc_id IN kbIDs (:663)
   No Locking clause anywhere in this tx (VERIFIED). Comment at crud.go:~636-640 names the L18 order (docs, KB, fork rows, tasks) — code matches the comment.
6. Post-commit: wipeVisualGraphAfterDelete (:~670).
Consequence to judge (INFERRED from the code shape, not run): a document inserted AFTER step 1's read and committed before step 5g is not in docIDs; its File row sits under the KB folder that step 5f deletes by name. The insert path (A) takes the KB row only as an implicit UPDATE and the folder row by LockParentFolder; the delete never takes the folder row by lock.

## File-delete lock/write order (file_delete.go), VERIFIED
deleteSingleFile (:92) → deleteSingleFileRecords (:144):
 1. f2d read by file_id (:146, dao.DB, no tx).
 2. For each doc: RemoveDocumentKeepFile (:157) = resolveDocAndKB (plain), lockDocumentParse (in-process mutex), GuardForkDocuments, cleanupDocumentTask, taskDAO.DeleteByDocIDs (plain dao.DB), deleteDocEngineData, deleteDocRecordWithCounters (document_crud.go:545: doc DELETE → KB UPDATE :556 → fork config DELETE). Each its own tx.
 3. f2d DeleteByFileID (:164, dao.DB, no tx; NOT inside deleteFileRow's tx).
 4. deleteFileRow (:120-141): tx at :123: File FOR UPDATE (:125) → File DELETE (:129).
Order across the file delete: doc → KB (per doc) → f2d → File (locked last). Folder delete (file_delete.go:273) is a separate path.

## Order summary of every enumerated tx that touches File / f2d / folder / doc / KB / profile (VERIFIED from sites above)
- Upload / sync / web / empty add (3 txs): [KB FOR UPDATE, prior tx] → [doc INSERT, KB UPDATE, profile, config] → [folder FOR UPDATE, File INSERT, f2d INSERT].
- Copy dataset file: [folder FOR UPDATE, doc INSERT, KB UPDATE, profile, config, File INSERT, f2d INSERT] (one tx).
- Link (convert) non-dataset file: [File FOR UPDATE, doc INSERT, KB UPDATE, profile, config, f2d INSERT] (one tx).
- Repair move: [doc UPDATE, File INSERT (no folder lock), f2d UPDATE] (one tx, no locking reads).
- Dataset delete: [doc snapshot plain] … [f2d DELETE, File DELETE (kb-sourced), doc DELETE, KB-folder File DELETE (predicate), KB DELETE, profile/inventory DELETE, task DELETE] (one tx, no locking reads).
- Document delete: [doc DELETE, KB UPDATE, fork config DELETE] (one tx), preceded by plain f2d read and non-tx steps.
- File delete: [doc delete tx(s)] → [f2d DELETE plain] → [File FOR UPDATE, File DELETE].
- Folder delete: [folder FOR UPDATE, child COUNT, folder DELETE, commit items DELETE, commit DELETE].
- Commit: [folder FOR UPDATE, target Files FOR UPDATE, ancestor Files FOR UPDATE, commit INSERT, item INSERT, File UPDATE, tree_state UPDATE]; HEAD read before the tx, plain.
- Connector rebuild: [f2d DELETE, File DELETE (kb-sourced), docs FOR UPDATE, doc DELETE, KB UPDATE, fork config DELETE, task DELETE].
- Apply parser (dataset): KB FOR UPDATE → docs FOR UPDATE → tasks FOR UPDATE (document_apply_parser_config.go). Fork variant: docs → tasks → KB → profile → doc config.

## Untraced / unknowns (for the caller to judge)
- Syncer callers of DocumentService.Upsert via the interface (INFERRED).
- forkrun guard hold/purge internals (purge.go:52 HoldGuard, :337, :466) — lock table and timing not traced in full.
- renameDatasetFolder body (update.go:535-600) beyond the listed File read at :564; whether it locks the dataset folder row (grep: no LockParentFolder in dataset package, VERIFIED by grep).
- user_delete.go tx internals (only the listed locking sites).
- labdata importer write paths (lab-only; not traced in full).
- Whether any caller runs concurrently with a dataset delete for the same KB outside the paths above (INFERRED: not searched beyond the enumerated writers).
Line numbers marked ~ are approximate (read from a windowed sed, not pinned by grep); all others were pinned by rg or sed output.
