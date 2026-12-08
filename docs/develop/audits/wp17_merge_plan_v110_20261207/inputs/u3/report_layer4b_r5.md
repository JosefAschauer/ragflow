# U3 layer 4, round 5: rulings applied, `service/...` green (implementer, saved by the lead)

**Outcome.** `wp17run.sh test ./internal/service/... -v`: rc 0, every package `ok`, 5475 PASS, 0 FAIL, 3 SKIP
(`u3-work/l4/r5/gate.log`). 12 test files changed (+66/−111 against `u3-l4b-pre`), no production change. Index tree
`97ff288c0`. gofmt clean.

## Per-file intent
| File | Change | Ruling |
|---|---|---|
| `fork_batch_metadata_lease_test.go` | `documentTestContext(t.Context())` at :46 | A1 |
| `metadata_lock_test.go` | same at :215 | A1 |
| `document_reparse_test.go` | `UserID`/`CreatedBy` `user-1` on the fixture document (:294) | A3 |
| `document_metadata_test.go` | expects `[]string{"first","second"}` (L7) | C |
| `document_test.go` | B1 per-call counter `serviceTestDBSeq` in the `setupServiceTestDB` DSN, with the reason; `CreatedBy:"tenant-1"` on the three fork file-delete fixtures; the 200×"x" `chunk_method` case dropped | B1, QA2-file, QL34 |
| `forkmode_off_test.go` | `CreatedBy:"tenant-1"` at :231 | QA2-file |
| `sync_document_test.go` | normal `user_tenant` row for `connector-owner` | QA2-sync |
| `document_dataset_update_r7_test.go` | `chunk_method` lines and cases removed; new pin `TestUpdateDatasetDocumentPaddedChunkMethod` | L34, QL34 |
| `existence_probe_test.go` | P-M3e folded into P-M2e (below) | QD |
| `fork_document_update_test.go` | one `metaExists` dropped at :502 | QD |
| `stale_search_metadata_test.go` | removed (`git rm -f`) | Q7 |
| `file/file_move_unique_test.go` | asserts 2 probes, naming `folderObjectKey` via `moveIntoFolder` and the post-commit `releaseFileObjects` → `dao.ReleaseFileObject` | F-R3-4 |

- **QD deviation:** the existing P-M2e `TestReplaceDocumentMetadataFailsWhenTheLookupFails` already fails the single
  lookup and asserts `errProbe`, one lookup, 0 deletes, 0 updates. A rewritten P-M3e would duplicate it, so
  `TestReplaceDocumentMetadataStopsWhenTheSecondLookupFails` is deleted and P-M2e's comment names both pins.
- **QL34 addendum:** a padded known name is accepted and stored trimmed (`" book"`/`"book "` → `parser_id="book"`; the trim
  is `service.FromRequest`, `parser_mode.go:85`). `"   "` → `unknown builtin parser_id: `. Pinned. U14 record.

## Pins
- P-L6b, all 9 cells PASS with identity (`update_*`, `key_delete_*`, `last_key_delete_*` × `lease_lost`,
  `lock_unavailable`, `lease_held`).
- F4: `TestDatasetDocumentFileCarriesTheFolderOwner` and both subtests PASS without overlays.
- `TestUpdateDatasetDocumentPaddedChunkMethod` PASS.

## Mutants (`u3-work/l4/r5/mut/<id>/run.log`)
| id | Mutation | Verdict |
|---|---|---|
| c13b | drop `exists && !replacementLeaseValid` in `patchDocumentMetadata` | killed: the 6 refusal cells FAIL, the 3 `lease_held` controls PASS |
| pm3e | `replaceDocumentMetadata` reads the lookup error as absent | killed (`TestReplaceDocumentMetadataFailsWhenTheLookupFails`) |
| padtrim | `FromRequest` without the trim | killed |
| moveprobe | `releaseFileObjectTx` skips its `ObjectExists` | killed |

**Q1 judged:** no cell separates Q1's form from HEAD's split; all 9 pass and c13b kills all 6 refusal cells.

## Impact checked
No production function changed. Overlay mutants only: `patchDocumentMetadata` ← `BatchUpdateDocumentMetadatas`;
`replaceDocumentMetadata` ← `BeforeWrites` (`fork_document_update.go:550`), `UpdateDatasetDocument` (:487);
`service.FromRequest`; `dao.releaseFileObjectTx` ← `ReleaseFileObject`. `setupServiceTestDB` (204 calls in 32 files) is
covered by the whole package passing.

## Lead check (2026-12-08)
- `git diff` empty; only `?? .codegraph/` unstaged; tree `97ff288c0`; 12 files against `u3-l4b-pre`, all `_test.go`.
- P-M2e read: it asserts `errProbe` and `deletes == 0 && updates == 0` (`existence_probe_test.go:435,441`). The fold is
  accepted.
- **Re-run:** `wp17run.sh test ./internal/service/... -v`: rc 0, 16 `ok` lines (14 `service` packages + `deepdoc/native`
  ×2), PASS 5475, FAIL 0, SKIP 3 (`u3-work/l4/lead_r5_gate.log`).
- **Snapshot:** `refs/wp17/u3-l4b-unit` = `2e5df8236` (tree `97ff288c0`).
- **Left for round 6:** DA, DS, sync-version, docToRawMap, C21, DK, C12-b and D-c pins with mutants; the C39 mutant;
  F5; P-M2b and the document/file MySQL tier; the tagged compiles (`integration`, `manual`, `e2e`) of `service/...`.
