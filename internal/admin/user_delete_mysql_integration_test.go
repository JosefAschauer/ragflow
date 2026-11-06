//go:build integration

package admin

import (
	"context"
	"errors"
	"os"
	"strings"
	"sync"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	servicepkg "ragflow/internal/service"

	mysqldriver "github.com/go-sql-driver/mysql"
	"gorm.io/driver/mysql"
	"gorm.io/gorm"
	"gorm.io/gorm/logger"
)

type pauseUserDelete struct{}

type nopTaskPublisher struct{}

func (nopTaskPublisher) PublishTaskMessage(string, common.TaskMessage) error { return nil }

// lockOrderRanked is the lock order's ranked tables (rebase invariant L18).
var lockOrderRanked = map[string]bool{"document": true, "ingestion_task": true, "knowledgebase": true,
	"fork_dataset_profile": true, "fork_object_inventory": true, "fork_document_config": true, "task": true}

// TestRunCreationRacingUserDeleteDoesNotDeadlockOnMySQL pins P5 of the
// lock-order design on MySQL: admin user delete pauses right after its first
// statement on a ranked table, a run request for the user's CREATED task T on
// the user's document D starts (ensureRunIdentity: document FOR UPDATE, then
// the task) and waits, then the delete goes on. In the lock order (document,
// then ingestion_task) the delete holds D first, the run waits on D, the
// delete takes T freely and commits, and the run finds no document. With the
// tasks locked first (the old order) the delete holds T, the run holds D and
// waits on T, and the delete's document delete closes the cycle: InnoDB kills
// one side with 1213. The dataset has no fork profile, so the delete takes no
// run lease and needs no engine; a fork dataset's run request takes no lease
// either, so the database order is the same. SQLite cannot show this (it
// locks the whole database). It runs on the MySQL server of
// FORKQUERY_TEST_MYSQL_DSN (a server DSN ending in "/", never the lab's
// database) in its own database.
func TestRunCreationRacingUserDeleteDoesNotDeadlockOnMySQL(t *testing.T) {
	dsn := os.Getenv("FORKQUERY_TEST_MYSQL_DSN")
	if dsn == "" {
		t.Skip("FORKQUERY_TEST_MYSQL_DSN is not set")
	}
	const schema = "user_delete_lock_it"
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
	if err := db.AutoMigrate(userDeletionTables()...); err != nil {
		t.Fatal(err)
	}
	previousDB := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previousDB })

	const kbID, docID, taskID = "0123456789abcdef0123456789abcdef", "d0000000000000000000000000000001", "t0000000000000000000000000000001"
	if err := db.Create(&entity.User{ID: "u0000000000000000000000000000001", Email: "race@example.com", Nickname: "race",
		IsActive: "0", IsAuthenticated: "1", IsAnonymous: "0"}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.Knowledgebase{ID: kbID, TenantID: "tenant-other", Name: "race", ParserID: "general",
		CreatedBy: "u0000000000000000000000000000001", Permission: "me", EmbdID: "e"}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.Document{ID: docID, KbID: kbID, ParserID: "general", ParserConfig: entity.JSONMap{},
		Type: "pdf", CreatedBy: "u0000000000000000000000000000001", Suffix: "pdf"}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.IngestionTask{ID: taskID, UserID: "u0000000000000000000000000000001", DocumentID: docID,
		DatasetID: kbID, Status: common.CREATED, Schema: entity.JSONMap{}}).Error; err != nil {
		t.Fatal(err)
	}

	// The pause: after the delete's first statement on a ranked table that
	// takes row locks (a plain read, such as the task id pluck, does not).
	held, release := make(chan struct{}), make(chan struct{})
	var once sync.Once
	pause := func(tx *gorm.DB) {
		if tx.Statement.Context.Value(pauseUserDelete{}) == nil || !lockOrderRanked[tx.Statement.Table] || tx.Error != nil {
			return
		}
		once.Do(func() {
			t.Logf("delete paused after %q", tx.Statement.SQL.String())
			close(held)
			select {
			case <-release:
			case <-time.After(60 * time.Second):
			}
		})
	}
	pauseLocking := func(tx *gorm.DB) {
		if _, locking := tx.Statement.Clauses["FOR"]; locking {
			pause(tx)
		}
	}
	const name = "it:pause-user-delete"
	for _, err := range []error{
		db.Callback().Create().After("gorm:create").Register(name, pause),
		db.Callback().Update().After("gorm:update").Register(name, pause),
		db.Callback().Delete().After("gorm:delete").Register(name, pause),
		db.Callback().Query().After("gorm:query").Register(name, pauseLocking),
	} {
		if err != nil {
			t.Fatal(err)
		}
	}

	service := NewService()
	service.deleteEngine, service.deleteStorage = &deletionEngine{}, &deletionStorage{}
	var deleteErr, runErr error
	var wg sync.WaitGroup
	wg.Add(1)
	go func() {
		defer wg.Done()
		_, deleteErr = service.DeleteUser(context.WithValue(context.Background(), pauseUserDelete{}, true), "race@example.com")
	}()
	select {
	case <-held:
	case <-time.After(30 * time.Second):
		t.Fatal("the user delete never reached a ranked statement")
	}
	tasks := servicepkg.NewIngestionTaskService()
	tasks.SetTaskPublisher(nopTaskPublisher{})
	wg.Add(1)
	go func() {
		defer wg.Done()
		_, runErr = tasks.CreateAndEnqueue(context.Background(), &entity.IngestionTask{ID: taskID, UserID: "u0000000000000000000000000000001",
			DocumentID: docID, DatasetID: kbID, Schema: entity.JSONMap{}})
	}()
	// Wait until the run request waits on a row lock of this test's
	// database (bounded; a wait in another database does not count).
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
	if !waiting {
		var rows []map[string]any
		server.Raw("SELECT trx_state, trx_query FROM information_schema.innodb_trx").Scan(&rows)
		t.Logf("innodb_trx: %v", rows)
	}
	close(release)
	wg.Wait()
	if !waiting {
		t.Fatalf("the run request never waited on the delete's locks (delete = %v, run = %v)", deleteErr, runErr)
	}
	for _, err := range []error{deleteErr, runErr} {
		var mysqlErr *mysqldriver.MySQLError
		if errors.As(err, &mysqlErr) && mysqlErr.Number == 1213 || err != nil && strings.Contains(err.Error(), "1213") {
			t.Fatalf("delete = %v, run = %v; want no deadlock", deleteErr, runErr)
		}
	}
	if deleteErr != nil {
		t.Fatalf("delete = %v; want it to succeed", deleteErr)
	}
	if !errors.Is(runErr, gorm.ErrRecordNotFound) {
		t.Fatalf("run = %v; want the run to find its document gone", runErr)
	}
}
