package forkrun

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"reflect"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"go.uber.org/zap"

	"ragflow/internal/entity"
	"ragflow/internal/visioncanonical"
)

// Pins of the child exclusion's wiring (p5_u2_exclusive_large_design.md E2):
// every ProcessSidecar entry holds it shared around its child, before any
// Kvrocks lease; Runner.Run holds it exclusive around a large document,
// after the gate and before the source read, and its own children pass; the
// waits end with the caller's context on every path that reaches them.

const exclusionHelperEnv = "FORKRUN_EXCLUSION_HELPER"

// TestForkExclusionHelperProcess is a fake sidecar of any mode: it reads its
// request, records that it started in the file the environment names, and
// waits to be killed.
func TestForkExclusionHelperProcess(t *testing.T) {
	seen := os.Getenv(exclusionHelperEnv)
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
	return visioncanonical.Command{Executable: executable, Args: []string{"-test.run=^TestForkExclusionHelperProcess$"},
		Env: []string{exclusionHelperEnv + "=" + seen}}, seen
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

// entrySidecar is a ProcessSidecar on lock whose Kvrocks locks come from reg
// and whose gateway talks to qdrantURL.
func entrySidecar(lock *ChildExclusion, reg *memLocks, command visioncanonical.Command, qdrantURL string) *ProcessSidecar {
	return &ProcessSidecar{Exclusion: lock, Command: command,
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
	return planRequest(in, scope, visioncanonical.Source{Name: "doc.pdf", SHA256: "x", BytesB64: ""}, map[string]any{}, map[string]any{})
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

// enrichUpstream is a Qdrant with one text point of the enrich fixture's
// document.
func enrichUpstream(t *testing.T) *httptest.Server {
	t.Helper()
	q := &enrichQdrant{pages: map[string][][]map[string]any{"ragflow_t1": {{textPoint("aaaaaaaaaaaaaaa1", nil)}}}}
	upstream := httptest.NewServer(q)
	t.Cleanup(upstream.Close)
	return upstream
}

// exclusionSidecar is the recorded sidecar of a run under the exclusion: each
// call is logged into reg with whether the exclusive is held, then served by
// the fake, by a hold, or by a real ProcessSidecar on the same lock.
type exclusionSidecar struct {
	*fakeSidecar
	lock *ChildExclusion
	reg  *memLocks
	// real serves the entries named true.
	real                               *ProcessSidecar
	realPlan, realCanonical, realIndex bool
	// planHold, when set, blocks every fake plan until it is closed.
	planHold chan struct{}
	// planStarted is closed (once) when a plan reaches the hold.
	planStarted chan struct{}
	planOnce    sync.Once
}

func (s *exclusionSidecar) ChildExclusion() *ChildExclusion { return s.lock }

func (s *exclusionSidecar) note(kind string) {
	_, exclusive, _ := s.lock.state()
	s.reg.log(fmt.Sprintf("%s exclusive: %v", kind, exclusive))
}

func (s *exclusionSidecar) Plan(ctx context.Context, request visioncanonical.PlanRequest) (*visioncanonical.PlanResult, error) {
	s.note("plan")
	if s.realPlan {
		return s.real.Plan(ctx, request)
	}
	if s.planHold != nil {
		s.planOnce.Do(func() { close(s.planStarted) })
		select {
		case <-s.planHold:
		case <-ctx.Done():
			return nil, ctx.Err()
		}
	}
	return s.fakeSidecar.Plan(ctx, request)
}

func (s *exclusionSidecar) Canonical(ctx context.Context, request []byte, expected visioncanonical.Expected, workdir string) (*visioncanonical.Result, error) {
	s.note("canonical")
	if s.realCanonical {
		return s.real.Canonical(ctx, request, expected, workdir)
	}
	return s.fakeSidecar.Canonical(ctx, request, expected, workdir)
}

func (s *exclusionSidecar) Index(ctx context.Context, request visioncanonical.IndexRequest, attempt IndexAttempt) (*visioncanonical.IndexResult, error) {
	s.note("index")
	if s.realIndex {
		return s.real.Index(ctx, request, attempt)
	}
	return s.fakeSidecar.Index(ctx, request, attempt)
}

// exclusionStore logs the source read with whether the exclusive is held.
type exclusionStore struct {
	*fakeStore
	lock *ChildExclusion
	reg  *memLocks
}

func (s exclusionStore) SourceBytes(ctx context.Context, doc *entity.Document) ([]byte, error) {
	_, exclusive, _ := s.lock.state()
	s.reg.log(fmt.Sprintf("source exclusive: %v", exclusive))
	return s.fakeStore.SourceBytes(ctx, doc)
}

// gateStateLock is the gate lock logging whether the exclusive is held when
// the gate is taken and when it is released.
type gateStateLock struct {
	Lock
	lock *ChildExclusion
	reg  *memLocks
}

func (l gateStateLock) AcquireWithin(ctx context.Context) (bool, error) {
	ok, err := l.Lock.AcquireWithin(ctx)
	if ok {
		_, exclusive, _ := l.lock.state()
		l.reg.log(fmt.Sprintf("exclusive at gate acquire: %v", exclusive))
	}
	return ok, err
}

func (l gateStateLock) Release(ctx context.Context) bool {
	_, exclusive, _ := l.lock.state()
	l.reg.log(fmt.Sprintf("exclusive at gate release: %v", exclusive))
	return l.Lock.Release(ctx)
}

// exclusionRunner is a runner over the recorded sidecar on lock, the gate on
// reg, and the logging store.
func exclusionRunner(t *testing.T, lock *ChildExclusion, reg *memLocks, fake *fakeSidecar) (*Runner, *exclusionSidecar) {
	t.Helper()
	store := gateStoreFixture()
	runner := testRunner(fake, store, &fakePurger{})
	sidecar := &exclusionSidecar{fakeSidecar: fake, lock: lock, reg: reg}
	runner.Sidecar = sidecar
	runner.Store = exclusionStore{fakeStore: store, lock: lock, reg: reg}
	runner.LockTTL, runner.LockRenewEvery = time.Minute, 10*time.Millisecond
	runner.LargeSourceLock = func(key string, wait time.Duration) Lock {
		return gateStateLock{Lock: reg.lock(key, wait), lock: lock, reg: reg}
	}
	return runner, sidecar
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

func hasEvent(events []string, event string) bool {
	for _, e := range events {
		if e == event {
			return true
		}
	}
	return false
}

func indexOf(events []string, event string) int {
	for i, e := range events {
		if e == event {
			return i
		}
	}
	return -1
}

// noExclusionSidecar is a Sidecar without ChildExclusion().
type noExclusionSidecar struct{ Sidecar }

// E2 nil lock: on a sidecar without the exclusion every entry fails before
// its child; Run refuses a large document on a Sidecar without the lock
// before the source read.
func TestEntriesRefuseWithoutTheChildExclusion(t *testing.T) {
	command, seen := blockingChild(t)
	reg := newMemLocks()
	sidecar := entrySidecar(nil, reg, command, enrichUpstream(t).URL)
	ctx := context.Background()
	if _, err := sidecar.Plan(ctx, planInputs()); !errors.Is(err, errNoChildExclusion) {
		t.Fatalf("plan: %v", err)
	}
	if _, err := sidecar.Canonical(ctx, []byte("{}"), visioncanonical.Expected{}, ""); !errors.Is(err, errNoChildExclusion) {
		t.Fatalf("canonical: %v", err)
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
	e.sidecar.Exclusion = nil
	run, err := e.run(ctx, acquireStep(), resultStep("ok", "", false))
	if !errors.Is(err, errNoChildExclusion) || run.Outcome != VisualGraphFailed || run.Mutated {
		t.Fatalf("visual graph: %v, outcome %v, mutated %v", err, run.Outcome, run.Mutated)
	}
	if _, err := os.Stat(seen); err == nil || len(reg.snapshot()) != 0 {
		t.Fatalf("a child started (%v) or a lock was taken (%v) without the exclusion", err == nil, reg.snapshot())
	}

	lowerLargeSource(t)
	for name, sidecar := range map[string]Sidecar{
		"no method": noExclusionSidecar{&fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}},
		"nil lock":  &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)},
	} {
		t.Run(name, func(t *testing.T) {
			reg := newMemLocks()
			fake := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}
			runner, _ := exclusionRunner(t, NewChildExclusion(), reg, fake)
			runner.Sidecar = sidecar
			_, err := runner.Run(context.Background(), testInput(), nil)
			if !errors.Is(err, errNoChildExclusion) || fake.planned != 0 {
				t.Fatalf("err = %v, plans %d; want refused", err, fake.planned)
			}
			if events := reg.snapshot(); len(events) != 4 || events[1] != "exclusive at gate acquire: false" || hasEvent(events, "source exclusive: false") {
				t.Fatalf("events = %v; want the gate taken and released around the refusal, no read", events)
			}
		})
	}
}

// E2 each entry holds shared while its child runs: Plan, Index and Enrich
// hold it from before the child started until after it returned (Canonical:
// TestCanonicalHoldsSharedAroundTheChild, VisualGraph:
// TestVisualGraphHoldsSharedAroundTheChild).
func TestEntriesHoldSharedAroundTheChild(t *testing.T) {
	var written []string
	enrichRequest, enrichAttempt := enrichRequestAttempt(&written)
	indexRequest, indexAttempt := plainIndexInputs()
	// Enrich reports a killed child in its EnrichCall, not as an error.
	for name, c := range map[string]struct {
		call  func(ctx context.Context, s *ProcessSidecar) error
		fails bool
	}{
		"plan": {func(ctx context.Context, s *ProcessSidecar) error { _, err := s.Plan(ctx, planInputs()); return err }, true},
		"index": {func(ctx context.Context, s *ProcessSidecar) error {
			_, err := s.Index(ctx, indexRequest, indexAttempt)
			return err
		}, true},
		"enrich": {func(ctx context.Context, s *ProcessSidecar) error {
			_, err := s.Enrich(ctx, enrichRequest, enrichAttempt)
			return err
		}, false},
	} {
		t.Run(name, func(t *testing.T) {
			command, seen := blockingChild(t)
			lock := NewChildExclusion()
			sidecar := entrySidecar(lock, newMemLocks(), command, enrichUpstream(t).URL)
			ctx, cancel := context.WithCancel(context.Background())
			defer cancel()
			done := make(chan error, 1)
			go func() { done <- c.call(ctx, sidecar) }()
			if !started(seen) {
				t.Fatal("the child never started")
			}
			if shared, exclusive, _ := lock.state(); shared != 1 || exclusive {
				t.Fatalf("holders %d, exclusive %v while the child runs; want 1, false", shared, exclusive)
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
			if shared, _, _ := lock.state(); shared != 0 {
				t.Fatalf("holders %d after the call; want 0", shared)
			}
		})
	}
}

// E2 each entry holds shared while its child runs: Canonical with a request
// that reaches the child.
func TestCanonicalHoldsSharedAroundTheChild(t *testing.T) {
	command, seen := blockingChild(t)
	lock := NewChildExclusion()
	sidecar := entrySidecar(lock, newMemLocks(), command, "http://qdrant.invalid")
	fake := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}
	runner := testRunner(fake, gateStoreFixture(), &fakePurger{})
	runner.Sidecar = processCanonical{fakeSidecar: fake, process: sidecar}
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	done := runAsync(runner, ctx)
	if !started(seen) {
		t.Fatal("the child never started")
	}
	if shared, exclusive, _ := lock.state(); shared != 1 || exclusive {
		t.Fatalf("holders %d, exclusive %v while the child runs; want 1, false", shared, exclusive)
	}
	cancel()
	if err := awaitRun(t, done); !errors.Is(err, context.Canceled) {
		t.Fatalf("err = %v; want the stop", err)
	}
	if shared, _, _ := lock.state(); shared != 0 {
		t.Fatalf("holders %d after the run; want 0", shared)
	}
}

// E2 each entry holds shared while its child runs: VisualGraph.
func TestVisualGraphHoldsSharedAroundTheChild(t *testing.T) {
	e := newVGEnv(t)
	lock := NewChildExclusion()
	e.sidecar.Exclusion = lock
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	var shared int
	var exclusive bool
	e.barriers["observe"] = func() {
		shared, exclusive, _ = lock.state()
		cancel()
	}
	run, err := e.run(ctx, barrierStep("observe"), acquireStep(), resultStep("ok", "", false))
	if !errors.Is(err, context.Canceled) || run.Outcome != VisualGraphShutdown {
		t.Fatalf("err %v, outcome %v", err, run.Outcome)
	}
	if shared != 1 || exclusive {
		t.Fatalf("holders %d, exclusive %v while the child ran; want 1, false", shared, exclusive)
	}
	if shared, _, _ := lock.state(); shared != 0 {
		t.Fatalf("holders %d after the call; want 0", shared)
	}
}

// E2 shared before the leases: an Index blocked at shared holds no vision
// lease and an Enrich blocked at shared holds no tenant lock; each takes its
// lease once the exclusive released.
func TestEntriesTakeSharedBeforeTheirLeases(t *testing.T) {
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
			lock := NewChildExclusion()
			reg := newMemLocks()
			sidecar := entrySidecar(lock, reg, visioncanonical.Command{Executable: "/nonexistent/sidecar"}, c.qdrant)
			_, releaseExclusive, err := lock.Exclusive(context.Background(), "large")
			if err != nil {
				t.Fatal(err)
			}
			done := make(chan error, 1)
			go func() { done <- c.call(context.Background(), sidecar) }()
			awaitLogs(t, logs, waitLine, 1)
			if !stillWaiting(doneOf(done)) {
				t.Fatal("the entry returned under the exclusive")
			}
			if events := reg.snapshot(); len(events) != 0 {
				t.Fatalf("lock events %v while blocked at shared; want none", events)
			}
			releaseExclusive()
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

// E2 deadlock cell: an ordinary Index already holding the vision lease while
// the large run waits exclusive completes; the large run then proceeds.
func TestAnIndexHoldingTheVisionLeaseCompletesBeforeTheLargeRun(t *testing.T) {
	lowerLargeSource(t)
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	lock := NewChildExclusion()
	reg := newMemLocks()
	server, q := idleQdrant(t)
	index := leaseSidecar(t, reg, server.URL, executable, time.Second)
	index.Exclusion = lock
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
	runner, _ := exclusionRunner(t, lock, reg, &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)})
	runDone := runAsync(runner, context.Background())
	awaitLogs(t, logs, drainLine, 1)
	if !stillWaiting(doneOf(runDone)) || hasEvent(reg.snapshot(), "source exclusive: true") {
		t.Fatalf("the large run read its source beside an index child: %v", reg.snapshot())
	}
	if _, _, pending := lock.state(); pending != 1 {
		t.Fatalf("pending %d; want the large run waiting", pending)
	}
	stopIndex()
	if err := <-indexDone; err == nil {
		t.Fatal("the stopped index succeeded")
	}
	if err := awaitRun(t, runDone); err != nil {
		t.Fatal(err)
	}
	events := reg.snapshot()
	if released, read := indexOf(events, "release "+VisionRuntimeLease), indexOf(events, "source exclusive: true"); released < 0 || read < released {
		t.Fatalf("events = %v; want the vision lease released before the large run's read", events)
	}
}

