package forkrun

import (
	"context"
	"errors"
	"fmt"
	"os"
	"reflect"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"go.uber.org/zap"
	"go.uber.org/zap/zaptest/observer"

	"ragflow/internal/visioncanonical"
)

// Pins of the look-ahead child budget (p5_lookahead_gpu_bound_design.md v3,
// U1-U3); the shape table and the mutants they kill are in
// p5_lookahead_budget_mutation.md. Every wait is bounded by pipeWait, and a
// failed check opens every gate and cancels before it waits.

// budgetState is the budget's runs and look-ahead calls in flight.
func budgetState(b *ChildBudget) (runs, calls int) {
	b.mu.Lock()
	defer b.mu.Unlock()
	return b.runs, len(b.calls)
}

// eventually polls cond until it holds or pipeWait passed.
func eventually(cond func() bool) bool {
	for deadline := time.Now().Add(pipeWait); time.Now().Before(deadline); time.Sleep(time.Millisecond) {
		if cond() {
			return true
		}
	}
	return false
}

// receive waits on ch for at most pipeWait.
func receive(ch <-chan struct{}) bool {
	select {
	case <-ch:
		return true
	case <-time.After(pipeWait):
		return false
	}
}

// open closes gate unless it is closed.
func open(gate chan struct{}) {
	select {
	case <-gate:
	default:
		close(gate)
	}
}

func causeCtx() (context.Context, context.CancelCauseFunc) {
	return context.WithCancelCause(context.Background())
}

// B1: a look-ahead call is granted while runs + calls + 1 <= B, denied above.
func TestChildBudgetGrantsUpToTheLimit(t *testing.T) {
	b := NewChildBudget(3)
	leave := b.enter()
	defer leave()
	_, cancel := causeCtx()
	defer cancel(nil)
	first, ok := b.tryAhead(cancel)
	if !ok {
		t.Fatal("1 run + 0 calls + 1 = 2 <= 3 denied")
	}
	if _, ok := b.tryAhead(cancel); !ok {
		t.Fatal("1 run + 1 call + 1 = 3 = B denied")
	}
	if _, ok := b.tryAhead(cancel); ok {
		t.Fatal("1 run + 2 calls + 1 = 4 > 3 granted")
	}
	first.leave()
	if _, ok := b.tryAhead(cancel); !ok {
		t.Fatal("a call's leave freed no room")
	}
}

// B2: a run entering over B cancels the newest calls not yet cancelled, only
// as many as needed (none when it fits), and none when none is left.
func TestChildBudgetEntryPreemptsTheNewestUncancelledCalls(t *testing.T) {
	b := NewChildBudget(3)
	defer b.enter()()
	ctx1, cancel1 := causeCtx()
	ctx2, cancel2 := causeCtx()
	defer cancel1(nil)
	defer cancel2(nil)
	if _, ok := b.tryAhead(cancel1); !ok {
		t.Fatal("call 1 denied")
	}
	// Exactly B after the entry: nothing is cancelled.
	leaveFit := b.enter()
	if ctx1.Err() != nil {
		t.Fatal("an entry that fits (2 runs + 1 call = 3) cancelled a call")
	}
	leaveFit()
	if _, ok := b.tryAhead(cancel2); !ok {
		t.Fatal("call 2 denied")
	}
	// 2 runs + 2 calls > 3: the newest goes, the oldest stays.
	defer b.enter()()
	if !errors.Is(context.Cause(ctx2), errPreempted) || ctx1.Err() != nil {
		t.Fatalf("after one entry: newest %v, oldest %v; want the newest preempted only", context.Cause(ctx2), ctx1.Err())
	}
	// 3 runs + 1 uncancelled call > 3: the next not yet cancelled goes.
	defer b.enter()()
	if !errors.Is(context.Cause(ctx1), errPreempted) {
		t.Fatalf("after two entries: oldest %v; want it preempted", context.Cause(ctx1))
	}
	// 4 runs and no call left to cancel: the run still enters.
	defer b.enter()()
	if runs, calls := budgetState(b); runs != 4 || calls != 2 {
		t.Fatalf("runs %d, calls %d; want 4 runs and both cancelled calls still counted", runs, calls)
	}
}

