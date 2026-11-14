# Seam audit enumeration, unit E3 (2026-11-14)

Scope: the 11 non-conflicting files of `internal/service/document/` in `batch_E3.txt`. Method: `git diff -U0/-U3 db1cd5929 HEAD --
<file>` for the lab hunks (adjacent -U0 hunks with one purpose share a row), `git diff db1cd5929 origin/main -- <file>` for
upstream's change since, `codegraph callers` for every symbol a class-A move touches. "Lines" = added + removed (git -U0).
HEAD line numbers. Format and classes per `design.md`. Owner text is from `go_lab_rebase_prompt.md` (L-sections) and
`audits/vision_critical_path_20261018/d16_facts/inv_document.md` (the D16 per-hunk inventory of the same files).

Upstream changed only three of the eleven files since the merge base (small error-wrapping edits, see the per-file notes);
`document_artifact.go` and `document_parser_selection.go` (not lab-modified) also changed upstream and neither is used by a lab
hunk. No hunk below conflicts in the trial merge. Rows marked "approx" split a git hunk that interleaves two functions.

## 1. document_apply_parser_config.go (lab +39/-2 = 41 lines; upstream: none)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 28-30 | D | `ReparseRequiredDocuments` response field (fork datasets) | L38 (`TestApplyDatasetParserConfigHandlerReportsReparseRequired`) | n | - |
| 2 | 35, 41-50 | D | comment, then dispatch: `applyParserConfigRoute` and `if fork { return s.applyForkDatasetParserConfig }`; `code =`/`err =` reshape | L31 (prompt l.862), L38 | n (upstream did not touch the file) | - |
| 3 | 183-208 | A | `applyParserConfigRoute`: unlocked KB read, update-grant check, `ProfileConfig` read, returns "is fork" | L31 ("a profile is never added or removed on a live dataset"), L38 | n | move to the fork-owned `fork_apply_parser_config.go` (same package). Codegraph: sole caller `ApplyDatasetParserConfig:41`. Call site stays 1 line. |

Totals: A 1 row / 26; D 2 rows / 15.

## 2. document_crud.go (lab +71/-3 = 74; upstream: none)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 12 | D | import `forkrun` | L24 | n | - |
| 2 | 287-298 | D | `deleteDocumentFull`: `GuardForkDocuments`, defer `Release`, `Purge` (12 lines) | L24 | n | optional: the same 3-statement block sits at row 3; one fork-owned `s.purgeForkOutput(ctx, tenant, kb, docID) (release func(), err)` would make each site 4 lines |
| 3 | 352-362 | D | `RemoveDocumentKeepFile`: the same guard + purge block (11 lines) | L24 | n | as row 2 |
| 4 | 388-397 | C | `InsertDocument` signature becomes `(ctx, doc, forkOverride) (map[string]any, error)` + doc comment | L18 | a new upstream `InsertDocument` caller breaks the build (callers today: upload x3, sync insert, `convertFiles`, 4 tests; upstream added none up to f9a53a377) | - |
| 5 | 401-402, 423-425 | D | the transaction body returns through `SnapshotDocumentConfig` (one `fork_document_config` row per fork insert) | L18 (lock order document, KB, profile, config) | n | - |
| 6 | 427-453 | A | `ForkDocumentConfigs`: reads fork configs of documents for a response (`AnyForkProfile` + `DocumentConfigs`) | L18 (Gate F F14; the prompt does not name the method) | n | move to a fork-owned file in the package (`fork_snapshot.go` or `fork_document_update.go`). Codegraph: callers are the handler interface `documentServiceIface:90` and `projectForkPatchResponse` (handler/document.go:1801). No call site in this file. |
| 7 | 544-545, 559-561 | D | `deleteDocRecordWithCounters`: lock-order comment and `DeleteDocumentConfigs` in the transaction | L18 | n | - |

Totals: A 1 row / 27; C 1 row / 11; D 5 rows / 36.

## 3. document_dataset_update.go (lab +427/-106 = 533; upstream +8/-7)

