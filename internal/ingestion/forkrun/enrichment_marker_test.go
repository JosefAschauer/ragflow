package forkrun

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"reflect"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/visioncanonical"

	"gorm.io/gorm"
)

// Pins of the S6 marker (s6_backfill_marker_design.md §5): the carrier, the
// pass's outcome table, the revision guard, the cursor and the Create re-arm.

var markerOn = visioncanonical.PlanEnrichment{Enabled: true, ExpectedVersion: "7.vlm1.0123456789", VLMModel: "62812a38b00c11f1b27127838a5dd4f4"}

func markDue(t *testing.T, db *gorm.DB, docIDs ...string) {
	t.Helper()
	if err := MarkEnrichmentDue(context.Background(), db, docIDs); err != nil {
		t.Fatal(err)
	}
}

// markerOf returns the document's marker row, nil when there is none.
func markerOf(t *testing.T, db *gorm.DB, docID string) *entity.Task {
	t.Helper()
	var rows []entity.Task
	if err := db.Where("doc_id = ? AND task_type = ?", docID, EnrichmentBackfillTaskType).Find(&rows).Error; err != nil {
		t.Fatal(err)
	}
	if len(rows) > 1 {
		t.Fatalf("document %s has %d markers", docID, len(rows))
	}
	if len(rows) == 0 {
		return nil
	}
	return &rows[0]
}

// dueMarker reads the document's marker as the pass reads it.
func dueMarker(t *testing.T, db *gorm.DB, docID string) EnrichmentMarker {
	t.Helper()
	row := markerOf(t, db, docID)
	if row == nil {
		t.Fatalf("document %s has no marker", docID)
	}
	return EnrichmentMarker{ID: row.ID, DocID: row.DocID, Revision: *row.ChunkIDs}
}

func enrichmentRowCount(t *testing.T, db *gorm.DB) int64 {
	t.Helper()
	var n int64
	if err := db.Model(&entity.Task{}).Where("task_type = ?", EnrichmentTaskType).Count(&n).Error; err != nil {
		t.Fatal(err)
	}
	return n
}

// TestEnrichmentMarkerUpsertKeepsOneMarker pins the carrier (§1) and M3's
// forkrun half: the marker's shape, and a second write of the same document
// is the same row with a new revision, its attempts' cost reset (unit 4 pin
// 42) and an update time set by the conflict path.
func TestEnrichmentMarkerUpsertKeepsOneMarker(t *testing.T) {
	db := sweepDB(t, common.COMPLETED)
	markDue(t, db, "doc-1")
	first := markerOf(t, db, "doc-1")
	var rev markerRevision
	if first == nil || first.ID != enrichmentMarkerID("doc-1") || first.FromPage != EnrichmentPage || first.ToPage != EnrichmentPage ||
		first.Progress != 0 || first.RetryCount != 0 || json.Unmarshal([]byte(*first.ChunkIDs), &rev) != nil || rev.Revision == "" ||
		first.UpdateTime == nil || first.UpdateDate == nil {
		t.Fatalf("marker %+v; want the carrier", first)
	}
	if err := db.Model(&entity.Task{}).Where("id = ?", first.ID).UpdateColumns(map[string]any{"process_duration": 90, "progress_msg": "attempt failed",
		"update_time": int64(1)}).Error; err != nil {
		t.Fatal(err)
	}
	markDue(t, db, "doc-1")
	second := markerOf(t, db, "doc-1")
	if second.ID != first.ID || *second.ChunkIDs == *first.ChunkIDs || second.ProcessDuration != 0 || *second.ProgressMsg == "attempt failed" ||
		second.UpdateTime == nil || *second.UpdateTime <= 1 {
		t.Fatalf("second write %+v; want one marker, a new revision, no cost, a fresh update time", second)
	}
}

// TestEnrichmentMarkerUpsertBatches pins W-b's statement size: more markers
// than one batch are all written, each with its own revision.
func TestEnrichmentMarkerUpsertBatches(t *testing.T) {
	db := sweepDB(t, common.COMPLETED)
	ids := make([]string, EnrichmentMarkerBatch*2+5)
	for i := range ids {
		ids[i] = fmt.Sprintf("doc-b%03d", i)
	}
	markDue(t, db, ids...)
	var revisions []string
	if err := db.Model(&entity.Task{}).Where("task_type = ?", EnrichmentBackfillTaskType).Pluck("chunk_ids", &revisions).Error; err != nil {
		t.Fatal(err)
	}
	seen := map[string]bool{}
	for _, r := range revisions {
		seen[r] = true
	}
	if len(revisions) != len(ids) || len(seen) != len(ids) {
		t.Fatalf("markers %d, distinct revisions %d; want %d each", len(revisions), len(seen), len(ids))
	}
}

