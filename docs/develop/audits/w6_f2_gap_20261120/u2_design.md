# W6 f2 U2 design: lab web text fixes and the assistant-markdown sanitizer pin (2026-11-20)

Lab web only (`web/src`). No Go, no sidecar, no production change. Units: `enumeration.md` G2, G4 tooltip, G8; U1 F1
(`u1_browser/README.md`); the per-renderer sanitizer pin the operator asked for on 2026-11-20 ("do best practices
on the sanitizer check"). The enumeration's own Grok review runs in parallel; a finding there that touches U2 is folded
in before code.

## Hard facts (verified this session)

- Branch `spike/go-qdrant-rc1`; work in worktree `/home/jo/rf/ragflow_go-u2text` (branch `lab/w6f2-u2`). Jest needs the
  complete install `/home/jo/rf/ragflow-go-lab/web/deps-dd5208c0/node_modules` (lockfile md5 check first); oxfmt, not
  prettier; tsc baseline 61. react-markdown and the rehype plugins are ESM-only: every Jest suite mocks them, so the
  real sanitizer never runs in Jest. Its behaviour is pinned by `audits/rc192_web_jest_20261118/pipeline_replay.mjs`
  (and the RC-226 copy).
- Prod reference (read-only): `ragflow_p1/web/src/locales/en.ts:685-700`, `zh.ts:629-643` (13 OCR keys; zh
  `ocrLanguageModeTip` is the Grok-revised value from fork `10bd7a216`); `knowledgeDetails.chunkMethod` en `:529`
  `'Chunking method'`, zh `:469` `'切片方法'`.

## Changes

1. **RC-228 (G2).** Add the 13 `knowledgeConfiguration.ocr*` keys to lab en and zh with prod's values verbatim.
   `ocr-options-form-field.tsx` keeps its string defaults (harmless once the keys exist).
2. **F1.** Add `knowledgeDetails.chunkMethod` to lab en and zh with prod's values.
3. **G8.** Delete `EnableAutoGenerateItem` (`fork-profile/configuration/common-item.tsx:1658`, no JSX call site,
   codegraph callers 0). In `artifact-enrichment-toggle.test.ts` the two slices end at
   `indexOf('export function EnableAutoGenerateItem')` (`:44`, `:78`). The toggle slice (`:44`) now ends at
   `'export function HeadingPrefixToggle'` (its own next export, `:1496`): today it also spans `HeadingPrefixToggle`'s
   switch (`:1520`), so its `checked={!!field.value}` assertion does not isolate the toggle. The VLM slice (`:78`)
   ends at `'export function ImageContextWindow'` (`:1694`). Both slices assert their start and end index is `>= 0`
   before slicing (an `indexOf` of -1 makes `slice(start, -1)` run to the end and the `toContain`s keep passing).
   Drop the `NOT_RENDERED` entry and the set itself if it is empty.
4. **G4 tooltip.** In the visual-graph `FormLabel` tooltip (`common-item.tsx:500`), remove "— use Build now
   (retroactive, no re-ingest needed)". The lab has no index route; the run-refusal note (`en.ts:801`) already says so.
5. **Locale pin (RC-225/227/228 + F1).** `setting/fork-profile/__tests__/locale-keys.test.ts`:
   - scan recursively: `setting/fork-profile/**` and `dataset/dataset/fork-profile/**`, excluding `__tests__` and
     `*.test.*` (today it reads only the top level of `configuration/` and `components/`);
   - drop the string-default skip; the checker fixture "missing key with a string default" then expects 1, not 0;
   - **en is required for every scanned key** (the raw-key class: i18n `fallbackLng` is en, `web/.env`
     `VITE_DEFAULT_LANGUAGE_CODE=en`, so a zh gap shows English, never a raw key);
   - **zh is a ratchet**: the set of scanned keys missing in zh must equal a recorded list exactly, so a new gap and a
     fixed gap both fail until the list is updated. The scan (recursive, no skip) finds 83 zh gaps; G8 removes
     `enableAutoGenerateTip` and this unit ports the 24 that prod has (13 OCR, `chunkMethod`, 10 `graphRag*`; prod
     values verbatim, `zh_port` list in the record), so the recorded list has **58** keys. They are missing in prod zh
     too: a new Low register entry (prod + lab, untranslated zh labels in the fork dataset forms), together with the
     template-literal `knowledgeConfiguration.parserLabel.*` labels (`chunk-methods.ts:38`), absent in lab and prod zh
     and invisible to the single-quote matcher;
   - keep the existing per-scope resolver otherwise (`useTranslation()` callers pass full keys; verified by review).
   Before the locale lines, en must fail on exactly the 13 OCR keys and `knowledgeDetails.chunkMethod` (after G8).
6. **Sanitizer pin (new; mirrors prod gate block 248, but as a wiring test instead of an occurrence count).**
   Contract per assistant renderer and per plugin-list branch: the **exact** list (an index-only check misses a plugin
   inserted after the sanitizer, the case `markdown-rehype-plugins.ts:64-65` warns about): highlight
   `[raw, sanitizer, katex]`; math on `[raw, sanitizer, wrapReference, katex]`; math off `[raw, sanitizer,
   wrapReference]`; and `urlTransform === assistantUrlTransform`. Each test's `@/constants/markdown-rehype-plugins`
   mock exports a distinct `assistantUrlTransform: jest.fn()`; the current four mocks omit it, so an identity check
   compares `undefined` with `undefined`. The shared helper `web/src/test-utils/assistant-markdown-contract.ts`
   (outside `__tests__`) first asserts `rehypeRaw`, the sanitizer and `assistantUrlTransform` are defined, then
   compares. The react-markdown mocks record `rehypePlugins` and `urlTransform`. If next-search cannot render under
   mocks, its source pin matches the exact array text and `urlTransform={assistantUrlTransform}`.

   | Renderer | Branches (cells) | Test file |
   |---|---|---|
   | `components/highlight-markdown` | one list | existing; add urlTransform |
   | `components/markdown-content` | `disableMath` false / true | existing |
   | `components/next-markdown-content` | `disableMath` false / true | existing |
   | `components/floating-chat-widget-markdown.tsx` | one list | existing |
   | `pages/next-search/markdown-content` | one list | new `__tests__/index.test.tsx` |

   Census (exact module specifiers `from 'rehype-raw'` / `from 'react-markdown'`, not substrings: the constants file
   mentions `rehype-raw` in comments and `@uiw/react-markdown-preview` contains the letters): the set of non-test
   `web/src/**/*.{ts,tsx}` files importing `rehype-raw` must equal the five renderers. This also catches a helper that
   imports `rehype-raw` for a renderer. Today `pages/skills/components/markdown-viewer.tsx` and
   `components/document-preview/md/index.tsx` use react-markdown without `rehype-raw` (react-markdown does not render
   raw HTML without it).

## Verification

- Jest: the touched suites, then `fork-profile`, `locales`, `components`, `next-search`; full suite before merge.
- Mutants (each must fail a pin, then revert): per renderer, remove the sanitizer; swap it after the next plugin; insert
  an extra plugin after it; drop `urlTransform`; omit `assistantUrlTransform` from one mock. Also: remove one zh OCR
  key (ratchet); remove `knowledgeDetails.chunkMethod` from en; restore the string-default skip; add `rehype-raw` to
  `markdown-viewer.tsx`; restore the old `EnableAutoGenerateItem` end marker after the deletion; remove
  `checked={!!field.value}` from `ArtifactEnrichmentToggle` only.
- oxfmt `--check` on touched files; `tsc --noEmit` = baseline (61) with no error in touched files; `npm run lint` on
  touched files.
- Deploy: `vite build` (deps-dd5208c0) to `dist-<merge>`, re-point `current` (rollback `dist-8c871ebcb`), recreate
  `ragflow-go-web`; `/` 200, API 200, missing asset 404; bundle grep for `Chunking method` and `ocrModeInherit`;
  rerun `u1_browser/smoke_f2.py` for the dialog title (screenshot), deleting its throwaway.

## Failure states

- An enumeration Grok finding changes a U2 item: fold it in before code.
- The wider locale scan finds keys that prod also lacks: register entry, fixed here with a stated value.
- The next-search renderer cannot be rendered under mocks without large stubbing: fall back to a source-level
  assertion for that one file and record it.

## Out of scope

RC-229 (srcset, register, Low); the real-sanitizer behaviour (pipeline replay); G3/U3; G9.

Review: Grok, TIER regular (lab-web text and tests), design then diff.

Design review r1 (Grok `grok-4.7`, read-only, `review_grok_u2_design_r1.out`; two earlier attempts ended on denied
commands): SHIP WITH FIXES. Five FIX findings verified and applied above: exact plugin lists and defined-mock checks
(sanitizer), exact-specifier census over `rehype-raw` importers, ratchet count 58 plus `parserLabel` and the
string-default fixture (locale), the toggle-slice end and `>= 0` guards (G8), and the mutant list. G4 confirmed.
