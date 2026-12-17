package task

import (
	"context"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"

	"ragflow/internal/engine"
	"ragflow/internal/engine/qdrant"
	enginetypes "ragflow/internal/engine/types"
	"ragflow/internal/entity"
	kc "ragflow/internal/ingestion/component/knowledge_compiler/common"
	"ragflow/internal/ingestion/knowledge_compile"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
	"gorm.io/gorm/logger"
)

// wikiStoreEngine serves the dirty compile's read with nothing and sends its
// insert to the real upstream chunk store.
type wikiStoreEngine struct {
	engine.DocEngine
	store *qdrant.ChunkStore
}

func (e wikiStoreEngine) GetType() string { return "qdrant" }

func (e wikiStoreEngine) Search(context.Context, *enginetypes.SearchRequest) (*enginetypes.SearchResult, error) {
	return &enginetypes.SearchResult{Chunks: []map[string]interface{}{}}, nil
}

func (e wikiStoreEngine) InsertChunks(ctx context.Context, chunks []map[string]interface{}, baseName, datasetID, language string) ([]string, error) {
	return e.store.InsertChunks(ctx, chunks, baseName, datasetID, language)
}

// U5a (wiki products): the dirty compile's vectorless wiki rows into a
// dataset without a collection return the store's named refusal to the
// compile task and create nothing.
func TestDirtyWikiProductsVectorlessRefusalReachesTheTask(t *testing.T) {
	var mu sync.Mutex
	var puts []string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = io.Copy(io.Discard, r.Body)
		if r.Method == http.MethodPut {
			mu.Lock()
			puts = append(puts, r.URL.Path)
			mu.Unlock()
		}
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusNotFound)
		_, _ = w.Write([]byte(`{"status":{"error":"Not found"}}`))
	}))
	t.Cleanup(srv.Close)
	client, err := qdrant.NewClient(srv.URL, srv.Client())
	if err != nil {
		t.Fatal(err)
	}
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{Logger: logger.Default.LogMode(logger.Silent)})
	if err != nil {
		t.Fatal(err)
	}
	if err := db.AutoMigrate(&entity.WikiDocumentDirty{}, &entity.KnowledgeCompileDataset{}); err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.WikiDocumentDirty{DocumentID: "d1", DatasetID: "kb1", TenantID: "t1", Revision: 3,
		State: entity.WikiDirtyStateRunning, ClaimOwner: "worker"}).Error; err != nil {
		t.Fatal(err)
	}
	previous := kcWiringDeps
	storeEngine := wikiStoreEngine{store: qdrant.NewChunkStore(client)}
	kcWiringDeps.DB, kcWiringDeps.SourceEngine, kcWiringDeps.Engine = db, storeEngine, storeEngine
	t.Cleanup(func() { kcWiringDeps = previous })

	rows := []map[string]any{{"id": "w1", "doc_id": "d1", "kb_id": "kb1", "type_kwd": "wiki_page", "slug_kwd": "entity/alpha",
		"content_with_weight": "# Alpha", "available_int": 0}}
	// An incremental compile carries the complete active plan for its scope.
	states := []kc.WikiMapActiveState{{Key: "wiki-map-active", TenantID: "t1", DatasetID: "kb1", DocumentID: "d1",
		Payload: []byte(`{"plan":[{"slug":"alpha","page_type":"entity"}]}`)}}
	err = replaceDirtyWikiProducts(t.Context(), knowledge_compile.WikiDirtyRequest{TenantID: "t1", DatasetID: "kb1", DocumentID: "d1", Revision: 3, Owner: "worker"},
		rows, []string{"entity/alpha"}, nil, states, false)
	if !errors.Is(err, qdrant.ErrStoreMissing) {
		t.Fatalf("err = %v; want ErrStoreMissing", err)
	}
	if len(puts) != 0 || strings.Contains(strings.Join(puts, ","), "chunks_") {
		t.Fatalf("creates %v; want none", puts)
	}
}
