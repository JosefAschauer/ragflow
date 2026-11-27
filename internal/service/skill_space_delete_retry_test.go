package service

import (
	"context"
	"errors"
	"fmt"
	"strings"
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
	t.Cleanup(func() { waitSpaceCleanupIdle(t, "space-1") })
	return &spaceDeleteFixture{db: db, svc: svc, ctx: ctx, waits: &waits}
}

// waitSpaceCleanupIdle waits until no cleanup of the space runs: a cleanup a
// test started in the background releases its claim after its last write, and
// the next test's cleanup of the same id must not meet it.
func waitSpaceCleanupIdle(t *testing.T, spaceID string) {
	t.Helper()
	deadline := time.Now().Add(3 * time.Second)
	for {
		if _, running := spaceCleanupRunning.Load(spaceID); !running {
			return
		}
		if time.Now().After(deadline) {
			t.Errorf("a cleanup of space %s still runs", spaceID)
			return
		}
		time.Sleep(5 * time.Millisecond)
	}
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

// TestAsyncDeleteSpaceKeepsDeletingAfterAPanic pins the panic path of the
// cleanup to the same rule: a panic between the two folder delete attempts
// leaves the folder in place, so the space stays at "2".
func TestAsyncDeleteSpaceKeepsDeletingAfterAPanic(t *testing.T) {
	f := newSpaceDeleteFixture(t)
	fault := failFileDeletes(t, f.db, func() error { return &mysqldriver.MySQLError{Number: 1213, Message: "injected"} })
	spaceFolderRetryWait = func() {
		atomic.AddInt32(f.waits, 1)
		panic("injected panic in the folder cleanup")
	}
	f.svc.asyncDeleteSpace(context.Background(), "space-1", "stale-space", "tenant-1", nil)
	if waits := atomic.LoadInt32(f.waits); waits != 1 || fault.fired.Load() < 1 {
		t.Fatalf("retry waits %d after %d injected failures; the panic did not run", waits, fault.fired.Load())
	}
	if _, err := dao.NewFileDAO().GetByID(context.Background(), f.db, "stale-space"); err != nil {
		t.Fatalf("the space folder is gone: %v", err)
	}
	if got := f.status(t); got != entity.SpaceStatusDeleting {
		t.Fatalf("space status %q, want deleting: a panic reported the space deleted while its folder stays", got)
	}

	// The panic released the cleanup claim: the next cleanup runs.
	fault.on.Store(false)
	f.svc.asyncDeleteSpace(context.Background(), "space-1", "stale-space", "tenant-1", nil)
	if got, rows := f.status(t), f.fileRows(t); got != entity.SpaceStatusDeleted || rows != 0 {
		t.Fatalf("space status %q with %d folder rows after the next cleanup, want deleted with none: the panic kept the cleanup claim", got, rows)
	}
}

// TestCreateSpaceRedrivesASameNameSpaceLeftDeleting pins the way back for a
// user who only knows the name (a space at "2" is in no list): after a
// cleanup that failed twice, a create of the same name by a caller who may
// delete the space is refused with the space id and restarts the cleanup;
// once that finished, the same create succeeds.
func TestCreateSpaceRedrivesASameNameSpaceLeftDeleting(t *testing.T) {
	f := newSpaceDeleteFixture(t)
	fault := failFileDeletes(t, f.db, func() error { return &mysqldriver.MySQLError{Number: 1213, Message: "injected"} })
	f.svc.asyncDeleteSpace(context.Background(), "space-1", "stale-space", "tenant-1", nil)
	if got := f.status(t); got != entity.SpaceStatusDeleting || fault.fired.Load() < 2 {
		t.Fatalf("precondition: space status %q after %d injected failures, want deleting after two", got, fault.fired.Load())
	}
	fault.on.Store(false)

	_, code, err := f.svc.CreateSpace(f.ctx, &CreateSpaceRequest{Name: "space", EmbdID: "embd"}, nil)
	if err == nil || code != common.CodeDataError || !strings.Contains(err.Error(), "space-1") {
		t.Fatalf("CreateSpace = (%v, %v), want a refusal that names space-1", code, err)
	}
	deadline := time.Now().Add(3 * time.Second)
	for f.status(t) != entity.SpaceStatusDeleted {
		if time.Now().After(deadline) {
			t.Fatalf("space status %q, want deleted: the refused create did not restart the cleanup", f.status(t))
		}
		time.Sleep(20 * time.Millisecond)
	}
	if rows := f.fileRows(t); rows != 0 {
		t.Fatalf("%d folder rows stay after the restarted cleanup", rows)
	}
	created, code, err := f.svc.CreateSpace(f.ctx, &CreateSpaceRequest{Name: "space", EmbdID: "embd"}, nil)
	if err != nil || code != common.CodeSuccess {
		t.Fatalf("second CreateSpace = (%v, %v), want success", code, err)
	}
	if created["name"] != "space" || created["id"] == "space-1" {
		t.Fatalf("second CreateSpace made %v, want a new space named space", created)
	}
}

// TestCreateSpaceDoesNotRedriveForACallerWithoutDelete pins the other side: a
// member who may create spaces but not delete this one is refused without the
// id, and no cleanup starts (the folder rows and the "2" stay).
func TestCreateSpaceDoesNotRedriveForACallerWithoutDelete(t *testing.T) {
	f := newSpaceDeleteFixture(t)
	createServiceTestMembershipWith(t, f.db, "user-2", "tenant-1", "normal", "1")
	ctx := permission.WithIdentity(t.Context(), "user-2", "tenant-1")
	if _, err := resolveSkillSpaceTenantID(ctx, "space-1", permission.OperationDelete); err == nil {
		t.Fatal("precondition: user-2 may delete space-1; the cell would not tell the callers apart")
	}
	_, code, err := f.svc.CreateSpace(ctx, &CreateSpaceRequest{Name: "space", EmbdID: "embd"}, nil)
	if err == nil || code != common.CodeDataError || !strings.Contains(err.Error(), "is being deleted") {
		t.Fatalf("CreateSpace = (%v, %v), want the being-deleted refusal", code, err)
	}
	if strings.Contains(err.Error(), "space-1") {
		t.Fatalf("the refusal names the space id to a caller without delete: %v", err)
	}
	// A cleanup on this fixture ends within milliseconds; none may have run.
	time.Sleep(300 * time.Millisecond)
	if got, rows := f.status(t), f.fileRows(t); got != entity.SpaceStatusDeleting || rows != 2 {
		t.Fatalf("space status %q with %d folder rows, want deleting with both rows: a cleanup ran for a caller without delete", got, rows)
	}
}

// TestAsyncDeleteSpaceRunsOneCleanupPerSpace pins the cleanup claim: while a
// cleanup of a space runs (held here between its two folder delete attempts),
// a second one returns at once, deletes nothing and leaves the status alone;
// once the first has ended, at "2" as its folder delete failed twice, the
// next cleanup runs and finishes the delete.
func TestAsyncDeleteSpaceRunsOneCleanupPerSpace(t *testing.T) {
	f := newSpaceDeleteFixture(t)
	fault := failFileDeletes(t, f.db, func() error { return &mysqldriver.MySQLError{Number: 1213, Message: "injected"} })
	held := make(chan struct{})
	release := make(chan struct{})
	spaceFolderRetryWait = func() {
		// Only the first cleanup is held; a second one that got this far
		// runs on, so a missing claim fails the pin and does not hang it.
		if atomic.AddInt32(f.waits, 1) == 1 {
			close(held)
			<-release
		}
	}
	first := make(chan struct{})
	go func() {
		defer close(first)
		f.svc.asyncDeleteSpace(context.Background(), "space-1", "stale-space", "tenant-1", nil)
	}()
	select {
	case <-held:
	case <-time.After(3 * time.Second):
		close(release)
		t.Fatal("the first cleanup did not reach its retry wait")
	}
	firedByFirst := fault.fired.Load()

	f.svc.asyncDeleteSpace(context.Background(), "space-1", "stale-space", "tenant-1", nil)
	fired, waits, status := fault.fired.Load(), atomic.LoadInt32(f.waits), f.status(t)
	close(release)
	<-first
	if fired != firedByFirst || waits != 1 {
		t.Fatalf("the second cleanup ran its folder delete: %d injected failures (first cleanup %d), %d retry waits", fired, firedByFirst, waits)
	}
	if status != entity.SpaceStatusDeleting {
		t.Fatalf("space status %q after the second cleanup returned, want deleting", status)
	}
	if got := f.status(t); got != entity.SpaceStatusDeleting {
		t.Fatalf("space status %q after the first cleanup failed twice, want deleting", got)
	}

	fault.on.Store(false)
	f.svc.asyncDeleteSpace(context.Background(), "space-1", "stale-space", "tenant-1", nil)
	if got, rows := f.status(t), f.fileRows(t); got != entity.SpaceStatusDeleted || rows != 0 {
		t.Fatalf("space status %q with %d folder rows after the next cleanup, want deleted with none: the ended cleanup kept its claim", got, rows)
	}
}
