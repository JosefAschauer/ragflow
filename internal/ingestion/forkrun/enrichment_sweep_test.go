package forkrun

import (
	"context"
	"fmt"
	"testing"
	"time"

	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkindex"
)

func sweepOne(t *testing.T, db *gorm.DB, id string, s EnrichmentSweep) (string, *recordingPublisher) {
	t.Helper()
	publisher := &recordingPublisher{}
	got, err := EnrichmentRows{DB: db}.SweepRow(context.Background(), publisher, id, s)
	if err != nil {
		t.Fatalf("sweep %s: %v", id, err)
	}
	return got, publisher
}

// TestEnrichmentSweepCandidatesSelectByVerdict pins the sweep's selection: the
// unpublished queued rows, the waiting rows whose own yield is due, the capped
// rows below the configured cap and the stale published 0 and 0.01 rows; never
// a recent queued or claimed row, a waiting row not due, a failed, refused,
// abandoned, superseded, unresolvable-lane or done row.
func TestEnrichmentSweepCandidatesSelectByVerdict(t *testing.T) {
	db := sweepDB(t, common.COMPLETED)
	now := time.Unix(10_000, 0)
	atTime(t, &now)
	sweepRow(t, db, "unpublished", 0, 0, EnrichmentVerdict{})
	sweepRow(t, db, "published", 0, 0, EnrichmentVerdict{Published: true})
	sweepRow(t, db, "claimed", 0.01, 0, EnrichmentVerdict{Published: true})
	waitingRow(t, db, "doc-1", "waiting-due", "store", 1, now.Add(-time.Minute).UnixMilli(), 30)
	waitingRow(t, db, "doc-1", "waiting-later", "store", 1, now.Add(-time.Minute).UnixMilli(), 90)
	sweepRow(t, db, "capped", -1, 0, EnrichmentVerdict{Published: true, Cause: EnrichmentLaneFailed, Lane: &EnrichmentLane{Cause: LaneCapped, CapUsed: 2}})
	for _, cause := range []string{EnrichmentRefused, EnrichmentFailed, EnrichmentAbandoned, EnrichmentSuperseded} {
		sweepRow(t, db, cause, -1, 0, EnrichmentVerdict{Published: true, Cause: cause, Code: "x"})
	}
	sweepRow(t, db, "lane-unresolvable", -1, 0, EnrichmentVerdict{Published: true, Cause: EnrichmentLaneFailed,
		Lane: &EnrichmentLane{Cause: LaneUnresolvableModel}})
	sweepRow(t, db, "abandoned-unpublished", -1, 0, EnrichmentVerdict{Cause: EnrichmentAbandoned})
	sweepRow(t, db, "done", 1, 0, EnrichmentVerdict{Published: true})
	sweepRow(t, db, "stale-published", 0, 0, EnrichmentVerdict{Published: true})
	sweepRow(t, db, "stale-claimed", 0.01, 0, EnrichmentVerdict{Published: true})
	sweepRow(t, db, "stale-done", 1, 0, EnrichmentVerdict{Published: true})
	for _, id := range []string{"stale-published", "stale-claimed", "stale-done"} {
		backdate(t, db, id)
	}
	if ids := candidateIDs(t, EnrichmentRows{DB: db}, 3, nil); fmt.Sprint(ids) != "[unpublished waiting-due capped stale-claimed stale-published]" {
		t.Fatalf("candidates = %v", ids)
	}
}

