# W6 f2 U2 record: lab web text fixes and the assistant-markdown sanitizer pin (2026-11-20)

Design `u2_design.md` (Grok design review r1 SHIP WITH FIXES, applied). Branch `lab/w6f2-u2` (worktree
`/home/jo/rf/ragflow_go-u2text`), one commit `4b37234dd`, merged into `spike/go-qdrant-rc1` as `8a3b1fb93`.
Deployed to the lab web as `dist-8a3b1fb93`.

## Changes

- RC-228 (lab): the 13 `knowledgeConfiguration.ocr*` keys in en and zh, with prod's values (the zh
  `ocrLanguageModeTip` is the version revised in fork `10bd7a216`).
- U1 F1: `knowledgeDetails.chunkMethod` in en (`Chunking method`) and zh (`切片方法`).
- 10 `graphRag*` zh values that prod has and the lab had lost. All 24 zh values were compared byte for byte with prod:
  0 differences (`u2_zh_port.txt`).
- G8: `EnableAutoGenerateItem` deleted (it was never rendered). The artifact-enrichment source slices now end at their
  own next export: the toggle slice at `HeadingPrefixToggle`, the VLM slice at `ImageContextWindow`. They go through
  `exportBlock`, which throws when a marker is missing or the markers are out of order.
- G4: the visual-graph tooltip no longer says "use Build now".
- Locale pin (`setting/fork-profile/__tests__/locale-keys.test.ts`):
  - scans both fork trees recursively;
  - en is required for every key, with no string-default skip;
  - zh is checked against a ratchet: the 58 keys missing from zh must match the recorded list exactly (RC-231).
- Sanitizer wiring pin:
  - `src/test-utils/assistant-markdown-contract.ts` (`expectAssistantMarkdownWiring`, `LOCAL_PLUGIN`) checks the exact
    rehype plugin list and that `assistantUrlTransform` is passed, on all five assistant renderers and on both
    `disableMath` branches;
  - every mock now exports a distinct `assistantUrlTransform`;
  - `pages/next-search/markdown-content` gets its first test;
  - a census (`constants/__tests__/assistant-markdown-renderers.test.ts`) requires the set of `rehype-raw` importers
    to be exactly the five pinned renderers.
  - This mirrors prod's gate block 248 as a wiring test instead of an occurrence count. The real sanitizer's behaviour
    is still pinned by the pipeline replay, because Jest cannot run ESM rehype.

## Gates

- Baseline before the change: the touched suites passed 25/25 (200 tests).
- Mutants (`u2_mutants.py`, `u2_mutants.out`): 15/15 killed, and the tree was restored clean after the run:
  - per renderer: sanitizer removed, swapped, an extra plugin inserted, `urlTransform` dropped;
  - a mock that omits `assistantUrlTransform`;
  - census: `markdown-viewer.tsx` given a `rehype-raw` import;
  - locale: one zh OCR key removed, en `chunkMethod` removed, the string-default skip restored;
  - G8: the old end marker restored, and the toggle's `checked={!!field.value}` removed.
- Full Jest: 226/226 suites, 1752 tests. tsc: 61 errors, equal to the baseline, none in touched files. oxfmt and
  oxlint clean on the touched files.
- Review: Grok `grok-4.7` read-only (`review_grok_u2_diff_r1.out`): SHIP, notes only. Grok was the reviewer while Codex
  was out; work reviewed in that window stays valid (operator, 2026-11-20).

## Deploy (lab web)

- `vite build` with deps-dd5208c0, output `/home/jo/rf/ragflow-go-lab/web/dist-8a3b1fb93`.
- `current` re-pointed to the new bundle (rollback target `dist-8c871ebcb`); `ragflow-go-web-web-1` recreated
  (compose project `ragflow-go-web`).
- `/` 200, `/api/v1/system/version` 200, a missing asset 404, nginx log 0 errors. The served en locale chunk carries
  `chunkMethod:"Chunking method"` and `ocrModeInherit:"Use dataset setting"`; the zh chunk carries
  `chunkMethod:"切片方法"`. No `use Build now` remains in the bundle.
- Browser (`u1_browser/smoke_f2.py run u2_smoke`): create, settings save and document dialog save all PASS. The
  dialog title reads "Chunking method" (`u2_smoke/3_chunk_method_dialog.png`). Throwaway deleted, 0 rows left
  (`u2_smoke/after_delete.txt`).

## Not verified

- The zh rendering in a browser: the smoke runs in en.
- The real sanitizer under Jest: by design; the pipeline replay covers it.
