package forkrun

import (
	"context"
	"errors"
	"os"
	"reflect"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"go.uber.org/zap"
	"go.uber.org/zap/zaptest/observer"

	"ragflow/internal/entity"
	"ragflow/internal/visioncanonical"
)

// Pins of the child admission alone (p5_u2_fewer_workers_design.md v3.2,
// section 7): the E1 pins of the exclusive design carry over (warm takes
// overlap, a cold take waits for every reservation in flight and blocks new
// takes, a cancelled pending cold take clears that, a wait ends with the
// caller's context), plus the cold/warm, tryOnce, reservation, progress
// rule, release step, no-progress, run-end, clock, R4 and kill cells.

// exclusionWait bounds every wait of these pins; a wait that runs out fails
// the test instead of hanging on a queue that ignores its context.
const exclusionWait = 5 * time.Second

// settle is how long a take that must not proceed is watched.
const settle = 100 * time.Millisecond

const gib = 1 << 30

// permissiveAdmission is an admission whose fake signal has room for
// anything, for runners and entries whose pins are elsewhere: a cold kind
// still runs alone, nothing ever waits for headroom.
func permissiveAdmission() *ChildAdmission {
	a, err := NewChildAdmission(&fakeSignal{reading: MemReading{Limit: 1 << 50, Used: 1 << 20, TmpAvail: 1 << 40, Tasks: 1, HostAvail: 1 << 50}},
		10*time.Millisecond, 20*time.Millisecond)
	if err != nil {
		panic(err)
	}
	a.live = func() int64 { return 1 << 20 }
	a.foreign = func() int64 { return 0 }
	a.gc = func() {}
	return a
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

// awaitLogs waits until logs holds n lines with msg: a waiter's arrival at
// the queue is confirmed before its blocking is asserted.
func awaitLogs(t *testing.T, logs *observer.ObservedLogs, msg string, n int) {
	t.Helper()
	for deadline := time.Now().Add(exclusionWait); time.Now().Before(deadline); time.Sleep(time.Millisecond) {
		if logs.FilterMessage(msg).Len() >= n {
			return
		}
	}
	t.Fatalf("%d %q lines never logged: the waiter never arrived", n, msg)
}

// testAdmission is an admission over a fake signal with a fake runtime: live
// bytes, one own task, and a GC step that applies what the test queued for
// it (gcDrop) to the signal's U.
type testAdmission struct {
	*ChildAdmission
	signal *fakeSignal
	live   atomic.Int64
	gcs    atomic.Int32
	// gcDrop is subtracted from U by the next GC step; foreignCount is what
	// the foreign-process count returns.
	gcDrop       atomic.Int64
	foreignCount atomic.Int64
}

func newTestAdmission(t *testing.T, limit, used int64) *testAdmission {
	t.Helper()
	signal := &fakeSignal{reading: MemReading{Limit: limit, Used: used, TmpAvail: 1 << 40, Tasks: 1, HostAvail: 1 << 50}}
	a, err := NewChildAdmission(signal, 10*time.Millisecond, 20*time.Millisecond)
	if err != nil {
		t.Fatal(err)
	}
	ta := &testAdmission{ChildAdmission: a, signal: signal}
	a.live = ta.live.Load
	a.foreign = ta.foreignCount.Load
	a.gc = func() {
		ta.gcs.Add(1)
		if drop := ta.gcDrop.Swap(0); drop != 0 {
			signal.set(func(r *MemReading) { r.Used -= drop })
		}
	}
	t.Cleanup(func() {
		a.mu.Lock()
		defer a.mu.Unlock()
		if a.clockStop != nil {
			close(a.clockStop)
			a.clockStop = nil
		}
	})
	return ta
}

// warm seeds the record so kind is warm at n with est.
func (ta *testAdmission) warm(kind string, n, est int64) { ta.record.observe(kind, n, est, 0) }

// state reports the queue: reservations in flight, queued wait takes,
// pending cold takes.
func (a *ChildAdmission) state() (inflight, waiting, pending int) {
	a.mu.Lock()
	defer a.mu.Unlock()
	return len(a.inflight), len(a.waiters), len(a.pending)
}

// admitTake runs Admit in a goroutine; done carries its outcome.
type admitTake struct {
	done  chan struct{}
	grant *ChildGrant
	err   error
}

func admitAsync(a *ChildAdmission, ctx context.Context, take childTake) *admitTake {
	t := &admitTake{done: make(chan struct{})}
	go func() {
		defer close(t.done)
		t.grant, t.err = a.Admit(ctx, take)
	}()
	return t
}

func warmTake(kind, doc string, n int64) childTake {
	return childTake{Kind: kind, DocID: doc, N: n, Durable: true}
}

// payloadOf is a Payload whose Release drops its bytes from the signal's U
// and whose Restore adds them back, both recorded in order.
func payloadOf(ta *testAdmission, events *[]string, mu *sync.Mutex, name string, bytes int64) *Payload {
	return &Payload{Bytes: bytes,
		Release: func() {
			mu.Lock()
			defer mu.Unlock()
			*events = append(*events, "release "+name)
			ta.signal.set(func(r *MemReading) { r.Used -= bytes })
		},
		Restore: func(context.Context) error {
			mu.Lock()
			defer mu.Unlock()
			*events = append(*events, "restore "+name)
			ta.signal.set(func(r *MemReading) { r.Used += bytes })
			return nil
		}}
}

// nil admission: every take fails before its child.
func TestAdmissionNilRefuses(t *testing.T) {
	var a *ChildAdmission
	if _, err := a.Admit(context.Background(), warmTake("plan", "d", 1)); !errors.Is(err, errNoChildExclusion) {
		t.Fatalf("err = %v", err)
	}
	if err := a.Check("plan", "d", 1, 0, 0, true); !errors.Is(err, errNoChildExclusion) {
		t.Fatalf("check err = %v", err)
	}
	a.RunEnded()
}

// warm fit / no fit cell and E1 shared/shared: two warm takes that fit are in
// flight at once; a third that does not fit is queued and admitted by a
// release.
func TestAdmissionWarmTakesOverlapAndQueueOnTheFit(t *testing.T) {
	ta := newTestAdmission(t, 10*gib, 2*gib)
	ta.warm("canonical", 100, 3*gib)
	a := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "a", 100))
	b := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "b", 100))
	if !returned(a.done) || !returned(b.done) || a.err != nil || b.err != nil {
		t.Fatalf("warm takes: %v, %v; want both admitted (2 + 3 + 3 <= 10)", a.err, b.err)
	}
	c := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "c", 100))
	if !stillWaiting(c.done) {
		t.Fatal("a third 3 GiB take fit beside 2 + 3 + 3")
	}
	if inflight, waiting, _ := ta.state(); inflight != 2 || waiting != 1 {
		t.Fatalf("in flight %d, waiting %d; want 2, 1", inflight, waiting)
	}
	a.grant.Release()
	if !returned(c.done) || c.err != nil {
		t.Fatalf("queued take after a release: %v; want admitted", c.err)
	}
	b.grant.Release()
	c.grant.Release()
	c.grant.Release() // idempotent
	if inflight, waiting, pending := ta.state(); inflight != 0 || waiting != 0 || pending != 0 {
		t.Fatalf("in flight %d, waiting %d, pending %d after the releases; want nothing", inflight, waiting, pending)
	}
}

// cold take cell and E1 exclusive waits for holders, writer preference: a
// cold take waits for every reservation in flight (the drain is logged), a
// warm take arriving meanwhile waits behind it, the cold child runs alone
// from Admit to its release, and the warm take is admitted then.
func TestAdmissionColdTakeRunsAloneAndBlocksNewTakes(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	ta := newTestAdmission(t, 10*gib, 1*gib)
	ta.warm("canonical", 100, 1*gib)
	a := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "a", 100))
	if !returned(a.done) || a.err != nil {
		t.Fatal(a.err)
	}
	cold := admitAsync(ta.ChildAdmission, context.Background(), warmTake("index", "large", 500))
	awaitLogs(t, logs, admissionColdLine, 1)
	if !stillWaiting(cold.done) {
		t.Fatal("a cold take ran beside a reservation in flight")
	}
	if fields := logLines(logs, admissionColdLine)[0].ContextMap(); fields["kind"] != "index" || fields["doc_id"] != "large" || fields["in_flight"] != int64(1) {
		t.Fatalf("cold line fields %v", fields)
	}
	b := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "b", 100))
	awaitLogs(t, logs, admissionWaitLine, 2)
	if !stillWaiting(b.done) {
		t.Fatal("a warm take passed a pending cold take")
	}
	a.grant.Release()
	if !returned(cold.done) || cold.err != nil {
		t.Fatalf("cold take after the drain: %v; want admitted", cold.err)
	}
	if !stillWaiting(b.done) {
		t.Fatal("a warm take ran beside the cold child")
	}
	if inflight, waiting, pending := ta.state(); inflight != 1 || waiting != 1 || pending != 0 {
		t.Fatalf("in flight %d, waiting %d, pending %d; want the cold child alone, the warm take queued", inflight, waiting, pending)
	}
	cold.grant.Release()
	if !returned(b.done) || b.err != nil {
		t.Fatalf("warm take after the cold release: %v; want admitted", b.err)
	}
	b.grant.Release()
	if fields := logLines(logs, admissionAdmitLine)[1].ContextMap(); fields["cold"] != true || fields["mode"] != "wait" || fields["doc_id"] != "large" {
		t.Fatalf("admit line fields %v; want the cold admission", fields)
	}
}