// B3: a cancelled call counts until its own leave.
func TestChildBudgetCountsACancelledCallUntilItsLeave(t *testing.T) {
	b := NewChildBudget(2)
	defer b.enter()()
	ctx, cancel := causeCtx()
	defer cancel(nil)
	call, ok := b.tryAhead(cancel)
	if !ok {
		t.Fatal("call denied")
	}
	b.enter()() // preempts the call, then leaves
	if !errors.Is(context.Cause(ctx), errPreempted) {
		t.Fatal("the entry did not preempt the call")
	}
	if _, ok := b.tryAhead(cancel); ok {
		t.Fatal("granted while a cancelled call is still in flight")
	}
	call.leave()
	if _, ok := b.tryAhead(cancel); !ok {
		t.Fatal("denied after the cancelled call left")
	}
}

// B4: a run's leave and a call's leave each count once.
func TestChildBudgetLeavesAreIdempotent(t *testing.T) {
	b := NewChildBudget(5)
	keep := b.enter()
	defer keep()
	leave := b.enter()
	leave()
	leave()
	_, cancel := causeCtx()
	defer cancel(nil)
	first, _ := b.tryAhead(cancel)
	_, _ = b.tryAhead(cancel)
	first.leave()
	first.leave()
	if runs, calls := budgetState(b); runs != 1 || calls != 1 {
		t.Fatalf("runs %d, calls %d after double leaves; want 1, 1", runs, calls)
	}
}

// B5: an adopted call leaves the list and no entry cancels it; a call already
// cancelled stays counted until its leave.
func TestChildBudgetAdoptedCallIsNeverPreempted(t *testing.T) {
	b := NewChildBudget(2)
	defer b.enter()()
	ctx, cancel := causeCtx()
	defer cancel(nil)
	call, _ := b.tryAhead(cancel)
	b.adopt(call)
	if _, calls := budgetState(b); calls != 0 {
		t.Fatalf("calls %d after adoption; want 0", calls)
	}
	defer b.enter()()
	if ctx.Err() != nil {
		t.Fatal("an entry over the budget cancelled an adopted call")
	}
	call.leave() // the adopted call's own leave changes nothing
	if runs, calls := budgetState(b); runs != 2 || calls != 0 {
		t.Fatalf("runs %d, calls %d; want 2, 0", runs, calls)
	}

	c := NewChildBudget(2)
	defer c.enter()()
	ctx2, cancel2 := causeCtx()
	defer cancel2(nil)
	cancelled, _ := c.tryAhead(cancel2)
	defer c.enter()()
	if !errors.Is(context.Cause(ctx2), errPreempted) {
		t.Fatal("the entry did not preempt the call")
	}
	c.adopt(cancelled)
	if _, calls := budgetState(c); calls != 1 {
		t.Fatalf("calls %d after adopting a cancelled call; want it counted until its leave", calls)
	}
}

// budgetLookahead is a look-ahead over two ranges (K=2, C=1) whose range 0
// is the index's, done.
func budgetLookahead(budget *ChildBudget, locks func(string, time.Duration) Lock, canon canonicalFunc) *lookahead {
	pool, cancel := context.WithCancel(context.Background())
	ranges := sixPageRanges(2).Ranges
	a := &lookahead{pool: pool, cancel: cancel, canon: canon, ranges: ranges, parallel: 2,
		slots: SlotLock{Key: CanonicalLookaheadLease, Locks: locks, TTL: time.Minute, RenewEvery: time.Minute},
		count: 1, budget: budget, docID: "doc", started: make([]bool, len(ranges)), calls: make([]*canonicalCall, len(ranges))}
	a.started[0] = true
	return a
}

// countingCanon counts its calls and succeeds.
func countingCanon(n *atomic.Int32) canonicalFunc {
	return func(context.Context, int) (*visioncanonical.Result, []MetadataWrite, error) {
		n.Add(1)
		return &visioncanonical.Result{}, nil, nil
	}
}

