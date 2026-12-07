package labdata

import (
	"bufio"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"reflect"
	"sort"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

func ledgerLines(t *testing.T, path string) int {
	t.Helper()
	f, err := os.Open(path)
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	n := 0
	for s := bufio.NewScanner(f); s.Scan(); {
		n++
	}
	return n
}

// countSyncs replaces the ledger's file sync with a counter (before any
// Record) and returns the counter.
func countSyncs(l *Ledger, fail error) *atomic.Int32 {
	var n atomic.Int32
	l.syncFile = func() error {
		n.Add(1)
		return fail
	}
	return &n
}

// Every entry is in the file when Record returns; the file is synced once
// per syncEvery entries, on Sync and on Close, not per entry.
func TestLedgerBatchesSyncs(t *testing.T) {
	path := filepath.Join(fastTempDir(t), "minio.jsonl")
	l, err := OpenLedger(path)
	if err != nil {
		t.Fatal(err)
	}
	if l.syncEvery != ledgerSyncEvery || l.syncAfter != ledgerSyncAfter {
		t.Fatalf("OpenLedger batches %d / %v", l.syncEvery, l.syncAfter)
	}
	l.syncAfter = time.Hour
	syncs := countSyncs(l, nil)
	for i := range 600 {
		if err := l.Record(Entry{Client: "minio", Op: "HEAD", Target: fmt.Sprintf("/ragflow/kb/%d", i)}); err != nil {
			t.Fatal(err)
		}
		if i < 3 && ledgerLines(t, path) != i+1 {
			t.Fatalf("entry %d is not in the file when Record returns", i+1)
		}
	}
	if got := syncs.Load(); got != 2 {
		t.Fatalf("600 entries, %d syncs; want 2 (every %d)", got, ledgerSyncEvery)
	}
	if err := l.Sync(); err != nil || syncs.Load() != 3 {
		t.Fatalf("Sync: %v, %d syncs", err, syncs.Load())
	}
	if err := l.Sync(); err != nil || syncs.Load() != 3 {
		t.Fatalf("Sync with nothing unsynced: %v, %d syncs", err, syncs.Load())
	}
	if err := l.Record(Entry{Client: "minio", Op: "GET", Target: "/ragflow/kb/last"}); err != nil {
		t.Fatal(err)
	}
	if err := l.Close(); err != nil || syncs.Load() != 4 {
		t.Fatalf("Close: %v, %d syncs; the last entry was not synced", err, syncs.Load())
	}
	if n, err := CheckLedgerFile(path); err != nil || n != 601 {
		t.Fatalf("ledger %d %v", n, err)
	}
}

// An unsynced entry is synced within syncAfter even when no other entry
// follows.
func TestLedgerSyncsWithinTheInterval(t *testing.T) {
	l, err := OpenLedger(filepath.Join(fastTempDir(t), "mysql.jsonl"))
	if err != nil {
		t.Fatal(err)
	}
	l.syncAfter = 20 * time.Millisecond
	syncs := countSyncs(l, nil)
	if err := l.Record(Entry{Client: "mysql", Op: "session", Target: readOnlySession}); err != nil {
		t.Fatal(err)
	}
	deadline := time.Now().Add(5 * time.Second)
	for syncs.Load() == 0 && time.Now().Before(deadline) {
		time.Sleep(5 * time.Millisecond)
	}
	if syncs.Load() != 1 {
		t.Fatalf("one entry, %d syncs after the interval", syncs.Load())
	}
	time.Sleep(60 * time.Millisecond)
	if err := l.Close(); err != nil || syncs.Load() != 1 {
		t.Fatalf("nothing unsynced: %v, %d syncs", err, syncs.Load())
	}

	// A failed interval sync stops every later entry (and so its request).
	path := filepath.Join(fastTempDir(t), "qdrant.jsonl")
	failing, err := OpenLedger(path)
	if err != nil {
		t.Fatal(err)
	}
	failing.syncAfter = 10 * time.Millisecond
	failed := countSyncs(failing, errors.New("disk gone"))
	if err := failing.Record(Entry{Client: "qdrant", Op: "GET", Target: "/collections/ragflow_x"}); err != nil {
		t.Fatal(err)
	}
	deadline = time.Now().Add(5 * time.Second)
	for failed.Load() == 0 && time.Now().Before(deadline) {
		time.Sleep(5 * time.Millisecond)
	}
	if err := failing.Record(Entry{Client: "qdrant", Op: "GET", Target: "/collections/ragflow_y"}); err == nil || !strings.Contains(err.Error(), "ledger sync") {
		t.Fatalf("an entry after a failed interval sync: %v", err)
	}
	if n := ledgerLines(t, path); n != 1 {
		t.Fatalf("%d entries written after a failed sync", n)
	}
	if err := failing.Sync(); err == nil {
		t.Fatal("Sync hid the failed interval sync")
	}
}

type roundTripFunc func(*http.Request) (*http.Response, error)

func (f roundTripFunc) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

// The request leaves only after its ledger entry is in the file; after a
// failed sync no further request leaves.
func TestGuardedTransportLedgersBeforeSending(t *testing.T) {
	path := filepath.Join(fastTempDir(t), "minio.jsonl")
	ledger, err := OpenLedger(path)
	if err != nil {
		t.Fatal(err)
	}
	ledger.syncAfter = time.Hour
	var sent []string
	g := &guardedTransport{ledger: ledger, client: "minio", admit: MinioRouteGuard, inner: roundTripFunc(func(r *http.Request) (*http.Response, error) {
		entries, err := ReadLedger(path)
		if err != nil {
			return nil, err
		}
		if len(entries) == 0 || entries[len(entries)-1].Target != r.URL.EscapedPath() {
			return nil, fmt.Errorf("%s sent before its ledger entry was written (%d entries)", r.URL.Path, len(entries))
		}
		sent = append(sent, r.URL.Path)
		return &http.Response{StatusCode: http.StatusOK, Body: io.NopCloser(strings.NewReader("")), Header: http.Header{}, Request: r}, nil
	})}
	for i := range 3 {
		req, _ := http.NewRequest(http.MethodGet, fmt.Sprintf("http://127.0.0.1:9000/ragflow/kb/obj%d", i), nil)
		if _, err := g.RoundTrip(req); err != nil {
			t.Fatal(err)
		}
	}
	if len(sent) != 3 {
		t.Fatalf("sent %v", sent)
	}

	failing, err := OpenLedger(filepath.Join(fastTempDir(t), "minio.jsonl"))
	if err != nil {
		t.Fatal(err)
	}
	failing.syncEvery = 1
	countSyncs(failing, errors.New("disk gone"))
	sent = nil
	g = &guardedTransport{ledger: failing, client: "minio", admit: MinioRouteGuard, inner: roundTripFunc(func(r *http.Request) (*http.Response, error) {
		sent = append(sent, r.URL.Path)
		return &http.Response{StatusCode: http.StatusOK, Body: io.NopCloser(strings.NewReader("")), Header: http.Header{}, Request: r}, nil
	})}
	for range 2 {
		req, _ := http.NewRequest(http.MethodHead, "http://127.0.0.1:9000/ragflow/kb/obj", nil)
		if _, err := g.RoundTrip(req); err == nil || !strings.Contains(err.Error(), "ledger sync") {
			t.Fatalf("a request passed a failed ledger sync: %v", err)
		}
	}
	if len(sent) != 0 {
		t.Fatalf("sent %v after a failed sync", sent)
	}
	if err := failing.Close(); err == nil {
		t.Fatal("Close hid the failed sync")
	}
}

// countingObjects is a fake production store that records concurrency and
// may fail one key.
type countingObjects struct {
	*fakeObjects
	mu                    sync.Mutex
	inFlight, maxInFlight int
	stats, copies         int
	failCopy              string
}

func (c *countingObjects) enter(copying bool) {
	c.mu.Lock()
	c.inFlight++
	c.maxInFlight = max(c.maxInFlight, c.inFlight)
	if copying {
		c.copies++
	} else {
		c.stats++
	}
	c.mu.Unlock()
	time.Sleep(2 * time.Millisecond)
}

func (c *countingObjects) leave() {
	c.mu.Lock()
	c.inFlight--
	c.mu.Unlock()
}

func (c *countingObjects) Stat(ctx context.Context, bucket, key string) (int64, bool, error) {
	c.enter(false)
	defer c.leave()
	return c.fakeObjects.Stat(ctx, bucket, key)
}

func (c *countingObjects) CopyTo(ctx context.Context, bucket, key string, w io.Writer) (int64, error) {
	c.enter(true)
	defer c.leave()
	if key == c.failCopy {
		return 0, errors.New("injected read failure")
	}
	if err := ctx.Err(); err != nil {
		return 0, err
	}
	return c.fakeObjects.CopyTo(ctx, bucket, key, w)
}

// objectExporter is an exporter whose refs name n objects in the fake store.
func objectExporter(t *testing.T, workers, n int) (*Exporter, *countingObjects) {
	t.Helper()
	dir := fastTempDir(t)
	if err := os.MkdirAll(filepath.Join(dir, "objects"), 0o755); err != nil {
		t.Fatal(err)
	}
	store := &countingObjects{fakeObjects: newFakeObjects()}
	e := newExporter(ExportConfig{Dir: dir, ObjectWorkers: workers})
	e.objects = store
	for i := range n {
		key := fmt.Sprintf("img%03d.png", (i*37)%n)
		_ = store.Put(t.Context(), fixtureKB, key, []byte(strings.Repeat(key, i+1)))
		e.addRef(ObjectRef{Bucket: fixtureKB, Key: key, DocID: fixtureDoc, Kind: "image"})
	}
	return e, store
}

// The object phase runs at most ObjectWorkers requests at once and its
// manifest records do not depend on the worker count: sorted by key, each
// with the bytes, size and sha256 of its object.
func TestExportObjectsReadsConcurrentlyAndDeterministically(t *testing.T) {
	serial, serialStore := objectExporter(t, 1, 60)
	if err := serial.exportObjects(t.Context()); err != nil {
		t.Fatal(err)
	}
	parallel, store := objectExporter(t, 4, 60)
	if err := parallel.exportObjects(t.Context()); err != nil {
		t.Fatal(err)
	}
	if serialStore.maxInFlight != 1 {
		t.Fatalf("one worker, %d requests at once", serialStore.maxInFlight)
	}
	if store.maxInFlight < 2 || store.maxInFlight > 4 {
		t.Fatalf("four workers, at most %d requests at once", store.maxInFlight)
	}
	if store.stats != 60 || store.copies != 60 {
		t.Fatalf("%d HEAD, %d GET for 60 objects", store.stats, store.copies)
	}
	if !reflect.DeepEqual(serial.manifest.Objects, parallel.manifest.Objects) {
		t.Fatal("the manifest's object records depend on the worker count")
	}
	records := parallel.manifest.Objects
	if len(records) != 60 || !sort.SliceIsSorted(records, func(i, j int) bool { return records[i].Key < records[j].Key }) {
		t.Fatalf("%d records, not in key order", len(records))
	}
	for _, r := range records {
		data, err := os.ReadFile(filepath.Join(parallel.cfg.Dir, r.File))
		if err != nil {
			t.Fatal(err)
		}
		want, _ := store.Get(t.Context(), r.Bucket, r.Key)
		sum := sha256.Sum256(want)
		if string(data) != string(want) || r.Size != int64(len(want)) || r.SHA256 != hex.EncodeToString(sum[:]) {
			t.Fatalf("object %s: record %+v, file %d bytes", r.Key, r, len(data))
		}
	}
}

// A missing object refuses before any GET; a short read and a failed read
// refuse the phase.
func TestExportObjectsRefusesMissingShortAndFailedObjects(t *testing.T) {
	e, store := objectExporter(t, 4, 20)
	e.addRef(ObjectRef{Bucket: fixtureKB, Key: "gone.png", DocID: fixtureDoc, Kind: "image"})
	if err := e.exportObjects(t.Context()); err == nil || !strings.Contains(err.Error(), "1 referenced objects are missing in production: "+fixtureKB+"/gone.png") {
		t.Fatalf("a missing object: %v", err)
	}
	if store.copies != 0 {
		t.Fatalf("%d GETs after a missing object", store.copies)
	}

	e2, store2 := objectExporter(t, 4, 20)
	e2.objects = &shortObjects{countingObjects: store2}
	if err := e2.exportObjects(t.Context()); err == nil || !strings.Contains(err.Error(), "stat said") {
		t.Fatalf("a short read: %v", err)
	}

	e3, store3 := objectExporter(t, 4, 200)
	store3.failCopy = "img007.png"
	if err := e3.exportObjects(t.Context()); err == nil || !strings.Contains(err.Error(), "injected read failure") {
		t.Fatalf("a failed read: %v", err)
	}
	if store3.copies == 200 {
		t.Fatal("the failed read did not stop the phase")
	}
	if len(e3.manifest.Objects) != 0 {
		t.Fatalf("a failed phase recorded %d objects", len(e3.manifest.Objects))
	}
}

// shortObjects answers one byte less than the object holds.
type shortObjects struct{ *countingObjects }

func (s *shortObjects) CopyTo(ctx context.Context, bucket, key string, w io.Writer) (int64, error) {
	data, _ := s.Get(ctx, bucket, key)
	n, err := w.Write(data[:len(data)-1])
	return int64(n), err
}

func TestExportRefusesObjectWorkersOutOfRange(t *testing.T) {
	for _, workers := range []int{-1, maxObjectWorkers + 1} {
		dir := fastTempDir(t)
		_, err := Export(t.Context(), ExportConfig{Dir: dir, TenantID: fixtureTenant, DatasetNames: []string{"Psychology"}, ObjectWorkers: workers})
		if err == nil || !strings.Contains(err.Error(), "object workers") {
			t.Fatalf("%d workers: %v", workers, err)
		}
		if entries, _ := os.ReadDir(dir); len(entries) != 0 {
			t.Fatalf("%d workers: the refused export wrote %d entries", workers, len(entries))
		}
	}
}

// The whole run on fakes: production MySQL as SQLite, a fake Qdrant and
// object store. Every ledger is synced when run returns (only explicit syncs
// happen here), the manifest carries the new snapshot fields, and the
// import's loadExport admits the export.
func TestExportRunOnFakes(t *testing.T) {
	kb := fixtureKnowledgebaseRow()
	prod, _ := prodSQLite(t, map[string][]Row{
		"knowledgebase": {kb}, "document": {fixtureDocumentRow()}, "file": fixtureFileRows(), "file2document": {fixtureFile2DocumentRow()},
		"tenant": {fixtureTenantRow()}, "user": {fixtureUserRow()}, "user_tenant": {fixtureUserTenantRow()},
		"tenant_model_provider": {fixtureProviderRow()}, "tenant_model_instance": {fixtureInstanceRow()},
		"tenant_model": {fixtureTenantModelRow()}, "system_settings": {fixtureSystemSettingRow()},
	})
	q, server := newFakeQdrant(t)
	points := fixtureStorePoints(t)
	sel := Selection{TenantID: fixtureTenant, Datasets: []Dataset{{ID: fixtureKB, DocIDs: []string{fixtureDoc}, VisualGraph: true}}}
	for _, store := range mustStores(t, sel, generationsAt(sel, 0)) {
		q.addPoints(t, store.Collection, points[store.Name]...)
	}
	for collection, src := range map[string]string{
		mustVisionCollection(t, fixtureTenant, fixtureKB, 0): "../testdata/vision_collection_info.json",
		textCollection(fixtureTenant):                        "../testdata/text_collection_info.json",
	} {
		var info map[string]any
		if err := readJSON(src, &info); err != nil {
			t.Fatal(err)
		}
		q.collections[collection].params = collectionParams(info)
	}
	objects := &countingObjects{fakeObjects: newFakeObjects()}
	doc := fixtureDocumentRow()
	for key, data := range map[string]string{"img1": "png-bytes", "img1.caption.v1": "caption-png", doc.Val("location"): "epub-bytes", doc.Val("thumbnail"): "thumb"} {
		_ = objects.Put(t.Context(), fixtureKB, key, []byte(data))
	}

	e := newExporter(ExportConfig{Dir: fastTempDir(t), TenantID: fixtureTenant, DatasetNames: []string{"Psychology"}, VisualGraphDatasets: []string{"Psychology"},
		Pause: time.Millisecond, ObjectWorkers: 4, QdrantImage: fixtureQdrantImage})
	if err := e.openLedgers(); err != nil {
		t.Fatal(err)
	}
	defer e.closeLedgers()
	syncs := map[string]*atomic.Int32{}
	for client, l := range e.ledgers {
		l.syncEvery, l.syncAfter = 1<<30, time.Hour
		syncs[client] = countSyncs(l, nil)
	}
	prod.ledger = e.ledgers["mysql"]
	e.mysql, e.qdrant, e.objects = prod, NewProdQdrant(server.URL, e.ledgers["qdrant"]), objects
	if err := e.run(t.Context()); err != nil {
		t.Fatal(err)
	}
	for client, l := range e.ledgers {
		l.mu.Lock()
		unsynced := l.unsynced
		l.mu.Unlock()
		if unsynced != 0 {
			t.Errorf("ledger %s: %d entries unsynced when run returned", client, unsynced)
		}
	}
	// mysql: selection+snapshot, tables, after snapshot; qdrant: snapshot,
	// stores, after snapshot; minio (a fake store, no requests): none.
	if syncs["mysql"].Load() != 3 || syncs["qdrant"].Load() != 3 || syncs["minio"].Load() != 0 {
		t.Errorf("phase syncs: mysql %d, qdrant %d, minio %d", syncs["mysql"].Load(), syncs["qdrant"].Load(), syncs["minio"].Load())
	}
	key := "visual_graph/" + fixtureKB
	if e.manifest.Before.Sources[key] == "" || e.manifest.After.Sources[key] != e.manifest.Before.Sources[key] {
		t.Fatalf("sources %v / %v", e.manifest.Before.Sources, e.manifest.After.Sources)
	}
	if !reflect.DeepEqual(e.manifest.Before.Tasks, fixtureTaskStates()) {
		t.Fatalf("tasks %+v", e.manifest.Before.Tasks)
	}
	if len(e.manifest.Objects) != 4 || objects.copies != 4 {
		t.Fatalf("%d object records, %d GETs", len(e.manifest.Objects), objects.copies)
	}
	sum, err := e.finish()
	if err != nil {
		t.Fatal(err)
	}
	if _, err := newImporter(ImportConfig{Dir: e.cfg.Dir, Confirm: sum, Mode: ModeImport, QdrantImage: fixtureQdrantImage}); err != nil {
		t.Fatalf("the import refused the export: %v", err)
	}
}
