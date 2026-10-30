# Review: nonpdf_ingestion/enumeration.md (r1, Grok grok-4.7, TIER complex, 2026-10-30)

Verdict READY WITH FIXES; all findings applied as amendments in the enumeration.

I'll review the non-PDF enumeration read-only: impact analysis first, then check every §1–§2 claim and the §4 questions against the code.The enumeration is **READY WITH FIXES**. The N1–N11 peel order matches the code, and nothing else on the fork path counts PDF pages or splits a non-PDF task. Fix the wrong test citation, the spreadsheet page claim, and the image-cap failure mode before a design treats §1–§2 as exact.

## Impact checked

`codegraph impact` / `callers`. There is no `read_request` in `canonical_index.py`. The index reader is `read_index_request` (`canonical_index.py:196`), which calls `_read_vision_inputs` (`:153`). `codegraph impact read_request -f canonical_index.py` does not match that file; other `read_request` definitions are `canonical.py:90`, `canonical_query.py:233`, and `canonical_validate.py:100`.

| Symbol | Definition | Callers | What a change reaches |
|---|---|---|---|
| `admission` | `canonical_plan.py:360` | `plan` `:429`; `judge` `canonical_admit.py:84` | `run_plan_mode` `canonical.py:390`. Go does not reimplement it. `Runner.Run` returns `plan.Refused` at `runner.go:239-240`. |
| `vision_admission` | `canonical_plan.py:322` | `admission` `:379` only | Same plan verdict. |
| `read_request` | `canonical.py:90` | `main` `:398`; `test_canonical.py` | Parse mode only. Plan uses `read_plan_request`. Lifting admission does not lift this reader. |
| `read_index_request` / `_read_vision_inputs` | `canonical_index.py:196` / `:153` | `run_index_mode` `canonical.py:379`; index tests | Every index request. The `type` / 100,000-page checks run only when vision fields are all present (`:157-158`). |
| `runOnlyChecks` | `runner.go:384` | `Runner.Run` `:248` | `runForkDocument` `fork_document.go:218`. Vision span check only when `plan.Vision`. |
| `initVision` | `visiongateway.go:54` | `Gateway.New` `gateway.go:256-259` | Only when `VisionCollection != ""`. Text-only `New` does not allocate page units. |
| `classifyVisionUnits` | `visionunits.go:46` | `initVision` `:79`; `expectedVisionUnits` `:71`; unit tests | Page-unit map for that vision gateway. |
| `checkRegionUnit` | `visiongateway.go:367` | `checkVisionPoint` `:309-310` | Region points only. Returns before `checkStoredImage`. |

No retrieval, answer, or grounding symbol calls these.

## §1 and §2

Fork behavior that matches the code:

- A non-PDF, non-table document gets one task. The `else` is `_queue_tasks` `task_service.py:690-691`. `from_page` 0 and `to_page` `MAXIMUM_TASK_PAGE_NUMBER` are set in `new_task` at `:637-638`, not on those two lines. `queue_tasks` (`:585`) only wraps `_queue_tasks`. `MAXIMUM_PAGE_NUMBER` is 100,000 and `MAXIMUM_TASK_PAGE_NUMBER` is that times 1,000 (`constants.py:390-391`). `PlanRecorder.ranges` (`canonical_plan.py:284-289`) records the pair with no 100,000 cap. `test_non_pdf_and_resume` pins `(0, 100000000)` at `test_canonical_plan.py:634`.
- `naive.chunk` is `:1152`. The branches are `.docx` `:1210`, `.pdf` `:1253`, `.(csv|xlsx?)$` `:1317`, text/code `:1360`, `.(md|markdown|mdx)$` `:1367`, `.(htm|html)$` `:1424`, `.epub` `:1432`, `.(json|jsonl|ldjson)$` `:1452`, `.doc` `:1460`. None of those non-PDF branches pass `from_page` / `to_page` into the parser. The PDF branch does (`:1285-1286`). `pages` and `task_page_size` are read only inside `doc["type"] == FileType.PDF` (`task_service.py:644-680`).
- EPUB images go through `tokenize_chunks_with_images` (`rag/nlp/__init__.py:1092` calls `add_positions(d, [[ii] * 5])`). `add_positions` (`:1655-1658`) stores page `pn + 1`. The same `[[ii] * 5]` fallback is `tokenize_chunks` `:976` (text, html, json, `.doc`, imageless EPUB/markdown) and `doc_tokenize_chunks_with_images` `:1067` (docx). It is not universal: see the spreadsheet finding.
- JPEG encode is `base64_image.py:91-93`. `img_id = f"{bucket}-{objname}"` is `:140`, written from `chunk_service.py:264` with the chunk id and `kb_id`. The citation `:91-93` is the encode, not the id.
- `vision_required` is `task_executor.py:3260`. `_supports_vision_sidecar_indexing` (`:1062-1079`) is true for `pdf` and `visual`, and otherwise only when `vision_adaptive_scope` is on. Without the flag, `:3261-3264` logs and does not call `run_vision_sidecar`. With it, `_render_vision_units` returns `[], {}` at `:1059` for any other type. `source_pages` is measured only when `type == pdf` (`:1331`). Structural crops return nothing without a page image (`:787-788`). Region candidates need `img_id` and a 5-integer `position_int` (`:615-631`). The unit page is `pages[0]` else `positions[0][0]` (`:869-877`). No candidates and adaptive scope: return at `:1690-1694`. Candidates whose images all fail to load: raise at `:1695-1697`. The citation `:1687-1693` is the native-prose message plus the start of that condition. The behavior described is right.

