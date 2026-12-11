//go:build integration

package document

import (
	"context"
	"testing"
	"time"

	"gorm.io/gorm"

	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/knowledge_compile"
)

// R8b (RC-649 U1, rc649_fix_design_20261211.md §2.1 step 0), on MySQL: a dirty
// compile holds the dirty-row lock the way its product write takes it (a
// no-op revision update, knowledge_compiler_wiring.go replaceDirtyWikiProducts)
// with an insert pending. A re-parse cleanup started meanwhile does not pass
// bump 1 (the real helper, on dao.DB) until that transaction commits: no store
// call is made while the lock is held. The cleanup then removes the row the
// compile inserted before its commit: the row is hidden, as a dirty compile
// writes it, so the available_int 0 delete removes it as well as a compiled
// pass.
func TestRC649R8bCleanupWaitsForTheHeldProductWrite(t *testing.T) {
	db := mysqltest.Open(t, "rc649_r8b_it", "")
	if err := db.AutoMigrate(&entity.Document{}, &entity.Knowledgebase{}, &entity.ForkDatasetProfile{},
		&entity.ForkDocumentConfig{}, &entity.ForkObjectInventory{}, &entity.PipelineOperationLog{}, &entity.Task{},
		&entity.IngestionTask{}, &entity.IngestionTaskLog{}, &entity.File2Document{}, &entity.File{}, &entity.User{},
		&entity.Tenant{}, &entity.UserTenant{}, &entity.WikiDocumentDirty{}); err != nil {
		t.Fatal(err)
	}
	pushServiceDB(t, db)
	insertTestKB(t, "kb-1", "tenant-1", 1, 10, 5)
	insertTestDoc(t, "doc-1", "kb-1", 10, 5)
	if err := db.Create(&entity.WikiDocumentDirty{DocumentID: "doc-1", DatasetID: "kb-1", TenantID: "tenant-1", Revision: 3,
		RunAfter: time.Now(), State: entity.WikiDirtyStateRunning, ClaimOwner: "worker"}).Error; err != nil {
		t.Fatal(err)
	}
	log := &[]string{}
	store := newRC649Store(log, rc649Compiled(), rc649Source("s-1"))
	previous := knowledge_compile.DefaultPublisher()
	knowledge_compile.SetScheduler(&rc649Publisher{log: log})
	t.Cleanup(func() { knowledge_compile.SetScheduler(previous) })
	svc := testDocumentService(t)
	svc.docEngine = store
	doc, err := svc.documentDAO.GetByID(t.Context(), db, "doc-1")
	if err != nil {
		t.Fatal(err)
	}

	// The held product write: row lock taken, compiled row not yet inserted.
	tx := db.Begin()
	if err := tx.Model(&entity.WikiDocumentDirty{}).Where("document_id = ?", "doc-1").
		UpdateColumn("revision", gorm.Expr("revision")).Error; err != nil {
		tx.Rollback()
		t.Fatal(err)
	}
	done := make(chan struct{})
	var clearErr error
	go func() {
		defer close(done)
		clearErr = svc.clearParseResults(context.Background(), doc, "tenant-1", taskTerminalMessageSuperseded, nil)
	}()
	waiting := mysqltest.AwaitLockWait(t, db, done)
	callsWhileHeld := rc649Log(log)
	// The compile's insert lands, then its transaction commits.
	store.put(map[string]any{"id": "c-held", "compile_kwd": "wiki", "type_kwd": "wiki_page", "available_int": 0})
	if err := tx.Commit().Error; err != nil {
		t.Fatal(err)
	}
	select {
	case <-done:
	case <-time.After(30 * time.Second):
		t.Fatal("the cleanup did not finish after the commit")
	}
	if !waiting || len(callsWhileHeld) != 0 {
		t.Errorf("cleanup waited on the dirty-row lock %v; store and publish calls while it was held %q; want a wait and none",
			waiting, callsWhileHeld)
	}
	if clearErr != nil {
		t.Fatalf("clearParseResults: %v", clearErr)
	}
	if left := store.ids(); len(left) != 0 {
		t.Errorf("rows left %v, want none (the held write's row removed by the cleanup)", left)
	}
	var row entity.WikiDocumentDirty
	if err := db.Where("document_id = ?", "doc-1").First(&row).Error; err != nil || row.Revision != 5 ||
		row.State != entity.WikiDirtyStateRunning || row.ClaimOwner != "worker" {
		t.Errorf("dirty row = %+v (err %v), want revision 5, still running under worker", row, err)
	}
}
