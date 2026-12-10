package knowledge_compiler

import (
	"testing"

	"ragflow/internal/ingestion/component/knowledge_compiler/common"
)

// TestLabProductsToChunkDocsTimelineKind restores the timeline row of
// TestProductsToChunkDocsCanonicalKinds from the upstream parent of the
// timeline removal.
func TestLabProductsToChunkDocsTimelineKind(t *testing.T) {
	docs, err := productsToChunkDocs([]common.Product{{ID: "row", Kind: "timeline", Variant: common.VariantStructure, Content: "summary",
		Meta: map[string]any{"compile_kwd": "list", "kind": "entity", "page_type": "concept"}}}, "")
	if err != nil {
		t.Fatal(err)
	}
	if got := docs[0].ToMap()["compile_kwd"]; got != "timeline" {
		t.Errorf("compile_kwd = %v, want timeline", got)
	}
}
