import { MarkdownSanitizeSchema } from '../markdown-rehype-plugins';

// ESM-only packages are mocked; the real pipeline is replayed by
// audits/web_upstream_small_20261119/classname_replay.mjs.
jest.mock('hast-util-sanitize', () => ({
  defaultSchema: {
    attributes: {
      code: [['className', /^language-./]],
      '*': ['title'],
    },
  },
}));
jest.mock('rehype-sanitize', () => jest.fn());
jest.mock('react-markdown', () => ({ defaultUrlTransform: (u: string) => u }));

describe('MarkdownSanitizeSchema className (RC-207)', () => {
  const attributes = MarkdownSanitizeSchema.attributes as Record<
    string,
    unknown[]
  >;

  it('does not allow className on every tag', () => {
    expect(attributes['*']).toEqual(['title']);
  });

  it('allows only the think and retrieving classes on details', () => {
    expect(attributes.details).toEqual([['className', 'think', 'retrieving']]);
  });

  it('keeps the default language-* rule on code', () => {
    expect(attributes.code).toEqual([['className', /^language-./]]);
  });
});
