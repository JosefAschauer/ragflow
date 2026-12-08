# U2 layer 7 (web) report (implementer, 2026-12-08; condensed by the lead from the agent's reply)

**Result:** all 23 `web/` paths are resolved and staged, and `git rerere` recorded 21 resolutions. Nothing was
stopped. The lead's U2 DONE check is in `report_u2_done.md`.

## Resolutions
- **Rename cluster:**
  - `compilation-template-group/utils.test.ts` and `settings-form-container.tsx`: take-tag + `git add`. The tag test
    holds the RC-192 `sortSectionNames` test byte for byte.
  - `edit-next/utils.test.ts`: `git rm`.
- `web/AGENTS.md`: the lab bullet plus the tag's bullets.
- `model-tree-select.tsx`: `vision_retrieval_id`, `scoring_id`, `img2txt_id: ['vlm']` (DV).
- `markdown-remark-plugins.ts`: L75 order, with `remarkDisplayMath`.
- `use-llm-request.tsx`: import unions.
- **`interfaces/database/dataset.ts`:** new lab type
  `ForkParserConfig extends Parserconfig { graphrag?; raptor? }` for `fork_parser_config`. The shared `Parserconfig`
  is upstream's (§3 G4).
- **Take-tag:** `pipeline-connection.test.ts`, `use-manage-values-modal.test.ts`, `document-viewer/index.tsx` (no
  `previewHtmlFile`). Outside the hunk, the in-place HTML condition is `HtmlExtensions.includes(ext.toLowerCase())`,
  so RC-203 stays case-insensitive.
- **Keep-lab:** `source-locate.test.ts`.
- `version-history/index.test.tsx`: the tag describe, plus the lab's RC-192 delete-text pin rewritten on the tag
  harness.
- `change-parser-dialog.tsx`: the fork `ChunkMethodDialog` is wrapped in `ModelResourceAccessUserIdContext`, as the
  upstream branch is.
- **`dataset-action-cell.tsx`:** the enrichment override is a **dropdown item** (`document-enrichment-override`, after
  Download).
- `dataset-table.tsx`, `use-dataset-table-columns.tsx`: lab enrichment hooks + the tag's `useShowLog`/`ParseCell`.
- `parsing-status-cell.tsx`: the tag's `documentEditButtonDisabled` guard with the lab's `DocumentIngestOption`.
  `ArtifactGroupingMark` and `enable_vision_rag` are re-seated in `ParseCell`.
- `parsing-status-cell.test.tsx`: P12/P13 render `ParseCell`.
- `use-change-document-parser.ts`: the pipeline branch sends `parserConfigDefaults`; the fork branch does not.
- `apply-parser-config-dialog.tsx`: `mutateAsync(parserConfigDefaults)` + the lab's skipped-count message.
- `dataset/setting/index.tsx`: the lab's `settingPageOf` switch. The fork page is wrapped in the tenant/user
  contexts. `UpstreamDatasetSetting` is the tag's provider wrapper.
- **`package-lock.json`:**
  - The `package.json` audit found no orphans. The 5 lab devDeps serve `jest-esbuild-transformer.cjs`, `esbuild-jest`
    is gone, and the tag-added deps are used.
  - The tag's lock was taken, then `npm install --package-lock-only` ran (exit 0, no network issue). Result: 273
    entries removed, 0 added, 0 version changes.
  - Of the 273, 126 are drift already in the tag's own lock (a control run on the pure tag reproduces them). The
    other 147 are the `esbuild-jest` subtree.

**Edits outside the paths (D3b):**
- `web/src/components/excel-to-html-form-field.tsx` is restored from HEAD; its 2 lab importers are unchanged.
- In 18 locales, the 5 `taskPageSize*`/`html4excel*` keys are restored with HEAD's text. A script compared them with
  HEAD: 0 mismatches.

## Unruled decisions: lead-accepted 2026-12-08
- **H-a:** the component stays in `components/`.
- **H-b:** the `ForkParserConfig` members are optional.
- **H-c:** the enrichment item opens its dialog from its callback.
- **H-d:** the enabled-wait in the version-history pin.
- **H-e:** `record.id` instead of `record?.id`.

## Res corrections
- The lock regeneration removed 273 entries, not ~147: the tag's own lock carries the drift.
- There are 18 locale files plus `config.ts`, not 20.

## U3 items (web)
- **Tests to rewrite:**
  - `document-dialogs.test.tsx:370,426,453,478,506,522`: open the action menu first (C28). Add an enrichment case to
    `dataset-action-cell.test.tsx`.
  - `document-viewer/index.test.tsx`: drop the `previewHtmlFile` mock and test `HtmlPreviewer` for html, htm and HTM,
    and its absence for pdf.
  - `chat-settings-save.test.tsx:48`: `total_datasets` becomes `total`.
- **C28 DV literals:**
  - `use-llm-request.tsx` ~`:935`;
  - `vision-chat-retrieval-settings.tsx:169`;
  - `chat-llm-setting-schema.ts:89-90`, and their tests.
- **Types (C44):** tsc may need `html4excel`/`task_page_size` on `IParserConfig`, the request types and
  `parser-config-utils.ts`.
- **Processing guard:** the fork `ChunkMethodDialog` has no `saveDisabled`/`readOnly`. This is consistent with §8 U1
  (the guard is not extended).
- **Re-run:** the G9 P12/P13 mutants on `ParseCell`, and the L75 remark pins.
- **Format:** run oxfmt; the files are not formatted yet.
- **Cache keys:** `useFetchKnowledgeBaseConfiguration` and `useFetchDatasetPipelineConfiguration` (C29 dataset-detail
  keys).
