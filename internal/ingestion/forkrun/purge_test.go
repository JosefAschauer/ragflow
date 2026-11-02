package forkrun

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"sort"
	"strings"
	"sync/atomic"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/engine/qdrant"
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

var purgeDBs atomic.Int64

// purgeDB is a fresh in-memory database per call: the name is unique and the
// connection is closed with the test, so a repeated run never meets old rows.
func purgeDB(t *testing.T) *gorm.DB {
	t.Helper()
	name := fmt.Sprintf("%s_%d", strings.ReplaceAll(t.Name(), "/", "_"), purgeDBs.Add(1))
	db, err := gorm.Open(sqlite.Open("file:"+name+"?mode=memory&cache=shared"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	if sqlDB, err := db.DB(); err == nil {
		t.Cleanup(func() { _ = sqlDB.Close() })
	}
	if err := db.AutoMigrate(&entity.Task{}, &entity.ForkObjectInventory{}, &entity.ForkEnrichmentDecision{}); err != nil {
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

// fakeVision records the order of the vision steps against the object removals.
type fakeVision struct {
	names      []string
	readErr    error
	deleteErr  error
	availErr   error
	dropErr    error
	events     *[]string
	available  []string
	dropped    []string
	deletedFor []string
}

func (v *fakeVision) VisionDocumentImageIDs(_ context.Context, tenantID, kbID, docID string) ([]string, error) {
	*v.events = append(*v.events, "read-images")
	if v.readErr != nil {
		return nil, v.readErr
	}
	return v.names, nil
}
func (v *fakeVision) DeleteVisionDocumentPoints(_ context.Context, tenantID, kbID, docID string) (int, error) {
	*v.events = append(*v.events, "delete-points")
	v.deletedFor = append(v.deletedFor, tenantID+"/"+kbID+"/"+docID)
	return 1, v.deleteErr
}
func (v *fakeVision) DropDatasetVision(_ context.Context, tenantID, kbID string) error {
	v.dropped = append(v.dropped, tenantID+"/"+kbID)
	return v.dropErr
}
func (v *fakeVision) SetVisionDocAvailability(_ context.Context, tenantID, kbID, docID string, available int) error {
	v.available = append(v.available, fmt.Sprintf("%s/%s/%s=%d", tenantID, kbID, docID, available))
	return v.availErr
}

type eventStorage struct {
	purgeStorage
	events *[]string
}

func (s *eventStorage) Remove(ctx context.Context, bucket, key string, more ...string) error {
	*s.events = append(*s.events, "remove "+bucket+"/"+key)
	return s.purgeStorage.Remove(ctx, bucket, key, more...)
}

// TestPurgeDocumentRemovesVisionPointsAndImages pins L27: page images named
// only by vision payloads are collected before the points go, removed with the
// other objects, and the vision points are deleted after the text rows.
func TestPurgeDocumentRemovesVisionPointsAndImages(t *testing.T) {
	db := purgeDB(t)
	var events []string
	vision := &fakeVision{events: &events, names: []string{"kb1-page-1", "kb1-page-1.display.v1", "otherkb-page", "kb1-"}}
	store := &eventStorage{events: &events}
	eng := &purgeEngine{chunks: []map[string]any{{"img_id": "kb1-chunk-a"}}}
	if err := (EnginePurger{DB: db, Engine: eng, Objects: store, Vision: vision}).PurgeDocument(context.Background(), "t1", "kb1", "doc-1"); err != nil {
		t.Fatal(err)
	}
	sort.Strings(store.removed)
	want := []string{"kb1/chunk-a", "kb1/inv-only", "kb1/page-1", "kb1/page-1.display.v1"}
	if fmt.Sprint(store.removed) != fmt.Sprint(want) {
		t.Fatalf("removed = %v, want %v (other buckets and empty keys are not this dataset's)", store.removed, want)
	}
	if fmt.Sprint(vision.deletedFor) != "[t1/kb1/doc-1]" {
		t.Fatalf("vision points deleted for %v", vision.deletedFor)
	}
	if events[0] != "read-images" || events[len(events)-1] != "delete-points" {
		t.Fatalf("event order %v: images are read first and the points deleted after the object removals", events)
	}
	var tasks int64
	db.Model(&entity.Task{}).Where("doc_id = ?", "doc-1").Count(&tasks)
	if tasks != 0 {
		t.Fatalf("ledger rows = %d after a complete purge", tasks)
	}
}

// TestPurgeDocumentVisionFailuresKeepTheLedger pins the barrier for the vision
// steps: a failed image read removes nothing, a failed point delete keeps the
// ledger so the purge is retried; neither is reported as purged.
func TestPurgeDocumentVisionFailuresKeepTheLedger(t *testing.T) {
	for name, tc := range map[string]struct {
		vision      func(*[]string) *fakeVision
		wantRemoved int
	}{
		"image read fails": {func(e *[]string) *fakeVision { return &fakeVision{events: e, readErr: errors.New("qdrant down")} }, 0},
		"point delete fails": {func(e *[]string) *fakeVision {
			return &fakeVision{events: e, names: []string{"kb1-page-1"}, deleteErr: errors.New("points remain")}
		}, 2},
	} {
		t.Run(name, func(t *testing.T) {
			db := purgeDB(t)
			var events []string
			store := &purgeStorage{}
			err := (EnginePurger{DB: db, Engine: &purgeEngine{}, Objects: store, Vision: tc.vision(&events)}).PurgeDocument(context.Background(), "t1", "kb1", "doc-1")
			if err == nil {
				t.Fatal("a failed vision step must fail the purge")
			}
			if len(store.removed) != tc.wantRemoved {
				t.Fatalf("removed %v, want %d objects", store.removed, tc.wantRemoved)
			}
			var tasks, inventory int64
			db.Model(&entity.Task{}).Where("doc_id = ?", "doc-1").Count(&tasks)
			db.Model(&entity.ForkObjectInventory{}).Where("doc_id = ?", "doc-1").Count(&inventory)
			if tasks != 1 || inventory != 1 {
				t.Fatalf("ledger rows %d / inventory %d after a failed purge, want both kept", tasks, inventory)
			}
		})
	}
}

type visionEngine struct {
	*purgeEngine
	client *qdrant.Client
}

func (e visionEngine) VisionStore() *qdrant.Client { return e.client }

// TestPurgerTakesTheVisionStoreFromTheEngine pins that no wiring is needed at
// EnginePurger construction sites: a Qdrant engine carries its vision store.
func TestPurgerTakesTheVisionStoreFromTheEngine(t *testing.T) {
	var paths []string
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		paths = append(paths, r.URL.Path)
		_ = json.NewEncoder(w).Encode(map[string]any{"status": "ok", "result": map[string]any{"exists": false}})
	}))
	defer server.Close()
	client, err := qdrant.NewClient(server.URL, nil)
	if err != nil {
		t.Fatal(err)
	}
	eng := visionEngine{purgeEngine: &purgeEngine{}, client: client}
	if err := (EnginePurger{DB: purgeDB(t), Engine: eng, Objects: &purgeStorage{}}).PurgeDocument(context.Background(), "t1", "kb1", "doc-1"); err != nil {
		t.Fatal(err)
	}
	want := []string{"/collections/ragflow_t1_kb1_vision/exists", "/collections/ragflow_t1_vision/exists", "/collections/ragflow_t1_kb1_vision/exists", "/collections/ragflow_t1_vision/exists"}
	if fmt.Sprint(paths) != fmt.Sprint(want) {
		t.Fatalf("vision probes %v, want %v", paths, want)
	}
}

func forkProfileDB(t *testing.T) {
	t.Helper()
	db := purgeDB(t)
	if err := db.AutoMigrate(&entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb1", Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	previous := dao.DB
	t.Cleanup(func() { dao.DB = previous })
	dao.DB = db
}

// nilStoreEngine reports a nil vision store, as an engine that is not Qdrant-backed would.
type nilStoreEngine struct{ *purgeEngine }

func (nilStoreEngine) VisionStore() *qdrant.Client { return nil }

// TestVisionAvailabilityAndDropGateOnForkProfileAndStore pins the gates of the
// toggle and dataset-delete entry points: no store or no fork profile means no
// vision call, and errors are returned, never swallowed.
func TestVisionAvailabilityAndDropGateOnForkProfileAndStore(t *testing.T) {
	forkProfileDB(t)
	ctx := context.Background()
	// An engine without a vision store has no vision points.
	if err := SetVisionDocAvailability(ctx, &purgeEngine{}, "t1", "kb1", "doc-1", 0); err != nil {
		t.Fatal(err)
	}
	if err := DropDatasetVision(ctx, nilStoreEngine{&purgeEngine{}}, "t1", "kb1"); err != nil {
		t.Fatal(err)
	}
	var calls []string
	failing := false
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls = append(calls, r.Method+" "+r.URL.Path)
		if failing {
			http.Error(w, "down", http.StatusInternalServerError)
			return
		}
		_ = json.NewEncoder(w).Encode(map[string]any{"status": "ok", "result": map[string]any{"exists": false}})
	}))
	defer server.Close()
	client, err := qdrant.NewClient(server.URL, nil)
	if err != nil {
		t.Fatal(err)
	}
	eng := visionEngine{purgeEngine: &purgeEngine{}, client: client}
	// A dataset without a fork profile never reaches Qdrant.
	if err := SetVisionDocAvailability(ctx, eng, "t1", "plain-kb", "doc-1", 1); err != nil || len(calls) != 0 {
		t.Fatalf("non-fork dataset: err %v calls %v", err, calls)
	}
	if err := DropDatasetVision(ctx, eng, "t1", "plain-kb"); err != nil || len(calls) != 0 {
		t.Fatalf("non-fork dataset drop: err %v calls %v", err, calls)
	}
	if err := SetVisionDocAvailability(ctx, eng, "t1", "kb1", "doc-1", 1); err != nil || len(calls) == 0 {
		t.Fatalf("fork dataset: err %v calls %v", err, calls)
	}
	calls = nil
	if err := DropDatasetVision(ctx, eng, "t1", "kb1"); err != nil || len(calls) == 0 {
		t.Fatalf("fork dataset drop: err %v calls %v", err, calls)
	}
	failing = true
	if err := SetVisionDocAvailability(ctx, eng, "t1", "kb1", "doc-1", 1); err == nil {
		t.Fatal("a failed vision availability update must be returned")
	}
	if err := DropDatasetVision(ctx, eng, "t1", "kb1"); err == nil {
		t.Fatal("a failed vision drop must be returned")
	}
}

