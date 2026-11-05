import { formSchema } from '../form-schema';

describe('dataset setting form schema', () => {
  it('preserves modern vision parser config fields during validation', () => {
    const parsed = formSchema.parse({
      parse_type: 1,
      name: 'Vision KB',
      embedding_model: 'embed-1',
      chunk_method: 'naive',
      pagerank: 0,
      parser_config: {
        layout_recognize: 'DeepDOC',
        chunk_token_num: 512,
        delimiter: '\n',
        enable_children: false,
        children_delimiter: '',
        html4excel: false,
        raptor: {},
        graphrag: {},
        enable_vision_rag: true,
        artifact_enrichment_enabled: true,
        vision_retrieval_id: 'vision-retrieval-1',
        vision_use_toolkit: true,
        vision_autocrop: true,
        vision_autocrop_threshold: 0.95,
        vision_pool_strategy: 'auto',
        vision_pool_max_rows: 32,
        vision_search_stages: 2,
        vision_global_prefetch_k: 512,
        vision_score_threshold: 0,
        vision_iou_threshold: 0.3,
        vision_patch_percentile: 75,
        vision_patch_snap: true,
      },
    });

    expect(parsed.parser_config?.vision_use_toolkit).toBe(true);
    // Artifact-group enrichment gate (RFC §9, slice 3b-1): the python form schema
    // is a closed object (no passthrough) — an undeclared key would be stripped
    // by Zod and never reach the save payload.
    expect(parsed.parser_config?.artifact_enrichment_enabled).toBe(true);
    expect(parsed.parser_config?.vision_autocrop_threshold).toBe(0.95);
    expect(parsed.parser_config?.vision_pool_strategy).toBe('auto');
    expect(parsed.parser_config?.vision_patch_percentile).toBe(75);
    expect(parsed.parser_config?.vision_patch_snap).toBe(true); // invariant 208
  });

  it('admits the JSON nulls stored for unset vision and visual-graph keys', () => {
    const nullable = [
      'vision_retrieval_id',
      'symbol_domain',
      'visual_graph_enabled',
      'visual_graph_align_k',
      'visual_graph_neighbor_k',
      'visual_graph_cluster_size',
      'visual_graph_clusters',
      'visual_graph_harvest',
      'visual_graph_text_k',
      'visual_graph_text_vision_budget',
      'visual_graph_scope',
    ];
    const result = formSchema.safeParse({
      parse_type: 1,
      name: 'Text KB',
      embedding_model: 'embed-1',
      chunk_method: 'naive',
      pagerank: 0,
      parser_config: {
        layout_recognize: 'DeepDOC',
        chunk_token_num: 512,
        delimiter: '\n',
        enable_children: false,
        children_delimiter: '',
        html4excel: false,
        raptor: {},
        graphrag: {},
        enable_vision_rag: false,
        tenant_vision_retrieval_id: null,
        ...Object.fromEntries(nullable.map((key) => [key, null])),
      },
    });

    expect(result.error?.issues ?? []).toEqual([]);
    for (const key of nullable) {
      expect(result.data?.parser_config).toHaveProperty(key, null);
    }
  });

  // Fork inv-214 (RC-36): every key whose backend ParserConfig field is
  // `| None` admits a stored null, one key at a time.
  it.each([
    'image_table_context_window',
    'overlapped_percent',
    'mineru_parse_method',
    'mineru_formula_enable',
    'mineru_table_enable',
    'mineru_lang',
    'built_in_metadata',
    'enable_metadata',
    'llm_id',
    'table_column_mode',
    'table_column_roles',
    'table_column_names',
    'vision_sparse_model_id',
  ])('admits a stored null for %s (RC-36)', (key) => {
    const result = formSchema.safeParse({
      parse_type: 1,
      name: 'Text KB',
      embedding_model: 'embed-1',
      chunk_method: 'naive',
      pagerank: 0,
      parser_config: {
        layout_recognize: 'DeepDOC',
        chunk_token_num: 512,
        delimiter: '\n',
        enable_children: false,
        children_delimiter: '',
        html4excel: false,
        raptor: {},
        graphrag: {},
        enable_vision_rag: false,
        [key]: null,
      },
    });

    expect(result.error?.issues ?? []).toEqual([]);
    expect(result.data?.parser_config).toHaveProperty(key, null);
  });

  it('refuses vision on without a vision model', () => {
    const result = formSchema.safeParse({
      parse_type: 1,
      name: 'Vision KB',
      embedding_model: 'embed-1',
      chunk_method: 'naive',
      pagerank: 0,
      parser_config: {
        layout_recognize: 'DeepDOC',
        chunk_token_num: 512,
        delimiter: '\n',
        enable_children: false,
        children_delimiter: '',
        html4excel: false,
        raptor: {},
        graphrag: {},
        enable_vision_rag: true,
        vision_retrieval_id: null,
      },
    });

    expect(result.success).toBe(false);
    expect(result.error?.issues.map((x) => x.path.join('.'))).toEqual([
      'parser_config.vision_retrieval_id',
    ]);
  });

  it('preserves a GraphRAG extraction system prefix', () => {
    const parsed = formSchema.parse({
      parse_type: 1,
      name: 'Graph KB',
      embedding_model: 'embed-1',
      chunk_method: 'naive',
      pagerank: 0,
      parser_config: {
        layout_recognize: 'DeepDOC',
        chunk_token_num: 512,
        delimiter: '\n',
        enable_children: false,
        children_delimiter: '',
        html4excel: false,
        raptor: {},
        graphrag: {
          entity_extract_max_gleanings: 0,
          entity_extract_max_completion_tokens: 2048,
          entity_extract_max_prompt_tokens: 24576,
          entity_extract_max_requests_per_minute: 50000,
          entity_extract_max_concurrent_requests: 3,
          entity_extract_max_parallel_documents: 2,
          entity_extract_context_window_tokens: 16384,
          entity_extract_system_prompt_prefix: '/no_think',
          entity_extract_request_timeout_seconds: 300,
          entity_extract_stream: true,
          entity_extract_prompt_profile: 'compact',
          entity_extract_pre_admission_split_mode: 'dense',
          entity_extract_dense_source_token_budget: 1024,
          entity_extract_description_consolidation_mode: 'deterministic',
        },
      },
    });

    expect(
      parsed.parser_config?.graphrag?.entity_extract_system_prompt_prefix,
    ).toBe('/no_think');
    expect(parsed.parser_config?.graphrag?.entity_extract_max_gleanings).toBe(
      0,
    );
    expect(
      parsed.parser_config?.graphrag?.entity_extract_max_completion_tokens,
    ).toBe(2048);
    expect(
      parsed.parser_config?.graphrag?.entity_extract_max_requests_per_minute,
    ).toBe(50000);
    expect(
      parsed.parser_config?.graphrag?.entity_extract_max_concurrent_requests,
    ).toBe(3);
    expect(
      parsed.parser_config?.graphrag?.entity_extract_max_parallel_documents,
    ).toBe(2);
    expect(
      parsed.parser_config?.graphrag?.entity_extract_context_window_tokens,
    ).toBe(16384);
    expect(parsed.parser_config?.graphrag?.entity_extract_stream).toBe(true);
    expect(parsed.parser_config?.graphrag?.entity_extract_prompt_profile).toBe(
      'compact',
    );
    expect(
      parsed.parser_config?.graphrag?.entity_extract_pre_admission_split_mode,
    ).toBe('dense');
    expect(
      parsed.parser_config?.graphrag?.entity_extract_dense_source_token_budget,
    ).toBe(1024);
    expect(
      parsed.parser_config?.graphrag
        ?.entity_extract_description_consolidation_mode,
    ).toBe('deterministic');
  });

  it('accepts explicit auto tokens, removes GET-only diagnostics, and rejects invalid nonzero minimums', () => {
    const base = {
      parse_type: 1,
      name: 'Auto Graph KB',
      embedding_model: 'embed-1',
      chunk_method: 'naive',
      pagerank: 0,
      graphrag_effective_limits: { available: true },
      parser_config: {
        layout_recognize: 'DeepDOC',
        chunk_token_num: 512,
        delimiter: '\n',
        enable_children: false,
        children_delimiter: '',
        html4excel: false,
        raptor: {},
        graphrag: {
          entity_extract_max_completion_tokens: 0,
          entity_extract_max_prompt_tokens: 0,
          entity_extract_max_parallel_documents: 0,
        },
      },
    };
    const parsed = formSchema.parse(base);

    expect(
      parsed.parser_config?.graphrag?.entity_extract_max_completion_tokens,
    ).toBe(0);
    expect(
      parsed.parser_config?.graphrag?.entity_extract_max_prompt_tokens,
    ).toBe(0);
    expect(parsed).not.toHaveProperty('graphrag_effective_limits');
    expect(
      formSchema.safeParse({
        ...base,
        parser_config: {
          ...base.parser_config,
          graphrag: { entity_extract_max_completion_tokens: 31 },
        },
      }).success,
    ).toBe(false);
    expect(
      formSchema.safeParse({
        ...base,
        parser_config: {
          ...base.parser_config,
          graphrag: { entity_extract_max_prompt_tokens: 1023 },
        },
      }).success,
    ).toBe(false);
  });

  it('preserves a supported explicit Docling OCR language', () => {
    const parsed = formSchema.parse({
      parse_type: 1,
      name: 'Russian scans',
      embedding_model: 'embed-1',
      chunk_method: 'naive',
      pagerank: 0,
      parser_config: {
        layout_recognize: 'Docling',
        chunk_token_num: 512,
        delimiter: '\n',
        enable_children: false,
        children_delimiter: '',
        html4excel: false,
        raptor: {},
        graphrag: {},
        ocr: {
          mode: 'explicit',
          languages: ['ru'],
          scan_policy: 'force',
        },
      },
    });

    expect(parsed.parser_config?.ocr).toEqual({
      mode: 'explicit',
      languages: ['ru'],
      scan_policy: 'force',
    });
  });

  it('rejects explicit OCR mode without a language', () => {
    const result = formSchema.safeParse({
      parse_type: 1,
      name: 'Invalid OCR settings',
      embedding_model: 'embed-1',
      chunk_method: 'naive',
      pagerank: 0,
      parser_config: {
        layout_recognize: 'Docling',
        chunk_token_num: 512,
        delimiter: '\n',
        enable_children: false,
        children_delimiter: '',
        html4excel: false,
        raptor: {},
        graphrag: {},
        ocr: {
          mode: 'explicit',
          languages: [],
          scan_policy: 'auto',
        },
      },
    });

    expect(result.success).toBe(false);
  });
});
