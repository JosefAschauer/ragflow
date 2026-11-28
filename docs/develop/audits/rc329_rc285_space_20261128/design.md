# RC-329 + RC-285: the PDF text layer's encoded word space, one rule in both lab parsers (design v3, 2026-11-28)

Register: RC-329 (encoded space at a same-line box boundary is lost), RC-285 (fork invariant 286, the Line_Break
ID/SA/CJ space rule, not yet in the vendored copy). Handover `handover_20261128c_lab_next.md` item 1. Branch
`lab/rc329-space`, worktree `/home/jo/rf/ragflow_go-rc329` (base `539f0e77b`). RC-129's measured-gap join rule is NOT
part of this design (blocked by data, prod side).

v2 answers sol r1 (`review_r1.md`, REVISE): the per-box boolean flags of v1 (F1, F2, F3a, F3b) are replaced by an
evidence check at the merge; F4-F8 are folded in (see "r1 disposition").

## Hard facts (verified this session)

- **Routing.** Fork-profile datasets (every lab dataset with documents) parse DeepDOC PDFs in the vendored Python:
  `ingestion_service.go:1293` `forkProfileOf` → `runForkDocument` → sidecar `chunk_service.py:140` → `naive.py:269`
  `by_deepdoc` → `RAGFlowPdfParser` (`__ocr` → `_assign_chars` / `_chars_text` → `_text_merge`). Upstream datasets
  (`dataset_kind=upstream`) parse in Go: `parser_dispatch.go:77` → `deepdocpdf.NewParser(cfg).Parse` →
  `buildLayout` (`parser.go:531`) → `TextMerge` (`parser.go:599`). Docling PDFs run neither (fork: `DoclingParser`;
  upstream: remote Docling client). Lab DeepDOC fork documents: the 7 music PDFs.
- **Go page exit.** `processPageBoxes` (`parser.go:310-358`) is the single exit of every page's boxes, for both the
  detector path (`ocrMergeChars`) and the native path (`CharsToBoxes`, `:346`), and it holds the page's text-layer
  `chars` there. (On the scan/garbled branch it appends synthetic chars without geometry or whitespace, `:330-334`.)
- **The vendored file is live, from the main checkout.** `docker/compose.go-app.yml` bind-mounts
  `/home/jo/rf/ragflow_go/vision_sidecar` (main checkout, not this worktree) into api/ingestor/admin; a vendored
  change rewrites `manifest.json` and needs a recreate of the three app containers after the merge.
- **RC-329 reproduces in the vendored Python too** (probe in a throwaway lab-image container, `--network none`,
  `scratchpad/probe_py.py`): two detections `рукописної` | `па` with the space glyph in the gap → `_assign_chars`
  returns no extra box (a whitespace-only leftover run is dropped: `if any(c["text"].strip() ...)`), box texts
  `['рукописної', 'па']`, plain `_text_merge` → `рукописноїпа`. With the space glyph inside the LEFT box at its edge
  the result is the same: `_chars_text` ends with `text.strip()`.
- **Go**: `matchCharsToBoxes` (`parser_ocr.go:472`) skips a glyph overlapping no detect box; `charsOutsideDetectBoxes`
  (`:364`) skips whitespace; so a gap space is consumed by neither (register probe `["рукописної" "па"]`). A space
  glyph inside a Go box survives in its text (`LineToTextBox` joins every char's text, no trim; `matchCharsToBoxes`
  keeps `" "` regardless of height, `:529`). `TextMerge` (`layout.go:418`) is plain `cur.Text += nxt.Text`.
- **Current space rules differ from the fork.** Vendored `_chars_text` keeps every encoded space once (also after
  Han); Go `LineToTextBox` keeps every encoded space (also doubles, also after Han) and appends the glyph's own text
  (NBSP, tab). Fork `11db0f569` (invariant 286, deployed in prod) drops the encoded space after whitespace and after
  a last base char with Line_Break ID/SA/CJ. Keeping the space after Han in the lab was incidental: the RC-128 design
  and `test_pdf_text_layer.py` have no cell or note on it. The fork pin has 56 vectors (35 keep, 21 drop) + 1 wiring.
