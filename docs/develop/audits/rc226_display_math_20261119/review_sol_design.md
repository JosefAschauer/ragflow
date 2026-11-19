# RC-226 design review (TIER regular)

Reviewer: codex gpt-6.1-sol (profile: default), merged with the reviewer agent's own verified checks.
Codex raw output: scratchpad `codex_rc226.out` (not kept in the repo). Codex reproduced the 19 probe cases; no files edited.

## Impact checked

- `MarkdownRemarkPlugins`: `codegraph callers` → 5 importers (markdown-content, next-markdown-content,
  next-search/markdown-content, highlight-markdown, floating-chat-widget-markdown). A literal grep adds the 4 Jest suites
  and `document-preview/md`, which uses `MarkdownRemarkPluginsLite`. This matches the design.
- remark-math / rehype-katex / preprocessLaTeX users: grep over `web/src` finds the same 5 renderers plus the constants and chat.ts. No sixth math surface exists.
- Codex (codegraph explore/callers/impact): consumers of the 5 renderers are MessageItem; next-message/agent
  chat/debug/session chat; SearchingView; workflow timelines, EmbedAppModal and PromptDialog (highlight-markdown);
  FloatingChatWidget.
- I read every renderer `components` map in full. All 5 override `p` (pass-through) and `code` (SyntaxHighlighter on
  `language-*`). Four add `custom-typography` through `rehypeWrapReference`, which skips text whose parent is `code`.
  rehype-katex (lib/index.js:64-75, 135-137) replaces the whole `pre` before React components run, as it does for
  fenced `$$`. No `pre` or `div` override exists. Codex replay with the reference wrapper: the custom `code` override
  was called 0 times for both lifted and fenced math.

## Findings

Every finding below was verified with the design's own prototype (`node probe_lift.mjs <repo> <node_modules> <cases>`)
on extra cases, plus an mdast offset probe (unified + remark-parse + remark-gfm + remark-math from deps-dd5208c0).

### F1 — BOM shifts micromark offsets against `file.value` (Low; Codex: Medium) — VERIFIED (both reviewers)
- UNIT: `$$` detection. VERDICT: defect on an edge input.
- REASON: micromark's preprocess skips a leading U+FEFF (micromark/lib/preprocess.js:52-55). react-markdown keeps it in
  `file.value` (react-markdown/lib/index.js:265-270). Every offset therefore points one character too early in the
  source string.
- EVIDENCE: `\uFEFF$$x$$` gives inlineMath@0, where the source holds the BOM. It is not lifted (false negative,
  display 0). `\uFEFF\$$x$ y` (single-dollar math) is reported @2, where the source reads `$$x`. It is lifted to display
  (false positive; prototype output `<p>$</p>[D]<p>y</p>`).
- SCOPE: plugin. Add 1 to the offset when `source.charCodeAt(0) === 0xFEFF`, or strip exactly that BOM from the lookup
  string. Add one pin for each failure.

### F2 — citation / punctuation after a formula becomes its own paragraph (Medium, design gap) — VERIFIED
- UNIT: split rule. VERDICT: gap (the behaviour is unstated and unpinned).
- REASON: a trailing run is kept as a paragraph whatever it holds. The most common RAG shape (formula followed by a
  citation marker and/or sentence punctuation) puts the marker or the period on a line of its own.
- EVIDENCE: `where \[E=mc^2\].` → `<p>where</p>[D]<p>.</p>`; `energy \[E=mc^2\] [ID:1]` →
  `<p>energy</p>[D]<p>[ID:1]</p>`. In the four citation renderers that `<p>` holds only the citation chip.
- SCOPE: design.md must state the decision (accept LaTeX semantics or do something else), with one pin and one replay case for each shape.

### F3 — raw inline HTML around `$$` is torn apart (Low) — VERIFIED
- UNIT: split rule. VERDICT: defect for this shape. The design accepts it by analogy only for the `&lt;b&gt;` case.
- REASON: `html` mdast nodes are flat siblings. The split puts the opening tag in one paragraph and the closing tag in
  another, so the wrapper ends up empty and the formula sits outside it.
