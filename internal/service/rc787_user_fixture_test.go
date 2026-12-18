package service

import (
	"context"
	"slices"
	"testing"
	"time"

	"gorm.io/gorm"

	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/knowledge_compile"
)

// RC-787 U3: the user delete under delete leases. The SQLite fixtures ignore
// FOR UPDATE and FOR SHARE: lock behaviour is pinned in the integration tier
// (rc787_*_mysql_integration_test.go).

const (
	rc787uUserID = "user-1"
	rc787uEmail  = "user1@example.com"
)

// rc787uEngine is a qdrant-typed engine whose chunk-store drop honours its
// context: the first external step of the pre-stage observes a cancelled lease
// context through it, and a drop that ran is recorded.
type rc787uEngine struct {
	engine.DocEngine
	dropped []string
	// dropPanic, when set, is what a chunk-store drop panics with.
	dropPanic any
}

func (e *rc787uEngine) GetType() string { return "qdrant" }
func (e *rc787uEngine) DropChunkStore(ctx context.Context, name, datasetID string) error {
	if e.dropPanic != nil {
		panic(e.dropPanic)
	}
	if err := ctx.Err(); err != nil {
		return err
	}
	e.dropped = append(e.dropped, name+"/"+datasetID)
	return nil
}

// rc787uEnv is one user delete fixture: the user, datasets it created (each with
// one document), the engine and the compile claimer over the test database.
type rc787uEnv struct {
	t       *testing.T
	db      *gorm.DB
	engine  *rc787uEngine
	claimer knowledge_compile.Claimer
	kbs     []string
}

// rc787uNew builds the fixture on the SQLite database of the user delete tests.
func rc787uNew(t *testing.T, kbs ...string) *rc787uEnv {
	t.Helper()
	return rc787uOn(t, setupUserDeletionDB(t), kbs...)
}

// rc787uOn builds the fixture on db, which must already be dao.DB: the lease API
// resolves dao.DB itself, so a delete on another handle would split the lease
// and the row transaction. It restores every seam and the compile scheduler when
// t ends.
func rc787uOn(t *testing.T, db *gorm.DB, kbs ...string) *rc787uEnv {
	t.Helper()
	if dao.DB != db {
		t.Fatal("the delete fixture's database is not dao.DB")
	}
	env := &rc787uEnv{t: t, db: db, engine: &rc787uEngine{}, kbs: kbs}
	previous := knowledge_compile.DefaultPublisher()
	knowledge_compile.SetScheduler(nil)
	knowledge_compile.InitializePublisher(db, nil)
	env.claimer = knowledge_compile.DefaultClaimer()
	if env.claimer == nil {
		t.Fatal("no compile claimer installed")
	}
	t.Cleanup(func() {
		knowledge_compile.SetScheduler(previous)
		userDeleteLeasedSeam = nil
		userDeleteAttemptSeam = nil
		newDeleteLeaseKeeper = knowledge_compile.NewDeleteLeaseKeeper
	})
	env.create(&entity.User{ID: rc787uUserID, Email: rc787uEmail, Nickname: "user", IsActive: "0", IsAuthenticated: "1", IsAnonymous: "0"})
	for _, kb := range kbs {
		env.create(&entity.Knowledgebase{ID: kb, TenantID: "team", Name: kb, ParserID: "general", CreatedBy: rc787uUserID, Permission: "me", EmbdID: "e"})
		env.create(&entity.Document{ID: "doc-" + kb, KbID: kb, ParserID: "general", ParserConfig: entity.JSONMap{}, Type: "pdf", CreatedBy: rc787uUserID, Suffix: "pdf"})
	}
	return env
}

func (e *rc787uEnv) create(rows ...any) {
	e.t.Helper()
	for _, row := range rows {
		if err := e.db.Create(row).Error; err != nil {
			e.t.Fatalf("seed %T: %v", row, err)
		}
	}
}

// kcRow seeds a scheduling row; edit sets its state and lease.
func (e *rc787uEnv) kcRow(dataset string, edit func(*entity.KnowledgeCompileDataset)) {
	e.t.Helper()
	row := entity.KnowledgeCompileDataset{DatasetID: dataset, TenantID: "team", State: entity.DatasetStateIdle}
	if edit != nil {
		edit(&row)
	}
	e.create(&row)
}

func (e *rc787uEnv) backlog(dataset, doc string, position int64) {
	e.t.Helper()
	e.create(&entity.KnowledgeCompileBacklog{KnowledgeCompileEntry: entity.KnowledgeCompileEntry{
		DatasetID: dataset, DocID: doc, QueuePosition: position, EventType: "chunk", Variants: []string{}, TaskTypes: []string{}}})
}

func (e *rc787uEnv) inflight(dataset, doc string, position int64) {
	e.t.Helper()
	e.create(&entity.KnowledgeCompileInflight{KnowledgeCompileEntry: entity.KnowledgeCompileEntry{
		DatasetID: dataset, DocID: doc, QueuePosition: position, EventType: "chunk", Variants: []string{}, TaskTypes: []string{}}})
}

// pendingWithBacklog seeds a pending, idle-leased row with one backlog entry:
// a row a worker can claim.
func (e *rc787uEnv) pendingWithBacklog(dataset string) {
	e.t.Helper()
	e.kcRow(dataset, func(r *entity.KnowledgeCompileDataset) { r.State = entity.DatasetStatePending })
	e.backlog(dataset, "queued-"+dataset, 1)
}

