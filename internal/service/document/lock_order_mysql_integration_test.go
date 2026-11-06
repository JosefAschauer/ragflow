//go:build integration

package document

import (
	"context"
	"os"
	"sync"
	"testing"
	"time"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/permission"
	"ragflow/internal/service/dataset"
	"ragflow/internal/storage"

	"gorm.io/driver/mysql"
	"gorm.io/gorm"
	"gorm.io/gorm/logger"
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
// one of them; in L18's order the delete waits for the upload and both
// succeed. It runs on the MySQL server of FORKQUERY_TEST_MYSQL_DSN (a server
// DSN ending in "/", never the lab's database) in its own database.
func TestUploadRacingDatasetDeleteDoesNotDeadlockOnMySQL(t *testing.T) {
	dsn := os.Getenv("FORKQUERY_TEST_MYSQL_DSN")
	if dsn == "" {
		t.Skip("FORKQUERY_TEST_MYSQL_DSN is not set")
	}
	config := &gorm.Config{TranslateError: true, Logger: logger.Default.LogMode(logger.Silent)}
	server, err := gorm.Open(mysql.Open(dsn), config)
	if err != nil {
		t.Fatal(err)
	}
	if err := server.Exec("CREATE DATABASE forksettings_lock_it").Error; err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { server.Exec("DROP DATABASE forksettings_lock_it") })
	db, err := gorm.Open(mysql.Open(dsn+"forksettings_lock_it?charset=utf8mb4&parseTime=True"), config)
	if err != nil {
		t.Fatal(err)
	}
	if err := db.AutoMigrate(&entity.Knowledgebase{}, &entity.Document{}, &entity.ForkDatasetProfile{},
		&entity.ForkDocumentConfig{}, &entity.ForkObjectInventory{}, &entity.File{}, &entity.File2Document{}, &entity.Task{},
		&entity.UserTenant{}); err != nil {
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
	wg.Add(1)
	go func() {
		defer wg.Done()
		_, _, deleteErr = dataset.NewDatasetService().DeleteDatasets(context.Background(), []string{kbID}, false, permission.Subject{UserID: "tenant-1", TenantID: "tenant-1"})
	}()
	// Wait until the delete waits on this test's knowledgebase row (bounded;
	// a lock wait of any other database on the server does not count).
	waiting := false
	for i := 0; i < 200 && !waiting; i++ {
		var n int64
		if err := server.Raw(`SELECT COUNT(*) FROM performance_schema.data_lock_waits w
			JOIN performance_schema.data_locks l ON l.ENGINE_LOCK_ID = w.REQUESTING_ENGINE_LOCK_ID
			WHERE l.OBJECT_SCHEMA = ? AND l.OBJECT_NAME = ?`, "forksettings_lock_it", "knowledgebase").Scan(&n).Error; err != nil {
			t.Fatal(err)
		}
		waiting = n > 0
		if !waiting {
			time.Sleep(50 * time.Millisecond)
		}
	}
	if !waiting {
		var rows []map[string]any
		server.Raw("SELECT trx_state, trx_query FROM information_schema.innodb_trx").Scan(&rows)
		t.Logf("innodb_trx: %v", rows)
		var procs []map[string]any
		server.Raw("SELECT state, info FROM information_schema.processlist WHERE info IS NOT NULL").Scan(&procs)
		t.Logf("processlist: %v", procs)
	}
	close(release)
	wg.Wait()
	if !waiting {
		t.Fatalf("the dataset delete never waited on the upload's locks (upload = %v, dataset delete = %v)", insertErr, deleteErr)
	}
	if insertErr != nil || deleteErr != nil {
		t.Fatalf("upload = %v, dataset delete = %v; want both to succeed (no deadlock)", insertErr, deleteErr)
	}
	var left int64
	if err := db.Model(&entity.ForkDatasetProfile{}).Where("kb_id = ?", kbID).Count(&left).Error; err != nil || left != 0 {
		t.Fatalf("profile rows after the delete = %d, %v; want 0", left, err)
	}
}
