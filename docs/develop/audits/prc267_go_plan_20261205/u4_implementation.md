# P-RC267 U4 implementation record (2026-12-06)

Implements `u4_design.md` r2 with the coordinator's decisions O1-O11, on `prc267/go`, with the trial vendor of
design §1 applied in the worktree. The trial vendor (`vision_sidecar/manifest.json`, `vision_sidecar/vendor/**`)
is not committed. Nothing was deployed, and no lab data or container was touched.

Builder enumeration: `u4_builder_enum.md` (07c7402df). Slots: 05d0c7f67 (49 files, the Go and sidecar halves in one commit as one wire contract, design §6).

## 1. What changed

**Go: one explicit `visionGeneration int32` per wire (O1)**

- `forkrun/runner.go`:
  - `planRequest`, `forkTask`, `checkAdmission` and `canonicalRange` take the value as a parameter.
  - `run` passes the `ProfileSnapshot` value it already holds (U3).
  - `forkTask` writes `"vision_generation"` into every task dict. These dicts are the index task, the parse
    request's task, the admission size estimate, and the enrich task.
- `forkrun/enrich.go`: `PrepareEnrich` sends the verdict's `VisionGeneration` (O2).
- `forkrun/enrichment.go:951`: the backfill's `queueSource` plans at the snapshot value (O6).
- `forkrun/visualgraph.go`: the build scope carries `VisualGraphInput.VisionGeneration`.
- `visioncanonical/plan.go`:
  - `PlanRequest.VisionGeneration` is a top-level `vision_generation` field.
  - `CallPlan` refuses a negative value with `ErrRequest` before the process.
- `visioncanonical/visualgraph.go`:
  - `VisualGraphScope.VisionGeneration` is serialized as `vision_generation`.
  - `validVisualGraphRequest` refuses a negative value.
- `forkquery/route`:
  - `Knowledgebase.VisionGeneration` is new (U5 adds the column to the SELECTs).
  - `FrameKB.VisionGeneration` is serialized as `vision_generation`.
  - `frameKB` copies the field.

**Sidecar readers (D-U4-1..6)**

- `canonical.py`: two new helpers.
  - `vision_generation(value, code)`: the value must be an int, not a bool, in `0..2^31-1`.
  - `generation_fields(value, expected)`: a missing key is refused by name before the closed-set `fields()` check
    (D-U4-6).
- `canonical_plan.py`:
  - `vision_generation` is in `REQUEST_FIELDS`.
  - The `Knowledgebases` adapter answers `get_vision_state(kb_id)` with the request's
    `(kb_parser_config, vision_generation)`, and refuses another dataset with `kb_scope`. The unused `get_kb` is
    removed.
  - `ranges()` refuses a queued row whose stamp is not the request's value, with `plan_record`.
- `canonical_vg.py`:
  - The scope is read with `generation_fields`.
  - `generation_lookup(request)` is installed as `task_handler.KnowledgebaseService.get_vision_generation`; another
    dataset is refused with `dataset_scope`.
- `canonical_index.py`: the task's value is checked as `task_vision_generation`.
- `canonical_enrich.py`:
  - The task's value is checked as `task_vision_generation`.
  - `generation_lookup(request)` is installed in `EnrichRun.install` as
    `task_handler.KnowledgebaseService.get_vision_generation`; another dataset is refused with `kb_scope`.
