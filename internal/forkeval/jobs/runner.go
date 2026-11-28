// Package jobs runs the fork's coverage and evaluation jobs in the lab
// (wp9_design.md §3.3a, §3.6; U8). One file holds the state machine, the
// registry, the scheduler and the retries; results.go holds the pure result
// shaping (bucketing, means, sorting).
//
// State machine of one run (persisted in the user's run file, S6/S7):
//
//	start ──► running ──► done            (the loop finished; result stored)
//	                 └──► error           (gate, a deterministic answer, 5 consecutive
//	                                       transport failures, every probe failed, a store failure)
//	running at API start ──► error "interrupted by a server restart" (store.SweepInterrupted)
//
// A terminal state the store refuses is written once more as an error
// carrying the store failure; when that write fails too the error state is
// kept in memory (Runner.Overlay) and served by R3/R7 until the next start of
// the key or a restart (whose sweep then marks the persisted "running").
// The terminal write and the registry delete are one step under Runner.mu,
// the lock start holds from its registry check to its wg.Add; Stop cancels
// under the same lock, so no start registers a job after Stop.
//
// Registry: one running job per (user, dataset, kind, map|mode); a second
// start for a running key answers its progress and starts nothing. Jobs run on
// the runner's own context (server lifetime), never a request's. Every probe
// call (retrieval, ground, score, coverage_plan) holds one of Config.Workers
// scheduler slots, so the jobs together never put more calls in flight than
// the probe pool has workers (D8).
package jobs

import (
	"context"
	"errors"
	"math/big"
	"sync"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/forkeval/py"
	"ragflow/internal/forkeval/store"
	"ragflow/internal/forkquery/route"
	"ragflow/internal/pyvalue"
)

// Retriever is the probe shell's RetrieveLegs (route.Shell with Probe set).
type Retriever interface {
	RetrieveLegs(ctx context.Context, userID string, deadline time.Time, payload *pyvalue.Dict, legs route.FrameLegs) (route.LegsAnswer, error)
}

// Prober is the probe worker's pure frames (route.Probe).
type Prober interface {
	CoveragePlan(ctx context.Context, symbolMap string) (*route.CoveragePlan, error)
	Ground(ctx context.Context, chunks []*pyvalue.Dict, terms []string) (*route.Ground, error)
	Score(ctx context.Context, gold *pyvalue.Dict, chunks []*pyvalue.Dict) (*pyvalue.Dict, error)
}

// MapsSource is the probe pool's symbol_maps answer (route.SymbolMapsCache).
type MapsSource interface {
	Get(ctx context.Context) (*route.SymbolMaps, error)
}

// RunStore is the run files and the gold set (store.Store).
type RunStore interface {
	UpdateRun(datasetID, userID, kind, key string, update func(current *pyvalue.Dict) *pyvalue.Dict) error
	GoldSet(datasetID string) ([]any, error)
}

// DomainDetector is symbols.Detect bound to its readers.
type DomainDetector func(ctx context.Context, kbIDs []string, known []string) ([]string, error)

// Config is the probe pool's capacity and budgets and the fork's constants
// (fork_sidecar.probe).
type Config struct {
	Workers             int
	CallTimeout         time.Duration
	StartupBudget       time.Duration
	CoverageTopK        int
	CoverageMaxQueries  int
	CoverageCoveredRank int
	EvalTopK            int
}

// Deps are the runner's collaborators; Now and Sleep default to the clock.
type Deps struct {
	Retriever Retriever
	Probe     Prober
	Maps      MapsSource
	Store     RunStore
	Domains   DomainDetector
	Now       func() time.Time
	// Sleep waits d or until ctx ends (the retry backoff).
	Sleep func(ctx context.Context, d time.Duration) error
}

// Retry rules (§3.6): transient answers 3 attempts, worker_deadline 2, waits
// 1 s then 2 s; a run aborts after this many consecutive transport failures
// (D16).
const (
	transientAttempts    = 3
	deadlineAttempts     = 2
	maxTransportFailures = 5
)

