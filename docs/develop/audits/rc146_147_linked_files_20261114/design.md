# RC-146 / RC-147 linked files: fix design (2026-11-14)

Deliverable 3 of audit → review → design → implement. No code changed. Branch `spike/go-qdrant-rc1` at `52d038f3c`;
upstream `origin/main` f9a53a377. Inputs: `enumeration.md` and `review_r1.md` in this directory, register entries
RC-146 and RC-147. Line numbers were read at this HEAD. Author: Fable (design agent); key facts re-checked by the main
agent (`FileSourceLocal == ""` `entity/dataset.go:136`; the web hides actions for knowledgebase files
`action-cell.tsx:61,103`; the replace loop runs before the File is loaded `file2document.go:204-217`;
`deleteDocRecordWithCounters` precedes `cleanupFileReferences` `document_crud.go:320-324`).

## Decision in one paragraph

Linking a file that is not a file-manager (LOCAL) file becomes a **dataset copy written the way an upload writes**:
the blob is copied server-side into the target bucket at a key free there, the new Document names that key, and the
Document gets **its own File row** in the target dataset's folder through the existing `addFileFromKB`. This restores
the invariant every upstream delete path was written against:

> **I1.** A non-LOCAL File has exactly one File2Document, to a Document in the dataset whose folder is the File's
> parent; `file.location == document.location`; the blob is at `(document.kb_id, document.location)`.

Under I1 the three read resolvers and `SourceRef` are correct as written and are not changed. Because an upstream PR
ships no repair step, the delete paths also get two small predicates that make them safe on rows that already violate
I1. Existing lab rows are fixed by an explicit one-time repair; there is no read-time fallback.

## 1. Impact analysis (CodeGraph `callers` and `impact`)

| Symbol | Non-test callers / impact | Tests reached |
|---|---|---|
| `File2DocumentService.convertFiles` (`service/document/file2document.go:181`) | `LinkToDatasets` `:168` → `FileHandler.LinkToDatasets` `handler/file.go:593` → route `router.go:471`. Impact: 4 symbols | `TestLinkAndSyncInsertsWriteTheForkSnapshot` (`fork_snapshot_test.go:213`); its fixture is a LOCAL file (`source_type` empty, `:219`), so it stays on the unchanged path |
| `DatasetService.deleteDataset` (`service/dataset/crud.go:506`) | `DeleteDatasets` `:493` → `handler/dataset.go:787`. Impact: 22 symbols | `crud_delete_test.go`, `crud_vision_delete_test.go`, `crud_delete_lockorder_test.go`, `crud_visual_graph_delete_test.go`, `update_test.go`, `rename_folder_test.go`, `lock_order_mysql_integration_test.go` |
| `ConnectorDAO.RebuildConnector` (`dao/connector.go:294`) | `ConnectorService.RebuildConnector` `service/connector.go:1149` → handler `connector.go:406` → route `router.go:679`. Impact: 9 symbols | `connector_lockorder_test.go` (2), `connector_syncer_test.go` (3) |
| `DocumentService.cleanupFileReferences` (`document_crud.go:578`) | `deleteDocumentFull` `:324` → `DeleteDocument` `:216`, `DeleteDocuments` `:266` (also syncer prune, `sync_prune_service.go:48-66`). Impact: 16 symbols | `TestCleanupFileReferences_*` (3), `TestDeleteDocumentFull_*` and the task-cleanup tests in `document_test.go` |
| `userDeletionData.deleteExternalData` (`admin/user_delete.go:280`) | `deleteUserData` `:71` → `DeleteUser` `admin/service.go:314`. Impact: 3 symbols | `user_delete_test.go` (11), `user_delete_refusal_test.go`, 2 MySQL integration tests |
| `labdata.Importer.plan` (`importer.go:545`), exporter `exportTables` (`export.go:686`) | `Import` `:364`, manual runner only | `importer_test.go`, `export_test.go` |

New symbols: one unexported `DocumentService` method for the copy (same package as `convertFiles`, which already
holds `s.documentSvc`), one `DocumentDAO` query ("is this key named by another document of this dataset"), the repair
function and its command entry.

Called, not changed: `storage.Copy` (`types.go:103`; MinIO `minio.go:448`, S3 `s3base.go:324`, GCS `gcs.go:266`,
memory `memory.go:244`), `InsertDocument` (5 non-test callers), `addFileFromKB` (5), `ensureKBFolder`,
`UniqueDocumentName` (1), `storageObjectPath`, `removeObjectBestEffort`, `rollbackAddFileFromKBError`.

