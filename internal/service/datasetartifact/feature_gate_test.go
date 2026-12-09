package datasetartifact

import (
	"context"
	"errors"
	"testing"

	"ragflow/internal/engine"
	"ragflow/internal/engine/types"
)

// gateEngine is a document engine whose dataset feature gate refuses every
// feature for the datasets in refuse and answers nil otherwise. It counts
// searches, so a refusal before any search shows.
type gateEngine struct {
	engine.DocEngine
	refuse    map[string]bool
	gateCalls []engine.DatasetFeature
	searches  int
}

func (e *gateEngine) GetType() string { return "qdrant" }

func (e *gateEngine) RefuseDatasetFeature(_ context.Context, feature engine.DatasetFeature, kbIDs []string) error {
	e.gateCalls = append(e.gateCalls, feature)
	for _, id := range kbIDs {
		if e.refuse[id] {
			return &engine.DatasetFeatureRefusal{Feature: feature, DatasetID: id, Engine: "qdrant"}
		}
	}
	return nil
}

func (e *gateEngine) Search(context.Context, *types.SearchRequest) (*types.SearchResult, error) {
	e.searches++
	return &types.SearchResult{Chunks: []map[string]interface{}{}}, nil
}

func wantRefusal(t *testing.T, err error, feature engine.DatasetFeature, datasetID string) {
	t.Helper()
	var refusal *engine.DatasetFeatureRefusal
	if !errors.As(err, &refusal) || refusal.Feature != feature || refusal.DatasetID != datasetID {
		t.Fatalf("err = %v; want the %s refusal for %s", err, feature, datasetID)
	}
}

// F4i, F4f: the wiki graph with keywords over an upstream dataset is refused
// before any search; without keywords the gate is not asked and the graph
// is listed; a served dataset with keywords passes the gate.
func TestWikiGraphKeywordSearchGate(t *testing.T) {
	gate := &gateEngine{refuse: map[string]bool{"kb-up": true}}
	s := &DatasetArtifactService{docEngine: gate}
	_, err := s.GetWikiGraph(t.Context(), "t", "kb-up", "alpha", nil)
	wantRefusal(t, err, engine.FeatureWikiGraphKeywordSearch, "kb-up")
	if gate.searches != 0 {
		t.Errorf("searches before the refusal: %d", gate.searches)
	}
	graph, err := s.GetWikiGraph(t.Context(), "t", "kb-up", "", nil)
	if err != nil || graph == nil || len(gate.gateCalls) != 1 || gate.searches == 0 {
		t.Errorf("keyword-less graph %v, %v (gate calls %v, searches %d); want it listed without the gate", graph, err, gate.gateCalls, gate.searches)
	}
}
