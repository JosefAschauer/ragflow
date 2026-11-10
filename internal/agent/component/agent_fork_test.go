package component

import (
	"context"
	"io"
	"strings"
	"testing"

	"github.com/cloudwego/eino/components/model"
	"github.com/cloudwego/eino/compose"
	"github.com/cloudwego/eino/flow/agent/react"
	"github.com/cloudwego/eino/schema"
	"gorm.io/gorm"

	"ragflow/internal/agent/runtime"
	agenttool "ragflow/internal/agent/tool"
	"ragflow/internal/dao"
)

// refusingSearch is the retrieval service over a fork-profile dataset without
// the query workers: every search answers the adapter's named refusal.
type refusingSearch struct{ calls int }

func (r *refusingSearch) Search(context.Context, *gorm.DB, agenttool.RetrievalRequest) ([]agenttool.RetrievalChunk, error) {
	r.calls++
	return nil, dao.ErrForkRetrieval
}

// hybridSearchModel calls hybrid_search once, then answers.
type hybridSearchModel struct{ turn int }

func (m *hybridSearchModel) WithTools([]*schema.ToolInfo) (model.ToolCallingChatModel, error) {
	return m, nil
}

func (m *hybridSearchModel) message() *schema.Message {
	m.turn++
	if m.turn == 1 {
		return &schema.Message{Role: schema.Assistant, ToolCalls: []schema.ToolCall{{ID: "call-1", Type: "function",
			Function: schema.FunctionCall{Name: "hybrid_search", Arguments: `{"query":"herbs","kb_ids":["kb-fork"]}`}}}}
	}
	return &schema.Message{Role: schema.Assistant, Content: "answer without knowledge"}
}

func (m *hybridSearchModel) Generate(context.Context, []*schema.Message, ...model.Option) (*schema.Message, error) {
	return m.message(), nil
}

func (m *hybridSearchModel) Stream(context.Context, []*schema.Message, ...model.Option) (*schema.StreamReader[*schema.Message], error) {
	return schema.StreamReaderFromArray([]*schema.Message{m.message()}), nil
}

// An Agent whose hybrid_search tool is refused over a fork-profile dataset
// (plan q1d3 v4 C6; the query workers off): the tools node fails on the tool's named error, which is
// a node error, not one of the ReAct graph errors the component turns into
// its _ERROR output, so Agent.Invoke fails with the name and the canvas run
// ends there (its terminal error event carries the text, as for the
// Retrieval component). The model never receives a retrieval answer. The
// runner streams as runEinoReActAgent does.
func TestAgentHybridSearchCarriesTheForkRefusal(t *testing.T) {
	refusing := &refusingSearch{}
	previous := agenttool.GetRetrievalService()
	agenttool.SetRetrievalService(refusing)
	t.Cleanup(func() { agenttool.SetRetrievalService(previous) })
	mdl := &hybridSearchModel{}
	withAgentRunner(t, func(ctx context.Context, p AgentParam) (*schema.Message, error) {
		tools, err := buildAgentTools(ctx, p)
		if err != nil {
			return nil, err
		}
		agent, err := react.NewAgent(ctx, &react.AgentConfig{ToolCallingModel: mdl,
			ToolsConfig: compose.ToolsNodeConfig{Tools: tools}, StreamToolCallChecker: scanAllStreamForToolCall,
			MaxStep: p.MaxRounds*2 + 1})
		if err != nil {
			return nil, err
		}
		stream, err := agent.Stream(ctx, []*schema.Message{schema.UserMessage(p.UserPrompt)})
		if err != nil {
			return nil, err
		}
		defer stream.Close()
		var chunks []*schema.Message
		for {
			chunk, err := stream.Recv()
			if err == io.EOF {
				break
			}
			if err != nil {
				return nil, err
			}
			chunks = append(chunks, chunk)
		}
		return schema.ConcatMessages(chunks)
	})
	state := runtime.NewCanvasState("run-fork", "session-fork")
	state.Sys["tenant_id"] = "tenant-1"
	state.Sys["user_id"] = "tenant-1"
	ctx := runtime.WithState(t.Context(), state)
	c := NewAgentComponent(AgentParam{ModelID: "stub", MaxRounds: 2, Tools: []string{"hybrid_search"}})
	out, err := c.Invoke(ctx, nil, map[string]any{"user_prompt": "what helps with cold?"})
	if refusing.calls != 1 {
		t.Fatalf("retrieval service called %d times", refusing.calls)
	}
	if err == nil || !strings.Contains(err.Error(), dao.ErrForkRetrieval.Error()) || out != nil {
		t.Fatalf("Invoke: outputs %v, error %v; want the run to fail with the named refusal", out, err)
	}
	if mdl.turn != 1 {
		t.Errorf("model turns %d: the refused tool's answer reached the model", mdl.turn)
	}
}
