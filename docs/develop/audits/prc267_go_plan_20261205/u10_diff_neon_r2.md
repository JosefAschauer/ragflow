# U10 diff review, Neon r2 (gemini-4-neon-high), 2026-12-07

Fix diff `38f456a08..dc237a4b4` (tests only). Run: 202 s; 22 read_file + 1 MCP call; 0 denials; tree unchanged. Brief: lead scratchpad `neon_brief_diff_r2.md`. The lead checked the ordering claim (`fixtureKB2` sorts after `fixtureKB`) and the exact-message assertions against the cited lines. SHIP; no new findings; the review cap is reached.

---

## Neon report (verbatim)

**Verdict: SHIP**

The test-only fix diff (`38f456a08..dc237a4b4`) cleanly resolves every actionable round-1 note without weakening any prior assertion or modifying production code. No new findings.

---

### Resolution of Round-1 Findings

| r1 Finding | Status | Resolution & Evidence |
|---|---|---|
| **N1** — Two-dataset `TestCheckVisionCollectionsKeepsEachDatasetsGeneration` lacked negative cases on the second dataset (M19 / M19e survived); direct `checkVisionCollections` call vs. two-dataset `plan()`/`lab.run` | **Resolved** (mutant gap closed; Deviation 6 retained as accepted in r1) | [vision_generation_test.go:368-401](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/vision_generation_test.go#L368-L401) adds an ordering guard (`fixtureKB2 <= fixtureKB`) and two single-fault refusal cases on `fixtureKB2` covering I2(a) and I2(e) with exact message assertions. |
| **N2 / D2 mutant #1** — E4 lax parse in `exportStores` (`export.go:868`) | **Closed by lead decision** | Recorded as equivalent at the `Exporter.run` level in [u10_implementation.md:153](file:///home/jo/rf/ragflow_go-prc267u0/docs/develop/audits/prc267_go_plan_20261205/u10_implementation.md#L153) (no test added). |
| **D2 mutant #3 (M20)** — E4 settings lookup using the first dataset's vision collection (`export.go:899`) | **Resolved** | [vision_generation_test.go:286](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/vision_generation_test.go#L286), [:302-305](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/vision_generation_test.go#L302-L305), [:348-354](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/vision_generation_test.go#L348-L354) give the g3 dataset (`Music`) `"vision_quantization":"binary"` and matching `quantization_config` on `vision_dense`/`vision_late`, and assert distinct per-dataset `VisionSettings`. Verified by lead's M20 re-run. |
| **N3** — `sortedStrings` used a `map[string]bool` + `sortedKeys` (silently deduplicating) | **Resolved** | [vision_generation_test.go:357-361](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/vision_generation_test.go#L357-L361) now copies `in` and calls `sort.Strings(out)`. |
| **N4** — Stale doc comments on `mustStores` and `mustVisionCollection` | **Resolved** | [selection_test.go:116-117](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/selection_test.go#L116-L117) and [:136-137](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/selection_test.go#L136-L137) document the `generations`/`generation` parameter. |

---

### Answers to R1–R4

#### R1 — Second-dataset negative cases in `TestCheckVisionCollectionsKeepsEachDatasetsGeneration`
- **Ordering**: `fixtureKB` is `"119fa2d4b2a511f181271de208d4ec14"` ([testhelpers_test.go:84](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/testhelpers_test.go#L84)) and `fixtureKB2` is `"229fa2d4b2a511f181271de208d4ec14"` ([vision_generation_test.go:23](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/vision_generation_test.go#L23)). The test explicitly enforces `fixtureKB2 > fixtureKB` at [vision_generation_test.go:387-389](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/vision_generation_test.go#L387-L389), so `fixtureKB2` is guaranteed to be index 1 in `sortedKeys(kbs)` ([importer.go:554](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/importer.go#L554)).
- **Single-condition isolation and exact message**:
  1. **I2(a) case** (`check(kb2g0, fixtureTenant)`, [vision_generation_test.go:393-396](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/vision_generation_test.go#L393-L396)): changes only `Stores[2].Store.Collection` from `g3` to `kb2g0`. For `fixtureKB2`, I2(e) passes (`kb2Tenant == fixtureTenant`), `qdrant.VisionName` yields `g3`, `len(named) == 1` passes, I2(c) would pass (`Collections[g3]` is present), I2(d) would pass (both vision stores name imported datasets), and I2(b) would pass (`Collections` contains only `g0` and `g3`, not `kb2g0`). Only `named[0] != name` ([importer.go:572-574](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/importer.go#L572-L574)) fails, and the test asserts exact equality (`err.Error() != want`) against `"import: manifest vision collection " + kb2g0 + " does not match dataset " + fixtureKB2 + " generation 3"`.
  2. **I2(e) case** (`check(g3, otherTenant)`, [vision_generation_test.go:397-400](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/vision_generation_test.go#L397-L400)): changes only `kbs[fixtureKB2].TenantID` to `otherTenant`. Because `qdrant.VisionName` at [importer.go:559](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/importer.go#L559) uses the `tenantID` argument (`fixtureTenant`) rather than `kb.TenantID`, I2(a), (b), (c), and (d) would all pass if I2(e) were skipped. Only `kb.TenantID != tenantID` ([importer.go:556-558](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/importer.go#L556-L558)) fails, and the test asserts exact equality against `"import: dataset " + fixtureKB2 + " has tenant_id " + otherTenant + ", the export's tenant is " + fixtureTenant`.
- **M19 and M19e kill analysis (INFERRED)**:
  - Under **M19** (both I2(a) name check and I2(e) tenant check restricted to `i == 0`), `check(kb2g0, fixtureTenant)` skips `named[0] != name` on `fixtureKB2`, passes I2(c)/(d)/(b), and returns `nil`, failing at [vision_generation_test.go:394-396](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/vision_generation_test.go#L394-L396) (INFERRED).
  - Under **M19e** (only I2(e) tenant check restricted to `i == 0`), `check(kb2g0, fixtureTenant)` still fails as expected on I2(a), then `check(g3, otherTenant)` skips `kb.TenantID != tenantID` on `fixtureKB2`, passes I2(a)/(c)/(d)/(b), and returns `nil`, failing at [vision_generation_test.go:398-400](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/vision_generation_test.go#L398-L400) (INFERRED).

#### R2 — Quantization fixture and M20 kill through the real export path
- **Fixture independence**: `fixtureFlatKB` ([testhelpers_test.go:86](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/testhelpers_test.go#L86)) contains the exact substring `"vision_quantization":"none"`. [vision_generation_test.go:286](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/vision_generation_test.go#L286) replaces it with `"vision_quantization":"binary"` on `kb2` (`Music`, g3) only. `setCollectionInfo` ([vision_generation_test.go:42-49](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/vision_generation_test.go#L42-L49)) decodes `vision_collection_info.json` fresh per call, so mutating `q.collections[g3].params["vectors"]` at [:302-305](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/vision_generation_test.go#L302-L305) adds `quantization_config` to `vision_dense` and `vision_late` on `g3` without aliasing `g0` (whose JSON has no `quantization_config` on either vector, [vision_collection_info.json:1](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/testdata/vision_collection_info.json#L1)).
- **Real export path trace (INFERRED)**:
  1. `e.selectScope` ([export.go:343-375](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/export.go#L343-L375)) runs `selectDatasetsByName` (`ORDER BY name`, [statements.go:29](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/statements.go#L29)), populating `sel.Datasets` as `[Music (fixtureKB2, g3, binary), Psychology (fixtureKB, g0, none)]`.
  2. `e.snapshot` ([export.go:433-446](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/export.go#L433-L446)) parses per-row generations and counts `g3` and `g0`.
  3. `e.exportStores` ([export.go:865-908](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/export.go#L865-L908)) fetches both collections' `CollectionInfo` over HTTP from `fakeQdrant` ([fakes_test.go:93-94](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/fakes_test.go#L93-L94), [qdrant.go:89-106](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/qdrant.go#L89-L106)) into `infos[g3]` and `infos[g0]`, then for each dataset calls `visionSettingsFor(flat, infos[vision])` ([columns.go:509-543](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/columns.go#L509-L543)), which compares `vector["quantization_config"] != nil` against `settings.Quantization != "" && settings.Quantization != "none"` ([columns.go:532-535](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/columns.go#L532-L535)) and returns `settings.Map()` ([plan.go:60-63](file:///home/jo/rf/ragflow_go-prc267u0/internal/visioncanonical/plan.go#L60-L63)).
  4. On valid code, `Music` matches `infos[g3]` (`"binary"`) and `Psychology` matches `infos[g0]` (`"none"`), both checked at [vision_generation_test.go:348-354](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/vision_generation_test.go#L348-L354). Under **M20** (`sel.Datasets[0]`, i.e. `Music`'s `g3` collection, used for every dataset), `infos[g3]` is present and valid, so it does not fail by accident on a missing collection; it fails specifically when `visionSettingsFor` checks `Psychology`'s `"none"` against `g3`'s non-nil `vision_dense` `quantization_config` (INFERRED, matching the recorded M20 failure).

#### R3 — Round-1 notes N3 and N4
- **N3 (`sortedStrings`)**: Resolved at [vision_generation_test.go:357-361](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/vision_generation_test.go#L357-L361) (`out := append([]string(nil), in...); sort.Strings(out)`), avoiding both caller mutation and silent deduplication.
- **N4 (doc comments)**: Resolved at [selection_test.go:116-117](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/selection_test.go#L116-L117) (`mustStores`) and [:136-137](file:///home/jo/rf/ragflow_go-prc267u0/internal/forkquery/labdata/selection_test.go#L136-L137) (`mustVisionCollection`).

#### R4 — Did the fix weaken any earlier assertion?
- **No.** Every earlier assertion in `TestExportKeepsEachDatasetsGeneration` (`before.Counts`, `visionStores`, `visionKeys`) is unchanged, `sortedStrings` is strictly stronger (preserves duplicates), the `VisionSettings` check now verifies two distinct settings maps rather than two identical ones, and `TestCheckVisionCollectionsKeepsEachDatasetsGeneration`'s `check(g3, fixtureTenant)` control builds the exact same `Manifest` and `kbs` map as before while adding the ordering guard and two refusal checks. Prior mutant kills (M01, M02, M07, M13a–c) remain intact (INFERRED).

---

### New Findings

None.
