package handler

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"ragflow/internal/forkeval/jobs"
	"ragflow/internal/forkeval/store"
	"ragflow/internal/forkeval/symbols"
	"ragflow/internal/forkquery/route"
	"ragflow/internal/forkquery/worker"
	"ragflow/internal/permission"
	"ragflow/internal/pyvalue"
	"ragflow/internal/server/config"

	"github.com/gin-gonic/gin"
)

const evalDS = "kb-1"

type permCall struct {
	kind permission.ResourceKind
	id   string
	op   permission.Operation
}

// fakePerms allows the listed (kind, id, op) for every user but "outsider".
type fakePerms struct {
	mu      sync.Mutex
	allowed map[permCall]bool
	calls   []permCall
	fail    error
}

func (p *fakePerms) CheckResource(ctx context.Context, r permission.ResourceRef, op permission.Operation) error {
	p.mu.Lock()
	defer p.mu.Unlock()
	call := permCall{r.Kind, r.ID, op}
	p.calls = append(p.calls, call)
	if p.fail != nil {
		return p.fail
	}
	if permission.UserIDFromContext(ctx) == "outsider" || !p.allowed[call] {
		return permission.ErrPermissionDenied
	}
	return nil
}

type fakeDatasets map[string]string

func (d fakeDatasets) Dataset(_ context.Context, id string) (string, bool, error) {
	t, ok := d[id]
	return t, ok, nil
}

// fakeEvalMaps offers the maps tcm and music; with err, Await fails and the
// cache is empty.
type fakeEvalMaps struct{ err error }

func evalSymbolMaps() *route.SymbolMaps {
	return &route.SymbolMaps{Available: []string{"tcm", "music"}, KnownDomains: []string{"tcm", "music"}}
}

func (m fakeEvalMaps) Await(context.Context) (*route.SymbolMaps, error) {
	if m.err != nil {
		return nil, m.err
	}
	return evalSymbolMaps(), nil
}

func (m fakeEvalMaps) Cached() *route.SymbolMaps {
	if m.err != nil {
		return nil
	}
	return evalSymbolMaps()
}

func (fakeEvalMaps) RefreshAsync() {}

// countingMaps counts every call; its cache is empty until a refresh fills
// it (fill) and Await fails.
type countingMaps struct {
	awaits, cached, refreshes atomic.Int64
	fill                      bool
	filled                    atomic.Bool
}

func (m *countingMaps) Await(context.Context) (*route.SymbolMaps, error) {
	m.awaits.Add(1)
	return nil, &route.Error{Lab: route.FailStart}
}

func (m *countingMaps) Cached() *route.SymbolMaps {
	m.cached.Add(1)
	if m.filled.Load() {
		return evalSymbolMaps()
	}
	return nil
}

func (m *countingMaps) RefreshAsync() {
	m.refreshes.Add(1)
	if m.fill {
		m.filled.Store(true)
	}
}

type jobStart struct{ user, dataset, key string }

type fakeJobs struct {
	mu       sync.Mutex
	coverage []jobStart
	eval     []jobStart
	// unstored is put into the runs of (dataset, user) as Overlay does.
	unstored map[string]*pyvalue.Dict // "kind/key" → state
}

func (f *fakeJobs) Overlay(datasetID, userID string, runs *pyvalue.Dict) {
	for path, state := range f.unstored {
		kind, key, _ := strings.Cut(path, "/")
		v, _ := runs.Get(kind)
		group, isDict := v.(*pyvalue.Dict)
		if !isDict {
			group = pyvalue.NewDict()
			runs.Set(kind, group)
		}
		group.Set(key, state)
	}
}

func (f *fakeJobs) StartCoverage(u, d, m string) (jobs.Progress, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.coverage = append(f.coverage, jobStart{u, d, m})
	return jobs.Progress{}, nil
}

func (f *fakeJobs) StartEvaluation(u, d, m string) (jobs.Progress, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.eval = append(f.eval, jobStart{u, d, m})
	return jobs.Progress{}, nil
}

type fakeFeedback struct {
	entry   *pyvalue.Dict
	code    int
	message string
}

// CitationFeedback answers a denial (109) before decoding the body, as the
// service does; otherwise it decodes the body first.
func (f fakeFeedback) CitationFeedback(_ context.Context, _, _, _, _ string, body func() (*pyvalue.Dict, error),
	_ time.Time) (*pyvalue.Dict, int, string, error) {
	if f.code == 109 {
		return nil, f.code, f.message, nil
	}
	if _, err := body(); err != nil {
		return nil, 0, "", err
	}
	return f.entry, f.code, f.message, nil
}

type evalEnv struct {
	h      *ForkEvalHandler
	perms  *fakePerms
	jobs   *fakeJobs
	engine *gin.Engine
	root   string
}

func allowAll() map[permCall]bool {
	out := map[permCall]bool{}
	for _, op := range []permission.Operation{permission.OperationRead, permission.OperationUpdate, permission.OperationUse} {
		out[permCall{permission.ResourceKindDataset, evalDS, op}] = true
	}
	return out
}

func newEvalEnv(t *testing.T) *evalEnv {
	t.Helper()
	gin.SetMode(gin.TestMode)
	root := t.TempDir()
	cfg := config.ForkEvalStoreConfig{Dir: root, FeedbackPath: filepath.Join(root, "fb.jsonl"),
		GoldSetDir: filepath.Join(root, "gold_sets"), ArtifactGoldDir: filepath.Join(root, "artifact_gold"),
		RunsDir: filepath.Join(root, "eval_runs")}
	env := &evalEnv{perms: &fakePerms{allowed: allowAll()}, jobs: &fakeJobs{}, root: root}
	env.h = &ForkEvalHandler{Store: store.New(cfg, nil, func() time.Time { return time.UnixMilli(1000) }), Jobs: env.jobs,
		Maps: fakeEvalMaps{}, Permissions: env.perms, Datasets: fakeDatasets{evalDS: "tenant-kb"},
		Detect: detecting("tcm"),
		Now:    func() time.Time { return time.UnixMilli(1000) }}
	env.engine = gin.New()
	env.engine.Use(func(c *gin.Context) {
		c.Request = c.Request.WithContext(permission.WithIdentity(c.Request.Context(), c.GetHeader("X-User"), ""))
	})
	h := env.h
	env.engine.POST("/datasets/:dataset_id/coverage", h.StartCoverage)
	env.engine.GET("/datasets/:dataset_id/coverage", h.GetCoverage)
	env.engine.GET("/datasets/:dataset_id/gold_cases", h.ListGoldCases)
	env.engine.PUT("/datasets/:dataset_id/gold_cases", h.PutGoldCases)
	env.engine.POST("/datasets/:dataset_id/evaluation", h.StartEvaluation)
	env.engine.GET("/datasets/:dataset_id/evaluation", h.GetEvaluation)
	env.engine.GET("/datasets/:dataset_id/abstain_eval", h.GetAbstainEval)
	env.engine.POST("/chats/:chat_id/sessions/:session_id/messages/:msg_id/citation_feedback", h.CitationFeedback)
	env.engine.POST("/eval/citation_feedback", h.DirectCitationFeedback)
	return env
}

