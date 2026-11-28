# RC-329 + RC-285: the PDF text layer's encoded word space, one rule in both lab parsers (design v1, 2026-11-28)

Register: RC-329 (encoded space in a gap between two same-line boxes is lost), RC-285 (fork invariant 286, the
Line_Break ID/SA/CJ space rule, not yet in the vendored copy). Handover `handover_20261128c_lab_next.md` item 1.
Branch `lab/rc329-space`, worktree `/home/jo/rf/ragflow_go-rc329` (base `539f0e77b`). RC-129's measured-gap join rule
is NOT part of this design (blocked by data, prod side).

## Hard facts (verified this session)

- **Routing.** Fork-profile datasets (every lab dataset with documents) parse DeepDOC PDFs in the vendored Python:
  `ingestion_service.go:1293` `forkProfileOf` → `runForkDocument` → sidecar `chunk_service.py:140` → `naive.py:269`
  `by_deepdoc` → `RAGFlowPdfParser` (`__ocr` → `_assign_chars` / `_chars_text` → `_text_merge`). Upstream datasets
  (`dataset_kind=upstream`) parse in Go: `parser_dispatch.go:77` → `deepdocpdf.NewParser(cfg).Parse` →
  `buildLayout` (`parser.go:531`) → `ocrMergeChars` / `CharsToBoxes` → `TextMerge` (`parser.go:599`). Docling PDFs
  run neither (fork: `DoclingParser`; upstream: remote Docling client). Lab DeepDOC fork documents: the 7 music PDFs.
- **The vendored file is live.** `vision_sidecar` is bind-mounted into api/ingestor/admin (`/sidecar`); a vendored
  change rewrites `manifest.json` and needs a recreate of the three app containers.
- **RC-329 reproduces in the vendored Python too** (probe in a throwaway lab-image container, `--network none`,
  `scratchpad/probe_py.py`): two detections `рукописної` | `па` with the space glyph in the gap → `_assign_chars`
  returns no extra box (a whitespace-only leftover run is dropped: `if any(c["text"].strip() ...)`), box texts
  `['рукописної', 'па']`, plain `_text_merge` → `рукописноїпа`. With the space glyph inside the LEFT box at its edge
  the result is the same: `_chars_text` ends with `text.strip()`. So in the vendored copy every encoded space at a
  box boundary is lost, not only one in the gap.
- **Go**: `matchCharsToBoxes` (`parser_ocr.go:472`) skips a glyph overlapping no detect box; `charsOutsideDetectBoxes`
  (`:364`) skips whitespace; so a gap space is consumed by neither (register probe `["рукописної" "па"]`). A space
  glyph INSIDE a Go box survives: `LineToTextBox` (`chars_boxes.go:248`) joins every char's text, no trim, and
  `buildTextBoxes` assigns `lineBox.Text` untrimmed. `TextMerge` (`layout.go:418`) is plain `cur.Text += nxt.Text`.
- **Current space rules differ from the fork.** Vendored `_chars_text` keeps every encoded space once (also after
  Han); Go `LineToTextBox` keeps every encoded space (also doubles, also after Han). Fork `11db0f569` (invariant 286,
  deployed in prod) drops the encoded space after whitespace and after a last base char with Line_Break ID/SA/CJ.
  Keeping the space after Han in the lab was incidental: the RC-128 design and `test_pdf_text_layer.py` have no cell
  or note on it.
- **Geometric word-space recovery** is guarded by a CJK pattern only: vendored `_CJK_PATTERN` (`pdf_parser.py:232`:
  Hangul Jamo, kana, CJK, Hangul syllables) and Go `hasCJK`/`pdf.IsCJK`. Neither covers Thai, Lao, Khmer, Myanmar
  (Line_Break SA). So if the encoded-space branch drops a Thai space, the gap branch (gap = one space advance >
  0.25 × mean advance) puts it back.
- **Go Line_Break data**: no dependency exposes UAX #14 classes (`go.mod`: `golang.org/x/text v0.43.0`, no
  `uniseg`). The fork uses the Python `regex` module (`\p{Line_Break=...}`); the vendored parser imports in the lab
  image (probe above), `regex` availability there is checked in U1.
- **Go blast radius** (`codegraph impact LineToTextBox`): `CharsToBoxes` (native char path, no detector),
  `processPageBoxes` (`parser.go:310`), `ocrMergeChars`, `buildTextBoxes`; tests `chars_boxes_test.go`,
  `chars_boxes_superscript_test.go`, `dehyphen_pdf_test.go`, `batch_smoke_test.go`. `TextMerge` callers:
  `buildLayout`, `layout_test.go`, `snapshot_test.go` (`TestSnapshotStageComparison`). `TextBox` is the shared
  `doctype.TextBox` alias (a new field is zero for every other producer).
- **Pre-existing Go hazard (not fixed here, registered):** `cleanIntraWordHyphens` (`dehyphen.go:150`) runs on every
  box and its `lineBreakHyphenRE` `(\p{L})[-‐‑⁃]\s(\p{L})` joins a same-line `pre- and post-` into `preand post-`;
  it already fires on a space inside one box. Restoring gap spaces widens its reach by the gap case only.

