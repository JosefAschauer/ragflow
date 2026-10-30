import { LlmSettingFieldSchema } from '@/components/llm-setting-items/next';
import { omit } from 'lodash';
import { z } from 'zod';

/**
 * The chat settings form's `llm_setting`: the shared model fields plus the
 * retrieval, vision and answer keys the chat panel edits. Chat-only, so the
 * agent and search forms keep the shared schema.
 */
export const ChatLlmSettingFieldSchema = {
  ...LlmSettingFieldSchema,
  vision_candidate_k: z.number().int().optional(),
  vision_rrf_k: z.number().int().optional(),
  vision_rrf_weights: z.string().optional(),
  vision_topk: z.number().int().optional(),
  vision_sparse_topk: z.number().int().optional(),
  vision_rerank_id: z.string().optional(),
  tenant_vision_rerank_id: z.string().nullish(),
  vision_rerank_min_relative: z.number().optional(),
  rerank_blend_alpha: z.number().optional(),
  vision_grounding_id: z.string().optional(),
  tenant_vision_grounding_id: z.string().nullish(),
  vision_grounding_topk: z.number().int().optional(),
  vision_grounding_regions_per_batch: z.number().int().optional(),
  vision_grounding_parallel_batches: z.number().int().optional(),
  vision_grounding_max_completion_tokens: z.number().int().optional(),
  vision_grounding_budget_mode: z.enum(['fixed', 'relevance']).optional(),
  conversation_memory_context_size: z.number().int().optional(),
  vision_answer_expansion: z.boolean().optional(),
  vision_multimodal_answer: z.boolean().optional(),
  vision_grounding_enabled: z.boolean().optional(),
  answer_faithfulness_check: z.boolean().optional(),
  structured_citation_attribution: z.boolean().optional(),
  conversation_memory_enabled: z.boolean().optional(),
};

/**
 * Form values for chat panel keys a stored chat does not hold. No
 * `rerank_blend_alpha`: left unset, the answer path applies its
 * modality-aware default. The tenant model ids are `null`, never
 * `undefined`, because `reset()` skips undefined values and would keep the
 * previously opened chat's id.
 */
export const ChatLlmSettingFormDefaults: Record<string, unknown> = {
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
};

/**
 * The form's `llm_setting` on load: the stored map, each form default only
 * for a key the map does not hold, and the memory size derived from the
 * stored memory switch when no size is stored.
 */
export function buildChatLlmSettingFormValues(
  stored: Record<string, any> | undefined,
): Record<string, any> {
  const llmSetting = stored ?? {};
  const values: Record<string, any> = { ...llmSetting };
  for (const [key, value] of Object.entries(ChatLlmSettingFormDefaults)) {
    if (!(key in llmSetting)) {
      values[key] = value;
    }
  }
  values.conversation_memory_context_size =
    llmSetting.conversation_memory_context_size ??
    (llmSetting.conversation_memory_enabled === false ? 1000 : 8000);
  return values;
}

/**
 * The saved `llm_setting`: stored keys the form does not declare survive
 * (the PUT replaces the stored map); declared keys follow the form.
 */
export function mergeChatLlmSetting(
  stored: Record<string, any> | undefined,
  submitted: Record<string, any> | undefined,
): Record<string, any> {
  return {
    ...omit(stored, Object.keys(ChatLlmSettingFieldSchema)),
    ...submitted,
  };
}

/**
 * The saved `llm_setting.model_type`: an unchanged chat model keeps the stored
 * value, because the model catalog answers its own type names (image2text is
 * "vision" there); a newly selected model takes the catalog's type.
 */
export function savedChatModelType(
  stored: { llm_id?: string; llm_setting?: Record<string, any> } | undefined,
  llmId: string,
  catalogModelType: unknown,
): unknown {
  const storedModelType = stored?.llm_setting?.model_type;
  if (llmId === stored?.llm_id && storedModelType !== undefined) {
    return storedModelType;
  }
  return catalogModelType || 'chat';
}
