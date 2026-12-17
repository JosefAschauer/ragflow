//go:build integration

package service

import (
	"errors"
	"sync/atomic"
	"testing"
	"time"

	"ragflow/internal/dao"
	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/knowledge_compile"
)

// RC-787 U3 pins on real MySQL, on the throwaway database of
// docker/go-lab-mysql-it.sh through mysqltest.Open. Each pin owns its hooks;
// every wait is bounded.

// rc787uMySQL opens the test's MySQL database (params are extra DSN parameters,
// each starting with "&"), creates the user delete's tables, points dao.DB at it
// for the test, and returns the delete fixture over it.
func rc787uMySQL(t *testing.T, database, params string, kbs ...string) *rc787uEnv {
	t.Helper()
	db := mysqltest.Open(t, database, params)
	if err := db.AutoMigrate(userDeletionTables()...); err != nil {
		t.Fatal(err)
	}
	previous := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previous })
	return rc787uOn(t, db, kbs...)
}

// rc787uWorker starts a compile worker that holds kb's scheduling row inside
// WithDatasetLock until release closes (or 60 s pass). held closes once it is
// inside; the returned channel carries its result.
func rc787uWorker(env *rc787uEnv, kb string, release <-chan struct{}) (held <-chan struct{}, result <-chan error) {
	heldCh, resultCh := make(chan struct{}), make(chan error, 1)
	go func() {
		resultCh <- env.claimer.WithDatasetLock(env.t.Context(), kb, func(string) error {
			close(heldCh)
			select {
			case <-release:
			case <-time.After(60 * time.Second):
			}
			return nil
		})
	}()
	return heldCh, resultCh
}

func rc787uAwait(t *testing.T, ch <-chan struct{}, within time.Duration, what string) {
	t.Helper()
	select {
	case <-ch:
	case <-time.After(within):
		t.Fatalf("%s: not reached within %v", what, within)
	}
}

// U5: a worker inside WithDatasetLock holds the scheduling row when the delete
// starts: the take waits for it, then proceeds, and the delete succeeds.
func TestRC787U5_TakeWaitsForAWorkerInsideItsFencedWrite(t *testing.T) {
	env := rc787uMySQL(t, "rc787_u5_it", "", "kb-1")
	env.kcRow("kb-1", nil)
	release := make(chan struct{})
	held, workerResult := rc787uWorker(env, "kb-1", release)
	rc787uAwait(t, held, 20*time.Second, "the worker inside its fenced write")

	// The seam runs once the takes are done: while the worker holds the row, the
	// delete must still be waiting in its first take, not in a later lock.
	var leased atomic.Bool
	userDeleteLeasedSeam = func() error { leased.Store(true); return nil }
	deleteResult, deleteFinished := make(chan error, 1), make(chan struct{})
	go func() {
		deleteResult <- env.run()
		close(deleteFinished)
	}()
	if !mysqltest.AwaitLockWait(t, env.db, deleteFinished) {
		close(release)
		t.Fatal("the delete's take did not wait for the worker's row lock")
	}
	select {
	case err := <-deleteResult:
		close(release)
		t.Fatalf("the delete ended while the worker held the row: %v", err)
	default:
	}
	if leased.Load() {
		close(release)
		t.Fatal("the takes finished while the worker still held the scheduling row: the delete waited somewhere else than in its take")
	}
	close(release)
	if err := <-workerResult; err != nil {
		t.Fatalf("worker: %v", err)
	}
	select {
	case err := <-deleteResult:
		if err != nil {
			t.Fatalf("DeleteTx after the worker's write ended: %v", err)
		}
	case <-time.After(30 * time.Second):
		t.Fatal("the delete did not finish after the worker's write ended")
	}
	env.assertGone()
}

// U5b: the worker holds the row past the lock-wait timeout: the take is busy and
// the delete keeps every row.
func TestRC787U5b_WorkerHoldingPastTheLockWaitTimeoutRefusesBusy(t *testing.T) {
	env := rc787uMySQL(t, "rc787_u5b_it", "&innodb_lock_wait_timeout=1", "kb-1")
	env.kcRow("kb-1", nil)
	release := make(chan struct{})
	held, workerResult := rc787uWorker(env, "kb-1", release)
	rc787uAwait(t, held, 20*time.Second, "the worker inside its fenced write")
	start := time.Now()
	err := env.run()
	took := time.Since(start)
	close(release)
	if werr := <-workerResult; werr != nil {
		t.Fatalf("worker: %v", werr)
	}
	if !errors.Is(err, knowledge_compile.ErrDatasetLeaseBusy) {
		t.Fatalf("DeleteTx = %v after %v, want an error wrapping ErrDatasetLeaseBusy", err, took)
	}
	env.assertKept()
	if n := env.count(&entity.KnowledgeCompileDataset{}, "dataset_id = ?", "kb-1"); n != 1 {
		t.Fatalf("scheduling rows of kb-1 = %d, want it kept", n)
	}
}

// G4u (residual R10, characterization, no mutant): a lost lease plus an open
// transaction holding an uncommitted file_commit_item insert for one of the
// user's commits. The user route deletes items by commit_id (user_delete.go,
// "file commit items") before its kc check, so the delete waits on that row's
// lock; the wait is a 1205, which RetryLockConflicts retries. The pin asserts
// the delete ends in an error with every row kept, within 3 x the lock-wait
// timeout + 10 s, and logs the attempts it saw.
func TestRC787G4u_LostLeaseBehindAnUncommittedCommitItemEndsInAnError(t *testing.T) {
	const timeout = time.Second
	env := rc787uMySQL(t, "rc787_g4u_it", "&innodb_lock_wait_timeout=1", "kb-1")
	env.kcRow("kb-1", nil)
	env.create(&entity.FileCommit{ID: "commit-1", FolderID: "kb-1", AuthorID: rc787uUserID})
	holder := env.db.Begin()
	if holder.Error != nil {
		t.Fatal(holder.Error)
	}
	t.Cleanup(func() { holder.Rollback() })
	if err := holder.Create(&entity.FileCommitItem{ID: "item-1", CommitID: "commit-1", FileID: "file-x", Operation: "add"}).Error; err != nil {
		t.Fatalf("hold an uncommitted commit item: %v", err)
	}
	var attempts int
	userDeleteAttemptSeam = func(attempt int) error {
		attempts = attempt
		if attempt == 1 {
			env.stealLease("kb-1")
		}
		return nil
	}
	start := time.Now()
	err := env.run()
	took := time.Since(start)
	t.Logf("G4u: the delete ended after %v and %d attempt(s) with: %v", took, attempts, err)
	if err == nil {
		t.Fatal("the delete succeeded, want an error")
	}
	if limit := 3*timeout + 10*time.Second; took > limit {
		t.Fatalf("the delete took %v, want at most %v", took, limit)
	}
	holder.Rollback()
	env.assertKept()
}
