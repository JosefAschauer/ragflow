# RC-408 lab port: wrapped-line separator follows the script (design, 2026-12-04)

Unit: port fork `e167b23bc` (invariant 297, ragflow_p1 record
`docs/develop/audits/prodbug_round4_20261025/rc408_design_plan_20261204.md`, "the fork record" below) to every lab
writer of a wrapped-line separator. Register RC-408 (class B, P-PARSERS). Main tree `bdbecdb01`.

## Hard facts (verified this session)
- **Fork rule** (`e167b23bc`, `RAGFlowPdfParser._wrap_separator(left, right)`): `""` when
  `_keeps_text_layer_space(left)` is False, or when `right` is non-empty and `_UNSPACED_SCRIPT_CHAR.match(right[0])`;
  otherwise `" "`. `left` = upper text after `rstrip`, `right` = lower text after `lstrip`. Hangul syllables and
  conjoining jamo keep the space (RC-351). The fork's join becomes
  `left, right = b["text"].rstrip(), b_["text"].lstrip()` / `b["text"] = (left + self._wrap_separator(left, right) + right).strip()`.
- **Lab writers (three, not the two the register entry names):**
  1. Go `mergeTwoBoxes` (`internal/deepdoc/parser/pdf/layout/layout.go:697-703`) writes `" "` always. Callers
     (`codegraph callers`): `mergeColumnBoxes:800` ← `processPageBoxes:743` ← `NaiveVerticalMerge:553`
     (`parser.go:617`, Go-native DeepDOC path); tests `TestMergeTwoBoxes` (`layout_test.go:825`, asserts
     `第一行 第二行`) and `TestMergeTwoBoxes_TrimWhitespace` (`:849`).
  2. Vendored `_chars_text` line join (`vision_sidecar/vendor/deepdoc/parser/pdf_parser.py:888`): space unless both
     `out[-1][-1]` and `text[0]` match `_CJK_PATTERN`. Reached: `__ocr:974` → `_chars_text` (canonical mode, as
     RC-344).
  3. **Vendored `_naive_vertical_merge` join (`pdf_parser.py:1263`)**, the fork's own writer, `" "` always. Reached in
     canonical mode: `canonical.py:182-183` admits naive/general PDFs with a local layout parser →
     `canonical_bootstrap.py:687` `ChunkService.build_chunks` → `chunk_builder.py:53-54` (`naive`/`general` →
     `rag.app.naive`) → `naive.chunk` → `_dispatch_pdf_parser` (`naive.py:1372`, DeepDOC → `by_deepdoc`, `:703`) →
     `by_deepdoc` (`:270-271`, `Pdf()`; no caller in `naive.py` or `vision_sidecar/*.py` passes `pdf_cls`) →
     `Pdf.__call__` (`:992`, `separate_tables_figures=False` default, not passed) → else branch `:1019`
     `self._naive_vertical_merge()`. The register's lab entry omits this writer; it is corrected with this unit and
     the prod session is told.