// call answers the envelope's code, message and the raw data text.
func (e *evalEnv) call(t *testing.T, method, path, user, body string) (float64, string, map[string]any, string) {
	t.Helper()
	req := httptest.NewRequest(method, path, strings.NewReader(body))
	if body != "" {
		req.Header.Set("Content-Type", "application/json")
	}
	req.Header.Set("X-User", user)
	w := httptest.NewRecorder()
	e.engine.ServeHTTP(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("%s %s: HTTP %d", method, path, w.Code)
	}
	var env map[string]any
	if err := json.Unmarshal(w.Body.Bytes(), &env); err != nil {
		t.Fatalf("%s %s: %s", method, path, w.Body.String())
	}
	data, _ := env["data"].(map[string]any)
	msg, _ := env["message"].(string)
	return env["code"].(float64), msg, data, w.Body.String()
}

var evalRoutes = []struct {
	method, path, body string
	op                 permission.Operation
	denial             string
}{
	{"POST", "/datasets/kb-1/coverage", `{"symbol_map": "tcm"}`, permission.OperationUse, "You don't own the dataset kb-1."},
	{"GET", "/datasets/kb-1/coverage", "", permission.OperationRead, "You don't own the dataset kb-1."},
	{"GET", "/datasets/kb-1/gold_cases", "", permission.OperationRead, "You don't own the dataset kb-1."},
	{"PUT", "/datasets/kb-1/gold_cases", `{"cases": []}`, permission.OperationUpdate, "You don't own the dataset kb-1."},
	{"POST", "/datasets/kb-1/evaluation", `{}`, permission.OperationUse, "You don't own the dataset kb-1."},
	{"GET", "/datasets/kb-1/evaluation", "", permission.OperationRead, "You don't own the dataset kb-1."},
	{"GET", "/datasets/kb-1/abstain_eval", "", permission.OperationRead, "You don't own the dataset kb-1."},
	{"POST", "/eval/citation_feedback", `{"dataset_id": "kb-1", "question": "q", "verdict": "wrong"}`, permission.OperationRead,
		"You don't own the dataset kb-1"},
}

// R-a: each route × {allowed, denied} with the §3.5 operation and the fork's
// denial text; R5 needs Update (a Read-only user is denied).
func TestEvalRoutePermissions(t *testing.T) {
	for _, r := range evalRoutes {
		env := newEvalEnv(t)
		code, _, _, raw := env.call(t, r.method, r.path, "user-1", r.body)
		if code != 0 {
			t.Errorf("%s %s allowed: %s", r.method, r.path, raw)
		}
		found := false
		for _, c := range env.perms.calls {
			if c == (permCall{permission.ResourceKindDataset, evalDS, r.op}) {
				found = true
			}
		}
		if !found {
			t.Errorf("%s %s: checks %v, want %s", r.method, r.path, env.perms.calls, r.op)
		}
		env = newEvalEnv(t)
		code, msg, _, _ := env.call(t, r.method, r.path, "outsider", r.body)
		if code != 102 || msg != r.denial {
			t.Errorf("%s %s denied: %v %q", r.method, r.path, code, msg)
		}
	}
	env := newEvalEnv(t)
	delete(env.perms.allowed, permCall{permission.ResourceKindDataset, evalDS, permission.OperationUpdate})
	if code, msg, _, _ := env.call(t, "PUT", "/datasets/kb-1/gold_cases", "user-1", `{"cases": []}`); code != 102 ||
		msg != "You don't own the dataset kb-1." {
		t.Errorf("R5 with Read only: %v %s", code, msg)
	}
	// A failed permission read is not a denial (code 100).
	env = newEvalEnv(t)
	env.perms.fail = errors.New("db down")
	if code, _, _, _ := env.call(t, "GET", "/datasets/kb-1/gold_cases", "user-1", ""); code != 100 {
		t.Errorf("permission read failure answered %v", code)
	}
}

// R-h: without the stores every route refuses; without the probe pool R2/R6
// refuse and R3/R7 still read persisted runs.
func TestEvalRoutesRefuseWithoutConfig(t *testing.T) {
	env := newEvalEnv(t)
	env.h.Store = nil
	for _, r := range evalRoutes {
		if code, msg, _, _ := env.call(t, r.method, r.path, "user-1", r.body); code != 102 || msg != refuseEvalStore {
			t.Errorf("%s %s without eval_store: %v %q", r.method, r.path, code, msg)
		}
	}
	env = newEvalEnv(t)
	env.h.Jobs = nil
	for _, path := range []string{"/datasets/kb-1/coverage", "/datasets/kb-1/evaluation"} {
		if code, msg, _, _ := env.call(t, "POST", path, "user-1", `{}`); code != 102 || msg != refuseProbe {
			t.Errorf("POST %s without probe: %v %q", path, code, msg)
		}
		if code, _, data, _ := env.call(t, "GET", path, "user-1", ""); code != 0 || data["status"] != "none" {
			t.Errorf("GET %s without probe: %v %v", path, code, data)
		}
	}
}

