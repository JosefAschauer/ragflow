//go:build integration

package dataset

import (
	"context"
	"errors"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/knowledge_compile"
)

// RC-787 U2 on MySQL: the lease take against a worker inside its fenced write,
// the same-second renewal, and the page-history deletes by primary key. Each
// runs on the MySQL server of FORKQUERY_TEST_MYSQL_DSN (mysqltest.Open), never
// the lab's database.

// holdWorker starts a compile worker inside WithDatasetLock (it holds the
// scheduling row FOR UPDATE) and returns when it is inside, with the function
// that lets it commit and the channel of its result.
func holdWorker(t *testing.T, f *rc787Fixture) (release func(), result <-chan error) {
	t.Helper()
	inFn := make(chan struct{})
	gate := make(chan struct{})
	done := make(chan error, 1)
	go func() {
		done <- f.claimer.WithDatasetLock(context.Background(), rc787KB, func(string) error {
			close(inFn)
			select {
			case <-gate:
			case <-time.After(60 * time.Second):
			}
			return nil
		})
	}()
	select {
	case <-inFn:
	case err := <-done:
		t.Fatalf("the worker ended (%v) before it held the lock", err)
	case <-time.After(30 * time.Second):
		t.Fatal("the worker did not reach its fenced write")
	}
	var once bool
	release = func() {
		if !once {
			once = true
			close(gate)
		}
	}
	t.Cleanup(release)
	return release, done
}

func startDelete(f *rc787Fixture) <-chan error {
	done := make(chan error, 1)
	go func() {
		_, err := f.del()
		done <- err
	}()
	return done
}

// D5: a worker inside its fenced write when the delete starts: the take waits
// for the row lock, then proceeds once the worker commits, and the delete
// succeeds.
func TestRC787D5_TakeWaitsForAWorkerInsideItsFencedWrite(t *testing.T) {
	db := mysqltest.Open(t, "rc787_d5", "")
	if err := db.AutoMigrate(serviceTestModels()...); err != nil {
		t.Fatal(err)
	}
	f := newRC787Fixture(t, db, 1)
	f.seedKC("idle", "", "", nil, 0, 0)
	release, worker := holdWorker(t, f)
	deleted := startDelete(f)
	if !mysqltest.AwaitLockWait(t, db, nil) {
		t.Fatal("the delete did not wait for the worker's row lock")
	}
	select {
	case err := <-deleted:
		t.Fatalf("the delete finished (%v) while the worker held the row", err)
	default:
	}
	release()
	if err := <-worker; err != nil {
		t.Fatalf("worker = %v", err)
	}
	select {
	case err := <-deleted:
		if err != nil {
			t.Fatalf("delete after the worker committed = %v", err)
		}
	case <-time.After(60 * time.Second):
		t.Fatal("the delete did not finish after the worker committed")
	}
	f.requireRowsGone()
}

// D5b: the worker holds past the lock-wait timeout: the take answers busy, a
// conflict, and nothing is removed.
func TestRC787D5b_TakeBusyPastTheLockWaitTimeout(t *testing.T) {
	db := mysqltest.Open(t, "rc787_d5b", "&innodb_lock_wait_timeout=1")
	if err := db.AutoMigrate(serviceTestModels()...); err != nil {
		t.Fatal(err)
	}
	f := newRC787Fixture(t, db, 1)
	f.seedKC("idle", "", "", nil, 0, 0)
	release, worker := holdWorker(t, f)
	_, err := f.del()
	if !errors.Is(err, knowledge_compile.ErrDatasetLeaseBusy) {
		t.Fatalf("delete under a held row = %v, want ErrDatasetLeaseBusy", err)
	}
	if code := deleteDatasetErrorCode(err); code != common.CodeConflict {
		t.Fatalf("code %d, want CodeConflict", code)
	}
	if len(f.store.removed) != 0 {
		t.Fatalf("objects removed under a busy take: %v", f.store.removed)
	}
	f.requireRowsKept()
	f.requireKCKept()
	release()
	if err := <-worker; err != nil {
		t.Fatalf("worker = %v", err)
	}
}

