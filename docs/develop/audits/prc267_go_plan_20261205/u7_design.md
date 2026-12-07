# P-RC267 U7 design: the route bump (2026-12-07, r1d, sol r1 and r2 applied)

Written by a Fable planner (read-only, at `prc267/go` `f5a203a88`, with U6 in flight in the same tree). This file is
the lead's condensation of the planner's returned text (tables and binding sentences kept; prose shortened). It implements PLAN.md (r3c) §2 D1, §3 row U7 and §4 row U7. The enumeration is `u7_enum.md`; §0 closes its
UNVERIFIED items. r1b (lead, 2026-12-07) folds in the C1/C2 rulings: the evidence stays in the record below §0, the
rulings and bindings are in the body (R9, §2, §3, §4, §5). §0's line references are refreshed at `71081c24f` (U6 landed). r1c applies sol r1 (`u7_sol_r1_findings.md`, F1-F7):
the recorder shape is the measured generator-side shape (evidence record, "Recorder shape, measured"). r1d applies
sol r2 (`u7_sol_r2_findings.md`, F1-F10; review closed at two rounds, remaining risk in §7).

## 0. Impact (CodeGraph `callers`, confirmed by grep; code read at `f5a203a88`, line references refreshed at `71081c24f`)

**Deleted**

| Symbol | Site | Callers | Consequence |
|---|---|---|---|
| `runForkVisionSteps` | `fork_vision_settings.go:486` | `updateForkDatasetVision:295` only | deleted with its three refusal texts |
| `forkVisionSteps.ran` | `:313` | `updateForkDatasetVision:305` only | deleted with the "(the vision store steps already ran …)" suffix (`:305-308`) |
| `forkVisionSteps`, `visionCollectionState` | `:215`, `:330` | plan, run, `applyInTx` | replaced by `forkVisionPlan` (R3) |
| `forkVisionChange.wipeSparse`, `.quantization`, `.rewriteOnly`, `.stagesRaised` | `:145-163` | `decideForkVision`, plan, `equal` | replaced by the two V7 input sets (R2) |
| `modelName` | `:474` | plan `:463` only | deleted: full-id compare |
| `forksettings.PlanVisionStoreSteps`, `VisionStorePlan` | `forksettings/dataset.go:345-378` | `planForkDatasetConfig` (`fork_routes.go:792`), `golden_test.go:608` `runVisionStore` | the route caller goes in commit 2 (`planForkDatasetConfig` returns only its refusal); the symbols and `runVisionStore` go in U7-G (§5) |
| `forksettings.stripProvider` | `dataset.go:380` | `PlanVisionGuard:337` only | deleted (RC-332) in U7-G (§5) |
| `forksettings.VisionStagesRaised` | `vision.go:126` | `decideForkVision:190`, `vision_test.go:114` | deleted; the raise is `old.Stages < 3 <= new.Stages` on the effective stages |
| `qdrant.Client.VisionCollectionState` | `qdrant/vision.go:214` | the route (`:399`), three tests | deleted with `vision_state_test.go` (C3) |
| `qdrant.Client.DeleteSparseVectorsByDataset` and its `VisionStore` entry | `storage.go:390`, `vision.go:27` | route `:500`, `storage_test.go:303,307`, `conformance_integration_test.go:231` | deleted with those test parts |
| `forkVisionStore` methods except one | `:41-47` | plan and run | the interface keeps `CountVisionPoints` only |

**Changed**

| Symbol | Callers | Change |
|---|---|---|
| `decideForkVision` (`:178`) | `updateForkDatasetPass` (`fork_routes.go:552`) | fills the V7 inputs; loses `steps` |
| `planForkVisionSteps` → `planForkVision` (`:358`) | `updateForkDatasetVision:291` | counts, refusals, bump and record decision; no store write |
| `forkVisionHeld.applyInTx` (`:517`) | `updateForkDatasetPass` (`fork_routes.go:561`) | generation check, compare-and-set, record, fence |
| `updateForkDatasetVision` (`:265`) | `UpdateForkDataset` (`fork_routes.go:482`) | the store-step call and the suffix go |
| `planForkDatasetConfig` (`fork_routes.go:766`) | `updateForkDatasetPass:544` | return type |
| `forksettings.PlanVisionGuard` (`dataset.go:312`) | `planForkDatasetConfig:770`, `golden_test.go:597` | full-id compare (RC-332), in U7-G (§5) |

**Kept, changed caller set:** `SetVisionQuantization`, `InspectVisionCollection` (no production caller between U7 and
U8; U8's PATCH and reader); `DropVisionCollection(…, generation)` (U6's list-and-drop); `ReadVisionState` /
`WriteVisionState` (`applyInTx` stays the only production writer of `settings_generation`).

**Writer list for the new guards:**

- **Dataset vision settings (`fork_dataset_profile.parser_config`):** `UpdateForkDataset` (only from
  `handler/dataset.go:595`, PUT `/datasets/<id>`) is the only writer the new refusals can fail. `backfillForkDataset`
  (`dao/migration.go:1567`, `--migrate`) completes absent keys with defaults (no lock, no fence, as today; an absent
  V7 key and its default read the same; **not re-verified key by key**, so pin B22). `CreateForkDataset` (`fork_routes.go:356`): generation 0, no
  collection. Lab-data importer (`labdata/importer.go:654-660`): `Create` + `SetVisionSettings`; the column is U10's.
- **The vision record:** `WriteVisionState` (route) and `SetVisionSettings` (`forkrun/store.go:106`, run gate and importer).
- **`knowledgebase.vision_generation`:** after U7 the compare-and-set in `applyInTx` is the only writer, besides the
  two creates (default 0) and the importer (U10).
- No whole-struct `Save` of `Knowledgebase` in the route (`fork_routes.go:700` is a map `Updates`).

## C1/C2 evidence record (lead, 2026-12-07)

