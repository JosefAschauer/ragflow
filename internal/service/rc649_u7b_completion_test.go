package service

import (
	"context"
	"errors"
	"reflect"
	"sync/atomic"
	"testing"
	"time"

	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/dao/locktest"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/knowledge_compile"
)

// RC-649 U7b (design B2, B7 P1-P4c, L1g): the completion's event enters the
// dataset's backlog inside the transaction that moves the task to COMPLETED,
// through the hook MarkCompleted and MarkCompletedIfGeneration take. The
// fixture is the gate's (kb-1 at generation 4, task-1) plus the sqlite
// scheduler on the same database and the kc row of kb-1.

type u7bCompletion struct {
	svc     *IngestionTaskService
	emitter *committedStatusEmitter
	calls   atomic.Int32
}

// hook is the completion hook of the cells: one doc_completed of doc-1.
func (f *u7bCompletion) hook(tx *gorm.DB) (func(), error) {
	f.calls.Add(1)
	return knowledge_compile.EnqueueTx(tx, "tenant-1", "kb-1", []knowledge_compile.BacklogEntry{{
		DocID: "doc-1", EventType: string(knowledge_compile.EventTypeCompleted), Variants: []string{"tree"}, TaskTypes: []string{"tree"},
	}}, knowledge_compile.EnqueueOptions{})
}

func u7bCompletionFixture(t *testing.T, status string) *u7bCompletion {
	t.Helper()
	svc, emitter, _ := gateFixture(t, status)
	if err := dao.DB.AutoMigrate(&entity.KnowledgeCompileDataset{}, &entity.KnowledgeCompileBacklog{}, &entity.KnowledgeCompileInflight{}); err != nil {
		t.Fatal(err)
	}
	previous := knowledge_compile.DefaultPublisher()
	t.Cleanup(func() { knowledge_compile.SetScheduler(previous) })
	knowledge_compile.SetScheduler(nil)
	knowledge_compile.InitializePublisher(dao.DB, nil)
	if err := knowledge_compile.EnsureScheduled(context.Background(), "tenant-1", "kb-1"); err != nil {
		t.Fatal(err)
	}
	return &u7bCompletion{svc: svc, emitter: emitter}
}

func u7bBacklog(t *testing.T) []entity.KnowledgeCompileBacklog {
	t.Helper()
	var rows []entity.KnowledgeCompileBacklog
	if err := dao.DB.Order("queue_position").Find(&rows).Error; err != nil {
		t.Fatal(err)
	}
	return rows
}

func u7bCounter(t *testing.T) int64 {
	t.Helper()
	var row entity.KnowledgeCompileDataset
	if err := dao.DB.First(&row, "dataset_id = ?", "kb-1").Error; err != nil {
		t.Fatal(err)
	}
	return row.LastQueuePosition
}

// u7bOneCompleted fails unless the backlog is exactly the hook's doc_completed.
func u7bOneCompleted(t *testing.T) {
	t.Helper()
	rows := u7bBacklog(t)
	if len(rows) != 1 || rows[0].DocID != "doc-1" || rows[0].EventType != string(knowledge_compile.EventTypeCompleted) ||
		!reflect.DeepEqual(rows[0].Variants, []string{"tree"}) || !reflect.DeepEqual(rows[0].TaskTypes, []string{"tree"}) {
		t.Fatalf("backlog %+v; want exactly one doc_completed of doc-1 with variants and task types [tree]", rows)
	}
}

func u7bNoBacklog(t *testing.T) {
	t.Helper()
	if rows := u7bBacklog(t); len(rows) != 0 {
		t.Fatalf("backlog %+v; want none", rows)
	}
}

// u7bForms runs a completion form against the fixture.
type u7bForm struct {
	name string
	call func(f *u7bCompletion, hook CompletionHook) (string, func(), error)
}