// R-c, R-b, R-i: R2's body, map choice and readiness.
func TestStartCoverage(t *testing.T) {
	env := newEvalEnv(t)
	for _, body := range []string{"", "{not json", `""`, `{}`, `{"symbol_map": "  "}`} {
		code, _, data, raw := env.call(t, "POST", "/datasets/kb-1/coverage", "user-1", body)
		if code != 0 || data["symbol_map"] != "tcm" || data["status"] != "running" {
			t.Errorf("body %q: %s", body, raw)
		}
	}
	if code, msg, _, _ := env.call(t, "POST", "/datasets/kb-1/coverage", "user-1", `{"symbol_map": "astro"}`); code != 102 ||
		msg != "Unknown symbol_map 'astro'. Available: ['music', 'tcm']" {
		t.Errorf("unknown map: %v %q", code, msg)
	}
	if code, _, _, raw := env.call(t, "POST", "/datasets/kb-1/coverage", "user-1", `[1]`); code != 100 ||
		!strings.Contains(raw, "AttributeError") {
		t.Errorf("a list body: %s", raw)
	}
	env.call(t, "POST", "/datasets/kb-1/coverage", "user-2", `{"symbol_map": "music"}`)
	starts := env.jobs.coverage
	if len(starts) != 6 || starts[5] != (jobStart{"user-2", evalDS, "music"}) || starts[0].user != "user-1" {
		t.Errorf("R-b starts %v", starts)
	}
	env.h.Detect = detecting()
	if code, msg, _, _ := env.call(t, "POST", "/datasets/kb-1/coverage", "user-1", `{}`); code != 102 ||
		!strings.HasPrefix(msg, "No symbol map resolves for this dataset.") {
		t.Errorf("no domain: %v %q", code, msg)
	}
	env.h.Maps = fakeEvalMaps{err: &route.Error{Lab: route.FailStart}}
	before := len(env.jobs.coverage)
	if code, msg, _, _ := env.call(t, "POST", "/datasets/kb-1/coverage", "user-1", `{"symbol_map": "tcm"}`); code != 102 ||
		msg != refuseNotReady || len(env.jobs.coverage) != before {
		t.Errorf("R-i: %v %q", code, msg)
	}
	// R6 in the same state starts its job and lets the job's gate decide.
	if code, _, _, _ := env.call(t, "POST", "/datasets/kb-1/evaluation", "user-1", `{}`); code != 0 || len(env.jobs.eval) != 1 {
		t.Errorf("R6 without a ready probe: %v %v", code, env.jobs.eval)
	}
	env.h.Datasets = fakeDatasets{}
	if code, msg, _, _ := env.call(t, "POST", "/datasets/kb-1/coverage", "user-1", `{}`); code != 102 || msg != "Dataset not found." {
		t.Errorf("missing dataset: %v %q", code, msg)
	}
}

// putCoverage stores a coverage run of key for user: a done run carries a
// result, an error run the error "boom".
func putCoverage(t *testing.T, env *evalEnv, user, key string, started float64, status string) {
	t.Helper()
	if err := env.h.Store.UpdateRun(evalDS, user, store.RunCoverage, key, func(*pyvalue.Dict) *pyvalue.Dict {
		r := pyvalue.NewDict()
		r.Set("status", status)
		r.Set("symbol_map", key)
		r.Set("started_at", started)
		r.Set("user_id", user)
		if status == "done" {
			res := pyvalue.NewDict()
			res.Set("total", 1.0)
			r.Set("result", res)
		}
		if status == "error" {
			r.Set("error", "boom")
		}
		return r
	}); err != nil {
		t.Fatal(err)
	}
}

func detecting(domains ...string) symbols.DomainFunc {
	return detectFailing(nil, domains...)
}

// detectFailing is a Detect that answers domains and err (RC-237 (b)).
func detectFailing(err error, domains ...string) symbols.DomainFunc {
	return func(context.Context, []string, []string) ([]string, error) { return domains, err }
}

// RC-233 G1-G4, G7: R3 without a map reads the run of the map Auto resolves
// (Detect, then Select, as R2), never the newest run of any map.
func TestGetCoverageAuto(t *testing.T) {
	const path = "/datasets/kb-1/coverage"
	// G2b: resolved, no coverage group.
	env := newEvalEnv(t)
	if code, _, data, raw := env.call(t, "GET", path, "user-1", ""); code != 0 || data["status"] != "none" ||
		data["symbol_map"] != "tcm" || len(data) != 2 {
		t.Errorf("G2b resolved, no run: %s", raw)
	}
	// G1: the resolved map's run although another map's started later.
	putCoverage(t, env, "user-1", "tcm", 10, "done")
	putCoverage(t, env, "user-1", "music", 20, "error")
	_, _, data, raw := env.call(t, "GET", path, "user-1", "")
	if data["symbol_map"] != "tcm" || data["status"] != "done" || data["total"] != 1.0 {
		t.Errorf("G1 the tcm run: %s", raw)
	}
	if strings.Contains(raw, "user_id") {
		t.Errorf("user_id leaked: %s", raw)
	}
	// G3: no candidate; G4: two candidates. A stored tcm run is not answered.
	env.h.Detect = detecting()
	_, wantZero := symbols.Select([]string{}, evalSymbolMaps().Available)
	_, _, data, raw = env.call(t, "GET", path, "user-1", "")
	if _, ready := data["auto_ready"]; data["status"] != "none" || data["auto_error"] != wantZero || wantZero == "" ||
		ready || len(data) != 2 {
		t.Errorf("G3 unresolved (want %q): %s", wantZero, raw)
	}
	env.h.Detect = detecting("tcm", "music")
	_, wantTwo := symbols.Select([]string{"tcm", "music"}, evalSymbolMaps().Available)
	_, _, data, raw = env.call(t, "GET", path, "user-1", "")
	if data["status"] != "none" || data["auto_error"] != wantTwo || wantTwo == "" || wantTwo == wantZero ||
		len(data) != 2 {
		t.Errorf("G4 two candidates (want %q): %s", wantTwo, raw)
	}
	// G2a: resolved to music, only a tcm run.
	env = newEvalEnv(t)
	env.h.Detect = detecting("music")
	putCoverage(t, env, "user-1", "tcm", 10, "done")
	if _, _, data, raw := env.call(t, "GET", path, "user-1", ""); data["status"] != "none" ||
		data["symbol_map"] != "music" || len(data) != 2 {
		t.Errorf("G2a resolved music, a tcm run: %s", raw)
	}
	// G7: another user's run of the resolved map is not visible.
	env = newEvalEnv(t)
	env.h.Detect = detecting("music")
	putCoverage(t, env, "user-2", "music", 30, "running")
	if _, _, data, raw := env.call(t, "GET", path, "user-1", ""); data["status"] != "none" || data["symbol_map"] != "music" {
		t.Errorf("G7 user-1: %s", raw)
	}
	if _, _, data, raw := env.call(t, "GET", path, "user-2", ""); data["status"] != "running" || data["symbol_map"] != "music" {
		t.Errorf("G7 user-2's own run: %s", raw)
	}
}

