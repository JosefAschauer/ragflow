import en from '@/locales/en';
import { readFileSync, readdirSync } from 'fs';
import path from 'path';

// RC-225: every knowledgeConfiguration key the fork dataset forms translate
// exists in en, so no form shows a raw `knowledgeConfiguration.<key>`. Upstream
// merges removed keys the fork still renders (tocExtraction in #18429,
// chunkMethodTip in #21408).
const NOT_RENDERED = new Set([
  // EnableAutoGenerateItem is defined but never rendered.
  'enableAutoGenerateTip',
]);

const dir = path.join(__dirname, '..', 'configuration');

describe('fork dataset form locale keys (RC-225)', () => {
  const known = (en as any).translation.knowledgeConfiguration as Record<
    string,
    unknown
  >;
  const files = readdirSync(dir).filter((f) => /\.tsx?$/.test(f));

  it.each(files)('%s uses only existing keys', (file) => {
    const source = readFileSync(path.join(dir, file), 'utf8');
    if (!source.includes("useTranslate('knowledgeConfiguration')")) return;
    const missing = [...source.matchAll(/\bt\(\s*'([A-Za-z0-9_]+)'/g)]
      .map((m) => m[1])
      .filter((key) => !(key in known) && !NOT_RENDERED.has(key));
    expect(missing).toEqual([]);
  });
});
