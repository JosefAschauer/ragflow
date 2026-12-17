//go:build integration

package document

import (
	"context"
	"fmt"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"ragflow/internal/dao"
	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/permission"
	"ragflow/internal/service/dataset"
	"ragflow/internal/storage"

	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

type noopDocumentPurger struct{}

func (noopDocumentPurger) PurgeDocument(context.Context, string, string, string) error { return nil }

// TestInsertAfterDatasetDeleteLockedItsDocumentsWaitsOnMySQL pins RC-172's
// barrier (docs/develop/audits/rc158_171_172_tx_20261127/design.md U3): the
// dataset delete is paused right after its locking read of the dataset's
// documents; an upload into the dataset then waits at its document INSERT (the
// kb_id range is held, also when the dataset has no document), the delete
// commits, and the upload finds no knowledgebase row and rolls back. No
// document of the deleted dataset is left.
func TestInsertAfterDatasetDeleteLockedItsDocumentsWaitsOnMySQL(t *testing.T) {
	for _, populated := range []bool{false, true} {
		t.Run(fmt.Sprintf("populated=%v", populated), func(t *testing.T) {
			testInsertAfterDatasetDeleteLockedItsDocuments(t, populated)
		})
	}
}

func testInsertAfterDatasetDeleteLockedItsDocuments(t *testing.T, populated bool) {
	db := mysqltest.Open(t, "rc172_late_insert_it", "")
	if err := db.AutoMigrate(&entity.Knowledgebase{}, &entity.Document{}, &entity.ForkDatasetProfile{},
		&entity.ForkDocumentConfig{}, &entity.ForkObjectInventory{}, &entity.File{}, &entity.File2Document{}, &entity.Task{},
		&entity.IngestionTask{}, &entity.UserTenant{}, &entity.KnowledgeCompileDataset{}, &entity.KnowledgeCompileBacklog{}, &entity.KnowledgeCompileInflight{}, &entity.WikiDocumentDirty{}, &entity.FileCommit{}, &entity.FileCommitItem{}); err != nil {
		t.Fatal(err)
	}
	active := string(entity.StatusValid)
	if err := db.Create(&entity.UserTenant{ID: "tenant-1-owner", UserID: "tenant-1", TenantID: "tenant-1",
		Role: string(permission.RoleOwner), InvitedBy: "tenant-1", Status: &active}).Error; err != nil {
		t.Fatal(err)
	}
	previousDB := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previousDB })
	raise, lower, fence := forkrun.RaiseBumpPending, forkrun.LowerBumpPending, forkrun.VGFenceLocks
	locks, purgers := forkrun.RunLocks, forkrun.Purgers
	t.Cleanup(func() {
		forkrun.RaiseBumpPending, forkrun.LowerBumpPending, forkrun.VGFenceLocks = raise, lower, fence
		forkrun.RunLocks, forkrun.Purgers = locks, purgers
	})
	forkrun.RaiseBumpPending = func(context.Context, string) error { return nil }
	forkrun.LowerBumpPending = func(context.Context, string) error { return nil }
	forkrun.VGFenceLocks = func(string, string) (forkrun.Lock, error) { return freeVGFence{}, nil }
	forkrun.RunLocks = func(string, string) (forkrun.Lock, error) { return freeVGFence{}, nil }
	forkrun.Purgers = func() (forkrun.Purger, error) { return noopDocumentPurger{}, nil }
	factory := storage.GetStorageFactory()
	previousStorage := factory.GetStorage()
	factory.SetStorage(storage.NewMemoryStorage())
	t.Cleanup(func() { factory.SetStorage(previousStorage) })

	const kbID = "fedcba9876543210fedcba9876543210"
	if err := db.Create(&entity.Knowledgebase{ID: kbID, TenantID: "tenant-1", Name: "late", ParserID: "general",
		CreatedBy: "tenant-1", Permission: "me", EmbdID: "e"}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: kbID, Profile: entity.ForkProfileV1, ParserConfig: entity.JSONMap{"k": "v"}}).Error; err != nil {
		t.Fatal(err)
	}
	if populated {
		if err := db.Create(&entity.Document{ID: "doc-old", KbID: kbID, ParserID: "general", ParserConfig: entity.JSONMap{},
			Type: "pdf", CreatedBy: "tenant-1", Suffix: "pdf"}).Error; err != nil {
			t.Fatal(err)
		}
	}

	// Pause the delete once, right after its locking read of the documents.
	var armed atomic.Bool
	armed.Store(true)
	held, release := make(chan struct{}), make(chan struct{})
	if err := db.Callback().Query().After("gorm:query").Register("it:rc172-pause", func(tx *gorm.DB) {
		if tx.Statement.Table != "document" || tx.Error != nil {
			return
		}
		c, ok := tx.Statement.Clauses["FOR"]
		if !ok {
			return
		}
		if l, ok := c.Expression.(clause.Locking); !ok || !strings.EqualFold(l.Strength, "UPDATE") {
			return
		}
		if !armed.CompareAndSwap(true, false) {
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
	t.Cleanup(func() { _ = db.Callback().Query().Remove("it:rc172-pause") })

	var insertErr, deleteErr error
	var wg sync.WaitGroup
	deleted, inserted := make(chan struct{}), make(chan struct{})
	wg.Add(1)
	go func() {
		defer wg.Done()
		defer close(deleted)
		_, _, deleteErr = dataset.NewDatasetService().DeleteDatasets(permission.WithIdentity(context.Background(), "tenant-1", "tenant-1"), []string{kbID}, false)
	}()
	select {
	case <-held:
	case <-deleted:
		t.Fatalf("the dataset delete ended before its document lock: %v", deleteErr)
	}
	wg.Add(1)
	go func() {
		defer wg.Done()
		defer close(inserted)
		doc := &entity.Document{ID: "doc-late", KbID: kbID, ParserID: "general", ParserConfig: entity.JSONMap{},
			Type: "pdf", CreatedBy: "tenant-1", Suffix: "pdf"}
		_, insertErr = testDocumentService(t).InsertDocument(context.Background(), doc, nil)
	}()
	waiting := mysqltest.AwaitLockWait(t, db, inserted)
	close(release)
	wg.Wait()
	if !waiting {
		t.Fatalf("the upload did not wait for the delete's document lock (upload = %v, delete = %v)", insertErr, deleteErr)
	}
	if deleteErr != nil {
		t.Fatalf("dataset delete = %v; want it done", deleteErr)
	}
	if insertErr == nil || !strings.Contains(insertErr.Error(), "not found") {
		t.Fatalf("upload = %v; want it rolled back on the gone knowledgebase", insertErr)
	}
	var left int64
	if err := db.Model(&entity.Document{}).Where("kb_id = ?", kbID).Count(&left).Error; err != nil || left != 0 {
		t.Fatalf("documents of the deleted dataset = %d, %v; want 0", left, err)
	}
}
