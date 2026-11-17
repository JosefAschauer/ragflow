package forkrun

import (
	"context"
	"fmt"
	"strings"
	"testing"
	"time"

	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkindex"
)

// atTime sets the enrichment clock for the test.
func atTime(t *testing.T, now *time.Time) {
	t.Helper()
	previous := enrichmentNow
	enrichmentNow = func() time.Time { return *now }
	t.Cleanup(func() { enrichmentNow = previous })
}

// addDoc adds a parsed document on gen-1 with its ingestion task.
func addDoc(t *testing.T, db *gorm.DB, docID string) {
	t.Helper()
	generation := "gen-1"
	if err := db.Create(&entity.Document{ID: docID, KbID: "kb1", ParserID: "naive", Type: "pdf", ParserConfig: entity.JSONMap{}, Progress: 1}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.IngestionTask{ID: "task-" + docID, DocumentID: docID, DatasetID: "kb1", Status: common.COMPLETED,
		PipelineLogID: &generation}).Error; err != nil {
		t.Fatal(err)
	}
}

// queuedRow writes a published queued row of docID.
func queuedRow(t *testing.T, db *gorm.DB, docID, id string, v EnrichmentVerdict) {
	t.Helper()
	v.Generation, v.ExpectedVersion, v.Published = "gen-1", "7", true
	if err := db.Create(enrichmentRowOf(docID, id, 0, v)).Error; err != nil {
		t.Fatal(err)
	}
}

// waitingRow writes a waiting row of docID on key, entered at since (unix ms),
// due at lastEnd + failed.
func waitingRow(t *testing.T, db *gorm.DB, docID, id, key string, since, lastEnd int64, failed float64) {
	t.Helper()
	v := EnrichmentVerdict{Generation: "gen-1", ExpectedVersion: "7", Published: true, Cause: EnrichmentWaiting, FailedSeconds: failed,
		Resources: BaseEnrichmentKeys().Declared(), Wait: &EnrichmentWait{Class: WaitUnavailable, Resource: key, LastEnd: lastEnd, Since: since}}
	if key != "" && !strings.Contains(fmt.Sprint(v.Resources), key) {
		v.Resources = append(v.Resources, key)
	}
	if err := db.Create(enrichmentRowOf(docID, id, -1, v)).Error; err != nil {
		t.Fatal(err)
	}
}

func holdOf(t *testing.T, db *gorm.DB, key string) entity.ForkResourceHold {
	t.Helper()
	var h entity.ForkResourceHold
	if err := db.Where("resource = ?", key).Take(&h).Error; err != nil {
		t.Fatalf("hold %s: %v", key, err)
	}
	return h
}

func setHold(t *testing.T, db *gorm.DB, h entity.ForkResourceHold) {
	t.Helper()
	if err := db.Save(&h).Error; err != nil {
		t.Fatal(err)
	}
}

// testChildIdentity is the child identity the claims of these pins run under.
const testChildIdentity = "new"

// claim claims id with the base keys and checks the outcome.
func claim(t *testing.T, rows EnrichmentRows, id string, want string) (*entity.Task, EnrichmentVerdict) {
	t.Helper()
	row, v, got, err := rows.Claim(context.Background(), id, BaseEnrichmentKeys().Declared(), testChildIdentity)
	if err != nil || got != want {
		t.Fatalf("claim %s: %q, %v; want %q", id, got, err, want)
	}
	return row, v
}

func waitingOnStore(d float64) EnrichmentTerminal {
	return EnrichmentTerminal{Progress: -1, Cause: EnrichmentWaiting, Class: WaitUnavailable, Resource: "store", Duration: d, Message: "backend"}
}

