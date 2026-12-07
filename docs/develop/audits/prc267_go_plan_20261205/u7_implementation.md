# P-RC267 U7 implementation record (2026-12-07)

Implements `u7_design.md` r1d on `prc267/go`, from tip `1b6a53308`, in three commits (§5 of the design). This record
grows with each commit. Nothing was deployed. No lab data was written, and the lab DB was not migrated.

## Commit 1: the C1 re-pin

### What changed

- `vision_sidecar/canonical_validate.py`: `ROUTE_FUNCTIONS[("api/apps/restful_apis/document_api.py",
  "update_document")]` is `ae97ba30765f26ed609baab72ff3a29b2d7c085d0e5f8474f707e61613204858` (was `9542bc59…`). The
  comment above the pin names the current reason (prod's RC-120 reorder, every hunk after `UpdateDocumentReq(**req)`)
  in place of the r36 note.

### Impact re-check

- `codegraph callers ROUTE_FUNCTIONS`: one reader, `check_routes` (`canonical_validate.py:176`).
- `git grep ROUTE_FUNCTIONS -- vision_sidecar`: also `test_canonical_validate.py:131,147,149` (the pin test and the
  repin probe) and the prose in `VALIDATE.md:24`. No delta against the design.
- `git grep 9542bc59`: only the pin itself in code; the other hits are audit prose (dated records, not changed).

### Gate

All runs in the lab image (`ragflow-go-lab-app:local`, `--volumes-from ragflow-go-app-ingestor-1 --user 0:1000
--network none`, `/lab-python/bin/python -B -m unittest -v test_canonical_validate`, `PYTHONDONTWRITEBYTECODE=1`) on a
`git archive` copy of `vision_sidecar` in the session scratchpad, mounted read-only at `/sidecar`; never the worktree.

| Tree | Result |
|---|---|
| Staged commit-1 tree (`git write-tree` = `f6f869e28`) | `Ran 31 tests`, `OK` (31 `ok` lines), rc 0 |
| Control: tip `1b6a53308` | `Ran 31 tests`, `FAILED (failures=1, errors=24)`, rc 1 |

`python3 -B vision_sidecar/vendor_tool.py verify` on the same copy: `"verified": true`, 1452 files (no vendored file
changed; `canonical_validate.py` is outside the manifest).

## Commit 2: the route work

### Impact re-check (before any edit, at `7291cb22c`)

`codegraph callers` on every §0 symbol, confirmed by `git grep` over `internal/` and `cmd/`:

- Every caller listed in §0 is found, at the lines §0 gives. Test sites grep adds:
  - `storage_test.go:303,307` and `conformance_integration_test.go:231` (`DeleteSparseVectorsByDataset`);
  - `vision_state_test.go:79,95` and `fork_vision_settings_integration_test.go:277` (`VisionCollectionState`);
  - the fakes `visionFakes.DeleteSparseVectorsByDataset` / `.VisionCollectionState` (`fork_vision_settings_test.go:78,89`);
  - `forkVisionStoreOf` at `forkmode_off_test.go:203,207` and both test fixtures.
- Deltas against §0 (none changes the writer list):
  - `internal/engine/qdrant/COVERAGE.md:40` names `DeleteSparseVectorsByDataset` and falls under §5's grep over
    `internal/`. Its row is rewritten to `CountVisionPoints`.
  - `internal/forksettings/golden_test.go:62` (the `_vision_schema_settings` ports text) named
    `planForkVisionSteps`, which commit 2 deletes. By the lead's ruling the text (only the text) is now
    `none: no Go port`; the key and digest stay until U7-G.
  - `qdrant.Client.snapshotStorageIDs` (`storage.go:289`) has one caller, `DeleteSparseVectorsByDataset`, so it is
    dead after the deletion and goes with it. `snapshotStorageIDsFiltered` stays (`DeleteMatchingPoints`).
    `TestSparseCleanupAndForeignScrollRefusal` also pinned the foreign-scroll refusal of a scoped delete. That
    half is kept as `TestDeleteRefusesAForeignScrollPoint`, through `DeletePoints`.
- Writers of `knowledgebase.vision_generation` (uncut `git grep` over `internal/*.go`, non-test): none besides the
  creates and the importer. `task.vision_generation` is written by `enrichment_hold.go:96` and
  `enrichment_run.go:229`, and the visual-graph ledger by `ArmBuild`; neither is a `knowledgebase` write. Callers of
  `ForkProfileDAO.UpdateConfig`: the route (`fork_routes.go:543`) and `backfillForkDataset`
  (`dao/migration.go:1567`) only. This matches §0's writer list.

### What changed

- **R1** (`internal/engine/qdrant`): `Client.CountVisionPoints(ctx, collection, datasetID)` (`vision.go`): an exact
  `POST …/points/count`; a per-dataset name is counted whole (a dataset id is an `ErrScope` error), the legacy name
  only with a `kb_id` filter (no dataset id is an `ErrScope` error); a non-vision name is an error; all three before
  any request; 404 is 0, any other error and a body without `count` are errors. Deleted: `VisionCollectionState`,
  `DeleteSparseVectorsByDataset` (and its `VisionStore` entry), `snapshotStorageIDs`, `vision_state_test.go`, the
  conformance test's sparse block; `COVERAGE.md:40` now names `CountVisionPoints`.
- **R2** (`internal/forksettings/vision.go`): `VisionSchemaInputs`, `VisionSchemaInputsOf`, `Equal`,
  `VisionChangeInert`, `VisionDecision`, `VisionChangeDecision` (prod's order; lab stage deviation with its own text
  and `currentPoints`). `VisionStagesRaised` deleted.
- **R3** (`internal/service/dataset/fork_vision_settings.go`): `forkVisionStore` is `CountVisionPoints` only;
  `forkVisionChange{changed, settings, old, next, schema}` with `equal` over all of it; `decideForkVision(stored,
  next)`; `forkVisionPlan{read, generation, bump, record, keep}`; `planForkVision` (step 0 without reads; else
  `GetByID`, the record, `VisionName` at the row's generation, `countForkVisionPoints`, `VisionChangeDecision`, the
  generation limit, the in-place record rules on the full id); `countForkVisionPoints` (two goroutines, one
  `forkVisionCountDeadline` = 10 s, a test-replaceable var; the first error answers; prod's two read texts);
  `applyInTx` (re-plan equality, the locked-generation compare when `plan.read`, the compare-and-set on a bump,
  then the record and `settings_generation + 1` in the same transaction). `runForkVisionSteps`,
  `planForkVisionSteps`, `visionCollectionState`, `modelName`, `ran` deleted.
- **R3 DAO** (`internal/dao/kb.go`): `KnowledgebaseDAO.BumpVisionGeneration(ctx, db, id, from int32) (bool, error)`
  through `bumpVisionGeneration` (`UpdateColumn` + `gorm.Expr`, bound string id).
- **R7** (`fork_routes.go`): `planForkDatasetConfig` returns only `*validate.RouteError` (no `PlanVisionStoreSteps`
  call); the store-step wording in the `UpdateForkDataset` and `updateForkDatasetPass` comments is replaced.
  `forksettings/dataset.go:193` (`VisionKeysChanged` comment) no longer says "store steps".
- **Kept untouched** (C2): `PlanVisionStoreSteps`, `VisionStorePlan`, `stripProvider`, `runVisionStore`,
  `PlanVisionGuard`, the generator, the committed golden. Their comments still name store steps
  (`dataset.go:310,347-358`); U7-G deletes them. Only the ports text of `portedPieces["_apply_vision_store_changes"]`
  (`golden_test.go:46`, now `PlanVisionStoreSteps`) and of `_vision_schema_settings` (`:62`, ruling) changed.
- **R9 tests:** `fork_vision_settings_test.go` (the fake journals `count <collection>[ kb=<id>]`, a mutex, the legacy
  count answered after the current one so the journal has one order); `fork_vision_stage_test.go` migrated as R9
  lists; `fork_vision_settings_generation_test.go` (E18 → B21); `fork_vision_settings_integration_test.go` (B20,
  32-hex ids from the prefix); the journals of `fork_embedding_guard_test.go`, `fork_rename_folder_test.go` and the
  fixture calls of `fork_enrichment_marker_test.go` follow (no other change); comments in
  `fork_routes_lockorder_test.go`, `fork_routes_test.go`. `forkmode_off_test.go:201-205` unchanged.

### Ruling on B22 (lead, 2026-12-07): option (a), RC-537

- B22's backfill half is narrowed to enable, model, quantization and stages; one assertion pins the sparse pair
  going from `('off', '')` to `('sentence_transformers', 'naver/splade-v3-distilbert')`
  (`TestBackfillDefaultsKeepTheVisionSchemaInputs`, RC-537 named in its comment). `dao/migration.go` and
  `DatasetParserConfig` unchanged.
- **Correction of design §0:** the sentence that `backfillForkDataset`'s default completion leaves the V7 inputs
  unchanged is false for the sparse pair. The `--migrate` backfill completes an absent pair with the ProductionEnv
  defaults outside the route's bump and S2 check. Registered by the lead as **RC-537** (lab Go, class C), a known,
  pre-existing difference. Facts from the ruling: the runtime reads an absent sparse key as off
  (`vision_rag.py:320-329`); all 27 lab `fork_dataset_profile` rows carry both keys.

### Known gap: the S2 tuple repr of a non-string sparse value

> **Superseded (sol r2 F1, 2026-12-07; see "Sol r2 and the astra pass" below):** the reach claimed here does not
> hold. `validate_typed_ext_fields` (`validation_utils.py:662-670`) validates typed keys inside `ext` against the
> strict model, and a run of the real `UpdateDatasetReq` refuses a map in `vision_sparse_mode`. The probe below
> stays as the Go-side record. The citation `normalise.go:74` is wrong too; the right one is `parser_config.go:284`.

`sparseRepr` uses `pyvalue.Repr`, which prints a `map[string]any` in Go map syntax where Python prints a dict repr.
**Reachable through the dataset PUT:** the validator's `ParserConfig.ext` is `dict` (any values,
`validation_utils.py:641`), Go flattens `parser_config.ext` into the config (`forksettings/normalise.go:74`), and on
a **vision-off** dataset no admission refuses the sparse mode (`decideForkVision` refuses unsupported settings only
while vision is on). Probe (scratch overlay, not committed): stored vision off, 2 current points,
`{"parser_config":{"ext":{"vision_sparse_mode":{"b":1,"a":2}}}}` answers

```
Vision sparse settings cannot change from ('sentence_transformers', 'naver/splade-v3-distilbert') to (map[a:2 b:1], 'naver/splade-v3-distilbert') while the dataset holds 2 vision point(s): ...
```

with journal `lock, count, count, unlock` and nothing written. The decision is prod's (refused); only the text
differs from prod's `{'b': 1, 'a': 2}`. Kept as ruled; a known gap of the message text. The probe exercised the Go
side only (`fakeValidator`): the ext flattening, the vision-off admission and the decision. That the validator lets
such a value through rests on reading `validation_utils.py:641` (`ext: dict`, strict), not on a run.

### Input shapes × pins (final pin set)

| Cell | Shapes | Pin (test / subtests) |
|---|---|---|
| B1 | enable on→off, off→on, model, quantization, sparse mode, sparse model, stages 2→3, 3→2 on 0 points | `TestUpdateForkDatasetVisionDecision` (8 rows: vision gen +1, settings gen +1, record nil) |
| B2 | F13 rewrite alone, `vision_topk`, `vision_adaptive_scope`, vision-off non-V7 key | `…VisionDecision` step-0 rows (journal `lock, unlock`), `SixKeys` (5 non-V7 keys) |
| B3 | legacy only: model, sparse; current + legacy add up | `…RefusesBeforeAnySideEffect` "legacy points refuse a model change", "… a sparse change", "current and legacy points add up" |
| B4 | legacy only: quantization, stages, enable, sparse from off | `…VisionDecision` 4 "over legacy points" rows |
| B5 (point rule) | full id, chunk count 0: model and provider part; record of another provider | `…RefusesBeforeAnySideEffect` "points with a zero chunk count", "a provider part change with points", "a record of another provider" |
| B6 | S2 mode change, model-id change (vision off), exact tuple text | `…RefusesBeforeAnySideEffect` "sparse off with points", "a sparse model change with points, vision off" |
| B7 | sparse off→on with points | `…VisionDecision` "sparse off to on with points" (in place, record) |
| B8 | 2→3 with points refused; 3→2 with points in place; 0 points bumps; off→on at 3 | `TestUpdateForkDatasetVisionStageRule` S-has, S-noread 3→2, S-abs, S-on3; owner variant |
| B9 | current whole, legacy by kb_id; other dataset's legacy points | journals of every counting row; `…VisionDecision` "another dataset's legacy points"; B13; B17/B18 |
| B10 | off/off quantization, off/off stages (no read); off/off model: bump at 0, refused with points | `…VisionDecision` inert rows, "vision off, a model change on an empty generation"; `…Refuses…` "vision off, a model change with points" |
| B11 | in place writes `VisionAdmission(next)` | `…VisionDecision` inPlace rows; "vision off with points keeps the record" |
| B12 / B12b | generation moved between plan and second pass: planned bump / in place | `…ReplansUnderTheLock` B12, B12b |
| B13 | real client on httptest: bump, in place, refusal: only counts | `TestUpdateForkDatasetVisionSendsOnlyCounts` |
| B14 | active task before the lock; created while waiting | `…Refuses…` "active ingestion task", "ingestion task created before the lock"; S-active |
| B15 | bump whose propagation fails | `TestUpdateForkDatasetVisionBumpRollsBackWithTheSave` |
| B16 | current / legacy count error; deadline; concurrency | `…Refuses…` "the current count fails", "the legacy count fails"; `…CountsUnderOneDeadline` (deadline 10 s asserted, then 0.5 s; rendezvous store; blocking store) |
| B17 | wire bodies, 404, 500, no count; refusals before a request | `TestCountVisionPointsWire`, `TestCountVisionPointsRefusesBeforeAnyRequest` |
| B18 | lab Qdrant: absent, whole, filtered | `TestCountVisionPointsOnLabQdrant` (integration) |
| B19 | stale from / other id; exact statement | `TestBumpVisionGenerationIsACompareAndSet`, `…StatementDryRun` |
| B20 | lab Qdrant via the route: empty g0 bump; point: S2 refused, in place leaves the collection | `TestIntegrationForkVisionBumpOnQdrant`, `…InPlaceOnQdrant` |
| B21 | row at 17; g0, g3 points | `TestUpdateForkDatasetVisionCountsTheRowsGeneration` |
| B22 | stored side alone changes; backfill keeps four inputs (RC-537 pair) | `…ReplansUnderTheLock` "B22: only the stored side changes"; `TestBackfillDefaultsKeepTheVisionSchemaInputs` |
| B23 | prod's rule order, inert cells, lab stage deviation | `TestVisionChangeDecision` (27 cells) |
| extra | generation at `MaxVisionGeneration`; no vision store | `…Refuses…` "the generation at its maximum"; `…RefusesWithoutAVisionStore` |

### Mutants (final pin set; each a read-only overlay of one file, `-count=1`)

Harness: the mutated copy in the scratchpad, `BUILDER_EXTRA="--mount type=bind,src=<copy>,dst=/src/<path>,readonly"`,
the worktree never mutated. Route mutants ran `-run 'TestUpdateForkDataset|TestForkGuard' ./internal/service/dataset/`,
decision mutants also `./internal/forksettings/` with `TestVisionChangeDecision`.

| # | Mutant (§4 row) | File | Result | Killing cells |
|---|---|---|---|---|
| M01 | bump without `state.Generation++` | route | KILLED | B1 (`…VisionDecision`), B2, B8, B21 … |
| M02 | the fence write in another transaction (bump on `dao.DB` at plan time, plan made consistent) | route | KILLED | B15 `…BumpRollsBackWithTheSave`; B12/B22 rows |
| M03 | the bump keeps the record | route | KILLED | B1 rows |
| M04 | step 0 makes a count | route | KILLED | B2, B10 rows; SixKeys; folder/marker suites |
| M05 | the inert rule ignores the model | forksettings | KILLED | B10 (`…Refuses…` "vision off, a model change with points"), B23 |
| M06 | model / S2 rules count current only | forksettings | KILLED | B3 rows, B23 |
| M07 | the bump rule uses current + legacy | forksettings | KILLED | B4 rows, B23 |
| M08 | model compare strips the provider (decision) | forksettings | KILLED | B5 "a provider part change with points", B23 |
| M09 | model compare strips the provider (record check) | route | KILLED | B5 "a record of another provider" |
| M10 | S2 refuses when the old mode is off | forksettings | KILLED | B7, B4 "sparse from off", B23 |
| M11 | S2 text without the tuple repr | forksettings | KILLED | B6 rows, B23 |
| M12 | the stage rule skipped | forksettings | KILLED | B8 (S-has, S-on3, owner), B23 |
| M13 | legacy count unfiltered | route | KILLED | B9 journals, B13 |
| M14 | current count filtered | route | KILLED | B9 journals, B13 |
| M15 | in place writes no record | route | KILLED | B11 "sparse off to on with points", "quantization with points" |
| M16 | the locked-generation compare removed | route | KILLED | B12b only |
| M17 | the counts run sequentially | route | KILLED | B16 "concurrent" |
| M18 | a PATCH before the commit | route | KILLED | B13 |
| M19 | the under-lock V22-8 check removed | route | KILLED | B14 "ingestion task created before the lock" |
| M20 | a count error read as 0 | route | KILLED | B16 rows, S-err |
| M21 | the name built at generation 0 | route | KILLED | B21, "the generation at its maximum", B13 |
| M22 | `equal` ignores the old inputs | route | KILLED | B22 only |
| M23 | stage raise checked before `current == 0` | forksettings | KILLED | B23, B1 "stages 2 to 3", S-abs, B21 … |
| M24 | compare-and-set without the `vision_generation = ?` predicate | dao | KILLED | B19 both |
| M25 | `RowsAffected` unchecked in the DAO | dao | KILLED | B19 |
| M26 | `Update` instead of `UpdateColumn` | dao | KILLED | B19 both (`update_time`, SQL) |
| M27 | a 500 read as 0 | qdrant | KILLED | B17 |
| M28 | the legacy count sent unfiltered (wire) | qdrant | KILLED | B17 |
| M29 | `RowsAffected` unchecked at the route (`!moved` ignored) | route | SURVIVED | declared equivalent by design §4: under the knowledgebase row lock the locked-generation compare precedes the compare-and-set |
| M30 | S2 compares the mode only | forksettings | KILLED | B6 sparse-model row, B23 |

M02's first form (the bump on `dao.DB` inside `applyInTx`) deadlocked SQLite (test timeout at 10 m), which proves
nothing; it was replaced by the form above. M09's first form called `forksettings.stripProvider` (not exported,
build failure); replaced by a first-segment compare. Both reran on the final pin set.

