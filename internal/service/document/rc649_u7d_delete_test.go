package document

import (
	"context"
	"errors"
	"slices"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"go.uber.org/zap"
	"go.uber.org/zap/zapcore"
	"go.uber.org/zap/zaptest/observer"
	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/dao/locktest"
	"ragflow/internal/engine"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode"
	"ragflow/internal/service"
)

// RC-649 U7d (rc649_u7_design_20261214.md B4, B5, B7; brief
// rc649_u7d_implementer_brief.md): the doc_deleted commits with the document
// row delete (EnqueueTx, OnlyIfScheduled, an empty snapshot allowed), and the
// exits that keep the row after the first sweep enqueue it best effort. The
// fixture is rc649DocDeleteSetup with the sqlite scheduler on the seeded
// dao.DB (the kc tables live in it), never a fake: a fake ignores the
// transaction and OnlyIfScheduled.

// u7dFixture is the document-delete setup (doc-1 in kb-1, a recording engine
// holding rows, a metadata service on it) with the production scheduler on
// dao.DB. ensure creates the kb-1 scheduling row; q is the notify queue.
func u7dFixture(t *testing.T, ensure bool, q engine.MessageQueue, rows ...map[string]any) (*rc649Env, *rc649DocDeleteEngine) {
	t.Helper()
	env := rc649Setup(t, rows...)
	eng := &rc649DocDeleteEngine{rc649Store: env.store, log: env.log}
	env.svc.docEngine = eng
	env.svc.metadataSvc = service.NewMetadataServiceForTest(dao.NewKnowledgebaseDAO(), eng)
	u7cScheduler(t, q, ensure)
	return env, eng
}

// u7dCompiledRows are the rows of a compiled document: variants tree and wiki.
func u7dCompiledRows() []map[string]any {
	return []map[string]any{rc649Compiled(), rc649Staging(), rc649Source("s-1")}
}

// u7dBacklogRows is every backlog row of the dataset in queue order.
func u7dBacklogRows(t testing.TB) []entity.KnowledgeCompileEntry {
	t.Helper()
	var rows []entity.KnowledgeCompileEntry
	if err := dao.DB.Table(u7cBacklogTable).Order("queue_position").Find(&rows).Error; err != nil {
		t.Fatal(err)
	}
	return rows
}

// u7dWantDeleted fails unless the backlog is exactly one doc_deleted of doc-1
// with the variants and task types given (nil: none).
func u7dWantDeleted(t testing.TB, variants, taskTypes []string) {
	t.Helper()
	rows := u7dBacklogRows(t)
	if len(rows) != 1 {
		t.Fatalf("backlog rows %+v, want exactly one doc_deleted of doc-1", rows)
	}
	row := rows[0]
	if row.DocID != "doc-1" || row.EventType != "doc_deleted" || !slices.Equal(row.Variants, variants) || !slices.Equal(row.TaskTypes, taskTypes) {
		t.Fatalf("backlog row %+v, want doc-1 doc_deleted variants %v task types %v", row, variants, taskTypes)
	}
}

func u7dWantBacklogEmpty(t testing.TB) {
	t.Helper()
	if rows := u7dBacklogRows(t); len(rows) != 0 {
		t.Fatalf("backlog rows %+v, want none", rows)
	}
}

func u7dDocNum(t testing.TB) int64 {
	t.Helper()
	var kb entity.Knowledgebase
	if err := dao.DB.First(&kb, "id = ?", "kb-1").Error; err != nil {
		t.Fatal(err)
	}
	return kb.DocNum
}

// u7dSnapshot is the variant snapshot the delete takes from the compiled rows.
func u7dSnapshot(t *testing.T, env *rc649Env) (variants, taskTypes []string) {
	t.Helper()
	variants, taskTypes, err := env.svc.documentKnowledgeCompileTypes(t.Context(), "tenant-1", "kb-1", "doc-1")
	if err != nil {
		t.Fatal(err)
	}
	if !slices.Equal(variants, []string{"tree", "wiki"}) || len(taskTypes) == 0 {
		t.Fatalf("fixture snapshot %v / %v, want variants tree,wiki and task types", variants, taskTypes)
	}
	return variants, taskTypes
}