// cold take cell: two cold takes serialise in arrival order.
func TestAdmissionTwoColdTakesSerialise(t *testing.T) {
	ta := newTestAdmission(t, 10*gib, 1*gib)
	first := admitAsync(ta.ChildAdmission, context.Background(), warmTake("plan", "a", 1))
	if !returned(first.done) || first.err != nil {
		t.Fatal(first.err)
	}
	second := admitAsync(ta.ChildAdmission, context.Background(), warmTake("plan", "b", 2))
	if !stillWaiting(second.done) {
		t.Fatal("two cold children at once")
	}
	first.grant.Release()
	if !returned(second.done) || second.err != nil {
		t.Fatalf("second cold take: %v", second.err)
	}
	second.grant.Release()
}

// cold behind queued warm takes cell: a cold take arriving behind queued
// warm takes runs first once the reservations in flight drain; the warm head
// keeps its position among the warm takes and is admitted after the cold
// child's release when it fits.
func TestAdmissionColdTakeRunsBeforeQueuedWarmTakes(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	ta := newTestAdmission(t, 10*gib, 2*gib)
	ta.warm("canonical", 100, 5*gib)
	ta.warm("canonical", 50, 3*gib)
	a := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "a", 100))
	if !returned(a.done) || a.err != nil {
		t.Fatal(a.err)
	}
	head := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "head", 100))
	awaitLogs(t, logs, admissionWaitLine, 1)
	later := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "later", 50))
	awaitLogs(t, logs, admissionWaitLine, 2)
	cold := admitAsync(ta.ChildAdmission, context.Background(), warmTake("index", "cold", 1))
	awaitLogs(t, logs, admissionColdLine, 1)
	if !stillWaiting(cold.done) || !stillWaiting(head.done) || !stillWaiting(later.done) {
		t.Fatal("a queued take ran beside the reservation in flight")
	}
	a.grant.Release()
	if !returned(cold.done) || cold.err != nil {
		t.Fatalf("cold take: %v; want admitted first", cold.err)
	}
	if !stillWaiting(head.done) || !stillWaiting(later.done) {
		t.Fatal("a warm take ran beside the cold child")
	}
	cold.grant.Release()
	if !returned(head.done) || head.err != nil {
		t.Fatalf("head: %v; want admitted after the cold release", head.err)
	}
	if !returned(later.done) || later.err != nil {
		t.Fatalf("later: %v; want admitted beside the head (2 + 5 + 3 <= 10)", later.err)
	}
	admits := logLines(logs, admissionAdmitLine)
	if len(admits) != 4 || admits[1].ContextMap()["doc_id"] != "cold" || admits[2].ContextMap()["doc_id"] != "head" || admits[3].ContextMap()["doc_id"] != "later" {
		t.Fatalf("admission order %v; want a, cold, head, later", admits)
	}
	head.grant.Release()
	later.grant.Release()
}

// E1 pending cold cancelled: after its context is cancelled a new warm take
// proceeds at once beside the reservation that blocked it.
func TestAdmissionCancelledPendingColdClearsThePreference(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	ta := newTestAdmission(t, 10*gib, 1*gib)
	ta.warm("canonical", 100, 1*gib)
	a := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "a", 100))
	if !returned(a.done) || a.err != nil {
		t.Fatal(a.err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	cold := admitAsync(ta.ChildAdmission, ctx, warmTake("index", "large", 500))
	awaitLogs(t, logs, admissionColdLine, 1)
	if !stillWaiting(cold.done) {
		t.Fatal("cold take ran beside a reservation")
	}
	cancel()
	if !returned(cold.done) || !errors.Is(cold.err, context.Canceled) {
		t.Fatalf("cancelled cold take: %v; want the context error", cold.err)
	}
	b := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "b", 100))
	if !returned(b.done) || b.err != nil {
		t.Fatalf("warm take after the cancelled cold take: %v; want admitted at once", b.err)
	}
	if inflight, waiting, pending := ta.state(); inflight != 2 || waiting != 0 || pending != 0 {
		t.Fatalf("in flight %d, waiting %d, pending %d; want 2, 0, 0", inflight, waiting, pending)
	}
	a.grant.Release()
	b.grant.Release()
}

// stop / lost lease in every wait state cell (E1 wait + stop, wait + lapsed
// lease): a queued warm take and a pending cold take end with the context
// error (its cause kept: a preempted look-ahead) or, for a lost lease, with
// errLeaseLost alone.
func TestAdmissionWaitEndsWithTheCallersContext(t *testing.T) {
	for name, cause := range map[string]error{"stop": nil, "preempted": errPreempted, "lost lease": errLeaseLost} {
		for _, state := range []string{"queued warm", "pending cold"} {
			t.Run(name+"/"+state, func(t *testing.T) {
				logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
				ta := newTestAdmission(t, 10*gib, 1*gib)
				ta.warm("canonical", 100, 8*gib)
				holder := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "holder", 100))
				if !returned(holder.done) || holder.err != nil {
					t.Fatal(holder.err)
				}
				defer holder.grant.Release()
				ctx, cancel := context.WithCancelCause(context.Background())
				take := warmTake("canonical", "waiter", 100)
				if state == "pending cold" {
					take = warmTake("index", "waiter", 1)
				}
				w := admitAsync(ta.ChildAdmission, ctx, take)
				awaitLogs(t, logs, admissionWaitLine, 1)
				if !stillWaiting(w.done) {
					t.Fatal("the take passed the reservation in flight")
				}
				cancel(cause)
				if !returned(w.done) {
					t.Fatal("the wait never ended")
				}
				switch {
				case cause == errLeaseLost:
					if !errors.Is(w.err, errLeaseLost) || errors.Is(w.err, context.Canceled) {
						t.Fatalf("err = %v; want errLeaseLost without context.Canceled", w.err)
					}
				default:
					if !errors.Is(w.err, context.Canceled) || LeaseLost(ctx, w.err) || (cause != nil && !errors.Is(w.err, cause)) {
						t.Fatalf("err = %v; want context.Canceled with the cause %v", w.err, cause)
					}
				}
				if inflight, waiting, pending := ta.state(); inflight != 1 || waiting != 0 || pending != 0 {
					t.Fatalf("in flight %d, waiting %d, pending %d after the ended wait; want 1, 0, 0", inflight, waiting, pending)
				}
			})
		}
	}
}

// tryOnce cell: a look-ahead take that fits with no waiter is admitted; one
// that fits with a wait take queued, one that does not fit, a cold one, and
// one beside a cold child are errNoHeadroom at once, never queued.
func TestAdmissionTryOnceNeverWaits(t *testing.T) {
	ta := newTestAdmission(t, 10*gib, 2*gib)
	ta.warm("canonical", 100, 3*gib)
	try := func(doc string, n int64) *admitTake {
		t.Helper()
		take := childTake{Kind: "canonical", DocID: doc, N: n, TryOnce: true}
		if n == 1 {
			take.Kind = "index" // cold
		}
		got := admitAsync(ta.ChildAdmission, context.Background(), take)
		if !returned(got.done) {
			t.Fatalf("tryOnce %s waited", doc)
		}
		return got
	}
	fit := try("fit", 100)
	if fit.err != nil {
		t.Fatalf("tryOnce with headroom: %v; want admitted", fit.err)
	}
	if cold := try("cold", 1); !errors.Is(cold.err, errNoHeadroom) {
		t.Fatalf("cold tryOnce: %v; want errNoHeadroom", cold.err)
	}
	second := try("second", 100)
	if second.err != nil {
		t.Fatal(second.err)
	}
	if noFit := try("nofit", 100); !errors.Is(noFit.err, errNoHeadroom) {
		t.Fatalf("tryOnce without headroom (2 + 3 + 3 + 3 > 10): %v; want errNoHeadroom", noFit.err)
	}
	// A 9 GiB wait take is queued (2 + 3 + 3 + 9 > 10); after one release a
	// tryOnce would fit (2 + 3 + 3 <= 10) but misses because a wait take is
	// queued (2 + 3 + 9 > 10 keeps it queued).
	ta.warm("canonical", 200, 9*gib)
	queuedWarm := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "queued-warm", 200))
	if !stillWaiting(queuedWarm.done) {
		t.Fatal("the 9 GiB wait take fit")
	}
	second.grant.Release()
	if behind := try("behind-warm", 100); !errors.Is(behind.err, errNoHeadroom) {
		t.Fatalf("tryOnce with a wait take queued: %v; want errNoHeadroom", behind.err)
	}
	queuedCold := admitAsync(ta.ChildAdmission, context.Background(), childTake{Kind: "index", DocID: "cold-waiter", N: 1})
	if !stillWaiting(queuedCold.done) {
		t.Fatal("the cold take ran beside a reservation")
	}
	if behind := try("behind-cold", 100); !errors.Is(behind.err, errNoHeadroom) {
		t.Fatalf("tryOnce with a cold take pending: %v; want errNoHeadroom", behind.err)
	}
	fit.grant.Release()
	if !returned(queuedCold.done) || queuedCold.err != nil {
		t.Fatal(queuedCold.err)
	}
	if beside := try("beside-cold", 100); !errors.Is(beside.err, errNoHeadroom) {
		t.Fatalf("tryOnce beside a cold child: %v; want errNoHeadroom", beside.err)
	}
	ta.signal.set(func(r *MemReading) { r.Used = 1 * gib })
	queuedCold.grant.Release()
	if !returned(queuedWarm.done) || queuedWarm.err != nil {
		t.Fatal(queuedWarm.err)
	}
	queuedWarm.grant.Release()
	ta.mu.Lock()
	misses := ta.noHeadroom
	ta.mu.Unlock()
	if misses != 5 {
		t.Fatalf("noHeadroom %d; want 5", misses)
	}
}

