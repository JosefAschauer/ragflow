//go:build integration

package document

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"slices"
	"sort"
	"sync"
	"testing"
	"time"

	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/engine"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/engine/types"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode"
	"ragflow/internal/forksettings"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/storage"
)

// RC-650 X7 integration pins on the lab's qdrant-go (never localhost:6333,
// which is production's Qdrant): the document service's passes on a real router.
// A fork dataset's source rows sit in the tenant text collection (planted by
// raw HTTP, as R2 does, and deleted by the real purge); its compiled and
// generated rows sit in its own upstream ChunkStore collection, planted through
// the compile view. Each pin has its own dataset id; the tenant is "u7it"+run,
// so the gate's sweep removes what a failed pin leaves behind.

// x7Call is one recorded engine call.
type x7Call struct {
	who, verb string
	ids       []string
	cond      map[string]any
	fields    []string
}

type x7Rec struct {
	mu    sync.Mutex
	calls []x7Call
}

func (r *x7Rec) add(c x7Call) {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.calls = append(r.calls, c)
}

func (r *x7Rec) reset() {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.calls = nil
}

func (r *x7Rec) String() string {
	r.mu.Lock()
	defer r.mu.Unlock()
	var out []string
	for _, c := range r.calls {
		out = append(out, fmt.Sprintf("%s.%s ids=%v cond=%v fields=%v", c.who, c.verb, c.ids, c.cond, c.fields))
	}
	return fmt.Sprint(out)
}

// count counts the calls of verb (any caller when who is empty) that pred
// accepts (every call when pred is nil).
func (r *x7Rec) count(who, verb string, pred func(x7Call) bool) int {
	r.mu.Lock()
	defer r.mu.Unlock()
	n := 0
	for _, c := range r.calls {
		if c.verb == verb && (who == "" || c.who == who) && (pred == nil || pred(c)) {
			n++
		}
	}
	return n
}

// updatedIDs is the sorted set of ids the caller's UpdateChunks calls named.
func (r *x7Rec) updatedIDs(who string) []string {
	r.mu.Lock()
	defer r.mu.Unlock()
	seen := map[string]bool{}
	for _, c := range r.calls {
		if c.verb == "UpdateChunks" && c.who == who {
			for _, id := range c.ids {
				seen[id] = true
			}
		}
	}
	var out []string
	for id := range seen {
		out = append(out, id)
	}
	sort.Strings(out)
	return out
}

func x7Hidden(c x7Call) bool    { _, ok := c.cond["available_int"]; return ok }
func x7ByIDs(c x7Call) bool     { return len(c.ids) > 0 }
func x7Variants(c x7Call) bool  { return slices.Contains(c.fields, "compilation_template_kind_kwd") }
func x7ImageScan(c x7Call) bool { return slices.Contains(c.fields, "img_id") }

// x7Wrap records every chunk verb of the engine it wraps. It embeds the
// DocEngine interface, so it promotes that interface's methods and nothing else:
// the optional methods of the router are forwarded one by one (recRouter), which
// is what keeps "exactly the router's six" true.
type x7Wrap struct {
	engine.DocEngine
	who string
	rec *x7Rec
}

func (w *x7Wrap) tap(verb string, cond map[string]any, fields []string) {
	call := x7Call{who: w.who, verb: verb, cond: cond, fields: fields}
	if ids, ok := cond["id"].([]string); ok {
		call.ids = slices.Clone(ids)
	}
	w.rec.add(call)
}

func (w *x7Wrap) CreateChunkStore(ctx context.Context, baseName, datasetID string, vectorSize int, parserID, language string) error {
	w.tap("CreateChunkStore", nil, nil)
	return w.DocEngine.CreateChunkStore(ctx, baseName, datasetID, vectorSize, parserID, language)
}

func (w *x7Wrap) InsertChunks(ctx context.Context, chunks []map[string]interface{}, baseName, datasetID, language string) ([]string, error) {
	w.tap("InsertChunks", nil, nil)
	return w.DocEngine.InsertChunks(ctx, chunks, baseName, datasetID, language)
}

func (w *x7Wrap) UpdateChunks(ctx context.Context, condition, newValue map[string]interface{}, baseName, datasetID string) error {
	w.tap("UpdateChunks", condition, nil)
	return w.DocEngine.UpdateChunks(ctx, condition, newValue, baseName, datasetID)
}

func (w *x7Wrap) DeleteChunks(ctx context.Context, condition map[string]interface{}, baseName, datasetID string) (int64, error) {
	w.tap("DeleteChunks", condition, nil)
	return w.DocEngine.DeleteChunks(ctx, condition, baseName, datasetID)
}

