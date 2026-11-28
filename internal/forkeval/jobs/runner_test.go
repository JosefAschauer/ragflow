package jobs

import (
	"context"
	"encoding/json"
	"errors"
	"math"
	"math/big"
	"os"
	"reflect"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"ragflow/internal/forkeval/py"
	"ragflow/internal/forkeval/store"
	"ragflow/internal/forkquery/route"
	"ragflow/internal/pyvalue"
)

const (
	testUser = "user-1"
	testDS   = "c0ffee01c0ffee01c0ffee01c0ffee01"
)

func loads(t *testing.T, text string) any {
	t.Helper()
	v, err := pyvalue.JSONLoads(text, 64, pyvalue.SurrogatePass)
	if err != nil {
		t.Fatalf("JSONLoads(%.60s): %v", text, err)
	}
	return v
}

// ---------------------------------------------------------------- fakes

// memStore is RunStore in memory.
type memStore struct {
	mu   sync.Mutex
	runs map[string]*pyvalue.Dict
	gold []any
	err  error
	// hook sees every state about to be written (m.mu held); a non-nil
	// answer refuses the write.
	hook   func(next *pyvalue.Dict) error
	writes int
}

func (m *memStore) UpdateRun(datasetID, userID, kind, key string, update func(*pyvalue.Dict) *pyvalue.Dict) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.runs == nil {
		m.runs = map[string]*pyvalue.Dict{}
	}
	k := datasetID + "/" + userID + "/" + kind + "/" + key
	next := update(m.runs[k])
	if m.hook != nil {
		if err := m.hook(next); err != nil {
			return err
		}
	}
	if next != nil {
		m.runs[k] = next
		m.writes++
	}
	return nil
}

func (m *memStore) writeCount() int {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.writes
}

func (m *memStore) GoldSet(string) ([]any, error) { return m.gold, m.err }

func (m *memStore) run(kind, key string) *pyvalue.Dict {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.runs[testDS+"/"+testUser+"/"+kind+"/"+key]
}

type mapsFake struct {
	err   error
	calls int32
	// answer replaces the default answer (the tcm map) when set.
	answer *route.SymbolMaps
}

func (f *mapsFake) Get(context.Context) (*route.SymbolMaps, error) {
	atomic.AddInt32(&f.calls, 1)
	if f.err != nil {
		return nil, f.err
	}
	if f.answer != nil {
		return f.answer, nil
	}
	return &route.SymbolMaps{Available: []string{"tcm"}, KnownDomains: []string{"tcm"}, ListingErrors: []string{}}, nil
}

// world answers retrievals per query (a script of errors, then chunks) and
// the pure frames from tables.
type world struct {
	mu        sync.Mutex
	retrieved []string
	legs      []route.FrameLegs // of each RetrieveLegs call
	attempts  map[string]int
	// script[query] are the answers of successive attempts; past its end the
	// last one repeats. nil error: one chunk {"q": query}.
	script   map[string][]error
	chunks   map[string][]*pyvalue.Dict
	ground   map[string]route.Ground // by query
	groundFn func(chunks []*pyvalue.Dict, terms []string) (*route.Ground, error)
	plan     *route.CoveragePlan
	scoreFn  func(gold *pyvalue.Dict, chunks []*pyvalue.Dict) (*pyvalue.Dict, error)
	scored   []string
	inFlight int32
	maxIn    int32
	block    chan struct{}
	delay    time.Duration // every probe call holds its slot this long
}

func (w *world) enter() func() {
	n := atomic.AddInt32(&w.inFlight, 1)
	for {
		m := atomic.LoadInt32(&w.maxIn)
		if n <= m || atomic.CompareAndSwapInt32(&w.maxIn, m, n) {
			break
		}
	}
	time.Sleep(w.delay)
	return func() { atomic.AddInt32(&w.inFlight, -1) }
}

func (w *world) RetrieveLegs(_ context.Context, userID string, _ time.Time, payload *pyvalue.Dict, legs route.FrameLegs) (route.LegsAnswer, error) {
	defer w.enter()()
	q, _ := payload.Get("question")
	query := q.(string)
	if w.block != nil {
		<-w.block
	}
	w.mu.Lock()
	w.retrieved = append(w.retrieved, query)
	w.legs = append(w.legs, legs)
	if w.attempts == nil {
		w.attempts = map[string]int{}
	}
	n := w.attempts[query]
	w.attempts[query]++
	script := w.script[query]
	w.mu.Unlock()
	if len(script) > 0 {
		if n >= len(script) {
			n = len(script) - 1
		}
		if script[n] != nil {
			return route.LegsAnswer{}, script[n]
		}
	}
	if c, ok := w.chunks[query]; ok {
		return route.LegsAnswer{Chunks: c}, nil
	}
	chunk := pyvalue.NewDict()
	chunk.Set("q", query)
	return route.LegsAnswer{Chunks: []*pyvalue.Dict{chunk}}, nil
}

func (w *world) CoveragePlan(context.Context, string) (*route.CoveragePlan, error) {
	defer w.enter()()
	return w.plan, nil
}

func (w *world) Ground(_ context.Context, chunks []*pyvalue.Dict, terms []string) (*route.Ground, error) {
	defer w.enter()()
	if w.groundFn != nil {
		return w.groundFn(chunks, terms)
	}
	q, _ := chunks[0].Get("q")
	g := w.ground[q.(string)]
	return &g, nil
}

func (w *world) Score(_ context.Context, gold *pyvalue.Dict, chunks []*pyvalue.Dict) (*pyvalue.Dict, error) {
	defer w.enter()()
	q, _ := gold.Get("question")
	w.mu.Lock()
	if _, isText := q.(string); isText {
		w.scored = append(w.scored, pyvalue.Str(q))
	} else {
		w.scored = append(w.scored, py.TypeName(q)+":"+pyvalue.Str(q))
	}
	w.mu.Unlock()
	return w.scoreFn(gold, chunks)
}

func (w *world) count(query string) int {
	w.mu.Lock()
	defer w.mu.Unlock()
	return w.attempts[query]
}

type harness struct {
	r       *Runner
	store   *memStore
	maps    *mapsFake
	w       *world
	sleeps  []time.Duration
	domains int32
	// detect answers Deps.Domains when set (else no domain, no error).
	detect DomainDetector
}

