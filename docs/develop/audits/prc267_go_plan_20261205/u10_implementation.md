# P-RC267 U10 implementation record (2026-12-07)

Implements `u10_design.md` r1 (§1 rows G, E1-E5, I1, I2 (a)-(e), T1; §3 pins U1-U12 with the r1 construction rules; §4)
on `prc267/go` from `da2ed8eba`, in one code commit, `38f456a08`. Scope: `internal/forkquery/labdata/` only.
Nothing was deployed, no lab data or container was touched, and neither the main checkout nor production was touched.
The Go tests ran only through `docker/go-lab-test.sh` (the offline builder, `--network none`), under the `build-u2adm`
lock.

## Impact (before any edit, at `da2ed8eba`)

`codegraph callers` in the worktree, then `git grep` over every `.go` file (all build tags) for direct calls and
method values. Serena was not run: it is not in this agent's tool set. The grep for method values
(`\.Stores\b[^(]`, `visionCollection\b[^(]`, `mapKnowledgebase\b[^(]`, `\.plan\b[^(]`, `\.snapshot\b[^(]`,
`\.exportStores\b[^(]`) found only the `Manifest.Stores` field, not the method.

| Symbol | Callers found | Delta against the brief and design |
|---|---|---|
| `visionCollection` | `Selection.Stores` `selection.go:86`, `exportStores` `export.go:886`, `mustVisionCollection` `selection_test.go:127` | none (callers of `mustVisionCollection`: `importer_test.go:49,582`, `fakes_test.go:399`, `export_speed_test.go:377`) |
| `Selection.Stores` | `snapshot` `export.go:430`, `exportStores` `export.go:859`, `mustStores` `selection_test.go:117`, `TestSelectionStoresRefuseADatasetWithoutAnID` `:139` | none |
| `mustStores` | `selection_test.go:41,52`, `fakes_test.go:408`, `export_speed_test.go:373`, `export_test.go:236,312`, **`newSnapshotFixture` `export_snapshot_test.go:33` and `TestSnapshotDigestsVisualGraphSources` `export_snapshot_test.go:164`** | **delta:** the two `export_snapshot_test.go` callers are missing from the brief and design T1 |
| `mapKnowledgebase` | `plan` `importer.go:645`, `TestMapKnowledgebase` `columns_test.go:55,96,103,108`, `TestImportedResourcesCarryTheirOwner` `resource_owner_test.go:20` | none |
| `Importer.plan` | `run` `importer.go:397`; tests `assertEmpty` `importer_test.go:28`, `TestImportResumesAfterAFailedWrite` `:152`, `TestImportRecoversFromATornJournalLine` `:255`, `snapshot` helper `:314`, `TestImporterRefusesABadExport` `:712` | none |
| `Exporter.snapshot` | `run` `export.go:299,331`; `TestSnapshotRecordsAndRefusesDatasetTasks` `export_snapshot_test.go:60,88,117`, `TestSnapshotRefusesAnUnreadableTaskCount` `:282`, `export_test.go` snapshot tests | none |
| `Exporter.exportStores` | `run` `export.go:316` | none |
| `fixtureKnowledgebaseRow` | 13 sites in `columns_test.go`, `export_test.go`, `export_speed_test.go`, `export_snapshot_test.go`, `fakes_test.go:352,360`, `import_linked_file_test.go`, `importer_test.go:666`, `resource_owner_test.go:18` | none; seeding `"vision_generation": "0"` in the fixture covers them all |
| `labdata.Import` / `Export` outside the package | none (`git grep 'forkquery/labdata"'` outside the package is empty); `Import` is called only by `TestManualImportLab` (`manual` tag) | none |

### Writers the new refusals reach

- **G in E3/E4** (`rowVisionGeneration` via `visionGenerations`): `Exporter.snapshot` (before and after) and
  `Exporter.exportStores`, both under `Exporter.run` ← `Export`. The export writes only to its own directory; production is read-only.
- **G in I1 and I2** (`mapKnowledgebase`, `checkVisionCollections`): `Importer.plan` ← `Importer.run` ← `Import`.
  `plan()` runs **before the mode switch** (`importer.go:397`), so both refusals also apply to `ModeResume` and
  `ModeRollback`. That is the design's intent for import. For resume and rollback, see Open risks.

## Baseline (before any edit, at `da2ed8eba`)

