Reviewer: codex gpt-6.1-sol (profile: default)
(Codex exit 0, report with Impact checked + verdict; tree unchanged after run. Codex could not run Jest: EROFS on cache. Every Codex finding re-verified below; additional findings are from in-model verification.)

## Impact checked
- preprocessLaTeX (codegraph callers): 5 render paths: components/markdown-content/index.tsx:170, next-markdown-content/index.tsx:245, floating-chat-widget-markdown.tsx:94, highlight-markdown/index.tsx:50, pages/next-search/markdown-content/index.tsx:106; plus utils/__tests__/chat.test.ts. Prod also has a second test file web/src/utils/tests/chat.test.ts (lab: absent).
- decodeBlobText (codegraph): txt-preview.tsx:65, csv-preview.tsx:80, utils/epub-util.ts:42 (passes an ArrayBuffer, not a Blob), file-util.test.ts.
- SwitchFormField (codegraph): 28 callers (agent forms, chat settings, embed-dialog, compilation templates, vision-chat-retrieval-settings ...). ui/switch.tsx Switch owns useId().
- supportsSourceLocate (codegraph): markdown-content/index.tsx:198, next-markdown-content/index.tsx:276, floating-chat-widget-markdown.tsx:115/255/265.
- isSingleInstanceOperator / buildPipelineNextOperators (codegraph): canvas/node/toolbar.tsx:71, canvas/node/dropdown/accordion-operators.tsx:191; tested by TWO files: pages/agent/utils/pipeline-connection.test.ts (stale, failing) and pages/agent/utils/__tests__/pipeline-connection.test.ts (from 0aa00d0d9, already pins single-instance Extractor).
- useIsPipeline (codegraph): 9 users incl. version-dialog/index.tsx:80 -> only use at :424 (delete-confirm text, pipeline vs agent).
- Serena: TS path ignored (per Codex); not used. Transitive ESM chain for parser-config-validation NOT fully traced (scan of direct imports in src/lib/editor + compilation-template dirs found only mermaid as ESM-only; @lexical/react hit = no root export, false positive).

## Findings

F1  UNIT: A / highlight-markdown
VERDICT: FAIL (misclassified; proposed fix leaves the suite red or invites weakening a security test)
REASON: Prod passes this suite because prod's HighLightMarkdown still runs DOMPurify.sanitize on the post-preprocessLaTeX string; the lab dropped it (upstream ca17808f1 "drop post-process DOMPurify pass", which prod re-added on top of). The test mocks react-markdown to dangerouslySetInnerHTML the raw children, so rehype plugins (incl. the lab's real sanitizer RehypeSanitizeAssistantMarkdown) never run. Porting prod's 3-line mock only fixes the import error; tests at :51 and :75 then see <script>/onerror in the DOM and fail.
EVIDENCE: prod `git show HEAD:web/src/components/highlight-markdown/index.tsx` :19 import DOMPurify, :55 safeChildren = DOMPurify.sanitize(processed), :96 {safeChildren}; lab index.tsx:50 processed passed straight to <Markdown> at :91 with rehypePlugins rehypeRaw, RehypeSanitizeAssistantMarkdown, rehypeKatex (:59-63); test index.test.tsx:21-30 (innerHTML mock), :64-71, :88-91 (DOMPurify assertions); `git merge-base --is-ancestor ca17808f1` true in both lab and prod. Lab comment index.tsx:46-49 still names DOMPurify (stale).
SCOPE: Reclassify as FORK-LOST source (DOMPurify defence-in-depth) + obsolete harness. Decide explicitly: (a) restore prod's DOMPurify pass (behaviour/security change -> goes with Unit B or its own unit, reviewed), or (b) rewrite the test to exercise the real rehype pipeline / RehypeSanitizeAssistantMarkdown via unified (needs ESM handling for hast-util-sanitize). Do not weaken the two sanitization assertions. No live XSS is established: the real renderer sanitizes the hast tree.