func (w *x7Wrap) DropChunkStore(ctx context.Context, baseName, datasetID string) error {
	w.tap("DropChunkStore", nil, nil)
	return w.DocEngine.DropChunkStore(ctx, baseName, datasetID)
}

func (w *x7Wrap) ChunkStoreExists(ctx context.Context, baseName, datasetID string) (bool, error) {
	w.tap("ChunkStoreExists", nil, nil)
	return w.DocEngine.ChunkStoreExists(ctx, baseName, datasetID)
}

func (w *x7Wrap) Search(ctx context.Context, req *types.SearchRequest) (*types.SearchResult, error) {
	var fields []string
	if req != nil {
		fields = req.SelectFields
	}
	w.tap("Search", nil, fields)
	return w.DocEngine.Search(ctx, req)
}

func (w *x7Wrap) GetChunk(ctx context.Context, baseName, chunkID string, datasetIDs []string) (interface{}, error) {
	w.tap("GetChunk", nil, nil)
	return w.DocEngine.GetChunk(ctx, baseName, chunkID, datasetIDs)
}

// recRouter wraps the lab router and forwards exactly its six optional methods
// (forkQdrantRouter: DocumentChunksIndexed, ScrollAvailableIDs,
// DetachDocumentOwner, WipeVisualGraph, VisionStore, RefuseDatasetFeature).
type recRouter struct{ x7Wrap }

func (w *recRouter) DocumentChunksIndexed(ctx context.Context, baseName, datasetID, docID string) (bool, error) {
	return w.DocEngine.(interface {
		DocumentChunksIndexed(context.Context, string, string, string) (bool, error)
	}).DocumentChunksIndexed(ctx, baseName, datasetID, docID)
}

func (w *recRouter) ScrollAvailableIDs(ctx context.Context, collection, kbID string) ([]any, error) {
	return w.DocEngine.(interface {
		ScrollAvailableIDs(context.Context, string, string) ([]any, error)
	}).ScrollAvailableIDs(ctx, collection, kbID)
}

func (w *recRouter) DetachDocumentOwner(ctx context.Context, index, kbID, docID string) error {
	return w.DocEngine.(interface {
		DetachDocumentOwner(context.Context, string, string, string) error
	}).DetachDocumentOwner(ctx, index, kbID, docID)
}

func (w *recRouter) WipeVisualGraph(ctx context.Context, index, kbID string) error {
	return w.DocEngine.(interface {
		WipeVisualGraph(context.Context, string, string) error
	}).WipeVisualGraph(ctx, index, kbID)
}

func (w *recRouter) VisionStore() *qdrant.Client {
	return w.DocEngine.(interface{ VisionStore() *qdrant.Client }).VisionStore()
}

func (w *recRouter) RefuseDatasetFeature(ctx context.Context, feature engine.DatasetFeature, kbIDs []string) error {
	return w.DocEngine.(interface {
		RefuseDatasetFeature(context.Context, engine.DatasetFeature, []string) error
	}).RefuseDatasetFeature(ctx, feature, kbIDs)
}

// recView wraps the compile view and forwards its one optional method,
// RefuseDatasetFeature.
type recView struct{ x7Wrap }

func (w *recView) RefuseDatasetFeature(ctx context.Context, feature engine.DatasetFeature, kbIDs []string) error {
	return w.DocEngine.(interface {
		RefuseDatasetFeature(context.Context, engine.DatasetFeature, []string) error
	}).RefuseDatasetFeature(ctx, feature, kbIDs)
}

func newRecRouter(router engine.DocEngine, rec *x7Rec) *recRouter {
	return &recRouter{x7Wrap{DocEngine: router, who: "router", rec: rec}}
}

// x7IT is one pin's world: a dataset of the u7it tenant on the lab router.
type x7IT struct {
	t        *testing.T
	svc      *DocumentService
	db       *gorm.DB
	pub      *rc649Publisher
	bump     *rc649Bump
	router   engine.DocEngine
	view     engine.DocEngine
	rec      *x7Rec
	endpoint string
	tenant   string
	kb       string
	base     string
	fork     string // the tenant text collection of a fork dataset
	httpc    *http.Client
}

