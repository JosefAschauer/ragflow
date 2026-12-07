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
