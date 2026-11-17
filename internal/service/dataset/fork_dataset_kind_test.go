package dataset

import (
	"testing"

	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
)

// ForkDataset is the per-dataset kind the update and the embedding check
// route by (unit 7 D1): the profile in fork mode; off fork mode false without
// a fork-table statement.
func TestDatasetForkDatasetFollowsTheProfile(t *testing.T) {
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-fork", Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	forkmodetest.On(t)
	svc := &DatasetService{}
	for id, want := range map[string]bool{"kb-fork": true, "kb-up": false} {
		if got, err := svc.ForkDataset(t.Context(), id); err != nil || got != want {
			t.Errorf("ForkDataset(%s) = %v, %v; want %v", id, got, err, want)
		}
	}
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, db)
	if got, err := svc.ForkDataset(t.Context(), "kb-fork"); err != nil || got {
		t.Errorf("off fork mode: %v, %v; want false", got, err)
	}
}