// TestEnrichmentMarkerQueuesTheParsedDocument pins M6: a COMPLETED parse,
// enrichment on, stored != expected: one plan on the parse's generation, a
// new published row, the generation's older live row superseded, the marker
// deleted.
func TestEnrichmentMarkerQueuesTheParsedDocument(t *testing.T) {
	db, backfill, planner, publisher := backfillFixture(t, common.COMPLETED, markerOn)
	sweepRow(t, db, "older", 0, 0, EnrichmentVerdict{Published: true})
	markDue(t, db, "doc-1")
	got, err := backfill.ResolveMarker(context.Background(), dueMarker(t, db, "doc-1"))
	if err != nil || got != MarkerQueued || len(planner.calls) != 1 || planner.calls[0].Scope.Generation != "gen-1" {
		t.Fatalf("outcome %q, %v, plans %d", got, err, len(planner.calls))
	}
	if markerOf(t, db, "doc-1") != nil {
		t.Fatal("marker kept after the row was queued")
	}
	var rows []entity.Task
	db.Where("task_type = ? AND id <> ?", EnrichmentTaskType, "older").Find(&rows)
	if len(rows) != 1 {
		t.Fatalf("new rows %d", len(rows))
	}
	row, v := enrichmentRow(t, db, rows[0].ID)
	want := EnrichmentVerdict{Generation: "gen-1", SettingsGeneration: 5, ExpectedVersion: markerOn.ExpectedVersion, VLMModel: markerOn.VLMModel, Published: true,
		MarkerRevision: v.MarkerRevision}
	if v.MarkerRevision == "" || row.Progress != 0 || !reflect.DeepEqual(v, want) || len(publisher.messages) != 1 || publisher.messages[0].TaskID != row.ID {
		t.Fatalf("row %v %+v messages %v; want %+v published", row.Progress, v, publisher.messages, want)
	}
	if older, v := enrichmentRow(t, db, "older"); older.Progress != -1 || v.Cause != EnrichmentSuperseded {
		t.Fatalf("older row %v %q; want superseded", older.Progress, v.Cause)
	}
}

// TestEnrichmentMarkerWaitsForTheParse pins M7: a marker of a document whose
// ingestion task is in a non-terminal status is not selected; one whose task
// turned non-terminal after the read is left by the lease re-read; neither is
// planned or counted.
func TestEnrichmentMarkerWaitsForTheParse(t *testing.T) {
	for _, status := range common.ActiveTaskStatuses {
		t.Run(status, func(t *testing.T) {
			db, backfill, planner, _ := backfillFixture(t, status, markerOn)
			markDue(t, db, "doc-1")
			if markers, _, err := backfill.Rows.DueMarkers(context.Background(), ""); err != nil || len(markers) != 0 {
				t.Fatalf("due markers %v, %v; want none while the parse is %s", markers, err, status)
			}
			if err := db.Model(&entity.IngestionTask{}).Where("id = ?", "task-1").Update("status", common.COMPLETED).Error; err != nil {
				t.Fatal(err)
			}
			markers, _, err := backfill.Rows.DueMarkers(context.Background(), "")
			if err != nil || len(markers) != 1 {
				t.Fatalf("due markers %v, %v; want the marker once COMPLETED", markers, err)
			}
			if err := db.Model(&entity.IngestionTask{}).Where("id = ?", "task-1").Update("status", status).Error; err != nil {
				t.Fatal(err)
			}
			got, err := backfill.ResolveMarker(context.Background(), markers[0])
			after := markerOf(t, db, "doc-1")
			if err != nil || got != MarkerLeft || len(planner.calls) != 0 || after == nil || after.RetryCount != 0 || *after.ChunkIDs != markers[0].Revision {
				t.Fatalf("outcome %q, %v, plans %d, marker %+v; want left untouched", got, err, len(planner.calls), after)
			}
		})
	}
}

// TestEnrichmentMarkerLeavesAHeldLease pins M8: a held run lease leaves the
// marker untouched and plans nothing.
func TestEnrichmentMarkerLeavesAHeldLease(t *testing.T) {
	db, backfill, planner, _ := backfillFixture(t, common.COMPLETED, markerOn)
	var released []string
	RunLocks = func(docID, _ string) (Lock, error) {
		return guardLock{free: false, released: &released, doc: docID}, nil
	}
	markDue(t, db, "doc-1")
	m := dueMarker(t, db, "doc-1")
	got, err := backfill.ResolveMarker(context.Background(), m)
	after := markerOf(t, db, "doc-1")
	if err != nil || got != MarkerLeft || len(planner.calls) != 0 || after == nil || after.RetryCount != 0 || *after.ChunkIDs != m.Revision {
		t.Fatalf("outcome %q, %v, plans %d, marker %+v", got, err, len(planner.calls), after)
	}
}

