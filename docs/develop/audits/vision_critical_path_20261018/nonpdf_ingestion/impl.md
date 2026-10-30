# Lab ingestion of EPUB documents — implementation record (2026-10-30)

Implements `design.md` (final at 26b343ba1; its "Review r1 amendments" override the sections above them) in the
worktree `/home/jo/rf/ragflow_go-epub`, branch `lab/epub`. Not deployed, not merged; no lab data touched, no model
calls.

## Impact checked (before any edit)

`codegraph callers`/`impact` on every changed symbol:

| Symbol | Callers | Reach |
|---|---|---|
| `admission` (`canonical_plan.py`) | `plan`; `canonical_admit.judge` | plan and admit verdicts; Go returns `plan.Refused` (`runner.go`) |
| `vision_admission` | `admission` only | signature changed (`pdf` argument dropped) |
| `read_request` (`canonical.py`) | `main`; `test_canonical` | parse mode only |
| `_read_vision_inputs` (`canonical_index.py`) | `read_index_request` | index mode, vision fields present |
| `Runner.runOnlyChecks` | `Runner.Run` | run admission before the ledger (18 test symbols via `Run`) |
| `Runner.visionAttempt` | `indexRange` | the forkrun vision attempt |
| `ProcessSidecar.newGateway` | `Index`; `TestNewGatewayWiresTheVisionRoutes`, `TestProcessSidecarWiresTheLLMCacheRoute` | copies the attempt into `forkindex.Attempt` |
| `Gateway.initVision` | `New` (only with `VisionCollection`) | every vision gateway |
| `classifyVisionUnits` | `initVision`, `expectedVisionUnits`, `TestClassifyVisionUnitsFiltersStructuralPagesToTheRange`, `TestVisionUnitsAreWhatGoComputed` | Go has no default args: every caller passes `pageUnits` |
| `expectedVisionUnits` | `TestVisionUnitsAreWhatGoComputed`, `TestExpectedVisionUnitsMatchForkFixture` | tests only |

