import en from '@/locales/en';
import zh from '@/locales/zh';
import { readFileSync, readdirSync } from 'fs';
import path from 'path';

// RC-225/227/228: every key the fork dataset forms and document dialogs
// translate resolves in en, so no form shows a raw key. Upstream merges
// removed keys the fork still renders (tocExtraction in #18429,
// chunkMethodTip and knowledgeDetails.chunkMethod in #21408), and a prefixed
// `t` turned `t('common.pleaseSelect')` into `knowledgeConfiguration.common...`.
// A string default does not excuse a missing key: it renders English in
// every language.
//
// Each top-level declaration is resolved by the translator in its scope:
// `useTranslate('<prefix>')` -> `<prefix>.<key>`, `useCommonTranslation`
// (`tCommon`) -> `common.<key>`, otherwise the module-level i18next `t` ->
// `<key>`. `labelKey: '<key>'` constants use their file's useTranslate prefix.
// Template-literal keys are not seen (RC-231 lists them).

// RC-231: keys these files render that zh does not have (zh falls back to en,
// so they show English). The list must match exactly: translate a key and
// remove it here; a new untranslated key fails until it is added here.
const ZH_UNTRANSLATED = [
  'knowledgeConfiguration.artifactEnrichment',
  'knowledgeConfiguration.artifactEnrichmentTip',
  'knowledgeConfiguration.artifactEnrichmentVlmModel',
  'knowledgeConfiguration.artifactEnrichmentVlmModelTip',
  'knowledgeConfiguration.elementGrouping',
  'knowledgeConfiguration.elementGroupingDoclingWarning',
  'knowledgeConfiguration.elementGroupingTip',
  'knowledgeConfiguration.enrichmentDisabled',
  'knowledgeConfiguration.enrichmentEnabled',
  'knowledgeConfiguration.enrichmentInherit',
  'knowledgeConfiguration.enrichmentOverrideTitle',
  'knowledgeConfiguration.graphRagDenseSourceTokenBudget',
  'knowledgeConfiguration.graphRagDenseSourceTokenBudgetTip',
  'knowledgeConfiguration.graphRagDescriptionConsolidation',
  'knowledgeConfiguration.graphRagDescriptionConsolidationDeterministic',
  'knowledgeConfiguration.graphRagDescriptionConsolidationLlm',
  'knowledgeConfiguration.graphRagDescriptionConsolidationTip',
  'knowledgeConfiguration.graphRagEffectiveLimits',
  'knowledgeConfiguration.graphRagEffectiveLimitsCeilings',
  'knowledgeConfiguration.graphRagEffectiveLimitsConcurrency',
  'knowledgeConfiguration.graphRagEffectiveLimitsContext',
  'knowledgeConfiguration.graphRagEffectiveLimitsPerExecutorProcess',
  'knowledgeConfiguration.graphRagEffectiveLimitsTokens',
  'knowledgeConfiguration.graphRagEffectiveLimitsUnavailable',
  'knowledgeConfiguration.graphRagMaxCompletionTokens',
  'knowledgeConfiguration.graphRagMaxCompletionTokensTip',
  'knowledgeConfiguration.graphRagMaxParallelDocuments',
  'knowledgeConfiguration.graphRagMaxParallelDocumentsTip',
  'knowledgeConfiguration.graphRagMaxPromptTokens',
  'knowledgeConfiguration.graphRagMaxPromptTokensTip',
  'knowledgeConfiguration.graphRagPreAdmissionSplit',
  'knowledgeConfiguration.graphRagPreAdmissionSplitDense',
  'knowledgeConfiguration.graphRagPreAdmissionSplitOff',
  'knowledgeConfiguration.graphRagPreAdmissionSplitTip',
  'knowledgeConfiguration.graphRagPromptProfile',
  'knowledgeConfiguration.graphRagPromptProfileCompact',
  'knowledgeConfiguration.graphRagPromptProfileLegacy',
  'knowledgeConfiguration.graphRagPromptProfileTip',
  'knowledgeConfiguration.graphRagRequestTimeout',
  'knowledgeConfiguration.graphRagRequestTimeoutTip',
  'knowledgeConfiguration.graphRagStream',
  'knowledgeConfiguration.graphRagStreamTip',
  'knowledgeConfiguration.graphRagSystemPromptPrefix',
  'knowledgeConfiguration.graphRagSystemPromptPrefixTip',
  'knowledgeConfiguration.headingPrefix',
  'knowledgeConfiguration.headingPrefixTip',
  'knowledgeConfiguration.overlappedPercent',
  'knowledgeConfiguration.tableColumnMode',
  'knowledgeConfiguration.tableColumnModeAuto',
  'knowledgeConfiguration.tableColumnModeAutoDescription',
  'knowledgeConfiguration.tableColumnModeManual',
  'knowledgeConfiguration.tableColumnRoleBoth',
  'knowledgeConfiguration.tableColumnRoleIndexing',
  'knowledgeConfiguration.tableColumnRoleMetadata',
  'knowledgeConfiguration.tableColumnRolesEmpty',
  'knowledgeConfiguration.tableColumnRolesReparseTip',
  'knowledgeConfiguration.tableColumnRolesTip',
  'knowledgeConfiguration.tocExtraction',
  // The files-view grouping mark (G9); prod zh has none of these either.
  'knowledgeDetails.artifactGroupingDone',
  'knowledgeDetails.artifactGroupingNotRun',
  'knowledgeDetails.artifactGroupingNotRunTip',
  'knowledgeDetails.artifactGroupingVersion',
  // The corpus gaps page (U3); prod zh has none of these either.
  'knowledgeDetails.corpusGaps',
  'knowledgeDetails.corpusGapsPage.absentHint',
  'knowledgeDetails.corpusGapsPage.absentTitle',
  'knowledgeDetails.corpusGapsPage.autoDataset',
  'knowledgeDetails.corpusGapsPage.autoNamed',
  'knowledgeDetails.corpusGapsPage.branches',
  'knowledgeDetails.corpusGapsPage.concept',
  'knowledgeDetails.corpusGapsPage.coveredHint',
  'knowledgeDetails.corpusGapsPage.coveredTitle',
  'knowledgeDetails.corpusGapsPage.emptyState',
  'knowledgeDetails.corpusGapsPage.failedQueries',
  'knowledgeDetails.corpusGapsPage.matched',
  'knowledgeDetails.corpusGapsPage.probeQuery',
  'knowledgeDetails.corpusGapsPage.probing',
  'knowledgeDetails.corpusGapsPage.rank',
  'knowledgeDetails.corpusGapsPage.rerun',
  'knowledgeDetails.corpusGapsPage.runProbe',
  'knowledgeDetails.corpusGapsPage.summary',
  'knowledgeDetails.corpusGapsPage.summaryFailed',
  'knowledgeDetails.corpusGapsPage.symbolMap',
  'knowledgeDetails.corpusGapsPage.unprobedHint',
  'knowledgeDetails.corpusGapsPage.unprobedTitle',
  'knowledgeDetails.corpusGapsPage.weakHint',
  'knowledgeDetails.corpusGapsPage.weakTitle',
  'knowledgeDetails.corpusGapsTip',
];

