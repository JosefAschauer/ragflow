package forkrun

import (
	"context"
	"errors"
	"reflect"
	"testing"
	"time"

	"go.uber.org/zap"
	"go.uber.org/zap/zaptest/observer"
)

// Pins of the child exclusion alone (p5_u2_exclusive_large_design.md E1):
// shared holders overlap, an exclusive waits for them and blocks new shared
// takes, a cancelled pending exclusive clears that, the owner's token passes,
// and a wait ends with the caller's context.

// exclusionWait bounds every wait of these pins; a wait that runs out fails
// the test instead of hanging on a lock that ignores its context.
const exclusionWait = 5 * time.Second

// settle is how long a take that must not proceed is watched.
const settle = 100 * time.Millisecond

// state reports the lock's state: shared holders, whether an exclusive is
// held, pending exclusives.
func (e *ChildExclusion) state() (shared int, exclusive bool, pending int) {
	e.mu.Lock()
	defer e.mu.Unlock()
	return len(e.holders), e.owner != nil, len(e.pending)
}

// sharedTake runs Shared in a goroutine; done carries its outcome.
type sharedTake struct {
	done    chan struct{}
	release func()
	err     error
}

func takeShared(e *ChildExclusion, ctx context.Context, kind, docID string) *sharedTake {
	t := &sharedTake{done: make(chan struct{})}
	go func() {
		defer close(t.done)
		t.release, t.err = e.Shared(ctx, kind, docID)
	}()
	return t
}

type exclusiveTake struct {
	done    chan struct{}
	ctx     context.Context
	release func()
	err     error
}

func takeExclusive(e *ChildExclusion, ctx context.Context, docID string) *exclusiveTake {
	t := &exclusiveTake{done: make(chan struct{})}
	go func() {
		defer close(t.done)
		t.ctx, t.release, t.err = e.Exclusive(ctx, docID)
	}()
	return t
}

// returned reports whether done closed within exclusionWait.
func returned(done <-chan struct{}) bool {
	select {
	case <-done:
		return true
	case <-time.After(exclusionWait):
		return false
	}
}

// stillWaiting reports whether done is still open after settle.
func stillWaiting(done <-chan struct{}) bool {
	select {
	case <-done:
		return false
	case <-time.After(settle):
		return true
	}
}

func logLines(logs *observer.ObservedLogs, msg string) []observer.LoggedEntry {
	return logs.FilterMessage(msg).All()
}

// The lock's two Info lines: a shared take waiting behind the large run, and
// an exclusive take waiting for the children in flight.
const (
	waitLine  = "fork profile: child waits for the exclusive large run"
	drainLine = "fork profile: large run waits for children to return"
)

// awaitLogs waits until logs holds n lines with msg: a waiter's arrival at
// the lock is confirmed before its blocking is asserted.
func awaitLogs(t *testing.T, logs *observer.ObservedLogs, msg string, n int) {
	t.Helper()
	for deadline := time.Now().Add(exclusionWait); time.Now().Before(deadline); time.Sleep(time.Millisecond) {
		if logs.FilterMessage(msg).Len() >= n {
			return
		}
	}
	t.Fatalf("%d %q lines never logged: the waiter never arrived", n, msg)
}

// E1 shared/shared: two shared holders overlap.
func TestChildExclusionSharedHoldersOverlap(t *testing.T) {
	e := NewChildExclusion()
	a := takeShared(e, context.Background(), "plan", "doc-a")
	b := takeShared(e, context.Background(), "canonical", "doc-b")
	if !returned(a.done) || !returned(b.done) || a.err != nil || b.err != nil {
		t.Fatalf("shared takes: %v, %v; want both held at once", a.err, b.err)
	}
	if shared, exclusive, pending := e.state(); shared != 2 || exclusive || pending != 0 {
		t.Fatalf("holders %d, exclusive %v, pending %d; want 2, false, 0", shared, exclusive, pending)
	}
	a.release()
	b.release()
	b.release() // idempotent
	if shared, _, _ := e.state(); shared != 0 {
		t.Fatalf("holders %d after release; want 0", shared)
	}
}

