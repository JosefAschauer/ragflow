package route

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"reflect"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"ragflow/internal/forkquery/worker"
)

// R-10 wire: the compute golden's symbol_maps answers (healthy and with a
// failed listing) and the coverage_plan read_error answer, printed by the
// vendored functions (harness/gen_probe_goldens.py), decode as the probe's
// answers (decodeProbe's DisallowUnknownFields included).
func TestProbeDecodesTheListingGoldens(t *testing.T) {
	raw, err := os.ReadFile(probeComputeFile)
	if err != nil {
		t.Fatal(err)
	}
	var golden struct {
		SymbolMaps       json.RawMessage `json:"symbol_maps"`
		SymbolMapsFailed json.RawMessage `json:"symbol_maps_failed"`
		PlanFailed       struct {
			SymbolMap string          `json:"symbol_map"`
			Answer    json.RawMessage `json:"answer"`
		} `json:"plan_failed"`
	}
	if err := json.Unmarshal(raw, &golden); err != nil {
		t.Fatal(err)
	}
	p := &Probe{Pool: &fakeCaller{answer: okAnswer("maps", string(golden.SymbolMaps))}}
	healthy, err := p.SymbolMaps(context.Background())
	if err != nil || healthy.Failed() || healthy.ListingErrors == nil || len(healthy.ListingErrors) != 0 ||
		!reflect.DeepEqual(healthy.Available, []string{"alpha", "broken", "shared"}) {
		t.Fatalf("healthy %#v %v", healthy, err)
	}
	p = &Probe{Pool: &fakeCaller{answer: okAnswer("maps", string(golden.SymbolMapsFailed))}}
	failed, err := p.SymbolMaps(context.Background())
	if err != nil || !failed.Failed() || *failed.AvailableError != "FileNotFoundError(2, 'No such file or directory')" ||
		len(failed.Available) != 0 || len(failed.ListingErrors) != 1 ||
		!reflect.DeepEqual(failed.KnownDomains, []string{"alpha", "shared"}) {
		t.Fatalf("failed %#v %v", failed, err)
	}
	p = &Probe{Pool: &fakeCaller{answer: okAnswer("plan", string(golden.PlanFailed.Answer))}}
	plan, err := p.CoveragePlan(context.Background(), golden.PlanFailed.SymbolMap)
	if err != nil || plan.ReadError == nil || *plan.ReadError != *failed.AvailableError || plan.Unknown || plan.Probes != nil {
		t.Fatalf("plan %#v %v", plan, err)
	}
}

// The R-10 fields are part of the answer: a symbol_maps answer without
// listing_errors (an older worker) and a read_error plan carrying another
// shape are malformed.
func TestProbeRefusesIncompleteListingAnswers(t *testing.T) {
	for _, answer := range []string{
		`{"maps":[],"available":[],"known_domains":[]}`,
		`{"maps":[],"available":[],"available_error":null,"known_domains":[],"listing_errors":null}`,
	} {
		p := &Probe{Pool: &fakeCaller{answer: okAnswer("maps", answer)}}
		var routeErr *Error
		if _, err := p.SymbolMaps(context.Background()); !errors.As(err, &routeErr) || routeErr.Lab != FailResult {
			t.Errorf("%s: %v", answer, err)
		}
	}
	for _, answer := range []string{`{"read_error":"x","unknown":true}`, `{"read_error":"x","probes":[]}`,
		`{"read_error":"x","vocabulary_gaps":{}}`} {
		p := &Probe{Pool: &fakeCaller{answer: okAnswer("plan", answer)}}
		var routeErr *Error
		if _, err := p.CoveragePlan(context.Background(), "tcm"); !errors.As(err, &routeErr) || routeErr.Lab != FailResult {
			t.Errorf("%s: %v", answer, err)
		}
	}
}

// listingCaller answers symbol_maps with a failed listing until recovered, a
// clean one after; every call is counted and, while hold is set, waits for it
// to close. tag is the answering worker's generation (default gen).
type listingCaller struct {
	mu        sync.Mutex
	calls     atomic.Int64
	recovered bool
	err       error
	hold      chan struct{}
	gen       atomic.Uint64
	tag       func() uint64
}

