package engine

import (
	"context"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"reflect"
	"strings"
	"sync"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/engine/types"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

const (
	routerIndex  = "ragflow_t1"
	routerFork   = "kb-fork"
	routerUp     = "kb-up"
	routerNoRow  = "kb-norow"
	routerMemory = "memory_t1"
	routerSkill  = "skill_t1_s1"
)

// fakeChunkStore records every call the router forwards to the upstream store.
type fakeChunkStore struct {
	mu        sync.Mutex
	calls     []string
	exists    bool
	existsErr error
}

func (s *fakeChunkStore) record(call string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.calls = append(s.calls, call)
}

func (s *fakeChunkStore) recorded() []string {
	s.mu.Lock()
	defer s.mu.Unlock()
	return append([]string(nil), s.calls...)
}

func (s *fakeChunkStore) CreateChunkStore(_ context.Context, baseName, datasetID string, _ int, _, _ string) error {
	s.record("CreateChunkStore " + baseName + " " + datasetID)
	return nil
}

func (s *fakeChunkStore) InsertChunks(_ context.Context, _ []map[string]interface{}, baseName, datasetID, _ string) ([]string, error) {
	s.record("InsertChunks " + baseName + " " + datasetID)
	return []string{}, nil
}

func (s *fakeChunkStore) UpdateChunks(_ context.Context, _, _ map[string]interface{}, baseName, datasetID string) error {
	s.record("UpdateChunks " + baseName + " " + datasetID)
	return nil
}

func (s *fakeChunkStore) DeleteChunks(_ context.Context, _ map[string]interface{}, baseName, datasetID string) (int64, error) {
	s.record("DeleteChunks " + baseName + " " + datasetID)
	return 0, nil
}

func (s *fakeChunkStore) Search(_ context.Context, req *types.SearchRequest) (*types.SearchResult, error) {
	s.record("Search " + strings.Join(req.KbIDs, ","))
	return &types.SearchResult{Chunks: []map[string]interface{}{}}, nil
}

func (s *fakeChunkStore) GetChunk(_ context.Context, baseName, chunkID string, datasetIDs []string) (interface{}, error) {
	s.record("GetChunk " + baseName + " " + strings.Join(datasetIDs, ","))
	return nil, nil
}

func (s *fakeChunkStore) DropChunkStore(_ context.Context, baseName, datasetID string) error {
	s.record("DropChunkStore " + baseName + " " + datasetID)
	return nil
}

func (s *fakeChunkStore) ChunkStoreExists(_ context.Context, baseName, datasetID string) (bool, error) {
	s.record("ChunkStoreExists " + baseName + " " + datasetID)
	return s.exists, s.existsErr
}

func (s *fakeChunkStore) KNNScores(context.Context, []map[string]interface{}, []float64, int) (map[string]interface{}, error) {
	s.record("KNNScores")
	return map[string]interface{}{}, nil
}

// boundedServer is a fake qdrant server behind the bounded engine; it records
// every request path and answers 404.
type boundedServer struct {
	mu    sync.Mutex
	paths []string
}

func (b *boundedServer) recorded() []string {
	b.mu.Lock()
	defer b.mu.Unlock()
	return append([]string(nil), b.paths...)
}

func newBounded(t *testing.T) (*qdrant.DocEngine, *boundedServer) {
	t.Helper()
	client, b := newFakeQdrant(t)
	return qdrant.NewDocEngine(client, func(context.Context, string) error { return nil }), b
}

// newFakeQdrant is a qdrant client on a server that records every request
// and answers 404 (no collection exists).
func newFakeQdrant(t *testing.T) (*qdrant.Client, *boundedServer) {
	t.Helper()
	b := &boundedServer{}
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = io.Copy(io.Discard, r.Body)
		b.mu.Lock()
		b.paths = append(b.paths, r.Method+" "+r.URL.Path)
		b.mu.Unlock()
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusNotFound)
		_, _ = w.Write([]byte(`{"status":{"error":"Not found"}}`))
	}))
	t.Cleanup(srv.Close)
	client, err := qdrant.NewClient(srv.URL, srv.Client())
	if err != nil {
		t.Fatal(err)
	}
	return client, b
}

