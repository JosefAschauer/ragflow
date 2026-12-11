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
    // "View result" of the failed run carries this run's upload.
    expect(result.current.uploadedFileData).toEqual(file.file[0]);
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

  // Overlapping runs: run A is still in flight when run B is submitted. The
  // final message_id and upload must both be run B's, whatever order the
  // responses arrive in.
  describe('overlapping runs', () => {
    const fileA = { file: [{ id: 'fa', name: 'a.pdf' }] };
    const fileB = { file: [{ id: 'fb', name: 'b.pdf' }] };
    const ok = (id: string) => ({
      response: { status: 200 },
      data: { code: 0, data: { message_id: id, chunks: [] } },
    });

    async function overlap(order: 'B-then-A' | 'A-late-B-lost') {
      mockSaveGraph.mockResolvedValue({ code: 0 });
      const resolvers: Array<(v: unknown) => void> = [];
      mockSend.mockImplementation(
        () => new Promise((resolve) => resolvers.push(resolve)),
      );
      const ctx = setup();
      let runA: Promise<unknown> = Promise.resolve();
      let runB: Promise<unknown> = Promise.resolve();
      await act(async () => {
        runA = ctx.result.current.run(fileA);
        await Promise.resolve();
      });
      await act(async () => {
        runB = ctx.result.current.run(fileB);
        await Promise.resolve();
      });
      expect(resolvers).toHaveLength(2);
      await act(async () => {
        if (order === 'B-then-A') {
          resolvers[1](ok('m-B'));
          await runB;
          resolvers[0](ok('m-A'));
          await runA;
        } else {
          resolvers[0](ok('m-A'));
          await runA;
          resolvers[1](undefined);
          await runB;
        }
      });
      return ctx;
    }

    it('B resolves first, A late: message_id and upload are both B', async () => {
      const { result, setMessageId } = await overlap('B-then-A');
      expect(setMessageId).not.toHaveBeenCalledWith('m-A');
      expect(setMessageId).toHaveBeenLastCalledWith('m-B');
      expect(result.current.uploadedFileData).toEqual(fileB.file[0]);
    });

    it('A resolves while B is in flight and B is lost: A publishes nothing', async () => {
      const { result, setMessageId } = await overlap('A-late-B-lost');
      expect(setMessageId).not.toHaveBeenCalledWith('m-A');
      expect(setMessageId).toHaveBeenLastCalledWith('');
      expect(result.current.uploadedFileData).toEqual(fileB.file[0]);
    });
  });
});
