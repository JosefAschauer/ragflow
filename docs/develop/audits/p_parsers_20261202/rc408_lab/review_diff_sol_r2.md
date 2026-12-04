# RC-408 lab, diff review round 2 (final)

Reviewer: codex gpt-6.2-sol (profile: default), merged with an in-model cross-check (Claude); every finding
verified against the code. Read-only; scope
`git diff 2dc424fc8..c77b6a54e` (a79d0fc1e fix round, c77b6a54e implementation record).

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|----------|-----------|-------|-----|--------|
| R2-1 | Low (pre-existing, not a regression) | internal/deepdoc/parser/pdf/layout/layout.go:786 | The empty-box test in `mergeColumnBoxes` still uses `strings.TrimSpace`, while the fork's `_naive_vertical_merge` uses `not b["text"].strip()` (pdf_parser.py ~1237). A box whose text is only U+001C..U+001F is skipped as empty by the fork (only bottom is extended) but is merged or appended by Go. Since this round the merged text matches the fork (the new trim removes the control char), but the Go side still widens x0/x1, takes `max` instead of direct assignment for bottom, or keeps an extra box. DESIGN.md L41-42 and L152 record this as out of scope ("Elsewhere unchanged"). | Register follow-up: `strings.TrimFunc(curr.Text, IsTextLayerSpace) == ""` at L786, with a cell. Do not fold into RC-408. | VERIFIED |
| R2-3 | Low (doc, this round) | docs/develop/audits/p_parsers_20261202/rc408_lab/IMPLEMENTATION.md:159-160 | "nothing relies on those characters being kept" is too strong. `mergeColumnBoxes` feeds the merged `prev.Text` back into `shouldMergeBoxes` (layout.go:804), so dropping a trailing U+001C..1F changes the next merge decision. Boxes `A`, `B。\x1f`, `C` in one block were one box before (`TrimSpace` leaves `\x1f` last, so the `。` anti feature misses). They are now `A B。` plus `C`. The runtime change is correct: it matches the fork's `b["text"].strip()[-1]` (pdf_parser.py:1262). Only the record is wrong. | Reword: "the wider trim also changes the next `shouldMergeBoxes` decision when a merged text ends in U+001C..1F, toward the fork". | VERIFIED (codex finding 1) |
| R2-4 | Low (pre-existing, not a regression) | internal/deepdoc/parser/pdf/layout/layout.go:674-675 | `shouldMergeBoxes` still uses `strings.TrimSpace` for its punctuation features, while the fork uses `.strip()` (pdf_parser.py:1254-1262). For a first box `A。\x1f` followed by `B`, the fork's anti feature sees `。` and does not merge. Go does not see it and merges to `A。 B`. The merged text after the merge is now fork-shaped, but the eligibility decision before it is not. | Same follow-up as R2-1: one register entry for the `TrimSpace` call sites left in `mergeColumnBoxes` and `shouldMergeBoxes`. | VERIFIED (codex finding 2) |
| R2-2 | Info | vision_sidecar/README.md:175-176 | The new sentence is accurate for `/sidecar`: `docker inspect` shows `/home/jo/rf/ragflow_go/vision_sidecar -> /sidecar`. `--volumes-from` also brings `/lab-assets/conf` and `/lab-assets/rag/prompts` from the main checkout's `vision_sidecar/vendor`. A worktree change to those vendored files would still not be seen. RC-408 does not touch them. | Optional: add "(likewise `/lab-assets/conf`, `/lab-assets/rag/prompts`)". | VERIFIED |

No Medium or higher findings.

## Answers to the brief

1. **Is the trim equal to `str.strip()`, and is the table exactly `str.isspace`?** Yes to both. I enumerated every code point from 0 to 0x10FFFF in Python 3.10.12 (Unicode 13.0). The `space` class in `text_layer_space_classes.json` equals `{c : chr(c).isspace()}` exactly, with an empty symmetric difference. The set of code points `c` with `chr(c).strip() == ""` is the same set. `strings.TrimFunc(s, IsTextLayerSpace)` removes leading and trailing runes of that set, which is what `str.strip()`, `rstrip()` and `lstrip()` do with no argument. Go's `unicode.IsSpace` differs from this set only on U+001C..U+001F, and those are the cells this round adds.
   Call-site equivalence: the fork writes `left = rstrip(prev)`, `right = lstrip(curr)` and `strip(left + sep + right)`. Go trims both ends of both operands, which gives two differences:
   - Go also trims `prev`'s leading whitespace. This cannot change the separator: `KeepsTextLayerSpace` scans from the end and returns true on reaching whitespace (text_layer_space.go:98) and true on exhausting the string (L108). Leading whitespace therefore only replaces one `true` with another. The outer trim then removes it in both implementations.
   - Go also trims `curr`'s trailing whitespace. `wrapSeparator` reads only `right`'s first rune, and the outer trim removes the trailing whitespace anyway.
   An all-whitespace operand becomes `""` on both sides, and both return `""`/`" "` the same way (an empty left side gives `""`, and a trailing `" "` is stripped). The two now match at this call site.
