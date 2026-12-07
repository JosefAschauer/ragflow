# res_G2b — conflict-resolution proposals, group G2b (document/file services, sync_document, connector)

Read-only analysis. Sides: lab = HEAD 5df5bd9ce, tag = v1.1.0 43ee1ef65, base = db1cd5929. Conflict text read from
/home/jo/rf/ragflow_go-wp17 (trial merge, untouched). Columns per common brief.

## internal/dao/connector.go (1 hunk)

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| dao/connector.go | 1 (imports) | adds `ragflow/internal/forkmode` (20f3a335b fork-mode signal; used by `RebuildConnector` fork-config delete, merged line ~385) | adds `ragflow/internal/permission` + `slices` (60d466f44/6a449a876: `ListLogsByQueryScope`, `ListLinkedSyncTasksByConnectorIDs`) | combine: keep all three imports (each is used in the merged body: forkmode l.385, slices l.567, permission l.595) | none | none | read |

Clean-merged notes: the lab's `RebuildConnector` rewrite (2e24d94f8 RC-147 U2 `UnmappedFileIDs`, 6fa7c8b24 task rows last, L18 lock
order documents → kb → fork configs → tasks, counters from locked rows) auto-merges untouched by the tag. The tag's
`ListByTenantID` → `ListByTenantIDAndUserID` rename (60d466f44, connector list narrows to own connectors) is a decision-8
item; check lab callers of `ListByTenantID` compile (handler/service connector is outside this group).
**RC-68 (premise correction: there is NO lab fix to keep)**. Evidence: register RC-68 lab line 2026-12-01 (class B,
P-SYNC, "the fix rides with P-SYNC", not done); REPORT l.335-339 lists RC-68 under "defect unchanged at the tag; the lab
still owns the fix" with the open item "the path's conflict files (`sync_document.go`, `dao/connector.go`,
`server/syncer/server.go`) were not re-read for RC-68"; `hunks.tsv` lab_commits for connector.go (7) and
sync_document.go (8) are the commits listed in this file's sections, none names RC-68; `git log db1cd5929..HEAD --
internal/dao/sync_task.go` is empty and `git diff --stat db1cd5929 v1.1.0 -- internal/dao/sync_task.go` is empty (the
twin `CompleteSyncTask` is untouched on both sides); the tag's `service/sync_task_service.go CompleteSync` still passes
`pollRangeEnd` regardless of `stats.ErrorCount`, and the tag's `syncer/sync_runner.go` diff changes only resume
restarts and the error-count message, not the poll window. Re-read for RC-68 of this group's two files: the
`dao/connector.go` conflict is imports only, and the tag's connector changes (owner-scoped list, log scoping) do not
touch sync completion; in `sync_document.go` the tag adds new per-file error sources (name re-align write, version
record) that, like every Upsert error, still let the window advance — same defect, no new one. The lab's L32 (hash
committed last) does not fix RC-68: a poll connector does not re-fetch a source whose window moved past it.
`server/syncer/server.go` is not in this group (not read). Carry RC-68 open.

## internal/syncer/connector/rest_api.go (2 hunks)

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| rest_api.go | 1 (imports) | `ragflow/internal/pyvalue` (11d00069e, Python-text ports) | `ragflow/internal/common` (91c702e86 helper convergence: only for `common.ToFloat`) | keep-lab: keep `pyvalue`; drop `common` (its only use is the tag's `restAPIToFloat`, which hunk 2 drops; merged file has no other `common.` use) | none | build (unused import) | read |
| rest_api.go | 2 (float helper) | replaces `restAPIToFloat` with `restAPIPyFloat` (3efed5570 fix round 7: Python `float()` semantics: bool → 1/0, json float literal overflow → inf, str via `pyvalue.ParseFloat`); caller at merged l.1436 already calls `restAPIPyFloat` | 91c702e86: body of `restAPIToFloat` becomes `common.ToFloat(value)` (pure refactor, no behaviour claim) | keep-lab: keep `restAPIPyFloat`, delete `restAPIToFloat` entirely (no caller left in the merged text) | none | lab Python-parity pins on REST float parsing (rest_api tests from 3efed5570) | read |

Clean-merged notes: cb516328c (OAuth2 client credentials), edcb39604 (redirect resolution), d2126ee3e (UTF-8 filename
truncation) auto-merge; the lab's pyvalue-based mapping is around them. Run the rest_api unit tests after resolution.

## internal/dao/file.go (1 hunk, in `FileDAO.newAFileFromDataset`)

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| dao/file.go | 1 (`newAFileFromDataset` existing-row branch) | 46ac14731 RC-153 U9 (L49): duplicates of the same name under the parent are merged by `MergeDuplicateFolders` (root lock first, re-read placement), then (in HEAD, line after the hunk) `return existingFiles[0], nil` | a4b05638c / 2caf41445 (ownership to user): new `ownerUserID` param; returns the first row owned by `ownerUserID`, or a legacy row `user_id = tenantID AND created_by = ownerUserID` re-owned to `ownerUserID`; no match → falls through to create a new per-owner folder; dedupe removed | combine: keep the tag's owner match as the selection rule (it decides which row is "ours" and when a new folder is created); keep the lab's L49 dedupe, but only over the rows that satisfy the tag's owner match (same-owner race duplicates), with the selected row (oldest match) as `keepID`; never merge rows that belong to another owner. Return the selected row; create only when none matches. Keep `zap`/`LogDedupResult` usage. | D8 (tag ownership model) | L49 pins `TestDatasetFolderWritersMergeDuplicates`, `TestMergeDuplicateFolders_*`; tag tests for owner re-assignment | read (code) / inferred (intent of owner-filtered dedupe) |

**Trap in this hunk**: the HEAD line `return existingFiles[0], nil` sits OUTSIDE the conflict markers and was removed
by the tag cleanly (base == HEAD there). Picking the HEAD side verbatim leaves no return: every call would fall
through and insert a new duplicate folder. Whatever is chosen, the branch must end with a return of the kept row.

Clean-merged but wrong (this file):
- `FileDAO.addFileFromKB` (merged ~l.648): the tag (4f5ab8729 "preserve uploaded file locations when linking
  datasets") adds, in the `f2dCount > 0` branch, an `UPDATE file SET user_id = owner, parent_id = datasetFolderID`
  for mapped knowledgebase-source File rows. That re-parents a `file` row under a folder with NO transaction and NO
  `LockParentFolder(datasetFolderID)` — violates L48 ("a new upstream path that inserts or re-parents a file row
  under a folder takes dao.LockParentFolder in its transaction"). The lab's lock + one-transaction insert branch
  survived the merge. Re-seat: run the re-parent update inside a transaction that first takes
  `LockParentFolder(ctx, tx, datasetFolderID)` (ErrParentFolderGone → return error, as the insert branch does).
- `InitDatasetDocs` (merged ~l.530): auto-merge combined the lab's `MergeDuplicateFolders` dedupe of `.knowledgebase`
  with the tag's new flow (no early return; `.knowledgebase` row's `user_id` set to `""` each call; per-dataset
  owner = `ds.UserID` else `ds.CreatedBy`). Coherent; but note the tag calls
  `newAFileFromDataset(..., ownerUserID "", DatasetFolderName, ...)` only when no `.knowledgebase` exists, so the
  owner-match rule above never sees the `""` owner for an existing row. OK as merged.
- `reparentAndDeleteFolder` exists only in the conflict's base section; lab removed it (L49). Do not re-add it.
- The dao `addFileFromKB` signature gains `ownerUserID`; the lab test `TestAddFileFromKBRequiresTheDatasetFolder`
  (internal/dao) must follow the new signature.

## internal/service/document/document_upload.go (5 hunks) — must-keep 2 lives here

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| document_upload.go | 1 (`UploadLocalDocuments` result append, ~l.135) | `docToRawMap(doc, forkConfig)` (3f890a105 Gate F F-d: response carries the fork document config) | keeps `docToRawMap(doc)`, appends `documentVersionChange(Add)` to `changes`, and after the loop records one content version + `FlushStates` (4572889e8 dataset versioning; CE stub `datasetversion` = no-ops) | combine: lab `docToRawMap(doc, forkConfig)` + tag's `changes = append(...)` and the whole post-loop version block verbatim | none (CE no-op mechanism; keep to follow upstream) | no pin found for the fork config in the upload response (searched `internal/service/document/*upload*_test.go`; only `handler/document_test.go` mentions fork configs) — unpinned | read |
| document_upload.go | 2 (`UploadEmptyDocument` name check, ~l.275) | 73473a870: fork parity — duplicate name refused (`GetByNameAndKBID` → `CodeDataError "duplicated document name in the same dataset"`), lookup failure fails closed (aa788abe1 RC-507) | `ctx = datasetversion.WithStateSink(ctx)` then base's `UniqueFileName` auto-rename | combine: tag's `ctx = datasetversion.WithStateSink(ctx)` line first, then the lab's refusal block (drop `UniqueFileName`); the code after the hunk (`if len(existing) > 0`) is the lab's and needs `existing` | none | `service/document/document_test.go:1586` (HEAD; asserts the refusal text) | read |
| document_upload.go | 3 (`UploadEmptyDocument` return, ~l.317) | `docToRawMap(doc, forkConfig)` | `RecordContentVersionChangesOwnTx(... Upload, [Add doc])` then `docToRawMap(doc)` | combine: tag's version record + lab's `docToRawMap(doc, forkConfig)` | none | as hunk 1 | read |
| document_upload.go | 4 (`UploadWebDocument` insert, ~l.541) | `forkConfig, err := s.InsertDocument(ctx, doc, nil)` (lab signature: override arg, returns fork config) + `removeObjectBestEffort` | `if err = s.InsertDocument(ctx, doc)` + `storage.RemoveBlob` (the tag moved `removeObjectBestEffort` verbatim to `storage.RemoveBlob`, 4572889e8) | combine: lab's `InsertDocument(ctx, doc, nil)` call shape with `forkConfig`; use `storage.RemoveBlob` (identical body; `removeObjectBestEffort` no longer exists in the merged tree) | none | Gate F | read |
| document_upload.go | 5 (`UploadWebDocument` return, ~l.565) | `docToRawMap(doc, forkConfig)` | version record + `FlushStates` + `docToRawMap(doc)` | combine: tag's version block + lab's `docToRawMap(doc, forkConfig)` | none | Gate F | read |

**Must-keep 2 (RC-325 / L48) — `DocumentService.addFileFromKB` is NOT in a conflict hunk; it auto-merged into a
broken hybrid** (merged l.420-470):
- The lab's insert branch survived: `kbFileRows` + one transaction with `dao.LockParentFolder(kbFolderID)` then File
  + mapping (06b91d39e U8, 05796ce38). Good — keep it.
- The tag's new parameter `ownerUserID` and its mapped-branch re-parent update (4f5ab8729: `UPDATE file SET
  user_id=owner, parent_id=kbFolderID` for knowledgebase-source files) merged in OUTSIDE any transaction and WITHOUT
  the folder lock — L48 violation (re-parents a file row under a folder). Re-seat: run that update in a transaction
  that takes `dao.LockParentFolder(ctx, tx, kbFolderID)` first.
- The tag's `else if err != nil { return err }` for the mapping lookup merged in; keep it (HEAD silently proceeded on a
  lookup error and could insert a second mapping; failing closed matches RC-507's direction).
- `kbFileRows` (lab helper) body auto-merged the tag's `UserID: ownerUserID, CreatedBy: doc.CreatedBy`, but its
  signature has no `ownerUserID` → compile error. Resolve: add `ownerUserID` to `kbFileRows`; pass it from
  `addFileFromKB` and from the lab's `copyDocumentToDataset` (merged l.236, L53/RC-146; pass the target `kbFolder.UserID`,
  as the tag does at every upload site). Do not take the tag's non-transactional Create + compensating Delete.
- The one lab call site that still passes 4 args: `sync_document.go:340` (merged, in the lab `publish` closure); it
  must pass `kbFolder.UserID` (see sync_document section). (`sync_document.go:197` is conflict-base text inside hunk 3
  and goes with it.)
- Pins: `service/document/add_file_from_kb_lock_test.go:16 TestAddFileFromKBRequiresTheDatasetFolder` (insert branch,
  parent gone → nothing written) and `dao/file_object_test.go:356` (dao twin). Neither covers the tag's new re-parent
  branch: the re-seated lock there is unpinned — add a pin (parent gone → no re-parent).
- `removeObjectBestEffort` is gone in the merged tree (tag moved it to `storage.RemoveBlob`, identical body); the lab's
  remaining calls (e.g. `copyDocumentToDataset` removeCopy, merged ~l.209) must switch to `storage.RemoveBlob`.

Clean-merged notes: `ensureKBFolder`/`newAFileFromKB` took the tag's owner-aware folder resolution (a4b05638c).
`ensureKBFolder` is identical on HEAD and tag (one tx: knowledgebase row `FOR UPDATE`, root, `.knowledgebase`, dataset
folder). HEAD's `newAFileFromKB` only read (`fileDAO.Query`) and inserted; it never updated an existing folder row and took
no folder lock. The tag's `newAFileFromKB` now UPDATEs an existing folder row (`user_id`/`source_type` re-own) inside
that tx → a new lock order knowledgebase row → folder row. See LOCKS item 2 (order conflict with the lab link copy).

## internal/service/document/sync_document.go (3 hunks)

Lab rewrite (f966790c0, 0f9a7ab20, 34d8d0158, 3f890a105; rebase invariant L32 "plan-before-purge": stage at a fresh key,
publish under `lockDocumentParse`, hash committed last by `commitSyncDocument` fenced on the staged key, update path via
`StartParseDocuments{BeforePurge, Publish, AfterEnqueue}`, `retireSyncObjects`). The base `publishSyncDocument` and the
base-shaped `updateSyncDocument` are gone in the lab. Tag changes (diff db1cd5929..v1.1.0, 7 items): A unchanged-content
rename re-align (8d301ed26); B `WithStateSink` at insert start (4572889e8); C drops `doc.UserID = ownerID` (lab already
lacks it); D `addFileFromKB(..., kbFolder.UserID)` (a4b05638c); E content-version record + `FlushStates` after an insert
(4572889e8); F `previousSource` + `cleanupPreviewArtifacts` after an update's publish (5ee1ed2eb; CE stub no-op);
G `syncDocumentFilename` → `utility.TruncateFilename` (d2126ee3e, auto-merged).

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| sync_document.go | 1 (`Upsert` unchanged-content skip, ~l.98) | `ensureSyncDocumentPostWrite(ctx, input, existing.ID)` (lab signature takes the id, re-reads under its own rules — L32 skip path; see `TestSyncUpsertSkipWritesTheFileRowFromTheCurrentRow`) | item A: re-align `name` with an unlocked `UpdateByID` when it differs, then base call with `existing` | combine: tag's name re-align block, then the lab call `ensureSyncDocumentPostWrite(ctx, input, existing.ID)`. Note: the name write is outside the parse lock; the lab publish also writes `name` under the lock. A rename racing a publish is last-writer-wins on `name` only (no location/hash), acceptable; flag for the reviewer | none | L32 skip pins; `TestSyncUpsertSkipWritesTheFileRowFromTheCurrentRow` (file row name follows the current row) | read |
| sync_document.go | 2 (`syncStagedObject` + `insertSyncDocument` header, ~l.139) | lab type `syncStagedObject` and the new `insertSyncDocument(…, tenantID, staged)` signature and L32 doc comment | base signature (`location` arg) + item B `ctx = datasetversion.WithStateSink(ctx)` | combine: keep lab type, comment and signature; add the tag's `ctx = datasetversion.WithStateSink(ctx)` (with its comment) as the first statement of the lab `insertSyncDocument` | none | none | read |
| sync_document.go | 3 (insert body / update / publish, ~l.183-327) | lab: `commit` closure → `commitSyncDocument(…Added)`; insert continues after the hunk with `publish` (InsertDocument + location write + `addFileFromKB` + `writeSyncMetadata` under `lockDocumentParse`), then `StartParseDocuments{AfterEnqueue: commit}` | base insert (InsertDocument, `publishSyncDocument`, `addFileFromKB(5 args)`, `afterSyncDocumentUpsert`) + item E + base-shaped `updateSyncDocument` with item F + base `publishSyncDocument` | keep-lab for the hunk; drop the tag's base-shaped insert tail, `updateSyncDocument` and `publishSyncDocument`. Re-seat outside the hunk: (D) merged l.340 in the lab `publish` closure → `s.addFileFromKB(ctx, doc, kbFolder.ID, kb.TenantID, kbFolder.UserID)`; (E) at the end of the lab `insertSyncDocument`, after `StartParseDocuments`/`commit` succeeded and before `return result`, record `RecordContentVersionChangesOwnTx(ctx, kb.ID, Upload, [Add doc])` + `FlushStates` (only when the insert committed, i.e. `result.Action == Added`); (F) in the lab `updateSyncDocument`, call `cleanupPreviewArtifacts(ctx, &current)` once the publish write succeeded (`published` true), using the pre-publish row `current` read inside `publish` (lift it to the outer scope), next to `retireSyncObjects`; keep the call outside the parse lock | must-keep 2 (addFileFromKB folder lock reached through `publish`) | L32 pins (`TestSyncInsertEndStates`, `TestSyncUpsertEndStates`, `TestSyncCommitIsFencedOnTheAttemptsKey`, interleaved-attempt tests); L48 via addFileFromKB | read (code), inferred (placement of E/F) |

**RC-68**: no lab fix here (evidence in the dao/connector.go section). The tag hunks add per-file error sources but
do not change the poll-window rule; carry RC-68 open.

Clean-merged notes: `updateSyncDocumentFile` (merged l.626) took the tag's 5-arg `addFileFromKB` call — correct.
`syncDocumentFilename` took `utility.TruncateFilename` — correct (lab did not change it).

## internal/service/document/sync_document_test.go (1 hunk)

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| sync_document_test.go | 1 (~l.248-543) | lab `syncFixture` helpers (`upsert`, `row`, `hashIsNull`, … `assertOnlyObject`) and the L32 test set; the lab deleted base `TestSyncDocumentDownstreamFailurePreservesPublishedBlobAndRetries` (it tests the removed `publishSyncDocument` flow) | new `TestSyncDocumentUpsertUTF8Filename` (d2126ee3e) + base test head | keep-lab; drop the base test (its tail after the marker is lab text of `TestSyncUpsertBusyParseStartChangesNothing` — verify the hunk boundary when resolving); port `TestSyncDocumentUpsertUTF8Filename` onto the lab fixture (`newSyncFixture`, `f.input(...)` with `SemanticIdentifier`/`Extension` set, `f.upsert`, `f.row`), since `setupSyncDocumentTest`/`assertSyncDocumentState` do not exist in the lab | none | L32 pins | read |

## internal/service/file/file_folder.go (5 hunks) — L48 CreateFolder lock

Tag (a4b05638c "align agent and file permissions") drops the per-file/folder owner grant: file and folder access at
the tag is derived from `file.user_id` (`permission/database_source.go` File/Folder cases, `checkFileAccessForOwner`),
and `GrantResourceOwner` is no longer called for files/folders anywhere at the tag. That is the only reason the tag
removes the transaction; the tag adds nothing that needs the transaction gone.

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| file_folder.go | 1 (`createFolderRecursive`, ~l.419) | 06b91d39e U8 (L48): transaction; `dao.LockParentFolder(tx, parentFolder.ID)`; `CreateFolder(tx, …)`; `GrantResourceOwner(Folder)` | a4b05638c: no transaction, `CreateFolder(dao.DB, …)`, no grant | combine: keep the lab transaction with `LockParentFolder` first and `CreateFolder(ctx, tx, …)`; drop the `GrantResourceOwner` call (tag access model: owner = `user_id`) | must-keep 3 (L48); D8 (no grant) | `service/file/file_upload_lock_test.go:123 TestUpload_UP4_ParentGoneUnderTheLock`, subtest "upload into a new subfolder" (reaches `createFolderRecursive`, expects `ErrParentFolderGone`) | read |
| file_folder.go | 2 (`CreateFolder`, ~l.513) | L48: transaction; `LockParentFolder(tx, parentID)` ("a folder delete that got there first leaves no parent"); `CreateFolder(tx)`; grant File/Folder kind | a4b05638c: `CreateFolder(dao.DB, …)`, no grant | combine: lab transaction + `LockParentFolder` + `CreateFolder(ctx, tx, …)`; drop the grant and the now-unused `kind` computation | must-keep 3 (L48); D8 | `TestUpload_UP4_ParentGoneUnderTheLock` subtest "folder create" (`file_upload_lock_test.go:163`); L50 folder delete relies on the lock | read |
| file_folder.go | 3 (rename-only branch of `MoveFiles`, ~l.694) | `renameLinkedDocuments(ctx, dao.DB, file.ID, newName)` (ec9528233 U4: helper takes a db so the move can run it in its tx) | base call shape; tag only changes the error to wrap `%w` (085dc5e88), which already sits in the common text below | keep-lab (lab call shape; the `%w` wrap line after the hunk stays) | D6 (wrapped error text; `%w` is already in HEAD here) | none | read |
| file_folder.go | 4 (`renameLinkedDocuments` header, ~l.1029) | signature with `db *gorm.DB`; comment cites the Python reference | a07464ab0: comment without Python reference; base signature | combine: lab signature (`db *gorm.DB`, `GetByFileID(ctx, db, …)`); comment: tag's wording is fine (doc-only) | none | move-in-tx pins (L47) | read |
| file_folder.go | 5 (`moveEntryRecursive`, ~l.1060-1278) | ec9528233 U4 deleted `moveEntryRecursive` (one-transaction move via `moveIntoFolder`, `folderObjectKey`, `Storage.Move` removed; L47/L48) | 8109dbab5 adds `uniqueStorageLocation` and uses it in `moveEntryRecursive` (perf: token suffix instead of `_` walk) | keep-lab: delete both `moveEntryRecursive` and `uniqueStorageLocation` (no other reference in the merged tree; the lab's key choice is `folderObjectKey`, L48) | none | L47/L48 move pins | read |

Clean-merged but wrong (this file):
- Import block (merged l.3-23) has `"time"` twice and `"strconv"`; after hunk 5 is resolved keep one `"time"` (lab uses it
  at ~l.720) and drop `"strconv"` (only `uniqueStorageLocation` used it). Compile error otherwise.
- The tag removed `CheckFeature(ctx, "file", ActionWrite)` from `CreateFolder` (auto-merged). Part of the D8 access
  model; flag for decision 8 (CE feature gate on folder create goes).
- `listFiles` now calls `initDatasetDocs` for every listing (not only `tenantID == userID`), so
  `FileDAO.InitDatasetDocs` → `newAFileFromDataset` (L49 dedupe) and `FileDAO.addFileFromKB` (L48) run on member
  listings too. Correct only if the dao fixes in the dao/file.go section are applied (owner-filtered dedupe; re-parent
  update under the folder lock).
- Listing/path resolution take `accessUserID` (3b0e4d04e, `validateFileAccessOwner`, `checkFilePathAccessForOwner`):
  D8, auto-merged.

## internal/service/document/document_metadata.go (3 hunks) — L6 metadata lock and lease

Lab: cc7dc4b2d Gate A (L6 lock + lease, L7 split once in `SetDocumentMetadata`), aa788abe1 (RC-507 probes fail closed).
Tag: 4572889e8 adds `writeDocumentMetadataSnapshot`/`writeDocumentMetadataStore`/`clearDocumentMetadataStore` and
routes `replaceDocumentMetadata` and `patchDocumentMetadata` to them (bypassing `SetDocumentMetadata` /
`DeleteDocumentMetadata`, i.e. bypassing the lab lock + lease); efa2e4c31/3d9a070f8 metadata write semantics;
d913e2dab `PrepareDocumentWriteCheck` in the batch (auto-merged). The lab-locked `SetDocumentMetadata`,
`DeleteDocumentMetadata`, `DeleteDocumentAllMetadata` auto-merged with the tag's `recordDocumentMetadataState` calls
(CE stub no-ops) — those three keep L6 as merged.

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| document_metadata.go | 1 (`replaceDocumentMetadata`, ~l.682) | L6: one `WithDocumentMetadataLock` across delete+set; re-read doc + tenant; `documentMetadataExists` probe (fail closed, RC-507); `exists && !replacementLeaseValid` → `ErrMetadataLeaseLost`; then `DeleteDocumentAllMetadata` + `SetDocumentMetadata` | 4572889e8: `writeDocumentMetadataSnapshot(ctx, docID, meta)` (clear store, ensure store, write; no history — caller records under its version) | combine: the lab lock closure and the lease refusal stay; inside the closure, after the `exists`/lease check, replace the `DeleteDocumentAllMetadata` + `SetDocumentMetadata` pair with the tag's `writeDocumentMetadataSnapshot(ctx, docID, meta)` (keeps upstream's "no history row here" contract). Keep the `docEngine == nil` early return (snapshot also handles it). Doc/tenant lookup: use `documentMetadataScope` once (it is the tag's helper) instead of the lab's two reads | must-keep 3 (L6) | L6 pins: `metadata_lock_test.go` replace-path refusal tests (always-valid-lease mutant), `TestDocumentMetadataLockKeyMatchesFork`; caller `fork_document_update.go:550` (lab) and `document_dataset_update.go:491` | read (code), inferred (exact placement) |
| document_metadata.go | 2 (`BatchUpdateDocumentMetadatas` per-doc read, ~l.887) | L6: per-document `WithDocumentMetadataLock` closure, read inside the lock ("a parse task may be writing the same record"); read failure → warn + `return nil` | read outside any lock; failure → warn, `failed++`, `continue` | combine: keep the lab closure (read inside the lock); inside it, on read failure warn + `failed++` + `return nil` (tag's failure accounting) | must-keep 3 (L6) | `TestBatchUpdateReadsAndWritesInsideTheLock` | read |
| document_metadata.go | 3 (`BatchUpdateDocumentMetadatas` patch + post-loop, ~l.925-970) | inside the closure: `patchDocumentMetadata` (old `error` signature), warn + `return nil`, `updated++`, close closure | `docName, patchErr := patchDocumentMetadata(...)` (new `(string, error)`), `failed++`, `updated++`, `metaByDocument[docID]=meta`, append `DatasetVersionChange{…MetaChanges}`; after the loop `recordMetadataVersionChanges(...)` and `failed > 0` → `CodeServerError` | combine: inside the lab closure use the tag's call shape and bookkeeping (`docName`, `failed++` on error with `return nil`, `updated++`, `metaByDocument`, `metadataChanges` append), close the closure; after the `for` loop the tag's `recordMetadataVersionChanges` and `failed > 0` blocks verbatim (outside any lock). The closure's own error from `WithDocumentMetadataLock` (lock fails open, so only an inner error) stays ignored as in HEAD, since the inner path already counts it. Watch the brace that follows `>>>>>>>`: it closes the `for` loop at the tag, the closure in HEAD | must-keep 3 (L6) | `TestBatchUpdateReadsAndWritesInsideTheLock`; tag batch tests (handler `document_metadata_batch_test.go`, new at tag) | read |

**L6 must be re-established outside the hunks (clean-merged but wrong):**
- `patchDocumentMetadata` (merged l.729, auto-merged as the tag's version): writes through `docEngine.DeleteMetadataKeys`
  and `writeDocumentMetadataStore` directly. HEAD routed it through `DeleteDocumentMetadata` + `SetDocumentMetadata`,
  which require the held lock and the lease. As merged, a batch update whose lease expired mid-closure writes
  silently — exactly the L6 regression ("turns the lease refusal into a silent write"). Re-seat, keeping the tag's
  route and `(string, error)` return: (a) require the held lock (`heldMetadataLock(ctx, docID)`; take
  `WithDocumentMetadataLock` when not held, as `SetDocumentMetadata` does); (b) before the delete step require
  `replacementLeaseValid` (delete-keys always needs the lease, L6); (c) before the full write, the
  `SetDocumentMetadata` rule: probe `documentMetadataExists` (fail closed) and refuse with `ErrMetadataLeaseLost`
  when a record exists and the lease is not valid; first insert of absent metadata needs no lease.
- `writeDocumentMetadataStore` (merged l.635) calls `splitCombinedDocumentMetadataValues`, whose definition the lab
  removed (L7: one split, `common.SplitCombinedMetadataValues`, Python `str()` dedupe) → compile error. Resolve: call
  `common.SplitCombinedMetadataValues` there. The split then runs once per write on each of the two writers
  (`SetDocumentMetadata`, `writeDocumentMetadataStore`); neither calls the other, so L7's "once" holds. Any tag test
  calling `splitCombinedDocumentMetadataValues` (tag `document_metadata_test.go:120`, outside this group) is
  dropped/redirected to the lab function (REPORT: `ceefd3391` keep the lab version).
- `writeDocumentMetadataSnapshot` itself takes no lock; it is safe only because its sole caller after resolution is
  `replaceDocumentMetadata` inside the lock. Add nothing else that calls it unlocked.
- Out of group but same invariant: `internal/ingestion/service/doc_state.go` `mergeDocMetadata` (efa2e4c31 restructure,
  REPORT theme 5) must keep "one lock across read and write" — the merged file shows three `mergeDocMetadata`
  definitions (l.294/321/332), i.e. an unresolved conflict there; owned by another group.

## internal/service/document/document_crud.go (3 hunks)

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| document_crud.go | 1 (`deleteDocumentFull` head, ~l.371) | L24 (a814a577d Gate D5): `forkrun.GuardForkDocuments` (refuses a live fork run before anything is removed), `defer Release`, `Purge()` first | 4572889e8: `recordDocumentRemovalEE(ctx, doc, kb)` "before anything irreversible runs" (CE stub returns nil) | combine, order: (1) lab `GuardForkDocuments` + `defer forkGuard.Release()` (acquiring the lease removes nothing); (2) tag `recordDocumentRemovalEE`; (3) lab `forkGuard.Purge()`. Both promises hold: a live fork run refuses first, and the removal record precedes the first irreversible step (the purge) | must-keep 3 (L24) | L24 delete pins (fork run refuses delete; purge before rows) | read (code), inferred (order) |
| document_crud.go | 2 (insert tx tail, ~l.575-629) | git misaligned: HEAD side is the end of the lab's `ForkDocumentConfigs` (`}` / `return configs, true, nil`). The lab moved the insert body into `insertDocumentTx` (3f890a105 Gate F: fork config snapshot in the insert tx, returns the fork config) | base insert-tx tail (counter bump, `grantDocumentOwnerEE`) + `parkDocumentParserSettingStates(ctx, tx, [doc])` and `parkDocumentMetadataState(ctx, [doc])` (4572889e8; CE no-ops) | keep-lab for the hunk text (ForkDocumentConfigs ending); drop the base/tag insert-tx tail. Re-seat: in the lab's `insertDocumentTx` (merged ~l.540), after `grantDocumentOwnerEE` and before the `forkmode.Enabled()` return, add the tag's two `park…` calls with their comments | none (CE no-op mechanism) | Gate F insert pins (`fork_snapshot_test.go`) | read |
| document_crud.go | 3 (`deleteDocRecordWithCounters`, ~l.755) | L18 comment + unconditional counter decrement after an early `RowsAffected == 0 → return nil`; then (after the hunk) fork config delete under forkmode (L18 order: document row, kb row, fork config) | 4572889e8: new signature `(ctx, doc, kbID, dropMappings) ([]string, error)`; reads mappings first, conditional counter decrement (`RowsAffected > 0`, already in the common text above the hunk), then deletes the mappings in the same tx when `dropMappings` | combine: take the tag's signature and body (the conditional decrement above the hunk + the `dropMappings` mapping delete); drop the lab's duplicate decrement (HEAD side) — keeping it would decrement twice; keep the lab's L18 comment on the decrement and the lab's fork-config delete after the mapping delete (`forkmode.Enabled()` → `DeleteDocumentConfigs`). Lock order: the resolution itself is the tag order + the lab fork-config delete. Separately, LOCKS item 4 flags a candidate lab fix (not part of the resolution): with the mapping delete now inside this tx (HEAD deleted mappings afterwards, outside any tx, in `cleanupFileReferences`), its order document → kb → file2document is the reverse of `RebuildConnector`'s file2document → documents — inferred deadlock risk, not reproduced | must-keep 3 (L18) | `fork_snapshot_test.go:198` (lab test, old signature), `document_test.go` tag tests | read (resolution), inferred (order risk) |

Clean-merged but wrong (this file / package):
- `cleanupDocumentFiles` (merged l.840) auto-merged the lab's RC-147 U3 key check (ebc2f3ca1: keep an object another
  document of the dataset still names: `LocationNamedInKB(..., docID)`) into the tag's body, but `docID` is not in
  scope → compile error. Re-seat: give `cleanupDocumentFiles` the deleted document id (from `deleteDocumentFull`:
  `doc.ID`) and keep the check before `storage.RemoveBlob`. Lab test `cleanup_file_key_test.go:40` calls the removed
  `cleanupFileReferences(ctx, docID, kbID)`; move it to `deleteDocRecordWithCounters(…, true)` + `cleanupDocumentFiles`.
  Behaviour change accepted from the tag: file cleanup after a document delete is best-effort (HEAD returned
  "document deleted but file cleanup failed"); the mappings now go inside the delete tx.
- Signature change callers (old 3-arg, single return): `sync_document.go:368` (`rollbackSyncInsert`, lab) → `_, err :=
  …(ctx, doc, kbID, false)`. `false` is right: the lab calls `rollbackSyncInsert` only after the location write fails
  or after `addFileFromKB` fails, and `addFileFromKB` writes File + mapping in one transaction, so no mapping exists
  at either rollback (same reasoning as `rollbackAddFileFromKBError`, which the tag already calls with `false`);
  `fork_snapshot_test.go:198` → new signature.
- `DeleteDocument`/`deleteDocuments` gained `ReserveVersion` + `recordDeleteVersion` (CE no-ops) around
  `deleteDocumentFull`; `RemoveDocumentKeepFile` reserves a version before the lab's fork guard (merged l.~455): CE
  no-op, order irrelevant in CE.
- Must-keep 1 (document-graph delete check, `0976cf30e`): not in this group's files. Checked over all 28 paths, merged
  tree and HEAD (`checkDocumentGraphWrite|structure/graph|datasetOwner(`): no hit. `0976cf30e` did touch two group
  files before the tag deleted them: `handler/file_commit.go` (+`file_commit_test.go`) — a `wikiPageAccessChecker`
  hook / `canReadWikiPage` on `ListCommits` and `GetCommit` for wiki pages, backed by `wikiPageSourceReadable`, whose
  CE stub (`handler/dataset_artifact_permission_stub.go:21`) returns true. So in CE it adds no check; the lab copy
  (decision 1 Option A) has no `canReadWikiPage` and loses nothing in CE. If Option A is taken, re-adding the hook
  call (stub-backed) keeps the upstream seam for ee; optional.

## internal/service/document/document_dataset_update.go (3 hunks) — decision 3 (WPS) lives here

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| document_dataset_update.go | 1 (imports) | `ragflow/internal/pyvalue` (fork-exact request decoding/validation, f0b46973d/12650bad8) | `ragflow/internal/service/datasetversion` (4572889e8) | combine: keep both | none | none | read |
| document_dataset_update.go | 2 (~l.760-1031) | lab block: `metaFieldScalar`, the Python-shaped `UpdateDatasetDocumentRequest` decoder (`UnmarshalJSON`, `pyInput`, `fieldErrors`, `maxLengthField`, `metaFieldsInput`), `checkRename` (L17/L41: fork-profile dataset on qdrant — indexed chunks → `errRenameIndexed`, else SQL-only rename; probe fails closed), + base comment of `updateDocumentNameOnly` | only the new `updateDocumentNameOnly` doc comment ("records the rename as a version of its own") | keep-lab block; use the tag's comment for `updateDocumentNameOnly` (it states the new version behaviour adopted in hunk 3) | none | L17/L41 rename pins (rename refused before any write when chunks are indexed; d6fd7fa50/a11e3647d) | read |
| document_dataset_update.go | 3 (`updateDocumentNameOnly` body, ~l.1033-1126) | `checkRename` then `applyDocumentRename(ctx, doc, kb, newName, sqlOnly)` (the shared body after the hunk is `applyDocumentRename`; a caller writing between check and rename passes the check's answer) | `previousName`; `renameDocumentRow` (= the shared body); `RecordContentVersionChangesOwnTx(DocumentRename, {Name, PreviousName})`; new exported `RenameDocumentForRestore` (ee restore entry; no CE caller at the tag) calling `renameDocumentRow`; new `ErrDocumentNameTaken` | combine: one body function — keep the lab name/signature `applyDocumentRename(…, sqlOnly)` for the shared body (drop the separate `renameDocumentRow` name). `updateDocumentNameOnly` = `checkRename` → capture `previousName` → `applyDocumentRename` → the tag's rename-version record. Keep `RenameDocumentForRestore` (upstream mechanism, exported for ee) but route it through `checkRename` + `applyDocumentRename` so a restore rename cannot bypass the L17/L41 refusal on a fork dataset | must-keep 3 (L17/L41 fork rename refusal) | L17/L41 pins; 12650bad8 fork 255-byte rename rule | read (code), inferred (restore routing) |

Clean-merged notes (this file):
- **WPS (decision 3)**: `isPresentationFile` auto-merged to the tag's list without `.dps`/`.dpt` (64bc9f3f4; the lab did
  not modify that line). If the operator keeps WPS, re-add `.dps`/`.dpt` here and re-add the routing in
  `utility/file.go`, `parser_dispatch.go`, `document_parser_selection.go` (all auto-dropped, not in this group). If the
  loss is accepted, also remove dps/dpt from the lab template (REPORT decision 3).
- Access (D8): `UpdateDatasetDocument` took the tag's `CheckDocumentManage(…Update, Update)` after the existence reads
  (moved from the handler, d913e2dab) and `BatchUpdateDocumentStatus` took `PrepareDocumentWriteCheck`; the lab's
  `forkprofile.Guard(dao.ErrForkDocumentPatch)` (L31) stays after `validateDatasetDocumentUpdate`. Not-found answers
  changed (`CodeNotFound`/`ErrResourceNotFound`, "can't find this document").
- D6: `"database operation failed: %w"` and `"partial failure: %v"` with the per-doc result map now carry internal
  causes in bodies (085dc5e88-style). Decision 6.
- `meta_fields` path (merged l.485-503): `beforeMetadata` read outside the lock (read-only, CE store), then
  `replaceDocumentMetadata` (L6 lock + lease, after the metadata hunk-1 resolution), then `recordDocumentMetadataEditEE`
  (CE no-op). OK once document_metadata.go hunk 1 keeps the lock.

## internal/service/document/document_ingest.go (1 hunk)

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| document_ingest.go | 1 (delete-only branch, ~l.303) | 5575cda07/84f5ffd36 (L24/L32): the results are cleared first under `lockDocumentParse` (`err := clearDocumentParseResults(...)`; then `unlock()`; error checked after); no progress write inside the block — a refused clear leaves the document as it was | base progress=0 write before the clear, plus `"restored_version": nil` (4572889e8) | keep-lab. The tag's `restored_version: nil` reset is already present in the common text right after the block (merged l.~340, the `progress: 0` write that follows), so nothing is lost | must-keep 3 (L24 refusal before any write) | lab pins for a refused clear changing nothing | read |

Note: `restored_version` is a new `document` column at the tag (`entity/document.go:62`, 4572889e8). Shared schema: the
lab sidecar Peewee `Document` model has no `restored_version` (HEAD `vision_sidecar` grep: none). Needs the
shared-schema rule (both sides) and one `--migrate` (owned by whichever group resolves `entity/document.go`).

## internal/service/document/file2document.go (2 hunks)

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| file2document.go | 1 (doc construction in `convertFiles`, ~l.274) | empty: the lab builds the document in `newLinkedDocument(ctx, kb, file, userID)` above the hunk (846b90059 RC-146 U1; name via `UniqueDocumentName`) | base construction with `UserID: datasetOwnerUserID(kb)` (2caf41445: the document belongs to the dataset owner, `CreatedBy` stays the caller) | keep-lab (empty); re-seat the tag's ownership in `newLinkedDocument` (merged ~l.453): `UserID: datasetOwnerUserID(kb)`, `CreatedBy: userID` (`datasetOwnerUserID` exists at merged `document_upload.go:638`) | D8 (ownership model) | RC-146 link pins | read |
| file2document.go | 2 (insert + mapping, ~l.318) | `insertLinkedDocument(ctx, fileID, doc)`: one transaction, file row `FOR UPDATE` first, then `insertDocumentTx`, then the mapping; lock conflict retried; `logLinkFailure` (L53, 7167e79ef) | base non-transactional `InsertDocument` + separate mapping `Create`, plus `touchedKBIDs[kbID]` and `changesByKB[kbID] = append(…documentVersionChange(Add, doc))` (4572889e8) | combine: keep the lab `insertLinkedDocument` call and failure logging; on success add the tag's `touchedKBIDs[kbID] = struct{}{}` and `changesByKB` append; the per-dataset version record after the loop (merged l.362, auto-merged) stays | none | L53 link-in-one-tx pins | read |

Clean-merged notes: `convertFiles`' version loop after the outer loop returns `verr` (CE no-op). The lab's
`linkDatasetFile` path (knowledgebase-source files copied as their own rows, `copyDocumentToDataset`) records no
version — CE no-op; an ee build would miss those adds (not a CE concern).

## internal/service/document/document_apply_parser_config.go (2 hunks)

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| document_apply_parser_config.go | 1 (signature/comment) | 57e98c0aa: "A fork-profile dataset takes applyForkDatasetParserConfig" | 007e4e450: new param `parserConfigDefaults entity.JSONMap` + comment | combine: tag signature (3 params) and comment + the lab's fork sentence. Callers (handler `document_apply_parser_config.go`, auto-merged at the tag shape) pass the defaults | none | handler test shape | read |
| document_apply_parser_config.go | 2 (before the tx, ~l.62) | `code = …; err = …` (assignment: `code`/`err` already declared by the lab's `applyParserConfigRoute` call above) | `code :=`, `changedIDs`, `changedDocs` declarations, `err :=` | combine: lab assignment forms (`=`) + the tag's `changedIDs`/`changedDocs` declarations and comment (used later in the auto-merged tx and post-tx version record) | none | fork route pins (2b45fc94e re-check of the update grant in the fork tx) | read |

Note: the fork branch `applyForkDatasetParserConfig` returns before the version record — CE no-op; acceptable.

## internal/service/document/document_apply_parser_config_test.go (2 hunks)

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| …_test.go | 1 (~l.166) | stricter expectation: hidden not-found (`CodeNotFound`, "Resource not found") | extra arg `nil` | combine: tag's 3-arg call + lab's stricter assertion. Re-check under D8: the tag access model must still answer the hidden not-found for an outsider (run the test) | D8 | this pin | read |
| …_test.go | 2 (~l.187) | `errors.Is(err, context.Canceled)` (RC-507 fail closed) | 3-arg call, `err == nil` check | combine: 3-arg call + lab's `errors.Is(err, context.Canceled)` | none | RC-507 pin | read |

## internal/service/document/document_dataset_update_test.go (1 hunk)

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| …_test.go | 1 (~l.298) | L34 fork vocabulary: struct `{method, name, stored}`, `naive` (not `general`) and `audio` | adds `outline`, `summary`, `enriched` (txt) cases on the base `{method, name}` shape | combine: lab struct and `naive`/`audio` rows + the tag's three rows with `stored` equal to the method name — only if L34's vocabulary maps them to themselves; verify against the L34 mapping before writing (if the lab refuses those chunk methods on this route, drop them) | none | L34 pin | inferred |

## internal/service/document/document_test.go (2 hunks)

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| document_test.go | 1 (~l.521) | keeps `staleSearchMetadataDocEngine` and adds `failingDeleteMetadataEngine.SearchMetadata` (lab metadata-exists probe, RC-507/L6) | deletes `staleSearchMetadataDocEngine` (no longer used) | combine: drop `staleSearchMetadataDocEngine` (no user left in the merged tests); keep the lab's `failingDeleteMetadataEngine.SearchMetadata` (the lab `documentMetadataExists` probe calls SearchMetadata) | none | L6 delete-failure tests | read |
| document_test.go | 2 (~l.1195) | `objectPresent(t, store, "kb-1", loc)` (aa788abe1 RC-507: `Storage.ObjExist` removed; probes return errors) | `expectsBlobRetained()` branch (ee keeps the blob) else `store.ObjExist(...)` | combine: tag's branch structure, every `store.ObjExist(ctx, …)` replaced by `objectPresent(t, store, …)` (`ObjExist` does not exist in the merged storage interface) | none | RC-507 | read |

Package-wide note for tag test code auto-merged into `internal/service/document`: any `ObjExist` use must move to
`ObjectExists`/`objectPresent`; any `deleteDocRecordWithCounters` use already has the 4-arg shape (merged
`document_test.go:2880-2993`).

## internal/service/file/file_upload.go (1 hunk) — L48 upload

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| file_upload.go | 1 (~l.148) | 06b91d39e U8 (L48): one transaction per file — `LockParentFolder(lastFolder)`, unique name under the lock, `folderObjectKey`, `Put`, `Insert`, owner grant; failed tx → `releaseFileObjects` of the put (with `uploadRollbackSeam`) | a4b05638c: plain `Insert(dao.DB)` (no tx, no grant), remove the object on failure | combine: keep the lab transaction and rollback intact; drop only the `GrantResourceOwner(File)` return (end the tx func with `return nil` after `Insert`) — tag access model | must-keep 3 (L48); D8 | `TestUpload_UP1_*`, `TestUpload_UP2_*` (UP2, UP2b), `TestUpload_UP4_*`, integration UP3 | read |

Clean-merged but wrong: the tag dropped the `"gorm.io/gorm"` import (auto-merged; merged file imports no gorm) but the
lab transaction uses `*gorm.DB` → re-add the import. The tag also removed `CheckFeature(ctx, "file", ActionWrite)`
from `UploadFile` (auto-merged) — D8.

## internal/service/file/file_delete.go (1 hunk) — L50/L83

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| file_delete.go | 1 (~l.140; git aligned the lab `deleteFileRow` body against the base `removeFileObject` body) | 505cdf48b/2fbc62e06 (L50, L83, RC-171): `deleteFileRow` — File row `FOR UPDATE`, absent → nothing; link count (`CountByFileID`) → `ErrFileLinked` (refuses a late link), then delete and name the (parent_id, location) pair for release | 22ea6f46d: `removeFileObject` drops the `ObjectExists` probe before `Remove` (perf) | keep-lab. The lab has no `removeFileObject` (release is `releaseDeletion`/`dao.ReleaseFileObject`, rows first then release), so the tag's perf change has no site | must-keep 3 (L50/L83) | `file_delete_test.go` L50 tests; RC-171 pins | read |

Clean-merged but wrong: new tag test `internal/service/file/file_delete_toctou_test.go` (auto-added, not in this
group's list) calls `removeFileObject`, which does not exist in the lab → compile error in the package's tests. Drop it
(it pins a function the lab replaced) or re-point it at `dao.ReleaseFileObject` if it covers a case the lab lacks
(missing object treated as success).

## internal/service/file/file_delete_test.go (1 hunk)

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| file_delete_test.go | 1 (~l.79) | replaces base `TestDeleteFolderStopsOnStorageCheckError` with `TestDeleteFolderKeepsTheObjectWhenItsReleaseFails` (L50: rows first, release failure logged, object kept) | deletes the base test (probe removed) | keep-lab | none | L50 pin | read |

## internal/handler/document.go (2 hunks)

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| handler/document.go | 1 (list, ~l.678) | `enrichmentVersions` map (be964fae9/cca207e4c "artifact-grouping stamp on the lab document list"; feeds the lab's `projectForkDocumentList`, Gate F 3f890a105) | d913e2dab: `documentOperatorPermissions(ctx, documents)`; on error `RespondError(CodeServerError, "failed to resolve document permissions: "+err)` | combine: both statements (lab map + tag permission lookup) | D6 (error text carries the cause), D8 | Gate F list projection pins | read |
| handler/document.go | 2 (per-doc loop + projection, ~l.733) | append `mapDocumentListItem(...)`, record `enrichmentVersions[doc.ID]`, after the loop `projectForkDocumentList` (failure → 200 with `CodeServerError` and empty list) | build `item`, set `item["operator_permission"] = operatorPermissions[doc.ID]`, append | combine: tag's `item` with `operator_permission`, append it, then the lab's `enrichmentVersions[doc.ID] = …`; close the loop; then the lab's `projectForkDocumentList` block | D8 | Gate F projection; handler tests on `operator_permission` (tag) | read |

Note: `documentOperatorPermissions` is a CE stub (merged `handler/stub.go:114`). 9e73e0ce7 (chunk add/edit async) is in
`handler/chunk.go`; `handler/document.go` has no `AddChunk`/`UpdateChunk` reference in the merged file (grep count 0),
so nothing here depends on the synchronous chunk handlers.

Clean-merged notes (full tag diff of `handler/document.go` read, 13 upstream commits; lab commits be964fae9,
cca207e4c, 4de4cf653, a11e3647d, a98fe32e9, cef5e141a, 3f890a105):
- D6 (error bodies, auto-merged): "Image not found: "+err (`GetDocumentImage`, `GetDocumentImageForDocument`), "Failed to
  load document preview: "+err, "failed to get document filters: "+err, "failed to get documents: "+err (list and
  `applyDocumentMetadataFilter`), `BatchUpdateDocumentStatus` now returns the raw `err.Error()` where v1.0.0 sent
  "Partial failure", `jsonInternalError` on non-not-found lookups in `GetDocumentByID`/`UpdateDocument`/`DeleteDocument`.
  The lab carries v1.0.0's redaction pins in `handler/document_test.go` (REPORT decision 6); these will fail if the
  tag's texts are kept. Decision 6.
- D8 (access, auto-merged): `UpdateDocument` checks `CheckDocumentManage(…Update, Update)` instead of
  `CheckDocumentAccess`; `ListDocuments` replaces the dataset `CheckResource` with `documentReadAccessScope` (dataset
  Read check, then a per-document Read `QueryScope` passed as `opts.AccessScope`). The lab's list path
  (`ListDocumentsByDatasetIDWithOptions` with the fork projection) must apply `opts.AccessScope` for fork datasets
  too — verify the DAO honours it on the lab list query (not checked here).
- `ListDocuments` metadata read batched (`GetDocumentMetadataByIDs`, error ignored → empty maps) — HEAD also fell back to
  an empty map per document on error; equivalent. The lab interface `documentServiceIface` gains
  `GetDocumentMetadataByIDs` and the 3-arg `ApplyDatasetParserConfig` (auto-merged).
- Audit: handler-owned `StartOperationLog`/`FinishOperationLog` (5cc37f896) replaces local `operationLog` in
  `DeleteDocuments`, `UpdateDocument`, `DeleteDocument`, `BatchUpdateDocumentStatus`, upload.

## internal/handler/document_apply_parser_config_test.go (1 hunk)

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| handler/…_test.go | 1 (imports) | `"strconv"` | none | keep-lab (merged file uses `strconv.` once) | none | none | read |

## internal/handler/file.go (4 hunks: upload/create, delete, move, link error paths)

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| handler/file.go | 1 (`UploadFile`, upload branch, ~l.290) | 07e14b309 (RC-153 follow-up): `code := fileWriteErrorCode(err)` (one error mapping for file writes, e.g. parent gone, linked file → client codes) feeding the response and `operationLog.Code/Error` | 5cc37f896/871411831: handler-owned audit hooks (`StartOperationLog`/`FinishOperationLog`); the local `operationLog` is gone; responds `CodeBadRequest` | combine: `common.RespondError(c, fileWriteErrorCode(err), err.Error())`; drop the `operationLog.*` lines (no such variable in the merged handler) | D6 (`err.Error()` in the body on both sides) | lab error-code mapping pins (not located by name) | read |
| handler/file.go | 2 (`UploadFile`, create-directory branch, ~l.339) | as hunk 1 | as hunk 1 | combine as hunk 1 | D6 | as hunk 1 | read |
| handler/file.go | 3 (`DeleteFiles`, ~l.391) | as hunk 1 (`ErrFileLinked` etc. via `fileWriteErrorCode`) | as hunk 1 | combine as hunk 1 | D6 | as hunk 1 | read |
| handler/file.go | 4 (`MoveFiles`, ~l.462) | as hunk 1 | as hunk 1 | combine as hunk 1 | D6 | as hunk 1 | read |

Clean-merged notes: `ListFiles`/`GetFileAncestors` take the tenant from context and `access_user_id` from the query
(3b0e4d04e; was `tenant_id`) — D8; the lab web must send `access_user_id`.

## File commits — modify/delete (UD) files: decision 1 (`753c8f94e`)

Files (no markers; lab modified, tag deleted): `internal/entity/file_commit.go`, `internal/handler/file_commit.go`,
`internal/handler/file_commit_test.go`, `internal/service/file/file_commit.go`,
`internal/service/file/file_commit_authorization_test.go`, `internal/service/file/file_commit_delete_test.go`.
Deleted cleanly by the merge (lab did not modify them): `internal/dao/file_commit.go`,
`internal/service/file/file_commit_page_test.go`, web `use-commit-artifact.ts`, `wiki-commit-modal.tsx`.
Lab-only files that survive and depend on them: `internal/service/file/file_commit_{ancestor,bucket,changes,guard,head}_test.go`,
`file_commit_{ancestor,head}_mysql_integration_test.go`.

Lab commits on the deleted files (10+): rc153 U1-U5 commit guards G0-G6 (c6305bd67, 928efdeb7, dca6660c4, df1e59178,
22c01a4de), RC-153 unit 3 U1-U3 object lifetime and item buckets (0759bee42, 3176a1063, ce392260d), RC-158 head read in
the tx after the last lock (8db43e7c2, 7c536be61, 1762db17b; L83), RC-193 ancestors are folders of the folder's tenant
(998ad6134). Tag's earlier edits to these files before deleting them: a4b05638c (owner-based access:
`FileOwnerUserID`, `fileAccessible`), b305b6561/bd1ea9daf (wiki restore numbering, caller db handle — superseded at the
tag), 085dc5e88 (wrapped errors), 0976cf30e.

Tag replacement in CE: nothing does the job. Stubs: `dao/stub.go fileCommitDataModelsEE()` (no file-commit tables
migrated in CE), `service/stub.go deleteFileCommitsEE` (user delete removes no commits); routes deregistered; the
knowledge-compile writer and `DatasetArtifactHandler` no longer record page edits.

**Fork evidence for D1's criterion ("keep only if the production fork has it or a fork feature calls it")**: the
production fork has the feature — `/home/jo/rf/ragflow_p1/api/db/services/file_commit_service.py` (49.5K) and
`api/apps/restful_apis/file_commit_api.py` exist; the vendored sidecar carries them too
(`vision_sidecar/vendor/api/db/services/file_commit_service.py`, manifest.json:929/1367) and fork code references
`FileCommitService` from `rag/svr/task_executor_refactor/dataset_wiki_generator.py`,
`rag/advanced_rag/knowlege_compile/wiki_incremental.py`, `api/apps/services/dataset_api_service.py`. Whether a canonical
sidecar mode reaches those calls was NOT traced (memory rule "lab reach = call path"); the first clause (production
fork has it) is met on file presence alone. → Under D1 as written: **keep the lab copy**.

HEAD references to file commits outside the deleted files (`git grep` at HEAD + codegraph callers; non-test):
- routes: `router/router.go:479` (`/:file_id/versions`), `:485-492` folder commits, `:498-505` workspace commits,
  `:510-519` dataset commits (`CommitFolderResolver`); wiring `server/api/server.go:329,349,399`.
- knowledge compile writer: `ingestion/knowledge_compile/writer.go:155` (`pageCommitter.RecordPageEdit`), `:416`
  (`recordWikiPageCommits`), `consumer.go:115`, `service.go:89` (`commitService: file.NewFileCommitService()`).
- dataset artifact edit: `handler/dataset_artifact.go:40-45,173-178` (`RecordPageEdit` on a page edit).
- user delete: `admin/user_delete.go:976,1102-1108,1373` (moved by the tag to `service/user_delete.go`; merged
  `service/user_delete.go:1286` calls `deleteFileCommitsEE`, `:1551` still has the lab's `FileCommitItem` read —
  that file is UU, another group).
- schema: `dao/database.go:295-296` AutoMigrate `FileCommit`, `FileCommitItem` (merged: `fileCommitDataModelsEE()` at
  :645; column special-cases `file_commit.file_count`, `file_commit.comments` remain at the tag).
- lab guards that read commit items: `dao/file_object.go:57-153` (object-lifetime predicate: an object a
  `file_commit_item` names is not released; L48 `ReleaseFileObject`/`FileObjectNamer{Table:"file_commit_item"}`),
  `service/file/file_delete.go:319-340` (folder delete takes its commit history, L50; merged l.341-353).

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
**Upstream seams that `753c8f94e` left at each HEAD reference** (`git show 753c8f94e --stat` and its diff on the stub
files, writer, consumer, service, dataset_artifact, router, server):

| HEAD site | what the tag put there | seam |
|---|---|---|
| `router.go:479-519` commit routes | one call `registerWikiPageVersionRoutesEE(v1)` (tag `router.go:439`, comment "Wiki page history and workspace commit routes are enterprise-only"); CE stub `router/stub.go` no-op | `registerWikiPageVersionRoutesEE(*gin.RouterGroup)` |
| `server.go:329,349,399` wiring | `NewFileCommitHandler` gone; `NewDatasetArtifactHandler(svc, datasetsService)` (2 args) | none (constructor shape) |
| `dataset_artifact.go:173-178` page-edit `RecordPageEdit` | `recordWikiPageEditVersionEE(ctx, wikiPageEditVersionInput{DatasetID, PageType, Slug, Title, Comments, AuthorID, OldBody, NewBody, Page})` (tag l.294); CE stub `handler/dataset_artifact_wiki_version.go` returns nil | `recordWikiPageEditVersionEE` |
| knowledge-compile writer `commitService` (`consumer.go:115`, `service.go:89`, `writer.go:155,416`) | `engineWriter{}` without `commitService`; `w.versionRecorder()` returns `pageVersionRecorder` (interface: `ExistingContent`, `RecordGenerated`, `RecordRemovals`, `RecordAllRemovals`), CE `newWikiPageVersionRecorder(eng, db)` stub returns nil; writer calls it at 6 sites (tag `writer.go:171,265,389,1216,1710,1745`) | `newWikiPageVersionRecorder` / `pageVersionRecorder` |
| `dao/database.go:295-296` AutoMigrate | `dataModels = append(dataModels, fileCommitDataModelsEE()...)`; CE stub returns nil | `fileCommitDataModelsEE` |
| user delete (`admin/user_delete.go` → `service/user_delete.go`) | `deleteFileCommitsEE(ctx, tx, userID, fileIDs, datasetIDs, result)` inside the delete tx; CE stub nil | `deleteFileCommitsEE` |
| wiki-page access on commit reads (0976cf30e) | gone with the handler | (`wikiPageSourceReadable`, CE true) |

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| entity/file_commit.go, handler/file_commit.go, handler/file_commit_test.go, service/file/file_commit.go, service/file/file_commit_authorization_test.go, service/file/file_commit_delete_test.go | UD (whole file) | lab commit guards G0-G6, RC-153 U1-U3, RC-158, RC-193 | deleted (753c8f94e) | **Option A, keep-lab (recommended under D1's rule)**: resolve the six as the HEAD versions; restore `dao/file_commit.go`, `service/file/file_commit_page_test.go` and the web files (HEAD versions). Re-attach the capability **behind the tag's seams, not by restoring the old wiring** (one path; the seams are where upstream's ee plugs in): routes → implement the lab's registration as the body behind `registerWikiPageVersionRoutesEE(v1)` (folder, workspace, dataset commit routes + `/:file_id/versions`); page edit → the lab implementation of `recordWikiPageEditVersionEE` calls `FileCommitService.RecordPageEdit`; compile writer → `newWikiPageVersionRecorder` returns a lab recorder over `FileCommitService` (the 6 writer sites then work unchanged; HEAD's `recordWikiPageCommits` logic moves into `RecordGenerated`/`RecordRemovals`/`RecordAllRemovals` — re-check that HEAD's single call site maps onto those four methods, not verified); schema → `fileCommitDataModelsEE` returns the two models; user delete → `deleteFileCommitsEE` runs the lab's commit cleanup (HEAD `admin/user_delete.go:976,1102-1108,1373`). These seams are `//go:build !ee` stubs in upstream; putting a working CE implementation behind them conflicts with AGENTS.md's "only minimal `!ee` stubs that return a zero value" — the resolver must read AGENTS.md "Enterprise code" and choose: lab-named non-tagged functions called from the seam sites (seam stub kept as the ee hook) or the stub body itself. Adapt the kept access to D8 (a4b05638c: `FileOwnerUserID`, owner = `user_id`); the lab's `authorizeCommitFiles` `CheckResource` calls still compile, semantics under the tag policy not re-verified | D1, D8 | all commit pins (G0-G6, U1-U3, RC-158 head-in-tx, RC-193); `TestDedupAgainstACommitLockOrderOnMySQL` (X1) | read (seams, refs), inferred (recorder mapping, stub policy) |
| same | UD | — | — | **Option B, take the deletion**: `git rm` the six files. Then every merged-tree file that still names file commits (untruncated `grep -rl 'FileCommit\|fileCommit\|file_commit\|NewFileCommitService\|RecordPageEdit' internal cmd`, tests included) must be cleaned: lab-only commit tests to delete — `service/file/file_commit_{ancestor,bucket,changes,guard,head,reader}_test.go`, `file_commit_ancestor_mysql_integration_test.go`, `file_commit_head_mysql_integration_test.go`; non-test code to edit — `dao/file_object.go:57-153` (drop the `file_commit_item` branch of the object-lifetime predicate / `FileObjectNamer`), `service/file/file_delete.go:341-353` (folder delete's commit-history step), `service/user_delete.go:1551` (lab `FileCommitItem` read; UU file, other group); tests to edit (they reference commit rows as fixtures or cases) — `admin/user_delete_commit_mysql_integration_test.go`, `admin/user_delete_keep_test.go`, `admin/user_delete_object_test.go`, `dao/file_object_test.go`, `dao/file_object_mysql_integration_test.go`, `service/document/document_test.go`, `service/document/linked_file_repair_release_test.go`, `service/document/link_race_mysql_integration_test.go`, `service/file/file_delete_object_test.go`, `service/file/file_folder_test.go`, `service/file/file_move_test.go`, `service/file/file_object_mysql_integration_test.go`, `service/skill_space_parent_lock_test.go`, `service/test_helpers_test.go`, `service/user_delete_test.go` (`admin/stub_test.go`, `service/test_helpers_stub_test.go`, `dao/stub.go`, `service/stub.go`, `entity/dataset_version_change.go`, `dao/database.go` are the tag's own and stay). Register: RC-153/158/193 entries that exist only for commits close as "feature removed"; RC-157 follows decision 1. Existing `file_commit*` tables stay unmigrated; objects kept alive only by commit items become unreferenced (one-time sweep or leave) | D1 | L48/L50 object-lifetime pins that cover commit items must be re-scoped, not deleted (they also pin the `file` branch) | read |

Clean-merged but wrong under Option A: the merge already removed the routes, wiring, writer hook and artifact hook
silently (no conflict) — Option A is incomplete unless every item in the reference list above is restored. Under
Option B the merged tree does not compile: `dao/file_object.go` and `service/file/file_delete.go` still reference
`entity.FileCommitItem`, which only exists if `entity/file_commit.go` is kept.

## Undefined symbols left in the merged tree (compile errors outside the hunks)

- `removeObjectBestEffort` (tag moved it to `storage.RemoveBlob`): `service/document/sync_document.go:534` (lab
  `retireSyncObjects` path, outside hunks) and `service/document/document_upload.go:210` (lab `copyDocumentToDataset`
  removeCopy, outside hunks); `document_upload.go:544/547` are the two sides of hunk 4 and go with its resolution.
- `Storage.ObjExist` (removed by lab RC-507): `service/file/file_folder.go:1123,1169-1179` (inside hunk 5, gone with
  keep-lab); `service/file/file_move_unique_test.go` (tag test, auto-added, pins `uniqueStorageLocation` → delete);
  `service/document/document_test.go` (hunk 2, see its row). Outside this group: `service/chunk/chunk.go:2722,2741,
  2871,2876`, `service/dataset/crud_delete_test.go`, `crud_delete_projection_test.go`.
- `removeFileObject`: `service/file/file_delete_toctou_test.go` (see file_delete section).
- `splitCombinedDocumentMetadataValues`: `document_metadata.go writeDocumentMetadataStore` (see its section).
- `kbFileRows` arity (`ownerUserID`), `cleanupDocumentFiles` `docID`, `deleteDocRecordWithCounters` 4-arg callers,
  `sync_document.go:340` 4-arg `addFileFromKB`: see the respective sections.
- Imports: `file_folder.go` duplicate `"time"` + unused `"strconv"`; `file_upload.go` missing `gorm`.

## Per-file one-line summary

| file | resolution in one line |
|---|---|
| dao/connector.go | combine imports (forkmode + permission + slices); RC-68 has no lab fix here, stays open |
| dao/file.go | combine `newAFileFromDataset`: tag owner match + L49 dedupe over same-owner rows only, and restore the lost `return`; lock the tag's new re-parent in `FileDAO.addFileFromKB` (L48) |
| entity/file_commit.go | decision 1: keep-lab (Option A, D1 rule met: prod fork has file commits) or take deletion (Option B) |
| handler/document.go | combine: tag `operator_permission` + lab `enrichmentVersions`/`projectForkDocumentList`; auto-merged D6 error texts break the lab redaction pins; D8 `CheckDocumentManage`/`documentReadAccessScope` |
| handler/document_apply_parser_config_test.go | keep-lab (`strconv` used) |
| handler/file.go | combine x4: lab `fileWriteErrorCode`, tag audit hooks (no `operationLog` lines) |
| handler/file_commit.go | decision 1 (as entity) |
| handler/file_commit_test.go | decision 1 (as entity) |
| service/document/document_apply_parser_config.go | combine: tag 3-arg signature + lab fork route, lab `=` assignments + tag `changedIDs/changedDocs` |
| service/document/document_apply_parser_config_test.go | combine: tag 3-arg calls + lab stricter assertions |
| service/document/document_crud.go | combine: fork guard → removal record → purge; insert park calls into lab `insertDocumentTx`; tag `deleteDocRecordWithCounters` + lab fork-config delete, no double decrement; fix `cleanupDocumentFiles` docID |
| service/document/document_dataset_update.go | combine imports; keep lab decoder/`checkRename`; rename = checkRename → applyDocumentRename → tag version record; restore rename routed through checkRename; WPS per decision 3 |
| service/document/document_dataset_update_test.go | combine lab L34 struct + tag's three methods (verify vocabulary) |
| service/document/document_ingest.go | keep-lab (tag's `restored_version` reset already in the following write) |
| service/document/document_metadata.go | combine x3 keeping L6 locks; re-seat lock + lease in `patchDocumentMetadata`; split via `common.SplitCombinedMetadataValues` |
| service/document/document_test.go | combine: drop unused stale engine, keep lab SearchMetadata; tag branch with `objectPresent` |
| service/document/document_upload.go | combine x5 (forkConfig responses + tag version calls + lab duplicate-name refusal); fix `kbFileRows` owner param; lock the tag re-parent in `addFileFromKB` (must-keep 2); `storage.RemoveBlob` |
| service/document/file2document.go | keep lab `newLinkedDocument`/`insertLinkedDocument` (L53) + tag owner `datasetOwnerUserID` and version bookkeeping |
| service/document/sync_document.go | keep lab L32 flow; re-seat tag items A, B, D, E, F at named sites |
| service/document/sync_document_test.go | keep-lab; port `TestSyncDocumentUpsertUTF8Filename` to the lab fixture |
| service/file/file_commit.go | decision 1 |
| service/file/file_commit_authorization_test.go | decision 1 |
| service/file/file_commit_delete_test.go | decision 1 |
| service/file/file_delete.go | keep-lab (L50/L83 `deleteFileRow`); drop/port tag `file_delete_toctou_test.go` |
| service/file/file_delete_test.go | keep-lab |
| service/file/file_folder.go | combine x2 L48 tx + lock without grant; keep-lab x3 (rename db param, comment, delete `moveEntryRecursive`/`uniqueStorageLocation`); fix imports; delete tag `file_move_unique_test.go` |
| service/file/file_upload.go | keep lab L48 tx, drop grant; re-add gorm import |
| syncer/connector/rest_api.go | keep-lab x2 (`restAPIPyFloat`, drop tag `restAPIToFloat`/`common` import) |

## Files whose resolution needs a decision

- Decision 1 (file commits): the six UD files + the restore list (Option A) or the cleanup list (Option B).
- Decision 3 (WPS): `document_dataset_update.go` `isPresentationFile` (auto-merged to the tag's removal).
- Decision 6 (error bodies): `handler/document.go` hunk 1 text, `document_dataset_update.go` auto-merged
  `"database operation failed: %w"` / `"partial failure: %v"`; `file_folder.go` hunk 3 (`%w` already in HEAD).
- Decision 8 (access model): file/folder owner grant removal (`file_folder.go` 1-2, `file_upload.go`), `CheckFeature`
  removal in `CreateFolder`/`UploadFile`, `access_user_id` in `handler/file.go`, `newAFileFromDataset`/
  `addFileFromKB` owner semantics, `operator_permission`, `CheckDocumentManage` in `UpdateDatasetDocument`, connector
  list narrowing (`ListByTenantIDAndUserID`), `document_apply_parser_config_test.go` hidden not-found pin.

## Open questions

- Q1 (dao/file.go hunk 1), partly settled: dataset names are unique per tenant at the tag
  (`service/dataset/crud.go:324-349`: duplicate-key refusal, `UniqueName` over `kbDAO.NameExists(tenantID, …)`), so
  every same-name folder under `.knowledgebase` belongs to the same dataset (race duplicate, or a legacy row whose
  owner no longer matches). The conservative row (same-owner-only merge) is safe; the alternative — merge every
  same-name row into the owner-matched (or newly created) row — would also consolidate a legacy folder whose
  owner mismatched instead of leaving it beside the new one. Choose one; the reviewer should weigh merging another
  user's legacy folder (moves its children) against leaving two folders. Not checked: whether a dataset rename
  leaves an old-name folder behind.
- Q2 (decision 1, Option A): whether to delete upstream's `fileCommitDataModelsEE` `!ee` stub or keep it and add the
  lab models beside it; AGENTS.md "Enterprise code" section must be read by the resolver (not read here).
- Q3 (document_dataset_update_test.go): whether L34's chunk-method vocabulary admits `outline`/`summary`/`enriched`
  on this route and what it stores (not read).
- Q4: tag's `restored_version` column — the sidecar Peewee model and the `--migrate` step belong to the
  `entity/document.go` owner; flagged here only because `document_ingest.go` writes it.
- Q5: D1's second clause ("a fork feature calls it") — the vendored wiki generator's call path from a canonical
  sidecar mode to `FileCommitService` was not traced.
- Not read: `handler/stub.go documentOperatorPermissions` semantics beyond its existence; tag test files outside
  this group that reference removed lab helpers (only `file_delete_toctou_test.go` and the tag
  `document_metadata_test.go:120` were found by name).

## LOCKS AND TRANSACTIONS (for the strong reviewer)

1. **CreateFolder / createFolderRecursive (L48)** — `service/file/file_folder.go` hunks 1-2. Proposed: one
   transaction per created folder; `dao.LockParentFolder(ctx, tx, parentID)` (parent row `FOR UPDATE`, answers
   `ErrParentFolderGone` for a missing/non-folder row) first, then `fileDAO.CreateFolder(ctx, tx, …)`; no grant (tag
   access model). The tag's only reason to drop the transaction is the dropped grant; the lock is what L50's folder
   delete relies on ("a folder delete that got there first leaves no parent to write to"). Name uniqueness
   (`UniqueName`/`UniqueFileName` via `NameExists`) is computed BEFORE the transaction on `dao.DB` in `CreateFolder`
   (merged l.~495, same as HEAD) — unchanged lab behaviour, not a regression; `UploadFile` does it under the lock.
   `createFolderRecursive` recurses after each commit: each level locks only its own parent. Question: with the
   grant gone, is there any remaining reason for one transaction per level beyond the lock? (No: the lock needs the
   tx.) Lock order vs the mover (L47/L49: tenant root first, then destination): CreateFolder takes only the parent,
   never the root, so no cycle with the mover (mover: root → destination; CreateFolder: parent alone).
2. **addFileFromKB (must-keep 2, RC-325, L48)** — two implementations:
   - `DocumentService.addFileFromKB` (`document_upload.go`, merged l.420): insert branch = tx { `LockParentFolder(kbFolder)`
     → File → file2document } (kept by the auto-merge). New tag branch (document already mapped): `UPDATE file SET
     user_id, parent_id = kbFolderID` for knowledgebase-source File rows — merged WITHOUT tx and lock. Proposed: tx {
     `LockParentFolder(kbFolderID)` → the update }. Question: should that tx also lock the File rows by id (the L50
     `deleteFileRow` locks the File row `FOR UPDATE`; an update of a File row being deleted is a no-op on 0 rows, so
     not needed for correctness)? Lock order: folder row then File rows — same as the insert branch and as
     `copyDocumentToDataset` (L53: folder lock first, then Document, File, mapping).
   - `FileDAO.addFileFromKB` (`dao/file.go`, merged l.648, reached from `InitDatasetDocs` on every listing now): same
     gap, same fix.
   - Callers' outer locks: `ensureKBFolder` runs its own tx (knowledgebase row `FOR UPDATE` → folder reads/creates)
     and commits before `addFileFromKB` starts — no nesting. In the sync path `addFileFromKB` runs inside the lab
     `publish` closure under `lockDocumentParse` (in-process mutex, not a DB lock) — no DB lock nesting.
   - `ensureKBFolder` / `newAFileFromKB` (NEW lock edge from the tag, read). `ensureKBFolder` is identical on HEAD and
     tag: one tx { knowledgebase row `FOR UPDATE` → `GetRootFolder` → `newAFileFromKB(.knowledgebase)` →
     `newAFileFromKB(dataset folder)` }. HEAD's `newAFileFromKB` only SELECTed and INSERTed folder rows (no update, no
     folder lock). The tag's `newAFileFromKB` UPDATEs an existing folder row (re-own `user_id`/`source_type`), so this
     tx now takes knowledgebase row → folder row (X). The lab link copy (L53, `copyDocumentToDataset`) takes the folder
     row lock first (`LockParentFolder`) and then touches Document/knowledgebase rows; `addFileFromKB`'s insert
     branch takes the folder lock and then File/mapping only. Whether any lab tx takes folder X then the
     knowledgebase row X-locked was not enumerated: if one does (L53's insert through `insertDocumentTx` bumps the
     knowledgebase counters), the order is reversed → possible 1213. Inferred, not reproduced. Options for the
     reviewer: skip the update when the row already matches (the common case after the first call), or take the
     folder update in its own tx after `ensureKBFolder` commits. Also: no `LockParentFolder(parentID)` on folder
     creation here, at HEAD either — pre-existing; L48's writer list does not name it.
3. **Metadata writes (L6, Kvrocks `doc_metadata_<doc_id>`, 60s lease, ≤30s wait, fails open)** —
   - `SetDocumentMetadata`, `DeleteDocumentMetadata`, `DeleteDocumentAllMetadata`: lab lock/lease intact as merged;
     the tag's `recordDocumentMetadataState` calls inside them are CE no-ops (in ee they write a DB row while the
     Kvrocks lock is held — no DB-lock nesting).
   - `replaceDocumentMetadata`: lock → doc/tenant read → `documentMetadataExists` probe (fail closed) → refuse
     `ErrMetadataLeaseLost` if a record exists and the lease is not valid → `writeDocumentMetadataSnapshot` (clear,
     ensure store, write). The clear+write is two engine calls; atomicity against other writers relies solely on every
     other writer holding the same lock. When the lock fails open there is no lease, so a replace of an existing
     record is refused (L6 intent) — read: `metadata_lock.go:103 replacementLeaseValid` returns true only when the
     lock is held AND `lease != nil` AND `Renew` AND `Owned`; otherwise it logs and returns false. Fail-open ⇒ refusal.
   - `patchDocumentMetadata` (tag route around): proposed re-seat = require held lock (or take it), lease check before
     the key delete, `SetDocumentMetadata`'s exists/lease rule before the full write. Question for the reviewer: the
     tag's patch deletes keys only when `after` is empty, otherwise writes the full `after` map (replace) — so a
     non-empty patch IS a replacement of an existing record and must require the lease; first insert (no stored
     record) needs none.
   - `BatchUpdateDocumentMetadatas`: per-document lock closure around read + patch (lab); the tag's
     `recordMetadataVersionChanges` runs after the loop with no lock held (CE no-op; in ee it opens its own DB tx).
     `failed++` inside the closure counts lease refusals as failures → request answers `CodeServerError` (tag
     semantics) instead of HEAD's silent skip. Behaviour change worth a pin.
   - Out of group: `ingestion/service/doc_state.go mergeDocMetadata` (efa2e4c31) — unresolved in the merged tree;
     must stay one lock across read and write.
4. **Document delete transaction (`deleteDocRecordWithCounters`) — CANDIDATE lab fix, inferred, not part of the
   resolution.** At HEAD the mapping delete ran after this tx, outside any tx (`cleanupFileReferences`), so the
   reversed order below is new with the tag's body. Tag body: read mappings (plain select) → DELETE
   document → UPDATE knowledgebase counters → DELETE file2document by document_id; lab adds → DELETE fork config
   (L18). `RebuildConnector` (`dao/connector.go`, lab, L18 comment) does: DELETE file2document by document_id IN →
   delete unmapped File rows → SELECT documents FOR UPDATE → DELETE documents → UPDATE knowledgebase → DELETE fork
   configs → DELETE tasks. The two transactions take file2document and document rows in opposite orders for the same
   document → a 1213 deadlock is possible between a connector rebuild and a single document delete. Recommendation:
   in `deleteDocRecordWithCounters` move the mapping DELETE to right after the mapping read (before the document
   delete), giving file2document → document → knowledgebase → fork config in both. Reviewer to confirm against L83
   (dataset delete folder locks, RC-172) and the 6810f0447 lock-order item in REPORT theme 6.
5. **Sync insert/update (L32)** — the tag's unlocked `name` re-align on the unchanged-content skip writes the document
   row outside `lockDocumentParse`; the lab's `publish` also writes `name` under that mutex. Only `name` races
   (last writer wins); location/hash untouched. Flag only.
6. **Upload (`file_upload.go`, L48)** — lab tx { lock parent → unique name → `folderObjectKey` → `Put` → insert };
   storage `Put` inside a DB tx holding a row lock (pre-existing lab design, UP1-UP4 pins). Only the grant goes.

