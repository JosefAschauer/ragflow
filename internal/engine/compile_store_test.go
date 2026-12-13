package engine

import (
	"context"
	"errors"
	"reflect"
	"strings"
	"testing"

	"ragflow/internal/engine/qdrant"
	"ragflow/internal/engine/types"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
)

// indexedCalls run one verb against an engine on an arbitrary index and dataset id (the view's path split is by
// index and id, not by profile).
var indexedCalls = map[string]func(ctx context.Context, e DocEngine, index, id string) (any, error){
	"CreateChunkStore": func(ctx context.Context, e DocEngine, index, id string) (any, error) {
		return nil, e.CreateChunkStore(ctx, index, id, 4, "naive", "English")
	},
	"InsertChunks": func(ctx context.Context, e DocEngine, index, id string) (any, error) {
		return e.InsertChunks(ctx, []map[string]interface{}{{"id": "c1", "doc_id": "d1"}}, index, id, "English")
	},
	"UpdateChunks": func(ctx context.Context, e DocEngine, index, id string) (any, error) {
		return nil, e.UpdateChunks(ctx, map[string]interface{}{"doc_id": "d1"}, map[string]interface{}{"available_int": 0}, index, id)
	},
	"DeleteChunks": func(ctx context.Context, e DocEngine, index, id string) (any, error) {
		return e.DeleteChunks(ctx, map[string]interface{}{"doc_id": "d1"}, index, id)
	},
	"DropChunkStore": func(ctx context.Context, e DocEngine, index, id string) (any, error) {
		return nil, e.DropChunkStore(ctx, index, id)
	},
	"ChunkStoreExists": func(ctx context.Context, e DocEngine, index, id string) (any, error) {
		return e.ChunkStoreExists(ctx, index, id)
	},
	"GetChunk": func(ctx context.Context, e DocEngine, index, id string) (any, error) {
		var ids []string
		if id != "" {
			ids = []string{id}
		}
		return e.GetChunk(ctx, index, "c1", ids)
	},
	"Search": func(ctx context.Context, e DocEngine, index, id string) (any, error) {
		var ids []string
		if id != "" {
			ids = []string{id}
		}
		return e.Search(ctx, &types.SearchRequest{IndexNames: []string{index}, KbIDs: ids,
			Filter: map[string]interface{}{"doc_id": "d1"}, Limit: 10})
	},
}

func lastStoreCall(f *routerFixture) string {
	calls := f.store.recorded()
	if len(calls) == 0 {
		return ""
	}
	return calls[len(calls)-1]
}