func newHarness(t *testing.T, w *world, cfg Config) *harness {
	t.Helper()
	h := &harness{store: &memStore{}, maps: &mapsFake{}, w: w}
	if cfg.Workers == 0 {
		cfg = Config{Workers: 1, CallTimeout: time.Minute, StartupBudget: time.Minute, CoverageTopK: 10,
			CoverageCoveredRank: 3, EvalTopK: 10, CoverageMaxQueries: cfg.CoverageMaxQueries}
	}
	var sleepMu sync.Mutex
	h.r = New(cfg, Deps{Retriever: w, Probe: w, Maps: h.maps, Store: h.store,
		Domains: func(ctx context.Context, kbIDs []string, known []string) ([]string, error) {
			atomic.AddInt32(&h.domains, 1)
			if h.detect != nil {
				return h.detect(ctx, kbIDs, known)
			}
			return nil, nil
		},
		Now: func() time.Time { return time.Unix(1000, 0) },
		Sleep: func(ctx context.Context, d time.Duration) error {
			sleepMu.Lock()
			h.sleeps = append(h.sleeps, d)
			sleepMu.Unlock()
			return ctx.Err()
		}})
	t.Cleanup(h.r.Stop)
	return h
}

// runCoverage starts one coverage job and waits for its end.
func (h *harness) runCoverage(t *testing.T) *pyvalue.Dict {
	t.Helper()
	if _, err := h.r.StartCoverage(testUser, testDS, "tcm"); err != nil {
		t.Fatal(err)
	}
	h.r.wg.Wait()
	return h.store.run(store.RunCoverage, "tcm")
}

func (h *harness) runEvaluation(t *testing.T) *pyvalue.Dict {
	t.Helper()
	if _, err := h.r.StartEvaluation(testUser, testDS, "retrieval"); err != nil {
		t.Fatal(err)
	}
	h.r.wg.Wait()
	return h.store.run(store.RunEvaluation, "retrieval")
}

func plan(probes ...route.CoverageProbe) *route.CoveragePlan {
	return &route.CoveragePlan{Probes: probes, VocabularyGaps: map[string][]string{}}
}

func probe(concept string, queries ...string) route.CoverageProbe {
	return route.CoverageProbe{Concept: concept, Queries: queries, Terms: queries}
}

func lab(code string) error {
	return &route.Error{Code: 100, Lab: code, Message: "lab failure " + code}
}

// exc is a worker exception as the route answers it: the message is the
// route's rendering (server_error_response's repr), Str its str(e).
func exc(msg string) error {
	return &route.Error{Code: 100, Message: "RuntimeError('" + msg + "')", Exception: true, Str: msg}
}
func boundary(b string) error { return &route.Error{Code: 100, Lab: route.FailBoundary, Boundary: b} }

func field(t *testing.T, d *pyvalue.Dict, path ...string) any {
	t.Helper()
	var v any = d
	for _, p := range path {
		dict, ok := v.(*pyvalue.Dict)
		if !ok {
			t.Fatalf("%v: not a dict at %s", path, p)
		}
		v, _ = dict.Get(p)
	}
	return v
}

func asInt(v any) int64 {
	if n, ok := v.(*big.Int); ok {
		return n.Int64()
	}
	return -1
}

// bucketOf answers the bucket and row of a concept in a coverage result.
func bucketOf(t *testing.T, result *pyvalue.Dict, concept string) (string, *pyvalue.Dict) {
	t.Helper()
	buckets := field(t, result, "buckets").(*pyvalue.Dict)
	for _, name := range buckets.Keys() {
		list, _ := buckets.Get(name)
		for _, item := range list.([]any) {
			row := item.(*pyvalue.Dict)
			if c, _ := row.Get("concept"); c == concept {
				return name, row
			}
		}
	}
	t.Fatalf("concept %s in no bucket: %s", concept, pyvalue.JSONDumps(result))
	return "", nil
}

// ---------------------------------------------------------------- goldens (the vendored runners)

const goldenFile = "../../../vision_sidecar/testdata/wp9_store_goldens.json"

type runnerGoldens struct {
	Runners struct {
		Coverage []struct {
			MaxQueries     int    `json:"max_queries"`
			PlanJSON       string `json:"plan_json"`
			RetrievalsJSON string `json:"retrievals_json"`
			GroundCalls    []struct {
				ChunksJSON string   `json:"chunks_json"`
				Terms      []string `json:"terms"`
				Result     []any    `json:"result"`
			} `json:"ground_calls"`
			ResultJSON string `json:"result_json"`
		} `json:"coverage"`
		Evaluation []struct {
			CasesJSON      string   `json:"cases_json"`
			RetrievalsJSON string   `json:"retrievals_json"`
			Questions      []string `json:"questions"`
			RowsJSON       string   `json:"rows_json"`
			ResultJSON     string   `json:"result_json"`
		} `json:"evaluation"`
	} `json:"runners"`
}

func loadRunnerGoldens(t *testing.T) *runnerGoldens {
	t.Helper()
	raw, err := os.ReadFile(goldenFile)
	if err != nil {
		t.Fatal(err)
	}
	var g runnerGoldens
	if err := json.Unmarshal(raw, &g); err != nil {
		t.Fatal(err)
	}
	return &g
}

// withoutD3 removes the lab's RC-a additions (D3) from a coverage result.
func withoutD3(t *testing.T, result *pyvalue.Dict) *pyvalue.Dict {
	t.Helper()
	if n := asInt(field(t, result, "summary", "unprobed")); n != 0 {
		t.Errorf("unprobed %d in an all-success run", n)
	}
	if n := asInt(field(t, result, "failed_queries")); n != 0 {
		t.Errorf("failed_queries %d in an all-success run", n)
	}
	field(t, result, "summary").(*pyvalue.Dict).Pop("unprobed")
	field(t, result, "buckets").(*pyvalue.Dict).Pop("unprobed")
	result.Pop("failed_queries")
	buckets := field(t, result, "buckets").(*pyvalue.Dict)
	for _, name := range buckets.Keys() {
		list, _ := buckets.Get(name)
		for _, item := range list.([]any) {
			item.(*pyvalue.Dict).Pop("failed_queries")
		}
	}
	return result
}

