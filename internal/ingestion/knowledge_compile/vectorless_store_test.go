package knowledge_compile

import (
	"context"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"

	"ragflow/internal/engine/qdrant"
	kccommon "ragflow/internal/ingestion/component/knowledge_compiler/common"
)

// emptyQdrant is a qdrant server on which no collection exists; it records
// every request.
type emptyQdrant struct {
	mu    sync.Mutex
	paths []string
}

func (q *emptyQdrant) creates() []string {
	q.mu.Lock()
	defer q.mu.Unlock()
	var out []string
	for _, p := range q.paths {
		if strings.HasPrefix(p, "PUT ") {
			out = append(out, p)
		}
	}
	return out
}

// storeEngine is the compile writers' engine with the upstream chunk store
// behind InsertChunks: a vectorless first write reaches the real
// qdrant.ChunkStore.
type storeEngine struct {
	*fakeEngine
	store *qdrant.ChunkStore
}

func (e storeEngine) GetType() string { return "qdrant" }

func (e storeEngine) InsertChunks(ctx context.Context, chunks []map[string]interface{}, baseName, datasetID, language string) ([]string, error) {
	return e.store.InsertChunks(ctx, chunks, baseName, datasetID, language)
}

func newStoreEngine(t *testing.T) (storeEngine, *emptyQdrant) {
	t.Helper()
	q := &emptyQdrant{}
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = io.Copy(io.Discard, r.Body)
		q.mu.Lock()
		q.paths = append(q.paths, r.Method+" "+r.URL.Path)
		q.mu.Unlock()
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusNotFound)
		_, _ = w.Write([]byte(`{"status":{"error":"Not found"}}`))
	}))
	t.Cleanup(srv.Close)
	client, err := qdrant.NewClient(srv.URL, srv.Client())
	if err != nil {
		t.Fatal(err)
	}
	return storeEngine{fakeEngine: &fakeEngine{}, store: qdrant.NewChunkStore(client)}, q
}

// U5a: each vectorless compile writer, run on qdrant before the dataset has a
// collection, returns the store's named refusal to its caller (the compile
// task) and creates no collection. The structure rows include the vector-less
// kg_build_meta marker, so a structure write into a missing collection is
// refused the same way (RC-644: qdrant is in the structure engine set).
func TestVectorlessCompileWritesReachTheTaskAsRefusals(t *testing.T) {
	t.Run("wiki contribution state", func(t *testing.T) {
		eng, q := newStoreEngine(t)
		err := (&engineWikiContributionStore{engine: eng}).Put(t.Context(), "t1", "kb1", wikiDocumentContribution{DocumentID: "d1"})
		if !errors.Is(err, qdrant.ErrStoreMissing) || len(q.creates()) != 0 {
			t.Fatalf("err = %v, creates %v; want ErrStoreMissing and none", err, q.creates())
		}
	})
	t.Run("merged product without a vector", func(t *testing.T) {
		eng, q := newStoreEngine(t)
		w := engineWriter{eng: eng, commitService: &recordingPageCommitter{}}
		err := w.WriteMerged(t.Context(), "t1", "kb1", []kccommon.Product{{
			Variant: kccommon.VariantWiki, Content: "# Alpha\n\nBody",
			Meta: map[string]any{"kind": "page", "slug": "entity/alpha", "page_type": "entity"},
		}})
		if !errors.Is(err, qdrant.ErrStoreMissing) || len(q.creates()) != 0 {
			t.Fatalf("err = %v, creates %v; want ErrStoreMissing and none", err, q.creates())
		}
	})
	t.Run("structure rows (kg_build_meta)", func(t *testing.T) {
		eng, q := newStoreEngine(t)
		err := engineWriter{eng: eng}.WriteMergedStructure(t.Context(), "t1", "kb1", []StructureBucket{{Name: "engine", Type: "component"}})
		if !errors.Is(err, qdrant.ErrStoreMissing) || len(q.creates()) != 0 {
			t.Fatalf("err = %v, creates %v; want ErrStoreMissing and none", err, q.creates())
		}
	})
}