Lab stops, in the order a document actually hits them:

Today `admission` collects every refusal and `Runner.Run` returns at `runner.go:239-240` before `runOnlyChecks`. A current non-PDF dies on the plan list. N3–N11 are the walls behind that return.

| Stop | Claim | Evidence |
|---|---|---|
| N1 | Parser pair requires `type == "pdf"` and a `.pdf` name, token `parser:<id>/<layout>` | `canonical_plan.py:373-376`. `FileType.PDF` is `"pdf"` (`api/db/__init__.py:41`). |
| N2 | `vision:non_pdf` when vision is enabled | `canonical_plan.py:337-341`. The fork runs text-only when the flag is off (`task_executor.py:3260-3264`). |
| N3 | Vision range wider than 65,536 | Check is `runner.go:385-389`, not `:383`. `MaxVisionRangePages` is `1 << 16` (`visiongateway.go:25-29`). `>` so 65,536 is allowed. |
| N4 | `to_page > 100000` → `task_pages` | `canonical.py:123-127`, both `from_page` and `to_page`. This runs before N5. |
| N5 | naive/general and a `.pdf` name, else `unsupported_parser` | `canonical.py:135-136`. |
| N6 | `layout_recognize` must be DeepDOC or Docling | `canonical.py:138-139`. The EPUB branch never reads it. The check still runs. |
| N7 | Vision inputs: `type != "pdf"` or a non-`.pdf` name → `unsupported_type` | `_read_vision_inputs` `canonical_index.py:179-180`. Pins at `test_canonical_index_vision.py:106-107` (`type="docx"`, and name `doc.txt`). |
| N8 | Same 100,000 cap | `canonical_index.py:184-188`. Pin `to_page=100001` at `test_canonical_index_vision.py:111`. |
| N9 | Gateway range wider than 65,536 | `visiongateway.go:59-61`, and only if `VisionCollection != ""` (`gateway.go:256-259`). |
| N10 | One page-unit id per page of `(FromPage, ToPage]` | `visionunits.go:48-50`. Unreachable while N3 and N9 stand: `initVision` checks the span at `:59` before `:79`. |
| N11 | `page_num_int` is one integer in `(FromPage, ToPage]` and equals `Chunk.RegionPage` | `visionPage` `visiongateway.go:333-344`; equality at `:375-376`. `RegionPage` is set at `gateway.go:1069` by `regionPage` `:1076-1135` (0 when the row has no page, or the page does not fit in an int32). |

Not stops, confirmed: text upserts do not compare chunk pages to the task window (`gateway.go` has no such check; `regionPage` feeds the vision region check). Progress text is `Page(%d~%d)` at `runner.go:303` and `:314`, so a sentinel range prints `Page(1~100000000)`. The TOC point must be `page_num_int == [100000000]` (`toc.go:358-359`; `tocPageNum`).

The prose after the table is right that these are not PDF-scoped: `raptor` `:388-390`, `structure_compile` `:395-396`, `artifact_enrichment` `:399-400`, `visual_graph` `:403-404`, `llm_extras` `:407-408`, `figure_description` `:413-414`, `parent_chunks` `:424-425`. `grouping_effective_parser_config` clears `children_delimiter` only when the PDF filename regex matches (`element_grouping.py:54-57`).

