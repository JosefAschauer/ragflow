package forkretrieval

import (
	"context"
	"encoding/json"
	"errors"
	"reflect"
	"strings"
	"testing"
	"time"

	"ragflow/internal/dao"
	"ragflow/internal/forkquery"
	"ragflow/internal/forkquery/retrieval/retrievaltest"
	"ragflow/internal/forkquery/route"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

const ranks = `{"total":1,"chunks":[{"chunk_id":"c1","content_with_weight":"page text","doc_id":"d1","docnm_kwd":"doc-d1",` +
	`"kb_id":"kb-1","similarity":0.5,"cited_content_with_weight":"cited text","vector":[0.1]}],` +
	`"doc_aggs":[{"doc_id":"d1","doc_name":"doc-d1","count":1}]}`

// world is a fork dataset kb-1 with document d1 and an adapter over its shell.
func world(t *testing.T) (*Adapter, *route.Shell, *retrievaltest.Worker) {
	t.Helper()
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	shell, w := retrievaltest.Seed(t, db, ranks, retrievaltest.Dataset{ID: "kb-1", Docs: []string{"d1"}})
	return New(shell), shell, w
}

func params(t *testing.T, frame *route.RetrieveFrame) map[string]any {
	t.Helper()
	raw, err := json.Marshal(frame.Params)
	if err != nil {
		t.Fatal(err)
	}
	var out map[string]any
	if err := json.Unmarshal(raw, &out); err != nil {
		t.Fatal(err)
	}
	return out
}

func intp(n int) *int           { return &n }
func floatp(f float64) *float64 { return &f }
func boolp(b bool) *bool        { return &b }

// P7b: an entry's request through the real Shell.Retrieve reaches the worker
// frame with the request's numbers (a Go int in the payload would be the
// route's silent default 30); the chunks keep the engine's names.
func TestRetrieveThroughTheShell(t *testing.T) {
	for _, tc := range []struct {
		name string
		req  Request
		want map[string]any
	}{
		{"agent", Request{PageSize: 8, TopK: 32, Similarity: floatp(0.2), VectorWeight: floatp(0.7),
			IncludeCompilation: boolp(false), Highlight: boolp(false)},
			map[string]any{"page": float64(1), "size": float64(8), "knn_top_k": float64(32), "similarity_threshold": 0.2,
				"vector_similarity_weight": 0.7, "include_knowledge_compilation": false, "highlight": false,
				"knn_num_candidates": float64(2048), "rerank_candidates_count": nil}},
		{"retrieval test", Request{Page: 1, PageSize: 30, TopK: 1024, RerankCandidates: intp(64), Similarity: floatp(0),
			VectorWeight: floatp(0.3), RerankID: retrievaltest.Rerank},
			map[string]any{"page": float64(1), "size": float64(30), "knn_top_k": float64(1024), "similarity_threshold": 0.0,
				"vector_similarity_weight": 0.3, "rerank_candidates_count": float64(64), "knn_num_candidates": float64(2048)}},
		{"search datasets", Request{Page: 2, PageSize: 10, TopK: 1024, KNNNumCandidates: intp(4096), RerankCandidates: intp(64)},
			map[string]any{"page": float64(2), "size": float64(10), "knn_top_k": float64(1024), "knn_num_candidates": float64(4096),
				"rerank_candidates_count": float64(64)}},
		{"dify", Request{Page: 1, PageSize: 100, TopK: 100, Similarity: floatp(0), RerankCandidates: intp(100)},
			map[string]any{"size": float64(100), "knn_top_k": float64(100), "similarity_threshold": 0.0}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			adapter, _, w := world(t)
			tc.req.UserID = retrievaltest.Tenant
			tc.req.DatasetIDs = []string{"kb-1"}
			tc.req.Question = "cold herb"
			res, err := adapter.Retrieve(t.Context(), tc.req)
			if err != nil {
				t.Fatal(err)
			}
			if w.Calls() != 1 {
				t.Fatalf("worker calls %d", w.Calls())
			}
			got := params(t, w.Frames[0])
			for key, want := range tc.want {
				if !reflect.DeepEqual(got[key], want) {
					t.Errorf("frame %s = %#v, want %#v", key, got[key], want)
				}
			}
			if got["question"] != "cold herb" {
				t.Errorf("frame question %v", got["question"])
			}
			if (w.Frames[0].Models.Rerank != nil) != (tc.req.RerankID != "") {
				t.Errorf("rerank model %+v for rerank_id %q", w.Frames[0].Models.Rerank, tc.req.RerankID)
			}
			want := []map[string]any{{"chunk_id": "c1", "content_with_weight": "page text", "doc_id": "d1",
				"docnm_kwd": "doc-d1", "kb_id": "kb-1", "similarity": 0.5, "cited_content_with_weight": "cited text"}}
			if !reflect.DeepEqual(res.Chunks, want) || res.Total != 1 || len(res.DocAggs) != 1 || res.DocAggs[0]["doc_id"] != "d1" {
				t.Errorf("result %+v", res)
			}
		})
	}
}