Upstream changed: `permissionresponse.Normalize` message in `BatchUpdateDocumentStatus` (~58), `partial failure: %v` (x2),
`Database error (Document update): err` (~104), `database operation failed: %w` (~383), `isPresentationFile` drops
`.dps/.dpt` (~537), rename error `%w` (~570). All sit between or next to lab hunks and merged clean; no import hunk upstream.
The lab's "not supported yet" checks (rows 8) use `isPresentationFile`, so they follow upstream's narrower extension list.

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 5, 9, 16-17, 24, 27 | D | imports: `encoding/json`, `math/big` (replaces `math`), `time`, `utf8`, `forkrun`, `pyvalue` | L34, L27 | n; must be re-checked after the merge: imports leave with their rows | each import leaves with its row |
| 2 | 115-131, 150 (32) | D | `BatchUpdateDocumentStatus`: three revert sites call `revertStatusToggle`; after the text write `forkrun.SetVisionDocAvailability` with its error branch (19 lines) | L27 (fork defect F-V-2 recorded deviation, prompt l.1690) | n (upstream edited the lines just above: error texts) | - |
| 3 | 169-224 | A | `statusRevertTimeout` + `revertStatusToggle` (56 lines): restore status, text and vision availability on a failed toggle | L27 F-V-2 | n | move to a fork-owned `document_status_revert.go` (same package). Codegraph: callers `BatchUpdateDocumentStatus:116,126,147`, `updateDocumentStatusOnly` (document_parse.go). Call sites unchanged. |
| 4 | 249-254 | D | `UpdateDatasetDocument`: `dao.NewForkGuard(ErrForkDocumentPatch)` refuses a fork-profile document by name | L31, L38 (`TestForkPatchIsRefusedByName`) | n | - |
| 5 | 523-570 (65) | B | `validateDatasetDocumentUpdate` reordered to the fork's/pydantic order: explicit-null name first, `req.fieldErrors`, immutable fields, name, chunk_method (`""` refused, null passes), `enabled` null, parser_id vs visual/presentation "not supported yet"; upstream's `registry.IsValid` and `progress > 1` checks removed | L34 (lab fix of upstream Go to the contract text) | n | PR candidate in part; the fork-order part is parity, not an upstream bug |
| 6 | 595-605 | C | `validateDocumentName`: 255 bytes + fork message on the fork-profile engine (`ForkSettingsMode`), upstream's 255 characters elsewhere | L41 (operator O-a, #22020 name limits; prompt l.3003) | n | - |
| 7 | 638-823 (196) | A | `validateMetaFields` rewritten over `pyvalue.Dict`, `metaFieldScalar`, `maxRequestDepth`, `updateDocumentModelFields`, `UpdateDatasetDocumentRequest.UnmarshalJSON`, `pyInput`, `fieldErrors`, `updateDocumentMaxLength`, `maxLengthField`, `metaFieldsInput`: the fork's UpdateDocumentReq ValidationError text, field order, and json.loads-faithful Values | L34 (prompt l.2451-2465); mutation-checked in review_round6_fixes | n today; an upstream edit of `validateMetaFields`, the request struct or its decoding conflicts | move the whole block to a fork-owned `document_update_request.go` in the package (methods on `UpdateDatasetDocumentRequest` may live in any file of the package). Overlap left in this file: the two fields in `document.go` (row 4 there) and one call `req.fieldErrors(present)` in row 5. Codegraph: `fieldErrors` caller `validateDatasetDocumentUpdate:527` only; `validateMetaFields` caller `fieldErrors:827`; `ValidationValue` is also called by the handler (exported, handler/document.go) |
| 8 | 826-940 (100) | A | rename: `errRenameIndexed`, `indexedChunkProbe`, `checkRename` (qdrant probe `DocumentChunksIndexed`, fails closed), `updateDocumentNameOnly` split into check + `applyDocumentRename(..., sqlOnly)`; `sqlOnly` skips the chunk re-tokenization | L31 (`fork_rename_indexed`, prompt l.2102), L4, L17 | n (upstream changed the `%w` rename error two lines below; clean) | move `errRenameIndexed`, `indexedChunkProbe`, `checkRename` to a fork-owned file; `updateDocumentNameOnly` keeps one call, `applyDocumentRename` stays the upstream body with one `sqlOnly` condition. Codegraph: `checkRename` callers `updateDocumentNameOnly:914` and `UpdateForkDocument` (fork-owned) |
| 9 | 1045-1046 | B | `validDocumentChunkMethods` gains `audio` | L34 (prompt l.2462 "`audio` valid") | n | - |
| 10 | 1050-1103 | C | `pythonFloatRepr` and `pyRepr` (48 lines) removed; `ValidationValue` (128-char cut) added | L34 (Python repr goes through `internal/pyvalue`) | n (upstream did not touch them; no other file used them at f9a53a377) | - |