// u7dObserveDocumentDelete records the number of backlog rows at every delete
// of a document row, read through the delete's own connection.
func u7dObserveDocumentDelete(t *testing.T) *[]int64 {
	t.Helper()
	var seen []int64
	var mu sync.Mutex
	name := "u7d:observe-document-delete:" + t.Name()
	callbacks := dao.DB.Callback()
	if err := callbacks.Delete().Before("gorm:delete").Register(name, func(tx *gorm.DB) {
		if tx.Statement.Table != "document" {
			return
		}
		var n int64
		if err := tx.Session(&gorm.Session{NewDB: true}).Table(u7cBacklogTable).Count(&n).Error; err != nil {
			_ = tx.AddError(err)
			return
		}
		mu.Lock()
		seen = append(seen, n)
		mu.Unlock()
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = callbacks.Delete().Remove(name) })
	return &seen
}

// u7dWarnings captures the Warn entries of the test.
func u7dWarnings(t *testing.T) *observer.ObservedLogs {
	t.Helper()
	core, logs := observer.New(zapcore.WarnLevel)
	previous := common.Logger
	common.Logger = zap.New(core)
	t.Cleanup(func() { common.Logger = previous })
	return logs
}

// u7dDelete runs the path under test: full is deleteDocumentFull, keep is
// RemoveDocumentKeepFile.
func u7dDelete(t *testing.T, path string, svc *DocumentService) error {
	t.Helper()
	if path == "keep" {
		return svc.RemoveDocumentKeepFile(t.Context(), "doc-1")
	}
	return svc.deleteDocumentFull(t.Context(), "doc-1")
}

// u7dCountingQueue is the notify queue: it counts the wake-ups and records
// whether doc-1's row was already gone at each.
type u7dCountingQueue struct {
	engine.MessageQueue
	mu       sync.Mutex
	rowsSeen []bool
	readErr  error
}

func (q *u7dCountingQueue) PublishKnowledgeCompile(string, []byte) error {
	q.mu.Lock()
	defer q.mu.Unlock()
	_, err := dao.NewDocumentDAO().GetByID(context.Background(), dao.DB, "doc-1")
	switch {
	case err == nil:
		q.rowsSeen = append(q.rowsSeen, true)
	case dao.IsNotFoundErr(err):
		q.rowsSeen = append(q.rowsSeen, false)
	default:
		q.readErr = err
	}
	return nil
}

// D1: the document row delete commits the doc_deleted, so it is not in the
// backlog yet when the row is deleted (base published it before the row).
func TestRC649U7dD1_DeletedEventCommitsWithTheRow(t *testing.T) {
	for _, path := range []string{"full", "keep"} {
		t.Run(path, func(t *testing.T) {
			env, _ := u7dFixture(t, true, nil, u7dCompiledRows()...)
			variants, taskTypes := u7dSnapshot(t, env)
			seen := u7dObserveDocumentDelete(t)
			if err := u7dDelete(t, path, env.svc); err != nil {
				t.Fatalf("%s: %v", path, err)
			}
			if rc649DocRowKept(t) {
				t.Fatal("document row kept, want it deleted")
			}
			u7dWantDeleted(t, variants, taskTypes)
			if !slices.Equal(*seen, []int64{0}) {
				t.Fatalf("backlog rows at the document delete %v, want [0] (the event commits with the row)", *seen)
			}
		})
	}
}

// D2: a document with no compiled rows (an empty snapshot) still enqueues its
// doc_deleted, with no variants (RC-670).
func TestRC649U7dD2_EmptySnapshotStillEnqueues(t *testing.T) {
	env, _ := u7dFixture(t, true, nil, rc649Source("s-1"))
	if err := env.svc.deleteDocumentFull(t.Context(), "doc-1"); err != nil {
		t.Fatalf("deleteDocumentFull: %v", err)
	}
	if rc649DocRowKept(t) {
		t.Fatal("document row kept, want it deleted")
	}
	u7dWantDeleted(t, nil, nil)
}

// D2n: with no document engine no sweep runs, and the row delete still
// appends the doc_deleted.
func TestRC649U7dD2n_NilEngineStillEnqueues(t *testing.T) {
	env, _ := u7dFixture(t, true, nil, u7dCompiledRows()...)
	env.svc.docEngine = nil
	env.svc.metadataSvc = nil
	if err := env.svc.deleteDocumentFull(t.Context(), "doc-1"); err != nil {
		t.Fatalf("deleteDocumentFull: %v", err)
	}
	if rc649DocRowKept(t) {
		t.Fatal("document row kept, want it deleted")
	}
	u7dWantDeleted(t, nil, nil)
}