// TestEnrichmentClaimCountsExecutions pins pin 22 and R2-5: a claim writes
// executions + 1 and retry_count executions - 1; a terminal row is a
// duplicate; a re-arm keeps the executions, so the next claim's fence token is
// new.
func TestEnrichmentClaimCountsExecutions(t *testing.T) {
	db := sweepDB(t, common.COMPLETED)
	rows := EnrichmentRows{DB: db}
	queuedRow(t, db, "doc-1", "row", EnrichmentVerdict{})
	row, v := claim(t, rows, "row", EnrichmentClaimed)
	if v.Executions != 1 || row.RetryCount != 0 || row.Progress != claimedProgress || row.BeginAt == nil {
		t.Fatalf("first claim: executions %d, retry %d, row %+v", v.Executions, row.RetryCount, row)
	}
	if stored, sv := enrichmentRow(t, db, "row"); sv.Executions != 1 || stored.RetryCount != 0 {
		t.Fatalf("stored executions %d retry %d", sv.Executions, stored.RetryCount)
	}
	if applied, err := rows.Finish(context.Background(), row, v, EnrichmentTerminal{Progress: 1, Message: "done"}); err != nil || !applied {
		t.Fatalf("finish %v %v", applied, err)
	}
	claim(t, rows, "row", EnrichmentDuplicate)
	// A marker re-arm of the done row (a new verdict without executions) keeps
	// the row's executions and writes their fence token.
	id := "row"
	if err := rearmRow(db, "doc-1", &id, EnrichmentVerdict{Generation: "gen-1", ExpectedVersion: "7", Published: true}); err != nil || id != "row" {
		t.Fatalf("re-arm %q, %v", id, err)
	}
	if stored, rv := enrichmentRow(t, db, "row"); rv.Executions != 1 || stored.RetryCount != 0 || stored.Progress != 0 {
		t.Fatalf("re-armed executions %d retry %d progress %v; want 1 kept", rv.Executions, stored.RetryCount, stored.Progress)
	}
	row2, v2 := claim(t, rows, "row", EnrichmentClaimed)
	if v2.Executions != 2 || row2.RetryCount != 1 {
		t.Fatalf("second claim executions %d retry %d; want 2, 1", v2.Executions, row2.RetryCount)
	}
}

// TestEnrichmentClaimOfAnInterruptedRow pins pin 23: a 0.01 row at its claim
// left no terminal write; it waits, interrupted, at the cost of the time since
// its begin_at, without an execution, and the delivery is acked.
func TestEnrichmentClaimOfAnInterruptedRow(t *testing.T) {
	db := sweepDB(t, common.COMPLETED)
	rows := EnrichmentRows{DB: db}
	queuedRow(t, db, "doc-1", "row", EnrichmentVerdict{})
	now := time.Unix(10_000, 0)
	atTime(t, &now)
	claim(t, rows, "row", EnrichmentClaimed)
	now = now.Add(100 * time.Second)
	_, v := claim(t, rows, "row", EnrichmentInterrupted)
	row, stored := enrichmentRow(t, db, "row")
	if row.Progress != -1 || stored.Cause != EnrichmentWaiting || stored.Wait == nil || stored.Wait.Class != WaitInterrupted ||
		stored.FailedSeconds != 100 || stored.Executions != 1 || v.Executions != 1 {
		t.Fatalf("row %v verdict %+v wait %+v", row.Progress, stored, stored.Wait)
	}
}

// TestEnrichmentClaimReconciles pins pin 24's claim half: a document that
// carries the row's expected version makes the row done without a run.
func TestEnrichmentClaimReconciles(t *testing.T) {
	db := sweepDB(t, common.COMPLETED)
	if err := db.Model(&entity.Document{}).Where("id = ?", "doc-1").Update("artifact_enrichment_version", "7").Error; err != nil {
		t.Fatal(err)
	}
	queuedRow(t, db, "doc-1", "row", EnrichmentVerdict{})
	claim(t, EnrichmentRows{DB: db}, "row", EnrichmentReconciled)
	if row, v := enrichmentRow(t, db, "row"); row.Progress != 1 || v.Executions != 0 {
		t.Fatalf("row %v executions %d; want done, no execution", row.Progress, v.Executions)
	}
}