// The adapter's refusals answer by name before any route read or worker call;
// dify's top_k past the worker's page bound is one of them.
func TestAdapterRefusals(t *testing.T) {
	for _, tc := range []struct {
		code string
		req  Request
	}{
		{RefuseLexicalOnly, Request{LexicalOnly: true}},
		{RefuseTenantRerankID, Request{TenantRerankID: "tm-x"}},
		{RefuseCompilationScope, Request{CompilationScope: "document"}},
		{RefuseCompilationScope, Request{CompilationScope: "all"}},
		{RefusePageSize, Request{PageSize: 101, TopK: 101}},
	} {
		adapter, _, w := world(t)
		tc.req.UserID, tc.req.DatasetIDs, tc.req.Question = retrievaltest.Tenant, []string{"kb-1"}, "q"
		_, err := adapter.Retrieve(t.Context(), tc.req)
		var e *Error
		if !errors.As(err, &e) || !e.Refusal || e.Code != tc.code || e.ForkCode != 102 ||
			e.Message != "lab refused "+tc.code+": "+refusalReasons[tc.code] {
			t.Errorf("%+v: error %#v, want refusal %s", tc.req, err, tc.code)
		}
		if w.Calls() != 0 {
			t.Errorf("%s: the worker was called", tc.code)
		}
		for _, bad := range []string{"not_found", "401", "unauthorized"} {
			if strings.Contains(strings.ToLower(refused(tc.code).Message), bad) {
				t.Errorf("%s message contains %s", tc.code, bad)
			}
		}
	}
}

// Values the route refuses are forwarded only when they would filter: an
// empty conditions list and a disabled filter are served; the others answer
// the route's named refusal.
func TestForwardForRefusal(t *testing.T) {
	served := []Request{
		{MetadataCondition: map[string]any{"conditions": []any{}, "logic": "and"}},
		{MetadataCondition: map[string]any{"logic": "and"}},
		{MetaDataFilter: map[string]any{"method": "disabled"}},
		{MetaDataFilter: map[string]any{}},
		{CrossLanguages: []string{}},
	}
	for _, req := range served {
		adapter, _, w := world(t)
		req.UserID, req.DatasetIDs, req.Question = retrievaltest.Tenant, []string{"kb-1"}, "q"
		if _, err := adapter.Retrieve(t.Context(), req); err != nil || w.Calls() != 1 {
			t.Errorf("%+v: %v, worker calls %d; want served", req, err, w.Calls())
		}
	}
	for refusal, req := range map[string]Request{
		route.RefuseMetadataCondition: {MetadataCondition: map[string]any{"conditions": []any{map[string]any{"name": "a",
			"comparison_operator": "is", "value": "b"}}, "logic": "and"}},
		route.RefuseMetaFilterManual: {MetaDataFilter: map[string]any{"method": "manual", "manual": []any{}}},
		route.RefuseMetaFilterAuto:   {MetaDataFilter: map[string]any{"method": "auto"}},
		route.RefuseCrossLanguages:   {CrossLanguages: []string{"German"}},
		route.RefuseKeyword:          {Keyword: true},
		route.RefuseUseKG:            {UseKG: true},
	} {
		adapter, _, _ := world(t)
		req.UserID, req.DatasetIDs, req.Question = retrievaltest.Tenant, []string{"kb-1"}, "q"
		_, err := adapter.Retrieve(t.Context(), req)
		var e *Error
		if !errors.As(err, &e) || !e.Refusal || e.ForkCode != 102 || !strings.HasPrefix(e.Message, "lab refused "+refusal+":") {
			t.Errorf("%s: error %#v, want the route's refusal", refusal, err)
		}
	}
}

