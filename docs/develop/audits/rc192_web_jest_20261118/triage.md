# RC-192 triage: 29 failing Jest tests (11 suites) in web/

Method: per-failure messages from jest_full.txt, then `git log -S/-L`, `git show`, and `git diff origin/main HEAD` for each source and test file. The local `origin/main` is a snapshot from 2026-11-13 (f9a53a377), 50 commits ahead of HEAD.

Installed: node v24.22.1, jest 29.7.0, jest-environment-jsdom 29.7.0, jsdom 20.0.3, react-router 7.11.0, hast-util-sanitize 5.0.2 (ESM-only), mermaid 11.16.1 (.mjs).

Headline: the register's "environment-dependent" hypothesis is refuted. 27 of 29 tests are stale tests, and 2 are real source defects. The 2 failing-to-run suites are stale tests too (a missing mock for ESM-only modules).

Fork-specific: none. No non-merge fork commit touches any failing source or test file (`git log --no-merges origin/main..HEAD` over all of them is empty). All 11 suites fail on upstream code and tests.

Upstream does not gate on Jest: `git grep -i jest origin/main -- .github` is empty. That is why these tests drifted unnoticed.

## Per suite

UNIT: provider-schema/field-config/local-llm-configs.test.ts (1 test: FunASR registers ... default URL)
VERDICT: TEST-DRIFT (upstream commit)
REASON: The source deliberately removed the FunASR base_url default. The test still expects `http://localhost:8000/v1`.
EVIDENCE: local-llm-configs.ts:71 has `defaultValue: ''`. Commit cd964dd70 "Fix: delete base url default value in FunASR (#17596)" (chanx, 2026-07-31, upstream) changed it. The test was written in 06e36d24f (2026-07-15) and never updated. The jest diff shows `Expected "http://localhost:8000/v1"`, `Received ""`.
SCOPE: Update the test expectation (`defaultValue: ''`). Upstream has the same failing test.

