package service

import (
	"errors"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/testutil"

	"gorm.io/gorm"
)

// TestCompleteTaskRetriesThenReturnsNotFound pins P7 of the lock-order design
// (R2-4 diagnosis, step 3): when the task row is gone (an admin user delete
// removed it), completeTask reads it once per attempt, three attempts, runs
// no status update, and returns common.ErrTaskNotFound: a missing row is not
// a terminal transition, so the worker cannot complete the parse, and the
// delete must not remove a running task.
func TestCompleteTaskRetriesThenReturnsNotFound(t *testing.T) {
	db := testutil.SetupTestDB(t)
	cleanup := testutil.ReplaceDBForTest(t, db)
	defer cleanup()
	_, _, _, taskID := testutil.SeedTestData(t, db)
	if err := db.Where("id = ?", taskID).Delete(&entity.IngestionTask{}).Error; err != nil {
		t.Fatal(err)
	}
	reads, updates := 0, 0
	const name = "test:complete-task-statements"
	for _, err := range []error{
		db.Callback().Query().Before("gorm:query").Register(name, func(tx *gorm.DB) {
			if tx.Statement.Table == "ingestion_task" {
				reads++
			}
		}),
		db.Callback().Update().Before("gorm:update").Register(name, func(tx *gorm.DB) {
			if tx.Statement.Table == "ingestion_task" {
				updates++
			}
		}),
	} {
		if err != nil {
			t.Fatal(err)
		}
	}
	t.Cleanup(func() {
		_ = db.Callback().Query().Remove(name)
		_ = db.Callback().Update().Remove(name)
	})

	err := newUnitIngestor("test", 1, []string{"pdf"}).completeTask(t.Context(), taskID, nil)
	if !errors.Is(err, common.ErrTaskNotFound) {
		t.Fatalf("completeTask = %v; want common.ErrTaskNotFound", err)
	}
	if reads != 3 || updates != 0 {
		t.Fatalf("ingestion_task reads = %d, updates = %d; want 3 reads (one GetTask per attempt) and no update", reads, updates)
	}
}
