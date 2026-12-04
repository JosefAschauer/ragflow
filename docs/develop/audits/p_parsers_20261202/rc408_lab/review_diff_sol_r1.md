# RC-408 lab diff review, sol r1 (`git diff fe590f30e..2dc424fc8`, worktree /home/jo/rf/ragflow_go-p-parsers)

Reviewer: codex gpt-6.2-sol (profile: default; Codex 0.174.0, read-only sandbox, tree left unchanged), every finding re-verified in-model against the code.

## Findings
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low | internal/deepdoc/parser/pdf/layout/layout.go:700-702 | `strings.TrimSpace` (unicode.IsSpace) leaves U+001C..U+001F, which `str.strip` and the Go Space class (`text_layer_space_classes.json` range [28,32]) treat as whitespace. Since RC-408 the leftover character also decides the separator: `"lazy\x1f"`+`"dog"` gives Go `"lazy\x1fdog"` (KeepsTextLayerSpace false on a trailing Space-class rune) where the fork gives `"lazy dog"`; `"A"`+`"\x1c中"` gives Go `"A \x1c中"` where the fork gives `"A中"`. DESIGN.md:40 and :148 say the trim mismatch is "pre-existing, unchanged". That no longer holds: the mismatch is old, but the separator symptom is new. | Register candidate, not fix-loop material. A later fix is `strings.TrimFunc(s, IsTextLayerSpace)` in `mergeTwoBoxes` (the same set as `str.isspace`) plus one cell. | VERIFIED |
| 2 | Low (pre-existing) | vision_sidecar/README.md:176-187 | The module loop lists modules from `$PWD`, but `--volumes-from ragflow-go-app-ingestor-1` mounts `/sidecar` from `/home/jo/rf/ragflow_go/vision_sidecar` (compose.go-app.yml:35/115/159). Run from a worktree, it tests the main checkout's code, and a module that exists only in the worktree, such as `test_rc408_wrap_separator`, fails to import. The note in IMPLEMENTATION.md:156-157 is true. The diff did not introduce this (Codex rated it Medium; downgraded because it is pre-existing and affects documentation only). | Add one README sentence: from a worktree, add `-v "$PWD/vision_sidecar:/sidecar:ro"`. | VERIFIED |
| 3 | Low | vision_sidecar/vendor/deepdoc/parser/pdf_parser.py:908 | `joined = joined + sep + text` copies the whole prefix on every line, so a box costs O(n²) copying where the old list and `"".join` cost O(n). `(joined + sep)` is not a STORE target, so CPython's in-place concatenation does not apply. Real detect boxes have tens of lines, so the cost is negligible. Only a pathological box with about 1000 lines would copy about 40 MB. | None. A list plus tail would fail the `_chars_text` AST pin, and the 286 left rule can skip back arbitrarily far. Only lines with a space separator are worse than before. | VERIFIED (impact negligible) |
| 4 | Low | docs/develop/go_lab_rebase_prompt.md:4325 | "Hangul keeps the space until RC-351" also covers compatibility jamo, which are Line_Break ID and get no space (shared cell 15, `ㄱ`+`A` gives `ㄱA`). The vendored docstring states the distinction. | At every site, write "Hangul syllables and conjoining jamo keep the space ... (compatibility jamo are Line_Break ID)". The sites are go_lab_rebase_prompt.md:4325, text_layer_space.go:119 ("Hangul is not in that class"), test_rc408_wrap_separator.py:6 and DESIGN.md:47/61. The vendored `_wrap_separator` docstring is fork bytes and already correct; leave it. | VERIFIED |

