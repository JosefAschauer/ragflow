package router

import (
	"net/http"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/handler"

	"github.com/gin-gonic/gin"
	"go.uber.org/zap"
)

var forkEvalRoutes = []struct{ method, path string }{
	{http.MethodPost, "/api/v1/datasets/kb/coverage"},
	{http.MethodGet, "/api/v1/datasets/kb/coverage"},
	{http.MethodGet, "/api/v1/datasets/kb/gold_cases"},
	{http.MethodPut, "/api/v1/datasets/kb/gold_cases"},
	{http.MethodPost, "/api/v1/datasets/kb/evaluation"},
	{http.MethodGet, "/api/v1/datasets/kb/evaluation"},
	{http.MethodGet, "/api/v1/datasets/kb/abstain_eval"},
	{http.MethodPost, "/api/v1/chats/c/sessions/s/messages/m/citation_feedback"},
	{http.MethodPost, "/api/v1/eval/citation_feedback"},
}

// WP9 R2-R10: with the evaluation handler set, every route is registered
// behind the API's authentication (no caller → 401); without it none is a
// route (404).
func TestRouterServesForkEvalBehindAuth(t *testing.T) {
	previous := common.Logger
	common.Logger = zap.NewNop()
	t.Cleanup(func() { common.Logger = previous })
	gin.SetMode(gin.TestMode)
	for _, withEval := range []bool{true, false} {
		engine := gin.New()
		engine.RemoveExtraSlash = true
		r := &Router{authHandler: handler.NewAuthHandler(), datasetsHandler: handler.NewDatasetsHandler(nil, nil)}
		if withEval {
			r.SetForkEval(&handler.ForkEvalHandler{})
		}
		r.Setup(engine)
		want := http.StatusUnauthorized
		if !withEval {
			want = http.StatusNotFound
		}
		for _, route := range forkEvalRoutes {
			if resp := serve(engine, route.method, route.path); resp.Code != want {
				t.Errorf("eval handler %v: %s %s answered %d, want %d", withEval, route.method, route.path, resp.Code, want)
			}
		}
	}
}
