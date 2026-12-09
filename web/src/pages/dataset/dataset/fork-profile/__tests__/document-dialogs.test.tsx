import { TooltipProvider } from '@/components/ui/tooltip';
import { KnowledgeBaseProvider } from '@/pages/dataset/contexts/knowledge-base-context';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import omit from 'lodash/omit';
import fs from 'node:fs';
import path from 'node:path';
import { MemoryRouter, Route, Routes } from 'react-router';
import { DatasetTable } from '../../dataset-table';

/*
 * The fork-profile document dialogs, end to end through the documents table:
 * the dataset detail's fork_profile selects the fork chunk-method dialog and
 * the enrichment override entry, and the PATCH body changeDocumentParser
 * receives equals the shared golden the Go document route tests run
 * (internal/service/document/testdata).
 */

const mockChangeDocumentParser = jest.fn();
const mockGetKbDetail = jest.fn();

// jsdom lacks the layout observers the slider, select and command primitives use.
class NoopResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??= NoopResizeObserver as never;
Element.prototype.scrollIntoView ??= () => {};

jest.mock('@/routes', () => ({ Routes: {} }));
// The pipeline dialog drags the compilation-template graph (markdown editor ->
// mermaid ESM) into jsdom; these tests never open it.
jest.mock('@/components/document-pipeline-dialog', () => ({
  DocumentPipelineDialog: () => null,
}));
// The real module drags the compilation-template graph (markdown editor ->
// mermaid/lexical ESM) into jsdom; these tests never exercise parser_config
// validation.
jest.mock(
  '@/components/pipeline-operator-tabs/parser-config-validation',
  () => ({
    addParserConfigIssues: () => {},
  }),
);

jest.mock('@/services/knowledge-service', () => ({
  ...jest.requireActual('@/services/knowledge-service'),
  getKbDetail: (...args: unknown[]) => mockGetKbDetail(...args),
  changeDocumentParser: (...args: unknown[]) =>
    mockChangeDocumentParser(...args),
}));

const GoldenDir = path.resolve(
  __dirname,
  '../../../../../../../internal/service/document/testdata',
);

function readGolden(name: string) {
  return JSON.parse(fs.readFileSync(path.join(GoldenDir, name), 'utf8'));
}

// The wire shape: the body as JSON drops undefined keys.
function wire(value: unknown) {
  return JSON.parse(JSON.stringify(value));
}

const forkDetail = {
  id: 'kb-fork',
  name: 'Fork dataset',
  tenant_id: 'tenant-1',
  chunk_method: 'naive',
  fork_profile: 'fork',
  parser_config: {},
  fork_parser_config: { enable_vision_rag: false },
};

// The D5 stored shape: method naive (stored `general`), no task_page_size,
// empty pages, artifact keys and a legacy ext the dialog never sends.
const storedConfig = {
  layout_recognize: 'DeepDOC',
  chunk_token_num: 512,
  delimiter: '\n',
  auto_keywords: 0,
  auto_questions: 0,
  html4excel: false,
  pages: [],
  image_context_size: 2,
  table_context_size: 2,
  raptor: {
    use_raptor: false,
    prompt: 'Summarize the paragraphs.',
    max_token: 256,
    threshold: 0.1,
    max_cluster: 64,
    random_seed: 0,
  },
  enable_vision_rag: true,
  vision_batch_size: 1,
  vision_page_dpi: 144,
  artifact_enrichment_enabled: true,
  artifact_heading_prefix_enabled: false,
  vision_retrieval_id: 'jina-embeddings-v4@def@Jina',
  ext: { legacy_key: 'legacy' },
};

const baseDocument = {
  id: 'doc-1',
  dataset_id: 'kb-fork',
  name: 'manual.pdf',
  type: 'pdf',
  suffix: 'pdf',
  chunk_method: 'naive',
  pipeline_id: '',
  pipeline_name: '',
  progress: 0,
  chunk_count: 0,
  run: '0',
  status: '1',
  create_time: 0,
  update_time: 0,
  parser_config: storedConfig,
};