UNIT: utils/__tests__/source-locate.test.ts (1 test: rejects unsupported or missing extensions)
VERDICT: TEST-DRIFT (upstream commit)
REASON: The source now accepts every previewable type (docx included) except html. The test asserts that docx is rejected.
EVIDENCE: Commit 35cb60104 "expand citation source-locate to all previewable file types (#20898)" (2026-10-13) replaced the pdf/xlsx/xls list with `ExceptiveType`, which contains `'docx'` (constants/common.ts:211-225). Commit 629938cc1 (#20932) added audio and video. The test is unchanged since 61298397f (2026-08-29). Failing line is source-locate.test.ts:12.
SCOPE: Change the test: docx becomes true, and use a truly unsupported extension for the false case. Upstream has the same failing test.

UNIT: utils/__tests__/chat.test.ts (5 tests, two causes)
VERDICT: split.
- 3 tests are TEST-DRIFT, wrong since birth: "converts block", "converts inline", "handles multiple block equations".
  REASON: The tests expect the equation to be trimmed (`$$x + y$$`, `$a$`, `$$a$$`). The source never trims: `$$${equation}$$` at chat.ts:147.
  EVIDENCE: The tests are from f462a9d85 (PandaMan, 2026-02-24). Its own diff of chat.ts has no trim. The same commit's tests at lines 78 and 86 expect untrimmed `$$ C_{seq}... $$`, which contradicts lines 64, 68 and 92 (`$$a$$` next to `$$ b ... $$` in one string). These tests never passed.
- 2 tests are CODE-DEFECT, upstream code. Confidence: the first is high, the second is medium.
  (a) "handles mixed double-escaped delimiters with HTML entities" (chat.test.ts:110): the input `\\(x &lt; y\\)` is left unconverted (Received `\(x < y\)`).
      REASON: `INLINE_MATH_RE` and `BLOCK_MATH_RE` (chat.ts:132-133) use `(?<![a-zA-Z])` before the closing delimiter, added in f462a9d85 to protect `\right]` and `\big)`. It also rejects any formula whose last character is a letter.
      EVIDENCE: A node replay of the exact regexes gives `\(x\)` -> `\(x\)`, `\(a = b\)` -> `\(a = b\)`, `\[y\]` -> `\[y\]`, while `\(x = 1\)` -> `$x = 1$`. So `\(x\)` renders as raw text in chat.
  (b) "handles double-escaped inline LaTeX" (chat.test.ts:96): Received `$\\Delta = b^2$`, Expected `$\Delta = b^2$`.
      REASON: The normalisation (chat.ts:136-143, from 33d8320ce #14564) un-doubles only the delimiters, not the commands inside the formula. `\\Delta` then reaches KaTeX as a line break followed by "Delta".
      EVIDENCE: The test is from 3f23b448a (a bulk upstream commit); the commit message of 33d8320ce says delimiters only. The medium confidence is because the test may over-specify. The output is wrong for the stated purpose (LLMs emitting double-escaped LaTeX).
SCOPE: Fix the 3 tests; fix chat.ts for (a) (the lookbehind must not reject a letter that is itself the formula) and decide on (b). The code edit is a behaviour change, so run it through production-change and review it. Upstream main has identical chat.ts and test, so it has the same failures.

UNIT: user-setting/compilation-templates/edit-next/utils.test.ts (1 test: sortSectionNames)
VERDICT: TEST-DRIFT (upstream, already fixed upstream)
REASON: The test imports `sortSectionNames`, which no longer exists. utils.ts now exports only `resolveAgentsUrl`.
EVIDENCE: Commit 85dfc1baa (2026-10-27) rewrote utils.ts and removed `sortSectionNames`. Parallel commit 5c8fd4d1b (2026-10-27, #21560) added the test. Jest says `TypeError: sortSectionNames is not a function`. Upstream commit 513e2c61b (2026-11-13, #22330) deletes both utils.ts and utils.test.ts; it is in origin/main but not in HEAD.
SCOPE: Delete the stale test, or take 513e2c61b with the next upstream merge. Upstream main no longer has the test.

UNIT: agent/utils/pipeline-connection.test.ts (2 tests: isSingleInstanceOperator leaves multi-instance unchecked; buildPipelineNextOperators always offers Extractor)
VERDICT: TEST-DRIFT (upstream commit)
REASON: Extractor was made single-instance, and the tests still call it multi-instance.
EVIDENCE: Commit 0aa00d0d9 "Limit the pipeline canvas to a maximum of one extractor operator (#20711)" (2026-10-10) moved Extractor into SingleOperators and `TopLevelOperators`. It left a comment that the Go pipeline allows at most one per canvas. The Go validator agrees: internal/ingestion/pipeline/pipeline.go:145-157 and component_params.go:54 ("at most 1 Extractor"). Jest shows `Expected false, Received true` at pipeline-connection.test.ts:101, and `Received ["Parser","Tokenizer","Compiler"]` at :114.
SCOPE: Update the 2 tests to the single-instance rule. Upstream has the same failing tests.

UNIT: utils/__tests__/file-util.test.ts (8 tests, all decodeBlobText)
VERDICT: TEST-DRIFT, with an environment gap as the mechanism (not purely ENV)
REASON: `decodeBlobText` was generalised to `(data: BlobPart)` and wraps its input in `new Blob([data]).arrayBuffer()`. The test was written against the earlier `(blob: Blob)` form and passes a stub object with only `arrayBuffer()`.
EVIDENCE: Parallel upstream commits, neither an ancestor of the other: 14306f42b (EPUB, file-util.ts:93-94 `new Blob([data]).arrayBuffer()`) and eea0f1a29 (the test, same day). Commit 020e07978 had `blob.arrayBuffer()` directly. jsdom 20.0.3 Blob has no arrayBuffer or text (`node -e` with jsdom: undefined; node's own Blob: function). Jest shows `TypeError: (intermediate value).arrayBuffer is not a function` at file-util.ts:94. Polyfilling the Blob alone would not fix the tests: jsdom's Blob would stringify the stub to "[object Object]".
SCOPE: Rewrite the test to pass real bytes (Uint8Array) and add an `arrayBuffer` polyfill to jest-setup.ts (or build the Blob from node:buffer). Upstream has the same failing test.

UNIT: components/__tests__/switch-fom-field.test.tsx (1 test: toggles the switch when the label text is clicked)
VERDICT: TEST-DRIFT (upstream commit)
REASON: A later upstream fix deliberately stopped the label from toggling the Switch.
EVIDENCE: The test is from 928743ff4 (2026-08-21). Commit ac4ae3dd4 "stop the field label from toggling the Switch (#18945)" (2026-08-28, in origin/main) gives `Switch` its own `useId()` id (ui/switch.tsx), so `<label htmlFor=formItemId>` no longer targets it. Jest shows `data-state="unchecked"` where "checked" was expected (test line 45).
SCOPE: Remove or invert that test. The two sibling tests in the file pass.

UNIT: agent/form-sheet/title-input.test.tsx (1 test: renders an edit button ... when editable)
VERDICT: TEST-DRIFT (upstream commit)
REASON: The component now renders `RAGFlowTooltip`, which needs a `TooltipProvider`. The test does not supply one.
EVIDENCE: Commit 51de23d02 (2026-11-05) added `<RAGFlowTooltip tooltip={name}>` in title-input.tsx; it is in origin/main. Jest shows "`Tooltip` must be used within `TooltipProvider`". The read-only test in the same file passes because the read-only branch has no tooltip.
SCOPE: Wrap the render in TooltipProvider; version-dialog's test already does this.

UNIT: agent/version-dialog/index.test.tsx (9 tests)
VERDICT: TEST-DRIFT (upstream commit)
REASON: VersionDialog now calls `useIsPipeline()`, which uses react-router `useSearchParams`. The test's `jest.mock('react-router')` only provides `useParams`.
EVIDENCE: version-dialog/index.tsx:80 `useIsPipeline()` comes from 651833b61 and a625ac1e3 (2026-10-29). The test mock is at index.test.tsx:34-36. Jest shows `useSearchParams is not a function or its return value is not iterable` at use-is-pipeline.ts:5.
SCOPE: Add `useSearchParams` to the react-router mock. Upstream has the same failing test.

UNIT: components/highlight-markdown/__tests__/index.test.tsx (suite fails to run; 0 individual tests counted)
VERDICT: TEST-DRIFT (test is missing a mock; jest has no ESM transform for node_modules)
REASON: highlight-markdown/index.tsx:27 imports `@/constants/markdown-rehype-plugins`, which imports the ESM-only `hast-util-sanitize` 5.0.2. The test (faef22c18, 2026-06-28) mocks only the remark-plugins module.
EVIDENCE: Commit c7f22d49c "sanitize the parsed markdown tree" (2026-08-20) created markdown-rehype-plugins.ts. Jest shows `SyntaxError: Unexpected token 'export'` at hast-util-sanitize/index.js:5. jest.config.ts has no `transformIgnorePatterns`.
SCOPE: Mock the rehype-plugins module in the test, or add an ESM transform for hast-util-sanitize. Upstream has the same failing suite.

UNIT: components/pipeline-operator-tabs/parser-config-validation.test.ts (suite fails to run; 0 individual tests counted)
VERDICT: TEST-DRIFT (a later upstream import chain was added; the test has no mock for it)
REASON: The test imports parser-config-validation.ts -> pages/agent/form/compilation-form -> compilation-template-form-field -> create-compilation-template-group-dialog -> compilation-template-group -> blueprint-section -> markdown-editor -> lexical-editor -> mermaid-transformer -> mermaid-node -> `mermaid` 11.16.1 (an .mjs ESM bundle).
EVIDENCE: Commit 85dfc1baa (2026-10-27) created the last three links (create-compilation-template-group-dialog.tsx, compilation-template-group/index.tsx, blueprint-section.tsx). The test is from a13631519 (2026-10-12), before the chain existed. Jest shows `SyntaxError: Cannot use import statement outside a module` at mermaid.core.mjs:1. The test mocks only `@/routes`.
SCOPE: Mock `mermaid` (or `@/lib/editor/mermaid-node`) in the test, or add it to jest transformIgnorePatterns. Upstream has the same failing suite.

## Summary table

| Suite | Tests | Class | Cause commit | Upstream main same? |
|---|---|---|---|---|
| local-llm-configs | 1 | TEST-DRIFT | cd964dd70 (upstream) | yes |
| source-locate | 1 | TEST-DRIFT | 35cb60104, 629938cc1 (upstream) | yes |
| chat (3 tests) | 3 | TEST-DRIFT (born wrong) | f462a9d85 (upstream) | yes |
| chat (2 tests) | 2 | CODE-DEFECT | f462a9d85 lookbehind; 33d8320ce partial normalisation | yes |
| compilation edit-next/utils | 1 | TEST-DRIFT | 85dfc1baa / 5c8fd4d1b | no: deleted by 513e2c61b (not in HEAD) |
| pipeline-connection | 2 | TEST-DRIFT | 0aa00d0d9 | yes |
| file-util | 8 | TEST-DRIFT (jsdom gap is the mechanism) | 14306f42b vs eea0f1a29 | yes |
| switch-fom-field | 1 | TEST-DRIFT | ac4ae3dd4 | yes |
| title-input | 1 | TEST-DRIFT | 51de23d02 | yes |
| version-dialog | 9 | TEST-DRIFT | 651833b61, a625ac1e3 | yes |
| highlight-markdown | suite | TEST-DRIFT | c7f22d49c | yes |
| parser-config-validation | suite | TEST-DRIFT | 85dfc1baa | yes |

Counts over the 29 failing tests: TEST-DRIFT 27, CODE-DEFECT 2, ENV 0, UNKNOWN 0. The 2 failing-to-run suites have 0 counted tests and are both TEST-DRIFT. Fork-specific: 0.

Caveat: "upstream main has the same failing test" is inferred from `git diff origin/main HEAD` being empty for the source and test files (local origin/main snapshot of 2026-11-13). I did not run Jest against origin/main.

# Round 2: production comparison

Read-only against /home/jo/rf/ragflow_p1 (`git show HEAD:<path>`, `git log`). Nothing was run inside ragflow_p1. Prod "passes" below means by reading its test against its source, not by execution. The one executed check is a node replay of prod's `preprocessLaTeX` against the lab's 5 failing chat inputs (scratchpad/prodchat.js).

Provenance caveat: `git log -S/-G` on prod's HEAD finds no individual commit for the prod test and setup edits, because they sit in the fork-authoritative merge commits 8226e37e9 (v0.27.2 merge, invariant 164) and bab0de076 (v0.27.1 merge). Only the chat.ts source change has a standalone prod commit: 4c682b97c (2026-04-15, "restore frontend test harness", with 06382919c as its counterpart on another branch).

New class FORK-LOST = prod fixed the test or source and the lab took upstream's version.

UNIT: local-llm-configs.test.ts (1 test)
VERDICT: TEST-DRIFT (unchanged). Prod's test and source agree because prod is older than upstream cd964dd70.
REASON: Prod's FunASR `base_url` still has `defaultValue: 'http://localhost:8000/v1'` and prod's test expects it, so prod passes. The 6-line `cmp` difference is only a prettier reflow of an MWS assertion. Lab source is newer by a deliberate upstream change.
EVIDENCE: prod local-llm-configs.ts line 71; lab line 71 is `''`; upstream cd964dd70 (#17596).
SCOPE: update the lab test to `''`. Porting prod's source would revert a deliberate upstream change.

UNIT: source-locate.test.ts (1 test)
VERDICT: TEST-DRIFT (unchanged)
REASON: The test files are identical in prod and lab. Prod's source keeps the old list `['pdf','epub','xlsx','xls']`, so docx is false and prod passes. The lab took upstream 35cb60104 and 629938cc1, which accept every previewable type.
EVIDENCE: prod source-locate.ts has the fork `epub` entry. The lab's `ExceptiveType` contains `epub` too, so the fork behaviour is preserved.
SCOPE: update the lab test. Do not port prod's source; it would revert upstream's newer widening.

UNIT: chat.test.ts (5 tests)
VERDICT: 4 tests FORK-LOST (a source fix), 1 test FORK-LOST (a test edit). This replaces the round 1 split; the "CODE-DEFECT in upstream code" label stays true, but prod already fixed it.
REASON: Prod's chat.ts (4c682b97c) differs from the lab's in three ways.
  (1) The `(?<![a-zA-Z])` lookbehind is removed from both regexes.
  (2) `normalizeEquation` trims the equation only when it contains no backslash.
  (3) The de-escape is generic: `/\\{2,}([\[\]\(\)])/g` -> `\\$1`, instead of the lab's four two-backslash replaces.
EVIDENCE: node replay of prod's code on the lab test inputs gave:
  - PASS for lab tests 64 (`\[ x + y \]` -> `$$x + y$$`), 68 (`\( a \)` -> `$a$`), 92 (`First $$a$$ then $$ b \right] c $$`) and 110 (`\\(x &lt; y\\)` -> `$x < y$`).
  - PASS for the #13134 tests (`\right]` block, `\big)` inline) and the passing double-escaped block test.
  - FAIL for lab test 96: prod gives `$\\Delta = b^2$`, the lab test wants `$\Delta = b^2$`. Prod changed the test to the doubled form: prod chat.test.ts lines 37-41, "Fork: only the delimiters are un-escaped", pinned in 71073b835 (2026-05-09).
  - The lab's 3 "born wrong" tests (64, 68, 92) are exactly what prod's trim rule produces. So they were not wrong against the fork's code; they were wrong against upstream's.
  - Prod passes its own version of this suite by reading it: its chat.ts equals what its test expects.
SCOPE (port): in lab chat.ts, remove the two lookbehinds (lines 132-133), add `normalizeEquation` and use it at lines 147 and 152. This fixes tests 64, 68, 92 and 110. The generic `\\{2,}` de-escape is optional (no failing test needs it).
Revert check: removing the lookbehind does not revert the #13134 protection. A delimiter needs a literal backslash before the bracket, and `\right]` / `\big)` have a letter there, so the regex never matches them; the replay above shows both pins still pass. Upstream did not re-add the lookbehind later: its only later regex change was 00e03a194 (#14531, 2026-04-30), which made the capture lazy `*?` and kept the lookbehind. The lazy capture is already in both prod and lab, so this port does not undo it.
Test 96: the lab test and prod's test disagree on intent. Either update the lab test to prod's doubled form (matches current code, but pins output that KaTeX renders as a line break plus "Delta"), or also un-double commands inside the formula (a behaviour change to review). I recommend the first for RC-192 and logging the second separately. `normalizeEquation` is a fork behaviour change, so it goes through production-change with review.

UNIT: compilation-templates/edit-next/utils.test.ts (1 test)
VERDICT: TEST-DRIFT (unchanged). The file is absent in prod.
EVIDENCE: upstream 85dfc1baa removed `sortSectionNames`; upstream 513e2c61b deletes the test and is not yet in the lab.
SCOPE: delete the test.

UNIT: pipeline-connection.test.ts (2 tests)
VERDICT: TEST-DRIFT (unchanged). The source and the test are absent in prod, so there is nothing to port.
SCOPE: update the test to upstream 0aa00d0d9 behaviour.

UNIT: file-util.test.ts (8 tests)
VERDICT: FORK-LOST (reclassified from TEST-DRIFT)
REASON: Prod's file-util.ts is the same code (comment differences only). Prod's test builds a real `new Blob([bytes])` and prod's jest-setup.ts polyfills the missing `Blob.prototype.arrayBuffer`. The lab has neither.
EVIDENCE: prod test header "decodeBlobText now wraps its input in `new Blob([data])` ... Use a real Blob; jest-setup.ts polyfills jsdom's missing `Blob.prototype.arrayBuffer`". The polyfill reads through `FileReader.readAsArrayBuffer`. The lab uses jsdom 20.0.3, which has no Blob.arrayBuffer.
SCOPE: port two hunks together: the test's `blobOf` (plus header comment) and the jest-setup.ts Blob polyfill. Either hunk alone leaves the 8 tests failing. Not executed here.

UNIT: switch-fom-field.test.tsx (1 test)
VERDICT: TEST-DRIFT (stays). Not FORK-LOST.
REASON: The test files differ only in the import path (`switch-fom-field` vs `switch-form-field`; upstream 8968f94bd renamed the source). Prod's ui/switch.tsx has no `useId()`, so the label still toggles the switch and prod passes. Upstream ac4ae3dd4 (#18945) deliberately removed that behaviour, and the lab has it.
SCOPE: update or remove the lab test. Do not port prod's switch.tsx, which would revert a deliberate newer upstream change.

UNIT: title-input.test.tsx (1 test)
VERDICT: TEST-DRIFT (unchanged). Test and tooltip code are absent in prod (0 `Tooltip` matches in prod's title-input.tsx).
SCOPE: wrap the render in TooltipProvider.

UNIT: version-dialog/index.test.tsx (9 tests)
VERDICT: TEST-DRIFT (unchanged). Test and `useIsPipeline` are absent in prod.
SCOPE: add `useSearchParams` to the react-router mock.

UNIT: highlight-markdown/__tests__/index.test.tsx (suite fails to run)
VERDICT: FORK-LOST (reclassified from TEST-DRIFT)
REASON: Prod's test (bab0de076) has an extra 3-line mock: `jest.mock('@/constants/markdown-rehype-plugins', () => ({ MarkdownRehypePlugins: [] }))`. It stops the real module, and so `hast-util-sanitize` (ESM-only), from loading. Both prod and lab source import `RehypeSanitizeAssistantMarkdown` from that module, so the mock's export name differs from the real one; it still works because react-markdown is mocked.
SCOPE: port the 3-line mock hunk (preferably naming the real export). Prod passes by reading.

UNIT: parser-config-validation.test.ts (suite fails to run)
VERDICT: TEST-DRIFT (unchanged). Absent in prod; the mermaid import chain comes from upstream 85dfc1baa.
SCOPE: mock `mermaid` in the test (or add it to `transformIgnorePatterns`).

## jest-setup.ts / jest.config.ts: prod vs lab

Prod jest-setup.ts has, and the lab lacks:
1. An unconditional `Object.assign(globalThis, {TextDecoder, TextEncoder, ReadableStream, TransformStream, WritableStream})`; the lab only assigns TextEncoder/TextDecoder and TransformStream when undefined. This fixes no failing test.
2. The `Blob.prototype.arrayBuffer` polyfill via FileReader. Fixes the 8 file-util tests, but only together with prod's real-Blob test hunk.
3. node-fetch globals (`fetch`, `Headers`, `Request`, `Response`). Fixes none of the 29 (node-fetch is installed in the lab). The lab instead maps `@/routes` to a mock.
4. `window.matchMedia`, `window.scrollTo` and `window.CSS.supports` stubs. Fixes none of the 29.

Prod jest.config.ts has nothing the lab lacks. The only difference is mapper order (prod puts the css and image stubs after the `@/` alias); the lab has the correct order plus a `@/routes` mock. Neither config has `transformIgnorePatterns`, so neither can load ESM-only modules. Prod's esbuild transformer lives at web/test/esbuild-jest-transformer.cjs in prod; the lab uses web/jest-esbuild-transformer.cjs, which prod also keeps.

## Revised counts (29 failing tests; the 2 failing-to-run suites are separate)

| Suite | Tests | Class | Fix direction |
|---|---|---|---|
| local-llm-configs | 1 | TEST-DRIFT | update test (upstream newer) |
| source-locate | 1 | TEST-DRIFT | update test (upstream newer) |
| chat | 4 (64, 68, 92, 110) | FORK-LOST | port prod chat.ts: remove lookbehind, add `normalizeEquation` |
| chat | 1 (96) | FORK-LOST (test) | update test to prod's doubled form, or log a separate behaviour fix |
| compilation edit-next/utils | 1 | TEST-DRIFT | delete test |
| pipeline-connection | 2 | TEST-DRIFT | update tests |
| file-util | 8 | FORK-LOST | port prod test `blobOf` + jest-setup Blob polyfill |
| switch-fom-field | 1 | TEST-DRIFT | update or remove test |
| title-input | 1 | TEST-DRIFT | add TooltipProvider |
| version-dialog | 9 | TEST-DRIFT | extend router mock |
| highlight-markdown | suite | FORK-LOST | port 3-line rehype-plugins mock |
| parser-config-validation | suite | TEST-DRIFT | mock mermaid |

Test counts: FORK-LOST 13 (chat 5 + file-util 8), TEST-DRIFT 16 (1+1+1+2+1+1+9 = 16), CODE-DEFECT 0, ENV 0. The 2 failing-to-run suites are one FORK-LOST and one TEST-DRIFT. Total tests 13 + 16 = 29.