Totals file 3 (533): A 3 rows / 352 (56+196+100); B 2 rows / 68 (65+3); C 2 rows / 68 (11+57); D 3 rows / 45 (7+32+6).

## 4. document.go (lab +39/-0; upstream: none)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch |
|---|---|---|---|---|---|---|
| 1 | 21, 30, 32-33 | D | imports `encoding/json`, `forkrun`, `gorm` | L6, L32, L34 | n | - |
| 2 | 50-54 | D | struct fields `metadataLock metadataLockFunc` and `afterForkApplyPreflight func(tx *gorm.DB)` (test-only seam, nil in production) | L6; the seam is described only in `audits/.../d15_apply_parser_config_impl.md:84`, no L-section | n | the test seam could be an unexported test-file hook; see findings |
| 3 | 151-156 | D | `inputs`, `typeErrors` fields on `UpdateDatasetDocumentRequest` | L34 | n | leave with row 3.7 (struct fields cannot move to another file) |
| 4 | 246-248 | D | `IngestDocumentRequest.EnableVisionRAG json.RawMessage` | L31 (prompt l.2153) | n | - |
| 5 | 263-286 | D | `StartParseOptions`: `EnableVisionRAG`, `Admission`, `BeforePurge`, `Publish`, `AfterEnqueue` (21 lines, mostly comments) | L31, L32 (`TestStartParseHooksRunInTheirSlots`) | n | - |

Totals: D 5 rows / 39.

