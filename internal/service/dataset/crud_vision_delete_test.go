package dataset

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"reflect"
	"strings"
	"sync"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/testutil"
	"ragflow/internal/storage"

	"gorm.io/gorm"
)

type visionDatasetEngine struct {
	engine.DocEngine
	client *qdrant.Client
}

func (e visionDatasetEngine) VisionStore() *qdrant.Client { return e.client }

func (e visionDatasetEngine) GetType() string { return "qdrant" }

// DropChunkStore is the upstream store drop of a dataset without a fork
// profile; it never reaches the vision collections.
func (e visionDatasetEngine) DropChunkStore(context.Context, string, string) error { return nil }

// 32-hex ids, as qdrant.OwnsVisionCollection requires (sol r2 U6-R2-04).
const (
	visionTenant  = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
	visionKB      = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
	visionOtherKB = "cccccccccccccccccccccccccccccccc"
)

func visionCollection(t *testing.T, tenantID, kbID string, generation int64) string {
	t.Helper()
	name, err := qdrant.VisionName(tenantID, kbID, generation)
	if err != nil {
		t.Fatal(err)
	}
	return name
}

// deleteCall is a points/delete request with its body.
type deleteCall struct {
	path string
	body map[string]any
}

// visionDeleteWorld is a Qdrant holding the dataset's g0 and g3 collections,
// another dataset's g0 collection and the legacy collection with one point
// of the dataset. Each request is logged with whether the dataset's
// knowledgebase row existed when it arrived ("row" or "gone"), so the log
// shows which side of the row transaction's commit it ran on.
type visionDeleteWorld struct {
	db          *gorm.DB
	mu          sync.Mutex
	calls       []string
	deletes     []deleteCall
	fail        map[string]bool
	legacyPoint bool
	listed      []string
	client      *qdrant.Client
}

func newVisionDeleteWorld(t *testing.T, db *gorm.DB) *visionDeleteWorld {
	t.Helper()
	w := &visionDeleteWorld{db: db, fail: map[string]bool{}, legacyPoint: true, listed: []string{
		visionCollection(t, visionTenant, visionKB, 0), visionCollection(t, visionTenant, visionKB, 3),
		visionCollection(t, visionTenant, visionOtherKB, 0), qdrant.LegacyVisionName(visionTenant),
	}}
	server := httptest.NewServer(http.HandlerFunc(w.serve))
	t.Cleanup(server.Close)
	client, err := qdrant.NewClient(server.URL, nil)
	if err != nil {
		t.Fatal(err)
	}
	w.client = client
	return w
}

func (w *visionDeleteWorld) rowState() string {
	var n int64
	if err := w.db.Model(&entity.Knowledgebase{}).Where("id = ?", visionKB).Count(&n).Error; err != nil {
		return "unknown"
	}
	if n == 0 {
		return "gone"
	}
	return "row"
}

func (w *visionDeleteWorld) serve(rw http.ResponseWriter, r *http.Request) {
	call := r.Method + " " + r.URL.Path
	state := w.rowState()
	w.mu.Lock()
	w.calls = append(w.calls, call+" "+state)
	fail := w.fail[call]
	w.mu.Unlock()
	if fail {
		http.Error(rw, "down", http.StatusInternalServerError)
		return
	}
	var result any = true
	switch {
	case call == "GET /collections":
		names := []any{}
		for _, name := range w.listed {
			names = append(names, map[string]any{"name": name})
		}
		result = map[string]any{"collections": names}
	case strings.HasSuffix(r.URL.Path, "/exists"):
		result = map[string]any{"exists": true}
	case strings.HasSuffix(r.URL.Path, "/points/scroll"):
		points := []any{}
		w.mu.Lock()
		if w.legacyPoint && strings.Contains(r.URL.Path, "/"+qdrant.LegacyVisionName(visionTenant)+"/") {
			points = append(points, map[string]any{"id": "legacy-1", "payload": map[string]any{"kb_id": visionKB}})
		}
		w.mu.Unlock()
		result = map[string]any{"points": points, "next_page_offset": nil}
	case strings.HasSuffix(r.URL.Path, "/points/delete"):
		var body map[string]any
		_ = json.NewDecoder(r.Body).Decode(&body)
		w.mu.Lock()
		w.deletes = append(w.deletes, deleteCall{path: r.URL.Path, body: body})
		w.legacyPoint = false
		w.mu.Unlock()
	}
	_ = json.NewEncoder(rw).Encode(map[string]any{"status": "ok", "result": result})
}

