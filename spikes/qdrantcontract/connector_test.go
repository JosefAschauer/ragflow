package qdrantcontract

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"reflect"
	"testing"
)

func fixtureClient(t *testing.T, handler http.HandlerFunc) *Client {
	t.Helper()
	httpClient := &http.Client{Transport: roundTripFunc(func(r *http.Request) (*http.Response, error) {
		w := httptest.NewRecorder()
		handler(w, r)
		return w.Result(), nil
	})}
	c, err := NewClient("http://qdrant.test", httpClient)
	if err != nil {
		t.Fatal(err)
	}
	return c
}

type roundTripFunc func(*http.Request) (*http.Response, error)

func (f roundTripFunc) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }
func decode(t *testing.T, r *http.Request) map[string]any {
	t.Helper()
	var v map[string]any
	if err := json.NewDecoder(r.Body).Decode(&v); err != nil {
		t.Fatal(err)
	}
	return v
}
func respond(w http.ResponseWriter, result any) {
	_ = json.NewEncoder(w).Encode(map[string]any{"status": "ok", "result": result})
}

func TestStorageIDMatchesPythonUUIDv5(t *testing.T) {
	// Fixtures from Python QdrantConnection._to_qdrant_point_id, whose
	// UUID(external_id) accepts 32-hex, braces and lowercase urn:uuid:.
	for _, tc := range []struct{ input, want string }{
		{"chunk-alpha", "99488333-91cb-54d5-85e8-751ef7f70f7d"},
		{"0123456789abcdef0123456789abcdef", "0123456789abcdef0123456789abcdef"},
		{"01234567-89AB-CDEF-0123-456789ABCDEF", "01234567-89AB-CDEF-0123-456789ABCDEF"},
		{"{01234567-89ab-cdef-0123-456789abcdef}", "{01234567-89ab-cdef-0123-456789abcdef}"},
		{"urn:uuid:01234567-89ab-cdef-0123-456789abcdef", "urn:uuid:01234567-89ab-cdef-0123-456789abcdef"},
		{"URN:UUID:01234567-89ab-cdef-0123-456789abcdef", "f9925cc0-ddf2-5825-8522-e9907f092ce0"},
		{"", "a0fb60c3-5eae-581d-a90c-5f3e558ef414"},
		{" ", "a0fb60c3-5eae-581d-a90c-5f3e558ef414"},
	} {
		got, err := StorageID(tc.input)
		if err != nil || got != tc.want {
			t.Fatalf("%q: got %v, want %q, err %v", tc.input, got, tc.want, err)
		}
	}
	if got, err := StorageID(42); err != nil || got != 42 {
		t.Fatalf("integer ID: %v %v", got, err)
	}
	if _, err := StorageID(-1); err == nil {
		t.Fatal("negative ID accepted")
	}
	for _, bad := range []any{true, 3.14, map[string]any{"bad": true}} {
		if _, err := StorageID(bad); err == nil {
			t.Fatalf("accepted ID %T", bad)
		}
	}
}

