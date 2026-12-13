//go:build integration

package knowledge_compile

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"net/http"
	"os"
	"reflect"
	"regexp"
	"slices"
	"sync"
	"testing"
	"time"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/engine"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode"
	kccommon "ragflow/internal/ingestion/component/knowledge_compiler/common"
)

// RC-650 X1b P1.3 on the lab's qdrant-go: the compile-side sites of the dataset-structure writer, the reader and
// the wiki stores driven through engine.CompileStore of the router the engine package builds, over a fork-profile
// dataset. The compiled rows ("C") sit in the dataset collection chunks_ragflow_u7it<run>_<kb>; each cell also
// plants a decoy source row ("S") with the same id in the tenant collection ragflow_u7it<run>, where the fork
// store keeps its rows, so a call the view sends to the wrong store meets S. C is planted through the router
// before the profile row exists (the upstream surface), S with raw HTTP (the bounded engine has no text-write
// fence here). The endpoint and run id come from the runner (U7IT_QDRANT_URL, U7IT_RUN); the endpoint must be a
// private container address (never localhost:6333, which is production's Qdrant).

var x1bRunPattern = regexp.MustCompile(`^[a-z0-9]{8,24}$`)

type x1bEnv struct {
	t           *testing.T
	endpoint    string
	tenant      string
	base        string
	db          *gorm.DB
	router      engine.DocEngine
	view        engine.DocEngine
	tenantReady bool
}