func (w *visionDeleteWorld) log() []string {
	w.mu.Lock()
	defer w.mu.Unlock()
	return append([]string(nil), w.calls...)
}

// drops are the collection DELETEs of the log, with their row state.
func (w *visionDeleteWorld) drops() []string {
	var out []string
	for _, call := range w.log() {
		if rest, ok := strings.CutPrefix(call, "DELETE /collections/"); ok {
			out = append(out, rest)
		}
	}
	return out
}

func (w *visionDeleteWorld) has(prefix string) bool {
	for _, call := range w.log() {
		if strings.HasPrefix(call, prefix) {
			return true
		}
	}
	return false
}

// visionDeleteFixture is the dataset visionKB of visionTenant (with a fork
// profile when forkProfile), the memory storage and the service on the
// world's vision store.
func visionDeleteFixture(t *testing.T, forkProfile bool) (*DatasetService, *gorm.DB, *visionDeleteWorld, *entity.Knowledgebase) {
	t.Helper()
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertDatasetUpdateKB(t, visionKB, visionTenant, "Dataset")
	if forkProfile {
		if err := db.Create(&entity.ForkDatasetProfile{KbID: visionKB, Profile: entity.ForkProfileV1}).Error; err != nil {
			t.Fatal(err)
		}
		useDatasetVGKeys(t, db, true)
	}
	factory := storage.GetStorageFactory()
	previous := factory.GetStorage()
	factory.SetStorage(storage.NewMemoryStorage())
	t.Cleanup(func() { factory.SetStorage(previous) })
	world := newVisionDeleteWorld(t, db)
	service := testDatasetUpdateService(t)
	service.docEngine = visionDatasetEngine{client: world.client}
	kb, err := dao.NewKnowledgebaseDAO().GetByID(t.Context(), db, visionKB)
	if err != nil {
		t.Fatal(err)
	}
	return service, db, world, kb
}

// failKnowledgebaseDelete makes the row transaction's knowledgebase delete fail.
func failKnowledgebaseDelete(t *testing.T, db *gorm.DB) {
	t.Helper()
	const name = "test:fail-knowledgebase-delete"
	if err := db.Callback().Delete().Before("gorm:delete").Register(name, func(tx *gorm.DB) {
		if tx.Statement.Table == "knowledgebase" {
			_ = tx.AddError(errors.New("injected knowledgebase delete failure"))
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Callback().Delete().Remove(name) })
}

// TestDeleteDatasetDropsVisionData pins L27 and P-RC267 D7 (E14): a
// fork-profile dataset's legacy points go by a points/delete on the legacy
// collection filtered by kb_id before the row transaction; after the commit
// every collection the dataset owns (g0, g3) is dropped, sorted; another
// dataset's collection and the shared legacy collection never are.
func TestDeleteDatasetDropsVisionData(t *testing.T) {
	service, _, world, kb := visionDeleteFixture(t, true)
	messages, err := service.deleteDataset(t.Context(), kb)
	if err != nil || len(messages) != 0 {
		t.Fatalf("deleteDataset = %v, %v", messages, err)
	}
	want := []string{visionCollection(t, visionTenant, visionKB, 3) + " gone", visionCollection(t, visionTenant, visionKB, 0) + " gone"}
	if got := world.drops(); !reflect.DeepEqual(got, want) {
		t.Fatalf("drops %v; want %v (after the commit); log %v", got, want, world.log())
	}
	legacy := qdrant.LegacyVisionName(visionTenant)
	if !world.has("POST /collections/"+legacy+"/points/delete row") || world.has("POST /collections/"+legacy+"/points/delete gone") {
		t.Fatalf("the legacy points delete must run before the row transaction: %v", world.log())
	}
	if len(world.deletes) != 1 || world.deletes[0].path != "/collections/"+legacy+"/points/delete" {
		t.Fatalf("deletes %v, want one points/delete on the legacy collection", world.deletes)
	}
	raw, _ := json.Marshal(world.deletes[0].body)
	if !strings.Contains(string(raw), `"key":"kb_id"`) || !strings.Contains(string(raw), visionKB) || !strings.Contains(string(raw), "legacy-1") {
		t.Fatalf("legacy delete body %s, want the kb_id filter and the scrolled point", raw)
	}
}

// E14: a failed legacy points delete fails the delete before the row
// transaction: the row stays and no collection is listed or dropped.
func TestDeleteDatasetLegacyVisionFailureChangesNoRow(t *testing.T) {
	service, db, world, kb := visionDeleteFixture(t, true)
	world.fail["GET /collections/"+qdrant.LegacyVisionName(visionTenant)+"/exists"] = true
	if _, err := service.deleteDataset(t.Context(), kb); err == nil {
		t.Fatal("a failed legacy points delete must fail the delete")
	}
	var n int64
	if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", visionKB).Count(&n).Error; err != nil || n != 1 {
		t.Fatalf("knowledgebase rows %d, %v; want the row kept", n, err)
	}
	if world.has("GET /collections ") || len(world.drops()) != 0 {
		t.Fatalf("collections listed or dropped after a failed legacy delete: %v", world.log())
	}
}

