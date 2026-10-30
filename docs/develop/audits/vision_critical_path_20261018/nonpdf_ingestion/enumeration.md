# Lab ingestion of non-PDF documents (enumeration, 2026-10-30)

Enumeration only (first-shot rule: reviewed before any design or code). Operator decision 2026-10-30: build lab
ingestion of non-PDF documents now, including the adaptive-scope region-only vision leg (Leg B of
`../adaptive_scope/enumeration.md`, whose review `../adaptive_scope/review_enumeration_r1.md` §4 traced the EPUB
path; this document builds on it). Known and accepted: TCM's 21 EPUBs still cannot be re-parsed in the lab after
this item, because TCM also enables `artifact_enrichment` and `visual_graph` (`canonical_plan.py:397-403`, deferred
refusals); the item serves datasets without those stages and moves the lab toward fork parity.

## 1. Fork behavior (vendored = production for these lines unless noted)

- **Tasks.** `queue_tasks` (`vendor/api/db/services/task_service.py:690-691`) gives a document that is neither PDF
  nor table one task with `from_page 0`, `to_page MAXIMUM_TASK_PAGE_NUMBER` (100,000,000,
  `common/constants.py:390-391`). The plan's `PlanRecorder.ranges` (`canonical_plan.py:284-289`) records it;
  `test_non_pdf_and_resume` pins `(0, 100000000)`.
- **Parse.** `naive.chunk` (`vendor/rag/app/naive.py:1152`) branches on the file name: `.docx` `:1210`, `.pdf`
  `:1253`, `.csv/.xlsx?` `:1317`, text/code `:1360`, `.md/.markdown/.mdx` `:1367`, `.htm/.html` `:1424`, `.epub`
  `:1432` (`EpubParser().parse_with_images`: text sections plus embedded images; stdlib + PIL, no new runtime
  dependency), `.json/.jsonl/.ldjson` `:1452`, `.doc` `:1460`. A non-PDF branch ignores `from_page`/`to_page`.
- **Positions of non-PDF chunks.** `tokenize_chunks_with_images` (`vendor/rag/nlp/__init__.py:1093`) calls
  `add_positions(d, [[ii] * 5])` and `add_positions` (`:1655-1658`) stores page `ii + 1`: each chunk's pseudo-page
  is its index + 1. Image chunks are JPEG-encoded and stored through `image2id` (`img_id = {kb_id}-{chunk id}`,
  `chunk_service.py:263-264`, `base64_image.py:91-93`).
- **Vision for a non-PDF.** `vision_required = enabled and _supports_vision_sidecar_indexing(task)`
  (`task_executor.py:3260`); `_supports…` (`:1062-1079`) is true for PDF/VISUAL tasks and, for any other type, only
  when the effective `vision_adaptive_scope` is on. Without the flag a non-PDF in a vision dataset runs **text-only**.
  With it, `run_vision_sidecar` → `build_vision_points` renders nothing (`_render_vision_units:1059` returns `[]` for
  non-PDF/VISUAL), measures no `source_pages` (`:1331`), builds no structural crops without a page image
  (`:787-788`), and loads region units (`_load_region_vision_units` `:857-897`) from chunks that have an `img_id` and
  a 5-integer `position_int` (`_region_chunk_candidates` `:615-631`); a unit's `page_num_int` is the chunk's
  pseudo-page. No candidate → no points accepted (`:1687-1693`); candidates whose images all fail to load → "Vision
  RAG is enabled but no vision points were generated." raises.

## 2. Lab stops on a non-PDF document, in run order

