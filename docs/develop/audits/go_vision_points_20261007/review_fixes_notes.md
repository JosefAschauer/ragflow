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
