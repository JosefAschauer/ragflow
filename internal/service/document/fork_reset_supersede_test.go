package document

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"sync/atomic"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/entity"

	"gorm.io/gorm"
)

// Gate F-g fix round 2 (review_f_g_fix.md): the supersede cancels the run log
// bound to the row it stops, on a context the lease does not end, and the
// task step's conflict re-read and round bound.

var hookSeq atomic.Int64

// hook registers fn before every statement of kind ("query", "update",
// "delete") on f.db; it is removed when the test ends.
func (f *reparseFixture) hook(kind string, fn func(tx *gorm.DB)) {
	f.t.Helper()
	name := fmt.Sprintf("fg-hook-%d", hookSeq.Add(1))
	callbacks := f.db.Callback()
	var err error
	switch kind {
	case "query":
		err = callbacks.Query().Before("gorm:query").Register(name, fn)
		f.t.Cleanup(func() { _ = callbacks.Query().Remove(name) })
	case "update":
		err = callbacks.Update().Before("gorm:update").Register(name, fn)
		f.t.Cleanup(func() { _ = callbacks.Update().Remove(name) })
	case "delete":
		err = callbacks.Delete().Before("gorm:delete").Register(name, fn)
		f.t.Cleanup(func() { _ = callbacks.Delete().Remove(name) })
	}
	if err != nil {
		f.t.Fatal(err)
	}
}

// queueRun makes doc-1's task a queued run with its bound log, as a parse
// request does (FAILED → CREATED → SCHEDULED).
func (f *reparseFixture) queueRun() *entity.IngestionTask {
	f.t.Helper()
	if err := f.db.Model(&entity.IngestionTask{}).Where("id = ?", "it-doc-1").Update("status", common.FAILED).Error; err != nil {
		f.t.Fatal(err)
	}
	responses, err := f.svc.IngestDocuments(documentTestContextFor(f.t.Context(), "tenant-1"), "kb-1", []string{"doc-1"})
	if err != nil || len(responses) != 1 || !strings.HasPrefix(responses[0].Result, "task_id:") {
		f.t.Fatalf("queue = %+v, %v", responses, err)
	}
	task, err := f.svc.ingestionTaskDAO.GetByDocumentID(f.t.Context(), f.db, "doc-1")
	if err != nil || task == nil || task.Status != common.SCHEDULED || task.PipelineLogID == nil {
		f.t.Fatalf("queued task = %+v, %v", task, err)
	}
	return task
}

func (f *reparseFixture) logStatus(id string) string {
	f.t.Helper()
	var log entity.PipelineOperationLog
	if err := f.db.Where("id = ?", id).First(&log).Error; err != nil {
		f.t.Fatal(err)
	}
	return log.OperationStatus
}

// TestSupersedeCancelsTheLogBoundToTheStoppedRow pins review_f_g_fix
// finding 1: a retry that binds a new run log to the task after the
// supersede's first read (staged right before the statement that decides
// the stop: the locked read, or the status update) has that log cancelled,
// not the one the first read saw.
func TestSupersedeCancelsTheLogBoundToTheStoppedRow(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	task := f.queueRun()
	fired := false
	bind := func(tx *gorm.DB) {
		if fired || tx.Statement.Table != "ingestion_task" {
			return
		}
		fired = true
		db := tx.Session(&gorm.Session{NewDB: true})
		var a entity.PipelineOperationLog
		if err := db.Where("id = ?", *task.PipelineLogID).First(&a).Error; err != nil {
			t.Fatal(err)
		}
		b := a
		b.ID = "log-b"
		next := *a.RunCount + 1
		b.RunCount = &next
		if err := db.Create(&b).Error; err != nil {
			t.Fatal(err)
		}
		if err := db.Model(&entity.IngestionTask{}).Where("id = ?", task.ID).Update("pipeline_log_id", "log-b").Error; err != nil {
			t.Fatal(err)
		}
	}
	f.hook("update", bind)
	f.hook("query", func(tx *gorm.DB) {
		if _, locking := tx.Statement.Clauses["FOR"]; locking {
			bind(tx)
		}
	})
	if err := f.svc.ingestionTaskSvc.SupersedeUnstartedTask(t.Context(), task.ID); err != nil {
		t.Fatalf("supersede = %v", err)
	}
	if !fired {
		t.Fatal("the bind was not staged")
	}
	if got := f.logStatus("log-b"); got != string(entity.TaskStatusCancel) {
		t.Fatalf("the stopped row's log is %s; want it cancelled", got)
	}
}

// TestSupersedeCancelsTheLogWhenTheLeaseEnds pins review_f_g_fix finding
// 4: a context that ends between the committed stop and the log write (a
// lost lease) still cancels the stopped run's log.
func TestSupersedeCancelsTheLogWhenTheLeaseEnds(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	task := f.queueRun()
	ctx, lose := context.WithCancel(t.Context())
	defer lose()
	f.hook("update", func(tx *gorm.DB) {
		if tx.Statement.Table == "pipeline_operation_log" {
			lose()
		}
	})
	if err := f.svc.ingestionTaskSvc.SupersedeUnstartedTask(ctx, task.ID); err != nil {
		t.Fatalf("supersede = %v", err)
	}
	if ctx.Err() == nil {
		t.Fatal("the lease loss was not staged")
	}
	if got := f.logStatus(*task.PipelineLogID); got != string(entity.TaskStatusCancel) {
		t.Fatalf("log = %s; want it cancelled", got)
	}
}

