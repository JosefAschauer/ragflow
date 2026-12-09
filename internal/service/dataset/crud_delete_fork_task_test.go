package dataset

import (
	"errors"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/storage"

	"gorm.io/gorm"
)

// seedForkDatasetWithRunningTask seeds kb-1 with a fork profile, doc-1 (its
// object "tracked") and a RUNNING ingestion task with one log row.
func seedForkDatasetWithRunningTask(t *testing.T) (*gorm.DB, storage.Storage, *entity.Knowledgebase) {
	t.Helper()
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertDatasetUpdateKB(t, "kb-1", "tenant-1", "Dataset")
	if err := db.Exec("INSERT INTO document (id, kb_id, name, parser_id, parser_config, type, created_by, suffix, location) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", "doc-1", "kb-1", "Document", "naive", "{}", "pdf", "tenant-1", "pdf", "tracked").Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-1", Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.IngestionTask{ID: "task-1", UserID: "tenant-1", DocumentID: "doc-1", DatasetID: "kb-1", Status: common.RUNNING}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.IngestionTaskLog{TaskID: "task-1", Checkpoint: entity.JSONMap{}}).Error; err != nil {
		t.Fatal(err)
	}
	store := storage.NewMemoryStorage()
	if err := store.Put(t.Context(), "kb-1", "tracked", []byte("content")); err != nil {
		t.Fatal(err)
	}
	factory := storage.GetStorageFactory()
	previous := factory.GetStorage()
	factory.SetStorage(store)
	t.Cleanup(func() { factory.SetStorage(previous) })
	useDatasetVGKeys(t, db, true)
	kb, err := dao.NewKnowledgebaseDAO().GetByID(t.Context(), db, "kb-1")
	if err != nil {
		t.Fatal(err)
	}
	return db, store, kb
}

// P1 (DY, L24): a fork-profile dataset gets no stop phase. While a fork run
// holds a document's lease the delete is refused with nothing written: the
// RUNNING task keeps its status (no RequestStop, no forced STOPPED), its log
// row and the source object stay.
func TestDeleteForkDatasetWithALiveRunWritesNothing(t *testing.T) {
	db, store, kb := seedForkDatasetWithRunningTask(t)
	previousLocks := forkrun.RunLocks
	forkrun.RunLocks = func(string, string) (forkrun.Lock, error) { return busyRunLock{}, nil }
	t.Cleanup(func() { forkrun.RunLocks = previousLocks })

	svc := testDatasetUpdateService(t)
	svc.taskStopWait = 100 * time.Millisecond
	if _, err := svc.deleteDataset(t.Context(), kb); !errors.Is(err, forkrun.ErrLeaseUnavailable) {
		t.Fatalf("error = %v; want ErrLeaseUnavailable", err)
	}
	var task entity.IngestionTask
	if err := db.Where("id = ?", "task-1").Take(&task).Error; err != nil || task.Status != common.RUNNING {
		t.Fatalf("task = %+v, %v; want it RUNNING and untouched", task, err)
	}
	var logs int64
	if err := db.Model(&entity.IngestionTaskLog{}).Where("task_id = ?", "task-1").Count(&logs).Error; err != nil || logs != 1 {
		t.Fatalf("task logs = %d, %v; want the one kept", logs, err)
	}
	if !objectPresent(t, store, "kb-1", "tracked") {
		t.Fatal("a source object was removed under a live fork run")
	}
}

// P2 (DY, R4): with the leases free, a RUNNING task of a fork-profile dataset
// is an orphan. The delete removes it and its logs in the row transaction,
// without the stop phase's wait.
func TestDeleteForkDatasetRemovesAStaleRunningTaskWithoutWaiting(t *testing.T) {
	db, _, kb := seedForkDatasetWithRunningTask(t)
	previousLocks, previousPurgers := forkrun.RunLocks, forkrun.Purgers
	forkrun.RunLocks = func(string, string) (forkrun.Lock, error) { return freeRunLock{}, nil }
	forkrun.Purgers = func() (forkrun.Purger, error) { return noopForkPurger{}, nil }
	t.Cleanup(func() { forkrun.RunLocks, forkrun.Purgers = previousLocks, previousPurgers })

	svc := testDatasetUpdateService(t)
	svc.taskStopWait = 2 * time.Second
	start := time.Now()
	if _, err := svc.deleteDataset(t.Context(), kb); err != nil {
		t.Fatalf("delete dataset: %v", err)
	}
	if elapsed := time.Since(start); elapsed >= svc.taskStopWait {
		t.Fatalf("delete took %v; a fork-profile dataset must not wait for its tasks to stop", elapsed)
	}
	var tasks, logs int64
	if err := db.Model(&entity.IngestionTask{}).Where("dataset_id = ?", "kb-1").Count(&tasks).Error; err != nil || tasks != 0 {
		t.Fatalf("ingestion tasks = %d, %v; want none", tasks, err)
	}
	if err := db.Model(&entity.IngestionTaskLog{}).Where("task_id = ?", "task-1").Count(&logs).Error; err != nil || logs != 0 {
		t.Fatalf("ingestion task logs = %d, %v; want none", logs, err)
	}
}
