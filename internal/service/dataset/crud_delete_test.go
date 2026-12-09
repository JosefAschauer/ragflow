//
//  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
//
//  Licensed under the Apache License, Version 2.0 (the "License");
//  you may not use this file except in compliance with the License.
//  You may obtain a copy of the License at
//
//      http://www.apache.org/licenses/LICENSE-2.0
//
//  Unless required by applicable law or agreed to in writing, software
//  distributed under the License is distributed on an "AS IS" BASIS,
//  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
//  See the License for the specific language governing permissions and
//  limitations under the License.
//

package dataset

import (
	"context"
	"errors"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/service"
	"ragflow/internal/storage"

	"go.uber.org/zap"
	"go.uber.org/zap/zapcore"
	"go.uber.org/zap/zaptest/observer"
	"gorm.io/gorm"
)

func TestDeleteDatasetRemovesTemporaryFiles(t *testing.T) {
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertDatasetUpdateKB(t, "kb-1", "tenant-1", "Dataset")
	if err := db.Exec("INSERT INTO document (id, kb_id, name, parser_id, parser_config, type, created_by, suffix, location) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", "doc-1", "kb-1", "Document", "general", "{}", "pdf", "tenant-1", "pdf", "tracked").Error; err != nil {
		t.Fatal(err)
	}
	store := storage.NewMemoryStorage()
	if err := store.Put(t.Context(), "kb-1", "tracked", []byte("content")); err != nil {
		t.Fatal(err)
	}
	if err := store.Put(t.Context(), "kb-1", "temporary", []byte("content")); err != nil {
		t.Fatal(err)
	}
	factory := storage.GetStorageFactory()
	previous := factory.GetStorage()
	factory.SetStorage(store)
	t.Cleanup(func() { factory.SetStorage(previous) })
	core, logs := observer.New(zapcore.InfoLevel)
	previousLogger := common.Logger
	common.Logger = zap.New(core)
	t.Cleanup(func() { common.Logger = previousLogger })

	kb, err := dao.NewKnowledgebaseDAO().GetByID(t.Context(), db, "kb-1")
	if err != nil {
		t.Fatal(err)
	}
	service := testDatasetUpdateService(t)
	if _, err := service.deleteDataset(t.Context(), kb); err != nil {
		t.Fatalf("delete dataset with temporary file: %v", err)
	}
	if objectPresent(t, store, "kb-1", "temporary") {
		t.Fatal("dataset deletion retained a temporary object")
	}
	if objectPresent(t, store, "kb-1", "tracked") {
		t.Fatal("dataset deletion retained a document object")
	}
	if store.BucketExists(t.Context(), "kb-1") {
		t.Fatal("dataset deletion retained the bucket")
	}
	var count int64
	if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-1").Count(&count).Error; err != nil || count != 0 {
		t.Fatalf("dataset retained after deletion: count=%d, err=%v", count, err)
	}
	if entries := logs.FilterMessage("Removed dataset document object").All(); len(entries) != 1 || entries[0].ContextMap()["document"] != "Document (doc-1)" || entries[0].ContextMap()["dataset"] != "Dataset (kb-1)" {
		t.Errorf("document deletion logs = %v", entries)
	}
	if entries := logs.FilterMessage("Deleted dataset").All(); len(entries) != 1 || entries[0].ContextMap()["dataset"] != "Dataset (kb-1)" {
		t.Errorf("dataset deletion logs = %v", entries)
	}
}

func TestDeleteDatasetContinuesWhenStorageIsMissing(t *testing.T) {
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertDatasetUpdateKB(t, "kb-1", "tenant-1", "Dataset")
	if err := db.Exec("INSERT INTO document (id, kb_id, parser_id, parser_config, type, created_by, suffix, location) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", "doc-1", "kb-1", "general", "{}", "pdf", "tenant-1", "pdf", "missing").Error; err != nil {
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
	if _, err := testDatasetUpdateService(t).deleteDataset(t.Context(), kb); err != nil {
		t.Fatalf("delete dataset with missing storage: %v", err)
	}
	var count int64
	if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-1").Count(&count).Error; err != nil || count != 0 {
		t.Fatalf("dataset retained after missing storage: count=%d, err=%v", count, err)
	}
}

