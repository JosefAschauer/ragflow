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

// What the request carries on the wire: keys with undefined values drop out.
function wire(body: unknown) {
  return JSON.parse(JSON.stringify(body));
}

// Upstream's useUpdateKnowledge (db1cd5929): named fields, the parser config
// normalised to component-scoped keys unless it already is a pipeline config.
describe('useUpdateKnowledge (upstream)', () => {
  beforeEach(() => {
    mockUpdateKb.mockReset();
    mockUpdateKb.mockResolvedValue({ data: { code: 0 } });
  });

  it('sends a rename as the name alone on the wire', async () => {
    await setup()({ kb_id: 'kb-1', name: 'Renamed' });

    expect(mockUpdateKb.mock.calls[0][0]).toBe('kb-1');
    expect(wire(mockUpdateKb.mock.calls[0][1])).toStrictEqual({
      name: 'Renamed',
    });
  });

  it('moves flat parser keys onto their component nodes', async () => {
    await setup()({
      kb_id: 'kb-1',
      name: 'KB',
      parser_config: { chunk_token_num: 256, delimiter: '\n' },
    });

    expect(wire(mockUpdateKb.mock.calls[0][1]).parser_config).toStrictEqual({
      'GeneralChunker:SixApplesFall': { chunk_token_size: 256 },
    });
  });

  it('sends a pipeline parser config as it is', async () => {
    const parserConfig = {
      'Parser:Abc': { setups: { pdf: { parse_method: 'deepdoc' } } },
    };
    await setup()({ kb_id: 'kb-1', name: 'KB', parser_config: parserConfig });

    expect(mockUpdateKb.mock.calls[0][1].parser_config).toBe(parserConfig);
  });
});
