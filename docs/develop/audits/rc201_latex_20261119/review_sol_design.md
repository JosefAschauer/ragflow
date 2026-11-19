# RC-201 design review — sol (regular tier)

Reviewer: codex gpt-6.1-sol (profile: default). Codex verdict BLOCK. Findings checked against a node prototype of
the design (local, scratchpad) and against the source. Each finding is labelled with its source (Codex or local).

## Impact checked

- `preprocessLaTeX` (web/src/utils/chat.ts:141): Codex ran `codegraph callers preprocessLaTeX`; local grep agrees.
  There are **5** callers, not the 3 the design lists:
  - components/markdown-content/index.tsx:170, pages/next-search/markdown-content/index.tsx:106,
    components/next-markdown-content/index.tsx:245. Pipeline: escapeUnmatchedAngleBrackets, DOMPurify,
    think/retrieving sections, preprocessLaTeX, escapeUnmatchedAngleBrackets, unescapeAngleBrackets.
  - components/highlight-markdown/index.tsx:50 and components/floating-chat-widget-markdown.tsx:94 call
    preprocessLaTeX with no escape/unescape pair around it.
- Angle markers `⟨LT⟩`/`⟨GT⟩` (chat.ts:201-202) contain no backslash, bracket or ASCII letter right after a
  backslash, so they do not interact with the run rule. DOMPurify serialises `&`/`<` as entities and leaves
  backslashes alone.

## Findings

| # | Sev | Source | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|---|
| F1 | Medium | Codex (local repro) | design.md:42-49; register :3814 | Treating "a run comes before a letter" as proof of doubling breaks a real row break written directly before a letter in a formula with doubled delimiters and no commands. `\\[ a\\b \\]` today gives `$$ a\\b $$`, which renders. The design gives `$$ a\b $$`, which fails with Undefined control sequence `\b`. Local: `\\[ x=1 \\y=2 \\]` gives `\y`. This is a regression and goes against the register constraint "do not touch a bare `\\`". | Require stronger evidence of doubling, or accept the case as a stated trade-off. Pin it either way. | VERIFIED |
| F2 | Medium/Low | Codex (local repro) | design.md:46,52 | In a formula that qualifies, the exception "a run of exactly n followed by whitespace" turns a doubled control space into a row break. `\\(\\alpha\\ x\\)` gives `$\alpha\\ x$`; it should give `$\alpha\ x$`. Under uniform doubling, a real row break is a run of 2n. The un-doubled row break the exception protects (P4) is the less likely shape. This is not a regression: today's output is broken too. The design makes this choice without saying so. | State the choice and pin it. Option: apply the whitespace exception only when the equation contains `\begin`; in inline math without an environment, a control space is much more likely. | VERIFIED |
| F3 | Low | local | design.md:24-25 ("Callers", "no caller changes") | The design lists 3 callers; there are 5. next-markdown-content/index.tsx:245 and floating-chat-widget-markdown.tsx:94 are missing. The signature does not change, so no code break follows. The design's hard-facts list and the render-check scope are wrong. | Correct the list. Name the two extra render paths in the render check, or argue why it does not need them. | VERIFIED |
| F4 | Low | local | design.md:56-59 | The design names only the unmatched `\\(` case among behaviour changes outside formulas. Other outside-formula changes are not disclosed (old / new): `\\(` inside code fences or paths (`re.compile(r"\\(")`) was collapsed and is now kept; `\\[2pt]` inside `$$…$$` became `\[2pt]` and now stays `\\[2pt]` (D2 is also fixed for `$$` math); a stray closer `\[a\]\\]` gave `$$a$$\]` and now gives `$$a$$\\]`; a trailing `\\[2pt]` after a formula. Most of these are improvements. | List them in the section on behaviour changes outside formulas. Pin the code-fence shape and the `$$ … \\[2pt] … $$` shape. | VERIFIED |
| F5 | Low | local + Codex | design.md:46 | The "or end of the equation" branch can never fire. The lazy body stops where the closing `\\+\]` / `\\+\)` begins, so the captured equation never ends in a backslash. `\[ a \\\]` loses its trailing row break today and under the design alike, so this is not a regression. | Drop the branch, or say it is defensive. No pin can kill it. | VERIFIED |
| F6 | Low (pre-existing gap) | local | design.md:54 (P6b), :48 | Doubled formulas that contain no command, only control symbols, stay broken: `\\(\\{x\\}\\)` gives `$\\{x\\}$` and `\\(\\%\\)` gives `$\\%$`. So does an n=4 opener with a body doubled once: `\\\\(\\alpha\\\\)` gives `$\\alpha$`, because the divisor is tied to the opener length. All of these match today's output, so none is a regression. | Record them as known gaps in the register, or derive the divisor from the inner runs (their gcd) instead of from n. | VERIFIED |

