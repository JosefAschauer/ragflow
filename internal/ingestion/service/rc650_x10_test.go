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

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/knowledge_compile"
	"ragflow/internal/ingestion/testutil"
)

// RC-650 X10 P10.5: a doc_completed publish that fails after DONE is logged
// and lost; nothing retries it.

// failingPublisher refuses every doc event and counts the attempts.
type failingPublisher struct {
	*knowledge_compile.FakeScheduler
	mu       sync.Mutex
	attempts int
	events   []string // "<eventType>/<docID>" per attempt
}

var errPublishRefused = errors.New("backlog append refused")

func (p *failingPublisher) Publish(_ context.Context, _, _, docID, eventType string, _, _ []string) error {
	p.mu.Lock()
	defer p.mu.Unlock()
	p.attempts++
	p.events = append(p.events, eventType+"/"+docID)
	return errPublishRefused
}

func (p *failingPublisher) attemptCount() int {
	p.mu.Lock()
	defer p.mu.Unlock()
	return p.attempts
}

// TestRC650X10P105_PublishFailureIsLoggedNotRetried drives a completed run
// whose compile publish fails: the task stays COMPLETED, the publish is tried
// once, the staged event is gone and the failure is logged as a warning.
func TestRC650X10P105_PublishFailureIsLoggedNotRetried(t *testing.T) {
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

	if !ingestor.runTask(t.Context(), task) {
		t.Fatal("runTask = false, want true: a failed publish does not undo DONE")
	}

	stored, err := dao.NewIngestionTaskDAO().GetByID(t.Context(), db, taskID)
	if err != nil {
		t.Fatalf("load task: %v", err)
	}
	if stored.Status != common.COMPLETED {
		t.Fatalf("task status = %s, want COMPLETED", stored.Status)
	}
	if got := pub.attemptCount(); got != 1 {
		t.Fatalf("publish attempts = %d, want exactly 1", got)
	}
	if want := string(knowledge_compile.EventTypeCompleted) + "/" + docID; pub.events[0] != want {
		t.Fatalf("published %q, want %q", pub.events[0], want)
	}
	if compileSlotHolds(ingestor, taskID) {
		t.Fatal("staged compile event still held after the failed publish, want it gone")
	}
	warned := logs.FilterLevelExact(zapcore.WarnLevel).FilterMessageSnippet("publish doc_completed for " + docID).All()
	if len(warned) != 1 || !strings.Contains(warned[0].Message, errPublishRefused.Error()) {
		t.Fatalf("warnings = %+v, want one naming %s and the publish error", logs.All(), docID)
	}

	// Nothing is left for a later pass to retry.
	ingestor.publishPendingCompileEvent(t.Context(), task)
	if got := pub.attemptCount(); got != 1 {
		t.Fatalf("publish attempts after a second pass = %d, want still 1", got)
	}
}
