package service

import (
	"context"
	"errors"
	"strings"
	"sync"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/dao/locktest"
	"ragflow/internal/entity"

	"gorm.io/driver/mysql"
	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

// The DONE gate MarkCompletedIfGeneration (P-RC267 U9 §3.2, design §8 P5-P11,
// P35) on SQLite: the outcome per locked status and generation, the event after
// the commit, and the lock order L18 (locktest reads the GORM locking clause,
// which SQLite itself drops; the MySQL tier pins the waits).

// committedStatusEmitter records each event with the task's status as a fresh
// read on dao.DB sees it when the event is emitted: COMPLETED only once the
// gate's transaction has committed.
type committedStatusEmitter struct {
	mu       sync.Mutex
	logs     []common.IngestionLog
	statuses []string
}

func (e *committedStatusEmitter) EmitIngestLog(ctx context.Context, log common.IngestionLog) {
	readCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 2*time.Second)
	defer cancel()
	var statuses []string
	status := "read failed"
	if err := dao.DB.WithContext(readCtx).Model(&entity.IngestionTask{}).Where("id = ?", "task-1").Pluck("status", &statuses).Error; err == nil && len(statuses) == 1 {
		status = statuses[0]
	}
	e.mu.Lock()
	defer e.mu.Unlock()
	e.logs = append(e.logs, log)
	e.statuses = append(e.statuses, status)
}

// gateFixture is a dataset kb-1 at vision generation 4 and its task task-1 in
// status, with an emitter spy and a count of knowledgebase reads.
func (e *committedStatusEmitter) count() int {
	e.mu.Lock()
	defer e.mu.Unlock()
	return len(e.logs)
}

// gateBarrier is the status of the barrier event assertNoEvent emits.
const gateBarrier = "gate-barrier"

// assertNoEvent fails on any event the gate emitted. The emit runs off the
// business path (emitLifecycleEventAsync), so an immediate "no event" check
// passes vacuously: a barrier event for the same task is emitted through the
// same path after the gate call and awaited, then nothing else may be there.
func assertNoEvent(t *testing.T, svc *IngestionTaskService, emitter *committedStatusEmitter) {
	t.Helper()
	svc.emitLifecycleEvent(context.Background(), &entity.IngestionTask{ID: "task-1", DocumentID: "doc-1", DatasetID: "kb-1"}, gateBarrier, "")
	barrier := func() int {
		emitter.mu.Lock()
		defer emitter.mu.Unlock()
		n := 0
		for _, log := range emitter.logs {
			if log.Status == gateBarrier {
				n++
			}
		}
		return n
	}
	if !waitForEmitCount(barrier, 1) {
		t.Fatal("the barrier event was not emitted")
	}
	time.Sleep(50 * time.Millisecond)
	emitter.mu.Lock()
	defer emitter.mu.Unlock()
	for _, log := range emitter.logs {
		if log.Status != gateBarrier {
			t.Fatalf("events %+v; want none from the gate", emitter.logs)
		}
	}
}

func gateFixture(t *testing.T, status string) (*IngestionTaskService, *committedStatusEmitter, func() int) {
	t.Helper()
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertTestKB(t, "kb-1", "tenant-1", 1, 0, 0)
	if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-1").Update("vision_generation", 4).Error; err != nil {
		t.Fatal(err)
	}
	insertTestDoc(t, "doc-1", "kb-1", 0, 0)
	insertTestIngestionTaskWithStatus(t, "task-1", "user-1", "doc-1", "kb-1", status)
	reads := 0
	name := "test:gate-kb-read:" + t.Name()
	if err := db.Callback().Query().Before("gorm:query").Register(name, func(tx *gorm.DB) {
		if tx.Statement.Table == "knowledgebase" {
			reads++
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Callback().Query().Remove(name) })
	emitter := &committedStatusEmitter{}
	svc := NewIngestionTaskService()
	svc.SetEventEmitter(emitter)
	return svc, emitter, func() int { return reads }
}

func gateTaskStatus(t *testing.T) string {
	t.Helper()
	task, err := dao.NewIngestionTaskDAO().GetByID(context.Background(), dao.DB, "task-1")
	if err != nil {
		t.Fatal(err)
	}
	return task.Status
}

