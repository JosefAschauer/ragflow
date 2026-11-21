import en from '@/locales/en';
import zh from '@/locales/zh';
import { readFileSync, readdirSync } from 'fs';
import i18next from 'i18next';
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
// A full key written as a plain string literal ('knowledgeConfiguration.…' or
// 'knowledgeDetails.…': lookup maps, `messageKey=` props) is a key too, except
// a React `key:`. Template-literal keys are not seen; the one family the fork
// trees build that way (`parserLabel.${id}`) is checked as a whole (RC-231).
//
// RC-231: every key these files render also resolves in zh (zh falls back to
// en, so a missing key shows English).

// Files outside the scanned trees whose keys are checked too: the parsing
// card's popover called t('processDuration') without its knowledgeDetails
// prefix (upstream #7241; latent, the popover is not rendered); the fork's
// apply-parser-settings and reparse dialogs.
const EXTRA_FILES = [
  path.join(__dirname, '../../../dataset/parsing-card.tsx'),
  path.join(__dirname, '../../apply-parser-config-dialog.tsx'),
  path.join(__dirname, '../../../dataset/reparse-dialog.tsx'),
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

// A key in single, double or back quotes; a template with `${}` never matches.
const KEY = `['"\`]([A-Za-z0-9_.]+)['"\`]`;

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
  for (const m of source.matchAll(
    /(?<!\bkey: )(['"`])((?:knowledgeConfiguration|knowledgeDetails)\.[A-Za-z0-9_.]+)\1/g,
  )) {
    wanted.push(m[2]);
  }
  return [...new Set(wanted)];
};
const missingInEn = (source: string) =>
  translatedKeys(source).filter((key) => !inEn(key));

describe('fork dataset form locale keys (RC-225)', () => {
  const files = [...roots.flatMap(sourceFiles), ...EXTRA_FILES];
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

  it('every key resolves in zh (RC-231)', () => {
    const missing = [
      ...new Set(
        files.flatMap((file) =>
          translatedKeys(readFileSync(file, 'utf8')).filter(
            (key) => !inZh(key),
          ),
        ),
      ),
    ].sort();
    expect(missing).toEqual([]);
  });

  it('scans the RC-231 keys', () => {
    const seen = files.flatMap((file) =>
      translatedKeys(readFileSync(file, 'utf8')),
    );
    expect(seen).toEqual(
      expect.arrayContaining([
        'knowledgeConfiguration.graphRagPromptProfile',
        'knowledgeConfiguration.tableColumnMode',
        'knowledgeConfiguration.elementGrouping',
        'knowledgeConfiguration.enrichmentOverrideTitle',
        'knowledgeDetails.artifactGroupingDone',
        'knowledgeDetails.processDuration',
        'knowledgeDetails.applyVisionRagSettings',
        // a lookup map and a `messageKey=` prop (string literals)
        'knowledgeConfiguration.forkRunRefusalParser',
        'knowledgeConfiguration.forkUnavailableGenerate',
        'knowledgeConfiguration.forkParserSettingsChangeWarning',
      ]),
    );
  });

  // The chunk method labels are built from a template literal
  // (`knowledgeConfiguration.parserLabel.${value}` over ForkChunkMethods),
  // which the scan cannot see: the template and every method are checked.
  it('every fork chunk method has a label in en and zh (RC-231)', () => {
    const source = readFileSync(
      path.join(__dirname, '../chunk-methods.ts'),
      'utf8',
    );
    expect(source).toContain(
      't(`knowledgeConfiguration.parserLabel.${value}`)',
    );
    const list = source.match(/ForkChunkMethods = \[([^\]]*)\]/)?.[1] ?? '';
    const methods = [...list.matchAll(/'([a-z_]+)'/g)].map((m) => m[1]);
    expect(methods.length).toBeGreaterThan(0);
    for (const locale of [en, zh] as any[]) {
      const labels =
        locale.translation.knowledgeConfiguration.parserLabel ?? {};
      expect(
        methods.filter(
          (id) => typeof labels[id] !== 'string' || !labels[id].trim(),
        ),
      ).toEqual([]);
    }
  });

  // RC-240: i18next interpolates {{name}}; a single-brace placeholder renders
  // literally. The options are the ones graph-rag-form-fields passes.
  it.each([
    ['graphRagEffectiveLimitsContext', ['mode', 'configured', 'effective']],
    [
      'graphRagEffectiveLimitsTokens',
      ['completionMode', 'completion', 'promptMode', 'prompt'],
    ],
    [
      'graphRagEffectiveLimitsConcurrency',
      ['requestMode', 'request', 'documentMode', 'documents'],
    ],
    ['graphRagEffectiveLimitsCeilings', ['chats', 'chunks']],
  ])('%s interpolates every option in en and zh (RC-240)', (key, names) => {
    for (const [lng, locale] of [
      ['en', en],
      ['zh', zh],
    ] as const) {
      const i18n = i18next.createInstance();
      i18n.init({
        lng,
        resources: { [lng]: locale as any },
        interpolation: { escapeValue: false },
      });
      const options = Object.fromEntries(names.map((n) => [n, `<${n}>`]));
      const text = i18n.t(`knowledgeConfiguration.${key}`, options);
      expect(text).not.toMatch(/[{}]/);
      for (const n of names) {
        expect(text).toContain(`<${n}>`);
      }
    }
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
