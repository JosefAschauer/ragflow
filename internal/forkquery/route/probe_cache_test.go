package route

import (
	"context"
	"encoding/json"
	"errors"
	"sync/atomic"
	"testing"
	"time"

	"ragflow/internal/forkquery/worker"
)

// mapsCaller answers symbol_maps frames as a pool reporting generations: busy
// for the first `busy` calls, then a maps answer tagged with tag(call number) (default:
// the pool's current generation). during runs inside each call before it
// answers (a worker starting or restarting meanwhile).
type mapsCaller struct {
	calls  atomic.Int64
	busy   int64
	err    error
	gen    atomic.Uint64
	tag    func(call int64) uint64
	during func()
}

func (m *mapsCaller) Call(ctx context.Context, request []byte) ([]byte, error) {
	answer, _, err := m.CallGeneration(ctx, request)
	return answer, err
}

func (m *mapsCaller) CallGeneration(_ context.Context, request []byte) ([]byte, uint64, error) {
	n := m.calls.Add(1)
	if m.during != nil {
		m.during()
	}
	if n <= m.busy {
		return nil, 0, worker.ErrBusy
	}
	if m.err != nil {
		return nil, 0, m.err
	}
	var decoded map[string]any
	_ = json.Unmarshal(request, &decoded)
	answer, err := okAnswer("maps", `{"maps":[],"available":["tcm"],"available_error":null,"known_domains":["tcm"],"listing_errors":[]}`)(decoded)
	tag := m.gen.Load()
	if m.tag != nil {
		tag = m.tag(n)
	}
	return answer, tag, err
}

func mapsCache(m *mapsCaller) *SymbolMapsCache {
	return &SymbolMapsCache{Probe: &Probe{Pool: m}, Generation: m.gen.Load}
}

// J18b (§3.3a): the same generation answers from the cache without a probe
// call; a new generation (a worker restarted) fetches again.
func TestSymbolMapsCacheFollowsTheGeneration(t *testing.T) {
	caller := &mapsCaller{}
	caller.gen.Store(1)
	cache := mapsCache(caller)
	for i := 0; i < 3; i++ {
		if maps, err := cache.Get(context.Background()); err != nil || maps.Available[0] != "tcm" {
			t.Fatalf("get %d: %#v %v", i, maps, err)
		}
	}
	if n := caller.calls.Load(); n != 1 {
		t.Fatalf("same generation: %d probe calls, want 1", n)
	}
	caller.gen.Store(2)
	if _, err := cache.Get(context.Background()); err != nil || caller.calls.Load() != 2 {
		t.Fatalf("new generation: %v, %d calls", err, caller.calls.Load())
	}
	if _, err := cache.Get(context.Background()); err != nil || caller.calls.Load() != 2 {
		t.Fatalf("cached again: %v, %d calls", err, caller.calls.Load())
	}
}

// Review r1 (astra #1, sol #2): the answer is tagged with the generation of
// the worker that gave it, never the generation read before the call.
func TestSymbolMapsCacheTagsTheAnsweringWorker(t *testing.T) {
	// Cold start: the fetch begins at generation 0 and the first worker (1) answers.
	caller := &mapsCaller{}
	caller.during = func() { caller.gen.CompareAndSwap(0, 1) }
	cache := mapsCache(caller)
	for i := 0; i < 2; i++ {
		if _, err := cache.Get(context.Background()); err != nil {
			t.Fatal(err)
		}
	}
	if n := caller.calls.Load(); n != 1 {
		t.Fatalf("cold start: %d probe calls, want 1 (the first worker's answer is cached)", n)
	}
	// A restart during the fetch, the new worker (2) answering: cached as 2.
	caller = &mapsCaller{}
	caller.gen.Store(1)
	caller.during = func() { caller.gen.CompareAndSwap(1, 2) }
	cache = mapsCache(caller)
	for i := 0; i < 2; i++ {
		if _, err := cache.Get(context.Background()); err != nil {
			t.Fatal(err)
		}
	}
	if n := caller.calls.Load(); n != 1 {
		t.Fatalf("restart, new worker answered: %d probe calls, want 1", n)
	}
	// A restart during the fetch, the old worker (1) having answered: not served for 2.
	caller = &mapsCaller{tag: func(int64) uint64 { return 1 }}
	caller.gen.Store(1)
	caller.during = func() { caller.gen.CompareAndSwap(1, 2) }
	cache = mapsCache(caller)
	if _, err := cache.Get(context.Background()); err != nil {
		t.Fatal(err)
	}
	caller.tag = nil
	if _, err := cache.Get(context.Background()); err != nil || caller.calls.Load() != 2 {
		t.Fatalf("restart, old worker answered: %v, %d calls, want a refetch", err, caller.calls.Load())
	}
}