- `canonical_query.py`:
  - `vision_generation` is in `KB_FIELDS`.
  - `read_kbs` uses `generation_fields`.
  - `install_kb_adapters` adds `get_vision_generations`, which answers the frame rows' values. An empty id is
    dropped, an id outside the frame is omitted, and no ids answers `{}` (prod's contract).
- Contracts: `CANONICAL.md` (index, plan, enrich and visual-graph sections) and `QUERY.md` (the kb row).

**Harness and fixtures**

- `harness/q1_fake_gateway.py` `kb_row`: reads `vision_generations` from the world config, default 0 (O5).
- `harness/gen_retrieval_goldens.py`: adds the `get_vision_generations` fixture.
- `harness/w2a_step0.py` `go_rows`: selects `k.vision_generation` (O7; needs the U1 migration in the lab
  database).
- `test_canonical_answer.py` and `test_w2a_step0.py` `KB`: the key at 0.

## 2. Goldens re-recorded (writers and generators)

| File | Writer | Diff |
|---|---|---|
| `go_vision_index_request.json`, `go_toc_index_request.json` | `FORKRUN_UPDATE_GOLDEN=1` (vision_test, toc_test; `store.visionGeneration = 17`) | the task key at 17 only |
| `go_parse_request_image.json` (3), `go_parse_request_extras.json` (4) | `FORKRUN_UPDATE_GOLDEN=1` (figure_test, extras_test) | the task key at 17 only |
| `go_vision_generation_wire.json` (new, Q15) | `FORKRUN_UPDATE_GOLDEN=1` (`TestVisionGenerationWireGolden`) | new file, all four shapes at 17 |
| `figure_verdict_cases.json` | the verdict-case generator, under a pinned `zipfile` clock (deviation 3) | 8 `vision_generation` lines only |
| `extras_verdict_cases.json` | the verdict-case generator | 58 `vision_generation` lines only |
| `go_enrich_request_lane_unresolvable.json` | the builder, dumped by script (deviation 4) | the task key at 17 only |
| `probe_frames.json` | Go's frames from `TestRetrieveLegsJobFrame`, written by script (deviation 4) | `"vision_generation": 0` ×2 only |
| `enrichment_recovery_test.go` `enrichmentRulesDigest` | re-recorded after the `enrich.go` change (deviation 5) | the digest |

The digest rule was checked mechanically. Per file, the multiset of `+` lines minus the `-` lines, with trailing
commas ignored, contains only `"vision_generation"` keys, and nothing is removed.

O9: `test_retrieval_goldens` and `test_canonical_probe` (`test_f`) show no fresh-vs-committed diff on the trial
with U4. Both modules are rc=0, and nothing was regenerated. O3 frame and route goldens stay at 0 (the route
golden test passes unchanged).

## 3. Shape table (cell × pin)

N = 17 and decoy M = 3 (O10). Go pins are in `forkrun/vision_generation_wire_test.go` (`wireGeneration`,
`wireDecoy`) unless another file is named. Sidecar pins are in the module named.

| Cell | Input shape × code path | Pin |
|---|---|---|
| Q1 index | run at N, KB struct at M → index task | `TestRunSendsTheSnapshotsGenerationOnEveryWire` (index requests) |
| Q1 parse | run at N, KB struct at M → `canonicalRange` task | same test (parse requests) |
| Q1 admission | the size estimate measures the task at N (`largest(17) != largest(0)` is asserted first) | `TestAdmissionEstimatesTheTaskItSends` (refusal `Parent` = `canonicalParentBytes(n + largest at 17)`) |
| Q1 admission, run argument | `Run` with the snapshot at 17 and the KB struct at 123 (a different digit count from 17 and 0) is refused at the parent bytes of the largest task at 17 (sol r1 F3) | `TestRunAdmitsAtTheSnapshotsGeneration` |
| Q1 enrich | verdict at N, live store and KB struct at M → enrich task (O2) | `TestPrepareEnrichSendsTheVerdictsGeneration` |
| Q2 | Go goldens at 17 → sidecar readers | `test_canonical.ImageSlotTests.test_go_requests` / `test_go_extras_requests` (task at 17), `test_canonical_index.TextSparseSettingsTests.test_go_index_requests_carry_the_runs_generation`, `test_go_sends_the_triple_in_the_index_request`, plus the existing golden readers (all rc=0). The enrich golden `go_enrich_request_lane_unresolvable.json` is pinned by `test_canonical_enrich.RequestTests.test_lane_unresolvable_golden`: it equals the builder's request, which is at 17, and the reader admits it. No separate mutant: a reader that zeroes the value would still pass that test |
| Q3 accept | index task at N → `read_index_request` keeps it | `test_canonical_index.IndexBoundaryTests.test_the_tasks_vision_generation_is_required` |
| Q3 refuse | absent, bool, `"17"`, `17.0`, None, −1, 2^31 → `task_vision_generation` | same test |
| Q3 write name | the fork's vision step writes `ragflow_tenant_kb_g17_vision` | `test_canonical_index_vision.P2bLabTests.test_u4_the_vision_inserts_name_the_tasks_generation` |
| Q4 accept and refuse | enrich task, as Q3 | `test_canonical_enrich.RequestTests.test_rejections_by_name` |
| Q4 adapter | `get_vision_generation` answers the task's N for its dataset; another → `kb_scope` | `test_canonical_enrich.LookupTests.test_generation_lookup_answers_the_tasks_generation_for_its_dataset_only` |
| Q4 GROUP write + remint GC | inserts and every touched non-text index are `ragflow_tenant_kb_g17_vision` | `test_canonical_enrich.LabEnrichTests.test_vision_document_writes_the_vision_group_and_deletes_the_text_twin` |
| O4 dispatch | the dispatcher's plan-schema blob without the key answers `canonical: vision_generation` (design's line 1087, now 1106) | `test_canonical_enrich.DispatchTests` |
| Q5 | open task sets take the extra key: parse (Q2 readers), index (Q3), enrich (Q4) | the Q2, Q3 and Q4 pins |
| Q6 run | plan request at the snapshot's N, KB struct at M | `TestRunSendsTheSnapshotsGenerationOnEveryWire` (plan calls) |
| Q6 refuse | `CallPlan` with −1 → `ErrRequest` | `visioncanonical/plan_test.go` `TestCallPlanRefusesANegativeVisionGeneration` |
| Q7 | backfill: snapshot at N, knowledgebase row at M → plan request N = verdict N | `TestEnrichmentBackfillPlansAtTheSnapshot` |
| Q8 refuse | plan: missing, bool, −1, 2^31, `"17"`, `17.0`, None → `vision_generation`; a missing other key with the generation present → `envelope_fields` (O4) | `test_canonical_plan.PlanBoundaryTests.test_rejections` |
| Q8 order | −1 together with an extra key → `envelope_fields`: the set is checked before the value (D-U4-6, sol r1 F1) | `PlanBoundaryTests.test_rejections` |
| Q8 adapter | `get_vision_state` answers the request's N for its dataset; another → `kb_scope` | `test_canonical_plan.PlanRecordTests.test_get_vision_state_answers_the_request_for_its_dataset_only` |
| Q8 record | a row stamped apart from the request → `plan_record` (unit, and lab with a bypassed adapter) | `PlanRecordTests.test_a_row_stamped_apart_from_the_request_fails_closed`, `ForkPlanTests.test_a_row_stamped_by_a_bypassed_adapter_fails_the_plan` |
| Q8 fork stamp | the fork's `_queue_tasks` rows carry N | `ForkPlanTests.test_queue_tasks_stamps_every_row_with_the_requests_generation` |
| Q8 digest | the plan digest does not carry the generation | `ForkPlanTests.test_the_digest_does_not_carry_the_generation` |
| Q9 Go | the vg scope carries the input's N; −1 refused; the wire-field list has the key | `TestVisualGraphRequestScopeCarriesTheInputsGeneration`; `visioncanonical` `TestVisualGraphRequestValidation` ("negative generation"), `TestVisualGraphWireFieldsMatchTheSidecar` |
| Q10 refuse | vg scope: missing, bad values → `vision_generation`; another missing key with the generation present → `envelope_fields` (O4) | `test_canonical_vg.RequestTests.test_envelope_scope_task_and_collection_refusals` |
| Q10 order | scope with −1 and an extra `doc_id` → `envelope_fields` (sol r1 F1) | `test_canonical_vg.RequestTests.test_envelope_scope_task_and_collection_refusals` |
| Q10 adapter | `get_vision_generation` answers the scope's N; another → `dataset_scope` | `test_canonical_vg.AdapterTests.test_generation_lookup_answers_only_the_requests_dataset`, `InstallTests` |
| Q10 read name | the build reads `ragflow_…_g17_vision` (`/exists` GET) | `test_canonical_vg.LabBuildTests` |
| Q11 | `frameKB` copies each row's value (rows at 17 and 3) and serializes `vision_generation` (O3: direct unit pin) | `route/vision_generation_test.go` `TestFrameKBsCarryEachRowsVisionGeneration` |
| Q12 refuse | frame kb row: missing, missing + extra, bool, −1, 2^31, `"0"`, `0.0`, None → `vision_generation` | `test_canonical_query.RequestTests.test_refusals` |
| Q12 order | frame row with −1 and an extra key → `envelope_fields` (sol r1 F1) | `test_canonical_query.RequestTests.test_refusals` |
| Q12 names | `Dealer._vision_collection_names` under a query binding and an answer binding, KBV at 0 and KBV3 at 17 → `…_vision` and `…_g17_vision` | `test_canonical_query.VisionGenerationForkTests.test_the_core_names_each_rows_generation` |
| Q13 | `get_vision_generations`: the frame rows' values; an empty id dropped; an id outside the frame omitted; no ids → `{}`; unbound → denied | `test_canonical_query.AdapterTests.test_vision_generations_are_the_frame_rows`, the unbound-deny list |
| Q14 | `annotate_group_displays`: a GROUP at g17 is found with the row at 17 and not found at 3 | `VisionGenerationForkTests` (same test) |
| Q15 Go | the four shapes, built by their senders at N, are byte-equal to the golden | `TestVisionGenerationWireGolden` |
| Q15 sidecar | each shape through its real reader; the plan request is the recorded object, passed whole to `read_plan_request` (sol r1 F2) (`read_plan_request`, `read_vg_request`, `read_index_request` and `read_enrich_request`, `read_kbs` and `KbRow`) reads N | `test_canonical_plan.VisionGenerationWireGoldenTests` (5 tests) |
| Q16 | G1: no pin (design) | — |