// routerDB holds kb-fork (profile and row), kb-up (row only); kb-norow has
// neither.
func routerDB(t *testing.T) *gorm.DB {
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
	if err := db.AutoMigrate(&entity.ForkDatasetProfile{}, &entity.Knowledgebase{}); err != nil {
		t.Fatal(err)
	}
	for _, id := range []string{routerFork, routerUp} {
		if err := db.Create(&entity.Knowledgebase{ID: id, TenantID: "t1", Name: id, EmbdID: "e", Status: strPtr(string(entity.StatusValid))}).Error; err != nil {
			t.Fatal(err)
		}
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: routerFork, Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	return db
}

func strPtr(s string) *string { return &s }

type routerFixture struct {
	router  *forkQdrantRouter
	bounded *qdrant.DocEngine
	server  *boundedServer
	store   *fakeChunkStore
	db      *gorm.DB
}

func newRouterFixture(t *testing.T) *routerFixture {
	t.Helper()
	db := routerDB(t)
	bounded, server := newBounded(t)
	store := &fakeChunkStore{}
	r := newForkQdrantRouter(bounded, store)
	r.db = func() *gorm.DB { return db }
	return &routerFixture{router: r, bounded: bounded, server: server, store: store, db: db}
}

// chunkCalls are the dataset-keyed chunk methods, each run against one engine.
var chunkCalls = map[string]func(ctx context.Context, e DocEngine, datasetID string) (any, error){
	"CreateChunkStore": func(ctx context.Context, e DocEngine, id string) (any, error) {
		return nil, e.CreateChunkStore(ctx, routerIndex, id, 4, "naive", "English")
	},
	"InsertChunks": func(ctx context.Context, e DocEngine, id string) (any, error) {
		return e.InsertChunks(ctx, []map[string]interface{}{{"id": "c1", "doc_id": "d1"}}, routerIndex, id, "English")
	},
	"UpdateChunks": func(ctx context.Context, e DocEngine, id string) (any, error) {
		return nil, e.UpdateChunks(ctx, map[string]interface{}{"doc_id": "d1"}, map[string]interface{}{"available_int": 0}, routerIndex, id)
	},
	"DeleteChunks": func(ctx context.Context, e DocEngine, id string) (any, error) {
		return e.DeleteChunks(ctx, map[string]interface{}{"doc_id": "d1"}, routerIndex, id)
	},
	"DropChunkStore": func(ctx context.Context, e DocEngine, id string) (any, error) {
		return nil, e.DropChunkStore(ctx, routerIndex, id)
	},
	"ChunkStoreExists": func(ctx context.Context, e DocEngine, id string) (any, error) {
		return e.ChunkStoreExists(ctx, routerIndex, id)
	},
	"GetChunk": func(ctx context.Context, e DocEngine, id string) (any, error) {
		return e.GetChunk(ctx, routerIndex, "c1", []string{id})
	},
	"Search": func(ctx context.Context, e DocEngine, id string) (any, error) {
		return e.Search(ctx, &types.SearchRequest{IndexNames: []string{routerIndex}, KbIDs: []string{id},
			Filter: map[string]interface{}{"doc_id": "d1"}, Limit: 10})
	},
}

func errText(err error) string {
	if err == nil {
		return "<nil>"
	}
	return err.Error()
}

// R1, R6: every chunk method of a fork dataset gets the bounded engine's own
// answer (the same result and error as a direct call, including its
// refusals) and nothing reaches the upstream store.
func TestRouterForkDatasetTakesTheBoundedSurface(t *testing.T) {
	forkmodetest.On(t)
	for name, call := range chunkCalls {
		t.Run(name, func(t *testing.T) {
			f := newRouterFixture(t)
			// An upstream store of the same name exists: the predicate, not
			// the store's existence, decides.
			f.store.exists = true
			wantResult, wantErr := call(t.Context(), f.bounded, routerFork)
			direct := f.server.recorded()
			gotResult, gotErr := call(t.Context(), f.router, routerFork)
			routed := f.server.recorded()[len(direct):]
			if errText(gotErr) != errText(wantErr) || !reflect.DeepEqual(gotResult, wantResult) {
				t.Errorf("router = %#v, %v; bounded = %#v, %v", gotResult, gotErr, wantResult, wantErr)
			}
			if !reflect.DeepEqual(routed, direct) {
				t.Errorf("router requests %v; bounded requests %v", routed, direct)
			}
			if calls := f.store.recorded(); len(calls) != 0 {
				t.Errorf("upstream store called: %v", calls)
			}
		})
	}
	// Today's refusals stay: the bounded surface never creates or inserts.
	f := newRouterFixture(t)
	if err := f.router.CreateChunkStore(t.Context(), routerIndex, routerFork, 4, "naive", ""); !errors.Is(err, qdrant.ErrUnsupported) {
		t.Errorf("CreateChunkStore(fork) = %v; want ErrUnsupported", err)
	}
	if _, err := f.router.InsertChunks(t.Context(), nil, routerIndex, routerFork, ""); !errors.Is(err, qdrant.ErrUnsupported) {
		t.Errorf("InsertChunks(fork) = %v; want ErrUnsupported", err)
	}
}

// R2: every chunk method of an upstream dataset reaches the upstream store
// only; no request reaches the tenant text collection.
func TestRouterUpstreamDatasetTakesTheChunkStore(t *testing.T) {
	forkmodetest.On(t)
	for name, call := range chunkCalls {
		t.Run(name, func(t *testing.T) {
			f := newRouterFixture(t)
			f.store.exists = true
			if _, err := call(t.Context(), f.router, routerUp); err != nil {
				t.Fatalf("router: %v", err)
			}
			if paths := f.server.recorded(); len(paths) != 0 {
				t.Errorf("bounded engine requests: %v", paths)
			}
			calls := f.store.recorded()
			if len(calls) == 0 || !strings.HasPrefix(calls[len(calls)-1], name+" ") {
				t.Errorf("store calls %v; want a final %s", calls, name)
			}
		})
	}
	f := newRouterFixture(t)
	if _, err := f.router.KNNScores(t.Context(), nil, nil, 1); err != nil {
		t.Fatal(err)
	}
	if calls := f.store.recorded(); !reflect.DeepEqual(calls, []string{"KNNScores"}) || len(f.server.recorded()) != 0 {
		t.Errorf("KNNScores: store %v, bounded %v", calls, f.server.recorded())
	}
}

// R3: a read over both kinds is refused before any request.
func TestRouterMixedSelectionIsRefused(t *testing.T) {
	forkmodetest.On(t)
	f := newRouterFixture(t)
	both := []string{routerFork, routerUp}
	_, searchErr := f.router.Search(t.Context(), &types.SearchRequest{IndexNames: []string{routerIndex}, KbIDs: both, Limit: 1})
	_, getErr := f.router.GetChunk(t.Context(), routerIndex, "c1", both)
	for name, err := range map[string]error{"Search": searchErr, "GetChunk": getErr} {
		if !errors.Is(err, dao.ErrForkMixedRetrieval) {
			t.Errorf("%s = %v; want ErrForkMixedRetrieval", name, err)
		}
	}
	if len(f.server.recorded()) != 0 || len(f.store.recorded()) != 0 {
		t.Errorf("requests: bounded %v, store %v", f.server.recorded(), f.store.recorded())
	}
}

// R4: a failed predicate read fails the call, with no request on either
// surface.
func TestRouterPredicateErrorFailsTheCall(t *testing.T) {
	forkmodetest.On(t)
	for name, call := range chunkCalls {
		t.Run(name, func(t *testing.T) {
			f := newRouterFixture(t)
			if err := f.db.Migrator().DropTable(&entity.ForkDatasetProfile{}); err != nil {
				t.Fatal(err)
			}
			if _, err := call(t.Context(), f.router, routerUp); err == nil {
				t.Fatal("call succeeded without the predicate")
			}
			if len(f.server.recorded()) != 0 || len(f.store.recorded()) != 0 {
				t.Errorf("requests: bounded %v, store %v", f.server.recorded(), f.store.recorded())
			}
		})
	}
}

// R5: off fork mode no fork-table statement runs and every dataset takes the
// upstream store. Not reachable in production until the fork-mode signal
// leaves the engine type (design §3.2).
func TestRouterOffForkModeReadsNoForkTable(t *testing.T) {
	forkmodetest.Off(t)
	for name, call := range chunkCalls {
		t.Run(name, func(t *testing.T) {
			f := newRouterFixture(t)
			f.store.exists = true
			forkmodetest.ForbidForkTables(t, f.db)
			if _, err := call(t.Context(), f.router, routerFork); err != nil {
				t.Fatalf("router: %v", err)
			}
			if len(f.server.recorded()) != 0 || len(f.store.recorded()) == 0 {
				t.Errorf("bounded %v, store %v; want the store only", f.server.recorded(), f.store.recorded())
			}
		})
	}
}

// R9: an empty dataset id, a memory index and a skill index skip the
// predicate and keep the bounded engine's refusal.
func TestRouterNonDatasetShapesStayOnTheBoundedSurface(t *testing.T) {
	forkmodetest.On(t)
	cases := []struct{ name, index, id string }{
		{"empty dataset id", routerIndex, ""},
		{"memory index", routerMemory, routerUp},
		{"skill index", routerSkill, routerUp},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			f := newRouterFixture(t)
			forkmodetest.ForbidForkTables(t, f.db)
			ctx := t.Context()
			want := f.bounded.CreateChunkStore(ctx, tc.index, tc.id, 4, "", "")
			if got := f.router.CreateChunkStore(ctx, tc.index, tc.id, 4, "", ""); errText(got) != errText(want) || got == nil {
				t.Errorf("CreateChunkStore = %v; want the bounded refusal %v", got, want)
			}
			_, want = f.bounded.InsertChunks(ctx, nil, tc.index, tc.id, "")
			if _, got := f.router.InsertChunks(ctx, nil, tc.index, tc.id, ""); errText(got) != errText(want) || got == nil {
				t.Errorf("InsertChunks = %v; want the bounded refusal %v", got, want)
			}
			for name, call := range chunkCalls {
				if name == "CreateChunkStore" || name == "InsertChunks" || name == "Search" || name == "GetChunk" {
					continue
				}
				wantResult, wantErr := callOn(ctx, call, f.bounded, tc.index, tc.id)
				gotResult, gotErr := callOn(ctx, call, f.router, tc.index, tc.id)
				if errText(gotErr) != errText(wantErr) || !reflect.DeepEqual(gotResult, wantResult) {
					t.Errorf("%s = %#v, %v; want the bounded answer %#v, %v", name, gotResult, gotErr, wantResult, wantErr)
				}
			}
			wantChunk, wantErr := f.bounded.GetChunk(ctx, tc.index, "c1", nil)
			if gotChunk, gotErr := f.router.GetChunk(ctx, tc.index, "c1", nil); errText(gotErr) != errText(wantErr) || !reflect.DeepEqual(gotChunk, wantChunk) {
				t.Errorf("GetChunk(no datasets) = %v, %v; want the bounded answer %v, %v", gotChunk, gotErr, wantChunk, wantErr)
			}
			if tc.id != "" {
				_, want = f.bounded.Search(ctx, &types.SearchRequest{IndexNames: []string{tc.index}, KbIDs: []string{tc.id}, Limit: 1})
				if _, got := f.router.Search(ctx, &types.SearchRequest{IndexNames: []string{tc.index}, KbIDs: []string{tc.id}, Limit: 1}); errText(got) != errText(want) || got == nil {
					t.Errorf("Search = %v; want the bounded refusal %v", got, want)
				}
			}
			if calls := f.store.recorded(); len(calls) != 0 {
				t.Errorf("upstream store called: %v", calls)
			}
		})
	}
}

