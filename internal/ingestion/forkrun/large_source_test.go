package forkrun

import (
	"context"
	"errors"
	"reflect"
	"sync/atomic"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/visioncanonical"
)

// Pins of the large-source gate (p5_u2_gate_design.md G1): one fork source
// above largeSource held at a time, on both paths that read a source (Run and
// EnrichmentBackfill.Queue), and how each failure maps.

// lowerLargeSource makes the test fixtures' sources large.
func lowerLargeSource(t *testing.T) {
	t.Helper()
	previous := largeSource
	largeSource = 4
	t.Cleanup(func() { largeSource = previous })
}

// gateStore logs the source read into the lock registry.
type gateStore struct {
	*fakeStore
	reg *memLocks
}

func (s gateStore) SourceBytes(ctx context.Context, doc *entity.Document) ([]byte, error) {
	s.reg.log("source")
	return s.fakeStore.SourceBytes(ctx, doc)
}

// gateSidecar logs each call into the lock registry; with blockCanonical a
// canonical call returns the bare context error once its context ends, as
// visioncanonical.Call does.
type gateSidecar struct {
	*fakeSidecar
	reg            *memLocks
	blockCanonical bool
}

func (s gateSidecar) Plan(ctx context.Context, request visioncanonical.PlanRequest) (*visioncanonical.PlanResult, error) {
	s.reg.log("plan")
	return s.fakeSidecar.Plan(ctx, request)
}

func (s gateSidecar) Canonical(ctx context.Context, request []byte, expected visioncanonical.Expected, workdir string) (*visioncanonical.Result, error) {
	s.reg.log("canonical")
	if s.blockCanonical {
		select {
		case <-ctx.Done():
			return nil, ctx.Err()
		case <-time.After(5 * time.Second):
			return nil, errors.New("the canonical call never saw the lost gate")
		}
	}
	return s.fakeSidecar.Canonical(ctx, request, expected, workdir)
}

func (s gateSidecar) Index(ctx context.Context, request visioncanonical.IndexRequest, attempt IndexAttempt) (*visioncanonical.IndexResult, error) {
	s.reg.log("index")
	return s.fakeSidecar.Index(ctx, request, attempt)
}

// gateRunner is testRunner over the logging store and sidecar, with the gate
// on reg; waits records the wait each gate lock was asked for.
func gateRunner(t *testing.T, reg *memLocks, sidecar *fakeSidecar, store *fakeStore, purger *fakePurger, waits *[]time.Duration) *Runner {
	runner := testRunner(sidecar, store, purger)
	runner.Sidecar = gateSidecar{fakeSidecar: sidecar, reg: reg}
	runner.Store = gateStore{fakeStore: store, reg: reg}
	runner.LockTTL, runner.LockRenewEvery = time.Minute, 10*time.Millisecond
	runner.LargeSourceLock = func(key string, wait time.Duration) Lock {
		if waits != nil {
			*waits = append(*waits, wait)
		}
		return reg.lock(key, wait)
	}
	return runner
}

func gateStoreFixture() *fakeStore {
	return &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1}}
}

// holdGateElsewhere takes the gate as another document's run.
func holdGateElsewhere(t *testing.T, reg *memLocks) Lock {
	t.Helper()
	other := reg.lock(LargeSourceLease, 0)
	if ok, _ := other.AcquireWithin(context.Background()); !ok {
		t.Fatal("gate not taken")
	}
	return other
}

// TestLargeSourceBoundsPairWithThePythonBound pins G2's numbers: the source
// bound is canonical.py MAX_SOURCE (512 MiB), the gate's threshold is the old
// bound and below it, and a run waits 48 h.
func TestLargeSourceBoundsPairWithThePythonBound(t *testing.T) {
	const pythonMaxSource = 536870912 // canonical.py MAX_SOURCE
	if maxSource != pythonMaxSource || largeSource != 128<<20 || largeSource >= maxSource || LargeSourceWait != 48*time.Hour {
		t.Fatalf("maxSource %d, largeSource %d, wait %v", maxSource, largeSource, LargeSourceWait)
	}
}

// A source at or below largeSource is read without the gate.
func TestRunnerReadsASmallSourceWithoutTheGate(t *testing.T) {
	reg := newMemLocks()
	runner := gateRunner(t, reg, &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}, gateStoreFixture(), &fakePurger{}, nil)
	if _, err := runner.Run(context.Background(), testInput(), nil); err != nil {
		t.Fatal(err)
	}
	if want := []string{"source", "plan", "canonical", "index", "canonical", "index"}; !reflect.DeepEqual(reg.snapshot(), want) {
		t.Fatalf("events = %v; want %v (no gate)", reg.snapshot(), want)
	}
}