2. **Other behaviour changes:** the only production caller is `mergeColumnBoxes` (layout.go:805; `codegraph callers mergeTwoBoxes` also lists three tests).
   - `TestMergeTwoBoxes_TrimWhitespace` uses ASCII spaces, which are in both sets, so it is unchanged.
   - The figure path is unaffected: figures are appended before the merge (L775).
   - `Dehyphenate` runs before the merge (as the existing G-2b cell documents) and is not touched.
   - The only output that changes is a box text with U+001C..U+001F at an operand edge or at the result edge. Before this round, Go kept the control char and decided the separator from it (`"lazy\x1fdog"`, `"A \x1c中"`). It now matches the fork (`"lazy dog"`, `"A中"`).
   - Downstream, the next `shouldMergeBoxes` sees a `prev.Text` without such edge chars, so its merge decision for the following box can change. This moves Go toward the fork's next comparison. IMPLEMENTATION.md does not record it (R2-3).
   - Both new cells fail under the old `TrimSpace`: the first gives `lazy\x1fdog` because `IsTextLayerSpace(\x1f)` drops the space, and the second gives `A \x1c中`. This agrees with the reported G9 kill. I did not re-run it.
3. **Are the F2/F4 texts accurate?**
   - README: accurate (see R2-2).
   - `go_lab_rebase_prompt.md` L4325-4327: accurate. The isspace clause states the call-site equivalence shown in answer 1.
   - `text_layer_space.go:119-120`, the `test_rc408_wrap_separator.py` docstring, and DESIGN.md D1/D4: accurate. Conjoining jamo U+1100, U+1160, U+11A8, U+A960 and U+D7B0/D7CB, and syllables U+AC00 and U+D7A3, are **not** in `unspaced`. Compatibility jamo U+3131, U+3164 and U+318E **are**. This matches shared cell 15 (`ㄱ|A` gives `""`) and the vendored `_wrap_separator` docstring. Halfwidth Hangul letters U+FFA0..FFDC are also in `unspaced`. They are the halfwidth forms of the compatibility jamo, so the wording covers them; this is not a defect.
   - DESIGN.md L152: "outside `mergeTwoBoxes`" is accurate, and R2-1 is that remainder.

## Impact checked

- `mergeTwoBoxes`: `codegraph callers` found `mergeColumnBoxes` (layout.go:805) and the tests `TestMergeTwoBoxes`, `TestMergeTwoBoxes_TrimWhitespace` and `TestMergeTwoBoxesWrapSeparator`. I read `mergeColumnBoxes` L771-811: its empty-box path (R2-1) and the figure path are not reached by the change.
- `IsTextLayerSpace`: its behaviour is unchanged (the table was not edited). The new reader is `mergeTwoBoxes`. The class table is loaded with a sorted/disjoint validation panic at init and was already in use.
- `wrapSeparator` and `KeepsTextLayerSpace`: the doc comment changed and the code did not. I read the code to prove the leading/trailing trim equivalence.
- Fork counterpart: vendored `pdf_parser.py:1281-1282` (`rstrip`/`lstrip`/`strip`) and `_wrap_separator` L278-293.
- `shouldMergeBoxes` (layout.go:646-694) reads the merged text on the next iteration (R2-3, R2-4).
- I did not use Serena because there are no callbacks or method values for this symbol. CodeGraph was initialised in the worktree. Codex ran `codegraph callers`/`impact` independently and got the same caller set.

## Verified clean

- The `space` class equals `str.isspace`, checked by full code-point enumeration on CPython 3.10.12/Unicode 13 (mine) and on CPython 3.13.5 (codex): the same 29 code points. The trim equals no-argument `strip`/`rstrip`/`lstrip`.
- The two new test cells give the fork's results and fail on the old code.
- The `/sidecar` mount source was confirmed by a read-only `docker inspect ragflow-go-app-ingestor-1`.
- Hangul class membership matches the new wording.
- Not re-run by me: the package tests (712 PASS / 0 FAIL / 1 SKIP) and gofmt, which are reported by the implementer.

## Verdict

**APPROVE.** F1, F2 and F4 are resolved correctly. Codex said APPROVE WITH CHANGES; the only change it asks for this round is the IMPLEMENTATION.md wording (R2-3, doc only). That needs no re-review.

Remaining risk:
- R2-1 and R2-4 are pre-existing and not regressions. They are the `TrimSpace` call sites left in `mergeColumnBoxes`/`shouldMergeBoxes`, which DESIGN.md records as out of scope. They belong in one bug-register follow-up, not in a fix loop.
- R2-3 is a record-only inaccuracy from this round. The runtime effect it describes is a parity improvement, not a regression.
- R2-2 is optional wording.
- The `str.isspace` set is the same on Unicode 13 and on Python 3.13.5.