// F1: a denied budget tries no slot, counts the denial and ends the fill (one
// ask per trigger).
func TestADeniedBudgetTriesNoSlot(t *testing.T) {
	b := NewChildBudget(1)
	defer b.enter()()
	var tries, calls atomic.Int32
	reg := newMemLocks()
	locks := func(key string, wait time.Duration) Lock {
		return hookLock{Lock: reg.lock(key, wait), acquire: func() { tries.Add(1) }, release: func() {}}
	}
	a := budgetLookahead(b, locks, countingCanon(&calls))
	defer func() {
		a.cancel()
		a.wg.Wait()
	}()
	returned := make(chan struct{})
	go func() {
		a.fill()
		close(returned)
	}()
	if !receive(returned) {
		t.Fatal("the fill never returned after a denial")
	}
	a.mu.Lock()
	defer a.mu.Unlock()
	if tries.Load() != 0 || a.noBudget != 1 || a.started[1] || calls.Load() != 0 {
		t.Fatalf("slot tries %d, denials %d, range 1 started %v, calls %d; want 0, 1, false, 0", tries.Load(), a.noBudget, a.started[1], calls.Load())
	}
}

// F2: a grant whose slot try fails (no free slot, a try error) leaves the
// budget.
func TestAGrantWithoutASlotLeavesTheBudget(t *testing.T) {
	for name, locks := range map[string]func(*memLocks) func(string, time.Duration) Lock{
		"no free slot": func(reg *memLocks) func(string, time.Duration) Lock {
			_, _ = reg.lock(CanonicalLookaheadLease, 0).AcquireWithin(context.Background())
			return reg.lock
		},
		"try error": func(*memLocks) func(string, time.Duration) Lock {
			return func(string, time.Duration) Lock { return failingLock{} }
		},
	} {
		t.Run(name, func(t *testing.T) {
			b := NewChildBudget(5)
			var calls atomic.Int32
			a := budgetLookahead(b, locks(newMemLocks()), countingCanon(&calls))
			a.fill()
			a.cancel()
			a.wg.Wait()
			if _, inFlight := budgetState(b); inFlight != 0 || a.noSlot+a.tryErrors != 1 || calls.Load() != 0 {
				t.Fatalf("calls in the budget %d, failed tries %d, canonical calls %d; want 0, 1, 0", inFlight, a.noSlot+a.tryErrors, calls.Load())
			}
		})
	}
}

// F3, F4: a grant whose slot came free after the range is no longer wanted
// (the head took it, or an origin was recorded) or after the pool ended
// releases the slot and leaves the budget.
func TestAGrantNoLongerWantedReleasesAndLeaves(t *testing.T) {
	for _, when := range []string{"the head took the range", "an origin was recorded", "the pool was cancelled"} {
		t.Run(when, func(t *testing.T) {
			b := NewChildBudget(5)
			reg := newMemLocks()
			tryEntered, resumeTry := make(chan struct{}), make(chan struct{})
			var tries atomic.Int32
			locks := func(key string, wait time.Duration) Lock {
				return blockingLock{Lock: reg.lock(key, wait), block: func() bool { return tries.Add(1) == 1 },
					until: func(ctx context.Context) error {
						close(tryEntered)
						if when == "the pool was cancelled" {
							<-ctx.Done()
							return ctx.Err()
						}
						<-resumeTry
						return nil
					}}
			}
			var calls atomic.Int32
			a := budgetLookahead(b, locks, countingCanon(&calls))
			returned := make(chan struct{})
			defer func() {
				open(resumeTry)
				a.cancel()
				receive(returned)
				a.wg.Wait()
			}()
			go func() {
				a.fill()
				close(returned)
			}()
			if !receive(tryEntered) {
				t.Fatal("no slot try")
			}
			switch when {
			case "the head took the range":
				a.mu.Lock()
				a.next = 1
				a.start(1, a.pool, nil, nil, nil, nil)
				a.mu.Unlock()
			case "an origin was recorded":
				a.mu.Lock()
				a.origin = errors.New("index process exited 1")
				a.mu.Unlock()
			case "the pool was cancelled":
				a.cancel()
			}
			open(resumeTry)
			if !receive(returned) {
				t.Fatal("the fill never returned")
			}
			a.wg.Wait()
			if _, inFlight := budgetState(b); inFlight != 0 || len(lookaheadHeld(reg)) > 0 || a.ahead != 0 {
				t.Fatalf("calls in the budget %d, slots held %v, look-ahead calls %d; want none", inFlight, lookaheadHeld(reg), a.ahead)
			}
		})
	}
}

