# P-RC267 U4 design: the boundary slots (2026-12-06, r2: sol r1 F1-F10 applied, `u4_sol_r1_findings.md`)

This design implements PLAN.md (r3c, operator-approved 2026-12-05) §2 D3, §3 row U4, §4 row U4, and the U3
amendment in PLAN §7 (C1, C4, G1). It was written at `prc267/go` `877b2617d` (U1-U3) on the trial vendor of §1.

## 0. Impact (CodeGraph `impact`, 2026-12-06, plus grep for the Python side)

| Symbol | Affected | Notes |
|---|---|---|
| `forkTask` (`forkrun/runner.go:1127`) | 17 | `canonicalRange` (parse request), `checkAdmission` (size estimate), `run`, `PrepareEnrich` (`enrich.go:186`); tests in figure, extras, admission entries |
| `planRequest` (`runner.go:1118`) | 10 | `run`, `queueSource` (backfill, `enrichment.go`); `admission_entries_test.go` `planInputs`, `supervisor_test.go`, `plan_manual_test.go` |
| `visioncanonical.PlanRequest` | 134 | through the `Sidecar` interface; `CallPlan`'s validation (`plan.go:145`) |
| `visioncanonical.Scope` | — | **shared by plan, index, enrich and the parse request**; every Python reader checks it as the closed set `tenant_id, kb_id, doc_id, generation` (`canonical_plan.py:63`, `canonical_index.py:233`, `canonical_enrich.py:284`). `Scope.Generation` is the *parse* generation (the pipeline log id). U4 does not touch `Scope` (§2 D-U4-2) |
| `VisualGraphScope` / `visualGraphRequest` / `validVisualGraphRequest` | 10 / 5 / 5 | vg only; `visualgraph_test.go` (`validVGRequest`, `TestVisualGraphWireFieldsMatchTheSidecar`) |
| `FrameKB` (`route/frame.go:96`) / `frameKB` (`datasets.go:55`) | 37 / 5 | query (`route.retrieve`), probe, chat (`service/chat_fork.go:150` `forkTurn`), answer (`forkanswer/contract.go`); `route/golden_test.go` `assertFrame` |
| `validEnrichRequest` | 5 | enrich only |
| `route.Knowledgebase` (`route/store.go:17`) | — | `frameKB`'s input. U4 adds the field; U5 adds the column to the SELECTs (PLAN U5, sol r1 P7) |

## 1. The trial vendor (first step; local, uncommitted, never staged)

### 1.1 Width

- **Set:** the re-vendor delta (`revendor_enum_20261205/split_all.txt`, 165 paths) minus component P (the first 17
  lines of `split_r1min.txt`), at the plan's pin `55f918263`: 148 paths.
