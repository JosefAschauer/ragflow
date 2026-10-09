package canvas

import (
	"context"
	"encoding/json"
	"strings"
	"testing"

	agenttool "ragflow/internal/agent/tool"
	"ragflow/internal/dao"

	// The component factory (see loop_semantics_test.go).
	_ "ragflow/internal/agent/component"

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

// A canvas with a Retrieval component over a fork-profile dataset (plan q1d3
// v4 C6): the component returns the refusal as its error, the run ends there,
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
