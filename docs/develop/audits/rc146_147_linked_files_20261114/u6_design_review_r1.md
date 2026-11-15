Reviewer: codex gpt-6.1-sol (profile: default)
Scope: commit 42fef8d7f, docs/develop/audits/rc146_147_linked_files_20261114/design.md §10 (lines 346-379), against the §9 operator decision (338-344). Codex exit 0, tree unchanged (git status: no tracked changes). Every finding below was re-verified by the invoking reviewer against the code.

## Impact checked
- CodeGraph initialised (Codex used `codegraph impact/callers/callees`; re-run by me with `codegraph callers`).
- copyDocumentToDataset: 1 caller, linkDatasetFile (file2document.go:338). Impact reaches convertFiles (:200).
- InsertDocument: 6 production callers: UploadLocalDocuments document_upload.go:103 (the only one that passes an override), UploadEmptyDocument :229, UploadWebDocument :392, copyDocumentToDataset :178, convertFiles file2document.go:261, insertSyncDocument sync_document.go:162. 4 test callers (fork_snapshot_test.go:137,192; fork_apply_mysql_integration_test.go:149; lock_order_mysql_integration_test.go:123). U6 does not change the signature.
- SnapshotDocumentConfig: InsertDocument, backfillForkDataset, plus tests. UploadSnapshot: SnapshotDocumentConfig, DatasetConfigForDocument (apply_dataset.go:46), plus tests.
- GetDocumentConfig (proposed source reader): forkrun SQLStore.DocumentConfig (store.go:35), forkeval/abstain wire.go:84, plus tests. Readers of the new copy's config through DocumentConfigs: response projection, PATCH/recheck, vision propagation, apply_kb. None needs a code change.
- Serena find_referencing_symbols: NOT run. Instead, a literal grep found no interface declaring InsertDocument or copyDocumentToDataset and no method-value use of either. This is a gap, not a substitute.
- Tests: no existing test references linkDatasetFile or copyDocumentToDataset.

## Findings
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | design.md:350-363 | No stated rule or pin for a present `ocr_override` key that resolves to "no override" (null, non-object, mode `inherit`, malformed). UploadSnapshot (create.go:40-42) replaces the whole key, nil included, so such a value overwrites the target's own `ocr_override`. Row 2 promises to keep that value for the semantically equal absent case. | State the rule: either "carry as stored" (Codex's reading of §9, consistent with the resolver) or "carry only an object whose normalised mode is not inherit". Pin null, inherit and a non-object against a target that has its own override. | VERIFIED (mechanism); SUSPECTED that a target dataset config holds `ocr_override` in practice: the Go create path never writes it, Python ParserConfig admits it (validation_utils.py:579), and the test fixture apply_dataset_test.go:126 sets it |
| 2 | Medium | design.md:356-363 | The pin table lacks the cell "source has `ocr_override`, target dataset has a different one". It also lacks a partial source object (e.g. `{scan_policy: force}` only) over a fuller target object, which detects a nested merge instead of a whole-key replace. Row 6 tests other keys, not a conflicting `ocr_override`. | Add both pins: the source object wins whole, with no field from the target's. | VERIFIED |
| 3 | Medium | design.md:348-349 and :329 | §10 changes only the dataset-file path. It neither covers nor scopes out the other link writer, convertFiles :261 (file-manager File, not source_type knowledgebase, file2document.go:198-264), which still calls InsertDocument(nil). A file-manager file linked to A, PATCHed to `en`, then linked to B still gets the target's auto OCR. §9's open question cites exactly :261, so the §9→§10 trace does not match. | Add an out-of-scope bullet with its reason (no single source document: the File can map to several documents with different overrides; the operator decision speaks of "the source document"), or extend U6. Correct the §9 citation or note that the Stux case maps to linkDatasetFile in the lab. | VERIFIED (code); whether operator intent covers :261 is an operator call |
| 4 | Low | design.md:358, :372-373 | The pin-1 deep-copy assertion ("mutating the source row afterwards") cannot fail: two DB rows never alias, so removing deepCopy is not detected. The pin-6 mutation ("pass the whole source config") fails only if the source config differs from the target on a non-OCR key, but the row describes differences on the target side only. | Assert deep copy on the in-memory override/snapshot (mutate the passed map after the call), or drop the claim. The pin-6 fixture needs a non-OCR key in the source that differs from the target. | VERIFIED |
| 5 | Low | design.md:364 | "Read before the copy's transaction" is ambiguous relative to storageImpl.Copy (document_upload.go:163). A read placed after the object copy needs removeCopy on error. No failure-state string is named (the existing set: copy-failed, file-row-failed, insert-failed, rollback-failed). Per-target versus once-per-file reading is unstated. Note also that "a read error fails the link" means a logged warning plus continue (file2document.go:338-341), not a request error. | Place the read before the storage copy (or once in linkDatasetFile before the target loop) and name its state. | VERIFIED |
| 6 | Low | document_crud.go:389-391; forksettings/create.go:33-34 | The doc comments "forkOverride; nil on every path but the local upload" and "nil on every other path" become false under U6. AGENTS.md requires doc comments to match the runtime path. | List both in U6's file set. | VERIFIED |

