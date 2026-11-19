
## RC-207 — the assistant allow-list keeps any `className` (branch `lab/rc207-classname`)

Facts (read 2026-11-19):
- `MarkdownSanitizeSchema` (upstream `c7f22d49c`, #17590, no reason given for this line) added `className` to
  `attributes['*']`, so model or prompt text such as `<div class="fixed inset-0 z-50 bg-white">` kept its classes (UI
  redressing).
- Classes the pipeline itself emits: `language-*` on `code` (fences; remark-math's `language-math`, which rehype-katex
  7 reads — display mode comes from the `pre` parent), already allowed by `defaultSchema`; `think` and `retrieving` on
  `details` (`utils/chat.ts` wrappers). GFM task lists and footnotes have their own default rules. The backend (Go,
  sidecar) injects no class into answers (grep).
- Renderer code reads only `language-*` from `className` (`markdown-content`, `next-markdown-content`).

Change: the wildcard is removed; `details` allows `className` `think` | `retrieving`. A first draft also listed
`math-inline`/`math-display` on `code`; the replay showed them unnecessary (mutants survived), so they were dropped.

Evidence: `classname_replay.mjs`/`.out` renders 9 legitimate shapes (code fence, mermaid fence, inline and display
math, think, retrieving, task list, footnote, table) byte-identically with the old and the new schema, with no KaTeX
error, and strips 4 attack shapes. Mutants via the replay: no think, no retrieving, wildcard back — 3/3 killed. Jest
structure pin `constants/__tests__/markdown-sanitize-schema.test.ts`. RC-192 XSS replay `XSS_SURVIVORS=0`; RC-201
render replay 0/8 bad. Renderer suites 6/6.
