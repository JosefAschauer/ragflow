package service

import (
	"context"
	"reflect"
	"sync/atomic"
	"testing"
	"testing/synctest"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/ingestion/testutil"
	"ragflow/internal/observability"

	"gorm.io/gorm"
)

// seedStoppingTasks seeds a STOPPING task of a fork-profile dataset and one of
// a dataset without a profile, and returns the fork task's document and the two
// task ids.
func seedStoppingTasks(t *testing.T, db *gorm.DB) (forkDoc, forkTask, plainTask string) {
	t.Helper()
	_, forkKB, forkDoc, forkTask := testutil.SeedTestData(t, db, testutil.WithTenantID("tenant-fork"), testutil.WithKBID("kb-fork"),
		testutil.WithDocID("doc-fork"), testutil.WithTaskID("task-fork"))
	_, _, _, plainTask = testutil.SeedTestData(t, db, testutil.WithTenantID("tenant-plain"), testutil.WithKBID("kb-plain"),
		testutil.WithDocID("doc-plain"), testutil.WithTaskID("task-plain"))
	if err := db.Create(&entity.ForkDatasetProfile{KbID: forkKB, Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Model(&entity.IngestionTask{}).Where("id IN ?", []string{forkTask, plainTask}).Update("status", common.STOPPING).Error; err != nil {
		t.Fatal(err)
	}
	return forkDoc, forkTask, plainTask
}

func loadTask(t *testing.T, db *gorm.DB, id string) entity.IngestionTask {
	t.Helper()
	var task entity.IngestionTask
	if err := db.First(&task, "id = ?", id).Error; err != nil {
		t.Fatal(err)
	}
	return task
}

// stoppedWrites counts the task's status writes to STOPPED that changed its
// row.
func stoppedWrites(t *testing.T, db *gorm.DB) func() int64 {
	t.Helper()
	var n atomic.Int64
	name := "test:stopped-writes:" + t.Name()
	if err := db.Callback().Update().After("gorm:update").Register(name, func(tx *gorm.DB) {
		if updates, ok := tx.Statement.Dest.(map[string]any); ok && tx.Statement.Table == "ingestion_task" &&
			updates["status"] == common.STOPPED && tx.Error == nil && tx.Statement.RowsAffected > 0 {
			n.Add(1)
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Callback().Update().Remove(name) })
	return n.Load
}

// DZ-a (PLAN §2, rebase invariant L24): the startup pass leaves a STOPPING
// fork-profile task whose run lease another holder has untouched: still
// STOPPING, its row, its document and its run log unwritten. A STOPPING task
// of a dataset without a profile is finalized in the same pass.
func TestStoppingRecoveryLeavesALeasedForkTaskAlone(t *testing.T) {
	forkmodetest.On(t)
	db := testutil.SetupTestDB(t)
	t.Cleanup(testutil.ReplaceDBForTest(t, db))
	forkDoc, forkTask, plainTask := seedStoppingTasks(t, db)
	leased := []string{}
	useRunLocks(t, func(doc, _ string) (forkrun.Lock, error) {
		leased = append(leased, doc)
		return fakeForkLock{acquire: false}, nil
	})
	taskBefore := loadTask(t, db, forkTask)
	var docBefore entity.Document
	if err := db.First(&docBefore, "id = ?", forkDoc).Error; err != nil {
		t.Fatal(err)
	}

	if err := newUnitIngestor("test", 1).recoverStoppingTasks(t.Context()); err != nil {
		t.Fatalf("recoverStoppingTasks: %v", err)
	}

	var docAfter entity.Document
	if err := db.First(&docAfter, "id = ?", forkDoc).Error; err != nil {
		t.Fatal(err)
	}
	var events int64
	if err := db.Model(&entity.IngestionTaskLog{}).Where("task_id = ?", forkTask).Count(&events).Error; err != nil {
		t.Fatal(err)
	}
	if taskAfter := loadTask(t, db, forkTask); !reflect.DeepEqual(taskAfter, taskBefore) || !reflect.DeepEqual(docAfter, docBefore) || events != 0 {
		t.Fatalf("leased fork task %s (row changed %v, document changed %v, %d run log events); want it STOPPING and unwritten",
			taskAfter.Status, !reflect.DeepEqual(taskAfter, taskBefore), !reflect.DeepEqual(docAfter, docBefore), events)
	}
	if len(leased) != 1 || leased[0] != forkDoc {
		t.Fatalf("leases asked %v; want the fork document's only", leased)
	}
	if status := loadTask(t, db, plainTask).Status; status != common.STOPPED {
		t.Fatalf("plain STOPPING task %s after the pass; want STOPPED", status)
	}
}

// DZ-b (PLAN §2, rebase invariant L24): a fork-profile STOPPING task the
// startup pass left because its lease was held is finalized by the fork sweep
// once the lease is free, exactly once.
func TestForkSweepFinalizesAStoppingTaskOnceTheLeaseIsFree(t *testing.T) {
	forkmodetest.On(t)
	previous := forkSweepInterval
	forkSweepInterval = 10 * time.Millisecond
	t.Cleanup(func() { forkSweepInterval = previous })
	db := testutil.SetupTestDB(t)
	t.Cleanup(testutil.ReplaceDBForTest(t, db))
	_, forkTask, plainTask := seedStoppingTasks(t, db)
	if err := db.Model(&entity.IngestionTask{}).Where("id = ?", plainTask).Update("status", common.COMPLETED).Error; err != nil {
		t.Fatal(err)
	}
	var held atomic.Bool
	held.Store(true)
	var attempts atomic.Int64
	useRunLocks(t, func(string, string) (forkrun.Lock, error) {
		attempts.Add(1)
		return fakeForkLock{acquire: !held.Load(), renew: true}, nil
	})
	writes := stoppedWrites(t, db)
	ingestor := newUnitIngestor("test", 1)
	ingestor.startForkPurgeSweep()
	t.Cleanup(func() {
		stopCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		ingestor.Stop(stopCtx)
	})
	waitFor := func(what string, done func() bool) {
		t.Helper()
		deadline := time.Now().Add(5 * time.Second)
		for !done() {
			if time.Now().After(deadline) {
				t.Fatalf("%s: task %s, lease attempts %d, STOPPED writes %d", what, loadTask(t, db, forkTask).Status, attempts.Load(), writes())
			}
			time.Sleep(5 * time.Millisecond)
		}
	}
	waitFor("the sweep never asked for the held lease", func() bool { return attempts.Load() > 0 })
	if status := loadTask(t, db, forkTask).Status; status != common.STOPPING || writes() != 0 {
		t.Fatalf("task %s, STOPPED writes %d while the lease was held; want STOPPING and none", status, writes())
	}
	held.Store(false)
	waitFor("the fork sweep did not finalize the task once the lease was free", func() bool {
		return loadTask(t, db, forkTask).Status == common.STOPPED
	})
	settled := attempts.Load()
	time.Sleep(10 * forkSweepInterval)
	if writes() != 1 || attempts.Load() != settled {
		t.Fatalf("STOPPED writes %d, lease attempts after the finalize %d; want one write and no further attempt", writes(), attempts.Load()-settled)
	}
}

// DL-1 (PLAN §2, DL): a running fork task's attempt context derives from its
// run lease: when the lease lapses, the context runDocumentTask holds ends with
// a lease-lost cause, and it still carries the task root's values (the
// consumed subject). The run lease's TTL is minutes, so the test runs in a
// synctest bubble, where it lapses in fake time.
func TestLostRunLeaseCancelsTheRunningAttempt(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		forkmodetest.On(t)
		db := testutil.SetupTestDB(t)
		t.Cleanup(testutil.ReplaceDBForTest(t, db))
		_, kbID, _, taskID := testutil.SeedTestData(t, db)
		if err := db.Model(&entity.IngestionTask{}).Where("id = ?", taskID).Update("status", common.SCHEDULED).Error; err != nil {
			t.Fatal(err)
		}
		if err := db.Create(&entity.ForkDatasetProfile{KbID: kbID, Profile: entity.ForkProfileV1}).Error; err != nil {
			t.Fatal(err)
		}
		useRunLocks(t, func(string, string) (forkrun.Lock, error) { return fakeForkLock{acquire: true, renew: false}, nil })
		ingestor := newUnitIngestor("test-fork-lease", 1)
		ran, lost, queue := false, false, ""
		ingestor.runDocumentTask = func(ctx context.Context, _ *entity.IngestionTask) error {
			ran = true
			queue = observability.NatsQueue(ctx)
			select {
			case <-ctx.Done():
				lost = forkrun.LeaseLost(ctx, nil)
			case <-time.After(2 * forkrun.RunLeaseTTL):
				t.Error("the attempt context outlived its lapsed run lease")
			}
			return ctx.Err()
		}
		const subject = "high.tasks.RAGFLOW"
		handle := &subjectTaskHandle{msg: common.TaskMessage{TaskID: taskID, TaskType: common.TaskTypeIngestionTask}, subject: subject}
		ingestor.handleAndExecute(nil, handle)
		if !ran || !lost || queue != subject {
			t.Fatalf("ran %v, attempt ended by a lost lease %v, attempt NatsQueue %q; want the run's context cancelled by the lapse and carrying %q",
				ran, lost, queue, subject)
		}
		if status := loadTask(t, db, taskID).Status; status != common.RUNNING || handle.acks.Load() != 0 {
			t.Fatalf("task %s, acks %d; want it left RUNNING for redelivery", status, handle.acks.Load())
		}
	})
}