// J1-J3, W12: with every query answered, the coverage result equals the
// vendored _run_coverage_job's (max_queries 0 and 2), less the D3 fields.
func TestCoverageEqualsTheForksRunner(t *testing.T) {
	g := loadRunnerGoldens(t)
	if len(g.Runners.Coverage) != 2 {
		t.Fatalf("%d coverage cells", len(g.Runners.Coverage))
	}
	for _, cell := range g.Runners.Coverage {
		var p route.CoveragePlan
		if err := json.Unmarshal([]byte(cell.PlanJSON), &p); err != nil {
			t.Fatal(err)
		}
		retrievals := loads(t, cell.RetrievalsJSON).(*pyvalue.Dict)
		w := &world{plan: &p, chunks: map[string][]*pyvalue.Dict{}}
		for _, q := range retrievals.Keys() {
			list, _ := retrievals.Get(q)
			for _, c := range list.([]any) {
				w.chunks[q] = append(w.chunks[q], c.(*pyvalue.Dict))
			}
		}
		grounds := map[string]route.Ground{}
		for _, call := range cell.GroundCalls {
			key := pyvalue.JSONDumps(loads(t, call.ChunksJSON)) + "|" + strings.Join(call.Terms, "\x00")
			grounds[key] = route.Ground{Rank: int64(call.Result[0].(float64)), Term: call.Result[1].(string), Branch: call.Result[2].(string)}
		}
		w.groundFn = func(chunks []*pyvalue.Dict, terms []string) (*route.Ground, error) {
			list := make([]any, len(chunks))
			for i, c := range chunks {
				list[i] = c
			}
			g, ok := grounds[pyvalue.JSONDumps(list)+"|"+strings.Join(terms, "\x00")]
			if !ok {
				t.Errorf("max_queries %d: a ground call the fork did not make", cell.MaxQueries)
			}
			return &g, nil
		}
		h := newHarness(t, w, Config{CoverageMaxQueries: cell.MaxQueries})
		run := h.runCoverage(t)
		if s := field(t, run, "status"); s != "done" {
			t.Fatalf("max_queries %d: %s", cell.MaxQueries, pyvalue.JSONDumps(run))
		}
		got := withoutD3(t, field(t, run, "result").(*pyvalue.Dict))
		if g, want := pyvalue.JSONDumps(got), pyvalue.JSONDumps(loads(t, cell.ResultJSON)); g != want {
			t.Errorf("max_queries %d\n got %s\nwant %s", cell.MaxQueries, g, want)
		}
	}
}

// J12, J13, J15, J17 and the non-finite question: the evaluation result
// equals the vendored _run_retrieval_eval's, the question sent to retrieval
// is the runner's str(q or "").strip(), and a non-finite question is scored
// as that text (the row carries the text where the fork's carries the float).
func TestEvaluationEqualsTheForksRunner(t *testing.T) {
	g := loadRunnerGoldens(t)
	if len(g.Runners.Evaluation) < 4 {
		t.Fatalf("%d evaluation cells", len(g.Runners.Evaluation))
	}
	for i, cell := range g.Runners.Evaluation {
		retrievals := loads(t, cell.RetrievalsJSON).(*pyvalue.Dict)
		rows := loads(t, cell.RowsJSON).(*pyvalue.Dict)
		w := &world{chunks: map[string][]*pyvalue.Dict{}, script: map[string][]error{}}
		for _, q := range retrievals.Keys() {
			v, _ := retrievals.Get(q)
			if text, isText := v.(string); isText {
				w.script[q] = []error{exc(strings.TrimPrefix(text, "raise:"))}
				continue
			}
			for _, c := range v.([]any) {
				w.chunks[q] = append(w.chunks[q], c.(*pyvalue.Dict))
			}
		}
		w.scoreFn = func(gold *pyvalue.Dict, _ []*pyvalue.Dict) (*pyvalue.Dict, error) {
			q, _ := gold.Get("question")
			row, _ := rows.Get(pyvalue.Strip(py.StrOr(q)))
			out := copyRun(row.(*pyvalue.Dict))
			out.Set("question", q) // the worker's row echoes the case it was sent
			return out, nil
		}
		h := newHarness(t, w, Config{})
		h.store.gold = loads(t, cell.CasesJSON).([]any)
		run := h.runEvaluation(t)
		if s := field(t, run, "status"); s != "done" {
			t.Fatalf("cell %d: %s", i, pyvalue.JSONDumps(run))
		}
		want := loads(t, cell.ResultJSON).(*pyvalue.Dict)
		if got, w := pyvalue.JSONDumps(field(t, run, "result")), pyvalue.JSONDumps(want); got != w {
			t.Errorf("cell %d\n got %s\nwant %s", i, got, w)
		}
		var questions []string
		seen := map[string]bool{}
		for _, q := range h.w.retrieved {
			if !seen[q] { // a retried question is one runner call
				questions = append(questions, q)
				seen[q] = true
			}
		}
		if strings.Join(questions, "|") != strings.Join(cell.Questions, "|") {
			t.Errorf("cell %d: retrieved %v, the runner %v", i, questions, cell.Questions)
		}
	}
}

// J15: Round3 is CPython's round(x, 3).
func TestRound3IsPythons(t *testing.T) {
	for _, c := range []struct{ x, want float64 }{{0.0625, 0.062}, {0.0635, 0.064}, {0.0645, 0.065}, {2.675, 2.675},
		{0.1235, 0.123}, {1.0 / 3, 0.333}, {2.0 / 3, 0.667}, {0.0005, 0.001}, {0.0015, 0.002}, {-0.0625, -0.062},
		{0.9995, 1.0}, {0.7, 0.7}, {1.0, 1.0}, {0.0, 0.0}} {
		if got := Round3(c.x); got != c.want {
			t.Errorf("round(%v, 3) = %v, CPython %v", c.x, got, c.want)
		}
	}
}

// ---------------------------------------------------------------- coverage classes (§3.6)

// J1: a hit at rank 2 on the first query ends the concept; J2 weak; J3 absent
// (a concept without a hit reports its first query).
func TestCoverageBuckets(t *testing.T) {
	w := &world{plan: plan(probe("a", "a1", "a2"), probe("b", "b1"), probe("c", "c1", "c2")),
		ground: map[string]route.Ground{"a1": {Rank: 2, Term: "a1", Branch: "text"}, "b1": {Rank: 7, Term: "b1", Branch: "vision"}}}
	h := newHarness(t, w, Config{})
	result := field(t, h.runCoverage(t), "result").(*pyvalue.Dict)
	for concept, want := range map[string]string{"a": "covered", "b": "weak", "c": "absent"} {
		if got, _ := bucketOf(t, result, concept); got != want {
			t.Errorf("%s in %s, want %s", concept, got, want)
		}
	}
	if w.count("a2") != 0 {
		t.Error("J1: the second query ran after a covered hit")
	}
	if _, row := bucketOf(t, result, "c"); field(t, row, "query") != "c1" || w.count("c2") != 1 {
		t.Errorf("J3: absent row %s", pyvalue.JSONDumps(row))
	}
}

