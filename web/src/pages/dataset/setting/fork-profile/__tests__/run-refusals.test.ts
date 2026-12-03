import {
  refusesArtifactHeadingPrefix,
  refusesParentChunks,
  refusesParser,
  refusesRaptor,
  refusesTagKb,
  refusesVisualGraph,
} from '../run-refusals';

// One case per admission predicate of the lab parse run
// (vision_sidecar/canonical_plan.py admission).
describe('run refusals of stored settings', () => {
  it('parser: only naive with DeepDOC or Docling', () => {
    expect(refusesParser('naive', 'DeepDOC')).toBe(false);
    expect(refusesParser('naive', 'Docling')).toBe(false);
    expect(refusesParser('naive', undefined)).toBe(false);
    expect(refusesParser('book', 'DeepDOC')).toBe(true);
    expect(refusesParser('naive', 'MinerU')).toBe(true);
    expect(refusesParser('naive', 'Plain Text')).toBe(true);
  });

  it('raptor: do_raptor, not use_raptor', () => {
    expect(refusesRaptor({ use_raptor: true })).toBe(false);
    expect(refusesRaptor({ do_raptor: true })).toBe(true);
    expect(refusesRaptor(undefined)).toBe(false);
    expect(refusesRaptor('yes')).toBe(true);
  });

  it('artifact_heading_prefix: the flag only while enrichment is on', () => {
    expect(refusesArtifactHeadingPrefix(true, true)).toBe(true);
    expect(refusesArtifactHeadingPrefix(false, true)).toBe(false);
    expect(refusesArtifactHeadingPrefix(undefined, true)).toBe(false);
    expect(refusesArtifactHeadingPrefix(true, false)).toBe(false);
  });

  it('visual_graph: the flag itself', () => {
    expect(refusesVisualGraph(true)).toBe(true);
    expect(refusesVisualGraph(false)).toBe(false);
  });

  it('tag_kb: tag sets only; keywords, questions and metadata run', () => {
    expect(refusesTagKb(['kb-tags'])).toBe(true);
    expect(refusesTagKb([])).toBe(false);
    expect(refusesTagKb(undefined)).toBe(false);
    expect(refusesTagKb(null)).toBe(false);
  });

  it('parent_chunks: a non-empty child delimiter', () => {
    expect(refusesParentChunks('\n')).toBe(true);
    expect(refusesParentChunks('')).toBe(false);
    expect(refusesParentChunks(undefined)).toBe(false);
  });

  it('a TOC dataset on naive DeepDOC refuses nothing', () => {
    expect(refusesParser('naive', 'DeepDOC')).toBe(false);
    expect(refusesTagKb(undefined)).toBe(false);
    expect(refusesParentChunks('')).toBe(false);
  });
});
