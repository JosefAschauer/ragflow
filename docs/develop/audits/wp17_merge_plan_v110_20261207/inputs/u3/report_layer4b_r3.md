# U3 layer 4, round 3 (document + file; implementer, saved by the lead): stopped before the gate

**Outcome.** Stopped at a clean staged point on a scope finding. The `service/document` test package compiles for
the first time since the merge and shows 33 `--- FAIL` lines across `document` and `file` (`u3-work/l4/r3/t1.log`), most
of them not caused by a round-3 item. Index tree `f045c0b8f`; `git diff` empty; 17 changed `.go` files gofmt-clean.
No mutants, no MySQL runs.

## F-R3-1: latent failures in the document and file tests (block the gate)
- **A. Missing identity → 401 / "permission: access denied" / "Permission check failed".** The tag's permission path
  (D4/D8) refuses a bare `t.Context()`. Evidence: `fork_batch_metadata_lease_test.go:56`, `stale_search_metadata_test.go:46`,
  `metadata_lock_test.go:217`, `document_test.go:5837,5945,6103`, `forkmode_off_test.go:75,253`,
  `document_reparse_test.go:893,909`, `sync_document_test.go:1414`. Tests: `TestBatchMetadataUpdateWritesNothingAfterALostLease`,
  `TestBatchUpdateReadsAndWritesInsideTheLock`, `TestBatchUpdateDocumentMetadatasDoesNotReplaceWhenCurrentSearchIsStale`,
  `TestFileDeleteRefusesALiveForkRunBeforeTheSourceGoes`, `TestFileAndFolderDeleteRemoveForkDocumentsUnderOneGuard`,
  `TestFileDeleteFenceRefusalKeepsTheObjectThenTheRetryConverges`, `TestFileAndFolderDeleteOffForkModeTakeNoLease`,
  `TestForkPatchIsRefusedByName`, `TestUpstreamPatchNeverAdmits`, `TestUpstreamPatchOffForkModeIsNotRefused`,
  `TestSyncDocumentReenqueuesParseWithConnectorOwner`.
- **B. SQLite AutoMigrate of `user` fails** (`no such column: status / is_superuser / is_authenticated / is_anonymous`
  creating `idx_user_status`): `document_test.go:3401`, `document_dataset_update_r7_test.go:47,116,160`,
  `fork_document_update_test.go:346`, `ingest_vision_toggle_test.go:25`, `metadata_lock_test.go:239`.
- **C. Metadata list type:** `document_metadata_test.go:57` stores `[]string`, the test wants `[]interface{}`
  (`TestBatchUpdateDocumentMetadatasDeleteScalarAndAddList`, 3 cells).
- **D. Other:** `existence_probe_test.go:454` (`replaceDocumentMetadata = <nil>, want the lookup error`);
  `fork_document_update_test.go:547` `TestForkPatchRenameOnQdrant/indexed_after_the_probe` (extra qdrant requests).
- **E. Caused by this round:** `document_dataset_update_r7_test.go:48` (F-R3-3); `file_move_unique_test.go:97` (F-R3-4).

