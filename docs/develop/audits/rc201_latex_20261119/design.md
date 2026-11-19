# RC-201 design — de-escape a formula that was double-escaped as a whole

Branch `lab/rc201-latex` off `spike/go-qdrant-rc1` (`5088614bf`). Register RC-201. Rebase prompt L67 is amended.

## Hard facts

- Owner: `web/src/utils/chat.ts` `preprocessLaTeX` (`:141`). It is the fork's form (L67, RC-192 unit B, `284c07a14`).
  - It runs one generic collapse `/\\{2,}([[\]()])/g` → `\$1` over the whole content, then entity decodes, then
    lazy `BLOCK_MATH_RE` and `INLINE_MATH_RE`, then `normalizeEquation` (trim only without a backslash).
- Callers (codegraph + grep, review F3): `components/markdown-content/index.tsx:170`,
  `pages/next-search/markdown-content/index.tsx:106`, `components/next-markdown-content/index.tsx:245` (angle-bracket
  escape + DOMPurify before, unescape after), `components/highlight-markdown/index.tsx:50` and
  `components/floating-chat-widget-markdown.tsx:94` (no escape pair). Signature and return type do not change, so no
  caller changes; the angle-bracket markers carry no backslash.
- The lab web at `127.0.0.1:13000` serves `dist-043e01aca` (contains unit B). A deploy builds `dist-<commit>`, re-points
  `/home/jo/rf/ragflow-go-lab/web/current` and recreates the `ragflow-go-web` project (L69).
- Jest mocks react-markdown/KaTeX; the pins are string-level on `preprocessLaTeX`. Install:
  `/home/jo/rf/ragflow-go-lab/web/deps-dd5208c0/node_modules` (lockfile `dd5208c0…`).
- Production (`ragflow_p1/web/src/utils/chat.ts:79`) has the identical function; this session does not change it.

## Defects (RC-201)

1. D1: `\\(\\Delta = b^2\\)` → `$\\Delta = b^2$`. KaTeX reads `\\` as a row break, then "Delta".
2. D2: inside a formula, the generic collapse rewrites a row break with spacing `\\[2pt]` to `\[2pt]` (and `\\(` to
   `\(`), because it runs over the whole content, not only at delimiters.

## Design

Replace the global collapse with delimiter regexes that capture the opening backslash run:

```
BLOCK_MATH_RE  = /(\\+)\[([\s\S]*?)\\+\]/g
INLINE_MATH_RE = /(\\+)\(([\s\S]*?)\\+\)/g
```

- Any run of one or more backslashes opens or closes, as today (3 and 4 backslash pins keep passing). The lazy body
  stops at the first position where a backslash run followed by the bracket begins, so the closing run is consumed
  whole. A command such as `\right]` or `\big)` is still no closer: a letter precedes its bracket (L67).
- The entity decode stays before the delimiter passes (unchanged order otherwise).
- D2 is fixed by removal: backslash runs inside an equation are no longer collapsed.

`unescapeEquation(equation, n)` with `n` = the opening run's length; applied before `normalizeEquation`:

- A formula counts as escaped as a whole only when all three hold:
  - `n >= 2`;
  - every backslash run inside the equation has a length that is a multiple of `n`;
  - at least one run is followed by two or more ASCII letters (a doubled command name is the evidence of doubling;
    review F1: one letter is not, `a\\b` and `\\y=2` are row breaks before a one-letter variable).
- If it qualifies, every run of length `k·n` becomes `k` backslashes, except in block math a run of exactly `n`
  followed by whitespace or `[`, which is kept (a real row break `\\`, `\\[2pt]` the model wrote un-doubled).
  - Review F2: in inline math a row break is meaningless, so there a run of `n` before whitespace is a doubled control
    space and is halved. In block math the row break is the likelier shape and is kept; a doubled control space in
    block math stays a row break (accepted, pinned).
  - Review F5: the captured equation never ends in a backslash (the lazy body stops where the closing run starts), so
    there is no end-of-equation branch.
- Otherwise the equation is returned unchanged. This keeps the register's constraint: a bare `\\` row break in a
  single-escaped formula (`n = 1`) or in a formula without doubled commands is never touched.

Reasoning for the conditions: a model that JSON-escapes its whole answer doubles every backslash, so all runs are
even and commands appear as `\\alpha`. A model that wrote `\\(` but single commands (`\\( \alpha \\)`) has an odd run
and is left alone. A formula with no command (`\\[ a \\ b \\]`) is ambiguous and left alone.

