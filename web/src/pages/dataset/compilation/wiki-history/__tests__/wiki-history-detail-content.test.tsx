import { TooltipProvider } from '@/components/ui/tooltip';
import { ArtifactKeys } from '@/hooks/use-knowledge-request';
import {
  useFetchWikiCommits,
  WikiHistoryKeys,
} from '@/hooks/use-wiki-history-request';
import type { IArtifact } from '@/interfaces/database/dataset';
import request from '@/utils/next-request';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import dayjs from 'dayjs';
import fs from 'fs';
import path from 'path';
import { Profiler, useEffect, useState } from 'react';
import { MemoryRouter, Route, Routes } from 'react-router';

import { WikiHistoryDetailContent } from '../wiki-history-detail-content';

/*
 * The lab wiki page with its version history, rendered with a real
 * QueryClient over the real request layers. Only the transports are stubbed:
 * the next-request axios adapter (history list and detail) and the global
 * fetch that the legacy umi-request instance calls (page read, save and the
 * reference documents). The lab hooks and services run as they are. The
 * history answers are the Go handler's own bodies
 * (internal/handler/testdata/wiki_commit_wire, asserted by
 * internal/handler/file_commit_wire_test.go).
 *
 * Stubbed UI, not under test: the Lexical editor (a textarea that shows
 * `readOnly` and can follow a wiki link), the resizable layout (ESM only) and
 * the reference document list (it pulls in the PDF drawer).
 */

jest.mock('@/routes', () => ({ Routes: {} }));

jest.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
  initReactI18next: { type: '3rdParty', init: () => {} },
}));

/** The page the editor's wiki link opens; F2d/F2e retarget it. */
const LinkTarget = { pageType: 'entity', slug: 'pier-nine' };
const mockLinkTarget = { ...LinkTarget };

jest.mock('@/components/markdown-editor', () => ({
  __esModule: true,
  default: (props: {
    content: string;
    readOnly?: boolean;
    onChange?: (value: string) => void;
    onWikiLinkClick?: (pageType: string, slug: string) => void;
  }) => (
    <div>
      <textarea
        data-testid="markdown-editor"
        readOnly={props.readOnly}
        value={props.content}
        onChange={(event) => props.onChange?.(event.target.value)}
      />
      <button
        type="button"
        onClick={() =>
          props.onWikiLinkClick?.(mockLinkTarget.pageType, mockLinkTarget.slug)
        }
      >
        follow-wiki-link
      </button>
    </div>
  ),
}));

jest.mock('@/components/ui/resizable', () => ({
  ResizablePanelGroup: ({ children }: { children: any }) => (
    <div>{children}</div>
  ),
  ResizablePanel: ({ children }: { children: any }) => <div>{children}</div>,
  ResizableHandle: () => null,
}));

jest.mock('@/components/next-message-item/reference-document-list', () => ({
  ReferenceDocumentList: ({ list }: { list: { doc_name: string }[] }) => (
    <ul data-testid="reference-documents">
      {list.map((doc) => (
        <li key={doc.doc_name}>{doc.doc_name}</li>
      ))}
    </ul>
  ),
}));

const WireDir = path.resolve(
  __dirname,
  '../../../../../../../internal/handler/testdata/wiki_commit_wire',
);
const readWire = (name: string) =>
  JSON.parse(fs.readFileSync(path.join(WireDir, name), 'utf8'));
const ListGolden = readWire('list.golden.json');
const DetailGolden = readWire('detail.golden.json');
const Detail = DetailGolden.data;

const DatasetId = 'kb-1';
const HistoryListUrl = `/api/v1/datasets/${DatasetId}/commits`;
const T = {
  history: 'knowledgeCompilation.version',
  historyTitle: 'knowledgeCompilation.versionHistory',
  export: 'knowledgeCompilation.export',
  commit: 'knowledgeCompilation.commit',
  cancel: 'common.cancel',
  confirm: 'common.confirm',
  commentsPlaceholder: 'knowledgeCompilation.versionContentPlaceholder',
  commentsRequired: 'knowledgeCompilation.versionContentRequired',
  confirmCommit: 'knowledgeCompilation.confirmCommit',
  fallbackError: 'message.requestError',
};

type Artifact = Pick<IArtifact, 'slug' | 'page_type' | 'title'>;
const Harbor: Artifact = {
  slug: 'harbor-lights',
  page_type: 'topic',
  title: 'Harbor lights',
};
const HarborBody = 'Live harbor body';

/** The history item of the golden detail: the list row the user picks. */
const DetailItem = {
  id: Detail.id,
  title: Detail.title,
  comments: Detail.comments,
  user_id: Detail.user_id,
  create_time: Detail.create_time,
  create_date: Detail.create_date,
  user_nickname: Detail.user_nickname,
};
const OtherCommit = {
  ...DetailItem,
  id: 'wc-other-0003',
  title: 'Lantern note added',
  comments: 'Second edit',
};
const OtherDetail = {
  ...Detail,
  ...OtherCommit,
  content_after: 'Other commit body',
  diff: '--- a\n+++ b\n@@ -1 +1 @@\n-old lantern\n+new lantern\n',
};

const listBody = (commits: unknown[]) => ({
  code: 0,
  message: 'Success',
  data: { total: commits.length, page: 1, page_size: 30, commits },
});

type Sent = { method: string; url: string; params?: any; body?: any };

let nextSent: Sent[] = [];
let legacySent: Sent[] = [];
let answerNext: (config: any) => any;
let pages: Record<
  string,
  {
    title: string;
    content: string;
    docs?: string[];
    /** Serve the page without the source_doc_ids field (D1). */
    omitDocs?: boolean;
  }