const resolvesIn = (locale: any) => (fullKey: string) =>
  fullKey
    .split('.')
    .reduce<any>(
      (node, part) =>
        node && typeof node === 'object' ? node[part] : undefined,
      locale.translation,
    ) !== undefined;
const inEn = resolvesIn(en);
const inZh = resolvesIn(zh);

const KEY = `'([A-Za-z0-9_.]+)'`;

// The fork dataset settings form (setting/fork-profile), the fork document
// dialogs (dataset/dataset/fork-profile) and the corpus gaps page
// (dataset/corpus-gaps), recursively; tests are not scanned.
const roots = [
  path.join(__dirname, '..'),
  path.join(__dirname, '../../../dataset/fork-profile'),
  path.join(__dirname, '../../../corpus-gaps'),
];
const sourceFiles = (dir: string): string[] =>
  readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      return entry.name === '__tests__' ? [] : sourceFiles(full);
    }
    return /\.tsx?$/.test(entry.name) && !/\.test\./.test(entry.name)
      ? [full]
      : [];
  });

const translatedKeys = (source: string) => {
  const starts = [
    0,
    ...[
      ...source.matchAll(/^(?:export )?(?:function |const [A-Za-z0-9_]+ = )/gm),
    ].map((m) => m.index!),
  ];
  starts.push(source.length);
  const filePrefix = source.match(new RegExp(`useTranslate\\(\\s*${KEY}`))?.[1];
  const wanted: string[] = [];
  for (let i = 0; i < starts.length - 1; i += 1) {
    const body = source.slice(starts[i], starts[i + 1]);
    const prefix = body.match(new RegExp(`useTranslate\\(\\s*${KEY}`))?.[1];
    for (const m of body.matchAll(new RegExp(`\\bt\\(\\s*${KEY}`, 'g'))) {
      wanted.push(prefix ? `${prefix}.${m[1]}` : m[1]);
    }
    for (const m of body.matchAll(new RegExp(`\\btCommon\\(\\s*${KEY}`, 'g'))) {
      wanted.push(`common.${m[1]}`);
    }
    for (const m of body.matchAll(new RegExp(`labelKey: ${KEY}`, 'g'))) {
      wanted.push(filePrefix ? `${filePrefix}.${m[1]}` : m[1]);
    }
  }
  return wanted;
};
const missingInEn = (source: string) =>
  translatedKeys(source).filter((key) => !inEn(key));