// The route's other answers come back as an *Error with the envelope's code
// and message: a fork validation answer (no refusal), the identity failure.
func TestRouteAnswersAsErrors(t *testing.T) {
	adapter, _, w := world(t)
	_, err := adapter.Retrieve(t.Context(), Request{UserID: "stranger", DatasetIDs: []string{"kb-1"}, Question: "q"})
	var e *Error
	if !errors.As(err, &e) || e.Refusal || e.ForkCode != 102 || e.Message != "You don't own the dataset kb-1." || e.Code != "" {
		t.Errorf("stranger: %#v", err)
	}
	_, err = adapter.Retrieve(t.Context(), Request{DatasetIDs: []string{"kb-1"}, Question: "q"})
	if !errors.As(err, &e) || e.Refusal || e.ForkCode != 100 || !strings.HasPrefix(e.Message, "lab failure identity:") {
		t.Errorf("no user: %#v", err)
	}
	if w.Calls() != 0 {
		t.Errorf("worker calls %d", w.Calls())
	}
}

// Without a shell (the query workers are off) there is no adapter, and a nil
// adapter answers the workers-off refusal.
func TestNilAdapter(t *testing.T) {
	if New(nil) != nil {
		t.Fatal("New(nil) is an adapter")
	}
	var adapter *Adapter
	if _, err := adapter.Retrieve(t.Context(), Request{}); !errors.Is(err, dao.ErrForkRetrieval) {
		t.Errorf("nil adapter: %v", err)
	}
}

// deadlineSpy records the delegation's deadline.
type deadlineSpy struct {
	route.Delegations
	deadlines []time.Time
}

func (s *deadlineSpy) Register(d forkquery.Delegation) (string, error) {
	s.deadlines = append(s.deadlines, d.Deadline)
	return s.Delegations.Register(d)
}

// P13: the request's deadline is the earlier of the context's and the shell's.
func TestDeadlineIsTheEarlier(t *testing.T) {
	adapter, shell, _ := world(t)
	spy := &deadlineSpy{Delegations: shell.Delegations}
	shell.Delegations = spy
	shell.Timeout = time.Hour
	soon := time.Now().Add(time.Minute)
	ctx, cancel := context.WithDeadline(t.Context(), soon)
	defer cancel()
	req := Request{UserID: retrievaltest.Tenant, DatasetIDs: []string{"kb-1"}, Question: "q"}
	if _, err := adapter.Retrieve(ctx, req); err != nil {
		t.Fatal(err)
	}
	late, cancelLate := context.WithDeadline(t.Context(), time.Now().Add(3*time.Hour))
	defer cancelLate()
	before := time.Now()
	if _, err := adapter.Retrieve(late, req); err != nil {
		t.Fatal(err)
	}
	if len(spy.deadlines) != 2 || !spy.deadlines[0].Equal(soon) ||
		spy.deadlines[1].Before(before.Add(time.Hour)) || spy.deadlines[1].After(time.Now().Add(time.Hour)) {
		t.Errorf("deadlines %v, want %v then now + 1h", spy.deadlines, soon)
	}
}
