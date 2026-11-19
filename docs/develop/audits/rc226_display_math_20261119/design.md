# RC-226 design: one-line `$$…$$` renders as display math

Branch `lab/rc226-display-math` (worktree `/home/jo/rf/ragflow_go-rc226`) off `spike/go-qdrant-rc1` (`492a33547`).
Register RC-226. Unit tier: regular (one web module and a plugin list; no wire contract, sanitizer untouched).

## Hard facts (verified this session)

- `preprocessLaTeX` (`web/src/utils/chat.ts:169`) turns `\[…\]` into `$$…$$` on one line (`:178`). Models also
  write one-line `$$…$$` themselves.
- remark-math 6 (micromark-extension-math 3.1.0, mdast-util-math 3.0.0) parses `$$…$$` that does not open a line as
  `inlineMath`. Its hast is `code.language-math.math-inline`. Only flow math (`$$` on its own line) becomes
  `pre > code.language-math.math-display`.
- The sanitizer `RehypeSanitizeAssistantMarkdown` (`web/src/constants/markdown-rehype-plugins.ts`) keeps only
  `/^language-./` classes on `code` (hast-util-sanitize default), so `math-display`/`math-inline` are stripped.
  rehype-katex 7.0.1 then renders in display mode only when the `code.language-math` sits in a `pre`
  (`rehype-katex/lib/index.js:71-75`). That is why one-line `$$` never renders as display.
- The renderers that call `preprocessLaTeX` all take their remark plugins from `MarkdownRemarkPlugins`
  (`web/src/constants/markdown-remark-plugins.ts:33`): `components/markdown-content`,
  `components/next-markdown-content`, `pages/next-search/markdown-content`, `components/highlight-markdown`,
  `components/floating-chat-widget-markdown`. `MarkdownRemarkPluginsLite` (no math) is used by `document-preview/md`
  and by the two `disableMath` branches. Unchanged.