| # | Site | Stop |
|---|---|---|
| N1 | `canonical_plan.py:372-377` (`admission`) | parser pair requires `type == "pdf"` and a `.pdf` name → `parser:<id>/<layout>` for every non-PDF, vision or not (`test_canonical_plan.py:622-625`) |
| N2 | `canonical_plan.py:339-340` (`vision_admission`) | `vision:non_pdf` whenever the effective config enables vision — stricter than the fork, which runs a non-PDF text-only without the flag |
| N3 | `internal/ingestion/forkrun/runner.go:383-391` (`runOnlyChecks`) | with `plan.Vision`, any range wider than `MaxVisionRangePages` (65,536; `forkindex/visiongateway.go:25-29`) |
| N4 | `vision_sidecar/canonical.py:123-127` (parse reader) | `to_page > 100000` → `task_pages` (the fork sentinel is 100,000,000) |
| N5 | `vision_sidecar/canonical.py:135-136` | `parser_id` naive/general **and a `.pdf` name** → else `unsupported_parser` |
| N6 | `vision_sidecar/canonical.py:138-139` | `layout_recognize` must be a local layout parser (irrelevant to non-PDF branches, but still checked) |
| N7 | `vision_sidecar/canonical_index.py:179-180` (index reader, vision inputs) | `type != "pdf"` or a non-`.pdf` name → `unsupported_type` (`test_canonical_index_vision.py:106-107`) |
| N8 | `vision_sidecar/canonical_index.py:184-188` | same 100,000 page cap (`test_canonical_index_vision.py:110-111`) |
| N9 | `internal/ingestion/forkindex/visiongateway.go:59-61` (`initVision`) | range wider than 65,536 |
| N10 | `forkindex/visionunits.go:46-50` (`classifyVisionUnits`) | allocates one page-unit id per page of `(FromPage, ToPage]` — 100,000,000 ids for the sentinel |
| N11 | `forkindex/visiongateway.go:333-344`, `:375-376` | a vision point's `page_num_int` must be one page inside `(FromPage, ToPage]` and equal the chunk's `RegionPage` (`gateway.go:1069`, `:1073-1134`) |

Not stops (verified): the text index gateway does not range-check text chunks (only vision points carry the
window check); `runner.go` progress lines print the range as the fork does ("Page(1~100000000)"); the TOC point
already uses page `[100000000]` (`forkindex/toc.go:358-359`).

Capacity bounds that a non-PDF can hit: `MAX_CHUNKS` 10,000 per canonical result, `MAX_OBJECTS` 2,048 and
`MAX_OBJECT_BYTES` 32 MiB aggregate per range (`canonical.py:24-26`, `ObjectCapture` `:207-225`) — an EPUB is one
range, so its whole image set must fit; `MaxObjectBytes` 32 MiB per object in the gateway
(`visiongateway.go:19`).

Other refusals that are not PDF-scoped and apply equally to non-PDF documents: `figure_description` (layout DeepDOC
plus a tenant `img2txt_id`, `canonical_plan.py:411-415`), `parent_chunks` (`:417-426`; element grouping clears the
child delimiter only for PDF names, `vendor/rag/flow/…/element_grouping.py:54-57`), `llm_extras`, `raptor`,
`structure_compile`, `artifact_enrichment`, `visual_graph`.

## 3. Options (for the design, not decided here)

- **Scope of formats.** (a) EPUB only (the adaptive-scope leg's stated case, TCM's format); (b) every `naive`
  branch (docx, csv/xlsx, text/code, md, html, epub, json, doc). Each branch's runtime dependencies in the lab image
  and its object behavior (images) must be listed before (b) is chosen.
