package document

import (
	"context"
	"errors"
	"fmt"
	"sync"
	"testing"
	"time"

	"ragflow/internal/dao"
	"ragflow/internal/engine/types"
	"ragflow/internal/service"
)

// memoryMetadataLock is an in-process stand-in for the Kvrocks lock with the
// same contract: blocking acquisition, token-checked renew/owned, release.
type memoryMetadataLock struct {
	mu          sync.Mutex
	held        map[string]chan struct{}
	unavailable bool
	loseLease   bool
}

type memoryLease struct {
	owner *memoryMetadataLock
	docID string
	done  chan struct{}
}

func newMemoryMetadataLock() *memoryMetadataLock {
	return &memoryMetadataLock{held: map[string]chan struct{}{}}
}

func (m *memoryMetadataLock) lock(ctx context.Context, docID string) (metadataLease, error) {
	if m.unavailable {
		return nil, errors.New("lock service down")
	}
	for {
		m.mu.Lock()
		wait, busy := m.held[docID]
		if !busy {
			done := make(chan struct{})
			m.held[docID] = done
			m.mu.Unlock()
			return &memoryLease{owner: m, docID: docID, done: done}, nil
		}
		m.mu.Unlock()
		select {
		case <-wait:
		case <-ctx.Done():
			return nil, ctx.Err()
		}
	}
}

func (l *memoryLease) Renew(context.Context) bool { return !l.owner.loseLease && l.Owned(nil) }
func (l *memoryLease) Owned(context.Context) bool {
	l.owner.mu.Lock()
	defer l.owner.mu.Unlock()
	return !l.owner.loseLease && l.owner.held[l.docID] == l.done
}
func (l *memoryLease) Release(context.Context) bool {
	l.owner.mu.Lock()
	defer l.owner.mu.Unlock()
	if l.owner.held[l.docID] != l.done {
		return false
	}
	delete(l.owner.held, l.docID)
	close(l.done)
	return true
}

func metadataLockFixture(t *testing.T, records map[string]map[string]interface{}) (*DocumentService, *metadataDocEngine, *memoryMetadataLock) {
	t.Helper()
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertTestKB(t, "kb-1", "tenant-1", 2, 0, 0)
	insertNamedTestDoc(t, "doc-1", "kb-1", "doc1.txt", 0, 0)
	insertNamedTestDoc(t, "doc-2", "kb-1", "doc2.txt", 0, 0)
	engine := newMetadataDocEngine(records, map[string]string{"doc-1": "kb-1", "doc-2": "kb-1"})
	locks := newMemoryMetadataLock()
	svc := testDocumentService(t)
	svc.docEngine = engine
	svc.metadataSvc = service.NewMetadataServiceForTest(dao.NewKnowledgebaseDAO(), engine)
	svc.metadataLock = locks.lock
	return svc, engine, locks
}

func TestSetDocumentMetadataRefusesReplacementWithoutLease(t *testing.T) {
	for _, mode := range []string{"unavailable", "lost"} {
		t.Run(mode, func(t *testing.T) {
			svc, engine, locks := metadataLockFixture(t, map[string]map[string]interface{}{"doc-1": {"author": "alice"}})
			locks.unavailable = mode == "unavailable"
			locks.loseLease = mode == "lost"
			err := svc.SetDocumentMetadata(t.Context(), "doc-1", map[string]interface{}{"author": "bob"})
			if !errors.Is(err, ErrMetadataLeaseLost) {
				t.Fatalf("err = %v, want ErrMetadataLeaseLost", err)
			}
			if got := engine.records["doc-1"]["author"]; got != "alice" {
				t.Fatalf("author = %v, stored metadata must be unchanged", got)
			}
		})
	}
}

func TestSetDocumentMetadataInsertsAbsentRecordWithoutLock(t *testing.T) {
	// Fail-open: the first insert of absent metadata needs no lease.
	svc, engine, locks := metadataLockFixture(t, map[string]map[string]interface{}{})
	locks.unavailable = true
	if err := svc.SetDocumentMetadata(t.Context(), "doc-2", map[string]interface{}{"outline": []interface{}{"x"}}); err != nil {
		t.Fatalf("insert: %v", err)
	}
	if _, ok := engine.records["doc-2"]; !ok {
		t.Fatal("absent metadata must be inserted")
	}
}

func TestDeleteDocumentMetadataKeysRequiresLease(t *testing.T) {
	svc, engine, locks := metadataLockFixture(t, map[string]map[string]interface{}{"doc-1": {"a": "1", "b": "2"}})
	locks.loseLease = true
	if err := svc.DeleteDocumentMetadata(t.Context(), "doc-1", []string{"a"}); !errors.Is(err, ErrMetadataLeaseLost) {
		t.Fatalf("err = %v, want ErrMetadataLeaseLost", err)
	}
	if _, ok := engine.records["doc-1"]["a"]; !ok {
		t.Fatal("key must not be deleted without a lease")
	}
	locks.loseLease = false
	if err := svc.DeleteDocumentMetadata(t.Context(), "doc-1", []string{"a"}); err != nil {
		t.Fatalf("delete with lease: %v", err)
	}
	if _, ok := engine.records["doc-1"]["a"]; ok {
		t.Fatal("key must be deleted with a lease")
	}
}

