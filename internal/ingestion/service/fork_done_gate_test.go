package service

import (
	"context"
	"errors"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/ingestion/knowledge_compile"
	taskpkg "ragflow/internal/ingestion/task"
	"ragflow/internal/ingestion/testutil"
	"ragflow/internal/storage"
	"ragflow/internal/visioncanonical"

	"gorm.io/gorm"
)

// The ingestor's side of the DONE gate (P-RC267 U9 §3.1, §3.3; design §8
// P14-P22, P29-P32). Most cells replace runDocumentTask with a stand-in for a
// fork run that stages what runForkDocument stages (the enrichment row through
// createEnrichmentRow, a compile event, the vision stamp); the gate itself is
// the real task service on SQLite.

const gateDatasetGeneration = 4

// lifecycleSpy records the task service's lifecycle events.
type lifecycleSpy struct {
	mu   sync.Mutex
	logs []common.IngestionLog
}

func (s *lifecycleSpy) EmitIngestLog(_ context.Context, log common.IngestionLog) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.logs = append(s.logs, log)
}

func (s *lifecycleSpy) failed() []common.IngestionLog {
	s.mu.Lock()
	defer s.mu.Unlock()
	var out []common.IngestionLog
	for _, log := range s.logs {
		if log.Status == common.FAILED {
			out = append(out, log)
		}
	}
	return out
}

type doneGateFixture struct {
	db       *gorm.DB
	ingestor *Ingestor
	kbID     string
	docID    string
	taskID   string
	tenantID string
	compile  *knowledge_compile.FakeScheduler
	enrich   *recordingTaskPublisher
	events   *lifecycleSpy
	// stamps is the vision stamp of each run, in order; a run past the end
	// leaves none (a non-fork task).
	stamps []int32
	runs   int
	// before runs first in each run (the run's index); after runs once the
	// run staged its slots, and its error is the run's.
	before func(run int)
	after  func(run int) error
}

// newDoneGateFixture seeds a RUNNING task of a dataset at vision generation 4.
func newDoneGateFixture(t *testing.T, stamps ...int32) *doneGateFixture {
	t.Helper()
	db := testutil.SetupTestDB(t)
	t.Cleanup(testutil.ReplaceDBForTest(t, db))
	tenantID, kbID, docID, taskID := testutil.SeedTestData(t, db)
	if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", kbID).Update("vision_generation", gateDatasetGeneration).Error; err != nil {
		t.Fatal(err)
	}
	compile := knowledge_compile.NewFakeScheduler()
	previous := knowledge_compile.DefaultPublisher()
	knowledge_compile.SetScheduler(compile)
	t.Cleanup(func() { knowledge_compile.SetScheduler(previous) })
	f := &doneGateFixture{db: db, kbID: kbID, docID: docID, taskID: taskID, tenantID: tenantID, compile: compile,
		enrich: &recordingTaskPublisher{}, events: &lifecycleSpy{}, stamps: stamps}
	f.ingestor = newUnitIngestor("test-done-gate", 1, []string{"pdf"})
	f.ingestor.enrichmentPublisher = f.enrich
	f.ingestor.ingestionTaskSvc.SetEventEmitter(f.events)
	f.ingestor.runDocumentTask = f.run
	return f
}

// run stands in for runForkDocument: it stages the enrichment row (the real
// createEnrichmentRow), a compile event and the run's stamp.
func (f *doneGateFixture) run(ctx context.Context, task *entity.IngestionTask) error {
	i := f.runs
	f.runs++
	if f.before != nil {
		f.before(i)
	}
	var stamp int32 = gateDatasetGeneration
	if i < len(f.stamps) {
		stamp = f.stamps[i]
	}
	f.ingestor.createEnrichmentRow(ctx, task, task.DocumentID, &forkrun.Output{
		Enrichment: visioncanonical.PlanEnrichment{Enabled: true, ExpectedVersion: "7"}}, stamp)
	f.ingestor.stagePendingCompileEvent(task.ID, f.tenantID, &taskpkg.PipelineResult{CompiledVariants: []string{"tree"},
		CompiledTaskTypes: []string{"tree"}})
	if i < len(f.stamps) {
		f.ingestor.setPendingVisionStamp(task.ID, stamp)
	}
	if f.after != nil {
		return f.after(i)
	}
	return nil
}