## 4. Mutants (cell × mutant)

**Method**

- Each mutant is one exact replacement in a copy of the file, overlaid read-only. The worktree is never edited.
  - Go: `BUILDER_EXTRA="--mount type=bind,src=<copy>,dst=/src/<path>,readonly"`, then `go-lab-test.sh -run <pins>
    <pkg>`.
  - Sidecar: `EXTRA="-v <copy>:/sidecar/<file>:ro"`, one lab-image `unittest` process per test id.
- Drivers, mutant definitions and logs: `gmut/` and `smut/` in the session scratchpad (not kept).
- Each kill was read in its log: the pin's own assertion line for every Go mutant; for the sidecar, the pin's
  assertion, or for an error the named refusal, a missing adapter or the omitted id's KeyError (P16). No counted
  kill came from an import, a build or a timeout.
- P0, the control, runs every sidecar test id unmutated: all rc=0.

**Go (17 mutants, all killed)**

| Mutant | Change | Cell | Killed by |
|---|---|---|---|
| G1 | `forkTask` drops the key | Q1, Q2, Q15 | `TestRunSends…`, `TestPrepareEnrich…`, `TestVisionGenerationWireGolden`, `TestVisionIndexRequestIsWhatTheSidecarReads` |
| G2 | the index-task site passes 0 | Q1 index | `TestRunSends…` ("index request 0 task generation 0") |
| G3 | the `canonicalRange` site passes 0 | Q1 parse | `TestRunSends…` ("parse request 0 task generation 0") |
| G4 | the `checkAdmission` estimate passes 0 | Q1 admission | `TestAdmissionEstimatesTheTaskItSends` |
| G5 | `planRequest` drops the field | Q6, Q7, Q15 | `TestRunSends…`, `TestEnrichmentBackfillPlansAtTheSnapshot`, `TestVisionGenerationWireGolden` |
| G6 | the run plans at `in.KB.VisionGeneration` | Q6 | `TestRunSends…` (plan at 3) |
| G7 | the backfill plans at `in.KB.VisionGeneration` | Q7 | `TestEnrichmentBackfillPlansAtTheSnapshot` |
| G8 | enrich sends the live `kb.VisionGeneration` | Q1 enrich | `TestPrepareEnrichSendsTheVerdictsGeneration` |
| G9 | `CallPlan` admits −1 | Q6 | `TestCallPlanRefusesANegativeVisionGeneration` |
| G10 | the vg scope drops the input's value | Q9, Q15 | `TestVisualGraphRequestScope…`, `TestVisionGenerationWireGolden` |
| G11 | `validVisualGraphRequest` admits −1 | Q9 | `TestVisualGraphRequestValidation` |
| G12 | `frameKB` does not copy the field | Q11 | `TestFrameKBsCarryEachRowsVisionGeneration` |
| G13 | `FrameKB` JSON tag `generation` | Q11, O3 | `TestFrameKBsCarry…`, `TestRetrieveLegsJobFrame` |
| G14 | `VisualGraphScope` JSON tag `generation` | Q9 | `TestVisualGraphWireFieldsMatchTheSidecar` |
| G15 | `PlanRequest` JSON tag `generation` | Q15 | `TestVisionGenerationWireGolden` |
| G16 | `run` passes 0 to `checkAdmission` (`runner.go:398`) | Q1 admission, run argument | `TestRunAdmitsAtTheSnapshotsGeneration` (parent 1687, want the 17 estimate) |
| G17 | `run` passes `in.KB.VisionGeneration` (the decoy) to `checkAdmission` | same | `TestRunAdmitsAtTheSnapshotsGeneration` (parent 1695) |

