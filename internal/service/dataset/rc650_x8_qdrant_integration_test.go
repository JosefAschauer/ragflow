//go:build integration

package dataset

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"regexp"
	"testing"
	"time"

	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/storage"
)

// RC-650 X8 integration pins for the dataset delete, on the lab's qdrant-go
// (never localhost:6333, which is production's Qdrant): a real router. A fork
// dataset's rows sit in the tenant text collection (planted by raw HTTP); its
// compile rows sit in its own chunks_ collection, planted through the compile
// view. Every collection is named under the tenant "u7it"+run, so the gate's
// sweep removes what a failed pin leaves behind.

var x8itRun = regexp.MustCompile(`^[a-z0-9]{8,24}$`)

type x8DD struct {
	t        *testing.T
	svc      *DatasetService
	db       *gorm.DB
	router   engine.DocEngine
	view     engine.DocEngine
	endpoint string
	tenant   string
	kb       string
	base     string
	httpc    *http.Client
}

// newX8DD seeds dataset "x8"+id of tenant "u7it"+run with one document
// "x8d"+id, on the lab router; a fork dataset gets its profile row.
func newX8DD(t *testing.T, id string, fork bool) *x8DD {
	t.Helper()
	endpoint, run := os.Getenv("U7IT_QDRANT_URL"), os.Getenv("U7IT_RUN")
	if endpoint == "" && run == "" {
		t.Skip("U7IT_QDRANT_URL and U7IT_RUN are unset (the lab qdrant-go runner sets them)")
	}
	if !x8itRun.MatchString(run) {
		t.Fatalf("refusing run id %q", run)
	}
	tenant, kb := "u7it"+run, "x8"+id
	forkmodetest.On(t)
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertDatasetUpdateKB(t, kb, tenant, "Dataset "+id)
	if fork {
		if err := db.Create(&entity.ForkDatasetProfile{KbID: kb, Profile: entity.ForkProfileV1}).Error; err != nil {
			t.Fatal(err)
		}
		useDatasetVGKeys(t, db, true)
	}
	if err := db.Create(&entity.Document{ID: "x8d" + id, KbID: kb, ParserID: "naive", ParserConfig: entity.JSONMap{},
		Type: "pdf", CreatedBy: tenant, Suffix: "pdf"}).Error; err != nil {
		t.Fatal(err)
	}
	factory := storage.GetStorageFactory()
	previous := factory.GetStorage()
	factory.SetStorage(storage.NewMemoryStorage())
	t.Cleanup(func() { factory.SetStorage(previous) })
	previousLocks, previousPurgers := forkrun.RunLocks, forkrun.Purgers
	forkrun.RunLocks = func(string, string) (forkrun.Lock, error) { return freeRunLock{}, nil }
	forkrun.Purgers = func() (forkrun.Purger, error) { return noopForkPurger{}, nil }
	t.Cleanup(func() { forkrun.RunLocks, forkrun.Purgers = previousLocks, previousPurgers })
	// The bounded engine's text writes are admitted for this throwaway tenant.
	router, err := engine.NewQdrantEngineForIntegrationFenced(endpoint, func() *gorm.DB { return dao.DB }, func(context.Context, string) error { return nil })
	if err != nil {
		t.Fatal(err)
	}
	x := &x8DD{t: t, svc: testDatasetUpdateService(t), db: db, router: router, view: engine.CompileStore(router),
		endpoint: endpoint, tenant: tenant, kb: kb, base: "ragflow_" + tenant, httpc: &http.Client{Timeout: 30 * time.Second}}
	x.svc.docEngine = router
	ctx := context.Background()
	if exists, err := x.view.ChunkStoreExists(ctx, x.base, kb); err != nil || exists {
		t.Fatalf("store %s/%s exists before the test: %v, %v", x.base, kb, exists, err)
	}
	t.Cleanup(func() {
		if exists, err := x.view.ChunkStoreExists(context.Background(), x.base, kb); err != nil {
			t.Errorf("check store %s/%s: %v", x.base, kb, err)
		} else if exists {
			if err := x.view.DropChunkStore(context.Background(), x.base, kb); err != nil {
				t.Errorf("drop store %s/%s: %v", x.base, kb, err)
			}
		}
	})
	return x
}

