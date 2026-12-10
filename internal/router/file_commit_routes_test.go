package router

import (
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/gin-gonic/gin"
	"go.uber.org/zap"

	"ragflow/internal/common"
	"ragflow/internal/handler"
)

// The router built by NewRouter registers the four file-commit groups
// (workspace files, folders, workspaces, datasets/:dataset_id): each route
// reaches the authorized group's middleware (401 without a token), while an
// unregistered path under the same prefix stays 404. gin panics on a
// duplicate or mismatched wildcard, so building the real router also proves
// the dataset group coexists with the other /datasets/:dataset_id routes.
func TestNewRouterRegistersTheFileCommitGroups(t *testing.T) {
	gin.SetMode(gin.TestMode)
	previous := common.Logger
	common.Logger = zap.NewNop() // an unregistered path reaches HandleNoRoute, which logs
	t.Cleanup(func() { common.Logger = previous })

	r := NewRouter(handler.NewAuthHandler(), nil, nil, nil, handler.NewDatasetsHandler(nil, nil),
		nil, nil, nil, nil, nil, nil, nil, nil, nil, nil, nil, nil, nil, nil, nil, nil, nil, nil, nil, nil,
		handler.NewFileCommitHandler(nil), nil, nil, nil, nil, nil, nil, nil)
	engine := gin.New()
	r.Setup(engine)

	for _, tt := range []struct {
		method, path string
		want         int
	}{
		{http.MethodGet, "/api/v1/workspace-files/file-1/versions", http.StatusUnauthorized},
		{http.MethodPost, "/api/v1/folders/folder-1/commits", http.StatusUnauthorized},
		{http.MethodGet, "/api/v1/workspaces/folder-1/commits/diff", http.StatusUnauthorized},
		{http.MethodGet, "/api/v1/datasets/dataset-1/commits/commit-1/tree", http.StatusUnauthorized},
		{http.MethodGet, "/api/v1/folders/folder-1/unregistered", http.StatusNotFound},
	} {
		t.Run(tt.method+" "+tt.path, func(t *testing.T) {
			resp := httptest.NewRecorder()
			engine.ServeHTTP(resp, httptest.NewRequest(tt.method, tt.path, nil))
			if resp.Code != tt.want {
				t.Fatalf("%s %s: status=%d body=%s; want %d (file-commit route registration)", tt.method, tt.path, resp.Code, resp.Body.String(), tt.want)
			}
		})
	}
}