// J18 / R-j (§3.3a): a busy pool is retried with backoff 1 s, 2 s, 4 s until
// an answer; until the deadline it answers the busy failure; any other
// failure is answered at once.
func TestSymbolMapsCacheRetriesBusy(t *testing.T) {
	var waits []time.Duration
	sleep := func(ctx context.Context, d time.Duration) error {
		waits = append(waits, d)
		return ctx.Err()
	}
	caller := &mapsCaller{busy: 2}
	caller.gen.Store(1)
	cache := mapsCache(caller)
	cache.Sleep = sleep
	if _, err := cache.Get(context.Background()); err != nil {
		t.Fatalf("busy twice then an answer: %v", err)
	}
	if len(waits) != 2 || waits[0] != time.Second || waits[1] != 2*time.Second {
		t.Fatalf("waits %v", waits)
	}
	// Busy until the deadline: the busy failure, after the deadline only.
	caller = &mapsCaller{busy: 1 << 30}
	caller.gen.Store(1)
	ctx, cancel := context.WithCancel(context.Background())
	count := 0
	cache = mapsCache(caller)
	cache.Sleep = func(ctx context.Context, d time.Duration) error {
		if count++; count == 3 {
			cancel()
		}
		return ctx.Err()
	}
	_, err := cache.Get(ctx)
	var routeErr *Error
	if !errors.As(err, &routeErr) || routeErr.Lab != FailBusy || count != 3 {
		t.Fatalf("busy until the deadline: %v after %d waits", err, count)
	}
	// Not started: answered at once, no wait.
	caller = &mapsCaller{err: worker.ErrNotStarted}
	cache = mapsCache(caller)
	waits = nil
	cache.Sleep = func(_ context.Context, d time.Duration) error {
		waits = append(waits, d)
		return errors.New("a not-started pool was waited on")
	}
	if _, err := cache.Get(context.Background()); !errors.As(err, &routeErr) || routeErr.Lab != FailStart || len(waits) != 0 {
		t.Fatalf("not started: %v, waits %v", err, waits)
	}
}

// Review r1 (astra #2, sol #3): a caller retrying a busy pool serves the
// cache another caller filled meanwhile, without another probe call.
func TestSymbolMapsCacheRetryServesACacheFilledMeanwhile(t *testing.T) {
	caller := &mapsCaller{busy: 1}
	caller.gen.Store(1)
	cache := mapsCache(caller)
	waited := 0
	cache.Sleep = func(ctx context.Context, d time.Duration) error {
		waited++
		if waited == 1 {
			// Another caller misses too and fills the cache while this one waits.
			if _, err := cache.Get(ctx); err != nil {
				t.Errorf("the other caller: %v", err)
			}
		}
		return nil
	}
	if _, err := cache.Get(context.Background()); err != nil {
		t.Fatal(err)
	}
	if n := caller.calls.Load(); n != 2 || waited != 1 {
		t.Fatalf("%d probe calls (want 2: the busy one and the other caller's), %d waits", n, waited)
	}
}