// TestEnrichmentClaimGate pins pin 25: a row declaring a resource with an
// open hold whose trial is another row waits on it without an execution, for
// each of the six resource kinds; the trial itself and a closed hold claim.
func TestEnrichmentClaimGate(t *testing.T) {
	keys := EnrichmentKeys{forkindex.ResourceEmbedding: "rt:8000", forkindex.ResourceVision: "vis:8001", forkindex.ResourceVLM: "vlm:443",
		forkindex.ResourceStore: "store", forkindex.ResourceObjects: "objects", forkindex.ResourceMemory: "memory"}
	for _, key := range keys.Declared() {
		t.Run(key, func(t *testing.T) {
			db := sweepDB(t, common.COMPLETED)
			rows := EnrichmentRows{DB: db}
			queuedRow(t, db, "doc-1", "row", EnrichmentVerdict{})
			setHold(t, db, entity.ForkResourceHold{Resource: key, Open: true, TrialRow: "other"})
			_, v, got, err := rows.Claim(context.Background(), "row", keys.Declared(), testChildIdentity)
			if err != nil || got != EnrichmentGated {
				t.Fatalf("claim %q, %v; want gated", got, err)
			}
			row, stored := enrichmentRow(t, db, "row")
			if row.Progress != -1 || stored.Wait == nil || stored.Wait.Resource != key || stored.Executions != 0 || v.Wait.Resource != key {
				t.Fatalf("gated row %v %+v %+v", row.Progress, stored, stored.Wait)
			}
		})
	}
	t.Run("the trial and a closed hold claim", func(t *testing.T) {
		db := sweepDB(t, common.COMPLETED)
		rows := EnrichmentRows{DB: db}
		queuedRow(t, db, "doc-1", "row", EnrichmentVerdict{})
		setHold(t, db, entity.ForkResourceHold{Resource: "store", Open: true, TrialRow: "row"})
		setHold(t, db, entity.ForkResourceHold{Resource: "memory", SuspectDoc: "doc-9"})
		claim(t, rows, "row", EnrichmentClaimed)
	})
}

// TestEnrichmentFinishFence pins pin 26 and R2-5: a handler whose claim was
// replaced (the row was re-claimed with a new fence token) writes nothing,
// neither the row nor any record, and is told so.
func TestEnrichmentFinishFence(t *testing.T) {
	db := sweepDB(t, common.COMPLETED)
	rows := EnrichmentRows{DB: db}
	queuedRow(t, db, "doc-1", "row", EnrichmentVerdict{})
	staleRow, staleV := claim(t, rows, "row", EnrichmentClaimed)
	// The row went back to queued under it (a sweep, a hand-back) and was claimed again.
	if err := db.Model(&entity.Task{}).Where("id = ?", "row").Update("progress", 0).Error; err != nil {
		t.Fatal(err)
	}
	liveRow, liveV := claim(t, rows, "row", EnrichmentClaimed)
	applied, err := rows.Finish(context.Background(), staleRow, staleV, waitingOnStore(50))
	if err != nil || applied {
		t.Fatalf("stale finish applied %v, %v; want false", applied, err)
	}
	if row, v := enrichmentRow(t, db, "row"); row.Progress != claimedProgress || v.Executions != 2 {
		t.Fatalf("row %v executions %d; want the live claim untouched", row.Progress, v.Executions)
	}
	if h := holdOf(t, db, "store"); h.SuspectDoc != "" || h.FailedSeconds != 0 {
		t.Fatalf("record %+v written by the stale handler", h)
	}
	if applied, err := rows.Finish(context.Background(), liveRow, liveV, waitingOnStore(50)); err != nil || !applied {
		t.Fatalf("live finish %v, %v", applied, err)
	}
}

