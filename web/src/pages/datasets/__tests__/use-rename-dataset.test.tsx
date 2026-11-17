import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook } from '@testing-library/react';
import fs from 'node:fs';
import path from 'node:path';
import { MemoryRouter } from 'react-router';
import { useRenameDataset } from '../use-rename-dataset';

/*
 * Rename from the datasets list: the row's fork_profile picks the update.
 * Both updates put the same {name} on the wire, so the pins tell them apart
 * by the body object updateKb receives: the fork update sends the caller's
 * body as it is; upstream's names its fields (undefined ones included).
 */

const mockUpdateKb = jest.fn();

jest.mock('@/routes', () => ({ Routes: {} }));

jest.mock('@/services/knowledge-service', () => ({
  ...jest.requireActual('@/services/knowledge-service'),
  updateKb: (...args: unknown[]) => mockUpdateKb(...args),
}));

async function rename(row: Record<string, string>) {
  const client = new QueryClient();
  const { result } = renderHook(() => useRenameDataset(), {
    wrapper: ({ children }) => (
      <QueryClientProvider client={client}>
        <MemoryRouter>{children}</MemoryRouter>
      </QueryClientProvider>
    ),
  });
  await act(() => result.current.showDatasetRenameModal(row as never));
  await act(() => result.current.onDatasetRenameOk('Renamed'));
  expect(mockUpdateKb).toHaveBeenCalledTimes(1);
  return mockUpdateKb.mock.calls[0];
}

describe('useRenameDataset', () => {
  beforeEach(() => {
    mockUpdateKb.mockReset();
    mockUpdateKb.mockResolvedValue({ data: { code: 0 } });
  });

  it('renames a fork dataset through the fork update: {name} as it is', async () => {
    const [id, body] = await rename({
      id: 'kb-fork',
      name: 'Old',
      fork_profile: 'fork-python-v1',
    });

    expect(id).toBe('kb-fork');
    expect(body).toStrictEqual({ name: 'Renamed' });
  });

  it("renames an upstream dataset through upstream's update", async () => {
    const [id, body] = await rename({ id: 'kb-up', name: 'Old' });

    expect(id).toBe('kb-up');
    // Upstream's named fields (db1cd5929 useUpdateKnowledge).
    expect(Object.keys(body)).toEqual(
      expect.arrayContaining([
        'name',
        'embedding_model',
        'chunk_method',
        'pipeline_id',
        'parser_config',
      ]),
    );
    // The wire body is the golden the Go update route runs.
    expect(JSON.parse(JSON.stringify(body))).toStrictEqual(
      JSON.parse(
        fs.readFileSync(
          path.resolve(
            __dirname,
            '../../../../../internal/service/dataset/testdata/upstream_rename.json',
          ),
          'utf8',
        ),
      ),
    );
  });
});
