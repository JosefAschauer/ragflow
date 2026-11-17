package forkrun

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"sync"
	"testing"
	"time"

	"go.uber.org/zap"

	"ragflow/internal/entity"
	"ragflow/internal/visioncanonical"
)

// Pins of the child admission's wiring (p5_u2_fewer_workers_design.md v3.2,
// section 7, the entry, run, look-ahead and mapping cells): every
// ProcessSidecar entry takes the admission around its child, before any
// Kvrocks lease, with its kind's n and parent bytes; Runner.Run takes no
// exclusive, checks R4 before the purge and wakes the admission when it
// returns; a look-ahead is a tryOnce take; the waits end with the caller's
// context; ErrChildTooLarge maps to the terminal each path persists.

const admissionHelperEnv = "FORKRUN_ADMISSION_HELPER"

// TestForkAdmissionHelperProcess is a fake sidecar of any mode: it reads its
// request, records that it started in the file the environment names, and
// waits to be killed.
func TestForkAdmissionHelperProcess(t *testing.T) {
	seen := os.Getenv(admissionHelperEnv)
	if seen == "" {
		return
	}
	if _, err := io.ReadAll(os.Stdin); err != nil {
		os.Exit(2)
	}
	if os.WriteFile(seen, []byte("started"), 0o600) != nil {
		os.Exit(3)
	}
	time.Sleep(time.Minute)
	os.Exit(5)
}

// blockingChild is the helper's command and the file it writes once started.
func blockingChild(t *testing.T) (visioncanonical.Command, string) {
	t.Helper()
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	seen := filepath.Join(t.TempDir(), "seen")
	return visioncanonical.Command{Executable: executable, Args: []string{"-test.run=^TestForkAdmissionHelperProcess$"},
		Env: []string{admissionHelperEnv + "=" + seen}}, seen
}

// started reports whether the helper wrote seen within exclusionWait.
func started(seen string) bool {
	for deadline := time.Now().Add(exclusionWait); time.Now().Before(deadline); time.Sleep(5 * time.Millisecond) {
		if _, err := os.Stat(seen); err == nil {
			return true
		}
	}
	return false
}

// entrySidecar is a ProcessSidecar on admission whose Kvrocks locks come from
// reg and whose gateway talks to qdrantURL.
func entrySidecar(admission *ChildAdmission, reg *memLocks, command visioncanonical.Command, qdrantURL string) *ProcessSidecar {
	return &ProcessSidecar{Admission: admission, Command: command,
		Limits:    Limits{Plan: testLimits(), Canonical: testLimits(), Index: testIndexLimits(), Enrich: testIndexLimits(), VisualGraph: testIndexLimits()},
		QdrantURL: qdrantURL, HTTPClient: http.DefaultClient, State: noState{}, Tasks: noTasks{},
		RemoveObj:      func(context.Context, string, string) error { return nil },
		CollectionLock: func(key string, _ time.Duration) Lock { return reg.lock(key, time.Second) },
		VisionLock:     func(key string, _ time.Duration) Lock { return reg.lock(key, time.Second) },
		LockTTL:        time.Minute, LockRenewEvery: 10 * time.Second, StopTimeout: 5 * time.Second}
}

// planInputs is a valid plan request of the fixture document.
func planInputs() visioncanonical.PlanRequest {
	in := testInput()
	scope := visioncanonical.Scope{TenantID: in.Tenant.ID, KBID: in.KB.ID, DocID: in.Doc.ID, Generation: *in.Task.PipelineLogID}
	return planRequest(in, scope, visioncanonical.Source{Name: "doc.pdf", SHA256: "x", BytesB64: "QUJD"}, map[string]any{}, map[string]any{})
}

// plainIndexInputs is a valid index request and attempt of a range without
// vision or a chat model.
func plainIndexInputs() (visioncanonical.IndexRequest, IndexAttempt) {
	row, _ := json.Marshal(map[string]any{"id": "89ec5e71634ee480"})
	scope := visioncanonical.Scope{TenantID: "t1", KBID: "kb1", DocID: "doc1", Generation: "g1"}
	return visioncanonical.IndexRequest{Schema: visioncanonical.IndexSchema, RequestID: "r1", Scope: scope, Profile: "p",
			Task: json.RawMessage(`{}`), Chunks: []json.RawMessage{row}, Collection: "ragflow_t1"},
		IndexAttempt{CurrentGeneration: noSettingsChange, Collection: "ragflow_t1", KBID: "kb1", DocID: "doc1", TaskID: "task1",
			DocEnabled: true, Chunks: []json.RawMessage{row}}
}

// canonicalCtx is a context with a canonical call's size, as the runner sets it.
func canonicalCtx(ctx context.Context, n int64) context.Context {
	return withAdmissionCall(ctx, admissionCall{n: n})
}

// enrichUpstream is a Qdrant with one text point of the enrich fixture's
// document.
func enrichUpstream(t *testing.T) *httptest.Server {
	t.Helper()
	q := &enrichQdrant{pages: map[string][][]map[string]any{"ragflow_t1": {{textPoint("aaaaaaaaaaaaaaa1", nil)}}}}
	upstream := httptest.NewServer(q)
	t.Cleanup(upstream.Close)
	return upstream
}

// coldHold takes the admission cold (an index of an unseen size) and returns
// its release: what every other take waits behind.
func coldHold(t *testing.T, a *ChildAdmission) func() {
	t.Helper()
	grant, err := a.Admit(context.Background(), warmTake("index", "large", 1<<40))
	if err != nil {
		t.Fatal(err)
	}
	return grant.Release
}

// admittingPipe is the pipe sidecar whose calls take the admission through
// the entries' own take builders (the same kinds, sizes and modes) and enter the given peak
// as each child's completed observation, so a run's schedule under the
// admission is pinned without a real child.
type admittingPipe struct {
	*pipeSidecar
	a     *ChildAdmission
	peak  int64
	mu    sync.Mutex
	takes []childTake
	// kill, when set for a range, reports that range's canonical child
	// killed alone instead of completed.
	kill map[int]bool
}

func (s *admittingPipe) ChildAdmission() *ChildAdmission { return s.a }

func (s *admittingPipe) admit(ctx context.Context, take childTake) (*ChildGrant, error) {
	take.TryOnce = tryOnceOf(ctx)
	grant, err := s.a.Admit(ctx, take)
	if err != nil {
		return nil, err
	}
	s.mu.Lock()
	s.takes = append(s.takes, take)
	s.mu.Unlock()
	return grant, nil
}

func (s *admittingPipe) complete(grant *ChildGrant, killed bool) error {
	if killed {
		// The child alone: the cgroup's user part is its tree's.
		s.a.reaped(grant.res, childObservation{Peak: s.peak, Used: s.peak, Tree: s.peak, User: s.peak, TreeUser: s.peak, Live: true,
			OOMKilled: true, CgroupOOM: true})
	} else {
		s.a.reaped(grant.res, childObservation{Exited: true, ExitCode: 0, Peak: s.peak, Rusage: s.peak})
	}
	return grant.Refusal()
}

func (s *admittingPipe) Plan(ctx context.Context, request visioncanonical.PlanRequest) (*visioncanonical.PlanResult, error) {
	grant, err := s.admit(ctx, planTake(request))
	if err != nil {
		return nil, err
	}
	defer grant.Release()
	result, err := s.pipeSidecar.Plan(ctx, request)
	if refusal := s.complete(grant, false); refusal != nil {
		return nil, refusal
	}
	return result, err
}

func (s *admittingPipe) Canonical(ctx context.Context, request []byte, expected visioncanonical.Expected, workdir string) (*visioncanonical.Result, error) {
	call := admissionCallOf(ctx)
	if call.n <= 0 {
		return nil, errNoCanonicalSize
	}
	grant, err := s.admit(ctx, canonicalTake(expected.Scope.DocID, call.n, int64(len(request)), workdir))
	if err != nil {
		return nil, err
	}
	defer grant.Release()
	result, err := s.pipeSidecar.Canonical(ctx, request, expected, workdir)
	var r struct {
		Task map[string]any `json:"task"`
	}
	_ = json.Unmarshal(request, &r)
	if refusal := s.complete(grant, s.kill[s.ordinal(r.Task["id"])]); refusal != nil {
		return nil, refusal
	}
	return result, err
}

