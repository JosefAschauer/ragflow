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
// Runner.LookaheadSlots slots without waiting and holds it around one
// canonical call only (the child and its object writes); the call runs under
// the run's pool context, so a lapsed slot is logged and never ends the call. The order is run lease
// (L24), the large-source gate, then this slot or the vision runtime lease
// and the tenant lock, never both (rebase invariant L26).
const CanonicalLookaheadLease = "fork_canonical_lookahead"

// canonicalFunc runs range i's canonical call (canonicalRange) under ctx.
type canonicalFunc func(ctx context.Context, i int) (*visioncanonical.Result, []MetadataWrite, error)

// lookahead runs a document's canonical calls ahead of its in-order index.
// The window is tied to the index position n, the range the index needs
// next: canonical(n) runs without a slot when the index needs it and no
// look-ahead ran it (it never waits); ranges n+1 … n+K-1 start only with a
// slot taken at once, tried again whenever a canonical call or an index
// finishes. Every call runs under the pool context. The first error that is
// not a cancellation the pool itself caused is the origin: it cancels the
// pool (killing the look-ahead children), every later error is dropped, no
// further index starts (admit) and the run returns the origin. Slot tries run
// outside a.mu, one at a time, so a slow Kvrocks never delays the origin.
// A look-ahead call also needs room in the process's child budget (budget.go),
// taken before its slot; a run entering over the budget cancels it
// (preemption), and the index then reruns the range as the head.
type lookahead struct {
	pool     context.Context
	cancel   context.CancelFunc
	canon    canonicalFunc
	ranges   []visioncanonical.PlanRange
	parallel int
	slots    SlotLock
	count    int
	budget   *ChildBudget
	docID    string
	wg       sync.WaitGroup

	mu      sync.Mutex
	next    int
	started []bool
	calls   []*canonicalCall
	origin  error
	// trying is set while one fill tries slots (outside a.mu between its
	// tries); retry asks it to try again because a call finished meanwhile.
	trying, retry bool
	// What the run-end log reports: look-ahead calls started, tries without a
	// free slot, tries that failed, tries without room in the child budget,
	// look-ahead calls preempted, look-ahead calls the admission had no
	// headroom for.
	ahead, noSlot, tryErrors, noBudget, preempted, noHeadroom int
}

type canonicalCall struct {
	done     chan struct{}
	result   *visioncanonical.Result
	metadata []MetadataWrite
	err      error
	// grant is a look-ahead call's place in the child budget (nil for the
	// head); preempted is set before done when a run's entry cancelled it,
	// noHeadroom when the admission's tryOnce take missed: either reruns as
	// the head.
	grant                 *budgetCall
	preempted, noHeadroom bool
}

