# Review: nonpdf_ingestion/design.md (r1, Grok grok-4.7, TIER complex, 2026-10-30)

Verdict SHIP WITH FIXES; High 1-2 verified by the main agent (runner.go:90-102 VisionAttempt, runner.go:574-577 visionAttempt; no type on PlanResult); all findings applied in the design.

I'll review the non-PDF ingestion design against the code and the fork, starting with impact on the admission and vision-read symbols.Impact is in. Next I’ll check the admission gate, the EPUB parse path, and the Go range checks against the design.The design is **SHIP WITH FIXES**. The EPUB happy path removes N1–N11 and matches the fork’s vision gate, and the `.epub` branch does not call a vision model. Three wiring facts are missing, and two shape-table cells are wrong. Coding from the text as written can drop PDF page units or reject an admitted EPUB at the index reader.

## Impact checked

`codegraph impact` (depth 2). There is no `read_request` in `canonical_index.py`. The index reader is `read_index_request` (`canonical_index.py:196`), which calls `_read_vision_inputs` (`:153`). Other `read_request` definitions are `canonical.py:90`, `canonical_query.py:233`, and `canonical_validate.py:100`. `visionAttempt` is two symbols: `Runner.visionAttempt` (`runner.go:574`) and the test helper `visiongateway_test.go:42`.

| Symbol | Definition | Callers | What a change reaches |
|---|---|---|---|
| `admission` | `canonical_plan.py:360` | `plan` `:429`; `judge` `canonical_admit.py:84` | `run_plan_mode` `canonical.py:390`. Go does not reimplement it. `Runner.Run` returns `plan.Refused` at `runner.go:239-240`. `admit.go:286` refuses the same way. |
| `vision_admission` | `canonical_plan.py:322` | `admission` `:379` only | Same plan and admit verdicts. |
| `read_request` | `canonical.py:90` | `main` `:398`; `test_canonical.py` | Parse mode only. Lifting plan admission does not lift this reader. |
| `_read_vision_inputs` | `canonical_index.py:153` | `read_index_request` `:196`; `run_index_mode` `canonical.py:379` | The type and page checks run only when any vision field is present (`:157-158`). |
| `runOnlyChecks` | `runner.go:384` | `Runner.Run` `:248` | `runForkDocument`. The span check runs only when `plan.Vision`. |
| `initVision` | `visiongateway.go:54` | `Gateway.New` `gateway.go:256-259` | Only when `VisionCollection != ""`. Text-only `New` does not allocate page units. |
| `classifyVisionUnits` | `visionunits.go:46` | `initVision` `:79`; `expectedVisionUnits` `:71`; unit tests | The page loop is `:48-50`: one id per page of `(fromPage, toPage]`. |
| `Runner.visionAttempt` | `runner.go:574` | `indexRange` `:553` | Builds `forkrun.VisionAttempt`. `newGateway` (`sidecar.go:345-352`) copies that into `forkindex.Attempt` field by field. |

No retrieval, answer, or grounding symbol calls these.

## Stops, gate, figures, sentinel, PDFs

**N1–N11.** Each listed step removes its own stop. Plan, parse, and index still have to change together. `Runner.Run` returns on any refusal before `runOnlyChecks`, so a docx stays unparsed. Other stage refusals stay in `admission` after the parser pair (`raptor` `:388-390`, `structure_compile` `:395-396`, `artifact_enrichment` `:399-400`, `visual_graph` `:403-404`, `llm_extras` `:407-408`, `parent_chunks` `:424-425`). Element grouping still clears `children_delimiter` only for PDF names, so P9 is the right pin.

**Vision gate.** The prose in §1.2 matches the fork. `vision_required` is `is_vision_enabled(effective) and _supports_vision_sidecar_indexing` (`task_executor.py:3260`). `_supports` is `type in {pdf, visual}` or `vision_adaptive_scope` on that same effective config (`:1077-1079`, `vision_rag.py:125-126` and `:372-381`). Plan mode already has `effective_vision_config`, pinned equal to the executor (`test_canonical_plan.py:611-612`), and already loads `vision_rag` and `task_service`. It does not need to import the executor. `vision_decision` (`canonical_index.py:438`) already is that predicate, so an EPUB with the flag off must arrive with the vision fields absent. The four recorded settings are unchanged (`vision_quantization`, `vision_sparse_mode`, `vision_sparse_model_id`, `vision_retrieval_id`). The flag is not one of them.

