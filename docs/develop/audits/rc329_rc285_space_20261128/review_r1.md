# RC-329/RC-285 design v1 — review round 1 (TIER regular)

Reviewer: codex gpt-6.2-sol (profile: default), codex-cli 0.172.0, -s read-only, exit 0 (160k tokens).
Every finding below was re-checked against the code by the reviewing agent. Each severity change from Codex's rating
is stated in the finding ("Codex rated ...").
Scope: docs/develop/audits/rc329_rc285_space_20261128/design.md @ 5c1dafb63. All `design.md:N` citations refer to
5c1dafb63; the working copy carries an uncommitted 3-line hard-facts edit (+1 line after line 38).
Tree state: design.md mtime 19:16:29.19, 0.5 s after this review captured the patch (19:16:28.69) and before Codex
launched; Codex's first `git status` already showed it as M, so the edit came from the invoker, not Codex. New since
the start: untracked `.serena/` (Serena project cache, most likely from Codex's Serena use; no source file touched).

## Findings

F1. UNIT U2 | VERDICT blocking | VERIFIED
REASON: The Python gap-flag step runs in `_assign_chars` against detections only, before the uncovered runs exist,
and treats every leftover whitespace glyph as a gap glyph. Leftover whitespace is not "dropped as today": it is
part of `left` and goes into the runs (only whitespace-ONLY runs are dropped, pdf_parser.py:879). So a space
inside or at the edge of an uncovered run flags the nearest DETECTION. Example: detection `a`, uncovered `b␠`,
detection `c`. Codex probe: detections `[['a'],['c']]`, run `[['b',' ']]`. The pre-run search marks `a.space_after`,
which gives a false `a b` at the a|b join; the edge helper then also marks `b.space_after`, which is correct.
Second defect: `__ocr` "sets" `space_before/space_after` from the edge helper AFTER `_assign_chars` (pdf_parser.py:904
then :913). Plain assignment overwrites a true gap flag with False, so P7 is lost.
EVIDENCE: pdf_parser.py:849-880 (run construction includes whitespace), :904/:908-913 (order); design.md:89-94.
SCOPE: U2 only. Mark gap flags AFTER runs are built, against detections + extra runs, and only for glyphs in
dropped whitespace-only runs (the Go spec at design.md:107-110 already does this). OR the flags, never assign.
Add pin "detection | uncovered run with interior/trailing space | detection" that asserts both boundaries.

F2. UNIT U3 | VERDICT blocking | VERIFIED
REASON: "Spaces inside a box are already in its text" (design.md:110, P8/P9 Go "(in text)") is false after U3.
`LineToTextBox` would evaluate a LEADING in-box space against empty text, and the fork predicate drops it
(empty → False). `markGapSpaces` skips it because it overlaps the box, and no SpaceBefore is set. Today
`abc | ␠def` merges to `abc def` (matchCharsToBoxes always keeps `c.Text == " "`, parser_ocr.go:529). After U3 it
merges to `abcdef`: a regression on the case RC-329 is meant to fix. The same hole hits the native
`CharsToBoxes` fallback (parser.go:344): `splitLineByXGap` can leave the space glyph leading a sub-box, and there
is no flag recovery on that path. Side effect (Codex): " Q" → "Q" makes a box eligible for `FilterWatermarkBoxes`
(layout.go:297; watermark_test.go:147 pins that padded boxes survive).
Also lost: a non-ASCII whitespace glyph rejected by the height gate (parser_ocr.go:529, only `" "` is exempt) that
overlaps a box (lost, safe), and in-box spaces when OCR replaces the text (Go buildTextBoxes, OCR fill).
EVIDENCE: chars_boxes.go:248-300; parser_ocr.go:336-360, 364-382, 529; design.md:103-110, 134-135.
SCOPE: U3 LineToTextBox edge handling. Either (a) a leading/trailing edge whitespace glyph sets
SpaceBefore/SpaceAfter (like Python's edge helper) and LineToTextBox returns them; set them on every caller
(buildTextBoxes, CharsToBoxes) and decide the watermark consequence explicitly, or (b) apply the predicate only to
interior spaces and keep edges as today (then document that a leading space after Han in the next box survives
across boxes). Make P8/P9 executable Go cells, plus a CharsToBoxes split cell.

F3a. UNIT U2 (Go markGapSpaces too) | VERDICT blocking | SUSPECTED: reviewing-agent inference from the design text.
ε is undefined in the design, and DB detection boxes are unclipped/padded.
REASON (i): Python nearest-left rule "largest x1 <= c.x0 + ε" (design.md:93): detection boxes are unclipped/padded, so a gap
glyph whose centre is outside A can still have x0 < A.x1 - ε. A is then excluded and a box Z further left gets
space_after. The result is a false space at Z|A, possibly a mid-token split (the RC-129 failure mode the brief forbids). Rated blocking because
that is the one regression class the design must exclude and the fix is one line (pick by glyph centre). Pin it:
glyph straddling A's right edge, with box Z left of A.

F3b. UNIT U2/U3 | VERDICT should-fix | VERIFIED (mechanism), SUSPECTED (frequency)
Codex rated: blocking. Downgraded because in (ii) the space is a real encoded space at a boundary that was
removed (not a mid-token split), and in (iii) the pair's text order is already inverted before this design.
REASON: A boolean edge flag is not tied to the boundary it was measured at, so it can be read at the wrong join.
(ii) A neighbour removed between flagging and the merge (Python OCR-empty drop :967, layouter garbage/repeat drops,
Go Dedup*/watermark/header-footer) moves the flag to an A|C join.
(iii) Go strict Top sort (parser_ocr.go:352) can order the right box first while TextMerge still merges the pair
(Codex probe: order ['b','a'], y-dis 1 < 3.33). The text order is already wrong there (pre-existing), and the flag
is lost or misplaced. (iv) A Python edge helper on multi-line/rotated boxes reads the first/last char line,
while the merge pairs on the aggregate centre.
EVIDENCE: design.md:92-94, 108-109; pdf_parser.py:967, 1083-1098; layout_recognizer.py:110-128, 160-166;
parser.go:556-590; layout.go:429-447.
SCOPE (F3a+F3b): U2/U3 flag representation. Store the gap glyph's x (and line band) instead of a bare bool, or validate at
merge that the flag's glyph lies between cur.x1 and nxt.x0 (± tolerance) on the same band. Pick the left neighbour by
glyph centre (max x1 among boxes with x1 <= cx), not x0+ε. Pins: straddling glyph; removed middle box.

F4. UNIT U3 | VERDICT should-fix | VERIFIED
Codex rated: blocking (part of its U3 finding). Downgraded because it only affects uncovered runs on the
upstream-only Go path, for SA scripts with encoded spaces, and the output equals today's.
REASON: Design decision 3 (a dropped encoded space suppresses geometry) is not met on the Go uncovered path.
`charsOutsideDetectBoxes` strips whitespace (parser_ocr.go:367) before `CharsToBoxes`, so in an uncovered Thai run
the encoded space is gone and LineToTextBox's geometric test (no CJK guard for SA) re-inserts it. The original space
glyph overlaps the run rectangle, so markGapSpaces ignores it. P5 Go only covers the in-box path.
Conversely, Go M5 is an EQUIVALENT mutant on the in-box path: the geometric test reads chars[i-1], which is the
space glyph itself, and `TrimSpace(prev.Text) != ""` already blocks it (chars_boxes.go:280). The design's
"skip the geometric test for the next glyph" is a no-op there, and M5 cannot be killed in Go as written.
EVIDENCE: parser_ocr.go:364-382; chars_boxes.go:280, 290; design.md:59-61, 103-104, 131, 148.
SCOPE: U3: keep whitespace glyphs in the uncovered stream (or pass them to LineToTextBox) so the predicate decides.
Add a Go P5 cell for an uncovered run. Re-target Go M5 at that path.

F5. UNIT U3 / U4 | VERDICT should-fix | VERIFIED
Codex rated: blocking (with the watermark point, now under F2). Downgraded because the design discloses it and
the old output `pre-and` was already wrong; it still must not stay implicit (see SCOPE).
REASON: Restoring a gap space newly routes same-line `pre- | and post-` into `cleanIntraWordHyphens`
(lineBreakHyphenRE `(\p{L})[-‐‑⁃]\s(\p{L})`, dehyphen.go:19, applied to every box at :54/:155): today `pre-and post-`,
after U3 `preand post-` (the hyphen is deleted). The design knows this (design.md:45-47) and only registers it, but
the change is what makes the gap case reachable, so it is a regression this branch ships. In-box double collapse
(`pre-  and`) likewise newly matches `\s`, which was a single-space match before.
EVIDENCE: dehyphen.go:19, 42-57, 150-157; parser.go:599-610 (TextMerge → Dehyphenate).
SCOPE: either fix in this branch (lineBreakHyphenRE rejoin only at Dehyphenate's vertical join, not inside
same-line text) with a pin, or have the operator accept it as a recorded regression. Do not leave it implicit.

F6. UNIT U1/U3 | VERDICT nit | VERIFIED
REASON: (a) The table approach is sound for valid Unicode, provided the Go helper applies the same initial
`empty or last-is-space → False` check, iterates runes backward in the order space → skip → punct_keep → unspaced, and
returns True when the scan is exhausted. The design's "else keep" for symbols/digits/Cn must be explicit.
The generator must enumerate 0..0x10FFFF including unassigned code points, because regex gives default Line_Break=ID
for unassigned CJK/pictographic ranges and unicodedata gives Cn (probed in the lab ingestor image,
`--network none`: U+2FFFD → category Cn, `\p{Line_Break=ID}` True). (b) The TextMerge edge guard uses `unicode.IsSpace`,
which differs from Python `str.isspace` on U+001C–U+001F. Use the table's `space` class at both edges.
(c) Go appends `c.Text` for a whitespace glyph (chars_boxes.go:290) (NBSP/tab stay as they are), while Python appends a literal " ".
Normalise to " " for parity. (d) The fork has 56 predicate vectors (35 keep + 21 drop) plus one wiring test,
not 57 cells. Add vectors: Cf after Han (`漢‍` → False), lone `‍` → True, astral Han + VS.
EVIDENCE: fork 11db0f569 hunk; test_text_layer_space_rc129c1.py:18-50; chars_boxes.go:285; design.md:68-81, 111, 127.
SCOPE: U1 generator/golden, U3 TextMerge guard and LineToTextBox append.

F7. UNIT pin matrix / Verification | VERDICT should-fix | VERIFIED
REASON: (a) P16 can pass with left-side flags only. Add a right-only (space_before) chain cell and a stale-clear
cell (a–b spaced, b–c not; the merged box must take b's False). (b) P17 lacks a Python cell (garbled → OCR
re-fill keeps the chars-derived flags, pdf_parser.py:921-931, 963-964). (c) P19 Go is not implementable: TextChar
has no orientation field (types.go:81-92). (d) U3's failure state ("a parity/snapshot golden moves") is not
exercised: the exact section-text golden is `cgo && manual` (parser_pipeline_integration_test.go:1,92) and is
not run by `build.sh --test`. TestSnapshotStageComparison feeds prebuilt boxes. Name the manual parity/golden runs
(local opt-in) in Verification. (e) The deploy gate "restored spaces only" contradicts the intended 286 drops.
Make it "restored spaces or 286 drops only". (f) Missing mutants: __ocr overwrites gap flags (F1), pre-run
flagging of detections (F1), nearest-left by x0+ε (F3a), Go leading edge space dropped without a flag (F2).
EVIDENCE: design.md:123-161; types.go:81-92; parser_pipeline_integration_test.go:1.
SCOPE: pin matrix, mutant list, Verification section.

F8. UNIT U2 | VERDICT nit | VERIFIED
REASON: Python flag keys stay on the dicts and leave through `parse_into_bboxes` → `deepcopy(self.boxes)`
(pdf_parser.py:2065; consumer rag/flow/parser/parser.py:381). Go uses `json:"-"`. Pop the keys at the end of
`_text_merge` so no new keys leak into structured output.
SCOPE: U2 `_text_merge`.

## Answers to the scoped questions
1. Wrong-box (false-space) cases: F1 (pre-run detection flagging of run-interior/run-edge spaces), F3a (straddling
   glyph flags a box further left), F3b(ii) (removed neighbour), F3b(iii/iv) (mis-ordered pair, multi-line edge).
   Safe losses: Python rotated-table re-OCR (fresh dicts, table type, excluded anyway), Go TSR temporaries (no
   write-back of text), Go dedup/watermark/header-footer removals (flag dies with the box), OCR-empty boxes.
   Layout tagging, cumulative-Y, _assign_column, AssignColumn and page assembly keep the same dict/struct
   (Codex + own read of layout_recognizer.py:102-166).
2. The separator rule is right in both directions: either flag, predicate on the accumulated left text, no
   separator if a boundary space already exists. Chain propagation is right as written: the merged box keeps the
   first box's space_before and takes b_'s space_after including False. Pin it (F7a). The vertical merges
   (_naive_vertical_merge, _concat_downward, Go NaiveVerticalMerge) ignore the flags, which is correct.
3. Table approach is sound for valid Unicode, with the gaps in F6 (isspace vs IsSpace, unassigned code points,
   explicit fallthrough keep).
4. Yes: F2 (leading in-box space lost; CharsToBoxes split; watermark eligibility), F4 (uncovered Thai re-spaced),
   F5 (dehyphen). Doubles: no Go consumer splits on double spaces (grep for `"  "`/`\s{2` in pdf/ non-test code:
   none).
5. See F7.

## Out of scope (brief)
- Geometric spacing for SA scripts and the cross-line join in `_chars_text` (pdf_parser.py:832, which adds a space
  between Thai lines) are pre-existing; already planned as register candidates.
- docker/compose.go-app.yml binds /home/jo/rf/ragflow_go/vision_sidecar (main checkout), not this worktree, so
  the deploy step reads the merged main tree, not the branch. Make sure the merge lands before the deploy.
- Pre-existing Go box ordering (strict Top sort then merge of a right-first pair) inverts text order regardless
  of this design.

## Impact checked
- Codex ran `codegraph impact/callers/callees/node` for LineToTextBox, CharsToBoxes, ocrMergeChars, TextMerge,
  _assign_chars, _chars_text, _text_merge (all resolved; index present).
  - LineToTextBox ← CharsToBoxes, buildTextBoxes (+ tests chars_boxes*, dehyphen_pdf, batch_smoke).
  - CharsToBoxes ← processPageBoxes (native fallback parser.go:344), ocrMergeChars (uncovered runs).
  - ocrMergeChars ← processPageBoxes. TextMerge ← buildLayout, layout_test, snapshot_test.
  - _assign_chars/_chars_text ← __ocr. _text_merge ← RAGFlowPdfParser.__call__, _parse_loaded_window_into_bboxes,
    lab naive.Pdf path.
- Reviewing agent: `codegraph callees enrichOnePageWithDeepDoc` (MatchTableRegions, AnnotateBoxLayouts,
  processOneTable: table annotations only). Grep for `TextBox{` constructors in pdf/ non-test code (table_*,
  py_intermediates, parser_ocr.go:168, chars_boxes.go): none sits between box creation and TextMerge apart from the
  ones named. Read buildLayout (parser.go:531-610), layouter (layout_recognizer.py:68-166), __ocr/_assign_chars/
  _chars_text/_text_merge, matchCharsToBoxes/buildTextBoxes/charsOutsideDetectBoxes, FilterWatermarkBoxes,
  Dehyphenate/cleanIntraWordHyphens.
- Gap: Serena find_referencing_symbols was not run by the reviewing agent for callback/method-value references.
- Existing Go pins: grep of chars_boxes_test.go for doubled spaces or a space after Han found none, so no listed
  pin is expected to move from P4/P18 (other goldens: see F7d).

## Verdict
REVISE. Three blocking defects: F1 (Python flag placement/overwrite), F2 (Go leading in-box space regression),
F3a (nearest-left by x0+ε can space a mid-token split). Should-fix: F3b, F4, F5, F7. Nits: F6, F8. The merge rule itself (Q2) and the table approach (Q3) are sound.
