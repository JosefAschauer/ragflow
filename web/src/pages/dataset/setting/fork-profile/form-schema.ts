import { OcrLanguageTags } from './components/ocr-options-form-field';
import { DESCRIPTION_MAX_LENGTH } from '@/constants/common';
import { ParseType } from '@/constants/knowledge';
import { t } from 'i18next';
import { z } from 'zod';

export const formSchema = z
  .object({
    parse_type: z.nativeEnum(ParseType),
    name: z.string().min(1, {
      message: 'Username must be at least 2 characters.',
    }),
    description: z
      .string()
      .max(DESCRIPTION_MAX_LENGTH, {
        message: t('common.descriptionMaxLength', {
          max: DESCRIPTION_MAX_LENGTH,
        }),
      })
      .optional(),
    // avatar: z.instanceof(File),
    avatar: z.any().nullish(),
    permission: z.string().optional(),
    language: z.string().optional(),
    chunk_method: z.string().optional(),
    pipeline_id: z.string().optional(),
    pipeline_name: z.string().optional(),
    pipeline_avatar: z.string().optional(),
    embedding_model: z.string(),
    parser_config: z
      .object({
        layout_recognize: z.string(),
        chunk_token_num: z.number(),
        delimiter: z.string(),
        enable_children: z.boolean(),
        children_delimiter: z.string(),
        auto_keywords: z.number().optional(),
        auto_questions: z.number().optional(),
        enable_vision_rag: z.boolean().optional(),
        // Artifact-group enrichment gate (RFC §9, slice 3b-1). nullish, no
        // default false — an explicit false would defeat read-modify-write.
        artifact_enrichment_enabled: z.boolean().nullish(),
        // §3c residual-VLM adjudicator model id (P2). Nullish string — empty/unset ⇒
        // lane off; the field IS the gate and rides read-modify-write like the toggle.
        artifact_enrichment_vlm_model: z.string().nullish(),
        // P3 heading-prefix re-embed gate (RFC §10). nullish, no default false — an explicit false
        // would defeat read-modify-write. Independent of enrichment.
        artifact_heading_prefix_enabled: z.boolean().nullish(),
        html4excel: z.boolean(),
        tag_kb_ids: z.array(z.string()).nullish(),
        topn_tags: z.number().optional(),
        // nullish: every key whose backend ParserConfig field is `| None` (fork
        // inv-214, RC-36). A stored null refused here blocks Save with no
        // visible message.
        image_table_context_window: z.number().nullish(),
        overlapped_percent: z.number().nullish(),
        // MinerU-specific options
        mineru_parse_method: z.enum(['auto', 'txt', 'ocr']).nullish(),
        mineru_formula_enable: z.boolean().nullish(),
        mineru_table_enable: z.boolean().nullish(),
        mineru_lang: z.string().nullish(),
        ocr: z
          .object({
            mode: z.enum(['auto', 'explicit']),
            languages: z.array(z.enum(OcrLanguageTags)).max(1),
            scan_policy: z.enum(['auto', 'force', 'never']),
          })
          .refine(
            (value) =>
              value.mode !== 'explicit' || value.languages.length === 1,
            {
              message: 'Choose one OCR language in explicit mode.',
              path: ['languages'],
            },
          )
          .optional(),
        raptor: z
          .object({
            use_raptor: z.boolean().optional(),
            prompt: z.string().optional(),
            max_token: z.coerce.number().optional(),
            clustering_threshold: z.coerce.number().optional(),
            max_cluster: z.coerce.number().optional(),
            random_seed: z.coerce.number().optional(),
            scope: z.string().optional(),
            clustering_method: z.enum(['gmm', 'ahc']).optional(),
            tree_builder: z.enum(['raptor', 'psi']).optional(),
            ext: z.record(z.string(), z.any()).optional(),
          })
          .refine(
            (data) => {
              if (data.use_raptor && !data.prompt) {
                return false;
              }
              return true;
            },
            {
              message: 'Prompt is required',
              path: ['prompt'],
            },
          ),
        graphrag: z
          .object({
            use_graphrag: z.boolean().optional(),
            entity_types: z.array(z.string()).optional(),
            method: z.string().optional(),
            resolution: z.boolean().optional(),
            community: z.boolean().optional(),
            entity_extract_max_gleanings: z
              .number()
              .int()
              .min(0)
              .max(5)
              .optional(),
            entity_extract_max_completion_tokens: z
              .number()
              .int()
              .min(0)
              .refine((value) => value === 0 || value >= 32, {
                message: 'Use 0 (auto) or at least 32 completion tokens.',
              })
              .optional(),
            entity_extract_max_prompt_tokens: z
              .number()
              .int()
              .min(0)
              .refine((value) => value === 0 || value >= 1024, {
                message: 'Use 0 (auto) or at least 1024 prompt tokens.',
              })
              .optional(),
            entity_extract_max_requests_per_minute: z
              .number()
              .int()
              .min(0)
              .optional(),
            entity_extract_max_concurrent_requests: z
              .number()
              .int()
              .min(0)
              .optional(),
            entity_extract_max_parallel_documents: z
              .number()
              .int()
              .min(0)
              .optional(),
            entity_extract_context_window_tokens: z
              .number()
              .int()
              .min(0)
              .optional(),
            entity_extract_system_prompt_prefix: z
              .string()
              .max(4096)
              .optional(),
            entity_extract_request_timeout_seconds: z
              .number()
              .int()
              .min(30)
              .max(3600)
              .optional(),
            entity_extract_stream: z.boolean().optional(),
            entity_extract_prompt_profile: z
              .enum(['legacy', 'compact'])
              .optional(),
            entity_extract_pre_admission_split_mode: z
              .enum(['off', 'dense'])
              .optional(),
            entity_extract_dense_source_token_budget: z
              .number()
              .int()
              .min(128)
              .max(8196)
              .optional(),
            entity_extract_description_consolidation_mode: z
              .enum(['llm', 'deterministic'])
              .optional(),
            build_subgraph_idle_timeout_seconds: z
              .number()
              .int()
              .min(0)
              .max(86400)
              .optional(),
            batch_chunk_token_size: z
              .number()
              .int()
              .min(512)
              .max(8196)
              .optional(),
          })
          .refine(
            (data) => {
              if (
                data.use_graphrag &&
                (!data.entity_types || data.entity_types.length === 0)
              ) {
                return false;
              }
              return true;
            },
            {
              message: 'Please enter Entity types',
              path: ['entity_types'],
            },
          ),
        metadata: z.any().optional(),
        built_in_metadata: z
          .array(
            z.object({
              key: z.string().optional(),
              type: z.string().optional(),
            }),
          )
          .nullish(),
        enable_metadata: z.boolean().nullish(),
        llm_id: z.string().nullish(),
        // Table parser: "auto" = all columns both, "manual" = use column role selector
        table_column_mode: z.enum(['auto', 'manual']).nullish(),
        // Table parser: column name -> role (indexing | metadata | both); legacy "vectorize" -> indexing
        table_column_roles: z
          .record(
            z
              .enum(['indexing', 'metadata', 'both', 'vectorize'])
              .transform((role) => (role === 'vectorize' ? 'indexing' : role)),
          )
          .nullish(),
        // Table parser: column names list (set by backend after first parse)
        table_column_names: z.array(z.string()).nullish(),
        // Stored configs carry JSON null for unset vision and visual-graph
        // keys (lab and production); a refused null on a hidden field would
        // block every save of the dataset.
        vision_retrieval_id: z.string().nullish(),
        tenant_vision_retrieval_id: z
          .union([z.string(), z.number().int()])
          .nullable()
          .optional(),
        symbol_domain: z.string().nullish(),
        visual_graph_enabled: z.boolean().nullish(),
        visual_graph_align_k: z.number().nullish(),
        visual_graph_neighbor_k: z.number().nullish(),
        visual_graph_cluster_size: z.number().nullish(),
        visual_graph_clusters: z.boolean().nullish(),
        visual_graph_harvest: z.boolean().nullish(),
        visual_graph_text_k: z.number().nullish(),
        visual_graph_text_vision_budget: z.number().min(0).nullish(),
        visual_graph_scope: z.string().nullish(),
        vision_sparse_mode: z.string().optional(),
        vision_sparse_model_id: z.string().nullish(),
        vision_quantization: z.string().optional(),
        vision_token_pool: z.string().optional(),
        vision_batch_size: z.coerce.number().optional(),
        vision_page_dpi: z.coerce.number().optional(),
        vision_candidate_k: z.number().optional(),
        vision_topk: z.number().optional(),
        vision_sparse_topk: z.number().optional(),
        vision_rrf_k: z.number().optional(),
        vision_rrf_weights: z.string().optional(),
        vision_answer_expansion: z.boolean().optional(),
        vision_use_toolkit: z.boolean().optional(),
        vision_pool_strategy: z.string().optional(),
        vision_pool_max_rows: z.coerce.number().optional(),
        vision_autocrop: z.boolean().optional(),
        vision_autocrop_threshold: z.coerce.number().optional(),
        vision_search_stages: z.coerce.number().optional(),
        vision_global_prefetch_k: z.coerce.number().optional(),
        vision_score_threshold: z.coerce.number().optional(),
        vision_iou_threshold: z.coerce.number().optional(),
        vision_patch_percentile: z.coerce.number().optional(),
        vision_patch_snap: z.boolean().optional(),
        vision_adaptive_scope: z.boolean().nullish(),
      })
      .optional(),
    pagerank: z.number(),
    connectors: z
      .array(
        z.object({
          id: z.string().optional(),
          name: z.string().optional(),
          source: z.string().optional(),
          status: z.string().optional(),
          auto_parse: z.string().optional(),
        }),
      )
      .optional(),
    // icon: z.array(z.instanceof(File)),
  })
  .superRefine((data, ctx) => {
    if (data.parse_type === ParseType.BuiltIn && !data.chunk_method) {
      ctx.addIssue({
        path: ['chunk_method'],
        message: t('common.pleaseSelect'),
        code: 'custom',
      });
    }
    if (data.parse_type === ParseType.Pipeline && !data.pipeline_id) {
      ctx.addIssue({
        path: ['pipeline_id'],
        message: t('common.pleaseSelect'),
        code: 'custom',
      });
    }
    if (
      data.parser_config?.enable_vision_rag &&
      !data.parser_config?.vision_retrieval_id
    ) {
      ctx.addIssue({
        path: ['parser_config', 'vision_retrieval_id'],
        message: 'Please select a vision model.',
        code: 'custom',
      });
    }
  });

export const pipelineFormSchema = z.object({
  pipeline_id: z.string().optional(),
  set_default: z.boolean().optional(),
  file_filter: z.string().optional(),
});

// export const linkPiplineFormSchema = pipelineFormSchema.pick({
//   pipeline_id: true,
//   file_filter: true,
// });
// export const editPiplineFormSchema = pipelineFormSchema.pick({
//   set_default: true,
//   file_filter: true,
// });
