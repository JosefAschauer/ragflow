# U3 layer 4, round 6: the remaining document/file pins, MySQL tier and tagged compiles (fresh implementer, saved by the lead)

**Outcome.** All 8 scoped pins are written and green, and every mutant is killed. F5 is answered. No production
change. 6 test files changed (+534/−1 against `u3-l4b-unit`). Index tree `d31e6c512`. gofmt clean. Logs:
`u3-work/l4/r6/`.

## Input shape × path (one pin per cell)
| Item | Cells | Pin |
|---|---|---|
| DA | dropMappings row present (f2d → document → kb → fork config, one tx); row already gone; keep mappings (control) | `TestDeleteDocRecordDropsTheMappingsFirst` (3) |
| DS | renamed + auto_parse; renamed, no auto_parse; same name (control) | `TestSyncSkipRealignsTheNameUnderTheParseLock` (3), `TryLock` probe on `documentParseLocks` |
| sync-version | the Added branch holds `RecordContentVersionChangesOwnTx(…Upload…)` + `FlushStates`, the only record in `insertSyncDocument` | `TestSyncInsertRecordsAnUploadVersionOnAdded` (source shape) |
| docToRawMap | `:303` empty upload, `:135` local upload | existing `TestUploadsWriteTheForkSnapshot` (`fork_snapshot_test.go:88,106`) |
| docToRawMap | `:580` web upload | **not covered**: `utility.FetchRemoteFileSafely` cannot be served in a unit test |
| C21 | one call in `clearParseResults`, after `clearDocumentAndKBCountersForRerun` | `TestClearParseResultsCleansThePreviewOnceAfterTheCounters` (source shape) |
| DK | root normalisation; dataset-folder owner; both in one tx; no change (control) | `TestEnsureKBFolderWritesNoFolderRowUnderTheDatasetLock` (4) |
| C12-b | mapped + folder present (`lock file` then `update file` on the lock's tx); folder gone (`ErrParentFolderGone`, no update) | `TestServiceAddFileFromKBMovesAMappedFileUnderTheFolderLock` (2) |
| D-c | update and key delete × {lease lost, lock unavailable} → `CodeServerError`; lease held (controls) | `TestBatchMetadataUpdateAnswersALeaseRefusalAsAFailure` (6) |
| C39 | mutant only | existing `TestCleanupDocumentFiles*` |

`document_delete_order_test.go` defines `recordTxStatements` (locking reads and writes on explicit transactions with
their connection), shared by the DA, DK and C12-b pins.

## Mutants (verdicts from `r6/mut/<id>/run.log`)
| id | Mutation | Verdict |
|---|---|---|
| da-order | mapping delete after the document delete | killed (2 cells; control PASS) |
| ds-afterunlock | rename after `unlock()` | killed (2 cells; control PASS) |
| sv-skip | no version record on Added | killed |
| dtrm-303b / dtrm-135b | `docToRawMap(doc, nil)` through a closure (the plain form does not compile: `forkConfig` unused) | killed |
| c21-second / c21-before | a second call / cleanup before the counters | killed |
| dk-inside | the changes applied on the KB tx | killed (3 cells; control PASS) |
| c12b-nolock | no `LockParentFolder` in the mapped branch | killed (2 cells) |
| dc-nofailed | skip `failed++` | killed (4 cells; 2 controls PASS) |
| c39-noname | no `LocationNamedInKB` | killed (2 tests; the 3 others do not use the lookup) |

## F5
`FileDAO.Create` (`dao/file.go:336-339`) sets `UserID = CreatedBy` when `UserID` is empty, and `FileDAO.Insert` (`:440`)
does the same. `kbFileRows` sets `CreatedBy: doc.CreatedBy`. The mapped branch writes `user_id` verbatim through
`Updates`, so the fallback does not apply there. No pin breaks.

## Items outside the listed scope
- **RC-172 fixture** (`dataset_delete_late_insert_mysql_integration_test.go`, lab-only, `integration`): the merged
  `deleteDataset` locks `ingestion_task` (DX, layer 4a F1), and the fixture never created that table (`Error 1146`).
  `&entity.IngestionTask{}` was added to its `AutoMigrate`; the assertions are unchanged.
- **Source-shape pins (C21, sync-version):** `cleanupPreviewArtifactsEE` and the `datasetversion` recorders are no-ops in
  the `!ee` stubs (upstream files, byte-identical to the tag), so a hook would need a new production seam. The pins
  read the source with `go/ast`, as upstream's `TestIngestUsesDocumentWriteSeam` does. They prove where the call sits
  and how many there are, not that the effect happens. The effect is only visible in the ee build.
- **DK pin limit:** it proves the folder updates run on a transaction other than the KB-locked one. That this
  transaction starts after the KB commit rests on the sequential code (`document_upload.go:340-349`).

## Runs (implementer)
- Anchored `-v` run of every new and touched pin: `ok`, all PASS (`pins1.log`).
- Gate, `test ./internal/service/... -v`: rc 0, 16 `ok`, PASS 5500, FAIL 0, SKIP 3.
- Compile-only `-run '^$'` under `integration` and `manual`: every service package `ok`; only `deepdoc/native` FAIL
  (known fixtures). Under `e2e`: rc 0, all `ok`.
- MySQL `document` + `file`: first run, RC-172 failed (`Error 1146`, the fixture); after the fixture line, `ok`
  document, `ok` file (`mysql2.log`). Skips: the 2 fork-validator tests, which need the lab Python runtime. There are
  no CREATE-DATABASE skips in these two packages.

## Impact checked
No production function changed. Callers of the functions the pins cover (`codegraph callers`):
- `deleteDocRecordWithCounters` ← `RemoveDocumentKeepFile`, `rollbackAddFileFromKBError`.
- `ensureSyncDocumentPostWrite` ← `Upsert`; `insertSyncDocument` ← `Upsert`.
- `clearParseResults` ← `StartParseDocuments`, `clearDocumentParseResults`.
- `ensureKBFolder` ← `copyDocumentToDataset`, `moveToOwnFileRow`, `updateSyncDocumentFile`, `UploadEmptyDocument`.
- `BatchUpdateDocumentMetadatas` ← `handler/document.go:2079`.
- `cleanupDocumentFiles` ← `deleteDocumentFull`.
- `cleanupPreviewArtifacts` ← `RemoveDocumentKeepFile`, `clearParseResults`, `deleteDocumentFull`, `updateSyncDocument`.

## Lead check and rulings (2026-12-08)
- `git diff` empty; only `?? .codegraph/` unstaged; tree `d31e6c512`; 6 test files against `u3-l4b-unit`.
- **RC-172 fixture: accepted.** It is a merge-caused fixture break (the DX task lock), the change is fixture-only, and
  the pin passes in both cells.
- **Source-shape pins: accepted.** A production seam for CE no-ops would add code only to test it. The capability rule
  keeps the stubs byte-identical. The limit is recorded above; the ee build owns the effect.
- **Re-run, unit:** `wp17run.sh test ./internal/service/... -v`: rc 0, 16 `ok`, PASS 5500, FAIL 0, SKIP 3
  (`u3-work/l4/lead_r6_gate.log`).
- **Re-run, MySQL:** `wp17run.sh mysql -v ./internal/service/document/ ./internal/service/file/`: `ok` document
  29.7 s, `ok` file 9.9 s. `TestServiceAddFileFromKBWaitsForTheFolderLockOnMySQL` PASS; RC-172 both cells PASS. The
  2 skips are the fork-validator tests. rc 1 comes only from `deepdoc/native` (`TestDLA*`, known)
  (`u3-work/l4/lead_r6_mysql.log`).
- **Snapshot:** `refs/wp17/u3-l4` = `1d6344cd9` (tree `d31e6c512`). **Layer 4 is done.**
- **Final lead runs at `d31e6c512`:**
  - Compile-only `./internal/service/...` under `integration`, `manual` and `e2e`: 14 service packages `ok` each. The
    only FAIL is `deepdoc/native` (fixtures) (`lead_final_tag_*.log`).
  - `mysql -v ./internal/service/dataset/`: `ok` 19.1 s, P3 `TestDatasetDeleteRacingAnEventWriterLeavesNoLogOnMySQL`
    PASS. The skips are the real-validator and Qdrant tests (`lead_final_mysql_dataset.log`).
  - `gofmt -l` on the 31 `.go` blobs changed since `u3-l4a`: none.
- **§2 post-merge pins in `service/*`, ticked:** Must-keep 2 (service; DAO @L2), DK, DA, L6 twin (P-L6b + D-c), DC, DB
  (`NewQueryBuilder`; the `InitQueryBuilder` pin is a named U3 item), C21, `docToRawMap` (2 of 3 sites), and the U0 pins
  P-M5 ×2, M6 purge, P-L6b and P-M2b (service): all PASS. The D8/M3/RV cells are U4's (PLAN §7 U4).
