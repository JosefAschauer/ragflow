//go:build integration

package forkrun

import (
	"context"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"gorm.io/gorm/clause"

	"ragflow/internal/dao"
	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkindex"
)

// TestEnrichmentOppositeOrderFinishesOnMySQL pins R2-4's lock order: pairs of
// finishes lock the same two records from opposite sides (one fails on A and
// proves B, the other fails on B and proves A), each transaction run once
// without the retry: no lock conflict occurs at all, so the key order, not
// the retry, keeps them apart.
func TestEnrichmentOppositeOrderFinishesOnMySQL(t *testing.T) {
	const pairs = 20
	db := enrichmentMySQL(t, "u4enrich_finish_order_it", 2*pairs)
	tasks, verdicts := claimedRows(t, db, 2*pairs)
	var conflicts atomic.Int32
	previous := retryLockConflicts
	retryLockConflicts = func(_ context.Context, _ string, attempt func() error) error {
		err := attempt()
		if dao.IsLockConflict(err) {
			conflicts.Add(1)
		}
		return err
	}
	t.Cleanup(func() { retryLockConflicts = previous })
	rows := EnrichmentRows{DB: db}
	now := time.Now()
	start := make(chan struct{})
	var wg sync.WaitGroup
	errs := make([]error, 2*pairs)
	for i := 0; i < 2*pairs; i++ {
		failOn, prove := "a:1", "b:1"
		if i%2 == 1 {
			failOn, prove = prove, failOn
		}
		wg.Add(1)
		go func(i int, failOn, prove string) {
			defer wg.Done()
			<-start
			_, errs[i] = rows.Finish(context.Background(), tasks[i], verdicts[i], EnrichmentTerminal{Progress: -1, Cause: EnrichmentWaiting,
				Class: WaitUnavailable, Resource: failOn, Duration: 1, Message: "unavailable",
				Evidence: map[string]forkindex.ResourceCall{prove: {Any: now, Work: now}}})
		}(i, failOn, prove)
	}
	close(start)
	wg.Wait()
	if n := conflicts.Load(); n != 0 {
		t.Fatalf("%d lock conflicts; want none (records locked in key order)", n)
	}
	for i, err := range errs {
		if err != nil {
			t.Fatalf("finish %d: %v", i, err)
		}
	}
}

// TestEnrichmentReleaseLocksTheRecordOnMySQL pins pin 50 by its lock: a
// release that finds the hold due and its slot free waits for the record's
// row lock; when the transaction holding it gave the slot to another live
// trial meanwhile, the release re-reads the record under its lock and leaves
// the row waiting. Without the lock it would overwrite the other trial (two
// trials).
func TestEnrichmentReleaseLocksTheRecordOnMySQL(t *testing.T) {
	db := enrichmentMySQL(t, "u4enrich_release_lock_it", 2)
	past := time.Now().Add(-time.Hour).UnixMilli()
	if err := db.Create(&entity.ForkResourceHold{Resource: "store", Open: true, FailedSeconds: 1, LastEnd: past, Since: past}).Error; err != nil {
		t.Fatal(err)
	}
	waiting := EnrichmentVerdict{Generation: "gen-1", ExpectedVersion: "7", Published: true, Cause: EnrichmentWaiting,
		Resources: BaseEnrichmentKeys().Declared(), Wait: &EnrichmentWait{Class: WaitUnavailable, Resource: "store", LastEnd: past, Since: past}}
	if err := db.Create(enrichmentRowOf("doc-00", "row-00", -1, waiting)).Error; err != nil {
		t.Fatal(err)
	}
	// The other trial: a queued row of another document.
	if err := db.Create(enrichmentRowOf("doc-01", "other-trial", 0, EnrichmentVerdict{Generation: "gen-1", ExpectedVersion: "7",
		Published: true})).Error; err != nil {
		t.Fatal(err)
	}
	holder := db.Begin()
	var held []entity.ForkResourceHold
	if err := holder.Clauses(clause.Locking{Strength: "UPDATE"}).Where("resource = ?", "store").Find(&held).Error; err != nil {
		holder.Rollback()
		t.Fatal(err)
	}
	var outcome string
	var releaseErr error
	done := make(chan struct{})
	go func() {
		defer close(done)
		outcome, releaseErr = EnrichmentRows{DB: db}.SweepRow(context.Background(), &recordingPublisher{}, "row-00", EnrichmentSweep{})
	}()
	waited := mysqltest.AwaitLockWait(t, db, done)
	if err := holder.Model(&entity.ForkResourceHold{}).Where("resource = ?", "store").Update("trial_row", "other-trial").Error; err != nil {
		holder.Rollback()
		t.Fatal(err)
	}
	if err := holder.Commit().Error; err != nil {
		t.Fatal(err)
	}
	<-done
	var h entity.ForkResourceHold
	if err := db.Where("resource = ?", "store").Take(&h).Error; err != nil {
		t.Fatal(err)
	}
	var row entity.Task
	if err := db.Where("id = ?", "row-00").Take(&row).Error; err != nil {
		t.Fatal(err)
	}
	if releaseErr != nil || !waited || outcome != EnrichmentStillWaiting || h.TrialRow != "other-trial" || row.Progress != -1 {
		t.Fatalf("release %q, %v, waited %v, trial %q, row %v; want it to wait for the record and leave the other trial",
			outcome, releaseErr, waited, h.TrialRow, row.Progress)
	}
}