// Messages of the lab's run errors (§8 wire 7).
const (
	notReadyPrefix     = "probe workers not ready: "
	unavailablePrefix  = "probe workers unavailable: "
	everyFailedPrefix  = "every probe failed: "
	storeFailurePrefix = "eval run store failed: "
)

type jobKey struct{ user, dataset, kind, key string }

// job is one running job's in-memory progress (the second start's answer).
type job struct {
	// initial is the run's first stored state (start's write), the base of an
	// error state kept in memory.
	initial *pyvalue.Dict

	mu          sync.Mutex
	done, total int
	// transport counts consecutive transport failures (any success resets).
	transport int
}

func (j *job) progress() (int, int) {
	j.mu.Lock()
	defer j.mu.Unlock()
	return j.done, j.total
}

func (j *job) set(done, total int) {
	j.mu.Lock()
	j.done, j.total = done, total
	j.mu.Unlock()
}

// Runner starts and runs the jobs.
type Runner struct {
	cfg  Config
	deps Deps

	ctx    context.Context
	cancel context.CancelFunc
	wg     sync.WaitGroup
	// sem holds the probe calls in flight across every job.
	sem chan struct{}

	mu      sync.Mutex
	running map[jobKey]*job
	// unstored holds the error states of runs whose terminal state the store
	// refused twice (served by Overlay).
	unstored map[jobKey]*pyvalue.Dict
}

// New is a runner on its own (server-lifetime) context.
func New(cfg Config, deps Deps) *Runner {
	if deps.Now == nil {
		deps.Now = time.Now
	}
	if deps.Sleep == nil {
		deps.Sleep = sleepCtx
	}
	workers := cfg.Workers
	if workers < 1 {
		workers = 1
	}
	ctx, cancel := context.WithCancel(context.Background())
	return &Runner{cfg: cfg, deps: deps, ctx: ctx, cancel: cancel, sem: make(chan struct{}, workers),
		running: map[jobKey]*job{}, unstored: map[jobKey]*pyvalue.Dict{}}
}

// Stop ends every job and waits. A stopped job writes nothing more: its run
// stays "running" until the next start-up sweep.
func (r *Runner) Stop() {
	r.mu.Lock()
	r.cancel()
	r.mu.Unlock()
	r.wg.Wait()
}

// ErrStopped: the runner is stopping.
var ErrStopped = errors.New("eval jobs: the runner is stopping")

// Progress answers a start: the job's done and total, and whether it was
// already running (no job was started).
type Progress struct {
	Done, Total int
	Existing    bool
}

// StartCoverage starts the coverage job of (user, dataset, symbol map).
func (r *Runner) StartCoverage(userID, datasetID, symbolMap string) (Progress, error) {
	return r.start(jobKey{userID, datasetID, store.RunCoverage, symbolMap})
}

// StartEvaluation starts the evaluation job of (user, dataset, mode).
func (r *Runner) StartEvaluation(userID, datasetID, mode string) (Progress, error) {
	return r.start(jobKey{userID, datasetID, store.RunEvaluation, mode})
}

func (r *Runner) start(k jobKey) (Progress, error) {
	r.mu.Lock()
	defer r.mu.Unlock()
	if r.ctx.Err() != nil {
		return Progress{}, ErrStopped
	}
	if j := r.running[k]; j != nil {
		done, total := j.progress()
		return Progress{Done: done, Total: total, Existing: true}, nil
	}
	initial := pyvalue.NewDict()
	initial.Set("status", "running")
	initial.Set("done", big.NewInt(0))
	initial.Set("total", big.NewInt(0))
	if k.kind == store.RunCoverage {
		initial.Set("symbol_map", k.key)
	} else {
		initial.Set("mode", k.key)
	}
	initial.Set("started_at", store.PyTime(r.deps.Now()))
	initial.Set("user_id", k.user)
	// A new run for the key replaces the old one (the fork's dict entry).
	if err := r.deps.Store.UpdateRun(k.dataset, k.user, k.kind, k.key, func(*pyvalue.Dict) *pyvalue.Dict { return initial }); err != nil {
		return Progress{}, err
	}
	delete(r.unstored, k)
	j := &job{initial: initial}
	r.running[k] = j
	r.wg.Add(1)
	go r.run(k, j)
	return Progress{}, nil
}

