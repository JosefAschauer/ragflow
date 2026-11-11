package handler

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"ragflow/internal/forkeval/jobs"
	"ragflow/internal/forkeval/store"
	"ragflow/internal/forkquery/route"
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

type fakeEvalMaps struct{ err error }

func (m fakeEvalMaps) Get(context.Context) (*route.SymbolMaps, error) {
	if m.err != nil {
		return nil, m.err
	}
	return &route.SymbolMaps{Available: []string{"tcm", "music"}, KnownDomains: []string{"tcm", "music"}}, nil
}

type jobStart struct{ user, dataset, key string }

type fakeJobs struct {
	mu       sync.Mutex
	coverage []jobStart
	eval     []jobStart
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

func (f fakeFeedback) CitationFeedback(context.Context, string, string, string, string, *pyvalue.Dict, time.Time) (*pyvalue.Dict, int, string, error) {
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
		Detect: func(context.Context, []string, []string) []string { return []string{"tcm"} },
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
	env.h.Detect = func(context.Context, []string, []string) []string { return nil }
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

// R-d: R3 without a map answers the caller's most recently started run; a
// done run carries its result, an error run its error; another user's runs
// are not visible.
func TestGetCoverageRuns(t *testing.T) {
	env := newEvalEnv(t)
	put := func(user, key string, started float64, status string) {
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
	put("user-1", "tcm", 10, "done")
	put("user-1", "music", 20, "error")
	put("user-1", "astro", 20, "done") // max(key=started_at): the first of equal keys wins
	put("user-2", "astro", 30, "running")
	_, _, data, raw := env.call(t, "GET", "/datasets/kb-1/coverage", "user-1", "")
	if data["symbol_map"] != "music" || data["error"] != "boom" || data["status"] != "error" {
		t.Errorf("latest: %s", raw)
	}
	if strings.Contains(raw, "user_id") {
		t.Errorf("user_id leaked: %s", raw)
	}
	_, _, _, raw = env.call(t, "GET", "/datasets/kb-1/coverage?symbol_map=tcm", "user-1", "")
	if !strings.Contains(raw, `"total": 1.0`) || !strings.Contains(raw, `"done": 0`) {
		t.Errorf("named done run (result total kept a float, done defaulted): %s", raw)
	}
	if _, _, data, _ := env.call(t, "GET", "/datasets/kb-1/coverage?symbol_map=astro", "user-2", ""); data["status"] != "running" {
		t.Errorf("user-2's own run: %v", data)
	}
	if _, _, data, _ := env.call(t, "GET", "/datasets/kb-1/coverage?symbol_map=nothing", "user-1", ""); data["status"] != "none" {
		t.Errorf("no run of that map: %v", data)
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
	if code != 0 || !strings.Contains(raw, `"page": 1.0`) || !strings.Contains(raw, `"source": "managed"`) {
		t.Fatalf("PUT: %s", raw)
	}
	if code, msg, _, _ := env.call(t, "PUT", "/datasets/kb-1/gold_cases", "user-1", `{"cases": {}}`); code != 102 ||
		msg != "`cases` must be a list" {
		t.Errorf("cases not a list: %v %q", code, msg)
	}
	_, _, data, raw := env.call(t, "GET", "/datasets/kb-1/gold_cases", "user-1", "")
	if data["managed"] == nil || data["gold_set"] == nil || !strings.Contains(raw, `"page": 1.0`) {
		t.Errorf("GET: %s", raw)
	}
}

// R8: a corrupt record file answers the fork's exception (code 100), never an
// empty summary.
func TestAbstainEval(t *testing.T) {
	env := newEvalEnv(t)
	if _, _, data, raw := env.call(t, "GET", "/datasets/kb-1/abstain_eval", "user-1", ""); data["ab_result"] != nil ||
		!strings.Contains(raw, `"total": 0`) {
		t.Errorf("empty: %s", raw)
	}
	dir := filepath.Join(env.root, "artifact_gold")
	_ = os.MkdirAll(dir, 0o755)
	_ = os.WriteFile(filepath.Join(dir, "kb-1.json"), []byte(`{"records": [{"candidate_key": "a", "label": "merge"}, `+
		`{"candidate_key": "b"}, {"candidate_key": "c", "label": "split"}]}`), 0o644)
	if _, _, _, raw := env.call(t, "GET", "/datasets/kb-1/abstain_eval", "user-1", ""); !strings.Contains(raw,
		`"summary": {"total": 3, "merge": 1, "split": 1, "unsure": 0, "unlabelled": 1, "invalid": 0}`) {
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
	if msg != "No authorization." || !strings.Contains(raw, `"data": false`) || !strings.Contains(raw, `"code": 109`) {
		t.Errorf("109: %s", raw)
	}
}