type busyRunLock struct{}

func (busyRunLock) AcquireWithin(context.Context) (bool, error) { return false, nil }
func (busyRunLock) Renew(context.Context) bool                  { return false }
func (busyRunLock) Release(context.Context) bool                { return true }

// TestDeleteDatasetRefusesALiveForkRunFirst pins L24 at dataset delete: while
// a fork run holds a document's lease, the delete fails before any source
// object, the bucket or a row is removed.
func TestDeleteDatasetRefusesALiveForkRunFirst(t *testing.T) {
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertDatasetUpdateKB(t, "kb-1", "tenant-1", "Dataset")
	if err := db.Exec("INSERT INTO document (id, kb_id, name, parser_id, parser_config, type, created_by, suffix, location) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", "doc-1", "kb-1", "Document", "naive", "{}", "pdf", "tenant-1", "pdf", "tracked").Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-1", Profile: entity.ForkProfileV1}).Error; err != nil {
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
	previousLocks := forkrun.RunLocks
	forkrun.RunLocks = func(string, string) (forkrun.Lock, error) { return busyRunLock{}, nil }
	t.Cleanup(func() { forkrun.RunLocks = previousLocks })
	keys := useDatasetVGKeys(t, db, true)

	kb, err := dao.NewKnowledgebaseDAO().GetByID(t.Context(), db, "kb-1")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := testDatasetUpdateService(t).deleteDataset(t.Context(), kb); !errors.Is(err, forkrun.ErrLeaseUnavailable) {
		t.Fatalf("error = %v; want ErrLeaseUnavailable", err)
	}
	if !objectPresent(t, store, "kb-1", "tracked") {
		t.Fatal("a source object was removed under a live fork run")
	}
	var count int64
	if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-1").Count(&count).Error; err != nil || count != 1 {
		t.Fatalf("dataset row = %d, %v; want kept", count, err)
	}
	if keys.raised != 0 || len(keys.fences) != 0 {
		t.Fatalf("bump-pending raised %d, fences %v; the run-lease refusal must precede the visual-graph bump", keys.raised, keys.fences)
	}
}

// objectPresent probes (bucket, key) with ObjectExists and fails the test on a
// probe error, so an assertion never reads a storage fault as "absent".
func objectPresent(t *testing.T, s storage.Storage, bucket, key string) bool {
	t.Helper()
	exists, err := s.ObjectExists(t.Context(), bucket, key)
	if err != nil {
		t.Fatalf("ObjectExists(%s/%s): %v", bucket, key, err)
	}
	return exists
}

