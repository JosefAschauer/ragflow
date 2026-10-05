package forkrun

import (
	"context"
	"errors"
	"fmt"
	"sort"
	"strings"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/engine/types"
	"ragflow/internal/entity"
	"ragflow/internal/storage"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

type purgeEngine struct {
	engine.DocEngine
	chunks   []map[string]any
	deleted  []map[string]any
	metadata []map[string]any
}

func (e *purgeEngine) ChunkStoreExists(context.Context, string, string) (bool, error) {
	return true, nil
}
func (e *purgeEngine) MetadataStoreExists(context.Context, string) (bool, error) { return true, nil }
func (e *purgeEngine) Search(_ context.Context, req *types.SearchRequest) (*types.SearchResult, error) {
	if req.Filter["doc_id"] != "doc-1" || len(req.KbIDs) != 1 || req.KbIDs[0] != "kb1" {
		return nil, fmt.Errorf("unexpected search %+v", req)
	}
	return &types.SearchResult{Chunks: e.chunks, Total: int64(len(e.chunks))}, nil
}
func (e *purgeEngine) DeleteChunks(_ context.Context, condition map[string]any, _, _ string) (int64, error) {
	e.deleted = append(e.deleted, condition)
	return 1, nil
}
func (e *purgeEngine) DeleteMetadata(_ context.Context, condition map[string]any, _ string) (int64, error) {
	e.metadata = append(e.metadata, condition)
	return 1, nil
}

type purgeStorage struct {
	storage.Storage
	removed []string
	err     error
}

func (s *purgeStorage) Remove(_ context.Context, bucket, key string, _ ...string) error {
	if s.err != nil {
		return s.err
	}
	s.removed = append(s.removed, bucket+"/"+key)
	return nil
}

func purgeDB(t *testing.T) *gorm.DB {
	t.Helper()
	db, err := gorm.Open(sqlite.Open("file:"+strings.ReplaceAll(t.Name(), "/", "_")+"?mode=memory&cache=shared"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	if err := db.AutoMigrate(&entity.Task{}, &entity.ForkObjectInventory{}); err != nil {
		t.Fatal(err)
	}
	for _, row := range []any{
		&entity.Task{ID: "range-1", DocID: "doc-1"},
		&entity.Task{ID: "other", DocID: "doc-2"},
		&entity.ForkObjectInventory{DocID: "doc-1", Bucket: "kb1", Key: "inv-only", KbID: "kb1", TaskID: "range-1"},
		&entity.ForkObjectInventory{DocID: "doc-2", Bucket: "kb1", Key: "other-doc", KbID: "kb1", TaskID: "other"},
	} {
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	return db
}

// TestPurgeDocumentFollowsTheFork pins L23: objects are the inventory plus the
// document's image references in this dataset's bucket; text rows, metadata
// and the ledger go, and only the document's own rows.
func TestPurgeDocumentFollowsTheFork(t *testing.T) {
	db := purgeDB(t)
	eng := &purgeEngine{chunks: []map[string]any{
		{"img_id": "kb1-chunk-a", "display_img_id": "kb1-chunk-a.display.v1"},
		{"img_id": "other-bucket-x"},
		{"img_id": ""},
	}}
	store := &purgeStorage{}
	if err := (EnginePurger{DB: db, Engine: eng, Objects: store}).PurgeDocument(context.Background(), "t1", "kb1", "doc-1"); err != nil {
		t.Fatal(err)
	}
	sort.Strings(store.removed)
	want := []string{"kb1/chunk-a", "kb1/chunk-a.display.v1", "kb1/inv-only"}
	if fmt.Sprint(store.removed) != fmt.Sprint(want) {
		t.Fatalf("removed = %v, want %v", store.removed, want)
	}
	if len(eng.deleted) != 1 || eng.deleted[0]["doc_id"] != "doc-1" || len(eng.metadata) != 1 || eng.metadata[0]["id"] != "doc-1" {
		t.Fatalf("engine deletes = %v, metadata = %v", eng.deleted, eng.metadata)
	}
	var tasks, inventory int64
	db.Model(&entity.Task{}).Count(&tasks)
	db.Model(&entity.ForkObjectInventory{}).Count(&inventory)
	if tasks != 1 || inventory != 1 {
		t.Fatalf("rows left: tasks %d, inventory %d; want only doc-2's", tasks, inventory)
	}
}

// TestPurgeDocumentKeepsLedgerWhenAStepFails pins the barrier: the ledger rows
// are deleted only after every other step succeeded, so the purge is retried.
func TestPurgeDocumentKeepsLedgerWhenAStepFails(t *testing.T) {
	db := purgeDB(t)
	store := &purgeStorage{err: errors.New("object store down")}
	if err := (EnginePurger{DB: db, Engine: &purgeEngine{}, Objects: store}).PurgeDocument(context.Background(), "t1", "kb1", "doc-1"); err == nil {
		t.Fatal("a failed object removal must fail the purge")
	}
	var tasks int64
	db.Model(&entity.Task{}).Where("doc_id = ?", "doc-1").Count(&tasks)
	if tasks != 1 {
		t.Fatalf("ledger rows = %d after a failed purge, want 1", tasks)
	}
}

type countingPurger struct{ docs []string }

func (p *countingPurger) PurgeDocument(_ context.Context, _, _, docID string) error {
	p.docs = append(p.docs, docID)
	return nil
}

type guardLock struct {
	free     bool
	released *[]string
	doc      string
}

func (l guardLock) AcquireWithin(context.Context) (bool, error) { return l.free, nil }
func (l guardLock) Renew(context.Context) bool                  { return true }
func (l guardLock) Release(context.Context) bool {
	*l.released = append(*l.released, l.doc)
	return true
}

// TestGuardTakesEveryLeaseOrNone pins L24: a delete, rerun or rebuild guard
// takes the run lease of every document before anything is purged; one
// document under a live run refuses the whole guard, purges nothing and gives
// back the leases already taken.
func TestGuardTakesEveryLeaseOrNone(t *testing.T) {
	previous := RunLocks
	t.Cleanup(func() { RunLocks = previous })
	var released []string
	busy := map[string]bool{"doc2": true}
	RunLocks = func(docID, _ string) (Lock, error) {
		return guardLock{free: !busy[docID], released: &released, doc: docID}, nil
	}
	targets := []Target{{"t1", "kb1", "doc1"}, {"t1", "kb1", "doc2"}, {"t1", "kb1", "doc3"}}
	purger := &countingPurger{}
	if _, err := HoldGuard(context.Background(), purger, targets); !errors.Is(err, ErrLeaseUnavailable) {
		t.Fatalf("err = %v; want ErrLeaseUnavailable", err)
	}
	if len(purger.docs) != 0 || fmt.Sprint(released) != "[doc1]" {
		t.Fatalf("purged %v, released %v; want nothing purged and doc1's lease given back", purger.docs, released)
	}
	busy = nil
	released = nil
	guard, err := HoldGuard(context.Background(), purger, targets)
	if err != nil {
		t.Fatal(err)
	}
	if err := guard.Purge(); err != nil || fmt.Sprint(purger.docs) != "[doc1 doc2 doc3]" {
		t.Fatalf("purged %v, %v", purger.docs, err)
	}
	if len(released) != 0 {
		t.Fatalf("leases released before the caller finished: %v", released)
	}
	guard.Release()
	guard.Release()
	sort.Strings(released)
	if fmt.Sprint(released) != "[doc1 doc2 doc3]" {
		t.Fatalf("released %v; want every lease once", released)
	}
}

// exclusiveLocks hands out run-lease locks that exclude each other per
// document, as Kvrocks does.
type exclusiveLocks struct{ held map[string]string }

type exclusiveLock struct {
	locks      *exclusiveLocks
	doc, owner string
}

func (l exclusiveLock) AcquireWithin(context.Context) (bool, error) {
	if _, busy := l.locks.held[l.doc]; busy {
		return false, nil
	}
	l.locks.held[l.doc] = l.owner
	return true, nil
}
func (l exclusiveLock) Renew(context.Context) bool { return true }
func (l exclusiveLock) Release(context.Context) bool {
	if l.locks.held[l.doc] == l.owner {
		delete(l.locks.held, l.doc)
	}
	return true
}

// TestNestedGuardReusesTheEnclosingLeases pins L24 for operations that guard
// documents before an inner path guards them again (file delete, then the
// document removal): the inner guard purges under the enclosing leases
// instead of being refused by them, and only the enclosing guard releases.
func TestNestedGuardReusesTheEnclosingLeases(t *testing.T) {
	db := purgeDB(t)
	if err := db.AutoMigrate(&entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb1", Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	previousDB, previousLocks := dao.DB, RunLocks
	t.Cleanup(func() { dao.DB, RunLocks = previousDB, previousLocks })
	dao.DB = db
	locks := &exclusiveLocks{held: map[string]string{}}
	n := 0
	RunLocks = func(docID, _ string) (Lock, error) {
		n++
		return exclusiveLock{locks: locks, doc: docID, owner: fmt.Sprint(n)}, nil
	}
	purger := &countingPurger{}
	outer, err := HoldGuard(context.Background(), purger, []Target{{"t1", "kb1", "doc-1"}})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := GuardForkDocuments(context.Background(), "t1", "kb1", "doc-1"); !errors.Is(err, ErrLeaseUnavailable) {
		t.Fatalf("an unrelated guard = %v; want refused while the lease is held", err)
	}
	inner, err := GuardForkDocuments(WithGuard(context.Background(), outer), "t1", "kb1", "doc-1")
	if err != nil {
		t.Fatalf("nested guard refused by its own enclosing guard: %v", err)
	}
	if err := inner.Purge(); err != nil || fmt.Sprint(purger.docs) != "[doc-1]" {
		t.Fatalf("nested purge: %v, %v", purger.docs, err)
	}
	inner.Release()
	if _, held := locks.held["doc-1"]; !held {
		t.Fatal("the nested guard released the enclosing lease")
	}
	outer.Release()
	if len(locks.held) != 0 {
		t.Fatalf("leases left after the enclosing release: %v", locks.held)
	}
}