## Decision

1. **Converge on invariant 286 in both lab parsers** (the fork's reviewed, pinned, deployed rule). The lab's
   keep-after-Han was incidental. Vendored: the fork's `_UNSPACED_SCRIPT_CHAR` and `_keeps_text_layer_space`
   verbatim. Go: the same predicate over a range table generated from the Python `regex` module (see U1).
2. **An encoded space at a box boundary is carried as an edge flag, not as box text.** Box text keeps its present
   edges (vendored: stripped; Go: as built), so no consumer of box text sees a new leading or trailing space and
   unmerged boxes cannot gain double spaces. The horizontal merge inserts one space where a flag says the PDF encodes
   one and the predicate keeps it. This restores only spaces the PDF itself encodes, so it cannot space a mid-token
   split (the reason the RC-129 character rule was reverted).
3. **A dropped encoded space suppresses the geometric gap for that same gap** (both parsers), so the predicate is
   not undone by the CJK-only geometry guard. Geometric recovery without an encoded space stays as it is (Thai etc.
   gaining geometric spaces there is pre-existing, registered, not changed here).

## Units

### U1 — shared predicate and golden (input: fork `11db0f569`; output: predicate on both sides + golden)
- Vendored `pdf_parser.py`: add `import regex`, `_UNSPACED_SCRIPT_CHAR`, `_keeps_text_layer_space` exactly as the
  fork hunk (staticmethod on `RAGFlowPdfParser`).
- Go `internal/deepdoc/parser/pdf/layout/text_layer_space.go`: `KeepsTextLayerSpace(prev string) bool`, the same
  algorithm (empty or ends in whitespace → drop; look back: skip `M*`/`Cf`; `P*` with East_Asian_Width W/F skipped,
  other `P*` → keep; whitespace → keep; base char → drop iff unspaced). Every class it consults comes from ONE
  generated table, not from Go's `unicode` package or `x/text/width`: Go's tables and Python's `unicodedata` /
  `regex` can be at different Unicode versions, and the lab Python is the reference.
- Table: `layout/text_layer_space_classes.json` (`go:embed`): sorted `[lo, hi]` code point ranges for four classes —
  `skip` (`M*`, `Cf`, and `P*` with EAW W/F), `punct_keep` (other `P*`), `unspaced`
  (`\p{Line_Break=ID}|\p{Line_Break=SA}|\p{Line_Break=CJ}`), `space` (`str.isspace`) — plus the `regex` module
  version and `unicodedata.unidata_version`. Classes are applied in the fork's order (whitespace, skip, punct,
  unspaced), so overlaps resolve exactly as the Python helper.
  Generator `vision_sidecar/gen_unspaced_ranges.py` (lab image, `python3 -B`). The sidecar test
  `test_text_layer_space.py` asserts the committed JSON equals the live `regex` derivation (drift on a `regex`
  upgrade fails there) — the cross-boundary golden.
- Cells golden `layout/testdata/text_layer_space_cells.json`: the fork's 57 cells (`prev_text` → keep/drop), read by
  the Go test and the sidecar test (mounted read-only like the other Go goldens).
- Failure state: `regex` missing in the lab image or a Unicode-version mismatch between the table and the cells →
  stop U1, report; do not hand-edit ranges.

### U2 — vendored parser (input: U1; output: `pdf_parser.py` hunks + pins)
- `_chars_text`: the encoded-space branch keeps the space iff `_keeps_text_layer_space(text)`; when it drops one,
  the next glyph's geometric-gap test is skipped (a `dropped` flag reset at the next glyph).
- Edge flags: a helper returns, for a box's chars in reading order (`_char_lines`), whether the first line starts and
  the last line ends with a whitespace glyph; `__ocr` sets `b["space_before"]` / `b["space_after"]` next to
  `b["text"] = self._chars_text(...)` (also for `extra` leftover boxes).
