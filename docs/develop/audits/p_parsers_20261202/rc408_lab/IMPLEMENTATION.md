# RC-408 lab port: implementation record (2026-12-04)

Design: `DESIGN.md` (D1-D6, sol r1 F1-F6 applied). Worktree `/home/jo/rf/ragflow_go-p-parsers`, branch
`p-parsers/rc408` from `fe590f30e`. Not merged, not deployed, no container or lab data touched (throwaway
`docker run --rm --network none` test containers only).

## Impact checked
- Tools: `codegraph callers` and `codegraph impact` for all six symbols. Serena `find_referencing_symbols` was not
  invoked. The literal sweeps stand in completely here: a Go function value must name the identifier
  (`grep mergeTwoBoxes|wrapSeparator` over `internal/` finds only the definition and the `mergeColumnBoxes` call), and
  `grep _chars_text|_naive_vertical_merge|_wrap_separator` over `vision_sidecar/**/*.py` finds only the codegraph
  callers, the lab tests and a comment (`qa.py:93`).
- Upward from `NaiveVerticalMerge`: `buildLayout` ← `assembleDocument` ← `processPages` (parser.go:88). Unit-tier
  tests outside the two packages that import the pdf parser (`internal/ingestion/component/...`,
  `internal/parser/parser`, `internal/ingestion/task`, `internal/ingestion/pipeline`, `internal/agent/component/io`)
  were run once with this change: all `ok` (below). No break.
- `mergeTwoBoxes` (layout.go:697): callers `mergeColumnBoxes:800` ← `processPageBoxes` ← `NaiveVerticalMerge`; tests
  `TestMergeTwoBoxes`, `TestMergeTwoBoxes_TrimWhitespace`.
- `NaiveVerticalMerge` (layout.go:553): production caller `buildLayout` (parser.go:617, ← `assembleDocument`); tests
  in layout_test.go (14 sites), vmerge_test.go (3), vm_whitespace_bridge_test.go, snapshot_test.go (manual).
- `KeepsTextLayerSpace` (text_layer_space.go:86): unchanged; callers `LineToTextBox` (chars_boxes.go:316),
  `restoresTextLayerSpace` (layout.go:495, ← `TextMerge`), now also `wrapSeparator`.
- `_chars_text` (pdf_parser.py): callers `__ocr` (← `__img_ocr`) and the vendored test's `_spaced`
  (test_pdf_garbled_detection.py:518, single-line cells only).
- `_naive_vertical_merge`: callers naive.py:1019 (canonical path, DESIGN writer 3), laws.py:140, book.py:56,
  `_parse_loaded_window_into_bboxes` (pdf_parser.py, ← `parse_into_bboxes`). All reach the one join.
- `_keeps_text_layer_space`: unchanged; callers `_boundary_space` (← `_text_merge`), `_chars_text`, now also
  `_wrap_separator`.

## Files changed
- `internal/deepdoc/parser/pdf/layout/text_layer_space.go`: `wrapSeparator(left, right)` (D4).
- `internal/deepdoc/parser/pdf/layout/layout.go`: `mergeTwoBoxes` writes
  `strings.TrimSpace(prevText + wrapSeparator(prevText, currText) + currText)` (D4).
- `internal/deepdoc/parser/pdf/layout/testdata/rc408_wrap_cells.json` (new, shared): the fork pin's 40 `CELLS` plus
  row 11, generated mechanically from `git show e167b23bc:test/unit_test/deepdoc/parser/test_rc408_wrap_separator.py`
  (`sep` = `want` minus `left` and `right`, asserted to be `""` or `" "`); every non-ASCII code point `\uXXXX`.
  41 cells, 16 spaced.
- `internal/deepdoc/parser/pdf/layout/text_layer_space_test.go`: `TestWrapSeparatorCells` (shared cells, count pinned).
- `internal/deepdoc/parser/pdf/layout/layout_test.go`: `TestMergeTwoBoxes` expects `第一行第二行` (D5, comment names
  RC-408); `TestMergeTwoBoxesWrapSeparator` (G-1..G-6, G-8, fork cell 20); `TestNaiveVerticalMergeWrapSeparator`
  (G-2b with `Dehyphenate` first, G-7 table boxes).
