# Review: adaptive_scope/enumeration.md (r1, Grok grok-4.7, TIER complex, 2026-10-30)

Verdict NOT READY for Leg B; Leg A verified. Findings verified by the main agent (spot checks: canonical_plan.py:374-377 parser pair, canonical_index.py:179-180 type check, runner.go:385-389 vision range cap) and applied to the enumeration.

I'll review the enumeration read-only: impact analysis first, then check every claim in §1 and §2 against the code.The plan admission gate and the vision gateway both look PDF-shaped. I'll read those functions and the fork's flag sites next.The enumeration’s PDF no-op claim holds on both the vendored executor and the production fork, and `vision:adaptive_scope` / `vision:non_pdf` are emitted only at L1–L3. The document is **NOT READY** as a Leg B brief: a non-PDF vision run is still stopped by the parser gate, the canonical and index type checks, and a task range of `(0, 100000000]` that the lab rejects above 100,000 pages (readers) and 65,536 pages (gateway).

## Impact checked

| Symbol | Definition | Callers (production path in bold) | What a change reaches |
|---|---|---|---|
| `VisionAdmission` | `internal/forksettings/vision.go:26` | **`decideForkVision`** `internal/service/dataset/fork_vision_settings.go:173`, called from `updateForkDatasetPass` `internal/service/dataset/fork_routes.go:473`; tests `vision_test.go:15`, `fork_vision_settings_test.go:199` | Dataset update only. No other production caller. |
| `vision_admission` | `vision_sidecar/canonical_plan.py:322` | **`admission`** `canonical_plan.py:380` | Plan and admit verdicts. |
| `admission` | `canonical_plan.py:361` | **`plan`** `:437`; **`judge`** `canonical_admit.py:84` | `run_plan_mode` `canonical.py:390`. Go does not reimplement the predicate; `forkrun.Runner.Run` forwards `plan.Refused`. |
| `vision_decision` | `canonical_index.py:432` | **`index`** `canonical_index.py:751`; tests | Whether index mode calls `run_vision_sidecar`. |
| `_supports_vision_sidecar_indexing` | `task_executor.py:1062` | **`do_handle_task`** `:3260` (call at `:3299`); **`vision_decision`** `:438`; `TaskHandler._run_standard_chunking_impl` `task_handler.py:1042` | Lab index mode uses `vision_decision`, then `executor.run_vision_sidecar` at `canonical_index.py:813`. It does not enter `TaskHandler`. |
| `run_vision_sidecar` | `task_executor.py:1631` | **`do_handle_task`** `:3300`; **`canonical_index.index`** `:813`; `task_handler.py:1050` | Same split: the lab’s vision step is the `canonical_index` call. |
| `_load_region_vision_units` | `task_executor.py:857` | **`build_vision_points`** `:1346` | Every vision build, including PDFs. |

`codegraph impact` on these names stays inside those functions, their tests, and `handle_task` / `run_plan_mode` / `run_index_mode`. No retrieval, answer, or grounding symbol calls `vision_adaptive_scope`.

## §1 A — PDF no-op, verified

The vendored body matches production (`/home/jo/rf/ragflow_p1/rag/svr/task_executor.py:1379-1384` is the same five lines; the lab copy is eleven lines earlier).

`_native_prose_context_pages` (`task_executor.py:1174-1203`) returns `(native - unresolved) & region_pages`, and `region_pages` is the third parameter. The skip call passes `native_pages` as that argument:

```1368:1373:vision_sidecar/vendor/rag/svr/task_executor.py
    if native_pages or vision_adaptive_scope(_effective_vision_parser_config(task)):
        proven_native_prose_pages = _native_prose_context_pages(chunks, source_pages, native_pages)
        skip_pages = proven_native_prose_pages - region_pages
```

The set subtracted on line 1373 is the caller’s `region_pages` from line 1350 (pages of region units), not the parameter. An empty `native_pages` makes the intersection empty, so `skip_pages` is empty and `rendered_units` is left as it is. A non-empty `native_pages` enters the branch with the flag either way, and the flag is not read again inside the branch. `_textual_only_pages` (`:1143`) is the old layout gate; the only caller is the unit test `test_textual_only_pages_classification`. For a PDF, B1 returns true from the type (`:1077-1078`) and B2 requires a type outside `{pdf, visual}` (`:1690`). The three reads are the only calls of `vision_adaptive_scope` in the vendored runtime. The `go_lab_rebase_prompt.md:1251` sentence that the fork “would only drop page units” describes the removed layout gate.

