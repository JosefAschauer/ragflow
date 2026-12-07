<!-- Written 2026-12-07 by a read-only explorer agent at prc267/go 51114c28a; saved by the lead. Facts only, not yet reviewed. -->

# P-RC267 U7 (route bump) — read-only enumeration

Worktree: /home/jo/rf/ragflow_go-prc267u0 (branch prc267/go). Read-only: only codegraph, grep, Read, `git show`/`git log` were run. No file in the worktree was written.

## How the enumeration was done

- Plan read: docs/develop/audits/prc267_go_plan_20261205/PLAN.md §2 D1 (lines 105-160), D2 (160-205), D6 (262-300), D7 (302-). §3/§4 U7 rows were not located by grep (the Grep tool is unavailable in this session; plain grep was not re-run on PLAN.md for "U7"). UNVERIFIED: the §3/§4 table rows themselves.
- Go symbol graph: `codegraph callers|callees <sym>` (and `node`) for each symbol in the brief. Callbacks and method values were not checked with Serena (not available to this agent); the test-seam variables (`forkSettingsLock`, `forkVisionStoreOf`) were checked by codegraph's `[references]` edges and by grep.
- Literals and fakes: grep over internal/ and vision_sidecar/ (Go and Python), excluding nothing else.
- Golden JSON: parsed with `python3 -I` (read-only).
- classes.tsv: `git show u0/revendor:docs/develop/audits/u0_revendor_20261206/u0x/classes.tsv` (the path exists), copied to the scratchpad, filtered on the class column.

What a missed site would look like: a Go writer of `knowledgebase.vision_generation` (none exists yet, per the brief), or a writer of `fork_dataset_profile.settings_generation` that uses a struct `Updates` or raw SQL rather than the DAO. The grep for `settings_generation` covered all of internal/ and cmd/ (Go only); the grep for `VisionSettings:`/`ForkDatasetProfile{` covered literals but the matches were not read one by one (see §6).

---

## 1. internal/service/dataset/fork_vision_settings.go — functions, roles, callers

Route entry: `UpdateForkDataset` (internal/service/dataset/fork_routes.go:482) calls `updateForkDatasetVision` (codegraph callers).

