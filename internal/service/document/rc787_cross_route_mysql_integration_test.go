//go:build integration

package document

import (
	"context"
	"errors"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/ingestion/knowledge_compile"
	"ragflow/internal/permission"
	"ragflow/internal/service"
	"ragflow/internal/service/dataset"
	"ragflow/internal/storage"
)

// RC-787 M0: the two delete routes of one dataset against each other, on MySQL.
// The dataset route (dataset.DeleteDatasets) and the user route
// (service.UserDeletionService.DeleteTx) both take the dataset's kc delete
// lease. Every cell uses plain datasets (no fork profile), the owner O and one
// document per dataset. Pauses are GORM callbacks: one-shot (a CAS disarms them
// before they block or run the nested route), matched on table and predicate,
// and never on a statement that runs inside a row lock.

const (
	x787DatasetD = "0123456789abcdef0123456789abcd1d"
	x787DatasetE = "0123456789abcdef0123456789abcd2e"
	x787DatasetF = "0123456789abcdef0123456789abcd3f"
	x787Owner    = "user-o"
	x787Tenant   = "tenant-o"
	x787Wait     = 30 * time.Second
)

type x787 struct {
	t  *testing.T
	db *gorm.DB
	wg sync.WaitGroup
	// releases are closed by the cleanup, so no pause outlives the test.
	releases []func()
}

func x787Active() *string { s := string(entity.StatusValid); return &s }

// newX787 opens a fresh database with the user delete's tables and seeds the
// owner O (user, own tenant, owner membership). Datasets are seeded by dataset.
func newX787(t *testing.T, name string) *x787 {
	t.Helper()
	db := mysqltest.Open(t, "rc787_"+name, "")
	if err := db.AutoMigrate(u7e2Tables()...); err != nil {
		t.Fatal(err)
	}
	pushServiceDB(t, db)
	raise, lower, fence := forkrun.RaiseBumpPending, forkrun.LowerBumpPending, forkrun.VGFenceLocks
	locks, purgers := forkrun.RunLocks, forkrun.Purgers
	t.Cleanup(func() {
		forkrun.RaiseBumpPending, forkrun.LowerBumpPending, forkrun.VGFenceLocks = raise, lower, fence
		forkrun.RunLocks, forkrun.Purgers = locks, purgers
	})
	forkrun.RaiseBumpPending = func(context.Context, string) error { return nil }
	forkrun.LowerBumpPending = func(context.Context, string) error { return nil }
	forkrun.VGFenceLocks = func(string, string) (forkrun.Lock, error) { return freeVGFence{}, nil }
	forkrun.RunLocks = func(string, string) (forkrun.Lock, error) { return freeVGFence{}, nil }
	forkrun.Purgers = func() (forkrun.Purger, error) { return noopDocumentPurger{}, nil }
	factory := storage.GetStorageFactory()
	previousStorage := factory.GetStorage()
	factory.SetStorage(storage.NewMemoryStorage())
	t.Cleanup(func() { factory.SetStorage(previousStorage) })

	x := &x787{t: t, db: db}
	x.seedUser(x787Owner, x787Tenant)
	t.Cleanup(x.cleanup)
	return x
}

func (x *x787) seedUser(userID, tenantID string) {
	x.t.Helper()
	for _, row := range []any{
		&entity.User{ID: userID, Nickname: userID, Email: userID + "@test.local", IsAuthenticated: "1", IsActive: "0", IsAnonymous: "0"},
		&entity.Tenant{ID: tenantID, Status: x787Active()},
		&entity.UserTenant{ID: "ut-" + userID, UserID: userID, TenantID: tenantID, Role: string(permission.RoleOwner), InvitedBy: userID, Status: x787Active()},
	} {
		if err := x.db.Create(row).Error; err != nil {
			x.t.Fatal(err)
		}
	}
}

// seedDataset creates a plain dataset of the user's tenant with one document.
func (x *x787) seedDataset(id, userID, tenantID string) {
	x.t.Helper()
	if err := x.db.Create(&entity.Knowledgebase{ID: id, TenantID: tenantID, Name: "Dataset " + id, ParserID: "naive",
		CreatedBy: userID, Permission: "me", EmbdID: "e", Status: x787Active()}).Error; err != nil {
		x.t.Fatal(err)
	}
	docID := "doc-" + id[len(id)-2:]
	name := docID + ".pdf"
	if err := x.db.Create(&entity.Document{ID: docID, KbID: id, Name: &name, ParserID: "naive", ParserConfig: entity.JSONMap{},
		CreatedBy: userID, UserID: userID, Type: "pdf", Suffix: "pdf"}).Error; err != nil {
		x.t.Fatal(err)
	}
}

