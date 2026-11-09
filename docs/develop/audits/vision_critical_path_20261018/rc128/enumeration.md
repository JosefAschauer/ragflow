# RC-128 enumeration (read-only), ragflow_go worktree at /home/jo/rf/ragflow_go
Paths relative to /home/jo/rf/ragflow_go/vision_sidecar unless absolute. P = vendor/deepdoc/parser/pdf_parser.py.
Method: grep/awk over vision_sidecar/**/*.py (vendor, non-vendor, tests), Read of key spans, codegraph callers RAGFlowPdfParser. Bash hook denials hit some calls; grep was re-run without the wrapper. Method/attr lists are complete for the grep patterns; codegraph was not used for __ocr callers (grep only, INFERRED complete for "__ocr(" which has 2 call sites).

## 1. Readers / writers of the attributes
### page_chars (only P)
- P:1630 init `self.page_chars = []` (in __images__) — writer
- P:1652 fill: pdfplumber dedupe_chars filtered by _has_color — writer
- P:1655 fallback to empty per page on exception — writer
- P:1661-1682 garble clearing sets `self.page_chars[pi] = []` (strategy 1 at 1673, strategy 2 at 1682) — writer
- P:1700-1701 reader (is_english computation)
- P:1722 reader (`chars = self.page_chars[i] if not self.is_english else []`)
- P:1768 reader (`not any([c for c in self.page_chars])`)
### is_english (P only, plus paper.py)
- P:1699-1706 computed: list of regex matches per page, then bool (True if > half pages match). Writer.
- P:1722 reader (gates whether chars reach __ocr at all)
- P:1768-1770 fallback writer: when no page_chars and boxes exist, is_english is set to a re.Match object (NOT a bool) from box text.
- P:1772 debug reader
- P:1071 reader in _naive_vertical_merge (1019-1099): `self.is_english and b["text"].strip()[-1] in ".!?"`
- P:1494 reader in _extract_table_figure: `construct_table(bxs, html=..., is_english=self.is_english)`
- vendor/rag/app/paper.py:329 reader: `tokenize(d, pdf_parser.remove_tag(ck), pdf_parser.is_english, language=lang)` (instance attr of Pdf subclass)
- vendor/rag/app/paper.py:220, manual.py:149 — `eng = lang...` with comment `# pdf_parser.is_english` only (not a read of the attr)
### lefted_chars (P only) — WRITE-ONLY
- P:1621 init writer
- P:806 and P:811 writers in __ocr (chars not inside any box, or size-mismatch >= 0.7 relative)
- NO reader anywhere under vision_sidecar (grep of all *.py; only these 3 lines).
### mean_height
- writers: P:1622 init; P:1723 append per page in __ocr_preprocess (median of chars heights, 0 when no chars); P:886 `self.mean_height[pagenum-1] = median(...)` when it is 0 (in __ocr)
- readers: P:799 (__ocr sort_Y_firstly threshold /3), P:885 (__ocr), P:1008 (_text_merge), P:1034 (_naive_vertical_merge), P:1072-1073 is in _naive_vertical_merge, P:1129 (_concat_downward), P:1155 (_concat_downward dfs), P:1350 (_extract_table_figure), P:1561 and P:1570 (__filterout_scraps / proj), 
- outside P: none (grep of all *.py, only pdf_parser.py and tests' comments)
### mean_width
- writers: P:1623 init; P:1724 append (median of char widths, default 8)
- readers: P:1073 (_naive_vertical_merge), P:1156 (_concat_downward dfs)
- outside P: none
### page_cum_height
- writers: P:1626 init [0]; P:1725 append per page; P:1774 np.cumsum
- readers: P:584-585 (_map_tsr_component_to_page_space), P:667-668 and P:712-713 (_ocr_rotated_tables/_collect/_insert_ocr_boxes), P:894-895 (_layouts_rec), P:1426 (_extract_table_figure), P:1536-1537 (_line_tag), P:1888, P:1903, P:1910, P:1920-1921 (_parse_loaded_window_into_bboxes), P:2090-2091 (get_position)
- outside P: test_pdf_parser_table_coordinates.py:265,307 sets it on a bare instance (test writer)
### boxes (self.boxes)
- writers in P: __ocr P:790 ([] when no detections) and P:887 (append per page, completion order); _layouts_rec P:891; _text_merge P:1017; _naive_vertical_merge P:1098; _final_reading_order_merge P:1121; _concat_downward P:1124; _filter_forpages P:1225; _extract_table_figure P:1396 (pop); _ocr_rotated_tables P:684-725; _parse_loaded_window P:1899-1921 insert figures/tables
- readers outside P (rag/app): naive.py:1016,1024; manual.py:66,69; presentation.py:63; laws.py:144; book.py:61; paper.py:57-131 (writes self.boxes at 65 too); qa.py:97,117; one.py:60
- tests: test_pdf_parser_table_coordinates.py (sets parser.page_layout / boxes)
### Method names
- `__images__` (name-mangled `_RAGFlowPdfParser__images__` for base class callers; subclass overrides keep their own name since they are also named __images__ inside their class body, which mangles to _<ClassName>__images__ ... NOTE: calls like self.__images__ inside a class body are mangled to self._<Cls>__images__, which resolves via MRO to the override):
  - base def P:1620; recursion P:1777 (zoomin*3 when zero boxes, resets all state)
  - calls: P:1794 (__call__), P:1821, P:1834 (parse_into_bboxes), P:1777
  - overrides: docling_parser.py:656 (DoclingParser, class at :535; called at :623 and :1391 as preflight); mineru_parser.py:359 (class :147; called at :1074); mistral_parser.py:86 (class :52; called at :474); opendataloader_parser.py:362 (class :331; called at :558,:560); paddleocr_parser.py:753 (class :203; called at :336); somark_parser.py:405 (class :115; called at :716); pdf_parser.py:2128 VisionParser (class :2122, called at :2155 __call__ region)
  - tcadp_parser.py: class :200, no __images__ def found by grep
  - rag/app: book.py:41, laws.py:133, manual.py:45, naive.py:996, one.py:42, paper.py:42, presentation.py:43, qa.py:78 all call self.__images__ inherited from base; none override it
- `__ocr` (mangled _RAGFlowPdfParser__ocr): def P:783; the only call sites P:1713 (thread_pool_exec) and P:1715 (direct). No caller outside P. vision/t_ocr.py:45 has an unrelated module-level __ocr.
- `_insert_word_spaces`: def P:235 (classmethod); call P:1709 (in __img_ocr, before __ocr, mutates page chars in place). Tests: test_pdf_garbled_detection.py:497-518.
- `_ocr_can_represent`: def P:210; call P:852 (in __ocr). Tests: test_pdf_garbled_detection.py:460-493.
- `_is_garbled_text`: def P:290; calls P:1667 (page sample), P:(__ocr path via _is_garbled_char at 832). Tests: test_pdf_garbled_detection.py (many, 100-260).
- `_is_garbled_by_font_encoding`: def P:325; calls P:1676 (page level, min_chars default 20), P:857 (box level, min_chars=5). Tests: test_pdf_garbled_detection.py:281-386, 419-441.
- `_has_color`: def P:197; call P:1652 only.
- `_is_garbled_char`: def P:262; calls P:832, P:307 (via _is_garbled_text).

## 2. Subclasses of RAGFlowPdfParser (codegraph callers + grep of "^class")
- deepdoc/parser/pdf_parser.py:2122 VisionParser(RAGFlowPdfParser): overrides __images__ (2128); own __call__ (2155); does not read page_chars/is_english/lefted_chars (grep).
- deepdoc/parser/paddleocr_parser.py:203; tcadp_parser.py:200 (no override); mineru_parser.py:147; somark_parser.py:115; docling_parser.py:535; opendataloader_parser.py:331; mistral_parser.py:52: all in vendor/deepdoc/parser/. Overrides listed in section 1.
- rag/app Pdf(PdfParser) subclasses (PdfParser is the alias from deepdoc.parser): naive.py:988; manual.py:35; presentation.py:36 (also PlainPdf(PlainParser) at :119); laws.py:123; book.py:35; paper.py:32; qa.py:74; one.py:36. None override __images__; none read page_chars/lefted_chars/mean_height; they read self.boxes (section 1) and paper.py:329 reads pdf_parser.is_english.
- rag/flow/parser/parser.py:380 instantiates RAGFlowPdfParser() in _pdf; :715 uses RAGFlowPdfParser.extract_positions (static).
- rag/flow/chunker/title_chunker/common.py:31,413 uses RAGFlowPdfParser.remove_tag (static).
- vendor/rag/utils/vision_frame.py:26 comment only.
- Non-vendor: vision_sidecar/.../parser/docling_parser.py, mineru_parser.py, mistral_parser.py, opendataloader_parser.py, paddleocr_parser.py, somark_parser.py (these are under vision_sidecar/vendor/deepdoc/parser per paths above; the "..." in earlier grep was truncation). Not separately listed as non-vendor subclasses elsewhere.
- Subclass readers after __images__: none of page_chars/lefted_chars; is_english only paper.py:329.
- Caveat: codegraph listed docling/opendataloader/paddleocr:"class RAGFlowPdfParser" as 0-caller definitions (their own stub copies in codegraph index); the real base is pdf_parser.py:64.

## 3. Box fields consumed after __images__
Produced by __ocr (P:795 dict): x0, x1, top, bottom (in page px / ZM), text (built at P:824-833, or OCR at P:879-881), txt (deleted P:878), chars (deleted P:834 or P:816), page_number (= pagenum, 1-based), box_image (deleted P:882).
Also set later: layout_type, layoutno (layouter, P:891; layout_recognizer.py:131-132, 151-152, 453-455, 473-474), in_row (P:1130-1138), col_id (P:973, _assign_column), position_tag (P:1930), x0_rotated/top_rotated/... (table path, P:~700).
Readers by stage:
- _layouts_rec P:891-895: page_number, top, bottom (cum offset via page_cum_height)
- layouter (vision/layout_recognizer.py): reads "top","bottom","x0","x1","text" through recognizer.py (x0/x1/top/bottom/score/type/layoutno)
- _assign_column P:900-977: col_id, page_number, x0/x1
- _text_merge P:981-1018: page_number, top, bottom, text, layoutno(via 1004), layout_type(1004)
- _naive_vertical_merge P:1019-1099: text (1049,1071), layoutno (1049,1069), layout_type, page_number, top/bottom, x0 (1073)
- _final_reading_order_merge P:1100-1122: col_id (1109)
- _concat_downward P:1123-1226: in_row (1130-1138), layoutno (1182), layout_type (1181), page_number, top/bottom
- _filter_forpages P:1227-1272: text (1233-1251 regex on text), page_number (1268)
- _merge_with_same_bullet P:1273-1298: text
- _extract_table_figure P:1299-1509: layoutno (1307-1310), layout_type (1311-1323), text (1314,1324,1392-1395), page_number, x0/x1/top/bottom (1398-1426, 1536), is_english (1494)
- _table_transformer_job P:478-566 and _ocr_rotated_tables P:650-725: boxes via _collect_table_boxes (P:671) uses x0,x1,top,bottom,layout_type? (layout_type/table_index at P:689-725)
- _line_tag P:1534 and get_position P:2087: x0,x1,top,bottom,page_number (via page_cum_height)
- __filterout_scraps P:1549-1609: text, layout_type (1557), mean_height (1561, 1570); line tag
- _parse_loaded_window_into_bboxes P:1843-1939: x0,x1,top,bottom,page_number, layout_type (1922), position_tag (1930)
- rag/app consumers (section 1): text, layoutno, x0, x1, page_number via _line_tag/get_position
- test coverage of key shapes: test_pdf_parser_table_coordinates.py:232-310; test_book_coord_tags.py (fake parser)

## 4. text_provenance.py and ocr_language.py
Callers (non-test): docling_parser.py:65 imports OcrResolution, resolve_ocr_language; docling_parser.py:1396 calls resolve_ocr_language(pdf_path, page_images, config, language_hint, from_page, to_page); docling_parser.py:1391 calls __images__ (preflight, zoomin=1) before it.
- text_provenance.classify_pdf (P-free): NO non-test caller in vision_sidecar (only definition :115 and tests). Its docstring says a corpus can be classified without reparsing; the scripts/backfill_text_provenance.py referenced by test strings (test_metadata_write_path.py:240,339; test_purge_undeclared_metadata.py:59) does not exist under vision_sidecar (find returned nothing).
- text_provenance.invisible_text_ratio (:102), _render_modes (:67), _page_image_coverage (:49), constants INVISIBLE_RENDER_MODE=3, IMAGE_BACKED_COVERAGE=0.8, TYPESET_FONT_VARIETY=3: used only by classify_pdf and tests (test_text_provenance.py).
- text_provenance does NOT import pdf_parser; pdf_parser does NOT import text_provenance (grep). So RC-128 classification is not wired into __images__ today.
- ocr_language._usable_text_layer (P? no, ocr_language.py:246): used at ocr_language.py:552 (in _probe_text_for_script) and :645 (resolve_ocr_language). Gate: >=40 non-space chars, replacement/NUL <=1%, alnum >=55%, >=30 letters with >=8 distinct. Not used by pdf_parser.py.
- ocr_language.py public functions:
  - OcrLanguageReviewRequired (:45) exception raised for fail-closed review.
  - OcrResolution (:153) dataclass with to_dict (:163).
  - normalize_language (:167) maps a language to canonical code or None.
  - dataset_language_hint (:182) normalizes a dataset language hint; used by test_settings_prodbug_fixes.py:446.
  - detect_text_script (:228) script of a text string with confidence (counts Unicode scripts).
  - resolve_ocr_language (:595) the entry: config mode/scan_policy; never->disabled; explicit->fixed language; otherwise native text layer if _usable_text_layer passes (then script + classify + compare with rendered page) else image OSD; raises OcrLanguageReviewRequired on ambiguity.
  Private: _stratified_indices (:194), _unicode_script (:203), _extract_native_text (:262, pdfplumber extract_text over stratified pages), _language_identifier (:283, lru_cached), _classify_language (:298), _prepare_probe_image (:351), _run_tesseract (:362, subprocess), _detect_image_script (:396, tesseract --psm 0 votes, confidence threshold env RAGFLOW_OCR_SCRIPT_MIN_CONFIDENCE default 0.50, conflict ratio 0.35), _render_document_samples (:450), _detect_document_script (:485), _probe_text_for_script (:530), _ocr_mean_confidence (:560, mean TSV word confidence per language), _tesseract_languages (:588), CANONICAL_TO_TESSERACT/LANGUAGE_ALIASES/LANGUAGE_SCRIPT/SCRIPT_CANDIDATES/LANGID_CODE/OSD_SCRIPT_ALIASES (:49-152) lookup tables.
  Paragraph-level detail for unread private functions is from names and signatures (INFERRED for those not read).

## 5. Other effects of language / is_english besides __ocr
- P:1071 (_naive_vertical_merge sentence-end rule), P:1494 (construct_table is_english), table_structure_recognizer.py:156-161 (construct_table is_english changes header/desc text), :353 and :400-407 (__desc_table: " for " vs "的"), :492 (is_english branch)
- paper.py:329 tokenize language flag
- naive.py:1262 and downstream tokenize calls (lang-based `is_english` local, NOT pdf_parser.is_english): distinct variable, from the lang string
- manual/laws/one/paper/table/audio/email: `eng = lang.lower()=="english"` — from parse language, NOT the PDF probe
- rag/flow/parser/utils.py:155-159 `_is_english` = rag.nlp.is_english on random sample (separate)
- The is_english PDF probe also gates chars passing to __ocr (P:1722), and mean_height init (P:1723) (so for English docs mean_height is taken from __ocr's median fallback P:886).
- The P:1768-1770 fallback is only when page_chars all empty and boxes present.

## 6. Tests exercising these (vision_sidecar/vendor/test/unit_test/...)
- deepdoc/parser/test_pdf_garbled_detection.py: loads P by file path (:80-89); tests _is_garbled_char/_is_garbled_text/_has_subset_font_prefix/_is_garbled_by_font_encoding (:100-441); _ocr_can_represent (:460-493); _insert_word_spaces (:497-518). Does NOT exercise __images__ or __ocr.
- deepdoc/parser/test_pdf_parser_table_coordinates.py: loads P (:9, :49-50); sets page_cum_height/page_layout/boxes on RAGFlowPdfParser.__new__ instances (:232-310) — exercises _map/_collect/_ocr_rotated paths, not __images__ or __ocr.
- deepdoc/parser/test_pdf_parser_determinism.py:21-37: reads P source text; _stride_sample determinism and unseeded-randomness scan. Reads is_english-related helper only by name.
- deepdoc/test_text_provenance.py:19,65-166: classify/invisible ratio/_page_image_coverage/render modes.
- deepdoc/parser/test_ocr_language.py:11-288: resolve_ocr_language (explicit, OSD, conflict, fail-closed, sparse task fallback, uncorroborated image script keeps text).
- deepdoc/parser/test_docling_parser.py:22,25,86,113,203: monkeypatches DoclingParser.__images__ and resolve_ocr_language.
- deepdoc/parser/test_mineru_parser.py:93,122,163,189: monkeypatches/calls __images__ (MinerU).
- deepdoc/parser/test_mistral_parser.py:414-415: neuters __images__.
- deepdoc/parser/test_paddleocr_parser.py:22-28, test_paddleocr_ppocrv6.py? (non-vendor lookup): stubs base class and __images__ (:59,:89 of test_paddleocr_ppocrv6 patched).
- deepdoc/parser/test_somark_parser.py:23-29 stub base; test_opendataloader_parser.py:149-295 patches __images__.
- rag/app/test_parsers_empty_binary.py:75-91 patches PdfParser.__images__ to capture input; rag/app/test_naive_empty_binary.py:68.
- rag/app/test_book_coord_tags.py: fake parser; comment at :215 about is_english probe (not exercised).
- rag/conftest.py:65-90 stub base class (__images__ no-op) for rag tests.
- rag/flow/parser/test_vision_language.py:73 Mock(is_english=False).
- api/apps/services/test_settings_prodbug_fixes.py:446 dataset_language_hint.
- api/db/services/test_task_service_queue_tasks.py:27 and test_lifecycle_inv170.py:150: total_page_number only.
- rag/svr/test_backfill_vision_structural_inv208.py:198: total_page_number only.
- deepdoc/vision/test_recognizer_column_fit.py:23-32: comment only.
- Non-vendor: vision_sidecar/vendor/deepdoc/vision/test_ocr_score.py (tests t_ocr-independent OCR score path; comment at :54 says in-process __ocr path keeps text-only contract) — exists; not read in full.
- Non-vendor top-level tests grep: vision_sidecar/test_canonical_index_language.py:285 (name "is_english" only, unrelated).
- vision_sidecar/harness/q1e_fq20_recompute.py:32,67 uses rag.nlp.is_english (text, not PDF probe).
- No test asserts lefted_chars, page_chars, mean_height values after __images__ on a real PDF (grep: none).

## 7. Vendor modification rules
- vision_sidecar/README.md:5-6: vendor/ is the unchanged authoritative fork copy; root packages and production checkout are not runtime deps.
- README.md:218-239: manifest.json is the explicit allowlist + SHA-256/size; records source HEAD and per-file dirty flags; tool never imports the fork; tracked files only; links rejected.
- README.md:241-249: verification commands: vendor_tool.py verify, lab_imports.py, test_vendor.py, pyright.
- README.md:251-266: reconstruct from manifest: vendor_tool.py audit (candidate manifest) then copy --source (refuses changed HEAD/hashes/dirty).
- vendor_tool.py:151-170 verify(): compares manifest files (size + sha256) and dependency closure.
- vendor_tool.py:196-215 plan_update(): requires vendor == old manifest; refuses dirty files; refuses re-vendor of files with lab_change unless --allow-lab-change (:207-209, flag at :311-312).
- vendor_tool.py:277 LAB_CHANGE_KEYS = (fork_sha256, plan, reason, register).
- vendor_tool.py:280-301 record_lab_changes(): records an edited vendored file as lab_change with fork_sha256 kept from the first record, new sha256/bytes, reason, register (required non-empty), plan; recomputes dependencies and verifies all.
- Recorded lab changes in manifest.json: 10 files (`grep lab_change`): api/apps/services/dataset_api_service.py, deepdoc/parser/epub_parser.py, rag/app/naive.py, rag/svr/task_executor.py, rag/svr/task_executor_refactor/chunk_builder.py, rag/svr/task_executor_refactor/task_handler.py, rag/utils/base64_image.py, and 3 test files. pdf_parser.py, ocr_language.py, text_provenance.py have NO lab_change record; their current bytes match manifest sha256 (checked by python: True), dirty=false.
- Operator ruling referenced at vendor_tool.py:281 ("operator ruling 2026-10-08, L1") and CLAUDE.md lab rules: lab fixes to vendor are logged in docs/develop/production_bug_register.md (the only register) per project memory; register field is required by record_lab_changes.
- Implication for RC-128: an edit to P, ocr_language.py or text_provenance.py must be recorded in manifest.json via record_lab_changes (reason, register, plan), or verify fails; re-vendoring from ragflow_p1 would overwrite it unless --allow-lab-change is explicit.
- Also: test_vendor.py runs the verify; python3 -B required (CLAUDE.md, no pytest over vision_sidecar per project memory).

## Observations (for the RC-128 design; not fixes)
- lefted_chars is write-only (P:806, 811; read nowhere).
- is_english is a per-document bool; when True, __ocr_preprocess passes [] for every page (P:1722), so the text layer is discarded document-wide, not per page.
- P:1770 assigns a re.Match to is_english in a fallback; consumers test truthiness (P:1071, P:1494 via construct_table) — works but type differs from the bool path.
- P:1776-1777 re-runs __images__ at zoomin*3 when no boxes, resetting page_chars/boxes (state reset is whole-document).
- __ocr appends to self.boxes in completion order (P:887); in parallel mode (parallel_limiter, P:1728-1755) page order is not guaranteed in the list; layouter/consumers sort by page_number (INFERRED; not verified in this pass).
- text_provenance.classify_pdf has no caller in the pipeline (so no per-page born-digital vs OCR-layer signal reaches __images__ today).
- _usable_text_layer lives in ocr_language.py but is used only inside it (ocr_language.py:552, :645), not by pdf_parser.py.
