package retrievalbridge

import (
	"context"
	"errors"
	"testing"

	agentrunt "ragflow/internal/agent/runtime"
	agenttool "ragflow/internal/agent/tool"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	modelModule "ragflow/internal/entity/models"
	forkretrieval "ragflow/internal/forkquery/retrieval"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

// The runtime adapter (the agentic runtime's retriever) searches through the
// production adapter: without the query workers it refuses a fork-profile
// dataset by name before any model is resolved (plan q1d3 v4 C1); with them
// the fork retrieval serves it (WP3 P2).
func TestRuntimeAdapterCarriesTheForkRefusal(t *testing.T) {
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	if err := db.AutoMigrate(&entity.Knowledgebase{}, &entity.ForkDatasetProfile{}, &entity.UserTenant{}); err != nil {
		t.Fatal(err)
	}
	valid := string(entity.StatusValid)
	// The fork convention: tenant-1's owner is the user tenant-1.
	if err := db.Create(&entity.UserTenant{ID: "tenant-1-owner", UserID: "tenant-1", TenantID: "tenant-1", Role: "owner",
		InvitedBy: "tenant-1", Status: &valid}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.Knowledgebase{ID: "kb-fork", TenantID: "tenant-1", Name: "fork", EmbdID: "embed@x",
		Permission: string(entity.TenantPermissionMe), CreatedBy: "tenant-1", ParserID: string(entity.ParserTypeNaive),
		ParserConfig: entity.JSONMap{}, Status: &valid}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-fork", Profile: "fork", ParserConfig: entity.JSONMap{}}).Error; err != nil {
		t.Fatal(err)
	}
	previous := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previous })
	refused := func() { t.Fatal("a refused retrieval resolved a model") }
	adapter := agenttool.NewNLPRetrievalAdapterFromDeps(nil, nil, agenttool.RetrievalModelConstructors{
		Embedding: func(context.Context, *entity.Knowledgebase) (*modelModule.EmbeddingModel, error) {
			refused()
			return nil, nil
		},
		Chat:   func(context.Context, string, string) (*modelModule.ChatModel, error) { refused(); return nil, nil },
		Rerank: func(context.Context, string, string) (*modelModule.RerankModel, error) { refused(); return nil, nil },
	}, nil)
	state := agentrunt.NewCanvasState("run-fork", "session-fork")
	state.Sys["tenant_id"] = "tenant-1"
	state.Sys["user_id"] = "tenant-1"
	_, err = NewRuntimeAdapter(adapter).Search(agentrunt.WithState(t.Context(), state), nil, agentrunt.RetrievalRequest{Query: "q", DatasetIDs: []string{"kb-fork"}, TenantID: "tenant-1"})
	if !errors.Is(err, dao.ErrForkRetrieval) {
		t.Fatalf("error %v, want ErrForkRetrieval", err)
	}
	served := &servingForkRetrieval{}
	adapter.SetForkRetrieval(served)
	chunks, err := NewRuntimeAdapter(adapter).Search(agentrunt.WithState(t.Context(), state), nil, agentrunt.RetrievalRequest{Query: "q", DatasetIDs: []string{"kb-fork"}, TenantID: "tenant-1"})
	if err != nil || len(chunks) != 1 || chunks[0].ID != "c1" || chunks[0].CitedContent != "cited" || served.calls != 1 {
		t.Fatalf("served: chunks %+v, error %v, fork calls %d", chunks, err, served.calls)
	}
}

// servingForkRetrieval answers one engine-named chunk.
type servingForkRetrieval struct{ calls int }

func (s *servingForkRetrieval) Retrieve(context.Context, forkretrieval.Request) (*forkretrieval.Result, error) {
	s.calls++
	return &forkretrieval.Result{Chunks: []map[string]any{{"chunk_id": "c1", "content_with_weight": "page",
		"cited_content_with_weight": "cited", "doc_id": "d1", "kb_id": "kb-fork"}}, Total: 1}, nil
}
