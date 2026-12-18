package forkrun

import (
	"context"
	"errors"
	"fmt"
	"os"
	"runtime"
	"runtime/debug"
	"runtime/metrics"
	"sync"
	"time"

	"go.uber.org/zap"

	"ragflow/internal/common"
	"ragflow/internal/visioncanonical"
)

// ChildAdmission admits every sidecar child of the ingestor process against
// the cgroup it runs in (p5_u2_fewer_workers_design.md v3.2, A3): the limit
// L minus the live non-reclaimable use U, against the cost of the child,
// a process-tree peak this process observed for the same kind at a request
// no smaller than this one (costRecord, R3). One per process, on the one
// ProcessSidecar: every spawn entry (Plan, Canonical, Index, Enrich,
// VisualGraph) takes it before any Kvrocks lease and releases it after the
// call (rebase invariant L26).
//
// A kind whose cost at this size is unknown is cold and takes the admission
// exclusive: it is pending, new takes wait (writer preference), the
// reservations in flight drain, and it runs with no other child in flight. A
// kind whose cost is known takes it shared with a reservation res = est +
// parentBytes + tmpBytes and waits, FIFO, while the reservation does not
// fit: Σ remaining reservations + res <= min(L - U, the host's MemAvailable)
// and the /tmp bytes (R4, the one refusal, rests on the cgroup's L alone:
// host pressure is transient, never evidence). A tryOnce
// take (a look-ahead) never waits: it misses (errNoHeadroom) when it is cold,
// a wait take is queued, or it does not fit now.
//
// Wake events: a release, a cancelled take, a run's end (after the GC step),
// and the wake clock while a take is queued. With nothing in flight and a
// head that does not fit (the progress rule): the GC step, the head, else
// the first later waiter that fits, else the release step (the youngest
// waiters release their payloads until the head fits; a released waiter
// restores at its admission, before its spawn), then: a foreign process
// resident in the cgroup, the head waits on the clock with a Warn per tick;
// none, the head runs cold. Nothing is refused on a prediction, nothing is
// Nacked: the one permanent refusal is ErrChildTooLarge, on evidence at this
// exact n (R4). A wait ends with the caller's context: a lost lease is
// errLeaseLost alone, any other end keeps the context error with its cause.
type ChildAdmission struct {
	signal MemSignal
	record *costRecord
	// live is this process's live bytes (runtime/metrics), foreign the count
	// of live (non-zombie) processes in the container other than this one
	// (sol r1 F3: zombies and pids.current are not evidence), gc the GC step
	// (runtime.GC then FreeOSMemory); tests substitute them.
	live    func() int64
	foreign func() int64
	gc      func()
	// hookBeforeRelock runs in wait after the caller's context ended and
	// before mu is taken back; hookReleasing runs after a payload's Release
	// under mu. Test hooks for the interleaving pins; nil in production.
	hookBeforeRelock, hookReleasing func()
	// clock is the wake clock's period (the runner's LockRenewEvery), sample
	// the group sampler's cadence (fork_sidecar.child_sample_interval), proc
	// the /proc root the sampler reads.
	clock, sample time.Duration
	proc          string
	selfPid       int

	mu sync.Mutex
	// changed is closed and replaced on every state change; waiters block on
	// the channel they read under mu.
	changed  chan struct{}
	inflight []*reservation
	// waiters are the queued wait takes in arrival order, pending the cold
	// takes waiting for the reservations in flight to drain.
	waiters, pending []*reservation
	clockStop        chan struct{}
	// What the record line reports.
	ticks, releases, noProgress, noHeadroom int
}

// childTake is one child's admission request: its kind and document, the
// document-level size n the cost is keyed by, this call's parent bytes (a
// multiple of its request length) and tmpfs bytes, the call's Docling
// workdir (the landed bytes are sampled there), the mode and the payload
// the release step may drop while the take waits.
type childTake struct {
	Kind, DocID string
	N           int64
	ParentBytes int64
	TmpBytes    int64
	Workdir     string
	TryOnce     bool
	Payload     *Payload
	// Durable is whether n identifies the document (the request carries
	// its source or is the call itself): only then can a kill become a
	// refusal observation at n. A text index presents the chunk cap every
	// text document shares, so its kill is cold again, never a refusal
	// (sol r1 F4).
	Durable bool
}

// Payload is what a queued wait take can give up: Bytes of it are resident;
// Release drops them, Restore reads them back (before the child spawns).
type Payload struct {
	Bytes   int64
	Release func()
	Restore func(ctx context.Context) error
}