- **Go sweep of the `layout` package for `" "` writes** (`grep '" "' internal/deepdoc/parser/pdf/layout/*.go`):
  `chars_boxes.go:307/316` (RC-344 gap / RC-285 encoded space, own rules, out), `layout.go:453` (`TextMerge`
  same-line join, RC-129, out; the fork's `_text_merge` is also out), `layout.go:701` (this unit),
  `toc_header_footer.go:673/1266/1274` (whitespace normalisation for TOC/header matching, not a text write, out).
- **Go helpers exist:** `KeepsTextLayerSpace(prev)` (`text_layer_space.go:86`, invariant 286, generated class table
  from the sidecar's derivation, test `test_text_layer_space` fails on drift) and `textLayerSpace.Classes.Unspaced`
  (= `_UNSPACED_SCRIPT_CHAR`). `hasUnspacedScript` (`chars_boxes.go:19`) is NOT the right-side test: its
  `pdf.IsCJK` half includes Hangul.
- **Go `Dehyphenate`** (`parser.go:615`) runs on unmerged boxes before `NaiveVerticalMerge` and needs a lowercase
  continuation (`startsWithWordContinuation`); the separator change does not reach it. `exam-|中` is not dehyphenated
  and becomes `exam-中` (was `exam- 中`), the fork's result too (cell G-2b).
- Go trims with `strings.TrimSpace` (Unicode White_Space), the fork with `str.strip` (`isspace`, which adds U+001C-1F).
  In `mergeTwoBoxes` this is folded in (diff review sol r1 F1): a leftover U+001C-1F would decide the separator, so
  both texts and the result are trimmed with `IsTextLayerSpace` (the `str.isspace` set). Elsewhere unchanged.
- The worktree `/home/jo/rf/ragflow_go-p-parsers` is on branch `p-parsers/rc408` (from main), indexed with
  `codegraph init`.
- Until prod restarts its executor, fork-vs-lab oracle runs differ on CJK/SA wraps (expected, not a defect).

## Decisions
- **D1 rule:** the fork rule exactly, on all three writers; Hangul syllables and conjoining jamo keep the space,
  compatibility jamo (Line_Break ID) do not (shared cell 15). For the sidecar line join this
  **changes** Hangul: lines `에`/`산` in one detection box go from `에산` to `에 산` (decided in the register's lab
  entry, "The Hangul wrap space follows the fork's rule (kept)").
- **D2 sidecar: one helper, ported verbatim.** Both hunks of `e167b23bc`'s `pdf_parser.py` diff go into the vendored
  file byte-for-byte (`_wrap_separator` after `_keeps_text_layer_space`; the `:1263` join). The `:888` line join calls
  `cls._wrap_separator(...)`; no second inline rule. The later RC-389 re-vendor then meets identical hunks.
- **D3 `_chars_text` left operand = the accumulated text** (`"".join(out)`, or a running string), not `out[-1]`
  (previous line only): parity with the box merge, whose `b["text"]` is accumulated. It differs only when the previous
  line is all skip characters: lines `区` / `，` / `English` give `区，English` (accumulated) vs `区， English`
  (previous line). Pinned (cell S-acc). `right` = the current line's `text` (already stripped).
- **D4 Go:** `wrapSeparator(left, right string) string` in `text_layer_space.go` next to `KeepsTextLayerSpace`:
  `""` if `!KeepsTextLayerSpace(left)`; `""` if `right != ""` and `Unspaced.has(first rune of right)`; else `" "`.
  `mergeTwoBoxes` trims both texts with `strings.TrimFunc(s, IsTextLayerSpace)` (the `str.isspace` set, as the
  fork's `str.strip`; diff review sol r1 F1) and writes
  `prev.Text = strings.TrimFunc(prevText+wrapSeparator(prevText, currText)+currText, IsTextLayerSpace)`. Doc comment
  names fork invariant 297, the 286 left side, Hangul syllables and conjoining jamo until RC-351 (compatibility jamo
  get no space), and the upstream `" "` it departs from.
  `Dehyphenate`, the figure-pair rejection and the column grouping are unchanged.
- **D5 upstream test change:** `TestMergeTwoBoxes` expects `第一行第二行` (fork divergence, comment names RC-408).

## Cells
Every row of the fork record's table (1-26 with 9b-9d, 10b-10d, 13, 18-26) is a pin on both sides through the helper.
The rows live in ONE shared file, `internal/deepdoc/parser/pdf/layout/testdata/rc408_wrap_cells.json` (`id`, `left`,
`right`, `sep`; code points that editors normalise written as `\uXXXX`), read by the Go table test and by the sidecar
module (the README loop already mounts that directory read-only at `/internal/deepdoc/parser/pdf/layout`), so the two
tables cannot drift. Merge-level and line-join cells:

| Id | Writer | Input | Today | After |
|---|---|---|---|---|
| G-1 | `mergeTwoBoxes` | `第一行` / `第二行` | `第一行 第二行` | `第一行第二行` |
| G-2 | `mergeTwoBoxes` | `  first line  ` / `  second line  ` | `first line second line` | unchanged |
| G-2b | `NaiveVerticalMerge` (with `Dehyphenate` before it, as `parser.go`) | `exam-` / `中` | `exam- 中` | `exam-中` |
| G-3 | `mergeTwoBoxes` | `에` / `산` | `에 산` | `에 산` |
| G-4 | `mergeTwoBoxes` | `ธ` / `น`, `区` / `English`, `text` / `然后` | space | none |
| G-5 | `mergeTwoBoxes` | `区，` / `English`; `text` / `（中` | space | `区，English`; `text （中` |
| G-6 | `mergeTwoBoxes` | `lazy ` / `  dog`; `text` / ` 然后` | | `lazy dog`; `text然后` (stripped operands) |
| G-7 | `NaiveVerticalMerge` | two boxes `区` / `第`, same `LayoutNo`, `LayoutType` table | `区 第` | `区第` (no layout-type branch) |
| G-8 | `mergeTwoBoxes` | `x` / `` | `x` | `x` |
| S-1 | `_chars_text` | lines `区` / `第` | `区第` | `区第` |
| S-2 | `_chars_text` | lines `ธ` / `น` | `ธ น` | `ธน` |
| S-3 | `_chars_text` | lines `에` / `산` | `에산` | `에 산` (Hangul change, D1) |
| S-4 | `_chars_text` | lines `区` / `English`; `text` / `然后` | space | none |
| S-5 | `_chars_text` | lines `，` / `第` | `， 第` | `，第` |
| S-6 | `_chars_text` | lines `가` / `中`; `中` / `가` | none | none (unchanged) |
| S-7 | `_chars_text` | lines `lazy` / `dog` | `lazy dog` | `lazy dog` |
| S-acc | `_chars_text` | lines `区` / `，` / `English` | `区 ， English` | `区，English` (D3) |
| S-8 | `_chars_text` | lines `text` / `（中` | space | `text （中` |
| S-9 | `_naive_vertical_merge` | the fork record's merge-level cells (1, 3, 6, 7, 9, 11, 12, 20, 26), synthetic boxes as the fork test builds them (`__new__` parser, `mean_height`, `is_english`, `layout_type` incl. table/figure) | | as the fork |

Line cells need lines on separate bands: `line(glyphs, gap)` of `test_rc344_gap_guard.py:114-123` hard-codes `TOP`,
so use `line(s, x, top)` / `ch(..., top=)` of `test_rc329_boundary_space.py:41-46`, or add a `top` parameter (sol F4).

## Pins and files
- Go: `layout/text_layer_space_test.go` (or the existing test file next to it): table test of every fork cell through
  `wrapSeparator`; merge cells G-1..G-8 in `layout_test.go`; `TestMergeTwoBoxes` updated (D5).
- Sidecar:
  - D6: the fork's pytest file is NOT vendored here: the README loop runs only top-level `vision_sidecar/test_*.py`
    under unittest, so mutants killed only there would die outside the recorded suite. It arrives with RC-389's
    re-vendor. Everything is pinned in one new lab module `vision_sidecar/test_rc408_wrap_separator.py` (unittest,
    like `test_rc344_gap_guard.py`):
    - the shared cells file through `_wrap_separator`;
    - S-1..S-8 and S-acc through `_chars_text`; S-9 through `_naive_vertical_merge`;
    - AST pins in the fork's `test_the_join_calls_the_separator` shape (sol F3): in `_naive_vertical_merge` the
      `b["text"]` assignment's join has the `_wrap_separator(left, right)` call as its separator operand; in
      `_chars_text` the call's return value is the separator written between the lines (no `[:0]`-style discard, no
      inline rule beside it), and no `_CJK_PATTERN` reference remains in `_chars_text`.
    Add the module to the README's module list and count (46 → 47).
  - Vendor pins (sol F5): `manifest.json` `deepdoc/parser/pdf_parser.py` `sha256` and `bytes`, its `lab_change.reason`
    rewritten (today "the CJK-only line join stays, RC-408") and `RC-408` added to its register list;
    `test_vendor.py:165-166` keeps the fork blob's `fork_sha256` and gains `RC-408` in its register list, as RC-344 did
    (`git diff dc630a3e3^1 dc630a3e3 -- vision_sidecar/test_vendor.py vision_sidecar/manifest.json`);
    `vendor_tool.py verify` true.
  - Text: `_chars_text` docstring (line join rule, D3); `go_lab_rebase_prompt.md` entry near L4318-4323 (says the
    line join is still CJK-only; becomes: the three writers apply fork invariant 297, Go twin `wrapSeparator`, the
    vendored hunks equal `e167b23bc`, Hangul until RC-351; and it states that line breaks inside one Go detect box
    (`LineToTextBox`, RC-411) are NOT covered); `vision_sidecar/README.md` if it lists the line join.
- Existing pins to re-run and, where they encode the old join, update with a named reason: Go `TestMergeTwoBoxes*`,
  `TestVerticalMergeNonEnglishKeepsMerge`, `TestVMWhitespaceGapBridge`, `TestSnapshotStageComparison` (logs and
  asserts no separator bytes, `snapshot_test.go:62`), `TestSameLineSpacesMultiLineDetectBox` (sol F1, must stay green);
  the `cgo && manual` parity tests (`pipeline_parity_test.go:190`) score Go text against upstream-Python goldens that
  have `" "` at CJK wraps, so their `CharSimilarity` moves: a known divergence to record, not a gate (sol F6); sidecar
  `test_rc329_boundary_space`, `test_pdf_text_layer`, `test_rc344_gap_guard`, `test_text_layer_space`,
  `test_pdf_garbled_detection` (`_spaced`), `test_vendor`, `test_canonical`.

## Mutants (each must fail at least one pin; HEAD is the control)
- Go: G1 `" "` always (HEAD); G2 left side only; G3 right side only; G4 right side via `hasUnspacedScript` /
  `pdf.IsCJK` (kills on G-3 / cell 6); G5 left = last rune, no 286 skip (cell 9b); G6 right skips wide punctuation
  (10b / G-5); G7 untrimmed operands (G-6); G8 swapped arguments (cell 20).
- Sidecar: S1 old `_CJK_PATTERN` line join (HEAD); S2 `out[-1]` as left (S-acc); S3 `_has_unspaced_script` on the
  boundary runes (S-3); S4 inline rule at the line join beside a discarded helper call, e.g. `_wrap_separator(l, r)[:0]`
  (AST pin, sol F3); S5 vendored `:1263` back to `" "` (S-9 and its AST pin); S6 `_wrap_separator` body = HEAD `" "`
  (shared cells and S-2).

## Not folded in
- **RC-411 (sol F1):** on the Go-native path a multi-line detect box is one Y-first glyph run through `LineToTextBox`
  (`processPageBoxes` `parser.go:310` → `ocrMergeChars` `:319`/`:338` → `buildTextBoxes` `parser_ocr.go:342`,
  `:676-678`), so its line breaks follow the geometric gap rule (`chars_boxes.go:300-305`), not a wrap separator. That
  is missing line segmentation, not a separator write; a fix touches RC-343's `SameLineSpaces` and the `re- covery` →
  `Dehyphenate` pin. Registered apart, own enumeration.
- Go table-cell joins with `" "` (sol F2): `table/group_boxes.go:272`, `:360`; `table_cells.go:343`;
  `table_construct.go:454`, `:515-517`; `table_spans.go:177` (twins of the sidecar `table_structure_recognizer` joins).
  Figure joins use `"\n"`, the fork's structural separator.
- RC-409 (table/figure boxes in the merge), cell 18's class gap, `TextMerge`/`_text_merge` same-line joins (RC-129),
  `table_structure_recognizer` joins, the TrimSpace/strip whitespace difference outside `mergeTwoBoxes` (folded in there, sol r1 F1), RC-389's re-vendor (it brings the
  fork's pytest file).

## Deploy (differs from RC-344: the Go binary changes)
Lab-only, advisor-sequenced (no operator OK needed). Preflight: no RUNNING ingestion task, count open
`artifact_enrichment` `task` rows. Offline build into `build-u2adm/bin-p-parsers-rc408`, `--help` per mode (api,
ingestor, admin), selected `ld.lld` is LLD 20. Stop api/ingestor/admin → `git merge --no-ff p-parsers/rc408` →
`vendor_tool.py verify` → binary swap (`.new` + rename) → `up -d --no-deps --pull never --force-recreate api ingestor
admin`. After: md5 of `/sidecar` manifest and `pdf_parser.py` equal the repo in all three, binary sha, retrieval smoke
(Psychology, music, TCM), log scan for `byte drift|traceback|panic`, post-merge module table. Record in
`rc408_lab/README.md`.

## Review
Design sol r1 (`review_design_sol_r1.md`): APPROVE WITH CHANGES; F1 decided (advisor): registered as RC-411, not folded
in; F2-F5 applied above as plan edits; F6 recorded as a known divergence. No design round 2 (plan edits only).
Design: sol (`codex-code-reviewer`, TIER regular). Diff: sol; the Go helper and both sidecar joins are one
cross-boundary rule, so if sol leaves a doubt on Go/Python equivalence, one narrow astra pass on that question only.
