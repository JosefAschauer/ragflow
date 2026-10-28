import { TooltipProvider } from '@/components/ui/tooltip';
import { KnowledgeBaseProvider } from '@/pages/dataset/contexts/knowledge-base-context';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import fs from 'node:fs';
import path from 'node:path';
import { MemoryRouter, Route, Routes } from 'react-router';
import ForkProfileDatasetSetting from '..';

/*
 * The fork settings form's save, end to end in the page: the detail's fork
 * config loads into the form, the save button validates and builds the body,
 * and the body updateKb receives equals the shared golden the Go route tests
 * run (internal/service/dataset/testdata).
 */

const mockUpdateKb = jest.fn();
const mockGetKbDetail = jest.fn();

// jsdom lacks the layout observers the slider and select primitives use.
class NoopResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??= NoopResizeObserver as never;

jest.mock('@/routes', () => ({ Routes: {} }));

jest.mock('@/services/knowledge-service', () => ({
  ...jest.requireActual('@/services/knowledge-service'),
  getKbDetail: (...args: unknown[]) => mockGetKbDetail(...args),
  updateKb: (...args: unknown[]) => mockUpdateKb(...args),
  listSymbolMaps: jest.fn(async () => ({ data: { code: 0, data: ['tcm'] } })),
}));

jest.mock('@/services/llm-service', () => ({
  __esModule: true,
  default: {
    ...jest.requireActual('@/services/llm-service').default,
    listAllAddedModels: jest.fn(async () => ({ data: { code: 0, data: [] } })),
  },
}));

const GoldenDir = path.resolve(
  __dirname,
  '../../../../../../../internal/service/dataset/testdata',
);

function readJson(file: string) {
  return JSON.parse(fs.readFileSync(file, 'utf8'));
}

async function renderAndSave(fixture: string) {
  const detail = readJson(path.join(__dirname, 'fixtures', fixture));
  mockGetKbDetail.mockResolvedValue({ data: { code: 0, data: detail } });
  mockUpdateKb.mockResolvedValue({ data: { code: 0 } });
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={[`/dataset/${detail.id}/setting`]}>
        <Routes>
          <Route
            path="/dataset/:id/setting"
            element={
              <TooltipProvider>
                <KnowledgeBaseProvider knowledgeBase={detail} loading={false}>
                  <ForkProfileDatasetSetting />
                </KnowledgeBaseProvider>
              </TooltipProvider>
            }
          />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  await screen.findByDisplayValue(detail.name);
  fireEvent.click(screen.getByTestId('ds-settings-page-save-btn'));
  await waitFor(() => expect(mockUpdateKb).toHaveBeenCalledTimes(1));
  return { detail, call: mockUpdateKb.mock.calls[0] };
}

describe('fork settings form save', () => {
  beforeEach(() => {
    mockUpdateKb.mockReset();
    mockGetKbDetail.mockReset();
  });

  it('sends the vision dataset golden, in the fork vocabulary', async () => {
    const { detail, call } = await renderAndSave('detail-vision.json');

    expect(call[0]).toBe(detail.id);
    expect(call[1]).toEqual(
      readJson(path.join(GoldenDir, 'fork_settings_update_vision.json')),
    );
    expect(call[1]).not.toHaveProperty('parser_id');
  });

  it('sends the book golden for a vision-off dataset', async () => {
    const { call } = await renderAndSave('detail-book.json');

    expect(call[1]).toEqual(
      readJson(path.join(GoldenDir, 'fork_settings_update_book.json')),
    );
    expect(call[1].chunk_method).toBe('book');
  });

  it('shows the run refusals of the stored settings under their controls', async () => {
    await renderAndSave('detail-book.json');

    // book is not the lab's naive method; DeepDOC is a local layout.
    expect(
      screen.getAllByTestId('ds-settings-run-refusal-parser'),
    ).toHaveLength(1);
    expect(
      screen.queryByTestId('ds-settings-run-refusal-llm_extras'),
    ).toBeNull();
  });
});
