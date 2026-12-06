# U0-X: the gate of DESIGN §5 (2026-12-06)

"Before" = the main checkout `/home/jo/rf/ragflow_go` at `cf699841a`, whose `vision_sidecar/` and `internal/` equal
`411318905` (`git diff --stat 411318905 HEAD -- vision_sidecar internal` is empty; only `AGENTS.md` is modified, outside
both). "After" = `u0/revendor` at `12169f1a9`. The run scripts, file lists, parsers and per-id outcomes
(`suite_*.json`, `ft_*.json`; the latter cover the batches) are kept in `u0x/` beside this file. The raw logs stayed
in the session scratchpad and are not kept. `CANONICAL.md`'s anchor sweep (`u0x_anchor_sweep.md`) changes line
numbers only, and no test or code reads that file, so the after tree's test bytes are `12169f1a9`'s.

## 0. Expected before the run (written before any result was read)

Classes (DESIGN §5): (a) a U4 slot, cleared by the `prc267/go` rebase; (b) a U0 re-pin that must pass on
`u0/revendor`; (c) U7/U8; (d) unexplained, which stops the gate.

### 0.1 Sidecar suite (from `u4_design.md` §1.4 and `u0p_record.md`)

| Module | Expected after | Class |
|---|---|---|
| `test_canonical_admit` | `test_verdicts_equal_plan_modes`: `SideEffectDenied` at `get_vision_state` | (a) S-PLAN |
| `test_canonical_plan` | 144 errors (`get_vision_state`); `test_cli_isolated_round_trip` | (a) S-PLAN |
| | `test_effective_config_mirrors_the_datasets_defaulted_keys` | (c) RC-357, U8 |
| | `test_enrichment_golden_sources_are_the_vendored_files` | (b) blocked by (a), `u0p_record.md` §4 |
| `test_canonical_index_vision` | 4 FAIL + 1 ERROR, no `vision_generation` stamp | (a) S-IDX |
| `test_canonical_enrich` | `setUpClass` errors (vision generation) | (a) S-ENR |
| `test_canonical_vg` | `test_a_fork_exception_is_status_error_with_its_text` | (a) S-VG |
| `test_canonical_query` | the vision, vg0-vg2, stage-three and primary-key cells; the old RC-464 id on its vision half | (a) S-QRY |
| `test_canonical_probe` | the three vision `test_b_w4_w5` cases and `test_f` | (a) S-PRB |
| `test_retrieval_goldens` | the vision late-interaction branch (`get_vision_generations`) | (a) §3 fixture |
| `test_canonical_validate` | `route_drift`, then errors from the worker refusing at start | (c) U7/U8 |
| `test_fork_settings_golden` | the source digests; `_vision_schema_settings` gone | (c) U7/U8 |
| `test_q1e_window` | the window cells (docker inside the container), on both sides | pre-existing, identical |
| `test_vendor`, `test_fork_embedding_check`, `test_q1e_prod`, `test_canonical_abstain`, `test_canonical_answer` | pass | (b) |
| every other module | the same outcome per id on both sides | — |

### 0.2 forktest (`tests_required`, 649 files; 594 of them exist before)

Missing fixtures (the `.pdf` allowlist rule, `ENUMERATION.md` §1), expected to fail after for that reason only:

- `rag/utils/test_sideways_detector_inv316.py::test_p1_inv316_the_rc417_fixture_stays_upright_in_both_callers`
  (`rag/utils/fixtures/rc408_wraps.pdf`; fails the same way before, R1 §4; the lab module
  `test_rc417_sideways_detector` covers it).
- `rag/svr/test_backfill_turned_at_parse_inv316.py`: `test_p8_inv316_a_page_the_variance_test_turned_gets_no_frame`,
  `test_p9_inv316_a_failed_measurement_refuses_the_page`, `test_p10_inv316_only_the_turned_page_of_a_document_is_refused`,
  `test_p11_inv316_a_failure_closing_the_pdf_refuses_every_page` (the same fixture; the file is new in U0, RC-417's
  backfill pin).
