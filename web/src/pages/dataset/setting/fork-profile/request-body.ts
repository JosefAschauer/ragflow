import { omit } from 'lodash';

/*
 * The save body of the fork-profile settings form: ports of the fork's
 * buildDatasetUpdateRequestBody (hooks/use-knowledge-request.ts) and
 * extractParserConfigExt / extractRaptorConfigExt (hooks/parser-config-utils.ts)
 * at ragflow_p1 292e19978. Known fork keys stay at the top of parser_config;
 * every other key goes under parser_config.ext.
 */

/**
 * Extracts Raptor configuration with extra fields merged into ext.
 * @param raptorConfig - The raptor configuration object
 * @returns Processed raptor config with extra fields in ext
 */
export const extractRaptorConfigExt = (
  raptorConfig: Record<string, any> | undefined,
) => {
  if (!raptorConfig) return raptorConfig;
  const {
    use_raptor,
    prompt,
    max_token,
    clustering_threshold,
    threshold,
    clustering_ratio,
    max_cluster,
    random_seed,
    scope,
    clustering_method,
    tree_builder,
    auto_disable_for_structured_data,
    ext,
    ...raptorExt
  } = raptorConfig;
  const extClusteringMethod = ext?.clustering_method;
  const normalizedClusteringMethod =
    clustering_method ?? extClusteringMethod ?? 'gmm';
  const normalizedTreeBuilder = tree_builder ?? ext?.tree_builder ?? 'raptor';

  return {
    use_raptor,
    prompt,
    max_token,
    clustering_threshold: clustering_threshold ?? threshold,
    clustering_ratio,
    max_cluster,
    random_seed,
    scope,
    auto_disable_for_structured_data,
    clustering_method: normalizedClusteringMethod,
    tree_builder: normalizedTreeBuilder,
    ext: { ...ext, ...raptorExt },
  };
};

/**
 * Extracts Parser configuration with extra fields merged into ext.
 * @param parserConfig - The parser configuration object
 * @returns Processed parser config with extra fields in ext
 */
export const extractParserConfigExt = (
  parserConfig: Record<string, any> | undefined,
) => {
  if (!parserConfig) return parserConfig;
  const {
    auto_keywords,
    auto_questions,
    chunk_token_num,
    delimiter,
    graphrag,
    html4excel,
    layout_recognize,
    raptor,
    tag_kb_ids,
    topn_tags,
    filename_embd_weight,
    task_page_size,
    pages,
    children_delimiter,
    use_parent_child,
    enable_children,
    enable_vision_rag,
    artifact_enrichment_enabled,
    artifact_enrichment_vlm_model,
    artifact_heading_prefix_enabled,
    vision_retrieval_id,
    tenant_vision_retrieval_id,
    vision_sparse_mode,
    vision_sparse_model_id,
    vision_batch_size,
    vision_page_dpi,
    vision_candidate_k,
    vision_topk,
    vision_sparse_topk,
    vision_rrf_k,
    vision_rrf_weights,
    vision_answer_expansion,
    vision_use_toolkit,
    vision_pool_strategy,
    vision_pool_max_rows,
    vision_autocrop,
    vision_autocrop_threshold,
    vision_search_stages,
    vision_global_prefetch_k,
    vision_score_threshold,
    vision_iou_threshold,
    vision_patch_percentile,
    vision_patch_snap,
    image_table_context_window,
    ext,
    ...parserExt
  } = parserConfig;
  return {
    auto_keywords,
    auto_questions,
    chunk_token_num,
    delimiter,
    graphrag,
    html4excel,
    layout_recognize,
    raptor: extractRaptorConfigExt(raptor),
    tag_kb_ids,
    topn_tags,
    filename_embd_weight,
    task_page_size,
    pages,
    children_delimiter,
    enable_children,
    parent_child: enable_children
      ? {
          children_delimiter,
          use_parent_child: use_parent_child ?? enable_children,
        }
      : undefined,
    enable_vision_rag,
    artifact_enrichment_enabled,
    artifact_enrichment_vlm_model,
    artifact_heading_prefix_enabled,
    vision_retrieval_id,
    tenant_vision_retrieval_id,
    vision_sparse_mode,
    vision_sparse_model_id,
    vision_batch_size,
    vision_page_dpi,
    vision_candidate_k,
    vision_topk,
    vision_sparse_topk,
    vision_rrf_k,
    vision_rrf_weights,
    vision_answer_expansion,
    vision_use_toolkit,
    vision_pool_strategy,
    vision_pool_max_rows,
    vision_autocrop,
    vision_autocrop_threshold,
    vision_search_stages,
    vision_global_prefetch_k,
    vision_score_threshold,
    vision_iou_threshold,
    vision_patch_percentile,
    vision_patch_snap,
    ext: {
      ...ext,
      ...parserExt,
      image_table_context_window,
      image_context_size: image_table_context_window,
      table_context_size: image_table_context_window,
    },
  };
};

type UpdateKnowledgeParams = {
  kb_id?: string;
  name?: string;
  embedding_model?: string;
  chunk_method?: string | null;
  pipeline_id?: string | null;
  parseType?: number | null;
  parse_type?: number | null;
  avatar?: string | null;
  description?: string;
  permission?: string;
  pagerank?: number;
  parser_config?: Record<string, any>;
  language?: string;
  [key: string]: any;
};

export const buildDatasetUpdateRequestBody = (
  params: UpdateKnowledgeParams,
) => {
  const {
    name,
    embedding_model,
    chunk_method,
    pipeline_id,
    parseType,
    parse_type,
    avatar,
    description,
    permission,
    pagerank,
    parser_config,
    language,
    ...ext
  } = params;
  const normalizedMode = parseType ?? parse_type ?? null;
  const usesPipeline =
    normalizedMode === 2 || (normalizedMode === null && !!pipeline_id);

  const requestBody: Record<string, any> = {
    name,
    embedding_model,
    avatar,
    description,
    permission,
    pagerank,
    language,
    parser_config: extractParserConfigExt(parser_config),
    ...omit(ext, ['kb_id']),
  };

  if (usesPipeline) {
    requestBody.parse_type = normalizedMode ?? 2;
    requestBody.pipeline_id = pipeline_id;
  } else if (normalizedMode === 1) {
    requestBody.chunk_method = chunk_method;
    requestBody.pipeline_id = null;
  } else {
    if (chunk_method !== undefined) {
      requestBody.chunk_method = chunk_method;
    }
    if (pipeline_id === null) {
      requestBody.pipeline_id = null;
    }
  }

  return Object.fromEntries(
    Object.entries(requestBody).filter(([, value]) => value !== undefined),
  );
};