func newX7IT(t *testing.T, id string, fork bool) *x7IT {
	t.Helper()
	endpoint, run := os.Getenv("U7IT_QDRANT_URL"), os.Getenv("U7IT_RUN")
	if endpoint == "" && run == "" {
		t.Skip("U7IT_QDRANT_URL and U7IT_RUN are unset (the lab qdrant-go runner sets them)")
	}
	if !rc649U7ITRun.MatchString(run) {
		t.Fatalf("refusing run id %q", run)
	}
	tenant, kb := "u7it"+run, "x7"+id
	svc, pub, db := rc649CleanupFixture(t, tenant, kb)
	t.Cleanup(forkmode.Set(true))
	if fork {
		if err := db.Create(&entity.ForkDatasetProfile{KbID: kb, Profile: entity.ForkProfileV1}).Error; err != nil {
			t.Fatal(err)
		}
	}
	// The bounded engine's text writes are admitted for this throwaway
	// tenant, as R2's fence does; the server passes its own.
	router, err := engine.NewQdrantEngineForIntegrationFenced(endpoint, func() *gorm.DB { return db }, func(context.Context, string) error { return nil })
	if err != nil {
		t.Fatal(err)
	}
	x := &x7IT{t: t, svc: svc, db: db, pub: pub, bump: &rc649Bump{log: &[]string{}}, router: router, view: engine.CompileStore(router),
		rec: &x7Rec{}, endpoint: endpoint, tenant: tenant, kb: kb, base: "ragflow_" + tenant, fork: "ragflow_" + tenant, httpc: &http.Client{Timeout: 30 * time.Second}}
	x.bump.install(t)
	svc.docEngine = router
	if fork {
		x.seedLeaseAndPurge()
	}
	ctx := context.Background()
	if exists, err := x.view.ChunkStoreExists(ctx, x.base, kb); err != nil || exists {
		t.Fatalf("store %s/%s exists before the test: %v, %v", x.base, kb, exists, err)
	}
	t.Cleanup(func() {
		exists, err := x.view.ChunkStoreExists(context.Background(), x.base, kb)
		if err != nil {
			t.Errorf("check store %s/%s: %v", x.base, kb, err)
			return
		}
		if exists {
			if err := x.view.DropChunkStore(context.Background(), x.base, kb); err != nil {
				t.Errorf("drop store %s/%s: %v", x.base, kb, err)
			}
		}
	})
	return x
}

// seedLeaseAndPurge makes the guards of a fork document real on the lab router:
// in-memory run leases and fence, and the engine purger on the bare router, so
// the purge deletes the fork store's rows. Neither the run lease nor the fence
// is X7's concern.
func (x *x7IT) seedLeaseAndPurge() {
	x.t.Helper()
	useExclusiveRunLocks(x.t)
	objects := newFakeUploadStorage()
	fence := useHeldVGFence(x.t, x.db, objects)
	fence.held = false
	detach := &testVGFence{}
	previousDetach, previousPurgers := forkrun.VGDetachLocks, forkrun.Purgers
	x.t.Cleanup(func() { forkrun.VGDetachLocks, forkrun.Purgers = previousDetach, previousPurgers })
	forkrun.VGDetachLocks = func(string, string) (forkrun.Lock, error) { return testVGFenceLock{fence: detach}, nil }
	forkrun.Purgers = func() (forkrun.Purger, error) {
		return forkrun.EnginePurger{DB: x.db, Engine: x.router, Objects: objects}, nil
	}
}

func (x *x7IT) raw(method, path string, body any) int {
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
	resp.Body.Close()
	return resp.StatusCode
}

// createFork makes the tenant text collection of the fork dataset.
func (x *x7IT) createFork() {
	x.t.Helper()
	if code := x.raw(http.MethodGet, "/collections/"+x.fork, nil); code != http.StatusNotFound {
		x.t.Fatalf("collection %s answers %d before the test, want 404; nothing created", x.fork, code)
	}
	if code := x.raw(http.MethodPut, "/collections/"+x.fork, map[string]any{"vectors": map[string]any{"dense": map[string]any{"size": 2, "distance": "Cosine"}}}); code/100 != 2 {
		x.t.Fatalf("create %s = %d", x.fork, code)
	}
	x.t.Cleanup(func() {
		if code := x.raw(http.MethodDelete, "/collections/"+x.fork, nil); code/100 != 2 {
			x.t.Errorf("drop %s = %d", x.fork, code)
		}
	})
}

// seedFork plants source rows of the fork store by raw HTTP.
func (x *x7IT) seedFork(rows ...map[string]any) {
	x.t.Helper()
	var points []any
	for _, p := range rows {
		id, err := qdrant.StorageID(p["id"])
		if err != nil {
			x.t.Fatal(err)
		}
		p["kb_id"] = x.kb
		p["content_with_weight"] = "row " + fmt.Sprint(p["id"])
		points = append(points, map[string]any{"id": id, "vector": map[string]any{"dense": []float64{1, 0}}, "payload": p})
	}
	if code := x.raw(http.MethodPut, "/collections/"+x.fork+"/points?wait=true", map[string]any{"points": points}); code/100 != 2 {
		x.t.Fatalf("seed fork points = %d", code)
	}
}