// TestEnrichmentMarkerClearsWhenNothingWasParsed pins M9 and M22: FAILED,
// STOPPED, no ingestion task, a COMPLETED parse without a generation, and a
// deleted document clear the marker without a plan or a row.
func TestEnrichmentMarkerClearsWhenNothingWasParsed(t *testing.T) {
	cases := map[string]func(*testing.T, *gorm.DB){
		"failed":  func(t *testing.T, db *gorm.DB) { setTaskStatus(t, db, common.FAILED) },
		"stopped": func(t *testing.T, db *gorm.DB) { setTaskStatus(t, db, common.STOPPED) },
		"no task": func(t *testing.T, db *gorm.DB) {
			if err := db.Where("id = ?", "task-1").Delete(&entity.IngestionTask{}).Error; err != nil {
				t.Fatal(err)
			}
		},
		"empty generation": func(t *testing.T, db *gorm.DB) {
			if err := db.Model(&entity.IngestionTask{}).Where("id = ?", "task-1").Update("pipeline_log_id", "").Error; err != nil {
				t.Fatal(err)
			}
		},
		"document deleted": func(t *testing.T, db *gorm.DB) {
			if err := db.Where("id = ?", "doc-1").Delete(&entity.Document{}).Error; err != nil {
				t.Fatal(err)
			}
		},
	}
	for name, shape := range cases {
		t.Run(name, func(t *testing.T) {
			db, backfill, planner, publisher := backfillFixture(t, common.COMPLETED, markerOn)
			markDue(t, db, "doc-1")
			shape(t, db)
			markers, _, err := backfill.Rows.DueMarkers(context.Background(), "")
			if err != nil || len(markers) != 1 {
				t.Fatalf("due markers %v, %v; want the marker selected", markers, err)
			}
			got, err := backfill.ResolveMarker(context.Background(), markers[0])
			if err != nil || got != MarkerCleared || markerOf(t, db, "doc-1") != nil || len(planner.calls) != 0 ||
				enrichmentRowCount(t, db) != 0 || len(publisher.messages) != 0 {
				t.Fatalf("outcome %q, %v, plans %d; want cleared without a plan or a row", got, err, len(planner.calls))
			}
		})
	}
}

func setTaskStatus(t *testing.T, db *gorm.DB, status string) {
	t.Helper()
	if err := db.Model(&entity.IngestionTask{}).Where("id = ?", "task-1").Update("status", status).Error; err != nil {
		t.Fatal(err)
	}
}

// TestEnrichmentMarkerClearsADisabledOrCurrentDocument pins M10 and M11: the
// plan says enrichment is off, or the stored version is the expected one: the
// marker is deleted after one plan and no row is created.
func TestEnrichmentMarkerClearsADisabledOrCurrentDocument(t *testing.T) {
	t.Run("disabled", func(t *testing.T) {
		db, backfill, planner, publisher := backfillFixture(t, common.COMPLETED, visioncanonical.PlanEnrichment{ExpectedVersion: "7"})
		markDue(t, db, "doc-1")
		got, err := backfill.ResolveMarker(context.Background(), dueMarker(t, db, "doc-1"))
		if err != nil || got != MarkerCleared || markerOf(t, db, "doc-1") != nil || len(planner.calls) != 1 || enrichmentRowCount(t, db) != 0 ||
			len(publisher.messages) != 0 {
			t.Fatalf("outcome %q, %v", got, err)
		}
	})
	t.Run("stored equals expected", func(t *testing.T) {
		db, backfill, planner, publisher := backfillFixture(t, common.COMPLETED, markerOn)
		if err := db.Model(&entity.Document{}).Where("id = ?", "doc-1").Update("artifact_enrichment_version", markerOn.ExpectedVersion).Error; err != nil {
			t.Fatal(err)
		}
		markDue(t, db, "doc-1")
		got, err := backfill.ResolveMarker(context.Background(), dueMarker(t, db, "doc-1"))
		if err != nil || got != MarkerCleared || markerOf(t, db, "doc-1") != nil || len(planner.calls) != 1 || enrichmentRowCount(t, db) != 0 ||
			len(publisher.messages) != 0 {
			t.Fatalf("outcome %q, %v", got, err)
		}
	})
}

// TestEnrichmentMarkerRefusedPlanIsDeleted pins M12: a refused plan deletes the
// marker and reports the refusal for the warning.
func TestEnrichmentMarkerRefusedPlanIsDeleted(t *testing.T) {
	db, backfill, planner, publisher := backfillFixture(t, common.COMPLETED, markerOn)
	planner.plan.Refused = []string{"artifact_heading_prefix"}
	markDue(t, db, "doc-1")
	got, err := backfill.ResolveMarker(context.Background(), dueMarker(t, db, "doc-1"))
	if got != MarkerRefused || !errors.Is(err, ErrNotAdmitted) || markerOf(t, db, "doc-1") != nil || enrichmentRowCount(t, db) != 0 ||
		len(publisher.messages) != 0 {
		t.Fatalf("outcome %q, %v; want refused and deleted", got, err)
	}
}

