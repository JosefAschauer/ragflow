package wikisearch

import (
	"context"
	"errors"
	"testing"

	"ragflow/internal/engine"
	"ragflow/internal/engine/types"
)

type wikiGateEngine struct {
	engine.DocEngine
	refuse   bool
	searches int
}

func (e *wikiGateEngine) RefuseDatasetFeature(_ context.Context, feature engine.DatasetFeature, kbIDs []string) error {
	if e.refuse {
		return &engine.DatasetFeatureRefusal{Feature: feature, DatasetID: kbIDs[0], Engine: "qdrant"}
	}
	return nil
}

func (e *wikiGateEngine) Search(context.Context, *types.SearchRequest) (*types.SearchResult, error) {
	e.searches++
	return &types.SearchResult{Chunks: []map[string]interface{}{}}, nil
}

// F4e (service), F4f: QueryPages returns the named refusal instead of an
// empty result and runs no search; a served dataset is searched.
func TestQueryPagesRefusesUnservedWikiSearch(t *testing.T) {
	refusing := &wikiGateEngine{refuse: true}
	_, err := NewEngineService(refusing).QueryPages(t.Context(), "t1", []string{"kb1"}, "alpha", "", 5)
	var refusal *engine.DatasetFeatureRefusal
	if !errors.As(err, &refusal) || refusal.Feature != engine.FeatureWikiSearch || refusing.searches != 0 {
		t.Fatalf("err = %v, searches %d; want the wiki_search refusal and none", err, refusing.searches)
	}
	served := &wikiGateEngine{}
	if _, err := NewEngineService(served).QueryPages(t.Context(), "t1", []string{"kb1"}, "alpha", "", 5); err != nil || served.searches != 1 {
		t.Fatalf("served: %v, searches %d", err, served.searches)
	}
}