// A large source is read under the gate, taken before the read with the 48 h
// wait and held until Run returns: on success and on failure.
func TestRunnerHoldsTheGateAroundALargeSource(t *testing.T) {
	lowerLargeSource(t)
	for name, indexErr := range map[string]error{"success": nil, "failure": errors.New("index process exited 1")} {
		t.Run(name, func(t *testing.T) {
			reg := newMemLocks()
			var waits []time.Duration
			sidecar := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t), indexErr: indexErr}
			runner := gateRunner(t, reg, sidecar, gateStoreFixture(), &fakePurger{}, &waits)
			_, err := runner.Run(context.Background(), testInput(), nil)
			want := []string{"acquire " + LargeSourceLease, "source", "plan", "canonical", "index", "canonical", "index", "release " + LargeSourceLease}
			if indexErr != nil {
				want = []string{"acquire " + LargeSourceLease, "source", "plan", "canonical", "index", "release " + LargeSourceLease}
			}
			if !errors.Is(err, indexErr) || !reflect.DeepEqual(reg.snapshot(), want) {
				t.Fatalf("err = %v, events = %v; want %v", err, reg.snapshot(), want)
			}
			if !reflect.DeepEqual(waits, []time.Duration{LargeSourceWait}) {
				t.Fatalf("gate waits = %v; want one of LargeSourceWait", waits)
			}
		})
	}
}

// A second large run waits while another holds the gate, then proceeds.
func TestRunnerWaitsForTheGateThenProceeds(t *testing.T) {
	lowerLargeSource(t)
	reg := newMemLocks()
	other := holdGateElsewhere(t, reg)
	runner := gateRunner(t, reg, &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}, gateStoreFixture(), &fakePurger{}, nil)
	go func() {
		time.Sleep(100 * time.Millisecond)
		other.Release(context.Background())
	}()
	if _, err := runner.Run(context.Background(), testInput(), nil); err != nil {
		t.Fatal(err)
	}
	events := reg.snapshot()
	if len(events) < 4 || events[0] != "acquire "+LargeSourceLease || events[1] != "release "+LargeSourceLease ||
		events[2] != "acquire "+LargeSourceLease || events[3] != "source" {
		t.Fatalf("events = %v; want the other holder's release before this run's gate and read", events)
	}
}

// The wait expiring fails the run with ErrLargeSourceBusy before any read,
// plan, purge or ledger write.
func TestRunnerGateTimeoutIsBusyWithoutAWrite(t *testing.T) {
	lowerLargeSource(t)
	reg := newMemLocks()
	store := gateStoreFixture()
	store.prior = []*entity.Task{{ID: "prior-range", DocID: "docling_outline"}}
	sidecar := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}
	purger := &fakePurger{}
	runner := gateRunner(t, reg, sidecar, store, purger, nil)
	var released []string
	runner.LargeSourceLock = func(string, time.Duration) Lock { return guardLock{free: false, released: &released} }
	_, err := runner.Run(context.Background(), testInput(), nil)
	if !errors.Is(err, ErrLargeSourceBusy) || LeaseLost(context.Background(), err) || errors.Is(err, context.Canceled) {
		t.Fatalf("err = %v; want ErrLargeSourceBusy", err)
	}
	if len(reg.snapshot()) != 0 || sidecar.planned != 0 || purger.calls != 0 || len(store.ledger) != 0 {
		t.Fatalf("events %v, plans %d, purges %d, ledger %d; want nothing", reg.snapshot(), sidecar.planned, purger.calls, len(store.ledger))
	}
}

// A stop during the wait returns the context error (STOPPED); a run lease
// lost during the wait returns as a lost lease (redelivery), not as busy.
func TestRunnerStopOrLostLeaseDuringTheGateWait(t *testing.T) {
	lowerLargeSource(t)
	for name, cause := range map[string]error{"stop": context.Canceled, "lost run lease": errLeaseLost} {
		t.Run(name, func(t *testing.T) {
			reg := newMemLocks()
			holdGateElsewhere(t, reg)
			sidecar := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}
			runner := gateRunner(t, reg, sidecar, gateStoreFixture(), &fakePurger{}, nil)
			ctx, cancel := context.WithCancelCause(context.Background())
			time.AfterFunc(50*time.Millisecond, func() { cancel(cause) })
			_, err := runner.Run(ctx, testInput(), nil)
			if err == nil || errors.Is(err, ErrLargeSourceBusy) || sidecar.planned != 0 || len(reg.snapshot()) != 1 {
				t.Fatalf("err = %v, plans %d, events %v; want the wait ended before any read", err, sidecar.planned, reg.snapshot())
			}
			if cause == errLeaseLost {
				if !LeaseLost(ctx, err) {
					t.Fatalf("err = %v; want a lost lease", err)
				}
				return
			}
			if !errors.Is(err, context.Canceled) || LeaseLost(ctx, err) {
				t.Fatalf("err = %v; want the context error", err)
			}
		})
	}
}