func TestRC650X1P1_ViewRouting(t *testing.T) {
	forkmodetest.On(t)

	// Eight verbs for a fork dataset and for an upstream dataset: the store, never the bounded engine.
	for _, ds := range []string{routerFork, routerUp} {
		for name, call := range indexedCalls {
			t.Run("store/"+ds+"/"+name, func(t *testing.T) {
				f := newRouterFixture(t)
				if _, err := call(t.Context(), CompileStore(f.router), routerIndex, ds); err != nil {
					t.Fatalf("view: %v", err)
				}
				if got := lastStoreCall(f); !strings.HasPrefix(got, name+" ") {
					t.Errorf("store calls %v; want a final %s", f.store.recorded(), name)
				}
				if paths := f.server.recorded(); len(paths) != 0 {
					t.Errorf("bounded engine requests: %v", paths)
				}
			})
		}
	}

	// A memory or skill index, and an empty dataset id, stay on the router path: same answer and requests as the
	// router's own call, nothing on the store.
	type shape struct{ index, id string }
	for _, sh := range []shape{{routerMemory, routerFork}, {routerSkill, routerUp}, {routerIndex, ""}} {
		for name, call := range indexedCalls {
			if sh.id == "" && name == "Search" {
				continue // an empty KbIDs list on a dataset index is the refusal cell below
			}
			t.Run("router/"+sh.index+"/"+sh.id+"/"+name, func(t *testing.T) {
				f := newRouterFixture(t)
				wantRes, wantErr := call(t.Context(), f.router, sh.index, sh.id)
				direct := f.server.recorded()
				gotRes, gotErr := call(t.Context(), CompileStore(f.router), sh.index, sh.id)
				viewReqs := f.server.recorded()[len(direct):]
				if errText(gotErr) != errText(wantErr) || !reflect.DeepEqual(gotRes, wantRes) {
					t.Errorf("view = %#v, %v; router = %#v, %v", gotRes, gotErr, wantRes, wantErr)
				}
				if !reflect.DeepEqual(viewReqs, direct) {
					t.Errorf("view requests %v; router requests %v", viewReqs, direct)
				}
				if calls := f.store.recorded(); len(calls) != 0 {
					t.Errorf("store called: %v", calls)
				}
			})
		}
	}

	t.Run("search without datasets is refused", func(t *testing.T) {
		f := newRouterFixture(t)
		_, err := indexedCalls["Search"](t.Context(), CompileStore(f.router), routerIndex, "")
		if !errors.Is(err, ErrSearchWithoutDatasets) {
			t.Errorf("err = %v; want ErrSearchWithoutDatasets", err)
		}
		if len(f.store.recorded()) != 0 || len(f.server.recorded()) != 0 {
			t.Errorf("requests: store %v, bounded %v", f.store.recorded(), f.server.recorded())
		}
	})

	t.Run("a mixed scope reads the store", func(t *testing.T) {
		f := newRouterFixture(t)
		both := []string{routerFork, routerUp}
		if _, err := f.router.Search(t.Context(), &types.SearchRequest{IndexNames: []string{routerIndex}, KbIDs: both, Limit: 1}); err == nil {
			t.Fatal("control: the router must refuse the mixed scope")
		}
		view := CompileStore(f.router)
		if _, err := view.Search(t.Context(), &types.SearchRequest{IndexNames: []string{routerIndex}, KbIDs: both, Limit: 1}); err != nil {
			t.Errorf("Search: %v", err)
		}
		if _, err := view.GetChunk(t.Context(), routerIndex, "c1", both); err != nil {
			t.Errorf("GetChunk: %v", err)
		}
		want := []string{"Search kb-fork,kb-up", "GetChunk " + routerIndex + " kb-fork,kb-up"}
		if got := f.store.recorded(); !reflect.DeepEqual(got, want) {
			t.Errorf("store calls %v; want %v", got, want)
		}
		if paths := f.server.recorded(); len(paths) != 0 {
			t.Errorf("bounded engine requests: %v", paths)
		}
	})

	t.Run("KNNScores reaches the store", func(t *testing.T) {
		f := newRouterFixture(t)
		if _, err := CompileStore(f.router).KNNScores(t.Context(), nil, nil, 1); err != nil {
			t.Fatal(err)
		}
		if got := f.store.recorded(); !reflect.DeepEqual(got, []string{"KNNScores"}) || len(f.server.recorded()) != 0 {
			t.Errorf("store %v, bounded %v", got, f.server.recorded())
		}
	})

	t.Run("a delegated method gives the router's answer", func(t *testing.T) {
		f := newRouterFixture(t)
		view := CompileStore(f.router)
		if view.GetType() != f.router.GetType() || view.SupportsPageRank() != f.router.SupportsPageRank() {
			t.Errorf("GetType/SupportsPageRank: view %q %v; router %q %v", view.GetType(), view.SupportsPageRank(), f.router.GetType(), f.router.SupportsPageRank())
		}
		req := &types.SearchMetadataRequest{}
		_, wantErr := f.router.SearchMetadata(t.Context(), req)
		direct := f.server.recorded()
		_, gotErr := view.SearchMetadata(t.Context(), req)
		if errText(gotErr) != errText(wantErr) || len(f.server.recorded())-len(direct) != len(direct) {
			t.Errorf("SearchMetadata: view %v (%d requests); router %v (%d requests)", gotErr, len(f.server.recorded())-len(direct), wantErr, len(direct))
		}
	})

	// The store path reads no profile: with the profile table gone the router errors on every verb and the view
	// still reaches the store.
	for _, ds := range []string{routerFork, routerUp} {
		for name, call := range indexedCalls {
			t.Run("no predicate/"+ds+"/"+name, func(t *testing.T) {
				f := newRouterFixture(t)
				if err := f.db.Migrator().DropTable(&entity.ForkDatasetProfile{}); err != nil {
					t.Fatal(err)
				}
				if _, err := call(t.Context(), f.router, routerIndex, ds); err == nil {
					t.Fatal("control: the router must fail without the profile table")
				}
				if _, err := call(t.Context(), CompileStore(f.router), routerIndex, ds); err != nil {
					t.Fatalf("view: %v", err)
				}
				if got := lastStoreCall(f); !strings.HasPrefix(got, name+" ") {
					t.Errorf("store calls %v; want a final %s", f.store.recorded(), name)
				}
			})
		}
	}
}