// callOn runs a chunk call on an index other than routerIndex.
func callOn(ctx context.Context, call func(context.Context, DocEngine, string) (any, error), e DocEngine, index, id string) (any, error) {
	return call(ctx, indexedEngine{DocEngine: e, index: index}, id)
}

// indexedEngine rewrites the chunk calls' index to its own.
type indexedEngine struct {
	DocEngine
	index string
}

func (e indexedEngine) UpdateChunks(ctx context.Context, c, v map[string]interface{}, _ string, id string) error {
	return e.DocEngine.UpdateChunks(ctx, c, v, e.index, id)
}

func (e indexedEngine) DeleteChunks(ctx context.Context, c map[string]interface{}, _ string, id string) (int64, error) {
	return e.DocEngine.DeleteChunks(ctx, c, e.index, id)
}

func (e indexedEngine) DropChunkStore(ctx context.Context, _ string, id string) error {
	return e.DocEngine.DropChunkStore(ctx, e.index, id)
}

func (e indexedEngine) ChunkStoreExists(ctx context.Context, _ string, id string) (bool, error) {
	return e.DocEngine.ChunkStoreExists(ctx, e.index, id)
}

// R10: a search on a dataset index without datasets is refused by name.
func TestRouterDatasetSearchWithoutDatasetsIsRefused(t *testing.T) {
	forkmodetest.On(t)
	f := newRouterFixture(t)
	_, err := f.router.Search(t.Context(), &types.SearchRequest{IndexNames: []string{routerIndex}, Filter: map[string]interface{}{"id": []string{"c1"}}, Limit: 1})
	if !errors.Is(err, ErrSearchWithoutDatasets) {
		t.Errorf("Search = %v; want ErrSearchWithoutDatasets", err)
	}
	if len(f.server.recorded()) != 0 || len(f.store.recorded()) != 0 {
		t.Errorf("requests: bounded %v, store %v", f.server.recorded(), f.store.recorded())
	}
}