func (x *x787) ownerCtx() context.Context {
	return permission.WithIdentity(context.Background(), x787Owner, x787Tenant)
}

// deleteDatasets is the dataset route for the owner.
func (x *x787) deleteDatasets(ctx context.Context, ids ...string) (map[string]any, common.ErrorCode, error) {
	return dataset.NewDatasetService().DeleteDatasets(ctx, ids, false)
}

// deleteUser is the user route as the admin route runs it: DeleteTx on dao.DB,
// then, once it committed, CleanupUserExternal.
func (x *x787) deleteUser(ctx context.Context) error {
	var user entity.User
	if err := x.db.Take(&user, "id = ?", x787Owner).Error; err != nil {
		return err
	}
	deletion := service.UserDeletionService{}
	data, _, err := deletion.DeleteTx(ctx, x.db, &user)
	if err != nil {
		return err
	}
	deletion.CleanupUserExternal(ctx, data)
	return nil
}

func (x *x787) count(model any, where string, args ...any) int64 {
	x.t.Helper()
	var n int64
	if err := x.db.Model(model).Where(where, args...).Count(&n).Error; err != nil {
		x.t.Fatal(err)
	}
	return n
}

// assertNoCompileRows requires that no kc, backlog or inflight row exists for id.
func (x *x787) assertNoCompileRows(id string) {
	x.t.Helper()
	for name, n := range map[string]int64{
		"knowledge_compile_dataset":  x.count(&entity.KnowledgeCompileDataset{}, "dataset_id = ?", id),
		"knowledge_compile_backlog":  x.count(&entity.KnowledgeCompileBacklog{}, "dataset_id = ?", id),
		"knowledge_compile_inflight": x.count(&entity.KnowledgeCompileInflight{}, "dataset_id = ?", id),
	} {
		if n != 0 {
			x.t.Errorf("%d %s rows for dataset %s, want none", n, name, id)
		}
	}
}

func (x *x787) cleanup() {
	for _, release := range x.releases {
		release()
	}
	done := make(chan struct{})
	go func() { x.wg.Wait(); close(done) }()
	select {
	case <-done:
	case <-time.After(x787Wait):
		x.t.Error("a goroutine did not return within 30 s of the test's end")
	}
}

// ---- pauses ----

// x787Pause is a one-shot GORM query callback. Its CAS disarms it before it
// blocks or runs the nested route, so the nested route's own statements (the
// same tables) pass. held closes when the pause fired (a blocking pause: when
// it blocks; an inline pause: when its action returned).
type x787Pause struct {
	armed       atomic.Bool
	held        chan struct{}
	release     chan struct{}
	releaseOnce sync.Once
}

func (p *x787Pause) Release() { p.releaseOnce.Do(func() { close(p.release) }) }

func (x *x787) register(name string, match func(*gorm.DB) bool, act func(p *x787Pause)) *x787Pause {
	x.t.Helper()
	p := &x787Pause{held: make(chan struct{}), release: make(chan struct{})}
	err := x.db.Callback().Query().After("gorm:query").Register("it:x787-"+name, func(tx *gorm.DB) {
		if !p.armed.Load() || tx.Error != nil || !match(tx) || !p.armed.CompareAndSwap(true, false) {
			return
		}
		act(p)
	})
	if err != nil {
		x.t.Fatal(err)
	}
	x.releases = append(x.releases, p.Release)
	p.armed.Store(true)
	return p
}

// blockPause holds the matching statement's goroutine until Release. The
// callback never touches t: the test goroutine does every wait and assertion.
func (x *x787) blockPause(name string, match func(*gorm.DB) bool) *x787Pause {
	return x.register(name, match, func(p *x787Pause) {
		close(p.held)
		select {
		case <-p.release:
		case <-time.After(60 * time.Second):
		}
	})
}