The N1 pin citation does not. `test_canonical_plan.py:622-625` is inside `test_plan_flag_equals_index_mode_decision` and plans `pdf_bytes(3)` with `type: "pdf"`. The non-PDF pin is `:632-635`: `unit.docx`, `doc_type="doc"`, pages `(0, 100000000)`, `refused == ["parser:naive/DeepDOC"]`. That fixture has vision off. It does not show an EPUB, and it does not show the vision-on list, which would also contain `vision:non_pdf` (`:341`) after the parser token.

## §4

**1. Imports, and the lab site-packages.** EPUB does not import `ebooklib`. That directory is absent under `.runtime/vision/site-packages`. `EpubParser.parse_with_images` (`epub_parser.py:95`) uses the stdlib (`zipfile`, `xml.etree`, `html`, `posixpath`) and `PIL.Image` (`:26`). It then calls `RAGFlowHtmlParser` (`:123`, `:136`). That module imports `bs4` and `chardet` (`html_parser.py:22-23`). `naive.py:47` already imports `EpubParser` and `HtmlParser` at load, and `:32` imports PIL, so a process that imports `naive` for PDFs already loaded them. Present in the lab site-packages: `PIL`, `bs4`, `chardet`, `soupsieve`. "stdlib + PIL, no new runtime dependency" is true only relative to that existing import. The EPUB branch itself also needs BeautifulSoup and chardet.

Other naive branches, for option (b):

| Branch | Imports the branch actually executes | In lab site-packages |
|---|---|---|
| `.docx` `:1210` | `python-docx` (module import `:26`; `docx_parser.py:17`) and `pandas` (`docx_parser.py:19`). `to_markdown` lazy-imports `mammoth` and `markdownify` (`naive.py:853-854`); `chunk` does not call it. | `docx`, `pandas`, `mammoth`, `markdownify` all present |
| `.csv`/`.xlsx` `:1317` | `pandas`, `openpyxl` (`excel_parser.py:19-20`). `TCADP Parser` is a separate layout; N6 refuses it before parse. | `pandas`, `openpyxl` present |
| text/code `:1360` | `TxtParser`, no extra third-party import | — |
| markdown `:1367` | `markdown` (`markdown_parser.py:21`). `load_images_from_urls` lazy-imports `requests` (`naive.py:1002`) and HTTP GETs image URLs (`:1035`). | `markdown`, `requests` present |
| html `:1424` | `HtmlParser`: `bs4`, `chardet` | present |
| json `:1452` | stdlib `json` (`json_parser.py:21`) | — |
| `.doc` `:1460` | lazy `from tika import parser` (`:1464`). `extract_embed_file` can use `olefile` for OLE (`file_utils.py:133`). | `tika` and `olefile` packages are present. A running Tika server was not checked. |

`deepdoc.parser.__init__` also imports `ppt_parser`, which imports `pptx`. That package is present. It is on the PDF import path, not an EPUB branch import.

**2. Page count, PDF split, or `pages` for a non-PDF task.** Nothing beyond N1–N11.

`PdfParser.total_page_number`, `parser_config["pages"]`, and `task_page_size` run only in the PDF arm (`task_service.py:644-680`). Type `doc` and type `epub` both fall through to the single sentinel task. Upload stores `doc` for an EPUB: `document_upload.go:268` calls `FilenameType`, and `file.go:144-152` lists `epub` among the doc extensions. `GetFileType` returns `FileTypeEPUB` (`file.go:108-109`) and is not the upload classifier.

`forkrun` copies `in.Doc.Type` and the plan range (`runner.go:626-627`, `forkTask` `:650-653`, ledger `:282-285`). It does not open the file as a PDF. `planConfigs` (`:606-609`) uses the fork profile or `fork_document_config`, not the Go pipeline page cap in `parser_page_cap.go`. A `pages` key stored on that config is ignored by `_queue_tasks` when `type != "pdf"`. `forkindex` computes `RegionPage` for vision checks and allocates page units only inside `initVision`. `read_plan_request` has no page cap.

**3. Region object reads and `checkRegionUnit`.** No EPUB-specific change. An image chunk that already has `img_id` and a 5-integer position uses the PDF region path.