// TestEnrichmentSweepRowFollowsTheRules pins the sweep's per-row rules: P56
// and P7 (unpublished rows by their parse), pin 31 (a waiting row left before
// its due time, re-queued after it, retry_count never touched), a reparsed
// waiting row abandoned, failed and refused rows left, pin 46 (the cap raise
// unchanged), a claimed row left.
func TestEnrichmentSweepRowFollowsTheRules(t *testing.T) {
	now := time.Unix(10_000, 0)
	capped := func(capUsed int) EnrichmentVerdict {
		return EnrichmentVerdict{Published: true, Cause: EnrichmentLaneFailed, Lane: &EnrichmentLane{Cause: LaneCapped, CapUsed: capUsed}}
	}
	waiting := func(failed float64) EnrichmentVerdict {
		return EnrichmentVerdict{Published: true, Cause: EnrichmentWaiting, FailedSeconds: failed, Executions: 2,
			Wait: &EnrichmentWait{Class: WaitUnavailable, Resource: "store", LastEnd: now.Add(-time.Minute).UnixMilli(), Since: 1}}
	}
	cases := []struct {
		name       string
		status     string
		generation string
		progress   float64
		retries    int64
		verdict    EnrichmentVerdict
		cap        int
		want       string
		messages   int
		progressTo float64
		causeTo    string
	}{
		{"unpublished, parse running (P56)", common.RUNNING, "", 0, 0, EnrichmentVerdict{}, 0, EnrichmentLeft, 0, 0, ""},
		{"unpublished, parse completed (P7)", common.COMPLETED, "", 0, 0, EnrichmentVerdict{}, 0, EnrichmentPublished, 1, 0, ""},
		{"unpublished, parse failed (P7)", common.FAILED, "", 0, 0, EnrichmentVerdict{}, 0, EnrichmentAbandonedRow, 0, -1, EnrichmentAbandoned},
		{"waiting, not due (pin 31)", common.COMPLETED, "", -1, 1, waiting(90), 0, EnrichmentStillWaiting, 0, -1, EnrichmentWaiting},
		{"waiting, due (pin 31)", common.COMPLETED, "", -1, 1, waiting(30), 0, EnrichmentRequeued, 1, 0, ""},
		{"waiting, reparsed", common.COMPLETED, "gen-2", -1, 1, waiting(30), 0, EnrichmentAbandonedRow, 0, -1, EnrichmentAbandoned},
		{"failed", common.COMPLETED, "", -1, 0, EnrichmentVerdict{Published: true, Cause: EnrichmentFailed, Code: "x"}, 9, EnrichmentLeft, 0, -1, EnrichmentFailed},
		{"refused", common.COMPLETED, "", -1, 0, EnrichmentVerdict{Published: true, Cause: EnrichmentRefused, Code: "x"}, 9, EnrichmentLeft, 0, -1, EnrichmentRefused},
		{"claimed", common.COMPLETED, "", 0.01, 0, EnrichmentVerdict{Published: true}, 9, EnrichmentLeft, 0, 0.01, ""},
		{"capped at the configured cap (P33)", common.COMPLETED, "", -1, 0, capped(3), 3, EnrichmentLeft, 0, -1, EnrichmentLaneFailed},
		{"capped, cap raised (pin 46)", common.COMPLETED, "", -1, 2, capped(3), 4, EnrichmentRequeued, 1, 0, ""},
		{"capped, cap raised, reparsed (P61 c)", common.COMPLETED, "gen-2", -1, 0, capped(3), 4, EnrichmentAbandonedRow, 0, -1, EnrichmentAbandoned},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			db := sweepDB(t, tc.status)
			at := now
			atTime(t, &at)
			if tc.generation != "" {
				if err := db.Model(&entity.IngestionTask{}).Where("id = ?", "task-1").Update("pipeline_log_id", tc.generation).Error; err != nil {
					t.Fatal(err)
				}
			}
			sweepRow(t, db, "row", tc.progress, tc.retries, tc.verdict)
			got, publisher := sweepOne(t, db, "row", EnrichmentSweep{Cap: tc.cap})
			if got != tc.want {
				t.Fatalf("outcome %q; want %q", got, tc.want)
			}
			row, v := enrichmentRow(t, db, "row")
			if len(publisher.messages) != tc.messages || row.Progress != tc.progressTo || row.RetryCount != tc.retries || v.Cause != tc.causeTo {
				t.Fatalf("messages %d, progress %v, retries %d, cause %q; want %d, %v, %d, %q", len(publisher.messages), row.Progress,
					row.RetryCount, v.Cause, tc.messages, tc.progressTo, tc.retries, tc.causeTo)
			}
			if tc.want == EnrichmentRequeued && (!v.Published || v.Lane != nil || v.Wait != nil || publisher.messages[0].TaskID != "row" ||
				v.Executions != tc.verdict.Executions || v.FailedSeconds != tc.verdict.FailedSeconds) {
				t.Fatalf("re-queued verdict %+v, messages %v", v, publisher.messages)
			}
		})
	}
}

// TestEnrichmentSweepReconcilesADoneDocument pins pin 24's sweep half: a
// waiting row whose document already carries its expected version is done.
func TestEnrichmentSweepReconcilesADoneDocument(t *testing.T) {
	db := sweepDB(t, common.COMPLETED)
	if err := db.Model(&entity.Document{}).Where("id = ?", "doc-1").Update("artifact_enrichment_version", "7").Error; err != nil {
		t.Fatal(err)
	}
	waitingRow(t, db, "doc-1", "row", "store", 1, 0, 0)
	if got, publisher := sweepOne(t, db, "row", EnrichmentSweep{}); got != EnrichmentDone || len(publisher.messages) != 0 {
		t.Fatalf("outcome %q, messages %d", got, len(publisher.messages))
	}
	if row, v := enrichmentRow(t, db, "row"); row.Progress != 1 || v.Cause != "" {
		t.Fatalf("row %v %+v; want done", row.Progress, v)
	}
}

