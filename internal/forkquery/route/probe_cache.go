package route

import (
	"context"
	"errors"
	"sync"
	"time"
)

// SymbolMapsCache is the probe pool's symbol_maps answer cached by the worker
// generation (wp9_design.md §3.3a): a probe worker's admitted map files and
// lexicon are fixed for its life, so an answer is tagged with the generation
// of the worker that gave it (worker.Pool.CallGeneration) and served while the
// pool's generation is still that one. The probe pool has one worker
// (fork_sidecar.probe.workers ≤ 1), so the pool's generation names the worker
// that would answer. With a valid cache Get makes no probe call, so a job
// holding the only worker never delays it. On a miss a busy pool is retried
// with backoff 1 s, 2 s, 4 s, ... until ctx's deadline, the cache checked
// again before every retry; every other failure is answered at once.
//
// Cached reads the cache without a probe call; RefreshAsync fills it in the
// background, detached from any request (RC-233: R3 never waits on the probe),
// and Await waits for that background fill within the caller's context
// (RC-237 (c): R2's end never ends a probe call).
//
// A failed answer (R-10: SymbolMaps.Failed, the worker's map-name listing
// raised; the worker re-lists per frame) is the generation's answer but not a
// settled one: Cached serves it and starts a refresh on every read, Await and
// Get join a refresh and answer what it leaves (the fresh answer, failed or
// not, or the failed one when the refresh fails or ctx ends first), so a
// directory that recovers is seen without a worker restart. A clean answer is
// served until the generation changes.
type SymbolMapsCache struct {
	Probe *Probe
	// Generation is the pool's worker generation (worker.Pool.Generation).
	Generation func() uint64
	// Sleep waits d or until ctx ends (a seam; default a timer).
	Sleep func(ctx context.Context, d time.Duration) error
	// Lifetime is the probe pool's life: it ends a background refresh when
	// the pool stops (nil: context.Background()).
	Lifetime context.Context
	// RefreshBudget bounds a background refresh, as the probe start-up budget
	// bounds jobs.Runner's gate (0: RefreshAsync starts none).
	RefreshBudget time.Duration

	mu     sync.Mutex
	cached *SymbolMaps
	gen    uint64
	// refreshing is the in-flight refresh's done channel, nil when none runs;
	// it is cleared before it is closed.
	refreshing chan struct{}
}

// symbolMapsFirstBackoff is the first wait after a busy answer.
const symbolMapsFirstBackoff = time.Second

// Get answers the cached symbol_maps of the current generation, fetching it
// on a miss. Its errors are the probe call's *Error (the last one when a busy
// pool outlasted ctx). A failed cached answer joins a refresh (Await's rule)
// and is never an error.
func (c *SymbolMapsCache) Get(ctx context.Context) (*SymbolMaps, error) {
	if maps := c.current(); maps != nil {
		if !maps.Failed() {
			return maps, nil
		}
		return c.awaitFresh(ctx, maps)
	}
	return c.fetch(ctx)
}

// fetch asks the probe, a busy pool retried with backoff, and stores the
// answer. A clean current answer filled meanwhile ends it before every
// attempt; a failed one never does. A busy pool while a failed answer is
// current answers that failed answer at once: it is the answer a retry would
// wait for while the single worker runs a job (no backoff then).
func (c *SymbolMapsCache) fetch(ctx context.Context) (*SymbolMaps, error) {
	backoff := symbolMapsFirstBackoff
	for {
		if maps := c.current(); maps != nil && !maps.Failed() {
			return maps, nil
		}
		maps, gen, err := c.Probe.symbolMaps(ctx)
		if err == nil {
			c.mu.Lock()
			// The answering worker's generation; an older worker's late answer
			// never replaces a newer one's, and a failed answer never replaces a
			// clean one of the same generation (it lost a race: a clean answer
			// is never refreshed).
			lostRace := maps.Failed() && gen == c.gen && c.cached != nil && !c.cached.Failed()
			if gen != 0 && gen >= c.gen && !lostRace {
				c.cached, c.gen = maps, gen
			}
			c.mu.Unlock()
			return maps, nil
		}
		var routeErr *Error
		if !errors.As(err, &routeErr) || routeErr.Lab != FailBusy {
			return nil, err
		}
		if failed := c.current(); failed != nil && failed.Failed() {
			return failed, nil
		}
		if c.sleep(ctx, backoff) != nil {
			return nil, err
		}
		backoff *= 2
	}
}