func (s *admittingPipe) Index(ctx context.Context, request visioncanonical.IndexRequest, attempt IndexAttempt) (*visioncanonical.IndexResult, error) {
	grant, err := s.admit(ctx, indexTake(attempt.DocID, request))
	if err != nil {
		return nil, err
	}
	defer grant.Release()
	result, err := s.pipeSidecar.Index(ctx, request, attempt)
	if refusal := s.complete(grant, false); refusal != nil {
		return nil, refusal
	}
	return result, err
}

// admittingRunner is pipeRunner over an admitting pipe of ranges ranges with
// K 2, C 1 and the given admission.
func admittingRunner(t *testing.T, a *ChildAdmission, ranges int, reg *memLocks) (*admittingPipe, *Runner) {
	t.Helper()
	pipe := newPipe(t, ranges, 2)
	sidecar := &admittingPipe{pipeSidecar: pipe, a: a, peak: gib}
	pipe.fakeSidecar.admission = a
	runner := pipeRunner(pipe, pipeStore(), reg.lock, 2, 1)
	runner.Sidecar = sidecar
	runner.LargeSourceLock = reg.lock
	return sidecar, runner
}

// runAsync runs Run in a goroutine; done carries its error.
func runAsync(runner *Runner, ctx context.Context) (done chan error) {
	done = make(chan error, 1)
	go func() {
		_, err := runner.Run(ctx, testInput(), nil)
		done <- err
	}()
	return done
}

func awaitRun(t *testing.T, done chan error) error {
	t.Helper()
	select {
	case err := <-done:
		return err
	case <-time.After(exclusionWait):
		t.Fatal("the run never returned")
		return nil
	}
}

func indexOf(events []string, event string) int {
	for i, e := range events {
		if e == event {
			return i
		}
	}
	return -1
}

// doneOf is a done channel closed once errs delivers; errs keeps its value.
func doneOf(errs chan error) <-chan struct{} {
	done := make(chan struct{})
	go func() {
		err := <-errs
		errs <- err
		close(done)
	}()
	return done
}

// noAdmissionSidecar is a Sidecar without ChildAdmission().
type noAdmissionSidecar struct{ Sidecar }

// nil admission: on a sidecar without the admission every entry fails before
// its child and takes no lock; Run refuses before the gate and the source
// read, on a Sidecar without the accessor and with a nil admission alike.
func TestEntriesRefuseWithoutTheChildAdmission(t *testing.T) {
	command, seen := blockingChild(t)
	reg := newMemLocks()
	sidecar := entrySidecar(nil, reg, command, enrichUpstream(t).URL)
	ctx := context.Background()
	if _, err := sidecar.Plan(ctx, planInputs()); !errors.Is(err, errNoChildExclusion) {
		t.Fatalf("plan: %v", err)
	}
	if _, err := sidecar.Canonical(canonicalCtx(ctx, 4), []byte("{}"), visioncanonical.Expected{}, ""); !errors.Is(err, errNoChildExclusion) {
		t.Fatalf("canonical: %v", err)
	}
	if _, err := sidecar.Canonical(ctx, []byte("{}"), visioncanonical.Expected{}, ""); !errors.Is(err, errNoCanonicalSize) {
		t.Fatalf("canonical without its size: %v", err)
	}
	request, attempt := plainIndexInputs()
	if _, err := sidecar.Index(ctx, request, attempt); !errors.Is(err, errNoChildExclusion) {
		t.Fatalf("index: %v", err)
	}
	var written []string
	enrichRequest, enrichAttempt := enrichRequestAttempt(&written)
	if _, err := sidecar.Enrich(ctx, enrichRequest, enrichAttempt); !errors.Is(err, errNoChildExclusion) {
		t.Fatalf("enrich: %v", err)
	}
	e := newVGEnv(t)
	e.sidecar.Admission = nil
	run, err := e.run(ctx, acquireStep(), resultStep("ok", "", false))
	if !errors.Is(err, errNoChildExclusion) || run.Outcome != VisualGraphFailed || run.Mutated {
		t.Fatalf("visual graph: %v, outcome %v, mutated %v", err, run.Outcome, run.Mutated)
	}
	if _, err := os.Stat(seen); err == nil || len(reg.snapshot()) != 0 {
		t.Fatalf("a child started (%v) or a lock was taken (%v) without the admission", err == nil, reg.snapshot())
	}

	lowerLargeSource(t)
	for name, sidecar := range map[string]Sidecar{
		"no method": noAdmissionSidecar{&fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}},
		"nil":       &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)},
	} {
		t.Run(name, func(t *testing.T) {
			reg := newMemLocks()
			fake := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}
			store := gateStoreFixture()
			runner := testRunner(fake, store, &fakePurger{})
			runner.Sidecar = sidecar
			runner.Store = gateBackfillStore{Store: store, reg: reg}
			runner.LargeSourceLock = reg.lock
			_, err := runner.Run(context.Background(), testInput(), nil)
			if !errors.Is(err, errNoChildExclusion) || fake.planned != 0 || len(reg.snapshot()) != 0 {
				t.Fatalf("err = %v, plans %d, events %v; want refused before the gate and the read", err, fake.planned, reg.snapshot())
			}
		})
	}
}

// each entry holds the admission while its child runs: Plan, Index and
// Enrich hold one reservation from before the child started until after it
// returned, with the kind's n and parent bytes on the admit line (parent
// bytes per path cell: plan 1 x the base64 source, index the source, chunks
// and task, enrich the request); Canonical:
// TestCanonicalHoldsTheAdmissionAroundTheChild, VisualGraph:
// TestVisualGraphHoldsTheAdmissionAroundTheChild.
func TestEntriesHoldTheAdmissionAroundTheChild(t *testing.T) {
	var written []string
	enrichRequest, enrichAttempt := enrichRequestAttempt(&written)
	indexRequest, indexAttempt := plainIndexInputs()
	// Enrich reports a killed child in its EnrichCall, not as an error.
	for name, c := range map[string]struct {
		call      func(ctx context.Context, s *ProcessSidecar) error
		fails     bool
		n, parent int64
	}{
		"plan": {func(ctx context.Context, s *ProcessSidecar) error { _, err := s.Plan(ctx, planInputs()); return err }, true, 4, 4},
		"index": {func(ctx context.Context, s *ProcessSidecar) error {
			_, err := s.Index(ctx, indexRequest, indexAttempt)
			return err
		}, true, maxResult, int64(len(indexRequest.Chunks[0]) + len(indexRequest.Task))},
		"enrich": {func(ctx context.Context, s *ProcessSidecar) error {
			_, err := s.Enrich(ctx, enrichRequest, enrichAttempt)
			return err
		}, false, marshalledLen(enrichRequest), marshalledLen(enrichRequest)},
	} {
		t.Run(name, func(t *testing.T) {
			logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
			command, seen := blockingChild(t)
			a := permissiveAdmission()
			sidecar := entrySidecar(a, newMemLocks(), command, enrichUpstream(t).URL)
			ctx, cancel := context.WithCancel(context.Background())
			defer cancel()
			done := make(chan error, 1)
			go func() { done <- c.call(ctx, sidecar) }()
			if !started(seen) {
				t.Fatal("the child never started")
			}
			if inflight, _, _ := a.state(); inflight != 1 {
				t.Fatalf("in flight %d while the child runs; want 1", inflight)
			}
			cancel()
			select {
			case err := <-done:
				if c.fails && err == nil {
					t.Fatal("the killed child succeeded")
				}
			case <-time.After(exclusionWait):
				t.Fatal("the entry never returned after the stop")
			}
			if inflight, _, _ := a.state(); inflight != 0 {
				t.Fatalf("in flight %d after the call; want 0", inflight)
			}
			admits := logLines(logs, admissionAdmitLine)
			if len(admits) != 1 {
				t.Fatalf("admit lines %d; want one", len(admits))
			}
			if fields := admits[0].ContextMap(); fields["kind"] != name || fields["n"] != c.n || fields["parent"] != c.parent || fields["cold"] != true {
				t.Fatalf("admit line fields %v; want kind %s, n %d, parent %d, cold", fields, name, c.n, c.parent)
			}
			reaps := logLines(logs, admissionReapLine)
			if len(reaps) != 1 || reaps[0].ContextMap()["pid"].(int64) <= 0 || reaps[0].ContextMap()["exited"] != false {
				t.Fatalf("reap lines %v; want one with the killed child's pid", reaps)
			}
		})
	}
}

