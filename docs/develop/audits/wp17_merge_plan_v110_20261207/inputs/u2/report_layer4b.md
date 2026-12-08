# U2 layer 4b report (implementer, 2026-12-08; condensed by the lead from the agent's reply)

**Result:** all 19 `service/document` and `service/file` paths are resolved and staged, and `git rerere` recorded
them. Nothing is stopped. The lead re-ran the layer check over all of layer 4:
- 0 paths unmerged;
- no markers;
- `git diff --cached --check` clean;
- 53 paths unmerged in total.

## Resolutions
- **`document_apply_parser_config{,_test}.go`:** the tag's 3-parameter signature, with the lab's fork sentence and
  the lab's stricter assertions.
- **`document_crud.go`:**
  - h1: L24 order, `GuardForkDocuments` → `Release` → `recordDocumentRemovalEE` → `Purge`.
  - h2: keep-lab. The tag's park calls are re-seated in `insertDocumentTx`.
  - h3: **DA.** The tag's signature. The order is mapping read → mapping delete → document → conditional counters (L18
    comment) → fork config.
- **`document_dataset_update.go`:** `checkRename` → `previousName` → `applyDocumentRename` → the tag's version record.
  The tag's `RenameDocumentForRestore` is routed through `checkRename` + `applyDocumentRename`.
- **`document_dataset_update_test.go`:** keep-lab for now (see "Lead correction").
- **`document_ingest.go`:** keep-lab. The tag's `restored_version` reset is already clean-merged after it.
- **`document_metadata.go`:**
  - h1: the L6 closure (scope, exists, lease → `ErrMetadataLeaseLost`), then the tag's
    `writeDocumentMetadataSnapshot`.
  - h2/h3: the lab closure, read inside the lock, with the tag's `failed` / `updated` / version bookkeeping.
- **`document_test.go`:** the `objectPresent` probe replaces `ObjExist`; `staleSearchMetadataDocEngine` is dropped.
- **`document_upload.go`:** `docToRawMap(doc, forkConfig)` + the tag's version and `FlushStates` blocks. The lab's
  duplicate-name refusal (no `UniqueFileName`) and `storage.RemoveBlob` in h4.
- **`file2document.go`:**
  - The tag's ownership is re-seated in `newLinkedDocument` (`UserID: datasetOwnerUserID(kb)`). This reaches both
    `convertFiles` and the lab's `linkDatasetFile`, consistent with D8.
  - h2: the lab's `insertLinkedDocument` with the tag's bookkeeping.
- **`sync_document.go`:**
  - h1: **DS.** The re-align is inside `ensureSyncDocumentPostWrite`, under its existing `lockDocumentParse`.
  - h2: the lab's `syncStagedObject` + `WithStateSink`.
  - h3: keep-lab. The tag's `afterSyncDocumentUpsert` loses nothing, which the implementer checked.
- **`sync_document_test.go`:** keep-lab, and the tag's `TestSyncDocumentUpsertUTF8Filename` is ported onto the lab
  fixture.
- **The 3 `file_commit` modify/delete paths:** kept HEAD, byte-identical (D1). No ee-seam call site is in 4b.
- **`file_delete{,_test}.go`:** keep-lab (C10 fail-closed).
- **`file_folder.go`:**
  - h1/h2: the L48 transaction with `LockParentFolder`; the grant is dropped.
  - h3/h4: the lab's `renameLinkedDocuments(ctx, db, …)`.
  - h5: `moveEntryRecursive` is deleted, so no `Storage.Move` remains and C9 is gone.
- **`file_upload.go`:** the L48 transaction; `GrantResourceOwner` becomes `return nil`.

**Edits outside the hunks** (not in rerere; staged):
- `document_crud.go`: the park calls, the `deleteDocRecordWithCounters` body, and the `cleanupDocumentFiles` `docID`
  parameter plus its callers (including 3 in `document_test.go`);
- the `newLinkedDocument` ownership;
- `sync_document.go`: the `addFileFromKB` owner argument, version + flush on Added, `rollbackSyncInsert`'s
  2-result call, `cleanupPreviewArtifacts` after the update publish, and the DS signature;
- imports in `file_folder.go` and `file_upload.go`;
- the `RenameDocumentForRestore` body.

## Unruled decisions: lead-accepted 2026-12-08
- **D-a:** `RenameDocumentForRestore` can now return `errRenameIndexed` or a probe error. It has no CE caller; only
  the EE restore uses it. Record it in L-section U14.
- **D-b:** the metadata scope is read twice. The tag's function is unchanged.
- **D-c:** `BatchUpdateDocumentMetadatas` counts lease refusals and read failures as `failed` and answers
  `CodeServerError` (tag semantics); HEAD skipped them. **U3 pin.**
- **D-d:** sync insert writes its version + flush after the hash commit, so a failed version write is never retried.
  This is the tag's order. Record it in U14.
- **D-e:** `cleanupPreviewArtifacts` may run twice on the auto-parse path. It is best-effort; check with C21 in U3.
- **D-f:** the UTF-8 sync test is ported.
- **D-g:** the log prefix rename.

## Lead correction (binding on U3)
`document_dataset_update_test.go` keeps the lab rows only until L34 lands.
- **RV-4/§1 L34:** take `registry.IsValid` and delete `validDocumentChunkMethods`. "The tag's test passes
  unmodified."
- **When U3 applies the L34 hunk, this test hunk takes the tag's rows** (`general`, `outline`, `summary`,
  `enriched`).

## Findings, not fixed
- The tag's `UploadEmptyDocument` sets a state sink but never flushes it (tag behaviour; a no-op in CE).
- The lab's `linkDatasetFile` records no upload version. Record it in U14.

## U3 items
- **C12:** `kbFileRows` `ownerUserID` is undefined (`document_upload.go:230,413`); the DK mapped branch.
- **C14:** `removeObjectBestEffort` at `document_upload.go:204` and `sync_document.go:383`.
- **C13:**
  - `splitCombinedDocumentMetadataValues` (`document_metadata.go:640`);
  - **`patchDocumentMetadata` writes without the `replacementLeaseValid` check.** It now uses `DeleteMetadataKeys`
    and `writeDocumentMetadataStore`, which is an L6 gap to re-seat.
- **C15:** `file_move_unique_test.go`, `file_delete_toctou_test.go`.
- **C39:** `cleanup_file_key_test.go:40`.
- **Old signatures:**
  - `fork_snapshot_test.go:198`;
  - `add_file_from_kb_lock_test.go:29`, `fork_add_file_lock_mysql_integration_test.go:157`;
  - `ApplyDatasetParserConfig` 2-arg at `fork_apply_parser_config_test.go:73,468,505`,
    `fork_apply_mysql_integration_test.go:99`, `forkmode_off_test.go:96`.
- **Pins:** DA order, DS re-align under the lock, the D-c `failed` semantics, the sync insert version on Added.
