package service

import (
	"context"
	"encoding/json"
	"fmt"
	"sort"
	"sync"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/ingestion/testutil"
	"ragflow/internal/permission"
	servicepkg "ragflow/internal/service"
	chunkpkg "ragflow/internal/service/chunk"
	documentpkg "ragflow/internal/service/document"
	"ragflow/internal/storage"
	"ragflow/internal/visioncanonical"
)

func taskStatus(t *testing.T, taskID string) string {
	t.Helper()
	var status string
	if err := dao.DB.Model(&entity.IngestionTask{}).Where("id = ?", taskID).Pluck("status", &status).Error; err != nil {
		t.Fatal(err)
	}
	return status
}

// TestForkDeliveryLeasesBeforeTheTaskRuns pins A1 (L24 run side): a delivery
// of a fork-profile document's task takes the document's lease before it
// changes the task's status, for every status. A held lease leaves the task as
// it was and only renews the broker lease; a free one is taken while the task
// still has its queued status. Other datasets are not leased; a profile-read
// error nacks with nothing written (v2.2 #4).
func TestForkDeliveryLeasesBeforeTheTaskRuns(t *testing.T) {
	seed := func(t *testing.T, status string, fork bool) (string, *Ingestor) {
		t.Helper()
		db := testutil.SetupTestDB(t)
		t.Cleanup(testutil.ReplaceDBForTest(t, db))
		_, kbID, _, taskID := testutil.SeedTestData(t, db)
		if err := db.Model(&entity.IngestionTask{}).Where("id = ?", taskID).Update("status", status).Error; err != nil {
			t.Fatal(err)
		}
		if fork {
			if err := db.Create(&entity.ForkDatasetProfile{KbID: kbID, Profile: entity.ForkProfileV1}).Error; err != nil {
				t.Fatal(err)
			}
		}
		return taskID, newUnitIngestor("test-fork-delivery", 1)
	}
	deliver := func(ingestor *Ingestor, taskID string) *fakeTaskHandle {
		handle := &fakeTaskHandle{msg: common.TaskMessage{TaskID: taskID, TaskType: common.TaskTypeIngestionTask}}
		ingestor.handleAndExecute(nil, handle)
		return handle
	}
	for _, queued := range []string{common.CREATED, common.SCHEDULED} {
		t.Run(queued+" busy", func(t *testing.T) {
			taskID, ingestor := seed(t, queued, true)
			useRunLocks(t, func(string, string) (forkrun.Lock, error) { return fakeForkLock{acquire: false}, nil })
			ingestor.runDocumentTask = func(context.Context, *entity.IngestionTask) error {
				t.Error("the document ran without its lease")
				return nil
			}
			handle := deliver(ingestor, taskID)
			if got := taskStatus(t, taskID); got != queued || handle.inProgress.Load() != 1 || handle.acks.Load() != 0 || handle.nacks.Load() != 0 {
				t.Fatalf("status %s, inProgress %d, acks %d, nacks %d; want %s and only a renewal", got, handle.inProgress.Load(),
					handle.acks.Load(), handle.nacks.Load(), queued)
			}
			if !ingestor.claimTask(taskID) {
				t.Fatal("the delivery left a claim")
			}
		})
		t.Run(queued+" free", func(t *testing.T) {
			taskID, ingestor := seed(t, queued, true)
			atAcquire, released := "", 0
			useRunLocks(t, func(string, string) (forkrun.Lock, error) {
				return fakeForkLock{acquire: true, renew: true, released: &released,
					onAcquire: func() { atAcquire = taskStatus(t, taskID) }}, nil
			})
			atRun := ""
			ingestor.runDocumentTask = func(context.Context, *entity.IngestionTask) error {
				atRun = taskStatus(t, taskID)
				return nil
			}
			handle := deliver(ingestor, taskID)
			if atAcquire != queued || atRun != common.RUNNING || released != 1 || handle.acks.Load() != 1 {
				t.Fatalf("status at the lease %q, at the run %q, released %d, acks %d; want the lease before RUNNING",
					atAcquire, atRun, released, handle.acks.Load())
			}
		})
	}
	t.Run("COMPLETED busy", func(t *testing.T) {
		taskID, ingestor := seed(t, common.COMPLETED, true)
		useRunLocks(t, func(string, string) (forkrun.Lock, error) { return fakeForkLock{acquire: false}, nil })
		handle := deliver(ingestor, taskID)
		if handle.inProgress.Load() != 1 || handle.acks.Load() != 0 || taskStatus(t, taskID) != common.COMPLETED {
			t.Fatalf("inProgress %d, acks %d; want a terminal task under a held lease renewed, not acked", handle.inProgress.Load(), handle.acks.Load())
		}
	})
	t.Run("COMPLETED free", func(t *testing.T) {
		taskID, ingestor := seed(t, common.COMPLETED, true)
		released := 0
		useRunLocks(t, func(string, string) (forkrun.Lock, error) {
			return fakeForkLock{acquire: true, renew: true, released: &released}, nil
		})
		handle := deliver(ingestor, taskID)
		if handle.acks.Load() != 1 || released != 1 {
			t.Fatalf("acks %d, released %d; want acked with the lease released once", handle.acks.Load(), released)
		}
	})
	t.Run("not a fork dataset", func(t *testing.T) {
		taskID, ingestor := seed(t, common.SCHEDULED, false)
		locks := 0
		useRunLocks(t, func(string, string) (forkrun.Lock, error) {
			locks++
			return fakeForkLock{acquire: false}, nil
		})
		ran := false
		ingestor.runDocumentTask = func(context.Context, *entity.IngestionTask) error {
			ran = true
			return nil
		}
		handle := deliver(ingestor, taskID)
		if locks != 0 || !ran || handle.acks.Load() != 1 {
			t.Fatalf("locks %d, ran %v, acks %d; want an unleased run", locks, ran, handle.acks.Load())
		}
	})
	t.Run("profile read fails", func(t *testing.T) {
		taskID, ingestor := seed(t, common.COMPLETED, false)
		if err := dao.DB.Migrator().DropTable(&entity.ForkDatasetProfile{}); err != nil {
			t.Fatal(err)
		}
		handle := deliver(ingestor, taskID)
		if handle.nacks.Load() != 1 || handle.acks.Load() != 0 || taskStatus(t, taskID) != common.COMPLETED {
			t.Fatalf("nacks %d, acks %d; want a nack with nothing written", handle.nacks.Load(), handle.acks.Load())
		}
	})
}

