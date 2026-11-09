# RC-128 design v3: each PDF page reads its own text layer unless that layer is OCR (2026-11-09)

Operator rule (register RC-128, 2026-11-09): a born-digital page uses its own text layer, like EPUB, Excel or
Markdown; a page whose text layer is an OCR layer is re-OCRed (those layers were mostly bad); a page with no text
layer is OCRed as today. Every PDF parsed under the old rule is reparsed afterwards.

Enumeration: `enumeration.md`. Review round 1 (sol, REWORK, 20 findings): `review_r1.md`; this version answers each
finding (marked R1-n). Review round 2 (sol, REWORK scoped to U2/U3): `review_r2.md`; v3 replaces
the char-built line boxes by detector segmentation (N1, N2, N6) and folds the U1 fixes in (N3a, N3b, N5, V2-5).
Round 2 was the last review round; what remains is listed under "Gaps" and is binding on implementation. Change confined to `vendor/deepdoc/parser/pdf_parser.py` (`__images__`, `__ocr`) and
`vendor/deepdoc/parser/text_provenance.py`, recorded with `vendor_tool.record_lab_changes` (register RC-128).

## Hard facts

- Today (`pdf_parser.py:1722`) `chars = self.page_chars[i] if not self.is_english else []`, one boolean per
  document. English: every page fully OCRed. Non-English: chars merged into detected boxes, chars outside a box go
  to the write-only `lefted_chars` and are lost.
- Measured: full OCR of a born-digital range 37 of 43 s; passing chars into today's `__ocr` loses 20-27 % of words;
  on six born-digital pages detection costs 5.2 s, recognition 23.0 s.
- Lab corpus probe (2026-11-09): two Russian music PDFs (`Golubovskaya`, `Alexeev`) are image-only (no chars, OCR
  either way). `Neygauz` (ABBYY FineReader 8) and Jung `Psychology and the Occult` (FineReader 9) carry VISIBLE
  OCR text and either no page image or a background image with the text erased (checked by extracting the image
  XObject: only a rule line remains). Re-OCRing those rasters reads the rendered OCR text back; the scan is gone, so
  the text layer is the best text available and the rule must keep it (`text`).
- Box contract downstream: `{x0, x1, top, bottom, text, page_number}` in points in the page-IMAGE frame, one list
  per page, paired with `page_images` by position (`layout_recognizer.py:84-85`); `mean_height[page]` read by
  `_text_merge`, `_naive_vertical_merge`, `_extract_table_figure`, `__filterout_scraps`.
- pdfplumber chars are in the MediaBox frame; the page image is rendered in the CropBox frame (R1-3).
- `_text_merge` re-joins same-line boxes of one column and layout by plain concatenation (no space inserted).
- The lab runs the sequential OCR path (one GPU, `parallel_limiter` only when `PARALLEL_DEVICES > 1`).

## Units

**U1 — page source (`text_provenance.page_text_source`).** Computed inside the pdfplumber `with` block of
`__images__`, next to the char extraction, while the (normalized) file is still open (R1-4). Inputs: the pdfplumber
page, its chars after `_has_color` and the garble clearing, the pypdf page of the same normalized file at index
`page_from + i`, and whether `upright_sideways_raster` rotated the raster (captured as `out is not im`). Output
`"text"` or `"ocr"` and the measurements (logged per page, kept on `self.page_sources`). Rules in order:
1. raster rotated → `ocr`; nothing overrides this (chars do not match the image) (N5);
2. no chars → `ocr`;
3. hidden share > 0.5 → `ocr`, unless rule 4. The walker follows the content stream (q/Q state stack, `Tr`, `gs`,
   `cm`, `Do`, Forms followed recursively with the graphics state they are drawn in) and counts the string bytes shown by `Tj`/`TJ`/`'`/`"` (a glyph proxy, R1-1, V2-1).
   Shown bytes are hidden when drawn in render mode 3 or 7, under an ExtGState fill alpha `ca` of 0, or before
   later opaque images whose summed page coverage is ≥ 0.8 (text painted under a scan; strips summed, N3b). An
   image counts as opaque when it has no `/SMask`, no `/Mask`, is not an `/ImageMask` stencil, and the current gs
   has `ca` = 1, no soft mask and blend mode Normal (N3a: a watermark hides nothing). Its coverage is the bounding
   box of the CTM-transformed unit square, clipped to the page (translation counted). Clip paths are not
   evaluated (gap G1: a clipped scan image may over-count; the cost is time, not text);
