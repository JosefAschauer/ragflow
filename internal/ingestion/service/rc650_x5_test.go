package service

import (
	"context"
	"errors"
	"os"
	"reflect"
	"slices"
	"strings"
	"sync"
	"testing"
	"testing/synctest"

	"go.uber.org/zap"
	"go.uber.org/zap/zapcore"
	"go.uber.org/zap/zaptest/observer"
	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/ingestion/knowledge_compile"
	taskpkg "ragflow/internal/ingestion/task"
	"ragflow/internal/ingestion/testutil"
)

// RC-650 X5 pins on the ingestor's side: the post-run compile (C3), the
// per-delivery slot, the discard and its fence (C4), the stale delete at DONE
// (K11). The runs go through handleAndExecute on the redelivery fixture (a real
// fork run on a recorded sidecar result); the compile itself is a fake that
// fills the slot's record as CompileForkDocument does.

const x5KB, x5Tenant = "trial-kb", "trial-tenant"

var x5New, x5Stale = []string{"new-1", "new-2"}, []string{"stale-1"}

type x5Delete struct {
	tenant, kb string
	ids        []string
	// live and deadline describe the deleter's context: the discard must run on
	// a live context with its own deadline, whatever state the task's is in.
	live, deadline bool
}

func x5Record(ctx context.Context, tenantID, kbID string, ids []string) x5Delete {
	_, deadline := ctx.Deadline()
	return x5Delete{tenant: tenantID, kb: kbID, ids: append([]string(nil), ids...), live: ctx.Err() == nil, deadline: deadline}
}

// x5Entry is one backlog entry the run enqueued, with how many deletes had been
// issued when it was enqueued.
type x5Entry struct {
	eventType        string
	variants         []string
	taskTypes        []string
	deletesAtEnqueue int
}

// x5Publisher records what the run enqueues (the completion's doc_completed
// and the stale repair pair) and how many deletes had been issued at each
// enqueue.
type x5Publisher struct {
	*knowledge_compile.FakeScheduler
	mu        sync.Mutex
	entries   []x5Entry
	variants  [][]string
	taskTypes [][]string
	count     func() int
}

func (p *x5Publisher) EnqueueTx(tx *gorm.DB, tenantID, datasetID string, entries []knowledge_compile.BacklogEntry, opts knowledge_compile.EnqueueOptions) (func(), error) {
	p.mu.Lock()
	for _, entry := range entries {
		p.entries = append(p.entries, x5Entry{eventType: entry.EventType, variants: entry.Variants, taskTypes: entry.TaskTypes, deletesAtEnqueue: p.count()})
		if entry.EventType == string(knowledge_compile.EventTypeCompleted) {
			p.variants = append(p.variants, entry.Variants)
			p.taskTypes = append(p.taskTypes, entry.TaskTypes)
		}
	}
	p.mu.Unlock()
	return p.FakeScheduler.EnqueueTx(tx, tenantID, datasetID, entries, opts)
}

type x5Run struct {
	t         *testing.T
	f         *redeliveryFixture
	pub       *x5Publisher
	logs      *observer.ObservedLogs
	mu        sync.Mutex
	deletes   []x5Delete
	deleteErr error
	compiles  int
	compile   func(ctx context.Context, in taskpkg.ForkCompileInput, rec *taskpkg.ForkCompileRecord) (taskpkg.ForkCompileResult, error)
}

func x5Fill(rec *taskpkg.ForkCompileRecord) {
	rec.TenantID, rec.KbID = x5Tenant, x5KB
	rec.NewIDs = append([]string(nil), x5New...)
	rec.StaleIDs = append([]string(nil), x5Stale...)
}