// each entry holds the admission while its child runs: Canonical with a
// request that reaches the child, through a run: its n is the document's
// base64 source, its parent bytes 3.75 x the request, its tmpfs bytes the
// Docling copy.
func TestCanonicalHoldsTheAdmissionAroundTheChild(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	command, seen := blockingChild(t)
	a := permissiveAdmission()
	sidecar := entrySidecar(a, newMemLocks(), command, "http://qdrant.invalid")
	fake := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t), admission: a}
	runner := testRunner(fake, gateStoreFixture(), &fakePurger{})
	sizes := &requestSizes{}
	runner.Sidecar = sizingCanonical{processCanonical: processCanonical{fakeSidecar: fake, process: sidecar}, sizes: sizes}
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	done := runAsync(runner, ctx)
	if !started(seen) {
		t.Fatal("the child never started")
	}
	if inflight, _, _ := a.state(); inflight != 1 {
		t.Fatalf("in flight %d while the child runs; want 1", inflight)
	}
	cancel()
	if err := awaitRun(t, done); !errors.Is(err, context.Canceled) {
		t.Fatalf("err = %v; want the stop", err)
	}
	if inflight, _, _ := a.state(); inflight != 0 {
		t.Fatalf("in flight %d after the run; want 0", inflight)
	}
	source, _ := gateStoreFixture().SourceBytes(ctx, testInput().Doc)
	n := int64(len(base64.StdEncoding.EncodeToString(source)))
	var canonical []map[string]any
	for _, line := range logLines(logs, admissionAdmitLine) {
		if fields := line.ContextMap(); fields["kind"] == "canonical" {
			canonical = append(canonical, fields)
		}
	}
	// The literal multiples: parent 3.75 x the request the wrapper saw, tmp
	// 0.75 x the base64 source (the integer quarters).
	request := sizes.last()
	if len(canonical) != 1 || canonical[0]["n"] != n || canonical[0]["tmp"] != n*3/4 || canonical[0]["mode"] != "wait" || request == 0 {
		t.Fatalf("canonical admit lines %v (request %d); want one at n %d with the Docling copy, a wait take", canonical, request, n)
	}
	if parent := canonical[0]["parent"].(int64); parent != request*15/4 {
		t.Fatalf("canonical parent %d; want 3.75 x the request of %d bytes = %d", parent, request, request*15/4)
	}
}

// requestSizes records the request lengths a wrapper saw.
type requestSizes struct {
	mu    sync.Mutex
	sizes []int64
}

func (r *requestSizes) add(n int) {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.sizes = append(r.sizes, int64(n))
}

func (r *requestSizes) last() int64 {
	r.mu.Lock()
	defer r.mu.Unlock()
	if len(r.sizes) == 0 {
		return 0
	}
	return r.sizes[len(r.sizes)-1]
}

// sizingCanonical is processCanonical recording the request length.
type sizingCanonical struct {
	processCanonical
	sizes *requestSizes
}

func (s sizingCanonical) Canonical(ctx context.Context, request []byte, expected visioncanonical.Expected, workdir string) (*visioncanonical.Result, error) {
	s.sizes.add(len(request))
	return s.processCanonical.Canonical(ctx, request, expected, workdir)
}

// each entry holds the admission while its child runs: VisualGraph.
func TestVisualGraphHoldsTheAdmissionAroundTheChild(t *testing.T) {
	e := newVGEnv(t)
	a := permissiveAdmission()
	e.sidecar.Admission = a
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	var inflight int
	e.barriers["observe"] = func() {
		inflight, _, _ = a.state()
		cancel()
	}
	run, err := e.run(ctx, barrierStep("observe"), acquireStep(), resultStep("ok", "", false))
	if !errors.Is(err, context.Canceled) || run.Outcome != VisualGraphShutdown {
		t.Fatalf("err %v, outcome %v", err, run.Outcome)
	}
	if inflight != 1 {
		t.Fatalf("in flight %d while the child ran; want 1", inflight)
	}
	if inflight, _, _ := a.state(); inflight != 0 {
		t.Fatalf("in flight %d after the call; want 0", inflight)
	}
}

// the admission before the leases (lock order): an Index queued behind a
// cold child holds no vision lease and an Enrich queued behind it no tenant
// lock; each takes its lease once the cold child released.
func TestEntriesTakeTheAdmissionBeforeTheirLeases(t *testing.T) {
	var written []string
	enrichRequest, enrichAttempt := enrichRequestAttempt(&written)
	idle, _ := idleQdrant(t)
	// Enrich reports its child's start failure in its EnrichCall, not as an
	// error.
	for name, c := range map[string]struct {
		call   func(ctx context.Context, s *ProcessSidecar) error
		lease  string
		qdrant string
		fails  bool
	}{
		"index": {func(ctx context.Context, s *ProcessSidecar) error {
			request, attempt := visionIndexInputs("t1")
			_, err := s.Index(ctx, request, attempt)
			return err
		}, "acquire " + VisionRuntimeLease, idle.URL, true},
		"enrich": {func(ctx context.Context, s *ProcessSidecar) error {
			_, err := s.Enrich(ctx, enrichRequest, enrichAttempt)
			return err
		}, "acquire " + IntentKey(IndexLockKey("ragflow_t1")), enrichUpstream(t).URL, false},
	} {
		t.Run(name, func(t *testing.T) {
			logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
			a := permissiveAdmission()
			reg := newMemLocks()
			sidecar := entrySidecar(a, reg, visioncanonical.Command{Executable: "/nonexistent/sidecar"}, c.qdrant)
			releaseCold := coldHold(t, a)
			done := make(chan error, 1)
			go func() { done <- c.call(context.Background(), sidecar) }()
			awaitLogs(t, logs, admissionWaitLine, 1)
			if !stillWaiting(doneOf(done)) {
				t.Fatal("the entry returned beside the cold child")
			}
			if events := reg.snapshot(); len(events) != 0 {
				t.Fatalf("lock events %v while queued at the admission; want none", events)
			}
			releaseCold()
			select {
			case err := <-done:
				if (c.fails && err == nil) || errors.Is(err, context.Canceled) {
					t.Fatalf("err = %v; want the child's start failure", err)
				}
			case <-time.After(exclusionWait):
				t.Fatal("the entry never returned after the release")
			}
			if events := reg.snapshot(); len(events) == 0 || events[0] != c.lease {
				t.Fatalf("lock events %v; want %s first", events, c.lease)
			}
		})
	}
}

// deadlock cell: an ordinary Index already holding the vision lease while a
// cold take waits completes; the cold child then runs, after the lease's
// release.
func TestAnIndexHoldingTheVisionLeaseCompletesBeforeAColdTake(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	a := permissiveAdmission()
	reg := newMemLocks()
	server, q := idleQdrant(t)
	index := leaseSidecar(t, reg, server.URL, executable, time.Second)
	index.Admission = a
	indexCtx, stopIndex := context.WithCancel(context.Background())
	defer stopIndex()
	indexDone := make(chan error, 1)
	request, attempt := visionIndexInputs("t1")
	go func() { _, err := index.Index(indexCtx, request, attempt); indexDone <- err }()
	select {
	case <-q.upserted:
	case <-time.After(20 * time.Second):
		t.Fatal("the range never reached the gateway")
	}
	cold := admitAsync(a, context.Background(), warmTake("plan", "large", 1<<40))
	awaitLogs(t, logs, admissionColdLine, 1)
	if !stillWaiting(cold.done) {
		t.Fatal("the cold take ran beside the index child")
	}
	if _, _, pending := a.state(); pending != 1 {
		t.Fatalf("pending %d; want the cold take waiting", pending)
	}
	stopIndex()
	if err := <-indexDone; err == nil {
		t.Fatal("the stopped index succeeded")
	}
	if !returned(cold.done) || cold.err != nil {
		t.Fatal(cold.err)
	}
	reg.log("cold admitted")
	cold.grant.Release()
	events := reg.snapshot()
	if released, admitted := indexOf(events, "release "+VisionRuntimeLease), indexOf(events, "cold admitted"); released < 0 || admitted < released {
		t.Fatalf("events = %v; want the vision lease released before the cold take ran", events)
	}
}

