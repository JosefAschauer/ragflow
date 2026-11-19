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