// inlinePause runs action (a nested route) on the matching statement's
// goroutine, to completion, before the statement's route continues.
func (x *x787) inlinePause(name string, match func(*gorm.DB) bool, action func()) *x787Pause {
	return x.register(name, match, func(p *x787Pause) {
		defer close(p.held)
		action()
	})
}

func x787InTx(tx *gorm.DB) bool {
	_, ok := tx.Statement.ConnPool.(gorm.TxCommitter)
	return ok
}

func x787Locking(tx *gorm.DB) bool {
	_, ok := tx.Statement.Clauses["FOR"]
	return ok
}

// x787Reads matches a plain read of table whose SQL contains every part.
func x787Reads(table string, inTx bool, parts ...string) func(*gorm.DB) bool {
	return func(tx *gorm.DB) bool {
		if tx.Statement.Table != table || x787Locking(tx) || x787InTx(tx) != inTx {
			return false
		}
		sql := tx.Statement.SQL.String()
		for _, part := range parts {
			if !strings.Contains(sql, part) {
				return false
			}
		}
		return true
	}
}

var (
	// The dataset route's folder-ID pluck, after Finish and before its row
	// transaction (crud.go): no transaction, no lock.
	x787FolderPluck = x787Reads("file", false, "source_type = ? AND type = ? AND name = ?")
	// The user route's dirty-claim revoke for a dataset, the first statement of
	// the revoke's own transaction, after the take committed: a plain read.
	x787RevokePluck = x787Reads("wiki_document_dirty", true, "dataset_id IN")
	// The user route's first ingestion_task read after its load (refuseBlockedTasks).
	x787UserTaskRead = x787Reads("ingestion_task", false, "user_id = ? OR document_id IN")
	// The dataset route's stop-phase read of active ingestion tasks.
	x787StopPhaseRead = x787Reads("ingestion_task", false, "status IN")
)

type x787Result struct {
	data map[string]any
	code common.ErrorCode
	err  error
}

func x787Await[T any](t *testing.T, ch <-chan T, what string) T {
	t.Helper()
	select {
	case v := <-ch:
		return v
	case <-time.After(x787Wait):
		t.Fatalf("timed out after 30 s waiting for %s", what)
	}
	var zero T
	return zero
}

// awaitPause waits for the pause to fire; a route that ends first fails the test.
func x787AwaitPause[T any](t *testing.T, p *x787Pause, ended <-chan T, what string) {
	t.Helper()
	select {
	case <-p.held:
	case v := <-ended:
		t.Fatalf("the route ended (%v) before %s", v, what)
	case <-time.After(x787Wait):
		t.Fatalf("timed out after 30 s waiting for %s", what)
	}
}

func (x *x787) goDatasetRoute(ids ...string) <-chan x787Result {
	out := make(chan x787Result, 1)
	x.wg.Add(1)
	go func() {
		defer x.wg.Done()
		data, code, err := x.deleteDatasets(x.ownerCtx(), ids...)
		out <- x787Result{data, code, err}
	}()
	return out
}

func (x *x787) goUserRoute() <-chan error {
	out := make(chan error, 1)
	x.wg.Add(1)
	go func() {
		defer x.wg.Done()
		out <- x.deleteUser(x.ownerCtx())
	}()
	return out
}

func (x *x787) assertOwnerGone() {
	x.t.Helper()
	for name, n := range map[string]int64{
		"user":        x.count(&entity.User{}, "id = ?", x787Owner),
		"tenant":      x.count(&entity.Tenant{}, "id = ?", x787Tenant),
		"user_tenant": x.count(&entity.UserTenant{}, "user_id = ?", x787Owner),
	} {
		if n != 0 {
			x.t.Errorf("%d %s rows of the owner remain, want 0", n, name)
		}
	}
}

func (x *x787) assertOwnerIntact() {
	x.t.Helper()
	if n := x.count(&entity.User{}, "id = ?", x787Owner); n != 1 {
		x.t.Errorf("owner user rows = %d, want 1 (nothing committed)", n)
	}
}

func (x *x787) assertDatasetGone(id string) {
	x.t.Helper()
	if n := x.count(&entity.Knowledgebase{}, "id = ?", id); n != 0 {
		x.t.Errorf("knowledgebase rows of %s = %d, want 0", id, n)
	}
	if n := x.count(&entity.Document{}, "kb_id = ?", id); n != 0 {
		x.t.Errorf("document rows of %s = %d, want 0", id, n)
	}
}

