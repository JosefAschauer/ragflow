# RC-329/285 code review r1 (gpt-6.2-sol, profile default; findings verified in-model)
Scope: /home/jo/rf/ragflow_go-rc329 `git diff 30afe98e3..e4c7ba45e -- . ':!docs'` (2131-line patch). Codex raw: codex.out (same dir).

## F1
UNIT: U5 (Go dehyphen.go)
VERDICT: should-fix
REASON: Skipping a restored lineBreakHyphenRE match still consumes its right letter in the non-overlapping scan, so an adjacent ordinary in-box match sharing that letter is no longer found. A non-restored match is kept (Q2 asks exactly this).
EVIDENCE: dehyphen.go:179 (`FindAllStringSubmatchIndex`) and :182 (`continue` on `slices.Contains(restored, m[4]-1)`); repro by Codex's read-only regex probe, and the existing pin dehyphen_inbox_test.go (`"a- b- c"` -> `"ab- c"`) confirms the non-overlapping scan; regex dehyphen.go:23 `(\p{L})[-‐‑⁃]\s(\p{L})`. Input: TextMerge of "a-" | "b- c" with restored space at byte 2 -> "a- b- c"; first match "a- b" skipped and consumes "b", so "b- c" is never matched. HEAD ("a-b- c") gives "a-bc"; design rule gives "a- bc"; new code gives "a- b- c". Needs a one-letter token between a restored hyphen join and an in-box line-break hyphen; rare.
SCOPE: cleanIntraWordHyphens only: when a match is skipped, resume scanning at m[4] (group-2 start) instead of after the match (loop with FindStringSubmatchIndex on s[pos:]); add a P22 sub-case "a-"|"b- c" -> "a- bc".

## F2
UNIT: U5/U3 pins (P18d, both sides)
VERDICT: should-fix (pin gap)
REASON: Design cell P18d is "two glyphs, same x, different lines: only the in-band one counts"; every fixture supplies a single whitespace glyph, so a regression that collapses same-x points (e.g. dedupe/union keyed on X only) passes.
EVIDENCE: text_layer_space_merge_test.go:166-185 (each subtest passes one `g(" ",...)`/`l(" ",...)`); test_rc329_boundary_space.py:190-193 (one " " glyph on line 2, none on line 1). The current lessTextPoint/unionTextPoints compare X then Y, so code is correct today.
SCOPE: tests only: add a cell with glyphs at the same x on both lines, both boundaries eligible, expect "a b" and "c d" (Go: through AttachLineSpaces + TextMerge; Py: _text_merge).

## F3
UNIT: U3 (Go whole-page OCR path)
VERDICT: nit (design-consistent; record as known gap)
REASON: ocrDetectAndRecognize boxes (scan/garbled page route, parser.go:326) carry no TextX0/TextX1, so a garbled page whose char layer still encodes gap spaces never gets a restored separator in Go; the vendored OCR-filled boxes do get box extents (pdf_parser.py:1004 hunk). The design pulls both ways: design.md:100-102 ("a box without char-layer text (OCR-filled) uses its box x0/x1") vs design.md:149 ("TextX0 == TextX1 == 0 (other producers) never get a separator").
EVIDENCE: parser_ocr.go:166-175 (TextBox literal without TextX0/TextX1); layout.go:489 hasTextExtent gate. Output equals HEAD: no regression.
SCOPE: operator/design call: either set TextX0/X1 = pb.x0/pb.x1 at parser_ocr.go:168 (plus a pin), or record it as a known gap in U4.

## F4
UNIT: U3 (Go TextMerge slice sharing)
VERDICT: nit
REASON: Merged boxes share backing arrays with input boxes (unionTextPoints returns an input when the other is empty; slices.Clip shares when nothing is appended). Appends cannot write into input (Clip), and no production code writes LineSpaces[i]/RestoredSpaces[i] in place, so no observable aliasing.
EVIDENCE: layout.go:450, layout.go:518-523; `grep -rn 'LineSpaces\[\|RestoredSpaces\[' internal --include=*.go | grep -v _test` -> no matches; deleteByteRanges/joinBrokenHyphen build new slices.
SCOPE: none required; optionally document "elements are shared, treat as read-only" on the TextBox fields.

## F5
UNIT: U2 (vendored key hygiene)
VERDICT: nit
REASON: laws.py goes __images__ -> _layouts_rec -> _naive_vertical_merge without _text_merge, so text_x0/text_x1 stay on its boxes. Its output is (text, line_tag) tuples; the parser object returned through by_deepdoc (naive.py:269-280) is used for its sections/tables; I did not trace every use of a returned parser's .boxes, so 'harmless' is SUSPECTED.
EVIDENCE: vision_sidecar/vendor/rag/app/laws.py:133-144; pop only at pdf_parser.py:1153-1155 (_text_merge end). parse_into_bboxes / _parse_loaded_window_into_bboxes call _text_merge before deepcopy (pdf_parser.py:2062, 2145).
SCOPE: none required, or pop the keys in _naive_vertical_merge too (vendored diff grows; probably not worth it).

## F6
UNIT: mutants (Go)
VERDICT: nit (evidence gap)
REASON: Design requires M2 (SA removed from table), M12 (predicate applied to NBSP) and M13 (LineSpaces by x only) killed on Go; the implementer reports Go M1,M3,M4,M6,M7,M8,M10,M11 only. By reading, P5 (Thai), P18b and P18d subtest 1 should kill them, but that is not demonstrated.
EVIDENCE: design.md:206-210; brief's mutant list.
SCOPE: run the three mutants, record results.

