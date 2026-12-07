# U10 diff review, Neon r1 (gemini-4-neon-high), 2026-12-07

Diff `da2ed8eba..38f456a08`. Run: 507 s; default mode, read-only allowlist; 34 read_file calls; 0 denials; tree unchanged. Brief: lead scratchpad `neon_brief_diff.md`.

Lead checks before and after the review:
- Full package re-run by the lead: exit 0, `=== RUN` 123, `--- PASS` 123, `--- FAIL` 0.
- Mutant M14 (I2(a) "at least one") re-run by the lead: RUN 123, FAIL 2 (`U12_two_vision_stores_of_the_dataset`), as the record says.
- **Corrected, 2026-12-07 (advisor):** the first search for `import_journal.jsonl` covered only /home/jo and /tmp, so it missed the real state directories. Neon r1 was given the uncorrected claim as a hard fact. The journals are in `<export>.state` under `/mnt/backup/ragflow-go-lab/exports/`:
  - `2026-10-10-prod3d.state`: the last entry is `rollback all done` (2026-10-11).
  - `2026-10-11-prod4.state`: the last entry is `phase2 done` (2026-10-11). This import was never rolled back.
  - Neither export's `sql/knowledgebase.json` carries `vision_generation` (grep count 0). So after U10, `plan()` refuses a rollback or a resume of the prod4 import ("column vision_generation missing").
  - Decision recorded for U12 (lead): no compatibility branch is added, because that would be a dual path. If the prod4 import ever has to be rolled back with the tool, it runs with the pre-U12 build before the U12 deploy. After U12, the way back is a fresh export and import, or a lab reset.

## Lead validation

| Finding | Verdict | Action |
|---|---|---|
| N1: two-dataset import check is positive-only; an I2(a)/(e) first-dataset-only mutant survives | valid (`vision_generation_test.go:357-374` read) | fix round 1, item 1 |
| N2: E4 lax-parse mutant survives | valid but equivalent at run level (`checkCachedRows` holds `e.tables` equal to the strictly parsed before-snapshot rows) | recorded, no test |
| D2 mutant 3: E4 settings lookup with the first dataset's info survives (same info file for both datasets) | valid (`:294-296` read) | fix round 1, item 2 |
| N3: `sortedStrings` map round-trip | valid, hygiene | fix round 1, item 4 |
| N4: stale doc comments on `mustStores`/`mustVisionCollection` | valid, hygiene | fix round 1, item 4 |

All findings valid; no false claims. Unique finds: the two multi-dataset surviving mutants.

---

## Fix round 1 and closure (lead, 2026-12-07)

- Fix round 1 is test-only: `dc237a4b4` (pins) and `aa5486603` (record). `git diff --stat 38f456a08 HEAD -- internal/ ':!*_test.go'` is empty.
- Lead re-run at `aa5486603`: exit 0, RUN 123 / PASS 123 / FAIL 0.
- Lead re-run of mutant M20 (E4 settings lookup uses the first dataset): RUN 123, FAIL 1 (`TestExportKeepsEachDatasetsGeneration`). The implementer's M19 and M19e are in the record.
- At the advisor's request, a Neon r2 was run after all on `38f456a08..dc237a4b4` (record `u10_diff_neon_r2.md`). Result: 202 s, SHIP, every r1 note resolved, no new findings, tree unchanged. The review cap is reached.
- The `manual`-tagged files compile against the new signatures. Lead run: `BUILDER_EXTRA="-e RAGFLOW_GO_TAGS=manual" go-lab-test.sh -list '.*' ./internal/forkquery/labdata/` lists `TestManualExportProduction`, `TestManualImportLab` and `TestManualDeleteTextVectors`, then `ok ragflow/internal/forkquery/labdata`. The script exits 1 because of the known `deepdoc/native` manual testdata failures, which are unrelated.
- The M06 kill is confirmed from its rerun log: RUN 123, FAIL 2.
- U10 is closed.

## Neon report (verbatim)

**Verdict: SHIP**

All design r1 rows (`G`, `E1`–`E5`, `I1`, `I2(a)`–`(e)`, `T1`) are faithfully implemented in production code, all pins `U1`–`U12` carry real assertions matching the r1 construction rules, and no blocker or required change was found. Four non-blocking notes are recorded below.