// seedCompile creates the dataset's compile collection if need be and writes
// rows through the view.
func (x *x7IT) seedCompile(rows ...map[string]any) {
	x.t.Helper()
	ctx := context.Background()
	if exists, err := x.view.ChunkStoreExists(ctx, x.base, x.kb); err != nil {
		x.t.Fatal(err)
	} else if !exists {
		if err := x.view.CreateChunkStore(ctx, x.base, x.kb, 4, "naive", "English"); err != nil {
			x.t.Fatalf("create the compile store: %v", err)
		}
	}
	vec := common.VectorColumnName(4)
	for _, row := range rows {
		row["kb_id"] = x.kb
		row["content_with_weight"] = "row " + fmt.Sprint(row["id"])
		row[vec] = []float32{1, 0.5, 0.25, 0.125}
	}
	if _, err := x.view.InsertChunks(ctx, rows, x.base, x.kb, ""); err != nil {
		x.t.Fatalf("seed compile rows: %v", err)
	}
}

func (x *x7IT) compileExists() bool {
	x.t.Helper()
	exists, err := x.view.ChunkStoreExists(context.Background(), x.base, x.kb)
	if err != nil {
		x.t.Fatal(err)
	}
	return exists
}

// ids lists the ids of a document's rows (hidden included) in a store.
func (x *x7IT) ids(store engine.DocEngine, docID string) []string {
	x.t.Helper()
	return rc649QdrantDocIDs(x.t, store, x.base, x.kb, docID)
}

// avail maps a document's row ids to their available_int in a store.
func (x *x7IT) avail(store engine.DocEngine, docID string) map[string]string {
	x.t.Helper()
	res, err := store.Search(context.Background(), &types.SearchRequest{IndexNames: []string{x.base}, KbIDs: []string{x.kb},
		SelectFields: []string{"id", "available_int"}, Filter: map[string]any{"doc_id": []string{docID}}, IncludeUnavailable: true, Limit: 1000})
	if err != nil {
		x.t.Fatalf("scan %s: %v", docID, err)
	}
	out := map[string]string{}
	for _, c := range res.Chunks {
		out[fmt.Sprint(c["id"])] = fmt.Sprint(c["available_int"])
	}
	return out
}

// record puts the recording router in the service and routes compileStoreOf
// through the recording view of that router (K11).
func (x *x7IT) record() {
	x.t.Helper()
	x.svc.docEngine = newRecRouter(x.router, x.rec)
	swapCompileStore(x.t, func(e engine.DocEngine) engine.DocEngine {
		if w, ok := e.(*recRouter); ok {
			return &recView{x7Wrap{DocEngine: engine.CompileStore(w.DocEngine), who: "view", rec: w.rec}}
		}
		return engine.CompileStore(e)
	})
}

func (x *x7IT) events(want ...string) {
	x.t.Helper()
	if !slices.Equal(x.pub.events, want) {
		x.t.Errorf("events %v, want %v", x.pub.events, want)
	}
}

func (x *x7IT) clear() error {
	x.t.Helper()
	doc, err := x.svc.documentDAO.GetByID(context.Background(), x.db, "doc-1")
	if err != nil {
		x.t.Fatal(err)
	}
	return x.svc.clearParseResults(context.Background(), doc, x.tenant, taskTerminalMessageSuperseded, nil)
}

func x7Row(id, doc string, available int, fields map[string]any) map[string]any {
	row := map[string]any{"id": id, "doc_id": doc, "available_int": available}
	for k, v := range fields {
		row[k] = v
	}
	return row
}

// compiledRows are a document's compile-store rows: a visible tree row, a hidden
// wiki staging row and a hidden nav_doc leaf.
func x7CompiledRows(prefix, doc string) []map[string]any {
	return []map[string]any{
		x7Row(prefix+"-tree", doc, 1, map[string]any{"compile_kwd": "tree", "scope_kwd": "doc"}),
		x7Row(prefix+"-wiki", doc, 0, map[string]any{"compile_kwd": "wiki", "type_kwd": "wiki_page", "scope_kwd": "doc"}),
		x7Row(prefix+"-nav", doc, 0, map[string]any{"compile_kwd": "wiki", "type_kwd": "nav_doc", "scope_kwd": "doc",
			"title_kwd": "Doc one", "parent_kwd": "cluster", "depth_int": 1, "doc_count_int": 1}),
	}
}

