package qdrantcontract

import (
	"context"
	"math"
	"net/http"
	"reflect"
	"testing"
)

func TestUpdateNamedVectorsRejectsInvalidSecondPatchBeforeHTTP(t *testing.T) {
	tests := []struct {
		name       string
		collection string
		first      map[string]any
		second     map[string]any
	}{
		{"text NaN", "ragflow_t", map[string]any{DenseVector: []float64{1}}, map[string]any{DenseVector: []float64{math.NaN()}}},
		{"text infinity", "ragflow_t", map[string]any{DenseVector: []float64{1}}, map[string]any{DenseVector: []float64{math.Inf(1)}}},
		{"empty dense", "ragflow_t", map[string]any{DenseVector: []float64{1}}, map[string]any{DenseVector: []float64{}}},
		{"wrong dense type", "ragflow_t", map[string]any{DenseVector: []float64{1}}, map[string]any{DenseVector: [][]float64{{1}}}},
		{"vision name on text", "ragflow_t", map[string]any{DenseVector: []float64{1}}, map[string]any{VisionLateVector: [][]float64{{1}}}},
		{"text lexical on vision", "ragflow_t_vision", map[string]any{VisionGlobalVector: []float64{1}}, map[string]any{TextLexicalVector: Sparse{}}},
		{"vision global matrix", "ragflow_t_vision", map[string]any{VisionGlobalVector: []float64{1}}, map[string]any{VisionGlobalVector: [][]float64{{1}}}},
		{"vision late flat", "ragflow_t_vision", map[string]any{VisionGlobalVector: []float64{1}}, map[string]any{VisionLateVector: []float64{1}}},
		{"vision dense empty matrix", "ragflow_t_vision", map[string]any{VisionGlobalVector: []float64{1}}, map[string]any{VisionDenseVector: [][]float64{}}},
		{"vision late empty row", "ragflow_t_vision", map[string]any{VisionGlobalVector: []float64{1}}, map[string]any{VisionLateVector: [][]float64{{}}}},
		{"vision dense ragged", "ragflow_t_vision", map[string]any{VisionGlobalVector: []float64{1}}, map[string]any{VisionDenseVector: [][]float64{{1, 2}, {3}}}},
		{"vision late NaN", "ragflow_t_vision", map[string]any{VisionGlobalVector: []float64{1}}, map[string]any{VisionLateVector: [][]float64{{math.NaN()}}}},
		{"vision global infinity", "ragflow_t_vision", map[string]any{VisionGlobalVector: []float64{1}}, map[string]any{VisionGlobalVector: []float64{math.Inf(-1)}}},
		{"sparse infinity", "ragflow_t", map[string]any{DenseVector: []float64{1}}, map[string]any{SparseVectorName: Sparse{Indices: []uint32{1}, Values: []float64{math.Inf(1)}}}},
		{"lexical NaN", "ragflow_t", map[string]any{DenseVector: []float64{1}}, map[string]any{TextLexicalVector: Sparse{Indices: []uint32{1}, Values: []float64{math.NaN()}}}},
		{"sparse mismatch", "ragflow_t", map[string]any{DenseVector: []float64{1}}, map[string]any{SparseVectorName: Sparse{Indices: []uint32{1}}}},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			calls := 0
			c := fixtureClient(t, func(http.ResponseWriter, *http.Request) { calls++ })
			refA := ScopedID{ID: "chunk-a", Scope: Scope{DatasetID: "kb-a", DocID: "doc-a"}}
			refB := ScopedID{ID: "chunk-b", Scope: refA.Scope}
			err := c.UpdateNamedVectors(context.Background(), tt.collection, []VectorUpdate{{Ref: refA, Vectors: tt.first}, {Ref: refB, Vectors: tt.second}})
			if err == nil || calls != 0 {
				t.Fatalf("invalid patch: err=%v calls=%d", err, calls)
			}
		})
	}
}

func TestUpdateNamedVectorsValidBatch(t *testing.T) {
	tests := []struct {
		name       string
		collection string
		vectors    []map[string]any
		wantSparse bool
	}{
		{"text", "ragflow_t", []map[string]any{{DenseVector: []float64{1, 0}}, {SparseVectorName: Sparse{}, TextLexicalVector: Sparse{Indices: []uint32{2}, Values: []float64{0.5}}}}, true},
		{"vision", "ragflow_t_vision", []map[string]any{{VisionDenseVector: [][]float64{{1, 0}, {0, 1}}}, {VisionLateVector: [][]float64{{1}, {0}}, VisionGlobalVector: []float64{0.5}, SparseVectorName: Sparse{}}}, true},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			refs := []ScopedID{
				{ID: "chunk-a", Scope: Scope{DatasetID: "kb-a", DocID: "doc-a"}},
				{ID: "chunk-b", Scope: Scope{DatasetID: "kb-a", DocID: "doc-a"}},
			}
			calls, writes := 0, 0
			c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
				calls++
				switch r.URL.Path {
				case "/collections/" + tt.collection + "/points":
					if r.Method != "POST" || writes != 0 {
						t.Fatalf("ownership read order: %s writes=%d", r.Method, writes)
					}
					points := make([]any, 0, len(refs))
					for _, ref := range refs {
						id, _ := StorageID(ref.ID)
						points = append(points, map[string]any{"id": id, "payload": map[string]any{"id": ref.ID, "kb_id": ref.Scope.DatasetID, "doc_id": ref.Scope.DocID}})
					}
					respond(w, points)
				case "/collections/" + tt.collection + "/points/vectors":
					if r.Method != "PUT" || r.URL.Query().Get("wait") != "true" || writes >= len(refs) {
						t.Fatalf("unexpected vector write %s %s", r.Method, r.URL)
					}
					body := decode(t, r)
					point := body["points"].([]any)[0].(map[string]any)
					id, _ := StorageID(refs[writes].ID)
					if point["id"] != id {
						t.Fatalf("write ID %v want %v", point["id"], id)
					}
					filter := body["update_filter"].(map[string]any)["must"].([]any)
					if len(filter) != 3 || !reflect.DeepEqual(filter[2].(map[string]any)["has_id"], []any{id}) {
						t.Fatalf("missing scoped ID filter: %#v", filter)
					}
					if tt.wantSparse && writes == 1 {
						sparse := point["vector"].(map[string]any)[SparseVectorName].(map[string]any)
						if !reflect.DeepEqual(sparse["indices"], []any{}) || !reflect.DeepEqual(sparse["values"], []any{}) {
							t.Fatalf("empty sparse wire: %#v", sparse)
						}
					}
					writes++
					respond(w, map[string]any{"status": "completed"})
				default:
					t.Fatalf("unexpected HTTP request %s %s", r.Method, r.URL)
				}
			})
			updates := []VectorUpdate{{Ref: refs[0], Vectors: tt.vectors[0]}, {Ref: refs[1], Vectors: tt.vectors[1]}}
			if err := c.UpdateNamedVectors(context.Background(), tt.collection, updates); err != nil || calls != 3 || writes != 2 {
				t.Fatalf("valid batch: err=%v calls=%d writes=%d", err, calls, writes)
			}
		})
	}
}
