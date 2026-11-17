import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { useSaveDatasetOfKind } from '../use-save-dataset-of-kind';

/*
 * The create flow: the chosen form's body and kind reach the service
 * unchanged (the wire shape is pinned in services/__tests__), and only a
 * successful create navigates.
 */

const mockRequest = jest.fn();
const mockNavigate = jest.fn();

jest.mock('@/routes', () => ({ Routes: {} }));

jest.mock('@/services/fork-dataset-service', () => ({
  createDatasetOfKind: (...args: unknown[]) => mockRequest(...args),
}));

jest.mock('@/hooks/logic-hooks/navigate-hooks', () => ({
  useNavigatePage: () => ({
    navigateToDataset: (id: string) => () => mockNavigate(id),
  }),
}));

function setup() {
  const client = new QueryClient();
  const { result } = renderHook(() => useSaveDatasetOfKind(), {
    wrapper: ({ children }) => (
      <QueryClientProvider client={client}>
        <MemoryRouter>{children}</MemoryRouter>
      </QueryClientProvider>
    ),
  });
  return result;
}

describe('useSaveDatasetOfKind', () => {
  beforeEach(() => {
    mockRequest.mockReset();
    mockNavigate.mockReset();
    mockRequest.mockResolvedValue({
      data: { code: 0, data: { id: 'kb-new' } },
    });
  });

  it.each([
    [
      'upstream',
      { name: 'A', parse_type: 1, embedding_model: 'e', parser_id: 'general' },
    ],
    ['fork', { name: 'A', embedding_model: 'e', chunk_method: 'book' }],
  ] as const)(
    'hands the %s body unchanged with its kind to the service',
    async (kind, body) => {
      const result = setup();
      await act(() => result.current.onCreateOk(body, kind));

      expect(mockRequest).toHaveBeenCalledTimes(1);
      const [sentBody, sentKind] = mockRequest.mock.calls[0];
      expect(sentBody).toBe(body);
      expect(sentBody).toStrictEqual({ ...body });
      expect(sentKind).toBe(kind);
      expect(mockNavigate).toHaveBeenCalledWith('kb-new');
    },
  );

  it('stays on the page when the create is refused', async () => {
    mockRequest.mockResolvedValue({ data: { code: 101, message: 'no' } });
    const result = setup();
    await act(() => result.current.onCreateOk({ name: 'A' }, 'upstream'));

    expect(mockNavigate).not.toHaveBeenCalled();
  });
});