| Symbol | Location | Role | Callers / callees (codegraph) |
|---|---|---|---|
| `forkVisionStore` (interface) | fork_vision_settings.go:41-47 | Store methods the steps use: CollectionExists, DeleteSparseVectorsByDataset, SetVisionQuantization, DropVisionCollection, VisionCollectionState | Compile-time check `*qdrant.Client` at :49 |
| `forkVisionStoreOf` (var) | :53-63 | Returns the doc engine's `*qdrant.Client` via `VisionStore()`, nil when fork mode off. Test seam | Refs: planForkVisionSteps :357, runForkVisionSteps :484. Test caller: forkmode_off_test.go:201,205 |
| `forkSettingsLockTTL/Renew` (consts) | :67-70 | 5 min TTL, 1 min renew | — |
| `forkSettingsLock` (var) | :77-83 | Tenant index lock (`forkrun.IndexLockKey(TenantCollection)`), `SettingsLockWait`, exclusive | Refs: updateForkDatasetVision :268. Test seam: replaced in fork_vision_settings_test.go (`fakeSettingsSlots`, :161) and asserted by TestForkSettingsLockIsTheTenantSlotLock (:650) |
| `forkVisionChange` (struct) + `equal` | :145-169 | The change: changed keys, wipeSparse, quantization, settings, rewriteOnly, stagesRaised | `equal` is compared in applyInTx :516 |
| `decideForkVision` | :178-201 | Builds forkVisionChange from stored/next; refusals: unset keys (refuseUnsetVisionKeys :127), unsupported settings (VisionAdmission), stages overflow | Called from the first pass (UNVERIFIED caller; not in the codegraph output read) |
| `forkVisionPending` | :206-211 | Ends the first pass with the change | Returned by updateForkDatasetPass on a vision change (`errors.As` at :285) |
| `forkVisionSteps` (struct) | :215-230 | Planned steps: `chunkZero bool`, `drop bool`, `wipe []string`, `quantize string`, `perDataset string`, `record map[string]string`, `keep bool` | Built in planForkVisionSteps :381; read in runForkVisionSteps :485-505, ran() :311, applyInTx :516,524-525 |
| `forkVisionHeld` (struct) | :234-237 | Second-pass warrant: `change`, `steps` | Instantiated at :296; method `applyInTx` at :514 |
| `refuseActiveForkRuns` | :246-255 | V22-8 active-task refusal (CountActiveByDatasetID) | Called at :265 (before lock) and :276 (under lock) |
| `updateForkDatasetVision` | :263-308 | Orchestrator: V22-8 → `forkSettingsLock(...).Exclusive` (ErrLeaseUnavailable → busy refusal) → V22-8 again → first pass `updateForkDatasetPass(..., nil, verdict)` at :283 → `planForkVisionSteps` :289 → `runForkVisionSteps` :293 → second pass `updateForkDatasetPass(..., &forkVisionHeld{...})` :296 → ran() :303 | Caller: fork_routes.go:482 (UpdateForkDataset). Callees per codegraph: forkRefusal, refuseActiveForkRuns, ran, updateForkDatasetPass (fork_routes.go:511), Exclusive (internal/ingestion/forkrun/slot_lock.go:111), runForkVisionSteps, planForkVisionSteps, forkSettingsLock |
| `ran` (method on forkVisionSteps) | :311-323 | Names done steps: "dropped …", "quantization … on …", "sparse vectors cleared in …" | Caller: updateForkDatasetVision :303 only |
| `visionCollectionState` (struct) | :328-331 | `exists, hasGlobal bool; points int` | Used in readState :400 |
| `planForkVisionSteps` | :356-467 | Under the lock: store nil check; `kbDAO.GetByID` (:361, `kb.ChunkNum`); `GetVisionSettings` (:365); `VisionCollectionNames` (:369); CollectionExists per collection (:373-379, :388, :442); `readState` = `store.VisionCollectionState` at most once (:394-403) | Caller: updateForkDatasetVision :289 only |
| `planForkVisionSteps` — chunk-zero drop | :404-416 | `if steps.chunkZero && present && (want == nil || !maps.Equal(record, want))`: readState; `if !s.exists || s.points == 0 { steps.drop, present = s.exists, false }` | Exact count of whole collection (points from VisionCollectionState) |
| `planForkVisionSteps` — stages raise | :417-437 | `if change.stagesRaised && present`: `case !s.exists: present=false`; **`case s.hasGlobal:` empty at :428**; `case s.points == 0: steps.drop, present = true, false` (:429-430); `default:` refusal "Vision search stages cannot change to 3…" (:431-435) | `s.hasGlobal` branch is the empty case the brief refers to (`:428`) |
| `planForkVisionSteps` — sparse wipe | :438-449 | If wipeSparse: wipe perDataset if present, wipe legacy if CollectionExists(legacy) | — |
| `planForkVisionSteps` — quantization | :450-452 | `steps.quantize = change.quantization` when present | — |
| `planForkVisionSteps` — record decision | :453-465 | `case !present: steps.record = nil` (:455); `case change.settings == nil: steps.keep = true` (:457); `case len(record)==0:` refusal "exists without recorded vision settings" (:458-459); `case modelName(record[...]) != modelName(want[...])`: refusal "holds vectors of …" (:460-462) — **a record comparison, not a point count**; `default: steps.record = want` (:463-464) | This is the "plan step keeps the count, the refusals and the record decision (:453-464)" in D1 |
| `modelName` | :471-474 | Strips `@instance@provider` | Callers: planForkVisionSteps :460,461 |
| `runForkVisionSteps` | :483-506 | Runs steps in order: DropVisionCollection (:485-489), SetVisionQuantization (:490-494), DeleteSparseVectorsByDataset per wipe (:496-504) with `common.Info` log | Caller: updateForkDatasetVision :293 only. Callees: DropVisionCollection (fork_vision_settings.go:45 iface → vision.go:228), SetVisionQuantization (vision.go:168), DeleteSparseVectorsByDataset (storage.go:390) |
| `applyInTx` (method on forkVisionHeld) | :514-538 | `if !change.equal(h.change) || (kb.ChunkNum == 0) != h.steps.chunkZero` → refusalVisionConcurrent (**chunkZero compare at :516**); `ReadVisionState` (:520); `if !h.steps.keep { state.Record = h.steps.record }` (:524-526); **`state.Generation++` (:527)**; `WriteVisionState` (:528); propagateForkVisionSettings (:531); markDatasetEnrichmentDue (:534) | Caller: updateForkDatasetPass (fork_routes.go:561). Runs inside UpdateConfig's transaction (per the doc comment at :508-513) |
| `markDatasetEnrichmentDue` | :545-554 | Marks enrichment due when enrichment keys change | Callee of applyInTx |
| `propagateForkVisionSettings` | :567-605 | Ports prod's propagate to documents with fork rows | Callee of applyInTx; forksettings.PropagateVisionSettings |

**Settings generation increment:** the only increment is `state.Generation++` at fork_vision_settings.go:527 inside `applyInTx`, persisted by `ForkProfileDAO.WriteVisionState` (internal/dao/fork_profile.go:168-178, which writes `settings_generation: state.Generation`). See §6.

**Two-pass structure:** pass one is `updateForkDatasetPass(..., nil, verdict)` (:283), which returns `*forkVisionPending` for a vision change and rolls back; the store steps run between the passes (:289-293, under `held`); pass two is `updateForkDatasetPass(..., &forkVisionHeld{…})` (:296). `updateForkDatasetPass` is defined at fork_routes.go:511; its `applyInTx` caller is fork_routes.go:561 (codegraph).