## Pin check (row by row, raw string content; node prototype of the design, confirmed by Codex by hand)

| Pin | Design expected | Prototype output | Match |
|---|---|---|---|
| P1 | `$\Delta = b^2$` | `$\Delta = b^2$` | yes |
| P2 | `$$\frac{a}{b}$$` | `$$\frac{a}{b}$$` | yes |
| P3 | `$$\begin{aligned} a \\ b \end{aligned}$$` | same | yes |
| P4 | `$$\begin{aligned} a \\ b \end{aligned}$$` | same | yes |
| P5 | `a \\[2pt] b` kept, commands single | `$$\begin{matrix} a \\[2pt] b \end{matrix}$$` | yes |
| P6 | `$\alpha\,x$` | same | yes |
| P6b | `$\\,x$` | same | yes |
| P7 | `$ \alpha $` | same | yes |
| P8 | `$$ a \\ b $$` | same | yes |
| P9 | `$$ … a \\[2pt] b … $$` | `$$ \begin{matrix} a \\[2pt] b \end{matrix} $$` | yes |
| P10 | `$\Delta$` | same | yes |
| P11 | unchanged | `\\( no closer` | yes |
| P12 | `$$ a \\ b $$` | same | yes |

Existing pins (chat.test.ts:62-150): every expected value is the same under the old and the new code, except
"handles double-escaped inline LaTeX" (:95). That pin changes from `$\\Delta = b^2$` to `$\Delta = b^2$`, as the
design says (P1 replaces it). This covers the 3/4-backslash pins, `\right]`, `\big)`, entities, multiple equations
and `\(note\)`. The mutants named in the design are killed: P7 kills the multiple-of-n check (repeat(0.5) gives an
empty string), P6b and P8 kill the letter check, P4 and P5 kill the exception, P9 and P11 kill the global collapse,
and P10 kills 2-instead-of-n.

## Verified clean

- Closer `\\+\]` / `\\+\)` with a lazy body is equivalent to the old collapse followed by `\]`. Every probe of
  stray and adjacent closer runs gave the same output under both. `\right]` and `\big)` stay non-closers.
- Entity decode before the delimiter passes: no entity yields a backslash, bracket or paren, so the decode commutes
  with the removed collapse. `&amp;lt;` decodes once, as today.
- Multi-line display math (real newlines) works for a doubled row break at end of line (`\\\\`+NL → `\\`), an
  un-doubled `\\`+NL (kept), `\\\\[4pt]`+NL (→ `\\[4pt]`), and a message that mixes a non-qualifying n=1 formula
  with a qualifying n=2 one.
- Angle helpers: no interaction (see Impact checked).

## Tests touched

None. This is a design review. Codex left the tree untouched (`git status --short` shows only the pre-existing
untracked paths and this audit directory).

## Verdict

Codex: BLOCK. Adjudicated: **SHIP WITH FIXES**. F1 and F2 need a rule amendment, or an explicit pinned
trade-off, before any code is written. No currently pinned behaviour regresses. F3-F6 are corrections to the
design text and added pins.