func (x *x8DD) raw(method, path string, body any) (int, []byte) {
	x.t.Helper()
	data, _ := json.Marshal(body)
	if body == nil {
		data = nil
	}
	req, err := http.NewRequestWithContext(context.Background(), method, x.endpoint+path, bytes.NewReader(data))
	if err != nil {
		x.t.Fatal(err)
	}
	req.Header.Set("Content-Type", "application/json")
	resp, err := x.httpc.Do(req)
	if err != nil {
		x.t.Fatal(err)
	}
	defer resp.Body.Close()
	var buf bytes.Buffer
	_, _ = buf.ReadFrom(resp.Body)
	return resp.StatusCode, buf.Bytes()
}

// createTenantCollection makes the tenant text collection a fork dataset's
// rows live in, and plants one row of the dataset in it.
func (x *x8DD) createTenantCollection() {
	x.t.Helper()
	if code, _ := x.raw(http.MethodGet, "/collections/"+x.base, nil); code != http.StatusNotFound {
		x.t.Fatalf("collection %s answers %d before the test, want 404; nothing created", x.base, code)
	}
	if code, _ := x.raw(http.MethodPut, "/collections/"+x.base, map[string]any{"vectors": map[string]any{"dense": map[string]any{"size": 2, "distance": "Cosine"}}}); code/100 != 2 {
		x.t.Fatalf("create %s = %d", x.base, code)
	}
	x.t.Cleanup(func() {
		if code, _ := x.raw(http.MethodDelete, "/collections/"+x.base, nil); code/100 != 2 {
			x.t.Errorf("drop %s = %d", x.base, code)
		}
	})
	id, err := qdrant.StorageID("x8t-" + x.kb)
	if err != nil {
		x.t.Fatal(err)
	}
	payload := map[string]any{"id": "x8t-" + x.kb, "kb_id": x.kb, "doc_id": "x8d" + x.kb[2:], "content_with_weight": "tenant row"}
	point := map[string]any{"id": id, "vector": map[string]any{"dense": []float64{1, 0}}, "payload": payload}
	if code, _ := x.raw(http.MethodPut, "/collections/"+x.base+"/points?wait=true", map[string]any{"points": []any{point}}); code/100 != 2 {
		x.t.Fatalf("plant the tenant row = %d", code)
	}
}

// tenantRows counts the dataset's rows in the tenant collection.
func (x *x8DD) tenantRows() int {
	x.t.Helper()
	code, body := x.raw(http.MethodPost, "/collections/"+x.base+"/points/count", map[string]any{
		"exact": true, "filter": map[string]any{"must": []any{map[string]any{"key": "kb_id", "match": map[string]any{"value": x.kb}}}}})
	if code/100 != 2 {
		x.t.Fatalf("count %s = %d %s", x.base, code, body)
	}
	var out struct {
		Result struct {
			Count int `json:"count"`
		} `json:"result"`
	}
	if err := json.Unmarshal(body, &out); err != nil {
		x.t.Fatal(err)
	}
	return out.Result.Count
}

func (x *x8DD) tenantCollectionExists() bool {
	code, _ := x.raw(http.MethodGet, "/collections/"+x.base, nil)
	return code/100 == 2
}

// seedCompile creates the dataset's compile collection and writes one row of
// its document through the view (or the router, for an upstream dataset).
func (x *x8DD) seedCompile(store engine.DocEngine) {
	x.t.Helper()
	ctx := context.Background()
	if exists, err := store.ChunkStoreExists(ctx, x.base, x.kb); err != nil {
		x.t.Fatal(err)
	} else if !exists {
		if err := store.CreateChunkStore(ctx, x.base, x.kb, 4, "naive", "English"); err != nil {
			x.t.Fatalf("create the compile store: %v", err)
		}
	}
	row := map[string]any{"id": fmt.Sprintf("x8c-%d", time.Now().UnixNano()), "doc_id": "x8d" + x.kb[2:], "kb_id": x.kb,
		"content_with_weight": "compile row", common.VectorColumnName(4): []float32{1, 0.5, 0.25, 0.125}}
	if _, err := store.InsertChunks(ctx, []map[string]any{row}, x.base, x.kb, ""); err != nil {
		x.t.Fatalf("seed the compile row: %v", err)
	}
}

