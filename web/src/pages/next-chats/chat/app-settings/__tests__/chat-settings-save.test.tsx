import { TooltipProvider } from '@/components/ui/tooltip';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import fs from 'node:fs';
import path from 'node:path';
import { MemoryRouter, Route, Routes } from 'react-router';
import { ChatSettings } from '../chat-settings';

/*
 * The chat settings save, end to end in the panel: the stored chat loads
 * into the form, the save validates with the real schema and resolver, and
 * the body updateChat receives. The PUT merges llm_setting over the stored
 * map (inv-214, RC-37), so the body carries the form's keys, a null for every
 * key the form removes (switched-off variables, the memory switch), and no
 * stored key the form does not declare (the server keeps it).
 */

const mockUpdateChat = jest.fn();
let mockChat: Record<string, any> = {};
let mockDatasets: Record<string, any>[] = [];
let mockAddedModels: Record<string, any>[] = [];

// jsdom lacks the layout observers the slider and select primitives use.
class NoopResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??= NoopResizeObserver as never;

jest.mock('@/routes', () => ({ Routes: {} }));

jest.mock('@/hooks/use-chat-request', () => ({
  useFetchChat: () => ({ data: mockChat, loading: false }),
  useUpdateChat: () => ({ updateChat: mockUpdateChat, loading: false }),
  // rc3's agentic section reads the shipped agentic_rag defaults.
  useFetchAgenticRagConfig: () => ({ data: undefined, loading: false }),
  AgenticRagKeys: { config: (id?: string) => ['agenticRagConfig', id] },
}));

jest.mock('@/services/knowledge-service', () => ({
  ...jest.requireActual('@/services/knowledge-service'),
  listDataset: jest.fn(async () => ({
    data: { code: 0, data: mockDatasets, total: mockDatasets.length },
  })),
  listDatasetByIds: jest.fn(async (ids: string[]) => ({
    data: {
      code: 0,
      data: mockDatasets.filter((dataset) => ids.includes(dataset.id)),
    },
  })),
}));

jest.mock('@/services/llm-service', () => ({
  __esModule: true,
  default: {
    ...jest.requireActual('@/services/llm-service').default,
    listAllAddedModels: jest.fn(async () => ({
      data: { code: 0, data: mockAddedModels },
    })),
  },
}));

// The type names the Go model catalog answers (asserted by the Go test).
const ModelTypeNames: Record<string, string> = JSON.parse(
  fs.readFileSync(
    path.resolve(
      __dirname,
      '../../../../../../../internal/entity/testdata/model_type_names.json',
    ),
    'utf8',
  ),
);
const CatalogVlm = ModelTypeNames.ModelTypeImage2Text;

const VisionKbId = '0123456789abcdef0123456789abcdef';

const GroundingModelName =
  'qwen/qwen3-vl-235b-a22b-instruct@def@OpenAI-API-Compatible';

/**
 * The lab added-models row of the TCM chat model: `GET /api/v1/models`
 * answers its catalog names (`ModelType.HumanReadable`, the golden above).
 */
const GroundingModel = {
  model_id: '2c389cc2',
  model_type: ['chat', CatalogVlm],
  name: 'qwen/qwen3-vl-235b-a22b-instruct',
  provider_id: 'p1',
  provider_name: 'OpenAI-API-Compatible',
  instance_id: 'i1',
  instance_name: 'def',
};

/**
 * The stored llm_setting of the lab TCM chat and the r34 stub (identical,
 * 24 keys, read from the lab DB 2026-10-30).
 */
const LabTcmLlmSetting = {
  answer_faithfulness_check: true,
  conversation_memory_context_size: 9000,
  frequency_penalty: 0,
  model_type: ['chat', 'image2text'],
  presence_penalty: 0,
  rerank_blend_alpha: 0.7,
  structured_citation_attribution: false,
  temperature: 0,
  top_p: 0.75,
  vision_answer_expansion: false,
  vision_candidate_k: 128,
  vision_grounding_enabled: true,
  vision_grounding_id: GroundingModelName,
  vision_grounding_max_completion_tokens: 4096,
  vision_grounding_parallel_batches: 6,
  vision_grounding_regions_per_batch: 1,
  vision_grounding_topk: 25,
  vision_multimodal_answer: true,
  vision_rerank_id: '',
  vision_rerank_min_relative: 0.4,
  vision_rrf_k: 60,
  vision_rrf_weights: '0.25,0.10,0.65',
  vision_sparse_topk: 50,
  vision_topk: 30,
};

