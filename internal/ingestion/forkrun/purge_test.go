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
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/engine/types"
	"ragflow/internal/entity"
	"ragflow/internal/storage"

	"github.com/alicebob/miniredis/v2"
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
// The visual-graph keys a purge takes point at a fresh miniredis.
func purgeDB(t *testing.T) *gorm.DB {
	t.Helper()
	db, _ := purgeFixture(t)
	return db
}

// purgeFixture is purgeDB with the miniredis behind the visual-graph keys.
func purgeFixture(t *testing.T) (*gorm.DB, *miniredis.Miniredis) {
	t.Helper()
	mr := withVGKvrocks(t)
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
	return db, mr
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
	db.Model(&entity.Task{}).Where("task_type <> ?", dao.VisualGraphDueTaskType).Count(&tasks)
	db.Model(&entity.ForkObjectInventory{}).Count(&inventory)
	if tasks != 1 || inventory != 1 {
		t.Fatalf("rows left: tasks %d, inventory %d; want only doc-2's", tasks, inventory)
	}
	// The purge-open row went with the ledger; the moved token stays.
	if open := purgeOpen(t, db, "doc-1"); open {
		t.Fatal("a complete purge kept its purge-open row")
	}
	if purgeToken(t, db, "kb1") == "" {
		t.Fatal("a purge left the dataset without a purge token")
	}
}

// purgeOpen reports whether docID has a purge-open row.
func purgeOpen(t *testing.T, db *gorm.DB, docID string) bool {
	t.Helper()
	var n int64
	if err := db.Model(&entity.Task{}).Where("doc_id = ? AND task_type = ?", docID, dao.VisualGraphPurgingTaskType).Count(&n).Error; err != nil {
		t.Fatal(err)
	}
	return n > 0
}

