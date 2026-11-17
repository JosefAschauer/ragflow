package service

import (
	"context"
	"testing"
	"time"

	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/ingestion/testutil"
)

// Off fork mode a task delivery (design §2 row 15, leaseForkRun) runs
// unleased for a dataset holding a fork profile (a state the startup check
// forbids then), and the profile lookup both delivery and run share (row 14,
// forkProfileOf) answers none: no fork-table read.
func TestForkRunLeaseOffForkModeReadsNoProfile(t *testing.T) {
	db := testutil.SetupTestDB(t)
	t.Cleanup(testutil.ReplaceDBForTest(t, db))
	_, kbID, docID, taskID := testutil.SeedTestData(t, db, testutil.WithTenantID("tenant-1"), testutil.WithKBID("kb-1"),
		testutil.WithDocID("doc-1"), testutil.WithTaskID("task-1"))
	if err := db.Create(&entity.ForkDatasetProfile{KbID: kbID, Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	locks := 0
	useRunLocks(t, func(string, string) (forkrun.Lock, error) {
		locks++
		return fakeForkLock{acquire: false}, nil
	})
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, db)
	if profile, err := forkProfileOf(t.Context(), kbID); profile != nil || err != nil {
		t.Fatalf("forkProfileOf = %+v, %v; want none", profile, err)
	}
	ingestor := newUnitIngestor("test", 1, []string{"pdf"})
	if _, release, err := ingestor.leaseForkRun(&entity.IngestionTask{ID: taskID, DocumentID: docID, DatasetID: kbID}); err != nil || locks != 0 {
		t.Fatalf("leaseForkRun = %v after %d lock calls; want an unleased run", err, locks)
	} else {
		release()
	}
}

// Off fork mode neither fork sweep starts (design §2 rows 35, 36), with the
// visual-graph sweep's flag on: no build and no fork-table read.
func TestForkSweepsOffForkModeDoNotStart(t *testing.T) {
	previous := visualGraphSweepInterval
	visualGraphSweepInterval = 5 * time.Millisecond
	t.Cleanup(func() { visualGraphSweepInterval = previous })
	f := newVGFixture(t, vgOn())
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, f.db)
	ingestor := newUnitIngestor("test", 1, []string{"pdf"})
	ingestor.visualGraphSweep, ingestor.vgSweep = true, f.sweep
	ingestor.startForkSweeps()
	time.Sleep(100 * time.Millisecond)
	stopCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	ingestor.Stop(stopCtx)
	cancel()
	if f.builder.calls() != 0 {
		t.Fatalf("visual graph built %d times off fork mode", f.builder.calls())
	}
}

// In fork mode the helper starts both sweeps (the visual-graph one behind its
// flag), as start did before.
func TestForkSweepsInForkModeStart(t *testing.T) {
	previous := visualGraphSweepInterval
	visualGraphSweepInterval = 5 * time.Millisecond
	t.Cleanup(func() { visualGraphSweepInterval = previous })
	f := newVGFixture(t, vgOn())
	forkmodetest.On(t)
	ingestor := newUnitIngestor("test", 1, []string{"pdf"})
	ingestor.visualGraphSweep, ingestor.vgSweep = true, f.sweep
	ingestor.startForkSweeps()
	deadline := time.Now().Add(2 * time.Second)
	for time.Now().Before(deadline) && f.builder.calls() == 0 {
		time.Sleep(5 * time.Millisecond)
	}
	stopCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	ingestor.Stop(stopCtx)
	cancel()
	if f.builder.calls() == 0 {
		t.Fatal("fork mode on: the visual-graph sweep did not build")
	}
}

// Off fork mode an enrichment wake-up (unit 4: its claim reads
// fork_resource_hold) is acked without a run and without a fork-table read.
func TestForkEnrichmentOffForkModeAcksWithoutAForkTable(t *testing.T) {
	f := newEnrichFixture(t, &scriptedEnricher{call: doneEnrichCall("7")}, forkrun.EnrichmentVerdict{})
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, f.db)
	settled(t, f.deliver(t), 1, 0, 0)
	if row, _ := f.row(t); row.Progress != 0 || f.enricher.count() != 0 {
		t.Fatalf("row %v calls %d; want untouched and no run", row.Progress, f.enricher.count())
	}
}

// Off fork mode the enrichment marker pass does not start (L57): a due
// marker of a fork document is neither planned nor touches a fork table.
func TestForkEnrichmentMarkersOffForkModeDoNotStart(t *testing.T) {
	f := newEnrichFixture(t, &scriptedEnricher{call: doneEnrichCall("7")}, forkrun.EnrichmentVerdict{})
	if err := forkrun.MarkEnrichmentDue(t.Context(), f.db, []string{f.docID}); err != nil {
		t.Fatal(err)
	}
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, f.db)
	f.ingestor.startForkEnrichmentMarkers()
	time.Sleep(200 * time.Millisecond)
	stopCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	f.ingestor.Stop(stopCtx)
	cancel()
	var markers int64
	if err := f.db.Model(&entity.Task{}).Where("task_type = ?", forkrun.EnrichmentBackfillTaskType).Count(&markers).Error; err != nil || markers != 1 {
		t.Fatalf("markers %d, %v; want the marker untouched", markers, err)
	}
}