func x1bSetup(t *testing.T) *x1bEnv {
	t.Helper()
	endpoint, run := os.Getenv("U7IT_QDRANT_URL"), os.Getenv("U7IT_RUN")
	if endpoint == "" && run == "" {
		t.Skip("U7IT_QDRANT_URL and U7IT_RUN are unset (the lab qdrant-go runner sets them)")
	}
	if !x1bRunPattern.MatchString(run) {
		t.Fatalf("refusing run id %q", run)
	}
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	sqlDB, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	sqlDB.SetMaxOpenConns(1)
	if err := db.AutoMigrate(&entity.Knowledgebase{}, &entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(forkmode.Set(true))
	router, err := engine.NewQdrantEngineForIntegration(endpoint, func() *gorm.DB { return db })
	if err != nil {
		t.Fatal(err)
	}
	tenant := "u7it" + run
	return &x1bEnv{t: t, endpoint: endpoint, tenant: tenant, base: "ragflow_" + tenant, db: db,
		router: router, view: engine.CompileStore(router)}
}

func (e *x1bEnv) raw(method, path string, body any) (int, []byte) {
	e.t.Helper()
	var data []byte
	if body != nil {
		var err error
		if data, err = json.Marshal(body); err != nil {
			e.t.Fatal(err)
		}
	}
	req, err := http.NewRequestWithContext(context.Background(), method, e.endpoint+path, bytes.NewReader(data))
	if err != nil {
		e.t.Fatal(err)
	}
	req.Header.Set("Content-Type", "application/json")
	resp, err := (&http.Client{Timeout: 30 * time.Second}).Do(req)
	if err != nil {
		e.t.Fatal(err)
	}
	defer resp.Body.Close()
	out, err := io.ReadAll(resp.Body)
	if err != nil {
		e.t.Fatal(err)
	}
	return resp.StatusCode, out
}

// absent fails the test unless the collection answers 404, and drops it in the cleanup.
func (e *x1bEnv) absent(collection string) {
	e.t.Helper()
	if code, _ := e.raw(http.MethodGet, "/collections/"+collection, nil); code != http.StatusNotFound {
		e.t.Fatalf("collection %s answers %d before the test, want 404; nothing created", collection, code)
	}
	e.t.Cleanup(func() {
		if code, body := e.raw(http.MethodDelete, "/collections/"+collection, nil); code/100 != 2 && code != http.StatusNotFound {
			e.t.Errorf("drop %s = %d %s", collection, code, body)
		}
	})
}

func (e *x1bEnv) compile(kb string) string { return "chunks_" + e.base + "_" + kb }

// payload reads one point's payload by raw HTTP; nil when the collection or the point is absent.
func (e *x1bEnv) payload(collection, id string) map[string]any {
	e.t.Helper()
	sid, err := qdrant.StorageID(id)
	if err != nil {
		e.t.Fatal(err)
	}
	code, body := e.raw(http.MethodPost, "/collections/"+collection+"/points", map[string]any{"ids": []any{sid}, "with_payload": true})
	if code == http.StatusNotFound {
		return nil
	}
	if code/100 != 2 {
		e.t.Fatalf("read %s/%s = %d %s", collection, id, code, body)
	}
	var out struct {
		Result []struct {
			Payload map[string]any `json:"payload"`
		} `json:"result"`
	}
	if err := json.Unmarshal(body, &out); err != nil {
		e.t.Fatal(err)
	}
	if len(out.Result) == 0 {
		return nil
	}
	return out.Result[0].Payload
}

// dataset adds the dataset's knowledgebase row and refuses to start when its compile collection exists.
func (e *x1bEnv) dataset(kb string) {
	e.t.Helper()
	e.absent(e.compile(kb))
	valid := string(entity.StatusValid)
	if err := e.db.Create(&entity.Knowledgebase{ID: kb, TenantID: e.tenant, Name: kb, EmbdID: "embed@x",
		Permission: string(entity.TenantPermissionMe), CreatedBy: e.tenant, ParserID: string(entity.ParserTypeNaive),
		ParserConfig: entity.JSONMap{}, Status: &valid}).Error; err != nil {
		e.t.Fatal(err)
	}
}

// store creates the dataset's compile collection at size 2 through the router (the dataset has no profile row yet).
func (e *x1bEnv) store(kb string) {
	e.t.Helper()
	if err := e.router.CreateChunkStore(context.Background(), e.base, kb, 2, "naive", "English"); err != nil {
		e.t.Fatalf("create store: %v", err)
	}
}

// plantC writes compiled rows into the dataset's compile collection through the router.
func (e *x1bEnv) plantC(kb string, rows ...map[string]any) {
	e.t.Helper()
	e.store(kb)
	for _, row := range rows {
		if _, ok := row["q_2_vec"]; !ok {
			row["q_2_vec"] = []float64{1, 0.5}
		}
	}
	chunks := make([]map[string]interface{}, len(rows))
	for i, row := range rows {
		chunks[i] = row
	}
	if _, err := e.router.InsertChunks(context.Background(), chunks, e.base, kb, "English"); err != nil {
		e.t.Fatalf("plant compiled rows: %v", err)
	}
}

// fork makes the dataset fork kind: from here on the router sends its dataset verbs to the bounded engine.
func (e *x1bEnv) fork(kb string) {
	e.t.Helper()
	if err := e.db.Create(&entity.ForkDatasetProfile{KbID: kb, Profile: "fork", ParserConfig: entity.JSONMap{}}).Error; err != nil {
		e.t.Fatal(err)
	}
}

// plantS writes decoy source rows into the tenant collection with raw HTTP.
func (e *x1bEnv) plantS(kb string, rows ...map[string]any) {
	e.t.Helper()
	if !e.tenantReady {
		e.absent(e.base)
		if code, body := e.raw(http.MethodPut, "/collections/"+e.base, map[string]any{"vectors": map[string]any{"dense": map[string]any{"size": 2, "distance": "Cosine"}}}); code/100 != 2 {
			e.t.Fatalf("create %s = %d %s", e.base, code, body)
		}
		e.tenantReady = true
	}
	var points []any
	for _, row := range rows {
		id, _ := row["id"].(string)
		sid, err := qdrant.StorageID(id)
		if err != nil {
			e.t.Fatal(err)
		}
		payload := map[string]any{"kb_id": kb}
		for k, v := range row {
			payload[k] = v
		}
		points = append(points, map[string]any{"id": sid, "vector": map[string]any{"dense": []float64{1, 0}}, "payload": payload})
	}
	if code, body := e.raw(http.MethodPut, "/collections/"+e.base+"/points?wait=true", map[string]any{"points": points}); code/100 != 2 {
		e.t.Fatalf("plant decoy rows = %d %s", code, body)
	}
}

// decoy reads the decoy row S, which must exist before the action.
func (e *x1bEnv) decoy(id string) map[string]any {
	e.t.Helper()
	before := e.payload(e.base, id)
	if before == nil {
		e.t.Fatalf("decoy %s is absent before the action", id)
	}
	return before
}

func (e *x1bEnv) assertDecoyUnchanged(id string, before map[string]any) {
	e.t.Helper()
	if after := e.payload(e.base, id); !reflect.DeepEqual(before, after) {
		e.t.Errorf("decoy %s changed: before %v, after %v", id, before, after)
	}
}

func (e *x1bEnv) assertGone(kb, id string) {
	e.t.Helper()
	if got := e.payload(e.compile(kb), id); got != nil {
		e.t.Errorf("compiled row %s is still in the compile collection: %v", id, got)
	}
}

func (e *x1bEnv) writer() engineWriter {
	return engineWriter{
		eng:                 e.view,
		commitService:       &recordingPageCommitter{},
		pageVersionRecorder: silentPageHistory{},
		resolveLanguage:     func(context.Context, string) (string, error) { return "English", nil },
	}
}

func x1bStrings(v any) []string {
	var out []string
	switch typed := v.(type) {
	case []string:
		out = append(out, typed...)
	case []any:
		for _, item := range typed {
			s, _ := item.(string)
			out = append(out, s)
		}
	}
	return out
}

// A2: the reader's document-product read meets the compiled row, not the source row of the same document.
func TestRC650X1BA2_DocProductTypesReadTheCompileStore(t *testing.T) {
	env := x1bSetup(t)
	const kb, doc = "x1ba2", "x1b-a2-doc"
	env.dataset(kb)
	env.plantC(kb, map[string]any{"id": "x1b-a2-c", "doc_id": doc, "compile_kwd": "tree", "content_with_weight": "compiled tree body", "available_int": 1})
	env.fork(kb)
	env.plantS(kb, map[string]any{"id": "x1b-a2-s", "doc_id": doc, "compile_kwd": "mindmap", "content_with_weight": "decoy mindmap body", "available_int": 1})
	decoy := env.decoy("x1b-a2-s")

	out, err := engineReader{eng: env.view}.loadDocProductTypes(context.Background(), env.tenant, kb, []string{doc})
	if err != nil {
		t.Fatalf("loadDocProductTypes = %v, want nil", err)
	}
	got := out[doc]
	if len(got) != 1 || got[0].Variant != kccommon.VariantTree {
		t.Fatalf("products of %s = %v, want exactly the compiled %s product", doc, got, kccommon.VariantTree)
	}
	env.assertDecoyUnchanged("x1b-a2-s", decoy)
}

// A12: the wiki contribution delete removes the compiled state row, not the source row of the same id.
func TestRC650X1BA12_ContributionDeleteHitsTheCompileStore(t *testing.T) {
	env := x1bSetup(t)
	const kb, doc = "x1ba12", "x1b-a12-doc"
	env.dataset(kb)
	row, err := wikiContributionRow(kb, wikiDocumentContribution{DocumentID: doc})
	if err != nil {
		t.Fatal(err)
	}
	id, _ := row["id"].(string)
	env.plantC(kb, row)
	if env.payload(env.compile(kb), id) == nil {
		t.Fatal("fixture: the compiled contribution row is absent")
	}
	env.fork(kb)
	decoyRow := map[string]any{}
	for k, v := range row {
		decoyRow[k] = v
	}
	decoyRow["content_with_weight"] = "decoy contribution"
	env.plantS(kb, decoyRow)
	decoy := env.decoy(id)

	if err := (&engineWikiContributionStore{engine: env.view}).Delete(context.Background(), env.tenant, kb, doc); err != nil {
		t.Fatalf("Delete = %v, want nil", err)
	}
	env.assertGone(kb, id)
	env.assertDecoyUnchanged(id, decoy)
}

// A16: with no compile collection the map store creates it at its vector size; the router would answer the
// existence check from the tenant collection and skip the create.
func TestRC650X1BA16_MapStateCreatesTheCompileStore(t *testing.T) {
	env := x1bSetup(t)
	const kb, doc, key = "x1ba16", "x1b-a16-doc", "x1b-a16-key"
	env.dataset(kb)
	env.fork(kb)
	env.plantS(kb, map[string]any{"id": "x1b-a16-s", "doc_id": doc, "content_with_weight": "decoy source", "available_int": 1})
	decoy := env.decoy("x1b-a16-s")

	store := NewWikiMapVersionStoreWithVectorSizeResolver(env.db, env.view, func(context.Context) (int, error) { return 2, nil })
	active, ok := store.(kccommon.WikiMapActiveStateStore)
	if !ok {
		t.Fatalf("store %T has no active-state verbs", store)
	}
	err := active.PutWikiMapActiveState(context.Background(), kccommon.WikiMapActiveState{
		Key: key, TenantID: env.tenant, DatasetID: kb, DocumentID: doc, Payload: []byte(`{"plan":"x1b"}`)})
	if err != nil {
		t.Fatalf("PutWikiMapActiveState = %v, want nil", err)
	}
	code, body := env.raw(http.MethodGet, "/collections/"+env.compile(kb), nil)
	if code != http.StatusOK {
		t.Fatalf("compile collection answers %d, want 200 (created at size 2)", code)
	}
	var info struct {
		Result struct {
			Config struct {
				Params struct {
					Vectors map[string]struct {
						Size int `json:"size"`
					} `json:"vectors"`
				} `json:"params"`
			} `json:"config"`
		} `json:"result"`
	}
	if err := json.Unmarshal(body, &info); err != nil {
		t.Fatal(err)
	}
	if got := info.Result.Config.Params.Vectors["q_2_vec"].Size; got != 2 {
		t.Errorf("compile collection vectors = %v, want q_2_vec of size 2", info.Result.Config.Params.Vectors)
	}
	stored := env.payload(env.compile(kb), key)
	if stored == nil || stored["type_kwd"] != wikiMapActiveCompileKWD || stored["content_with_weight"] != `{"plan":"x1b"}` {
		t.Errorf("stored active state = %v, want the %s row", stored, wikiMapActiveCompileKWD)
	}
	env.assertDecoyUnchanged("x1b-a16-s", decoy)
}

// A25: the page body that only the full row carries is read back from the compile store.
func TestRC650X1BA25_PageContentReadsTheCompileStore(t *testing.T) {
	env := x1bSetup(t)
	const kb, id, slug = "x1ba25", "x1b-a25-page", "x1b-a25"
	env.dataset(kb)
	page := func(body string) map[string]any {
		return map[string]any{"id": id, "doc_id": kb, "type_kwd": "wiki_page", "compile_kwd": "wiki", "page_type_kwd": "entity",
			"slug_kwd": "entity/" + slug, "available_int": 1, "md_with_weight": body}
	}
	env.plantC(kb, page("compiled body"))
	env.fork(kb)
	env.plantS(kb, page("decoy body"))
	decoy := env.decoy(id)

	product := kccommon.Product{Variant: kccommon.VariantWiki, Meta: map[string]any{"kind": "page", "page_type": "entity", "slug": slug}}
	got, err := env.writer().loadWikiPageContent(context.Background(), env.tenant, kb, []kccommon.Product{product})
	if err != nil {
		t.Fatalf("loadWikiPageContent = %v, want nil", err)
	}
	key := "entity\x00" + slug
	if len(got) != 1 || got[key] != "compiled body" {
		t.Fatalf("page contents = %q, want exactly %q for the page", got, "compiled body")
	}
	env.assertDecoyUnchanged(id, decoy)
}

// A28: a structure merge removes the superseded compiled row, not the source row of the same id.
func TestRC650X1BA28_StructureMergeRemovesTheSupersededCompiledRow(t *testing.T) {
	env := x1bSetup(t)
	const kb = "x1ba28"
	env.dataset(kb)
	env.store(kb)
	first := StructureBucket{Name: "Alpha", Type: "old", Description: "alpha feeds beta", FromEntity: "Alpha", ToEntity: "Beta",
		RelationType: "feeds", CompileKwd: "graph", TemplateKind: "graph", TemplateID: "tpl-graph",
		SourceDocIDs: []string{"d1"}, Vector: []float32{1, 0.5}}
	second := first
	second.Type = "new"
	idOf := func(b StructureBucket) string {
		return datasetLevelStructureID(env.tenant, kb, structureTemplateIdentity(b.TemplateID, b.TemplateKind), b.Name, b.Type, b.CompileKwd, b.RelationType)
	}
	staleID, newID := idOf(first), idOf(second)
	if staleID == newID {
		t.Fatal("fixture: the two buckets share an id; no supersession")
	}
	plant := env.writer()
	plant.eng = env.router
	if err := plant.WriteMergedStructure(context.Background(), env.tenant, kb, []StructureBucket{first}); err != nil {
		t.Fatalf("plant the compiled structure row: %v", err)
	}
	staleRow := env.payload(env.compile(kb), staleID)
	if staleRow == nil {
		t.Fatal("fixture: the compiled structure row is absent")
	}
	env.fork(kb)
	decoyRow := map[string]any{}
	for k, v := range staleRow {
		decoyRow[k] = v
	}
	decoyRow["content_with_weight"] = `{"decoy":true}`
	env.plantS(kb, decoyRow)
	decoy := env.decoy(staleID)

	if err := env.writer().WriteMergedStructure(context.Background(), env.tenant, kb, []StructureBucket{second}); err != nil {
		t.Fatalf("WriteMergedStructure = %v, want nil", err)
	}
	env.assertGone(kb, staleID)
	if env.payload(env.compile(kb), newID) == nil {
		t.Errorf("the new structure row %s is not in the compile collection", newID)
	}
	env.assertDecoyUnchanged(staleID, decoy)
}

// A30: the ghost cleanup finds and removes the compiled entity row, not the source row of the same id.
func TestRC650X1BA30_GhostCleanupHitsTheCompileStore(t *testing.T) {
	env := x1bSetup(t)
	const kb, doc, id = "x1ba30", "x1b-a30-doc", "x1b-a30-entity"
	env.dataset(kb)
	entityRow := func(content string) map[string]any {
		return map[string]any{"id": id, "doc_id": kb, "compile_kwd": "graph", "type_kwd": "entity", "scope_kwd": "dataset",
			"available_int": 1, "source_doc_ids": []string{doc}, "content_with_weight": content}
	}
	env.plantC(kb, entityRow(`{"name":"ghost"}`))
	env.fork(kb)
	env.plantS(kb, entityRow(`{"decoy":true}`))
	decoy := env.decoy(id)

	if err := env.writer().DeleteStructureForDocs(context.Background(), env.tenant, kb, []string{doc}); err != nil {
		t.Fatalf("DeleteStructureForDocs = %v, want nil", err)
	}
	env.assertGone(kb, id)
	env.assertDecoyUnchanged(id, decoy)
}

// A36: the source strip finds and removes the compiled row whose last source went, not the source row of the same id.
func TestRC650X1BA36_StripRemovesTheCompiledRow(t *testing.T) {
	env := x1bSetup(t)
	const kb, doc, id = "x1ba36", "x1b-a36-doc", "x1b-a36-row"
	env.dataset(kb)
	mergedRow := func(content string) map[string]any {
		return map[string]any{"id": id, "doc_id": kb, "compile_kwd": "graph", "type_kwd": "entity", "scope_kwd": "dataset",
			"available_int": 1, "source_doc_ids": []string{doc}, "content_with_weight": content}
	}
	env.plantC(kb, mergedRow(`{"name":"merged"}`))
	env.fork(kb)
	env.plantS(kb, mergedRow(`{"decoy":true}`))
	decoy := env.decoy(id)

	if err := env.writer().StripMergedSources(context.Background(), env.tenant, kb, []string{doc}); err != nil {
		t.Fatalf("StripMergedSources = %v, want nil", err)
	}
	env.assertGone(kb, id)
	env.assertDecoyUnchanged(id, decoy)
}

// A37: the history row of a stripped compiled row is read back from the compile store, so it carries the compiled
// content and not the source row's.
func TestRC650X1BA37_StrippedRowIsReadBackFromTheCompileStore(t *testing.T) {
	env := x1bSetup(t)
	const kb, d, e, id = "x1ba37", "x1b-a37-d", "x1b-a37-e", "x1b-a37-row"
	env.dataset(kb)
	mergedRow := func(content string) map[string]any {
		return map[string]any{"id": id, "doc_id": kb, "compile_kwd": "graph", "type_kwd": "entity", "scope_kwd": "dataset",
			"available_int": 1, "source_doc_ids": []string{d, e}, "content_with_weight": content}
	}
	env.plantC(kb, mergedRow("compiled content"))
	env.fork(kb)
	env.plantS(kb, mergedRow("decoy content"))
	decoy := env.decoy(id)

	var mu sync.Mutex
	var recorded [][]map[string]any
	w := env.writer()
	w.artifactVersionRecorder = func(_ context.Context, _ string, _ int64, rows []map[string]any) error {
		mu.Lock()
		defer mu.Unlock()
		recorded = append(recorded, slices.Clone(rows))
		return nil
	}
	ctx := WithArtifactVersion(context.Background(), 1)
	if err := w.StripMergedSources(ctx, env.tenant, kb, []string{d}); err != nil {
		t.Fatalf("StripMergedSources = %v, want nil", err)
	}
	stored := env.payload(env.compile(kb), id)
	if stored == nil || !slices.Equal(x1bStrings(stored["source_doc_ids"]), []string{e}) {
		t.Errorf("compiled row = %v, want source_doc_ids [%s]", stored, e)
	}
	mu.Lock()
	defer mu.Unlock()
	if len(recorded) != 1 || len(recorded[0]) != 1 {
		t.Fatalf("recorded history batches = %v, want exactly one batch of one row", recorded)
	}
	row := recorded[0][0]
	if row["id"] != id || row["content_with_weight"] != "compiled content" || !slices.Equal(x1bStrings(row["source_doc_ids"]), []string{e}) {
		t.Errorf("recorded row = %v, want id %s, compiled content and source_doc_ids [%s]", row, id, e)
	}
	env.assertDecoyUnchanged(id, decoy)
}