// E2 large run: exclusive taken after the gate and before the source read,
// held through every child, released when Run returns and before the gate;
// on success and on failure.
func TestRunHoldsExclusiveInsideTheGateAroundALargeSource(t *testing.T) {
	lowerLargeSource(t)
	for name, indexErr := range map[string]error{"success": nil, "failure": errors.New("index process exited 1")} {
		t.Run(name, func(t *testing.T) {
			lock := NewChildExclusion()
			reg := newMemLocks()
			runner, _ := exclusionRunner(t, lock, reg, &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t), indexErr: indexErr})
			_, err := runner.Run(context.Background(), testInput(), nil)
			want := []string{"acquire " + LargeSourceLease, "exclusive at gate acquire: false", "source exclusive: true", "plan exclusive: true",
				"canonical exclusive: true", "index exclusive: true", "canonical exclusive: true", "index exclusive: true",
				"exclusive at gate release: false", "release " + LargeSourceLease}
			if indexErr != nil {
				want = append(want[:6:6], want[8:]...)
			}
			if !errors.Is(err, indexErr) || !reflect.DeepEqual(reg.snapshot(), want) {
				t.Fatalf("err = %v, events = %v; want %v", err, reg.snapshot(), want)
			}
			if shared, exclusive, pending := lock.state(); shared != 0 || exclusive || pending != 0 {
				t.Fatalf("holders %d, exclusive %v, pending %d after the run; want nothing held", shared, exclusive, pending)
			}
		})
	}
}

