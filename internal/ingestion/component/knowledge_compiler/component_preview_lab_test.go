package knowledge_compiler

import "testing"

// TestKnowledgeCompiler_Wiki_DebugRunWithoutDataset reproduces the pipeline
// preview scenario: a dataflow canvas run (File → Parser → Chunker →
// Compiler/wiki) executes with tenant_id but no kb_id, because the preview
// TaskContext deliberately carries no KB. The wiki variant must run cache-less
// there instead of failing on the DocStore-backed MAP version cache, keeping
// preview runs side-effect free (same contract as the tokenizer skipping
// embedding and the executor skipping persistence). Both guard variants are
// covered: tenant without dataset and neither scope at all. In both, the
// strict-scope store must never be touched — any access would fail the run.
// It runs through the kept versionedMapEnabledForRun stub call (R6).
func TestKnowledgeCompiler_Wiki_DebugRunWithoutDataset(t *testing.T) {
	store := &strictScopeWikiMapVersions{}
	installStrictScopeWikiDeps(t, store)

	// Inputs mirror a preview run: tenant_id present, no dataset_id/kb_id.
	chunks := invokeWikiCompiler(t, map[string]any{
		"chunks":    wikiScopeFixtureChunks(),
		"doc_id":    "d1",
		"tenant_id": "t1",
	})
	if !hasWikiPageChunk(chunks) {
		t.Fatalf("debug wiki run (tenant, no dataset): no 'page' chunk; got %d chunks", len(chunks))
	}
	if gets, puts := store.storeAccess(); gets != 0 || puts != 0 {
		t.Fatalf("debug wiki run (tenant, no dataset) touched the version cache: gets=%d puts=%d, want 0/0", gets, puts)
	}

	// Neither scope present must also stay on the cache-less path.
	chunks = invokeWikiCompiler(t, map[string]any{
		"chunks": wikiScopeFixtureChunks(),
		"doc_id": "d1",
	})
	if !hasWikiPageChunk(chunks) {
		t.Fatalf("debug wiki run (no scope): no 'page' chunk; got %d chunks", len(chunks))
	}
	if gets, puts := store.storeAccess(); gets != 0 || puts != 0 {
		t.Fatalf("debug wiki run (no scope) touched the version cache: gets=%d puts=%d, want 0/0", gets, puts)
	}
}
