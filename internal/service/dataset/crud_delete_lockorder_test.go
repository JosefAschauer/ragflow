package dataset

import (
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/dao/locktest"
	"ragflow/internal/entity"
	"ragflow/internal/storage"
)

// TestDeleteDatasetFollowsTheL18LockOrder pins rebase invariant L18's lock
// order in dataset delete (review_f_d finding 1): the knowledgebase row is
// deleted before the fork rows (profile, inventory, document configs), as
// InsertDocument takes the knowledgebase row before the profile row. With the
// fork rows first, an upload racing the delete deadlocks on MySQL and the
// delete can be the victim after its objects are gone.
func TestDeleteDatasetFollowsTheL18LockOrder(t *testing.T) {
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertDatasetUpdateKB(t, "kb-1", "tenant-1", "Dataset")
	for _, q := range [][]interface{}{
		{"INSERT INTO fork_dataset_profile (kb_id, profile) VALUES (?, ?)", "kb-1", entity.ForkProfileV1},
		{"INSERT INTO fork_document_config (doc_id, kb_id, parser_config) VALUES (?, ?, ?)", "doc-1", "kb-1", "{}"},
		{"INSERT INTO fork_object_inventory (doc_id, kb_id, bucket, object_key, task_id) VALUES (?, ?, ?, ?, ?)", "doc-1", "kb-1", "kb-1", "k", "t"},
	} {
		if err := db.Exec(q[0].(string), q[1:]...).Error; err != nil {
			t.Fatal(err)
		}
	}
	factory := storage.GetStorageFactory()
	previous := factory.GetStorage()
	factory.SetStorage(storage.NewMemoryStorage())
	t.Cleanup(func() { factory.SetStorage(previous) })
	kb, err := dao.NewKnowledgebaseDAO().GetByID(t.Context(), db, "kb-1")
	if err != nil {
		t.Fatal(err)
	}
	locks := locktest.Record(t, db)
	if err := testDatasetUpdateService(t).deleteDataset(t.Context(), "tenant-1", kb); err != nil {
		t.Fatal(err)
	}
	locks.AssertSequence(t, "knowledgebase", "fork_dataset_profile", "fork_object_inventory", "fork_document_config")
	for _, table := range []string{"knowledgebase", "fork_dataset_profile", "fork_document_config", "fork_object_inventory"} {
		var left int64
		column := "kb_id"
		if table == "knowledgebase" {
			column = "id"
		}
		if err := db.Table(table).Where(column+" = ?", "kb-1").Count(&left).Error; err != nil || left != 0 {
			t.Fatalf("%s rows of the deleted dataset = %d, %v; want 0", table, left, err)
		}
	}
}