// RC-233 G5, G6, G6b: without the probe pool the Auto read answers the
// permanent refusal; on a cache miss it starts a refresh and answers not
// ready; it never calls Get. A stored tcm run is not answered meanwhile.
func TestGetCoverageAutoProbe(t *testing.T) {
	const path = "/datasets/kb-1/coverage"
	env := newEvalEnv(t)
	putCoverage(t, env, "user-1", "tcm", 10, "done")
	env.h.Maps = nil
	_, _, data, raw := env.call(t, "GET", path, "user-1", "")
	if _, ready := data["auto_ready"]; data["status"] != "none" || data["auto_error"] != refuseProbe || ready ||
		len(data) != 2 {
		t.Errorf("G5 probe pool off: %s", raw)
	}
	// G6: the first read misses and refreshes once; the filled cache answers the run.
	maps := &countingMaps{fill: true}
	env.h.Maps = maps
	_, _, data, raw = env.call(t, "GET", path, "user-1", "")
	if data["status"] != "none" || data["auto_error"] != refuseNotReady || data["auto_ready"] != false ||
		len(data) != 3 || maps.refreshes.Load() != 1 {
		t.Errorf("G6 miss (%d refreshes): %s", maps.refreshes.Load(), raw)
	}
	_, _, data, raw = env.call(t, "GET", path, "user-1", "")
	if data["status"] != "done" || data["symbol_map"] != "tcm" || maps.refreshes.Load() != 1 {
		t.Errorf("G6 filled (%d refreshes): %s", maps.refreshes.Load(), raw)
	}
	// G6b: misses never wait on the probe (Await).
	maps = &countingMaps{}
	env.h.Maps = maps
	for i := 0; i < 2; i++ {
		if _, _, data, raw := env.call(t, "GET", path, "user-1", ""); data["auto_ready"] != false {
			t.Errorf("G6b miss %d: %s", i, raw)
		}
	}
	if maps.awaits.Load() != 0 || maps.refreshes.Load() != 2 {
		t.Errorf("G6b: %d Await calls (want 0), %d refreshes (want 2)", maps.awaits.Load(), maps.refreshes.Load())
	}
}

// blockingCaller answers symbol_maps frames for generation 1 once release is
// closed; each call first sends its context to entered.
type blockingCaller struct {
	calls   atomic.Int64
	entered chan context.Context
	release chan struct{}
}

func (p *blockingCaller) Call(ctx context.Context, request []byte) ([]byte, error) {
	answer, _, err := p.CallGeneration(ctx, request)
	return answer, err
}

func (p *blockingCaller) CallGeneration(ctx context.Context, request []byte) ([]byte, uint64, error) {
	p.calls.Add(1)
	p.entered <- ctx
	select {
	case <-p.release:
	case <-ctx.Done():
		return nil, 0, worker.ErrStopped
	}
	var frame struct {
		RequestID string `json:"request_id"`
	}
	_ = json.Unmarshal(request, &frame)
	return []byte(`{"type":"result","request_id":"` + frame.RequestID + `","ok":true,"rerank_fallback":[],` +
		`"maps":{"maps":[],"available":["music","tcm"],"available_error":null,"known_domains":["music","tcm"],"listing_errors":[]}}`), 1, nil
}

// RC-233 G6b, G6c through the handler with the real cache: an Auto read's
// refresh outlives its request (the probe call's context is not the
// request's), and a second miss while it is in flight answers not ready.
func TestGetCoverageAutoRefreshIsDetached(t *testing.T) {
	env := newEvalEnv(t)
	caller := &blockingCaller{entered: make(chan context.Context, 4), release: make(chan struct{})}
	lifetime, stop := context.WithCancel(context.Background())
	t.Cleanup(stop)
	env.h.Maps = &route.SymbolMapsCache{Probe: &route.Probe{Pool: caller}, Generation: func() uint64 { return 1 },
		Lifetime: lifetime, RefreshBudget: time.Minute}
	reqCtx, cancelReq := context.WithCancel(context.Background())
	req := httptest.NewRequest("GET", "/datasets/kb-1/coverage", nil).WithContext(reqCtx)
	req.Header.Set("X-User", "user-1")
	w := httptest.NewRecorder()
	env.engine.ServeHTTP(w, req)
	cancelReq()
	if !strings.Contains(w.Body.String(), `"auto_ready":false`) {
		t.Fatalf("first miss: %s", w.Body.String())
	}
	var probeCtx context.Context
	select {
	case probeCtx = <-caller.entered:
	case <-time.After(10 * time.Second):
		t.Fatal("the refresh made no probe call")
	}
	if probeCtx.Err() != nil {
		t.Fatalf("the refresh's probe call ended with its request: %v", probeCtx.Err())
	}
	if _, _, data, raw := env.call(t, "GET", "/datasets/kb-1/coverage", "user-1", ""); data["auto_ready"] != false {
		t.Fatalf("second miss: %s", raw)
	}
	// Single flight itself is pinned without timing in the route package
	// (TestSymbolMapsCacheRefreshAsync: a second call keeps the in-flight
	// refresh). Here the second miss answers not ready and leaves the held
	// refresh running on its own context.
	if probeCtx.Err() != nil {
		t.Fatalf("the second miss ended the held refresh: %v", probeCtx.Err())
	}
	close(caller.release)
}

// RC-233 G8, G9: a named read answers that map's run and never touches Maps
// or Detect, with the probe pool off or failing.
func TestGetCoverageNamed(t *testing.T) {
	env := newEvalEnv(t)
	putCoverage(t, env, "user-1", "tcm", 10, "done")
	putCoverage(t, env, "user-1", "music", 20, "error")
	putCoverage(t, env, "user-2", "astro", 30, "running")
	_, _, data, raw := env.call(t, "GET", "/datasets/kb-1/coverage?symbol_map=music", "user-1", "")
	if data["symbol_map"] != "music" || data["error"] != "boom" || data["status"] != "error" {
		t.Errorf("G8 named error run: %s", raw)
	}
	if strings.Contains(raw, "user_id") {
		t.Errorf("user_id leaked: %s", raw)
	}
	_, _, _, raw = env.call(t, "GET", "/datasets/kb-1/coverage?symbol_map=tcm", "user-1", "")
	if !strings.Contains(raw, `"total":1.0`) || !strings.Contains(raw, `"done":0`) {
		t.Errorf("named done run (result total kept a float, done defaulted): %s", raw)
	}
	if _, _, data, _ := env.call(t, "GET", "/datasets/kb-1/coverage?symbol_map=astro", "user-2", ""); data["status"] != "running" {
		t.Errorf("user-2's own run: %v", data)
	}
	if _, _, data, raw := env.call(t, "GET", "/datasets/kb-1/coverage?symbol_map=nothing", "user-1", ""); data["status"] != "none" ||
		len(data) != 1 {
		t.Errorf("no run of that map: %s", raw)
	}
	var detects atomic.Int64
	env.h.Detect = func(context.Context, []string, []string) ([]string, error) {
		detects.Add(1)
		return []string{"music"}, nil
	}
	maps := &countingMaps{}
	for _, m := range []ForkEvalMaps{nil, maps} {
		env.h.Maps = m
		if _, _, data, raw := env.call(t, "GET", "/datasets/kb-1/coverage?symbol_map=tcm", "user-1", ""); data["status"] != "done" ||
			data["symbol_map"] != "tcm" {
			t.Errorf("G9 named tcm with Maps %T: %s", m, raw)
		}
	}
	if n := maps.awaits.Load() + maps.cached.Load() + maps.refreshes.Load() + detects.Load(); n != 0 {
		t.Errorf("G9: a named read made %d Maps or Detect calls", n)
	}
}