`indexRange` puts canonical objects on the attempt and, when the plan said vision, on `ObjectKeys` (`runner.go:533-536`, `:547-552`). Index `Storage.get` allows only that set (`canonical_index.py:391-394`); a miss is `SideEffectDenied`. `id2image` splits on the first hyphen (`base64_image.py:155-179`). Dataset ids are 32-character hex (`dataset.go:142`; `get_uuid` is `uuid.uuid1().hex` at `misc_utils.py:37-38`). Chunk ids are xxh64 hex (`chunk_identity.py:38`). The composite `{kb_id}-{chunk_id}` splits back into the captured pair.

`checkRegionUnit` (`visiongateway.go:367-384`) requires scope `region`, the chunk's own id, `RegionPage != 0` and equal to the point page, and `img_id` equal to the chunk's. It does not put an object. The page still has to lie in `(FromPage, ToPage]` (`visionPage` `:333-344`). That is N11. A window that contains each chunk's `index + 1` satisfies it. A point with no page is refused because `regionPage` returns 0 and `:375` rejects 0.

**4. Evaluating the fork gate in plan mode.** Yes, without importing the executor. `load_plan_modules` loads `vision_rag` and `task_service`, not `rag.svr.task_executor` (`canonical_bootstrap.py:561-568`). `effective_vision_config` (`canonical_plan.py:306-319`) is pinned equal to `_effective_vision_parser_config` (`test_canonical_plan.py:611-612`). `vision_adaptive_scope` is `bool(parser_config.get("vision_adaptive_scope", False))` (`vision_rag.py:372-381`), and that key is in `VISION_PARSER_CONFIG_KEYS` (`:306`), so the effective config carries the dataset value. `_supports_vision_sidecar_indexing` (`task_executor.py:1077-1079`) is `type in {pdf, visual}` or that flag on the effective config. `FileType` comes from `task_service`, which plan mode already loads. Calling the executor function would import `task_executor.py`. The expression does not need to. The commit note was not opened; the module list matches it.

## Other traps

Image caps. The fork EPUB parser silently skips images after 128 per spine item, 8 stacked on one section, or 32 MiB raw (`epub_parser.py:52-54`, `:150-152`, `:165-167`, `:217-218`). A spine item with no text sections drops its images (`:143-144`). `tokenize_chunks_with_images` also drops an empty text (`rag/nlp/__init__.py:1087-1088`). The lab capture then fail-closes the whole range: `ObjectCapture.put` raises `SideEffectDenied("object_limit")` when the object count hits 2,048 or the sum of bytes exceeds 32 MiB (`canonical.py:24-26`, `:221-222`). `SideEffectDenied` is a `BaseException` (`:35-36`), so the fork's `except Exception` handlers do not swallow it. One EPUB is one range (`:690-691`), so one oversized JPEG set fails the document. The gateway's 32 MiB figure (`visiongateway.go:19-20`) is per object, on get and on vision put. Region units are not put. `image2id` defaults to `fail_closed=True` (`base64_image.py:38`), and the chunk upload does not pass `False` (`chunk_service.py:264`), so a JPEG encode failure fails the task too.

`MAX_OUTPUT` is 64 MiB (`canonical.py:23`, `:328`). The result base64-encodes every captured object. A capture near 32 MiB of JPEG plus chunk JSON can approach that second cap. That limit is not in §2.

Ledger and progress. `entity.Task.FromPage` and `ToPage` are `int64`; the column default for `to_page` is already 100,000,000 (`task.go:25-26`). The sentinel fits. `progress_msg` is `longtext` (`:32`). The `Page(1~100000000)` strings are progress-sink events (`runner.go:303`, `:314`; `fork_document.go:196-198`), not that column. A rerun purges the previous document before writing a new ledger (`runner.go:257-267`). The lab does not reuse chunk ids. The fork skips reuse only for vision documents (`task_service.py:722-732`). `ledgerID` hashes the bounds (`runner.go:672-674`), so clamping `(0, 100000000]` to `(0, MAX_CHUNKS]` changes the id. `test_non_pdf_and_resume` is a docx plan range plus a resume-parser PDF (`test_canonical_plan.py:632-641`), not incremental resume.

