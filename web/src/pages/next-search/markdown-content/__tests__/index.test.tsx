import { render } from '@testing-library/react';
import rehypeKatex from 'rehype-katex';
import rehypeRaw from 'rehype-raw';

import {
  RehypeSanitizeAssistantMarkdown,
  assistantUrlTransform,
} from '@/constants/markdown-rehype-plugins';
import {
  LOCAL_PLUGIN,
  expectAssistantMarkdownWiring,
} from '@/test-utils/assistant-markdown-contract';
import MarkdownContent from '..';

// react-markdown and the rehype plugins are ESM-only, so Jest cannot run the
// real pipeline; the mock records what the search answer hands to it.
const mockMarkdownProps: {
  rehypePlugins?: unknown[];
  urlTransform?: unknown;
}[] = [];
jest.mock('react-markdown', () => ({
  __esModule: true,
  default: (props: any) => {
    mockMarkdownProps.push(props);
    return null;
  },
}));
jest.mock('rehype-katex', () => jest.fn());
jest.mock('rehype-raw', () => jest.fn());
jest.mock('unist-util-visit-parents', () => ({ visitParents: jest.fn() }));
jest.mock('react-syntax-highlighter', () => ({
  __esModule: true,
  default: () => null,
}));
jest.mock('@/constants/markdown-remark-plugins', () => ({
  MarkdownRemarkPlugins: [],
}));
jest.mock('@/constants/markdown-rehype-plugins', () => ({
  RehypeSanitizeAssistantMarkdown: jest.fn(),
  assistantUrlTransform: jest.fn(),
}));
jest.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));
jest.mock('@/hooks/use-document-request', () => ({
  useFetchDocumentThumbnailsByIds: () => ({
    setDocumentIds: jest.fn(),
    data: {},
  }),
}));
jest.mock('@/components/image', () => ({
  __esModule: true,
  default: () => null,
  AuthenticatedImg: () => null,
}));
jest.mock('@/components/svg-icon', () => ({
  __esModule: true,
  default: () => null,
}));

describe('search answer MarkdownContent wiring', () => {
  it('keeps the assistant-markdown wiring contract', () => {
    mockMarkdownProps.length = 0;
    render(
      <MarkdownContent
        content="plain answer"
        loading={false}
        reference={{ chunks: [], doc_aggs: [], total: 0 }}
      />,
    );
    expectAssistantMarkdownWiring(mockMarkdownProps.at(-1), {
      plugins: [
        rehypeRaw,
        RehypeSanitizeAssistantMarkdown,
        LOCAL_PLUGIN,
        rehypeKatex,
      ],
      urlTransform: assistantUrlTransform,
    });
  });
});
