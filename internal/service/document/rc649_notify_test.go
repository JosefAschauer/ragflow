package document

import (
	"errors"
	"testing"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/knowledge_compile"
)

// failingNotifyQueue is the message queue with a failing worker wake-up (a
// dependency of the scheduler, not the code under test). It records the calls.
type failingNotifyQueue struct {
	engine.MessageQueue
	calls int
}

func (q *failingNotifyQueue) PublishKnowledgeCompile(string, []byte) error {
	q.calls++
	return errors.New("injected notify failure")
}

// N1b (RC-655, rc649_fix_design_20261211.md §2.8): the re-parse clear of a
// document with compiled rows, with the production scheduler installed as the
// publisher (InitializePublisher on a sqlite scheduling database) and a
// failing wake-up. The cleanup event is enqueued, so the clear succeeds after
// every delete step ran.
func TestRC649N1bClearParseResultsSucceedsWhenOnlyNotifyFails(t *testing.T) {
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertTestKB(t, "kb-1", "tenant-1", 1, 10, 5)
	insertTestDoc(t, "doc-1", "kb-1", 10, 5)
	insertTestIngestionTaskWithStatus(t, "task-1", "user-1", "doc-1", "kb-1", common.COMPLETED)

	schedDB, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	pool, err := schedDB.DB()
	if err != nil {
		t.Fatal(err)
	}
	pool.SetMaxOpenConns(1)
	t.Cleanup(func() { pool.Close() })
	if err := schedDB.AutoMigrate(&entity.KnowledgeCompileDataset{}, &entity.KnowledgeCompileBacklog{}, &entity.KnowledgeCompileInflight{}, &entity.Knowledgebase{}); err != nil {
		t.Fatal(err)
	}
	// The scheduler creates a scheduling row only for a dataset that has a knowledgebase row.
	if err := schedDB.Create(&entity.Knowledgebase{ID: "kb-1", TenantID: "tenant-1", Name: "kb-1", EmbdID: "embd", CreatedBy: "user-1"}).Error; err != nil {
		t.Fatal(err)
	}
	// SetScheduler sets the publisher and the claimer together, so restoring
	// the previous publisher restores both; the first cleanup registered runs
	// last and checks that.
	previous, previousClaimer := knowledge_compile.DefaultPublisher(), knowledge_compile.DefaultClaimer()
	t.Cleanup(func() {
		if knowledge_compile.DefaultPublisher() != previous || knowledge_compile.DefaultClaimer() != previousClaimer {
			t.Errorf("cleanup left publisher %T / claimer %T, want %T / %T restored",
				knowledge_compile.DefaultPublisher(), knowledge_compile.DefaultClaimer(), previous, previousClaimer)
		}
	})
	t.Cleanup(func() { knowledge_compile.SetScheduler(previous) })
	knowledge_compile.SetScheduler(nil)
	queue := &failingNotifyQueue{}
	knowledge_compile.InitializePublisher(schedDB, queue)

	ctx := t.Context()
	doc, err := dao.NewDocumentDAO().GetByID(ctx, db, "doc-1")
	if err != nil {
		t.Fatalf("get doc: %v", err)
	}
	eng := &rerunDeleteDocEngine{} // holds a source row and a compiled wiki row of doc-1
	svc := testDocumentService(t)
	svc.docEngine = eng

	err = svc.clearParseResults(ctx, doc, "tenant-1", taskTerminalMessageSuperseded, nil)

	var backlog []entity.KnowledgeCompileBacklog
	if qerr := schedDB.Where("dataset_id = ?", "kb-1").Find(&backlog).Error; qerr != nil {
		t.Fatalf("read backlog: %v", qerr)
	}
	if queue.calls != 1 || len(backlog) != 1 || backlog[0].DocID != "doc-1" || backlog[0].EventType != string(knowledge_compile.EventTypeDeleted) {
		t.Fatalf("fixture: notify calls %d, backlog %+v; want the cleanup event enqueued and one failed wake-up", queue.calls, backlog)
	}
	if err != nil {
		t.Errorf("clearParseResults with a failing notify = %v, want nil (the cleanup event is enqueued)", err)
	}
	if eng.deleteCalls != 3 {
		t.Errorf("engine deletes = %d, want 3 (compiled, hidden generated and source rows)", eng.deleteCalls)
	}
	if task, terr := svc.ingestionTaskDAO.GetByDocumentID(ctx, db, "doc-1"); terr != nil || task != nil {
		t.Errorf("ingestion task after the clear = %+v (err %v), want it reset", task, terr)
	}
}
