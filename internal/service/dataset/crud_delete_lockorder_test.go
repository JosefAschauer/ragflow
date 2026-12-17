package dataset

import (
	"context"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/dao/locktest"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/storage"
)

type freeRunLock struct{}

func (freeRunLock) AcquireWithin(context.Context) (bool, error) { return true, nil }
func (freeRunLock) Renew(context.Context) bool                  { return true }
func (freeRunLock) Release(context.Context) bool                { return true }

type noopForkPurger struct{}

func (noopForkPurger) PurgeDocument(context.Context, string, string, string) error { return nil }

// TestDeleteDatasetFollowsTheLockOrder pins the lock order of rebase
// invariant L18 in dataset delete (review_f_d finding 1, review_f_d_fix
// finding 6, lock-order design P3): the document rows, the knowledgebase row,
// the fork rows (profile, inventory, document configs), then the task rows
// (the documents' tasks and the visual-graph rows), as InsertDocument takes
// the knowledgebase row before the profile row and a single document delete
// takes the document row before the knowledgebase row. With the fork rows
// first, an upload racing the delete deadlocks on MySQL and the delete can be
// the victim after its objects are gone. The purge token bump before it is
// its own transaction on the task table alone.
func TestDeleteDatasetFollowsTheLockOrder(t *testing.T) {
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertDatasetUpdateKB(t, "kb-1", "tenant-1", "Dataset")
	if err := db.Create(&entity.Document{ID: "doc-1", KbID: "kb-1", ParserID: "general", ParserConfig: entity.JSONMap{},
		Type: "pdf", CreatedBy: "tenant-1", Suffix: "pdf"}).Error; err != nil {
		t.Fatal(err)
	}
	for _, q := range [][]interface{}{
		{"INSERT INTO fork_dataset_profile (kb_id, profile) VALUES (?, ?)", "kb-1", entity.ForkProfileV1},
		{"INSERT INTO fork_document_config (doc_id, kb_id, parser_config) VALUES (?, ?, ?)", "doc-1", "kb-1", "{}"},
		{"INSERT INTO fork_object_inventory (doc_id, kb_id, bucket, object_key, task_id) VALUES (?, ?, ?, ?, ?)", "doc-1", "kb-1", "kb-1", "k", "t"},
		// The document's range-ledger row (the purge token bump writes the
		// dataset's visual-graph marker).
		{"INSERT INTO task (id, doc_id, task_type) VALUES (?, ?, ?)", "range-1", "doc-1", ""},
	} {
		if err := db.Exec(q[0].(string), q[1:]...).Error; err != nil {
			t.Fatal(err)
		}
	}
	factory := storage.GetStorageFactory()
	previous := factory.GetStorage()
	factory.SetStorage(storage.NewMemoryStorage())
	t.Cleanup(func() { factory.SetStorage(previous) })
	previousLocks, previousPurgers := forkrun.RunLocks, forkrun.Purgers
	forkrun.RunLocks = func(string, string) (forkrun.Lock, error) { return freeRunLock{}, nil }
	forkrun.Purgers = func() (forkrun.Purger, error) { return noopForkPurger{}, nil }
	t.Cleanup(func() { forkrun.RunLocks, forkrun.Purgers = previousLocks, previousPurgers })
	useDatasetVGKeys(t, db, true)
	kb, err := dao.NewKnowledgebaseDAO().GetByID(t.Context(), db, "kb-1")
	if err != nil {
		t.Fatal(err)
	}
	locks := locktest.Record(t, db)
	if _, err := testDatasetUpdateService(t).deleteDataset(t.Context(), kb); err != nil {
		t.Fatal(err)
	}
	// The dataset's ingestion tasks are locked and deleted after the document
	// rows (DX, R4: document rows before ingestion tasks, as the run-identity
	// paths take them).
	// RC-787: the delete lease is taken and confirmed in transactions of their
	// own, around the purge token bump; the scheduling row is the last lock of
	// the row transaction. RC-805: the take is phase 1 (kc) and, on a miss,
	// phase 2 (knowledgebase shared, then kc), each in its own transaction.
	locks.AssertSequences(t, []string{"knowledge_compile_docs"}, []string{"knowledgebase", "knowledge_compile_docs"}, []string{"task"}, []string{"knowledge_compile_docs"},
		[]string{"document", "ingestion_task", "knowledgebase", "fork_dataset_profile", "fork_object_inventory", "fork_document_config", "task", "knowledge_compile_docs"})
	var tasks int64
	if err := db.Table("task").Where("doc_id IN ?", []string{"doc-1", "kb-1"}).Count(&tasks).Error; err != nil || tasks != 0 {
		t.Fatalf("task rows of the deleted dataset = %d, %v; want 0", tasks, err)
	}
	for _, table := range []string{"document", "knowledgebase", "fork_dataset_profile", "fork_document_config", "fork_object_inventory"} {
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
