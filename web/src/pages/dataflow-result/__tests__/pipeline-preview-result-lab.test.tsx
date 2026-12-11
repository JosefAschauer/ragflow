import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { PipelinePreviewResult } from '../pipeline-preview-result-lab';
import {
  pipelinePreviewResultUrl,
  readPipelinePreviewSearchParams,
} from '../pipeline-preview-url-lab';

// Pin (d): the agent-run result view (W4) and its URL helper (W8).

const mockSetMessageId = jest.fn();
const mockTraceAgentIds: Array<string | undefined> = [];
let mockTraceData: unknown;

jest.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
  initReactI18next: { type: '3rdParty', init: () => undefined },
}));

jest.mock('@/hooks/use-agent-request', () => ({
  useFetchMessageTrace: (agentId?: string) => {
    mockTraceAgentIds.push(agentId);
    return {
      data: mockTraceData,
      setMessageId: mockSetMessageId,
      setISStopFetchTrace: jest.fn(),
    };
  },
}));

jest.mock('@/components/document-preview', () => ({
  __esModule: true,
  default: ({ url }: { url: string }) => (
    <div data-testid="document-preview" data-url={url} />
  ),
}));

jest.mock('@/components/document-preview/document-header', () => ({
  __esModule: true,
  default: ({ name }: { name: string }) => (
    <div data-testid="document-header">{name}</div>
  ),
}));

// The merged result DSL the END marker's trace[0] carries: File -> Parser,
// the Parser outputs one json item.
const resultDsl = {
  dsl: {
    components: {
      File: {
        downstream: ['Parser:0'],
        upstream: [],
        obj: { component_name: 'File', params: {} },
      },
      'Parser:0': {
        downstream: [],
        upstream: ['File'],
        obj: {
          component_name: 'Parser',
          params: {
            outputs: {
              output_format: { type: 'str', value: 'json' },
              json: {
                type: 'list',
                value: [{ text: 'preview chunk from the fixture' }],
              },
            },
          },
        },
      },
    },
    graph: { nodes: [] },
  },
};

const params = {
  messageId: 'msg-1',
  agentId: 'canvas-1',
  agentTitle: 'Flow & Co',
  documentId: 'file-1',
  createdBy: 'user-1',
  documentExtension: 'pdf',
  documentName: 'a=b#c&d.pdf',
  documentSize: '2048',
  documentCreatedAt: '1700000000',
};

function renderAt(url: string) {
  return render(
    <MemoryRouter initialEntries={[url]}>
      <PipelinePreviewResult fallback={<div data-testid="dataset-result" />} />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  jest.clearAllMocks();
  mockTraceAgentIds.length = 0;
  mockTraceData = [
    { component_id: 'Parser:0', trace: [{ message: 'done' }] },
    { component_id: 'END', trace: [resultDsl] },
  ];
});

describe('PipelinePreviewResult (lab)', () => {
  it('renders the agent result view from the END trace output', () => {
    renderAt(pipelinePreviewResultUrl(params));
    expect(screen.queryByTestId('dataset-result')).toBeNull();
    expect(mockTraceAgentIds).toContain('canvas-1');
    expect(mockSetMessageId).toHaveBeenCalledWith('msg-1');
    expect(screen.getByText(/preview chunk from the fixture/)).toBeTruthy();
    expect(screen.getByTestId('document-header').textContent).toBe(
      'a=b#c&d.pdf',
    );
    expect(
      screen.getByTestId('document-preview').getAttribute('data-url'),
    ).toContain('id=file-1&created_by=user-1');
  });

  it('renders the fallback without agent_id', () => {
    renderAt('/dataflow-result?id=log-1&knowledge_id=kb-1');
    expect(screen.getByTestId('dataset-result')).toBeTruthy();
    expect(mockSetMessageId).not.toHaveBeenCalled();
  });

  it('round-trips every param through the URL helper and the reader', () => {
    const url = pipelinePreviewResultUrl(params);
    const search = new URLSearchParams(url.slice(url.indexOf('?') + 1));
    expect(readPipelinePreviewSearchParams(search)).toEqual({
      ...params,
      isReadOnly: true,
    });
    expect(search.get('type')).toBe('dataflow');
  });
});