### Gate (final tree, uncommitted then committed as below)

- Four packages: `go-lab-test.sh ./internal/engine/qdrant/... ./internal/forksettings/... ./internal/service/dataset/...
  ./internal/dao/...`: `ok` engine/qdrant, forksettings, forksettings/validate, service/dataset, dao, dao/locktest,
  dao/transaction.
- Race: `-race -count=1 -run 'Vision|SixKeys|Folder|Guard' ./internal/service/dataset/`: `ok` (79 s), no `DATA RACE`.
- Full unit suite `./internal/...`: 162 `ok` lines, no `FAIL` (no baseline comparison needed).
- B18 (`ragflow_conformance_u7b1896617988`) and B20 (`ragflow_conformance_u7b2053294636`) on `qdrant-go` via
  `GO_LAB_TEST_NETWORK=ragflow-go-lab_qdrant-go-private`: `--- PASS` each. Read-only check afterwards
  (`GET /collections` on `172.20.0.2`): 16 collections, none named `conformance`, the same count as after U6.
- §5 grep: `git grep 'runForkVisionSteps\|DeleteSparseVectorsByDataset\|VisionCollectionState' -- internal/`: no hit.
- U2 grep pin `TestNoVisionNameOutsideTheCodec`: `ok` in the qdrant package run.
- All-tags compile (`BUILDER_EXTRA="-e RAGFLOW_GO_TAGS=integration,e2e,manual" … -run '^$' ./internal/... ./tools/...
  ./cmd/...`, U6's form, not the brief's literal `-tags` list): fails only on `internal/ingestion/task/pipeline_e2e_test.go:75:44` and `:99:39` (RC-497).
