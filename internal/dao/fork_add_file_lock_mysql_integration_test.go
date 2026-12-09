//go:build integration

package dao

import (
	"context"
	"slices"
	"sync"
	"testing"
	"time"

	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"

	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

// daoAddFileFolderWaitQuery counts InnoDB lock waits of this database whose
// requested lock is an exclusive (X) lock on the PRIMARY record of the file
// row named by the argument (LOCK_DATA is the quoted primary key): a shared
// lock request would wait for the holder too, so the mode is part of the pin.
const daoAddFileFolderWaitQuery = `SELECT COUNT(*) FROM performance_schema.data_lock_waits w
	JOIN performance_schema.data_locks l ON l.ENGINE_LOCK_ID = w.REQUESTING_ENGINE_LOCK_ID
	WHERE l.OBJECT_SCHEMA = DATABASE() AND l.OBJECT_NAME = 'file' AND l.INDEX_NAME = 'PRIMARY'
	AND l.LOCK_MODE LIKE 'X%' AND l.LOCK_DATA = ?`

// awaitDAOAddFileFolderWait reports whether a statement waits for the
// folder's PRIMARY record lock before done closes or 20 s pass.
func awaitDAOAddFileFolderWait(t *testing.T, db *gorm.DB, folderID string, done <-chan struct{}) bool {
	t.Helper()
	deadline := time.After(20 * time.Second)
	for {
		var waits int64
		if err := db.Raw(daoAddFileFolderWaitQuery, "'"+folderID+"'").Scan(&waits).Error; err != nil {
			t.Fatal(err)
		}
		if waits > 0 {
			return true
		}
		select {
		case <-done:
			return false
		case <-deadline:
			mysqltest.DumpLockState(t, db)
			return false
		case <-time.After(20 * time.Millisecond):
		}
	}
}

// daoAddFileTxEvent is one statement of the link's writing path: the FOR UPDATE
// read of a file row or a create on file / file2document, with its pool.
type daoAddFileTxEvent struct {
	what string
	pool gorm.ConnPool
}

// recordDAOAddFileTx records, from now until the test ends, every locking read of
// file and every create on file and file2document on db.
func recordDAOAddFileTx(t *testing.T, db *gorm.DB) func() []daoAddFileTxEvent {
	t.Helper()
	var mu sync.Mutex
	var events []daoAddFileTxEvent
	add := func(what string, tx *gorm.DB) {
		mu.Lock()
		defer mu.Unlock()
		events = append(events, daoAddFileTxEvent{what: what, pool: tx.Statement.ConnPool})
	}
	lock := func(tx *gorm.DB) {
		if _, locking := tx.Statement.Clauses["FOR"]; locking && tx.Statement.Table == "file" {
			add("lock file", tx)
		}
	}
	create := func(tx *gorm.DB) {
		if table := tx.Statement.Table; table == "file" || table == "file2document" {
			add("create "+table, tx)
		}
	}
	if err := db.Callback().Query().Before("gorm:query").Register("test:wp17-daoAddFile-lock", lock); err != nil {
		t.Fatal(err)
	}
	if err := db.Callback().Create().Before("gorm:create").Register("test:wp17-daoAddFile-create", create); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		_ = db.Callback().Query().Remove("test:wp17-daoAddFile-lock")
		_ = db.Callback().Create().Remove("test:wp17-daoAddFile-create")
	})
	return func() []daoAddFileTxEvent {
		mu.Lock()
		defer mu.Unlock()
		return append([]daoAddFileTxEvent(nil), events...)
	}
}

