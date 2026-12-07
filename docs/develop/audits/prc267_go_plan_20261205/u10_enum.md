# P-RC267 U10 read-only enumeration: lab-data vision generation (internal/forkquery/labdata)

Worktree: /home/jo/rf/ragflow_go-prc267u0, branch prc267/go. Read only; nothing edited or staged.
Method: `git grep` on the branch's committed tree (not the dirty working copy) for vision/generation/collection/column-map/SELECT patterns across internal/forkquery/labdata and the name codec, then Read of each span. The Grep/Glob tools were not available in this session, so shell `git grep` was used. CodeGraph was not run (the brief's `codegraph callers` was optional and not needed for the enumeration). Serena was not run; labdata sites are literal call sites with no callback or method-value indirection that I saw.

## Summary

- Every vision collection name in labdata comes from one place, `visionCollection` (selection.go:28-30), which hard-codes generation 0 via `qdrant.VisionName(tenant, kb, 0)`. Export and the import-side verify both inherit g0. Nothing in labdata reads a generation.
- `mapKnowledgebase` (columns.go:208-237) reads and drops an explicit list of knowledgebase columns, and `colReader.done()` (columns.go:169-181) rejects any unlisted production column. A prod `knowledgebase` table with `vision_generation` is therefore REJECTED at import (refuse, not silent ignore), and the export carries the column through unmodified.
- The import never writes prod `task` rows (importer.go:1391 says so). It writes new `ingestion_task` and `pipeline_operation_log` rows built from scratch (columns.go:515-524) with no generation field set.
- The manifest has no generation field. It carries collection names as map keys (export.go:161, 879; importer.go:935-978), and the import uses them verbatim. A gN-named collection would round-trip unchanged, but no export site can produce one today (see 1.a).
- The generation-aware helper exists: `qdrant.VisionName(tenant, kb, generation)` (internal/engine/qdrant/vision_name.go:42-53), from commit a71dd656b (U2). labdata does not use the generation argument.

## 1. Every vision name or generation site in internal/forkquery/labdata (non-test)

| # | Site (file:line) | What it does | g0 today? | Read by |
|---|---|---|---|---|
| 1.a | selection.go:28-30 `visionCollection(tenant, kb)` → `qdrant.VisionName(tenant, kb, 0)` | Builds the per-dataset vision name. The literal `0` is the only generation source in labdata. | **Hard-coded g0** (explicit literal) | selection.go:86 (Stores), export.go:886 (VisionSettings lookup), selection_test.go:127 |
| 1.b | selection.go:86-94 `Selection.Stores()` | Emits `Store{Name:"vision", Collection: vision, Filter: VisionFilter(docIDs)}` per dataset. The filter is `doc_id` only (selection.go:62-64), with no generation in it. | g0 via 1.a | export.go:859-863 (exportStores), export.go:896 (exportStore loop) |
| 1.c | export.go:863-880 `exportStores` | `CollectionInfo(store.Collection)`. If the collection is absent it fails with `export: collection %s is absent in production` (export.go:871-872). It writes `qdrant/<name>.info.json` and sets `manifest.Collections[name]=file`. | g0 via 1.a | importer.go:972-980 (reads the manifest entry and recreates under the same name) |
| 1.d | export.go:881-895 VisionSettings loop | `vision := visionCollection(...)` (export.go:886), then `visionSettingsFor(flat, infos[vision])` (export.go:890). The info is looked up by the g0 name. | **Hard-coded g0** | manifest `vision_settings` (export.go:165, 894) |
| 1.e | export.go:936 / 953 `exportStore` scroll | Reads points from `store.Collection` (the g0 name). | g0 via 1.a | batch files |
| 1.f | importer.go:1265-1267 verify | `qdrant.IsVisionCollection(collection)` chooses page size 32. This is a suffix-only test (vision_name.go:118-120) and admits gN names. | Not a builder; accepts any generation | — |
| 1.g | importer.go:1271 verify scroll | Scrolls the collection under its manifest name. | name from manifest | — |
| 1.h | importer.go:1340-1342 rollback | `DeleteCollection(e.Key)`, keyed by the journal's collection name. | journal key | — |
| 1.i | importer.go:1412 rollback refusal text | Names only `textCollection` and `docMetaCollection` in the message, not vision. | — | — |
| 1.j | selection.go:27, 31 `textCollection`, `docMetaCollection` | No generation concept (`ragflow_<tenant>`, `ragflow_doc_meta_<tenant>`). | n/a | — |

