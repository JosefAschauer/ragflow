# P-RC267 Go plan: impact analysis (read-only)

HEAD b91015db0 (Go code identical to 377b42f6f). CodeGraph `impact` counts are at depth 2 and include test functions. Server mode is derived from the package and the entry that constructs the caller (no per-call runtime proof): `service/dataset`, `service/*`, `handler`, `server/api` = `--api`; `ingestion/service`, `ingestion/forkrun`, `ingestion/forkindex` = `--ingestor` (forkrun and forkindex also run in the ForkAbstain mode via `forkrun/abstain.go`); `admin` = `--admin`; `syncer` = `--syncer` (it imports `service/document` and `dao`, reaches none of the symbols below directly). `cmd/ragflow_server.go:599-800` dispatches the modes.

Method-value / callback sites: the targeted grep (`\bsym\b` not followed by `(`) found **no method-value or func-argument uses** of any symbol below except (a) `visionCollection` as an enum value (registry kind, not a function; see G1), (b) two strings in `internal/forksettings/golden_test.go:42,88` that name `qdrant.VisionCollectionNames` as a label, and (c) interface hops that CodeGraph resolves itself (listed). Serena `find_referencing_symbols` was not run (MCP schema deferred; grep for bare identifiers was the substitute).

## G1. Name builders (name_sites.txt, 26 lines, 24 distinct sites)

