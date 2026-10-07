# Gate V diff review fixes (2026-10-07)

Fixes for the six findings of `review_gate_v_diff.md`. Every finding was re-verified against the code first; all six
were valid. Nothing committed.

## Per finding

1. (High) Structural units. `classifyVisionUnits` now keeps only block pages in `(FromPage, ToPage]` and stores
   `structuralUnit{chunkID, blockID, page}` per id. `checkStructuralUnit` requires `page_num_int == [page]`,
   `source_chunk_ids_kwd == [chunk]` and `vision_region_chunk_id_kwd == chunk::block::page` (fork
   `task_executor.py` ~824: `f"{chunk_id}::{block.get('id')}::{page_num}"`, sources `[chunk_id]`, page `[page_num]`).
   `/objects/put` uses the same set, so an out-of-range structural key is refused. `gen_unit_ids.py` `expected()` filters
   structural pages to the range (fork ~787-789); the fixture was regenerated in the lab image (30 cases, 173 -> 159 ids;
   the diff only removes ids).
   Region units were not tied to their chunk's page (only to the range): fork ~855-870 gives the region unit the page
   `_chunk_pages(chunk)[0]`, else `positions[0][0]`. Added `Chunk.RegionPage` (ported in `ChunkFromRow`/`regionPage`) and
   `checkRegionUnit` requires `page_num_int == [RegionPage]` (0 refuses: the fork builds no unit then).
2. (Medium) Toggle. `revertStatusToggle` (document_dataset_update.go) restores the SQL status and, best effort, the text
   and vision availability; used on the batch vision failure and on the single path (`updateDocumentStatusOnly`) for
   vision and, for consistency, text failure. No compile-status event is published on a failed toggle (same as the
   text-failure branch). F-V-2 recorded in `fork_defects_for_production.md`.
3. (Medium) `user_delete.go` calls `forkrun.DropDatasetVision` for non-owned-tenant datasets, before the chunk-store
   existence check (the vision collection can exist without a text store).
4. (Low) Batch path: vision call moved inside `if doc.ChunkNum > 0`; single path unconditional. `slice4b_notes.md` item 4 and
   L27 corrected.
5. (Low) `slice4b_notes.md` deviation 6 rewritten.
6. (Low) `crud_vision_delete_test.go` and `TestDeleteUserDropsOwnedDatasetVision`: the fake serves one legacy point until
   a `points/delete` arrives; the tests assert that delete on the legacy collection with the `kb_id` filter and the
   scrolled id (user test covers an owned and an other-tenant dataset).

## Tests

- forkindex `visiongateway_test.go`: `TestVisionUpsertChecks` new refusals (structural: forged page, in-range foreign page,
  foreign chunk, two chunks, no chunk, region-chunk-id of another block/page/bare chunk/missing, out-of-range unit
  forged in range; region: page of another chunk, last page of range), `TestVisionObjectPut` (out-of-range structural
  key), `TestChunkFromRow` (region page), the attempt's c2 block now also has a page-7 position (unit count stays 6).
  `visionunits_test.go`: `TestClassifyVisionUnitsFiltersStructuralPagesToTheRange`.
- document: `TestDocumentStatusToggleReportsVisionFailure` (changed: status and text availability restored),
  `TestDocumentStatusToggleRetryAfterVisionRecovery`, `TestDocumentStatusToggleSkipsVisionForEmptyDocuments`,
  `TestUpdateDocumentStatusOnly`.
- dataset `TestDeleteDatasetDropsVisionData`; admin `TestDeleteUserDropsOwnedDatasetVision` (changed).

## Mutation table (each applied alone, package run, file restored)

