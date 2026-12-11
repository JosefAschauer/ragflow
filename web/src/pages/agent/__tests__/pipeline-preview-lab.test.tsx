import { TooltipProvider } from '@/components/ui/tooltip';
import {
  act,
  fireEvent,
  render,
  renderHook,
  screen,
} from '@testing-library/react';
import { ReactNode } from 'react';
import { MemoryRouter, Route, Routes } from 'react-router';
import { useRunDataflow } from '../hooks/use-run-dataflow';
import { PipelinePreview } from '../pipeline-preview-lab';

const mockWarning = jest.fn();
const mockError = jest.fn();
const mockSaveGraph = jest.fn();
const mockSend = jest.fn();
const mockFindNodeByName = jest.fn();

jest.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

jest.mock('@/locales/config', () => ({
  __esModule: true,
  default: { t: (key: string) => key },
}));

jest.mock('@/components/ui/message', () => ({
  __esModule: true,
  default: {
    warning: (...args: unknown[]) => mockWarning(...args),
    error: (...args: unknown[]) => mockError(...args),
  },
}));

jest.mock('@/hooks/use-send-message', () => ({
  useSendMessageBySSE: () => ({ send: mockSend }),
}));

jest.mock('../hooks/use-save-graph', () => ({
  useSaveGraph: () => ({ saveGraph: mockSaveGraph, loading: false }),
}));

jest.mock('@/hooks/use-agent-request', () => ({
  useFetchAgent: () => ({ data: { title: 'Flow' } }),
  useFetchMessageTrace: () => ({
    data: undefined,
    loading: false,
    messageId: '',
    setMessageId: jest.fn(),
    isStopFetchTrace: false,
    setISStopFetchTrace: jest.fn(),
  }),
}));

jest.mock('../store', () => ({
  __esModule: true,
  default: (selector: (state: unknown) => unknown) =>
    selector({ findNodeByName: mockFindNodeByName }),
}));

jest.mock('@/pages/dataflow-result/pipeline-preview-result-lab', () => ({
  pipelinePreviewResultUrl: () => '/dataflow-result',
}));

jest.mock('../pipeline-run-sheet', () => ({
  __esModule: true,
  default: () => <div data-testid="pipeline-run-sheet" />,
}));

function inRoute(children: ReactNode) {
  return (
    <MemoryRouter initialEntries={['/agent/canvas-1']}>
      <TooltipProvider>
        <Routes>
          <Route path="/agent/:id" element={children} />
        </Routes>
      </TooltipProvider>
    </MemoryRouter>
  );
}

beforeEach(() => {
  jest.clearAllMocks();
});

// Pin (a): the lab Run button warns without a Tokenizer node and opens the
// run sheet with one.
describe('PipelinePreview (lab)', () => {
  it('warns flow.tokenizerRequired without a Tokenizer node', () => {
    mockFindNodeByName.mockReturnValue(undefined);
    render(inRoute(<PipelinePreview />));
    fireEvent.click(screen.getByTestId('agent-run'));
    expect(mockWarning).toHaveBeenCalledWith('flow.tokenizerRequired');
    expect(screen.queryByTestId('pipeline-run-sheet')).toBeNull();
  });

  it('opens the run sheet with a Tokenizer node', () => {
    mockFindNodeByName.mockReturnValue({ id: 'Tokenizer:0' });
    render(inRoute(<PipelinePreview />));
    fireEvent.click(screen.getByTestId('agent-run'));
    expect(mockWarning).not.toHaveBeenCalled();
    expect(screen.getByTestId('pipeline-run-sheet')).toBeTruthy();
  });
});

// Pin (c): run() saves the draft without autosave, posts the preview body,
// and on a failed run still surfaces the message_id (R5).
describe('useRunDataflow (lab)', () => {
  function setup() {
    const setMessageId = jest.fn();
    const showLogSheet = jest.fn();
    const { result } = renderHook(
      () => useRunDataflow({ showLogSheet, setMessageId }),
      { wrapper: ({ children }) => inRoute(children) },
    );
    return { result, setMessageId, showLogSheet };
  }

  const file = { file: [{ id: 'f1', name: 'doc.pdf' }] };

  it('saves without autosave, posts the preview body, reads the failure message_id', async () => {
    mockSaveGraph.mockResolvedValue({ code: 0 });
    mockSend.mockResolvedValue({
      response: { status: 200 },
      data: {
        code: 500,
        message: 'run failed',
        data: { message_id: 'm-fail' },
      },
    });
    const { result, setMessageId, showLogSheet } = setup();
    await act(async () => {
      await result.current.run(file);
    });
    expect(mockSaveGraph).toHaveBeenCalledWith();
    expect(mockSend).toHaveBeenCalledWith({
      agent_id: 'canvas-1',
      query: '',
      'openai-compatible': false,
      session_id: null,
      files: [file.file],
    });
    expect(showLogSheet).toHaveBeenCalled();
    expect(setMessageId).toHaveBeenNthCalledWith(1, '');
    expect(setMessageId).toHaveBeenLastCalledWith('m-fail');
    expect(mockError).toHaveBeenCalledWith('run failed');
  });

  it('sets the message_id of a successful run', async () => {
    mockSaveGraph.mockResolvedValue({ code: 0 });
    mockSend.mockResolvedValue({
      response: { status: 200 },
      data: { code: 0, data: { message_id: 'm-ok', chunks: [] } },
    });
    const { result, setMessageId } = setup();
    let returned: unknown;
    await act(async () => {
      returned = await result.current.run(file);
    });
    expect(returned).toBe('m-ok');
    expect(setMessageId).toHaveBeenLastCalledWith('m-ok');
  });
});