**Refusal text sites in this file:** refusalVisionBusy :87, refusalVisionRunning :88, refusalVisionConcurrent :89, refusalVisionUnsupported :90, refusalVisionUnset :91; inline stage refusal :432-435; record refusals :459, :461-462.

---

## 2. VisionCollectionState and filtered counts

Definition: internal/engine/qdrant/vision.go:190-224 (`func (c *Client) VisionCollectionState`). It does: CollectionExists (:197), GET collection info for named vectors (:203-212), and **POST `/points/count` with `{"exact": true}` and NO filter** (:217). Its doc comment (:190-193) says the count is "the exact point count of the whole collection (every dataset's points)".

Callers of `VisionCollectionState` (codegraph callers + grep):
- internal/service/dataset/fork_vision_settings.go:396 — inside `readState` closure of planForkVisionSteps (only non-test production caller).
- Interface declaration: fork_vision_settings.go:46 (forkVisionStore).
- Test callers: internal/engine/qdrant/vision_state_test.go:79,95 (TestVisionCollectionStateWire, wire fake); internal/service/dataset/fork_vision_settings_integration_test.go:277 (TestIntegrationForkVisionStageStepOnQdrant, real client); internal/service/dataset/fork_vision_settings_test.go:88 (`visionFakes.VisionCollectionState`).

**Filtered (by kb_id) exact count on qdrant.Client: none exists.** Evidence:
- `grep /points/count` over internal/ (non-test): vision.go:217 (whole collection, above); internal/engine/qdrant/chunkstore.go:123 (`ChunkStore.count`, optional filter, a method on `*ChunkStore`, not on `*qdrant.Client`); internal/forkquery/labdata/qdrant.go:110 (`Qdrant.Count(ctx, collection, filter)`, a different type in the labdata package, with a filter argument); internal/ingestion/forkindex/gateway.go:671 (allow-list pattern for the pass-through `POST /collections/<c>/points/count`).
- `ChunkStore.count` callers: chunkstore.go:139 (ensureStore), chunkstore_search.go:351 (list), chunkstore_search.go:450 (searchLexical), chunkstore_update.go:34 (DeleteChunks). These use the chunk collection, not the vision collection.
- The mechanism exists: `c.request(ctx, "POST", collection, "/points/count", body, &out)` with `body["filter"]` as in chunkstore.go:115-127. A filtered count on `*qdrant.Client` would be a new method (UNVERIFIED whether a `kb_id` payload index is required for filtering; not checked).
- Prod's equivalent is `count_points_exact(collection, kb_id=None)` at vision_sidecar/vendor/rag/utils/qdrant_conn.py:1294-1306: a `kb_id` MatchValue filter, and a 404 means 0.

---

## 3. internal/forksettings/dataset.go PlanVisionStoreSteps and the golden

`PlanVisionStoreSteps` — internal/forksettings/dataset.go:366-383. Returns `VisionStorePlan{Quantization, WipeSparse}` (type at :355-364). Returns empty when `enable_vision_rag` is not truthy on the stored config (:368-370). Quantization set when the parsed quantization differs (:371-373). `WipeSparse` set when sparse mode or model differs (:374-376). **No drop field exists in this type.**

Callers (codegraph):
- internal/service/dataset/fork_routes.go:792 — `planForkDatasetConfig` (`steps := forksettings.PlanVisionStoreSteps(stored, next)`, :792-793). This is the caller the lab's dataset route uses to build `forkVisionChange.wipeSparse/quantization` via `decideForkVision` (fork_vision_settings.go:197-199 reads `steps.WipeSparse`, `steps.Quantization`).
- internal/forksettings/golden_test.go:608 — `runVisionStore`.

Golden harness and fixture:
- vision_sidecar/harness/gen_fork_settings_golden.py: the `_apply_vision_store_changes` cut (:342-353) and its note (:1425-1436). The note states the store has no `drop_vision_idx_if_empty` and no `vision_collection_state`, so "neither the F-SET-17 empty-dataset reset nor the RC-247 stage step runs here". The cut statement (`settings.docStoreConn.drop_vision_idx_if_empty / set_vision_quantization / delete_sparse_vectors_by_kb`) is in the golden header too.
- vision_sidecar/testdata/fork_settings_golden.json, `helpers._apply_vision_store_changes.cases` (17 cases, indices 0-16). Keys that name drop/wipe/stage/quantization: `cases[*].input.docstore.quantization` (case 7), `.quantization_applied` (case 8), `cases[*].input.{old_cfg,new_cfg}.vision_quantization` (cases 2,5,6,9,10), `vision_search_stages` (cases 13,14,15,16). **No case has a drop call.** Cases with recorded calls (`output.calls`):
  - delete_sparse_vectors_by_kb (wipe): cases 2, 3, 4, 6, 13
  - set_vision_quantization: cases 5, 6, 8
  - no calls: cases 0, 1, 7, 9, 10, 11, 12, 14, 15, 16
  - Case names that mention the stage step: 15 "RC-247: stages 2 -> 3 makes no step on this store", 16 "RC-247: stages 3 -> 2 makes no step".
