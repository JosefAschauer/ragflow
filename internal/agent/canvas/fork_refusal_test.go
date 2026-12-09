package canvas

import (
	"context"
	"encoding/json"
	"strings"
	"testing"

	agenttool "ragflow/internal/agent/tool"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	modelModule "ragflow/internal/entity/models"
	forkretrieval "ragflow/internal/forkquery/retrieval"
	"ragflow/internal/permission"

	// The component factory (see loop_semantics_test.go).
	_ "ragflow/internal/agent/component"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

type refusingRetrievalService struct{ calls int }

func (r *refusingRetrievalService) Search(context.Context, *gorm.DB, agenttool.RetrievalRequest) ([]agenttool.RetrievalChunk, error) {
	r.calls++
	return nil, dao.ErrForkRetrieval
}

func retrievalDSL() *Canvas {
	return &Canvas{
		Components: map[string]CanvasComponent{
			"begin": {
				Obj:        CanvasComponentObj{ComponentName: "Begin", Params: map[string]any{}},
				Downstream: []string{"retrieval"},
			},
			"retrieval": {
				Obj: CanvasComponentObj{
					ComponentName: "Retrieval",
					Params:        map[string]any{"kb_ids": []any{"kb-fork"}, "query": "{sys.query}", "top_n": 3},
				},
				Upstream: []string{"begin"},
			},
		},
	}
}

// A canvas with a Retrieval component over a fork-profile dataset, the query
// workers off (plan q1d3 v4 C6): the component returns the refusal as its error, the run ends there,
// and the Runner's terminal "error" event carries the name to the client (not
// the internal-error placeholder). Downstream components never run.
func TestCanvasRunCarriesTheForkRefusal(t *testing.T) {
	previous := agenttool.GetRetrievalService()
	refusing := &refusingRetrievalService{}
	agenttool.SetRetrievalService(refusing)
	t.Cleanup(func() { agenttool.SetRetrievalService(previous) })

	ctx := t.Context()
	cc, err := Compile(ctx, retrievalDSL())
	if err != nil {
		t.Fatalf("Compile: %v", err)
	}
	run := func(ctx context.Context, root map[string]any) (*CanvasState, error) {
		state := NewCanvasState("run-fork", "task-fork")
		state.Sys["tenant_id"] = "tenant-1"
		events, _ := root["__events__"].(chan RunEvent)
		_, err := cc.Workflow.Invoke(WithRunMeta(withState(ctx, state), &RunMeta{Events: events}), map[string]any{"query": "go"})
		return state, err
	}
	var terminal []RunEvent
	for ev := range NewRunner().Run(ctx, run, "canvas-fork", "session-fork", nil, map[string]any{}) {
		terminal = append(terminal, ev)
	}
	if refusing.calls != 1 {
		t.Fatalf("retrieval service called %d times", refusing.calls)
	}
	if len(terminal) == 0 || terminal[len(terminal)-1].Type != "error" {
		t.Fatalf("events %+v, want a terminal error event", terminal)
	}
	var last ErrorEvent
	if err := json.Unmarshal([]byte(terminal[len(terminal)-1].Data), &last); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(last.Message, dao.ErrForkRetrieval.Error()) || last.Kind == RunErrorKindInternal {
		t.Fatalf("terminal error %+v, want the named refusal", last)
	}
}

// servingForkRetrieval answers one engine-named chunk with a citation text.
type servingForkRetrieval struct{ calls int }

func (s *servingForkRetrieval) Retrieve(context.Context, forkretrieval.Request) (*forkretrieval.Result, error) {
	s.calls++
	return &forkretrieval.Result{Chunks: []map[string]any{{"chunk_id": "c1", "content_with_weight": "page text",
		"cited_content_with_weight": "cited text", "doc_id": "d1", "docnm_kwd": "doc one", "kb_id": "kb-fork"}}, Total: 1}, nil
}

// With the query workers the same canvas is served (WP3 P2): the production
// adapter sends the fork-profile dataset to the fork retrieval, the run ends
// without an error, and the canvas references carry the citation text.
func TestCanvasRunServesAForkDataset(t *testing.T) {
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	if err := db.AutoMigrate(&entity.Knowledgebase{}, &entity.ForkDatasetProfile{}, &entity.UserTenant{}); err != nil {
		t.Fatal(err)
	}
	valid := string(entity.StatusValid)
	for _, row := range []any{
		&entity.UserTenant{ID: "tenant-1-owner", UserID: "tenant-1", TenantID: "tenant-1", Role: "owner", InvitedBy: "tenant-1",
			Status: &valid},
		&entity.Knowledgebase{ID: "kb-fork", TenantID: "tenant-1", Name: "fork", EmbdID: "embed@x",
			Permission: string(entity.TenantPermissionMe), CreatedBy: "tenant-1", ParserID: string(entity.ParserTypeNaive),
			ParserConfig: entity.JSONMap{}, Status: &valid},
		&entity.ForkDatasetProfile{KbID: "kb-fork", Profile: "fork", ParserConfig: entity.JSONMap{}},
	} {
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	previousDB := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previousDB })
	refused := func() { t.Fatal("a fork retrieval resolved a model") }
	adapter := agenttool.NewNLPRetrievalAdapterFromDeps(nil, nil, agenttool.RetrievalModelConstructors{
		Embedding: func(context.Context, *entity.Knowledgebase) (*modelModule.EmbeddingModel, error) {
			refused()
			return nil, nil
		},
		Chat:   func(context.Context, string, string) (*modelModule.ChatModel, error) { refused(); return nil, nil },
		Rerank: func(context.Context, string, string) (*modelModule.RerankModel, error) { refused(); return nil, nil },
	}, nil)
	serving := &servingForkRetrieval{}
	adapter.SetForkRetrieval(serving)
	previous := agenttool.GetRetrievalService()
	agenttool.SetRetrievalService(adapter)
	t.Cleanup(func() { agenttool.SetRetrievalService(previous) })

	ctx := t.Context()
	cc, err := Compile(ctx, retrievalDSL())
	if err != nil {
		t.Fatalf("Compile: %v", err)
	}
	var final *CanvasState
	run := func(ctx context.Context, root map[string]any) (*CanvasState, error) {
		state := NewCanvasState("run-fork", "task-fork")
		state.Sys["tenant_id"] = "tenant-1"
		final = state
		events, _ := root["__events__"].(chan RunEvent)
		// The run's caller is the tenant's owner (a canvas without a stored
		// canvas id: no dependency row is read).
		ctx = permission.WithIdentity(ctx, "tenant-1", "tenant-1")
		_, err := cc.Workflow.Invoke(WithRunMeta(withState(ctx, state), &RunMeta{Events: events}), map[string]any{"query": "go"})
		return state, err
	}
	for ev := range NewRunner().Run(ctx, run, "canvas-fork", "session-fork", nil, map[string]any{}) {
		if ev.Type == "error" {
			t.Fatalf("error event %s", ev.Data)
		}
	}
	if serving.calls != 1 {
		t.Fatalf("fork retrieval called %d times", serving.calls)
	}
	chunks, _ := final.Retrieval["chunks"].([]any)
	if len(chunks) != 1 || chunks[0].(map[string]any)["content"] != "cited text" ||
		chunks[0].(map[string]any)["document_name"] != "doc one" {
		t.Errorf("canvas references %+v", final.Retrieval)
	}
}
