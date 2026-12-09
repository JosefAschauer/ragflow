package handler

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"reflect"
	"strings"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	modelModule "ragflow/internal/entity/models"
	forkretrieval "ragflow/internal/forkquery/retrieval"
	"ragflow/internal/forkquery/route"
	"ragflow/internal/permission"
	"ragflow/internal/service"
	"ragflow/internal/service/nlp"

	"github.com/gin-gonic/gin"
)

// forkScopeOf classifies every dataset as scope and records the calls.
func forkScopeOf(scope dao.ForkScope, calls *[]string) func(context.Context, []string) (dao.ForkScope, error) {
	return func(_ context.Context, kbIDs []string) (dao.ForkScope, error) {
		*calls = append(*calls, kbIDs...)
		return scope, nil
	}
}

// difyForkRetrieval answers res (or err) and records the requests.
type difyForkRetrieval struct {
	reqs []forkretrieval.Request
	res  *forkretrieval.Result
	err  error
}

func (r *difyForkRetrieval) Retrieve(_ context.Context, req forkretrieval.Request) (*forkretrieval.Result, error) {
	r.reqs = append(r.reqs, req)
	if r.err != nil {
		return nil, r.err
	}
	return r.res, nil
}

// difyPost posts body to h as user1.
func difyPost(t *testing.T, h *DifyRetrievalHandler, body string) (int, map[string]any) {
	t.Helper()
	gin.SetMode(gin.TestMode)
	r := gin.New()
	r.Use(func(c *gin.Context) { c.Set("user", &entity.User{ID: "user1"}) })
	r.POST("/api/v1/dify/retrieval", h.Retrieval)
	w := httptest.NewRecorder()
	req, _ := http.NewRequest("POST", "/api/v1/dify/retrieval", strings.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	req = req.WithContext(permission.WithIdentity(req.Context(), "user1", "user1"))
	r.ServeHTTP(w, req)
	var resp map[string]any
	if err := json.Unmarshal(w.Body.Bytes(), &resp); err != nil {
		t.Fatalf("body %s: %v", w.Body.String(), err)
	}
	return w.Code, resp
}

// forkDifyHandler is the test handler over a fork-profile dataset: the
// embedding model, Go retrieval and metadata enrichment fail the test.
func forkDifyHandler(t *testing.T, fork forkretrieval.Retriever) (*DifyRetrievalHandler, *[]string) {
	t.Helper()
	h, _ := setupDifyTest(t, "user1")
	var classified []string
	h.forkScope = forkScopeOf(dao.ForkAll, &classified)
	h.modelFactory = refusingModelFactory{t: t}
	h.retrievalSvc = &mockRetrievalService{retrievalFn: func(context.Context, *nlp.RetrievalRequest) (*nlp.RetrievalResult, error) {
		t.Fatal("a fork dataset reached Go retrieval")
		return nil, nil
	}}
	h.metadataSvc = &mockMetadataService{searchMetadataByKBs: func(context.Context, []string, int) (*service.SearchMetadataResponse, error) {
		t.Fatal("a fork retrieval enriched the documents' metadata")
		return nil, nil
	}}
	if fork != nil {
		h.SetForkRetrieval(fork)
	}
	return h, &classified
}

// P3d: without the query workers the dify route refuses a fork-profile
// dataset by name after the access check and before the embedding model is
// resolved (plan q1d3 v4 C12): HTTP 400 with the error text, as the route's
// other refusals. Access precedes
// the classification.
func TestDifyRetrievalRefusesForkProfileDatasets(t *testing.T) {
	h, classified := forkDifyHandler(t, nil)
	// The real checker reads the request's identity: so does this one.
	h.permissionChecker = &mockKBService{checkAccessFn: func(ctx context.Context, _ string, _ permission.Operation) error {
		if permission.UserIDFromContext(ctx) != "user1" {
			return permission.ErrUnauthenticated
		}
		return nil
	}}
	status, resp := difyPost(t, h, `{"knowledge_id": "kb1", "query": "q", "retrieval_setting": {"top_k": 5}}`)
	if status != http.StatusBadRequest || resp["message"] != dao.ErrForkRetrieval.Error() ||
		resp["code"] != float64(common.CodeDataError) {
		t.Errorf("status %d body %v, want the named refusal", status, resp)
	}
	if len(*classified) != 1 || (*classified)[0] != "kb1" {
		t.Errorf("classified %v", *classified)
	}

	h.permissionChecker = &mockKBService{checkAccessFn: func(context.Context, string, permission.Operation) error {
		return permission.ErrPermissionDenied
	}}
	status, resp = difyPost(t, h, `{"knowledge_id": "kb1", "query": "q"}`)
	if status != http.StatusForbidden || resp["code"] != float64(common.CodeForbidden) || len(*classified) != 1 {
		t.Errorf("inaccessible dataset: status %d body %v, classified %d", status, resp, len(*classified))
	}
}

// refusingModelFactory fails the test on any model resolution.
type refusingModelFactory struct{ t *testing.T }

func (f refusingModelFactory) NewEmbeddingModel(context.Context, string) (*modelModule.EmbeddingModel, error) {
	f.t.Fatal("a refused retrieval resolved the embedding model")
	return nil, nil
}

func (f refusingModelFactory) NewDefaultChatModel(context.Context) (*modelModule.ChatModel, error) {
	f.t.Fatal("a refused retrieval resolved the chat model")
	return nil, nil
}

// P1d: a dataset without a profile takes the upstream path.
func TestDifyRetrievalPlainDatasetTakesTheUpstreamPath(t *testing.T) {
	h, _ := setupDifyTest(t, "user1")
	fork := &difyForkRetrieval{}
	h.SetForkRetrieval(fork)
	status, resp := difyPost(t, h, `{"knowledge_id": "kb1", "query": "q", "retrieval_setting": {"top_k": 5}}`)
	if status != http.StatusOK || len(fork.reqs) != 0 {
		t.Errorf("status %d body %v, fork calls %d", status, resp, len(fork.reqs))
	}
}

// P2d: a fork dataset is served: the records come from the chunks' doc_id,
// similarity, docnm_kwd and content_with_weight, the documents are read as
// upstream reads them; no metadata enrichment, no Go model or retrieval.
func TestDifyRetrievalForkDatasetIsServed(t *testing.T) {
	fork := &difyForkRetrieval{res: &forkretrieval.Result{Chunks: []map[string]any{
		{"chunk_id": "c1", "doc_id": "doc1", "docnm_kwd": "Test Doc", "content_with_weight": "page text",
			"cited_content_with_weight": "cited", "similarity": 0.5},
		{"chunk_id": "c2", "doc_id": "gone", "content_with_weight": "x", "similarity": 0.4},
	}, Total: 2}}
	h, _ := forkDifyHandler(t, fork)
	status, resp := difyPost(t, h, `{"knowledge_id": "kb1", "query": "q", "retrieval_setting": {"top_k": 5}}`)
	want := []any{map[string]any{"content": "page text", "score": 0.5, "title": "Test Doc",
		"metadata": map[string]any{"doc_id": "doc1", "document_id": "doc1"}}}
	if status != http.StatusOK || !reflect.DeepEqual(resp["records"], want) {
		t.Errorf("status %d records %v", status, resp["records"])
	}
}

// P11: top_k is the page and the kNN window, score_threshold defaults to the
// fork dify's 0.0, no rerank; top_k <= 0 answers 400 before the branch; a
// metadata_condition and use_kg are forwarded.
func TestDifyRetrievalForkRequestMapping(t *testing.T) {
	for _, tc := range []struct {
		body      string
		page      int
		threshold float64
	}{
		{`{"knowledge_id":"kb1","query":"q","retrieval_setting":{"top_k":8}}`, 8, 0},
		{`{"knowledge_id":"kb1","query":"q","retrieval_setting":{"top_k":100,"score_threshold":0.5}}`, 100, 0.5},
		{`{"knowledge_id":"kb1","query":"q","retrieval_setting":{"top_k":101}}`, 101, 0},
		{`{"knowledge_id":"kb1","query":"q"}`, 1024, 0},
	} {
		// Each handler seeds its own database, named after its test.
		t.Run(tc.body, func(t *testing.T) {
			fork := &difyForkRetrieval{res: &forkretrieval.Result{}}
			h, _ := forkDifyHandler(t, fork)
			if status, resp := difyPost(t, h, tc.body); status != http.StatusOK || len(fork.reqs) != 1 {
				t.Errorf("%s: status %d body %v", tc.body, status, resp)
				return
			}
			got := fork.reqs[0]
			if got.Page != 1 || got.PageSize != tc.page || got.TopK != tc.page || got.Similarity == nil ||
				*got.Similarity != tc.threshold || got.RerankID != "" || got.RerankCandidates != nil ||
				!reflect.DeepEqual(got.DatasetIDs, []string{"kb1"}) || got.Question != "q" || got.UserID != "user1" {
				t.Errorf("%s: request %+v", tc.body, got)
			}
		})
	}
	for _, body := range []string{`{"knowledge_id":"kb1","query":"q","retrieval_setting":{"top_k":0}}`,
		`{"knowledge_id":"kb1","query":"q","retrieval_setting":{"top_k":-1}}`} {
		t.Run(body, func(t *testing.T) {
			fork := &difyForkRetrieval{res: &forkretrieval.Result{}}
			h, classified := forkDifyHandler(t, fork)
			status, resp := difyPost(t, h, body)
			if status != http.StatusBadRequest || resp["code"] != float64(common.CodeArgumentError) || len(*classified) != 0 ||
				len(fork.reqs) != 0 {
				t.Errorf("%s: status %d body %v, classified %v", body, status, resp, *classified)
			}
		})
	}
	t.Run("metadata_condition and use_kg", func(t *testing.T) {
		fork := &difyForkRetrieval{res: &forkretrieval.Result{}}
		h, _ := forkDifyHandler(t, fork)
		difyPost(t, h, `{"knowledge_id":"kb1","query":"q","use_kg":true,"retrieval_setting":{"top_k":8},`+
			`"metadata_condition":{"logic":"or","conditions":[{"name":"a","comparison_operator":"is","value":"b"}]}}`)
		difyPost(t, h, `{"knowledge_id":"kb1","query":"q","retrieval_setting":{"top_k":8},"metadata_condition":{"conditions":[]}}`)
		want := map[string]any{"logic": "or", "conditions": []any{map[string]any{"name": "a", "comparison_operator": "is", "value": "b"}}}
		if len(fork.reqs) != 2 || !fork.reqs[0].UseKG || !reflect.DeepEqual(fork.reqs[0].MetadataCondition, want) ||
			len(fork.reqs[1].MetadataCondition["conditions"].([]any)) != 0 {
			t.Errorf("requests %+v", fork.reqs)
		}
	})
}

// P11, P16: over the real adapter a top_k past the worker's bound (and the
// 1024 default) is the page_size refusal, answered 400; a refusal or a fork
// data error answers 400 with its message, a failure 500.
func TestDifyRetrievalForkErrors(t *testing.T) {
	for _, body := range []string{`{"knowledge_id":"kb1","query":"q","retrieval_setting":{"top_k":101}}`,
		`{"knowledge_id":"kb1","query":"q"}`} {
		// Each handler seeds its own database, named after its test.
		t.Run(body, func(t *testing.T) {
			// The adapter refuses before it reads anything from the shell.
			h, _ := forkDifyHandler(t, forkretrieval.New(&route.Shell{}))
			status, resp := difyPost(t, h, body)
			msg, _ := resp["message"].(string)
			if status != http.StatusBadRequest || resp["code"] != float64(common.CodeDataError) ||
				!strings.HasPrefix(msg, "lab refused "+forkretrieval.RefusePageSize+":") {
				t.Errorf("%s: status %d body %v", body, status, resp)
			}
		})
	}
	for _, tc := range []struct {
		err    error
		status int
		code   common.ErrorCode
	}{
		{&forkretrieval.Error{Refusal: true, ForkCode: 102, Message: "lab refused use_kg: x"}, http.StatusBadRequest, common.CodeDataError},
		{&forkretrieval.Error{ForkCode: 102, Message: "You don't own the dataset kb1."}, http.StatusBadRequest, common.CodeDataError},
		{&forkretrieval.Error{ForkCode: 100, Message: "lab failure worker_busy: y"}, http.StatusInternalServerError, common.CodeServerError},
		{dao.ErrForkRetrieval, http.StatusBadRequest, common.CodeDataError},
		{errors.New("transport"), http.StatusInternalServerError, common.CodeServerError},
	} {
		t.Run(tc.err.Error(), func(t *testing.T) {
			h, _ := forkDifyHandler(t, &difyForkRetrieval{err: tc.err})
			status, resp := difyPost(t, h, `{"knowledge_id":"kb1","query":"q","retrieval_setting":{"top_k":8}}`)
			if status != tc.status || resp["code"] != float64(tc.code) || resp["message"] != tc.err.Error() {
				t.Errorf("%v: status %d body %v", tc.err, status, resp)
			}
		})
	}
}