// TestVisionLifecycleNeverTouchesDocumentCounts pins L16/L19: vision points do
// not change chunk_num or token_num; the purge and the toggle do not write the
// document row's counts.
func TestVisionLifecycleNeverTouchesDocumentCounts(t *testing.T) {
	db := purgeDB(t)
	if err := db.AutoMigrate(&entity.Document{}); err != nil {
		t.Fatal(err)
	}
	name := "d"
	if err := db.Create(&entity.Document{ID: "doc-1", KbID: "kb1", Name: &name, ParserConfig: entity.JSONMap{}, ChunkNum: 7, TokenNum: 99}).Error; err != nil {
		t.Fatal(err)
	}
	previous := dao.DB
	t.Cleanup(func() { dao.DB = previous })
	dao.DB = db
	var events []string
	vision := &fakeVision{events: &events, names: []string{"kb1-page-1"}}
	if err := (EnginePurger{DB: db, Engine: &purgeEngine{}, Objects: &purgeStorage{}, Vision: vision}).PurgeDocument(context.Background(), "t1", "kb1", "doc-1"); err != nil {
		t.Fatal(err)
	}
	var doc entity.Document
	if err := db.First(&doc, "id = ?", "doc-1").Error; err != nil {
		t.Fatal(err)
	}
	if doc.ChunkNum != 7 || doc.TokenNum != 99 {
		t.Fatalf("counts after a vision purge: chunk_num %d token_num %d, want 7 / 99", doc.ChunkNum, doc.TokenNum)
	}
}

