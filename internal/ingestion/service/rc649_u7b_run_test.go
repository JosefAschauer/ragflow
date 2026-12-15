package service

import (
	"context"
	"database/sql"
	"errors"
	"reflect"
	"sync"
	"sync/atomic"
	"testing"

	"go.uber.org/zap"
	"go.uber.org/zap/zapcore"
	"go.uber.org/zap/zaptest/observer"
	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/engine"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/knowledge_compile"
	taskpkg "ragflow/internal/ingestion/task"
	"ragflow/internal/ingestion/testutil"
)

// RC-649 U7b (design B2, B7 P5-P6c, N1, N2, E1, P8a-d, P11): runTask enqueues
// the completion's doc_completed in the completion's transaction, and a
// successful stale delete is followed by the non-re-arming D, C pair. The cells
// run the production scheduler (sqlite) on the fixture's database.

const (
	u7bCompleted = string(knowledge_compile.EventTypeCompleted)
	u7bDeleted   = string(knowledge_compile.EventTypeDeleted)
)

// u7bNote is what the worker notify saw: the deletes issued and the backlog rows
// present when it was published.
type u7bNote struct{ deletes, backlog int }

// u7bQueue is the message queue the scheduler notifies through (a dependency of
// the scheduler, not the code under test).
type u7bQueue struct {
	engine.MessageQueue
	mu      sync.Mutex
	notes   []u7bNote
	observe func() u7bNote
}

func (q *u7bQueue) PublishKnowledgeCompile(string, []byte) error {
	var note u7bNote
	if q.observe != nil {
		note = q.observe()
	}
	q.mu.Lock()
	defer q.mu.Unlock()
	q.notes = append(q.notes, note)
	return nil
}

func (q *u7bQueue) seen() []u7bNote {
	q.mu.Lock()
	defer q.mu.Unlock()
	return append([]u7bNote(nil), q.notes...)
}

// u7bScheduler creates the kc tables on db and installs the production
// scheduler on it for the test.
func u7bScheduler(t *testing.T, db *gorm.DB, q engine.MessageQueue) {
	t.Helper()
	if err := db.AutoMigrate(&entity.KnowledgeCompileDataset{}, &entity.KnowledgeCompileBacklog{}, &entity.KnowledgeCompileInflight{}); err != nil {
		t.Fatal(err)
	}
	previous := knowledge_compile.DefaultPublisher()
	t.Cleanup(func() { knowledge_compile.SetScheduler(previous) })
	knowledge_compile.SetScheduler(nil)
	knowledge_compile.InitializePublisher(db, q)
}

func u7bBacklogOf(t *testing.T, db *gorm.DB) []entity.KnowledgeCompileBacklog {
	t.Helper()
	var rows []entity.KnowledgeCompileBacklog
	if err := db.Order("queue_position").Find(&rows).Error; err != nil {
		t.Fatal(err)
	}
	return rows
}

// u7bShape is a backlog row as the cells compare it.
type u7bShape struct {
	event     string
	variants  []string
	taskTypes []string
}

func u7bShapes(rows []entity.KnowledgeCompileBacklog) []u7bShape {
	var out []u7bShape
	for _, row := range rows {
		out = append(out, u7bShape{row.EventType, row.Variants, row.TaskTypes})
	}
	return out
}

func u7bAssertBacklog(t *testing.T, db *gorm.DB, want ...u7bShape) {
	t.Helper()
	if got := u7bShapes(u7bBacklogOf(t, db)); !reflect.DeepEqual(got, want) {
		t.Fatalf("backlog %+v; want %+v", got, want)
	}
}

func u7bDatasetRows(t *testing.T, db *gorm.DB) []entity.KnowledgeCompileDataset {
	t.Helper()
	var rows []entity.KnowledgeCompileDataset
	if err := db.Find(&rows).Error; err != nil {
		t.Fatal(err)
	}
	return rows
}

// u7bLogs captures the logger's output for the test.
func u7bLogs(t *testing.T) *observer.ObservedLogs {
	t.Helper()
	previous := common.Logger
	common.InitLogger("info", common.FileOutput{}, "")
	core, logs := observer.New(zapcore.DebugLevel)
	common.Logger = zap.New(core)
	t.Cleanup(func() { common.Logger = previous })
	return logs
}

func u7bLogged(logs *observer.ObservedLogs, marker string) bool {
	return len(logs.FilterMessageSnippet(marker).All()) > 0
}