`flock …/.unit.lock env GO_LAB_BUILD=…/build-u2adm LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision bash docker/go-lab-test.sh -v ./internal/forkquery/labdata/`
→ exit 0; `=== RUN` 104, `--- PASS` 104, `--- FAIL` 0, `--- SKIP` 0; `ok ragflow/internal/forkquery/labdata`.

## Changes (commit `38f456a08`)

| Design row | Site | Change |
|---|---|---|
| G | `columns.go` `rowVisionGeneration(Row) (int64, error)` | The one strict parse. It refuses a missing key ("column vision_generation missing"), NULL, `""` and non-integers (`ParseInt`), and values `< 0` and `> qdrant.MaxVisionGeneration`. The range check runs on the `int64`. `visionGenerations([]Row)` maps id → generation for E3/E4. `colReader.visionGeneration()` marks the column used, appends the error and narrows to `int32` only after G has accepted the value |
| E1 | `selection.go` `visionCollection(tenant, kb, generation)` | passes the generation to `qdrant.VisionName` |
| E2 | `Selection.Stores(generations map[string]int64)` | a dataset absent from the map → `dataset %q: no vision generation for dataset %s`, checked before the codec |
| E3 | `Exporter.snapshot` | `visionGenerations(kbs)`, using the snapshot's own `selectDatasetStates` rows |
| E4 | `Exporter.exportStores` | `visionGenerations(e.tables["knowledgebase"])` for `Stores` and the vision-settings lookup |
| E5 | `ColumnMaps["knowledgebase"]` | names "vision_generation copied (the exported vision collection names carry it)" |
| I1 | `mapKnowledgebase` | `VisionGeneration: c.visionGeneration()` |
| I2 | `Importer.checkVisionCollections(tenantID, kbs)`, called in `plan()` right after the dataset loop | (e) `kb.TenantID == tenant.ID`; (a) exactly one `vision` store per dataset, and its collection equals `VisionName(tenant, kb, kb.VisionGeneration)`; (c) that name is a `Collections` key; (d) every `vision` store names an imported dataset; (b) every `IsVisionCollection` key of `Collections` is an expected name |
| T1 | tests | The fixture row gains `"vision_generation": "0"`. `mustStores`/`mustVisionCollection` take the generation, and `generationsAt(sel, g)` is added. `buildExportTables` builds `Before`/`After`, the vision info key and the stores from the **edited** `tables["knowledgebase"]` row. `newSnapshotFixtureAt(t, kb, vg, generation)` seeds the fake Qdrant at a given generation, and `newSnapshotFixture` seeds at the row's strict generation. `newLabFixtureOf(t, export)` is added. `kbIncludedChanges` gains `vision_generation` |

## Pins (design id → real test)

New pins are in `vision_generation_test.go` unless named otherwise.