// P7.1: a re-parse of a fork document clears both stores: the compile rows (the
// variants come from there) and the fork rows (the real purge); another
// document's compile row stays; one doc_deleted; two bumps.
func TestRC650X7P71_ReparseClearsBothStores(t *testing.T) {
	x := newX7IT(t, "p71", true)
	x.createFork()
	x.seedFork(x7Row("x71-s1", "doc-1", 1, nil), x7Row("x71-s2", "doc-1", 0, nil))
	x.seedCompile(append(x7CompiledRows("x71", "doc-1"), x7Row("x71-other", "doc-2", 1, map[string]any{"compile_kwd": "tree", "scope_kwd": "doc"}))...)
	x.record()
	if err := x.clear(); err != nil {
		t.Fatalf("clearParseResults: %v", err)
	}
	if got := x.ids(x.view, "doc-1"); len(got) != 0 {
		t.Errorf("compile rows of doc-1 after the clear %v, want none", got)
	}
	if got := x.ids(x.router, "doc-1"); len(got) != 0 {
		t.Errorf("fork rows of doc-1 after the clear %v, want none", got)
	}
	if got := x.ids(x.view, "doc-2"); !slices.Equal(got, []string{"x71-other"}) {
		t.Errorf("doc-2 compile rows %v, want [x71-other] untouched", got)
	}
	x.events("doc-1/doc_deleted/tree,wiki")
	if x.bump.calls != 2 {
		t.Errorf("bumps %d, want 2", x.bump.calls)
	}
	if n := x.rec.count("view", "Search", x7Variants); n != 1 {
		t.Errorf("variant reads on the compile view %d, want 1", n)
	}
	if n := x.rec.count("router", "Search", x7Variants); n != 0 {
		t.Errorf("variant reads on the router %d, want 0", n)
	}
}

// P7.2: a re-parse of a never-compiled fork document: no event, no error, the
// fork rows gone, and the compile collection is still absent.
func TestRC650X7P72_ReparseOfAnUncompiledDocument(t *testing.T) {
	x := newX7IT(t, "p72", true)
	x.createFork()
	x.seedFork(x7Row("x72-s1", "doc-1", 1, nil), x7Row("x72-s2", "doc-1", 0, nil))
	if err := x.clear(); err != nil {
		t.Fatalf("clearParseResults: %v", err)
	}
	if got := x.ids(x.router, "doc-1"); len(got) != 0 {
		t.Errorf("fork rows after the clear %v, want none", got)
	}
	x.events()
	if x.compileExists() {
		t.Error("the compile collection exists after the clear, want it absent")
	}
}

// P7.2d: a never-compiled fork document through the toggle, the reset and the
// delete: each succeeds, no event, and no compile collection is created.
func TestRC650X7P72d_NoCompileStoreIsCreated(t *testing.T) {
	x := newX7IT(t, "p72d", true)
	x.createFork()
	x.seedFork(x7Row("x72d-s1", "doc-1", 1, nil))
	ctx := context.Background()
	for _, available := range []int{0, 1} {
		if err := x.svc.updateDocumentChunkAvailability(ctx, x.tenant, x.kb, "doc-1", available); err != nil {
			t.Fatalf("toggle to %d: %v", available, err)
		}
	}
	if got := x.avail(x.router, "doc-1"); got["x72d-s1"] != "1" {
		t.Errorf("source row availability %v, want 1 after off and on", got)
	}
	e := x.resetEffects()
	if _, err := e.Reset(forksettings.Reset{}); err != nil {
		t.Fatalf("Reset: %v", err)
	}
	if got := x.ids(x.router, "doc-1"); len(got) != 0 {
		t.Errorf("fork rows after the reset %v, want none", got)
	}
	e.guard.Release()
	if err := x.svc.deleteDocumentFull(ctx, "doc-1"); err != nil {
		t.Fatalf("deleteDocumentFull: %v", err)
	}
	// The fake publisher ignores OnlyIfScheduled and records the document row
	// delete's doc_deleted with no variants (nothing was compiled); the real
	// scheduler's no-op for an unscheduled dataset is pinned by U7d D7.
	x.events("doc-1/doc_deleted/")
	if x.compileExists() {
		t.Error("the compile collection exists, want it absent")
	}
}

// resetEffects holds the document's lease as the PATCH does.
func (x *x7IT) resetEffects() *forkPatchEffects {
	x.t.Helper()
	purger, err := forkrun.Purgers()
	if err != nil {
		x.t.Fatal(err)
	}
	guard, err := forkrun.HoldGuard(context.Background(), purger, []forkrun.Target{{TenantID: x.tenant, KbID: x.kb, DocID: "doc-1"}})
	if err != nil {
		x.t.Fatal(err)
	}
	x.t.Cleanup(guard.Release)
	kb, err := x.svc.kbDAO.GetByID(context.Background(), x.db, x.kb)
	if err != nil {
		x.t.Fatal(err)
	}
	doc, err := x.svc.documentDAO.GetByID(context.Background(), x.db, "doc-1")
	if err != nil {
		x.t.Fatal(err)
	}
	return &forkPatchEffects{s: x.svc, ctx: context.Background(), kb: kb, doc: doc, guard: guard, checked: true}
}

