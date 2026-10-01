package qdrantcontract

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"net/http"
	"reflect"
	"strings"
	"testing"
)

func assertFloatTokens(t *testing.T, raw json.RawMessage, want any) {
	t.Helper()
	var got any
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.UseNumber()
	if err := decoder.Decode(&got); err != nil {
		t.Fatal(err)
	}
	var check func(any)
	check = func(value any) {
		t.Helper()
		switch v := value.(type) {
		case []any:
			for _, child := range v {
				check(child)
			}
		case json.Number:
			if !strings.ContainsAny(v.String(), ".eE") {
				t.Fatalf("dense value has integer JSON token %q in %s", v, raw)
			}
		default:
			t.Fatalf("unexpected dense JSON value %T in %s", v, raw)
		}
	}
	check(got)
	var numeric any
	if err := json.Unmarshal(raw, &numeric); err != nil || !reflect.DeepEqual(numeric, want) {
		t.Fatalf("dense JSON changed values: got=%v want=%v err=%v", numeric, want, err)
	}
}

// Shared by the offline recorder and live integration test, so the captured
// JSON is generated from precisely the same five synthetic point values.
func conformanceFixturePoints(dataset string) []Point {
	axis := []float64{1, 0, 0, 0, 0, 0, 0, 0}
	other := []float64{0, 1, 0, 0, 0, 0, 0, 0}
	makePoint := func(id, kb, doc string, vector []float64) Point {
		return Point{ID: id, DatasetID: kb, DocID: doc,
			Payload: map[string]any{"img_id": "image-" + id, "marker": "canonical"},
			Vectors: map[string]any{
				VisionDenseVector:  [][]float64{vector},
				VisionLateVector:   [][]float64{vector, vector},
				VisionGlobalVector: vector,
				SparseVectorName:   Sparse{Indices: []uint32{1}, Values: []float64{1}},
			}}
	}
	return []Point{
		makePoint("region-a1", dataset, "doc-a", axis),
		makePoint("region-a2", dataset, "doc-a", axis),
		makePoint("region-a3", dataset, "doc-a", axis),
		makePoint("region-b1", dataset, "doc-b", other),
		makePoint("region-foreign", dataset+"other", "doc-other", other),
	}
}

