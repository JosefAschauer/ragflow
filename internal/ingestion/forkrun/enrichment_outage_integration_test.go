//go:build integration

package forkrun

import (
	"context"
	"fmt"
	"testing"
	"time"

	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkindex"
)

// TestEnrichmentOutageThenRecoveryOnMySQL pins pin 51 at the rows' level: a
// resource down for N documents opens one hold; while it is open the sweep
// releases one trial at a time and only when the hold's yield is due; the
// trial's failure grows the yield; once the resource answers, the trial
// closes the hold and every row ends done.
func TestEnrichmentOutageThenRecoveryOnMySQL(t *testing.T) {
	const n = 4
	const key = "runtime:8000"
	db := enrichmentMySQL(t, "u4enrich_outage_it", n)
	now := time.Now().Truncate(time.Second)
	previous := enrichmentNow
	enrichmentNow = func() time.Time { return now }
	t.Cleanup(func() { enrichmentNow = previous })
	rows := EnrichmentRows{DB: db}
	declared := append(BaseEnrichmentKeys().Declared(), key)
	ids := make([]string, n)
	for i := 0; i < n; i++ {
		ids[i] = fmt.Sprintf("row-%02d", i)
		if err := db.Create(enrichmentRowOf(fmt.Sprintf("doc-%02d", i), ids[i], 0, EnrichmentVerdict{Generation: "gen-1", ExpectedVersion: "7",
			Published: true})).Error; err != nil {
			t.Fatal(err)
		}
	}
	executions := 0
	run := func(id string, down bool) string {
		t.Helper()
		row, v, got, err := rows.Claim(context.Background(), id, declared, "")
		if err != nil {
			t.Fatal(err)
		}
		if got != EnrichmentClaimed {
			return got
		}
		executions++
		terminal := EnrichmentTerminal{Progress: 1, Message: "done",
			Evidence: map[string]forkindex.ResourceCall{key: {Any: now, Work: now}}}
		if down {
			terminal = EnrichmentTerminal{Progress: -1, Cause: EnrichmentWaiting, Class: WaitUnavailable, Resource: key, Duration: 60,
				Message: "unavailable"}
		}
		now = now.Add(time.Minute)
		if applied, err := rows.Finish(context.Background(), row, v, terminal); err != nil || !applied {
			t.Fatalf("finish %s: %v %v", id, applied, err)
		}
		return got
	}
	sweep := func() []string {
		t.Helper()
		var released []string
		for _, id := range ids {
			got, err := rows.SweepRow(context.Background(), &recordingPublisher{}, id, EnrichmentSweep{})
			if err != nil {
				t.Fatal(err)
			}
			if got == EnrichmentRequeued {
				released = append(released, id)
			}
		}
		return released
	}
	// The outage: the first two documents fail and open the hold; the others are gated.
	for _, id := range ids {
		run(id, true)
	}
	var h entity.ForkResourceHold
	if err := db.Where("resource = ?", key).Take(&h).Error; err != nil || !h.Open {
		t.Fatalf("hold %+v, %v; want open", h, err)
	}
	gatedExecutions := executions
	if gatedExecutions != 2 {
		t.Fatalf("executions during the outage start %d; want 2 (the rest gated)", gatedExecutions)
	}
	// Not due yet: nothing released.
	if released := sweep(); len(released) != 0 {
		t.Fatalf("released %v before the hold's yield", released)
	}
	// Due: exactly one trial, which fails again; the yield grows.
	now = now.Add(time.Duration(h.FailedSeconds+1) * time.Second)
	released := sweep()
	if len(released) != 1 {
		t.Fatalf("released %v; want one trial", released)
	}
	run(released[0], true)
	if err := db.Where("resource = ?", key).Take(&h).Error; err != nil || !h.Open || h.FailedSeconds != 180 {
		t.Fatalf("hold %+v; want open with the trial's cost added", h)
	}
	// Recovery: the next due trial answers and closes the hold; every row follows.
	for round := 0; round < 3*n; round++ {
		now = now.Add(time.Hour)
		for _, id := range sweep() {
			run(id, false)
		}
	}
	for _, id := range ids {
		var row entity.Task
		if err := db.Where("id = ?", id).Take(&row).Error; err != nil || row.Progress != 1 {
			t.Fatalf("%s: %v %v; want done", id, row.Progress, err)
		}
	}
	if err := db.Where("resource = ?", key).Take(&h).Error; err != nil || h.Open {
		t.Fatalf("hold %+v; want closed", h)
	}
}