// RC-233 G10: R2 without a map still refuses not ready on a Maps failure
// before it resolves the map.
func TestStartCoverageAutoNotReady(t *testing.T) {
	env := newEvalEnv(t)
	env.h.Maps = fakeEvalMaps{err: &route.Error{Lab: route.FailStart}}
	if code, msg, _, _ := env.call(t, "POST", "/datasets/kb-1/coverage", "user-1", `{}`); code != 102 ||
		msg != refuseNotReady || len(env.jobs.coverage) != 0 {
		t.Errorf("G10: %v %q, jobs %v", code, msg, env.jobs.coverage)
	}
}

// RC-237 (b) H1, H2: R2 Auto on a Detect read error refuses ReadFailure and
// starts no run, whether Detect answered no domain or one available map
// (a KB read that failed before the doc meta resolved one).
func TestStartCoverageAutoDetectReadError(t *testing.T) {
	readErr := errors.New("injected read failure")
	for _, domains := range [][]string{nil, {"music"}} {
		env := newEvalEnv(t)
		env.h.Detect = detectFailing(readErr, domains...)
		if code, msg, _, _ := env.call(t, "POST", "/datasets/kb-1/coverage", "user-1", `{}`); code != 102 ||
			msg != symbols.ReadFailure || len(env.jobs.coverage) != 0 {
			t.Errorf("domains %v: %v %q, jobs %v", domains, code, msg, env.jobs.coverage)
		}
	}
}

// RC-237 (b) H3, H4: R3 Auto on a Detect read error answers transiently
// (auto_ready false, the web keeps polling) without a maps refresh, and not
// the stored run of a map the failed read resolved.
func TestGetCoverageAutoDetectReadError(t *testing.T) {
	readErr := errors.New("injected read failure")
	for _, domains := range [][]string{nil, {"music"}} {
		env := newEvalEnv(t)
		putCoverage(t, env, "user-1", "music", 10, "running")
		maps := &countingMaps{}
		maps.filled.Store(true)
		env.h.Maps = maps
		env.h.Detect = detectFailing(readErr, domains...)
		_, _, data, raw := env.call(t, "GET", "/datasets/kb-1/coverage", "user-1", "")
		if data["status"] != "none" || data["auto_error"] != symbols.ReadFailure || data["auto_ready"] != false ||
			len(data) != 3 || maps.refreshes.Load() != 0 {
			t.Errorf("domains %v (%d refreshes): %s", domains, maps.refreshes.Load(), raw)
		}
	}
}

// RC-237 (b) H5: a parser_config that is not a JSON object is permanent, also
// when joined with a transient read error: R2 refuses ConfigUnreadable, R3
// answers it without auto_ready.
func TestCoverageAutoConfigUnreadable(t *testing.T) {
	for _, err := range []error{
		fmt.Errorf("%w: refused", symbols.ErrConfigUnreadable),
		errors.Join(errors.New("injected meta failure"), fmt.Errorf("%w: refused", symbols.ErrConfigUnreadable)),
	} {
		env := newEvalEnv(t)
		env.h.Detect = detectFailing(err, "music")
		if code, msg, _, _ := env.call(t, "POST", "/datasets/kb-1/coverage", "user-1", `{}`); code != 102 ||
			msg != symbols.ConfigUnreadable || len(env.jobs.coverage) != 0 {
			t.Errorf("R2 %v: %v %q", err, code, msg)
		}
		_, _, data, raw := env.call(t, "GET", "/datasets/kb-1/coverage", "user-1", "")
		if _, ready := data["auto_ready"]; data["status"] != "none" || data["auto_error"] != symbols.ConfigUnreadable ||
			ready || len(data) != 2 {
			t.Errorf("R3 %v: %s", err, raw)
		}
	}
}

// coverageGetGolden is the whole R3 response body of a done run whose result
// is the jobs package's cell golden; the web corpus-gaps page tests read it.
const coverageGetGolden = "testdata/coverage_get_done.json"

