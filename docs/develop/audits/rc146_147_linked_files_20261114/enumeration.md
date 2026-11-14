# RC-146 / RC-147 in the lab: linked files, enumeration (2026-11-14)

Deliverable 1 of audit → review → design → implement. Read-only; no code changed. Branch `spike/go-qdrant-rc1` at
`3e64ea275`; upstream `origin/main` f9a53a377. Register entries: RC-146 (linked document resolves to the target
bucket, no blob) and RC-147 (deleting a link destroys the shared File) in `docs/develop/production_bug_register.md`.
Method: CodeGraph callers/node for every helper named below, literal sweep (non-test) for `File2Document`,
`FileSourceKnowledgebase`, `source_type`, `.Remove(`, `RemoveBucket`, `Location`, `ResolveDocumentStorage`, `Move(`;
upstream check per site with `git show origin/main:<path>`. Enumerated by the explorer agent; the main agent
re-read the sites marked (V).

## The data shape

- Upload into dataset A (`UploadLocalDocuments`, `UploadWebDocument`, `insertSyncDocument`): blob put into bucket
  `A`; Document(kb_id A, location L); then `addFileFromKB` creates File(source_type `knowledgebase`, parent_id = A's
  folder id, location L) and File2Document(File → doc).
- Link to dataset B (`convertFiles`, `file2document.go:262-279` (V)): Document(kb_id B, location = file.location L),
  **no blob copy**, File2Document(File → new doc). The File now has links from A and B.
- Read resolution (three copies of one rule): LOCAL or empty source → (file.parent_id, file.location); any other
  source → (doc.kb_id, doc.location). A linked doc in B resolves to bucket B, where no blob exists: RC-146.

## Kind A: deletes of File, File2Document, storage objects or buckets

| Site | Function | What it does | Link-aware? | Upstream |
|---|---|---|---|---|
| `service/dataset/crud.go:552-575` | `deleteDataset` | `Remove(kb.ID, doc.location)` per document, then `RemoveBucket(kb.ID)` | No: deleting A removes the blob B's linked docs need (via the RC-146 fix they would point at A) | same |
| `service/dataset/crud.go:598-611` (V) | `deleteDataset` tx | F2D of the dataset's docs deleted; `knowledgebase` File rows with those ids hard-deleted | **No: RC-147 site** (deleting B deletes A's File row) | same |
| `service/dataset/crud.go:619-621` | `deleteDataset` tx | deletes `knowledgebase` folder File rows by tenant + name, no parent filter | No (could match a same-name folder; inferred, no test) | same |
| `dao/connector.go:313-337` (V) | `RebuildConnector` | F2D of rebuilt docs deleted, `knowledgebase` File rows hard-deleted | **No: RC-147 site** | same |
| `service/document/document_crud.go:578-640` (V) | `cleanupFileReferences` (document delete) | deletes the doc's F2D; File row and blob only when no F2D remains | Yes for the row. Caveat: blob removed from the deleting doc's bucket, so when the last link is B the blob in A leaks | same |
| `service/document/document_crud.go:216-300` | `DeleteDocument(s)` → `deleteDocumentFull` | entry points to the above | inherits | same |
| `service/document/document_crud.go:340-400` | `RemoveDocumentKeepFile` | doc rows, chunks, metadata; keeps File and blob | n/a | same |
| `service/document/file2document.go:204-215` | `convertFiles` replace mode | `RemoveDocumentKeepFile` + F2D delete for docs in KBs not requested (moves the link) | doc-only | same |
| `service/file/file_delete.go:20-58` | `DeleteFiles` (file manager) | skips `knowledgebase` source at the top level only (`:47-48`) | top level only | same |
| `service/file/file_delete.go:80-140` | `deleteSingleFile`, `deleteSingleFileRecords` | blob at `file.parent_id`, then every linked doc removed (`RemoveDocumentKeepFile`), F2D, File | No (by design for LOCAL files) | same |
| `service/file/file_delete.go:203-254` | folder recursion (objects, records) | no source-type check on children | No | same |
| `service/file/file_folder.go:737-810` | `MoveFiles` → `moveEntryRecursive` | storage `Move(parent_id, …)` then row update; no `knowledgebase` guard | No | same |
| `service/skill_space.go:665-690` | `deleteFolderRecursive` | skill-space File rows only | No (low risk, inferred) | same |
| `admin/user_delete.go:300-392`, `:932-972` | user delete | per owned doc `Remove(kb_id, loc)`, `RemoveBucket` per owned dataset; F2D and File rows of the user's tenants | blobs: KB-source files skipped; rows: no link check across users | same |
| `service/document/sync_document.go:344-368` | `retireSyncObjects` | removes a superseded staged key only if no document or File names it (`syncObjectNamed`) | Yes | lab-only |
| `service/document/document_parse.go:921-960`, `service/chunk/chunk.go:2032-2066`, `ingestion/forkrun/purge.go:72-125` | chunk images, fork purge | per document or chunk objects in the dataset bucket | n/a | same / lab-only (forkrun) |
| `document_upload.go:105-339`, `sync_document.go:110` | rollbacks of own new rows/blobs | | n/a | same |
| `service/file/file_commit.go:212-264` | file commit | new object, File.location updated; old object never removed; linked docs keep the old location | n/a (no delete; location drift) | same |

