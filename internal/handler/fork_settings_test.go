package handler

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/gin-gonic/gin"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/forksettings/validate"
	dataset "ragflow/internal/service/dataset"
	"ragflow/internal/service/document"
)

type forkRouteCall struct {
	route, datasetID, tenantID string
	contentType                *string
	body                       []byte
}

// fakeForkDatasetRoutes records the fork dataset routes' calls.
type fakeForkDatasetRoutes struct {
	mode bool
	// forkDatasets answers ForkDataset per trimmed id; nil answers mode.
	forkDatasets map[string]bool
	forkReads    []string
	calls        []forkRouteCall
	result       map[string]interface{}
	err          error
	// The embedding check: its answer, the calls, the budget and how long
	// each call takes (deadline pins).
	checkAnswer dataset.ForkCheckAnswer
	checks      []forkCheckCall
	timeout     time.Duration
	delay       time.Duration
}

type forkCheckCall struct {
	datasetID, userID, embdID string
	checkNum                  any
	present                   bool
	deadline                  time.Time
}

func (f *fakeForkDatasetRoutes) CheckForkEmbedding(ctx context.Context, datasetID, userID, embdID string, checkNum any, present bool) dataset.ForkCheckAnswer {
	deadline, _ := ctx.Deadline()
	f.checks = append(f.checks, forkCheckCall{datasetID: datasetID, userID: userID, embdID: embdID, checkNum: checkNum, present: present, deadline: deadline})
	time.Sleep(f.delay)
	return f.checkAnswer
}

func (f *fakeForkDatasetRoutes) ForkEmbeddingCheckTimeout() time.Duration { return f.timeout }

func (f *fakeForkDatasetRoutes) ForkSettingsMode() bool { return f.mode }

func (f *fakeForkDatasetRoutes) ForkDataset(_ context.Context, datasetID string) (bool, error) {
	f.forkReads = append(f.forkReads, datasetID)
	if f.forkDatasets != nil {
		return f.forkDatasets[datasetID], nil
	}
	return f.mode, nil
}

func (f *fakeForkDatasetRoutes) CreateForkDataset(_ context.Context, tenantID string, contentType *string, body []byte) (map[string]interface{}, error) {
	f.calls = append(f.calls, forkRouteCall{route: "create", tenantID: tenantID, contentType: contentType, body: body})
	return f.result, f.err
}

func (f *fakeForkDatasetRoutes) UpdateForkDataset(_ context.Context, datasetID, tenantID string, contentType *string, body []byte) (map[string]interface{}, error) {
	f.calls = append(f.calls, forkRouteCall{route: "update", datasetID: datasetID, tenantID: tenantID, contentType: contentType, body: body})
	time.Sleep(f.delay)
	return f.result, f.err
}

// forkContext is a request carrying user-1, the given raw body and, when
// contentType is not nil, that raw Content-Type header.
func forkContext(method, path string, body []byte, contentType *string) (*gin.Context, *httptest.ResponseRecorder) {
	gin.SetMode(gin.TestMode)
	w := httptest.NewRecorder()
	req := httptest.NewRequest(method, path, bytes.NewReader(body))
	if contentType != nil {
		req.Header["Content-Type"] = []string{*contentType}
	}
	c, _ := gin.CreateTestContext(w)
	c.Request = req
	c.Set("user", &entity.User{ID: "user-1"})
	c.Set("user_id", "user-1")
	return c, w
}

type envelope struct {
	Code    common.ErrorCode `json:"code"`
	Message string           `json:"message"`
	Data    json.RawMessage  `json:"data"`
}

func decodeEnvelope(t *testing.T, w *httptest.ResponseRecorder) envelope {
	t.Helper()
	var e envelope
	if err := json.Unmarshal(w.Body.Bytes(), &e); err != nil {
		t.Fatalf("answer %q: %v", w.Body.String(), err)
	}
	return e
}

// TestForkDatasetRoutesTakeTheRawRequest pins the dataset handlers' fork
// branch (Gate F F-e): on the fork-profile engine create and update hand the
// raw body, the raw Content-Type header (absent: nil) and the untrimmed path
// id to the fork routes, skipping Go's own field checks (the fork's model
// answers them), and write a refusal's status, code and message.
func TestForkDatasetRoutesTakeTheRawRequest(t *testing.T) {
	routes := &fakeForkDatasetRoutes{mode: true, result: map[string]interface{}{"id": "kb-1"}}
	h := &DatasetsHandler{forkDatasetRoutes: routes}
	latin := "text/pl\xe9"
	body := []byte(`{"name":"a","ext":{"description":"d"},"chunk_method":"naive"}`)

	c, w := forkContext(http.MethodPost, "/api/v1/datasets", body, &latin)
	h.CreateDataset(c)
	if e := decodeEnvelope(t, w); e.Code != common.CodeSuccess || len(routes.calls) != 1 || routes.calls[0].route != "create" ||
		string(routes.calls[0].body) != string(body) || *routes.calls[0].contentType != latin || routes.calls[0].tenantID != "user-1" {
		t.Fatalf("create: answer %+v, calls %+v", e, routes.calls)
	}

	c, w = forkContext(http.MethodPut, "/api/v1/datasets/x", body, nil)
	c.Params = gin.Params{{Key: "dataset_id", Value: " Not-A-UUID "}}
	routes.err = &validate.RouteError{Status: http.StatusUnauthorized, Code: common.CodeUnauthorized, Message: "Unauthorized"}
	h.UpdateDataset(c)
	e := decodeEnvelope(t, w)
	if w.Code != http.StatusUnauthorized || e.Code != common.CodeUnauthorized || e.Message != "Unauthorized" {
		t.Fatalf("update refusal: status %d answer %+v", w.Code, e)
	}
	if call := routes.calls[1]; call.route != "update" || call.datasetID != " Not-A-UUID " || call.contentType != nil || string(call.body) != string(body) {
		t.Fatalf("update call = %+v", call)
	}

	routes.mode = false
	routes.calls = nil
	c, _ = forkContext(http.MethodPost, "/api/v1/datasets", []byte(`{"ext":{}}`), nil)
	h.CreateDataset(c)
	if len(routes.calls) != 0 {
		t.Fatal("the upstream engine reached the fork route")
	}
}

