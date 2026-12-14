//go:build integration

package service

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
	"ragflow/internal/engine/types"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
	"ragflow/internal/ingestion/forkrun"
)

// RC-650 X8 integration pins for the admin user delete, on the lab's qdrant-go
// (never localhost:6333, which is production's Qdrant): a real router. A fork
// dataset's rows sit in the tenant text collection (planted by raw HTTP); its
// compile rows sit in its own chunks_ collection, planted through the compile
// view. Every collection is named under the tenant "u7it"+run, so the gate's
// sweep removes what a failed pin leaves behind.

var x8itRun = regexp.MustCompile(`^[a-z0-9]{8,24}$`)

type x8UD struct {
	t        *testing.T
	router   engine.DocEngine
	view     engine.DocEngine
	endpoint string
	tenant   string
	user     string
	other    string
	kb       string
	base     string
	httpc    *http.Client
}

// newX8UD seeds the user "x8u"+run (own tenant "x8u"+run) and, in the tenant
// "u7it"+run, the fork dataset "x8"+id: owned by the user when own is set (its
// tenant is then the user's), else owned by another user the user joined, so
// the dataset survives the delete.
func newX8UD(t *testing.T, id string, own bool) *x8UD {
	t.Helper()
	endpoint, run := os.Getenv("U7IT_QDRANT_URL"), os.Getenv("U7IT_RUN")
	if endpoint == "" && run == "" {
		t.Skip("U7IT_QDRANT_URL and U7IT_RUN are unset (the lab qdrant-go runner sets them)")
	}
	if !x8itRun.MatchString(run) {
		t.Fatalf("refusing run id %q", run)
	}
	tenant, kb, user := "u7it"+run, "x8"+id, "x8u"+run
	if own {
		user = tenant // the user's own tenant is the dataset's
	}
	forkmodetest.On(t)
	db := setupUserDeletionDB(t)
	other := "x8o" + run
	createdBy := other
	if own {
		createdBy = user
	}
	rows := [][]interface{}{
		{"INSERT INTO user (id, email, nickname, is_active, is_authenticated, is_anonymous) VALUES (?, ?, ?, ?, ?, ?)", user, "x8@example.com", "User", "0", "1", "0"},
		{"INSERT INTO user (id, email, nickname, is_active, is_authenticated, is_anonymous) VALUES (?, ?, ?, ?, ?, ?)", other, "x8o@example.com", "Other", "1", "1", "0"},
		{"INSERT INTO tenant (id, parser_ids) VALUES (?, ?)", user, "general"},
		{"INSERT INTO user_tenant (id, user_id, tenant_id, role, invited_by) VALUES (?, ?, ?, ?, ?)", "owner", user, user, "owner", user},
		{"INSERT INTO knowledgebase (id, tenant_id, name, embd_id, permission, created_by, parser_id) VALUES (?, ?, ?, ?, ?, ?, ?)", kb, tenant, "Dataset", "embd", "me", createdBy, "general"},
		{"INSERT INTO fork_dataset_profile (kb_id, profile) VALUES (?, ?)", kb, entity.ForkProfileV1},
	}
	if !own {
		rows = append(rows, []interface{}{"INSERT INTO user_tenant (id, user_id, tenant_id, role, invited_by) VALUES (?, ?, ?, ?, ?)", "joined", user, tenant, "normal", other})
	}
	for _, q := range rows {
		if err := db.Exec(q[0].(string), q[1:]...).Error; err != nil {
			t.Fatal(err)
		}
	}
	// The fork run guard keys are free: the purge of a surviving dataset's
	// document runs on the real router.
	previousLocks := forkrun.RunLocks
	raise, lower, fence, detach := forkrun.RaiseBumpPending, forkrun.LowerBumpPending, forkrun.VGFenceLocks, forkrun.VGDetachLocks
	t.Cleanup(func() {
		forkrun.RunLocks = previousLocks
		forkrun.RaiseBumpPending, forkrun.LowerBumpPending, forkrun.VGFenceLocks, forkrun.VGDetachLocks = raise, lower, fence, detach
	})
	free := func(string, string) (forkrun.Lock, error) { return userDeleteRunLock{free: true}, nil }
	forkrun.RunLocks, forkrun.VGFenceLocks, forkrun.VGDetachLocks = free, free, free
	forkrun.RaiseBumpPending = func(context.Context, string) error { return nil }
	forkrun.LowerBumpPending = func(context.Context, string) error { return nil }
	router, err := engine.NewQdrantEngineForIntegrationFenced(endpoint, func() *gorm.DB { return dao.DB }, func(context.Context, string) error { return nil })
	if err != nil {
		t.Fatal(err)
	}
	x := &x8UD{t: t, router: router, view: engine.CompileStore(router), endpoint: endpoint, tenant: tenant, user: user, other: other, kb: kb,
		base: "ragflow_" + tenant, httpc: &http.Client{Timeout: 30 * time.Second}}
	if exists, err := x.view.ChunkStoreExists(context.Background(), x.base, kb); err != nil || exists {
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

func (x *x8UD) raw(method, path string, body any) (int, []byte) {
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

// createTenantCollection makes the tenant text collection and plants one row
// per given document id.
func (x *x8UD) createTenantCollection(docIDs ...string) {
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
	var points []any
	for _, doc := range docIDs {
		sid, err := qdrant.StorageID("x8t-" + doc)
		if err != nil {
			x.t.Fatal(err)
		}
		payload := map[string]any{"id": "x8t-" + doc, "kb_id": x.kb, "doc_id": doc, "content_with_weight": "tenant row " + doc}
		points = append(points, map[string]any{"id": sid, "vector": map[string]any{"dense": []float64{1, 0}}, "payload": payload})
	}
	if code, _ := x.raw(http.MethodPut, "/collections/"+x.base+"/points?wait=true", map[string]any{"points": points}); code/100 != 2 {
		x.t.Fatalf("plant the tenant rows = %d", code)
	}
}

// tenantRows counts the dataset's rows in the tenant collection, of one
// document when docID is set.
func (x *x8UD) tenantRows(docID string) int {
	x.t.Helper()
	must := []any{map[string]any{"key": "kb_id", "match": map[string]any{"value": x.kb}}}
	if docID != "" {
		must = append(must, map[string]any{"key": "doc_id", "match": map[string]any{"value": docID}})
	}
	code, body := x.raw(http.MethodPost, "/collections/"+x.base+"/points/count", map[string]any{"exact": true, "filter": map[string]any{"must": must}})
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

func (x *x8UD) tenantCollectionExists() bool {
	code, _ := x.raw(http.MethodGet, "/collections/"+x.base, nil)
	return code/100 == 2
}

// seedCompile creates the dataset's compile collection if need be and writes
// one row of the document through the view.
func (x *x8UD) seedCompile(docID string) {
	x.t.Helper()
	ctx := context.Background()
	if exists, err := x.view.ChunkStoreExists(ctx, x.base, x.kb); err != nil {
		x.t.Fatal(err)
	} else if !exists {
		if err := x.view.CreateChunkStore(ctx, x.base, x.kb, 4, "naive", "English"); err != nil {
			x.t.Fatalf("create the compile store: %v", err)
		}
	}
	row := map[string]any{"id": "x8c-" + docID + fmt.Sprint(time.Now().UnixNano()), "doc_id": docID, "kb_id": x.kb,
		"content_with_weight": "compile row", common.VectorColumnName(4): []float32{1, 0.5, 0.25, 0.125}}
	if _, err := x.view.InsertChunks(ctx, []map[string]any{row}, x.base, x.kb, ""); err != nil {
		x.t.Fatalf("seed the compile row: %v", err)
	}
}

func (x *x8UD) compileExists() bool {
	x.t.Helper()
	exists, err := x.view.ChunkStoreExists(context.Background(), x.base, x.kb)
	if err != nil {
		x.t.Fatal(err)
	}
	return exists
}

// compileRows counts the compile rows of one document.
func (x *x8UD) compileRows(docID string) int {
	x.t.Helper()
	res, err := x.view.Search(context.Background(), &types.SearchRequest{IndexNames: []string{x.base}, KbIDs: []string{x.kb},
		SelectFields: []string{"id"}, Filter: map[string]any{"doc_id": []string{docID}}, IncludeUnavailable: true, Limit: 1000})
	if err != nil {
		x.t.Fatalf("scan %s: %v", docID, err)
	}
	return len(res.Chunks)
}

// deleteUser deletes the seeded user on the router; wrap, when set, replaces
// the view the delete addresses.
func (x *x8UD) deleteUser(wrap func(view engine.DocEngine) engine.DocEngine) error {
	x.t.Helper()
	if wrap != nil {
		previous := compileStoreOf
		compileStoreOf = func(e engine.DocEngine) engine.DocEngine {
			view := previous(e)
			if sameEngine(view, e) {
				return e
			}
			return wrap(view)
		}
		x.t.Cleanup(func() { compileStoreOf = previous })
	}
	service := newUserDelete()
	service.deleteEngine = x.router
	service.deleteStorage = &deletionStorage{}
	_, err := service.DeleteUser(context.Background(), "x8@example.com")
	return err
}

func (x *x8UD) kbRows() int64 {
	var n int64
	dao.DB.Model(&entity.Knowledgebase{}).Where("id = ?", x.kb).Count(&n)
	return n
}

// X8P84: the user's fork dataset loses its compile collection with the user;
// its rows leave the tenant collection, which stays.
func TestRC650X8P84_UserDeleteDropsTheForkCompileCollection(t *testing.T) {
	x := newX8UD(t, "p84", true)
	x.createTenantCollection("x8dp84")
	x.seedCompile("x8dp84")
	if err := x.deleteUser(nil); err != nil {
		t.Fatal(err)
	}
	if x.kbRows() != 0 {
		t.Error("the dataset row is still there")
	}
	if x.compileExists() {
		t.Error("the compile collection is still there after the delete")
	}
	if n := x.tenantRows(""); n != 0 {
		t.Errorf("tenant rows of the dataset = %d; want 0", n)
	}
	if !x.tenantCollectionExists() {
		t.Error("the tenant collection is gone; the delete must not drop it")
	}
}

// x8Recreating wraps the view: after its drop it runs after once.
type x8Recreating struct {
	engine.DocEngine
	after func()
}

func (w *x8Recreating) DropChunkStore(ctx context.Context, index, kbID string) error {
	err := w.DocEngine.DropChunkStore(ctx, index, kbID)
	if after := w.after; after != nil {
		w.after = nil
		after()
	}
	return err
}

// X8P84r: a compile collection recreated after the pre-stage drop, while the
// knowledgebase row still exists, goes with the post-commit drop.
func TestRC650X8P84r_RecreatedCompileCollectionGoesAfterTheCommit(t *testing.T) {
	x := newX8UD(t, "p84r", true)
	x.createTenantCollection("x8dp84r")
	x.seedCompile("x8dp84r")
	recreated := false
	err := x.deleteUser(func(view engine.DocEngine) engine.DocEngine {
		return &x8Recreating{DocEngine: view, after: func() {
			if x.compileExists() {
				t.Error("the pre-stage drop left the compile collection")
			}
			if x.kbRows() != 1 {
				t.Error("the dataset row is gone before the commit")
			}
			x.seedCompile("x8dp84r")
			recreated = true
		}}
	})
	if err != nil {
		t.Fatal(err)
	}
	if !recreated {
		t.Fatal("the pre-stage view drop did not run")
	}
	if x.compileExists() {
		t.Error("the recreated compile collection is still there after the delete")
	}
}

// X8P85: a document of the user in another user's fork dataset leaves both
// stores of the dataset; the dataset's other document keeps its compile rows.
func TestRC650X8P85_SurvivingDatasetDocumentLeavesBothStores(t *testing.T) {
	x := newX8UD(t, "p85", false)
	for _, row := range []struct{ id, by string }{{"x8dp85mine", x.user}, {"x8dp85other", x.other}} {
		if err := dao.DB.Exec("INSERT INTO document (id, kb_id, parser_id, parser_config, type, created_by, suffix) VALUES (?, ?, ?, ?, ?, ?, ?)",
			row.id, x.kb, "general", "{}", "pdf", row.by, "pdf").Error; err != nil {
			t.Fatal(err)
		}
	}
	x.createTenantCollection("x8dp85mine", "x8dp85other")
	x.seedCompile("x8dp85mine")
	x.seedCompile("x8dp85other")
	if err := x.deleteUser(nil); err != nil {
		t.Fatal(err)
	}
	if x.kbRows() != 1 {
		t.Fatal("the surviving dataset is gone")
	}
	if n := x.tenantRows("x8dp85mine"); n != 0 {
		t.Errorf("tenant rows of the deleted document = %d; want 0", n)
	}
	if n := x.compileRows("x8dp85mine"); n != 0 {
		t.Errorf("compile rows of the deleted document = %d; want 0", n)
	}
	if n := x.compileRows("x8dp85other"); n != 1 {
		t.Errorf("compile rows of the other document = %d; want 1", n)
	}
	if n := x.tenantRows("x8dp85other"); n != 1 {
		t.Errorf("tenant rows of the other document = %d; want 1", n)
	}
}
