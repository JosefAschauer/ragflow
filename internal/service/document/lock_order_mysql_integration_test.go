//go:build integration

package document

import (
	"context"
	"errors"
	"sync"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/permission"
	"ragflow/internal/service/dataset"
	"ragflow/internal/storage"

	"gorm.io/gorm"
)

type pauseAfterKBUpdate struct{}

// freeVGFence is a visual-graph fence lock nobody else holds.
type freeVGFence struct{}

func (freeVGFence) AcquireWithin(context.Context) (bool, error) { return true, nil }
func (freeVGFence) Renew(context.Context) bool                  { return true }
func (freeVGFence) Release(context.Context) bool                { return true }

// TestUploadRacingDatasetDeleteDoesNotDeadlockOnMySQL pins rebase invariant
// L18's lock order on MySQL (review_f_d finding 1): an upload into a fork
// dataset is paused right after it has locked the knowledgebase row
// (doc_num), a dataset delete of the same dataset starts and waits, then the
// upload goes on to the profile row. With the delete taking the fork rows
// before the knowledgebase row, the two wait on each other and InnoDB aborts
// one of them; in L18's order the delete waits for the upload, the upload
// succeeds, and the delete then sees a document its cleanup did not cover and
// refuses with ErrDatasetChanged, every row kept (RC-172; before, it deleted
// the dataset and left the new document behind). Neither side is a deadlock
// victim. It runs on the MySQL server of FORKQUERY_TEST_MYSQL_DSN (a server
// DSN ending in "/", never the lab's database), in FORKQUERY_TEST_MYSQL_DB or
// its own database (mysqltest.Open).
func TestUploadRacingDatasetDeleteDoesNotDeadlockOnMySQL(t *testing.T) {
	db := mysqltest.Open(t, "forksettings_lock_it", "")
	if err := db.AutoMigrate(&entity.Knowledgebase{}, &entity.Document{}, &entity.ForkDatasetProfile{},
		&entity.ForkDocumentConfig{}, &entity.ForkObjectInventory{}, &entity.File{}, &entity.File2Document{}, &entity.Task{},
		&entity.UserTenant{}, &entity.KnowledgeCompileDataset{}, &entity.KnowledgeCompileBacklog{}, &entity.KnowledgeCompileInflight{}, &entity.WikiDocumentDirty{}, &entity.FileCommit{}, &entity.FileCommitItem{}); err != nil {
		t.Fatal(err)
	}
	// The dataset permission check resolves the tenant's active owner.
	active := string(entity.StatusValid)
	if err := db.Create(&entity.UserTenant{ID: "tenant-1-owner", UserID: "tenant-1", TenantID: "tenant-1",
		Role: string(permission.RoleOwner), InvitedBy: "tenant-1", Status: &active}).Error; err != nil {
		t.Fatal(err)
	}
	previousDB := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previousDB })
	// The fork dataset's delete bumps its visual-graph token under the fence;
	// this test has no Kvrocks.
	raise, lower, fence := forkrun.RaiseBumpPending, forkrun.LowerBumpPending, forkrun.VGFenceLocks
	t.Cleanup(func() { forkrun.RaiseBumpPending, forkrun.LowerBumpPending, forkrun.VGFenceLocks = raise, lower, fence })
	forkrun.RaiseBumpPending = func(context.Context, string) error { return nil }
	forkrun.LowerBumpPending = func(context.Context, string) error { return nil }
	forkrun.VGFenceLocks = func(string, string) (forkrun.Lock, error) { return freeVGFence{}, nil }
	factory := storage.GetStorageFactory()
	previousStorage := factory.GetStorage()
	factory.SetStorage(storage.NewMemoryStorage())
	t.Cleanup(func() { factory.SetStorage(previousStorage) })

	const kbID = "0123456789abcdef0123456789abcdef"
	if err := db.Create(&entity.Knowledgebase{ID: kbID, TenantID: "tenant-1", Name: "race", ParserID: "general",
		CreatedBy: "tenant-1", Permission: "me", EmbdID: "e"}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: kbID, Profile: entity.ForkProfileV1, ParserConfig: entity.JSONMap{"k": "v"}}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.ForkDocumentConfig{DocID: "doc-old", KbID: kbID, ParserConfig: entity.JSONMap{}}).Error; err != nil {
		t.Fatal(err)
	}

	held, release := make(chan struct{}), make(chan struct{})
	var once sync.Once
	if err := db.Callback().Update().After("gorm:update").Register("it:pause-after-kb-update", func(tx *gorm.DB) {
		if tx.Statement.Context.Value(pauseAfterKBUpdate{}) == nil || tx.Statement.Table != "knowledgebase" {
			return
		}
		once.Do(func() {
			close(held)
			select {
			case <-release:
			case <-time.After(60 * time.Second):
			}
		})
	}); err != nil {
		t.Fatal(err)
	}

	var insertErr, deleteErr error
	var deleteCode common.ErrorCode
	var wg sync.WaitGroup
	wg.Add(1)
	go func() {
		defer wg.Done()
		ctx := context.WithValue(context.Background(), pauseAfterKBUpdate{}, true)
		doc := &entity.Document{ID: "doc-new", KbID: kbID, ParserID: "general", ParserConfig: entity.JSONMap{},
			Type: "pdf", CreatedBy: "tenant-1", Suffix: "pdf"}
		_, insertErr = testDocumentService(t).InsertDocument(ctx, doc, nil)
	}()
	select {
	case <-held:
	case <-time.After(30 * time.Second):
		t.Fatal("the upload never reached its knowledgebase update")
	}
	deleted := make(chan struct{})
	wg.Add(1)
	go func() {
		defer wg.Done()
		defer close(deleted)
		_, deleteCode, deleteErr = dataset.NewDatasetService().DeleteDatasets(permission.WithIdentity(context.Background(), "tenant-1", "tenant-1"), []string{kbID}, false)
	}()
	// Wait until the delete waits on a lock of this test's database (bounded).
	waiting := mysqltest.AwaitLockWait(t, db, deleted)
	close(release)
	wg.Wait()
	if !waiting {
		t.Fatalf("the dataset delete never waited on the upload's locks (upload = %v, dataset delete = %v)", insertErr, deleteErr)
	}
	if insertErr != nil || !errors.Is(deleteErr, dataset.ErrDatasetChanged) || deleteCode != common.CodeConflict {
		t.Fatalf("upload = %v, dataset delete = %d %v; want the upload done and the delete refused with ErrDatasetChanged, CodeConflict (no deadlock)", insertErr, deleteCode, deleteErr)
	}
	for _, c := range []struct {
		model any
		where string
	}{{&entity.Knowledgebase{}, "id = ?"}, {&entity.ForkDatasetProfile{}, "kb_id = ?"}} {
		var left int64
		if err := db.Model(c.model).Where(c.where, kbID).Count(&left).Error; err != nil || left != 1 {
			t.Fatalf("%T rows after the refused delete = %d, %v; want 1", c.model, left, err)
		}
	}
	var docs int64
	if err := db.Model(&entity.Document{}).Where("id = ?", "doc-new").Count(&docs).Error; err != nil || docs != 1 {
		t.Fatalf("the uploaded document after the refused delete = %d, %v; want 1", docs, err)
	}
}
