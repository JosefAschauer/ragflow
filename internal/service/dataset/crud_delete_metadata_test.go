package dataset

import (
	"context"
	"fmt"
	"testing"

	"ragflow/internal/entity"
)

// recordingMetadataEngine embeds fakeChatDocEngine and records the metadata
// delete condition passed to the engine, so the regression test can assert on
// it without a database.
type recordingMetadataEngine struct {
	fakeChatDocEngine
	cond   map[string]interface{}
	tenant string
}

func (e *recordingMetadataEngine) DeleteMetadata(_ context.Context, cond map[string]interface{}, tenantID string) (int64, error) {
	e.cond, e.tenant = cond, tenantID
	return 0, nil
}

// TestDeleteDatasetEngineDataDeletesMetadataByDataset pins the condition sent
// to the engine when a dataset is deleted: the dataset's document ids under
// id, the one condition the Qdrant metadata store accepts (its
// parseMetadataCondition refuses a kb_id-only filter; review_d15_plan_r1 F1),
// and a failure fails the delete. rc3 selects by kb_id instead; the lab keeps
// the id list (d15_rc3_merge_log.md, crud.go h6).
func TestDeleteDatasetEngineDataDeletesMetadataByDataset(t *testing.T) {
	eng := &recordingMetadataEngine{}
	svc := &DatasetService{docEngine: eng}
	if err := svc.deleteDatasetEngineData(context.Background(), &entity.Knowledgebase{ID: "kb-1", TenantID: "tenant-1"}, []string{"doc-1", "doc-2"}); err != nil {
		t.Fatal(err)
	}
	if got := fmt.Sprint(eng.cond["id"]); got != "[doc-1 doc-2]" || len(eng.cond) != 1 {
		t.Fatalf("metadata condition = %v, want only id [doc-1 doc-2]", eng.cond)
	}
	if eng.tenant != "tenant-1" {
		t.Fatalf("metadata delete tenant = %q, want tenant-1", eng.tenant)
	}
}