func (x *x7IT) seedCompiledFork(prefix string) {
	x.t.Helper()
	x.createFork()
	x.seedFork(x7Row(prefix+"-s1", "doc-1", 1, nil), x7Row(prefix+"-s2", "doc-1", 0, nil))
	x.seedCompile(append(x7CompiledRows(prefix, "doc-1"), x7Row(prefix+"-other", "doc-2", 1, map[string]any{"compile_kwd": "tree", "scope_kwd": "doc"}))...)
}

// P7.3: the full delete of a compiled fork document clears both stores and
// publishes one doc_deleted with the compile store's variants.
func TestRC650X7P73_DeleteClearsBothStores(t *testing.T) {
	x := newX7IT(t, "p73", true)
	x.seedCompiledFork("x73")
	if err := x.svc.deleteDocumentFull(context.Background(), "doc-1"); err != nil {
		t.Fatalf("deleteDocumentFull: %v", err)
	}
	x.assertDeleted()
}

func (x *x7IT) assertDeleted() {
	x.t.Helper()
	if got := x.ids(x.view, "doc-1"); len(got) != 0 {
		x.t.Errorf("compile rows of doc-1 %v, want none", got)
	}
	if got := x.ids(x.router, "doc-1"); len(got) != 0 {
		x.t.Errorf("fork rows of doc-1 %v, want none", got)
	}
	if got := x.ids(x.view, "doc-2"); len(got) != 1 {
		x.t.Errorf("doc-2 compile rows %v, want its one row untouched", got)
	}
	x.events("doc-1/doc_deleted/tree,wiki")
}

// P7.4: RemoveDocumentKeepFile of the same document, as P7.3.
func TestRC650X7P74_RemoveKeepFileClearsBothStores(t *testing.T) {
	x := newX7IT(t, "p74", true)
	x.seedCompiledFork("x74")
	if err := x.svc.RemoveDocumentKeepFile(context.Background(), "doc-1"); err != nil {
		t.Fatalf("RemoveDocumentKeepFile: %v", err)
	}
	x.assertDeleted()
	if rc649DocRowKept(t) {
		t.Error("the document row is kept, want it removed")
	}
}

// P7.5: a fork Reset on a compiled document clears the compile store (one
// doc_deleted with its variants), the fork store (the purge), and resets the
// document.
func TestRC650X7P75_ResetClearsBothStores(t *testing.T) {
	x := newX7IT(t, "p75", true)
	x.seedCompiledFork("x75")
	e := x.resetEffects()
	if _, err := e.Reset(forksettings.Reset{}); err != nil {
		t.Fatalf("Reset: %v", err)
	}
	if got := x.ids(x.view, "doc-1"); len(got) != 0 {
		t.Errorf("compile rows of doc-1 %v, want none", got)
	}
	if got := x.ids(x.router, "doc-1"); len(got) != 0 {
		t.Errorf("fork rows of doc-1 %v, want none", got)
	}
	if got := x.ids(x.view, "doc-2"); len(got) != 1 {
		t.Errorf("doc-2 compile rows %v, want its one row untouched", got)
	}
	x.events("doc-1/doc_deleted/tree,wiki")
	doc, err := x.svc.documentDAO.GetByID(context.Background(), x.db, "doc-1")
	if err != nil || doc.Progress != 0 || doc.ChunkNum != 0 {
		t.Errorf("document %+v (%v), want it reset", doc, err)
	}
}

// P7.7: the generated delete (available_int 0) runs on the compile store only:
// the hidden wiki and nav rows go, the visible tree row stays, the fork store's
// hidden row is not touched, and the router received no call.
func TestRC650X7P77_GeneratedDeleteIsOnTheCompileStore(t *testing.T) {
	x := newX7IT(t, "p77", true)
	x.createFork()
	x.seedFork(x7Row("x77-hidden", "doc-1", 0, nil))
	x.seedCompile(x7CompiledRows("x77", "doc-1")...)
	x.record()
	if err := x.svc.deleteDocumentGeneratedChunks(context.Background(), x.tenant, x.kb, "doc-1"); err != nil {
		t.Fatalf("deleteDocumentGeneratedChunks: %v", err)
	}
	if got := x.ids(x.view, "doc-1"); !slices.Equal(got, []string{"x77-tree"}) {
		t.Errorf("compile rows %v, want only the visible tree row", got)
	}
	if got := x.ids(x.router, "doc-1"); !slices.Equal(got, []string{"x77-hidden"}) {
		t.Errorf("fork rows %v, want the hidden source row untouched", got)
	}
	if n := x.rec.count("router", "DeleteChunks", nil); n != 0 {
		t.Errorf("router deletes %d, want none", n)
	}
	if n := x.rec.count("view", "DeleteChunks", x7Hidden); n != 1 {
		t.Errorf("compile store generated deletes %d, want 1", n)
	}
}