// TestEnrichmentFinishOpensAHoldOnTheSecondDocument pins pin 27 (rule 1, F6):
// one document failing on a resource stays its suspect however often; a second
// document opens the hold with both costs.
func TestEnrichmentFinishOpensAHoldOnTheSecondDocument(t *testing.T) {
	db := sweepDB(t, common.COMPLETED)
	addDoc(t, db, "doc-2")
	rows := EnrichmentRows{DB: db}
	now := time.Unix(10_000, 0)
	atTime(t, &now)
	fail := func(docID, id string, d float64) {
		t.Helper()
		queuedRow(t, db, docID, id, EnrichmentVerdict{})
		row, v := claim(t, rows, id, EnrichmentClaimed)
		if applied, err := rows.Finish(context.Background(), row, v, waitingOnStore(d)); err != nil || !applied {
			t.Fatalf("finish %s: %v %v", id, applied, err)
		}
	}
	fail("doc-1", "a", 30)
	if h := holdOf(t, db, "store"); h.Open || h.SuspectDoc != "doc-1" || h.FailedSeconds != 30 {
		t.Fatalf("first failure: %+v; want doc-1 the suspect", h)
	}
	fail("doc-1", "b", 20)
	if h := holdOf(t, db, "store"); h.Open || h.SuspectDoc != "doc-1" || h.FailedSeconds != 50 {
		t.Fatalf("same document again: %+v; want the suspect only", h)
	}
	now = now.Add(time.Minute)
	fail("doc-2", "c", 40)
	if h := holdOf(t, db, "store"); !h.Open || h.FailedSeconds != 90 || h.LastEnd != now.UnixMilli() || h.Since != now.UnixMilli() {
		t.Fatalf("second document: %+v; want open with both costs", h)
	}
	if _, v := enrichmentRow(t, db, "c"); v.FailedSeconds != 40 || v.Wait.Resource != "store" {
		t.Fatalf("row c %+v", v)
	}
}

// TestEnrichmentFinishEvidence pins pin 29, R2-2 and R2-3: an answer after the
// episode began clears a suspect, one before it does not; an open hold closes
// only on its trial's answer beyond the bind (a bind-only answer or another
// row's answer leaves it open); a child that exited without an OOM kill proves
// memory.
func TestEnrichmentFinishEvidence(t *testing.T) {
	t0 := time.Unix(10_000, 0)
	finishWith := func(t *testing.T, db *gorm.DB, id string, evidence map[string]forkindex.ResourceCall) {
		t.Helper()
		rows := EnrichmentRows{DB: db}
		queuedRow(t, db, "doc-1", id, EnrichmentVerdict{})
		row, v := claim(t, rows, id, EnrichmentClaimed)
		if applied, err := rows.Finish(context.Background(), row, v, EnrichmentTerminal{Progress: 1, Message: "done", Evidence: evidence}); err != nil || !applied {
			t.Fatalf("finish: %v %v", applied, err)
		}
	}
	ok := func(any, work time.Time) map[string]forkindex.ResourceCall {
		return map[string]forkindex.ResourceCall{"store": {Any: any, Work: work}}
	}
	t.Run("suspect cleared by a later answer", func(t *testing.T) {
		db := sweepDB(t, common.COMPLETED)
		setHold(t, db, entity.ForkResourceHold{Resource: "store", SuspectDoc: "doc-9", FailedSeconds: 30, Since: t0.UnixMilli()})
		finishWith(t, db, "row", ok(t0.Add(time.Second), time.Time{}))
		if h := holdOf(t, db, "store"); h.SuspectDoc != "" || h.FailedSeconds != 0 {
			t.Fatalf("%+v; want the suspect cleared", h)
		}
	})
	t.Run("an answer from before the suspect's failure clears nothing (R2-2)", func(t *testing.T) {
		db := sweepDB(t, common.COMPLETED)
		setHold(t, db, entity.ForkResourceHold{Resource: "store", SuspectDoc: "doc-9", FailedSeconds: 30, Since: t0.UnixMilli()})
		finishWith(t, db, "row", ok(t0.Add(-time.Second), t0.Add(-time.Second)))
		if h := holdOf(t, db, "store"); h.SuspectDoc != "doc-9" {
			t.Fatalf("%+v; want the suspect kept", h)
		}
	})
	t.Run("the trial's work answer closes the hold", func(t *testing.T) {
		db := sweepDB(t, common.COMPLETED)
		setHold(t, db, entity.ForkResourceHold{Resource: "store", Open: true, FailedSeconds: 90, Since: t0.UnixMilli(), TrialRow: "row"})
		finishWith(t, db, "row", ok(t0.Add(time.Second), t0.Add(time.Second)))
		if h := holdOf(t, db, "store"); h.Open || h.FailedSeconds != 0 || h.TrialRow != "" {
			t.Fatalf("%+v; want closed", h)
		}
	})
	t.Run("an older answer of a long run keeps a newer hold (R2-2)", func(t *testing.T) {
		db := sweepDB(t, common.COMPLETED)
		setHold(t, db, entity.ForkResourceHold{Resource: "store", Open: true, FailedSeconds: 90, Since: t0.UnixMilli(), TrialRow: "row"})
		finishWith(t, db, "row", ok(t0.Add(-time.Hour), t0.Add(-time.Hour)))
		if h := holdOf(t, db, "store"); !h.Open || h.FailedSeconds != 90 {
			t.Fatalf("%+v; want still open", h)
		}
	})
	t.Run("a bind-only answer keeps the hold (R2-3)", func(t *testing.T) {
		db := sweepDB(t, common.COMPLETED)
		setHold(t, db, entity.ForkResourceHold{Resource: "store", Open: true, FailedSeconds: 90, Since: t0.UnixMilli(), TrialRow: "row"})
		finishWith(t, db, "row", ok(t0.Add(time.Second), time.Time{}))
		if h := holdOf(t, db, "store"); !h.Open || h.TrialRow != "" {
			t.Fatalf("%+v; want open with the slot freed", h)
		}
	})
	t.Run("another row's answer keeps the hold (R2-3)", func(t *testing.T) {
		// A row claimed before the hold opened finishes while another row is the trial.
		db := sweepDB(t, common.COMPLETED)
		rows := EnrichmentRows{DB: db}
		queuedRow(t, db, "doc-1", "row", EnrichmentVerdict{})
		row, v := claim(t, rows, "row", EnrichmentClaimed)
		setHold(t, db, entity.ForkResourceHold{Resource: "store", Open: true, FailedSeconds: 90, Since: t0.UnixMilli(), TrialRow: "trial"})
		if applied, err := rows.Finish(context.Background(), row, v, EnrichmentTerminal{Progress: 1, Message: "done",
			Evidence: ok(t0.Add(time.Second), t0.Add(time.Second))}); err != nil || !applied {
			t.Fatalf("finish %v %v", applied, err)
		}
		if h := holdOf(t, db, "store"); !h.Open || h.TrialRow != "trial" {
			t.Fatalf("%+v; want open, the trial kept", h)
		}
	})
	t.Run("an exit without an OOM kill proves memory", func(t *testing.T) {
		db := sweepDB(t, common.COMPLETED)
		setHold(t, db, entity.ForkResourceHold{Resource: "memory", Open: true, FailedSeconds: 90, Since: t0.UnixMilli(), TrialRow: "row"})
		finishWith(t, db, "row", map[string]forkindex.ResourceCall{"memory": {Any: t0.Add(time.Second), Work: t0.Add(time.Second)}})
		if h := holdOf(t, db, "memory"); h.Open {
			t.Fatalf("%+v; want closed", h)
		}
	})
}