// reservation of an admitted-not-spawned child cell: a warm take admitted
// but not yet started counts as in flight: a cold take waits for it and the
// progress rule does not fire for a queued head.
func TestAdmissionAnAdmittedUnspawnedReservationCountsInFlight(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	ta := newTestAdmission(t, 10*gib, 2*gib)
	ta.warm("canonical", 100, 7*gib)
	a := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "a", 100))
	if !returned(a.done) || a.err != nil {
		t.Fatal(a.err)
	}
	head := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "head", 100))
	awaitLogs(t, logs, admissionWaitLine, 1)
	cold := admitAsync(ta.ChildAdmission, context.Background(), warmTake("plan", "cold", 1))
	awaitLogs(t, logs, admissionColdLine, 1)
	time.Sleep(3 * settle)
	if !stillWaiting(cold.done) || !stillWaiting(head.done) || ta.gcs.Load() != 0 {
		t.Fatalf("cold waiting %v, head waiting %v, gc steps %d; want both waiting on the unspawned reservation, no progress rule",
			stillWaiting(cold.done), stillWaiting(head.done), ta.gcs.Load())
	}
	a.grant.Release()
	if !returned(cold.done) || cold.err != nil {
		t.Fatal(cold.err)
	}
	cold.grant.Release()
	if !returned(head.done) || head.err != nil {
		t.Fatal(head.err)
	}
	head.grant.Release()
}

// tree_i cell: an in-flight child's live group RSS reduces its reservation
// to the remaining growth, so a take that fits only with that reduction is
// admitted once the tree is sampled.
func TestAdmissionLiveTreeReducesTheReservation(t *testing.T) {
	ta := newTestAdmission(t, 10*gib, 2*gib)
	ta.warm("canonical", 100, 5*gib)
	a := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "a", 100))
	if !returned(a.done) || a.err != nil {
		t.Fatal(a.err)
	}
	b := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "b", 100))
	if !stillWaiting(b.done) {
		t.Fatal("5 + 5 + 2 > 10 fit")
	}
	// a's tree sums to 4 GiB (shared pages counted per member) while U rose
	// by 1 GiB: its remaining reservation is 1 GiB, so b fits (3 + 1 + 5 <= 10).
	sup := a.grant.res.supervisor
	sup.mu.Lock()
	sup.tree = 4 * gib
	sup.mu.Unlock()
	ta.signal.set(func(r *MemReading) { r.Used = 3 * gib })
	ta.RunEnded()
	if !returned(b.done) || b.err != nil {
		t.Fatalf("b: %v; want admitted (3 + 1 + 5 <= 10)", b.err)
	}
	a.grant.Release()
	b.grant.Release()
}

// /tmp reservation cell (r2 F7, r3 F8): two canonical takes before either
// copy lands reserve both copies against L (a third waits on L) and against
// /tmp (a third waits when tmp_avail is short); what landed reduces the L
// reservation and not the /tmp reservation until the reap.
func TestAdmissionReservesTheTmpfsCopy(t *testing.T) {
	take := func(doc string) childTake { return childTake{Kind: "canonical", DocID: doc, N: 100, TmpBytes: 2 * gib} }
	t.Run("against L", func(t *testing.T) {
		ta := newTestAdmission(t, 9*gib, 1*gib)
		ta.warm("canonical", 100, 2*gib)
		a := admitAsync(ta.ChildAdmission, context.Background(), take("a"))
		b := admitAsync(ta.ChildAdmission, context.Background(), take("b"))
		if !returned(a.done) || !returned(b.done) || a.err != nil || b.err != nil {
			t.Fatalf("%v, %v; want both admitted (1 + 4 + 4 <= 9)", a.err, b.err)
		}
		c := admitAsync(ta.ChildAdmission, context.Background(), take("c"))
		if !stillWaiting(c.done) {
			t.Fatal("a third copy fit against L (1 + 4 + 4 + 4 > 9)")
		}
		a.grant.Release()
		if !returned(c.done) || c.err != nil {
			t.Fatal(c.err)
		}
		b.grant.Release()
		c.grant.Release()
	})
	t.Run("against /tmp, landed bytes", func(t *testing.T) {
		ta := newTestAdmission(t, 20*gib, 1*gib)
		ta.signal.set(func(r *MemReading) { r.TmpAvail = 5 * gib })
		ta.warm("canonical", 100, 2*gib)
		a := admitAsync(ta.ChildAdmission, context.Background(), take("a"))
		b := admitAsync(ta.ChildAdmission, context.Background(), take("b"))
		if !returned(a.done) || !returned(b.done) || a.err != nil || b.err != nil {
			t.Fatalf("%v, %v; want both admitted (2 + 2 <= 5)", a.err, b.err)
		}
		c := admitAsync(ta.ChildAdmission, context.Background(), take("c"))
		if !stillWaiting(c.done) {
			t.Fatal("a third copy fit in 5 GiB of /tmp beside two reserved")
		}
		// a's copy landed: 2 GiB in shmem (U) and gone from tmp_avail; its L
		// reservation falls by what landed, its /tmp hold by the same, so /tmp
		// stays short until its reap removes the workdir.
		sup := a.grant.res.supervisor
		sup.mu.Lock()
		sup.landed = 2 * gib
		sup.mu.Unlock()
		ta.signal.set(func(r *MemReading) { r.Used = 3 * gib; r.TmpAvail = 3 * gib })
		ta.RunEnded()
		if !stillWaiting(c.done) {
			t.Fatal("the landed copy freed its /tmp reservation before the reap")
		}
		ta.signal.set(func(r *MemReading) { r.Used = 1 * gib; r.TmpAvail = 5 * gib })
		a.grant.Release()
		if !returned(c.done) || c.err != nil {
			t.Fatalf("c after a's reap: %v; want admitted", c.err)
		}
		b.grant.Release()
		c.grant.Release()
	})
}

// run end wake cell: a run returning wakes a queued take; with a take
// queued the GC step runs before the re-read (the fake signal drops U only
// in the GC step).
func TestAdmissionRunEndWakesAQueuedTake(t *testing.T) {
	ta := newTestAdmission(t, 10*gib, 2*gib)
	ta.warm("canonical", 100, 3*gib)
	ta.warm("canonical", 200, 6*gib)
	holder := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "holder", 100))
	if !returned(holder.done) || holder.err != nil {
		t.Fatal(holder.err)
	}
	w := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "w", 200))
	if !stillWaiting(w.done) {
		t.Fatal("2 + 3 + 6 > 10 fit")
	}
	ta.mu.Lock()
	stopped := ta.clockStop
	ta.clockStop = nil
	ta.mu.Unlock()
	close(stopped) // no clock: the wake must come from the run's end
	ta.gcDrop.Store(2 * gib)
	ta.RunEnded()
	if !returned(w.done) || w.err != nil {
		t.Fatalf("w: %v; want admitted by the run-end wake (0 + 3 + 6 <= 10)", w.err)
	}
	if ta.gcs.Load() < 1 {
		t.Fatal("no GC step before the wake")
	}
	holder.grant.Release()
	w.grant.Release()
}

// wake clock cell: a drop in U by another process (no event) admits the head
// within one tick with nothing in flight.
func TestAdmissionClockAdmitsAfterAForeignDrop(t *testing.T) {
	ta := newTestAdmission(t, 10*gib, 8*gib)
	ta.foreignCount.Store(1) // a foreign process is resident
	ta.warm("canonical", 100, 3*gib)
	w := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "w", 100))
	if !stillWaiting(w.done) {
		t.Fatal("8 + 3 > 10 fit")
	}
	ta.foreignCount.Store(0)
	ta.signal.set(func(r *MemReading) { r.Used = 2 * gib })
	if !returned(w.done) || w.err != nil {
		t.Fatalf("w: %v; want admitted by the clock", w.err)
	}
	w.grant.Release()
}

// progress rule cell, idle and the head fits after the GC step: nothing in
// flight, the head does not fit, the GC step returns the heap and the
// re-read admits it.
func TestAdmissionProgressRuleAdmitsTheHeadAfterTheGCStep(t *testing.T) {
	ta := newTestAdmission(t, 10*gib, 8*gib)
	ta.warm("canonical", 100, 3*gib)
	ta.gcDrop.Store(5 * gib)
	w := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "w", 100))
	if !returned(w.done) || w.err != nil {
		t.Fatalf("w: %v; want admitted after the GC step", w.err)
	}
	if ta.gcs.Load() == 0 {
		t.Fatal("the head was admitted without the GC step")
	}
	w.grant.Release()
}