// TestResetTasksReReadsAfterASupersedeConflict pins the task step's
// conflict branch: the queued row settles (FAILED) between the supersede's
// read and its stop; the step reads again and deletes the settled row.
func TestResetTasksReReadsAfterASupersedeConflict(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	task := f.queueRun()
	settled := false
	f.hook("update", func(tx *gorm.DB) {
		if settled || tx.Statement.Table != "ingestion_task" {
			return
		}
		settled = true
		if err := tx.Session(&gorm.Session{NewDB: true}).Model(&entity.IngestionTask{}).Where("id = ?", task.ID).
			Update("status", common.FAILED).Error; err != nil {
			t.Fatal(err)
		}
	})
	if err := f.svc.resetDocumentTasks(t.Context(), "doc-1", taskTerminalMessageSuperseded); err != nil {
		t.Fatalf("task step = %v; want the conflict read again", err)
	}
	if !settled {
		t.Fatal("the conflict was not staged")
	}
	if tasks := f.taskRows(); len(tasks) != 0 {
		t.Fatalf("tasks left: %+v", tasks)
	}
}

// TestResetTasksStopsAfterItsRoundBound pins the bound: a row re-queued
// (terminal -> CREATED) between every settle and its delete is never deleted;
// the step ends after maxTaskResetRounds rounds with a named error.
func TestResetTasksStopsAfterItsRoundBound(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	rounds := 0
	f.hook("delete", func(tx *gorm.DB) {
		if tx.Statement.Table != "ingestion_task" {
			return
		}
		rounds++
		if err := tx.Session(&gorm.Session{NewDB: true}).Model(&entity.IngestionTask{}).Where("id = ?", "it-doc-1").
			Update("status", common.CREATED).Error; err != nil {
			t.Fatal(err)
		}
	})
	err := f.svc.resetDocumentTasks(t.Context(), "doc-1", taskTerminalMessageSuperseded)
	if err == nil || !strings.Contains(err.Error(), "keeps changing") {
		t.Fatalf("task step = %v; want the named bound", err)
	}
	if rounds != maxTaskResetRounds || len(f.taskRows()) != 1 {
		t.Fatalf("rounds = %d, tasks %v; want %d rounds and the row kept", rounds, f.taskRows(), maxTaskResetRounds)
	}
}

// TestResetTasksFailsWhenATerminalRowsLogDoesNotSettle pins the fail-closed
// settle: a terminal row whose run log cannot be closed is not deleted, and
// the reset fails.
func TestResetTasksFailsWhenATerminalRowsLogDoesNotSettle(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	task := f.queueRun()
	if err := f.db.Model(&entity.IngestionTask{}).Where("id = ?", task.ID).Update("status", common.FAILED).Error; err != nil {
		t.Fatal(err)
	}
	failed := false
	f.hook("update", func(tx *gorm.DB) {
		if tx.Statement.Table == "pipeline_operation_log" {
			failed = true
			_ = tx.AddError(errors.New("log store down"))
		}
	})
	if err := f.svc.resetDocumentTasks(t.Context(), "doc-1", taskTerminalMessageSuperseded); err == nil {
		t.Fatal("reset succeeded with an unsettled log")
	}
	if !failed {
		t.Fatal("the log failure was not staged")
	}
	if tasks := f.taskRows(); len(tasks) != 1 {
		t.Fatalf("tasks = %+v; want the unsettled row kept", tasks)
	}
}

// TestSupersedeStopsATaskPublishedBeforeTheLock pins review_f_g_fix2 finding
// 1: a CREATED task that is published (SCHEDULED) between the supersede's
// first read and its row lock is stopped, not answered as a conflict; a row
// gone by then is common.ErrTaskNotFound.
func TestSupersedeStopsATaskPublishedBeforeTheLock(t *testing.T) {
	for _, c := range []struct {
		name   string
		change func(db *gorm.DB) error
	}{
		{"published", func(db *gorm.DB) error {
			return db.Model(&entity.IngestionTask{}).Where("id = ?", "it-doc-1").Update("status", common.SCHEDULED).Error
		}},
		{"gone", func(db *gorm.DB) error {
			return db.Where("id = ?", "it-doc-1").Delete(&entity.IngestionTask{}).Error
		}},
	} {
		t.Run(c.name, func(t *testing.T) {
			f := forkPatchFixture(t, `{"chunk_token_num":7}`)
			task := f.queueRun()
			if err := f.db.Model(&entity.IngestionTask{}).Where("id = ?", task.ID).Update("status", common.CREATED).Error; err != nil {
				t.Fatal(err)
			}
			fired := false
			f.hook("query", func(tx *gorm.DB) {
				if _, locking := tx.Statement.Clauses["FOR"]; !locking || fired || tx.Statement.Table != "ingestion_task" {
					return
				}
				fired = true
				if err := c.change(tx.Session(&gorm.Session{NewDB: true})); err != nil {
					t.Fatal(err)
				}
			})
			err := f.svc.ingestionTaskSvc.SupersedeUnstartedTask(t.Context(), task.ID)
			if !fired {
				t.Fatal("the change was not staged")
			}
			if c.name == "gone" {
				if !errors.Is(err, common.ErrTaskNotFound) {
					t.Fatalf("supersede = %v; want ErrTaskNotFound", err)
				}
				return
			}
			if err != nil {
				t.Fatalf("supersede = %v; want the published task stopped", err)
			}
			if rows := f.taskRows(); len(rows) != 1 || rows[0].Status != common.STOPPED {
				t.Fatalf("task = %+v; want STOPPED", rows)
			}
			if got := f.logStatus(*task.PipelineLogID); got != string(entity.TaskStatusCancel) {
				t.Fatalf("log = %s; want cancelled", got)
			}
		})
	}
}
