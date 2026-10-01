package qdrantcontract

import (
	"context"
	"errors"
	"net/http"
	"reflect"
	"testing"
)

func TestHybridRRFUsesScopedPrefetch(t *testing.T) {
	calls := 0
	c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		calls++
		if r.URL.Path != "/collections/ragflow_t/points/query" {
			t.Fatalf("path %s", r.URL)
		}
		body := decode(t, r)
		if body["query"].(map[string]any)["fusion"] != "rrf" {
			t.Fatalf("fusion: %#v", body)
		}
		prefetch := body["prefetch"].([]any)
		if len(prefetch) != 2 || prefetch[0].(map[string]any)["using"] != DenseVector || prefetch[1].(map[string]any)["using"] != SparseVectorName {
			t.Fatalf("prefetch: %#v", prefetch)
		}
		for _, part := range prefetch {
			must := part.(map[string]any)["filter"].(map[string]any)["must"].([]any)
			if len(must) != 2 || must[0].(map[string]any)["key"] != "kb_id" || must[1].(map[string]any)["key"] != "doc_id" {
				t.Fatalf("prefetch scope: %#v", must)
			}
		}
		if prefetch[0].(map[string]any)["limit"] != float64(11) || prefetch[1].(map[string]any)["limit"] != float64(7) || body["limit"] != float64(3) || body["offset"] != float64(2) {
			t.Fatalf("independent prefetch budgets: %#v", body)
		}
		if prefetch[0].(map[string]any)["score_threshold"] != 0.62 || body["score_threshold"] != nil {
			t.Fatalf("dense prefetch threshold: %#v", body)
		}
		respond(w, map[string]any{"points": []any{map[string]any{"id": "stored", "score": 0.7, "payload": map[string]any{"id": "chunk-a", "kb_id": "kb-a", "doc_id": "doc-a"}}}})
	})
	threshold := 0.62
	dense := Query{Using: DenseVector, Dense: []float64{1, 0}, DatasetIDs: []string{"kb-a"}, DocID: "doc-a", Limit: 3, TopN: 11, Offset: 2, PrefetchScoreThreshold: &threshold}
	sparse := Query{Using: SparseVectorName, Sparse: &Sparse{Indices: []uint32{1}, Values: []float64{0.5}}, DatasetIDs: []string{"kb-a"}, DocID: "doc-a", TopN: 7}
	hits, err := c.QueryHybrid(context.Background(), "ragflow_t", dense, sparse)
	if err != nil || calls != 1 || len(hits) != 1 || hits[0].ID != "chunk-a" {
		t.Fatalf("hybrid %#v %v calls=%d", hits, err, calls)
	}
}

func TestVisionCascadeGlobalPooledSparseAndRescore(t *testing.T) {
	calls := 0
	c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		calls++
		body := decode(t, r)
		if body["using"] != VisionLateVector || body["score_threshold"] != 0.3 {
			t.Fatalf("final query: %#v", body)
		}
		prefetch := body["prefetch"].([]any)
		if len(prefetch) != 2 {
			t.Fatalf("stage count: %#v", prefetch)
		}
		pooled := prefetch[0].(map[string]any)
		if pooled["using"] != VisionDenseVector || pooled["prefetch"].(map[string]any)["using"] != VisionGlobalVector || prefetch[1].(map[string]any)["using"] != SparseVectorName {
			t.Fatalf("cascade: %#v", prefetch)
		}
		if pooled["prefetch"].(map[string]any)["limit"] != float64(64) {
			t.Fatalf("global budget: %#v", pooled)
		}
		if pooled["limit"] != float64(16) || prefetch[1].(map[string]any)["limit"] != float64(27) || body["limit"] != float64(4) {
			t.Fatalf("independent cascade budgets: %#v", body)
		}
		for _, stage := range []map[string]any{pooled, pooled["prefetch"].(map[string]any), prefetch[1].(map[string]any)} {
			if stage["filter"].(map[string]any)["must_not"] == nil {
				t.Fatalf("context-only exclusion missing: %#v", stage)
			}
		}
		params := body["params"].(map[string]any)["quantization"].(map[string]any)
		if params["rescore"] != true || params["oversampling"] != float64(2) {
			t.Fatalf("rescore: %#v", params)
		}
		respond(w, map[string]any{"points": []any{map[string]any{"id": "stored", "score": 0.8, "payload": map[string]any{"id": "region-a", "kb_id": "kb-a", "doc_id": "doc-a"}}}})
	})
	threshold := 0.3
	q := Query{Using: VisionLateVector, Multi: [][]float64{{1, 0}}, DatasetIDs: []string{"kb-a"}, DocID: "doc-a", Limit: 4,
		PrefetchUsing: VisionDenseVector, PrefetchMulti: [][]float64{{0, 1}}, PrefetchTopN: 16, GlobalVector: []float64{0.5, 0.5}, GlobalPrefetchK: 64,
		SparsePrefetch: &Sparse{Indices: []uint32{3}, Values: []float64{0.9}}, SparsePrefetchTopN: 27, ScoreThreshold: &threshold, Rescore: true}
	hits, err := c.QueryVisionCascade(context.Background(), "ragflow_t_vision", q)
	if err != nil || calls != 1 || len(hits) != 1 {
		t.Fatalf("cascade %#v %v calls=%d", hits, err, calls)
	}
	if !reflect.DeepEqual([]any{hits[0].ID, hits[0].Score}, []any{"region-a", 0.8}) {
		t.Fatalf("cascade hit %#v", hits)
	}
}

