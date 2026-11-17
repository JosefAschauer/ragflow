import {
  useCreateKnowledge,
  useUpdateKnowledge,
} from '@/hooks/use-knowledge-request';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { useSaveDatasetOfKind } from '../use-save-dataset-of-kind';
import { useUpdateForkKnowledge } from '../use-update-fork-knowledge';

/*
 * The fork hooks invalidate exactly the query keys upstream's create and
 * update invalidate, so a fork create or save refreshes the same caches.
 */

jest.mock('@/routes', () => ({ Routes: {} }));

jest.mock('@/services/knowledge-service', () => {
  const actual = jest.requireActual('@/services/knowledge-service');
  const ok = async () => ({ data: { code: 0, data: { id: 'kb-new' } } });
  return {
    ...actual,
    __esModule: true,
    default: { ...actual.default, createKb: jest.fn(ok) },
    updateKb: jest.fn(ok),
  };
});

jest.mock('@/services/fork-dataset-service', () => ({
  createDatasetOfKind: jest.fn(async () => ({
    data: { code: 0, data: { id: 'kb-new' } },
  })),
}));

jest.mock('@/hooks/logic-hooks/navigate-hooks', () => ({
  useNavigatePage: () => ({ navigateToDataset: () => () => {} }),
}));

async function invalidatedBy<T>(
  useHook: () => T,
  run: (hook: T) => Promise<unknown>,
) {
  const client = new QueryClient();
  const spy = jest.spyOn(client, 'invalidateQueries');
  const { result } = renderHook(useHook, {
    wrapper: ({ children }) => (
      <QueryClientProvider client={client}>
        <MemoryRouter>{children}</MemoryRouter>
      </QueryClientProvider>
    ),
  });
  await act(() => run(result.current));
  return spy.mock.calls.map((call) => call[0]);
}

describe('ForkDatasetKeys', () => {
  it.each([true, false])(
    'update (list refresh %s): the keys upstream invalidates',
    async (shouldFetchList) => {
      const params = { kb_id: 'kb-1', name: 'A' };
      const upstream = await invalidatedBy(
        () => useUpdateKnowledge(shouldFetchList),
        (h) => h.saveKnowledgeConfiguration(params),
      );
      const fork = await invalidatedBy(
        () => useUpdateForkKnowledge(shouldFetchList),
        (h) => h.saveKnowledgeConfiguration(params),
      );

      expect(upstream).toHaveLength(2);
      expect(fork).toStrictEqual(upstream);
    },
  );

  it('create: the keys upstream invalidates', async () => {
    const body = { name: 'A' };
    const upstream = await invalidatedBy(useCreateKnowledge, (h) =>
      h.createKnowledge(body),
    );
    const fork = await invalidatedBy(useSaveDatasetOfKind, (h) =>
      h.onCreateOk(body, 'upstream'),
    );

    expect(upstream).toHaveLength(1);
    expect(fork).toStrictEqual(upstream);
  });
});