// Checkpoints (D2): a running job's persisted done and total follow its
// progress, so R3/R7 read them while it runs.
func TestRunsCheckpointProgress(t *testing.T) {
	reached, release := make(chan struct{}), make(chan struct{})
	w := &world{plan: plan(probe("a", "a1"), probe("b", "b1"))}
	w.groundFn = func(chunks []*pyvalue.Dict, _ []string) (*route.Ground, error) {
		if q, _ := chunks[0].Get("q"); q == "b1" {
			close(reached)
			<-release
		}
		return &route.Ground{}, nil
	}
	h := newHarness(t, w, Config{})
	if _, err := h.r.StartCoverage(testUser, testDS, "tcm"); err != nil {
		t.Fatal(err)
	}
	<-reached
	run := h.store.run(store.RunCoverage, "tcm")
	if field(t, run, "status") != "running" || asInt(field(t, run, "done")) != 1 || asInt(field(t, run, "total")) != 2 {
		t.Errorf("coverage mid-run: %s", pyvalue.JSONDumps(run))
	}
	close(release)
	h.r.wg.Wait()

	reached, release = make(chan struct{}), make(chan struct{})
	w = &world{scoreFn: func(gold *pyvalue.Dict, _ []*pyvalue.Dict) (*pyvalue.Dict, error) {
		if q, _ := gold.Get("question"); q == "q2" {
			close(reached)
			<-release
		}
		return recallRow(gold, 1.0), nil
	}}
	h = newHarness(t, w, Config{})
	h.store.gold = []any{evalCase("q1"), evalCase("q2")}
	if _, err := h.r.StartEvaluation(testUser, testDS, "retrieval"); err != nil {
		t.Fatal(err)
	}
	<-reached
	run = h.store.run(store.RunEvaluation, "retrieval")
	if field(t, run, "status") != "running" || asInt(field(t, run, "done")) != 1 || asInt(field(t, run, "total")) != 2 {
		t.Errorf("evaluation mid-run: %s", pyvalue.JSONDumps(run))
	}
	close(release)
	h.r.wg.Wait()
}

// J4, J5, J5b: a failed query never reads as absent or weak.
func TestCoverageFailedQueries(t *testing.T) {
	w := &world{plan: plan(probe("j4", "j4a", "j4b"), probe("j5", "j5a", "j5b"), probe("j5b", "x1", "x2")),
		script: map[string][]error{"j4a": {lab(route.FailWorker)}, "j5a": {lab(route.FailWorker)}, "x1": {lab(route.FailWorker)}},
		ground: map[string]route.Ground{"j5b": {Rank: 2, Term: "t", Branch: "text"}, "x2": {Rank: 7, Term: "t", Branch: "text"}}}
	h := newHarness(t, w, Config{})
	run := h.runCoverage(t)
	result := field(t, run, "result").(*pyvalue.Dict)
	b, row := bucketOf(t, result, "j4")
	if b != "unprobed" || asInt(field(t, row, "failed_queries")) != 1 || asInt(field(t, row, "best_rank")) != 0 {
		t.Errorf("J4: %s %s", b, pyvalue.JSONDumps(row))
	}
	if b, _ := bucketOf(t, result, "j5"); b != "covered" {
		t.Errorf("J5: %s", b)
	}
	b, row = bucketOf(t, result, "j5b")
	if b != "unprobed" || asInt(field(t, row, "best_rank")) != 7 {
		t.Errorf("J5b: %s %s", b, pyvalue.JSONDumps(row))
	}
	if asInt(field(t, result, "failed_queries")) != 3 || asInt(field(t, result, "summary", "unprobed")) != 2 {
		t.Errorf("totals %s", pyvalue.JSONDumps(result))
	}
	if w.count("j4a") != 3 {
		t.Errorf("a worker failure was tried %d times, want 3", w.count("j4a"))
	}
}

// coverageCellsGolden is the coverage result the web corpus-gaps page is
// tested on (through the handler's GET golden, internal/handler/testdata).
const coverageCellsGolden = "testdata/coverage_result_cells.json"

