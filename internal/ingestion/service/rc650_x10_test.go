package service

import (
	"context"
	"errors"
	"strings"
	"sync"
	"testing"

	"go.uber.org/zap"
	"go.uber.org/zap/zapcore"
	"go.uber.org/zap/zaptest/observer"
	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/knowledge_compile"
	"ragflow/internal/ingestion/testutil"
)

// RC-650 X10 P10.5, remapped by RC-649 U7b: the completion's doc_completed is
// enqueued in the completion transaction, so a failing enqueue fails the
// completion instead of being logged and lost.

// failingPublisher refuses every transactional enqueue and counts the attempts.
type failingPublisher struct {
	*knowledge_compile.FakeScheduler
	mu       sync.Mutex
	attempts int
	events   []string // "<eventType>/<docID>" per attempt
}

var errPublishRefused = errors.New("backlog append refused")

func (p *failingPublisher) EnqueueTx(_ *gorm.DB, _, _ string, entries []knowledge_compile.BacklogEntry, _ knowledge_compile.EnqueueOptions) (func(), error) {
	p.mu.Lock()
	defer p.mu.Unlock()
	p.attempts++
	for _, entry := range entries {
		p.events = append(p.events, entry.EventType+"/"+entry.DocID)
	}
	return func() {}, errPublishRefused
}

func (p *failingPublisher) attemptCount() int {
	p.mu.Lock()
	defer p.mu.Unlock()
	return p.attempts
}

// TestRC650X10P105_EnqueueFailureFailsTheCompletion drives a finished run whose
// completion's enqueue fails: the enqueue is part of the completion
// transaction, so the task stays RUNNING, every backoff try attempts the
// enqueue, the staged event is cleared and the failure is logged (RC-649 U7b).
func TestRC650X10P105_EnqueueFailureFailsTheCompletion(t *testing.T) {
	db := testutil.SetupTestDB(t)
	cleanup := testutil.ReplaceDBForTest(t, db)
	defer cleanup()
	_, _, docID, taskID := testutil.SeedTestData(t, db, testutil.WithPipelineID("flow-1"))

	pub := &failingPublisher{FakeScheduler: knowledge_compile.NewFakeScheduler()}
	previousScheduler := knowledge_compile.DefaultPublisher()
	knowledge_compile.SetScheduler(pub)
	// common.Error reads the logger's level, so it is initialised first.
	previousLogger := common.Logger
	common.InitLogger("info", common.FileOutput{}, "")
	core, logs := observer.New(zapcore.DebugLevel)
	common.Logger = zap.New(core)
	t.Cleanup(func() {
		knowledge_compile.SetScheduler(previousScheduler)
		common.Logger = previousLogger
	})

	ingestor := newUnitIngestor("test", 1)
	ingestor.runDocumentTask = func(ctx context.Context, task *entity.IngestionTask) error {
		stageCompileEvent(ingestor, task.ID)
		return nil
	}
	task := &entity.IngestionTask{ID: taskID, DocumentID: docID, DatasetID: "kb-1", Status: common.RUNNING}

	if ingestor.runTask(t.Context(), task) {
		t.Fatal("runTask = true, want false: a failed enqueue fails the completion")
	}

	stored, err := dao.NewIngestionTaskDAO().GetByID(t.Context(), db, taskID)
	if err != nil {
		t.Fatalf("load task: %v", err)
	}
	if stored.Status != common.RUNNING {
		t.Fatalf("task status = %s, want RUNNING: the completion rolled back", stored.Status)
	}
	if got := pub.attemptCount(); got != 3 {
		t.Fatalf("enqueue attempts = %d, want 3 (one per backoff try)", got)
	}
	if want := string(knowledge_compile.EventTypeCompleted) + "/" + docID; pub.events[0] != want {
		t.Fatalf("enqueued %q, want %q", pub.events[0], want)
	}
	if compileSlotHolds(ingestor, taskID) {
		t.Fatal("staged compile event still held after the failed completion, want it cleared")
	}
	failed := logs.FilterMessageSnippet("COMPLETE-ENQUEUE-FAILED").All()
	if len(failed) == 0 || !strings.Contains(failed[0].Message, errPublishRefused.Error()) {
		t.Fatalf("logs = %+v, want a COMPLETE-ENQUEUE-FAILED line naming the enqueue error", logs.All())
	}
}