// R2-1: a gate lease lost during a range ends the canonical call with a bare
// context.Canceled; Run reports it as a lost lease against the caller's own
// context, never as a user stop.
func TestRunnerLostGateIsALostLeaseNotAStop(t *testing.T) {
	lowerLargeSource(t)
	reg := newMemLocks()
	sidecar := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}
	runner := gateRunner(t, reg, sidecar, gateStoreFixture(), &fakePurger{}, nil)
	runner.Sidecar = gateSidecar{fakeSidecar: sidecar, reg: reg, blockCanonical: true}
	renew := &atomic.Bool{}
	runner.LockTTL, runner.LockRenewEvery = 60*time.Millisecond, 20*time.Millisecond
	runner.LargeSourceLock = func(key string, wait time.Duration) Lock {
		return lapsingLock{Lock: reg.lock(key, wait), renew: renew}
	}
	parent := context.Background()
	done := make(chan error, 1)
	go func() {
		_, err := runner.Run(parent, testInput(), nil)
		done <- err
	}()
	var err error
	select {
	case err = <-done:
	case <-time.After(5 * time.Second):
		t.Fatal("the run never saw the lost gate")
	}
	if !LeaseLost(parent, err) || errors.Is(err, context.Canceled) {
		t.Fatalf("err = %v; want a lost lease without context.Canceled", err)
	}
	if events := reg.snapshot(); events[len(events)-1] != "release "+LargeSourceLease {
		t.Fatalf("events = %v; want the gate released", events)
	}
}

// A large source without a configured gate is refused before the read.
func TestRunnerRefusesALargeSourceWithoutAGate(t *testing.T) {
	lowerLargeSource(t)
	reg := newMemLocks()
	sidecar := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}
	runner := gateRunner(t, reg, sidecar, gateStoreFixture(), &fakePurger{}, nil)
	runner.LargeSourceLock = nil
	_, err := runner.Run(context.Background(), testInput(), nil)
	if !errors.Is(err, errNoLargeSourceGate) || len(reg.snapshot()) != 0 || sidecar.planned != 0 {
		t.Fatalf("err = %v, events %v, plans %d; want a refusal before the read", err, reg.snapshot(), sidecar.planned)
	}
}

// ---- the backfill's Queue (F2, R2-2) ----

// gateBackfillStore logs the backfill's source read into the lock registry.
type gateBackfillStore struct {
	Store
	reg *memLocks
}

func (s gateBackfillStore) SourceBytes(ctx context.Context, doc *entity.Document) ([]byte, error) {
	s.reg.log("source")
	return s.Store.SourceBytes(ctx, doc)
}

// gateBackfill is backfillFixture with the gate on reg and the source read and
// the plan logged into it.
func gateBackfill(t *testing.T, reg *memLocks) (*EnrichmentBackfill, *backfillPlanner) {
	t.Helper()
	db, backfill, planner, _ := backfillFixture(t, common.COMPLETED, markerOn)
	markDue(t, db, "doc-1")
	backfill.Store = gateBackfillStore{Store: backfill.Store, reg: reg}
	backfill.LockTTL, backfill.LockRenewEvery = time.Minute, 10*time.Millisecond
	backfill.LargeSourceLock = reg.lock
	planner.during = func(context.Context) error {
		reg.log("plan")
		return nil
	}
	return backfill, planner
}

// A large source is read and planned under the gate, released when Queue
// returns; a small one never takes it.
func TestBackfillHoldsTheGateAroundALargeSource(t *testing.T) {
	reg := newMemLocks()
	backfill, _ := gateBackfill(t, reg)
	if outcome, _, err := backfill.Queue(context.Background(), "doc-1"); err != nil || outcome != BackfillQueued {
		t.Fatalf("small: %q, %v", outcome, err)
	}
	if want := []string{"source", "plan"}; !reflect.DeepEqual(reg.snapshot(), want) {
		t.Fatalf("small: events = %v; want %v", reg.snapshot(), want)
	}
	lowerLargeSource(t)
	reg = newMemLocks()
	backfill, _ = gateBackfill(t, reg)
	if outcome, _, err := backfill.Queue(context.Background(), "doc-1"); err != nil || outcome != BackfillQueued {
		t.Fatalf("large: %q, %v", outcome, err)
	}
	if want := []string{"acquire " + LargeSourceLease, "source", "plan", "release " + LargeSourceLease}; !reflect.DeepEqual(reg.snapshot(), want) {
		t.Fatalf("large: events = %v; want %v", reg.snapshot(), want)
	}
}