func TestDeleteDatasetRemovesIngestionTasks(t *testing.T) {
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	ensureDatasetTestMembership(t, "tenant-1", "tenant-1", "owner")
	// DeleteDatasets normalizes ids via uuid.Parse then strips dashes.
	kbID := "11111111111111111111111111111111"
	insertDatasetUpdateKB(t, kbID, "tenant-1", "Dataset")
	insertDatasetUpdateKB(t, "kb-2", "tenant-1", "Other")
	for _, row := range [][2]string{{"doc-1", kbID}, {"doc-2", "kb-2"}, {"doc-3", kbID}} {
		if err := db.Exec("INSERT INTO document (id, kb_id, name, parser_id, parser_config, type, created_by, suffix, location) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", row[0], row[1], row[0], "general", "{}", "pdf", "tenant-1", "pdf", "").Error; err != nil {
			t.Fatal(err)
		}
	}
	tasks := []entity.IngestionTask{
		{ID: "task-1", UserID: "tenant-1", DocumentID: "doc-1", DatasetID: kbID, Status: common.SCHEDULED},
		{ID: "task-2", UserID: "tenant-1", DocumentID: "doc-2", DatasetID: "kb-2", Status: common.SCHEDULED},
		{ID: "task-3", UserID: "tenant-1", DocumentID: "doc-3", DatasetID: kbID, Status: common.RUNNING},
	}
	if err := db.Create(&tasks).Error; err != nil {
		t.Fatal(err)
	}
	logs := []entity.IngestionTaskLog{
		{TaskID: "task-1", Checkpoint: entity.JSONMap{}},
		{TaskID: "task-2", Checkpoint: entity.JSONMap{}},
		{TaskID: "task-3", Checkpoint: entity.JSONMap{}},
	}
	if err := db.Create(&logs).Error; err != nil {
		t.Fatal(err)
	}
	factory := storage.GetStorageFactory()
	previous := factory.GetStorage()
	factory.SetStorage(storage.NewMemoryStorage())
	t.Cleanup(func() { factory.SetStorage(previous) })

	svc := testDatasetUpdateService(t)
	svc.taskStopWait = 600 * time.Millisecond
	svc.docEngine = &countingDeleteEngine{}
	start := time.Now()
	ctx := withDatasetTestContext(t.Context(), "tenant-1", "tenant-1")
	if _, code, err := svc.DeleteDatasets(ctx, []string{kbID}, false); err != nil || code != common.CodeSuccess {
		t.Fatalf("delete datasets: code=%v err=%v", code, err)
	}
	if elapsed := time.Since(start); elapsed < svc.taskStopWait {
		t.Fatalf("DeleteDatasets returned after %v, want it to wait %v for the active task", elapsed, svc.taskStopWait)
	}
	var remaining []string
	if err := db.Model(&entity.IngestionTask{}).Order("id").Pluck("id", &remaining).Error; err != nil {
		t.Fatal(err)
	}
	if len(remaining) != 1 || remaining[0] != "task-2" {
		t.Fatalf("ingestion tasks after deleting the dataset = %v, want [task-2] (RUNNING task removed after the bounded wait)", remaining)
	}
	if err := service.NewIngestionTaskService().RecordMessage(ctx, "run-3", "task-3", "late worker event"); err != nil {
		t.Fatalf("record late event: %v", err)
	}

	var logTasks []string
	if err := db.Model(&entity.IngestionTaskLog{}).Pluck("task_id", &logTasks).Error; err != nil {
		t.Fatal(err)
	}
	if len(logTasks) != 1 || logTasks[0] != "task-2" {
		t.Fatalf("ingestion task logs after deleting the dataset = %v, want the log of task-2 only", logTasks)
	}
}