// P5: RUNNING at the dataset's generation: COMPLETED, and the one "completed"
// event is emitted after the commit (the spy's fresh read sees COMPLETED).
func TestGateCompletesAtTheRunsGeneration(t *testing.T) {
	svc, emitter, _ := gateFixture(t, common.RUNNING)
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	persisted, _, err := svc.MarkCompletedIfGeneration(ctx, "task-1", 4, nil)
	if err != nil {
		t.Fatal(err)
	}
	if persisted != common.COMPLETED {
		t.Fatalf("gate status %q; want COMPLETED", persisted)
	}
	if got := gateTaskStatus(t); got != common.COMPLETED {
		t.Fatalf("status %s; want COMPLETED", got)
	}
	// The event is emitted off the business path (emitLifecycleEventAsync).
	waitForEmitCount(emitter.count, 1)
	emitter.mu.Lock()
	defer emitter.mu.Unlock()
	if len(emitter.logs) != 1 || emitter.logs[0].Status != common.COMPLETED || emitter.statuses[0] != common.COMPLETED {
		t.Fatalf("events %+v seen with statuses %v; want one completed event emitted after the commit", emitter.logs, emitter.statuses)
	}
}

// P6 and P7: RUNNING at another generation, or without the dataset's row:
// ErrVisionGenerationChanged, the task still RUNNING, no event.
func TestGateRefusesAnotherGenerationOrNoDataset(t *testing.T) {
	for name, setup := range map[string]func(t *testing.T){
		"generation bumped": func(*testing.T) {},
		"dataset row absent": func(t *testing.T) {
			if err := dao.DB.Where("id = ?", "kb-1").Delete(&entity.Knowledgebase{}).Error; err != nil {
				t.Fatal(err)
			}
		},
	} {
		t.Run(name, func(t *testing.T) {
			svc, emitter, _ := gateFixture(t, common.RUNNING)
			setup(t)
			stamp := int32(3)
			if name == "dataset row absent" {
				// The zero stamp: a missing row must refuse by itself, not
				// through a zero value that differs from the stamp.
				stamp = 0
			}
			persisted, _, err := svc.MarkCompletedIfGeneration(context.Background(), "task-1", stamp, nil)
			if !errors.Is(err, ErrVisionGenerationChanged) || persisted != "" {
				t.Fatalf("gate %q, %v; want \"\" and ErrVisionGenerationChanged", persisted, err)
			}
			if got := gateTaskStatus(t); got != common.RUNNING {
				t.Fatalf("status %s; want RUNNING (nothing written)", got)
			}
			assertNoEvent(t, svc, emitter)
		})
	}
}

// P8: a terminal task: nil and its status (S3-C2: the caller records that
// status, not DONE), no write, no event, no generation read.
func TestGateLeavesATerminalTask(t *testing.T) {
	for _, status := range []string{common.COMPLETED, common.STOPPED, common.FAILED} {
		t.Run(status, func(t *testing.T) {
			svc, emitter, reads := gateFixture(t, status)
			persisted, _, err := svc.MarkCompletedIfGeneration(context.Background(), "task-1", 3, nil)
			if err != nil || persisted != status {
				t.Fatalf("gate %q, %v; want %s and nil", persisted, err, status)
			}
			if got := gateTaskStatus(t); got != status || reads() != 0 {
				t.Fatalf("status %s, knowledgebase reads %d; want %s, none", got, reads(), status)
			}
			assertNoEvent(t, svc, emitter)
		})
	}
}

// P9: STOPPING and an unstarted task (CREATED, SCHEDULED): the transition
// error with the locked status, no write, no generation read.
func TestGateRefusesANonRunningTask(t *testing.T) {
	for _, status := range []string{common.STOPPING, common.CREATED, common.SCHEDULED} {
		t.Run(status, func(t *testing.T) {
			svc, emitter, reads := gateFixture(t, status)
			persisted, _, err := svc.MarkCompletedIfGeneration(context.Background(), "task-1", 4, nil)
			var transition *InvalidTaskTransitionError
			if !errors.As(err, &transition) || transition.From != status || transition.To != common.COMPLETED || transition.TaskID != "task-1" ||
				persisted != "" {
				t.Fatalf("gate %q, %v; want \"\" and the transition error from %s", persisted, err, status)
			}
			if got := gateTaskStatus(t); got != status || reads() != 0 {
				t.Fatalf("status %s, knowledgebase reads %d; want %s, none", got, reads(), status)
			}
			assertNoEvent(t, svc, emitter)
		})
	}
}