F2  UNIT: B / chat.ts generic de-escape
VERDICT: FIX (triage calls it optional; it is a parity requirement)
REASON: Lab's four replaces strip exactly one backslash pair; prod's /\\{2,}([\[\]\(\)])/g collapses any run. Lab output for 3+ backslashes is broken escaped dollars.
EVIDENCE: node replay: input \\\(z\\\) -> lab "\$z\$", prod "$z$"; Codex replay: 4 backslashes -> partial port "\\$x\\$", prod "$x$". prod chat.ts:79 vs lab chat.ts:137-140.
SCOPE: port the generic de-escape in Unit B with pins for 3 and 4 backslashes, inline and block.

F3  UNIT: B / pins and comment
VERDICT: FIX (omissions)
REASON: (i) The defect is broader than "ends in a letter": every formula ending in a command (\(\alpha\), \(\pi\)) stays raw in the lab; test 110 pins only an inline letter case. (ii) The comment above the regexes (lab chat.ts:122-130, also left stale in prod :62-70) describes the lookbehind and "greedy" matching; the regexes are lazy and the lookbehind goes. (iii) Dropping the lookbehind also converts markdown-escaped prose like \(note\) into math; that matches prod but should be stated. (iv) Do not port prod's duplicate web/src/utils/tests/chat.test.ts.
EVIDENCE: replay: \(\alpha\) lab raw / prod "$\alpha$"; \[y\] lab raw / prod "$$y$$"; \( \left( x \right) \) unchanged in both; "\( a \) and \( b \)" lab "$ a $ and $ b $" / prod "$a$ and $b$".
SCOPE: one pin per input shape: inline and block letter-ending; command-ending (\alpha); trim without backslash vs padded-with-backslash (\( \alpha \) stays padded); 3+ backslashes; \right] / \big) (existing); multiple equations. Rewrite the comment. List the 5 render callers in B's impact section.

F4  UNIT: B / test 96 and new register entry
VERDICT: FIX (condition)
REASON: Updating test 96 to $\\Delta = b^2$ pins output known to render wrong. Acceptable for prod parity only if the register entry lands in the same change and the test comment cites it. The register entry's fix direction must not be "un-double inside the formula": \\ is a legitimate row break in aligned/matrix/cases. Related pre-existing defect shared by lab and prod: "\\[2pt]" (row break with spacing) is collapsed to "\[2pt]" by both de-escapes, destroying the row break.
EVIDENCE: replay of "\[ \begin{aligned} a &= b \\[2pt] c &= d \end{aligned} \]" -> both lab and prod emit "... b \[2pt] c ...".
SCOPE: register entry (pre-existing, shared with prod), not Unit B code.

F5  UNIT: A / pipeline-connection
VERDICT: FIX (direction)
REASON: 0aa00d0d9 added src/pages/agent/utils/__tests__/pipeline-connection.test.ts, which already pins single-instance Extractor (:12, :20, :56). The failing assertions are in the older sibling src/pages/agent/utils/pipeline-connection.test.ts:101 and :109-115. "Update" would duplicate coverage.
EVIDENCE: grep of both files; codegraph callers list both.
SCOPE: delete the two stale Extractor assertions/test in the old file; keep the Agent multi-instance assertion (:102). Optionally merge the two files.

F6  UNIT: A / source-locate
VERDICT: FIX (pins) + SUSPECTED upstream defect
REASON: supportsSourceLocate filters only 'html'; ExceptiveType also contains 'htm', so htm -> true, html -> false. The fork's epub support is not pinned.
EVIDENCE: source-locate.ts:25 filter(item !== 'html'); constants/common.ts:211-225 has 'html' and 'htm' and 'epub'.
SCOPE: test update pins docx true, epub true (fork), html false, a truly unsupported ext false; record the htm/html asymmetry (upstream) for the register or a decision; do not encode htm=true silently.