// exclusiveForkLocks are run-lease locks that exclude each other per document,
// as Kvrocks does.
type exclusiveForkLocks struct {
	mu   sync.Mutex
	held map[string]string
	n    int
}

type exclusiveForkLock struct {
	locks      *exclusiveForkLocks
	doc, owner string
}

func (l exclusiveForkLock) AcquireWithin(context.Context) (bool, error) {
	l.locks.mu.Lock()
	defer l.locks.mu.Unlock()
	if _, busy := l.locks.held[l.doc]; busy {
		return false, nil
	}
	l.locks.held[l.doc] = l.owner
	return true, nil
}
func (l exclusiveForkLock) Renew(context.Context) bool { return true }
func (l exclusiveForkLock) Release(context.Context) bool {
	l.locks.mu.Lock()
	defer l.locks.mu.Unlock()
	if l.locks.held[l.doc] == l.owner {
		delete(l.locks.held, l.doc)
	}
	return true
}

// publishingQueue is the message queue the enqueue publishes to; nothing else
// of it is used.
type publishingQueue struct {
	engine.MessageQueue
	mu        sync.Mutex
	published []string
}

func (q *publishingQueue) PublishTask(_ string, payload []byte) error {
	var msg common.TaskMessage
	if err := json.Unmarshal(payload, &msg); err != nil {
		return err
	}
	q.mu.Lock()
	defer q.mu.Unlock()
	q.published = append(q.published, msg.TaskID)
	return nil
}

// deliveringAdmitter delivers a queued task while the request holds its
// guard, then admits every document.
type deliveringAdmitter struct {
	deliver func()
}

func (a deliveringAdmitter) Admit(_ context.Context, req visioncanonical.AdmitRequest) (*visioncanonical.AdmitResult, error) {
	a.deliver()
	out := &visioncanonical.AdmitResult{RequestID: req.RequestID}
	for _, d := range req.Documents {
		out.Verdicts = append(out.Verdicts, visioncanonical.AdmitVerdict{DocID: d.Scope.DocID, Refused: []string{}})
	}
	return out, nil
}