// x5NewRun builds a fork run whose compile, deleter and publisher are fakes.
func x5NewRun(t *testing.T) *x5Run {
	t.Helper()
	sidecar := &redeliverySidecar{canonical: recordedForkResult(t)}
	r := &x5Run{t: t, f: newRedeliveryFixture(t, sidecar)}
	r.compile = func(_ context.Context, _ taskpkg.ForkCompileInput, rec *taskpkg.ForkCompileRecord) (taskpkg.ForkCompileResult, error) {
		x5Fill(rec)
		return taskpkg.ForkCompileResult{Variants: []string{"wiki"}, TaskTypes: []string{"wiki"}}, nil
	}
	previousCompile, previousDeleter := forkCompileDocument, forkCompileDeleter
	forkCompileDocument = func(ctx context.Context, in taskpkg.ForkCompileInput, rec *taskpkg.ForkCompileRecord) (taskpkg.ForkCompileResult, error) {
		r.mu.Lock()
		r.compiles++
		compile := r.compile
		r.mu.Unlock()
		return compile(ctx, in, rec)
	}
	forkCompileDeleter = func(ctx context.Context, tenantID, kbID string, ids []string) error {
		r.mu.Lock()
		defer r.mu.Unlock()
		r.deletes = append(r.deletes, x5Record(ctx, tenantID, kbID, ids))
		return r.deleteErr
	}
	previousScheduler := knowledge_compile.DefaultPublisher()
	r.pub = &x5Publisher{FakeScheduler: knowledge_compile.NewFakeScheduler(), count: r.deleteCount}
	knowledge_compile.SetScheduler(r.pub)
	// The logger's level is initialised first: common.Error reads it, and a logger
	// set without it panics.
	previousLogger := common.Logger
	common.InitLogger("info", common.FileOutput{}, "")
	core, logs := observer.New(zapcore.DebugLevel)
	common.Logger, r.logs = zap.New(core), logs
	t.Cleanup(func() {
		forkCompileDocument, forkCompileDeleter = previousCompile, previousDeleter
		knowledge_compile.SetScheduler(previousScheduler)
		common.Logger = previousLogger
	})
	return r
}

func (r *x5Run) deleteCount() int {
	r.mu.Lock()
	defer r.mu.Unlock()
	return len(r.deletes)
}

func (r *x5Run) deleted() []x5Delete {
	r.mu.Lock()
	defer r.mu.Unlock()
	return append([]x5Delete(nil), r.deletes...)
}

// deliver hands the task to the handler once and returns its status afterwards.
func (r *x5Run) deliver() string {
	r.t.Helper()
	r.f.ingestor.handleAndExecute(nil, &fakeTaskHandle{msg: common.TaskMessage{TaskID: r.f.taskID, TaskType: common.TaskTypeIngestionTask}})
	var task entity.IngestionTask
	if err := r.f.db.First(&task, "id = ?", r.f.taskID).Error; err != nil {
		r.t.Fatal(err)
	}
	return task.Status
}

func (r *x5Run) logged(marker string) bool {
	for _, entry := range r.logs.All() {
		if strings.Contains(entry.Message, marker) {
			return true
		}
	}
	return false
}

func (r *x5Run) published() int {
	r.pub.mu.Lock()
	defer r.pub.mu.Unlock()
	return len(r.pub.variants)
}

func x5OneDelete(t *testing.T, r *x5Run, want []string) {
	t.Helper()
	got := r.deleted()
	if len(got) != 1 || !reflect.DeepEqual(got[0].ids, want) || got[0].tenant != x5Tenant || got[0].kb != x5KB {
		t.Fatalf("deletes %+v; want exactly one of %v on %s/%s", got, want, x5Tenant, x5KB)
	}
	if !got[0].live || !got[0].deadline {
		t.Fatalf("delete context live %v, with deadline %v; want both", got[0].live, got[0].deadline)
	}
}

// ---- P55 ---------------------------------------------------------------------

