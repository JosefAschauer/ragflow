package dataset

import (
	"context"
	"fmt"
	"testing"
	"time"

	"gorm.io/gorm"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/knowledge_compile"
	"ragflow/internal/storage"
)

// RC-787 U2: the dataset delete under the delete lease. The unit tier runs on
// SQLite, which ignores FOR UPDATE: lock behaviour is pinned only in the
// integration tier (rc787_*_mysql_integration_test.go).

// rc787KB has the dataset id form, so DeleteDatasets accepts it.
const rc787KB = "0787000000004000a000000000000787"

// rc787Store is the memory storage with test hooks in the removal steps. A
// done context fails every call the way a real client does.
type rc787Store struct {
	storage.Storage
	afterRemove        func(ctx context.Context, bucket, key string)
	beforeRemoveBucket func(ctx context.Context, bucket string)
	removeErr          error
	removed            []string
}

func (s *rc787Store) Remove(ctx context.Context, bucket, fnm string, tenantID ...string) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	if s.removeErr != nil {
		return s.removeErr
	}
	if err := s.Storage.Remove(ctx, bucket, fnm, tenantID...); err != nil {
		return err
	}
	s.removed = append(s.removed, fnm)
	if s.afterRemove != nil {
		s.afterRemove(ctx, bucket, fnm)
	}
	return nil
}

func (s *rc787Store) ObjectExists(ctx context.Context, bucket, fnm string) (bool, error) {
	if err := ctx.Err(); err != nil {
		return false, err
	}
	return s.Storage.ObjectExists(ctx, bucket, fnm)
}

func (s *rc787Store) BucketExistsWithError(ctx context.Context, bucket string) (bool, error) {
	if err := ctx.Err(); err != nil {
		return false, err
	}
	return s.Storage.BucketExistsWithError(ctx, bucket)
}

func (s *rc787Store) RemoveBucket(ctx context.Context, bucket string) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	if s.beforeRemoveBucket != nil {
		s.beforeRemoveBucket(ctx, bucket)
	}
	return s.Storage.RemoveBucket(ctx, bucket)
}

type rc787Fixture struct {
	t       *testing.T
	db      *gorm.DB
	kb      *entity.Knowledgebase
	svc     *DatasetService
	store   *rc787Store
	claimer knowledge_compile.Claimer
	docs    []string
	// seamReached counts the runs of datasetDeleteRowsSeam.
	seamReached int
}

// newRC787Fixture seeds dataset rc787KB of tenant-1 with docs documents, each with
// an object, and one stray object in the bucket (so the bucket step runs). It
// installs the memory storage with hooks and a real claimer on db.
func newRC787Fixture(t *testing.T, db *gorm.DB, docs int) *rc787Fixture {
	t.Helper()
	pushServiceDB(t, db)
	insertDatasetUpdateKB(t, rc787KB, "tenant-1", "Dataset")
	mem := storage.NewMemoryStorage()
	f := &rc787Fixture{t: t, db: db, store: &rc787Store{Storage: mem}, svc: testDatasetUpdateService(t)}
	for i := 1; i <= docs; i++ {
		id, loc := fmt.Sprintf("doc-%d", i), fmt.Sprintf("obj-%d", i)
		if err := db.Exec("INSERT INTO document (id, kb_id, name, parser_id, parser_config, type, created_by, suffix, location) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
			id, rc787KB, "Document", "general", "{}", "pdf", "tenant-1", "pdf", loc).Error; err != nil {
			t.Fatal(err)
		}
		if err := mem.Put(t.Context(), rc787KB, loc, []byte("content")); err != nil {
			t.Fatal(err)
		}
		f.docs = append(f.docs, id)
	}
	if err := mem.Put(t.Context(), rc787KB, "stray", []byte("content")); err != nil {
		t.Fatal(err)
	}
	factory := storage.GetStorageFactory()
	previous := factory.GetStorage()
	factory.SetStorage(f.store)
	t.Cleanup(func() { factory.SetStorage(previous) })

	previousScheduler := knowledge_compile.DefaultPublisher()
	knowledge_compile.SetScheduler(nil)
	knowledge_compile.InitializePublisher(db, nil)
	f.claimer = knowledge_compile.DefaultClaimer()
	t.Cleanup(func() { knowledge_compile.SetScheduler(previousScheduler) })

	kb, err := dao.NewKnowledgebaseDAO().GetByID(t.Context(), db, rc787KB)
	if err != nil {
		t.Fatal(err)
	}
	f.kb = kb
	t.Cleanup(func() { datasetDeleteRowsSeam = nil })
	datasetDeleteRowsSeam = func(string) { f.seamReached++ }
	return f
}

func newRC787SQLFixture(t *testing.T, docs int) *rc787Fixture {
	t.Helper()
	db := setupServiceTestDB(t)
	return newRC787Fixture(t, db, docs)
}

// onSeam runs fn in datasetDeleteRowsSeam (after the keeper's Finish, before the
// row transaction) and still counts the run.
func (f *rc787Fixture) onSeam(fn func()) {
	datasetDeleteRowsSeam = func(string) {
		f.seamReached++
		fn()
	}
}