function renderTable(detail: Record<string, any>, document: any) {
  mockGetKbDetail.mockResolvedValue({ data: { code: 0, data: detail } });
  mockChangeDocumentParser.mockResolvedValue({ data: { code: 0 } });
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={[`/dataset/${detail.id}`]}>
        <Routes>
          <Route
            path="/dataset/:id"
            element={
              <TooltipProvider>
                <KnowledgeBaseProvider
                  knowledgeBase={detail as any}
                  loading={false}
                >
                  <DatasetTable
                    documents={[document]}
                    pagination={{ current: 1, pageSize: 10, total: 1 }}
                    setPagination={jest.fn()}
                    rowSelection={{}}
                    setRowSelection={jest.fn()}
                    showManageMetadataModal={jest.fn()}
                    loading={false}
                  />
                </KnowledgeBaseProvider>
              </TooltipProvider>
            }
          />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

async function waitForDetail() {
  await waitFor(() => expect(mockGetKbDetail).toHaveBeenCalled());
  // The detail query resolves before the table reads fork_profile.
  await waitFor(() =>
    expect(mockGetKbDetail.mock.results[0].value).resolves.toBeDefined(),
  );
}

async function openChunkMethodDialog(chunkMethodLabel: string) {
  // The parser button shows the method's label (rc3: "General", "Book") and
  // opens the dialog on click.
  const trigger = screen.getByRole('button', {
    name: new RegExp(`^${chunkMethodLabel}$`, 'i'),
  });
  fireEvent.click(trigger);
  return screen.findByRole('dialog');
}

// The row actions sit in a dropdown behind the "Action" more button; Radix
// opens it on ArrowDown (jsdom pointer events do not drive it).
function openActionMenu() {
  fireEvent.keyDown(screen.getByRole('button', { name: 'Action' }), {
    key: 'ArrowDown',
  });
}

async function saveChunkMethodDialog(dialog: HTMLElement) {
  fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }));
  await waitFor(() =>
    expect(mockChangeDocumentParser).toHaveBeenCalledTimes(1),
  );
  const [datasetId, documentId, body] = mockChangeDocumentParser.mock.calls[0];
  expect(datasetId).toBe('kb-fork');
  expect(documentId).toBe('doc-1');
  return body;
}

beforeEach(() => {
  mockChangeDocumentParser.mockReset();
  mockGetKbDetail.mockReset();
});

describe('fork chunk-method dialog through the documents table', () => {
  it('D3: saves the same method as the shared golden, no pipeline keys', async () => {
    renderTable(forkDetail, baseDocument);
    await waitForDetail();
    const dialog = await openChunkMethodDialog('general');
    await within(dialog).findByText('Vision batch size');
    const body = await saveChunkMethodDialog(dialog);

    expect(wire(body)).toEqual(
      readGolden('fork_document_patch_same_method.json'),
    );
    expect(body).not.toHaveProperty('pipeline_id');
    expect(body).not.toHaveProperty('parser_id');
    expect(body).not.toHaveProperty('parse_type');
  });

  it('D4: saves a method change to book as the shared golden', async () => {
    renderTable(forkDetail, baseDocument);
    await waitForDetail();
    const dialog = await openChunkMethodDialog('general');
    fireEvent.click(within(dialog).getByRole('combobox'));
    fireEvent.click(await screen.findByRole('option', { name: 'Book' }));
    const body = await saveChunkMethodDialog(dialog);

    expect(wire(body)).toEqual(readGolden('fork_document_patch_book.json'));
    expect(body.chunk_method).toBe('book');
    expect(body).not.toHaveProperty('pipeline_id');
  });

  it('D1: opens with the stored batch size and DPI', async () => {
    renderTable(forkDetail, baseDocument);
    await waitForDetail();
    const dialog = await openChunkMethodDialog('general');

    expect(
      await within(dialog).findByTestId('doc-parser-vision-batch-size'),
    ).toHaveValue(1);
    expect(
      within(dialog).getByTestId('doc-parser-vision-page-dpi'),
    ).toHaveValue(144);
  });

  it('D2: fills an absent task page size with 12', async () => {
    renderTable(forkDetail, baseDocument);
    await waitForDetail();
    const dialog = await openChunkMethodDialog('general');
    await within(dialog).findByText('Vision batch size');

    const taskPageSize = within(dialog)
      .getAllByRole('spinbutton')
      .find(
        (input) =>
          input.getAttribute('name') === 'parser_config.task_page_size',
      );
    expect(taskPageSize).toHaveValue(12);
  });

  const visionCases: Array<[string, Record<string, any>, boolean, boolean]> = [
    // [name, detail fork config, document flag, shown]
    [
      'D7: dataset fork config on, document flag absent',
      { enable_vision_rag: true },
      undefined as any,
      true,
    ],
    [
      'D7b: dataset off, document flag on',
      { enable_vision_rag: false },
      true,
      true,
    ],
    ['D7c: both off', { enable_vision_rag: false }, false, false],
  ];
  it.each(visionCases)('%s', async (_name, forkConfig, docFlag, shown) => {
    const rest = omit(storedConfig, 'enable_vision_rag');
    const parserConfig =
      docFlag === undefined ? rest : { ...rest, enable_vision_rag: docFlag };
    renderTable(
      {
        ...forkDetail,
        // The upstream column never carries the fork flag.
        parser_config: {},
        fork_parser_config: forkConfig,
      },
      { ...baseDocument, parser_config: parserConfig },
    );
    await waitForDetail();
    const dialog = await openChunkMethodDialog('general');
    await within(dialog).findByText('Page ranges', { exact: false });

    if (shown) {
      expect(
        within(dialog).getByTestId('doc-parser-vision-batch-size'),
      ).toBeInTheDocument();
    } else {
      expect(
        within(dialog).queryByTestId('doc-parser-vision-batch-size'),
      ).toBeNull();
    }
  });
});