// Run of a large document cell (r3 F3, R2-5) and the per-range n cell: no
// exclusive is taken; range 0's plan, canonical and index are cold in turn;
// the look-ahead canonical 1 tried at take(0) misses (a cold tryOnce) and is
// never retried as a look-ahead; index 0 runs alone; at take(1) fill starts
// canonical 2 (a warm look-ahead) before canonical 1 reruns as the head:
// with a signal that fits both, c1 ‖ c2; with one that fits one, canonical 1
// waits for canonical 2; index 1 after canonical 1; canonical 3 is admitted
// beside index 2 (the first canonical/index overlap). Every range presents
// the same n per kind. The look-ahead of a large document is not nil.
func TestALargeRunsChildrenAreAdmittedPerChild(t *testing.T) {
	want := sequentialOutput(t, 4)
	lowerLargeSource(t)
	for name, limit := range map[string]int64{"fits both": 100 * gib, "fits one": 2 * gib} {
		t.Run(name, func(t *testing.T) {
			logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
			signal := &fakeSignal{reading: MemReading{Limit: limit, Used: 512 << 20, TmpAvail: 1 << 40, Tasks: 1, HostAvail: 1 << 50}}
			a, err := NewChildAdmission(signal, 10*time.Millisecond, 20*time.Millisecond)
			if err != nil {
				t.Fatal(err)
			}
			a.live, a.foreign, a.gc = func() int64 { return 512 << 20 }, func() int64 { return 0 }, func() {}
			reg := newMemLocks()
			sidecar, runner := admittingRunner(t, a, 4, reg)
			pipe := sidecar.pipeSidecar
			if limit == 100*gib {
				// c1 ‖ c2: each waits for the other's start, so both are in flight.
				pipe.canonical = func(ctx context.Context, i int) error {
					switch i {
					case 1:
						return pipe.await(ctx, "canonical 2")
					case 2:
						return pipe.await(ctx, "canonical 1")
					}
					return nil
				}
			}
			// The first canonical/index overlap: index 2 waits for canonical 3
			// to start, which the admission must allow beside it.
			pipe.index = func(ctx context.Context, i int) error {
				if i == 2 && limit == 100*gib {
					return pipe.await(ctx, "canonical 3")
				}
				return nil
			}
			out, err := runner.Run(context.Background(), testInput(), nil)
			if err != nil {
				t.Fatalf("run: %v (timed out %v) trace %v", err, pipe.timedOut, pipe.snapshot())
			}
			if !reflect.DeepEqual(out, want) {
				t.Fatalf("output %+v; want the sequential run's %+v", out, want)
			}
			trace := pipe.snapshot()
			// The cold look-ahead miss spawns nothing (the fake records a start
			// only once admitted): canonical 1 starts once, as the head, after
			// index 0; the miss is on the run-end line.
			i0, i0done := indexOf(trace, "index 0"), indexOf(trace, "index 0 done")
			if starts, c1 := canonicalStarts(pipe, 1), indexOf(trace, "canonical 1"); starts != 1 || c1 < i0done {
				t.Fatalf("canonical 1 started %d times, first at %d (%v); want once as the head after index 0", starts, c1, trace)
			}
			// Index 0 ran alone: no canonical began between its start and its end.
			for _, e := range trace[i0:i0done] {
				if strings.HasPrefix(e, "canonical") && !strings.HasSuffix(e, "done") {
					t.Fatalf("trace %v; want index 0 alone", trace)
				}
			}
			summary := lookaheadSummary(t, logs)
			c1, c1done, c2, c2done := indexOf(trace, "canonical 1"), indexOf(trace, "canonical 1 done"), indexOf(trace, "canonical 2"), indexOf(trace, "canonical 2 done")
			if limit == 100*gib {
				// c1 ‖ c2 (the hooks make each wait for the other's start); the
				// only miss is canonical 1's cold one.
				if summary["no_headroom"] != int64(1) || summary["preempted"] != int64(0) || c2 < 0 || c2 > c1done || c1 > c2done {
					t.Fatalf("run-end line %v, trace %v; want no_headroom exactly 1 and c1 beside c2", summary, trace)
				}
			} else {
				// Only one fits: the look-ahead's tryOnce and the head's rerun
				// race to the admission at take(1); either canonical 2 is admitted
				// first and canonical 1 waits for it, or canonical 1 is first and
				// canonical 2 misses and reruns as the head (and so may canonical
				// 3 beside index 2). Never two children at once.
				overlap := c2 >= 0 && c2 < c1done && c1 < c2done
				if overlap || summary["no_headroom"].(int64) < 1 || summary["no_headroom"].(int64) > 3 {
					t.Fatalf("run-end line %v, trace %v; want canonical 1 and 2 serialised, one to three misses", summary, trace)
				}
			}
			if i1 := indexOf(trace, "index 1"); c1done < 0 || i1 < c1done {
				t.Fatalf("trace %v; want index 1 after canonical 1", trace)
			}
			cold := logLines(logs, admissionColdLine)
			if len(cold) != 3 {
				t.Fatalf("cold lines %d (%v); want range 0's plan, canonical and index", len(cold), cold)
			}
			perKind := map[string]map[int64]bool{}
			sidecar.mu.Lock()
			for _, take := range sidecar.takes {
				if perKind[take.Kind] == nil {
					perKind[take.Kind] = map[int64]bool{}
				}
				perKind[take.Kind][take.N] = true
			}
			sidecar.mu.Unlock()
			for kind, sizes := range perKind {
				if len(sizes) != 1 {
					t.Fatalf("%s presented %d sizes %v; want one per document", kind, len(sizes), sizes)
				}
			}
			if ahead := runner.lookahead(context.Background(), testInput().Doc, sixPageRanges(4).Ranges, nil); ahead == nil {
				t.Fatal("no look-ahead for a large document")
			} else {
				ahead.cancel()
			}
		})
	}
}

// pre-purge R4 cell: evidence at the document's size (a refusal observation
// of its canonical kind) fails the run before the purge, with no ledger and
// no child; a cold record passes; the mid-run near-OOM case (one of the
// run's own cold children killed while it was the cgroup) fails after the
// purge with the named error.
func TestPrePurgeR4(t *testing.T) {
	for name, c := range map[string]struct {
		refused bool
		kill    map[int]bool
	}{"refused before the purge": {refused: true}, "cold passes": {}, "killed mid-run": {kill: map[int]bool{0: true}}} {
		t.Run(name, func(t *testing.T) {
			logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
			a := permissiveAdmission()
			reg := newMemLocks()
			sidecar, runner := admittingRunner(t, a, 2, reg)
			sidecar.kill = c.kill
			store := pipeStore()
			store.prior = []*entity.Task{{ID: "prior"}}
			purger := &fakePurger{}
			runner.Store, runner.Purger = store, purger
			source, _ := store.SourceBytes(context.Background(), testInput().Doc)
			n := newSourceHolder(testInput().Doc, nil, source).bytes
			if c.refused {
				a.record.killed("canonical", n, true, costRefusal{peak: 3 * gib})
			}
			_, err := runner.Run(context.Background(), testInput(), nil)
			switch {
			case c.refused:
				if !errors.Is(err, ErrChildTooLarge) || purger.calls != 0 || len(store.ledger) != 0 || len(sidecar.takes) != 1 {
					t.Fatalf("err %v, purges %d, ledger rows %d, takes %d; want refused after the plan, before the purge", err, purger.calls, len(store.ledger), len(sidecar.takes))
				}
				if len(logLines(logs, admissionRefusedLine)) == 0 {
					t.Fatal("no refusal line")
				}
			case c.kill != nil:
				if !errors.Is(err, ErrChildTooLarge) || purger.calls != 1 || len(store.ledger) != 2 {
					t.Fatalf("err %v, purges %d, ledger rows %d; want the run failed after the purge", err, purger.calls, len(store.ledger))
				}
				if _, refused := a.record.evidence("canonical", n, 0, 0, 0, 1<<60); !refused {
					t.Fatal("the kill of the run's own cold child is no refusal observation")
				}
			default:
				if err != nil || purger.calls != 1 {
					t.Fatalf("err %v, purges %d; want the run completed", err, purger.calls)
				}
			}
		})
	}
}