// D4a: the backlog insert fails once: the row delete rolls back with it
// (DELETE-ENQUEUE-FAILED, row and counters kept), and the best effort, which
// is the second insert, lands the doc_deleted.
func TestRC649U7dD4a_RowTxEnqueueFailureRollsTheDeleteBack(t *testing.T) {
	for _, path := range []string{"full", "keep"} {
		t.Run(path, func(t *testing.T) {
			env, _ := u7dFixture(t, true, nil, u7dCompiledRows()...)
			variants, taskTypes := u7dSnapshot(t, env)
			u7cFailBacklogInsert(t, func(attempt int) bool { return attempt == 1 })
			err := u7dDelete(t, path, env.svc)
			if err == nil || !strings.Contains(err.Error(), "DELETE-ENQUEUE-FAILED") {
				t.Fatalf("%s = %v, want DELETE-ENQUEUE-FAILED", path, err)
			}
			if !rc649DocRowKept(t) {
				t.Fatal("document row deleted, want it kept (rolled back with the event)")
			}
			if got := u7dDocNum(t); got != 1 {
				t.Fatalf("kb doc_num %d, want 1 (rolled back)", got)
			}
			u7dWantDeleted(t, variants, taskTypes)
		})
	}
}

// D4b: the metadata delete fails after the sweeps: the row stays, and the
// best effort enqueues the doc_deleted (the row-delete tx never ran).
func TestRC649U7dD4b_MetadataFailureEnqueuesBestEffort(t *testing.T) {
	env, eng := u7dFixture(t, true, nil, u7dCompiledRows()...)
	variants, taskTypes := u7dSnapshot(t, env)
	failure := errors.New("metadata store down")
	meta := &u7dMetadataFailEngine{rc649DocDeleteEngine: eng, err: failure}
	env.svc.docEngine = meta
	env.svc.metadataSvc = service.NewMetadataServiceForTest(dao.NewKnowledgebaseDAO(), meta)
	if err := env.svc.deleteDocumentFull(t.Context(), "doc-1"); !errors.Is(err, failure) {
		t.Fatalf("deleteDocumentFull = %v, want %v", err, failure)
	}
	if !rc649DocRowKept(t) {
		t.Fatal("document row deleted, want it kept")
	}
	u7dWantDeleted(t, variants, taskTypes)
}

type u7dMetadataFailEngine struct {
	*rc649DocDeleteEngine
	err error
}

func (e *u7dMetadataFailEngine) DeleteMetadata(context.Context, map[string]any, string) (int64, error) {
	return 0, e.err
}

// D4c: bump 2 or the final sweep fails: the error returns, the row and the
// metadata stay, and the doc_deleted is enqueued best effort.
func TestRC649U7dD4c_FenceFailureEnqueuesBestEffort(t *testing.T) {
	failure := errors.New("injected failure")
	for _, tc := range []struct {
		name  string
		bump  func(int) error
		sweep func(int) error
	}{
		{name: "bump 2", bump: func(call int) error {
			if call == 2 {
				return failure
			}
			return nil
		}},
		{name: "final sweep", sweep: func(call int) error {
			if call >= 2 {
				return failure
			}
			return nil
		}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			env, eng := u7dFixture(t, true, nil, u7dCompiledRows()...)
			variants, taskTypes := u7dSnapshot(t, env)
			env.bump.hook = tc.bump
			eng.failSweep = tc.sweep
			if err := env.svc.deleteDocumentFull(t.Context(), "doc-1"); !errors.Is(err, failure) {
				t.Fatalf("deleteDocumentFull = %v, want %v", err, failure)
			}
			if !rc649DocRowKept(t) {
				t.Fatal("document row deleted, want it kept")
			}
			if slices.Contains(*env.log, "metadata") {
				t.Fatalf("calls %q, want no metadata delete", *env.log)
			}
			u7dWantDeleted(t, variants, taskTypes)
		})
	}
}

