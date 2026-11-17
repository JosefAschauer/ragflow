import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router';
import { useSaveDatasetSetting } from '../hooks';

/*
 * Upstream's settings save, page hook and upstream's useUpdateKnowledge
 * together: the body the update route receives for a built-in and for a
 * pipeline dataset.
 */

const mockUpdateKb = jest.fn();

jest.mock('@/routes', () => ({ Routes: {} }));

jest.mock('@/services/knowledge-service', () => ({
  ...jest.requireActual('@/services/knowledge-service'),
  updateKb: (...args: unknown[]) => mockUpdateKb(...args),
}));

jest.mock('@/pages/user-setting/data-source/constant', () => ({
  useDataSourceInfo: () => ({ dataSourceInfo: {} }),
}));

const values = {
  name: 'Manuals',
  description: 'Notes',
  permission: 'me',
  language: 'English',
  pagerank: 0,
  embedding_model: 'embed@instance@Provider',
  parser_id: 'general',
  pipeline_id: 'pipe-1',
  pipeline_version_id: 'ver-1',
  parser_config: {
    'Tokenizer:Abc': { fields: 'text' },
    chunk_token_num: 512,
  },
  connectors: [],
};

async function save(parseType: number) {
  const client = new QueryClient();
  const { result } = renderHook(() => useSaveDatasetSetting(), {
    wrapper: ({ children }) => (
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={['/dataset/kb-up/setting']}>
          <Routes>
            <Route path="/dataset/:id/setting" element={children} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    ),
  });
  await act(() =>
    result.current.handleSave({ ...values, parse_type: parseType } as never),
  );
  expect(mockUpdateKb).toHaveBeenCalledTimes(1);
  const [id, body] = mockUpdateKb.mock.calls[0];
  expect(id).toBe('kb-up');
  return JSON.parse(JSON.stringify(body));
}

const common = {
  name: 'Manuals',
  description: 'Notes',
  permission: 'me',
  language: 'English',
  pagerank: 0,
  embedding_model: 'embed@instance@Provider',
  parser_config: { 'Tokenizer:Abc': { fields: 'text' } },
  connectors: [],
};

describe('upstream settings save body', () => {
  beforeEach(() => {
    mockUpdateKb.mockReset();
    mockUpdateKb.mockResolvedValue({ data: { code: 0 } });
  });

  it('sends the built-in body: parser_id, no pipeline', async () => {
    expect(await save(1)).toStrictEqual({
      ...common,
      parse_type: 1,
      parser_id: 'general',
    });
  });

  it('sends the pipeline body: pipeline and version, no parser_id', async () => {
    expect(await save(2)).toStrictEqual({
      ...common,
      parse_type: 2,
      pipeline_id: 'pipe-1',
      pipeline_version_id: 'ver-1',
    });
  });
});
