package migration

import (
	"context"
	"errors"
	"testing"

	"gorm.io/gorm"

	"ragflow/internal/entity"
)

// TestMigrationLockRunsInOneTransactionOnSQLite pins G1-b's SQLite branch (the
// tag's, which replaced the lab's lock-free one): run gets a transaction of
// the given database, and a failed run leaves nothing it wrote.
func TestMigrationLockRunsInOneTransactionOnSQLite(t *testing.T) {
	ctx := t.Context()
	db := openMigrationTestDB(t)
	if err := db.AutoMigrate(&entity.DatabaseVersion{}); err != nil {
		t.Fatal(err)
	}
	failed := errors.New("failed run")
	var inTx bool
	err := withMigrationLock(ctx, db, func(_ context.Context, locked *gorm.DB) error {
		_, inTx = locked.Statement.ConnPool.(gorm.TxCommitter)
		if err := locked.Create(&entity.DatabaseVersion{ID: 7, Summary: "written by a failed run"}).Error; err != nil {
			return err
		}
		return failed
	})
	if !errors.Is(err, failed) {
		t.Fatalf("err = %v, want the run's error", err)
	}
	var rows int64
	if err := db.Model(&entity.DatabaseVersion{}).Count(&rows).Error; err != nil {
		t.Fatal(err)
	}
	if !inTx || rows != 0 {
		t.Fatalf("run in a transaction %v, rows left by the failed run %d; want a transaction and none", inTx, rows)
	}
}
