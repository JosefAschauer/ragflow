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

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

// The runtime adapter (the agentic runtime's retriever) searches through the
// production adapter, whose guard refuses a fork-profile dataset by name
// before any model is resolved (plan q1d3 v4 C1).
func TestRuntimeAdapterCarriesTheForkRefusal(t *testing.T) {
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	if err := db.AutoMigrate(&entity.Knowledgebase{}, &entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	valid := string(entity.StatusValid)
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
	adapter := agenttool.NewNLPRetrievalAdapterFromDeps(nil, nil, func(context.Context, string, entity.ModelType, string) (modelModule.ModelDriver, string, *modelModule.APIConfig, int, error) {
		t.Fatal("a refused retrieval resolved a model")
		return nil, "", nil, 0, nil
	}, nil)
	_, err = NewRuntimeAdapter(adapter).Search(t.Context(), nil, agentrunt.RetrievalRequest{Query: "q", DatasetIDs: []string{"kb-fork"}, TenantID: "tenant-1"})
	if !errors.Is(err, dao.ErrForkRetrieval) {
		t.Fatalf("error %v, want ErrForkRetrieval", err)
	}
}