func TestReplaceDocumentMetadataChecksLeaseBeforeDelete(t *testing.T) {
	svc, engine, locks := metadataLockFixture(t, map[string]map[string]interface{}{"doc-1": {"a": "1"}})
	locks.loseLease = true
	if err := svc.replaceDocumentMetadata(t.Context(), "doc-1", map[string]any{"b": "2"}); !errors.Is(err, ErrMetadataLeaseLost) {
		t.Fatalf("err = %v, want ErrMetadataLeaseLost", err)
	}
	if got := engine.records["doc-1"]; got["a"] != "1" || got["b"] != nil {
		t.Fatalf("record = %v, must be untouched", got)
	}
}

// Two read-merge-write writers interleave read, read, write, write. Under the
// lock the second reads after the first writes, so no key is lost.
func TestConcurrentMetadataMergesLoseNoKeys(t *testing.T) {
	svc, engine, _ := metadataLockFixture(t, map[string]map[string]interface{}{"doc-1": {"base": "x"}})
	var wg sync.WaitGroup
	for i := 0; i < 2; i++ {
		wg.Add(1)
		go func(key string) {
			defer wg.Done()
			err := svc.WithDocumentMetadataLock(t.Context(), "doc-1", func(ctx context.Context) error {
				current, err := svc.GetDocumentMetadataByID(ctx, "doc-1")
				if err != nil {
					return err
				}
				time.Sleep(50 * time.Millisecond)
				next := cloneDocumentMetadata(current)
				next[key] = "set"
				return svc.replaceDocumentMetadata(ctx, "doc-1", next)
			})
			if err != nil {
				t.Errorf("writer %s: %v", key, err)
			}
		}(fmt.Sprintf("k%d", i))
	}
	wg.Wait()
	got := engine.records["doc-1"]
	if got["base"] != "x" || got["k0"] != "set" || got["k1"] != "set" {
		t.Fatalf("record = %v, a concurrent write was lost", got)
	}
}

func TestDocumentMetadataLockKeyMatchesFork(t *testing.T) {
	if got := documentMetadataLockKey("abc"); got != "doc_metadata_abc" {
		t.Fatalf("lock key = %q, want the fork's doc_metadata_<doc_id>", got)
	}
}

// lockObservingEngine records, for each metadata read and write, whether the
// document's lock was held at that moment.
type lockObservingEngine struct {
	*metadataDocEngine
	locks *memoryMetadataLock
	log   []string
}

func (e *lockObservingEngine) note(op, docID string) {
	e.locks.mu.Lock()
	_, held := e.locks.held[docID]
	e.locks.mu.Unlock()
	e.log = append(e.log, fmt.Sprintf("%s:%v", op, held))
}

func (e *lockObservingEngine) SearchMetadata(ctx context.Context, req *types.SearchMetadataRequest) (*types.SearchMetadataResult, error) {
	e.note("read", "doc-1")
	return e.metadataDocEngine.SearchMetadata(ctx, req)
}

func (e *lockObservingEngine) UpdateMetadata(ctx context.Context, docID, datasetID string, meta map[string]interface{}, tenantID string) error {
	e.note("write", docID)
	return e.metadataDocEngine.UpdateMetadata(ctx, docID, datasetID, meta, tenantID)
}

func TestBatchUpdateReadsAndWritesInsideTheLock(t *testing.T) {
	svc, base, locks := metadataLockFixture(t, map[string]map[string]interface{}{"doc-1": {"tags": []interface{}{"old"}}})
	engine := &lockObservingEngine{metadataDocEngine: base, locks: locks}
	svc.docEngine = engine
	svc.metadataSvc = service.NewMetadataServiceForTest(dao.NewKnowledgebaseDAO(), engine)
	if _, _, err := svc.BatchUpdateDocumentMetadatas(documentTestContext(t.Context()), "kb-1", &MetadataSelector{DocumentIDs: []string{"doc-1"}},
		[]MetadataUpdate{{Key: "tags", Value: "new", Match: "old"}}, nil); err != nil {
		t.Fatal(err)
	}
	for _, entry := range engine.log {
		if entry[len(entry)-5:] == "false" {
			t.Fatalf("engine access outside the lock: %v", engine.log)
		}
	}
	if len(engine.log) < 2 {
		t.Fatalf("expected a read and a write, got %v", engine.log)
	}
}

func TestDeleteDocumentAllMetadataHoldsLockWithoutLease(t *testing.T) {
	svc, engine, locks := metadataLockFixture(t, map[string]map[string]interface{}{"doc-1": {"a": "1"}})
	locks.loseLease = true
	if err := svc.DeleteDocumentAllMetadata(t.Context(), "doc-1"); err != nil {
		t.Fatalf("delete-all must not need a lease: %v", err)
	}
	if _, ok := engine.records["doc-1"]; ok {
		t.Fatal("record not deleted")
	}
	// A merge holding the lock blocks the delete until it finishes.
	svc, engine, _ = metadataLockFixture(t, map[string]map[string]interface{}{"doc-1": {"a": "1"}})
	merged := make(chan struct{})
	go func() {
		_ = svc.WithDocumentMetadataLock(t.Context(), "doc-1", func(ctx context.Context) error {
			time.Sleep(100 * time.Millisecond)
			err := svc.SetDocumentMetadata(ctx, "doc-1", map[string]interface{}{"a": "1", "b": "2"})
			close(merged)
			return err
		})
	}()
	time.Sleep(20 * time.Millisecond)
	if err := svc.DeleteDocumentAllMetadata(t.Context(), "doc-1"); err != nil {
		t.Fatal(err)
	}
	select {
	case <-merged:
	default:
		t.Fatal("delete-all ran while a merge held the lock")
	}
	if _, ok := engine.records["doc-1"]; ok {
		t.Fatal("the merge resurrected deleted metadata")
	}
}