## F-R3-2: P-L6b is vacuous right now
Q1's form is applied in `patchDocumentMetadata` (one `documentMetadataExists` read, then `exists &&
!replacementLeaseValid` → `ErrMetadataLeaseLost` before any write). The 6 refusal cells pass and the 3 "lease held"
controls fail with 401 (category A), so the refusal cells would pass without the check. D-c pin and the C13-b mutant
not run.

## F-R3-3: L34 meets the lab-only `document_dataset_update_r7_test.go`
Q3 applied: the check is at the tag's site and text after the visual/presentation check; `validDocumentChunkMethods`
and its `fieldErrors` case are deleted; `git diff v1.1.0` on `document_dataset_update_test.go` shows only `:156`.
`TestUpdateDatasetDocumentFieldErrorsAreTheForks` and `…JoinTheFieldErrors` still expect the fork's
`` `chunk_method` X doesn't exist `` field-error lines.

## F-R3-4: the "free name → 1 probe" cell
The retargeted `TestMoveFilesKeepsOriginalNameWhenFree` sees 2 `ObjectExists` calls; the only call site is
`folderObjectKey` (`file_folder.go:924`), so the lab `MoveFiles` reaches it twice. Not traced. The long-name cell passes.

## Work list status (staged)
| Item | Status |
|---|---|
| C12-b | done: mapped branch in `dao.DB.Transaction { LockParentFolder(kbFolderID) → Updates on tx }`; pin/mutant open |
| DK (Q2a) | done: `newAFileFromKB` returns `(*File, *folderRowChange, error)` and writes no existing row; `ensureKBFolder` applies the root-normalisation and owner changes in one transaction after the KB transaction commits; pin/mutant open |
| C13-b | applied; pin open (F-R3-2) |
| D-c | not started |
| old signatures | done (owner `"tenant-1"` at the 2 lock tests; `nil` at the 6 `ApplyDatasetParserConfig` sites; `fork_snapshot_test.go:198` `_, err … false`) |
| C39 | done: `deleteDocRecordWithCounters(…, true)` + `cleanupDocumentFiles(…)`; `TestCleanupDocumentFiles*` pass; mutant open |
| L34 | production + tag test hunks done; r7 file open (F-R3-3) |
| Q7 | HEAD's test ported verbatim to `stale_search_metadata_test.go`; red with 401, so the stale-search question is still open |
| L-LOG (document) | done |
| C46 | done: `file_commit_page_test.go` blob `d3d402b28`, identical to `72032afa8` |
| C10 tail | done: `failingObjectCheckStorage` + `context` import, no hunk against `72032afa8` |
| Q4 | `file_delete_toctou_test.go` removed (`git rm -f`); `file_move_unique_test.go` cut to two cells (F-R3-4) |
| F4 | compiles; not in the failure list; no `-v` line yet |
| not started | F5; DA, DS, sync-version, docToRawMap, C21 pins; every mutant; P-M2b and the MySQL tier; tagged compiles |

## Impact checked (CodeGraph)
`ensureKBFolder` ← `copyDocumentToDataset` (:172), `moveToOwnFileRow` (`linked_file_repair.go:788`),
`updateSyncDocumentFile`, the upload paths, tests. `newAFileFromKB` ← `ensureKBFolder` only (:322, :330).
`addFileFromKB` (service) ← the 5 production callers of round 1; the DAO twin untouched. `patchDocumentMetadata` ←
`BatchUpdateDocumentMetadatas` (:891) only. `validDocumentChunkMethods` ← `fieldErrors` only; both deleted.

## Lead rulings (2026-12-08)
- **Recovery point:** `refs/wp17/u3-l4b-pre` = `0b974ad23` (tree `f045c0b8f`). `u3-l4a` stays the last green point.
- **F-R3-1: enumerate first, fix nothing** (audit before implement). One row per failing test: category, root cause
  with file:line, which side introduced it (tag code, tag fixture, lab test, merge resolution), and the fix kind:
  fixture adaptation, test expectation, production merge break, or behaviour change that needs a ruling. In A,
  separate "no identity in the context" (fixture) from "identity present, refused under D8" (behaviour, ruling).
- **F-R3-2: yes, P-L6b may take an identity context,** if that is the A row's root cause. It is a fixture adaptation,
  not a change to what the pin asserts. After it, the 3 controls must pass and the C13-b mutant must turn the refusal
  cells red, before Q1 counts as judged.
- **F-R3-3: drop the `chunk_method` lines and cases from the r7 expectations.** Q3 removes the fork vocabulary from
  this route, so its field-error line has no source. Behaviour change for U14: on the upstream-profile PATCH, an
  unknown `chunk_method` no longer joins the multi-field error message; it is answered by the tag's own check.
- **F-R3-4: trace before choosing.** Name both call sites that reach `folderObjectKey` on a free-name move. If both are
  intended (e.g. destination key plus a collision re-check), assert the traced count with a comment naming them. If
  one is redundant, assert the count anyway, and record the redundancy as a finding, not a fix.
