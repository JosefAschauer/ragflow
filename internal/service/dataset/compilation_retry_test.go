package dataset

import (
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/knowledge_compile"
)

// T14, service half (RC-649 U3a W12): POST /datasets/:id/compilation/retry is
// gated by the dataset update grant. A denied user changes nothing; the owner
// re-arms a failed dataset; a retry of a dataset that is not failed is a
// success with no change.
func TestRetryDatasetCompilationGateAndRearm(t *testing.T) {
	db := setupCompilationStatusTestDB(t)
	previous := knowledge_compile.DefaultPublisher()
	knowledge_compile.SetScheduler(nil)
	knowledge_compile.InitializePublisher(db, nil)
	t.Cleanup(func() { knowledge_compile.SetScheduler(previous) })
	insertCompilationOwnerKB(t, "kb-failed", "user-1")
	if err := db.Create(&entity.KnowledgeCompileDataset{
		DatasetID:     "kb-failed",
		TenantID:      "user-1",
		State:         entity.DatasetStateFailed,
		ClaimAttempts: 3,
		ErrorMsg:      "failed after 3 attempts: boom",
	}).Error; err != nil {
		t.Fatal(err)
	}
	row := func() entity.KnowledgeCompileDataset {
		t.Helper()
		var r entity.KnowledgeCompileDataset
		if err := dao.DB.Where("dataset_id = ?", "kb-failed").Take(&r).Error; err != nil {
			t.Fatal(err)
		}
		return r
	}
	svc := testCompilationStatusService()

	// The gate hides a denied dataset as not found (NormalizeHidden), as the
	// route it is copied from does.
	if res, code, err := svc.RetryDatasetCompilation(withDatasetTestContext(t.Context(), "user-2", "user-1"), "kb-failed"); err == nil || code != common.CodeNotFound {
		t.Fatalf("retry by another user = %+v, code %d, err %v; want hidden as not found", res, code, err)
	}
	if r := row(); r.State != entity.DatasetStateFailed || r.ClaimAttempts != 3 {
		t.Fatalf("after the denied retry: state %q attempts %d, want failed and 3", r.State, r.ClaimAttempts)
	}

	owner := withDatasetTestContext(t.Context(), "user-1", "user-1")
	res, code, err := svc.RetryDatasetCompilation(owner, "kb-failed")
	if err != nil || code != common.CodeSuccess || !res.Rearmed {
		t.Fatalf("owner retry = %+v, code %d, err %v; want re-armed", res, code, err)
	}
	if r := row(); r.State != entity.DatasetStatePending || r.ClaimAttempts != 0 || r.ErrorMsg == "" {
		t.Fatalf("after the retry: state %q attempts %d error %q; want pending, 0, the kept error", r.State, r.ClaimAttempts, r.ErrorMsg)
	}

	res, code, err = svc.RetryDatasetCompilation(owner, "kb-failed")
	if err != nil || code != common.CodeSuccess || res.Rearmed {
		t.Fatalf("retry of a pending dataset = %+v, code %d, err %v; want success without a re-arm", res, code, err)
	}
	if r := row(); r.State != entity.DatasetStatePending || r.ClaimAttempts != 0 {
		t.Fatalf("after the second retry: state %q attempts %d, want unchanged", r.State, r.ClaimAttempts)
	}
}
