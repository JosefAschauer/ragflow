# RC-247 lab port: unit plan (2026-11-26)

Register RC-247 (prod fixed in code: fork `7639b5cf2` + follow-up `121177aa2`, invariant 262, prod gate EXIT=0, not
deployed in prod). Prod design: `ragflow_p1/docs/develop/audits/prodbug_round4_20261025/rc247_design_20261125.md`
(units U1-U4, binding notes N1-N8, operator ruling D-1..D-4 all (a)). Worktree `/home/jo/rf/ragflow_go-rc247`, branch
`lab/rc247-port` from `3b3027b66`. Status: FINAL r2 (sol r2 SHIP WITH FIXES: R2-1 decided as a kept divergence,
R2-2..R2-4 applied; review cap reached; file `scratchpad/rc247_plan_sol_r2.md`). r1: sol r1 REVISE, raw Codex DO NOT SHIP; F1, F2, F4-F7 applied, F3 taken,
F8-F10 recorded; file `scratchpad/rc247_plan_sol_r1.md` of this session).

## Hard facts (verified 2026-11-26 in this session)

- **Lab data.** Every vision fork dataset (8) stores the six keys at the defaults (stages 2/toolkit true/"auto"/32/
  true/0.95) except `a23e8bff…` and `199eae84…` at stages 3, both `chunk_num` 0 (their collections carry
  `vision_global`, handover 11-25 b). Non-vision datasets (18) store none of the six and have `vision_quantization`
  and `vision_adaptive_scope` null. Every document has a `fork_document_config` row; every snapshot equals its
  dataset's six values or lacks them. **Lab reach today: none** (as prod).
- **Ingest overlay already flows from the dataset.** `forkrun.PlanConfigs` (`internal/ingestion/forkrun/runner.go:876`)
  sends `kb_parser_config` = the profile's `parser_config` on every task; a document without a fork row already falls
  back to the profile. The sidecar overlays with the vendored set: `canonical_plan.effective_vision_config(...,
  vision_rag.VISION_PARSER_CONFIG_KEYS)` (`canonical_plan.py:349`) and the vendored
  `task_executor._effective_vision_parser_config` (`canonical_index.py:438`, `canonical_enrich.py:337`). No Go code
  reads any of the six keys at ingest or query (grep `internal/`). **So prod's lab item 2 needs no `PlanConfigs`
  change**: vendoring U1 makes the dataset value win. Pinned instead (P-K3).
- **Go key sets.** `forksettings/parser_config.go:183` `visionParserConfigKeys` (19) and `:213`
  `methodIndependentForkKeys` (25, holds the six). Readers: `VisionKeysChanged` (`dataset.go:193`, routes an update
  through the vision write-time rules), `DatasetChunkMethodBlock` (`dataset.go:423`, carries both sets alike),
  `visionSettingsWanted` (`dataset.go:453`, propagation to unparsed documents), `DatasetConfigForDocument`
  (`apply_dataset.go:53,59`, keeps a document's own vision keys). Both sets are pinned to the vendored Python by
  `internal/forksettings/golden_test.go:43-44` (digests) from `vision_sidecar/testdata/fork_settings_golden.json`
  (`harness/gen_fork_settings_golden.py`, Python side `test_fork_settings_golden.py:158-166`).
- **Planner.** `planForkVisionSteps` (`internal/service/dataset/fork_vision_settings.go:335`) runs under the exclusive
  tenant index lock, after `refuseActiveForkRuns` (V22-8) ran before and under the lock. Its collection names come
  from `forkVisionPending.tenantID = kb.TenantID` (`fork_routes.go:559`): **D-4 already holds in Go.** Its empty-
  dataset drop keys on `record != want` (four recorded settings, no stages term) and checks emptiness with a
  dataset-scoped `ScrollPoints`; `DropVisionCollection` (`engine/qdrant/vision.go:184`) deletes unconditionally.
- **Writers of a vision collection hold the tenant index lock:** index calls (`forkrun/sidecar.go:398-420`, shared or
  exclusive), the enrichment group writer (`forkrun/enrich.go:319`, exclusive), the visual graph lease
  (`forkrun/visualgraph.go:189`). `CreateVisionCollection` and `UpdateNamedVectors` have no production caller; the
  collection is created by the sidecar's create request through the index gateway (`forkindex/visiongateway.go:160-190`,
  `vision_global` optional). So under the settings lock no writer can create or fill the collection between the
  planner's read and the save: prod's R2 window (RC-267) and N1's count-then-drop race do not reach the lab's stage step.