// progress rule cell, a later waiter fits: with nothing in flight the first
// later wait take that fits is admitted; the head stays first and is admitted
// when that run ends.
func TestAdmissionProgressRuleAdmitsALaterWaiterThatFits(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	ta := newTestAdmission(t, 10*gib, 1*gib)
	ta.warm("canonical", 100, 5*gib)
	ta.warm("canonical", 10, 1*gib)
	holder := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "holder", 100))
	if !returned(holder.done) || holder.err != nil {
		t.Fatal(holder.err)
	}
	ta.signal.set(func(r *MemReading) { r.Used = 8 * gib })
	head := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "head", 100))
	awaitLogs(t, logs, admissionWaitLine, 1)
	later := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "later", 10))
	awaitLogs(t, logs, admissionWaitLine, 2)
	if !stillWaiting(later.done) {
		t.Fatal("a later waiter passed the head with a reservation in flight")
	}
	holder.grant.Release()
	if !returned(later.done) || later.err != nil {
		t.Fatalf("later: %v; want admitted (8 + 1 <= 10) past the head in the idle state", later.err)
	}
	if !stillWaiting(head.done) {
		t.Fatal("the head fit")
	}
	if inflight, waiting, _ := ta.state(); inflight != 1 || waiting != 1 {
		t.Fatalf("in flight %d, waiting %d; want the later one in flight, the head queued", inflight, waiting)
	}
	later.grant.Release()
	ta.signal.set(func(r *MemReading) { r.Used = 4 * gib })
	ta.RunEnded()
	if !returned(head.done) || head.err != nil {
		t.Fatalf("head: %v; want admitted once it fits", head.err)
	}
	head.grant.Release()
}

// release step cell (R2-1): nothing fits with nothing in flight; the
// youngest waiter's Release is called (U drops by its bytes), the head is
// re-tested, the next youngest follows; the released waiters keep their
// positions and Restore runs at each one's admission, before Admit returns;
// never while something is in flight.
func TestAdmissionReleaseStepYoungestFirstRestoreAtAdmission(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	ta := newTestAdmission(t, 10*gib, 1*gib)
	ta.warm("canonical", 100, 4*gib)
	var (
		mu     sync.Mutex
		events []string
	)
	holder := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "holder", 100))
	if !returned(holder.done) || holder.err != nil {
		t.Fatal(holder.err)
	}
	// The three runs' payloads (1 + 2 + 3 GiB) and the process (3 GiB) are
	// resident: U 9.
	ta.signal.set(func(r *MemReading) { r.Used = 9 * gib })
	head := admitAsync(ta.ChildAdmission, context.Background(), childTake{Kind: "canonical", DocID: "head", N: 100,
		Payload: payloadOf(ta, &events, &mu, "head", 1*gib)})
	awaitLogs(t, logs, admissionWaitLine, 1)
	oldest := admitAsync(ta.ChildAdmission, context.Background(), childTake{Kind: "canonical", DocID: "oldest", N: 100,
		Payload: payloadOf(ta, &events, &mu, "oldest", 2*gib)})
	awaitLogs(t, logs, admissionWaitLine, 2)
	youngest := admitAsync(ta.ChildAdmission, context.Background(), childTake{Kind: "canonical", DocID: "youngest", N: 100,
		Payload: payloadOf(ta, &events, &mu, "youngest", 3*gib)})
	awaitLogs(t, logs, admissionWaitLine, 3)
	time.Sleep(2 * settle)
	mu.Lock()
	if len(events) != 0 {
		t.Fatalf("events %v while a reservation was in flight; want no release", events)
	}
	mu.Unlock()
	// The holder ends: U is 9 GiB of payloads and process; nothing fits (9 + 4
	// > 10). The youngest releases (U 6: still 6 + 4 <= 10 fits!) so the head
	// is admitted after one release; the oldest keeps its payload.
	holder.grant.Release()
	if !returned(head.done) || head.err != nil {
		t.Fatalf("head: %v; want admitted after the youngest released", head.err)
	}
	mu.Lock()
	got := append([]string{}, events...)
	mu.Unlock()
	if len(got) != 1 || got[0] != "release youngest" {
		t.Fatalf("events %v; want the youngest released first, the oldest kept", got)
	}
	if !stillWaiting(oldest.done) || !stillWaiting(youngest.done) {
		t.Fatal("a released or older waiter was admitted beside the head")
	}
	if fields := logLines(logs, admissionReleasedLine)[0].ContextMap(); fields["doc_id"] != "youngest" || fields["bytes"] != int64(3*gib) {
		t.Fatalf("released line fields %v", fields)
	}
	// The head ends (its 4 GiB child and 1 GiB payload are gone): U 5; the
	// oldest fits (5 + 4 <= 10); the youngest's restored reservation is 4 + 3
	// = 7: 5 + 4 + 7 > 10, so it waits, keeping its position, until the oldest
	// ends; then Restore runs at its admission, before Admit returns.
	head.grant.Release()
	ta.signal.set(func(r *MemReading) { r.Used = 5 * gib })
	ta.RunEnded()
	if !returned(oldest.done) || oldest.err != nil {
		t.Fatalf("oldest: %v; want admitted", oldest.err)
	}
	if !stillWaiting(youngest.done) {
		t.Fatal("the released waiter was admitted before its restored reservation fit")
	}
	oldest.grant.Release()
	ta.signal.set(func(r *MemReading) { r.Used = 3 * gib })
	ta.RunEnded()
	if !returned(youngest.done) || youngest.err != nil {
		t.Fatalf("youngest: %v; want admitted with its payload restored", youngest.err)
	}
	mu.Lock()
	got = append([]string{}, events...)
	mu.Unlock()
	if len(got) != 2 || got[1] != "restore youngest" {
		t.Fatalf("events %v; want the restore at the youngest's admission", got)
	}
	if reading, _ := ta.signal.Read(); reading.Used != 6*gib {
		t.Fatalf("U %d after the restore; want 3 + 3 GiB", reading.Used/gib)
	}
	ta.mu.Lock()
	releases := ta.releases
	ta.mu.Unlock()
	if releases != 1 {
		t.Fatalf("releases %d; want 1", releases)
	}
	youngest.grant.Release()
}

// release step cell, the head: the head's own payload is never released;
// with no other waiter holding a payload there is nothing to release and the
// head runs cold with its payload resident.
func TestAdmissionReleaseStepNeverReleasesTheHead(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	ta := newTestAdmission(t, 10*gib, 1*gib)
	ta.warm("canonical", 100, 4*gib)
	var (
		mu     sync.Mutex
		events []string
	)
	holder := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "holder", 100))
	if !returned(holder.done) || holder.err != nil {
		t.Fatal(holder.err)
	}
	ta.signal.set(func(r *MemReading) { r.Used = 9 * gib })
	head := admitAsync(ta.ChildAdmission, context.Background(), childTake{Kind: "canonical", DocID: "head", N: 100,
		Payload: payloadOf(ta, &events, &mu, "head", 5*gib)})
	awaitLogs(t, logs, admissionWaitLine, 1)
	younger := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "younger", 100))
	awaitLogs(t, logs, admissionWaitLine, 2)
	holder.grant.Release()
	if !returned(head.done) || head.err != nil || !head.grant.res.cold {
		t.Fatalf("head: %v; want admitted cold (nothing to release, no foreign task)", head.err)
	}
	mu.Lock()
	got := append([]string{}, events...)
	mu.Unlock()
	if len(got) != 0 || head.grant.res.released {
		t.Fatalf("events %v, released %v; want the head's payload kept", got, head.grant.res.released)
	}
	if !stillWaiting(younger.done) {
		t.Fatal("a warm take ran beside the cold head")
	}
	head.grant.Release()
	if !returned(younger.done) || younger.err != nil {
		t.Fatal(younger.err)
	}
	younger.grant.Release()
}