// TestEnrichmentSweepStaleRows pins rule 6's sweep half: a stale claimed row
// waits, interrupted, at the cost of the time since its claim; a stale queued
// row's wake-up is re-sent, retry_count untouched; a just-claimed row is left.
func TestEnrichmentSweepStaleRows(t *testing.T) {
	t.Run("stale claimed", func(t *testing.T) {
		db := sweepDB(t, common.COMPLETED)
		sweepRow(t, db, "row", 0.01, 0, EnrichmentVerdict{Published: true, Executions: 1})
		begin := time.Now().Add(-EnrichmentStaleAfter - time.Hour)
		if err := db.Model(&entity.Task{}).Where("id = ?", "row").UpdateColumn("begin_at", begin).Error; err != nil {
			t.Fatal(err)
		}
		backdate(t, db, "row")
		if got, publisher := sweepOne(t, db, "row", EnrichmentSweep{}); got != EnrichmentStillWaiting || len(publisher.messages) != 0 {
			t.Fatalf("outcome %q, messages %d", got, len(publisher.messages))
		}
		row, v := enrichmentRow(t, db, "row")
		if row.Progress != -1 || v.Wait == nil || v.Wait.Class != WaitInterrupted || v.FailedSeconds < EnrichmentStaleAfter.Seconds() {
			t.Fatalf("row %v %+v; want waiting interrupted with the claimed time as cost", row.Progress, v)
		}
	})
	t.Run("stale queued", func(t *testing.T) {
		db := sweepDB(t, common.COMPLETED)
		sweepRow(t, db, "row", 0, 2, EnrichmentVerdict{Published: true})
		backdate(t, db, "row")
		if got, publisher := sweepOne(t, db, "row", EnrichmentSweep{}); got != EnrichmentRequeued || len(publisher.messages) != 1 {
			t.Fatalf("outcome %q, messages %d", got, len(publisher.messages))
		}
		if row, _ := enrichmentRow(t, db, "row"); row.Progress != 0 || row.RetryCount != 2 || staleRow(row, time.Now()) {
			t.Fatalf("row %+v", row)
		}
	})
	t.Run("a claim refreshes the row", func(t *testing.T) {
		db := sweepDB(t, common.COMPLETED)
		sweepRow(t, db, "row", 0, 0, EnrichmentVerdict{Published: true})
		backdate(t, db, "row")
		claim(t, EnrichmentRows{DB: db}, "row", EnrichmentClaimed)
		if ids := candidateIDs(t, EnrichmentRows{DB: db}, 0, nil); len(ids) != 0 {
			t.Fatalf("candidates %v; want none for a just-claimed row", ids)
		}
	})
}

// TestEnrichmentReleaseReadsTheLiveSettingsGeneration pins F8 of review r1 on
// the release: a released waiting row carries the dataset's live settings
// generation; a cap-raise re-queue keeps the row's.
func TestEnrichmentReleaseReadsTheLiveSettingsGeneration(t *testing.T) {
	db := sweepDB(t, common.COMPLETED)
	waitingRow(t, db, "doc-1", "row", "store", 1, 0, 0)
	if got, _ := sweepOne(t, db, "row", EnrichmentSweep{}); got != EnrichmentRequeued {
		t.Fatalf("outcome %q", got)
	}
	if _, v := enrichmentRow(t, db, "row"); v.SettingsGeneration != 5 {
		t.Fatalf("settings generation %d; want 5", v.SettingsGeneration)
	}
	db = sweepDB(t, common.COMPLETED)
	sweepRow(t, db, "row", -1, 0, EnrichmentVerdict{SettingsGeneration: 3, Published: true, Cause: EnrichmentLaneFailed,
		Lane: &EnrichmentLane{Cause: LaneCapped, CapUsed: 1}})
	if got, _ := sweepOne(t, db, "row", EnrichmentSweep{Cap: 2}); got != EnrichmentRequeued {
		t.Fatalf("outcome %q", got)
	}
	if _, v := enrichmentRow(t, db, "row"); v.SettingsGeneration != 3 {
		t.Fatalf("cap raise generation %d; want 3", v.SettingsGeneration)
	}
}