func (x *x787) assertDatasetKept(id string) {
	x.t.Helper()
	if n := x.count(&entity.Knowledgebase{}, "id = ?", id); n != 1 {
		x.t.Errorf("knowledgebase rows of %s = %d, want 1 (kept)", id, n)
	}
}

func x787SuccessCount(t *testing.T, res x787Result) {
	t.Helper()
	if res.err != nil || res.code != common.CodeSuccess {
		t.Errorf("dataset route = code %d, %v; want CodeSuccess", res.code, res.err)
		return
	}
	if res.data["success_count"] != 1 {
		t.Errorf("dataset route data = %v; want success_count 1", res.data)
	}
}

func (x *x787) kcRow(id string) entity.KnowledgeCompileDataset {
	x.t.Helper()
	var row entity.KnowledgeCompileDataset
	if err := x.db.Take(&row, "dataset_id = ?", id).Error; err != nil {
		x.t.Fatalf("kc row of %s: %v", id, err)
	}
	return row
}

// X1: the dataset route holds D's delete lease (paused after Finish, before its
// row transaction); the user delete of O arrives. It is refused busy, nothing is
// committed, and it does not touch the winner's lease. The dataset route then
// commits, no compile row is left, and a user-delete retry deletes O.
func TestRC787X1_UserDeleteArrivingWhileTheDatasetRouteHoldsTheLeaseIsBusy(t *testing.T) {
	x := newX787(t, "x1")
	x.seedDataset(x787DatasetD, x787Owner, x787Tenant)
	pause := x.blockPause("x1-folder", x787FolderPluck)
	routeDone := x.goDatasetRoute(x787DatasetD)
	x787AwaitPause(t, pause, routeDone, "the dataset route to reach its folder read")
	winner := x.kcRow(x787DatasetD)
	if !strings.HasPrefix(winner.ClaimOwner, "delete:") || winner.ClaimToken == "" {
		t.Fatalf("the dataset route holds no delete lease on D: owner %q token %q", winner.ClaimOwner, winner.ClaimToken)
	}

	err := x.deleteUser(x.ownerCtx())
	if !errors.Is(err, knowledge_compile.ErrDatasetLeaseBusy) {
		t.Errorf("user delete = %v; want an error wrapping ErrDatasetLeaseBusy", err)
	}
	x.assertOwnerIntact()
	x.assertDatasetKept(x787DatasetD)
	if after := x.kcRow(x787DatasetD); after.ClaimOwner != winner.ClaimOwner || after.ClaimToken != winner.ClaimToken {
		t.Errorf("the winner's lease changed: owner %q token %q, was owner %q token %q",
			after.ClaimOwner, after.ClaimToken, winner.ClaimOwner, winner.ClaimToken)
	}

	pause.Release()
	x787SuccessCount(t, x787Await(t, routeDone, "the dataset route to end"))
	x.assertDatasetGone(x787DatasetD)
	x.assertNoCompileRows(x787DatasetD)
	if err := x.deleteUser(x.ownerCtx()); err != nil {
		t.Errorf("user delete retry = %v; want success", err)
	}
	x.assertOwnerGone()
	x.assertNoCompileRows(x787DatasetD)
}

