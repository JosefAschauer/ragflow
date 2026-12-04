# RC-411 / RC-418 enumeration: measurement design (2026-12-04, lab; r2 after sol r1 REVISE)

This unit only enumerates. It makes no fix to `LineToTextBox`, `dedupeChars` or the box assignment.
- **Outputs:**
  - `rc411_enum/ENUMERATION.md`;
  - register updates to RC-411 and RC-418 (class and evidence);
  - one sol regular review of the result.
- **Review r1** (sol, REVISE, F1-F7): all seven findings were verified by the lead against code and applied here.
  The findings file is in the session scratchpad and is summarised in the commit.

## Hard facts (verified this session)
- **Tree and runtime.** Tree `spike/go-qdrant-rc1` at `c957bc790`. Runtime: Go `20682f60`, sidecar code at
  `a481822de`. The probe changes nothing live.
- **Char extraction.**
  - `Engine.ExtractChars` (`pdfoxide/pdf_oxide_engine.go:141`) calls `GetDedupePageChars(p, 0.5)`, which calls
    `GetPageChars` (`pdf_oxide_adapter.go:145`) and then `dedupeChars` (`:263`).
  - `GetPageChars` copies `string(c.Char)`. It hardcodes `Upright: true` and a synthetic matrix (`:204-205`).
  - `pdf.TextChar` has no orientation field (`type/types.go:81-92`).
- **`dedupeChars`.** It ignores the text and sorts with an unstable `sort.Slice` on X0. When two glyphs overlap by
  more than 0.5 of the larger area, with the same font and size, it drops whichever comes second, base or mark.
- **Page routing.** `processPage` (`parser.go:169-272`) calls `processPageBoxes` (`:310-364`):
  - clean chars go to `ocrMergeChars` (`:319`);
  - scan-noise and garbled pages go to `ocrDetectAndRecognize`, and their chars are discarded (`:317`);
  - when detect fails, a merge fallback runs (`:338`), with `CharsToBoxes` behind it (`:344`);
  - an empty result triggers a zoom retry (`:229-242`) that replaces the first attempt.
  - `IsScanNoise` resets its run on an Mn mark (`util/garbled.go:387-393`), so the marks alone can change the route.
- **`ocrMergeChars`** (`parser_ocr.go:336`) runs `detectBoxes`, then:
  - `matchCharsToBoxes`, which drops a char by the height filter (`:528-533`) or defers it;
  - then `buildTextBoxes` (`:667`): a Y-first sort and one `LineToTextBox` per box. OCR text can replace the
    native text (`:691-708`), and empty boxes are dropped, so its output is not index-aligned with `boxes`;
  - `charsOutsideDetectBoxes` (`:363`) counts a covered char as covered even when the height filter dropped it.
- **Zero-width marks.** `charBoxOverlapRatio` pads a zero width to 1 (`:646-650`), but the intersection is zero
  (`geometry.go:255`). A zero-width mark is therefore never assigned, and `usableNativeChar` (`X0<X1`) rejects it as
  uncovered: it lands in neither path. This is the lead hypothesis for RC-418.
- **`LineToTextBox`** writes every non-space glyph's text (`layout/chars_boxes.go:315-326`).
- **The sidecar's line join.** `_char_lines` (`vendor/deepdoc/parser/pdf_parser.py:830`) splits lines, and
  `_chars_text` joins them with `_wrap_separator` (`:278`, used from `:881`). Its Go twin is
  `text_layer_space.go:113`.
- **The known numbers.**
  - Fixture `rc408_lab/runtime2/rc408_wraps2.pdf` has 70 Thai marks by `runtime_check.py`'s `THAI_MARKS`: U+0E31,
    U+0E34-0E3A and U+0E47-0E4E (pdfplumber).
  - The Go chunk keeps 0 of them. It is read back through `GET /datasets/{kb}/documents/{doc}/chunks`; only the
    fork side uses `/retrieval` (`runtime_check.py:107-117`).
  - The fork chunk keeps 70.

## Probe vehicle
- **The test file.** One in-package `_test.go` in `internal/deepdoc/parser/pdf`, tag `cgo && integration`. It is
  written in the scratchpad and overlaid read-only into `/src` via `BUILDER_EXTRA`. Its source is copied into
  `rc411_enum/` as the record.
