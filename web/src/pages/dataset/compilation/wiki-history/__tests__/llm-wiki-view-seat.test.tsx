import { TooltipProvider } from '@/components/ui/tooltip';
import type { IArtifact } from '@/interfaces/database/dataset';
import request from '@/utils/next-request';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router';

import { ViewMode } from '../../constants';
import { LlmWikiView } from '../../llm-wiki-view';

/*
 * V4: the wiki view seats the lab history page (llm-wiki-view.tsx imports it
 * in place of the enterprise seam). The real LlmWikiView and the real lab page
 * render; the left panel, the compile-status hooks and the layout chrome are
 * stubbed, and the legacy request transport (global fetch) answers the topic
 * list and the page.
 */

jest.mock('@/routes', () => ({ Routes: {} }));

jest.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
  initReactI18next: { type: '3rdParty', init: () => {} },
}));

jest.mock('@/hooks/use-dataset-generate', () => ({
  useTraceRunData: () => ({ data: undefined }),
  useGenerateStatus: () => ({
    status: jest.requireActual('@/constants/knowledge').GenerateStatus.Start,
  }),
}));

const mockSelected: IArtifact = {
  slug: 'harbor-lights',
  page_type: 'topic',
  title: 'Harbor lights',
} as IArtifact;

jest.mock('../../wiki-left-panel', () => ({
  WikiLeftPanel: ({
    onSelectArtifact,
  }: {
    onSelectArtifact: (artifact: IArtifact) => void;
  }) => (
    <button type="button" onClick={() => onSelectArtifact(mockSelected)}>
      select-page
    </button>
  ),
}));

jest.mock('../../view-mode-nav', () => ({ ViewModeNav: () => null }));

jest.mock('@/components/markdown-editor', () => ({
  __esModule: true,
  default: ({ content }: { content: string }) => (
    <textarea data-testid="markdown-editor" value={content} readOnly />
  ),
}));

jest.mock('@/components/next-message-item/reference-document-list', () => ({
  ReferenceDocumentList: () => null,
}));

jest.mock('@/components/ui/resizable', () => ({
  ResizablePanelGroup: ({ children }: { children: any }) => (
    <div>{children}</div>
  ),
  ResizablePanel: ({ children }: { children: any }) => <div>{children}</div>,
  ResizableHandle: () => null,
}));

function fakeFetchResponse(url: string, body: unknown): any {
  const text = JSON.stringify(body);
  return {
    status: 200,
    ok: true,
    statusText: 'OK',
    url,
    headers: { get: () => 'application/json' },
    clone: () => fakeFetchResponse(url, body),
    json: async () => JSON.parse(text),
    text: async () => text,
  };
}

beforeEach(() => {
  request.defaults.adapter = async (config: any) => ({
    data: { code: 0, data: { total: 0, commits: [] } },
    status: 200,
    statusText: 'OK',
    headers: {},
    config,
  });
  (globalThis as any).fetch = jest.fn(async (url: string) => {
    if (url.includes('/artifacts/topics')) {
      return fakeFetchResponse(url, {
        code: 0,
        data: { items: [{ name: 'Harbor', count: 1 }], total: 1 },
      });
    }
    if (url.includes('/artifacts/topic/harbor-lights')) {
      return fakeFetchResponse(url, {
        code: 0,
        data: {
          ...mockSelected,
          content_md_rendered: 'Harbor body',
          source_doc_ids: [],
        },
      });
    }
    return fakeFetchResponse(url, { code: 0, data: {} });
  });
});

it('the wiki view renders the lab page with its version history', async () => {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <TooltipProvider>
        <MemoryRouter initialEntries={['/dataset/kb-1']}>
          <Routes>
            <Route
              path="/dataset/:id"
              element={
                <LlmWikiView
                  viewMode={ViewMode.LlmWiki}
                  artifactsOpen={false}
                  onArtifactsOpenChange={() => {}}
                  onViewModeChange={() => {}}
                />
              }
            />
          </Routes>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  );

  fireEvent.click(await screen.findByRole('button', { name: 'select-page' }));
  expect(
    await screen.findByRole('heading', { name: mockSelected.title }),
  ).toBeVisible();
  expect(
    screen.getByRole('button', { name: 'knowledgeCompilation.version' }),
  ).toBeVisible();
});