func TestQueryRejectsForeignResultAndMalformedCascade(t *testing.T) {
	writes := 0
	c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		writes++
		respond(w, map[string]any{"points": []any{map[string]any{"id": "foreign", "score": 1, "payload": map[string]any{"id": "foreign", "kb_id": "kb-b"}}}})
	})
	if _, err := c.QueryPoints(context.Background(), "ragflow_t", Query{Using: DenseVector, Dense: []float64{1}, DatasetIDs: []string{"kb-a"}, Limit: 1}); !errors.Is(err, ErrScope) || writes != 1 {
		t.Fatalf("foreign query: %v calls=%d", err, writes)
	}
	if _, err := c.QueryVisionCascade(context.Background(), "ragflow_t_vision", Query{Using: VisionLateVector, Multi: [][]float64{{1}}, DatasetIDs: []string{"kb-a"}, Limit: 1, GlobalVector: []float64{1}}); !errors.Is(err, ErrUnsupported) || writes != 1 {
		t.Fatalf("malformed cascade: %v calls=%d", err, writes)
	}
}

func TestVisionCascadeDefaultGlobalBudgetAndDenseThreshold(t *testing.T) {
	for _, tc := range []struct {
		name string
		q    Query
	}{
		{"default global 512", Query{Using: VisionLateVector, Multi: [][]float64{{1}}, DatasetIDs: []string{"kb-a"}, Limit: 3, PrefetchUsing: VisionDenseVector, PrefetchMulti: [][]float64{{1}}, PrefetchTopN: 16, GlobalVector: []float64{1}}},
		{"dense stage threshold", Query{Using: VisionLateVector, Multi: [][]float64{{1}}, DatasetIDs: []string{"kb-a"}, Limit: 3, PrefetchDense: []float64{1}, PrefetchTopN: 14}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			calls := 0
			finalThreshold, prefetchThreshold := 0.3, 0.62
			if tc.name == "dense stage threshold" {
				tc.q.ScoreThreshold = &finalThreshold
				tc.q.PrefetchScoreThreshold = &prefetchThreshold
			}
			c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
				calls++
				body := decode(t, r)
				stage := body["prefetch"].([]any)[0].(map[string]any)
				if tc.name == "default global 512" {
					if stage["limit"] != float64(16) || stage["prefetch"].(map[string]any)["limit"] != float64(512) {
						t.Fatalf("global default: %#v", stage)
					}
				} else if stage["limit"] != float64(14) || stage["score_threshold"] != prefetchThreshold || body["score_threshold"] != finalThreshold {
					t.Fatalf("dense/final thresholds: %#v", body)
				}
				respond(w, map[string]any{"points": []any{}})
			})
			if _, err := c.QueryVisionCascade(context.Background(), "ragflow_t_vision", tc.q); err != nil || calls != 1 {
				t.Fatalf("cascade err=%v calls=%d", err, calls)
			}
		})
	}
}

func TestQueryRejectsBlankDatasetBeforeRequest(t *testing.T) {
	calls := 0
	c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) { calls++ })
	for _, ids := range [][]string{{""}, {"   "}, {"kb-a", ""}} {
		if _, err := c.QueryPoints(context.Background(), "ragflow_t", Query{Using: DenseVector, Dense: []float64{1}, DatasetIDs: ids, Limit: 1}); !errors.Is(err, ErrScope) {
			t.Fatalf("single query IDs=%q: %v", ids, err)
		}
		dense := Query{Using: DenseVector, Dense: []float64{1}, DatasetIDs: ids, Limit: 1}
		sparse := Query{Using: SparseVectorName, Sparse: &Sparse{}, DatasetIDs: ids}
		if _, err := c.QueryHybrid(context.Background(), "ragflow_t", dense, sparse); !errors.Is(err, ErrScope) {
			t.Fatalf("hybrid IDs=%q: %v", ids, err)
		}
		if _, err := c.QueryVisionCascade(context.Background(), "ragflow_t_vision", Query{Using: VisionLateVector, Multi: [][]float64{{1}}, DatasetIDs: ids, Limit: 1}); !errors.Is(err, ErrScope) {
			t.Fatalf("cascade IDs=%q: %v", ids, err)
		}
	}
	if calls != 0 {
		t.Fatalf("blank scope sent %d requests", calls)
	}
}

func assertEmptySparse(t *testing.T, raw any) {
	t.Helper()
	s, ok := raw.(map[string]any)
	if !ok || !reflect.DeepEqual(s["indices"], []any{}) || !reflect.DeepEqual(s["values"], []any{}) {
		t.Fatalf("empty sparse encoding: %#v", raw)
	}
}

