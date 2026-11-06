package dataset

import (
	"context"
	"fmt"
	"strings"
	"testing"

	"gorm.io/gorm"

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

// TestDeleteDatasetFollowsTheL18LockOrder pins rebase invariant L18's lock
// order in dataset delete (review_f_d finding 1, review_f_d_fix finding 6):
// the document rows, the knowledgebase row, then the fork rows (profile,
// inventory, document configs), as InsertDocument takes the knowledgebase row
// before the profile row and a single document delete takes the document row
// before the knowledgebase row. With the fork rows first, an upload racing
// the delete deadlocks on MySQL and the delete can be the victim after its
// objects are gone.
func TestDeleteDatasetFollowsTheL18LockOrder(t *testing.T) {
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
	// The visual-graph task delete comes after every ranked row, as the fork
	// dataset update writes the marker after the knowledgebase and profile rows.
	var writes []string
	record := func(tx *gorm.DB) {
		table := tx.Statement.Table
		if table == "task" && strings.Contains(fmt.Sprint(tx.Statement.Vars...), "visual_graph") {
			table = "visual_graph task"
		}
		writes = append(writes, table)
	}
	if err := db.Callback().Delete().After("gorm:delete").Register("test:vg-writes", record); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Callback().Delete().Remove("test:vg-writes") })
	if err := testDatasetUpdateService(t).deleteDataset(t.Context(), kb); err != nil {
		t.Fatal(err)
	}
	locks.AssertSequence(t, "document", "knowledgebase", "fork_dataset_profile", "fork_object_inventory", "fork_document_config")
	lastVG, lastRanked := -1, -1
	for i, table := range writes {
		switch table {
		case "visual_graph task":
			lastVG = i
		case "document", "knowledgebase", "fork_dataset_profile", "fork_object_inventory", "fork_document_config":
			lastRanked = i
		}
	}
	firstVG := -1
	for i, table := range writes {
		if table == "visual_graph task" {
			firstVG = i
			break
		}
	}
	if lastVG < 0 || firstVG < lastRanked {
		t.Fatalf("deletes in order %v; want the visual-graph task delete after every ranked row", writes)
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