// run is one job from start to its terminal state.
func (r *Runner) run(k jobKey, j *job) {
	defer r.wg.Done()
	var result *pyvalue.Dict
	var failure string
	if k.kind == store.RunCoverage {
		result, failure = r.coverage(k, j)
	} else {
		result, failure = r.evaluation(k, j)
	}
	// The terminal write and the registry delete are one step: a start never
	// answers Existing for a finished run.
	r.mu.Lock()
	defer r.mu.Unlock()
	delete(r.running, k)
	if r.ctx.Err() != nil {
		return // stopping: the start-up sweep marks the run interrupted
	}
	r.finish(k, j, result, failure)
}

// finish stores the run's terminal state (r.mu held). A refused write is
// retried once as an error carrying the store failure (§4 U8: a store
// failure ends the run as error with its cause); a second refusal keeps that
// error state in memory for R3/R7 (Overlay).
func (r *Runner) finish(k jobKey, j *job, result *pyvalue.Dict, failure string) {
	done, total := j.progress()
	terminal := func(cur *pyvalue.Dict, failure string) *pyvalue.Dict {
		next := copyRun(cur)
		next.Set("done", big.NewInt(int64(done)))
		next.Set("total", big.NewInt(int64(total)))
		if failure != "" {
			next.Set("status", "error")
			next.Set("error", failure)
		} else {
			next.Set("status", "done")
			next.Set("result", result)
		}
		next.Set("finished_at", store.PyTime(r.deps.Now()))
		return next
	}
	err := r.deps.Store.UpdateRun(k.dataset, k.user, k.kind, k.key, func(cur *pyvalue.Dict) *pyvalue.Dict {
		return terminal(cur, failure)
	})
	if err == nil {
		return
	}
	common.Error("eval job: the run's terminal state was not stored", err)
	cause := storeFailurePrefix + err.Error()
	err = r.deps.Store.UpdateRun(k.dataset, k.user, k.kind, k.key, func(cur *pyvalue.Dict) *pyvalue.Dict {
		return terminal(cur, cause)
	})
	if err == nil {
		return
	}
	common.Error("eval job: the run's error state was not stored; R3/R7 serve it from memory", err)
	r.unstored[k] = terminal(j.initial, cause)
}

// Overlay puts the error states the store refused (finish) for datasetID and
// userID into runs, the user's run file as ReadRuns answers it ({kind: {key:
// run}}), so R3/R7 answer them instead of the persisted "running".
func (r *Runner) Overlay(datasetID, userID string, runs *pyvalue.Dict) {
	r.mu.Lock()
	defer r.mu.Unlock()
	for k, state := range r.unstored {
		if k.dataset != datasetID || k.user != userID {
			continue
		}
		v, _ := runs.Get(k.kind)
		group, isDict := v.(*pyvalue.Dict)
		if !isDict {
			group = pyvalue.NewDict()
			runs.Set(k.kind, group)
		}
		group.Set(k.key, copyRun(state))
	}
}

// checkpoint stores the job's progress; a store failure ends the run.
func (r *Runner) checkpoint(k jobKey, j *job) string {
	done, total := j.progress()
	err := r.deps.Store.UpdateRun(k.dataset, k.user, k.kind, k.key, func(cur *pyvalue.Dict) *pyvalue.Dict {
		next := copyRun(cur)
		next.Set("done", big.NewInt(int64(done)))
		next.Set("total", big.NewInt(int64(total)))
		return next
	})
	if err != nil {
		return storeFailurePrefix + err.Error()
	}
	return ""
}

func copyRun(cur *pyvalue.Dict) *pyvalue.Dict {
	next := pyvalue.NewDict()
	if cur != nil {
		for _, key := range cur.Keys() {
			v, _ := cur.Get(key)
			next.Set(key, v)
		}
	}
	return next
}

// ---------------------------------------------------------------- failure classes (§3.6)

type class int