- EVIDENCE: `a <sup>\[x\]</sup> c` → `<p>a <sup></sup></p>[D]<p> c</p>` (before the change: inline math inside `<sup>`).
  `a <b>$$x$$</b> c` → `<p>a <b></b></p><b>[D]</b><p><b></b> c</p>`.
- SCOPE: plugin (for example, skip the lift in a paragraph that holds an `html` node) plus a pin, or record the shape as accepted plus a pin.

### F4 — D5 does not kill the optional-chaining form of "lift without a position" (Low) — VERIFIED
- UNIT: pin table. VERDICT: pin gap. Codex mapped the mutant to D5 without executing it.
- REASON: if the guard becomes `source.startsWith('$$', n.position?.start.offset)`, the offset is `undefined`, and
  `startsWith` treats that as 0. D5 fails this mutant only when its source string itself starts with `$$`.
- EVIDENCE: design.md:98 gives D5 no source string; `'$$x'.startsWith('$$', undefined) === true`.
- SCOPE: pin D5. Give the position-less node a source string that starts with `$$`.

### F5 — D13 as written does not kill "drop interior breaks" (Low) — VERIFIED
- UNIT: pin table. VERDICT: pin gap. Codex mapped the mutant to D13 without executing it.
- REASON: the lift runs before remark-breaks, so a real `a⏎b` is the single text node `"a\nb "`, not a `break` node.
  A mutant that drops interior `break` nodes survives unless D13 holds a hand-built interior `break` node.
- EVIDENCE: offset probe: `a\r\nb $$x$$\r\nc` → paragraph children `text"a\r\nb ", inlineMath, text"\r\nc"`.
  `a  \n$$x$$` → `text"a", break, inlineMath` (`break` nodes come only from hard breaks). design.md:107.
- SCOPE: pin D13. It needs one interior `break` node and one interior `\n` inside a text node, and both must be kept.

### F6 — missing pins for claimed paths (Low) — VERIFIED
- UNIT: pin table. VERDICT: pin gap.
- REASON: the design claims two behaviours that no pin covers: recursion into `footnoteDefinition` (design.md:68) and
  dropping whitespace-only text at the run edges only. There is no footnote-definition pin and no pin for an interior
  whitespace-only text node between two phrasing nodes (`*a* **b** $$x$$`). A mutant that drops every whitespace-only
  text node glues `<em>a</em><strong>b</strong>` together and survives.
- EVIDENCE: prototype: `[^1]: n $$z$$` lifts inside the footnote `li`, and the backref lands after the display, outside
  the `p`. `*a* **b** $$x$$` → `<p><em>a</em> <strong>b</strong></p>[D]` with the edge-only rule.
- SCOPE: two pins. Codex also lists escaped dollars, CRLF, images and task lists as unpinned shapes. They all behaved
  correctly in its replays; adding pins for them is optional.

## Verified clean
- Offsets index the full document inside containers: `> - q\n>   r $$x$$` → @12 = `$$`; a tab inside a list item → @5
  = `$$`; CRLF offsets are correct (both reviewers).
- `$$` at the node start ⇔ an opening sequence of 2 or more dollars. The opening sequence is greedy and must close
  with the same length. `\$$x$$ y` produces no math (BOM aside, see F1). Code spans holding `$$` are `inlineCode`.
- Order: remark-gfm and remark-math are parse extensions. The lift is a transformer that runs before remark-breaks. Edge
  newlines sit inside text nodes (`text"\nb"`) and are trimmed. Interior newlines still become breaks.
- A tight list stays tight: mdast-util-to-hast reads the parser's `listItem.spread` (list-item.js:113-118), not the child count.
- Losing `position`/`data` on the split paragraphs has no consumer (Codex). Footnote refs, images and task lists are preserved (Codex).

## Verdict
SHIP WITH FIXES. The route is correct for all five renderers. Before implementation: fix F1, record a decision and add
pins for F2/F3, and tighten pins D5 and D13 and add the F6 pins.