- **Gateway.** `checkMaxSim` (`internal/forkquery/shapes.go:710`) admits exactly one stage-1 prefetch: S19 (plain
  `vision_dense`) or S23 (cascade with a nested `vision_global` prefetch). `parseFilter` (`:272`) admits only
  match-any/match-value/is_empty `must` clauses. `GET /collections/<name>` on a vision collection is already admitted
  (`gateway.go:154`, counted `vision_info`), so U3's presence read passes.
- **Senders of a vision `points/query` through the gateway:** only the vendored `qdrant_conn.search` →
  `_query_points_multivector`, called by the vendored `search.py` from the sidecar's query/answer workers. Go's
  `QueryVisionCascade` has no production caller. After U3 the vendored code never sends S23's single-cascade body
  again: with `vision_global` it sends the split shape, without it S19.
- **Fake gateway.** `harness/q1_fake_gateway.py:235-237` answers every vision collection-info read with
  `testdata/q1_retrieval_fixtures/vision_collection_info.json`, whose vectors lack `vision_global`. No worker test
  drives a 3-stage query; `recorded_requests.json` case V3 was derived by rule, not recorded
  (its provenance), and `gen_retrieval_goldens.py:824` sets stages 3 by override.
- **Web.** The edit form merges `buildForkSettingsFormDefaults` under the stored config
  (`web/src/pages/dataset/setting/fork-profile/hooks.ts:20-40`) and sends every vision key, including
  `vision_quantization: 'none'` and the six (`request-body.ts:62-160`). A web save of a non-vision dataset is
  therefore already a vision change today; moving the six adds no refusal class to it.
- **Vendor provenance** (fork log since the vendored blobs): `qdrant_conn.py`, `artifact_enrichment.py`,
  `backfill_vision_structural.py`, `test_settings_prodbug_fixes.py`, `test_backfill_vision_structural_inv208.py`,
  `test_qdrant_conn.py`: only `7639b5cf2` since base `22bb64331`. `c4ac83413`'s own test
  (`test/unit_test/api/db/services/test_section_panel_setting_inv231.py`) reads `chat_api.py` by AST (`:34`), which
  the lab holds at base (RC-216, rebase prompt L74: "still at the base, moving with their code: the tests of …
  `c4ac83413`"). `backfill_vision_frames.py`: `7639b5cf2`,
  `121177aa2`. `test_dataset_api_service.py` (at `540a3fffb`): only `7639b5cf2`. `vision_rag.py`: `7639b5cf2` and
  `c4ac83413` (S-E: adds `vision_section_panel_max_pages` + its default, no reader). `dataset_api_service.py`: lab
  change (RC-119, RC-239) on base; the fork blob also carries `c05eedf06` (not vendored, handover 11-22 e).
  New pin files: `test_rc247_stage_guard.py`, `test_rc247_ingest_keys.py`, `test_rc247_query_vectors.py`.
- **Not vendored:** `scripts/migrate_vision_legacy_collection.py` (RC-268 has no lab reach).

## Impact checked

`codegraph impact`: `PlanConfigs` 19 symbols (all run/enrich/visual-graph planning; unchanged here). `checkMaxSim` →
`checkQuery` → `serveQdrant`, plus `gateway_test.shapeOf`. `parseFilter` → `checkFilter` and every check* (7); the plan
adds a separate parser for the split wrapper and leaves `parseFilter` unchanged. `planForkVisionSteps` →
`updateForkDatasetVision` → `UpdateForkDataset` (one route). Generation readers (`dao/fork_profile.go:85,107`):
`forkrun/store.go:97` settings fence, `forkrun/enrichment.go:821`; the bump already happens for every vision change.
Profile `parser_config` writers: `UpdateConfig` (`dao/fork_profile.go:245`; callers `updateForkDatasetPass`, migration
`backfillForkDataset`), create (`fork_routes.go:356`), lab-data import (`forkquery/labdata/importer.go:653`). Only the
update route can change stages on a populated dataset; create and import make a dataset with no collection.

## Units

### U-V — vendor up to `121177aa2`
- Input: the fork at `121177aa2`. Output: the vendored files below, `manifest.json`, `test_vendor.py` records.
- `vendor_tool.py update --commit 121177aa2 --path …` for the plain blobs: `rag/utils/qdrant_conn.py`,
  `rag/svr/task_executor_refactor/artifact_enrichment.py`, `scripts/backfill_vision_structural.py`,
  `scripts/backfill_vision_frames.py`, the four test files above (`test_settings_prodbug_fixes.py`,
  `test_backfill_vision_structural_inv208.py`, `test_qdrant_conn.py`, and `test_dataset_api_service.py`, whose stub
  gains `vision_search_stages`, needed by the ported service; sol F5), and the three new pin files.
- `rag/utils/vision_rag.py`: **a lab change** with only `7639b5cf2`'s two hunks on the base bytes (r0 proposed the
  fork blob; sol F8). The blob would bring `c4ac83413`'s resolver without its test, which cannot pass while
  `chat_api.py` is held at base (L74); the lab keeps `c4ac83413` whole at base, code and test together. The record
  names RC-247 and the hold; it retires when the lab takes `c4ac83413`.