>;
let pageGate: Record<string, Promise<void> | undefined>;
let answerSave: () => any;
/** Runs after each commit of the page, with that commit's DOM in place (L1). */
let onCommit: () => void = () => {};

function deferred() {
  let resolve!: () => void;
  const promise = new Promise<void>((r) => {
    resolve = r;
  });
  return { promise, resolve };
}

function pageData(slug: string, pageType: string) {
  const entry = pages[`${pageType}/${slug}`];
  return {
    slug,
    page_type: pageType,
    title: entry?.title ?? '',
    content_md_rendered: entry?.content ?? '',
    ...(!entry?.omitDocs && { source_doc_ids: entry?.docs ?? [] }),
  };
}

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

const KnownDocuments = [
  { id: 'doc-1', name: 'pier-notes.pdf' },
  { id: 'doc-2', name: 'lantern-log.pdf' },
];

async function answerLegacy(url: string, init: any) {
  const pageMatch = url.match(/\/artifacts\/([^/?]+)\/([^/?]+)/);
  if (pageMatch) {
    const [, pageType, slug] = pageMatch;
    if ((init?.method ?? 'get').toLowerCase() === 'put') {
      return answerSave();
    }
    await pageGate[`${pageType}/${slug}`];
    return { code: 0, data: pageData(slug, pageType) };
  }
  if (url.includes('/documents')) {
    // Only the documents whose ids the request names (F4).
    const { searchParams } = new URL(url, 'http://localhost');
    const ids = [
      ...searchParams.getAll('ids'),
      ...searchParams.getAll('ids[]'),
    ];
    const docs = KnownDocuments.filter((doc) => ids.includes(doc.id));
    return { code: 0, data: { docs, total: docs.length } };
  }
  return { code: 0, data: null };
}

// The commit modal's textarea sizes itself with ResizeObserver (not in jsdom).
beforeAll(() => {
  (globalThis as any).ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
});

beforeEach(() => {
  Object.assign(mockLinkTarget, LinkTarget);
  nextSent = [];
  legacySent = [];
  onCommit = () => {};
  pages = {
    'topic/harbor-lights': { title: Harbor.title, content: HarborBody },
  };
  pageGate = {};
  answerSave = () => ({ code: 0, data: null });
  answerNext = (config) =>
    config.url === HistoryListUrl
      ? listBody([DetailItem, OtherCommit])
      : config.url.endsWith(`/${OtherDetail.id}`)
        ? { code: 0, data: OtherDetail }
        : DetailGolden;
  request.defaults.adapter = async (config: any) => {
    nextSent.push({
      method: config.method,
      url: config.url,
      params: config.params,
      body: config.data,
    });
    const body = await answerNext(config);
    return { data: body, status: 200, statusText: 'OK', headers: {}, config };
  };
  (globalThis as any).fetch = jest.fn(async (url: string, init: any) => {
    legacySent.push({
      method: (init?.method ?? 'get').toLowerCase(),
      url,
      params: Object.fromEntries(new URL(url, 'http://localhost').searchParams),
      body: init?.body,
    });
    return fakeFetchResponse(url, await answerLegacy(url, init));
  });
});

/** The test's handle on the parent's selection (R, L and F2 cells). */
const parent: {
  select: (artifact: Artifact) => void;
  leftPanelSelect: (artifact: Artifact) => void;
} = {
  select: () => {},
  leftPanelSelect: () => {},
};
const selectArtifact = (artifact: Artifact) => parent.select(artifact);
/** A left-panel select, as LlmWikiView's wrapper does it: select and count. */
const leftPanelSelect = (artifact: Artifact) =>
  parent.leftPanelSelect(artifact);

/**
 * The seam's caller: it feeds onSelectArtifact back, like LlmWikiView. The
 * wrapper marks each commit with the page the parent has selected (F2).
 */
function StatefulParent({ initial }: { initial: Artifact }) {
  const [artifact, setArtifact] = useState<Artifact>(initial);
  const [selectCount, setSelectCount] = useState(0);
  useEffect(() => {
    parent.select = setArtifact;
    parent.leftPanelSelect = (next) => {
      setArtifact(next);
      setSelectCount((count) => count + 1);
    };
  }, []);
  return (
    <div
      data-testid="selected-page"
      data-page={`${artifact.page_type}/${artifact.slug}`}
      data-select-count={selectCount}
    >
      <WikiHistoryDetailContent
        selectedArtifact={artifact as IArtifact}
        onSelectArtifact={setArtifact}
        leftPanelSelectCount={selectCount}
      />
    </div>
  );
}

/** A second commits-list observer, mounted beside the view (V3). */
function SiblingHistoryList({ artifact }: { artifact: Artifact }) {
  const { commits } = useFetchWikiCommits(artifact as IArtifact);
  return <div data-testid="sibling-list">{commits.length}</div>;
}

function renderView(
  initial: Artifact = Harbor,
  {
    queryClient = new QueryClient(),
    sibling = false,
  }: { queryClient?: QueryClient; sibling?: boolean } = {},
) {
  render(
    <QueryClientProvider client={queryClient}>
      <TooltipProvider>
        <MemoryRouter initialEntries={[`/dataset/${DatasetId}`]}>
          <Routes>
            <Route
              path="/dataset/:id"
              element={
                <>
                  <Profiler id="wiki-page" onRender={() => onCommit()}>
                    <StatefulParent initial={initial} />
                  </Profiler>
                  {sibling && <SiblingHistoryList artifact={initial} />}
                </>
              }
            />
          </Routes>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  );
  return queryClient;
}

const editor = () => screen.getByTestId('markdown-editor');
const historyListRequests = () =>
  nextSent.filter((sent) => sent.url === HistoryListUrl);