- The golden's `header.extracted._apply_vision_store_changes` source is `api/apps/services/dataset_api_service.py` lines [424, 513], sha256 c01b454481ca37ec238bde70dbe375f3e36cf912e96dc06fdf54b5c60af2438a (the same digest is pinned in Go at internal/forksettings/golden_test.go:46).
- **Finding:** `grep -rn apply_vision_store vision_sidecar/vendor --include=*.py` returns nothing. The current vendored file (`vision_sidecar/vendor/api/apps/services/dataset_api_service.py`, sha256 841808c0…, equal to the manifest entry at vision_sidecar/manifest.json:1014-1017) has no `_apply_vision_store_changes`. The golden's source digest therefore no longer matches the current vendored file. This matches class-(c) row `test_fork_settings_golden.CommittedGoldenTests.test_source_digests_equal_the_manifest` (classes.tsv row 110, "ok -> FAIL"). The Go side (golden_test.go:515) still runs `runVisionStore` on the committed golden.
- Go test: internal/forksettings/golden_test.go:608-632 `runVisionStore` emits `set_vision_quantization` calls when `plan.Quantization != ""` and `delete_sparse_vectors_by_kb` calls for `perDataset` and `legacy` when `plan.WipeSparse` (:627-631). It has no drop branch.
- Golden test note strings that name the lab's step owners: golden_test.go:46 (`runForkVisionSteps (F-SET-16 order)`, `planForkVisionSteps (VisionStagesRaised, qdrant VisionCollectionState)`) and the gen harness note at :1429-1436 ("internal/service/dataset planForkVisionSteps, L31"). These comments name `runForkVisionSteps`, which D1 deletes.

---

## 4. Class (c) rows in u0 classes.tsv

Source: `git show u0/revendor:docs/develop/audits/u0_revendor_20261206/u0x/classes.tsv` (1085 lines incl. header; columns: source, id, before, after, class). The reason is in the class column after the letter (format `c <tag>` or `c <tag> (<note>)`). The file has no separate module column; the module is the first dotted part of the id.

31 rows have class `c`. Columns: line in file | source | id | before -> after | class text.

- L38 | suite | test_canonical_plan.ForkPlanTests.test_effective_config_mirrors_the_datasets_defaulted_keys | ok -> FAIL | `c RC-357/U8` (not a U7/U8 row)
- L88 | suite | test_canonical_validate.ExtractionTests.test_route_functions_are_pinned | ok -> ERROR | `c U7/U8 (route_drift)`
- L89 | test_canonical_validate.ProtocolTests.test_protocol_error_after_ready_ends_the_worker_and_eof_is_clean | ok -> FAIL | `c U7/U8 (route_drift)`
- L90-L108 (19 rows) | test_canonical_validate.ValidateWorkerTests.* (test_body_decoding, test_create_full_dump_with_aliases_and_defaults, test_document_body_and_model, test_document_body_decoding, test_document_form_limits_are_the_forks, test_document_messages, test_document_normaliser_equals_the_golden, test_exceptions_the_route_does_not_catch, test_ext_envelope_travels_as_validated, test_golden_validated_flags, test_lone_surrogate_is_a_boundary, test_non_finite_number_is_a_boundary, test_ready_frame, test_request_frame_failure_is_a_boundary, test_strict_types_see_the_raw_bytes, test_the_request_model_types_the_ext_envelope, test_update_partial_dump, test_update_path_id, test_vision_selection_is_checked_on_create_only) | ok -> ERROR | `c U7/U8 (route_drift)`
- L110 | test_fork_settings_golden.CommittedGoldenTests.test_source_digests_equal_the_manifest | ok -> FAIL | `c U7/U8 (_vision_schema_settings)`
- L111 | test_fork_settings_golden.ForkValidatorTests.test_validated_tags_match_the_fork_request_models | ok -> None | `c U7/U8 (_vision_schema_settings)`
- L112-L118 (7 rows) | test_fork_settings_golden.GeneratorTests.* (test_a_changed_helper_changes_the_golden, test_a_statement_between_the_config_and_reparse_blocks_stops_generation, test_a_swallowed_harness_name_error_stops_generation, test_a_swallowed_stub_attribute_error_stops_generation, test_a_swallowed_stub_signature_mismatch_stops_generation, test_a_vendored_file_off_the_manifest_refuses_generation, test_golden_is_what_the_vendored_helpers_return) | ok -> None | `c U7/U8 (_vision_schema_settings)`

