package document

import (
	"context"
	"sort"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/engine/types"
)

// tocToggleEngine is a text store with state: Search lists the document's rows
// without an availability filter (as the Qdrant doc engine does) and UpdateChunks
// writes available_int on the ids it is given.
type tocToggleEngine struct {
	fakeChatDocEngine
	client *qdrant.Client
	rows   map[string]map[string]interface{}
}

func (e *tocToggleEngine) VisionStore() *qdrant.Client { return e.client }

func (e *tocToggleEngine) Search(_ context.Context, req *types.SearchRequest) (*types.SearchResult, error) {
	ids := make([]string, 0, len(e.rows))
	for id := range e.rows {
		ids = append(ids, id)
	}
	sort.Strings(ids)
	chunks := make([]map[string]interface{}, 0, len(ids))
	for _, id := range ids {
		row := map[string]interface{}{"id": id}
		for _, field := range req.SelectFields {
			if value, ok := e.rows[id][field]; ok {
				row[field] = value
			}
		}
		chunks = append(chunks, row)
	}
	return &types.SearchResult{Chunks: chunks, Total: int64(len(chunks))}, nil
}

func (e *tocToggleEngine) UpdateChunks(_ context.Context, condition map[string]interface{}, newValue map[string]interface{}, _, _ string) error {
	for _, id := range condition["id"].([]string) {
		e.rows[id]["available_int"] = newValue["available_int"]
	}
	return nil
}

// TestDocumentStatusToggleLeavesTheTOCRowAlone pins the fork's toggle rule
// (document_api_service.DOCUMENT_TOGGLE_EXCLUDED_FIELDS): a row with a
// non-blank toc_kwd keeps the available_int 0 it was created at through a
// disable and a re-enable. A blank or empty toc_kwd is no TOC row (an
// Infinity or Vastbase column defaults to an empty string).
// the status, and wiki staging rows are left alone.
func TestDocumentStatusToggleLeavesTheTOCRowAlone(t *testing.T) {
	seedVisionStatusDoc(t, true)
	engine := &tocToggleEngine{client: newVisionStatusEngine(t, &visionRecorder{}).client, rows: map[string]map[string]interface{}{
		"source-1":   {"available_int": 1},
		"source-2":   {"available_int": 1},
		"toc-1":      {"available_int": 0, "toc_kwd": "toc"},
		"toc-list":   {"available_int": 0, "toc_kwd": []any{"toc"}},
		"toc-slice":  {"available_int": 0, "toc_kwd": []string{"toc"}},
		"space-toc":  {"available_int": 1, "toc_kwd": "  "},
		"blank-toc":  {"available_int": 1, "toc_kwd": ""},
		"empty-list": {"available_int": 1, "toc_kwd": []any{}},
		"null-toc":   {"available_int": 1, "toc_kwd": nil},
		"tree-1":     {"available_int": 1, "compile_kwd": "tree"},
		"wiki-1":     {"available_int": 0, "compile_kwd": "wiki_page"},
	}}
	svc := testDocumentService(t)
	svc.docEngine = engine
	toggle := func(status string) {
		t.Helper()
		if result, code, err := svc.BatchUpdateDocumentStatus(documentTestContextFor(t.Context(), "tenant-1"), "kb-1", status, []string{"doc-1"}); err != nil || code != common.CodeSuccess {
			t.Fatalf("toggle to %s: code %v err %v result %v", status, code, err, result)
		}
	}
	check := func(label string, follows int) {
		t.Helper()
		expected := map[string]interface{}{
			"source-1": follows, "source-2": follows, "blank-toc": follows, "empty-list": follows, "null-toc": follows, "space-toc": follows, "tree-1": follows,
			"toc-1": 0, "toc-list": 0, "toc-slice": 0, "wiki-1": 0,
		}
		for id, value := range expected {
			if got := engine.rows[id]["available_int"]; got != value {
				t.Fatalf("%s: row %s available_int = %v, want %v", label, id, got, value)
			}
		}
	}
	check("created", 1)
	toggle("0")
	check("disabled", 0)
	toggle("1")
	check("re-enabled", 1)
}
