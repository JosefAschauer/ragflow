//go:build integration

package knowledge_compile

import (
	"context"
	"errors"
	"slices"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"gorm.io/gorm"

	"ragflow/internal/entity"
)

// U4 pins on real MySQL (rc649_fix_design_20261211.md §2.4). The consumers
// have no database handle of their own (c.db nil): only the scheduling tables
// of openOrderMySQL are written.

// mysqlHoldScheduler embeds the concrete MySQL scheduler and holds worker 1
// after the inner row-lock transaction has committed.
type mysqlHoldScheduler struct {
	*mysqlScheduler
	hold *commitHold
}

func (s *mysqlHoldScheduler) WithDatasetLock(ctx context.Context, datasetID string, fn func(claimToken string) error) error {
	err := s.mysqlScheduler.WithDatasetLock(ctx, datasetID, fn)
	s.hold.after()
	return err
}

func expireFenceLease(t *testing.T, db *gorm.DB, kb string) {
	t.Helper()
	if err := db.Model(&entity.KnowledgeCompileDataset{}).Where("dataset_id = ?", kb).
		Update("claim_expires_at", time.Now().Add(-time.Minute)).Error; err != nil {
		t.Fatal(err)
	}
}

func fenceRow(t *testing.T, db *gorm.DB, kb string) entity.KnowledgeCompileDataset {
	t.Helper()
	var row entity.KnowledgeCompileDataset
	if err := db.Where("dataset_id = ?", kb).First(&row).Error; err != nil {
		t.Fatal(err)
	}
	return row
}

// K4 on MySQL: the claim at the cap goes terminal while worker 1 is held.
func TestRC649K4TerminalMidBatchFencesCommitOnMySQL(t *testing.T) {
	db := openOrderMySQL(t)
	setFenceNav(t, nil)
	hold := newCommitHold(t)
	sched := &mysqlHoldScheduler{mysqlScheduler: newScheduler(db, nil, "worker", time.Minute), hold: hold}
	store := newRecordingStore()
	const kb = "kb-k4m"
	seedKnowledgebases(t, db, kb)
	fencePublish(t, sched, kb, EventTypeCompleted)
	for i := 1; i < maxClaimAttempts; i++ {
		fenceClaim(t, sched, kb, 1)
		expireFenceLease(t, db, kb)
	}
	cr1 := fenceClaim(t, sched, kb, 1)
	if row := fenceRow(t, db, kb); row.ClaimAttempts != maxClaimAttempts {
		t.Fatalf("fixture: claim_attempts %d, want %d", row.ClaimAttempts, maxClaimAttempts)
	}
	done := newFenceWorker(sched, store, fenceV1, hold.arm).start(t, kb, cr1)
	hold.waitHeld(t, done)

	expireFenceLease(t, db, kb)
	if cr, ok, err := sched.Claim(t.Context(), kb); err != nil || ok {
		t.Fatalf("fixture: Claim at the cap = %v ok %v err %v, want not acquired", pairs(cr.Entries), ok, err)
	}
	if row := fenceRow(t, db, kb); row.State != DatasetStateFailed || row.ClaimToken != "" {
		t.Errorf("row state %q claim_token %q, want failed and empty", row.State, row.ClaimToken)
	}

	hold.open()
	err := waitWorker(t, done)
	if !errors.Is(err, errClaimSuperseded) {
		t.Errorf("worker 1 returned %v, want errClaimSuperseded", err)
	}
	if got, ok := store.stored(t, kb); ok {
		t.Errorf("worker 1 stored %+v after the terminal transition, want nothing", got)
	}
	if ops := store.recorded(); len(ops) != 0 {
		t.Errorf("store writes %v, want none", ops)
	}
}

// K5a: a delete-only batch (d1's contribution absent) takes the :874 exit.
// Worker 1 is held after its navigation removal; worker 2 takes the dataset
// over through TryClaim. Released, worker 1 writes no contribution.
func TestRC649K5aTakeoverBeforeCommitOnMySQL(t *testing.T) {
	db := openOrderMySQL(t)
	hold := newCommitHold(t)
	setFenceNav(t, hold.arm)
	sched := &mysqlHoldScheduler{mysqlScheduler: newScheduler(db, nil, "worker", time.Minute), hold: hold}
	store := newRecordingStore()
	const kb = "kb-k5a"
	seedKnowledgebases(t, db, kb)
	fencePublish(t, sched, kb, EventTypeDeleted)
	cr1 := fenceClaim(t, sched, kb, 1)
	w1 := newFenceWorker(sched, store, "", nil)
	done := w1.start(t, kb, cr1)
	hold.waitHeld(t, done)

	expireFenceLease(t, db, kb)
	cr2, ok, err := sched.TryClaim(t.Context())
	if err != nil || !ok || cr2.DatasetID != kb || cr2.Token == cr1.Token {
		t.Fatalf("fixture: TryClaim = %+v ok %v err %v, want a new claim of %s", cr2, ok, err, kb)
	}
	if row := fenceRow(t, db, kb); row.ClaimToken != cr2.Token {
		t.Fatalf("fixture: claim_token %q before the release, want worker 2's %q (worker 1's %q)", row.ClaimToken, cr2.Token, cr1.Token)
	}

	hold.open()
	if err := waitWorker(t, done); !errors.Is(err, errClaimSuperseded) {
		t.Errorf("worker 1 returned %v, want errClaimSuperseded", err)
	}
	if ops := store.recorded(); len(ops) != 0 {
		t.Errorf("worker 1 wrote %v to the contribution store, want nothing", ops)
	}
	if n := w1.factories.Load(); n != 0 {
		t.Errorf("worker 1 called its deduper factory %d times, want 0 (the :874 exit)", n)
	}
}