// An older worker's answer arriving after a newer worker's was cached never
// replaces it (a fetch that began before a restart and ended after another
// caller cached the new worker's answer).
func TestSymbolMapsCacheKeepsTheNewerAnswer(t *testing.T) {
	caller := &mapsCaller{}
	caller.gen.Store(2)
	cache := mapsCache(caller)
	caller.tag = func(call int64) uint64 { return uint64(call) } // call 1: the old worker (1); call 2: the new (2)
	caller.during = func() {
		if caller.calls.Load() == 1 {
			if _, err := cache.Get(context.Background()); err != nil { // another caller caches the new worker's answer
				t.Errorf("the other caller: %v", err)
			}
		}
	}
	if _, err := cache.Get(context.Background()); err != nil {
		t.Fatal(err)
	}
	caller.during, caller.tag = nil, nil
	if _, err := cache.Get(context.Background()); err != nil || caller.calls.Load() != 2 {
		t.Fatalf("%v, %d calls: the old worker's late answer replaced the new one's", err, caller.calls.Load())
	}
}

// heldCaller answers symbol_maps for generation 1, or err, once release is
// closed; each call first sends its context to entered.
type heldCaller struct {
	calls   atomic.Int64
	err     error
	entered chan context.Context
	release chan struct{}
}

func (h *heldCaller) Call(ctx context.Context, request []byte) ([]byte, error) {
	answer, _, err := h.CallGeneration(ctx, request)
	return answer, err
}

func (h *heldCaller) CallGeneration(ctx context.Context, request []byte) ([]byte, uint64, error) {
	h.calls.Add(1)
	h.entered <- ctx
	select {
	case <-h.release:
	case <-ctx.Done():
		return nil, 0, worker.ErrStopped
	}
	if h.err != nil {
		return nil, 0, h.err
	}
	var decoded map[string]any
	_ = json.Unmarshal(request, &decoded)
	answer, err := okAnswer("maps", `{"maps":[],"available":["tcm"],"available_error":null,"known_domains":["tcm"],"listing_errors":[]}`)(decoded)
	return answer, 1, err
}

// inFlight is the running refresh's done channel, nil when none runs.
func (c *SymbolMapsCache) inFlight() chan struct{} {
	c.mu.Lock()
	defer c.mu.Unlock()
	return c.refreshing
}

func waitClosed(t *testing.T, done chan struct{}, what string) {
	t.Helper()
	select {
	case <-done:
	case <-time.After(10 * time.Second):
		t.Fatalf("%s did not end", what)
	}
}

func receiveCtx(t *testing.T, entered chan context.Context) context.Context {
	t.Helper()
	select {
	case ctx := <-entered:
		return ctx
	case <-time.After(10 * time.Second):
		t.Fatal("the refresh made no probe call")
		return nil
	}
}

// RC-233 G6c: RefreshAsync's probe call runs on Lifetime, bounded by
// RefreshBudget; a second call while one is in flight is a no-op; the
// refresh fills the cache. Ending Lifetime ends a refresh.
func TestSymbolMapsCacheRefreshAsync(t *testing.T) {
	caller := &heldCaller{entered: make(chan context.Context, 4), release: make(chan struct{})}
	lifetime, stop := context.WithCancel(context.Background())
	defer stop()
	cache := &SymbolMapsCache{Probe: &Probe{Pool: caller}, Generation: func() uint64 { return 1 }, Lifetime: lifetime,
		RefreshBudget: time.Hour}
	cache.RefreshAsync()
	first := cache.inFlight()
	if first == nil {
		t.Fatal("no refresh in flight")
	}
	probeCtx := receiveCtx(t, caller.entered)
	cache.RefreshAsync()
	if again := cache.inFlight(); again != first {
		t.Fatal("a second refresh replaced the one in flight")
	}
	if until, ok := probeCtx.Deadline(); !ok || time.Until(until) > time.Hour || time.Until(until) < 59*time.Minute {
		t.Fatalf("the refresh's deadline %v (set %v), want RefreshBudget", until, ok)
	}
	close(caller.release)
	waitClosed(t, first, "the refresh")
	if cache.Cached() == nil || caller.calls.Load() != 1 || cache.inFlight() != nil {
		t.Fatalf("after the refresh: cached %v, %d probe calls (want 1), in flight %v", cache.Cached(),
			caller.calls.Load(), cache.inFlight())
	}
	if probeCtx.Err() == nil {
		t.Fatal("the refresh's context outlived the refresh")
	}

	// Ending Lifetime ends a refresh held in its probe call.
	caller = &heldCaller{entered: make(chan context.Context, 4), release: make(chan struct{})}
	lifetime, stop = context.WithCancel(context.Background())
	defer stop()
	cache = &SymbolMapsCache{Probe: &Probe{Pool: caller}, Generation: func() uint64 { return 1 }, Lifetime: lifetime,
		RefreshBudget: time.Hour}
	cache.RefreshAsync()
	done := cache.inFlight()
	probeCtx = receiveCtx(t, caller.entered)
	stop()
	if probeCtx.Err() == nil {
		t.Fatal("ending Lifetime left the refresh's probe call running")
	}
	waitClosed(t, done, "the refresh after Lifetime ended")
	if cache.Cached() != nil {
		t.Fatal("a stopped refresh filled the cache")
	}

	// RefreshBudget 0 starts none.
	cache = &SymbolMapsCache{Probe: &Probe{Pool: caller}, Generation: func() uint64 { return 1 }}
	cache.RefreshAsync()
	if cache.inFlight() != nil {
		t.Fatal("RefreshBudget 0 started a refresh")
	}
}

