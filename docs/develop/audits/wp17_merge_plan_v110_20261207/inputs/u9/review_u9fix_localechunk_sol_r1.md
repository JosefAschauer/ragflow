# Review: U9 fix f9fbdd6782 (lab locale file out of the locales chunk rule), sol r1

Reviewer: codex gpt-6.2-sol (profile: default; binary 0.177.0), findings verified in-model against the worktree. Codex left the tree clean (git status: only untracked .codegraph/ .serena/).

Scope: `git -C /home/jo/rf/ragflow_go-u9 show f9fbdd6782` (2 files). Status: complete.

## Impact checked
- PipelinePreviewTranslations: `codegraph callers` (index predates the move, still lists old path) -> one importer, web/src/locales/config.ts:1; ee-stub twin web/src/ee-stub/locales/pipeline-preview.ts has no callers.
- grep (literals) over web/src, jest.config, docs: only config.ts imports the module; pages/agent/pipeline-preview-lab(.tsx) hits are the component, unrelated; jest moduleNameMapper has no entry for either path.
- Stale literal: docs/develop/go_lab_rebase_prompt.md:5145 still names `locales/pipeline-preview-lab.ts`.

## Findings (incremental)

### F1
- UNIT: rebase guide inventory (docs)
- VERDICT: Low, VERIFIED (Codex and reviewer)
- REASON: the U9 lab-file inventory still names the removed path `locales/pipeline-preview-lab.ts`; a maintainer replaying U9 from the guide can recreate the file under src/locales/ and the startup crash. The guide also does not record why the file must stay outside src/locales/ (manualChunks rule), which is the binding constraint for any future lab locale file.
- EVIDENCE: docs/develop/go_lab_rebase_prompt.md:5145 (worktree), `grep -rln "locales/pipeline-preview-lab\.ts" docs` -> go_lab_rebase_prompt.md plus dated audit inputs (design_u9.md, res/u9w_*.txt: records, leave as is). Line 5148 "One-line import swaps: ... locales/config.ts:1" stays true; line 5151 test path stays valid.
- SCOPE: docs/develop/go_lab_rebase_prompt.md lines 5145-5148 only (new path `pages/agent/pipeline-preview-locale-lab.ts` + one clause on the manualChunks constraint), same commit per the rebase-doc rule.

## Answers
1. Escape: certain. `/home/.../web/src/pages/agent/pipeline-preview-locale-lab.ts` does not contain `src/locales/` (vite.config.ts:167), so the regex at :168 is never evaluated; Codex executed the callback: old path -> `locale-pipeline-preview-lab`, new path -> undefined. Placement: Rollup folds non-manual dependencies into the manual chunk that imports them, so with config.ts as the sole importer the module lands in locale-config (as constants/common already does), no separate chunk, no cycle. No pages/agent manual chunk exists (no rule for src/pages), so a route chunk cannot become a manual-chunk owner of it; if a lazy route later imports it too, the static dependency of locale-config still keeps it reachable from the entry without a back-edge. Bundle-level confirmation is the separate vite build + page-load gate (not observed by this review).
2. No other importer, re-export or moduleNameMapper entry: config.ts:1 is the only importer (codegraph callers; grep web/src). jest resolves the new path through the generic `@/` mapper (jest.config.ts ~:23); `src/locales/pipeline-preview-lab.test.ts` imports `./config` and still pins the merge. The `pages/agent/pipeline-preview-lab` hits (index.tsx:1, two __tests__) are the component .tsx, unaffected. Only the doc reference in F1 is stale.
3. No materially cheaper fix missed. Options considered: (a) `src/locales/lab/pipeline-preview.ts` also escapes (regex `[^/]+` forbids a subdirectory) and keeps locale files together; equivalent robustness, a matter of placement, not a defect. (b) Codex: keep the old path and replace the `LanguageAbbreviation.*` computed keys with string literals, removing the import that closes the cycle; one file, but drops the enum link (a typo'd key is silently ignored) and still leaves a tiny standalone chunk; not preferable. The chosen rename is adequate.

## Verified clean
- Rename is 94% similarity with only the comment added; exported symbol and contents unchanged.
- ee-stub files and vite.config.ts untouched by the commit.
- `git diff --check` clean (Codex).

## Tests touched
None. Gates reported by the invoker (jest baseline-equal, tsc set identical, oxfmt/oxlint 0) were not re-run here.

## Verdict
SHIP WITH FIXES: fix F1 (doc path + constraint note); ship only once the separate vite build + page-load gate shows the login form rendering with no page error.