| Pin | Cell | Test |
|---|---|---|
| U1 | export at g0: stores, counts, info, settings lookup use `…_vision`; import round trip | `TestExportImportCarryTheVisionGeneration/g0` |
| U2 | export at g3: vision store, Before/After vision count, the only vision `Collections` key, `VisionSettings`, every production-Qdrant vision request use `…_g3_vision` (only g3 is seeded, so any g0 read 404s) | `TestExportImportCarryTheVisionGeneration/g3` |
| U3 | export, row without the column or unparsable → refuses | `TestSnapshotReadsTheVisionGenerationStrictly` (cases missing, NULL, empty, not a number) |
| U4 | generation bump between snapshots → refused by the compare | `kbIncludedChanges["vision_generation"]` in `TestCompareSnapshots`, `TestCheckCachedRows` and `TestLoadExportRefusesWithoutProof`; plus `TestSnapshotRefusesAVisionGenerationBump`, which seeds g4 so the after snapshot succeeds, asserts that it counted the g4 collection, and asserts that the compare reports `columns changed: vision_generation` |
| U5 | import, `vision_generation = 3` → lab row 3 | `TestMapKnowledgebaseReadsTheVisionGeneration` (case "3"); DB read-back in `TestExportImportCarryTheVisionGeneration/g3` |
| U6 | import, column missing → "column vision_generation missing"; -1, > MaxInt32 refused | `TestMapKnowledgebaseReadsTheVisionGeneration` |
| U7 | `Stores` names g0, `Collections` holds g3, row at g3 → I2(a) | `TestImportRefusesVisionCollectionsNotTheDatasets/U7_store_named_g0,_row_at_g3` |
| U7b | extra vision `Collections` key of no dataset → I2(b) | `…/U7b_a_vision_collection_of_no_dataset` |
| U7c | no vision store → I2(a) | `…/U7c_no_vision_store` |
| U8 | round trip at g3: export on fakes → import → lab `knowledgebase.vision_generation == 3`, profile `vision_settings`, the only lab vision collection is g3 with its point | `TestExportImportCarryTheVisionGeneration/g3` |
| U9 | `Stores` with a dataset missing from the map → error | `TestSelectionStoresRefuseADatasetWithoutAGeneration` (`selection_test.go`). `TestSelectionStoresRefuseADatasetWithoutAnID` now passes a map entry for the empty id and asserts the codec's "dataset id" text |
| U10 | G table: missing, NULL, `""`, `"abc"`, `-1`, `2147483648`, `4294967296` refused with their exact text; `0`, `3`, `2147483647` accepted | `visionGenerationCases`, run through I1 (`TestMapKnowledgebaseReadsTheVisionGeneration`, direct `mapKnowledgebase`, so I2's codec cannot mask a missing range check) and through E3 (`TestSnapshotReadsTheVisionGenerationStrictly`, a real `snapshot` over prodSQLite, with the accepted generation's collections seeded) |
| U11 | two datasets at g0 and g3 | export: `TestExportKeepsEachDatasetsGeneration` (`selectScope` → `snapshot` → `exportStores` over prodSQLite and the fake Qdrant: per-dataset vision counts, vision stores, `Collections` vision keys = {g0 of kb1, g3 of kb2}, `VisionSettings` of both). Import: `TestCheckVisionCollectionsKeepsEachDatasetsGeneration`. Selection: `TestSelectionStoresCopyTheVisualGraphOnlyWhereEnabled` now puts `tcm` at g3 |
| U12 | (c) expected name missing from `Collections`; (d) vision store for an unselected dataset; second vision store for the dataset; (e) `kb.tenant_id` ≠ tenant | `…/U12c_the_vision_collection_not_in_Collections`, `…/U12d_a_vision_store_of_an_unselected_dataset`, `…/U12_two_vision_stores_of_the_dataset`, `…/U12e_a_dataset_of_another_tenant` |
| E5 | `ColumnMaps["knowledgebase"]` names the column | `TestMapKnowledgebaseReadsTheVisionGeneration` (last assertion) |

Construction rules (r1), as built:
- Every U7/U7b/U7c/U12 case runs through `lab.run(t, ModeImport)` on an export from `buildExportTables`, and asserts the exact I2 message. `assertUntouched` then checks: no journal (`os.IsNotExist`), 0 collections, 0 upserts, 0 objects and 0 rows in each of the 17 lab tables.
- Each case breaks exactly one condition. Two controls (`control_g0`, `control_g3`) import the unmutated g0 and g3 exports.

## Final run (worktree = `38f456a08`)

- Full package: `t.sh postcommit -v -count=1` → exit 0; `=== RUN` 123, `--- PASS` 123, `--- FAIL` 0 (baseline 104 + 19 new RUN lines: 8 new tests, 11 subtests).
- Anchored pin run:
  - Regex: `-run '^(TestExportImportCarryTheVisionGeneration|TestMapKnowledgebaseReadsTheVisionGeneration|TestSnapshotReadsTheVisionGenerationStrictly|TestSnapshotRefusesAVisionGenerationBump|TestExportKeepsEachDatasetsGeneration|TestCheckVisionCollectionsKeepsEachDatasetsGeneration|TestImportRefusesVisionCollectionsNotTheDatasets|TestSelectionStoresRefuseADatasetWithoutAGeneration|TestSelectionStoresRefuseADatasetWithoutAnID|TestSelectionStoresCopyTheVisualGraphOnlyWhereEnabled|TestCompareSnapshots|TestCheckCachedRows|TestLoadExportRefusesWithoutProof|TestImportedResourcesCarryTheirOwner|TestMapKnowledgebase)$'`
  - Result: exit 0; `=== RUN` 26, `--- PASS` 26 (15 top-level tests, 11 subtests).
- `gofmt -l` (host `/home/jo/.local/bin/gofmt`) over the 12 changed files: empty. One alignment fix was needed in `export_test.go` and `export_speed_test.go` before the commit.

## Mutants