const (
	// classTransient: worker_busy, worker_start, worker_memory, worker; retried.
	classTransient class = iota
	// classDeadline: worker_deadline; retried once.
	classDeadline
	// classException: an exception inside the worker (the computation); retried.
	classException
	// classOutput: an output boundary of one retrieval; counted per probe or case.
	classOutput
	// classFatal: identical for every probe (validation, refusal, gateway,
	// request boundary, any unlisted code); ends the run.
	classFatal
)

// outputBoundaries are the data-dependent boundary codes (PROBE.md).
var outputBoundaries = map[string]bool{"output_nonfinite": true, "output_encoding": true, "output_type": true,
	"output_limit": true}

// classified is one failed call: its class, the code a run error names and the
// message a run error or an evaluation row carries.
type classified struct {
	class   class
	code    string
	message string
}

// classify sorts a failed probe call into §3.6's classes from the route's
// Error (Lab, Boundary, Exception). Anything it does not list ends the run.
func classify(err error) classified {
	var e *route.Error
	if !errors.As(err, &e) {
		return classified{class: classFatal, code: "error", message: err.Error()}
	}
	switch {
	case e.Exception:
		// str(exc), as the fork's evaluation row carries it.
		return classified{class: classException, code: "exception", message: e.Str}
	case e.Lab == route.FailBusy || e.Lab == route.FailStart || e.Lab == route.FailMemory || e.Lab == route.FailWorker:
		return classified{class: classTransient, code: e.Lab, message: e.Message}
	case e.Lab == route.FailDeadline:
		return classified{class: classDeadline, code: e.Lab, message: e.Message}
	case e.Lab == route.FailBoundary && outputBoundaries[e.Boundary]:
		return classified{class: classOutput, code: e.Boundary, message: "lab boundary " + e.Boundary}
	case e.Lab == route.FailBoundary:
		return classified{class: classFatal, code: e.Boundary, message: "lab boundary " + e.Boundary}
	}
	code := e.Lab
	if code == "" {
		code = "answer"
	}
	return classified{class: classFatal, code: code, message: e.Message}
}

func (c classified) transport() bool { return c.class == classTransient || c.class == classDeadline }

// outcome is one probe call after its retries.
type outcome struct {
	ok        bool
	failed    *classified // counted per probe or case
	fatal     *classified // ends the run
	cancelled bool
	abort     *classified // the 5th consecutive transport failure
}

// call runs f under a scheduler slot with §3.6's retries: transient and
// exception answers are tried 3 times, worker_deadline twice, with waits of
// 1 s, 2 s; an output boundary is not retried; anything else ends the run.
// Consecutive transport failures (after retries) are counted on the job; any
// success resets the count, the 5th aborts the run.
func (r *Runner) call(j *job, f func(ctx context.Context) error) outcome {
	for attempt := 1; ; attempt++ {
		err, ran := r.attempt(f)
		if !ran || r.ctx.Err() != nil {
			return outcome{cancelled: true}
		}
		if err == nil {
			j.mu.Lock()
			j.transport = 0
			j.mu.Unlock()
			return outcome{ok: true}
		}
		c := classify(err)
		switch c.class {
		case classOutput:
			return outcome{failed: &c}
		case classFatal:
			return outcome{fatal: &c}
		}
		limit := transientAttempts
		if c.class == classDeadline {
			limit = deadlineAttempts
		}
		if attempt < limit {
			if r.deps.Sleep(r.ctx, time.Duration(attempt)*time.Second) != nil {
				return outcome{cancelled: true}
			}
			continue
		}
		if c.transport() {
			j.mu.Lock()
			j.transport++
			count := j.transport
			j.mu.Unlock()
			if count >= maxTransportFailures {
				return outcome{abort: &c}
			}
		}
		return outcome{failed: &c}
	}
}

// attempt runs f once under a scheduler slot; ran is false when the runner
// stopped before a slot was free.
func (r *Runner) attempt(f func(ctx context.Context) error) (err error, ran bool) {
	select {
	case r.sem <- struct{}{}:
	case <-r.ctx.Done():
		return nil, false
	}
	defer func() { <-r.sem }()
	return f(r.ctx), true
}

