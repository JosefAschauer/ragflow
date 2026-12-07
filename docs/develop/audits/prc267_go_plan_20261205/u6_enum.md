# P-RC267 U6 enumeration: vision lifecycle call sites (2026-12-07, worktree tip `6cbddc28d`)

Written by a read-only explorer agent (CodeGraph `callers`/`node` plus git grep). The lead saved it unchanged in
substance. It is a facts list: it makes no recommendations and is not yet reviewed. UNVERIFIED items are listed at the end.

## Answer

- Production code never passes a generation other than 0 in the lifecycle path: every vision name comes from
  `VisionName(..., 0)` or `VisionCollectionNames`, which hard-codes 0.
- No production lifecycle caller reads `knowledgebase.vision_generation`. The production readers are the forkrun
  run and enrichment paths (`store.go` ProfileSnapshot, `runner.go`, `enrichment.go`, `visualgraph.go`).
- Dataset delete and user delete call `forkrun.DropDatasetVision` **before** their row transaction.
- `qdrant.Client` has no method that lists collections for the vision lifecycle. The only `GET /collections` calls
  are `DocEngine.Ping` (`docengine.go:66-69`) and `ChunkStore.targets` (`chunkstore_search.go:210`).
- No production Python in `vision_sidecar/` (excluding vendor, tests, harness) calls or mirrors these Go paths.

## 1. Callers (production and test)

### `qdrant.VisionCollectionNames` (`internal/engine/qdrant/vision_lifecycle.go:10`, literal 0 at `:14`)
- `internal/service/dataset/fork_vision_settings.go:369` planForkVisionSteps (production)
- `vision_lifecycle.go:128` DeleteVisionDocumentPoints, `:159` VisionDocumentImageIDs, `:213` SetVisionDocAvailability (production)
- `internal/forksettings/golden_test.go:611` runVisionStore; `internal/service/dataset/fork_vision_settings_integration_test.go:68` newQdrantVisionRoute (test)

### `Client.DropVisionCollection` (`internal/engine/qdrant/vision.go:228`, literal 0 at `:232`)
- `fork_vision_settings.go:486` runForkVisionSteps via the `forkVisionStore` interface (production)
- `vision_lifecycle.go:199` Client.DropDatasetVision (production)
- `vision.go:16` VisionStore interface member
- tests: `conformance_integration_test.go:86`, `storage_test.go:373,380`, `fork_vision_settings_integration_test.go:82,311`, fake `fork_vision_settings_test.go:98`

### `Client.DeleteVisionDocumentPoints` (`vision_lifecycle.go:127`)
- `internal/ingestion/forkrun/purge.go:129` EnginePurger.PurgeDocument (production)
- tests `vision_lifecycle_test.go:151,169,210`; fakes `purge_test.go:338` fakeVision, `:707` vgVision, `internal/ingestion/service/fork_purge_open_test.go:78` openPurgeVision

### `Client.VisionDocumentImageIDs` (`vision_lifecycle.go:158`)
- `purge.go:104` PurgeDocument (production)
- test `vision_lifecycle_test.go:218`; fakes `purge_test.go:331`, `fork_purge_open_test.go:75`

### `Client.DropDatasetVision` (`vision_lifecycle.go:198`)
- `purge.go:301` forkrun.DropDatasetVision (production)
- test `vision_lifecycle_test.go:232`; fake `purge_test.go:343`

### `Client.SetVisionDocAvailability` (`vision_lifecycle.go:212`)
- `purge.go:286` forkrun.SetVisionDocAvailability (production)
- tests `vision_lifecycle_test.go:249,262,270,273,286,309`; fake `purge_test.go:347`

### `forkrun.DropDatasetVision` (`purge.go:293`)
- `internal/service/dataset/crud.go:602` deleteDataset (production)
- `internal/admin/user_delete.go:455` deleteExternalData, owned-tenant loop; `:471` other-tenant dataset loop (production)
- tests `purge_test.go:495,518,525,532`, `forkmode_off_test.go:63`

