Reviewer: codex gpt-6.1-sol (profile: default)
(TIER: regular. Codex's findings were checked against the code, and an in-model pass added findings marked [own]. Raw Codex output: /tmp/claude-1000/-home-jo-rf-ragflow-go/d17595e5-cd67-4759-9ae0-88f880357782/scratchpad/codex_rc146_r1.out. Codex left the tree alone: git status shows no tracked changes.)

## Impact checked
CodeGraph is initialized. I ran `codegraph callers` on these symbols:
- GetDocumentStorageAddress: StartParseDocuments, GetDocumentPreview, DownloadDocument, SQLStore.SourceBytes; referenced by newForkRunner
- ResolveDocumentStorage: readParserBinary, newPDFEngineFromUpstream, acquireSource
- FetchBinary: readParserBinary, newPDFEngineFromUpstream
- FileService.GetStorageAddress: handler Download
- F2D DeleteByFileID: deleteSingleFileRecords
- F2D DeleteByDocumentID: cleanupFileReferences, convertFiles
- RemoveDocumentKeepFile: convertFiles, and DocRemover via deleteSingleFileRecords
- cleanupFileReferences: deleteDocumentFull
- deleteDocumentFull: DeleteDocument, DeleteDocuments
- deleteDataset: DeleteDatasets
- RebuildConnector: service, then handler, then route
- InsertDocument: UploadLocal, UploadWeb, UploadEmpty, insertSyncDocument, convertFiles
- DocumentDAO.Create: no callers
- addFileFromKB: the 5 service callers, including updateSyncDocumentFile; the DAO copy is called by InitDatasetDocs
- retireSyncObjects: updateSyncDocument
- resolveTagSourceFile: readTagSourceFile, LoadTagQueryIndex
- computeLiveFileHash: GetUncommittedChanges, then handler file_commit.go:545
- SourceRef: exportObjects

Codex also checked (table in the raw output): FileDAO Delete/DeleteByIDs, reparentAndDeleteFolder, the storage Move/Copy/moveWithRollback implementations, forkindex serveObjectDelete/Compensate, the importer rollback, and the sidecar storage adapters.

The storage Get/ObjExist methods have no single callable symbol, so for them I ran one receiver-agnostic literal sweep over internal/ and cmd/ (42 hits, list at /tmp/claude-1000/-home-jo-rf-ragflow-go/d17595e5-cd67-4759-9ae0-88f880357782/scratchpad/get_sweep.txt). I read every hit not already in the enumeration. Apart from findings 6 and 7, none reads a document's or File's source blob.

## Findings
Each finding: UNIT | VERDICT | REASON | EVIDENCE | SCOPE.

1. [own] UNIT A+B (data shape at :18-19; cleanupFileReferences caveat at :29; user delete at :38) | WRONG/INCOMPLETE, High | A linked document can resolve to ANOTHER document's blob in the target bucket, not only to a missing one. Deleting it can then destroy that other document's blob.
   EVIDENCE:
   - convertFiles makes the name unique (file2document.go:236 UniqueDocumentName) but keeps location = the source File's L (:262-264).
   - Uploads make the name unique per dataset (document_upload.go:73-79, NameExistsInKB), but the location is unique only by object existence in the dataset's bucket (:89-93). StorageObjectName at attempt 0 is the plain filename (utility/file.go:277-284).
   - Scenario: B already holds its own "report.pdf" at B/report.pdf. Linking A's "report.pdf" creates "report(1).pdf" with location "report.pdf". Parse, preview and download read B's unrelated bytes (document_crud.go:54, document_storage.go resolver).
   - The reverse order (link first, upload later) collides only when the linked document's name differs from its location: after a rename, or when L carries a suffix or a parent path. A later upload whose unique name equals L sees no object at B/L and takes that key.
   - Deleting the linked document as the last link removes B/L (document_crud.go:634, kbID = the deleting document's dataset). User delete removes (document.KbID, L) for every document the user created, including ones in other datasets (user_delete.go:203, :306-314).
   - Upstream has the same code (origin document_upload.go:91, :313; convertFiles is the same per the hard facts).
   SCOPE: enumeration text :18-19, :29, :38 and design finding 3.

2. [Codex, verified] UNIT U1 | ANSWERED: depends on the backend.
   - MinIO (minio.go:93-111 keeps the logical bucket in the key in single-bucket mode; Copy stats the source at :468), S3 (s3.go:114-132, s3base.go:323-351), GCS (gcs.go:267-296) and memory (memory.go:243-287) all copy from (folder id, L). That object does not exist, so Copy fails, Move returns false, and moveEntryRecursive returns "move file failed at storage layer" (file_folder.go:805-806).
   - OSS with a configured bucket drops the logical bucket from the key (oss.go:98-110). There the source is found and Move succeeds. The File keeps source_type knowledgebase, and the folder-recursion delete has no source check on children (file_delete.go:203-254).
   - Lab: MinIO (the minio container is running; STORAGE_IMPL=OSS is commented out in docker/.env:413).
   - [own] Moving a whole dataset folder first creates a LOCAL (source "") folder at the destination (dao/file.go:409-425 via file_folder.go:762), then fails on the first child. The empty folder is left behind.
   SCOPE: U1 text.

3. [Codex, verified] UNIT A/B (:18, :29) | INCOMPLETE, Low (OSS-only) | With single-bucket OSS, (A, L) and (B, L) are the same physical object (oss.go:98-110). RC-146 does not show there, and removing at (B, L) on the last link deletes the original. SCOPE: data-shape text.

4. [own] UNIT A | MISSED, Low | Syncer prune is a further entry point into document delete: sync_prune_service.go:48-66 DeleteStale calls DeleteDocument, which reaches cleanupFileReferences. It inherits that path's link handling and finding 1. Upstream same (origin :62). SCOPE: row :30.

5. [Codex+own, verified] UNIT A | MISSED, Low | File-row deletes not listed:
   - reparentAndDeleteFolder (dao/file.go:514-528, reached from newAFileFromDataset :600-620): dedupes knowledgebase folders, reparents the children, hard-deletes the duplicate. No storage effect, because knowledgebase blobs are keyed by dataset id.
   - initSkillsFolder dedupe (file_folder.go:229).
   - moveEntryRecursive deletes the source folder row (file_folder.go:780).
   None removes a linked File. SCOPE: Kind A table.

6. [Codex+own, verified] UNIT A/B/C | MISSED, Low (lab-only):
   - forkindex gateway object deletes (state.go:207 serveObjectDelete, :273 Compensate) through RemoveObj (fork_document.go:110). These are fork-derived objects, absent upstream.
   - labdata importer, manual-runner only: creates file and file2document rows verbatim from production (importer.go:686-699) plus documents (:667); rollback deletes journalled rows and objects (:1193-1225).
   - [own] labdata exporter SourceRef(kb_id, location) (selection.go:154, export.go:996-1034) is a fourth copy of the (doc.kb_id, doc.location) rule. A production linked document fails the export as "missing in production".
   SCOPE: Kind A/B/C tables.

7. [Codex+own, verified] UNIT B row :52 / U2 | WRONG, Low | computeLiveFileHash reads (requested folderID, L), not (parent_id, L) (file_commit.go:1394, called at :1150). Any readable folder is accepted (handler/file_commit.go:137-147), and collectAllFilesRecursive has no source filter (:1189-1200). SCOPE: row :52.

8. [own] UNIT A row :38 | INCOMPLETE, Low | User delete:
   - Removes the blobs of LOCAL files whatever F2D links other tenants' documents hold on them (user_delete.go:349-361). Those documents resolve through (file.parent_id, L) and lose their source.
   - Removes (document.KbID, L) for documents the user created in other users' datasets (:203, :306-314); see finding 1.
   - Deletes F2D rows of other users' documents by file_id (:935).
   "blobs: KB-source files skipped" covers only the file loop. SCOPE: row :38.

9. [own] UNIT A row :32 | INCOMPLETE, Low | Link in replace mode (file2document.go:204-215) can remove the OWNER document in A, the one whose bucket holds the blob. Only non-owner links then remain, and no remaining document points at the blob's bucket. "doc-only" understates this. Upstream same. SCOPE: row :32.

10. [own] UNIT C / location drift | MISSED, Low | updateSyncDocumentFile (sync_document.go:444-472) rewrites the shared File's name and location on a sync update, without regard to links (mappings[0] only). Linked documents keep the old location; retireSyncObjects keeps the old key because a document names it (sync_document.go:390-402). This is the same class as the file_commit row :42. When there is no F2D it re-attaches through addFileFromKB (:452-457). Upstream has it (origin: 4 matches). SCOPE: Kind C row :59 and row :42.

11. [Codex, verified] UNIT A row :40 and design finding :90 | WRONG LABEL, Low | chunk.go:2032 is restoreChunkImage, which is absent upstream (only removeChunkImage exists there). Finding :90 ("every site exists upstream") contradicts the lab-only rows :39-40 and forkindex/state.go, which is absent upstream. SCOPE: :40, :90.

12. [Codex, verified] UNIT C row :59 | WRONG, Low | UploadEmptyDocument (document_upload.go:141-172) writes no blob and has an empty location, but sits inside the range described as "blob into kb bucket". SCOPE: row :59.

13. [Codex, verified; own downgrade] UNIT B | MISSED, Low | Readers of derived objects are not listed: the image by composite id (document_artifact.go:63), the thumbnail (doc.KbID, :81), the chunk-image read (chunk.go:1962), and the fork gateway reads (visiongateway.go:455 serveObjectGet; forkquery/gateway.go:700-744, inventory only). All of them read objects written into the document's own dataset bucket, so they are consistent for linked documents and do not change the design inputs. SCOPE: Kind B table (optional note).

## Unresolved items
- U1: see finding 2. It fails on MinIO/S3/GCS/memory, which includes the lab, and succeeds on single-bucket OSS.
- U2: Yes, by code, for both.
  - Tag sources accept any tenant File with a location (tag_source.go:814-838, no source_type filter); tag_file_id is user-writable. The read at (folder id, L) fails loudly (:847-850). Upstream same.
  - computeLiveFileHash: a knowledgebase folder can be requested (finding 7). The read misses and returns "", so the change is silently treated as unmodified (file_commit.go:1150-1157).
- U3:
  - skill_indexer reads (file.ParentID, L), falling back to tenantID (skill_indexer.go:803-815). Knowledgebase Files sit under .knowledgebase, not skills, and cannot be moved there on non-OSS backends (U1).
  - Sidecar: the canonical run gets source bytes from Go (forkrun SourceBytes, which uses GetDocumentStorageAddress) through the capture adapter (vision_sidecar/canonical.py:229-270). Gateway reads are limited to inventoried derived objects. The vendored get_storage_address exists but is not the active resolver (Codex claim; I confirmed only the canonical and gateway paths).
  - Chunk images: written and read in the document's own dataset bucket, so they are consistent.
- U4: The code settles only "unspecified": Where/Find without an order (dao/file2document.go:66-70), and f2d[0] is used (file_content.go:36-45). SUSPECTED: on InnoDB the file_id secondary index (entity/file.go:42) returns rows in (file_id, id) order with random ids, so f2d[0] is the smallest random id, not the owner.
- Register cross-reference: LinkToDatasets is at handler/file.go:593 (confirmed).

## Verified clean
- Hard facts 1-5 hold as stated.
- Rows :26, :28 (RC-147 sites) and :29's link check on the row are correct.
- Upstream "same" holds for deleteDataset, RebuildConnector, cleanupFileReferences, user_delete, document_upload, sync_prune and tag_source.
- Kind C is complete for Go document creation: InsertDocument has 5 callers and DocumentDAO.Create has none. The only other writer is the labdata importer (finding 6).
- The File/Parser/Chunker/VisionEnhancement "bucket"/"path" input overrides bypass resolution, but no non-test producer sets them (the global seed list is in globals.go:61-73). SUSPECTED, grep-based.

## Tests touched
None. This was a read-only review.

## Verdict
SHIP WITH FIXES. Finding 1 changes the design inputs: RC-146 can mean wrong bytes, not only missing ones, and the last-link and user-delete paths can remove another document's blob. Finding 2 settles U1. Findings 3-13 are completeness and label corrections that do not change the design choice.