// D4d: the backlog insert fails on every try: the original error returns, the
// best effort logs DELETE-RETRACT-PENDING naming the document, the row stays
// and nothing is enqueued.
func TestRC649U7dD4d_FailedBestEffortIsLoggedNotReturned(t *testing.T) {
	env, _ := u7dFixture(t, true, nil, u7dCompiledRows()...)
	logs := u7dWarnings(t)
	u7cFailBacklogInsert(t, func(int) bool { return true })
	err := env.svc.deleteDocumentFull(t.Context(), "doc-1")
	if err == nil || !strings.Contains(err.Error(), "DELETE-ENQUEUE-FAILED") {
		t.Fatalf("deleteDocumentFull = %v, want the row transaction's DELETE-ENQUEUE-FAILED", err)
	}
	if !rc649DocRowKept(t) {
		t.Fatal("document row deleted, want it kept")
	}
	u7dWantBacklogEmpty(t)
	named := false
	for _, entry := range logs.All() {
		if strings.Contains(entry.Message, "DELETE-RETRACT-PENDING") && entry.ContextMap()["document_id"] == "doc-1" {
			named = true
		}
	}
	if !named {
		t.Fatalf("warnings %v, want DELETE-RETRACT-PENDING naming doc-1", logs.All())
	}
}

// D4e: an exit before the first sweep (store set, bump 1, the sweep itself)
// keeps the compiled rows and enqueues nothing: the retry's snapshot still
// finds them.
func TestRC649U7dD4e_PreSweepExitsEnqueueNothing(t *testing.T) {
	failure := errors.New("injected failure")
	var storeSetFaults atomic.Int32
	for _, tc := range []struct {
		name  string
		setup func(t *testing.T, env *rc649Env, eng *rc649DocDeleteEngine)
	}{
		{name: "store set", setup: func(t *testing.T, env *rc649Env, _ *rc649DocDeleteEngine) {
			swapCompileStore(t, func(e engine.DocEngine) engine.DocEngine { return &u7dCompileView{DocEngine: e} })
			// Fail only the profile read made after the variant snapshot: the
			// guard's read (forkrun.GuardForkDocuments) runs before it and has
			// to succeed, so the fault lands on documentRowStores.
			name := "u7d:store-set-probe"
			callbacks := dao.DB.Callback()
			if err := callbacks.Query().Before("gorm:query").Register(name, func(tx *gorm.DB) {
				if tx.Statement.Table != "fork_dataset_profile" {
					return
				}
				rc649Mu.Lock()
				snapshotTaken := slices.Contains(*env.log, "variants")
				rc649Mu.Unlock()
				if snapshotTaken {
					storeSetFaults.Add(1)
					_ = tx.AddError(errX7Profile)
				}
			}); err != nil {
				t.Fatal(err)
			}
			t.Cleanup(func() { _ = callbacks.Query().Remove(name) })
		}},
		{name: "bump 1", setup: func(t *testing.T, env *rc649Env, _ *rc649DocDeleteEngine) {
			env.bump.hook = func(int) error { return failure }
		}},
		{name: "first sweep", setup: func(t *testing.T, _ *rc649Env, eng *rc649DocDeleteEngine) {
			eng.failSweep = func(int) error { return failure }
		}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			env, eng := u7dFixture(t, true, nil, u7dCompiledRows()...)
			tc.setup(t, env, eng)
			err := env.svc.deleteDocumentFull(t.Context(), "doc-1")
			want := failure
			if tc.name == "store set" {
				want = errX7Profile
			}
			if !errors.Is(err, want) {
				t.Fatalf("deleteDocumentFull = %v, want %v", err, want)
			}
			if tc.name == "store set" {
				if slices.Contains(*env.log, "bump doc-1") {
					t.Fatalf("calls %q, want the store set to fail before bump 1", *env.log)
				}
				// The guard's profile read succeeded and the fault hit the
				// store-set read: the snapshot ("variants") ran, then one fault.
				if got := storeSetFaults.Load(); got != 1 || !slices.Contains(*env.log, "variants") {
					t.Fatalf("store-set faults %d, calls %q; want exactly one fault after the variant snapshot", got, *env.log)
				}
			}
			if !rc649DocRowKept(t) {
				t.Fatal("document row deleted, want it kept")
			}
			u7dWantBacklogEmpty(t)
		})
	}
}

// u7dCompileView is a compile-store handle distinct from the service's engine,
// so the store set reads the fork profile.
type u7dCompileView struct{ engine.DocEngine }