// F5: a grant a run's entry preempted before its call started starts no
// child, releases the slot and leaves the budget.
func TestAGrantPreemptedBeforeItsStartStartsNoChild(t *testing.T) {
	b := NewChildBudget(2)
	defer b.enter()()
	reg := newMemLocks()
	tryEntered, resumeTry := make(chan struct{}), make(chan struct{})
	locks := func(key string, wait time.Duration) Lock {
		return hookLock{Lock: reg.lock(key, wait), release: func() {}, acquire: func() {
			open(tryEntered)
			<-resumeTry
		}}
	}
	var calls atomic.Int32
	a := budgetLookahead(b, locks, countingCanon(&calls))
	returned := make(chan struct{})
	defer func() {
		open(resumeTry)
		a.cancel()
		receive(returned)
		a.wg.Wait()
	}()
	go func() {
		a.fill()
		close(returned)
	}()
	if !receive(tryEntered) {
		t.Fatal("no slot try")
	}
	defer b.enter()() // 2 runs + 1 call > 2: the grant is preempted
	open(resumeTry)
	if !receive(returned) {
		t.Fatal("the fill never returned")
	}
	a.wg.Wait()
	if _, inFlight := budgetState(b); calls.Load() != 0 || inFlight != 0 || len(lookaheadHeld(reg)) > 0 || a.preempted != 1 || a.started[1] {
		t.Fatalf("canonical calls %d, calls in the budget %d, slots held %v, preempted %d, range 1 started %v; want 0, 0, none, 1, false",
			calls.Load(), inFlight, lookaheadHeld(reg), a.preempted, a.started[1])
	}
}

// lookaheadSummary is the run-end look-ahead log line's fields.
func lookaheadSummary(t *testing.T, logs *observer.ObservedLogs) map[string]any {
	t.Helper()
	entries := logs.FilterMessage("fork canonical look-ahead").All()
	if len(entries) != 1 {
		t.Fatalf("%d look-ahead summaries; want 1", len(entries))
	}
	return entries[0].ContextMap()
}

// sequentialOutput is the sequential run's output over n ranges.
func sequentialOutput(t *testing.T, n int) *Output {
	t.Helper()
	out, err := testRunner(&fakeSidecar{plan: sixPageRanges(n), canonical: recordedDocling(t)}, pipeStore(), &fakePurger{}).
		Run(context.Background(), testInput(), nil)
	if err != nil {
		t.Fatal(err)
	}
	return out
}

// canonicalStarts is how often range i's canonical call started.
func canonicalStarts(s *pipeSidecar, i int) int {
	n := 0
	for _, e := range s.snapshot() {
		if e == "canonical "+string(rune('0'+i)) {
			n++
		}
	}
	return n
}

// preemptRun is a run of two ranges (K=2, C=1, B=2) whose index of range 0
// waits for range 1's look-ahead and then enters a second run, which
// preempts it, and waits until that call returned. other is the second run's
// leave.
func preemptRun(t *testing.T) (sidecar *pipeSidecar, runner *Runner, reg *memLocks, other *func()) {
	reg = newMemLocks()
	sidecar = newPipe(t, 2, 2)
	runner = pipeRunner(sidecar, pipeStore(), reg.lock, 2, 1)
	runner.Children = NewChildBudget(2)
	leave := func() {}
	sidecar.index = func(ctx context.Context, i int) error {
		if i != 0 {
			return nil
		}
		if err := sidecar.await(ctx, "canonical 1"); err != nil {
			return err
		}
		leave = runner.Children.enter()
		return sidecar.await(ctx, "canonical 1 done")
	}
	return sidecar, runner, reg, &leave
}