- `deepdoc/parser/test_paddleocr_ppocrv6.py` (unvendored `conf/models/paddleocr.json`; fails the same way before).
- `deepdoc/parser/test_html_parser.py`: reads `internal/parser/parser/testdata/unified_html_cases.json` (a Go-tree path
  of the fork) at import, so it fails collection on both sides. It runs alone so that it does not abort its batch.

Pre-existing on the R1 after-run (R1 §4, the same tree as "before"), expected on both sides: 28 ids, among them
`test_gaussdb_adaptation_points` (3), `test_visual_graph_refresh` (13), `test_metadata_write_path` (3),
`test_visual_graph` (2) and `test_structure_graph_rebuild_visibility` (2). R1 ran the non-deepdoc files in one
process; this run splits them into five, so an order-dependent failure (RC-327) may move between the R1 list and
this one on both sides alike.

### 0.2b Outcome changes predicted by fired register triggers (`u0x_triggers.md`, read before any result)

DESIGN §5's classes (a)-(d) have no row for a change a fired trigger predicts (trigger record F1). This record adds
class **(r)**: an outcome change named, with its cause, in `u0x_triggers.md` before the run. An (r) id that moves
in the other direction, or an unpredicted change, is still (d).

- RC-270: `deepdoc/test_text_provenance.py::test_the_hf_runtime_passes_its_dtype_on_every_device`, pass → fail.
  The re-vendored `docker/jina_runtime/server.py` no longer sets `MODEL_KWARGS` (present before at `:81-89`), and the
  pin still asserts it (`:188-193`).
- RC-189 / RC-378: `api/apps/services/test_update_document_name_only.py`, its two ids, fail → pass (RC-469
  `404f33dd4`).
- Alone runs on both sides (trigger record F3): RC-296 `api/apps/services/test_delete_datasets.py`; RC-95
  `rag/prompts/test_vision_figure_prompt.py`, `rag/prompts/test_generator_message_fit_in.py`,
  `rag/app/test_gaussdb_table_chunk_column_roles.py`.

### 0.3 Go

18 packages that read `vision_sidecar/` files, plus `internal/service` (U0-G): no outcome change; U0-G adds its C1/C2
cells and replaces the Ask cell `cumulative chunks`.

## 1. Run layout