// no progress cell (R2-1): after every release the head still does not fit;
// a foreign task resident: the head waits on the clock with one Warn per
// tick, a foreign drop admits it, a stop ends it with the context error; no
// foreign task: the head runs cold (observed), nothing is Nacked or failed.
func TestAdmissionNoProgressWaitsOnlyWhileAForeignTaskIsResident(t *testing.T) {
	t.Run("foreign: waits, drop admits", func(t *testing.T) {
		logs := observeLogs(t, zap.NewAtomicLevelAt(zap.WarnLevel))
		ta := newTestAdmission(t, 10*gib, 9*gib)
		ta.foreignCount.Store(2)
		ta.warm("canonical", 100, 4*gib)
		head := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "head", 100))
		awaitLogs(t, logs, admissionNoProgressLine, 2)
		if !stillWaiting(head.done) {
			t.Fatal("the head ran with a foreign process resident")
		}
		if fields := logLines(logs, admissionNoProgressLine)[0].ContextMap(); fields["foreign_processes"] != int64(2) || fields["doc_id"] != "head" {
			t.Fatalf("no-progress line fields %v", fields)
		}
		ta.foreignCount.Store(0)
		ta.signal.set(func(r *MemReading) { r.Used = 2 * gib })
		if !returned(head.done) || head.err != nil {
			t.Fatalf("head: %v; want admitted after the foreign drop", head.err)
		}
		if fields := logLines(logs, admissionAdmitLine); len(fields) != 0 {
			// Info is below the observed level; the warm admission is checked by
			// the grant's estimate.
			t.Fatal("unexpected admit lines at Warn")
		}
		if head.grant.res.cold {
			t.Fatal("the head ran cold with the foreign process resident")
		}
		head.grant.Release()
	})
	t.Run("foreign: stop ends the wait", func(t *testing.T) {
		logs := observeLogs(t, zap.NewAtomicLevelAt(zap.WarnLevel))
		ta := newTestAdmission(t, 10*gib, 9*gib)
		ta.foreignCount.Store(1)
		ta.warm("canonical", 100, 4*gib)
		ctx, cancel := context.WithCancel(context.Background())
		head := admitAsync(ta.ChildAdmission, ctx, warmTake("canonical", "head", 100))
		awaitLogs(t, logs, admissionNoProgressLine, 1)
		cancel()
		if !returned(head.done) || !errors.Is(head.err, context.Canceled) {
			t.Fatalf("head: %v; want the context error", head.err)
		}
	})
	t.Run("no foreign: runs cold", func(t *testing.T) {
		logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
		ta := newTestAdmission(t, 10*gib, 9*gib)
		ta.warm("canonical", 100, 4*gib)
		head := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "head", 100))
		if !returned(head.done) || head.err != nil {
			t.Fatalf("head: %v; want admitted cold", head.err)
		}
		if !head.grant.res.cold || head.grant.res.est != 0 {
			t.Fatal("the head was admitted warm in the no-progress state")
		}
		if lines := logLines(logs, admissionColdLine); len(lines) != 1 || lines[0].ContextMap()["reason"] != "no progress" {
			t.Fatalf("cold lines %v; want one with the no-progress reason", lines)
		}
		if len(logLines(logs, admissionNoProgressLine)) != 0 {
			t.Fatal("a Warn tick with no foreign process")
		}
		head.grant.Release()
	})
}

// signal unreadable at an admission or wake cell: the waiter stays queued
// with a Warn naming the failure and is admitted on the next tick that reads.
func TestAdmissionUnreadableSignalKeepsTheWaiterQueued(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.WarnLevel))
	ta := newTestAdmission(t, 10*gib, 1*gib)
	ta.warm("canonical", 100, 4*gib)
	ta.signal.mu.Lock()
	ta.signal.err = errors.New("fork admission: open /sys/fs/cgroup/memory.stat: permission denied")
	ta.signal.mu.Unlock()
	w := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "w", 100))
	awaitLogs(t, logs, admissionUnreadableLine, 2)
	if !stillWaiting(w.done) {
		t.Fatal("an unreadable signal admitted")
	}
	ta.signal.mu.Lock()
	ta.signal.err = nil
	ta.signal.mu.Unlock()
	if !returned(w.done) || w.err != nil {
		t.Fatalf("w: %v; want admitted once the signal reads", w.err)
	}
	w.grant.Release()
}

// R4 terms cell (R2-1 ii): R4 and the warm reservation use the same parent +
// tmp + floor: a take whose estimate (the observation is at a larger size,
// so this n has no evidence of its own) fits alone exactly at the limit is
// admitted warm at once; one byte over, the estimate fails R4 and the take
// runs cold with the named line, never the no-progress path. A 2 GiB
// runtime baseline outside the call enters the floor; another take's known
// payload is subtracted from it.
func TestAdmissionR4UsesTheReservationsTerms(t *testing.T) {
	const est, parent, tmp, baseline = 4 * gib, 1 * gib, 1 * gib, 2 * gib
	take := childTake{Kind: "canonical", DocID: "d", N: 100, ParentBytes: parent, TmpBytes: tmp}
	t.Run("exactly fits alone: warm", func(t *testing.T) {
		logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
		ta := newTestAdmission(t, est+parent+tmp+baseline, baseline)
		ta.live.Store(baseline)
		ta.warm("canonical", 200, est)
		w := admitAsync(ta.ChildAdmission, context.Background(), take)
		if !returned(w.done) || w.err != nil || w.grant.res.cold || w.grant.res.est != est {
			t.Fatalf("w: %v, cold %v; want admitted warm at once", w.err, w.grant != nil && w.grant.res.cold)
		}
		if len(logLines(logs, admissionColdFitLine)) != 0 || ta.gcs.Load() != 0 {
			t.Fatal("the estimate was read as not fitting alone")
		}
		w.grant.Release()
	})
	t.Run("one byte short: cold by the named line", func(t *testing.T) {
		logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
		ta := newTestAdmission(t, est+parent+tmp+baseline-1, baseline)
		ta.live.Store(baseline)
		ta.warm("canonical", 200, est)
		w := admitAsync(ta.ChildAdmission, context.Background(), take)
		if !returned(w.done) || w.err != nil || !w.grant.res.cold {
			t.Fatalf("w: %v; want admitted cold", w.err)
		}
		if len(logLines(logs, admissionColdFitLine)) != 1 || len(logLines(logs, admissionNoProgressLine)) != 0 || ta.gcs.Load() != 0 {
			t.Fatalf("cold-fit lines %d, no-progress lines %d, gc steps %d; want the estimate reading, not the progress rule",
				len(logLines(logs, admissionColdFitLine)), len(logLines(logs, admissionNoProgressLine)), ta.gcs.Load())
		}
		w.grant.Release()
	})
	t.Run("another take's payload is not floor", func(t *testing.T) {
		logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
		ta := newTestAdmission(t, est+parent+tmp+baseline, baseline)
		ta.live.Store(baseline)
		ta.warm("canonical", 200, est)
		ta.warm("canonical", 10, 1*gib)
		holder := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "holder", 100))
		if !returned(holder.done) || holder.err != nil {
			t.Fatal(holder.err)
		}
		// A queued run holds a 3 GiB payload: live and U are 5 GiB now.
		ta.live.Store(baseline + 3*gib)
		ta.signal.set(func(r *MemReading) { r.Used = baseline + 3*gib })
		queued := admitAsync(ta.ChildAdmission, context.Background(), childTake{Kind: "canonical", DocID: "queued", N: 10,
			Payload: &Payload{Bytes: 3 * gib, Release: func() {}, Restore: func(context.Context) error { return nil }}})
		awaitLogs(t, logs, admissionWaitLine, 1)
		// The floor is live minus the queued payload (2 GiB): the next take's
		// estimate fits alone exactly, so it is warm, not cold.
		if err := ta.Check("canonical", "next", 100, parent, tmp, true); err != nil {
			t.Fatal(err)
		}
		if lines := logLines(logs, admissionColdFitLine); len(lines) != 0 {
			t.Fatalf("the queued take's payload entered the floor: %v", lines[0].ContextMap())
		}
		holder.grant.Release()
		if !returned(queued.done) || queued.err != nil {
			t.Fatal(queued.err)
		}
		queued.grant.Release()
	})
}

// OOM underrun cell at the admission (R2-3, R2-4): a cold child killed with
// nothing else known resident and no foreign task is a refusal observation
// at its n (the grant reports it, the next take at n is ErrChildTooLarge at
// the entry and Check, n' is not); a cold child killed with a queued payload,
// or with a foreign task, or a warm child killed, is cold again and never
// refused.
func TestAdmissionKillIsARefusalOnlyWhenTheChildWasTheCgroup(t *testing.T) {
	killed := func(ta *testAdmission, g *ChildGrant, foreign, cgroup bool) {
		ta.reaped(g.res, childObservation{Pid: 1, Peak: 9 * gib, Rusage: 9 * gib, Used: 9 * gib, Tree: 8 * gib, User: 9 * gib, TreeUser: 8 * gib,
			Landed: 1 * gib, Live: true, OOMKilled: true, CgroupOOM: cgroup, Foreign: foreign})
	}
	t.Run("alone: refusal at n only", func(t *testing.T) {
		ta := newTestAdmission(t, 10*gib, 1*gib)
		cold := admitAsync(ta.ChildAdmission, context.Background(), warmTake("index", "d", 300))
		if !returned(cold.done) || cold.err != nil {
			t.Fatal(cold.err)
		}
		killed(ta, cold.grant, false, true)
		if err := cold.grant.Refusal(); !errors.Is(err, ErrChildTooLarge) {
			t.Fatalf("refusal %v; want ErrChildTooLarge", err)
		}
		cold.grant.Release()
		if _, err := ta.Admit(context.Background(), warmTake("index", "d", 300)); !errors.Is(err, ErrChildTooLarge) {
			t.Fatalf("next take at n: %v; want ErrChildTooLarge", err)
		}
		if err := ta.Check("index", "d", 300, 0, 0, true); !errors.Is(err, ErrChildTooLarge) {
			t.Fatalf("check at n: %v; want ErrChildTooLarge", err)
		}
		other := admitAsync(ta.ChildAdmission, context.Background(), warmTake("index", "d", 299))
		if !returned(other.done) || other.err != nil {
			t.Fatalf("take at n': %v; want admitted (cold)", other.err)
		}
		other.grant.Release()
	})
	for name, c := range map[string]struct {
		warm, foreign, queued, global, text bool
	}{"warm child": {warm: true}, "foreign process resident": {foreign: true}, "queued payload": {queued: true},
		"global OOM (oom_kill without the cgroup's oom)": {global: true}, "text index (n identifies no document)": {text: true}} {
		t.Run(name+": cold again, no refusal", func(t *testing.T) {
			ta := newTestAdmission(t, 10*gib, 1*gib)
			if c.warm {
				ta.warm("index", 300, 2*gib)
			}
			take := warmTake("index", "d", 300)
			if c.text {
				take = indexTake("d", visioncanonical.IndexRequest{Task: []byte("{}")})
				take.N = 300
			}
			child := admitAsync(ta.ChildAdmission, context.Background(), take)
			if !returned(child.done) || child.err != nil {
				t.Fatal(child.err)
			}
			var queued *admitTake
			if c.queued {
				// A warm wait take with a payload, queued behind the cold child.
				ta.warm("canonical", 1, 1*gib)
				queued = admitAsync(ta.ChildAdmission, context.Background(), childTake{Kind: "canonical", DocID: "q", N: 1,
					Payload: &Payload{Bytes: 2 * gib, Release: func() {}, Restore: func(context.Context) error { return nil }}})
				if !stillWaiting(queued.done) {
					t.Fatal("a warm take ran beside the cold child")
				}
			}
			killed(ta, child.grant, c.foreign, !c.global)
			if err := child.grant.Refusal(); err != nil {
				t.Fatalf("refusal %v; want none", err)
			}
			child.grant.Release()
			if queued != nil {
				if !returned(queued.done) || queued.err != nil {
					t.Fatal(queued.err)
				}
				queued.grant.Release()
			}
			if err := ta.Check("index", "d", 300, 0, 0, take.Durable); err != nil {
				t.Fatalf("check at n after the kill: %v; want cold, not refused", err)
			}
			if _, warm := ta.record.estimate("index", 300); warm {
				t.Fatal("the killed size is still warm")
			}
		})
	}
}