## Kind B: storage read resolution

| Site | Function | Link-aware? | Callers |
|---|---|---|---|
| `service/file/file_content.go:34-74` | `FileService.GetStorageAddress` (f2d[0], unordered) | No | `handler/file.go:549` (download fallback) |
| `service/document/document_crud.go:24-56` (V) | `GetDocumentStorageAddress` | No | `document_parse.go:128`, `document_artifact.go:257` (preview), `document_crud.go:71` (download), `ingestion/forkrun/store.go:120` (fork source bytes, via `ingestion/service/fork_document.go:129`, `server/api/fork_admission.go:96`) |
| `ingestion/component/document_storage.go:74-110` (V) | `ResolveDocumentStorage` | No | `component/parser.go:681` (parse input), `vision_enhancement_cgo.go:291`, `chunker/pdfcrop_cgo.go` |
| `handler/file.go:540-560` | file download: `Get(parent_id, loc)` then the fallback above | No | |
| `ingestion/component/tag_source.go:847`, `service/file/file_commit.go:1394`, `service/skill_indexer.go:815` | read by parent_id + location | unresolved (see U2, U3) | |

## Kind C: documents created from an existing file

| Site | What it writes | Upstream |
|---|---|---|
| `service/document/file2document.go:181-286` (V) | linked Document(kb_id target, location = file.location), F2D; no blob copy. Skips KBs already linked; replace mode moves links | same (`origin` `:258`) |
| `document_upload.go:103-170`, `:329-345`, `sync_document.go:113-170` | blob into kb bucket, Document, then `addFileFromKB` (File + F2D) | same (sync rewritten in lab) |
| `dao/file.go:540-687` | `InitDatasetDocs`: File + F2D for documents without one; no blob copy | same |

## Tests that pin these paths

Link-aware document delete: `document_test.go` `TestCleanupFileReferences_SharedFileSurvives`,
`TestDeleteDocumentFull_SharedFilePreserved`, `TestRemoveDocumentKeepFilePreservesFileRecord`. No test deletes a
dataset or rebuilds a connector whose File is linked from another dataset; no test resolves the storage of a linked
document (searched `func Test.*(Link|StorageAddress|ConvertFiles|LinkToDatasets)`).

## Unresolved (questions for the design)

- U1. Does storage `Move` (`file_folder.go:805`) succeed for a `knowledgebase` File (parent_id is a folder id, not a
  bucket)? If yes, a KB File can be moved into a local folder and then removed by folder recursion.
- U2. Can tag sources (`tag_source.go:847`) or `computeLiveFileHash` (`file_commit.go:1394`) receive a
  `knowledgebase` File?
- U3. `skill_indexer.go:815` bucket choice; the vision sidecar's own storage resolution; chunk image reads.
- U4. `GetByFileID` has no ORDER BY (`dao/file2document.go:66-70` (V)): which link `GetStorageAddress` picks is
  unspecified when a File has several.
- Register cross-reference: the lab link handler is `FileHandler.LinkToDatasets`, `handler/file.go:593` (not `:583`).

## Findings for the design

1. The owner of a `knowledgebase` File's blob is not recorded on the File (parent_id is a folder id). Every reader
   and deleter infers the bucket from the document at hand. One resolver that answers "which bucket holds this
   File's blob" fixes RC-146 at all three read copies and gives deletes the right bucket.
2. RC-147 sites in the lab: dataset delete and connector rebuild (File rows); user delete (File rows across users).
   Document delete is link-aware but leaks the blob when the last link is not the owner.
3. Deleting the owning dataset A while B still links the file: today B's docs already have no readable blob (RC-146);
   after an RC-146 fix they would read from A's bucket, so dataset delete must not remove a blob still linked, or must
   hand ownership over. This is the main design choice.
4. Every site above exists upstream with the same behaviour: an upstream bug and a PR candidate (class B), not fork
   logic.