| # | Mutation | Result |
|---|---|---|
| M1 | no range filter in `classifyVisionUnits` | FAIL: TestVisionObjectPut, TestVisionUnitsAreWhatGoComputed, TestExpectedVisionUnitsMatchForkFixture (positions_shapes, mixed_pages_one_block), TestClassifyVisionUnitsFiltersStructuralPagesToTheRange |
| M2 | structural page check off | FAIL: TestVisionUpsertChecks (structural page forged, page in range but not its own) |
| M3 | structural source-chunk check off | FAIL: TestVisionUpsertChecks (foreign chunk, two chunks) |
| M4 | structural region-chunk-id check off | FAIL: TestVisionUpsertChecks (4 region-chunk-id cases) |
| M5 | region page check off | FAIL: TestVisionUpsertChecks (region page of another chunk, last page) |
| M15 | `regionPage` drops the position fallback | FAIL: TestChunkFromRow |
| M7 | no revert on batch vision failure | FAIL: ReportsVisionFailure, RetryAfterVisionRecovery |
| M8 | revert status only, not text availability | FAIL: ReportsVisionFailure, TestUpdateDocumentStatusOnly |
| M9 | batch guard `ChunkNum > 0` removed | FAIL: SkipsVisionForEmptyDocuments |
| M10 | no revert on the single path | FAIL: TestUpdateDocumentStatusOnly |
| M11 | non-owned vision drop removed | FAIL: TestDeleteUserDropsOwnedDatasetVision |
| M12 | owned vision drop removed | FAIL: TestDeleteUserDropsOwnedDatasetVision |
| M13 | `DeleteLegacyDatasetPoints` issues no delete (dataset test) | FAIL: TestDeleteDatasetDropsVisionData |
| M14 | same mutation (admin test) | FAIL: TestDeleteUserDropsOwnedDatasetVision |

First attempts of M4 and M12 failed to compile (unused import / variable); they were redone as compiling mutations.

## Round 2 residuals (R2-1..R2-5)

All five verified against the code first; fixed in `internal/service/document/`.

- R2-1 + R2-4: one revert path. `revertStatusToggle(ctx, tenant, dataset, doc, newStatus, previousStatus, textWritten, visionWritten) error`
  is called by the batch text-failure, nil-engine and vision-failure branches and by both single-path failures. It runs on
  `context.WithTimeout(context.WithoutCancel(ctx), 30s)`; failed restores are returned (batch: appended to the per-document
  error; single: `errors.Join`). `textWritten`/`visionWritten` replace the single `storesWritten`: text failure = text only
  (earlier 1,000-id batches may be written, vision untouched), vision failure = both, nil engine = neither.
- R2-2: SQL restore is `WHERE id = ? AND status = <new>`; stores are restored only when it affected a row. Unserialized store
  writes of concurrent toggles recorded in L27.
- R2-3: `textWritten=true` on the single-path text failure (justified above); deviation recorded in L27.
- R2-5: (a) `TestUpdateDocumentStatusOnly` re-reads the document before the retry; (b) `TestDocumentStatusTogglePartialVisionFailureRestoresTheWrittenCollection`
  fails only the legacy collection and asserts per-dataset writes `[0, 1]`; (c) failed vision restore and failed SQL restore
  (`...RevertReportsAFailedStatusRestore`, table dropped mid-request) are reported; cancelled-context pin for batch and single.

| # | Mutation (alone, package run, file restored) | Result |
|---|---|---|
| N1 | revert on the request ctx (no `WithoutCancel`) | FAIL: RevertSurvivesACancelledRequest (batch, single) |
| N2 | SQL restore without `status = new` condition | FAIL: RevertKeepsAConcurrentToggle |
| N3 | failed SQL restore not returned | FAIL: RevertReportsAFailedStatusRestore |
| N4 | vision restore dropped | FAIL: PartialVisionFailureRestoresTheWrittenCollection, RevertSurvivesACancelledRequest |
| N5 | batch text failure passes textWritten=false | FAIL: RestoresOnTextFailure (batch text failure, failed restore) |
| N6 | single text failure passes textWritten=false | FAIL: RestoresOnTextFailure/single_text_failure |
| N7 | single vision failure: no revert | FAIL: TestUpdateDocumentStatusOnly (re-read status), RevertSurvivesACancelledRequest/single |
| N8 | batch nil engine: no revert | FAIL: RestoresOnTextFailure/batch_nil_engine |
| N9 | batch vision failure: revert error not reported | FAIL: PartialVisionFailure..., RevertReportsAFailedStatusRestore |
| N10 | text restore dropped | FAIL: ReportsVisionFailure, RestoresOnTextFailure, RevertSurvivesACancelledRequest, TestUpdateDocumentStatusOnly |