| Builder (file:line) | Direct callers (non-test) and mode | Impact (depth 2) | Value sites | Tests |
|---|---|---|---|---|
| `qdrant.VisionCollectionNames` vision_lifecycle.go:10 | `Client.DeleteVisionDocumentPoints` :125, `VisionDocumentImageIDs` :156, `SetVisionDocAvailability` :210 (all qdrant; reached by `--ingestor` via forkindex vision gateway and `--api` via service/dataset); `DatasetService.planForkVisionSteps` service/dataset/fork_vision_settings.go:369 (`--api`) | 21 | none (2 label strings in forksettings/golden_test.go) | 2 files direct (forksettings/golden_test.go, service/dataset/fork_vision_settings_integration_test.go) + 7 tests in qdrant/vision_lifecycle_test.go via callers |
| `qdrant.legacyCollectionName` vision_lifecycle.go:17 | `DeleteLegacyDocumentPoints` :95, `DeleteLegacyDatasetPoints` :110 | 8 | none | via vision_lifecycle_test.go only |
| `Client.DropVisionCollection` vision.go:228 (name built inline :232) | `Client.DropDatasetVision` vision_lifecycle.go:196; `forkVisionStore.DropVisionCollection` service/dataset/fork_vision_settings.go:45 (interface hop, `runForkVisionSteps` :486, `--api`) | 12 (Client), 3 (forkVisionStore), 2 (VisionStore iface vision.go:16) | none | fork_vision_settings_test.go, fork_vision_settings_integration_test.go, qdrant/conformance_integration_test.go, qdrant/storage_test.go |
| `labdata.visionCollection` selection.go:26 | `exportStores` export.go:878, `Selection.Stores` selection.go:87 (lab export/import tool; only non-test importer of labdata is service/dataset/crud.go, comment-level) | 16 | none (name collides with `forkquery.visionCollection` constant, a different symbol) | 4 files: labdata/{fakes,export_speed,importer}_test.go, forkquery/gateway_test.go (the last via the other symbol) |
| `forkquery.Registry.build` registry.go:172 (admission names :243, :247 as `add(name, visionCollection)`) | `Registry.Register` registry.go:151; Register callers: `ChatSessionService.forkTurn` chat_fork.go:185 (`--api`), `route.Shell.retrieve` route.go:721 (`--api`), `server/api/fork_retrieval.go:150` builds `NewRegistry` (`--api`); `forkeval/abstain` (ForkAbstain mode) | 3 (build), 16 (const) | `visionCollection` kind used as a value at shapes.go:620, :902; gateway.go:215, :228, :261; gateway_test.go:551, :1839, :1842 | forkquery/gateway_test.go, route/golden_test.go and ~7 other files import forkquery |
| `forkindex.Gateway.initVision` visiongateway.go:55 (check :57 `a.VisionCollection != a.Collection+"_"+a.KBID+"_vision"`) | `forkindex.New` gateway.go:341; New is called from forkrun enrich.go:337, sidecar.go:526, visualgraph.go:201, abstain.go:55,71 (`--ingestor`, ForkAbstain) and tools/golabforkindex/main.go:88 | CodeGraph resolves only New | none | forkindex/visiongateway_test.go (24 tests), gateway_test.go, toc_test.go |
| `Gateway.initEnrichment` enrichment.go:134 (:170 `visionReadName`) | `forkindex.New` gateway.go:331 | as above | none | forkindex tests |
| `Gateway.initVisualGraph` visualgraph.go:166 (:187 `vgVisionReads`) | `forkindex.New` gateway.go:336 | as above | none | forkindex/visualgraph_test.go |
| `Runner.PrepareEnrich` forkrun/enrich.go:105 (:201 `VisionCollection: collection+"_"+kbID+"_vision"`) | `fork_enrichment.go:207` (ingestion/service, `--ingestor`) | see G2 | none | forkrun/enrich_test.go, figure_test.go, extras_test.go |
| `Runner.visionAttempt` forkrun/runner.go:1015 (:1017) | `Runner.run` runner.go:994 (`--ingestor`) | see G2 | none | runner tests |
| `Importer.verify` labdata/importer.go:1226 (:1264 HasSuffix) | `Importer.Run` :1005 (lab-data tool) | 3 | none | importer_test.go |
| qdrant suffix checks (`HasSuffix(collection, "_vision")`): `CreateVisionCollection` connector.go:307; `validatePoint` :354 (:384, :406); `buildPoint` :450; `QueryPoints` :631; `queryFilter` :677; `TextCollection` docengine.go:106; `QueryHybrid` query_advanced.go:21; `QueryVisionCascade` :46; `RetrieveVisionVectors` storage.go:205; `DeleteSparseVectorsByDataset` :390; `validateNamedVectorPatch` :509; `InspectVisionCollection` vision.go:68; `VisionCollectionState` vision.go:192 | through `VisionStore` interface (vision.go:14-34) from forkindex gateway (`--ingestor`) and service/dataset (`--api`); `TextCollection` from engine/fork_qdrant_router.go:101,241,276, qdrant/chunkstore.go:60, labdata/textvectors.go:91 | 7 (Create), 8 (validatePoint, buildPoint, validateNamedVectorPatch), 9 (QueryPoints), 17 (queryFilter), **43 (TextCollection)**, 6 (QueryHybrid), 10 (QueryVisionCascade), 4-6 (others) | none | qdrant/*_test.go, conformance_integration_test.go |

Reading: the suffix is a predicate on a string (14 qdrant functions), not a builder. A per-dataset name format change touches the 3 builders (`VisionCollectionNames`, `Client.DropVisionCollection` inline, `labdata.visionCollection`), 2 admission lines in `Registry.build`, 5 forkindex/forkrun inline concatenations (enrichment.go:170, visiongateway.go:57, visualgraph.go:187, enrich.go:201, runner.go:1017), and the 14 suffix predicates. Only `VisionCollectionNames` is shared; the other builders are independent copies.

## G2. forkTask, FrameKB(s), forkquery.Dataset, registry admission

| Symbol (file:line) | Direct callers and mode | Impact | Value/callback sites | Tests |
|---|---|---|---|---|
| `forkTask` forkrun/runner.go:1098 (builds the sidecar task dict from `in.KB`, `in.Tenant`: kb_id, tenant_id, language, pagerank, embd_id, tenant_embd_id, llm_id, ...) | `Runner.run` runner.go:488, `checkAdmission` :531, `canonicalRange` :557, `PrepareEnrich` enrich.go:182 (all `--ingestor`) | 16 | none | none direct; 5 test files via runner (enrich_test, figure_test, extras_test, runner_test) |
| `route.FrameKB` struct route/frame.go:96 | `frameKB` datasets.go:55,58,62, `FrameKBs` datasets.go:39, `AnswerFrame` forkanswer/contract.go:77, `RetrieveFrame` frame.go:77; golden_test.go:835 | 37 | struct used as a type at forkanswer/contract.go:77, frame.go:77, route.go:691, datasets.go:40,55,58,62 | route/golden_test.go, forkanswer/contract_test.go |
| `route.FrameKBs` datasets.go:39 | `ChatSessionService.forkTurn` service/chat_fork.go:166 (`--api`) | 3 | none | covered via chat_fork_test.go |
| `route.Knowledgebase` (store.go:17, a 10-column projection: `DBStore.knowledgebases` store.go:104 selects explicit columns) | `FrameKBs`, `Shell.retrieve` | not run | none | route golden tests. A new `knowledgebase` column is invisible here unless the select list and the golden are changed |
| `forkquery.Dataset` struct registry.go:33 (ID, TenantID) | constructed at route.go:714 (`Shell.retrieve`) and datasets.go:48 (`FrameKBs`); consumed by `Registry.Register`/`build` registry.go:151/172; `checkScope` route.go:968 | 72 | `[]forkquery.Dataset` at route.go:690, :968; datasets.go:39-41; `e.Datasets = append(...)` registry.go (copy) | chat_fork_test.go (only test importing it by qualified name); forkquery/gateway_test.go (same package) |
| Registry admission registry.go:225-250 (`add` rejects duplicates; names per tenant: `ragflow_<t>`, `ragflow_doc_meta_<t>`, and when `d.Vision` the tenant legacy `ragflow_<t>_vision` and per dataset `ragflow_<t>_<ds>_vision`) | `Registry.build` only | see G1 | `visionCollection` kind compared at gateway.go:215/228/261, shapes.go:620/902 | gateway_test.go:1839-1842 pins the exact name set |
| `labdata.Dataset` selection.go:11 (a different struct) | `selectScope` export.go:365, `Selection` selection.go:21 | 23 | `[]Dataset{...}` in 6 labdata tests | labdata tests |

## G3. Fork-vision lifecycle and row/column mappers

| Symbol (file:line) | Direct callers and mode | Impact | Value/callback sites | Tests |
|---|---|---|---|---|
| `forkrun.DropDatasetVision` purge.go:293 (iface `VisionLifecycle.DropDatasetVision` purge.go:28 -> `qdrant.Client.DropDatasetVision` vision_lifecycle.go:195) | `DatasetService.deleteDataset` service/dataset/crud.go:602 (`--api`); `admin/user_delete.go:455, :471` (`--admin`) | iface 1 hop; Client 2 test callers | none | forkrun/purge_test.go (4 calls), forkrun/forkmode_off_test.go, qdrant/vision_lifecycle_test.go |
| `Client.DropVisionCollection` vision.go:228 | see G1 | 12 | none | 4 files (G1) |
| `Ingestor.completeTask` ingestion/service/ingestion_service.go:1014 | `Ingestor.runTask` :981 (`--ingestor`) | 15 | prose only in tests | complete_task_not_found_test.go, fork_enrichment_test.go, fork_redelivery_test.go, forkrun/enrichment_test.go (4 files) |
| `forkrun.rearmRow` enrichment.go:296 (writes a `task` row via `Updates(map)`: progress, retry_count, progress_msg, chunk_ids) | `EnrichmentRows.Create` enrichment.go:243 only (`--ingestor`; Create is reached from `Ingestor.createEnrichmentRow` fork_enrichment.go:35 and `EnrichmentBackfill.queueSource` enrichment.go:953) | 18 | none | enrichment_run_test.go (1 direct); Create is covered by 12 files (see G4) |
| `forkVisionHeld.applyInTx` service/dataset/fork_vision_settings.go:514 (calls `ReadVisionState` :520, `WriteVisionState` :528) | `updateForkDatasetPass` fork_routes.go:561 (`--api`) | 4 | none | no direct test; through fork_vision_settings_test.go / fork_routes_test.go |
| `labdata.mapKnowledgebase` columns.go:208 (whole-struct build; `c.done()` fails on any prod column not read or in `c.drop(...)`, columns.go:169-181) | `Importer.plan` importer.go:644 (lab-data tool); tests columns_test.go (4 calls), resource_owner_test.go | 10 | none | columns_test.go, resource_owner_test.go |

## G4. `task`-row creators (all write `entity.Task`, table `task`)

| Creator (file:line) | Direct callers and mode | Impact | Value sites | Tests |
|---|---|---|---|---|
| `SQLStore.CreateLedger` forkrun/store.go:51 (iface `Store.CreateLedger` runner.go:123; loop of `tx.Create(row)`) | `Runner.run` runner.go:437 (`--ingestor`) | 3 | iface hop only | record_manual_test.go, runner_test.go (+ 11 files that build `SQLStore{}`) |
| `EnrichmentRows.Create` forkrun/enrichment.go:215 (`tx.Create(&entity.Task{...})` :254; re-arm via `rearmRow`) | `Ingestor.createEnrichmentRow` ingestion/service/fork_enrichment.go:35; `EnrichmentBackfill.queueSource` enrichment.go:953 (`--ingestor`) | 36 | none | 12 files construct `EnrichmentRows{`: forkrun/{enrichment_marker, enrichment_rowscope, enrichment_sweep, enrichment_mysql_integration, enrichment, enrichment_run, enrichment_outage_integration, enrichment_review_r1, enrichment_lockorder_integration, enrichment_recovery}_test.go, ingestion/service/fork_enrichment_test.go, service/dataset/fork_enrichment_marker_test.go |
| `dao.ArmBuild` dao/visual_graph_ledger.go:297 (`Create(&entity.Task)` :313, `OnConflict DoNothing`) | `visualGraphSweep.snapshot` ingestion/service/fork_visual_graph.go:397 (`--ingestor`) | 18 | none | 4 files: dao/visual_graph_ledger_test.go, ingestion/service/fork_visual_graph_test.go, admin/user_delete_vg_test.go, admin/user_delete_refusal_test.go |
| `MemoryTaskDAO.CreateWithTask` dao/memory_task.go:44 (`tx.Create(task)` :56 with a `task_type=memory` Task) | `MemoryMessageService.insertMemoryTask` service/memory_message_service.go:416 (`--api`; task literal at :311) | 9 | none | dao/memory_task_test.go |
| `forkrun.MarkEnrichmentDue` enrichment_marker.go:50 (batch upsert of `[]entity.Task`, `OnConflict DoUpdates` on id) | `markDatasetEnrichmentDue` service/dataset/fork_vision_settings.go:553 (`--api`); `forkPatchEffects.WriteParserConfig` service/document/fork_document_update.go:532 (`--api`) | 32 | none | forkrun/enrichment_marker_test.go, ingestion/service/fork_enrichment_marker_test.go, ingestion/service/forkmode_off_test.go |
| `dao.upsertMarkers` visual_graph_ledger.go:127 (upsert `[]entity.Task`, DoUpdates columns chunk_ids/update_time/update_date/progress_msg[/digest]) | `MarkVisualGraphDue` :173, `BumpPurgeToken` :183 (same file) | 21 | none | dao/visual_graph_ledger_test.go |
| `dao.MarkVisualGraphDue` :164 (wrapper over upsertMarkers; also creators of the marker) | `admin/user_delete.go:1221` (`--admin`), `fork_routes.go:571` (`--api`), `IngestionTaskDAO.Delete` dao/ingestion_task.go:167 (`--api`) | not run | none | visualgraph_test.go, fork_visual_graph_test.go, visual_graph_ledger_test.go |
| `dao.BumpPurgeToken` visual_graph_ledger.go:182 (upsertMarkers + `Create(&row)` for the purge-open row :194) | `forkrun.BumpPurgeTokenUnderFence` purge.go:197, itself called from purge.go:115 (`--ingestor`) and `service/dataset/crud.go:560` (`--api`) | 31 | none | 6 files: dao/visual_graph_ledger_test.go, admin/user_delete_vg_test.go, forkrun/visualgraph_test.go, ingestion/service/fork_visual_graph_test.go, ingestion/service/fork_purge_open_test.go, service/dataset/crud_visual_graph_delete_test.go |
| `TaskDAO.Create` dao/task.go:36, `CreateMany` :42 | Create: 2 test callers only; CreateMany: **0 callers** (dead) | - | none | dao/task_test.go |

The ordinary parse path writes `ingestion_task` (`entity.IngestionTask`), not `task`. Every `entity.Task` writer is in this table, plus test helpers (`ingestion/testutil/helpers.go:220`).

## G5. Whole-struct writes to `entity.Knowledgebase` and `entity.Task`; fork profile DAO

GORM `Create`/`Save` of a struct writes every column; a new field on the struct changes each of these. `Updates(map)` and `Update(col, v)` writes do not.

`entity.Knowledgebase` (internal/entity/dataset.go:150, table `knowledgebase`):

| Writer (file:line) | Form | Mode |
|---|---|---|
| `KnowledgebaseDAO.Create` dao/kb.go:130 | `Create(kb)` whole struct | callers: `DatasetService.CreateDataset` crud.go:278, `CreateForkDataset` fork_routes.go:343 (`--api`) |
| `CreateDataset` crud.go:260 / `CreateForkDataset` fork_routes.go:317 | struct literal builders | `--api` |
| `KnowledgebaseDAO.Update` dao/kb.go:138 | `Save(kb)` whole struct | **0 callers** (grep and CodeGraph) |
| `Importer` importer.go:654 `tx.Create(kb)` from `mapKnowledgebase` | whole struct | lab-data tool |
| `retrievaltest/world.go:101`, `ingestion/testutil/helpers.go:192` | test helpers (non-_test files), `Create` | tests |
| Map/column writes (unaffected): `fork_routes.go:352 Updates(extColumns)`, `KnowledgebaseDAO.UpdateByID` kb.go:143 (caller `UpdateMetadataConfig` metadata.go:175), `migration.go:747 Update("parser_config", ...)`, `admin/user_delete.go:1166 Updates(map)`, `dao/connector.go:369`, `visual_graph_ledger.go:208` | map/column | - |

Reads: `First/Find(&entity.Knowledgebase)` selects all columns, so a missing column on an unmigrated DB fails every read (same hazard as `ingestion_task.pipeline_log_id`, migration.go:471-477). Reader count: 153 test files and the DAO (`kb.go`: 20+ methods) use the struct; `forkTask` (`in.KB.*`), `embeddingID`, `mapKnowledgebase` and the `route.Knowledgebase` projection read named fields only.

`entity.Task` (internal/entity/task.go:22, table `task`):

| Writer (file:line) | Form |
|---|---|
| `forkrun/runner.go:434` -> `CreateLedger` store.go:54 | struct per range, `tx.Create(row)` |
| `forkrun/enrichment.go:254` | `tx.Create(&entity.Task{...})` |
| `forkrun/enrichment_marker.go:66` | `[]entity.Task` upsert (DoUpdates: chunk_ids, update_time, update_date, process_duration, progress_msg) |
| `dao/visual_graph_ledger.go:143` (upsertMarkers), `:191` (purge-open row), `:313` (ArmBuild) | struct literals; upserts update fixed column lists |
| `service/memory_message_service.go:311` -> `MemoryTaskDAO.CreateWithTask` memory_task.go:56 | `tx.Create(task)` |
| `TaskDAO.Create` task.go:37, `CreateMany` task.go:42 | whole struct; effectively unused |
| `ingestion/testutil/helpers.go:220` | test helper |
| Column writes (unaffected): `TaskDAO.UpdateProgress/UpdateChunkIDs/MarkActiveMemoryTaskFailed`, `SQLStore.CompleteRange` store.go:63, `rearmRow` (map), memory_task.go:206/243/285, `ingestion_task` updates | map/column |

There is no `Save(task)` and no struct `Updates(...)` on either entity (the full non-test `.Save(` list was read: only `dao/kb.go:139` touches these types). Test files containing `entity.Knowledgebase{`: 153; `entity.Task{`: 54.

Fork profile DAO (`dao/fork_profile.go`, entity `ForkDatasetProfile` entity/fork_profile.go:16, own table `fork_dataset_profile`, columns kb_id, profile, parser_config, vision_settings, settings_generation):

| Symbol (line) | Direct callers and mode | Impact | Tests |
|---|---|---|---|
| `ForkProfileDAO.GetVisionSettings` :44 | `ReadVisionState` :108; `planForkVisionSteps` fork_vision_settings.go:365 (`--api`); `SQLStore.VisionSettings` forkrun/store.go:94 (`--ingestor`) | 12 | dao/fork_profile_test.go |
| `ReadVisionState` :107 | `applyInTx` fork_vision_settings.go:520 (`--api`) | 19 | dao/fork_settings_generation_test.go, service/dataset/fork_vision_settings_test.go, ..._integration_test.go |
| `WriteVisionState` :123 (`Updates(map{vision_settings, settings_generation})`) | `applyInTx` :528 (`--api`) | 4 | dao/fork_settings_generation_test.go |
| `SetVisionSettings` :60, `SettingsGeneration` :78, `Create` :38 | `fork_routes.go:362`, `labdata/importer.go:660-664` | not run | dao/fork_profile_test.go |

No method-value uses of any of these (grep). A new per-dataset state column placed on `fork_dataset_profile` avoids every `knowledgebase`/`task` whole-struct write above; the profile row is already read and written FOR UPDATE inside the settings transaction (comment at fork_profile.go:98-100).

## G6. Migration path for a new column

- `dao/database.go:244` `autoMigrateModels()` lists every entity; `entity.Task` (:259), `entity.Knowledgebase` (:263) and the fork tables (database.go:306-310: `ForkDatasetProfile`, `ForkDocumentConfig`, `ForkObjectInventory`, `ForkEnrichmentDecision`, `ForkResourceHold`) are in it.
- `migrateSchema` database.go:443 (migrate mode only, run under the migrate lock via `withMigrateLock`, database.go:379): `migrateModelTypeLayout` -> `RunMigrations` (manual) -> `migrateIngestionLogRunIdentity` -> `migrateUserTenantDuplicates` -> loop `autoMigrateSafely(ctx, db, m)` over `autoMigrateModels()` (database.go:536; swallows MySQL 1061/1060/1050/1091/1138 and Postgres duplicate-object errors) -> data migrations -> `migrateForkSettingsGeneration` database.go:520 -> `migrateForkSettingsBackfill`.
- Server modes do not run `migrateSchema`: database.go:~385-402 runs `autoMigrateRuntimeModels` (Go-exclusive runtime tables) and `requireForkSettingsBackfill`; `migrateIngestionTaskPipelineLogID` runs on both paths (database.go:419).
- Pattern when AutoMigrate cannot be trusted to add a column (migration.go:471-477, :1458-1473): an explicit helper, `migrator.HasTable` / `HasColumn(&entity.X{}, "col")`, then `db.Exec("ALTER TABLE x ADD COLUMN ... NOT NULL DEFAULT 0")` ignoring `isDuplicateColumnErr`. `migrateForkSettingsGeneration` (migration.go:1464) is the precedent for a fork-owned column (Go-only, no backfill since 0 fits every row); `requireForkSettingsBackfill` (migration.go:1438-1451) makes the server modes refuse to start when the column is missing (`errForkSettingsGenerationMissing`), with `HasColumn` as the check.
- A column on `knowledgebase` or `task` is on a table shared with the Python side: the precedent is `knowledgebase.structure_published` (entity/dataset.go, "No Go code writes it"; sidecar `vision_sidecar/test_canonical_answer.py:439-577` pins it in the lab-gap schema), reached by AutoMigrate only (no explicit helper). Per CLAUDE.md the shared-schema rule applies: the sidecar Peewee models would need the matching column. A new `knowledgebase` column also requires an entry in `mapKnowledgebase` (read or listed in `c.drop`) because `colReader.done()` rejects any production column not in the map; this matters only if production gains the column, not for a lab-only column.
- A column on `fork_dataset_profile` follows `settings_generation` exactly: entity field + `autoMigrateModels` (already listed) + an explicit `migrateForkSettings*` helper called from `migrateSchema` (next to database.go:520) + a `HasColumn` refusal in `requireForkSettingsBackfill`.

## Largest blast radii (CodeGraph depth-2 impact)

1. `forkquery.Dataset` 72 symbols; `qdrant.TextCollection` 43; `route.FrameKB` 37; `EnrichmentRows.Create` 36; `MarkEnrichmentDue` 32; `BumpPurgeToken` 31.
2. Struct-level: `entity.Knowledgebase` is used in 153 test files and every `KnowledgebaseDAO` read; `entity.Task` in 54 test files. Whole-struct *writes* are few (Knowledgebase: 3 production sites plus 2 helpers; Task: 6 production sites plus 1 helper, all enumerated in G5).
3. The 5 inline `"_vision"` concatenations in forkindex/forkrun (G1) and the `labdata.visionCollection` / `Client.DropVisionCollection` copies are not routed through `VisionCollectionNames`: only 1 of the 3 builders is shared.

## Impact checked

Commands run from /home/jo/rf/ragflow_go (read-only):
- `codegraph node|callers|impact <sym> [-f <file>]` for: VisionCollectionNames, legacyCollectionName, visionCollection (two defs), DropVisionCollection (4 defs), DropDatasetVision, forkTask, FrameKB, FrameKBs, Dataset, completeTask, rearmRow, applyInTx, mapKnowledgebase, newColReader, CreateLedger, Create (enrichment.go, kb.go, task.go, registry-side `Register`, `build`), ArmBuild, CreateWithTask, MarkEnrichmentDue, upsertMarkers, BumpPurgeToken, GetVisionSettings, ReadVisionState, WriteVisionState, UpdateByID, CreateMany, New (forkindex), run, runTask, initVision, initEnrichment, initVisualGraph, PrepareEnrich, visionAttempt, and the 13 qdrant suffix-predicate functions plus `verify`.
- Value-site grep per symbol: `grep -rnE "\bSYM\b" --include=*.go internal cmd | grep -vE "\bSYM\("` (helper script in the session scratchpad); result: no method values or func arguments, only the `visionCollection` enum uses and 2 label strings.
- Test file lists: `grep -rlE "\bSYM\b" --include=*_test.go internal cmd`; `EnrichmentRows\{`, `CreateLedger|SQLStore\{`, `MarkVisualGraphDue`, `entity\.Knowledgebase\{`, `entity\.Task\{` counts.
- Writers: `grep` for `\.Save\(` (full non-test list), `\.Updates\(` with non-map arguments, `entity\.(Task|Knowledgebase)\{[A-Za-z]` literals, `Create\(&?(kb|task|row|...)\)`, multi-line literal starts.
- Reads (`sed -n`) of: name_sites.txt, vision_lifecycle.go, vision.go, selection.go, registry.go:225-260, enrichment.go:215-330, enrichment_marker.go:40-90, visual_graph_ledger.go:120-330, dao/task.go, dao/kb.go:105-175, dao/fork_profile.go, entity/{dataset,task,fork_profile}.go, dao/database.go:235-590, dao/migration.go:466-502 and :1425-1520, labdata/columns.go:165-260, route/store.go:100-125, forkrun/runner.go:425-445 and :1090-1125.
- Mode derivation: `cmd/ragflow_server.go` dispatch lines 599-800 and package import lists of `internal/syncer` and `internal/admin`.

### r3c additions (neon r3, 2026-12-05)

- `Ingestor.runDocumentTask` (func field, `ingestion_service.go:148`): 1 production assignment (`:237`), 1 call (`:944`), 63 references in `internal/ingestion/service/*_test.go`. So r3c keeps its signature and adds a pending slot `pendingVisionStamp` beside `pendingEnrichment` (`fork_enrichment.go:45`). The clear sites are `ingestion_service.go:944-946` and `:981-984`, plus the new mismatch branch.
- `DatasetService.updateDatasetPagerankChunks` (`update.go:594`): 2 callers, `updateForkDatasetPass` (`fork_routes.go:746`) and `UpdateDataset` (`update.go:519`). The RC-377 port changes only the fork caller.
- `IngestionTaskService.MarkCompleted` / `transition` / `emitLifecycleEvent` (`ingestion_task_service.go:584-598`, `:842-863`, `:172`): the new `MarkCompletedIfGeneration` sits beside them. `GetByIDForUpdate(ctx, tx, …)` and `UpdateStatusIfCurrent(ctx, db, …)` (`dao/ingestion_task.go:64`) take a transaction handle.
- `install_kb_adapters` (`canonical_query.py:529`): `kb_get_by_ids` raises for an id outside the frame (`:539`); the new `get_vision_generations` does not.

Not done: Serena `find_referencing_symbols` (MCP schema deferred, not loaded); CodeGraph impact for `MarkVisualGraphDue`, `SetVisionSettings`, `route.Knowledgebase`; no runtime verification of mode reach.