// X2: the user route holds D's delete lease (paused at the revoke's read, after
// the take committed); the dataset delete of D arrives. It is refused busy with
// the live-delete-lease message, D's rows are kept, the user delete then
// succeeds, and a dataset-route retry answers CodeForbidden for the gone id.
func TestRC787X2_DatasetDeleteArrivingWhileTheUserRouteHoldsTheLeaseIsBusy(t *testing.T) {
	x := newX787(t, "x2")
	x.seedDataset(x787DatasetD, x787Owner, x787Tenant)
	pause := x.blockPause("x2-revoke", x787RevokePluck)
	userDone := x.goUserRoute()
	x787AwaitPause(t, pause, userDone, "the user route to reach its dirty-claim revoke")
	winner := x.kcRow(x787DatasetD)
	if !strings.HasPrefix(winner.ClaimOwner, "delete:") || winner.ClaimToken == "" {
		t.Fatalf("the user route holds no delete lease on D: owner %q token %q", winner.ClaimOwner, winner.ClaimToken)
	}

	res := func() x787Result {
		data, code, err := x.deleteDatasets(x.ownerCtx(), x787DatasetD)
		return x787Result{data, code, err}
	}()
	if res.code != common.CodeConflict || !errors.Is(res.err, knowledge_compile.ErrDatasetLeaseBusy) {
		t.Errorf("dataset route = code %d, %v; want CodeConflict wrapping ErrDatasetLeaseBusy", res.code, res.err)
	} else if !strings.Contains(res.err.Error(), "under a live delete lease") {
		t.Errorf("dataset route error %q does not name the live delete lease", res.err)
	}
	x.assertDatasetKept(x787DatasetD)
	if after := x.kcRow(x787DatasetD); after.ClaimOwner != winner.ClaimOwner || after.ClaimToken != winner.ClaimToken {
		t.Errorf("the winner's lease changed: owner %q token %q, was owner %q token %q",
			after.ClaimOwner, after.ClaimToken, winner.ClaimOwner, winner.ClaimToken)
	}

	pause.Release()
	if err := x787Await(t, userDone, "the user route to end"); err != nil {
		t.Errorf("user delete = %v; want success", err)
	}
	x.assertOwnerGone()
	x.assertDatasetGone(x787DatasetD)
	x.assertNoCompileRows(x787DatasetD)
	_, code, err := x.deleteDatasets(x.ownerCtx(), x787DatasetD)
	if code != common.CodeForbidden {
		t.Errorf("dataset route retry = code %d, %v; want CodeForbidden for the gone id", code, err)
	}
}

// X3: the user route's snapshot holds D, and the dataset route deletes D after
// that snapshot and before the user route's take (the pause is the user route's
// first ingestion_task read after its load; the callback runs the dataset route
// to completion). Both routes succeed; the user route's take answers gone and
// skips D; no compile row is left.
func TestRC787X3_DatasetDeletedAfterTheUserRouteLoadedItsSnapshot(t *testing.T) {
	x := newX787(t, "x3")
	x.seedDataset(x787DatasetD, x787Owner, x787Tenant)
	var nested x787Result
	pause := x.inlinePause("x3-stale", x787UserTaskRead, func() {
		data, code, err := x.deleteDatasets(x.ownerCtx(), x787DatasetD)
		nested = x787Result{data, code, err}
	})
	if err := x.deleteUser(x.ownerCtx()); err != nil {
		t.Errorf("user delete = %v; want success (D is gone and skipped)", err)
	}
	select {
	case <-pause.held:
	default:
		t.Fatal("the pause never fired: the dataset route did not run between the snapshot and the take")
	}
	x787SuccessCount(t, nested)
	x.assertOwnerGone()
	x.assertDatasetGone(x787DatasetD)
	x.assertNoCompileRows(x787DatasetD)
}

// X4: the dataset route's snapshot holds D, and the user delete of O completes
// after that snapshot and before the dataset route's take (the pause is the
// dataset route's stop-phase read; the callback runs DeleteTx and its external
// cleanup to completion). Both routes succeed, the dataset route reports
// success_count 1 for the gone D, and no compile row is left.
func TestRC787X4_UserDeletedAfterTheDatasetRouteLoadedItsSnapshot(t *testing.T) {
	x := newX787(t, "x4")
	x.seedDataset(x787DatasetD, x787Owner, x787Tenant)
	var nestedErr error
	pause := x.inlinePause("x4-stale", x787StopPhaseRead, func() {
		nestedErr = x.deleteUser(x.ownerCtx())
	})
	data, code, err := x.deleteDatasets(x.ownerCtx(), x787DatasetD)
	select {
	case <-pause.held:
	default:
		t.Fatal("the pause never fired: the user delete did not run between the snapshot and the take")
	}
	if nestedErr != nil {
		t.Errorf("user delete = %v; want success", nestedErr)
	}
	x787SuccessCount(t, x787Result{data, code, err})
	x.assertOwnerGone()
	x.assertDatasetGone(x787DatasetD)
	x.assertNoCompileRows(x787DatasetD)
}

