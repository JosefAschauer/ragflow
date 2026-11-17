import api from '@/utils/api';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { useSaveDatasetOfKind } from '../use-save-dataset-of-kind';

/*
 * The create request: the chosen form's body goes out unchanged, the kind
 * travels as ?dataset_kind=, and only a successful create navigates.
 */

const mockRequest = jest.fn();
const mockNavigate = jest.fn();

jest.mock('@/routes', () => ({ Routes: {} }));

jest.mock('@/utils/request', () => ({
  __esModule: true,
  default: (...args: unknown[]) => mockRequest(...args),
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
    'posts the %s body unchanged with the kind in the query',
    async (kind, body) => {
      const result = setup();
      await act(() => result.current.onCreateOk(body, kind));

      expect(mockRequest).toHaveBeenCalledTimes(1);
      const [url, options] = mockRequest.mock.calls[0];
      expect(url).toBe(api.createKb);
      expect(options.method).toBe('post');
      expect(options.data).toBe(body);
      expect(options.data).toStrictEqual({ ...body });
      expect(options.params).toStrictEqual({ dataset_kind: kind });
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
