//go:build integration

package document

import (
	"context"
	"errors"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	mysqldriver "github.com/go-sql-driver/mysql"
	"go.uber.org/zap"
	"go.uber.org/zap/zapcore"
	"go.uber.org/zap/zaptest/observer"
	"gorm.io/gorm"
	"gorm.io/gorm/clause"

	"ragflow/internal/common"
	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/knowledge_compile"
)

// RC-649 U7c on real MySQL (REPEATABLE READ, throwaway database): the toggle's
// status transaction must not deadlock with a completion that creates the
// scheduling row (T3m), and the revert's fallback must not starve behind the
// dead restore transaction (T4m).

// u7cMySQL opens a MySQL database with kb-1 and doc-1 (chunkNum chunks, status
// 1), installs the production scheduler on it (no notify queue) and, when
// ensure is set, creates the scheduling row of kb-1.
func u7cMySQL(t *testing.T, database string, chunkNum int64, ensure bool) *gorm.DB {
	t.Helper()
	db := mysqltest.Open(t, database, "")
	if err := db.AutoMigrate(&entity.Document{}, &entity.Knowledgebase{}, &entity.ForkDatasetProfile{}, &entity.User{}, &entity.Tenant{},
		&entity.UserTenant{}, &entity.KnowledgeCompileDataset{}, &entity.KnowledgeCompileBacklog{}, &entity.KnowledgeCompileInflight{}); err != nil {
		t.Fatal(err)
	}
	pushServiceDB(t, db)
	ensureTestTenantOwner(t, "tenant-1", "tenant-1")
	insertTestKB(t, "kb-1", "tenant-1", 1, 99, chunkNum)
	insertTestDoc(t, "doc-1", "kb-1", 99, chunkNum)
	previous := knowledge_compile.DefaultPublisher()
	t.Cleanup(func() { knowledge_compile.SetScheduler(previous) })
	knowledge_compile.SetScheduler(nil)
	knowledge_compile.InitializePublisher(db, nil)
	if ensure {
		if err := knowledge_compile.EnsureScheduled(t.Context(), "tenant-1", "kb-1"); err != nil {
			t.Fatal(err)
		}
	}
	return db
}

// u7cCompletion is the completion of a document's compile: it ensures the
// scheduling row (autocommit), then enqueues doc_completed in one transaction.
func u7cCompletion(ctx context.Context, db *gorm.DB) error {
	if err := knowledge_compile.EnsureScheduled(ctx, "tenant-1", "kb-1"); err != nil {
		return err
	}
	var after func()
	if err := db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		var err error
		after, err = knowledge_compile.EnqueueTx(tx, "tenant-1", "kb-1",
			[]knowledge_compile.BacklogEntry{{DocID: "doc-1", EventType: string(knowledge_compile.EventTypeCompleted)}}, knowledge_compile.EnqueueOptions{})
		return err
	}); err != nil {
		return err
	}
	after()
	return nil
}

func u7cBatchToggle(t *testing.T, svc *DocumentService, target string) error {
	t.Helper()
	_, _, err := svc.BatchUpdateDocumentStatus(documentTestContextFor(t.Context(), "tenant-1"), "kb-1", target, []string{"doc-1"})
	return err
}

// T3m: a toggle whose scheduling-row read finds no row holds the gap until it
// commits, appends no event and creates no row; a completion that creates the
// row meanwhile waits for it and then commits its own event, with no deadlock.
func TestRC649U7cT3m_ToggleAgainstACompletionCreatingTheRow(t *testing.T) {
	t.Run("completion_first", func(t *testing.T) {
		db := u7cMySQL(t, "u7c_t3m_first", 0, false)
		svc := testDocumentService(t)
		if err := u7cCompletion(t.Context(), db); err != nil {
			t.Fatal(err)
		}
		if err := u7cBatchToggle(t, svc, "0"); err != nil {
			t.Fatal(err)
		}
		if got := documentStatus(t); got != "0" {
			t.Fatalf("status %s, want 0", got)
		}
		u7cWantBacklog(t, "doc_completed", "doc_disabled")
	})
	t.Run("toggle_holds_the_gap", func(t *testing.T) {
		db := u7cMySQL(t, "u7c_t3m_gap", 0, false)
		svc := testDocumentService(t)
		held, release := make(chan struct{}), make(chan struct{})
		var armed atomic.Bool
		armed.Store(true)
		callbacks := db.Callback()
		if err := callbacks.Query().After("gorm:query").Register("u7c:hold-after-kc-read", func(tx *gorm.DB) {
			if tx.Statement.Table != "knowledge_compile_docs" || !armed.CompareAndSwap(true, false) {
				return
			}
			close(held)
			select {
			case <-release:
			case <-time.After(60 * time.Second):
			}
		}); err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() { _ = callbacks.Query().Remove("u7c:hold-after-kc-read") })

		var toggleErr, completionErr error
		var wg sync.WaitGroup
		wg.Add(1)
		go func() {
			defer wg.Done()
			toggleErr = u7cBatchToggle(t, svc, "0")
		}()
		select {
		case <-held:
		case <-time.After(30 * time.Second):
			t.Fatal("the toggle never reached its scheduling-row read")
		}
		completed := make(chan struct{})
		wg.Add(1)
		go func() {
			defer wg.Done()
			defer close(completed)
			completionErr = u7cCompletion(t.Context(), db)
		}()
		waiting := mysqltest.AwaitLockWait(t, db, completed)
		close(release)
		wg.Wait()
		if !waiting {
			t.Fatalf("the completion's ensure never waited on the toggle's gap lock (toggle = %v, completion = %v)", toggleErr, completionErr)
		}
		if toggleErr != nil || completionErr != nil {
			t.Fatalf("toggle = %v, completion = %v; want both done (no deadlock)", toggleErr, completionErr)
		}
		if got := documentStatus(t); got != "0" {
			t.Fatalf("status %s, want 0", got)
		}
		u7cWantBacklog(t, "doc_completed")
	})
}

