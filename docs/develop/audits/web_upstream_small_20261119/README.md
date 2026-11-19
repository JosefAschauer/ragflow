# Small upstream web units (RC-203, RC-208, RC-207, RC-204), 2026-11-19

One branch per unit off `spike/go-qdrant-rc1`, one sol diff review over all of them, one web deploy at the end. Each
is an upstream defect the lab fixes in place (an upstream PR candidate). Not in ragflow_p1 unless stated.

## RC-203 — `htm` citations open an empty locate drawer (branch `lab/rc203-htm`)

Facts (read 2026-11-19):
- `utils/source-locate.ts` filters `'html'` out of `ExceptiveType` (upstream `629938cc1`, #20932); `'htm'` was already
  in `ExceptiveType` (since `61298397f`), so `supportsSourceLocate('htm')` was true.
- The locate drawer (`components/document-preview/index.tsx`) renders neither `html` nor `htm`: an `htm` citation opens
  an empty drawer.
- The fallback, `pages/document-viewer/index.tsx`, special-cases only `ext === 'html'` (`previewHtmlFile`); `htm`
  renders a blank page there too.
- Callers of `supportsSourceLocate`: `markdown-content`, `next-markdown-content`, `floating-chat-widget-markdown`
  (click handler and the disabled/tooltip state). Signature unchanged.

Change: `HtmlExtensions = ['html', 'htm']` in `constants/common.ts`; `supportsSourceLocate` excludes both; the viewer
opens both (case-insensitive) with `previewHtmlFile`.

Pins: `source-locate.test.ts` (`htm`, `HTM` false); new `pages/document-viewer/index.test.tsx` (`html`, `htm`, `HTM`
call `previewHtmlFile`; `pdf` does not). Mutants 4/4 killed (locate html-only, viewer html-only, viewer no lowercase,
list without `htm`).

## RC-208 — inline `data:` images never show in the assistant renderers (branch `lab/rc208-data-img`)

Facts (read 2026-11-19):
- `MarkdownSanitizeSchema` adds `data` to `protocols.src` so inline images survive the allow-list, but react-markdown
  9.1's `defaultUrlTransform` runs after the rehype plugins and empties every `data:` URL. Replay before the fix: 0 of
  2 base64 image shapes kept.
- Upstream already fixed this in one renderer only: `next-markdown-content` had an inline `urlTransform` (#15212,
  `c7c75c0a8`) keeping `data:image/(png|jpe?g|gif|webp|svg+xml);base64,` on any `src`.
- Renderers using the allow-list (5): `highlight-markdown`, `markdown-content`, `next-markdown-content`,
  `floating-chat-widget-markdown`, `pages/next-search/markdown-content`.

Change: one `assistantUrlTransform` in `constants/markdown-rehype-plugins.ts` (next to the allow-list it completes):
upstream's pattern, restricted to `img` + `src`; every other URL goes to `defaultUrlTransform`. Wired into all 5
renderers; `next-markdown-content`'s inline copy is removed (one path).

Pins: `constants/__tests__/markdown-rehype-plugins.test.ts`, one per shape (png and svg base64 kept; not base64,
unlisted type, `data:text/html`, non-`src` attribute, `a href`, non-`img` tag dropped; https unchanged). Mutants 4/4
killed (no key check, no tag check, any `data:image`, any type). Real pipeline: `data_img_replay.mjs`/`.out` (6/6 OK:
2 kept, 4 unsafe shapes stripped); RC-192 XSS replay still `XSS_SURVIVORS=0 CODE_TEXT_LOST=0`. Renderer suites 6/6.