// sol r2 R2-1: a cold, durable child killed by the cgroup's own OOM with
// nothing known resident and no foreign process is a refusal only when U −
// tree ≤ floor at the last live sample, read on the user part: the cgroup's
// anon + shmem minus the tree's RssAnon + RssShmem minus the child's
// workdir bytes. Kernel classes (in U, in no tree) and the tree's mapped
// files (in VmRSS, not in U) do not decide it; resident bytes beside the
// child (a leftover tmpfs file) and an observation without a live sample
// are no refusal. The floor is 1 GiB.
func TestAdmissionKillRefusesOnlyWhenNothingButTheChildWasResident(t *testing.T) {
	for name, c := range map[string]struct {
		obs     childObservation
		refusal bool
	}{
		"user part fits the floor (kernel classes in U, workdir in shmem)": {
			obs: childObservation{Used: 12 * gib, User: 11 * gib, Tree: 8 * gib, TreeUser: 8 * gib, Landed: 2 * gib, Live: true}, refusal: true},
		"a leftover tmpfs file beside the child": {
			obs: childObservation{Used: 12 * gib, User: 12 * gib, Tree: 8 * gib, TreeUser: 8 * gib, Landed: 2 * gib, Live: true}},
		"the tree's mapped files are not in U": {
			obs: childObservation{Used: 10 * gib, User: 10 * gib, Tree: 9 * gib, TreeUser: 8 * gib, Live: true}},
		"no live sample": {
			obs: childObservation{Unreadable: true}},
	} {
		t.Run(name, func(t *testing.T) {
			ta := newTestAdmission(t, 10*gib, 1*gib)
			ta.live.Store(1 * gib)
			cold := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "d", 300))
			if !returned(cold.done) || cold.err != nil {
				t.Fatal(cold.err)
			}
			obs := c.obs
			obs.Pid, obs.Peak, obs.OOMKilled, obs.CgroupOOM = 1, 9*gib, true, true
			ta.reaped(cold.grant.res, obs)
			err := cold.grant.Refusal()
			cold.grant.Release()
			if got := errors.Is(err, ErrChildTooLarge); got != c.refusal {
				t.Fatalf("refusal %v; want refused %v", err, c.refusal)
			}
			if err := ta.Check("canonical", "d", 300, 0, 0, true); errors.Is(err, ErrChildTooLarge) != c.refusal {
				t.Fatalf("check at n: %v; want refused %v", err, c.refusal)
			}
		})
	}
}

// R4 evidence at the entry: a completed observation at exactly n whose peak
// no longer fits with today's floor refuses at Admit and Check before any
// queueing; the kind at another n is unaffected.
func TestAdmissionRefusesOnACompletedObservationThatNoLongerFits(t *testing.T) {
	ta := newTestAdmission(t, 10*gib, 1*gib)
	ta.warm("canonical", 100, 8*gib)
	ta.live.Store(3 * gib)
	if _, err := ta.Admit(context.Background(), warmTake("canonical", "d", 100)); !errors.Is(err, ErrChildTooLarge) {
		t.Fatalf("err = %v; want ErrChildTooLarge (8 + 3 > 10)", err)
	}
	var refusal *ChildTooLarge
	if err := ta.Check("canonical", "d", 100, 0, 0, true); !errors.As(err, &refusal) || refusal.Peak != 8*gib || refusal.Floor != 3*gib || refusal.Limit != 10*gib {
		t.Fatalf("check err = %v; want the refusal's terms", err)
	}
	if inflight, waiting, pending := ta.state(); inflight != 0 || waiting != 0 || pending != 0 {
		t.Fatal("a refused take was queued")
	}
	other := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "d", 90))
	if !returned(other.done) || !errors.Is(other.err, nil) || other.grant.res.cold == false {
		// est(90) = 8 GiB fails R4 on the estimate: cold, not refused.
		t.Fatalf("take at 90: %v; want admitted cold", other.err)
	}
	other.grant.Release()
}

// V6 host signal cells (operator 2026-11-12: a global OOM killed a child
// while the cgroup sat at a third of its limit). The headroom is min(L - U,
// the host's MemAvailable).

// host tighter than the cgroup: a take that fits the cgroup's headroom and
// not the host's waits (nothing in flight: host pressure is foreign, the head
// waits on the clock with a Warn carrying host_avail, never runs cold) and is
// admitted once the host frees; the admit line carries host_avail.
func TestAdmissionWaitsOnHostPressure(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	ta := newTestAdmission(t, 10*gib, 1*gib)
	ta.signal.set(func(r *MemReading) { r.HostAvail = 2 * gib })
	ta.warm("canonical", 100, 3*gib)
	w := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "w", 100))
	awaitLogs(t, logs, admissionNoProgressLine, 2)
	if !stillWaiting(w.done) {
		t.Fatal("a 3 GiB take ran with 2 GiB of host memory available")
	}
	if fields := logLines(logs, admissionNoProgressLine)[0].ContextMap(); fields["host_pressure"] != true || fields["host_avail"] != int64(2*gib) || fields["foreign_processes"] != int64(0) {
		t.Fatalf("no-progress line fields %v; want host pressure with host_avail 2 GiB", fields)
	}
	ta.signal.set(func(r *MemReading) { r.HostAvail = 5 * gib })
	if !returned(w.done) || w.err != nil || w.grant.res.cold {
		t.Fatalf("w: %v (cold %v); want admitted warm once the host freed", w.err, w.grant != nil && w.grant.res.cold)
	}
	if fields := logLines(logs, admissionAdmitLine)[0].ContextMap(); fields["host_avail"] != int64(5*gib) {
		t.Fatalf("admit line fields %v; want host_avail 5 GiB", fields)
	}
	w.grant.Release()
}

// RC-811: the host frees at each read of the first pass (1 classify, 2
// decide, 3 the progress rule's admitIdle, 4 its final reading). The head is
// admitted warm at every one, never cold: the cold branch rests on the one
// reading it checked. The wake clock is an hour, so no tick adds a read.
func TestAdmissionAdmitsWarmWhenTheHostFreesDuringTheProgressRule(t *testing.T) {
	for k := 1; k <= 4; k++ {
		t.Run(strconv.Itoa(k), func(t *testing.T) {
			logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
			signal := &fakeSignal{reading: MemReading{Limit: 10 * gib, Used: 1 * gib, TmpAvail: 1 << 40, Tasks: 1, HostAvail: 2 * gib}}
			signal.onRead = func() {
				if signal.reads == k { // f.mu is held: set the reading directly
					signal.reading.HostAvail = 5 * gib
				}
			}
			a, err := NewChildAdmission(signal, 10*time.Millisecond, time.Hour)
			if err != nil {
				t.Fatal(err)
			}
			a.live, a.foreign, a.gc = func() int64 { return 0 }, func() int64 { return 0 }, func() {}
			t.Cleanup(func() {
				a.mu.Lock()
				defer a.mu.Unlock()
				if a.clockStop != nil {
					close(a.clockStop)
					a.clockStop = nil
				}
			})
			a.record.observe("canonical", 100, 3*gib, 0)
			w := admitAsync(a, context.Background(), warmTake("canonical", "w", 100))
			if !returned(w.done) || w.err != nil || w.grant.res.cold {
				t.Fatalf("w: %v (cold %v); want admitted warm", w.err, w.grant != nil && w.grant.res.cold)
			}
			if n := len(logLines(logs, admissionColdLine)); n != 0 {
				t.Fatalf("%d cold lines; want none", n)
			}
			signal.mu.Lock()
			reads := signal.reads
			signal.mu.Unlock()
			if reads < k {
				t.Fatalf("%d reads; the host never freed at read %d", reads, k)
			}
			w.grant.Release()
		})
	}
}

