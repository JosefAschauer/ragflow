import en from '@/locales/en';
import { readFileSync, readdirSync } from 'fs';
import path from 'path';

// RC-225: every key the fork dataset forms translate resolves in en, so no
// form shows a raw key. Upstream merges removed keys the fork still renders
// (tocExtraction in #18429, chunkMethodTip in #21408), and a prefixed `t`
// turned `t('common.pleaseSelect')` into `knowledgeConfiguration.common...`.
//
// Each top-level declaration is resolved by the translator in its scope:
// `useTranslate('<prefix>')` -> `<prefix>.<key>`, `useCommonTranslation`
// (`tCommon`) -> `common.<key>`, otherwise the module-level i18next `t` ->
// `<key>`. `labelKey: '<key>'` constants use their file's useTranslate prefix.
const NOT_RENDERED = new Set([
  // EnableAutoGenerateItem is defined but never rendered.
  'knowledgeConfiguration.enableAutoGenerateTip',
]);

const translation = (en as any).translation;
const resolves = (fullKey: string) =>
  fullKey
    .split('.')
    .reduce<any>(
      (node, part) =>
        node && typeof node === 'object' ? node[part] : undefined,
      translation,
    ) !== undefined;

const KEY = `'([A-Za-z0-9_.]+)'`;
// RC-227: components/ holds shared fork fields (LLMModelItem) that render
// their own fallback labels.
const root = path.join(__dirname, '..');
const dirs = ['configuration', 'components'];

const unresolvedKeys = (source: string) => {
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
    // A string default (`t('key', 'Default')`) renders instead of the raw
    // key, so only calls without one must resolve.
    for (const m of body.matchAll(
      new RegExp(`\\bt\\(\\s*${KEY}(\\s*,\\s*['"\`])?`, 'g'),
    )) {
      if (m[2]) continue;
      wanted.push(prefix ? `${prefix}.${m[1]}` : m[1]);
    }
    for (const m of body.matchAll(new RegExp(`\\btCommon\\(\\s*${KEY}`, 'g'))) {
      wanted.push(`common.${m[1]}`);
    }
    for (const m of body.matchAll(new RegExp(`labelKey: ${KEY}`, 'g'))) {
      wanted.push(filePrefix ? `${filePrefix}.${m[1]}` : m[1]);
    }
  }
  return wanted.filter((key) => !resolves(key) && !NOT_RENDERED.has(key));
};

describe('fork dataset form locale keys (RC-225)', () => {
  const files = dirs.flatMap((dir) =>
    readdirSync(path.join(root, dir))
      .filter((f) => /\.tsx?$/.test(f))
      .map((f) => path.join(dir, f)),
  );

  it.each(files)('%s translates only existing keys', (file) => {
    expect(unresolvedKeys(readFileSync(path.join(root, file), 'utf8'))).toEqual(
      [],
    );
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
      0,
    ],
    [
      'missing key with an options argument',
      "export function X() { t('knowledgeConfiguration.nope', { n: 1 }); }",
      1,
    ],
  ])('the checker resolves a %s', (_shape, source, missing) => {
    expect(unresolvedKeys(source)).toHaveLength(missing as number);
  });
});
