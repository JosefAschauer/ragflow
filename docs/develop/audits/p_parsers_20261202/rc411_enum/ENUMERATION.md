# RC-411 / RC-418 enumeration: result (2026-12-04, lab)

This is the enumeration only. It contains no fix. The measurement design is `DESIGN.md` (sol r1 REVISE, then r2
APPROVE WITH CHANGES; the review cap is reached). The probe source is `probe/rc411_probe_test.go.txt` plus
`probe/layout_probe_export.go.txt`; they are stored as `.txt` so `go ./...` never compiles them. The fixtures come
from `make_census.py`.

## Runs
Every run went through `docker/go-lab-test.sh`, under the unit lock, with `RAGFLOW_GO_TAGS=integration`, the real
in-process DeepDOC analyzer (builder `MODEL_DIR`), and the probe overlaid on a scratch copy of
`internal/deepdoc/parser/pdf`. The design's gate is met for all three runs: the `=== RUN TestRC411Probe` line,
`--- PASS`, and one JSON per fixture. Each `probe_log_excerpt.txt` holds those lines.
- In each run, `build.sh --test` also ran `./internal/deepdoc/native/...` with the integration tag. Those tests fail
  without their gitignored testdata. That is the side effect the review predicted, and it lies outside the gate.

| Run | Fixtures | Output |
|---|---|---|
| run1 | corpus: 6 real-producer files (60 pages) and 3 generated | `run1/` |
| run2 | 5 census PDFs (decomposed Latin, Vietnamese, Arabic, Hebrew, Devanagari), with the corpus repeated | `run2/` |
| run3 | the census again, plus tight leading and RC-408 fixture 2. Adds the branch label (detect+recognize vs merge fallback), the trace on fallback pages, selection by zero width, the S3/S5 texts, and `IsScanNoise` on paragraph strings | `run3/` |

The stored probe source is run3's version. Run1 and run2 used the earlier version committed at `c6f1925f5`.

Controls (`run1/controls.json`, unchanged in later runs) all behave as designed:
- The RC-343 indented box has 2 lines and both texts are `re- covery` (no difference).
- The negative-gap wrap has 2 lines: Go gives `lazydog` and the split gives `lazy dog`, a whitespace difference.
- A single-line box has 1 line.

## RC-418: mechanism located

**Fixture 2** (`rc408_wraps2.pdf`, run1 and run3):

| Stage | Thai marks (Mn) | Thai base |
|---|---|---|
| S0 binding `ExtractChars` | 70 | 189 |
| S1 `GetPageChars` | 70 | 189 |
| S2 `GetDedupePageChars` | 70 (0 dropped) | 189 |
| S3 `Engine.ExtractChars` | 70 | 189 |
| S4 per-mark trace | 70 of 70 `neither:no-box-overlap` | n/a |
| S5 `processPageBoxes` output | 0 | 189 |
| S6 `ParseRaw` | 0 | 189 |

- The route is `merge`: not scan noise, not garbled, no zoom retry, 13 detect boxes, all 13 with native text.
- **Geometry** (S0): pdf_oxide reports every mark with `Width 0`. For example `้` (U+0E49) sits at x=129.14 with
  width 0, right after `น` (width 8.44). At S1 and S3 its `X0 == X1`.
- **Mechanism.**
  - `matchCharsToBoxes` assigns a char only when `charBoxOverlapRatio` ≥ 1e-6 (`parser_ocr.go:483-487`). For a
    zero-width char that ratio's intersection is 0 (`util/geometry.go:255`); the zero-width padding at
    `parser_ocr.go:646-650` pads only the divisor. So the mark is never assigned.
  - `charsOutsideDetectBoxes` then skips it, because `usableNativeChar` requires `X0 < X1` (`:394`). The mark lands
    in neither path and is lost silently.
  - `dedupeChars` is cleared: 0 drops on every fixture.
- **Scope (review F1).** The loss is proven on the merge route with at least one detect box. With no detect box,
  `ocrMergeChars` returns nil (`parser_ocr.go:338-339`), and `CharsToBoxes` keeps every glyph
  (`chars_boxes.go:315-326`).
- **Why the vendored sidecar keeps them.** The lab's RC-128 `_assign_chars` (`vendor/deepdoc/parser/pdf_parser.py:912`,
  called at `:983`) gives each char to the smallest detection holding its **centre**. A zero-width glyph has a
  centre. Chars that no detection holds become boxes of their own, so no char is dropped.
- **Prod likely has a twin (review F2; RC-425).** Prod has not taken RC-128: its production status is open.
  - Prod still assigns by overlap: `find_overlapped` at `deepdoc/parser/pdf_parser.py:879` in ragflow_p1 `56813ae48`,
    read-only. Its `overlapped_area` returns 0 when `x1 - x0 == 0` (`recognizer.py:107-123`). An unmatched char goes
    to `lefted_chars`, and nothing reads that list after it is filled (`:881`, `:886`, `:1697`).
  - pdfplumber reports every mark at width 0: 70/70 on fixture 2, 25/25 Arabic, 9/9 decomposed Latin (measured in
    the lab image).
  - Prod's actual output on these fixtures is not measured.

