# Gate F slice F-f — vision write-time rules on fork-profile datasets (report, 2026-10-11)

Plan: `gate_f_plan_v2.md` §F5, amended by `gate_f_plan_v2_1.md` ("Fence for vision-setting changes", "Partial
items" F5), `gate_f_plan_v2_2.md` ("Store steps on absent collections", "Fence (N2, N6)") and `gate_f_plan_v2_3.md`
(F5/V22-6, V22-8). Hand-offs: `f_d_report.md` (F-f bullet), `f_e_report.md` deviations 1-2, `review_f_e*.md`. Fork
source of truth (read only): `ragflow_p1/api/apps/services/dataset_api_service.py` `update_dataset` (564-813),
`_propagate_vision_settings_to_unparsed_documents` (166-234), `api/apps/restful_apis/document_api.py` `_run_sync`
(1568-1652). Not committed; not reviewed by gpt-6.1-sol yet. No lab write, restart or deploy.

Status: implemented; unit tier green; mutation table below. Integration test compiled, not run (brief).

## Settled questions

### 1. Lock identity

- Every index call takes `CollectionLock(attempt.Collection)` right after the vision runtime lease
  (`internal/ingestion/forkrun/sidecar.go:163`); `attempt.Collection` is `"ragflow_" + scope.TenantID` for every range,
  text-only and vision alike (`runner.go:525-530`: the vision collection travels separately in
  `VisionAttempt.Collection`). The ingestor's `CollectionLock` builds the Kvrocks lock `"forkindex_" + collection`
  (`internal/ingestion/service/fork_document.go:98-101`). So the lock is tenant-wide:
  `forkindex_ragflow_<tenant_id>`, which is what plan v2.1 names. The only other holder is the manual tool
  `tools/golabforkindex` (same key).
- `scope.TenantID` is the run's tenant (`in.Tenant.ID`), loaded from the dataset's own `tenant_id`
  (`internal/ingestion/task/task_context.go:128`, `NewTenantDAO().GetByID(ctx, dao.DB, kb.TenantID)`); the route uses
  the dataset's `tenant_id` (`kb.TenantID`), the same tenant.
- The route takes exactly that key through one shared helper (`forkrun.IndexLockKey(forkrun.TenantCollection(tenant))`,
  which the ingestor's `CollectionLock` and the runner's collection use too), with a try-acquire of a few seconds (`forkrun.SettingsLockWait`), not `IndexBudget`; contention answers the
  named refusal `fork_vision_settings_busy` ("an index call of this tenant is running; retry").

### 2. Which refusals F-f lifts

- **Lifted on the route:** F-e's interim `fork_vision_settings` refusal (any `VISION_PARSER_CONFIG_KEYS` change on
  update, `fork_routes.go` ~:540) is removed; the vision write-time rules replace it.
