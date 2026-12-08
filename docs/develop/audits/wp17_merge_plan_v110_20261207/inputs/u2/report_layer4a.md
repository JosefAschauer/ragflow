# U2 layer 4a report (implementer, 2026-12-08; condensed by the lead from the agent's reply)

**Result:** 11 paths are resolved and staged, and `git rerere` recorded them: `service/dataset` ×5, `service/chunk` ×2,
`datasetartifact` and `nlp` ×3. (The lead's message said "14", which was wrong; the checklist has 11.) Nothing is
stopped. The lead re-ran the layer check:
- no 4a path is unmerged;
- there are no markers;
- `git diff --cached --check` is clean;
- 72 paths are unmerged in total.

## Resolutions
- **`dataset/crud.go`** (DX, DY, DX folds):
  - `deleteDataset`:
    - `forkprofile.Of` comes first.
    - **For a non-fork dataset only:** the tag's `stopDatasetIngestionTasks`, whose error is returned as
      CodeServerError. This is DY.
    - Then the projected, ordered snapshot read.
    - Then `GuardForkDocuments`, `Release`, `Purge` and the bump.
  - h5-h13: keep-lab. The RC-507 probes and the external removals run before the transaction, and their errors are
    returned.
  - The tag's `ingestion_task` `FOR UPDATE` and the deletes of `ingestion_task_log` and `ingestion_task` run inside
    the row transaction, right after the document locking read (R4). The tag's early task deletes are dropped (L18).
  - h14: `deleteDatasetVersionsTxEE`. h16: `deleteDatasetMetadataStatesEE` on a detached 5-minute context, after the
    post-commit steps.
  - `DeleteDatasetTx`, `CleanupDatasetExternal` and `DatasetCleanupPlan` are deleted. The `documentNameAndID` tail is
    restored.
- **`crud_delete_test.go`:**
  - Lines 1-172 now match HEAD.
  - Added from the tag: `TestDeleteDatasetRemovesIngestionTasks`, `…AbortsWhenStoppingTasksFails` and
    `countingDeleteEngine`.
  - The tag's `…CleanupAfterCommit` is renamed `TestDeleteDatasetsRemovesRowsObjectsAndEngineData`.
  - The tests of the deleted exports are dropped.
- **`search.go`:** the lab's fork block returns before `ListReadableDocumentIDs` (A-SKIP).
- **`service.go`, `setup_test.go`:** unions. `setup_test.go` adds `installDatasetTestChunkHistory`.
- **`chunk/chunk.go`** (DC):
  - `storeChunkImage` now returns `(key, existed, err)` and probes the new key fail-closed.
  - A deferred `restoreChunkImage` removes the request's own new key unless it already existed, or unless
    `updated`/`inserted` is set. Those flags are set right after the engine write, before `finish`.
  - The old key (from `replacedImageID`) is removed after `markWikiDirty`, only when it differs from the new key.
  - `removeChunkImage` is an unprobed `Remove` (L104).
  - **The DC refusal** comes from the new `refuseForkChunkWrite` helper and two companions: `errForkChunkWrite` (lab
    refusal `fork_chunk_write`, CodeDataError) and `forkChunkWriteCode` (a failed profile read is CodeServerError).
    It is called in `PrecheckAddChunk`, `PrecheckUpdateChunk` and `UpdateChunk`, after `CheckDocumentWrite`.
    `AddChunk` is covered through its own `PrecheckAddChunk` call.
  - Writers it reaches: `handler/chunk.go:599, 604, 763, 776`. `SwitchChunks` is not guarded.
- **`chunk_test.go`:** the tag's signatures.
- **`datasetartifact/service.go`:** take-tag (`compiledSearchEngine`); the lab caller at `:1305` is renamed.
- **`nlp/retrieval.go`:** `selectsVectorColumn`, with the engine predicate extended to the tag's engines.
- **`nlp/synonym.go`:** `alphaOnlyRe` with the lab's F-Q-20 body.
- **`retrieval_score_test.go`:** both tests kept.

## Unruled decisions: lead-accepted 2026-12-08
1. `storeChunkImage` returns 3 values. A hooked store reports `existed = true`.
2. `updated`/`inserted` are set before `finish`, so a failed version commit never removes a referenced image.
3. DC's text, codes and placement are as above. The old key is removed only when it differs from the new one.
4. The snapshot read is projected and ordered (res LOCKS A2).
5. The test rename.
6. The detached 5-minute context for the metadata-state cleanup.

**Edits outside the hunks** (not covered by rerere; staged):
- `crud.go`: the task block, the `documentNameAndID` tail, the body removal, the comment;
- `crud_delete_test.go`: the log assertion;
- `setup_test.go`;
- `chunk.go`: `updated`, the old-image removal, the DC helpers and calls;
- `datasetartifact/service.go:1305`.

## Lead notes
- **The implementer's "R4 EXPLAIN open" is already closed.** PLAN §8 U1 records that the locking read uses
  `idx_ingestion_task_dataset_status`. Its "writers not enumerated (Q3)" is also closed there: 21 writers, none locks
  task then document.
- **Behaviour note, for L-section U14 and U3 pins:**
  - A chunk PATCH that carries only `available` on a fork dataset is now refused by name (DC).
  - At the tag, the single derive path already sends every edit through `derive`. That makes this shape fail after
    an embedding call; this is the implementer's inference, not run.
  - No HEAD pin covers the PATCH shape: a lead `git grep` of the chunk tests found no fork + `available` test.
  - The availability toggle stays reachable through `SwitchChunks`.
- **Residual from the tag's lock keys:** the store locks `bucket/chunkID`, and the restore/remove locks
  `bucket/objectKey`. Two concurrent adds of identical content can race the restore. Only concurrent identical adds
  are exposed, because edits are serialised per chunk. Record it in U14.

## U3 items
- **Chunk tests:**
  - `chunk_test.go:1132`: the tag's "remove mode must keep the object" stub flips to expect removal of the old key.
  - `chunk_image_restore_test.go`: re-target it to the new signature and semantics. P-C1e still applies.
  - DC tests with fork mode on need `ForkDatasetProfile` migrated.
- **New pins:**
  - DC: refused at all three sites before the store and the derive; the old-key removal happens only when the key
    differs.
  - Dataset delete: P1-P3.
- **Call-site follow-ups:** the `markWikiDirty` 5-argument call sites; `feature_gate_test.go:137`; C38
  `crud_delete_projection_test.go`.
- **DR:** `removeDroppedChunks` is in `ingestion/service/doc_state.go`, which is layer 5.
- **For layer 4b:** `ObjExist` is still called at `file/file_folder.go:1123,1169,1175,1179` and
  `document/document_test.go:1198,1206` (L104/C15).
