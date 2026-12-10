import { TooltipProvider } from '@/components/ui/tooltip';
import { DatasetKindCreatingDialog } from '@/pages/dataset/setting/fork-profile/dataset-kind-creating-dialog';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { MemoryRouter } from 'react-router';

/*
 * The datasets page's create dialog: the user picks the dataset kind, fills
 * that kind's form, and the dialog's Save button submits the form's values
 * unchanged with the chosen kind. Every body is a golden the Go route tests
 * run (internal/service/dataset/testdata): the fork create, and upstream's
 * built-in and pipeline creates as upstream's form sends them in this build
 * (goldens taken at db1cd5929; v1.1.0's form sends the same bodies, as its
 * only addition, an `@/ee` parser_config, is absent under the ee-stub).
 */

jest.mock('@/routes', () => ({ Routes: {} }));

class NoopResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??= NoopResizeObserver as never;
Element.prototype.scrollIntoView ??= () => {};

const mockDefaults = {
  embd_id: 'jinaai/jina-embeddings-v4@jina-runtime@HuggingFace',
};
const mockTenant = {
  data: { parser_ids: 'naive:General,book:Book' },
  loading: false,
};

jest.mock('@/hooks/use-llm-request', () => ({
  ...jest.requireActual('@/hooks/use-llm-request'),
  useFetchDefaultModelDictionary: () => mockDefaults,
}));

jest.mock('@/hooks/use-user-setting-request', () => ({
  ...jest.requireActual('@/hooks/use-user-setting-request'),
  useFetchTenantInfo: () => mockTenant,
}));

jest.mock('@/services/llm-service', () => ({
  __esModule: true,
  default: {
    ...jest.requireActual('@/services/llm-service').default,
    listAllAddedModels: jest.fn(async () => ({ data: { code: 0, data: [] } })),
  },
}));

// Upstream's parser select loads the builtin and pipeline catalogs; the stub
// hands the test its onChange, which upstream's form maps onto its fields.
const mockParserSelect: { onChange?: (...args: any[]) => void } = {};
jest.mock('@/components/parser-tree-select', () => ({
  ParserTreeSelect: (props: any) => {
    mockParserSelect.onChange = props.onChange;
    return null;
  },
}));

const Root = path.resolve(__dirname, '../../../../..');
const Testdata = path.join(Root, 'internal/service/dataset/testdata');
const ForkGolden = path.join(Testdata, 'fork_settings_create.json');

function readGolden(name: string) {
  return JSON.parse(fs.readFileSync(path.join(Testdata, name), 'utf8'));
}
const UpstreamDialog = path.join(
  Root,
  'web/src/pages/datasets/dataset-creating-dialog.tsx',
);
// sha256 of web/src/pages/datasets/dataset-creating-dialog.tsx at v1.1.0
// (`git show v1.1.0:<path> | sha256sum`).
const UpstreamDialogSha256 =
  'd3ec4bc327db38a77822f9b7701d48bceaaa5305155a9c635b6bbb19b853637f';

function renderDialog(onOk: jest.Mock, loading = false) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <TooltipProvider>
          <DatasetKindCreatingDialog onOk={onOk} loading={loading} />
        </TooltipProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function typeName(value: string) {
  fireEvent.change(screen.getByRole('textbox'), { target: { value } });
}

function chooseUpstream() {
  fireEvent.click(screen.getByTestId('dataset-kind-upstream'));
}

function chooseFork() {
  fireEvent.click(screen.getByTestId('dataset-kind-fork'));
}

function nameValue() {
  return (screen.getByRole('textbox') as HTMLInputElement).value;
}

function save() {
  fireEvent.click(screen.getByRole('button', { name: 'Save' }));
}