func (x *x8DD) compileExists() bool {
	x.t.Helper()
	exists, err := x.view.ChunkStoreExists(context.Background(), x.base, x.kb)
	if err != nil {
		x.t.Fatal(err)
	}
	return exists
}

func (x *x8DD) kbRows() int64 {
	var n int64
	x.db.Model(&entity.Knowledgebase{}).Where("id = ?", x.kb).Count(&n)
	return n
}

func (x *x8DD) deleteDataset() error {
	x.t.Helper()
	var kb entity.Knowledgebase
	if err := x.db.Where("id = ?", x.kb).Take(&kb).Error; err != nil {
		x.t.Fatal(err)
	}
	_, err := x.svc.deleteDataset(context.Background(), &kb)
	return err
}

// X8P81: a fork dataset's compile collection goes with it; its rows leave the
// tenant collection, which stays.
func TestRC650X8P81_ForkDatasetDeleteDropsTheCompileCollection(t *testing.T) {
	x := newX8DD(t, "p81", true)
	x.createTenantCollection()
	x.seedCompile(x.view)
	if !x.compileExists() || x.tenantRows() != 1 {
		t.Fatalf("fixture: compile exists %v, tenant rows %d; want true, 1", x.compileExists(), x.tenantRows())
	}
	if err := x.deleteDataset(); err != nil {
		t.Fatal(err)
	}
	if x.compileExists() {
		t.Error("the compile collection is still there after the delete")
	}
	if n := x.tenantRows(); n != 0 {
		t.Errorf("tenant rows of the dataset = %d; want 0", n)
	}
	if !x.tenantCollectionExists() {
		t.Error("the tenant collection is gone; the delete must not drop it")
	}
}

// X8P81r: a compile collection recreated between the two drops (a writer in
// flight while the knowledgebase row still exists) goes with the drop after the
// commit.
func TestRC650X8P81r_RecreatedCompileCollectionGoesAfterTheCommit(t *testing.T) {
	x := newX8DD(t, "p81r", true)
	x.createTenantCollection()
	x.seedCompile(x.view)
	recreated := false
	datasetDeleteRowsSeam = func(kbID string) {
		if kbID == x.kb {
			if x.compileExists() {
				t.Error("the first drop left the compile collection")
			}
			x.seedCompile(x.view)
			recreated = true
		}
	}
	t.Cleanup(func() { datasetDeleteRowsSeam = nil })
	if err := x.deleteDataset(); err != nil {
		t.Fatal(err)
	}
	if !recreated {
		t.Fatal("the seam between the drops did not run")
	}
	if x.compileExists() {
		t.Error("the recreated compile collection is still there after the delete")
	}
	if x.kbRows() != 0 {
		t.Error("the dataset row is still there")
	}
}

// X8P82: a fork dataset that never had a compile collection deletes cleanly.
func TestRC650X8P82_ForkDatasetWithoutCompileCollectionDeletes(t *testing.T) {
	x := newX8DD(t, "p82", true)
	if err := x.deleteDataset(); err != nil {
		t.Fatal(err)
	}
	if x.kbRows() != 0 {
		t.Error("the dataset row is still there")
	}
	if x.compileExists() {
		t.Error("a compile collection exists after the delete")
	}
}

// X8P86: control, an upstream dataset's own collection goes as before.
func TestRC650X8P86_UpstreamDatasetCollectionGoes(t *testing.T) {
	x := newX8DD(t, "p86", false)
	x.seedCompile(x.router)
	if !x.compileExists() {
		t.Fatal("fixture: the upstream collection is missing")
	}
	if err := x.deleteDataset(); err != nil {
		t.Fatal(err)
	}
	if x.compileExists() {
		t.Error("the upstream collection is still there after the delete")
	}
	if x.kbRows() != 0 {
		t.Error("the dataset row is still there")
	}
}
