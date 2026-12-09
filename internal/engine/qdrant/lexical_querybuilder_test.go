package qdrant_test

import (
	"testing"

	"ragflow/internal/engine/qdrant"
	"ragflow/internal/service/nlp"
)

// QueryBuilder's text match must pass the ChunkStore search gate: the boosts
// baked into the lexical vector at write time are QueryBuilder's. A change on
// either side without the other refuses every QueryBuilder text query.
// internal/service/nlp imports this package, so the pin lives in an external
// test package.
func TestQueryBuilderFieldsPassLexicalGate(t *testing.T) {
	expr, _ := nlp.NewQueryBuilder().Question("black cat sleeping near warm fire", "test", 0.3, "")
	if expr == nil {
		t.Fatal("Question returned nil")
	}
	// An empty list passes the gate as the default, so the count comes first.
	if len(expr.Fields) != 7 {
		t.Fatalf("Question fields = %v, want the seven query fields", expr.Fields)
	}
	if !qdrant.SameLexicalFieldSet(expr.Fields) {
		t.Fatalf("Question fields %v are not the ChunkStore lexical field set", expr.Fields)
	}
}