- Build: `bash build.sh --go` in `ragflow-go-lab-builder:local`, worktree read-only, `bin` = `build-u2adm/bin-prc267`:
  rc 0, `Linker: Ubuntu LLD 20.1.8`, `ragflow_server` sha256 `d8ce67d83d73d34d1fdbf558193f3411b48004058fb50425f74596b114b311e1`,
  `ragflow-cli` `78adf45a…` unchanged. `--api`, `--admin`, `--ingestor`, `--syncer --help` in
  `ragflow-go-lab-app:local` (binary bind-mounted, `--entrypoint`): rc 1 with their `Usage:` line each, as for U6.
  Not deployed.
- `gofmt -l internal/`: nothing.
- **At the commit** (`a7a2ba412`): the four-package run again with `-count=1`: the same seven `ok` lines. B18 is not
  rerun: `qdrant/vision.go` has not changed since its run.
- The leftover check is by count: B18 and B20 name their collections with 32-hex ids derived from the prefix, so
  "none named `conformance`" cannot see them. The evidence is the count, 16, the same as after U6.
- **Orphan check of the qdrant symbols the route used:** `VisionCollectionNames` (`vision_lifecycle.go:128,163,210`),
  `DropVisionCollection` (`forkrun/purge.go:390`), `CollectionExists` (chunk store and doc engine) keep production
  callers. `SetVisionQuantization` and `InspectVisionCollection`'s vision use keep none outside the qdrant package
  (`InspectVisionCollection` still has `connector.go:314`); design §0 keeps both for U8 (`u7_design.md:39`, "no
  production caller between U7 and U8; U8's PATCH and reader"). No delta.
- The last edit after the test runs was the comment at `forksettings/dataset.go:193` (comment only; the all-tags
  compile and the build ran after it).
- Expected red, not run here: sidecar `test_fork_settings_golden` (U7-G), the RC-357 row of `test_canonical_plan` (U8).

### The B22 stop and the ruling (RC-537)

The first implementer run stopped here; the evidence as recorded then:

§0 says `backfillForkDataset` "completes absent keys with defaults ... an absent V7 key and its default read the
same; not re-verified key by key, so pin B22". The pin `TestBackfillDefaultsKeepTheVisionSchemaInputs`
(`forksettings/vision_test.go`) fails on every case:

```
vision_test.go:150: inputs after the backfill = {Enable:false Model: Quantization:none SparseMode:sentence_transformers SparseModel:naver/splade-v3-distilbert Stages:2}, <nil>; before {Enable:false Model: Quantization:none SparseMode:off SparseModel: Stages:2}
vision_test.go:150: inputs after the backfill = {Enable:true Model:m@a@P Quantization:none SparseMode:sentence_transformers SparseModel:naver/splade-v3-distilbert Stages:2}, <nil>; before {Enable:true Model:m@a@P Quantization:none SparseMode:off SparseModel: Stages:2}
vision_test.go:150: inputs after the backfill = {Enable:true Model:m@a@P Quantization:int8 SparseMode:sentence_transformers SparseModel:naver/splade-v3-distilbert Stages:3}, <nil>; before {Enable:true Model:m@a@P Quantization:int8 SparseMode:off SparseModel: Stages:3}
--- FAIL: TestBackfillDefaultsKeepTheVisionSchemaInputs (0.00s)
```

The cause is `baseParserDefaults` (`forksettings/parser_config.go:22-38`). Under `ProductionEnv()`
(`forksettings.go:81-88`) it supplies `vision_sparse_mode: "sentence_transformers"` and
`vision_sparse_model_id: "naver/splade-v3-distilbert"`. `VisionSchemaInputsOf` reads an absent mode as `"off"` and
an absent model as `""`, as prod's `_vision_schema_inputs` does (`value or "off"`, `value or ""`). The other four V7
inputs read the same before and after the backfill (enable: default `false`; model: default `None`; quantization
and stages have no default).

## Commit 3: U7-G (stop (a) below as delivered; the ruling and stop (b) at the end)

Worktree state at stop (a): HEAD `5064ffbe0`, uncommitted edits to `vision_sidecar/harness/gen_fork_settings_golden.py`,
`vision_sidecar/testdata/fork_settings_golden.json` (regenerated), `internal/forksettings/dataset.go`,
`internal/forksettings/golden_test.go`, new `u7g/` (this directory's scripts and listings). Not yet changed:
`vision_sidecar/test_fork_settings_golden.py` (G3's sidecar assertion and G10 follow the ruling, because the declared
deviation set is part of them). No declaration of a non-rule `lab_output` is in any file.

### Impact checked (before the Go edits)

- `codegraph callers` on `PlanVisionStoreSteps`, `VisionStorePlan`, `stripProvider`, `PlanVisionGuard`,
  `runVisionStore`, `runUpdateChunkMethod`, `docRecorder`, `portedPieces`, `TestGoldenCases`. **The worktree index is
  stale**: it still reports `planForkDatasetConfig` (`fork_routes.go:792`) calling `PlanVisionStoreSteps` and
  `decideForkVision` (`fork_vision_settings.go:178`) referencing `VisionStorePlan`, which commit 2 removed. `git grep`
  over `internal/ cmd/ tools/` at HEAD is the authority here:
  - `PlanVisionStoreSteps`, `VisionStorePlan`: only `dataset.go` itself and `golden_test.go:608` (`runVisionStore`),
    plus prose at `dataset.go:18-19` (not in the brief's list; edited) and `:310-311`.
  - `stripProvider`: `PlanVisionGuard` only. `PlanVisionGuard`: `planForkDatasetConfig` (`fork_routes.go:768`, the
    dataset PUT) and `runVisionGuard`.
  - `runVisionStore`, `runUpdateChunkMethod`: method values in the `goldenRunners` map only.
  - `docRecorder`: `newDocRecorder`, `runTrigger`, `ports_test.go:106,208`, `reset_config_test.go:63`. The two
    other test files call `Precheck` / read `plan.Steps` only; none asserts a `get_parser_config` record.
  - `ConfigWrite.DefaultsFor` is produced only by `chunkMethodSteps` (`document.go:625`), so moving the
    `get_parser_config` record to plan time changes only `runUpdateChunkMethod` and `runDocumentPatch`.
- Serena `find_referencing_symbols`: **not run**. No Serena MCP tool is exposed in this implementer session,
  `~/.claude/ENVIRONMENT.md` has no Serena entry, and the `serena` CLI (`/home/jo/.local/bin/serena`) has no tool-call
  command (`serena tools` only lists and describes). The method value and callback sites above come from `git grep`
  (the runner map, the `docRecorder` literals).
- Readers of the golden file (`git grep -l fork_settings_golden`, code only): `internal/forksettings/golden_test.go`,
  `internal/service/dataset/fork_guard_golden_test.go:69` (`TestForkGuardSettingsGolden`, the embedding-guard family,
  all cases equal in G5; **not run yet**), `vision_sidecar/test_fork_settings_golden.py` (G10, not changed yet),
  `vision_sidecar/test_canonical_validate.py` (`_normalize_legacy_raptor_config` digest and cases, the route-path
  `validated` tags), the generator. The old digest `d77fd6f7…` is pinned nowhere in code.
- Writer reach of the changed guard (`PlanVisionGuard`, full id): it can refuse only the dataset PUT
  (`UpdateForkDataset` through `planForkDatasetConfig`), design §0's single writer of the dataset vision settings.
  Behaviour change (intended, R6/RC-332): a provider-part-only model change on a dataset with chunks is now refused.

### G1: the control

`git archive ffa85c26f vision_sidecar` in the scratchpad, `gen.sh`: rc 0, empty stderr, `cmp` against the committed
golden **equal**; both `d77fd6f7eee523d88b0b650b23fd20a2bc709f19f97e9d013bfa22aad74ba3a5` (`u7g/g1_g2.sha256`).

### The generator (R9, all sub-bullets except the non-rule declarations)

Start: `generator_scratch.patch`, then `shape_b_delta.patch`, on `git archive HEAD vision_sidecar`; both applied
cleanly. Then:

- **Shape:** the reset stub records and applies the carried write only when `parser_config or remove_keys` is truthy
  (prod's `_write_reset_fields` condition, sol r2 F5); a refused reset and an empty carry record nothing more.
- **Drops:** `_vision_schema_settings`, `_apply_vision_store_changes`, their `CUTS`, the store-steps `expect` and the
  17 store cases (the scratch patch had done this; nothing of it is left).
- **Decision helper `_vision_change_decision`:** `_vision_schema_inputs`, `_vision_off_change_is_inert`,
  `_vision_change_decision` are `define`d (pure, hashed); `CUTS` names `_vision_save_decision`'s counts, schema read
  and parse-active refusal. Inputs `old_cfg, new_cfg, current_points, legacy_points, has_global` (None when the save
  does not read it); output `[decision, message]`. 42 cases, fixed list: each of enable on→off, enable off→on, model,
  model provider part only, quantization, sparse mode, sparse model, stages 2→3, stages 3→2, enable off→on at 3 stages
  × {no points, legacy points only (0/5), current points (4/0)}, the two stage raises with current points split by
  `has_global` true/false; plus no change, a non-V7 key, inert off/off quantization and stages, not-inert off/off
  model (points) and sparse (0), sparse off→on × the three counts, current + legacy add up. No id in any case name.
- **RC-333 declared as a lab rule** (`DEVIATIONS["RC-333"]`): the harness runs prod's function with
  `has_global=True` and `False`; where they differ (the stage step is reached) the lab result is `["refuse", <Go's
  lab text % current_points>]`. Marks exactly 4 cases (both raises × `has_global` true/false), as R9 requires.
- **Route cases added** to "document PATCH config path": the two-reset branch ("same chunk_method on a pipeline
  document with an ocr_override change: two resets"), the F1 case ("chunk_method only, switch to book, reparse
  blocked"), the empty carry ("pipeline_id with an empty parser_config over a stored empty config"), the G8 probe
  ("stored config empty, method switch with an empty parser_config").
- **`update_chunk_method` helper** called with the route's forms: every case carries `remove_keys` (a list; `[]` is the
  route's value for each input) and `carry_config` (true), `deferred_defaults=None`; one case added for the route's
  `carry_config=False` form ("same method, document on a pipeline, a config reset follows"). Case names kept, so G5
  pairs them.
- **Stale texts** updated: the module docstring (stubs, the recording convention, the lab-rule paragraph), the
  `DEVIATIONS` comment, the vision-guard helper note, the `update_chunk_method` `CUTS` reason; also the `reset_recorder`
  docstring, the PATCH helper note and the `call_document_patch` docstring (same staleness).
- **Anchor diagnostic:** the reset-block adjacency check now runs right after the reset block is found, so a statement
  inserted before `if "pipeline_id" in req:` answers "...with the reset block right after the reset setup" (G10's
  anchor-mutation test will expect it).

### G2: reproducibility

`git archive HEAD vision_sidecar` + the edited generator, `gen.sh` twice: rc 0, empty stderr each, `cmp` identical,
sha256 `ba54518aaabeba3e849db0cfacda37245d1556ee0708d551359d5178db95766d` (both). That file is now the worktree's
`vision_sidecar/testdata/fork_settings_golden.json`: 839 cases, header `deviations` = `{RC-333}`.

### G5: full per-case listing

Script `u7g/list_cases.py` (every helper, every case, a status line each; a differing case listed in full with every
call and its arguments and four flags); output `u7g/g5_listing.txt` (1136 lines). Totals: **777 equal, 15 differ, 17
missing, 47 new**.

- Every family other than the document PATCH, `update_chunk_method`, the vision guard and the (new) decision helper:
  all cases equal. No §3 stop.
- The 21 committed RC-120 cases: all EQUAL to their former `lab_output`.
- Document PATCH, 6 differ: "chunk_method only, switch to book / resume / tag / audio", "stored config empty,
  chunk_method with empty parser_config", "stored legacy ext removed by a chunk_method-only PATCH": effectful calls,
  `return`, `stored_after` equal, `get_parser_config` the same multiset, only moved. 4 new (above).
- `update_chunk_method`, 8 differ (all with the input change `remove_keys: []`, `carry_config: true`): 5 only the
  `get_parser_config` move; "method change, reset refuses" gains `get_parser_config(book)` before the refused reset;
  the 2 known residues ("method change with parser_config: reset only", "same method, document on a pipeline": a
  carried write, `stored_after.chunk_token_num` 1024 → 256). 1 new (`carry_config=False`, reset only).
- Vision guard, 1 differs: "provider part change only, with chunks: allowed" → refused (RC-332 full id).
- `_apply_vision_store_changes`: 17 missing. `_vision_change_decision`: 42 new, 4 with `lab_output` (RC-333).
- `validated` tags of the 5 new document-request cases (none carries the tag): `ForkValidatorTests` plus
  `test_canonical_validate` in the lab image on a scratch copy (HEAD + the edited generator + the regenerated golden),
  `Ran 32 tests`, `OK`, rc 0: the fork's request models accept every new body, so they are route inputs.
- G3 at the generator: the two-reset case records `reparse_blocked, reset(pipeline_id ""), reset(), update_parser_config`:
  the first reset carries no write, the write follows the last reset, `stored_after.ocr_override` is the submitted
  explicit override.

### Go side

- `dataset.go`: `PlanVisionGuard` compares the full id (`newS != oldS`); `VisionStorePlan`, `PlanVisionStoreSteps`,
  `stripProvider` deleted; the prose at `:18-19` and `:310-311` names `VisionChangeDecision`.
- `golden_test.go`: `outputsEqual` (effectful calls in strict order, `get_parser_config` records a multiset, every
  other key exact) replaces the `DeepEqual` in `compare`; `TestGoldenCallsComparator` (G9: equal; moved
  `get_parser_config` equal; swapped reset and write, missing, duplicated, changed-argument `get_parser_config`, another
  key, an extra key unequal); `recordPlannedDefaults` records `get_parser_config` for each planned `StepWriteConfig`
  with `DefaultsFor`, called after planning in `runUpdateChunkMethod` and `runDocumentPatch`; `WriteParserConfig` no
  longer records it; `runVisionStore` → `runVisionDecision` (`VisionSchemaInputsOf` ×2, `VisionChangeDecision`,
  `has_global` ignored); `runUpdateChunkMethod` requires the route forms (`remove_keys` a list, `carry_config` a bool)
  and runs `planChunkMethodUpdate` (the port takes neither: the carried write is `PlanDocumentPatch`'s step); the
  `qdrant` and `strings` imports dropped.
- `portedPieces`: removed `_apply_vision_store_changes`, `_vision_schema_settings`; added `_vision_schema_inputs`,
  `_vision_off_change_is_inert`, `_vision_change_decision`, `merge_parser_config`, `_write_reset_fields config write`;
  new hashes for the moved pieces, each re-read against its port (diff of the cut text, control vs tip):
  `update_dataset chunk-method block` and `parent_child + merge block` (the `config_builder` closure, same result on
  the row; their cases equal), `update_dataset vision guard block` (full id), `vision_index_name` (generation
  argument; ports text now `qdrant.VisionName, LegacyVisionName`), `update_chunk_method` (route arguments, carry),
  `update_document parser_config write` / `reparse block` (RC-120 order), `DocumentService.update_parser_config (pure
  part)` (the merge moved to `merge_parser_config`).
- `gofmt -w` on `golden_test.go` (alignment only); `gofmt -l internal/`: nothing.
- §5 grep: `git grep 'PlanVisionStoreSteps\|stripProvider\|VisionStorePlan\|runVisionStore' -- internal/ cmd/ tools/`:
  no hit.

### G7: the one `TestGoldenCases` run on the regenerated golden

`GO_LAB_BUILD=…/build-u2adm LAB_RUNTIME_VISION=… flock …/.unit.lock docker/go-lab-test.sh -v -count=1 -run
'TestGolden' ./internal/forksettings/`, worktree golden sha256 `ba54518a…766d` (the file the script mounts), rc 1.
`TestGoldenCases`: **832 subtests** = 839 golden cases − 7 of `update_dataset embedding guard block`
(`portedElsewhere`); 827 pass, **5 fail**. `TestGoldenPiecesMatchThePorts`, `TestGoldenEnvIsProductionEnv`,
`TestGoldenCallsComparator`: pass. Summary in `u7g/g7_run1_summary.txt`.

Probe (not a gate): the same run with `outputsEqual` replaced by `DeepEqual` (overlay of a scratch `golden_test.go`)
fails 10 subtests (`u7g/strict_probe_fails.txt`): the 5 below plus the 5 PATCH cases whose only difference is
`get_parser_config` before `reparse_blocked` (Go, plan time) against after it (prod): "chunk_method only, switch to
book / resume / tag / audio", "stored legacy ext removed by a chunk_method-only PATCH". Every other case's records are
equal in order too (the helper's refused-reset case and the no-reset defaults cases included).

### Per-case table: prod's records against Go's

| Case | Prod calls | Go calls | `return` equal | `stored_after` equal | §3 row | Proposed handling |
|---|---|---|---|---|---|---|
| `update_chunk_method` / method change with parser_config: reset only | `reset(book, "")`, `update_parser_config` | `reset(book, "")` | yes | **no** (`chunk_token_num` 256 vs 1024) | helper residue under the route's arguments; route twins ("ocr_override change with method change", "UI: chunk dialog submit, method switch to book, parent-child on") equal | declared `lab_output`, port boundary (id from the lead) |
| `update_chunk_method` / same method, document on a pipeline | `reset(pipeline "")`, `update_parser_config` | `reset(pipeline "")` | yes | **no** (same) | as above; twin "same chunk_method on a pipeline document with a config change: no backfill trigger" equal | declared `lab_output`, port boundary (same id) |
| PATCH / stored config empty, method switch with an empty parser_config (G8) | `reparse_blocked`, `gpc(book)`, `reset(book, "")`, `update_parser_config` | `gpc(book)`, `reparse_blocked`, `reset(book, "")`, `update_parser_config`, `update_parser_config` | yes | yes | route case, effectful calls beyond the measured shape, equal effects (that Go's first write is the no-op write of the empty merge is read from `planDocumentPatch` / `ApplyConfigWrite`, not shown by the run) | declared `lab_output` (id from the lead) |
| PATCH / pipeline_id with an empty parser_config over a stored empty config (empty carry) | `reparse_blocked`, `reset(pipeline p1)` | `reparse_blocked`, `reset(pipeline p1)`, `update_parser_config` | yes | yes | same row (a no-op write record) | declared `lab_output` (id from the lead) |
| PATCH / chunk_method only, switch to book, reparse blocked (F1) | `reparse_blocked` (refused) | `gpc(book)`, `reparse_blocked` (refused) | yes | yes | a `get_parser_config` count difference, equal effects | declared `lab_output` (id from the lead) |
| PATCH / chunk_method only, switch to book, resume, tag, audio; stored legacy ext removed by a chunk_method-only PATCH | `reparse_blocked`, `gpc`, `reset`, `update_parser_config` | `gpc`, `reparse_blocked`, `reset`, `update_parser_config` | yes | yes | position only | none: the multiset comparator (G7 passes) |
| `_vision_change_decision` / stages 2 to 3, current points, global vector present / absent; enable off to on at 3 stages, current points, present / absent | `in_place` (present), prod's refusal text (absent) | `refuse` with the lab text | n/a | n/a | the stage rule, declared | `lab_output` under RC-333 (a rule, in the golden now; Go passes) |

No case differs in effects beyond the two helper residues, whose route twins are equal; no class (c).

The 5 G7 failures in the fixed shape:

| UNIT | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|
| U7-G / `update_chunk_method` "method change with parser_config: reset only" | FAIL, expected | the fork's helper carries the PATCH's write in its reset; Go's helper never carries | `u7g/g7_run1_summary.txt`; `golden_test.go` mismatch: Go `[reset(book,"")]`, prod `+ update_parser_config`, `chunk_token_num` 1024 vs 256 | generator declaration only (port boundary) |
| U7-G / `update_chunk_method` "same method, document on a pipeline" | FAIL, expected | same | same file; Go `[reset(pipeline "")]` | same |
| U7-G / PATCH "stored config empty, method switch with an empty parser_config" (G8) | FAIL, expected | Go plans two writes after the reset | Go `gpc, reparse_blocked, reset, upc, upc`; prod `reparse_blocked, gpc, reset, upc`; effects equal | generator declaration only |
| U7-G / PATCH "pipeline_id with an empty parser_config over a stored empty config" | FAIL, expected | Go records a write of the empty merge; prod's empty carry writes nothing | Go `reparse_blocked, reset(p1), upc`; prod `reparse_blocked, reset(p1)`; effects equal | generator declaration only |
| U7-G / PATCH "chunk_method only, switch to book, reparse blocked" (F1) | FAIL, expected | Go computes the defaults at plan time | Go `gpc(book), reparse_blocked(refused)`; prod `reparse_blocked(refused)` | generator declaration only |

### Input shapes × golden cells (state at stop (a))

| Cell | Shapes | Pin | State |
|---|---|---|---|
| G1 | control tree at `ffa85c26f` | `cmp` | done, equal |
| G2 | regenerated tree, two runs | sha256 | done, identical (rerun after the declarations) |
| G3 | two-reset route case | generator record (done); sidecar direct assertion | Go passes it; sidecar assertion not written |
| G4 | helper cases × route forms (`remove_keys` list, `carry_config` true / false, `deferred_defaults` None) | case inputs; `runUpdateChunkMethod` requires the forms | done; 2 residues await the declaration |
| G5 | every family, every case | `u7g/list_cases.py` | done |
| G6 | reset stub write record / applied write | sidecar mutants | not run |
| G7 | all 832 runnable cases | `TestGoldenCases` | 1 run, 5 expected failures |
| G8 | stored `{}`, method switch, `parser_config: {}` | route case | in the golden; declaration pending |
| G9 | comparator: moved, swapped, missing, duplicate, changed argument, other key, extra key | `TestGoldenCallsComparator` | written, passes; **not yet mutated** |
| G10 | declared set, refused helper journal, decision case names, anchor diagnostic | `test_fork_settings_golden.py` | not written (after the ruling) |
| B5 (guard half) | provider part only, with chunks | the flipped guard case | passes in G7; mutant not run |

No mutant has been run for U7-G yet.

### Disclosures

- Two generator edits were made by a `python3 -B` text replacement rather than the Edit tool (the explicit
  `raises_stages` column of the decision cases), and the strict-comparator probe is a second Go run (overlay of a
  scratch `golden_test.go`, not a gate).
- Not run since the Go edits: the rest of `./internal/forksettings/...`, `./internal/service/dataset/...`
  (`TestForkGuardSettingsGolden`; the route's PUT now meets the full-id guard first for a provider-part change on a
  dataset with chunks, so a route test row of that shape may answer the guard's chunk text), the four-package run,
  `./internal/...`, the build.

### Proposed encoding of the non-rule `lab_output` (for the lead's ruling)

`DEVIATIONS` stays the rule mechanism (`Helper.case` runs every case under the rules and marks what they change).
Two encodings for the two kinds:

1. **The helper port boundary as a lab rule** (no new mechanism). The rule: "the port's reset carries only the method
   defaults; a PATCH's merged config is `PlanDocumentPatch`'s write". In `call_update_chunk_method`, when the rule is
   in `LAB`, the harness passes `carry_config=carry_config and not req.get("parser_config")` to prod's own function.
   The fork's code then produces Go's result (reset only, row unchanged), and the existing marking finds exactly the
   cases it changes. On the current cases that is exactly the 2 residues; the defaults-only cases are unchanged, because
   there the carry is the defaults and Go writes them right after the reset. `stored_after` differs by design, which
   the rule's text states. **Measured** on a scratch copy with the rule under a placeholder key (not in any worktree
   file): rc 0, empty stderr; marked exactly the 2 residues plus the 4 RC-333 cases. The 2 `lab_output` journals are
   the reset alone with `chunk_token_num` 1024, which is Go's record in the G7 failures.
2. **The route cases F1, G8 and the empty carry as declared journals.** A new `DECLARED_JOURNALS` dict, keyed by
   register id, has `fork` and `lab` texts and `cases: {helper: {case name: [<Go's calls>]}}` (nested, so the header
   stays JSON). After the fork and rule
   runs, `Helper.case` sets `lab_output` = the fork's output with only `calls` replaced, and `deviation` = the id.
   Generation stops when:
   - a declared case is missing;
   - the output has no `calls`;
   - the declared journal equals the fork's;
   - a rule already marked the case;
   - the declared journal's non-`get_parser_config` calls do not differ from the fork's only by
     `DocumentService.update_parser_config` records (G8, the empty carry), or, for a pure-call declaration, its
     effectful calls are not the fork's (F1).

   `return` and `stored_after` are the fork's by construction, so equal effects are enforced in code, not in prose.
   `header.deviations` lists both kinds, each entry with `"kind": "rule" | "declared journal"`.
   `test_deviations_are_declared_and_used` then asserts the measured set ({RC-333, the port-boundary id, the
   declared-journal id or ids}, each used). `test_a_deviation_is_exactly_a_case_the_lab_rules_change` holds unchanged:
   `deviation` if and only if `lab_output`, and `lab_output != output`. Its name and comment become "the lab rules or
   declarations". The `header.case_fields` texts for `deviation` and `lab_output` (golden bytes) are reworded to
   name both kinds.

   Go needs no change for either kind: `checkCase` already asserts `lab_output` when present.

Alternative to 2, not recommended: model Go's plan-time `get_parser_config` and its no-op write in Python rules. That
is the "recorder rule" design §3 excludes.

### Open points for the ruling

- Ids: the port-boundary rule (2 helper cases), F1, G8 and the empty carry (one id for the three no-op/pure-call
  route cases, or one each).
- The vision-guard case name "provider part change only, with chunks: allowed" now records a refusal. Proposal: rename
  it to "provider part change only, with chunks: refused (full id)" in the same regeneration (G5 then shows that pair as
  1 missing + 1 new; G2 is rerun anyway after the declarations).
- One helper name is inaccurate for prod under the new shape and was kept so that G5 can pair it: "method change with
  parser_config: reset only" (prod's reset now carries the write; "reset only" is Go's side). Rename it with the
  declaration?
- After the ruling: the declarations, the sidecar test (G3's direct assertion, G10), G2 again, the full gate.

### Ruling at stop (a) (lead, 2026-12-07)

The encoding above is accepted; continue to stop (b). Ids:

- **RC-538**: the helper port boundary, a lab rule (`DEVIATIONS`): `call_update_chunk_method` passes
  `carry_config=carry_config and not req.get("parser_config")`; it marks exactly the 2 residues.
- **RC-539**: F1. Go computes the method defaults at plan time, so a PATCH refused by `reparse_blocked` has one more
  pure `get_parser_config`. A `DECLARED_JOURNALS` entry, kind "pure call".
- **RC-540**: a present but empty `parser_config` makes Go plan one more no-op `update_parser_config` (G8 and the
  empty carry). Cause, lead-verified: `PlanDocumentPatch` plans the merged-config write whenever `parser_config` is a
  present map (`document.go:529`, `hasModel` at `:513`); prod writes only when `parser_config or remove_keys` is
  truthy. A `DECLARED_JOURNALS` entry, kind "no-op write".
- **RC-333**: the stage rule, unchanged.

Conditions: (1) rename the vision guard case to "provider part change only, with chunks: refused (full id)" and the
helper case "method change with parser_config: reset only" truthfully, with an old→new map in `u7g/list_cases.py`;
(2) run `./internal/service/dataset/...` before any mutant; (3) new mutant rows for the declaration mechanism, plus
the design's five U7-G rows, the B23/G7 step swap and the `PlanVisionGuard` strip; (4) pin G8's no-op first write in a
Go unit test or mark it UNVERIFIED; (5) the G7 path proof by per-helper counts; (6) this subsection; (7) G3, G10, the
full gate, the commit with named paths, report at stop (b).

## Commit 3: U7-G stop (b)

### What changed after the ruling

- Generator: `DEVIATIONS["RC-538"]` (the rule; applied in `call_update_chunk_method` when `"RC-538" in LAB`);
  `DECLARED_JOURNALS` with RC-539 (kind "pure call", 1 case) and RC-540 (kind "no-op write", 2 cases), each journal
  Go's records from the stop-(a) G7 failures; `check_declared_journal` and the `Helper.case` block: generation stops
  when a declared case is missing, a rule already marks it, its output has no `calls`, the journal equals the fork's
  ("the declared journal equals the fork's"), or it differs beyond its kind ("differs from the fork's beyond a pure
  call / no-op write"). `lab_output` = the fork's output with only `calls` replaced. `header.deviations` carries
  `kind` (`rule` / `declared journal (<kind>)`); `case_fields.deviation` and `.lab_output` reworded; module docstring
  names both kinds.
- Renames (condition 1): "provider part change only, with chunks: allowed" → "…: refused (full id)"; "method change
  with parser_config: reset only" → "method change with parser_config: the reset carries the write" (prod's side;
  Go's side is the RC-538 `lab_output`). `u7g/list_cases.py` `RENAMED` pairs them and marks "renamed from".
- Golden regenerated: sha256 `e5c12dd0b1bfcf0f30a4f58b0286913bb2adb8dceac31b02795faad589d1ac32`, 839 cases.
- Sidecar test (`vision_sidecar/test_fork_settings_golden.py`): the measured set {RC-333 rule (4 cases), RC-538 rule
  (the 2 residues by name), RC-539 (1 by name), RC-540 (2 by name)}; `…_the_lab_rules_or_declarations_change`; new
  `test_a_declared_journal_changes_only_the_calls`; G3 `test_two_resets_carry_the_write_in_the_last`; G10
  `test_vision_change_decision_cases` (the fixed 42-name list, the RC-333 cases' fork/lab results, the provider-part
  refusal, the sparse off→on in place); F-SET-10's refused `update_chunk_method` journal → `get_parser_config`, then
  the refused reset; the anchor test renamed and expecting "the reset block right after the reset setup".
- Go: `TestEmptyParserConfigPlansANoOpWrite` (`internal/forksettings/reset_config_test.go`, condition 4): stored `{}`,
  `pipeline_id` + `parser_config: {}` → one write that changes nothing (`ApplyConfigWrite` written=false); method
  switch + `parser_config: {}` → `[false, true]` (the empty merge, then the defaults). G8's no-op first write is
  therefore VERIFIED, not UNVERIFIED. No other Go change.

### Condition 2: `./internal/service/dataset/...` first

Run before any mutant on the stop-(a) Go tree: `ok ragflow/internal/service/dataset 11.420s` (includes
`TestForkGuardSettingsGolden` and the provider-part guard-text cases). No Go change forced.

### G2 and G5 (final)

- G2: two `gen.sh` runs on a `git archive HEAD` copy plus the edited generator: both
  `e5c12dd0…d1ac32`, empty stderr, rc 0.
- G5 (`u7g/g5_listing.txt`, committed golden vs final): `EQUAL 777, DIFFERS 15, MISSING 17, NEW 47`.
  `_apply_vision_store_changes` MISSING 17; `_vision_change_decision` NEW 42; document PATCH EQUAL 116, DIFFERS 6
  (the `get_parser_config` position only: all flags true), NEW 4 (G8, the empty-carry pipeline case, the two-reset
  case, F1); `update_chunk_method` EQUAL 3, DIFFERS 8, NEW 1 (the RC-538 pair, one of them "renamed from 'method change
  with parser_config: reset only'"); vision guard EQUAL 15, DIFFERS 1 (the RC-332 flip, "renamed from '…: allowed'"),
  exactly 1 non-(b). Every other family equal.

### G7 path proof (condition 5)

Golden top-level keys `header`, `helpers`; 32 helpers, 839 cases. Per helper: trigger_enrichment_backfill 12,
update_parser_config (pure part) 17, METHOD_INDEPENDENT_FORK_KEYS 1, VISION_PARSER_CONFIG_KEYS 1,
_compilation_template_group_id_changed 6, _effective_vision_stages 40, _flatten_parser_config_ext 33,
_merge_parser_config 6, _normalize_legacy_raptor_config 9, _normalize_parser_config_compilation_template_group_ids 6,
_parser_config_compilation_template_group_ids 8, _propagate_vision_settings_to_unparsed_documents 83, _run_sync
apply_kb block 7, _vision_change_decision 42, deep_merge 8, document PATCH config path 126,
document_ocr_override_changed 10, get_parser_config 77, graphrag_effective_limits 42, merge_document_parser_config 10,
normalize_ocr_config 6, remap_dictionary_keys 4, turn2jsonschema 65, update_chunk_method 12, update_dataset
chunk-method block 36, update_dataset embedding guard block 7, update_dataset ext + auto_metadata_config block 19,
update_dataset parser_config block 48, update_dataset vision guard block 16, update_metadata_config write 16,
validate_document_update_fields 40, vision_search_stages 26. `portedElsewhere` = {embedding guard block (7 cases) →
`internal/service/dataset TestForkGuardSettingsGolden`}. `go-lab-test.sh -v ./internal/forksettings/...`: 832
`=== RUN TestGoldenCases/` lines = 839 − 7; package ok, no FAIL.

### Input shapes × pins (U7-G, final)

| Shape (row) | Path | Pin |
|---|---|---|
| route case, prod and Go equal (777 + the 6 moved-`get_parser_config` PATCH cases) | `outputsEqual` multiset | G7, G9 |
| route case, two resets (same method on a pipeline + config reset) | reset stub carry | G3 sidecar test, G7 |
| route case refused by `reparse_blocked`, method switch | declared journal, pure call | RC-539, G7, sidecar measured set |
| route case, present empty `parser_config` (G8, empty carry) | declared journal, no-op write | RC-540, G7, `TestEmptyParserConfigPlansANoOpWrite` |
| helper case with `parser_config` in the request (the 2 residues) | RC-538 rule | G7, sidecar measured set by name |
| helper case without `parser_config` | prod carries defaults, Go writes them | G7 (unmarked) |
| vision decision, 42 cells incl. 4 RC-333 | `runVisionDecision` | G7, G10 sidecar list |
| vision guard, provider part change with chunks | `PlanVisionGuard` full id | G7 (B5 second half) |

### Mutants (U7-G; Go ones an overlay of one file, `-count=1`; generator ones on a `git archive` copy via `gen.sh`)

| Mutant | Result |
|---|---|
| the reset stub drops its applied write | golden: 34 cases differ; G7 26 subtests FAIL |
| the reset stub stops recording the write call | golden: 41 differ; G7 32 FAIL; sidecar `test_two_resets_carry_the_write_in_the_last` FAIL (G3) |
| the runner records `get_parser_config` at the write again | G7 FAIL: `update_chunk_method/method change, reset refuses`, `…switch to book, reparse blocked` |
| the comparator relaxes every call's order | `TestGoldenCallsComparator` FAIL ("a swapped reset and write") |
| the `get_parser_config` records compare as a set | `TestGoldenCallsComparator` FAIL ("a duplicate get_parser_config") |
| `PlanVisionGuard` strips the provider again | G7 FAIL `vision guard/provider part change only, with chunks: refused (full id)` (B5 second half); `service/dataset` stays ok (its B5 cell is the point rule) |
| `VisionChangeDecision` checks the stage raise before `current == 0` (B23/G7 step swap) | G7 FAIL (4 `_vision_change_decision` cases), `TestVisionChangeDecision` FAIL |
| an empty `parser_config` plans no merged-config write | `TestEmptyParserConfigPlansANoOpWrite` FAIL (both rows), G7 FAIL (RC-540 cases and 3 more) |
| one call altered in a declared journal (RC-539 `chunk_method` book → naive) | generation rc 0 (still a pure call); G7 FAIL (1 subtest) |
| a removed declaration (`del DECLARED_JOURNALS["RC-540"]`) | sidecar `test_deviations_are_declared_and_used` FAIL; G7 FAIL (2) |
| the declared journal equals the fork's | generation stops: "the declared journal equals the fork's" |
| a no-op-write declaration with an extra reset | generation stops: "differs from the fork's beyond a no-op write" |
| a pure-call declaration with an extra write | generation stops: "differs from the fork's beyond a pure call" |
| the RC-538 rule drops every carry (over-broad) | sidecar `test_deviations_are_declared_and_used` FAIL (RC-538 marks more than the 2 residues); G7 FAIL (5) |
| the RC-538 rule absent | stop (a)'s state: G7 FAIL on exactly the 2 residues (see G7 above) |

### Gate (stop (b), final tree)

- Sidecar `test_fork_settings_golden` in the lab image on a `git archive` of the staged tree (`git write-tree`
  `1f7c1af3…`): 31 tests OK. `test_canonical_validate` on the same copy: 31 OK. `vendor_tool.py verify`: verified
  true, 1452 files (no vendored file changed).
- Four packages `./internal/engine/qdrant/... ./internal/forksettings/... ./internal/service/dataset/... ./internal/dao/...`
  `-count=1`: `ok` engine/qdrant (U2 pin `TestNoVisionNameOutsideTheCodec` included), forksettings,
  forksettings/validate, service/dataset, dao, dao/locktest, dao/transaction.
- `./internal/...` `-count=1`: 162 `ok`, no FAIL (baseline 162).
- §5 grep over `internal/`: no `runForkVisionSteps`, `DeleteSparseVectorsByDataset`, `VisionCollectionState`,
  `PlanVisionStoreSteps`, `stripProvider`, `VisionStorePlan`, `runVisionStore`.
- All-tags compile (`RAGFLOW_GO_TAGS=integration,e2e,manual`, `-run '^$' ./internal/... ./tools/... ./cmd/...`): fails
  only on `internal/ingestion/task/pipeline_e2e_test.go:75:44` and `:99:39` (RC-497).
- Build `bash build.sh --go` (builder image, worktree read-only, `bin` = `build-u2adm/bin-prc267`): rc 0,
  `Linker: Ubuntu LLD 20.1.8`, `ragflow_server` sha256 `53dc9de8746342f57889e833dc713e571b82787028b15ee80d32e9ca6b989da9`,
  `ragflow-cli` `78adf45a…` unchanged. `--api`, `--admin`, `--ingestor`, `--syncer --help`: their `Usage:` line
  each. Not deployed.
- `gofmt -l internal/`: nothing.
- Known red not touched: the RC-357 row of `test_canonical_plan` (U8).

### Open risks (stop (b))

- RC-539 and RC-540 are journals typed by hand from Go's records; the generator only checks their kind against the
  fork's, so a Go change that alters these journals fails G7 (intended) and needs the declaration edited.
- The RC-538 rule's carry condition is the route's (`req.get("parser_config")` truthy); a helper case with an empty
  `parser_config` and a method change is not in the golden (the route form G8 is).
- Commits 2 and 3 deploy together with U8 (design D4); nothing deployed.

## Sol r1 (diff)

Findings: `u7_diff_sol_r1.md` (gpt-6.2-sol, commits `a7a2ba412`, `d4da7a894`), verdict after verification SHIP WITH
FIXES; the lead verified F1, F2, F4 and F5 against the code.

- **F1** (commit 2, non-string `vision_retrieval_id` through `ext` skips the model refusal): register RC-542 (class C).
  No code change in this round. The reach through `ext` was withdrawn by sol r2 F2: the typed-ext check refuses it
  (run).
- **F2** (commit 3, the "no-op write" kind ignored write positions): fixed in `check_declared_journal`. The fork's
  effectful calls must now be a subsequence of the journal's, in order; the non-write calls must be equal as lists;
  so every journal call left over is the argument-less `DocumentService.update_parser_config`. "pure call" is
  unchanged. No declared extra-write count (the leftover rule is enough for the two declarations). Limit: the write
  records carry no arguments, so a journal that keeps one write after the reset and adds another before it is
  indistinguishable from a moved write plus an added one, and passes; Go's comparator checks the declared order
  strictly.
  Mutants (on `git archive` copies via `gen.sh`; "old" = the checker at `d4da7a894`):

  | Mutant of an RC-540 declaration | new checker | old checker |
  |---|---|---|
  | (a) the fork's write moved before the reset (G8: both writes before the reset) | stops: "differs from the fork's beyond a no-op write" | rc 0 (the gap) |
  | (b) an extra non-write call (`reparse_blocked` after the write, pipeline case) | stops (same text) | stops |
  | (c) one of the fork's effectful calls dropped (G8's reset) | stops (same text) | stops |

  Reruns on the fixed tree (staged tree `5b3a958a`): G2 two `gen.sh` runs byte-identical,
  `e5c12dd0b1bfcf0f30a4f58b0286913bb2adb8dceac31b02795faad589d1ac32` = the committed golden (declarations unchanged),
  empty stderr; sidecar `test_fork_settings_golden` 31 OK in the lab image; `go-lab-test.sh -count=1 -run TestGolden
  ./internal/forksettings/`: `ok`.
- **F3** (nit, recorded, no code change): known gap of the Go test recorder. `recordPlannedDefaults` records only
  successful plan steps with a non-empty `DefaultsFor`, so on the `update_chunk_method` helper path an empty
  `chunk_method` (defaults computed, nothing recorded) and an unknown method (error before recording) record no
  `get_parser_config`, unlike the fork's recorder. No golden case reaches either shape (an empty-method case would
  fail G7 visibly; an unknown method is compared by exception class only), and the PATCH route never takes them
  (truthiness check, `document.go:569`).
- **F4** (register): RC-538's reach text corrected by the lead ("no defect on the route" was wrong: a method-switch
  PATCH whose merge comes out empty with `parser_config_reset_keys` keeps the reset key in prod, Go deletes it), and a
  new register entry RC-543 for that prod behaviour (prod defect; Go's behaviour is the intended one; no golden case).
- **F5** (register): RC-540's cost (an extra locked read and transaction, not a row write) and RC-541's citation
  (`parser_config.go:284`, `flattenParserConfigExt`) corrected in the register text by the lead.

## Sol r2 and the astra pass (diff, 2026-12-07; the last review round)

Reports: `u7_diff_sol_r2.md` (gpt-6.2-sol, rollout `01a24f28-3b95…`) and `u7_diff_astra.md` (gpt-6-astra, rollout
`01a24f28-ae3b…`). The models were confirmed from the rollouts. The two runs shared one scratch `codex.out`, and
the astra thread also answered the sol brief in a second turn. The astra agent ignored that answer, and each
report is its own run's final section. Both verdicts are SHIP WITH FIXES. The lead verified every finding kept
against the code. No code change came out of either review, so the gate at `666ee6021` stands.

- **Sol r2, the F2 fix:** clean. Probes of the checker at `666ee6021` and `666ee6021^`: a moved fork write passed the
  old checker and now stops generation. The residual is the one already recorded. All three declared cases pass on
  the golden's real calls.
- **Sol r2 F1, F2 (RC-541, RC-542 reach):** sol r1's client reach is withdrawn. The lead confirmed that Go validates
  before the decision (`fork_routes.go:466`, then `:483`, then `:552`). The lead also ran the real vendored
  `UpdateDatasetReq` (`ragflow-go-lab-app:local`, `/lab-python`, `--volumes-from ragflow-go-app-api-1`,
  `--network none`, worktree vendor mounted read-only). A body `{"name": "x", "parser_config": {"ext": …}}` was
  refused at its own field for `vision_retrieval_id` `true`, `1` and `{"a": "x"}`, `vision_sparse_mode`
  `{"a": 2}` and `vision_sparse_model_id` `{"a": 2}`. The control `"m1"` failed only on the missing `dataset_id`.
  The sol agent's own probe re-declared the annotation and was not a run of the model. Both entries stay C, now on
  a stored-value trigger. The "Known gap" section above and r1's F1 line are superseded; `u7_diff_sol_r1.md` stays
  as history.
- **Sol r2 F3, F5 (RC-543):** the entry now covers the same-method PATCH (`document_api_service.py:140-142`,
  `document_api.py:408`, `:416-417`; read from code, not run), and its proposal is narrowed to keeping the route's
  `remove_keys`.
- **Sol r2 F4 (RC-540):** the `pipeline_id: "p1"` case is marked planner-only (`fork_document_update.go:150-152`).
- **Sol r2 nits:** RC-538 and RC-543 citations corrected.
- **Astra F1 → RC-544 (C, Low):** after a tenant-lock lease lapse, an old-generation run's record write
  (`SetVisionSettings`, unconditional on the generation) can overwrite the record a bump cleared. With one lapse it
  heals at the first gN ingest. A lasting wedge needs a second lapse, of the old run's own lease. The lead's ruling:
  record it, no code in U7. Three reasons: the review rounds are spent; a generation-conditional write is a new
  guard whose writer list is reviewed first; and `RowsAffected == 0` already means "no fork profile". RC-544 is
  binding on the U9 design.
- **Astra F2 (design text):** the W4 row and R5 are corrected in `u7_design.md`. A run that makes no further fenced
  call, such as its last range or a single-call enrichment, completes unchecked until U9's gate exists.
- **Astra, verified clean:** with a healthy lease no writer escapes the re-plan compare, the locked generation
  check or the compare-and-set. The two count goroutines can neither leak nor race. The invariant holds:
  `BumpVisionGeneration` has one caller, `applyInTx`, and rolls back with `state.Generation++`. Open, and
  pre-existing: `Renew(background)` has no deadline (the Kvrocks body was not read), and R4's U9 lock survey.
- **Remaining risk at close:** all of it needs a W4 lapse. That covers the declared stranded points, RC-544 (a new
  consequence of U7's bump; pre-U7 interleavings not replayed) and the unfenced tail of astra F2 (pre-existing).
  The text-only items (RC-541, RC-542, RC-543, RC-540) are pre-existing behaviour. U7 introduced only the wrong
  reach text, and it is now corrected. U7 review is closed: sol r1 and r2, and the single astra pass.