// T1: a preempted look-ahead reruns as the head: the run succeeds with the
// rerun's result, the slot and the budget are released and the per-call
// directory is removed.
func TestAPreemptedLookaheadRerunsAsTheHead(t *testing.T) {
	previous := canonicalWorkRoot
	canonicalWorkRoot = t.TempDir()
	t.Cleanup(func() { canonicalWorkRoot = previous })
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	sidecar, runner, reg, other := preemptRun(t)
	var attempts atomic.Int32
	sidecar.canonical = func(ctx context.Context, i int) error {
		if err := os.MkdirAll(canonicalWorkdir(ledgerID("task-1", "log-1", i, sidecar.plan.Ranges[i])), 0o700); err != nil {
			return err
		}
		if i == 1 && attempts.Add(1) == 1 {
			return sidecar.blockUntilCancelled(ctx, i)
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
	if entries, err := os.ReadDir(canonicalWorkRoot); err != nil || len(entries) > 0 {
		t.Fatalf("left in the work root: %v (%v)", entries, err)
	}
	if held := lookaheadHeld(reg); len(held) > 0 {
		t.Fatalf("slots still held: %v", held)
	}
	if runs, calls := budgetState(runner.Children); runs != 1 || calls != 0 {
		t.Fatalf("budget runs %d, calls %d with the other run in; want 1, 0", runs, calls)
	}
	(*other)()
	if runs, _ := budgetState(runner.Children); runs != 0 {
		t.Fatalf("budget runs %d after both left", runs)
	}
	if got := lookaheadSummary(t, logs)["preempted"]; got != int64(1) {
		t.Fatalf("preempted logged %v; want 1", got)
	}
}

// T2: a preemption that lands after the child returned, at the object
// writes, reruns the range, which succeeds.
func TestAPreemptionAtTheObjectWritesReruns(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	reg := newMemLocks()
	sidecar := newPipe(t, 2, 2)
	runner := pipeRunner(sidecar, pipeStore(), reg.lock, 2, 1)
	runner.Children = NewChildBudget(2)
	var attempts atomic.Int32
	leave := func() {}
	sidecar.canonical = func(ctx context.Context, i int) error {
		if i == 1 && attempts.Add(1) == 1 {
			leave = runner.Children.enter() // the child succeeds; its writes see the cancel
		}
		return nil
	}
	sidecar.index = func(ctx context.Context, i int) error {
		if i == 0 {
			return sidecar.await(ctx, "canonical 1 done")
		}
		return nil
	}
	out, err := runner.Run(context.Background(), testInput(), nil)
	defer func() { leave() }()
	if err != nil {
		t.Fatal(err)
	}
	if want := sequentialOutput(t, 2); !reflect.DeepEqual(out, want) || canonicalStarts(sidecar, 1) != 2 {
		t.Fatalf("output %+v, range 1 started %d times; want the sequential output and one rerun", out, canonicalStarts(sidecar, 1))
	}
	if got := lookaheadSummary(t, logs)["preempted"]; got != int64(1) || len(lookaheadHeld(reg)) > 0 {
		t.Fatalf("preempted logged %v, slots held %v; want 1, none", got, lookaheadHeld(reg))
	}
}

// T3: a call that finished before an entry's cancel (which lands while its
// slot is released) keeps its result: no rerun.
func TestACallFinishedBeforeThePreemptKeepsItsResult(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	reg := newMemLocks()
	sidecar := newPipe(t, 2, 2)
	var runner *Runner
	leave := func() {}
	var cancelledSeen atomic.Bool
	locks := func(key string, wait time.Duration) Lock {
		return hookLock{Lock: reg.lock(key, wait), acquire: func() {}, release: func() {
			leave = runner.Children.enter()
			runner.Children.mu.Lock()
			cancelledSeen.Store(len(runner.Children.calls) == 1 && runner.Children.calls[0].cancelled)
			runner.Children.mu.Unlock()
			sidecar.mu.Lock()
			sidecar.trace = append(sidecar.trace, "slot release entered")
			sidecar.mu.Unlock()
		}}
	}
	runner = pipeRunner(sidecar, pipeStore(), locks, 2, 1)
	runner.Children = NewChildBudget(2)
	sidecar.index = func(ctx context.Context, i int) error {
		if i == 0 {
			return sidecar.await(ctx, "slot release entered")
		}
		return nil
	}
	out, err := runner.Run(context.Background(), testInput(), nil)
	defer func() { leave() }()
	if err != nil {
		t.Fatal(err)
	}
	if !cancelledSeen.Load() {
		t.Fatal("the entry did not cancel the finished call (the pin's premise)")
	}
	if want := sequentialOutput(t, 2); !reflect.DeepEqual(out, want) || canonicalStarts(sidecar, 1) != 1 {
		t.Fatalf("output %+v, range 1 started %d times; want the sequential output and no rerun", out, canonicalStarts(sidecar, 1))
	}
	if got := lookaheadSummary(t, logs)["preempted"]; got != int64(0) {
		t.Fatalf("preempted logged %v; want 0", got)
	}
}

// gatedPreempt is a look-ahead over two ranges whose range 1 look-ahead call
// signals entered, waits for its context's end, signals cancelled and returns
// the bare cancellation once returnGate opens; later calls of range 1
// succeed. attempts counts range 1's calls.
type gatedPreempt struct {
	a                              *lookahead
	budget                         *ChildBudget
	entered, cancelled, returnGate chan struct{}
	attempts                       atomic.Int32
	leaveRun                       func()
}

func newGatedPreempt(locks func(*gatedPreempt) func(string, time.Duration) Lock) *gatedPreempt {
	g := &gatedPreempt{budget: NewChildBudget(2), entered: make(chan struct{}), cancelled: make(chan struct{}), returnGate: make(chan struct{})}
	g.leaveRun = g.budget.enter()
	g.a = budgetLookahead(g.budget, locks(g), func(ctx context.Context, i int) (*visioncanonical.Result, []MetadataWrite, error) {
		if i == 1 && g.attempts.Add(1) == 1 {
			close(g.entered)
			select {
			case <-ctx.Done():
			case <-time.After(pipeWait):
			}
			close(g.cancelled)
			<-g.returnGate
			return nil, nil, errors.Join(errors.New("canonical"), ctx.Err())
		}
		return &visioncanonical.Result{}, nil, nil
	})
	return g
}

func (g *gatedPreempt) close() {
	open(g.returnGate)
	g.a.cancel()
	g.a.wg.Wait()
	g.leaveRun()
}

// T4: an origin recorded after the preempted call returned (while its slot is
// released) and before take re-reads is returned: no rerun.
func TestAnOriginAfterThePreemptIsReturnedWithoutARerun(t *testing.T) {
	errOrigin := errors.New("index process exited 1")
	g := newGatedPreempt(func(g *gatedPreempt) func(string, time.Duration) Lock {
		reg := newMemLocks()
		return func(key string, wait time.Duration) Lock {
			return hookLock{Lock: reg.lock(key, wait), acquire: func() {}, release: func() { g.a.fail(errOrigin) }}
		}
	})
	defer g.close()
	a := g.a
	a.fill()
	if !receive(g.entered) {
		t.Fatal("the look-ahead never started")
	}
	defer g.budget.enter()()
	if !receive(g.cancelled) {
		t.Fatal("the entry never preempted the look-ahead")
	}
	result := make(chan error, 1)
	go func() {
		_, _, err := a.take(1)
		result <- err
	}()
	// take waits on the call (it set the position and took the call).
	if !eventually(func() bool { a.mu.Lock(); defer a.mu.Unlock(); return a.next == 1 && a.calls[1] == nil }) {
		t.Fatal("take never waited on the call")
	}
	open(g.returnGate)
	select {
	case err := <-result:
		if !errors.Is(err, errOrigin) || g.attempts.Load() != 1 {
			t.Fatalf("take: %v after %d calls of range 1; want the origin and no rerun", err, g.attempts.Load())
		}
	case <-time.After(pipeWait):
		t.Fatal("take never returned")
	}
}

// T8: a preempted call whose pool was cancelled before it returned is an
// ordinary cancelled call (the pool cancel's error), never a preemption.
func TestAPoolCancelIsNeverReadAsAPreemption(t *testing.T) {
	g := newGatedPreempt(func(*gatedPreempt) func(string, time.Duration) Lock { return newMemLocks().lock })
	defer g.close()
	a := g.a
	a.fill()
	if !receive(g.entered) {
		t.Fatal("the look-ahead never started")
	}
	defer g.budget.enter()()
	if !receive(g.cancelled) {
		t.Fatal("the entry never preempted the look-ahead")
	}
	a.cancel() // the run's context ended
	open(g.returnGate)
	result := make(chan error, 1)
	go func() {
		_, _, err := a.take(1)
		result <- err
	}()
	select {
	case err := <-result:
		a.mu.Lock()
		preempted := a.preempted
		a.mu.Unlock()
		if err == nil || g.attempts.Load() != 1 || preempted != 0 {
			t.Fatalf("take: %v after %d calls of range 1, preempted %d; want an error, no rerun, 0", err, g.attempts.Load(), preempted)
		}
	case <-time.After(pipeWait):
		t.Fatal("take never returned")
	}
}

// T5: a rerun that fails is the origin, never a preemption: take returns it,
// so no Step reports the range.
func TestAFailedRerunIsTheOrigin(t *testing.T) {
	errCanonical := errors.New("canonical process exited 1")
	sidecar, runner, _, other := preemptRun(t)
	var attempts atomic.Int32
	sidecar.canonical = func(ctx context.Context, i int) error {
		if i != 1 {
			return nil
		}
		if attempts.Add(1) == 1 {
			return sidecar.blockUntilCancelled(ctx, i)
		}
		return errCanonical
	}
	progress := &recordedProgress{}
	_, err := runner.Run(context.Background(), testInput(), progress)
	(*other)()
	if !errors.Is(err, errCanonical) || !strings.Contains(err.Error(), "range 6-12") || attempts.Load() != 2 {
		t.Fatalf("err = %v after %d calls of range 1; want the rerun's error of range 6-12 after 2", err, attempts.Load())
	}
	if steps := fmt.Sprint(progress.steps); strings.Contains(steps, "canonical 6-12") {
		t.Fatalf("steps %s report the failed range", steps)
	}
}

// T6: an error that is no cancellation, racing a preemption, is the origin:
// no rerun.
func TestAnIndependentErrorRacingAPreemptIsTheOrigin(t *testing.T) {
	errStore := errors.New("object store refused the write")
	sidecar, runner, _, other := preemptRun(t)
	var attempts atomic.Int32
	sidecar.canonical = func(ctx context.Context, i int) error {
		if i != 1 {
			return nil
		}
		if attempts.Add(1) == 1 {
			_ = sidecar.blockUntilCancelled(ctx, i)
			return errStore
		}
		return nil
	}
	_, err := runner.Run(context.Background(), testInput(), nil)
	(*other)()
	if !errors.Is(err, errStore) || attempts.Load() != 1 || len(sidecar.timedOut) > 0 {
		t.Fatalf("err = %v after %d calls of range 1, timed out %v; want the store error and no rerun", err, attempts.Load(), sidecar.timedOut)
	}
}

// T7: a look-ahead call the index waits on is adopted: a run entering over
// the budget afterwards does not preempt it.
func TestAnAdoptedLookaheadIsNeverPreempted(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	sidecar := newPipe(t, 2, 2)
	runner := pipeRunner(sidecar, pipeStore(), newMemLocks().lock, 2, 1)
	runner.Children = NewChildBudget(2)
	gate := make(chan struct{})
	var attempts atomic.Int32
	sidecar.canonical = func(ctx context.Context, i int) error {
		if i != 1 {
			return nil
		}
		attempts.Add(1)
		select {
		case <-gate:
			return nil
		case <-ctx.Done():
			return ctx.Err()
		case <-time.After(pipeWait):
			return errors.New("the gate never opened")
		}
	}
	result := make(chan error, 1)
	go func() {
		_, err := runner.Run(context.Background(), testInput(), nil)
		result <- err
	}()
	// Range 1's look-ahead started and then left the list: take adopted it.
	adopted := eventually(func() bool {
		_, calls := budgetState(runner.Children)
		return canonicalStarts(sidecar, 1) == 1 && calls == 0
	})
	leave := func() {}
	if adopted {
		leave = runner.Children.enter()
	}
	open(gate)
	var err error
	select {
	case err = <-result:
	case <-time.After(pipeWait):
		t.Fatal("the run never returned")
	}
	leave()
	if !adopted {
		t.Fatal("take never adopted the look-ahead call")
	}
	if err != nil || attempts.Load() != 1 {
		t.Fatalf("err = %v after %d calls of range 1; want success without a rerun", err, attempts.Load())
	}
	if got := lookaheadSummary(t, logs)["preempted"]; got != int64(0) {
		t.Fatalf("preempted logged %v; want 0", got)
	}
}

// R-enter: every run counts in the budget while its canonical calls run,
// sequential ones included, and leaves it when it returns.
func TestEveryRunEntersTheChildBudget(t *testing.T) {
	for name, kc := range map[string][2]int{"sequential": {1, 0}, "look-ahead": {2, 1}} {
		t.Run(name, func(t *testing.T) {
			sidecar := newPipe(t, 2, 0)
			runner := pipeRunner(sidecar, pipeStore(), newMemLocks().lock, kc[0], kc[1])
			var seen []int
			sidecar.canonical = func(context.Context, int) error {
				runs, _ := budgetState(runner.Children)
				sidecar.mu.Lock()
				seen = append(seen, runs)
				sidecar.mu.Unlock()
				return nil
			}
			if _, err := runner.Run(context.Background(), testInput(), nil); err != nil {
				t.Fatal(err)
			}
			runs, _ := budgetState(runner.Children)
			if !reflect.DeepEqual(seen, []int{1, 1}) || runs != 0 {
				t.Fatalf("runs seen by the canonical calls %v, after the run %d; want [1 1] and 0", seen, runs)
			}
		})
	}
}

// R-stop: a run's leave runs after ahead.stop: a look-ahead child the run's
// end kills still sees the run counted while it returns.
func TestARunLeavesTheBudgetAfterItsLookaheadIsReaped(t *testing.T) {
	errIndex := errors.New("index process exited 1")
	sidecar := newPipe(t, 2, 2)
	runner := pipeRunner(sidecar, pipeStore(), newMemLocks().lock, 2, 1)
	seen := -1
	sidecar.canonical = func(ctx context.Context, i int) error {
		if i != 1 {
			return nil
		}
		err := sidecar.blockUntilCancelled(ctx, i)
		runs, _ := budgetState(runner.Children)
		sidecar.mu.Lock()
		seen = runs
		sidecar.mu.Unlock()
		return err
	}
	sidecar.index = func(ctx context.Context, i int) error {
		if err := sidecar.await(ctx, "canonical 1"); err != nil {
			return err
		}
		return errIndex
	}
	_, err := runner.Run(context.Background(), testInput(), nil)
	runs, _ := budgetState(runner.Children)
	sidecar.mu.Lock()
	defer sidecar.mu.Unlock()
	if !errors.Is(err, errIndex) || seen != 1 || runs != 0 || len(sidecar.timedOut) > 0 {
		t.Fatalf("err = %v, runs seen by the killed look-ahead %d, after the run %d, timed out %v; want the index error, 1, 0",
			err, seen, runs, sidecar.timedOut)
	}
}