// dirty seeds a wiki dirty row.
func (e *rc787uEnv) dirty(doc, dataset, state, owner string, expires *time.Time) {
	e.t.Helper()
	e.create(&entity.WikiDocumentDirty{DocumentID: doc, DatasetID: dataset, TenantID: "team", Revision: 1,
		AffectedChunkIDs: "[]", RunAfter: time.Now().Add(-time.Minute), State: state, ClaimOwner: owner, ClaimExpiresAt: expires})
}

// run is the delete the admin route runs, up to the commit.
func (e *rc787uEnv) run() error {
	e.t.Helper()
	service := UserDeletionService{engine: e.engine, storage: &deletionStorage{}}
	_, _, err := service.DeleteTx(e.t.Context(), dao.DB, &entity.User{ID: rc787uUserID, Email: rc787uEmail})
	return err
}

func (e *rc787uEnv) count(model any, query string, args ...any) int64 {
	e.t.Helper()
	var n int64
	if err := e.db.Model(model).Where(query, args...).Count(&n).Error; err != nil {
		e.t.Fatalf("count %T: %v", model, err)
	}
	return n
}

// row is the scheduling row of dataset.
func (e *rc787uEnv) row(dataset string) entity.KnowledgeCompileDataset {
	e.t.Helper()
	var row entity.KnowledgeCompileDataset
	if err := e.db.Where("dataset_id = ?", dataset).First(&row).Error; err != nil {
		e.t.Fatalf("load the scheduling row of %s: %v", dataset, err)
	}
	return row
}

// assertKept fails unless the user, every dataset and every document still
// exist: the delete committed nothing.
func (e *rc787uEnv) assertKept() {
	e.t.Helper()
	if n := e.count(&entity.User{}, "id = ?", rc787uUserID); n != 1 {
		e.t.Fatalf("user rows = %d, want the user kept", n)
	}
	for _, kb := range e.kbs {
		if n := e.count(&entity.Knowledgebase{}, "id = ?", kb); n != 1 {
			e.t.Fatalf("knowledgebase %s rows = %d, want it kept", kb, n)
		}
		if n := e.count(&entity.Document{}, "id = ?", "doc-"+kb); n != 1 {
			e.t.Fatalf("document of %s rows = %d, want it kept", kb, n)
		}
	}
}

// assertGone fails unless the user, every dataset, document and scheduling row
// of the fixture is deleted.
func (e *rc787uEnv) assertGone() {
	e.t.Helper()
	if n := e.count(&entity.User{}, "id = ?", rc787uUserID); n != 0 {
		e.t.Fatalf("user rows = %d, want the user deleted", n)
	}
	for _, kb := range e.kbs {
		if n := e.count(&entity.Knowledgebase{}, "id = ?", kb); n != 0 {
			e.t.Fatalf("knowledgebase %s rows = %d, want it deleted", kb, n)
		}
		if n := e.count(&entity.Document{}, "id = ?", "doc-"+kb); n != 0 {
			e.t.Fatalf("document of %s rows = %d, want it deleted", kb, n)
		}
		for _, model := range []any{&entity.KnowledgeCompileDataset{}, &entity.KnowledgeCompileBacklog{}, &entity.KnowledgeCompileInflight{}} {
			if n := e.count(model, "dataset_id = ?", kb); n != 0 {
				e.t.Fatalf("%T rows of %s = %d, want none", model, kb, n)
			}
		}
	}
}

// assertReleased fails unless dataset's scheduling row holds no lease.
func (e *rc787uEnv) assertReleased(dataset string) {
	e.t.Helper()
	if row := e.row(dataset); row.ClaimOwner != "" || row.ClaimToken != "" || row.ClaimExpiresAt != nil {
		e.t.Fatalf("%s still holds a lease: owner %q token %q expires %v", dataset, row.ClaimOwner, row.ClaimToken, row.ClaimExpiresAt)
	}
}

// setLeaseExpiry moves the expiry of dataset's lease, the token unchanged.
func (e *rc787uEnv) setLeaseExpiry(dataset string, at time.Time) {
	e.t.Helper()
	if err := e.db.Model(&entity.KnowledgeCompileDataset{}).Where("dataset_id = ?", dataset).Update("claim_expires_at", at).Error; err != nil {
		e.t.Fatalf("move the lease expiry of %s: %v", dataset, err)
	}
}

// stealLease changes the token of dataset's lease: another holder took it.
func (e *rc787uEnv) stealLease(dataset string) {
	e.t.Helper()
	if err := e.db.Model(&entity.KnowledgeCompileDataset{}).Where("dataset_id = ?", dataset).Update("claim_token", "stolen").Error; err != nil {
		e.t.Fatalf("change the lease token of %s: %v", dataset, err)
	}
}

// claimAll drains the claimable datasets: the ids a worker's TryClaim takes, in
// the order it takes them.
func (e *rc787uEnv) claimAll() []string {
	e.t.Helper()
	var got []string
	for range 10 {
		claimed, ok, err := e.claimer.TryClaim(e.t.Context())
		if err != nil {
			e.t.Fatalf("TryClaim: %v", err)
		}
		if !ok {
			break
		}
		got = append(got, claimed.DatasetID)
	}
	slices.Sort(got)
	return got
}
