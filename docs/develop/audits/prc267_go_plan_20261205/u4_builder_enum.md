# P-RC267 U4 phase 1: builder enumeration (2026-12-06, pre-code)

Read-only enumeration for `u4_design.md` r2 (§3 "SUSPECTED", binding on the implementation, §8). Worktree
`/home/jo/rf/ragflow_go-prc267`, branch `prc267/go` at `0436b6efe`, trial vendor applied uncommitted
(`vendor_tool.py verify` 1436 files, verified=true, per the lead). Every vendored line cited below was read from the
trial bytes under `vision_sidecar/vendor/`.

Method: CodeGraph `impact` per changed symbol (§1), then literal greps over **every** `.go` file of the tree (all build
tags) and over `vision_sidecar/` with `--exclude-dir=vendor` (Python, harness, testdata). Serena is not in this
subagent's tool set. Its substitute was a grep for method-value and callback uses of each changed function, i.e. a
name not followed by `(`. It found none: every reference is a direct call or a comment.

N and M below are the U3 pin constants (`vision_generation_test.go:27-28`: `snapshotGeneration` 4,
`decoyGeneration` 7). Single-digit values have the same JSON length as 0, so a cell that is observed only through a
byte size cannot tell a dropped value from N. The Q1 admission cell needs a spy or an N ≥ 10 (§5 O10).

## 1. Impact (CodeGraph `impact`, worktree index)

| Symbol | Affected | Files (non-defining) | vs design §0 |
|---|---|---|---|
| `forkTask` (`runner.go:1127`) | 17 | `runner.go` (canonicalRange, run, Run, checkAdmission); `enrich.go` (PrepareEnrich); `service/fork_enrichment.go` (prepareForkEnrichment); tests `figure_test.go`, `extras_test.go`, `admission_entries_test.go`, `enrich_test.go`, `enrichment_review_r1_test.go`, `vision_generation_test.go` | equal |
| `planRequest` (`runner.go:1118`) | 10 | `runner.go` (run, Run), `enrichment.go` (queueSource, Queue); tests `admission_entries_test.go` (planInputs + 2), `supervisor_test.go`, `plan_manual_test.go` | equal. A second, unrelated `planRequest()` is defined in `visioncanonical/plan_test.go:13` (3 affected) |
| `visioncanonical.PlanRequest` (`plan.go:21`) | 134 | `plan.go`, `runner.go`, `sidecar.go`, `enrichment.go`, `admission_entry.go`; tests in forkrun (`admission_entries_test`, `runner_test`, `supervisor_test`, `plan_manual_test`, `record_manual_test`, `vision_replay_manual_test`) and visioncanonical (`plan_test`, `admit_integration_test`) | equal |
| `CallPlan` (`plan.go:141`) | 12 | `sidecar.go:178`, `enrichment.go` (Plan), `runner.go` (Plan); tests `supervisor_test.go:300`, `admit_integration_test.go:91`, `admission_entries_test.go`, `plan_manual_test.go`, `record_manual_test.go`, `vision_replay_manual_test.go` | not in §0 |
| `VisualGraphScope` (`visioncanonical/visualgraph.go:35`) | 10 | `visualgraph.go` (Request, validVisualGraphRequest, CallVisualGraph); `forkrun/visualgraph.go` (visualGraphRequest, VisualGraph); `visualgraph_test.go` (validVGRequest + 3 tests) | equal |
| `visualGraphRequest` (`forkrun/visualgraph.go:294`) | 5 | `forkrun/visualgraph.go` (VisualGraph), `service/fork_visual_graph.go`, `forkrun/visualgraph_test.go` (run, TestVisualGraphSidecarStartFailureIsFailed) | equal |
| `validVisualGraphRequest` (`visualgraph.go:183`) | 5 | `CallVisualGraph`, `forkrun/visualgraph.go`, `visualgraph_test.go` (2 tests) | equal |
| `route.FrameKB` (`frame.go:96`) | 37 | `frame.go`, `datasets.go`, `route.go`, `forkanswer/contract.go`, `service/chat_fork.go`, `chat_fork_stream.go`; tests `route/golden_test.go`, `route_test.go`, `probe_test.go`, `forkanswer/contract_test.go`, `service/chat_fork_test.go`, `chat_fork_dialog_columns_test.go`, `handler/chat_fork_test.go`, `retrieval/adapter_test.go`, `retrievaltest/world.go` | equal |
| `frameKB` (`datasets.go:55`) | 5 | `FrameKBs`, `route.go` (retrieve, serve), `service/chat_fork.go` (forkTurn) | equal |
| `route.Knowledgebase` (`store.go:17`) | **104** | `store.go` (`knowledgebases:104`, the Store interface), `server/api/fork_eval.go`, `service/chat_fork.go`; tests across `service` (chat_fork, chat_fork_stream, forkmode_off, chat_fork_dialog_columns), `server/api/fork_eval_kbs_test.go`, `fork_retrieval_kind_test.go`, `service/dataset/fork_embedding_check_test.go` | §0 says "—" |
| `PrepareEnrich` (`enrich.go:109`) | 11 | `service/fork_enrichment.go` (prepareForkEnrichment, handleForkEnrichment); tests `enrich_test.go`, `figure_test.go`, `extras_test.go`, `enrichment_review_r1_test.go`, `vision_generation_test.go` | not in §0 |
| `canonicalRange` (`runner.go:573`) | 6 | `runner.go` (run, Run); tests `figure_test.go:326`, `extras_test.go:219`, `admission_entries_test.go:1352,1356` | not in §0 |
| `checkAdmission` (`runner.go:544`) | 3 | `runner.go` (run, Run) only | not in §0 |
| `queueSource` (`enrichment.go:933`) | 11 | `enrichment.go` (Queue), `enrichment_marker.go` (ResolveMarker); tests `vision_generation_test.go` (3), `large_source_test.go` (3), `admission_entries_test.go`, `enrichment_marker_test.go` | §0 "`enrichment.go:942-943`"; the `planRequest` call is at `:951` (scope at `:950`) |

