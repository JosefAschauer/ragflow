package nlp

import (
	"context"
	"errors"
	"testing"

	"ragflow/internal/dao"
	modelModule "ragflow/internal/entity/models"

	"gorm.io/gorm"
)

// Search is the backstop (plan q1d3 v4 C12): a fork-profile dataset is refused
// by name before the query is embedded or the engine is reached; the empty
// question answers before it.
func TestRetrievalSearchBackstopRefusesForkProfileDatasets(t *testing.T) {
	engine := &retrievalCountEngine{}
	service := NewRetrievalService(engine, nil)
	var guarded [][]string
	service.SetForkGuard(func(_ context.Context, _ *gorm.DB, kbIDs []string) error {
		guarded = append(guarded, kbIDs)
		return dao.ErrForkRetrieval
	})
	_, err := service.Retrieval(t.Context(), &RetrievalRequest{Question: "q", KbIDs: []string{"kb-fork"}, TenantIDs: []string{"t"},
		EmbeddingModel: &modelModule.EmbeddingModel{}})
	if !errors.Is(err, dao.ErrForkRetrieval) {
		t.Fatalf("error %v, want ErrForkRetrieval", err)
	}
	if len(guarded) != 1 || len(guarded[0]) != 1 || guarded[0][0] != "kb-fork" {
		t.Fatalf("guard saw %v", guarded)
	}
	if len(engine.searchLimits) != 0 {
		t.Fatalf("the engine was searched %d times", len(engine.searchLimits))
	}
	if _, err := service.Retrieval(t.Context(), &RetrievalRequest{KbIDs: []string{"kb-fork"}}); err != nil || len(guarded) != 1 {
		t.Fatalf("empty question: %v, guard calls %d", err, len(guarded))
	}
	// A service without a guard refuses to search at all: never a silent skip.
	service.SetForkGuard(nil)
	if _, err := service.Search(t.Context(), &RetrievalSearchRequest{Question: "q", KbIDs: []string{"kb"}}); err == nil {
		t.Fatal("a service without a fork guard searched")
	}
}