Each mutant is a scratchpad copy of one file, overlaid read-only with
`BUILDER_EXTRA="--mount type=bind,src=<copy>,dst=/src/internal/forkquery/labdata/<file>,readonly"`. Each was run with
`-v -count=1` on the full package against the final pin set. The worktree was never mutated.

- All 23 mutants are killed. Counts per mutant are from its own full-package log: `=== RUN` and `--- FAIL` lines (parent tests and subtests both count).
- None left `[build failed]` in its final run. M06's first copy did not compile (the `qdrant` import became unused); it was fixed with `_ = qdrant.MaxVisionGeneration` and rerun.
- Every kill below cites a `--- FAIL` line of a design pin.

| # | Mutant (design list) | RUN / FAIL | Killed by (`--- FAIL`) |
|---|---|---|---|
| M01 | E1 literal 0 restored (r0) | 123 / 7 | `TestSelectionStoresCopyTheVisualGraphOnlyWhereEnabled`, `TestExportImportCarryTheVisionGeneration/g3`, `TestCheckVisionCollectionsKeepsEachDatasetsGeneration`, `TestImportRefusesVisionCollectionsNotTheDatasets/control_g3` (+`U12c`) |
| M02 | E3 reads a constant 0 (r0) | 123 / 5 | `TestExportImportCarryTheVisionGeneration/g3` (404 on the g0 count), `TestSnapshotReadsTheVisionGenerationStrictly` (all refused cases accepted; 3 and MaxInt32 404), `TestSnapshotRefusesAVisionGenerationBump`, `TestExportKeepsEachDatasetsGeneration` |
| M03 | I1 `c.drop("vision_generation")` instead of reading (r0) | 123 / 7 | `TestMapKnowledgebaseReadsTheVisionGeneration` (every case), `TestExportImportCarryTheVisionGeneration/g3` (I2: "… _g3_vision does not match … generation 0"), `TestImportRefusesVisionCollectionsNotTheDatasets/control_g3`, `/U7_store_named_g0,_row_at_g3`, `/U12c_the_vision_collection_not_in_Collections` |
| M04 | I2 deleted (r0) | 123 / 8 | `TestImportRefusesVisionCollectionsNotTheDatasets/U7_store_named_g0,_row_at_g3`, `/U7b_a_vision_collection_of_no_dataset`, `/U7c_no_vision_store`, `/U12c_the_vision_collection_not_in_Collections`, `/U12d_a_vision_store_of_an_unselected_dataset`, `/U12_two_vision_stores_of_the_dataset`, `/U12e_a_dataset_of_another_tenant` |
| M05 | E2 falls back to g0 for an absent dataset (r0.1) | 123 / 1 | `TestSelectionStoresRefuseADatasetWithoutAGeneration` |
| M06 | range check removed (r0.1, "I1's range check"; in this implementation it lives in G) | 123 / 2 (rerun) | `TestMapKnowledgebaseReadsTheVisionGeneration` (-1, MaxInt32+1, 1<<32 mapped), `TestSnapshotReadsTheVisionGenerationStrictly` (refused by the codec with a different text, not G's) |
| M07 | `:886` settings lookup passes 0 (r0.1) | 123 / 3 | `TestExportImportCarryTheVisionGeneration/g3` ("vision collection has no vision_dense vector"), `TestExportKeepsEachDatasetsGeneration` |
| M08 | I2(a) deleted, (b) kept (r0.1) | 123 / 4 | `…/U7_store_named_g0,_row_at_g3`, `…/U7c_no_vision_store`, `…/U12_two_vision_stores_of_the_dataset` |
| M09 | I2(b) deleted, (a) kept (r0.1) | 123 / 2 | `…/U7b_a_vision_collection_of_no_dataset` |
| M10 | E5 text does not name the column (r0.1) | 123 / 1 | `TestMapKnowledgebaseReadsTheVisionGeneration` |
| M11a | G coerces NULL to 0 (r1) | 123 / 2 | `TestMapKnowledgebaseReadsTheVisionGeneration` (NULL), `TestSnapshotReadsTheVisionGenerationStrictly` (NULL) |
| M11b | G coerces `""` to 0 (r1) | 123 / 2 | same two tests (empty) |
| M12 | G narrows to int32 before the range check (r1) | 123 / 2 | same two tests (`1<<32` accepted as 0; MaxInt32+1 reported as -2147483648) |
| M13a | E3 uses the first row's generation for all (r1) | 123 / 1 | `TestExportKeepsEachDatasetsGeneration` (snapshot 404 on kb2's g0) |
| M13b | E4 uses the first row's generation for all (r1) | 123 / 1 | `TestExportKeepsEachDatasetsGeneration` ("…kb1…_g3_vision is absent in production") |
| M13c | I2 uses the first dataset's generation for all (r1) | 123 / 1 | `TestCheckVisionCollectionsKeepsEachDatasetsGeneration` |
| M14 | I2(a) "at least one" (r1) | 123 / 2 | `…/U12_two_vision_stores_of_the_dataset` |
| M15c | I2(c) deleted (r1) | 123 / 2 | `…/U12c_the_vision_collection_not_in_Collections` |
| M15d | I2(d) deleted (r1) | 123 / 2 | `…/U12d_a_vision_store_of_an_unselected_dataset` |
| M15e | I2(e) deleted (r1) | 123 / 2 | `…/U12e_a_dataset_of_another_tenant` |
| M16 | I2 moved after `openJournal` (r1; plan stores the check in a package var, `run` calls it after `open()`) | 123 / 8 | the same seven subtests as M04 (`/U7…`, `/U7b…`, `/U7c…`, `/U12c…`, `/U12d…`, `/U12_two…`, `/U12e…`), each with "the refused import left a journal" |
| M17 | GORM create drops `vision_generation` (`tx.Omit("vision_generation").Create(kb)`) (r1) | 123 / 2 | `TestExportImportCarryTheVisionGeneration/g3` ("lab knowledgebase vision_generation 0, want 3") |
| M18 | (added, advisor) `vision_generation` made volatile in `datasetVolatileColumns` (U4) | 123 / 4 | `TestCompareSnapshots`, `TestCheckCachedRows`, `TestLoadExportRefusesWithoutProof`, `TestSnapshotRefusesAVisionGenerationBump` |