// TestEnrichmentReleaseTakesTheTrialInFIFOOrder pins pin 32 and R2-1: with a
// hold open and due, the row that entered waiting first (among the due rows
// declaring the key, whatever key it waits on) is the trial; the others stay
// until the trial ends; a trial that fails again goes to the back.
func TestEnrichmentReleaseTakesTheTrialInFIFOOrder(t *testing.T) {
	db := sweepDB(t, common.COMPLETED)
	addDoc(t, db, "doc-2")
	addDoc(t, db, "doc-3")
	now := time.Unix(10_000, 0)
	atTime(t, &now)
	setHold(t, db, entity.ForkResourceHold{Resource: "store", Open: true, FailedSeconds: 60, LastEnd: now.Add(-2 * time.Minute).UnixMilli()})
	waitingRow(t, db, "doc-3", "newer-gated", "store", now.Add(-time.Minute).UnixMilli(), now.Add(-time.Minute).UnixMilli(), 0)
	waitingRow(t, db, "doc-1", "old", "store", now.Add(-time.Hour).UnixMilli(), now.Add(-time.Hour).UnixMilli(), 60)
	waitingRow(t, db, "doc-2", "on-memory", "memory", now.Add(-30*time.Minute).UnixMilli(), now.Add(-30*time.Minute).UnixMilli(), 0)
	if got, _ := sweepOne(t, db, "newer-gated", EnrichmentSweep{}); got != EnrichmentStillWaiting {
		t.Fatalf("newer row: %q; want waiting", got)
	}
	if got, _ := sweepOne(t, db, "on-memory", EnrichmentSweep{}); got != EnrichmentStillWaiting {
		t.Fatalf("row waiting on another key: %q; want waiting (the old row heads store's queue)", got)
	}
	if got, _ := sweepOne(t, db, "old", EnrichmentSweep{}); got != EnrichmentRequeued {
		t.Fatalf("old row: %q; want the trial", got)
	}
	if h := holdOf(t, db, "store"); h.TrialRow != "old" {
		t.Fatalf("trial %q; want old", h.TrialRow)
	}
	// The live trial keeps the slot.
	if got, _ := sweepOne(t, db, "on-memory", EnrichmentSweep{}); got != EnrichmentStillWaiting {
		t.Fatalf("second release during a live trial: %q", got)
	}
	// The trial fails on store again: cost added, slot freed, it re-enters at the back.
	rows := EnrichmentRows{DB: db}
	row, v := claim(t, rows, "old", EnrichmentClaimed)
	now = now.Add(time.Minute)
	if applied, err := rows.Finish(context.Background(), row, v, waitingOnStore(30)); err != nil || !applied {
		t.Fatalf("finish %v %v", applied, err)
	}
	if h := holdOf(t, db, "store"); h.TrialRow != "" || h.FailedSeconds != 90 {
		t.Fatalf("after the failed trial %+v", h)
	}
	now = now.Add(2 * time.Minute)
	if got, _ := sweepOne(t, db, "on-memory", EnrichmentSweep{}); got != EnrichmentRequeued {
		t.Fatalf("next in line: %q; want the trial", got)
	}
}

