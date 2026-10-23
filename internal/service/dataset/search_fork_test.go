package dataset

import (
	"errors"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/service"
)

// SearchDatasets refuses a fork-profile dataset by name after the access
// check and before any model is resolved (plan q1d3 v4 C12); a dataset
// without a profile goes on to upstream's own checks.
func TestSearchDatasetsRefusesForkProfileDatasets(t *testing.T) {
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	valid := string(entity.StatusValid)
	for _, kb := range []*entity.Knowledgebase{
		{ID: "kb-fork", TenantID: "user-1", Name: "fork", EmbdID: "embed@x", Permission: string(entity.TenantPermissionMe), CreatedBy: "user-1",
			ParserID: string(entity.ParserTypeNaive), ParserConfig: entity.JSONMap{}, Status: &valid},
		{ID: "kb-plain", TenantID: "user-1", Name: "plain", EmbdID: "embed@x", Permission: string(entity.TenantPermissionMe), CreatedBy: "user-1",
			ParserID: string(entity.ParserTypeNaive), ParserConfig: entity.JSONMap{}, Status: &valid},
	} {
		if err := db.Create(kb).Error; err != nil {
			t.Fatal(err)
		}
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-fork", Profile: "fork", ParserConfig: entity.JSONMap{}}).Error; err != nil {
		t.Fatal(err)
	}
	ensureDatasetTestMembership(t, "user-1", "user-1", "owner")
	svc := NewDatasetService()
	req := &service.SearchDatasetsRequest{Question: "q", DatasetIDs: []string{"kb-plain", "kb-fork"}}
	_, err := svc.SearchDatasets(t.Context(), req, "user-1")
	if !errors.Is(err, dao.ErrForkRetrieval) {
		t.Fatalf("error %v, want ErrForkRetrieval", err)
	}
	// Access precedes the guard: a dataset the user cannot read answers upstream's denial.
	_, err = svc.SearchDatasets(t.Context(), &service.SearchDatasetsRequest{Question: "q", DatasetIDs: []string{"kb-fork"}}, "user-2")
	if err == nil || errors.Is(err, dao.ErrForkRetrieval) {
		t.Fatalf("error %v, want the access denial before the guard", err)
	}
	// Without a profile the request passes the guard.
	_, err = svc.SearchDatasets(t.Context(), &service.SearchDatasetsRequest{Question: "q", DatasetIDs: []string{"kb-plain"}}, "user-1")
	if errors.Is(err, dao.ErrForkRetrieval) {
		t.Fatalf("a dataset without a profile was refused: %v", err)
	}
}