func TestCreateVisionCollectionWire(t *testing.T) {
	calls := 0
	c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		calls++
		if calls == 1 {
			if r.Method != "GET" || r.URL.Path != "/collections/ragflow_t_vision/exists" {
				t.Fatalf("exists path: %s %s", r.Method, r.URL)
			}
			respond(w, map[string]any{"exists": false})
			return
		}
		if r.Method != "PUT" || r.URL.Path != "/collections/ragflow_t_vision" {
			t.Fatalf("create path: %s %s", r.Method, r.URL)
		}
		body := decode(t, r)
		vectors := body["vectors"].(map[string]any)
		late := vectors[VisionLateVector].(map[string]any)
		if late["size"] != float64(128) || late["multivector_config"].(map[string]any)["comparator"] != "max_sim" || late["hnsw_config"].(map[string]any)["m"] != float64(0) {
			t.Fatalf("late schema: %#v", late)
		}
		if late["quantization_config"].(map[string]any)["scalar"].(map[string]any)["type"] != "int8" || late["on_disk"] != true {
			t.Fatalf("quantization: %#v", late)
		}
		if vectors[VisionGlobalVector].(map[string]any)["hnsw_config"].(map[string]any)["m"] != float64(16) {
			t.Fatal("global HNSW missing")
		}
		if body["sparse_vectors"].(map[string]any)[SparseVectorName].(map[string]any)["modifier"] != "idf" {
			t.Fatal("sparse IDF missing")
		}
		respond(w, true)
	})
	if err := c.CreateVisionCollection(context.Background(), "ragflow_t_vision", VisionSchema{DenseSize: 256, LateSize: 128, GlobalSize: 512, Quantization: "int8"}); err != nil {
		t.Fatal(err)
	}
	if calls != 2 {
		t.Fatalf("calls=%d", calls)
	}
}

func TestUpsertPreservesExternalIDAndNamedVectors(t *testing.T) {
	id, _ := StorageID("region-1")
	c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		if r.Method != "PUT" || r.URL.Path != "/collections/ragflow_t_vision/points" || r.URL.Query().Get("wait") != "true" {
			t.Fatalf("path: %s %s", r.Method, r.URL)
		}
		point := decode(t, r)["points"].([]any)[0].(map[string]any)
		if point["id"] != id {
			t.Fatalf("storage ID: %v", point["id"])
		}
		payload := point["payload"].(map[string]any)
		if payload["id"] != "region-1" || payload["kb_id"] != "kb-a" || payload["doc_id"] != "doc-a" {
			t.Fatalf("payload: %#v", payload)
		}
		vectors := point["vector"].(map[string]any)
		for _, name := range []string{VisionDenseVector, VisionLateVector, SparseVectorName, VisionGlobalVector} {
			if vectors[name] == nil {
				t.Fatalf("missing vector %s", name)
			}
		}
		respond(w, map[string]any{"operation_id": 1, "status": "completed"})
	})
	p := Point{ID: "region-1", DatasetID: "kb-a", DocID: "doc-a", Payload: map[string]any{"img_id": "img-a"}, Vectors: map[string]any{VisionDenseVector: [][]float64{{1, 0}}, VisionLateVector: [][]float64{{0, 1}}, VisionGlobalVector: []float64{1, 0}, SparseVectorName: Sparse{Indices: []uint32{}, Values: []float64{}}}}
	if err := c.UpsertPoint(context.Background(), "ragflow_t_vision", p); err != nil {
		t.Fatal(err)
	}
}

func TestScopedPayloadMutation(t *testing.T) {
	reads, writes := 0, 0
	id, _ := StorageID("region-1")
	c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/collections/ragflow_t_vision/points":
			reads++
			body := decode(t, r)
			if !reflect.DeepEqual(body["ids"], []any{id}) || body["with_vector"] != false {
				t.Fatalf("retrieve: %#v", body)
			}
			respond(w, []any{map[string]any{"id": id, "payload": map[string]any{"id": "region-1", "kb_id": "kb-a", "doc_id": "doc-a", "artifact_label": "old"}}})
		case "/collections/ragflow_t_vision/points/payload":
			writes++
			if r.URL.Query().Get("wait") != "true" {
				t.Fatal("nonblocking write")
			}
			body := decode(t, r)
			assertMutationScope(t, body, id)
			if body["payload"].(map[string]any)["artifact_label"] != "new" {
				t.Fatalf("patch: %#v", body)
			}
			respond(w, map[string]any{"status": "completed"})
		case "/collections/ragflow_t_vision/points/payload/delete":
			writes++
			body := decode(t, r)
			assertMutationScope(t, body, id)
			if !reflect.DeepEqual(body["keys"], []any{"artifact_label"}) {
				t.Fatalf("delete: %#v", body)
			}
			respond(w, map[string]any{"status": "completed"})
		default:
			t.Fatalf("unexpected path %s", r.URL)
		}
	})
	prior, err := c.SetPayloadFields(context.Background(), "ragflow_t_vision", "kb-a", "doc-a", "region-1", map[string]any{"artifact_label": "new", "artifact_relation": "caption"})
	if err != nil {
		t.Fatal(err)
	}
	if prior.Present["artifact_label"] != "old" || !reflect.DeepEqual(prior.Missing, []string{"artifact_relation"}) {
		t.Fatalf("prior: %#v", prior)
	}
	if err := c.DeletePayloadFields(context.Background(), "ragflow_t_vision", "kb-a", "doc-a", "region-1", []string{"artifact_label"}); err != nil {
		t.Fatal(err)
	}
	if reads != 2 || writes != 2 {
		t.Fatalf("reads=%d writes=%d", reads, writes)
	}
	if _, err := c.SetPayloadFields(context.Background(), "ragflow_t_vision", "kb-a", "doc-a", "region-1", map[string]any{"doc_id": "evil"}); !errors.Is(err, ErrUnsafeField) {
		t.Fatalf("unsafe mutation: %v", err)
	}
	if reads != 2 || writes != 2 {
		t.Fatal("unsafe mutation made request")
	}
}

