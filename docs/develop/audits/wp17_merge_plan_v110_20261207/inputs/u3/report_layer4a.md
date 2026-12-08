# U3 layer 4, round 2 (the u3-l4a set; implementer, saved by the lead)

**Outcome.** `service/{dataset,nlp,chunk,datasetartifact}` green under package-scoped `--test`. Document production
code compiles under no tag, `integration`, `manual` and `e2e`; its remaining errors are test files (round 3: 10, or 12
under `integration`). 19 paths staged by name; index tree `7363187bb` (from `56df6f025`).

## Work list status
| Item | Status |
|---|---|
| L-SRCH | done: `search.go` duplicate `var err error` removed |
| L-LOG | done: `fork_vision_converge_test.go:79`; chunk inside the C26 rewrite |
| L-LIST | done: `list_test.go:389,436`, the tag's argument order |
| C38 | done: `crud_delete_projection_test.go` → `deleteDataset(ctx, kb)`; projection + same-tx task lock asserted |
| C15-ds | done: `crud_delete_test.go:353` → `objectPresent` |
| P1, P2 | done: new `crud_delete_fork_task_test.go` |
| P3 | done: new `crud_delete_event_writer_mysql_integration_test.go` (MySQL tier) |
| C45 | done: `^10`/`^5` in `query_builder.go` + test; `git diff 72032afa8 -- query_builder.go` empty |
| C26 | done: `chunk_image_restore_test.go` rewritten (3-result `storeChunkImage`, the tag's derive hooks, P-C1e kept) |
| 1132 flip | done: `TestUpdateChunkRemoveModeClearsImageAndRemovesTheOldObject` |
| DC | done: new `chunk_fork_write_test.go`; `setupChunkTestDB` migrates `ForkDatasetProfile` |
| C14 | done: `document_upload.go:204`, `sync_document.go:383` → `storage.RemoveBlob` |
| C13-a | done: `document_metadata.go:640` → `common.SplitCombinedMetadataValues` |
| C12-a | done: `kbFileRows(..., ownerUserID)`; `:230` passes `kbFolder.UserID`, `:413` `ownerUserID`; pin `kb_file_owner_test.go` (overlay run only, F4) |

## Findings
- **F1 (merge break, fixed, staged): DX lock order in `deleteDataset`.** The merged DX resolution put the tag's
  `ingestion_task` FOR UPDATE + deletes between the lab's document locking read and the documents delete:
  `document → ingestion_task → document`, against the L18 rank. Latent since U2, because
  `TestDeleteDatasetFollowsTheLockOrder` did not compile. Fix: the documents delete moves before the task lock
  (`crud.go:758-782`); the expectation at `crud_delete_lockorder_test.go:71-75` is the corrected order. Mutant
  LO-old-order (the merged order) is killed.
- **F2 (D4 behaviour change, test updated):** `TestUpdateForkDatasetMergesUnderTheDatasetLock` now sees
  `[knowledgebase fork_dataset_profile]`, was `[knowledgebase knowledgebase user_tenant fork_dataset_profile]`. Upstream
  `6a449a876` removed the permission checker's row locks.
- **F3 (coverage gap):** mutant C45-init (`InitQueryBuilder` `title_tks^2`) survives; no test reads the global
  builder's fields. No pin, because one would change the `sync.Once` global that `retrieval_test.go` relies on.
- **F4:** the C12-a pin ran only under read-only overlays (`u3-work/l4/c12probe/`), because the document test package
  does not compile yet. Round 3 re-runs `TestDatasetDocumentFileCarriesTheFolderOwner` without them.
- **F5 (side note):** a `kbFileRows` row written with an empty owner ends with `user_id = "tenant-1"` through some
  fallback (not investigated). The pin asserts the folder owner, so the mutants still bite.
- **Open:** R4's EXPLAIN on lab MySQL (`PLAN.md:272`) is not addressed by this round.

## Pins (`--- PASS`, `u3-work/l4/r2_t3.log`)
- Dataset: `TestDeleteForkDatasetWithALiveRunWritesNothing`, `TestDeleteForkDatasetRemovesAStaleRunningTaskWithoutWaiting`,
  `TestDeleteDatasetFollowsTheLockOrder`, `TestDeleteDatasetProjectsDocumentColumns`,
  `TestUpdateForkDatasetMergesUnderTheDatasetLock`, `TestListDatasetsAddsTheForkKeys`.
- NLP: `TestNewQueryBuilder`, `TestQueryBuilder_Paragraph`.
- DC: `TestChunkWritesRefuseForkProfileDatasets` (7 subtests: PrecheckAddChunk_fork, AddChunk_fork,
  PrecheckUpdateChunk_fork, UpdateChunk_fork, UpdateChunk_upstream, AddChunk_upstream, profile_read_fails).
- C26: `TestAddChunkFailureRestoresTheImageObject` (A1-A3), `TestAddChunkKeepsTheImageOnceInserted` (A4, A7),
  `TestAddChunkWithoutImageLeavesStorageAlone`, `TestAddChunkAnswersTheInsertErrorWhenTheRestoreFails`,
  `TestAddChunkRestoresAfterTheRequestContextEnds`, `TestStoreChunkImageFailsWhenThePriorObjectCannotBeRead`,
  `TestStoreChunkImageFailsWhenTheProbeFails` (5), `TestAddChunkRestoreRemovesWithoutProbing` (2),
  `TestUpdateChunkRefusalRestoresTheImageObject` (U1-U5), `TestUpdateChunkKeepsTheObjectWhenTheKeyIsUnchanged`,
  `TestUpdateChunkAnswersTheUpdateErrorWhenTheRestoreFails`, `TestUpdateChunkRestoresAfterTheRequestContextEnds`.
- P3 (MySQL, `r2_p3b.log`): `TestDatasetDeleteRacingAnEventWriterLeavesNoLogOnMySQL`.
- C12-a (overlays, `r2_c12.log`): `TestDatasetDocumentFileCarriesTheFolderOwner` (2 cells),
  `TestAddFileFromKBRequiresTheDatasetFolder`.

## Mutants (verdicts from `u3-work/l4/mut/<id>/run.log`)
| Mutant | Change | Verdict |
|---|---|---|
| C45-new | `NewQueryBuilder` `title_tks^2` | killed |
| C45-init | `InitQueryBuilder` `title_tks^2` | **survived** (F3) |
| C38-select | drop `Select("id","name","location")` | killed |
| C38-tasklock | drop the task FOR UPDATE | killed (also LockOrder) |
| LO-old-order | the merged order | killed |
| P1-stopphase | stop phase for fork datasets | killed (P1; P2 `delete took 2.01s`) |
| P2-notaskdelete | skip the task delete | killed |
| P3-outoftx (MySQL) | task lock + deletes on `dao.DB` | killed (`:136`, `:142`) |
| DC-update / DC-precheckadd / DC-precheckupdate | drop the refusal at `:1494` / `:1949` / `:2043` | killed |
| DC-code | `forkChunkWriteCode` always `CodeDataError` | killed |
| DC-samekey | remove when the key is unchanged | killed |
| F1132-noremove | skip the old-key removal | killed |
| C26-addrestore2 / C26-updrestore2 | `if false && !inserted` / `!updated` | killed |
| C26-existed | ignore `existed` | killed |
| C12-rows-empty / C12-copy-empty / C12-add-empty | `UserID: ""` / `:230` `""` / `:413` `""` | killed (cell-separated) |

## Impact checked (grep; the CodeGraph index was stale during the round)
`kbFileRows` ← `addFileFromKB` (:413), `copyDocumentToDataset` (:230); `addFileFromKB` ← `document_upload.go:124,296,525`,
`sync_document.go:174,483`; `copyDocumentToDataset` ← `file2document.go:440`; `retireSyncObjects` ←
`sync_document.go:308,354`; `deleteDataset` ← `DeleteDatasets` only; task-lock readers: `insertEventOnDB`
(`ingestion_task_service.go:1630,1649`, task row only); `refuseForkChunkWrite` ← `chunk.go:1494,1949,2043` (AddChunk via
`:2120`); `NewQueryBuilder`/`InitQueryBuilder` ← `nlp`, `memory.go:1551`.

## Lead check and rulings (2026-12-08)
- `git diff` empty; status shows only `?? .codegraph/`; index tree `7363187bb`; 19 files against `u3-l3`.
- **F1: (a), keep the reorder.** I read the hunk: the documents delete moves, unchanged, ahead of the task block in
  the same transaction, after the document locking read. The task select does not depend on the document rows. It
  restores the L18 rank and the same-transaction property DX asked for.
- **F2: accepted, it is D4.** The permission row locks were upstream's (present at the merge base `db1cd5929`,
  removed by `6a449a876`). PLAN §1 D4 takes `NewDatabaseChecker` and keeps only the dataset-row lock (astra A6).
- **F3: accepted as a recorded gap.** The value equals HEAD's by diff.
- **F4: round 3 runs the C12-a pin without overlays. F5: round 3 names the fallback** (one read, no fix unless it
  breaks a pin).
- **Re-run:** `wp17run.sh test` over `service/dataset/...`, `nlp/...`, `chunk/...`, `datasetartifact/...` and
  `service/` with `-v`: rc 0, five `ok`, 4222 `--- PASS`, 0 `--- FAIL` (`u3-work/l4/lead_r2_check.log`).
- **gofmt:** the 19 staged `.go` blobs, checked with the toolchain's `gofmt -l`: none unformatted.
- **Snapshot:** `refs/wp17/u3-l4a` = `09ee1779b` (tree `7363187bb`, parents `72032afa8` and `v1.1.0`).
