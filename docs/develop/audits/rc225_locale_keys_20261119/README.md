# RC-225 — fork dataset forms show raw locale keys (FORK-LOST), 2026-11-19

Found by the RC-204 browser check (`audits/web_upstream_small_20261119/smoke/switches.json`): the TCM settings page
labels a switch `knowledgeConfiguration.tocExtraction`.

Facts:
- `pages/dataset/setting/fork-profile/configuration/common-item.tsx` translates with
  `useTranslate('knowledgeConfiguration')`. A key check over every fork form file found three keys missing from `en`:
  - `tocExtraction`/`tocExtractionTip` (`:1429-1432`): removed with upstream's PageIndex option (#18429, `cd8b33602`)
    from 11 locales. ragflow_p1's locales lack it too, so production shows the raw key as well.
  - `chunkMethodTip` (`ChunkMethodItem`, rendered by both fork dataset forms): removed by upstream's "chunk method →
    parsing mode" wording change (#21408, `4cb2e5abf`). ragflow_p1 still has it (predates the change).
  - `enableAutoGenerateTip`: in neither tree, but `EnableAutoGenerateItem` is never rendered (only a source-anchor
    test refers to it). Left as is; listed in the pin.

Change: the removed lines restored verbatim from the parent commits — `tocExtraction`/`tocExtractionTip` in the 11
locales #18429 touched (zh had only the tip), `chunkMethodTip` in `knowledgeConfiguration` after `parsingMode` in the
16 locales #21408 removed it from (pt-br kept its own placement in `knowledgeConfiguration`; es never had it).

Pin: `fork-profile/__tests__/locale-keys.test.ts` checks every `t('…')` key in the fork form files against
`en.knowledgeConfiguration` (17 files). Reverting `en.ts` fails it. Full web Jest 223/223 suites, 1680 tests; tsc 61 =
baseline.