// U3 G-b: a done run, stored in the runner's shape, answers the persisted
// fields with the result merged over them, byte for byte (route.Jsonify).
// The Auto read resolves tcm (newEvalEnv's Detect), the run's map.
func TestGetCoverageDoneGolden(t *testing.T) {
	env := newEvalEnv(t)
	raw, err := os.ReadFile("../forkeval/jobs/testdata/coverage_result_cells.json")
	if err != nil {
		t.Fatal(err)
	}
	result, err := pyvalue.JSONLoads(string(raw), 32, pyvalue.SurrogatePass)
	if err != nil {
		t.Fatal(err)
	}
	if err := env.h.Store.UpdateRun(evalDS, "user-1", store.RunCoverage, "tcm", func(*pyvalue.Dict) *pyvalue.Dict {
		r := pyvalue.NewDict()
		r.Set("status", "done")
		r.Set("done", int64Value(7))
		// The progress total differs from the result's (7), so a result key
		// the merge skipped shows in the answer.
		r.Set("total", int64Value(99))
		r.Set("symbol_map", "tcm")
		r.Set("started_at", 1700000000.5)
		r.Set("user_id", "user-1")
		r.Set("finished_at", 1700000060.25)
		r.Set("result", result)
		return r
	}); err != nil {
		t.Fatal(err)
	}
	_, _, data, body := env.call(t, "GET", "/datasets/kb-1/coverage", "user-1", "")
	if strings.Contains(body, "user_id") || data["status"] != "done" || data["total"] != 7.0 {
		t.Errorf("answer: %s", body)
	}
	if os.Getenv("UPDATE_GOLDEN") == "1" {
		if err := os.WriteFile(coverageGetGolden, []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	want, err := os.ReadFile(coverageGetGolden)
	if err != nil {
		t.Fatal(err)
	}
	if body != string(want) {
		t.Errorf("GET answer differs from %s (UPDATE_GOLDEN=1 rewrites it):\n%s", coverageGetGolden, body)
	}
}

// R-e, R7: the evaluation mode.
func TestEvaluationMode(t *testing.T) {
	env := newEvalEnv(t)
	for _, body := range []string{`{"mode": "x"}`, `{"mode": "  "}`} {
		if code, msg, _, _ := env.call(t, "POST", "/datasets/kb-1/evaluation", "user-1", body); code != 102 ||
			msg != "Only mode='retrieval' is available so far." {
			t.Errorf("%s: %v %q", body, code, msg)
		}
	}
	if code, _, data, _ := env.call(t, "POST", "/datasets/kb-1/evaluation", "user-1", `{"mode": " retrieval "}`); code != 0 ||
		data["status"] != "running" || len(env.jobs.eval) != 1 || env.jobs.eval[0].key != "retrieval" {
		t.Errorf("retrieval: %v %v %v", code, data, env.jobs.eval)
	}
	// R7 reads the run of the requested mode (default retrieval, stripped).
	if err := env.h.Store.UpdateRun(evalDS, "user-1", store.RunEvaluation, "retrieval", func(*pyvalue.Dict) *pyvalue.Dict {
		r := pyvalue.NewDict()
		r.Set("status", "done")
		r.Set("mode", "retrieval")
		return r
	}); err != nil {
		t.Fatal(err)
	}
	for query, want := range map[string]string{"": "done", "?mode=%20retrieval%20": "done", "?mode=x": "none"} {
		if code, _, data, _ := env.call(t, "GET", "/datasets/kb-1/evaluation"+query, "user-1", ""); code != 0 || data["status"] != want {
			t.Errorf("GET evaluation%s: %v %v, want %s", query, code, data, want)
		}
	}
}

// R4/R5: the gold cases round-trip in the Python value domain.
func TestGoldCasesRoundTrip(t *testing.T) {
	env := newEvalEnv(t)
	code, _, _, raw := env.call(t, "PUT", "/datasets/kb-1/gold_cases", "user-1",
		`{"cases": [{"question": "Q", "gold_citations": [{"doc": "A", "page": 1.0}], "source": "x"}, {"id": "k"}]}`)
	if code != 0 || !strings.Contains(raw, `"page":1.0`) || !strings.Contains(raw, `"source":"managed"`) {
		t.Fatalf("PUT: %s", raw)
	}
	if code, msg, _, _ := env.call(t, "PUT", "/datasets/kb-1/gold_cases", "user-1", `{"cases": {}}`); code != 102 ||
		msg != "`cases` must be a list" {
		t.Errorf("cases not a list: %v %q", code, msg)
	}
	_, _, data, raw := env.call(t, "GET", "/datasets/kb-1/gold_cases", "user-1", "")
	if data["managed"] == nil || data["gold_set"] == nil || !strings.Contains(raw, `"page":1.0`) {
		t.Errorf("GET: %s", raw)
	}
}

// R8: a corrupt record file answers the fork's exception (code 100), never an
// empty summary.
func TestAbstainEval(t *testing.T) {
	env := newEvalEnv(t)
	if _, _, data, raw := env.call(t, "GET", "/datasets/kb-1/abstain_eval", "user-1", ""); data["ab_result"] != nil ||
		!strings.Contains(raw, `"total":0`) {
		t.Errorf("empty: %s", raw)
	}
	dir := filepath.Join(env.root, "artifact_gold")
	_ = os.MkdirAll(dir, 0o755)
	_ = os.WriteFile(filepath.Join(dir, "kb-1.json"), []byte(`{"records": [{"candidate_key": "a", "label": "merge"}, `+
		`{"candidate_key": "b"}, {"candidate_key": "c", "label": "split"}]}`), 0o644)
	if _, _, _, raw := env.call(t, "GET", "/datasets/kb-1/abstain_eval", "user-1", ""); !strings.Contains(raw,
		`"summary":{"invalid":0,"merge":1,"split":1,"total":3,"unlabelled":1,"unsure":0}`) {
		t.Errorf("records: %s", raw)
	}
	_ = os.WriteFile(filepath.Join(dir, "kb-1.json"), []byte("{bad"), 0o644)
	if code, msg, _, _ := env.call(t, "GET", "/datasets/kb-1/abstain_eval", "user-1", ""); code != 100 ||
		!strings.HasPrefix(msg, "RuntimeError('artifact gold file is corrupt") {
		t.Errorf("corrupt: %v %q", code, msg)
	}
}

// R-g, R10, RC-b, S6: the direct feedback route.
func TestDirectCitationFeedback(t *testing.T) {
	env := newEvalEnv(t)
	if code, msg, _, _ := env.call(t, "POST", "/eval/citation_feedback", "user-1", `{"question": "q", "verdict": "wrong"}`); code != 102 ||
		msg != "`dataset_id` is required." {
		t.Errorf("R-g: %v %q", code, msg)
	}
	if code, msg, _, _ := env.call(t, "POST", "/eval/citation_feedback", "user-1",
		`{"dataset_id": "kb-1", "question": "q", "verdict": "wrong", "citation_index": [1]}`); code != 102 ||
		msg != "citation_index must be an integer" {
		t.Errorf("RC-b: %v %q", code, msg)
	}
	code, _, data, raw := env.call(t, "POST", "/eval/citation_feedback", "user-1",
		`{"dataset_id": "kb-1", "question": "q", "verdict": "correct", "doc_name": "A.pdf", "page": 2}`)
	if code != 0 || data["entry_id"] != "fb-1000" {
		t.Fatalf("append: %s", raw)
	}
	line, _ := os.ReadFile(filepath.Join(env.root, "fb.jsonl"))
	if !strings.Contains(string(line), `"user_id": "user-1", "tenant_id": "tenant-kb"`) {
		t.Errorf("provenance: %s", line)
	}
}

// R9 at the route: the service's entry is appended; its 109 carries data false.
func TestCitationFeedbackRoute(t *testing.T) {
	env := newEvalEnv(t)
	entry := pyvalue.NewDict()
	entry.Set("id", "")
	entry.Set("question", "q")
	env.h.Feedback = fakeFeedback{entry: entry}
	code, _, data, _ := env.call(t, "POST", "/chats/c/sessions/s/messages/m/citation_feedback", "user-1", `{"verdict": "missing"}`)
	if code != 0 || data["entry_id"] != "fb-1000" {
		t.Errorf("appended: %v %v", code, data)
	}
	env.h.Feedback = fakeFeedback{code: 109, message: "No authorization."}
	_, msg, _, raw := env.call(t, "POST", "/chats/c/sessions/s/messages/m/citation_feedback", "user-1", `{}`)
	if msg != "No authorization." || !strings.Contains(raw, `"data":false`) || !strings.Contains(raw, `"code":109`) {
		t.Errorf("109: %s", raw)
	}
	// S2: a denied chat answers 109 before the body is read, malformed or not;
	// an allowed one answers the body's error once and appends nothing.
	if code, msg, _, raw := env.call(t, "POST", "/chats/c/sessions/s/messages/m/citation_feedback", "user-1", `{bad`); code != 109 ||
		msg != "No authorization." {
		t.Errorf("denied chat, malformed body: %s", raw)
	}
	env.h.Feedback = fakeFeedback{entry: entry}
	code, _, _, bodyErr := env.call(t, "POST", "/chats/c/sessions/s/messages/m/citation_feedback", "user-1", `{bad`)
	if code == 0 || code == 109 || strings.Count(bodyErr, `"code"`) != 1 {
		t.Errorf("allowed chat, malformed body: %s", bodyErr)
	}
	if lines := journalLines(t, env); lines != 1 {
		t.Errorf("%d journal lines, want the first entry only", lines)
	}
}

func journalLines(t *testing.T, env *evalEnv) int {
	t.Helper()
	raw, err := os.ReadFile(filepath.Join(env.root, "fb.jsonl"))
	if err != nil {
		t.Fatal(err)
	}
	return strings.Count(string(raw), "\n")
}

// ---------------------------------------------------------------- review r1 (phase B)

// S3: an exception answer is server_error_response's: get_json_result with
// data null, repr holding index_not_found_exception → 100 "No chunk found,
// please upload…", str holding not_found → 102 get_error_data_result (no data).
func TestEvalExceptionAnswers(t *testing.T) {
	for id, want := range map[string]string{
		"kb-1":                         `RuntimeError('artifact gold file is corrupt`,
		"kb_index_not_found_exception": `"No chunk found, please upload file and parse it."`,
		"kb_not_found":                 `"No chunk found! Check the chunk status please!"`,
	} {
		env := newEvalEnv(t)
		for _, op := range []permission.Operation{permission.OperationRead} {
			env.perms.allowed[permCall{permission.ResourceKindDataset, id, op}] = true
		}
		dir := filepath.Join(env.root, "artifact_gold")
		_ = os.MkdirAll(dir, 0o755)
		_ = os.WriteFile(filepath.Join(dir, id+".json"), []byte("{bad"), 0o644)
		code, _, _, raw := env.call(t, "GET", "/datasets/"+id+"/abstain_eval", "user-1", "")
		if !strings.Contains(raw, want) {
			t.Errorf("%s: %s", id, raw)
		}
		hasData := strings.Contains(raw, `"data":null`)
		if (code == 102) == hasData || (code != 100 && code != 102) {
			t.Errorf("%s: code %v with data null %v: %s", id, code, hasData, raw)
		}
	}
}

// S7: R2's silent body keeps a lone surrogate (json.loads accepts it), so an
// unknown map answers the fork's 102 with the escaped name; no job starts.
func TestStartCoverageLoneSurrogateMap(t *testing.T) {
	env := newEvalEnv(t)
	code, _, _, raw := env.call(t, "POST", "/datasets/kb-1/coverage", "user-1", `{"symbol_map": "\ud800"}`)
	if code != 102 || !strings.Contains(raw, `"message":"Unknown symbol_map '\ud800'. Available: ['music', 'tcm']"`) ||
		len(env.jobs.coverage) != 0 {
		t.Errorf("%v %s %v", code, raw, env.jobs.coverage)
	}
}

// S1: R3 and R7 answer a run's error state the store refused (Overlay), not
// its persisted "running".
func TestRunsServeUnstoredStates(t *testing.T) {
	env := newEvalEnv(t)
	for _, k := range []string{store.RunCoverage + "/tcm", store.RunEvaluation + "/retrieval"} {
		kind, key, _ := strings.Cut(k, "/")
		if err := env.h.Store.UpdateRun(evalDS, "user-1", kind, key, func(*pyvalue.Dict) *pyvalue.Dict {
			r := pyvalue.NewDict()
			r.Set("status", "running")
			return r
		}); err != nil {
			t.Fatal(err)
		}
	}
	failed := pyvalue.NewDict()
	failed.Set("status", "error")
	failed.Set("error", "eval run store failed: disk full")
	env.jobs.unstored = map[string]*pyvalue.Dict{store.RunCoverage + "/tcm": failed, store.RunEvaluation + "/retrieval": failed}
	for _, path := range []string{"/datasets/kb-1/coverage", "/datasets/kb-1/evaluation"} {
		if _, _, data, raw := env.call(t, "GET", path, "user-1", ""); data["status"] != "error" ||
			data["error"] != "eval run store failed: disk full" {
			t.Errorf("GET %s: %s", path, raw)
		}
	}
}

// probeCaller answers symbol_maps frames for one worker generation: the first
// call answers, every later one is busy (a job holds the only worker) unless
// busyFirst makes the first calls busy and later ones answer.
type probeCaller struct {
	calls     atomic.Int64
	busyFirst int64
}

func (p *probeCaller) Call(ctx context.Context, request []byte) ([]byte, error) {
	answer, _, err := p.CallGeneration(ctx, request)
	return answer, err
}

func (p *probeCaller) CallGeneration(_ context.Context, request []byte) ([]byte, uint64, error) {
	n := p.calls.Add(1)
	if (p.busyFirst == 0 && n > 1) || n <= p.busyFirst {
		return nil, 0, worker.ErrBusy
	}
	var frame struct {
		RequestID string `json:"request_id"`
	}
	_ = json.Unmarshal(request, &frame)
	return []byte(`{"type":"result","request_id":"` + frame.RequestID + `","ok":true,"rerank_fallback":[],` +
		`"maps":{"maps":[],"available":["music","tcm"],"available_error":null,"known_domains":["music","tcm"],"listing_errors":[]}}`), 1, nil
}

// R-j through the handler: with a valid cache a start for a new key while a
// job holds the only probe worker answers running and makes no probe call;
// with an empty cache a busy pool is retried (1 s, 2 s) in the detached fetch,
// within its RefreshBudget (RC-237 (c)), and the job starts.
func TestStartCoverageProbeCache(t *testing.T) {
	env := newEvalEnv(t)
	caller := &probeCaller{}
	env.h.Maps = &route.SymbolMapsCache{Probe: &route.Probe{Pool: caller}, Generation: func() uint64 { return 1 },
		RefreshBudget: time.Hour}
	for _, user := range []string{"user-1", "user-2"} {
		if code, _, data, raw := env.call(t, "POST", "/datasets/kb-1/coverage", user, `{"symbol_map": "tcm"}`); code != 0 ||
			data["status"] != "running" {
			t.Fatalf("%s: %s", user, raw)
		}
	}
	if n := caller.calls.Load(); n != 1 || len(env.jobs.coverage) != 2 {
		t.Fatalf("%d probe calls, %d jobs; want 1 and 2", n, len(env.jobs.coverage))
	}

	env = newEvalEnv(t)
	caller = &probeCaller{busyFirst: 2}
	var sleeps []time.Duration
	var deadline time.Duration
	env.h.Maps = &route.SymbolMapsCache{Probe: &route.Probe{Pool: caller}, Generation: func() uint64 { return 1 },
		RefreshBudget: time.Hour, Sleep: func(ctx context.Context, d time.Duration) error {
			sleeps = append(sleeps, d)
			if until, ok := ctx.Deadline(); ok {
				deadline = time.Until(until)
			}
			return nil
		}}
	if code, _, _, raw := env.call(t, "POST", "/datasets/kb-1/coverage", "user-1", `{"symbol_map": "tcm"}`); code != 0 {
		t.Fatalf("%s", raw)
	}
	if len(sleeps) != 2 || sleeps[0] != time.Second || sleeps[1] != 2*time.Second || deadline < 59*time.Minute ||
		deadline > time.Hour || len(env.jobs.coverage) != 1 {
		t.Errorf("busy retries %v within %v (want RefreshBudget), jobs %v", sleeps, deadline, env.jobs.coverage)
	}
}

// heldProbe answers symbol_maps for generation 1 once release is closed; each
// call first sends its context to entered.
type heldProbe struct {
	entered chan context.Context
	release chan struct{}
}

func (h *heldProbe) Call(ctx context.Context, request []byte) ([]byte, error) {
	answer, _, err := h.CallGeneration(ctx, request)
	return answer, err
}

func (h *heldProbe) CallGeneration(ctx context.Context, request []byte) ([]byte, uint64, error) {
	h.entered <- ctx
	select {
	case <-h.release:
	case <-ctx.Done():
		return nil, 0, worker.ErrStopped
	}
	var frame struct {
		RequestID string `json:"request_id"`
	}
	_ = json.Unmarshal(request, &frame)
	return []byte(`{"type":"result","request_id":"` + frame.RequestID + `","ok":true,"rerank_fallback":[],` +
		`"maps":{"maps":[],"available":["music","tcm"],"available_error":null,"known_domains":["music","tcm"],"listing_errors":[]}}`), 1, nil
}

// RC-237 (c) H1: a request that ends while R2 waits for symbol_maps answers
// not ready and starts no job, and never ends the probe call (ending it would
// kill the probe pool's only worker); the call then fills the cache.
func TestStartCoverageRequestEndNeverEndsTheProbeCall(t *testing.T) {
	env := newEvalEnv(t)
	probe := &heldProbe{entered: make(chan context.Context, 2), release: make(chan struct{})}
	cache := &route.SymbolMapsCache{Probe: &route.Probe{Pool: probe}, Generation: func() uint64 { return 1 },
		RefreshBudget: time.Hour}
	env.h.Maps = cache
	reqCtx, cancelReq := context.WithCancel(context.Background())
	req := httptest.NewRequest("POST", "/datasets/kb-1/coverage", strings.NewReader(`{"symbol_map": "tcm"}`)).
		WithContext(reqCtx)
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("X-User", "user-1")
	w := httptest.NewRecorder()
	served := make(chan struct{})
	go func() {
		defer close(served)
		env.engine.ServeHTTP(w, req)
	}()
	var probeCtx context.Context
	select {
	case probeCtx = <-probe.entered:
	case <-time.After(10 * time.Second):
		t.Fatal("R2 made no probe call")
	}
	cancelReq()
	select {
	case <-served:
	case <-time.After(10 * time.Second):
		t.Fatal("R2 did not answer after its request ended")
	}
	var answer map[string]any
	_ = json.Unmarshal(w.Body.Bytes(), &answer)
	if answer["code"] != float64(102) || answer["message"] != refuseNotReady || len(env.jobs.coverage) != 0 {
		t.Fatalf("R2 after its request ended: %s, jobs %v", w.Body.String(), env.jobs.coverage)
	}
	if probeCtx.Err() != nil {
		t.Fatal("the request's end ended the probe call")
	}
	close(probe.release)
	deadline := time.Now().Add(10 * time.Second)
	for cache.Cached() == nil {
		if time.Now().After(deadline) {
			t.Fatal("the detached fetch did not fill the cache")
		}
		time.Sleep(time.Millisecond)
	}
}

// deadlineMaps records the context R2 waits under.
type deadlineMaps struct {
	fakeEvalMaps
	deadline time.Time
	set      bool
}

func (m *deadlineMaps) Await(ctx context.Context) (*route.SymbolMaps, error) {
	m.deadline, m.set = ctx.Deadline()
	return evalSymbolMaps(), nil
}

// RC-237 (c) H3: R2 waits at most forkEvalMapsDeadline (R-i: R2 never hangs
// past its request deadline, though the fetch runs within the longer probe
// start-up budget).
func TestStartCoverageWaitIsBounded(t *testing.T) {
	env := newEvalEnv(t)
	maps := &deadlineMaps{}
	env.h.Maps = maps
	if code, _, _, raw := env.call(t, "POST", "/datasets/kb-1/coverage", "user-1", `{"symbol_map": "tcm"}`); code != 0 {
		t.Fatalf("%s", raw)
	}
	if left := time.Until(maps.deadline); !maps.set || left > forkEvalMapsDeadline || left < forkEvalMapsDeadline-time.Second {
		t.Fatalf("R2 waited under deadline %v (set %v), want %v", left, maps.set, forkEvalMapsDeadline)
	}
}

// One encoder: a WP9 envelope is the fork's jsonify bytes (sorted keys, compact
// separators, ensure_ascii, lone surrogates escaped, trailing newline). The
// expected bytes were printed by the vendored api_utils.get_json_result /
// get_data_error_result under a Quart app context in the lab image (CPython
// 3.13.11, wp9_mutation.md "one envelope encoder").
func TestEnvelopesAreTheForksJsonify(t *testing.T) {
	data, err := pyvalue.JSONLoads(`{"summary": {"total": 3, "merge": 1, "\u00c4": 0.0}, "ab_result": null, `+
		`"name": "\u00e9\ud800\ud83d\ude00<&>/", "x": 1.0, "big": 1180591620717411303424, `+
		`"list": [true, null, 0.5, -0.0, NaN], "B": "z"}`, 16, pyvalue.SurrogatePass)
	if err != nil {
		t.Fatal(err)
	}
	for _, c := range []struct {
		write func(*gin.Context)
		want  string
	}{
		{func(c *gin.Context) { evalSuccess(c, data) },
			`{"code":0,"data":{"B":"z","ab_result":null,"big":1180591620717411303424,"list":[true,null,0.5,-0.0,NaN],` +
				`"name":"\u00e9\ud800\ud83d\ude00<&>/","summary":{"merge":1,"total":3,"\u00c4":0.0},"x":1.0},"message":"success"}` + "\n"},
		{func(c *gin.Context) { evalError(c, 102, "You don't own the dataset kb\xed\xa0\x80.") },
			`{"code":102,"message":"You don't own the dataset kb\ud800."}` + "\n"},
		{func(c *gin.Context) { evalJSONResult(c, 100, "RuntimeError('x')") },
			`{"code":100,"data":null,"message":"RuntimeError('x')"}` + "\n"},
	} {
		w := httptest.NewRecorder()
		ctx, _ := gin.CreateTestContext(w)
		c.write(ctx)
		if got := w.Body.String(); got != c.want {
			t.Errorf("envelope\n got %q\nwant %q", got, c.want)
		}
	}
}
