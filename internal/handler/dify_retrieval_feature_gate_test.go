package handler

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/engine"
)

// refusingGateEngine is a document engine whose dataset feature gate refuses
// every feature for its datasets.
type refusingGateEngine struct {
	mockDocEngine
	gateCalls []engine.DatasetFeature
}

func (e *refusingGateEngine) RefuseDatasetFeature(_ context.Context, feature engine.DatasetFeature, kbIDs []string) error {
	e.gateCalls = append(e.gateCalls, feature)
	return &engine.DatasetFeatureRefusal{Feature: feature, DatasetID: kbIDs[0], Engine: "qdrant"}
}

// F4d: Dify retrieval with use_kg over a dataset the engine does not serve
// graph search for answers the named refusal in its error body; without
// use_kg it is served.
func TestDifyRetrievalRefusesGraphSearchByName(t *testing.T) {
	h, r := setupDifyTest(t, "user1")
	gate := &refusingGateEngine{}
	h.docEngine = gate
	post := func(body string) *httptest.ResponseRecorder {
		w := httptest.NewRecorder()
		req, _ := http.NewRequest("POST", "/api/v1/dify/retrieval", strings.NewReader(body))
		req.Header.Set("Content-Type", "application/json")
		r.ServeHTTP(w, req)
		return w
	}
	w := post(`{"knowledge_id":"kb1","query":"test","use_kg":true}`)
	var resp map[string]interface{}
	_ = json.Unmarshal(w.Body.Bytes(), &resp)
	if w.Code != http.StatusBadRequest || resp["code"] != float64(common.CodeDataError) ||
		resp["message"] != "graph_search is not available for dataset kb1 on the qdrant document engine" {
		t.Fatalf("use_kg answer %d %s; want the named refusal", w.Code, w.Body.String())
	}
	if w := post(`{"knowledge_id":"kb1","query":"test"}`); w.Code != http.StatusOK || len(gate.gateCalls) != 1 {
		t.Fatalf("without use_kg: %d %s, gate calls %v; want served without the gate", w.Code, w.Body.String(), gate.gateCalls)
	}
}
