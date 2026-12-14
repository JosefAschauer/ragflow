package engine

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"

	"ragflow/internal/engine/qdrant"
	"ragflow/internal/engine/types"
	"ragflow/internal/forkmode/forkmodetest"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

// RC-736: the router's named reads of a fork dataset (U1 chunk list).

// scriptedQdrant is a fake Qdrant that answers per route and records every
// request. A route is "METHOD /path-suffix" matched by suffix; the answer is
// the HTTP status and the "result" of the envelope. An unscripted request
// answers 404.
type scriptedQdrant struct {
	mu     sync.Mutex
	log    []string
	routes map[string]scriptedAnswer
}

type scriptedAnswer struct {
	status int
	result any
}

func (s *scriptedQdrant) recorded() []string {
	s.mu.Lock()
	defer s.mu.Unlock()
	return append([]string(nil), s.log...)
}

// count is the number of recorded requests that end with the route.
func (s *scriptedQdrant) count(route string) int {
	n := 0
	for _, call := range s.recorded() {
		if strings.HasSuffix(call, route) || call == route {
			n++
		}
	}
	return n
}

func newScriptedQdrant(t *testing.T, routes map[string]scriptedAnswer) (*qdrant.DocEngine, *scriptedQdrant) {
	t.Helper()
	s := &scriptedQdrant{routes: routes}
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		s.mu.Lock()
		call := r.Method + " " + r.URL.Path
		s.log = append(s.log, call)
		s.mu.Unlock()
		answer := scriptedAnswer{status: http.StatusNotFound}
		for route, a := range s.routes {
			if strings.HasSuffix(call, route) {
				answer = a
			}
		}
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(answer.status)
		_ = json.NewEncoder(w).Encode(map[string]any{"status": "ok", "result": answer.result})
	}))
	t.Cleanup(srv.Close)
	client, err := qdrant.NewClient(srv.URL, srv.Client())
	if err != nil {
		t.Fatal(err)
	}
	return qdrant.NewDocEngine(client, func(context.Context, string) error { return nil }), s
}

// scriptedRouter is the router over a scripted Qdrant and routerDB.
func scriptedRouter(t *testing.T, routes map[string]scriptedAnswer) (*forkQdrantRouter, *scriptedQdrant, *gorm.DB) {
	t.Helper()
	forkmodetest.On(t)
	db := routerDB(t)
	bounded, server := newScriptedQdrant(t, routes)
	r := newForkQdrantRouter(bounded, &fakeChunkStore{})
	r.db = func() *gorm.DB { return db }
	return r, server, db
}

// brokenDB is a database without the fork-profile table: the predicate read
// fails.
func brokenDB(t *testing.T) *gorm.DB {
	t.Helper()
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	return db
}

func listQ(dataset string) types.DocumentChunkList {
	return types.DocumentChunkList{IndexName: routerIndex, DatasetID: dataset, DocID: "d1", Limit: 10, Fields: []string{"id"}}
}

var existsAndScrollFails = map[string]scriptedAnswer{
	"/exists":        {http.StatusOK, map[string]any{"exists": true}},
	"/points/scroll": {http.StatusInternalServerError, nil},
}

// L14r: an upstream dataset is not served by the named reads, and neither
// Qdrant nor the upstream store is asked.
func TestRC736L14r_UpstreamDatasetIsNotServed(t *testing.T) {
	forkmodetest.On(t)
	f := newRouterFixture(t)
	t.Run("list", func(t *testing.T) {
		result, served, err := f.router.ListDocumentChunks(t.Context(), listQ(routerUp))
		if err != nil || served || result != nil {
			t.Fatalf("ListDocumentChunks = %v, %v, %v; want nil, false, nil", result, served, err)
		}
	})
	if calls := f.server.recorded(); len(calls) != 0 {
		t.Errorf("Qdrant got %v", calls)
	}
	if calls := f.store.recorded(); len(calls) != 0 {
		t.Errorf("upstream store got %v", calls)
	}
}

// X1a: a profile read error is the call's error: not served=false with a nil
// error, and nothing is scrolled.
func TestRC736X1a_ListProfileErrorIsReturned(t *testing.T) {
	r, server, _ := scriptedRouter(t, nil)
	r.db = func() *gorm.DB { return brokenDB(t) }
	result, served, err := r.ListDocumentChunks(t.Context(), listQ(routerFork))
	if err == nil {
		t.Fatalf("ListDocumentChunks = %v, %v, nil; want the profile error", result, served)
	}
	if calls := server.recorded(); len(calls) != 0 {
		t.Errorf("Qdrant got %v", calls)
	}
}

// X2: a scroll error is the call's error, never served=false or an empty list.
func TestRC736X2_ListScrollErrorIsReturned(t *testing.T) {
	r, server, _ := scriptedRouter(t, existsAndScrollFails)
	result, served, err := r.ListDocumentChunks(t.Context(), listQ(routerFork))
	if err == nil || result != nil || !served {
		t.Fatalf("ListDocumentChunks = %v, %v, %v; want nil, true, the scroll error", result, served, err)
	}
	var status *qdrant.StatusError
	if !errors.As(err, &status) || status.Status != http.StatusInternalServerError {
		t.Errorf("error %v; want the 500 status error", err)
	}
	if n := server.count("/points/scroll"); n != 1 {
		t.Errorf("scrolled %d times; want 1", n)
	}
}
