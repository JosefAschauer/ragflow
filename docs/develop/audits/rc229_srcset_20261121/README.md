# RC-229 — `<source srcset>` in assistant markdown keeps any URL scheme (lab fix), 2026-11-21

Register RC-229 (upstream web, pre-existing, prod + lab, Low). Branch `lab/rc229-srcset`, worktree
`/home/jo/rf/ragflow_go-rc229`.

## Unit

- Defect: `MarkdownSanitizeSchema` (`web/src/constants/markdown-rehype-plugins.ts`) spreads hast-util-sanitize's
  `defaultSchema`, which keeps `source: ['srcSet']` (`hast-util-sanitize/lib/schema.js:62`). No `protocols` key
  covers `srcSet`, and react-markdown's `urlTransform` does not see it, so `data:` and `javascript:` candidates survived.
- Fix: `attributes.source: []`. `video`/`audio` are not in the allow-list, so `srcSet` was the only attribute `source`
  carried; `<picture>` falls back to its `<img>`, whose `src` both checks cover. Deletion over a protocol list: hast
  splits `srcSet` on commas, and a `data:` URL contains commas, so a per-candidate protocol check is unreliable.
- Consumers (`RehypeSanitizeAssistantMarkdown`, all after `rehypeRaw`, all with `assistantUrlTransform`):
  highlight-markdown, markdown-content, next-markdown-content, floating-chat-widget-markdown, next-search
  markdown-content.
- Failure state: any check failing → no merge; after deploy, `current` back to `dist-4c098ae45`.

## Evidence

| Check | Result | File |
|---|---|---|
| Real-package replay of the sanitize stage (`srcset_replay.mjs`) before the fix | BAD=5: all 5 attack shapes keep `srcSet` (`data:`, `javascript:`, `data:` with descriptors, remote, bare `<source>`) | `before.out` |
| The same after the fix | BAD=0; legitimate shapes unchanged except the picture case, which keeps its `<img src>` and loses `srcset` | `after.out` |
| Jest pin `constants/__tests__/markdown-sanitize-schema.test.ts` | 4/4; mutant (fix removed) fails it, and the replay then shows BAD=5 | `jest_pin.txt`, `jest_mutant.txt` |
| Full web Jest | 231/231 suites, 1784 tests | `jest_full_summary.txt` |
| tsc | 61 pre-existing errors, 0 in touched files | `tsc.txt` |
| oxfmt | clean | — |
| RC-192 XSS replay (`rc226_display_math_20261119/pipeline_replay.mjs`) | `XSS_SURVIVORS=0 CODE_TEXT_LOST=0` | — |

The two `web_upstream_small_20261119` replays crash on the `./remark-display-math` relative import (a harness limit
since RC-226); not run. `srcset_replay.mjs` covers their `data:` img and think/code/math shapes.

## Review

- sol r1 (`review_sol_r1.md`, Codex gpt-6.2-sol): SHIP. No other URL attribute in the effective schema escapes both
  checks (`longDesc` on img has the protocol rule only; non-executing). Two Low findings on the replay script, both
  applied: the header names the sanitize stage (the other renderers add `rehypeWrapReference` after sanitize), and
  the picture case now asserts its fallback `<img src>`.

## Deploy (2026-11-21)

- Merge `7a704da19`. `vite build --mode production` from the main checkout with a temporary deps-dd5208c0 link
  (removed afterwards; lockfile md5 `dd5208c0…`) to `/home/jo/rf/ragflow-go-lab/web/dist-7a704da19`.
- `current` → `dist-7a704da19` (rollback `dist-4c098ae45`); `ragflow-go-web-web-1` recreated.
- Checks: `/` 200, `/api/v1/system/version` 200, a missing asset 404; the served
  `chunk/js/safe-img-Db5wlpdQ.js` carries `source:[]` (the previous dist has none); web log 0 error lines.
- Not verified in a browser: an assistant answer containing `<picture>` (the replay covers the renderer's sanitize
  stage with the real packages).
