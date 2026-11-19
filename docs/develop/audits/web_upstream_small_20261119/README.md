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

## RC-204 — the Switch's own id loses its label (branch `lab/rc204-switch-label`)

Facts (read 2026-11-19):
- Upstream `ac4ae3dd4` (#18945) makes `ui/switch.tsx` always render `id={useId()}`, so a `FormLabel htmlFor` no longer
  toggles it (the purpose). Side effects: inside a form the switch has no accessible name; outside a form a caller's
  own `id` is dropped too, so `<Switch id><Label htmlFor>` pairs (e.g. `jsonjoy-builder` `boolean-editor`,
  `array-editor`) neither name nor toggle it.
- `<Switch` appears in 110 places; `FormControl` passes `id={formItemId}` through Radix Slot.

Change:
- `ui/form.tsx`: `useFormItemLabelId()` (the label id inside a `FormItem`, else undefined); `FormLabel` carries it.
- `ui/switch.tsx`: inside a `FormItem` it keeps its own id (no label toggling) and is named by the form label through
  `aria-labelledby`, unless the caller passed `aria-label` or `aria-labelledby`; outside a `FormItem` it keeps the
  caller's `id` (falls back to its own).

Pins: `ui/__tests__/switch.test.tsx` (outside a form: the caller id names and toggles; no id still gets one; inside a
form: named by the label, not toggled; a caller `aria-label` wins) and `switch-fom-field.test.tsx` (named by its label).
Mutants 5/5 killed. Full web Jest 219/219 suites, 1637/1637 tests (this branch alone).

## Sol diff review (`review_sol_diff.md`) and fold

RC-203, RC-207, RC-208 SHIP; RC-204 SHIP WITH FIXES. All three Low findings are fixed (none parked):
- F1 (new): a Switch in a FormItem without a FormLabel pointed `aria-labelledby` at no element. `FormItem` now records
  whether a `FormLabel` is mounted (`hasLabel`, set by the label in a layout effect); `useFormItemControl()` returns
  `{controlId, labelId}` with `labelId` only when the label is mounted. Pin: no `aria-labelledby` without a FormLabel.
- F2 (pre-existing): inside a FormItem a caller's own `id` was still dropped (`agent-form` `airplane-mode`). The Switch
  now drops only the id `FormControl` injects (`controlId`) and keeps any other caller id. Pin: a caller id with its own
  `<Label htmlFor>` inside a FormItem names and toggles the switch.
- F3 (pre-existing for html): `markdown-content` and `next-markdown-content` did nothing for an html/htm citation
  without a url. Their identical open-document code is collapsed into `openCitedDocument` (`utils/source-locate.ts`),
  which opens an url-less html/htm document in the viewer. Pins: `source-locate.test.ts` (5 shapes) and
  `next-markdown-content` (htm, HTML open; zip does not).

Mutants for the fold 6/6 killed. Full web Jest 222/222 suites, 1663/1663 tests; oxfmt/oxlint clean; tsc 61 = baseline.
