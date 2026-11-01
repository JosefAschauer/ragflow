package service

import (
	"fmt"
	"sync"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/ingestion/testutil"
	"ragflow/internal/visioncanonical"

	"gorm.io/gorm"
)

// TestEnrichmentRowNeverMakesAPurgeCandidate pins P12 (service half, RC-45): a
// -1 enrichment row of a COMPLETED fork document, and the only ledger row of a
// STOPPED one, never make the document a purge candidate; the sweep leaves both
// documents' counts and rows alone.
func TestEnrichmentRowNeverMakesAPurgeCandidate(t *testing.T) {
	db := testutil.SetupTestDB(t)
	t.Cleanup(testutil.ReplaceDBForTest(t, db))
	seed := func(kb, doc, task, status string) {
		testutil.SeedTestData(t, db, testutil.WithTenantID("tenant-"+kb), testutil.WithKBID(kb), testutil.WithDocID(doc), testutil.WithTaskID(task))
		for _, step := range []func() error{
			func() error {
				return db.Model(&entity.IngestionTask{}).Where("id = ?", task).Update("status", status).Error
			},
			func() error {
				return db.Create(&entity.Task{ID: "enrich-" + doc, DocID: doc, TaskType: forkrun.EnrichmentTaskType,
					FromPage: 100000000, ToPage: 100000000, Progress: -1}).Error
			},
			func() error {
				return db.Model(&entity.Document{}).Where("id = ?", doc).Updates(map[string]any{"chunk_num": 3, "token_num": 30, "progress": 1}).Error
			},
			func() error {
				return db.Create(&entity.ForkDatasetProfile{KbID: kb, Profile: entity.ForkProfileV1}).Error
			},
		} {
			if err := step(); err != nil {
				t.Fatal(err)
			}
		}
	}
	seed("kb-done", "doc-done", "task-done", common.COMPLETED)
	seed("kb-stopped", "doc-stopped", "task-stopped", common.STOPPED)
	candidates, err := forkPurgeCandidates(t.Context(), db, "")
	if err != nil || len(candidates) != 0 {
		t.Fatalf("candidates = %+v, %v; an enrichment row is not a range ledger row", candidates, err)
	}
	purger := &recordingPurger{}
	ingestor := newUnitIngestor("test", 1, []string{"pdf"})
	ingestor.fork = &forkrun.Runner{Purger: purger}
	useRunLocks(t, func(string, string) (forkrun.Lock, error) { return fakeForkLock{acquire: true, renew: true}, nil })
	ingestor.sweepForkPurges(db)
	if len(purger.docs) != 0 {
		t.Fatalf("swept %v; want no purge", purger.docs)
	}
	for _, id := range []string{"doc-done", "doc-stopped"} {
		var doc entity.Document
		if err := db.First(&doc, "id = ?", id).Error; err != nil || doc.ChunkNum != 3 || doc.TokenNum != 30 || doc.Progress != 1 {
			t.Fatalf("%s = chunks %d tokens %d progress %v (%v); want untouched", id, doc.ChunkNum, doc.TokenNum, doc.Progress, err)
		}
		var rows int64
		db.Model(&entity.Task{}).Where("doc_id = ? AND task_type = ?", id, forkrun.EnrichmentTaskType).Count(&rows)
		if rows != 1 {
			t.Fatalf("%s task rows = %d; want its enrichment row kept", id, rows)
		}
	}
}

// recordingTaskPublisher records the enrichment wake-ups.
type recordingTaskPublisher struct {
	mu       sync.Mutex
	messages []common.TaskMessage
}

func (p *recordingTaskPublisher) PublishTaskMessage(subject string, msg common.TaskMessage) error {
	p.mu.Lock()
	defer p.mu.Unlock()
	if subject != common.TaskSubject {
		return fmt.Errorf("subject %q", subject)
	}
	p.messages = append(p.messages, msg)
	return nil
}

func (p *recordingTaskPublisher) sent() []common.TaskMessage {
	p.mu.Lock()
	defer p.mu.Unlock()
	return append([]common.TaskMessage(nil), p.messages...)
}

// enrichmentRowsOf returns the document's enrichment rows.
func enrichmentRowsOf(t *testing.T, db *gorm.DB, docID string) []entity.Task {
	t.Helper()
	var rows []entity.Task
	if err := db.Where("doc_id = ? AND task_type = ?", docID, forkrun.EnrichmentTaskType).Find(&rows).Error; err != nil {
		t.Fatal(err)
	}
	return rows
}