4. the recogniser cannot spell the layer (`_ocr_can_represent` false over the page's chars) → stays `text`. This is
   today's exception (P:850-853), kept because re-OCR in the CJK+Latin recogniser only produces garbage for
   Cyrillic or Greek. OPERATOR DECISION pending (R1-9); default = today's behaviour;
5. otherwise → `text`. Font count is no longer used (R1-2).
Inline images (`BI`/`ID`/`EI`) count like image XObjects (`/IM` stencils excluded).
Failure state: any error, swallowed operand, a cyclic Form or Forms nested deeper than 8 → "unmeasured" →
`ocr` (R1-10, V2-5); time, never text, is lost. `classify_pdf` keeps its document verdict on the same measurement.

**U2 — text page boxes (`RAGFlowPdfParser.__ocr`, text branch).** The detector still segments the page, as on
today's OCR path, so box granularity, headings, columns and `_assign_column` behave as they do now (N1, N2, R1-5).
Input: the page raster and its chars shifted into the CropBox frame and clipped to it (R1-3).
- detect boxes on the raster (cost ~0.9 s per page, R1-8);
- each char goes to the detection box that contains its centre (smallest such box); no height filter (the 0.7
  height-ratio rule and `find_overlapped` were where today's non-English path lost its 20-27 %);
- a box's text is built from its chars ordered by line (seed-fixed band, R1-18) then along the line, with spaces
  recovered on that order (the `_insert_word_spaces` rule; explicit space chars kept) (R1-6); the stream-order
  `_insert_word_spaces` call is dropped;
- boxes with chars keep the existing per-box garble checks: garbled → empty → recognised from the crop;
- boxes without chars are recognised (raster text, vector-drawn text, images with text: R1-7, R1-8). A detection
  that mixes native and raster text keeps the native chars only (gap G2);
- chars in no detection box are not dropped: they are grouped into lines (seed-fixed band) and form extra boxes,
  one per line run, so every clipped char appears in exactly one box (pins). These are rare (marks the detector
  misses), so their segmentation does not drive layout.
Failure state: detection or recognition raises → the page fails as today (propagates out of `__images__`).

**U3 — removed.** Folded into U2: raster text is whatever detection finds with no chars inside (N6: coverage is by
char centres, not by box area, so inflated detections do not re-read native text).

**U4 — wiring.** `__ocr_preprocess` no longer reads `is_english`. `__ocr(pagenum, img, page)` takes the `text`
branch (U2) or the `ocr` branch (today's detect + recognise, no char merge).
`lefted_chars` is removed. `mean_height`: from the clipped chars on a `text` page, from the boxes on an `ocr` page,
as today. Results are stored by page index (`self.boxes[i] = ...`, preallocated) instead of appended in completion
order (R1-13; pre-existing, reachable only with several GPUs; fixed here because the fast text branch widens it).
The `is_english` fallback after OCR reads the boxes when no page took the text branch (R1-20).
Failure state (R1-11): U1 errors become `ocr` (above); `__ocr` errors propagate as today (sequential: raise out of
`asyncio.run`; parallel: siblings cancelled and re-raised). The char-extraction `except` keeps degrading to `[]`.

## Pins (one per cell; chars counted after `_has_color` and CropBox clipping, R1-17)

| Cell | Expectation |
|---|---|
| page without chars | `ocr` |
| render mode 3 text, one `3 Tr` … `0 Tr` pair (glyph share > 0.5, operator share 0.5) | `ocr` |
| visible text painted before a full-page image | `ocr` |
| full-page image then visible typeset text, 1 font (master page / ABBYY background) | `text` |
| typeset page, no images | `text` |
| ExtGState fill alpha 0 text | `ocr` |
| rotated raster | `ocr` |
| malformed content stream (bad `Tr` operand, unreadable XObject) | `ocr` |
| OCR-layer page in Cyrillic | kept `text` |
| two columns, narrow gutter; 24 pt heading on a 12 pt page | detector boxes, text whole, words spaced |
| stream order ≠ reading order | spaces correct |
| char outside every detection box | own box, not dropped |
| inflated detection around a short native line | not recognised again (no duplicate) |
| CropBox offset from MediaBox | boxes align with the image; slug text outside the CropBox dropped |
| every clipped char of a non-garbled page | appears in exactly one box text |
| garbled box on a text page | recognised from the crop |
| text page with an image holding text (no chars there) | that text recognised once; native lines not duplicated |
| rotated Cyrillic page | `ocr` (rotation wins over the keep rule) |
| render mode 7; image under `ca` 0.3 after text; image strips summing ≥ 0.8 after text; full-page inline image after text; small inline logo | `ocr`, `text`, `ocr`, `ocr`, `text` |
| English and non-English text pages | same branch |
| `page_from > 0`; landscape-normalized PDF | U1 reads the right pypdf page |
| box order with several pages | `self.boxes[i]` belongs to page i |

Each pin is mutation-checked.

## Measurement (claim: no lost text, no duplicates, faster)

Per page at `self.boxes` right after `__images__`, before layout drops headers or tables (R1-12, M1). Every box
word is tagged by source: `chars` (text layer) or `recognised`. Numbers: recall and precision of the `chars` words
against the clipped, colored chars (claim: recall ≥ 99.5 %, precision ≥ 99.5 %); `recognised` words counted per
page and split into those whose detection overlaps `chars` boxes (duplicate candidates, read by hand) and the rest
(raster text, read by hand on one page per book). Control: today's code on the same pages. Samples: six born-digital
English books (middle 6 pages), `Fromm`, `Riemann` (German), `Neygauz` (Russian ABBYY), one synthetic invisible-layer
PDF (reportlab). Then seconds per range end to end and a manual read of one chunked range per book.

## Gaps (binding, from review round 2)

- G1: clip paths are not evaluated in U1; a clipped scan image can send a born-digital page to `ocr` (time only).
- G2: a detection holding both native and raster text keeps the native chars only.
- G3 (N4): text partly hidden by a vector redaction box or a small opaque image is emitted as text (today's English
  path OCRs it; non-English path drops some of it into `lefted_chars`). To be raised with the operator.
- G4 (R1-9): the keep rule for layers the recogniser cannot spell is an operator decision; today's behaviour kept.
- V2-4 (stroke alpha `CA` / gs soft mask on text), R1-16 (short punctuation lines in subset fonts blanked), R1-19
  (enumeration lists two dead `_concat_downward` reads): Low, recorded.

- G5 (code review F2): vertical CJK set upright by pdfminer is grouped as horizontal lines (columns may interleave);
  rotated Latin (non-upright) reads as one line in its direction (pinned).
- G6 (code review F7): the per-page content walk runs under the process-wide pdfplumber lock; measured cost is part
  of the new seconds in `measurement.md` (born-digital ranges 3.5-13 s in total); move it out of the lock if it shows.

## Code review (sol, 2026-11-09, `code_review.md`)

SHIP WITH FIXES. Fixed: F1 (pypdf `BooleanObject(False)` is truthy, so `/ImageMask false` scans were ignored), F2
(rotated text grouped and read along its own axis and direction), F4 (a pypdf error on one page sends that page to
OCR, not the whole range; `total_page` set first), F5 (design follows the code: Forms walked to depth 8), F6 (pins:
asymmetric CropBox, columns kept apart, `/ImageMask false`, rotated label, nested Forms). F3 (box text joined without a
space by `_text_merge`) is pre-existing on the OCR path: register.

## Register (pre-existing, recorded, not fixed here)

R1-14: the zero-box retry in `__images__` never fires (every page appends a list) and would reopen a deleted temp
file for bytes input.

## Rollout

Sidecar suite in the lab image, `vendor_tool.py verify`, register RC-128 updated with production steps, rebase
prompt invariant. The sidecar is live-mounted: change the main checkout only with no ingestion task RUNNING. Then
reparse every lab PDF parsed with DeepDOC, one dataset at a time, followed by the smoke. Production: reparse every
DeepDOC PDF (9,418; no stored provenance verdict exists).