// TestEnrichmentTwoOpenHoldsRelease pins R2-1's two-hold case: holds open on
// two keys, one row waiting on each, every row declaring both; the head of the
// queue takes both slots, and once both resources answer every row ends done.
func TestEnrichmentTwoOpenHoldsRelease(t *testing.T) {
	db := sweepDB(t, common.COMPLETED)
	addDoc(t, db, "doc-2")
	now := time.Unix(10_000, 0)
	atTime(t, &now)
	rows := EnrichmentRows{DB: db}
	past := now.Add(-time.Hour).UnixMilli()
	setHold(t, db, entity.ForkResourceHold{Resource: "store", Open: true, FailedSeconds: 10, LastEnd: past, Since: past})
	setHold(t, db, entity.ForkResourceHold{Resource: "objects", Open: true, FailedSeconds: 10, LastEnd: past, Since: past})
	waitingRow(t, db, "doc-1", "x", "store", past, past, 0)
	waitingRow(t, db, "doc-2", "y", "objects", past+1, past, 0)
	if got, _ := sweepOne(t, db, "y", EnrichmentSweep{}); got != EnrichmentStillWaiting {
		t.Fatalf("y: %q; want waiting behind x", got)
	}
	if got, _ := sweepOne(t, db, "x", EnrichmentSweep{}); got != EnrichmentRequeued {
		t.Fatalf("x: %q; want the trial of both holds", got)
	}
	if holdOf(t, db, "store").TrialRow != "x" || holdOf(t, db, "objects").TrialRow != "x" {
		t.Fatal("x did not take both slots in one transaction")
	}
	row, v := claim(t, rows, "x", EnrichmentClaimed)
	proof := forkindex.ResourceCall{Any: now.Add(time.Second), Work: now.Add(time.Second)}
	if applied, err := rows.Finish(context.Background(), row, v, EnrichmentTerminal{Progress: 1, Message: "done",
		Evidence: map[string]forkindex.ResourceCall{"store": proof, "objects": proof}}); err != nil || !applied {
		t.Fatalf("finish x: %v %v", applied, err)
	}
	if holdOf(t, db, "store").Open || holdOf(t, db, "objects").Open {
		t.Fatal("both holds should be closed by the trial's answers")
	}
	if got, _ := sweepOne(t, db, "y", EnrichmentSweep{}); got != EnrichmentRequeued {
		t.Fatalf("y after recovery: %q", got)
	}
	row, v = claim(t, rows, "y", EnrichmentClaimed)
	if applied, err := rows.Finish(context.Background(), row, v, EnrichmentTerminal{Progress: 1, Message: "done"}); err != nil || !applied {
		t.Fatalf("finish y: %v %v", applied, err)
	}
	for _, id := range []string{"x", "y"} {
		if row, _ := enrichmentRow(t, db, id); row.Progress != 1 {
			t.Fatalf("%s: %v; want done", id, row.Progress)
		}
	}
}

// TestEnrichmentReleaseFreesADeadTrial pins pin 33: a trial row that was
// purged or superseded holds no slot; the next release takes it.
func TestEnrichmentReleaseFreesADeadTrial(t *testing.T) {
	for name, trial := range map[string]func(t *testing.T, db *gorm.DB){
		"purged": func(t *testing.T, db *gorm.DB) {},
		"superseded": func(t *testing.T, db *gorm.DB) {
			sweepRow(t, db, "trial", -1, 0, EnrichmentVerdict{Published: true, Cause: EnrichmentSuperseded})
		},
	} {
		t.Run(name, func(t *testing.T) {
			db := sweepDB(t, common.COMPLETED)
			trial(t, db)
			setHold(t, db, entity.ForkResourceHold{Resource: "store", Open: true, TrialRow: "trial"})
			waitingRow(t, db, "doc-1", "row", "store", 1, 0, 0)
			if got, _ := sweepOne(t, db, "row", EnrichmentSweep{}); got != EnrichmentRequeued {
				t.Fatalf("release %q; want the slot taken", got)
			}
		})
	}
}

// TestEnrichmentReleaseAfterTheHoldClosed pins pin 34: with the hold closed,
// every due waiting row is re-queued in the pass.
func TestEnrichmentReleaseAfterTheHoldClosed(t *testing.T) {
	db := sweepDB(t, common.COMPLETED)
	setHold(t, db, entity.ForkResourceHold{Resource: "store"})
	for i := 0; i < 5; i++ {
		waitingRow(t, db, "doc-1", fmt.Sprintf("row-%d", i), "store", int64(i), 0, 0)
	}
	rows := EnrichmentRows{DB: db}
	candidates, err := rows.SweepCandidates(context.Background(), EnrichmentSweep{}, nil)
	if err != nil || len(candidates) != 5 {
		t.Fatalf("candidates %v, %v", candidates, err)
	}
	for _, c := range candidates {
		if got, _ := sweepOne(t, db, c.ID, EnrichmentSweep{}); got != EnrichmentRequeued {
			t.Fatalf("%s: %q", c.ID, got)
		}
	}
}

