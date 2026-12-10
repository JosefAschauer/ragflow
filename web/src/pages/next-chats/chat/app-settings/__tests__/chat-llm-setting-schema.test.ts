import { LlmSettingFieldSchema } from '@/components/llm-setting-items/next';
import fs from 'node:fs';
import path from 'node:path';
import { z } from 'zod';
import {
  ChatLlmSettingFieldSchema,
  savedChatModelType,
} from '../chat-llm-setting-schema';

// The schema's module chain reaches @/routes via navigate-hooks, which builds
// a browser router at import time and crashes outside a browser.
jest.mock('@/routes', () => ({ Routes: {} }));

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

describe('ChatLlmSettingFieldSchema', () => {
  it('preserves chat prompt-engine fields nested under llm_setting', () => {
    const schema = z.object(ChatLlmSettingFieldSchema);

    const parsed = schema.parse({
      vision_rrf_weights: '0.25,0.10,0.65',
      vision_rrf_k: 60,
      vision_candidate_k: 128,
      vision_topk: 20,
      vision_sparse_topk: 24,
      vision_rerank_id: 'reranker-id',
      vision_answer_expansion: true,
      vision_multimodal_answer: true,
      vision_rerank_min_relative: 0.85,
      rerank_blend_alpha: 0.7,
      structured_citation_attribution: false,
      vision_grounding_enabled: false,
      vision_grounding_id: 'grounder-id',
      vision_grounding_topk: 5,
      vision_grounding_max_completion_tokens: 2048,
      vision_grounding_budget_mode: 'relevance',
      answer_faithfulness_check: false,
      conversation_memory_context_size: 12000,
      conversation_memory_enabled: false,
    });

    expect(parsed.vision_rrf_weights).toBe('0.25,0.10,0.65');
    expect(parsed.vision_rrf_k).toBe(60);
    expect(parsed.vision_candidate_k).toBe(128);
    expect(parsed.vision_topk).toBe(20);
    expect(parsed.vision_sparse_topk).toBe(24);
    expect(parsed.vision_rerank_id).toBe('reranker-id');
    expect(parsed.vision_answer_expansion).toBe(true);
    expect(parsed.vision_multimodal_answer).toBe(true);
    expect(parsed.vision_rerank_min_relative).toBe(0.85);
    expect(parsed.rerank_blend_alpha).toBe(0.7);
    expect(parsed.structured_citation_attribution).toBe(false);
    expect(parsed.vision_grounding_enabled).toBe(false);
    expect(parsed.vision_grounding_id).toBe('grounder-id');
    expect(parsed.vision_grounding_topk).toBe(5);
    expect(parsed.vision_grounding_max_completion_tokens).toBe(2048);
    expect(parsed.vision_grounding_budget_mode).toBe('relevance');
    expect(parsed.answer_faithfulness_check).toBe(false);
    expect(parsed.conversation_memory_context_size).toBe(12000);
    expect(parsed.conversation_memory_enabled).toBe(false);
  });

  it('keeps null tenant model ids', () => {
    const parsed = z.object(ChatLlmSettingFieldSchema).parse({
      tenant_vision_grounding_id: null,
      tenant_vision_rerank_id: null,
    });

    expect(parsed).toStrictEqual({
      tenant_vision_grounding_id: null,
      tenant_vision_rerank_id: null,
    });
  });

  it('S7: the shared schema used by agent and search forms is unchanged', () => {
    expect(Object.keys(LlmSettingFieldSchema).sort()).toEqual(
      [
        'frequency_penalty',
        'max_tokens',
        'parameter',
        'presence_penalty',
        'temperature',
        'thinking',
        'top_p',
      ].sort(),
    );
    expect(
      z
        .object(LlmSettingFieldSchema)
        .parse({ temperature: 0.1, vision_topk: 20 }),
    ).toStrictEqual({ temperature: 0.1 });
  });
});

describe('savedChatModelType', () => {
  const stored = {
    llm_id: 'qwen@def@OpenAI-API-Compatible',
    llm_setting: { model_type: ['chat', 'image2text'] },
  };

  it('keeps the stored type while the chat model is unchanged', () => {
    expect(
      savedChatModelType(stored, stored.llm_id, ['chat', CatalogVlm]),
    ).toStrictEqual(['chat', 'image2text']);
  });

  it('takes the catalog type of a newly selected model', () => {
    expect(
      savedChatModelType(stored, 'other@def@OpenAI-API-Compatible', ['chat']),
    ).toStrictEqual(['chat']);
  });

  it('takes the catalog type when no type is stored, else chat', () => {
    expect(
      savedChatModelType({ llm_id: 'm' }, 'm', ['chat', CatalogVlm]),
    ).toStrictEqual(['chat', CatalogVlm]);
    expect(savedChatModelType({ llm_id: 'm' }, 'm', undefined)).toBe('chat');
  });
});
