package document

import (
	"context"
	"errors"
	"slices"
	"strings"
	"sync"
	"sync/atomic"
	"testing"

	"go.uber.org/zap"
	"go.uber.org/zap/zapcore"
	"go.uber.org/zap/zaptest/observer"
	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/dao/locktest"
	"ragflow/internal/engine"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/knowledge_compile"
)

// RC-649 U7c (rc649_u7_design_20261214.md B3, B5, B7): the status event commits
// with the status in one transaction per document, a revert's restore commits
// the previous status's event with the restore, and the notify of both runs
// after the store writes. The fixture is the sqlite scheduler on the seeded
// document database (the kc tables live in it, so EnqueueTx runs on the toggle's
// own transaction).

const u7cBacklogTable = "knowledge_compile_docs_backlog"

// u7cScheduler installs the production scheduler on dao.DB (the kc tables are
// migrated into it) with q as its notify queue (nil: no notify) and, when
// ensure is set, the scheduling row of kb-1. The previous publisher returns at
// cleanup.
func u7cScheduler(t *testing.T, q engine.MessageQueue, ensure bool) {
	t.Helper()
	if err := dao.DB.AutoMigrate(&entity.KnowledgeCompileDataset{}, &entity.KnowledgeCompileBacklog{}, &entity.KnowledgeCompileInflight{}); err != nil {
		t.Fatal(err)
	}
	previous := knowledge_compile.DefaultPublisher()
	t.Cleanup(func() { knowledge_compile.SetScheduler(previous) })
	knowledge_compile.SetScheduler(nil)
	knowledge_compile.InitializePublisher(dao.DB, q)
	if ensure {
		if err := knowledge_compile.EnsureScheduled(t.Context(), "tenant-1", "kb-1"); err != nil {
			t.Fatal(err)
		}
	}
}

// u7cBacklogCount is the number of backlog rows of doc-1.
func u7cBacklogCount(t testing.TB) int {
	t.Helper()
	var n int64
	if err := dao.DB.Table(u7cBacklogTable).Where("doc_id = ?", "doc-1").Count(&n).Error; err != nil {
		t.Fatal(err)
	}
	return int(n)
}

// u7cEngine is the text and vision store double of the toggle cells: it counts
// the text writes, records how many backlog rows doc-1 had at each of them, and
// fails the text writes named in failText (counted from 1).
type u7cEngine struct {
	*visionStatusEngine
	t        *testing.T
	rec      *visionRecorder
	failText map[int]bool
	// onCall, when set, runs at every text write (counted from 1) before the
	// failure decision.
	onCall func(call int)
	// noDBRead skips the backlog read at each text write (for a cell that holds
	// an outer transaction open: a second connection's read of a table it
	// wrote waits on the shared cache).
	noDBRead bool
	calls    int
	seen     []int
	// ctxErrs is ctx.Err() at each text write.
	ctxErrs []error
}

func newU7cEngine(t *testing.T, failText ...int) *u7cEngine {
	t.Helper()
	rec := &visionRecorder{}
	e := &u7cEngine{visionStatusEngine: newVisionStatusEngine(t, rec), t: t, rec: rec, failText: map[int]bool{}}
	for _, call := range failText {
		e.failText[call] = true
	}
	return e
}

func (e *u7cEngine) UpdateChunks(ctx context.Context, condition map[string]interface{}, newValue map[string]interface{}, index, kb string) error {
	e.calls++
	e.ctxErrs = append(e.ctxErrs, ctx.Err())
	if !e.noDBRead {
		e.seen = append(e.seen, u7cBacklogCount(e.t))
	}
	if e.onCall != nil {
		e.onCall(e.calls)
	}
	if e.failText[e.calls] {
		return errors.New("text store down")
	}
	return e.visionStatusEngine.UpdateChunks(ctx, condition, newValue, index, kb)
}

// writes is every store write the toggle made so far: the text attempts and the
// vision payloads.
func (e *u7cEngine) writes() int {
	e.rec.mu.Lock()
	defer e.rec.mu.Unlock()
	return e.calls + len(e.rec.writes)
}

