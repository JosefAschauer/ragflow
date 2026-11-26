package qdrant

import (
	"context"
	"net/http"
	"reflect"
	"testing"
)

// TestVisionCollectionStateWire pins the strict state read of the update
// route's stage step (RC-247): exists, then the collection info (the global
// vector by name), then an exact count of the whole collection (no filter);
// every failing read is an error, never an absent or empty collection.
func TestVisionCollectionStateWire(t *testing.T) {
	const collection = "ragflow_t_kb_vision"
	info := func(global bool) map[string]any {
		vectors := map[string]any{VisionDenseVector: map[string]any{"size": 8}, VisionLateVector: map[string]any{"size": 8}}
		if global {
			vectors[VisionGlobalVector] = map[string]any{"size": 8}
		}
		return map[string]any{"config": map[string]any{"params": map[string]any{"vectors": vectors}}}
	}
	type answer struct {
		status int
		result any
	}
	for name, c := range map[string]struct {
		exists, info, count answer
		calls               []string
		wantExists, global  bool
		points              int
		fails               bool
	}{
		"absent": {exists: answer{200, map[string]any{"exists": false}},
			calls: []string{"GET /exists"}},
		"with the global vector": {exists: answer{200, map[string]any{"exists": true}}, info: answer{200, info(true)},
			count: answer{200, map[string]any{"count": 5}}, calls: []string{"GET /exists", "GET ", "POST /points/count"},
			wantExists: true, global: true, points: 5},
		"without it, empty": {exists: answer{200, map[string]any{"exists": true}}, info: answer{200, info(false)},
			count: answer{200, map[string]any{"count": 0}}, calls: []string{"GET /exists", "GET ", "POST /points/count"},
			wantExists: true},
		"exists fails": {exists: answer{500, nil}, calls: []string{"GET /exists"}, fails: true},
		"info 404 after exists": {exists: answer{200, map[string]any{"exists": true}}, info: answer{404, nil},
			calls: []string{"GET /exists", "GET "}, fails: true},
		"count fails": {exists: answer{200, map[string]any{"exists": true}}, info: answer{200, info(false)},
			count: answer{500, nil}, calls: []string{"GET /exists", "GET ", "POST /points/count"}, fails: true},
		"count without a count": {exists: answer{200, map[string]any{"exists": true}}, info: answer{200, info(false)},
			count: answer{200, map[string]any{}}, calls: []string{"GET /exists", "GET ", "POST /points/count"}, fails: true},
		"exists answer without the flag": {exists: answer{200, map[string]any{}}, calls: []string{"GET /exists"}, fails: true},
		"info without named vectors": {exists: answer{200, map[string]any{"exists": true}}, info: answer{200, map[string]any{}},
			calls: []string{"GET /exists", "GET "}, fails: true},
	} {
		t.Run(name, func(t *testing.T) {
			var calls []string
			client := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
				suffix := r.URL.Path[len("/collections/"+collection):]
				calls = append(calls, r.Method+" "+suffix)
				var a answer
				switch r.Method + " " + suffix {
				case "GET /exists":
					a = c.exists
				case "GET ":
					a = c.info
				case "POST /points/count":
					if body := decode(t, r); !reflect.DeepEqual(body, map[string]any{"exact": true}) {
						t.Fatalf("count body = %v; want an exact count of the whole collection", body)
					}
					a = c.count
				default:
					t.Fatalf("unexpected %s %s", r.Method, r.URL.Path)
				}
				if a.status != http.StatusOK {
					w.WriteHeader(a.status)
					_, _ = w.Write([]byte(`{"status":{"error":"x"}}`))
					return
				}
				respond(w, a.result)
			})
			exists, global, points, err := client.VisionCollectionState(context.Background(), collection)
			if !reflect.DeepEqual(calls, c.calls) {
				t.Fatalf("calls = %q, want %q", calls, c.calls)
			}
			if c.fails {
				if err == nil {
					t.Fatalf("a failing read answered %v %v %d", exists, global, points)
				}
				return
			}
			if err != nil || exists != c.wantExists || global != c.global || points != c.points {
				t.Fatalf("state = %v %v %d %v; want %v %v %d", exists, global, points, err, c.wantExists, c.global, c.points)
			}
		})
	}
	client := fixtureClient(t, func(http.ResponseWriter, *http.Request) { t.Fatal("a non-vision name reached Qdrant") })
	if _, _, _, err := client.VisionCollectionState(context.Background(), "ragflow_t_kb"); err == nil {
		t.Fatal("a non-vision collection was read")
	}
}