func TestRC650X5P55_CompileAfterTheRun(t *testing.T) {
	t.Run("success stages the variants and task types; the DONE publish carries them", func(t *testing.T) {
		r := x5NewRun(t)
		r.compile = func(_ context.Context, in taskpkg.ForkCompileInput, rec *taskpkg.ForkCompileRecord) (taskpkg.ForkCompileResult, error) {
			rec.TenantID, rec.KbID = x5Tenant, x5KB
			if in.Tenant == nil || in.KB == nil || in.Doc == nil || in.Tenant.ID != x5Tenant || in.KB.ID != x5KB || in.Doc.ID != r.f.docID {
				t.Errorf("compile input %+v; want the document's tenant, dataset and document", in)
			}
			return taskpkg.ForkCompileResult{Variants: []string{"tree", "wiki"}, TaskTypes: []string{"mind_map", "wiki"}}, nil
		}
		if status := r.deliver(); status != common.COMPLETED {
			t.Fatalf("task %s; want COMPLETED", status)
		}
		if r.compiles != 1 || r.published() != 1 ||
			!reflect.DeepEqual(r.pub.variants[0], []string{"tree", "wiki"}) || !reflect.DeepEqual(r.pub.taskTypes[0], []string{"mind_map", "wiki"}) {
			t.Fatalf("compiles %d, publishes %d variants %v task types %v", r.compiles, r.published(), r.pub.variants, r.pub.taskTypes)
		}
		if len(r.deleted()) != 0 {
			t.Fatalf("deletes %+v on a clean compile with nothing stale", r.deleted())
		}
	})

	t.Run("a compile failure is logged, discarded once, and the document still completes without variants", func(t *testing.T) {
		r := x5NewRun(t)
		r.compile = func(_ context.Context, _ taskpkg.ForkCompileInput, rec *taskpkg.ForkCompileRecord) (taskpkg.ForkCompileResult, error) {
			rec.TenantID, rec.KbID, rec.NewIDs = x5Tenant, x5KB, append([]string(nil), x5New...)
			return taskpkg.ForkCompileResult{Variants: []string{"wiki"}, CompileErr: errors.New("map put failed")}, nil
		}
		if status := r.deliver(); status != common.COMPLETED {
			t.Fatalf("task %s; want COMPLETED", status)
		}
		if !r.logged("COMPILE-FAILED") || r.published() != 0 {
			t.Fatalf("COMPILE-FAILED logged %v, publishes %d; want logged and nothing staged", r.logged("COMPILE-FAILED"), r.published())
		}
		x5OneDelete(t, r, x5New)
	})

	t.Run("an error that stops the run is returned: the task fails and nothing is staged", func(t *testing.T) {
		r := x5NewRun(t)
		r.compile = func(_ context.Context, _ taskpkg.ForkCompileInput, rec *taskpkg.ForkCompileRecord) (taskpkg.ForkCompileResult, error) {
			x5Fill(rec)
			return taskpkg.ForkCompileResult{}, errors.New("the run stopped")
		}
		if status := r.deliver(); status != common.FAILED || r.published() != 0 {
			t.Fatalf("task %s, publishes %d; want FAILED and none", status, r.published())
		}
	})

	t.Run("no slot: no compile call and COMPILE-NO-SLOT", func(t *testing.T) {
		r := x5NewRun(t)
		ingestor := r.f.ingestor
		inner := ingestor.runDocumentTask
		ingestor.runDocumentTask = func(ctx context.Context, task *entity.IngestionTask) error {
			ingestor.forkCompileMu.Lock()
			delete(ingestor.forkCompileSlots, task.ID)
			ingestor.forkCompileMu.Unlock()
			return inner(ctx, task)
		}
		if status := r.deliver(); status != common.COMPLETED {
			t.Fatalf("task %s; want COMPLETED", status)
		}
		if r.compiles != 0 || !r.logged("COMPILE-NO-SLOT") || r.published() != 0 {
			t.Fatalf("compiles %d, COMPILE-NO-SLOT logged %v, publishes %d; want no compile, the warning and no event", r.compiles, r.logged("COMPILE-NO-SLOT"), r.published())
		}
	})
}

// ---- P59 ---------------------------------------------------------------------

func x5SetTaskStatus(t *testing.T, db *gorm.DB, taskID, status string) {
	t.Helper()
	if err := db.Model(&entity.IngestionTask{}).Where("id = ?", taskID).Update("status", status).Error; err != nil {
		t.Fatal(err)
	}
}