// The TOC chunk is a text point of the document that copies its last chunk's
// image reference: a purge deletes it with the document's rows (the delete is
// keyed by the document alone) and removes the shared image object once.
func TestPurgeDocumentCoversTheTOCPoint(t *testing.T) {
	db := purgeDB(t)
	eng := &purgeEngine{chunks: []map[string]any{
		{"id": "c1", "img_id": "kb1-last-chunk", "available_int": 1},
		{"id": "toc", "toc_kwd": "toc", "available_int": 0, "img_id": "kb1-last-chunk"},
	}}
	store := &purgeStorage{}
	if err := (EnginePurger{DB: db, Engine: eng, Objects: store}).PurgeDocument(context.Background(), "t1", "kb1", "doc-1"); err != nil {
		t.Fatal(err)
	}
	sort.Strings(store.removed)
	if fmt.Sprint(store.removed) != fmt.Sprint([]string{"kb1/inv-only", "kb1/last-chunk"}) {
		t.Fatalf("removed = %v; want the shared image once", store.removed)
	}
	if len(eng.deleted) != 1 || len(eng.deleted[0]) != 1 || eng.deleted[0]["doc_id"] != "doc-1" {
		t.Fatalf("text delete = %v; want the document-wide condition only, with no availability or TOC clause", eng.deleted)
	}
}
