# U3 layer 4, round 1 (enumerate only; implementer, saved by the lead)

**Outcome.** Every `./internal/service/...` package was compiled, tests included, under no tag, `integration`, `manual`
and `e2e` (`-run '^$' -gcflags=-e`). `chunk`, `dataset`, `document` and `file` fail; the other 11 build under every
tag. No worktree file changed: index tree `56df6f025`, `git diff --quiet` rc 0.
- A read-only probe overlay (`u3-work/l4/probe/`, mounts in `u3-work/l4/probe_mounts.txt`) unblocked the production
  errors so the test-file errors became visible: `search.go:303` duplicate `var err`; `document_metadata.go:640` →
  `common.SplitCombinedMetadataValues`; `document_upload.go:204` and `sync_document.go:383` → `storage.RemoveBlob`;
  `document_upload.go:445` `UserID: ""` (placeholder only, not the C12 fix).
- `chunk` fails only through its import of `service/document`.

## Runs (logs in `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l4/`)
| Run | Log | rc | Result |
|---|---|---|---|
| no tag, raw | `c1_notag.log` | 1 | the lead's 13 error lines; FAIL chunk, dataset, document, file; 11 `ok` |
| no tag + probe | `c2_notag_probe.log` | 1 | the full test-file error list |
| `integration` + probe | `c3_integration_probe.log` | 1 | as no tag, plus `fork_add_file_lock_mysql_integration_test.go:157`, `fork_apply_mysql_integration_test.go:99` |
| `manual` + probe | `c3_manual_probe.log` | 1 | identical to no tag |
| `e2e` + probe | `c3_e2e_probe.log` | 1 | identical to no tag |