// TestEnrichmentMarkerPacesTransientFailures pins pin 40 (unit 4 design §7.2,
// F11): a plan that fails three times keeps the marker (no cap), each attempt
// adds its duration to the marker's process_duration, the pass skips the
// marker until that much time passed since its last write, then the attempt
// that succeeds queues the row.
func TestEnrichmentMarkerPacesTransientFailures(t *testing.T) {
	db, backfill, planner, _ := backfillFixture(t, common.COMPLETED, markerOn)
	now := time.Now()
	atTime(t, &now)
	fail := true
	planner.during = func(context.Context) error {
		now = now.Add(10 * time.Second)
		if fail {
			return errors.New("plan process exited 1")
		}
		return nil
	}
	markDue(t, db, "doc-1")
	for attempt := 1; attempt <= 3; attempt++ {
		got, err := backfill.ResolveMarker(context.Background(), dueMarker(t, db, "doc-1"))
		m := markerOf(t, db, "doc-1")
		if got != MarkerDeferred || err == nil || m == nil || m.ProcessDuration != float64(10*attempt) {
			t.Fatalf("attempt %d: %q, %v, marker %+v; want deferred, cost %d", attempt, got, err, m, 10*attempt)
		}
	}
	m := markerOf(t, db, "doc-1")
	now = time.UnixMilli(*m.UpdateTime).Add(20 * time.Second)
	if markers, _, err := backfill.Rows.DueMarkers(context.Background(), ""); err != nil || len(markers) != 0 {
		t.Fatalf("due markers %v, %v; want the marker skipped until its yield", markers, err)
	}
	now = time.UnixMilli(*m.UpdateTime).Add(31 * time.Second)
	markers, _, err := backfill.Rows.DueMarkers(context.Background(), "")
	if err != nil || len(markers) != 1 {
		t.Fatalf("due markers %v, %v; want the marker after its yield", markers, err)
	}
	fail = false
	if got, err := backfill.ResolveMarker(context.Background(), markers[0]); got != MarkerQueued || err != nil || enrichmentRowCount(t, db) != 1 {
		t.Fatalf("after recovery: %q, %v, rows %d; want queued", got, err, enrichmentRowCount(t, db))
	}
}

// TestEnrichmentMarkerDropsOnlyARefusedConfiguration pins pin 41: a
// validation of the source and the admission's refusal drop the marker (a
// plan refusal: TestEnrichmentMarkerRefused*); a held lease and a busy
// large-source gate (TestBackfill*) leave it without cost; a failed store
// read or plan keeps it with its cost.
func TestEnrichmentMarkerDropsOnlyARefusedConfiguration(t *testing.T) {
	for name, tc := range map[string]struct {
		err  error
		want string
	}{
		"validation":  {setupError(CodeSourceSize, errors.New("size differs")), MarkerRefused},
		"admission":   {&ChildTooLarge{Kind: "plan", N: 7}, MarkerRefused},
		"store read":  {storeError("read source: %w", errors.New("minio down")), MarkerDeferred},
		"plan failed": {errors.New("plan process exited 1"), MarkerDeferred},
	} {
		t.Run(name, func(t *testing.T) {
			db, backfill, planner, _ := backfillFixture(t, common.COMPLETED, markerOn)
			planner.during = func(context.Context) error { return tc.err }
			markDue(t, db, "doc-1")
			got, err := backfill.ResolveMarker(context.Background(), dueMarker(t, db, "doc-1"))
			if got != tc.want || err == nil || (markerOf(t, db, "doc-1") == nil) != (tc.want == MarkerRefused) {
				t.Fatalf("%q, %v, marker %+v; want %q", got, err, markerOf(t, db, "doc-1"), tc.want)
			}
		})
	}
}

// TestEnrichmentMarkerWriteResetsTheCost pins pin 42: a new configuration
// write on a marker that waits for its yield gives it a new revision and
// resets its cost.
func TestEnrichmentMarkerWriteResetsTheCost(t *testing.T) {
	db, backfill, planner, _ := backfillFixture(t, common.COMPLETED, markerOn)
	planner.during = func(context.Context) error { return errors.New("plan process exited 1") }
	markDue(t, db, "doc-1")
	before := dueMarker(t, db, "doc-1")
	if got, _ := backfill.ResolveMarker(context.Background(), before); got != MarkerDeferred {
		t.Fatalf("attempt %q", got)
	}
	if err := db.Model(&entity.Task{}).Where("id = ?", before.ID).UpdateColumn("process_duration", 3600).Error; err != nil {
		t.Fatal(err)
	}
	markDue(t, db, "doc-1")
	if m := markerOf(t, db, "doc-1"); m.ProcessDuration != 0 || *m.ChunkIDs == before.Revision {
		t.Fatalf("marker %+v; want a new revision with no cost", m)
	}
}

// TestEnrichmentMarkerSnapshotOfADeletedMarker pins M13a's remainder: a pass
// reusing a snapshot of a marker deleted since is told the marker changed,
// without a plan.
func TestEnrichmentMarkerSnapshotOfADeletedMarker(t *testing.T) {
	db, backfill, planner, _ := backfillFixture(t, common.COMPLETED, markerOn)
	planner.during = func(context.Context) error { return errors.New("plan process exited 1") }
	markDue(t, db, "doc-1")
	snapshot := dueMarker(t, db, "doc-1")
	if got, _ := backfill.ResolveMarker(context.Background(), snapshot); got != MarkerDeferred {
		t.Fatalf("attempt %q", got)
	}
	if err := db.Where("id = ?", snapshot.ID).Delete(&entity.Task{}).Error; err != nil {
		t.Fatal(err)
	}
	calls := len(planner.calls)
	if got, err := backfill.ResolveMarker(context.Background(), snapshot); got != MarkerChanged || err != nil || len(planner.calls) != calls {
		t.Fatalf("deleted marker: %q, %v, plans %d; want changed without a plan", got, err, len(planner.calls)-calls)
	}
}