// u7bOnce registers a Before-create fault on table that errors once.
func u7bFailOnceOnCreate(t *testing.T, db *gorm.DB, table string, armed *atomic.Bool) *atomic.Int32 {
	t.Helper()
	fired := &atomic.Int32{}
	name := "test:u7b-create-fault:" + t.Name()
	if err := db.Callback().Create().Before("gorm:create").Register(name, func(tx *gorm.DB) {
		if tx.Statement.Table == table && armed.Load() && fired.CompareAndSwap(0, 1) {
			_ = tx.AddError(errors.New("injected backlog insert failure"))
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Callback().Create().Remove(name) })
	return fired
}

const u7bBacklogTable = "knowledge_compile_docs_backlog"

// u7bCommitFault wraps db's connection pool so that the first commit after the
// task's COMPLETED update commits for real and then reports an error (panics
// when panicking). The wrapper is armed by an After-update callback that sees
// the COMPLETED update, because every single write outside a transaction commits
// through GORM's implicit transaction as well.
func u7bCommitFault(t *testing.T, db *gorm.DB, panicking bool) *atomic.Int32 {
	t.Helper()
	fired, armed := &atomic.Int32{}, &atomic.Bool{}
	pool := &u7bPool{ConnPool: db.ConnPool, armed: armed, fired: fired, panicking: panicking}
	previousPool, previousStatementPool := db.ConnPool, db.Statement.ConnPool
	db.ConnPool, db.Statement.ConnPool = pool, pool
	t.Cleanup(func() { db.ConnPool, db.Statement.ConnPool = previousPool, previousStatementPool })
	name := "test:u7b-arm-commit-fault:" + t.Name()
	if err := db.Callback().Update().After("gorm:update").Register(name, func(tx *gorm.DB) {
		if updates, ok := tx.Statement.Dest.(map[string]any); ok && tx.Statement.Table == "ingestion_task" &&
			updates["status"] == common.COMPLETED && tx.Error == nil && tx.RowsAffected == 1 {
			armed.Store(true)
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Callback().Update().Remove(name) })
	return fired
}

type u7bPool struct {
	gorm.ConnPool
	armed     *atomic.Bool
	fired     *atomic.Int32
	panicking bool
}

func (p *u7bPool) BeginTx(ctx context.Context, opts *sql.TxOptions) (gorm.ConnPool, error) {
	tx, err := p.ConnPool.(gorm.TxBeginner).BeginTx(ctx, opts)
	if err != nil {
		return nil, err
	}
	return &u7bTx{ConnPool: tx, pool: p}, nil
}

func (p *u7bPool) GetDBConn() (*sql.DB, error) {
	return p.ConnPool.(gorm.GetDBConnector).GetDBConn()
}

type u7bTx struct {
	gorm.ConnPool
	pool *u7bPool
}

func (x *u7bTx) Commit() error {
	if err := x.ConnPool.(gorm.TxCommitter).Commit(); err != nil {
		return err
	}
	if x.pool.armed.CompareAndSwap(true, false) {
		x.pool.fired.Add(1)
		if x.pool.panicking {
			panic("the worker died after the commit")
		}
		return errors.New("injected: the commit's answer was lost")
	}
	return nil
}

func (x *u7bTx) Rollback() error { return x.ConnPool.(gorm.TxCommitter).Rollback() }

// P5: a task another writer stopped settles STOPPED and enqueues nothing: the
// event is the completion transaction's, and the stop never reaches it.
func TestRC649U7bP5_StoppedTaskEnqueuesNothing(t *testing.T) {
	t.Run("G1 shape", func(t *testing.T) {
		db := testutil.SetupTestDB(t)
		t.Cleanup(testutil.ReplaceDBForTest(t, db))
		_, _, docID, taskID := testutil.SeedTestData(t, db, testutil.WithPipelineID("flow-1"))
		u7bScheduler(t, db, nil)
		u7bLogs(t)
		ingestor := newUnitIngestor("test", 1)
		ingestor.runDocumentTask = func(ctx context.Context, task *entity.IngestionTask) error {
			stageCompileEvent(ingestor, task.ID)
			if _, err := ingestor.ingestionTaskSvc.RequestStop(ctx, task.ID); err != nil {
				t.Fatalf("RequestStop: %v", err)
			}
			return nil
		}
		if !ingestor.runTask(t.Context(), &entity.IngestionTask{ID: taskID, DocumentID: docID, DatasetID: "kb-1", Status: common.RUNNING,
			PipelineLogID: testutil.StrPtr("run-" + taskID)}) {
			t.Fatal("runTask = false; want the task settled")
		}
		var task entity.IngestionTask
		var run entity.PipelineOperationLog
		if err := db.First(&task, "id = ?", taskID).Error; err != nil {
			t.Fatal(err)
		}
		if err := db.First(&run, "id = ?", "run-"+taskID).Error; err != nil {
			t.Fatal(err)
		}
		if task.Status != common.STOPPED || run.OperationStatus != string(entity.TaskStatusCancel) {
			t.Fatalf("task %s, run %s; want STOPPED and CANCEL", task.Status, run.OperationStatus)
		}
		u7bAssertBacklog(t, db)
	})
	t.Run("G4 shape", func(t *testing.T) {
		f := newDoneGateFixture(t, gateDatasetGeneration)
		u7bScheduler(t, f.db, nil)
		u7bLogs(t)
		f.after = func(int) error {
			f.setStatus(t, common.STOPPING)
			return nil
		}
		if !f.runTask(t, context.Background()) || f.status(t) != common.STOPPED {
			t.Fatalf("task %s; want STOPPED", f.status(t))
		}
		if status, _ := f.terminal(t); status != string(entity.TaskStatusCancel) {
			t.Fatalf("run status %s; want CANCEL", status)
		}
		u7bAssertBacklog(t, f.db)
	})
}

// P6a: the first try fails after the hook ran, in the same transaction (the
// backlog insert fails once): nothing of it is kept, the staged event is still
// there for the second try, and exactly one backlog row results.
func TestRC649U7bP6a_FailedFirstTryRollsBackAndTheRetryEnqueues(t *testing.T) {
	f := newDoneGateFixture(t)
	u7bScheduler(t, f.db, nil)
	u7bLogs(t)
	var armed atomic.Bool
	armed.Store(true)
	fired := u7bFailOnceOnCreate(t, f.db, u7bBacklogTable, &armed)
	if !f.runTask(t, context.Background()) {
		t.Fatal("runTask = false; want the retry to complete the task")
	}
	if fired.Load() != 1 {
		t.Fatalf("the injected failure fired %d times; want once", fired.Load())
	}
	if f.status(t) != common.COMPLETED {
		t.Fatalf("task %s; want COMPLETED", f.status(t))
	}
	u7bAssertBacklog(t, f.db, u7bShape{u7bCompleted, []string{"tree"}, []string{"tree"}})
}

// P6b: the first try's commit succeeds and then reports an error; the retry
// finds COMPLETED and enqueues nothing more.
func TestRC649U7bP6b_CommittedTryThatReportsAnErrorEnqueuesOnce(t *testing.T) {
	for name, stamps := range map[string][]int32{"unstamped": nil, "stamped": {gateDatasetGeneration}} {
		t.Run(name, func(t *testing.T) {
			f := newDoneGateFixture(t, stamps...)
			u7bScheduler(t, f.db, nil)
			u7bLogs(t)
			fired := u7bCommitFault(t, f.db, false)
			if !f.runTask(t, context.Background()) {
				t.Fatal("runTask = false; want the task settled")
			}
			if fired.Load() != 1 {
				t.Fatalf("the commit fault fired %d times; want once", fired.Load())
			}
			if f.status(t) != common.COMPLETED {
				t.Fatalf("task %s; want COMPLETED", f.status(t))
			}
			u7bAssertBacklog(t, f.db, u7bShape{u7bCompleted, []string{"tree"}, []string{"tree"}})
		})
	}
}

// P6c: the worker dies between the commit and the DONE branch (the commit
// wrapper panics after the commit; settleMessage's recover ends the delivery).
// The event committed with COMPLETED, so it is in the backlog; the second
// delivery acks without a run and adds nothing. The cell runs without a fork
// compile slot: the recover discards a fork attempt's NewIDs even after a
// COMPLETED commit (RC-764).
func TestRC649U7bP6c_WorkerDeathAfterTheCommitKeepsTheEvent(t *testing.T) {
	f := newDoneGateFixture(t)
	f.setStatus(t, common.SCHEDULED)
	u7bScheduler(t, f.db, nil)
	u7bLogs(t)
	fired := u7bCommitFault(t, f.db, true)
	first := &fakeTaskHandle{msg: common.TaskMessage{TaskID: f.taskID, TaskType: common.TaskTypeIngestionTask}}
	f.ingestor.handleAndExecute(nil, first)
	if fired.Load() != 1 {
		t.Fatalf("the commit fault fired %d times; want once", fired.Load())
	}
	if f.status(t) != common.COMPLETED {
		t.Fatalf("task %s after the first delivery; want COMPLETED", f.status(t))
	}
	u7bAssertBacklog(t, f.db, u7bShape{u7bCompleted, []string{"tree"}, []string{"tree"}})
	second := &fakeTaskHandle{msg: common.TaskMessage{TaskID: f.taskID, TaskType: common.TaskTypeIngestionTask}}
	f.ingestor.handleAndExecute(nil, second)
	if f.runs != 1 || second.acks.Load() != 1 || second.nacks.Load() != 0 {
		t.Fatalf("second delivery: runs %d, acks %d, nacks %d; want no run and one ack", f.runs, second.acks.Load(), second.nacks.Load())
	}
	u7bAssertBacklog(t, f.db, u7bShape{u7bCompleted, []string{"tree"}, []string{"tree"}})
}

// N1: no event, or one with no variants, schedules nothing and enqueues
// nothing.
func TestRC649U7bN1_NoVariantsNoSchedulingRowNoBacklog(t *testing.T) {
	for name, stage := range map[string]func(e *Ingestor, taskID string){
		"nothing staged": func(*Ingestor, string) {},
		"empty variants": func(e *Ingestor, taskID string) {
			e.compileEventsMu.Lock()
			e.pendingCompileEvents[taskID] = pendingDocumentCompileEvent{tenantID: "tenant-1"}
			e.compileEventsMu.Unlock()
		},
	} {
		t.Run(name, func(t *testing.T) {
			f := newDoneGateFixture(t)
			u7bScheduler(t, f.db, nil)
			u7bLogs(t)
			f.ingestor.runDocumentTask = func(_ context.Context, task *entity.IngestionTask) error {
				stage(f.ingestor, task.ID)
				return nil
			}
			if !f.runTask(t, context.Background()) || f.status(t) != common.COMPLETED {
				t.Fatalf("task %s; want COMPLETED", f.status(t))
			}
			if rows := u7bDatasetRows(t, f.db); len(rows) != 0 {
				t.Fatalf("scheduling rows %+v; want none", rows)
			}
			u7bAssertBacklog(t, f.db)
		})
	}
}

// E1: the scheduling row cannot be ensured (the kc table is gone): the run
// fails before the completion transaction, with nothing written to the task and
// nothing left in the slots.
func TestRC649U7bE1_EnsureFailureFailsBeforeTheCompletion(t *testing.T) {
	for name, stamps := range map[string][]int32{"unstamped": nil, "stamped": {gateDatasetGeneration}} {
		t.Run(name, func(t *testing.T) {
			f := newDoneGateFixture(t, stamps...)
			u7bScheduler(t, f.db, nil)
			if err := f.db.Migrator().DropTable(&entity.KnowledgeCompileDataset{}); err != nil {
				t.Fatal(err)
			}
			logs := u7bLogs(t)
			var updates atomic.Int32
			hook := "test:u7b-task-updates:" + t.Name()
			if err := f.db.Callback().Update().After("gorm:update").Register(hook, func(tx *gorm.DB) {
				if tx.Statement.Table == "ingestion_task" {
					updates.Add(1)
				}
			}); err != nil {
				t.Fatal(err)
			}
			t.Cleanup(func() { _ = f.db.Callback().Update().Remove(hook) })
			if f.runTask(t, context.Background()) {
				t.Fatal("runTask = true; want false (the task is left for redelivery)")
			}
			if f.status(t) != common.RUNNING {
				t.Fatalf("task %s; want RUNNING", f.status(t))
			}
			if updates.Load() != 0 {
				t.Fatalf("ingestion_task updates %d; want none", updates.Load())
			}
			if !u7bLogged(logs, "COMPLETE-ENQUEUE-FAILED") {
				t.Fatalf("logs %+v; want COMPLETE-ENQUEUE-FAILED", logs.All())
			}
			f.assertSlotsEmpty(t, "ensure failure")
		})
	}
}

// ---- the stale repair pair (fork runs with StaleIDs) ----------------------------

type u7bFork struct {
	*x5Run
	q *u7bQueue
}

func u7bForkRun(t *testing.T) *u7bFork {
	t.Helper()
	r := x5NewRun(t)
	q := &u7bQueue{}
	u7bScheduler(t, r.f.db, q)
	q.observe = func() u7bNote { return u7bNote{deletes: r.deleteCount(), backlog: len(u7bBacklogOf(t, r.f.db))} }
	return &u7bFork{x5Run: r, q: q}
}

// deliverHandle is deliver, returning the handle as well.
func (r *u7bFork) deliverHandle() (string, *fakeTaskHandle) {
	r.t.Helper()
	handle := &fakeTaskHandle{msg: common.TaskMessage{TaskID: r.f.taskID, TaskType: common.TaskTypeIngestionTask}}
	r.f.ingestor.handleAndExecute(nil, handle)
	var task entity.IngestionTask
	if err := r.f.db.First(&task, "id = ?", r.f.taskID).Error; err != nil {
		r.t.Fatal(err)
	}
	return task.Status, handle
}

var (
	u7bWikiC = u7bShape{u7bCompleted, []string{"wiki"}, []string{"wiki"}}
	u7bPairD = u7bShape{event: u7bDeleted}
)

// u7bNotifiedAfter fails unless the notify happened at least once, and every
// time after at least minDeletes deletes and with wantBacklog backlog rows.
func u7bNotifiedAfter(t *testing.T, q *u7bQueue, minDeletes, wantBacklog int) {
	t.Helper()
	notes := q.seen()
	if len(notes) == 0 {
		t.Fatal("no worker notify")
	}
	for _, note := range notes {
		if note.deletes < minDeletes || note.backlog != wantBacklog {
			t.Fatalf("notifies %+v; want every one after %d delete(s) with %d backlog rows", notes, minDeletes, wantBacklog)
		}
	}
}

// P8a: a successful stale delete is followed by the D, C pair; the worker
// notify waits for the delete and the pair.
func TestRC649U7bP8a_PairFollowsTheStaleDelete(t *testing.T) {
	r := u7bForkRun(t)
	status, handle := r.deliverHandle()
	if status != common.COMPLETED || handle.acks.Load() != 1 {
		t.Fatalf("task %s, acks %d; want COMPLETED and one ack", status, handle.acks.Load())
	}
	x5OneDelete(t, r.x5Run, x5Stale)
	u7bAssertBacklog(t, r.f.db, u7bWikiC, u7bPairD, u7bWikiC)
	u7bNotifiedAfter(t, r.q, 1, 3)
	if compileSlotHolds(r.f.ingestor, r.f.taskID) {
		t.Fatal("the staged compile event is still held")
	}
}

// N2: with no event staged the delete still runs and nothing is enqueued.
func TestRC649U7bN2_StaleDeleteWithoutAnEventEnqueuesNothing(t *testing.T) {
	r := u7bForkRun(t)
	// The kc row is present, so a pair enqueued without an event would land.
	if err := r.f.db.Create(&entity.KnowledgeCompileDataset{DatasetID: x5KB, TenantID: x5Tenant}).Error; err != nil {
		t.Fatal(err)
	}
	r.compile = func(_ context.Context, _ taskpkg.ForkCompileInput, rec *taskpkg.ForkCompileRecord) (taskpkg.ForkCompileResult, error) {
		x5Fill(rec)
		return taskpkg.ForkCompileResult{}, nil
	}
	if status, _ := r.deliverHandle(); status != common.COMPLETED {
		t.Fatalf("task %s; want COMPLETED", status)
	}
	x5OneDelete(t, r.x5Run, x5Stale)
	u7bAssertBacklog(t, r.f.db)
}

// P8b: a failed stale delete leaves only the completion's event, and the
// notify still comes, after the delete attempt.
func TestRC649U7bP8b_FailedStaleDeleteEnqueuesNoPair(t *testing.T) {
	r := u7bForkRun(t)
	r.deleteErr = errors.New("engine down")
	if status, _ := r.deliverHandle(); status != common.COMPLETED {
		t.Fatalf("task %s; want COMPLETED", status)
	}
	if !r.logged("STALE-DELETE-FAILED") {
		t.Fatal("STALE-DELETE-FAILED not logged")
	}
	u7bAssertBacklog(t, r.f.db, u7bWikiC)
	u7bNotifiedAfter(t, r.q, 1, 1)
}

// P8c: nothing stale, no delete, no pair.
func TestRC649U7bP8c_EmptyStaleIDsEnqueueNoPair(t *testing.T) {
	r := u7bForkRun(t)
	r.compile = func(_ context.Context, _ taskpkg.ForkCompileInput, rec *taskpkg.ForkCompileRecord) (taskpkg.ForkCompileResult, error) {
		x5Fill(rec)
		rec.StaleIDs = nil
		return taskpkg.ForkCompileResult{Variants: []string{"wiki"}, TaskTypes: []string{"wiki"}}, nil
	}
	if status, _ := r.deliverHandle(); status != common.COMPLETED {
		t.Fatalf("task %s; want COMPLETED", status)
	}
	if r.deleteCount() != 0 {
		t.Fatalf("deletes %+v; want none", r.deleted())
	}
	u7bAssertBacklog(t, r.f.db, u7bWikiC)
}

// P8d: the pair never re-arms a failed dataset: the row stays failed with its
// attempts, and the three events are queued behind it.
func TestRC649U7bP8d_PairLeavesAFailedDatasetFailed(t *testing.T) {
	r := u7bForkRun(t)
	if err := r.f.db.Create(&entity.KnowledgeCompileDataset{DatasetID: x5KB, TenantID: x5Tenant, State: entity.DatasetStateFailed, ClaimAttempts: 3}).Error; err != nil {
		t.Fatal(err)
	}
	if status, _ := r.deliverHandle(); status != common.COMPLETED {
		t.Fatalf("task %s; want COMPLETED", status)
	}
	rows := u7bDatasetRows(t, r.f.db)
	if len(rows) != 1 || rows[0].State != entity.DatasetStateFailed || rows[0].ClaimAttempts != 3 {
		t.Fatalf("scheduling rows %+v; want the one row still failed with 3 attempts", rows)
	}
	u7bAssertBacklog(t, r.f.db, u7bWikiC, u7bPairD, u7bWikiC)
}

// P11: a failing pair never fails the run, and a skipped stale delete enqueues
// no pair.
func TestRC649U7bP11_PairFailureAndSkippedDeleteDoNotFailTheRun(t *testing.T) {
	t.Run("the pair's insert fails", func(t *testing.T) {
		r := u7bForkRun(t)
		var armed atomic.Bool
		fired := u7bFailOnceOnCreate(t, r.f.db, u7bBacklogTable, &armed)
		deleter := forkCompileDeleter
		forkCompileDeleter = func(ctx context.Context, tenantID, kbID string, ids []string) error {
			armed.Store(true)
			return deleter(ctx, tenantID, kbID, ids)
		}
		status, handle := r.deliverHandle()
		if status != common.COMPLETED || handle.acks.Load() != 1 {
			t.Fatalf("task %s, acks %d; want COMPLETED and one ack", status, handle.acks.Load())
		}
		if fired.Load() != 1 {
			t.Fatalf("the injected failure fired %d times; want once", fired.Load())
		}
		if !r.logged("STALE-REPAIR-FAILED") {
			t.Fatal("STALE-REPAIR-FAILED not logged")
		}
		if !r.logged("Task " + r.f.taskID + " completed") {
			t.Fatal("runTask did not reach its end (it reports the task completed there)")
		}
		u7bAssertBacklog(t, r.f.db, u7bWikiC)
		if notes := r.q.seen(); len(notes) != 1 {
			t.Fatalf("notifies %+v; want exactly the completion's", notes)
		}
	})
	t.Run("the slot's lease context is done", func(t *testing.T) {
		r := u7bForkRun(t)
		compile := r.compile
		r.compile = func(ctx context.Context, in taskpkg.ForkCompileInput, rec *taskpkg.ForkCompileRecord) (taskpkg.ForkCompileResult, error) {
			result, err := compile(ctx, in, rec)
			done, cancel := context.WithCancel(context.Background())
			cancel()
			r.f.ingestor.forkCompileSlotOf(r.f.taskID).leaseCtx = done
			return result, err
		}
		if status, _ := r.deliverHandle(); status != common.COMPLETED {
			t.Fatalf("task %s; want COMPLETED", status)
		}
		if !r.logged("STALE-DELETE-SKIPPED") {
			t.Fatal("STALE-DELETE-SKIPPED not logged")
		}
		if r.deleteCount() != 0 {
			t.Fatalf("deletes %+v; want none", r.deleted())
		}
		u7bAssertBacklog(t, r.f.db, u7bWikiC)
	})
}