func assertMutationScope(t *testing.T, body map[string]any, id any) {
	t.Helper()
	if body["points"] != nil {
		t.Fatal("unscoped point selector")
	}
	must := body["filter"].(map[string]any)["must"].([]any)
	if !reflect.DeepEqual(must[0].(map[string]any)["has_id"], []any{id}) || must[1].(map[string]any)["match"].(map[string]any)["value"] != "kb-a" || must[2].(map[string]any)["match"].(map[string]any)["value"] != "doc-a" {
		t.Fatalf("mutation scope: %#v", body)
	}
}

func TestCrossScopeRefusesMutation(t *testing.T) {
	writes := 0
	c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/collections/ragflow_t_vision/points" {
			writes++
			t.Fatalf("write attempted: %s", r.URL)
		}
		respond(w, []any{map[string]any{"id": "storage", "payload": map[string]any{"id": "region-1", "kb_id": "kb-b", "doc_id": "doc-a"}}})
	})
	_, err := c.SetPayloadFields(context.Background(), "ragflow_t_vision", "kb-a", "doc-a", "region-1", map[string]any{"artifact_label": "new"})
	if !errors.Is(err, ErrScope) || writes != 0 {
		t.Fatalf("scope result %v writes=%d", err, writes)
	}
}

func TestIntegerPointRoundTripAndLexicalFence(t *testing.T) {
	requests := 0
	c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		requests++
		if r.URL.Path != "/collections/ragflow_t/points" {
			t.Fatalf("unexpected path %s", r.URL)
		}
		body := decode(t, r)
		if !reflect.DeepEqual(body["ids"], []any{float64(42)}) {
			t.Fatalf("numeric ID changed: %#v", body)
		}
		respond(w, []any{map[string]any{"id": 42, "payload": map[string]any{"id": 42, "kb_id": "kb-a", "doc_id": "doc-a"}}})
	})
	p, err := c.GetPoint(context.Background(), "ragflow_t", "kb-a", "doc-a", 42, nil)
	if err != nil || p == nil || requests != 1 {
		t.Fatalf("integer get: %v %#v requests=%d", err, p, requests)
	}
	err = c.UpsertPoint(context.Background(), "ragflow_t", Point{ID: "chunk", DatasetID: "kb-a", DocID: "doc-a", Vectors: map[string]any{DenseVector: []float64{1}, SparseVectorName: Sparse{}}})
	if !errors.Is(err, ErrUnsupported) || requests != 1 {
		t.Fatalf("lexical gap: %v requests=%d", err, requests)
	}
}