// U3 G-a: one concept per page cell. Rank 3 stops a concept's query loop, so
// a failed or deeper query comes first.
func TestCoverageResultGolden(t *testing.T) {
	text := func(rank int64) route.Ground { return route.Ground{Rank: rank, Term: "t", Branch: "text"} }
	w := &world{plan: plan(probe("ab", "ab1"), probe("wk", "wk1"), probe("cv", "cv1"), probe("cvf", "cvf1", "cvf2"),
		probe("up0", "up01"), probe("up7", "up71", "up72"), probe("mb", "mb1", "mb2")),
		script: map[string][]error{"cvf1": {lab(route.FailWorker)}, "up01": {lab(route.FailWorker)},
			"up71": {lab(route.FailWorker)}},
		ground: map[string]route.Ground{"wk1": text(5), "cv1": text(1), "cvf2": text(2), "up72": text(7),
			"mb1": text(5), "mb2": {Rank: 2, Term: "v", Branch: "vision"}}}
	h := newHarness(t, w, Config{})
	result := field(t, h.runCoverage(t), "result").(*pyvalue.Dict)
	for concept, want := range map[string]string{"ab": "absent", "wk": "weak", "cv": "covered", "cvf": "covered",
		"up0": "unprobed", "up7": "unprobed", "mb": "covered"} {
		if b, _ := bucketOf(t, result, concept); b != want {
			t.Errorf("%s in %s, want %s", concept, b, want)
		}
	}
	if _, row := bucketOf(t, result, "cvf"); asInt(field(t, row, "failed_queries")) != 1 {
		t.Errorf("cvf: %s", pyvalue.JSONDumps(row))
	}
	if _, row := bucketOf(t, result, "up7"); asInt(field(t, row, "best_rank")) != 7 {
		t.Errorf("up7: %s", pyvalue.JSONDumps(row))
	}
	if _, row := bucketOf(t, result, "mb"); pyvalue.JSONDumps(field(t, row, "branches")) != `["text", "vision"]` ||
		field(t, row, "branch") != "vision" {
		t.Errorf("mb: %s", pyvalue.JSONDumps(row))
	}
	var counted, rowFailed int64
	for _, name := range []string{"absent", "weak", "covered", "unprobed"} {
		counted += asInt(field(t, result, "summary", name))
		for _, item := range field(t, result, "buckets", name).([]any) {
			rowFailed += asInt(field(t, item.(*pyvalue.Dict), "failed_queries"))
		}
	}
	if total := asInt(field(t, result, "total")); counted != total || total != 7 {
		t.Errorf("summary counts %d, total %d", counted, total)
	}
	if top := asInt(field(t, result, "failed_queries")); rowFailed != top || top != 3 {
		t.Errorf("row failed_queries %d, top-level %d", rowFailed, top)
	}
	got := pyvalue.JSONDumps(result) + "\n"
	if os.Getenv("UPDATE_GOLDEN") == "1" {
		if err := os.WriteFile(coverageCellsGolden, []byte(got), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	want, err := os.ReadFile(coverageCellsGolden)
	if err != nil {
		t.Fatal(err)
	}
	if got != string(want) {
		t.Errorf("coverage result differs from %s (UPDATE_GOLDEN=1 rewrites it):\n%s", coverageCellsGolden, got)
	}
}

// J5c: every concept unprobed with some query succeeding is done, not error.
func TestCoverageAllUnprobedIsDone(t *testing.T) {
	w := &world{plan: plan(probe("a", "a1", "a2"), probe("b", "b1", "b2")),
		script: map[string][]error{"a1": {lab(route.FailBusy)}, "b1": {lab(route.FailBusy)}},
		ground: map[string]route.Ground{"a2": {Rank: 7, Term: "t", Branch: "text"}, "b2": {Rank: 8, Term: "t", Branch: "text"}}}
	run := newHarness(t, w, Config{}).runCoverage(t)
	if s := field(t, run, "status"); s != "done" || asInt(field(t, run, "result", "summary", "unprobed")) != 2 {
		t.Fatalf("J5c: %s", pyvalue.JSONDumps(run))
	}
}

// J6, J6b, J7: retries per class.
func TestCoverageRetries(t *testing.T) {
	w := &world{plan: plan(probe("busy", "busy1"), probe("deadline", "dl1"), probe("exc", "e1"), probe("exc3", "e3")),
		script: map[string][]error{
			"busy1": {lab(route.FailBusy), lab(route.FailBusy), nil},
			"dl1":   {lab(route.FailDeadline)},
			"e1":    {exc("embedding down"), exc("embedding down"), nil},
			"e3":    {exc("embedding down")},
		},
		ground: map[string]route.Ground{"busy1": {Rank: 1, Term: "t", Branch: "text"}, "e1": {Rank: 1, Term: "t", Branch: "text"}}}
	h := newHarness(t, w, Config{})
	result := field(t, h.runCoverage(t), "result").(*pyvalue.Dict)
	if b, _ := bucketOf(t, result, "busy"); b != "covered" || w.count("busy1") != 3 {
		t.Errorf("J6: busy twice then success: %s after %d attempts", b, w.count("busy1"))
	}
	if b, _ := bucketOf(t, result, "deadline"); b != "unprobed" || w.count("dl1") != 2 {
		t.Errorf("J6b: deadline: %s after %d attempts (2)", b, w.count("dl1"))
	}
	if b, _ := bucketOf(t, result, "exc"); b != "covered" || w.count("e1") != 3 {
		t.Errorf("J7: exception twice then success: %s after %d", b, w.count("e1"))
	}
	if b, _ := bucketOf(t, result, "exc3"); b != "unprobed" || w.count("e3") != 3 {
		t.Errorf("J7: exception three times: %s after %d", b, w.count("e3"))
	}
	if len(h.sleeps) < 2 || h.sleeps[0] != time.Second || h.sleeps[1] != 2*time.Second {
		t.Errorf("backoff %v", h.sleeps)
	}
}

// J6b, J7b, J8: answers identical for every probe end the run at once.
func TestCoverageFatalAnswers(t *testing.T) {
	for name, err := range map[string]error{
		"gateway":       lab(route.FailGateway),
		"validation":    &route.Error{Code: 102, Message: "`dataset_ids` is required."},
		"kb_scope":      boundary("kb_scope"),
		"unlisted":      boundary("something_new"),
		"tag refusal":   &route.Error{Refusal: true, Code: 102, Lab: route.RefuseTagKBs, Message: "lab refused tag_kb_ids: x"},
		"malformed":     lab(route.FailResult),
		"probe value":   lab(route.FailProbeValue),
		"not lab error": errorsNew("boom"),
	} {
		w := &world{plan: plan(probe("a", "a1"), probe("b", "b1")), script: map[string][]error{"a1": {err}}}
		run := newHarness(t, w, Config{}).runCoverage(t)
		if s := field(t, run, "status"); s != "error" || w.count("a1") != 1 || w.count("b1") != 0 {
			t.Errorf("%s: %s, %d attempts", name, pyvalue.JSONDumps(run), w.count("a1"))
		}
		if name == "tag refusal" && field(t, run, "error") != "lab refused tag_kb_ids: x" {
			t.Errorf("J8 message %v", field(t, run, "error"))
		}
	}
}

type simpleErr string

func (e simpleErr) Error() string { return string(e) }

func errorsNew(s string) error { return simpleErr(s) }

// J7c (coverage): an output boundary is a failed query, the run continues.
func TestCoverageOutputBoundaryIsPerQuery(t *testing.T) {
	w := &world{plan: plan(probe("a", "a1"), probe("b", "b1")), script: map[string][]error{"a1": {boundary("output_nonfinite")}},
		ground: map[string]route.Ground{"b1": {Rank: 1, Term: "t", Branch: "text"}}}
	run := newHarness(t, w, Config{}).runCoverage(t)
	if s := field(t, run, "status"); s != "done" || w.count("a1") != 1 {
		t.Fatalf("%s", pyvalue.JSONDumps(run))
	}
	if b, _ := bucketOf(t, field(t, run, "result").(*pyvalue.Dict), "a"); b != "unprobed" {
		t.Errorf("a: %s", b)
	}
}

// J9: no probe query of the run succeeded: error, not all unprobed.
func TestCoverageEveryProbeFailed(t *testing.T) {
	w := &world{plan: plan(probe("a", "a1"), probe("b", "b1")),
		script: map[string][]error{"a1": {exc("x")}, "b1": {exc("x")}}}
	run := newHarness(t, w, Config{}).runCoverage(t)
	if s, e := field(t, run, "status"), field(t, run, "error"); s != "error" || e != "every probe failed: exception" {
		t.Fatalf("%s", pyvalue.JSONDumps(run))
	}
}

// J19: 5 consecutive transport failures abort; a success in between resets.
func TestCoverageTransportAbort(t *testing.T) {
	w := &world{plan: plan(probe("a", "q1", "q2", "q3", "q4", "q5", "q6")),
		script: map[string][]error{"q1": {lab(route.FailDeadline)}, "q2": {lab(route.FailDeadline)}, "q3": {lab(route.FailDeadline)},
			"q4": {lab(route.FailDeadline)}, "q5": {lab(route.FailDeadline)}, "q6": {lab(route.FailDeadline)}}}
	run := newHarness(t, w, Config{}).runCoverage(t)
	if e := field(t, run, "error"); e != "probe workers unavailable: worker_deadline" || w.count("q6") != 0 {
		t.Fatalf("abort: %s, q6 tried %d", pyvalue.JSONDumps(run), w.count("q6"))
	}
	w = &world{plan: plan(probe("a", "q1", "q2", "q3", "q4", "ok", "q5", "q6", "q7", "q8")),
		script: map[string][]error{"q1": {lab(route.FailDeadline)}, "q2": {lab(route.FailDeadline)}, "q3": {lab(route.FailDeadline)},
			"q4": {lab(route.FailDeadline)}, "q5": {lab(route.FailDeadline)}, "q6": {lab(route.FailDeadline)},
			"q7": {lab(route.FailDeadline)}, "q8": {lab(route.FailDeadline)}}}
	run = newHarness(t, w, Config{}).runCoverage(t)
	if s := field(t, run, "status"); s != "done" || w.count("q8") != 2 {
		t.Fatalf("4 + success + 4: %s", pyvalue.JSONDumps(run))
	}
}

// J18: the gate: no ready worker within the budget ends the run, no retrieval.
func TestJobGate(t *testing.T) {
	w := &world{plan: plan(probe("a", "a1"))}
	h := newHarness(t, w, Config{})
	h.maps.err = lab(route.FailStart)
	run := h.runCoverage(t)
	if e := field(t, run, "error"); e != "probe workers not ready: worker_start" || asInt(field(t, run, "done")) != 0 || len(w.retrieved) != 0 {
		t.Fatalf("%s", pyvalue.JSONDumps(run))
	}
}

// J10, J11: a second start of a running key answers its progress and starts
// nothing; the run lives on the runner's context (no request context at all).
func TestSecondStartAnswersProgress(t *testing.T) {
	w := &world{plan: plan(probe("a", "a1")), block: make(chan struct{})}
	h := newHarness(t, w, Config{})
	var release sync.Once
	t.Cleanup(func() { release.Do(func() { close(w.block) }) }) // before Stop: a failed check never hangs
	if p, err := h.r.StartCoverage(testUser, testDS, "tcm"); err != nil || p.Existing {
		t.Fatalf("first start %+v %v", p, err)
	}
	for i := 0; i < 500 && atomic.LoadInt32(&w.inFlight) == 0; i++ {
		time.Sleep(time.Millisecond)
	}
	p, err := h.r.StartCoverage(testUser, testDS, "tcm")
	if err != nil || !p.Existing || p.Total != 1 || p.Done != 0 {
		t.Fatalf("second start %+v %v", p, err)
	}
	if other, err := h.r.StartCoverage("user-2", testDS, "tcm"); err != nil || other.Existing {
		t.Fatalf("R-b: another user's start %+v %v", other, err)
	}
	release.Do(func() { close(w.block) })
	h.r.wg.Wait()
	if n := atomic.LoadInt32(&h.maps.calls); n != 2 {
		t.Errorf("%d job gates for two users' jobs", n)
	}
	if s := field(t, h.store.run(store.RunCoverage, "tcm"), "status"); s != "done" {
		t.Errorf("status %v", s)
	}
}

// J16: the jobs together never put more probe calls in flight than the probe
// pool has workers.
func TestSchedulerCapsProbeCalls(t *testing.T) {
	w := &world{plan: plan(probe("a", "a1", "a2", "a3"), probe("b", "b1", "b2", "b3")), delay: 5 * time.Millisecond}
	h := newHarness(t, w, Config{})
	for _, u := range []string{"u1", "u2", "u3"} {
		if _, err := h.r.StartCoverage(u, testDS, "tcm"); err != nil {
			t.Fatal(err)
		}
	}
	h.r.wg.Wait()
	if m := atomic.LoadInt32(&w.maxIn); m != 1 {
		t.Fatalf("%d probe calls in flight with one worker", m)
	}
}

// Stop: a stopped job writes no terminal state (the start-up sweep marks it).
func TestStopLeavesTheRunRunning(t *testing.T) {
	w := &world{plan: plan(probe("a", "a1")), block: make(chan struct{})}
	h := newHarness(t, w, Config{})
	if _, err := h.r.StartCoverage(testUser, testDS, "tcm"); err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 500 && atomic.LoadInt32(&w.inFlight) == 0; i++ {
		time.Sleep(time.Millisecond)
	}
	go func() { time.Sleep(20 * time.Millisecond); close(w.block) }()
	h.r.Stop()
	if s := field(t, h.store.run(store.RunCoverage, "tcm"), "status"); s != "running" {
		t.Fatalf("status %v after Stop", s)
	}
	if _, err := h.r.StartCoverage(testUser, testDS, "x"); err != ErrStopped {
		t.Fatalf("a start after Stop: %v", err)
	}
}

// ---------------------------------------------------------------- evaluation classes

func evalCase(q any) *pyvalue.Dict {
	c := pyvalue.NewDict()
	c.Set("question", q)
	cite := pyvalue.NewDict()
	cite.Set("doc", "A.pdf")
	c.Set("gold_citations", []any{cite})
	return c
}

func recallRow(gold *pyvalue.Dict, recall any) *pyvalue.Dict {
	q, _ := gold.Get("question")
	row := pyvalue.NewDict()
	row.Set("question", q)
	row.Set("recall", recall)
	row.Set("page_recall", recall)
	row.Set("doc_recall", recall)
	row.Set("mrr", recall)
	row.Set("false_positives", []any{})
	return row
}

// J12, J7c (eval), J14, J17.
func TestEvaluationRows(t *testing.T) {
	recalls := map[string]any{"r1": 1.0, "r2": 0.0, "r4": 0.5, "r5": 0.0}
	w := &world{script: map[string][]error{"r3": {exc("embedding down")}, "r6": {boundary("output_encoding")}},
		scoreFn: func(gold *pyvalue.Dict, _ []*pyvalue.Dict) (*pyvalue.Dict, error) {
			q, _ := gold.Get("question")
			return recallRow(gold, recalls[q.(string)]), nil
		}}
	h := newHarness(t, w, Config{})
	h.store.gold = []any{evalCase("r1"), evalCase("r2"), evalCase("r3"), evalCase("r4"), evalCase("r5"), evalCase("r6")}
	run := h.runEvaluation(t)
	result := field(t, run, "result").(*pyvalue.Dict)
	var order []string
	for _, c := range field(t, result, "cases").([]any) {
		q, _ := c.(*pyvalue.Dict).Get("question")
		order = append(order, q.(string))
	}
	if strings.Join(order, ",") != "r2,r5,r4,r1,r3,r6" {
		t.Errorf("J17 order %v", order)
	}
	if n := asInt(field(t, result, "summary", "n")); n != 6 {
		t.Errorf("J12 n %d", n)
	}
	if m := field(t, result, "summary", "mean_recall"); m != 0.375 {
		t.Errorf("J12 mean over the scored rows only: %v", m)
	}
	for _, c := range field(t, result, "cases").([]any) {
		row := c.(*pyvalue.Dict)
		switch q, _ := row.Get("question"); q {
		case "r3":
			if e, _ := row.Get("error"); e != "embedding down" || w.count("r3") != 3 {
				t.Errorf("J12 exception row %s after %d", pyvalue.JSONDumps(row), w.count("r3"))
			}
		case "r6":
			if e, _ := row.Get("error"); e != "lab boundary output_encoding" || w.count("r6") != 1 {
				t.Errorf("J7c row %s", pyvalue.JSONDumps(row))
			}
		}
	}
	if n := atomic.LoadInt32(&h.domains); n != 1 {
		t.Errorf("J14: domains detected %d times", n)
	}
}

// RC-237 J1: a Detect read error keeps Detect's domains in the run's legs,
// as the fork's run_evaluation uses detect_symbol_domains' answer.
func TestEvaluationDetectReadErrorKeepsDomains(t *testing.T) {
	w := &world{scoreFn: func(gold *pyvalue.Dict, _ []*pyvalue.Dict) (*pyvalue.Dict, error) {
		return recallRow(gold, 1.0), nil
	}}
	h := newHarness(t, w, Config{})
	h.detect = func(context.Context, []string, []string) ([]string, error) {
		return []string{"tcm"}, errors.New("injected read failure")
	}
	h.store.gold = []any{evalCase("r1")}
	if status := field(t, h.runEvaluation(t), "status"); status != "done" {
		t.Fatalf("run %v", status)
	}
	if len(w.legs) != 1 || !reflect.DeepEqual(w.legs[0].SymbolDomains, []string{"tcm"}) {
		t.Errorf("legs %+v", w.legs)
	}
}

// R-10: the evaluation runs with the domains of the maps that loaded (the
// fork's run_evaluation reads detect_symbol_domains over the lexicon as
// loaded): a lexicon listing error and a failed map-name listing leave the
// surviving domain in the run's legs.
func TestEvaluationUnderListingErrorsSendsTheSurvivingDomain(t *testing.T) {
	w := &world{scoreFn: func(gold *pyvalue.Dict, _ []*pyvalue.Dict) (*pyvalue.Dict, error) {
		return recallRow(gold, 1.0), nil
	}}
	h := newHarness(t, w, Config{})
	repr := "PermissionError(13, 'Permission denied')"
	h.maps.answer = &route.SymbolMaps{Available: []string{}, AvailableError: &repr, KnownDomains: []string{"tcm"},
		ListingErrors: []string{"/config/symbol_maps: [Errno 13] Permission denied: '/config/symbol_maps'"}}
	h.detect = func(_ context.Context, _ []string, known []string) ([]string, error) {
		var out []string // the dataset's domains music and tcm, as known by the loaded maps
		for _, d := range []string{"music", "tcm"} {
			for _, k := range known {
				if d == k {
					out = append(out, d)
				}
			}
		}
		return out, nil
	}
	h.store.gold = []any{evalCase("r1")}
	if status := field(t, h.runEvaluation(t), "status"); status != "done" {
		t.Fatalf("run %v", status)
	}
	if len(w.legs) != 1 || !reflect.DeepEqual(w.legs[0].SymbolDomains, []string{"tcm"}) {
		t.Errorf("legs %+v", w.legs)
	}
}

// R-10: a coverage_plan answer of a failed map-name listing fails the run
// with that text, never "Unknown symbol_map" (a job admitted on a healthy
// listing).
func TestCoveragePlanReadErrorFailsTheRun(t *testing.T) {
	repr := "PermissionError(13, 'Permission denied')"
	w := &world{plan: &route.CoveragePlan{ReadError: &repr}}
	h := newHarness(t, w, Config{})
	run := h.runCoverage(t)
	if status, e := field(t, run, "status"), field(t, run, "error"); status != "error" || e != repr {
		t.Fatalf("run %s", pyvalue.JSONDumps(run))
	}
	if len(w.retrieved) != 0 {
		t.Errorf("retrieved %v", w.retrieved)
	}
}

// A non-finite question (only a fixture can hold one: GoldSet stringifies a
// truthy question) is retrieved as its text and scored as stored.
func TestEvaluationNonFiniteQuestion(t *testing.T) {
	w := &world{scoreFn: func(gold *pyvalue.Dict, _ []*pyvalue.Dict) (*pyvalue.Dict, error) { return recallRow(gold, 1.0), nil }}
	h := newHarness(t, w, Config{})
	h.store.gold = []any{evalCase(math.Inf(-1)), evalCase(math.NaN())}
	run := h.runEvaluation(t)
	if s := field(t, run, "status"); s != "done" {
		t.Fatalf("%s", pyvalue.JSONDumps(run))
	}
	if strings.Join(w.retrieved, ",") != "-inf,nan" || strings.Join(w.scored, ",") != "float:-inf,float:nan" {
		t.Errorf("retrieved %v scored %v", w.retrieved, w.scored)
	}
}

// ---------------------------------------------------------------- review r1 (phase B)

// A1: Stop takes the registry lock around its cancel, so a start in flight
// (blocked in its first store write) finishes registering before Stop waits;
// after Stop returns no store write happens.
func TestStopWaitsForAStartInFlight(t *testing.T) {
	w := &world{scoreFn: func(gold *pyvalue.Dict, _ []*pyvalue.Dict) (*pyvalue.Dict, error) { return recallRow(gold, 1.0), nil }}
	h := newHarness(t, w, Config{})
	h.store.gold = []any{evalCase("q1")}
	entered, release := make(chan struct{}), make(chan struct{})
	var once sync.Once
	h.store.hook = func(next *pyvalue.Dict) error {
		once.Do(func() { close(entered); <-release })
		return nil
	}
	go func() { _, _ = h.r.StartEvaluation(testUser, testDS, "retrieval") }()
	<-entered
	stopped := make(chan struct{})
	go func() { h.r.Stop(); close(stopped) }()
	select {
	case <-stopped:
		t.Fatal("Stop returned while a start was registering its job")
	case <-time.After(100 * time.Millisecond):
	}
	close(release)
	<-stopped
	writes := h.store.writeCount()
	time.Sleep(50 * time.Millisecond)
	if n := h.store.writeCount(); n != writes {
		t.Fatalf("%d store writes after Stop returned", n-writes)
	}
}

// A2: the terminal write and the registry delete are one step: a start
// during the terminal write waits and starts a new job, never answering
// Existing for the finished run.
func TestFinishedRunIsNeverExisting(t *testing.T) {
	w := &world{plan: plan(probe("a", "a1"))}
	h := newHarness(t, w, Config{})
	answer := make(chan Progress, 1)
	var once sync.Once
	h.store.hook = func(next *pyvalue.Dict) error {
		if status, _ := next.Get("status"); status == "running" {
			return nil
		}
		once.Do(func() {
			go func() {
				p, _ := h.r.StartCoverage(testUser, testDS, "tcm")
				answer <- p
			}()
			select {
			case p := <-answer:
				answer <- p // answered during the terminal write
			case <-time.After(100 * time.Millisecond):
			}
		})
		return nil
	}
	if _, err := h.r.StartCoverage(testUser, testDS, "tcm"); err != nil {
		t.Fatal(err)
	}
	if p := <-answer; p.Existing {
		t.Fatalf("a start during the terminal write answered the finished run's progress %+v", p)
	}
	h.r.wg.Wait()
}

// S1: a terminal state the store refuses is written once more as an error
// carrying the failure; when that is refused too the error state is served
// from memory (Overlay) until the key starts again.
func TestTerminalStoreFailure(t *testing.T) {
	refuse := func(times int) func(*pyvalue.Dict) error {
		n := 0
		return func(next *pyvalue.Dict) error {
			if status, _ := next.Get("status"); status == "running" || n >= times {
				return nil
			}
			n++
			return errorsNew("disk full")
		}
	}
	h := newHarness(t, &world{plan: plan(probe("a", "a1"))}, Config{})
	h.store.hook = refuse(1)
	run := h.runCoverage(t)
	if s, e := field(t, run, "status"), field(t, run, "error"); s != "error" || e != "eval run store failed: disk full" {
		t.Errorf("retried as an error: %s", pyvalue.JSONDumps(run))
	}

	h = newHarness(t, &world{plan: plan(probe("a", "a1"))}, Config{})
	h.store.hook = refuse(2)
	run = h.runCoverage(t)
	if s := field(t, run, "status"); s != "running" {
		t.Fatalf("persisted %s", pyvalue.JSONDumps(run))
	}
	runs := pyvalue.NewDict()
	group := pyvalue.NewDict()
	group.Set("tcm", run)
	runs.Set(store.RunCoverage, group)
	h.r.Overlay(testDS, "user-2", runs)
	if s := field(t, runs, store.RunCoverage, "tcm", "status"); s != "running" {
		t.Errorf("another user's runs overlaid: %v", s)
	}
	h.r.Overlay(testDS, testUser, runs)
	got := field(t, runs, store.RunCoverage, "tcm").(*pyvalue.Dict)
	if s, e := field(t, got, "status"), field(t, got, "error"); s != "error" || e != "eval run store failed: disk full" ||
		field(t, got, "symbol_map") != "tcm" || asInt(field(t, got, "total")) != 1 {
		t.Errorf("overlay %s", pyvalue.JSONDumps(got))
	}
	h.store.hook = nil
	h.runCoverage(t)
	fresh := pyvalue.NewDict()
	h.r.Overlay(testDS, testUser, fresh)
	if len(fresh.Keys()) != 0 {
		t.Errorf("a new run of the key keeps the old error state: %s", pyvalue.JSONDumps(fresh))
	}
}

// S5: the means are CPython 3.13's sum(values) / len(values) (Neumaier
// compensation after the leading ints), printed by CPython 3.13.11 in the lab
// image: [0.7, 0.6, 0.9, 0.25] sums to 2.45 where a left fold gives
// 2.4499999999999997, so round(mean, 3) is 0.613, not 0.612.
func TestMeanIsPythonsSum(t *testing.T) {
	i := func(n int64) any { return big.NewInt(n) }
	huge, _ := new(big.Int).SetString("1152921504606846976", 10)
	for _, c := range []struct {
		values []any
		mean   float64
		round  float64
	}{
		{[]any{0.7, 0.6, 0.9, 0.25}, 0.6125, 0.613},
		{[]any{0.9, 0.45, 0.8, 0.1}, 0.5625, 0.562},
		{[]any{0.1, 0.1, 0.55, 0.1}, 0.21250000000000002, 0.213},
		{[]any{i(1), 0.7, 0.6, 0.9, 0.25}, 0.6900000000000001, 0.69},
		{[]any{true, 0.7, 0.6, 0.9, 0.25}, 0.6900000000000001, 0.69},
		{[]any{0.7, i(1), 0.6, 0.9, 0.25}, 0.6900000000000001, 0.69},
		{[]any{i(1), i(2), i(3)}, 2.0, 2.0},
		{[]any{0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1}, 0.1, 0.1},
		{[]any{1e16, 1.0, -1e16}, 0.3333333333333333, 0.333},
		{[]any{math.Copysign(0, -1), math.Copysign(0, -1)}, 0.0, 0.0},
		{[]any{i(1), true, 0.5}, 0.8333333333333334, 0.833},
		{[]any{huge, 0.5, i(1)}, 3.843071682022823e+17, 3.843071682022823e+17},
	} {
		got := pyMean(c.values)
		if got != c.mean || math.Signbit(got) != math.Signbit(c.mean) || Round3(got) != c.round {
			t.Errorf("mean %v = %v (round %v), CPython %v (%v)", c.values, got, Round3(got), c.mean, c.round)
		}
	}
}