// E2 large run's own children: the plan, canonical and index entries of the
// real sidecar pass under the run's exclusive (the owner on the context),
// each reaching its child.
func TestTheLargeRunsOwnChildrenPassUnderItsExclusive(t *testing.T) {
	lowerLargeSource(t)
	for _, entry := range []string{"plan", "canonical", "index"} {
		t.Run(entry, func(t *testing.T) {
			lock := NewChildExclusion()
			reg := newMemLocks()
			server, _ := idleQdrant(t)
			real := entrySidecar(lock, reg, visioncanonical.Command{Executable: "/nonexistent/sidecar"}, server.URL)
			runner, sidecar := exclusionRunner(t, lock, reg, &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)})
			sidecar.real = real
			sidecar.realPlan, sidecar.realCanonical, sidecar.realIndex = entry == "plan", entry == "canonical", entry == "index"
			err := awaitRun(t, runAsync(runner, context.Background()))
			if err == nil || errors.Is(err, context.Canceled) || errors.Is(err, context.DeadlineExceeded) {
				t.Fatalf("err = %v; want the child's start failure", err)
			}
			if !hasEvent(reg.snapshot(), entry+" exclusive: true") {
				t.Fatalf("events = %v; want the %s entry called under the exclusive", reg.snapshot(), entry)
			}
			if entry == "index" && !hasEvent(reg.snapshot(), "acquire "+IndexLockKey(TenantCollection("trial-tenant"))) {
				t.Fatalf("events = %v; want the index entry past shared at its tenant lock", reg.snapshot())
			}
		})
	}
}