// X5 (RC-805): O owns D and E, D < E (the user route takes leases in sorted
// order). E's kc row carries a live restore lease; it is seeded through the real
// API, knowledge_compile.BeginRestoreLease (E's knowledgebase row exists), not a
// raw row: a deliberate departure from the design, which seeded a raw row. D goes
// stale as in X3. The user delete is refused busy on E; no kc row exists for D
// (the take of the gone D created none), a following publish for D creates none,
// and E's restore lease is untouched. The control: a publish for a live dataset
// F of another user creates its kc row, so the publisher is live.
func TestRC787X5_GoneDatasetLeavesNoCompileRowWhenALaterTakeIsRefused(t *testing.T) {
	x := newX787(t, "x5")
	x.seedDataset(x787DatasetD, x787Owner, x787Tenant)
	x.seedDataset(x787DatasetE, x787Owner, x787Tenant)
	x.seedUser("user-p", "tenant-p")
	x.seedDataset(x787DatasetF, "user-p", "tenant-p")
	previous := knowledge_compile.DefaultPublisher()
	knowledge_compile.SetScheduler(nil)
	knowledge_compile.InitializePublisher(x.db, nil)
	t.Cleanup(func() { knowledge_compile.SetScheduler(previous) })
	if knowledge_compile.DefaultPublisher() == nil {
		t.Fatal("fixture: no publisher after InitializePublisher")
	}

	restoreToken, err := knowledge_compile.BeginRestoreLease(context.Background(), x787DatasetE, 10*time.Minute)
	if err != nil || restoreToken == "" {
		t.Fatalf("restore lease on E = %q, %v", restoreToken, err)
	}
	before := x.kcRow(x787DatasetE)
	if !strings.HasPrefix(before.ClaimOwner, "restore:") || before.ClaimToken != restoreToken || before.ClaimExpiresAt == nil {
		t.Fatalf("E's kc row = owner %q token %q expires %v; want the live restore lease %q", before.ClaimOwner, before.ClaimToken, before.ClaimExpiresAt, restoreToken)
	}

	var nested x787Result
	pause := x.inlinePause("x5-stale", x787UserTaskRead, func() {
		data, code, err := x.deleteDatasets(x.ownerCtx(), x787DatasetD)
		nested = x787Result{data, code, err}
	})
	err = x.deleteUser(x.ownerCtx())
	select {
	case <-pause.held:
	default:
		t.Fatal("the pause never fired: D did not go stale")
	}
	x787SuccessCount(t, nested)
	if !errors.Is(err, knowledge_compile.ErrDatasetLeaseBusy) {
		t.Errorf("user delete = %v; want an error wrapping ErrDatasetLeaseBusy (on E)", err)
	}
	x.assertOwnerIntact()
	x.assertDatasetKept(x787DatasetE)
	x.assertDatasetGone(x787DatasetD)
	x.assertNoCompileRows(x787DatasetD)

	// The publisher is live: a publish for F (a live dataset of another user,
	// with no kc row) creates F's row.
	if n := x.count(&entity.KnowledgeCompileDataset{}, "dataset_id = ?", x787DatasetF); n != 0 {
		t.Fatalf("fixture: %d kc rows for F before the control publish", n)
	}
	if err := knowledge_compile.PublishCompleted(context.Background(), "tenant-p", x787DatasetF, "doc-3f", []string{"tree"}, nil); err != nil {
		t.Fatalf("control publish for F: %v", err)
	}
	if n := x.count(&entity.KnowledgeCompileDataset{}, "dataset_id = ?", x787DatasetF); n != 1 {
		t.Fatalf("control: %d kc rows for F after its publish, want 1 (the publisher is not live)", n)
	}
	// A publish for the gone D creates no row.
	if err := knowledge_compile.PublishCompleted(context.Background(), x787Tenant, x787DatasetD, "doc-1d", []string{"tree"}, nil); err != nil {
		t.Errorf("publish for D: %v", err)
	}
	x.assertNoCompileRows(x787DatasetD)

	after := x.kcRow(x787DatasetE)
	if after.ClaimToken != before.ClaimToken || after.ClaimOwner != before.ClaimOwner ||
		after.ClaimExpiresAt == nil || !after.ClaimExpiresAt.Equal(*before.ClaimExpiresAt) {
		t.Errorf("E's restore lease changed: owner %q token %q expires %v, was owner %q token %q expires %v",
			after.ClaimOwner, after.ClaimToken, after.ClaimExpiresAt, before.ClaimOwner, before.ClaimToken, before.ClaimExpiresAt)
	}
}
