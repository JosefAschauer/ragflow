package handler

import (
	"encoding/json"
	"net/http"
	"strings"
	"testing"

	"ragflow/internal/common"

	"github.com/gin-gonic/gin"
)

const (
	forkKB = "0123456789abcdef0123456789abcdef"
	upKB   = "fedcba9876543210fedcba9876543210"
)

// The bodies below stop on upstream's own allow-list or JSON check, before
// any service call: reaching that answer proves upstream's route was taken.
// (The upstream create golden U1 is unit G1's; these pins only need a body
// each route answers without a service.)
const upstreamStopBody = `{"name":"x","chunk_method":"naive","ext":{}}`

func createWithQuery(h *DatasetsHandler, query, body string) (envelope, *fakeForkDatasetRoutes) {
	routes := h.forkDatasetRoutes.(*fakeForkDatasetRoutes)
	contentType := "application/json"
	c, w := forkContext(http.MethodPost, "/api/v1/datasets"+query, []byte(body), &contentType)
	h.CreateDataset(c)
	var e envelope
	_ = json.Unmarshal(w.Body.Bytes(), &e)
	return e, routes
}

// D1a, D1b, D1c, D1d, D1e: the create's route is the dataset_kind query
// value, read before the body; absent means fork in fork mode.
func TestCreateDatasetDispatchesOnDatasetKind(t *testing.T) {
	cases := []struct {
		name      string
		forkMode  bool
		query     string
		wantFork  bool
		wantCode  common.ErrorCode
		wantInMsg string
	}{
		{"D1a upstream in fork mode", true, "?dataset_kind=upstream", false, common.CodeArgumentError, "extra inputs are not permitted: ext"},
		{"D1b absent in fork mode", true, "", true, common.CodeSuccess, ""},
		{"absent off fork mode", false, "", false, common.CodeArgumentError, "extra inputs are not permitted: ext"},
		{"fork in fork mode", true, "?dataset_kind=fork", true, common.CodeSuccess, ""},
		{"D1c fork off fork mode", false, "?dataset_kind=fork", false, common.CodeArgumentError, "dataset_kind fork needs"},
		{"D1d unknown value", true, "?dataset_kind=both", false, common.CodeArgumentError, "dataset_kind must be"},
		{"D1d empty value", true, "?dataset_kind=", false, common.CodeArgumentError, "dataset_kind must be"},
		{"D1d repeated value", true, "?dataset_kind=fork&dataset_kind=upstream", false, common.CodeArgumentError, "given once"},
		{"D1e upstream with a fork method name", true, "?dataset_kind=upstream", false, common.CodeArgumentError, "extra inputs are not permitted: ext"},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			h := &DatasetsHandler{forkDatasetRoutes: &fakeForkDatasetRoutes{mode: c.forkMode, result: map[string]interface{}{"id": "kb"}}}
			e, routes := createWithQuery(h, c.query, upstreamStopBody)
			forkCalled := len(routes.calls) == 1 && routes.calls[0].route == "create"
			if forkCalled != c.wantFork || len(routes.calls) > 1 {
				t.Fatalf("fork route calls %+v; want fork=%v", routes.calls, c.wantFork)
			}
			if e.Code != c.wantCode || !strings.Contains(e.Message, c.wantInMsg) {
				t.Fatalf("answer %+v; want code %d containing %q", e, c.wantCode, c.wantInMsg)
			}
		})
	}
}

// D1f: the update takes the fork route for a fork dataset (with the raw id,
// also when it carries spaces) and upstream's route for an upstream or an
// unknown id; the kind is read on the trimmed id.
func TestUpdateDatasetDispatchesPerDataset(t *testing.T) {
	cases := []struct {
		name, rawID string
		wantFork    bool
	}{
		{"fork dataset", forkKB, true},
		{"upstream dataset", upKB, false},
		{"unknown id", "00000000000000000000000000000001", false},
		{"fork dataset with spaces", " " + forkKB + " ", true},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			routes := &fakeForkDatasetRoutes{mode: true, forkDatasets: map[string]bool{forkKB: true}, result: map[string]interface{}{}}
			h := &DatasetsHandler{forkDatasetRoutes: routes}
			c2, w := forkContext(http.MethodPut, "/api/v1/datasets/x", []byte(`[]`), nil)
			c2.Params = gin.Params{{Key: "dataset_id", Value: c.rawID}}
			h.UpdateDataset(c2)
			if len(routes.forkReads) != 1 || routes.forkReads[0] != strings.TrimSpace(c.rawID) {
				t.Fatalf("kind reads %q; want one on the trimmed id", routes.forkReads)
			}
			if c.wantFork {
				if len(routes.calls) != 1 || routes.calls[0].route != "update" || routes.calls[0].datasetID != c.rawID {
					t.Fatalf("fork calls %+v; want one update with the raw id %q", routes.calls, c.rawID)
				}
				return
			}
			if len(routes.calls) != 0 {
				t.Fatalf("upstream dataset reached the fork route: %+v", routes.calls)
			}
			if e := decodeEnvelope(t, w); e.Code == common.CodeSuccess {
				t.Fatalf("upstream's JSON-object check did not answer: %+v", e)
			}
		})
	}
}

