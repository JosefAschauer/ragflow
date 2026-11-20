import { render } from '@testing-library/react';
import React from 'react';
import rehypeKatex from 'rehype-katex';
import rehypeRaw from 'rehype-raw';

import {
  RehypeSanitizeAssistantMarkdown,
  assistantUrlTransform,
} from '@/constants/markdown-rehype-plugins';
import { expectAssistantMarkdownWiring } from '@/test-utils/assistant-markdown-contract';
import HighLightMarkdown from '..';

jest.mock('@/constants/markdown-remark-plugins', () => ({
  MarkdownRemarkPlugins: [],
}));
jest.mock('@/constants/markdown-rehype-plugins', () => ({
  RehypeSanitizeAssistantMarkdown: [jest.fn(), {}],
  assistantUrlTransform: jest.fn(),
}));

// react-markdown and the rehype plugins are ESM-only, so Jest cannot run the
// real pipeline. The mock records what the component hands to the markdown
// parser: the source string and the rehype plugin list. That the real
// allow-list strips script, event handlers and javascript: links, raw and
// entity-encoded, while keeping code-fence text, is checked by executing the
// real pipeline in
// docs/develop/audits/rc192_web_jest_20261118/pipeline_replay.mjs.
type MockMarkdownProps = {
  children?: string;
  rehypePlugins?: unknown[];
  urlTransform?: unknown;
};
const mockMarkdownProps: MockMarkdownProps[] = [];
jest.mock('react-markdown', () => ({
  __esModule: true,
  default: (props: MockMarkdownProps) => {
    mockMarkdownProps.push(props);
    return null;
  },
}));

jest.mock('react-syntax-highlighter', () => ({
  Prism: ({ children }: any) => {
    const react = jest.requireActual('react');
    return react.createElement('pre', null, children);
  },
}));

jest.mock('react-syntax-highlighter/dist/esm/styles/prism', () => ({
  oneDark: {},
  oneLight: {},
}));

jest.mock('rehype-katex', () => jest.fn());
jest.mock('rehype-raw', () => jest.fn());

jest.mock('../../theme-provider', () => ({
  useIsDarkTheme: () => false,
}));

const renderedWith = (markdown: string) => {
  mockMarkdownProps.length = 0;
  render(React.createElement(HighLightMarkdown, null, markdown));
  return mockMarkdownProps[mockMarkdownProps.length - 1];
};

describe('HighLightMarkdown', () => {
  it('sanitizes the parsed tree: rehype-raw, then the allow-list, then KaTeX', () => {
    const props = renderedWith('hello <script>alert(1)</script>');
    expect(props.rehypePlugins).toEqual([
      rehypeRaw,
      RehypeSanitizeAssistantMarkdown,
      rehypeKatex,
    ]);
  });

  it('keeps the assistant-markdown wiring contract', () => {
    expectAssistantMarkdownWiring(renderedWith('hello'), {
      plugins: [rehypeRaw, RehypeSanitizeAssistantMarkdown, rehypeKatex],
      urlTransform: assistantUrlTransform,
    });
  });

  it('hands HTML inside code to the parser unchanged (no string-level sanitize)', () => {
    const fence =
      '```html\n<iframe src="https://x/y" style="width:100%"></iframe>\n```';
    expect(renderedWith(fence).children).toBe(fence);
    expect(renderedWith('Code: `a < b && <T>(y)`').children).toBe(
      'Code: `a < b && <T>(y)`',
    );
  });

  it('decodes entities before parsing, so the tree allow-list sees the markup', () => {
    expect(
      renderedWith('&lt;img src=x onerror="alert(1)" /&gt;safe').children,
    ).toBe('<img src=x onerror="alert(1)" />safe');
  });
});