const pageReads = (pageType: string, slug: string) =>
  legacySent.filter(
    (sent) =>
      sent.method === 'get' &&
      sent.url.includes(`/artifacts/${pageType}/${slug}`),
  );
const saves = () => legacySent.filter((sent) => sent.method === 'put');
/**
 * The ids of each /documents read, sorted, read from the URL itself (the
 * recorded params keep one value per key).
 */
const documentIdSets = () =>
  legacySent
    .filter((sent) => sent.url.includes('/documents'))
    .map((sent) => {
      const { searchParams } = new URL(sent.url, 'http://localhost');
      return [
        ...searchParams.getAll('ids'),
        ...searchParams.getAll('ids[]'),
      ].sort();
    });

/** Every argument of the one history-list GET a page sends, `times` over. */
const historyListCalls = (pageType: string, slug: string, times: number) =>
  Array.from({ length: times }, () => ({
    method: 'get',
    url: HistoryListUrl,
    params: { slug: `${pageType}/${slug}` },
    body: undefined,
  }));

/** Every argument of the one save: the page in the path, the body in full. */
function expectOneSave(
  page: { pageType: string; slug: string },
  body: { content_md: string; comments: string },
) {
  expect(saves()).toHaveLength(1);
  const [save] = saves();
  expect({ ...save, body: JSON.parse(save.body) }).toStrictEqual({
    method: 'put',
    url: `/api/v1/datasets/${DatasetId}/artifacts/${page.pageType}/${page.slug}`,
    params: {},
    body,
  });
}

const flush = () =>
  act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 50));
  });

async function waitForLivePage(title: string, body: string) {
  expect(await screen.findByRole('heading', { name: title })).toBeVisible();
  await waitFor(() => expect(editor()).toHaveValue(body));
}

function openHistory() {
  fireEvent.click(screen.getByRole('button', { name: T.history }));
}

/** A history item: its accessible name starts with the commit title. */
const findHistoryItem = (title: string) =>
  screen.findByRole('button', { name: new RegExp(`^${title}`) });

async function openVersion(commit: { title: string }, content: string) {
  openHistory();
  fireEvent.click(await findHistoryItem(commit.title));
  await waitFor(() => expect(editor()).toHaveValue(content));
  expect(screen.getByTestId('wiki-version-badge')).toBeVisible();
}

function expectLiveView() {
  expect(screen.queryByTestId('wiki-version-badge')).toBeNull();
  expect(screen.queryByTestId('wiki-version-diff-panel')).toBeNull();
}

describe('W1: the history sheet renders the Go list golden', () => {
  it('shows each commit title, comments, author and formatted date', async () => {
    answerNext = () => ListGolden;
    renderView();
    await waitForLivePage(Harbor.title, HarborBody);

    openHistory();
    for (const commit of ListGolden.data.commits) {
      const item = await screen.findByRole('button', {
        name: new RegExp(commit.title),
      });
      expect(within(item).getByText(commit.title)).toBeVisible();
      expect(within(item).getByText(commit.comments)).toBeVisible();
      expect(within(item).getByText(commit.user_nickname)).toBeVisible();
      expect(
        within(item).getByText(
          dayjs(commit.create_time).format('YYYY-MM-DD HH:mm:ss'),
        ),
      ).toBeVisible();
    }
  });
});

describe('W2: the version view renders the Go detail golden', () => {
  it('shows content_after, the diff rows, the title badge and the comments heading', async () => {
    renderView();
    await waitForLivePage(Harbor.title, HarborBody);
    await openVersion(DetailItem, Detail.content_after);

    expect(nextSent).toStrictEqual([
      ...historyListCalls('topic', 'harbor-lights', 1),
      {
        method: 'get',
        url: `${HistoryListUrl}/${Detail.id}`,
        params: undefined,
        body: undefined,
      },
    ]);
    expect(editor()).toHaveValue(Detail.content_after);
    expect(screen.getByTestId('wiki-version-badge')).toHaveTextContent(
      Detail.title,
    );
    const panel = screen.getByTestId('wiki-version-diff-panel');
    expect(within(panel).getByRole('heading').textContent).toBe(
      Detail.comments,
    );
    const rows = Array.from(panel.querySelectorAll('[data-diff-type]')).map(
      (row) => [row.getAttribute('data-diff-type'), row.textContent],
    );
    expect(rows).toStrictEqual([
      ['removed', 'The ferry leaves from pier four.'],
      ['added', 'The ferry leaves from pier nine.'],
      ['added', 'Lanterns are lit at dusk.'],
    ]);
  });
});

describe('E1: a failed list read shows the error state, never an empty history', () => {
  const Item = ListGolden.data.commits[0];
  it.each([
    [
      'a non-zero code with no data',
      { code: 102, message: 'Workspace not found' },
      'Workspace not found',
    ],
    [
      'a non-zero code that carries a list',
      {
        code: 109,
        message: 'No authorization.',
        data: { total: 1, commits: [Item] },
      },
      'No authorization.',
    ],
    [
      'a body with no code and no message',
      { data: { total: 1, commits: [Item] } },
      T.fallbackError,
    ],
  ])('%s', async (_case, body, shown) => {
    answerNext = () => body;
    renderView();
    await waitForLivePage(Harbor.title, HarborBody);

    openHistory();
    expect(await screen.findByRole('alert')).toHaveTextContent(shown);
    expect(screen.getByRole('alert').textContent).toBe(shown);
    expect(screen.queryByText(Item.title)).toBeNull();
  });
});

