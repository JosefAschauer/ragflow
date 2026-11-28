# RC-329/RC-285 design v2 — review round 2 of 2 (final), TIER regular

Reviewer: codex gpt-6.2-sol (profile: default), codex-cli 0.172.0, -s read-only, exit 0 (115,616 tokens).
Scope: docs/develop/audits/rc329_rc285_space_20261128/design.md @ 85f29da9b (worktree /home/jo/rf/ragflow_go-rc329).
Raw output: /tmp/claude-1000/-home-jo-rf-ragflow-go/8b47c3f5-5976-4ad4-b965-264e42e1fca5/scratchpad/codex_rc329_r2.out
Tree after Codex: only untracked .codegraph/ .serena/ (unchanged). Every finding re-checked by the reviewing agent;
severity changes vs Codex are stated.

## Q1 — r1 closure
- F1 closed (no detection pre-flagging; evidence at the merge). F3a closed (glyph centre vs text extent). F8 closed.
- F2 closed for the leading ASCII space and the watermark case; OCR-edge recovery stays a false negative (see R3).
- F3b partly open: Go chain evidence (R2); removed neighbour accepted in residual risk.
- F4 open in a new form: the fix changes uncovered-run segmentation (R4); Go M5 still an equivalent mutant (R8).
- F5 partly open: provenance set and OR-on-merge (R5, R6).
- F6 table/order closed; parity claim fails for non-" " whitespace and Go leading space (R7).
- F7 partly open: Python later-page cell, Go M5, manual PDF pin needs RAGFLOW_TEST_PDF (R8).

## Findings

R1. UNIT U2 | VERDICT blocking | VERIFIED
REASON: _space_glyphs are page-local (captured in __ocr); every _text_merge caller runs _layouts_rec first, which adds
page_cum_height to box top/bottom. The y-band test then fails on every page >= 2: the RC-329 fix is a no-op there.
EVIDENCE: pdf_parser.py:977-978 (cum offset); every caller checked (grep, no head): pdf_parser.py:1922/1924,
:1972/1982; naive.py:1001/1009 (lab route), manual 50/59, presentation 47/54, book 45/54, paper 46/55, qa 82/90,
one 46/55 (laws 137 has no _text_merge); design.md:84-85, 112-115. Go is immune (membership at processPageBoxes).
SCOPE: U2 — compare in one frame (add page_cum_height[pn-1] to glyph cy, or subtract from box y); add a page-2 cell to
P7 and P24 (Python).

R2. UNIT U3 | VERDICT should-fix (Codex: blocking) | VERIFIED (mechanism), SUSPECTED (frequency)
REASON: LineSpaces stores centre-x only and "recorded on both" matches by value, so two different glyphs with equal cx
in different bands can match; after a merge the union keeps glyphs of the old right box although TextMerge averages
Top/Bottom (layout.go:441-443), so Go's band differs from Python's merged-box band.
Downgraded: both counterexamples need near-coincident geometry inside the merge distance (y-dis < mh/3); the result is
a space on the same physical line, not a mid-token split.
EVIDENCE: design.md:129-135; layout.go:429-447.
SCOPE: U3 — store (cx, cy) per glyph and test the actual merged band at each join, as Python does.

R3. UNIT U2/U3 | VERDICT nit (Codex: should-fix) | VERIFIED
REASON: text_x0/text_x1 are whole-box extrema: a multi-line cur whose earlier line ends further right, or an OCR-filled
box using padded x0/x1, rejects a real boundary glyph. Output equals today's (missed space), no regression.
EVIDENCE: design.md:62-68, 87-88, 125-126.
Codex's further clause (a multi-line band admits a glyph from another physical line) is a false-positive mechanism:
kept as SUSPECTED nit — the band is the intersection of both boxes, so it only spans several lines when BOTH boxes are
multi-line and still pass y-dis < mh/3; such a horizontal join already interleaves lines (pre-existing).
SCOPE: P17 padded-OCR neighbour cell; optional last-line extent.

