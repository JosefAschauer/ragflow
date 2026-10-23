package handler

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"ragflow/internal/dao"
	modelModule "ragflow/internal/entity/models"
	"ragflow/internal/permission"
	"ragflow/internal/service"

	"gorm.io/gorm"
)

// The dify route refuses a fork-profile dataset by name after the access
// check and before the embedding model is resolved (plan q1d3 v4 C12): HTTP
// 500 with the error text, as the route answers every retrieval error.
func TestDifyRetrievalRefusesForkProfileDatasets(t *testing.T) {
	h, r := setupDifyTest("user1")
	var guarded []string
	h.forkGuard = func(_ context.Context, _ *gorm.DB, kbIDs []string) error {
		guarded = append(guarded, kbIDs...)
		return dao.ErrForkRetrieval
	}
	h.modelFactory = refusingModelFactory{t: t}
	w := httptest.NewRecorder()
	req, _ := http.NewRequest("POST", "/api/v1/dify/retrieval", strings.NewReader(`{"knowledge_id": "kb1", "query": "q"}`))
	req.Header.Set("Content-Type", "application/json")
	r.ServeHTTP(w, req)
	if w.Code != http.StatusInternalServerError {
		t.Fatalf("status %d body %s", w.Code, w.Body.String())
	}
	var resp map[string]interface{}
	if err := json.Unmarshal(w.Body.Bytes(), &resp); err != nil {
		t.Fatal(err)
	}
	if resp["message"] != dao.ErrForkRetrieval.Error() {
		t.Errorf("message %v, want the named refusal", resp["message"])
	}
	if len(guarded) != 1 || guarded[0] != "kb1" {
		t.Errorf("guard saw %v", guarded)
	}

	// Access precedes the guard.
	h.kbSvc = &mockKBService{checkAccessFn: func(context.Context, permission.Subject, string, permission.Operation) error {
		return permission.ErrPermissionDenied
	}}
	w = httptest.NewRecorder()
	req, _ = http.NewRequest("POST", "/api/v1/dify/retrieval", strings.NewReader(`{"knowledge_id": "kb1", "query": "q"}`))
	req.Header.Set("Content-Type", "application/json")
	r.ServeHTTP(w, req)
	if w.Code != http.StatusUnauthorized || len(guarded) != 1 {
		t.Errorf("inaccessible dataset: status %d, guard calls %d", w.Code, len(guarded))
	}
}

// refusingModelFactory fails the test on any model resolution.
type refusingModelFactory struct{ t *testing.T }

func (f refusingModelFactory) NewEmbeddingModel(context.Context, service.ModelAccess, string) (*modelModule.EmbeddingModel, error) {
	f.t.Fatal("a refused retrieval resolved the embedding model")
	return nil, nil
}

func (f refusingModelFactory) NewDefaultChatModel(context.Context, service.ModelAccess) (*modelModule.ChatModel, error) {
	f.t.Fatal("a refused retrieval resolved the chat model")
	return nil, nil
}
