import { TooltipProvider } from '@/components/ui/tooltip';
import request from '@/utils/next-request';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import fs from 'fs';
import path from 'path';
import { MemoryRouter, Route, Routes } from 'react-router';

import { ViewMode } from '../../constants';
import { LlmWikiView } from '../../llm-wiki-view';

/*
 * R3: a left-panel select of the page that is already open leaves its version
 * view, as on HEAD. The real LlmWikiView, the real left panel and the real lab
 * page render; the left panel hands back the list item object that is already
 * the selected one. Stubbed as in llm-wiki-view-seat.test.tsx: the
 * compile-status hooks, the view-mode nav, the Lexical editor, the reference
 * document list and the resizable layout; beyond it only the graph tab's
 * canvas, which jest cannot load. The transports answer: the legacy
 * request layer (global fetch) the topics, the page list and the page; the
 * next-request adapter the history list and detail (the Go handler's bodies,
 * internal/handler/testdata/wiki_commit_wire).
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

// The graph tab's canvas (react-force-graph-2d ships ESM only); the panel
// itself stays real.
jest.mock('@/components/artifact-force-graph', () => ({
  __esModule: true,
  default: () => null,
}));

jest.mock('@/components/ui/resizable', () => ({
  ResizablePanelGroup: ({ children }: { children: any }) => (
    <div>{children}</div>
  ),
  ResizablePanel: ({ children }: { children: any }) => <div>{children}</div>,
  ResizableHandle: () => null,
}));

const WireDir = path.resolve(
  __dirname,
  '../../../../../../../internal/handler/testdata/wiki_commit_wire',
);
const DetailGolden = JSON.parse(
  fs.readFileSync(path.join(WireDir, 'detail.golden.json'), 'utf8'),
);
const Detail = DetailGolden.data;

const DatasetId = 'kb-1';
const HistoryListUrl = `/api/v1/datasets/${DatasetId}/commits`;
const Topic = {
  topic: 'Harbor',
  title: 'Harbor',
  slug: 'Harbor',
  page_count: 1,
};
const Harbor = {
  slug: 'harbor-lights',
  page_type: 'topic',
  title: 'Harbor lights',
};
const HarborBody = 'Live harbor body';
const DetailItem = {
  id: Detail.id,
  title: Detail.title,
  comments: Detail.comments,
  user_id: Detail.user_id,
  create_time: Detail.create_time,
  create_date: Detail.create_date,
  user_nickname: Detail.user_nickname,
};

let answerDetail: () => unknown;
let pageListReads: string[];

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

function answerLegacy(url: string) {
  const { pathname } = new URL(url, 'http://localhost');
  if (pathname.endsWith('/artifacts/topics')) {
    return { code: 0, data: { items: [Topic], total: 1 } };
  }
  if (pathname.endsWith('/artifacts')) {
    pageListReads.push(url);
    return { code: 0, data: { items: [Harbor], total: 1 } };
  }
  if (pathname.endsWith(`/artifacts/${Harbor.page_type}/${Harbor.slug}`)) {
    return {
      code: 0,
      data: { ...Harbor, content_md_rendered: HarborBody, source_doc_ids: [] },
    };
  }
  return { code: 0, data: null };
}

beforeEach(() => {
  pageListReads = [];
  answerDetail = () => DetailGolden;
  request.defaults.adapter = async (config: any) => ({
    data:
      config.url === HistoryListUrl
        ? {
            code: 0,
            message: 'Success',
            data: { total: 1, page: 1, page_size: 30, commits: [DetailItem] },
          }
        : answerDetail(),
    status: 200,
    statusText: 'OK',
    headers: {},
    config,
  });
  (globalThis as any).fetch = jest.fn(async (url: string) =>
    fakeFetchResponse(url, answerLegacy(url)),
  );
});

function renderWikiView() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <TooltipProvider>
        <MemoryRouter initialEntries={[`/dataset/${DatasetId}`]}>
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
}

const editor = () => screen.getByTestId('markdown-editor');

/** The open page's row in the left panel's page list. */
const leftPanelRow = () =>
  screen.getByText(Harbor.title, { selector: 'li span' }).closest('li')!;

/** Topic, then the page in the real left panel; the live page shows. */
async function openPageFromLeftPanel() {
  fireEvent.click(
    await screen.findByText(Topic.title, { selector: 'li span' }),
  );
  fireEvent.click(
    (await screen.findByText(Harbor.title, { selector: 'li span' })).closest(
      'li',
    )!,
  );
  expect(
    await screen.findByRole('heading', { name: Harbor.title }),
  ).toBeVisible();
  await waitFor(() => expect(editor()).toHaveValue(HarborBody));
}

async function pickCommit() {
  fireEvent.click(
    screen.getByRole('button', { name: 'knowledgeCompilation.version' }),
  );
  fireEvent.click(
    await screen.findByRole('button', { name: new RegExp(`^${Detail.title}`) }),
  );
}

async function expectLiveViewAfterReselect() {
  // The list is not read again, so the row hands back the object that is
  // already the selected one.
  const listReadsBefore = pageListReads.length;
  fireEvent.click(leftPanelRow());
  await waitFor(() => expect(editor()).toHaveValue(HarborBody));
  expect(screen.queryByTestId('wiki-version-badge')).toBeNull();
  expect(screen.queryByTestId('wiki-version-diff-panel')).toBeNull();
  expect(screen.queryByTestId('wiki-history-error')).toBeNull();
  expect(
    within(screen.getByRole('heading', { name: Harbor.title })).getByText(
      Harbor.title,
    ),
  ).toBeVisible();
  expect(pageListReads).toHaveLength(listReadsBefore);
}

describe('R3: a left-panel re-select of the open page leaves the version view', () => {
  it('R3: from the version view', async () => {
    renderWikiView();
    await openPageFromLeftPanel();
    await pickCommit();
    await waitFor(() => expect(editor()).toHaveValue(Detail.content_after));
    expect(screen.getByTestId('wiki-version-badge')).toBeVisible();

    await expectLiveViewAfterReselect();
  });

  it('R3e: from the detail error state', async () => {
    answerDetail = () => ({ code: 102, message: 'Commit not found' });
    renderWikiView();
    await openPageFromLeftPanel();
    await pickCommit();
    expect(await screen.findByTestId('wiki-history-error')).toHaveTextContent(
      'Commit not found',
    );
    expect(screen.queryByTestId('markdown-editor')).toBeNull();

    await expectLiveViewAfterReselect();
  });
});
