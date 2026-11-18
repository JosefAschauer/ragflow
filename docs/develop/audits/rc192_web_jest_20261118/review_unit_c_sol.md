# RC-192 unit C review (c2c9d0151) — in-progress notes
## Impact checked
- HighLightMarkdown (codegraph callers): workflow-timeline.tsx:313 (agent thoughts, LLM text), webhook-sheet/timeline.tsx, prompt-dialog.tsx:44 (prompt text), embed-app-modal.tsx:129 (static snippet), test.
- RehypeSanitizeAssistantMarkdown: highlight-markdown, floating-chat-widget-markdown (+ markdown-content, next-markdown-content via grep).
- preprocessLaTeX: highlight-markdown, floating-chat-widget-markdown, markdown-content, chat.test.ts.
## Own extended replay (scratchpad/replay/ext.mjs, component remark order gfm,math,breaks)
- 13 extra payload classes: data:text/html + data:image/svg img src, a href data:/javascript:/entity/space-prefixed, details ontoggle/summary onclick/section style/think on*, class overlay, id/name clobber, form/input, style/link, mXSS math/mglyph, KaTeX \href/\htmlClass/\url, object/embed/base, md image javascript:, input autofocus onfocus.
- 0 real survivors (2 regex false positives: escaped text containing onerror=, KaTeX's own <math> MathML).
- class="fixed inset-0 z-50 ..." survives (UI redress; pre-existing, DOMPurify also keeps class).
- data: img src becomes "" via react-markdown defaultUrlTransform (safeProtocol https?|ircs?|mailto|xmpp) -> schema 'data' protocol is dead here; pre-existing.
## Findings (draft)
F1 Low: replay remark order gfm,breaks,math vs component gfm,math,breaks (MarkdownRemarkPlugins) - no output effect found.
F2 Medium: MarkdownSanitizeSchema contents unpinned (jest mocks it; replay hardcodes a copy) - schema drift (e.g. adding iframe/style, href javascript) passes every pin.
## Round complete
- Jest run by me: 3/3 PASS. toEqual on distinct jest.fn is identity-sensitive (swap of raw/katex fails) -> order pin bites.
- Allow-list alone (urlTransform identity, ext_nourl.mjs): javascript:/data: href stripped by schema; only img data: src survives (non-executable in <img>). Survivors flagged by regex = false positives (escaped text, KaTeX MathML <math>, data:text in img).
- Codex sol: SHIP, no defects; confirmed remark order irrelevant for cases, schema copy accurate, loaded real schema via esbuild.
- Final: F1 Low replay remark order; F2 Medium coverage gap schema unpinned (fix in replay: load real TS via esbuild + payload set); F3/F4 pre-existing (class overlay; dead data: protocol + SafeImg literal text). Verdict SHIP WITH FIXES (non-blocking, audit script only).