// reservation is one take from Admit to release, queued or in flight.
type reservation struct {
	take     childTake
	cold     bool
	est      int64
	arrived  time.Time
	admitted bool
	// released is a queued take whose payload the release step dropped;
	// restored once Restore ran.
	released, restored bool
	supervisor         *childSupervisor
	// refusal is ErrChildTooLarge once the child's kill became a refusal
	// observation.
	refusal error
	// reaped is set once the child's observation came in; oomKilled is
	// whether the kernel killed it.
	reaped, oomKilled bool
	// progress asks the head's goroutine to run the progress rule.
	progress bool
	wait     chan struct{}
}

// ChildGrant is an admitted take: the supervisor to set on the call's
// command, the release, and whether the child's kill became a refusal.
type ChildGrant struct {
	a       *ChildAdmission
	res     *reservation
	release func()
}

// Supervise is the child's group supervisor.
func (g *ChildGrant) Supervise() visioncanonical.Supervisor { return g.res.supervisor }

// Release ends the reservation; later calls do nothing.
func (g *ChildGrant) Release() { g.release() }

// Refusal is ErrChildTooLarge when the child was killed while it was the
// cgroup (its size is refused from now on), nil otherwise.
func (g *ChildGrant) Refusal() error {
	g.a.mu.Lock()
	defer g.a.mu.Unlock()
	return g.res.refusal
}

// Observed reports whether the child's end was observed and whether the
// kernel OOM-killed it (the memory resource's evidence, unit 4 design §5.3).
func (g *ChildGrant) Observed() (reaped, oomKilled bool) {
	g.a.mu.Lock()
	defer g.a.mu.Unlock()
	return g.res.reaped, g.res.oomKilled
}

// errNoChildExclusion is a spawn entry on a sidecar without the admission.
var errNoChildExclusion = errors.New("fork profile: no child admission is configured")

// errNoHeadroom is a tryOnce take that did not fit now, found a wait take
// queued, or was cold; the look-ahead range reruns as the head.
var errNoHeadroom = errors.New("fork admission: no headroom for a look-ahead child")

// ErrChildTooLarge is the one permanent refusal: evidence at exactly this n
// that the kind cannot fit the cgroup alone (a refusal observation, or a
// completed observation whose peak no longer fits). It wraps neither
// errLeaseLost nor a context error; the caller persists it (a FAILED task,
// an EnrichmentRefused row, a failed visual-graph build).
var ErrChildTooLarge = errors.New("fork admission: the child cannot fit the cgroup alone")

// ChildTooLarge carries the refusal's terms.
type ChildTooLarge struct {
	Kind                               string
	N, Peak, Parent, Tmp, Floor, Limit int64
}

func (e *ChildTooLarge) Error() string {
	return fmt.Sprintf("%v: %s at %d bytes peaked at %d (parent %d, tmp %d, floor %d, limit %d)", ErrChildTooLarge, e.Kind, e.N, e.Peak,
		e.Parent, e.Tmp, e.Floor, e.Limit)
}

func (e *ChildTooLarge) Is(target error) bool { return target == ErrChildTooLarge }

// The admission's lines; tests await them.
const (
	admissionColdLine       = "fork admission: cold child runs alone"
	admissionWaitLine       = "fork admission: child waits"
	admissionWaitedLine     = "fork admission: child waited"
	admissionAdmitLine      = "fork admission: child admitted"
	admissionReapLine       = "fork admission: child reaped"
	admissionReleasedLine   = "fork admission: released a waiter's payload"
	admissionNoProgressLine = "fork admission: no progress"
	admissionUnreadableLine = "fork admission: signal unreadable"
	admissionColdFitLine    = "fork admission: the estimate at this size does not fit alone; the child runs cold"
	admissionRefusedLine    = "fork admission: child refused"
	admissionRecordLine     = "fork admission: record"
)

// NewChildAdmission builds the admission over signal with the sampler's
// cadence and the wake clock's period (both positive).
func NewChildAdmission(signal MemSignal, sample, clock time.Duration) (*ChildAdmission, error) {
	if signal == nil || sample <= 0 || clock <= 0 {
		return nil, errors.New("fork admission: a signal, a sampling interval and a wake clock are required")
	}
	return &ChildAdmission{signal: signal, record: newCostRecord(), live: liveBytes, gc: gcStep,
		foreign: func() int64 { return foreignProcesses("/proc", os.Getpid(), 0) },
		clock:   clock, sample: sample, proc: "/proc", selfPid: os.Getpid(), changed: make(chan struct{})}, nil
}