// E2 ordinary arrives under exclusive: an ordinary entry waits, the wait is
// logged with both ids and its length, and its child starts only after the
// large run's last child ran (the exclusive is released right before Run
// returns).
func TestAnOrdinaryChildWaitsForTheLargeRun(t *testing.T) {
	lowerLargeSource(t)
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	lock := NewChildExclusion()
	reg := newMemLocks()
	runner, sidecar := exclusionRunner(t, lock, reg, &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)})
	sidecar.planHold, sidecar.planStarted = make(chan struct{}), make(chan struct{})
	runDone := runAsync(runner, context.Background())
	select {
	case <-sidecar.planStarted:
	case <-time.After(exclusionWait):
		t.Fatal("the large run never reached its plan")
	}
	command, seen := blockingChild(t)
	ordinary := entrySidecar(lock, reg, command, "http://qdrant.invalid")
	request := planInputs()
	request.Scope.DocID = "ordinary"
	ordinaryCtx, stopOrdinary := context.WithCancel(context.Background())
	defer stopOrdinary()
	ordinaryDone := make(chan error, 1)
	go func() {
		_, err := ordinary.Plan(ordinaryCtx, request)
		ordinaryDone <- err
	}()
	awaitLogs(t, logs, waitLine, 1)
	if !stillWaiting(doneOf(ordinaryDone)) {
		t.Fatal("the ordinary plan ran beside the large run")
	}
	if _, err := os.Stat(seen); err == nil {
		t.Fatal("the ordinary child started under the large run")
	}
	close(sidecar.planHold)
	if !started(seen) {
		t.Fatal("the ordinary child never started")
	}
	reg.log("ordinary child started")
	if err := awaitRun(t, runDone); err != nil {
		t.Fatal(err)
	}
	stopOrdinary()
	select {
	case <-ordinaryDone:
	case <-time.After(exclusionWait):
		t.Fatal("the ordinary plan never returned")
	}
	events := reg.snapshot()
	lastIndex := -1
	for i, e := range events {
		if e == "index exclusive: true" {
			lastIndex = i
		}
	}
	if lastIndex < 0 || indexOf(events, "ordinary child started") < lastIndex {
		t.Fatalf("events = %v; want the ordinary child after the large run's last index", events)
	}
	waits := logLines(logs, "fork profile: child waits for the exclusive large run")
	if len(waits) != 1 {
		t.Fatalf("wait lines %d; want one", len(waits))
	}
	if fields := waits[0].ContextMap(); fields["doc_id"] != "ordinary" || fields["kind"] != "plan" || fields["large_doc_id"] != "docling_outline" {
		t.Fatalf("wait line fields %v", fields)
	}
	waited := logLines(logs, "fork profile: child waited for the exclusive large run")
	if len(waited) != 1 || waited[0].ContextMap()["wait_seconds"].(float64) <= 0 {
		t.Fatalf("wait-end lines %v; want one with the wait in seconds", waited)
	}
}

