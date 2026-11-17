package service

import (
	"context"
	"errors"
	"testing"

	"ragflow/internal/engine"
	"ragflow/internal/engine/types"
	modelModule "ragflow/internal/entity/models"
	"ragflow/internal/permission"

	"gorm.io/gorm"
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

func admitAll(context.Context, *gorm.DB, []string) error { return nil }

func wantRefusal(t *testing.T, err error, feature engine.DatasetFeature, datasetID string) {
	t.Helper()
	var refusal *engine.DatasetFeatureRefusal
	if !errors.As(err, &refusal) || refusal.Feature != feature || refusal.DatasetID != datasetID {
		t.Fatalf("err = %v; want the %s refusal for %s", err, feature, datasetID)
	}
}

// F4a, F4b: a chat over an upstream dataset is refused before any model
// call: SQL retrieval when a dataset carries a field map, graph retrieval
// when use_kg is on. The pipeline has no model factory, so any model call
// would fail differently.
func TestAsyncChatRefusesUnservedFeaturesBeforeAnyModel(t *testing.T) {
	cases := map[string]struct {
		fieldMap bool
		useKG    bool
		feature  engine.DatasetFeature
	}{
		"text_to_sql":  {fieldMap: true, feature: engine.FeatureTextToSQL},
		"graph_search": {useKG: true, feature: engine.FeatureGraphSearch},
	}
	for name, c := range cases {
		t.Run(name, func(t *testing.T) {
			db := forkChatDB(t)
			if c.fieldMap {
				if err := db.Exec(`UPDATE knowledgebase SET parser_config = ? WHERE id = ?`, `{"field_map":{"a":"b"}}`, "kb-fork").Error; err != nil {
					t.Fatal(err)
				}
			}
			chat := forkDialog()
			if c.useKG {
				chat.PromptConfig["use_kg"] = true
			}
			gate := &gateEngine{refuse: map[string]bool{"kb-fork": true}}
			s := &ChatPipelineService{forkGuard: admitAll, featureEngine: gate}
			_, err := s.AsyncChat(permission.WithIdentity(t.Context(), "user-1", "user-1"), chat,
				[]map[string]interface{}{{"role": "user", "content": "hi"}}, true, nil)
			wantRefusal(t, err, c.feature, "kb-fork")
		})
	}
}

// F4f (chat): no refusal without a field map and without use_kg, and none
// for datasets the gate serves.
func TestChatFeatureGateAdmitsServedChats(t *testing.T) {
	forkChatDB(t)
	refusing := &gateEngine{refuse: map[string]bool{"kb-fork": true}}
	s := &ChatPipelineService{featureEngine: refusing}
	if err := s.refuseUnservedFeatures(t.Context(), forkDialog()); err != nil {
		t.Errorf("no field map, no use_kg: %v", err)
	}
	chat := forkDialog()
	chat.PromptConfig["use_kg"] = true
	if err := (&ChatPipelineService{featureEngine: &gateEngine{}}).refuseUnservedFeatures(t.Context(), chat); err != nil {
		t.Errorf("served dataset: %v", err)
	}
	// A predicate read error is returned, not read as "no field map".
	broken := errors.New("predicate read failed")
	if err := (&ChatPipelineService{featureEngine: erroringGate{err: broken}}).refuseUnservedFeatures(t.Context(), forkDialog()); !errors.Is(err, broken) {
		t.Errorf("gate read error = %v; want it returned", err)
	}
}

type erroringGate struct {
	engine.DocEngine
	err error
}

func (g erroringGate) RefuseDatasetFeature(context.Context, engine.DatasetFeature, []string) error {
	return g.err
}

// F4c: deep research with use_kg over an upstream dataset is refused before
// its first step; without use_kg the gate is not asked.
func TestDeepResearchRefusesGraphSearchFirst(t *testing.T) {
	modelName := "fake-model"
	gate := &gateEngine{refuse: map[string]bool{"kb-up": true}}
	steps := 0
	dr := NewDeepResearcher(&modelModule.ChatModel{ModelName: &modelName}, map[string]interface{}{"use_kg": true},
		nil, false, gate, []string{"kb-up"}, []string{"t"}, nil)
	err := dr.Research(t.Context(), map[string]interface{}{}, "q", "q", func(string) { steps++ })
	wantRefusal(t, err, engine.FeatureGraphSearch, "kb-up")
	if steps != 0 {
		t.Errorf("research started (%d callbacks) before the refusal", steps)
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