- `_assign_chars`: a leftover whitespace glyph (centre in no detection) marks the nearest box on its line to its left
  `space_after` (same line: vertical centre within the box's top..bottom; nearest = largest `x1 <= c.x0 + ε`), else
  the nearest box to its right `space_before`; then it is dropped as today. Upright only; a rotated glyph is left as
  today (pin documents it).
- `_text_merge`: at a merge, `sep = " "` iff `(b.space_after or b_.space_before)` and both texts are non-empty, `b`'s
  text does not end and `b_`'s does not start with whitespace, and `_keeps_text_layer_space(b["text"])`; then
  `bxs[i]["text"] += sep + b_["text"]` and `bxs[i]["space_after"] = b_.get("space_after")`.
- Failure state: a pin that needs the full `__images__` fixture path fails for environmental reasons → record, run
  the unit-level cells, do not weaken the cell.

### U3 — Go parser (input: U1; output: Go hunks + pins)
- `LineToTextBox`: an encoded whitespace glyph is appended iff `KeepsTextLayerSpace(text so far)`; a dropped one
  skips the geometric gap test for the next glyph. (Changes `CharsToBoxes` too: one rule for every Go text-layer
  path. Doubles collapse; spaces after Han/kana/SA drop.)
- `doctype.TextBox`: `SpaceBefore, SpaceAfter bool` with `json:"-"`.
- `ocrMergeChars`: after the result is assembled and sorted, `markGapSpaces(result, chars)`: every usable whitespace
  glyph overlapping no result box (`charBoxOverlapRatio < 1e-6` against every result box, detect and uncovered-run
  alike) marks the nearest same-line box to its left `SpaceAfter`, else the nearest to its right `SpaceBefore`.
  Spaces inside a box are already in its text (no flag needed).
- `TextMerge`: the same separator rule as U2 (`strings.HasSuffix/HasPrefix` with `unicode.IsSpace`), merged box takes
  `nxt.SpaceAfter`.
- Failure state: a parity/snapshot golden moves → list each moved case with old/new text in the record; a move that
  is not a restored encoded space or an invariant-286 drop is a defect, stop.

### U4 — record, register, rebase prompt (input: U2/U3 results)
- Register: RC-329 and RC-285 lab lines; new candidates: Go `cleanIntraWordHyphens` same-line `pre- and` join;
  geometric recovery spaces SA scripts (Thai etc.) in both lab parsers (pre-existing); fork applicability of the
  edge-flag fix (prod's `_text_merge` concatenates and its box text is stripped the same way → message prod).
- `go_lab_rebase_prompt.md`: L92 superseded by the new entry (vendored hunks, Go table + golden, invariant).
- Manifest: `vendor_tool.py` lab_change for `pdf_parser.py` (fork base unchanged).

## Pin matrix (one pin per cell; each mutant must fail at least one)

| # | Cell | Py | Go |
|---|------|----|----|
| P1 | fork's 57 predicate cells (golden) | ✓ | ✓ |
| P2 | table equals live `regex` derivation | ✓ | — |
| P3 | in-box encoded space after Ukrainian `ї` kept | ✓ | ✓ |
| P4 | in-box encoded space after Han dropped (`漢 字` → `漢字`) | ✓ | ✓ |
| P5 | Thai encoded space dropped and not re-added by geometry | ✓ | ✓ |
| P6 | Han + space + Latin: dropped per 286 (`漢 Tokyo` → `漢Tokyo`), geometry suppressed | ✓ | ✓ |
| P7 | gap space between two detections → merge `рукописної па` | ✓ | ✓ |
| P8 | space inside left box at its edge → merge keeps it | ✓ | (in text) |
| P9 | space inside right box at its leading edge → merge keeps it | ✓ | (in text) |
| P10 | gap space between a detection and an uncovered run | ✓ | ✓ |
| P11 | gap space between two uncovered runs | ✓ | ✓ |
| P12 | gap space after Han between two detections → no space | ✓ | ✓ |
| P13 | no encoded space at a split (`(1+` | `2)`) → no space (RC-129 control) | ✓ | ✓ |
| P14 | box already ends with space + flag → one space | — | ✓ |
| P15 | flagged boxes that do not merge (other layoutno / column) → texts unchanged, no space leaks | ✓ | ✓ |
| P16 | three-box chain: flags propagate (`a` `b` `c` with two gap spaces) | ✓ | ✓ |
| P17 | OCR-filled neighbour keeps the flag's space | — | ✓ |
| P18 | doubles collapse in-box (`a  b` → `a b`) | ✓ | ✓ |
| P19 | rotated leftover space glyph: no flag (documented) | ✓ | ✓ |
| P20 | wiring: `__ocr`/`ocrMergeChars` set flags, `_text_merge`/`TextMerge` read them (end-to-end through the real entry on a reportlab PDF for Py; replay/fixture for Go) | ✓ | ✓ |

Mutants (each run, each must be killed): M1 predicate → keep-all; M2 SA removed from the table; M3 flag not
propagated on merge; M4 gap glyph never flagged; M5 geometry not suppressed after a drop; M6 separator inserted
without a flag; M7 separator ignores the predicate; M8 edge helper ignores `space_before`.

## Verification

- Go: `bash build.sh --test ./internal/deepdoc/parser/pdf/...`, then `bash build.sh --go`, binary help per mode,
  `ld.lld` version.
- Sidecar: `test_text_layer_space` + `test_pdf_text_layer` + `test_vendor` in the lab runtime (README loop, one
  module per process), host `pyright --project vision_sidecar/pyrightconfig.lab.json`, `python3 -B
  vision_sidecar/vendor_tool.py verify`.
- Deploy (lab): preflight (no RUNNING task), Go binary to the three app services, recreate api/ingestor/admin for
  the manifest, reparse the 7 music DeepDOC PDFs (record chunk text diffs: restored spaces only), smoke retrieval
  3/3, log scan `byte drift|traceback|panic`.

## Residual risk

- Not measured on real documents beyond the music set; the probes above are the evidence for the defect.
- Prod/lab difference after this: the lab restores boundary spaces the fork still loses until prod ports the edge
  flags (sent as a candidate).
