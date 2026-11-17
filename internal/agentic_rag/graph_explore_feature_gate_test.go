package agentic_rag

import (
	"context"
	"strings"
	"testing"

	"ragflow/internal/engine"
	enginetypes "ragflow/internal/engine/types"
)

type kgGateEngine struct {
	engine.DocEngine
	refuse   bool
	searches int
}

func (e *kgGateEngine) GetType() string { return "qdrant" }

func (e *kgGateEngine) RefuseDatasetFeature(_ context.Context, feature engine.DatasetFeature, kbIDs []string) error {
	if e.refuse {
		return &engine.DatasetFeatureRefusal{Feature: feature, DatasetID: kbIDs[0], Engine: "qdrant"}
	}
	return nil
}

func (e *kgGateEngine) Search(context.Context, *enginetypes.SearchRequest) (*enginetypes.SearchResult, error) {
	e.searches++
	return &enginetypes.SearchResult{Chunks: []map[string]interface{}{}}, nil
}

// F4g: graph_explore over a dataset the engine does not serve graph search
// for returns the named refusal as the tool's error with no engine search:
// with a seed vector and on the keyword fallback, unscoped and
// document-scoped. A served dataset reaches the walk (F4f).
func TestGraphExploreRefusesUnservedGraphSearch(t *testing.T) {
	encoders := map[string]func(context.Context, string, string) []float64{
		"seed vector":      func(context.Context, string, string) []float64 { return []float64{1, 0} },
		"keyword fallback": nil,
	}
	scopes := map[string]string{"unscoped": `{"query":"who"}`, "document-scoped": `{"query":"who","doc_scope":["d1"]}`}
	for encName, encoder := range encoders {
		for scopeName, args := range scopes {
			t.Run(encName+"/"+scopeName, func(t *testing.T) {
				eng := &kgGateEngine{refuse: true}
				adapter := NewKgAdapter(eng)
				adapter.seedEncoder = encoder
				installFakeKgService(t, adapter)
				tool := NewGraphExploreTool("t1", []string{"kb-up"})
				tool.docEngine = eng
				out, err := tool.InvokableRun(kgExploreContext(t), args)
				want := (&engine.DatasetFeatureRefusal{Feature: engine.FeatureGraphSearch, DatasetID: "kb-up", Engine: "qdrant"}).Error()
				if err != nil || !strings.Contains(out, want) || eng.searches != 0 {
					t.Fatalf("result %q, %v, searches %d; want the graph_search refusal and none", out, err, eng.searches)
				}
			})
		}
	}
	served := &kgGateEngine{}
	installFakeKgService(t, NewKgAdapter(served))
	tool := NewGraphExploreTool("t1", []string{"kb-up"})
	tool.docEngine = served
	if _, err := tool.InvokableRun(kgExploreContext(t), `{"query":"who"}`); err != nil || served.searches == 0 {
		t.Fatalf("served dataset: %v, searches %d; want the walk", err, served.searches)
	}
}
