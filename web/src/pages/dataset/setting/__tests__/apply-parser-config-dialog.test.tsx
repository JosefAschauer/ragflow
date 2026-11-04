import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { ApplyParserConfigDialog } from '../apply-parser-config-dialog';

const mockMutateAsync = jest.fn();
const mockSuccess = jest.fn();

jest.mock('@/hooks/use-apply-dataset-parser-config', () => ({
  useApplyDatasetParserConfig: () => ({
    mutateAsync: mockMutateAsync,
    isPending: false,
    error: null,
    reset: jest.fn(),
  }),
}));

jest.mock('@/components/ui/message', () => ({
  __esModule: true,
  default: { success: (...args: any[]) => mockSuccess(...args) },
}));

jest.mock('@/components/confirm-delete-dialog', () => ({
  ConfirmDeleteDialog: ({ open, content, onOk }: any) => {
    const { jsx, jsxs } = require('react/jsx-runtime');
    return open
      ? jsxs('div', {
          children: [
            jsx('p', { children: content?.title }),
            jsx('button', { onClick: onOk, children: 'yes' }),
          ],
        })
      : null;
  },
}));

jest.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, options?: { count?: number }) =>
      options?.count === undefined ? key : `${key}:${options.count}`,
  }),
}));

describe('ApplyParserConfigDialog', () => {
  beforeEach(() => {
    mockMutateAsync.mockReset();
    mockSuccess.mockReset();
  });

  const apply = async (
    variant: 'upstream' | 'fork',
    reparseRequired: number,
  ) => {
    mockMutateAsync.mockResolvedValue({
      dataset_id: 'kb-1',
      total_documents: 3,
      updated_documents: 3 - reparseRequired,
      unchanged_documents: 0,
      reparse_required_documents: reparseRequired,
    });
    const onOpenChange = jest.fn();
    render(
      <ApplyParserConfigDialog
        datasetId="kb-1"
        open
        onOpenChange={onOpenChange}
        variant={variant}
      />,
    );
    fireEvent.click(screen.getByText('yes'));
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
  };

  it('shows the fork wording on a fork dataset', () => {
    render(
      <ApplyParserConfigDialog
        datasetId="kb-1"
        open
        onOpenChange={jest.fn()}
        variant="fork"
      />,
    );
    expect(
      screen.getByText(
        'knowledgeConfiguration.forkParserSettingsChangeWarning',
      ),
    ).toBeTruthy();
  });

  it('keeps the upstream wording by default', () => {
    render(
      <ApplyParserConfigDialog
        datasetId="kb-1"
        open
        onOpenChange={jest.fn()}
      />,
    );
    expect(
      screen.getByText('knowledgeConfiguration.parserSettingsChangeWarning'),
    ).toBeTruthy();
  });

  it('names the skipped parsed files when the fork apply kept some', async () => {
    await apply('fork', 2);
    expect(mockSuccess).toHaveBeenCalledWith(
      'knowledgeConfiguration.forkParserSettingsAppliedSkipped:2',
    );
  });

  it('shows the plain toast when no parsed file was skipped', async () => {
    await apply('fork', 0);
    expect(mockSuccess).toHaveBeenCalledWith(
      'knowledgeConfiguration.parserSettingsApplied',
    );
  });
});
