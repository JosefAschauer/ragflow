//go:build integration

package document

import (
	"context"
	"os"
	"sync"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/permission"
	"ragflow/internal/storage"

	"gorm.io/driver/mysql"
	"gorm.io/gorm"
	"gorm.io/gorm/logger"
)

type pauseAfterKBLock struct{}

// TestForkApplyRacingUploadAndPatchDoesNotDeadlockOnMySQL pins the fork
// apply's L18 order on MySQL (D15 §12.2 §3.6, last Go cell): the apply is
// paused right after it has locked every document row, their tasks and the
// knowledgebase row; an upload into the same dataset then waits on it, and a
// document PATCH's fork-row write (UpdateDocumentConfig, the config row
// only) commits meanwhile. Released, the apply plans from the PATCH's row
// and all three succeed: no lock cycle. It runs on the MySQL server of
// FORKQUERY_TEST_MYSQL_DSN (a server DSN ending in "/", never the lab's
// database) in its own database.
func TestForkApplyRacingUploadAndPatchDoesNotDeadlockOnMySQL(t *testing.T) {
	dsn := os.Getenv("FORKQUERY_TEST_MYSQL_DSN")
	if dsn == "" {
		t.Skip("FORKQUERY_TEST_MYSQL_DSN is not set")
	}
	const schema = "fork_apply_lock_it"
	config := &gorm.Config{TranslateError: true, Logger: logger.Default.LogMode(logger.Silent)}
	server, err := gorm.Open(mysql.Open(dsn), config)
	if err != nil {
		t.Fatal(err)
	}
	if err := server.Exec("CREATE DATABASE " + schema).Error; err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { server.Exec("DROP DATABASE " + schema) })
	db, err := gorm.Open(mysql.Open(dsn+schema+"?charset=utf8mb4&parseTime=True"), config)
	if err != nil {
		t.Fatal(err)
	}
	if err := db.AutoMigrate(&entity.Knowledgebase{}, &entity.Document{}, &entity.ForkDatasetProfile{},
		&entity.ForkDocumentConfig{}, &entity.ForkObjectInventory{}, &entity.File{}, &entity.File2Document{}, &entity.Task{},
		&entity.IngestionTask{}, &entity.UserTenant{}); err != nil {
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
	factory := storage.GetStorageFactory()
	previousStorage := factory.GetStorage()
	factory.SetStorage(storage.NewMemoryStorage())
	t.Cleanup(func() { factory.SetStorage(previousStorage) })

	const kbID = "0123456789abcdef0123456789abcdef"
	if err := db.Create(&entity.Knowledgebase{ID: kbID, TenantID: "tenant-1", Name: "race", ParserID: "general",
		CreatedBy: "tenant-1", Permission: "me", EmbdID: "e", Status: &active}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: kbID, Profile: entity.ForkProfileV1,
		ParserConfig: entity.JSONMap{"layout_recognize": "DeepDOC", "enable_vision_rag": true}}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.Document{ID: "doc-1", KbID: kbID, ParserID: "general", ParserConfig: entity.JSONMap{},
		Type: "pdf", CreatedBy: "tenant-1", Suffix: "pdf"}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.ForkDocumentConfig{DocID: "doc-1", KbID: kbID,
		ParserConfig: entity.JSONMap{"layout_recognize": "Docling", "enable_vision_rag": true}}).Error; err != nil {
		t.Fatal(err)
	}

	held, release := make(chan struct{}), make(chan struct{})
	var once sync.Once
	if err := db.Callback().Query().After("gorm:query").Register("it:pause-after-kb-lock", func(tx *gorm.DB) {
		if tx.Statement.Context.Value(pauseAfterKBLock{}) == nil || tx.Statement.Table != "knowledgebase" {
			return
		}
		if _, locking := tx.Statement.Clauses["FOR"]; !locking {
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

	var result *ApplyDatasetParserConfigResponse
	var applyCode common.ErrorCode
	var applyErr, insertErr error
	var wg sync.WaitGroup
	wg.Add(1)
	go func() {
		defer wg.Done()
		ctx := context.WithValue(context.Background(), pauseAfterKBLock{}, true)
		ctx = permission.WithSubject(ctx, permission.Subject{UserID: "tenant-1", TenantID: "tenant-1"})
		result, applyCode, applyErr = testDocumentService(t).ApplyDatasetParserConfig(ctx, "tenant-1", kbID)
	}()
	select {
	case <-held:
	case <-time.After(30 * time.Second):
		t.Fatal("the apply never reached its knowledgebase lock")
	}
	// The PATCH's fork-row write locks only the config row: it commits while
	// the apply holds the document and knowledgebase rows.
	patched := make(chan error, 1)
	go func() {
		_, err := dao.NewForkProfileDAO().UpdateDocumentConfig(context.Background(), db, "doc-1",
			func(_ *gorm.DB, stored map[string]any) (map[string]any, bool, error) {
				stored["enable_vision_rag"] = false
				return stored, true, nil
			})
		patched <- err
	}()
	select {
	case err := <-patched:
		if err != nil {
			t.Fatalf("PATCH write = %v", err)
		}
	case <-time.After(30 * time.Second):
		t.Fatal("the PATCH write waited on the apply")
	}
	wg.Add(1)
	go func() {
		defer wg.Done()
		doc := &entity.Document{ID: "doc-new", KbID: kbID, ParserID: "general", ParserConfig: entity.JSONMap{},
			Type: "pdf", CreatedBy: "tenant-1", Suffix: "pdf"}
		_, insertErr = testDocumentService(t).InsertDocument(context.Background(), doc, nil)
	}()
	waiting := false
	for i := 0; i < 200 && !waiting; i++ {
		var n int64
		if err := server.Raw(`SELECT COUNT(*) FROM performance_schema.data_lock_waits w
			JOIN performance_schema.data_locks l ON l.ENGINE_LOCK_ID = w.REQUESTING_ENGINE_LOCK_ID
			WHERE l.OBJECT_SCHEMA = ?`, schema).Scan(&n).Error; err != nil {
			t.Fatal(err)
		}
		waiting = n > 0
		if !waiting {
			time.Sleep(50 * time.Millisecond)
		}
	}
	close(release)
	wg.Wait()
	if !waiting {
		t.Fatalf("the upload never waited on the apply's locks (apply = %v, upload = %v)", applyErr, insertErr)
	}
	if applyErr != nil || applyCode != common.CodeSuccess || insertErr != nil {
		t.Fatalf("apply = %d, %v; upload = %v; want both to succeed (no deadlock)", applyCode, applyErr, insertErr)
	}
	if result.TotalDocuments != 1 || result.UpdatedDocuments != 1 {
		t.Fatalf("apply counts = %+v; want the one pre-existing document updated", result)
	}
	row, err := dao.NewForkProfileDAO().GetDocumentConfig(context.Background(), db, "doc-1")
	if err != nil || row == nil || row.ParserConfig["enable_vision_rag"] != false || row.ParserConfig["layout_recognize"] != "DeepDOC" {
		t.Fatalf("doc-1 row = %+v, %v; want the snapshot with the PATCH's enable_vision_rag=false", row, err)
	}
}