type batchModels struct{}

func (batchModels) VisionConfig(_ context.Context, _, ref string) (visioncanonical.VisionModelConfig, error) {
	return visioncanonical.VisionModelConfig{Ref: ref, ModelType: visioncanonical.VisionModelType}, nil
}
func (batchModels) Image2TextConfig(context.Context, string, string) (visioncanonical.ChatModelConfig, error) {
	return visioncanonical.ChatModelConfig{}, fmt.Errorf("the admission fixture has no VLM model")
}

func (batchModels) ImageDefaultConfig(context.Context, string, *string, string) (visioncanonical.ChatModelConfig, error) {
	return visioncanonical.ChatModelConfig{}, fmt.Errorf("the admission fixture has no image model")
}

func (batchModels) ChatConfig(_ context.Context, _, ref string) (visioncanonical.ChatModelConfig, error) {
	return visioncanonical.ChatModelConfig{Ref: ref, ModelType: visioncanonical.ChatModelType}, nil
}
func (batchModels) EmbeddingConfig(context.Context, string, string) (visioncanonical.IndexModelConfig, error) {
	return visioncanonical.IndexModelConfig{ModelType: "embedding"}, nil
}

// TestForkBatchReparseKeepsAQueuedDeliveryWaiting pins A1 with v2.1 review #1's
// scenario: an E2 re-parse (ChunkService.Parse, the real PrepareForkReparse
// and StartParseDocuments) of documents A (completed) and B (a SCHEDULED
// task). A delivery of B's task during the admission meets the request's lease
// and leaves B's task SCHEDULED; the request then purges and re-queues both,
// superseding B's queued run.
func TestForkBatchReparseKeepsAQueuedDeliveryWaiting(t *testing.T) {
	db := testutil.SetupTestDB(t)
	t.Cleanup(testutil.ReplaceDBForTest(t, db))
	tenantID, kbID, docA, taskA := testutil.SeedTestData(t, db, testutil.WithDocID("doc-a"), testutil.WithTaskID("task-a"))
	// The parse route's permission check needs the tenant's owner (the fork
	// convention: the owner's user id is the tenant id).
	if err := db.AutoMigrate(&entity.UserTenant{}); err != nil {
		t.Fatal(err)
	}
	ownerStatus := string(entity.StatusValid)
	var owners int64
	if err := db.Model(&entity.UserTenant{}).Where("user_id = ? AND tenant_id = ?", tenantID, tenantID).Count(&owners).Error; err != nil {
		t.Fatal(err)
	}
	if owners == 0 {
		if err := db.Create(&entity.UserTenant{ID: tenantID + "-owner", UserID: tenantID, TenantID: tenantID, Role: "owner",
			InvitedBy: tenantID, Status: &ownerStatus}).Error; err != nil {
			t.Fatal(err)
		}
	}
	// The dataset's own owner, which the permission policy requires of every
	// resource it authorizes.
	if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", kbID).Update("created_by", tenantID).Error; err != nil {
		t.Fatal(err)
	}
	const source = "%PDF-1.7 batch"
	runCount, runB := 1, "run-task-b"
	nameB, locationB := "b.pdf", "doc_store/doc-b"
	for _, row := range []any{
		&entity.ForkDatasetProfile{KbID: kbID, Profile: entity.ForkProfileV1},
		&entity.Document{ID: "doc-b", KbID: kbID, Name: &nameB, Location: &locationB, ParserID: "naive", ParserConfig: entity.JSONMap{},
			Status: testutil.StrPtr("1"), Type: "pdf"},
		&entity.PipelineOperationLog{ID: runB, DocumentID: "doc-b", RunCount: &runCount, TenantID: tenantID, KbID: kbID,
			ParserID: "naive", TaskType: string(entity.PipelineTaskTypeParse), OperationStatus: string(entity.TaskStatusSchedule)},
		&entity.IngestionTask{ID: "task-b", UserID: tenantID, DocumentID: "doc-b", DatasetID: kbID, Status: common.SCHEDULED, PipelineLogID: &runB},
	} {
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	if err := db.Model(&entity.IngestionTask{}).Where("id = ?", taskA).Update("status", common.COMPLETED).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Model(&entity.Document{}).Where("id IN ?", []string{docA, "doc-b"}).Update("size", len(source)).Error; err != nil {
		t.Fatal(err)
	}
	objects := storage.NewMemoryStorage()
	for _, location := range []string{"doc_store/" + docA, locationB} {
		if err := objects.Put(context.Background(), kbID, location, []byte(source)); err != nil {
			t.Fatal(err)
		}
	}

	// The document service's knowledge-compile publisher is a process global set
	// once; initialize it before the queue is replaced.
	documentpkg.NewDocumentService()
	queue := &publishingQueue{}
	previousQueue := engine.GetMessageQueueEngine()
	engine.SetMessageQueueEngine(queue)
	t.Cleanup(func() { engine.SetMessageQueueEngine(previousQueue) })
	locks := &exclusiveForkLocks{held: map[string]string{}}
	useRunLocks(t, func(docID, _ string) (forkrun.Lock, error) {
		locks.mu.Lock()
		defer locks.mu.Unlock()
		locks.n++
		return exclusiveForkLock{locks: locks, doc: docID, owner: fmt.Sprint(locks.n)}, nil
	})
	purger := &recordingPurger{}
	ingestor := newUnitIngestor("test-batch-delivery", 1)
	ingestor.runDocumentTask = func(context.Context, *entity.IngestionTask) error {
		t.Error("B's queued task ran during the request")
		return nil
	}
	handle := &fakeTaskHandle{msg: common.TaskMessage{TaskID: "task-b", TaskType: common.TaskTypeIngestionTask}}
	statusAfterDelivery := ""
	adm := &forkrun.Admissions{Store: forkrun.SQLStore{DB: db}, Objects: objects, Models: batchModels{},
		SourceAddress: func(_ context.Context, doc *entity.Document) (string, string, error) {
			return doc.KbID, *doc.Location, nil
		},
		Admitter: deliveringAdmitter{deliver: func() {
			ingestor.handleAndExecute(nil, handle)
			statusAfterDelivery = taskStatus(t, "task-b")
		}}}
	previousPurgers, previousAdmitters := forkrun.Purgers, forkrun.Admitters
	forkrun.Purgers = func() (forkrun.Purger, error) { return purger, nil }
	forkrun.Admitters = func() (*forkrun.Admissions, error) { return adm, nil }
	t.Cleanup(func() { forkrun.Purgers, forkrun.Admitters = previousPurgers, previousAdmitters })

	_, code, err := chunkpkg.NewChunkService().Parse(permission.WithIdentity(t.Context(), tenantID, tenantID), kbID, &servicepkg.ParseFileRequest{DocumentIDs: []string{docA, "doc-b"}})
	if code != common.CodeSuccess || err != nil {
		t.Fatalf("Parse = %v, %v", code, err)
	}
	if statusAfterDelivery != common.SCHEDULED || handle.inProgress.Load() != 1 || handle.acks.Load() != 0 || handle.nacks.Load() != 0 {
		t.Fatalf("B's delivery during the request: status %q, inProgress %d, acks %d, nacks %d; want it left SCHEDULED and renewed",
			statusAfterDelivery, handle.inProgress.Load(), handle.acks.Load(), handle.nacks.Load())
	}
	sort.Strings(purger.docs)
	if fmt.Sprint(purger.docs) != "[doc-a doc-b]" || len(queue.published) != 2 {
		t.Fatalf("purged %v, published %v; want both purged and enqueued once", purger.docs, queue.published)
	}
	if err := db.Where("id = ?", "task-b").First(&entity.IngestionTask{}).Error; err == nil {
		t.Fatal("B's queued task survived the re-parse")
	}
	var terminal entity.IngestionTaskLog
	if err := db.Where("pipeline_log_id = ? AND event_type = ?", runB, dao.EventTypeTerminal).First(&terminal).Error; err != nil ||
		terminal.Message != "Task superseded by a new parse request." {
		t.Fatalf("B's queued run terminal event = %+v, %v; want it superseded", terminal, err)
	}
	var queuedB entity.IngestionTask
	if err := db.Where("document_id = ?", "doc-b").First(&queuedB).Error; err != nil || queuedB.ID == "task-b" {
		t.Fatalf("B's new task = %+v, %v", queuedB, err)
	}
	if len(locks.held) != 0 {
		t.Fatalf("leases left %v", locks.held)
	}
}
