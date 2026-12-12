import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderHook, waitFor } from '@testing-library/react';
import React from 'react';
import { GenerateStatus, GenerateType, TraceType } from '@/constants/knowledge';

import {
  compilationRefetchInterval,
  DatasetGenerateKeys,
  FailedPollIntervalMs,
  type ITraceInfo,
  useGenerateStatus,
  useTraceRunData,
} from '../use-dataset-generate';

jest.mock('react-router', () => ({
  useParams: jest.fn(() => ({ id: 'kb1' })),
}));

jest.mock('@/services/knowledge-service', () => ({
  getDatasetCompilationStatus: jest.fn(),
}));

// use-dataset-generate imports agent-service (and transitively register-server /
// next-request / locales config that touch import.meta.env). Mock it so the
// status path under test doesn't pull in that module graph.
jest.mock('@/services/agent-service', () => ({
  __esModule: true,
  default: { cancelDataflow: jest.fn(), deletePipelineTask: jest.fn() },
}));

jest.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

import { getDatasetCompilationStatus } from '@/services/knowledge-service';

const mockStatus = jest.mocked(getDatasetCompilationStatus);

function makeWrapper(
  queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
    },
  }),
) {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const Wrapper = (props: { children: any }) =>
    React.createElement(
      QueryClientProvider,
      { client: queryClient },
      props.children,
    );
  return Wrapper;
}

describe('useTraceRunData (compile-status contract)', () => {
  beforeEach(() => {
    jest.clearAllMocks();
  });

  it('maps a successful status to the scheduler contract fields', async () => {
    mockStatus.mockResolvedValue({
      data: {
        code: 0,
        data: { state: 'running', inflight: 2, backlog: 1, error: '' },
      },
    } as never);

    const { result } = renderHook(
      () => useTraceRunData(GenerateType.Artifact),
      {
        wrapper: makeWrapper(),
      },
    );

    await waitFor(() => expect(result.current.isPending).toBe(false), {
      timeout: 5000,
    });

    const info = result.current.data;
    expect(info?.compilationState).toBe('running');
    expect(info?.inflight).toBe(2);
    expect(info?.backlog).toBe(1);
    expect(info?.compilationError).toBe('');
    // The trace type doubles as the backend `kind` alias, so each view's
    // status request is scoped to its own compile type.
    expect(mockStatus).toHaveBeenCalledWith('kb1', TraceType.Artifact);
  });

  it('scopes the timeline status request to the timeline kind', async () => {
    mockStatus.mockResolvedValue({
      data: { code: 0, data: { state: 'idle' } },
    } as never);

    const { result } = renderHook(
      () => useTraceRunData(GenerateType.Timeline),
      {
        wrapper: makeWrapper(),
      },
    );

    await waitFor(() => expect(result.current.isPending).toBe(false), {
      timeout: 5000,
    });

    expect(mockStatus).toHaveBeenCalledWith('kb1', 'timeline');
  });

  it('rejects a non-zero business code instead of mapping to idle', async () => {
    mockStatus.mockResolvedValue({
      data: { code: 1, message: 'no authorization', data: undefined },
    } as never);

    const { result } = renderHook(
      () => useTraceRunData(GenerateType.Artifact),
      {
        wrapper: makeWrapper(),
      },
    );

    // The query configures retry: 3 with a 1s delay, so the terminal error state
    // arrives after the retries drain.
    await waitFor(() => expect(result.current.isError).toBe(true), {
      timeout: 10000,
    });

    expect(result.current.error).toBeTruthy();
    // The error must not be silently treated as an idle/empty status.
    expect(result.current.data).toBeUndefined();
  });
});

// T22 (RC-649 design §2.3 item 9, OQ4 (a)): the display status follows the
// raw state, never the error, and a failed dataset keeps polling slowly.
describe('useGenerateStatus and polling (RC-649 T22)', () => {
  const statusOf = (data: Partial<ITraceInfo>) =>
    renderHook(() => useGenerateStatus(data as ITraceInfo)).result.current
      .status;

  it('T22 failed with an error maps to Failed', () => {
    expect(
      statusOf({
        compilationState: 'failed',
        compilationError: 'failed after 3 attempts: boom',
      }),
    ).toBe(GenerateStatus.Failed);
  });

  it('T22 failed without an error maps to Failed', () => {
    expect(statusOf({ compilationState: 'failed', compilationError: '' })).toBe(
      GenerateStatus.Failed,
    );
  });

  it('T22 running with an error maps to Running', () => {
    expect(
      statusOf({ compilationState: 'running', compilationError: 'boom' }),
    ).toBe(GenerateStatus.Running);
  });

  it('T22 pending with an error maps to Running', () => {
    expect(
      statusOf({ compilationState: 'pending', compilationError: 'boom' }),
    ).toBe(GenerateStatus.Running);
  });

  it('T22 completed maps to Completed', () => {
    expect(
      statusOf({ compilationState: 'completed', compilationError: '' }),
    ).toBe(GenerateStatus.Completed);
  });

  it('T22 failed polls at the slow interval', () => {
    expect(FailedPollIntervalMs).toBe(30000);
    expect(compilationRefetchInterval('failed')).toBe(FailedPollIntervalMs);
  });

  it('T22 pending and running poll at the normal interval', () => {
    expect(compilationRefetchInterval('pending')).toBe(5000);
    expect(compilationRefetchInterval('running')).toBe(5000);
    expect(compilationRefetchInterval('completed')).toBe(false);
    expect(compilationRefetchInterval('idle')).toBe(false);
    expect(compilationRefetchInterval(undefined)).toBe(false);
  });

  it('T22 the trace query polls a failed dataset at the slow interval', async () => {
    mockStatus.mockResolvedValue({
      data: {
        code: 0,
        data: { state: 'failed', error: 'failed after 3 attempts: boom' },
      },
    } as never);
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });

    const { result } = renderHook(
      () => useTraceRunData(GenerateType.Artifact),
      { wrapper: makeWrapper(queryClient) },
    );
    await waitFor(() => expect(result.current.isPending).toBe(false), {
      timeout: 5000,
    });

    // The mounted observer carries the refetchInterval the query polls with.
    const query = queryClient.getQueryCache().find<ITraceInfo>({
      queryKey: DatasetGenerateKeys.trace(GenerateType.Artifact, 'kb1', true),
    });
    expect(query?.state.data?.compilationState).toBe('failed');
    const observer = query?.observers[0];
    expect(observer).toBeDefined();
    const refetchInterval = observer!.options.refetchInterval;
    const interval =
      typeof refetchInterval === 'function'
        ? refetchInterval(query!)
        : refetchInterval;
    expect(interval).toBe(FailedPollIntervalMs);
  });
});