// TestRC650X5P59_DiscardAndStaleDelete pins the attempt-scoped discard at each
// clear site (D1-D6, D12), its fence (D7), its failure (D9), the stale delete
// at DONE (D11), the F1 case (D13), the record reset and the slot's identity.
func TestRC650X5P59_DiscardAndStaleDelete(t *testing.T) {
	fillThen := func(r *x5Run, after func(ctx context.Context)) {
		r.compile = func(ctx context.Context, _ taskpkg.ForkCompileInput, rec *taskpkg.ForkCompileRecord) (taskpkg.ForkCompileResult, error) {
			x5Fill(rec)
			after(ctx)
			return taskpkg.ForkCompileResult{Variants: []string{"wiki"}, TaskTypes: []string{"wiki"}}, nil
		}
	}
	failWith := func(r *x5Run, err error) {
		r.compile = func(_ context.Context, _ taskpkg.ForkCompileInput, rec *taskpkg.ForkCompileRecord) (taskpkg.ForkCompileResult, error) {
			x5Fill(rec)
			return taskpkg.ForkCompileResult{}, err
		}
	}

	// D1-D6: each clear site deletes exactly NewIDs, never StaleIDs, and the
	// status the site writes is unchanged.
	sites := []struct {
		name   string
		arm    func(r *x5Run)
		status string
	}{
		{"A1c user cancel", func(r *x5Run) { failWith(r, context.Canceled) }, common.STOPPED},
		{"A1d timeout", func(r *x5Run) { failWith(r, context.DeadlineExceeded) }, common.FAILED},
		{"A1e plain failure", func(r *x5Run) { failWith(r, errors.New("boom")) }, common.FAILED},
		{"A3 settled to another terminal status", func(r *x5Run) {
			fillThen(r, func(context.Context) { x5SetTaskStatus(r.t, r.f.db, r.f.taskID, common.STOPPED) })
		}, common.STOPPED},
		{"A4 vision generation changed", func(r *x5Run) {
			fillThen(r, func(context.Context) {
				if err := r.f.db.Model(&entity.Knowledgebase{}).Where("id = ?", r.f.kbID).Update("vision_generation", 99).Error; err != nil {
					r.t.Fatal(err)
				}
			})
		}, common.FAILED},
		{"A5 panic", func(r *x5Run) { fillThen(r, func(context.Context) { panic("injected compile panic") }) }, common.FAILED},
	}
	for _, site := range sites {
		t.Run(site.name, func(t *testing.T) {
			r := x5NewRun(t)
			site.arm(r)
			if status := r.deliver(); status != site.status {
				t.Fatalf("task %s; want %s", status, site.status)
			}
			x5OneDelete(t, r, x5New)
			if r.published() != 0 {
				t.Errorf("a discarded attempt published %d events", r.published())
			}
		})
	}

	t.Run("D7 a root cancel (shutdown) before the discard: the rows stay for the redelivery", func(t *testing.T) {
		r := x5NewRun(t)
		fillThen(r, func(context.Context) {
			r.f.ingestor.cancel()
			panic("compile panicked during shutdown")
		})
		r.deliver()
		if got := r.deleted(); len(got) != 0 {
			t.Fatalf("deletes %+v after a root cancel; want none", got)
		}
	})

	t.Run("D9 a failed discard is logged and changes no status", func(t *testing.T) {
		for _, tc := range []struct {
			name   string
			arm    func(r *x5Run)
			status string
		}{
			{"A1e", func(r *x5Run) { failWith(r, errors.New("boom")) }, common.FAILED},
			{"F1", func(r *x5Run) {
				r.compile = func(_ context.Context, _ taskpkg.ForkCompileInput, rec *taskpkg.ForkCompileRecord) (taskpkg.ForkCompileResult, error) {
					rec.TenantID, rec.KbID, rec.NewIDs = x5Tenant, x5KB, append([]string(nil), x5New...)
					return taskpkg.ForkCompileResult{CompileErr: errors.New("insert failed")}, nil
				}
			}, common.COMPLETED},
		} {
			t.Run(tc.name, func(t *testing.T) {
				r := x5NewRun(t)
				r.deleteErr = errors.New("engine down")
				tc.arm(r)
				if status := r.deliver(); status != tc.status || !r.logged("DISCARD-FAILED") || r.deleteCount() != 1 {
					t.Fatalf("task %s, DISCARD-FAILED logged %v, deletes %d; want %s, logged, one", status, r.logged("DISCARD-FAILED"), r.deleteCount(), tc.status)
				}
			})
		}
	})

	t.Run("D11 DONE deletes exactly StaleIDs; the event commits before it and the pair follows it", func(t *testing.T) {
		r := x5NewRun(t)
		if status := r.deliver(); status != common.COMPLETED {
			t.Fatalf("task %s; want COMPLETED", status)
		}
		x5OneDelete(t, r, x5Stale)
		completed, deleted := string(knowledge_compile.EventTypeCompleted), string(knowledge_compile.EventTypeDeleted)
		var got []string
		var at []int
		for _, entry := range r.pub.entries {
			got, at = append(got, entry.eventType), append(at, entry.deletesAtEnqueue)
		}
		if !reflect.DeepEqual(got, []string{completed, deleted, completed}) || !reflect.DeepEqual(at, []int{0, 1, 1}) {
			t.Fatalf("enqueued %v with deletes issued %v; want [doc_completed doc_deleted doc_completed] at [0 1 1]", got, at)
		}
	})

	t.Run("D13 a compile failure after a write: one discard, no stale delete at DONE", func(t *testing.T) {
		r := x5NewRun(t)
		r.compile = func(_ context.Context, _ taskpkg.ForkCompileInput, rec *taskpkg.ForkCompileRecord) (taskpkg.ForkCompileResult, error) {
			rec.TenantID, rec.KbID, rec.NewIDs = x5Tenant, x5KB, append([]string(nil), x5New...)
			return taskpkg.ForkCompileResult{CompileErr: errors.New("MAP put failed")}, nil
		}
		if status := r.deliver(); status != common.COMPLETED {
			t.Fatalf("task %s; want COMPLETED", status)
		}
		x5OneDelete(t, r, x5New)
	})

	t.Run("F4 a panic after DONE keeps the DONE attempt's rows", func(t *testing.T) {
		r := x5NewRun(t)
		var mu sync.Mutex
		var calls [][]string
		forkCompileDeleter = func(_ context.Context, _, _ string, ids []string) error {
			mu.Lock()
			calls = append(calls, append([]string(nil), ids...))
			mu.Unlock()
			if slices.Contains(ids, x5Stale[0]) {
				panic("the stale delete failed hard")
			}
			return nil
		}
		if status := r.deliver(); status != common.COMPLETED {
			t.Fatalf("task %s; want COMPLETED", status)
		}
		mu.Lock()
		defer mu.Unlock()
		if len(calls) == 0 || !slices.Contains(calls[0], x5Stale[0]) {
			t.Fatalf("delete calls %v; want the stale delete first", calls)
		}
		for _, ids := range calls {
			for _, id := range x5New {
				if slices.Contains(ids, id) {
					t.Fatalf("delete calls %v: the DONE document's row %s was deleted", calls, id)
				}
			}
		}
	})

	t.Run("F1 the slot holds the run lease's context, not the task's root", func(t *testing.T) {
		r := x5NewRun(t)
		var held <-chan struct{}
		r.compile = func(_ context.Context, _ taskpkg.ForkCompileInput, rec *taskpkg.ForkCompileRecord) (taskpkg.ForkCompileResult, error) {
			x5Fill(rec)
			held = r.f.ingestor.forkCompileSlotOf(r.f.taskID).leaseCtx.Done()
			return taskpkg.ForkCompileResult{Variants: []string{"wiki"}}, nil
		}
		if status := r.deliver(); status != common.COMPLETED {
			t.Fatalf("task %s; want COMPLETED", status)
		}
		// The task's root context shares the ingestor context's done channel; the
		// lease context is its own cancel-cause child, the only one a lost lease
		// cancels. The lost-lease cell above drives the loss itself.
		if held == nil || held == r.f.ingestor.ctx.Done() {
			t.Fatalf("slot context done channel %v, ingestor root %v; want the lease's own context", held, r.f.ingestor.ctx.Done())
		}
	})

	t.Run("a lost run lease: the A5 discard deletes nothing", func(t *testing.T) {
		// The fixture of TestLostRunLeaseCancelsTheRunningAttempt: the lease lapses in
		// fake time (renew false). The attempt fills the slot's record as the compile
		// does and blocks until its context ends with the lapse, so the discard site
		// runs after the lease is lost: only a slot context that the lapse cancels
		// fences it. The fork runner (whose admission state is process-wide and not
		// bubble-safe) is replaced by the runDocumentTask override.
		synctest.Test(t, func(t *testing.T) {
			forkmodetest.On(t)
			db := testutil.SetupTestDB(t)
			t.Cleanup(testutil.ReplaceDBForTest(t, db))
			_, kbID, _, taskID := testutil.SeedTestData(t, db)
			x5SetTaskStatus(t, db, taskID, common.SCHEDULED)
			if err := db.Create(&entity.ForkDatasetProfile{KbID: kbID, Profile: entity.ForkProfileV1}).Error; err != nil {
				t.Fatal(err)
			}
			useRunLocks(t, func(string, string) (forkrun.Lock, error) { return fakeForkLock{acquire: true, renew: false}, nil })
			var mu sync.Mutex
			var deletes []x5Delete
			previous := forkCompileDeleter
			forkCompileDeleter = func(ctx context.Context, tenantID, kbID string, ids []string) error {
				mu.Lock()
				defer mu.Unlock()
				deletes = append(deletes, x5Record(ctx, tenantID, kbID, ids))
				return nil
			}
			t.Cleanup(func() { forkCompileDeleter = previous })
			ingestor := newUnitIngestor("test-x5-lease-lost", 1)
			filled, lost := false, false
			ingestor.runDocumentTask = func(ctx context.Context, task *entity.IngestionTask) error {
				slot := ingestor.forkCompileSlotOf(task.ID)
				if slot == nil {
					t.Error("no compile slot for the running delivery")
					return nil
				}
				x5Fill(&slot.rec)
				filled = true
				<-ctx.Done()
				lost = forkrun.LeaseLost(ctx, nil)
				panic("the attempt panicked after its run lease was lost")
			}
			handle := &subjectTaskHandle{msg: common.TaskMessage{TaskID: taskID, TaskType: common.TaskTypeIngestionTask}, subject: "high.tasks.RAGFLOW"}
			ingestor.handleAndExecute(nil, handle)
			if !filled || !lost {
				t.Fatalf("record filled %v, attempt ended by a lost lease %v; want both", filled, lost)
			}
			mu.Lock()
			got := append([]x5Delete(nil), deletes...)
			mu.Unlock()
			if len(got) != 0 {
				t.Fatalf("deletes %+v after the run lease was lost; want none (a newer delivery may own the rows)", got)
			}
		})
	})

	t.Run("D8 a delivery whose compile never ran discards nothing", func(t *testing.T) {
		r := x5NewRun(t)
		r.compile = func(context.Context, taskpkg.ForkCompileInput, *taskpkg.ForkCompileRecord) (taskpkg.ForkCompileResult, error) {
			return taskpkg.ForkCompileResult{}, errors.New("boom")
		}
		if status := r.deliver(); status != common.FAILED || r.deleteCount() != 0 {
			t.Fatalf("task %s, deletes %d; want FAILED and no engine call", status, r.deleteCount())
		}
	})

	t.Run("a discard whose status write fails is redelivered and recompiled", func(t *testing.T) {
		r := x5NewRun(t)
		failWith(r, errors.New("boom"))
		var failed bool
		name := "test:x5-fail-status:" + t.Name()
		if err := r.f.db.Callback().Update().Before("gorm:update").Register(name, func(tx *gorm.DB) {
			if updates, ok := tx.Statement.Dest.(map[string]any); ok && tx.Statement.Table == "ingestion_task" && updates["status"] == common.FAILED && !failed {
				failed = true
				_ = tx.AddError(errors.New("db down"))
			}
		}); err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() { _ = r.f.db.Callback().Update().Remove(name) })
		if status := r.deliver(); status != common.RUNNING || r.deleteCount() != 1 || r.compiles != 1 {
			t.Fatalf("first delivery: task %s, deletes %d, compiles %d; want RUNNING (the write failed), one discard, one compile", status, r.deleteCount(), r.compiles)
		}
		r.deliver()
		if r.compiles != 2 || r.deleteCount() != 2 {
			t.Fatalf("redelivery: compiles %d, deletes %d; want the compile again and its discard", r.compiles, r.deleteCount())
		}
	})
}

