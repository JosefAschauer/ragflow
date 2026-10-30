package qdrant

import (
	"context"
	"errors"
	"net/http"
	"strings"
	"testing"
)

// F-SET-4 v2 §1, E6: one scroll with the fork's filter (kb_id, and
// available_int < 1 excluded, so a point without the flag is kept) and the
// id/doc_id projection, followed to the end in scroll order; each point's id
// is the payload id, else the storage id.
func TestScrollAvailableIDsFollowsTheForksFilterAndOrder(t *testing.T) {
	var scrolls []wireCall
	e, _ := newWireEngine(t, map[string]func(wireCall) any{
		"GET /collections/ragflow_t1/exists": exists(true),
		"POST /collections/ragflow_t1/points/scroll": func(c wireCall) any {
			scrolls = append(scrolls, c)
			if c.Body["offset"] == nil {
				return map[string]any{"points": []any{
					point(7, map[string]any{"id": "c1", "kb_id": "kb1", "doc_id": "docA", "available_int": 1}),
					point(3, map[string]any{"id": "c2", "kb_id": "kb1", "doc_id": "docA"}),
				}, "next_page_offset": 9}
			}
			return map[string]any{"points": []any{
				point("a7f3a2b0-1c2d-5e6f-8a9b-0c1d2e3f4a5b", map[string]any{"kb_id": "kb1", "doc_id": "docB"}),
			}, "next_page_offset": nil}
		},
	})
	ids, err := e.ScrollAvailableIDs(context.Background(), textCollection, "kb1")
	if err != nil {
		t.Fatal(err)
	}
	assertJSON(t, "ids", ids, []any{"c1", "c2", "a7f3a2b0-1c2d-5e6f-8a9b-0c1d2e3f4a5b"})
	if len(scrolls) != 2 || scrolls[1].Body["offset"] != float64(9) {
		t.Fatalf("cursor not followed: %d scrolls", len(scrolls))
	}
	for _, s := range scrolls {
		assertJSON(t, "filter", s.Body["filter"], map[string]any{"must": []any{kbCond("kb1"),
			map[string]any{"must_not": []any{map[string]any{"key": "available_int", "range": map[string]any{"lt": 1}}}}}})
		assertJSON(t, "projection", s.Body["with_payload"], []string{"id", "kb_id", "doc_id"})
		if s.Body["with_vector"] != false || s.Body["limit"] != float64(scrollBatchSize) {
			t.Fatalf("scroll body %v", s.Body)
		}
	}
}

// E5: a missing collection is the sampler's not_found branch (no ids, no
// error, no scroll).
func TestScrollAvailableIDsMissingCollectionIsEmpty(t *testing.T) {
	e, f := newWireEngine(t, map[string]func(wireCall) any{"GET /collections/ragflow_t1/exists": exists(false)})
	ids, err := e.ScrollAvailableIDs(context.Background(), textCollection, "kb1")
	if err != nil || ids != nil || len(f.calls) != 1 {
		t.Fatalf("missing collection: ids %v err %v calls %v", ids, err, f.routesCalled())
	}
}

// X1 (engine half): a store error other than the absent collection, and a
// duplicate storage id in the scroll (the fork keeps the point; recorded),
// fail the read; a blank dataset or a non-text collection never reaches HTTP.
func TestScrollAvailableIDsFailures(t *testing.T) {
	failing := NewDocEngine(fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		if strings.HasSuffix(r.URL.Path, "/exists") {
			respond(w, map[string]any{"exists": true})
			return
		}
		w.WriteHeader(http.StatusServiceUnavailable)
	}), nil)
	if _, err := failing.ScrollAvailableIDs(context.Background(), textCollection, "kb1"); err == nil {
		t.Fatal("a failed scroll was swallowed")
	}
	dup := map[string]any{"id": "c1", "kb_id": "kb1", "doc_id": "docA"}
	e, _ := newWireEngine(t, map[string]func(wireCall) any{
		"GET /collections/ragflow_t1/exists": exists(true),
		"POST /collections/ragflow_t1/points/scroll": func(wireCall) any {
			return map[string]any{"points": []any{point(1, dup), point(1, dup)}, "next_page_offset": nil}
		},
	})
	if _, err := e.ScrollAvailableIDs(context.Background(), textCollection, "kb1"); err == nil || !strings.Contains(err.Error(), "duplicate") {
		t.Fatalf("duplicate storage id: %v", err)
	}
	e, f := newWireEngine(t, nil)
	if _, err := e.ScrollAvailableIDs(context.Background(), textCollection, " "); !errors.Is(err, ErrScope) {
		t.Fatalf("blank dataset: %v", err)
	}
	if _, err := e.ScrollAvailableIDs(context.Background(), "ragflow_t1_kb1_vision", "kb1"); !errors.Is(err, ErrUnsupported) {
		t.Fatalf("vision collection: %v", err)
	}
	if len(f.calls) != 0 {
		t.Fatalf("refusal reached HTTP: %v", f.routesCalled())
	}
}