// TestEnrichmentMarkerKeepsAChangeDuringTheAttempt pins M15: a config change
// that lands between the pass's read and its write (the success delete, an
// attempt's +1, the refusal delete), with the refresh's update_time equal to
// the one read, keeps the marker with the new revision and retry_count 0.
func TestEnrichmentMarkerKeepsAChangeDuringTheAttempt(t *testing.T) {
	cases := map[string]struct {
		fail    error
		refused bool
	}{
		"success delete": {},
		"attempt count":  {fail: errors.New("source read failed")},
		"refusal delete": {refused: true},
	}
	for name, tc := range cases {
		t.Run(name, func(t *testing.T) {
			db, backfill, planner, _ := backfillFixture(t, common.COMPLETED, markerOn)
			if tc.refused {
				planner.plan.Refused = []string{"artifact_heading_prefix"}
			}
			markDue(t, db, "doc-1")
			read := markerOf(t, db, "doc-1")
			planner.during = func(ctx context.Context) error {
				markDue(t, db, "doc-1")
				if err := db.Model(&entity.Task{}).Where("id = ?", read.ID).UpdateColumn("update_time", *read.UpdateTime).Error; err != nil {
					t.Fatal(err)
				}
				return tc.fail
			}
			markers, _, err := backfill.Rows.DueMarkers(context.Background(), "")
			if err != nil || len(markers) != 1 {
				t.Fatalf("due markers %v, %v", markers, err)
			}
			got, _ := backfill.ResolveMarker(context.Background(), markers[0])
			after := markerOf(t, db, "doc-1")
			if got != MarkerChanged || after == nil || *after.ChunkIDs == *read.ChunkIDs || after.RetryCount != 0 || *after.UpdateTime != *read.UpdateTime {
				t.Fatalf("outcome %q, marker %+v; want the refreshed marker kept", got, after)
			}
		})
	}
}

// TestEnrichmentMarkerIsNoRowKind pins M17: a marker is never a supersede
// target, a row-sweep candidate or a document purge's row.
func TestEnrichmentMarkerIsNoRowKind(t *testing.T) {
	db := sweepDB(t, common.COMPLETED)
	markDue(t, db, "doc-1")
	m := markerOf(t, db, "doc-1")
	backdate(t, db, m.ID)
	rows := EnrichmentRows{DB: db}
	if _, err := rows.Create(context.Background(), "doc-1", "task-1", EnrichmentVerdict{Generation: "gen-1", ExpectedVersion: "7"}); err != nil {
		t.Fatal(err)
	}
	if after := markerOf(t, db, "doc-1"); after == nil || after.Progress != 0 || *after.ChunkIDs != *m.ChunkIDs {
		t.Fatalf("marker after a row create %+v; want untouched", after)
	}
	if ids := candidateIDs(t, rows, 10, nil); containsID(ids, m.ID) {
		t.Fatalf("sweep candidates %v include the marker", ids)
	}
	if err := (EnginePurger{DB: db, Engine: &purgeEngine{}, Objects: &purgeStorage{}}).PurgeDocument(context.Background(), "t1", "kb1", "doc-1"); err != nil {
		t.Fatal(err)
	}
	if markerOf(t, db, "doc-1") == nil {
		t.Fatal("the document purge deleted the marker")
	}
	if enrichmentRowCount(t, db) != 0 {
		t.Fatal("the purge kept the enrichment row")
	}
}

func containsID(ids []string, id string) bool {
	for _, v := range ids {
		if v == id {
			return true
		}
	}
	return false
}

// TestEnrichmentMarkerGoesWithTheDocument pins M16: the document delete's task
// delete (TaskDAO.DeleteByDocIDs, the doc_id IN delete every delete path runs)
// takes the marker.
func TestEnrichmentMarkerGoesWithTheDocument(t *testing.T) {
	db := sweepDB(t, common.COMPLETED)
	markDue(t, db, "doc-1", "doc-2")
	if _, err := dao.NewTaskDAO().DeleteByDocIDs(context.Background(), db, []string{"doc-1"}); err != nil {
		t.Fatal(err)
	}
	if markerOf(t, db, "doc-1") != nil || markerOf(t, db, "doc-2") == nil {
		t.Fatal("the delete did not take doc-1's marker alone")
	}
}