func (f *doneGateFixture) task(t *testing.T) *entity.IngestionTask {
	t.Helper()
	var task entity.IngestionTask
	if err := f.db.First(&task, "id = ?", f.taskID).Error; err != nil {
		t.Fatal(err)
	}
	return &task
}

func (f *doneGateFixture) runTask(t *testing.T, ctx context.Context) bool {
	t.Helper()
	return f.ingestor.runTask(ctx, f.task(t))
}

func (f *doneGateFixture) status(t *testing.T) string {
	t.Helper()
	return f.task(t).Status
}

func (f *doneGateFixture) setStatus(t *testing.T, status string) {
	t.Helper()
	if err := f.db.Model(&entity.IngestionTask{}).Where("id = ?", f.taskID).Update("status", status).Error; err != nil {
		t.Fatal(err)
	}
}

// terminal is the run log's status and its terminal event messages.
func (f *doneGateFixture) terminal(t *testing.T) (string, []string) {
	t.Helper()
	var run entity.PipelineOperationLog
	if err := f.db.First(&run, "id = ?", "run-"+f.taskID).Error; err != nil {
		t.Fatal(err)
	}
	var messages []string
	if err := f.db.Model(&entity.IngestionTaskLog{}).Where("pipeline_log_id = ? AND event_type = ?", "run-"+f.taskID, dao.EventTypeTerminal).
		Pluck("message", &messages).Error; err != nil {
		t.Fatal(err)
	}
	return run.OperationStatus, messages
}

// slotsHold reports which of the run's three slots still hold the task.
func (f *doneGateFixture) slotsHold() (stamp, enrichment, compile bool) {
	e := f.ingestor
	e.pendingVisionStampMu.Lock()
	_, stamp = e.pendingVisionStamp[f.taskID]
	e.pendingVisionStampMu.Unlock()
	e.pendingEnrichmentMu.Lock()
	_, enrichment = e.pendingEnrichment[f.taskID]
	e.pendingEnrichmentMu.Unlock()
	e.compileEventsMu.Lock()
	_, compile = e.pendingCompileEvents[f.taskID]
	e.compileEventsMu.Unlock()
	return stamp, enrichment, compile
}

func (f *doneGateFixture) assertSlotsEmpty(t *testing.T, path string) {
	t.Helper()
	if stamp, enrichment, compile := f.slotsHold(); stamp || enrichment || compile {
		t.Fatalf("%s: slots hold the task: stamp %v, enrichment %v, compile %v; want none", path, stamp, enrichment, compile)
	}
}

