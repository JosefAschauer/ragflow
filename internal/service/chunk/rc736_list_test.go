package chunk

import (
	"context"
	"reflect"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/engine/types"
	"ragflow/internal/service"
)

// notServingEngine has the named list read and answers served=false, as the
// router does for a dataset without a fork profile.
type notServingEngine struct {
	listChunksSearchEngine
	listed *types.DocumentChunkList
}

func (e *notServingEngine) ListDocumentChunks(_ context.Context, q types.DocumentChunkList) (*types.SearchResult, bool, error) {
	e.listed = &q
	return nil, false, nil
}

func (e *notServingEngine) FindDocumentImageOwner(context.Context, types.DocumentImageOwner) (string, bool, error) {
	return "", false, nil
}

func (e *notServingEngine) DatasetGraph(context.Context, types.DatasetGraphRow) (*types.SearchResult, bool, error) {
	return nil, false, nil
}

// L14c: when the engine does not serve the named read, List runs its existing
// Search with the request it built before the named read existed.
func TestRC736L14c_NotServedFallsBackToTheUnchangedSearch(t *testing.T) {
	db := setupChunkTestDB(t)
	pushChunkTestDB(t, db)
	userID, tenantID, datasetID, documentID := "user-1", "tenant-1", "kb-1", "doc-1"
	insertChunkTestUserTenant(t, userID, tenantID)
	insertChunkTestKB(t, datasetID, tenantID)
	insertChunkTestDoc(t, documentID, datasetID)
	ctx := chunkTestContext(t, userID, tenantID)
	page, size := 2, 5
	req := &service.ListChunksRequest{DatasetID: datasetID, DocID: documentID, Page: &page, Size: &size,
		ChunkIDs: []string{"c1"}, ChunkIDPrefix: " AB "}
	newService := func(e engine.DocEngine) *ChunkService {
		return &ChunkService{docEngine: e, kbDAO: dao.NewKnowledgebaseDAO(), documentDAO: dao.NewDocumentDAO()}
	}

	plain := &listChunksSearchEngine{}
	if _, err := newService(plain).List(ctx, req); err != nil {
		t.Fatal(err)
	}
	fake := &notServingEngine{}
	if _, err := newService(fake).List(ctx, req); err != nil {
		t.Fatal(err)
	}
	if plain.searchReq == nil || plain.searchReq.OrderBy == nil {
		t.Fatalf("plain request %+v; want one with its OrderBy", plain.searchReq)
	}
	if !reflect.DeepEqual(fake.searchReq, plain.searchReq) {
		t.Fatalf("fallback request %+v; want today's %+v", fake.searchReq, plain.searchReq)
	}
	want := types.DocumentChunkList{IndexName: "ragflow_" + tenantID, DatasetID: datasetID, DocID: documentID,
		ChunkIDs: []string{"c1"}, IDPrefix: "ab", Offset: 5, Limit: 5, Fields: plain.searchReq.SelectFields}
	if fake.listed == nil || !reflect.DeepEqual(*fake.listed, want) {
		t.Fatalf("named read %+v; want %+v", fake.listed, want)
	}
}
