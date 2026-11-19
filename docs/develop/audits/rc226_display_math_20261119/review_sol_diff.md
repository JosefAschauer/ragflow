# RC-226 diff review (TIER regular)

Reviewer: codex gpt-6.1-sol (profile: default), merged with the reviewer agent's own verified checks.
Scope: `git diff 492a33547 e2d86a9aa -- web/ docs/develop/go_lab_rebase_prompt.md`. Codex raw output:
`/tmp/ragflow-go-codex-review-rc226.out` (not kept in the repo). Codex ran read-only; `git status` after the run shows
no tracked change (the untracked `smoke_render.py` in this directory predates the review and is not the reviewer's).

## Impact checked

CodeGraph initialized in the worktree (Codex: `codegraph impact/callers/callees/explore`); literal grep for confirmation.

- `remarkDisplayMath`: one production reader, `MarkdownRemarkPlugins`; the pin helper `run`. Calls `walk` ->
  `liftable`, `split`, `trimRun`, `displayMathNode`.
- `MarkdownRemarkPlugins`: 5 renderers (grep confirms): `components/markdown-content/index.tsx:376`,
  `components/next-markdown-content/index.tsx:482`, `pages/next-search/markdown-content/index.tsx:294`,
  `components/highlight-markdown/index.tsx:62`, `components/floating-chat-widget-markdown.tsx:359`. Their callers
  (Codex): MessageItem; next-message, agent chat, debug content, session chat; SearchingView; both workflow
  timelines, EmbedAppModal, PromptDialog; FloatingChatWidget. Same set as the design's impact list.
- `preprocessLaTeX`: unchanged; same 5 renderers plus chat tests.
- Installed (deps-dd5208c0): unified 11.0.5, react-markdown 9.1.0, remark-math 6.0.0, mdast-util-math 3.0.0,
  rehype-katex 7.0.1, micromark 4.0.2.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| R1 | Low | web/src/constants/remark-display-math.ts:23 (`[key: string]: unknown` in `MdNode`) | The index signature makes the plugin unassignable to any mdast-typed plugin/transformer slot; it compiles today only because unified's `Pluggable` is `Plugin<any[], any, any>`. | Replace the index signature with `meta?: string \| null; data?: unknown;` (no other change needed). | VERIFIED |
| R2 | Low | design.md:123-125 vs mutants.out, L75, README | The design lists 13 mutants ("optional-chained offset" as the 13th); mutants.out records 12 and L75/README say 12/12. The 13th is killed by D5 in fact (source `$$x$$`; `'$$x$$'.startsWith('$$', undefined)` and `(…, NaN)` are both `true`), but the evidence file does not show it run. | Run the optional-chained mutant and append it to mutants.out (13/13), or name M2 as that form; adjust L75/README count. | VERIFIED (record gap, not a code defect) |

### R1
- UNIT: plugin typing. VERDICT: latent defect (not failing today).
- REASON: `type MdNode = {…; [key: string]: unknown}`. mdast node types are interfaces without an implicit index
  signature, so `Root` is not assignable to `MdNode`, and under `strictFunctionTypes` the transformer
  `(tree: MdNode, file) => void` is not a `Transformer<Root, Root>`. Failure scenario: a later unified/react-markdown
  release narrows `Pluggable` from `any`, or someone composes the plugin in a typed `unified().use(...)` chain, and tsc
  rejects the plugin list. Today `PluggableList` passes (tsc baseline 61, 0 in touched files, confirmed by Codex with
  a strict in-memory compile of the plugin array into ReactMarkdown `Options`).
- EVIDENCE: scratch probe (copy of the file, deps-dd5208c0 tsc 5.9.3, `--strict`): `const a: PluggableList =
  [remarkMath, remarkDisplayMath]` -> OK; `const b: Plugin<[], Root> = remarkDisplayMath` and
  `const t: Transformer<Root, Root> = remarkDisplayMath()` -> TS2322 "Index signature for type 'string' is missing in
  type 'Break'". With the index signature replaced by `meta?: string | null; data?: unknown;` all three -> exit 0.
  (`meta?: null` alone fails against mdast `Math.meta: string | null | undefined`.)
- SCOPE: `remark-display-math.ts` type block only. Note: the design said "types from `mdast` only"; the implementation
  uses structural types instead (`@types/mdast` is not a direct web dependency, so this deviation is reasonable). The
  structural type just should not carry the index signature.

### R2
- UNIT: evidence record. VERDICT: gap in the record only.
- REASON: the design's mutant list was written after review F4 to include the optional-chaining form; mutants.out has
  no line for it.
- EVIDENCE: design.md:123-125; mutants.out (M1..M12); `node -e` check above.
- SCOPE: mutants.out, README.md, L75 count.

## Verified clean

- Offsets of every D-pin match its source string (hand count; Codex also matched each against the real parser):
  D2@4, D3@2/@12, D4@2 (`$x`), D6@1, D7@2/@13, D8@7, D9@4, D10@4, D12@0, D13@8, D14@8, D15@10, D16@0 (+1 BOM -> `$$`),
  D17@2 (+1 BOM -> `$x`; without the shift the raw source reads `$$` at 2, so D17 kills "ignore BOM" in the false-positive
  direction and D16 in the false-negative one), D18@7, D19@6. D5 has a `$$`-leading source as F4 required.
- No vacuous pin: D7 kills "split non-paragraph parents" (the walk reaches heading/tableCell and the math there is
  display-shaped); D18 kills the html-skip removal (length 1); D13 holds a hand-built interior `break` and an interior
  `\n` (F5); D14/D15 are the F6 pins. D7's table has no delimiter row in its source, but the tree is hand-built and the
  offsets are right; not a defect.
- Logic: BOM shift matches micromark's preprocess skip; `walk` rebuilds `children` with `flatMap` (no splice-index
  hazard); lifted paragraphs are not re-walked (they hold phrasing only); `trimRun` copies edge text nodes instead of
  mutating; edge fillers dropped, interior kept; empty runs give no paragraph; flow node shape equals mdast-util-math
  3.0.0's (`pre > code.language-math.math-display`), which the sanitizer and rehype-katex already handle.
- Plugin order `[remarkGfm, remarkMath, remarkDisplayMath, remarkBreaks]` matches the design.
- Design amendments implemented: F1 (shift), F3 (`html` child skip), F2 (trailing run kept, D19), F4-F6 pins.
- L75: accurate (placement, node shape, kept-inline cases, BOM, preprocessLaTeX/sanitizer notes, D1-D19 present as 18
  tests, replay copies: originals `rc201_latex_20261119/render_replay.mjs:20` and
  `rc192_web_jest_20261118/pipeline_replay.mjs:23` throw on relative imports; the copies load `./` siblings). Only the
  mutant count is affected by R2.
- Codex re-ran the replays: RC-226 23/23 display cases OK, RC-201 0/8 bad, XSS 0 survivors / 0 code-text losses; the 18
  pins passed in its read-only harness.

## Tests touched

`web/src/constants/__tests__/remark-display-math.test.ts` (new, 18 tests). Full Jest and project tsc not re-run by
the reviewer (main agent's records: 224/224 suites, tsc 61 = baseline).

## Verdict

SHIP WITH FIXES (Codex alone: SHIP). R1 is a one-line type change worth taking before merge; R2 is a record fix.
Neither changes runtime behaviour.