// TestEnrichmentMarkerCursorReachesTheEligibleMarker pins M18: a full page of
// markers the pass leaves (lease held) and as many of documents whose parse is
// running, all ahead of an eligible marker in id order: the second pass plans
// the eligible one.
func TestEnrichmentMarkerCursorReachesTheEligibleMarker(t *testing.T) {
	db, backfill, planner, _ := backfillFixture(t, common.COMPLETED, markerOn)
	eligible := enrichmentMarkerID("doc-1")
	var held, running []string
	for i := 0; len(held)+len(running) < 2*EnrichmentMarkerBatch; i++ {
		if i > 10_000_000 {
			t.Fatal("no document ids sort before doc-1's marker")
		}
		id := fmt.Sprintf("doc-x%d", i)
		if enrichmentMarkerID(id) >= eligible {
			continue
		}
		if len(held) < EnrichmentMarkerBatch {
			held = append(held, id)
			continue
		}
		running = append(running, id)
	}
	for i, id := range running {
		if err := db.Create(&entity.IngestionTask{ID: fmt.Sprintf("task-r%d", i), DocumentID: id, DatasetID: "kb1", Status: common.RUNNING}).Error; err != nil {
			t.Fatal(err)
		}
	}
	busy := map[string]bool{}
	for _, id := range held {
		busy[id] = true
	}
	var released []string
	RunLocks = func(docID, _ string) (Lock, error) {
		return guardLock{free: !busy[docID], released: &released, doc: docID}, nil
	}
	markDue(t, db, append(append(append([]string{}, held...), running...), "doc-1")...)
	cursor := ""
	for pass := 1; pass <= 2; pass++ {
		markers, next, err := backfill.Rows.DueMarkers(context.Background(), cursor)
		if err != nil {
			t.Fatal(err)
		}
		cursor = next
		for _, m := range markers {
			if _, err := backfill.ResolveMarker(context.Background(), m); err != nil {
				t.Fatal(err)
			}
		}
		if pass == 1 && len(planner.calls) != 0 {
			t.Fatalf("pass 1 planned %d", len(planner.calls))
		}
	}
	if len(planner.calls) != 1 || markerOf(t, db, "doc-1") != nil {
		t.Fatalf("plans after two passes %d; want the eligible marker planned and cleared", len(planner.calls))
	}
}

// rearmFixture creates the generation's A row ("7") and B row ("8") and lets
// shape set their states; the document carries version stored.
func rearmFixture(t *testing.T, stored string, shape func(db *gorm.DB, a, b string)) (*gorm.DB, EnrichmentRows, string, string) {
	t.Helper()
	db := sweepDB(t, common.COMPLETED)
	rows := EnrichmentRows{DB: db}
	a, err := rows.Create(context.Background(), "doc-1", "task-1", EnrichmentVerdict{Generation: "gen-1", ExpectedVersion: "7"})
	if err != nil {
		t.Fatal(err)
	}
	b, err := rows.Create(context.Background(), "doc-1", "task-1", EnrichmentVerdict{Generation: "gen-1", ExpectedVersion: "8"})
	if err != nil {
		t.Fatal(err)
	}
	shape(db, a, b)
	if stored != "" {
		if err := db.Model(&entity.Document{}).Where("id = ?", "doc-1").Update("artifact_enrichment_version", stored).Error; err != nil {
			t.Fatal(err)
		}
	}
	return db, rows, a, b
}

func setRow(t *testing.T, db *gorm.DB, id string, progress float64, retries int64, published bool, cause string, lane *EnrichmentLane) {
	t.Helper()
	row, v := enrichmentRow(t, db, id)
	v.Published, v.Cause, v.Lane = published, cause, lane
	data, _ := json.Marshal(v)
	if err := db.Model(&entity.Task{}).Where("id = ?", row.ID).Updates(map[string]any{"progress": progress, "retry_count": retries,
		"chunk_ids": string(data), "progress_msg": "kept"}).Error; err != nil {
		t.Fatal(err)
	}
}

// TestEnrichmentRearmCompletedRow pins M19: A→B→A with A and B both done: the
// marker pass's create re-arms A (0, unpublished, retry 0, "re-armed"); B
// stays 1.
func TestEnrichmentRearmCompletedRow(t *testing.T) {
	db, rows, a, b := rearmFixture(t, "8", func(db *gorm.DB, a, b string) {
		setRow(t, db, a, 1, 2, true, "", nil)
		setRow(t, db, b, 1, 0, true, "", nil)
	})
	got, err := rows.Create(context.Background(), "doc-1", "task-1", EnrichmentVerdict{Generation: "gen-1", SettingsGeneration: 6, ExpectedVersion: "7"},
		RearmSupersededOrDone)
	if err != nil || got != a {
		t.Fatalf("create %q, %v; want the A row", got, err)
	}
	row, v := enrichmentRow(t, db, a)
	if row.Progress != 0 || row.RetryCount != 0 || v.Published || v.Cause != "" || v.SettingsGeneration != 6 || *row.ProgressMsg == "kept" {
		t.Fatalf("A row %v retry %d %q verdict %+v; want re-armed", row.Progress, row.RetryCount, *row.ProgressMsg, v)
	}
	if rowB, _ := enrichmentRow(t, db, b); rowB.Progress != 1 {
		t.Fatalf("B row %v; want it left done", rowB.Progress)
	}
}

// TestEnrichmentRearmSupersededRow pins M20: A→B→A with A superseded by a live
// B: A is re-armed, B superseded.
func TestEnrichmentRearmSupersededRow(t *testing.T) {
	db, rows, a, b := rearmFixture(t, "", func(*gorm.DB, string, string) {})
	if rowA, v := enrichmentRow(t, db, a); rowA.Progress != -1 || v.Cause != EnrichmentSuperseded {
		t.Fatalf("fixture A row %v %q", rowA.Progress, v.Cause)
	}
	got, err := rows.Create(context.Background(), "doc-1", "task-1", EnrichmentVerdict{Generation: "gen-1", ExpectedVersion: "7"}, RearmSupersededOrDone)
	if err != nil || got != a {
		t.Fatalf("create %q, %v", got, err)
	}
	if rowA, v := enrichmentRow(t, db, a); rowA.Progress != 0 || v.Cause != "" || v.Published {
		t.Fatalf("A row %v %+v; want re-armed", rowA.Progress, v)
	}
	if rowB, v := enrichmentRow(t, db, b); rowB.Progress != -1 || v.Cause != EnrichmentSuperseded {
		t.Fatalf("B row %v %q; want superseded", rowB.Progress, v.Cause)
	}
}