### `forkrun.SetVisionDocAvailability` (`purge.go:278`)
- `internal/service/document/document_dataset_update.go:146` BatchUpdateDocumentStatus; `:217` revertStatusToggle;
  `internal/service/document/document_parse.go:1019` updateDocumentStatusOnly (production)
- tests `purge_test.go:492,515,521,529`, `forkmode_off_test.go:60`

### `EnginePurger.PurgeDocument` (`purge.go:78`) and the `Purger` interface (`runner.go:162`)
Production callers of `Purger.PurgeDocument`:
- `internal/ingestion/forkrun/runner.go:435` Runner.run (prior run's rows or an open purge-open row)
- `internal/ingestion/service/fork_document.go:450` Ingestor.purgeForkDocument, from sweepForkPurges `:422`
- `purge.go:493` Guard.Purge (loop over targets)

`Guard.Purge` production callers: `crud.go:547` deleteDataset; `user_delete.go:347` deleteExternalData;
`document_crud.go:297` deleteDocumentFull; `document_crud.go:362` RemoveDocumentKeepFile; `connector.go:1304`
deleteConnectorDocumentChunks; `fork_document_update.go:405` Reset; `document_parse.go:459` clearParseResults.

Test implementations of `Purger.PurgeDocument`: `purge_test.go:190` countingPurger; `record_manual_test.go:158`
noPurge; `runner_test.go:300` fakePurger, `:552` orderedPurger; `fork_document_test.go:322` recordingPurger;
`fork_enrichment_marker_test.go:149` countingPurger; `fork_visual_graph_test.go:892` syncPurger;
`fork_redelivery_test.go:108` ledgerPurger; `chunk_reparse_test.go:90` parsePurger; `crud_delete_lockorder_test.go:22`
noopForkPurger; `dataset_delete_late_insert_mysql_integration_test.go:28` noopDocumentPurger;
`document_reparse_test.go:105` reparsePurger; `document_test.go:5767` recordingForkPurger.

### Implementations of `forkrun.VisionLifecycle` (`purge.go:25`)
- `*qdrant.Client` through `engineVision` (`purge.go:66`, `VisionStore() *qdrant.Client`)
- fakes: fakeVision (`purge_test.go:331-347`), vgVision (`:707`), openPurgeVision (`fork_purge_open_test.go:75-78`)

## 2. Production callers: what each acts on, row in hand, transaction

| Caller | Acts on | Row / `vision_generation` in hand? | Transaction |
|---|---|---|---|
| planForkVisionSteps `fork_vision_settings.go:356,361` | pending.kbID, pending.tenantID | kb via `kbDAO.GetByID` (`:361`), profile via GetVisionSettings (`:365`); no generation read; names at `:369` | none |
| runForkVisionSteps `:483,486` | tenant, kb from caller | uses plan's `steps.perDataset` | none; under forkSettingsLock from updateForkDatasetVision (`:268`) |
| DeleteVisionDocumentPoints via PurgeDocument `purge.go:128-131` | Guard targets (tenant, kb), doc | no row; targets from GuardForkDocuments' join (tenant_id, no generation) | vision delete outside any tx; ledger delete tx after it (`:151`) |
| VisionDocumentImageIDs via `purge.go:104` | same | no row | none |
| DropDatasetVision in deleteDataset `crud.go:602` | kb.TenantID, kb.ID | `kb` is the argument (`crud.go:523`); forkprofile.Of `:554`; generation not read | before the row tx (`:650-736`); guard held (`:542-546`) |
| DropDatasetVision in deleteExternalData `user_delete.go:455,471` | owned / other-tenant datasets | `data.datasets` loaded earlier; generation not read | before the row tx (deleteUserData `:154` runs it after deleteExternalData) |
| SetVisionDocAvailability `document_dataset_update.go:146` | kb.TenantID, doc.KbID, docID | kb and doc in hand; generation not read | none |
| SetVisionDocAvailability `document_dataset_update.go:217` | values passed in | — | none |
| SetVisionDocAvailability `document_parse.go:1019` | kb.TenantID, doc.KbID, doc.ID | kb and doc; generation not read | none |
| PurgeDocument via purgeForkDocument `fork_document.go:450` | candidate (tenant, kb, doc) from forkPurgeCandidates | UNVERIFIED whether the candidate carries the generation | under HoldRunLease, no DB tx |
| PurgeDocument via Runner.run `runner.go:435` | scope tenant/kb/doc | ProfileSnapshot (`runner.go:317`) returns the generation, not passed to PurgeDocument | none |

## 3. `forkVisionStore` and the settings steps (`internal/service/dataset/fork_vision_settings.go`)

- `forkVisionStore` (`:41`): CollectionExists, DeleteSparseVectorsByDataset, SetVisionQuantization,
  DropVisionCollection, VisionCollectionState (`:42-46`); `*qdrant.Client` implements it; adapter `forkVisionStoreOf` (`:53`).
- planForkVisionSteps (`:356`) builds perDataset and legacy via VisionCollectionNames (`:369`, generation 0); sets
  `steps.drop` (`:414`, `:430`), `steps.wipe` (`:440`, `:447`), `steps.quantize` (`:451`).
- runForkVisionSteps (`:483`): drop (`:486`), quantization on perDataset (`:491`), sparse wipe per `steps.wipe` name (`:497`).
- updateForkDatasetVision (`:263`): plan (`:289`), run (`:293`), second pass (`:296`); only caller UpdateForkDataset (`fork_routes.go:482`).
- U7 deletes: plan `:414`, `:430`, `:440-447`; run `:485-504`.

## 4. Delete paths

### deleteDataset (`crud.go:523`)
1. documents by kb_id (`:533`); GuardForkDocuments (`:542`); `forkGuard.Purge()` (`:547`) purges each fork document.
2. forkprofile.Of (`:554`); with a profile, BumpPurgeTokenUnderFence for the dataset (`:560`).
3. storage objects and bucket (`:564-593`); deleteDatasetEngineData (`:595`).
4. `forkrun.DropDatasetVision` (`:602`); a failure returns before any row removal.
5. visual-graph wipe (`:607-611`); without a fork profile on Qdrant, DropChunkStore (`:617-621`).
6. row transaction `:650`-`:736` (fork profile delete at `:714`).
7. after the commit: wipeVisualGraphAfterDelete (`:740`), dropUpstreamStoreAfterDelete (`:743`).
The guard is released by the defer at `:546`.

### deleteExternalData (`user_delete.go:333`)
1. `forkGuard.Purge()` (`:347`); storage removal (`:359-429`); survivingFileLinks (`:434`); docEngine nil → return (`:439`).
2. owned tenant: dropUserChunkStore (`:449`); DropDatasetVision per owned dataset (`:452-458`); DropMetadataStore (`:462`).
3. other-tenant datasets: DropDatasetVision (`:471`); DropChunkStore on Qdrant (`:479`).
4. document chunks and metadata by doc id (`:496-532`).
deleteUserData (`:154`) calls deleteExternalData before its row transaction (comment `:156-157`).

### Collection listing
No `Client` method lists collections for the lifecycle; `CollectionExists` (`vision.go:39`) checks one name.

## 5. Python under `vision_sidecar/` (excluding `vendor/`)

No production Python calls these paths. Name mirrors only in harness files (`gen_retrieval_goldens.py:304,315`,
`q1_fake_gateway.py:197-255`, `q1e_driver.py:1393`, `q1e_data_gates.py:295`, `f_h_acceptance.py:212`).
`fork_settings_golden.json` names `drop_vision_idx_if_empty` and `_vision` collections (U7/U8 material).

## UNVERIFIED

- Three `EnginePurger.PurgeDocument` test callers CodeGraph omitted (20 of 23 listed).
- Whether `forkPurgeCandidates` (`fork_document.go`) carries the generation.
- The exact line of deleteUserData's row transaction.
- Whether `EnginePurger.Vision` is assigned outside tests.
- Serena was not run; callback and method-value sites were checked only by grep.