// E2 large arrives during an in-flight child: the large run waits, the drain
// is logged, and the run starts right after that child returned.
func TestTheLargeRunWaitsForAnInFlightChild(t *testing.T) {
	lowerLargeSource(t)
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	lock := NewChildExclusion()
	reg := newMemLocks()
	command, seen := blockingChild(t)
	ordinary := entrySidecar(lock, reg, command, "http://qdrant.invalid")
	ordinaryCtx, stopOrdinary := context.WithCancel(context.Background())
	defer stopOrdinary()
	ordinaryDone := make(chan error, 1)
	request := planInputs()
	request.Scope.DocID = "ordinary"
	go func() {
		_, err := ordinary.Plan(ordinaryCtx, request)
		ordinaryDone <- err
	}()
	if !started(seen) {
		t.Fatal("the ordinary child never started")
	}
	runner, _ := exclusionRunner(t, lock, reg, &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)})
	runDone := runAsync(runner, context.Background())
	awaitLogs(t, logs, drainLine, 1)
	if !stillWaiting(doneOf(runDone)) || hasEvent(reg.snapshot(), "source exclusive: true") {
		t.Fatalf("the large run read its source beside a child: %v", reg.snapshot())
	}
	reg.log("ordinary child stopped")
	stopOrdinary()
	if err := awaitRun(t, runDone); err != nil {
		t.Fatal(err)
	}
	<-ordinaryDone
	events := reg.snapshot()
	if stopped, read := indexOf(events, "ordinary child stopped"), indexOf(events, "source exclusive: true"); read < stopped {
		t.Fatalf("events = %v; want the large run's read only after the child was stopped", events)
	}
	drain := logLines(logs, "fork profile: large run waits for children to return")
	if len(drain) != 1 {
		t.Fatalf("drain lines %d; want one", len(drain))
	}
	if fields := drain[0].ContextMap(); fields["doc_id"] != "docling_outline" || fields["children"] != int64(1) || !reflect.DeepEqual(fields["kinds"], []any{"plan"}) {
		t.Fatalf("drain line fields %v", fields)
	}
}