describe('fork chunk-method dialog run refusals (D9, D9b)', () => {
  async function openWith(config: Record<string, any>, method = 'naive') {
    renderTable(forkDetail, {
      ...baseDocument,
      chunk_method: method,
      parser_config: { ...storedConfig, ...config },
    });
    await waitForDetail();
    return openChunkMethodDialog(method === 'naive' ? 'general' : method);
  }

  it('shows no note for the stored naive DeepDOC defaults', async () => {
    const dialog = await openWith({});
    await within(dialog).findByText('Vision batch size');
    expect(within(dialog).queryByTestId(/ds-settings-run-refusal-/)).toBeNull();
  });

  it('auto keywords: no refusal note (the lab parse runs them)', async () => {
    const dialog = await openWith({ auto_keywords: 3 });
    await within(dialog).findByText('Vision batch size');
    expect(within(dialog).queryByTestId(/ds-settings-run-refusal-/)).toBeNull();
  });

  it('children delimiter: parent_chunks', async () => {
    const dialog = await openWith({
      enable_children: true,
      children_delimiter: '\n\n',
    });
    expect(
      await within(dialog).findByTestId(
        'ds-settings-run-refusal-parent_chunks',
      ),
    ).toBeInTheDocument();
  });

  it('method book: parser', async () => {
    const dialog = await openWith({}, 'book');
    expect(
      await within(dialog).findByTestId('ds-settings-run-refusal-parser'),
    ).toBeInTheDocument();
  });

  it('layout MinerU: parser', async () => {
    const dialog = await openWith({ layout_recognize: 'MinerU' });
    expect(
      await within(dialog).findByTestId('ds-settings-run-refusal-parser'),
    ).toBeInTheDocument();
  });

  it('D9b: raptor.use_raptor on shows no note', async () => {
    const dialog = await openWith({
      raptor: { ...storedConfig.raptor, use_raptor: true },
    });
    await within(dialog).findByText('Vision batch size');
    expect(within(dialog).queryByTestId(/ds-settings-run-refusal-/)).toBeNull();
  });
});

