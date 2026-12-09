import request from '@/utils/next-request';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderHook, waitFor } from '@testing-library/react';
import fs from 'fs';
import path from 'path';
import { MemoryRouter, Route, Routes } from 'react-router';
import {
  useFetchWikiCommit,
  useFetchWikiCommits,
} from '../use-wiki-history-request';

/*
 * The wiki history query hooks over the real next-request axios instance
 * (only its adapter is stubbed) and a real QueryClient. The answers are the Go
 * handler's own bodies (internal/handler/testdata/wiki_commit_wire, written
 * and asserted by internal/handler/file_commit_wire_test.go).
 */

jest.mock('@/routes', () => ({ Routes: {} }));

const WireDir = path.resolve(
  __dirname,
  '../../../../internal/handler/testdata/wiki_commit_wire',
);
const readWire = (name: string) =>
  JSON.parse(fs.readFileSync(path.join(WireDir, name), 'utf8'));
const ListGolden = readWire('list.golden.json');
const DetailGolden = readWire('detail.golden.json');

const Artifact = { slug: 'harbor-lights', page_type: 'topic', title: '' };

let sent: any[] = [];
let answer: (config: any) => any;

/** Every argument a request carries on the wire. */
const requestArgs = (config: any) => ({
  method: config.method,
  url: config.url,
  params: config.params,
  data: config.data,
});

beforeEach(() => {
  sent = [];
  request.defaults.adapter = async (config: any) => {
    sent.push(config);
    return {
      data: answer(config),
      status: 200,
      statusText: 'OK',
      headers: {},
      config,
    };
  };
});

function wrapperFor(queryClient: QueryClient) {
  return function Wrapper({ children }: { children?: any }) {
    return (
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={['/dataset/kb-1']}>
          <Routes>
            <Route path="/dataset/:id" element={children} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    );
  };
}

describe('useFetchWikiCommits (W1)', () => {
  it('unwraps the Go list body: every commit and the total', async () => {
    answer = () => ListGolden;
    const { result } = renderHook(() => useFetchWikiCommits(Artifact), {
      wrapper: wrapperFor(new QueryClient()),
    });

    await waitFor(() => expect(result.current.commits).toHaveLength(2));
    expect(result.current.commits).toStrictEqual(ListGolden.data.commits);
    expect(result.current.total).toBe(ListGolden.data.total);
    expect(result.current.total).not.toBe(ListGolden.data.commits.length);
    expect(sent.map(requestArgs)).toStrictEqual([
      {
        method: 'get',
        url: '/api/v1/datasets/kb-1/commits',
        params: { slug: 'topic/harbor-lights' },
        data: undefined,
      },
    ]);
  });
});

describe('useFetchWikiCommit (W2)', () => {
  it('unwraps the Go detail body and keeps its id', async () => {
    answer = () => DetailGolden;
    const { result } = renderHook(
      () => useFetchWikiCommit(DetailGolden.data.id),
      { wrapper: wrapperFor(new QueryClient()) },
    );

    await waitFor(() => expect(result.current.data).toBeTruthy());
    expect(result.current.data?.id).toBe(DetailGolden.data.id);
    expect(result.current.data).toStrictEqual(DetailGolden.data);
    expect(sent.map(requestArgs)).toStrictEqual([
      {
        method: 'get',
        url: `/api/v1/datasets/kb-1/commits/${DetailGolden.data.id}`,
        params: undefined,
        data: undefined,
      },
    ]);
  });
});

describe('one request per failed read (E3)', () => {
  // The app's QueryClient retries twice (app.tsx); next-request toasts every
  // non-zero answer, so a retried denial would toast three times.
  const appLikeClient = () =>
    new QueryClient({
      defaultOptions: {
        queries: { refetchOnWindowFocus: false, retry: 2, retryDelay: 0 },
      },
    });
  const Denied = { code: 102, message: 'Workspace not found' };

  it('the list query asks once', async () => {
    answer = () => Denied;
    const { result } = renderHook(() => useFetchWikiCommits(Artifact), {
      wrapper: wrapperFor(appLikeClient()),
    });

    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(result.current.error?.message).toBe(Denied.message);
    expect(sent).toHaveLength(1);
  });

  it('the detail query asks once', async () => {
    answer = () => Denied;
    const { result } = renderHook(() => useFetchWikiCommit('wc-detail-0007'), {
      wrapper: wrapperFor(appLikeClient()),
    });

    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(result.current.error?.message).toBe(Denied.message);
    expect(sent).toHaveLength(1);
  });
});
