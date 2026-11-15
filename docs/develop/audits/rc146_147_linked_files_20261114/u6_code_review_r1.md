# U6 code review r1 — commit af549c537 (lab/rc146-u6)

Reviewer: codex gpt-6.1-sol (profile: default)
Raw Codex output: /tmp/ragflow-go-codex-review.out. Tree untouched after the run (git status: only untracked .codegraph/, .serena/).

## Impact checked
CodeGraph initialized in the worktree (Codex ran codegraph impact/callers/callees; Serena find_referencing_symbols for the four named symbols; no extra method values).
- ActiveOCROverride: sole caller linkDatasetFile; reads only.
- linkDatasetFile: sole caller convertFiles <- File2DocumentService.LinkToDatasets <- FileHandler.LinkToDatasets (POST /link-to-datasets, router.go:471); test callers fork_snapshot_test, file2document_copy_test, crud_delete_linked_test, labdata import_linked_file_test.
- copyDocumentToDataset: sole caller linkDatasetFile (signature change has no other caller).
- GetDocumentConfig: readers linkDatasetFile, ingestion SQLStore.DocumentConfig, evaluation SQLReads.DocumentConfig, tests. Implementation unchanged.
- InsertDocument (comment only): local/empty/web uploads, sync insert, LOCAL link, dataset-file copy. Only the copy path now passes non-nil from the link.
- SnapshotDocumentConfig / UploadSnapshot (comments only): InsertDocument, migration backfill, DatasetConfigForDocument. Behaviour unchanged.

## Findings
No defects. Informational notes only (no fix required):

| # | Severity | File:Line | Note | Fix | Status |
|---|---|---|---|---|---|
| 1 | Info | internal/service/document/file2document.go:327-332 | The source-config read sits before the target loop, so a read error (incl. a corrupt stored parser_config that JSONMap.Scan rejects) now also blocks linking into NON-fork targets that would never use the override. This is exactly what §10 prescribes (read once, before loop, stop on error). | none (spec-conformant) | VERIFIED |
| 2 | Info | internal/service/document/file2document_copy_test.go:800 (pin 9) | Pin 9 passes with or without U6; it only bites on a mutation making SnapshotDocumentConfig write a row without a profile. It is a regression pin for the spec cell, not a U6 discriminator. | none | VERIFIED |
| 3 | Info (Q4) | internal/entity/base.go:150 / internal/forksettings/normalise.go:111-137 | Carried ocr_override numbers decode as float64 (JSONMap, no UseNumber), so e.g. an extra field 2.0 re-serialises as 2. No functional risk: the schema fields mode/scan_policy/languages are strings; non-strings normalise to auto / are skipped identically in Go and the Python resolver; target keys still go through DecodeConfig (UseNumber). Only token-level drift on unknown extra numeric fields. | none | VERIFIED |

## Answers
(1) §10 match: yes. Rule = object AND normalizeOCRConfig(...)["mode"] != "inherit" (normalise.go:170-176), stored object returned un-normalised; read once via ForkProfileDAO.GetDocumentConfig(dao.DB), after datasetFileOwner and before the target loop (file2document.go:327); error -> Warn state source-config-failed, return, no copy; override passed to InsertDocument -> UploadSnapshot which replaces ocr_override whole with deepCopy. Doc comments on InsertDocument, UploadSnapshot, ForkProfileDAO, copyDocumentToDataset, linkDatasetFile name the link path. Spec cites forksettings.ocrOverride; code calls normalizeOCRConfig on the type-asserted map directly — equivalent.
(2) Pins: cells 1-11 each present (plus " INHERIT " case for 6). Pins compare full decoded configs with reflect.DeepEqual, so 1-3 catch dropped carry, 3 catches nested merge, 4-8 catch carry of inactive shapes, 10 catches whole-config carry, 11 discriminates by log state (a later read would log insert-failed) and asserts zero Copy calls. Deep-copy test checks the returned snapshot after mutating nested map and list, so removing deepCopy is observable even though the row was already serialised. Only pin 9 cannot fail under a U6-local mutation (note 2).
(3) No caller/writer beyond the spec: copyDocumentToDataset and ActiveOCROverride each have one caller; LOCAL link, uploads, sync, importer, apply unchanged.
(4) Not a real risk (note 3).

## Tests touched
internal/service/document/file2document_copy_test.go (+155: 4 tests, helpers forkTarget/sourceConfig/decodedJSON). Not run here (main agent runs the harness).

## Verdict
SHIP.