Struct literals (grep, codegraph does not list composite literals): `forkrun.VisionAttempt` is built in
`visionAttempt`, `vision_test.go` `visionIndexInputs` and `settingsRecord.attempt` (the last has no range and never
reaches `initVision`); `forkindex.Attempt` with a vision collection only in `visiongateway_test.go visionAttempt`.
The `Attempt` JSON shape is not pinned by any golden. `vision:non_pdf` literal: `canonical_plan.py`, its plan tests,
`internal/forksettings/vision.go` (a comment), `internal/service/document/ingest_vision_toggle_test.go` (a fake
admitter's refusal string), the rebase prompt and the ledger.

Guard reach (design §4 waives a guard, it adds none that fails a write): the span bound is relaxed only for
`PageUnits == false`; the only writer the gateway admits through it is the vision upsert/object routes of that
attempt, and the page-unit set it would bound is empty there.

## Built

Sidecar:
- `canonical.py`: `is_epub(parser_id, doc_type, name)` (naive/general, `type == "doc"`, `.epub` any case) and
  `check_task_pages(task, epub)` (EPUB: exactly `NON_PDF_TASK_PAGES = (0, 100000000)`; PDF: `MAX_PDF_TASK_PAGE`
  100,000 as before). `read_request`: the page rule by predicate, `unsupported_parser` and the local-layout check
  skipped for an EPUB.
- `canonical_plan.py`: the parser pair admits the EPUB predicate; `vision_admission(request, fork)` runs iff
  `is_vision_enabled(effective) and (type in {pdf, visual} or vision_adaptive_scope(effective))`, else `[], None`;
  `vision:non_pdf` removed; `figure_description` skipped for an EPUB.
- `canonical_index.py` `_read_vision_inputs`: admits a PDF or the EPUB predicate; the page rule via
  `check_task_pages`.
- `CANONICAL.md`: the parser and vision rows of the admission table.

Go:
- `forkrun/runner.go`: `VisionAttempt.PageUnits`; `pageUnits(docType)` (`utility.FileTypePDF`/`FileTypeVISUAL`);
  `runOnlyChecks(plan, doc.Type)` checks the span only with page units; `visionAttempt(..., in.Doc.Type, ...)` sets
  `PageUnits`. No `PlanResult` field.
- `forkrun/sidecar.go` `newGateway`: copies `PageUnits`.
- `forkindex/gateway.go`: `Attempt.PageUnits` (`json:"page_units,omitempty"`).
- `forkindex/visiongateway.go` `initVision`: the span term only with `PageUnits`; `FromPage < 0` and
  `ToPage <= FromPage` still refused.
- `forkindex/visionunits.go`: `classifyVisionUnits`/`expectedVisionUnits` take `pageUnits`; page ids only with it.
- `internal/forksettings/vision.go`: doc comment no longer names `vision:non_pdf`.
- `internal/service/document/ingest_vision_toggle_test.go`: the fake refusal string is `vision:sparse_mode`.

Docs: rebase prompt L25 (admitted scope, refusal list, pin list, EPUB paragraph) and L26 (page units); ledger
deferred refusals (parser pairs bullet, EPUB image budget gap, vision bullet without `vision:non_pdf`).

## Cell → pin

| Cell | Pin |
|---|---|
| P1 EPUB, vision off | `test_canonical_plan.ForkPlanTests.test_epub_is_admitted_text_only_without_the_flag` |
| P2 EPUB, vision on, flag off | same test (text-only, no refusal); doc opt-out in the same test |
| P3 EPUB, flag on, valid | `test_epub_runs_region_vision_under_the_flag` |
| P4 EPUB, flag on, legacy/bm25 | `test_epub_runs_region_vision_under_the_flag` |
| P5 EPUB, MinerU | `test_epub_layout_and_figure_description` |
| P6 EPUB, DeepDOC + img2txt | `test_epub_layout_and_figure_description` |
| P7 PDF, DeepDOC + img2txt | existing `test_refusal_predicates` (`figure_description`) |
| P8 split (docx/md/txt × off / flag off / flag on valid / legacy / bm25) + visual row | `test_other_types_follow_the_forks_vision_gate` (replaces `test_vision_refuses_non_pdf` and the docx lines of `test_vision_admits_adaptive_scope_on_pdf`); existing `test_non_pdf_and_resume` kept |
| P9 EPUB other stages | `test_epub_other_stages_still_refuse` |
| P10 gate table type × flag × enabled | `test_vision_gate_equals_the_executors` (vendored executor) |
| EPUB predicate (type not doc, other parser, any case) | `test_epub_needs_the_one_predicate`; `test_canonical.test_epub_refusals`; index `test_epub_vision_request_is_admitted_on_the_forks_one_task` |
| R1 parse `.epub` (0, 100000000) | `test_canonical.BoundaryTests.test_epub_is_admitted_on_the_forks_one_task` (reader); `EpubParseTests.test_epub_parses_with_text_and_images` (lab image, generated EPUB, real fork parse) |
| R2 other range; docx | `test_epub_refusals` |
| R3 EPUB MinerU | `test_epub_is_admitted_on_the_forks_one_task` |
| R4 object budget | `EpubParseTests.test_epub_images_over_the_object_budget_fail_the_range` |
| R5 PDF `to_page` 100001 | `test_pdf_pages_and_layout_stay_bounded` |
| R6 PDF MinerU | `test_pdf_pages_and_layout_stay_bounded` (named code) |
| R7 output cap | `test_invalid_result_and_output_bounds` (named `output_limit`, EPUB result at the exact boundary) |
| I1 index EPUB with flag | reader: `test_epub_vision_request_is_admitted_on_the_forks_one_task`; flow: `IndexFlowTests.test_epub_vision_follows_the_adaptive_scope_flag`; real fork: `LabRuntimeTests.test_epub_region_points_carry_the_chunk_pseudo_page` (stub encoder, `page_num_int == [index + 1]`) |
| I2 EPUB inputs without flag | `test_epub_vision_follows_the_adaptive_scope_flag` (`vision_inputs`; text-only EPUB admitted) |
| I3 flag, no image chunk | `LabRuntimeTests.test_epub_without_images_succeeds_with_no_points` (real `run_vision_sidecar`) |
| all images fail to load (review gap) | same test, second half (RuntimeError, not replaced) |
| I4 PDF `to_page` 100001 | existing `test_vision_rejections` (kept) |
| G1 runner sentinel admitted; PDF > 65,536 refused | `TestRunnerAdmitsTheNonPDFSentinelForVision`; existing `TestRunnerRefusesVisionBeforeTheLedger/range too long` |
| G2 `initVision` without page units | `TestVisionWithoutPageUnitsAdmitsRegionsOnTheSentinel`, `TestClassifyVisionUnitsWithoutPageUnits`, G5 part of `TestNewValidatesTheVisionAttempt` |
| G3 page-kind point without page units | `TestVisionWithoutPageUnitsAdmitsRegionsOnTheSentinel` |
| G4 `PageUnits` from type | `TestPageUnitsFollowTheForksRenderer`; `TestRunnerVisionRangesCarryTheVisionInputs` (pdf → true); `TestRunnerAdmitsTheNonPDFSentinelForVision` (doc → false) |
| G5 PDF unclamped `ToPage` with page units | existing `TestNewValidatesTheVisionAttempt/unclamped to page` (fixture now `PageUnits: true`) |
| `newGateway` copies `PageUnits` | `TestNewGatewayCarriesPageUnits`; `TestNewGatewayWiresTheVisionRoutes` |

## Mutants and observed failures

Each mutant is a mutated copy overlaid read-only (Go: `BUILDER_EXTRA` bind into the builder; sidecar: a docker
`-v` overlay at `/sidecar/<path>` in the lab image); no tracked file was changed. A vendored-file mutant also
overlays a `manifest.json` carrying the mutated digest (without it the vendor loader fails every lab test with
`Byte drift`, which proves nothing); control PV0 (unchanged file, regenerated manifest) passes.

| Id | Mutation | Observed failures |
|---|---|---|
| PM1 | plan gate: `supported = True` | `test_epub_is_admitted_text_only_without_the_flag`, `test_other_types_follow_the_forks_vision_gate`, `test_vision_gate_equals_the_executors` |
| PM2 | plan: re-add `vision:non_pdf` for non-PDF | `test_epub_runs_region_vision_under_the_flag`, `test_other_types_follow_the_forks_vision_gate`, `test_vision_gate_equals_the_executors` |
| PM3 | plan gate without the adaptive-scope arm | same three as PM2 |
| PM4 | plan gate without VISUAL | `test_other_types_follow_the_forks_vision_gate`, `test_vision_gate_equals_the_executors` |
| PM5 | parser pair without the EPUB arm | `test_epub_is_admitted_text_only_without_the_flag`, `test_epub_layout_and_figure_description`, `test_epub_other_stages_still_refuse`, `test_epub_runs_region_vision_under_the_flag` |
| PM6 | `figure_description` for EPUB too | `test_epub_layout_and_figure_description` |
| PM7 | `is_epub` without `type == "doc"` | `test_epub_needs_the_one_predicate`, `test_epub_refusals`, `test_epub_vision_request_is_admitted_on_the_forks_one_task` |
| PM8 | `is_epub` case-sensitive | `test_epub_is_admitted_on_the_forks_one_task`, `test_epub_vision_request_is_admitted_on_the_forks_one_task`, `test_epub_is_admitted_text_only_without_the_flag` |
| PM9 | `check_task_pages` without the EPUB arm | `test_epub_is_admitted_on_the_forks_one_task`, `test_epub_refusals`, `test_epub_vision_follows_the_adaptive_scope_flag`, `test_epub_vision_request_is_admitted_on_the_forks_one_task`, `test_invalid_result_and_output_bounds` |
| PM10 | PDF page cap 100,000,000 | `test_pdf_pages_and_layout_stay_bounded` (R5), `test_vision_rejections` (I4), `test_epub_refusals` |
| PM11 | parse reader layout check for EPUB too | `test_epub_is_admitted_on_the_forks_one_task` (R3) |
| PM12 | parse reader `unsupported_parser` for EPUB too | `test_epub_is_admitted_on_the_forks_one_task`, `test_invalid_result_and_output_bounds`, `EpubParseTests` (both) |
| PM13 | index reader without the EPUB arm | `test_epub_vision_request_is_admitted_on_the_forks_one_task`, `test_epub_vision_follows_the_adaptive_scope_flag`, `test_epub_region_points_carry_the_chunk_pseudo_page` |
| PM14 | output cap off by one | `test_invalid_result_and_output_bounds` (R7) |
| PM15 | object count `>` instead of `>=` | `test_epub_images_over_the_object_budget_fail_the_range` (R4) |
| PM16 | `is_epub` without the parser check | `test_epub_needs_the_one_predicate`, `test_epub_refusals`, `test_epub_vision_request_is_admitted_on_the_forks_one_task` |
| PM17 | unit stub `_supports` ignores the flag | `test_epub_vision_follows_the_adaptive_scope_flag` |
| PV1 | fork: no-candidate return raises | `test_epub_without_images_succeeds_with_no_points` (I3; `RuntimeError: x`) |
| PV2 | fork: region page + 1 | `test_epub_region_points_carry_the_chunk_pseudo_page` (I1; pages `[3]`, `[4]`) |
| PV3 | fork: `_supports` ignores the flag | `test_vision_gate_equals_the_executors` (`True != False`: the plan's own gate no longer equals the executor's), `test_epub_without_images_succeeds_with_no_points` (`vision_inputs`) |
| GM1 | `runOnlyChecks` span check regardless of page units | `TestRunnerAdmitsTheNonPDFSentinelForVision` |
| GM2 | `pageUnits` always true | `TestRunnerAdmitsTheNonPDFSentinelForVision`, `TestPageUnitsFollowTheForksRenderer` |
| GM3 | `pageUnits` without VISUAL | `TestPageUnitsFollowTheForksRenderer` |
| GM4 | `visionAttempt` sets `PageUnits: false` | `TestRunnerVisionRangesCarryTheVisionInputs` |
| GM5 | `newGateway` drops the copy | `TestNewGatewayWiresTheVisionRoutes`, `TestNewGatewayCarriesPageUnits` |
| GM6 | `initVision` span check regardless of page units (forkindex) | `TestNewValidatesTheVisionAttempt`, `TestVisionWithoutPageUnitsAdmitsRegionsOnTheSentinel` |
| GM6r | same, forkrun | `TestNewGatewayCarriesPageUnits` |
| GM7 | `initVision` span check never | package killed (`signal: killed`, the 100M page-id allocation under `TestNewValidatesTheVisionAttempt/unclamped to page`), see deviation 7 |
| GM8 | `classifyVisionUnits` page loop always | `TestClassifyVisionUnitsWithoutPageUnits` |
| GM9 | `initVision` passes `true` | `TestVisionWithoutPageUnitsAdmitsRegionsOnTheSentinel` |
| GM10 | `initVision` passes `false` | `TestVisionUpsertChecks`, `TestVisionUnitsAreWhatGoComputed` |

## Commands and results

Scripts in the session scratchpad (`.../scratchpad/epub/`): `labpy.sh` (the lab image, `--network none`, worktree
sidecar read-only at `/sidecar`), `mutate_go.sh`, `mutate_py2.sh`, `mutate_pv.sh`, `build_go.sh`.

| Command | Result |
|---|---|
| baseline: `labpy.sh -m unittest test_canonical_plan test_canonical_admit test_canonical test_canonical_index_vision test_vendor` | Ran 149, OK (skipped=1) |
| baseline: `LAB_RUNTIME_VISION=… bash docker/go-lab-test.sh ./internal/ingestion/... ./internal/forksettings/... ./internal/service/document/...` | all `ok` |
| baseline pyright: `pyright --project vision_sidecar/pyrightconfig.lab.json` | 6 errors, 9 warnings; `canonical_index.py` + `test_canonical_index_vision.py` explicitly: 73 errors |
| after (at 37d8cd82f): same sidecar set plus `test_canonical_index` | Ran 193, OK (skipped=1) |
| after: same Go command | all `ok` (forkindex, forkrun, ingestion/service, forksettings, service/document, …) |
| after: new Go tests `-count=1 -v -run …` | 6 PASS |
| after pyright, both invocations | 6/9 and 73, no new diagnostic |
| `python3 -B vision_sidecar/vendor_tool.py verify` | `verified: true` (vendor tree unchanged) |
| `build_go.sh` (worktree, binary into the scratchpad, LLD 20.1.8) | built; `ragflow_server --ingestor --help` and `--api --help` in a `--network none` lab-image container print their usage and exit 1 (not compared with an earlier binary's exit code) |
| importers of the changed unit stub: `labpy.sh -m unittest test_canonical_index_chat test_canonical_index_language test_canonical_index_toc` | Ran 104, OK |
| Go mutants GM1-GM10 | all killed (table above) |
| sidecar mutants PM1-PM17, PV1-PV3 (+ control PV0) | all killed; PV0 passes |

## Deviations and notes

1. Reader check order is unchanged (pages before name in both readers, `canonical.py` `read_request`,
   `canonical_index.py` `_read_vision_inputs`). A non-EPUB carrying the sentinel range is therefore refused
   `task_pages` by the parse reader before `unsupported_parser` (pinned in `test_epub_refusals`); the plan refuses
   it first in any case (`parser:<id>/<layout>`).
2. The index reader now checks the parser id for the EPUB arm (amendment 3: one predicate in all three modes); its
   PDF arm still checks only type and name, as before.
3. Edits outside design §5's doc list, all forced by removing `vision:non_pdf`: `vision_sidecar/CANONICAL.md`
   (admission table rows), `internal/forksettings/vision.go` (a doc comment),
   `internal/service/document/ingest_vision_toggle_test.go` (a fake admitter's refusal string).
4. The unit-tier stub of `_supports_vision_sidecar_indexing` in `test_canonical_index_vision.py` now mirrors the
   fork (`type in {pdf, visual}` or the flag); it was `type == "pdf"`, which could not tell I2 from I1.
5. I1 "stub encoder": the fork's own `build_vision_points` runs on EPUB rows with a stub model (the gateway's
   object reads served by a stub); I3 and the all-images-fail cell run the fork's own `run_vision_sidecar`. Neither
   reaches a model endpoint.
6. The parse result's chunk order is not the merge order (observed pages `[1, 2, 4, 3, 5]`); R1 pins the
   pseudo-pages as the set `1..n`, one per chunk, not as an ordered list.
7. GM7 (span check waived for page-unit attempts) is killed by the builder's memory limit (`signal: killed`, the
   100,000,000 page-id allocation the bound exists to stop), not by an assertion.

## Open items

- Acceptance on a throwaway `ingest-check` dataset (design: vision off / flag off / flag on, region points =
  image chunks, retrieval) needs the operator's OK (lab data, GPU encodes). Not run.
- Review of this diff (`codex-code-reviewer`, TIER complex) not run here.
- TCM's EPUBs stay refused by `artifact_enrichment` and `visual_graph`.
- `vendor_tool.py verify` reports `verified: true` with `static_dependency_complete: false` (two missing local
  imports in vendored files); the vendor tree is unchanged by this slice.
- Unrelated, pre-existing: `go-lab-test.sh ./internal/ingestion/forkrun/... -tags manual -run '^$'` fails to build
  on `vision_replay_manual_test.go:255` (`undefined: servicepkg.NewModelSolver`; no such function in the tree, file
  last changed in 2b805864a). It is the only error reported; this slice changes neither that file nor
  `internal/ingestion/service`. Not fixed here.
- Recorded, unchanged (review r1, Low): a crafted OOXML embed member inside an EPUB can be re-chunked and fail the
  range closed when the tenant has `img2txt_id` (`naive.py:1190-1201`).
