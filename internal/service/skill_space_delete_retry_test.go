package service

import (
	"context"
	"errors"
	"fmt"
	"sync/atomic"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/permission"

	mysqldriver "github.com/go-sql-driver/mysql"
	"gorm.io/gorm"
)

// spaceDeleteFixture is createSpaceConflictFixture plus a space at "2" whose
// folder is the fixture's "stale-space" (holding "stale-file"), and a counted
// retry wait in place of the five-second pause.
type spaceDeleteFixture struct {
	db    *gorm.DB
	svc   *SkillSpaceService
	ctx   context.Context
	waits *int32
}

func newSpaceDeleteFixture(t *testing.T) *spaceDeleteFixture {
	t.Helper()
	db, svc, ctx, _ := createSpaceConflictFixture(t)
	if err := db.Create(&entity.SkillSpace{
		ID: "space-1", UserID: "user-1", TenantID: "tenant-1", Name: "space",
		FolderID: "stale-space", Status: entity.SpaceStatusDeleting,
	}).Error; err != nil {
		t.Fatal(err)
	}
	var waits int32
	previous := spaceFolderRetryWait
	spaceFolderRetryWait = func() { atomic.AddInt32(&waits, 1) }
	t.Cleanup(func() { spaceFolderRetryWait = previous })
	return &spaceDeleteFixture{db: db, svc: svc, ctx: ctx, waits: &waits}
}

func (f *spaceDeleteFixture) status(t *testing.T) string {
	t.Helper()
	stored, err := dao.NewSkillSpaceDAO().GetByIDAnyStatus(context.Background(), f.db, "space-1")
	if err != nil {
		t.Fatalf("reload space: %v", err)
	}
	return stored.Status
}

func (f *spaceDeleteFixture) fileRows(t *testing.T) int64 {
	t.Helper()
	var rows int64
	if err := f.db.Model(&entity.File{}).Where("id = ? OR parent_id = ?", "stale-space", "stale-space").Count(&rows).Error; err != nil {
		t.Fatal(err)
	}
	return rows
}

// folderDeleteFault makes the folder delete of a space fail while on is set,
// and counts how often it fired.
type folderDeleteFault struct {
	on    atomic.Bool
	fired atomic.Int32
}

// failFileDeletes fails every delete on the file table with makeErr while the
// fault is on.
func failFileDeletes(t *testing.T, db *gorm.DB, makeErr func() error) *folderDeleteFault {
	t.Helper()
	fault := &folderDeleteFault{}
	fault.on.Store(true)
	if err := db.Callback().Delete().Before("gorm:delete").Register("test:rc277-fail-file-delete", func(tx *gorm.DB) {
		if tx.Statement.Table == "file" && fault.on.Load() {
			fault.fired.Add(1)
			_ = tx.AddError(makeErr())
		}
	}); err != nil {
		t.Fatal(err)
	}
	return fault
}

// lateFolderEntries puts a new row under the space folder each time the
// folder delete locks the folder row while the fault is on, as a concurrent
// upload would: the delete's re-check under the lock then refuses with the
// file package's ErrFolderNotEmpty.
func lateFolderEntries(t *testing.T, db *gorm.DB) *folderDeleteFault {
	t.Helper()
	fault := &folderDeleteFault{}
	fault.on.Store(true)
	if err := db.Callback().Query().Before("gorm:query").Register("test:rc277-late-entry", func(tx *gorm.DB) {
		if tx.Statement.Table != "file" || !fault.on.Load() {
			return
		}
		if _, locking := tx.Statement.Clauses["FOR"]; !locking {
			return
		}
		n := fault.fired.Add(1)
		row := entity.File{ID: fmt.Sprintf("late-%d", n), ParentID: "stale-space", TenantID: "tenant-1", CreatedBy: "user-1", Name: fmt.Sprintf("late-%d.md", n), Type: "md"}
		if err := tx.Session(&gorm.Session{NewDB: true}).Create(&row).Error; err != nil {
			t.Errorf("insert the late entry: %v", err)
		}
	}); err != nil {
		t.Fatal(err)
	}
	return fault
}

// TestAsyncDeleteSpaceDeletesFolderOnTheFirstAttempt is the RC-277 success
// cell: the folder delete passes, no retry wait runs, the folder rows are
// gone and the space is deleted.
func TestAsyncDeleteSpaceDeletesFolderOnTheFirstAttempt(t *testing.T) {
	f := newSpaceDeleteFixture(t)
	f.svc.asyncDeleteSpace(context.Background(), "space-1", "stale-space", "tenant-1", nil)
	if waits := atomic.LoadInt32(f.waits); waits != 0 {
		t.Fatalf("retry waits %d, want none", waits)
	}
	if rows := f.fileRows(t); rows != 0 {
		t.Fatalf("%d folder rows stay", rows)
	}
	if got := f.status(t); got != entity.SpaceStatusDeleted {
		t.Fatalf("space status %q, want deleted", got)
	}
}