## Error → item map
| Error | Item |
|---|---|
| `dataset/search.go:303` `err` redeclared | merge break (L-SRCH) |
| `document_metadata.go:640` | C13 |
| `document_upload.go:204`, `sync_document.go:383` `removeObjectBestEffort` | C14 |
| `document_upload.go:445` `ownerUserID` | C12 |
| `file_commit_authorization_test.go:22` `newPageCommitTestDB` | C46 |
| `file_delete_test.go:95` `failingObjectCheckStorage` | C10 tail (the merge dropped HEAD's type) |
| `file_delete_toctou_test.go:60,78,96,110` `removeFileObject` | C15 |
| `file_move_unique_test.go:39,112,171` `ObjExist` | C15 |
| `chunk_image_restore_test.go:141,159,294,336` | C26 |
| `chunk_image_restore_test.go:399`, `dataset/fork_vision_converge_test.go:79`, `document/file2document_copy_test.go:1198` `InitLogger` as a value | merge break (L-LOG): the tag dropped `InitLogger`'s error return |
| `dataset/crud_delete_projection_test.go:109,125,152` | C38 |
| `dataset/crud_delete_test.go:353` `ObjExist` | C15 |
| `dataset/list_test.go:389,436` `ListDatasets` arguments | merge break (L-LIST): the tag's order `(…, ownerIDs, accessUserID, parserID, ids)` |
| `add_file_from_kb_lock_test.go:29`, `fork_add_file_lock_mysql_integration_test.go:157` | 4b old signature (C12 owner argument) |
| `cleanup_file_key_test.go:40` | C39 |
| 2-arg `ApplyDatasetParserConfig`: `document_apply_parser_config_test.go:272` (new), `fork_apply_parser_config_test.go:73,469,506`, `forkmode_off_test.go:96`, `fork_apply_mysql_integration_test.go:99` | 4b old signature (6 sites, not 5) |
| `fork_snapshot_test.go:198` `deleteDocRecordWithCounters` | 4b old signature |

## Work list
| ITEM | SOURCE | FILES | FIX | PIN / MUTANT | RULING |
|---|---|---|---|---|---|
| L-SRCH | compile | `dataset/search.go:303` | drop the second `var err error` | none | — |
| L-LOG | compile; tag `logger.go:156` | 3 test files | call `common.InitLogger(...)` without the err wrapper | none | — |
| L-LIST | compile | `dataset/list_test.go:389,436` | the tag's argument order | existing tests | — |
| C9 | u2_done | `file/file_folder.go` | confirmed at compile: no `moveEntryRecursive`, no `Storage.Move`, no production `ObjExist` | — | — |
| C45 | PLAN §1 DB | `nlp/query_builder.go:79-80,113-114`, test `:33-34,386-387` | revert `^2/^2` → `^10/^5` | `query_builder_test`; mutant `title_tks^2` | — |
| C38 | PLAN C38 + DX | `dataset/crud_delete_projection_test.go` | retarget to `deleteDataset(ctx, kb)` (`crud.go:574`); keep the projection (`:602`) and the document→`ingestion_task` same-tx lock order (`:749,:764`); `ObjExist` → `objectPresent` | mutants: `SELECT *`; task lock outside the tx | — |
| C15-ds | C15 | `dataset/crud_delete_test.go:353` | `objectPresent(t, store, …)` (`:167`) | existing | — |
| P1-P3 | 4a; `res_G2a.md:160` | `dataset/crud_delete_test.go` (+ MySQL for P3) | P1 fork + RUNNING + lease busy → refused; P2 fork + lease free + stale RUNNING → deleted without the stop wait; P3 (MySQL) `insertEventOnDB` racing the delete: no deadlock, no log row | one mutant each | — |
| C26 | C26; `res_G3.md:142,146,152` | `chunk/chunk_image_restore_test.go` | retarget to the 3-result `storeChunkImage`; the tag's derive hooks; keep P-C1e | 3 mutants | — |
| chunk 1132 | 4a | `chunk/chunk_test.go:1132` | flip to expect the old-key removal | skip-removal mutant | — |
| DC | §1 DC, 4a | `chunk/chunk.go:1494,1949,2043` + new test | refused at the 3 sites before store/derive; old key removed only when it differs; fork-on fixtures need `ForkDatasetProfile` | one mutant per site + `oldKey==newKey` | — |
| markWikiDirty | U1/4a | `chunk/chunk.go` | closed at compile: all call sites take 6 arguments | — | — |
| C14 | C14 | `document_upload.go:204`, `sync_document.go:383` | → `storage.RemoveBlob` | none | — |
| C13-a | C13 | `document_metadata.go:640` | → `common.SplitCombinedMetadataValues` | none | — |
| C13-b | C13; L6 twin; P-L6b | `patchDocumentMetadata` (:711) | lease check before the first write → `ErrMetadataLeaseLost` | P-L6b `TestBatchMetadataUpdateWritesNothingAfterALostLease` (9 cells; check red first); mutant drop the check | Q1 |
| D-c | 4b | `document_metadata.go:927-929` | code done; pin | lease refusal → `failed`, `CodeServerError`; mutant skip `failed++` | — |
| C12-a | C12 | `document_upload.go:431,445` (+ `:230`, `:413`) | `kbFileRows(…, ownerUserID)`; `addFileFromKB` passes its owner, `copyDocumentToDataset` passes `kbFolder.UserID` | assert `File.UserID` on both writers; mutant `""` | — |
| C12-b | C12, DK, Must-keep 2 | `document_upload.go:396-410` | `dao.DB.Transaction { LockParentFolder → Updates on tx }` | Must-keep 2 service half; mutant drop the lock; P-M2b MySQL | — |
| DK | §1 DK | `ensureKBFolder` :309-336, `newAFileFromKB` :347-370 | not applied: the owner update runs on the KB-locked tx (as the tag). Return the pending owner change; apply it in its own tx after commit | pin: no folder owner update inside the tx holding the KB `FOR UPDATE` (callback probe); mutant apply inside | Q2 |
| old sigs | 4b | the 3 + 6 sites above | add the owner argument / `nil` defaults; `deleteDocRecordWithCounters(…, false)` with `_, err` | existing pins | — |
| DA | §1 DA | `document_crud.go:678` | code done; pin | mapping delete before document, then KB, then fork config; mutant reorder | — |
| DS | §1 DS | `sync_document.go` `ensureSyncDocumentPostWrite` | code done (C30 done, never re-apply); pin | re-align under `lockDocumentParse`; mutant after unlock | — |
| sync-version | 4b | `sync_document.go` | code done; pin | version on Added; mutant skip | — |
| docToRawMap | §2 | `document_upload.go:303` | code done; pin | fork keys in the upload response; mutant `nil` | — |
| C21 / D-e | C21 | `document_parse.go:496`, `sync_document.go:279` | one `cleanupPreviewArtifacts` in `clearParseResults` already; D-e matches the tag (`v1.1.0 sync_document.go:225`) | C21 pin (hook counter); mutant second call | Q6 |
| C39 | C39; `res_G2b.md` | `cleanup_file_key_test.go:40` | `deleteDocRecordWithCounters(…, true)` + `cleanupDocumentFiles(…)`; cell 3 asserts "object kept" only | mutant drop `LocationNamedInKB` | — |
| L34 | §1 L34 | `document_dataset_update.go:893,1212-1218` + test | delete `validDocumentChunkMethods`; the tag's `registry.IsValid` | the tag's rows | Q3 |
| stale-search | U1 item | `document_metadata.go:176-200` | inferred (not run): HEAD's "author kept when `SearchMetadata` is stale" no longer holds | — | Q7 |
| C46 | §1 D1 | `file/file_commit_page_test.go` (deleted) | restore byte-identical from `72032afa8` | existing D1 tests | — |
| C10 tail | C10 keep-lab | `file/file_delete_test.go` | restore HEAD's `failingObjectCheckStorage` (+ `context` import) | `TestDeleteFolderKeepsTheObjectWhenItsReleaseFails` | — |
| C15-toctou | C15 | `file/file_delete_toctou_test.go` (tag) | pins the tag's `removeFileObject`, not taken (C10 lab `releaseDeletion`, D1-D11) | — | Q4 |
| C15-move | C15 | `file/file_move_unique_test.go` (tag) | asserts ≤2 probes; the lab's `folderObjectKey` probes once per attempt up to 1000 | — | Q4 |

## Questions (as asked)
- **Q1** C13-b form: one `documentMetadataExists` read under the lock, then `exists && !replacementLeaseValid`
  before any write (HEAD: deletes unconditional, sets `exists && !lease`)? Or an unconditional check?
- **Q2** DK: (a) does the own transaction also cover the `.knowledgebase` root normalisation (`ownerUserID == ""`,
  :347-358)? (b) is `dao/file.go:629` (`newAFileFromDataset` owner update) DK's DAO twin (layer 2)?
- **Q3** L34: take all four test hunks to the tag's form (`:156` visual/presentation order, `:194-198` `naive`
  target, `:298` rows, `:420` message), or only `:298`/`:420`?