// cgroup tighter than the host: with host memory to spare the rule is the
// cgroup's alone, as before: a take that fits L - U is admitted at once, one
// that does not is queued behind the reservation in flight.
func TestAdmissionIsUnchangedWhenTheCgroupIsTighter(t *testing.T) {
	ta := newTestAdmission(t, 10*gib, 2*gib)
	ta.signal.set(func(r *MemReading) { r.HostAvail = 1 << 50 })
	ta.warm("canonical", 100, 3*gib)
	a := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "a", 100))
	b := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "b", 100))
	if !returned(a.done) || !returned(b.done) || a.err != nil || b.err != nil {
		t.Fatalf("%v, %v; want both admitted (2 + 3 + 3 <= 10)", a.err, b.err)
	}
	c := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "c", 100))
	if !stillWaiting(c.done) {
		t.Fatal("a third 3 GiB take fit beside 2 + 3 + 3 with host memory to spare")
	}
	a.grant.Release()
	if !returned(c.done) || c.err != nil {
		t.Fatal(c.err)
	}
	b.grant.Release()
	c.grant.Release()
}

// MemAvailable unreadable at a wake: the waiter stays queued with a Warn
// naming meminfo, like an unreadable cgroup file, and is admitted on the
// next tick that reads (the real signal over a fake cgroup root).
func TestAdmissionKeepsTheWaiterQueuedWhenMemAvailableIsUnreadable(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.WarnLevel))
	root := fakeCgroup(t, "10737418240\n", "anon 1073741824\nshmem 0\n", "1\n")
	meminfo := fakeMeminfo(t, labMeminfo)
	signal, err := newCgroupSignal(root, t.TempDir(), meminfo)
	if err != nil {
		t.Fatal(err)
	}
	a, err := NewChildAdmission(signal, 10*time.Millisecond, 20*time.Millisecond)
	if err != nil {
		t.Fatal(err)
	}
	a.live, a.foreign, a.gc = func() int64 { return 0 }, func() int64 { return 0 }, func() {}
	t.Cleanup(func() {
		a.mu.Lock()
		defer a.mu.Unlock()
		if a.clockStop != nil {
			close(a.clockStop)
			a.clockStop = nil
		}
	})
	a.record.observe("canonical", 100, 3*gib, 0)
	if err := os.Remove(meminfo); err != nil {
		t.Fatal(err)
	}
	w := admitAsync(a, context.Background(), warmTake("canonical", "w", 100))
	awaitLogs(t, logs, admissionUnreadableLine, 2)
	if !stillWaiting(w.done) {
		t.Fatal("an unreadable MemAvailable admitted")
	}
	if !strings.Contains(logLines(logs, admissionUnreadableLine)[0].ContextMap()["error"].(string), "meminfo") {
		t.Fatalf("unreadable line %v; want meminfo named", logLines(logs, admissionUnreadableLine)[0].ContextMap())
	}
	if err := os.WriteFile(meminfo, []byte(labMeminfo), 0o600); err != nil {
		t.Fatal(err)
	}
	if !returned(w.done) || w.err != nil {
		t.Fatalf("w: %v; want admitted once meminfo reads", w.err)
	}
	w.grant.Release()
}

// R4 ignores the host: a refusal rests on evidence at this n against the
// cgroup's L alone; with no host memory available the pre-purge check still
// passes warm (no cold-fit line) and a completed observation that fits L is
// no refusal.
func TestAdmissionR4IgnoresTheHost(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	ta := newTestAdmission(t, 10*gib, 1*gib)
	ta.signal.set(func(r *MemReading) { r.HostAvail = 1 })
	ta.warm("canonical", 100, 4*gib)
	if err := ta.Check("canonical", "d", 100, 1*gib, 0, true); err != nil {
		t.Fatalf("check: %v; want the completed observation that fits L to pass", err)
	}
	if err := ta.Check("canonical", "d", 90, 1*gib, 0, true); err != nil {
		t.Fatalf("check on the estimate: %v", err)
	}
	if lines := logLines(logs, admissionColdFitLine); len(lines) != 0 {
		t.Fatalf("the host entered R4: %v", lines[0].ContextMap())
	}
}

// Round-1 review pins (review_u2_admission_code_r1_{astra,sol}.md), each
// forcing its interleaving with a hook.

// astra F1 / sol F1: a take whose context ends while another goroutine's
// decide admits it (the waiter is blocked before it takes mu back) leaves
// the reservation it was given, so nothing stays in flight without a child.
func TestAdmissionACancelledTakeAdmittedBeforeRelockLeavesInFlight(t *testing.T) {
	ta := newTestAdmission(t, 10*gib, 1*gib)
	ta.warm("canonical", 100, 1*gib)
	holder := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "holder", 100))
	if !returned(holder.done) || holder.err != nil {
		t.Fatal(holder.err)
	}
	inHook, release := make(chan struct{}), make(chan struct{})
	ta.hookBeforeRelock = func() {
		close(inHook)
		<-release
	}
	ctx, cancel := context.WithCancel(context.Background())
	cold := admitAsync(ta.ChildAdmission, ctx, warmTake("index", "cold", 1))
	if !stillWaiting(cold.done) {
		t.Fatal("the cold take ran beside the holder")
	}
	cancel()
	<-inHook
	// With the waiter parked before mu, the holder's release admits the
	// pending cold take.
	holder.grant.Release()
	if inflight, _, pending := ta.state(); inflight != 1 || pending != 0 {
		t.Fatalf("in flight %d, pending %d while the waiter is parked; want its reservation admitted", inflight, pending)
	}
	close(release)
	if !returned(cold.done) || !errors.Is(cold.err, context.Canceled) {
		t.Fatalf("cold: %v; want the context error", cold.err)
	}
	if inflight, waiting, pending := ta.state(); inflight != 0 || waiting != 0 || pending != 0 {
		t.Fatalf("in flight %d, waiting %d, pending %d after the cancelled take returned; want nothing (a leaked reservation)", inflight, waiting, pending)
	}
	ta.hookBeforeRelock = nil
	next := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "next", 100))
	if !returned(next.done) || next.err != nil {
		t.Fatalf("next: %v; want admitted (nothing wedged)", next.err)
	}
	next.grant.Release()
}

// astra F2 / sol F5: a payload's Release runs under the admission's lock, so
// no decide can admit and restore the waiter while its Release is still
// running: the restore always follows the release's return.
func TestAdmissionReleasesAPayloadUnderTheLock(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	ta := newTestAdmission(t, 10*gib, 1*gib)
	ta.warm("canonical", 100, 4*gib)
	ta.warm("canonical", 50, 2*gib)
	holder := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "holder", 100))
	if !returned(holder.done) || holder.err != nil {
		t.Fatal(holder.err)
	}
	ta.signal.set(func(r *MemReading) { r.Used = 9 * gib })
	var (
		mu     sync.Mutex
		events []string
	)
	record := func(e string) {
		mu.Lock()
		defer mu.Unlock()
		events = append(events, e)
	}
	inRelease, goOn := make(chan struct{}), make(chan struct{})
	head := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "head", 100))
	awaitLogs(t, logs, admissionWaitLine, 1)
	youngest := admitAsync(ta.ChildAdmission, context.Background(), childTake{Kind: "canonical", DocID: "youngest", N: 50, Durable: true,
		Payload: &Payload{Bytes: 3 * gib,
			Release: func() { record("release"); close(inRelease); <-goOn; record("release done") },
			Restore: func(context.Context) error { record("restore"); return nil }}})
	awaitLogs(t, logs, admissionWaitLine, 2)
	holder.grant.Release()
	<-inRelease
	// Memory is free now and a run ends: its decide would admit both takes,
	// but the lock is held by the release.
	ta.signal.set(func(r *MemReading) { r.Used = 1 * gib })
	go ta.RunEnded()
	time.Sleep(2 * settle)
	mu.Lock()
	got := append([]string{}, events...)
	mu.Unlock()
	if !reflect.DeepEqual(got, []string{"release"}) {
		t.Fatalf("events %v during the release; want nothing admitted or restored meanwhile", got)
	}
	close(goOn)
	if !returned(head.done) || head.err != nil || !returned(youngest.done) || youngest.err != nil {
		t.Fatalf("head %v, youngest %v; want both admitted after the release", head.err, youngest.err)
	}
	mu.Lock()
	got = append([]string{}, events...)
	mu.Unlock()
	if !reflect.DeepEqual(got, []string{"release", "release done", "restore"}) {
		t.Fatalf("events %v; want the restore after the release returned", got)
	}
	head.grant.Release()
	youngest.grant.Release()
}

// astra F3: a fit credits an in-flight tree sampled before the signal was
// read, never one sampled after it (bytes the reading does not contain).
func TestAdmissionCreditsNoTreeNewerThanTheReading(t *testing.T) {
	ta := newTestAdmission(t, 1000, 400)
	ta.warm("canonical", 100, 600)
	ta.warm("canonical", 50, 400)
	a := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "a", 100))
	if !returned(a.done) || a.err != nil {
		t.Fatal(a.err)
	}
	b := admitAsync(ta.ChildAdmission, context.Background(), warmTake("canonical", "b", 50))
	if !stillWaiting(b.done) {
		t.Fatal("600 + 400 > 600 of headroom fit")
	}
	// a's tree lands (400) in the same instant the signal is read, with U
	// still reading 400: the credit must not use that tree. The clock is
	// stopped so only the run's end decides.
	ta.mu.Lock()
	stopped := ta.clockStop
	ta.clockStop = nil
	ta.mu.Unlock()
	close(stopped)
	sup := a.grant.res.supervisor
	ta.signal.mu.Lock()
	ta.signal.onRead = func() {
		sup.mu.Lock()
		sup.tree = 400
		sup.mu.Unlock()
	}
	ta.signal.mu.Unlock()
	ta.RunEnded()
	if !stillWaiting(b.done) {
		t.Fatal("b was admitted on a tree newer than the reading (600 - 400 + 400 <= 600 against a stale U)")
	}
	ta.signal.mu.Lock()
	ta.signal.onRead = nil
	ta.signal.mu.Unlock()
	a.grant.Release()
	if !returned(b.done) || b.err != nil {
		t.Fatal(b.err)
	}
	b.grant.Release()
}

