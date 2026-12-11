//go:build integration

package document

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http"
	"os"
	"regexp"
	"slices"
	"sort"
	"testing"
	"time"

	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/engine"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/engine/types"
	"ragflow/internal/forkmode"
	"ragflow/internal/ingestion/knowledge_compile"
)

// U1 (RC-649 a0, rc649_fix_design_20261211.md §2.1) on the lab's qdrant-go:
// the re-parse cleanup's scan and delete shapes on the upstream ChunkStore
// (R1, through the lab router) and on the bounded fork engine (R2). Never
// localhost:6333, which is production's Qdrant.

var (
	rc649U7ITRun       = regexp.MustCompile(`^[a-z0-9]{8,24}$`)
	rc649ConformPrefix = regexp.MustCompile(`^ragflow_conformance_([a-z0-9]{12,24})$`)
)

// rc649QdrantDocIDs lists every row id of docID, hidden rows included.
func rc649QdrantDocIDs(t *testing.T, eng engine.DocEngine, base, kb, docID string) []string {
	t.Helper()
	res, err := eng.Search(context.Background(), &types.SearchRequest{
		IndexNames:         []string{base},
		KbIDs:              []string{kb},
		SelectFields:       []string{"id"},
		Filter:             map[string]any{"doc_id": []string{docID}},
		IncludeUnavailable: true,
		Limit:              1000,
	})
	if err != nil {
		t.Fatalf("scan %s: %v", docID, err)
	}
	var ids []string
	for _, c := range res.Chunks {
		if id, _ := c["id"].(string); id != "" {
			ids = append(ids, id)
		}
	}
	sort.Strings(ids)
	return ids
}

func rc649CleanupFixture(t *testing.T, tenant, kb string) (*DocumentService, *rc649Publisher, *gorm.DB) {
	t.Helper()
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertTestKB(t, kb, tenant, 2, 10, 5)
	insertTestDoc(t, "doc-1", kb, 10, 5)
	insertTestDoc(t, "doc-2", kb, 0, 1)
	pub := &rc649Publisher{log: &[]string{}}
	previous := knowledge_compile.DefaultPublisher()
	knowledge_compile.SetScheduler(pub)
	t.Cleanup(func() { knowledge_compile.SetScheduler(previous) })
	svc := testDocumentService(t)
	return svc, pub, db
}

