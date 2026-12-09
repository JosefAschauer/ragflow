package service

import (
	"context"
	"reflect"
	"sync"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/engine"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/storage"
	"ragflow/internal/visioncanonical"

	"gorm.io/gorm"
)

// Pins of the enrichment marker around a parse (design S6 §5 M14a, M14b) and
// of the marker goroutine (M25).

// noStoreEngine is a document engine without a text or metadata store: the
// real forkrun.EnginePurger then removes only the ledger rows.
type noStoreEngine struct{ engine.DocEngine }

func (noStoreEngine) ChunkStoreExists(context.Context, string, string) (bool, error) {
	return false, nil
}
func (noStoreEngine) MetadataStoreExists(context.Context, string) (bool, error) { return false, nil }

func markerRows(t *testing.T, db *gorm.DB, docID string) []entity.Task {
	t.Helper()
	var rows []entity.Task
	if err := db.Where("doc_id = ? AND task_type = ?", docID, forkrun.EnrichmentBackfillTaskType).Find(&rows).Error; err != nil {
		t.Fatal(err)
	}
	return rows
}

// runMarkerPass runs one marker pass of the ingestor.
func runMarkerPass(t *testing.T, f *redeliveryFixture) {
	t.Helper()
	f.ingestor.sweepForkEnrichmentMarkers(f.db)
}

func enrichmentRowByVersion(t *testing.T, db *gorm.DB, docID, version string) (*entity.Task, forkrun.EnrichmentVerdict) {
	t.Helper()
	for _, row := range enrichmentRowsOf(t, db, docID) {
		v, err := forkrun.DecodeEnrichmentVerdict(&row)
		if err == nil && v.ExpectedVersion == version {
			return &row, v
		}
	}
	return nil, forkrun.EnrichmentVerdict{}
}

// TestEnrichmentMarkerBeforeTheParseConfigRead pins M14a: a PATCH before the
// run read its config: the parse plans the new config and its row carries the
// new version; the pass's create meets that live row (a no-op) and deletes the
// marker; one wake-up in total.
func TestEnrichmentMarkerBeforeTheParseConfigRead(t *testing.T) {
	sidecar := &redeliverySidecar{canonical: recordedForkResult(t), enrichment: visioncanonical.PlanEnrichment{Enabled: true, ExpectedVersion: "B"}}
	f := newRedeliveryFixture(t, sidecar)
	publisher := &recordingTaskPublisher{}
	f.ingestor.enrichmentPublisher = publisher
	if err := forkrun.MarkEnrichmentDue(t.Context(), f.db, []string{f.docID}); err != nil {
		t.Fatal(err)
	}
	f.ingestor.handleAndExecute(nil, &fakeTaskHandle{msg: common.TaskMessage{TaskID: f.taskID, TaskType: common.TaskTypeIngestionTask}})
	row, v := enrichmentRowByVersion(t, f.db, f.docID, "B")
	if row == nil || !v.Published || len(enrichmentRowsOf(t, f.db, f.docID)) != 1 || len(markerRows(t, f.db, f.docID)) != 1 {
		t.Fatalf("after the parse: row %+v, markers %d; want the parse's B row and the marker", row, len(markerRows(t, f.db, f.docID)))
	}
	runMarkerPass(t, f)
	after, afterV := enrichmentRowByVersion(t, f.db, f.docID, "B")
	if len(markerRows(t, f.db, f.docID)) != 0 || sidecar.planned != 2 || len(enrichmentRowsOf(t, f.db, f.docID)) != 1 ||
		after.Progress != row.Progress || !reflect.DeepEqual(afterV, v) || len(publisher.sent()) != 1 {
		t.Fatalf("after the pass: markers %d, plans %d, rows %d, messages %d; want the marker cleared and the row untouched",
			len(markerRows(t, f.db, f.docID)), sidecar.planned, len(enrichmentRowsOf(t, f.db, f.docID)), len(publisher.sent()))
	}
}