- The four renderer Jest suites mock `@/constants/markdown-remark-plugins` (`MarkdownRemarkPlugins: []`), so they are
  unaffected. Jest mocks react-markdown and KaTeX: Jest pins can only prove the tree transform. The runtime path is
  proven by a node render replay through the real pipeline (RC-201's `render_replay.mjs` loader).
- Prod: `markdown-remark-plugins.ts` is byte-identical to `ragflow_p1`, and prod has the same five renderers. The
  change ports without adaptation. Prod has the unit queued (handover `125ef9594`), not started.
- Lab web `:13000` serves `dist-03b3c7791`; deploy per L69 (build `dist-<commit>`, re-point
  `/home/jo/rf/ragflow-go-lab/web/current`, recreate `ragflow-go-web`). Jest install
  `/home/jo/rf/ragflow-go-lab/web/deps-dd5208c0/node_modules`. tsc baseline 61.

## Impact checked

- `MarkdownRemarkPlugins`: 5 renderers above, plus the 4 Jest suites that mock it. No other reader (grep over
  `web/src`).
- `preprocessLaTeX`: not changed.
- Sanitizer: not changed. The lifted node emits the same `pre > code.language-math` shape that flow math already
  passes through it.
- Old citation markers `##n$$`: four renderers run `replaceTextByOldReg` before parsing; `highlight-markdown` does not.
  There two old markers can pair into `$$` math, which already renders as a KaTeX error today. After the change it
  is a display-mode KaTeX error. Accepted, pinned in the replay.

## Routes considered

1. Text rewrite in `preprocessLaTeX` (the register's first direction: emit `\n$$\n…\n$$\n`). Rejected. The probe
   (`probe.mjs` with `cases.json`, output `probe.out`) shows that a flow fence without the list indent closes the
   `<ul>` and moves the formula out of the list. A regex would have to rebuild list indents and blockquote prefixes and
   leave table rows alone. It also never covers a one-line `$$…$$` the model wrote itself.
2. Let `math-display` through the sanitizer and tag the node. Rejected: it widens the allow-list that RC-192 and RC-207
   just narrowed, for a layout fix.
3. **Chosen: lift in mdast.** A dependency-free remark plugin that turns a double-dollar `inlineMath`, when it is a
   direct child of a paragraph, into a flow `math` node by splitting the paragraph. The parser keeps the containers
   (list item, blockquote), and the sanitizer sees the same shape as for fenced `$$`.

Deliberate widening: this also renders a one-line `$$…$$` written by the model as display math, not only the `\[…\]`
the preprocessor converts. That is the LaTeX meaning of both delimiters, and it fixes the pre-existing shape noted in
the RC-224 ledger entry.

## Design

New file `web/src/constants/remark-display-math.ts` exporting `remarkDisplayMath` (no runtime imports; types from
`mdast` only). Wired in `MarkdownRemarkPlugins` as `[remarkGfm, remarkMath, remarkDisplayMath, remarkBreaks]`.

- Source: `String(file.value ?? '')`, the markdown react-markdown parsed (after `preprocessLaTeX`). Verified present
  under react-markdown 9 (probe: 19/19 renders).
- Display test: `node.type === 'inlineMath'`, it has a numeric `position.start.offset`, and the source at that offset
  starts with `$$`. A node without a position is not lifted.
  - Review F1: micromark skips a leading U+FEFF but `file.value` keeps it, so every offset is one short. When the
    source starts with U+FEFF, the lookup adds 1 to the offset.
- Review F3: a paragraph that holds a raw `html` node is not split (its math stays inline). Splitting it would
  separate an inline tag pair such as `<sup>…</sup>` from its content.
- Scope: only the direct children of `paragraph` nodes. Every node with children is walked, so paragraphs inside
  `listItem`, `blockquote` and `footnoteDefinition` are reached. Phrasing parents (`emphasis`, `strong`, `delete`,
  `link`, `linkReference`) and `heading` and `tableCell` are not split: math there stays inline (accepted; a table row
  or heading cannot hold a flow node).
- Split: the paragraph is replaced in its parent by alternating runs and math nodes. For each phrasing run:
  - leading and trailing `break` nodes and whitespace-only `text` nodes are dropped;
  - the outer whitespace of the first and last `text` node is trimmed;
  - an empty run produces no paragraph (no empty `<p>`).
  - Review F2, accepted: any non-empty trailing run becomes its own paragraph, so `where \[E=mc^2\].` puts the `.`,
    and `energy \[E=mc^2\] [ID:1]` puts the citation chip, on a line below the formula. This is how LaTeX sets text
    after a display formula. Merging a "short" trailing run back would need a content rule (punctuation or citation
    lists) that the project does not allow.
- Math node, identical to mdast-util-math's flow node: `{type: 'math', meta: null, value, data: {hName: 'pre',
  hChildren: [{type: 'element', tagName: 'code', properties: {className: ['language-math', 'math-display']},
  children: [{type: 'text', value}]}]}}`, with `value` the inline node's value.
- Order: after `remarkMath` (the nodes must exist), before `remarkBreaks` (edge newlines are still in text nodes and
  are trimmed; interior newlines become breaks as before).

Probe of the full pipeline (`rehypeRaw → sanitize → rehype-katex`, lab sources, prototype of this design;
`probe_lift.mjs` with `cases_lift.json`, output `probe_lift.out`; the shape `&lt;b&gt; \[x\]` decodes to an unclosed
raw `<b>`, which parse5 reparents around the display span, the same as any unclosed tag today): display count before → after: alone 0→1, model one-line 0→1, mid sentence 0→1 (`<p>See</p>`,
display, `<p>here.</p>`), two in a paragraph 0→2, tight list 0→1 (inside the `<li>`), loose list 0→1, blockquote 0→1,
hard breaks 0→1 (no stray `<br>`), `$$$x$$$` 0→1; unchanged inline: table cell, heading, emphasis, link, `$x$`,
`\(x\)`; already fenced 1→1. 0 KaTeX errors except the old-marker case (error before and after).

## Pins

Jest, `web/src/constants/__tests__/remark-display-math.test.ts`, hand-built mdast trees with a source string. One pin
per input shape × code path:

| # | Shape | Expected | Path |
|---|---|---|---|
| D1 | paragraph holding only `$$x$$` | paragraph replaced by one math node | lift, empty runs dropped |
| D2 | `See $$x$$ here.` | `p("See")`, math, `p("here.")` | split + edge trim |
| D3 | `A $$x$$ and $$y$$ end` | p, math, p, math, p | several in one paragraph |
| D4 | `a $x$ b` | unchanged (same object tree) | single dollar |
| D5 | `inlineMath` without `position`, source `$$x$$` | unchanged | no offset (F4: source starts with `$$`) |
| D6 | `$$x$$` inside `emphasis` in a paragraph | unchanged | nested phrasing not split |
| D7 | `$$x$$` in a `tableCell`, and in a `heading` | unchanged | non-paragraph parent |
| D8 | list item paragraph `item $$x$$` | list item children: `p("item")`, math | recursion into listItem |
| D9 | blockquote paragraph `q $$x$$ r` | blockquote: p, math, p | recursion into blockquote |
| D10 | `a`, `break`, `$$x$$`, `break`, `b` and whitespace text at the edges | `p("a")`, math, `p("b")`, no break kept at a run edge | edge break/whitespace drop |
| D11 | math node shape | exact `type`, `meta`, `value`, `data.hName`, `hChildren` class list and text | flow-node parity |
| D12 | `$$$x$$$` | lifted | ≥ 2 dollars |
| D13 | run `a`, `break`, `b⏎c ` then `$$x$$` (hand-built interior `break` node and an interior `\n`) | both kept | only edges trimmed (F5) |
| D14 | footnote definition paragraph `n $$x$$` | footnoteDefinition: p, math | recursion (F6) |
| D15 | `*a* **b** $$x$$` (whitespace-only text between emphasis and strong) | interior `" "` text kept | interior whitespace kept (F6) |
| D16 | `\uFEFF$$x$$` source, node offset 0 (micromark counts after the BOM) | lifted | BOM offset (F1) |
| D17 | `\uFEFF\$$x$ y` source: single-dollar node at offset 2, where the raw source (BOM not skipped) reads `$$` | unchanged | BOM offset (F1) |
| D18 | paragraph with `html` `<sup>`, `$$x$$`, `html` `</sup>` | unchanged | raw HTML skip (F3) |
| D19 | `where $$x$$.` | `p("where")`, math, `p(".")` | trailing run kept (F2, accepted) |

Mutants to kill (each must fail at least one pin): lift single-dollar math; lift without a position; split phrasing
parents too; no recursion; no edge trim; keep edge breaks; drop interior breaks; drop interior whitespace text; omit
`data`; emit an empty paragraph; ignore the BOM; split paragraphs with raw HTML; optional-chained offset.

Review (sol, `review_sol_design.md`): SHIP WITH FIXES. F1 and F3 changed the design, F2 is accepted and pinned, F4–F6
tightened the pins. The replay adds `where \[E=mc^2\].`, `energy \[E=mc^2\] [ID:1]`, `a <sup>\[x\]</sup> c` and a
BOM-led `\[x\]`.

Runtime pins (node replay `render_replay_rc226.mjs`, real `MarkdownRemarkPlugins` from the branch through
react-markdown, rehype-raw, the sanitizer and rehype-katex; before and after): the probe's 19 shapes with expected
display and KaTeX counts, plus RC-201's 8 cases unchanged (`render_replay.mjs` against the branch), plus RC-192's XSS
replay (`pipeline_replay.mjs`): 0 survivors.

## Verification

- New test + `chat.test.ts` (Jest, deps-dd5208c0), then full web Jest; oxfmt and oxlint on touched files; tsc = 61
  baseline.
- Replays above, before (base) and after (branch).
- Deploy `dist-<merge>` at `:13000` (L69); browser check with the stub chat `966f337e…` in script mode (free): an
  answer holding `\[…\]` alone, `\[…\]` mid sentence, a model one-line `$$…$$`, a list item formula and inline
  `\(…\)`; the DOM count of `.katex-display` must match, 0 `.katex-error`; screenshot.

## Production steps (register)

The same new file, the same plugin-list line, and the pins in `ragflow_p1/web`. The design goes to the ragflow_p1
session before implementation so both sides land the same change.