describe('dataset kind creating dialog', () => {
  // W1c: the dialog opens on the fork kind.
  it('sends the fork create golden with kind fork', async () => {
    const onOk = jest.fn();
    renderDialog(onOk);
    typeName('New manuals');
    const methodSelect = screen
      .getAllByRole('combobox')
      .find((x) => !x.textContent?.includes('jina'));
    fireEvent.click(methodSelect!);
    fireEvent.click(await screen.findByText('Book'));
    save();

    await waitFor(() => expect(onOk).toHaveBeenCalledTimes(1));
    expect(onOk.mock.calls[0][0]).toStrictEqual(
      JSON.parse(fs.readFileSync(ForkGolden, 'utf8')),
    );
    expect(onOk.mock.calls[0][1]).toBe('fork');
  });

  it('refuses a fork submit without a chunk method', async () => {
    const onOk = jest.fn();
    renderDialog(onOk);
    typeName('New manuals');
    save();

    await waitFor(() =>
      expect(
        document.querySelector('[id$="-form-item-message"]')?.textContent,
      ).toBeTruthy(),
    );
    expect(onOk).not.toHaveBeenCalled();
  });

  // W1a: upstream's form, default builtin parser.
  it('sends the upstream built-in body with kind upstream', async () => {
    const onOk = jest.fn();
    renderDialog(onOk);
    chooseUpstream();
    typeName('New manuals');
    save();

    await waitFor(() => expect(onOk).toHaveBeenCalledTimes(1));
    expect(onOk.mock.calls[0][0]).toStrictEqual(
      readGolden('upstream_create_builtin.json'),
    );
    expect(onOk.mock.calls[0][1]).toBe('upstream');
  });

  // W1b: upstream's form, a pipeline version picked: no parser_id.
  it('sends the upstream pipeline body without parser_id', async () => {
    const onOk = jest.fn();
    renderDialog(onOk);
    chooseUpstream();
    typeName('New manuals');
    await waitFor(() => expect(mockParserSelect.onChange).toBeDefined());
    // The select's change re-renders the form before the user can click Save.
    const golden = readGolden('upstream_create_pipeline.json');
    act(() =>
      mockParserSelect.onChange!(
        'pipeline',
        golden.pipeline_id,
        golden.pipeline_version_id,
      ),
    );
    save();

    await waitFor(() => expect(onOk).toHaveBeenCalledTimes(1));
    expect(onOk.mock.calls[0][0]).toStrictEqual(golden);
    expect(onOk.mock.calls[0][1]).toBe('upstream');
  });

  // F1: the name typed so far survives a switch of the kind, both ways, and
  // is what the switched-to form submits.
  it('keeps the typed name from fork to upstream and submits it', async () => {
    const onOk = jest.fn();
    renderDialog(onOk);
    typeName('Draft one');
    chooseUpstream();

    await waitFor(() => expect(nameValue()).toBe('Draft one'));
    save();
    await waitFor(() => expect(onOk).toHaveBeenCalledTimes(1));
    expect(onOk.mock.calls[0][0].name).toBe('Draft one');
    expect(onOk.mock.calls[0][1]).toBe('upstream');
  });

  it('keeps the typed name from upstream to fork', async () => {
    renderDialog(jest.fn());
    chooseUpstream();
    typeName('Draft two');
    chooseFork();

    await waitFor(() =>
      expect(screen.getByTestId('dataset-kind-fork')).toHaveAttribute(
        'data-state',
        'checked',
      ),
    );
    expect(nameValue()).toBe('Draft two');
  });

  // The dialog's loading (the create request in flight) reaches the Save
  // button of either kind's form, and there is one Save button.
  it.each(['fork', 'upstream'])(
    'shows the %s Save as loading while the create is submitting',
    (kind) => {
      renderDialog(jest.fn(), true);
      if (kind === 'upstream') chooseUpstream();

      expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
    },
  );

  it.each(['fork', 'upstream'])(
    'keeps the %s Save enabled while no create is submitting',
    async (kind) => {
      renderDialog(jest.fn(), false);
      if (kind === 'upstream') chooseUpstream();

      await waitFor(() =>
        expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled(),
      );
    },
  );

  // W1d: upstream's create dialog stays as upstream ships it.
  it('keeps the v1.1.0 upstream create dialog byte-identical', () => {
    const digest = createHash('sha256')
      .update(fs.readFileSync(UpstreamDialog))
      .digest('hex');
    expect(digest).toBe(UpstreamDialogSha256);
  });
});