// R1: an upstream-kind dataset on the lab router (the upstream ChunkStore).
// The document holds two source chunks, a visible tree row, a hidden wiki
// staging row, a legacy row (type_kwd only), a TOC row and a navigation row in
// the shape the nav service writes; another document holds a source chunk.
// After the cleanup no source, compiled or TOC row of the document is left,
// the other document is untouched, and one doc_deleted carries the variants
// of the seeded rows. The navigation row is reported, not asserted (its
// expected fate is open, see the U1 report).
func TestRC649R1CleanupOnTheUpstreamChunkStore(t *testing.T) {
	endpoint, run := os.Getenv("U7IT_QDRANT_URL"), os.Getenv("U7IT_RUN")
	if endpoint == "" && run == "" {
		t.Skip("U7IT_QDRANT_URL and U7IT_RUN are unset (the lab qdrant-go runner sets them)")
	}
	if !rc649U7ITRun.MatchString(run) {
		t.Fatalf("refusing run id %q", run)
	}
	tenant, kb := "u7it"+run, "rc649r1"
	base := "ragflow_" + tenant
	svc, pub, db := rc649CleanupFixture(t, tenant, kb)
	t.Cleanup(forkmode.Set(true))
	eng, err := engine.NewQdrantEngineForIntegration(endpoint, func() *gorm.DB { return db })
	if err != nil {
		t.Fatal(err)
	}
	ctx := context.Background()
	if exists, err := eng.ChunkStoreExists(ctx, base, kb); err != nil || exists {
		t.Fatalf("store %s/%s exists before the test: %v, %v", base, kb, exists, err)
	}
	if err := eng.CreateChunkStore(ctx, base, kb, 4, "naive", "English"); err != nil {
		t.Fatalf("create store: %v", err)
	}
	t.Cleanup(func() {
		if err := eng.DropChunkStore(context.Background(), base, kb); err != nil {
			t.Errorf("drop store %s/%s: %v", base, kb, err)
		}
	})
	vec := common.VectorColumnName(4)
	row := func(id, doc string, fields map[string]any) map[string]any {
		r := map[string]any{"id": id, "doc_id": doc, "kb_id": kb, "content_with_weight": "row " + id, vec: []float32{1, 0.5, 0.25, 0.125}}
		for k, v := range fields {
			r[k] = v
		}
		return r
	}
	rows := []map[string]any{
		row("rc649_s1", "doc-1", map[string]any{"available_int": 1}),
		row("rc649_s2", "doc-1", map[string]any{"available_int": 1}),
		row("rc649_tree", "doc-1", map[string]any{"available_int": 1, "compile_kwd": "tree", "scope_kwd": "doc"}),
		row("rc649_wiki", "doc-1", map[string]any{"available_int": 0, "compile_kwd": "wiki", "type_kwd": "wiki_page", "scope_kwd": "doc"}),
		row("rc649_legacy", "doc-1", map[string]any{"available_int": 1, "type_kwd": "wiki_page"}),
		row("rc649_toc", "doc-1", map[string]any{"available_int": 0, "toc_kwd": "toc"}),
		// datasetnav.go's nav_doc row: compile_kwd is the document's compile
		// kind, available_int 0, type_kwd nav_doc.
		row("rc649_nav", "doc-1", map[string]any{"available_int": 0, "compile_kwd": "wiki", "scope_kwd": "doc", "type_kwd": "nav_doc",
			"title_kwd": "Doc one", "parent_kwd": "cluster", "depth_int": 1, "doc_count_int": 1}),
		row("rc649_other", "doc-2", map[string]any{"available_int": 1}),
	}
	if _, err := eng.InsertChunks(ctx, rows, base, kb, ""); err != nil {
		t.Fatalf("seed rows: %v", err)
	}
	if got := rc649QdrantDocIDs(t, eng, base, kb, "doc-1"); len(got) != 7 {
		t.Fatalf("fixture: doc-1 rows = %v, want 7", got)
	}
	svc.docEngine = eng
	doc, err := svc.documentDAO.GetByID(ctx, db, "doc-1")
	if err != nil {
		t.Fatal(err)
	}
	if err := svc.clearParseResults(ctx, doc, tenant, taskTerminalMessageSuperseded, nil); err != nil {
		t.Fatalf("clearParseResults: %v", err)
	}
	left := rc649QdrantDocIDs(t, eng, base, kb, "doc-1")
	for _, id := range []string{"rc649_s1", "rc649_s2", "rc649_tree", "rc649_wiki", "rc649_legacy", "rc649_toc"} {
		if slices.Contains(left, id) {
			t.Errorf("doc-1 row %s survived the cleanup (left %v)", id, left)
		}
	}
	t.Logf("navigation row after the cleanup: present=%v (doc-1 rows left %v)", slices.Contains(left, "rc649_nav"), left)
	if other := rc649QdrantDocIDs(t, eng, base, kb, "doc-2"); !slices.Equal(other, []string{"rc649_other"}) {
		t.Errorf("doc-2 rows = %v, want [rc649_other] untouched", other)
	}
	if !slices.Equal(pub.events, []string{"doc-1/doc_deleted/tree,wiki"}) {
		t.Errorf("events = %v, want one doc_deleted with variants tree,wiki", pub.events)
	}
}