// E15: a refused or failed row transaction drops no collection.
func TestDeleteDatasetFailedRowsDropNoCollection(t *testing.T) {
	for name, setup := range map[string]func(t *testing.T, db *gorm.DB){
		"failed": failKnowledgebaseDelete,
		"refused": func(t *testing.T, db *gorm.DB) {
			previous := datasetDeleteRowsSeam
			t.Cleanup(func() { datasetDeleteRowsSeam = previous })
			datasetDeleteRowsSeam = func(kbID string) {
				name := "late"
				if err := db.Create(&entity.Document{ID: "late-doc", KbID: kbID, Name: &name, ParserConfig: entity.JSONMap{}}).Error; err != nil {
					t.Error(err)
				}
			}
		},
	} {
		t.Run(name, func(t *testing.T) {
			service, db, world, kb := visionDeleteFixture(t, true)
			setup(t, db)
			if _, err := service.deleteDataset(t.Context(), kb); err == nil {
				t.Fatal("the row transaction did not fail")
			}
			if world.has("GET /collections ") || len(world.drops()) != 0 {
				t.Fatalf("collections listed or dropped without a commit: %v", world.log())
			}
		})
	}
}

// E21: a dataset without a fork profile, on a vision store, is listed after
// the commit and loses whatever collection it owns (the drop is gated on the
// store alone; the profile row is gone by then). Its legacy points are not
// touched (that half keeps the profile gate). Fork mode off is
// TestDeleteDatasetOffForkModeNeverReachesVision.
func TestDeleteDatasetWithoutForkProfileListsAndDropsAfterTheCommit(t *testing.T) {
	service, _, world, kb := visionDeleteFixture(t, false)
	if messages, err := service.deleteDataset(t.Context(), kb); err != nil || len(messages) != 0 {
		t.Fatalf("deleteDataset = %v, %v", messages, err)
	}
	if !world.has("GET /collections gone") {
		t.Fatalf("no listing after the commit: %v", world.log())
	}
	want := []string{visionCollection(t, visionTenant, visionKB, 3) + " gone", visionCollection(t, visionTenant, visionKB, 0) + " gone"}
	if got := world.drops(); !reflect.DeepEqual(got, want) {
		t.Fatalf("drops %v; want %v", got, want)
	}
	if len(world.deletes) != 0 {
		t.Fatalf("legacy points deleted for a dataset without a fork profile: %v", world.deletes)
	}
}

