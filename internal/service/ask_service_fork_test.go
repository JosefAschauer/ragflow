package service

import (
	"context"
	"errors"
	"strings"
	"testing"

	"ragflow/internal/dao"
	modelModule "ragflow/internal/entity/models"
	forkretrieval "ragflow/internal/forkquery/retrieval"
	"ragflow/internal/permission"
)

type refusingRetriever struct{ err error }

func (r refusingRetriever) RetrievalTest(context.Context, *RetrievalTestRequest) (*RetrievalTestResponse, error) {
	return nil, r.err
}

// Ask emits the fork refusal's own text (plan q1d3 v4 C2): the workers-off
// refusal, the mixed-set refusal and every refusal or failure of the fork
// retrieval (WP3 P15); every other retrieval error keeps upstream's generic
// text.
func TestAskServiceNamesTheForkRefusal(t *testing.T) {
	for _, tc := range []struct {
		err  error
		want string
	}{
		{dao.ErrForkRetrieval, dao.ErrForkRetrieval.Error()},
		{dao.ErrForkMixedRetrieval, dao.ErrForkMixedRetrieval.Error()},
		{&forkretrieval.Error{Refusal: true, Code: forkretrieval.RefuseTenantRerankID, ForkCode: 102,
			Message: "lab refused tenant_rerank_id: x"}, "lab refused tenant_rerank_id: x"},
		{&forkretrieval.Error{ForkCode: 100, Message: "lab failure worker_busy: y"}, "lab failure worker_busy: y"},
		{errors.New("engine down"), "retrieval failed"},
	} {
		svc := NewAskService(refusingRetriever{err: tc.err}, nil, 0, 0)
		var deltas []AskDelta
		for delta := range svc.Stream(permission.WithIdentity(t.Context(), "user-1", "user-1"), nil, "q", []string{"kb-fork"}) {
			deltas = append(deltas, delta)
		}
		if len(deltas) != 1 || deltas[0].Kind != AskDeltaError || deltas[0].Value != tc.want {
			t.Errorf("%v: deltas %+v, want one error %q", tc.err, deltas, tc.want)
		}
	}
}

// promptLLM answers a fixed text and records the system prompt.
type promptLLM struct {
	fakeStreamLLM
	system string
}

func (p *promptLLM) ChatStream(ctx context.Context, messages []modelModule.Message, config *modelModule.ChatConfig) (<-chan string, <-chan error, error) {
	for _, m := range messages {
		if m.Role == "system" {
			p.system, _ = m.Content.(string)
		}
	}
	return p.fakeStreamLLM.ChatStream(ctx, messages, config)
}

// P14: over a fork RetrievalTest answer (engine key names) Ask's references
// carry the document name and the fork's citation text, while the prompt
// reads the page text.
func TestAskOverForkChunks(t *testing.T) {
	ret := &fakeRetriever{result: &RetrievalTestResponse{
		Chunks: []map[string]interface{}{{"chunk_id": "c1", "content_with_weight": "page text",
			"cited_content_with_weight": "cited text", "doc_id": "d1", "docnm_kwd": "doc one", "kb_id": "kb-1"}},
		DocAggs: []map[string]interface{}{{"doc_id": "d1", "doc_name": "doc one", "count": int64(1)}},
	}}
	llm := &promptLLM{fakeStreamLLM: fakeStreamLLM{chunks: []string{"stub answer"}}}
	var final *AskDelta
	for _, d := range collect(NewAskService(ret, nil, 0, 0).Stream(t.Context(), llm, "q", []string{"kb-1"})) {
		if d.Kind == AskDeltaFinal {
			final = &d
		}
	}
	if final == nil || final.Value != "stub answer" {
		t.Fatalf("final %+v", final)
	}
	refs, _ := final.Refs.(map[string]interface{})
	chunks, _ := refs["chunks"].([]map[string]interface{})
	if len(chunks) != 1 || chunks[0]["content"] != "cited text" || chunks[0]["document_name"] != "doc one" {
		t.Errorf("references %+v", final.Refs)
	}
	if !strings.Contains(llm.system, "page text") || strings.Contains(llm.system, "cited text") {
		t.Errorf("system prompt %q", llm.system)
	}
}