- **The invocation.** `build.sh --test` uses tags `cgo,static` plus `RAGFLOW_GO_TAGS` (`build.sh:32-41`, `:1035`).
  The run is:
  ```
  flock /home/jo/rf/ragflow-go-lab/build-u2adm/.unit.lock env GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm \
    BUILDER_EXTRA="-e RAGFLOW_GO_TAGS=integration --mount <probe overlay> --mount <out dir> -e RC411_OUT=…" \
    bash docker/go-lab-test.sh -v -run '^TestRC411Probe$' ./internal/deepdoc/parser/pdf/
  ```
- **The acceptance gate.** The log must show `=== RUN TestRC411Probe`, the test must not be skipped, and a JSON per
  fixture must appear in the output directory. Anything less is a failed run, not a zero.

## M1: RC-418, tracing each mark
**Claim:** the first stage where a mark's code point is missing, on the attempt that won, is where it is lost.

- **Fixture.** `rc408_wraps2.pdf`.
- **Route record, per page and per attempt:**
  - the branch taken (merge, detect+recognize, merge fallback or CharsToBoxes);
  - the detect box count;
  - the winning zoom.
  - Stages S4a-S5 are read on the winning attempt only.

| Stage | Read at |
|---|---|
| S0 | binding `Inner.ExtractChars` (raw) |
| S1 | `GetPageChars` |
| S2 | `GetDedupePageChars(·, 0.5)` |
| S3 | `Engine.ExtractChars` (the slice `processPage` hands on unchanged, `:178` → `:215`) |
| S4 | the trace of each mark (below) |
| S5 | the real `processPageBoxes` output text, plus a flag per box: native text or OCR text |
| S6 | the `ParseRaw` result text |
| S7 | not probed. The stored chunk is already measured (0 of 70). If S6 still holds the marks, the loss is past `ParseRaw` and goes to a later unit. |

- **S4, per mark** (a char whose code point is in Unicode category Mn, Mc or Me):
  - bestOverlap and the best box;
  - the height ratio;
  - the outcome: assigned, deferred, dropped by height, uncovered-and-emitted, or in neither path.
  - This replaces the per-stage counts that r1 F2 showed cannot locate the loss.
- **Counts at S0-S3 and S5-S6:**
  - per code point, grouped by category;
  - the `THAI_MARKS` subset beside them, to tie back to the 70;
  - Thai base consonants (U+0E01-0E2E) as the control that the text is constant.
- **Geometry dump at S0, S1 and S3.** For one mark and its base: `Char`, `X0`, `Width`, `Y`, `Height`, `FontName`,
  `FontSize`.
- **A dedupe check.** If S2 is below S1, the probe records whether the dropped glyph was the mark or the base.

## M1 census (after the stage is named)
- **Fixtures.** Synthetic reportlab PDFs, one per script, each listing the code points it contains:
  - Devanagari: U+093F (Mc), U+0941 (Mn), U+094D (Mn);
  - Arabic: harakat U+064E-0650;
  - Hebrew: points U+05B4, U+05BC;
  - decomposed Latin: `e` + U+0301;
  - Vietnamese: stacked U+0323 + U+0302.
- **Counts.** Per code point, measured through the named stage. S0 must hold each script's marks; a script whose
  marks are absent at S0 is recorded as "fixture invalid".
- **What is recorded with it.** Whether reportlab shaped the text (uharfbuzz present or not). The faces are lab-image
  fonts (`freefont`, `dejavu`), and a script without a covering face is recorded as not measured.
- **Scope limit.** One producer, embedded TTF.

## M2: RC-411, candidate multi-line boxes
**Claim:** the number of detect boxes whose assigned glyphs span more than one line, and how many of them give a
different pre-layout text if the lines are split. This measures pre-layout differences only. Later `TextMerge` and
`Dehyphenate` steps can change the text further, so this is not a user-visible defect count.

- **Hook.** On the winning attempt of each page routed to `ocrMergeChars`:
  - `p.detectBoxes` at that attempt's zoom;
  - `matchCharsToBoxes`;
  - then, per box, `sortCharsYFirstly` with `util.MedianCharHeight` and `lyt.LineToTextBox`.
  - These are the same calls `buildTextBoxes` makes. The real `processPageBoxes` output is matched to them by
    geometry, never by index.
  - Boxes whose output text is OCR text are counted apart.