// NewCgroupAdmission is the admission over the cgroup at root (the
// container's own, /sys/fs/cgroup), the tmpfs at tmp and the host's
// meminfo, failing closed when the signal cannot be read or carries no
// limit.
func NewCgroupAdmission(root, tmp, meminfo string, sample, clock time.Duration) (*ChildAdmission, error) {
	signal, err := newCgroupSignal(root, tmp, meminfo)
	if err != nil {
		return nil, err
	}
	return NewChildAdmission(signal, sample, clock)
}

// liveBytes is the Go runtime's live bytes: everything it holds from the OS
// except the heap it has returned or could return (free spans).
func liveBytes() int64 {
	samples := []metrics.Sample{{Name: "/memory/classes/total:bytes"}, {Name: "/memory/classes/heap/released:bytes"},
		{Name: "/memory/classes/heap/free:bytes"}}
	metrics.Read(samples)
	var values [3]int64
	for i, s := range samples {
		if s.Value.Kind() == metrics.KindUint64 {
			values[i] = int64(s.Value.Uint64())
		}
	}
	return max(0, values[0]-values[1]-values[2])
}

// gcStep returns what the runtime can return before a re-read of U.
func gcStep() {
	runtime.GC()
	debug.FreeOSMemory()
}

// Check is R4 before anything is written (the pre-purge check): evidence at
// exactly n refuses with ErrChildTooLarge; an estimate that fails R4 is
// logged, the child runs cold; cold passes. "Fits now" is never checked.
// durable is the take's Durable.
func (a *ChildAdmission) Check(kind, docID string, n, parent, tmp int64, durable bool) error {
	if a == nil {
		return errNoChildExclusion
	}
	a.mu.Lock()
	defer a.mu.Unlock()
	_, err := a.classify(kind, docID, n, parent, tmp, durable, nil)
	return err
}

// classify decides cold or warm for a take and R4's evidence reading. mu is
// held. A refusal observation at n refuses with or without a reading; a
// completed observation that no longer fits refuses a durable take only,
// and only after the GC step still finds it not fitting (r2 F2: no refusal
// from heap lag; sol r2 R2-2: a take whose n identifies no document is
// estimated from the shared n, never refused by it). A signal that cannot
// be read estimates by the record alone and the take stays queued until a
// reading (decide admits nothing without one).
func (a *ChildAdmission) classify(kind, docID string, n, parent, tmp int64, durable bool, self *reservation) (res *reservation, err error) {
	est, warm := a.record.estimate(kind, n)
	res = &reservation{est: est, cold: !warm}
	if peak, refused := a.record.refused(kind, n); refused {
		err := &ChildTooLarge{Kind: kind, N: n, Peak: peak, Parent: parent, Tmp: tmp, Floor: a.floor(self)}
		common.Warn(admissionRefusedLine, zap.String("kind", kind), zap.String("doc_id", docID), zap.Error(err))
		return nil, err
	}
	reading, readErr := a.signal.Read()
	if readErr != nil {
		common.Warn(admissionUnreadableLine, zap.String("kind", kind), zap.String("doc_id", docID), zap.Error(readErr))
		return res, nil
	}
	floor := a.floor(self)
	if peak, refused := a.record.evidence(kind, n, parent, tmp, floor, reading.Limit); durable && refused {
		// Durable: the GC step first, then the floor and the limit again.
		a.gcLocked()
		if reread, err := a.signal.Read(); err == nil {
			reading = reread
		}
		floor = a.floor(self)
		if peak, refused = a.record.evidence(kind, n, parent, tmp, floor, reading.Limit); refused {
			err := &ChildTooLarge{Kind: kind, N: n, Peak: peak, Parent: parent, Tmp: tmp, Floor: floor, Limit: reading.Limit}
			common.Warn(admissionRefusedLine, zap.String("kind", kind), zap.String("doc_id", docID), zap.Error(err))
			return nil, err
		}
	}
	if warm && est+parent+tmp+floor > reading.Limit {
		common.Info(admissionColdFitLine, zap.String("kind", kind), zap.String("doc_id", docID), zap.Int64("n", n), zap.Int64("est", est),
			zap.Int64("parent", parent), zap.Int64("tmp", tmp), zap.Int64("floor", floor), zap.Int64("limit", reading.Limit))
		res.cold, res.est = true, 0
	}
	return res, nil
}