// onTaskReads counts the queries of ingestion_task: locking (the gate's FOR
// UPDATE) and plain (GetTask) ones; fn, when set, runs before each locking one
// with its count.
func onTaskReads(t *testing.T, db *gorm.DB, fn func(tx *gorm.DB, locking int)) (locking, plain func() int) {
	t.Helper()
	var mu sync.Mutex
	var nLocking, nPlain int
	name := "test:task-reads:" + t.Name()
	if err := db.Callback().Query().Before("gorm:query").Register(name, func(tx *gorm.DB) {
		if tx.Statement.Table != "ingestion_task" {
			return
		}
		mu.Lock()
		_, isLocking := tx.Statement.Clauses["FOR"]
		if isLocking {
			nLocking++
		} else {
			nPlain++
		}
		n := nLocking
		mu.Unlock()
		if isLocking && fn != nil {
			fn(tx, n)
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Callback().Query().Remove(name) })
	get := func(p *int) func() int {
		return func() int {
			mu.Lock()
			defer mu.Unlock()
			return *p
		}
	}
	return get(&nLocking), get(&nPlain)
}

// P14 (stand-in run): a stamped run at the dataset's generation completes: the
// DONE log, the compile event and the enrichment row are published.
func TestStampedRunCompletesAndPublishes(t *testing.T) {
	f := newDoneGateFixture(t, gateDatasetGeneration)
	if !f.runTask(t, context.Background()) {
		t.Fatal("runTask = false; want the task settled")
	}
	status, messages := f.terminal(t)
	if f.status(t) != common.COMPLETED || status != string(entity.TaskStatusDone) || len(messages) != 1 || messages[0] != "Task completed." {
		t.Fatalf("task %s, run log %s %v; want COMPLETED and the DONE log", f.status(t), status, messages)
	}
	if f.compile.PublishedCount() != 1 || len(f.enrich.sent()) != 1 {
		t.Fatalf("compile publishes %d, enrichment publishes %d; want one each", f.compile.PublishedCount(), len(f.enrich.sent()))
	}
	f.assertSlotsEmpty(t, "completion")
}

// P20: a task without a stamp (not a fork run) completes through MarkCompleted,
// whatever the dataset's vision generation; the gate would refuse it at 0.
func TestUnstampedTaskCompletesWithoutTheGate(t *testing.T) {
	f := newDoneGateFixture(t)
	locking, _ := onTaskReads(t, f.db, nil)
	if !f.runTask(t, context.Background()) || f.status(t) != common.COMPLETED || locking() != 0 {
		t.Fatalf("task %s, gate reads %d; want COMPLETED without the gate", f.status(t), locking())
	}
}

// P15 (stand-in run) and P16: a run stamped 3 under a dataset at 4: one gate
// call (a second try would find the row COMPLETED, seeded at its read, and
// complete it), the task FAILED with the re-parse text in its event and the
// FAIL log, no "Task completed.", nothing published.
func TestMismatchFailsTheTaskOnce(t *testing.T) {
	f := newDoneGateFixture(t, 3)
	locking, _ := onTaskReads(t, f.db, func(tx *gorm.DB, n int) {
		if n == 2 {
			if err := tx.Session(&gorm.Session{NewDB: true}).Exec("UPDATE ingestion_task SET status = ? WHERE id = ?", common.COMPLETED, f.taskID).Error; err != nil {
				t.Error(err)
			}
		}
	})
	if !f.runTask(t, context.Background()) {
		t.Fatal("runTask = false; want FAILED written")
	}
	if locking() != 1 {
		t.Fatalf("gate calls %d; want one (the mismatch is permanent)", locking())
	}
	status, messages := f.terminal(t)
	if f.status(t) != common.FAILED || status != string(entity.TaskStatusFail) || len(messages) != 1 || messages[0] != visionGenerationChangedMessage {
		t.Fatalf("task %s, run log %s %v; want FAILED and the FAIL log with the re-parse text", f.status(t), status, messages)
	}
	if failed := f.events.failed(); len(failed) != 1 || failed[0].ErrorInfo != visionGenerationChangedMessage {
		t.Fatalf("failed events %+v; want one carrying the re-parse text", failed)
	}
	if f.compile.PublishedCount() != 0 || len(f.enrich.sent()) != 0 {
		t.Fatalf("compile publishes %d, enrichment publishes %d; want none", f.compile.PublishedCount(), len(f.enrich.sent()))
	}
	f.assertSlotsEmpty(t, "mismatch")
}

// P29: the gate fails twice with a transient error and refuses on the third
// try, where backoff returns the refusal still wrapped in its PermanentError:
// errors.Is still finds it, and the task is FAILED as a mismatch.
func TestMismatchOnTheLastTryFailsTheTask(t *testing.T) {
	f := newDoneGateFixture(t, 3)
	transient := errors.New("injected lock wait timeout")
	locking, _ := onTaskReads(t, f.db, func(tx *gorm.DB, n int) {
		if n <= 2 {
			_ = tx.AddError(transient)
		}
	})
	if !f.runTask(t, context.Background()) || locking() != 3 {
		t.Fatalf("runTask false or gate calls %d; want FAILED written after three tries", locking())
	}
	if _, messages := f.terminal(t); f.status(t) != common.FAILED || len(messages) != 1 || messages[0] != visionGenerationChangedMessage {
		t.Fatalf("task %s, terminal %v; want FAILED as a mismatch", f.status(t), messages)
	}
}

// renewableLock is a run lease whose renewal can be stopped.
type renewableLock struct{ renew atomic.Bool }

func (l *renewableLock) AcquireWithin(context.Context) (bool, error) { return true, nil }
func (l *renewableLock) Renew(context.Context) bool                  { return l.renew.Load() }
func (l *renewableLock) Release(context.Context) bool                { return true }

// P17: the run's lease lapses inside the gate, after its knowledgebase read:
// the mismatch is returned, but the task is left RUNNING for redelivery, with
// no FAIL log and nothing published.
func TestMismatchAfterALostLeaseLeavesTheTask(t *testing.T) {
	f := newDoneGateFixture(t, 3)
	// The lapse cancels the gate's transaction, and database/sql discards a
	// cancelled transaction's connection; the fixture's in-memory database
	// lives only while a connection is open, so an idle one is held.
	sqlDB, err := f.db.DB()
	if err != nil {
		t.Fatal(err)
	}
	sqlDB.SetMaxOpenConns(2)
	anchor, err := sqlDB.Conn(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	defer anchor.Close()
	lock := &renewableLock{}
	lock.renew.Store(true)
	held, release, err := forkrun.HoldLease(context.Background(), lock, 30*time.Millisecond, 10*time.Millisecond)
	if err != nil {
		t.Fatal(err)
	}
	defer release()
	name := "test:lapse-after-kb-read"
	if err := f.db.Callback().Query().After("gorm:query").Register(name, func(tx *gorm.DB) {
		if _, locking := tx.Statement.Clauses["FOR"]; !locking || tx.Statement.Table != "knowledgebase" {
			return
		}
		lock.renew.Store(false)
		select {
		case <-held.Done():
		case <-time.After(2 * time.Second):
			t.Error("the lease did not lapse")
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = f.db.Callback().Query().Remove(name) })
	if f.runTask(t, held) {
		t.Fatal("runTask = true; want the task left for redelivery")
	}
	status, messages := f.terminal(t)
	if f.status(t) != common.RUNNING || status == string(entity.TaskStatusFail) || len(messages) != 0 {
		t.Fatalf("task %s, run log %s %v; want RUNNING and no terminal log", f.status(t), status, messages)
	}
	if f.compile.PublishedCount() != 0 || len(f.enrich.sent()) != 0 {
		t.Fatal("a run with a lost lease published")
	}
	f.assertSlotsEmpty(t, "lost lease")
}

// P18: the mismatch's FAILED write fails: Nack, the task RUNNING; the
// redelivery's run stamps afresh, at the dataset's generation, and completes.
func TestMismatchWithAFailedWriteIsRedelivered(t *testing.T) {
	f := newDoneGateFixture(t, 3, gateDatasetGeneration)
	f.setStatus(t, common.SCHEDULED)
	var refuse atomic.Bool
	refuse.Store(true)
	injected := errors.New("injected FAILED write failure")
	name := "test:refuse-failed-write"
	if err := f.db.Callback().Update().Before("gorm:update").Register(name, func(tx *gorm.DB) {
		if updates, ok := tx.Statement.Dest.(map[string]any); ok && tx.Statement.Table == "ingestion_task" &&
			updates["status"] == common.FAILED && refuse.Load() {
			_ = tx.AddError(injected)
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = f.db.Callback().Update().Remove(name) })
	first := &fakeTaskHandle{msg: common.TaskMessage{TaskID: f.taskID, TaskType: common.TaskTypeIngestionTask}}
	f.ingestor.handleAndExecute(first)
	if first.acks.Load() != 0 || first.nacks.Load() != 1 || f.status(t) != common.RUNNING {
		t.Fatalf("first delivery: acks %d nacks %d task %s; want a Nack and RUNNING", first.acks.Load(), first.nacks.Load(), f.status(t))
	}
	f.assertSlotsEmpty(t, "failed FAILED write")
	refuse.Store(false)
	second := &fakeTaskHandle{msg: common.TaskMessage{TaskID: f.taskID, TaskType: common.TaskTypeIngestionTask}}
	f.ingestor.handleAndExecute(second)
	if f.runs != 2 || second.acks.Load() != 1 || f.status(t) != common.COMPLETED {
		t.Fatalf("redelivery: runs %d acks %d task %s; want the fresh stamp completed and acked", f.runs, second.acks.Load(), f.status(t))
	}
}

// P19: after the run's failure, a completion failure, the mismatch and a panic,
// none of the three slots holds the task.
func TestRunSlotsAreEmptyAfterEveryEnd(t *testing.T) {
	t.Run("run failure", func(t *testing.T) {
		f := newDoneGateFixture(t, gateDatasetGeneration)
		f.after = func(int) error { return errors.New("run failed") }
		f.runTask(t, context.Background())
		f.assertSlotsEmpty(t, "run failure")
	})
	t.Run("completion failure", func(t *testing.T) {
		f := newDoneGateFixture(t, gateDatasetGeneration)
		locking, _ := onTaskReads(t, f.db, func(tx *gorm.DB, _ int) { _ = tx.AddError(errors.New("injected lock wait timeout")) })
		if f.runTask(t, context.Background()) || locking() != 3 {
			t.Fatalf("gate calls %d; want three failed tries and runTask false", locking())
		}
		f.assertSlotsEmpty(t, "completion failure")
		if f.compile.PublishedCount() != 0 || len(f.enrich.sent()) != 0 {
			t.Fatal("a failed completion published")
		}
	})
	t.Run("mismatch", func(t *testing.T) {
		f := newDoneGateFixture(t, 3)
		f.runTask(t, context.Background())
		f.assertSlotsEmpty(t, "mismatch")
	})
	t.Run("panic", func(t *testing.T) {
		f := newDoneGateFixture(t, gateDatasetGeneration)
		f.setStatus(t, common.SCHEDULED)
		f.after = func(int) error { panic("injected run panic") }
		f.ingestor.handleAndExecute(&fakeTaskHandle{msg: common.TaskMessage{TaskID: f.taskID, TaskType: common.TaskTypeIngestionTask}})
		if f.runs != 1 {
			t.Fatalf("runs %d; want the run to have panicked once", f.runs)
		}
		f.assertSlotsEmpty(t, "panic")
	})
}

// P21: the fork twin of complete_task_not_found_test: a stamped task whose row
// is gone is tried three times and ends ErrTaskNotFound.
func TestStampedCompletionOfAMissingTaskRetries(t *testing.T) {
	f := newDoneGateFixture(t)
	locking, _ := onTaskReads(t, f.db, nil)
	stamp := int32(gateDatasetGeneration)
	if err := f.ingestor.completeTask(t.Context(), "task-gone", &stamp); !errors.Is(err, common.ErrTaskNotFound) || locking() != 3 {
		t.Fatalf("completeTask = %v after %d gate calls; want ErrTaskNotFound after three", err, locking())
	}
}

// P31: a row reset to CREATED or SCHEDULED while the run went on (a retry
// after this run lost the task): one gate call, no settleToTerminal read,
// runTask false and a Nack by the row's status, the row unchanged.
func TestUnstartedRowAtCompletionIsLeftAlone(t *testing.T) {
	for _, status := range []string{common.CREATED, common.SCHEDULED} {
		t.Run(status, func(t *testing.T) {
			f := newDoneGateFixture(t, gateDatasetGeneration)
			locking, plain := onTaskReads(t, f.db, nil)
			var plainBefore int
			f.after = func(int) error {
				f.setStatus(t, status)
				plainBefore = plain()
				return nil
			}
			if f.runTask(t, context.Background()) {
				t.Fatal("runTask = true; want false")
			}
			if locking() != 1 || plain() != plainBefore {
				t.Fatalf("gate calls %d, plain task reads after the run %d; want one and none (no settleToTerminal)", locking(), plain()-plainBefore)
			}
			if terminal, ok := f.ingestor.safeGetTerminal(t.Context(), f.taskID); !ok || terminal || f.status(t) != status {
				t.Fatalf("settle (terminal %v, read %v), task %s; want a Nack and %s unchanged", terminal, ok, f.status(t), status)
			}
			if f.compile.PublishedCount() != 0 || len(f.enrich.sent()) != 0 {
				t.Fatal("a reset task's run published")
			}
		})
	}
}

// P32: the mismatch sets the document's progress to -1 before the FAILED
// write (read inside that write).
func TestMismatchMarksTheDocumentFailedFirst(t *testing.T) {
	f := newDoneGateFixture(t, 3)
	f.after = func(int) error {
		return f.db.Model(&entity.Document{}).Where("id = ?", f.docID).Update("progress", 1).Error
	}
	var seen []float64
	name := "test:progress-at-failed-write"
	if err := f.db.Callback().Update().Before("gorm:update").Register(name, func(tx *gorm.DB) {
		if updates, ok := tx.Statement.Dest.(map[string]any); ok && tx.Statement.Table == "ingestion_task" && updates["status"] == common.FAILED {
			var progress []float64
			if err := tx.Session(&gorm.Session{NewDB: true}).Model(&entity.Document{}).Where("id = ?", f.docID).Pluck("progress", &progress).Error; err != nil {
				t.Error(err)
			}
			seen = append(seen, progress...)
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = f.db.Callback().Update().Remove(name) })
	if !f.runTask(t, context.Background()) {
		t.Fatal("runTask = false")
	}
	if len(seen) != 1 || seen[0] != -1 {
		t.Fatalf("document progress at the FAILED write %v; want -1", seen)
	}
}

// generationVision records the generations of the vision deletes.
type generationVision struct {
	forkrun.VisionLifecycle
	mu        sync.Mutex
	deletedAt []int64
}

func (v *generationVision) VisionDocumentImageIDs(context.Context, string, string, int64, string) ([]string, error) {
	return nil, nil
}
func (v *generationVision) DeleteVisionDocumentPoints(_ context.Context, _, _ string, generation int64, _ string) (int, error) {
	v.mu.Lock()
	defer v.mu.Unlock()
	v.deletedAt = append(v.deletedAt, generation)
	return 1, nil
}

// sweepAfterRun makes the fixture's document a fork document with counts
// 3/30 and a ledger row stamped like the run (what the run left).
func sweepAfterRun(t *testing.T, f *doneGateFixture, ledgerGeneration int32) {
	t.Helper()
	useFreeVGKeys(t)
	for _, step := range []func() error{
		func() error {
			return f.db.Create(&entity.ForkDatasetProfile{KbID: f.kbID, Profile: entity.ForkProfileV1}).Error
		},
		func() error {
			return f.db.Model(&entity.Document{}).Where("id = ?", f.docID).Updates(map[string]any{"chunk_num": 3, "token_num": 30}).Error
		},
		func() error {
			return f.db.Create(&entity.Task{ID: "range-" + f.docID, DocID: f.docID, Progress: 1, VisionGeneration: ledgerGeneration}).Error
		},
	} {
		if err := step(); err != nil {
			t.Fatal(err)
		}
	}
}

// sweepNow sweeps with the real purger and a vision store that records the
// generations of its deletes.
func sweepNow(t *testing.T, f *doneGateFixture) *generationVision {
	t.Helper()
	vision := &generationVision{}
	purger := forkrun.EnginePurger{DB: f.db, Engine: &openPurgeEngine{}, Objects: storage.NewMemoryStorage(), Vision: vision}
	sweepIngestor(t, purger).sweepForkPurges(f.db)
	return vision
}

// P22: a mismatched run's document is a sweep candidate (FAILED + ledger); the
// sweep zeroes its counts and deletes its points at the run's and the
// dataset's generation.
func TestMismatchedRunIsSwept(t *testing.T) {
	f := newDoneGateFixture(t, 3)
	sweepAfterRun(t, f, 3)
	if !f.runTask(t, context.Background()) || f.status(t) != common.FAILED {
		t.Fatalf("task %s; want FAILED", f.status(t))
	}
	vision := sweepNow(t, f)
	if chunks, tokens := docCounts(t, f.db, f.docID); chunks != 0 || tokens != 0 {
		t.Fatalf("document counts %d/%d after the sweep; want 0/0", chunks, tokens)
	}
	if len(vision.deletedAt) != 2 || vision.deletedAt[0] != gateDatasetGeneration || vision.deletedAt[1] != 3 {
		t.Fatalf("points deleted at %v; want [4 3]", vision.deletedAt)
	}
	if ledgerRows(t, f.db, f.docID) != 0 {
		t.Fatal("the sweep kept the ledger")
	}
}

// P30: a stamped run whose task was moved to STOPPING settles STOPPED through
// settleToTerminal at either generation (Acked by the status); the mismatched
// one is then swept at the run's and the dataset's generation.
func TestStoppingRunSettlesStoppedAndIsSwept(t *testing.T) {
	for name, stamp := range map[string]int32{"equal": gateDatasetGeneration, "different": 3} {
		t.Run(name, func(t *testing.T) {
			f := newDoneGateFixture(t, stamp)
			sweepAfterRun(t, f, stamp)
			f.after = func(int) error {
				f.setStatus(t, common.STOPPING)
				return nil
			}
			if !f.runTask(t, context.Background()) || f.status(t) != common.STOPPED {
				t.Fatalf("task %s; want STOPPED", f.status(t))
			}
			if terminal, ok := f.ingestor.safeGetTerminal(t.Context(), f.taskID); !ok || !terminal {
				t.Fatal("a STOPPED task must be acked")
			}
			vision := sweepNow(t, f)
			want := []int64{gateDatasetGeneration}
			if stamp != gateDatasetGeneration {
				want = append(want, int64(stamp))
			}
			if len(vision.deletedAt) != len(want) || vision.deletedAt[0] != want[0] || (len(want) == 2 && vision.deletedAt[1] != want[1]) {
				t.Fatalf("points deleted at %v; want %v", vision.deletedAt, want)
			}
		})
	}
}

// P14 and P15 on the real fork run (runForkDocument, forkrun.Runner): the
// stamp is the run's ProfileSnapshot generation; a bump during the run fails
// the task at completion and publishes nothing.
func TestForkRunThroughTheGate(t *testing.T) {
	for name, bump := range map[string]bool{"equal": false, "bumped during the run": true} {
		t.Run(name, func(t *testing.T) {
			sidecar := &redeliverySidecar{canonical: recordedForkResult(t),
				enrichment: visioncanonical.PlanEnrichment{Enabled: true, ExpectedVersion: "7", VisionForDoc: true}}
			f := newRedeliveryFixture(t, sidecar)
			if err := f.db.Model(&entity.Knowledgebase{}).Where("id = ?", f.kbID).Update("vision_generation", 4).Error; err != nil {
				t.Fatal(err)
			}
			if bump {
				sidecar.onIndex = func() {
					if err := f.db.Model(&entity.Knowledgebase{}).Where("id = ?", f.kbID).Update("vision_generation", 5).Error; err != nil {
						t.Error(err)
					}
				}
			}
			publisher := &recordingTaskPublisher{}
			f.ingestor.enrichmentPublisher = publisher
			handle := &fakeTaskHandle{msg: common.TaskMessage{TaskID: f.taskID, TaskType: common.TaskTypeIngestionTask}}
			f.ingestor.handleAndExecute(handle)
			var task entity.IngestionTask
			if err := f.db.First(&task, "id = ?", f.taskID).Error; err != nil {
				t.Fatal(err)
			}
			var messages []string
			if err := f.db.Model(&entity.IngestionTaskLog{}).Where("pipeline_log_id = ? AND event_type = ?", *task.PipelineLogID, dao.EventTypeTerminal).
				Pluck("message", &messages).Error; err != nil {
				t.Fatal(err)
			}
			wantStatus, wantMessage, wantPublished := common.COMPLETED, "Task completed.", 1
			if bump {
				wantStatus, wantMessage, wantPublished = common.FAILED, visionGenerationChangedMessage, 0
			}
			if handle.acks.Load() != 1 || task.Status != wantStatus || len(messages) != 1 || messages[0] != wantMessage ||
				len(publisher.sent()) != wantPublished {
				t.Fatalf("acks %d, task %s, terminal %v, enrichment publishes %d; want 1, %s, [%s], %d", handle.acks.Load(), task.Status,
					messages, len(publisher.sent()), wantStatus, wantMessage, wantPublished)
			}
		})
	}
}
