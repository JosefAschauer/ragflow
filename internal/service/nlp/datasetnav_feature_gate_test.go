package nlp

import (
	"context"
	"errors"
	"testing"

	"ragflow/internal/engine"
	"ragflow/internal/engine/types"
)

type navGateEngine struct {
	engine.DocEngine
	refuse   bool
	searches int
}

func (e *navGateEngine) GetType() string { return "qdrant" }

func (e *navGateEngine) RefuseDatasetFeature(_ context.Context, feature engine.DatasetFeature, kbIDs []string) error {
	if e.refuse {
		return &engine.DatasetFeatureRefusal{Feature: feature, DatasetID: kbIDs[0], Engine: "qdrant"}
	}
	return nil
}

func (e *navGateEngine) Search(context.Context, *types.SearchRequest) (*types.SearchResult, error) {
	e.searches++
	return &types.SearchResult{Chunks: []map[string]interface{}{}}, nil
}

// F4h, F4h2, F4f: navigation clusters and children with keywords over a
// dataset the engine does not serve the navigation field set for are refused
// by name with no search; without keywords both list; a served dataset with
// keywords is searched.
func TestNavKeywordSearchGate(t *testing.T) {
	entries := map[string]func(s *NavService, keywords string) error{
		"clusters": func(s *NavService, keywords string) error {
			_, _, err := s.ListClusters(context.Background(), "t1", "kb-up", keywords, 0, 10)
			return err
		},
		"children": func(s *NavService, keywords string) error {
			_, _, err := s.ListChildren(context.Background(), "t1", "kb-up", "c1", keywords, 0, 10)
			return err
		},
	}
	for name, run := range entries {
		t.Run(name, func(t *testing.T) {
			refusing := &navGateEngine{refuse: true}
			s := &NavService{engine: refusing}
			err := run(s, "alpha")
			var refusal *engine.DatasetFeatureRefusal
			if !errors.As(err, &refusal) || refusal.Feature != engine.FeatureNavKeywordSearch || refusing.searches != 0 {
				t.Fatalf("keywords: %v, searches %d; want the nav_keyword_search refusal and none", err, refusing.searches)
			}
			if err := run(s, ""); err != nil || refusing.searches == 0 {
				t.Fatalf("no keywords: %v, searches %d; want the listing", err, refusing.searches)
			}
			served := &navGateEngine{}
			if err := run(&NavService{engine: served}, "alpha"); err != nil || served.searches == 0 {
				t.Fatalf("served dataset: %v, searches %d", err, served.searches)
			}
		})
	}
}