- **Geometric word-space recovery** is guarded by a CJK pattern only: vendored `_CJK_PATTERN` (`pdf_parser.py:232`)
  and Go `hasCJK`/`pdf.IsCJK`; neither covers Thai, Lao, Khmer, Myanmar (Line_Break SA). If the encoded-space branch
  drops a Thai space, the gap branch puts it back.
- **Unicode data.** No Go dependency exposes UAX #14 classes (`go.mod`: `golang.org/x/text v0.43.0`, no `uniseg`).
  Lab image and prod `ragflow_test` both: Python 3.13.11, `regex` 2025.11.3, `unicodedata` 15.1.0;
  `\p{Line_Break=Complex_Context}` resolves (read-only probe, 2026-11-28). sol r1: U+2FFFD is `Cn` with
  Line_Break=ID, so the table must cover unassigned code points.
- **Go blast radius** (`codegraph impact LineToTextBox`): `CharsToBoxes`, `processPageBoxes`, `ocrMergeChars`,
  `buildTextBoxes`; tests `chars_boxes_test.go`, `chars_boxes_superscript_test.go`, `dehyphen_pdf_test.go` (manual),
  `batch_smoke_test.go`. `TextMerge` callers: `buildLayout`, `layout_test.go`, `snapshot_test.go`. `TextBox` is
  `doctype.TextBox` (new fields are zero for every other producer). Exact section-text goldens are `cgo && manual`
  (not run by `build.sh --test`). `FilterWatermarkBoxes` pins that a space-padded box survives (`watermark_test.go:147`).
