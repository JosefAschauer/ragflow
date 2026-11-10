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

// mapsCaller answers symbol_maps frames: busy for the first `busy` calls, then
// a maps answer naming the call count.
type mapsCaller struct {
	calls atomic.Int64
	busy  int64
	err   error
}

func (m *mapsCaller) Call(_ context.Context, request []byte) ([]byte, error) {
	n := m.calls.Add(1)
	if n <= m.busy {
		return nil, worker.ErrBusy
	}
	if m.err != nil {
		return nil, m.err
	}
	return okAnswer("maps", `{"maps":[],"available":["tcm"],"known_domains":["tcm"]}`)(decodeRequest(request))
}

func decodeRequest(request []byte) map[string]any {
	var out map[string]any
	_ = json.Unmarshal(request, &out)
	return out
}

// J18b (§3.3a): the same generation answers from the cache without a probe
// call; a new generation (a worker restarted) fetches again.
func TestSymbolMapsCacheFollowsTheGeneration(t *testing.T) {
	caller := &mapsCaller{}
	var gen atomic.Uint64
	gen.Store(1)
	cache := &SymbolMapsCache{Probe: &Probe{Pool: caller}, Generation: gen.Load}
	for i := 0; i < 3; i++ {
		if maps, err := cache.Get(context.Background()); err != nil || maps.Available[0] != "tcm" {
			t.Fatalf("get %d: %#v %v", i, maps, err)
		}
	}
	if n := caller.calls.Load(); n != 1 {
		t.Fatalf("same generation: %d probe calls, want 1", n)
	}
	gen.Store(2)
	if _, err := cache.Get(context.Background()); err != nil || caller.calls.Load() != 2 {
		t.Fatalf("new generation: %v, %d calls", err, caller.calls.Load())
	}
	if _, err := cache.Get(context.Background()); err != nil || caller.calls.Load() != 2 {
		t.Fatalf("cached again: %v, %d calls", err, caller.calls.Load())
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
	cache := &SymbolMapsCache{Probe: &Probe{Pool: caller}, Generation: func() uint64 { return 1 }, Sleep: sleep}
	if _, err := cache.Get(context.Background()); err != nil {
		t.Fatalf("busy twice then an answer: %v", err)
	}
	if len(waits) != 2 || waits[0] != time.Second || waits[1] != 2*time.Second {
		t.Fatalf("waits %v", waits)
	}
	// Busy until the deadline: the busy failure, after the deadline only.
	caller = &mapsCaller{busy: 1 << 30}
	ctx, cancel := context.WithCancel(context.Background())
	count := 0
	cache = &SymbolMapsCache{Probe: &Probe{Pool: caller}, Generation: func() uint64 { return 1 },
		Sleep: func(ctx context.Context, d time.Duration) error {
			if count++; count == 3 {
				cancel()
			}
			return ctx.Err()
		}}
	_, err := cache.Get(ctx)
	var routeErr *Error
	if !errors.As(err, &routeErr) || routeErr.Lab != FailBusy || count != 3 {
		t.Fatalf("busy until the deadline: %v after %d waits", err, count)
	}
	// Not started: answered at once, no wait.
	caller = &mapsCaller{err: worker.ErrNotStarted}
	cache = &SymbolMapsCache{Probe: &Probe{Pool: caller}, Generation: func() uint64 { return 0 },
		Sleep: func(_ context.Context, d time.Duration) error {
			waits = append(waits, d)
			return errors.New("a not-started pool was waited on")
		}}
	waits = nil
	if _, err := cache.Get(context.Background()); !errors.As(err, &routeErr) || routeErr.Lab != FailStart || len(waits) != 0 {
		t.Fatalf("not started: %v, waits %v", err, waits)
	}
}
