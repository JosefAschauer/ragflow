# U10 design: the lab-data export and import carry the vision generation (P-RC267, lab Go)

Lead draft r0, 2026-12-07, written against `prc267/go` at `c98933be5`. U9 does not touch `internal/forkquery/labdata/`, so the line references hold at `8922daaa0`.

Inputs:
- PLAN U10 row (`PLAN.md:434`), its acceptance (`:471`), D2 (`:160-175`) and C3 (`:579`);
- the explorer enumeration `u10_enum.md` (haiku explorer, read-only). The lead spot-checked its load-bearing claims (§0).

Status: **r0, unreviewed.**
- Next: a Neon design review with §0 as the hard-facts block, then the implementation.
- The register entry for the broken import (§2 Q2) is RC-554.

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
| I1 | `mapKnowledgebase` | reads `vision_generation` with `c.int64` into `kb.VisionGeneration` and refuses a value outside `[0, MaxVisionGeneration]`. **The column is required**: an export without it fails "column vision_generation missing". Reason: prod has the column, and an export made before it existed is a re-export (legacy is liability; no optional-column branch) |
| I2 | the importer, after mapping the datasets and before any store write | for each dataset that has a vision store in the manifest, `VisionName(tenant, kb.ID, kb.VisionGeneration)` must equal the manifest's vision collection for that dataset. Otherwise it refuses before writing ("manifest vision collection %s does not match dataset %s generation %d"). This catches a hand-edited or mismatched manifest that would leave the lab row naming a collection that was never created |
| T1 | tests | `mustVisionCollection` (`selection_test.go:125`) gains the generation, and the fakes (`fakes_test.go:399`, `export_speed_test.go:377`) seed `vision_generation` on their `knowledgebase` rows |

Unchanged:
- the manifest format, because the names already carry the generation;
- `IsVisionCollection` (suffix-only, it admits gN);
- the rollback;
- `fork_dataset_profile`: the importer's profile row keeps `settings_generation` at its default; the lab-only column is not in prod;
- `SetVisionSettings` (V3 of U9).

## 2. Open questions for review

- **Q1.** Does `snapshot`'s count loop need the generation before `e.tables` is filled? E3 reads it from the snapshot's own `kbs` rows, so no.
  - The before and after snapshots each derive their names from their own read.
  - A bump in between changes `vision_generation` in `DatasetState`, and the export refuses.
- **Q2.** Should the broken-today import (§0) be registered?
  - It is a lab-tool refusal, with no wrong data. U10 fixes it on the branch, and the main checkout gets the fix at U12's merge.
  - Proposal: a register line (lab, class C or D) whose disposition is "fixed by U10".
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
| U7 | import, a manifest whose vision collection is g0 for a row at g3 → I2 refuses before any write (journal empty) | unit |
| U8 | round trip on the fakes at g3: export, then import, then verify the collection under the g3 name | unit |
| U9 | `Stores` with a dataset missing from the map → error, not g0 | unit |

Every pin is mutation-checked. The mutants are: the literal 0 restored in E1; E3 reading a constant; I1 not reading the column (`c.drop`); I2 deleted.

## 4. Steps

One step and one commit: E1-E4, I1, I2 and T1, with pins U1-U9. Its failure state: a fake cannot seed a gN collection → stop and report.
