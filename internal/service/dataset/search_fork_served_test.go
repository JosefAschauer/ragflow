package dataset

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"reflect"
	"strings"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/engine/types"
	"ragflow/internal/entity"
	forkretrieval "ragflow/internal/forkquery/retrieval"
	"ragflow/internal/forkquery/retrieval/retrievaltest"
	"ragflow/internal/forkquery/route"
	"ragflow/internal/service"

	"gorm.io/gorm"
)

// forkSearchRanks is the worker's answer: one child chunk (mom_id) of d1 with
// an int, a float and a list (C-6: parent promotion would read the engine).
const forkSearchRanks = `{"total":1,"chunks":[{"chunk_id":"c1","content_with_weight":"page text","doc_id":"d1",` +
	`"docnm_kwd":"doc-d1","kb_id":"kb-1","mom_id":"m1","important_kwd":["k"],"question_kwd":[],"page_num_int":[3],` +
	`"similarity":0.5,"vector_similarity":1.0,"cited_content_with_weight":"cited text","vector":[0.1]}],` +
	`"doc_aggs":[{"doc_id":"d1","doc_name":"doc-d1","count":1}]}`

// searchCountingEngine counts the document engine's searches.
type searchCountingEngine struct {
	fakeChatDocEngine
	searches int
}

func (e *searchCountingEngine) Search(context.Context, *types.SearchRequest) (*types.SearchResult, error) {
	e.searches++
	return &types.SearchResult{}, nil
}

type forkSearchWorld struct {
	svc    *DatasetService
	shell  *route.Shell
	worker *retrievaltest.Worker
	engine *searchCountingEngine
	db     *gorm.DB
}

// newForkSearchWorld is a DatasetService over the fork datasets kb-1 (document
// d1) and kb-2 and the plain dataset kb-plain, with the fork retrieval over
// the real route shell.
func newForkSearchWorld(t *testing.T) *forkSearchWorld {
	t.Helper()
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	if err := db.AutoMigrate(&entity.Search{}); err != nil {
		t.Fatal(err)
	}
	shell, w := retrievaltest.Seed(t, db, forkSearchRanks, retrievaltest.Dataset{ID: "kb-1", Docs: []string{"d1"}},
		retrievaltest.Dataset{ID: "kb-2"}, retrievaltest.Dataset{ID: "kb-plain", Plain: true})
	svc := NewDatasetService()
	eng := &searchCountingEngine{fakeChatDocEngine: fakeChatDocEngine{}}
	svc.docEngine = eng
	svc.SetForkRetrieval(forkretrieval.New(shell))
	return &forkSearchWorld{svc: svc, shell: shell, worker: w, engine: eng, db: db}
}

func ownerSearchContext(t *testing.T) context.Context {
	return withDatasetTestContext(t.Context(), retrievaltest.Tenant, retrievaltest.Tenant)
}

func (w *forkSearchWorld) params(t *testing.T) map[string]any {
	t.Helper()
	if w.worker.Calls() != 1 {
		t.Fatalf("worker calls %d", w.worker.Calls())
	}
	raw, _ := json.Marshal(w.worker.Frames[0].Params)
	var out map[string]any
	if err := json.Unmarshal(raw, &out); err != nil {
		t.Fatal(err)
	}
	return out
}

func jsonValue(t *testing.T, v any) any {
	t.Helper()
	raw, err := json.Marshal(v)
	if err != nil {
		t.Fatal(err)
	}
	var out any
	if err := json.Unmarshal(raw, &out); err != nil {
		t.Fatal(err)
	}
	return out
}

// P2c: an all-fork search is served with API names: for chunks without an
// API-named twin (a chunk carrying both an engine key and its API name, e.g.
// chunk_id and id, renders differently: TestFormatDatasetSearchChunksTwinKeys)
// its chunks and doc_aggs decode equal to those the fork route's own POST
// /api/v1/retrieval answers for the same worker answer; no engine search runs,
// labels are empty.
func TestSearchDatasetsForkSetIsServed(t *testing.T) {
	w := newForkSearchWorld(t)
	resp, err := w.svc.SearchDatasets(ownerSearchContext(t), &service.SearchDatasetsRequest{Question: "q", DatasetIDs: []string{"kb-1"}})
	if err != nil {
		t.Fatal(err)
	}
	served := w.shell.Serve(t.Context(), route.Request{Method: http.MethodPost, ContentType: "application/json",
		Body: []byte(`{"dataset_ids":["kb-1"],"question":"q"}`), UserID: retrievaltest.Tenant})
	var envelope struct {
		Code int `json:"code"`
		Data struct {
			Chunks  any `json:"chunks"`
			DocAggs any `json:"doc_aggs"`
		} `json:"data"`
	}
	if err := json.Unmarshal(served.Body, &envelope); err != nil || envelope.Code != 0 {
		t.Fatalf("route answered %s", served.Body)
	}
	if got := jsonValue(t, resp.Chunks); !reflect.DeepEqual(got, envelope.Data.Chunks) {
		t.Errorf("chunks\n got %v\nwant %v", got, envelope.Data.Chunks)
	}
	if got := jsonValue(t, resp.DocAggs); !reflect.DeepEqual(got, envelope.Data.DocAggs) {
		t.Errorf("doc_aggs %v, want %v", got, envelope.Data.DocAggs)
	}
	if _, engineName := resp.Chunks[0]["chunk_id"]; engineName || resp.Chunks[0]["id"] != "c1" {
		t.Errorf("chunk %v keeps an engine name", resp.Chunks[0])
	}
	if resp.Labels == nil || len(*resp.Labels) != 0 || resp.Total != 1 || w.engine.searches != 0 {
		t.Errorf("labels %v total %d engine searches %d", resp.Labels, resp.Total, w.engine.searches)
	}
}