// T4m: a revert whose restore transaction waits on the scheduling row (held by
// another connection) fails at its bound; the dead transaction keeps its
// document row lock until its wait ends, so the holder lets go as the fallback
// starts. The fallback restores the status on a context of its own, the store
// restore follows, and the best-effort event lands last.
func TestRC649U7cT4m_RestoreTransactionTimesOutAndTheFallbackRestores(t *testing.T) {
	previousRestore, previousEvent := statusRevertTimeout, statusRevertEventTimeout
	statusRevertTimeout, statusRevertEventTimeout = 2*time.Second, 2*time.Second
	t.Cleanup(func() { statusRevertTimeout, statusRevertEventTimeout = previousRestore, previousEvent })
	db := u7cMySQL(t, "u7c_t4m", 7, true)
	core, logs := observer.New(zapcore.WarnLevel)
	previousLogger := common.Logger
	common.Logger = zap.New(core)
	t.Cleanup(func() { common.Logger = previousLogger })

	var holder *gorm.DB
	var release sync.Once
	releaseHolder := func() {
		release.Do(func() {
			if holder != nil {
				holder.Commit()
			}
		})
	}
	t.Cleanup(releaseHolder)
	var armed atomic.Bool
	var updates atomic.Int32
	callbacks := db.Callback()
	if err := callbacks.Update().Before("gorm:update").Register("u7c:release-at-fallback", func(tx *gorm.DB) {
		// The first document update after the holder took the row is the
		// restore transaction's, the second is the fallback's.
		if tx.Statement.Table == "document" && armed.Load() && updates.Add(1) == 2 {
			releaseHolder()
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = callbacks.Update().Remove("u7c:release-at-fallback") })

	eng := newU7cEngine(t, 1)
	eng.onCall = func(call int) {
		if call != 1 {
			return
		}
		holder = db.Begin()
		var row entity.KnowledgeCompileDataset
		if err := holder.Clauses(clause.Locking{Strength: "UPDATE"}).Where("dataset_id = ?", "kb-1").First(&row).Error; err != nil {
			panic(err)
		}
		armed.Store(true)
	}
	svc := testDocumentService(t)
	svc.docEngine = eng

	var doc entity.Document
	var kb entity.Knowledgebase
	if err := db.First(&doc, "id = ?", "doc-1").Error; err != nil {
		t.Fatal(err)
	}
	if err := db.First(&kb, "id = ?", "kb-1").Error; err != nil {
		t.Fatal(err)
	}
	err := svc.updateDocumentStatusOnly(t.Context(), &doc, &kb, 0)
	if err == nil {
		t.Fatal("toggle reported success")
	}
	var myErr *mysqldriver.MySQLError
	if errors.As(err, &myErr) && myErr.Number == 1213 {
		t.Fatalf("toggle = %v, want no deadlock", err)
	}
	// The restore transaction's own failure is only logged: it must be the
	// bound, not a deadlock victim.
	failed := false
	for _, entry := range logs.All() {
		if strings.Contains(entry.Message, "the restore transaction failed") {
			failed = true
			text := entry.ContextMap()["error"]
			if s, _ := text.(string); strings.Contains(s, "1213") || strings.Contains(strings.ToLower(s), "deadlock") {
				t.Fatalf("the restore transaction failed with %q, want the bound, not a deadlock", s)
			}
		}
	}
	if !failed {
		t.Fatalf("warnings %v; want the restore transaction's failure at its bound", logs.All())
	}
	if got := documentStatus(t); got != "1" {
		t.Fatalf("status %s, want 1 restored by the fallback", got)
	}
	if eng.calls != 2 {
		t.Fatalf("text writes %d, want the toggle's and the restore", eng.calls)
	}
	if len(eng.ctxErrs) != 2 || eng.ctxErrs[1] != nil {
		t.Fatalf("context error at each text write = %v, want the store restore on a live context of its own", eng.ctxErrs)
	}
	u7cWantBacklog(t, "doc_disabled", "doc_enabled")
}