// TestMarkerRearmsBothDecisions pins pin 38's predicate for both values of
// D2 (markerRearmsFailed; the operator ruled yes on 2026-11-17, the true path
// is live): done and superseded always; failed, refused, lane and abandoned
// rows only with it; a waiting, queued or claimed row never.
func TestMarkerRearmsBothDecisions(t *testing.T) {
	if !markerRearmsFailed {
		t.Fatal("markerRearmsFailed is false; the operator's ruling D2 is yes")
	}
	cases := []struct {
		name     string
		progress float64
		cause    string
		lane     *EnrichmentLane
		withD2   bool
		without  bool
	}{
		{"done", 1, "", nil, true, true},
		{"superseded", -1, EnrichmentSuperseded, nil, true, true},
		{"failed", -1, EnrichmentFailed, nil, true, false},
		{"refused", -1, EnrichmentRefused, nil, true, false},
		{"lane capped", -1, EnrichmentLaneFailed, &EnrichmentLane{Cause: LaneCapped}, true, false},
		{"abandoned", -1, EnrichmentAbandoned, nil, true, false},
		{"waiting", -1, EnrichmentWaiting, nil, false, false},
		{"queued", 0, "", nil, false, false},
		{"claimed", 0.01, "", nil, false, false},
	}
	for _, tc := range cases {
		v := EnrichmentVerdict{Cause: tc.cause, Lane: tc.lane}
		if got := markerRearms(tc.progress, v, true); got != tc.withD2 {
			t.Errorf("%s with D2 yes: %v; want %v", tc.name, got, tc.withD2)
		}
		if got := markerRearms(tc.progress, v, false); got != tc.without {
			t.Errorf("%s with D2 no: %v; want %v", tc.name, got, tc.without)
		}
	}
}

// TestEnrichmentMarkerRearmsAFailedRow pins pin 38 through the marker pass
// with the live decision: a marker whose expected version is an existing
// failed, refused, lane or abandoned row re-arms it once (queued); a waiting
// row is left exactly as it is.
func TestEnrichmentMarkerRearmsAFailedRow(t *testing.T) {
	cases := map[string]struct {
		cause  string
		lane   *EnrichmentLane
		rearms bool
	}{
		"capped":       {EnrichmentLaneFailed, &EnrichmentLane{Cause: LaneCapped, CapUsed: 3}, true},
		"unresolvable": {EnrichmentLaneFailed, &EnrichmentLane{Cause: LaneUnresolvableModel, CapUsed: 3}, true},
		"failed":       {EnrichmentFailed, nil, true},
		"refused":      {EnrichmentRefused, nil, true},
		"abandoned":    {EnrichmentAbandoned, nil, true},
		"waiting":      {EnrichmentWaiting, nil, false},
	}
	for name, tc := range cases {
		t.Run(name, func(t *testing.T) {
			db, backfill, planner, publisher := backfillFixture(t, common.COMPLETED, markerOn)
			id, err := backfill.Rows.Create(context.Background(), "doc-1", "task-1", EnrichmentVerdict{Generation: "gen-1", SettingsGeneration: 5,
				ExpectedVersion: markerOn.ExpectedVersion, VLMModel: markerOn.VLMModel})
			if err != nil {
				t.Fatal(err)
			}
			setRow(t, db, id, -1, 2, true, tc.cause, tc.lane)
			before, beforeV := enrichmentRow(t, db, id)
			markDue(t, db, "doc-1")
			got, err := backfill.ResolveMarker(context.Background(), dueMarker(t, db, "doc-1"))
			after, afterV := enrichmentRow(t, db, id)
			if !tc.rearms {
				if err != nil || got != MarkerCleared || len(publisher.messages) != 0 || *after.ChunkIDs != *before.ChunkIDs ||
					after.Progress != before.Progress {
					t.Fatalf("outcome %q, %v; row %v %+v, want untouched %+v", got, err, after.Progress, afterV, beforeV)
				}
				return
			}
			if err != nil || got != MarkerQueued || len(planner.calls) != 1 || markerOf(t, db, "doc-1") != nil || len(publisher.messages) != 1 ||
				after.Progress != 0 || afterV.Cause != "" || afterV.MarkerRevision == "" {
				t.Fatalf("outcome %q, %v; row %v %+v, want re-armed and published", got, err, after.Progress, afterV)
			}
		})
	}
}