Accepted residual (pinned): a row break written directly before a multi-letter token in a doubled-delimiter formula
whose runs are all doubled (`\\[ a \\xy \\]`) is read as a command and halved. Known gaps, same output as today (register
RC-201 remainder): a doubled formula with only control symbols (`\\(\\{x\\}\\)`, `\\(\\%\\)`), and an opener whose run
differs from the body's doubling (`\\\\(\\alpha\\\\)`).

### Behaviour change outside formulas

The old global collapse rewrote every run of two or more backslashes before a bracket or paren, anywhere. Now
(review F4):
- an opener that never closes (`\\( no closer`) stays; markdown shows `\(` instead of `(`. Accepted.
- `\\(` inside a code fence or a path (`re.compile(r"\\(")`) stays as written. Improvement.
- `\\[2pt]` inside `$$…$$` math and after a formula is kept. Improvement (D2 for `$$` math too).
- a stray closer after a formula, `\[a\]\\]`, gives `$$a$$\\]` (before: `$$a$$\]`). Accepted.

## Pins (one per input shape × path)

| # | Input | Expected | Path |
|---|---|---|---|
| P1 | `\\(\\Delta = b^2\\)` | `$\Delta = b^2$` | inline, n=2, qualifies (replaces the RC-201 pin) |
| P2 | `\\[\\frac{a}{b}\\]` | `$$\frac{a}{b}$$` | block, n=2, qualifies |
| P3 | `\\[\\begin{aligned} a \\\\ b \\end{aligned}\\]` | `$$\begin{aligned} a \\ b \end{aligned}$$` | doubled row break 4→2 |
| P4 | `\\[\\begin{aligned} a \\ b \\end{aligned}\\]` | `$$\begin{aligned} a \\ b \end{aligned}$$` | run n + space kept |
| P5 | `\\[\\begin{matrix} a \\[2pt] b \\end{matrix}\\]` | … `a \\[2pt] b` kept, commands single | run n + `[` kept |
| P6 | `\\(\\alpha\\,x\\)` | `$\alpha\,x$` | run n + non-letter, non-space → halved |
| P6b | `\\(\\,x\\)` | `$\\,x$` | no run before a letter → unchanged |
| P7 | `\\( \alpha \\)` | `$ \alpha $` | mixed odd run → unchanged |
| P8 | `\\[ a \\ b \\]` | `$$ a \\ b $$` | no command → unchanged |
| P9 | `\[ \begin{matrix} a \\[2pt] b \end{matrix} \]` | `$$ … a \\[2pt] b … $$` | n=1, D2 |
| P10 | `\\\\(\\\\Delta\\\\)` | `$\Delta$` | n=4 |
| P11 | `\\( no closer` | unchanged | unmatched run |
| P12 | `\[ a \\ b \]` | `$$ a \\ b $$` | n=1 row break untouched |
| P13 | `\\[ a\\b \\]` | `$$ a\\b $$` | one letter after run → no evidence (F1) |
| P14 | `\\(\\alpha\\ x\\)` | `$\alpha\ x$` | inline: run n + space halved (F2) |
| P15 | `\\[ a \\xy \\]` | `$$ a \xy $$` | accepted residual |
| P16 | code fence holding `re.compile(r"\\(")` | unchanged | F4 |
| P17 | `$$a \\[2pt] b$$` | unchanged | F4 |

Existing pins (L67 shapes, 3/4 backslash collapse, entities, `\right]`, `\big)`, multiple equations) stay unchanged
and must pass. Mutants to kill: drop the letter condition; drop the multiple-of-n check; drop the block run-n+space/`[`
exception; apply the exception to inline too; accept one letter as evidence; restore the global collapse; use 2 instead of n.

## Verification

- `chat.test.ts` (Jest, deps-dd5208c0 install), then the full web Jest; oxfmt and oxlint on the touched files;
  `tsc` errors in touched files only (66 baseline).
- Render check: build `dist-<commit>`, deploy it at `:13000` (L69), and through the stub chat `966f337e…` (script mode,
  free) post one answer with P1, P3 and P9 shapes. Look at the KaTeX output in the browser. This also closes the
  carried-over RC-192 unit B render check.

## Production steps (register)

The same change in `ragflow_p1/web/src/utils/chat.ts` `preprocessLaTeX` plus the pins. The prod session owns it.