// D5: the two rollbacks of an insert that failed pass no event: the dataset is
// scheduled and nothing is enqueued.
func TestRC649U7dD5_RollbacksEnqueueNothing(t *testing.T) {
	inserted := errors.New("insert failed")
	for _, tc := range []struct {
		name string
		run  func(ctx context.Context, env *rc649Env) error
	}{
		{name: "rollbackAddFileFromKBError", run: func(ctx context.Context, env *rc649Env) error {
			return env.svc.rollbackAddFileFromKBError(ctx, env.doc, "kb-1", inserted)
		}},
		{name: "rollbackSyncInsert", run: func(ctx context.Context, env *rc649Env) error {
			return env.svc.rollbackSyncInsert(ctx, env.doc, "kb-1", &syncStagedObject{}, inserted)
		}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			env, _ := u7dFixture(t, true, nil, u7dCompiledRows()...)
			if err := tc.run(t.Context(), env); !errors.Is(err, inserted) {
				t.Fatalf("%s = %v, want the insert error", tc.name, err)
			}
			if rc649DocRowKept(t) {
				t.Fatal("document row kept, want it deleted")
			}
			u7dWantBacklogEmpty(t)
		})
	}
}

// D6: with fork mode off the doc_deleted is still committed with the row (the
// fork config delete is the only fork-mode statement), and still after the
// document delete.
func TestRC649U7dD6_AppendRunsWithForkModeOff(t *testing.T) {
	t.Cleanup(forkmode.Set(false))
	env, _ := u7dFixture(t, true, nil, u7dCompiledRows()...)
	variants, taskTypes := u7dSnapshot(t, env)
	seen := u7dObserveDocumentDelete(t)
	if err := env.svc.deleteDocumentFull(t.Context(), "doc-1"); err != nil {
		t.Fatalf("deleteDocumentFull: %v", err)
	}
	if rc649DocRowKept(t) {
		t.Fatal("document row kept, want it deleted")
	}
	u7dWantDeleted(t, variants, taskTypes)
	if !slices.Equal(*seen, []int64{0}) {
		t.Fatalf("backlog rows at the document delete %v, want [0]", *seen)
	}
}

// D7: an unscheduled dataset gets no event and no scheduling row from a
// delete (OnlyIfScheduled), even with compiled rows.
func TestRC649U7dD7_UnscheduledDatasetGetsNoRow(t *testing.T) {
	env, _ := u7dFixture(t, false, nil, u7dCompiledRows()...)
	if err := env.svc.deleteDocumentFull(t.Context(), "doc-1"); err != nil {
		t.Fatalf("deleteDocumentFull: %v", err)
	}
	if rc649DocRowKept(t) {
		t.Fatal("document row kept, want it deleted")
	}
	u7dWantBacklogEmpty(t)
	var rows int64
	if err := dao.DB.Model(&entity.KnowledgeCompileDataset{}).Count(&rows).Error; err != nil || rows != 0 {
		t.Fatalf("scheduling rows %d, %v; want none", rows, err)
	}
}

// D8: the best effort runs detached from a cancelled request and under its own
// deadline. The request is cancelled once the first sweep has run, so the row
// delete transaction fails on the cancelled context; the best effort's
// transaction sees a live context with a deadline within deleteRetractTimeout.
func TestRC649U7dD8_BestEffortRunsDetachedAndBounded(t *testing.T) {
	previous := deleteRetractTimeout
	deleteRetractTimeout = 2 * time.Second
	t.Cleanup(func() { deleteRetractTimeout = previous })

	env, eng := u7dFixture(t, true, nil, u7dCompiledRows()...)
	variants, taskTypes := u7dSnapshot(t, env)
	env.svc.metadataSvc = nil
	ctx, cancel := context.WithCancel(t.Context())
	defer cancel()
	eng.failSweep = func(call int) error {
		if call == 1 {
			cancel()
		}
		return nil
	}
	var ctxErr error
	var deadline time.Time
	var hasDeadline bool
	name := "u7d:d8-ctx"
	callbacks := dao.DB.Callback()
	if err := callbacks.Create().Before("gorm:create").Register(name, func(tx *gorm.DB) {
		if tx.Statement.Table != u7cBacklogTable {
			return
		}
		ctxErr = tx.Statement.Context.Err()
		deadline, hasDeadline = tx.Statement.Context.Deadline()
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = callbacks.Create().Remove(name) })

	start := time.Now()
	err := env.svc.deleteDocumentFull(ctx, "doc-1")
	if err == nil || !errors.Is(err, context.Canceled) {
		t.Fatalf("deleteDocumentFull = %v, want the row transaction's context error", err)
	}
	if strings.Contains(err.Error(), "metadata") {
		t.Fatalf("error %v is a metadata error, want the row transaction's", err)
	}
	if !rc649DocRowKept(t) {
		t.Fatal("document row deleted, want it kept")
	}
	u7dWantDeleted(t, variants, taskTypes)
	if ctxErr != nil || !hasDeadline || deadline.After(start.Add(3*time.Second)) {
		t.Fatalf("best-effort context err %v, deadline %v (set %v) for a call at %v; want a live context bounded by 2 s", ctxErr, deadline, hasDeadline, start)
	}
}

