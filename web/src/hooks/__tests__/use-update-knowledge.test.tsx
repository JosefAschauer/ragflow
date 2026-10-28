import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderHook } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { useUpdateKnowledge } from '../use-knowledge-request';

const mockUpdateKb = jest.fn();

jest.mock('@/routes', () => ({ Routes: {} }));

jest.mock('@/services/knowledge-service', () => ({
  ...jest.requireActual('@/services/knowledge-service'),
  updateKb: (...args: unknown[]) => mockUpdateKb(...args),
}));

function setup() {
  const client = new QueryClient();
  const { result } = renderHook(() => useUpdateKnowledge(true), {
    wrapper: ({ children }) => (
      <QueryClientProvider client={client}>
        <MemoryRouter>{children}</MemoryRouter>
      </QueryClientProvider>
    ),
  });
  return result.current.saveKnowledgeConfiguration;
}

// useUpdateKnowledge sends the caller's body: the caller decides its shape
// (the fork settings form, the upstream page, the rename dialog).
describe('useUpdateKnowledge', () => {
  beforeEach(() => {
    mockUpdateKb.mockReset();
    mockUpdateKb.mockResolvedValue({ data: { code: 0 } });
  });

  it('sends a rename as the name alone', async () => {
    await setup()({ kb_id: 'kb-1', name: 'Renamed' });

    expect(mockUpdateKb).toHaveBeenCalledWith('kb-1', { name: 'Renamed' });
  });

  it('adds no name the caller did not send, and reshapes nothing', async () => {
    const body = {
      chunk_method: 'book',
      parser_config: { chunk_token_num: 512, ext: { llm_id: 'm' } },
    };
    await setup()({ kb_id: 'kb-1', ...body });

    expect(mockUpdateKb).toHaveBeenCalledTimes(1);
    expect(mockUpdateKb.mock.calls[0][1]).toStrictEqual(body);
    expect(mockUpdateKb.mock.calls[0][1]).not.toHaveProperty('name');
  });
});