func (l *listingCaller) Call(ctx context.Context, request []byte) ([]byte, error) {
	answer, _, err := l.CallGeneration(ctx, request)
	return answer, err
}

func (l *listingCaller) CallGeneration(ctx context.Context, request []byte) ([]byte, uint64, error) {
	l.calls.Add(1)
	l.mu.Lock()
	hold, recovered, failure, tag := l.hold, l.recovered, l.err, l.tag
	l.mu.Unlock()
	if hold != nil {
		select {
		case <-hold:
		case <-ctx.Done():
			return nil, 0, worker.ErrStopped
		}
	}
	if failure != nil {
		return nil, 0, failure
	}
	var decoded map[string]any
	_ = json.Unmarshal(request, &decoded)
	body := `{"maps":[],"available":[],"available_error":"PermissionError(13, 'Permission denied')",` +
		`"known_domains":["tcm"],"listing_errors":[]}`
	if recovered {
		body = `{"maps":[],"available":["tcm"],"available_error":null,"known_domains":["tcm"],"listing_errors":[]}`
	}
	answer, err := okAnswer("maps", body)(decoded)
	gen := l.gen.Load()
	if tag != nil {
		gen = tag()
	}
	return answer, gen, err
}

func (l *listingCaller) set(f func(*listingCaller)) {
	l.mu.Lock()
	defer l.mu.Unlock()
	f(l)
}

// failedCache is a cache holding a failed answer of generation 1 (one probe
// call made).
func failedCache(t *testing.T, caller *listingCaller) *SymbolMapsCache {
	t.Helper()
	caller.gen.Store(1)
	cache := &SymbolMapsCache{Probe: &Probe{Pool: caller}, Generation: caller.gen.Load, RefreshBudget: time.Hour}
	maps, err := cache.Get(context.Background())
	if err != nil || !maps.Failed() || caller.calls.Load() != 1 {
		t.Fatalf("setup: %#v %v, %d calls", maps, err, caller.calls.Load())
	}
	return cache
}

func waitRefreshEnd(t *testing.T, cache *SymbolMapsCache) {
	t.Helper()
	if done := cache.inFlight(); done != nil {
		waitClosed(t, done, "the refresh")
	}
}

// K1, K2: Cached serves a failed answer and its every read starts a refresh,
// one at a time; a clean refresh replaces it, and the clean answer starts
// none.
func TestSymbolMapsCacheFailedAnswerRefreshes(t *testing.T) {
	caller := &listingCaller{}
	cache := failedCache(t, caller)
	hold := make(chan struct{})
	caller.set(func(l *listingCaller) { l.hold, l.recovered = hold, true })
	for i := 0; i < 3; i++ {
		if maps := cache.Cached(); maps == nil || !maps.Failed() {
			t.Fatalf("read %d: %#v, want the failed answer", i, maps)
		}
	}
	if cache.inFlight() == nil {
		t.Fatal("a read of a failed answer started no refresh")
	}
	close(hold)
	waitRefreshEnd(t, cache)
	if n := caller.calls.Load(); n != 2 {
		t.Fatalf("%d probe calls, want 2 (the fill and one refresh)", n)
	}
	maps := cache.Cached()
	if maps == nil || maps.Failed() || !reflect.DeepEqual(maps.Available, []string{"tcm"}) {
		t.Fatalf("after the clean refresh: %#v", maps)
	}
	if cache.inFlight() != nil || caller.calls.Load() != 2 {
		t.Fatalf("a clean answer started a refresh (%d calls)", caller.calls.Load())
	}
}

