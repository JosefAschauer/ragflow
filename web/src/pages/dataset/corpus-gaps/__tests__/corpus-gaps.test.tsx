import en from '@/locales/en';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import i18n from 'i18next';
import fs from 'node:fs';
import path from 'node:path';
import { I18nextProvider, initReactI18next } from 'react-i18next';
import { MemoryRouter, Route, Routes } from 'react-router';
import CorpusGaps from '..';

/*
 * The corpus gaps page on the Go R3 answers. The done answer is the Go
 * golden (internal/handler/fork_eval_test.go TestGetCoverageDoneGolden): the
 * exact response body GetCoverage serves for a run with every bucket cell.
 */

const mockGet = jest.fn();
const mockStart = jest.fn();

jest.mock('@/services/knowledge-service', () => ({
  getCorpusCoverage: (...args: unknown[]) => mockGet(...args),
  startCorpusCoverage: (...args: unknown[]) => mockStart(...args),
  listSymbolMaps: jest.fn(async () => ({
    data: { code: 0, data: ['music', 'tcm'] },
  })),
}));

const golden = JSON.parse(
  fs.readFileSync(
    path.resolve(
      __dirname,
      '../../../../../../internal/handler/testdata/coverage_get_done.json',
    ),
    'utf8',
  ),
);
const done = golden.data;

const answer = (data: unknown) => ({ data: { code: 0, data } });

const testI18n = i18n.createInstance();
testI18n.use(initReactI18next).init({
  lng: 'en',
  resources: { en },
  interpolation: { escapeValue: false },
});

function renderPage(retry: number | false = false) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry } },
  });
  render(
    <I18nextProvider i18n={testI18n}>
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={['/dataset/corpus-gaps/kb-1']}>
          <Routes>
            <Route path="/dataset/corpus-gaps/:id" element={<CorpusGaps />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    </I18nextProvider>,
  );
  return client;
}

const sections = () =>
  Array.from(document.querySelectorAll<HTMLElement>('[data-bucket]'));
const section = (name: string) =>
  document.querySelector<HTMLElement>(`[data-bucket="${name}"]`)!;
const cells = (concept: string) =>
  Array.from(
    document.querySelectorAll(`[data-concept="${concept}"] td`),
    (td) => td.textContent,
  );
const runButton = () => screen.getByRole('button');
const mapSelect = () => screen.getByLabelText('Symbol map');
const pick = (map: string) =>
  fireEvent.change(mapSelect(), { target: { value: map } });

// Answers each read by its map: '' is the Auto read.
function routeGet(answers: Record<string, unknown>) {
  mockGet.mockImplementation(async (_id: string, map: string) =>
    answer(answers[map]),
  );
}
const readsOf = (map: string) =>
  mockGet.mock.calls.filter(([, m]) => m === map).length;

const coverageKey = (map: string) => ['corpusCoverage', 'kb-1', map];

// The observers of one coverage key that run an interval now: enabled, with a
// positive refetchInterval for the query's current data (what QueryObserver
// computes in #computeRefetchInterval / #updateRefetchInterval).
function livePollers(client: QueryClient, map: string) {
  const query = client
    .getQueryCache()
    .find({ queryKey: coverageKey(map), exact: true });
  if (!query) return 0;
  return query.observers.filter((o) => {
    const { enabled, refetchInterval } = o.options;
    const on = typeof enabled === 'function' ? enabled(query) : enabled;
    const every =
      typeof refetchInterval === 'function'
        ? refetchInterval(query)
        : refetchInterval;
    return on !== false && typeof every === 'number' && every > 0;
  }).length;
}

const musicRow = {
  concept: 'mx',
  query: 'mq',
  best_rank: 1,
  matched: 'm',
  branch: 'text',
  branches: ['text'],
};
const musicRun = {
  status: 'done',
  done: 1,
  total: 1,
  symbol_map: 'music',
  summary: { absent: 0, weak: 0, covered: 1, unprobed: 0 },
  buckets: { absent: [], weak: [], covered: [musicRow], unprobed: [] },
};
const autoNone = { status: 'none', symbol_map: 'tcm' };