// P7.8: the toggle loads and updates each store's own ids: the source row and
// the final compile row flip off and on, the wiki staging row never changes,
// and no compile id reaches the router (nor a fork id the view).
func TestRC650X7P78_ToggleUsesEachStoresOwnIDs(t *testing.T) {
	x := newX7IT(t, "p78", true)
	x.createFork()
	x.seedFork(x7Row("x78-src", "doc-1", 1, nil))
	x.seedCompile(x7Row("x78-tree", "doc-1", 1, map[string]any{"compile_kwd": "tree", "scope_kwd": "doc"}),
		x7Row("x78-wiki", "doc-1", 0, map[string]any{"compile_kwd": "wiki", "type_kwd": "wiki_page", "scope_kwd": "doc"}))
	x.record()
	ctx := context.Background()
	for _, step := range []struct {
		available                  int
		src, tree, wiki, wantState string
	}{{0, "0", "0", "0", "off"}, {1, "1", "1", "0", "on"}} {
		if err := x.svc.updateDocumentChunkAvailability(ctx, x.tenant, x.kb, "doc-1", step.available); err != nil {
			t.Fatalf("toggle %s: %v", step.wantState, err)
		}
		if got := x.avail(x.router, "doc-1")["x78-src"]; got != step.src {
			t.Errorf("%s: source row available_int %q, want %q", step.wantState, got, step.src)
		}
		compile := x.avail(x.view, "doc-1")
		if compile["x78-tree"] != step.tree || compile["x78-wiki"] != step.wiki {
			t.Errorf("%s: compile rows %v, want tree %q and wiki %q", step.wantState, compile, step.tree, step.wiki)
		}
	}
	if got := x.rec.updatedIDs("router"); !slices.Equal(got, []string{"x78-src"}) {
		t.Errorf("ids updated on the router %v, want only the source row", got)
	}
	if got := x.rec.updatedIDs("view"); !slices.Equal(got, []string{"x78-tree"}) {
		t.Errorf("ids updated on the compile view %v, want only the final compile row", got)
	}
}

// P7.10: an upstream-kind dataset on the router has one store: one gate, one
// variant read, one call per pass, and the outcome of R1.
func TestRC650X7P710_UpstreamDatasetHasOneStore(t *testing.T) {
	x := newX7IT(t, "p710", false)
	x.seedCompile(
		x7Row("x710-s1", "doc-1", 1, nil), x7Row("x710-s2", "doc-1", 1, nil),
		x7Row("x710-tree", "doc-1", 1, map[string]any{"compile_kwd": "tree", "scope_kwd": "doc"}),
		x7Row("x710-wiki", "doc-1", 0, map[string]any{"compile_kwd": "wiki", "type_kwd": "wiki_page", "scope_kwd": "doc"}),
		x7Row("x710-legacy", "doc-1", 1, map[string]any{"type_kwd": "wiki_page"}),
		x7Row("x710-toc", "doc-1", 0, map[string]any{"toc_kwd": "toc"}),
		x7Row("x710-nav", "doc-1", 0, map[string]any{"compile_kwd": "wiki", "type_kwd": "nav_doc", "scope_kwd": "doc"}),
		x7Row("x710-other", "doc-2", 1, nil))
	x.record()
	ctx := context.Background()

	if err := x.svc.updateDocumentChunkAvailability(ctx, x.tenant, x.kb, "doc-1", 0); err != nil {
		t.Fatalf("toggle: %v", err)
	}
	if n := x.rec.count("", "Search", func(c x7Call) bool { return len(c.fields) > 0 && slices.Contains(c.fields, "toc_kwd") }); n != 1 {
		t.Errorf("toggle id loads %d, want 1", n)
	}
	if n := x.rec.count("", "UpdateChunks", nil); n != 1 {
		t.Errorf("toggle updates %d, want 1", n)
	}
	// Back on, so the clear below meets the rows as R1 does.
	if err := x.svc.updateDocumentChunkAvailability(ctx, x.tenant, x.kb, "doc-1", 1); err != nil {
		t.Fatalf("toggle back on: %v", err)
	}
	x.rec.reset()
	// The images pass runs only with a storage backend.
	factory := storage.GetStorageFactory()
	previousStore := factory.GetStorage()
	factory.SetStorage(newFakeUploadStorage())
	t.Cleanup(func() { factory.SetStorage(previousStore) })

	if err := x.clear(); err != nil {
		t.Fatalf("clearParseResults: %v", err)
	}
	if left := x.ids(x.view, "doc-1"); len(left) != 0 {
		t.Errorf("doc-1 rows after the clear %v, want none", left)
	}
	if other := x.ids(x.view, "doc-2"); !slices.Equal(other, []string{"x710-other"}) {
		t.Errorf("doc-2 rows %v, want [x710-other] untouched", other)
	}
	x.events("doc-1/doc_deleted/tree,wiki")
	for _, c := range []struct {
		name, who, verb string
		pred            func(x7Call) bool
		want            int
	}{
		{"gates", "", "ChunkStoreExists", nil, 1},
		{"variant reads", "", "Search", x7Variants, 1},
		{"image scans", "", "Search", x7ImageScan, 1},
		{"compiled deletes", "view", "DeleteChunks", x7ByIDs, 1},
		{"generated deletes", "", "DeleteChunks", x7Hidden, 1},
		{"source deletes", "router", "DeleteChunks", x7ByIDs, 1},
	} {
		if n := x.rec.count(c.who, c.verb, c.pred); n != c.want {
			t.Errorf("%s: %d calls, want %d (calls: %s)", c.name, n, c.want, x.rec)
		}
	}
}