var u7bForms = []u7bForm{
	{"gate", func(f *u7bCompletion, hook CompletionHook) (string, func(), error) {
		return f.svc.MarkCompletedIfGeneration(context.Background(), "task-1", 4, hook)
	}},
	{"MarkCompleted", func(f *u7bCompletion, hook CompletionHook) (string, func(), error) {
		return f.svc.MarkCompleted(context.Background(), "task-1", hook)
	}},
}

// u7bCommitted is P1's body: the completion commits the event with COMPLETED.
// The hook runs after the CAS: on tx it already reads the task COMPLETED.
func u7bCommitted(t *testing.T, form u7bForm) {
	f := u7bCompletionFixture(t, common.RUNNING)
	var seen []string
	persisted, after, err := form.call(f, func(tx *gorm.DB) (func(), error) {
		if err := tx.Model(&entity.IngestionTask{}).Where("id = ?", "task-1").Pluck("status", &seen).Error; err != nil {
			return nil, err
		}
		return f.hook(tx)
	})
	if err != nil || persisted != common.COMPLETED {
		t.Fatalf("%s: %q, %v; want COMPLETED and nil", form.name, persisted, err)
	}
	if !reflect.DeepEqual(seen, []string{common.COMPLETED}) {
		t.Fatalf("%s: the hook read the task %v on tx; want [%s] (the hook runs after the CAS)", form.name, seen, common.COMPLETED)
	}
	if after == nil {
		t.Fatal("after is nil; want a func")
	}
	if got := gateTaskStatus(t); got != common.COMPLETED {
		t.Fatalf("persisted status %s; want COMPLETED", got)
	}
	u7bOneCompleted(t)
	if f.calls.Load() != 1 {
		t.Fatalf("hook calls %d; want 1", f.calls.Load())
	}
	if !waitForEmitCount(f.emitter.count, 1) {
		t.Fatal("the lifecycle event was not emitted")
	}
	time.Sleep(50 * time.Millisecond)
	if f.emitter.count() != 1 {
		t.Fatalf("lifecycle events %d; want exactly 1", f.emitter.count())
	}
}

// u7bRolledBack is P2's body: a failing hook (the backlog table is gone) fails
// the completion and rolls it back.
func u7bRolledBack(t *testing.T, form u7bForm) {
	f := u7bCompletionFixture(t, common.RUNNING)
	if err := dao.DB.Migrator().DropTable(&entity.KnowledgeCompileBacklog{}); err != nil {
		t.Fatal(err)
	}
	persisted, after, err := form.call(f, f.hook)
	if err == nil || persisted != "" {
		t.Fatalf("%s: %q, %v; want an error and no status", form.name, persisted, err)
	}
	if after == nil {
		t.Fatal("after is nil on an error; want a no-op")
	}
	if got := gateTaskStatus(t); got != common.RUNNING {
		t.Fatalf("persisted status %s; want RUNNING (the completion rolled back)", got)
	}
	if f.calls.Load() != 1 {
		t.Fatalf("hook calls %d; want 1 (the failure is the hook's)", f.calls.Load())
	}
	if got := u7bCounter(t); got != 0 {
		t.Fatalf("kc row counter %d; want 0", got)
	}
	assertNoEvent(t, f.svc, f.emitter)
}

func TestRC649U7bP1_GateCommitsTheEventWithCompleted(t *testing.T) {
	u7bCommitted(t, u7bForms[0])
}

func TestRC649U7bP2_GateHookFailureRollsTheCompletionBack(t *testing.T) {
	u7bRolledBack(t, u7bForms[0])
}

func TestRC649U7bP3_MarkCompletedCommitsAndRollsBackWithTheHook(t *testing.T) {
	t.Run("commit", func(t *testing.T) { u7bCommitted(t, u7bForms[1]) })
	t.Run("rollback", func(t *testing.T) { u7bRolledBack(t, u7bForms[1]) })
}