Removing `vision:non_pdf` does not start a run for docx, markdown, or a picture file. Those still get `parser:<id>/<layout>`, and both Go stop sites return first. For a flag-on docx with a valid ref, `vision_admission` will return settings, so the verdict’s `vision` bit becomes true beside the parser token. That bit does not start work.

**`figure_description`.** Safe to skip for an EPUB. `chunk`’s `.epub` arm (`naive.py:1432-1450`) calls `EpubParser.parse_with_images` and then the shared merge (`:1535-1542`). It never calls `VisionFigureParser`. `layout_recognize` is read only in the PDF, spreadsheet, and markdown arms (`:1254`, `:1321`, `:1381`). Image `src` values are passed through `urlparse(...).path` and read from the zip (`epub_parser.py:192-221`). `RAGFlowHtmlParser` does not reference HTTP. `urls` is filled only by the docx and PDF arms, so the hyperlink fetch at `:1566-1576` does not run. A MinerU layout string on an EPUB does not call MinerU.

`extract_embed_file` (`naive.py:1190-1201`, `file_utils.py:115-129`) runs on every zip before that arm. A normal EPUB has no `word/embeddings/`, `word/objects/`, `word/activex/`, `xl/embeddings/`, or `ppt/embeddings/` member, so the list is empty. A zip that does contain one is re-chunked. The docx wrapper then constructs `llm_service.LLMBundle` (`figure_parser.py:169-175`). Parse mode replaces `executor.LLMBundle` only (`canonical_bootstrap.py:403`). A connect from that call raises `SideEffectDenied` (`canonical_bootstrap.py:191-193`), which the embed loop’s `except Exception` does not catch, so the range fails closed. It does not complete a model call.

**Sentinel `(0, 100000000)`.** This is the range `new_task` writes (`task_service.py:637-638`), and the non-PDF arm appends that task unchanged (`:690-691`). `task_page_size` and `pages` are read only inside `type == pdf` (`:644-680`), so a copied PDF config does not split an EPUB. The readers’ exact-pair rule matches that.

Ledger columns are `int64` and the `to_page` default is already 100000000 (`task.go:25-26`). `ledgerID` hashes the bounds (`runner.go:672-674`); keeping the sentinel keeps the id stable. Progress already prints `Page(%d~%d)` with `FromPage+1` (`runner.go:303`, `:314`), which is `Page(1~100000000)`. Chunk pages are `enumerate` index + 1 (`rag/nlp/__init__.py:1092`, `add_positions` `:1655-1658`), at most `MAX_CHUNKS` (10,000). `regionPage` accepts that (`gateway.go:1132-1135`, `MaxInt32` is far above it). `visionPage` checks `(FromPage, ToPage]` with `int64` (`visiongateway.go:333-344`), and `checkRegionUnit` requires equality with `RegionPage` (`:375-376`). `100000000` fits in Go `int` and in `int32`. The TOC point’s page is already `[100000000]` (`toc.go:358-359`) and is not a vision unit.

The gateway is sound only if the page-id loop does not run. `initVision` rejects the span at `:59` before `classifyVisionUnits` at `:79`. `classifyVisionUnits` `:48-50` would otherwise insert 100,000,000 page ids.

**PDFs.** The design keeps today’s PDF predicate as its own disjunct: `naive`/`general`, a local layout (`DeepDOC` or `Docling`, `canonical.py:28`), `type == pdf`, and a `.pdf` name (`canonical_plan.py:373-376`). The 100,000 page cap and the 65,536 vision span stay for that disjunct. `figure_description` stays for a non-EPUB DeepDOC parse. Nothing in the design retargets `_render_vision_units`, structural crops, or the PDF arm of `naive.chunk`.

## Shape table

Cells that match the code: P1–P7, P9, R1–R4, I1–I3, G1–G3. I3 is the empty-candidate return at `task_executor.py:1690-1694`, not the native-prose return above it. G4’s pdf/doc pair is right for this slice.

Wrong or missing:

- **P8** bundles “vision on or off” into one expectation, `parser:naive/<layout>` only. Flag off: that token, `vision` false. Flag on with a valid ref: that token, and `vision` true, because settings are still returned. Flag on with a legacy ref or bm25: the parser token plus `vision:legacy_model` or `vision:sparse_mode`. “Only” is false for those last two fixtures.
- **P10** says the table equals `_supports_vision_sidecar_indexing`. A PDF with vision disabled is supported and the step does not run. The pin has to be `is_vision_enabled(effective) and _supports`.
- **Visual file, vision enabled.** No row. The fork supports `type == visual` without the flag (`:1077-1078`). After `vision:non_pdf` is removed, `unit.png` keeps `parser:naive/DeepDOC` only. With a valid ref, `vision` is true. The run still stops. `test_canonical_plan.py:559-561` is the pin that moves.
- **PDF regressions with no cell.** Parse reader `to_page > 100000` (the index reader pins `100001` at `test_canonical_index_vision.py:111`; the parse reader does not). PDF `layout_recognize=MinerU` stays `unsupported_parser_model` (`test_canonical.py:55-56`). PDF vision span `MaxVisionRangePages+1` stays refused (`vision_test.go:147`). Gateway `ToPage=100000000` on a page-unit attempt stays refused (`visiongateway_test.go:1014`).
- **EPUB whose `type` is not `doc`.** Plan and parse, as written, admit it. The index reader refuses `unsupported_type`.
- **Document opt-out.** Dataset vision on, document `enable_vision_rag: false`, flag on. Effective config disables vision. Text-only, no vision refusal. The PDF suite already pins this; the EPUB table does not.
- **`MAX_OUTPUT`.** §2.4 names the 64 MiB result cap. R4 pins only 2,048 objects and 32 MiB aggregate.
- **All images fail to load.** The fork raises at `task_executor.py:1695-1697`. No cell. The function is unchanged, so this is a gap in the pin list, not a new behavior.

Mutation-relevant pins that must stay, not just the new ones: a killed `PageUnits` default of false has to fail `TestNewValidatesTheVisionAttempt`’s unclamped case, and a PDF `to_page` of `100001` has to stay `task_pages` in both readers.

## What an implementer would trip on

Go learns the type from `in.Doc.Type`. Upload stores `doc` for `.epub` via `FilenameType` (`file.go:134-152`, `FileTypeDOC` is `"doc"` at `:33`). `planRecords` and `forkTask` copy that field (`runner.go:626`, `:651`). `PlanResult` does not (`plan.go:65-76`). `planEnvelope` requires exactly ten keys (`:175`). `runOnlyChecks` receives only `*PlanResult` (`runner.go:384`). `visionAttempt`’s parameters are scope, task id, range, collection, and `visionRun` (`:574`). The type has to be passed in from `Run` / `indexRange`. Adding it to the plan JSON breaks validation.

`PageUnits` has to land on both `forkrun.VisionAttempt` (`runner.go:90-102`) and `forkindex.Attempt` (`gateway.go:115-118`), and `newGateway` has to copy it (`sidecar.go:348-352`). Go’s zero value is false. A forgotten copy skips the span check and the page-id loop for every PDF vision attempt. Runner tests that only inspect `forkrun.VisionAttempt` stay green. Call sites that must pass the flag, because Go has no default arguments: `initVision` `:79`, `expectedVisionUnits` `:72`, `TestClassifyVisionUnitsFiltersStructuralPagesToTheRange`, `TestExpectedVisionUnitsMatchForkFixture`. Harnesses that construct the struct: `visiongateway_test.go:42` (`visionAttempt`), `vision_test.go:544`.

Waive only the span term (`ToPage-FromPage > 65536`). Keep `FromPage < 0` and `ToPage <= FromPage` refused for an EPUB. Tie that waiver to `PageUnits == false`, not to `type != pdf`. §4.1 and §4.2 disagree for `visual`: the queue gives those files the same sentinel (`task_service.py:690-691`), and §4.2 would still allocate page ids.

The page check in both readers runs before the name check (`canonical.py:123-127` then `:135`; `canonical_index.py:179` then `:184-188`). Special-casing `.epub` only in the name check leaves N4 and N8 in place. Match the fork’s `re.IGNORECASE` (`naive.py:1432`); the PDF check already uses `name.lower()`.

Pins that change:

- `test_canonical_plan.py:554` and `:556-561` drop `vision:non_pdf`. The flag-on docx at `:552-554` also flips `vision` to true when the ref is valid.
- `test_canonical_plan.py:632-635` stays a docx parser refusal. Do not point that fixture at an EPUB and expect admission.
- `test_canonical_index_vision.py:106-107` stays `unsupported_type` for `type=docx` and for `doc.txt`. Add an EPUB case beside it. Keep `:111` (`to_page=100001`) on the PDF request.
- `test_canonical.py:55-56` stays a PDF MinerU refusal.
- `vision_test.go:147` and `visiongateway_test.go:1014` stay refusals for page-unit attempts.
- `internal/forksettings/vision.go:22-24` does not emit `vision:non_pdf`. Dataset `VisionAdmission` is a different function. Leave it.
- R1’s “generated EPUB” has to be a zip with `META-INF/container.xml`, an OPF spine, and one XHTML item that contains text and an in-archive image. `parse_with_images` opens it with `zipfile.ZipFile` and does not catch `BadZipFile` (`epub_parser.py:110-114`). A short byte string fails the parse. The fork then drops images past 128 per spine item, 8 stacked, or 32 MiB raw (`epub_parser.py:52-54`, `:217-218`) and continues. The lab’s `ObjectCapture` fails the only range at 2,048 objects or 32 MiB aggregate. R4 is that gap.