// E2 ordinary wait + stop / lost run lease: an ordinary run blocked at its
// plan's shared take returns the context error on a stop, and a lost lease
// (never context.Canceled) when its run lease lapsed.
func TestAnOrdinaryRunBlockedAtSharedEndsWithItsContext(t *testing.T) {
	for name, cause := range map[string]error{"stop": context.Canceled, "lost run lease": errLeaseLost} {
		t.Run(name, func(t *testing.T) {
			logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
			lock := NewChildExclusion()
			reg := newMemLocks()
			runner, sidecar := exclusionRunner(t, lock, reg, &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)})
			sidecar.real = entrySidecar(lock, reg, visioncanonical.Command{Executable: "/nonexistent/sidecar"}, "http://qdrant.invalid")
			sidecar.realPlan = true
			_, releaseExclusive, err := lock.Exclusive(context.Background(), "large")
			if err != nil {
				t.Fatal(err)
			}
			defer releaseExclusive()
			ctx, cancel := context.WithCancelCause(context.Background())
			done := runAsync(runner, ctx)
			awaitLogs(t, logs, waitLine, 1)
			if !stillWaiting(doneOf(done)) {
				t.Fatal("the ordinary run passed the exclusive")
			}
			cancel(cause)
			err = awaitRun(t, done)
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

// E2 large wait + stop / lost gate lease: a large run blocked at exclusive
// returns the context error on a stop; a gate lease lost during the wait is a
// lost lease through leaseError, never a user stop.
func TestALargeRunBlockedAtExclusiveEndsWithItsContext(t *testing.T) {
	lowerLargeSource(t)
	for _, name := range []string{"stop", "lost gate lease"} {
		t.Run(name, func(t *testing.T) {
			logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
			lock := NewChildExclusion()
			reg := newMemLocks()
			releaseShared, err := lock.Shared(context.Background(), "plan", "ordinary")
			if err != nil {
				t.Fatal(err)
			}
			defer releaseShared()
			runner, _ := exclusionRunner(t, lock, reg, &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)})
			renew := &atomic.Bool{}
			renew.Store(true)
			if name == "lost gate lease" {
				runner.LockTTL, runner.LockRenewEvery = 60*time.Millisecond, 20*time.Millisecond
				runner.LargeSourceLock = func(key string, wait time.Duration) Lock {
					return lapsingLock{Lock: reg.lock(key, wait), renew: renew}
				}
			}
			parent, cancel := context.WithCancel(context.Background())
			defer cancel()
			done := runAsync(runner, parent)
			awaitLogs(t, logs, drainLine, 1)
			if !stillWaiting(doneOf(done)) || hasEvent(reg.snapshot(), "source exclusive: true") {
				t.Fatal("the large run passed a shared holder")
			}
			if name == "stop" {
				cancel()
				if err := awaitRun(t, done); !errors.Is(err, context.Canceled) || LeaseLost(parent, err) {
					t.Fatalf("err = %v; want the context error", err)
				}
			} else {
				renew.Store(false)
				if err := awaitRun(t, done); !LeaseLost(parent, err) || errors.Is(err, context.Canceled) {
					t.Fatalf("err = %v; want a lost lease without context.Canceled", err)
				}
			}
			if _, exclusive, pending := lock.state(); exclusive || pending != 0 {
				t.Fatalf("exclusive %v, pending %d after the wait ended; want nothing", exclusive, pending)
			}
			if events := reg.snapshot(); events[len(events)-1] != "release "+LargeSourceLease {
				t.Fatalf("events = %v; want the gate released", events)
			}
		})
	}
}