// pre-purge R4 cell, contention: "fits now" is never checked before the
// purge: with another reservation holding the headroom the run proceeds (its
// children wait at their entries), it is not refused.
func TestPrePurgeR4NeverChecksFitsNow(t *testing.T) {
	ta := newTestAdmission(t, 10*gib, 1*gib)
	ta.warm("index", 100, 8*gib)
	ta.warm("canonical", 100, 2*gib)
	holder := admitAsync(ta.ChildAdmission, context.Background(), warmTake("index", "holder", 100))
	if !returned(holder.done) || holder.err != nil {
		t.Fatal(holder.err)
	}
	defer holder.grant.Release()
	fake := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t), admission: ta.ChildAdmission}
	purger := &fakePurger{}
	store := gateStoreFixture()
	store.prior = []*entity.Task{{ID: "prior"}}
	runner := testRunner(fake, store, purger)
	if _, err := runner.Run(context.Background(), testInput(), nil); err != nil || purger.calls != 1 {
		t.Fatalf("err %v, purges %d; want the run to proceed past the check under contention", err, purger.calls)
	}
}

// backfill plan, large document cell: with the gate free the plan is
// admitted like any child (cold, alone) and held around its child; with the
// gate held it is ErrLargeSourceBusy before any plan
// (TestBackfillLeavesTheMarkerWhileTheGateIsHeld).
func TestBackfillPlansALargeSourceLikeAnyChild(t *testing.T) {
	lowerLargeSource(t)
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	reg := newMemLocks()
	backfill, _ := gateBackfill(t, reg)
	command, seen := blockingChild(t)
	a := permissiveAdmission()
	backfill.Planner = entrySidecar(a, reg, command, "http://qdrant.invalid")
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	done := make(chan error, 1)
	go func() { _, _, err := backfill.Queue(ctx, "doc-1"); done <- err }()
	if !started(seen) {
		t.Fatal("the plan child never started")
	}
	if inflight, waiting, pending := a.state(); inflight != 1 || waiting != 0 || pending != 0 {
		t.Fatalf("in flight %d, waiting %d, pending %d during the backfill's plan; want 1, 0, 0", inflight, waiting, pending)
	}
	if events := reg.snapshot(); !reflect.DeepEqual(events, []string{"acquire " + LargeSourceLease, "source"}) {
		t.Fatalf("events = %v; want the gate and the read", events)
	}
	if lines := logLines(logs, admissionColdLine); len(lines) != 1 || lines[0].ContextMap()["kind"] != "plan" {
		t.Fatalf("cold lines %v; want the plan cold", lines)
	}
	cancel()
	select {
	case err := <-done:
		if err == nil {
			t.Fatal("the stopped backfill queued")
		}
	case <-time.After(exclusionWait):
		t.Fatal("Queue never returned")
	}
	if inflight, _, _ := a.state(); inflight != 0 {
		t.Fatalf("in flight %d after Queue; want 0", inflight)
	}
}

// ErrChildTooLarge mapping, marker cell: a backfill plan refused by the
// admission counts toward MaxEnrichmentRetries (permanent for this record;
// exhaustion names the reason), never left uncounted.
func TestResolveMarkerCountsAChildTooLarge(t *testing.T) {
	reg := newMemLocks()
	backfill, planner := gateBackfill(t, reg)
	refusal := &ChildTooLarge{Kind: "plan", N: 7, Peak: 9, Limit: 8}
	planner.during = func(context.Context) error { return refusal }
	db := backfill.Rows.DB
	got, err := backfill.ResolveMarker(context.Background(), dueMarker(t, db, "doc-1"))
	if m := markerOf(t, db, "doc-1"); got != MarkerRetried || !errors.Is(err, ErrChildTooLarge) || m == nil || m.RetryCount != 1 ||
		m.ProgressMsg == nil || !strings.Contains(*m.ProgressMsg, "cannot fit the cgroup alone") {
		t.Fatalf("%q, %v, marker %+v; want retried and counted with the reason", got, err, m)
	}
	if err := db.Model(&entity.Task{}).Where("id = ?", enrichmentMarkerID("doc-1")).UpdateColumn("retry_count", MaxEnrichmentRetries-1).Error; err != nil {
		t.Fatal(err)
	}
	if got, err := backfill.ResolveMarker(context.Background(), dueMarker(t, db, "doc-1")); got != MarkerExhausted || !errors.Is(err, ErrChildTooLarge) {
		t.Fatalf("%q, %v; want exhausted", got, err)
	}
}

// ErrChildTooLarge mapping, enrich cell (r3 F2): the classifier makes it the
// refused terminal with "admission:" in the message, never the retryable
// setup failure the sweep re-queues; a wait ended by a stop or a lost lease
// is the nil terminal (the row left, retry_count unchanged).
func TestClassifyEnrichmentMapsTheAdmission(t *testing.T) {
	refusal := &ChildTooLarge{Kind: "enrich", N: 7, Peak: 9, Limit: 8}
	terminal := ClassifyEnrichment(ClassifyInput{SetupErr: fmt.Errorf("enrich: %w", refusal), Duration: 1})
	if terminal == nil || terminal.Cause != EnrichmentRefused || terminal.Code != CodeChildTooLarge ||
		!strings.HasPrefix(terminal.Message, "admission: ") || terminal.Progress != -1 {
		t.Fatalf("terminal %+v; want refused with the admission's reason", terminal)
	}
	if got := ClassifyEnrichment(ClassifyInput{LeaseLost: true, SetupErr: context.Canceled, Duration: 1}); got != nil {
		t.Fatalf("a wait ended by the lease: %+v; want nil", got)
	}
	if got := ClassifyEnrichment(ClassifyInput{SetupErr: errors.New("setup failed"), Duration: 1}); got == nil || got.Cause != EnrichmentFailed {
		t.Fatalf("another setup error: %+v; want failed", got)
	}
}

// ErrChildTooLarge mapping, VG cell (r3 F2): a build refused at the entry is
// failed with the reason (the sweep writes failed), not shutdown; a stop or a
// lost lease in the wait keep shutdown / lease_lost.
func TestVisualGraphRefusedByTheAdmissionIsFailed(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	e := newVGEnv(t)
	a := permissiveAdmission()
	e.sidecar.Admission = a
	run, err := e.run(context.Background(), acquireStep(), resultStep("ok", "", false))
	if err != nil {
		t.Fatalf("first build: %v, %v", err, run.Outcome)
	}
	admits := logLines(logs, admissionAdmitLine)
	if len(admits) != 1 || admits[0].ContextMap()["kind"] != "visual_graph" {
		t.Fatalf("admit lines %v", admits)
	}
	n := admits[0].ContextMap()["n"].(int64)
	a.record.killed("visual_graph", n, true, costRefusal{peak: 3 * gib})
	before := e.ledger()
	run, err = e.run(context.Background(), acquireStep(), resultStep("ok", "", false))
	wantOutcome(t, run, VisualGraphFailed)
	if !errors.Is(err, ErrChildTooLarge) || run.Mutated || !reflect.DeepEqual(e.ledger(), before) {
		t.Fatalf("err %v, run %+v; want the refusal with nothing written", err, run)
	}
}