// requireDAOAddFileOneTx checks that the folder lock and both creates ran, in that
// order, on one transaction: a lock taken outside the writing transaction
// (autocommit, or its own transaction) is released before the rows go in.
func requireDAOAddFileOneTx(t *testing.T, events []daoAddFileTxEvent) {
	t.Helper()
	var whats []string
	for _, e := range events {
		whats = append(whats, e.what)
	}
	want := []string{"lock file", "create file", "create file2document"}
	if !slices.Equal(whats, want) {
		t.Fatalf("writing path statements %v, want %v", whats, want)
	}
	if _, inTx := events[0].pool.(gorm.TxCommitter); !inTx {
		t.Fatalf("the folder lock ran outside a transaction (%T)", events[0].pool)
	}
	for _, e := range events[1:] {
		if e.pool != events[0].pool {
			t.Fatalf("%q ran on another connection than the folder lock: the lock is not held by the writing transaction", e.what)
		}
	}
}

// TestDAOAddFileFromKBWaitsForTheFolderLockOnMySQL pins WP17 Must-keep 2 on a
// real row lock for the DAO implementation (FileDAO.addFileFromKB, behind
// InitDatasetDocs): for a document with no file2document mapping it waits for
// the dataset folder's row while another transaction holds it FOR UPDATE (as
// LockParentFolder takes it). The wait is read from
// performance_schema.data_lock_waits on the folder's PRIMARY record, not from
// timing; after the holder commits, the File row and the mapping commit, on
// the same transaction that took the folder lock.
func TestDAOAddFileFromKBWaitsForTheFolderLockOnMySQL(t *testing.T) {
	db := mysqltest.Open(t, "wp17_dao_add_file_lock_it", "")
	if err := db.AutoMigrate(&entity.File{}, &entity.File2Document{}); err != nil {
		t.Fatal(err)
	}
	const folderID = "wp17-kb-folder"
	if err := db.Create(&entity.File{ID: folderID, ParentID: "root", TenantID: "tenant-1", CreatedBy: "tenant-1",
		Name: "kb", Type: "folder", SourceType: string(entity.FileSourceKnowledgebase)}).Error; err != nil {
		t.Fatal(err)
	}

	holder := db.Begin()
	t.Cleanup(func() { holder.Rollback() })
	var folders []entity.File
	if err := holder.WithContext(t.Context()).Clauses(clause.Locking{Strength: "UPDATE"}).Where("id = ?", folderID).Find(&folders).Error; err != nil || len(folders) != 1 {
		t.Fatalf("holder lock: %v (%d rows)", err, len(folders))
	}

	name := "doc.pdf"
	doc := &entity.Document{ID: "wp17-doc-1", KbID: "kb-1", Name: &name, Type: "pdf"}
	events := recordDAOAddFileTx(t, db)
	done := make(chan struct{})
	var addErr error
	go func() {
		defer close(done)
		addErr = NewFileDAO().addFileFromKB(context.Background(), db, doc, folderID, "tenant-1", "user-1", NewFile2DocumentDAO())
	}()
	waited := awaitDAOAddFileFolderWait(t, db, folderID, done)
	var filesWhileHeld int64
	if err := db.Model(&entity.File{}).Where("parent_id = ?", folderID).Count(&filesWhileHeld).Error; err != nil {
		t.Fatal(err)
	}
	if err := holder.Commit().Error; err != nil {
		t.Fatal(err)
	}
	select {
	case <-done:
	case <-time.After(30 * time.Second):
		t.Fatal("addFileFromKB did not finish after the holder committed")
	}
	if !waited || filesWhileHeld != 0 {
		t.Fatalf("waited on the folder row %v, File rows while held %d; want a wait on the folder's PRIMARY record and no row before the holder commits",
			waited, filesWhileHeld)
	}
	var files, mappings int64
	if err := db.Model(&entity.File{}).Where("parent_id = ? AND name = ?", folderID, name).Count(&files).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Model(&entity.File2Document{}).Where("document_id = ?", doc.ID).Count(&mappings).Error; err != nil {
		t.Fatal(err)
	}
	if addErr != nil || files != 1 || mappings != 1 {
		t.Fatalf("after the holder committed: err %v, File rows %d, mappings %d; want nil, 1, 1", addErr, files, mappings)
	}
	requireDAOAddFileOneTx(t, events())
}
