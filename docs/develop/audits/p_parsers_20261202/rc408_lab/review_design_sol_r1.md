# RC-408 lab design review, round 1

Reviewer: codex gpt-6.2-sol (profile: default; Codex app binary 0.174.0), plus an in-model cross-check. Each finding
below was checked at its file:line. Scope: DESIGN.md as of main bdbecdb01 (the file is untracked). Read-only: Codex
left the tree unchanged (`git status --short` shows only .codegraph/, .serena/ and rc408_lab/).

## Impact checked
- Tools: the codegraph CLI (callers, plus impact and callees on Codex's side) and grep for literals. Serena was not
  run; codegraph callers plus a literal sweep of `" "`, `WriteString(" ")`, `+= " "` and `append(" ")` stood in for it.
- `mergeTwoBoxes`: callers `mergeColumnBoxes` (layout.go:800), `TestMergeTwoBoxes`, `TestMergeTwoBoxes_TrimWhitespace`.
- `NaiveVerticalMerge`: one production caller, `buildLayout` (parser.go:617). Its tests are in layout_test.go,
  vmerge_test.go, vm_whitespace_bridge_test.go and snapshot_test.go (manual).
- `KeepsTextLayerSpace`: callers `LineToTextBox` (chars_boxes.go:316), `restoresTextLayerSpace` (layout.go:495),
  `TestKeepsTextLayerSpaceCells`.
- `_chars_text`: callers `__ocr` (pdf_parser.py:974) and the vendored test's `_spaced`
  (test_pdf_garbled_detection.py:518).
- `_naive_vertical_merge`: callers naive.py:1019 (canonical), laws.py:140, book.py:56, and `_parse_loaded_window_into_bboxes`
  (pdf_parser.py:2077). All of them reach the one writer at :1263.
- `_keeps_text_layer_space`: callers `_boundary_space` (:1181) and `_chars_text` (:870).
- Added because of F1: `matchCharsToBoxes` → `ocrMergeChars` (parser_ocr.go:341) → `buildTextBoxes` (:667) →
  `sortCharsYFirstly` + `lyt.LineToTextBox` (:676-678).

## Findings
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| F1 | Medium (Codex rated it High) | internal/deepdoc/parser/pdf/parser_ocr.go:676-678; layout/chars_boxes.go:300-305 | The writer list leaves out the Go twin of writer 2. When one detect box holds several lines, `buildTextBoxes` reads them Y-first into a single `LineToTextBox` call, so the separator at each line break comes from the geometric gap rule, not a wrap separator. An ordinary wrap has a negative gap, so Latin `lazy`/`dog` fuses to `lazydog`. A Hangul wrap always fuses (`hasUnspacedScript` includes Hangul). An indented second line gets a space in every script. The existing pin `TestSameLineSpacesMultiLineDetectBox` (sameline_spaces_test.go:15) shows multi-line detect boxes do occur and pins `re- covery`. | Give this path a disposition in the design: either writer 4 (split into lines inside the box and join with `wrapSeparator`, keeping SameLineSpaces/Dehyphenate behaviour and the sameline pin green), or "Not folded in" with reach evidence and a register entry. Add `TestSameLineSpacesMultiLineDetectBox` to the pins to re-run. | VERIFIED (code path and pin); how often detect boxes span lines is SUSPECTED |
| F2 | Low (Codex rated it Medium) | internal/deepdoc/parser/pdf/table/group_boxes.go:272, :360; table_cells.go:343; table_construct.go:454, :515-517; table_spans.go:177 | Go joins boxes inside one table cell with `" "`. "Not folded in" names only the sidecar `table_structure_recognizer` joins, not these Go twins. Figure joins use `"\n"` (table_post.go:585, pdf_parser.py:1639), the same structural separator as the fork, so no change is needed there. | Name the Go table-cell joins in "Not folded in", next to RC-409/TSR. | VERIFIED |
| F3 | Low (Codex rated it Medium) | DESIGN.md:102-104, :120 | The S4 AST pin checks only that `_wrap_separator` is called in the join and that no `_CJK_PATTERN` test remains. An inline rule can pass both checks while the helper's result is discarded (for example `_wrap_separator(l, r)[:0]` plus an inline equivalent). | Make the AST pin assert that the call's return value is the separator operand of the join (as the fork's `test_the_join_calls_the_separator` does for :1263). | VERIFIED (pin gap; the mutant is contrived) |
| F4 | Low | vision_sidecar/test_rc344_gap_guard.py:114-123 | The plan says the line cells will use "the existing builders of `test_rc344_gap_guard.py`, each line on its own top/bottom band". That builder `line(glyphs, gap)` hard-codes `TOP`, so it cannot build lines on separate bands. | Add a `top` parameter, or use `test_rc329_boundary_space.py`'s `line(s, x, top)` (:46) / `ch(..., top=)` (:41). | VERIFIED |
| F5 | Low | vision_sidecar/test_vendor.py:165-166; manifest.json lab_change for deepdoc/parser/pdf_parser.py | The plan calls the test_vendor.py:165 entry a "digest" to update. That value is the fork blob's `fork_sha256` (fab6e8c4…) and stays unchanged. What changes is the register list (add "RC-408"), as RC-344 did (`git diff dc630a3e3^1 dc630a3e3`). The manifest `lab_change.reason` now says "the CJK-only line join stays, RC-408"; it and `lab_change.register` need updating too, alongside `sha256`/`bytes`. | Fix the plan line: add RC-408 to the register list, rewrite the manifest reason and register list, update sha256 and bytes. | VERIFIED |
| F6 | Low | internal/deepdoc/parser/pdf/pipeline_parity_test.go:190 (and other `cgo && manual` parity tests) | The manual-tier parity tests score Go text against upstream-Python goldens with `CharSimilarity`. Those goldens contain `" "` at CJK wraps, so the scores will move. The plan names only `TestSnapshotStageComparison`, which only logs (Codex: snapshot_test.go:62 asserts no separator bytes). | Record the expected movement of the manual parity scores as a known divergence. Not a CI gate. | SUSPECTED (the goldens were not inspected) |

## Verified clean
- Question 2, Cells table: every Today/After value matches the code and the fork rule.
  - `_CJK_PATTERN` (pdf_parser.py:233) includes Hangul and does not include `，` (U+FF0C) or `（` (U+FF08). That gives
    Today values S-5 `， 第`, S-8 space, S-acc `区 ， English`, S-3 `에산`, S-6 none.
  - `_keeps_text_layer_space("，")` returns True: wide punctuation is skipped and the loop falls through to `return True` (:275).
  - `out[-1]` is always the previous line's text, because the separator is appended before each text (:888-890).
  - G-2b: `Dehyphenate` needs a lowercase continuation (dehyphen.go:37-38), so `exam-`/`中` reaches the merge.
    `-` keeps the space on the left and `中` vetoes it on the right, giving `exam-中`.
  - G-7: `mergeColumnBoxes` and `shouldMergeBoxes` skip only figures (layout.go:647, :770), so table-typed boxes merge.
  - Codex ran the sidecar cells in memory against the checked-in `_char_lines`/`_chars_text` and got the same values.
- Question 3, D3: the accumulated-text left operand is specified correctly and matches the box merge.
  - S-acc gives `区，English` under D3 and `区， English` under the `out[-1]` mutant, so S2 is killed.
  - The mutants are killed by these cells: G1 (G-1), G2 (`text|然后`), G3 (`区|English`), G4 (G-3), G5 (9b), G6 (10b /
    G-5), G7 (G-6), G8 (cell 20), S1 (S-2), S3 (S-3), S5 (fork merge cells, provided the vendored fork test runs),
    S6 (S-2).
  - S4 is killed only for the `_CJK_PATTERN` variant (see F3).
- D2 premise: the vendored `_naive_vertical_merge` and `_keeps_text_layer_space` bodies are identical to the fork's
  `e167b23bc^` bodies (diff empty). The fork hunks therefore apply byte-for-byte, and the fork test's merge helper
  runs on the same body.
- Question 1, other writers checked and out of scope:
  - Vendored `_concat_downward` returns after its sort (pdf_parser.py:1297-1299), so its join at :1389 is dead.
  - `_text_merge`/`_boundary_space` (:1162) is a same-line join (RC-129).
  - `_merge_with_same_bullet` and Go `MergeSameBullet` join with `"\n"`; the sidecar one is reached only from book.py.
  - Go `TextMerge` (layout.go:453) is a same-line join.
  - Go `Dehyphenate` (dehyphen.go:150) has its own rule.
  - Go parser_ocr.go:766 joins OCR parts of one crop. Per Codex, the native recognizer returns one OCRText per crop
    (native_analyzer.go:194); I did not read that line.
  - toc_header_footer.go normalises whitespace and is not a text write.
  - pdf_oxide_adapter.go:252 and tool/similarity.go are not on the DeepDOC merge path (not traced further).

## Tests touched
None run; this is a plan review.

## Verdict
APPROVE WITH CHANGES. F1 needs a design decision before implementation. F2-F5 are edits to the plan text or the pin
specification. F6 is a note.
