import { buildDatasetUpdateRequestBody } from '../request-body';

describe('buildDatasetUpdateRequestBody', () => {
  it('preserves vision fields at the top level of parser_config', () => {
    const body = buildDatasetUpdateRequestBody({
      name: 'test-kb',
      embedding_model: 'jina-embeddings-v3',
      parser_config: {
        enable_vision_rag: true,
        artifact_enrichment_enabled: true,
        artifact_enrichment_vlm_model: 'qwen2.5-vl-3b-instruct-AWQ',
        artifact_heading_prefix_enabled: true,
        vision_retrieval_id: 'colqwen2.5-v0.2',
        vision_batch_size: 16,
        vision_page_dpi: 200,
        vision_sparse_mode: 'fastembed',
        vision_sparse_model_id: 'prithivida/Splade_PP_en_v1',
        vision_candidate_k: 256,
        vision_topk: 30,
        vision_sparse_topk: 32,
        vision_rrf_k: 100,
        vision_rrf_weights: '0.30,0.15,0.55',
        vision_answer_expansion: true,
        vision_use_toolkit: false,
        vision_pool_strategy: 'gaussian',
        vision_pool_max_rows: 64,
        vision_autocrop: false,
        vision_autocrop_threshold: 0.85,
        vision_search_stages: 3,
        vision_global_prefetch_k: 1024,
        vision_score_threshold: 0.1,
        vision_iou_threshold: 0.4,
        vision_patch_percentile: 80,
        vision_patch_snap: true,
        chunk_token_num: 512,
        pages: [[1, 10]],
      },
      chunk_method: 'naive',
    });

    const pc = body.parser_config;
    expect(pc).toBeDefined();

    expect(pc.enable_vision_rag).toBe(true);
    // Artifact-group enrichment gate (RFC §9, slice 3b-1): must be listed in
    // extractParserConfigExt or it is silently rest-collected out of the config.
    expect(pc.artifact_enrichment_enabled).toBe(true);
    // §3c residual-VLM model id (P2-3b): same whitelist requirement — must survive
    // extractParserConfigExt to reach the backend ParserConfig.
    expect(pc.artifact_enrichment_vlm_model).toBe('qwen2.5-vl-3b-instruct-AWQ');
    expect(pc.artifact_heading_prefix_enabled).toBe(true); // P3 gate survives the whitelist
    expect(pc.vision_retrieval_id).toBe('colqwen2.5-v0.2');
    expect(pc.vision_batch_size).toBe(16);
    expect(pc.vision_page_dpi).toBe(200);
    expect(pc.vision_sparse_mode).toBe('fastembed');
    expect(pc.vision_sparse_model_id).toBe('prithivida/Splade_PP_en_v1');
    expect(pc.vision_candidate_k).toBe(256);
    expect(pc.vision_topk).toBe(30);
    expect(pc.vision_sparse_topk).toBe(32);
    expect(pc.vision_rrf_k).toBe(100);
    expect(pc.vision_rrf_weights).toBe('0.30,0.15,0.55');
    expect(pc.vision_answer_expansion).toBe(true);
    expect(pc.vision_use_toolkit).toBe(false);
    expect(pc.vision_pool_strategy).toBe('gaussian');
    expect(pc.vision_pool_max_rows).toBe(64);
    expect(pc.vision_autocrop).toBe(false);
    expect(pc.vision_autocrop_threshold).toBe(0.85);
    expect(pc.vision_search_stages).toBe(3);
    expect(pc.vision_global_prefetch_k).toBe(1024);
    expect(pc.vision_score_threshold).toBe(0.1);
    expect(pc.vision_iou_threshold).toBe(0.4);
    expect(pc.vision_patch_percentile).toBe(80);
    // Invariant 208: an unlisted key is rest-collected into ext and the backend never sees it.
    expect(pc.vision_patch_snap).toBe(true);
    expect(pc.ext?.vision_patch_snap).toBeUndefined();
  });

  it('does not nest vision fields under ext', () => {
    const body = buildDatasetUpdateRequestBody({
      name: 'test-kb',
      parser_config: {
        enable_vision_rag: true,
        artifact_enrichment_enabled: true,
        artifact_enrichment_vlm_model: 'qwen2.5-vl-3b-instruct-AWQ',
        vision_topk: 42,
        vision_rrf_weights: '0.40,0.10,0.50',
        pages: [[1, 5]],
      },
    });

    const pc = body.parser_config;
    expect(pc).toBeDefined();

    // Vision fields must be at the top level, not inside ext.
    expect(pc.enable_vision_rag).toBe(true);
    expect(pc.artifact_enrichment_enabled).toBe(true);
    expect(pc.artifact_enrichment_vlm_model).toBe('qwen2.5-vl-3b-instruct-AWQ');
    expect(pc.vision_topk).toBe(42);
    expect(pc.vision_rrf_weights).toBe('0.40,0.10,0.50');

    // ext must not contain vision fields.
    const ext = pc.ext ?? {};
    expect(ext.enable_vision_rag).toBeUndefined();
    expect(ext.artifact_enrichment_enabled).toBeUndefined();
    expect(ext.artifact_enrichment_vlm_model).toBeUndefined();
    expect(ext.vision_topk).toBeUndefined();
    expect(ext.vision_rrf_weights).toBeUndefined();
  });

  it('preserves true ext keys that are not vision fields', () => {
    const body = buildDatasetUpdateRequestBody({
      name: 'test-kb',
      parser_config: {
        enable_vision_rag: true,
        pages: [[1, 10]],
        ext: { custom_plugin: 'my-plugin', threshold: 0.7 },
      },
    });

    const ext = body.parser_config.ext ?? {};
    expect(ext.custom_plugin).toBe('my-plugin');
    expect(ext.threshold).toBe(0.7);
  });

  it('handles undefined parser_config gracefully', () => {
    const body = buildDatasetUpdateRequestBody({
      name: 'test-kb',
    });

    expect(body.parser_config).toBeUndefined();
    expect(body.name).toBe('test-kb');
  });

  it('handles empty parser_config', () => {
    const body = buildDatasetUpdateRequestBody({
      name: 'test-kb',
      parser_config: {},
    });

    expect(body.parser_config).toBeDefined();
    expect(body.parser_config.enable_vision_rag).toBeUndefined();
  });
});