`vision_adaptive_scope` itself (`vision_rag.py:372-381`) is `bool(parser_config.get("vision_adaptive_scope", False))`, as §1 says.

## §2 — refusal sites

L1 (`canonical_plan.py:339-342`), L2 (the `vision:non_pdf` line beside it), and L3 (`vision.go:30-31`) are the only append sites of those two tokens. `Runner.Run` returns `ErrNotAdmitted` (`runner.go:40`, `:239-240`) with `plan.Refused` and does not add its own adaptive or non-PDF token. L4 is accurate: `vision_decision` (`canonical_index.py:432-455`) does not read the flag except through `_supports_vision_sidecar_indexing`, then `index` calls `run_vision_sidecar` at `:813`. L5 (`visionRunKeys`, `fork_vision_settings.go:89`) and L6 (`refuseUnsetVisionKeys`, `:110-131`, prompt `:1799-1805`) match the code. The form default and nullish schema are `form-defaults.ts:131` and `form-schema.ts:266`; nothing else under `web/src` mentions the key.

Pins that freeze the token: `vision_test.go:37-38`, `fork_vision_settings_test.go:336-337`, `test_canonical_plan.py:527` and `:543-544`. `test_canonical_admit.py:185` is one corpus input inside `"vision refusals"`; `test_verdicts_equal_plan_modes` asserts the worker matches `plan()`, so it moves with the plan function. `fork_settings_golden.json` and `fork_settings_corpus.json` contain the config key only. The refusal string `vision:adaptive_scope` is absent from both. Prompt lines `:1205`, `:1251`, and `:1799` say what the enumeration says.

L1–L3 are not the only stops on a non-PDF document. These also refuse one, and none of them is named in §2:

| Stop | Where | What it rejects |
|---|---|---|
| Parser pair | `canonical_plan.py:374-377` | Any document that is not `type == "pdf"` and a `.pdf` name. `FileType.PDF` is `"pdf"` (`vendor/api/db/__init__.py:41`). An EPUB (`type` `doc`, suffix `.epub`) is `parser:naive/DeepDOC` even with vision off (`test_canonical_plan.py:622-625`). |
| Parse reader | `canonical.py:123-127`, `:135` | `to_page > 100000` (`task_pages`); name not ending in `.pdf` (`unsupported_parser`). |
| Index reader | `canonical_index.py:179-180`, `:184-188` | Vision inputs with `type != "pdf"` or a non-`.pdf` name (`unsupported_type`, pinned at `test_canonical_index_vision.py:106-107`); same page cap, pinned by `to_page=100001` at `:110-111`. This runs before `vision_decision`. |
| Run cap | `runner.go:385-389` | When `plan.Vision` is set, any range longer than `MaxVisionRangePages` (`visiongateway.go:25`, `1 << 16`). Checked before the purge. |
| Gateway | `visiongateway.go:59-61` | Same bound inside `initVision`. |

## §4 item 4 — EPUB run path

Plan, if the refusals above were gone:

1. `runner.go:218-235` reads the whole source object and sends it on the plan request. `forkTask` (`:650-651`) sets `type` from the document row (`doc` for these EPUBs).
2. `queue_tasks` (`task_service.py:690-691`) gives a non-PDF, non-table document one task, `from_page` 0 and `to_page` `MAXIMUM_TASK_PAGE_NUMBER` (`common/constants.py:390-391` = 100,000,000). `PlanRecorder.ranges` (`canonical_plan.py:284-289`) records that pair with no upper bound. `test_non_pdf_and_resume` pins `(0, 100000000)`.
3. `runner.go:239-240` stops on any refusal. `runOnlyChecks` (`:385-389`) then rejects a vision range wider than 65,536 pages.
4. `canonicalRange` (`:331-338`) sends the same source and the task. `canonical.py:135` rejects a non-`.pdf` name before chunking. The page check at `:123-127` rejects `100000000` first.
5. If parse ran, `naive.py:1432-1450` takes the `.epub` branch and keeps embedded images. `tokenize_chunks_with_images` (`rag/nlp/__init__.py:1093`) calls `add_positions(d, [[ii] * 5])`, and `add_positions` (`:1655-1658`) stores page `ii + 1`. `ChunkService._prepare_docs_and_upload` (`chunk_service.py:263-264`) JPEG-encodes `image` through `image2id` (`base64_image.py:91-93`) and sets `img_id` to `{kb_id}-{chunk id}`. `ObjectCapture` (`canonical.py:207-225`) records those puts: at most 2,048 objects and 32 MiB total (`canonical.py:24-25`). `serialize_result` (`:303-305`) rejects an `img_id` that is not one of those objects.
6. `indexRange` (`runner.go:533-553`) puts those objects in `ObjectKeys` and, only when the plan said vision, attaches the full source, the keys, and the vision model together. `visionAttempt` (`:574-577`) sets the gateway range from the plan range and `GetObject` to the store.
7. `canonical_index.py:179` rejects the non-PDF vision input before `vision_decision`. Past that, `vision_decision:438` would run the step for `type == "doc"` only when the flag is on, and `:813` calls `run_vision_sidecar` with the source bytes.
8. `run_vision_sidecar` (`:1665-1668`) fails if the source is empty. `build_vision_points` (`:1286`) renders only `pdf` and `visual` (`_render_vision_units:1059` returns `[]` otherwise). The empty-render failure (`:1299`) is limited to those two types. `source_pages` is measured only for PDFs (`:1331`). Structural crops return nothing without a page image (`:787-788`). Region units still load (`:1346`).
9. `_region_chunk_candidates` (`:615-631`) keeps a chunk only when it has `img_id` and a 5-integer `position_int`. `_load_region_vision_units` (`:863-877`) reads that image with `settings.STORAGE_IMPL.get` via `id2image` (`base64_image.py:161-184`), which splits on the first hyphen. The unit’s `page_num_int` is `pages[0]`, else `positions[0][0]`. The EPUB test (`test_task_executor.py:910`) expects a real pseudo-page, `[7]`, not an absent page. Candidates with no loaded image are skipped; if any candidate existed and every image failed, B2 (`:1690-1694`) does not accept the empty result, because the candidate list is non-empty.
10. Index `Storage.get` (`canonical_index.py:391-394`) allows only `object_keys`. A miss raises `SideEffectDenied`, a `BaseException` (`canonical.py:35`). `id2image` catches `Exception` only, so a key that was not in the parse capture fails the vision step. Puts of page and structural images are JPEG-only and only for ids `imageUnit` knows (`visiongateway.go:482-497`). Region units are not put; `checkRegionUnit` (`:364-384`) requires the chunk’s own `img_id`.

Gateway admission of a vision point (`visiongateway.go:333-344`, `:375-376`): `page_num_int` must be one integer in `(FromPage, ToPage]`, and that page must equal `Chunk.RegionPage`. `regionPage` (`gateway.go:1073-1134`) is the same page choice and returns 0 when the row has none; `checkRegionUnit` then refuses the point. `classifyVisionUnits` (`visionunits.go:46-66`) also allocates one page-unit id per page in that half-open interval. The fork writes no page units for an EPUB, and the gateway does not require every admitted id to be written. It does require every written unit’s page to sit inside the range. Chunk pseudo-pages are `index + 1`. One canonical result holds at most `MAX_CHUNKS` (10,000, `canonical.py:26`), so those pages fit in a window the gateway can allocate, and they do not fit in the fork’s recorded `(0, 100000000]` once the lab caps are applied.

What already works for PDF region units, and is the same code an EPUB image would use: the region id `vision::{doc_id}::region::{chunk id}`, `image2id` during canonical `build_chunks`, `ObjectKeys` as the only readable set, and `checkRegionUnit` when the chunk has an `img_id` and a non-zero page inside the range. What assumes a PDF: the plan’s pdf predicate, both readers’ name or type checks, PDF page splitting (the EPUB sentinel range), gateway page-unit allocation and `visionPage`, and `_render_vision_units` / structural crops / `inspect_pdf_regions`. The last three already no-op for `type == "doc"`; they are not the blocker.

## Other traps