- Sidecar: R1's `run_suite.sh`, modules discovered per side, one process each (README "Lab-runtime test suite").
- forktest: `u0x/forktest_ids.sh` = `harness/forktest.sh` with `-q` replaced by `-v` in the run line (one line, so
  every id prints its outcome, skips included), on both sides. Groups, the same rule on both sides: the deepdoc
  files alone (the `rag/` conftest stubs the PDF parser in a mixed run, R1 §4); the rest in five batches by top
  directory (`agent`, `api`, `common`, `rag`, the remainder). A file that does not collect without lab services
  leaves its batch and runs alone with `--lab-services` (R1's criterion). A flip on an id common to both sides is
  re-run alone on both sides before it is classed (d), since the after batches hold 55 more files.
- Go: `docker/go-lab-test.sh -v` on both trees, under the unit lock.

## 2. Results

### 2.1 Sidecar suite (48 modules each side, per id; `u0x/suite_{before,after}.json`, `u0x/suite_diff.txt`)

The parser (`u0x/parse_suite.py`) takes each id's outcome from its `... <outcome>` line and fails if the ids it
counts differ from `Ran N`. Both sides parse clean. Before: 47 modules exit 0, `test_q1e_window` 19 failures.
After: 36 exit 0. The changes, each checked by its failure text, not only its count:

| Module | Ids changed (before → after) | Signature after | Class |
|---|---|---|---|
| `test_canonical_abstain` | +1 id, ok (U0-P's new cell) | — | (b) passes |
| `test_vendor` | +12 ids, ok (U0-P/U0-T pins) | — | (b) passes |
| `test_canonical_admit` | 1 ok → ERROR | `SideEffectDenied` | (a) S-PLAN |
| `test_canonical_plan` | 31 ok → ERROR (144 subtest errors), 3 ok → FAIL | 144 × `SideEffectDenied`; `canonical: side_effect_denied`; the `vision_rag.py` digest (`'…' != '…'`); `VISION_DATASET_DEFAULTED_KEYS` + `vision_quantization` | (a) S-PLAN; (b) blocked by (a), `u0p_record.md` §4; (c) RC-357/U8 |
| `test_canonical_enrich` | 26 ids vanish (3 × `setUpClass`) | `a per-dataset vision collection name needs the dataset's vision generation` | (a) S-ENR |
| `test_canonical_index_vision` | 4 ok → FAIL, 1 ok → ERROR | all five `task 'task' carries no vision_generation stamp` (the ERROR asserts on the empty output that follows) | (a) S-IDX |
| `test_canonical_vg` | 1 ok → FAIL | `SideEffectDenied` | (a) S-VG |
| `test_canonical_probe` | 2 ok → FAIL (4 subtests) | `boundary: side_effect_denied` on the vision asks | (a) S-PRB |
| `test_canonical_query` | 14 ok → FAIL, 2 ok → ERROR, +1 id ok (U0-P's RC-464 text half) | 13 × `side_effect_denied`; 7 × `KeyError: 'refused'` (swallow sites); `t8_children…` `boundary: kb_field` (the frame's KB row has no `vision_generation`, which U4 adds to `KB_FIELDS`, `u4_implementation.md:54`); `keys_are_read_once` `KeyError: 'ranks'`; `rerank_fallback_on_every_result` `refused` None | (a) S-QRY, and the old RC-464 id on its vision half |
| `test_retrieval_goldens` | 1 ok → FAIL | `Vision late-interaction branch failed: KnowledgebaseService.get_vision_generations` | (a) §3 fixture |
| `test_canonical_validate` | 1 ok → FAIL, 20 ok → ERROR (26 headers with subtests and `tearDownClass`) | `BoundaryError: route_drift` at `check_routes`, then `EOFError`/`BrokenPipeError` from the worker refusing at start | (c) U7/U8 |
| `test_fork_settings_golden` | 1 ok → FAIL (`test_source_digests_equal_the_manifest`), 8 ids vanish | the process ends on `expected one definition of _vision_schema_settings, found 0` | (c) U7/U8 |

- Cross-check against `prc267/go` (`u4_implementation.md` §5 table, the U4 trial vendor): the failure counts
  of admit, enrich, index_vision, vg, probe, retrieval_goldens, plan (3 F, 144 E) and query (15 F, 8 E) equal the
  trial's, and U4 clears each except the class-(b)/(c) cells named above. `test_canonical_validate`: 21 ids
  change, the trial's count was 1 failure and 24 errors (its ids were not kept); here 25 error headers (one is
  `tearDownClass`), all after the refused start.
- `test_canonical_answer`, `test_fork_embedding_check`, `test_q1e_prod`: ok on both sides; U0-P's new cells there
  are subtests of existing ids.
- `test_q1e_window`: 19 failures on both sides, the same ids.
- **No class (d) in the suite.**

### 2.2 Go (`u0x/go_{before,after}.txt`, `u0x/go_ids_*.txt`)

All 20 packages `ok` on both sides (the 18 that read `vision_sidecar/` files, `internal/service`, and the two
native packages `build.sh` adds). 9677 → 9689 id lines. The only differences are U0-G's: `TestNextThinkDeltaEveryChunkIsADelta`
(+C1, C2), the C1/C2 cells of `TestPlainStreamThinkSequence/{AsyncChat,AsyncChatSolo}` and of the three
`…FinalIsForkVisibleForm` tests, and `TestAskServiceFinalIsForkVisibleForm/cumulative_chunks`, replaced (U0-G
record). No outcome changed on an id present on both sides.

Importers of `internal/service` (advisor's scope check; no package outside `internal/service` calls `NextThinkDelta`
or `StreamThinkTagDelta`, but handlers reach them through the service): the 18 packages that import it (`admin`,
`agent/retrievalbridge`, `channels`, `dao`, `forkquery/labdata`, `handler`, `handler/components_testpkg`,
`ingestion/{forkrun,service,task}`, `router`, `server/{api,bootstrap,ingestor}`, `service/{chunk,dataset,document}`,
`syncer`) are `ok` on both sides, and their 5741 per-id outcomes are identical (`u0x/go2.sh`, `u0x/go2_pk_*.txt`).

### 2.3 Host checks

- `vendor_tool.py verify`: verified on both sides (1393 files before, 1452 after; the same two recorded
  `missing_local_imports`).
- `vendor_tool.py provenance --source /home/jo/rf/ragflow_p1`: before 1393 checked, 20 lab changes, 17 commits;
  after 1452 checked, 16 lab changes, every file at `de13f98db` (`u0x/provenance_*.txt`).
- `pyright --project vision_sidecar/pyrightconfig.lab.json`: 0 errors, 0 warnings on both sides. The after run
  needs the main checkout's `.runtime` (`extraPaths` `../.runtime/vision/site-packages`); it was symlinked for the
  run and removed. The 6 errors in `u0p_record.md` §5 were that missing path, not code.

### 2.4 forktest, batches (`u0x/ft_{before,after}.json`, `u0x/ft_diff.json`)

`parse_ft.py` fails unless its per-outcome counts equal each batch's pytest summary line; every batch passes that
check on both sides (the first version dropped two skip lines whose reason text ends in `)`, the same on both sides;
the diff did not change). Final composition, the same rule on both sides (`u0x/*.list`): deepdoc alone; `misc`, `agent`, `common`, `api`, `rag`.
Three files left their batch during the run because one file stops pytest collection for its whole batch
(`forktest.sh` exits 4), and each behaves the same on both sides:

- `wiring/test_wire_contracts.py`: collection error, the unvendored `docs/develop/wiring_contracts.yaml` (missing
  fixture, **not in §0**; the file was not in R1's `tests_required`).
- `rag/graphrag/test_checkpoint_resume.py`: every test is commented out, so it collects nothing (byte-equal on both
  sides).
- `api/test_sse_response_timeout.py`: `KeyError: 'hosts'` (it imports `api.apps`). In the first pass it collected
  only because an earlier file in the batch had stubbed `api.apps`. It runs alone with `--lab-services` (§2.5).

Files that do not collect without lab services (`KeyError: 'hosts'` from `api.apps`, or the unvendored
`test.benchmark`): 15 before and 26 after. The 15 are the same on both sides, and the 11 extra are all new in U0.
They run alone with `--lab-services` (§2.5).

| | before | after |
|---|---|---|
| ids | 9015 (8908 passed, 80 failed, 29 skipped) | 9902 (9753 passed, 92 failed, 30 error, 29 skipped) |

- **Changed outcome on an id present on both sides: one.**
  `deepdoc/test_text_provenance.py::test_the_hf_runtime_passes_its_dtype_on_every_device`, PASSED → FAILED,
  `server.py no longer sets MODEL_KWARGS['dtype']`: class (r), RC-270, predicted in §0.2b.
- **Not realised:** the §0.2b RC-189/RC-378 prediction. Both `test_update_document_name_only.py` ids PASS on both
  sides in the batch, so no outcome changed. The file also runs alone on both sides (§2.5).
- **Vanished: 33 ids, all the fork's own test edits.** Class (f) (sol r1 F1): the file is byte-equal to its
  `de13f98db` blob and not a lab change, **and** the fork commit that removed or re-parametrized the id is named, with
  the owner of any behaviour change behind it (`git log -S'def <name>' de13f98db` in the fork; `u0x/classes.tsv`
  carries the commit and owner per row):
  - `6a21c9db9` (RC-267, inv 291): the `test_rc247_stage_guard.py` and `test_settings_prodbug_fixes.py` functions
    (one is renamed, `…_with_leftover_points_refuses` → `…_refuses_a_model_change`) and
    `test_dataset_api_service.py::test_update_dataset_clears_sparse_vectors_in_per_kb_and_legacy_collections`. The
    behaviour changes: the store-step helpers are gone, and the route's sparse wipe becomes a generation bump. Go still
    wipes (`internal/service/dataset/fork_vision_settings.go:497`) and still mirrors the helpers
    (`PlanVisionStoreSteps`). Owners: prc267 PLAN D1 and U7/U8.
  - `5013a4380` (C3-F5 U6, inv 318): `test_storage_artifact_gc.py::test_page_img_ids_stops_at_guard_and_logs_warning`.
    The scan now raises at the cap. No Go change (`reach_trace.md`: not reached from a canonical mode).
  - `73a32b6b2` (C3-F5 U0, inv 318): the `test_gaussdb_conn.py` ids, renumbered only.
  - Removed by the fork: `test_rc247_stage_guard.py` (9 functions, 12 ids), `test_settings_prodbug_fixes.py`
    (5 functions, the store-step cells), `test_dataset_api_service.py::test_update_dataset_clears_sparse_vectors_in_per_kb_and_legacy_collections`,
    `test_storage_artifact_gc.py::test_page_img_ids_stops_at_guard_and_logs_warning`. The rc247 and settings cells go
    with the removal of `_apply_vision_store_changes` and its siblings, which Go `PlanVisionStoreSteps` and
    `harness/gen_fork_settings_golden.py` still mirror (06k caveat, binding on U7/U8).
  - Re-parametrized: `test_gaussdb_conn.py::test_tc_cfg_319_…` (11 ids; `index_exist_strict` is inserted as
    `args3`, inv 318, so every later `argsN` shifts), `test_rc247_stage_guard.py::test_the_real_helpers_apply_the_table`
    (1 id) and `test_settings_prodbug_fixes.py::test_a_failed_store_step_refuses_and_saves_nothing` (2 ids), each
    replaced by new parameter ids.
- **Added: 920 ids.** 879 pass, each classed "new id, passes" in `u0x/classes.tsv` (sol r1 F2). The 41 that fail are all
  environment:
  - Missing fixtures (the `.pdf` allowlist rule or an unvendored path). Each is listed with whether §0 predicted it:
    - `rag/svr/test_backfill_turned_at_parse_inv316.py` p8, p9, p10, p11 (`rc408_wraps.pdf`): predicted.
    - `api/apps/services/test_api_tier_defaults_rc278_279.py` (19 ERROR) and
      `test_dataset_api_service.py::test_api_tier_switch_expectation_matches_the_server` (`test/testcases/configs.py`,
      which RC-95's row records as not vendored): **not in §0**.
    - `api/db/test_rc267_vision_generation_columns.py` (3) and `api/db/services/test_rc267_u6_readers.py::test_navigation_backfill_…`
      (`scripts/rc267_add_vision_generation_columns.py`, `scripts/backfill_navigation_kind.py`, not allowlisted):
      **not in §0**.
  - `KeyError: 'hosts'` at test time (a lazy `api.apps` import): `api/apps/services/test_rc262_run_verification_cancel.py`
    (11 ERROR) and `task_executor_refactor/test_structure_merge_writes_inv303.py` `test_aftermath_r1_…`/`r2_…`
    (2 FAILED). Both files also run alone with `--lab-services` (§2.5).
- The failures shared by both sides (deepdoc `test_paddleocr_ppocrv6`, the `misc`, `api` and `rag` failures) have
  the same ids on both sides.

### 2.5 forktest, files run alone (`u0x/out_*/labsvc/`, `u0x/out_*/alone/`)

- **`--lab-services`, one file per run** (16 before: the 15 shared non-collectors and `test_sse_response_timeout.py`; 29 after: those 16, the 11 new
  non-collectors, `test_rc262_run_verification_cancel.py` and `test_structure_merge_writes_inv303.py`, both new in U0.
  `wiring/test_wire_contracts.py` is one of the 15):
  - Every file shared by both sides fails the same way on both: `NameError: name 'manager' is not defined` at
    collection. The route modules expect the `manager` global that the app's page registration injects. The
    exception is `wire_contracts`, which fails on its missing fixture. So **these files cannot be compared per id in
    this harness**, on either side. This is a gap, not a pass. The same limit as R1: R1 ran its 17 lab-services files one by one, 7 did not collect, all on this
    `manager` error, and all 7 are among the 15 here.
  - New files: all but two fail collection the same way (`manager`), and `test_grounding_unit_locator_inv231.py`
    fails on the unvendored `test.benchmark`. `test_rc262_run_verification_cancel.py`: 10 passed, 1 error (`manager`).
    `test_structure_merge_writes_inv303.py`: 15 passed, `aftermath_r1`/`r2` fail on `manager` and
    `KeyError: 'api.apps'`. Both are environment.
- **Trigger alone-runs** (trigger record F3), per id on both sides:
  - RC-296 `test_delete_datasets.py`: before 3 FAILED, after 15 FAILED. The 12 extra are new ids, and no shared
    id changes outcome. All 15 fail on RC-296's signature: the `common.constants` stub has no `STRUCTURE_GRAPH`. In
    the batch, every id passes: 3 before, 15 after (sol r1 F3). **RC-296 is unchanged by U0: still open.**
  - RC-95 `test_vision_figure_prompt.py` (4 FAILED), `test_generator_message_fit_in.py` (5 FAILED) and
    `test_gaussdb_table_chunk_column_roles.py` (3 ERROR): the same ids fail on both sides alone and pass on both in
    the batch. **RC-95 is unchanged.**
  - RC-189/RC-378 `test_update_document_name_only.py`: 2 PASSED alone on both sides.

### 2.6 The fired triggers, answered by the runs (`u0x_triggers.md` holds each row's reading)

| Trigger | Evidence in this run | Result |
|---|---|---|
| RC-489, RC-488 G, RC-498 (probe half) | `test_executor_guarded_probes_u4_inv318.py` 41 passed (new); `test_artifact_enrichment.py` 160 → 164 passed | fix present in the vendored bytes; RC-489's lab pin is still missing (trigger record F4) |
| RC-369 / RC-213, RC-384 | `test_rc369_stream_deltas.py` 21 passed (new); `test_dialog_service_final_answer.py` 98 passed on both; Go §2.2 | the vendored and Go halves both pass on `u0/revendor`; live only at U12 |
| RC-255, RC-256 | 4 and 4 passed (new) | fixed in the vendored bytes |
| RC-252 | `test_rc252_baidu_stream_liveness.py` cannot collect (`manager`) | not evidenced by a run; the bytes carry the fix (trigger record) |
| RC-259 | the four files: 16, 6, 5 (new), 11 (new) passed | fixed |
| RC-141 | `test_skill_raptor_abort_inv308.py` 25 passed (new); `test_vendor` closure residue ok | fixed |
| RC-270 | its pin PASSED → FAILED | (r), as predicted: the vendored `server.py` dropped `MODEL_KWARGS` and the pin was not updated by the fork |
| RC-296 | §2.5 | unchanged, still open |
| RC-189 / RC-378 | 2 passed on both sides, batch and alone | no change; the predicted fail → pass did not occur, because both already pass before. The trigger record's row and its proposed sentence are wrong (corrected there) |
| RC-436 | `test_qdrant_conn.py` 56 → 58 passed | fixed |
| RC-433 | `test_visual_graph.py` 33 → 38 passed (the 5 aftermath cells), the same 2 FAILED ids on both sides; `test_visual_graph_refresh.py` the same 13 FAILED ids on both; `test_canonical_vg` (a) | the RC-433 cells pass; the pre-existing failures are unchanged |
| RC-458 (`search` half) | `test_qdrant_strict_probe_inv315.py` 8, `test_index_exist_strict_inv318.py` 28 passed (new); the RC-464 text-half id passes in the suite | fixed |
| RC-95 | §2.5 | unchanged |
| RC-142 | 26 files need lab services and none of the shared ones collects there | the gap in §2.5 |
| RC-417 | `test_rc417_sideways_detector` ok on both; inv316 P1 FAILED on both (fixture); backfill p8-p11 FAILED (fixture, predicted) | unchanged lab half; the backfill pin runs in no lab module (no fixture) |

## 3. Gate verdict

- **Per id:** `u0x/classes.tsv` (1084 rows: 205 changed or vanished ids and 879 new passing ids; generated in code from `suite_*.json` and `ft_*.json`, none unclassed)
  is the binding list of class-(a) ids for the `prc267/go` rebase and of class-(c) ids for U7/U8.
- **Verdict: no class (d), conditional on the review accepting three classes this record adds** (the review's first
  question). Read literally, DESIGN §5's (a)-(d) would class each of them (d). Every changed outcome, vanished id and
  added failure is classed:
  - (a) U4 slots, sidecar suite (§2.1);
  - (b) U0-P re-pins, which pass;
  - (c) U7/U8: `test_canonical_validate`, `test_fork_settings_golden`, the RC-357 cell;
  - (r) RC-270;
  - (f) the fork's own test edits, 33 vanished ids (§2.4);
  - environment: missing fixtures, `api.apps`/`manager` collection and RC-95/RC-296 order dependence, the same on
    both sides.
- **Deviations from DESIGN §5, for the review:**
  - Classes (r), (f) and "environment" are added by this record. "Environment" covers missing fixtures and new
    ids that fail on `api.apps` (`KeyError: 'hosts'`, `manager`) in this harness; §0 named only missing fixtures.
  - Three missing fixtures were not listed before the run (§2.4).
  - The lab-services files cannot be compared per id in this harness (§2.5). R1 compared some of its files there.
- **Exit check (PLAN §3 U0):** U0-S found 3 CHANGED rows (DESIGN §5.1). PLAN returns to review for them before the
  `prc267/go` rebase (handover item 2). U0-X does not settle them.
- **Binding on later units:**
  - On `prc267/go` at the rebase: `test_canonical_plan.py:986`, then the digest (`u0p_record.md` §4); the
    `test_canonical_enrich` double gains `index_exist_strict`, plus RC-489's lab cell (trigger record F4).
  - U7/U8: the (c) ids above, and the fork's removed store-step tests (§2.4), whose Go mirrors still exist.
  - Register edit (lab, separate unit): the proposed sentences in `u0x_triggers.md`, with the results of §2.6. They
    were written by a read-only agent before the run; the register unit re-checks each against code before use.
    That includes RC-270 as a new lab observation: the fork's own pin fails against the fork's own `server.py` at
    `de13f98db`. Relay it as a stale pin, test-only: the dtype still reaches the loader
    (`load_jina_v4(..., dtype=DTYPE)`, `docker/jina_runtime/server.py:103`), and the lab does not run that file.

## 4. Housekeeping checks

- Lab services: all 45 `--lab-services` runs print `removed what the run created (database 1, user 1, network 1,
  qdrant 1)`, none prints `cleanup FAILED`; afterwards the lab MySQL has 0 `forktest%` schemas and 0 `forktest%`
  users, and docker has 0 `forktest` containers or networks.

## 5. Review

- **sol r1** (`review_sol_u0x_r1.md`): **APPROVE WITH CHANGES** (Codex REVISE, lowered by the reviewer: all findings
  are about the record, and none moves a row to (d)). F1 (the (f) definition names commit and owner), F2 (new passing
  ids classed) and F3 (RC-296 batch counts) are applied. Q2 sampled 8 class rows and Q3 10 anchor rows against the
  logs and HEAD, and all matched.