// routerWithheld lists the bounded engine's exported methods the router does
// not pass on (design §3.2). It is empty: every optional interface of the
// bounded engine is passed on, each with its gate.
var routerWithheld = map[string]bool{}

// R11: every exported method of the bounded engine is on the router with the
// same signature, or listed as withheld, so a new optional interface is never
// promoted unseen and a drifted signature does not fail a consumer's type
// assertion silently.
func TestRouterCoversTheBoundedMethodSet(t *testing.T) {
	routerType := reflect.TypeOf(&forkQdrantRouter{})
	boundedType := reflect.TypeOf(&qdrant.DocEngine{})
	for i := 0; i < boundedType.NumMethod(); i++ {
		method := boundedType.Method(i)
		routed, onRouter := routerType.MethodByName(method.Name)
		if onRouter == routerWithheld[method.Name] {
			t.Errorf("%s: on router %v, withheld %v; want exactly one", method.Name, onRouter, routerWithheld[method.Name])
			continue
		}
		if onRouter && !sameSignature(method.Type, routed.Type) {
			t.Errorf("%s: router signature %v differs from the bounded %v", method.Name, routed.Type, method.Type)
		}
	}
	if reflect.TypeOf(forkQdrantRouter{}).NumField() != 3 {
		t.Errorf("router fields changed; embedding the bounded engine would promote its method set")
	}
	for i := 0; i < reflect.TypeOf(forkQdrantRouter{}).NumField(); i++ {
		if reflect.TypeOf(forkQdrantRouter{}).Field(i).Anonymous {
			t.Errorf("router embeds %s", reflect.TypeOf(forkQdrantRouter{}).Field(i).Name)
		}
	}
}