// TestAsyncDeleteSpaceKeepsDeletingWhenTheFolderDeleteFailsTwice pins RC-277:
// a folder delete that fails on both attempts leaves the space at "2" with
// its folder, whatever the error. The conflict class (a deadlock, a lock wait
// timeout, a folder that got a new entry) and an error outside it (here a
// plain database error) end the same way: marking the space deleted would
// drop the only request that reaches the folder again.
func TestAsyncDeleteSpaceKeepsDeletingWhenTheFolderDeleteFailsTwice(t *testing.T) {
	cases := map[string]func(t *testing.T, db *gorm.DB) *folderDeleteFault{
		"deadlock": func(t *testing.T, db *gorm.DB) *folderDeleteFault {
			return failFileDeletes(t, db, func() error { return &mysqldriver.MySQLError{Number: 1213, Message: "injected"} })
		},
		"lock wait timeout": func(t *testing.T, db *gorm.DB) *folderDeleteFault {
			return failFileDeletes(t, db, func() error { return &mysqldriver.MySQLError{Number: 1205, Message: "injected"} })
		},
		"folder got a new entry": lateFolderEntries,
		"not a conflict": func(t *testing.T, db *gorm.DB) *folderDeleteFault {
			return failFileDeletes(t, db, func() error { return errors.New("injected: not a conflict") })
		},
	}
	for name, inject := range cases {
		t.Run(name, func(t *testing.T) {
			f := newSpaceDeleteFixture(t)
			fault := inject(t, f.db)
			var firedBeforeWait int32
			spaceFolderRetryWait = func() {
				atomic.AddInt32(f.waits, 1)
				firedBeforeWait = fault.fired.Load()
			}
			f.svc.asyncDeleteSpace(context.Background(), "space-1", "stale-space", "tenant-1", nil)
			if waits := atomic.LoadInt32(f.waits); waits != 1 {
				t.Fatalf("retry waits %d, want one", waits)
			}
			if fired := fault.fired.Load(); firedBeforeWait < 1 || fired <= firedBeforeWait {
				t.Fatalf("fault fired %d times before the wait and %d in all; want it in both attempts", firedBeforeWait, fired)
			}
			if _, err := dao.NewFileDAO().GetByID(context.Background(), f.db, "stale-space"); err != nil {
				t.Fatalf("the space folder is gone: %v", err)
			}
			if got := f.status(t); got != entity.SpaceStatusDeleting {
				t.Fatalf("space status %q, want deleting: the space was reported deleted while its folder stays", got)
			}
		})
	}
}

// TestAsyncDeleteSpaceRetryFinishesTheFolderDelete pins the retry in place: a
// folder delete that fails on the first attempt only (a deadlock, a folder
// that got a new entry) passes on the second, the folder rows (the late entry
// included) are gone and the space is deleted.
func TestAsyncDeleteSpaceRetryFinishesTheFolderDelete(t *testing.T) {
	cases := map[string]func(t *testing.T, db *gorm.DB) *folderDeleteFault{
		"deadlock": func(t *testing.T, db *gorm.DB) *folderDeleteFault {
			return failFileDeletes(t, db, func() error { return &mysqldriver.MySQLError{Number: 1213, Message: "injected"} })
		},
		"folder got a new entry": lateFolderEntries,
	}
	for name, inject := range cases {
		t.Run(name, func(t *testing.T) {
			f := newSpaceDeleteFixture(t)
			fault := inject(t, f.db)
			var firedBeforeWait int32
			spaceFolderRetryWait = func() {
				atomic.AddInt32(f.waits, 1)
				firedBeforeWait = fault.fired.Load()
				fault.on.Store(false)
			}
			f.svc.asyncDeleteSpace(context.Background(), "space-1", "stale-space", "tenant-1", nil)
			if waits := atomic.LoadInt32(f.waits); waits != 1 || firedBeforeWait < 1 {
				t.Fatalf("retry waits %d, fault fired %d times in the first attempt; want one wait after a failed attempt", waits, firedBeforeWait)
			}
			if rows := f.fileRows(t); rows != 0 {
				t.Fatalf("%d folder rows stay after the retry", rows)
			}
			if got := f.status(t); got != entity.SpaceStatusDeleted {
				t.Fatalf("space status %q, want deleted", got)
			}
		})
	}
}

// TestDeleteSpaceRedrivesAFolderDeleteThatFailedTwice pins the way out of the
// state RC-277 keeps: the cleanup fails twice and leaves the space at "2";
// with the cause gone, a repeat delete request runs the cleanup again, the
// folder rows go and the space is deleted.
func TestDeleteSpaceRedrivesAFolderDeleteThatFailedTwice(t *testing.T) {
	f := newSpaceDeleteFixture(t)
	fault := failFileDeletes(t, f.db, func() error { return &mysqldriver.MySQLError{Number: 1213, Message: "injected"} })
	f.svc.asyncDeleteSpace(context.Background(), "space-1", "stale-space", "tenant-1", nil)
	if got := f.status(t); got != entity.SpaceStatusDeleting || fault.fired.Load() < 2 {
		t.Fatalf("precondition: space status %q after %d injected failures, want deleting after two", got, fault.fired.Load())
	}
	fault.on.Store(false)

	code, err := f.svc.DeleteSpace(permission.WithIdentity(context.Background(), "user-1", "tenant-1"), "space-1", nil)
	if err != nil || code != common.CodeSuccess {
		t.Fatalf("DeleteSpace = (%v, %v), want success", code, err)
	}
	deadline := time.Now().Add(3 * time.Second)
	for f.status(t) != entity.SpaceStatusDeleted {
		if time.Now().After(deadline) {
			t.Fatalf("space status %q, want deleted: the repeat delete did not run the cleanup again", f.status(t))
		}
		time.Sleep(20 * time.Millisecond)
	}
	if rows := f.fileRows(t); rows != 0 {
		t.Fatalf("%d folder rows stay after the repeat delete", rows)
	}
}