- **Run path, read before deciding** (`forksettings.PlanVisionGuard`; `sidecar.go` `earlySettingsCheck`,
  `visionSettingsGate`, `VisionSettingsMismatch`, `ErrVisionSettingsUnrecorded`; `canonical_plan.py`
  `vision_admission`):
  - `VisionSettingsMismatch` (early check and gateway) is what a stored change used to run into. F-f reconciles the
    record under the tenant lock, or drops the collection and clears the record (the gateway then records the new
    snapshot at the create), so an admitted change never meets it. It stays as the guard against any other writer.
  - `ErrVisionSettingsUnrecorded` stays at run time; the route keeps a named refusal for the same state
    (`fork_vision_settings_unrecorded`: an existing per-dataset collection without a record while the dataset has
    chunks; at chunk count 0 the collection is dropped instead, which also heals the state).
  - Plan-mode `vision:adaptive_scope`, `vision:sparse_mode`, `vision:sparse_model`, `vision:model_ref`,
    `vision:legacy_model` stay at run time; the route refuses a change that leaves vision on with any of them
    (`fork_vision_settings_unsupported`, the refusal names the run's reason). Legacy and reference-only models were
    already refused by F13 before this check. `vision:non_pdf` is per document and stays the run's alone.
  - The fork's own guard (enable flip or model change with chunks) keeps its messages (unchanged from F-e).
  - New at run time: `ErrSettingsChanged` for a run that read its configuration before a committed change.
- **Admitted end to end now** (route and run): on a vision dataset, quantization none/int8/binary at any chunk
  count (in place on an existing collection, record reconciled); sparse mode off <-> `sentence_transformers` with
  the SPLADE model at any chunk count (the dataset's sparse vectors wiped in the existing per-dataset and legacy
  collections; the vision collection always has the sparse vector, `create_vision_idx`); the same model under another
  instance/provider with chunks (the fork's guard admits it; the record takes the new reference); any model, sparse or
  quantization change, and enabling or disabling vision, at chunk count 0 (an existing collection is dropped when the
  record would change); every retrieval-only vision key (`vision_topk`, `vision_rrf_*`, `vision_page_dpi`,
  `vision_token_pool`, ...) at any time; vision keys of a dataset with vision off (stored; the collection, if any, is
  untouched and its record kept).
- **Stays on the ledger's deferred list** (edited, `go_migration_execution.md` "Deferred refusals"): the run-refused
  settings above (adaptive scope, other sparse modes and models, legacy/reference-only models), and a change on an
  existing collection that cannot follow it: no record (`fork_vision_settings_unrecorded`) or another model's vectors
  while the dataset has chunks (`fork_vision_settings_model`).

### 3. `vision_settings` reconciliation

- Where the record is written today: not at dataset create. The gateway records the four keys when it is about to
  create the per-dataset vision collection (`ProcessSidecar.visionSettingsGate`, `sidecar.go:322-342`, through
  `VisionAttempt.Record` → `SQLStore.RecordVisionSettings` → `ForkProfileDAO.SetVisionSettings`); the lab-data
  importer writes it for imported vision datasets (`internal/forkquery/labdata/importer.go:649-659`,
  `visionSettingsFor`). Keys: exactly `vision_quantization`, `vision_sparse_mode`, `vision_sparse_model_id`,
  `vision_retrieval_id` (L26; `visioncanonical.VisionSettings.Map`; the sidecar's `VISION_SETTING_KEYS`,
  `canonical_plan.py:36`), values as `vision_admission` computes them (`canonical_plan.py:325-358`).
- F-f reconciles it inside `ForkProfileDAO.UpdateConfig`'s transaction (the `apply(tx, stored)` callback), under the
  tenant lock (rule below).

### 4. Schema gating for `settings_generation`

- `ForkDatasetProfile.SettingsGeneration` (`settings_generation`, bigint, not null, default 0). The table is in both
  AutoMigrate lists: `migrateModels` (`--migrate`) and `autoMigrateRuntimeModels` (every server mode, before the
  start check), and `TestForkProfileMigrationAddsTheVisionSettingsColumn` already pins that AutoMigrate adds a new
  column to an old table. So the column normally arrives on any start.
- `migrateForkSettingsGeneration` (`--migrate`, after AutoMigrate, before the backfill) adds it when AutoMigrate left
  it out (the `migrateIngestionTaskPipelineLogID` reason: AutoMigrate skips later columns after a swallowed failure);
  1060 is accepted. It uses `Migrator().HasColumn` with the model, not `addColumnIfNotExists`: that helper's
  `columnExists` reads `INFORMATION_SCHEMA`, which SQLite (the unit tier) does not have, so the step could not be
  pinned (deviation from the brief's wording, same effect on MySQL).
- No backfill, so the marker is not bumped: 0 is the right generation for every existing profile (the fence compares
  a run's value with the current one, any start value works). `requireForkSettingsBackfill` gains a schema check
  after the marker check: a profile table without the column refuses the start by name
  (`errForkSettingsGenerationMissing`). With AutoMigrate in server mode the check is close to tautological; it
  turns a silent AutoMigrate skip into a named start failure instead of every run and settings change failing on
  SQL.

### 5. `enable_vision_rag` on ingest

- The open item: `f_e_report.md` "Open items", F-f bullet: "Also `enable_vision_rag` on the ingest request (plan v1
  F4, `_run_sync`), not wired here." Plan v1 F4: "Ingest: `enable_vision_rag` request key (bool-checked)".
- The fork (`document_api.py:1568-1571, 1627-1630`): a present non-bool `enable_vision_rag` answers
  `ARGUMENT_ERROR` `"enable_vision_rag" must be a boolean.` before anything else; for every document the loop
  reaches, `parser_config["enable_vision_rag"]` is set to the value and stored with the run fields, whatever `run`
  is.

- Implemented as the hand-off says: the ingest request's `enable_vision_rag`. `IngestDocumentRequest.EnableVisionRAG`
  is kept raw (`json.RawMessage`) so `Ingest` answers the fork's own `CodeArgumentError` (101) text for a present
  non-boolean (null included) before anything else, instead of gin's binding error. A boolean is merged into each
  fork document's `fork_document_config` row (`applyForkVisionToggle`, `UpdateDocumentConfig`; profile read, then the
  row locked, L18): on a re-parse after the admission (which judges the toggled config) and before the clear, as the
  fork writes it in `update_by_id` before `_delete_document_indexes_for_reparse` (corrected in the fix round; the
  first version wrote it after the clear), for completed documents `run=1` without delete skips, and on the other
  `run` values after their own write (the fork writes it whatever `run` is). A fork document without its row is
  refused for the whole request before any document changes (`checkForkDocumentRow`). Documents of a dataset without
  a fork profile are left as upstream Go leaves them (as `apply_kb`). The run reads it through the fork's
  `effective_vision_config`: a document-level `false` opts out, a `true` never enables vision on a dataset without it.

## Behaviour (the route, in order)

`UpdateForkDataset` (`fork_routes.go`) → `updateForkDatasetPass` (one transaction, the F-e body) →
`fork_vision_settings.go`:

1. Settings-page refusal, validator, empty request (F-e, unchanged).
2. Pass 1: the whole update in one transaction: knowledgebase row `FOR UPDATE`, ext, pipeline refusal, then inside
   `UpdateConfig` (profile `FOR UPDATE`) the fork's blocks (`planForkDatasetConfig`: parent_child, merge, the fork's
   vision guard with its messages, chunk-method block, F13) and `decideForkVision` (the merged config's
   `VISION_PARSER_CONFIG_KEYS` diff after the F13 rewrite; the run-parity refusal), then name uniqueness, columns,
   permission, embedding availability, pagerank, connectors. Without a vision change this pass commits (F-e's
   behaviour). With one it ends after the last refusal with `forkVisionPending` and rolls back: every refusal of the
   update has answered before any side effect.
3. V22-8: `CountActiveByDatasetID` > 0 → `fork_vision_settings_running`.
4. Tenant index lock `forkindex_ragflow_<tenant_id>` (`forkSettingsLock`, Kvrocks, TTL 5 min renewed every minute,
   try-acquire `forkrun.SettingsLockWait` = 5 s): held → `fork_vision_settings_busy`; Kvrocks unusable → named
   refusal.
5. V22-8 again under the lock (a task created between 3 and 4; the tail window of a run past its last index call is
   still an active task).
6. Store-step plan under the lock (`planForkVisionSteps`): the dataset's chunk count, the record and every collection's
   existence read fresh; rules in L31 / the function comment; refusals `fork_vision_store`,
   `fork_vision_settings_unrecorded`, `fork_vision_settings_model`.
7. Store steps (`runForkVisionSteps`): drop, sparse wipes (per-dataset, then legacy), quantization; any failure →
   `fork_vision_store`, nothing stored.
8. Pass 2 on the lease context (a lost lock cancels the transaction): the same body; inside `UpdateConfig` the
   decision re-planned on the locked config must equal pass 1's and the chunk count's zero-ness must equal step 6's
   (`fork_vision_settings_concurrent`); then `WriteVisionState` (record reconciled, generation + 1) and the
   propagation, all in the update's transaction. Commit, then the lock is released.

Run fence: `Runner.Run` passes `profile.SettingsGeneration` (the profile read that supplies `kb_parser_config`) and a
reader of the current value (`Store.SettingsGeneration`) in every `IndexAttempt`; `ProcessSidecar.Index` compares them
right after `hold(CollectionLock)` and before `newGateway`, for text-only and vision ranges.

## Deviations and choices

1. **Any `VISION_PARSER_CONFIG_KEYS` change counts, including F13's rewrite of `tenant_vision_retrieval_id`** (the
   brief: "bumped on any VISION_PARSER_CONFIG_KEYS change"). F-e took its interim diff before the rewrite. Effect: the
   first save of a vision dataset whose row lacks the tenant model id (the imported production rows) takes the lock
   path once (V22-8, lock, generation + 1); later saves store the same id and are no change.
