import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { SavingButton } from '../saving-button';

const mockSaveKnowledgeConfiguration = jest.fn();
const mockUseFormContext = jest.fn();

jest.mock('@/components/ui/button', () => ({
  ButtonLoading: ({ children, loading, onClick, ...props }: any) => {
    const { jsx } = require('react/jsx-runtime');
    return jsx('button', {
      onClick,
      ...props,
      children,
    });
  },
}));

jest.mock('../use-update-fork-knowledge', () => ({
  useUpdateForkKnowledge: () => ({
    saveKnowledgeConfiguration: mockSaveKnowledgeConfiguration,
    loading: false,
  }),
}));

jest.mock('react-hook-form', () => ({
  useFormContext: () => mockUseFormContext(),
}));

jest.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
  }),
}));

jest.mock('react-router', () => ({
  useParams: () => ({ id: 'kb-1' }),
}));

jest.mock('../../apply-parser-config-dialog', () => ({
  ApplyParserConfigDialog: ({ open, variant }: any) => {
    const { jsx } = require('react/jsx-runtime');
    return open
      ? jsx('div', { 'data-testid': `apply-dialog-${variant}` })
      : null;
  },
}));

describe('SavingButton apply-parser-config offer', () => {
  const saved = {
    name: 'KB',
    parse_type: 1,
    chunk_method: 'naive',
    pipeline_id: '',
    parser_config: { chunk_token_num: 512 },
  };

  const save = async ({
    submitted,
    code,
    documentCount,
  }: {
    submitted: Record<string, any>;
    code: number;
    documentCount: number;
  }) => {
    mockSaveKnowledgeConfiguration.mockResolvedValue({ code });
    mockUseFormContext.mockReturnValue({
      formState: { errors: {}, defaultValues: saved },
      handleSubmit: (callback: (payload: any) => Promise<void>) => () =>
        callback({ ...submitted }),
    });
    render(<SavingButton documentCount={documentCount} />);
    fireEvent.click(screen.getByTestId('ds-settings-page-save-btn'));
    await waitFor(() =>
      expect(mockSaveKnowledgeConfiguration).toHaveBeenCalled(),
    );
  };

  beforeEach(() => {
    mockSaveKnowledgeConfiguration.mockReset();
    mockUseFormContext.mockReset();
  });

  it('opens the fork dialog after a saved chunk-method change', async () => {
    await save({
      submitted: { ...saved, chunk_method: 'book' },
      code: 0,
      documentCount: 3,
    });
    expect(await screen.findByTestId('apply-dialog-fork')).toBeTruthy();
  });

  it('opens the fork dialog after a saved parser_config change', async () => {
    await save({
      submitted: { ...saved, parser_config: { chunk_token_num: 256 } },
      code: 0,
      documentCount: 3,
    });
    expect(await screen.findByTestId('apply-dialog-fork')).toBeTruthy();
  });

  it.each([
    ['a failed save', { chunk_method: 'book' }, 102, 3],
    ['no parser change', { name: 'Renamed' }, 0, 3],
    ['no documents', { chunk_method: 'book' }, 0, 0],
  ])('does not open after %s', async (_, change, code, documentCount) => {
    await save({ submitted: { ...saved, ...change }, code, documentCount });
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(screen.queryByTestId('apply-dialog-fork')).toBeNull();
  });
});

describe('SavingButton', () => {
  beforeEach(() => {
    mockSaveKnowledgeConfiguration.mockReset();
    mockUseFormContext.mockReset();
  });

  it('preserves linked connectors when saving dataset settings', async () => {
    const values = {
      name: 'Astrology KB',
      parse_type: 1,
      chunk_method: 'book',
      pipeline_id: '',
      language: 'English',
      graphrag_effective_limits: { available: true },
      connectors: [
        {
          id: 'conn-1',
          name: 'webdav-library',
          source: 'webdav',
          auto_parse: '1',
        },
      ],
      parser_config: {
        image_table_context_window: 2,
        enable_children: false,
        children_delimiter: '\n',
      },
    };

    mockUseFormContext.mockReturnValue({
      trigger: jest.fn().mockResolvedValue(true),
      formState: {
        errors: {},
      },
      handleSubmit:
        (callback: (payload: typeof values) => Promise<void>) => () =>
          callback({ ...values }),
    });

    render(<SavingButton />);

    fireEvent.click(screen.getByTestId('ds-settings-page-save-btn'));

    await waitFor(() =>
      expect(mockSaveKnowledgeConfiguration).toHaveBeenCalledWith({
        kb_id: 'kb-1',
        name: 'Astrology KB',
        chunk_method: 'book',
        pipeline_id: null,
        language: 'English',
        connectors: [
          {
            id: 'conn-1',
            name: 'webdav-library',
            source: 'webdav',
            auto_parse: '1',
          },
        ],
        parser_config: {
          enable_children: false,
          children_delimiter: '\n',
          ext: {
            image_table_context_window: 2,
            image_context_size: 2,
            table_context_size: 2,
          },
        },
      }),
    );
  });

  it('keeps pipeline mode fields so the REST save path can shape a valid request', async () => {
    const values = {
      name: 'Pipeline KB',
      parse_type: 2,
      pipeline_id: '1234567890abcdef1234567890abcdef',
      language: 'English',
      connectors: [],
      parser_config: {
        image_table_context_window: 0,
        enable_children: true,
        children_delimiter: '::',
      },
    };

    mockUseFormContext.mockReturnValue({
      trigger: jest.fn().mockResolvedValue(true),
      formState: {
        errors: {},
      },
      handleSubmit:
        (callback: (payload: typeof values) => Promise<void>) => () =>
          callback({ ...values }),
    });

    render(<SavingButton />);

    fireEvent.click(screen.getByTestId('ds-settings-page-save-btn'));

    await waitFor(() =>
      expect(mockSaveKnowledgeConfiguration).toHaveBeenCalledWith({
        kb_id: 'kb-1',
        name: 'Pipeline KB',
        parse_type: 2,
        pipeline_id: '1234567890abcdef1234567890abcdef',
        language: 'English',
        connectors: [],
        parser_config: {
          enable_children: true,
          children_delimiter: '::',
          parent_child: { children_delimiter: '::', use_parent_child: true },
          ext: {
            image_table_context_window: 0,
            image_context_size: 0,
            table_context_size: 0,
          },
        },
      }),
    );
  });
});
