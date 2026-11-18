# RC-192: the 11 failing web Jest suites (lab) — classification and units

Inputs:
- `triage.md`: round 1, and round 2, the production comparison, which supersedes round 1's classes.
- `review_triage_sol.md`: sol, PASS WITH FIXES, folded below.
- Baseline: `jest_before_summary.txt` (node 24.22.1, jest 29.7.0, jsdom 20.0.3); 11 suites and 29 tests fail.

## Classification (after review)

- The environment hypothesis in the register is refuted: 0 failures are ENV.
- **FORK-LOST, 13 tests and 1 suite that fails to run.** ragflow_p1 fixed these and the lab carries upstream's
  version:
  - `utils/chat.ts` `preprocessLaTeX`: 5 chat tests. Fork commit `4c682b97c`.
  - `file-util` test and `jest-setup.ts` Blob polyfill: 8 tests.
  - `highlight-markdown`: production keeps the `DOMPurify.sanitize` pass after `preprocessLaTeX`. Fork-authoritative
    restore on top of upstream #16449 (`ca17808f1`). The lab's file lost it. Its test's XSS assertions need the
    pass; review F1.
- **TEST-DRIFT, 16 tests and 1 suite that fails to run.** Each is a deliberate, newer upstream change, or a test
  production lacks, so the lab test follows upstream:
  - local-llm-configs, source-locate, edit-next/utils, pipeline-connection, switch-fom-field;
  - title-input, version-dialog, parser-config-validation.

## Checks done before the units (2026-11-18)

- **DOMPurify history.** `git log -S 'DOMPurify.sanitize'` on the lab's highlight-markdown shows only `ca17808f1`
  (upstream #16449) and `faef22c18`. The ledger and the rebase prompt record no decision to drop it.
  - `dompurify` is still a lab dependency (`web/package.json`), so the lockfile does not change.
- **DOMPurify sibling sweep.** Files where ragflow_p1 sanitizes with DOMPurify and the lab does not:
  - `doc-preview.tsx` and `excel-preview.tsx`: in the lab they have no `dangerouslySetInnerHTML` sink (upstream
    rewrote them);
  - `citation-popover-content.tsx` and `set-meta-dialog.tsx`: absent in the lab.
  - So highlight-markdown is the only lost pass at a live sink.
- **Upstream #21055.** `fede45199` changed only `decodeAngleBracketEntities` in `chat.ts`. Porting the
  `preprocessLaTeX` hunks reverts nothing.

## Units (disjoint files, can run in parallel)

### Unit A — tests and `jest-setup.ts` only (TEST-DRIFT and the file-util port)

- local-llm-configs: expect the empty FunASR default (upstream `cd964dd70`).
- source-locate (F6): pin docx true, epub true, html false, and an unsupported extension false. Do not pin `htm`;
  the asymmetry is RC-203.
- edit-next/utils: upstream `513e2c61b` moved the test unchanged to
  `components/compilation-template-group/utils.test.ts`, beside `sortSectionNames`. The original plan said "delete",
  which was wrong (sol unit A r1, F1). Unit A deletes the stale file and adds the moved test from `513e2c61b`.
- pipeline-connection (F5): in the old `utils/pipeline-connection.test.ts`, delete the stale Extractor assertion and
  test. Keep Agent multi-instance. `utils/__tests__/pipeline-connection.test.ts` already pins single-instance.
- switch-fom-field (F7): invert the test, so a label click does not toggle (upstream `ac4ae3dd4`). Do not pin the
  accessible name; that is RC-204.
- title-input: wrap the render in `TooltipProvider`.
- version-dialog (F9): mock `useSearchParams`. Add one pin for the pipeline branch (`category=DataflowCanvas` →
  `deleteConfirmContent`).
- parser-config-validation (F8): `jest.mock('mermaid')`. A `transformIgnorePatterns` change alone does not work,
  because `.mjs` falls outside the transform pattern.
- file-util (F10): port production's test, which builds a real `Blob`, and the `Blob.prototype.arrayBuffer` polyfill
  to `jest-setup.ts`.
- Exit: every one of these suites is green. A second-layer failure behind the first error is re-triaged, not
  weakened.

### Unit B — `utils/chat.ts` `preprocessLaTeX` back to the fork behaviour (behaviour change)

- Port production's hunks only:
  - the generic de-escape `/\\{2,}([\[\]\(\)])/g` (F2, required);
  - no `(?<![a-zA-Z])` lookbehind;
  - `normalizeEquation`, which trims only equations without a backslash.
- Rewrite the stale comment (F3): it is lazy matching, not greedy, and the lookbehind is gone.
- Render callers, 5 (impact):
  - `markdown-content/index.tsx:170`
  - `next-markdown-content/index.tsx:245`
  - `floating-chat-widget-markdown.tsx:94`
  - `highlight-markdown/index.tsx:50`
  - `pages/next-search/markdown-content/index.tsx:106`
- Stated consequence: markdown-escaped prose such as `\(note\)` becomes math, as in production.
- Pins, one per input shape (F3), each killed by a mutant:
  - inline and block formulas ending in a letter;
  - a formula ending in a command (`\alpha`);
  - trimming without a backslash, and a padded formula with a backslash (stays padded);
  - 3 and 4 backslashes before a delimiter, inline and block;
  - `\right]` and `\big)` (#13134);
  - multiple equations.
- Test 96 moves to production's doubled form, with a comment citing RC-201 (F4).
- Do not port production's duplicate `utils/tests/chat.test.ts`.

### Unit C — highlight-markdown DOMPurify pass back (security behaviour, fork parity)

- Restore production's `DOMPurify.sanitize` after `preprocessLaTeX`, keeping the rehype tree sanitizer.
- Port production's test mock, naming the real export `RehypeSanitizeAssistantMarkdown`. Do not weaken the
  assertions.
- Mutant: remove the pass, and the XSS pins must fail.

### Unit C amendment (2026-11-18, after implementation): no string pass

- The restore was implemented (`lab/rc192-c-dompurify`, `99a820c82`) and then not taken. A DOMPurify string pass
  strips HTML inside code fences: the embed dialog's `<iframe>` snippet comes out as an empty fence (RC-205,
  production).
- Executing the real lab pipeline without the pass (`pipeline_replay.mjs` and `.out`) leaves 0 surviving payloads.
- Production's restore (2026-07-27) predates upstream's tree sanitizer (`c7f22d49c`, 2026-08-20).
- Unit C is now test and comment only, in `c2c9d0151`. Pins: rehype plugin order (raw, then the allow-list, then
  KaTeX); HTML in code reaches the parser unchanged; entities are decoded before parsing.
- Four mutants killed: allow-list removed, allow-list before raw, DOMPurify pass re-added, `preprocessLaTeX` dropped.
- This deviation from production is recorded in rebase prompt L68. `99a820c82` stays as the reversible alternative.

## Register entries (2026-11-18)

- RC-192: text corrected.
- RC-201: inner double escapes in LaTeX; production and lab.
- RC-202: the lab highlight-markdown lost the DOMPurify pass; fixed by unit C.
- RC-203: `htm`/`html` in `supportsSourceLocate`; suspected, upstream.
- RC-204: the Switch `useId` overrides `FormLabel htmlFor`; suspected, upstream.

## Final gate

One full Jest run on the merged tree with 0 failures, recorded in `jest_after_summary.txt`.