/** A reconstructed vision chat map that also holds the API-only keys. */
const TcmLlmSetting = {
  temperature: 0.1,
  top_p: 0.3,
  presence_penalty: 0.4,
  frequency_penalty: 0.7,
  vision_candidate_k: 128,
  vision_rrf_k: 60,
  vision_rrf_weights: '0.25,0.10,0.65',
  vision_topk: 20,
  vision_sparse_topk: 24,
  vision_answer_expansion: false,
  vision_multimodal_answer: true,
  vision_rerank_id: '',
  vision_rerank_min_relative: 0.85,
  rerank_blend_alpha: 0.7,
  structured_citation_attribution: false,
  vision_grounding_enabled: true,
  vision_grounding_id:
    'qwen/qwen3-vl-235b-a22b-instruct@def@OpenAI-API-Compatible',
  vision_grounding_topk: 12,
  vision_grounding_regions_per_batch: 0,
  vision_grounding_parallel_batches: 1,
  vision_grounding_max_completion_tokens: 2048,
  vision_grounding_request_timeout_seconds: 600,
  answer_faithfulness_check: true,
  conversation_memory_context_size: 8000,
  // API-only keys no control declares.
  rerank_window: 40,
  citation_fallback_max: 3,
  answer_revision_enabled: false,
  model_type: ['chat', 'image2text'],
};

function chat(id: string, llmSetting: Record<string, any>) {
  return {
    id,
    name: `chat ${id}`,
    user_id: 'u1',
    icon: '',
    description: '',
    dataset_ids: [],
    llm_id: GroundingModelName,
    llm_setting: llmSetting,
    prompt_config: {
      quote: true,
      keyword: false,
      tts: false,
      refine_multiturn: true,
      system: 'Answer from {knowledge}.',
      parameters: [],
      empty_response: '',
      prologue: '',
    },
    top_n: 8,
    rerank_candidates_count: 64,
    similarity_threshold: 0.2,
    keywords_similarity_weight: 0.7,
    meta_data_filter: { method: 'disabled', manual: [] },
  };
}

