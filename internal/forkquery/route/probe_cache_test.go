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
	answer, err := okAnswer("maps", `{"maps":[],"available":["tcm"],"known_domains":["tcm"]}`)(decoded)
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