The mutant copies and the per-mutant logs (`run_M*.log`) are in the implementer's session scratchpad, which is not durable.

## Deviations from the design

1. **E4 source.** E4 reads `visionGenerations(e.tables["knowledgebase"])` rather than calling `e.rowByID` per dataset. The source is the same (the exported rows), and so is the error path: a dataset whose row is absent from the map is refused by E2.
2. **U5/U6/U10 test location.** The pins are a new test, `TestMapKnowledgebaseReadsTheVisionGeneration`, rather than an extension of `TestMapKnowledgebase`. `TestMapKnowledgebase` is unchanged; it passes with the fixture now carrying the column.
3. **"I1's range check".** It is G's range check: the design makes I1 read through G, so there is one check. Mutant M06 removes it.
4. **U11 export half.** The export half runs `selectScope` → `snapshot` → `exportStores` rather than the whole `e.run`. A two-dataset `run` would need a second file, folder, f2d and tenant-model chain that U11 does not test. The E3 and E4 first-row mutants both die there.
5. **Round-trip fixture.** The fake production doc_meta collection in `exportOnFakes` is given the same params `buildExportTables` writes for it. Without them the lab import refuses "collection info has no config.params.vectors". This is a fixture gap in the fakes, not a product change: production collections always have params.
6. **U11 import half.** `TestCheckVisionCollectionsKeepsEachDatasetsGeneration` calls `checkVisionCollections` directly, on a hand-built manifest and two `entity.Knowledgebase` values at g0 and g3. No two-dataset import runs through `plan()` or `lab.run`, because `buildExportTables` is a one-dataset fixture. I1 maps row by row (`mapKnowledgebase` per `kbRow`), so it has no cross-row state for a two-dataset import to exercise. The I2 first-dataset mutant (M13c) dies on this test.
7. **M16 construction.** `plan()` holds `kbs` and `tenant` locally, so the "moved after `openJournal`" mutant hands the check to `run` through a package variable.

## Open risks