2. **V22-8's set** is `common.ActiveTaskStatuses` (CREATED, SCHEDULED, RUNNING, STOPPING), the set F-e's
   `CheckReset` uses; the plan names CREATED/RUNNING/STOPPING (`docRunFromTasks` maps SCHEDULED to UNSTART). A
   queued task is a run about to read the config, so the superset is the safe direction.
3. **Go's progress convention pinned against the fork's:** the fork's skip is `chunk_num or progress > 0` and its
   running documents have `progress > 0` (`begin2parse`). Go writes `progress 0` at run start
   (`resetDocumentForRun`), `-1` after a failed or stopped run (`markTerminalProgress`), `1` when done; a running Go
   document therefore looks unparsed. The V22-8 refusal (no active task) is what keeps propagation and the
   empty-collection drop off running documents; with it, the fork's rule selects never-run, reset and failed
   documents in both systems. Pinned by `TestUpdateForkDatasetVisionPropagatesToUnparsedDocuments` (0 and -1
   propagated, 1 with no chunks and chunks > 0 skipped) and the refusal cases.
4. **Propagation is all-or-nothing** (plan: one transaction); the fork logs a failed listing or write and keeps the
   saved config. Documents without a fork row are skipped (their runs read the dataset config).
5. **A failing store step on an existing collection refuses** (plan v2.3; fork defect F-SET-16 entered).
6. **Empty-collection drop** at chunk count 0 when the record would change or vision is turned off (plan F4's "model
   or schema change", defined here); the fork has no such step (fork defect F-SET-17 entered). It also fires when
   vision is already off and only a retrieval-only vision key changes at chunk count 0: intended and harmless, the
   collection holds no chunk of the dataset and the next vision ingest creates it with the then-current settings. Points of a failed
   run in that collection go with it (the purge then finds no collection, which it treats as done).
7. **Window between the store steps and pass 2** (plan v2.2, the fork has it too): a refusal that depends on state
   changed in between (a name taken meanwhile, an embedding model removed, a concurrent config write) refuses after
   the idempotent steps ran; a retry completes. A refused pass 2 after a drop leaves the old record with no
   collection, which the gateway replaces at the next create.
8. **Two passes instead of a separate pre-check:** the same transaction body runs twice, so no refusal can exist in
   the write path without also answering before the lock; the cost is a second validation of the vision reference
   (the resolver is read-only).
9. **The route's own refusals** (`fork_vision_settings_unrecorded`, `_model`, `_unsupported`, `_running`, `_busy`,
   `_concurrent`, `fork_vision_store`) are lab refusals with code 102 (`CodeDataError`, the update's refusal code).
10. **Ingest:** Go's RUNNING path skips documents with an active task (upstream Go), so they do not get the toggle,
    where the fork refuses the whole request; recorded, not changed here. (Completed documents skipped without
    delete do get it since the fix round.)
10a. **Known limits of the null-flag handling** (review_f_f_fix2, recorded, not fixed by operator decision):
    F2: a document toggled to `enable_vision_rag: true` (ingest toggle) under a null dataset flag after a settings
    save is never judged against the record; its run fails closed with `VisionSettingsMismatch`. F3 (over-refusal
    in the N1 branch) went away with that branch (Fix round 3, follow-up).
11. **Rebase prompt numbering:** the brief's "L30" is Gate F's L31 (renumbered by plan v2.1; L30 is Gate Q1). L18,
    L26 and L31 are amended.
12. **Edit method** (disclosed as F-e did): besides Edit/Write, edits were applied by Python exact-string replacement
    from Bash, each asserted to match exactly once (`fork_routes.go` body move, `sidecar.go`, `runner.go`,
    `store.go`, `fork_document.go`, `migration.go`, `database.go`, `fork_profile.go` (entity and DAO), the document
    service files, test fixtures); two gofmt diffs from the builder were applied with `patch`.

## Files

- New: `internal/service/dataset/fork_vision_settings.go`, `internal/forksettings/vision.go`, tests
  `internal/service/dataset/fork_vision_settings_test.go`, `fork_vision_settings_integration_test.go` (tag
  `integration`), `internal/forksettings/vision_test.go`, `internal/ingestion/forkrun/settings_fence_test.go`,
  `internal/dao/fork_settings_generation_test.go`, `internal/service/document/ingest_vision_toggle_test.go`, this
  report.
- Changed: `internal/service/dataset/fork_routes.go`, `internal/entity/fork_profile.go`, `internal/dao/fork_profile.go`,
  `internal/dao/migration.go`, `internal/dao/database.go`, `internal/ingestion/forkrun/{sidecar,runner,store}.go`,
  `internal/forksettings/dataset.go` (comment), `internal/ingestion/service/fork_document.go`, `internal/service/document/{document,document_ingest,document_parse,fork_document_update}.go`;
  tests `internal/handler/document_test.go` (one test added), `internal/service/dataset/fork_routes_test.go` (F-e's interim-refusal case removed, the F13 re-verification
  test takes the lock path), `internal/ingestion/forkrun/{runner,sidecar,toc,vision,record_manual}_test.go` (fake
  store method, fence reader on attempts that reach the lock); docs `docs/develop/go_lab_rebase_prompt.md` (L18, L26,
  L31), `docs/develop/go_migration_execution.md` (deferred list), `docs/develop/audits/fork_defects_for_production.md`
  (F-SET-16, F-SET-17).

## Test results

```
scratchpad/ff/builder-fmtvet-ff.sh (gofmt -l + go vet: forksettings/..., dao, service/document, service/dataset, entity,
  ingestion/forkrun, ingestion/service, handler, cmd, tools/golabforkindex)
  -> gofmt-exit=0 (no file listed, after two builder gofmt diffs applied with patch), vet-exit=0 (ff/fmtvet-final.log)
builder-vet.sh -tags integration ./internal/service/dataset/ ./internal/dao/ ./internal/ingestion/forkrun/ ./internal/service/document/
  -> exit 0 (the integration test compiles; not run, per the brief)
builder-vet.sh -tags manual ./internal/ingestion/forkrun/ -> exit 0 (record_manual_test.go's fake store)
builder-test.sh ./internal/dao/... ./internal/forksettings/... ./internal/handler/... ./internal/service/... ./internal/entity/...
  ./internal/server/... ./cmd/... ./internal/ingestion/... ./internal/forkquery/... ./internal/router/... ./internal/syncer/...
  ./internal/admin/... ./internal/engine/... -count=1
  -> exit 0, 59 packages ok, no FAIL (ff/final.log)
```

An earlier run that also included `./tools/...` failed only `tools/golabinfra` `TestActualOfflineCompose` ("effective
Compose differs from frozen isolation/resource policy"): it renders `docker/compose.go-stack.yml` with the builder's
docker CLI; F-f touches no compose file. Unrelated; not investigated further.

New pins: `internal/service/dataset/fork_vision_settings_test.go` (`TestVisionFixtureRecordIsTheRunsSnapshot`,
`TestUpdateForkDatasetVisionStoreSteps` (9 cases), `TestUpdateForkDatasetVisionRefusesBeforeAnySideEffect` (10 cases),
`TestUpdateForkDatasetVisionRefusesWithoutAVisionStore`, `TestUpdateForkDatasetVisionReplansUnderTheLock`,
`TestUpdateForkDatasetWithoutVisionChangeTakesNoLock`, `TestUpdateForkDatasetVisionPropagatesToUnparsedDocuments`,
`TestUpdateForkDatasetVisionPropagationFailureRefuses`); `fork_vision_settings_integration_test.go`
(`TestIntegrationForkVisionStoreStepsOnQdrant`, tag `integration`, guarded to the lab Qdrant and a conformance prefix;
compiled, not run); `internal/forksettings/vision_test.go` (`TestVisionAdmission` (13 cases), `TestCopyConfigIsDeep`);
`internal/ingestion/forkrun/settings_fence_test.go` (`TestIndexLockKeyIsTheTenantCollectionLock`,
`TestIndexFencesASettingsChange` (4 cases), `TestRunCarriesTheSettingsGeneration`);
`internal/dao/fork_settings_generation_test.go` (`TestForkSettingsGenerationSchemaGate`, `TestForkProfileVisionState`);
`internal/service/document/ingest_vision_toggle_test.go` (`TestIngestEnableVisionRAG`);
`internal/handler/document_test.go` (`TestDocumentIngestRoutePassesEnableVisionRAGRaw`). The fakes journal the tenant lock
and every store call with the settings generation the database holds at that moment, so the order "refusals, lock,
steps, transaction, unlock" is asserted, not inferred.

## Mutation table

Each mutant is a scratch copy of one file mounted read-only over `/src/<file>` in the builder
(`scratchpad/fd/builder-test-mut.sh`); the live tree was never changed. Runner `scratchpad/ff/ff_mutate.py`, logs
`scratchpad/ff/mut/F*.log`, results `scratchpad/ff/mut/results.jsonl`.

| # | File | Mutation | Result |
|---|---|---|---|
| F01 | service/dataset/fork_routes.go | first pass commits a vision change without the lock | KILLED (TestUpdateForkDatasetReverifiesTheVisionReference, TestUpdateForkDatasetVisionPropagatesToUnparsedDocuments, TestUpdateForkDatasetVisionPropagationFailureRefuses, TestUpdateForkDatasetVisionRefusesBeforeAnySideEffect, TestUpdateForkDatasetVisionRefusesWithoutAVisionStore, TestUpdateForkDatasetVisionReplansUnderTheLock, TestUpdateForkDatasetVisionStoreSteps) |
| F02 | service/dataset/fork_vision_settings.go | V22-8 refusal removed | KILLED (TestUpdateForkDatasetVisionRefusesBeforeAnySideEffect) |
| F03 | service/dataset/fork_vision_settings.go | V22-8 re-check under the lock removed | KILLED (TestUpdateForkDatasetVisionRefusesBeforeAnySideEffect) |
| F04 | service/dataset/fork_vision_settings.go | lock taken for the dataset id instead of its tenant | KILLED (TestUpdateForkDatasetVisionStoreSteps) |
| F05 | service/dataset/fork_vision_settings.go | legacy wipe without CollectionExists | KILLED (TestUpdateForkDatasetVisionStoreSteps) |
| F06 | service/dataset/fork_vision_settings.go | quantization on an absent collection | KILLED (TestUpdateForkDatasetVisionStoreSteps) |
| F07 | service/dataset/fork_vision_settings.go | per-dataset wipe on an absent collection | KILLED (TestUpdateForkDatasetVisionStoreSteps) |
| F08 | service/dataset/fork_vision_settings.go | empty-collection drop removed | KILLED (TestUpdateForkDatasetVisionStoreSteps) |
| F09 | service/dataset/fork_vision_settings.go | drop ignores the chunk count | KILLED (TestUpdateForkDatasetVisionRefusesBeforeAnySideEffect, TestUpdateForkDatasetVisionStoreSteps) |
| F10 | service/dataset/fork_vision_settings.go | record not reconciled to the new settings | KILLED (TestUpdateForkDatasetVisionStoreSteps) |
| F11 | service/dataset/fork_vision_settings.go | record kept without a collection | KILLED (TestUpdateForkDatasetVisionStoreSteps) |
| F12 | service/dataset/fork_vision_settings.go | unrecorded collection refusal removed | KILLED (TestUpdateForkDatasetVisionRefusesBeforeAnySideEffect) |
| F13 | service/dataset/fork_vision_settings.go | model check against the record removed | KILLED (TestUpdateForkDatasetVisionRefusesBeforeAnySideEffect) |
| F14 | service/dataset/fork_vision_settings.go | generation not bumped | KILLED (TestUpdateForkDatasetVisionPropagatesToUnparsedDocuments, TestUpdateForkDatasetVisionStoreSteps) |
| F15 | service/dataset/fork_vision_settings.go | locked re-plan comparison removed | KILLED (TestUpdateForkDatasetVisionReplansUnderTheLock) |
| F16 | service/dataset/fork_vision_settings.go | sparse wipe failure ignored | KILLED (TestUpdateForkDatasetVisionRefusesBeforeAnySideEffect) |
| F17 | service/dataset/fork_vision_settings.go | propagation removed | KILLED (TestUpdateForkDatasetVisionPropagatesToUnparsedDocuments) |
| F18 | service/dataset/fork_vision_settings.go | run-parity refusal removed | KILLED (TestUpdateForkDatasetVisionRefusesBeforeAnySideEffect) |
| F19 | forksettings/dataset.go | propagation ignores progress | KILLED (TestUpdateForkDatasetVisionPropagatesToUnparsedDocuments) |
| F20 | forksettings/dataset.go | propagation ignores chunks | KILLED (TestUpdateForkDatasetVisionPropagatesToUnparsedDocuments) |
| F21 | service/dataset/fork_vision_settings.go | no vision store admitted | KILLED (TestUpdateForkDatasetVisionRefusesWithoutAVisionStore) |
| F22 | service/dataset/fork_vision_settings.go | propagation failure ignored | KILLED (TestUpdateForkDatasetVisionPropagationFailureRefuses) |
| F23 | ingestion/forkrun/sidecar.go | settings fence removed | KILLED (TestIndexFencesASettingsChange) |
| F24 | ingestion/forkrun/sidecar.go | settings fence read before the tenant lock | KILLED (TestIndexFencesASettingsChange) |
| F25 | ingestion/forkrun/sidecar.go | an attempt without a fence reader admitted | KILLED (TestIndexFencesASettingsChange) |
| F26 | ingestion/forkrun/runner.go | run carries generation 0 | KILLED (TestRunCarriesTheSettingsGeneration) |
| F27 | ingestion/forkrun/runner.go | fence reads another dataset | KILLED (TestRunCarriesTheSettingsGeneration) |
| F28 | ingestion/forkrun/sidecar.go | lock key not the index calls' | KILLED (TestIndexLockKeyIsTheTenantCollectionLock) |
| F29 | dao/migration.go | start check without the column check | KILLED (TestForkSettingsGenerationSchemaGate) |
| F30 | dao/migration.go | migrate does not add the column | KILLED (TestForkSettingsGenerationSchemaGate) |
| F31 | dao/fork_profile.go | a nil record is not cleared | KILLED (TestForkProfileVisionState) |
| F32 | forksettings/vision.go | sparse model kept while sparse is off | KILLED (TestVisionAdmission) |
| F33 | forksettings/vision.go | sparse mode not normalised | KILLED (TestVisionAdmission) |
| F34 | forksettings/vision.go | adaptive scope not refused | KILLED (TestVisionAdmission) |
| F35 | service/document/fork_document_update.go | non-boolean enable_vision_rag admitted | KILLED (TestIngestEnableVisionRAG) |
| F36 | service/document/document_parse.go | parse start does not write enable_vision_rag | KILLED (TestIngestEnableVisionRAG) |
| F37 | service/document/document_ingest.go | other run values do not write enable_vision_rag | KILLED (TestIngestEnableVisionRAG) |
| F38 | service/document/document_ingest.go | missing fork row checked only after the clear | KILLED (TestIngestEnableVisionRAG) |
| F39 | service/dataset/fork_vision_settings.go | vision-off keep after the unrecorded refusal | KILLED (TestUpdateForkDatasetVisionStoreSteps) |
| F40 | service/document/document.go | enable_vision_rag never bound from the body | KILLED (TestDocumentIngestRoutePassesEnableVisionRAGRaw) |

40 mutants, 40 killed. First run (F01-F38): F01 and F38 did not compile (an unused variable) and were rewritten; F20 (propagation
ignores the chunk count) survived because every document with chunks also had progress 1, and F22 (a propagation
failure ignored) survived because nothing made propagation fail: `d-chunks-failed` (chunks, progress -1) and
`TestUpdateForkDatasetVisionPropagationFailureRefuses` were added; all four were killed on the re-run. After the advisor check, the record rule was reordered (vision off
over an existing collection keeps it whether or not it is recorded; the unrecorded refusal applies only while vision
stays on) and the handler boundary of `enable_vision_rag` was pinned: F39 and F40 were added and F12 re-run, all
killed. Not mutated:
`migrateSchema`'s call of `migrateForkSettingsGeneration` (no unit test runs `migrateSchema`; AutoMigrate adds the column
on the same path, so the call is a safety net), the warning log of a propagated opt-out override, the Kvrocks
`forkSettingsLock` default (tests replace it; its key comes from `forkrun.IndexLockKey`, pinned by F28).

## Open items

- The integration tier (`TestIntegrationForkVisionStoreStepsOnQdrant`) is compiled, not run (brief: no stack). The
  route's two passes, `WriteVisionState` and the propagation ran on SQLite only; MySQL's `FOR UPDATE` and the
  Kvrocks lock are exercised only through fakes.
- No gpt-6.1-sol review yet (route: `codex-code-reviewer`).
- `tools/golabforkindex` (manual tool) still builds its lock key as `"forkindex_" + collection`; the same key, not
  switched to `forkrun.IndexLockKey`.
- F-g (reset internals), F-h (acceptance through the API), the frontend gate (the Go settings page's component-scoped
  PUT stays refused) are unchanged.

## Deploy steps for the lab (not done; main session)

1. Back up the lab MySQL (`ragflow-go-stack-mysql-go-1`) per the ledger.
2. Run `ragflow_server --migrate` of this build once. Expected diff: one column,
   `fork_dataset_profile.settings_generation bigint NOT NULL DEFAULT 0` (AutoMigrate; `migrateForkSettingsGeneration`
   finds it present); no data change (the backfill marker exists, the backfill is skipped). Check: `SELECT
   COUNT(*) FROM fork_dataset_profile WHERE settings_generation <> 0` = 0.
3. Restart API, ingestor and admin together with this build: an old ingestor does not honour the fence, an old API
   still refuses every vision change. No configuration change is needed (the lock is the ingestor's Kvrocks key).
4. Smoke: a vision dataset PUT changing `vision_quantization` while no index call runs: answer 0, generation 1, the
   per-dataset collection's quantization changed, record reconciled.

Expectations for the main session before the smoke:
- Because F13's rewrite counts (deviation 1), the first `parser_config` save of each imported vision profile without
  `tenant_vision_retrieval_id` takes the lock path once: it answers `fork_vision_settings_busy` while any index call of
  that tenant runs, and `fork_vision_settings_running` while a document of the dataset has an active ingestion task.
- An imported dataset with vision on, chunks > 0 and an existing per-dataset collection but no record answers
  `fork_vision_settings_unrecorded` on its first vision-key change (its vision runs already refuse it,
  `ErrVisionSettingsUnrecorded`). The read-only F-d lab dump `scratchpad/fd/labdump.tsv` is where to count such
  profiles; not counted here.

## Progress log

- 2026-10-11: contract read (plan v2..v2.3, hand-offs, L18/L26/L31, fork source); Q1, Q3, Q5 settled; design next.
- 2026-10-11: route (two passes, tenant lock, store steps, locked re-plan, record, generation, propagation),
  `forksettings.VisionAdmission`, entity column, DAO state helpers, migration step and start check, run fence
  (`IndexAttempt.SettingsGeneration`/`CurrentGeneration`, checked after the tenant lock) written; dataset package green
  (`fork_vision_settings_test.go`). Next: forksettings/forkrun/dao pins, ingest `enable_vision_rag`, docs.
- 2026-10-11: pins, ingest `enable_vision_rag`, L18/L26/L31, ledger deferred list, F-SET-16/17 written; fmt/vet/unit
  tier green; 38/38 mutants killed.
- 2026-10-11: advisor check: record rule reordered (vision off keeps an unrecorded collection), handler pin for
  `enable_vision_rag`, stale `VisionKeysChanged` comment; F12/F39/F40 killed; fmt/vet and the unit tier re-run green. Not reviewed (gpt-6.1-sol review is the main session's).

## Fix round (review_f_f.md, gpt-6.1-sol, SHIP WITH FIXES; 2026-10-11)

Same boundaries (no commit, no lab or production write, builder scripts only). Symbols, callers and blast radius by
`codegraph impact` (saved in `scratchpad/ff/impact.txt`); one method-value reference codegraph did not list
(`chunk.go:776`, `prepare = document.NewDocumentService().PrepareForkReparse`) surfaced at vet, so
`PrepareForkReparse` keeps its signature and the overlay goes through a new `PrepareForkReparseWith`.

| # | Change | Pin | Mutation |
|---|---|---|---|
| 1 (High) | `forkrun.AdmitDocumentsWith` judges each document with an overlay over its config (`admitDocument`); `PrepareForkReparseWith` passes the ingest's `enable_vision_rag`; `StartParseDocuments` writes the toggle after the admission and before the clear (the fork's `update_by_id` then `_delete_document_indexes_for_reparse`). Report Q5 and L31 corrected (the first version said "after the clear"). | `TestIngestEnableVisionRAG`: the admit record carries the toggle, the row holds it when the purge starts (`reparsePurger.onPurge`), a refused admission writes no toggle and purges nothing | G01 overlay ignored, G02 no overlay passed, G03 toggle written after the clear: KILLED |
| 2 (Low) | `updateForkDatasetVision` re-runs the first pass under the lock before the store steps (refusals answer on the state the steps act on; a pass that no longer changes a vision key commits as an ordinary update); a refusal of the second pass after a store step names the steps that ran (`forkVisionSteps.ran`). Qdrant calls stay outside every transaction. The remaining window is the steps → second pass gap. | `…RefusesBeforeAnySideEffect` "name taken while waiting for the lock" (journal: lock, unlock, no store call); `…ReplansUnderTheLock` asserts "the vision store steps already ran: sparse vectors cleared in …" | G09 re-run removed, G10 annotation removed: KILLED |
| 3 (Medium) | `refuseNullVisionKeys` (in `decideForkVision`): a change that sets `enable_vision_rag` to null, or leaves `vision_quantization` / `vision_sparse_mode` null with vision on, is refused (`fork_vision_settings_null`): the run's `effective_vision_config` (canonical_plan.py:314-316) takes a dataset key only when it is not null. Refused rather than normalised, so the stored config is never rewritten by the lab. | `…RefusesBeforeAnySideEffect` "null quantization through ext" (`{"parser_config":{"ext":{"vision_quantization":null}}}` on an int8 vision dataset with chunks and a collection) and "null enable flag" | G06 null admitted, G07 enable check removed: KILLED |
| 4 (Medium) | The empty-collection drop also requires that the per-dataset collection holds no point of the dataset (`ScrollPoints`, `Scope{DatasetID}`, limit 1, under the lock); with points the collection is treated as populated (a model change is then `fork_vision_settings_model`). `forkVisionStore` gains `ScrollPoints`. | `…RefusesBeforeAnySideEffect` "points with a zero chunk count" (journal: lock, exists, points, unlock; no drop); the drop cases now journal the point check | G08 points ignored: KILLED; F09 re-run: KILLED |
| 5 (Low) | `run=1` without delete writes the toggle for the completed documents it skips, as the fork's loop does. | `TestIngestEnableVisionRAG` "completed, no delete" | G04: KILLED |
| 6 (Low) | `ProcessSidecar.Index` checks the generation also under the vision lease, before `earlySettingsCheck`, so a stale vision range fails with `ErrSettingsChanged` (re-checked under the tenant lock). | `TestIndexFencesAStaleVisionRange` (vision attempt with stale settings and a moved generation: `ErrSettingsChanged`, only the vision lease taken) | G05: KILLED |
| 7 (Low) | The integration test seeds points with sparse vectors for this dataset and another one in the per-dataset and the legacy collection and asserts that only this dataset's sparse vectors go; it also covers points with a zero chunk count (refused, collection kept) before the drop. | `TestIntegrationForkVisionStoreStepsOnQdrant` (compiled, not run) | — (not run) |
| 8 | Lab count by the main session (read-only): 0 datasets affected. Every vision-on dataset with chunks (music, Psychology) has a record; the record-less ones all have `enable_vision_rag` false, which keep their collection under the reordered rule. No code change. | — | — |

Mutations of this round: G01-G10 (10/10 killed after G02 and G09 were rewritten once for an unused variable;
G03 survived first and was killed after the purge-time row assertion was added), F09, F12, F15 re-run (killed).
Runner `scratchpad/ff/ff_mutate.py` (50 mutants), results `scratchpad/ff/mut/results.jsonl`.

Deviation 7 (window) narrows to the store steps → second pass gap. Deviation 10's second half is fixed.

Results:
```
scratchpad/ff/builder-fmtvet-ff.sh                                   -> gofmt-exit=0, vet-exit=0 (one gofmt diff applied with patch)
builder-vet.sh -tags integration (dataset, dao, forkrun, document, chunk) -> exit 0
builder-test.sh ./internal/{dao,forksettings,handler,service,ingestion,entity,router,syncer,server,admin,forkquery,engine}/... ./cmd/... -count=1
                                                                     -> test-exit=0, 59 packages ok, no FAIL (ff/fix-final.log)
```

## Fix round 2 (review_f_f_fix.md, SHIP WITH FIXES; 2026-10-11)

Main session's read-only lab count: N1 state (dataset `enable_vision_rag` null or missing) 0 of 26 profiles, but 42
document configs carry their own `enable_vision_rag: true`; N3 state (vision on with a null or missing quantization or
sparse mode) 0. The TCM import of production profiles comes next, so the states are fixed in code, not left to the
count. CodeGraph first for symbols and impact (`scratchpad/ff/impact-r2.txt`); no method value or callback was among
the changed symbols.

| # | Change | Pin | Mutation |
|---|---|---|---|
| N2 | `vision_adaptive_scope` joins the null guard (`visionRunKeys`: enable flag, quantization, sparse mode, adaptive scope). | `…RefusesBeforeAnySideEffect` "null adaptive scope" (`{"parser_config":{"ext":{"vision_adaptive_scope":null}}}`) | H01 KILLED |
| N1 | Vision is on as the run decides it: with a null or absent dataset flag, `decideForkVision` asks `ForkProfileDAO.AnyDocumentVisionEnabled` (inside the update's transaction) and, when a document's own config enables vision, judges the change, the run-parity refusals and the fork's guard (`PlanVisionGuard` with the flag taken as on: its refusals and store steps) as for a vision dataset. | `…VisionStoreSteps` "unset dataset flag, a document enables vision" (null flag, a document with `true`, record int8, `vision_quantization: binary` → quantize in place, record binary) | H04 KILLED |
| N3 | The null guard checks only keys the request changes; a null (or absent) quantization or sparse mode the request leaves alone stays the documents': the record keeps its value for those keys (`forkVisionChange.inherit`, applied in `planForkVisionSteps` to the drop decision and the record). | `…VisionStoreSteps` "stored null quantization stays the documents'" (stored null quantization, record int8, a vision-key save: no refusal, no step, record still int8) | H02, H03 KILLED |
| N4 | `Ingest` (`run=1`) builds one ordered list of started documents and completed documents that only take the toggle, and writes in that order. | `TestIngestEnableVisionRAGInRequestOrder` (doc-1 fails to start, completed doc-2 after it keeps its row) | H05 KILLED |
| N5 | When `earlySettingsCheck` answers `VisionSettingsMismatch`, `Index` re-reads the generation and returns `ErrSettingsChanged` if it moved. | `TestIndexReportsAMismatchAfterAGenerationChangeAsSuch` (moved → `ErrSettingsChanged`; unchanged → the mismatch) | H06 KILLED |

Four earlier mutants no longer matched the moved code and were re-targeted (F10, F13 on `want`; G04 on the ordered
list; G07 on `visionRunKeys`); re-run with F09, F12, G06, G08: all killed. Runner: 56 mutants, `--check` clean.

Results:
```
scratchpad/ff/builder-fmtvet-ff.sh                       -> gofmt-exit=0, vet-exit=0
builder-vet.sh -tags integration (dataset, dao, forkrun, document, chunk) -> exit 0
builder-test.sh ./internal/{dao,forksettings,handler,service,ingestion,entity}/... ./cmd/... -count=1
                                                         -> test-exit=0, 42 packages ok, no FAIL (ff/r2-final.log)
```

## Fix round 3 (coarse null rule; review_f_f_fix2.md; operator decision 2026-10-11)

Operator decision: one coarse fail-closed rule replaces the narrow null-key rules. Review F1 (Medium, regression of
N3: a stored null `vision_sparse_mode`, a document with its own mode, a `vision_sparse_model_id` save passed, wiped
the sparse vectors and the run then refused `vision:sparse_model`) is closed by it; F2 and F3 (Low) are recorded as
known limits (deviation 10a, L31). The lab import was running; no lab access.

- **Rule** (`refuseUnsetVisionKeys`, replacing `refuseNullVisionKeys`): any vision-key change is refused before any
  side effect (first pass, no lock, no store call) while any of `enable_vision_rag`, `vision_quantization`,
  `vision_sparse_mode`, `vision_adaptive_scope` is null or absent in the merged config (`fork_vision_settings_null`,
  code 102, naming the keys and asking to set them explicitly first). "Absent" counts as unset because the fork's
  `effective_vision_config` reads both the same way (`kb_config.get(key) is not None`). The sparse model id is not in
  the list: F1 is closed by the sparse mode, and a set mode with a null model on a vision dataset is already the
  run-parity refusal `vision:sparse_model`.
- **Exception:** a change that is only F13's `tenant_vision_retrieval_id` rewrite passes; it runs no store step and
  keeps the record (`forkVisionChange.rewriteOnly`, early return in `planForkVisionSteps`). Since review_f_f_fix3
  it applies only when the merged config has vision on (`isF13RewriteOnly`): only then did F13 run and replace any
  id the caller sent.
- **Deleted:** N3's inherit machinery (`forkVisionChange.inherit`, `inheritedKeys`, the record adjustment).
  `unsetKey` stays (rule and N1).
- **Kept:** N2 (adaptive scope is in the rule's keys), N4, N5. N1 was deleted in the follow-up below (superseded
  by the rule).
- **Consequence for default-created datasets:** the fork's defaults (`get_parser_config` base defaults) carry no
  `vision_quantization` and no `vision_adaptive_scope`, so the first vision-key change of such a dataset (including
  enabling vision) must send both explicitly; the refusal names them.

Pins (`internal/service/dataset/fork_vision_settings_test.go`; the vision fixture now sets every run-deciding key):

| Case | Expect |
|---|---|
| F1: stored null `vision_sparse_mode`, a document with its own `sentence_transformers`, a `vision_sparse_model_id` save | refused, no lock, no store call, nothing written |
| explicit-null requests (`ext.vision_quantization: null` on an int8 dataset with chunks; `enable_vision_rag: null`; `ext.vision_adaptive_scope: null`) | refused before any side effect |
| absent `vision_adaptive_scope` (a default-created dataset), `vision_topk` save | refused |
| null dataset flag with a document that enables vision | refused |
| F13 rewrite alone over a stored null quantization (record int8) | passes: lock, generation 1, no store call, record still int8 |

Mutations: I01 rule removed, I02 exception removed, I03 rewrite-only record keep removed, I05 absent not treated as
unset: all KILLED; H01 (adaptive scope out of the keys) KILLED; H04 (N1 branch disabled) SURVIVED (see above);
G06, H02, H03 retired with the deleted code. Runner: 57 mutants, `--check` clean.

Results:
```
scratchpad/ff/builder-fmtvet-ff.sh                       -> gofmt-exit=0, vet-exit=0
builder-vet.sh -tags integration (dataset, dao, forkrun, document, chunk) -> exit 0
builder-test.sh ./internal/{dao,forksettings,handler,service,ingestion,entity}/... ./cmd/... -count=1
                                                         -> test-exit=0, 42 packages ok, no FAIL (ff/r3-final.log)
```

### Fix round 3 follow-up (main session decisions)

- Absent counts as unset: kept (the operator's "null or unset" rule, matching `effective_vision_config`).
- N1 is superseded by the coarse rule and deleted: the document-decided vision branch in `decideForkVision` (and its
  `chunkNum`/`docVision` parameters), `ForkProfileDAO.AnyDocumentVisionEnabled` and `forksettings.Truthy`.
  `codegraph callers` showed no other user of either (the other `Truthy` is `pyvalue.Truthy`, unrelated); no test
  referenced them directly. Mutant H04 is retired (runner: 56 mutants, `--check` clean). The pin "null dataset flag
  with a document that enables vision" stays: it is now refused by the coarse rule.

### Fix round 4 (review_f_f_fix3.md, two Lows)

- The rewrite-only exception requires `forkTruthy(next["enable_vision_rag"])` (`isF13RewriteOnly`, used by the rule
  and by `rewriteOnly`), so a caller-sent `tenant_vision_retrieval_id` under a null flag no longer passes.
- Pins: "stored null quantization and tenant id, a vision-key save" (`{"vision_topk":7}` → "vision_quantization is
  null or unset", empty journal) and "null dataset flag, a caller-sent tenant id" (refused).
- Mutations: J01 (enable condition removed from the exception) and J02 (`slices.Equal` → `slices.Contains`) KILLED.
- Stale "Kept: N1" bullet of Fix round 3 corrected.
