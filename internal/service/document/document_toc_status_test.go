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

// TestDocumentStatusToggleLeavesTheTOCRowAvailableAfterDisableAndEnable pins the
// fork's behaviour (fork defect F-T-1): the status toggle writes available_int on
// every non-compiled row of the document, the TOC chunk included (it carries no
// compile_kwd), so a disable and a re-enable leave the TOC row at 1, retrievable
// beside the document's chunks, although it was created at 0. The compiled
// products follow the status as the toggle always did, and wiki staging rows are
// left alone.
func TestDocumentStatusToggleLeavesTheTOCRowAvailableAfterDisableAndEnable(t *testing.T) {
	seedVisionStatusDoc(t, true)
	engine := &tocToggleEngine{client: newVisionStatusEngine(t, &visionRecorder{}).client, rows: map[string]map[string]interface{}{
		"source-1": {"available_int": 1},
		"source-2": {"available_int": 1},
		"toc-1":    {"available_int": 0, "toc_kwd": "toc"},
		"tree-1":   {"available_int": 1, "compile_kwd": "tree"},
		"wiki-1":   {"available_int": 0, "compile_kwd": "wiki_page"},
	}}
	svc := testDocumentService(t)
	svc.docEngine = engine
	state := func() map[string]interface{} {
		out := map[string]interface{}{}
		for id, row := range engine.rows {
			out[id] = row["available_int"]
		}
		return out
	}
	toggle := func(status string) {
		t.Helper()
		if result, code, err := svc.BatchUpdateDocumentStatus(t.Context(), "tenant-1", "kb-1", status, []string{"doc-1"}); err != nil || code != common.CodeSuccess {
			t.Fatalf("toggle to %s: code %v err %v result %v", status, code, err, result)
		}
	}
	want := func(source, toc, tree, wiki int) map[string]interface{} {
		return map[string]interface{}{"source-1": source, "source-2": source, "toc-1": toc, "tree-1": tree, "wiki-1": wiki}
	}
	check := func(label string, expected map[string]interface{}) {
		t.Helper()
		for id, value := range expected {
			if got := state()[id]; got != value {
				t.Fatalf("%s: row %s available_int = %v, want %v (state %v)", label, id, got, value, state())
			}
		}
	}
	check("created", want(1, 0, 1, 0))
	toggle("0")
	check("disabled", want(0, 0, 0, 0))
	toggle("1")
	check("re-enabled", want(1, 1, 1, 0))
}