Inference (INFERRED, not run): for a dataset whose production vision collection is gN (N>0), the export's g0 name at export.go:867 would not exist in production, so the export would refuse at export.go:871-872. The import would then never see a gN collection. The only way to import a gN name is a manifest written by something other than this exporter. UNVERIFIED by a test run.

Also in scope but not a name builder: `Selection.Stores` copies the visual-graph store into the text collection (selection.go:92), which is generation-free.

## 2. Column maps: knowledgebase, document, task, fork_dataset_profile

### knowledgebase (importer path, importer.go:624-661)

| Step | Evidence | Result |
|---|---|---|
| Row source | statements.go:29, 32 `SELECT * FROM knowledgebase ...` (export); the importer reads the exported `sql/knowledgebase.json` as `Row` (prodmysql.go:17, values as text) | All production columns arrive, including any `vision_generation`. |
| Mapping | columns.go:208-237 `mapKnowledgebase`: reads id, avatar, tenant_id, name, language, description, embd_id, tenant_embd_id, permission, created_by, similarity_threshold, vector_similarity_weight, parser_id, pagerank, status, base model fields (`c.base()`). | Copied (or derived). |
| Drop list | columns.go:224-232: parser_config, doc_num, token_num, chunk_num, the `*_task_id` / `*_task_finish_at` family, visual_graph_task_id, structure_task_id, structure_task_finish_at, structure_published. | Dropped. |
| Strictness | columns.go:233 `c.done()` → columns.go:169-181: any row column not read or dropped becomes an error (`knowledgebase: production columns not in the column map: ...`). | **`vision_generation` is neither read nor dropped → mapKnowledgebase returns an error → import refuses.** |
| `vision_generation` handled? | Not read (columns.go:211-220), not dropped (columns.go:224-232), not in the ColumnMaps doc (columns.go:43). | **No.** |
| Other importer consumers of kb row | importer.go:625 `flatParserConfig(kbRow, "knowledgebase")`, importer.go:629-641 counts and parser config, importer.go:654 `ForkDatasetProfile` built with KbID, Profile, ParserConfig only. | No generation field on this path. |