// floor is the part of U this process cannot release: its live bytes minus
// the payloads and request copies other takes are known to hold (releasable
// by the progress step). mu is held.
func (a *ChildAdmission) floor(self *reservation) int64 {
	return max(0, a.live()-a.known(self))
}

// known is the bytes the other takes hold: queued payloads not yet released
// and the in-flight takes' parent bytes and payloads. mu is held.
func (a *ChildAdmission) known(self *reservation) int64 {
	var known int64
	for _, r := range a.waiters {
		if r != self && r.take.Payload != nil && !r.released {
			known += r.take.Payload.Bytes
		}
	}
	for _, r := range a.inflight {
		if r != self {
			known += r.take.ParentBytes + r.payloadBytes()
		}
	}
	return known
}

// payloadBytes is the take's resident payload (0 while released).
func (r *reservation) payloadBytes() int64 {
	if r.take.Payload == nil || (r.released && !r.restored) {
		return 0
	}
	return r.take.Payload.Bytes
}

// Admit admits one child: it returns once the take is in flight (a cold take
// alone, a warm take with its reservation fitting), with the caller's
// context error when the wait ended, errNoHeadroom for a tryOnce take that
// did not fit, ErrChildTooLarge on R4's evidence.
func (a *ChildAdmission) Admit(ctx context.Context, take childTake) (*ChildGrant, error) {
	if a == nil {
		return nil, errNoChildExclusion
	}
	a.mu.Lock()
	defer a.mu.Unlock()
	res, err := a.classify(take.Kind, take.DocID, take.N, take.ParentBytes, take.TmpBytes, take.Durable, nil)
	if err != nil {
		return nil, err
	}
	res.take, res.arrived, res.wait = take, time.Now(), make(chan struct{})
	if take.TryOnce {
		return a.tryOnce(res)
	}
	if res.cold {
		a.pending = append(a.pending, res)
		common.Info(admissionColdLine, zap.String("kind", take.Kind), zap.String("doc_id", take.DocID), zap.Int64("n", take.N),
			zap.Int("in_flight", len(a.inflight)), zap.Int("queued", len(a.waiters)))
	} else {
		a.waiters = append(a.waiters, res)
	}
	a.startClock()
	a.decide()
	waited := false
	for !res.admitted {
		if !waited {
			waited = true
			common.Info(admissionWaitLine, zap.String("kind", take.Kind), zap.String("doc_id", take.DocID), zap.Int64("n", take.N),
				zap.Int64("res", res.reserved()), zap.Bool("cold", res.cold), zap.Int("position", a.position(res)),
				zap.Int("in_flight", len(a.inflight)))
		}
		if res.progress && len(a.inflight) == 0 && len(a.waiters) > 0 && a.waiters[0] == res {
			res.progress = false
			a.progressRule(res)
			continue
		}
		if err := a.wait(ctx); err != nil {
			// Another goroutine's decide may have admitted the take while this
			// one waited for mu: an admitted reservation leaves in flight, a
			// queued one leaves its queue (astra r1 F1).
			if res.admitted {
				a.remove(res)
			} else {
				a.drop(res)
			}
			a.decide()
			return nil, err
		}
	}
	if waited {
		common.Info(admissionWaitedLine, zap.String("kind", take.Kind), zap.String("doc_id", take.DocID), zap.Int64("n", take.N),
			zap.Float64("wait_seconds", time.Since(res.arrived).Seconds()))
	}
	if res.released && !res.restored {
		// The payload was dropped while the take waited; it comes back before
		// the child spawns, as part of the take's own reservation.
		a.mu.Unlock()
		err := take.Payload.Restore(ctx)
		a.mu.Lock()
		if err != nil {
			a.remove(res)
			a.decide()
			return nil, err
		}
		res.restored = true
	}
	return a.grant(res), nil
}

// tryOnce is a look-ahead take: admitted only when warm, nothing cold is
// pending or in flight, no wait take is queued and it fits now. mu is held.
func (a *ChildAdmission) tryOnce(res *reservation) (*ChildGrant, error) {
	if res.cold || len(a.pending) > 0 || a.coldInFlight() || len(a.waiters) > 0 {
		a.noHeadroom++
		return nil, errNoHeadroom
	}
	snap, err := a.read()
	if err != nil || !a.fits(snap, res) {
		a.noHeadroom++
		return nil, errNoHeadroom
	}
	a.admit(res, snap.reading)
	return a.grant(res), nil
}

