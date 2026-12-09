//go:build integration

package dataset

import (
	"context"
	"sync"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"
	"ragflow/internal/service"
	"ragflow/internal/storage"

	"gorm.io/gorm"
)

// TestDatasetDeleteRacingAnEventWriterLeavesNoLogOnMySQL is P3 (DX, R4): an
// ingestion event writer locks its task row and then inserts the log row
// (insertEventOnDB). A dataset delete locks the task rows after the document
// rows (L18) and deletes the logs and the tasks in the same transaction. On
// MySQL the two neither deadlock nor leave a log row of a deleted task:
//   - a writer holding the task row makes the delete wait, and its row is
//     deleted with the task;
//   - a writer arriving after the delete removed the logs waits for the
//     delete's task lock, then finds the task gone and writes nothing;
//   - a writer after the commit finds the task gone and writes nothing.
//
// It runs on the MySQL server of FORKQUERY_TEST_MYSQL_DSN (mysqltest.Open),
// never the lab's database.
func TestDatasetDeleteRacingAnEventWriterLeavesNoLogOnMySQL(t *testing.T) {
	db := mysqltest.Open(t, "wp17_p3_event_writer", "")
	if err := db.AutoMigrate(serviceTestModels()...); err != nil {
		t.Fatal(err)
	}
	pushServiceDB(t, db)
	insertDatasetUpdateKB(t, "kb-1", "tenant-1", "Dataset")
	if err := db.Exec("INSERT INTO document (id, kb_id, name, parser_id, parser_config, type, created_by, suffix, location) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", "doc-1", "kb-1", "Document", "general", "{}", "pdf", "tenant-1", "pdf", "").Error; err != nil {
		t.Fatal(err)
	}
	// A settled task: no stop phase to wait for, only the row transaction.
	if err := db.Create(&entity.IngestionTask{ID: "task-1", UserID: "tenant-1", DocumentID: "doc-1", DatasetID: "kb-1", Status: common.COMPLETED}).Error; err != nil {
		t.Fatal(err)
	}
	factory := storage.GetStorageFactory()
	previous := factory.GetStorage()
	factory.SetStorage(storage.NewMemoryStorage())
	t.Cleanup(func() { factory.SetStorage(previous) })
	kb, err := dao.NewKnowledgebaseDAO().GetByID(t.Context(), db, "kb-1")
	if err != nil {
		t.Fatal(err)
	}
	logRows := func() int64 {
		t.Helper()
		var n int64
		if err := db.Model(&entity.IngestionTaskLog{}).Where("task_id = ?", "task-1").Count(&n).Error; err != nil {
			t.Fatal(err)
		}
		return n
	}

	// Once the delete has removed the logs, a second writer starts; the
	// delete holds there until the test has seen whether that writer waits.
	var (
		once      sync.Once
		bStarted  = make(chan struct{})
		bDone     = make(chan struct{})
		bErr      error
		observed  = make(chan struct{})
		closeOnce sync.Once
	)
	release := func() { closeOnce.Do(func() { close(observed) }) }
	t.Cleanup(release)
	const callback = "test:p3-second-writer"
	if err := db.Callback().Delete().After("gorm:delete").Register(callback, func(tx *gorm.DB) {
		if tx.Error != nil || tx.Statement.Table != "ingestion_task_log" {
			return
		}
		once.Do(func() {
			go func() {
				defer close(bDone)
				bErr = service.NewIngestionTaskService().RecordMessage(context.Background(), "run-2", "task-1", "event during the delete")
			}()
			close(bStarted)
			select {
			case <-observed:
			case <-time.After(60 * time.Second):
			}
		})
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Callback().Delete().Remove(callback) })

	// The first writer holds the task row and has inserted its log row.
	writer := db.Begin()
	if writer.Error != nil {
		t.Fatal(writer.Error)
	}
	defer writer.Rollback()
	if _, err := dao.NewIngestionTaskDAO().GetByIDForUpdate(t.Context(), writer, "task-1"); err != nil {
		t.Fatal(err)
	}
	if err := writer.Create(&entity.IngestionTaskLog{TaskID: "task-1", Checkpoint: entity.JSONMap{}}).Error; err != nil {
		t.Fatal(err)
	}

	done := make(chan error, 1)
	go func() {
		_, err := testDatasetUpdateService(t).deleteDataset(t.Context(), kb)
		done <- err
	}()
	if !mysqltest.AwaitLockWait(t, db, nil) {
		t.Fatal("the delete did not wait for the first writer's task row")
	}
	if err := writer.Commit().Error; err != nil {
		t.Fatalf("writer commit: %v", err)
	}
	select {
	case <-bStarted:
	case err := <-done:
		t.Fatalf("delete finished (%v) without removing the task logs", err)
	case <-time.After(30 * time.Second):
		t.Fatal("the delete did not reach the task log delete")
	}
	secondWaited := mysqltest.AwaitLockWait(t, db, bDone)
	release()
	if err := <-done; err != nil {
		t.Fatalf("delete racing the writers = %v; want it to finish", err)
	}
	<-bDone
	if !secondWaited {
		t.Error("the second writer did not wait for the delete's task lock")
	}
	if bErr != nil {
		t.Errorf("second writer = %v; want its event dropped", bErr)
	}
	if n := logRows(); n != 0 {
		t.Fatalf("log rows of the deleted task = %d; want 0", n)
	}

	// A writer after the commit finds the task gone and writes nothing.
	if err := service.NewIngestionTaskService().RecordMessage(t.Context(), "run-3", "task-1", "late worker event"); err != nil {
		t.Fatalf("late event = %v; want it dropped", err)
	}
	if n := logRows(); n != 0 {
		t.Fatalf("log rows after a late event = %d; want 0", n)
	}
}