// A held gate gives ErrLargeSourceBusy without a read or a plan; over passes
// the marker is left and never counted, from retry_count 0 and from
// MaxEnrichmentRetries-1 alike.
func TestBackfillLeavesTheMarkerWhileTheGateIsHeld(t *testing.T) {
	lowerLargeSource(t)
	reg := newMemLocks()
	holdGateElsewhere(t, reg)
	backfill, planner := gateBackfill(t, reg)
	if _, _, err := backfill.Queue(context.Background(), "doc-1"); !errors.Is(err, ErrLargeSourceBusy) || LeaseLost(context.Background(), err) ||
		errors.Is(err, ErrNotAdmitted) || len(planner.calls) != 0 || len(reg.snapshot()) != 1 {
		t.Fatalf("queue: %v, plans %d, events %v; want busy before the read", err, len(planner.calls), reg.snapshot())
	}
	db := backfill.Rows.DB
	for _, start := range []int64{0, MaxEnrichmentRetries - 1} {
		if err := db.Model(&entity.Task{}).Where("id = ?", enrichmentMarkerID("doc-1")).UpdateColumn("retry_count", start).Error; err != nil {
			t.Fatal(err)
		}
		for pass := range 4 {
			got, err := backfill.ResolveMarker(context.Background(), dueMarker(t, db, "doc-1"))
			if m := markerOf(t, db, "doc-1"); got != MarkerLeft || err != nil || m == nil || m.RetryCount != start {
				t.Fatalf("from %d, pass %d: %q, %v, marker %+v; want left, retry_count %d", start, pass+1, got, err, m, start)
			}
		}
	}
	if len(planner.calls) != 0 {
		t.Fatalf("plans %d; want none while the gate is held", len(planner.calls))
	}
}

// A backfill without a configured gate leaves a large document's marker
// uncounted, never exhausts it.
func TestBackfillWithoutAGateLeavesTheMarker(t *testing.T) {
	lowerLargeSource(t)
	reg := newMemLocks()
	backfill, planner := gateBackfill(t, reg)
	backfill.LargeSourceLock = nil
	if _, _, err := backfill.Queue(context.Background(), "doc-1"); !errors.Is(err, ErrLargeSourceBusy) {
		t.Fatalf("queue: %v; want ErrLargeSourceBusy", err)
	}
	db := backfill.Rows.DB
	for pass := range MaxEnrichmentRetries + 1 {
		got, err := backfill.ResolveMarker(context.Background(), dueMarker(t, db, "doc-1"))
		if m := markerOf(t, db, "doc-1"); got != MarkerLeft || err != nil || m == nil || m.RetryCount != 0 {
			t.Fatalf("pass %d: %q, %v, marker %+v; want left, uncounted", pass+1, got, err, m)
		}
	}
	if len(planner.calls) != 0 || len(reg.snapshot()) != 0 {
		t.Fatalf("plans %d, events %v; want nothing", len(planner.calls), reg.snapshot())
	}
}

// A gate lost during the backfill's plan is a lost lease: the marker is left,
// not counted as the document's failure.
func TestBackfillLostGateLeavesTheMarker(t *testing.T) {
	lowerLargeSource(t)
	reg := newMemLocks()
	backfill, planner := gateBackfill(t, reg)
	renew := &atomic.Bool{}
	backfill.LockTTL, backfill.LockRenewEvery = 60*time.Millisecond, 20*time.Millisecond
	backfill.LargeSourceLock = func(key string, wait time.Duration) Lock {
		return lapsingLock{Lock: reg.lock(key, wait), renew: renew}
	}
	planner.during = func(ctx context.Context) error {
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-time.After(5 * time.Second):
			return errors.New("the plan never saw the lost gate")
		}
	}
	db := backfill.Rows.DB
	got, err := backfill.ResolveMarker(context.Background(), dueMarker(t, db, "doc-1"))
	if m := markerOf(t, db, "doc-1"); got != MarkerLeft || !LeaseLost(context.Background(), err) || errors.Is(err, context.Canceled) ||
		m == nil || m.RetryCount != 0 {
		t.Fatalf("%q, %v, marker %+v; want left as a lost lease, uncounted", got, err, m)
	}
}
