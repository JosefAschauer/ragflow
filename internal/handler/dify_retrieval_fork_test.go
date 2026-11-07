package handler

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	modelModule "ragflow/internal/entity/models"
	"ragflow/internal/permission"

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
	// The real checker reads the request's identity: so does this one.
	h.permissionChecker = &mockKBService{checkAccessFn: func(ctx context.Context, _ string, _ permission.Operation) error {
		if permission.UserIDFromContext(ctx) != "user1" {
			return permission.ErrUnauthenticated
		}
		return nil
	}}
	w := httptest.NewRecorder()
	req, _ := http.NewRequest("POST", "/api/v1/dify/retrieval", strings.NewReader(`{"knowledge_id": "kb1", "query": "q"}`))
	req.Header.Set("Content-Type", "application/json")
	req = req.WithContext(permission.WithIdentity(req.Context(), "user1", "user1"))
	r.ServeHTTP(w, req)
	if w.Code != http.StatusInternalServerError {
		t.Fatalf("status %d body %s", w.Code, w.Body.String())
	}
	var resp map[string]interface{}
	if err := json.Unmarshal(w.Body.Bytes(), &resp); err != nil {
		t.Fatal(err)
	}
	if resp["message"] != dao.ErrForkRetrieval.Error() || resp["code"] != float64(common.CodeServerError) {
		t.Errorf("code %v message %v, want the named refusal", resp["code"], resp["message"])
	}
	if len(guarded) != 1 || guarded[0] != "kb1" {
		t.Errorf("guard saw %v", guarded)
	}

	// Access precedes the guard.
	h.permissionChecker = &mockKBService{checkAccessFn: func(context.Context, string, permission.Operation) error {
		return permission.ErrPermissionDenied
	}}
	w = httptest.NewRecorder()
	req, _ = http.NewRequest("POST", "/api/v1/dify/retrieval", strings.NewReader(`{"knowledge_id": "kb1", "query": "q"}`))
	req.Header.Set("Content-Type", "application/json")
	req = req.WithContext(permission.WithIdentity(req.Context(), "user1", "user1"))
	r.ServeHTTP(w, req)
	resp = nil
	if err := json.Unmarshal(w.Body.Bytes(), &resp); err != nil {
		t.Fatal(err)
	}
	if w.Code != http.StatusForbidden || resp["code"] != float64(common.CodeForbidden) || resp["message"] == dao.ErrForkRetrieval.Error() || len(guarded) != 1 {
		t.Errorf("inaccessible dataset: status %d body %s, guard calls %d", w.Code, w.Body.String(), len(guarded))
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