**Sidecar (30 mutants plus control, all killed)**

| Mutant | Change | Cell | Result |
|---|---|---|---|
| P0 | none (control) | all | 19 test ids rc=0 |
| P1 | `generation_fields` without the by-name check | D-U4-6: Q8, Q10, Q12 | killed: plan `test_rejections`, vg refusals (2), query `test_refusals` (2) |
| P2 | `isinstance` for `type(...) is int` (admits bool) | Q3, Q4, Q8, Q10, Q12 | killed in all 5 refusal pins |
| P3 | no upper bound | same | killed in all 5 |
| P3b | no lower bound | same | killed in all 5 |
| P4 | `get_vision_state` answers 0 | Q8 adapter, fork stamp | killed: `test_get_vision_state…`, `test_queue_tasks_stamps…` |
| P5 | `ranges()` drops the stamp check | Q8 record | killed: `test_a_row_stamped_apart…` (4), `test_a_row_stamped_by_a_bypassed_adapter…` |
| P6 | `get_vision_state` without the `kb_scope` check | Q8 adapter | killed: `test_get_vision_state…` |
| P7 | the adapter not installed | Q8 fork stamp | killed: `test_queue_tasks_stamps…` (`side_effect_denied` at `task_service.py:807`) |
| P8 | vg scope via `fields` | Q10 refuse | killed (7) |
| P9 | the vg lookup answers 0 | Q10 adapter, read name | killed: `AdapterTests`, `InstallTests`, `LabBuildTests` |
| P10 | the vg lookup not installed | Q10 | killed: `InstallTests` (AttributeError), `LabBuildTests` |
| P11 | the index task check removed | Q3 | killed (7) |
| P12 | the enrich task check removed | Q4 | killed (7) |
| P13 | the enrich lookup answers 0 | Q4 adapter, GROUP write | killed: `LookupTests`, `LabEnrichTests.test_vision_document…` |
| P14 | the enrich lookup not installed | Q4 | killed: `LabEnrichTests.test_vision_document…` |
| P15 | frame kb row via `fields` | Q12 refuse | killed (8) |
| P16 | `get_vision_generations` does not omit an id outside the frame | Q13 | killed: `test_vision_generations_are_the_frame_rows` (KeyError on the outside id) |
| P17 | `get_vision_generations` answers 0 | Q12, Q13 | killed: `AdapterTests`, `VisionGenerationForkTests` |
| P18 | `KbRow` does not keep the last `KB_FIELDS` entry | Q12, Q15 | killed: `VisionGenerationForkTests`, `test_frame_row` (`kb_field`) |
| P19 | `get_vision_generations` not installed | Q12, Q13 | killed: `AdapterTests` (AttributeError), `VisionGenerationForkTests` |
| P20 | plan request via `fields` | Q8 refuse | killed (7) |
| P21 | the index reader sets the task's value to 0 after the check | Q3 write name, Q15 | killed: `P2bLabTests.test_u4_the_vision_inserts_name…` (the g17 name missing), `VisionGenerationWireGoldenTests.test_task_in_index_and_enrich_requests` |
| P22 | the vg reader sets the scope's value to 0 after the check | Q15 | killed: `VisionGenerationWireGoldenTests.test_vg_scope`. `LabBuildTests` survives as expected: it builds `VGRun` from the request dict directly (`test_canonical_vg.py:710`) and does not go through `read_vg_request`. The build's read name is pinned through the lookup instead (P9, P10) |
| P21b | P21 again, against the Go index goldens | Q2 index | killed: `TextSparseSettingsTests.test_go_index_requests_carry_the_runs_generation` (`0 != 17 : go_toc_index_request.json`) |
| P23 | `get_by_ids` answers each row with `vision_generation` 0 (the names path, `get_vision_generations`, is untouched) | Q14 | killed: `VisionGenerationForkTests` at the `annotate_at_n` assertion (`panel: None`); the names assertions above it pass |
| P24 | the parse reader sets the task's value to 0 | Q2 parse, Q5 | killed: `ImageSlotTests.test_go_requests`, `test_go_extras_requests` (`0 != 17`) |
| P25 | the fork's plan digest (vendored `task_service.py`) hashes the generation; a manifest copy carries the mutated digest so the byte-drift guard admits it | Q8 digest | killed: `ForkPlanTests.test_the_digest_does_not_carry_the_generation` (the range digests differ). Control under the same overlay: `test_queue_tasks_stamps…` rc=0. A first run without the manifest copy ended in `Byte drift` and is not counted |
| P26 | `generation_fields` raises `vision_generation` on any set mismatch | O4 present-key `envelope_fields` cells (plan, vg, query `with_kb(extra=1)`) | killed: plan `test_rejections` (2), vg refusals, query `test_refusals` |
| P27 | `generation_fields` checks the value before `fields()` | Q8, Q10, Q12 order (sol r1 F1) | killed: plan `test_rejections`, vg refusals, query `test_refusals` (`"^envelope_fields$" does not match "vision_generation"`) |
| P28 | `read_plan_request` sets the value to 0 before it returns | Q15 plan request (sol r1 F2) | killed: `VisionGenerationWireGoldenTests.test_plan_request` (`0 != 17`) |