- **Lines.** A box's lines come from the `_char_lines` band criterion, ported for upright text only. Orientation is
  not available (`TextChar` has none), so no upright split is made.
- **The comparison.**
  - **Go-as-is:** one `LineToTextBox` over the whole box.
  - **Split:** one `LineToTextBox` per line, with the lines joined by the Go twin of `_wrap_separator`.
  - The split is then the only variable. Each difference is labelled whitespace-only, or order/content.
- **Denominators, per fixture:**
  - pages routed to the merge path;
  - boxes with assigned glyphs;
  - candidate multi-line boxes;
  - differing boxes, split into whitespace-only and order/content.
- **Corpus.**
  - **Real producers:** `test/benchmark/test_docs/Doc1-3.pdf`, `internal/ingestion/forkrun/testdata/thirty-pages.pdf`,
    `internal/parser/parser/testdata/paddleocr_pages.pdf`, and
    `vision_critical_path_20261018/artifact_enrichment/p3_a2/stux_p138-161.pdf`.
  - **Generated, reported apart:** `oracle_t1/t1-figures.pdf` and both RC-408 fixtures.
  - The page counts are recorded. A zero on this corpus is weak evidence: it means "not seen on N pages", not "does
    not occur".
- **Controls:**
  - the synthetic box from `TestSameLineSpacesMultiLineDetectBox` counts as one multi-line box, and its split text
    differs;
  - a single-line synthetic box counts 0.

## RC-343 interplay and writer list (reads, no probe)
- **Callers.** Callers of `LineToTextBox` (`buildTextBoxes`, `CharsToBoxes`) and `ocrMergeChars` (`processPageBoxes`
  `:319`, `:338`) from codegraph, plus a Serena check for function values.
- **Readers.** These readers depend on a box's text being one line: `SameLineSpaces` (RC-343), `Dehyphenate`, and the
  RC-408 vertical merge. Each is listed with the behaviour that a line split would change.

## Binding changes from r2 (sol, APPROVE WITH CHANGES; review cap reached)
The probe source `rc411_probe_test.go` implements these:
1. **Controls.**
   - The RC-343 indented box must count as two lines, and its expected outcome is **no difference**: both texts
     are `re- covery`.
   - The differs control is a negative-gap Latin wrap with no encoded space (`lazy` at x=40, `dog` at x=10 on the
     next line). Go-as-is fuses the two words (`chars_boxes.go:300-303`), and the split keeps the space.
   - A single-line box must count as one line.
2. **The `wrapSeparator` bridge.** A probe-only file `layout/layout_probe_export.go` exports `ProbeWrapSeparator`.
   - A bind mount cannot add a new file under the read-only `/src`, so the whole `internal/deepdoc/parser/pdf`
     directory is overlaid from a scratch copy that contains both probe files.
   - The output goes to the writable `/build/tmp/rc411_out`.
3. **The S5 flag and deferred chars.**
   - **Native vs OCR.** A box counts as native when its `processPageBoxes` text equals its own `LineToTextBox`
     text, and as OCR otherwise. This is a proxy for `buildTextBoxes`' `needOCR`, because `TextBox.IsOCR` is set on
     every merged box (`parser.go:352-355`).
   - **Deferred chars.** Membership is read from `matchCharsToBoxes`' final result, after the re-keep step
     (`parser_ocr.go:535-549`). "assigned" therefore includes deferred chars that were kept again, and
     "neither:height-or-deferred" covers both a drop by height and a deferred char that was not kept again.

## Failure states
- **The probe does not compile:** fall back to the nearest reachable entry, and record the gap.
- **The gate is not met** (no RUN line, a skip, or no JSON): the run failed. Fix the invocation, then rerun.
- **The models fail to load:** M2 and S4-S6 are not run. That is recorded, and S0-S3 still run, since they need no
  analyzer.
- **S0 already lacks the marks:** the cause is in the binding or pdf_oxide. The census runs at S0, and the fix goes
  to a later unit.
- **The fixture page takes a non-merge route:** this is recorded as the finding (route sensitivity, r1 F1). The
  trace of each mark is then not applicable on that page.