// U6-R2-03: with the request context cancelled the moment the row
// transaction has committed, before the post-commit drop starts, the drops
// still run (the drop detaches from the request).
func TestDeleteDatasetDropsAfterTheCommitUnderACancelledRequest(t *testing.T) {
	service, db, world, kb := visionDeleteFixture(t, true)
	ctx, cancel := context.WithCancel(t.Context())
	defer cancel()
	testutil.CancelAtCommit(t, db, "DELETE FROM `knowledgebase`", cancel)
	messages, err := service.deleteDataset(ctx, kb)
	if err != nil || len(messages) != 0 {
		t.Fatalf("deleteDataset = %v, %v; want the drops done under the detached context", messages, err)
	}
	if ctx.Err() == nil {
		t.Fatal("the row transaction's commit did not cancel the request")
	}
	if got := world.drops(); len(got) != 2 {
		t.Fatalf("drops %v after the request was cancelled; want both own collections", got)
	}
}

// E16: a post-commit drop or listing failure is reported in the success
// answer's errors; the dataset is deleted and counted.
func TestDeleteDatasetsReportsVisionDropFailures(t *testing.T) {
	for name, c := range map[string]struct {
		fail func(t *testing.T) string
		want func(t *testing.T) string
	}{
		"drop": {
			func(t *testing.T) string {
				return "DELETE /collections/" + visionCollection(t, visionTenant, visionKB, 3)
			},
			func(t *testing.T) string {
				return "Vision collection " + visionCollection(t, visionTenant, visionKB, 3) + " of dataset " + visionKB + " was not dropped ("
			}},
		"listing": {
			func(*testing.T) string { return "GET /collections" },
			func(*testing.T) string { return "Vision collections of dataset " + visionKB + " could not be listed (" }},
	} {
		t.Run(name, func(t *testing.T) {
			service, db, world, _ := visionDeleteFixture(t, true)
			world.fail[c.fail(t)] = true
			result, code, err := service.DeleteDatasets(withDatasetTestContext(t.Context(), visionTenant, visionTenant), []string{visionKB}, false)
			if err != nil || code != common.CodeSuccess {
				t.Fatalf("DeleteDatasets = %v, %v, %v; want success", result, code, err)
			}
			errs, _ := result["errors"].([]string)
			if result["success_count"] != 1 || len(errs) != 1 || !strings.HasPrefix(errs[0], c.want(t)) {
				t.Fatalf("result %v; want success_count 1 and one error starting %q", result, c.want(t))
			}
			var n int64
			if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", visionKB).Count(&n).Error; err != nil || n != 0 {
				t.Fatalf("knowledgebase rows %d, %v; want deleted", n, err)
			}
		})
	}
}

// The success answer's errors stay an empty list without a failure.
func TestDeleteDatasetsAnswersNoErrorsWithoutAFailure(t *testing.T) {
	service, _, _, _ := visionDeleteFixture(t, true)
	result, code, err := service.DeleteDatasets(withDatasetTestContext(t.Context(), visionTenant, visionTenant), []string{visionKB}, false)
	if err != nil || code != common.CodeSuccess {
		t.Fatalf("DeleteDatasets = %v, %v, %v", result, code, err)
	}
	if errs, ok := result["errors"].([]string); !ok || errs == nil || len(errs) != 0 {
		t.Fatalf("errors %#v; want an empty list", result["errors"])
	}
}

// E16 (cap): with more than five post-commit failures the success answer
// carries five errors, as prod's errors[:5].
func TestDeleteDatasetsCapsTheReportedErrorsAtFive(t *testing.T) {
	service, _, world, _ := visionDeleteFixture(t, true)
	world.listed = nil
	for generation := int64(0); generation < 6; generation++ {
		name := visionCollection(t, visionTenant, visionKB, generation)
		world.listed = append(world.listed, name)
		world.fail["DELETE /collections/"+name] = true
	}
	result, code, err := service.DeleteDatasets(withDatasetTestContext(t.Context(), visionTenant, visionTenant), []string{visionKB}, false)
	if err != nil || code != common.CodeSuccess {
		t.Fatalf("DeleteDatasets = %v, %v, %v", result, code, err)
	}
	if errs, _ := result["errors"].([]string); len(errs) != 5 || len(world.drops()) != 6 {
		t.Fatalf("errors %d (%v), drop attempts %v; want 5 errors of 6 failed drops", len(errs), errs, world.drops())
	}
}