`figure_description` still refuses an EPUB when layout is DeepDOC and the tenant `img2txt_id` is non-empty (`canonical_plan.py:413-414`). The EPUB branch never calls `VisionFigureParser`. Docx does (`naive.py:1236`), and markdown does when a vision model resolves (`:1382-1410`). Both catch `Exception`. `LLMBundle` is `deny` in parse mode (`canonical_bootstrap.py:403`), and `deny` raises `SideEffectDenied`. That is why the plan refusal has to stay for those branches. It is not evidence the EPUB parser calls a vision model.

For option (b), markdown `load_images_from_urls` performs `requests.get` (`naive.py:1035`). That is outside the figure-description gate. Spreadsheet rows are not index-pages: `excel_parser.py:316` stores `(sheet_idx, row_idx, row_idx, col_min, col_max)`, and `add_positions` turns `sheet_idx` into the page. Those chunks usually have no `img_id`, so they are not region candidates. A design that assumes every naive chunk's page is `index + 1` is wrong for csv/xlsx.

`extract_embed_file` opens an EPUB as a zip and looks only for Word/Excel/PowerPoint embed directories (`file_utils.py:115-129`). A normal EPUB returns no embeds and does not count pages.

## Findings

| Severity | File:line | Issue | Fix | Status |
|---|---|---|---|---|
| Medium | `enumeration.md` §2 N1; `test_canonical_plan.py:622-625` vs `:632-635` | N1 cites the PDF vision-flag test. The non-PDF pin is `unit.docx` at `:632-635`, vision off, one token `parser:naive/DeepDOC`. | Cite `:632-635`. State that vision-on also appends `vision:non_pdf` (`canonical_plan.py:341`). | VERIFIED |
| Medium | `enumeration.md` §1; `excel_parser.py:316`; `rag/nlp/__init__.py:976`, `:1067`, `:1092` | "Every non-PDF chunk's pseudo-page is index + 1" is true for the three `[[ii] * 5]` tokenizers (EPUB included). csv/xlsx uses the sheet/row tuple, so the page is `sheet_idx + 1`. | Split that sentence before option (b). EPUB can keep index + 1. | VERIFIED |
| Medium | `canonical.py:35-36`, `:221-222`; `epub_parser.py:52-54`, `:150-167`, `:217-218` | The lab cap aborts the only range. The fork parser drops extra, stacked, and oversized images and continues. §2 names the lab numbers and not this difference. | Choose fail-closed or fork skipping in the design. Budget the JPEGs that survive the fork's 128/8/32 MiB filters against one 32 MiB aggregate. | VERIFIED |
| Medium | `enumeration.md` §1; `html_parser.py:22-23`; `epub_parser.py:26` | "stdlib + PIL, no new runtime dependency" omits BeautifulSoup and chardet. They are already installed and already imported with `naive`. `ebooklib` is unused and not installed. | Name bs4 and chardet as already on the naive import path. | VERIFIED |
| Low | `canonical.py:23`, `:328` | A capture near 32 MiB of JPEG is about 43 MiB once base64-encoded, against a 64 MiB result cap, plus chunk JSON. | Count `MAX_OUTPUT` in the same budget as `MAX_OBJECT_BYTES`. | VERIFIED |
| Low | `task_service.py:585`, `:637-638`, `:690-691` | The one-task behavior is real. The page numbers live in `new_task`; `:690-691` is the `else` of `_queue_tasks`. | Cite `_queue_tasks` and `new_task`. | VERIFIED |
| Low | `task_executor.py:1687-1697` | No-candidate success returns at `:1694`. The quoted error is raised at `:1695-1697`. | Cite `:1690-1697`. | VERIFIED |
| Low | `runner.go:384-389` | The vision span check is `:385-389`. The function starts at `:384`. | Cite `:385-389`. | VERIFIED |
| Low | `naive.py:1002-1035` | Option (b) markdown fetches remote images with `requests` during parse. That is not the figure-description refusal. | Keep markdown off the EPUB-only slice, or deny that fetch in the boundary. | VERIFIED |
| — | `tika` package present; server not checked | `.doc` can import `tika`. Whether a Tika server is running was not tested. | Do not treat `.doc` as ready with the EPUB packages. | SUSPECTED |

**READY WITH FIXES.** N1–N11 are the fork-path walls, in that order, and N3–N11 are behind the plan refusal. No further PDF page count or page split runs for a non-PDF task. Correct the pin citation and the two §1 sentences (page rule, EPUB imports), and record that an over-budget EPUB fails the range instead of dropping images, before writing the design.