// D9: the document row is already gone (a retry, a concurrent delete): the
// transaction deletes nothing, appends nothing and succeeds.
func TestRC649U7dD9_RowAlreadyGoneAppendsNothing(t *testing.T) {
	env, _ := u7dFixture(t, true, nil, u7dCompiledRows()...)
	doc := env.doc
	if err := dao.DB.Exec("DELETE FROM document WHERE id = 'doc-1'").Error; err != nil {
		t.Fatal(err)
	}
	ev := &deletedEvent{tenantID: "tenant-1", variants: []string{"tree", "wiki"}, taskTypes: []string{"Tree"}}
	if _, err := env.svc.deleteDocRecordWithCounters(t.Context(), doc, "kb-1", false, ev); err != nil {
		t.Fatalf("deleteDocRecordWithCounters = %v, want nil", err)
	}
	u7dWantBacklogEmpty(t)
}

// D12: the wake-up runs once, after the row delete committed.
func TestRC649U7dD12_NotifyRunsAfterTheCommit(t *testing.T) {
	q := &u7dCountingQueue{}
	env, _ := u7dFixture(t, true, q, u7dCompiledRows()...)
	if err := env.svc.deleteDocumentFull(t.Context(), "doc-1"); err != nil {
		t.Fatalf("deleteDocumentFull: %v", err)
	}
	q.mu.Lock()
	defer q.mu.Unlock()
	if q.readErr != nil {
		t.Fatalf("row read at the notify failed: %v, want present or not found", q.readErr)
	}
	if len(q.rowsSeen) != 1 || q.rowsSeen[0] {
		t.Fatalf("notifies (row still present at each) %v, want exactly one with the document row already gone", q.rowsSeen)
	}
}

// L1d: the row-delete transaction locks the document, the knowledgebase, the
// fork config (fork mode) and the scheduling row last (L18); an already-gone
// row never reaches the scheduling row.
func TestRC649U7dL1d_RowDeleteLocksTheSchedulingRowLast(t *testing.T) {
	t.Run("fork mode", func(t *testing.T) {
		t.Cleanup(forkmode.Set(true))
		env, _ := u7dFixture(t, true, nil, u7dCompiledRows()...)
		rec := locktest.Record(t, dao.DB)
		if err := env.svc.deleteDocumentFull(t.Context(), "doc-1"); err != nil {
			t.Fatalf("deleteDocumentFull: %v", err)
		}
		rec.AssertSequence(t, "document", "knowledgebase", "fork_document_config", "knowledge_compile_docs")
	})
	t.Run("fork mode off", func(t *testing.T) {
		t.Cleanup(forkmode.Set(false))
		env, _ := u7dFixture(t, true, nil, u7dCompiledRows()...)
		rec := locktest.Record(t, dao.DB)
		if err := env.svc.deleteDocumentFull(t.Context(), "doc-1"); err != nil {
			t.Fatalf("deleteDocumentFull: %v", err)
		}
		rec.AssertSequence(t, "document", "knowledgebase", "knowledge_compile_docs")
	})
	t.Run("already gone", func(t *testing.T) {
		t.Cleanup(forkmode.Set(true))
		env, _ := u7dFixture(t, true, nil, u7dCompiledRows()...)
		if err := dao.DB.Exec("DELETE FROM document WHERE id = 'doc-1'").Error; err != nil {
			t.Fatal(err)
		}
		rec := locktest.Record(t, dao.DB)
		ev := &deletedEvent{tenantID: "tenant-1", variants: []string{"tree"}}
		if _, err := env.svc.deleteDocRecordWithCounters(t.Context(), env.doc, "kb-1", false, ev); err != nil {
			t.Fatalf("deleteDocRecordWithCounters: %v", err)
		}
		rec.AssertSequence(t, "document", "fork_document_config")
	})
}