describe('E2: a failed detail read shows the error state, never an empty editor', () => {
  it.each([
    [
      'a non-zero code with no data',
      { code: 102, message: 'Commit not found' },
      'Commit not found',
    ],
    [
      'a non-zero code that carries a detail',
      { code: 109, message: 'No authorization.', data: Detail },
      'No authorization.',
    ],
    ['a body with no code and no message', { data: Detail }, T.fallbackError],
  ])('%s', async (_case, body, shown) => {
    answerNext = (config) =>
      config.url === HistoryListUrl ? listBody([DetailItem]) : body;
    renderView();
    await waitForLivePage(Harbor.title, HarborBody);

    openHistory();
    fireEvent.click(await findHistoryItem(Detail.title));
    expect(await screen.findByRole('alert')).toHaveTextContent(shown);
    expect(screen.getByRole('alert').textContent).toBe(shown);
    expect(screen.queryByTestId('markdown-editor')).toBeNull();
    expect(screen.queryByTestId('wiki-version-diff-panel')).toBeNull();
  });
});

describe('V1: no version number', () => {
  it('a commit carrying a version renders no number', async () => {
    const numbered = { ...ListGolden.data.commits[0], version: 3 };
    answerNext = () => listBody([numbered]);
    renderView();
    await waitForLivePage(Harbor.title, HarborBody);

    openHistory();
    const item = await screen.findByRole('button', {
      name: new RegExp(numbered.title),
    });
    expect(within(item).queryByText('3')).toBeNull();
    expect(item.textContent).not.toMatch(/(^|\D)3(\D|$)/);
  });
});

describe('V2: read-only version view, editable live view', () => {
  it('the version view keeps the editor read-only and offers no save', async () => {
    renderView();
    await waitForLivePage(Harbor.title, HarborBody);
    await openVersion(DetailItem, Detail.content_after);

    expect(editor()).toHaveAttribute('readonly');
    fireEvent.change(editor(), { target: { value: 'edited in version' } });
    expect(screen.queryByRole('button', { name: T.commit })).toBeNull();
    expect(screen.queryByRole('button', { name: T.cancel })).toBeNull();
  });

  it('control: the live view is editable and an edit offers cancel and commit', async () => {
    renderView();
    await waitForLivePage(Harbor.title, HarborBody);

    expect(editor()).not.toHaveAttribute('readonly');
    fireEvent.change(editor(), { target: { value: 'edited live' } });
    expect(screen.getByRole('button', { name: T.commit })).toBeVisible();
    expect(screen.getByRole('button', { name: T.cancel })).toBeVisible();
  });
});

async function editAndOpenCommitModal(value: string) {
  fireEvent.change(editor(), { target: { value } });
  fireEvent.click(screen.getByRole('button', { name: T.commit }));
  return screen.findByRole('dialog');
}

describe('V3: save with comments refetches the history list', () => {
  it('a code-0 save sends the typed comments, refetches a mounted list, closes the modal and clears dirty', async () => {
    renderView(Harbor, { sibling: true });
    await waitForLivePage(Harbor.title, HarborBody);
    await waitFor(() => expect(historyListRequests()).toHaveLength(1));

    const dialog = await editAndOpenCommitModal('saved body');
    fireEvent.change(
      within(dialog).getByPlaceholderText(T.commentsPlaceholder),
      { target: { value: 'Fixed the pier number' } },
    );
    fireEvent.click(within(dialog).getByRole('button', { name: T.confirm }));

    await waitFor(() => expect(saves()).toHaveLength(1));
    expectOneSave(
      { pageType: 'topic', slug: 'harbor-lights' },
      { content_md: 'saved body', comments: 'Fixed the pier number' },
    );
    await waitFor(() => expect(historyListRequests()).toHaveLength(2));
    expect(historyListRequests()).toStrictEqual(
      historyListCalls('topic', 'harbor-lights', 2),
    );
    // RS1's control: a save that resolves on its own page closes the modal
    // and clears dirty.
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(screen.queryByRole('button', { name: T.commit })).toBeNull();
    expect(screen.queryByRole('button', { name: T.cancel })).toBeNull();
    expect(editor()).toHaveValue('saved body');
  });

  it('a non-zero save leaves the list alone and keeps the modal and the edits', async () => {
    answerSave = () => ({ code: 103, message: 'Save rejected' });
    renderView(Harbor, { sibling: true });
    await waitForLivePage(Harbor.title, HarborBody);
    await waitFor(() => expect(historyListRequests()).toHaveLength(1));

    const dialog = await editAndOpenCommitModal('rejected body');
    fireEvent.change(
      within(dialog).getByPlaceholderText(T.commentsPlaceholder),
      { target: { value: 'Will not land' } },
    );
    fireEvent.click(within(dialog).getByRole('button', { name: T.confirm }));

    await waitFor(() => expect(saves()).toHaveLength(1));
    expectOneSave(
      { pageType: 'topic', slug: 'harbor-lights' },
      { content_md: 'rejected body', comments: 'Will not land' },
    );
    await flush();
    expect(historyListRequests()).toStrictEqual(
      historyListCalls('topic', 'harbor-lights', 1),
    );
    expect(screen.getByRole('dialog')).toBeVisible();
    expect(editor()).toHaveValue('rejected body');
  });
});

describe('M1: the commit modal', () => {
  it('empty comments block the save', async () => {
    renderView();
    await waitForLivePage(Harbor.title, HarborBody);

    const dialog = await editAndOpenCommitModal('unsaved body');
    fireEvent.click(within(dialog).getByRole('button', { name: T.confirm }));

    expect(await within(dialog).findByText(T.commentsRequired)).toBeVisible();
    await flush();
    expect(saves()).toHaveLength(0);
  });

  it("the toolbar's cancel reverts the edits", async () => {
    renderView();
    await waitForLivePage(Harbor.title, HarborBody);

    fireEvent.change(editor(), { target: { value: 'discard me' } });
    fireEvent.click(screen.getByRole('button', { name: T.cancel }));

    expect(editor()).toHaveValue(HarborBody);
    expect(screen.queryByRole('button', { name: T.commit })).toBeNull();
  });
});