// probeCtx bounds a pure frame by the probe call timeout.
func (r *Runner) probeCtx(ctx context.Context) (context.Context, context.CancelFunc) {
	if r.cfg.CallTimeout > 0 {
		return context.WithTimeout(ctx, r.cfg.CallTimeout)
	}
	return context.WithCancel(ctx)
}

// gate is the job start's readiness check (§3.3a): the cached symbol_maps
// answer, fetched within the probe start-up budget.
func (r *Runner) gate() (*route.SymbolMaps, string) {
	ctx, cancel := context.WithTimeout(r.ctx, r.cfg.StartupBudget)
	defer cancel()
	maps, err := r.deps.Maps.Get(ctx)
	if err != nil {
		code := "worker"
		var e *route.Error
		if errors.As(err, &e) && e.Lab != "" {
			code = e.Lab
		}
		return nil, notReadyPrefix + code
	}
	return maps, ""
}

// payload is the jobs' request body (§3.2 "Job payload") in decodeBody's value
// domain: page 1, page_size and top_k = topK, threshold 0.0, weight 0.3.
func payload(datasetID, question string, topK int) *pyvalue.Dict {
	p := pyvalue.NewDict()
	p.Set("dataset_ids", []any{datasetID})
	p.Set("question", question)
	p.Set("page", big.NewInt(1))
	p.Set("page_size", big.NewInt(int64(topK)))
	p.Set("top_k", big.NewInt(int64(topK)))
	p.Set("similarity_threshold", 0.0)
	p.Set("vector_similarity_weight", 0.3)
	return p
}

// ---------------------------------------------------------------- coverage

func (r *Runner) coverage(k jobKey, j *job) (*pyvalue.Dict, string) {
	if _, failure := r.gate(); failure != "" {
		return nil, failure
	}
	var plan *route.CoveragePlan
	o := r.call(j, func(ctx context.Context) error {
		ctx, cancel := r.probeCtx(ctx)
		defer cancel()
		p, err := r.deps.Probe.CoveragePlan(ctx, k.key)
		plan = p
		return err
	})
	if failure, stop := stopped(o); stop {
		return nil, failure
	}
	if o.failed != nil {
		return nil, unavailablePrefix + o.failed.code
	}
	if plan.ReadError != nil {
		// R-10: the worker could not list the map names; a failed read is
		// never "Unknown symbol_map".
		return nil, *plan.ReadError
	}
	if plan.Unknown {
		return nil, "Unknown symbol_map '" + k.key + "'."
	}
	j.set(0, len(plan.Probes))
	if failure := r.checkpoint(k, j); failure != "" {
		return nil, failure
	}
	legs := route.FrameLegs{}
	var rows []*coverageRow
	attempted, succeeded, failedTotal := 0, 0, 0
	firstFailure := ""
	for i, probe := range plan.Probes {
		row := &coverageRow{concept: probe.Concept, firstQuery: firstOf(probe.Queries), branches: map[string]bool{}}
		queries := probe.Queries
		if r.cfg.CoverageMaxQueries > 0 && len(queries) > r.cfg.CoverageMaxQueries {
			queries = queries[:r.cfg.CoverageMaxQueries]
		}
		for _, query := range queries {
			var answer route.LegsAnswer
			o := r.call(j, func(ctx context.Context) error {
				a, err := r.deps.Retriever.RetrieveLegs(ctx, k.user, time.Time{}, payload(k.dataset, query, r.cfg.CoverageTopK), legs)
				answer = a
				return err
			})
			var g *route.Ground
			if o.ok {
				o = r.call(j, func(ctx context.Context) error {
					ctx, cancel := r.probeCtx(ctx)
					defer cancel()
					res, err := r.deps.Probe.Ground(ctx, answer.Chunks, probe.Terms)
					g = res
					return err
				})
			}
			if failure, stop := stopped(o); stop {
				return nil, failure
			}
			attempted++
			if o.failed != nil {
				row.failed++
				failedTotal++
				if firstFailure == "" {
					firstFailure = o.failed.code
				}
				continue
			}
			succeeded++
			if g.Rank > 0 {
				row.branches[g.Branch] = true
			}
			if g.Rank > 0 && (row.bestRank == 0 || g.Rank < row.bestRank) {
				row.bestRank, row.matched, row.bestQuery, row.branch = g.Rank, g.Term, query, g.Branch
			}
			if row.bestRank > 0 && row.bestRank <= int64(r.cfg.CoverageCoveredRank) {
				break
			}
		}
		rows = append(rows, row)
		j.set(i+1, len(plan.Probes))
		if failure := r.checkpoint(k, j); failure != "" {
			return nil, failure
		}
	}
	if attempted > 0 && succeeded == 0 {
		return nil, everyFailedPrefix + firstFailure
	}
	return coverageResult(rows, plan.VocabularyGaps, failedTotal, int64(r.cfg.CoverageCoveredRank)), ""
}