// E2 backfill, large document: with the gate free the backfill's plan runs
// under shared only, never exclusive (the accepted exception); with the gate
// held it is ErrLargeSourceBusy before any plan
// (TestBackfillLeavesTheMarkerWhileTheGateIsHeld).
func TestBackfillPlansALargeSourceUnderSharedOnly(t *testing.T) {
	lowerLargeSource(t)
	reg := newMemLocks()
	backfill, _ := gateBackfill(t, reg)
	command, seen := blockingChild(t)
	lock := NewChildExclusion()
	backfill.Planner = entrySidecar(lock, reg, command, "http://qdrant.invalid")
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	done := make(chan error, 1)
	go func() { _, _, err := backfill.Queue(ctx, "doc-1"); done <- err }()
	if !started(seen) {
		t.Fatal("the plan child never started")
	}
	if shared, exclusive, pending := lock.state(); shared != 1 || exclusive || pending != 0 {
		t.Fatalf("holders %d, exclusive %v, pending %d during the backfill's plan; want 1, false, 0", shared, exclusive, pending)
	}
	if events := reg.snapshot(); !reflect.DeepEqual(events, []string{"acquire " + LargeSourceLease, "source"}) {
		t.Fatalf("events = %v; want the gate and the read", events)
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
	if shared, _, _ := lock.state(); shared != 0 {
		t.Fatalf("holders %d after Queue; want 0", shared)
	}
}

// E2 backfill, small document: its plan is blocked behind a large run; an
// ingestor stop ends the wait and ResolveMarker leaves the marker uncounted.
func TestBackfillOfASmallSourceBlockedBehindALargeRunLeavesTheMarkerOnStop(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	reg := newMemLocks()
	backfill, planner := gateBackfill(t, reg)
	lock := NewChildExclusion()
	backfill.Planner = entrySidecar(lock, reg, visioncanonical.Command{Executable: "/nonexistent/sidecar"}, "http://qdrant.invalid")
	_, releaseExclusive, err := lock.Exclusive(context.Background(), "large")
	if err != nil {
		t.Fatal(err)
	}
	defer releaseExclusive()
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
	awaitLogs(t, logs, waitLine, 1)
	select {
	case o := <-done:
		t.Fatalf("ResolveMarker returned %q, %v under the large run", o.got, o.err)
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
}

// E2 VG wait + stop / lost lease: a build blocked at shared ends as shutdown
// on a stop and as lease_lost on a lost build lease, never failed, with no
// wipe.
func TestVisualGraphBlockedAtSharedIsShutdownOrLeaseLost(t *testing.T) {
	for name, cause := range map[string]error{"stop": nil, "lost lease": errLeaseLost} {
		t.Run(name, func(t *testing.T) {
			logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
			e := newVGEnv(t)
			lock := NewChildExclusion()
			e.sidecar.Exclusion = lock
			_, releaseExclusive, err := lock.Exclusive(context.Background(), "large")
			if err != nil {
				t.Fatal(err)
			}
			defer releaseExclusive()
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
			awaitLogs(t, logs, waitLine, 1)
			select {
			case o := <-done:
				t.Fatalf("the build ran under the exclusive: %v", o.run.Outcome)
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
}

// E2 look-ahead blocked, then preempted: a look-ahead call blocked at shared
// that a run's entry preempts returns preempted (rerun as the head); its slot
// and grant are released.
func TestALookaheadBlockedAtSharedReturnsPreempted(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	lock := NewChildExclusion()
	_, releaseExclusive, err := lock.Exclusive(context.Background(), "large")
	if err != nil {
		t.Fatal(err)
	}
	defer releaseExclusive()
	sidecar, runner, reg, _ := preemptRun(t)
	real := entrySidecar(lock, newMemLocks(), visioncanonical.Command{Executable: "/nonexistent/sidecar"}, "http://qdrant.invalid")
	// preemptRun's index hook, with the look-ahead's arrival at shared
	// confirmed before the entry preempts it.
	leave := func() {}
	sidecar.index = func(ctx context.Context, i int) error {
		if i != 0 {
			return nil
		}
		if err := sidecar.await(ctx, "canonical 1"); err != nil {
			return err
		}
		awaitLogs(t, logs, waitLine, 1)
		leave = runner.Children.enter()
		return sidecar.await(ctx, "canonical 1 done")
	}
	var attempts atomic.Int32
	sidecar.canonical = func(ctx context.Context, i int) error {
		if i == 1 && attempts.Add(1) == 1 {
			// The look-ahead call: the real entry's shared take, blocked
			// behind the exclusive until the entry preempts it.
			_, err := real.Canonical(ctx, []byte(`{}`), visioncanonical.Expected{}, "")
			return err
		}
		return nil
	}
	out, err := runner.Run(context.Background(), testInput(), nil)
	if err != nil {
		t.Fatal(err)
	}
	if want := sequentialOutput(t, 2); !reflect.DeepEqual(out, want) {
		t.Fatalf("output %+v; want the sequential run's %+v", out, want)
	}
	if n := canonicalStarts(sidecar, 1); n != 2 || len(sidecar.timedOut) > 0 {
		t.Fatalf("range 1 started %d times, timed out %v; want the look-ahead and one rerun", n, sidecar.timedOut)
	}
	if held := lookaheadHeld(reg); len(held) > 0 {
		t.Fatalf("slots still held: %v", held)
	}
	if runs, calls := budgetState(runner.Children); runs != 1 || calls != 0 {
		t.Fatalf("budget runs %d, calls %d with the other run in; want 1, 0", runs, calls)
	}
	leave()
	if got := lookaheadSummary(t, logs)["preempted"]; got != int64(1) {
		t.Fatalf("preempted logged %v; want 1", got)
	}
	if shared, _, _ := lock.state(); shared != 0 {
		t.Fatalf("holders %d after the run; want 0", shared)
	}
}

// E2 run stopped while its look-ahead is blocked: the wait is on the
// pool-derived context, so the stop ends it, ahead.stop() returns and the
// slot is released.
func TestARunStoppedWhileItsLookaheadIsBlockedReturns(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	lock := NewChildExclusion()
	_, releaseExclusive, err := lock.Exclusive(context.Background(), "large")
	if err != nil {
		t.Fatal(err)
	}
	defer releaseExclusive()
	reg := newMemLocks()
	sidecar := newPipe(t, 2, 2)
	runner := pipeRunner(sidecar, pipeStore(), reg.lock, 2, 1)
	real := entrySidecar(lock, newMemLocks(), visioncanonical.Command{Executable: "/nonexistent/sidecar"}, "http://qdrant.invalid")
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	sidecar.canonical = func(ctx context.Context, i int) error {
		if i == 1 {
			_, err := real.Canonical(ctx, []byte(`{}`), visioncanonical.Expected{}, "")
			return err
		}
		return nil
	}
	sidecar.index = func(ctx context.Context, i int) error {
		if err := sidecar.await(ctx, "canonical 1"); err != nil {
			return err
		}
		<-ctx.Done()
		return ctx.Err()
	}
	done := runAsync(runner, ctx)
	// Confirmed on the test goroutine: t.Fatalf in awaitLogs must not run on Run's goroutine.
	awaitLogs(t, logs, waitLine, 1)
	cancel()
	err = awaitRun(t, done)
	if !errors.Is(err, context.Canceled) || len(sidecar.timedOut) > 0 {
		t.Fatalf("err = %v, timed out %v; want the stop", err, sidecar.timedOut)
	}
	if held := lookaheadHeld(reg); len(held) > 0 {
		t.Fatalf("slots still held: %v", held)
	}
	if runs, calls := budgetState(runner.Children); runs != 0 || calls != 0 {
		t.Fatalf("budget runs %d, calls %d after the run; want 0, 0", runs, calls)
	}
	if shared, _, _ := lock.state(); shared != 0 {
		t.Fatalf("holders %d after the run; want 0", shared)
	}
}

// E2 two large runs: the second waits at the gate, not at the exclusion,
// which sees one owner at a time.
func TestTwoLargeRunsSerializeAtTheGate(t *testing.T) {
	lowerLargeSource(t)
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	lock := NewChildExclusion()
	reg := newMemLocks()
	first, firstSidecar := exclusionRunner(t, lock, reg, &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)})
	firstSidecar.planHold, firstSidecar.planStarted = make(chan struct{}), make(chan struct{})
	second, _ := exclusionRunner(t, lock, reg, &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)})
	firstDone := runAsync(first, context.Background())
	select {
	case <-firstSidecar.planStarted:
	case <-time.After(exclusionWait):
		t.Fatal("the first run never reached its plan")
	}
	secondDone := runAsync(second, context.Background())
	// holdLargeSource logs the line for both runs; the second's is its arrival.
	awaitLogs(t, logs, "fork profile: large source waits for the large-source gate", 2)
	if !stillWaiting(doneOf(secondDone)) {
		t.Fatal("the second large run ran beside the first")
	}
	if shared, exclusive, pending := lock.state(); shared != 0 || !exclusive || pending != 0 {
		t.Fatalf("holders %d, exclusive %v, pending %d; want the first's exclusive alone, the second at the gate", shared, exclusive, pending)
	}
	close(firstSidecar.planHold)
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
		case "exclusive at gate acquire: true", "exclusive at gate release: true", "source exclusive: false":
			t.Fatalf("events = %v; want each run's exclusive inside its own gate hold", events)
		}
	}
	if len(acquires) != 2 || len(releases) != 2 || acquires[1] < releases[0] {
		t.Fatalf("events = %v; want the second gate after the first's release", events)
	}
}

// E4 astra r1: a build lease already lost when the uncontended shared take
// succeeds still releases the holder (the outcome is lease_lost, from the
// call), so no later large run waits on a leaked holder.
func TestVisualGraphReleasesSharedWhenTheLeaseIsAlreadyLost(t *testing.T) {
	e := newVGEnv(t)
	lock := NewChildExclusion()
	e.sidecar.Exclusion = lock
	ctx, cancel := context.WithCancelCause(context.Background())
	cancel(errLeaseLost)
	run, err := e.run(ctx, acquireStep(), resultStep("ok", "", false))
	wantOutcome(t, run, VisualGraphLeaseLost)
	if !LeaseLost(ctx, err) || run.Mutated || run.Wiped {
		t.Fatalf("err %v, run %+v", err, run)
	}
	if shared, _, _ := lock.state(); shared != 0 {
		t.Fatalf("holders %d after the call; want 0 (leaked holder)", shared)
	}
}