function Panel() {
  return (
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={['/chat/c1']}>
        <Routes>
          <Route
            path="/chat/:id"
            element={
              <TooltipProvider>
                <ChatSettings />
              </TooltipProvider>
            }
          />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

async function openPanel(stored: Record<string, any>) {
  mockChat = stored;
  const view = render(<Panel />);
  await screen.findByText(stored.name);
  // The save resolves model_type from the added-models list.
  await waitFor(() =>
    expect(
      jest.requireMock('@/services/llm-service').default.listAllAddedModels,
    ).toHaveBeenCalled(),
  );
  await act(async () => {});
  return view;
}

async function save(): Promise<Record<string, any>> {
  const before = mockUpdateChat.mock.calls.length;
  fireEvent.submit(screen.getByTestId('chat-detail-settings').closest('form')!);
  await waitFor(() => expect(mockUpdateChat).toHaveBeenCalledTimes(before + 1));
  return mockUpdateChat.mock.calls[before][0].params;
}

/** Expands a collapsed settings section by its title. */
function openSection(title: string) {
  fireEvent.click(screen.getByText(title).closest('button')!);
}

/** The switch in the same form item as the label text. */
function switchNear(labelText: string): HTMLElement {
  let node: HTMLElement | null = screen.getByText(labelText);
  while (node && !node.querySelector('[role="switch"]')) {
    node = node.parentElement;
  }
  return node!.querySelector('[role="switch"]') as HTMLElement;
}

function setNumberInput(testId: string, value: string) {
  const input = screen.getByTestId(testId);
  fireEvent.focus(input);
  fireEvent.change(input, { target: { value } });
  fireEvent.blur(input);
}

beforeEach(() => {
  mockUpdateChat.mockReset();
  mockDatasets = [];
  mockAddedModels = [GroundingModel];
});

/** The keys the form removes on every save: sent as null (inv-214, RC-37). */
const RemovedWhenUnset = {
  conversation_memory_enabled: null,
};

describe('ChatSettings save keeps the stored llm_setting', () => {
  it('S1: an unchanged save of the lab TCM row sends its 24 keys plus the form defaults it lacks', async () => {
    await openPanel(chat('c1', LabTcmLlmSetting));

    const params = await save();

    expect(params.llm_setting).toStrictEqual({
      ...LabTcmLlmSetting,
      vision_grounding_budget_mode: 'fixed',
      tenant_vision_grounding_id: null,
      tenant_vision_rerank_id: null,
      max_tokens: null,
      ...RemovedWhenUnset,
    });
  });

  it('S1x: an unchanged save of a vision chat sends no API-only key (the PUT merge keeps them)', async () => {
    await openPanel(chat('c1', TcmLlmSetting));

    const params = await save();

    const {
      rerank_window: _rerankWindow,
      citation_fallback_max: _citationFallbackMax,
      answer_revision_enabled: _answerRevisionEnabled,
      vision_grounding_request_timeout_seconds: _groundingTimeout,
      ...declared
    } = TcmLlmSetting;
    expect(params.llm_setting).toStrictEqual({
      ...declared,
      vision_grounding_budget_mode: 'fixed',
      tenant_vision_grounding_id: null,
      tenant_vision_rerank_id: null,
      max_tokens: null,
      ...RemovedWhenUnset,
    });
  });

  it('S1b: switching chats does not carry the previous tenant grounding id', async () => {
    const view = await openPanel(
      chat('a', {
        ...TcmLlmSetting,
        tenant_vision_grounding_id: 'x',
      }),
    );
    mockChat = chat('b', { ...TcmLlmSetting });
    view.rerender(<Panel />);
    await screen.findByText('chat b');

    const params = await save();

    expect(params.llm_setting.tenant_vision_grounding_id).toBeNull();
  });

  it('S2: an empty stored map saves the form defaults without an alpha', async () => {
    await openPanel(chat('c1', {}));

    const params = await save();

    expect(params.llm_setting).toStrictEqual({
      vision_candidate_k: 128,
      vision_rrf_k: 60,
      vision_rrf_weights: '0.25,0.10,0.65',
      vision_topk: 20,
      vision_sparse_topk: 24,
      vision_answer_expansion: false,
      vision_multimodal_answer: false,
      vision_rerank_id: '',
      tenant_vision_rerank_id: null,
      vision_rerank_min_relative: 0.85,
      structured_citation_attribution: false,
      vision_grounding_enabled: true,
      vision_grounding_id: '',
      tenant_vision_grounding_id: null,
      vision_grounding_topk: 12,
      vision_grounding_budget_mode: 'fixed',
      vision_grounding_regions_per_batch: 0,
      vision_grounding_parallel_batches: 1,
      vision_grounding_max_completion_tokens: 2048,
      answer_faithfulness_check: true,
      conversation_memory_context_size: 8000,
      model_type: ['chat', CatalogVlm],
      temperature: null,
      top_p: null,
      presence_penalty: null,
      frequency_penalty: null,
      max_tokens: null,
      ...RemovedWhenUnset,
    });
  });

  it('S3a: a stored alpha saves unchanged', async () => {
    await openPanel(chat('c1', { rerank_blend_alpha: 0.5 }));

    const params = await save();

    expect(params.llm_setting.rerank_blend_alpha).toBe(0.5);
  });

  it('S3b: an absent alpha left untouched is not saved', async () => {
    await openPanel(chat('c1', {}));
    openSection('Advanced settings');
    // rc3 groups the retrieval settings under the naive section.
    openSection('Naive');

    const params = await save();

    expect(params.llm_setting).not.toHaveProperty('rerank_blend_alpha');
  });

  it('S3c: an absent alpha moved to 0.6 is saved', async () => {
    await openPanel(chat('c1', {}));
    openSection('Advanced settings');
    // rc3 groups the retrieval settings under the naive section.
    openSection('Naive');
    setNumberInput('chat-settings-rerank-blend-alpha-input', '0.6');

    const params = await save();

    expect(params.llm_setting.rerank_blend_alpha).toBe(0.6);
  });

  it('S4: a stored memory switch off becomes size 1000 and is removed (null)', async () => {
    await openPanel(chat('c1', { conversation_memory_enabled: false }));

    const params = await save();

    expect(params.llm_setting).toHaveProperty(
      'conversation_memory_enabled',
      null,
    );
    expect(params.llm_setting.conversation_memory_context_size).toBe(1000);
  });

  it('S5: a temperature switched off is removed from the stored map (null)', async () => {
    await openPanel(chat('c1', { temperature: 0.3 }));
    openSection('Model settings');
    const temperatureSwitch = switchNear('Temperature');
    expect(temperatureSwitch).toHaveAttribute('aria-checked', 'true');
    fireEvent.click(temperatureSwitch);

    const params = await save();

    expect(params.llm_setting).toHaveProperty('temperature', null);
  });

  it('S6: an undeclared stored key is not sent (the PUT merge keeps it)', async () => {
    await openPanel(chat('c1', { rerank_window: 40 }));

    const params = await save();

    expect(params.llm_setting).not.toHaveProperty('rerank_window');
  });
});

describe('ChatSettings vision panel', () => {
  it('S8: a set vision reranker shows the vision_rerank note and is saved', async () => {
    mockDatasets = [
      {
        id: VisionKbId,
        name: 'vision kb',
        chunk_count: 3,
        embedding_model: 'jina',
        fork_parser_config: { enable_vision_rag: true },
      },
    ];
    await openPanel({
      ...chat('c1', { ...TcmLlmSetting, vision_rerank_id: 'jina-m0' }),
      dataset_ids: [VisionKbId],
    });
    openSection('Advanced settings');
    // rc3 groups the retrieval settings under the naive section.
    openSection('Naive');

    expect(
      await screen.findByTestId('chat-settings-run-refusal-vision_rerank'),
    ).toBeInTheDocument();
    const params = await save();
    expect(params.llm_setting.vision_rerank_id).toBe('jina-m0');
  });

  it('S8: no note while no vision reranker is set', async () => {
    mockDatasets = [
      {
        id: VisionKbId,
        name: 'vision kb',
        chunk_count: 3,
        embedding_model: 'jina',
        fork_parser_config: { enable_vision_rag: true },
      },
    ];
    await openPanel({
      ...chat('c1', TcmLlmSetting),
      dataset_ids: [VisionKbId],
    });
    openSection('Advanced settings');
    // rc3 groups the retrieval settings under the naive section.
    openSection('Naive');

    expect(await screen.findByText('Vision Rerank Model')).toBeInTheDocument();
    expect(
      screen.queryByTestId('chat-settings-run-refusal-vision_rerank'),
    ).not.toBeInTheDocument();
  });
});