// E1 exclusive waits for holders: taken only after every shared holder
// released; the drain count is logged.
func TestChildExclusionExclusiveWaitsForEveryHolder(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	e := NewChildExclusion()
	releaseA, errA := e.Shared(context.Background(), "plan", "doc-a")
	releaseB, errB := e.Shared(context.Background(), "index", "doc-b")
	if errA != nil || errB != nil {
		t.Fatalf("shared takes: %v, %v", errA, errB)
	}
	x := takeExclusive(e, context.Background(), "large")
	awaitLogs(t, logs, drainLine, 1)
	if !stillWaiting(x.done) {
		t.Fatal("exclusive taken beside two shared holders")
	}
	releaseA()
	if !stillWaiting(x.done) {
		t.Fatal("exclusive taken beside one shared holder")
	}
	releaseB()
	if !returned(x.done) || x.err != nil {
		t.Fatalf("exclusive: %v; want taken after the last holder released", x.err)
	}
	if shared, exclusive, pending := e.state(); shared != 0 || !exclusive || pending != 0 {
		t.Fatalf("holders %d, exclusive %v, pending %d; want 0, true, 0", shared, exclusive, pending)
	}
	drain := logLines(logs, "fork profile: large run waits for children to return")
	if len(drain) != 1 {
		t.Fatalf("drain lines %d; want one", len(drain))
	}
	fields := drain[0].ContextMap()
	if fields["doc_id"] != "large" || fields["children"] != int64(2) || !reflect.DeepEqual(fields["kinds"], []any{"plan", "index"}) {
		t.Fatalf("drain line fields %v; want doc_id large, children 2, kinds [plan index]", fields)
	}
	x.release()
	if _, exclusive, _ := e.state(); exclusive {
		t.Fatal("exclusive still held after release")
	}
}

// E1 writer preference: a shared take after a pending exclusive waits, even
// with other holders in flight, and proceeds once the exclusive released.
func TestChildExclusionPendingExclusiveBlocksNewSharedTakes(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	e := NewChildExclusion()
	a := takeShared(e, context.Background(), "plan", "doc-a")
	if !returned(a.done) {
		t.Fatal("shared take never returned")
	}
	x := takeExclusive(e, context.Background(), "large")
	awaitLogs(t, logs, drainLine, 1)
	if !stillWaiting(x.done) {
		t.Fatal("exclusive taken beside a shared holder")
	}
	c := takeShared(e, context.Background(), "canonical", "doc-c")
	awaitLogs(t, logs, waitLine, 1)
	if !stillWaiting(c.done) {
		t.Fatal("a shared take passed a pending exclusive")
	}
	a.release()
	if !returned(x.done) || x.err != nil {
		t.Fatalf("exclusive: %v; want taken once the holder released", x.err)
	}
	if !stillWaiting(c.done) {
		t.Fatal("a shared take passed a held exclusive")
	}
	x.release()
	if !returned(c.done) || c.err != nil {
		t.Fatalf("shared after the exclusive: %v; want taken", c.err)
	}
	c.release()
}

// E1 pending exclusive cancelled: after its context is cancelled, a new
// shared take proceeds at once beside the holder that blocked it.
func TestChildExclusionCancelledPendingExclusiveClearsThePreference(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	e := NewChildExclusion()
	a := takeShared(e, context.Background(), "plan", "doc-a")
	if !returned(a.done) {
		t.Fatal("shared take never returned")
	}
	ctx, cancel := context.WithCancel(context.Background())
	x := takeExclusive(e, ctx, "large")
	awaitLogs(t, logs, drainLine, 1)
	if !stillWaiting(x.done) {
		t.Fatal("exclusive taken beside a shared holder")
	}
	cancel()
	if !returned(x.done) || !errors.Is(x.err, context.Canceled) {
		t.Fatalf("cancelled exclusive: %v; want the context error", x.err)
	}
	c := takeShared(e, context.Background(), "canonical", "doc-c")
	if !returned(c.done) || c.err != nil {
		t.Fatalf("shared after the cancelled exclusive: %v; want taken at once", c.err)
	}
	if shared, exclusive, pending := e.state(); shared != 2 || exclusive || pending != 0 {
		t.Fatalf("holders %d, exclusive %v, pending %d; want 2, false, 0", shared, exclusive, pending)
	}
}