// TestEnrichmentFinishTrialWithoutACall pins pin 30 (rule 5): a trial that
// proves nothing of the resource frees the slot and adds no cost; the hold
// stays open.
func TestEnrichmentFinishTrialWithoutACall(t *testing.T) {
	db := sweepDB(t, common.COMPLETED)
	rows := EnrichmentRows{DB: db}
	setHold(t, db, entity.ForkResourceHold{Resource: "store", Open: true, FailedSeconds: 90, LastEnd: 5, Since: 5, TrialRow: "row"})
	queuedRow(t, db, "doc-1", "row", EnrichmentVerdict{})
	row, v := claim(t, rows, "row", EnrichmentClaimed)
	if applied, err := rows.Finish(context.Background(), row, v, EnrichmentTerminal{Progress: -1, Cause: EnrichmentFailed, Code: "x",
		Message: "failed"}); err != nil || !applied {
		t.Fatalf("finish %v %v", applied, err)
	}
	if h := holdOf(t, db, "store"); !h.Open || h.TrialRow != "" || h.FailedSeconds != 90 {
		t.Fatalf("%+v; want open, slot freed, no cost", h)
	}
}

// TestEnrichmentFinishRequeuesASettingsChange pins pin 21: a run fenced by a
// settings change is queued unpublished with the live generation and no cost;
// the sweep's unpublished kind publishes it.
func TestEnrichmentFinishRequeuesASettingsChange(t *testing.T) {
	db := sweepDB(t, common.COMPLETED)
	rows := EnrichmentRows{DB: db}
	queuedRow(t, db, "doc-1", "row", EnrichmentVerdict{SettingsGeneration: 3})
	row, v := claim(t, rows, "row", EnrichmentClaimed)
	if applied, err := rows.Finish(context.Background(), row, v, EnrichmentTerminal{Requeue: true, Duration: 60, Message: "re-queued"}); err != nil || !applied {
		t.Fatalf("finish %v %v", applied, err)
	}
	stored, sv := enrichmentRow(t, db, "row")
	if stored.Progress != 0 || sv.Published || sv.SettingsGeneration != 5 || sv.FailedSeconds != 0 {
		t.Fatalf("row %v verdict %+v; want queued unpublished on generation 5, no cost", stored.Progress, sv)
	}
	publisher := &recordingPublisher{}
	if got, err := rows.SweepRow(context.Background(), publisher, "row", EnrichmentSweep{}); err != nil || got != EnrichmentPublished ||
		len(publisher.messages) != 1 {
		t.Fatalf("sweep %q, %v, messages %d; want published", got, err, len(publisher.messages))
	}
}

