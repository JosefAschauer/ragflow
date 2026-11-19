# RC-226: `$$…$$` inside a paragraph renders as display math (lab)

Branch `lab/rc226-display-math` (worktree `/home/jo/rf/ragflow_go-rc226`) off `492a33547`. Rebase prompt L75.

## Change

- New `web/src/constants/remark-display-math.ts` (`remarkDisplayMath`, no runtime imports).
- `web/src/constants/markdown-remark-plugins.ts`: `[remarkGfm, remarkMath, remarkDisplayMath, remarkBreaks]`.
- Pins `web/src/constants/__tests__/remark-display-math.test.ts` D1–D19 (18 tests).
- `preprocessLaTeX` and the sanitizer are unchanged.

## Review

- Design: `design.md`; sol review `review_sol_design.md`, SHIP WITH FIXES. F1 (BOM offset) and F3 (no split of a
  paragraph with raw HTML) changed the design; F2 (trailing run as its own paragraph) is accepted and pinned; F4–F6
  tightened the pins.
- Diff: sol review `review_sol_diff.md`, SHIP WITH FIXES (Codex SHIP; two Low findings from the agent's checks).
  R1: the structural `MdNode` lost its index signature (`meta`, `data` instead), so the plugin also types as an mdast
  `Transformer<Root, Root>`. R2: the optional-chained-offset mutant is recorded (M13). Pins, tsc, all three replays
  re-run after the fold: unchanged.
- The design went to the ragflow_p1 session before implementation (same change on both sides).

## Evidence

| Check | Result | File |
|---|---|---|
| Probes of the routes (text rewrite vs lift) | lift keeps lists and quotes; text fence closes the list | `probe.out`, `probe_lift.out` |
| Pins | 18/18 | `jest_pins.txt` |
| Mutants | 13/13 killed | `mutants.out` |
| Full web Jest (`deps-dd5208c0`) | 224/224 suites, 1701 tests | `jest_full_summary.txt` |
| tsc | 61 = baseline, 0 in touched files | `tsc_summary.txt` |
| oxfmt / oxlint on touched files | exit 0 / exit 0 | (this README) |
| RC-226 render replay, base → branch | BAD 13/23 → 0/23 | `render_replay_rc226_before.out`, `_after.out` |
| RC-201 render replay on the branch | BAD 0/8 | `render_replay_rc201_after.out` |
| RC-192 XSS replay on the branch | `XSS_SURVIVORS=0 CODE_TEXT_LOST=0` | `pipeline_replay_after.out` |

The replays here are copies of RC-192's `pipeline_replay.mjs` and RC-201's `render_replay.mjs`. Their loader now
inlines a sibling `./` module (the plugin list imports one), which the originals reject.

Accepted, pinned: a trailing run after a display formula (`.`, a citation chip) sits on its own line; math in table
cells, headings, emphasis, links and raw-HTML paragraphs stays inline; two old `##n$$` markers in
`HighLightMarkdown` (the one renderer without `replaceTextByOldReg`) give a KaTeX error before and after.

## Deploy and browser check

Pending: see the ledger entry.