// grant builds the admitted take's grant. mu is held.
func (a *ChildAdmission) grant(res *reservation) *ChildGrant {
	g := &ChildGrant{a: a, res: res}
	g.release = sync.OnceFunc(func() {
		a.mu.Lock()
		defer a.mu.Unlock()
		a.remove(res)
		a.decide()
	})
	return g
}

// decide admits what the state allows, in order: nothing while a cold child
// is in flight; the first pending cold take once nothing is in flight (new
// warm takes wait meanwhile); else the warm head while it fits. A head that
// does not fit with nothing in flight is handed the progress rule. mu is
// held.
func (a *ChildAdmission) decide() {
	defer a.broadcast()
	if a.coldInFlight() {
		return
	}
	if len(a.waiters) == 0 && len(a.pending) == 0 {
		a.stopClock()
		return
	}
	// Nothing is admitted without a reading, a pending cold take included
	// (design 3.1: an unreadable signal stays queued; sol r1 F7).
	snap, err := a.read()
	if err != nil {
		head := a.pending
		if len(a.waiters) > 0 {
			head = a.waiters
		}
		common.Warn(admissionUnreadableLine, zap.String("kind", head[0].take.Kind), zap.String("doc_id", head[0].take.DocID), zap.Error(err))
		return
	}
	if len(a.pending) > 0 {
		if len(a.inflight) == 0 {
			var res *reservation
			res, a.pending = popFront(a.pending)
			a.admit(res, snap.reading)
		}
		return
	}
	for len(a.waiters) > 0 && a.fits(snap, a.waiters[0]) {
		var res *reservation
		res, a.waiters = popFront(a.waiters)
		a.admit(res, snap.reading)
	}
	if len(a.waiters) > 0 && len(a.inflight) == 0 {
		a.waiters[0].progress = true
	}
	if len(a.waiters) == 0 && len(a.pending) == 0 {
		a.stopClock()
	}
}

// progressRule is the idle state (nothing in flight, the head does not fit):
// the GC step, the head, else the first later waiter that fits, else the
// release step, then the foreign / no-foreign branch. mu is held; the GC
// step and the releases run without it.
func (a *ChildAdmission) progressRule(head *reservation) {
	// Whatever this admits is woken now, not on the next tick (astra r1 F5a).
	defer a.broadcast()
	a.gcLocked()
	if a.admitIdle(head) {
		return
	}
	for {
		youngest := a.youngestUnreleased(head)
		if youngest == nil {
			break
		}
		youngest.released = true
		a.releases++
		common.Info(admissionReleasedLine, zap.String("doc_id", youngest.take.DocID), zap.String("kind", youngest.take.Kind),
			zap.Int64("bytes", youngest.take.Payload.Bytes), zap.String("head_doc_id", head.take.DocID))
		// Under mu: the release takes the holder's lock only and does no I/O,
		// so no decide can admit and restore the waiter in between (astra r1
		// F2, sol r1 F5).
		youngest.take.Payload.Release()
		if a.hookReleasing != nil {
			a.hookReleasing()
		}
		a.gcLocked()
		if a.admitIdle(head) {
			return
		}
	}
	if len(a.inflight) > 0 || len(a.waiters) == 0 || a.waiters[0] != head {
		return
	}
	snap, err := a.read()
	if err != nil {
		common.Warn(admissionUnreadableLine, zap.String("kind", head.take.Kind), zap.String("doc_id", head.take.DocID), zap.Error(err))
		return
	}
	// The host may have freed since admitIdle's reading. The branches below
	// rest on this one reading, so what fits it is admitted warm, never cold
	// (RC-811).
	if a.admitFitting(snap) {
		return
	}
	// Foreign: another live process resident in the container, or host
	// pressure from other processes (the head would fit the cgroup's headroom
	// and does not fit the host's). Either ends on its own; the head waits on
	// the clock.
	reading := snap.reading
	foreign, hostPressure := a.foreign(), a.fitsCgroup(snap, head) && !a.fits(snap, head)
	if foreign > 0 || hostPressure {
		a.noProgress++
		common.Warn(admissionNoProgressLine, zap.String("kind", head.take.Kind), zap.String("doc_id", head.take.DocID),
			zap.Int64("n", head.take.N), zap.Int64("res", head.reserved()), zap.Int64("used", reading.Used), zap.Int64("limit", reading.Limit),
			zap.Int64("host_avail", reading.HostAvail), zap.Bool("host_pressure", hostPressure),
			zap.Int64("foreign_processes", foreign), zap.Int64("foreign_bytes", max(0, reading.Used-a.live())), zap.Int("released", a.releasedCount()))
		return
	}
	// Nothing foreign, nothing to release: the only uncertainty is the
	// estimate. The head runs cold, alone, and is observed.
	common.Info(admissionColdLine, zap.String("kind", head.take.Kind), zap.String("doc_id", head.take.DocID), zap.Int64("n", head.take.N),
		zap.Int("in_flight", 0), zap.Int("queued", len(a.waiters)-1), zap.String("reason", "no progress"))
	head.cold, head.est = true, 0
	_, a.waiters = popFront(a.waiters)
	a.admit(head, reading)
}

