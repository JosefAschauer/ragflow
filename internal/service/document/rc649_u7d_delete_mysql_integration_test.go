//go:build integration

package document

import (
	"context"
	"testing"
	"time"

	"gorm.io/gorm/clause"

	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/knowledge_compile"
)

// D10m (RC-649 U7d design B4, B5): on MySQL the delete's row transaction takes
// the document row and the knowledgebase row before it waits for the kc row,
// so a holder of the kc row that waits for nothing ranked below it lets the
// delete finish. The waits and the lock order SQLite cannot show. The held
// locks are the U7b P7 query (data_locks of the waiting transaction).
func TestRC649U7dD10m_DeleteHoldsDocumentAndKbRowsWhileItWaitsForTheKcRow(t *testing.T) {
	const tenant, kb, docID = "tenant-1", "kb-1", "doc-1"
	db := mysqltest.Open(t, "rc649_u7d_d10m", "")
	if err := db.AutoMigrate(&entity.Document{}, &entity.Knowledgebase{}, &entity.ForkDatasetProfile{},
		&entity.ForkDocumentConfig{}, &entity.ForkObjectInventory{}, &entity.PipelineOperationLog{}, &entity.Task{},
		&entity.IngestionTask{}, &entity.IngestionTaskLog{}, &entity.File2Document{}, &entity.File{},
		&entity.FileCommit{}, &entity.FileCommitItem{}, &entity.User{}, &entity.Tenant{}, &entity.UserTenant{},
		&entity.WikiDocumentDirty{}, &entity.KnowledgeCompileDataset{}, &entity.KnowledgeCompileBacklog{},
		&entity.KnowledgeCompileInflight{}); err != nil {
		t.Fatal(err)
	}
	pushServiceDB(t, db)
	insertTestKB(t, kb, tenant, 1, 10, 5)
	insertTestDoc(t, docID, kb, 10, 5)
	previous := knowledge_compile.DefaultPublisher()
	t.Cleanup(func() { knowledge_compile.SetScheduler(previous) })
	knowledge_compile.SetScheduler(nil)
	knowledge_compile.InitializePublisher(db, nil)
	if err := knowledge_compile.EnsureScheduled(context.Background(), tenant, kb); err != nil {
		t.Fatal(err)
	}

	holder := db.Begin()
	defer holder.Rollback()
	var row entity.KnowledgeCompileDataset
	if err := holder.Clauses(clause.Locking{Strength: "UPDATE"}).Where("dataset_id = ?", kb).First(&row).Error; err != nil {
		t.Fatalf("the holder's kc row lock: %v", err)
	}

	svc := testDocumentService(t)
	result := make(chan error, 1)
	finished := make(chan struct{})
	go func() {
		defer close(finished)
		result <- svc.deleteDocumentFull(context.Background(), docID)
	}()
	t.Cleanup(func() {
		select {
		case <-finished:
		case <-time.After(60 * time.Second):
			t.Error("the delete did not return within 60 s of the test's end")
		}
	})
	if !mysqltest.AwaitLockWait(t, db, finished) {
		t.Fatal("the delete never waited for the kc row")
	}
	for _, table := range []string{"document", "knowledgebase"} {
		var held int64
		if err := db.Raw(`SELECT COUNT(*) FROM performance_schema.data_locks h
			JOIN performance_schema.data_lock_waits w ON w.REQUESTING_ENGINE_TRANSACTION_ID = h.ENGINE_TRANSACTION_ID
			WHERE h.OBJECT_SCHEMA = DATABASE() AND h.OBJECT_NAME = ? AND h.LOCK_TYPE = 'RECORD'
			AND h.LOCK_MODE LIKE 'X%' AND h.LOCK_STATUS = 'GRANTED'`, table).Scan(&held).Error; err != nil {
			t.Fatal(err)
		}
		if held == 0 {
			mysqltest.DumpLockState(t, db)
			t.Fatalf("the waiting delete holds no X lock on the %s row; the kc row was taken before it", table)
		}
	}
	if err := holder.Commit().Error; err != nil {
		t.Fatal(err)
	}
	select {
	case err := <-result:
		if err != nil {
			t.Fatalf("deleteDocumentFull = %v, want nil (no 1213)", err)
		}
	case <-time.After(30 * time.Second):
		t.Fatal("the delete did not return after the holder committed")
	}
	var backlog []entity.KnowledgeCompileBacklog
	if err := db.Find(&backlog).Error; err != nil || len(backlog) != 1 ||
		backlog[0].DocID != docID || backlog[0].EventType != string(knowledge_compile.EventTypeDeleted) {
		t.Fatalf("backlog %+v, %v; want the one doc_deleted", backlog, err)
	}
}
