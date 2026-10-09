package router

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/forkquery/route"
	"ragflow/internal/handler"

	"github.com/gin-gonic/gin"
	"go.uber.org/zap"
)

func forkRouter(t *testing.T, fork gin.HandlerFunc) *gin.Engine {
	t.Helper()
	// HandleNoRoute logs through the process logger, which the server sets up.
	previous := common.Logger
	common.Logger = zap.NewNop()
	t.Cleanup(func() { common.Logger = previous })
	gin.SetMode(gin.TestMode)
	engine := gin.New()
	engine.RemoveExtraSlash = true // as cmd/ragflow_server.go builds the API engine
	r := &Router{
		authHandler:     handler.NewAuthHandler(),
		datasetsHandler: handler.NewDatasetsHandler(nil, nil),
	}
	r.SetForkRetrieval(fork)
	r.Setup(engine)
	return engine
}

func serve(engine *gin.Engine, method, path string) *httptest.ResponseRecorder {
	resp := httptest.NewRecorder()
	engine.ServeHTTP(resp, httptest.NewRequest(method, path, nil))
	return resp
}

var allMethods = []string{http.MethodPost, http.MethodGet, http.MethodPut, http.MethodPatch, http.MethodDelete, http.MethodHead}

// With the fork handler set, /api/v1/retrieval reaches it for every method the
// fork's @manager.route registers, without upstream's AuthMiddleware (plan v2
// A8); OPTIONS falls to NoRoute (v3 B4, deviation row).
func TestRouterServesForkRetrievalForEveryMethodOutsideAuth(t *testing.T) {
	calls := map[string]int{}
	engine := forkRouter(t, func(c *gin.Context) {
		calls[c.Request.Method]++
		c.String(http.StatusTeapot, "fork")
	})
	for _, method := range allMethods {
		// The fork's map is not strict about the trailing slash: no redirect.
		for _, path := range []string{"/api/v1/retrieval", "/api/v1/retrieval/"} {
			if resp := serve(engine, method, path); resp.Code != http.StatusTeapot {
				t.Errorf("%s %s: status %d body %s; want the fork handler without authentication", method, path, resp.Code, resp.Body.String())
			}
		}
	}
	if len(calls) != len(allMethods) {
		t.Errorf("fork handler reached for %v, want %v", calls, allMethods)
	}
	if resp := serve(engine, http.MethodOptions, "/api/v1/retrieval"); resp.Code != http.StatusNotFound || calls[http.MethodOptions] != 0 {
		t.Errorf("OPTIONS: status %d, fork handler calls %d; want the NoRoute answer", resp.Code, calls[http.MethodOptions])
	}
}

// methodNotAllowed is the fork's MethodNotAllowed answer: jsonify's body with
// its trailing newline (production, probed 2026-10-09).
const methodNotAllowed = `{"code":100,"data":null,"message":"<MethodNotAllowed '405: Method Not Allowed'>"}` + "\n"