// sameSignature compares two method types without their receivers.
func sameSignature(a, b reflect.Type) bool {
	if a.NumIn() != b.NumIn() || a.NumOut() != b.NumOut() || a.IsVariadic() != b.IsVariadic() {
		return false
	}
	for i := 1; i < a.NumIn(); i++ {
		if a.In(i) != b.In(i) {
			return false
		}
	}
	for i := 0; i < a.NumOut(); i++ {
		if a.Out(i) != b.Out(i) {
			return false
		}
	}
	return true
}

// R12: each passed-on optional interface that names a dataset refuses a
// dataset without a fork profile by name, with no request, and serves a fork
// dataset.
func TestRouterForkOnlyCapabilitiesRefuseUpstreamDatasets(t *testing.T) {
	forkmodetest.On(t)
	calls := map[string]func(ctx context.Context, r *forkQdrantRouter, id string) error{
		"DocumentChunksIndexed": func(ctx context.Context, r *forkQdrantRouter, id string) error {
			_, err := r.DocumentChunksIndexed(ctx, routerIndex, id, "d1")
			return err
		},
		"ScrollAvailableIDs": func(ctx context.Context, r *forkQdrantRouter, id string) error {
			_, err := r.ScrollAvailableIDs(ctx, routerIndex, id)
			return err
		},
		"DetachDocumentOwner": func(ctx context.Context, r *forkQdrantRouter, id string) error {
			return r.DetachDocumentOwner(ctx, routerIndex, id, "d1")
		},
	}
	for name, call := range calls {
		t.Run(name, func(t *testing.T) {
			f := newRouterFixture(t)
			if err := call(t.Context(), f.router, routerUp); !errors.Is(err, ErrNotForkDataset) || !strings.Contains(err.Error(), routerUp) {
				t.Errorf("upstream dataset: %v; want ErrNotForkDataset naming it", err)
			}
			if len(f.server.recorded()) != 0 {
				t.Errorf("bounded requests for an upstream dataset: %v", f.server.recorded())
			}
			_ = call(t.Context(), f.router, routerFork)
			if len(f.server.recorded()) == 0 {
				t.Errorf("fork dataset: no request reached the bounded engine")
			}
		})
	}
}