// admitIdle re-reads and admits what fits that reading (admitFitting). mu is
// held.
func (a *ChildAdmission) admitIdle(head *reservation) bool {
	if len(a.inflight) > 0 || len(a.pending) > 0 || len(a.waiters) == 0 || a.waiters[0] != head {
		return true // the state changed under the GC step; decide takes over
	}
	snap, err := a.read()
	if err != nil {
		return false
	}
	return a.admitFitting(snap)
}

// admitFitting admits the head, else the first later waiter that fits snap
// (allowed only while nothing is in flight). mu is held.
func (a *ChildAdmission) admitFitting(snap memSnapshot) bool {
	for _, res := range a.waiters {
		if a.fits(snap, res) {
			a.waiters = without(a.waiters, res)
			a.admit(res, snap.reading)
			return true
		}
	}
	return false
}

// youngestUnreleased is the last-arrived queued waiter with a payload not
// yet released, never the head. mu is held.
func (a *ChildAdmission) youngestUnreleased(head *reservation) *reservation {
	for i := len(a.waiters) - 1; i > 0; i-- {
		if res := a.waiters[i]; res != head && res.take.Payload != nil && !res.released {
			return res
		}
	}
	return nil
}

func (a *ChildAdmission) releasedCount() int {
	n := 0
	for _, res := range a.waiters {
		if res.released {
			n++
		}
	}
	return n
}

// gcLocked runs the GC step with mu released.
func (a *ChildAdmission) gcLocked() {
	a.mu.Unlock()
	a.gc()
	a.mu.Lock()
}

// memSnapshot is one consistent observation for a fit decision: the
// in-flight trees sampled before the signal was read, so a credit never
// uses a tree newer than the U it is credited against (astra r1 F3).
type memSnapshot struct {
	reading MemReading
	live    map[*reservation][2]int64
}

// read takes the in-flight children's live samples, then reads the signal.
// mu is held.
func (a *ChildAdmission) read() (memSnapshot, error) {
	snap := memSnapshot{live: make(map[*reservation][2]int64, len(a.inflight))}
	for _, r := range a.inflight {
		if r.supervisor != nil {
			tree, landed := r.supervisor.live()
			snap.live[r] = [2]int64{tree, landed}
		}
	}
	reading, err := a.signal.Read()
	snap.reading = reading
	return snap, err
}

// fits is the warm fit condition for res against the snapshot with the
// reservations in flight: Σ_i max(0, res_i - tree_i - landed_i) + res <=
// the headroom, min(L - U, the host's MemAvailable), and tmp_avail - Σ_i
// max(0, tmp_i - landed_i) >= tmp. mu is held.
func (a *ChildAdmission) fits(snap memSnapshot, res *reservation) bool {
	return a.fitsWithin(snap, res, snap.reading.Headroom())
}

// fitsCgroup is fits against the cgroup's headroom alone: what a take
// would have with no host pressure.
func (a *ChildAdmission) fitsCgroup(snap memSnapshot, res *reservation) bool {
	return a.fitsWithin(snap, res, snap.reading.Limit-snap.reading.Used)
}

func (a *ChildAdmission) fitsWithin(snap memSnapshot, res *reservation, headroom int64) bool {
	var remaining, tmpHeld int64
	for _, r := range a.inflight {
		live := snap.live[r]
		remaining += max(0, r.reserved()-live[0]-live[1])
		tmpHeld += max(0, r.take.TmpBytes-live[1])
	}
	return remaining+res.reserved() <= headroom && snap.reading.TmpAvail-tmpHeld >= res.take.TmpBytes
}

// reserved is the take's reservation: est + parentBytes + tmpBytes, plus
// its payload while that is released (restored as part of the admission).
func (r *reservation) reserved() int64 {
	res := r.est + r.take.ParentBytes + r.take.TmpBytes
	if r.released && !r.restored && r.take.Payload != nil {
		res += r.take.Payload.Bytes
	}
	return res
}