describe('S1: the history sheet loads lazily', () => {
  it('no list request before it opens; picking a commit closes it', async () => {
    const queryClient = new QueryClient();
    renderView(Harbor, { queryClient });
    await waitForLivePage(Harbor.title, HarborBody);
    await flush();
    expect(historyListRequests()).toHaveLength(0);

    openHistory();
    expect(
      await screen.findByRole('heading', { name: T.historyTitle }),
    ).toBeVisible();
    await waitFor(() => expect(historyListRequests()).toHaveLength(1));
    expect(historyListRequests()).toStrictEqual(
      historyListCalls('topic', 'harbor-lights', 1),
    );

    // The picked commit is cached, so no loading skeleton replaces the
    // toolbar (and the sheet in it): only the pick itself can close it.
    queryClient.setQueryData(
      WikiHistoryKeys.detail(DatasetId, Detail.id),
      Detail,
    );
    fireEvent.click(await findHistoryItem(Detail.title));
    await waitFor(() => expect(editor()).toHaveValue(Detail.content_after));
    expect(screen.queryByTestId('wiki-page-skeleton')).toBeNull();
    await waitFor(() =>
      expect(
        screen.queryByRole('heading', { name: T.historyTitle }),
      ).toBeNull(),
    );
  });
});

describe('R: a different page leaves the version view', () => {
  it('R1: a slug change returns to the live view', async () => {
    pages['topic/other-page'] = { title: 'Other page', content: 'Other body' };
    renderView();
    await waitForLivePage(Harbor.title, HarborBody);
    await openVersion(DetailItem, Detail.content_after);

    act(() =>
      selectArtifact({ slug: 'other-page', page_type: 'topic', title: '' }),
    );
    await waitForLivePage('Other page', 'Other body');
    expectLiveView();
  });

  it('R2: a page_type change alone returns to the live view and the save targets the new page_type', async () => {
    // Same title, other body: the save target is what tells the pages apart.
    pages['entity/harbor-lights'] = {
      title: Harbor.title,
      content: 'Entity body',
    };
    renderView();
    await waitForLivePage(Harbor.title, HarborBody);
    await openVersion(DetailItem, Detail.content_after);

    act(() =>
      selectArtifact({ slug: 'harbor-lights', page_type: 'entity', title: '' }),
    );
    await waitForLivePage(Harbor.title, 'Entity body');
    expectLiveView();

    const dialog = await editAndOpenCommitModal('entity edit');
    fireEvent.change(
      within(dialog).getByPlaceholderText(T.commentsPlaceholder),
      { target: { value: 'entity save' } },
    );
    fireEvent.click(within(dialog).getByRole('button', { name: T.confirm }));
    await waitFor(() => expect(saves()).toHaveLength(1));
    expectOneSave(
      { pageType: 'entity', slug: 'harbor-lights' },
      { content_md: 'entity edit', comments: 'entity save' },
    );
    // A save on the page switched to closes its modal and clears dirty. The
    // page's refetch serves unchanged content, so only the save itself can
    // clear dirty: the editor keeps the saved text.
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    await waitFor(() =>
      expect(pageReads('entity', 'harbor-lights')).toHaveLength(2),
    );
    await flush();
    expect(screen.queryByRole('button', { name: T.commit })).toBeNull();
    expect(screen.queryByRole('button', { name: T.cancel })).toBeNull();
    expect(editor()).toHaveValue('entity edit');
  });

  it('R2 live: a page_type change with identical content drops the edit', async () => {
    const queryClient = new QueryClient();
    pages['entity/harbor-lights'] = {
      title: Harbor.title,
      content: HarborBody,
    };
    renderView(Harbor, { queryClient });
    await waitForLivePage(Harbor.title, HarborBody);

    fireEvent.change(editor(), { target: { value: 'edit on topic' } });
    expect(screen.getByRole('button', { name: T.commit })).toBeVisible();

    // The entity page is cached with the same content; its refetch is held.
    queryClient.setQueryData(
      ArtifactKeys.detail(DatasetId, 'entity', 'harbor-lights'),
      pageData('harbor-lights', 'entity'),
    );
    pageGate['entity/harbor-lights'] = deferred().promise;
    act(() =>
      selectArtifact({ slug: 'harbor-lights', page_type: 'entity', title: '' }),
    );
    await waitFor(() =>
      expect(pageReads('entity', 'harbor-lights')).toHaveLength(1),
    );

    expect(editor()).toHaveValue(HarborBody);
    expect(screen.queryByRole('button', { name: T.commit })).toBeNull();
  });

  it('R3c control: a new object for the same page, with no left-panel select, keeps the version view', async () => {
    renderView();
    await waitForLivePage(Harbor.title, HarborBody);
    await openVersion(DetailItem, Detail.content_after);

    act(() => selectArtifact({ ...Harbor }));
    await flush();
    expect(screen.getByTestId('wiki-version-badge')).toBeVisible();
    expect(editor()).toHaveValue(Detail.content_after);
  });
});

function expectSkeleton() {
  expect(screen.getByTestId('wiki-page-skeleton')).toBeInTheDocument();
  expect(document.querySelector('section[aria-busy="true"]')).not.toBeNull();
}

