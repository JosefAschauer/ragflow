package chunk

import (
	"context"
	"encoding/json"
	"errors"
	"reflect"
	"strings"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/engine/types"
	"ragflow/internal/entity"
	"ragflow/internal/forkquery"
	forkretrieval "ragflow/internal/forkquery/retrieval"
	"ragflow/internal/forkquery/retrieval/retrievaltest"
	"ragflow/internal/forkquery/route"
	"ragflow/internal/permission"
	"ragflow/internal/service"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

// forkRanks is the worker's answer: one child chunk (mom_id) of document d1,
// the shape on which parent promotion would read the engine (C-6).
const forkRanks = `{"total":1,"chunks":[{"chunk_id":"c1","content_with_weight":"page text","doc_id":"d1",` +
	`"docnm_kwd":"doc-d1","kb_id":"kb-1","mom_id":"m1","similarity":0.5,"cited_content_with_weight":"cited text"}],` +
	`"doc_aggs":[{"doc_id":"d1","doc_name":"doc-d1","count":1}]}`

// countingEngine counts the document engine's searches.
type countingEngine struct {
	parseTestDocEngine
	searches int
}

func (e *countingEngine) Search(context.Context, *types.SearchRequest) (*types.SearchResult, error) {
	e.searches++
	return &types.SearchResult{}, nil
}

// delegationUsers records the user of each delegation the route registers.
type delegationUsers struct {
	route.Delegations
	users []string
}

func (d *delegationUsers) Register(del forkquery.Delegation) (string, error) {
	d.users = append(d.users, del.UserID)
	return d.Delegations.Register(del)
}

type forkChunkWorld struct {
	svc    *ChunkService
	shell  *route.Shell
	worker *retrievaltest.Worker
	engine *countingEngine
	users  *delegationUsers
	db     *gorm.DB
}

// newForkChunkWorld is a ChunkService over the fork datasets kb-1 (document
// d1) and kb-2, the plain dataset kb-plain, and the fork retrieval over the
// real route shell.
func newForkChunkWorld(t *testing.T) *forkChunkWorld {
	t.Helper()
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	if err := db.AutoMigrate(&entity.Search{}); err != nil {
		t.Fatal(err)
	}
	pushChunkTestDB(t, db)
	shell, w := retrievaltest.Seed(t, db, forkRanks, retrievaltest.Dataset{ID: "kb-1", Docs: []string{"d1"}},
		retrievaltest.Dataset{ID: "kb-2"}, retrievaltest.Dataset{ID: "kb-plain", Plain: true})
	users := &delegationUsers{Delegations: shell.Delegations}
	shell.Delegations = users
	eng := &countingEngine{}
	svc := &ChunkService{docEngine: eng, kbDAO: dao.NewKnowledgebaseDAO(), searchService: service.NewSearchService()}
	svc.SetForkRetrieval(forkretrieval.New(shell))
	return &forkChunkWorld{svc: svc, shell: shell, worker: w, engine: eng, users: users, db: db}
}

func ownerContext(t *testing.T) context.Context {
	return permission.WithIdentity(t.Context(), retrievaltest.Tenant, retrievaltest.Tenant)
}

func frameParams(t *testing.T, w *retrievaltest.Worker) map[string]any {
	t.Helper()
	if w.Calls() != 1 {
		t.Fatalf("worker calls %d", w.Calls())
	}
	raw, _ := json.Marshal(w.Frames[0].Params)
	var out map[string]any
	if err := json.Unmarshal(raw, &out); err != nil {
		t.Fatal(err)
	}
	return out
}

// P2b: an all-fork RetrievalTest is served through the fork route: the chunks
// keep the engine's key names, the labels are empty, and the document engine
// sees no search (no Go retrieval, no parent promotion, no vector hydration).
func TestRetrievalTestForkSetIsServed(t *testing.T) {
	w := newForkChunkWorld(t)
	resp, err := w.svc.RetrievalTest(ownerContext(t), &service.RetrievalTestRequest{Datasets: []string{"kb-1", "kb-1"}, Question: "q"})
	if err != nil {
		t.Fatal(err)
	}
	want := []map[string]any{{"chunk_id": "c1", "content_with_weight": "page text", "doc_id": "d1", "docnm_kwd": "doc-d1",
		"kb_id": "kb-1", "mom_id": "m1", "similarity": 0.5, "cited_content_with_weight": "cited text"}}
	if !reflect.DeepEqual(resp.Chunks, want) || resp.Total != 1 || len(resp.DocAggs) != 1 {
		t.Errorf("response %+v", resp)
	}
	if resp.Labels == nil || len(*resp.Labels) != 0 {
		t.Errorf("labels %v, want empty", resp.Labels)
	}
	if w.engine.searches != 0 {
		t.Errorf("engine searches %d", w.engine.searches)
	}
	// The searchbot defaults (no search app).
	got := frameParams(t, w.worker)
	w.worker.Frames = nil
	for key, value := range map[string]any{"similarity_threshold": 0.0, "vector_similarity_weight": 0.3,
		"knn_top_k": float64(1024), "rerank_candidates_count": float64(64), "page": float64(1), "size": float64(30)} {
		if got[key] != value {
			t.Errorf("frame %s = %v, want %v", key, got[key], value)
		}
	}
	// P12: the route checks access under the request's user, here a team
	// member who is not the tenant.
	valid := string(entity.StatusValid)
	if err := w.db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-1").
		Update("permission", string(entity.TenantPermissionTeam)).Error; err != nil {
		t.Fatal(err)
	}
	if err := w.db.Create(&entity.UserTenant{ID: "member", UserID: "member-1", TenantID: retrievaltest.Tenant, Role: "normal",
		InvitedBy: retrievaltest.Tenant, Status: &valid}).Error; err != nil {
		t.Fatal(err)
	}
	member := permission.WithIdentity(t.Context(), "member-1", retrievaltest.Tenant)
	if _, err := w.svc.RetrievalTest(member, &service.RetrievalTestRequest{Datasets: []string{"kb-1"}, Question: "q"}); err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(w.users.users, []string{retrievaltest.Tenant, "member-1"}) {
		t.Errorf("delegation users %v", w.users.users)
	}
}

// P1b: a plain dataset takes the upstream path: the Go embedding-model lookup
// runs (and fails: the world's provider has no Go driver), which the fork
// branch never reaches; the fork route is not called.
// P3b: without the query workers an all-fork set answers ErrForkRetrieval.
// P4b: a mixed set answers ErrForkMixedRetrieval before any read.
func TestRetrievalTestForkScopes(t *testing.T) {
	w := newForkChunkWorld(t)
	_, err := w.svc.RetrievalTest(ownerContext(t), &service.RetrievalTestRequest{Datasets: []string{"kb-plain"}, Question: "q"})
	if w.worker.Calls() != 0 || err == nil || !strings.HasPrefix(err.Error(), "failed to get embedding model by tenant_embd_id:") {
		t.Errorf("plain set: %v, worker calls %d; want the upstream embedding-model lookup", err, w.worker.Calls())
	}
	_, err = w.svc.RetrievalTest(ownerContext(t), &service.RetrievalTestRequest{Datasets: []string{"kb-1", "kb-plain"}, Question: "q"})
	if !errors.Is(err, dao.ErrForkMixedRetrieval) || w.worker.Calls() != 0 {
		t.Errorf("mixed set: %v, worker calls %d", err, w.worker.Calls())
	}
	w.svc.SetForkRetrieval(nil)
	searches := w.engine.searches
	_, err = w.svc.RetrievalTest(ownerContext(t), &service.RetrievalTestRequest{Datasets: []string{"kb-1"}, Question: "q"})
	if !errors.Is(err, dao.ErrForkRetrieval) || w.engine.searches != searches {
		t.Errorf("no workers: %v, engine searches %d", err, w.engine.searches-searches)
	}
	// The workers-off refusal comes before the search_id block's read: an
	// unknown search app does not answer first.
	missing := "no-such-search-app"
	_, err = w.svc.RetrievalTest(ownerContext(t), &service.RetrievalTestRequest{Datasets: []string{"kb-1"}, Question: "q",
		SearchID: &missing})
	if !errors.Is(err, dao.ErrForkRetrieval) {
		t.Errorf("no workers, unknown search_id: %v, want ErrForkRetrieval", err)
	}
}

func (w *forkChunkWorld) searchApp(t *testing.T, config map[string]any) string {
	t.Helper()
	valid := string(entity.StatusValid)
	id := "search-" + strings.Repeat("x", len(config))
	if err := w.db.Create(&entity.Search{ID: id, TenantID: retrievaltest.Tenant, Name: id, CreatedBy: retrievaltest.Tenant,
		SearchConfig: entity.JSONMap(config), Status: &valid}).Error; err != nil {
		t.Fatal(err)
	}
	return id
}

func fp(f float64) *float64 { return &f }
func ip(n int) *int         { return &n }
func sp(s string) *string   { return &s }
func bp(b bool) *bool       { return &b }

// P9: the search app's config is resolved Go-side before the branch and its
// values are sent, never search_id: rerank and candidates; the saved
// threshold, weight and top_k unless the request sets them; a saved metadata
// filter reaches the route's named refusal.
func TestRetrievalTestForkSearchApp(t *testing.T) {
	w := newForkChunkWorld(t)
	app := w.searchApp(t, map[string]any{"rerank_id": retrievaltest.Rerank, "rerank_candidates_count": 80,
		"similarity_threshold": 0.4, "vector_similarity_weight": 0.6, "top_k": 50})
	if _, err := w.svc.RetrievalTest(ownerContext(t), &service.RetrievalTestRequest{Datasets: []string{"kb-1"}, Question: "q",
		SearchID: &app}); err != nil {
		t.Fatal(err)
	}
	got := frameParams(t, w.worker)
	for key, value := range map[string]any{"similarity_threshold": 0.4, "vector_similarity_weight": 0.6,
		"knn_top_k": float64(50), "rerank_candidates_count": float64(80)} {
		if got[key] != value {
			t.Errorf("saved config: frame %s = %v, want %v", key, got[key], value)
		}
	}
	if w.worker.Frames[0].Models.Rerank == nil {
		t.Error("the saved rerank model was not sent")
	}

	w = newForkChunkWorld(t)
	app = w.searchApp(t, map[string]any{"similarity_threshold": 0.4, "vector_similarity_weight": 0.6, "top_k": 50})
	if _, err := w.svc.RetrievalTest(ownerContext(t), &service.RetrievalTestRequest{Datasets: []string{"kb-1"}, Question: "q",
		SearchID: &app, SimilarityThreshold: fp(0.1), VectorSimilarityWeight: fp(0.2), TopK: ip(20)}); err != nil {
		t.Fatal(err)
	}
	got = frameParams(t, w.worker)
	for key, value := range map[string]any{"similarity_threshold": 0.1, "vector_similarity_weight": 0.2,
		"knn_top_k": float64(20), "rerank_candidates_count": float64(100)} {
		if got[key] != value {
			t.Errorf("request over config: frame %s = %v, want %v", key, got[key], value)
		}
	}

	w = newForkChunkWorld(t)
	app = w.searchApp(t, map[string]any{"meta_data_filter": map[string]any{"method": "manual",
		"manual": []any{map[string]any{"key": "a", "op": "is", "value": "b"}}}})
	_, err := w.svc.RetrievalTest(ownerContext(t), &service.RetrievalTestRequest{Datasets: []string{"kb-1"}, Question: "q",
		SearchID: &app})
	wantRefusal(t, err, "lab refused "+route.RefuseMetaFilterManual+":")
	if w.worker.Calls() != 0 {
		t.Errorf("a refused filter reached the worker")
	}
}

func wantRefusal(t *testing.T, err error, prefix string) {
	t.Helper()
	var forkErr *forkretrieval.Error
	if !errors.As(err, &forkErr) || !forkErr.Refusal || !strings.HasPrefix(forkErr.Message, prefix) {
		t.Errorf("error %#v, want a refusal %q", err, prefix)
	}
}

// P9: request values without a route key or that the route refuses answer
// their named refusal; tenant_rerank_id is never sent as rerank_id.
func TestRetrievalTestForkRefusals(t *testing.T) {
	for prefix, req := range map[string]*service.RetrievalTestRequest{
		"lab refused " + forkretrieval.RefuseTenantRerankID + ":": {TenantRerankID: sp(retrievaltest.Rerank)},
		"lab refused " + route.RefuseCrossLanguages + ":":         {CrossLanguages: []string{"German"}},
		"lab refused " + route.RefuseKeyword + ":":                {Keyword: bp(true)},
		"lab refused " + route.RefuseUseKG + ":":                  {UseKG: bp(true)},
	} {
		w := newForkChunkWorld(t)
		req.Datasets, req.Question = []string{"kb-1"}, "q"
		_, err := w.svc.RetrievalTest(ownerContext(t), req)
		wantRefusal(t, err, prefix)
	}
	// A search app's tenant_rerank_id is refused the same way.
	w := newForkChunkWorld(t)
	app := w.searchApp(t, map[string]any{"tenant_rerank_id": retrievaltest.Rerank})
	_, err := w.svc.RetrievalTest(ownerContext(t), &service.RetrievalTestRequest{Datasets: []string{"kb-1"}, Question: "q",
		SearchID: &app})
	wantRefusal(t, err, "lab refused "+forkretrieval.RefuseTenantRerankID+":")
}