// TestEnrichmentMarkerRevisionRearmsOnce pins pin 39 (F9): the marker's
// revision re-arms the row once; when the marker's delete failed and the row
// failed again, the same revision resolved again is a no-op.
func TestEnrichmentMarkerRevisionRearmsOnce(t *testing.T) {
	db, backfill, _, publisher := backfillFixture(t, common.COMPLETED, markerOn)
	id, err := backfill.Rows.Create(context.Background(), "doc-1", "task-1", EnrichmentVerdict{Generation: "gen-1", SettingsGeneration: 5,
		ExpectedVersion: markerOn.ExpectedVersion, VLMModel: markerOn.VLMModel})
	if err != nil {
		t.Fatal(err)
	}
	setRow(t, db, id, -1, 0, true, EnrichmentFailed, nil)
	markDue(t, db, "doc-1")
	revision := markerToken(dueMarker(t, db, "doc-1").Revision)
	if outcome, _, err := backfill.Queue(context.Background(), "doc-1", revision); err != nil || outcome != BackfillQueued {
		t.Fatalf("first: %q, %v", outcome, err)
	}
	if _, v := enrichmentRow(t, db, id); v.MarkerRevision != revision {
		t.Fatalf("revision %q recorded; want %q", v.MarkerRevision, revision)
	}
	// The run fails again before the marker's delete landed.
	setRow(t, db, id, -1, 0, true, EnrichmentFailed, nil)
	if outcome, _, err := backfill.Queue(context.Background(), "doc-1", revision); err != nil || outcome != BackfillCurrent {
		t.Fatalf("second, same revision: %q, %v; want a no-op", outcome, err)
	}
	if row, _ := enrichmentRow(t, db, id); row.Progress != -1 || len(publisher.messages) != 1 {
		t.Fatalf("row %v messages %d; want the failed row left", row.Progress, len(publisher.messages))
	}
}

// TestEnrichmentParseCreateNeverRearms pins M20b: the parse path's create
// (no option) on an existing done row and on a -1 superseded row returns the
// row unchanged.
func TestEnrichmentParseCreateNeverRearms(t *testing.T) {
	for name, superseded := range map[string]bool{"done": false, "superseded": true} {
		t.Run(name, func(t *testing.T) {
			db, rows, a, _ := rearmFixture(t, "8", func(db *gorm.DB, a, b string) {
				if !superseded {
					setRow(t, db, a, 1, 2, true, "", nil)
				}
			})
			before, beforeV := enrichmentRow(t, db, a)
			got, err := rows.Create(context.Background(), "doc-1", "task-1", EnrichmentVerdict{Generation: "gen-1", ExpectedVersion: "7"})
			after, afterV := enrichmentRow(t, db, a)
			if err != nil || got != a || after.Progress != before.Progress || after.RetryCount != before.RetryCount ||
				*after.ChunkIDs != *before.ChunkIDs || *after.ProgressMsg != *before.ProgressMsg {
				t.Fatalf("create %q, %v; row %v %+v, want untouched %v %+v", got, err, after.Progress, afterV, before.Progress, beforeV)
			}
		})
	}
}

// TestEnrichmentMarkerDeletedWhenThePublishFails pins M21: the row committed,
// its publish failed: the marker is deleted and the row stays unpublished for
// the row sweep.
func TestEnrichmentMarkerDeletedWhenThePublishFails(t *testing.T) {
	db, backfill, _, publisher := backfillFixture(t, common.COMPLETED, markerOn)
	publisher.err = errors.New("nats down")
	markDue(t, db, "doc-1")
	got, err := backfill.ResolveMarker(context.Background(), dueMarker(t, db, "doc-1"))
	if got != MarkerQueued || err == nil || markerOf(t, db, "doc-1") != nil {
		t.Fatalf("outcome %q, %v; want queued with the publish failure, marker deleted", got, err)
	}
	var rows []entity.Task
	db.Where("task_type = ?", EnrichmentTaskType).Find(&rows)
	if len(rows) != 1 {
		t.Fatalf("rows %d", len(rows))
	}
	if _, v := enrichmentRow(t, db, rows[0].ID); v.Published || rows[0].Progress != 0 {
		t.Fatalf("row %v %+v; want unpublished at 0", rows[0].Progress, v)
	}
	if ids := candidateIDs(t, EnrichmentRows{DB: db}, 0, nil); !containsID(ids, rows[0].ID) {
		t.Fatalf("sweep candidates %v; want the unpublished row", ids)
	}
}

// TestEnrichmentMarkerShutdownIsNoAttempt pins M23: an ingestor shutdown
// during the plan leaves the marker untouched and counts no attempt.
func TestEnrichmentMarkerShutdownIsNoAttempt(t *testing.T) {
	db, backfill, planner, _ := backfillFixture(t, common.COMPLETED, markerOn)
	ctx, cancel := context.WithCancel(context.Background())
	planner.during = func(planCtx context.Context) error {
		cancel()
		<-planCtx.Done()
		return planCtx.Err()
	}
	markDue(t, db, "doc-1")
	m := dueMarker(t, db, "doc-1")
	got, _ := backfill.ResolveMarker(ctx, m)
	after := markerOf(t, db, "doc-1")
	if got != MarkerLeft || after == nil || after.RetryCount != 0 || *after.ChunkIDs != m.Revision {
		t.Fatalf("outcome %q, marker %+v; want left untouched", got, after)
	}
}