func TestEmptySparseWireAndMalformedPairFailClosed(t *testing.T) {
	for _, name := range []string{"single", "hybrid", "cascade", "upsert", "vector update"} {
		t.Run(name, func(t *testing.T) {
			calls := 0
			c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
				calls++
				body := decode(t, r)
				switch name {
				case "single":
					assertEmptySparse(t, body["query"])
				case "hybrid":
					assertEmptySparse(t, body["prefetch"].([]any)[1].(map[string]any)["query"])
				case "cascade":
					assertEmptySparse(t, body["prefetch"].([]any)[0].(map[string]any)["query"])
				case "upsert":
					assertEmptySparse(t, body["points"].([]any)[0].(map[string]any)["vector"].(map[string]any)[SparseVectorName])
				case "vector update":
					if r.URL.Path == "/collections/ragflow_t/points" {
						respond(w, []any{map[string]any{"id": "99488333-91cb-54d5-85e8-751ef7f70f7d", "payload": map[string]any{"id": "chunk-alpha", "kb_id": "kb-a", "doc_id": "doc-a"}}})
						return
					}
					assertEmptySparse(t, body["points"].([]any)[0].(map[string]any)["vector"].(map[string]any)[SparseVectorName])
				}
				if name == "upsert" || name == "vector update" {
					respond(w, map[string]any{"operation_id": 1, "status": "completed"})
				} else {
					respond(w, map[string]any{"points": []any{}})
				}
			})
			ctx := context.Background()
			var err error
			switch name {
			case "single":
				_, err = c.QueryPoints(ctx, "ragflow_t", Query{Using: SparseVectorName, Sparse: &Sparse{}, DatasetIDs: []string{"kb-a"}, Limit: 1})
			case "hybrid":
				_, err = c.QueryHybrid(ctx, "ragflow_t", Query{Using: DenseVector, Dense: []float64{1}, DatasetIDs: []string{"kb-a"}, Limit: 1}, Query{Using: SparseVectorName, Sparse: &Sparse{}, DatasetIDs: []string{"kb-a"}})
			case "cascade":
				_, err = c.QueryVisionCascade(ctx, "ragflow_t_vision", Query{Using: VisionLateVector, Multi: [][]float64{{1}}, DatasetIDs: []string{"kb-a"}, Limit: 1, SparsePrefetch: &Sparse{}})
			case "upsert":
				err = c.UpsertPoints(ctx, "ragflow_t_vision", []Point{{ID: "chunk-alpha", DatasetID: "kb-a", DocID: "doc-a", Vectors: map[string]any{VisionDenseVector: [][]float64{{1}}, VisionLateVector: [][]float64{{1}}, SparseVectorName: Sparse{}}}})
			case "vector update":
				err = c.UpdateNamedVectors(ctx, "ragflow_t", []VectorUpdate{{Ref: ScopedID{ID: "chunk-alpha", Scope: Scope{DatasetID: "kb-a", DocID: "doc-a"}}, Vectors: map[string]any{SparseVectorName: Sparse{}}}})
			}
			wantCalls := 1
			if name == "vector update" {
				wantCalls = 2
			}
			if err != nil || calls != wantCalls {
				t.Fatalf("%s err=%v calls=%d", name, err, calls)
			}
		})
	}
	noRequest := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) { t.Fatalf("malformed sparse sent %s", r.URL) })
	bad := Sparse{Indices: []uint32{1}}
	if _, err := noRequest.QueryPoints(context.Background(), "ragflow_t", Query{Using: SparseVectorName, Sparse: &bad, DatasetIDs: []string{"kb-a"}, Limit: 1}); err == nil {
		t.Fatal("malformed query accepted")
	}
	if err := noRequest.UpdateNamedVectors(context.Background(), "ragflow_t", []VectorUpdate{{Ref: ScopedID{ID: "chunk-alpha", Scope: Scope{DatasetID: "kb-a", DocID: "doc-a"}}, Vectors: map[string]any{SparseVectorName: bad}}}); err == nil {
		t.Fatal("malformed vector update accepted")
	}
	if _, err := noRequest.QueryHybrid(context.Background(), "ragflow_t", Query{Using: DenseVector, Dense: []float64{1}, DatasetIDs: []string{"kb-a"}, Limit: 1}, Query{Using: SparseVectorName, Sparse: &bad, DatasetIDs: []string{"kb-a"}}); err == nil {
		t.Fatal("malformed hybrid accepted")
	}
	if _, err := noRequest.QueryVisionCascade(context.Background(), "ragflow_t_vision", Query{Using: VisionLateVector, Multi: [][]float64{{1}}, DatasetIDs: []string{"kb-a"}, Limit: 1, SparsePrefetch: &bad}); err == nil {
		t.Fatal("malformed cascade accepted")
	}
	if err := noRequest.UpsertPoints(context.Background(), "ragflow_t_vision", []Point{{ID: "chunk-alpha", DatasetID: "kb-a", DocID: "doc-a", Vectors: map[string]any{VisionDenseVector: [][]float64{{1}}, VisionLateVector: [][]float64{{1}}, SparseVectorName: bad}}}); err == nil {
		t.Fatal("malformed upsert accepted")
	}
}
