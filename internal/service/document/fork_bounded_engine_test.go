package document

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"slices"
	"strings"
	"sync"
	"testing"

	"ragflow/internal/engine/qdrant"
)

// boundedQdrant is a Qdrant server for the bounded engine, which the fork
// router hands a fork-profile dataset to. It holds no point; the tenant text
// collection exists when collectionExists is set. Any other request fails
// the test.
type boundedQdrant struct {
	mu     sync.Mutex
	routes []string
}

func (b *boundedQdrant) recorded() []string {
	b.mu.Lock()
	defer b.mu.Unlock()
	return append([]string(nil), b.routes...)
}

func boundedDocEngine(t *testing.T, collectionExists bool) (*qdrant.DocEngine, *boundedQdrant) {
	t.Helper()
	b := &boundedQdrant{}
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body, _ := io.ReadAll(r.Body)
		route := r.Method + " " + r.URL.Path
		b.mu.Lock()
		b.routes = append(b.routes, route+" "+string(body))
		b.mu.Unlock()
		var result any
		switch {
		case r.Method == http.MethodGet && strings.HasSuffix(r.URL.Path, "/exists"):
			result = map[string]any{"exists": collectionExists}
		case r.Method == http.MethodPost && strings.HasSuffix(r.URL.Path, "/points/scroll"):
			result = map[string]any{"points": []any{}, "next_page_offset": nil}
		case r.Method == http.MethodPost && strings.HasSuffix(r.URL.Path, "/points/delete"):
			result = map[string]any{"status": "completed"}
		default:
			t.Errorf("unexpected Qdrant request %s", route)
			w.WriteHeader(http.StatusInternalServerError)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(map[string]any{"status": "ok", "result": result})
	}))
	t.Cleanup(srv.Close)
	client, err := qdrant.NewClient(srv.URL, srv.Client())
	if err != nil {
		t.Fatal(err)
	}
	return qdrant.NewDocEngine(client, func(context.Context, string) error { return nil }), b
}

// RC-619: deleting a document of a fork-profile dataset resolves its compile
// variants through the bounded engine; that read must not fail the delete.
func TestDeleteDocumentFullOnTheBoundedEngine(t *testing.T) {
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertTestKB(t, "kb-1", "tenant-1", 1, 0, 0)
	insertTestDoc(t, "doc-1", "kb-1", 0, 0)
	svc := testDocumentService(t)
	svc.docEngine, _ = boundedDocEngine(t, false)

	if err := svc.deleteDocumentFull(t.Context(), "doc-1"); err != nil {
		t.Fatalf("deleteDocumentFull = %v; want nil", err)
	}
	if _, err := svc.documentDAO.GetByID(t.Context(), db, "doc-1"); err == nil {
		t.Fatal("document row survived the delete")
	}
}

func TestRemoveDocumentKeepFileOnTheBoundedEngine(t *testing.T) {
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertTestKB(t, "kb-1", "tenant-1", 1, 0, 0)
	insertTestDoc(t, "doc-1", "kb-1", 0, 0)
	svc := testDocumentService(t)
	svc.docEngine, _ = boundedDocEngine(t, false)

	if err := svc.RemoveDocumentKeepFile(t.Context(), "doc-1"); err != nil {
		t.Fatalf("RemoveDocumentKeepFile = %v; want nil", err)
	}
	if _, err := svc.documentDAO.GetByID(t.Context(), db, "doc-1"); err == nil {
		t.Fatal("document row survived the removal")
	}
}

// The re-parse clear reads the compile variants only when the dataset's
// collection exists (document_parse.go:502-512).
func TestClearParseResultsOnTheBoundedEngine(t *testing.T) {
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertTestKB(t, "kb-1", "tenant-1", 1, 0, 0)
	insertTestDoc(t, "doc-1", "kb-1", 0, 0)
	svc := testDocumentService(t)
	var server *boundedQdrant
	svc.docEngine, server = boundedDocEngine(t, true)
	doc, err := svc.documentDAO.GetByID(t.Context(), db, "doc-1")
	if err != nil {
		t.Fatal(err)
	}

	if err := svc.clearDocumentParseResults(t.Context(), doc, "tenant-1", "test"); err != nil {
		t.Fatalf("clearDocumentParseResults = %v; want nil", err)
	}
	// Only the compile-type read projects compilation_template_kind_kwd; the
	// source-chunk read and the delete verification scroll too.
	read := false
	for _, call := range server.recorded() {
		route, body, _ := strings.Cut(call, " {")
		if !strings.HasSuffix(route, "/points/scroll") {
			continue
		}
		var scroll struct {
			WithPayload []string `json:"with_payload"`
		}
		if err := json.Unmarshal([]byte("{"+body), &scroll); err == nil && slices.Contains(scroll.WithPayload, "compilation_template_kind_kwd") {
			read = true
		}
	}
	if !read {
		t.Fatalf("the clear did not read the compile types: %v", server.recorded())
	}
}
