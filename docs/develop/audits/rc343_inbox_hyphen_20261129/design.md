# RC-343 — in-box line-break hyphen rejoin needs line evidence (design v3, 2026-11-29)

v3 (after sol r2, cap reached: Codex REVISE, wrapper SHIP WITH FIXES): the W5 edge rule of v2 is **withdrawn**.
TextMerge's `|BoxYDis| < mh/3` compares box centres, not the glyphs at the join (R2-1). Making the rule sound would
need new per-box glyph state that no design round reviewed. So a join whose whitespace is already at a box edge (F1)
keeps today's rejoin; it is recorded as a residual and not made worse. Decision 4 below is therefore "W5 unchanged".
Also folded: R2-2 (mutants: "drop `ov ≥ 0.5h`" with a below-half cell, "W3 not resetting"; the equivalent ones
dropped) and R2-3 (wording). The OCR side effect and P8's protected expectations no longer apply: P8 pins today's
rejoin for the edge shapes.

v2 folds sol r1 (`REVISE`): F1 join-edge whitespace (Decision 4), F2 degenerate geometry and F4 horizontal
whitespace only (Decision 2), F3 P3 through the real sort, F5 the complete flip list and the mutant set; the W1 row
names `buildTextBoxes` as the primary path.

Register RC-343 (in the RC-343..RC-345 entry). Base: `spike/go-qdrant-rc1` + RC-344 (`lab/rc344-sa-gap`,
`c04613331`, same file `chars_boxes.go`); this unit branches from RC-344.

## Defect

`cleanIntraWordHyphens` (`layout/dehyphen.go`) rejoins every in-box `(\p{L})[-‐‑⁃]\s(\p{L})`. On a text-layer box the
whitespace is almost always a same-line word space, so `pre- and post-` becomes `preand post-` (pinned as today:
`dehyphen_inbox_test.go` `{"pre- and post-", "preand post-"}`, `TestDehyphenateRestoredSpaces` "in-box encoded").
RC-329 already exempts the separators `TextMerge` restores (`RestoredSpaces`).

## Enumeration: writers of `TextBox.Text` before `Dehyphenate` (`parser.go:615`)

Swept 2026-11-29 (explorer + own reads). Stage order: page boxes (`processPageBoxes`, `parser.go:310-364`) →
enrichment (`enrichOnePageWithDeepDoc`: `AnnotateBoxLayouts` reads `Text`, no write) → `AssignColumn`, `Dedup*`,
`FilterWatermarkBoxes`, `RemoveHeaderFooterBoxes`, `RemoveTOCBoxes` (drop/sort only) → `TextMerge` →
`FinalReadingOrderMerge` (sort only) → `Dehyphenate`.