// astra F5a: a later waiter the idle progress rule admits is woken at once,
// not on the next clock tick.
func TestAdmissionIdleAdmissionWakesAtOnce(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	signal := &fakeSignal{reading: MemReading{Limit: 10 * gib, Used: 1 * gib, TmpAvail: 1 << 40, Tasks: 1, HostAvail: 1 << 50}}
	a, err := NewChildAdmission(signal, 10*time.Millisecond, time.Hour) // no tick within the pin
	if err != nil {
		t.Fatal(err)
	}
	a.live, a.foreign, a.gc = func() int64 { return 0 }, func() int64 { return 0 }, func() {}
	t.Cleanup(func() {
		a.mu.Lock()
		defer a.mu.Unlock()
		if a.clockStop != nil {
			close(a.clockStop)
			a.clockStop = nil
		}
	})
	a.record.observe("canonical", 100, 5*gib, 0)
	a.record.observe("canonical", 10, 1*gib, 0)
	holder := admitAsync(a, context.Background(), warmTake("canonical", "holder", 100))
	if !returned(holder.done) || holder.err != nil {
		t.Fatal(holder.err)
	}
	signal.set(func(r *MemReading) { r.Used = 8 * gib })
	head := admitAsync(a, context.Background(), warmTake("canonical", "head", 100))
	awaitLogs(t, logs, admissionWaitLine, 1)
	later := admitAsync(a, context.Background(), warmTake("canonical", "later", 10))
	awaitLogs(t, logs, admissionWaitLine, 2)
	holder.grant.Release()
	if !returned(later.done) || later.err != nil {
		t.Fatalf("later: %v; want admitted and woken by the progress rule itself", later.err)
	}
	later.grant.Release()
	signal.set(func(r *MemReading) { r.Used = 1 * gib })
	a.RunEnded()
	if !returned(head.done) || head.err != nil {
		t.Fatal(head.err)
	}
	head.grant.Release()
}

// sol F6: a removed reservation leaves no reference in the queue's backing
// array (its payload closures would keep a run's source alive).
func TestAdmissionRemovalClearsTheSlot(t *testing.T) {
	x, y, z := &reservation{}, &reservation{}, &reservation{}
	list := []*reservation{x, y, z}
	out := without(list, y)
	if len(out) != 2 || out[0] != x || out[1] != z || list[2] != nil {
		t.Fatalf("without: %v, backing %v; want [x z] with the vacated slot cleared", out, list)
	}
	list = []*reservation{x, y}
	head, rest := popFront(list)
	if head != x || len(rest) != 1 || rest[0] != y || list[1] != nil {
		t.Fatalf("popFront: %v, %v, backing %v; want x, [y], the vacated slot cleared", head, rest, list)
	}
}

// sol F7: with the signal unreadable a refusal observation at n still
// refuses (evidence needs no reading) and a cold take stays pending with the
// Warn until a reading admits it.
func TestAdmissionUnreadableSignalStillRefusesAndHoldsColdTakes(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.WarnLevel))
	ta := newTestAdmission(t, 10*gib, 1*gib)
	ta.record.killed("index", 300, true, costRefusal{peak: 9 * gib})
	ta.signal.mu.Lock()
	ta.signal.err = errors.New("fork admission: open /sys/fs/cgroup/memory.stat: permission denied")
	ta.signal.mu.Unlock()
	if _, err := ta.Admit(context.Background(), warmTake("index", "refused", 300)); !errors.Is(err, ErrChildTooLarge) {
		t.Fatalf("err = %v; want the refusal observation applied without a reading", err)
	}
	cold := admitAsync(ta.ChildAdmission, context.Background(), warmTake("index", "cold", 299))
	awaitLogs(t, logs, admissionUnreadableLine, 2)
	if !stillWaiting(cold.done) {
		t.Fatal("a cold take was admitted without a reading")
	}
	ta.signal.mu.Lock()
	ta.signal.err = nil
	ta.signal.mu.Unlock()
	if !returned(cold.done) || cold.err != nil {
		t.Fatalf("cold: %v; want admitted once the signal reads", cold.err)
	}
	cold.grant.Release()
}

// sol F9: the durable "completed peak no longer fits" refusal is decided
// only after the GC step; heap lag that the step returns is no refusal.
func TestAdmissionRunsTheGCStepBeforeADurablePeakRefusal(t *testing.T) {
	ta := newTestAdmission(t, 10*gib, 1*gib)
	ta.warm("canonical", 100, 8*gib)
	ta.live.Store(3 * gib) // 8 + 3 > 10 before the GC step
	gc := ta.gc
	ta.gc = func() { ta.live.Store(1 * gib); gc() }
	if err := ta.Check("canonical", "d", 100, 0, 0, true); err != nil {
		t.Fatalf("check: %v; want the refusal withdrawn after the GC step (8 + 1 <= 10)", err)
	}
	if ta.gcs.Load() != 1 {
		t.Fatalf("gc steps %d; want one before the durable refusal", ta.gcs.Load())
	}
	ta.gc = func() { gc() }
	ta.live.Store(3 * gib)
	if err := ta.Check("canonical", "d", 100, 0, 0, true); !errors.Is(err, ErrChildTooLarge) {
		t.Fatalf("check: %v; want the refusal when the GC step changes nothing", err)
	}
}

// holderReaders are the two read-back paths of a released holder: the
// non-look-ahead src and a take's Payload.Restore (its refill).
var holderReaders = map[string]func(h *sourceHolder) (string, error){
	"src": func(h *sourceHolder) (string, error) {
		src, err := h.src(context.Background())
		return src.BytesB64, err
	},
	"payload restore": func(h *sourceHolder) (string, error) {
		var refilled string
		err := h.payload(func() {}, func(b64 string) { refilled = b64 }).Restore(context.Background())
		return refilled, err
	},
}

// astra F4: a read-back hands its caller the bytes it read, so a release
// landing between the store read and the publish cannot hand it an empty
// source; the release stays effective (the holder is not resident after
// it). Without a release the read-back is published.
func TestSourceHolderReadBackIsTheCallersOwn(t *testing.T) {
	for name, read := range holderReaders {
		t.Run(name, func(t *testing.T) {
			reg := newMemLocks()
			store := gateBackfillStore{Store: gateStoreFixture(), reg: reg}
			source, _ := store.SourceBytes(context.Background(), testInput().Doc)
			h := newSourceHolder(testInput().Doc, store, source)
			want := h.b64
			h.release()
			if got, err := read(h); err != nil || got != want {
				t.Fatalf("read back %d bytes, %v; want the source", len(got), err)
			}
			if _, ok := h.resident(); !ok {
				t.Fatal("a read-back without a release meanwhile was not published")
			}
			h.release()
			h.hookAfterRead = h.release
			if got, err := read(h); err != nil || got != want {
				t.Fatalf("read back %d bytes, %v; want the source despite the release after the read", len(got), err)
			}
			if _, ok := h.resident(); ok {
				t.Fatal("a release that landed during the read-back was undone by its publish")
			}
		})
	}
}

// blockingSourceStore blocks SourceBytes until unblock closes, signalling
// entered first.
type blockingSourceStore struct {
	Store
	entered, unblock chan struct{}
	once             *sync.Once
}

func (s blockingSourceStore) SourceBytes(ctx context.Context, doc *entity.Document) ([]byte, error) {
	s.once.Do(func() { close(s.entered) })
	<-s.unblock
	return s.Store.SourceBytes(ctx, doc)
}

// sol r2 R2-4: the admission's release step (Payload.Release, under a.mu)
// never waits on a read-back's store read in progress on the same holder.
func TestSourceHolderReleaseDoesNotWaitOnAReadBack(t *testing.T) {
	for name, read := range holderReaders {
		t.Run(name, func(t *testing.T) {
			fixture := gateStoreFixture()
			source, _ := fixture.SourceBytes(context.Background(), testInput().Doc)
			store := blockingSourceStore{Store: fixture, entered: make(chan struct{}), unblock: make(chan struct{}), once: &sync.Once{}}
			h := newSourceHolder(testInput().Doc, store, source)
			h.release()
			readDone := make(chan struct{})
			go func() {
				defer close(readDone)
				_, _ = read(h)
			}()
			<-store.entered
			released := make(chan struct{})
			go func() {
				h.payload(func() {}, func(string) {}).Release()
				close(released)
			}()
			ok := returned(released)
			close(store.unblock)
			<-readDone
			<-released
			if !ok {
				t.Fatal("the release waited on the read-back's store read")
			}
		})
	}
}