// TestRC650X5P59_SlotAndRecord pins the helpers directly: the slot's identity
// (a stale close never removes a newer delivery's slot), the create that
// replaces, the fence and the record reset.
func TestRC650X5P59_SlotAndRecord(t *testing.T) {
	var deletes []x5Delete
	previous := forkCompileDeleter
	forkCompileDeleter = func(ctx context.Context, tenantID, kbID string, ids []string) error {
		deletes = append(deletes, x5Record(ctx, tenantID, kbID, ids))
		return nil
	}
	t.Cleanup(func() { forkCompileDeleter = previous })

	t.Run("slot identity: closing the older slot leaves the newer one", func(t *testing.T) {
		e := &Ingestor{}
		closeA := e.openForkCompileSlot("task", t.Context())
		slotA := e.forkCompileSlotOf("task")
		closeB := e.openForkCompileSlot("task", t.Context())
		slotB := e.forkCompileSlotOf("task")
		if slotA == nil || slotB == nil || slotA == slotB {
			t.Fatal("each open must make its own slot")
		}
		closeA()
		if got := e.forkCompileSlotOf("task"); got != slotB {
			t.Fatalf("after the older close the slot is %p; want the newer %p", got, slotB)
		}
		closeB()
		if got := e.forkCompileSlotOf("task"); got != nil {
			t.Fatalf("after the owner's close the slot is %p; want none", got)
		}
	})

	t.Run("create replaces: the lookup returns the newer slot and the compile fills it", func(t *testing.T) {
		e := &Ingestor{}
		e.openForkCompileSlot("task", t.Context())
		older := e.forkCompileSlotOf("task")
		e.openForkCompileSlot("task", t.Context())
		newer := e.forkCompileSlotOf("task")
		if newer == older {
			t.Fatal("the second open kept the first delivery's slot")
		}
		x5Fill(&newer.rec)
		if got := e.forkCompileSlotOf("task"); !reflect.DeepEqual(got.rec.NewIDs, x5New) {
			t.Fatalf("the compile's record is not in the slot a lookup returns: %+v", got.rec)
		}
	})

	t.Run("the fence: a done lease context deletes nothing, on a live context the discard runs", func(t *testing.T) {
		deletes = nil
		e := &Ingestor{}
		lease, lost := context.WithCancelCause(t.Context())
		e.openForkCompileSlot("fenced", lease)
		x5Fill(&e.forkCompileSlotOf("fenced").rec)
		// A user stop and a lost lease together: the task's context is done too.
		stopped, stop := context.WithCancel(t.Context())
		stop()
		lost(errors.New("lease lost"))
		e.discardForkCompileDetached(stopped, "fenced")
		e.deleteForkCompileStale(stopped, "fenced")
		if len(deletes) != 0 {
			t.Fatalf("deletes %+v under a done lease context; want none", deletes)
		}

		e.openForkCompileSlot("live", t.Context())
		x5Fill(&e.forkCompileSlotOf("live").rec)
		e.discardForkCompileDetached(stopped, "live")
		if len(deletes) != 1 || !reflect.DeepEqual(deletes[0].ids, x5New) {
			t.Fatalf("deletes %+v; want the attempt's NewIDs even when the task's own context is done (a user stop)", deletes)
		}
		// F2: the delete runs on its own live, bounded context, not the stopped task's.
		if !deletes[0].live || !deletes[0].deadline {
			t.Fatalf("delete context live %v, with deadline %v after a user stop; want a detached context with a deadline", deletes[0].live, deletes[0].deadline)
		}
	})

	t.Run("the stale delete on a cancelled task context runs detached: live, with a deadline", func(t *testing.T) {
		deletes = nil
		e := &Ingestor{}
		e.openForkCompileSlot("stopped", t.Context())
		x5Fill(&e.forkCompileSlotOf("stopped").rec)
		stopped, stop := context.WithCancel(t.Context())
		stop()
		e.deleteForkCompileStale(stopped, "stopped")
		if len(deletes) != 1 || !reflect.DeepEqual(deletes[0].ids, x5Stale) {
			t.Fatalf("deletes %+v; want one delete of StaleIDs while the lease context is live", deletes)
		}
		if !deletes[0].live || !deletes[0].deadline {
			t.Fatalf("delete context live %v, with deadline %v; want a detached context with a deadline", deletes[0].live, deletes[0].deadline)
		}
	})

	t.Run("the record is reset: a second site deletes nothing and the stale delete never follows a discard", func(t *testing.T) {
		deletes = nil
		e := &Ingestor{}
		e.openForkCompileSlot("task", t.Context())
		x5Fill(&e.forkCompileSlotOf("task").rec)
		e.discardForkCompileDetached(t.Context(), "task")
		e.discardForkCompileDetached(t.Context(), "task")
		e.deleteForkCompileStale(t.Context(), "task")
		if len(deletes) != 1 || !reflect.DeepEqual(deletes[0].ids, x5New) {
			t.Fatalf("deletes %+v; want one delete of NewIDs", deletes)
		}
		if rec := e.forkCompileSlotOf("task").rec; len(rec.NewIDs)+len(rec.StaleIDs) != 0 {
			t.Fatalf("record %+v after the discard; want it reset", rec)
		}
	})

	t.Run("the stale delete: exactly StaleIDs, once, none without a slot", func(t *testing.T) {
		deletes = nil
		e := &Ingestor{}
		e.deleteForkCompileStale(t.Context(), "none")
		e.discardForkCompileDetached(t.Context(), "none")
		e.openForkCompileSlot("task", t.Context())
		x5Fill(&e.forkCompileSlotOf("task").rec)
		e.deleteForkCompileStale(t.Context(), "task")
		e.deleteForkCompileStale(t.Context(), "task")
		if len(deletes) != 1 || !reflect.DeepEqual(deletes[0].ids, x5Stale) {
			t.Fatalf("deletes %+v; want one delete of StaleIDs", deletes)
		}
	})
}