// K3: Await on a failed answer joins a refresh and answers the fresh one
// (clean here, still failed in K3b); a refresh that fails, or a ctx that ends
// first, leaves the failed answer, never an error.
func TestSymbolMapsCacheAwaitFailedAnswer(t *testing.T) {
	caller := &listingCaller{}
	cache := failedCache(t, caller)
	caller.set(func(l *listingCaller) { l.recovered = true })
	maps, err := cache.Await(context.Background())
	if err != nil || maps == nil || maps.Failed() || caller.calls.Load() != 2 {
		t.Fatalf("recovered: %#v %v, %d calls", maps, err, caller.calls.Load())
	}

	caller = &listingCaller{}
	cache = failedCache(t, caller)
	maps, err = cache.Await(context.Background())
	if err != nil || maps == nil || !maps.Failed() || caller.calls.Load() != 2 {
		t.Fatalf("K3b still failing: %#v %v, %d calls", maps, err, caller.calls.Load())
	}

	caller = &listingCaller{}
	cache = failedCache(t, caller)
	caller.set(func(l *listingCaller) { l.err = worker.ErrNotStarted })
	maps, err = cache.Await(context.Background())
	if err != nil || maps == nil || !maps.Failed() || caller.calls.Load() != 2 {
		t.Fatalf("failed refresh: %#v %v, %d calls", maps, err, caller.calls.Load())
	}

	caller = &listingCaller{}
	cache = failedCache(t, caller)
	hold := make(chan struct{})
	defer close(hold)
	caller.set(func(l *listingCaller) { l.hold, l.recovered = hold, true })
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Millisecond)
	defer cancel()
	maps, err = cache.Await(ctx)
	if err != nil || maps == nil || !maps.Failed() {
		t.Fatalf("ctx ended first: %#v %v", maps, err)
	}
}

// K4: Get (the job gate) on a failed answer asks once, through a refresh,
// and answers the fresh answer; a refresh that fails leaves the failed one.
func TestSymbolMapsCacheGetFailedAnswer(t *testing.T) {
	caller := &listingCaller{}
	cache := failedCache(t, caller)
	caller.set(func(l *listingCaller) { l.recovered = true })
	maps, err := cache.Get(context.Background())
	if err != nil || maps.Failed() || caller.calls.Load() != 2 {
		t.Fatalf("recovered: %#v %v, %d calls", maps, err, caller.calls.Load())
	}
	if _, err := cache.Get(context.Background()); err != nil || caller.calls.Load() != 2 {
		t.Fatalf("the clean answer asked again: %v, %d calls", err, caller.calls.Load())
	}

	caller = &listingCaller{}
	cache = failedCache(t, caller)
	maps, err = cache.Get(context.Background())
	if err != nil || !maps.Failed() || caller.calls.Load() != 2 {
		t.Fatalf("still failing: %#v %v, %d calls (want one more)", maps, err, caller.calls.Load())
	}
	caller.set(func(l *listingCaller) { l.err = worker.ErrNotStarted })
	maps, err = cache.Get(context.Background())
	if err != nil || !maps.Failed() {
		t.Fatalf("failed refresh: %#v %v", maps, err)
	}
}

// K5: an older worker's late answer never replaces a newer one's, failed or
// not: the refresh a failed generation-2 answer starts is answered by the
// generation-1 worker, and the failed answer stays.
func TestSymbolMapsCacheFailedAnswerKeepsTheNewerGeneration(t *testing.T) {
	caller := &listingCaller{}
	caller.gen.Store(2)
	cache := &SymbolMapsCache{Probe: &Probe{Pool: caller}, Generation: caller.gen.Load, RefreshBudget: time.Hour}
	if maps, err := cache.Get(context.Background()); err != nil || !maps.Failed() {
		t.Fatalf("setup: %#v %v", maps, err)
	}
	caller.set(func(l *listingCaller) { l.recovered, l.tag = true, func() uint64 { return 1 } })
	if maps := cache.Cached(); maps == nil || !maps.Failed() {
		t.Fatalf("read: %#v", maps)
	}
	waitRefreshEnd(t, cache)
	if caller.calls.Load() != 2 {
		t.Fatalf("%d calls, want the refresh's", caller.calls.Load())
	}
	cache.mu.Lock()
	kept, gen := cache.cached, cache.gen
	cache.mu.Unlock()
	if gen != 2 || !kept.Failed() {
		t.Fatalf("the old worker's answer replaced the newer one's: gen %d, %#v", gen, kept)
	}
}