// current is the cached answer when it is the current generation's, else
// nil; it starts nothing.
func (c *SymbolMapsCache) current() *SymbolMaps {
	gen := c.Generation()
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.cached != nil && c.gen == gen && gen != 0 {
		return c.cached
	}
	return nil
}

// Cached is the cached answer when it is the current generation's, else nil.
// It makes no probe call; a failed answer starts a background refresh
// (RefreshAsync) and is still served.
func (c *SymbolMapsCache) Cached() *SymbolMaps {
	maps := c.current()
	if maps != nil && maps.Failed() {
		c.refresh()
	}
	return maps
}

// ErrMapsNotReady answers Await when the background refresh ended without a
// current answer, or when no refresh can start (RefreshBudget 0).
var ErrMapsNotReady = errors.New("symbol_maps not ready")

// RefreshAsync starts one background fetch unless one is in flight (single
// flight): on Lifetime, bounded by RefreshBudget, never on a request's
// context, so a caller that ends never cancels a probe call it queued. Its
// outcome is the cache; a failure leaves the cache as it was and the next
// call starts a new refresh.
func (c *SymbolMapsCache) RefreshAsync() {
	c.refresh()
}

// Await answers the cached symbol_maps of the current generation, or joins
// the background refresh (starting it when none runs) and waits for it until
// ctx ends. ctx bounds only the wait, never the probe call. When ctx ends
// first it answers a cache filled meanwhile, else ctx's error; when the
// refresh ends without a current answer, ErrMapsNotReady (no retry). A
// failed cached answer joins a refresh as a miss does, and the failed answer
// stands in for "no current answer" (awaitFresh).
func (c *SymbolMapsCache) Await(ctx context.Context) (*SymbolMaps, error) {
	maps := c.current()
	if maps != nil && !maps.Failed() {
		return maps, nil
	}
	if maps != nil {
		return c.awaitFresh(ctx, maps)
	}
	done := c.refresh()
	if done == nil {
		return nil, ErrMapsNotReady
	}
	select {
	case <-done:
		if maps := c.current(); maps != nil {
			return maps, nil
		}
		return nil, ErrMapsNotReady
	case <-ctx.Done():
		if maps := c.current(); maps != nil {
			return maps, nil
		}
		return nil, ctx.Err()
	}
}

// awaitFresh joins a refresh for a failed cached answer and answers the
// current answer it leaves: the refresh's (failed or not), or failed itself
// when no refresh can start, it ends without a current answer, or ctx ends
// first. Never an error.
func (c *SymbolMapsCache) awaitFresh(ctx context.Context, failed *SymbolMaps) (*SymbolMaps, error) {
	done := c.refresh()
	if done != nil {
		select {
		case <-done:
		case <-ctx.Done():
		}
	}
	if maps := c.current(); maps != nil {
		return maps, nil
	}
	return failed, nil
}

// refresh is the in-flight refresh's done channel, starting a refresh when
// none runs (one locked step, so a caller never misses the flight it joins);
// nil when RefreshBudget is 0.
func (c *SymbolMapsCache) refresh() chan struct{} {
	if c.RefreshBudget <= 0 {
		return nil
	}
	c.mu.Lock()
	if c.refreshing != nil {
		done := c.refreshing
		c.mu.Unlock()
		return done
	}
	done := make(chan struct{})
	c.refreshing = done
	c.mu.Unlock()
	lifetime := c.Lifetime
	if lifetime == nil {
		lifetime = context.Background()
	}
	go func() {
		ctx, cancel := context.WithTimeout(lifetime, c.RefreshBudget)
		defer func() {
			cancel()
			c.mu.Lock()
			c.refreshing = nil
			c.mu.Unlock()
			close(done)
		}()
		_, _ = c.fetch(ctx)
	}()
	return done
}

func (c *SymbolMapsCache) sleep(ctx context.Context, d time.Duration) error {
	if c.Sleep != nil {
		return c.Sleep(ctx, d)
	}
	timer := time.NewTimer(d)
	defer timer.Stop()
	select {
	case <-timer.C:
		return nil
	case <-ctx.Done():
		return ctx.Err()
	}
}
