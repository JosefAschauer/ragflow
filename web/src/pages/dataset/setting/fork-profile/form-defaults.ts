import { DocumentParserType, ParseType } from '@/constants/knowledge';
import { PermissionRole } from '@/constants/permission';
import { TFunction } from 'i18next';
import { DefaultValues } from 'react-hook-form';
import { z } from 'zod';
import { formSchema } from './form-schema';

const enum DocumentType {
  DeepDOC = 'DeepDOC',
  PlainText = 'Plain Text',
}

const initialEntityTypes = [
  'organization',
  'person',
  'geo',
  'event',
  'category',
];

const enum MethodValue {
  General = 'general',
  Light = 'light',
  NER = 'ner',
}

/** The fork settings form's default values (fork python/index.tsx). */
export const buildForkSettingsFormDefaults = (
  t: TFunction,
): DefaultValues<z.infer<typeof formSchema>> => ({
  name: '',
  chunk_method: DocumentParserType.Naive,
  permission: PermissionRole.Me,
  language: 'English',
  parser_config: {
    layout_recognize: DocumentType.DeepDOC,
    chunk_token_num: 512,
    delimiter: `\n`,
    enable_children: false,
    children_delimiter: `\n`,
    auto_keywords: 0,
    auto_questions: 0,
    enable_vision_rag: false,
    html4excel: false,
    topn_tags: 3,
    image_table_context_window: 0,
    overlapped_percent: 0,
    // MinerU-specific defaults
    mineru_parse_method: 'auto',
    mineru_formula_enable: true,
    mineru_table_enable: true,
    mineru_lang: 'English',
    ocr: {
      mode: 'auto',
      languages: [],
      scan_policy: 'auto',
    },
    raptor: {
      use_raptor: true,
      max_token: 256,
      clustering_threshold: 0.1,
      max_cluster: 64,
      random_seed: 0,
      scope: 'file',
      clustering_method: 'gmm',
      tree_builder: 'raptor',
      prompt: t('knowledgeConfiguration.promptText'),
    },
    graphrag: {
      use_graphrag: true,
      entity_types: initialEntityTypes,
      method: MethodValue.Light,
      batch_chunk_token_size: 4096,
      entity_extract_max_gleanings: 2,
      // Omitted legacy datasets render these compatible nonzero defaults.
      // Zero is an explicit opt-in to context-aware automatic sizing.
      entity_extract_max_completion_tokens: 4096,
      entity_extract_max_prompt_tokens: 24576,
      entity_extract_max_requests_per_minute: 0,
      entity_extract_max_concurrent_requests: 4,
      entity_extract_max_parallel_documents: 0,
      entity_extract_context_window_tokens: 0,
      entity_extract_request_timeout_seconds: 300,
      entity_extract_stream: false,
      entity_extract_prompt_profile: 'legacy',
      entity_extract_pre_admission_split_mode: 'off',
      entity_extract_dense_source_token_budget: 2048,
      entity_extract_description_consolidation_mode: 'llm',
      build_subgraph_idle_timeout_seconds: 0,
      entity_extract_system_prompt_prefix: '',
    },
    metadata: {
      type: 'object',
      properties: {},
      additionalProperties: false,
    },
    built_in_metadata: [],
    enable_metadata: false,
    llm_id: '',
    vision_retrieval_id: '',
    tenant_vision_retrieval_id: undefined,
    symbol_domain: '',
    visual_graph_enabled: false,
    vision_sparse_mode: 'off',
    vision_sparse_model_id: '',
    vision_quantization: 'none',
    vision_token_pool: 'none',
    vision_batch_size: 8,
    vision_page_dpi: 144,
    vision_candidate_k: 128,
    vision_topk: 20,
    vision_sparse_topk: 24,
    vision_rrf_k: 60,
    vision_rrf_weights: '0.25,0.10,0.65',
    vision_answer_expansion: false,
    vision_use_toolkit: true,
    vision_pool_strategy: 'auto',
    vision_pool_max_rows: 32,
    vision_autocrop: true,
    vision_autocrop_threshold: 0.95,
    vision_search_stages: 2,
    vision_global_prefetch_k: 512,
    vision_score_threshold: 0,
    vision_iou_threshold: 0.3,
    vision_patch_percentile: 90,
    vision_patch_snap: false,
    // The lab refuses a vision-setting change while a run-deciding key is
    // unset on the dataset (lab refusal fork_vision_settings_null) and the
    // form has no control for this one: every save states the only value
    // the lab admits, unless the dataset stores its own.
    vision_adaptive_scope: false,
  },
  pipeline_id: '',
  parse_type: ParseType.BuiltIn,
  pagerank: 0,
  connectors: [],
});