beforeEach(() => {
  jest.useRealTimers();
  mockGet.mockReset();
  mockStart.mockReset();
  mockStart.mockResolvedValue({ data: { code: 0, data: {} } });
});

describe('corpus gaps page', () => {
  it('P4: no run shows the empty state and no buckets', async () => {
    mockGet.mockResolvedValue(answer({ status: 'none' }));
    renderPage();
    expect(
      await screen.findByText(/Run the probe to see coverage/),
    ).toBeInTheDocument();
    expect(runButton()).toHaveTextContent('Run probe');
    await waitFor(() => expect(runButton()).toBeEnabled());
    expect(sections()).toHaveLength(0);
  });

  it('P13: Run stays disabled until the first read answers', async () => {
    let resolve: (v: unknown) => void = () => {};
    mockGet.mockReturnValue(new Promise((r) => (resolve = r)));
    renderPage();
    expect(runButton()).toBeDisabled();
    await act(async () => resolve(answer({ status: 'none' })));
    await waitFor(() => expect(runButton()).toBeEnabled());
  });

  it('P5: polls while running and stops once done', async () => {
    jest.useFakeTimers();
    mockGet
      .mockResolvedValueOnce(
        answer({ status: 'running', done: 3, total: 10, symbol_map: 'tcm' }),
      )
      .mockResolvedValue(answer(done));
    renderPage();
    await waitFor(() => expect(runButton()).toHaveTextContent('Probing… 3/10'));
    expect(runButton()).toBeDisabled();
    expect(mockGet).toHaveBeenCalledTimes(1);
    await act(async () => {
      jest.advanceTimersByTime(3000);
    });
    await waitFor(() => expect(sections()).toHaveLength(4));
    expect(mockGet).toHaveBeenCalledTimes(2);
    await act(async () => {
      jest.advanceTimersByTime(9000);
    });
    expect(mockGet).toHaveBeenCalledTimes(2);
    expect(runButton()).toHaveTextContent('Re-run');
  });

  // RC-237 prod finding 4: a GET's transient error keeps polling with the
  // last answer; a refusal ends the poll.
  it('P5b: a code-100 read while running keeps the run and the poll', async () => {
    jest.useFakeTimers();
    mockGet
      .mockResolvedValueOnce(
        answer({ status: 'running', done: 3, total: 10, symbol_map: 'tcm' }),
      )
      .mockResolvedValueOnce({ data: { code: 100, message: 'db blip' } })
      .mockResolvedValue(answer(done));
    renderPage();
    await waitFor(() => expect(runButton()).toHaveTextContent('Probing… 3/10'));
    await act(async () => {
      jest.advanceTimersByTime(3000);
    });
    await waitFor(() => expect(mockGet).toHaveBeenCalledTimes(2));
    expect(runButton()).toHaveTextContent('Probing… 3/10');
    await act(async () => {
      jest.advanceTimersByTime(3000);
    });
    await waitFor(() => expect(sections()).toHaveLength(4));
    expect(mockGet).toHaveBeenCalledTimes(3);
  });

  it('P5c: a network failure while running keeps the run and the poll', async () => {
    jest.useFakeTimers();
    mockGet
      .mockResolvedValueOnce(
        answer({ status: 'running', done: 3, total: 10, symbol_map: 'tcm' }),
      )
      // request.ts errorHandler's answer to a failed fetch.
      .mockResolvedValueOnce({ data: { code: 1999 } })
      .mockResolvedValue(answer(done));
    renderPage();
    await waitFor(() => expect(runButton()).toHaveTextContent('Probing… 3/10'));
    await act(async () => {
      jest.advanceTimersByTime(3000);
    });
    await waitFor(() => expect(mockGet).toHaveBeenCalledTimes(2));
    expect(runButton()).toHaveTextContent('Probing… 3/10');
    await act(async () => {
      jest.advanceTimersByTime(3000);
    });
    await waitFor(() => expect(sections()).toHaveLength(4));
    expect(mockGet).toHaveBeenCalledTimes(3);
  });

  it('P5d: a refusal (code 102) while running ends the poll', async () => {
    jest.useFakeTimers();
    mockGet
      .mockResolvedValueOnce(
        answer({ status: 'running', done: 3, total: 10, symbol_map: 'tcm' }),
      )
      .mockResolvedValue({ data: { code: 102, message: 'denied' } });
    renderPage();
    await waitFor(() => expect(runButton()).toHaveTextContent('Probing… 3/10'));
    await act(async () => {
      jest.advanceTimersByTime(3000);
    });
    await waitFor(() => expect(runButton()).toHaveTextContent('Run probe'));
    await act(async () => {
      jest.advanceTimersByTime(9000);
    });
    expect(mockGet).toHaveBeenCalledTimes(2);
  });

  it('P5e: a failed read is not retried under the app retry default', async () => {
    jest.useFakeTimers();
    mockGet.mockResolvedValue({ data: { code: 100, message: 'db blip' } });
    renderPage(2); // web/src/app.tsx QueryClient default
    await waitFor(() => expect(runButton()).toBeEnabled());
    // A first retry would come after 1 s; the next poll after 3 s.
    await act(async () => {
      jest.advanceTimersByTime(2500);
    });
    expect(mockGet).toHaveBeenCalledTimes(1);
  });

  // RC-233/237 design U5 (sol F6b, N3): a transient failure polls even with
  // nothing cached; a permanent one (4xx) does not.
  it('P5f: a code-100 first read with nothing cached still polls', async () => {
    jest.useFakeTimers();
    mockGet
      .mockResolvedValueOnce({ data: { code: 100, message: 'db blip' } })
      .mockResolvedValue(answer(done));
    const client = renderPage();
    await waitFor(() =>
      expect(client.getQueryState(coverageKey(''))?.status).toBe('error'),
    );
    await act(async () => {
      jest.advanceTimersByTime(3000);
    });
    await waitFor(() => expect(sections()).toHaveLength(4));
    expect(mockGet).toHaveBeenCalledTimes(2);
  });

  it('P5f: a failed refetch after a start while none is cached still polls', async () => {
    jest.useFakeTimers();
    mockGet
      .mockResolvedValueOnce(answer({ status: 'none' }))
      .mockResolvedValueOnce({ data: { code: 1999 } })
      .mockResolvedValue(
        answer({ status: 'running', done: 1, total: 10, symbol_map: 'tcm' }),
      );
    renderPage();
    await waitFor(() => expect(runButton()).toBeEnabled());
    fireEvent.click(runButton());
    await waitFor(() => expect(mockStart).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(mockGet).toHaveBeenCalledTimes(2));
    await act(async () => {
      jest.advanceTimersByTime(3000);
    });
    await waitFor(() => expect(runButton()).toHaveTextContent('Probing… 1/10'));
    expect(mockGet).toHaveBeenCalledTimes(3);
  });

  it('P5f: an HTTP 5xx first read polls, a 4xx does not', async () => {
    jest.useFakeTimers();
    // request.ts errorHandler resolves an HTTP error as the bare Response.
    mockGet
      .mockResolvedValueOnce({ status: 502 })
      .mockResolvedValueOnce({ status: 404 });
    const client = renderPage();
    const failed = (n: number) =>
      waitFor(() => {
        expect(client.getQueryState(coverageKey(''))?.errorUpdateCount).toBe(n);
      });
    await failed(1);
    await act(async () => {
      jest.advanceTimersByTime(3000);
    });
    await failed(2);
    await act(async () => {
      jest.advanceTimersByTime(9000);
    });
    expect(mockGet).toHaveBeenCalledTimes(2);
  });

  it('P5f: a 2xx with an unknown code is permanent and does not poll', async () => {
    jest.useFakeTimers();
    mockGet.mockResolvedValue({
      data: { code: 101, message: 'bad argument' },
      response: { status: 200 },
    });
    const client = renderPage();
    await waitFor(() =>
      expect(client.getQueryState(coverageKey(''))?.status).toBe('error'),
    );
    await act(async () => {
      jest.advanceTimersByTime(9000);
    });
    expect(mockGet).toHaveBeenCalledTimes(1);
  });

  it('P6: renders the four buckets in order with the summary counts', async () => {
    mockGet.mockResolvedValue(answer(done));
    renderPage();
    await waitFor(() => expect(sections()).toHaveLength(4));
    const order = ['absent', 'weak', 'covered', 'unprobed'];
    expect(sections().map((s) => s.dataset.bucket)).toEqual(order);
    let counted = 0;
    for (const name of order) {
      const n = done.summary[name];
      counted += n;
      expect(within(section(name)).getByRole('heading')).toHaveTextContent(
        `(${n})`,
      );
      for (const row of done.buckets[name]) {
        expect(
          section(name).querySelector(`[data-concept="${row.concept}"]`),
        ).not.toBeNull();
      }
    }
    expect(counted).toBe(done.total);
    expect(screen.getByText(/Unprobed — a probe query failed/)).toBeVisible();
    // The Auto option names the run's map from the answer's symbol_map.
    expect(
      screen.getByRole('option', { name: `Auto (${done.symbol_map})` }),
    ).toBeInTheDocument();
    expect(done.symbol_map).toBe('tcm');
  });

  it('P7: unprobed rows at rank 0 and with a successful deeper query', async () => {
    mockGet.mockResolvedValue(answer(done));
    renderPage();
    await waitFor(() => expect(sections()).toHaveLength(4));
    expect(cells('up0')).toEqual(['up0', 'up01', '—', '', '—', '1']);
    expect(cells('up7')).toEqual(['up7', 'up72', '7', 't', 'text', '1']);
  });

  it('P8, P10: covered rows show their failed queries and every branch', async () => {
    mockGet.mockResolvedValue(answer(done));
    renderPage();
    await waitFor(() => expect(sections()).toHaveLength(4));
    expect(cells('cvf')).toEqual(['cvf', 'cvf2', '2', 't', 'text', '1']);
    expect(cells('mb')).toEqual(['mb', 'mb2', '2', 'v', 'text, vision', '0']);
    expect(cells('ab')).toEqual(['ab', 'ab1']);
    expect(cells('wk')).toEqual(['wk', 'wk1', '5', 't', 'text']);
  });

  it('P9: the summary line counts the unprobed concepts and failed queries', async () => {
    mockGet.mockResolvedValue(answer(done));
    renderPage();
    expect(await screen.findByTestId('corpus-gaps-summary')).toHaveTextContent(
      `covered 3 · weak 1 · absent 1 · unprobed 2 · ${done.failed_queries} failed queries`,
    );
  });

  it('P11: an error run shows its error', async () => {
    mockGet.mockResolvedValue(
      answer({ status: 'error', error: 'boom', symbol_map: 'tcm' }),
    );
    renderPage();
    expect(await screen.findByText('⚠ boom')).toBeInTheDocument();
  });

  it('P12: a run persisted before the unprobed bucket still renders', async () => {
    const row = {
      concept: 'c',
      query: 'q',
      best_rank: 1,
      matched: 'm',
      branch: 'text',
      branches: ['text'],
    };
    mockGet.mockResolvedValue(
      answer({
        status: 'done',
        done: 1,
        total: 1,
        symbol_map: 'tcm',
        summary: { absent: 0, weak: 0, covered: 1 },
        buckets: { absent: [], weak: [], covered: [row] },
      }),
    );
    renderPage();
    const summary = await screen.findByTestId('corpus-gaps-summary');
    expect(summary.textContent).toBe(
      'covered 1 · weak 0 · absent 0 · unprobed 0',
    );
    expect(document.body.textContent).not.toMatch(/undefined|NaN/);
    expect(within(section('unprobed')).getByRole('heading')).toHaveTextContent(
      '(0)',
    );
    expect(cells('c')).toEqual(['c', 'q', '1', 'm', 'text', '0']);
  });

  it('P13: Run starts with Auto, then with the picked map', async () => {
    mockGet.mockResolvedValue(answer({ status: 'none' }));
    renderPage();
    await waitFor(() => expect(runButton()).toBeEnabled());
    fireEvent.click(runButton());
    await waitFor(() => expect(mockStart).toHaveBeenCalledWith('kb-1', ''));
    await screen.findByRole('option', { name: 'music' });
    fireEvent.change(screen.getByLabelText('Symbol map'), {
      target: { value: 'music' },
    });
    await waitFor(() => expect(mockGet).toHaveBeenCalledWith('kb-1', 'music'));
    await waitFor(() => expect(runButton()).toBeEnabled());
    fireEvent.click(runButton());
    await waitFor(() =>
      expect(mockStart).toHaveBeenLastCalledWith('kb-1', 'music'),
    );
  });
});