Answer to "accepted, rejected or silently ignored": **rejected** (error at columns.go:178, surfaced by mapKnowledgebase's `errors.Join`, columns.go:180). Not ignored. Accepted only if a map entry is added.

Export side: the column is exported verbatim into `sql/knowledgebase.json` (export.go:847 writes every `e.tables` entry; export.go:351 stores the `knowledgebase` table). No strictness check on export. Also see `export.go:662` (knowledgebase loop, not inspected in detail).

### document (importer.go:631-640; columns.go:239-262)

Not a generation concern, but the same strictness applies: columns.go:259 drops only `chunk_num`, `meta_fields`, `artifact_enrichment_version`. A prod `document` column that the map does not know would also be rejected.

### task (prod `task` table)

- Export: reads only `SELECT COUNT(*) AS n FROM task WHERE doc_id IN ...` (statements.go:33-34) and `SELECT id, progress, update_time FROM task WHERE id IN ...` (statements.go:38). No `vision_generation`. Refusal on active tasks (export.go:454-458, 516).
- Import: writes NO `task` rows. importer.go:1391 says `"sidecar tasks of imported datasets or documents (... the import writes none)"`. So the binding C3 (`PLAN.md:579`, "if U10 ever imports task rows, it must write the verdict's generation") is NOT triggered today.
- Lab-side rows the import DOES write: `ingestion_task` (columns.go:523-524, fields ID, UserID, DocumentID, DatasetID, Status, ComponentTotal, PipelineLogID, BaseModel) and `pipeline_operation_log` (columns.go:517-522). Neither sets a vision generation. Whether `entity.IngestionTask` has a `VisionGeneration` field, and whether it defaults to 0 in the DB, is UNVERIFIED here (not read in internal/entity). Importer.go:1389 deletes `ingestion_task` rows on rollback.

### fork_dataset_profile (importer.go:654-661)

- Built as `entity.ForkDatasetProfile{KbID, Profile: entity.ForkProfileV1, ParserConfig}` (importer.go:654). No generation.
- `Create` then `SetVisionSettings(ctx, tx, kb.ID, settings)` (importer.go:656-660). The `settings` are the manifest's `VisionSettings[kb.ID]` (importer.go:650-653), which `visionSettingsFor` builds from the four `visioncanonical.VisionSettings` fields (columns.go:464-465: Quantization, SparseMode, SparseModelID, RetrievalID) and returns via `settings.Map()` (columns.go:492). The four-key list is as stated in the brief; `Map()` itself was not read (UNVERIFIED key set, but the struct literal names these four fields).
- `SetVisionSettings` (internal/dao/fork_profile.go:68-81) updates only the `vision_settings` column of `fork_dataset_profile`. It does not touch `knowledgebase.vision_generation`.

Consequence: a dataset's generation is not carried by the import. The `knowledgebase` row would have to carry it (and today the map rejects it). The fork_dataset_profile path has no generation slot.

## 3. Manifest format

- Struct: `Manifest` (export.go:152-~172). Fields include `Format`, `CreatedAt`, `Selection` (type Selection, selection.go:21-24: TenantID, Datasets), `QdrantImage`, `Before`/`After` (Snapshot), `Tables`, `Stores` ([]StoreResult), `Collections map[string]string` (export.go:161), `Digests map[string]string` (export.go:164), `VisionSettings map[string]map[string]string` (export.go:165), `ChunkCounts`, `Objects`, `Ledgers`, `ColumnMaps`, `Files`.
- Written: export.go:1184-1191 (`json.MarshalIndent`, `manifest.json`), after the file hashes are computed (export.go:1166-1180).
- Read: importer.go:433-445 `loadExport` (`os.ReadFile` then `readJSON`), checked against `Format` (importer.go:446) and the `LAB_IMPORT_CONFIRM` sha256 (importer.go:440-442).
- Collection names appear as: `Collections` keys and values (export.go:161, 879), `Digests` keys (export.go:164, 1007), and per-store `Collection` inside `Stores`/`StoreResult` (export.go:435, 995; StoreResult field not read in full, UNVERIFIED).
- Generation appears NOWHERE. There is no field for a vision generation, and `VisionSettings` (export.go:165) keys by dataset id, not generation. `Selection.Datasets` (selection.go:23) carries dataset id, name, doc ids, and a visual-graph flag, not a generation (UNVERIFIED beyond the fields used at selection.go:85-95).

## 4. How the importer reads prod's table schema

- No struct scan. Rows are `Row map[string]*string` (prodmysql.go:17), values in MySQL text protocol form (prodmysql.go:14-16). Access is by column name via `colReader` (columns.go:62-92) or `Row.Val` (prodmysql.go:159-164).
- Column lists are explicit in the three SELECT templates that read the tables the import needs (statements.go:29, 32, 33-38); the `knowledgebase` and `document` selects are `SELECT *`. The import consumes the exported JSON (`sql/<table>.json`), not a live query.
- Acceptance rule: a column is accepted only if the column map reads it or drops it (columns.go:169-181, `done()`). Missing mapped columns are also errors (columns.go:77, `column %s missing`).
- Result for a prod `knowledgebase` with `vision_generation`: **rejected** at import, error text `knowledgebase: production columns not in the column map: vision_generation` (columns.go:178). No fallback. The importer does not check the column's value. (The column's presence alone fails the import, regardless of value.)

## 5. Name builders and the generation-aware helper

- labdata builder: `visionCollection` (selection.go:28-30), calls `qdrant.VisionName(tenant, kb, 0)`. The only labdata call into the codec.
- Codec (package `internal/engine/qdrant`, file `vision_name.go`, added in commit a71dd656b "feat(p-rc267 U2): one vision collection name codec"):
  - `VisionName(tenantID, kbID string, generation int64) (string, error)` (vision_name.go:42-53). g0 gives `ragflow_<tenant>_<kb>_vision`. gN gives `..._g<N>_vision`. Refuses an empty kb and a generation outside [0, MaxVisionGeneration] (vision_name.go:26-28, 43-48).
  - `LegacyVisionName(tenantID)` (vision_name.go:57-59), the tenant-wide name.
  - `ParseVisionName` (vision_name.go:83-104), `OwnsVisionCollection` (vision_name.go:109-112), `IsVisionCollection` (vision_name.go:118-120, suffix only).
  - `VisionCollectionNames(tenant, kb, generation)` (internal/engine/qdrant/vision_lifecycle.go:10-17).