// E1 holder token: a shared take under the exclusive owner's context passes;
// one under another context, or under a released owner's, waits.
func TestChildExclusionOwnerTokenPasses(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	e := NewChildExclusion()
	stale, staleRelease, err := e.Exclusive(context.Background(), "earlier")
	if err != nil {
		t.Fatal(err)
	}
	staleRelease()
	x := takeExclusive(e, context.Background(), "large")
	if !returned(x.done) || x.err != nil {
		t.Fatalf("exclusive: %v", x.err)
	}
	own := takeShared(e, x.ctx, "plan", "large")
	if !returned(own.done) || own.err != nil {
		t.Fatalf("shared under the owner's token: %v; want passed", own.err)
	}
	own.release()
	other := takeShared(e, context.Background(), "plan", "doc-o")
	staleTake := takeShared(e, stale, "plan", "earlier")
	awaitLogs(t, logs, waitLine, 2)
	if !stillWaiting(other.done) || !stillWaiting(staleTake.done) {
		t.Fatal("a shared take without the owner's token passed the exclusive")
	}
	x.release()
	if !returned(other.done) || !returned(staleTake.done) || other.err != nil || staleTake.err != nil {
		t.Fatalf("shared takes after the release: %v, %v", other.err, staleTake.err)
	}
}

// E1 wait + stop: a wait ended by a plain cancel returns the context error,
// not a lost lease; a cancel with another cause (a preempted look-ahead)
// keeps the context error with that cause.
func TestChildExclusionWaitReturnsTheContextError(t *testing.T) {
	for name, cause := range map[string]error{"stop": nil, "preempted": errPreempted} {
		t.Run(name, func(t *testing.T) {
			logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
			e := NewChildExclusion()
			_, release, err := e.Exclusive(context.Background(), "large")
			if err != nil {
				t.Fatal(err)
			}
			defer release()
			ctx, cancel := context.WithCancelCause(context.Background())
			s := takeShared(e, ctx, "plan", "doc-s")
			awaitLogs(t, logs, waitLine, 1)
			if !stillWaiting(s.done) {
				t.Fatal("a shared take passed the exclusive")
			}
			cancel(cause)
			if !returned(s.done) || !errors.Is(s.err, context.Canceled) || LeaseLost(ctx, s.err) {
				t.Fatalf("err = %v; want context.Canceled, no lost lease", s.err)
			}
			if cause != nil && !errors.Is(s.err, cause) {
				t.Fatalf("err = %v; want the cause %v in the chain", s.err, cause)
			}
			if shared, _, _ := e.state(); shared != 0 {
				t.Fatalf("holders %d after a cancelled wait; want 0", shared)
			}
		})
	}
}

// E1 wait + lapsed lease: a wait ended by a lost lease returns errLeaseLost
// from the lock itself, without context.Canceled in the chain; for a shared
// and for an exclusive wait.
func TestChildExclusionWaitReturnsALostLease(t *testing.T) {
	t.Run("shared", func(t *testing.T) {
		logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
		e := NewChildExclusion()
		_, release, err := e.Exclusive(context.Background(), "large")
		if err != nil {
			t.Fatal(err)
		}
		defer release()
		ctx, cancel := context.WithCancelCause(context.Background())
		s := takeShared(e, ctx, "plan", "doc-s")
		awaitLogs(t, logs, waitLine, 1)
		if !stillWaiting(s.done) {
			t.Fatal("a shared take passed the exclusive")
		}
		cancel(errLeaseLost)
		if !returned(s.done) || !errors.Is(s.err, errLeaseLost) || errors.Is(s.err, context.Canceled) {
			t.Fatalf("err = %v; want errLeaseLost without context.Canceled", s.err)
		}
	})
	t.Run("exclusive", func(t *testing.T) {
		logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
		e := NewChildExclusion()
		release, err := e.Shared(context.Background(), "plan", "doc-a")
		if err != nil {
			t.Fatal(err)
		}
		defer release()
		ctx, cancel := context.WithCancelCause(context.Background())
		x := takeExclusive(e, ctx, "large")
		awaitLogs(t, logs, drainLine, 1)
		if !stillWaiting(x.done) {
			t.Fatal("exclusive taken beside a shared holder")
		}
		cancel(errLeaseLost)
		if !returned(x.done) || !errors.Is(x.err, errLeaseLost) || errors.Is(x.err, context.Canceled) {
			t.Fatalf("err = %v; want errLeaseLost without context.Canceled", x.err)
		}
		if _, _, pending := e.state(); pending != 0 {
			t.Fatalf("pending %d after the lost lease; want 0", pending)
		}
	})
}
