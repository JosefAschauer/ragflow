# U10 design: the lab-data export and import carry the vision generation (P-RC267, lab Go)

Lead draft r0, 2026-12-07, written against `prc267/go` at `c98933be5`. U9 does not touch `internal/forkquery/labdata/`, so the line references hold at `8922daaa0`.

Inputs:
- PLAN U10 row (`PLAN.md:434`), its acceptance (`:471`), D2 (`:160-175`) and C3 (`:579`);
- the explorer enumeration `u10_enum.md` (haiku explorer, read-only). The lead spot-checked its load-bearing claims (§0).

Status: **r1, closed for implementation.** Neon design r1 (`u10_design_neon_r1.md`, 640 s) gave APPROVE WITH CHANGES with 5 findings. The lead verified each against the code, and all are folded in as the rows marked "r1".
- The r0.1 lead amendments of 2026-12-07 (made after the advisor's pre-review check) are marked "r0.1".
- Next: one implementer, then a Neon diff review.
- The register entry for the broken import is RC-554 (the old Q2 is answered by it and removed).

## 0a. r0.1 lead checks (2026-12-07, at `2cf43b2fe`)

- **Base.** `git diff c98933be5 2cf43b2fe` is empty for `internal/forkquery/labdata`, `internal/engine/qdrant/vision_name.go` and `internal/entity/dataset.go`.
- **Impact** (`codegraph callers`, worktree index synced, plus `git grep` over every `.go` file, build tags included):
  - `visionCollection`: `Stores` (`selection.go:86`), `exportStores` (`export.go:886`), `mustVisionCollection` (`selection_test.go:127`);
  - `Selection.Stores`: `snapshot` (`export.go:430`), `exportStores` (`export.go:859`), `mustStores` (`selection_test.go:117`), `TestSelectionStoresRefuseADatasetWithoutAnID` (`:139`);
  - `mapKnowledgebase`: `plan` (`importer.go:645`), `TestMapKnowledgebase` (`columns_test.go:55,96,103,108`), and **`TestImportedResourcesCarryTheirOwner` (`resource_owner_test.go:20`)**, which T1 did not list. Its fixture row must carry the column too.
  - No importer path computes a vision name. The importer takes every name from the manifest (`assertAbsent` `importer.go:935`, `write` `:971`, `verify`, `rollback`). The enum's summary line "the import-side verify inherits g0" is wrong; its row 1.g is right.
- **Codec parity with prod.** Prod `vision_index_name` (`rag/utils/vision_rag.py:128-147`) builds `ragflow_{t}_{kb}_vision` at 0 and `ragflow_{t}_{kb}_g{N}_vision` for N ≥ 1, with the bound 0..2147483647. It uses the same parse regex as Go `vision_name.go:31`, and the shared golden is `rc267_vision_collection_name_golden.json`. So E1 names exactly the collection prod writes.
- **I2 is implementable.** Each `Store` carries `DatasetID` (`selection.go:73-79`), and the manifest's `Stores []StoreResult` embeds the `Store`. `plan()` maps every dataset (`importer.go:624-646`) and runs before `assertAbsent` and `write` (`importer.go:397, 415, 426`).
- **Narrowing.** The entity field is `int32` and `colReader.int64` returns `int64`, so I1 range-checks before the conversion.
- **Monotonic.** Prod only increments `vision_generation`, so the before/after compare (§0) has no A-B-A case on this column.
- **Manifest format.** `ManifestFormat = "labdata-export-3"` (`export.go:174`) stays. An export made today already carries the column (`SELECT *`). An older export without it is refused by I1's explicit "column vision_generation missing". A format bump would also refuse today's exports, which are correct.
- **Prod column drift, all strict maps** (explorer, read-only `information_schema` probe of `rf-mysql-1`, 2026-12-07). The 11 maps that call `c.done()` were diffed in both directions against prod's columns.
  - The only drift that refuses an import is `knowledgebase.vision_generation`.
  - No map reads a column that prod lacks.
  - `user` and `tenant_model_instance` use explicit SELECT lists, so drift in those tables is not gated.
  - Value-format drift was not checked.
  - So once U10 lands, RC-554's import refusal is the only column-level blocker, as far as this check can tell.
- **`ColumnMaps` doc** (`columns.go:42-60`) is embedded in every manifest (`export.go:169, 290`). Its `knowledgebase` text must name the new column (E5).

## 0. Hard facts (lead-verified this session)

- **The one name site.** Every labdata vision name comes from `visionCollection` (`internal/forkquery/labdata/selection.go:28-30`). It calls `qdrant.VisionName(tenant, kb, 0)`, a hard-coded g0.
  - It is used by `Selection.Stores()` (`selection.go:83-98`), which is called from `snapshot` (`export.go:430`) and `exportStores` (`export.go:859`).
  - It is used directly by the vision-settings lookup (`export.go:886`).
- **Import strictness.** `mapKnowledgebase` (`columns.go:208-237`) reads or drops each column explicitly. `colReader.done()` (`columns.go:169-181`) fails on any production column that was neither read nor dropped. A column that is read but absent also fails (`columns.go:77`).
- **Prod's schema already has the column** (read-only probe of `rf-mysql-1`, 2026-12-07):
  - `rag_flow.knowledgebase.vision_generation` and `rag_flow.task.vision_generation`, both `int`, default 0;
  - all 26 datasets and all 4658 task rows are at 0;
  - prod `db_models.py:1322,1480`.
  - **So every prod export is refused at import today** (`knowledgebase: production columns not in the column map: vision_generation`). This holds on `prc267/go` and on the main checkout (`spike/go-qdrant-rc1`, same `columns.go`), and the lab-data import from prod is broken now. The failure mode is a refusal, not wrong data.
- **The entity has the field.** `entity.Knowledgebase.VisionGeneration int32` (`internal/entity/dataset.go:204`, U1).
- **The snapshot compares the column.** `selectDatasetStates` is `SELECT * FROM knowledgebase WHERE id IN …` (`statements.go:32`). `DatasetState` compares every column except the volatile ones (`export.go:56-66`), and `compareSnapshots` refuses any difference (`export.go:336-337`, `:594`). So a prod bump during an export already refuses the export.
- **The manifest carries names, not generations.** Its `Collections` keys are collection names (`export.go:161, 879`). The importer recreates each collection under its manifest name and verifies it by that name (`importer.go:972-980, 1265-1271`). Its rollback deletes by journal name (`importer.go:1340-1342`).
- **No `task` rows are imported** (`importer.go:1391`), so C3 does not bind. The importer writes `ingestion_task` and `pipeline_operation_log` rows. Neither table has a generation column (`entity/task.go:39` is on `task`, not `ingestion_task`).
- **Codec:** `qdrant.VisionName(tenant, kb, generation int64)` refuses a generation outside `[0, MaxVisionGeneration]` (`vision_name.go:42-53`; `MaxVisionGeneration = math.MaxInt32`, `:28`).

## 1. Changes

| # | Site | Change |
|---|---|---|
| E1 | `visionCollection(tenant, kb)` | gains `generation int64`, which is passed to `VisionName` |
| E2 | `Selection.Stores()` | gains `generations map[string]int64` (dataset id → generation). A dataset absent from the map is an error ("no vision generation for dataset %s"), not g0 |
| E3 | `snapshot` (`export.go:430`) | builds the map from the `kbs` rows it has just read (`selectDatasetStates`). The value is parsed with the same strict integer parse the import uses; a missing or unparsable value is an error |
| E4 | `exportStores` (`export.go:859`) and the vision-settings lookup (`:886`) | take the generation from `e.rowByID("knowledgebase", id)` (the exported table). Together with E3 this is one source per export, and `compareSnapshots` refuses a difference between before and after |
| G | r1 (Neon F1): one strict parse, `columns.go` | `colReader.int64` returns 0 for SQL NULL and for `""` (`columns.go:94-97`), so it is NOT the strict parse. Add one strict helper that E3, E4 and I1 all use. It refuses: a missing key, NULL, `""`, a non-integer, `< 0` and `> qdrant.MaxVisionGeneration`. The range check comes before the narrowing to `int32`. The I1 call marks the column used, so `done()` stays exact |
| I1 | `mapKnowledgebase` | reads `vision_generation` through G (not `c.int64`) into `kb.VisionGeneration` and refuses a value outside `[0, MaxVisionGeneration]`. **The column is required**: an export without it fails "column vision_generation missing". Reason: prod has the column, and an export made before it existed is a re-export (legacy is liability; no optional-column branch) |
| I2 | `plan()`, after the dataset loop (`importer.go:624-646`), so before `assertAbsent` and any write | r0.1, both directions. (a) Every imported dataset has exactly one manifest store with `Name == "vision"` and its `DatasetID`, and that store's `Collection` equals `VisionName(tenant, kb.ID, kb.VisionGeneration)`. (b) Every manifest `Collections` key that `IsVisionCollection` accepts is one of those expected names. Otherwise it refuses before any write ("manifest vision collection %s does not match dataset %s generation %d" / "manifest collection %s is no selected dataset's vision collection"). This catches a hand-edited or mismatched manifest that would leave the lab row naming a collection that was never created, or would create an orphan vision collection. **r1 (Neon F2) adds these checks**, so the vision keys of `Collections` and the expected names are equal sets:
- (c) each expected name is a `Collections` key;
- (d) every `Name == "vision"` store names an imported dataset;
- (e) `kb.TenantID == tenant.ID`: `plan()` checks tenant, user and selection (`importer.go:578`) but never the dataset row, and the lab readers build names from `kb.TenantID`.

The dataset loop spans `importer.go:624-671` |
| E5 | `ColumnMaps["knowledgebase"]` (`columns.go:43`) | r0.1: the text names `vision_generation` as copied (the export's names use it) |
| T1 | tests | `mustVisionCollection` (`selection_test.go:125`) gains the generation, and the fakes (`fakes_test.go:399`, `export_speed_test.go:377`) seed `vision_generation` on their `knowledgebase` rows. r0.1: so do `fixtureKnowledgebaseRow` and the row in `resource_owner_test.go:20`. **r1 (Neon F5):**
- `fixtureKnowledgebaseRow` is in `testhelpers_test.go:106` and is shared by six test files.
- The `Stores` signature change reaches `mustStores` and its callers (`selection_test.go:41,52`, `fakes_test.go:408`, `export_speed_test.go:373`, `export_test.go:236,312`).
- `buildExportTables` (`fakes_test.go:360`) rebuilds `Before` and `After` from a fresh fixture row, so gN tests need a fixture builder that takes the generation |

Unchanged:
- the manifest format, because the names already carry the generation;
- `IsVisionCollection` (suffix-only, it admits gN);
- the rollback;
- `fork_dataset_profile`: the importer's profile row keeps `settings_generation` at its default; the lab-only column is not in prod. Q4 settled this (r1, below);
- `SetVisionSettings` (V3 of U9).

## 2. Open questions for review

- **Q1.** Does `snapshot`'s count loop need the generation before `e.tables` is filled? E3 reads it from the snapshot's own `kbs` rows, so no.
  - The before and after snapshots each derive their names from their own read.
  - A bump in between changes `vision_generation` in `DatasetState`, and the export refuses.
- **Q2.** (Removed in r0.1: it is answered by RC-554.)
- **Q4** (r0.1, blocks closing the design). How do the lab's U8/U9 converge and purge readers treat an imported dataset at gN?
  - The imported state is: `knowledgebase.vision_generation = N`; the profile's `settings_generation` at its default 0; `vision_settings` from the gN collection's info (`visionSettingsFor`); and no lab collection at any g < N.
  - The readers are `ForkProfileDAO.VisionConvergeRow` / `GetWithVisionGeneration` / `Generations` (`internal/dao/fork_profile.go`), `datasetVisionGeneration` and the purge (`internal/ingestion/forkrun/purge.go:102, 357-386`), and the converge in `internal/service/dataset/fork_vision_converge.go`.
  - Do they treat this state as settled, or as a bump in progress (e.g. a purge or converge that acts on g < N, or a fence that compares `settings_generation` with something the import did not set)?
  - The "Unchanged" list asserts "settled" without evidence.
  - **Answered (Neon r1 F3, Q4; the lead spot-checked `VisionConvergeRow`): settled.** No code change.
    - No reader acts on g < N.
    - `settings_generation` is a lab-local counter and is never compared with `vision_generation`.
    - Converge reads `(tenant, N, config)` and targets gN only.
    - The settings route counts gN plus legacy, and the first change raises `settings_generation` from 0 to 1.
    - The document purge and the availability mirror use `[N]`, because no `task` rows are imported.
    - The dataset drop lists the collections that are actually there.
    - Runs fence against their own snapshot (`0 == 0`, `N == N`).
- **Q3.** Should I2 be kept? It guards a manifest the exporter cannot produce after E1-E4 (the name and the row come from one read).
  - It still catches a stale or edited manifest, at one comparison per dataset.
  - Without I2, such a manifest would import a gN row whose vision data sits under a g0 name the lab never reads.

## 3. Pins (input shape × path)

| # | Cell | Tier |
|---|---|---|
| U1 | export, dataset at g0: the store and settings lookup name `…_vision` (today's behaviour, fixture seeded with 0) | unit (fakes) |
| U2 | export, dataset at g3: the stores, the counts, the collection info and the vision-settings lookup all use `…_g3_vision`; the manifest's `Collections` key is the g3 name | unit |
| U3 | export, a `knowledgebase` row without `vision_generation`, or unparsable → the export refuses | unit |
| U4 | export, the generation changes between the before and after snapshots → "production changed during the export" (the existing compare, now with the column) | unit |
| U5 | import, a prod row with `vision_generation = 3` → the lab row's `VisionGeneration = 3` | unit (`TestMapKnowledgebase` extended) |
| U6 | import, a row without the column → "column vision_generation missing"; a value of -1 or > MaxInt32 → refused | unit |
| U7 | import, a manifest whose vision collection is g0 for a row at g3 → I2(a) refuses before any write (journal empty) | unit |
| U7b | r0.1: import, a manifest with an extra vision-shaped `Collections` key that names no selected dataset's expected collection → I2(b) refuses before any write | unit |
| U7c | r0.1: import, a dataset with no vision store in the manifest → I2(a) refuses | unit |
| U8 | round trip on the fakes at g3: export, then import, then verify the collection under the g3 name | unit |
| U9 | `Stores` with a dataset missing from the map → error, not g0 | unit |
| U10 | r1 (Neon F1, F4.1): G refuses missing key, NULL, `""`, `"abc"`, `-1`, `MaxInt32+1` and `1<<32` (the last wraps to 0 if narrowed first), and accepts `0` and `MaxInt32`. The same table runs through the export path (E3) and through I1 | unit |
| U11 | r1 (F4.2): two datasets at g0 and g3. Export and import keep each dataset's own generation (kills the "first row's generation for all" mutant in E3, E4 and I2) | unit |
| U12 | r1 (F2, F4.3): I2 refuses (c) an expected vision name missing from `Collections`, (d) a vision store for an unselected dataset, a second vision store for one dataset ("exactly one"), and (e) a `kb.tenant_id` other than the tenant's | unit |

r1 test-construction rules (Neon F4):
- **U7:** `Stores` names g0 while `Collections` has g3, so (b) passes and only (a) refuses. Otherwise (a) deleted with (b) kept survives.
- **U4:** covers `vision_generation` in `TestCompareSnapshots`/`TestCheckCachedRows`. If it runs through `e.run`, it seeds the bumped g(N+1) collection, so the refusal is the compare and not a 404 from `Count`.
- **U7, U7b, U7c, U12:** run through `lab.run(t, ModeImport)`. Each asserts that the journal file does not exist (`os.IsNotExist`, because `plan()` runs before `openJournal`) and that no object, collection or SQL row was written.
- **U8:** asserts the lab DB row's `VisionGeneration == 3` and the profile's `vision_settings`, not only the g3 collection.

Every pin is mutation-checked. The mutants are: the literal 0 restored in E1; E3 reading a constant; I1 not reading the column (`c.drop`); I2 deleted.
r0.1 adds these mutants:
- E2 falling back to g0 for a dataset absent from the map (kills U9);
- I1's range check removed (U6);
- the `:886` settings lookup passing 0 on its own (U2's settings assertion);
- I2(a) deleted with (b) kept, and (b) deleted with (a) kept (U7/U7c, U7b);
- E5's text not naming the column (a `ColumnMaps` assertion as in `columns_test.go:31`).

r1 adds these mutants:
- G coerces NULL or `""` to 0 (U10);
- G narrows before the range check (U10, `1<<32`);
- E3, E4 or I2 use the first dataset's generation for all (U11);
- I2(a) "at least one" (U12);
- I2(c), I2(d) and I2(e) each deleted (U12);
- I2 moved after `openJournal` (U7 by `IsNotExist`);
- the GORM create dropping `VisionGeneration` (U8 DB read).

## 4. Steps

One step and one commit: G, E1-E5, I1, I2 and T1, with pins U1-U12. Its failure state: a fake cannot seed a gN collection → stop and report.