// Methods the router registers no route for (TRACE, CONNECT, extension
// methods) reach the fork handler through NoRoute and answer Werkzeug's
// MethodNotAllowed as production does (TRACE and FOO probed 2026-10-09: HTTP
// 200 with this body), also on the slash variants production routes to the
// rule (merged slashes, trailing slashes; probed); a registered method with a
// trailing slash is the same rule, not gin's redirect. OPTIONS keeps the
// NoRoute 404 (deviation row). Without the fork handler they are upstream's 404.
func TestRouterAnswersUnregisteredMethodsOnTheForkRoute(t *testing.T) {
	engine := forkRouter(t, gin.WrapH(&route.Handler{Shell: &route.Shell{}}))
	for _, tc := range []struct{ method, path string }{
		{http.MethodTrace, "/api/v1/retrieval"},
		{http.MethodConnect, "/api/v1/retrieval"},
		{"FOO", "/api/v1/retrieval"},
		{http.MethodTrace, "//api/v1//retrieval"},
		{"FOO", "/api/v1//retrieval"},
		{http.MethodTrace, "/api/v1/retrieval/"},
		{http.MethodTrace, "/api/v1/retrieval//"},
		{http.MethodGet, "/api/v1/retrieval/"},
		{http.MethodGet, "/api/v1/retrieval//"},
		{http.MethodGet, "//api/v1//retrieval"},
	} {
		resp := serve(engine, tc.method, tc.path)
		if resp.Code != http.StatusOK || resp.Body.String() != methodNotAllowed || resp.Header().Get("Content-Type") != "application/json" {
			t.Errorf("%s %s: %d %q %q, want 200 %q application/json", tc.method, tc.path, resp.Code, resp.Header().Get("Content-Type"), resp.Body.String(), methodNotAllowed)
		}
	}
	for _, path := range []string{"/api/v1/retrieval", "/api/v1/retrieval/"} {
		if resp := serve(engine, http.MethodOptions, path); resp.Code != http.StatusNotFound {
			t.Errorf("OPTIONS %s: status %d, want the NoRoute 404", path, resp.Code)
		}
	}
	for _, path := range []string{"/api/v1/retrieval/x", "/api/v1/retrievalx", "/api/v1/retrievalx/"} {
		if resp := serve(engine, http.MethodTrace, path); resp.Code != http.StatusNotFound {
			t.Errorf("TRACE %s: status %d, want the NoRoute 404", path, resp.Code)
		}
	}
	upstream := forkRouter(t, nil)
	for _, method := range []string{http.MethodTrace, "FOO"} {
		if resp := serve(upstream, method, "/api/v1/retrieval"); resp.Code != http.StatusNotFound {
			t.Errorf("%s without the fork handler: status %d, want 404", method, resp.Code)
		}
	}
}

// Without the fork handler, upstream's SearchDatasets keeps POST /api/v1/retrieval
// under AuthMiddleware and the other methods are not routes.
func TestRouterKeepsUpstreamRetrievalWithoutTheForkHandler(t *testing.T) {
	engine := forkRouter(t, nil)
	if resp := serve(engine, http.MethodPost, "/api/v1/retrieval"); resp.Code != http.StatusUnauthorized {
		t.Errorf("POST without Authorization: status %d body %s; want AuthMiddleware's 401", resp.Code, resp.Body.String())
	}
	for _, method := range []string{http.MethodGet, http.MethodPut, http.MethodDelete, http.MethodOptions} {
		if resp := serve(engine, method, "/api/v1/retrieval"); resp.Code != http.StatusNotFound {
			t.Errorf("%s: status %d, want 404", method, resp.Code)
		}
	}
}

// routeDeviation is one row of the deviation table's "routes" list
// (internal/forkquery/route/testdata/q1_deviations.json): the fork's answer
// and the lab's for a request the shell does not see, on the path and each of
// its variants.
type routeDeviation struct {
	Case     string   `json:"case"`
	Method   string   `json:"method"`
	Path     string   `json:"path"`
	Variants []string `json:"variants"`
	Fork     string   `json:"fork"`
	Lab      string   `json:"lab"`
	Reason   string   `json:"reason"`
}

func loadRouteDeviations(t *testing.T) []routeDeviation {
	t.Helper()
	raw, err := os.ReadFile("../forkquery/route/testdata/q1_deviations.json")
	if err != nil {
		t.Fatal(err)
	}
	var table struct {
		Routes []routeDeviation `json:"routes"`
	}
	if err := json.Unmarshal(raw, &table); err != nil {
		t.Fatal(err)
	}
	if len(table.Routes) < 3 {
		t.Fatalf("%d route rows", len(table.Routes))
	}
	return table.Routes
}