// purgeToken reads the dataset's purge token, "" without a marker.
func purgeToken(t *testing.T, db *gorm.DB, kbID string) string {
	t.Helper()
	var digests []*string
	if err := db.Model(&entity.Task{}).Where("doc_id = ? AND task_type = ?", kbID, dao.VisualGraphDueTaskType).
		Pluck("digest", &digests).Error; err != nil {
		t.Fatal(err)
	}
	if len(digests) == 0 || digests[0] == nil {
		return ""
	}
	return *digests[0]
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
	db.Model(&entity.Task{}).Where("doc_id = ? AND task_type = ''", "doc-1").Count(&tasks)
	if tasks != 1 {
		t.Fatalf("ledger rows = %d after a failed purge, want 1", tasks)
	}
	// The removal ran after the token bump: the purge-open row stays for the sweep.
	if !purgeOpen(t, db, "doc-1") {
		t.Fatal("a purge that failed after the bump lost its purge-open row")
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

// fakeVision records the order of the vision steps against the object
// removals, and the generation each document call was given.
type fakeVision struct {
	names       []string
	readErr     error
	deleteErr   error
	events      *[]string
	deletedFor  []string
	readAt      []int64
	deletedAt   []int64
	listed      []string
	listErr     error
	dropErr     map[string]error
	dropped     []string
	legacyFor   []string
	legacyErr   error
	available   []string
	availableAt []int64
}

func (v *fakeVision) VisionDocumentImageIDs(_ context.Context, tenantID, kbID string, generation int64, docID string) ([]string, error) {
	*v.events = append(*v.events, "read-images")
	v.readAt = append(v.readAt, generation)
	if v.readErr != nil {
		return nil, v.readErr
	}
	return v.names, nil
}
func (v *fakeVision) DeleteVisionDocumentPoints(_ context.Context, tenantID, kbID string, generation int64, docID string) (int, error) {
	*v.events = append(*v.events, "delete-points")
	v.deletedFor = append(v.deletedFor, tenantID+"/"+kbID+"/"+docID)
	v.deletedAt = append(v.deletedAt, generation)
	return 1, v.deleteErr
}
func (v *fakeVision) SetVisionDocAvailability(_ context.Context, tenantID, kbID string, generation int64, docID string, available int) error {
	v.available = append(v.available, fmt.Sprintf("%s/%s/%s=%d", tenantID, kbID, docID, available))
	v.availableAt = append(v.availableAt, generation)
	return nil
}
func (v *fakeVision) SetVisionChunkAvailability(context.Context, string, string, int64, []string, int) error {
	return nil
}
func (v *fakeVision) DeleteLegacyDatasetPoints(_ context.Context, tenantID, kbID string) (int, error) {
	v.legacyFor = append(v.legacyFor, tenantID+"/"+kbID)
	return 1, v.legacyErr
}
func (v *fakeVision) ListCollections(context.Context) ([]string, error) {
	return v.listed, v.listErr
}
func (v *fakeVision) DropVisionCollection(_ context.Context, tenantID, kbID string, generation int64) error {
	name, err := qdrant.VisionName(tenantID, kbID, generation)
	if err != nil {
		return err
	}
	v.dropped = append(v.dropped, name)
	return v.dropErr[name]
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
	seedVisionKB(t, db, 0)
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
// steps: a failed image read (before the token bump) changes nothing, a failed
// point delete after the text delete keeps the ledger and the purge-open row
// so the purge is retried (P23); neither is reported as purged.
func TestPurgeDocumentVisionFailuresKeepTheLedger(t *testing.T) {
	for name, tc := range map[string]struct {
		vision      func(*[]string) *fakeVision
		wantRemoved int
		wantText    int
		wantOpen    bool
	}{
		"image read fails": {func(e *[]string) *fakeVision { return &fakeVision{events: e, readErr: errors.New("qdrant down")} }, 0, 0, false},
		"point delete fails": {func(e *[]string) *fakeVision {
			return &fakeVision{events: e, names: []string{"kb1-page-1"}, deleteErr: errors.New("points remain")}
		}, 2, 1, true},
	} {
		t.Run(name, func(t *testing.T) {
			db := purgeDB(t)
			seedVisionKB(t, db, 0)
			var events []string
			store := &purgeStorage{}
			eng := &purgeEngine{}
			err := (EnginePurger{DB: db, Engine: eng, Objects: store, Vision: tc.vision(&events)}).PurgeDocument(context.Background(), "t1", "kb1", "doc-1")
			if err == nil {
				t.Fatal("a failed vision step must fail the purge")
			}
			if len(store.removed) != tc.wantRemoved || len(eng.deleted) != tc.wantText {
				t.Fatalf("removed %v, text deletes %v; want %d objects, %d text deletes", store.removed, eng.deleted, tc.wantRemoved, tc.wantText)
			}
			var tasks, inventory int64
			db.Model(&entity.Task{}).Where("doc_id = ? AND task_type = ''", "doc-1").Count(&tasks)
			db.Model(&entity.ForkObjectInventory{}).Where("doc_id = ?", "doc-1").Count(&inventory)
			if tasks != 1 || inventory != 1 {
				t.Fatalf("ledger rows %d / inventory %d after a failed purge, want both kept", tasks, inventory)
			}
			if open := purgeOpen(t, db, "doc-1"); open != tc.wantOpen {
				t.Fatalf("purge-open row = %v, want %v", open, tc.wantOpen)
			}
			if moved := purgeToken(t, db, "kb1") != ""; moved != tc.wantOpen {
				t.Fatalf("token moved = %v, want %v (a read failure comes before the bump)", moved, tc.wantOpen)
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
	db := purgeDB(t)
	seedVisionKB(t, db, 0)
	if err := (EnginePurger{DB: db, Engine: eng, Objects: &purgeStorage{}}).PurgeDocument(context.Background(), "t1", "kb1", "doc-1"); err != nil {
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
	seedVisionKB(t, db, 0)
	previous := dao.DB
	t.Cleanup(func() { dao.DB = previous })
	dao.DB = db
}

// nilStoreEngine reports a nil vision store, as an engine that is not Qdrant-backed would.
type nilStoreEngine struct{ *purgeEngine }

func (nilStoreEngine) VisionStore() *qdrant.Client { return nil }

// TestVisionAvailabilityAndDropGateOnForkProfileAndStore pins the gates of the
// toggle and the dataset delete's legacy points delete: no store or no fork
// profile means no vision call, and errors are returned, never swallowed.
func TestVisionAvailabilityAndDropGateOnForkProfileAndStore(t *testing.T) {
	forkProfileDB(t)
	ctx := context.Background()
	// An engine without a vision store has no vision points.
	if err := SetVisionDocAvailability(ctx, &purgeEngine{}, "t1", "kb1", "doc-1", 0); err != nil {
		t.Fatal(err)
	}
	if err := DeleteDatasetLegacyVision(ctx, nilStoreEngine{&purgeEngine{}}, "t1", "kb1"); err != nil {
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
	if err := DeleteDatasetLegacyVision(ctx, eng, "t1", "plain-kb"); err != nil || len(calls) != 0 {
		t.Fatalf("non-fork dataset drop: err %v calls %v", err, calls)
	}
	if err := SetVisionDocAvailability(ctx, eng, "t1", "kb1", "doc-1", 1); err != nil || len(calls) == 0 {
		t.Fatalf("fork dataset: err %v calls %v", err, calls)
	}
	calls = nil
	if err := DeleteDatasetLegacyVision(ctx, eng, "t1", "kb1"); err != nil || len(calls) == 0 {
		t.Fatalf("fork dataset drop: err %v calls %v", err, calls)
	}
	failing = true
	if err := SetVisionDocAvailability(ctx, eng, "t1", "kb1", "doc-1", 1); err == nil {
		t.Fatal("a failed vision availability update must be returned")
	}
	if err := DeleteDatasetLegacyVision(ctx, eng, "t1", "kb1"); err == nil {
		t.Fatal("a failed vision drop must be returned")
	}
}

// TestVisionLifecycleNeverTouchesDocumentCounts pins L16/L19: vision points do
// not change chunk_num or token_num; the purge and the toggle do not write the
// document row's counts.
func TestVisionLifecycleNeverTouchesDocumentCounts(t *testing.T) {
	db := purgeDB(t)
	seedVisionKB(t, db, 0)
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

// vgLog is an event log shared by the fakes of one purge test.
type vgLog struct {
	mu     sync.Mutex
	events []string
}

func (l *vgLog) add(event string) {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.events = append(l.events, event)
}

func (l *vgLog) list() []string {
	l.mu.Lock()
	defer l.mu.Unlock()
	return append([]string(nil), l.events...)
}

// committedBump reports, at call time, whether docID's purge-open row and its
// dataset's purge token are committed (read on the test's own connection).
func committedBump(db *gorm.DB, kbID, docID string) string {
	var open, marker int64
	db.Model(&entity.Task{}).Where("doc_id = ? AND task_type = ?", docID, dao.VisualGraphPurgingTaskType).Count(&open)
	db.Model(&entity.Task{}).Where("doc_id = ? AND task_type = ? AND digest IS NOT NULL", kbID, dao.VisualGraphDueTaskType).Count(&marker)
	return fmt.Sprintf("committed=%v", open > 0 && marker > 0)
}

// sharedRows is the derived-row owner store of the tenant collection: row id
// to owner list, detached by a read-modify-write as the Qdrant detach does.
type sharedRows struct {
	mu   sync.Mutex
	rows map[string][]string
	// readers counts detaches that have read; a reader waits for a second one
	// (or a short bound), the scripted interleaving of two unserialised
	// detaches.
	readers atomic.Int32
}

func (s *sharedRows) detach(docID string) {
	s.mu.Lock()
	snapshot := map[string][]string{}
	for id, owners := range s.rows {
		snapshot[id] = append([]string(nil), owners...)
	}
	s.mu.Unlock()
	s.readers.Add(1)
	for deadline := time.Now().Add(300 * time.Millisecond); s.readers.Load() < 2 && time.Now().Before(deadline); {
		time.Sleep(5 * time.Millisecond)
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	for id, owners := range snapshot {
		var remaining []string
		owned := false
		for _, owner := range owners {
			if owner == docID {
				owned = true
				continue
			}
			remaining = append(remaining, owner)
		}
		switch {
		case !owned:
		case len(remaining) == 0:
			delete(s.rows, id)
		default:
			s.rows[id] = remaining
		}
	}
}

// vgEngine is a text engine with derived rows: it answers every document,
// logs each change with whether the token bump was committed by then, and
// detaches owners from rows.
type vgEngine struct {
	engine.DocEngine
	db        *gorm.DB
	log       *vgLog
	rows      *sharedRows
	noText    bool
	detachErr error
}

func (e *vgEngine) ChunkStoreExists(context.Context, string, string) (bool, error) {
	return !e.noText, nil
}
func (e *vgEngine) MetadataStoreExists(context.Context, string) (bool, error) { return true, nil }
func (e *vgEngine) Search(context.Context, *types.SearchRequest) (*types.SearchResult, error) {
	return &types.SearchResult{}, nil
}
func (e *vgEngine) DeleteChunks(_ context.Context, condition map[string]any, _, kbID string) (int64, error) {
	e.log.add("delete-text " + committedBump(e.db, kbID, fmt.Sprint(condition["doc_id"])))
	return 1, nil
}
func (e *vgEngine) DeleteMetadata(_ context.Context, condition map[string]any, _ string) (int64, error) {
	e.log.add("delete-metadata " + fmt.Sprint(condition["id"]))
	return 1, nil
}
func (e *vgEngine) DetachDocumentOwner(ctx context.Context, index, kbID, docID string) error {
	if ctx.Err() != nil {
		return ctx.Err()
	}
	e.log.add("detach " + docID)
	if e.detachErr != nil {
		return e.detachErr
	}
	if e.rows != nil {
		e.rows.detach(docID)
	}
	return nil
}

// vgVision is a vision store whose point delete logs the committed state.
type vgVision struct {
	fakeVision
	db  *gorm.DB
	log *vgLog
}

func (v *vgVision) DeleteVisionDocumentPoints(_ context.Context, _, kbID string, _ int64, docID string) (int, error) {
	v.log.add("delete-points " + committedBump(v.db, kbID, docID))
	return 1, v.deleteErr
}

// vgStorage logs each object removal with the committed state of docID's bump.
type vgStorage struct {
	purgeStorage
	db         *gorm.DB
	log        *vgLog
	docID      string
	onRemove   func()
	removedNum atomic.Int32
}

func (s *vgStorage) Remove(ctx context.Context, bucket, key string, more ...string) error {
	if s.removedNum.Add(1) == 1 {
		s.log.add("remove " + committedBump(s.db, "kb1", s.docID))
		if s.onRemove != nil {
			s.onRemove()
		}
	}
	return nil
}

// recordingLock logs a lock's acquire and release, with the committed state
// at release.
type recordingLock struct {
	Lock
	name, docID string
	db          *gorm.DB
	log         *vgLog
}

func (l recordingLock) AcquireWithin(ctx context.Context) (bool, error) {
	ok, err := l.Lock.AcquireWithin(ctx)
	l.log.add(fmt.Sprintf("%s-acquire %v", l.name, ok))
	return ok, err
}
func (l recordingLock) Release(ctx context.Context) bool {
	l.log.add(l.name + "-release " + committedBump(l.db, "kb1", l.docID))
	return l.Lock.Release(ctx)
}

// recordVG wraps the purge's visual-graph keys (the real miniredis-backed
// ones) so their use lands in log.
func recordVG(t *testing.T, db *gorm.DB, log *vgLog) {
	t.Helper()
	raise, lower, fence, detach := RaiseBumpPending, LowerBumpPending, VGFenceLocks, VGDetachLocks
	t.Cleanup(func() { RaiseBumpPending, LowerBumpPending, VGFenceLocks, VGDetachLocks = raise, lower, fence, detach })
	docOf := func(owner string) string { return strings.Split(owner, ":")[1] }
	RaiseBumpPending = func(ctx context.Context, kbID string) error { log.add("raise"); return raise(ctx, kbID) }
	LowerBumpPending = func(ctx context.Context, kbID string) error { log.add("lower"); return lower(ctx, kbID) }
	VGFenceLocks = func(kbID, owner string) (Lock, error) {
		lock, err := fence(kbID, owner)
		return recordingLock{Lock: lock, name: "fence", docID: docOf(owner), db: db, log: log}, err
	}
	VGDetachLocks = func(kbID, owner string) (Lock, error) {
		lock, err := detach(kbID, owner)
		return recordingLock{Lock: lock, name: "detach", docID: docOf(owner), db: db, log: log}, err
	}
}

// TestPurgeBumpCommitsBeforeTheFirstChange pins §10.1 rows 1, 4 and 6 and
// R3-6: bump-pending is raised before the fence wait; the token bump and the
// purge-open row are committed before the fence is released and before the
// first object removal and the first engine delete; bump-pending is taken
// back right after; the detach runs under its mutex after the vision delete
// and before metadata; success deletes the purge-open row with the ledger and
// keeps the moved token.
func TestPurgeBumpCommitsBeforeTheFirstChange(t *testing.T) {
	db := purgeDB(t)
	seedVisionKB(t, db, 0)
	log := &vgLog{}
	recordVG(t, db, log)
	eng := &vgEngine{db: db, log: log}
	vision := &vgVision{fakeVision: fakeVision{events: &[]string{}, names: []string{"kb1-page-1"}}, db: db, log: log}
	store := &vgStorage{db: db, log: log, docID: "doc-1"}
	if err := (EnginePurger{DB: db, Engine: eng, Objects: store, Vision: vision}).PurgeDocument(context.Background(), "t1", "kb1", "doc-1"); err != nil {
		t.Fatal(err)
	}
	want := []string{
		"raise", "fence-acquire true", "fence-release committed=true", "lower",
		"remove committed=true", "delete-text committed=true", "delete-points committed=true",
		"detach-acquire true", "detach doc-1", "detach-release committed=true", "delete-metadata doc-1",
	}
	if got := log.list(); fmt.Sprint(got) != fmt.Sprint(want) {
		t.Fatalf("purge steps\n got %v\nwant %v", got, want)
	}
	if purgeOpen(t, db, "doc-1") || purgeToken(t, db, "kb1") == "" {
		t.Fatalf("after success: purge-open %v, token %q; want the row gone and the token kept", purgeOpen(t, db, "doc-1"), purgeToken(t, db, "kb1"))
	}
	if got, err := BumpPending(context.Background(), "kb1"); err != nil || got {
		t.Fatalf("bump-pending after the purge = %v, %v; want none", got, err)
	}
}

// TestPurgeFenceFailureChangesNothing pins P23's first cell and P25d's timeout
// cell (§10.1 rows 1 and 6): every failure up to the bump commit returns
// before any change (objects, engine rows, ledger, token, purge-open row),
// takes back its bump-pending exactly once and leaves the fence to its holder.
func TestPurgeFenceFailureChangesNothing(t *testing.T) {
	for name, tc := range map[string]struct {
		setup     func(t *testing.T, db *gorm.DB, mr *miniredis.Miniredis) context.Context
		wantLower int
		wantErr   error
	}{
		"fence wait times out": {func(t *testing.T, db *gorm.DB, mr *miniredis.Miniredis) context.Context {
			holdFence(t, mr, "build")
			shortFenceWait(t)
			return context.Background()
		}, 1, nil},
		"caller deadline ends the fence wait": {func(t *testing.T, db *gorm.DB, mr *miniredis.Miniredis) context.Context {
			holdFence(t, mr, "build")
			ctx, cancel := context.WithTimeout(context.Background(), 300*time.Millisecond)
			t.Cleanup(cancel)
			return ctx
		}, 1, nil},
		"fence lock unavailable": {func(t *testing.T, db *gorm.DB, mr *miniredis.Miniredis) context.Context {
			VGFenceLocks = func(string, string) (Lock, error) { return nil, errors.New("kvrocks down") }
			return context.Background()
		}, 1, nil},
		"bump-pending raise fails": {func(t *testing.T, db *gorm.DB, mr *miniredis.Miniredis) context.Context {
			RaiseBumpPending = func(context.Context, string) error { return errors.New("kvrocks down") }
			return context.Background()
		}, 0, nil},
		"bump transaction fails": {func(t *testing.T, db *gorm.DB, mr *miniredis.Miniredis) context.Context {
			// The purge-open insert fails after the marker upsert: the whole
			// transaction rolls back.
			if err := db.Callback().Create().Before("gorm:create").Register("fail_purge_open", func(tx *gorm.DB) {
				if row, ok := tx.Statement.Dest.(*entity.Task); ok && row.TaskType == dao.VisualGraphPurgingTaskType {
					_ = tx.AddError(errors.New("insert refused"))
				}
			}); err != nil {
				t.Fatal(err)
			}
			return context.Background()
		}, 1, nil},
		"bump transaction blocks past its bound": {func(t *testing.T, db *gorm.DB, mr *miniredis.Miniredis) context.Context {
			// Review r1 A-F2: the transaction held under the fence (whose TTL
			// is not renewed) is cancelled at VGFencedTxTimeout, also when the
			// caller's context has no deadline.
			shortFencedTx(t)
			keepMemoryDB(t, db)
			blockMarkerUpsert(t, db)
			return context.Background()
		}, 1, context.DeadlineExceeded},
	} {
		t.Run(name, func(t *testing.T) {
			db, mr := purgeFixture(t)
			seedVisionKB(t, db, 0)
			raise, lower, fence := RaiseBumpPending, LowerBumpPending, VGFenceLocks
			t.Cleanup(func() { RaiseBumpPending, LowerBumpPending, VGFenceLocks = raise, lower, fence })
			ctx := tc.setup(t, db, mr)
			var lowers atomic.Int32
			lowerInner := LowerBumpPending
			LowerBumpPending = func(ctx context.Context, kbID string) error { lowers.Add(1); return lowerInner(ctx, kbID) }
			before := taskRows(t, db)
			eng := &vgEngine{db: db, log: &vgLog{}}
			store := &purgeStorage{}
			vision := &fakeVision{events: &[]string{}, names: []string{"kb1-page-1"}}
			start := time.Now()
			err := (EnginePurger{DB: db, Engine: eng, Objects: store, Vision: vision}).PurgeDocument(ctx, "t1", "kb1", "doc-1")
			if err == nil {
				t.Fatal("a failed fence step must fail the purge")
			}
			if tc.wantErr != nil && !errors.Is(err, tc.wantErr) {
				t.Fatalf("error %v, want %v", err, tc.wantErr)
			}
			if waited := time.Since(start); waited > 5*time.Second {
				t.Fatalf("the purge waited %v", waited)
			}
			after := taskRows(t, db)
			var inventory int64
			db.Model(&entity.ForkObjectInventory{}).Count(&inventory)
			if len(store.removed) != 0 || len(eng.log.list()) != 0 || len(vision.deletedFor) != 0 ||
				before != after || inventory != 2 {
				t.Fatalf("changes after a fence failure: removed %v, engine %v, vision %v, tasks %s -> %s, inventory %d",
					store.removed, eng.log.list(), vision.deletedFor, before, after, inventory)
			}
			if int(lowers.Load()) != tc.wantLower {
				t.Fatalf("bump-pending taken back %d times, want %d", lowers.Load(), tc.wantLower)
			}
			if mr.Exists("forkvg_bump_pending_kb1") {
				v, _ := mr.Get("forkvg_bump_pending_kb1")
				t.Fatalf("bump-pending left at %q", v)
			}
			if mr.Exists("forkvg_fence_kb1") {
				if holder, _ := mr.Get("forkvg_fence_kb1"); holder != "build" {
					t.Fatalf("fence holder = %q after the failure", holder)
				}
			}
		})
	}
}

// shortFencedTx shortens VGFencedTxTimeout for one test.
func shortFencedTx(t *testing.T) {
	t.Helper()
	previous := VGFencedTxTimeout
	t.Cleanup(func() { VGFencedTxTimeout = previous })
	VGFencedTxTimeout = 300 * time.Millisecond
}

// keepMemoryDB holds one more connection to db's shared-cache in-memory
// database for the test: database/sql discards the connection of a
// transaction whose context ended, and the in-memory database lives only
// while a connection is open.
func keepMemoryDB(t *testing.T, db *gorm.DB) {
	t.Helper()
	sqlDB, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	stats := sqlDB.Stats()
	if stats.MaxOpenConnections > 0 {
		sqlDB.SetMaxOpenConns(stats.MaxOpenConnections + 1)
	}
	conn, err := sqlDB.Conn(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = conn.Close() })
}

// blockMarkerUpsert makes the visual-graph marker upsert wait until its
// statement's context ends (at most 3 s), then fail with the context's error.
func blockMarkerUpsert(t *testing.T, db *gorm.DB) {
	t.Helper()
	if err := db.Callback().Create().Before("gorm:create").Register("block_marker", func(tx *gorm.DB) {
		if rows, ok := tx.Statement.Dest.(*[]entity.Task); !ok || len(*rows) == 0 || (*rows)[0].TaskType != dao.VisualGraphDueTaskType {
			return
		}
		select {
		case <-tx.Statement.Context.Done():
			_ = tx.AddError(tx.Statement.Context.Err())
		case <-time.After(3 * time.Second):
			_ = tx.AddError(errors.New("the fenced transaction was not cancelled"))
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Callback().Create().Remove("block_marker") })
}

// TestVGFencedTransactionFitsTheFenceAndThePendingCount pins review r1
// A-F2/A-F3: a fenced transaction ends before the fence lock's TTL, and a
// purge's fence wait plus its transaction end before its bump-pending count
// lapses, so the count cannot expire under a live purge.
func TestVGFencedTransactionFitsTheFenceAndThePendingCount(t *testing.T) {
	if VGFencedTxTimeout != 30*time.Second {
		t.Fatalf("VGFencedTxTimeout = %v, want 30s", VGFencedTxTimeout)
	}
	if VGFencedTxTimeout >= vgFenceTTL {
		t.Fatalf("fenced transaction %v >= fence TTL %v", VGFencedTxTimeout, vgFenceTTL)
	}
	if vgFenceWait+VGFencedTxTimeout >= vgBumpPendingTTL {
		t.Fatalf("fence wait %v + transaction %v >= bump-pending TTL %v", vgFenceWait, VGFencedTxTimeout, vgBumpPendingTTL)
	}
}

func holdFence(t *testing.T, mr *miniredis.Miniredis, holder string) {
	t.Helper()
	if err := mr.Set("forkvg_fence_kb1", holder); err != nil {
		t.Fatal(err)
	}
}

func shortFenceWait(t *testing.T) {
	t.Helper()
	previous := vgFenceWait
	t.Cleanup(func() { vgFenceWait = previous })
	vgFenceWait = 300 * time.Millisecond
}

// taskRows renders every task row's identity and ledger columns.
func taskRows(t *testing.T, db *gorm.DB) string {
	t.Helper()
	var rows []entity.Task
	if err := db.Order("id").Find(&rows).Error; err != nil {
		t.Fatal(err)
	}
	var out []string
	for _, row := range rows {
		out = append(out, fmt.Sprintf("%s/%s/%s/%s/%s", row.ID, row.DocID, row.TaskType, stringOrEmpty(row.Digest), stringOrEmpty(row.ChunkIDs)))
	}
	return fmt.Sprint(out)
}

func stringOrEmpty(p *string) string {
	if p == nil {
		return ""
	}
	return *p
}

// concurrentPurgeDB is purgeFixture with one connection, so two purges'
// transactions queue instead of meeting SQLite's shared-cache table lock.
func concurrentPurgeDB(t *testing.T) (*gorm.DB, *miniredis.Miniredis) {
	t.Helper()
	db, mr := purgeFixture(t)
	sqlDB, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	sqlDB.SetMaxOpenConns(1)
	return db, mr
}

// TestConcurrentPurgesDetachASharedRow pins P2b / P25b (§10 (2)): purges of
// doc-1 and doc-2 run concurrently on a dataset where a derived row is owned
// by both; the detach read-modify-writes are interleaved by the script unless
// the detach mutex serialises them. The shared row ends deleted and neither
// owner comes back; each document's own row is gone.
func TestConcurrentPurgesDetachASharedRow(t *testing.T) {
	db, _ := concurrentPurgeDB(t)
	rows := &sharedRows{rows: map[string][]string{"vg-shared": {"doc-1", "doc-2"}, "vg-1": {"doc-1"}, "vg-2": {"doc-2"}, "vg-3": {"doc-3"}}}
	eng := &vgEngine{db: db, log: &vgLog{}, rows: rows}
	var wg sync.WaitGroup
	errs := make([]error, 2)
	for i, docID := range []string{"doc-1", "doc-2"} {
		wg.Add(1)
		go func() {
			defer wg.Done()
			errs[i] = (EnginePurger{DB: db, Engine: eng, Objects: &purgeStorage{}}).PurgeDocument(context.Background(), "t1", "kb1", docID)
		}()
	}
	wg.Wait()
	if errs[0] != nil || errs[1] != nil {
		t.Fatalf("purges: %v, %v", errs[0], errs[1])
	}
	rows.mu.Lock()
	defer rows.mu.Unlock()
	if fmt.Sprint(rows.rows) != "map[vg-3:[doc-3]]" {
		t.Fatalf("derived rows after both purges = %v; want only doc-3's row (the shared row lost both owners)", rows.rows)
	}
}

// TestDetachMutexTimeoutFailsThePurge pins P25c's purge half (§10.1 row 2):
// the detach mutex held past the wait, with a caller deadline and with a
// deadline-free context, fails the purge after its deletes began; the
// purge-open row and the ledger stay for the sweep, metadata is untouched and
// the holder keeps the mutex.
func TestDetachMutexTimeoutFailsThePurge(t *testing.T) {
	for name, deadline := range map[string]bool{"caller deadline": true, "no caller deadline": false} {
		t.Run(name, func(t *testing.T) {
			db, mr := purgeFixture(t)
			if err := mr.Set("forkvg_detach_kb1", "other-purge"); err != nil {
				t.Fatal(err)
			}
			ctx := context.Background()
			if deadline {
				var cancel context.CancelFunc
				ctx, cancel = context.WithTimeout(ctx, 500*time.Millisecond)
				defer cancel()
			} else {
				previous := vgDetachWait
				t.Cleanup(func() { vgDetachWait = previous })
				vgDetachWait = 300 * time.Millisecond
			}
			eng := &vgEngine{db: db, log: &vgLog{}}
			start := time.Now()
			err := (EnginePurger{DB: db, Engine: eng, Objects: &purgeStorage{}}).PurgeDocument(ctx, "t1", "kb1", "doc-1")
			if err == nil {
				t.Fatal("a detach-mutex timeout must fail the purge")
			}
			if waited := time.Since(start); waited > 5*time.Second {
				t.Fatalf("the detach wait took %v", waited)
			}
			events := eng.log.list()
			if fmt.Sprint(events) != "[delete-text committed=true]" {
				t.Fatalf("engine steps %v; want the text delete and no detach or metadata delete", events)
			}
			var ledger int64
			db.Model(&entity.Task{}).Where("doc_id = ? AND task_type = ''", "doc-1").Count(&ledger)
			if !purgeOpen(t, db, "doc-1") || ledger != 1 {
				t.Fatalf("purge-open %v, ledger %d; want both kept for the sweep", purgeOpen(t, db, "doc-1"), ledger)
			}
			if holder, _ := mr.Get("forkvg_detach_kb1"); holder != "other-purge" {
				t.Fatalf("detach mutex holder = %q", holder)
			}
		})
	}
}

// gatedFence delays the fence acquisition of one document's purge until gate
// closes; every other purge takes the real lock at once.
func gatedFence(t *testing.T, docID string, gate <-chan struct{}) {
	t.Helper()
	previous := VGFenceLocks
	t.Cleanup(func() { VGFenceLocks = previous })
	VGFenceLocks = func(kbID, owner string) (Lock, error) {
		lock, err := previous(kbID, owner)
		if err != nil || !strings.Contains(owner, ":"+docID+":") {
			return lock, err
		}
		return gatedLock{Lock: lock, gate: gate}, nil
	}
}

type gatedLock struct {
	Lock
	gate <-chan struct{}
}

func (l gatedLock) AcquireWithin(ctx context.Context) (bool, error) {
	select {
	case <-l.gate:
	case <-ctx.Done():
		return false, ctx.Err()
	}
	return l.Lock.AcquireWithin(ctx)
}

// waitFor polls cond for at most 3 s.
func waitFor(t *testing.T, what string, cond func() bool) {
	t.Helper()
	for deadline := time.Now().Add(3 * time.Second); !cond(); {
		if time.Now().After(deadline) {
			t.Fatalf("timed out waiting for %s", what)
		}
		time.Sleep(10 * time.Millisecond)
	}
}

// TestBumpPendingCoversEveryWaitingPurge pins P25d's purge half (§10.1 row 1):
// bump-pending is raised before the fence wait, two purges waiting on a fence
// a build mutation holds count 2, the first purge's commit takes back only its
// own count, so bump-pending stays above 0 until the second purge has bumped
// too; then it is gone.
func TestBumpPendingCoversEveryWaitingPurge(t *testing.T) {
	db, mr := concurrentPurgeDB(t)
	holdFence(t, mr, "build-mutation")
	gate := make(chan struct{})
	gatedFence(t, "doc-2", gate)
	pending := func() string { v, _ := mr.Get("forkvg_bump_pending_kb1"); return v }
	var seenAtFirstRemove atomic.Value
	done := make([]chan error, 2)
	for i, docID := range []string{"doc-1", "doc-2"} {
		done[i] = make(chan error, 1)
		store := &vgStorage{db: db, log: &vgLog{}, docID: docID}
		if docID == "doc-1" {
			store.onRemove = func() { seenAtFirstRemove.Store(pending()) }
		}
		go func() {
			done[i] <- (EnginePurger{DB: db, Engine: &vgEngine{db: db, log: &vgLog{}}, Objects: store}).PurgeDocument(context.Background(), "t1", "kb1", docID)
		}()
	}
	waitFor(t, "both purges to count themselves pending", func() bool { return pending() == "2" })
	if purgeOpen(t, db, "doc-1") || purgeOpen(t, db, "doc-2") {
		t.Fatal("a purge bumped while the build mutation held the fence")
	}
	mr.Del("forkvg_fence_kb1")
	if err := <-done[0]; err != nil {
		t.Fatal(err)
	}
	if got := seenAtFirstRemove.Load(); got != "1" || pending() != "1" {
		t.Fatalf("bump-pending after the first purge's commit = %v, now %q; want 1 while doc-2 still waits", got, pending())
	}
	close(gate)
	if err := <-done[1]; err != nil {
		t.Fatal(err)
	}
	if mr.Exists("forkvg_bump_pending_kb1") || mr.Exists("forkvg_fence_kb1") {
		t.Fatalf("after both purges: bump-pending %q, fence exists %v", pending(), mr.Exists("forkvg_fence_kb1"))
	}
}

// TestPurgeFenceOfADeadHolderLapses pins P25d's dead-holder cell: a fence left
// by a dead build mutation blocks the purge until its 2 min TTL lapses; then
// the purge bumps and completes.
func TestPurgeFenceOfADeadHolderLapses(t *testing.T) {
	db, mr := purgeFixture(t)
	holdFence(t, mr, "dead-mutation")
	mr.SetTTL("forkvg_fence_kb1", 2*time.Minute)
	done := make(chan error, 1)
	store := &purgeStorage{}
	go func() {
		done <- (EnginePurger{DB: db, Engine: &purgeEngine{}, Objects: store}).PurgeDocument(context.Background(), "t1", "kb1", "doc-1")
	}()
	select {
	case err := <-done:
		t.Fatalf("the purge passed a held fence: %v", err)
	case <-time.After(400 * time.Millisecond):
	}
	if purgeOpen(t, db, "doc-1") {
		t.Fatal("bumped under another holder's fence")
	}
	mr.FastForward(2*time.Minute + time.Second)
	select {
	case err := <-done:
		if err != nil {
			t.Fatal(err)
		}
	case <-time.After(3 * time.Second):
		t.Fatal("the purge did not proceed after the dead holder's TTL")
	}
	if purgeToken(t, db, "kb1") == "" || purgeOpen(t, db, "doc-1") {
		t.Fatal("the purge after the TTL did not bump and complete")
	}
}

// TestPurgeMovesTheTokenWithTheVisualGraphOff pins P12: the purge never reads
// the dataset's visual-graph setting, so a dataset with it off gets a new
// token on every purge (a later enable cannot publish across it).
func TestPurgeMovesTheTokenWithTheVisualGraphOff(t *testing.T) {
	db := purgeDB(t)
	if err := db.AutoMigrate(&entity.Knowledgebase{}); err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.Knowledgebase{ID: "kb1", TenantID: "t1", Name: "kb", EmbdID: "e",
		ParserConfig: entity.JSONMap{"visual_graph_enabled": false}}).Error; err != nil {
		t.Fatal(err)
	}
	var tokens []string
	for range 2 {
		if err := (EnginePurger{DB: db, Engine: &purgeEngine{}, Objects: &purgeStorage{}}).PurgeDocument(context.Background(), "t1", "kb1", "doc-1"); err != nil {
			t.Fatal(err)
		}
		tokens = append(tokens, purgeToken(t, db, "kb1"))
	}
	if tokens[0] == "" || tokens[0] == tokens[1] {
		t.Fatalf("tokens %q; want a new one on each purge", tokens)
	}
}

// TestPurgeLowerFailureAfterTheCommitKeepsThePurgeOpen pins the take-back
// after the commit: a failed decrement fails the purge before its deletes, with
// the purge-open row kept, so the sweep re-runs it.
func TestPurgeLowerFailureAfterTheCommitKeepsThePurgeOpen(t *testing.T) {
	db := purgeDB(t)
	previous := LowerBumpPending
	t.Cleanup(func() { LowerBumpPending = previous })
	LowerBumpPending = func(context.Context, string) error { return errors.New("kvrocks down") }
	store := &purgeStorage{}
	eng := &purgeEngine{}
	if err := (EnginePurger{DB: db, Engine: eng, Objects: store}).PurgeDocument(context.Background(), "t1", "kb1", "doc-1"); err == nil {
		t.Fatal("a failed bump-pending decrement must fail the purge")
	}
	if !purgeOpen(t, db, "doc-1") || len(store.removed) != 0 || len(eng.deleted) != 0 {
		t.Fatalf("purge-open %v, removed %v, deleted %v; want the row kept and no delete", purgeOpen(t, db, "doc-1"), store.removed, eng.deleted)
	}
}

// TestPurgeDetachNeedsDerivedRows pins the detach gate: an engine without
// DetachDocumentOwner, or a tenant text collection that does not exist, holds
// no derived rows; the purge takes no detach mutex and detaches nothing.
func TestPurgeDetachNeedsDerivedRows(t *testing.T) {
	for name, eng := range map[string]func(*gorm.DB, *vgLog) engine.DocEngine{
		"engine without owner rows": func(*gorm.DB, *vgLog) engine.DocEngine { return &purgeEngine{} },
		"no text collection": func(db *gorm.DB, log *vgLog) engine.DocEngine {
			return &vgEngine{db: db, log: log, noText: true}
		},
	} {
		t.Run(name, func(t *testing.T) {
			db, mr := purgeFixture(t)
			// A held mutex would fail a purge that took it.
			if err := mr.Set("forkvg_detach_kb1", "other-purge"); err != nil {
				t.Fatal(err)
			}
			previous := vgDetachWait
			t.Cleanup(func() { vgDetachWait = previous })
			vgDetachWait = 300 * time.Millisecond
			log := &vgLog{}
			if err := (EnginePurger{DB: db, Engine: eng(db, log), Objects: &purgeStorage{}}).PurgeDocument(context.Background(), "t1", "kb1", "doc-1"); err != nil {
				t.Fatal(err)
			}
			for _, event := range log.list() {
				if strings.HasPrefix(event, "detach") {
					t.Fatalf("detached without derived rows: %v", log.list())
				}
			}
		})
	}
}