// K6 (astra F2): a busy pool while a failed answer is current answers that
// failed answer at once, with no backoff: Get (the job gate) and Await (R2)
// never wait for the single worker's running job to learn the same failure.
func TestSymbolMapsCacheBusyPoolServesTheFailedAnswerAtOnce(t *testing.T) {
	caller := &listingCaller{}
	cache := failedCache(t, caller)
	var sleeps atomic.Int64
	cache.Sleep = func(ctx context.Context, d time.Duration) error {
		sleeps.Add(1)
		return ctx.Err()
	}
	caller.set(func(l *listingCaller) { l.err = worker.ErrBusy })
	cache.RefreshBudget = 2 * time.Second // bounds a refresh that would back off (the failing case)
	ctx, cancel := context.WithTimeout(context.Background(), time.Second)
	defer cancel()
	maps, err := cache.Get(ctx)
	if err != nil || maps == nil || !maps.Failed() {
		t.Fatalf("Get: %#v %v", maps, err)
	}
	maps, err = cache.Await(ctx)
	if err != nil || maps == nil || !maps.Failed() {
		t.Fatalf("Await: %#v %v", maps, err)
	}
	waitRefreshEnd(t, cache)
	if n := sleeps.Load(); n != 0 {
		t.Fatalf("%d backoff waits, want none while a failed answer is current", n)
	}
	// A cold miss still retries a busy pool with backoff (unchanged).
	cold := &mapsCaller{busy: 1}
	cold.gen.Store(1)
	coldCache := mapsCache(cold)
	coldCache.Sleep = func(ctx context.Context, d time.Duration) error { sleeps.Add(1); return ctx.Err() }
	if _, err := coldCache.Get(context.Background()); err != nil || sleeps.Load() != 1 {
		t.Fatalf("cold miss: %v, %d waits", err, sleeps.Load())
	}
}

// K7 (astra F1): a failed answer that reaches the store after a clean answer
// of the same generation lost a race (a clean answer is never refreshed) and
// never replaces it.
func TestSymbolMapsCacheFailedAnswerNeverReplacesACleanOneOfItsGeneration(t *testing.T) {
	hold := make(chan struct{})
	caller := &listingCaller{hold: hold}
	caller.gen.Store(1)
	cache := &SymbolMapsCache{Probe: &Probe{Pool: caller}, Generation: caller.gen.Load, RefreshBudget: time.Hour}
	type result struct {
		maps *SymbolMaps
		err  error
	}
	got := make(chan result, 1)
	go func() {
		maps, err := cache.fetch(context.Background())
		got <- result{maps, err}
	}()
	for caller.calls.Load() == 0 {
		time.Sleep(time.Millisecond)
	}
	clean := &SymbolMaps{Available: []string{"tcm"}, KnownDomains: []string{"tcm"}, ListingErrors: []string{}}
	cache.mu.Lock()
	cache.cached, cache.gen = clean, 1 // a concurrent fetch stored the clean answer first
	cache.mu.Unlock()
	close(hold)
	r := <-got
	if r.err != nil || r.maps == nil || !r.maps.Failed() {
		t.Fatalf("the racing fetch: %#v %v", r.maps, r.err)
	}
	if maps := cache.Cached(); maps != clean {
		t.Fatalf("the late failed answer replaced the clean one: %#v", maps)
	}
}

// K7b: a failed answer of a newer generation still replaces a clean older one.
func TestSymbolMapsCacheFailedAnswerOfANewerGenerationReplaces(t *testing.T) {
	caller := &listingCaller{}
	caller.gen.Store(2)
	cache := &SymbolMapsCache{Probe: &Probe{Pool: caller}, Generation: caller.gen.Load, RefreshBudget: time.Hour}
	cache.mu.Lock()
	cache.cached, cache.gen = &SymbolMaps{Available: []string{"tcm"}, ListingErrors: []string{}}, 1
	cache.mu.Unlock()
	maps, err := cache.Get(context.Background())
	if err != nil || !maps.Failed() {
		t.Fatalf("Get: %#v %v", maps, err)
	}
	cache.mu.Lock()
	gen, failed := cache.gen, cache.cached.Failed()
	cache.mu.Unlock()
	if gen != 2 || !failed {
		t.Fatalf("generation %d failed %v, want the newer failed answer", gen, failed)
	}
}