// The visual-graph wipe is passed on without the predicate: the dataset
// delete wipes again after the profile row is gone.
func TestRouterWipeVisualGraphNeedsNoProfile(t *testing.T) {
	forkmodetest.On(t)
	f := newRouterFixture(t)
	want := f.bounded.WipeVisualGraph(t.Context(), routerIndex, routerNoRow)
	direct := len(f.server.recorded())
	got := f.router.WipeVisualGraph(t.Context(), routerIndex, routerNoRow)
	if errText(got) != errText(want) || len(f.server.recorded()) != 2*direct || direct == 0 {
		t.Errorf("WipeVisualGraph = %v (requests %v); want the bounded answer %v", got, f.server.recorded(), want)
	}
}

// R13: the wired engine (newQdrantEngine) creates an upstream collection only
// for a dataset with its knowledgebase row: ChunkStore.AdmitCreate is the
// router's row check. Without the row, CreateChunkStore and a first insert
// are refused by name and no collection is created; a failed row read is
// returned as itself; with the row the create request is sent.
func TestQdrantEngineAdmitsCreatesByTheDatasetRow(t *testing.T) {
	forkmodetest.On(t)
	creates := func(paths []string) int {
		n := 0
		for _, p := range paths {
			if strings.HasPrefix(p, "PUT /collections/chunks_") && !strings.Contains(p, "/index") && !strings.Contains(p, "/points") {
				n++
			}
		}
		return n
	}
	engineFor := func(t *testing.T) (*forkQdrantRouter, *boundedServer, *gorm.DB) {
		t.Helper()
		db := routerDB(t)
		client, server := newFakeQdrant(t)
		e := newQdrantEngine(client, func(context.Context, string) error { return nil })
		e.db = func() *gorm.DB { return db }
		return e, server, db
	}
	vectorChunk := []map[string]interface{}{{"id": "c1", "doc_id": "d1", "q_4_vec": []float64{1, 0, 0, 0}}}
	t.Run("no row", func(t *testing.T) {
		e, server, _ := engineFor(t)
		ctx := t.Context()
		if err := e.CreateChunkStore(ctx, routerIndex, routerNoRow, 4, "", ""); !errors.Is(err, ErrUpstreamDatasetMissing) {
			t.Errorf("CreateChunkStore(no row) = %v; want ErrUpstreamDatasetMissing", err)
		}
		if _, err := e.InsertChunks(ctx, vectorChunk, routerIndex, routerNoRow, ""); !errors.Is(err, ErrUpstreamDatasetMissing) {
			t.Errorf("InsertChunks(no row, missing collection) = %v; want ErrUpstreamDatasetMissing", err)
		}
		if n := creates(server.recorded()); n != 0 {
			t.Errorf("collection created without the row: %v", server.recorded())
		}
	})
	t.Run("failed row read", func(t *testing.T) {
		e, server, db := engineFor(t)
		if err := db.Migrator().DropTable(&entity.Knowledgebase{}); err != nil {
			t.Fatal(err)
		}
		err := e.CreateChunkStore(t.Context(), routerIndex, routerUp, 4, "", "")
		if err == nil || errors.Is(err, ErrUpstreamDatasetMissing) {
			t.Errorf("CreateChunkStore with a failed row read = %v; want the read error", err)
		}
		if n := creates(server.recorded()); n != 0 {
			t.Errorf("collection created after a failed read: %v", server.recorded())
		}
	})
	t.Run("row", func(t *testing.T) {
		e, server, _ := engineFor(t)
		_ = e.CreateChunkStore(t.Context(), routerIndex, routerUp, 4, "", "")
		if n := creates(server.recorded()); n != 1 {
			t.Errorf("requests %v; want the collection create", server.recorded())
		}
	})
}

