package forkrun

import (
	"context"
	"errors"
	"sync"

	"go.uber.org/zap"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/visioncanonical"
)

// CanonicalLookaheadLease is the lab-wide slotted lock of look-ahead canonical
// calls (P5 range parallelism, p5_range_parallel_design.md v3): a capacity
// budget, not a safety lock. A look-ahead call takes one of
// Runner.LookaheadSlots slots without waiting and holds it around its
// canonical child only; the child runs under the run's pool context, so a
// lapsed slot is logged and never ends the call. The order is run lease
// (L24), the large-source gate, then this slot or the vision runtime lease
// and the tenant lock, never both (rebase invariant L26).
const CanonicalLookaheadLease = "fork_canonical_lookahead"

// canonicalFunc runs range i's canonical call (canonicalRange) under ctx.
type canonicalFunc func(ctx context.Context, i int) (*visioncanonical.Result, map[string]any, error)

// lookahead runs a document's canonical calls ahead of its in-order index.
// The window is tied to the index position n, the range the index needs
// next: canonical(n) runs without a slot when the index needs it and no
// look-ahead ran it (it never waits); ranges n+1 … n+K-1 start only with a
// slot taken at once, tried again whenever a canonical call or an index
// finishes. Every call runs under the pool context. The first error that is
// not a cancellation the pool itself caused is the origin: it cancels the
// pool (killing the look-ahead children), every later error is dropped, no
// further index starts and the run returns the origin.
type lookahead struct {
	pool     context.Context
	cancel   context.CancelFunc
	canon    canonicalFunc
	ranges   []visioncanonical.PlanRange
	parallel int
	slots    SlotLock
	count    int
	docID    string
	wg       sync.WaitGroup

	mu      sync.Mutex
	next    int
	started []bool
	calls   []*canonicalCall
	origin  error
	// What the run-end log reports: look-ahead calls started, tries without a
	// free slot, tries that failed.
	ahead, noSlot, tryErrors int
}

type canonicalCall struct {
	done     chan struct{}
	result   *visioncanonical.Result
	metadata map[string]any
	err      error
}

// lookahead returns the document's look-ahead, or nil for the sequential run:
// no lock, K <= 1 or C == 0, a source under the large-source gate, or a plan
// whose ranges share a page or a start page (their chunk ids, objects and
// compensation can collide).
func (r *Runner) lookahead(ctx context.Context, doc *entity.Document, ranges []visioncanonical.PlanRange, canon canonicalFunc) *lookahead {
	if r.LookaheadLock == nil || r.CanonicalParallel <= 1 || r.LookaheadSlots <= 0 || doc.Size > largeSource || overlapping(ranges) {
		return nil
	}
	pool, cancel := context.WithCancel(ctx)
	return &lookahead{pool: pool, cancel: cancel, canon: canon, ranges: ranges, parallel: r.CanonicalParallel,
		slots: SlotLock{Key: CanonicalLookaheadLease, Locks: r.LookaheadLock, TTL: r.LockTTL, RenewEvery: r.LockRenewEvery},
		count: r.LookaheadSlots, docID: doc.ID, started: make([]bool, len(ranges)), calls: make([]*canonicalCall, len(ranges))}
}

// overlapping reports whether two ranges share a page (pages (FromPage,
// ToPage]) or a start page, which the fork's chunk ids carry.
func overlapping(ranges []visioncanonical.PlanRange) bool {
	for i, a := range ranges {
		for _, b := range ranges[i+1:] {
			if a.FromPage == b.FromPage || (a.FromPage < b.ToPage && b.FromPage < a.ToPage) {
				return true
			}
		}
	}
	return false
}

// take returns range i's canonical result for the index, starting its call
// when no look-ahead did. After an origin error it returns the origin.
func (a *lookahead) take(i int) (*visioncanonical.Result, map[string]any, error) {
	a.mu.Lock()
	if a.origin != nil {
		defer a.mu.Unlock()
		return nil, nil, a.origin
	}
	a.next = i
	call := a.calls[i]
	if !a.started[i] {
		call = a.start(i, nil, nil)
	}
	a.calls[i] = nil
	a.fill()
	a.mu.Unlock()
	<-call.done
	if call.err != nil {
		// The call recorded its error, or the origin cancelled it.
		a.mu.Lock()
		defer a.mu.Unlock()
		return nil, nil, a.origin
	}
	return call.result, call.metadata, nil
}

// fill starts the window's ranges that have not started while a slot is free
// at once; any try error means no look-ahead now. a.mu is held.
func (a *lookahead) fill() {
	if a.origin != nil || a.pool.Err() != nil {
		return
	}
	for j := a.next + 1; j < min(a.next+a.parallel, len(a.ranges)); j++ {
		if a.started[j] {
			continue
		}
		held, release, err := a.slots.Shared(a.pool, a.count)
		if errors.Is(err, ErrLeaseUnavailable) {
			a.noSlot++
			return
		}
		if err != nil {
			a.tryErrors++
			common.Warn("fork canonical look-ahead slot try failed", zap.String("doc_id", a.docID), zap.Error(err))
			return
		}
		a.ahead++
		a.start(j, held, release)
	}
}

// start runs range j's canonical call; a look-ahead call holds its slot
// (held, release) until the child is reaped. a.mu is held.
func (a *lookahead) start(j int, held context.Context, release func()) *canonicalCall {
	call := &canonicalCall{done: make(chan struct{})}
	a.started[j], a.calls[j] = true, call
	a.wg.Add(1)
	go func() {
		defer a.wg.Done()
		call.result, call.metadata, call.err = a.canon(a.pool, j)
		if release != nil {
			if LeaseLost(held, nil) {
				common.Warn("fork canonical look-ahead slot lapsed during the call", zap.String("doc_id", a.docID),
					zap.Int64("from_page", a.ranges[j].FromPage), zap.Int64("to_page", a.ranges[j].ToPage))
			}
			release()
		}
		if call.err != nil {
			a.fail(rangeError(a.ranges[j], call.err))
		}
		close(call.done)
		a.mu.Lock()
		a.fill()
		a.mu.Unlock()
	}()
	return call
}

// fail records err as the origin unless one is recorded, cancels the pool and
// returns the origin.
func (a *lookahead) fail(err error) error {
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.origin == nil {
		a.origin = err
		a.cancel()
	}
	return a.origin
}

// stop cancels the pool and waits until every call returned: every child is
// reaped and every slot released. A nil look-ahead (the sequential run) has
// nothing to stop.
func (a *lookahead) stop() {
	if a == nil {
		return
	}
	a.cancel()
	a.wg.Wait()
	common.Info("fork canonical look-ahead", zap.String("doc_id", a.docID), zap.Int("ranges", len(a.ranges)),
		zap.Int("parallel", a.parallel), zap.Int("slots", a.count), zap.Int("lookahead_calls", a.ahead),
		zap.Int("tries_without_slot", a.noSlot), zap.Int("try_errors", a.tryErrors), zap.Bool("failed", a.origin != nil))
}