// RC-233 G6d: a failed refresh clears the in-flight mark, so the next call
// starts a new refresh.
func TestSymbolMapsCacheRefreshAfterFailure(t *testing.T) {
	// Each phase holds its probe call until the in-flight mark is read, so a
	// fast refresh cannot clear the mark first.
	caller := &heldCaller{err: worker.ErrNotStarted, entered: make(chan context.Context, 4),
		release: make(chan struct{})}
	cache := &SymbolMapsCache{Probe: &Probe{Pool: caller}, Generation: func() uint64 { return 1 }, RefreshBudget: time.Hour}
	cache.RefreshAsync()
	first := cache.inFlight()
	if first == nil {
		t.Fatal("no refresh in flight")
	}
	receiveCtx(t, caller.entered)
	close(caller.release)
	waitClosed(t, first, "the failed refresh")
	if cache.Cached() != nil || cache.inFlight() != nil {
		t.Fatalf("after a failed refresh: cached %v, in flight %v", cache.Cached(), cache.inFlight())
	}
	// The first refresh has ended (first is closed), so no goroutine reads
	// these fields now.
	caller.err, caller.release = nil, make(chan struct{})
	cache.RefreshAsync()
	second := cache.inFlight()
	if second == nil {
		t.Fatal("the miss after a failed refresh started none")
	}
	receiveCtx(t, caller.entered)
	close(caller.release)
	waitClosed(t, second, "the second refresh")
	if cache.Cached() == nil || caller.calls.Load() != 2 {
		t.Fatalf("second refresh: cached %v, %d probe calls (want 2)", cache.Cached(), caller.calls.Load())
	}
}

// ---------------------------------------------------------------- RC-237 (c): Await

// awaitAsync runs Await in a goroutine; its result arrives on the channel.
type awaitResult struct {
	maps *SymbolMaps
	err  error
}

func awaitAsync(ctx context.Context, cache *SymbolMapsCache) chan awaitResult {
	out := make(chan awaitResult, 1)
	go func() {
		maps, err := cache.Await(ctx)
		out <- awaitResult{maps, err}
	}()
	return out
}

func receiveAwait(t *testing.T, out chan awaitResult) awaitResult {
	t.Helper()
	select {
	case r := <-out:
		return r
	case <-time.After(10 * time.Second):
		t.Fatal("Await did not answer")
		return awaitResult{}
	}
}

func waitCached(t *testing.T, cache *SymbolMapsCache) {
	t.Helper()
	deadline := time.Now().Add(10 * time.Second)
	for cache.Cached() == nil {
		if time.Now().After(deadline) {
			t.Fatal("the cache was not filled")
		}
		time.Sleep(time.Millisecond)
	}
}

func heldCache(caller *heldCaller) *SymbolMapsCache {
	return &SymbolMapsCache{Probe: &Probe{Pool: caller}, Generation: func() uint64 { return 1 }, RefreshBudget: time.Hour}
}