- `api/apps/services/dataset_api_service.py`: apply only `7639b5cf2`'s hunks onto the lab bytes; re-record the lab
  change (RC-119, RC-239, RC-247) with its new digest. Nothing in the lab runtime calls this module's update path
  (Go owns dataset updates); it is kept consistent for the vendored pins.
- `test_vendor.py`: `RC247_COMMIT`/`RC247B_COMMIT`, `PER_FILE_COMMITS`, `LAB_CHANGES` digest. Edited with Edit.
- Failure state: `vendor_tool.py verify` or provenance fails → nothing is committed; the unit is redone alone.

### U-K — Go key sets follow U1
- Move the six keys from `methodIndependentForkKeys` to `visionParserConfigKeys`; fix both comments.
- Regenerate `fork_settings_golden.json` with `gen_fork_settings_golden.py` from the new vendor (its two set cases
  move); update the Go digests (`golden_test.go:43-44`) and the Python size assertions
  (`test_fork_settings_golden.py:159` 19 → 25, `:165` 25 → 19; sol F4). Add golden cases for the effective-stages
  port (U-S).
- A null or absent six-key still lets a document's own value decide (the overlay skips None; the lab's null rule
  `visionRunKeys`, `fork_vision_settings.go:98`, covers four keys). That is RC-269's class; no lab dataset has a null
  six-key today; recorded under RC-269, not changed (sol F10).
- Consequences (intended, as prod's D-2): a change of one of the six now takes the vision write-time rules (V22-8,
  lock, generation bump, propagation to unparsed documents); `DatasetConfigForDocument` keeps a document's own six
  values (the overlay makes the dataset win at ingest). An API save that changes one of the six on a dataset whose
  `vision_quantization`/`vision_adaptive_scope` is null is now refused by the lab's null rule
  (`refuseUnsetVisionKeys`), as a change of `vision_batch_size` is today. The web form always sends those keys.
- Failure state: golden digests differ → regenerate and re-check both sides; no partial commit.

### U-S — planner stage step (U2 table, Go)
- `forksettings.VisionSearchStages(config)` ports `vision_rag.vision_search_stages` (`int(v or 2)` with Python
  `int()` on int, bool, float, numeric str; else 2; result in {2,3} else 2), and `EffectiveVisionStages` (the setting
  when `enable_vision_rag` is Python-truthy, else 2). Golden cases generated from the vendored functions.
- New `qdrant.Client.VisionCollectionState(ctx, collection) (exists, hasGlobal bool, points int, err error)`:
  `GET /exists`, `GET` info (`config.params.vectors` has `vision_global`), `POST /points/count {"exact": true}`; any
  error is returned, never read as absent. Added to `forkVisionStore`.
- **The existing empty-dataset drop counts the whole collection (sol F1).** Today it decides "empty" with a
  dataset-scoped `ScrollPoints` (`fork_vision_settings.go:371-381`, `kb_id` filter), so a point without the dataset's
  `kb_id` is dropped with the collection; the fork's `drop_vision_idx_if_empty` counts the whole collection exactly
  (`qdrant_conn.py@121177aa2:1252`) and refuses such a drop. The drop now reads `VisionCollectionState` and drops
  only at `points == 0`; with points it stays "populated", as today for a scroll hit. Pre-existing (the fork's N1
  class), newly reached by stage changes; fixed here. `ScrollPoints` then leaves `forkVisionStore` (no other user;
  sol r2 R2-4) and the fake-store journals (`fork_vision_settings_test.go:87,283,295,380,464`) move to the state read.
- **Kept divergence (sol r2 R2-1, decided):** on a chunk-zero schema change over a collection that holds points, the
  fork refuses the whole update (`drop_vision_idx_if_empty` raises); the lab keeps its reviewed rule (review_f_f
  finding 4) and treats the collection as populated, so the other steps (quantize in place, the model check, the
  stage step) decide. No point is lost either way. Recorded in the register as a lab divergence, not changed here.
