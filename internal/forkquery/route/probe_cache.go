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
type SymbolMapsCache struct {
	Probe *Probe
	// Generation is the pool's worker generation (worker.Pool.Generation).
	Generation func() uint64
	// Sleep waits d or until ctx ends (a seam; default a timer).
	Sleep func(ctx context.Context, d time.Duration) error

	mu     sync.Mutex
	cached *SymbolMaps
	gen    uint64
}

// symbolMapsFirstBackoff is the first wait after a busy answer.
const symbolMapsFirstBackoff = time.Second

// Get answers the cached symbol_maps of the current generation, fetching it
// on a miss. Its errors are the probe call's *Error (the last one when a busy
// pool outlasted ctx).
func (c *SymbolMapsCache) Get(ctx context.Context) (*SymbolMaps, error) {
	backoff := symbolMapsFirstBackoff
	for {
		if maps := c.current(); maps != nil {
			return maps, nil
		}
		maps, gen, err := c.Probe.symbolMaps(ctx)
		if err == nil {
			c.mu.Lock()
			// The answering worker's generation; an older worker's late answer
			// never replaces a newer one's.
			if gen != 0 && gen >= c.gen {
				c.cached, c.gen = maps, gen
			}
			c.mu.Unlock()
			return maps, nil
		}
		var routeErr *Error
		if !errors.As(err, &routeErr) || routeErr.Lab != FailBusy {
			return nil, err
		}
		if c.sleep(ctx, backoff) != nil {
			return nil, err
		}
		backoff *= 2
	}
}

// current is the cached answer when it is the current generation's.
func (c *SymbolMapsCache) current() *SymbolMaps {
	gen := c.Generation()
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.cached != nil && c.gen == gen && gen != 0 {
		return c.cached
	}
	return nil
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