// R2: the bounded fork engine (qdrant.DocEngine, as the router sends a
// fork-profile dataset's calls to it) on a throwaway tenant text collection.
// The document holds a source chunk and a visible row with a compile_kwd (a
// hidden one is removed by the available_int 0 delete already); another
// document holds a source chunk. The cleanup's scan and delete shapes are
// accepted and no row of the document is left.
func TestRC649R2CleanupOnTheBoundedEngine(t *testing.T) {
	endpoint, prefix := os.Getenv("QDRANT_CONFORMANCE_ENDPOINT"), os.Getenv("QDRANT_CONFORMANCE_PREFIX")
	if endpoint == "" && prefix == "" {
		t.Skip("QDRANT_CONFORMANCE_ENDPOINT and QDRANT_CONFORMANCE_PREFIX are unset")
	}
	if endpoint != "http://qdrant-go:6333" || rc649ConformPrefix.FindStringSubmatch(prefix) == nil {
		t.Fatalf("refusing endpoint %q / prefix %q", endpoint, prefix)
	}
	// indexName is ragflow_<tenant>, so the tenant names the collection.
	tenant := prefix[len("ragflow_"):] + "_rc649r2"
	collection := "ragflow_" + tenant
	const kb = "rc649r2kb"
	svc, pub, db := rc649CleanupFixture(t, tenant, kb)
	httpClient := &http.Client{Timeout: 30 * time.Second}
	raw := func(method, path string, body any) int {
		t.Helper()
		data, _ := json.Marshal(body)
		if body == nil {
			data = nil
		}
		req, err := http.NewRequestWithContext(context.Background(), method, endpoint+path, bytes.NewReader(data))
		if err != nil {
			t.Fatal(err)
		}
		req.Header.Set("Content-Type", "application/json")
		resp, err := httpClient.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		resp.Body.Close()
		return resp.StatusCode
	}
	if code := raw(http.MethodGet, "/collections/"+collection, nil); code != http.StatusNotFound {
		t.Fatalf("collection %s answers %d before the test, want 404; nothing created", collection, code)
	}
	if code := raw(http.MethodPut, "/collections/"+collection, map[string]any{"vectors": map[string]any{"dense": map[string]any{"size": 2, "distance": "Cosine"}}}); code/100 != 2 {
		t.Fatalf("create %s = %d", collection, code)
	}
	t.Cleanup(func() {
		if code := raw(http.MethodDelete, "/collections/"+collection, nil); code/100 != 2 {
			t.Errorf("drop %s = %d", collection, code)
		}
	})
	var points []any
	for _, p := range []map[string]any{
		{"id": "rc649_s1", "doc_id": "doc-1", "available_int": 1},
		{"id": "rc649_compiled", "doc_id": "doc-1", "available_int": 1, "compile_kwd": "tree", "scope_kwd": "doc"},
		{"id": "rc649_other", "doc_id": "doc-2", "available_int": 1},
	} {
		id, err := qdrant.StorageID(p["id"])
		if err != nil {
			t.Fatal(err)
		}
		p["kb_id"] = kb
		p["content_with_weight"] = "row"
		points = append(points, map[string]any{"id": id, "vector": map[string]any{"dense": []float64{1, 0}}, "payload": p})
	}
	if code := raw(http.MethodPut, "/collections/"+collection+"/points?wait=true", map[string]any{"points": points}); code/100 != 2 {
		t.Fatalf("seed points = %d", code)
	}
	client, err := qdrant.NewClient(endpoint, httpClient)
	if err != nil {
		t.Fatal(err)
	}
	// The fence admits this throwaway collection; the server passes its own.
	eng := qdrant.NewDocEngine(client, func(context.Context, string) error { return nil })
	svc.docEngine = eng
	ctx := context.Background()
	doc, err := svc.documentDAO.GetByID(ctx, db, "doc-1")
	if err != nil {
		t.Fatal(err)
	}
	if err := svc.clearParseResults(ctx, doc, tenant, taskTerminalMessageSuperseded, nil); err != nil {
		t.Fatalf("clearParseResults on the bounded engine: %v", err)
	}
	if left := rc649QdrantDocIDs(t, eng, collection, kb, "doc-1"); len(left) != 0 {
		t.Errorf("doc-1 rows left = %v, want none", left)
	}
	if other := rc649QdrantDocIDs(t, eng, collection, kb, "doc-2"); !slices.Equal(other, []string{"rc649_other"}) {
		t.Errorf("doc-2 rows = %v, want [rc649_other] untouched", other)
	}
	if !slices.Equal(pub.events, []string{"doc-1/doc_deleted/tree"}) {
		t.Errorf("events = %v, want one doc_deleted with variant tree", pub.events)
	}
}
