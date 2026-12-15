//go:build integration

package service

import (
	"context"
	"testing"
	"time"

	"gorm.io/gorm"
	"gorm.io/gorm/clause"

	"ragflow/internal/common"
	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/knowledge_compile"
)

// P7 (RC-649 U7b design B7): on MySQL the hooked completion takes the task row
// FOR UPDATE before it waits for the kc row, so a holder of the kc row that
// waits for nothing ranked below it lets the completion finish: the waits and
// the lock order SQLite cannot show.
func TestRC649U7bP7_CompletionHoldsTheTaskRowWhileItWaitsForTheKcRow(t *testing.T) {
	db := gateMySQL(t)
	if err := db.AutoMigrate(&entity.KnowledgeCompileDataset{}, &entity.KnowledgeCompileBacklog{}, &entity.KnowledgeCompileInflight{}); err != nil {
		t.Fatal(err)
	}
	previous := knowledge_compile.DefaultPublisher()
	t.Cleanup(func() { knowledge_compile.SetScheduler(previous) })
	knowledge_compile.SetScheduler(nil)
	knowledge_compile.InitializePublisher(db, nil)
	if err := knowledge_compile.EnsureScheduled(context.Background(), "tenant-1", gateKB); err != nil {
		t.Fatal(err)
	}

	holder := db.Begin()
	defer holder.Rollback()
	var row entity.KnowledgeCompileDataset
	if err := holder.Clauses(clause.Locking{Strength: "UPDATE"}).Where("dataset_id = ?", gateKB).First(&row).Error; err != nil {
		t.Fatalf("the holder's kc row lock: %v", err)
	}

	hook := func(tx *gorm.DB) (func(), error) {
		return knowledge_compile.EnqueueTx(tx, "tenant-1", gateKB, []knowledge_compile.BacklogEntry{{
			DocID: "doc-task-1", EventType: string(knowledge_compile.EventTypeCompleted), Variants: []string{"tree"},
		}}, knowledge_compile.EnqueueOptions{})
	}
	done := make(chan gateResult, 1)
	finished := make(chan struct{})
	go func() {
		defer close(finished)
		status, _, err := NewIngestionTaskService().MarkCompletedIfGeneration(context.Background(), "task-1", 4, hook)
		done <- gateResult{status: status, err: err}
	}()
	t.Cleanup(func() {
		select {
		case <-finished:
		case <-time.After(60 * time.Second):
			t.Error("the completion did not return within 60 s of the test's end")
		}
	})
	signal, value := closedOn(done)
	waiting := mysqltest.AwaitLockWait(t, db, signal)
	if !waiting {
		t.Fatal("the completion never waited for the kc row")
	}
	// The waiting transaction holds the ingestion_task row's X lock already.
	var held int64
	if err := db.Raw(`SELECT COUNT(*) FROM performance_schema.data_locks h
		JOIN performance_schema.data_lock_waits w ON w.REQUESTING_ENGINE_TRANSACTION_ID = h.ENGINE_TRANSACTION_ID
		WHERE h.OBJECT_SCHEMA = DATABASE() AND h.OBJECT_NAME = 'ingestion_task' AND h.LOCK_TYPE = 'RECORD'
		AND h.LOCK_MODE LIKE 'X%' AND h.LOCK_STATUS = 'GRANTED'`).Scan(&held).Error; err != nil {
		t.Fatal(err)
	}
	if held == 0 {
		mysqltest.DumpLockState(t, db)
		t.Fatal("the waiting completion holds no X lock on the ingestion_task row; the kc row was taken before the task row")
	}
	if err := holder.Commit().Error; err != nil {
		t.Fatal(err)
	}
	gate, ok := awaitGate(t, value, 30*time.Second)
	if !ok {
		t.Fatal("the completion did not return after the holder committed")
	}
	if gate.err != nil || gate.status != common.COMPLETED {
		t.Fatalf("completion = %q, %v; want COMPLETED and nil (no 1213)", gate.status, gate.err)
	}
	var backlog []entity.KnowledgeCompileBacklog
	if err := db.Find(&backlog).Error; err != nil || len(backlog) != 1 || backlog[0].DocID != "doc-task-1" || backlog[0].EventType != string(knowledge_compile.EventTypeCompleted) {
		t.Fatalf("backlog %+v, %v; want the one doc_completed", backlog, err)
	}
}