describe('L: the loading guard hides the previous page or commit', () => {
  it('L1: an artifact switch over stale page data shows the skeleton only', async () => {
    const queryClient = new QueryClient();
    pages['topic/harbor-lights'].docs = ['doc-1', 'doc-2'];
    renderView(Harbor, { queryClient });
    await waitForLivePage(Harbor.title, HarborBody);
    expect(await screen.findByText('pier-notes.pdf')).toBeVisible();
    expect(screen.getByText('lantern-log.pdf')).toBeVisible();
    // The read names exactly the page's ids: both, and no other.
    expect(documentIdSets()).toStrictEqual([['doc-1', 'doc-2']]);

    // The next page's cache entry still holds the previous page; its fetch is held.
    queryClient.setQueryData(
      ArtifactKeys.detail(DatasetId, 'topic', 'next-page'),
      pageData('harbor-lights', 'topic'),
    );
    pages['topic/next-page'] = { title: 'Next page', content: 'Next body' };
    pageGate['topic/next-page'] = deferred().promise;
    // Every commit after the switch, not only the settled one, hides the
    // previous page.
    const commits: { heading: string | null; editor: boolean }[] = [];
    onCommit = () =>
      commits.push({
        heading: document.querySelector('h1')?.textContent ?? null,
        editor: !!screen.queryByTestId('markdown-editor'),
      });
    act(() =>
      selectArtifact({ slug: 'next-page', page_type: 'topic', title: '' }),
    );
    await waitFor(() =>
      expect(pageReads('topic', 'next-page')).toHaveLength(1),
    );
    onCommit = () => {};

    expect(commits.length).toBeGreaterThan(0);
    expect(commits).toStrictEqual(
      commits.map(() => ({ heading: null, editor: false })),
    );
    expectSkeleton();
    expect(screen.queryByRole('heading', { name: Harbor.title })).toBeNull();
    expect(screen.queryByTestId('markdown-editor')).toBeNull();
    expect(screen.queryByText('pier-notes.pdf')).toBeNull();
    expect(screen.queryByText('lantern-log.pdf')).toBeNull();
    expect(screen.queryByRole('button', { name: T.export })).toBeNull();
    expect(screen.queryByRole('button', { name: T.history })).toBeNull();
  });

  it('L2: a version switch over a stale commit shows the skeleton only', async () => {
    const queryClient = new QueryClient();
    const held = deferred();
    renderView(Harbor, { queryClient });
    await waitForLivePage(Harbor.title, HarborBody);
    await openVersion(DetailItem, Detail.content_after);

    // The other commit's cache entry still holds the open one; its fetch is held.
    queryClient.setQueryData(
      WikiHistoryKeys.detail(DatasetId, OtherCommit.id),
      Detail,
    );
    answerNext = async (config) => {
      if (config.url === HistoryListUrl) {
        return listBody([DetailItem, OtherCommit]);
      }
      await held.promise;
      return { code: 0, data: OtherDetail };
    };
    openHistory();
    fireEvent.click(await findHistoryItem(OtherCommit.title));
    await waitFor(() =>
      expect(
        nextSent.filter((sent) => sent.url.endsWith(`/${OtherCommit.id}`)),
      ).toHaveLength(1),
    );

    expectSkeleton();
    expect(screen.queryByTestId('markdown-editor')).toBeNull();
    expect(screen.queryByTestId('wiki-version-diff-panel')).toBeNull();
    expect(screen.queryByTestId('wiki-version-badge')).toBeNull();
  });

  it('L3 control: a refetch of the open commit or page shows no skeleton', async () => {
    const queryClient = new QueryClient();
    renderView(Harbor, { queryClient });
    await waitForLivePage(Harbor.title, HarborBody);

    pageGate['topic/harbor-lights'] = deferred().promise;
    act(() => {
      void queryClient.refetchQueries({
        queryKey: ArtifactKeys.detail(DatasetId, 'topic', 'harbor-lights'),
      });
    });
    await waitFor(() =>
      expect(pageReads('topic', 'harbor-lights')).toHaveLength(2),
    );
    expect(screen.queryByTestId('wiki-page-skeleton')).toBeNull();
    expect(editor()).toHaveValue(HarborBody);

    await openVersion(DetailItem, Detail.content_after);
    const held = deferred();
    answerNext = async () => {
      await held.promise;
      return DetailGolden;
    };
    act(() => {
      void queryClient.refetchQueries({
        queryKey: WikiHistoryKeys.detail(DatasetId, Detail.id),
      });
    });
    await waitFor(() =>
      expect(
        nextSent.filter((sent) => sent.url.endsWith(`/${Detail.id}`)),
      ).toHaveLength(2),
    );
    expect(screen.queryByTestId('wiki-page-skeleton')).toBeNull();
    expect(editor()).toHaveValue(Detail.content_after);
    expect(screen.getByTestId('wiki-version-badge')).toBeVisible();
  });
});

describe('D: a page without source documents reads none', () => {
  it.each<[string, { omitDocs?: boolean; docs?: string[] }]>([
    ['D1: the source_doc_ids field absent', { omitDocs: true }],
    ['D2: source_doc_ids empty', { docs: [] }],
  ])('%s', async (_case, shape) => {
    Object.assign(pages['topic/harbor-lights'], shape);
    expect('source_doc_ids' in pageData('harbor-lights', 'topic')).toBe(
      !shape.omitDocs,
    );
    renderView();
    await waitForLivePage(Harbor.title, HarborBody);
    await flush();

    expect({
      documentReads: documentIdSets(),
      referenceDocuments: Array.from(
        screen.queryByTestId('reference-documents')?.children ?? [],
        (item) => item.textContent,
      ),
    }).toStrictEqual({ documentReads: [], referenceDocuments: [] });
  });
});