// stop / lost lease in a queued wait, run cell: an ordinary run queued at
// its plan behind a cold child returns the context error on a stop, and a
// lost lease (never context.Canceled) when its run lease lapsed.
func TestAnOrdinaryRunQueuedAtTheAdmissionEndsWithItsContext(t *testing.T) {
	for name, cause := range map[string]error{"stop": context.Canceled, "lost run lease": errLeaseLost} {
		t.Run(name, func(t *testing.T) {
			logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
			a := permissiveAdmission()
			reg := newMemLocks()
			fake := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t), admission: a}
			runner := testRunner(fake, gateStoreFixture(), &fakePurger{})
			real := entrySidecar(a, reg, visioncanonical.Command{Executable: "/nonexistent/sidecar"}, "http://qdrant.invalid")
			runner.Sidecar = planThrough{fakeSidecar: fake, process: real}
			defer coldHold(t, a)()
			ctx, cancel := context.WithCancelCause(context.Background())
			done := runAsync(runner, ctx)
			awaitLogs(t, logs, admissionWaitLine, 1)
			if !stillWaiting(doneOf(done)) {
				t.Fatal("the ordinary run passed the cold child")
			}
			cancel(cause)
			err := awaitRun(t, done)
			if cause == errLeaseLost {
				if !LeaseLost(ctx, err) || errors.Is(err, context.Canceled) {
					t.Fatalf("err = %v; want a lost lease without context.Canceled", err)
				}
				return
			}
			if !errors.Is(err, context.Canceled) || LeaseLost(ctx, err) {
				t.Fatalf("err = %v; want the context error", err)
			}
		})
	}
}

// planThrough runs plan calls through the real entry and the rest through
// the fake.
type planThrough struct {
	*fakeSidecar
	process *ProcessSidecar
}

func (s planThrough) Plan(ctx context.Context, request visioncanonical.PlanRequest) (*visioncanonical.PlanResult, error) {
	return s.process.Plan(ctx, request)
}

// enrich wait ended by stop / lost lease and VG wait error cells: a build
// queued behind a cold child ends as shutdown on a stop and as lease_lost on
// a lost build lease, never failed, with no wipe; the backfill of a small
// source queued behind a cold child leaves its marker uncounted on a stop.
func TestWaitsQueuedBehindAColdChildEndWithTheirContext(t *testing.T) {
	t.Run("visual graph", func(t *testing.T) {
		for name, cause := range map[string]error{"stop": nil, "lost lease": errLeaseLost} {
			t.Run(name, func(t *testing.T) {
				logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
				e := newVGEnv(t)
				a := permissiveAdmission()
				e.sidecar.Admission = a
				defer coldHold(t, a)()
				ctx, cancel := context.WithCancelCause(context.Background())
				before := e.ledger()
				type outcome struct {
					run VisualGraphRun
					err error
				}
				done := make(chan outcome, 1)
				go func() {
					run, err := e.run(ctx, acquireStep(), resultStep("ok", "", false))
					done <- outcome{run, err}
				}()
				awaitLogs(t, logs, admissionWaitLine, 1)
				select {
				case o := <-done:
					t.Fatalf("the build ran beside the cold child: %v", o.run.Outcome)
				case <-time.After(settle):
				}
				cancel(cause)
				var o outcome
				select {
				case o = <-done:
				case <-time.After(exclusionWait):
					t.Fatal("the build never returned")
				}
				want := VisualGraphShutdown
				if cause != nil {
					want = VisualGraphLeaseLost
				}
				wantOutcome(t, o.run, want)
				if lost := LeaseLost(ctx, o.err); lost != (cause != nil) || o.err == nil {
					t.Fatalf("err %v; lost lease %v", o.err, lost)
				}
				if o.run.Mutated || o.run.Wiped || !reflect.DeepEqual(e.ledger(), before) || e.lock.heldNow() {
					t.Fatalf("run %+v ledger %v, build lease held %v; want nothing written, no lease", o.run, e.ledger(), e.lock.heldNow())
				}
			})
		}
	})
	t.Run("backfill marker", func(t *testing.T) {
		logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
		reg := newMemLocks()
		backfill, planner := gateBackfill(t, reg)
		a := permissiveAdmission()
		backfill.Planner = entrySidecar(a, reg, visioncanonical.Command{Executable: "/nonexistent/sidecar"}, "http://qdrant.invalid")
		defer coldHold(t, a)()
		db := backfill.Rows.DB
		ctx, cancel := context.WithCancel(context.Background())
		type outcome struct {
			got string
			err error
		}
		done := make(chan outcome, 1)
		go func() {
			got, err := backfill.ResolveMarker(ctx, dueMarker(t, db, "doc-1"))
			done <- outcome{got, err}
		}()
		awaitLogs(t, logs, admissionWaitLine, 1)
		select {
		case o := <-done:
			t.Fatalf("ResolveMarker returned %q, %v beside the cold child", o.got, o.err)
		case <-time.After(settle):
		}
		cancel()
		select {
		case o := <-done:
			if m := markerOf(t, db, "doc-1"); o.got != MarkerLeft || !errors.Is(o.err, context.Canceled) || m == nil || m.RetryCount != 0 {
				t.Fatalf("%q, %v, marker %+v; want left on the stop, uncounted", o.got, o.err, m)
			}
		case <-time.After(exclusionWait):
			t.Fatal("ResolveMarker never returned after the stop")
		}
		if len(planner.calls) != 0 {
			t.Fatalf("fake plans %d; want none", len(planner.calls))
		}
	})
}

// tryOnce cell at the look-ahead: a look-ahead canonical whose tryOnce take
// misses (a cold child in flight) returns errNoHeadroom at once, is counted
// noHeadroom, releases its slot and grant, and the range reruns as the head
// once the cold child released; it is never an error of the run.
func TestALookaheadWithoutHeadroomRerunsAsTheHead(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	a := permissiveAdmission()
	releaseCold := coldHold(t, a)
	sidecar, runner, reg, _ := preemptRun(t)
	sidecar.fakeSidecar.admission = a
	real := entrySidecar(a, newMemLocks(), visioncanonical.Command{Executable: "/nonexistent/sidecar"}, "http://qdrant.invalid")
	var missed sync.WaitGroup
	missed.Add(1)
	sidecar.index = func(ctx context.Context, i int) error {
		if i != 0 {
			return nil
		}
		missed.Wait()
		releaseCold()
		return nil
	}
	first := true
	sidecar.canonical = func(ctx context.Context, i int) error {
		if i == 1 && first {
			first = false
			defer missed.Done()
			// The look-ahead call: the real entry's tryOnce take, missed.
			_, err := real.Canonical(ctx, []byte(`{}`), visioncanonical.Expected{}, "")
			if !errors.Is(err, errNoHeadroom) {
				t.Errorf("look-ahead canonical: %v; want errNoHeadroom", err)
			}
			return err
		}
		return nil
	}
	type result struct {
		out *Output
		err error
	}
	results := make(chan result, 1)
	go func() {
		out, err := runner.Run(context.Background(), testInput(), nil)
		results <- result{out, err}
	}()
	var got result
	select {
	case got = <-results:
	case <-time.After(exclusionWait):
		t.Fatalf("the run never returned: the look-ahead waited at the admission (trace %v)", sidecar.snapshot())
	}
	if got.err != nil {
		t.Fatal(got.err)
	}
	if want := sequentialOutput(t, 2); !reflect.DeepEqual(got.out, want) {
		t.Fatalf("output %+v; want the sequential run's %+v", got.out, want)
	}
	if n := canonicalStarts(sidecar, 1); n != 2 || len(sidecar.timedOut) > 0 {
		t.Fatalf("range 1 started %d times, timed out %v; want the look-ahead miss and one rerun", n, sidecar.timedOut)
	}
	if held := lookaheadHeld(reg); len(held) > 0 {
		t.Fatalf("slots still held: %v", held)
	}
	if runs, calls := budgetState(runner.Children); runs != 0 || calls != 0 {
		t.Fatalf("budget runs %d, calls %d after the run; want 0, 0", runs, calls)
	}
	if got := lookaheadSummary(t, logs); got["no_headroom"] != int64(1) || got["preempted"] != int64(0) {
		t.Fatalf("run-end line %v; want no_headroom 1", got)
	}
	if inflight, _, _ := a.state(); inflight != 0 {
		t.Fatalf("in flight %d after the run; want 0", inflight)
	}
}

