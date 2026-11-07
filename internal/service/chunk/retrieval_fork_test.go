package chunk

import (
	"context"
	"errors"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/engine/types"
	"ragflow/internal/entity"
	"ragflow/internal/permission"
	"ragflow/internal/service"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

// refusingEngine fails the test when any search reaches the document engine.
type refusingEngine struct {
	parseTestDocEngine
	t *testing.T
}

func (e *refusingEngine) Search(context.Context, *types.SearchRequest) (*types.SearchResult, error) {
	e.t.Fatal("a refused retrieval reached the document engine")
	return nil, nil
}

// RetrievalTest refuses a fork-profile dataset by name after the ownership
// check and before any model or engine call (plan q1d3 v4 C4, C12); the
// mindmap and search-bot routes answer this error with their own codes.
func TestRetrievalTestRefusesForkProfileDatasets(t *testing.T) {
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	if err := db.AutoMigrate(&entity.UserTenant{}, &entity.Knowledgebase{}, &entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	pushChunkTestDB(t, db)
	valid := string(entity.StatusValid)
	if err := db.Create(&entity.UserTenant{ID: "ut-1", UserID: "user-1", TenantID: "user-1", Role: "owner", Status: &valid}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.Knowledgebase{ID: "kb-fork", TenantID: "user-1", Name: "fork", EmbdID: "embed@x",
		Permission: string(entity.TenantPermissionMe), CreatedBy: "user-1", ParserID: string(entity.ParserTypeNaive),
		ParserConfig: entity.JSONMap{}, Status: &valid}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-fork", Profile: "fork", ParserConfig: entity.JSONMap{}}).Error; err != nil {
		t.Fatal(err)
	}
	svc := &ChunkService{docEngine: &refusingEngine{t: t}, kbDAO: dao.NewKnowledgebaseDAO(),
		forkGuard: dao.NewForkGuard(dao.ErrForkRetrieval)}
	owner := permission.WithIdentity(t.Context(), "user-1", "user-1")
	_, err = svc.RetrievalTest(owner, &service.RetrievalTestRequest{Datasets: []string{"kb-fork"}, Question: "q"})
	if !errors.Is(err, dao.ErrForkRetrieval) {
		t.Fatalf("error %v, want ErrForkRetrieval", err)
	}
	// Ownership precedes the guard.
	stranger := permission.WithIdentity(t.Context(), "user-2", "user-2")
	_, err = svc.RetrievalTest(stranger, &service.RetrievalTestRequest{Datasets: []string{"kb-fork"}, Question: "q"})
	if err == nil || errors.Is(err, dao.ErrForkRetrieval) || errors.Is(err, permission.ErrUnauthenticated) ||
		err.Error() != "Resource not found" {
		t.Fatalf("error %v, want the hidden ownership denial before the guard", err)
	}
	// The empty question answers before any guard, as in the fork.
	if _, err := svc.RetrievalTest(owner, &service.RetrievalTestRequest{Datasets: []string{"kb-fork"}}); err == nil || err.Error() != "question is required" {
		t.Fatalf("empty question = %v; want the question refusal before any guard", err)
	}
}