describe('enrichment override through the documents table', () => {
  async function saveOverride(config: Record<string, any>) {
    const rest = omit(storedConfig, [
      'artifact_enrichment_enabled',
      'artifact_heading_prefix_enabled',
    ]);
    renderTable(forkDetail, {
      ...baseDocument,
      parser_config: { ...rest, ...config },
    });
    await waitForDetail();
    openActionMenu();
    fireEvent.click(await screen.findByTestId('document-enrichment-override'));
    fireEvent.click(await screen.findByTestId('enrichment-override-save'));
    await waitFor(() =>
      expect(mockChangeDocumentParser).toHaveBeenCalledTimes(1),
    );
    return mockChangeDocumentParser.mock.calls[0][2];
  }

  it('E1: enrichment ON, heading INHERIT is the shared golden', async () => {
    const body = await saveOverride({ artifact_enrichment_enabled: true });

    expect(wire(body)).toEqual(
      readGolden('fork_document_patch_enrichment_override.json'),
    );
    expect(body).not.toHaveProperty('chunk_method');
    expect(body).not.toHaveProperty('pipeline_id');
  });

  it('E1: enrichment OFF, heading ON stores both, resets the VLM only', async () => {
    const body = await saveOverride({
      artifact_enrichment_enabled: false,
      artifact_heading_prefix_enabled: true,
    });

    expect(wire(body)).toEqual({
      parser_config: {
        artifact_enrichment_enabled: false,
        artifact_heading_prefix_enabled: true,
        ext: {},
      },
      parser_config_reset_keys: ['artifact_enrichment_vlm_model'],
    });
  });

  it('E1: both INHERIT resets both keys and the VLM', async () => {
    const body = await saveOverride({});

    expect(wire(body)).toEqual({
      parser_config: { ext: {} },
      parser_config_reset_keys: [
        'artifact_enrichment_enabled',
        'artifact_heading_prefix_enabled',
        'artifact_enrichment_vlm_model',
      ],
    });
  });

  it('E2: the lab runs artifact enrichment, so the dialog shows no run refusal', async () => {
    renderTable(
      {
        ...forkDetail,
        fork_parser_config: { artifact_enrichment_enabled: true },
      },
      { ...baseDocument, parser_config: {} },
    );
    await waitForDetail();
    openActionMenu();
    fireEvent.click(await screen.findByTestId('document-enrichment-override'));
    const modal = await screen.findByTestId('enrichment-override-modal');

    expect(
      within(modal).queryByTestId(
        'ds-settings-run-refusal-artifact_enrichment',
      ),
    ).toBeNull();
    expect(
      within(modal).queryByTestId(
        'ds-settings-run-refusal-artifact_heading_prefix',
      ),
    ).toBeNull();
  });

  it('E2: INHERIT under a dataset with enrichment and heading prefix on shows the heading-prefix refusal', async () => {
    renderTable(
      {
        ...forkDetail,
        fork_parser_config: {
          artifact_enrichment_enabled: true,
          artifact_heading_prefix_enabled: true,
        },
      },
      { ...baseDocument, parser_config: {} },
    );
    await waitForDetail();
    openActionMenu();
    fireEvent.click(await screen.findByTestId('document-enrichment-override'));
    const modal = await screen.findByTestId('enrichment-override-modal');

    expect(
      within(modal).getByTestId(
        'ds-settings-run-refusal-artifact_heading_prefix',
      ),
    ).toBeInTheDocument();
  });

  it('E2: a document enrichment opt-out lifts the heading-prefix refusal', async () => {
    renderTable(
      {
        ...forkDetail,
        fork_parser_config: {
          artifact_enrichment_enabled: true,
          artifact_heading_prefix_enabled: true,
        },
      },
      {
        ...baseDocument,
        parser_config: { artifact_enrichment_enabled: false },
      },
    );
    await waitForDetail();
    openActionMenu();
    fireEvent.click(await screen.findByTestId('document-enrichment-override'));
    const modal = await screen.findByTestId('enrichment-override-modal');

    expect(
      within(modal).queryByTestId(
        'ds-settings-run-refusal-artifact_heading_prefix',
      ),
    ).toBeNull();
  });

  it('E2: a document ON does not override an explicit dataset enrichment OFF', async () => {
    renderTable(
      {
        ...forkDetail,
        fork_parser_config: {
          artifact_enrichment_enabled: false,
          artifact_heading_prefix_enabled: true,
        },
      },
      {
        ...baseDocument,
        parser_config: {
          artifact_enrichment_enabled: true,
          artifact_heading_prefix_enabled: true,
        },
      },
    );
    await waitForDetail();
    openActionMenu();
    fireEvent.click(await screen.findByTestId('document-enrichment-override'));
    const modal = await screen.findByTestId('enrichment-override-modal');

    expect(
      within(modal).queryByTestId(
        'ds-settings-run-refusal-artifact_heading_prefix',
      ),
    ).toBeNull();
  });

  it('E3: a dataset without fork_profile has no override entry', async () => {
    const detail = omit(forkDetail, 'fork_profile');
    renderTable(detail, baseDocument);
    await waitForDetail();
    await screen.findByRole('button', { name: 'General' });
    openActionMenu();
    // The menu is open: its info item renders, the override item does not.
    expect(
      await screen.findByRole('menuitem', { name: 'Info' }),
    ).toBeInTheDocument();

    expect(screen.queryByTestId('document-enrichment-override')).toBeNull();
  });
});
