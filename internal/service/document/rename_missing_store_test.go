package document

import (
	"context"
	"io"
	"net/http"
	"net/http/httptest"
	"sync"
	"testing"

	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"
)

// missingStoreQdrant is a qdrant-typed engine whose UpdateChunks is the real
// upstream chunk store over a server where no collection exists.
type missingStoreQdrant struct {
	probelessQdrant
	store *qdrant.ChunkStore
}

func (e *missingStoreQdrant) UpdateChunks(ctx context.Context, condition, newValue map[string]interface{}, baseName, datasetID string) error {
	return e.store.UpdateChunks(ctx, condition, newValue, baseName, datasetID)
}

// F6: renaming a document of an upstream dataset whose collection does not
// exist yet (before the first parse) succeeds: the store's update is a no-op
// on a missing collection, so the SQL rename stands, and nothing is written
// to Qdrant.
func TestRenameStandsWhenTheUpstreamStoreIsMissing(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	if err := f.db.Where("kb_id = ?", "kb-1").Delete(&entity.ForkDatasetProfile{}).Error; err != nil {
		t.Fatal(err)
	}
	var mu sync.Mutex
	var writes []string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = io.Copy(io.Discard, r.Body)
		if r.Method != http.MethodGet {
			mu.Lock()
			writes = append(writes, r.Method+" "+r.URL.Path)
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
	f.svc.docEngine = &missingStoreQdrant{store: qdrant.NewChunkStore(client)}
	doc, err := f.svc.documentDAO.GetByID(t.Context(), f.db, "doc-1")
	if err != nil {
		t.Fatal(err)
	}
	if err := f.svc.updateDocumentNameOnly(t.Context(), doc, &entity.Knowledgebase{ID: doc.KbID, TenantID: "tenant-1"}, "renamed.pdf"); err != nil {
		t.Fatalf("rename = %v; want the SQL rename to stand", err)
	}
	after, err := f.svc.documentDAO.GetByID(t.Context(), f.db, "doc-1")
	if err != nil || *after.Name != "renamed.pdf" {
		t.Fatalf("document %v, %v; want renamed.pdf", after, err)
	}
	if len(writes) != 0 {
		t.Fatalf("writes to qdrant %v; want none", writes)
	}
}