func TestWriteResponseMustComplete(t *testing.T) {
	c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		respond(w, map[string]any{"status": "acknowledged", "operation_id": 7})
	})
	p := Point{ID: "region", DatasetID: "kb-a", DocID: "doc-a", Vectors: map[string]any{VisionDenseVector: [][]float64{{1}}, VisionLateVector: [][]float64{{1}}, SparseVectorName: Sparse{}}}
	if err := c.UpsertPoint(context.Background(), "ragflow_t_vision", p); err == nil {
		t.Fatal("acknowledged write accepted as completed")
	}
}

func TestQueryUsesNamedVectorAndScope(t *testing.T) {
	c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		if r.Method != "POST" || r.URL.Path != "/collections/ragflow_t_vision/points/query" {
			t.Fatalf("path: %s %s", r.Method, r.URL)
		}
		body := decode(t, r)
		if body["using"] != VisionLateVector {
			t.Fatalf("using: %#v", body)
		}
		filter := body["filter"].(map[string]any)
		if filter["must"].([]any)[0].(map[string]any)["key"] != "kb_id" || filter["must_not"].([]any)[0].(map[string]any)["key"] != "vision_context_only_b" {
			t.Fatalf("filter: %#v", filter)
		}
		respond(w, map[string]any{"points": []any{map[string]any{"id": "storage", "score": 0.9, "payload": map[string]any{"id": "region-1", "kb_id": "kb-a", "doc_id": "doc-a"}}}})
	})
	hits, err := c.QueryPoints(context.Background(), "ragflow_t_vision", Query{Using: VisionLateVector, Multi: [][]float64{{1, 0}, {0, 1}}, DatasetIDs: []string{"kb-a"}, DocID: "doc-a", Limit: 3})
	if err != nil {
		t.Fatal(err)
	}
	if len(hits) != 1 || hits[0].ID != "region-1" {
		t.Fatalf("hits: %#v", hits)
	}
}

func TestDenseAndSparseQueryWire(t *testing.T) {
	for _, tc := range []struct {
		name       string
		query      Query
		collection string
	}{
		{name: "dense", query: Query{Using: DenseVector, Dense: []float64{0.2, 0.8}, DatasetIDs: []string{"kb-a"}, Limit: 2}, collection: "ragflow_t"},
		{name: "sparse", query: Query{Using: SparseVectorName, Sparse: &Sparse{Indices: []uint32{3, 9}, Values: []float64{0.4, 0.6}}, DatasetIDs: []string{"kb-a"}, Limit: 2}, collection: "ragflow_t"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			calls := 0
			c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
				calls++
				body := decode(t, r)
				if body["using"] != tc.query.Using || body["limit"] != float64(2) {
					t.Fatalf("query: %#v", body)
				}
				if tc.name == "sparse" {
					v := body["query"].(map[string]any)
					if !reflect.DeepEqual(v["indices"], []any{float64(3), float64(9)}) {
						t.Fatalf("sparse indices: %#v", v)
					}
				}
				respond(w, map[string]any{"points": []any{map[string]any{"id": "stored", "score": 0.5, "payload": map[string]any{"id": "chunk-a", "kb_id": "kb-a"}}}})
			})
			hits, err := c.QueryPoints(context.Background(), tc.collection, tc.query)
			if err != nil || calls != 1 || len(hits) != 1 || hits[0].ID != "chunk-a" {
				t.Fatalf("result: %#v %v calls=%d", hits, err, calls)
			}
		})
	}
}

func TestUnsupportedFailsClosed(t *testing.T) {
	c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		t.Fatalf("unsupported operation sent request: %s", r.URL)
	})
	if _, err := c.QueryVisionCascade(context.Background(), "c", Query{}); !errors.Is(err, ErrUnsupported) {
		t.Fatalf("cascade: %v", err)
	}
	if err := c.CreateTextCollection(context.Background(), "c", "kb", 3); !errors.Is(err, ErrUnsupported) {
		t.Fatalf("text create: %v", err)
	}
}
