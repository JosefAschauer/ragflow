# Review: web small units (RC-203, RC-208, RC-207, RC-204), round 1, 2026-11-19

Reviewer: codex gpt-6.1-sol (profile: default). Codex verdict: SHIP on all four units, no findings.
The reviewing agent checked every Codex claim against the code and added three Low findings (F1-F3).
Scope: `git diff spike/go-qdrant-rc1...HEAD -- web/` (17 files, 587 patch lines).

## Impact checked

- `supportsSourceLocate`: callers are `components/markdown-content/index.tsx:201`, `components/next-markdown-content/index.tsx:279`
  and `components/floating-chat-widget-markdown.tsx:118,258,268` (grep, and Codex used CodeGraph). The signature is unchanged.
- `MarkdownSanitizeSchema` / `RehypeSanitizeAssistantMarkdown`: the 5 renderers are highlight-markdown, markdown-content,
  next-markdown-content, floating-chat-widget-markdown and next-search/markdown-content. Every one now passes
  `urlTransform={assistantUrlTransform}`. Two other react-markdown users, `pages/skills/components/markdown-viewer.tsx` and
  `components/document-preview/md/index.tsx`, use neither the allow-list nor the transform. That is unchanged by this diff.
- Classes the pipeline emits before the sanitizer: `details.think` and `details.retrieving` (`utils/chat.ts:201,221`), which
  are allowed. `code.language-*`, task-list, footnote and `sr-only` are kept by the hast-util-sanitize 5.0.2 defaults.
  `rehypeWrapReference` and `rehypeKatex` run after the sanitizer. The CSS consumers are `:global(details.think|retrieving)`
  in the three renderer `.module.less` files, and they are still matched. The renderer code reads `className` only for
  `language-(\w+)`. rehype-katex 7.0.1 takes display mode from the `pre` parent. The locale strings with `class=` reach
  `dangerouslySetInnerHTML` and `t()`, not markdown.
- `Switch` / `FormLabel` / `useFormItemLabelId`: `form.tsx` does not import `switch.tsx`, so there is no import cycle. No
  test mocks `@/components/ui/form`. No `FormLabel` caller passes `id`. Switch callers that pass `id` or `aria-*`:
  - `pages/admin/sandbox-settings.tsx:345` and jsonjoy `boolean-editor` / `array-editor` sit outside a FormItem and are now fixed.
  - `mineru-options-form-field.tsx:118,138` (aria-label) and `single-debug-sheet` (aria-labelledby) keep their own names.
  - `pages/agent/form/agent-form/index.tsx:282` passes `id="airplane-mode"` inside a FormItem that has no FormLabel (F2).
  - A scan of FormItem blocks for label/switch counts found one more Switch in a FormItem without a FormLabel:
    `pages/next-chats/chat/app-settings/dynamic-variable.tsx:95` (F1).

## Findings

| # | Unit | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|---|
| F1 | RC-204 | Low | web/src/components/ui/switch.tsx:291 (diff) / form.tsx `useFormItemLabelId` | Inside a FormItem that renders no FormLabel, the Switch gets `aria-labelledby="<id>-form-item-label"`, which points at no element (a dangling IDREF that axe reports as `aria-valid-attr-value`). Sites: `next-chats/chat/app-settings/dynamic-variable.tsx:95`, `agent-form/index.tsx:282`, and every `RAGFlowFormItem` without `label` that wraps a Switch. Accessible name: none before, none after. This is a new markup defect, not a behaviour regression. | Have FormItem know whether a FormLabel rendered (for example a label-registered flag in FormItemContext), or set aria-labelledby only when that is true. | VERIFIED |
| F2 | RC-204 | Low (pre-existing) | web/src/components/ui/switch.tsx (id expression) | Inside a FormItem a caller's own `id` is still discarded, so `<Label htmlFor="airplane-mode">` + `<Switch id="airplane-mode">` in `agent-form/index.tsx:276-282` neither names nor toggles. The base had the same defect because it always used `useId()`. The README's "caller's own id" fix applies only outside a FormItem. | Keep `props.id` when it differs from the FormControl-injected `${itemId}-form-item`. | VERIFIED |
| F3 | RC-203 | Low (pre-existing for html) | web/src/components/markdown-content/index.tsx:201-209, next-markdown-content/index.tsx:279-287 | An uploaded `.htm` with no `doc_aggs.url` used to open an empty drawer. It now does nothing on click, as `.html` already did. Only floating-chat-widget (`getDocumentUrl` fallback) and `new-document-link` reach the document viewer. The README's "such citations open the document viewer" does not hold in these two renderers. | Fall back to `/document/<id>?ext=` when `documentUrl` is empty, or record this as an html/htm gap. | VERIFIED |

## Verified clean

- RC-207: no class that a renderer, stylesheet or plugin depends on is lost. The `[&>section.think]` selector in
  next-search is already dead (the wrapper emits `details`), so it is not affected.
- RC-208: SVG through `<img>` runs in secure static mode (no script, no external loads). The transform is limited to `img` +
  `src` + base64 of the listed types, and every other URL goes through `defaultUrlTransform` (react-markdown 9.1.0 calls it
  with the hast node). Codex re-ran `data_img_replay` with BAD=0/6 and `classname_replay` with BAD=0.
- RC-203: `supportsSourceLocate` and the viewer are symmetric and case-insensitive. `ExceptiveType` already listed both
  `html` and `htm`.
- RC-204: no regression for callers outside a FormItem, and a caller's aria-label or aria-labelledby wins.

## Verdict

RC-203 SHIP · RC-208 SHIP · RC-207 SHIP · RC-204 SHIP WITH FIXES (F1 is optional, Low; F2 and F3 are pre-existing, so they go to the register or follow-up).