- In `planForkVisionSteps`, after that drop decision and before the wipe/quantize decisions, when
  `forkTruthy(next.enable_vision_rag)` and `Effective(stored) < 3 <= Effective(next)`, unless `steps.drop` is already
  set (the drop now proves the whole collection empty, so the stage step has nothing left to check):

  | Per-dataset collection (owner's name) | Result |
  |---|---|
  | read error | refuse (`fork_vision_store`, nothing saved) |
  | absent | allow; the next ingest creates it with `vision_global` |
  | has `vision_global` | allow |
  | lacks it, 0 points (exact, whole collection) | `steps.drop = true`, collection treated as absent (record cleared), allow |
  | lacks it, > 0 points | refuse with prod's text (built without the global vector; delete the documents or create a new dataset) |

  The active-parse rows of prod's table are answered earlier: V22-8 refuses any vision change while an ingestion
  task of the dataset is active, before and under the lock. Every other stages change (≥3→<3, equal, vision off)
  makes no read.
- `applyInTx`'s re-plan equality on `changed` covers a stages change **only after U-K** (stages is then a vision
  key, so a concurrent stages save also changes `changed`). U-S depends on U-K (sol F9); a pin covers it.
- Failure state: refusal with a message; nothing saved (the route's existing contract). A drop that fails refuses
  with the existing reset message.

### U-G — gateway admits U3's split shape (wire contract)
- `checkMaxSim`: replace S23 with the split shape **S23s**: exactly two stage-1 prefetches.
  1. The cascade: outer `vision_dense` (query, using, limit, prefetch), whose nested `vision_global` prefetch has the
     filter `{"must": [<base>, {"has_vector": "vision_global"}]}`.
  2. The plain branch: `vision_dense` with filter `{"must": [<base>], "must_not": [{"has_vector": "vision_global"}]}`.
  - `<base>` passes `checkFilter(visionSearchLeaf)` on both branches and is deep-equal between them; `has_vector`
    must be exactly `vision_global`; nothing else in either wrapper. The two branches' pooled `vision_dense` query
    and their `stage1_limit` must be equal, as the fork sends them (sol F3, taken). The base-less forms
    (`query_filter` None) stay refused: they carry no `kb_id` scope. The old single-cascade S23 body is refused (no
    sender remains). The sparse expression is a separate request (S20), so no third prefetch exists.
- A new small parser for the wrapper; `parseFilter` is unchanged for every other shape.
- **The admitted vision query shape is counted per shape** (sol F7): `gateway.go:208` discards the shape
  `checkQuery` returns; a vision query is now admitted as `vision_query_<shape>` (S19, S23s, S20), so the live smoke
  can tell S23s from a fallback. The only production reader of the counters is the chat "fork answer turn" log
  (`chat_fork_stream.go:73`); no test asserts `vision_query`; historical logs keep the old key.
- **Fake gateway first (sol F2).** `harness/q1_fake_gateway.py` cannot evaluate the split body: `cond_ok`
  (`:245-279`) raises on `has_vector`, and `all_filters` ANDs every filter in the body (`:292`, `:484`), so sibling
  prefetches would match nothing. It gains: `has_vector` evaluated on the point's vectors, the union of stage-1
  branches (each branch's filter on its own), per-collection vision info (with or without `vision_global`), and
  point fixtures with and without `vision_global`.
- **Golden (both sides):** a new worker test in `test_canonical_query.py` drives a stages-3 vision query (fixture
  override, toolkit on) once against a collection with `vision_global` (mixed points: both come back, a point outside
  the base filter stays out) and once without; the recorded sequences (GET info, then the split body / S19 body) go to
  `internal/forkquery/testdata/rc247_stages3_requests.json` by the r36 recorder method. Python asserts the worker sends
  exactly the golden sequence; Go (`gateway_test.go`) admits every request of it and refuses its mutants.
  `recorded_requests.json` case V3 is replaced by the recorded split sequence, and its mutant "three-stage leaf
  without kb_id" (`gateway_test.go:815`) moves into the nested base.
- Failure state: a recorded body the gateway refuses → the Go shape is corrected, never the golden by hand.

### U-R — RC-266..269 lab reach (record only)
- RC-266 (multi-KB stages from `parser_configs[0]`): reaches the lab (vendored `search.py:524`; the conflict guard
  `:515-522` does not compare stages); after U3 harmless per collection. Lab status: as prod, candidate.
- RC-267 (check-then-save window): does not reach the lab's stage step (tenant lock held, every writer holds it). Added
  after implementation: a run admitted before the save fails the settings-generation fence every index call re-checks
  under the lock (`forkrun/sidecar.go:294-299`; the save bumps the generation in `applyInTx`).
- RC-268 (`migrate_vision_legacy_collection.py`): not vendored, no reach.
- RC-269 (overlay skips a dataset None; query reads missing as 2): reaches the sidecar's overlay the same way; no lab
  vision dataset lacks the key today.

## Pins (one per cell) and mutants

- **P-K1** golden: both key sets equal the vendored sets (digests). **P-K2** a six-key change on a vision dataset takes
  the vision path (lock, generation +1) and propagates to an unparsed document; a chunk-method switch still carries
  all six. **P-K3** the task's `kb_parser_config` carries the profile's six values, threshold `0` stays `0` (JSON
  number) through `PlanConfigs`/`planRecords`; sidecar: `effective_vision_config` with dataset threshold 0 and
  snapshot 0.95 gives 0, and `vision_autocrop_threshold` reads it as 0.0.
- **P-S** (service tests with a fake store): S-err refused; S-abs allowed (no drop); S-has allowed; S-empty dropped +
  record cleared; S-pts refused with the text, nothing saved; S-noread for 3→2, 2→2, 3→3 and vision off + 3 (zero
  state reads); S-on3 (vision off→on at 3) checked like 2→3; S-active refused by V22-8 before any read; S-owner a team
  member's update reads the owner's name; S-predrop: the existing empty-dataset drop set, no stage read; S-orphan: a
  chunk-zero schema change plus 2→3 on a collection holding one point without the dataset's `kb_id` is not dropped
  and is refused (sol F1); S-race: a save of a *different* stages value between the two passes refuses
  `fork_vision_settings_concurrent` (the same value re-plans to no change; fixture as
  `TestUpdateForkDatasetVisionReplansUnderTheLock`, sol r2 R2-3).
  **P-S-int** (`integration` tag, real `qdrant-go`): `VisionCollectionState` on absent / with global / without global
  empty / without global with a point (exact count), and the drop.
- **P-G** gateway: the golden sequence admitted; refused mutants: `has_vector` dropped from either branch, swapped
  between branches, another vector name, the base missing `kb_id`, the bases differing, a foreign `kb_id`, a third
  prefetch, the old S23 body, the base-less forms, unequal pooled queries, unequal stage-1 limits.
- **Mutants** (each must fail a pin): six-key move reverted for one key; stage step gated on old vision; stage step
  skipped; refusal inverted; count read from the dataset-scoped scroll instead of the whole collection; a read error
  read as absent; drop skipped on the empty row; the existing drop back on the dataset-scoped scroll; gateway accepts
  `has_vector` missing; gateway accepts unequal bases.

## Verification

`vendor_tool.py verify` + `provenance`; host pytest `test_canonical.py test_vendor.py` (named files only);
`bash build.sh --test ./internal/forksettings/... ./internal/forkquery/... ./internal/service/dataset/...
./internal/engine/qdrant/... ./internal/ingestion/forkrun/...` through `docker/go-lab-test.sh`; the integration tier for
P-S-int; forktest over the union of `tests_required` (api.apps files one by one, RC-142); the sidecar lab-runtime suite
(~50 min); pyright lab config; build `bin-rc247` and `--help` per mode.

## Deploy (one step, order bound)

The new `qdrant_conn.py` under the old gateway fails every 3-stage query (S23s refused), and the new gateway refuses
the old sidecar's S23. `/sidecar` is a live directory bind mount (`docker/compose.go-app.yml:91`) and worker slots
respawn from it (`internal/forkquery/worker/pool.go:224`), so a merge before the recreate lets a respawned worker
meet the old gateway (sol F6). Order: preflight (0 active ingestion tasks; the enrichment `task` rows), **stop**
api/ingestor/admin, back up the binary, merge, write and rename the new binary, then **start** the three (recreate,
manifest change). Checks: binary and manifest digests in each container, `vendor_tool.py verify` in the api
container, retrieval smoke 3/3, **one stages-3 answer turn** on a throwaway dataset with one small PDF (stages 3, the
collection created with `vision_global`), run as a stub chat turn (every model call on the chat stub, the ledger's
P5 step-0 pattern; `/retrieval` releases its delegation without logging the counters, sol r2 R2-2): its "fork answer
turn" log line shows `vision_info` and `vision_query_S23s`; and a
2→3 change on a populated stages-2 throwaway refused with the text; logs clean of `byte drift|traceback|panic`.
Rollback: stop the three, restore the binary, revert the merge, start them. The without-global fallback cannot be
smoked live (the guard prevents that state); the golden covers it.

## Review route

Plan: codex-code-reviewer `TIER: regular` (gpt-6.2-sol): the newer rule (operator 11-05/11-20: plans and prose to
sol; astra one narrow diff pass) wins over the handover's "plan to astra". Then one astra pass on the `shapes.go` +
planner diff only (wire contract, guard). Two rounds at most.