R4. UNIT U3 | VERDICT should-fix | VERIFIED (mechanism; Codex's 36->30 threshold figures not re-run)
REASON: keeping whitespace in the uncovered stream changes GroupCharsToLines / pageXGapThreshold / splitLineByXGap
input, so a space glyph can bridge a gap that splits two uncovered runs today; whitespace-only box dropping cannot undo
a merged run.
EVIDENCE: design.md:127-128; parser_ocr.go:344-348, 364-381; chars_boxes.go:27-55, pageXGapThreshold :131-152 and
splitLineByXGap :158-172 take every consecutive char pair, whitespace included (read by the reviewing agent).
SCOPE: U3 — exclude whitespace from gap/threshold computation (or pass it to text assembly only); pin split stability.

R5. UNIT U5 | VERDICT should-fix (Codex: blocking) | VERIFIED (mechanism), SUSPECTED (frequency)
REASON: the hard fact "a text-layer box never puts a space at a line break" is not absolute: buildTextBoxes feeds a
multi-line detect box's glyphs to LineToTextBox (sortCharsYFirstly), whose gap test inserts a space when line 2 starts
right of line 1's end, and an encoded trailing space glyph after "-" is kept (punct_keep). Today Dehyphenate repairs
"re- covery" there; U5 would not.
Downgraded: a hyphenated break normally ends at the right margin (negative gap), so the shape is rare.
EVIDENCE: parser_ocr.go:670-678; chars_boxes.go:276-290; dehyphen.go:150-155. TestDehyphenateRealPDF
(pdfoxide/dehyphen_pdf_test.go:21-26) skips without RAGFLOW_TEST_PDF; its breaks are U+FFFD/U+00AD (still cleaned).
SCOPE: U5 — record physical line-break evidence (glyph Top change) instead of box provenance, or accept and register.

R6. UNIT U3/U5 | VERDICT should-fix (Codex: blocking) | VERIFIED (mechanism), SUSPECTED (frequency)
REASON: provenance is underspecified. U3 sets TextFromOCR only in buildTextBoxes; ocrDetectAndRecognize boxes
(parser_ocr.go:166-176) are OCR text too, and IsOCR (parser.go:352-356) marks every box when ocrUsed so cannot replace
it. ocrDetectAndRecognize emits one box per OCRText (no " " join), so under U5's own premise leaving them unmarked is
consistent but drops today's rejoin on scan/garbled pages — the design must say which. TextFromOCR = OR on merge lets a
native "pre-" + OCR "and post-" join become "preand post-"; joinBrokenHyphen keeps prev's struct, so an OCR
continuation absorbed into a native left box loses its flag.
EVIDENCE: design.md:125-141; parser_ocr.go:166-176, 756-762; dehyphen.go:136-142.
SCOPE: U3/U5 — name both producers explicitly; apply the rejoin by provenance at the matched position (or accept OR
and register).

R7. UNIT U1/U2/U3 | VERDICT should-fix | VERIFIED
REASON: the fork applies the predicate only to a glyph whose text is exactly " " and appends NBSP/tab verbatim (fork
11db0f569 pdf_parser.py:856-861); v2 applies it to every whitespace glyph and appends " " in Go, so NBSP after Han/Thai
is dropped in the lab and kept in prod. Go's kept leading in-box space gives "漢 字" for 漢 | ␠字 while a gap glyph gives
"漢字" (and Python "漢字"): undocumented, no cell.
EVIDENCE: git -C /home/jo/rf/ragflow_p1 show 11db0f569:deepdoc/parser/pdf_parser.py :856-861; design.md:72-73, 81-86,
109-111, 122-124.
SCOPE: U1-U3 — declare the intentional divergences, pin each separately from the 59 vectors.

R8. UNIT Verification | VERDICT should-fix | VERIFIED
REASON: Go M5 is equivalent (LineToTextBox gap test requires TrimSpace(prev) != "", and the dropped whitespace glyph is
prev; chars_boxes.go:279-281), so it cannot be killed; the manual real-PDF pin skips without RAGFLOW_TEST_PDF; Python
P7/P24 have no page >= 2 cell (R1).
EVIDENCE: design.md:178-191; chars_boxes.go:276-284; dehyphen_pdf_test.go:21-26.
SCOPE: pin matrix/mutants/Verification.

## Q2 Go handoff (reviewing agent read every stage)
processPageBoxes -> processPage (incl. zoom retry, parser.go:215/238) -> enrichOnePageWithDeepDoc (struct copy +
AnnotateBoxLayouts; only new boxes are empty figure/equation placeholders, table_annotate.go:460, never merged) ->
assembleDocument -> buildLayout (AssignColumn, Dedup*, FilterWatermarkBoxes, header/footer, TOC: whole structs kept or
dropped) -> TextMerge. assembleDocument (parser.go:450-515) only concatenates r.Boxes. grep of layout.go,
toc_header_footer.go, combined_column.go, table_annotate.go for Text/X0/X1 writes and TextBox{ literals: the only
writes are TextMerge (:444/447), mergeTwoBoxes (:611-614, NaiveVerticalMerge, after Dehyphenate) and :822-824 (later
merge); literals only table_annotate.go:460 (figure placeholder) and :500 (TSR temporary). FinalReadingOrderMerge is a
pure sort, so no " " vertical join happens before Dehyphenate (supports U5's premise apart from R5). Attaching at the end of processPageBoxes reaches every separator-eligible box. Defects are R2/R6.

## Impact checked
- Codex: codegraph impact/callers/callees resolved processPageBoxes (Parser method; layout.processPageBoxes is
  NaiveVerticalMerge's, later), TextMerge, CharsToBoxes, LineToTextBox, buildTextBoxes, ocrDetectAndRecognize,
  Dehyphenate, cleanIntraWordHyphens, buildLayout, Python _text_merge (callers: __call__,
  _parse_loaded_window_into_bboxes, naive/manual/paper/qa/presentation/book/one).
- Reviewing agent: read parser.go:169-358, 531-610; table_extract.go:67-107; table_annotate.go:445-470, 492-505;
  layout.go:418-450; dehyphen.go:1-160; chars_boxes.go:20-60, 248-300; parser_ocr.go:120-176, 344-398, 515-540,
  625-790; vendored pdf_parser.py:806-1000, 1064-1100; grep of _layouts_rec/_text_merge callers; fork 11db0f569
  _chars_text hunk. Gap: Serena find_referencing_symbols not run (no callback/method-value sites in this path found
  by reading).

## Remaining risk
- R1 page >= 2 no-op: pre-existing (RC-329 stays unfixed on pages >= 2; output = today); blocking for the design's goal.
- R4 uncovered-run segmentation: regression (new).
- R5 lost in-box rejoin on native multi-line boxes: regression (new, rare).
- R6 scan/garbled-page in-box rejoin removed if ocrDetectAndRecognize boxes stay unmarked: regression; OR-on-merge
  rejoin of native text inside a merged box: pre-existing (today every box is rejoined).
- R7 NBSP dropped after Han/Thai: regression vs today and vs prod; Go leading space after Han: pre-existing.
- R2 Go/Py band divergence: regression (new, low).
- Space across a removed neighbour: regression (new, accepted in design residual).
- Right-first order inversion, SA geometric spaces, Go glyph orientation: pre-existing.

## Verdict
REVISE (Codex and reviewing agent agree). After re-rating, R1 is the only blocking defect and its fix is local (one
coordinate frame in the U2 separator rule + a page-2 pin); R2, R4-R8 are should-fix. Round cap reached: the operator
decides between a v3 limited to R1 (+ the should-fixes) and implementing with R2/R4-R8 recorded as binding gaps.
