import { settingPageOf } from '..';

jest.mock('@/routes', () => ({ Routes: {} }));
// The pipeline operator tabs drag the compilation-template graph (markdown
// editor -> mermaid ESM) into jsdom; the fork-profile page never shows them.
jest.mock('@/components/pipeline-operator-tabs', () => ({
  __esModule: true,
  default: () => null,
}));
// The real module drags the compilation-template graph (markdown editor ->
// mermaid/lexical ESM) into jsdom; these tests never exercise parser_config
// validation.
jest.mock(
  '@/components/pipeline-operator-tabs/parser-config-validation',
  () => ({
    addParserConfigIssues: () => {},
  }),
);

// The settings route answers the fork's form for a fork-profile dataset (the
// detail's fork_profile), the upstream page otherwise.
describe('dataset settings page selection', () => {
  it('selects the fork form when the detail answers fork_profile', () => {
    expect(
      settingPageOf({
        id: 'kb-1',
        fork_profile: 'v1',
        parser_config: {},
      } as never),
    ).toBe('fork-profile');
  });

  it('selects the upstream page without fork_profile, keyed on nothing else', () => {
    expect(
      settingPageOf({
        id: 'kb-1',
        chunk_method: 'naive',
        parser_config: { enable_vision_rag: true },
        fork_parser_config: undefined,
      } as never),
    ).toBe('upstream');
  });

  it('selects nothing until the detail arrives', () => {
    expect(settingPageOf({})).toBeNull();
  });
});
