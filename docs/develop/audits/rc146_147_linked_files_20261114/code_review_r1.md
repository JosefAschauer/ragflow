Reviewer: codex gpt-6.1-sol (profile: default)

# RC-146/147 code review r1 — /home/jo/rf/ragflow_go-rc146, git diff 59874aa38..cf39fb60a (U0, US, U1, U2, U3)

Codex: rc=0, no files edited (git status: only ?? .codegraph/, ?? .serena/), verdict SHIP, no defects.
Main reviewer: re-checked every claim against the code and the 38 mutation logs in scratchpad/mut/. Below are findings Codex did not raise or rated as non-findings. All are Low.

## Impact checked
Codex ran CodeGraph CLI impact/callees, with node/callers where needed; the index was initialized. Findings:
- convertFiles <- LinkToDatasets
- linkDatasetFile / datasetFileOwner <- convertFiles
- newLinkedDocument <- both link branches
- copyDocumentToDataset <- linkDatasetFile
- LocationNamedInKB <- datasetFileOwner, copy probe, cleanupFileReferences, deleteExternalData
- UnmappedFileIDs <- deleteDataset, RebuildConnector
- s3Base.Copy <- Storage.Copy, s3Base.Move
- cleanupFileReferences <- deleteDocumentFull
- deleteExternalData <- deleteUserData
- deleteDataset <- DeleteDatasets
- RebuildConnector (DAO) <- ConnectorService.RebuildConnector <- handler/route
Reviewer gap: I did not run a separate codegraph pass of my own. For the delete sites I relied on the reads above and on the design §1 table.

## Findings
| # | UNIT | Severity | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|---|---|
| 1 | U3 user delete | Low | VERIFIED (performance only) | Each document with a key runs its own LocationNamedInKB query, and each query carries NOT IN over every one of the user's documents in that surviving dataset. N documents means N queries with N binds each (N^2 binds). The bind cap is not a new failure: ingestionTasks already sends the full documentIDs list in one IN (user_delete.go:551-555), and the refusal precheck runs before this code. If the lookup fails, the object is kept and the rows are deleted afterwards, so the object leaks permanently. Nothing is lost. | internal/admin/user_delete.go:301-315 | Optional: one query per surviving dataset that loads the set of locations named by documents not being deleted, then test membership in memory. user_delete.go only. |
| 2 | U1 | Low | VERIFIED (log label) | When datasetFileOwner hits a transient DB error (GetByFileID, GetByID or LocationNamedInKB), it is logged as state=source-not-single-owner. The behaviour is correct (nothing is written); only the label misleads an operator. | internal/service/document/file2document.go:313-318 | Optional: log the error class separately. file2document.go only. |
| 3 | U1 (D2 states) | Low | VERIFIED (pin gap; the design did not require these pins) | No test covers the probe-lookup-error path (copy-failed, document_upload.go:157) or the ensureKBFolder-failure path (file-row-failed, :145). Both leave nothing behind. | document_upload.go:143-158 | Optional pins in file2document_copy_test.go. |
| 4 | U1/U2 upstream port | Info | VERIFIED | Non-test code has no fork logic and no lab naming. It does call the fork signature InsertDocument(ctx, doc, nil) (forkConfig, err); origin/main has InsertDocument(ctx, doc) error. Test fixtures use fork helpers (setupForkSettingsDB, backfillFixture in connector_rebuild_files_test.go). | document_upload.go:178; origin/main document_crud.go:364 | Adapt when cutting the upstream PRs. Not a lab defect. |

Checked and not a finding: UnmappedFileIDs(ctx, tx) at crud.go:608 uses the request ctx inside the delete transaction. This is the same exposure as the existing dao.DeleteDatasetRows(ctx, tx) at crud.go:653, so the change adds nothing new.

## Deviations
- D1 ACCEPT: when a File cannot be classified, skipping it is safer than running replace mode, which could remove links or the owner. LOCAL files lose only a link that would have failed at reload anyway.
- D2 ACCEPT: rollbackAddFileFromKBError is only a wrapper around deleteDocRecordWithCounters (document_crud.go:566-571). Calling it directly makes rollback-failed detectable. The state labels do not change what gets compensated.
- D3 ACCEPT: every document of a dataset being deleted is in data.documents (user_delete.go:209-220), and the dataset's bucket is removed afterwards. OSS shared-bucket mode is excluded by design §8.
- D4 ACCEPT: "always remove" survives P23's assertion that the object is removed; "always keep" kills P23 (p23_alwayskeep.log). R8 has the direction inverted. P22 catches the "always remove" mutation (p22_nopred.log).

## Verified clean
- U0: empty key is never named; excludes apply; Count only; no GORM string-id trap.
- US: Copy now ensures the bucket the same way Put does (s3base.go:324-336).
- U1:
  - The branch runs before the replace loop.
  - Predicate is == knowledgebase.
  - Create-time owner rule plus the R1 same-dataset key check (file2document.go:345-373).
  - The key probe rejects both an existing object and a key named by a document of the target.
  - Order is probe -> Copy -> InsertDocument -> addFileFromKB.
  - Compensation per state matches design §2.
  - doc_num rollback goes through deleteDocRecordWithCounters.
  - Hash is carried; source_type stays at its default.
- U2: both sites read UnmappedFileIDs on tx after their own mappings are deleted, with a plain SELECT and no lock clause.
- U3: cleanupFileReferences excludes the deleted document. A failed lookup keeps the object.
- Check-then-write probe: same exposure as upload, as accepted.
- R8: P17 asserts the own File row and its folder; P14 asserts LOCAL documents and mappings; P24 has a user-delete twin; P15 has the R1 clock-skew variant.

## Tests touched
New tests in admin, dao, dataset, document and storage, plus one integration-tagged S3 test.
Each of the 38 logged mutations (P1-P25, U0, US, revert_u1) fails at least one named test. These are static log reads; I did not re-run them.
The main agent's package-scoped green run at cf39fb60a is taken as given. I ran no tests.

## Verdict
SHIP. Findings 1-3 are optional Low improvements; finding 4 is a note for the upstream PR.
