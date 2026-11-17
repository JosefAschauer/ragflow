package dataset

import (
	"testing"

	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
	"ragflow/internal/forksettings/validate"
)

// TestCreateForkDatasetWritesTheUserID pins the fork create's user_id: the
// creator, as upstream's create writes it (#21914), so upstream readers of the
// resource owner find the dataset.
func TestCreateForkDatasetWritesTheUserID(t *testing.T) {
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertCreateDatasetTenant(t, "tenant-1")
	svc := testDatasetCreateService(t)
	svc.docEngine = qdrantTypedDocEngine{}
	forkmodetest.On(t)
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{createAnswer(t, `{"name":"ds-fork"}`, `{}`)}})
	result, err := svc.CreateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "tenant-1", nil, []byte(`{"name":"ds-fork"}`))
	if err != nil {
		t.Fatalf("CreateForkDataset = %v", err)
	}
	var kb entity.Knowledgebase
	if err := db.Where("id = ?", result["id"]).Take(&kb).Error; err != nil {
		t.Fatal(err)
	}
	if kb.UserID != "tenant-1" {
		t.Fatalf("knowledgebase.user_id = %q; want tenant-1", kb.UserID)
	}
}
