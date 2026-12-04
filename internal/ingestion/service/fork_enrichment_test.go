package service

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"reflect"
	"sync"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/ingestion/testutil"
	"ragflow/internal/storage"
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
		row.Progress != 0 || row.RetryCount != 0 || !reflect.DeepEqual(v, want) {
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

// scriptedEnricher answers every enrichment call with call (and err), running
// during first.
type scriptedEnricher struct {
	mu     sync.Mutex
	calls  int
	call   *forkrun.EnrichCall
	err    error
	during func()
	caps   []int
}

func (s *scriptedEnricher) Enrich(_ context.Context, request visioncanonical.EnrichRequest, _ forkrun.EnrichAttempt) (*forkrun.EnrichCall, error) {
	s.mu.Lock()
	s.calls++
	s.caps = append(s.caps, request.VLMCallCap)
	s.mu.Unlock()
	if s.during != nil {
		s.during()
	}
	if s.call == nil {
		return nil, s.err
	}
	call := *s.call
	return &call, s.err
}

func (s *scriptedEnricher) count() int {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.calls
}

func doneEnrichCall(version string) *forkrun.EnrichCall {
	return &forkrun.EnrichCall{Stamp: version, Result: &visioncanonical.EnrichResult{Outcome: visioncanonical.EnrichDone,
		ProgressMsg: "Artifact enrichment done: 1 groups", StampVersion: &version}}
}

// enrichFixture is a COMPLETED fork document (generation gen-1, progress 1)
// with one published enrichment row at progress 0.
type enrichFixture struct {
	db       *gorm.DB
	ingestor *Ingestor
	enricher *scriptedEnricher
	docID    string
	taskID   string
	rowID    string
}

func newEnrichFixture(t *testing.T, enricher *scriptedEnricher, verdict forkrun.EnrichmentVerdict) *enrichFixture {
	t.Helper()
	db := testutil.SetupTestDB(t)
	t.Cleanup(testutil.ReplaceDBForTest(t, db))
	_, kbID, docID, taskID := testutil.SeedTestData(t, db, testutil.WithTenantID("trial-tenant"), testutil.WithKBID("trial-kb"),
		testutil.WithDocID("doc-1"), testutil.WithTaskID("task-1"))
	generation := "gen-1"
	for _, step := range []func() error{
		func() error {
			return db.Create(&entity.ForkDatasetProfile{KbID: kbID, Profile: entity.ForkProfileV1}).Error
		},
		func() error {
			return db.Model(&entity.IngestionTask{}).Where("id = ?", taskID).
				Updates(map[string]any{"status": common.COMPLETED, "pipeline_log_id": generation}).Error
		},
		func() error { return db.Model(&entity.Document{}).Where("id = ?", docID).Update("progress", 1).Error },
	} {
		if err := step(); err != nil {
			t.Fatal(err)
		}
	}
	if verdict.Generation == "" {
		verdict.Generation = generation
	}
	if verdict.ExpectedVersion == "" {
		verdict.ExpectedVersion = "7"
	}
	rows := forkrun.EnrichmentRows{DB: db}
	rowID, err := rows.Create(t.Context(), docID, taskID, verdict)
	if err != nil {
		t.Fatal(err)
	}
	if outcome, err := rows.PublishUnpublished(t.Context(), &recordingTaskPublisher{}, rowID); err != nil || outcome != forkrun.EnrichmentPublished {
		t.Fatalf("publish: %q, %v", outcome, err)
	}
	useRunLocks(t, func(string, string) (forkrun.Lock, error) { return fakeForkLock{acquire: true, renew: true}, nil })
	ingestor := newUnitIngestor("test-enrich", 1, []string{"pdf"})
	ingestor.fork = &forkrun.Runner{Enricher: enricher, Models: redeliveryModels{}, Store: forkrun.SQLStore{DB: db, Objects: storage.NewMemoryStorage()},
		Enrichment: forkrun.EnrichmentRows{DB: db}, ChatMode: "stub", ImageMode: "stub", ChatStubURL: "http://chat-stub:8080", EmbeddingBatchSize: 16,
		DocBulkSize: 4, VLMCallCap: 3}
	return &enrichFixture{db: db, ingestor: ingestor, enricher: enricher, docID: docID, taskID: taskID, rowID: rowID}
}

func (f *enrichFixture) deliver(t *testing.T) *fakeTaskHandle {
	t.Helper()
	handle := &fakeTaskHandle{msg: common.TaskMessage{TaskID: f.rowID, TaskType: common.TaskTypeForkEnrichment}}
	f.ingestor.handleAndExecute(handle)
	return handle
}

func (f *enrichFixture) row(t *testing.T) (*entity.Task, forkrun.EnrichmentVerdict) {
	t.Helper()
	row, v, err := forkrun.EnrichmentRows{DB: f.db}.Get(t.Context(), f.rowID)
	if err != nil {
		t.Fatal(err)
	}
	return row, v
}

func settled(t *testing.T, h *fakeTaskHandle, acks, nacks, inProgress int64) {
	t.Helper()
	if h.acks.Load() != acks || h.nacks.Load() != nacks || h.inProgress.Load() != inProgress {
		t.Fatalf("acks=%d nacks=%d inProgress=%d; want %d/%d/%d", h.acks.Load(), h.nacks.Load(), h.inProgress.Load(), acks, nacks, inProgress)
	}
}

// TestForkEnrichmentRunsAPublishedRow pins the happy path (§3.1 steps 3-6): the
// claimed row runs, ends at progress 1 with the fork's message and a duration,
// the message is acked; the document's progress and counts are untouched.
func TestForkEnrichmentRunsAPublishedRow(t *testing.T) {
	f := newEnrichFixture(t, &scriptedEnricher{call: doneEnrichCall("7")}, forkrun.EnrichmentVerdict{})
	h := f.deliver(t)
	settled(t, h, 1, 0, 0)
	row, v := f.row(t)
	if f.enricher.count() != 1 || row.Progress != 1 || *row.ProgressMsg != "Artifact enrichment done: 1 groups" || v.Cause != "" || !v.Published {
		t.Fatalf("calls %d, row %v %q, verdict %+v", f.enricher.count(), row.Progress, *row.ProgressMsg, v)
	}
	var doc entity.Document
	if err := f.db.First(&doc, "id = ?", f.docID).Error; err != nil || doc.Progress != 1 {
		t.Fatalf("document progress %v (%v); want untouched", doc.Progress, err)
	}
}

// TestForkEnrichmentSkipsANonEnrichmentRow pins P8: a fork_enrichment wake-up
// for a range row (task_type ”) is acked and nothing runs, even when its
// chunk_ids decodes as a verdict.
func TestForkEnrichmentSkipsANonEnrichmentRow(t *testing.T) {
	f := newEnrichFixture(t, &scriptedEnricher{call: doneEnrichCall("7")}, forkrun.EnrichmentVerdict{})
	if err := f.db.Model(&entity.Task{}).Where("id = ?", f.rowID).Update("task_type", "").Error; err != nil {
		t.Fatal(err)
	}
	h := f.deliver(t)
	settled(t, h, 1, 0, 0)
	var row entity.Task
	if err := f.db.First(&row, "id = ?", f.rowID).Error; err != nil || row.Progress != 0 || f.enricher.count() != 0 {
		t.Fatalf("row progress %v (%v), calls %d; want untouched and no run", row.Progress, err, f.enricher.count())
	}
}

// TestForkEnrichmentWaitsForAHeldLease pins P9: a run lease held elsewhere
// renews the broker handle and writes nothing.
func TestForkEnrichmentWaitsForAHeldLease(t *testing.T) {
	f := newEnrichFixture(t, &scriptedEnricher{call: doneEnrichCall("7")}, forkrun.EnrichmentVerdict{})
	useRunLocks(t, func(string, string) (forkrun.Lock, error) { return fakeForkLock{acquire: false}, nil })
	h := f.deliver(t)
	settled(t, h, 0, 0, 1)
	if row, _ := f.row(t); row.Progress != 0 || f.enricher.count() != 0 {
		t.Fatalf("row progress %v, calls %d; want untouched", row.Progress, f.enricher.count())
	}
}

// TestForkEnrichmentAbandonsAStaleRow pins P10 and P11: another generation, a
// FAILED or STOPPED ingestion task (the cancelled document of RC-45, progress
// -1) and a document not at progress 1 abandon the row before any call; the
// document is untouched and its live state refuses the stamp route.
func TestForkEnrichmentAbandonsAStaleRow(t *testing.T) {
	cases := map[string]struct {
		task map[string]any
		doc  float64
	}{
		"reparsed (P10)":        {map[string]any{"pipeline_log_id": "gen-2"}, 1},
		"failed (P11)":          {map[string]any{"status": common.FAILED}, 1},
		"stopped, cancel (P11)": {map[string]any{"status": common.STOPPED}, -1},
		"document not done":     {nil, 0.5},
	}
	for name, tc := range cases {
		t.Run(name, func(t *testing.T) {
			f := newEnrichFixture(t, &scriptedEnricher{call: doneEnrichCall("7")}, forkrun.EnrichmentVerdict{})
			if tc.task != nil {
				if err := f.db.Model(&entity.IngestionTask{}).Where("id = ?", f.taskID).Updates(tc.task).Error; err != nil {
					t.Fatal(err)
				}
			}
			if err := f.db.Model(&entity.Document{}).Where("id = ?", f.docID).Updates(map[string]any{"progress": tc.doc, "chunk_num": 4}).Error; err != nil {
				t.Fatal(err)
			}
			h := f.deliver(t)
			settled(t, h, 1, 0, 0)
			row, v := f.row(t)
			if f.enricher.count() != 0 || row.Progress != -1 || v.Cause != forkrun.EnrichmentAbandoned || *row.ProgressMsg != "abandoned: reparsed" {
				t.Fatalf("calls %d, row %v %q cause %q; want -1 abandoned before any call", f.enricher.count(), row.Progress, *row.ProgressMsg, v.Cause)
			}
			var doc entity.Document
			if err := f.db.First(&doc, "id = ?", f.docID).Error; err != nil || doc.Progress != tc.doc || doc.ChunkNum != 4 {
				t.Fatalf("document progress %v chunks %d (%v); want untouched", doc.Progress, doc.ChunkNum, err)
			}
			live, err := forkrun.EnrichmentRows{DB: f.db}.LiveDocument(t.Context(), f.docID)
			if err != nil || (live.Completed && live.Generation == "gen-1" && live.Done) {
				t.Fatalf("live %+v (%v); the stamp route must see a stale document", live, err)
			}
		})
	}
}

// TestForkEnrichmentInterruptsAClaimedRow pins pin 23's handler half (unit 4
// §6, replacing P60's silent resume): a row a crashed or lease-lost handler
// left at 0.01 is no resume on redelivery: it waits, interrupted, the delivery
// is acked without a run, and a later delivery is a duplicate.
func TestForkEnrichmentInterruptsAClaimedRow(t *testing.T) {
	f := newEnrichFixture(t, &scriptedEnricher{call: doneEnrichCall("7")}, forkrun.EnrichmentVerdict{})
	begin := time.Now().Add(-time.Minute)
	if err := f.db.Model(&entity.Task{}).Where("id = ?", f.rowID).Updates(map[string]any{"progress": 0.01, "begin_at": begin}).Error; err != nil {
		t.Fatal(err)
	}
	h := f.deliver(t)
	settled(t, h, 1, 0, 0)
	row, v := f.row(t)
	if f.enricher.count() != 0 || row.Progress != -1 || v.Cause != forkrun.EnrichmentWaiting || v.Wait == nil ||
		v.Wait.Class != forkrun.WaitInterrupted || v.FailedSeconds < 59 {
		t.Fatalf("calls %d, row %v, verdict %+v; want waiting, interrupted, no run", f.enricher.count(), row.Progress, v)
	}
	again := f.deliver(t)
	settled(t, again, 1, 0, 0)
	if f.enricher.count() != 0 || len(enrichmentRowsOf(t, f.db, f.docID)) != 1 {
		t.Fatalf("calls %d rows %d; want the duplicate acked without a run", f.enricher.count(), len(enrichmentRowsOf(t, f.db, f.docID)))
	}
}

// TestForkEnrichmentHandsBackAtShutdown pins pin 47's unit half (unit 4 §6):
// when the ingestor stops during the call with the run lease still held, no
// terminal row is written whatever the sidecar returned (done with a stamp, or
// lease_lost), the row is handed back to queued and the message nacked.
func TestForkEnrichmentHandsBackAtShutdown(t *testing.T) {
	for name, call := range map[string]*forkrun.EnrichCall{
		"sidecar done": doneEnrichCall("7"),
		"sidecar lease_lost": {Result: &visioncanonical.EnrichResult{Outcome: visioncanonical.EnrichLeaseLost,
			ProgressMsg: "lost the document lock"}},
	} {
		t.Run(name, func(t *testing.T) {
			enricher := &scriptedEnricher{call: call}
			f := newEnrichFixture(t, enricher, forkrun.EnrichmentVerdict{})
			enricher.during = f.ingestor.cancel
			h := f.deliver(t)
			settled(t, h, 0, 1, 0)
			if row, v := f.row(t); row.Progress != 0 || v.Cause != "" || !v.Published || v.Executions != 1 {
				t.Fatalf("row %v verdict %+v; want handed back to queued", row.Progress, v)
			}
		})
	}
}

// TestForkEnrichmentRecordsTheLaneAndTheRefusal pins the handler half of P33 and
// P62: a capped lane ends -1 with cause lane, the lane's cause and the cap this
// run sent (fork_sidecar.enrichment_vlm_call_cap, read at run start), retry_count
// unchanged; a refused request with a non-zero exit ends -1 refused.
func TestForkEnrichmentRecordsTheLaneAndTheRefusal(t *testing.T) {
	t.Run("lane capped", func(t *testing.T) {
		enricher := &scriptedEnricher{call: &forkrun.EnrichCall{Result: &visioncanonical.EnrichResult{Outcome: visioncanonical.EnrichLaneFailed,
			Stats: visioncanonical.EnrichStats{VLM: visioncanonical.EnrichVLMStats{Calls: 3, StoppedAtCap: true, Candidates: 9}}}}}
		f := newEnrichFixture(t, enricher, forkrun.EnrichmentVerdict{ExpectedVersion: "7.vlm1.0123456789", VLMModel: "62812a38b00c11f1b27127838a5dd4f4"})
		settled(t, f.deliver(t), 1, 0, 0)
		row, v := f.row(t)
		if row.Progress != -1 || v.Cause != forkrun.EnrichmentLaneFailed || v.Lane == nil || *v.Lane != (forkrun.EnrichmentLane{Cause: forkrun.LaneCapped, CapUsed: 3}) ||
			row.RetryCount != 0 || fmt.Sprint(enricher.caps) != "[3]" {
			t.Fatalf("row %v retry %d verdict %+v lane %+v caps %v", row.Progress, row.RetryCount, v, v.Lane, enricher.caps)
		}
	})
	t.Run("refused with an exit", func(t *testing.T) {
		enricher := &scriptedEnricher{call: &forkrun.EnrichCall{Refusal: errors.New("gateway refused: point id outside this attempt"),
			Err: &visioncanonical.ProcessError{Code: "gateway_refused"}}}
		f := newEnrichFixture(t, enricher, forkrun.EnrichmentVerdict{})
		settled(t, f.deliver(t), 1, 0, 0)
		row, v := f.row(t)
		if row.Progress != -1 || v.Cause != forkrun.EnrichmentRefused || *row.ProgressMsg != "gateway refused: point id outside this attempt" {
			t.Fatalf("row %v %q cause %q", row.Progress, *row.ProgressMsg, v.Cause)
		}
	})
}

// TestForkEnrichmentLeavesAnUnpublishedRowToTheSweep pins the claim's
// published check: a wake-up that races the publish's mark is acked and the
// row stays queued for the sweep.
func TestForkEnrichmentLeavesAnUnpublishedRowToTheSweep(t *testing.T) {
	f := newEnrichFixture(t, &scriptedEnricher{call: doneEnrichCall("7")}, forkrun.EnrichmentVerdict{})
	_, v := f.row(t)
	v.Published = false
	data, _ := json.Marshal(v)
	if err := f.db.Model(&entity.Task{}).Where("id = ?", f.rowID).Update("chunk_ids", string(data)).Error; err != nil {
		t.Fatal(err)
	}
	settled(t, f.deliver(t), 1, 0, 0)
	if row, _ := f.row(t); row.Progress != 0 || f.enricher.count() != 0 {
		t.Fatalf("row %v calls %d; want queued and no run", row.Progress, f.enricher.count())
	}
}

// TestForkEnrichmentEndsHandlerFailuresThroughFinish pins pin 19's handler
// half (design F12): a runner that cannot be built and a panic of the run end
// the claimed row through Finish with their codes and are acked, never a bare
// nack.
func TestForkEnrichmentEndsHandlerFailuresThroughFinish(t *testing.T) {
	t.Run("runner", func(t *testing.T) {
		f := newEnrichFixture(t, &scriptedEnricher{call: doneEnrichCall("7")}, forkrun.EnrichmentVerdict{})
		f.ingestor.fork = nil
		settled(t, f.deliver(t), 1, 0, 0)
		if row, v := f.row(t); row.Progress != -1 || v.Cause != forkrun.EnrichmentFailed || v.Code != forkrun.CodeRunner || v.Executions != 1 {
			t.Fatalf("row %v verdict %+v; want failed, code runner", row.Progress, v)
		}
	})
	t.Run("panic", func(t *testing.T) {
		enricher := &scriptedEnricher{call: doneEnrichCall("7")}
		enricher.during = func() { panic("boom") }
		f := newEnrichFixture(t, enricher, forkrun.EnrichmentVerdict{})
		settled(t, f.deliver(t), 1, 0, 0)
		if row, v := f.row(t); row.Progress != -1 || v.Cause != forkrun.EnrichmentFailed || v.Code != forkrun.CodePanic {
			t.Fatalf("row %v verdict %+v; want failed, code panic", row.Progress, v)
		}
	})
}

// TestForkEnrichmentGatesAHeldResource pins pin 25's handler half: a row whose
// declared resource has an open hold of another trial waits on it without a
// run and the delivery is acked (a nack would spend MaxDeliver).
func TestForkEnrichmentGatesAHeldResource(t *testing.T) {
	f := newEnrichFixture(t, &scriptedEnricher{call: doneEnrichCall("7")}, forkrun.EnrichmentVerdict{})
	if err := f.db.Create(&entity.ForkResourceHold{Resource: "store", Open: true, TrialRow: "another-row"}).Error; err != nil {
		t.Fatal(err)
	}
	settled(t, f.deliver(t), 1, 0, 0)
	if row, v := f.row(t); f.enricher.count() != 0 || row.Progress != -1 || v.Wait == nil || v.Wait.Resource != "store" || v.Executions != 0 {
		t.Fatalf("calls %d, row %v, verdict %+v; want gated without a run", f.enricher.count(), row.Progress, v)
	}
}

// TestForkEnrichmentForeignRearmIsNacked pins code review r1 F3's handler: a
// row re-armed for another identity than the runner's is nacked untouched,
// nothing runs; re-armed for the runner's own identity (the identity the sweep
// re-arms with) it runs.
func TestForkEnrichmentForeignRearmIsNacked(t *testing.T) {
	for _, tc := range []struct {
		name               string
		rearmFor           string
		acks, nacks, calls int
	}{{"another build", "child:other", 0, 1, 0}, {"this build", "child:live", 1, 0, 1}} {
		t.Run(tc.name, func(t *testing.T) {
			enricher := &scriptedEnricher{call: doneEnrichCall("7")}
			f := newEnrichFixture(t, enricher, forkrun.EnrichmentVerdict{
				Rearm: &forkrun.EnrichmentRearm{For: tc.rearmFor, Cause: forkrun.EnrichmentFailed, Code: "runtime_failure:X:y"}})
			f.ingestor.fork.EnrichmentIdentity = "live"
			settled(t, f.deliver(t), int64(tc.acks), int64(tc.nacks), 0)
			row, v := f.row(t)
			if enricher.count() != tc.calls {
				t.Fatalf("%d calls; want %d", enricher.count(), tc.calls)
			}
			if tc.calls == 0 && (row.Progress != 0 || v.Executions != 0 || v.Rearm == nil) {
				t.Fatalf("row %v verdict %+v; want untouched", row.Progress, v)
			}
		})
	}
}

// TestForkEnrichmentSweepSkipsAnUnreleasableHead pins code review r1 F4's
// wiring: a row the pass could not re-decide (its document's lease held
// elsewhere) joins the skip set and stays in it, so it cannot head a trial
// queue, until a pass re-decides it.
func TestForkEnrichmentSweepSkipsAnUnreleasableHead(t *testing.T) {
	f := newEnrichFixture(t, &scriptedEnricher{call: doneEnrichCall("7")}, forkrun.EnrichmentVerdict{})
	_, v := f.row(t)
	v.Cause = forkrun.EnrichmentWaiting
	v.Wait = &forkrun.EnrichmentWait{Class: forkrun.WaitUnavailable, Resource: "store"}
	f.setRow(t, -1, v)
	f.ingestor.enrichmentPublisher = &recordingTaskPublisher{}
	useRunLocks(t, func(string, string) (forkrun.Lock, error) { return fakeForkLock{acquire: false}, nil })
	f.ingestor.sweepForkEnrichment(f.db)
	if !f.ingestor.enrichmentSweepSkip[f.rowID] {
		t.Fatalf("skip %v; want the row whose lease was held", f.ingestor.enrichmentSweepSkip)
	}
	// A pass that does not reach the row (here: not due; in the lab: another
	// page of the cursor) keeps it skipped.
	notDue, wait := v, *v.Wait
	wait.LastEnd = time.Now().UnixMilli()
	notDue.FailedSeconds, notDue.Wait = 3600, &wait
	f.setRow(t, -1, notDue)
	f.ingestor.sweepForkEnrichment(f.db)
	if !f.ingestor.enrichmentSweepSkip[f.rowID] {
		t.Fatalf("skip %v; want the row kept while no pass re-decided it", f.ingestor.enrichmentSweepSkip)
	}
	f.setRow(t, -1, v)
	useRunLocks(t, func(string, string) (forkrun.Lock, error) { return fakeForkLock{acquire: true, renew: true}, nil })
	f.ingestor.sweepForkEnrichment(f.db)
	if f.ingestor.enrichmentSweepSkip[f.rowID] {
		t.Fatalf("skip %v; want the re-decided row out of it", f.ingestor.enrichmentSweepSkip)
	}
}

// setRow writes the row's progress and verdict directly.
func (f *enrichFixture) setRow(t *testing.T, progress float64, v forkrun.EnrichmentVerdict) {
	t.Helper()
	data, _ := json.Marshal(v)
	if err := f.db.Model(&entity.Task{}).Where("id = ?", f.rowID).Updates(map[string]any{"progress": progress, "chunk_ids": string(data)}).Error; err != nil {
		t.Fatal(err)
	}
}

// TestForkEnrichmentSweepRequeuesUnderTheLease pins the sweep's wiring: a
// waiting row whose yield is due is re-queued and published under its
// document's run lease; a held lease leaves it for the next pass.
func TestForkEnrichmentSweepRequeuesUnderTheLease(t *testing.T) {
	f := newEnrichFixture(t, &scriptedEnricher{call: doneEnrichCall("7")}, forkrun.EnrichmentVerdict{})
	_, v := f.row(t)
	v.Cause = forkrun.EnrichmentWaiting
	v.Wait = &forkrun.EnrichmentWait{Class: forkrun.WaitUnavailable, Resource: "store"}
	f.setRow(t, -1, v)
	publisher := &recordingTaskPublisher{}
	f.ingestor.enrichmentPublisher = publisher
	useRunLocks(t, func(string, string) (forkrun.Lock, error) { return fakeForkLock{acquire: false}, nil })
	f.ingestor.sweepForkEnrichment(f.db)
	if row, _ := f.row(t); row.Progress != -1 || len(publisher.sent()) != 0 {
		t.Fatalf("held lease: row %v messages %v; want untouched", row.Progress, publisher.sent())
	}
	useRunLocks(t, func(string, string) (forkrun.Lock, error) { return fakeForkLock{acquire: true, renew: true}, nil })
	f.ingestor.sweepForkEnrichment(f.db)
	row, v := f.row(t)
	if row.Progress != 0 || row.RetryCount != 0 || !v.Published || v.Cause != "" ||
		fmt.Sprint(publisher.sent()) != fmt.Sprint([]common.TaskMessage{{TaskID: f.rowID, TaskType: common.TaskTypeForkEnrichment}}) {
		t.Fatalf("row %v retry %d verdict %+v messages %v; want re-queued once", row.Progress, row.RetryCount, v, publisher.sent())
	}
	// The re-queued row runs on its wake-up.
	settled(t, f.deliver(t), 1, 0, 0)
	if row, v := f.row(t); row.Progress != 1 || v.Executions != 1 {
		t.Fatalf("after the run: %v executions %d", row.Progress, v.Executions)
	}
}

// collectionLeaseLost returns the error a run's call carries when its
// collection lease was lost (forkrun's leaseError wraps the lease-lost cause).
func collectionLeaseLost(t *testing.T) error {
	t.Helper()
	lost, release, err := forkrun.HoldLease(t.Context(), fakeForkLock{acquire: true, renew: false}, 20*time.Millisecond, 5*time.Millisecond)
	if err != nil {
		t.Fatal(err)
	}
	defer release()
	select {
	case <-lost.Done():
	case <-time.After(5 * time.Second):
		t.Fatal("the collection lease was never lost")
	}
	return fmt.Errorf("%w (index call: context canceled)", context.Cause(lost))
}

// TestForkEnrichmentLeavesACollectionLeaseLossForRedelivery pins F4 of review
// r1 (P58's second shape): the collection lease is lost during the call while
// the document's run lease lives; no terminal row is written, whatever the
// sidecar returned, and the message is nacked.
func TestForkEnrichmentLeavesACollectionLeaseLossForRedelivery(t *testing.T) {
	lost := collectionLeaseLost(t)
	for name, call := range map[string]*forkrun.EnrichCall{
		"no result":    {Err: lost},
		"sidecar done": {Err: lost, Stamp: "7", Result: doneEnrichCall("7").Result},
	} {
		t.Run(name, func(t *testing.T) {
			f := newEnrichFixture(t, &scriptedEnricher{call: call}, forkrun.EnrichmentVerdict{})
			settled(t, f.deliver(t), 0, 1, 0)
			if row, v := f.row(t); row.Progress != 0.01 || v.Cause != "" {
				t.Fatalf("row %v cause %q; want left at 0.01", row.Progress, v.Cause)
			}
		})
	}
}

// TestForkEnrichmentSweepTakesNoLeaseForAnIneligibleRow pins F7 of review r1: a
// capped row at the configured cap is not a candidate, so the sweep takes no
// run lease for it; once the cap is raised it is taken and the row re-queued.
func TestForkEnrichmentSweepTakesNoLeaseForAnIneligibleRow(t *testing.T) {
	f := newEnrichFixture(t, &scriptedEnricher{call: doneEnrichCall("7")}, forkrun.EnrichmentVerdict{})
	_, v := f.row(t)
	v.Cause, v.Lane = forkrun.EnrichmentLaneFailed, &forkrun.EnrichmentLane{Cause: forkrun.LaneCapped, CapUsed: 3}
	f.setRow(t, -1, v)
	f.ingestor.enrichmentPublisher = &recordingTaskPublisher{}
	var leases sync.Map
	count := func() int {
		n := 0
		leases.Range(func(any, any) bool { n++; return true })
		return n
	}
	useRunLocks(t, func(docID, owner string) (forkrun.Lock, error) {
		leases.Store(owner, docID)
		return fakeForkLock{acquire: true, renew: true}, nil
	})
	f.ingestor.sweepForkEnrichment(f.db)
	if row, _ := f.row(t); row.Progress != -1 || count() != 0 {
		t.Fatalf("at the cap: row %v, leases %d; want untouched and no lease", row.Progress, count())
	}
	f.ingestor.fork.VLMCallCap = 4
	f.ingestor.sweepForkEnrichment(f.db)
	if row, _ := f.row(t); row.Progress != 0 || count() != 1 {
		t.Fatalf("after the raise: row %v, leases %d; want re-queued under one lease", row.Progress, count())
	}
}
