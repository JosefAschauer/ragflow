package engine

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"sync"
	"testing"

	"ragflow/internal/engine/qdrant"
	"ragflow/internal/engine/types"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

// RC-736: the router's named reads of a fork dataset (U1 chunk list, U2 image
// owner, U3 dataset graph).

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
	t.Run("image", func(t *testing.T) {
		q := imageQ("d1")
		q.DatasetID = routerUp
		owner, served, err := f.router.FindDocumentImageOwner(t.Context(), q)
		if owner != "" || served || err != nil {
			t.Fatalf("FindDocumentImageOwner = %q, %v, %v; want none, false, nil", owner, served, err)
		}
	})
	t.Run("graph", func(t *testing.T) {
		result, served, err := f.router.DatasetGraph(t.Context(), graphQ(routerUp))
		if result != nil || served || err != nil {
			t.Fatalf("DatasetGraph = %v, %v, %v; want nil, false, nil", result, served, err)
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

// imageDataset has no "-", so the bucket of "<dataset>-<object>" is the
// dataset, as a real dataset id (32 hex) is.
const imageDataset = "kbfork"

// imageDB holds the fork dataset imageDataset with its profile, its
// knowledgebase row (vision generation 1 when withKB) and the document and
// task tables the generation reads need.
func imageDB(t *testing.T, withKB bool) *gorm.DB {
	t.Helper()
	db, err := gorm.Open(sqlite.Open("file:"+url.QueryEscape(t.Name())+"?mode=memory&cache=shared"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	sqlDB, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = sqlDB.Close() })
	if err := db.AutoMigrate(&entity.ForkDatasetProfile{}, &entity.Knowledgebase{}, &entity.Document{}, &entity.Task{}); err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: imageDataset, Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	if withKB {
		if err := db.Create(&entity.Knowledgebase{ID: imageDataset, TenantID: "t1", Name: imageDataset, EmbdID: "e", VisionGeneration: 1,
			Status: strPtr(string(entity.StatusValid))}).Error; err != nil {
			t.Fatal(err)
		}
		// The document's ledger names generation 0: the image routes read 1 and 0.
		if err := db.Create(&entity.Document{ID: "d1", KbID: imageDataset, ParserConfig: entity.JSONMap{}}).Error; err != nil {
			t.Fatal(err)
		}
		if err := db.Create(&entity.Task{ID: "ledger", DocID: "d1", VisionGeneration: 0}).Error; err != nil {
			t.Fatal(err)
		}
	}
	return db
}

func imageRouter(t *testing.T, routes map[string]scriptedAnswer, withKB bool) (*forkQdrantRouter, *scriptedQdrant) {
	t.Helper()
	forkmodetest.On(t)
	db := imageDB(t, withKB)
	bounded, server := newScriptedQdrant(t, routes)
	r := newForkQdrantRouter(bounded, &fakeChunkStore{})
	r.db = func() *gorm.DB { return db }
	return r, server
}

func imageQ(docID string) types.DocumentImageOwner {
	return types.DocumentImageOwner{IndexName: routerIndex, DatasetID: imageDataset, ImageID: imageDataset + "-img", DocID: docID}
}

var allExistEmptyScroll = map[string]scriptedAnswer{
	"/exists":        {http.StatusOK, map[string]any{"exists": true}},
	"/points/scroll": {http.StatusOK, map[string]any{"points": []any{}, "next_page_offset": nil}},
}

// X1b: a profile read error is the image read's error, and nothing is scrolled.
func TestRC736X1b_ImageProfileErrorIsReturned(t *testing.T) {
	r, server := imageRouter(t, allExistEmptyScroll, true)
	r.db = func() *gorm.DB { return brokenDB(t) }
	owner, served, err := r.FindDocumentImageOwner(t.Context(), imageQ("d1"))
	if err == nil {
		t.Fatalf("FindDocumentImageOwner = %q, %v, nil; want the profile error", owner, served)
	}
	if calls := server.recorded(); len(calls) != 0 {
		t.Errorf("Qdrant got %v", calls)
	}
}

// X2i: a scroll error is the image read's error, never an unproven image.
func TestRC736X2i_ImageScrollErrorIsReturned(t *testing.T) {
	r, _ := imageRouter(t, existsAndScrollFails, true)
	owner, served, err := r.FindDocumentImageOwner(t.Context(), imageQ("d1"))
	if err == nil || owner != "" || !served {
		t.Fatalf("FindDocumentImageOwner = %q, %v, %v; want the scroll error", owner, served, err)
	}
	var status *qdrant.StatusError
	if !errors.As(err, &status) || status.Status != http.StatusInternalServerError {
		t.Errorf("error %v; want the 500 status error", err)
	}
}

// I5: on a fork dataset an image id whose bucket is another dataset is refused
// before any collection is read.
func TestRC736I5_BucketOfAnotherDataset(t *testing.T) {
	r, server := imageRouter(t, allExistEmptyScroll, true)
	for _, docID := range []string{"d1", ""} {
		q := imageQ(docID)
		q.ImageID = "otherkb-img"
		owner, served, err := r.FindDocumentImageOwner(t.Context(), q)
		if owner != "" || !served || err != nil {
			t.Fatalf("doc %q: FindDocumentImageOwner = %q, %v, %v; want none, served, nil", docID, owner, served, err)
		}
	}
	if calls := server.recorded(); len(calls) != 0 {
		t.Errorf("Qdrant got %v; want no request", calls)
	}
}

// I7: a dataset without its knowledgebase row fails the generation read: an
// error, not a miss.
func TestRC736I7_FailedGenerationReadIsAnError(t *testing.T) {
	for name, docID := range map[string]string{"document route": "d1", "legacy route": ""} {
		t.Run(name, func(t *testing.T) {
			r, server := imageRouter(t, allExistEmptyScroll, false)
			owner, _, err := r.FindDocumentImageOwner(t.Context(), imageQ(docID))
			if err == nil || owner != "" || !strings.Contains(err.Error(), "no knowledgebase row") {
				t.Fatalf("FindDocumentImageOwner = %q, %v; want the missing-row error", owner, err)
			}
			if calls := server.recorded(); len(calls) != 0 {
				t.Errorf("Qdrant got %v", calls)
			}
		})
	}
}

// I8e: a failed collection probe is the call's error, not an absent collection.
func TestRC736I8e_ExistsErrorIsReturned(t *testing.T) {
	r, _ := imageRouter(t, map[string]scriptedAnswer{"/exists": {http.StatusInternalServerError, nil}}, true)
	owner, served, err := r.FindDocumentImageOwner(t.Context(), imageQ("d1"))
	if err == nil || owner != "" || !served {
		t.Fatalf("FindDocumentImageOwner = %q, %v, %v; want the probe error", owner, served, err)
	}
}

// I9: the legacy tenant-wide collection does not depend on the generation: it
// is read once for the two generations of the dataset.
func TestRC736I9_LegacyCollectionReadOnce(t *testing.T) {
	r, server := imageRouter(t, allExistEmptyScroll, true)
	owner, served, err := r.FindDocumentImageOwner(t.Context(), imageQ(""))
	if owner != "" || !served || err != nil {
		t.Fatalf("FindDocumentImageOwner = %q, %v, %v; want a miss", owner, served, err)
	}
	if n := server.count("/collections/ragflow_t1_vision/points/scroll"); n != 1 {
		t.Errorf("legacy collection scrolled %d times; want 1 (requests %v)", n, server.recorded())
	}
	// Text collection, two per-dataset generations (1 and 0), one legacy.
	if n := server.count("/points/scroll"); n != 4 {
		t.Errorf("scrolled %d collections; want 4 (requests %v)", n, server.recorded())
	}
}

// I12: an upstream dataset is not served by the image owner read.
func TestRC736I12_UpstreamImageOwnerIsNotServed(t *testing.T) {
	forkmodetest.On(t)
	f := newRouterFixture(t)
	q := imageQ("d1")
	q.DatasetID = routerUp
	owner, served, err := f.router.FindDocumentImageOwner(t.Context(), q)
	if owner != "" || served || err != nil {
		t.Fatalf("FindDocumentImageOwner = %q, %v, %v; want none, false, nil", owner, served, err)
	}
	if calls := f.server.recorded(); len(calls) != 0 {
		t.Errorf("Qdrant got %v", calls)
	}
}

func graphQ(dataset string) types.DatasetGraphRow {
	return types.DatasetGraphRow{IndexName: routerIndex, DatasetID: dataset, Fields: []string{"content_with_weight"}}
}

// X1c: a profile read error is the graph read's error, and nothing is scrolled.
func TestRC736X1c_GraphProfileErrorIsReturned(t *testing.T) {
	r, server, _ := scriptedRouter(t, nil)
	r.db = func() *gorm.DB { return brokenDB(t) }
	result, served, err := r.DatasetGraph(t.Context(), graphQ(routerFork))
	if err == nil {
		t.Fatalf("DatasetGraph = %v, %v, nil; want the profile error", result, served)
	}
	if calls := server.recorded(); len(calls) != 0 {
		t.Errorf("Qdrant got %v", calls)
	}
}

// X2g: a scroll error is the graph read's error, never an empty graph.
func TestRC736X2g_GraphScrollErrorIsReturned(t *testing.T) {
	r, _, _ := scriptedRouter(t, existsAndScrollFails)
	result, served, err := r.DatasetGraph(t.Context(), graphQ(routerFork))
	if err == nil || result != nil || !served {
		t.Fatalf("DatasetGraph = %v, %v, %v; want nil, true, the scroll error", result, served, err)
	}
	var status *qdrant.StatusError
	if !errors.As(err, &status) || status.Status != http.StatusInternalServerError {
		t.Errorf("error %v; want the 500 status error", err)
	}
}

// G3: an upstream dataset is not served by the graph read.
func TestRC736G3_UpstreamGraphIsNotServed(t *testing.T) {
	forkmodetest.On(t)
	f := newRouterFixture(t)
	result, served, err := f.router.DatasetGraph(t.Context(), graphQ(routerUp))
	if result != nil || served || err != nil {
		t.Fatalf("DatasetGraph = %v, %v, %v; want nil, false, nil", result, served, err)
	}
	if calls := f.server.recorded(); len(calls) != 0 {
		t.Errorf("Qdrant got %v", calls)
	}
}
