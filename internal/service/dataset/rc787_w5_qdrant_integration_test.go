//go:build integration

package dataset

import (
	"context"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/ingestion/knowledge_compile"
)

// W5 (RC-787 F1, characterization): a dirty compile that resumes after the
// revoke and the first store drop writes its MAP cache row into the dataset's
// compile collection while the knowledgebase row still exists, which recreates
// the collection. The post-commit drop removes it again (and AdmitCreate refuses
// any recreate once the row is gone), so no compile collection is left. It runs
// on the lab's qdrant-go (newX8DD).
func TestRC787W5_MapCacheWriteAfterTheFirstDropLeavesNoCompileCollection(t *testing.T) {
	x := newX8DD(t, "w5", true)
	x.createTenantCollection()
	x.seedCompile(x.view)
	recreated := false
	datasetDeleteRowsSeam = func(kbID string) {
		if kbID != x.kb {
			return
		}
		if x.compileExists() {
			t.Error("the first drop left the compile collection")
		}
		ctx := context.Background()
		if err := x.view.CreateChunkStore(ctx, x.base, x.kb, 4, "naive", "English"); err != nil {
			t.Errorf("recreate the compile store for the MAP cache write: %v", err)
			return
		}
		row := map[string]any{"id": "x8w5-map-cache", "doc_id": knowledge_compile.WikiMapCacheDocID("x8dw5"), "kb_id": x.kb,
			"content_with_weight": "map cache", common.VectorColumnName(4): []float32{1, 0.5, 0.25, 0.125}}
		if _, err := x.view.InsertChunks(ctx, []map[string]any{row}, x.base, x.kb, ""); err != nil {
			t.Errorf("write the MAP cache row: %v", err)
		}
		recreated = x.compileExists()
	}
	t.Cleanup(func() { datasetDeleteRowsSeam = nil })
	if err := x.deleteDataset(); err != nil {
		t.Fatal(err)
	}
	if !recreated {
		t.Fatal("the MAP cache write did not recreate the compile collection before the commit; the pin covers nothing")
	}
	if x.compileExists() {
		t.Error("a compile collection is left after the commit")
	}
	if x.kbRows() != 0 {
		t.Error("the dataset row is still there")
	}
}