Counted: 1 + 1 + 1 + 19 + 1 + 1 + 7 = 31. (L38 is the only row not bound to U7/U8.) The `(route_drift)` and `(_vision_schema_settings)` notes are the class-text reasons the file gives; their meaning is not expanded in the table.

Class value distribution for reference: a 84, b 15, c 31, env 41, f 33, new 879, r 1.

---

## 5. Prod side (vision_sidecar/vendor, read-only)

Settings-change decision (`dataset_api_service.py`):
- `_vision_schema_inputs(cfg)` — :371-383. The V7 inputs: enable, model (`vision_retrieval_id`), quantization, sparse `(mode, model_id)`, stages.
- `_effective_vision_stages(cfg, vision_search_stages)` — :391-395 (2 when vision is off).
- `_vision_off_change_is_inert(old, new)` — :413-420: both off, and model and sparse unchanged → no decision.
- `_vision_change_decision(old_cfg, new_cfg, *, current_points, legacy_points, has_global)` — :423-452. Returns ("none"|"bump"|"in_place"|"refuse", message).
  - Model refusal, when `points = current_points + legacy_points > 0` (:436-438): "Cannot change vision retrieval model from '{old}' to '{new}' while the dataset holds {points} vision point(s). Delete all documents first or create a new dataset."
  - Sparse refusal (S2), when old mode is not `off` and points > 0 (:439-442): "Vision sparse settings cannot change from {old} to {new} while the dataset holds {points} vision point(s): the stored sparse vectors use the old vocabulary. Delete all documents first or create a new dataset."
  - Bump: `if not current_points: return "bump"` (:443-444). Only the current generation's count decides the bump; legacy points do not block it.
  - Stage refusal, when `old_stages < 3 <= new_stages and not has_global` (:445-449): "Vision search stages cannot change to 3: the dataset's vision collection was built without the global vector and holds {current_points} point(s) … Empty the collection first …". Note: prod refuses only on a missing vector (`not has_global`), with current_points > 0. (Consistent with the plan's statement that prod does not refuse when the schema has the vector but points lack it, RC-333.)
  - In place otherwise (:450-451).
- `_vision_save_decision(store, owner_tenant_id, dataset_id, generation, old_cfg, new_cfg)` — :455-502. Early returns (:465-469): inert or no V7 change → (None, False), and a token-pool log. `if not hasattr(store, "count_points_exact")`: (None, False) (:470-471). Counts (:474-478): `current = vision_index_name(owner_tenant_id, dataset_id, generation=generation)`; `count_points_exact(current)` (whole collection, no filter); `count_points_exact(vision_index_name(owner_tenant_id), dataset_id)` (legacy, with `kb_id` filter); both under one wall-clock deadline `_VISION_STORE_DEADLINE_S = 10.0` (dataset_api_service.py:389), via `_VISION_STORE_EXECUTOR`. `has_global` read only when `current_points and old_stages < 3 <= new_stages` (:479-481). Timeout refusal (:486-488), exception refusal (:489-490). Bump branch (:491-495): `_dataset_parse_active(dataset_id)` → `_VISION_PARSE_ACTIVE` refusal (defined at dataset_api_service.py:397), else bump `(None, True)`.
- So the count used: **current generation (whole collection) + the dataset's legacy points (`kb_id` filter)**, summed only in the model and sparse refusals. The bump and the stage refusal use the current generation only.
- Writes: `_vision_save_decision` writes nothing (RC-357 comment at :457-460). The bump is applied by `KnowledgebaseService.update_dataset_locked(kb_id, data, prepare)` (knowledgebase_service.py:459-476), which calls `write_locked_dataset(kb_id, data, bump_from=bump_from)` (:443-456: `vision_generation = vision_generation + 1`, conditional on `vision_generation == bump_from`, a compare-and-set). The caller is `dataset_api_service.py:1084` via `_save_then_submit_converge` (:808-826, which submits the converge after every committed save with rows ≥ 1 and no refusal).
- Prod `prepare` (`dataset_api_service.py:1055-1072`) reads `row.vision_generation` from the locked row and calls `_vision_save_decision` with `int(row.vision_generation)`.

Counting helper:
- `count_points_exact(self, collection_name, kb_id=None)` — vision_sidecar/vendor/rag/utils/qdrant_conn.py:1294-1306. `kb_id` → `models.Filter(must=[FieldCondition(key="kb_id", MatchValue)])`; 404 → 0; other errors propagate.
- `collection_has_vision_global(collection_name)` — qdrant_conn.py:1325.

Generation readers (for context, not asked in detail): `KnowledgebaseService.get_vision_generation(kb_id)` (knowledgebase_service.py:419-424); `get_vision_generations(kb_ids)` (:495-500); `vision_index_name(tenant_id, kb_id=None, *, generation=None)` (vision_sidecar/vendor/rag/utils/vision_rag.py:129).

Vision quantization default:
- `vision_quantization(parser_config)` — vision_sidecar/vendor/rag/utils/vision_rag.py:332-341: default `"none"`; values outside none/int8/binary → `"none"`; lower-cased and stripped.

Removed in prod (noted in the comments): F-SET-17 reset, stage reset, sparse wipe (dataset_api_service.py:459-460 comment: "The F-SET-17 reset, the stage reset and the sparse wipe are gone: a bump replaces them.").

Go mirror of the refusal texts (for comparison; the lab's current texts):
- Model: internal/forksettings/dataset.go:338 ("Cannot change vision retrieval model from '%s' to '%s' when the dataset already contains %d chunk(s)…") — chunk-count based, from `PlanVisionGuard` (dataset.go:312), called from planForkDatasetConfig (fork_routes.go:770). Also fork_vision_settings.go:460-462 (record-based "holds vectors of …"); no point count.
- Sparse: none in Go (the lab wipes instead; that is the D1 behaviour change).
- Stage: internal/service/dataset/fork_vision_settings.go:431-435, the text matches prod's (:446-449) except that Go's branch is reached with `s.points > 0` and `!s.hasGlobal` (the empty `case s.hasGlobal:` at :428 is the difference from prod's rule, which refuses only on a missing vector: the lab refuses in the same case).

---

## 6. settings_generation writers, and the fork_dataset_profile vision record

**settings_generation** (grep over internal/ and cmd/, all `*.go` non-test, of `settings_generation|SettingsGeneration`):
- Writer (only one): `ForkProfileDAO.WriteVisionState` — internal/dao/fork_profile.go:168-178, `Updates(map{"vision_settings": record, "settings_generation": state.Generation})`.
- Only caller of WriteVisionState in production code: `forkVisionHeld.applyInTx` — internal/service/dataset/fork_vision_settings.go:528.
- The increment: `state.Generation++` — fork_vision_settings.go:527 (applyInTx).
- Read: `ForkProfileDAO.SettingsGeneration` — fork_profile.go:85-95 (Pluck); `ReadVisionState` :152-162 (calls it); `ForkProfileDAO.Generations` :128-140 and `GetWithVisionGeneration` :110-120 (both JOIN knowledgebase for vision_generation, one statement). Forkrun reader: store.go:101-102 → runner.go:150 (interface `SettingsGeneration`), runner.go:1007-1008 (CurrentGeneration closure), sidecar.go:454-470 (`checkSettingsGeneration`), enrich.go:217, visualgraph.go:127.
- Column: entity field `SettingsGeneration int64 \`gorm:"column:settings_generation;not null;default:0"\`` — internal/entity/fork_profile.go:28-33. Migration: internal/dao/migration.go:1458-1474 (`ALTER TABLE fork_dataset_profile ADD COLUMN settings_generation bigint NOT NULL DEFAULT 0`), database.go:523.
- Profile creation: fork_routes.go:356 `dao.NewForkProfileDAO().Create(ctx, tx, &entity.ForkDatasetProfile{…})` — the literal was not read in full; it does not visibly set settings_generation (default 0). UNVERIFIED whether it sets vision_settings.
- Labdata importer: internal/forkquery/labdata/importer.go:654 (profile literal) and :660 (`SetVisionSettings`). Not read in full. UNVERIFIED whether it writes settings_generation (grep shows no explicit write).
- Other ForkDatasetProfile writes in dao (fork_profile.go:215, 267, 315, 436, 483, 511; migration.go:1509, 1545; visual_graph_ledger.go:169): not examined for column sets. UNVERIFIED that none writes settings_generation (grep for `settings_generation` in Go found no other match).

**fork_dataset_profile vision record** (`vision_settings` column, entity field `VisionSettings JSONMap` at internal/entity/fork_profile.go:20-27):
- Writers:
  - `ForkProfileDAO.SetVisionSettings` — fork_profile.go:68-80 (Update of `vision_settings`). Callers: store.go:105-106 (`SQLStore.RecordVisionSettings`, implements the runner interface at runner.go:147); importer.go:660 (labdata import).
  - `ForkProfileDAO.WriteVisionState` — fork_profile.go:168-178 (writes the record or NULL, plus settings_generation). Caller: applyInTx (fork_vision_settings.go:528).
  - `RecordVisionSettings` callers (codegraph): runner.go:1062 (`visionAttempt`, the `Record` closure at :1061-1063) and enrich.go:214 (`PrepareEnrich`); test fakes: runner_test.go:248, record_manual_test.go:137.
  - `visionSettingsGate` (sidecar.go:540-566): calls `vision.Record` when the collection does not exist (sidecar.go:555).
- Readers:
  - `ForkProfileDAO.GetVisionSettings` — fork_profile.go:44-64. Callers: store.go:98 (`SQLStore.VisionSettings`), planForkVisionSteps (fork_vision_settings.go:365), ReadVisionState (fork_profile.go:153).
  - `SQLStore.VisionSettings` → runner.go:1058-1060 (`Recorded` closure) and enrich.go:212.
  - The ingestion reader the brief names: `earlySettingsCheck` — internal/ingestion/forkrun/sidecar.go:592-608 (`vision.Recorded(ctx)` at :600, then `compareVisionSettings` at :604). Also sidecar.go:447 (another `vision.Recorded` call; the enclosing function was not read: UNVERIFIED name) and sidecar.go:557 inside `visionSettingsGate` (:540-566).
  - `compareVisionSettings` — sidecar.go:572-585 (sorted keys, first mismatch).
  - forkindex: internal/ingestion/forkindex/visiongateway.go:231-245 (`checkVisionSettings` calls `g.VisionSettings` callback, gateway.go:185-188); the callback is set at sidecar.go:536 (`gateway.VisionSettings = p.visionSettingsGate(vision)`).

Recorded-settings keys: visioncanonical `VisionSettings.Map()` (internal/visioncanonical/plan.go:48-60), and forkindex `visionSettingKeys` (visiongateway.go:70-78).

---

## 7. Existing Go tests of the vision-settings route

Test files and functions (names and one-line assertions; "drop/wipe" = behaviour U7 deletes or changes):

internal/service/dataset/fork_vision_settings_test.go (fakes: `visionFakes` :34-106, `fakeSettingsLock` :107, `visionFixture` :125, `installVisionFakes` :142):
- TestVisionFixtureRecordIsTheRunsSnapshot (:218) — fixture record equals the run snapshot. Keep.
- TestUpdateForkDatasetVisionStoreSteps (:232-335) — table, journal order of store steps: **drop/wipe/quantize** cases. Drop cases (DELETE in U7): "model change with no chunks drops the collection" (:279-281; journal `drop … gen=0`), "vision off with no chunks drops the collection" (:291-293). Wipe cases (behaviour change in U7, S2 refusal replaces wipe): "sparse off, per-dataset collection only" (:253), "sparse off, both collections" (:258), "sparse off, no collection" (:263, no wipe), "quantization and sparse off: quantization first, the wipes last (F-SET-16)" (:270-275). Quantization journal entries (:266-268, :270-275) move after the commit under D6. Keep-type cases: "retrieval-only key keeps the collection" (:287), "adaptive scope is admitted and keeps the collection" (:283), "vision off over an unrecorded collection keeps it" (:250), "F13 rewrite alone passes over a stored null quantization" (:245). Assertions: exact journal (`reflect.DeepEqual`), tenant lock list, state generation == 1 and record equality, stored keys.
- TestUpdateForkDatasetVisionRefusesBeforeAnySideEffect (:337-505) — table of refusals (name taken, active ingestion task, sparse mode the run refuses, null quantization/enable/adaptive scope, "points with a zero chunk count" :374, busy lock, unrecorded collection, collection of another model, no vision store): asserts no write, no state change. The "points with a zero chunk count" row (:374) is a refusal that U7's count rules may affect (UNVERIFIED).
- TestUpdateForkDatasetVisionRefusesWithoutAVisionStore (:506) — no vision store refuses (lab refusal fork_vision_store).
- TestUpdateForkDatasetVisionReplansUnderTheLock (:524) — a change re-planned under the lock; asserts the second-pass refusal (refusalVisionConcurrent) path.
- TestUpdateForkDatasetWithoutVisionChangeTakesNoLock (:549) — no vision change takes no lock. Keep.
- TestUpdateForkDatasetVisionPropagatesToUnparsedDocuments (:571) — propagation to unparsed documents. Keep.
- TestUpdateForkDatasetVisionPropagationFailureRefuses (:626) — failing propagation refuses. Keep.
- TestForkSettingsLockIsTheTenantSlotLock (:649) — `forkSettingsLock` is the tenant slot lock. Keep.

internal/service/dataset/fork_vision_stage_test.go (`stageRefusal` :21; table of outcomes with a `lockState(…)` journal):
- TestUpdateForkDatasetVisionStageStep (:36) — table of stage cases. **Drop-related cases:** "S-empty: no global vector, no point" (:75-77, journal `state`, `drop`, stages 3, i.e. the empty-dataset drop), "S-predrop: the empty-dataset drop, one state read" (:107-109), "S-err: the state read fails" (:62), "S-abs" (:69), "S-has: the global vector" (:72; the empty `case s.hasGlobal:`), "S-pts: no global vector, points" (:78-80; refusal stageRefusal), "S-noread: …" (:81-93; no read), "S-on3" (:96-98), "S-active" (:99), "S-orphan" (:110; a point of no document keeps the collection). The "drop" outcomes (S-empty, S-predrop) are what D1 deletes; the S-pts refusal and the S-has pass are the parts D1 keeps or changes (RC-333).
- TestUpdateForkDatasetVisionStageStepReadsTheOwnersCollection (:156), TestUpdateForkDatasetVisionStagesReplanUnderTheLock (:179), TestUpdateForkDatasetVisionStagesOverflowRefuses (:207), TestUpdateForkDatasetVisionStagesLoweringIsReplanned (:225), TestUpdateForkDatasetVisionStagesRaiseIsReplanned (:248), TestUpdateForkDatasetSixKeysTakeTheVisionPath (:272). (Lines 156-272 not read in full; the names are the assertions the brief asks for: UNVERIFIED beyond the names.)

internal/service/dataset/fork_vision_settings_integration_test.go (real Qdrant; `newQdrantVisionRoute` at :82):
- TestIntegrationForkVisionStoreStepsOnQdrant (:169) — store steps on a real Qdrant collection (drop/wipe/quantize). Drop/wipe-relevant; not read in full.
- TestIntegrationForkVisionStageStepOnQdrant (:270-…) — stage step on Qdrant: states via `VisionCollectionState` (:277); absent → change goes on, nothing created (:286-289), record kept without collection refused (:291-292), then the empty drop and the points refusal. Drop-related.
- Also `record` method (:153) calls ReadVisionState.

internal/service/dataset/forkmode_off_test.go:201-205 — TestForkVisionStoreProbeFollowsForkMode (forkVisionStoreOf follows fork mode).
internal/service/dataset/fork_routes_test.go:204 TestCreateForkDatasetResolvesTheVisionReference; :628 TestUpdateForkDatasetReverifiesTheVisionReference (not vision-steps; listed for completeness).
internal/service/dataset/fork_settings_golden_test.go:32-76 (golden shape tests; TestForkSettingsUpdateGoldensReachTheValidator :55 covers the update golden's validation path).
internal/forksettings/golden_test.go:214 TestGoldenCases — runs every golden helper including `_apply_vision_store_changes` (runVisionStore :608) against the committed golden. Its wipe/quantize call expectations are the golden cases in §3.
internal/forksettings/vision_test.go — `VisionAdmission`/defaults tests (:26-27 "production defaults" → quantization "none"); not drop-related.

internal/engine/qdrant/vision_state_test.go:14 TestVisionCollectionStateWire — `VisionCollectionState` wire: calls list, exists/info/count answers, failing reads answer errors, non-vision name refused (:95-100). Asserts the whole-collection count (no filter).
internal/engine/qdrant/storage_test.go: TestExistingVisionSchemaAndQuantization (:35) — SetVisionQuantization calls (:84-90) and "none"/"binary" (:53-61); TestSparseCleanupAndForeignScrollRefusal (~:303-307) — DeleteSparseVectorsByDataset; TestDatasetCollectionDropAndDocumentCleanup (:373-380) — DropVisionCollection refuses the legacy name (:373) and drops a per-dataset one (:380).
internal/engine/qdrant/conformance_integration_test.go: TestVisionStoreQdrant119 (:75-231) — DropVisionCollection (:86), SetVisionQuantization (:115), DeleteSparseVectorsByDataset (:231) against real Qdrant.

internal/dao/fork_settings_generation_test.go: TestForkSettingsGenerationSchemaGate (:16) — migration gate for the column; TestForkProfileVisionState (:51) — WriteVisionState then ReadVisionState round trip (generation 2, record). Keep.
internal/dao/fork_profile_vision_generation_test.go: TestForkProfileGetWithVisionGeneration (:123), TestForkProfileGenerations (:128) — the one-statement JOIN reads (already present).
internal/dao/fork_profile_test.go: TestForkProfileDeleteScopes (:12), TestForkProfileVisionSettingsRecord (:63; GetVisionSettings/SetVisionSettings round trip), TestForkProfileMigrationAddsTheVisionSettingsColumn (:117).
internal/ingestion/forkrun: vision_generation_test.go, vision_generation_wire_test.go, settings_fence_test.go (settings fence tests; names not read).

---

## Gaps and what is UNVERIFIED

- PLAN.md §3/§4 U7 rows were not read (grep tool unavailable; the D1/D2/D6/D7 text was read in full for the cited ranges).
- `impact.md` and `trace_lock_and_prod_bump.md` in the plan directory were not opened (the brief listed them as references; prod's A1 rules were read from the vendored code directly).
- Serena `find_referencing_symbols` was not run; callback and method-value sites were checked only with codegraph and grep. The only function-value seams are `forkSettingsLock` and `forkVisionStoreOf` (package-level vars), found by codegraph's `[references]` edges.
- `decideForkVision` (fork_vision_settings.go:178) and the caller of `updateForkDatasetPass` (fork_routes.go:511/:561) were not expanded with codegraph callers.
- Live-run evidence: none (read-only).