/*
 * RC-233: the Auto read answers the run of the map Auto resolves, and the
 * Auto label comes from that read, never from the run on display
 * (docs/develop/audits/rc233_auto_view_20261121/design.md, pins W1-W8).
 */
describe('corpus gaps Auto view', () => {
  it('W1: a named map on display keeps the Auto label on the map Auto resolves', async () => {
    routeGet({ '': done, music: musicRun });
    renderPage();
    await screen.findByRole('option', { name: 'Auto (tcm)' });
    await screen.findByRole('option', { name: 'music' });
    pick('music');
    await waitFor(() =>
      expect(cells('mx')).toEqual(['mx', 'mq', '1', 'm', 'text', '0']),
    );
    expect(cells('cvf')).toEqual([]);
    expect(
      screen.getByRole('option', { name: 'Auto (tcm)' }),
    ).toBeInTheDocument();
  });

  it('W2: a resolved Auto map with no run names the map and shows the empty state', async () => {
    routeGet({ '': autoNone });
    renderPage();
    expect(
      await screen.findByRole('option', { name: 'Auto (tcm)' }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Run the probe to see coverage/),
    ).toBeInTheDocument();
    expect(sections()).toHaveLength(0);
  });

  it('W3: an unresolved Auto map shows the reason and does not poll', async () => {
    jest.useFakeTimers();
    routeGet({ '': { status: 'none', auto_error: 'no map for this dataset' } });
    renderPage();
    expect(
      await screen.findByTestId('corpus-gaps-auto-error'),
    ).toHaveTextContent('no map for this dataset');
    expect(screen.queryByText(/Run the probe to see coverage/)).toBeNull();
    expect(sections()).toHaveLength(0);
    expect(
      screen.getByRole('option', { name: 'Auto (dataset domain)' }),
    ).toBeInTheDocument();
    await act(async () => {
      jest.advanceTimersByTime(9000);
    });
    expect(readsOf('')).toBe(1);
  });

  it('W4: a not-ready Auto read keeps polling until the run arrives', async () => {
    jest.useFakeTimers();
    mockGet
      .mockResolvedValueOnce(
        answer({
          status: 'none',
          auto_error: 'maps not ready',
          auto_ready: false,
        }),
      )
      .mockResolvedValue(answer(done));
    renderPage();
    expect(
      await screen.findByTestId('corpus-gaps-auto-error'),
    ).toHaveTextContent('maps not ready');
    await act(async () => {
      jest.advanceTimersByTime(3000);
    });
    await waitFor(() => expect(sections()).toHaveLength(4));
    expect(readsOf('')).toBe(2);
    expect(screen.queryByTestId('corpus-gaps-auto-error')).toBeNull();
    expect(
      screen.getByRole('option', { name: 'Auto (tcm)' }),
    ).toBeInTheDocument();
  });

  it('W4b: a code-100 read after a not-ready Auto read keeps polling', async () => {
    jest.useFakeTimers();
    mockGet
      .mockResolvedValueOnce(
        answer({
          status: 'none',
          auto_error: 'maps not ready',
          auto_ready: false,
        }),
      )
      .mockResolvedValueOnce({ data: { code: 100, message: 'db blip' } })
      .mockResolvedValue(answer(done));
    renderPage();
    expect(
      await screen.findByTestId('corpus-gaps-auto-error'),
    ).toHaveTextContent('maps not ready');
    await act(async () => {
      jest.advanceTimersByTime(3000);
    });
    await waitFor(() => expect(readsOf('')).toBe(2));
    expect(screen.getByTestId('corpus-gaps-auto-error')).toHaveTextContent(
      'maps not ready',
    );
    await act(async () => {
      jest.advanceTimersByTime(3000);
    });
    await waitFor(() => expect(sections()).toHaveLength(4));
    expect(readsOf('')).toBe(3);
  });

  it('W5: a running Auto run on display has exactly one live poller', async () => {
    routeGet({
      '': { status: 'running', done: 1, total: 4, symbol_map: 'tcm' },
    });
    const client = renderPage();
    await waitFor(() => expect(runButton()).toHaveTextContent('Probing… 1/4'));
    expect(livePollers(client, '')).toBe(1);
  });

  it('W6: with a named map on display only its run polls', async () => {
    const answers: Record<string, unknown> = {
      '': autoNone,
      music: { status: 'running', done: 1, total: 4, symbol_map: 'music' },
    };
    routeGet(answers);
    const client = renderPage();
    await screen.findByRole('option', { name: 'Auto (tcm)' });
    await screen.findByRole('option', { name: 'music' });
    pick('music');
    await waitFor(() => expect(runButton()).toHaveTextContent('Probing… 1/4'));
    // Another client starts the Auto map's run; Auto reads it.
    answers[''] = { status: 'running', done: 2, total: 9, symbol_map: 'tcm' };
    await act(() => client.refetchQueries({ queryKey: coverageKey('') }));
    expect(client.getQueryData(coverageKey(''))).toMatchObject({
      status: 'running',
    });
    expect(livePollers(client, '')).toBe(0);
    expect(livePollers(client, 'music')).toBe(1);
    // A hidden Auto does not poll on a not-ready answer either.
    answers[''] = {
      status: 'none',
      auto_error: 'not ready',
      auto_ready: false,
    };
    await act(() => client.refetchQueries({ queryKey: coverageKey('') }));
    expect(client.getQueryData(coverageKey(''))).toMatchObject({
      auto_ready: false,
    });
    expect(livePollers(client, '')).toBe(0);
  });

  it('W7a: a named start refetches the Auto and the named reads', async () => {
    routeGet({ '': autoNone, music: musicRun });
    renderPage();
    await screen.findByRole('option', { name: 'Auto (tcm)' });
    await screen.findByRole('option', { name: 'music' });
    pick('music');
    await waitFor(() => expect(cells('mx')).not.toEqual([]));
    await waitFor(() => expect(runButton()).toBeEnabled());
    const auto = readsOf('');
    const music = readsOf('music');
    fireEvent.click(runButton());
    await waitFor(() =>
      expect(mockStart).toHaveBeenCalledWith('kb-1', 'music'),
    );
    await waitFor(() => expect(readsOf('')).toBe(auto + 1));
    await waitFor(() => expect(readsOf('music')).toBe(music + 1));
  });

  it('W7b: an Auto start refetches the Auto read', async () => {
    routeGet({ '': autoNone });
    renderPage();
    await screen.findByRole('option', { name: 'Auto (tcm)' });
    await waitFor(() => expect(runButton()).toBeEnabled());
    expect(readsOf('')).toBe(1);
    fireEvent.click(runButton());
    await waitFor(() => expect(mockStart).toHaveBeenCalledWith('kb-1', ''));
    await waitFor(() => expect(readsOf('')).toBe(2));
  });

  it('W8: switching back to Auto reads a run started meanwhile', async () => {
    const answers: Record<string, unknown> = { '': autoNone, music: musicRun };
    routeGet(answers);
    renderPage();
    await screen.findByRole('option', { name: 'Auto (tcm)' });
    await screen.findByRole('option', { name: 'music' });
    pick('music');
    await waitFor(() => expect(cells('mx')).not.toEqual([]));
    expect(readsOf('')).toBe(1);
    // Another client runs the Auto map while the named map is shown.
    answers[''] = done;
    pick('');
    await waitFor(() => expect(sections()).toHaveLength(4));
    expect(cells('cvf')).not.toEqual([]);
    expect(cells('mx')).toEqual([]);
    expect(readsOf('')).toBe(2);
  });
});
