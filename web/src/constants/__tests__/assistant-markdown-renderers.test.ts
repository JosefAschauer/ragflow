import { readFileSync, readdirSync } from 'fs';
import path from 'path';

// Every module that hands `rehype-raw` to react-markdown parses raw HTML from
// model output, so it must apply the assistant-markdown sanitizer; each of the
// renderers below pins that wiring with expectAssistantMarkdownWiring
// (src/test-utils/assistant-markdown-contract.ts) in its own test. A new
// module importing `rehype-raw` (a renderer, or a helper building one) fails
// here until it is added with such a test. react-markdown without rehype-raw
// does not render raw HTML (pages/skills markdown-viewer, document-preview md).
const PINNED_RENDERERS = [
  'components/floating-chat-widget-markdown.tsx',
  'components/highlight-markdown/index.tsx',
  'components/markdown-content/index.tsx',
  'components/next-markdown-content/index.tsx',
  'pages/next-search/markdown-content/index.tsx',
];

const src = path.join(__dirname, '../..');
const sourceFiles = (dir: string): string[] =>
  readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      return entry.name === '__tests__' || entry.name === 'node_modules'
        ? []
        : sourceFiles(full);
    }
    return /\.(ts|tsx)$/.test(entry.name) && !/\.test\./.test(entry.name)
      ? [full]
      : [];
  });

// The exact module specifier, not a substring: comments mention rehype-raw.
const IMPORTS_REHYPE_RAW =
  /\bfrom\s+['"]rehype-raw['"]|\bimport\(\s*['"]rehype-raw['"]\s*\)|\brequire\(\s*['"]rehype-raw['"]\s*\)/;

describe('assistant markdown renderers', () => {
  it('every rehype-raw importer is a renderer with a pinned sanitizer wiring', () => {
    const importers = sourceFiles(src)
      .filter((file) => IMPORTS_REHYPE_RAW.test(readFileSync(file, 'utf8')))
      .map((file) => path.relative(src, file).split(path.sep).join('/'))
      .sort();
    expect(importers).toEqual(PINNED_RENDERERS);
  });

  it('the matcher sees import forms, not mentions', () => {
    expect(IMPORTS_REHYPE_RAW.test("import rehypeRaw from 'rehype-raw';")).toBe(
      true,
    );
    expect(
      IMPORTS_REHYPE_RAW.test('const m = await import("rehype-raw");'),
    ).toBe(true);
    expect(IMPORTS_REHYPE_RAW.test('// keep this after `rehype-raw`')).toBe(
      false,
    );
    expect(
      IMPORTS_REHYPE_RAW.test(
        "import MDEditor from '@uiw/react-markdown-preview';",
      ),
    ).toBe(false);
  });
});