// K5b: no hold in the scheduler. Worker 1's delete-only commit (the :874
// exit) blocks inside Delete; a Claim for the (already expired) lease must
// wait on the dataset row lock until the commit returns.
func TestRC649K5bClaimWaitsForCommitOnMySQL(t *testing.T) {
	claimWaitsForCommit(t, "kb-k5b", EventTypeDeleted, "", "delete "+fenceDoc)
}

// K5c: the same on the completion path (the commit after ProjectWikiGraph).
// Worker 1's commit blocks inside Put of d1's contribution.
func TestRC649K5cClaimWaitsForCompletionCommitOnMySQL(t *testing.T) {
	claimWaitsForCommit(t, "kb-k5c", EventTypeCompleted, fenceV1, "put "+fenceDoc)
}

// claimWaitsForCommit runs one (d1, ev) batch whose single contribution write
// (wantOp) blocks in the store, and asserts that a Claim started meanwhile
// waits for the dataset row lock until the write returns. The order is read
// from one sequence counter.
func claimWaitsForCommit(t *testing.T, kb string, ev EventType, content, wantOp string) {
	t.Helper()
	db := openOrderMySQL(t)
	seedKnowledgebases(t, db, kb)
	setFenceNav(t, nil)
	sched := newScheduler(db, nil, "worker", time.Minute)
	store := newRecordingStore()
	entered := make(chan struct{})
	release := make(chan struct{})
	var enterOnce, releaseOnce sync.Once
	openRelease := func() { releaseOnce.Do(func() { close(release) }) }
	t.Cleanup(openRelease)
	block := func() {
		enterOnce.Do(func() { close(entered) })
		<-release
	}
	if ev == EventTypeDeleted {
		store.onDelete = block
	} else {
		store.onPut = block
	}
	fencePublish(t, sched, kb, ev)
	cr1 := fenceClaim(t, sched, kb, 1)
	// Expire before worker 1 starts: on the fixed code its commit holds the
	// row FOR UPDATE, so a fixture UPDATE then would block on it.
	expireFenceLease(t, db, kb)

	var seq atomic.Int64
	w1 := newFenceWorker(sched, store, content, nil)
	done := w1.start(t, kb, cr1)
	select {
	case <-entered:
	case err := <-done:
		t.Fatalf("fixture: worker 1 returned (%v) before its commit's %s", err, wantOp)
	case <-time.After(fenceWait):
		t.Fatalf("fixture: worker 1 never reached its commit's %s", wantOp)
	}

	type outcome struct {
		cr  ClaimResult
		ok  bool
		err error
		seq int64
	}
	claimed := make(chan outcome, 1)
	ctx := t.Context()
	go func() {
		cr, ok, err := sched.Claim(ctx, kb)
		claimed <- outcome{cr, ok, err, seq.Add(1)}
	}()
	deadline := time.After(fenceWait)
	var waitSeq int64
	for waitSeq == 0 {
		var waits int64
		if err := db.Raw(orderRowWaitQuery, "'"+kb+"'").Scan(&waits).Error; err != nil {
			t.Fatal(err)
		}
		if waits > 0 {
			waitSeq = seq.Add(1)
			break
		}
		select {
		case o := <-claimed:
			t.Fatalf("worker 2's Claim returned (ok %v, err %v) while worker 1 was inside its commit, without waiting for the row lock", o.ok, o.err)
		case <-deadline:
			t.Fatal("worker 2's Claim never waited for the dataset row lock")
		case <-time.After(20 * time.Millisecond):
		}
	}
	releaseSeq := seq.Add(1)
	openRelease()

	if err := waitWorker(t, done); err != nil {
		t.Errorf("worker 1 returned %v, want nil", err)
	}
	if ops := store.recorded(); !slices.Equal(ops, []string{wantOp}) {
		t.Errorf("worker 1 wrote %v, want only %q", ops, wantOp)
	}
	var o outcome
	select {
	case o = <-claimed:
	case <-time.After(fenceWait):
		t.Fatal("worker 2's Claim did not return after the commit")
	}
	if o.err != nil || !o.ok || o.cr.Token == cr1.Token {
		t.Errorf("worker 2's Claim = %+v ok %v err %v, want a new claim", o.cr, o.ok, o.err)
	}
	if !(waitSeq < releaseSeq && releaseSeq < o.seq) {
		t.Errorf("sequence: waiter seen %d, release %d, claim returned %d; want waiter < release < claim", waitSeq, releaseSeq, o.seq)
	}
}