func TestRC649U7bP4_TerminalOrHooklessCompletionsEnqueueNothing(t *testing.T) {
	for _, form := range u7bForms {
		for _, status := range []string{common.COMPLETED, common.STOPPED, common.FAILED} {
			t.Run(form.name+"/"+status, func(t *testing.T) {
				f := u7bCompletionFixture(t, status)
				persisted, after, err := form.call(f, f.hook)
				if err != nil || persisted != status {
					t.Fatalf("%q, %v; want %s and nil", persisted, err, status)
				}
				if after == nil {
					t.Fatal("after is nil on a terminal task; want a no-op")
				}
				if f.calls.Load() != 0 {
					t.Fatalf("hook calls %d on a terminal task; want 0", f.calls.Load())
				}
				u7bNoBacklog(t)
				if got := gateTaskStatus(t); got != status {
					t.Fatalf("persisted status %s; want %s", got, status)
				}
			})
		}
		t.Run(form.name+"/nil hook", func(t *testing.T) {
			f := u7bCompletionFixture(t, common.RUNNING)
			persisted, after, err := form.call(f, nil)
			if err != nil || persisted != common.COMPLETED || after == nil {
				t.Fatalf("%q, after nil %v, %v; want COMPLETED, a func and nil", persisted, after == nil, err)
			}
			u7bNoBacklog(t)
		})
	}
}

// P4c: a MarkCompleted whose CAS loses (the task moved to STOPPING after its
// first read) calls no hook and enqueues nothing.
func TestRC649U7bP4c_LostCASCallsNoHook(t *testing.T) {
	f := u7bCompletionFixture(t, common.RUNNING)
	var fired atomic.Int32
	name := "test:u7b-p4c:" + t.Name()
	if err := dao.DB.Callback().Query().After("gorm:query").Register(name, func(tx *gorm.DB) {
		if tx.Statement.Table != "ingestion_task" || !fired.CompareAndSwap(0, 1) {
			return
		}
		moved := tx.Session(&gorm.Session{NewDB: true}).Model(&entity.IngestionTask{}).Where("id = ?", "task-1").Update("status", common.STOPPING)
		if moved.Error != nil || moved.RowsAffected != 1 {
			t.Errorf("moving the task to STOPPING: %v, %d rows", moved.Error, moved.RowsAffected)
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = dao.DB.Callback().Query().Remove(name) })
	persisted, after, err := f.svc.MarkCompleted(context.Background(), "task-1", f.hook)
	if fired.Load() != 1 {
		t.Fatalf("the fault fired %d times; want exactly once", fired.Load())
	}
	var conflict *TaskStatusConflictError
	if !errors.As(err, &conflict) || persisted != "" {
		t.Fatalf("%q, %v; want a TaskStatusConflictError", persisted, err)
	}
	if after == nil {
		t.Fatal("after is nil on a conflict; want a no-op")
	}
	if f.calls.Load() != 0 {
		t.Fatalf("hook calls %d after a lost CAS; want 0", f.calls.Load())
	}
	u7bNoBacklog(t)
}

// L1g: the hooked completion locks the kc row last (U7e1's rank: the task,
// then the kb row, then knowledge_compile_docs).
func TestRC649U7bL1g_CompletionLocksTheKcRowLast(t *testing.T) {
	t.Run("gate", func(t *testing.T) {
		f := u7bCompletionFixture(t, common.RUNNING)
		rec := locktest.Record(t, dao.DB)
		if persisted, _, err := u7bForms[0].call(f, f.hook); err != nil || persisted != common.COMPLETED {
			t.Fatalf("%q, %v; want COMPLETED and nil", persisted, err)
		}
		// The CAS re-touches the held task row after the kb read: first touches.
		rec.AssertFirstTouches(t, []string{"ingestion_task", "knowledgebase", "knowledge_compile_docs"})
	})
	t.Run("MarkCompleted", func(t *testing.T) {
		f := u7bCompletionFixture(t, common.RUNNING)
		rec := locktest.Record(t, dao.DB)
		if persisted, _, err := u7bForms[1].call(f, f.hook); err != nil || persisted != common.COMPLETED {
			t.Fatalf("%q, %v; want COMPLETED and nil", persisted, err)
		}
		rec.AssertSequence(t, "ingestion_task", "knowledge_compile_docs")
	})
}