| # | Writer | Whitespace it puts inside a box | Can that whitespace sit at a physical line break? |
|---|--------|------------------------------|-------------------------------|
| W1 | `LineToTextBox` (`chars_boxes.go`), mainly via `buildTextBoxes` (`parser_ocr.go:677`; the healthy text-layer path `parser.go:317-320`), also via `CharsToBoxes` (`parser.go:346` fallback, `parser_ocr.go:347` uncovered glyphs: one grouped line each) | geometric gap `" "`; an encoded `" "` kept by `KeepsTextLayerSpace`; any other whitespace glyph verbatim | Via `CharsToBoxes`: no (one line). Via `buildTextBoxes` (`parser_ocr.go:676-677`): yes. That path sorts the glyphs of one detect box Y-first, so a multi-line detect box puts line 2 after line 1. An encoded space at the end of line 1, or a positive x-gap from the line 1 end to the line 2 start, lands at the line break. |
| W2 | `buildTextBoxes` copy (`parser_ocr.go:678`, cleared at `:691/:695/:699`) | none of its own (copies W1's text) | as W1 |
| W3 | `buildTextBoxes` OCR fill (`parser_ocr.go:763`) | `" "` join of the recognizer's strings for one crop; the recognizer's own spaces | unknown: no glyph geometry. This is the case the upstream rule (`02b668c1d`) and `TestDehyphenateLineBreakASCIIHyphenWithSpace` cover. |
| W4 | `ocrDetectAndRecognize` (`parser_ocr.go:166-177`, scan/garbled pages) | the recognizer's own spaces | unknown |
| W5 | `TextMerge` (`layout.go:450-459`) | the restored separator (RC-329), recorded in `RestoredSpaces` | no (`|BoxYDis| < mh/3`, one line) |
| W6 | `Dehyphenate` itself (`joinBrokenHyphen`, `cleanIntraWordHyphens`) | none added | — |

`RestoredSpaces` writers: only W5 and W6 (`dehyphen.go:141-149`, `:55`). Not on this path: `mergeTwoBoxes`
(`layout.go:701`, NaiveVerticalMerge, after Dehyphenate) and the table package (table items, not page boxes).

## Decision

Rejoin only where same-line evidence is missing (the advisor's "positive same-line evidence" form). OCR text
(W3, W4) has no evidence and keeps today's behaviour, so the upstream rule still serves the case it was written for.

1. **Rename `RestoredSpaces` → `SameLineSpaces`** (`doctype.TextBox`). The field holds the byte offsets in `Text` of the
   whitespace chars known to separate two glyphs on one physical line. `Dehyphenate` leaves a hyphen alone before
   such a whitespace char. It is one field with one meaning, so no second list exists. Writers: W1, W5, W6 (`layout`)
   and W2/W3 (`pdf`); tests in both packages.
2. **W1 records evidence.** For every horizontal whitespace byte (`' '` or `'\t'`; F4: `\n`, `\r`, `\f` are never
   recorded, a separator glyph of that kind is itself line-break evidence) that `LineToTextBox` writes (geometric
   `" "`, a kept encoded `" "`, any other whitespace glyph's text), the offset is recorded only when
   **the content glyph before it and the content glyph after it are on one line**. "One line" means their vertical
   overlap is positive and at least half the smaller glyph height (`ov = min(Bottom) − max(Top)`,
   `h = min(height)`; `h > 0`, `ov > 0`, `ov ≥ 0.5 h`, all finite). A glyph with height ≤ 0 or non-finite geometry
   gives no evidence (F2), so that whitespace keeps today's rejoin.
   - Offsets are held as pending until the next content glyph arrives. Pending offsets with no next content glyph
     (trailing whitespace) are dropped: no letter follows them, so the hyphen rule cannot match there.
   - A whitespace glyph before any content gets no offset: it has no left glyph, so the rule cannot match there either.
3. **W2 copies the offsets** (`tb.SameLineSpaces = lineBox.SameLineSpaces` next to the `Text` copy). It clears them
   wherever it clears `Text` (`:691/:695/:699` set `Text = ""`, so offsets → nil). W3 sets `Text` on a box whose
   `Text` was cleared and must set offsets to nil explicitly. W4 creates fresh boxes (nil).
4. **W5 and W6 unchanged** in logic (renamed field only). The v2 edge rule is withdrawn (v3 note): `BoxYDis`
   compares box centres, so join-edge whitespace has no glyph-level same-line evidence. A join whose whitespace already
   sits at a box edge keeps today's rejoin (residual, registered).
5. **`cleanIntraWordHyphens`'s skip test is unchanged**: `slices.Contains(sameLine, m[4]-1)`.

## Consequences

| Input | Today | After |
|-------|-------|-------|
| text-layer `pre- and post-` on one line (CharsToBoxes or a one-line detect box) | `preand post-` | `pre- and post-` |
| one line split over two boxes, whitespace at either edge (`"pre- "`\|`"and"`, `"pre-"`\|`" and"`) | `preand` | `preand` (residual, unchanged) |
| text-layer `re-`␠ at line end + `covery` on the next line in ONE detect box (buildTextBoxes) | `recovery` | `recovery` (no same-line evidence) |
| OCR text `re- covery` (W3/W4) | `recovery` | `recovery` |
| OCR text `pre- and` (W3/W4) | `preand` | `preand` (pre-existing, unchanged; registered as residual) |
| `re- covery` across two boxes (`canDehyphenate`/`joinBrokenHyphen`) | unchanged | unchanged |
| RC-345 (U+2010/2011/2043-only early return) | unchanged | unchanged |

## Pins (one per cell)

- P1 `LineToTextBox` same-line encoded space after `pre-` → offset recorded; `Dehyphenate` keeps `pre- and`.
- P2 same-line geometric gap after `pre-` (no space glyph) → kept.
- P3 two-line glyph run through the real `sortCharsYFirstly` + `LineToTextBox` (package `pdf`, unit tier; F3):
  line 1 `re-` + encoded space, line 2 `covery`, glyphs given out of order → `Dehyphenate` → `recovery`. A second
  cell: an indented second line (a positive x-gap across the break) → `recovery`.
- P4 tab glyph on one line after `a-` → kept (`\s` matches tab). P4b: a `\n` glyph between same-line neighbours →
  no offset, `re-\ncovery` → `recovery` (F4).
- P4c: a zero-height glyph before the space → no offset (F2). P4d: a below-half overlap (`0 < ov < 0.5h`) → no
  offset (R2-2).
- P8 through `TextMerge` + `Dehyphenate`, edge shapes `"pre- "` | `"and"` and `"pre-"` | `" and"` → `preand`
  (today's rejoin, the recorded residual); RC-329 restored-separator cell unchanged.
- P5 leading and trailing whitespace glyph → no offset. Offsets equal the exact byte positions, including a multi-byte
  rune before them (e.g. `é- b`).
- P6 `TextMerge` shift with W1 offsets on both boxes (cur and nxt) → offsets point at the right bytes after the merge.
- P7 `buildTextBoxes` copy keeps the offsets; a box with non-empty native offsets that turns garbled → cleared →
  OCR-filled has none (F5c; unit tier if `buildTextBoxes` runs without native libs, otherwise stated). The W4 fresh
  box has a nil field (one assertion, F5d).
- Flip and update (F5a), each listed in the commit: `dehyphen_inbox_test.go` keeps `{"pre- and post-",
  "preand post-"}` for a box WITHOUT offsets (OCR shape, unchanged); `TestDehyphenateRestoredSpaces` "in-box encoded"
  flips to `pre- and`; `TestTextLayerSpaceWiringDehyphenate` (`text_layer_space_page_test.go:230`) expected offsets
  become W1's plus the restored one. Every exact `RestoredSpaces` assertion in `layout` and `pdf` (26 references)
  is renamed and re-derived; any changed expected value is listed in the commit.
- Mutants: drop `ov ≥ 0.5h` (killed by P4d); record `\n`; drop the pending check (record without the next glyph);
  W2 not copying; W3 not resetting the offsets (R2-2; "drop h>0" and "W2 not clearing" are equivalent and omitted).
- `cgo && manual` exact goldens are not run by `build.sh --test`; a same-line `x- y` in a real PDF golden would now
  stay hyphenated. Re-run them once locally if their testdata is present, otherwise state it as not run.

## Docs

Rebase prompt L92 (RC-329) gets the new field name and W1/W5 rule, plus a new L97 for RC-343 (L96 is RC-344). Register: RC-343 lab fixed,
with the OCR `pre- and` residual recorded. The vendored Python is out of scope: RC-343 is "Go upstream code", and the
vendored `_text_merge` has no in-box rejoin.

## Failure state

If design review returns REVISE twice, RC-343 is parked with the gaps recorded, and the rebuild ships RC-282 + RC-344.
