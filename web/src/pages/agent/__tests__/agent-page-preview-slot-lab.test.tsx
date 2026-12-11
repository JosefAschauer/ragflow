import { render, screen } from '@testing-library/react';
import { ReactNode } from 'react';
import { MemoryRouter, Route, Routes } from 'react-router';
import Agent from '../index';

// Pin (b): the Agent page fills its pipeline slot with the lab preview (W3)
// and keeps the ordinary Run button on an agent canvas.

let mockIsPipeline = false;

function MockPassthrough({ children }: { children?: ReactNode }) {
  return <>{children}</>;
}

function MockNothing() {
  return null;
}

jest.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
  initReactI18next: { type: '3rdParty', init: () => undefined },
}));

jest.mock('../pipeline-preview-lab', () => ({
  PipelinePreview: () => <div data-testid="lab-pipeline-preview" />,
}));

jest.mock('../hooks/use-is-pipeline', () => ({
  useIsPipeline: () => mockIsPipeline,
}));
jest.mock('../hooks/use-is-webhook', () => ({ useIsWebhookMode: () => false }));
jest.mock('../hooks/use-save-graph', () => ({
  useSaveGraph: () => ({ saveGraph: jest.fn(), loading: false }),
  useSaveGraphBeforeOpeningDebugDrawer: () => ({ handleRun: jest.fn() }),
  useWatchAgentChange: () => '',
}));
jest.mock('../hooks/use-export-json', () => ({
  useHandleExportJsonFile: () => ({ handleExportJson: jest.fn() }),
}));
jest.mock('../hooks/use-build-dsl', () => ({
  useBuildDslData: () => ({ buildDslData: jest.fn() }),
}));
jest.mock('../hooks/use-canvas-checklist', () => ({
  useCanvasChecklist: () => ({ issues: [] }),
}));
jest.mock('../use-agent-history-manager', () => ({
  useAgentHistoryManager: () => undefined,
}));
jest.mock('@/hooks/use-agent-request', () => ({
  useFetchAgent: () => ({ data: { title: 'Flow', dsl: {} } }),
  useSaveAgent: () => ({ saveAgent: jest.fn(), loading: false }),
}));
jest.mock('@/components/embed-dialog', () => ({
  __esModule: true,
  default: MockNothing,
  defaultWidgetSettings: {},
}));
jest.mock('@/components/embed-dialog/use-show-embed-dialog', () => ({
  useShowEmbedModal: () => ({
    showEmbedModal: jest.fn(),
    hideEmbedModal: jest.fn(),
    embedVisible: false,
    beta: '',
  }),
}));
jest.mock('../canvas', () => ({ __esModule: true, default: MockNothing }));
jest.mock('../canvas/context', () => ({ DropdownProvider: MockPassthrough }));
jest.mock('../components/canvas-checklist', () => ({
  CanvasChecklist: MockNothing,
}));
jest.mock('../components/publish-confirm-dialog', () => ({
  PublishConfirmDialog: MockNothing,
}));
jest.mock('../gobal-variable-sheet', () => ({ GlobalParamSheet: MockNothing }));
jest.mock('../webhook-sheet', () => ({
  __esModule: true,
  default: MockNothing,
}));

function renderAgent() {
  return render(
    <MemoryRouter initialEntries={['/agent/canvas-1']}>
      <Routes>
        <Route path="/agent/:id" element={<Agent />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('Agent page preview slot (lab)', () => {
  it('renders the lab pipeline preview on a pipeline canvas', () => {
    mockIsPipeline = true;
    renderAgent();
    expect(screen.getByTestId('lab-pipeline-preview')).toBeTruthy();
    expect(screen.queryByTestId('agent-run')).toBeNull();
  });

  it('renders the ordinary Run button on an agent canvas', () => {
    mockIsPipeline = false;
    renderAgent();
    expect(screen.queryByTestId('lab-pipeline-preview')).toBeNull();
    expect(screen.getByTestId('agent-run')).toBeTruthy();
  });
});