// D1g: CheckEmbedding takes the fork check for a fork dataset and upstream's
// check for an upstream dataset.
func TestCheckEmbeddingDispatchesPerDataset(t *testing.T) {
	for name, c := range map[string]struct {
		id       string
		wantFork bool
	}{"fork": {forkKB, true}, "upstream": {upKB, false}} {
		t.Run(name, func(t *testing.T) {
			routes := &fakeForkDatasetRoutes{mode: true, forkDatasets: map[string]bool{forkKB: true}}
			h := &DatasetsHandler{forkDatasetRoutes: routes}
			// The fork route checks a named model; upstream's binding refuses
			// the empty body before its service.
			body := `{}`
			if c.wantFork {
				body = `{"embd_id":"m@f"}`
			}
			contentType := "application/json"
			c2, w := forkContext(http.MethodPost, "/api/v1/datasets/x/embedding/check", []byte(body), &contentType)
			c2.Params = gin.Params{{Key: "dataset_id", Value: c.id}}
			h.CheckEmbedding(c2)
			if (len(routes.checks) == 1) != c.wantFork {
				t.Fatalf("fork checks %+v; want fork=%v (answer %s)", routes.checks, c.wantFork, w.Body.String())
			}
			if !c.wantFork {
				if e := decodeEnvelope(t, w); e.Code != common.CodeDataError || !strings.Contains(e.Message, "CheckEmbeddingRequest.EmbeddingID") {
					t.Fatalf("upstream answer %+v; want upstream's embd_id refusal", e)
				}
			}
		})
	}
}

// A whitespace-only dataset id has no kind to read: the PATCH takes
// upstream's route, which refuses it, and reads no profile.
func TestDocumentPatchWhitespaceIDTakesUpstream(t *testing.T) {
	fake := &fakeDocumentService{forkMode: true}
	h := &DocumentHandler{documentService: fake}
	c, w := forkContext(http.MethodPatch, "/api/v1/datasets/x/documents/y", []byte(`{"name":null}`), nil)
	c.Params = gin.Params{{Key: "dataset_id", Value: " "}, {Key: "document_id", Value: " "}}
	h.UpdateDatasetDocument(c)
	if len(fake.forkPatchCalls) != 0 || len(fake.forkReads) != 0 {
		t.Fatalf("fork calls %d, kind reads %v; want none", len(fake.forkPatchCalls), fake.forkReads)
	}
	if e := decodeEnvelope(t, w); e.Code != common.CodeArgumentError || e.Message != "dataset_id is required" {
		t.Fatalf("answer %+v; want upstream's dataset_id refusal", e)
	}
}

// D1i: the document PATCH takes the fork route for a fork dataset and
// upstream's route for an upstream dataset.
func TestDocumentPatchDispatchesPerDataset(t *testing.T) {
	for name, c := range map[string]struct {
		id       string
		wantFork bool
	}{"fork": {forkKB, true}, "upstream": {upKB, false}} {
		t.Run(name, func(t *testing.T) {
			fake := &fakeDocumentService{forkDatasets: map[string]bool{forkKB: true}}
			h := &DocumentHandler{documentService: fake}
			c2, w := forkContext(http.MethodPatch, "/api/v1/datasets/x/documents/y", []byte(`not json`), nil)
			c2.Params = gin.Params{{Key: "dataset_id", Value: c.id}, {Key: "document_id", Value: "doc-1"}}
			h.UpdateDatasetDocument(c2)
			if (len(fake.forkPatchCalls) == 1) != c.wantFork {
				t.Fatalf("fork PATCH calls %d; want fork=%v (answer %s)", len(fake.forkPatchCalls), c.wantFork, w.Body.String())
			}
			if !c.wantFork {
				if e := decodeEnvelope(t, w); e.Code != common.CodeDataError {
					t.Fatalf("upstream answer %+v; want upstream's JSON refusal", e)
				}
			}
		})
	}
}