// P1c: a plain dataset takes the upstream path: the Go embedding-model lookup
// runs (and fails: the world's provider has no Go driver), which the fork
// branch never reaches. P4c: with the workers on, a mixed set is still
// refused before the route. P3c: without them an all-fork set is refused
// before the search_id block reads anything (also
// TestSearchDatasetsRefusesForkProfileDatasets).
func TestSearchDatasetsForkScopes(t *testing.T) {
	w := newForkSearchWorld(t)
	_, err := w.svc.SearchDatasets(ownerSearchContext(t), &service.SearchDatasetsRequest{Question: "q", DatasetIDs: []string{"kb-plain"}})
	if w.worker.Calls() != 0 || err == nil || !strings.HasPrefix(err.Error(), "failed to get embedding model by embd_id:") {
		t.Errorf("plain set: %v, worker calls %d; want the upstream embedding-model lookup", err, w.worker.Calls())
	}
	_, err = w.svc.SearchDatasets(ownerSearchContext(t), &service.SearchDatasetsRequest{Question: "q", DatasetIDs: []string{"kb-1", "kb-plain"}})
	if !errors.Is(err, dao.ErrForkMixedRetrieval) || w.worker.Calls() != 0 {
		t.Errorf("mixed set: %v, worker calls %d", err, w.worker.Calls())
	}
	// P3c: without the workers the refusal comes before the search_id block's
	// read: an unknown search app does not answer first.
	w.svc.SetForkRetrieval(nil)
	missing := "no-such-search-app"
	_, err = w.svc.SearchDatasets(ownerSearchContext(t), &service.SearchDatasetsRequest{Question: "q", DatasetIDs: []string{"kb-1"},
		SearchID: &missing})
	if !errors.Is(err, dao.ErrForkRetrieval) {
		t.Errorf("no workers, unknown search_id: %v, want ErrForkRetrieval", err)
	}
}

func (w *forkSearchWorld) searchApp(t *testing.T, id string, config map[string]any) *string {
	t.Helper()
	valid := string(entity.StatusValid)
	if err := w.db.Create(&entity.Search{ID: id, TenantID: retrievaltest.Tenant, Name: id, CreatedBy: retrievaltest.Tenant,
		SearchConfig: entity.JSONMap(config), Status: &valid}).Error; err != nil {
		t.Fatal(err)
	}
	return &id
}

func intp(n int) *int    { return &n }
func boolp(b bool) *bool { return &b }

func wantForkRefusal(t *testing.T, name string, err error, prefix string) {
	t.Helper()
	var forkErr *forkretrieval.Error
	if !errors.As(err, &forkErr) || !forkErr.Refusal || !strings.HasPrefix(forkErr.Message, prefix) {
		t.Errorf("%s: error %#v, want a refusal %q", name, err, prefix)
	}
}