// two large runs: the second waits at the gate, not at the admission.
func TestTwoLargeRunsSerializeAtTheGate(t *testing.T) {
	lowerLargeSource(t)
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	a := permissiveAdmission()
	reg := newMemLocks()
	runnerOf := func() (*Runner, chan struct{}) {
		fake := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t), admission: a}
		hold := make(chan struct{})
		runner := testRunner(fake, gateStoreFixture(), &fakePurger{})
		runner.Sidecar = holdingPlan{fakeSidecar: fake, hold: hold}
		runner.LargeSourceLock = reg.lock
		runner.LockTTL, runner.LockRenewEvery = time.Minute, 10*time.Millisecond
		return runner, hold
	}
	first, firstHold := runnerOf()
	second, secondHold := runnerOf()
	close(secondHold)
	firstDone := runAsync(first, context.Background())
	awaitLogs(t, logs, "fork profile: large source waits for the large-source gate", 1)
	secondDone := runAsync(second, context.Background())
	awaitLogs(t, logs, "fork profile: large source waits for the large-source gate", 2)
	if !stillWaiting(doneOf(secondDone)) {
		t.Fatal("the second large run ran beside the first")
	}
	if _, waiting, pending := a.state(); waiting != 0 || pending != 0 {
		t.Fatalf("waiting %d, pending %d; want the second run at the gate, not at the admission", waiting, pending)
	}
	close(firstHold)
	if err := awaitRun(t, firstDone); err != nil {
		t.Fatal(err)
	}
	if err := awaitRun(t, secondDone); err != nil {
		t.Fatal(err)
	}
	events := reg.snapshot()
	var acquires, releases []int
	for i, e := range events {
		switch e {
		case "acquire " + LargeSourceLease:
			acquires = append(acquires, i)
		case "release " + LargeSourceLease:
			releases = append(releases, i)
		}
	}
	if len(acquires) != 2 || len(releases) != 2 || acquires[1] < releases[0] {
		t.Fatalf("events = %v; want the second gate after the first's release", events)
	}
}

// holdingPlan blocks every fake plan until hold is closed.
type holdingPlan struct {
	*fakeSidecar
	hold chan struct{}
}

func (s holdingPlan) Plan(ctx context.Context, request visioncanonical.PlanRequest) (*visioncanonical.PlanResult, error) {
	select {
	case <-s.hold:
	case <-ctx.Done():
		return nil, ctx.Err()
	}
	return s.fakeSidecar.Plan(ctx, request)
}

// a build lease already lost when the uncontended take succeeds still
// releases the reservation (the outcome is lease_lost, from the call), so no
// later take waits on a leaked reservation.
func TestVisualGraphReleasesTheAdmissionWhenTheLeaseIsAlreadyLost(t *testing.T) {
	e := newVGEnv(t)
	a := permissiveAdmission()
	e.sidecar.Admission = a
	ctx, cancel := context.WithCancelCause(context.Background())
	cancel(errLeaseLost)
	run, err := e.run(ctx, acquireStep(), resultStep("ok", "", false))
	wantOutcome(t, run, VisualGraphLeaseLost)
	if !LeaseLost(ctx, err) || run.Mutated || run.Wiped {
		t.Fatalf("err %v, run %+v", err, run)
	}
	if inflight, _, _ := a.state(); inflight != 0 {
		t.Fatalf("in flight %d after the call; want 0 (leaked reservation)", inflight)
	}
}

// run end wake through Run: a take queued behind another reservation is
// woken when a run returns (the GC step first).
func TestRunReturningWakesTheAdmission(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	ta := newTestAdmission(t, 10*gib, 2*gib)
	ta.warm("canonical", 100, 3*gib)
	ta.warm("canonical", 200, 6*gib)
	fake := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t), admission: ta.ChildAdmission}
	runner := testRunner(fake, gateStoreFixture(), &fakePurger{})
	holder := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "holder", 100))
	if !returned(holder.done) || holder.err != nil {
		t.Fatal(holder.err)
	}
	w := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "w", 200))
	awaitLogs(t, logs, admissionWaitLine, 1)
	ta.mu.Lock()
	stopped := ta.clockStop
	ta.clockStop = nil
	ta.mu.Unlock()
	close(stopped)
	ta.gcDrop.Store(2 * gib)
	if _, err := runner.Run(context.Background(), testInput(), nil); err != nil {
		t.Fatal(err)
	}
	if !returned(w.done) || w.err != nil {
		t.Fatalf("w: %v; want admitted by the run's end (0 + 3 + 6 <= 10)", w.err)
	}
	holder.grant.Release()
	w.grant.Release()
}

// record dump (section 8): every Run logs the admission's record line once,
// before its plan, with the counters the measurement reads.
func TestRunLogsTheRecordDump(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	fake := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}
	if _, err := testRunner(fake, gateStoreFixture(), &fakePurger{}).Run(context.Background(), testInput(), nil); err != nil {
		t.Fatal(err)
	}
	lines := logLines(logs, admissionRecordLine)
	if len(lines) != 1 {
		t.Fatalf("record lines %d; want one per run", len(lines))
	}
	fields := lines[0].ContextMap()
	for _, key := range []string{"ticks", "releases", "no_progress_ticks", "no_headroom"} {
		if _, ok := fields[key]; !ok {
			t.Fatalf("record line %v; want %s", fields, key)
		}
	}
}

// release step through the real entries: a run's plan queued as the
// youngest waiter behind a head that cannot fit releases its payload (the
// run's holder and the plan request's source) and reads the source back
// (Store.SourceBytes a second time) at its admission, before its child
// spawns; the head runs cold meanwhile.
func TestAQueuedPlanReleasesItsPayloadAndRestoresBeforeTheSpawn(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	ta := newTestAdmission(t, 10*gib, 1*gib)
	store := gateStoreFixture()
	source, _ := store.SourceBytes(context.Background(), testInput().Doc)
	n := newSourceHolder(testInput().Doc, nil, source).bytes
	ta.warm("canonical", 100, 4*gib)
	ta.warm("plan", n, 4*gib)
	holder := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "holder", 100))
	if !returned(holder.done) || holder.err != nil {
		t.Fatal(holder.err)
	}
	ta.signal.set(func(r *MemReading) { r.Used = 9 * gib })
	head := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "head", 100))
	awaitLogs(t, logs, admissionWaitLine, 1)
	reg := newMemLocks()
	command, seen := blockingChild(t)
	fake := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t), admission: ta.ChildAdmission}
	runner := testRunner(fake, store, &fakePurger{})
	runner.Store = gateBackfillStore{Store: store, reg: reg}
	runner.Sidecar = planThrough{fakeSidecar: fake, process: entrySidecar(ta.ChildAdmission, reg, command, "http://qdrant.invalid")}
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	done := runAsync(runner, ctx)
	awaitLogs(t, logs, admissionWaitLine, 2)
	holder.grant.Release()
	// The progress rule: the youngest (the plan) releases; the head still does
	// not fit and runs cold; the plan stays queued, released.
	awaitLogs(t, logs, admissionReleasedLine, 1)
	if !returned(head.done) || head.err != nil || !head.grant.res.cold {
		t.Fatalf("head: %v; want admitted cold after the release step", head.err)
	}
	if fields := logLines(logs, admissionReleasedLine)[0].ContextMap(); fields["kind"] != "plan" || fields["bytes"] != n {
		t.Fatalf("released line %v; want the plan's payload of %d bytes", fields, n)
	}
	if _, err := os.Stat(seen); err == nil || indexOf(reg.snapshot(), "source") != 0 || len(reg.snapshot()) != 1 {
		t.Fatalf("child started %v, store events %v; want no child and one read while queued", err == nil, reg.snapshot())
	}
	head.grant.Release()
	if !started(seen) {
		t.Fatal("the plan child never started")
	}
	if events := reg.snapshot(); !reflect.DeepEqual(events, []string{"source", "source"}) {
		t.Fatalf("store events %v; want the source read back before the spawn", events)
	}
	cancel()
	if err := awaitRun(t, done); err == nil {
		t.Fatal("the stopped run succeeded")
	}
}