// TestEnrichmentFinishWritesTheFailure pins the failed verdict: the code and
// the identity it failed under, each identity once.
func TestEnrichmentFinishWritesTheFailure(t *testing.T) {
	db := sweepDB(t, common.COMPLETED)
	rows := EnrichmentRows{DB: db}
	queuedRow(t, db, "doc-1", "row", EnrichmentVerdict{Tried: []string{"child:aa"}})
	row, v := claim(t, rows, "row", EnrichmentClaimed)
	if _, err := rows.Finish(context.Background(), row, v, EnrichmentTerminal{Progress: -1, Cause: EnrichmentFailed, Code: "runtime_failure:X:y",
		Identity: "child:bb", Message: "failed"}); err != nil {
		t.Fatal(err)
	}
	if _, sv := enrichmentRow(t, db, "row"); sv.Code != "runtime_failure:X:y" || fmt.Sprint(sv.Tried) != "[child:aa child:bb]" {
		t.Fatalf("verdict %+v", sv)
	}
}

// TestEnrichmentHandBack pins pin 47's unit half: the hand-back writes the row
// back to queued under the fence, and a replaced claim is not handed back.
func TestEnrichmentHandBack(t *testing.T) {
	db := sweepDB(t, common.COMPLETED)
	rows := EnrichmentRows{DB: db}
	queuedRow(t, db, "doc-1", "row", EnrichmentVerdict{})
	_, v := claim(t, rows, "row", EnrichmentClaimed)
	if applied, err := rows.HandBack(context.Background(), "row", v); err != nil || !applied {
		t.Fatalf("hand-back %v %v", applied, err)
	}
	if row, sv := enrichmentRow(t, db, "row"); row.Progress != 0 || !sv.Published {
		t.Fatalf("row %v %+v; want queued, published", row.Progress, sv)
	}
	claim(t, rows, "row", EnrichmentClaimed)
	if applied, err := rows.HandBack(context.Background(), "row", v); err != nil || applied {
		t.Fatalf("stale hand-back %v %v; want nothing", applied, err)
	}
}

// TestEnrichmentVerdictEncoding pins pin 45: the compact field order the sweep
// kinds' LIKE patterns read.
func TestEnrichmentVerdictEncoding(t *testing.T) {
	waiting, _ := encodeVerdict(EnrichmentVerdict{Generation: "g", ExpectedVersion: "7", Cause: EnrichmentWaiting,
		Wait: &EnrichmentWait{Class: WaitUnavailable, Resource: "store"}})
	capped, _ := encodeVerdict(EnrichmentVerdict{Generation: "g", ExpectedVersion: "7", Cause: EnrichmentLaneFailed,
		Lane: &EnrichmentLane{Cause: LaneCapped, CapUsed: 2}})
	unpublished, _ := encodeVerdict(EnrichmentVerdict{Generation: "g", ExpectedVersion: "7"})
	for text, pattern := range map[string]string{waiting: sweepKinds[1].pattern, capped: sweepKinds[2].pattern, unpublished: sweepKinds[0].pattern} {
		if !strings.Contains(text, strings.Trim(pattern, "%")) {
			t.Errorf("%s does not match %s", text, pattern)
		}
	}
}
