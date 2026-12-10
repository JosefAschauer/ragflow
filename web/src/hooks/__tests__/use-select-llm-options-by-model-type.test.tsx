import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderHook, waitFor } from '@testing-library/react';
import { useSelectLlmOptionsByModelType } from '../use-llm-request';

/*
 * The fork dataset settings' vision retrieval select (VisionRagSettings)
 * reads its options from this hook: each loaded model becomes an option, under
 * the model types it carries only, whose value is the composite model id
 * (name@instance@provider) the settings save stores.
 */

const mockListAllAddedModels = jest.fn();

jest.mock('@/services/llm-service', () => ({
  __esModule: true,
  default: {
    listAllAddedModels: (...args: unknown[]) => mockListAllAddedModels(...args),
  },
}));

jest.mock('react-i18next', () => ({
  ...jest.requireActual('react-i18next'),
  useTranslation: () => ({ t: (key: string) => key }),
}));

const visionModel = {
  model_id: 'model-1',
  status: 'active',
  instance_status: 'active',
  model_type: ['vision_retrieval'],
  name: 'jinaai/jina-embeddings-v4',
  provider_id: 'provider-1',
  provider_name: 'HuggingFace',
  instance_id: 'instance-1',
  instance_name: 'jina-runtime',
};

const chatModel = {
  model_id: 'model-2',
  status: 'active',
  instance_status: 'active',
  model_type: ['chat'],
  name: 'example/chat-model',
  provider_id: 'provider-2',
  provider_name: 'ExampleProvider',
  instance_id: 'instance-2',
  instance_name: 'chat-runtime',
};

function wrapper({ children }: { children: React.ReactNode }) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  );
}

describe('useSelectLlmOptionsByModelType', () => {
  it('offers each loaded model under its own type and provider with its composite model value', async () => {
    mockListAllAddedModels.mockResolvedValue({
      data: { code: 0, data: [visionModel, chatModel] },
    });

    const { result } = renderHook(() => useSelectLlmOptionsByModelType(), {
      wrapper,
    });

    await waitFor(() =>
      expect(result.current.vision_retrieval).toHaveLength(1),
    );
    expect(result.current.vision_retrieval).toStrictEqual([
      {
        label: 'HuggingFace',
        options: [
          {
            label: 'jinaai/jina-embeddings-v4',
            value: 'jinaai/jina-embeddings-v4@jina-runtime@HuggingFace',
          },
        ],
      },
    ]);
    expect(result.current.chat).toStrictEqual([
      {
        label: 'ExampleProvider',
        options: [
          {
            label: 'example/chat-model',
            value: 'example/chat-model@chat-runtime@ExampleProvider',
          },
        ],
      },
    ]);
  });
});
