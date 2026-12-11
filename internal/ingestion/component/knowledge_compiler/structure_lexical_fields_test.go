package knowledge_compiler

import (
	"testing"

	"ragflow/internal/ingestion/component/knowledge_compiler/common"
)

// P11e (RC-644), the document-level half of the producer rule behind
// fields_cover_rows: the structure rows productsToChunkDocs emits (entity and
// relation) carry no lexical field outside content_ltks/content_sm_ltks, the
// claim the document graph's keyword fallback makes for them.
func TestStructureChunkDocsCarryOnlyContentLexicalFields(t *testing.T) {
	docs, err := productsToChunkDocs([]common.Product{
		{ID: "e1", DocID: "d1", Kind: "graph", Variant: common.VariantStructure,
			Content: `{"name":"Alpha","type":"concept","description":"alpha"}`,
			Meta:    map[string]any{"kind": "entity", "name": "Alpha", "entity_type": "concept", "title": "Alpha", "mention_count": 2}},
		{ID: "r1", DocID: "d1", Kind: "graph", Variant: common.VariantStructure,
			Content: `{"from":"Alpha","to":"Beta","type":"feeds","description":"alpha feeds beta"}`,
			Meta:    map[string]any{"kind": "relation", "from": "Alpha", "to": "Beta", "title": "Alpha feeds Beta"}},
	}, "English")
	if err != nil {
		t.Fatal(err)
	}
	var offending []string
	for _, doc := range docs {
		row := doc.ToMap()
		for _, field := range []string{"title_tks", "title_sm_tks", "important_kwd", "important_tks", "question_tks"} {
			if _, ok := row[field]; ok {
				offending = append(offending, row["type_kwd"].(string)+"."+field)
			}
		}
	}
	if len(docs) != 2 || len(offending) > 0 {
		t.Fatalf("%d structure rows carry %v; want two rows with no lexical field outside content_ltks/content_sm_ltks", len(docs), offending)
	}
}