// TestForkSettingsBodyBound pins the lab's body bound before the validator
// (VALIDATE.md "Lab deviations"): MaxBody bytes reach the route, one more is
// refused by name and the route is never called.
func TestForkSettingsBodyBound(t *testing.T) {
	routes := &fakeForkDatasetRoutes{mode: true, result: map[string]interface{}{}}
	h := &DatasetsHandler{forkDatasetRoutes: routes}
	c, w := forkContext(http.MethodPost, "/api/v1/datasets", bytes.Repeat([]byte(" "), validate.MaxBody+1), nil)
	h.CreateDataset(c)
	if e := decodeEnvelope(t, w); e.Code != common.CodeDataError || !strings.Contains(e.Message, "fork_settings_body") || len(routes.calls) != 0 {
		t.Fatalf("over the bound: answer %+v, calls %d", e, len(routes.calls))
	}
	c, _ = forkContext(http.MethodPost, "/api/v1/datasets", bytes.Repeat([]byte(" "), validate.MaxBody), nil)
	h.CreateDataset(c)
	if len(routes.calls) != 1 || len(routes.calls[0].body) != validate.MaxBody {
		t.Fatalf("at the bound: calls %d", len(routes.calls))
	}
}

// TestForkDocumentPatchTakesTheRawRequest pins the PATCH handler's fork
// branch: the raw body and content type reach UpdateForkDocument, a refusal
// is written as the route answers it, and a success is projected like the
// upstream PATCH (the fork row as parser_config).
func TestForkDocumentPatchTakesTheRawRequest(t *testing.T) {
	fake := &fakeDocumentService{forkMode: true, forkDataset: true,
		forkConfigs: map[string]map[string]any{"doc-1": {"layout_recognize": "Docling"}},
		patchResp:   &document.UpdateDatasetDocumentResponse{ID: "doc-1", DatasetID: "kb-1", ParserConfig: map[string]interface{}{"upstream": "column"}}}
	h := &DocumentHandler{documentService: fake}
	contentType := "application/json"
	body := []byte(`{"chunk_method": "naive", "x": NaN}`)
	c, w := forkContext(http.MethodPatch, "/api/v1/datasets/kb-1/documents/doc-1", body, &contentType)
	c.Params = gin.Params{{Key: "dataset_id", Value: "kb-1"}, {Key: "document_id", Value: "doc-1"}}
	h.UpdateDatasetDocument(c)
	var resp struct {
		Code common.ErrorCode `json:"code"`
		Data struct {
			ParserConfig map[string]any `json:"parser_config"`
		} `json:"data"`
	}
	if err := json.Unmarshal(w.Body.Bytes(), &resp); err != nil || resp.Code != common.CodeSuccess ||
		resp.Data.ParserConfig["layout_recognize"] != "Docling" {
		t.Fatalf("answer %s, %v", w.Body.String(), err)
	}
	if len(fake.forkPatchCalls) != 1 || string(fake.forkPatchCalls[0].body) != string(body) || *fake.forkPatchCalls[0].contentType != contentType ||
		fake.forkPatchCalls[0].tenantID != "user-1" || fake.forkPatchCalls[0].datasetID != "kb-1" || fake.forkPatchCalls[0].documentID != "doc-1" {
		t.Fatalf("calls = %+v", fake.forkPatchCalls)
	}

	fake.forkPatchErr = &validate.RouteError{Status: http.StatusOK, Code: common.CodeDataError, Message: "the dataset doesn't own the document"}
	c, w = forkContext(http.MethodPatch, "/api/v1/datasets/kb-1/documents/doc-1", body, nil)
	c.Params = gin.Params{{Key: "dataset_id", Value: "kb-1"}, {Key: "document_id", Value: "doc-1"}}
	h.UpdateDatasetDocument(c)
	if e := decodeEnvelope(t, w); e.Code != common.CodeDataError || e.Message != "the dataset doesn't own the document" {
		t.Fatalf("refusal answer %+v", e)
	}

	// The fork's ownership queries judge the path ids as sent: a padded id of
	// a fork dataset reaches the fork route untrimmed (no Go 101 answer before
	// the fork's null-name refusal); the kind is read on the trimmed id.
	fake.forkPatchErr = nil
	for _, ids := range [][2]string{{" kb-1 ", "doc-1\t"}} {
		before := len(fake.forkPatchCalls)
		c, w = forkContext(http.MethodPatch, "/api/v1/datasets/x/documents/y", []byte(`{"name":null}`), nil)
		c.Params = gin.Params{{Key: "dataset_id", Value: ids[0]}, {Key: "document_id", Value: ids[1]}}
		h.UpdateDatasetDocument(c)
		if len(fake.forkPatchCalls) != before+1 {
			t.Fatalf("ids %q: fork route not called; answer %s", ids, w.Body.String())
		}
		got := fake.forkPatchCalls[before]
		if got.datasetID != ids[0] || got.documentID != ids[1] {
			t.Fatalf("ids %q reached the fork route as %q/%q", ids, got.datasetID, got.documentID)
		}
	}
}