// admit moves res into flight with its supervisor. mu is held.
func (a *ChildAdmission) admit(res *reservation, reading MemReading) {
	res.admitted = true
	res.supervisor = &childSupervisor{proc: a.proc, interval: a.sample, signal: a.signal, workdir: res.take.Workdir, self: a.selfPid,
		reaped: func(obs childObservation) { a.reaped(res, obs) }}
	a.inflight = append(a.inflight, res)
	mode := "wait"
	if res.take.TryOnce {
		mode = "try_once"
	}
	common.Info(admissionAdmitLine, zap.String("kind", res.take.Kind), zap.String("doc_id", res.take.DocID), zap.Int64("n", res.take.N),
		zap.String("mode", mode), zap.Bool("cold", res.cold), zap.Int64("est", res.est), zap.Int64("parent", res.take.ParentBytes),
		zap.Int64("tmp", res.take.TmpBytes), zap.Int64("res", res.reserved()),
		zap.Int64("used", reading.Used), zap.Int64("limit", reading.Limit), zap.Int64("host_avail", reading.HostAvail),
		zap.Int("in_flight", len(a.inflight)), zap.Float64("wait_seconds", time.Since(res.arrived).Seconds()))
}

// reaped records the child's observation: a completed child enters the
// record (an underrun counted); a child the kernel killed rolls the record
// back and, when the child was the cgroup (cold, nothing else known resident,
// no foreign task at the last sample), is a refusal observation at its n.
func (a *ChildAdmission) reaped(res *reservation, obs childObservation) {
	a.mu.Lock()
	defer a.mu.Unlock()
	fields := []zap.Field{zap.String("kind", res.take.Kind), zap.String("doc_id", res.take.DocID), zap.Int64("n", res.take.N),
		zap.Int("pid", obs.Pid), zap.Int64("peak", obs.Peak), zap.Int64("rusage", obs.Rusage), zap.Int64("hwm", obs.HWM),
		zap.Int("members", obs.Members), zap.Int("samples", obs.Samples), zap.Bool("cold", res.cold), zap.Int64("est", res.est),
		zap.Bool("exited", obs.Exited), zap.Int("exit_code", obs.ExitCode), zap.Bool("oom_killed", obs.OOMKilled),
		zap.Bool("unreadable", obs.Unreadable)}
	res.reaped, res.oomKilled = true, obs.OOMKilled
	switch {
	case obs.Exited && obs.ExitCode == 0:
		a.record.observe(res.take.Kind, res.take.N, obs.Peak, res.est)
		if res.est > 0 {
			fields = append(fields, zap.Float64("actual_over_est", float64(obs.Peak)/float64(res.est)))
		}
	case obs.OOMKilled:
		// A refusal needs the cgroup's own exhaustion (memory.events oom, which
		// a global OOM does not raise: sol r1 F2, V6), a size that identifies the
		// document, and the child alone: cold, nothing else known resident, no
		// foreign process and U − tree ≤ floor at the last live sample (sol r2
		// R2-1). The byte term is read on the user part (anon + shmem of the
		// cgroup, RssAnon + RssShmem of the tree; the child's workdir is its
		// own shmem): U holds no page cache, and the kernel's classes are in
		// no tree.
		floor := a.floor(res)
		resident := obs.User - obs.TreeUser - obs.Landed
		alone := res.cold && res.take.Durable && obs.CgroupOOM && a.known(res) == 0 && obs.Live && !obs.Foreign && resident <= floor
		a.record.killed(res.take.Kind, res.take.N, alone, costRefusal{peak: obs.Peak, used: obs.Used, tree: obs.Tree, floor: floor})
		if alone {
			var limit int64
			if reading, err := a.signal.Read(); err == nil {
				limit = reading.Limit
			}
			res.refusal = &ChildTooLarge{Kind: res.take.Kind, N: res.take.N, Peak: obs.Peak, Parent: res.take.ParentBytes,
				Tmp: res.take.TmpBytes, Floor: floor, Limit: limit}
		}
		fields = append(fields, zap.Bool("refusal", alone), zap.Bool("cgroup_oom", obs.CgroupOOM), zap.Int64("used", obs.Used),
			zap.Int64("tree", obs.Tree), zap.Int64("user", obs.User), zap.Int64("tree_user", obs.TreeUser), zap.Int64("landed", obs.Landed),
			zap.Int64("resident", resident), zap.Int64("floor", floor), zap.Bool("live", obs.Live), zap.Bool("foreign", obs.Foreign))
	}
	common.Info(admissionReapLine, fields...)
}