## Verified clean
- Q2: carrying the raw stored value needs no normalisation or validation for correctness. normalise.go:107-170 is change detection, not an insert validator. The upload handler (handler/document.go:1070-1086) allow-lists keys and validates no values. The runtime resolver (vision_sidecar/vendor/rag/utils/ocr_config.py:88-113) normalises at read time and treats a non-object or inherit override as falling through to the target dataset's `ocr`. Normalising a non-object into an `auto` object at copy time would change that behaviour. No target OCR refusal gate exists on the insert path. Finding 1 is about the target's key being replaced, not about validation.
- "Its only caller is linkDatasetFile": true (codegraph).
- "SnapshotDocumentConfig returns nil without a profile": true (fork_profile.go:288-290).
- "Matches existing source reads on dao.DB with no lock": true (file2document.go:327). Qualification: the target config is read under the profile lock inside the insert transaction, the source config without one. Either value satisfies §9.
- Deep copy: UploadSnapshot uses copyObject + deepCopy (create.go:36-42). The GetDocumentConfig row's JSONMap is fresh per Scan (base.go:171-174).
- Recorded, pre-existing, not U6: apply_kb (DatasetConfigForDocument, apply_dataset.go:46-64) keeps no document `ocr_override`, so a carried override is replaced on the next dataset apply, exactly like a PATCH-set one. Recommend a one-line note in §10.

## Tests touched
None (design review). There is no existing harness for linkDatasetFile/copyDocumentToDataset, so the U6 pins need a new test.

## Verdict
SHIP WITH FIXES: the mechanism (one override key through InsertDocument → UploadSnapshot) is correct and needs no new merge code. Fix the pin table (1, 2, 4), the :261 scoping (3), the read placement and state (5), and the comments (6) before implementation.

## UNIT records
- UNIT U6-pins | VERDICT FAIL (incomplete) | REASON findings 1, 2, 4 | EVIDENCE create.go:35-44, ocr_config.py:88-113, design.md:356-363 | SCOPE design.md §10 table + mutation line
- UNIT U6-scope | VERDICT FAIL (unstated) | REASON finding 3 | EVIDENCE file2document.go:198-264, design.md:329 | SCOPE §10 out-of-scope list or site list
- UNIT U6-mechanism | VERDICT PASS | REASON raw carry via forkOverride is upload's mechanism | EVIDENCE document_crud.go:397-438, fork_profile.go:282-298 | SCOPE none
- UNIT U6-read | VERDICT PASS WITH FIX | REASON finding 5 | EVIDENCE document_upload.go:149-189 | SCOPE §10 read-placement bullet
- UNIT U6-comments | VERDICT PASS WITH FIX | REASON finding 6 | EVIDENCE document_crud.go:389-391, create.go:33-34 | SCOPE U6 file list