// TestEnrichmentCapRaiseCannotLoop pins P61 (a) and (d): a create for the
// capped row's (generation, expected version) is a no-op; after the
// re-published row ran again and was capped at the raised cap, the next pass at
// that cap leaves it.
func TestEnrichmentCapRaiseCannotLoop(t *testing.T) {
	ctx := context.Background()
	db := sweepDB(t, common.COMPLETED)
	rows := EnrichmentRows{DB: db}
	v := EnrichmentVerdict{Generation: "gen-1", ExpectedVersion: "7.vlm1.0123456789", VLMModel: "62812a38b00c11f1b27127838a5dd4f4"}
	id, err := rows.Create(ctx, "doc-1", "task-1", v)
	if err != nil {
		t.Fatal(err)
	}
	publisher := &recordingPublisher{}
	if _, err := rows.PublishUnpublished(ctx, publisher, id); err != nil {
		t.Fatal(err)
	}
	cappedAt := func(capUsed int) {
		t.Helper()
		row, cv := claim(t, rows, id, EnrichmentClaimed)
		if _, err := rows.Finish(ctx, row, cv, EnrichmentTerminal{Progress: -1, Message: "lane: capped", Cause: EnrichmentLaneFailed,
			Lane: &EnrichmentLane{Cause: LaneCapped, CapUsed: capUsed}}); err != nil {
			t.Fatal(err)
		}
	}
	cappedAt(3)
	if again, err := rows.Create(ctx, "doc-1", "task-1", EnrichmentVerdict{Generation: "gen-1", ExpectedVersion: v.ExpectedVersion,
		VLMModel: v.VLMModel}); err != nil || again != id {
		t.Fatalf("create %q, %v", again, err)
	}
	if row, _ := enrichmentRow(t, db, id); row.Progress != -1 || len(publisher.messages) != 1 {
		t.Fatalf("after (a): progress %v, messages %d; want the capped row untouched", row.Progress, len(publisher.messages))
	}
	if got, err := rows.SweepRow(ctx, publisher, id, EnrichmentSweep{Cap: 4}); err != nil || got != EnrichmentRequeued || len(publisher.messages) != 2 {
		t.Fatalf("raise to 4: %q, %v, messages %d", got, err, len(publisher.messages))
	}
	cappedAt(4)
	if got, err := rows.SweepRow(ctx, publisher, id, EnrichmentSweep{Cap: 4}); err != nil || got != EnrichmentLeft || len(publisher.messages) != 2 {
		t.Fatalf("(d) at 4: %q, %v, messages %d; want left", got, err, len(publisher.messages))
	}
}

// TestEnrichmentSupersedeEndsTheGenerationsFailedRows pins F3 of review r1: a
// new expected version supersedes every unfinished row of its generation, -1
// rows included (waiting, capped), so no predecessor is revived next to the new
// row; a row already superseded keeps its message, a finished row and another
// generation's row are untouched.
func TestEnrichmentSupersedeEndsTheGenerationsFailedRows(t *testing.T) {
	ctx := context.Background()
	db := sweepDB(t, common.COMPLETED)
	sweepRow(t, db, "capped", -1, 0, EnrichmentVerdict{ExpectedVersion: "7.vlm1.a", Published: true, Cause: EnrichmentLaneFailed,
		Lane: &EnrichmentLane{Cause: LaneCapped, CapUsed: 0}})
	sweepRow(t, db, "waiting", -1, 1, EnrichmentVerdict{ExpectedVersion: "7.vlm1.b", Published: true, Cause: EnrichmentWaiting,
		Wait: &EnrichmentWait{Class: WaitUnavailable, Resource: "store"}})
	sweepRow(t, db, "superseded", -1, 0, EnrichmentVerdict{ExpectedVersion: "7.vlm1.c", Published: true, Cause: EnrichmentSuperseded})
	sweepRow(t, db, "done", 1, 0, EnrichmentVerdict{ExpectedVersion: "7.vlm1.d", Published: true})
	rows := EnrichmentRows{DB: db}
	id, err := rows.Create(ctx, "doc-1", "task-1", EnrichmentVerdict{Generation: "gen-1", ExpectedVersion: "7.vlm2.e"})
	if err != nil {
		t.Fatal(err)
	}
	for _, old := range []string{"capped", "waiting"} {
		if row, v := enrichmentRow(t, db, old); row.Progress != -1 || v.Cause != EnrichmentSuperseded || v.Lane != nil || v.Wait != nil {
			t.Fatalf("%s: %v %+v; want -1 superseded", old, row.Progress, v)
		}
	}
	if row, _ := enrichmentRow(t, db, "superseded"); *row.ProgressMsg != "earlier" {
		t.Fatalf("superseded row rewritten: %q", *row.ProgressMsg)
	}
	if row, _ := enrichmentRow(t, db, "done"); row.Progress != 1 {
		t.Fatalf("done row %v", row.Progress)
	}
	if ids := candidateIDs(t, rows, 3, nil); fmt.Sprint(ids) != fmt.Sprint([]string{id}) {
		t.Fatalf("candidates %v; want the new row only", ids)
	}
}