describe('fork dataset form locale keys (RC-225)', () => {
  const files = roots.flatMap(sourceFiles);
  const relative = (file: string) =>
    path.relative(path.join(__dirname, '../../..'), file);

  it('scans the fork trees and the corpus gaps page', () => {
    const names = files.map(relative);
    expect(names).toContain(path.join('corpus-gaps', 'index.tsx'));
    expect(names).toContain(
      path.join('dataset', 'fork-profile', 'chunk-method-dialog', 'index.tsx'),
    );
    expect(names).toContain(
      path.join(
        'setting',
        'fork-profile',
        'components',
        'ocr-options-form-field.tsx',
      ),
    );
  });

  it.each(files.map((file) => [relative(file), file]))(
    '%s translates only keys that exist in en',
    (_name, file) => {
      expect(missingInEn(readFileSync(file, 'utf8'))).toEqual([]);
    },
  );

  it('zh lacks exactly the recorded untranslated keys (RC-231)', () => {
    const missing = [
      ...new Set(
        files.flatMap((file) =>
          translatedKeys(readFileSync(file, 'utf8')).filter(
            (key) => !inZh(key),
          ),
        ),
      ),
    ].sort();
    expect(missing).toEqual([...ZH_UNTRANSLATED].sort());
  });

  // The checks above cannot see a template-literal key; the corpus gaps page
  // has none, so every key it renders is checked (the fork trees keep theirs,
  // RC-231).
  it('the corpus gaps page translates only literal keys', () => {
    const page = files.filter((file) =>
      relative(file).startsWith(`corpus-gaps${path.sep}`),
    );
    expect(page.length).toBeGreaterThan(0);
    for (const file of page) {
      expect(readFileSync(file, 'utf8')).not.toMatch(/\bt\(\s*`/);
    }
  });

  it.each([
    [
      'prefixed dotted key',
      "const { t } = useTranslate('knowledgeConfiguration');\nt('common.pleaseSelect');",
      1,
    ],
    [
      'module t dotted key',
      "export function X() { t('common.pleaseSelect'); }",
      0,
    ],
    [
      'labelKey under the file prefix',
      "const { t } = useTranslate('knowledgeConfiguration');\nconst O = [{ labelKey: 'nope' }];",
      1,
    ],
    [
      'missing key with a string default',
      "export function X() { t('knowledgeConfiguration.nope', 'Nope'); }",
      1,
    ],
    [
      'missing key with an options argument',
      "export function X() { t('knowledgeConfiguration.nope', { n: 1 }); }",
      1,
    ],
  ])('the checker resolves a %s', (_shape, source, missing) => {
    expect(missingInEn(source)).toHaveLength(missing as number);
  });
});