## 5. §6 criteria

All runs are on 2026-12-06 in the prc267 worktree with the trial vendor applied.

**Go**

- Package tests (`go-lab-test.sh` with `GO_LAB_BUILD=…/build-u2adm` and the unit lock) over `forkrun`,
  `visioncanonical`, `forkquery/...`: ok.
- Full unit set `./internal/... ./tools/... ./cmd/...`: **168 ok, rc=0**. This was the final run, after the last
  edit. The U3 baseline is 168 ok.
- All-tags compile: `BUILDER_EXTRA="-e RAGFLOW_GO_TAGS=integration,e2e,manual"`, `-run '^$'`, same packages, rerun
  after the last edit. Result: **168 ok**. The only FAIL is `internal/ingestion/task` [build failed] at
  `pipeline_e2e_test.go:75,99` (`NewEngine` arguments, RC-497).
- LLD 20 build:
  - `bash build.sh --go` in `ragflow-go-lab-builder:local`, with the go-lab-test mounts and `bin` at
    `build-u2adm/bin-prc267`: rc=0.
  - `readelf -p .comment` shows `Ubuntu LLD 20.1.8`.
  - `ragflow_server` sha256 is `b5cb600c1fd34e1784d14df7f3ae187edfbb80664b1c206ff4d92433c1b04210`.
  - `ragflow-cli` sha256 is `78adf45a7c92c2d4d51e83bd5c284566312a7c694805a232e930e42ef0bb327e`.
  - Help per mode, run in the app image with `--entrypoint`:
    - `--api`, `--admin`, `--ingestor` and `--syncer`: each rc=1 with its `Usage:` line (the intended help exit).
    - `ragflow-cli --help`: rc=0.
  - Not deployed.

