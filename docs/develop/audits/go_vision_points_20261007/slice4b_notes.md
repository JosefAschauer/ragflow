# Gate V slice 4b notes (vision lifecycle in Go), 2026-10-07

Plan: gate_v_plan_v3.md V5 and R2-13; review findings 9, 10, 14, R2-13; map 1.6, 3.4, 5.6; rebase prompt L24/L27.
Not committed. Owned here: `internal/ingestion/forkrun/purge.go`(+tests), `internal/engine/qdrant/*`, the dataset
delete and document status toggle call sites. No 4a-owned file was edited.

## What changed

- `internal/engine/qdrant/vision_lifecycle.go` (new): `VisionCollectionNames`, `DeleteVisionDocumentPoints`
  (per-dataset `CleanupDocument` + read-back verify, then legacy), `DeleteLegacyDocumentPoints` (legacy name only,
  doc_id only, verified), `DeleteLegacyDatasetPoints`, `VisionDocumentImageIDs` (both collections, img_id and
  display_img_id), `DropDatasetVision` (`DropVisionCollection` + legacy dataset points), `SetVisionDocAvailability`
  (waited `POST /points/payload` with a filter; payload only, vectors untouched; legacy filter is doc_id alone).
- `internal/engine/qdrant/docengine.go`: `DocEngine.VisionStore()` returns the client. No wiring is needed at
  `EnginePurger` construction sites (fork_document.go, admin/user_delete.go): the purger takes the store from its
  engine; `EnginePurger.Vision` overrides it (tests). An engine without a store holds no vision points, so the
  vision steps are skipped.
- `forkrun/purge.go`: `VisionLifecycle` interface; `EnginePurger.PurgeDocument` order is now: inventory, text refs,
  vision image refs (read before the points go), object removal, text rows, vision points, metadata, ledger last.
  Exported `SetVisionDocAvailability` and `DropDatasetVision` (no-op unless the engine has a vision store and the
  dataset has a fork profile; the store check comes first, so non-Qdrant engines never query the profile table).
- Call sites: `service/dataset/crud.go` deleteDataset (after text engine data, under the held guard, profile row still
  present); `service/document/document_dataset_update.go` (batch status) and `document_parse.go`
  `updateDocumentStatusOnly`, each after the text availability update.

## Semantics and deviations

1. Legacy delete/availability use `doc_id` only (superset of the fork's kb-filtered try followed by a kb-less retry;
   doc ids are unique). Legacy dataset delete uses `kb_id`, like the fork, so legacy points without kb_id survive a
   dataset delete (the fork's behaviour).
2. Verified deletes: after deletion both collections are re-scrolled and any survivor is an error (fork inv #90). The
   fork's own purge raises on error as well; here the ledger is kept so the purge retries.
3. Toggle errors: the fork's `update_vision_doc_availability` catches every exception and returns a bool that its
   callers ignore, so a failure is only logged there. Go returns the error: the batch path reports
   "Vision availability update failed: ..." for that document (the fork's `document_api.py:2216-2222` shape), sets the
   partial-failure code; `updateDocumentStatusOnly` returns the error. Both revert the SQL status and the text
   availability (best effort, also the vision availability) written so far (`revertStatusToggle`), so the retry is
   not answered by the equal-status early return (review finding 2; the fork keeps the status changed and swallows the
   error: F-V-2 in `fork_defects_for_production.md`). No compile-status event is published for a failed toggle. The
   single path now also reverts on a text-store failure. Stricter than the fork, in line with "nothing reported done
   that is not".
4. Batch toggle: the vision call sits inside the `ChunkNum > 0` guard, as the fork's `document_api.py:2192-2222`. The
   single-document path (`updateDocumentStatusOnly`) is unconditional, as `document_api_service.py:208`; both only
   when the engine has a vision store.
5. Images: vision page/crop objects live in the dataset bucket (map 3.4), which `deleteDataset` already removes.
   Not verified against a live bucket here; the unit tier covers the purge path only.
6. Admin user delete drops the per-dataset vision collection and legacy points of owned datasets and, since the
   review fixes (finding 3), of fork-profile datasets the user created in other tenants (`dataset.TenantID`).
7. `Guard`/`holdConfiguredGuard` unchanged. Chunk-level vision operations (inv 167/168) are out of scope.

## Accounting pin

`TestVisionLifecycleNeverTouchesDocumentCounts` (purge) and `TestDocumentStatusToggleMirrorsToVisionPoints` (toggle,
both directions) assert `chunk_num`/`token_num` are untouched after the vision steps ran.

## Tests added

- qdrant: `vision_lifecycle_test.go` (stateful fake that evaluates must/has_id filters).
- forkrun: `purge_test.go` (vision purge, failures, engine-held store, gates, counts).
- service/document: `document_vision_status_test.go`; service/dataset: `crud_vision_delete_test.go`.

## Mutation table (each applied alone, relevant packages run, file restored)

| # | Mutation | Result |
|---|---|---|
| M1 | purge skips the legacy doc delete | killed (TestDeleteVisionDocumentPointsCoversBothCollections) |
| M2 | legacy delete does not verify survivors | killed (TestDeleteLegacyDocumentPointsFailsWhenPointsRemain); first run SURVIVED, test added |
| M3 | per-dataset delete does not verify | killed (TestDeleteVisionDocumentPointsFailsWhenPointsRemain); first run SURVIVED, test narrowed |
| M4 | legacy image refs scoped by kb_id too | killed (TestVisionDocumentImageIDsReadsBothCollections) |
| M5 | dataset drop skips legacy points | killed (TestDropDatasetVisionDropsOwnCollectionAndLegacyPoints) |
| M6 | legacy availability scoped by kb_id too | killed (TestSetVisionDocAvailabilityBothDirections) |
| M7 | availability always 1 | killed (same test, disable direction) |
| M8 | per-dataset availability drops doc scope | killed (same test, other document changed) |
| M9 | legacy doc delete accepts empty doc id | killed (TestDeleteLegacyDocumentPointsIsDocScopedAndLegacyOnly) |
| M10 | purge ignores vision delete error | killed (TestPurgeDocumentVisionFailuresKeepTheLedger) |
| M11 | purge ignores vision image refs | killed (TestPurgeDocumentRemovesVisionPointsAndImages) |
| M12 | vision image refs not read | killed (same) |
| M13 | purge skips vision point delete | killed (same) |
| M14 | image name without bucket prefix accepted | killed (TestPurgeDocumentFollowsTheFork, ...RemovesVisionPointsAndImages) |
| M15 | purger ignores the engine's store | killed (TestPurgerTakesTheVisionStoreFromTheEngine) |
| M16 | toggle skips fork-profile gate | killed (TestDocumentStatusToggleSkipsVisionForPlainDatasets, gate test) |
| M17 | dataset drop skips fork-profile gate | killed (TestDeleteDatasetWithoutForkProfileNeverReachesVision, gate test) |
| M18 | batch toggle call removed | killed (TestDocumentStatusToggleMirrorsToVisionPoints) |
| M19 | batch toggle error swallowed | killed (TestDocumentStatusToggleReportsVisionFailure) |
| M20 | dataset delete skips the vision drop | killed (TestDeleteDatasetDropsVisionData) |
| M21 | vision points deleted before text rows | killed (TestPurgeDocumentRemovesVisionPointsAndImages) |

`updateDocumentStatusOnly` (single-document path) has no direct test; its call is the same helper.