describe('N1: navigation from the version view', () => {
  beforeEach(() => {
    pages['entity/pier-nine'] = { title: 'Pier nine', content: 'Pier body' };
  });

  it('a wiki-link click returns to the live view of the target page', async () => {
    renderView();
    await waitForLivePage(Harbor.title, HarborBody);
    await openVersion(DetailItem, Detail.content_after);

    fireEvent.click(screen.getByRole('button', { name: 'follow-wiki-link' }));
    await waitForLivePage('Pier nine', 'Pier body');
    expectLiveView();
  });

  it('Back returns to the live view of the previous page', async () => {
    renderView();
    await waitForLivePage(Harbor.title, HarborBody);
    fireEvent.click(screen.getByRole('button', { name: 'follow-wiki-link' }));
    await waitForLivePage('Pier nine', 'Pier body');
    await openVersion(DetailItem, Detail.content_after);

    fireEvent.click(screen.getByRole('button', { name: Harbor.title }));
    await waitForLivePage(Harbor.title, HarborBody);
    expectLiveView();
  });
});

describe('F2: no commit renders a new page with the previous page version', () => {
  type Shown = {
    page: string | null;
    selectCount: string | null;
    badge: boolean;
    diffPanel: boolean;
    editorText: string | null;
  };
  let commits: Shown[];

  /** Records every commit from now on (L1's Profiler harness). */
  function recordCommits() {
    commits = [];
    onCommit = () =>
      commits.push({
        page:
          screen.getByTestId('selected-page').getAttribute('data-page') ?? null,
        selectCount:
          screen
            .getByTestId('selected-page')
            .getAttribute('data-select-count') ?? null,
        badge: !!screen.queryByTestId('wiki-version-badge'),
        diffPanel: !!screen.queryByTestId('wiki-version-diff-panel'),
        editorText:
          (
            screen.queryByTestId(
              'markdown-editor',
            ) as HTMLTextAreaElement | null
          )?.value ?? null,
      });
  }

  /**
   * Every commit that rendered `page`: none shows the version badge, the diff
   * panel or (unless `editorText` is false) the version's content_after. One
   * comparison, so a red run shows each part.
   */
  function noVersionOn(page: string, { editorText = true } = {}) {
    onCommit = () => {};
    const onPage = commits.filter((shown) => shown.page === page);
    return {
      rendered: onPage.length > 0,
      versionState: onPage.map(({ badge, diffPanel }) => ({
        badge,
        diffPanel,
      })),
      ...(editorText && {
        versionText: onPage.filter(
          (shown) => shown.editorText === Detail.content_after,
        ).length,
      }),
    };
  }
  const NoVersion = (page: string, { editorText = true } = {}) => ({
    rendered: true,
    versionState: commits
      .filter((shown) => shown.page === page)
      .map(() => ({ badge: false, diffPanel: false })),
    ...(editorText && { versionText: 0 }),
  });

  /**
   * F2d-f: every commit since recordCommits(), which each cell arms right
   * before its one action, so each recorded commit comes after it. `keys`
   * lists the (page, left-panel select count) each commit rendered: it shows
   * exactly one key changed and that every recorded commit already carries
   * the new one. None of them may show the version.
   */
  function sinceAction({ editorText = true } = {}) {
    onCommit = () => {};
    return {
      rendered: commits.length > 0,
      keys: [
        ...new Set(
          commits.map((shown) => `${shown.page}#${shown.selectCount}`),
        ),
      ],
      versionState: commits.map(({ badge, diffPanel }) => ({
        badge,
        diffPanel,
      })),
      ...(editorText && {
        versionText: commits.filter(
          (shown) => shown.editorText === Detail.content_after,
        ).length,
      }),
    };
  }
  const NoVersionSince = (key: string, { editorText = true } = {}) => ({
    rendered: true,
    keys: [key],
    versionState: commits.map(() => ({ badge: false, diffPanel: false })),
    ...(editorText && { versionText: 0 }),
  });

  /** A loaded version view of Harbor with the history sheet open. */
  async function versionViewWithSheetOpen() {
    renderView();
    await waitForLivePage(Harbor.title, HarborBody);
    await openVersion(DetailItem, Detail.content_after);
    openHistory();
    expect(
      await screen.findByRole('heading', { name: T.historyTitle }),
    ).toBeVisible();
    await flush();
  }

  it.each([
    [
      'F2d: a wiki-link click to another slug of the same page_type',
      { pageType: 'topic', slug: 'lantern-row', title: 'Lantern row' },
    ],
    [
      'F2e: a wiki-link click to the same slug of another page_type',
      { pageType: 'entity', slug: Harbor.slug, title: 'Harbor entity' },
    ],
  ])(
    '%s, with the sheet open, renders no version and reads no history for it',
    async (_case, target) => {
      const targetPage = `${target.pageType}/${target.slug}`;
      pages[targetPage] = { title: target.title, content: 'Target body' };
      const held = deferred();
      pageGate[targetPage] = held.promise;
      Object.assign(mockLinkTarget, {
        pageType: target.pageType,
        slug: target.slug,
      });
      await versionViewWithSheetOpen();

      // One key changes: the slug (F2d) or the page_type (F2e); no
      // left-panel select, so the count stays 0.
      recordCommits();
      fireEvent.click(screen.getByRole('button', { name: 'follow-wiki-link' }));
      await waitFor(() =>
        expect(pageReads(target.pageType, target.slug)).toHaveLength(1),
      );
      await flush();

      expect({
        ...sinceAction(),
        historyReads: nextSent.filter(
          (sent) => sent.params?.slug === targetPage,
        ),
      }).toStrictEqual({
        ...NoVersionSince(`${targetPage}#0`),
        historyReads: [],
      });

      await act(async () => held.resolve());
      await waitForLivePage(target.title, 'Target body');
      expectLiveView();
    },
  );

  it('F2f: a left-panel re-select of the open page, with the sheet open, renders no version', async () => {
    await versionViewWithSheetOpen();

    // One key changes: the left-panel select count (0 -> 1); same page.
    recordCommits();
    act(() => leftPanelSelect({ ...Harbor }));
    await waitForLivePage(Harbor.title, HarborBody);
    await flush();

    // The page is cached, so it renders at once; the editor text is not
    // compared (the tag's useWikiEditor lag, as in F2c). The history list is
    // this page's own, which the live view reads too.
    expect(sinceAction({ editorText: false })).toStrictEqual(
      NoVersionSince('topic/harbor-lights#1', { editorText: false }),
    );
    expectLiveView();
  });

  it('F2a: a left-panel select of an uncached page, with the sheet open, renders no version and reads no history for it', async () => {
    pages['topic/next-page'] = { title: 'Next page', content: 'Next body' };
    const held = deferred();
    pageGate['topic/next-page'] = held.promise;
    renderView();
    await waitForLivePage(Harbor.title, HarborBody);
    await openVersion(DetailItem, Detail.content_after);
    openHistory();
    expect(
      await screen.findByRole('heading', { name: T.historyTitle }),
    ).toBeVisible();
    await flush();

    recordCommits();
    act(() =>
      leftPanelSelect({ slug: 'next-page', page_type: 'topic', title: '' }),
    );
    await waitFor(() =>
      expect(pageReads('topic', 'next-page')).toHaveLength(1),
    );
    await flush();

    expect({
      ...noVersionOn('topic/next-page'),
      historyReads: nextSent.filter(
        (sent) => sent.params?.slug === 'topic/next-page',
      ),
    }).toStrictEqual({ ...NoVersion('topic/next-page'), historyReads: [] });

    await act(async () => held.resolve());
    await waitForLivePage('Next page', 'Next body');
    expectLiveView();
  });

  it('F2b: a wiki-link click from the version view renders no version on the target page', async () => {
    pages['entity/pier-nine'] = { title: 'Pier nine', content: 'Pier body' };
    renderView();
    await waitForLivePage(Harbor.title, HarborBody);
    await openVersion(DetailItem, Detail.content_after);

    recordCommits();
    fireEvent.click(screen.getByRole('button', { name: 'follow-wiki-link' }));
    await waitForLivePage('Pier nine', 'Pier body');

    expect(noVersionOn('entity/pier-nine')).toStrictEqual(
      NoVersion('entity/pier-nine'),
    );
    expectLiveView();
  });

  it('F2c: Back from the version view renders no version on the previous page', async () => {
    pages['entity/pier-nine'] = { title: 'Pier nine', content: 'Pier body' };
    renderView();
    await waitForLivePage(Harbor.title, HarborBody);
    fireEvent.click(screen.getByRole('button', { name: 'follow-wiki-link' }));
    await waitForLivePage('Pier nine', 'Pier body');
    await openVersion(DetailItem, Detail.content_after);

    recordCommits();
    fireEvent.click(screen.getByRole('button', { name: Harbor.title }));
    await waitForLivePage(Harbor.title, HarborBody);

    // The previous page is cached, so it renders at once. The editor text is
    // not compared: the tag's useWikiEditor (compilation/hooks) copies the
    // content into its state in an effect, so the first commits of any cached
    // page switch still show the text the editor had before it.
    expect(
      noVersionOn('topic/harbor-lights', { editorText: false }),
    ).toStrictEqual(NoVersion('topic/harbor-lights', { editorText: false }));
    expectLiveView();
  });
});