// P10: the search app's config is resolved Go-side before the branch and its
// values are sent, never search_id; knn_num_candidates is forwarded and
// raised to knn_top_k as Go raises it; only the caller's documents are sent.
func TestSearchDatasetsForkRequestMapping(t *testing.T) {
	for _, tc := range []struct {
		name   string
		config map[string]any
		req    service.SearchDatasetsRequest
		want   map[string]any
		rerank bool
	}{
		{"defaults", nil, service.SearchDatasetsRequest{},
			map[string]any{"similarity_threshold": 0.2, "vector_similarity_weight": 0.3, "knn_top_k": float64(1024),
				"knn_num_candidates": float64(2048), "rerank_candidates_count": float64(64), "doc_ids": nil}, false},
		{"search app rerank", map[string]any{"rerank_id": retrievaltest.Rerank, "rerank_candidates_count": 80}, service.SearchDatasetsRequest{},
			map[string]any{"rerank_candidates_count": float64(80)}, true},
		{"search app saved values", map[string]any{"similarity_threshold": 0.4, "vector_similarity_weight": 0.6, "top_k": 50},
			service.SearchDatasetsRequest{}, map[string]any{"similarity_threshold": 0.4, "vector_similarity_weight": 0.6,
				"knn_top_k": float64(50), "rerank_candidates_count": float64(100)}, false},
		{"candidates below a saved top_k", map[string]any{"top_k": 50}, service.SearchDatasetsRequest{KNNNumCandidates: intp(10)},
			map[string]any{"knn_top_k": float64(50), "knn_num_candidates": float64(50)}, false},
		{"knn_num_candidates", nil, service.SearchDatasetsRequest{KNNTopK: intp(1024), KNNNumCandidates: intp(4096)},
			map[string]any{"knn_top_k": float64(1024), "knn_num_candidates": float64(4096)}, false},
		{"documents and compilation", nil, service.SearchDatasetsRequest{DocumentIDs: []string{"d1"}},
			map[string]any{"doc_ids": []any{"d1"}, "include_knowledge_compilation": true}, false},
		{"compilation off", nil, service.SearchDatasetsRequest{IncludeCompiledChunks: boolp(false)},
			map[string]any{"include_knowledge_compilation": false}, false},
		{"empty metadata_condition", nil, service.SearchDatasetsRequest{MetadataCondition: map[string]any{"conditions": []any{}}},
			map[string]any{}, false},
		{"disabled meta_data_filter", nil, service.SearchDatasetsRequest{MetadataFilter: map[string]any{"method": "disabled"}},
			map[string]any{}, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			w := newForkSearchWorld(t)
			req := tc.req
			req.Question, req.DatasetIDs = "q", []string{"kb-1"}
			if tc.config != nil {
				req.SearchID = w.searchApp(t, "app", tc.config)
			}
			if _, err := w.svc.SearchDatasets(ownerSearchContext(t), &req); err != nil {
				t.Fatal(err)
			}
			got := w.params(t)
			for key, value := range tc.want {
				if !reflect.DeepEqual(got[key], value) {
					t.Errorf("frame %s = %v, want %v", key, got[key], value)
				}
			}
			if (w.worker.Frames[0].Models.Rerank != nil) != tc.rerank {
				t.Errorf("rerank model %+v", w.worker.Frames[0].Models.Rerank)
			}
		})
	}
}

// P10: what the route refuses, or has no key for, answers its named refusal:
// a saved or sent metadata filter, a metadata_condition with conditions, a
// saved cross_languages, a knowledge_compilation_scope.
func TestSearchDatasetsForkRefusals(t *testing.T) {
	manual := map[string]any{"method": "manual", "manual": []any{map[string]any{"key": "a", "op": "is", "value": "b"}}}
	for _, tc := range []struct {
		name   string
		config map[string]any
		req    service.SearchDatasetsRequest
		prefix string
	}{
		{"saved filter", map[string]any{"meta_data_filter": manual}, service.SearchDatasetsRequest{},
			"lab refused " + route.RefuseMetaFilterManual + ":"},
		{"sent filter", nil, service.SearchDatasetsRequest{MetadataFilter: manual}, "lab refused " + route.RefuseMetaFilterManual + ":"},
		{"metadata_condition", nil, service.SearchDatasetsRequest{MetadataCondition: map[string]any{"logic": "and",
			"conditions": []any{map[string]any{"name": "a", "comparison_operator": "is", "value": "b"}}}},
			"lab refused " + route.RefuseMetadataCondition + ":"},
		{"saved cross_languages", map[string]any{"cross_languages": []any{"German"}, "similarity_threshold": 0.4},
			service.SearchDatasetsRequest{}, "lab refused " + route.RefuseCrossLanguages + ":"},
		{"saved keyword", map[string]any{"keyword": true}, service.SearchDatasetsRequest{}, "lab refused " + route.RefuseKeyword + ":"},
		{"saved use_kg", map[string]any{"use_kg": true}, service.SearchDatasetsRequest{}, "lab refused " + route.RefuseUseKG + ":"},
		{"scope all", nil, service.SearchDatasetsRequest{KnowledgeCompilationScope: "all"},
			"lab refused " + forkretrieval.RefuseCompilationScope + ":"},
		{"scope document", nil, service.SearchDatasetsRequest{KnowledgeCompilationScope: "document"},
			"lab refused " + forkretrieval.RefuseCompilationScope + ":"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			w := newForkSearchWorld(t)
			req := tc.req
			req.Question, req.DatasetIDs = "q", []string{"kb-1"}
			if tc.config != nil {
				req.SearchID = w.searchApp(t, "app", tc.config)
			}
			_, err := w.svc.SearchDatasets(ownerSearchContext(t), &req)
			wantForkRefusal(t, tc.name, err, tc.prefix)
		})
	}
}