- **Why this set:**
  - Component P shares no file with the rest of the delta (`revendor_enum` §2), so leaving it at lab bytes is
    coherent, and R1's files stay out (operator 2026-12-05: U0 does not absorb R1).
  - A held-only trial (`split_held.txt`, 74 paths) was dry-run first. It needed RC-442's `lock_lease.py` and
    `cancel_flag_keeper.py` for closure. It also left 17 commits half-landed: RC-461/462, RC-443, RC-442, inv
    301/302/303, RC-410 and the file commits. Each touches a held file and a non-held one, and the static closure
    does not see method-call coupling (RC-443's `raise_errors`).
  - With every non-P file at the pin, no commit lands half. RC-410's `chunk_service.py` and `sections.py` land whole,
    so the RC-410 hunks inside `task_executor.py`/`vision_rag.py` have their callees.
  - **Correction (sol r1 F9):** so R1 is not wholly out. RC-410 (an R1 item: `chunk_service.py`, `sections.py`,
    `test_rc410_chunk_order.py`) lands in the trial; only component P (parsers) stays at lab bytes. U4's slots do not
    depend on it (the held `rag/nlp/__init__.py` differs from the pin only in parser helpers). When U0 lands on top of
    R1, the trial is rebuilt from the then-current manifest.
- **Exclusions** (`u4_trial_vendor/exclude.txt`):
  - the two known closure false positives: `test_rc267_u8_settle_gate.py` and `test_rc267_vision_collection_names.py`
    (`revendor_enum` §3 R2, sol r2 F6);
  - `task_executor.py`, which takes its merge by hand (below), because the tool's retire of it trips the known
    `chunk_builder.py` refusal.
- **Pin, not prod HEAD:** PLAN D5, the golden's manifest entry and every PLAN slot row bind to `55f918263`. Prod has
  moved since (`780a01f89`); U0 re-checks the slot rows against the commit actually vendored (PLAN U0 exit check).

### 1.2 Lab changes in the set (8): three-way merge, every conflict to the fork side

Base: the lab entry's `fork_sha256` blob. Ours: the lab bytes. Theirs: the fork blob at the pin.

| File | Conflicts | Result | Why the fork side |
|---|---|---|---|
| `rag/utils/vision_rag.py` | 1 | **retires** (merge = fork blob) | RC-357 adds `vision_quantization` to the lab's RC-269 `VISION_DATASET_DEFAULTED_KEYS`; the lab's RC-247 hunks are in the fork blob |
| `api/db/services/dialog_service.py` | 0 | **retires** | the fork carries the lab's RC-139 line (`revendor_enum` §3 R2) |
| `test/.../test_dialog_service_final_answer.py` | 1 | **retires** | docstring wording only |
| `api/apps/services/dataset_api_service.py` | 5 | lab change re-recorded (25 lab-only diff lines remain) | the 5 conflicts are the lab's RC-247 empty-collection drop and stage reset, which prod's RC-267 step 4 replaces by the bump; Go owns that route in the lab (D1) |
| `rag/llm/cv_model.py` | 0 | re-recorded (18 lines) | clean |
| `rag/svr/task_executor.py` | 0 | re-recorded (105 lines) | clean; keeps `merge_vision_indexes_parser_config` (`chunk_builder.py`'s import) |
| `rag/svr/task_executor_refactor/task_handler.py` | 0 | re-recorded (4 lines) | clean |
| `test/unit_test/rag/svr/test_task_executor.py` | 0 | re-recorded (291 lines) | clean |

### 1.3 Recipe and checks

- `u4_trial_vendor/recipe.py` (committed; `paths.txt` and `exclude.txt` beside it) rebuilds the trial from the
  committed manifest: `vendor_tool.update` on 145 paths with 7 retires, then the 5 merged files written and recorded
  with `vendor_tool.record_lab_changes`. It refuses a tree that is already applied.
- **Applied 2026-12-06 in the prc267 worktree only:**
  - update: 88 updated, 49 new, 7 retired, closure introduced `[]`;
  - `verify`: 1436 files, `verified=true` (the 2 recorded `missing_local_imports` only);
  - `provenance --source ragflow_p1`: 1436 checked, 14 lab changes, 146 entries at the pin;
  - the main checkout's `vision_sidecar` is unchanged (`git status` empty).
- **Never staged:** `vision_sidecar/manifest.json` and `vision_sidecar/vendor/**` stay out of every U4 commit; each
  commit stages explicit paths, and `git diff --cached --name-only` is checked for `vendor/` and `manifest.json`.

### 1.4 Trial baseline (sidecar suites, before any U4 code)

All 47 `vision_sidecar/test_*.py` modules, one process each, in the lab image (README "Lab-runtime test suite"):
the main checkout (pre-trial; its `vision_sidecar` equals `prc267/go`'s committed one) against the prc267 worktree
with the trial (`-v $PWD/vision_sidecar:/sidecar:ro`).

Every trial-only failure is classed as either (a) a U4 slot (§2) or (b) a trial or R2 matter outside U4, which is
recorded and not fixed here. Runs of 2026-12-06 (logs in the session scratchpad, `suite_{base,trialp}/`, not kept):

- **Base:** 46 of 47 modules rc=0. `test_q1e_window` fails (3 `ProbesScriptTests` cells, environment: lab
  addresses and the stand-in kill). It fails identically on the trial, so it is pre-existing and not counted.
- **Trial:** 33 rc=0; 14 trial-only failures.

| Module | Signature on the trial | Class |
|---|---|---|
| `test_canonical_admit` | `test_verdicts_equal_plan_modes`: `SideEffectDenied` at vendored `task_service.py:807` `get_vision_state` | (a) S-PLAN, D-U4-2 |
| `test_canonical_plan` | 144 errors, all `SideEffectDenied` at `task_service.py:807` `get_vision_state`; `test_cli_isolated_round_trip` (`canonical: side_effect_denied`) | (a) S-PLAN, D-U4-2 |
| | `test_effective_config_mirrors_the_datasets_defaulted_keys`: `VISION_DATASET_DEFAULTED_KEYS` gains `vision_quantization`; `test_enrichment_golden_sources_are_the_vendored_files`: the `vision_rag.py` digest | (b) RC-357 (U8) and the R2 re-pin (U0) |
| `test_canonical_index_vision` | 4 FAIL + 1 ERROR: `task 'task' carries no vision_generation stamp` (`task_vision_generation`) | (a) S-IDX, D-U4-1 |
| `test_canonical_enrich` | `setUpClass` ×3: `a per-dataset vision collection name needs the dataset's vision generation` | (a) S-ENR, D-U4-1/D-U4-4 |
| `test_canonical_vg` | `test_a_fork_exception_is_status_error_with_its_text`: `SideEffectDenied` | (a) S-VG, D-U4-3 |
| `test_canonical_query` | vision cases answer `boundary: side_effect_denied`; vg0-vg2, stage-three, primary-key cells; the swallow-site refusal test (`KeyError: 'refused'`, `test_canonical_query.py:1262,1273`) | (a) S-QRY, D-U4-5; except `test_backend_failure_at_a_swallow_site_stays_fork_behaviour`, ruled (b) after U4: RC-464's strict `search` existence check, owned by U0 (`u4_implementation.md` §8) |
| `test_canonical_probe` | the three vision `test_b_w4_w5` cases and `test_f` (generator) answer `side_effect_denied` | (a) S-PRB, D-U4-5 |
| `test_retrieval_goldens` | `Vision late-interaction branch failed: KnowledgebaseService.get_vision_generations` | (a) §3 fixture (`gen_retrieval_goldens.py`) |
| `test_canonical_answer` | `RouteCopyDriftTests`: the copied route functions changed at the pin (`session_completion` vs `_sanitize_json_floats`) | (b) R2 re-pin of the reviewed route copy (U0) |
| `test_canonical_validate` | `route_drift` at `check_routes`; 22 errors follow from the worker refusing at start (`EOFError`) | (b) the dataset route, Go-owned (PLAN D1; U7/U8) |
| `test_fork_settings_golden` | the source digests; `_vision_schema_settings` is gone at the pin (§3, sol r1 F7) | (b) U7/U8 |
| `test_fork_embedding_check` | the golden's source digest | (b) R2 re-pin (U0) |
| `test_q1e_prod` | `llm_service.py:416` no longer holds the asserted text | (b) R2 re-pin (U0) |
| `test_vendor` | the recorded per-file commits, lab changes and closure residue differ | (b) expected of any re-vendor; recorded by the R2 vendor commit (U0) |

Done criterion (§6): after U4 every class-(a) row passes and no other module turns red; the class-(b) rows stay
as listed. Where a module has both classes (`test_canonical_plan`), only its class-(b) cells may still fail.

## 2. Slots (D3, re-checked against the vendored bytes)

**Where the vendored step 4 reads a generation, and which canonical mode reaches it** (enclosing function in the
vendor, then the lab entry point that calls it):

| Vendored read | Function | Lab mode reaching it | Slot |
|---|---|---|---|
| `task_vision_generation(task)` `task_executor.py:1769,1869,1899,1909` | `_encode_vision_units`, `run_vision_sidecar` | index (`canonical_index.py:954`) | S-IDX |
| `cleanup_partial_document_index(..., *, vision_generation)` `:550` | replaced by `keep_partial_index` (`canonical_index.py:533`) | index | S-IDX (signature) |
| `task_vision_generation(ctx.raw_task)` `task_handler.py:766`; `artifact_enrichment.py:1778` | `_run_artifact_enrichment`, `build_and_index_vision_groups` (the vision GROUP write) | enrich (`canonical_enrich.py:992`) | S-ENR |
| `vision_stamp` → `probe_group_gc_indexes(..., vision_generation=)` `task_handler.py:920`; `artifact_enrichment.py:1876-1877` (U0 vendor, inv 318) | the remint GC's strict probe, before the first GROUP delete: `{name: exists}` for the text index and `…_gN_vision`. A `False` for the vision name skips the vision GC without an error | enrich | S-ENR |
| `vision_stamp` → `gc_stale_group_points(..., vision_generation=, present=gc_present)` `task_handler.py:921-923`; `artifact_enrichment.py:1917` (U0 vendor) | the remint GC (sol r1 F3); `present` is the probe's map, also passed to `gc_stale_member_stamps` (`task_handler.py:930`) | enrich | S-ENR |
| `KnowledgebaseService.get_vision_generation` `task_handler.py:769` (`vision_generation_check`) | `_run_artifact_enrichment` | enrich | S-ENR adapter |
| `KnowledgebaseService.get_vision_state` `task_service.py:807` | `_queue_tasks` | plan (`canonical_plan.py` `Knowledgebases(Closed)`) | S-PLAN |
| `KnowledgebaseService.get_vision_generation` `visual_graph.py:1924` | `_load_vision_points` | vg | S-VG |
| `KnowledgebaseService.get_vision_generations` `search.py:294` | `_vision_collection_names` | query, probe, answer | S-Q adapter |
| `_vision_collection_names` through `dialog_service.py:2065,2399` → `vision_pipeline.py:3040,5748` (`_hydrate_group_members`, `_fetch_page_frames`) | answer (sol r1 F4) | answer | S-Q adapter (the same class-level patch) |
| `kb.vision_generation` through `get_by_ids` `search.py:1314` | `annotate_group_displays` | query, probe, answer | S-Q frame field |

**Not reached by a lab mode** (no canonical entry point calls them; Go owns the route or it is an operator script):
`do_handle_task:3609`; `restitch_group_displays` (`artifact_enrichment.py:1550`, operator scripts only);
`document_service.py` (`sync_vision_points_to_chunk`, `delete_chunk_images`, `_purge_document_chunks`, the
RAPTOR/GraphRAG queue functions); `task_service.queue_dataflow:1038`; `knowledgebase_service.current_vision_collections`;
`storage_artifact_gc`; the RESTful APIs, `canvas_app.py` and `agent_api.py`; also (sol r1 F8) `receive_generation_fence`,
`get_task`'s KB-join rows, `_sync_progress`, `_settle_done_gate`, `_maybe_queue_artifact_enrichment`,
`vision_quantization_converge` and the REST services (`restitch_group_displays` is driven by prod's
`scripts/restitch_group_displays.py:48`). Go's twins are U6, U7 and U9.

**G1 (abstain) re-checked:** the export (`load_ordered_chunks_for_enrichment`, `abstain_candidates_for_labelling`)
and the A/B (`adjudicate_decisions_for_eval`) reach 37 functions of `artifact_enrichment.py` at the pin (same-module
call closure, AST). None names `vision_index_name`, `get_vision_generation`, `task_vision_generation` or
`vision_generation`. The cross-module callees (`artifact_gold_service`, `element_grouping`, `abstain_eval_service`)
have no generation read either (sol r1 F10, grep). **No abstain slot.** U3's Go side (P15) stands.

### D-U4-1. `forkTask` carries `vision_generation` on every output (C4)

- **Decision:** the key goes on every `forkTask` output, not only on the index and enrich dicts.
  - It mirrors prod: `TaskService.get_task` selects the column for every task (`task_vision_generation`'s docstring).
  - `forkTask` is one function. A per-caller key would need a flag, and `canonicalRange` feeds both parse and the
    vision index.
- **Value:** an explicit `visionGeneration int32` parameter, no default.
  - `run` passes U3's snapshot value (`run`'s `visionGeneration`) at all three of its sites: the index task
    (`runner.go:508`, its own `forkTask` call, sol r1 F5a), `canonicalRange` (`:578`, parse) and `checkAdmission`
    (`:552`).
  - `PrepareEnrich` passes `v.VisionGeneration`, the verdict's (U3 D2: no read of its own).
  - The KB-field rule of U3 §1 holds: no `forkTask` caller reads `entity.Knowledgebase.VisionGeneration`.
- **Readers (open-set check, binding from C4):**
  - parse: `canonical.py` `read_request` (`:140-185`, read in full 2026-12-06): named keys only (scope equality, the
    parse `generation`, name/size, `id`, configs, language, location, pagerank, parser/page checks), no closed-set
    check on the task; extra keys pass;
  - index: `canonical_index.py:236-249` (scope equality, `id`; extra keys pass);
  - enrich: `canonical_enrich.py:286-300` (scope equality, the parse `generation`, `id`, configs, language, name;
    extra keys pass);
  - admit: takes no task dict (`AdmitRequest` has an `AdmitScope` only); recorded, not pinned.
- **Sidecar refusal by name (index, enrich):** `read_index_request` and `read_enrich_request` refuse a task dict
  whose `vision_generation` is absent, a bool, not an int, or outside `0..2147483647`, with
  `BoundaryError("task_vision_generation")`. That is before any side effect, where the vendored
  `task_vision_generation` would raise only mid-run. Parse does not read it and does not check it.
- **Goldens re-recorded once** (`FORKRUN_UPDATE_GOLDEN=1`): `go_vision_index_request.json`,
  `go_toc_index_request.json`, `go_parse_request_image.json`, `go_parse_request_extras.json`, and the enrich goldens
  that carry a `task` (`go_enrich_request_*.json`). Each golden's case is at a gN with N≠0, so a dropped value cannot
  pass as 0.

### D-U4-2. Plan: a top-level `vision_generation`, not a `Scope` field (C1)

- **Decision:** `PlanRequest` gains `VisionGeneration int32 \`json:"vision_generation"\``, and `REQUEST_FIELDS` in
  `canonical_plan.py` gains `"vision_generation"`.
  - PLAN D3 says "plan `REQUEST_FIELDS`/`scope`". `Scope` is shared with index, enrich and parse, whose readers check
    it as a closed four-field set, so a `Scope` field would break three other modes (or need three more slots).
  - The top-level field is local to plan.
- **Values:** `run` sends the snapshot's value. The backfill (`queueSource`, `enrichment.go:942-943`) sends the one
  its `ProfileSnapshot` read gave (U3 R2), the same value it writes into the verdict.
- **Go validation:** `CallPlan` refuses a negative value (`ErrRequest`).
- **Sidecar:**
  - `read_plan_request` checks a non-bool int in `0..2147483647`; otherwise `BoundaryError("vision_generation")`.
  - `Knowledgebases(Closed)` gains `get_vision_state(kb_id)`: for the scope's `kb_id` it returns
    `(deepcopy(kb_parser_config), request["vision_generation"])`; any other id raises `SideEffectDenied("kb_scope")`.
  - `get_kb` (the `get_by_id` adapter) is deleted: at the pin `task_service.py` calls `KnowledgebaseService` only
    through `get_vision_state` (`:807`) and `get_vision_generation` (`queue_dataflow:1038`, not reached), so the
    Closed class refuses any other call anyway (AGENTS.md: no dead code).
- **No return path** (D3): Go stamps its ledger rows with the value it sent (U3). The result copies only
  `from_page`/`to_page`/`digest` out of each inserted row (`canonical_plan.py:293-299`), so the key does not reach
  Go's validation.
- **One added check:** `plan_record` also refuses an inserted row whose `vision_generation` differs from the
  request's (`BoundaryError("plan_record")`). The fork stamps every row from `get_vision_state`, so a mismatch means
  the adapter was bypassed.

### D-U4-3. Visual graph: the scope gains `vision_generation`

- **Decision:** `VisualGraphScope` gains `VisionGeneration int32 \`json:"vision_generation"\``, filled from
  `VisualGraphInput.VisionGeneration` (U3 R3). `canonical_vg.py` reads the scope as
  `("tenant_id", "kb_id", "vision_generation")`. The two ids stay `identifier`s; the generation is checked as in
  D-U4-2.
  - `VisualGraphScope` is vg's own type, so the scope is the natural place. PLAN D3 names it.
- **Adapter:** `KnowledgebaseService.get_vision_generation(kb_id)` is patched on the class (`visual_graph.py`
  imports the service inside `_load_vision_points`). For the scope's `kb_id` it returns the scope's value; any other
  id raises `SideEffectDenied("dataset_scope")`, as `dataset_lookup` does.
- `validVisualGraphRequest` refuses a negative value.

### D-U4-4. Enrich: the task dict's value answers the live re-check

- **Decision:** no new scope field.
  - The task dict carries the verdict's value (D-U4-1).
  - The adapter `KnowledgebaseService.get_vision_generation(kb_id)` for the scope's `kb_id` returns
    `task["vision_generation"]`; any other id raises `SideEffectDenied("kb_scope")`.
  - This is PLAN D3's stated reduction: the fork's `vision_generation_check` then always passes inside the child.
    The real re-check is Go's fence under the tenant lock (D1), and the gateway refuses a write to any other
    generation's name (U3 P13).
  - PLAN D3 mentions "a scope field for the live re-check". It is dropped: the field would carry the same value
    from the same verdict, and a second carrier is a second thing to keep equal.
- **Placement:** the adapter is installed in `EnrichRun.install` with the other service overrides (`:882-893`).
  `run.install` runs before the `vlm_dry_run` branch (`:975-990`), so a dry run gets it too (sol r1 F5b). That is
  harmless: the dry run never reaches `vision_generation_check`, and the adapter answers only the scope's dataset.

### D-U4-5. Query, probe and answer: `KB_FIELDS` and `get_vision_generations`

- **Go:** `route.Knowledgebase` gains `VisionGeneration int32`; `FrameKB` gains `VisionGeneration int32
  \`json:"vision_generation"\``; `frameKB` copies it. **U5** adds the column to the SELECTs (`route/store.go:104`, the
  chat path) and fills `forkquery.Dataset`. Until U5 lands the frame carries 0. No deploy separates them (D4), and
  U12 needs U0-U10.
- **Sidecar:**
  - `KB_FIELDS` gains `"vision_generation"`. The frame row check refuses a value that is not a non-bool int in
    range, with `BoundaryError` naming the field. The row is handed to the fork as today, so
    `annotate_group_displays`' `int(kb.vision_generation)` reads it.
  - `install_kb_adapters` gains `get_vision_generations(kb_ids)` with prod's contract
    (`knowledgebase_service.py:495-500`, neon r3 F5): empty ids are dropped, ids absent from the frame are omitted
    (no raise), and no ids gives `{}`. The result is `{id: int(row.vision_generation)}` for frame rows. Answer and
    probe share it through `install_kb_adapters`.
- **Fixtures:** every frame fixture with `kbs` rows gains the key (§3).

## 3. Lab-owned Python name sites and fixtures (PLAN U4 list, re-checked)

- **Direct codec call:** `test_canonical_enrich.py:1209` `vision_index_name("tenant", "kb")`. After the trial it
  raises (golden R1); it passes the enrich task's generation.
- **Literal collection names and frame rows** (grep for `_vision"`/`"pagerank"` in `vision_sidecar/testdata` and
  `vision_sidecar/harness`):
  - fixtures: `probe_retrieve_goldens.json`, `probe_frames.json`, `fork_settings_golden.json`,
    `fork_settings_corpus.json`, `enrich_resource_wire.json`, `recorded_requests.json`,
    `rc247_stages3_requests.json`, `vision_qdrant_bodies.json`;
  - harness: `gen_fork_settings_golden.py`, `f_h_acceptance.py`, `gen_retrieval_goldens.py`, `gen_probe_goldens.py`,
    `probe_harness.py`, `q1_fake_gateway.py`, `q1e_driver.py`, `q1e_data_gates.py`, `q1e_prodbug.py`,
    `q1e3_mutation_check.py`.
- **Rule:** a fixture or generator that builds a per-dataset name passes an explicit generation. A fixture whose
  case is about generations carries a gN case with N≠0. A frame fixture gains `vision_generation` on each `kbs` row.
  Goldens are regenerated by their generators, never edited by hand where a generator exists.
- **Added by sol r1 F6 (confirmed):**
  - `figure_verdict_cases.json` and `extras_verdict_cases.json` embed `plan_request` objects fed to
    `read_plan_request` (`test_canonical_plan.py:782`); regenerated by `gen_figure_verdict.py` and
    `gen_extras_verdict.py` with the top-level key;
  - `gen_retrieval_goldens.py` gains a `get_vision_generations` fixture (else that call fails as `Unmapped`).
- **SUSPECTED (sol r1 F6), enumerated by the implementer before coding:** the request and frame builders in the
  plan, vg, query and answer tests and in `w2a_step0`. §1.4 runs before any U4 code, so it cannot show what U4's own
  keys break; this enumeration (each builder → the reader it feeds → the change) is the implementer's first
  deliverable, checked by the lead before code.
- **Not U4 (sol r1 F7):** `harness/gen_fork_settings_golden.py:150-155,341-343` imports `_vision_schema_settings`
  and `_apply_vision_store_changes`, which the trial's `dataset_api_service.py` no longer defines (RC-267's bump
  replaced them). That golden records the settings route, which is U7/U8's (D1, D6). Class (b) in §1.4; U7/U8 own
  the generator.

### D-U4-6. Refusal by name before the closed-set check (sol r1 F1)

- `fields()` (`canonical.py:64-66`) refuses any key-set mismatch with the generic `BoundaryError("envelope_fields")`.
  A missing `vision_generation` in a closed set would therefore not be refused by name, as PLAN §4 U4 requires.
- **Rule:** each reader with a closed set checks `"vision_generation" in <obj>` first and raises
  `BoundaryError("vision_generation")` when it is missing; then `fields()`; then the value check (non-bool int in
  `0..2147483647`, the same code). Sites: `read_plan_request` (top level), `read_vg_request` (scope), the query
  frame row check (`canonical_query.py:344`, shared by probe and answer). The open-set task readers (index, enrich)
  raise `BoundaryError("task_vision_generation")` for absent and bad values alike (D-U4-1).
- Pins assert the exact code, so a reorder that lets `envelope_fields` win fails.

## 4. Failure states

- **Go, a negative value:** `CallPlan` and `CallVisualGraph` refuse with `ErrRequest` before the process (typed
  fields). An `int32` cannot exceed the maximum. `CallEnrich` and the index call send the task as raw JSON
  (`enrich.go:45`, `index.go:94`) and do not decode it; Go adds no check there (sol r1 F2). The value is U3's
  snapshot or verdict, read from a `NOT NULL DEFAULT 0` column, and the sidecar refuses a negative one.
- **Go cannot see "absent"** (sol r1 F2): an unset `int32` serializes as a valid 0. PLAN §4 U4's "absent → refused"
  is therefore a sidecar cell only. On the Go side its substitute is the N≠0 pins with a KB decoy at gM (Q1, Q6,
  Q7, Q9, Q11): a dropped or unset value sends 0 and fails them. Recorded as a deviation from the PLAN cell.
- **Sidecar, a missing, bool, non-int or out-of-range value** in plan (top level), vg (scope), index/enrich (task),
  or a frame row: `BoundaryError` naming the field, before any side effect. No default, no 0.
- **Sidecar adapter asked for another dataset:** `SideEffectDenied` (plan `kb_scope`, vg `dataset_scope`, enrich
  `kb_scope`). `get_vision_generations` omits unknown ids, per prod's contract.
- **Mixed versions** (a new binary against the old sidecar, or the reverse): the closed sets refuse the new or the
  missing key. This is D4's no-mixed-window rule, enforced by the deploy in U12; U4 adds no compatibility path.

## 5. Pins (one per cell, written first, each mutation-checked; the cell × mutant table is recorded)

| # | Cell | Side | Tier |
|---|---|---|---|
| Q1 | `forkTask` output carries `vision_generation` = the parameter at N≠0 with a KB decoy at gM, at every site: the index task (`runner.go:508`), the parse request (`canonicalRange`), the admission estimate (`checkAdmission`, through the size it measures or a spy) and the enrich request (`PrepareEnrich`, the verdict's value) | Go | unit |
| Q2 | the four `forkTask` goldens and the enrich goldens re-recorded at N≠0; each sidecar test that reads one still passes and sees N | both | unit / lab image |
| Q3 | index: a task with the key at N is accepted and `run_vision_sidecar`/`_encode_vision_units` name gN (the gateway write name); absent, bool, string, −1 and 2^31 → `BoundaryError("task_vision_generation")` | sidecar | lab image |
| Q4 | enrich: as Q3 for `read_enrich_request`; `vision_generation_check` sees the task's N; the vision GROUP write (`build_and_index_vision_groups`) and the remint GC (`gc_stale_group_points`) both name `…_gN_vision` (the gateway journal; sol r1 F3); after the U0 rebase, the GC's strict probe (`probe_group_gc_indexes`) names `…_gN_vision` too: the enrich double's `index_exist_strict` journals the name it is asked, and the cell asserts it (mutant: the GC block's `vision_stamp` replaced by another generation for both calls; the probe answers `False`, the vision GC is skipped silently, and the write-side journal alone does not see it. A probe-only mutant is loud: `present[...]` raises `KeyError`); the adapter for another `kb_id` → `SideEffectDenied("kb_scope")` | sidecar | lab image |
| Q5 | parse (`canonical.py`) and enrich/index open sets: a task with the extra key is accepted (C4) | sidecar | lab image |
| Q6 | plan, the run: `planRequest` sends the snapshot's N (KB decoy gM); `CallPlan` refuses −1 | Go | unit |
| Q7 | plan, the backfill: `queueSource` sends the `ProfileSnapshot` N, equal to the verdict's (C1; the U3 pin "a gN backfill sends gN in its plan request") | Go | unit |
| Q8 | plan sidecar: the key present → `_queue_tasks`' rows carry N (the fork's own stamp); absent, bool, −1, 2^31 → refused by name; `get_vision_state` for another kb → `SideEffectDenied`; a row whose stamp differs from the request (adapter mutated to answer N+1) → `plan_record` | sidecar | lab image |
| Q9 | vg: `visualGraphRequest` scope carries `in.VisionGeneration` (N≠0, KB decoy gM); `validVisualGraphRequest` refuses −1; the wire-fields test lists the new scope key | Go | unit |
| Q10 | vg sidecar: present → `_load_vision_points` reads `ragflow_{t}_{kb}_gN_vision`; absent or bad → refused; another kb → `SideEffectDenied` | sidecar | lab image |
| Q11 | query frame: `frameKB` copies `VisionGeneration`; the frame golden carries it | Go | unit |
| Q12 | query sidecar: `KB_FIELDS` with the key; absent or bad → refused by name; `_vision_collection_names` names gN per dataset for a two-dataset frame with mixed generations, in query, probe and answer (answer through `_hydrate_group_members`/`_fetch_page_frames`, sol r1 F4) | sidecar | lab image |
| Q13 | `get_vision_generations`: an id absent from the frame is omitted (no raise); an empty id is dropped; no ids → `{}` (sol r2 R2-9; neon r3 F5) | sidecar | lab image |
| Q14 | `annotate_group_displays` reads the frame row's generation (a vision GROUP at gN is found; at gM it is not) | sidecar | lab image |
| Q15 | the cross-boundary golden (`feedback_cross_boundary_golden`): one JSON file of the four new wire shapes (plan top-level, vg scope, task key, frame row) at N≠0, written by Go under the update flag and compared by a Go test; the sidecar test feeds each shape through the **real reader** (`read_plan_request`, `read_vg_request`, `read_index_request`/`read_enrich_request`, the frame check) and asserts N is read, not a byte compare against a literal (sol r1 review Q3) | both | unit / lab image |
| Q16 | G1: no pin; the §2 AST closure is the record | — | — |

## 6. Done criteria

- Every cell is pinned and its mutant killed, with the table recorded in `u4_implementation.md`.
- Go: `bash build.sh --test` over the changed packages, then the full unit set, against the U3 baseline (168 `ok`)
  **with the trial applied** (the route golden test reads `vision_sidecar/manifest.json`, `golden_test.go:727`). The
  all-tags compile shows only RC-497. Observed before any U4 code, with the trial: 168 `ok`, 0 FAIL.
- Sidecar: all 47 modules in the lab image with the trial, against the §1.4 trial baseline. No new failure; each
  class-(a) failure of §1.4 now passes. Class-(b) failures are listed with the reason.
- Offline checks (README): `vendor_tool.py verify` and `lab_imports.py` on the trial; pyright with the lab config on
  the changed sidecar files.
- The LLD 20 build in `build-u2adm/bin-prc267` and every mode's help.
- Commits on `prc267/go`: Go and sidecar slots may be one commit (they are one wire contract). The trial files are
  never staged.

## 7. Review

- One sol pass (`TIER: regular`) on this design, with a narrow brief: D-U4-1..5 against the vendored bytes, the
  open-set claims, the pin cells against §2's table, and the trial width (§1.1).
- The diff: sol (Q-cells, goldens). The astra pass of PLAN §6 is reserved for U7-U9; U4 is a wire contract, but each
  shape is a closed-set field with a refusal, so a standard reviewer is the default (CLAUDE.md reviewer strength).

## 8. Review record

- **sol r1** (gpt-6.2-sol, `u4_sol_r1_findings.md`, on r1 `d14ee68bd`): **APPROVE WITH CHANGES** (the reviewer agent;
  Codex said REVISE, and the agent re-graded three of its five must-fix findings after checking them in code).
  - D-U4-1..5 hold against the trial bytes: the open-set readers, `get_kb` dead at the pin, the plan row stamp
    (`_queue_tasks` stamps every row, `:854-857`), the vg class patch (`visual_graph.py:1922`), and the top-level plan
    field and the dropped enrich scope field as sound readings of PLAN D3/C1.
  - The impact counts match §0. Admit is unaffected (`canonical_admit.py:31-32`, no `queue_tasks`).
  - The lead re-read F1 (`canonical.py:64-66`), F3 (`task_handler.py:918-920`), F5a (`runner.go:508`) and F5b
    (`canonical_enrich.py:975-990`). **All of F1-F10 are applied in r2**, marked "(sol r1 Fn)": D-U4-6 (F1); §4's Go
    deviation record (F2); the §2 rows (F3, F4, F8, F10); Q1/Q4/Q12/Q15 (F3, F4, F5a, review Q3); D-U4-4 placement
    (F5b); §3 (F6, F7); §1.1 (F9).
- **Binding on the implementation (r2's own text is unreviewed):**
  - the builder enumeration of §3 (SUSPECTED sites) is the implementer's first deliverable, checked by the lead
    before code;
  - the diff review (sol) checks D-U4-6's order (name check before `fields()`) and the Go deviation (N≠0 decoy pins).
- **Remaining risk:** none of the findings reverses a decision. Pre-existing and outside U4: the settings-golden
  generator break (F7, U7/U8), and §1.4's class-(b) failures once recorded.