// RunEnded is a run returning: its source and copies are garbage; with a
// wait take queued the GC step runs before the wake so the re-read sees the
// drop; an empty queue pays nothing.
func (a *ChildAdmission) RunEnded() {
	if a == nil {
		return
	}
	a.mu.Lock()
	defer a.mu.Unlock()
	if len(a.waiters) > 0 {
		a.gcLocked()
	}
	a.decide()
}

func (a *ChildAdmission) coldInFlight() bool {
	for _, r := range a.inflight {
		if r.cold {
			return true
		}
	}
	return false
}

// position is res's place among the queued takes (1 the head). mu is held.
func (a *ChildAdmission) position(res *reservation) int {
	for i, r := range a.waiters {
		if r == res {
			return i + 1
		}
	}
	for i, r := range a.pending {
		if r == res {
			return i + 1
		}
	}
	return 0
}

// drop removes a take whose wait ended from the queues. mu is held.
func (a *ChildAdmission) drop(res *reservation) {
	a.waiters = without(a.waiters, res)
	a.pending = without(a.pending, res)
}

// remove ends an in-flight reservation. mu is held.
func (a *ChildAdmission) remove(res *reservation) {
	a.inflight = without(a.inflight, res)
	a.drop(res)
}

// without removes res from list, clearing the vacated slot so the backing
// array keeps no reservation (and its payload closures) alive (sol r1 F6).
func without(list []*reservation, res *reservation) []*reservation {
	for i, r := range list {
		if r == res {
			copy(list[i:], list[i+1:])
			list[len(list)-1] = nil
			return list[:len(list)-1]
		}
	}
	return list
}

// popFront takes the head of list, clearing its slot.
func popFront(list []*reservation) (*reservation, []*reservation) {
	head := list[0]
	return head, without(list, head)
}

// wait blocks, with mu released, until the state changes or ctx ends; mu is
// held again on return. A lost lease is reported alone, so no caller reads
// it as a user stop; any other end keeps the context error with its cause
// (a preempted look-ahead reads as cancelled and preempted).
func (a *ChildAdmission) wait(ctx context.Context) error {
	changed := a.changed
	a.mu.Unlock()
	defer a.mu.Lock()
	select {
	case <-changed:
		return nil
	case <-ctx.Done():
		if a.hookBeforeRelock != nil {
			a.hookBeforeRelock()
		}
		cause := context.Cause(ctx)
		switch err := ctx.Err(); {
		case errors.Is(cause, errLeaseLost):
			return cause
		case cause == err:
			return err
		default:
			return fmt.Errorf("%w (%w)", err, cause)
		}
	}
}

func (a *ChildAdmission) broadcast() {
	close(a.changed)
	a.changed = make(chan struct{})
}

// startClock runs the wake clock while a take is queued: every period the
// signal is re-read and the queue decided, which is what makes memory freed
// by another process in the cgroup and heap returned by the runtime
// reachable without an event. mu is held.
func (a *ChildAdmission) startClock() {
	if a.clockStop != nil {
		return
	}
	stop := make(chan struct{})
	a.clockStop = stop
	go func() {
		ticker := time.NewTicker(a.clock)
		defer ticker.Stop()
		for {
			select {
			case <-stop:
				return
			case <-ticker.C:
				a.mu.Lock()
				a.ticks++
				a.decide()
				a.mu.Unlock()
			}
		}
	}()
}

// stopClock stops the clock once nothing is queued. mu is held.
func (a *ChildAdmission) stopClock() {
	if a.clockStop != nil && len(a.waiters) == 0 && len(a.pending) == 0 {
		close(a.clockStop)
		a.clockStop = nil
	}
}

// Dump logs the record's state (the measurement's record line).
func (a *ChildAdmission) Dump() {
	if a == nil {
		return
	}
	a.mu.Lock()
	defer a.mu.Unlock()
	reading, err := a.signal.Read()
	common.Info(admissionRecordLine, append(a.record.dump(), zap.Int("ticks", a.ticks), zap.Int("releases", a.releases),
		zap.Int("no_progress_ticks", a.noProgress), zap.Int("no_headroom", a.noHeadroom), zap.Int64("used", reading.Used),
		zap.Int64("limit", reading.Limit), zap.Int64("host_avail", reading.HostAvail), zap.NamedError("signal_error", err))...)
}
