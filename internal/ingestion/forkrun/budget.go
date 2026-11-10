package forkrun

import (
	"context"
	"errors"
	"sync"
)

// errPreempted is the cause a run's entry cancels a look-ahead call with when
// the process is over its child budget; the range reruns as the head.
var errPreempted = errors.New("fork canonical look-ahead preempted by a run's entry")

// ChildBudget bounds the GPU children of one ingestor process
// (fork_sidecar.canonical_lookahead_children, B; p5_lookahead_gpu_bound_design.md
// v3): every fork run counts one (its head canonical or index call, in turn),
// every look-ahead canonical call in flight one more. A look-ahead starts only
// within B; a run always enters, and an entry over B cancels the newest
// look-ahead calls not yet cancelled. A cancelled call stays counted until it
// returned (its child reaped). Its mutex is a leaf: under it only counters,
// the list and non-blocking cancels; a.mu may be held when it is taken, never
// the reverse (rebase invariant L26).
type ChildBudget struct {
	mu    sync.Mutex
	limit int
	runs  int
	// calls are the look-ahead calls in flight, newest last.
	calls []*budgetCall
}

// budgetCall is one look-ahead call's place in the budget.
type budgetCall struct {
	budget    *ChildBudget
	cancel    context.CancelCauseFunc
	cancelled bool
	left      bool
}

// NewChildBudget returns the process's child budget of limit children.
func NewChildBudget(limit int) *ChildBudget { return &ChildBudget{limit: limit} }

// enter counts a fork run until its leave, which runs once however often it is
// called. Over the budget, the newest look-ahead calls not yet cancelled are
// cancelled (errPreempted) until the run fits or none is left; the run itself
// is never refused or delayed. A nil budget counts nothing.
func (b *ChildBudget) enter() (leave func()) {
	if b == nil {
		return func() {}
	}
	b.mu.Lock()
	defer b.mu.Unlock()
	b.runs++
	for b.runs+b.uncancelled() > b.limit {
		victim := (*budgetCall)(nil)
		for i := len(b.calls) - 1; i >= 0; i-- {
			if !b.calls[i].cancelled {
				victim = b.calls[i]
				break
			}
		}
		if victim == nil {
			break
		}
		victim.cancelled = true
		victim.cancel(errPreempted)
	}
	var once sync.Once
	return func() {
		once.Do(func() {
			b.mu.Lock()
			defer b.mu.Unlock()
			b.runs--
		})
	}
}

// uncancelled is how many calls in flight no entry cancelled. b.mu is held.
func (b *ChildBudget) uncancelled() int {
	n := 0
	for _, call := range b.calls {
		if !call.cancelled {
			n++
		}
	}
	return n
}

// tryAhead grants one look-ahead call, whose context cancel is, when the runs
// and the calls in flight (cancelled ones included) leave room for one more.
func (b *ChildBudget) tryAhead(cancel context.CancelCauseFunc) (*budgetCall, bool) {
	b.mu.Lock()
	defer b.mu.Unlock()
	if b.runs+len(b.calls)+1 > b.limit {
		return nil, false
	}
	call := &budgetCall{budget: b, cancel: cancel}
	b.calls = append(b.calls, call)
	return call, true
}

// adopt hands a look-ahead call the index now waits on to its run's count: it
// leaves the list and no entry can cancel it any more. A call already
// cancelled stays counted until it returned.
func (b *ChildBudget) adopt(call *budgetCall) {
	b.mu.Lock()
	defer b.mu.Unlock()
	if !call.cancelled {
		b.remove(call)
	}
}

// leave removes the call from the budget; later leaves do nothing.
func (c *budgetCall) leave() {
	c.budget.mu.Lock()
	defer c.budget.mu.Unlock()
	c.budget.remove(c)
}

// remove takes call out of the list once. b.mu is held.
func (b *ChildBudget) remove(call *budgetCall) {
	if call.left {
		return
	}
	call.left = true
	for i, c := range b.calls {
		if c == call {
			b.calls = append(b.calls[:i], b.calls[i+1:]...)
			return
		}
	}
}
