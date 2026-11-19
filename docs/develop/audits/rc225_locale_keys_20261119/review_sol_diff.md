# RC-225 diff review (f0e18f02f) — codex gpt-6.1-sol, profile default

## Impact checked
- chunkMethodTip: ChunkMethodItem, configuration/common-item.tsx:102; rendered by fork-profile/index.tsx:159 and fork-dataset-creating-form.tsx:100.
- tocExtraction / tocExtractionTip: EnableTocToggle, configuration/common-item.tsx:1429; rendered by naive.tsx:59.
(Codex used rg/AST, not CodeGraph; frontend TSX caller sweep.)

## Q1 restored lines
38 properties across 17 locales: all inside knowledgeConfiguration, byte-identical (incl. indentation) to <commit>^ text, no duplicate keys. Clean.

## Q2 pin regex — finding
UNIT: locale pin (locale-keys.test.ts:26)
VERDICT: Low — coverage gap, not a runtime defect
REASON: regex /\bt\(\s*'([A-Za-z0-9_]+)'/ skips dotted keys and dynamic keys; deleting those keys keeps the pin green (Codex checked in memory).
EVIDENCE: common-item.tsx:1731 t('knowledgeConfiguration.overlappedPercent'); common-item.tsx:1804 t('knowledgeConfiguration.autoMetadata'); table.tsx:141 t(opt.labelKey) with labelKeys at table.tsx:16-18.
SCOPE: test file only. No template-literal, double-quoted, or prop-passed t calls exist in configuration/*.tsx.

## Verdict
SHIP WITH FIXES (fix optional for the restore itself; the restored keys are correct).