The evidence behind §2 C1 and C2. C1 and C2 were ruled before the sol pass (they change U7's shape), on evidence,
not on this static reading. The rulings and their bindings live in the body only.

- **C1 evidence so far (lead):** RC-120 itself is old: prod deployed 2026-11-07 (`1904b91e6`), lab fixed in Go
  (`fix/rc120-reset-retry`, merged `9942d66ea`). The `update_document` drift comes from later prod commits that
  reorder the reset inside the route (U0 `reach_trace.md` row 6, `840ffaca9`, on `u0/revendor`: "NO GO CHANGE";
  validate runs only the statements before `UpdateDocumentReq`). The Go twin of prod's C3 reset work was handled
  in the register twin pass (RC-522..531, `register_twin_20261206/`).
- **C1 validator half: SETTLED (2026-12-07, next lead session).** The three route digests were recomputed with
  `canonical_validate.definition`'s rule (an `ast` cut from the first decorator, dedented, sha256) at `072467749`:
  - `create` is `3fb133d1…` and `update` is `1507c264…`, both equal to their pins.
  - `update_document` is `ae97ba30765f26ed609baab72ff3a29b2d7c085d0e5f8474f707e61613204858`, against the pin
    `9542bc59…`.
  - The pinned bytes reproduce exactly: `a4750ba1f`'s vendored `document_api.py` gives `9542bc59…`.
  - Diff of `update_document`, pin → tip: two hunks, both after line 130. `UpdateDocumentReq(**req)` is line 74 in
    both. The comment at the RC-59 stop changed, and the RC-120 reorder arrived: the resets now run before
    `meta_fields`, the rename and the config write, and they carry the config write (`carried`); `update_chunk_method`
    takes `remove_keys`, `carry_config` and `deferred_defaults`; the write runs only `if not reparse_needed`, and
    the deferred defaults are written after it.
  - `check_routes(vendor)` at the tip raises `route_drift` as pinned. With only that digest re-pinned it passes, so
    the bindings and the null-name text are intact.
  - `test_canonical_validate`, run in the lab image on scratch `git archive` copies:
    - At the tip: 31 run, 1 failure, 24 errors. The errors are 20 test names, one of them with 5 subtests, and
      they include `test_route_functions_are_pinned`.
    - With only the `update_document` pin replaced by `ae97ba30…`: 31 run, OK.
  - Consequence: the validator re-pin is sound. The `PlanDocumentPatch` parity half stays open; C2's result
    decides it.
  - The RC-120 Go fix (`9942d66ea`) declared an `RC-120` lab rule in `gen_fork_settings_golden.py` `DEVIATIONS`.
    Its design (`vision_critical_path_20261018/rc120_reset_retry_design.md` §5.5) already said that this re-vendor
    "is not a digest-only step": it re-anchors the generator, decides the recorded call shape (a reset that
    carries the write, or a separate write call), regenerates the golden, and removes the deviation.
- **C2 discriminator (advisor ruling 2026-12-07): the compared value and three outcome classes, fixed before the run.**
  - Setup: a scratch copy of `vision_sidecar` in the lab image, not the worktree.
  - Control first: the unmodified generator at the commit that last regenerated the golden must reproduce it
    byte for byte in that setup.
  - Then handle U7's vision stops in the scratch copy: drop the store-steps cases, re-anchor `update_dataset`
    properly, and re-hash `vision_index_name`. Re-anchor the three non-vision stops. Record prod's calls verbatim.
  - The compared value, per case: the new fork output (no lab rule) against the committed `lab_output` if the case
    has one, else the committed output. Diff by case family with a script.
  - The classes:
    - **(a) Equal everywhere:** the RC-120 rule retires, and a harness-only predecessor unit follows (generator,
      C1 re-pin, regenerated golden; sol regular; no Go change), landed before U7.
    - **(b) Differs only in the call shape §5.5 anticipated** (a reset carrying `parser_config`/`remove_keys`
      against a separate write after the last reset): harness-only is still possible, with the rule rewritten for
      the new anchors. That keeps a deviation §5.5 planned to remove, so it needs an explicit ruling and a record.
    - **(c) Any other difference** (which calls are made, their order, the `reparse_needed` gating, the deferred
      defaults, the chunk-method carry): its own enumeration, a register entry, a PLAN §7 amendment, and a flag
      to the operator (it is on U12's critical path).
  - Coverage check: does the replay record `meta_fields` and the rename? If not, a clean diff says nothing about the
    tip moving the resets ahead of them (RC-121). Settle that by reading Go's order in `fork_document_update.go`
    against `fork_rc120_test.go`.
  - The scratch generator edits are saved as a patch in this directory.
- **C2 result (2026-12-07; artifacts in `u7_c2_discriminator/`).**
  - Control: the generator and vendor at `ffa85c26f` reproduce the committed golden byte for byte (lab image,
    `gen.sh`).
  - Tip, re-anchored in scratch (`generator_scratch.patch`):
    - Generator changes: the store-steps cases dropped; `update_dataset` re-anchored (`config_builder = None` at
      `i_guard + 1`, with `copy` in `NS`); `update_parser_config` re-anchored over `merge_parser_config`;
      `update_document` re-anchored to the RC-120 order.
    - The RC-120 rule is removed. Prod's calls are recorded verbatim, and the reset stub applies the write it
      carries, as prod's `_write_reset_fields` does. Disabling that write gives 24 `stored_after` diffs, so the
      stub bites.
    - The run is rc 0 with an empty stderr; a rerun is byte-identical (sha in `tip_new.sha256`).
  - Diff (`diff_cases_output.txt`, `classify_output.txt`; re-run by the lead):
    - 809 committed cases: 756 equal, 36 differ, 17 missing (the dropped store helper), 0 new. No case input
      changed.
    - Every `update_dataset` block and `update_parser_config`'s pure part are equal, so the dataset and merge
      re-anchors are faithful.
  - Document PATCH route, 27 of 122 cases differ. In every one, `return` and `stored_after` are equal.
    - **21 cases, all RC-120-marked: class (b).** Committed `lab_output` `[reparse_blocked, reset,
      update_parser_config]` against prod `[reparse_blocked, reset(parser_config=…, remove_keys=…)]`. The reset
      carries the write: exactly §5.5's shape.
    - **6 unmarked cases (chunk-method-only switches, and one no-reset case with an empty stored config).**
      - They differ in two ways: the defaults write rides inside the reset, and the pure `get_parser_config`
        call now comes before the reset (or before the writes).
      - The writes, their effect and the final state are unchanged.
      - By the letter of the pre-run classes these touch "the deferred defaults / the chunk-method carry", which is
        named as (c). By substance they are (b)'s call shape plus the move of a pure call. Settled by the class test below.
  - `update_chunk_method` helper, 8 of 11 differ:
    - 6 cases have the same shape as the 6 route cases.
    - 2 have a real residue: "method change with parser_config: reset only" and "same method, document on a
      pipeline". With the default `carry_config=True` the reset now writes `req.parser_config` (`stored_after`
      `chunk_token_num` goes from 1024 to 256).
    - The default-argument path is not reachable from the route: `document_api.py:379` always passes
      `remove_keys` and `carry_config`, and the route's equivalent cases are N1-equal. Only prod's own unit tests
      reach it.
  - Vision guard, 1 case: "provider part change only, with chunks: allowed" is now refused. This is RC-267/RC-332
    (the full-id compare, U7's R2), not RC-120.
  - **Coverage gap (advisor point 4): confirmed.** The replay never runs `meta_fields` or the rename, before or
    after the edit. The anchors only check their statement position: control generator `:516-519`, scratch
    `:535`. The golden cannot see the RC-121 move.
    - Read of Go instead: `DocumentPlan.Execute` (`forksettings/document.go:376-411`) runs every `StepReset`
      before `BeforeWrites` (meta_fields, rename), then the config write. The resets come before meta_fields and
      the rename, as at the tip.
    - Remaining difference: on a reset PATCH, prod writes the config inside the reset, before meta_fields. Go
      writes it after `BeforeWrites`, then `commitReset`. The final state is the same on success. The
      partial-failure states differ, and the golden observes neither:
      - Go, after "reset done, config not written": the retry re-plans the reset and converges. Pinned by
        `TestForkPatchConfigWriteFailureAfterTheResetConverges` (`internal/service/document/fork_rc120_test.go:99`).
      - Prod at the tip, after a late failure: the config is already written inside the completed reset, so the
        retry plans no reset. That it converges is read from the code only (UNVERIFIED by a test).
      - This needs a register entry (§2 C2).
  - **Not observed:** the two-reset branch (same method plus a config reset: `carry_config=False`, then a carrying
    reset) has no case.
- **C2 class test (amends the pre-run classes): by effect, not by topic.** The (c) list named topics ("the deferred
  defaults / the chunk-method carry"); `u7_c2_discriminator/check_b.py` replaces it. A case is (b) when:
  - with each carried write expanded into a separate write right after its reset, the effectful calls are
    identical in order and arguments;
  - only the last successful reset carries a write;
  - the `get_parser_config` calls are the same multiset, only moved;
  - `return` and `stored_after` are equal.

  The committed write call records no arguments, so the write is compared by its effect (`stored_after`); the stub
  applies prod's anchored merge and is mutation-proven. `get_parser_config` (`vendor/api/utils/api_utils.py:442`) is
  pure: its arguments and two environment reads, no store or document state.
- **C2 class-test result (`check_b_output.txt`):**
  - Route: 27 of 27 are (b).
  - `update_chunk_method` helper: 5 are (b); 3 are not, all on the default-argument path the route never passes.
    Two have a carried write with a `stored_after` change, and one has an extra pure call before a refused reset.
  - Vision guard: 1 case, RC-267's full-id compare (U7 R2).
- **Recorder shape, measured (r1c; `u7_c2_discriminator/shape_b_*`).** r1b's fold (the Go recorder writing prod's
  carried arguments into the reset record) is not derivable from `ConfigWrite` (sol r1 F3, verified): the method
  defaults are merged over the stored config only at write time (`parser_config.go:417-425`), prod sorts the removed
  keys before appending `ext` (`restful_apis/document_api.py:335-337`) while Go keeps request order
  (`document.go:194-211`), prod records the carry on a refused reset, which Go never plans, and one input gives Go
  two writes after one reset. The generator-side shape was measured instead, against expectations written before
  the run (`shape_b_expected.md`): the reset stub records the write it applies as its own argument-less
  `DocumentService.update_parser_config` call right after the reset, and the reset record carries no arguments.
  - All 21 RC-120 cases equal their committed `lab_output`; a refused reset records no write.
  - What remains: in 6 route and 6 helper cases only the position of the pure `get_parser_config` (prod computes
    the defaults before the reset; one helper case gains the call before a refused reset); the 2 known
    default-argument helper residues; the RC-332 guard flip; the 17 missing store cases.
  - Probe (sol F3 item 4: stored `{}`, a method switch with `parser_config: {}`): prod makes one write inside the
    reset; Go, as sol reads it, a no-op write of the empty merge and then the defaults write (enumerated, §3, G8).
  - rc 0, empty stderr; a rerun byte-identical.

## 1. Sites and decisions

### R1. A filtered exact count

`(c *Client) CountVisionPoints(ctx, collection, datasetID string) (int, error)` in `qdrant/vision.go`, the port of
`count_points_exact` (`qdrant_conn.py:1294-1306`):

- One `POST /collections/<c>/points/count` with `{"exact": true}`, plus `"filter": {"must": [matchKey("kb_id",
  datasetID)]}` when `datasetID != ""`. No `CollectionExists` probe. A 404 is 0; any other error is returned, as is
  an answer without `count`.
- Refused before any request: a name `ParseVisionName` rejects; a legacy name with an empty `datasetID`; a
  per-dataset name with a non-empty `datasetID`.
- The route counts the current generation whole and the legacy collection by `kb_id` (prod `:474-478`).
- UNVERIFIED: a `kb_id` payload index on the lab's legacy collections, and a strict-mode refusal of an unindexed
  filtered count. B18 runs it on `qdrant-go`. Legacy points without `kb_id` are not counted, as in prod.

### R2. The decision: prod's pure functions in `forksettings`

New in `internal/forksettings/vision.go`, replacing `PlanVisionStoreSteps`:

- `VisionSchemaInputs{Enable bool; Model string; Quantization string; SparseMode, SparseModel any; Stages int}` and
  `VisionSchemaInputsOf(cfg)`, the port of `_vision_schema_inputs` (`:371-383`): Python truthiness; `Model` the full
  id; quantization normalised; the sparse pair raw (`value or "off"`, `value or ""`), compared with `pyEqual`;
  `Stages` = `EffectiveVisionStages` (overflow keeps `fork_vision_settings_stages`).
- `VisionChangeInert(old, new)`: `_vision_off_change_is_inert` (`:413-420`).
- `VisionChangeDecision(old, new, currentPoints, legacyPoints)` → none / bump / in place / refuse, in prod's order
  (`:423-452`): (1) equal or inert → none; (2) model changed and `current + legacy > 0` → refuse; (3) sparse pair
  changed, old mode not `"off"`, `current + legacy > 0` → refuse; (4) `current == 0` → bump; (5) `old.Stages < 3 <=
  new.Stages` → refuse (RC-333; no `has_global` input: the lab deviation); (6) in place.
- `PlanVisionGuard` compares full ids (prod `:969-976`); the golden case "provider part change only, with chunks:
  allowed" becomes a refusal. This site changes in U7-G with the regenerated golden (§5); the point-count model rule
  and the record refusal compare full ids from commit 2.

| Rule | Go text | Against prod |
|---|---|---|
| model, by points | `Cannot change vision retrieval model from '%s' to '%s' while the dataset holds %d vision point(s). Delete all documents first or create a new dataset.` | verbatim (`:439-440`) |
| S2 | `Vision sparse settings cannot change from %s to %s while the dataset holds %d vision point(s): the stored sparse vectors use the old vocabulary. Delete all documents first or create a new dataset.` (each `%s` the Python repr of the pair, `pyvalue.Repr`) | verbatim (`:442-444`) |
| stage raise | `Vision search stages cannot change to 3 while the dataset's vision collection holds %d point(s): points indexed with 2 stages carry no global vector, and Qdrant cannot add it to them. Delete the dataset's documents first (points left without a document need an operator cleanup), or create a new dataset with 3 stages. (lab refusal fork_vision_settings_stages_points)` | differs: prod refuses only without the vector, with a text false for 3→2→3 |
| count error | `Vision settings were not applied: the dataset's vision collections could not be read (%v).` | verbatim (`:490`) |
| count timeout | `Vision settings were not applied: the dataset's vision collections could not be read within 10 s. Retry.` | verbatim (`:487-488`) |
| active run | `refusalVisionRunning`, unchanged | differs: prod refuses only a bump, on RUNNING/SCHEDULE documents; the lab refuses every vision-key change (V22-8, kept) |
| lost compare-and-set, changed re-plan | `refusalVisionConcurrent`, unchanged | prod raises `GenerationMoved` |
| generation at the maximum | `the dataset's vision generation cannot advance past %d (lab refusal fork_vision_generation_limit)` | lab only |
| chunk-count guards | `PlanVisionGuard`, unchanged texts | verbatim, golden-bound |
| unrecorded collection | `fork_vision_settings_unrecorded`, unchanged | lab only |
| record names another model | `the dataset's recorded vision settings name '%s' but its config names '%s', and its vision collection holds points (lab refusal fork_vision_settings_model)` | lab only; full id |

Texts that go: "could not be reset", "Vision quantization '%s' was not applied …", "clearing the old sparse
vectors …", the "store steps already ran" suffix, and the two `fork_vision_store` read texts.

### R3. The route's flow

- **`VisionKeysChanged`** (any vision key) triggers the vision path as today (V22-8, the tenant lock, two passes,
  `settings_generation` + 1, propagation). **The V7 inputs** decide the count, the bump and the refusals. A V7
  change is always a vision-key change, never the reverse.
- `forkVisionChange` = `{changed []string; settings map[string]string; old, next VisionSchemaInputs; schema bool}`
  (`schema`: inputs differ and not inert). `equal` compares all of it, including the **old** inputs.
- `forkVisionPlan` = `{read bool; generation int32; bump bool; record map[string]string; keep bool}`.

Order in `updateForkDatasetVision`:

1. `refuseActiveForkRuns`; the tenant index lock (exclusive, `forkSettingsLock`); `refuseActiveForkRuns` again; the
   first pass again under the lock (as today, `:267-290`).
2. `planForkVision` (under the lock, outside any MySQL transaction):
   - no vision store → `fork_vision_store`, as today;
   - **step 0:** `!change.schema` → `keep = true`; no database read, no store request (a non-V7 key, F13's rewrite
     alone, the inert off/off change);
   - read `kb.VisionGeneration` (`kbDAO.GetByID`) and the record; names `VisionName(tenant, kb, generation)` and
     `LegacyVisionName(tenant)`;
   - the two counts, concurrent (two goroutines) under one `context.WithTimeout(held, 10*time.Second)`, as prod submits
     both to its executor under one deadline (`dataset_api_service.py:472-476`); the first error answers (sol r1 F1);
   - `VisionChangeDecision`: refuse → the text; bump → refuse at `MaxVisionGeneration`, else `bump = true`,
     `record = nil`; in place → today's record decision (`:456-467`) without `present`: vision off after → `keep`;
     empty record → `fork_vision_settings_unrecorded`; record's full model differs → `fork_vision_settings_model`;
     otherwise `record = change.settings`.
3. `applyInTx`, inside `UpdateConfig`'s transaction (knowledgebase row `FOR UPDATE`, then profile row `FOR UPDATE`):
   - `!change.equal(h.change)` → `refusalVisionConcurrent` (the `chunkZero` compare goes, D1);
   - `plan.read && kb.VisionGeneration != plan.generation` → `refusalVisionConcurrent`;
   - `plan.bump` → `UPDATE knowledgebase SET vision_generation = vision_generation + 1 WHERE id = ? AND
     vision_generation = ?` via a new `KnowledgebaseDAO.BumpVisionGeneration(ctx, tx, id string, from int32) (bool,
     error)` (`UpdateColumn` with `gorm.Expr`, which skips the `update_time` hook, `entity/base.go:92`); an error is
     "Database operation failed"; `RowsAffected != 1` is `refusalVisionConcurrent`; a DryRun probe pins the statement
     (B19);
   - `ReadVisionState`; unless `keep`, `state.Record = plan.record`; `state.Generation++`; `WriteVisionState`;
   - propagation and the enrichment mark, as today.
4. No store step runs anywhere. The bump creates and drops no collection; the old generation's empty collection
   stays (PLAN §5 gap; removed by the dataset delete's list-and-drop).

- **Invariant (binding 7):** the compare-and-set runs only inside `applyInTx`, which always runs
  `state.Generation++` in the same transaction.
- **U6 L2 (binding 1):** the bump is reachable only through decision step 4, `current == 0`.
- A second-pass `*forkEmbeddingPending` keeps today's answer (`route.MessageDatabaseFailed`, `:299-303`).

### R4. Lock order (unchanged; U7 adds no lock)

Kvrocks tenant index lock (exclusive) → MySQL transaction: `knowledgebase` row X → `fork_dataset_profile` row X →
`fork_document_config` rows → `task` rows. The compare-and-set updates the row already held. The Qdrant counts run
under the tenant lock, outside the transaction (prod reads under its row lock). Index, enrichment and visual-graph
calls hold the tenant lock; purge only deletes; toggles only set payload; so a count of 0 cannot become non-zero
while the lease holds. U9's gate takes the same first lock; the route takes no `ingestion_task` row lock. Not
verified: no other path holds a `knowledgebase` row lock while waiting for the tenant lock (U9's lock survey).

### R5. What a run sees

A run that read `(N, S)` before the commit meets `ErrSettingsChanged` at its next fenced index call
(`sidecar.go:454-470`). After a bump the record is nil, and the first gN ingest records its snapshot
(`visionSettingsGate`, `sidecar.go:547-556`). After an in-place change the record equals `VisionAdmission(next)`'s
settings, so `compareVisionSettings` passes (B11).

Astra correction (2026-12-07, `u7_diff_astra.md` F2): the fence is checked once, at the start of each index call,
enrichment and visual-graph lease. A run that makes no further fenced call, such as its last range or a
single-call enrichment, completes without a check until U9's gate exists. Writes after a call's fence are not
fenced on their own; with a healthy lease that is safe. After a lapse, the record write can overwrite a cleared
record (RC-544).

### R6. RC-332: the full id at `PlanVisionGuard`, the point-count model rule and the record refusal.

### R7. Deleted: §0's first table; the F-SET-16/F-SET-17 comment blocks (`:28-37`, `:335-357`, `:479-485`); the
"empty-collection drop" sentence of `refuseActiveForkRuns`' comment; the "store steps" wording in `UpdateForkDataset`
and `updateForkDatasetPass` comments.

### R8. The seam for U8

- `updateForkDatasetPass` returns `(data, nil)` at three commit points (`fork_routes.go:479`,
  `fork_vision_settings.go:285`, `:298`); U7 leaves them plain.
- After U7 alone an in-place quantization change with points commits config and record and nothing PATCHes the
  collection (B13 pins "no store write"; U8 inverts). U7 does not deploy without U8 (D4).
- Errors after the commit (`fork_routes.go:745-752`) are unchanged; D3's committed-save text is U8's.
- **Binding 5: U8 owns `vision_quantization` as a dataset-defaulted key.** Go writes no default today;
  `visionRunKeys` (`:98`) still refuses a null dataset quantization. U7 only reads null as `none` in
  `VisionSchemaInputs`.

### R9. Test migration

- `fork_vision_settings_test.go`: `visionFakes` implements `CountVisionPoints` only (journal `count <collection>`,
  `points` keyed by collection and `kb_id`). `TestUpdateForkDatasetVisionStoreSteps` becomes the decision table:

  | Row today | After U7 |
  |---|---|
  | "F13 rewrite alone …" | step 0: `lock`, `unlock`; record kept |
  | "vision off over an unrecorded collection keeps it" | step 0 |
  | "adaptive scope …", "retrieval-only key …" | step 0 |
  | "sparse off, per-dataset only", "sparse off, both" | with points: S2 refusal; 0 points: bump |
  | "sparse off, no collection", "quantization, no collection" | bump |
  | "quantization in place" | points > 0: in place, record written, no PATCH |
  | "quantization and sparse off … (F-SET-16)" | deleted |
  | "model change with no chunks drops …", "vision off with no chunks drops …" | bump; no drop |

  `TestUpdateForkDatasetVisionRefusesBeforeAnySideEffect` keeps every row except "points with a zero chunk count"
  (prod model text; journal `lock, count, count, unlock`) and the store-failure rows (count error / timeout).
  `…ReplansUnderTheLock` gains an old-side V7 case.
- `fork_vision_stage_test.go`: S-err → count error; S-abs, S-empty, S-predrop → bump; S-has (global vector, 4
  points) → **refused** (RC-333); S-pts → refused, new text; S-noread 3→2 with points → in place with two counts;
  S-noread other key / vision off 2→3 → step 0; S-on3 → refused, new text; S-active unchanged; S-orphan → prod's
  model refusal. `stageRefusal` loses the collection argument.
- `fork_vision_settings_integration_test.go`: both rewritten on `qdrant-go` (B18, B20). `forkmode_off_test.go:201-205`
  kept. `qdrant/vision_state_test.go` deleted; the `DeleteSparseVectorsByDataset` parts of `storage_test.go` and
  `conformance_integration_test.go:231` deleted. `forksettings/vision_test.go`: `TestVisionStagesRaised` replaced.
  U6's E18 replaced by B21.
- **The golden: U7-G (bindings 3, 4; §2 C2, §5 commit 3).**
  - Generator: start from `u7_c2_discriminator/generator_scratch.patch` (the store-steps cases dropped; `update_dataset`
    re-anchored with `copy` in `NS`; `update_parser_config` over `merge_parser_config`; `update_document` and
    `update_chunk_method` re-anchored to the RC-120 order; the reset stub applies its carried write as
    `_write_reset_fields` does; the RC-120 lab rule removed from `DEVIATIONS`; prod's calls recorded verbatim). Then:
    - drop `_vision_schema_settings`, `_apply_vision_store_changes`, their `CUTS` and the store-steps `expect`; define
      `_vision_schema_inputs`, `_vision_off_change_is_inert` and `_vision_change_decision` (pure); add a
      `_vision_change_decision` helper (inputs `old_cfg, new_cfg, current_points, legacy_points, has_global` →
      `[decision, message]`; cases: each V7 input × {0/0, 0/legacy, current > 0}, the inert cells, S2 off→on, the
      stage raise with `has_global` true and false; prod's `in_place` on a stage raise with points declared as
      `lab_output` deviations, and prod's own refusal text on a stage raise with points and `has_global=False`
      declared as the same stage-rule deviation, since Go answers the lab text, R2; sol r2 F4); the decision
      helper's case names are a fixed list asserted by the sidecar test (G10, sol r2 F10);
    - add the route case for the two-reset branch: a document on a pipeline, the same method, and an
      `ocr_override` or template-group change (`carry_config=False` on the helper's pipeline reset, then a carrying
      config reset; without a pipeline the helper does not reset, `document_api_service.py:128-139`; sol r2 F6);
    - add the route case "method switch without `parser_config`, refused by `reparse_blocked`": prod returns at
      `restful_apis/document_api.py:353` before `get_parser_config`; Go computed the defaults at plan time, so its
      journal has one more `get_parser_config`. Declared `lab_output` (pure call, equal effects; sol r2 F1);
    - add the route case "`pipeline_id` with `parser_config: {}` over a stored `{}`" (the empty carry, sol r2 F5);
    - drive the `update_chunk_method` helper cases with the route's `remove_keys` and `carry_config` forms
      (`document_api.py:378-380`), with `deferred_defaults=None` (the route's flush of the list, `:415-417`, is
      covered by the PATCH family; sol r2 F3). Where prod's helper then carries a write that Go plans in
      `PlanDocumentPatch` rather than `chunkMethodSteps` (the 2 known residues: the route passes `carry_config=True`
      there, `document.go:552-553`), the helper case is a declared `lab_output` deviation of the port boundary, never
      class (c): the route family is the parity gate (sol r2 F2);
    - update the three texts the scratch patch left stale: the module docstring, the vision-guard helper note, and
      the `update_chunk_method` `CUTS` reason.
  - Run: `u7_c2_discriminator/gen.sh` on a `git archive` copy of the commit's `vision_sidecar`, never the
    live-mounted checkout; the control first (§4 G1).
  - Shape (measured, evidence record): the generator's reset stub records the write it applies as its own
    argument-less `DocumentService.update_parser_config` call right after the reset record, which carries no
    arguments, under the condition prod applies it (`parser_config or remove_keys` truthy, `_write_reset_fields`); an
    empty carry and a refused reset record nothing more. r1c measured the `is not None` condition; the change
    matters only for an empty carry (sol r2 F5), and G5 re-measures it. This is `shape_b_delta.patch` on top of the scratch patch, and it
    is the one recording convention of the generator, stated in its module docstring (not a `DEVIATIONS` entry: the
    calls and their effects are prod's, the write is recorded where it happens inside the reset).
  - Go recorder: `docRecorder` (`internal/forksettings/golden_test.go:362-415`, test-only) keeps recording Go's own
    calls; it models nothing of prod's argument building. One change: the runners emit the `get_parser_config`
    record when the plan computed method defaults (a `StepWriteConfig` with `DefaultsFor`, computed in
    `PlanDocumentPatch` / `planChunkMethodUpdate` at plan time, `document.go:620`), not at the write: truthful for
    Go on every path (sol r2 answer 1). The helper's refused reset then matches prod; the PATCH refused by
    `reparse_blocked` does not (the F1 case above). Known, pre-existing: `GetParserConfig("")` computes the naive
    defaults while `DefaultsFor: ""` reads as unset, so no record; only the helper reaches it and no case uses an
    empty method (sol r2 F9).
  - Comparison: `TestGoldenCases` compares a `calls` list with the effectful records in strict order and the
    `get_parser_config` records as a multiset (same arguments, any position). Ground: `get_parser_config`
    (`vendor/api/utils/api_utils.py:442`) is pure, its arguments and two environment reads. No other call is
    relaxed. The comparator has its own unit test (G9).
  - `PlanDocumentPatch` and `Execute` do not change: Go still writes the config after `BeforeWrites`, which the
    golden does not observe (the register entry, §2 C2).
  - Go: `runVisionStore` → `runVisionDecision` (against `VisionChangeDecision`); `runUpdateChunkMethod`
    (`golden_test.go:739`, `planChunkMethodUpdate`) takes the route's argument forms; `PlanVisionStoreSteps`,
    `VisionStorePlan`, `stripProvider` deleted and `PlanVisionGuard` compares full ids (R6), in this commit, because
    `TestGoldenCases` is strict both ways (`golden_test.go:231-240`); `portedPieces` updated, the stale
    `_apply_vision_store_changes` digest (`c01b4544…`, fork `22bb64331`) goes with the regenerated golden.
  - Generator start: `generator_scratch.patch`, then `shape_b_delta.patch` (both in `u7_c2_discriminator/`).
  - Check: `diff_cases.py` on the regenerated golden against the committed one (§4 G5); `check_b.py` stays the
    class-test record of C2 and is not a U7-G gate.
- **Class-(c) rows:**

  | Rows | Cause | Green when |
  |---|---|---|
  | 20 `test_canonical_validate` (`route_drift`) | the `update_document` pin only (C1) | commit 1, the `ROUTE_FUNCTIONS["update_document"]` re-pin |
  | 9 `test_fork_settings_golden` | the first of several generator stops (C2) | commit 3, U7-G (the generator re-anchor and the regenerated golden) |
  | 1 `test_canonical_plan` (RC-357) | `VISION_DATASET_DEFAULTED_KEYS` gained `vision_quantization` | U8 |

## 2. Clarifications against PLAN

- **C1 (ruled, closed). `route_drift` is the document route, not the dataset route.** With `canonical_validate`'s own
  rule, `dataset_api.create` and `dataset_api.update` equal their pins (`3fb133d1…`, `1507c264…`);
  `document_api.update_document` is `ae97ba30…` against `9542bc59…`. `u4_design.md:99` wrongly attributes it to the
  dataset route. The drift is prod's RC-120 (invariant 232); every hunk lies after `UpdateDocumentReq(**req)`, and
  `dataset_api.py`, `api_utils.py`, `validation_utils.py` are unchanged since `a4750ba1f`. The re-pin is sound
  (`check_routes` passes re-pinned; `test_canonical_validate` 31 OK) and is U7's commit 1. The `PlanDocumentPatch`
  parity half is closed by C2 (b) and by Go's order (`DocumentPlan.Execute`, `forksettings/document.go:376-411`: every
  reset before `BeforeWrites`, as at the tip): no `PlanDocumentPatch` change, so PLAN D8's RC-71/RC-272 trigger does
  not fire. Without the re-pin the validate worker refuses at start, so U12 needs commit 1.
- **C2 (ruled): class (b); the golden work folds into U7 as U7-G, its green gate.**

  | Generator stop | Cause | Commit |
  |---|---|---|
  | `_vision_schema_settings`, `_apply_vision_store_changes` not found; the store-steps `expect` | RC-267 | U7-G |
  | `update_dataset`: `config_builder = None` (line 977) breaks `i_chunk == i_guard + 1`; the blocks build `config_builder` closures (`copy` needed) | RC-267 re-merge | U7-G (re-anchor) |
  | `vision_index_name` digest | RC-267 signature | U7-G (hash) |
  | `DocumentService.update_parser_config`: 5 statements, generator unpacks 10; merge moved to `merge_parser_config` | not RC-267 | U7-G (re-anchor) |
  | `update_chunk_method`: new signature (`remove_keys`, `carry_config`, `deferred_defaults`) | RC-120 | U7-G (re-anchor, route arguments) |
  | `update_document`: one combined `if`, `if config_patch:`, the reset block before the write | RC-120 | U7-G (re-anchor) |

  - The re-anchored generator reproduces every non-vision family except two call shapes. The route's 27 cases are (b)
    by effect (evidence record), so the RC-120 lab rule retires; the generator records prod's carried write as its own call (R9, measured).
    The `update_chunk_method` helper's 3 non-(b) cases are on the default-argument path; driven with the route's
    arguments they must vanish or be enumerated (§4 G4).
  - Why not a predecessor unit: a regenerated golden drops the 17 store cases and flips the guard case, and Go's
    `TestGoldenCases` is strict both ways (`golden_test.go:231-240`). No regenerated golden is green while
    `runVisionStore` and the provider-stripping `PlanVisionGuard` stay; moving those two earlier would leave
    production `PlanVisionStoreSteps` without golden coverage until U7 replaces it.
  - Between commit 2 and U7-G, `PlanVisionStoreSteps`, `VisionStorePlan`, `stripProvider` and `runVisionStore` stay
    as test-only residue (no production caller after commit 2), so the committed golden stays green; the Go decision
    port is bound in commit 2 by a table test transcribed from the vendored `_vision_change_decision` (B23), and by
    the golden from U7-G.
  - Register (lab, 07c item 4 batch): a new entry for the partial-failure difference. On a reset PATCH prod writes
    the config inside the reset, before `meta_fields` and the rename; Go writes it after `BeforeWrites`. The final
    state is equal on success; the golden observes neither order. Go's convergence is pinned at
    `fork_rc120_test.go:99`; prod's is read from the code only.
  - Operator information (not a gate), recomputed on the measured shape: at U7-G the RC-120 deviation retires (its 21
    route cases' `output` becomes their former `lab_output`); 6 route and 6 helper cases move the pure
    `get_parser_config` call; the 2 known helper residues become declared `lab_output` cases of Go's port boundary (the
    route's equivalent cases are equal). The writes and final states on the route are unchanged.
- **C3.** D8's RC-333 row says "schema read for the stage raise"; D1 and §4 say "whatever the schema". This design
  follows D1/§4: no schema read; `VisionCollectionState` is deleted.
- **C4.** The RC-377 suffix dies in U7 with `ran()` (no store step before the commit); U8 keeps only the
  committed-save texts.
- **C5.** §4's "off→on is allowed" is the sparse mode (prod step 3), not the enable flag. Turning vision on with
  points is in place unless the stage rule refuses it.
- **C6. Behaviour changes beyond D1's list (prod's order):** a change with chunks but 0 vision points and an absent
  collection now bumps; a model change with points answers prod's point-count text; a V7 change with vision off and
  a model or sparse change makes the reads (prod's inert rule).
- **C7.** The record decision's `!present` arm becomes the bump arm, and step 0 keeps the record without a read, so
  "collection absent → record cleared" no longer happens on a non-V7 change; the run gate re-records on an absent
  collection.
- **C8.** U6's E18 is replaced by B21.

## 3. Failure states

| State | The caller sees | Committed |
|---|---|---|
| refusal in the first pass | the refusal | nothing |
| active ingestion task (before or under the lock) | `refusalVisionRunning` | nothing |
| tenant lock busy / error | `refusalVisionBusy` / `fork_vision_settings_lock` | nothing |
| no vision store | `fork_vision_store` | nothing |
| a count fails / exceeds 10 s | prod's read texts | nothing |
| model, S2, stage, record, limit refusal | R2's text | nothing |
| re-plan differs, locked generation differs, compare-and-set matches 0 rows | `refusalVisionConcurrent` | nothing (rollback) |
| any statement after the compare-and-set fails | today's refusal for that step | nothing: bump and `settings_generation` roll back together |
| the lease lapses during the transaction | "Database operation failed" | nothing |
| the lease lapses and another writer adds points between count and commit (W4) | success | the bump; the other run's points sit in the old generation, unread; its next fenced call fails it, and a run with no further fenced call completes unchecked until U9's gate (astra F2); an old run whose collection is absent can overwrite the cleared record (RC-544) (recorded gap, D6/D7) |
| an error after the commit | today's error | the save incl. the bump (U8 gives D3's text) |
| process death before / after the commit | connection error | nothing / the save (a resend is step 0) |
| in-place quantization change with points | success | config and record; the collection keeps its old quantization until U8 |

U7-G (harness work; a failure stops the commit, nothing is committed):

| State | Action |
|---|---|
| the control (unmodified generator at the golden's last regeneration) does not reproduce the committed golden | stop: the generation environment drifted; no regeneration until it does |
| a rerun of the regenerated golden is not byte-identical | stop: nondeterminism in the generator |
| the two-reset route case fails G3's direct assertion | escalate as class (c): its own enumeration, a register entry, a PLAN §7 amendment, a flag to the operator (U12's critical path) |
| an `update_chunk_method` residue remains under the route's arguments | the route family decides: if the matching route case is equal or (b), the helper case is a declared `lab_output` of the port boundary (R9); class (c) only when the route family differs |
| a `get_parser_config` count or argument difference (a pure call) with equal effects | a declared `lab_output` under its register id (the F1 case) |
| a route case whose effectful calls differ from Go's beyond the measured shape (G5, G8) | enumerate it: equal effects → a declared `lab_output` deviation under its register id; different effects → class (c) as above. No recorder rule for it |
| a family other than the document PATCH, `update_chunk_method`, the vision guard and the vision decision differs | stop: a re-anchor is unfaithful |

## 4. Pins (one per PLAN §4 U7 cell; written first; each mutation-checked)

N = 23 route cells (B1-B23) and 10 golden cells (G1-G10); decoys M = 3: a non-V7 vision key, an inert off/off change, another dataset's legacy points.

| # | Cell | Tier |
|---|---|---|
| B1 | each V7 input on 0 current points bumps (enable on→off and off→on, model, quantization, sparse mode, sparse model, stages 2→3 and 3→2): `vision_generation` + 1, `settings_generation` + 1, record nil | unit (SQLite) |
| B2 | step 0 (`vision_topk`, `vision_adaptive_scope`, F13 rewrite): zero store requests, `vision_generation` unchanged, `settings_generation` + 1, record kept | unit |
| B3 | 0 current + legacy points: model refused (text carries the legacy count), S2 refused | unit |
| B4 | 0 current + legacy points: quantization, stages and enable bump, and a sparse change from old mode `off` bumps (PLAN §4 "any other V7 change bumps", sol F4) | unit |
| B5 | with points, model refused on the full id (`m@a@P` → `m@b@P2`), at chunk count 0 (point rule, commit 2) and > 0 (`PlanVisionGuard`, U7-G) | unit + forksettings |
| B6 | with points, S2 refused (`sentence_transformers` → `off`, and a model-id change); exact text with the tuple repr | unit |
| B7 | with points, sparse off→on: in place, record written | unit |
| B8 | stage raise refused whatever the schema: 3 with points → 2 (in place) → 3 (refused); plain 2→3 with points; 0 points bumps | unit |
| B9 | counts: current unfiltered, legacy with `kb_id`; another dataset's legacy points do not count | unit (wire) + B18 |
| B10 | inert: vision off before and after with a quantization or stages change → no read, no bump; off/off with a model change → read; bump at 0, refused with points | unit |
| B11 | in place with points writes the record = `VisionAdmission(next)`'s settings | unit |
| B12 | lost compare-and-set (hook between plan and second pass moves `vision_generation`) → `refusalVisionConcurrent`; config, record, `settings_generation` unchanged; variant B12b: an **in-place** plan with a moved generation, where the locked-generation compare is the only guard | unit |
| B13 | no store write before the commit: real `*qdrant.Client` on `httptest` through `forkVisionStoreOf`; across a bump, an in-place quantization change and a refusal, only `POST …/points/count` | unit |
| B14 | active run refused, before the lock and when created while waiting (existing rows) | unit |
| B15 | invariant under failure: a bump whose propagation fails leaves both generations unchanged | unit |
| B16 | count error and timeout: prod's texts, nothing saved; the two counts run concurrently (a fake store whose counts each wait for the other to start answers within the deadline) | unit |
| B17 | `CountVisionPoints` wire: bodies; 404 → 0; 500 → error; no `count` → error; non-vision name, legacy without dataset id, per-dataset with one → error, no request | unit (qdrant) |
| B18 | on `qdrant-go`: absent → 0; legacy collection with two datasets' points → the filtered count of one | integration |
| B19 | `BumpVisionGeneration` with a stale `from` returns false and changes nothing (SQLite); DryRun: `BumpVisionGeneration` renders exactly the compare-and-set, string-bound id, no `update_time` | unit (dao) |
| B20 | on `qdrant-go` through the route: empty g0 + quantization change → row at 1, g0 still present, no g1 created; with a point → S2 refused, and a quantization change leaves the collection config untouched (U8 inverts) | integration |
| B21 | dataset at 17: the plan counts `…_g17_vision`; g0 and g3 collections with points do not refuse the bump (replaces U6 E18) | unit |
| B22 | re-plan covers the old side (stored sparse mode changes between plan and second pass → `refusalVisionConcurrent`); the migrate backfill's default completion leaves `VisionSchemaInputsOf` unchanged for absent vision keys | unit |
| B23 | `VisionChangeDecision` table transcribed from the vendored `_vision_change_decision` (`dataset_api_service.py:423-452`): each rule in prod's order, the inert cells, the stage raise with points refused (the lab deviation) | unit (forksettings), commit 2 |

U7-G cells (§1 R9; run with `gen.sh` on `git archive` copies):

| # | Cell | Check |
|---|---|---|
| G1 | control: the unmodified generator at the golden's last regeneration reproduces the committed golden byte for byte | `cmp` |
| G2 | the regenerated golden is reproducible: a rerun is byte-identical | sha256 |
| G3 | the two-reset route case (same method plus a config reset) exists, and is asserted directly: the first reset carries no write, the write follows the last successful reset, `stored_after` as prod's (sol F6: `check_b.py` only sees committed cases) | sidecar test + G7 |
| G4 | the `update_chunk_method` helper cases use the route's argument forms; `deferred_defaults=None`; the 2 known residues are declared `lab_output` of the port boundary (R9, sol r2 F2), any other residue is handled by §3 | G5, the case inputs |
| G5 | a full per-case listing with call arguments (not `diff_cases.py`, which prints 3 cases per family and stops at a call-name mismatch; sol r2 F7) of the regenerated golden against the committed one: the RC-120 cases equal their former `lab_output`; the remaining route and helper differences only the `get_parser_config` position, or enumerated; vision guard exactly 1 non-(b), the RC-332 flip; the 17 store cases reported missing and the `_vision_change_decision` cases reported new; every other family equal | script output in the implementation record |
| G6 | the reset stub's write record and applied write bite | mutants below |
| G7 | `TestGoldenCases` green both ways on the regenerated golden, with the plan-time `get_parser_config` record, `runVisionDecision` and the route-argument `runUpdateChunkMethod` | `--test ./internal/forksettings/...` |
| G8 | the probe of sol F3 item 4 (stored `{}`, a method switch with `parser_config: {}`) is a generator case; Go's records against prod's are enumerated (§3) | G7 + the implementation record |
| G9 | the calls comparator: a moved `get_parser_config` compares equal; a swapped reset and write, a missing `get_parser_config`, a duplicate of an identical `get_parser_config` record (multiset, not set; sol r2 F8), and a changed `get_parser_config` argument compare unequal | unit (forksettings) |
| G10 | the sidecar's own assertions migrated with their intent (sol F7): the declared deviation set (`test_fork_settings_golden.py:129-139`) becomes the measured set (RC-120 gone, the stage-rule deviation, any G8 entry); the refused `update_chunk_method` journal (`:251-252`) becomes `get_parser_config`, then the refused reset; the `_vision_change_decision` case names equal the fixed list of R9; the anchor-mutation test (`:399-405`) expects the re-anchored diagnostic | `test_fork_settings_golden` |

| Mutant | Killed by |
|---|---|
| bump without `state.Generation++`, or the fence write in another transaction | B1, B15 |
| the bump keeps the record | B1 |
| step 0 makes a count | B2, B10 |
| the inert rule ignores the model | B10 |
| model or S2 rule counts `current` only | B3 |
| the bump rule uses `current + legacy` | B4 |
| model compare strips the provider (either site) | B5 |
| S2 refuses when the old mode is `off` | B7 |
| S2 text without the tuple repr | B6 |
| the stage rule consults a schema flag or is skipped | B8 |
| legacy count unfiltered / current count filtered | B9, B18 |
| in place does not write the record | B11 |
| compare-and-set without the `vision_generation = ?` predicate | B19 |
| `RowsAffected` unchecked in the DAO | B19 (stale `from`); at the route it is equivalent under the row lock (the locked compare precedes it), declared |
| the locked-generation compare removed | B12b |
| the counts run sequentially | B16 |
| a `DELETE` or `PATCH` before the commit | B13 |
| the under-lock V22-8 check removed | B14 |
| a count error read as 0 / a 500 read as 0 | B16 / B17 |
| the name built at generation 0 | B21 |
| `equal` ignores the old inputs | B22 |
| `Update` instead of `UpdateColumn` | B19 |
| `VisionChangeDecision` checks the stage raise before `current == 0` (prod's steps 4 and 5 swapped) | B23, G7 |
| the reset stub drops its applied write (scratch: 24 `stored_after` diffs) | G6 |
| the reset stub stops recording the write call (the 21 RC-120 cases differ) | G6 |
| the runner records `get_parser_config` at the write again (the refused-reset helper case differs) | G7 |
| the comparator relaxes every call's order | G9 |
| `PlanVisionGuard` strips the provider again | G7 (the flipped guard case), B5 |

## 5. Done criteria

- Three commits, in this order, each with its own gate:
  1. **C1 re-pin:** `ROUTE_FUNCTIONS["update_document"]` → `ae97ba30765f26ed609baab72ff3a29b2d7c085d0e5f8474f707e61613204858`.
     Gate: `test_canonical_validate` 31 OK in the lab image on a `git archive` copy.
  2. **The route work** (§1 R1-R8, R9 except the golden). `PlanVisionStoreSteps`, `VisionStorePlan`,
     `stripProvider`, `runVisionStore` and the provider-stripping `PlanVisionGuard` stay (C2); the ports text of
     `portedPieces["_apply_vision_store_changes"]` (`golden_test.go:46`, not its key or sha) drops the deleted names
     (sol F2). Gate: the
     package-scoped `--test` runs below green, the committed golden included; B1-B23 except B5's `PlanVisionGuard`
     half.
  3. **U7-G** (R9's golden bullet). Gate: G1-G10, B5's second half, and the sidecar `test_fork_settings_golden` green.
  Commits 2 and 3 are not deployable apart; U7 deploys with U8 (D4).
- Every cell pinned and its mutant killed; the table in the implementation record.
- `docker/go-lab-test.sh` green for `./internal/engine/qdrant/... ./internal/forksettings/... ./internal/service/dataset/...
  ./internal/dao/...`, then `./internal/...` with no failure against the tip's baseline.
- B18 and B20 on `qdrant-go` by container network, never `localhost:6333`.
- `grep` finds no `runForkVisionSteps`, `DeleteSparseVectorsByDataset` or `VisionCollectionState` in `internal/` after
  commit 2, and no `PlanVisionStoreSteps` or `stripProvider` after U7-G.
- U2's `"_vision"` grep pin; the all-tags compile check (RC-497 known); the `build-u2adm/bin-prc267` build links.
- Sidecar: `test_canonical_validate` green from commit 1; `test_fork_settings_golden` green from U7-G; the
  `test_canonical_plan` RC-357 row stays for U8. The generator runs only on `git archive` copies (`gen.sh`), never on
  the live-mounted checkout.
- On close: C3-C7 depart from the PLAN text; record them as a PLAN §7 amendment, as U3 did. The register entry of
  §2 C2 goes in the lab's batch, with the ids the U7-G `lab_output` declarations name (G8, the F1 case, the empty
  carry if Go differs, the helper port-boundary cases).

## 6. Review

- **This design:** one sol pass (`TIER: regular`) on R2's order against `dataset_api_service.py:423-495`; R3's
  second pass and the invariant; the per-commit state (§5: what stays until U7-G, and that commit 2 is green with the
  committed golden); R9's golden bullet and recorder shape against `golden_test.go:362-415` and
  `forksettings/document.go:546-625`; the pins B1-B23 and G1-G10 against §4 of PLAN. C1/C2's evidence is ruled and out
  of scope. Findings to `u7_sol_r1_findings.md`.
- **The diff:** sol (`u7_diff_sol_r1.md`), then the astra pass of PLAN §6 on U7: the count-to-commit window under the
  tenant lock, the W4 row of §3, the fence relation of R5.

## 7. Review record and remaining risk (sol r1 + r2, closed at two rounds)

- r1 (`u7_sol_r1_findings.md`): F1-F7 applied in r1c; F3 settled by measurement (`u7_c2_discriminator/shape_b_*`).
- r2 (`u7_sol_r2_findings.md`): SHIP-WITH-FIXES; F1-F10 applied in r1d as text and cell changes, verified against
  `restful_apis/document_api.py:346-380`, `document_api_service.py:119-143`, `dataset_api_service.py:445-452`.
- Remaining risk, binding on the implementer and the diff review:
  - Regression class (introduced by this design, caught by its gates): the U7-G fixtures (F1, F2, F3, F4, F6
    fixes) are text only, not yet run; each fails G7, G3 or G10 visibly if wrong. The empty-carry condition (F5)
    changes the measured shape for an empty carry only; G5 re-measures.
  - Pre-existing: F9 (`DefaultsFor: ""`); G8's no-op write record; Go's config write after `BeforeWrites` on a
    partial failure (§2 C2, register entry pending).
  - Not verified by a run: Go's journal for G8 and the F1 case (read from code by sol); they become declared cases
    at U7-G.