**Differences from design §0 that matter for phase 2:**

- `canonicalRange` and `checkAdmission` do not have the run's `visionGeneration` in scope. `run` has it (`runner.go:352`).
  To pass U3's value at `:552` and `:578` (D-U4-1), both functions need a new parameter, or some other carrier. The
  signature change breaks four unit call sites of `canonicalRange` at compile time (table 2 rows G7-G10).
- `planRequest` needs the value as a parameter too. That breaks `plan_manual_test.go:48` (`//go:build manual`), which
  the unit tier never compiles, and `planInputs` (`admission_entries_test.go:92`).
- **No test and no tagged file calls `forkTask` directly.** Its callers are the four production sites (`runner.go:508`,
  `:552`, `:578`, `enrich.go:186`). The compile exposure is through `planRequest` (one manual-tag file) and
  `canonicalRange` (four unit files).
- No `ee`/`!ee` file touches any changed symbol. The integration-tag files that reach the types
  (`admit_integration_test.go:91`, a `PlanRequest` literal) still compile and still send a valid 0.

## 2. Go builder table

Tag "unit" means the file has no build constraint. "Builds/calls" names what the site does with a changed type or
function.

| # | file:line | tag | builds/calls | phase 2 change | pin |
|---|---|---|---|---|---|
| G1 | `internal/ingestion/forkrun/runner.go:1127-1136` `forkTask` | unit | defines the task dict | new `visionGeneration int32` parameter; emits `"vision_generation"` | Q1 |
| G2 | `runner.go:508` | unit | `forkTask` for the index task | pass `run`'s `visionGeneration` | Q1 (index), Q2 |
| G3 | `runner.go:552` inside `checkAdmission:544` | unit | `forkTask` for the size estimate | pass the value; `checkAdmission` gains the parameter | Q1 (admission) |
| G4 | `runner.go:398` | unit | calls `checkAdmission` | pass `visionGeneration` | Q1 |
| G5 | `runner.go:578` inside `canonicalRange:573` | unit | `forkTask` for the parse request | pass the value; `canonicalRange` gains the parameter | Q1 (parse), Q2, Q5 |
| G6 | `runner.go:466-467` (the `canonical` closure in `run`) | unit | calls `canonicalRange` | pass `visionGeneration` | Q1 |
| G7 | `forkrun/figure_test.go:326` | unit | calls `canonicalRange` | compile fix (pass a value) | — |
| G8 | `forkrun/extras_test.go:219` | unit | calls `canonicalRange` | compile fix | — |
| G9 | `forkrun/admission_entries_test.go:1352` | unit | calls `canonicalRange` | compile fix | — |
| G10 | `forkrun/admission_entries_test.go:1356` | unit | calls `canonicalRange` | compile fix | — |
| G11 | `forkrun/enrich.go:186-187` | unit | `forkTask` for the enrich task | pass `v.VisionGeneration` (the verdict's) | Q1 (enrich) |
| G12 | `runner.go:1118-1123` `planRequest` | unit | builds `PlanRequest` | new parameter; sets `VisionGeneration` | Q6, Q7 |
| G13 | `runner.go:381` | unit | calls `planRequest` (run) | pass `visionGeneration` | Q6 |
| G14 | `forkrun/enrichment.go:951` | unit | calls `planRequest` (backfill, in `queueSource`) | pass `queueSource`'s `visionGeneration` (`:934`) | Q7 |
| G15 | `forkrun/admission_entries_test.go:89-93` `planInputs` | unit | calls `planRequest` | compile fix (also feeds `supervisor_test.go:300` and the plan admission entries) | — |
| G16 | `forkrun/plan_manual_test.go:48` | **manual** | calls `planRequest` | compile fix; check with the all-tags compile (`-tags cgo,static,integration,manual,e2e,linux -run XXX_none`) | — |
| G17 | `internal/visioncanonical/plan.go:21-31` `PlanRequest` | unit | type | add `VisionGeneration int32 \`json:"vision_generation"\`` | Q6, Q15 |
| G18 | `plan.go:141-147` `CallPlan` | unit | validation | a negative value → `ErrRequest` | Q6 |
| G19 | `visioncanonical/plan_test.go:13` `planRequest()` | unit | `PlanRequest` literal | none required (`validatePlanResult` does not read the field). A natural home for the Q6 `CallPlan(-1)` cell. No such `CallPlan` test exists yet; `visualgraph_test.go:191` is the pattern to follow | Q6 |
| G20 | `visioncanonical/admit_integration_test.go:91` | **integration** | `PlanRequest` literal sent to the real plan worker | none required: Go always emits the int32, and 0 is valid. N is optional | — |
| G21 | `forkrun/sidecar.go:178`; `supervisor_test.go:300` | unit | call `CallPlan` | none | — |
| G22 | `forkrun/record_manual_test.go:59`, `vision_replay_manual_test.go:115` | manual | `Plan(PlanRequest)` pass-through | none | — |
| G23 | `visioncanonical/visualgraph.go:35` `VisualGraphScope` | unit | type | add `VisionGeneration int32 \`json:"vision_generation"\`` | Q9, Q15 |
| G24 | `visualgraph.go:183-190` `validVisualGraphRequest` | unit | validation | refuse a negative value | Q9 |
| G25 | `forkrun/visualgraph.go:294-296` `visualGraphRequest` | unit | builds the scope | `VisionGeneration: in.VisionGeneration` | Q9 |
| G26 | `forkrun/visualgraph.go:180`, `:211` | unit | call `visualGraphRequest` | none | Q9 (through) |
| G27 | `visioncanonical/visualgraph_test.go:70` | unit | asserts the scope key set `"kb_id,tenant_id"` | becomes `kb_id,tenant_id,vision_generation` | Q9 |
| G28 | `visualgraph_test.go:111-114` `validVGRequest` | unit | scope literal | add `VisionGeneration: N` | Q9 |
| G29 | `visualgraph_test.go:124-160` `TestVisualGraphRequestValidation` | unit | mutation table | add a −1 cell | Q9 |
| G30 | `forkrun/visualgraph_test.go:474` (`newVGEnv`) | unit | `VisualGraphInput` literal | none. `vision_generation_test.go:263-265` already sets N with the decoy; it is the home for asserting the sent scope | Q9 |
| G31 | `service/fork_visual_graph_test.go:282`, `service/fork_vision_generation_test.go:83` | unit | `VisualGraphInput` literals | none | — |
| G32 | `internal/forkquery/route/store.go:17` `Knowledgebase` | unit | type | add `VisionGeneration int32` | Q11 |
| G33 | `route/store.go:104-116` `DBStore.knowledgebases` | unit | builds `Knowledgebase` from a SELECT | **none in U4** (U5 adds the column to the SELECT); the frame carries 0 until then | U5 |
| G34 | `route/frame.go:96-107` `FrameKB` | unit | type | add `VisionGeneration int32 \`json:"vision_generation"\`` | Q11, Q15 |
| G35 | `route/datasets.go:62-64` `frameKB` | unit | builds `FrameKB` | copy `row.VisionGeneration` | Q11 |
| G36 | `datasets.go:39-43` `FrameKBs`, `route.go:715`, `service/chat_fork.go:166` | unit | call `frameKB` | none | — |
| G37 | `route/golden_test.go:835` `assertFrame` | unit | `FrameKB` want literal | none in U4: both sides are 0 because `DBStore` selects no column. It moves with U5 | §5 O3 |
| G38 | `route/probe_test.go:72` `TestRetrieveLegsJobFrame` | unit | compares Go's frames with `probe_frames.json` | the file gains `"vision_generation": 0` on each `kbs` row (table 4 row 8) | §5 O3 |
| G39 | `forkanswer/contract_test.go:62` | unit | `FrameKB` literal | none (asserts top-level keys only) | — |
| G40 | `service/chat_fork_test.go:96` `forkRow`; `server/api/fork_eval_kbs_test.go:30,41`; `chat_fork_test.go:959-961` | unit | `route.Knowledgebase` literals and field checks | none (field-wise checks; no frame byte pin) | — |
| G41 | `forkrun/vision_test.go:152` `TestVisionIndexRequestIsWhatTheSidecarReads` | unit | writes `go_vision_index_request.json` | set `store.visionGeneration = N` and a KB decoy at M **locally**, not in `visionStore()`, which has 17 uses in 4 files; re-record | Q2 |
| G42 | `forkrun/toc_test.go:107` `TestTOCIndexRequestIsWhatTheSidecarReads` | unit | writes `go_toc_index_request.json` | as G41 (`tocStore()`, 15 uses) | Q2 |
| G43 | `forkrun/figure_test.go:366` `TestGoParseRequestImageGolden` | unit | writes `go_parse_request_image.json` | as G41, per state (`figureStore()` → `priorStore()`, 9 uses in 4 files) | Q2 |
| G44 | `forkrun/extras_test.go:275` `TestGoParseRequestExtrasGolden` | unit | writes `go_parse_request_extras.json` | as G41 (`extrasStore(cfg)`) | Q2 |
| G45 | `forkrun/runner_test.go:443`; `vision_generation_test.go:64` (`decoyInput()`) | unit | spot-check the index task dicts | home of Q1's index and parse cells (N with a KB decoy at M) | Q1 |
| G46 | `forkrun/vision_generation_test.go:126` `TestPrepareEnrichNamesTheVerdictsVisionGeneration` (KB decoy at `:49`); `enrich_test.go:305` | unit | decode the enrich task | home of Q1's enrich cell | Q1 |
| G47 | `forkrun/vision_generation_test.go:354` `TestEnrichmentBackfillStampsTheSnapshot` | unit | through `queueSource` | home of Q7: the plan request's top-level key equals the verdict's | Q7 |
| G48 | **new** Go test for Q15 (`forkrun`, see §4) | unit | builds all four shapes through `planRequest`, `visualGraphRequest`, `forkTask` and the exported `route.FrameKBs` | new | Q15 |

Swept with no change needed:

- **Index task literals.** Many tests build an index request with `Task: json.RawMessage(\`{}\`)` (`sidecar_test.go`,
  `index_slots_test.go`, `failure_message_test.go`, `vision_test.go:599`, `enrich_test.go:568`,
  `admission_entries_test.go:101`). They go only to Go helper processes (`os.Executable` with
  `-test.run=^…HelperProcess$`), never to the Python readers.
- **Real-sidecar Go tests.** `server/api/fork_answer_test.go` and `fork_retrieval_wiring_test.go` check
  configuration only. `roundtrip_manual_test.go` (manual && linux) reads its request from a runtime file. Neither
  side's parse reader cares about the new key.
- **No Go test pins `forkTask`'s full key set**, and no admission test hard-codes a task byte size.
  `admission_entries_test.go:354` uses `len(indexRequest.Task)`; `:1432` uses `indexSize(holder.bytes, 0, 0)`.

**Row count: 48.**

## 3. Sidecar builder table

Readers: P = `read_plan_request` (top level, `scope`, `DOC_FIELDS`), plus `PlanRecorder.ranges`/`plan_record`.
V = `read_vg_request`. I = `read_index_request`. E = `read_enrich_request`. F = the frame row check (`read_kbs`,
`canonical_query.py:338-350`, shared by query, probe and answer), plus `KbRow` and `install_kb_adapters`.
C = `canonical.read_request` (parse, open set).

| # | file:line | builder | reader | change (reason) | pin |
|---|---|---|---|---|---|
| S1 | `test_canonical_plan.py:64-76` `request()` | dict literal | P | add top-level `vision_generation` (a keyword argument, default N). It is the hub: `golden_request` (:40), every `self.plan(request(...))`, `PlanRecorder(request())` (:268), the CLI round trip (:971-984), `test_canonical_admit.py` (import, :15) and both verdict generators use it | Q8 |
| S2 | `test_canonical_plan.py:281` `PlanRecordTests.queued` | inserted-row literal fed to `PlanRecorder.bulk_insert` | P (`plan_record`) | **add `"vision_generation"` equal to `request()`'s.** D-U4-2's new row-stamp check refuses this row, which has no stamp | Q8 |
| S3 | `test_canonical_plan.py:116-143` `test_rejections` | mutation table | P | add the absent, bool, −1 and 2^31 cells → `^vision_generation$`. The `envelope_fields` cells keep their code (`update(extra=True)` keeps the key) | Q8 |
| S4 | `test_canonical_plan.py:782`, `:799` | `case["plan_request"]` from the verdict files | P | regenerate both files (table 4 rows 6-7) | Q2, Q8 |
| S5 | `test_canonical_enrich.py:1087` | dispatch probe `{"schema": "fork-plan.v1"}` expecting `canonical: envelope_fields` | P through `canonical.main` | **the expectation flips to `canonical: vision_generation`.** D-U4-6 checks the top-level name before `fields()`, and this minimal envelope lacks the key (§5 O4) | Q8 |
| S6 | `test_canonical_admit.py:21-27` `entry()`, `:30` `frame()`, `:67` `plan_code`, `:275` | built from S1 | admit reader; P at `:69`, `:275` | none. `entry()` copies only `scope[tenant_id, kb_id, doc_id]`, `doc`, `kb_parser_config` and `chunking_config`, so the top-level key never reaches the admit document. `RECORD_MUTATIONS` (:48-64) is unaffected | — |
| S7 | `harness/gen_figure_verdict.py:34-41`, `harness/gen_extras_verdict.py` (same shape) | `described()` over `request()` | P | regenerate with the generator (table 4) | Q2 |
| S8 | `test_canonical_vg.py:47-55` `vg_request()` | dict literal | V | scope gains `vision_generation=N` | Q10 |
| S9 | `test_canonical_vg.py:69` | asserts `scope == {tenant_id, kb_id}` | V | include the key | Q10 |
| S10 | `test_canonical_vg.py:75` | replaces the scope with `{tenant_id, kb_id, doc_id}` and expects `envelope_fields` | V | **the replacement must also carry `vision_generation`.** Otherwise D-U4-6's name check answers `vision_generation` first | Q10 |
| S11 | `test_canonical_vg.py:458` | dispatch `{"schema": "fork-vg.v1"}` → `envelope_fields` | V | none. The top-level `fields()` runs before the scope name check | — |
| S12 | `test_canonical_vg.py:236-245` `dataset_lookup` test | — | adapter | none; the new `get_vision_generation` adapter test (another kb → `dataset_scope`) sits beside it | Q10 |
| S13 | `test_canonical_vg.py:686`, `:704-705` `build_smoke` | `vg_request(gateway_url=…)` | V, then the patched `get_vision_generation` (`visual_graph.py:1924`) | the first expected GET becomes `ragflow_{T}_{KB}_g{N}_vision/exists` when the default is N; the legacy GET stays. This is §1.4's class-(a) `test_a_fork_exception…` | Q10 |
| S14 | `test_canonical_vg.py:147, 330, 365, 386, 597` | `vg_request()` into `make_build_lease`/`VGRun` | constructors | none | — |
| S15 | `test_canonical_index.py:16-24` `request()` | dict literal | I | task gains `vision_generation=N`. It is the hub for `vision_request`/`epub_vision_request`/`run_index` (`test_canonical_index_vision.py:45,59,528`), `toc_request` (`test_canonical_index_chat.py:39`) and `test_canonical_index_toc.py:522`. It fixes §1.4's `task 'task' carries no vision_generation stamp` | Q3 |
| S16 | `test_canonical_index_language.py:168` `index_request`; `test_canonical_index_toc.py:214` | built from `go_toc_index_request.json` | I | none (the re-recorded golden carries the key) | Q2 |
| S17 | `test_canonical_index.py:58`, `test_canonical_index_vision.py:80`, `test_canonical_index_chat.py:62,74` | read the Go goldens | I | none (golden re-recorded) | Q2 |
| S18 | `test_canonical_index.py:114` | `collection="ragflow_tenant_vision"` refusal cell | I (text collection) | none (not a per-dataset name) | — |
| S19 | `test_canonical_index.py:632` `request(self, …)` | a partial dict for `_read_chat_config` | not I | none | — |
| S20 | `test_canonical_enrich.py:91-115` `enrich_request()` | dict literal | E | task gains `vision_generation=N` | Q4 |
| S21 | `test_canonical_enrich.py:220` asserts `golden == enrich_request(unresolvable=True)` | `go_enrich_request_lane_unresolvable.json` | E | regenerate the file from the builder (table 4 row 5; §5 O2) | Q2, Q4 |
| S22 | `test_canonical_enrich.py:1209` `VISION_INDEX = vision_rag.vision_index_name("tenant", "kb")` | **codec call** in the lab child script | vendored codec | pass `generation=` the enrich task's N. Without it the call raises (§1.4 `setUpClass` ×3). The script gets N from the same constant or from `CFG` | Q4 |
| S23 | `test_canonical_enrich.py:1471` child `one(spec)` | `spec["request"]` from S20 | E | none (inherits) | Q4 |
| S24 | `test_canonical.py:31-33` parse fixture task | dict literal | C (open set) | none; Q5 adds an accepted-with-key cell | Q5 |
| S25 | `test_canonical.py:1275, 1287` | read `go_parse_request_{image,extras}.json` | C | none (re-recorded; the open set accepts the key) | Q2, Q5 |
| S26 | `harness/q1_fake_gateway.py:100-105` `kb_row` | frame row literal | F | add `"vision_generation"` from a per-dataset value. **Keep the existing datasets at 0** (§5 O5); Q12 adds a dataset at N. It is the hub for `test_canonical_query.retrieve()` (:177-185), `RequestTests` (:333-375), `bind()` (:635-636), `KbRow(fg.kb_row…)` (:1596), `probe_harness.retrieve_frame` (:91-96), `gen_probe_goldens.py:47` and `test_canonical_probe.py:37,641,677,681` | Q12, Q13, Q14 |
| S27 | `test_canonical_query.py:355-375` `with_kb` cells | frame mutations | F | add the absent, bool, −1 and 2^31 cells → `vision_generation`. `with_kb(extra=1)` stays `envelope_fields` (the key is present) | Q12 |
| S28 | `test_canonical_query.py:220`, `:1106`, `:1317-1318` | expected g0 names (`PER_DATASET`, `LEGACY`) | — | none while KBV stays at g0 | Q12 (new cells) |
| S29 | `test_canonical_answer.py:898-900` `KB` (via `answer_frame` :909, `:969`) | frame row literal | F via `canonical_answer.bound` → `read_kbs` | add the key | Q12 |
| S30 | `harness/w2a_step0.py:262-285` `go_rows` | live-DB SELECT → kb rows → `ca.bound` (:940,954,983) → `read_kbs` | F | add `k.vision_generation` to the SELECT and to the row (§5 O7) | — |
| S31 | `test_w2a_step0.py:128` `KB` | used by `s0.build_turn`/`turns_of` only | none in tests | none needed. No test reaches `read_kbs` (`worker_main` is only AST-inspected, :627, :854, :1376, :1428) | — |
| S32 | `harness/gen_retrieval_goldens.py:913-918` `FIXTURES` | service fixture map | vendored `search.py:294` `get_vision_generations` | add `KnowledgebaseService.get_vision_generations` with prod's contract (`knowledgebase_service.py:495-500`) over `kb_row(i)["vision_generation"]`. `kb_row` (:838-846) already carries the column through `model_defaults` | §1.4 (a) |
| S33 | `harness/gen_retrieval_goldens.py:304-329` | store names at g0 | — | none while `KB_TABLE` datasets stay at 0 | — |
| S34 | `test_canonical_probe.py:156-169` | reads `probe_frames.json` | F via `read_probe_request` | none in code; the file gains the key (table 4 row 8) | Q11 |
| S35 | `test_canonical_enrich.py:1199-1207` `PATCHED`/`ORIGINALS`, restored per run at `:1411` | the lab child's restore list | E's adapters | D-U4-4's class-level `KnowledgebaseService.get_vision_generation` patch (installed in `EnrichRun.install`) is not in this list. Unless phase 2 adds it, the patch persists across `one(spec)` calls in the child | Q4 |
| S36 | `test_canonical_query.py:638-643` `test_everything_denies_without_a_bound_request` | the unbound-deny list | `install_kb_adapters` | the new `get_vision_generations` adapter belongs in this list (`query_unbound` without a bound request) | Q13 |

Contract documents that list these fields or codes (no `vision_generation` in any of them today; phase 2 updates
them with the readers): `QUERY.md:57` (the kb row shape, shared by probe and answer); `CANONICAL.md` index
(`:88`), plan (`:251`), enrich (`:367`) and vg (`:516`) sections, including the vg boundary-code list at `:619-622`.
`ANSWER.md`, `PROBE.md` and `ADMIT.md` name `envelope_fields`/`kb_scope` but list no request field that U4 changes.
`fork_failure_document.json` and `failure_test.go` contain none of these codes. No Go file enumerates sidecar boundary
codes.

### 3a. SUSPECTED list (design §3, sol r1 F6), settled

| Suspected site | Verdict | Evidence |
|---|---|---|
| plan tests' request builder | **change** (S1) | the closed `REQUEST_FIELDS` (`canonical_plan.py:21,58`) gains the key |
| plan record row (`PlanRecordTests.queued`) | **change** (S2) | D-U4-2's `plan_record` stamp check; the row literal at `:281` has no stamp |
| plan dispatch probe (`test_canonical_enrich.py:1087`) | **change of the expected code** (S5) | D-U4-6 order |
| admit builders | **no change** (S6) | `entry()` key picking at `test_canonical_admit.py:26-27` |
| vg request builder and its refusal cell | **change** (S8-S10, S13) | closed scope `canonical_vg.py:84`; the gN name at `visual_graph.py:1924-1927` |
| query frame builder | **change, in `q1_fake_gateway.kb_row`** (S26) | closed `KB_FIELDS` (`canonical_query.py:39,344`); `KbRow` reads every `KB_FIELDS` name (:443-444) |
| answer frame builder | **change** (S29) | `bound` → `cq.read_kbs` (`canonical_answer.py:447`) |
| `w2a_step0` (harness) | **change** (S30) | `go_rows` feeds `ca.bound` |
| `test_w2a_step0` | **no change** (S31) | its `KB` never reaches `read_kbs` |
| `figure_verdict_cases.json` / `extras_verdict_cases.json` | **regenerate** (S4, S7) | `plan_request` objects fed to P |
| `gen_retrieval_goldens.py` | **change (fixture only)** (S32) | `Unmapped` at `search.py:294` |
| `test_canonical_enrich.py:1209` | **change** (S22) | codec raises without a generation (`vision_rag.py:140-141`) |

### 3b. Per-dataset codec calls and literal `…_vision` names (tests, harness, testdata; vendor excluded)

- **Codec calls:** one, `test_canonical_enrich.py:1209` (S22). `gen_fork_settings_golden.py:321,1423` extract the
  name `vision_index_name` from the vendored source text; they do not call it. That generator belongs to U7/U8
  (sol r1 F7).
- **Literal per-dataset names, g0, built by string format** (no codec, so they do not raise):

| Site | Feeds a U4 reader? | Verdict |
|---|---|---|
| `harness/q1_fake_gateway.py:194, 202, 211, 226, 252` (store), `:428-430` (`collection_kind`) | the fake gateway's store, read by query/probe/answer through `_vision_collection_names` | none while the frame row says 0 for KBV; Q12's gN dataset needs its store under `…_gN_vision` |
| `harness/gen_retrieval_goldens.py:304, 315, 329` | the retrieval golden's fake store | none (stays g0) |
| `test_canonical_query.py:220, 1106, 1317-1318`; `test_canonical_vg.py:704-705` | expectations | S28 none; S13 change |
| `test_prodbug_qdrant_write.py:24` `VISION` | passed as `index=` to the vendored `qdrant_conn` insert (:226, :229) | none (no codec, no reader) |
| `test_q1e3.py:24, 25, 391, 571, 683, 693`; `test_q1e3_prodbug.py:30`; `test_q1e_prod.py:1222, 1504, 1524`; `test_q1e_servers.py:133` | tests of the q1e drivers' path and store logic | none |
| `harness/q1e_driver.py:1393` (`PROD_COLLECTIONS`), `:3576`; `q1e_data_gates.py:295`; `f_h_acceptance.py:212` | live-run drivers (prod read-only, lab API) | none for the suites; §5 O8 |
| `harness/q1e_prodbug.py:41`, `q1e_driver.py:2158, 3276, 3768`, `gen_retrieval_goldens.py:495`, `test_canonical_index_vision.py:1542` | `endswith("_vision")` predicates | none (gN names end in `_vision` too) |
| `internal/forkquery/testdata/recorded_requests.json` (84), `rc247_stages3_requests.json` (18; `test_canonical_query.py:34` reads it), `internal/ingestion/forkindex/testdata/vision_qdrant_bodies.json` (11) | recordings at g0 (§5 O5) | none while KBV stays g0 |
| `testdata/probe_retrieve_goldens.json` (15) | generator output | none expected (table 4 row 10) |
| `testdata/fork_settings_golden.json` (13) | settings route golden | not U4 (F7) |
| `testdata/fork_settings_corpus.json` (design §3) | the settings golden's input corpus (`production_doc_shapes`, `production_kb_shapes`, `ui_bodies`), read by `gen_fork_settings_golden.py:68` and `test_fork_settings_golden.py:29`; it holds no collection name and feeds no U4 reader | not U4 (F7, U7/U8) |
| `harness/q1e3_mutation_check.py:137` (design §3) | a mutation of the driver's `S25_PATH` regex `…_vision/points$`, which matches gN names too | none |
| `testdata/enrich_resource_wire.json` | the strings are `resource_*_vision` codes, not names | none |

Also swept and not affected: `harness/oracle_run.py:174` creates a `Knowledgebase` row through the vendored model,
whose column default is 0. `harness/wp9_abstain_frames.py` and `abstain_frames.json` use `read_abstain_request`,
which has no task dict (G1). `test_canonical_validate.py` reads only `read_frame`/dataset-route frames.

Also swept with no hit: no Go test hard-codes the size of the `visual_graph` admission take, which grows by the
scope key (`requestTake("visual_graph", …)` is measured, never a constant).

**Row count: 36 builder rows (S1-S36), plus 12 settled SUSPECTED entries and 13 literal-name rows.**

## 4. Goldens and generators

Mounts:

- **Go:** `/src` is read-only. A re-record runs `docker/go-lab-test.sh` with `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm`,
  `LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision` and
  `BUILDER_EXTRA="--mount type=bind,src=/home/jo/rf/ragflow_go-prc267/vision_sidecar/testdata,dst=/src/vision_sidecar/testdata -e FORKRUN_UPDATE_GOLDEN=1"`,
  under `flock /home/jo/rf/ragflow-go-lab/build-u2adm/.unit.lock`. The worktree's `vision_sidecar` is not mounted into
  any live container, so a writable bind of its `testdata` is safe.
- **Sidecar:** `run_suite.sh` mounts `/sidecar` from `--volumes-from ragflow-go-app-ingestor-1`, which is the main
  checkout. Only with override=1 does it add `-v <worktree>/vision_sidecar:/sidecar:ro`. Every phase-2 sidecar run
  needs override=1. Of the Go trees it mounts read-only only `internal/forkquery/{labdata,testdata}`,
  `internal/ingestion/forkindex/testdata`, `internal/pyvalue/testdata`, `internal/forkeval/abstain/testdata` and
  `internal/deepdoc/parser/pdf/layout`.
- **Generators:** their docstring commands mount the main checkout through `--volumes-from`. Phase 2 adds
  `-v /home/jo/rf/ragflow_go-prc267/vision_sidecar:/sidecar:ro` (the generators import the worktree's
  `test_canonical_plan.request`) and redirects stdout on the host into the worktree file.

| # | file | written by | read by | mount | embedded digests / trial-dependent content → rule |
|---|---|---|---|---|---|
| 1 | `vision_sidecar/testdata/go_vision_index_request.json` | Go `forkrun/vision_test.go:152`, `FORKRUN_UPDATE_GOLDEN=1` | Go: same test. Sidecar: `test_canonical_index.py:58`, `test_canonical_index_vision.py:80`, `test_canonical_index_chat.py:74` | Go bind; sidecar via override | none: `source.sha256` hashes the fixture bytes. Built from Go code and recorded fixtures; Go unit is 168 ok with the trial. **Rule:** the diff is exactly the added `task.vision_generation` |
| 2 | `…/go_toc_index_request.json` | Go `toc_test.go:107` | Go: same test, `visioncanonical/index_test.go:434`, `forkindex/toc_test.go:666`. Sidecar: `test_canonical_index.py:58`, `test_canonical_index_chat.py:62`, `test_canonical_index_toc.py:28`, `test_canonical_index_language.py:35` | as 1 | as 1 |
| 3 | `…/go_parse_request_image.json` | Go `figure_test.go:366` | Go: same test (plus `ValidateRequest`, open task). Sidecar: `test_canonical.py:1275` | as 1 | as 1 (3 entries) |
| 4 | `…/go_parse_request_extras.json` | Go `extras_test.go:275` | Go: same test. Sidecar: `test_canonical.py:1287` | as 1 | as 1 (4 entries) |
| 5 | `…/go_enrich_request_lane_unresolvable.json` | **no Go writer.** It equals the sidecar builder `enrich_request(unresolvable=True)` (asserted at `test_canonical_enrich.py:220`); created in `dd309670d` with no committed generator | Go: `visioncanonical/enrich_test.go:56` (decodes the envelope; the task stays raw). Sidecar: `test_canonical_enrich.py:220` | host write in the worktree | none. **Rule:** rewrite from the builder in the file's existing format; the diff is exactly the task key (§5 O2) |
| 6 | `…/figure_verdict_cases.json` | `harness/gen_figure_verdict.py` (stdout), lab image | Go: `visioncanonical/plan_test.go:280`, `admit_test.go:244`. Sidecar: `test_canonical_plan.py:775`, `test_canonical_admit.py` (`FIGURE_CASES`) | generator with the worktree override | no source digest, but `plan_result` (the range digest from the vendored `queue_tasks`, `task_service.py:~798-800`) and `admit_verdict` are computed from trial bytes. The stamp is set after the digest (`:855-856`), so N does not enter it. **Rule:** the diff against the committed file is confined to the added `plan_request.vision_generation` lines; otherwise stop and report class (b) |
| 7 | `…/extras_verdict_cases.json` | `harness/gen_extras_verdict.py` | Go: `plan_test.go:301`, `admit_test.go`. Sidecar: `test_canonical_plan.py:791`, `test_canonical_admit.py` | as 6 | as 6 |
| 8 | `…/probe_frames.json` | **no update flag.** Go `route/probe_test.go:72` `TestRetrieveLegsJobFrame` prints Go's frames on a mismatch; the file is pasted from that output | Go: `probe_test.go:115`. Sidecar: `test_canonical_probe.py:160` | Go reads only; sidecar via override | none; the value is **0** until U5 (§5 O3) |
| 9 | `…/q1_retrieval_goldens.json` | `harness/gen_retrieval_goldens.py`; `test_retrieval_goldens.py:167` regenerates and diffs | Go: `route/golden_test.go:28`. Sidecar: `test_retrieval_goldens.py` | generator with override | embeds `vendored_source_head`, which is `22bb643314478d4399b6a19b410c611ae38dfbf5` in the committed manifest, the trial manifest and the golden alike. **The header therefore cannot reveal drift.** The cases come from the vendored route on trial bytes. **Rule:** U4 changes the generator (S32) only, not the golden; if fresh ≠ committed, stop and report class (b) (§5 O9) |
| 10 | `…/probe_retrieve_goldens.json` | `harness/gen_probe_goldens.py retrieve`; `test_canonical_probe.py` `test_f` reruns and diffs | sidecar only | as 9 | `store_reads[].body_sha256` (bodies built by vendored code) and the symbol-map `sha256` → trial-dependent. **Rule:** as 9; no change expected, because the frame row's 0 never enters a body |
| 11 | **new (Q15)** `vision_sidecar/testdata/go_vision_generation_wire.json` | a new Go test in `internal/ingestion/forkrun` (internal package: it calls `planRequest`, `visualGraphRequest`, `forkTask` and the exported `route.FrameKBs`), `FORKRUN_UPDATE_GOLDEN=1`, all four shapes at N=4 with a KB decoy at M=7 | Go: the same test (byte-equal). Sidecar: a host-tier test feeding each shape into a full request from the existing builders (S1, S8, S15/S20, S26) and through the real reader, asserting N is read | as 1 | none (pure Go output) |
| 12 | `…/go_vision_index_result.json`, `…/go_toc_index_result.json` | sidecar runs compare against them (`test_canonical_index_vision.py:1584`, `test_canonical_index_toc.py:671`); no regeneration | Go `visioncanonical/index_test.go:430, 513` | — | no generation field. **Rule:** expected unchanged; a mismatch is trial drift |
| 13 | `internal/forkquery/testdata/recorded_requests.json`, `rc247_stages3_requests.json` | recorded from the worker against `q1_fake_gateway` (provenance key; no committed generator) | Go: `forkquery/gateway_test.go:371`, `stages3_test.go:23`. Sidecar: `test_canonical_query.py:34` | read-only mount | no change while KBV stays g0 (§5 O5) |
| 14 | `internal/ingestion/forkindex/testdata/vision_qdrant_bodies.json` | `docs/develop/audits/go_vision_points_20261007/gen_vision_bodies.py` | Go: forkindex and forkrun tests only | — | not U4 |
| 15 | `testdata/plan_enrichment_golden.json` (`header.sources`), `fork_settings_golden.json`, `embedding_check_golden.json` | their generators | — | — | **not touched by U4.** They carry vendored-source digests (§1.4 class b: R2 re-pin and U7/U8) |
| 16 | `testdata/probe_compute_goldens.json` | `gen_probe_goldens.py compute` | Go `route/probe_test.go:25`; sidecar probe tests | — | not touched: these are pure frames with no kb rows (R2-1e) |

Row 11's import direction is **unverified until phase 2 compiles it**. The grep showed only one level: no non-test
file of `route` or of its direct internal imports (`dao`, `forkquery`, `forkquery/worker`, `visioncanonical`,
`common`, `entity`, `pyvalue`) imports `forkrun`, and `route`'s own tests already import `forkrun`.

**Row count: 16** (rows 1-11 are U4 work: 4 Go re-records, 1 builder rewrite, 2 regenerations, 1 hand paste of 0,
1 generator-only change (row 9), 1 no-change-expected rerun (row 10), 1 new file; rows 12-16 are expected unchanged).

## 5. Open questions for the lead

- **O1, signatures not in design §0/§2.** D-U4-1's sites `:552` and `:578` sit in `checkAdmission` and
  `canonicalRange`, which do not have the value. The minimal reading is a `visionGeneration int32` parameter on both.
  That is a compile break at G7-G10. `planRequest` gains one too (G15, and the manual-tag G16). Checked: `Input`
  (`runner.go:265-273`) has no generation field. The `VisionGeneration int32` at `runner.go:78` belongs to
  `IndexAttempt`, and the one at `:292` (`*int32`) to `Output`. Is a parameter on each
  the intended carrier? A field on `Input` is the alternative, but it would sit beside the `KB` field that U3's rule
  forbids reading.
- **O2, the enrich golden has no Go writer.** D-U4-1 says "the enrich goldens that carry a `task`
  (`go_enrich_request_*.json`)" are re-recorded under `FORKRUN_UPDATE_GOLDEN`. Only one such file exists, and the
  sidecar builder defines it (`test_canonical_enrich.py:220`). No Go test pins `PrepareEnrich`'s task bytes, so Q2's
  enrich half is a sidecar-builder rewrite, and Q1's enrich cell (G46) is the only Go pin of the enrich task.
- **O3, Q11's "the frame golden carries it".** In U4 every Go frame from `DBStore` carries 0, because the SELECT is
  U5's (G33). `probe_frames.json` (no update flag) and the route golden's `assertFrame` (G37) can only show 0. Q11's
  N≠0 would then be a direct `frameKB`/`FrameKBs` unit pin plus Q15. Is the golden's N≠0 deferred to U5?
- **O4, D-U4-6 flips one existing expectation.** `test_canonical_enrich.py:1087` sends `{"schema": "fork-plan.v1"}`
  and expects `envelope_fields`. With the top-level name check first, plan answers `vision_generation`. The vg
  counterpart (`test_canonical_vg.py:458`) is unaffected, because vg's check is on the scope after the top-level
  `fields()`. Confirm that the flip is the intended reading.
- **O5, fixture placement and the g0 world.** Design §3 lists `recorded_requests.json`, `rc247_stages3_requests.json`
  and `vision_qdrant_bodies.json` as `vision_sidecar/testdata` fixtures, but they live under `internal/`. The first
  two are worker recordings with no committed generator. Giving the fake world's KBV a generation N≠0 would force
  re-recording both, and the retrieval and probe goldens too. The proposal: existing datasets stay at 0, and Q12/Q14
  add a dataset at N, or a `cfg` flag, with its store under `…_gN_vision`. Does that satisfy the §3 rule "a fixture
  whose case is about generations carries a gN case"?
- **O6, a stale line in design §2.** The backfill's `planRequest` call is at `enrichment.go:951`, not `:942-943`.
- **O7, `w2a_step0.go_rows` reads the live lab DB.** The DB lacks `knowledgebase.vision_generation` until U12's
  `--migrate`. Adding the column to the SELECT breaks the harness against today's lab DB; leaving it out makes
  `read_kbs` refuse after U4. Is it changed in U4, with the U12 dependency recorded, or recorded only?
  `vision_replay_manual_test.go` (manual) has the same U12 dependency through `ProfileSnapshot`, from U3.
- **O8, live drivers that name per-dataset collections at g0** by string format: `q1e_driver.py:1393` (prod,
  read-only), `q1e_data_gates.py:295`, `f_h_acceptance.py:212`. PLAN's U4 row names them. They do not raise and do not
  feed a U4 reader; for a bumped dataset they would name the wrong collection. Threading a generation through them
  needs a DB read (prod has the column; the lab gets it at U12). Change them in U4, or record them?
- **O9, the outcome of two class-(a) rows is unknown on the trial.** `test_retrieval_goldens` and `test_canonical_probe`
  `test_f` never got past the generation crossing on the trial (`Unmapped` / `side_effect_denied`). After S32 and the
  adapters, their fresh-vs-committed comparison runs on trial bytes for the first time. If it differs, the cell turns
  out to be class (b) under the table 4 rules, and §1.4's "(a)" for it would need a correction rather than a regen.
- **O10, the Q1 admission cell needs a spy or a multi-digit N.** `checkAdmission` observes only
  `len(json.Marshal(forkTask(...)))`, and `"vision_generation":4` has the same length as `…:0`. A single-digit N cannot
  catch a dropped value through the size.
- **O11, where Q15's sidecar half lives.** The readers involved are all host-tier pure functions. Placing the half in
  an existing module (for example `test_canonical.py`) keeps §1.4's 47-module baseline comparable; a new
  `test_*.py` module would make it 48.