- **Resume and rollback of an older journal.** `plan()` runs before the mode switch, so I1's required column and I2 also apply to `ModeResume` and `ModeRollback`. A journal written by an import of an export made before this commit would be refused on resume or rollback if that export lacks `vision_generation`. This risk is live. RC-554 refused every export that has the column, so any import journal in the lab came from an export made before the column existed. Resume and rollback of such a journal are now refused, and rolling one back needs a re-export or a manual cleanup. **UNVERIFIED:** whether such a journal exists on disk.
- **No live check.** No real production export was imported, and no lab MySQL integration run was made. The GORM write of `vision_generation` is proven only on the SQLite lab schema (M17). The MySQL column type is the entity's `int32`, as in U1.
- **Serena not run** (not in this agent's tool set). The impact is closed by the package-wide `git grep` for calls and method values, and by the absence of any `labdata` importer outside the package.
- **Manual-tagged tests not compiled** (`export_manual_test.go`, `import_manual_test.go`, `textvectors_manual_test.go`, `//go:build manual`). A grep shows that none of them calls `mustStores`, `mustVisionCollection`, `visionCollection`, `.Stores(`, `newSnapshotFixture` or `buildExportTables`.
- **Codegraph gaps.** The `mustStores` callers in `export_snapshot_test.go` were missing from the brief's impact list. They are covered here.

## Fix round 1 (Neon diff r1)

Neon diff r1 returned SHIP with notes, and the lead verified four items. They are fixed in commit `dc237a4b4`, which touches tests only (`vision_generation_test.go`, `selection_test.go`). No production line changed, so only the new mutants were run. The worktree was never mutated; each mutant was a read-only overlay.

| Item | Change |
|---|---|
| 1. I2 (a) and (e) were applied only to the first dataset, and that mutant survived | `TestCheckVisionCollectionsKeepsEachDatasetsGeneration` gains two negative cases. In both, the dataset later in `sortedKeys(kbs)` order (`fixtureKB2`, asserted to sort after `fixtureKB`) breaks the rule: (a) its store names g0 while its row is at g3; (e) its `TenantID` is another tenant. Each case asserts I2's exact message |
| 2. The E4 settings lookup read the first dataset's collection info, and that mutant survived | `TestExportKeepsEachDatasetsGeneration`: the g3 dataset's `parser_config` now has `vision_quantization` `binary`, and its g3 collection info has `quantization_config` on `vision_dense` and `vision_late`. The test asserts each dataset's own `VisionSettings` (`none` for kb1, `binary` for kb2) |
| 3. E4 swapped for a lax parse | No test, by the lead's decision. The mutant is **equivalent at the run level**. `checkCachedRows` holds `e.tables["knowledgebase"]` equal to the before snapshot's rows, which E3 has already parsed strictly. So any row E3 accepted is the same string E4 reads, and a lax parse cannot see a value the strict parse refused |
| 4. Hygiene | `sortedStrings` now sorts a copy with `sort.Strings`. The doc comments of `mustStores` and `mustVisionCollection` name the generation parameter |

### Mutants (overlay, full package, `-v -count=1`)

| # | Mutant | Pre-fix tests (`38f456a08`) | Fix-round tests (`dc237a4b4`) |
|---|---|---|---|
| M19 | I2 (a) name check and (e) tenant check applied only to the first dataset (`if i == 0 && …` on both) | **survives**: exit 0, RUN 123 / PASS 123 | killed, RUN 123 / FAIL 1: `--- FAIL: TestCheckVisionCollectionsKeepsEachDatasetsGeneration`, `vision_generation_test.go:395: the second dataset's store at another generation: <nil>; want "import: manifest vision collection …_229fa2d4…_vision does not match dataset 229fa2d4… generation 3"` |
| M19e | (e) tenant check only, first dataset only (shows that the (e) assertion bites on its own) | not run | killed, RUN 123 / FAIL 1: `--- FAIL: TestCheckVisionCollectionsKeepsEachDatasetsGeneration`, `vision_generation_test.go:399: the second dataset of another tenant: <nil>; want "import: dataset 229fa2d4… has tenant_id 28ae692a…, the export's tenant is 18ae692a…"` |
| M20 | E4 settings lookup uses the first selected dataset's vision collection (`visionCollection(sel.TenantID, sel.Datasets[0].ID, generations[sel.Datasets[0].ID])`) | **survives**: exit 0, RUN 123 / PASS 123 | killed, RUN 123 / FAIL 1: `--- FAIL: TestExportKeepsEachDatasetsGeneration`, `vision_generation_test.go:328: export stores: export: dataset Psychology vision settings: vision_quantization "none" does not match the collection's vision_dense quantization_config` |

### Runs

- `gofmt -l internal/forkquery/labdata/`: empty.
- Full package, `-v -count=1`, at `dc237a4b4`: exit 0, `=== RUN` 123, `--- PASS` 123, `--- FAIL` 0. The count is unchanged because the new cases are assertions inside existing tests.