// u7cFailBacklogInsert fails the insert into the backlog table whenever fail
// returns true for the attempt number (from 1).
func u7cFailBacklogInsert(t *testing.T, fail func(attempt int) bool) *atomic.Int32 {
	t.Helper()
	attempts := &atomic.Int32{}
	name := "u7c:fail-backlog:" + t.Name()
	callbacks := dao.DB.Callback()
	if err := callbacks.Create().Before("gorm:create").Register(name, func(tx *gorm.DB) {
		if tx.Statement.Table != u7cBacklogTable {
			return
		}
		if fail(int(attempts.Add(1))) {
			_ = tx.AddError(errors.New("injected backlog insert failure"))
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = callbacks.Create().Remove(name) })
	return attempts
}

// u7cOnDocumentUpdate runs fn before every update of the document table; fn
// returns an error to fail the statement.
func u7cOnDocumentUpdate(t *testing.T, fn func(tx *gorm.DB) error) {
	t.Helper()
	name := "u7c:document-update:" + t.Name()
	callbacks := dao.DB.Callback()
	if err := callbacks.Update().Before("gorm:update").Register(name, func(tx *gorm.DB) {
		if tx.Statement.Table != "document" {
			return
		}
		if err := fn(tx); err != nil {
			_ = tx.AddError(err)
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = callbacks.Update().Remove(name) })
}

// u7cToggle runs the toggle on the path; it returns the error text the caller
// sees ("" on success).
func u7cToggle(t *testing.T, path string, svc *DocumentService, target string) string {
	t.Helper()
	if path == "batch" {
		result, _, err := svc.BatchUpdateDocumentStatus(documentTestContextFor(t.Context(), "tenant-1"), "kb-1", target, []string{"doc-1"})
		if err != nil {
			return docStatusError(result, "doc-1") + " | " + err.Error()
		}
		return ""
	}
	var doc entity.Document
	var kb entity.Knowledgebase
	if e := dao.DB.First(&doc, "id = ?", "doc-1").Error; e != nil {
		t.Fatal(e)
	}
	if e := dao.DB.First(&kb, "id = ?", "kb-1").Error; e != nil {
		t.Fatal(e)
	}
	status := 0
	if target == "1" {
		status = 1
	}
	if err := svc.updateDocumentStatusOnly(t.Context(), &doc, &kb, status); err != nil {
		return err.Error()
	}
	return ""
}

func u7cWantBacklog(t *testing.T, want ...string) {
	t.Helper()
	if got := rc653Backlog(t); !slices.Equal(got, want) {
		t.Fatalf("backlog of doc-1 = %v, want %v", got, want)
	}
}

// u7cSetStatus puts doc-1 at status without any callback noise.
func u7cSetStatus(t *testing.T, status string) {
	t.Helper()
	if err := dao.DB.Exec("UPDATE document SET status = ? WHERE id = 'doc-1'", status).Error; err != nil {
		t.Fatal(err)
	}
}

// u7cSeed seeds doc-1 at the direction's start status with the scheduler of kb-1.
func u7cSeed(t *testing.T, d rc653Direction) {
	t.Helper()
	rc653Seed(t, d)
	installRC653Scheduler(t)
}

// T1: a successful toggle commits its status event with the status, before the
// store writes. Base: no product, no event.
func TestRC649U7cT1_StatusEventCommitsBeforeTheStoreWrites(t *testing.T) {
	for _, d := range rc653Directions {
		for _, path := range rc653Paths {
			t.Run(path+"_"+d.start+"to"+d.target, func(t *testing.T) {
				u7cSeed(t, d)
				eng := newU7cEngine(t)
				svc := testDocumentService(t)
				svc.docEngine = eng
				if msg := u7cToggle(t, path, svc, d.target); msg != "" {
					t.Fatalf("toggle failed: %s", msg)
				}
				if got := documentStatus(t); got != d.target {
					t.Fatalf("status %s, want %s", got, d.target)
				}
				u7cWantBacklog(t, d.wasNew)
				if !slices.Equal(eng.seen, []int{1}) {
					t.Fatalf("backlog rows at the first text write = %v, want [1] (the event committed with the status)", eng.seen)
				}
			})
		}
	}
}

// T2: (a) the backlog insert fails, so the toggle fails whole; (b) the second
// document of a batch fails to enqueue: the first stays toggled, the second is
// unchanged, and each document had its own transaction.
func TestRC649U7cT2_EnqueueFailureFailsTheToggle(t *testing.T) {
	t.Run("single", func(t *testing.T) {
		u7cSeed(t, rc653Directions[0])
		eng := newU7cEngine(t)
		svc := testDocumentService(t)
		svc.docEngine = eng
		u7cFailBacklogInsert(t, func(int) bool { return true })
		msg := u7cToggle(t, "single", svc, "0")
		if !strings.Contains(msg, "STATUS-ENQUEUE-FAILED") {
			t.Fatalf("error %q, want STATUS-ENQUEUE-FAILED", msg)
		}
		if got := documentStatus(t); got != "1" {
			t.Fatalf("status %s, want 1 (the status rolled back with the event)", got)
		}
		u7cWantBacklog(t)
		if eng.calls != 0 {
			t.Fatalf("store writes %d, want none", eng.calls)
		}
	})

	t.Run("batch_one_transaction_per_document", func(t *testing.T) {
		u7cSeed(t, rc653Directions[0])
		insertTestDoc(t, "doc-2", "kb-1", 99, 7)
		eng := newU7cEngine(t)
		eng.noDBRead = true
		svc := testDocumentService(t)
		svc.docEngine = eng
		u7cFailBacklogInsert(t, func(attempt int) bool { return attempt == 2 })
		rec := locktest.Record(t, dao.DB)

		result, code, err := svc.BatchUpdateDocumentStatus(documentTestContextFor(t.Context(), "tenant-1"), "kb-1", "0", []string{"doc-1", "doc-2"})
		if err == nil || code != common.CodeServerError {
			t.Fatalf("batch = %v, %v; want the partial failure", code, err)
		}
		if got := documentStatus(t); got != "0" {
			t.Fatalf("doc-1 status %s, want 0", got)
		}
		var doc2 entity.Document
		if e := dao.DB.First(&doc2, "id = ?", "doc-2").Error; e != nil || doc2.Status == nil || *doc2.Status != "1" {
			t.Fatalf("doc-2 = %+v, %v; want status 1 (rolled back)", doc2.Status, e)
		}
		if got := docStatusError(result, "doc-2"); !strings.Contains(got, "STATUS-ENQUEUE-FAILED") {
			t.Fatalf("doc-2 result %q, want STATUS-ENQUEUE-FAILED", got)
		}
		if entry, _ := result["doc-1"].(map[string]string); entry["status"] != "0" {
			t.Fatalf("doc-1 result %v, want status 0", result["doc-1"])
		}
		u7cWantBacklog(t, "doc_disabled")
		var doc2Rows int64
		if e := dao.DB.Table(u7cBacklogTable).Where("doc_id = ?", "doc-2").Count(&doc2Rows).Error; e != nil || doc2Rows != 0 {
			t.Fatalf("doc-2 backlog rows %d, %v; want none", doc2Rows, e)
		}
		if eng.calls != 1 {
			t.Fatalf("text writes %d, want 1 (doc-1 only)", eng.calls)
		}
		rec.AssertSequences(t,
			[]string{"document", "knowledge_compile_docs"},
			[]string{"document", "knowledge_compile_docs"})
	})
}

// T3: a dataset with no scheduling row gets no status event and no row, even
// when the document holds compiled rows (the toggle never creates the row).
func TestRC649U7cT3_UnscheduledDatasetGetsNoRow(t *testing.T) {
	seedVisionStatusDoc(t, true)
	if err := dao.DB.Exec("UPDATE document SET chunk_num = 0 WHERE id = 'doc-1'").Error; err != nil {
		t.Fatal(err)
	}
	u7cScheduler(t, nil, false)
	svc := testDocumentService(t)
	svc.docEngine = &rerunDeleteDocEngine{}
	result, code, err := svc.BatchUpdateDocumentStatus(documentTestContextFor(t.Context(), "tenant-1"), "kb-1", "0", []string{"doc-1"})
	if err != nil || code != common.CodeSuccess {
		t.Fatalf("toggle = %v, %v, %v", result, code, err)
	}
	if got := documentStatus(t); got != "0" {
		t.Fatalf("status %s, want 0", got)
	}
	var rows, backlog int64
	if e := dao.DB.Model(&entity.KnowledgeCompileDataset{}).Count(&rows).Error; e != nil {
		t.Fatal(e)
	}
	if e := dao.DB.Table(u7cBacklogTable).Count(&backlog).Error; e != nil {
		t.Fatal(e)
	}
	if rows != 0 || backlog != 0 {
		t.Fatalf("scheduling rows %d, backlog rows %d; want none of either", rows, backlog)
	}
}

// L1t: every writer of the status event locks the document row, then the
// scheduling row (L18).
func TestRC649U7cL1t_StatusWritersLockDocumentThenSchedulingRow(t *testing.T) {
	d := rc653Directions[0]
	for _, path := range rc653Paths {
		t.Run(path, func(t *testing.T) {
			u7cSeed(t, d)
			svc := testDocumentService(t)
			svc.docEngine = newU7cEngine(t)
			rec := locktest.Record(t, dao.DB)
			if msg := u7cToggle(t, path, svc, d.target); msg != "" {
				t.Fatalf("toggle failed: %s", msg)
			}
			rec.AssertSequence(t, "document", "knowledge_compile_docs")
		})
	}
	t.Run("revert", func(t *testing.T) {
		u7cSeed(t, d)
		u7cSetStatus(t, d.target)
		svc := testDocumentService(t)
		svc.docEngine = newU7cEngine(t)
		rec := locktest.Record(t, dao.DB)
		if err := svc.revertStatusToggle(t.Context(), "tenant-1", "kb-1", "doc-1", d.target, d.start, true, false); err != nil {
			t.Fatal(err)
		}
		rec.AssertSequence(t, "document", "knowledge_compile_docs")
	})
}

// u7cRevertFixture seeds doc-1 at status 1, switches it to 0 as a toggle would
// have, and returns a service with the recording engine.
func u7cRevertFixture(t *testing.T, failText ...int) (*DocumentService, *u7cEngine) {
	t.Helper()
	u7cSeed(t, rc653Directions[0])
	u7cSetStatus(t, "0")
	eng := newU7cEngine(t, failText...)
	svc := testDocumentService(t)
	svc.docEngine = eng
	return svc, eng
}

func u7cRevert(svc *DocumentService, t *testing.T) error {
	return svc.revertStatusToggle(t.Context(), "tenant-1", "kb-1", "doc-1", "0", "1", true, false)
}

// T4a: the restore commits the previous status's event with the restore, so
// the event is in the backlog before the store restore runs.
func TestRC649U7cT4a_RestoreCommitsTheEventBeforeTheStoreRestore(t *testing.T) {
	svc, eng := u7cRevertFixture(t)
	if err := u7cRevert(svc, t); err != nil {
		t.Fatalf("revert = %v", err)
	}
	if got := documentStatus(t); got != "1" {
		t.Fatalf("status %s, want 1 restored", got)
	}
	u7cWantBacklog(t, "doc_enabled")
	if !slices.Equal(eng.seen, []int{1}) {
		t.Fatalf("backlog rows at the store restore = %v, want [1]", eng.seen)
	}
}

// T4b: another request changed the status: nothing is restored, nothing is
// enqueued.
func TestRC649U7cT4b_ChangedStatusIsLeftAlone(t *testing.T) {
	svc, eng := u7cRevertFixture(t)
	u7cSetStatus(t, "2")
	if err := u7cRevert(svc, t); err != nil {
		t.Fatalf("revert = %v", err)
	}
	if got := documentStatus(t); got != "2" {
		t.Fatalf("status %s, want the other request's 2", got)
	}
	u7cWantBacklog(t)
	if eng.calls != 0 {
		t.Fatalf("store restores %d, want none", eng.calls)
	}
}

// T4b2: the restore transaction fails and another request changes the status
// before the fallback runs: the fallback restores nothing, so no event and no
// store restore.
func TestRC649U7cT4b2_FallbackOnAChangedStatus(t *testing.T) {
	svc, eng := u7cRevertFixture(t)
	var armed atomic.Bool
	u7cFailBacklogInsert(t, func(attempt int) bool {
		if attempt == 1 {
			armed.Store(true)
			return true
		}
		return false
	})
	u7cOnDocumentUpdate(t, func(*gorm.DB) error {
		if armed.CompareAndSwap(true, false) {
			if err := dao.DB.Session(&gorm.Session{NewDB: true}).Exec("UPDATE document SET status = '2' WHERE id = 'doc-1'").Error; err != nil {
				panic(err)
			}
		}
		return nil
	})
	if err := u7cRevert(svc, t); err != nil {
		t.Fatalf("revert = %v", err)
	}
	if got := documentStatus(t); got != "2" {
		t.Fatalf("status %s, want the other request's 2", got)
	}
	u7cWantBacklog(t)
	if eng.calls != 0 {
		t.Fatalf("store restores %d, want none", eng.calls)
	}
}

// T4c: the restore transaction fails once; the fallback restores the status,
// the store restore runs before the event, and the event follows.
func TestRC649U7cT4c_FallbackRestoresThenEnqueuesTheEvent(t *testing.T) {
	svc, eng := u7cRevertFixture(t)
	u7cFailBacklogInsert(t, func(attempt int) bool { return attempt == 1 })
	if err := u7cRevert(svc, t); err != nil {
		t.Fatalf("revert = %v", err)
	}
	if got := documentStatus(t); got != "1" {
		t.Fatalf("status %s, want 1 restored by the fallback", got)
	}
	if eng.calls != 1 || !slices.Equal(eng.seen, []int{0}) {
		t.Fatalf("store restores %d, backlog rows at the restore %v; want one restore that saw 0 rows", eng.calls, eng.seen)
	}
	u7cWantBacklog(t, "doc_enabled")
}

// T4c2: the fallback's event fails too: REVERT-EVENT-FAILED is logged and the
// revert's own result is unchanged.
func TestRC649U7cT4c2_FallbackEventFailureIsLoggedNotReturned(t *testing.T) {
	svc, eng := u7cRevertFixture(t)
	core, logs := observer.New(zapcore.WarnLevel)
	previousLogger := common.Logger
	common.Logger = zap.New(core)
	t.Cleanup(func() { common.Logger = previousLogger })
	u7cFailBacklogInsert(t, func(int) bool { return true })
	if err := u7cRevert(svc, t); err != nil {
		t.Fatalf("revert = %v, want nil", err)
	}
	if got := documentStatus(t); got != "1" {
		t.Fatalf("status %s, want 1 restored", got)
	}
	if eng.calls != 1 {
		t.Fatalf("store restores %d, want 1", eng.calls)
	}
	u7cWantBacklog(t)
	named := false
	for _, entry := range logs.All() {
		if strings.Contains(entry.Message, "REVERT-EVENT-FAILED") && entry.ContextMap()["document_id"] == "doc-1" {
			named = true
		}
	}
	if !named {
		t.Fatalf("warnings %v; want REVERT-EVENT-FAILED naming doc-1", logs.All())
	}
}

// T4d: both restore forms fail: the error says so, the status stays, and no
// event and no store restore follows.
func TestRC649U7cT4d_BothRestoreFormsFail(t *testing.T) {
	svc, eng := u7cRevertFixture(t)
	var armed atomic.Bool
	armed.Store(true)
	u7cOnDocumentUpdate(t, func(*gorm.DB) error {
		if armed.Load() {
			return errors.New("injected document update failure")
		}
		return nil
	})
	err := u7cRevert(svc, t)
	armed.Store(false)
	if err == nil || !strings.Contains(err.Error(), "status restore failed") {
		t.Fatalf("revert = %v, want the failed status restore", err)
	}
	if got := documentStatus(t); got != "0" {
		t.Fatalf("status %s, want the new 0", got)
	}
	u7cWantBacklog(t)
	if eng.calls != 0 {
		t.Fatalf("store restores %d, want none", eng.calls)
	}
}

// u7cNotifyQueue records, at every worker notify, how many store writes the
// engine had made.
type u7cNotifyQueue struct {
	engine.MessageQueue
	eng   *u7cEngine
	mu    sync.Mutex
	snaps []int
}

func (q *u7cNotifyQueue) PublishKnowledgeCompile(string, []byte) error {
	q.mu.Lock()
	defer q.mu.Unlock()
	q.snaps = append(q.snaps, q.eng.writes())
	return nil
}

// T7: the workers are woken after the store writes, on both paths: once for a
// successful toggle, twice (the revert's, then the toggle's) for a reverted one,
// whether the text or the vision write failed.
func TestRC649U7cT7_NotifyRunsAfterTheStoreWrites(t *testing.T) {
	for _, path := range rc653Paths {
		for _, failure := range []string{"none", "text", "vision"} {
			t.Run(path+"_"+failure, func(t *testing.T) {
				rc653Seed(t, rc653Directions[0])
				eng := newU7cEngine(t)
				switch failure {
				case "text":
					eng.failText[1] = true
				case "vision":
					eng.rec.fail, eng.rec.healAfterFail = true, true
				}
				q := &u7cNotifyQueue{eng: eng}
				u7cScheduler(t, q, true)
				svc := testDocumentService(t)
				svc.docEngine = eng
				msg := u7cToggle(t, path, svc, "0")
				if (msg == "") != (failure == "none") {
					t.Fatalf("toggle error %q with failure %s", msg, failure)
				}
				want := 1
				if failure != "none" {
					want = 2
				}
				total := eng.writes()
				if total == 0 || len(q.snaps) != want {
					t.Fatalf("store writes at each notify = %v of %d, want %d notifies", q.snaps, total, want)
				}
				for _, snap := range q.snaps {
					if snap != total {
						t.Fatalf("store writes at each notify = %v of %d, want every notify after all of them", q.snaps, total)
					}
				}
			})
		}
	}
}
