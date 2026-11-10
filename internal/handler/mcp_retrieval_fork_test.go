package handler

import (
	"encoding/json"
	"errors"
	"testing"

	"ragflow/internal/dao"
	forkretrieval "ragflow/internal/forkquery/retrieval"
	"ragflow/internal/forkquery/retrieval/retrievaltest"
	"ragflow/internal/mcp"
	"ragflow/internal/permission"
	dataset "ragflow/internal/service/dataset"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

// The MCP retrieval tool searches through DatasetService.SearchDatasets: over
// fork datasets it is served by the fork retrieval with API names (WP3 P2c),
// over a set mixing a fork and a plain dataset it is refused by name (P4c).
func TestMCPRetrievalOverForkDatasets(t *testing.T) {
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	previous := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previous })
	ranks := `{"total":1,"chunks":[{"chunk_id":"c1","content_with_weight":"page text","doc_id":"d1","docnm_kwd":"doc-d1",` +
		`"kb_id":"kb-1","similarity":0.5}],"doc_aggs":[{"doc_id":"d1","doc_name":"doc-d1","count":1}]}`
	shell, worker := retrievaltest.Seed(t, db, ranks, retrievaltest.Dataset{ID: "kb-1", Docs: []string{"d1"}},
		retrievaltest.Dataset{ID: "kb-plain", Plain: true})
	svc := dataset.NewDatasetService()
	svc.SetForkRetrieval(forkretrieval.New(shell))
	ctx := permission.WithIdentity(t.Context(), retrievaltest.Tenant, retrievaltest.Tenant)

	out, err := mcpRetrieval(ctx, svc, mcp.RetrievalRequest{DatasetIDs: []string{"kb-1"}, Question: "q"})
	if err != nil {
		t.Fatal(err)
	}
	var result struct {
		Chunks []map[string]any `json:"chunks"`
	}
	if err := json.Unmarshal([]byte(out), &result); err != nil {
		t.Fatal(err)
	}
	if len(result.Chunks) != 1 || result.Chunks[0]["id"] != "c1" || result.Chunks[0]["content"] != "page text" ||
		result.Chunks[0]["document_id"] != "d1" || result.Chunks[0]["dataset_id"] != "kb-1" || worker.Calls() != 1 {
		t.Errorf("result %s, worker calls %d", out, worker.Calls())
	}

	_, err = mcpRetrieval(ctx, svc, mcp.RetrievalRequest{DatasetIDs: []string{"kb-1", "kb-plain"}, Question: "q"})
	if !errors.Is(err, dao.ErrForkMixedRetrieval) || worker.Calls() != 1 {
		t.Errorf("mixed: %v, worker calls %d", err, worker.Calls())
	}
}