// lookahead returns the document's look-ahead, or nil for the sequential run:
// no lock, no child budget, K <= 1 or C == 0, or a plan whose ranges share a
// page or a start page (their chunk ids, objects and compensation can
// collide). A large document gets the look-ahead too: the child admission
// decides, per child, whether a look-ahead child fits.
func (r *Runner) lookahead(ctx context.Context, doc *entity.Document, ranges []visioncanonical.PlanRange, canon canonicalFunc) *lookahead {
	if r.LookaheadLock == nil || r.Children == nil || r.CanonicalParallel <= 1 || r.LookaheadSlots <= 0 || overlapping(ranges) {
		return nil
	}
	pool, cancel := context.WithCancel(ctx)
	return &lookahead{pool: pool, cancel: cancel, canon: canon, ranges: ranges, parallel: r.CanonicalParallel,
		slots: SlotLock{Key: CanonicalLookaheadLease, Locks: r.LookaheadLock, TTL: r.LockTTL, RenewEvery: r.LockRenewEvery},
		count: r.LookaheadSlots, budget: r.Children, docID: doc.ID, started: make([]bool, len(ranges)), calls: make([]*canonicalCall, len(ranges))}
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
// when no look-ahead did. A look-ahead call it waits on is adopted: the run's
// own count covers it and no entry preempts it any more; one preempted
// before, or one the admission had no headroom for, reruns as the head (no
// slot, no budget, a wait take). After an origin error, recorded before or
// while it waited, it returns the origin.
func (a *lookahead) take(i int) (*visioncanonical.Result, []MetadataWrite, error) {
	a.mu.Lock()
	if a.origin != nil {
		defer a.mu.Unlock()
		return nil, nil, a.origin
	}
	a.next = i
	call := a.calls[i]
	if !a.started[i] {
		call = a.start(i, a.pool, nil, nil, nil, nil)
	} else if call.grant != nil {
		a.budget.adopt(call.grant)
	}
	a.calls[i] = nil
	a.mu.Unlock()
	a.fill()
	<-call.done
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.origin != nil {
		// The call recorded its error, the origin cancelled it, or another
		// range failed while it ran.
		return nil, nil, a.origin
	}
	if call.preempted || call.noHeadroom {
		if call.preempted {
			a.preempted++
		} else {
			a.noHeadroom++
		}
		call = a.start(i, a.pool, nil, nil, nil, nil)
		a.calls[i] = nil
		a.mu.Unlock()
		<-call.done
		a.mu.Lock()
		if a.origin != nil {
			// The rerun's failure is an ordinary origin.
			return nil, nil, a.origin
		}
	}
	return call.result, call.metadata, nil
}

// admit is the check right before an index starts: the origin, once recorded,
// admits no further index.
func (a *lookahead) admit() error {
	a.mu.Lock()
	defer a.mu.Unlock()
	return a.origin
}

// fill starts the window's ranges that have not started while the child
// budget has room and a slot is free at once; no room or any try error means
// no look-ahead now. It runs without a.mu: one fill at a time is trying
// (trying, under a.mu, until it returns), the budget is asked under a.mu and
// the slot tried outside it, and the range starts only if it is still wanted
// and no entry preempted the grant; a call that finishes during the try makes
// the try go on (retry). Every grant that starts no call leaves the budget.
func (a *lookahead) fill() {
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.trying {
		a.retry = true
		return
	}
	a.trying = true
	defer func() { a.trying = false }()
	for {
		j := a.wanted()
		if j < 0 {
			return
		}
		a.retry = false
		// A look-ahead child is a tryOnce take of the admission: it never
		// waits for headroom.
		ctx, cancel := context.WithCancelCause(withTryOnce(a.pool))
		grant, ok := a.budget.tryAhead(cancel)
		if !ok {
			// No room: no look-ahead now. a.mu was held since retry was
			// cleared, so no retry is pending: one ask per trigger.
			cancel(nil)
			a.noBudget++
			return
		}
		drop := func() {
			grant.leave()
			cancel(nil)
		}
		a.mu.Unlock()
		held, release, err := a.slots.Shared(a.pool, a.count)
		a.mu.Lock()
		live := a.origin == nil && a.pool.Err() == nil
		switch {
		case err == nil && live && !a.started[j] && ctx.Err() == nil:
			a.ahead++
			a.start(j, ctx, cancel, grant, held, release)
			continue
		case err == nil && live && !a.started[j]:
			// A run's entry preempted the grant before the call started, or
			// the pool ended after live was read: no child, no look-ahead now.
			if errors.Is(context.Cause(ctx), errPreempted) {
				a.preempted++
			}
			a.mu.Unlock()
			release()
			a.mu.Lock()
			drop()
		case err == nil:
			// Taken by the head meanwhile, or the run failed: not wanted. The
			// fill stays the trying one across the release and goes on with
			// the next wanted range.
			a.mu.Unlock()
			release()
			a.mu.Lock()
			drop()
			continue
		case !live:
			drop()
		case errors.Is(err, ErrLeaseUnavailable):
			drop()
			a.noSlot++
		default:
			drop()
			a.tryErrors++
			common.Warn("fork canonical look-ahead slot try failed", zap.String("doc_id", a.docID), zap.Error(err))
		}
		if !a.retry {
			return
		}
	}
}

// wanted is the lowest range of the window that has not started, or -1 when
// none is or the run failed. a.mu is held.
func (a *lookahead) wanted() int {
	if a.origin != nil || a.pool.Err() != nil {
		return -1
	}
	for j := a.next + 1; j < min(a.next+a.parallel, len(a.ranges)); j++ {
		if !a.started[j] {
			return j
		}
	}
	return -1
}

// start runs range j's canonical call under ctx: the pool for the head, its
// own child of the pool (cancel) for a look-ahead call, which holds its budget
// grant and its slot (held, release) around the call: the child and its object
// writes. A look-ahead call a run's entry cancelled while the pool is live is
// preempted, not an error; any other error is recorded before the slot is
// released. The slot is released and the budget left before done. a.mu is
// held.
func (a *lookahead) start(j int, ctx context.Context, cancel context.CancelCauseFunc, grant *budgetCall, held context.Context, release func()) *canonicalCall {
	call := &canonicalCall{done: make(chan struct{}), grant: grant}
	a.started[j], a.calls[j] = true, call
	a.wg.Add(1)
	go func() {
		defer a.wg.Done()
		call.result, call.metadata, call.err = a.canon(ctx, j)
		// A lapse of the slot itself, not a run that ended (whose lost lease
		// reaches held as the same cause).
		// held is read first: a run's cancellation reaches the pool before held.
		lapsed := release != nil && LeaseLost(held, nil) && a.pool.Err() == nil
		// Only a cancellation whose cause is the entry's, with the pool live; a
		// call that finished before the cancel keeps its result.
		call.preempted = grant != nil && call.err != nil && errors.Is(call.err, context.Canceled) &&
			errors.Is(context.Cause(ctx), errPreempted) && a.pool.Err() == nil
		// The admission's miss is no error: the range reruns as the head.
		call.noHeadroom = grant != nil && errors.Is(call.err, errNoHeadroom)
		if call.err != nil && !call.preempted && !call.noHeadroom {
			a.fail(rangeError(a.ranges[j], call.err))
		}
		if release != nil {
			if lapsed {
				common.Warn("fork canonical look-ahead slot lapsed during the call", zap.String("doc_id", a.docID),
					zap.Int64("from_page", a.ranges[j].FromPage), zap.Int64("to_page", a.ranges[j].ToPage))
			}
			release()
		}
		if grant != nil {
			grant.leave()
			cancel(nil)
		}
		close(call.done)
		a.fill()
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
		zap.Int("tries_without_slot", a.noSlot), zap.Int("try_errors", a.tryErrors),
		zap.Int("tries_without_budget", a.noBudget), zap.Int("preempted", a.preempted), zap.Int("no_headroom", a.noHeadroom),
		zap.Bool("failed", a.origin != nil))
}