// Every route row of the deviation table is pinned: the lab answers the
// NoRoute body (404 JSON, no CORS header) where the fork answers as recorded.
func TestRouterDeviationRows(t *testing.T) {
	engine := forkRouter(t, func(c *gin.Context) { c.String(http.StatusTeapot, "fork") })
	seen := map[string]bool{}
	for _, row := range loadRouteDeviations(t) {
		if row.Reason == "" || row.Fork == "" || row.Method == "" || row.Path == "" {
			t.Errorf("%s: incomplete row %+v", row.Case, row)
		}
		seen[row.Case] = true
		for _, path := range append([]string{row.Path}, row.Variants...) {
			req := httptest.NewRequest(row.Method, path, nil)
			req.Header.Set("Origin", "https://example.test")
			resp := httptest.NewRecorder()
			engine.ServeHTTP(resp, req)
			switch row.Lab {
			case "no_route":
				if resp.Code != http.StatusNotFound || !strings.Contains(resp.Body.String(), `"Not Found: `+path+`"`) {
					t.Errorf("%s: %s %s answered %d %s, want the NoRoute body", row.Case, row.Method, path, resp.Code, resp.Body.String())
				}
			case "no_cors", "fork_handler":
				if resp.Code != http.StatusTeapot {
					t.Errorf("%s: %s %s answered %d, want the fork handler", row.Case, row.Method, path, resp.Code)
				}
			default:
				t.Errorf("%s: unknown lab answer %q", row.Case, row.Lab)
			}
			for _, header := range []string{"Access-Control-Allow-Origin", "Access-Control-Expose-Headers", "Allow"} {
				if resp.Header().Get(header) != "" {
					t.Errorf("%s: lab answer to %s carries %s", row.Case, path, header)
				}
			}
		}
	}
	for _, want := range []string{"OPTIONS /api/v1/retrieval", "CORS on the fork route", "DELETE /api/v1/datasets/<id>/retrieval",
		"OPTIONS /api/v1/datasets/<id>/retrieval", "POST on a merged-slash retrieval path"} {
		if !seen[want] {
			t.Errorf("deviation table has no route row %q", want)
		}
	}
}

// The fork answers every method but DELETE and OPTIONS on
// /api/v1/datasets/<id>/retrieval, and its slash variants, with Werkzeug's
// MethodNotAllowed through its exception handler (HTTP 200 code 100, probed
// 2026-10-09); the lab's NoRoute parity list answers the same bytes (v3 B4).
func TestRouterDatasetRetrievalParity(t *testing.T) {
	engine := forkRouter(t, func(c *gin.Context) { c.String(http.StatusTeapot, "fork") })
	paths := []string{
		"/api/v1/datasets/c0ffee01c0ffee01c0ffee01c0ffee01/retrieval",
		"/api/v1/datasets/abc//retrieval",
		"/api/v1/datasets/abc/retrieval/",
		"/api/v1/datasets/abc/retrieval//",
		"//api/v1/datasets/abc/retrieval//",
	}
	for _, path := range paths {
		for _, method := range []string{http.MethodPost, http.MethodGet, http.MethodPut, http.MethodPatch, http.MethodHead, http.MethodTrace} {
			resp := serve(engine, method, path)
			if resp.Code != http.StatusOK || resp.Header().Get("Content-Type") != "application/json" {
				t.Errorf("%s %s: status %d %q", method, path, resp.Code, resp.Header().Get("Content-Type"))
			}
			if method != http.MethodHead && resp.Body.String() != methodNotAllowed {
				t.Errorf("%s %s: body %q, want %q", method, path, resp.Body.String(), methodNotAllowed)
			}
		}
	}
	// DELETE and OPTIONS are route rows of the deviation table on every variant.
	for _, path := range paths {
		for _, method := range []string{http.MethodDelete, http.MethodOptions} {
			if resp := serve(engine, method, path); resp.Code != http.StatusNotFound {
				t.Errorf("%s %s: status %d, want the NoRoute 404", method, path, resp.Code)
			}
		}
	}
	if resp := serve(engine, http.MethodPost, "/api/v1/datasets/x/y/retrieval"); resp.Code != http.StatusNotFound {
		t.Errorf("a deeper path is not the parity route: %d", resp.Code)
	}
}