## Checked clean (no finding)
- Vendored `_UNSPACED_SCRIPT_CHAR` + `_keeps_text_layer_space` byte-identical to fork 11db0f569 (python slice compare: True, 1799 bytes each).
- Separator decided before top/bottom averaging on both sides (layout.go:447-468; pdf_parser.py:1145-1149). Python glyph y + page_cum_height[page_number-1] matches the box shift at pdf_parser.py:1029-1030; page_number is window-local (__ocr(i+1)), page_from added only later (2163). _space_glyphs reset per __images__ (1823, 1970).
- Go point/band test, closed interval, extent propagation (extent-less right clears; extent-less left gains TextX1 — same as Python's key semantics).
- Offsets: only FinalReadingOrderMerge (no Text writes) runs between TextMerge and Dehyphenate; garbage-pass shift, joinBrokenHyphen shift (head prefix, curr +len(head)), byte offsets on multi-byte text, \s is one byte in RE2 so m[4]-1 is the whitespace byte.
- LineToTextBox/_chars_text vs HEAD: leading whitespace, empty-text glyph, NBSP/tab, watermark leading space — only 286 drops differ; Go suppress is redundant (prev " " already blocks the gap test), as design P5 says.
- Go field propagation (json:"-" fields): processPageBoxes -> enrichOnePageWithDeepDoc (append-copy, table_extract.go:89) -> AnnotateBoxLayouts (only new literals are text-less figure boxes, table_annotate.go:128) -> assembleDocument append (parser.go:486) -> AssignColumn / Dedup* / FilterWatermarkBoxes / RemoveHeaderFooter / RemoveTOC (no TextBox literal rebuilds) -> TextMerge -> FinalReadingOrderMerge (no Text writes, no literals) -> Dehyphenate. No JSON round trip on the production path. P24 harness (text_layer_space_page_test.go:79-84) drives processPageBoxes -> TextMerge -> FinalReadingOrderMerge -> Dehyphenate as the design specifies; it skips the assembleDocument filters (trace above is the evidence for those).
- Pin matrix enumerated from labels: Go has P3-P18d, P20-P22, P24 (merge/page tests), P1 (TestKeepsTextLayerSpaceCells), P23 (existing watermark_test.go), P25 (existing CharsToBoxes pins); P22 has all five sub-cells (restored pre-|and post-, in-box re- covery, in-box pre- and, FFFD order, joinBrokenHyphen shift); P16 three chains; P11 both Go cells. Python has P1/P2 (test_text_layer_space.py), P3-P21 incl. P7 page1+page2, P16 three chains, P19, P24. Only gap: P18d shape (F2).
- Class loader: binary search bounds, sort/disjoint/range validation, empty-class panic; test (a) compares committed JSON to gen.derive() in the lab interpreter (no vendored regex shadows site-packages).

## Impact checked
CodeGraph CLI (index present in worktree) by Codex for LineToTextBox, buildTextBoxes, processPageBoxes, TextMerge, restoresTextLayerSpace, hasTextExtent, unionTextPoints, AttachLineSpaces, isTextLayerSpaceGlyph, lessTextPoint, hasTextLayerContent, Dehyphenate, joinBrokenHyphen, cleanIntraWordHyphens, deleteByteRanges, KeepsTextLayerSpace, IsTextLayerSpace, loadTextLayerSpaceTable, runeRanges.has (edge missed by CodeGraph, read in source), _chars_text, _keeps_text_layer_space, _boundary_space, __ocr, _text_merge, __images__, parse_into_bboxes, _parse_loaded_window_into_bboxes, generator derive/render. Production callers: LineToTextBox <- CharsToBoxes (parser.go:346, parser_ocr.go:347), buildTextBoxes (parser_ocr.go:677); AttachLineSpaces <- processPageBoxes (parser.go:361); TextMerge (parser.go:604) and Dehyphenate (parser.go:615) <- buildLayout; _text_merge <- base parse, _parse_loaded_window_into_bboxes, manual/paper/qa/naive/presentation/book/one; laws reaches __images__ without _text_merge. Production sites also listed by grep (parser.go:346/361/604/615, parser_ocr.go:347/677).

## Verdict
SHIP WITH FIXES (F1 code fix + F2 pin; F3-F6 nits/records). No blocking defect.

## Disposition (main agent, 2026-11-28)

- F1 fixed (`dehyphen.go`: after a kept restored match the scan resumes at its right letter; kept rejoins continue
  at the match end as `FindAll` did). Pin `TestDehyphenateRestoredSpaces/overlap_after_a_kept_match`
  (`"a- b- c"`, restored after `a-` → `"a- bc"`); the fix reverted (overlay) fails it.
- F2 pinned both sides: Go `TestTextMergeSpaceBand/same-x_glyphs_on_two_lines,_both_boundaries`, Py
  `test_p18d_same_x_glyphs_on_two_lines_each_count` (`a b`, `c d`).
- F3 recorded as a known gap (output equals HEAD): Go whole-page OCR boxes (`ocrDetectAndRecognize`) carry no text
  extent and never get a restored space; the vendored parser gives OCR-filled boxes their box extent.
- F4, F5: no change (slices clipped; laws.py never merges and returns tuples).
- F6: Go M12 (predicate on NBSP) run: killed by P18b. Go M2 was run in U1 (4 SA cells fail). Go M13 is the same edit
  as M8 (killed by P18d).
- After the fixes: Go `./internal/deepdoc/parser/pdf/...` rc=0 (all ok); Py `test_rc329_boundary_space` Ran 25 OK;
  gofmt clean.