- `vision_sidecar/vendor/deepdoc/parser/pdf_parser.py`: both `e167b23bc` hunks byte-for-byte (D2; the `+`/`-` lines of
  `git diff` equal the fork's, checked with `diff`); `_chars_text` joins lines with
  `joined = joined + cls._wrap_separator(joined, text) + text` (D3, no `_CJK_PATTERN` left there) and its docstring
  states the line-join rule.
- `vision_sidecar/manifest.json`: pdf_parser.py `sha256` febecac4…, `bytes` 104312, `lab_change.reason` rewritten
  (RC-408 clause replaces "the CJK-only line join stays"), `RC-408` added to `register`. `fork_sha256` unchanged.
- `vision_sidecar/test_vendor.py`: `RC-408` added to pdf_parser.py's register list.
- `vision_sidecar/test_rc408_wrap_separator.py` (new): shared cells through `_wrap_separator`; S-1..S-8, S-acc
  through `_chars_text`; S-9 (fork merge cells 1, 3, 6, 7, 9, 11, 20, 26 and row 12 table/figure) through
  `_naive_vertical_merge`; AST pins on both joins.
- `vision_sidecar/README.md`: module list and count 46 → 47; the layout-mount note names the new module.
- `docs/develop/go_lab_rebase_prompt.md`: L96 sentence on the line join rewritten in place (three writers, Go twin,
  byte-for-byte hunks, Hangul until RC-351, RC-411 not covered, pins).

## Shape table (input shape × writer path; one pin per cell)
| Shape | Go `wrapSeparator` (shared cells) | Go `mergeTwoBoxes` | Go `NaiveVerticalMerge` | sidecar `_wrap_separator` (shared cells) | `_chars_text` line join | `_naive_vertical_merge` |
|---|---|---|---|---|---|---|
| Latin / Latin | 1, 2, 9c, 14 | G-2, G-6 latin | (vmerge_test existing) | same file | S-7 | 1, 26 latin, 12 latin |
| Han / Han, kana, SA | 3, 4, 5 x4 | G-1, G-4 thai | G-7 (table) | same file | S-1, S-2 | 3, 12 han |
| Hangul (kept space) | 6, 14 | G-3 | | same file | S-3 | 6 |
| Hangul / Han mixed | 13 x2 | | | same file | S-6 x2 | |
| Unspaced / Latin, Latin / unspaced | 7, 8, 15, 16, 17, 21 x3, astral x2 | G-4 x2 | | same file | S-4 x2 | 7 |
| Wide punct on the left (286 skip) | 9, 9b, 9d, 22 x2, 24 | G-5 left | | same file | S-5, S-acc | 9 |
| Wide punct / Cf on the right (no skip) | 10, 10b, 10c, 10d, 23, 25 | G-5 right | | same file | S-8 | |
| Marks (286 skip) and known class gap | 18 x3, 19 | | | same file | | |
| Boundary rune only / argument order | 20 | fork cell 20 | | same file | | 20 |
| Untrimmed operands | | G-6 x2 | | | (lines are stripped before the join) | 26 x2 |
| Empty lower text | 11 | G-8 | | same file | (empty lines skipped) | 11 |
| Hyphen with Dehyphenate before | 2 | | G-2b | same file | | |
| Accumulated left (D3) | | | | | S-acc | |
| Helper is the join's separator operand | | | | | AST pin | AST pin |

Blank cells are by construction, not gaps: each writer passes its operands straight to the helper, so the helper
cells cover the rule and the writer needs only the pass-through pins. Those are the argument-order cell (20 / fork
cell 20), the stripped-operand cells (G-6, 26) and, for the two sidecar joins, the AST pins; the line join's operands
are already stripped lines and its first line meets an empty left (mutant S6 shows that path is pinned).

## Commands and results (final pin set)
- Go unit, both packages: `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision flock /home/jo/rf/ragflow-go-lab/build-u2adm/.unit.lock bash docker/go-lab-test.sh -v ./internal/deepdoc/parser/pdf/layout/ ./internal/deepdoc/parser/pdf/`
  → rc=0, `ok layout`, `ok pdf`; 710 `--- PASS` lines, 0 FAIL, 1 SKIP (`TestAssignColumnCombined_Labeled`, pre-existing;
  counts by `rtk proxy grep -cE '^\s*--- PASS'` etc. on the `-v` log).
  `TestWrapSeparatorCells` 41 subtests pass; `TestMergeTwoBoxes`, `TestMergeTwoBoxes_TrimWhitespace`,
  `TestMergeTwoBoxesWrapSeparator`, `TestNaiveVerticalMergeWrapSeparator`, `TestProcessPageBoxes*`,
  `TestVerticalMergeNonEnglishKeepsMerge`, `TestVMWhitespaceGapBridge`, `TestSameLineSpacesMultiLineDetectBox` pass.
- Go unit, the importers of the pdf parser: same wrapper, `./internal/ingestion/component/... ./internal/parser/parser/
  ./internal/ingestion/task/ ./internal/ingestion/pipeline/ ./internal/agent/component/io/` → rc=0, 16 packages `ok`.
- Go compile, all tags: same wrapper, `-tags cgo,static,integration,manual,e2e,linux -run XXX_none` → rc=0, both ok.
- `TestSnapshotStageComparison` (`//go:build manual`): same wrapper, `-tags manual -v -run 'TestSnapshotStageComparison$'
  ./internal/deepdoc/parser/pdf/` → FAIL in all three subtests at `snapshot_test.go:27`: `open
  testdata/snapshots/01_english_simple.json: no such file or directory` (also `02_chinese_simple`, `04_multicolumn`).
  `internal/deepdoc/parser/pdf/testdata/` does not exist in the worktree or the main checkout: the fixtures are not in
  the repository, pre-existing, independent of this change. The `cgo && manual` parity tests were compiled, not run
  (sol F6: their `CharSimilarity` against upstream-Python goldens moves at CJK wraps, a recorded divergence).
- `gofmt -l internal/deepdoc/parser/pdf/layout/` → empty.
- `python3 -B vision_sidecar/vendor_tool.py verify` → `"files": 1386, "verified": true` (rc=0;
  `static_dependency_complete: false` with the two pre-existing missing imports).
- Sidecar modules in the lab image, README module loop with the worktree as `$PWD` plus
  `-v "$PWD/vision_sidecar:/sidecar:ro"` (the loop's `--volumes-from` alone gives the main checkout's `/sidecar`;
  in-container `sha256sum /sidecar/vendor/deepdoc/parser/pdf_parser.py` = febecac4…, the worktree's):
  - `test_rc408_wrap_separator`: Ran 6, OK
  - `test_rc329_boundary_space`: Ran 25, OK
  - `test_pdf_text_layer`: Ran 31, OK
  - `test_rc344_gap_guard`: Ran 7, OK
  - `test_text_layer_space`: Ran 3, OK
  - `test_vendor`: Ran 58, OK (skipped=4)
  - `test_canonical`: Ran 80, OK (skipped=1)
- Host offline: `/home/jo/.venv/bin/python -B -m pytest -q -p no:cacheprovider vision_sidecar/test_canonical.py vision_sidecar/test_vendor.py`
  → 130 passed, 8 skipped.
- `pyright vision_sidecar/test_rc408_wrap_separator.py` → 0 errors. `pyright --project vision_sidecar/pyrightconfig.lab.json`
  in the worktree → 6 errors, all unresolved third-party imports (`minio`, `docling`, `pypdf`) plus one
  `probe.py` attribute, because `../.runtime/vision/site-packages` does not exist in a worktree; none in a changed
  file. The main checkout (same files except this diff) gives 0.
- Vendored `test_pdf_garbled_detection.py` (`_spaced`): `forktest.sh vision_sidecar test/unit_test/deepdoc/parser/test_pdf_garbled_detection.py`
  fails collection with `ModuleNotFoundError: No module named 'common.constants'; 'common' is not a package` both in
  the worktree and at HEAD (main checkout): pre-existing, not caused by this unit. Substitute: its `_line`/`_spaced`
  helpers and all 7 `_chars_text` asserts copied verbatim into a one-off script run in the lab image against the
  worktree vendor tree → `SPACED 7 of 7`, rc=0 (all single-line cells, outside the line join).

## Mutants (final pin set; Go via read-only `BUILDER_EXTRA` overlay, sidecar via read-only overlays of
`pdf_parser.py` plus a manifest carrying the mutant's digest, so `activate()` verifies and the tests run)
| Mutant | Result | Killing pins (failing cells) |
|---|---|---|
| G1 `" "` always (HEAD `layout.go`) | killed | `TestMergeTwoBoxes`; merge G-1, G-4 x3, G-5 left, G-6 han; `TestNaiveVerticalMergeWrapSeparator` G-2b, G-7 |
| G2 left side only | killed | cells 8, 9, 10d, 13 hangul\|han, 21 x3, 22 han, latin\|astral; merge G-4 latin\|han, G-6 han; G-2b |
| G3 right side only | killed | cells 7, 9b, 10, 13 han\|hangul, 15, 16, 17, 19, astral\|latin; merge G-4 han\|latin, G-5 left |
| G4 right side via `hasUnspacedScript` | killed | cells 6, 18 `々`; merge G-3 |
| G5 left = last rune, no 286 skip | killed | cells 9b, 19; merge G-5 left |
| G6 right side skips wide punctuation (and Cf) | killed | cells 10b, 24, 25; merge G-5 right |
| G7 untrimmed operands | killed | `TestMergeTwoBoxes_TrimWhitespace`; merge G-2, G-6 x2 |
| G8 swapped arguments at the call site | killed | merge G-5 right, fork cell 20 |
| Sidecar HEAD (control) | fails | `setUpClass`: `AttributeError: ... no attribute '_wrap_separator'` (the helper does not exist at HEAD) |
| S1 HEAD `_CJK_PATTERN` line join | killed | lines S-2, S-3, S-4 x2, S-5, S-acc; AST `_chars_text` |
| S2 `out[-1]` (previous line) as left | killed | line S-acc; AST `_chars_text` |
| S3 `_has_unspaced_script` on the boundary runes | killed | lines S-3, S-acc; AST `_chars_text` |
| S4 inline equivalent rule beside `_wrap_separator(...)[:0]` | killed | AST `_chars_text` only (values equal by construction) |
| S5 vendored merge join back to `" "` | killed | merge 3, 7, 9, 26 han, 12 table han, 12 figure han; AST `_naive_vertical_merge` |
| S6 `_wrap_separator` returns `" "` | killed | the 25 unspaced shared cells; all 11 line cells (S-7/S-8 by a leading space: the first line's join has an empty left); merge 3, 7, 9, 26 han, 12 x2 han |

## Deviations from DESIGN
- G-2b and G-7 are in `TestNaiveVerticalMergeWrapSeparator`, the other G cells in `TestMergeTwoBoxesWrapSeparator`
  (both in layout_test.go as DESIGN says); fork cell 20 is added at merge level so G8 has a second killer.
- The rebase prompt: the L96 sentence is rewritten in place (no new L entry), as DESIGN prescribes.
- The vendored `test_pdf_garbled_detection` re-run used the verbatim-assert substitute above, because the vendored
  file does not collect at HEAD either.

## Open
- Not run: the `cgo && manual` parity tests (F6, known divergence), `TestSnapshotStageComparison` (fixtures absent,
  above), and the full 47-module sidecar loop (only the new module and the six DESIGN lists).
- The README loop's `--volumes-from ragflow-go-app-ingestor-1` mounts the main checkout's `vision_sidecar` at
  `/sidecar`; a worktree run needs the extra `-v "$PWD/vision_sidecar:/sidecar:ro"`, or it tests the main tree.
- The PostToolUse watermark hook flags U+3000 and U+F070/U+F076 in the vendored `pdf_parser.py`; they are the fork's
  own bytes (same counts at HEAD: 8, 2, 1) and were left as they are.

## Fix round 1 (diff review sol r1, `review_diff_sol_r1.md`: APPROVE WITH CHANGES; commit a79d0fc1e)
- F1: `mergeTwoBoxes` trims both texts and the result with `strings.TrimFunc(s, IsTextLayerSpace)` (the
  `str.isspace` set, as the fork's `str.strip`) instead of `strings.TrimSpace`, which left U+001C..U+001F to decide
  the separator. Before the change, `codegraph callers mergeTwoBoxes` returned `mergeColumnBoxes` (layout.go:802) and
  tests only. Correction (sol r2, R2-3): `mergeColumnBoxes` feeds the merged text back into `shouldMergeBoxes`
  (layout.go:804), so a dropped trailing U+001C..1F also changes the next merge decision (`A`, `B。\x1f`, `C`: one
  box before, `A B。` and `C` after). That matches the fork (`.strip()[-1]`, `pdf_parser.py:1262`); the remaining
  `TrimSpace` calls in `shouldMergeBoxes` and `mergeColumnBoxes` (R2-4, R2-1) are pre-existing and registered
  apart. New cells in `TestMergeTwoBoxesWrapSeparator`:
  `lazy\x1f`+`dog` → `lazy dog`, `A`+`\x1c中` → `A中`. DESIGN.md hard fact (:40), D4 and "Not folded in" corrected.
- F2: vision_sidecar/README.md states that `/sidecar` comes from the ingestor's `--volumes-from` (the main checkout)
  and a worktree run adds `-v "$PWD/vision_sidecar:/sidecar:ro"`.
- F4: "Hangul syllables and conjoining jamo keep the space; compatibility jamo do not" in go_lab_rebase_prompt.md
  L96, text_layer_space.go (`wrapSeparator` doc), the test_rc408_wrap_separator.py docstring and DESIGN.md D1/D4.
  The vendored docstring (fork bytes) is unchanged.
- F3 (O(n²) line join): accepted, no change.
- Runs: Go `-v` layout and pdf packages → rc=0, both `ok`, 712 `--- PASS`, 0 FAIL, 1 SKIP (pre-existing); both new
  cells pass. `gofmt -l` → empty. Sidecar module: docstring-only edit, `ast.parse` ok (not re-run).
- Mutant G9 "TrimSpace back" (all three `TrimFunc(..., IsTextLayerSpace)` → `TrimSpace`, read-only overlay): killed
  by `TestMergeTwoBoxesWrapSeparator/isspace_trim,_U+001F_after_latin` and `/isspace_trim,_U+001C_before_han`.
  G1-G8 were not re-run: this round only adds pins and changes the trim function, which none of them touch.
