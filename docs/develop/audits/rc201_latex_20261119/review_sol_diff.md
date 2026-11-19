# RC-201 diff review (round 2 of 2)

Reviewer: codex gpt-6.1-sol (profile: default)
Scope: `git show 46ec42a8a` (web/src/utils/chat.ts, web/src/utils/__tests__/chat.test.ts). HEAD advanced to
`064826ab8` during the review (audit files only: render_replay.mjs/.out, rc192 pipeline_replay.mjs); both scoped files are
identical between 46ec42a8a and HEAD. Codex left the tree untouched (`git status --short`: only the pre-existing untracked
paths).

## Impact checked

- `preprocessLaTeX` (codegraph CLI, initialized; direct reads confirm): 5 callers —
  `web/src/components/markdown-content/index.tsx:170`, `web/src/pages/next-search/markdown-content/index.tsx:106`,
  `web/src/components/next-markdown-content/index.tsx:245`, `web/src/components/highlight-markdown/index.tsx:50`,
  `web/src/components/floating-chat-widget-markdown.tsx:94`. Signature and return type unchanged.
- `unescapeEquation`, `BLOCK_MATH_RE`, `INLINE_MATH_RE`, `BACKSLASH_RUN_RE`: module-private, only reader is
  `preprocessLaTeX` (chat.ts:166-186). Serena rejected the ignored path; direct reads completed the enumeration.

## Findings

None verified.

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| — | — | — | no defect found | — | — |

## Verified clean

- Regexes `/(\\+)\[([\s\S]*?)\\+\]/g`, `/(\\+)\(([\s\S]*?)\\+\)/g` match design.md exactly (chat.ts:139-141). The scan starts at
  the first backslash of a run, so the opener group captures the whole run; the lazy body stops where the closing run begins.
- Qualification (n >= 2; every run a multiple of n; some run followed by `[A-Za-z]{2}`) and the block-only exception
  (run == n before `\s` or `[`) match the folded F1/F2 (chat.ts:149-163). No end-of-equation branch (F5).
- `matchAll` `index` and the evidence slice address the original equation; the replace callback's second argument is the
  offset because `BACKSLASH_RUN_RE` has no capture groups, and `next` is read from the unmodified `equation` (chat.ts:151-160).
- `normalizeEquation` after de-escaping: a qualifying equation keeps at least one backslash (k·n / n >= 1), so padding is
  preserved exactly as for a single-escaped formula; non-qualifying equations are returned unchanged.
- Block flag `true` in the block pass, `false` in the inline pass (chat.ts:174-184); pass order and the entity decode
  before the delimiter passes match the design.
- Pins P1 (amended existing pin) and P2-P17 incl. P6b match the design table inputs and outputs (chat.test.ts:95-176).
- Codex independent checks (read-only, in-memory harness): 36/36 existing preprocessLaTeX assertions; 18,252 comparisons of
  `unescapeEquation` against an independent reference implementation (n = 1..6, block/inline, run lengths 0..12, ASCII,
  non-ASCII, whitespace and `[` successors); a mixed block/inline sequence probe. All passed.

## Tests touched

`web/src/utils/__tests__/chat.test.ts` — P1 amended, P2-P17 added as `it.each`. Jest itself could not start inside the
Codex read-only sandbox (haste-map cache write blocked); the invoker's 54/54 and 1632/1632 results were not re-run here.

## Remaining risk (round 2 close)

- Accepted residual P15 (`\\[ a \\xy \\]` read as a command) and F6 known gaps (control-symbol-only doubled formulas,
  opener run differing from body doubling): pre-existing behaviour or accepted design choices, recorded in design.md.
- Inline pass still scans block-pass output, so a literal `\(`…`\)` inside a `$$` formula would be rewritten: pre-existing
  (the old global collapse produced the same input to the inline pass).
- Browser KaTeX rendering not verified by this review (commit 064826ab8 adds a render replay; out of scope here).
- No regression identified within scope.

## Verdict

SHIP.