// stopped maps an outcome that ends the loop: cancelled (no message, the
// runner is stopping), fatal (its message) or the transport abort.
func stopped(o outcome) (string, bool) {
	switch {
	case o.cancelled:
		return "", true
	case o.fatal != nil:
		return o.fatal.message, true
	case o.abort != nil:
		return unavailablePrefix + o.abort.code, true
	}
	return "", false
}

func firstOf(list []string) string {
	if len(list) == 0 {
		return ""
	}
	return list[0]
}

// ---------------------------------------------------------------- evaluation

func (r *Runner) evaluation(k jobKey, j *job) (*pyvalue.Dict, string) {
	gold, err := r.deps.Store.GoldSet(k.dataset)
	if err != nil {
		if e, isExc := err.(*py.Exc); isExc {
			return nil, e.Msg
		}
		return nil, err.Error()
	}
	var positive []*pyvalue.Dict
	for _, item := range gold {
		c := item.(*pyvalue.Dict)
		if g, _ := c.Get("gold_citations"); pyvalue.Truthy(g) {
			positive = append(positive, c)
		}
	}
	var cases []*pyvalue.Dict
	for _, c := range positive {
		if q, _ := c.Get("question"); pyvalue.Strip(py.StrOr(q)) != "" {
			cases = append(cases, c)
		}
	}
	skipped := len(positive) - len(cases)
	j.set(0, len(cases))
	if failure := r.checkpoint(k, j); failure != "" {
		return nil, failure
	}
	if len(cases) == 0 {
		return emptyEvalResult(skipped), ""
	}
	maps, failure := r.gate()
	if failure != "" {
		return nil, failure
	}
	// Once per run (J14). A read error keeps Detect's domains, as the fork's
	// evaluation_api.py run_evaluation uses detect_symbol_domains' answer.
	domains, _ := r.deps.Domains(r.ctx, []string{k.dataset}, maps.KnownDomains)
	legs := route.FrameLegs{SymbolDomains: domains}
	rows := make([]*pyvalue.Dict, 0, len(cases))
	for i, c := range cases {
		q, _ := c.Get("question")
		// str(case.get("question") or "").strip() is retrieved; the case is
		// scored as stored (GoldSet already holds a truthy question as str).
		question := pyvalue.Strip(py.StrOr(q))
		var answer route.LegsAnswer
		o := r.call(j, func(ctx context.Context) error {
			a, err := r.deps.Retriever.RetrieveLegs(ctx, k.user, time.Time{}, payload(k.dataset, question, r.cfg.EvalTopK), legs)
			answer = a
			return err
		})
		var row *pyvalue.Dict
		if o.ok {
			o = r.call(j, func(ctx context.Context) error {
				ctx, cancel := r.probeCtx(ctx)
				defer cancel()
				res, err := r.deps.Probe.Score(ctx, c, answer.Chunks)
				row = res
				return err
			})
		}
		if failure, stop := stopped(o); stop {
			return nil, failure
		}
		if o.failed != nil {
			row = errorRow(question, o.failed.message)
		}
		rows = append(rows, row)
		j.set(i+1, len(cases))
		if failure := r.checkpoint(k, j); failure != "" {
			return nil, failure
		}
	}
	return evalResult(rows, skipped), ""
}

func sleepCtx(ctx context.Context, d time.Duration) error {
	timer := time.NewTimer(d)
	defer timer.Stop()
	select {
	case <-timer.C:
		return nil
	case <-ctx.Done():
		return ctx.Err()
	}
}