Explicitly unchanged: `GetDocumentStorageAddress` (callers: `StartParseDocuments`, `GetDocumentPreview`,
`DownloadDocument`, `forkrun` `SourceBytes`), `ResolveDocumentStorage` (`readParserBinary`,
`newPDFEngineFromUpstream`, `acquireSource`), `FileService.GetStorageAddress` (`handler` `Download`),
`labdata.SourceRef` (`exportObjects`), `RemoveDocumentKeepFile`, `loadUserDeletionData`.

## 2. Q1: ownership model

| Criterion | (a') copy on link, own File row (chosen) | (a) copy on link, shared File row | (b) shared blob, owner reference | (c) refuse the link |
|---|---|---|---|---|
| Read path | unchanged | unchanged | all 3 resolvers + `SourceRef` change | unchanged |
| Deletes | correct as written on new rows | 4 sites must change; `cleanupFileReferences` must remove the document's own key on every delete, and the row is already gone when it runs (`document_crud.go:320-324`) | every site needs link counting; owner-dataset delete needs a hand-over, which is a copy anyway, or a bucket that outlives its dataset | unchanged |
| Schema | none | none | new owner column on `file`, Go and Peewee sides (`File.parent_id` is a folder id, `document_upload.go:251`) | none |
| Breaks on | nothing found | shared row's `parent_id` dangles when the owner dataset goes (folder row deleted, `crud.go:619-621`) | `updateSyncDocumentFile` rewriting the shared location (`sync_document.go:468`), file commit, replace mode removing the owner document (`file2document.go:204-215`) | the operator's use (12 books linked TCM → TCM Test) |
| Link vs delete race | no shared state after the copy | row shared | count and blob shared: needs locking | none |
| Storage | one copy per link | same | none | none |
| Upstream diff | 1 branch + 1 helper | 5 sites | largest | 1 check |

Evidence that I1 is upstream's own assumption: the web UI hides link and selection for knowledgebase files
(`web/src/pages/files/action-cell.tsx:61,103`, `hooks.ts:23`), `DeleteFiles` skips them (`file_delete.go:47-48`), and
dataset delete and rebuild hard-delete the File row with no link check. Only the API lacks the guard. (c) is the
smallest diff but removes a capability the operator used on purpose, so it is rejected; (a') gives that capability
with the shape an upload already has.

Storage cost: the production workaround measured about 300 MB for 12 books (register RC-146). The copy is server-side
(`CopyObject`); no bytes pass through Go.

**Behaviour changes to accept (operator decision):**
1. Re-linking the same dataset file into the same target is no longer skipped; it makes another copy with a unique
   name, as a second upload would. Today that link produces an unreadable document, so no working behaviour is lost.
2. The file manager's `kbs_info` (`file_folder.go:182`) lists only the owning dataset for a dataset file; the copy
   appears under the target dataset's folder.
3. Replace mode no longer removes the owning document of a dataset file (r1 F9). It still moves links of LOCAL files.

### The link step (unit U1)

- Branch predicate: `file.SourceType != ""`, the exact complement of the resolver rule (`entity.FileSourceLocal` is the
  empty string; the other constants are `knowledgebase` and `s3`, `entity/dataset.go:136-139`).
- The branch must come **before** the replace loop: today the File is loaded after it (`file2document.go:217`), and the
  loop would already have removed the owner document.
- Source: the File's single File2Document → Document → `(kb_id, location)`. Zero or more than one mapping is a named
  failure (below); a target equal to the owner's dataset is skipped.
- Order: probe a key free in the target bucket (same probe as upload, `document_upload.go:88-93`) → `Copy` →
  `InsertDocument` (carrying the source document's content hash) → `addFileFromKB` in the target's folder
  (`ensureKBFolder`). Compensation is the upload's: insert fails → remove the copied object (`:105-108`); File linkage
  fails → `rollbackAddFileFromKBError` and remove the object (`:113-118`).
- A source document with an empty location (virtual document, `UploadEmptyDocument`) is copied as rows only.
- Failure states, each logged with file, source and target, none leaving a Document row: `source-not-single-owner`,
  `source-object-missing` / `copy-failed` (`Copy` returns only a bool; the detail is in the storage log),
  `insert-failed`, `file-row-failed`.

## 3. Q2: File and File2Document rows on each delete

On rows that satisfy I1 (everything U1 writes):

| Path | Rows | Blob |
|---|---|---|
| Dataset delete (owner or target) | its own documents, their mappings and their own File rows; no row of another dataset is referenced | its own bucket |
| Connector rebuild | same, for the rebuilt documents | none removed (unchanged) |
| Document delete | the mapping; the File row (always the last link) | `(kb, file.location)`, equal to the document's own key |
| User delete | documents the user created, mappings, the user's File rows | each document's own key |

On rows that violate I1 (legacy shared rows; an upstream database has no repair), two predicates, the same rule on all
four paths:

- **Row predicate (U2).** Dataset delete (`crud.go:606-608`) and rebuild (`connector.go:333-337`) delete a
  `knowledgebase` File row only when no File2Document for it remains after their own mappings are deleted. This is what
  `cleanupFileReferences` already does (`:608-615`). User delete needs no row change: it deletes mappings by `file_id`
  before the File rows (`user_delete.go:932-936`), so no dangling mapping is left, and for non-LOCAL files the resolvers
  use only the row's existence.
- **Object predicate (U3).** A delete removes `(kb, key)` only when no remaining Document of that dataset names `key`.
  Sites: `cleanupFileReferences` `:634` and the document loop of user delete `:306-314` (excluding the documents being
  deleted). Dataset delete removes the whole bucket and needs none. This one rule also covers a LOCAL-linked document,
  whose `location` is the file's and not an object it owns.

## 4. Q3: existing linked documents

Explicit one-time repair (unit U4), dry-run by default, no read-time fallback. Detection classifies **every pair**
(non-LOCAL File, linked Document), not only Files with several links, because single-link remnants exist (owner
document deleted earlier).

- Sound pair: the File's parent folder is the document's dataset folder (folder row: type folder, `knowledgebase`, name
  = dataset name, tenant = dataset tenant), locations equal, one mapping.
- Owner of a shared File: the document whose dataset matches the parent folder; cross-check `document.create_time <=
  file.create_time` (upload, sync and `InitDatasetDocs` create the Document first; a link creates it after).
  Disagreement is the state `owner-undecided`: reported, not guessed. Object existence is not used to find the owner,
  because of the F1 collision.
- Per foreign pair (document D in B, source S = owner dataset's bucket + `file.location`):

| State | Condition | Apply |
|---|---|---|
| `adopted` | object at `(B, D.location)`, no other document of B names it, bytes equal S | own File row for D, mapping repointed |
| `adopted-unverified` | same, S missing | same, reported |
| `copied` | no object in B, S present | copy S to D's key, own File row; D needs a parse |
| `colliding` | another document of B names D's key, or bytes differ from S | copy S to a fresh key, update `D.location`, own File row, `reparse-required` |
| `source-lost` | no object in B and S missing | nothing changed; reported for delete or re-upload |

- Also reported and cleaned: mappings whose File row is missing (mapping deleted, then own File row), non-LOCAL File
  rows with no mapping.
- `reparse-required` documents hold chunks built from another document's bytes. The repair lists them; the operator
  re-parses through the normal run path. Open check for the implementer: confirm that path clears old chunks
  (`StartParseDocuments` `document_parse.go:121`, `resetDocumentTasks` `:528`, which refuses a RUNNING task).
- Command surface: a mode of `cmd/ragflow_server.go` beside `--migrate`; not verified which flag pattern the lab
  prefers.

Lab-only (unit U5): the exporter already refuses two selected documents sharing a File, with a misleading count message
(`export.go:707-712`); give it a message naming the shared File. What reaches the importer is a one-link File parented
in an unselected dataset's folder (production TCM Test documents on TCM's File, blob at the workaround key). The
importer's plan re-parents such a File to the document's dataset folder so the imported rows satisfy I1. Open check:
whether that folder row is in the export or must be planned.

## 5. Q4: LOCAL sources

Unaffected in linking and reading: the LOCAL branch of `convertFiles` is unchanged (shared File row, no copy, the file
manager owns the blob at `(parent_id, location)`), and the resolvers are unchanged. One LOCAL hazard is fixed by U3:
user delete removed `(doc.kb_id, doc.location)` for LOCAL-linked documents too, which in a surviving dataset can be
another upload's blob.

## 6. Q5: pin table

Unit tier (SQLite + memory storage) unless marked. "Legacy" rows are inserted directly in the fixture.

| # | Input shape × path | Asserts | Mutation that must fail it |
|---|---|---|---|
| P1 | link dataset file into B, B holds its own object at the same key | new `location` differs; B's object bytes unchanged; all three resolvers return A's bytes for the new document | use `file.Location` as the target key |
| P2 | link, no collision | object in B; own File row under B's folder; source File still has one mapping | drop the `Copy`; map the new document to the source File |
| P3 | link, source object missing | no Document, no File row, `doc_num` unchanged | ignore `Copy`'s false |
| P4 | link, insert fails after copy | copied object removed | drop the compensation |
| P5 | delete owner dataset A, copy in B remains | B's document reads; B's File row and mapping present | revert U1 to the shared shape |
| P6 | delete target dataset B | A's document reads; A's File row and object present | same |
| P7 | legacy shared row, delete B (dataset delete) | A's File row survives | remove the row predicate in `crud.go` |
| P8 | legacy shared row, connector rebuild of B | A's File row survives | remove the row predicate in `connector.go` |
| P9 | last-link document delete, new shape | copy's object and File row gone; A intact | (covered by P5 mutation) |
| P10 | last-link document delete, legacy: B's own document names the same key | `(B, key)` still present | remove the object predicate in `cleanupFileReferences` |
| P11 | user delete across tenants: the user's linked document in another tenant's surviving dataset, a remaining document names its key | that object still present; the user's own copy removed | remove the object predicate in `deleteExternalData` |
| P12 | replace mode on a dataset file | owner document in A remains | move the branch after the replace loop |
| P13 | link of a LOCAL file | no object copied, shared File row, two mappings | widen the predicate to all files |
| P14 | link after the source document was deleted (sequential form of link+delete) | no Document created, state `source-not-single-owner` | accept zero mappings |
| P15 | repair, one fixture per state of §4 | state and resulting rows; dry-run changes nothing | per state: swap the classification branch |
| P16 | importer: one-link File parented outside the selection | imported pair satisfies I1 | drop the re-parent |

True concurrency (link racing delete) is out of scope: see §8.

## 7. Q6: units

| Unit | One job | Input | Output | Failure state | Depends on |
|---|---|---|---|---|---|
| U1 | copy a non-LOCAL file into a target dataset | File, target dataset | object, Document, own File row, mapping | the four link states of §2 | none |
| U2 | row predicate at dataset delete and rebuild | document ids being deleted | File rows deleted only when unmapped | transaction error (existing) | none |
| U3 | object predicate (DAO query + 2 call sites) | dataset, key, excluded documents | object removed or kept | query error → object kept, logged | none |
| U4 | repair existing rows | scope (all or datasets), apply flag | report per pair; rows and objects in apply mode | `owner-undecided`, `source-lost`, `reparse-required` | U1 (reads its copy step) |
| U5 | labdata: clear export refusal, importer re-parent (lab-only) | export rows | I1-shaped import | refusal naming the File | none |

Upstream PRs: U1 alone (RC-146), U2 + U3 together (RC-147). U4 and U5 stay in the lab.

## 8. Out of scope, with reach evidence

- **Link racing target-dataset delete.** `InsertDocument` refuses a missing dataset (`document_crud.go:417-419`) and U1
  then removes the copy, but MinIO `Copy` and `Put` both create a missing bucket (`minio.go:452-463`, `:142-153`), so an
  empty bucket can be left. Upload has the same exposure; parity, not fixed here. Same for the check-then-write key probe.
- **OSS single-bucket mode** (`oss.go:98-110`; lab runs MinIO, `docker/.env:413` commented). The copy probes the shared
  key space, so U1 should hold there, but it is not tested.
- **A deleted user's LOCAL files linked into other tenants' datasets**: blobs and mappings go, the other tenant's
  documents remain without a source (`user_delete.go:349-361`, `:935`). Removing those documents would put another
  tenant's RUNNING parse in the way of the delete (`lockDeletedTasks` `:693`); it needs its own design and register entry.
- **File rows of a member's documents in another tenant's dataset** are owned by the dataset tenant
  (`document_upload.go:249-254`) and are not collected by the user-delete loader (`user_delete.go:262-265`): orphan
  rows, unrelated to linking.
- Moving dataset files in the file manager (r1 F2), file-commit location drift, `GetByFileID` ordering (moot for
  dataset files under I1), the fire-and-forget link response (failures are logged only), copying thumbnails, and the
  Python production fork (`ragflow_p1`), which needs the same change in `_convert_files`.
- Open, not read: who writes `s3`-source File rows. U1 treats them like dataset files by the resolver rule.

### Critical files for implementation

`internal/service/document/file2document.go`, `internal/service/document/document_upload.go`,
`internal/service/document/document_crud.go`, `internal/service/dataset/crud.go`, `internal/dao/connector.go`,
`internal/admin/user_delete.go` (object predicate only).