- Generation-aware callers outside labdata (for the U10 design; a sample, not exhaustive):
  - internal/forkquery/registry.go:249-256: `VisionName(tenant, ds.ID, int64(ds.VisionGeneration))` plus legacy.
  - internal/ingestion/forkindex/enrichment.go:170, visiongateway.go:59, visualgraph.go:187-191.
  - internal/ingestion/forkrun/enrich.go:206, runner.go:1042, purge.go:102 (`datasetVisionGeneration`), purge.go:357-386.
  - internal/service/dataset/fork_vision_converge.go:140, fork_vision_settings.go:336.
  - Generation source: internal/dao/fork_profile.go:98-111 `GetWithVisionGeneration` (`knowledgebase.vision_generation`), 128-139 `VisionConvergeRow`, 157 `Generations`.
  - The read-side labdata alternative would be the same codec with the dataset's generation. labdata currently never reads `knowledgebase.vision_generation` anywhere (the only mention is the rejected column).

## 6. Tests covering each site (internal/forkquery/labdata, _test.go)

| Site | Tests |
|---|---|
| 1.a `visionCollection` (selection.go:28-30) | selection_test.go:125-132 `mustVisionCollection` (test helper, g0); used by importer_test.go:49, 582 (fakes at fakes_test.go:399, export_speed_test.go:377). No test passes a non-zero generation. |
| 1.b `Stores` (selection.go:83-98) | selection_test.go:18 `TestSelectionFilters`; selection_test.go:34 `TestSelectionStoresCopyTheVisualGraphOnlyWhereEnabled`; selection_test.go:137 `TestSelectionStoresRefuseADatasetWithoutAnID` (empty kb id error; this is the VisionName kb check). |
| 1.c `exportStores` (export.go:863-895) | export_speed_test.go:362 `TestExportRunOnFakes`; export_test.go:299 `TestExportStoreReadsThroughTheGuard`. |
| 1.d VisionSettings (export.go:881-895) | columns_test.go:201 `TestVisionSettingsFor` (the g0-keyed vision info is built by the test, so generation is not varied). |
| 1.e exportStore scroll | export_test.go:299; export_manual_test.go:27 (manual, production). |
| 1.f verify, IsVisionCollection pageSize (importer.go:1265) | importer_test.go:556 `TestImportVerifyCatchesACorruptedPoint`; importer_test.go:39 `TestImportWritesTheLabAndRollsBack` (asserts the vision collection has 1 point, importer_test.go:49). |
| 1.h rollback DeleteCollection | importer_test.go:347 `TestImportRollbackRefusesOverANewerRun`; importer_test.go:408 `TestImportRollbackRefusesOverLabWork`. |
| knowledgebase map (columns.go:208-237) | columns_test.go:50 `TestMapKnowledgebase` (exact assertion set UNVERIFIED for unknown-column rejection); columns_test.go:113 `TestMapIdentityAndModels`. |
| document map | columns_test.go:12 `TestMapDocument`. |
| ingestion_task / pipeline log build (columns.go:515-530) | columns_test.go:237 `TestFinishedParseMirrorsTheRunner`. |
| fork_dataset_profile + SetVisionSettings (importer.go:654-661) | importer_test.go:39 (writes the lab and asserts the write path). No direct assertion on a generation (none exists). |

Gap check (what a missed site would look like): a grep for `generation`, `_g[0-9]`, `VisionName`, and `visionCollection(` across labdata _test.go files returned only the `mustVisionCollection` call sites above. No labdata test covers a non-zero generation, a prod knowledgebase row carrying `vision_generation`, or a manifest with a gN collection. The missing-test gap is confirmed by that search, not by a test run.

## Unverified / inferred

- UNVERIFIED: whether `entity.IngestionTask` / `entity.Knowledgebase` have a `VisionGeneration` field and its DB default (internal/entity not read).
- UNVERIFIED: `visioncanonical.VisionSettings.Map()` key set beyond the four fields in the struct literal (columns.go:464-465).
- UNVERIFIED: the exact assertions of columns_test.go:50 `TestMapKnowledgebase` (whether it pins the unknown-column rejection).
- UNVERIFIED: no test run was performed (read-only enumeration per brief).
- INFERRED: a gN dataset export refuses at export.go:871-872 (g0 name absent in production). Not executed.
- INFERRED: `ingestion_task` gets DB default 0 for any generation column, since columns.go:523-524 does not set one. Not verified against the schema.
- Scope note: the U9 worktree edits (`internal/ingestion/*`, `internal/service/ingestion_task_service.go`, `internal/dao/*`) were not read for change. The dao reads above (fork_profile.go) are from the committed tree.