F7  UNIT: A / switch-fom-field
VERDICT: PASS with direction
REASON: TEST-DRIFT is right: upstream 928743ff4 (#18567) made the label toggle, ac4ae3dd4 (#18945) a week later reversed it deliberately; prod predates the reversal. Invert the test (label click does not toggle) rather than delete. Side effect (SUSPECTED, read not run): Switch overrides id with useId, so FormLabel htmlFor={formItemId} (ui/form.tsx:109) targets nothing and the switch loses its accessible name.
EVIDENCE: ui/switch.tsx:12,29; ui/form.tsx:100-135.
SCOPE: invert the test; do not pin the missing accessible name; optional upstream-a11y note.

F8  UNIT: A / parser-config-validation, highlight-markdown, version-dialog, title-input
VERDICT: FIX (caveat)
REASON: Each diagnosis is from the first Jest error only; another failure may sit behind it. The alternative "add mermaid to transformIgnorePatterns" is insufficient on its own: the transform pattern is ^.+\.(ts|tsx|js|jsx)$, and mermaid's entry is mermaid.core.mjs.
EVIDENCE: jest.config.ts transform key; parser-config-validation.test.ts mocks only @/routes.
SCOPE: Unit A exit criterion = each suite green under full Jest; re-triage any residual failure instead of patching it blind. Prefer jest.mock('mermaid') (or '@/lib/editor/mermaid-node').

F9  UNIT: A / version-dialog
VERDICT: FIX (pin)
REASON: useIsPipeline only selects the delete-confirm text (index.tsx:424); a useSearchParams mock returning empty params covers the agent branch only.
SCOPE: add one pin with category=DataflowCanvas asserting flow.version.deleteConfirmContent.

F10 UNIT: A / file-util
VERDICT: PASS (SUSPECTED-works)
REASON: Class and two-hunk fix are right. My replay (jsdom Blob + FileReader polyfill, node-realm Uint8Array from util.TextEncoder) returned correct bytes, but ran in one Node realm, not Jest's vm context. No pin covers epub-util's ArrayBuffer input.
EVIDENCE: node replay: 9 bytes in, 9 out, "Hi 世"; prod jest-setup.ts polyfill; file-util.ts:93-94.
SCOPE: run the suite after porting; optionally add an ArrayBuffer-input pin.

F11 UNIT: triage text / jest-setup comparison
VERDICT: FIX (accuracy, Low)
REASON: The triage says the lab lacks a CSS.supports stub and fetch; the lab jest-setup.ts has both (a CSS.supports stub and a rejecting fetch stub). It lacks matchMedia/scrollTo, node-fetch globals and unconditional web streams.
SCOPE: correct the text; no change to the fix.

## Verified clean
- chat: lookbehind is not what protects #13134 (\right] has no \] substring; replay keeps \right] and \big) pins); trim rule reproduces lab tests 64/68/92; test 110 fixed by dropping the lookbehind.
- local-llm-configs: empty FunASR default is deliberate (cd964dd70); no defect hidden.
- source-locate docx: accepted deliberately by 35cb60104; not hiding a defect (see F6 for the html/htm asymmetry).
- edit-next/utils: sortSectionNames gone; deleting the test agrees with upstream 513e2c61b (also deletes utils.ts).
- title-input: TooltipProvider wrap matches the new RAGFlowTooltip.
- version-dialog: missing useSearchParams in the react-router mock confirmed (index.test.tsx:34-36).
- Counts: 16 TEST-DRIFT + 13 FORK-LOST = 29 add up; after F1, highlight-markdown (0 counted tests) becomes FORK-LOST source.
- A/B split: sound once F1 is moved out of the pure-test unit; highlight-markdown asserts no LaTeX output, so A does not depend on B.

## Tests touched
None run by the reviewer (read-only). Node replays only (lab vs prod preprocessLaTeX; jsdom Blob polyfill).

## Verdict
PASS WITH FIXES. Blocking before implementation: F1 (highlight-markdown is a fork-lost DOMPurify pass, not a missing mock), F2 (generic de-escape required). Others are pins, direction and wording.