- **Dehyphenate** (`dehyphen.go`, upstream `02b668c1d`, "temporary workaround"): `cleanIntraWordHyphens` runs on every
  box; `lineBreakHyphenRE` `(\p{L})[-‐‑⁃]\s(\p{L})` rejoins `re- covery` inside one box (pin
  `TestDehyphenateLineBreakASCIIHyphenWithSpace`). Inside one box that shape comes from OCR text (a multi-line detect
  box recognised and joined with `" "`, `buildTextBoxes:762`); a text-layer box never puts a space at a line break
  (`LineToTextBox`'s gap test sees a negative x-gap at a new line). On text-layer text the rule joins a same-line
  `pre- and post-` into `preand post-` (pre-existing for an in-box encoded space; this branch would add the gap case).

## Decision

1. **Converge on invariant 286 in both lab parsers** (the fork's reviewed, pinned, deployed rule) for an encoded space
   that follows content inside a box. The lab's keep-after-Han was incidental.
2. **A boundary space is decided at the horizontal merge from evidence, not from a flag assigned to a box.** Each box
   records the extent of its non-whitespace text (`text_x0`, `text_x1`); each page keeps its encoded whitespace
   glyphs. At a merge of `cur` with `nxt`, one space is inserted iff some whitespace glyph of the page lies strictly
   between `cur.text_x1` and `nxt.text_x0` (glyph centre), on the line (glyph centre-y inside both boxes' top..bottom),
   and the separator guards hold (below). No neighbour is chosen, so a run, a padded detection, a removed neighbour
   or a reversed pair cannot misplace it: a reversed pair has an empty interval; a glyph inside either box's text
   extent is already in that text. It restores only a space the PDF encodes, so a mid-token split stays unspaced.
3. **A dropped encoded space suppresses the geometric gap test across that glyph** (in-box, both parsers), so
   geometry cannot undo the predicate. Geometric recovery without an encoded space is unchanged (SA scripts gaining
   geometric spaces there is pre-existing, registered). Go's uncovered-run stream keeps stripping whitespace as today
   (v3, sol r2 R4): today an encoded space there is lost and geometry adds one, so 286 does not reach that path, and
   no run is split differently. Recorded as a known gap, not a regression.
4. **Box text edges are not changed** (vendored: stripped as today; Go: a leading whitespace glyph before any content
   is kept as today, so `FilterWatermarkBoxes` sees the same text). The separator guards against doubles.
5. **The predicate governs a `" "` glyph only, as in the fork** (v3, sol r2 R7). Any other whitespace glyph (NBSP,
   tab) keeps today's handling: vendored appends one `" "` unless the text already ends in whitespace (RC-128; the
   fork appends the glyph itself); Go appends the glyph's text. A gap glyph of any whitespace kind is separator
   evidence; the predicate applies at every separator.
6. **Dehyphenate skips only the spaces the merge restored** (v3, replaces v2's U5 provenance flag, sol r2 R5/R6):
   `TextMerge` records the byte offset of each separator it inserts; `cleanIntraWordHyphens` leaves a
   `lineBreakHyphenRE` match alone when its whitespace sits at a recorded offset. Every other in-box rejoin (OCR
   lines, scan/garbled pages, multi-line detect boxes, an in-box encoded `pre- and`) behaves exactly as today. The
   in-box encoded `pre- and post-` → `preand post-` stays pre-existing and is registered.

## Separator rule (both parsers, one definition)

Merge `cur` (left) with `nxt` (right) on one page and line, as `_text_merge` / `TextMerge` already decide. `sep = " "`
iff all hold:
- both texts are non-empty after stripping;
- `cur.text` does not end and `nxt.text` does not start with a whitespace char (the table's `space` class in Go,
  `str.isspace` in Python);
- a page whitespace glyph `g` (upright; Python `upright` true, Go: every glyph, `TextChar` has no orientation — see
  P19) has `cur.text_x1 <= g.cx <= nxt.text_x0` and `max(cur.top, nxt.top) <= g.cy <= min(cur.bottom, nxt.bottom)`,
  with `cur`/`nxt` top/bottom as they are at this join (after earlier merges averaged them) and `g.cy` in the SAME
  frame as the boxes: Python adds `page_cum_height[page_number - 1]` to the stored page-local centre y (boxes are
  shifted at `pdf_parser.py:977-978` before every `_text_merge` caller; sol r2 R1); Go boxes and glyphs are both
  page-local;
- `keeps_text_layer_space(cur.text)` (invariant 286, on the left text).
Merged box: `text += sep + nxt.text`, `text_x1 = nxt.text_x1` (`text_x0` stays). A box without char-layer text
(OCR-filled) uses its box `x0`/`x1` as text extent (a padded OCR box can reject a real boundary glyph: output equals
today, sol r2 R3).

## Units

### U1 — shared predicate and class golden (input: fork `11db0f569`; output: predicate on both sides + golden)
- Vendored `pdf_parser.py`: `import regex`, `_UNSPACED_SCRIPT_CHAR`, `_keeps_text_layer_space` exactly as the fork.
- Go `layout/text_layer_space.go`: `KeepsTextLayerSpace(prev string) bool`, spelled as the fork: `prev == ""` or its
  last rune is `space` → false; scan runes backward: `space` → true; `skip` → continue; `punct_keep` → true;
  otherwise → `!unspaced(r)`; scan exhausted → true.
- Table `layout/text_layer_space_classes.json` (`go:embed`): sorted `[lo, hi]` ranges over 0..0x10FFFF (unassigned
  and private code points included) for `space` (`str.isspace`), `skip` (`M*`, `Cf`, and `P*` with EAW W/F),
  `punct_keep` (other `P*`), `unspaced` (`\p{Line_Break=ID}|\p{Line_Break=SA}|\p{Line_Break=CJ}`), plus `regex`
  version and `unicodedata.unidata_version`. Classes are tested in the fork's order, so overlaps resolve as in Python.
  Go never consults its own `unicode` tables for these decisions.
- Generator `vision_sidecar/gen_text_layer_space_classes.py` (lab image, `python3 -B`, writes the JSON). Sidecar test
  `test_text_layer_space.py`: committed JSON equals the live derivation (drift on a `regex`/Python upgrade fails).
- Cells golden `layout/testdata/text_layer_space_cells.json`: the fork's 56 vectors plus `"漢\u200d"` (ZWJ after
  Han), a lone `"\u200d"`, and astral Han + variation selector (`"\U00020000\ufe00"`); the JSON stores escapes. Read by the Go test and the sidecar test (mounted
  read-only like the other Go goldens).
- Failure state: `regex` missing or a version mismatch between table and cells → stop U1, report; never hand-edit.

### U2 — vendored parser (input: U1; output: `pdf_parser.py` hunks + pins)
- `_chars_text`: a `" "` glyph appends `" "` iff `_keeps_text_layer_space(text)`; other whitespace as today; a
  dropped space sets `suppress` so the next glyph's geometric-gap test is skipped (reset after that glyph).
- `__ocr`: keep the page's upright whitespace glyphs as `self._space_glyphs[pagenum - 1]` (page-local centre x/y;
  `_text_merge` shifts y by `page_cum_height`); set
  `b["text_x0"]`, `b["text_x1"]` from the box's non-whitespace chars next to `b["text"] = self._chars_text(...)`
  (extra leftover boxes included); a box that ends up OCR-filled uses its box `x0`/`x1`. `_assign_chars` is unchanged.
- `_text_merge`: the separator rule above; the merged box updates `text_x1`.
- Key hygiene (F8): `_text_merge` pops `text_x0`/`text_x1` from every box at its end; `_space_glyphs` is reset per
  `__images__` call.
- Failure state: a reportlab fixture cannot place a glyph where a cell needs it → record, build the cell at the
  `_text_merge` level with hand-made boxes, keep the end-to-end wiring cell (P20) on a fixture that works.

### U3 — Go parser (input: U1; output: Go hunks + pins)
- `LineToTextBox`: a whitespace glyph before any content is appended as today; after content a `" "` glyph is
  appended iff `KeepsTextLayerSpace(text so far)` (a dropped one sets `suppress` for the next glyph's gap test);
  other whitespace glyphs are appended as today (their own text). Records `TextX0`/`TextX1` over non-whitespace
  chars. Applies to `CharsToBoxes` as well. Known divergence (pre-existing, recorded): a leading in-box `" "` after a
  Han-ending neighbour (`漢` \| `␠字`) keeps today's text `漢 字`, while the gap-glyph case gives `漢字`.
- `buildTextBoxes`: copies `TextX0`/`TextX1` from `lineBox`; an OCR-filled box takes its detect box `X0`/`X1`.
- `charsOutsideDetectBoxes`: unchanged (decision 3).
- `doctype.TextBox`: `TextX0, TextX1 float64`, `LineSpaces []TextPoint` (centre x/y of whitespace glyphs whose
  centre y lies in the box's top..bottom when attached), `RestoredSpaces []int` (byte offsets of merge-restored
  separators, U5), all `json:"-"`.
- `processPageBoxes` end: `lyt.AttachLineSpaces(boxes, chars)` (page-local; reaches every box that can merge — sol r2
  Q2 traced `enrichOnePageWithDeepDoc`, `assembleDocument`, the dedup/removal passes: none rewrites `Text`/`X0`/`X1`
  before `TextMerge`). Boxes with `TextX0 == TextX1 == 0` (other producers) never get a separator.
- `TextMerge`: the separator rule, testing each point of `cur.LineSpaces ∪ nxt.LineSpaces` against the x-interval
  and the current band (sol r2 R2: points, not x values); merged box: `TextX1 = nxt.TextX1`, `LineSpaces` = union,
  `RestoredSpaces` += the inserted offset (plus `nxt`'s own, shifted by the prefix length).
- Failure state: a `build.sh --test` pin or the manual goldens move → list each moved case old/new in the record; a
  move that is not a restored encoded space or an invariant-286 drop is a defect, stop.

### U5 — Go Dehyphenate leaves merge-restored spaces alone (input: U3's `RestoredSpaces`; output: `dehyphen.go` + pins)
- `cleanIntraWordHyphens(text, restored)`: the U+FFFD / U+00AD cleaning unchanged; a `lineBreakHyphenRE` match whose
  whitespace byte offset is in `restored` is kept verbatim, every other match rejoins as today. Offsets are valid:
  only sorting runs between `TextMerge` and `Dehyphenate` (`FinalReadingOrderMerge`); `joinBrokenHyphen` shifts the
  continuation's offsets by the kept prefix length; the garbage cleaning runs after the hyphen decision on offsets
  computed before any deletion (implementation: decide the matches first, then rewrite once).
- Failure state: an existing dehyphen pin changes → stop, report.

### U4 — record, register, rebase prompt (input: U1-U5 results)
- Register: RC-329 and RC-285 lab lines (fixed, deployed, with the known gaps: Go uncovered runs outside 286, Go
  leading in-box space after Han, NBSP/tab outside the predicate); new candidates (pre-existing): Go in-box encoded
  `pre- and` → `preand` (`cleanIntraWordHyphens`); geometric recovery spaces SA scripts in both lab parsers; fork
  applicability of the boundary-space evidence check (fork `_text_merge` concatenates, box text is stripped) →
  message prod.
- `go_lab_rebase_prompt.md`: new entry superseding L92 (vendored hunks, Go table + goldens, separator invariant, U5).
- Manifest: `vendor_tool.py` lab_change for `pdf_parser.py`.

## Pin matrix (one pin per cell)

| # | Cell | Py | Go |
|---|------|----|----|
| P1 | 59 predicate vectors (golden, U1) | ✓ | ✓ |
| P2 | class table equals the live derivation | ✓ | — |
| P3 | in-box encoded space after Ukrainian `ї` kept | ✓ | ✓ |
| P4 | in-box encoded space after Han dropped (`漢 字` → `漢字`) | ✓ | ✓ |
| P5 | Thai encoded space dropped in a box, not re-added by geometry (Py kills M5; Go's gap test already skips a whitespace predecessor, so Go M5 is equivalent and not run) | ✓ | ✓ |
| P6 | Han + space + Latin dropped per 286, geometry suppressed | ✓ | ✓ |
| P7 | gap space between two detections → `рукописної па`, on page 1 AND on page 2 (R1) | ✓✓ | ✓ |
| P8 | space inside the left box at its trailing edge → merge has one space | ✓ | ✓ |
| P9 | space inside the right box at its leading edge → merge has one space (Go: today's text kept, no double) | ✓ | ✓ |
| P10 | gap space detection ↔ uncovered run | ✓ | ✓ |
| P11 | gap space uncovered run ↔ uncovered run (and Go native `CharsToBoxes` split) | ✓ | ✓✓ |
| P12 | gap space after Han between two detections → no space | ✓ | ✓ |
| P13 | no encoded space at a split (`(1+` \| `2)`) → no space (RC-129 control) | ✓ | ✓ |
| P14 | detection A straddled by the glyph, box Z to its left: Z\|A gets no space (F3a) | ✓ | ✓ |
| P15 | detection `a`, uncovered run `b␠`, detection `c` (sol's F1 probe): `ab c`, no space at a\|b (F1) | ✓ | ✓ |
| P16 | chains: `a␠b␠c`, right-edge-only chain, and `a␠b` + `c` with no glyph (stale evidence not reused) | ✓ | ✓ |
| P17 | OCR-filled neighbour: separator from its box extent; padded OCR box rejects a glyph inside its padding (today's output) | ✓ | ✓ |
| P18 | doubles collapse in-box (`a  b` → `a b`) | ✓ | ✓ |
| P18b | NBSP after Han: Py one `" "` (today), Go the NBSP (today); predicate not applied (fork parity on `" "` only) | ✓ | ✓ |
| P18c | Go leading in-box `" "` after a Han neighbour: `漢 字` (recorded divergence) | — | ✓ |
| P18d | two glyphs, same x, different lines: only the in-band one counts (R2) | ✓ | ✓ |
| P19 | rotated: Py a non-upright whitespace glyph gives no space; Go not applicable (no orientation), documented | ✓ | — |
| P20 | reversed pair (right box first): no space | ✓ | ✓ |
| P21 | non-merging neighbours (other layoutno / column): texts unchanged | ✓ | ✓ |
| P22 | U5: merge-restored `pre-` \| `and post-` → `pre- and post-`; in-box `re- covery` → `recovery` (today); in-box encoded `pre- and` → `preand` (today, registered); FFFD cleaning unchanged; offsets survive `joinBrokenHyphen` | — | ✓ |
| P23 | watermark: a space-padded box still survives `FilterWatermarkBoxes` (existing pin stays green) | — | ✓ |
| P24 | wiring: Py end-to-end through `__images__` + `_text_merge` on a two-page reportlab PDF (the gap case on page 2); Go through `processPageBoxes` → `TextMerge` → `Dehyphenate` on fixture boxes | ✓ | ✓ |
| P25 | Go uncovered runs: split unchanged by this branch (existing `CharsToBoxes` pins stay green; R4 control) | — | ✓ |

Mutants (each must be killed): M1 predicate → keep-all; M2 SA removed from the table; M3 separator without the glyph
check; M4 separator ignores the predicate; M5 (Py only) geometry not suppressed after a drop; M6 interval uses box
`x0/x1` instead of text extent (P14); M7 merged `text_x1` not updated (P16); M8 y-band check removed (P18d); M9 (Py)
glyph y not shifted by `page_cum_height` (P7 page 2); M10 U5 ignores `RestoredSpaces` (P22); M11 the double-space
guard removed (P8/P9); M12 predicate applied to NBSP (P18b); M13 Go `LineSpaces` matched by x only (P18d).

## Verification

- Go: `bash build.sh --test ./internal/deepdoc/parser/pdf/...`; local manual tier for the exact goldens
  (`bash build.sh --test-manual ./internal/deepdoc/parser/pdf/...` for the snapshot/section goldens, and
  `TestDehyphenateRealPDF` with `RAGFLOW_TEST_PDF` set to the PDF its header names; if that PDF is not on the host,
  record the pin as UNVERIFIED), each moved case listed; `bash build.sh --go`, binary help per mode, `ld.lld` version.
- Sidecar: `test_text_layer_space`, `test_pdf_text_layer`, `test_vendor` in the lab runtime (README loop), host
  `pyright --project vision_sidecar/pyrightconfig.lab.json`, `python3 -B vision_sidecar/vendor_tool.py verify`.
- Deploy (lab, after the merge into the main checkout): preflight (no RUNNING task), Go binary to the three app
  services, recreate api/ingestor/admin for the manifest, reparse the 7 music DeepDOC PDFs; gate: every chunk text
  change is a restored encoded space or an invariant-286 drop; smoke retrieval 3/3; log scan
  `byte drift|traceback|panic`.

## r1 disposition

F1, F2, F3a, F3b: replaced by decision 2 (no assignment; interval + band evidence at the merge; Go leading in-box space
kept as today). F4: U3 keeps uncovered whitespace; Go P5 on an uncovered run, M5/M9. F5: U5 (fixed in this branch).
F6: U1 table (full range, own `space` class), U3 appends `" "`, 56 + 3 vectors. F7: P16, P17, P19, manual goldens,
deploy gate, M6-M11. F8: keys popped.

## r2 disposition (v3, no further review round: cap reached; the code diff gets its own review)

Review `review_r2.md` (REVISE; one blocking after re-rating). R1 (blocking): Python glyph y shifted by
`page_cum_height`, page-2 cells P7/P24, M9. R2: Go `LineSpaces` are points, tested against the current band, P18d,
M13. R3: P17 padded-OCR cell (today's output). R4: v2's uncovered-whitespace change reverted (decision 3), P25
control. R5/R6: U5 rebuilt on merge-restored offsets — no provenance flag, every existing rejoin unchanged. R7:
predicate on `" "` only (decision 5), P18b/P18c, M12. R8: Go M5 dropped as equivalent, manual pin needs
`RAGFLOW_TEST_PDF`, page-2 cells. Remaining risk after v3: the known gaps listed in U4 (all pre-existing behaviour
kept), and the removed-neighbour space (accepted, below).

## Residual risk

- Not measured on real documents beyond the music set; the probes are the evidence for the defect.
- A whitespace glyph of a removed box (header/footer, watermark) between two merging boxes still yields a space; it
  is an encoded space at that position, so the risk is a space where content was removed, not a split word.
- Prod/lab difference until prod ports the boundary check (sent as a candidate).