// P1, P2: a hit makes no probe call and starts no refresh; a miss waits for
// the refresh, which fills the cache.
func TestSymbolMapsCacheAwaitHitAndMiss(t *testing.T) {
	caller := &mapsCaller{}
	caller.gen.Store(1)
	cache := mapsCache(caller)
	cache.RefreshBudget = time.Hour
	maps, err := cache.Await(context.Background())
	if err != nil || maps == nil || caller.calls.Load() != 1 || cache.Cached() == nil {
		t.Fatalf("miss: %v %v, %d probe calls", maps, err, caller.calls.Load())
	}
	maps, err = cache.Await(context.Background())
	if err != nil || maps == nil || caller.calls.Load() != 1 || cache.inFlight() != nil {
		t.Fatalf("hit: %v %v, %d probe calls, in flight %v", maps, err, caller.calls.Load(), cache.inFlight())
	}
}

// P3: the caller's end never ends the probe call; the call then fills the
// cache.
func TestSymbolMapsCacheAwaitCallerEndKeepsTheCall(t *testing.T) {
	caller := &heldCaller{entered: make(chan context.Context, 4), release: make(chan struct{})}
	cache := heldCache(caller)
	ctx, cancel := context.WithCancel(context.Background())
	out := awaitAsync(ctx, cache)
	probeCtx := receiveCtx(t, caller.entered)
	cancel()
	if r := receiveAwait(t, out); r.maps != nil || !errors.Is(r.err, context.Canceled) {
		t.Fatalf("Await after its caller ended: %v %v", r.maps, r.err)
	}
	if probeCtx.Err() != nil {
		t.Fatal("the caller's end ended the probe call")
	}
	close(caller.release)
	waitCached(t, cache)
}

// P4: the caller's deadline bounds the wait only; the fetch fills the cache
// after it.
func TestSymbolMapsCacheAwaitDeadlineBoundsTheWait(t *testing.T) {
	caller := &heldCaller{entered: make(chan context.Context, 4), release: make(chan struct{})}
	cache := heldCache(caller)
	ctx, cancel := context.WithTimeout(context.Background(), 50*time.Millisecond)
	defer cancel()
	out := awaitAsync(ctx, cache)
	probeCtx := receiveCtx(t, caller.entered)
	if r := receiveAwait(t, out); r.maps != nil || !errors.Is(r.err, context.DeadlineExceeded) {
		t.Fatalf("Await past its deadline: %v %v", r.maps, r.err)
	}
	if until, ok := probeCtx.Deadline(); !ok || time.Until(until) < 59*time.Minute || probeCtx.Err() != nil {
		t.Fatalf("the probe call's deadline %v (set %v, err %v), want RefreshBudget", until, ok, probeCtx.Err())
	}
	close(caller.release)
	waitCached(t, cache)
}

// P5: a failed refresh answers ErrMapsNotReady at once; the next Await starts
// a new refresh.
func TestSymbolMapsCacheAwaitFailedRefresh(t *testing.T) {
	caller := &mapsCaller{err: worker.ErrNotStarted}
	caller.gen.Store(1)
	cache := mapsCache(caller)
	cache.RefreshBudget = time.Hour
	for i := 1; i <= 2; i++ {
		if maps, err := cache.Await(context.Background()); maps != nil || !errors.Is(err, ErrMapsNotReady) ||
			caller.calls.Load() != int64(i) {
			t.Fatalf("Await %d: %v %v, %d probe calls", i, maps, err, caller.calls.Load())
		}
	}
}

// joinWhileHeld runs one Await to its end while the flight's probe call is
// held (the cache cannot fill meanwhile, so it cannot take the hit path): it
// must time out waiting, having started no probe call of its own.
func joinWhileHeld(t *testing.T, cache *SymbolMapsCache, caller *heldCaller, flight chan struct{}) {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), 50*time.Millisecond)
	defer cancel()
	if maps, err := cache.Await(ctx); maps != nil || !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("a joining Await while the flight is held: %v %v", maps, err)
	}
	select {
	case <-caller.entered:
		t.Fatal("a joining Await started its own probe call")
	default:
	}
	if n := caller.calls.Load(); n != 1 || cache.inFlight() != flight {
		t.Fatalf("%d probe calls while the flight is held (want 1); same flight %v", n, cache.inFlight() == flight)
	}
}