// P7.15k (L1): the recording wrappers expose the optional interfaces of what
// they wrap and no other: for each interface, recRouter satisfies it iff the
// router does and recView iff the real view does.
func TestRC650X7P715k_RecordingWrappersForwardTheOptionalInterfaces(t *testing.T) {
	endpoint, run := os.Getenv("U7IT_QDRANT_URL"), os.Getenv("U7IT_RUN")
	if endpoint == "" && run == "" {
		t.Skip("U7IT_QDRANT_URL and U7IT_RUN are unset (the lab qdrant-go runner sets them)")
	}
	router, err := engine.NewQdrantEngineForIntegration(endpoint, func() *gorm.DB { return nil })
	if err != nil {
		t.Fatal(err)
	}
	view := engine.CompileStore(router)
	rec := &x7Rec{}
	recR := engine.DocEngine(newRecRouter(router, rec))
	recV := engine.DocEngine(&recView{x7Wrap{DocEngine: view, who: "view", rec: rec}})
	interfaces := []struct {
		name         string
		has          func(engine.DocEngine) bool
		router, view bool
	}{
		{"DocumentChunksIndexed", func(e engine.DocEngine) bool { _, ok := e.(indexedChunkProbe); return ok }, true, false},
		{"ScrollAvailableIDs", func(e engine.DocEngine) bool {
			_, ok := e.(interface {
				ScrollAvailableIDs(context.Context, string, string) ([]any, error)
			})
			return ok
		}, true, false},
		{"DetachDocumentOwner", func(e engine.DocEngine) bool {
			_, ok := e.(interface {
				DetachDocumentOwner(context.Context, string, string, string) error
			})
			return ok
		}, true, false},
		{"WipeVisualGraph", func(e engine.DocEngine) bool {
			_, ok := e.(interface {
				WipeVisualGraph(context.Context, string, string) error
			})
			return ok
		}, true, false},
		{"VisionStore", func(e engine.DocEngine) bool { _, ok := e.(interface{ VisionStore() *qdrant.Client }); return ok }, true, false},
		{"RefuseDatasetFeature", func(e engine.DocEngine) bool {
			_, ok := e.(interface {
				RefuseDatasetFeature(context.Context, engine.DatasetFeature, []string) error
			})
			return ok
		}, true, true},
		{"engine.ChunkGrouper", func(e engine.DocEngine) bool { _, ok := e.(engine.ChunkGrouper); return ok }, false, false},
		{"types.RowWalker", func(e engine.DocEngine) bool { _, ok := e.(types.RowWalker); return ok }, false, false},
	}
	for _, i := range interfaces {
		if got := i.has(router); got != i.router {
			t.Errorf("%s: the router satisfies it = %v, want %v (the brief's list is stale)", i.name, got, i.router)
		}
		if got := i.has(view); got != i.view {
			t.Errorf("%s: the view satisfies it = %v, want %v (the brief's list is stale)", i.name, got, i.view)
		}
		if got, want := i.has(recR), i.has(router); got != want {
			t.Errorf("%s: recRouter satisfies it = %v, the router %v", i.name, got, want)
		}
		if got, want := i.has(recV), i.has(view); got != want {
			t.Errorf("%s: recView satisfies it = %v, the view %v", i.name, got, want)
		}
	}
}
