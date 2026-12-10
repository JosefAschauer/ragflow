package engine

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"ragflow/internal/engine/qdrant"
	"ragflow/internal/engine/types"
	"ragflow/internal/forkmode/forkmodetest"

	"gorm.io/gorm"
)

// RC-619: VisitChunkGroups adds the scoped kb_id to the caller's doc_id filter
// before it pages Search. On a fork dataset the router hands that request to
// the bounded engine, which serves it as the plain doc_id read.
func TestRouterForkDatasetServesChunkGroupFallback(t *testing.T) {
	forkmodetest.On(t)
	var scrolls []string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		raw, _ := io.ReadAll(r.Body)
		var result any
		switch {
		case r.Method == http.MethodGet && r.URL.Path == "/collections/"+routerIndex+"/exists":
			result = map[string]any{"exists": true}
		case r.Method == http.MethodPost && r.URL.Path == "/collections/"+routerIndex+"/points/scroll":
			scrolls = append(scrolls, string(raw))
			result = map[string]any{"points": []any{}, "next_page_offset": nil}
		default:
			t.Errorf("unexpected Qdrant request %s %s", r.Method, r.URL.Path)
			w.WriteHeader(http.StatusInternalServerError)
			return
		}
		_ = json.NewEncoder(w).Encode(map[string]any{"status": "ok", "result": result})
	}))
	t.Cleanup(srv.Close)
	client, err := qdrant.NewClient(srv.URL, srv.Client())
	if err != nil {
		t.Fatal(err)
	}
	store := &fakeChunkStore{}
	router := newForkQdrantRouter(qdrant.NewDocEngine(client, func(context.Context, string) error { return nil }), store)
	db := routerDB(t)
	router.db = func() *gorm.DB { return db }

	fields := []string{"compile_kwd", "compilation_template_kind_kwd", "type_kwd"}
	err = VisitChunkGroups(t.Context(), router, types.ChunkGroupRequest{
		IndexName:          routerIndex,
		DatasetID:          routerFork,
		Fields:             fields,
		ScalarFields:       fields,
		Filter:             map[string]any{"doc_id": []string{"d1"}},
		RequireAnyField:    []string{"compile_kwd", "compilation_template_kind_kwd"},
		IncludeUnavailable: true,
	}, 0, func(types.ChunkGroup) error { return nil })
	if err != nil {
		t.Fatalf("VisitChunkGroups(fork) = %v; want nil", err)
	}
	if calls := store.recorded(); len(calls) != 0 {
		t.Errorf("upstream store called: %v", calls)
	}
	if len(scrolls) != 1 || !strings.Contains(scrolls[0], `"key":"doc_id"`) {
		t.Errorf("bounded scrolls = %v; want one doc_id scroll", scrolls)
	}
}