- **Range.** Keep the fork's `(0, 100000000]` task (the ledger row, progress text and the TOC page already use the
  sentinel) and lift the readers' 100,000 cap for non-PDF tasks only; for vision, bound the gateway window by the
  chunks instead of the range (region units only: pages `1..len(chunks)`, ≤ `MAX_CHUNKS`), and allocate no page-unit
  ids for a non-PDF (N10) — or clamp the lab task to `(0, MAX_CHUNKS]` (diverges from the fork's task row).
- **Vision gate (N2).** Mirror the fork exactly: a non-PDF runs vision iff `_supports_vision_sidecar_indexing`
  (i.e. iff adaptive scope), text-only otherwise; `vision:non_pdf` disappears for naive non-PDF documents. VISUAL
  (image files) is a different parser (`picture`) and stays out of scope.
- **Admission order.** N1/N5/N7 must change together (plan, parse reader, index reader), or a document admitted by
  the plan fails in a reader.

## 4. Facts to settle in review

1. The vendored `naive.chunk` non-PDF branches' imports and their presence in the lab image (`/lab-python`), at
   least for EPUB.
2. Whether anything in Go (`forkrun`, `forkindex`, document/ledger code) or the sidecar reads a page count, a PDF
   page split or `pages` config for a non-PDF task, beyond N1-N11.
3. Whether region-unit object reads (`canonical_index.py:391-394`, `object_keys`) and the gateway's region-unit
   check (`checkRegionUnit`, `visiongateway.go:364-384`) need any change for EPUB image chunks.
4. Whether the plan's `effective_vision_config` + `_supports_vision_sidecar_indexing` can be evaluated in plan mode
   (it imports no executor today, `9c9aa99f5` notes: "plan mode does not import the executor").

## Review r1 amendments (`review_enumeration_r1.md`, Grok, READY WITH FIXES)

- N1's pin is `test_canonical_plan.py:632-635` (`unit.docx`, `doc_type="doc"`, pages `(0, 100000000)`, refused
  `["parser:naive/DeepDOC"]`, vision off); with vision on the list also carries `vision:non_pdf` (`:341`). The task
  pages come from `new_task` in `_queue_tasks` (`task_service.py:585`, `:637-638`, `:690-691`). Citation fixes:
  no-point success `task_executor.py:1690-1694`, the raise `:1695-1697`; vision span `runner.go:385-389`; N9 runs
  only with a vision collection (`gateway.go:256-259`); N10 is unreachable while N3/N9 stand.
- §1 page rule: `index + 1` holds for the three `[[ii] * 5]` tokenizers (EPUB, docx, text-like); csv/xlsx positions
  are `(sheet_idx, row_idx, row_idx, col_min, col_max)` (`excel_parser.py:316`), page = `sheet_idx + 1`.
- §1 EPUB imports: stdlib + PIL + `RAGFlowHtmlParser` (`bs4`, `chardet`); all present in the lab site-packages and
  already loaded with `naive` today; `ebooklib` is not used. Other branches (docx: python-docx, pandas; csv/xlsx:
  pandas, openpyxl; md: markdown and **remote image fetch via `requests`** `naive.py:1002-1035`; html: bs4; json:
  stdlib; `.doc`: tika, server not checked) — see the review's table.
- Image budget: the fork's EPUB parser silently drops images past 128 per spine item, 8 stacked per section or 32 MiB
  raw (`epub_parser.py:52-54`, `:150-167`, `:217-218`); the lab's `ObjectCapture` fails the whole (only) range at
  2,048 objects or 32 MiB aggregate (`canonical.py:24-26`, `:221-222`, `SideEffectDenied` is a BaseException), and the
  result is also bounded by `MAX_OUTPUT` 64 MiB after base64 (`canonical.py:23`, `:328`). `image2id` fails closed on a
  JPEG encode error (`base64_image.py:38`).
- §4 answers: (1) above; (2) nothing beyond N1-N11 reads a page count, PDF split or `pages` for a non-PDF task
  (upload stores `doc` for `.epub`, `file.go:144-152`; `forkrun` copies the type and plan range; the ledger's
  `int64` pages hold the sentinel, and `ledgerID` hashes the bounds, `runner.go:672-674`); (3) region object reads
  and `checkRegionUnit` need no EPUB-specific change — an image chunk with `img_id` and a 5-integer position takes
  the PDF region path, only the window (N11) must contain each chunk's `index + 1`; (4) plan mode can evaluate the
  fork's gate without the executor: `type in {pdf, visual}` or the effective `vision_adaptive_scope`
  (`effective_vision_config` is pinned equal to the executor's, `test_canonical_plan.py:611-612`).
- `figure_description` (DeepDOC + tenant `img2txt_id`) guards branches that call `VisionFigureParser` under the
  parse-mode `LLMBundle` deny (PDF DeepDOC, docx `naive.py:1236`, markdown `:1382-1410`); the EPUB branch never calls
  it.
