import { TooltipProvider } from '@/components/ui/tooltip';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import fs from 'node:fs';
import path from 'node:path';
import { MemoryRouter } from 'react-router';
import { InputForm } from '../dataset-creating-dialog';

/*
 * The create form sends the fork create body: the shared golden the Go
 * route tests run (internal/service/dataset/testdata).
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

const Golden = path.resolve(
  __dirname,
  '../../../../../internal/service/dataset/testdata/fork_settings_create.json',
);

function renderForm(onOk: jest.Mock) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <TooltipProvider>
          <InputForm onOk={onOk} />
        </TooltipProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function submit() {
  fireEvent.submit(document.getElementById('dataset-creating-form')!);
}

describe('dataset creating form', () => {
  it('sends the create golden: name, embedding model and a fork chunk method', async () => {
    const onOk = jest.fn();
    renderForm(onOk);
    fireEvent.change(screen.getByRole('textbox'), {
      target: { value: 'New manuals' },
    });
    const methodSelect = screen
      .getAllByRole('combobox')
      .find((x) => !x.textContent?.includes('jina'));
    fireEvent.click(methodSelect!);
    fireEvent.click(await screen.findByText('Book'));
    submit();

    await waitFor(() => expect(onOk).toHaveBeenCalledTimes(1));
    expect(onOk.mock.calls[0][0]).toEqual(
      JSON.parse(fs.readFileSync(Golden, 'utf8')),
    );
  });

  it('refuses to submit without a chunk method', async () => {
    const onOk = jest.fn();
    renderForm(onOk);
    fireEvent.change(screen.getByRole('textbox'), {
      target: { value: 'New manuals' },
    });
    submit();

    await waitFor(() =>
      expect(
        document.querySelector('[id$="-form-item-message"]')?.textContent,
      ).toBeTruthy(),
    );
    expect(onOk).not.toHaveBeenCalled();
  });
});