// TestEnrichmentMarkerSurvivesTheRerunPurge pins M14b: a PATCH between the
// run's config read and its purge of the prior run (inside the plan call): the
// real purge leaves the marker; the parse completes with the old version's
// row; the pass creates the new version's row and supersedes the parse's row
// while it is live, or leaves it when it already finished.
func TestEnrichmentMarkerSurvivesTheRerunPurge(t *testing.T) {
	for name, finished := range map[string]bool{"parse row live": false, "parse row done": true} {
		t.Run(name, func(t *testing.T) {
			sidecar := &redeliverySidecar{canonical: recordedForkResult(t), enrichment: visioncanonical.PlanEnrichment{Enabled: true, ExpectedVersion: "A"}}
			f := newRedeliveryFixture(t, sidecar)
			useFreeVGKeys(t)
			f.ingestor.fork.Purger = forkrun.EnginePurger{DB: f.db, Engine: noStoreEngine{}, Objects: storage.NewMemoryStorage()}
			publisher := &recordingTaskPublisher{}
			f.ingestor.enrichmentPublisher = publisher
			f.ingestor.handleAndExecute(nil, &fakeTaskHandle{msg: common.TaskMessage{TaskID: f.taskID, TaskType: common.TaskTypeIngestionTask}})
			if row, _ := enrichmentRowByVersion(t, f.db, f.docID, "A"); row == nil {
				t.Fatal("first run queued no A row")
			}
			// The rerun: the PATCH lands inside the plan, after the config read
			// and before the purge of the first run's ledger.
			if err := f.db.Model(&entity.IngestionTask{}).Where("id = ?", f.taskID).Update("status", common.RUNNING).Error; err != nil {
				t.Fatal(err)
			}
			sidecar.onPlan = func(context.Context) {
				sidecar.onPlan = nil
				if err := forkrun.MarkEnrichmentDue(context.Background(), f.db, []string{f.docID}); err != nil {
					t.Error(err)
				}
			}
			f.ingestor.handleAndExecute(nil, &fakeTaskHandle{msg: common.TaskMessage{TaskID: f.taskID, TaskType: common.TaskTypeIngestionTask}})
			parseRow, _ := enrichmentRowByVersion(t, f.db, f.docID, "A")
			if len(markerRows(t, f.db, f.docID)) != 1 || parseRow == nil || sidecar.planned != 2 {
				t.Fatalf("after the rerun: markers %d, A row %+v, plans %d; want the marker kept through the purge",
					len(markerRows(t, f.db, f.docID)), parseRow, sidecar.planned)
			}
			if finished {
				if err := f.db.Model(&entity.Task{}).Where("id = ?", parseRow.ID).Update("progress", 1).Error; err != nil {
					t.Fatal(err)
				}
			}
			sidecar.enrichment = visioncanonical.PlanEnrichment{Enabled: true, ExpectedVersion: "B"}
			runMarkerPass(t, f)
			newRow, newV := enrichmentRowByVersion(t, f.db, f.docID, "B")
			oldRow, oldV := enrichmentRowByVersion(t, f.db, f.docID, "A")
			if len(markerRows(t, f.db, f.docID)) != 0 || newRow == nil || newRow.Progress != 0 || !newV.Published {
				t.Fatalf("after the pass: markers %d, B row %+v %+v; want B queued and the marker cleared", len(markerRows(t, f.db, f.docID)), newRow, newV)
			}
			wantOld, wantCause := -1.0, forkrun.EnrichmentSuperseded
			if finished {
				wantOld, wantCause = 1, ""
			}
			if oldRow.Progress != wantOld || oldV.Cause != wantCause {
				t.Fatalf("A row %v %q; want %v %q", oldRow.Progress, oldV.Cause, wantOld, wantCause)
			}
		})
	}
}

// countingPurger counts purges and removes nothing, so the document stays a
// purge candidate on every pass.
type countingPurger struct {
	mu sync.Mutex
	n  int
}

func (p *countingPurger) PurgeDocument(context.Context, string, string, string) error {
	p.mu.Lock()
	defer p.mu.Unlock()
	p.n++
	return nil
}

func (p *countingPurger) count() int {
	p.mu.Lock()
	defer p.mu.Unlock()
	return p.n
}

// TestEnrichmentMarkerPassNeverDelaysThePurgeSweep pins M25: while the marker
// pass waits on a plan that does not return, the purge sweep keeps running on
// its ticker.
func TestEnrichmentMarkerPassNeverDelaysThePurgeSweep(t *testing.T) {
	sidecar := &redeliverySidecar{canonical: recordedForkResult(t), enrichment: visioncanonical.PlanEnrichment{Enabled: true, ExpectedVersion: "B"}}
	f := newRedeliveryFixture(t, sidecar)
	previous := forkSweepInterval
	forkSweepInterval = 20 * time.Millisecond
	t.Cleanup(func() { forkSweepInterval = previous })
	purger := &countingPurger{}
	f.ingestor.fork.Purger = purger
	generation := "gen-1"
	if err := f.db.Model(&entity.IngestionTask{}).Where("id = ?", f.taskID).
		Updates(map[string]any{"status": common.COMPLETED, "pipeline_log_id": generation}).Error; err != nil {
		t.Fatal(err)
	}
	// doc-other is a failed fork run with a ledger row: a purge candidate.
	for _, row := range []any{
		&entity.IngestionTask{ID: "task-other", DocumentID: "doc-other", DatasetID: f.kbID, UserID: "u", Status: common.FAILED},
		&entity.Task{ID: "range-other", DocID: "doc-other"},
	} {
		if err := f.db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	if err := forkrun.MarkEnrichmentDue(t.Context(), f.db, []string{f.docID}); err != nil {
		t.Fatal(err)
	}
	planning, release := make(chan struct{}), make(chan struct{})
	var once sync.Once
	sidecar.onPlan = func(ctx context.Context) {
		once.Do(func() { close(planning) })
		select {
		case <-release:
		case <-ctx.Done():
		}
	}
	f.ingestor.startForkEnrichmentMarkers()
	<-planning
	f.ingestor.startForkPurgeSweep()
	deadline := time.Now().Add(10 * time.Second)
	for purger.count() < 3 && time.Now().Before(deadline) {
		time.Sleep(5 * time.Millisecond)
	}
	got := purger.count()
	close(release)
	f.ingestor.cancel()
	f.ingestor.forkSweepWg.Wait()
	if got < 3 {
		t.Fatalf("purge passes while the marker plan blocked = %d; want the purge ticker running", got)
	}
}
