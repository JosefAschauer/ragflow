# RC-229 srcSet — review round 1 (gpt-6.2-sol)

Reviewer: codex gpt-6.2-sol (profile: default), Codex 0.171.0, `-s read-only`; findings verified in-model against the installed node_modules.
Scope: commit f04f51d8e (lab/rc229-srcset). Tree untouched after the run (`git status --short`: only `?? .serena/`).

## Impact checked

The worktree has no CodeGraph index (`.codegraph/` is missing), so `rg` over web/src stood in for it. That is a gap. This change is to a data constant, not a call graph, and grep covers every import site of the exported name.

- `MarkdownSanitizeSchema` is only referenced inside `RehypeSanitizeAssistantMarkdown` (web/src/constants/markdown-rehype-plugins.ts:72-75) and by the pin test.
- `RehypeSanitizeAssistantMarkdown` has 5 consumers, and all of them pass `assistantUrlTransform`:
  - highlight-markdown/index.tsx:65: raw → sanitize → katex
  - markdown-content/index.tsx:98: raw → sanitize → wrapReference → katex. katex is dropped when `disableMath` is set.
  - next-markdown-content/index.tsx:473/476: the same as markdown-content.
  - floating-chat-widget-markdown.tsx:355: raw → sanitize → wrapReference → katex
  - pages/next-search/markdown-content/index.tsx:290: raw → sanitize → wrapReference → katex
- No code under web/src sets or reads `srcSet`/`srcset` outside the schema comment.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low | docs/develop/audits/rc229_srcset_20261121/srcset_replay.mjs:48 | The replay uses the Highlight Markdown plugin order. It does not run `rehypeWrapReference` (4 consumers) or the `disableMath` variants. | Reword the header: "the sanitize stage of the renderers". Optionally add rehypeWrapReference. | VERIFIED |
| 2 | Low | srcset_replay.mjs:76-79 | Legitimate cases fail only on `katex-error`. Losing the picture `<img>` fallback would still print `BAD=0`, so the legitimate-case check depends on a manual before/after diff. | Optional: assert that `<img src=` is present in legit_picture_img_fallback. | VERIFIED |

UNIT replay-coverage: VERDICT pass-with-note. REASON: the replay imports the real hast-util-sanitize, rehype-raw, react-markdown and the real schema/urlTransform via esbuild. Sanitize runs after raw, as in every consumer, and rehypeWrapReference runs after sanitize, so it cannot affect srcset survival. EVIDENCE: srcset_replay.mjs:35-55. SCOPE: audit script header and the optional assertion only.

## Q1: other URL sinks in the effective schema (installed hast-util-sanitize/lib/schema.js)

None found that escapes both checks:

- `cite` (blockquote/del/ins/q): protocols.cite allows http/https, and html-url-attributes covers it too.
- `href` (a only): both checks cover it.
- `src` (img only; img/source/video are the only src tags, and source has no src): both checks cover it, with the data:image exception.
- `longDesc` (img): protocols.longDesc allows http/https. urlTransform does not cover it, which leaves one layer, and it does not execute.
- `poster`, `xlinkHref`, `data`, `formAction`, `ping`, `icon`, `manifest`: none is in the allow-list.
- Wildcard `action`: it is allowed on every tag, but `form` is not in tagNames, so the attribute is inert.
- `useMap`, `itemProp`, `itemType` (div): these are non-fetching identifiers.
- No wildcard `src`, `href` or `srcSet`.
- `srcSet` was only ever on `source` (schema.js:62). `source: []` replaces that rule entirely. The sanitizer looks up attributes per tag plus `*`.

## Q3: pin under the mock

The pin is meaningful for the override. The mocked defaultSchema supplies `source: ['srcSet']`, and the real file merges it. Removing `source: []` makes `attributes.source` equal `['srcSet']`, and the assertion fails (jest_mutant.txt:10-24). The pin's coverage stops at the schema merge. The replay is the real-sanitizer evidence. The replay was rerun at f04f51d8e and reproduced BAD=0. The Codex Jest rerun could not run: it hit a read-only /tmp in the sandbox.

## Verdict

SHIP. Both findings are Low and optional, and both concern audit tooling, not shipped code.