// The five optional interfaces of the router, declared with its signatures.
type (
	chunksIndexedProbe interface {
		DocumentChunksIndexed(ctx context.Context, baseName, datasetID, docID string) (bool, error)
	}
	availableIDsProbe interface {
		ScrollAvailableIDs(ctx context.Context, collection, kbID string) ([]any, error)
	}
	ownerDetacherProbe interface {
		DetachDocumentOwner(ctx context.Context, index, kbID, docID string) error
	}
	visualGraphWiperProbe interface {
		WipeVisualGraph(ctx context.Context, index, kbID string) error
	}
	visionStoreProbe interface {
		VisionStore() *qdrant.Client
	}
)

func TestRC650X1P5_ViewSurface(t *testing.T) {
	forkmodetest.On(t)
	f := newRouterFixture(t)

	t.Run("identity", func(t *testing.T) {
		view := CompileStore(f.router)
		if _, ok := view.(*compileStoreView); !ok {
			t.Fatalf("CompileStore(router) is %T; want *compileStoreView", view)
		}
		if again := CompileStore(view); again != view {
			t.Errorf("CompileStore(view) is %v; want the same view", again)
		}
		fake := &fakeDocEngine{}
		if got := CompileStore(fake); got != DocEngine(fake) {
			t.Errorf("CompileStore(fake) is %T; want the fake", got)
		}
		if got := CompileStore(nil); got != nil {
			t.Errorf("CompileStore(nil) = %v; want nil", got)
		}
	})

	t.Run("no optional interface", func(t *testing.T) {
		var router DocEngine = f.router
		view := CompileStore(f.router)
		probes := []struct {
			name   string
			router bool
			view   bool
		}{
			{"DocumentChunksIndexed", isA[chunksIndexedProbe](router), isA[chunksIndexedProbe](view)},
			{"ScrollAvailableIDs", isA[availableIDsProbe](router), isA[availableIDsProbe](view)},
			{"DetachDocumentOwner", isA[ownerDetacherProbe](router), isA[ownerDetacherProbe](view)},
			{"WipeVisualGraph", isA[visualGraphWiperProbe](router), isA[visualGraphWiperProbe](view)},
			{"VisionStore", isA[visionStoreProbe](router), isA[visionStoreProbe](view)},
		}
		for _, p := range probes {
			if !p.router {
				t.Errorf("control: the router must implement %s", p.name)
			}
			if p.view {
				t.Errorf("the view implements %s", p.name)
			}
		}
	})

	t.Run("feature gate refuses every dataset", func(t *testing.T) {
		view := CompileStore(f.router)
		for _, id := range []string{routerFork, routerUp} {
			err := RefuseDatasetFeature(t.Context(), view, FeatureNavKeywordSearch, []string{id})
			var refusal *DatasetFeatureRefusal
			if !errors.As(err, &refusal) || refusal.DatasetID != id || refusal.Feature != FeatureNavKeywordSearch {
				t.Errorf("dataset %s: err = %v; want a refusal naming it", id, err)
			}
			if routerErr := RefuseDatasetFeature(t.Context(), f.router, FeatureNavKeywordSearch, []string{routerFork}); routerErr != nil {
				t.Errorf("control: the router refuses the fork dataset: %v", routerErr)
			}
		}
		err := RefuseDatasetFeature(t.Context(), view, FeatureWikiGraphKeywordSearch, []string{"", "  ", routerUp})
		var refusal *DatasetFeatureRefusal
		if !errors.As(err, &refusal) || refusal.DatasetID != routerUp {
			t.Errorf("blank ids skipped: err = %v; want a refusal naming %s", err, routerUp)
		}
		for _, ids := range [][]string{nil, {}, {"", "  "}} {
			if err := RefuseDatasetFeature(t.Context(), view, FeatureNavKeywordSearch, ids); err != nil {
				t.Errorf("ids %q: err = %v; want nil", ids, err)
			}
		}
	})
}

func isA[T any](e DocEngine) bool {
	_, ok := e.(T)
	return ok
}

// fakeDocEngine is a non-router DocEngine: CompileStore returns it as is.
type fakeDocEngine struct{ DocEngine }