// TestForkParseQueuesAndPublishesTheEnrichmentRow pins P4: a COMPLETED parse of
// an enrichment-enabled document whose stored version differs from the expected
// one creates one row (task type, the fork's digest, the sentinel pages, the
// parse generation and the plan's verdict) and publishes one wake-up for it after
// completeTask.
func TestForkParseQueuesAndPublishesTheEnrichmentRow(t *testing.T) {
	sidecar := &redeliverySidecar{canonical: recordedForkResult(t),
		enrichment: visioncanonical.PlanEnrichment{Enabled: true, ExpectedVersion: "7", VLMModel: "", VisionForDoc: true}}
	f := newRedeliveryFixture(t, sidecar)
	if err := f.db.Model(&entity.ForkDatasetProfile{}).Where("kb_id = ?", f.kbID).Update("settings_generation", 3).Error; err != nil {
		t.Fatal(err)
	}
	publisher := &recordingTaskPublisher{}
	f.ingestor.enrichmentPublisher = publisher
	handle := &fakeTaskHandle{msg: common.TaskMessage{TaskID: f.taskID, TaskType: common.TaskTypeIngestionTask}}
	f.ingestor.handleAndExecute(handle)

	var task entity.IngestionTask
	if err := f.db.First(&task, "id = ?", f.taskID).Error; err != nil || task.Status != common.COMPLETED {
		t.Fatalf("task %v, %v; want COMPLETED", task.Status, err)
	}
	rows := enrichmentRowsOf(t, f.db, f.docID)
	if len(rows) != 1 {
		t.Fatalf("enrichment rows = %d, want 1", len(rows))
	}
	row := rows[0]
	v, err := forkrun.DecodeEnrichmentVerdict(&row)
	if err != nil {
		t.Fatal(err)
	}
	want := forkrun.EnrichmentVerdict{Generation: *task.PipelineLogID, SettingsGeneration: 3, ExpectedVersion: "7", VisionForDoc: true, Published: true}
	if *row.Digest != "e0b3707a21cda635" || row.FromPage != forkrun.EnrichmentPage || row.ToPage != forkrun.EnrichmentPage ||
		row.Progress != 0 || row.RetryCount != 0 || v != want {
		t.Fatalf("row digest %s pages %d-%d progress %v verdict %+v; want the fork's digest, sentinel pages and %+v",
			*row.Digest, row.FromPage, row.ToPage, row.Progress, v, want)
	}
	if sent := publisher.sent(); len(sent) != 1 || sent[0] != (common.TaskMessage{TaskID: row.ID, TaskType: common.TaskTypeForkEnrichment}) {
		t.Fatalf("published %+v; want one wake-up for the row", sent)
	}
}

// TestForkParseSkipsADisabledDocument pins P5's parse-path half: a plan with
// enrichment off queues nothing. (The stored-equals-expected skip is pinned on
// EnrichmentRows.Create: the run start clears the stored version, S1, so a
// parse never meets it.)
func TestForkParseSkipsADisabledDocument(t *testing.T) {
	f := newRedeliveryFixture(t, &redeliverySidecar{canonical: recordedForkResult(t),
		enrichment: visioncanonical.PlanEnrichment{Enabled: false, ExpectedVersion: "6"}})
	publisher := &recordingTaskPublisher{}
	f.ingestor.enrichmentPublisher = publisher
	f.ingestor.handleAndExecute(&fakeTaskHandle{msg: common.TaskMessage{TaskID: f.taskID, TaskType: common.TaskTypeIngestionTask}})
	if rows := enrichmentRowsOf(t, f.db, f.docID); len(rows) != 0 || len(publisher.sent()) != 0 {
		t.Fatalf("rows %d, messages %v; want nothing queued", len(rows), publisher.sent())
	}
}

// TestForkParseWhoseCompletionFailsLeavesTheRowUnpublished pins P7's first half:
// the row is created while the task is RUNNING; when completeTask fails the row
// stays unpublished and no wake-up goes out (the sweep owns it, group 4).
func TestForkParseWhoseCompletionFailsLeavesTheRowUnpublished(t *testing.T) {
	sidecar := &redeliverySidecar{canonical: recordedForkResult(t), enrichment: visioncanonical.PlanEnrichment{Enabled: true, ExpectedVersion: "7"}}
	f := newRedeliveryFixture(t, sidecar)
	// Another writer moves the task out of RUNNING during the run: MarkCompleted
	// and the settle both fail, so completeTask returns an error.
	sidecar.onIndex = func() {
		if err := f.db.Model(&entity.IngestionTask{}).Where("id = ?", f.taskID).Update("status", common.SCHEDULED).Error; err != nil {
			t.Error(err)
		}
	}
	publisher := &recordingTaskPublisher{}
	f.ingestor.enrichmentPublisher = publisher
	f.ingestor.handleAndExecute(&fakeTaskHandle{msg: common.TaskMessage{TaskID: f.taskID, TaskType: common.TaskTypeIngestionTask}})
	rows := enrichmentRowsOf(t, f.db, f.docID)
	if len(rows) != 1 {
		t.Fatalf("enrichment rows = %d, want the row created before completeTask", len(rows))
	}
	v, err := forkrun.DecodeEnrichmentVerdict(&rows[0])
	if err != nil || v.Published || rows[0].Progress != 0 || len(publisher.sent()) != 0 {
		t.Fatalf("verdict %+v (%v), progress %v, messages %v; want unpublished and no wake-up", v, err, rows[0].Progress, publisher.sent())
	}
}