// P6: a second waiting caller joins the first one's refresh.
func TestSymbolMapsCacheAwaitSingleFlight(t *testing.T) {
	caller := &heldCaller{entered: make(chan context.Context, 4), release: make(chan struct{})}
	cache := heldCache(caller)
	first := awaitAsync(context.Background(), cache)
	receiveCtx(t, caller.entered)
	joinWhileHeld(t, cache, caller, cache.inFlight())
	close(caller.release)
	if r := receiveAwait(t, first); r.maps == nil || r.err != nil || caller.calls.Load() != 1 {
		t.Fatalf("first caller: %v %v, %d probe calls (want 1)", r.maps, r.err, caller.calls.Load())
	}
}

// P6b: Await joins RefreshAsync's refresh (R2 and R3 share one flight).
func TestSymbolMapsCacheAwaitJoinsRefreshAsync(t *testing.T) {
	caller := &heldCaller{entered: make(chan context.Context, 4), release: make(chan struct{})}
	cache := heldCache(caller)
	cache.RefreshAsync()
	done := cache.inFlight()
	receiveCtx(t, caller.entered)
	joinWhileHeld(t, cache, caller, done)
	close(caller.release)
	waitClosed(t, done, "the refresh")
	if cache.Cached() == nil || caller.calls.Load() != 1 {
		t.Fatalf("after the shared refresh: cached %v, %d probe calls (want 1)", cache.Cached(), caller.calls.Load())
	}
}

// P7: RefreshBudget 0 answers ErrMapsNotReady at once without a probe call.
func TestSymbolMapsCacheAwaitZeroBudget(t *testing.T) {
	caller := &mapsCaller{}
	caller.gen.Store(1)
	if maps, err := mapsCache(caller).Await(context.Background()); maps != nil || !errors.Is(err, ErrMapsNotReady) ||
		caller.calls.Load() != 0 {
		t.Fatalf("zero budget: %v %v, %d probe calls", maps, err, caller.calls.Load())
	}
}

// P8: a refresh whose answer is no longer the current generation's answers
// ErrMapsNotReady, without a retry.
func TestSymbolMapsCacheAwaitStaleGeneration(t *testing.T) {
	caller := &mapsCaller{tag: func(int64) uint64 { return 1 }}
	caller.gen.Store(2)
	cache := mapsCache(caller)
	cache.RefreshBudget = time.Hour
	if maps, err := cache.Await(context.Background()); maps != nil || !errors.Is(err, ErrMapsNotReady) ||
		caller.calls.Load() != 1 {
		t.Fatalf("stale generation: %v %v, %d probe calls", maps, err, caller.calls.Load())
	}
}

// P9: when the caller ends while its refresh is still held, a cache filled
// meanwhile (the job gate's Get) is the answer.
func TestSymbolMapsCacheAwaitServesACacheFilledMeanwhile(t *testing.T) {
	release := make(chan struct{})
	entered := make(chan struct{})
	var first atomic.Bool
	caller := &mapsCaller{}
	caller.gen.Store(1)
	caller.during = func() {
		if first.CompareAndSwap(false, true) {
			close(entered)
			<-release
		}
	}
	defer close(release)
	cache := mapsCache(caller)
	cache.RefreshBudget = time.Hour
	ctx, cancel := context.WithCancel(context.Background())
	out := awaitAsync(ctx, cache)
	select {
	case <-entered:
	case <-time.After(10 * time.Second):
		t.Fatal("the refresh made no probe call")
	}
	if _, err := cache.Get(context.Background()); err != nil {
		t.Fatalf("the gate's Get: %v", err)
	}
	cancel()
	if r := receiveAwait(t, out); r.maps == nil || r.err != nil {
		t.Fatalf("Await after its caller ended with a filled cache: %v %v", r.maps, r.err)
	}
}