// sol F4 (pre-purge n), sol r2 R2-2: the pre-purge index check presents the
// n and durability the Index entry presents for the document: for a text
// document the chunk cap every text document shares, not durable. A
// completed observation at that n that no longer fits is another
// document's peak, so the text index is estimated from it (cold when the
// estimate fails R4), never refused, at the pre-purge check and at the
// entry; a durable take at the same n is refused on it.
func TestPrePurgeR4ChecksTheTextIndexAtTheEntrysSize(t *testing.T) {
	seed := func(t *testing.T) *testAdmission {
		ta := newTestAdmission(t, 10*gib, 1*gib)
		ta.record.observe("index", maxResult, 8*gib, 0)
		ta.live.Store(3 * gib) // 8 + 3 > 10: the completed observation no longer fits
		return ta
	}
	t.Run("pre-purge", func(t *testing.T) {
		ta := seed(t)
		reg := newMemLocks()
		sidecar, runner := admittingRunner(t, ta.ChildAdmission, 2, reg)
		store := pipeStore()
		store.prior = []*entity.Task{{ID: "prior"}}
		purger := &fakePurger{}
		runner.Store, runner.Purger = store, purger
		_, err := runner.Run(context.Background(), testInput(), nil)
		if err != nil || purger.calls != 1 || len(sidecar.takes) < 2 {
			t.Fatalf("err %v, purges %d, takes %d; want the text document purged and run, not refused", err, purger.calls, len(sidecar.takes))
		}
	})
	t.Run("entry", func(t *testing.T) {
		ta := seed(t)
		text := indexTake("d", visioncanonical.IndexRequest{Task: []byte("{}")})
		grant, err := ta.Admit(context.Background(), text)
		if err != nil || !grant.res.cold {
			t.Fatalf("text index: %v; want admitted cold, not refused", err)
		}
		grant.Release()
		if _, err := ta.Admit(context.Background(), warmTake("index", "d", maxResult)); !errors.Is(err, ErrChildTooLarge) {
			t.Fatalf("durable take at the same n: %v; want ErrChildTooLarge", err)
		}
	})
}

// astra F5b: a look-ahead call built while the run's source is released
// misses (no headroom) instead of reading the source back before its
// tryOnce; the head reads it back.
func TestALookaheadMissesInsteadOfReadingAReleasedSourceBack(t *testing.T) {
	reg := newMemLocks()
	store := gateBackfillStore{Store: pipeStore(), reg: reg}
	in := testInput()
	source, _ := pipeStore().SourceBytes(context.Background(), in.Doc)
	holder := newSourceHolder(in.Doc, store, source)
	holder.release()
	fake := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}
	runner := testRunner(fake, pipeStore(), &fakePurger{})
	scope := visioncanonical.Scope{TenantID: in.Tenant.ID, KBID: in.KB.ID, DocID: in.Doc.ID, Generation: "log-1"}
	_, _, err := runner.canonicalRange(withTryOnce(context.Background()), in, scope, holder, "0123456789abcdef0123456789abcdef", twoRanges().Ranges[0], map[string]any{}, map[string]any{})
	if !errors.Is(err, errNoHeadroom) || len(reg.snapshot()) != 0 {
		t.Fatalf("look-ahead: %v, store events %v; want a miss with no read back", err, reg.snapshot())
	}
	_, _, err = runner.canonicalRange(context.Background(), in, scope, holder, "0123456789abcdef0123456789abcdef", twoRanges().Ranges[0], map[string]any{}, map[string]any{})
	if err != nil || !reflect.DeepEqual(reg.snapshot(), []string{"source"}) {
		t.Fatalf("head: %v, store events %v; want the source read back once", err, reg.snapshot())
	}
}

// release step through the real Canonical entry: a run's head canonical
// queued as the youngest waiter releases its payload (the holder and the
// request bytes) and rebuilds the request at its admission, before its
// child spawns.
func TestAQueuedCanonicalReleasesItsPayloadAndRestoresBeforeTheSpawn(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	ta := newTestAdmission(t, 10*gib, 1*gib)
	ta.warm("canonical", 100, 4*gib)
	ta.warm("index", 100, 1*gib)
	holder := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "holder", 100))
	if !returned(holder.done) || holder.err != nil {
		t.Fatal(holder.err)
	}
	ta.signal.set(func(r *MemReading) { r.Used = 9 * gib })
	head := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "head", 100))
	awaitLogs(t, logs, admissionWaitLine, 1)
	reg := newMemLocks()
	command, seen := blockingChild(t)
	store := gateStoreFixture()
	fake := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t), admission: ta.ChildAdmission}
	runner := testRunner(fake, store, &fakePurger{})
	runner.Store = gateBackfillStore{Store: store, reg: reg}
	runner.Sidecar = processCanonical{fakeSidecar: fake, process: entrySidecar(ta.ChildAdmission, reg, command, "http://qdrant.invalid")}
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	done := runAsync(runner, ctx)
	awaitLogs(t, logs, admissionWaitLine, 2)
	holder.grant.Release()
	awaitLogs(t, logs, admissionReleasedLine, 1)
	if !returned(head.done) || head.err != nil || !head.grant.res.cold {
		t.Fatalf("head: %v; want admitted cold after the release step", head.err)
	}
	if fields := logLines(logs, admissionReleasedLine)[0].ContextMap(); fields["kind"] != "canonical" {
		t.Fatalf("released line %v; want the canonical take's payload", fields)
	}
	if _, err := os.Stat(seen); err == nil || !reflect.DeepEqual(reg.snapshot(), []string{"source"}) {
		t.Fatalf("child started %v, store events %v; want no child and one read while queued", err == nil, reg.snapshot())
	}
	head.grant.Release()
	if !started(seen) {
		t.Fatal("the canonical child never started")
	}
	if events := reg.snapshot(); !reflect.DeepEqual(events, []string{"source", "source"}) {
		t.Fatalf("store events %v; want the source read back before the spawn", events)
	}
	cancel()
	if err := awaitRun(t, done); err == nil {
		t.Fatal("the stopped run succeeded")
	}
}

// release step through the real Index entry: a vision index queued as the
// youngest waiter releases its payload (the holder and the request's
// source) and refills it at its admission, before its child spawns (the
// boundary refuses a vision request without its source, so the child
// reaching the gateway proves the refill).
func TestAQueuedIndexReleasesItsPayloadAndRestoresBeforeTheSpawn(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	ta := newTestAdmission(t, 10*gib, 1*gib)
	reg := newMemLocks()
	store := gateBackfillStore{Store: gateStoreFixture(), reg: reg}
	source, _ := gateStoreFixture().SourceBytes(context.Background(), testInput().Doc)
	holder := newSourceHolder(testInput().Doc, store, source)
	request, attempt := visionIndexInputs("t1")
	src, _ := holder.src(context.Background())
	request.Source = &src
	n, _ := indexSize(holder.bytes, 0, 0)
	ta.warm("index", n, 1*gib)
	ta.warm("canonical", 100, 4*gib)
	holding := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "holder", 100))
	if !returned(holding.done) || holding.err != nil {
		t.Fatal(holding.err)
	}
	ta.signal.set(func(r *MemReading) { r.Used = 9 * gib })
	head := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "head", 100))
	awaitLogs(t, logs, admissionWaitLine, 1)
	server, q := idleQdrant(t)
	index := leaseSidecar(t, reg, server.URL, executable, time.Second)
	index.Admission = ta.ChildAdmission
	indexCtx, stopIndex := context.WithCancel(withAdmissionCall(context.Background(), admissionCall{holder: holder}))
	defer stopIndex()
	indexDone := make(chan error, 1)
	go func() { _, err := index.Index(indexCtx, request, attempt); indexDone <- err }()
	awaitLogs(t, logs, admissionWaitLine, 2)
	holding.grant.Release()
	awaitLogs(t, logs, admissionReleasedLine, 1)
	if !returned(head.done) || head.err != nil || !head.grant.res.cold {
		t.Fatalf("head: %v; want admitted cold after the release step", head.err)
	}
	if len(reg.snapshot()) != 0 || request.Source.BytesB64 != "" {
		t.Fatalf("store events %v, request source %d bytes while queued; want the payload released", reg.snapshot(), len(request.Source.BytesB64))
	}
	head.grant.Release()
	select {
	case <-q.upserted:
	case <-time.After(20 * time.Second):
		t.Fatal("the index child never reached the gateway")
	}
	if events := reg.snapshot(); indexOf(events, "source") != 0 {
		t.Fatalf("store events %v; want the source read back before the spawn", events)
	}
	stopIndex()
	<-indexDone
}
