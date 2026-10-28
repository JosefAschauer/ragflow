import { extractParserConfigExt } from '../request-body';

describe('extractParserConfigExt', () => {
  it('serializes canonical RAPTOR fields without losing fork extensions', () => {
    const result = extractParserConfigExt({
      raptor: {
        use_raptor: true,
        prompt: 'Summarize {cluster_content}',
        max_token: 256,
        threshold: 0.1,
        max_cluster: 317,
        random_seed: 0,
        scope: 'file',
        clustering_method: 'ahc',
        tree_builder: 'raptor',
      },
    });

    expect(result?.raptor).toMatchObject({
      clustering_threshold: 0.1,
      scope: 'file',
      clustering_method: 'ahc',
      tree_builder: 'raptor',
    });
  });

  it('preserves existing RAPTOR ext clustering values when the top-level field is absent', () => {
    const result = extractParserConfigExt({
      raptor: {
        max_cluster: 512,
        ext: {
          clustering_method: 'ahc',
          tree_builder: 'raptor',
          psi_bucket_size: 1024,
        },
      },
    });

    expect(result?.raptor).toMatchObject({
      clustering_method: 'ahc',
      tree_builder: 'raptor',
      ext: { psi_bucket_size: 1024 },
    });
  });

  it('expands the shared media context knob to both runtime keys', () => {
    const result = extractParserConfigExt({ image_table_context_window: 384 });

    expect(result?.ext).toMatchObject({
      image_table_context_window: 384,
      image_context_size: 384,
      table_context_size: 384,
    });
  });
});
