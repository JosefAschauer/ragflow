package service

import (
	"context"
	"errors"
	"strings"
	"sync"
	"testing"

	"gorm.io/gorm"

	"ragflow/internal/entity"
	"ragflow/internal/forkmode"
	"ragflow/internal/ingestion/forkrun"
)

// RC-809 and RC-787 U11c: a pre-stage that fails or panics after the fork guard
// is held gives the guard's document run leases back, so a fork run of the
// document can start again. Both cells end before the external pre-stage: the
// fixture's engine cannot purge.

// rc809RunLocks is a run-lock table: a document's lease is held by one owner at
// a time until released. takes counts the successful acquires per document.
type rc809RunLocks struct {
	mu    sync.Mutex
	held  map[string]bool
	takes map[string]int
}

type rc809RunLock struct {
	locks *rc809RunLocks
	doc   string
}

func (l rc809RunLock) AcquireWithin(context.Context) (bool, error) {
	l.locks.mu.Lock()
	defer l.locks.mu.Unlock()
	if l.locks.held[l.doc] {
		return false, nil
	}
	l.locks.held[l.doc] = true
	l.locks.takes[l.doc]++
	return true, nil
}

func (l rc809RunLock) Renew(context.Context) bool { return true }

func (l rc809RunLock) Release(context.Context) bool {
	l.locks.mu.Lock()
	defer l.locks.mu.Unlock()
	delete(l.locks.held, l.doc)
	return true
}

func (r *rc809RunLocks) state(doc string) (held bool, takes int) {
	r.mu.Lock()
	defer r.mu.Unlock()
	return r.held[doc], r.takes[doc]
}

// forkDataset gives dataset the fork profile, with fork mode on and the run
// leases in a table the test reads. The delete's fork guard then holds the run
// lease of the dataset's document.
func (e *rc787uEnv) forkDataset(dataset string) *rc809RunLocks {
	e.t.Helper()
	e.create(&entity.ForkDatasetProfile{KbID: dataset, Profile: entity.ForkProfileV1})
	locks := &rc809RunLocks{held: map[string]bool{}, takes: map[string]int{}}
	restoreMode := forkmode.Set(true)
	previous := forkrun.RunLocks
	forkrun.RunLocks = func(docID, _ string) (forkrun.Lock, error) { return rc809RunLock{locks: locks, doc: docID}, nil }
	e.t.Cleanup(func() {
		forkrun.RunLocks = previous
		restoreMode()
	})
	return locks
}

// assertRunLeaseGivenBack fails unless the guard took doc's run lease during the
// delete and a fork run can take it now.
func (e *rc787uEnv) assertRunLeaseGivenBack(locks *rc809RunLocks, doc string) {
	e.t.Helper()
	held, takes := locks.state(doc)
	if takes != 1 {
		e.t.Fatalf("run lease takes of %s = %d, want the delete's guard to have taken it once", doc, takes)
	}
	if held {
		e.t.Fatalf("run lease of %s still held after the delete stopped", doc)
	}
	_, release, err := forkrun.HoldRunLease(e.t.Context(), doc, "fork-run")
	if err != nil {
		e.t.Fatalf("a fork run takes the run lease of %s: %v", doc, err)
	}
	release()
}

// The revoke of the second dataset fails: the guard is released with the
// delete leases.
func TestRC787U11c_FailedRevokeReleasesTheForkGuard(t *testing.T) {
	env := rc787uNew(t, "kb-1", "kb-2")
	env.pendingWithBacklog("kb-1")
	env.pendingWithBacklog("kb-2")
	locks := env.forkDataset("kb-1")
	queries := 0
	const hook = "test:rc809-u11c-fork"
	if err := env.db.Callback().Query().After("gorm:query").Register(hook, func(tx *gorm.DB) {
		if tx.Statement.Table != "wiki_document_dirty" {
			return
		}
		if queries++; queries == 2 {
			_ = tx.AddError(errors.New("dirty table unavailable"))
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = env.db.Callback().Query().Remove(hook) })
	if err := env.run(); err == nil || !strings.Contains(err.Error(), "dirty table unavailable") {
		t.Fatalf("DeleteTx = %v, want the revoke's failure", err)
	}
	env.assertKept()
	env.assertReleased("kb-1")
	env.assertReleased("kb-2")
	env.assertRunLeaseGivenBack(locks, "doc-kb-1")
}

// The pre-stage panics after the takes: the guard is released and the panic
// reaches the caller.
func TestRC809_PanicAfterTheTakesReleasesTheForkGuard(t *testing.T) {
	env := rc787uNew(t, "kb-1", "kb-2")
	env.pendingWithBacklog("kb-1")
	env.pendingWithBacklog("kb-2")
	locks := env.forkDataset("kb-1")
	const boom = "rc809 fork seam panic"
	userDeleteLeasedSeam = func() error {
		if held, _ := locks.state("doc-kb-1"); !held {
			t.Error("the fork guard does not hold doc-kb-1's run lease under the delete leases")
		}
		panic(boom)
	}
	env.assertPanicReleased(env.runRecovered(), boom)
	env.assertRunLeaseGivenBack(locks, "doc-kb-1")
}