func TestConformanceUpsertWire(t *testing.T) {
	const collection = "ragflow_conformance_diagnostic_vision"
	var body []byte
	client := fixtureClient(t, func(w http.ResponseWriter, request *http.Request) {
		if request.Method != http.MethodPut || request.URL.Path != "/collections/"+collection+"/points" || request.URL.Query().Get("wait") != "true" {
			t.Errorf("unexpected request: %s %s", request.Method, request.URL)
			w.WriteHeader(http.StatusBadRequest)
			return
		}
		var err error
		body, err = io.ReadAll(io.LimitReader(request.Body, 16<<10))
		if err != nil {
			t.Errorf("read body: %v", err)
			w.WriteHeader(http.StatusBadRequest)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		_, _ = io.WriteString(w, `{"status":"ok","result":{"status":"completed"},"time":0}`)
	})
	if err := client.UpsertPoints(context.Background(), collection, conformanceFixturePoints("sampledataset")); err != nil {
		t.Fatal(err)
	}
	if len(body) == 0 || len(body) >= 16<<10 {
		t.Fatalf("unexpected wire body length %d", len(body))
	}
	var decoded struct {
		Points []struct {
			Vector map[string]json.RawMessage `json:"vector"`
		} `json:"points"`
	}
	if err := json.Unmarshal(body, &decoded); err != nil {
		t.Fatal(err)
	}
	if len(decoded.Points) != 5 {
		t.Fatalf("expected five points, got %d", len(decoded.Points))
	}
	for i, point := range decoded.Points {
		axis := []any{float64(1), float64(0), float64(0), float64(0), float64(0), float64(0), float64(0), float64(0)}
		if i >= 3 {
			axis[0], axis[1] = float64(0), float64(1)
		}
		assertFloatTokens(t, point.Vector[VisionDenseVector], []any{axis})
		assertFloatTokens(t, point.Vector[VisionLateVector], []any{axis, axis})
		assertFloatTokens(t, point.Vector[VisionGlobalVector], axis)
		var sparse struct {
			Indices []uint32  `json:"indices"`
			Values  []float64 `json:"values"`
		}
		if err := json.Unmarshal(point.Vector[SparseVectorName], &sparse); err != nil {
			t.Fatalf("point %d sparse wire: %v", i, err)
		}
		if !reflect.DeepEqual(sparse.Indices, []uint32{1}) || !reflect.DeepEqual(sparse.Values, []float64{1}) {
			t.Fatalf("point %d sparse wire: %+v", i, sparse)
		}
		seen := map[uint32]bool{}
		for _, index := range sparse.Indices {
			if seen[index] {
				t.Fatalf("point %d duplicates sparse index %d", i, index)
			}
			seen[index] = true
		}
		if len(point.Vector) != 4 {
			t.Fatalf("point %d has %d named vectors", i, len(point.Vector))
		}
	}
	t.Logf("exact synthetic five-point PUT body (%d bytes): %s", len(body), body)
}

func TestDenseWireAcrossUpdateAndQueries(t *testing.T) {
	ref := ScopedID{ID: "chunk-alpha", Scope: Scope{DatasetID: "kb-a", DocID: "doc-a"}}
	storageID, _ := StorageID(ref.ID)
	for _, tt := range []struct {
		name string
		call func(*Client) error
		want []string
	}{
		{"update", func(c *Client) error {
			return c.UpdateNamedVectors(context.Background(), "ragflow_t_vision", []VectorUpdate{{Ref: ref, Vectors: map[string]any{
				VisionGlobalVector: []float64{1, 0}, VisionLateVector: [][]float64{{1, 0}, {1, 0}},
			}}})
		}, []string{`"vision_global":[1.0,0.0]`, `"vision_late":[[1.0,0.0],[1.0,0.0]]`}},
		{"single dense", func(c *Client) error {
			_, err := c.QueryPoints(context.Background(), "ragflow_t_vision", Query{Using: VisionGlobalVector, Dense: []float64{1, 0}, DatasetIDs: []string{"kb-a"}, Limit: 1})
			return err
		}, []string{`"query":[1.0,0.0]`}},
		{"single multi", func(c *Client) error {
			_, err := c.QueryPoints(context.Background(), "ragflow_t_vision", Query{Using: VisionLateVector, Multi: [][]float64{{1, 0}, {1, 0}}, DatasetIDs: []string{"kb-a"}, Limit: 1})
			return err
		}, []string{`"query":[[1.0,0.0],[1.0,0.0]]`}},
		{"hybrid", func(c *Client) error {
			_, err := c.QueryHybrid(context.Background(), "ragflow_t", Query{Using: DenseVector, Dense: []float64{1, 0}, DatasetIDs: []string{"kb-a"}, Limit: 1}, Query{Using: SparseVectorName, Sparse: &Sparse{Indices: []uint32{1}, Values: []float64{1}}, DatasetIDs: []string{"kb-a"}})
			return err
		}, []string{`"query":[1.0,0.0]`, `"indices":[1]`}},
		{"cascade", func(c *Client) error {
			_, err := c.QueryVisionCascade(context.Background(), "ragflow_t_vision", Query{
				Using: VisionLateVector, Multi: [][]float64{{1, 0}, {1, 0}}, DatasetIDs: []string{"kb-a"}, Limit: 1,
				PrefetchUsing: VisionDenseVector, PrefetchMulti: [][]float64{{1, 0}, {1, 0}}, GlobalVector: []float64{1, 0},
			})
			return err
		}, []string{`"query":[[1.0,0.0],[1.0,0.0]]`, `"query":[1.0,0.0]`}},
	} {
		t.Run(tt.name, func(t *testing.T) {
			var body []byte
			c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
				if r.URL.Path == "/collections/ragflow_t_vision/points" && r.Method == http.MethodPost {
					respond(w, []any{map[string]any{"id": storageID, "payload": map[string]any{"id": ref.ID, "kb_id": "kb-a", "doc_id": "doc-a"}}})
					return
				}
				var err error
				body, err = io.ReadAll(r.Body)
				if err != nil {
					t.Fatal(err)
				}
				if r.Method == http.MethodPut {
					respond(w, map[string]any{"status": "completed"})
				} else {
					respond(w, map[string]any{"points": []any{}})
				}
			})
			if err := tt.call(c); err != nil {
				t.Fatal(err)
			}
			for _, fragment := range tt.want {
				if !bytes.Contains(body, []byte(fragment)) {
					t.Fatalf("wire body missing %s: %s", fragment, body)
				}
			}
		})
	}
}