**Sidecar, all 47 modules (lab image, worktree mounted at `/sidecar`)**

Compared per test id against the §1.4 runs (`suite_base`, `suite_trialp`):

| Module | Base | Trial (§1.4) | Trial + U4 | Verdict |
|---|---|---|---|---|
| `test_canonical_admit` | ok | 1 error | ok | (a) fixed |
| `test_canonical_enrich` | ok | 3 errors | ok | (a) fixed |
| `test_canonical_index_vision` | ok | 4 failures, 1 error | ok | (a) fixed |
| `test_canonical_vg` | ok | 1 failure | ok | (a) fixed |
| `test_canonical_probe` | ok | 4 failures | ok (`test_f` included, no golden diff) | (a) fixed |
| `test_retrieval_goldens` | ok (1 skip) | 1 failure | ok (1 skip, no golden diff) | (a) fixed |
| `test_canonical_plan` | ok | 3 failures, 144 errors | 2 failures | (a) fixed. The 2 left are §1.4's class-(b) cells: `test_effective_config_mirrors_the_datasets_defaulted_keys` (RC-357, U8) and `test_enrichment_golden_sources_are_the_vendored_files` (R2 re-pin, U0) |
| `test_canonical_query` | ok | 15 failures, 8 errors | 1 failure | (a) fixed except one cell, which is class (b), below |
| `test_canonical_answer` | ok | `RouteCopyDriftTests` | the same id | (b) unchanged |
| `test_canonical_validate` | ok | 1 failure, 24 errors | the same 21 ids | (b) unchanged |
| `test_fork_settings_golden` | ok | source digests; `_vision_schema_settings` found 0 | the same signature | (b) unchanged |
| `test_fork_embedding_check` | ok | 2 golden cells | the same ids | (b) unchanged |
| `test_q1e_prod` | ok | 1 cell | the same id | (b) unchanged |
| `test_vendor` | ok (4 skips) | 3 cells | the same ids | (b) unchanged |
| `test_q1e_window` | 19 failures | 19 failures | 19, same ids | environment, pre-existing on base |
| the other 32 modules | ok | ok | ok | — |

- No test id fails with U4 that did not fail on the trial.
- Module count: 47; sidecar module count unchanged (O11). The new tests live in existing modules.

**The one cell that is not class (a): design §1.4 contradicted (UNIT / VERDICT / REASON / EVIDENCE / SCOPE)**

- UNIT: `test_canonical_query.QueryWorkerTests.test_backend_failure_at_a_swallow_site_stays_fork_behaviour`.
- VERDICT: still red after U4. It is class (b), not (a) S-QRY as §1.4 lists it.
- REASON:
  - The trial vendors prod's RC-464 (invariant 315). `QdrantConnection.search` now checks collection existence
    with `_collection_exists_strict` (`vendor/rag/utils/qdrant_conn.py:1621`), which raises on a failed check.
    Before, it went through the swallowing `index_exist`.
  - The test's first ask injects a persistent 500 on the text collection's `exists` and expects the fork's old
    swallow (`ok`, no chunks).
  - At the pin, the fork itself raises, so the expectation is obsolete at the pin. Nothing in it touches the
    vision generation: the dataset is text-only (`KB1`).
- EVIDENCE:
  - `suite_trialp` (before any U4 code): the same failure, `test_canonical_query.py:1273`.
  - Trial + U4: `:1296`; the line moved with the U4 test additions. The answer is the same:
    `ok: False`, `qdrant_client.http.exceptions.UnexpectedResponse`, `500 … "fake backend failure"`.
  - Base: ok.
  - Diff of `index_exist` between the main checkout's vendor and the trial: `return bool(self._retry(…))` becomes
    `return self._collection_exists_strict(index_name)`.
  - The answer carries no traceback. The path through `:1621` is inferred from the vendored code: `index_exist`
    still swallows, and `search` is the only strict caller.