**Census** (run2 and run3; FreeSerif for every script; pdfplumber reads every mark back, `census_fixtures.json`;
reportlab shaping `shaped=false`):

| Script | Route | Mn at S3 | Mn kept (S5/S6) | Mc kept |
|---|---|---|---|---|
| Thai (fixture 2) | merge | 70 | 0 | n/a |
| Latin, decomposed (`e`+U+0301/0300) | merge | 9 | 0 (trace: 9 zero-width, `neither`) | n/a |
| Arabic harakat | merge fallback | 25 | 0 (trace: 25 zero-width, `neither`) | n/a |
| Devanagari | merge fallback | 11 | 0 (trace: 11 zero-width, `neither`) | 9 of 9 (width-bearing, `assigned`) |
| Hebrew points | detect+recognize | 19 | 0 (OCR text, see RC-424) | n/a |
| Vietnamese (NFD) | detect+recognize | 19 | 0 (OCR text, see RC-424) | n/a |

- On the merge paths, S5 equals the S3 text minus its zero-width marks, rune for rune. For example, Arabic S5 reads
  `كتب الولد درسه في البيت ...` (run3 `S3Text`/`S5Text`).
- **The rule is geometric, not per script:** a glyph that pdf_oxide reports with zero width is lost on the merge path.
  Width-bearing combining glyphs (the Devanagari Mc) survive.
  - Which marks pdf_oxide reports as zero-width depends on the font's advance widths. The census uses one producer
    (reportlab, embedded TTF, unshaped).
- **Not measured:** other producers; Cf glyphs such as ZWJ and ZWNJ (the trace now selects by zero width, and none
  occurred in these fixtures).
  - Precomposed (NFC) Latin and Vietnamese have no combining marks, so this does not affect them. Hebrew points stay
    combining under NFC: its S3 text still has 19 Mn after NFC.

## RC-424 (new): scan-noise routing of mark-dense text
- **Mechanism.** `processPage` computes `isScanNoise := util.IsScanNoise(...)` (`parser.go:187`). A scan-noise page
  skips the merge path (`parser.go:316-317`).
  - `IsScanNoise` (`util/garbled.go:339`) first returns false in two cases: under 30 non-space chars, or a digit
    share of at least 10% (about `:398-407`).
  - Otherwise it needs one run of 4 or more lowercase Latin letters, or 2 or more CJK, or 4 or more non-ASCII
    letters. A combining mark is not a letter, so it resets the run (`:387-393` for non-ASCII letters, and the `Ll`
    run alike).
  - `IsGarbledPage` calls `IsScanNoise` twice. The call at `:310` (with `PdfOxideUnmappedGarbled`) has no alphabet
    guard. The call at `:321` sits behind the `OcrCanRepresent` early return (`:313-316`). `processPage`'s direct
    call has no guard.
- **Measured** (run3 `scan_noise_strings.json`, paragraph strings of 101-288 runes): `IsScanNoise` is true only for
  fully pointed Hebrew (154 runes). It is false for ordinary Hindi, pointed and unpointed Arabic, unpointed Hebrew,
  NFC and NFD Vietnamese, and Thai.
  - The short census pages (44-73 runes, one line) trip it for Arabic, Hebrew, Devanagari and Vietnamese. The trigger
    is therefore mark density over the whole page: one run of ≥4 anywhere clears it. Pointed Hebrew trips it at
    paragraph length.
- **Consequence on the census pages:**
  - Arabic and Devanagari: detect+recognize returned nothing, so the page took the merge fallback (`parser.go:338`).
    The text layer was kept, minus RC-418's marks.
  - Hebrew: the OCR text replaced a clean text layer with garbage. `ספור דבר מכתב ...` became `0977 722 222P 27 27 287`
    (run3).
  - Vietnamese: the OCR text lost almost every diacritic. `Việt Nam người học tiếng` became `Viet Nam nguoi hoc
    tiéng`; only one precomposed `é` came back.
- **Fork twin:** none. The vendored parser has no scan-noise route: `_is_garbled_char`, `_is_garbled_text` and
  `_is_garbled_by_font_encoding` only, and RC-128 keeps the text layer. This is Go only.
- **The probe's `Garbled` flag shows what the deployed binary does, not a builder artefact.** The OCR alphabet does not
  load in the builder or in the lab runtime (RC-428), so `OcrCanRepresent` is always true (`garbled.go:249`). The
  route above depends on `isScanNoise` alone.

## RC-411: frequency of multi-line detect boxes
- **Real producers** (run1), the merge route only:
  - Doc1-3 (3 body-text pages, 49 boxes);
  - thirty-pages (30 pages, one box per page);
  - stux p138-161 (7 merge pages, 7 boxes);
  - paddleocr_pages (3 pages, routed `none→CharsToBoxes`, so not on this path).
  - Total: 86 glyph-carrying boxes, **0 multi-line**, all native text.
  - The effective sample is 49 boxes on 3 pages. The other 37 boxes are single-line pages: 30 of 50-51 runes and
    7 of 3 runes.
  - 17 of the 24 stux pages left the merge route. Run1's label does not separate detect+recognize from the merge
    fallback. Their S5 holds 3-4 times the S3 runes, which a merge fallback cannot produce, so detect+recognize is
    inferred.