// K1e: deletes of empty datasets, repeated until a take and its Finish store the
// same expiry (the same second on a second-precision DATETIME), each succeeds.
// A renewal that decided by RowsAffected would read the unchanged row as lost.
func TestRC787K1e_SameSecondTakeAndFinishDoNotRefuse(t *testing.T) {
	db := mysqltest.Open(t, "rc787_k1e", "")
	if err := db.AutoMigrate(serviceTestModels()...); err != nil {
		t.Fatal(err)
	}
	// AutoMigrate gives the column millisecond precision (DATETIME(3)); the
	// pin is for the second-precision column the touch has to survive (plan
	// P-K1), so this throwaway database narrows it.
	if err := db.Exec("ALTER TABLE knowledge_compile_docs MODIFY claim_expires_at DATETIME NULL").Error; err != nil {
		t.Fatal(err)
	}
	const tries = 10
	shared := 0
	var seconds []string
	for i := 0; i < tries; i++ {
		f := newRC787Fixture(t, db, 0)
		var taken, renewed time.Time
		expiry := func() time.Time {
			row, found := f.kc()
			if !found || row.ClaimExpiresAt == nil {
				t.Errorf("try %d: no lease expiry to read", i)
				return time.Time{}
			}
			return *row.ClaimExpiresAt
		}
		f.onCleanup(func(context.Context) { taken = expiry() })
		f.onSeam(func() { renewed = expiry() })
		// Start early in a second, so the take and the renewal that follows it
		// fall into one.
		if ns := time.Now().Nanosecond(); ns > 100_000_000 {
			time.Sleep(time.Second - time.Duration(ns))
		}
		if _, err := f.del(); err != nil {
			t.Fatalf("try %d: delete of an empty dataset = %v", i, err)
		}
		f.requireRowsGone()
		if !taken.IsZero() && taken.Equal(renewed) {
			shared++
			seconds = append(seconds, taken.Format(time.TimeOnly))
		}
	}
	t.Logf("take and Finish stored the same expiry in %d of %d tries (%v)", shared, tries, seconds)
	if shared == 0 {
		t.Fatalf("no try stored the same expiry for the take and Finish in %d tries; the same-second case is not covered", tries)
	}
}

// G4d: an open transaction holds an uncommitted file_commit_item insert under an
// existing commit of the dataset. The delete removes the page history by
// primary key (record locks, no next-key range on the commit index), so it does
// not wait for that insert.
func TestRC787G4d_PageCommitDeleteDoesNotWaitForAnOpenItemInsert(t *testing.T) {
	db := mysqltest.Open(t, "rc787_g4d", "&innodb_lock_wait_timeout=1")
	if err := db.AutoMigrate(serviceTestModels()...); err != nil {
		t.Fatal(err)
	}
	f := newRC787Fixture(t, db, 1)
	if err := db.Create(&entity.FileCommit{ID: "commit-1", FolderID: rc787KB, AuthorID: "tenant-1"}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.FileCommitItem{ID: "item-1", CommitID: "commit-1", FileID: "page-1", Operation: "add"}).Error; err != nil {
		t.Fatal(err)
	}
	open := db.Begin()
	if open.Error != nil {
		t.Fatal(open.Error)
	}
	defer open.Rollback()
	if err := open.Create(&entity.FileCommitItem{ID: "item-open", CommitID: "commit-1", FileID: "page-open", Operation: "add"}).Error; err != nil {
		t.Fatal(err)
	}
	started := time.Now()
	deleted := startDelete(f)
	select {
	case err := <-deleted:
		if err != nil {
			t.Fatalf("delete next to an open item insert = %v, want no lock wait", err)
		}
	case <-time.After(5 * time.Second):
		t.Fatal("the delete did not finish within 5 s: it waits for the open item insert")
	}
	if took := time.Since(started); took > 5*time.Second {
		t.Fatalf("the delete took %v", took)
	}
	if f.count(&entity.FileCommit{}, "folder_id = ?", rc787KB) != 0 || f.count(&entity.FileCommitItem{}, "id = ?", "item-1") != 0 {
		t.Fatal("the committed page history of the dataset stays")
	}
	f.requireRowsGone()
}