- **Q4** C15: `git rm` `file_delete_toctou_test.go`? `file_move_unique_test.go`: `git rm`, or keep "free name → 1
  probe" and "long name within the limit" retargeted to `ObjectExists`?
- **Q6** D-e: close with no code change?
- **Q7** stale-search: accept the tag's wholesale replace (U14 record), or restore (by-id read or merge write)?

## Proposed split (accepted)
`chunk` imports `service/document`, so round 2 also takes document's three mechanical production fixes.
- **Round 2 (`u3-l4a`):** dataset (L-SRCH, L-LOG, L-LIST, C38, C15-ds, P1-P3); nlp (C45); chunk (C26, L-LOG, 1132,
  DC, fixtures); document production unblockers C14, C13-a, C12-a. Gate: `service/{dataset,nlp,chunk,datasetartifact}`
  green, document production compiles.
- **Round 3 (`u3-l4`):** document (C12-b, DK, C13-b, D-c, old sigs, DA/DS/sync-version/docToRawMap, C21, C39, L34,
  stale-search, L-LOG); file (C46, C10 tail, C15); the MySQL runs.

## Outside layer 4
RV-4's fork PATCH pin (layer 5, `handler/document.go` early return); DR (layer 5); C1, C23 handler half, C42 (layer 5).

## Impact checked (grep on the worktree; see the index finding)
- `patchDocumentMetadata` ← `BatchUpdateDocumentMetadatas` (:891) ← `handler/document.go:2079` (routes :2029/:2036).
  The only writer the C13-b guard reaches.
