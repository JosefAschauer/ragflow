package api

import (
	"testing"

	"ragflow/internal/agent/runtime"
	"ragflow/internal/agentic_rag"
	"ragflow/internal/dao"
	"ragflow/internal/forkmode/forkmodetest"
	"ragflow/internal/forkquery/retrieval/retrievaltest"
	"ragflow/internal/server/bootstrap"
	"ragflow/internal/service"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

// agentForkRanks is the worker's answer: one chunk of the fork dataset.
const agentForkRanks = `{"total":1,"chunks":[{"chunk_id":"c1","content_with_weight":"page text","doc_id":"d1",` +
	`"docnm_kwd":"doc-d1","kb_id":"kb-fork","similarity":0.5,"cited_content_with_weight":"cited text"}],` +
	`"doc_aggs":[{"doc_id":"d1","doc_name":"doc-d1","count":1}]}`

// R3-1: the retrieval service bootstrap registers for the agents (what the
// runtime registry answers, through the agentic-RAG bridge) is the owner the
// API mode gives the fork retrieval: an all-fork-profile dataset set reaches
// the gateway's route shell instead of ErrForkRetrieval.
func TestRegisteredAgentRetrievalServesForkDatasets(t *testing.T) {
	forkmodetest.On(t)
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	previousDB := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previousDB })
	shell, worker := retrievaltest.Seed(t, db, agentForkRanks, retrievaltest.Dataset{ID: "kb-fork", Docs: []string{"d1"}})

	retrieval := runtime.GetRetrievalService()
	memory := runtime.GetMemoryRetrievalService()
	grep := runtime.GetGrepService()
	bm25 := runtime.GetBm25Service()
	kg := agentic_rag.GetKgService()
	t.Cleanup(func() {
		runtime.SetRetrievalService(retrieval)
		runtime.SetMemoryRetrievalService(memory)
		runtime.SetGrepService(grep)
		runtime.SetBm25Service(bm25)
		agentic_rag.SetKgService(kg)
	})
	agents := &bootstrap.AgentServices{RetrievalAdapter: bootstrap.InitializeRetrievalServices(
		service.NewMetadataService(), service.NewMemoryService(nil, nil), service.NewModelFactory())}
	others := []*recordingOwner{{}, {}, {}}
	wireForkRetrievalEntries(&forkGateway{shell: shell}, agents, others[0], others[1], others[2])

	state := runtime.NewCanvasState("run-fork", "session-fork")
	state.Sys["user_id"] = retrievaltest.Tenant
	state.Sys["tenant_id"] = retrievaltest.Tenant
	chunks, err := runtime.GetRetrievalService().Search(runtime.WithState(t.Context(), state), nil,
		runtime.RetrievalRequest{Query: "q", DatasetIDs: []string{"kb-fork"}, TenantID: retrievaltest.Tenant})
	if err != nil || len(chunks) != 1 || chunks[0].ID != "c1" || worker.Calls() != 1 {
		t.Fatalf("registered agent retrieval of a fork dataset: chunks %+v, error %v, worker calls %d; "+
			"want the gateway's fork retrieval", chunks, err, worker.Calls())
	}
	for i, o := range others {
		if o.calls != 1 {
			t.Errorf("entry %d given the fork retrieval %d times", i, o.calls)
		}
	}
}
