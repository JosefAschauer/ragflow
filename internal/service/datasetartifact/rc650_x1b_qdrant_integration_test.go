//go:build integration

package datasetartifact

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
	"testing"
	"time"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/engine"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode"
)

// RC-650 X1b P1.3 on the lab's qdrant-go: the wiki page read and delete of the dataset-artifact service, on a
// service with no injected engine and the router the engine package builds installed as the process engine, over
// a fork-profile dataset. The compiled rows ("C") sit in the dataset collection
// chunks_ragflow_u7it<run>_<kb>; each cell also plants a decoy source row ("S") with the same id in the tenant
// collection ragflow_u7it<run>, where the fork store keeps its rows. C is planted through the router before the
// profile row exists (the upstream surface), S with raw HTTP. The endpoint and run id come from the runner
// (U7IT_QDRANT_URL, U7IT_RUN); the endpoint must be a private container address (never localhost:6333, which is
// production's Qdrant).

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

func x1bPage(id, kb, slug, body string) map[string]any {
	return map[string]any{"id": id, "doc_id": kb, "type_kwd": "wiki_page", "compile_kwd": "wiki", "page_type_kwd": "entity",
		"slug_kwd": "entity/" + slug, "available_int": 1, "md_with_weight": body}
}

// D7: the page body that only the full row carries is read back from the compile store.
func TestRC650X1BD7_WikiPageBodyReadsTheCompileStore(t *testing.T) {
	env := x1bSetup(t)
	const kb, id, slug = "x1bd7", "x1b-d7-page", "x1b-d7"
	env.dataset(kb)
	env.plantC(kb, x1bPage(id, kb, slug, "compiled body"))
	env.fork(kb)
	env.plantS(kb, x1bPage(id, kb, slug, "decoy body"))
	decoy := env.decoy(id)
	t.Cleanup(engine.InstallForIntegration(env.router))

	detail, err := NewDatasetArtifactService().GetWikiPage(context.Background(), env.tenant, kb, "entity", slug)
	if err != nil {
		t.Fatalf("GetWikiPage = %v, want nil", err)
	}
	if detail == nil {
		t.Fatal("GetWikiPage found no page, want the compiled page")
	}
	if detail.ContentMd != "compiled body" {
		t.Errorf("content = %q, want %q", detail.ContentMd, "compiled body")
	}
	env.assertDecoyUnchanged(id, decoy)
}

// D11: the page delete removes the compiled row, not the source row of the same id.
func TestRC650X1BD11_WikiPageDeleteHitsTheCompileStore(t *testing.T) {
	env := x1bSetup(t)
	const kb, id, slug = "x1bd11", "x1b-d11-page", "x1b-d11"
	env.dataset(kb)
	env.plantC(kb, x1bPage(id, kb, slug, "compiled body"))
	env.fork(kb)
	env.plantS(kb, x1bPage(id, kb, slug, "decoy body"))
	decoy := env.decoy(id)
	t.Cleanup(engine.InstallForIntegration(env.router))

	deleted, err := NewDatasetArtifactService().DeleteWikiPages(context.Background(), env.tenant, kb, []string{id})
	if err != nil {
		t.Fatalf("DeleteWikiPages = %v, want nil", err)
	}
	if !slices.Equal(deleted, []string{id}) {
		t.Errorf("deleted = %v, want [%s]", deleted, id)
	}
	env.assertGone(kb, id)
	env.assertDecoyUnchanged(id, decoy)
}