- `writeDocumentMetadataStore` ← `patchDocumentMetadata` (:754), `writeDocumentMetadataSnapshot` (:675, ←
  `replaceDocumentMetadata`, already lease-checked).
- `kbFileRows` ← `addFileFromKB` (:413), `copyDocumentToDataset` (:230).
- `addFileFromKB` ← `UploadLocalDocuments` :124, `UploadEmptyDocument` :296, `UploadWebDocument` :525,
  `sync_document.go:174,483` + 2 tests: the writers the C12-b `LockParentFolder` guard reaches (mapped branch only);
  a gone folder fails with `ErrParentFolderGone`, as the DAO half.
- `ensureKBFolder` ← `document_upload.go:53,172,284,470`, `sync_document.go:145,479`, `linked_file_repair.go:788`.
- `newAFileFromKB` ← `ensureKBFolder` only. `copyDocumentToDataset` ← `document_upload.go:156`, `file2document.go:440`.
- `retireSyncObjects` ← `sync_document.go:308,354`. `validateDatasetDocumentUpdate` ← `UpdateDatasetDocument` (:277).
- `NewQueryBuilder`/`InitQueryBuilder` (C45): ~66 test callers + `service/memory.go:1551`; the revert restores HEAD's
  boosts for memory search too. `esoscommon/chunkfuncs.go:73`, `qdrant/chunkstore_search_test.go:36` already `^10/^5`.

## Finding: the worktree CodeGraph index looked stale
`patchDocumentMetadata` at `:729` with 3 calls, `kbFileRows` at `:455`; `storeChunkImage`, `cleanupFileReferences`
"not found", although the lead re-ran `codegraph init` this session. Callers above come from `/usr/bin/grep`.

## Lead rulings (2026-12-08)
- **Q1: the implementer's proposal,** provided P-L6b's 9 cells (written on HEAD in U0) pass unmodified. If a cell
  separates the two forms, follow HEAD's split (key delete unconditional, set `exists && !lease`). Ground: PLAN §2 L6
  twin "refuses a replacement without a lease"; P-L6b is the pin of record.
- **Q2a: both folder-row updates leave the knowledgebase transaction** (the root normalisation and the dataset-folder
  owner). HEAD's `ensureKBFolder` had neither; both are tag-new folder-row writes under the KB `FOR UPDATE`, which is
  the lock order Astra A5 rejected. Apply the pending changes in one transaction after the KB transaction commits.
- **Q2b: not DK's twin, no change.** `InitDatasetDocs`' only caller (`service/file/file_folder.go:179`) passes
  `dao.DB`; no knowledgebase lock is held around `newAFileFromDataset`.
- **Q3: three hunks take the tag's form, `:156` stays lab.** `:194-198`, `:298` and `:420` are the vocabulary and its
  message: move the check to the tag's site and text (`unknown builtin parser_id: X`) and delete
  `validDocumentChunkMethods`. The visual/presentation "not supported yet" check (`:647`, `:665`) is HEAD's own check,
  not L34's vocabulary, and is not in the ruling: it stays and keeps answering first. Record for U14: RV-4's "the
  tag's test passes unmodified" holds except `:156`.
- **Q4: `git rm` `file_delete_toctou_test.go`** (it pins the tag's `removeFileObject`, which the merge did not take;
  D1-D11 cover the lab form). **`file_move_unique_test.go`: keep the two cells, retargeted to `ObjectExists`** ("free
  name → 1 probe"; "long name within `StorageKeyMaxBytes`", if no lab pin covers the move), drop the rest.
- **Q6: D-e closes with no code change.** Both calls exist at the tag. Pin C21 in the clear path.
- **Q7: measure first.** Port HEAD's `TestBatchUpdateDocumentMetadatasDoesNotReplaceWhenCurrentSearchIsStale` against
  the merged code (round 3). Green: keep it as the pin. Red: stop the item and report the failing output with the
  by-id-read option's engine reach; the lead rules then.
- **Split:** accepted as proposed.
- **CodeGraph:** the lead rebuilds the worktree index before round 3.