---

### Findings

- **UNIT**: [vision_generation_test.go](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/vision_generation_test.go#L354-L374) (design row U11, import half / Deviation 6)
  - **VERDICT**: note
  - **REASON**: `TestCheckVisionCollectionsKeepsEachDatasetsGeneration` calls `im.checkVisionCollections` directly with two hand-built `entity.Knowledgebase` structs and tests only the happy path (`err == nil`). It kills the design mutant M13c (I2 using the first dataset's generation for all, INFERRED), but two minor gaps remain: (1) no two-dataset import runs through `plan()` or `lab.run(t, ModeImport)`, so cross-dataset wiring in `plan()` (not modified by this diff) is not exercised with mixed generations; (2) a synthetic mutant in `checkVisionCollections` that skips I2(a) (`named[0] != name`) or I2(e) after the first dataset in `sortedKeys(kbs)` while still populating `expected` from manifest stores would survive (INFERRED), because all refusal subtests have one dataset and this two-dataset test has no negative case on the second dataset.
  - **EVIDENCE**: [vision_generation_test.go:357-374](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/vision_generation_test.go#L357-L374) (`im.checkVisionCollections(fixtureTenant, kbs)` called directly; only `err != nil` checked).
  - **SCOPE**: [vision_generation_test.go](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/vision_generation_test.go) only (optional negative two-dataset subtest or a two-dataset `plan()` check).

- **UNIT**: [export.go](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/export.go#L868-L875) / [vision_generation_test.go](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/vision_generation_test.go#L223-L241) (design rows G, E4, U10)
  - **VERDICT**: note
  - **REASON**: No test calls `Exporter.exportStores` directly with an invalid `vision_generation` row, so a mutant replacing `visionGenerations(e.tables["knowledgebase"])` in `exportStores` with a lax parse (defaulting missing/NULL/empty/out-of-range values to `0`) would survive all tests (INFERRED). This is non-blocking because design r1 pin U10 explicitly scopes the G table to E3 (`snapshot`) and I1 (`mapKnowledgebase`), and in `Exporter.run` (`export.go:299-316`), `snapshot` (E3) and `checkCachedRows` already validate `e.tables["knowledgebase"]` before `exportStores` runs (INFERRED).
  - **EVIDENCE**: [export.go:868-875](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/export.go#L868-L875); [export.go:299-318](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/export.go#L299-L318); [u10_design.md:119](file:///home/jo/rf/ragflow_go-prc267u0/docs/develop/audits/prc267_go_plan_20261205/u10_design.md#L119) ("The same table runs through the export path (E3) and through I1").
  - **SCOPE**: [vision_generation_test.go](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/vision_generation_test.go) only if direct E4 parse-error coverage is desired.

- **UNIT**: [vision_generation_test.go](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/vision_generation_test.go#L346-L352) (`sortedStrings` helper)
  - **VERDICT**: note
  - **REASON**: `sortedStrings` builds a `map[string]bool` and calls `sortedKeys`, which silently deduplicates as well as sorts. Its only caller passes keys collected from `range e.manifest.Collections` (already unique), so behavior is identical here, but `sort.Strings` (or `slices.Sort`) would be simpler and would not mask duplicates if reused on a slice.
  - **EVIDENCE**: [vision_generation_test.go:330-338](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/vision_generation_test.go#L330-L338), [vision_generation_test.go:346-352](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/vision_generation_test.go#L346-L352).
  - **SCOPE**: [vision_generation_test.go](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/vision_generation_test.go) only.

- **UNIT**: [selection_test.go](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/selection_test.go#L116-L143) (helper comments)
  - **VERDICT**: note
  - **REASON**: The doc comments on `mustStores` ("for a selection whose datasets have ids") and `mustVisionCollection` ("for a dataset with an id") were not updated when the functions gained the `generations`/`generation` parameter and its validity precondition.
  - **EVIDENCE**: [selection_test.go:116-117](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/selection_test.go#L116-L117), [selection_test.go:135-136](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/selection_test.go#L135-L136).
  - **SCOPE**: [selection_test.go](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/selection_test.go) comments only.

---

### Answers to D1–D4

#### D1 — Design r1 conformance (G, E1–E5, I1, I2(a)–(e))

Every row of [u10_design.md](file:///home/jo/rf/ragflow_go-prc267u0/docs/develop/audits/prc267_go_plan_20261205/u10_design.md#L54-L72) is implemented accurately:

- **G** ([columns.go:109-154](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/columns.go#L109-L154)): `rowVisionGeneration` rejects a missing key (`"column vision_generation missing"`), SQL `NULL` (`"column vision_generation is NULL"`), empty or non-integer strings via `strconv.ParseInt(*v, 10, 64)`, and values `< 0` or `> qdrant.MaxVisionGeneration` (`2147483647` in [vision_name.go:28](file:///home/jo/rf/ragflow_go-prc267u0/internal/engine/qdrant/vision_name.go#L28)) on `int64` before `colReader.visionGeneration` narrows to `int32` and marks `c.used["vision_generation"] = true`. `visionGenerations` routes E3 and E4 through the same helper.
- **E1** ([selection.go:28-30](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/selection.go#L28-L30)): `visionCollection(tenantID, kbID string, generation int64)` forwards `generation` to `qdrant.VisionName`.
- **E2** ([selection.go:85-95](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/selection.go#L85-L95)): `Selection.Stores(generations map[string]int64)` refuses any dataset absent from `generations` (`"dataset %q: no vision generation for dataset %s"`) before calling `visionCollection`.
- **E3** ([export.go:433-440](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/export.go#L433-L440)): `Exporter.snapshot` parses `visionGenerations(kbs)` from its own `selectDatasetStates` rows and passes the map to `sel.Stores(generations)`.
- **E4** ([export.go:868-875](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/export.go#L868-L875), [export.go:899](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/export.go#L899)): `Exporter.exportStores` parses `visionGenerations(e.tables["knowledgebase"])`, passes it to `sel.Stores(generations)` (guaranteeing every `d.ID` in `sel.Datasets` is present), and passes `generations[d.ID]` to `visionCollection` for the `visionSettingsFor` lookup.
- **E5** ([columns.go:44](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/columns.go#L44)): `ColumnMaps["knowledgebase"]` explicitly documents `vision_generation copied (the exported vision collection names carry it)`.
- **I1** ([columns.go:269](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/columns.go#L269)): `mapKnowledgebase` sets `VisionGeneration: c.visionGeneration()` through G (column required; no optional fallback).
- **I2(a)–(e)** ([importer.go:552-591](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/importer.go#L552-L591), [importer.go:720-722](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/importer.go#L720-L722)): `checkVisionCollections(tenant.ID, kbs)` runs in `plan()` immediately after the dataset loop (`importer.go:672-719`), before `assertAbsent`, `openJournal`, and `write` (`importer.go:397-426`). It checks (e) `kb.TenantID != tenantID` (`:556-558`), `qdrant.VisionName` (`:559-562`), (a) `len(named) != 1` and `named[0] != name` (`:563-574`), (c) `im.manifest.Collections[name]` present (`:575-577`), (d) every `Name == "vision"` store names an imported dataset (`:580-584`), and (b) every `qdrant.IsVisionCollection` key in `im.manifest.Collections` is in `expected` (`:585-589`).

**Missing refusals or false refusals:** None found. Every design-required refusal is present, and tracing a valid export (single- or multi-dataset, g0 or gN, with `SELECT * FROM knowledgebase WHERE tenant_id = {id} ...` and `INT NOT NULL DEFAULT 0`) shows every check passes with deterministic `sortedKeys` traversal (INFERRED).

---

#### D2 — Pin completeness (U1–U12), assertion strength, and surviving mutants

Every design pin `U1`–`U12` (plus `E5`) is present with non-vacuous assertions verifying specific refusal text or exact state:

- **U1 / U2 / U8** ([vision_generation_test.go:101-174](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/vision_generation_test.go#L101-L174)): `TestExportImportCarryTheVisionGeneration/g0` and `/g3` run full export-on-fakes (`exportOnFakes`, seeding only the target generation's vision collection) and full `lab.run(t, ModeImport)`. They assert exact vision store name, literal g3 name (`:106`; literal g0 name is pinned in [selection_test.go:47](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/selection_test.go#L47)), Before/After vision counts, exact vision `Collections` key set, `VisionSettings` deep-equality, every production Qdrant `_vision` request path, lab DB `kb.VisionGeneration == int32(generation)`, lab `ForkDatasetProfile.VisionSettings` keys, and the single lab vision collection with its point.
- **U3 / U5 / U6 / U10 / E5** ([vision_generation_test.go:179-241](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/vision_generation_test.go#L179-L241)): `visionGenerationCases` (missing, `NULL`, `""`, `"abc"`, `-1`, `2147483648`, `4294967296`, `0`, `3`, `2147483647`) runs through both `mapKnowledgebase` (`TestMapKnowledgebaseReadsTheVisionGeneration`, asserting `"knowledgebase: "+c.err` and `ColumnMaps["knowledgebase"]` containing `"vision_generation copied"`) and `Exporter.snapshot` (`TestSnapshotReadsTheVisionGenerationStrictly`, seeding Qdrant at g0 for refused rows so 404 cannot mask a lax parse, and asserting `"dataset "+fixtureKB+": "+c.err`).
- **U4** ([export_test.go:39](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/export_test.go#L39), [vision_generation_test.go:247-274](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/vision_generation_test.go#L247-L274)): `kbIncludedChanges["vision_generation"]` is exercised in `TestCompareSnapshots`, `TestCheckCachedRows`, and `TestLoadExportRefusesWithoutProof` (asserting `"snapshot_before"`). `TestSnapshotRefusesAVisionGenerationBump` seeds `g4`, bumps production from 3 to 4, asserts `after` sent `POST /collections/<g4>/points/count`, and asserts `compareSnapshots` reports `"columns changed: vision_generation"`.
- **U7 / U7b / U7c / U12** ([vision_generation_test.go:378-459](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/vision_generation_test.go#L378-L459)): all seven refusal subtests plus `control g0` and `control g3` run through `lab.run(t, ModeImport)`. Each breaks one condition (notably U7 mutates `Stores` to g0 while `Collections` keeps g3, isolating I2(a) from I2(b); U12d keeps collection `g0` while setting `DatasetID` to `fixtureKB2`, isolating I2(d)), asserts the exact I2 error substring, and calls `assertUntouched` (`os.IsNotExist` on `import_journal.jsonl`, 0 Qdrant collections/upserts, 0 objects, and 0 rows in all 17 importer-written SQLite tables).
- **U9** ([selection_test.go:148-164](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/selection_test.go#L148-L164)): `TestSelectionStoresRefuseADatasetWithoutAGeneration` asserts `stores == nil` and `"no vision generation for dataset tcm"`; `TestSelectionStoresRefuseADatasetWithoutAnID` asserts `stores == nil`, `"Nameless"`, and `"dataset id"`.
- **U11** ([vision_generation_test.go:279-374](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/vision_generation_test.go#L279-L374), [selection_test.go:41-53](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/selection_test.go#L41-L53)): `TestExportKeepsEachDatasetsGeneration` runs `selectScope` -> `snapshot` -> `exportStores` on g0 (`Psychology`) and g3 (`Music`) and asserts per-dataset vision counts, vision stores, manifest vision collection keys, and both datasets' `VisionSettings`; `TestCheckVisionCollectionsKeepsEachDatasetsGeneration` checks g0 + g3 directly against `checkVisionCollections`.

**Design mutants vs. surviving mutants:**
- From source inspection, all 23 mutants in [u10_implementation.md:99-123](file:///home/jo/rf/ragflow_go-prc267u0/docs/develop/audits/prc267_go_plan_20261205/u10_implementation.md#L99-L123) (`M01`–`M18`) are genuinely killed by the final tests (INFERRED — not re-executed).
- Mutants **outside** the 23-mutant design list that would survive the final tests (all INFERRED):
  1. **E4 lax parse** (`export.go:868`): replacing `visionGenerations(e.tables["knowledgebase"])` in `exportStores` with a non-strict `ParseInt` that defaults invalid/missing values to `0` — survives because no test calls `exportStores` with a bad `vision_generation` row (and `Exporter.run` gates it earlier via E3 + `checkCachedRows`).
  2. **I2(a) / I2(e) applied only to the first dataset** (`importer.go:554-579`): e.g. skipping `named[0] != name` or `kb.TenantID != tenantID` for `i > 0` while still adding manifest vision stores to `expected` — survives because every refusal test has one dataset and U11's import test has no second-dataset mismatch.
  3. **E4 settings lookup ignoring both `d.ID` and `generations[d.ID]`** (`export.go:899`): reading `infos[firstDatasetVisionCollection]` for all datasets — survives `TestExportKeepsEachDatasetsGeneration` because both `g0` and `g3` are seeded with the same `vision_collection_info.json` and identical `parser_config` (`vision_generation_test.go:294-296`). (By contrast, mutating only the generation — literal `0` or `generations[firstDataset]` with `d.ID` — is killed.)

---

#### D3 — Assessment of the seven deviations in the record

1. **Deviation 1 (E4 reads `visionGenerations(e.tables["knowledgebase"])` instead of `e.rowByID` per dataset)**: **Harmless.** Reads the exact same slice `e.rowByID` searches ([export.go:919-926](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/export.go#L919-L926)), avoids re-parsing per dataset, and `sel.Stores(generations)` refuses any missing dataset before line 899 indexes `generations[d.ID]` (INFERRED).
2. **Deviation 2 (U5/U6/U10 in `TestMapKnowledgebaseReadsTheVisionGeneration` instead of extending `TestMapKnowledgebase`)**: **Harmless.** All U10 assertions are present in `vision_generation_test.go`, and `TestMapKnowledgebase` still runs with the updated fixture row.
3. **Deviation 3 ("I1's range check" lives in G)**: **Harmless.** Directly follows design r1 row G, which unified the parse and range check; `TestMapKnowledgebaseReadsTheVisionGeneration` calls `mapKnowledgebase` directly so I2 cannot mask a removed range check (INFERRED).
4. **Deviation 4 (U11 export half runs `selectScope` -> `snapshot` -> `exportStores` instead of `e.run`)**: **Harmless.** Every `vision_generation`-touching export stage (`selectScope`, E3 `snapshot`, E4 `exportStores`) is exercised with two generations, killing both M13a and M13b (INFERRED).
5. **Deviation 5 (`exportOnFakes` sets `doc_meta` params matching `buildExportTables`)**: **Harmless.** Pure fake-fixture parity ([vision_generation_test.go:71-72](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/vision_generation_test.go#L71-L72) matches [fakes_test.go:391-392](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/fakes_test.go#L391-L392)); real production Qdrant collections always carry `config.params.vectors`.
6. **Deviation 6 (U11 import half calls `checkVisionCollections` directly, not through `lab.run`)**: **Acceptable with the minor caveat noted above.** It kills design mutant M13c (INFERRED), `plan()`'s per-row mapping loop (`importer.go:672-719`) was untouched by U10, and `U8` already runs the full `lab.run` round trip at g3 with DB read-back. However, it leaves two-dataset `plan()`/`lab.run` wiring and a two-dataset negative case untested (recorded as a non-blocking `note`).
7. **Deviation 7 (M16 mutant used a package variable to defer `checkVisionCollections` after `openJournal`)**: **Harmless.** Verified in [importer.go](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/importer.go) that no package variable exists in the committed code; it existed only in the temporary scratchpad mutant copy. In sequential subtests, invoking the deferred check after `open()` faithfully models "I2 runs after `openJournal` with the same error string" so `assertUntouched`'s `os.IsNotExist` check is what kills the mutant (INFERRED).

---

#### D4 — Stale comments, dead code, unused test helpers, forbidden compatibility wording

- **Dead code / unused test helpers**: None. Every new helper and constant (`fixtureKB2`, `fixtureDoc2`, `fixtureVisionSettings`, `knowledgebaseRowAt`, `setCollectionInfo`, `exportOnFakes`, `visionGenerationCases`, `sortedStrings`, `assertUntouched`, `newSnapshotFixtureAt`, `newLabFixtureOf`, `generationsAt`) is referenced in the package tests.
- **Forbidden compatibility wording**: None found in any changed production or test file.
- **Stale comments**: No materially stale comments in production files; only the minor doc-comment omission on `mustStores` and `mustVisionCollection` in [selection_test.go:116-143](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/selection_test.go#L116-L143) noted above (and pre-existing unedited comments such as [testhelpers_test.go:80-81](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/testhelpers_test.go#L80-L81) noting the 2026-10-09 column measurement date).
