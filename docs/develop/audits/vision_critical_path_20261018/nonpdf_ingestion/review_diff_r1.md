# Review: EPUB ingestion diff (r1, Grok grok-4.7, TIER complex, 2026-10-30)

Verdict SHIP, no findings. The main agent re-ran: Go ./internal/ingestion/... ./internal/forksettings/... ./internal/service/document/... ./internal/service/dataset/... 30 packages ok; lab-image test_canonical_plan 41, test_canonical_admit 13, test_canonical 38 (1 skip), test_canonical_index_vision 50, test_canonical_index 29, test_vendor 22 OK; vendor_tool verify true.

I'll review the `26b343ba1..HEAD` diff against the design and amendments, starting with impact on the shared admission and vision symbols. No files will be changed.**SHIP.** The diff admits EPUB on one predicate at all three gates, matches the fork's vision predicate, and keeps PDF page caps, the layout check, and the 65,536-page span bound. No defect in the changed paths would drop or widen PDF vision units.

## Impact checked

Codegraph's index is stale on the edited files (`runner.go`, `sidecar.go`, `visiongateway.go`, `visionunits.go`, `canonical.py`, `canonical_plan.py`, `canonical_index.py` flagged changed on disk; source omitted). `is_epub` and `check_task_pages` are new and absent from the index. Callers below are from that blast radius, then confirmed on the current tree.

| Symbol | Callers now | What the change reaches |
|---|---|---|
| `admission` | `plan` (`canonical_plan.py:442`); `judge` (`canonical_admit.py:95`) | Plan and admit verdicts. Go stops on `plan.Refused` before `runOnlyChecks` (`runner.go:244-253`). |
| `vision_admission` | `admission` only (`canonical_plan.py:384`). `pdf` argument removed. | Vision refusals and the four settings. Dataset `VisionAdmission` (`forksettings/vision.go:27`) is a different function and does not call this. |
| `read_request` | Parse mode (`canonical.py:119`). Not `canonical_validate.read_request` or `canonical_query.read_request`. | Parse boundary only. |
| `_read_vision_inputs` | `read_index_request` only | Index requests that carry vision fields. Text-only requests return before it. |
| `is_epub` | `read_request:152`, `admission:378`, `_read_vision_inputs:181` | The three admission points. No fourth copy. |
| `check_task_pages` | `read_request:153`, `_read_vision_inputs:187` | Both readers. |
| `runOnlyChecks` | `Runner.Run` only (`runner.go:253`). Now takes `doc.Type`. | Span check before purge and ledger. |
| `visionAttempt` | `indexRange` only (`runner.go:560`). Now takes `in.Doc.Type`. | The only production `VisionAttempt` constructor. |
| `newGateway` | `Index` (`sidecar.go:211`), after the settings fence | Copies `PageUnits` when `attempt.Vision != nil`. |
| `initVision` | `Gateway.New` only, and only when `VisionCollection != ""` (`gateway.go:261-264`) | Span bound and unit ids. |
| `classifyVisionUnits` | `initVision:80`, `expectedVisionUnits:75`, and the vision unit tests. Every caller passes `pageUnits`. | Page-id allocation. |

`forkindex.Attempt` is built in memory and is not JSON-decoded. `page_units,omitempty` does not feed a second writer. `settingsRecord.attempt` (`vision_test.go:809`) leaves `PageUnits` at the zero value and has `ToPage == 0`; `Index` returns from the settings fence (`sidecar.go:184-198`) before `newGateway`.

## Design and amendments

One predicate, `canonical.py:82-86`: parser `naive`/`general`, `type == "doc"`, name ends with `.epub` in any case. Plan, parse, and index all call it. Upload stores that type: `FilenameType` maps `.epub` to `doc` (`file.go:144-152`), and dataset upload uses `FilenameType` (`document_upload.go:74`), the same category as the fork's `filename_type`. `LegacyParserID` sends `general` as `naive`, which `is_epub` also accepts.

The vision gate is the fork's. `vision_admission` (`canonical_plan.py:340-343`) runs only when `is_vision_enabled(effective)` and (`type` is `pdf` or `visual`, or `vision_adaptive_scope(effective)`). That is `_supports_vision_sidecar_indexing` (`task_executor.py:1077-1079`) combined with the executor's own conjunction (`task_executor.py:3259-3260`). Otherwise it returns `[], None`: no `vision:non_pdf`, text-only. Model-ref and sparse refusals are unchanged once the step runs. `vision_decision` (`canonical_index.py:436-440`) still calls the executor's functions, so an EPUB without the flag cannot carry vision inputs.

`PageUnits` is on `forkrun.VisionAttempt` (`runner.go:94-97`) and `forkindex.Attempt` (`gateway.go:119-123`), set in `visionAttempt` from `pageUnits(docType)` (`runner.go:585`, `607-609`: `pdf` or `visual`), and copied in `newGateway` (`sidecar.go:352`). No `PlanResult` field. The zero value is false. A PDF attempt that reaches `initVision` is built with the field true (`vision_test.go:600`, `visiongateway_test.go:50`). `runOnlyChecks` and `initVision` waive the 65,536 span only when `PageUnits` is false (`runner.go:392-396`, `visiongateway.go:60`). `FromPage < 0` and `ToPage <= FromPage` still fail. `classifyVisionUnits` allocates page ids only inside `if pageUnits` (`visionunits.go:49-53`). An unclamped PDF `ToPage = 100000000` with `PageUnits` true still fails (`visiongateway_test.go:1014`).