// P10: no task row: common.ErrTaskNotFound.
func TestGateWithoutTheTaskRow(t *testing.T) {
	svc, _, reads := gateFixture(t, common.RUNNING)
	if persisted, _, err := svc.MarkCompletedIfGeneration(context.Background(), "task-gone", 4, nil); !errors.Is(err, common.ErrTaskNotFound) ||
		persisted != "" || reads() != 0 {
		t.Fatalf("gate %q, %v, knowledgebase reads %d; want \"\", ErrTaskNotFound and none", persisted, err, reads())
	}
}

// P35: a nil database is the nil-database error, never a panic.
func TestGateToleratesANilDatabase(t *testing.T) {
	pushServiceDB(t, nil)
	if persisted, _, err := NewIngestionTaskService().MarkCompletedIfGeneration(context.Background(), "task-1", 4, nil); err == nil ||
		err.Error() != "ingestion task: nil database" || persisted != "" {
		t.Fatalf("gate %q, %v; want \"\" and the nil-database error", persisted, err)
	}
}

// P11: the gate's one transaction locks the task row, then the knowledgebase
// row (L18), with the strengths per table read off the gate's own statements
// (the task row FOR UPDATE, the knowledgebase row FOR SHARE); on the MySQL
// dialect the reads are FOR UPDATE and FOR SHARE by primary key.
func TestGateLockOrder(t *testing.T) {
	svc, _, _ := gateFixture(t, common.RUNNING)
	rec := locktest.Record(t, dao.DB)
	var strengths []string
	if err := dao.DB.Callback().Query().Before("gorm:query").Register("test:lock-strength", func(tx *gorm.DB) {
		if c, ok := tx.Statement.Clauses["FOR"]; ok {
			if locking, ok := c.Expression.(clause.Locking); ok {
				strengths = append(strengths, tx.Statement.Table+" "+locking.Strength)
			}
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = dao.DB.Callback().Query().Remove("test:lock-strength") })
	if persisted, _, err := svc.MarkCompletedIfGeneration(context.Background(), "task-1", 4, nil); err != nil || persisted != common.COMPLETED {
		t.Fatalf("gate %q, %v; want COMPLETED and nil", persisted, err)
	}
	rec.AssertFirstTouches(t, []string{"ingestion_task", "knowledgebase"})
	if want := []string{"ingestion_task UPDATE", "knowledgebase SHARE"}; strings.Join(strengths, ",") != strings.Join(want, ",") {
		t.Fatalf("the gate's locking reads %v; want %v", strengths, want)
	}

	db, err := gorm.Open(mysql.New(mysql.Config{DSN: "u:p@tcp(127.0.0.1:1)/ragflow", SkipInitializeWithVersion: true}),
		&gorm.Config{DryRun: true, DisableAutomaticPing: true})
	if err != nil {
		t.Fatal(err)
	}
	var statements []string
	if err := db.Callback().Query().After("gorm:query").Register("test:sql", func(tx *gorm.DB) {
		statements = append(statements, tx.Statement.SQL.String())
	}); err != nil {
		t.Fatal(err)
	}
	ctx := context.Background()
	_, _ = dao.NewIngestionTaskDAO().GetByIDForUpdate(ctx, db, "task-1")
	if _, _, err := dao.NewKnowledgebaseDAO().VisionGenerationForShare(ctx, db, "kb-1"); err != nil {
		t.Fatal(err)
	}
	want := []string{
		"SELECT * FROM `ingestion_task` WHERE id = ? LIMIT ? FOR UPDATE",
		"SELECT `vision_generation` FROM `knowledgebase` WHERE id = ? LIMIT ? FOR SHARE",
	}
	if strings.Join(statements, "\n") != strings.Join(want, "\n") {
		t.Fatalf("statements\n%s\nwant\n%s", strings.Join(statements, "\n"), strings.Join(want, "\n"))
	}
}