## 5. document_ingest.go (lab +86/-24 = 110; upstream: none)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 12 | D | import `forkrun` | L32 | n | - |
| 2 | 41-45 | D | `ingestVisionToggle` first (the fork's `_run_sync` first check) | L31 (prompt l.2153) | n | - |
| 3 | 84-92 | D | refuses a fork document without its fork row before any change when the toggle is set | L31 | n | - |
| 4 | 107-113, 115, 124-128, 132, 139, 143-178 (59) | A | `ordered`/`ingestStep` loop (toggle-only steps for completed documents, the request's order), `opts` with the toggle, and for `Delete` one guard + admission over the batch (`PrepareForkReparseWith`, `WithGuard`, refusal to `CodeDataError`) | L32 (E1), L31 | n | extract `s.prepareIngestBatch(ctx, validated, req, visionToggle) (steps, opts, ctx, release, code, err)` into the fork-owned `document_reparse.go` (where `PrepareForkReparseWith` lives); `Ingest` keeps the `range steps` loop and one `defer release()`. The restructure replaces upstream's `toStart` loop, so an upstream edit of that loop conflicts today |
| 5 | 210-223 | D | `applyForkVisionToggle` after the run branches (x2) | L31 | n | - |
| 6 | 224-241 (19) | C | delete-only path: clear first (under the parse lock), then `progress = 0`, no `continue`; `RUNNING` continue above is unchanged | L24 (a refused clear leaves the document as it was) | n | - |
| 7 | 238-243 | D | toggle after the progress write for every `run` value | L31 | n | - |

Totals: A 1 row / 59; C 1 row / 19; D 5 rows / 32.

## 6. document_metadata.go (lab +75/-78 = 153; upstream: none)

`metadata_lock.go` (lab-only, fork-owned) holds the lock and lease helpers; these hunks are the call sites in upstream's functions.
Upstream's engine files changed (OpenSearch `UpdateMetadata`) but not the `docEngine.UpdateMetadata` signature used here.

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch |
|---|---|---|---|---|---|---|
| 1 | 37-45, 64-67 (14) | C | `SetDocumentMetadata`: locks itself when the caller holds no lock; `common.SplitCombinedMetadataValues` replaces the local duplicate; refuses replacing an existing record without a held lease (`ErrMetadataLeaseLost`) | L6, L7 | n | - |
| 2 | 75-86 (12) | C | `DeleteDocumentMetadata`: lock wrapper + lease check | L6 | n | - |
| 3 | 108-117 (10) | C | `DeleteDocumentAllMetadata`: lock wrapper, no lease | L6 | n | - |
| 4 | 542-559 (22) | C | `replaceDocumentMetadata`: one lock across delete and set, lease check | L6 | n | - |
| 5 | 693-723 (46; about 8 real lines, the rest re-indent) | C | `BatchUpdateDocumentMetadatas`: re-read and patch inside `WithDocumentMetadataLock` | L6 (`TestBatchUpdateReadsAndWritesInsideTheLock`) | n | - |
| 6 | 760 (-49) | C | local `splitCombinedDocumentMetadataValues` and its regexp/helper deleted (duplicate of `common.SplitCombinedMetadataValues`, which exists in upstream at the merge base) | L7 ("the duplicate split in `document_metadata.go` ... removed") | n; if upstream re-adds a caller of the local helper it fails to compile; none at f9a53a377 | counts as deletion (E-like); kept C because the ruling is L7 |

Totals: C 6 rows / 153.

## 7. document_parse.go (lab +255/-44 = 299; upstream +1/-1)

Upstream: `updateDocumentStatusOnly`'s `errors.New("database error (Document update)")` becomes `fmt.Errorf("...: %w", err)` (line 805).
Lab hunks 1003 and 1013 sit directly above and below that line; the trial merge is clean, but re-read the merged function.

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 17 | D | import `forkrun` | L24 | n | - |
| 2 | 82-98 (9) | D | `purgeDeletedTaskState` extracted from `cleanupDocumentTask` so `resetDocumentTasks` shares it | L31 (prompt l.2740 notes `DeleteIfTerminal`) | n | - |
| 3 | 134-193 (42) | D | `StartParseDocuments` hooks: `checkForkKB` route for apply_kb, toggle write, `clearParseResults` with `reparseClear`, `Publish`, `applyForkKB`, `AfterEnqueue` | L31, L32, L38 (prompt l.2715) | n | - |
| 4 | 359-375 (11) | D | `reparseClear` type and the `clearDocumentParseResults` wrapper | L32 | n | - |
| 5 | 377-415 (46) | A | `admitForkReparse`, `admitForkReparseAs`, `admitForkDocument` (kb + tenant reads, `AdmitBudget` deadline) | L32, L31 (Gate F-g) | n | move to the fork-owned `document_reparse.go`. Codegraph: `admitForkReparse` caller `clearParseResults:447`; `admitForkReparseAs` callers `CheckReset` (fork_document_update.go:323) and `recheckWritten`; both are fork-owned already |
| 6 | 416-468 (51) | A | `clearParseResults` head replaces upstream's `cleanupDocumentTask` call: RUNNING/STOPPING refusal, `GuardForkDocuments`, admission, `beforePurge`, `Purge`, lease context | L24, L32 | n | one call `leaseCtx, release, err := s.beginForkClear(ctx, doc, tenantID, reparse)` in `document_reparse.go`; the 4-line call site stays. The RUNNING/STOPPING refusal and the loop below it apply to every document, not only fork ones (see row 7) |
| 7 | 517-568 and the first lines of 515-516 (about 82) | A | `maxTaskResetRounds`, `resetDocumentTasks`: re-read, supersede/settle, `DeleteIfTerminal`, purge cache, up to 8 rounds; replaces upstream's single settle-and-delete for every document | L31 (Gate F-g reset internals, prompt l.2171-2186), L24, L32 | n | move to `document_reparse.go`. Single-path caution: the call in `clearParseResults` is shared by fork and non-fork documents; moving the function does not narrow the behavior change. Decide in the untangle design whether non-fork documents keep upstream's `cleanupDocumentTask`. Codegraph: callers `clearParseResults`, `resetForkDocument` (fork-owned), tests |
| 8 | 509-516 (about 13) | D | `clearDocumentAndKBCountersForRerun(ctx, ...)` takes the lease context and delegates to `releaseDocumentCounters` | L31 | n | - |
| 9 | 570-608 (30) | C | `releaseDocumentCounters(tx, ...)`: upstream's transaction body extracted unchanged, shared with the fork PATCH reset (`resetForkDocument`) | L31 ("`release_reparse_counters`", prompt l.2183) | an upstream edit of the removed inline body conflicts | - |
| 10 | 1003-1022 (14) | D | `updateDocumentStatusOnly`: `previousStatus`, `revertStatusToggle` on text failure, `SetVisionDocAvailability` | L27 | adjacent to upstream's `%w` line, clean | - |

Totals: A 3 rows / 179 (46+51+82); C 1 row / 30; D 6 rows / 90 (1+9+42+11+13+14).

## 8. document_upload.go (lab +26/-13 = 39; upstream: none)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 102-103, 123, 166-167, 173, 329-330, 345 | D | `InsertDocument` returns the fork snapshot; `docToRawMap(doc, forkConfig)` (x3 routes) | L18 (`TestUploadsWriteTheForkSnapshot`) | n | - |
| 2 | 146-156 (12) | A | `UploadEmptyDocument` refuses a duplicate name (`GetByNameAndKBID` -> `CodeDataError "duplicated document name in the same dataset"`) in place of upstream's `UniqueFileName` auto-rename | D14 merge-log r1 finding 1 (`73473a870`); no L-invariant (see NONE list) | n | keep upstream's auto-rename and gate the refusal on `s.ForkSettingsMode()`, body in a fork-owned helper `emptyDocumentNameRefusal`; the call site is 3 lines. `ForkSettingsMode` already exists (fork_document_update.go:31). Note the refusal today also applies on non-fork engines |
| 3 | 413-425 (12) | D | `docToRawMap(doc, forkConfig)` answers the fork config when present | L18 (Gate F F14) | n | - |

Totals: A 1 row / 12; D 2 rows / 27.

## 9. file2document.go (lab +1/-1 = 2; upstream +5/-10)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle |
|---|---|---|---|---|---|---|
| 1 | 268 | D | `convertFiles` calls the two-return `InsertDocument` | L18 | upstream rewrote nearby error wrapping (`fmt.Errorf`, removed `ErrLinkInternal`); merged clean. HEAD has no other user of `ErrLinkInternal` (git grep over `internal`) | - |

Totals: D 1 row / 2.

## 10. sync_document.go (lab +289/-137 = 426; upstream: none)

The lab's file is a rewrite of upstream's `Upsert` flow (plan-before-purge, L32). Upstream's helper file `sync_document_lock.go` is
deleted by the lab (E2 listed it) and upstream's `acquireSyncDocumentLock`, `publishSyncDocument` and `afterSyncDocumentUpsert`
are gone from HEAD, so any upstream edit of those three functions is a modify/delete conflict; none exists at f9a53a377.
The reshape applies to every dataset, not only fork ones.

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 23, 27 | D | import move (`common`) | - | n | - |
| 2 | 57-67 (11) | D | `Upsert` resolves the connector owner first (`syncDocumentParseContext`) so a missing owner refuses before anything is staged | L32, D16 N3 | n | - |
| 3 | 89-125 (58) | A | `Upsert` body: per-document lock removed, `syncStagedObject` armed-removal defer, dispatch to the new insert/update | L32; L36 (deleted `acquireSyncDocumentLock`, review r1) | n | see row 7 |
| 4 | 126-216 (101) | A | `syncStagedObject`, `insertSyncDocument` (row without hash, location write, link, metadata, commit after enqueue), `rollbackSyncInsert` | L32 | n | see row 7 |
| 5 | 220-318 (124) | A | `updateSyncDocument` (next-row admission, `BeforePurge` NULL hash, `Publish`, `AfterEnqueue` commit, retirement) and `commitSyncDocument` (fenced on the staged key) | L32 | n | see row 7 |
| 6 | 320-414 (about 120) | A | `syncDocumentFileLocation`, `retireSyncObjects`, `isSyncStagedKey`, `stringValue`, `syncObjectNamed`, `writeSyncMetadata` (pure additions) | L32 | n | move all six to a fork-owned `sync_document_publish.go` (same package). Codegraph: `commitSyncDocument` callers `insertSyncDocument`, `updateSyncDocument`; `retireSyncObjects` caller `updateSyncDocument:289` only |
| 7 | 416-442 (about 10) | A | `ensureSyncDocumentPostWrite`: file row written from the row re-read under the parse lock | L32 | n | with row 3-5 |

Row 7 sketch for rows 3-5 (the flow): there is no clean hook, because the lab replaced upstream's function bodies. Options for the
untangle design: (a) leave as is and accept that every upstream edit of `Upsert`/`insertSyncDocument`/`updateSyncDocument` is a
conflict; (b) restore upstream's bodies and reach L32 only through the three `StartParseOptions` hooks plus the one-line owner
check, which loses the staged-key commit fence and so needs the plan reviewed again. Recommend (a) plus row 6's move.

Totals: A 5 rows / 413 (58+101+124+120+10); D 2 rows / 13.

## 11. wiki_refresh.go (lab +32/-7 = 39; upstream: none)

| # | HEAD lines | Class | What it does | Owner | Merge risk | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 37-39, 66-69 | D | doc comments name the TOC row | L28 (but see findings) | n | - |
| 2 | 79, 90 | D | `toc_kwd` added to the select, `|| isTOCRow(row)` in the skip test | L28 / commit `7c81e0145` (F-T-1) | n | - |
| 3 | 110-132 (23) | A | `isTOCRow`: non-blank `toc_kwd` string or list | commit `7c81e0145`; ledger l.151; register l.2163; contradicted by L28 l.1826-1828 | n | move to a fork-owned file (the TOC code, e.g. `document_toc_status.go`); one caller `loadAvailabilityToggleChunkIDs:90` |

Totals: A 1 row / 23; D 2 rows / 16.

## Per-class totals (unit E3)

Changed lines per file: apply 41, crud 74, dataset_update 533, document 39, ingest 110, metadata 153, parse 299, upload 39,
file2document 2, sync 426, wiki 39 = **1,755**.

| Class | Rows | Changed lines |
|---|---|---|
| A | 16 | 1,091 |
| B | 2 | 68 |
| C | 11 | 281 |
| D | 33 | 315 |
| E | 0 | 0 |

Row counts: A = apply 1 + crud 1 + update 3 + ingest 1 + parse 3 + upload 1 + sync 5 + wiki 1; D = apply 2 + crud 5 + update 3 +
document 5 + ingest 5 + parse 6 + upload 2 + file2doc 1 + sync 2 + wiki 2; C = crud 1 + update 2 + ingest 1 + metadata 6 + parse 1.
Total 62 rows, 1,755 lines. Line splits of rows 7.6-7.9 and 10.4-10.7 are approximate (+-5 lines) because a git hunk spans two
functions.

Largest class-A moves (the untangle list, by lines): sync flow and helpers 413; request validation/decoding block 196
(`document_dataset_update.go` row 7); rename guard 100; `resetDocumentTasks` ~82; `revertStatusToggle` 56; admission helpers
46; `clearParseResults` head 51; ingest batch 59; `applyParserConfigRoute` 26; `ForkDocumentConfigs` 27; `isTOCRow` 23;
empty-document duplicate refusal 12.

## NONE-invariant list

1. `document_upload.go` `UploadEmptyDocument` duplicate-name refusal (row 8.2): only the D14 merge log and review r1 name it; no
   L-section lists the behavior, its pin `TestUploadEmptyDocument_CreatesVirtualDocumentAndFileLink`, or the dependence on
   `DocumentDAO.GetByNameAndKBID` (only the DAO location is in L36).
2. `wiki_refresh.go` `isTOCRow` and the toggle skip (rows 11.1-11.3): L28 says the opposite (see finding 1), so no invariant
   covers the code as it is.
3. `document.go` `afterForkApplyPreflight` (row 4.2): documented only in `d15_apply_parser_config_impl.md`.
4. `ForkDocumentConfigs` (row 2.6): L18 describes the snapshot write, not this read helper; it is reached only from the handler.
5. Weak, listed for completeness: `document_dataset_update.go` row 9 (`audio` in the chunk-method set) is named in L34 text but not
   in any anchor/pin list.

## Findings beyond the table

1. **L28 is stale against the code.** `go_lab_rebase_prompt.md` l.1826-1828 says the status toggle writes `available_int` on
   every non-compiled row, so a disable and re-enable "leave the TOC row at 1: fork defect F-T-1, mirrored". Commit
   `7c81e0145` and the ledger (go_migration_execution.md l.151) say the lab now skips a non-blank `toc_kwd` row
   (`isTOCRow`; pin file `document_toc_status_test.go`). One of the two must change; the code is the newer
   decision. After the next upstream merge the invariant is the only thing telling a resolver which is right.
2. **L36 vs L34 contradiction.** L36 (prompt l.2570-2572) says "the lab's pydantic-format value checks on the upstream PATCH
   route are gone with upstream's flat validator"; L34 (l.2451-2465) and the code (`UnmarshalJSON`, `fieldErrors`,
   `validateMetaFields`, 196 lines) still carry them and L34's pins still apply. L36's sentence is stale or means a narrower set.
3. **Extra DB reads on non-fork paths** (all cheap, each one a round trip upstream does not make): `GuardForkDocuments` reads the
   fork profile on every document delete, `RemoveDocumentKeepFile` and re-parse clear (`forkrun/purge.go:335`);
   `InsertDocument` runs `SnapshotDocumentConfig` (profile read) per upload; `ApplyDatasetParserConfig` does an unlocked KB read,
   a grant check and a profile read before upstream's own locked read and grant check (document_apply_parser_config.go:183-208);
   `checkForkKB` per `apply_kb` parse; `UpdateDatasetDocument` runs `NewForkGuard` per PATCH; `ForkDocumentConfigs` reads
   `AnyForkProfile` per list/patch response. A single `forkProfileKnown(kbID)` cache is not proposed here; it is the untangle
   design's decision.
4. **Engine name in an upstream file**: `checkRename` compares `s.docEngine.GetType() == "qdrant"` (document_dataset_update.go,
   row 3.8). The rest of the seam goes through the `indexedChunkProbe` interface; this is the one string comparison in the unit.
5. **Behavior change for all datasets, not gated on fork**: `resetDocumentTasks` (row 7.7), the RUNNING/STOPPING refusal in
   `clearParseResults` (row 7.6), the delete-only reorder (row 5.6), the sync flow (section 10), the empty-document duplicate
   refusal (row 8.2), and the request-validation text (3.5, 3.7) apply to every engine. This is by design (AGENTS.md one path)
   but it is the reason rows 3.5, 3.7, 7.7 and 10.3-10.5 cannot be moved behind a one-line hook without a second path.
6. **Merge-risk watch list (nothing conflicts today)**: a new upstream caller of `InsertDocument` or `docToRawMap` fails the
   build (4.4, 8.1); an upstream edit of `Upsert`, `insertSyncDocument`, `updateSyncDocument` is modify/delete against the
   lab rewrite; an upstream edit of `clearDocumentAndKBCountersForRerun`'s old body conflicts with the extracted
   `releaseDocumentCounters` (7.9). `file2document.go`: upstream removed `ErrLinkInternal`; HEAD has no other user of it.
7. `afterForkApplyPreflight` is a test-only func field on the production `DocumentService` struct (row 4.2).
8. The `BatchUpdateDocumentMetadatas` hunk (6.5) is 46 changed lines of which about 8 are real; the rest is re-indentation from
   the lock closure, which also inflates every future upstream diff of that loop.
9. Upstream's `partial failure: %v` now embeds the per-document result map in the returned error text in
   `BatchUpdateDocumentStatus`; the lab's revert messages (3.2) land in that map. Handler tests that assert the old
   `"partial failure"` text are in other units, but the merged text changes what the lab's F-V-2 pins see.

## Impact checked

Commands run (read-only):

- `codegraph callers ForkDocumentConfigs | admitForkReparse | admitForkReparseAs | admitForkDocument | resetDocumentTasks |
  revertStatusToggle | checkRename | applyParserConfigRoute | isTOCRow | releaseDocumentCounters | purgeDeletedTaskState |
  commitSyncDocument | retireSyncObjects | fieldErrors | validateMetaFields | ValidationValue | InsertDocument | docToRawMap |
  StartParseDocuments | clearParseResults`
- `git grep -n <symbol> origin/main -- internal` and `HEAD` for `pyRepr`, `pythonFloatRepr`, `splitCombinedDocumentMetadataValues`,
  `acquireSyncDocumentLock`, `afterSyncDocumentUpsert`, `publishSyncDocument`, `ErrLinkInternal`, `UniqueFileName`,
  `SplitCombinedMetadataValues`, `purgeTaskState`, `DeleteMany` (upstream's new kvrocks `DeleteMany` is not used by this
  package).
- `git diff db1cd5929 origin/main` counted for 20 symbols the lab hunks call (`PrepareDocumentTaskForCleanup`,
  `DeleteIfTerminal`, `cleanupDocumentTask`, `lockDocumentParse`, `syncDocumentParseContext`, `IsRunningOrStopping`,
  `resolveDocumentParser`, `newDatasetDocument`, `StartParseDocuments`, `InsertDocument`, ...): none changed upstream; only
  `UpdateMetadata`/`UpdateChunks` (new OpenSearch engine, signatures unchanged) and `IsNavigationRow` (one new caller) moved.
- Upstream's changes to `document_artifact.go`, `document_parser_selection.go` (presentation by file type), `kvrocks/redis.go`,
  `common/*` read for dependence from these rows: none.