func (f *rc787Fixture) del() ([]string, error) {
	f.t.Helper()
	return f.svc.deleteDataset(f.t.Context(), f.kb)
}

// seedKC inserts the dataset's scheduling row and its queue entries.
func (f *rc787Fixture) seedKC(state, owner, token string, expires *time.Time, backlog, inflight int) {
	f.t.Helper()
	row := entity.KnowledgeCompileDataset{DatasetID: rc787KB, TenantID: "tenant-1", State: state,
		ClaimOwner: owner, ClaimToken: token, ClaimExpiresAt: expires}
	if err := f.db.Create(&row).Error; err != nil {
		f.t.Fatalf("seed the scheduling row: %v", err)
	}
	entry := func(i int) entity.KnowledgeCompileEntry {
		return entity.KnowledgeCompileEntry{DatasetID: rc787KB, DocID: fmt.Sprintf("queued-%d", i), QueuePosition: int64(i),
			EventType: "doc_completed", Variants: []string{"wiki"}, TaskTypes: []string{"Wiki"}}
	}
	for i := 1; i <= backlog; i++ {
		if err := f.db.Create(&entity.KnowledgeCompileBacklog{KnowledgeCompileEntry: entry(i)}).Error; err != nil {
			f.t.Fatal(err)
		}
	}
	for i := 1; i <= inflight; i++ {
		if err := f.db.Create(&entity.KnowledgeCompileInflight{KnowledgeCompileEntry: entry(100 + i)}).Error; err != nil {
			f.t.Fatal(err)
		}
	}
}

func (f *rc787Fixture) kc() (entity.KnowledgeCompileDataset, bool) {
	f.t.Helper()
	var rows []entity.KnowledgeCompileDataset
	if err := f.db.Where("dataset_id = ?", rc787KB).Find(&rows).Error; err != nil {
		f.t.Fatal(err)
	}
	if len(rows) == 0 {
		return entity.KnowledgeCompileDataset{}, false
	}
	return rows[0], true
}

func (f *rc787Fixture) count(model any, where string, args ...any) int64 {
	f.t.Helper()
	var n int64
	if err := f.db.Model(model).Where(where, args...).Count(&n).Error; err != nil {
		f.t.Fatal(err)
	}
	return n
}

// queues counts the dataset's backlog and inflight entries.
func (f *rc787Fixture) queues() (backlog, inflight int64) {
	f.t.Helper()
	return f.count(&entity.KnowledgeCompileBacklog{}, "dataset_id = ?", rc787KB),
		f.count(&entity.KnowledgeCompileInflight{}, "dataset_id = ?", rc787KB)
}

// requireRowsKept fails unless the knowledgebase and every document row exist.
func (f *rc787Fixture) requireRowsKept() {
	f.t.Helper()
	if f.count(&entity.Knowledgebase{}, "id = ?", rc787KB) != 1 {
		f.t.Fatal("the refused delete removed the knowledgebase row")
	}
	if got := f.count(&entity.Document{}, "kb_id = ?", rc787KB); got != int64(len(f.docs)) {
		f.t.Fatalf("document rows = %d, want %d kept", got, len(f.docs))
	}
}

// requireRowsGone fails unless the knowledgebase, document and scheduling rows are
// gone.
func (f *rc787Fixture) requireRowsGone() {
	f.t.Helper()
	if f.count(&entity.Knowledgebase{}, "id = ?", rc787KB) != 0 || f.count(&entity.Document{}, "kb_id = ?", rc787KB) != 0 {
		f.t.Fatal("the delete left the knowledgebase or document rows")
	}
	f.requireNoSchedulingRows()
}

func (f *rc787Fixture) requireNoSchedulingRows() {
	f.t.Helper()
	if _, found := f.kc(); found {
		f.t.Fatal("the scheduling row stays after the delete")
	}
	if b, i := f.queues(); b != 0 || i != 0 {
		f.t.Fatalf("queue entries after the delete: backlog %d, inflight %d", b, i)
	}
}

// requireKCKept fails when the scheduling row was deleted by a refused delete.
func (f *rc787Fixture) requireKCKept() entity.KnowledgeCompileDataset {
	f.t.Helper()
	row, found := f.kc()
	if !found {
		f.t.Fatal("the refused delete removed the scheduling row")
	}
	return row
}

func future() *time.Time { t := time.Now().Add(time.Hour); return &t }

func past() *time.Time { t := time.Now().Add(-time.Hour); return &t }

func (f *rc787Fixture) seedDirty(documentID, datasetID, state string, expires *time.Time) {
	f.t.Helper()
	owner := ""
	if state == entity.WikiDirtyStateRunning {
		owner = "worker-dirty"
	}
	row := entity.WikiDocumentDirty{DocumentID: documentID, DatasetID: datasetID, TenantID: "tenant-1", Revision: 1,
		AffectedChunkIDs: "[]", RunAfter: time.Now(), State: state, ClaimOwner: owner, ClaimExpiresAt: expires}
	if err := f.db.Create(&row).Error; err != nil {
		f.t.Fatalf("seed a wiki dirty row: %v", err)
	}
}