`grouping_effective_parser_config` (`element_grouping.py:54-57`) clears `children_delimiter` only when the filename matches its PDF regex. A non-empty delimiter on an EPUB still becomes `parent_chunks` (`canonical_plan.py:425-426`). `figure_description` (`:414-415`) fires for layout `DeepDOC` plus a tenant `img2txt_id` with no pdf test. Whether the TCM tenant sets `img2txt_id` was not checked; there is no database access here. The captured profile snippet in the r34 gate notes has an empty `children_delimiter`.

B2 accepts zero points only when there are no region candidates. An EPUB whose images lack a 5-tuple position indexes text-only and succeeds. An EPUB whose images have positions but fail `object_read` fails the range.

`VisionAdmission`’s only production caller is the dataset update. A create path does not call it. The null rule still refuses a null or absent flag on any vision-key change (`fork_vision_settings.go:122-131`).

## Findings

| Severity | File:line | Issue | Fix | Status |
|---|---|---|---|---|
| High | `canonical_plan.py:374-377`; `canonical.py:135`; `canonical_index.py:179-180` | Lifting L2 leaves three PDF gates. An EPUB is `parser:…`, then `unsupported_parser`, then `unsupported_type`. | Leg B has to admit this parser pair and both readers together. L2 alone does not reach `run_vision_sidecar`. | VERIFIED |
| High | `task_service.py:690-691`; `constants.py:390-391`; `canonical.py:123-127`; `runner.go:385-389`; `visiongateway.go:59-61` | The non-PDF plan range is `(0, 100000000]`. Readers reject `to_page > 100000`. A vision run rejects a span over 65,536 before any parse. | Give the EPUB task a window that contains every chunk pseudo-page and fits both caps. Do not allocate one gateway page-unit id per page of the fork sentinel. | VERIFIED |
| High | `visiongateway.go:333-344`, `:375-376`; `task_executor.py:877` | The gateway admits no vision unit without a page in `(FromPage, ToPage]`. Region units always carry `page_num_int`. | Keep the fork’s pseudo-page. A page-less payload is refused. The window has to cover `index + 1` from `add_positions`. | VERIFIED |
| Medium | `task_executor.py:630-631`; `rag/nlp/__init__.py:1093`, `:1655-1658`; `naive.py:1432-1450` | “Page-less” in the fork comment means “no rendered page.” EPUB image chunks still get page `chunk_index + 1`. Chunks without a 5-tuple never become candidates, so B2 ends the vision step with zero points. | Treat a position-less image as text-only success. Do not expect a vision point for it. | VERIFIED |
| Medium | `canonical_index.py:391-394`; `canonical.py:35`; `base64_image.py:178-184`; `canonical.py:221` | Region `get` is the PDF path and works for any captured `img_id`. A key outside `object_keys` is a `BaseException` and fails the range. The parse capture also caps the range at 2,048 objects and 32 MiB total. | Reuse `ObjectKeys`. Budget EPUB images against that aggregate cap. | VERIFIED |
| Medium | `canonical_plan.py:414-415`, `:425-426`; `element_grouping.py:54-57` | `figure_description` and `parent_chunks` are not pdf-scoped. Grouping clears the child delimiter only for PDF names. | Check both on the TCM profile before calling L2 the last admission refusal. `img2txt_id` was not read here. | VERIFIED code; TCM `img2txt_id` SUSPECTED |
| Low | `go_lab_rebase_prompt.md:1251`; `task_executor.py:1143` | The recorded deviation still says the fork drops page units for the flag. That function has no production caller, and §1 A is the live behavior. | Replace that sentence when L1 and L3 are dropped, or Leg A will be described as a behavior change it does not make. | VERIFIED |
| Low | `test_canonical_admit.py:185`; golden and corpus JSON | Those files do not assert the refusal token. The pins that do are `test_canonical_plan.py:527`, `:543-544`, `vision_test.go:37-38`, `fork_vision_settings_test.go:336-337`. | Change those four. The admit corpus follows `plan()`. | VERIFIED |
| Low | `task_executor.py:857` vs enumeration `:855-885` | The loader starts at 857 and returns at 897. The `get` is line 866. | Cite 857-897. | VERIFIED |

**NOT READY.** Leg A’s no-op and the L1/L3 pin list are verified and are a small change once the stale “drop page units” line is corrected. Leg B cannot be implemented from §3 as written: the next walls are the parser and reader type checks and the `100000000` page sentinel, and the gateway will refuse a region unit that has no page inside the task window.
