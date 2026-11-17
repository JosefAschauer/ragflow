package tool

import (
	"context"
	"encoding/json"
	"errors"
	"testing"

	"ragflow/internal/agent/runtime"
	"ragflow/internal/engine"
)

type wikiGateEngine struct {
	engine.DocEngine
	refuse bool
}

func (e wikiGateEngine) RefuseDatasetFeature(_ context.Context, feature engine.DatasetFeature, kbIDs []string) error {
	if e.refuse {
		return &engine.DatasetFeatureRefusal{Feature: feature, DatasetID: kbIDs[0], Engine: "qdrant"}
	}
	return nil
}

func runWikiTool(t *testing.T, gate engine.DocEngine, svc *fakeWikiService) (string, error) {
	t.Helper()
	state := runtime.NewCanvasState("run-1", "task-1")
	state.Sys["tenant_id"] = "t1"
	state.Sys["dataset_id"] = "kb1"
	tool := newWikiQueryToolWithService(svc)
	tool.docEngine = gate
	args, _ := json.Marshal(map[string]interface{}{"query": "alpha"})
	return tool.InvokableRun(runtime.WithState(t.Context(), state), string(args))
}

// F4e (tool): wiki_query over a dataset the engine does not serve wiki search
// for returns the named refusal as the tool's error, before AvailableFor
// could answer an empty result; a served dataset gets its pages.
func TestWikiQueryToolRefusesUnservedWikiSearch(t *testing.T) {
	svc := &fakeWikiService{available: map[string]bool{}}
	_, err := runWikiTool(t, wikiGateEngine{refuse: true}, svc)
	var refusal *engine.DatasetFeatureRefusal
	if !errors.As(err, &refusal) || refusal.Feature != engine.FeatureWikiSearch || refusal.DatasetID != "kb1" {
		t.Fatalf("err = %v; want the wiki_search refusal for kb1", err)
	}
	if svc.callCount != 0 {
		t.Fatalf("QueryPages ran %d times after the refusal", svc.callCount)
	}
	served := &fakeWikiService{available: map[string]bool{"kb1": true}, pages: func(string) []map[string]interface{} {
		return []map[string]interface{}{{"chunk_id": "c", "content_with_weight": "# Alpha", "doc_id": "kb1"}}
	}}
	out, err := runWikiTool(t, wikiGateEngine{}, served)
	if err != nil || served.callCount != 1 || out == "" {
		t.Fatalf("served dataset: %q, %v (QueryPages %d)", out, err, served.callCount)
	}
}