// ---- P511 --------------------------------------------------------------------

// funcBody returns the source of the named function or method of src.
func x5FuncBody(t *testing.T, src, signature string) string {
	t.Helper()
	start := strings.Index(src, signature)
	if start < 0 {
		t.Fatalf("function %q not found", signature)
	}
	end := strings.Index(src[start:], "\n}\n")
	if end < 0 {
		t.Fatalf("function %q has no end", signature)
	}
	return src[start : start+end]
}

// TestRC650X5P511_ClearSiteInventory counts the discard, the stale delete and the
// slot calls per function, so removing or moving any one fails it.
func TestRC650X5P511_ClearSiteInventory(t *testing.T) {
	read := func(name string) string {
		body, err := os.ReadFile(name)
		if err != nil {
			t.Fatal(err)
		}
		return string(body)
	}
	service, fork := read("ingestion_service.go"), read("fork_document.go")
	for _, tc := range []struct {
		src, signature, call string
		want                 int
	}{
		{service, "func (e *Ingestor) runTask(", "discardForkCompileDetached(", 4},
		{service, "func (e *Ingestor) runTask(", "deleteForkCompileStale(", 1},
		{service, "func (e *Ingestor) failVisionGenerationChanged(", "discardForkCompileDetached(", 1},
		{service, "func (e *Ingestor) settleMessage(", "discardForkCompileDetached(", 1},
		{fork, "func (e *Ingestor) runForkDocument(", "discardForkCompileDetached(", 1},
		{service, "func (e *Ingestor) handleAndExecute(", "openForkCompileSlot(", 1},
		{service, "func (e *Ingestor) handleAndExecute(", "defer closeSlot()", 1},
	} {
		body := x5FuncBody(t, tc.src, tc.signature)
		if got := strings.Count(body, tc.call); got != tc.want {
			t.Errorf("%s: %d calls of %s; want %d", tc.signature, got, tc.call, tc.want)
		}
	}

	handler := x5FuncBody(t, service, "func (e *Ingestor) handleAndExecute(")
	claim, open, execute := strings.Index(handler, "e.claimTask("), strings.Index(handler, "e.openForkCompileSlot("), strings.Index(handler, "e.executeTaskWithHeartbeat(")
	if claim < 0 || open < claim || execute < open {
		t.Errorf("handleAndExecute: claimTask at %d, slot open at %d, execute at %d; want the slot opened after the claim and before the run", claim, open, execute)
	}
	run := x5FuncBody(t, service, "func (e *Ingestor) runTask(")
	stale, repair := strings.Index(run, "e.deleteForkCompileStale("), strings.Index(run, "e.enqueueStaleRepair(")
	clearDone := strings.Index(run[max(repair, 0):], "e.clearPendingCompileEvent(task.ID)")
	if stale < 0 || repair < stale || clearDone < 0 {
		t.Errorf("runTask: stale delete at %d, repair pair at %d, clear after the pair at %d; want the delete, then the pair, then the clear", stale, repair, clearDone)
	}
	if strings.Contains(service, "publishPendingCompileEvent") {
		t.Error("ingestion_service.go still names publishPendingCompileEvent; the completion's event is enqueued in the completion transaction")
	}
}