describe('RS1: a save that resolves after a page switch leaves the new page alone (RC-576)', () => {
  it.each([
    [
      'another slug',
      { slug: 'other-page', page_type: 'topic', title: '' },
      { title: 'Other page', content: 'Other body' },
    ],
    [
      'the same slug with another page_type',
      { slug: 'harbor-lights', page_type: 'entity', title: '' },
      { title: 'Harbor entity', content: 'Entity body' },
    ],
  ])('%s', async (_case, next, nextPage) => {
    pages[`${next.page_type}/${next.slug}`] = nextPage;
    const held = deferred();
    answerSave = async () => {
      await held.promise;
      return { code: 0, data: null };
    };
    renderView(Harbor, { sibling: true });
    await waitForLivePage(Harbor.title, HarborBody);
    await waitFor(() => expect(historyListRequests()).toHaveLength(1));

    // Page A: the save is sent and held; the modal is dismissed.
    const saveDialog = await editAndOpenCommitModal('A edit');
    fireEvent.change(
      within(saveDialog).getByPlaceholderText(T.commentsPlaceholder),
      { target: { value: 'Save on A' } },
    );
    fireEvent.click(
      within(saveDialog).getByRole('button', { name: T.confirm }),
    );
    await waitFor(() => expect(saves()).toHaveLength(1));
    fireEvent.keyDown(window, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());

    // Page B: dirty, with its own commit modal open.
    act(() => leftPanelSelect(next));
    await waitForLivePage(nextPage.title, nextPage.content);
    await editAndOpenCommitModal('B edit');

    // A's save lands: A's history list (the sibling) is refetched.
    await act(async () => held.resolve());
    await waitFor(() =>
      expect(historyListRequests()).toStrictEqual(
        historyListCalls('topic', 'harbor-lights', 2),
      ),
    );
    await flush();

    expectOneSave(
      { pageType: 'topic', slug: 'harbor-lights' },
      { content_md: 'A edit', comments: 'Save on A' },
    );
    expect(screen.getByRole('dialog')).toBeVisible();
    expect(
      screen.getByRole('button', { name: T.commit, hidden: true }),
    ).toBeInTheDocument();
    expect(editor()).toHaveValue('B edit');
    expect(screen.getByTestId('selected-page').getAttribute('data-page')).toBe(
      `${next.page_type}/${next.slug}`,
    );
  });
});