## Findings

| Severity | File:line | Issue | Fix | Status |
|---|---|---|---|---|
| High | `design.md` §4.2; `runner.go:90-102`; `sidecar.go:345-352`; `gateway.go:115-118`; `visiongateway.go:59-79` | “The vision attempt” is two structs. `newGateway` copies pages and settings and will not copy a new field. A `bool` left false skips the span check and the page-id loop for PDFs. Runner-level tests do not call `initVision`. | Put `PageUnits` on both structs, copy it in `newGateway`, and set it true in `visiongateway_test.go:42` and `vision_test.go:544`. The unclamped `ToPage=100000000` case stays a refusal when the flag is true. | VERIFIED |
| High | `design.md` §4.1; `runner.go:384-390`; `plan.go:65-76`, `:175` | “The plan’s task type” is not on `PlanResult`. The result envelope is ten keys. The type is `in.Doc.Type`. | Pass `in.Doc.Type` into `runOnlyChecks` and `visionAttempt`. Do not add a plan field. | VERIFIED |
| Medium | `design.md` §1.1, §2.1, §3.1 | Plan and parse admit any type whose name ends in `.epub`. The index reader admits `type == "doc"` only. Upload stores `doc` (`file.go:148`), so a real upload agrees. A plan fixture with another type parses and then dies at `unsupported_type`. | One predicate on all three: `naive`/`general`, `type == "doc"`, case-insensitive `.epub`. | VERIFIED |
| Medium | `design.md` §4.1 and §4.2; `task_service.py:690-691`; `visionunits.go:48-50` | The span waiver is “type is not pdf”. Page ids are still allocated for visual. Visual files take the same sentinel task. This slice never admits them. Implementing both sentences as written allocates 100,000,000 ids if a later change does. | Waive the span exactly when `PageUnits` is false. | VERIFIED |
| Medium | `design.md` P8, P10; `canonical_plan.py:354-357`; `test_canonical_plan.py:552-561`; `task_executor.py:3260`, `:1077-1079` | P8’s “parser token only” is wrong when the flag is on and the ref is legacy or sparse is bm25, and it hides `vision: true` when the ref is valid. P10 drops the `is_vision_enabled` conjunct. A disabled PDF is supported and does not run the step. | Split P8 by flag and model. Pin P10 as enabled and `_supports`. Add the visual row. | VERIFIED |
| Medium | `design.md` shape table; `test_canonical.py:55-56`; `test_canonical_index_vision.py:111`; `vision_test.go:147`; `visiongateway_test.go:1014` | Nothing new keeps a PDF page above 100,000, a PDF MinerU layout, or a PDF vision span above 65,536 refused. The parse reader has no `100001` pin today. | Add those three regression cells and leave the existing tests in place. | VERIFIED |
| Low | `naive.py:1190-1201`, `:1432-1450`; `epub_parser.py:192-221`; `figure_parser.py:169-175`; `canonical_bootstrap.py:403`, `:191-193` | The EPUB branch reaches no vision model and no network call, so skipping `figure_description` is safe. A crafted OOXML embed member is re-chunked and can raise `SideEffectDenied` when `img2txt_id` is set. A normal EPUB has no such member. | No change required for this slice. Skip `extract_embed_file` for `.epub` if that fail-closed edge should not exist. | VERIFIED |
| Low | `design.md` §2.4 and R4; `canonical.py:23`, `:328` | The 64 MiB result cap is described and not pinned. Base64 of a near-32 MiB JPEG set plus chunk JSON can cross it. | One canonical unit expects `output_limit`. | VERIFIED |

**SHIP WITH FIXES.** Add the two-struct `PageUnits` copy, take the document type from `in.Doc.Type`, use one EPUB predicate, and correct P8 and P10 before implementation. The sentinel is the right range for the readers, the ledger, progress, and `checkRegionUnit`.