- SCOPE:
  - The R2 re-pin (U0) re-baselines this test against RC-464: a failed existence check now ends the request.
  - Its second half, the S24 relation-scroll 500 in the visual-graph world, is not reached while the first ask
    fails. It is unverified on the trial.
  - Not fixed here: no test edit and no swallowing adapter.

**Offline checks**

- `python3 -B vision_sidecar/vendor_tool.py verify`: 1436 files, `verified: true`. The 2 recorded
  `missing_local_imports` only (`deepdoc.vision.dla_cli`, `rag.svr.jina_server`).
- `python3 -B vision_sidecar/lab_imports.py`: rc=0, `verified: true`, `runtime_imported: false`.
- `pyright --project vision_sidecar/pyrightconfig.lab.json`: 0 errors and 0 warnings, with `.runtime` linked
  temporarily (§7). The main checkout gives the same 0.

## 5a. sol r1 fixes (`u4_diff_sol_r1.md`: SHIP WITH FIXES, three Low test-only findings)

- **F1:** one cell per closed site (plan top level, vg scope, frame row) with −1 and a wrong key set answers
  `envelope_fields`. Proven by P27, which moves the value check ahead of `fields()`: killed at all three sites.
- **F2:** Go records the plan request's source as the document's own bytes (`%PDF-fixture`, its sha256, the
  document's name), so `test_plan_request` passes the golden's plan request whole to `read_plan_request` and reads 17.
  `go_vision_generation_wire.json` was re-recorded with `FORKRUN_UPDATE_GOLDEN=1`; the diff is the three
  `plan_request.source` fields only. The task shape keeps its own source (its `name` comes from the source) and is
  unchanged. Proven by P28.
- **F3:** `TestRunAdmitsAtTheSnapshotsGeneration` drives `Run` with the admission refusing, the snapshot at 17 and the
  KB struct at 123, and asserts the refusal's parent bytes are the 17 estimate. The test also checks that 0 and 123
  give different estimates, so the pin can tell them apart. G16 (pass 0) and G17 (pass the KB struct's value) at
  `runner.go:398` are both killed. The visual-graph and frame-row Go pins have no KB decoy because their inputs
  (`VisualGraphInput`, `route.Knowledgebase`) carry no KB struct.
- Only test files and the golden changed; no non-test file was touched, so the full suites were not re-run.
  Narrow runs: `go-lab-test.sh ./internal/ingestion/forkrun/` ok (including the byte-golden compare without the
  update flag). Lab image with the trial: `test_canonical_vg` ok. `test_canonical_plan` has 2 failures and
  `test_canonical_query` has 1; these are exactly the class-(b) ids in §5, with no new id.
- Mutants run in this round: G16, G17, P27 and P28, all killed. The unmutated control is the three module runs and
  the forkrun package run above.

## 6. Deviations (for the coordinator to rule on)

1. **Pins were proven by mutants, not shown red on the base first.** The slots and the pins were written in one
   pass, so each pin was proven by a mutant (§4). The §1.4 trial baseline is the red-before evidence for the
   sidecar class-(a) rows.
2. **PLAN §4 U4's "absent → refused" is a sidecar cell only on the Go side** (design §4, sol r1 F2). The Go
   substitutes are the N≠0 pins with the KB decoy at 3, and the −1 refusals.
3. **`figure_verdict_cases.json` was regenerated under a pinned zip clock.** The generator's EPUB fixture
   (`epub_bytes`) writes the wall clock into its zip entries. A plain regeneration changes the EPUB bytes and their
   sha256 in cases that U4 does not touch.
   - The generator was rerun with `zipfile.time` patched to the committed archive time: epoch 1796287836, that is
     2026-12-03 08:50:36 UTC. The wrapper is `wrap/pinned_zip_time.py` in the session scratchpad.
   - The result differs from the committed file only by the 8 `vision_generation` lines.
   - The fixture's clock dependence is pre-existing. It is not fixed here.
4. **Two goldens were written by script from the code that builds them, not by a golden writer**, because neither
   has an update flag.
   - `go_enrich_request_lane_unresolvable.json`: `json.dumps(indent=1, sort_keys=True)` of the builder's request.
   - `probe_frames.json`: the two frames Go produced in `TestRetrieveLegsJobFrame`, written back and round-trip
     checked.
   - Both diffs are the added key only (§2).
5. **`enrichmentRulesDigest` was re-recorded without raising the rules version (5).**
   - `TestEnrichmentRulesDigest` hashes `enrich.go`.
   - The U4 change there is one argument: the verdict's `VisionGeneration` passed to `forkTask`. It changes no
     verdict, plan or recovery outcome that the version guards.
6. **Order:** the main sidecar mutant pass ran before the full suite, where ORDER puts it after. No sidecar file
   changed between that pass and the suite. The later round (P21b and P23-P26) needed no sidecar edit.
7. **Probe and answer reach the generation through the shared core.**
   - Q12 drives `Dealer._vision_collection_names` directly under a query binding and an answer binding.
   - The answer path's `_hydrate_group_members` and `_fetch_page_frames` call the same function. Probe uses the same
     `read_kbs` and `get_vision_generations` adapter.
   - There is no separate probe-mode generation pin beyond `test_canonical_probe` staying green, including the
     `test_f` generator with no diff.
8. **Design §1.4 misclasses one `test_canonical_query` cell (contradiction, reported and not worked around).**
   `test_backend_failure_at_a_swallow_site_stays_fork_behaviour` is listed under (a) S-QRY. It is class (b); see §5.

## 7. Gaps and binding notes

- **BINDING ON U5 (O3):** once the route SELECTs carry `knowledgebase.vision_generation`, re-record
  `internal/forkquery/testdata/probe_frames.json` and the route golden at N≠0. Both stay at 0 here; the direct pin
  is `TestFrameKBsCarryEachRowsVisionGeneration`.
- **O7:** `harness/w2a_step0.py` `go_rows` selects `k.vision_generation`. It needs the U1 migration in the
  database it reads; before that it fails on the missing column. Its unit tests (`test_w2a_step0`) pass, with the
  live-database cells skipped, as on the base.
- **O8, unchanged and recorded as a gap:** `harness/q1e_driver.py:1393`, `harness/q1e_data_gates.py:295` and
  `harness/f_h_acceptance.py:212` spell the generation-0 vision collection name (`<text>_<kb>_vision`). This is right only for datasets at generation 0.
- **The fake-world datasets stay at 0 (O5).** One dataset is at 17 for Q12 and Q14.
- **Mixed versions:** the closed readers refuse a request from the other side of the change (design §4). The
  binary and the sidecar must deploy together (D4, U12).
- **Pyright:**
  - The lab config reaches 0 errors only with `.runtime` linked from the main checkout; the link was temporary and
    is removed. Without it, the 6 errors are missing third-party imports (`minio`, `docling`, `pypdf`).
  - The lab include list does not cover `canonical_index.py`, `canonical_query.py`, `test_canonical_query.py`,
    `test_canonical_index*.py` or the two harness files. Run on them as an aid (trial with U4 against the main
    checkout, line numbers ignored): no new error in the four `canonical_*.py` readers. The new errors are in
    untyped test-dict edits (`test_canonical_index.py`), plus 2 on the Peewee attribute in
    `gen_retrieval_goldens.py`'s new fixture. They are the same kinds already present in those files.

## 8. Lead rulings and review close (2026-12-06)

- **Review:** sol r1 SHIP WITH FIXES (F1-F3, Low, test-only), fixed in `75318b0d5`. sol r2 SHIP: F1-F3 closed, no
  new findings (`u4_diff_sol_r1.md`). The two-round cap is reached. No astra pass: every new wire shape is a closed-set
  field with a refusal by name, and both rounds found the readers, adapters and Go plumbing correct.
- **The RC-464 cell is ruled class (b):** `test_canonical_query` `test_backend_failure_at_a_swallow_site_stays_fork_behaviour`.
  The trial vendors prod `8bcbe8a28` (RC-464, older than the pin `55f918263`). There `QdrantConnection.search` raises
  on a failed existence check (`qdrant_conn.py:1621`), where the lab test expects the old swallow. The dataset is
  text-only and no generation is involved. The test failed the same way on the trial before any U4 code. U0's R2
  re-pin owns the re-baseline. Design §1.4's S-QRY row is corrected accordingly.
- **§6 deviations 1-7 are accepted as recorded.**
  - (1) Mutant kills stand in for red-on-base proofs, because each kill is the pin's own assertion line.
  - (5) Not raising the rules version is correct (sol r1 Q6: the version enters stored identities only as `rules:5`,
    and no outcome changed).
- **Remaining risk (r2), all pre-existing, none a regression:**
  - Live frames carry 0 until U5 selects the column (O3, binding on U5).
  - The class-(b) ids of §5 stay red until U0.
  - Neither reviewer re-ran G16/G17; their parent bytes match the static arithmetic.
- **Deploy:** U4 never deploys alone. The binary and the sidecar ship together in the R2 deploy (D4/U12).