// R14: the shared vision client is passed on for every caller, through the
// exact interface forkrun's purge and the vision-settings planner assert.
func TestRouterPassesTheVisionStore(t *testing.T) {
	f := newRouterFixture(t)
	var e DocEngine = f.router
	holder, ok := e.(interface{ VisionStore() *qdrant.Client })
	if !ok {
		t.Fatal("router withholds VisionStore")
	}
	if holder.VisionStore() == nil || holder.VisionStore() != f.bounded.VisionStore() {
		t.Error("router's vision client is not the bounded engine's")
	}
}

// The feature gate answers the named refusal for a dataset without a fork
// profile and nil for fork datasets; engines without it refuse nothing.
func TestRefuseDatasetFeature(t *testing.T) {
	forkmodetest.On(t)
	f := newRouterFixture(t)
	ctx := t.Context()
	err := RefuseDatasetFeature(ctx, f.router, FeatureWikiSearch, []string{routerFork, routerUp})
	var refusal *DatasetFeatureRefusal
	if !errors.As(err, &refusal) || refusal.DatasetID != routerUp {
		t.Fatalf("refusal = %v; want one naming %s", err, routerUp)
	}
	if want := fmt.Sprintf("wiki_search is not available for dataset %s on the qdrant document engine", routerUp); err.Error() != want {
		t.Errorf("message = %q; want %q", err.Error(), want)
	}
	var coded *common.CodedError
	if !errors.As(err, &coded) || coded.Message != err.Error() {
		t.Errorf("refusal does not carry its coded error: %v", coded)
	}
	if err := RefuseDatasetFeature(ctx, f.router, FeatureWikiSearch, []string{routerFork}); err != nil {
		t.Errorf("fork-only selection = %v; want nil", err)
	}
	if err := RefuseDatasetFeature(ctx, nil, FeatureWikiSearch, []string{routerUp}); err != nil {
		t.Errorf("nil engine = %v; want nil", err)
	}
	if err := RefuseDatasetFeature(ctx, f.bounded, FeatureWikiSearch, []string{routerUp}); err != nil {
		t.Errorf("engine without the gate = %v; want nil", err)
	}
}