func TestDeleteDatasetAbortsWhenStoppingTasksFails(t *testing.T) {
	queryErr := errors.New("ingestion query failed")
	for _, tc := range []struct {
		name  string
		query int
		want  error
	}{
		{"initial query fails", 1, queryErr},
		{"settlement query fails", 2, queryErr},
		{"canceled during wait", 2, context.Canceled},
	} {
		t.Run(tc.name, func(t *testing.T) {
			db := setupServiceTestDB(t)
			pushServiceDB(t, db)
			ensureDatasetTestMembership(t, "tenant-1", "tenant-1", "owner")
			kbID := "11111111111111111111111111111111"
			insertDatasetUpdateKB(t, kbID, "tenant-1", "Dataset")
			task := entity.IngestionTask{ID: "task-1", UserID: "tenant-1", DatasetID: kbID, Status: common.STOPPING}
			if err := db.Create(&task).Error; err != nil {
				t.Fatal(err)
			}
			ctx, cancel := context.WithCancel(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"))
			defer cancel()
			queries := 0
			if err := db.Callback().Query().After("gorm:query").Register("fail_stop_query", func(tx *gorm.DB) {
				if tx.Statement.Table != "ingestion_task" {
					return
				}
				switch tx.Statement.Dest.(type) {
				case *[]entity.IngestionTask, *int64:
					queries++
					if queries == tc.query {
						if tc.want == context.Canceled {
							cancel()
						} else {
							_ = tx.AddError(tc.want)
						}
					}
				}
			}); err != nil {
				t.Fatal(err)
			}

			svc := testDatasetUpdateService(t)
			svc.docEngine = &countingDeleteEngine{}
			svc.taskStopWait = time.Second
			_, code, err := svc.DeleteDatasets(ctx, []string{kbID}, false)
			if _, lookupErr := dao.NewKnowledgebaseDAO().GetByID(t.Context(), db, kbID); lookupErr != nil {
				t.Errorf("dataset must survive a failed stop phase: %v", lookupErr)
			}
			if code != common.CodeServerError || !errors.Is(err, tc.want) {
				t.Fatalf("delete datasets: code=%v err=%v, want %v", code, err, tc.want)
			}
		})
	}
}

// countingDeleteEngine records how many engine deletes a dataset deletion
// performs.
type countingDeleteEngine struct {
	fakeChatDocEngine
	chunkCalls   int
	metadataCall int
}

func (e *countingDeleteEngine) DeleteChunks(_ context.Context, _ map[string]interface{}, _, _ string) (int64, error) {
	e.chunkCalls++
	return 0, nil
}
func (e *countingDeleteEngine) DeleteMetadata(_ context.Context, _ map[string]interface{}, _ string) (int64, error) {
	e.metadataCall++
	return 0, nil
}

// TestDeleteDatasetsRemovesRowsObjectsAndEngineData verifies the standalone
// entry point: DeleteDatasets removes the dataset's storage objects and engine
// data and deletes its rows. The KB must be gone and the storage object gone.
func TestDeleteDatasetsRemovesRowsObjectsAndEngineData(t *testing.T) {
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	ensureDatasetTestMembership(t, "tenant-1", "tenant-1", "owner")
	// DeleteDatasets normalizes ids via uuid.Parse then strips dashes, so seed
	// the KB with that exact normalized form.
	kbID := "11111111111111111111111111111111"
	insertDatasetUpdateKB(t, kbID, "tenant-1", "Dataset")
	if err := db.Exec("INSERT INTO document (id, kb_id, name, parser_id, parser_config, type, created_by, suffix, location) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", "doc-1", kbID, "Document", "general", "{}", "pdf", "tenant-1", "pdf", "tracked").Error; err != nil {
		t.Fatal(err)
	}
	store := storage.NewMemoryStorage()
	if err := store.Put(t.Context(), kbID, "tracked", []byte("content")); err != nil {
		t.Fatal(err)
	}
	factory := storage.GetStorageFactory()
	previous := factory.GetStorage()
	factory.SetStorage(store)
	t.Cleanup(func() { factory.SetStorage(previous) })

	eng := &countingDeleteEngine{}
	svc := testDatasetUpdateService(t)
	svc.docEngine = eng
	ctx := withDatasetTestContext(t.Context(), "tenant-1", "tenant-1")
	result, code, err := svc.DeleteDatasets(ctx, []string{kbID}, false)
	if err != nil || code != common.CodeSuccess {
		t.Fatalf("delete datasets: code=%v err=%v", code, err)
	}
	if result["success_count"] != 1 {
		t.Fatalf("success_count = %v, want 1", result["success_count"])
	}
	var count int64
	if e := db.Model(&entity.Knowledgebase{}).Where("id = ?", kbID).Count(&count).Error; e != nil || count != 0 {
		t.Fatalf("dataset retained after deletion: count=%d, err=%v", count, e)
	}
	if objectPresent(t, store, kbID, "tracked") {
		t.Fatal("dataset deletion retained a document object")
	}
	if eng.chunkCalls == 0 || eng.metadataCall == 0 {
		t.Fatalf("the delete did not run engine deletes: chunkCalls=%d metadataCall=%d", eng.chunkCalls, eng.metadataCall)
	}
}