UNIT: mergeTwoBoxes trim · VERDICT: pre-existing divergence, new symptom (register candidate) · REASON: whitespace set differs only on U+001C..1F, and the leftover rune now decides the separator · EVIDENCE: layout.go:700-702; Python isspace probe (the set is Go's White_Space plus 0x1C-0x1F); classes JSON space [28,32] · SCOPE: layout.go mergeTwoBoxes plus one G cell, when fixed.
UNIT: README loop · VERDICT: doc gap, pre-existing · REASON: /sidecar comes from main checkout · EVIDENCE: compose.go-app.yml:35 · SCOPE: README.md one sentence.
UNIT: _chars_text join cost · VERDICT: accepted · REASON: O(n^2) prefix copy per spaced line, negligible at real box sizes · EVIDENCE: pdf_parser.py:908 · SCOPE: none.
UNIT: Hangul wording · VERDICT: wording imprecise · REASON: compat jamo are ID and get no space · EVIDENCE: rc408_wrap_cells.json cell "15" (`ㄱ`+`A`: sep "") · SCOPE: go_lab_rebase_prompt.md:4325, text_layer_space.go:119, test_rc408_wrap_separator.py:6 (DESIGN.md:47/61 optional).

## Verified clean
- Q1: `wrapSeparator` and `_wrap_separator` agree on every input class checked.
  - Empty left: both return "" (`KeepsTextLayerSpace("")` and `_keeps_text_layer_space("")` both give False). This is also what keeps the first line of `_chars_text` free of a leading space.
  - Empty right: the left rule decides, and Go guards the decode with `right != ""`.
  - All-skip left: both fall through to True.
  - Astral runes: both decode a whole code point. JSON surrogate pairs decode to U+20000 on both sides.
  - Invalid UTF-8 has no Python counterpart. Go reads it as U+FFFD, which is in none of the four classes (space/skip/punct_keep/unspaced; probed), so the default branch gives `!Unspaced`, i.e. " ". A literal U+FFFD (So) in Python gives the same.
  - Operand trimming: Go trims both ends, the fork only the facing ends, and both strip the result afterwards. The outcome is the same except for U+001C..1F (F1).
- Q2: the shared cells match the fork exactly. A scripted compare against the CELLS from `git show e167b23bc:test/unit_test/deepdoc/parser/test_rc408_wrap_separator.py` gave 40 identical cells (id, left, right, sep), plus row 11, with 16 spaced. Both sides read the one file: Go via `testdata/`, the sidecar via `HERE.parent/internal/...`, mounted at `/internal/deepdoc/parser/pdf/layout` in the lab runtime. Truncation is caught by the 41/16 count on both sides and by `zip(strict=True)` in Python.
- Q3: the S-9 MERGE_CELLS fixture equals the fork's `_merge` (same geometry, fields and `layoutno`), and the fork's 9 merge cells and 4 table/figure cells are all present. The test runs the real vendored body through `activate()` (verified vendor tree). The AST pins were run on the host (python3 -I -B, the module loaded by path, the pin methods called directly to bypass `skipUnless`) against synthetic sources. The correct shape passes. Killed in `_naive_vertical_merge`: discarded call plus inline IfExp, `[:0] + g()`, `.strip()` on the call, swapped args, a second `b["text"]` write. Killed in `_chars_text`: discarded call plus inline rule, `[:0] + g()`, a tuple-target write, swapped args, any `_CJK_PATTERN` reference. There is exactly one `b["text"]` write in the vendored `_naive_vertical_merge` (pdf_parser.py:1282).
- Q4: D3 is correct. Each line is stripped and empty lines are skipped. The first line meets an empty left, so it gets no separator. S-acc pins `区`/`，`/`English` → `区，English`. The docstring is accurate. The change of Hangul to a kept space in `_chars_text` (the old `_CJK_PATTERN` included Hangul) is intended: it is the register's RC-408 "to port" item, pinned by S-3. The fork has no `_chars_text`, so this is a lab-only writer.
- Q5: the bookkeeping checks out.
  - Committed `pdf_parser.py` is 104312 bytes with sha256 febecac4…, matching the manifest.
  - `fork_sha256` fab6e8c4… equals fork 22bb6433's file.
  - The vendored hunks equal e167b23bc byte-for-byte.
  - The `register` list, the reason clause and the `test_vendor.py` list follow the RC-344 precedent (dc630a3e3): `plan` is unchanged and the RC plan is named inline.
- Q6: the only existing assertion changed is `TestMergeTwoBoxes` (`第一行 第二行` → `第一行第二行`), which follows directly from RC-408. `TestMergeTwoBoxes_TrimWhitespace` and the rest are unchanged.
- Q7: the README module count is right (47, and the new module is listed), and the layout-mount sentence is right. The L96 rewrite is accurate (three writers, byte-for-byte hunks, RC-411 scope checked against chars_boxes.go and register line 6560), apart from F4. The implementer's `--volumes-from` note is true (F2).

## Impact checked
- `wrapSeparator` (codegraph callers): `mergeTwoBoxes`, `TestWrapSeparatorCells`.
- `mergeTwoBoxes`: `mergeColumnBoxes` ← `processPageBoxes` ← `NaiveVerticalMerge` ← `buildLayout` (parser.go:617); tests `TestMergeTwoBoxes`, `_TrimWhitespace`, `WrapSeparator`.
- `NaiveVerticalMerge`: `buildLayout` plus 16 test sites (layout_test, vmerge_test, vm_whitespace_bridge_test, snapshot_test manual).
- `KeepsTextLayerSpace`: `LineToTextBox`, `restoresTextLayerSpace`, `wrapSeparator`; the function itself is unchanged.
- Python (codegraph callers, worktree): `_wrap_separator` ← `_chars_text` (:908), `_naive_vertical_merge` (:1282). `_chars_text` ← `__ocr` (:992) and the vendored test `_spaced` (test_pdf_garbled_detection.py:518). `_naive_vertical_merge` ← `_parse_loaded_window_into_bboxes` (:2096), naive.py:1019, laws.py:140, book.py:56.
- GAP: Serena `find_referencing_symbols` was not run by this reviewer, so callback and method-value references are not checked beyond codegraph.
- DESIGN.md D1-D6 and the G/S cell table were read. Every G-1..G-8, S-1..S-9 and S-acc cell has a pin in the diff, and every fork row has a pin through the shared file.

## Tests run
- None of the Go or container suites were re-run. Per IMPLEMENTATION.md, the integration and e2e tiers were only compiled (`-run XXX_none`) and never run by anyone, and `TestSnapshotStageComparison` failed because its fixtures are missing (pre-existing). The reviewer ran these read-only checks: a host scripted cells compare (python3 -I -B), sha256/byte checks with `git show`, and a Python isspace set probe. Codex ran read-only in-memory probes: 41 separator, 11 line and 13 merge cases, plus the discarded-call AST mutant. The reviewer ran the 11 AST mutants above on the host.

## Verdict
APPROVE WITH CHANGES. All four findings are Low and none blocks. F2 and F4 are one-sentence doc fixes. F1 goes to the bug register as a candidate (a pre-existing trim mismatch with a new separator symptom), not into a fix round. F3 needs no action.