PDF bounds are the old check, moved into `check_task_pages` with `epub == false`: `type(x) is int`, `0 <= page <= 100000`, `to > from` (`canonical.py:99-103`). `MAX_PDF_TASK_PAGE` is 100000. The local-layout check still applies to non-EPUBs (`canonical.py:166-167`). `MAX_OBJECTS` 2048, `MAX_OBJECT_BYTES` 32 MiB, and the output cap are not in the diff. `figure_description` is skipped only when `epub` is true (`canonical_plan.py:419`); a PDF with DeepDOC and `img2txt_id` still refuses. Other stage refusals are untouched. The fork still queues one non-PDF task `(0, 100000000)` (`task_service.py:690-691`, `MAXIMUM_TASK_PAGE_NUMBER`).

`vision:non_pdf` is gone from every `.py`, `.go`, and `.ts` file. Go save admission never emitted it; the comment at `vision.go:21-24` now says the run owns the type and adaptive-scope decision. The ingest test's fake refusal is `vision:sparse_mode` (`ingest_vision_toggle_test.go:62`) and does not assert that token. The ledger (`go_migration_execution.md`) and rebase prompt L25/L26 describe the EPUB scope, the removed token, `figure_description`, and the object-budget gap. Older audit write-ups still mention the token as history.

Amendment 5's P8 split is what the plan does: a docx with the flag and a valid ref is `parser:naive/DeepDOC` with `vision` true; legacy and bm25 add the vision token. The parser refusal still stops `Runner.Run` before any write.

## Deviations

1. **Accepted.** Pages are still checked before `unsupported_parser`. A non-EPUB that keeps `(0, 100000000)` is `task_pages` (`test_canonical.py:196-200`). A docx on a range inside the PDF cap is `unsupported_parser`. Both fail closed. The plan refuses that document on `parser:` first, so the run never parses it.
2. **Accepted.** Amendment 3 adds the parser id to the EPUB arm. The index PDF arm stays type plus `.pdf` name, which is the previous check.
3. **Accepted.** `CANONICAL.md`, the `vision.go` comment, and the ingest fake string are the `vision:non_pdf` cleanup. Behavior of `VisionAdmission` is unchanged.
4. **Accepted for production.** The unit stub (`test_canonical_index_vision.py:478-481`) reads the raw `parser_config` flag. The lab index path loads the vendored executor, whose `_supports` uses the effective config. P10 compares the plan to that executor.
5. **Accepted.** I1 calls the fork's `build_vision_points` with a stub encoder. I3 calls `run_vision_sidecar`. Neither is a model endpoint.
6. **Accepted.** Pseudo-page is a field on the chunk (`position_int` matches `page_num_int`). The pin is the set `1..n` (`test_canonical.py:770-777`), which is what region points read. Array order does not assign the page.
7. **Accepted, weak kill.** Removing the span check for a page-unit attempt dies in the 100,000,000-id allocation (`signal: killed`) before `TestNewValidatesTheVisionAttempt/unclamped to page` can assert. The check is in `initVision` and runs before `classifyVisionUnits`. With enough memory the same test would still fail the admission.

## Tests

Pins match the code for the cells that can hide a regression: P1–P7 and P9 in `test_canonical_plan.py:584-637`; P8's full docx split plus markdown-flag-on, text-vision-off, and visual-without-flag at `:553-575`; P10's type × flag × enabled table against `import rag.svr.task_executor` at `:712-731`; R2–R3 and R5–R7 in `test_canonical.py:145-268`; R1/R4 in `EpubParseTests`; I1–I3 and the all-images-fail half in `test_canonical_index_vision.py`; I4 still `to_page=100001` at `:125-126`; G1/G4 in `TestRunnerAdmitsTheNonPDFSentinelForVision` and `TestPageUnitsFollowTheForksRenderer`; G2/G3/G5 in the gateway tests; `newGateway` copy in `TestNewGatewayCarriesPageUnits` (false admits one region unit, true refuses the sentinel).

Not a separate branch: markdown and text other than the sampled rows, and admit mode, which calls the same `admission`. The unit stub will not catch a flag that exists only on `kb_parser_config`; P10 and the vendored executor cover that on the plan and on the lab index path.

I did not re-run the suites. The reported 193 OK, Go `ok`, and mutant kills are the implementer's results.

## PDF ingestion and retrieval

A PDF is not `is_epub` (`type == "pdf"`, name `.pdf`), so `check_task_pages`, the layout check, and `figure_description` are the previous conditions. `pageUnits("pdf")` is true, so `runOnlyChecks` and `initVision` still refuse a span over 65,536, and `classifyVisionUnits` still allocates page ids. Region and structural classification is the same loop. Retrieval code is untouched. `_render_vision_units` still renders only `pdf` and `visual` (`task_executor.py:985`, `:1044`, `:1059`) and returns no pages for anything else, which is what `PageUnits == false` admits.

## Findings

| Severity | Location | Issue | Fix | Status |
|---|---|---|---|---|
| — | — | No defect. The waiver, the predicate, and the vision bit match the amended design, and PDF attempts that reach the gateway set `PageUnits` true. | — | — |

**Verdict: SHIP.**

Not verified here: the lab-image and Go test runs, and the design's throwaway-dataset acceptance (vision off, flag off, flag on, then retrieval). That acceptance is still an operator step.