- **Generated:**
  - RC-408 fixtures 1 and 2: 29 boxes;
  - `t1-figures`: 18 boxes;
  - tight leading (run3; 14 pt type at leading 16, 14 and 12): 15 boxes.
  - Total: 62 boxes, 0 multi-line.
- **Reading.** The real detector produced line-level boxes on everything measured, including ink-overlapping leading.
  The real-producer denominator is thin: three dense pages, and the rest one box per page. This is "not seen on 148
  boxes", not "does not occur".

## Writer and reader list (reads)
- **Box text writers:**
  - `LineToTextBox` (`layout/chars_boxes.go:253`), from `buildTextBoxes` (`parser_ocr.go:677`) and from
    `CharsToBoxes` (`chars_boxes.go:57`).
  - `CharsToBoxes` is reached from the uncovered-char path (`parser_ocr.go:347`) and from the no-detect fallback
    (`parser.go:346`).
- **Readers that rely on a box being one line:**
  - `SameLineSpaces` (RC-343): set at `parser_ocr.go:680`, cleared on OCR at `:702`, carried by `TextMerge`
    (`layout/layout.go:421`, `:450-458`) and by `Dehyphenate` (`parser.go:615`, `layout/dehyphen.go:43`, `:141-149`).
  - The RC-408 vertical merge (`mergeTwoBoxes`, `layout.go:706`, `wrapSeparator`).
  - A line split inside `buildTextBoxes` would move a wrap from "inside one box" to "between boxes", where the
    vertical merge writes `wrapSeparator` and `Dehyphenate` rejoins.
- **Zero-width chars (RC-418) pass through these:**
  - `matchCharsToBoxes` (`parser_ocr.go:472`), `charBoxOverlapRatio` (`:643`), and `charsOutsideDetectBoxes` /
    `usableNativeChar` (`:363`, `:389`);
  - outside the merge path, `CharsToBoxes` keeps them (`LineToTextBox` writes every non-space glyph,
    `chars_boxes.go:315-326`).

## Classes (rule: `feedback_fix_all_branch_bugs`)
- **RC-418: C, settled** (after the review; the lead checked the census).
  - The mechanism is located and deterministic. It loses text on every merge-route page (at least one detect box)
    of a Go-native DeepDOC parse whose text layer has zero-width marks: Thai and other Indic scripts, harakat,
    decomposed Latin.
  - **Census** (`audits/readiness_20261107/prod_usage_census.md`):
    - Prod parses its 15 DeepDOC datasets (naive 8,429 docs, book 1,405) through the fork path. The lab serves that
      path from the vendored sidecar, which keeps the marks.
    - The Go DeepDOC path is reached by upstream-kind datasets and by the upstream chunker ids. Neither has census
      use: `paper` has 1 doc. So the class is C, not A.
    - It is not B: no P-PARSERS document plans changes to `matchCharsToBoxes`, `usableNativeChar`, `IsScanNoise` or
      `processPageBoxes`. T0, T1 and T2 were checked (result review Q4).
  - Triggers:
    - P-PARSERS plans a Go text-layer unit. RC-418, RC-424 and RC-428 then ride along, as B.
    - Go DeepDOC PDF parsing enters go-live use.
  - Fix shape for its design: give a zero-area glyph to the box holding its centre, or to its base glyph's box (the
    fork's RC-128 rule). Keep it out of `usableNativeChar`'s rejection, and pin per script cell.
- **RC-411: stays B, provisional.**
  - 0 of 148 boxes is too thin to move it to C (advisor). The probe and the tight-leading fixture are reusable.
  - Trigger to move it to C: a larger real-producer census with the same result.
- **RC-424: C**, with RC-418's census reasoning and triggers.
  - Go only. It loses data: the Hebrew text became garbage, and Vietnamese lost almost every diacritic.
  - The reach shown is fully pointed Hebrew, and short pages of mark-dense scripts. Fully vocalised Arabic is not
    measured: the test string left `ال` unpointed, which supplies a run of 4.
  - Fix shape for its design: let combining marks (M*) continue a letter run in `IsScanNoise`. The
    `OcrCanRepresent` guard is not an option until RC-428 is fixed.
- **RC-428 (new): C, same reasoning.**
  - The OCR alphabet is read from `<root>/internal/rag/res/deepdoc/ocr.res` (`util/garbled.go:224`). That file
    exists neither in the repo nor in the lab ingestor; the image ships it at `MODEL_DIR`.
  - So `OcrCanRepresent` is always true. Both of its guards are dead: `IsGarbledPage` at `:315` and
    `buildTextBoxes` at `parser_ocr.go:693`.
  - This is also why the probe's `Garbled` flag reads true on the census pages.

## Not done here
- Runtime confirmation of RC-424 through the API. The probe runs the real parser path, but not the deployed binary.
- A census of other producers, Cf glyphs, and the real-world rate of short mark-dense pages.
