package forkrun

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"go.uber.org/zap"
	"go.uber.org/zap/zaptest/observer"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/visioncanonical"
)

// Pins of the look-ahead canonical pipeline and the per-call Docling
// directory (p5_range_parallel_design.md v3, U1-U4); the shape table and the
// mutants they kill are in p5_range_parallel_mutation.md.

// pipeWait bounds every wait of these fakes; a wait that runs out fails the test.
const pipeWait = 5 * time.Second

func sixPageRanges(n int) *visioncanonical.PlanResult {
	plan := &visioncanonical.PlanResult{QueueSuffix: "common", Refused: []string{}}
	for i := range n {
		plan.Ranges = append(plan.Ranges, visioncanonical.PlanRange{FromPage: int64(6 * i), ToPage: int64(6*i + 6), Digest: "0123456789abcdef"})
	}
	return plan
}

// pipeSidecar is fakeSidecar with per-range hooks and a trace of every
// call's start and end, by the range's plan ordinal.
type pipeSidecar struct {
	*fakeSidecar
	canonical func(ctx context.Context, i int) error
	index     func(ctx context.Context, i int) error
	// parallel is the run's K: no canonical may start beyond the window.
	parallel int

	mu                    sync.Mutex
	trace                 []string
	inFlight, maxInFlight int
	indexDone             int
	beyond                []string
	timedOut              []string
	startedCanonical      map[int]bool
}

// ordinal is the plan ordinal of the range whose ledger id is id.
func (s *pipeSidecar) ordinal(id any) int {
	for i, rng := range s.plan.Ranges {
		if ledgerID("task-1", "log-1", i, rng) == id {
			return i
		}
	}
	panic(fmt.Sprintf("no range has ledger id %v", id))
}

func (s *pipeSidecar) begin(kind string, i int) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.trace = append(s.trace, fmt.Sprintf("%s %d", kind, i))
	if kind == "canonical" {
		if s.startedCanonical == nil {
			s.startedCanonical = map[int]bool{}
		}
		if s.startedCanonical[i] {
			s.beyond = append(s.beyond, fmt.Sprintf("canonical %d started twice", i))
		}
		s.startedCanonical[i] = true
		s.inFlight++
		s.maxInFlight = max(s.maxInFlight, s.inFlight)
		if s.parallel > 0 && i >= s.indexDone+s.parallel {
			s.beyond = append(s.beyond, fmt.Sprintf("canonical %d with %d ranges indexed", i, s.indexDone))
		}
	}
}

func (s *pipeSidecar) end(kind string, i int) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.trace = append(s.trace, fmt.Sprintf("%s %d done", kind, i))
	if kind == "canonical" {
		s.inFlight--
	} else {
		s.indexDone++
	}
}

func (s *pipeSidecar) snapshot() []string {
	s.mu.Lock()
	defer s.mu.Unlock()
	return append([]string(nil), s.trace...)
}

// await waits until the trace holds event; it reports a timeout instead of
// hanging.
func (s *pipeSidecar) await(ctx context.Context, event string) error {
	deadline := time.After(pipeWait)
	for {
		for _, e := range s.snapshot() {
			if e == event {
				return nil
			}
		}
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-deadline:
			s.mu.Lock()
			s.timedOut = append(s.timedOut, event)
			s.mu.Unlock()
			return fmt.Errorf("%q never happened", event)
		case <-time.After(time.Millisecond):
		}
	}
}

// blockUntilCancelled is a canonical child that runs until its context ends
// and then returns the bare context error, as visioncanonical.Call does.
func (s *pipeSidecar) blockUntilCancelled(ctx context.Context, i int) error {
	select {
	case <-ctx.Done():
		return ctx.Err()
	case <-time.After(pipeWait):
		s.mu.Lock()
		s.timedOut = append(s.timedOut, fmt.Sprintf("canonical %d never cancelled", i))
		s.mu.Unlock()
		return errors.New("never cancelled")
	}
}

func (s *pipeSidecar) Canonical(ctx context.Context, request []byte, expected visioncanonical.Expected, workdir string) (*visioncanonical.Result, error) {
	var r struct {
		Task map[string]any `json:"task"`
	}
	if err := json.Unmarshal(request, &r); err != nil {
		return nil, err
	}
	i := s.ordinal(r.Task["id"])
	s.begin("canonical", i)
	defer s.end("canonical", i)
	if s.canonical != nil {
		if err := s.canonical(ctx, i); err != nil {
			return nil, err
		}
	}
	return s.fakeSidecar.Canonical(ctx, request, expected, workdir)
}

func (s *pipeSidecar) Index(ctx context.Context, request visioncanonical.IndexRequest, attempt IndexAttempt) (*visioncanonical.IndexResult, error) {
	i := s.ordinal(attempt.TaskID)
	s.begin("index", i)
	defer s.end("index", i)
	if s.index != nil {
		if err := s.index(ctx, i); err != nil {
			return nil, err
		}
	}
	return s.fakeSidecar.Index(ctx, request, attempt)
}

func newPipe(t *testing.T, ranges int, parallel int) *pipeSidecar {
	return &pipeSidecar{fakeSidecar: &fakeSidecar{plan: sixPageRanges(ranges), canonical: recordedDocling(t)}, parallel: parallel}
}

// pipeRunner is testRunner over sidecar with K and C, the look-ahead lock
// from locks (none when nil) and the default child budget (5).
func pipeRunner(sidecar *pipeSidecar, store *fakeStore, locks func(string, time.Duration) Lock, k, c int) *Runner {
	runner := testRunner(sidecar.fakeSidecar, store, &fakePurger{})
	runner.Sidecar = sidecar
	runner.CanonicalParallel, runner.LookaheadSlots, runner.LookaheadLock = k, c, locks
	runner.Children = NewChildBudget(5)
	runner.LockTTL, runner.LockRenewEvery = time.Minute, 10*time.Millisecond
	return runner
}

// sequentialTrace is today's interleaving of n ranges.
func sequentialTrace(n int) []string {
	var out []string
	for i := range n {
		out = append(out, fmt.Sprintf("canonical %d", i), fmt.Sprintf("canonical %d done", i), fmt.Sprintf("index %d", i), fmt.Sprintf("index %d done", i))
	}
	return out
}

// lookaheadEvents are reg's events on the look-ahead lock's keys and the
// most of its slots held at once.
func lookaheadEvents(reg *memLocks) (events []string, maxHeld int) {
	held := 0
	for _, e := range reg.snapshot() {
		if !strings.Contains(e, CanonicalLookaheadLease) || strings.HasSuffix(e, "#intent") {
			continue
		}
		events = append(events, e)
		if strings.HasPrefix(e, "acquire ") {
			held++
			maxHeld = max(maxHeld, held)
		} else {
			held--
		}
	}
	return events, maxHeld
}

func lookaheadHeld(reg *memLocks) []string {
	reg.mu.Lock()
	defer reg.mu.Unlock()
	var keys []string
	for key, held := range reg.held {
		if held && strings.Contains(key, CanonicalLookaheadLease) {
			keys = append(keys, key)
		}
	}
	return keys
}

func observeWarnings(t *testing.T) *observer.ObservedLogs {
	t.Helper()
	return observeLogs(t, zap.NewAtomicLevelAt(zap.WarnLevel))
}

func observeLogs(t *testing.T, level zap.AtomicLevel) *observer.ObservedLogs {
	t.Helper()
	core, logs := observer.New(level)
	previous := common.Logger
	common.Logger = zap.New(core)
	t.Cleanup(func() { common.Logger = previous })
	return logs
}

func pipeStore() *fakeStore {
	return &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1}}
}

// R1: with free slots, canonical calls run ahead within the window (never
// beyond the index position + K-1, never more than C slots), while the index,
// the Steps, the ledger, the counts and the fold are exactly the sequential
// run's.
func TestLookaheadIndexesInRangeOrderWithinTheWindowAndTheSlots(t *testing.T) {
	const ranges = 6
	for _, tc := range []struct{ k, c, ahead int }{{3, 2, 2}, {4, 1, 1}} {
		t.Run(fmt.Sprintf("K=%d C=%d", tc.k, tc.c), func(t *testing.T) {
			reg := newMemLocks()
			sidecar := newPipe(t, ranges, tc.k)
			// Calls started together overlap.
			sidecar.canonical = func(context.Context, int) error { time.Sleep(20 * time.Millisecond); return nil }
			// The index waits until the look-ahead it allows has started.
			sidecar.index = func(ctx context.Context, i int) error {
				if next := min(i+tc.ahead, ranges-1); next > i {
					return sidecar.await(ctx, fmt.Sprintf("canonical %d", next))
				}
				return nil
			}
			store, progress := pipeStore(), &recordedProgress{}
			out, err := pipeRunner(sidecar, store, reg.lock, tc.k, tc.c).Run(context.Background(), testInput(), progress)
			if err != nil {
				t.Fatal(err)
			}
			seqSidecar, seqStore, seqProgress := &fakeSidecar{plan: sixPageRanges(ranges), canonical: recordedDocling(t)}, pipeStore(), &recordedProgress{}
			want, err := testRunner(seqSidecar, seqStore, &fakePurger{}).Run(context.Background(), testInput(), seqProgress)
			if err != nil {
				t.Fatal(err)
			}
			if !reflect.DeepEqual(out, want) || !reflect.DeepEqual(progress.steps, seqProgress.steps) ||
				!reflect.DeepEqual(store.completed, seqStore.completed) {
				t.Fatalf("output, steps or ledger differ from the sequential run:\n%+v\n%+v\n%v\n%v\n%v\n%v", out, want, progress.steps, seqProgress.steps, store.completed, seqStore.completed)
			}
			for i, attempt := range sidecar.indexed {
				if attempt.TaskID != seqSidecar.indexed[i].TaskID {
					t.Fatalf("index %d ran range %s, want %s", i, attempt.TaskID, seqSidecar.indexed[i].TaskID)
				}
			}
			if len(sidecar.beyond) > 0 || len(sidecar.timedOut) > 0 {
				t.Fatalf("beyond the window: %v; timed out: %v", sidecar.beyond, sidecar.timedOut)
			}
			_, maxHeld := lookaheadEvents(reg)
			if maxHeld > tc.c || maxHeld == 0 || sidecar.maxInFlight > min(tc.k, 1+tc.c) || sidecar.maxInFlight < 2 {
				t.Fatalf("slots held at most %d (C %d), canonical calls in flight at most %d (K %d)", maxHeld, tc.c, sidecar.maxInFlight, tc.k)
			}
			if held := lookaheadHeld(reg); len(held) > 0 {
				t.Fatalf("slots still held: %v", held)
			}
		})
	}
}

// R2: no free slot is today's loop step for step; the head never waits.
func TestLookaheadWithoutAFreeSlotRunsTodaysInterleaving(t *testing.T) {
	for name, tc := range map[string]struct {
		c    int
		held []string
	}{
		"one slot, the base key": {1, []string{CanonicalLookaheadLease}},
		"two slots":              {2, []string{SlotKey(CanonicalLookaheadLease, 0), SlotKey(CanonicalLookaheadLease, 1)}},
	} {
		t.Run(name, func(t *testing.T) {
			reg := newMemLocks()
			for _, key := range tc.held {
				if ok, _ := reg.lock(key, 0).AcquireWithin(context.Background()); !ok {
					t.Fatal("slot not taken")
				}
			}
			sidecar := newPipe(t, 3, 3)
			if _, err := pipeRunner(sidecar, pipeStore(), reg.lock, 3, tc.c).Run(context.Background(), testInput(), nil); err != nil {
				t.Fatal(err)
			}
			if got := sidecar.snapshot(); !reflect.DeepEqual(got, sequentialTrace(3)) {
				t.Fatalf("trace = %v; want today's %v", got, sequentialTrace(3))
			}
		})
	}
}

// sequentialRun reports whether the run left no trace of a look-ahead: no
// summary and no warning.
func sequentialRun(logs *observer.ObservedLogs) bool {
	return logs.FilterMessage("fork canonical look-ahead").Len() == 0 && logs.FilterLevelExact(zap.WarnLevel).Len() == 0
}

// R3: no lock, no child budget, K = 1 or C = 0 is today's loop and never
// touches the lock or asks the budget.
func TestLookaheadOffRunsTodaysInterleaving(t *testing.T) {
	for name, tc := range map[string]struct {
		lock, noBudget bool
		k, c           int
	}{"no lock": {false, false, 3, 2}, "no budget": {true, true, 3, 2}, "K=1": {true, false, 1, 2}, "C=0": {true, false, 3, 0}} {
		t.Run(name, func(t *testing.T) {
			logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
			reg := newMemLocks()
			var locks func(string, time.Duration) Lock
			if tc.lock {
				locks = reg.lock
			}
			sidecar := newPipe(t, 3, 0)
			runner := pipeRunner(sidecar, pipeStore(), locks, tc.k, tc.c)
			if tc.noBudget {
				runner.Children = nil
			}
			// No look-ahead (no summary) is no fill, so no ask of the budget.
			if _, err := runner.Run(context.Background(), testInput(), nil); err != nil {
				t.Fatal(err)
			}
			if got := sidecar.snapshot(); !reflect.DeepEqual(got, sequentialTrace(3)) || len(reg.snapshot()) > 0 || !sequentialRun(logs) {
				t.Fatalf("trace = %v, lock events %v, logs %v; want today's %v and none", got, reg.snapshot(), logs.All(), sequentialTrace(3))
			}
		})
	}
}

// R4: a plan whose ranges share a page or a start page runs today's loop.
func TestOverlappingRangesRunTodaysInterleaving(t *testing.T) {
	r := func(from, to int64) visioncanonical.PlanRange {
		return visioncanonical.PlanRange{FromPage: from, ToPage: to, Digest: "0123456789abcdef"}
	}
	for name, ranges := range map[string][]visioncanonical.PlanRange{
		"nested":            {r(0, 12), r(0, 6), r(12, 18)},
		"overlapping":       {r(0, 12), r(6, 18), r(18, 24)},
		"equal start page":  {r(5, 5), r(5, 10), r(10, 16)},
		"later pair shares": {r(0, 6), r(6, 12), r(10, 16)},
	} {
		t.Run(name, func(t *testing.T) {
			logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
			reg := newMemLocks()
			sidecar := newPipe(t, 0, 0)
			sidecar.plan = &visioncanonical.PlanResult{QueueSuffix: "common", Refused: []string{}, Ranges: ranges}
			if _, err := pipeRunner(sidecar, pipeStore(), reg.lock, 3, 2).Run(context.Background(), testInput(), nil); err != nil {
				t.Fatal(err)
			}
			if got := sidecar.snapshot(); !reflect.DeepEqual(got, sequentialTrace(3)) || len(reg.snapshot()) > 0 || !sequentialRun(logs) {
				t.Fatalf("trace = %v, lock events %v, logs %v; want today's %v and none", got, reg.snapshot(), logs.All(), sequentialTrace(3))
			}
		})
	}
	if overlapping([]visioncanonical.PlanRange{r(0, 6), r(6, 12), r(12, 18)}) {
		t.Fatal("adjacent ranges share no page")
	}
}

// R5: a source under the large-source gate runs today's loop.
func TestGatedSourceRunsTodaysInterleaving(t *testing.T) {
	lowerLargeSource(t)
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	reg := newMemLocks()
	sidecar := newPipe(t, 3, 0)
	runner := pipeRunner(sidecar, pipeStore(), reg.lock, 3, 2)
	runner.LargeSourceLock = reg.lock
	if _, err := runner.Run(context.Background(), testInput(), nil); err != nil {
		t.Fatal(err)
	}
	if got := sidecar.snapshot(); !reflect.DeepEqual(got, sequentialTrace(3)) {
		t.Fatalf("trace = %v; want today's %v", got, sequentialTrace(3))
	}
	if events, _ := lookaheadEvents(reg); len(events) > 0 || logs.FilterMessage("fork canonical look-ahead").Len() > 0 {
		t.Fatalf("look-ahead lock events %v, logs %v under the gate", events, logs.All())
	}
}

// R6: an index error with look-ahead in flight is returned; the look-ahead
// children are killed and have returned, their slots are released and no
// further index starts.
func TestIndexErrorKillsTheLookaheadAndIsReturned(t *testing.T) {
	errIndex := errors.New("index process exited 1")
	reg := newMemLocks()
	sidecar := newPipe(t, 4, 3)
	var cancelled []int
	sidecar.canonical = func(ctx context.Context, i int) error {
		if i == 0 {
			return nil
		}
		err := sidecar.blockUntilCancelled(ctx, i)
		sidecar.mu.Lock()
		cancelled = append(cancelled, i)
		sidecar.mu.Unlock()
		return err
	}
	sidecar.index = func(ctx context.Context, i int) error {
		if err := sidecar.await(ctx, "canonical 2"); err != nil {
			return err
		}
		return errIndex
	}
	_, err := pipeRunner(sidecar, pipeStore(), reg.lock, 3, 2).Run(context.Background(), testInput(), nil)
	if !errors.Is(err, errIndex) || errors.Is(err, context.Canceled) || !strings.Contains(err.Error(), "range 0-6") {
		t.Fatalf("err = %v; want the index error of range 0-6", err)
	}
	sidecar.mu.Lock()
	defer sidecar.mu.Unlock()
	if sidecar.inFlight != 0 || len(cancelled) != 2 || len(sidecar.timedOut) > 0 {
		t.Fatalf("canonical calls in flight at return %d, cancelled %v, timed out %v", sidecar.inFlight, cancelled, sidecar.timedOut)
	}
	if n := strings.Count(strings.Join(sidecar.trace, ","), "index "); n != 2 { // "index 0" and "index 0 done"
		t.Fatalf("trace %v; want one index call", sidecar.trace)
	}
	if held := lookaheadHeld(reg); len(held) > 0 {
		t.Fatalf("slots still held: %v", held)
	}
}

// R7: a look-ahead canonical error while a lower range's index runs is
// returned once that index finished; the index is not cancelled and no
// further index starts, not even of a range whose canonical call succeeded.
func TestLookaheadErrorWaitsForTheRunningIndex(t *testing.T) {
	errCanonical := errors.New("canonical process exited 1")
	sidecar := newPipe(t, 3, 3)
	sidecar.canonical = func(ctx context.Context, i int) error {
		if i != 2 {
			return nil
		}
		if err := sidecar.await(ctx, "index 0"); err != nil {
			return err
		}
		return errCanonical
	}
	// The index records any cancellation of its context and runs on past the
	// origin error regardless.
	var indexCancelled atomic.Bool
	sidecar.index = func(ctx context.Context, i int) error {
		stop := context.AfterFunc(ctx, func() { indexCancelled.Store(true) })
		defer stop()
		if err := sidecar.await(context.Background(), "canonical 2 done"); err != nil {
			return err
		}
		time.Sleep(200 * time.Millisecond)
		return nil
	}
	_, err := pipeRunner(sidecar, pipeStore(), newMemLocks().lock, 3, 2).Run(context.Background(), testInput(), nil)
	if !errors.Is(err, errCanonical) || !strings.Contains(err.Error(), "range 12-18") {
		t.Fatalf("err = %v; want the canonical error of range 12-18", err)
	}
	trace := sidecar.snapshot()
	if indexCancelled.Load() || trace[len(trace)-1] != "index 0 done" ||
		strings.Count(strings.Join(trace, ","), "index ") != 2 || !strings.Contains(strings.Join(trace, ","), "canonical 1 done") {
		t.Fatalf("index cancelled %v, trace %v; want index 0 to finish uncancelled and no other index", indexCancelled.Load(), trace)
	}
}

// R8: canonical calls the pool cancelled (the head and a look-ahead) are never
// the returned error: the origin is.
func TestAPoolCancelledCanonicalIsNeverTheReturnedError(t *testing.T) {
	errCanonical := errors.New("canonical process exited 1")
	sidecar := newPipe(t, 3, 3)
	sidecar.canonical = func(ctx context.Context, i int) error {
		if i < 2 {
			return sidecar.blockUntilCancelled(ctx, i)
		}
		if err := sidecar.await(ctx, "canonical 1"); err != nil {
			return err
		}
		return errCanonical
	}
	_, err := pipeRunner(sidecar, pipeStore(), newMemLocks().lock, 3, 2).Run(context.Background(), testInput(), nil)
	if !errors.Is(err, errCanonical) || errors.Is(err, context.Canceled) || !strings.Contains(err.Error(), "range 12-18") {
		t.Fatalf("err = %v; want the canonical error of range 12-18", err)
	}
	sidecar.mu.Lock()
	defer sidecar.mu.Unlock()
	if len(sidecar.timedOut) > 0 || sidecar.inFlight != 0 || strings.Contains(strings.Join(sidecar.trace, ","), "index") {
		t.Fatalf("timed out %v, in flight %d, trace %v", sidecar.timedOut, sidecar.inFlight, sidecar.trace)
	}
}

// failingLock is a Kvrocks lock whose every try fails.
type failingLock struct{}

func (failingLock) AcquireWithin(context.Context) (bool, error) {
	return false, errors.New("kvrocks down")
}
func (failingLock) Renew(context.Context) bool   { return true }
func (failingLock) Release(context.Context) bool { return true }

// R9: a slot try error is no look-ahead now, logged, never a range failure.
func TestASlotTryErrorRunsTodaysInterleaving(t *testing.T) {
	for _, c := range []int{1, 2} {
		t.Run(fmt.Sprintf("C=%d", c), func(t *testing.T) {
			logs := observeWarnings(t)
			sidecar := newPipe(t, 3, 3)
			locks := func(string, time.Duration) Lock { return failingLock{} }
			if _, err := pipeRunner(sidecar, pipeStore(), locks, 3, c).Run(context.Background(), testInput(), nil); err != nil {
				t.Fatal(err)
			}
			if got := sidecar.snapshot(); !reflect.DeepEqual(got, sequentialTrace(3)) {
				t.Fatalf("trace = %v; want today's %v", got, sequentialTrace(3))
			}
			if logs.FilterMessage("fork canonical look-ahead slot try failed").Len() == 0 {
				t.Fatal("the failed try was not logged")
			}
		})
	}
}

// R10: a slot whose lease lapses during the call is logged; the child keeps
// running under the pool context and the range does not fail.
func TestALapsedSlotDoesNotEndTheCall(t *testing.T) {
	logs := observeWarnings(t)
	reg := newMemLocks()
	sidecar := newPipe(t, 2, 2)
	sidecar.canonical = func(ctx context.Context, i int) error {
		if i != 1 {
			return nil
		}
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-time.After(150 * time.Millisecond): // beyond the slot's 40 ms lease
			return nil
		}
	}
	sidecar.index = func(ctx context.Context, i int) error {
		if i == 0 {
			return sidecar.await(ctx, "canonical 1 done")
		}
		return nil
	}
	never := &atomic.Bool{}
	runner := pipeRunner(sidecar, pipeStore(), func(key string, wait time.Duration) Lock {
		return lapsingLock{Lock: reg.lock(key, wait), renew: never}
	}, 2, 1)
	runner.LockTTL, runner.LockRenewEvery = 40*time.Millisecond, 10*time.Millisecond
	if _, err := runner.Run(context.Background(), testInput(), nil); err != nil {
		t.Fatal(err)
	}
	if logs.FilterMessage("fork canonical look-ahead slot lapsed during the call").Len() != 1 {
		t.Fatalf("lapse logged %d times; want once", logs.FilterMessage("fork canonical look-ahead slot lapsed during the call").Len())
	}
	if held := lookaheadHeld(reg); len(held) > 0 {
		t.Fatalf("slots still held: %v", held)
	}
}

// TestForkCanonicalWorkdirHelperProcess is a fake canonical-mode sidecar: it
// writes a working copy into the directory FORK_CANONICAL_WORKDIR names,
// records that name in FORK_CANONICAL_HELPER_SEEN, then succeeds with an empty
// result, fails, or waits to be killed.
func TestForkCanonicalWorkdirHelperProcess(t *testing.T) {
	mode := os.Getenv("FORK_CANONICAL_HELPER")
	if mode == "" {
		return
	}
	data, err := io.ReadAll(os.Stdin)
	if err != nil {
		os.Exit(2)
	}
	dir := os.Getenv(CanonicalWorkdirEnv)
	if dir == "" || os.MkdirAll(filepath.Join(dir, "docling"), 0o700) != nil ||
		os.WriteFile(filepath.Join(dir, "docling", "source.pdf"), data, 0o600) != nil ||
		os.WriteFile(os.Getenv("FORK_CANONICAL_HELPER_SEEN"), []byte(dir), 0o600) != nil {
		os.Exit(3)
	}
	switch mode {
	case "success":
		var request visioncanonical.Request
		if json.Unmarshal(data, &request) != nil {
			os.Exit(4)
		}
		var provenance visioncanonical.Provenance
		if json.Unmarshal([]byte(os.Getenv("FORK_CANONICAL_HELPER_PROVENANCE")), &provenance) != nil {
			os.Exit(5)
		}
		result, _ := json.Marshal(visioncanonical.Result{Schema: visioncanonical.Schema, RequestID: request.RequestID, Scope: request.Scope,
			Profile: visioncanonical.Profile, SourceSHA256: request.Source.SHA256, Provenance: provenance,
			Chunks: []json.RawMessage{}, Objects: []visioncanonical.Object{}})
		_, _ = os.Stdout.Write(result)
	case "failure":
		os.Exit(1)
	case "wait":
		time.Sleep(time.Minute)
	}
	os.Exit(0)
}

// processCanonical runs canonical calls through a real child process and
// everything else through the fake.
type processCanonical struct {
	*fakeSidecar
	process *ProcessSidecar
}

func (s processCanonical) Canonical(ctx context.Context, request []byte, expected visioncanonical.Expected, workdir string) (*visioncanonical.Result, error) {
	return s.process.Canonical(ctx, request, expected, workdir)
}

// R11: the range's per-call directory reaches the real child and is gone when
// Run returns: after success, after a failure and after a kill (a stop).
func TestCanonicalWorkdirIsRemovedAfterTheChildOnEveryOutcome(t *testing.T) {
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	for _, mode := range []string{"success", "failure", "wait"} {
		t.Run(mode, func(t *testing.T) {
			previous := canonicalWorkRoot
			canonicalWorkRoot = t.TempDir()
			t.Cleanup(func() { canonicalWorkRoot = previous })
			seen := filepath.Join(t.TempDir(), "seen")
			plan := &visioncanonical.PlanResult{QueueSuffix: "common", Refused: []string{}, Ranges: []visioncanonical.PlanRange{{FromPage: 0, ToPage: 12, Digest: "0123456789abcdef"}}}
			sidecar := &fakeSidecar{plan: plan}
			runner := testRunner(sidecar, pipeStore(), &fakePurger{})
			provenance, _ := json.Marshal(runner.Provenance)
			runner.Sidecar = processCanonical{fakeSidecar: sidecar, process: &ProcessSidecar{
				Exclusion: NewChildExclusion(),
				Command: visioncanonical.Command{Executable: executable, Args: []string{"-test.run=^TestForkCanonicalWorkdirHelperProcess$"},
					Env: []string{"FORK_CANONICAL_HELPER=" + mode, "FORK_CANONICAL_HELPER_SEEN=" + seen, "FORK_CANONICAL_HELPER_PROVENANCE=" + string(provenance)}},
				Limits: Limits{Canonical: testLimits()}}}
			ctx, cancel := context.WithCancel(context.Background())
			defer cancel()
			if mode == "wait" {
				go func() { // a stop once the child wrote its working copy
					for deadline := time.Now().Add(pipeWait); time.Now().Before(deadline); time.Sleep(5 * time.Millisecond) {
						if _, err := os.Stat(seen); err == nil {
							break
						}
					}
					cancel()
				}()
			}
			_, err := runner.Run(ctx, testInput(), nil)
			switch {
			case mode == "success" && err != nil, mode == "failure" && (err == nil || errors.Is(err, context.Canceled)),
				mode == "wait" && !errors.Is(err, context.Canceled):
				t.Fatalf("err = %v", err)
			}
			got, err := os.ReadFile(seen)
			want := filepath.Join(canonicalWorkRoot, ledgerID("task-1", "log-1", 0, plan.Ranges[0]))
			if err != nil || string(got) != want {
				t.Fatalf("the child saw workdir %q (%v); want %q", got, err, want)
			}
			if entries, err := os.ReadDir(canonicalWorkRoot); err != nil || len(entries) > 0 {
				t.Fatalf("left in the work root: %v (%v)", entries, err)
			}
		})
	}
}

// R12: the workdir goes to the child on a copy of the shared command: the
// command's environment, spare capacity included, is never written.
func TestProcessSidecarCanonicalPassesTheWorkdirOnACopyOfTheCommand(t *testing.T) {
	env := make([]string, 1, 4)
	env[0] = "BASE=1"
	p := &ProcessSidecar{Exclusion: NewChildExclusion(), Command: visioncanonical.Command{Executable: "/nonexistent", Env: env}, Limits: Limits{Canonical: testLimits()}}
	_, _ = p.Canonical(context.Background(), []byte("{}"), visioncanonical.Expected{}, "/tmp/docling/0123456789abcdef0123456789abcdef")
	if full := p.Command.Env[:cap(p.Command.Env)]; len(p.Command.Env) != 1 || full[1] != "" {
		t.Fatalf("the shared command's environment was written: %q", full)
	}
}

// hookProgress runs step on every Step.
type hookProgress struct{ step func(name string) }

func (hookProgress) Total(context.Context, int)               {}
func (p hookProgress) Step(_ context.Context, name, _ string) { p.step(name) }

// A1: an origin recorded after range n's own call succeeded admits no index of
// n: neither one recorded while take waited nor one recorded between take and
// the index.
func TestNoIndexStartsAfterAnOriginRecordedBeforeItsAdmission(t *testing.T) {
	errCanonical := errors.New("canonical process exited 1")
	for _, when := range []string{"while take waited", "between take and the index"} {
		t.Run(when, func(t *testing.T) {
			sidecar := newPipe(t, 3, 2)
			// No objects: a call that returns after the pool was cancelled
			// still succeeds (canonicalRange checks the context per object).
			result := *recordedDocling(t)
			result.Objects = nil
			sidecar.fakeSidecar.canonical = &result
			var progress Progress
			if when == "while take waited" {
				sidecar.canonical = func(ctx context.Context, i int) error {
					if i == 1 {
						return errCanonical
					}
					// canonical(0) succeeds after range 1 failed.
					if err := sidecar.await(context.Background(), "canonical 1 done"); err != nil {
						return err
					}
					time.Sleep(50 * time.Millisecond)
					return nil
				}
			} else {
				sidecar.canonical = func(ctx context.Context, i int) error {
					if i == 1 {
						if err := sidecar.await(context.Background(), "step canonical 0-6"); err != nil {
							return err
						}
						return errCanonical
					}
					return nil
				}
				progress = hookProgress{step: func(name string) {
					sidecar.mu.Lock()
					sidecar.trace = append(sidecar.trace, "step "+name)
					sidecar.mu.Unlock()
					if name == "canonical 0-6" {
						_ = sidecar.await(context.Background(), "canonical 1 done")
						time.Sleep(50 * time.Millisecond)
					}
				}}
			}
			_, err := pipeRunner(sidecar, pipeStore(), newMemLocks().lock, 2, 1).Run(context.Background(), testInput(), progress)
			if !errors.Is(err, errCanonical) || !strings.Contains(err.Error(), "range 6-12") {
				t.Fatalf("err = %v; want the canonical error of range 6-12", err)
			}
			if trace := sidecar.snapshot(); strings.Contains(strings.Join(trace, ","), "index") || len(sidecar.timedOut) > 0 {
				t.Fatalf("trace %v, timed out %v; want no index", trace, sidecar.timedOut)
			}
		})
	}
}

// slowReleaseLock delays its release until wait returns.
type slowReleaseLock struct {
	Lock
	wait func()
}

func (l slowReleaseLock) Release(ctx context.Context) bool {
	l.wait()
	return l.Lock.Release(ctx)
}

// A2: a look-ahead call's error is recorded before its slot is released: an
// index error while the release is slow does not become the origin.
func TestACanonicalErrorIsTheOriginBeforeItsSlotIsReleased(t *testing.T) {
	errCanonical, errIndex := errors.New("canonical process exited 1"), errors.New("index process exited 1")
	reg := newMemLocks()
	sidecar := newPipe(t, 2, 2)
	pool := make(chan context.Context, 1)
	sidecar.canonical = func(ctx context.Context, i int) error {
		if i == 1 {
			pool <- ctx // the look-ahead runs under the pool context
			if err := sidecar.await(context.Background(), "index 0"); err != nil {
				return err
			}
			return errCanonical
		}
		return nil
	}
	// The index fails once the look-ahead's release began.
	sidecar.index = func(ctx context.Context, i int) error {
		if err := sidecar.await(context.Background(), "slot release entered"); err != nil {
			return err
		}
		return errIndex
	}
	// The release waits for an origin: the canonical error when it was
	// recorded first, else the index error.
	locks := func(key string, wait time.Duration) Lock {
		return slowReleaseLock{Lock: reg.lock(key, wait), wait: func() {
			sidecar.mu.Lock()
			sidecar.trace = append(sidecar.trace, "slot release entered")
			sidecar.mu.Unlock()
			select {
			case <-(<-pool).Done():
			case <-time.After(pipeWait):
				sidecar.mu.Lock()
				sidecar.timedOut = append(sidecar.timedOut, "no origin while the slot was released")
				sidecar.mu.Unlock()
			}
		}}
	}
	_, err := pipeRunner(sidecar, pipeStore(), locks, 2, 1).Run(context.Background(), testInput(), nil)
	if !errors.Is(err, errCanonical) || errors.Is(err, errIndex) {
		t.Fatalf("err = %v; want the canonical error recorded before the slot's release", err)
	}
	if held := lookaheadHeld(reg); len(held) > 0 || len(sidecar.timedOut) > 0 {
		t.Fatalf("slots still held %v, timed out %v", held, sidecar.timedOut)
	}
}

// blockingLock's acquisition blocks while block says so, until its context
// ends or the wait passes.
type blockingLock struct {
	Lock
	block func() bool
	until func(ctx context.Context) error
}

func (l blockingLock) AcquireWithin(ctx context.Context) (bool, error) {
	if l.block() {
		if err := l.until(ctx); err != nil {
			return false, err
		}
	}
	return l.Lock.AcquireWithin(ctx)
}

// A3: a slot try runs outside the look-ahead's lock: a slow try never delays
// the origin, and its cancellation after the origin is no try error.
func TestASlowSlotTryNeverDelaysTheOrigin(t *testing.T) {
	errCanonical := errors.New("canonical process exited 1")
	logs := observeWarnings(t)
	sidecar := newPipe(t, 2, 2)
	sidecar.canonical = func(ctx context.Context, i int) error {
		if err := sidecar.await(context.Background(), "slot try entered"); err != nil {
			return err
		}
		return errCanonical
	}
	locks := func(key string, wait time.Duration) Lock {
		return blockingLock{Lock: newMemLocks().lock(key, wait), block: func() bool { return true },
			until: func(ctx context.Context) error {
				sidecar.mu.Lock()
				sidecar.trace = append(sidecar.trace, "slot try entered")
				sidecar.mu.Unlock()
				select {
				case <-ctx.Done():
					return ctx.Err()
				case <-time.After(2 * time.Second):
					return nil
				}
			}}
	}
	start := time.Now()
	_, err := pipeRunner(sidecar, pipeStore(), locks, 2, 1).Run(context.Background(), testInput(), nil)
	if !errors.Is(err, errCanonical) || !strings.Contains(err.Error(), "range 0-6") {
		t.Fatalf("err = %v; want the canonical error of range 0-6", err)
	}
	if elapsed := time.Since(start); elapsed > time.Second {
		t.Fatalf("the origin waited %v for the slot try", elapsed)
	}
	if logs.FilterMessage("fork canonical look-ahead slot try failed").Len() > 0 {
		t.Fatalf("a try cancelled by the origin was logged as failed: %v", logs.All())
	}
}

// A3: a slot that comes free after the head started its range is released,
// never a second start of the range.
func TestASlotTakenAfterTheHeadStartedTheRangeIsReleased(t *testing.T) {
	reg := newMemLocks()
	sidecar := newPipe(t, 3, 3)
	mark := func(event string) {
		sidecar.mu.Lock()
		sidecar.trace = append(sidecar.trace, event)
		sidecar.mu.Unlock()
	}
	sidecar.canonical = func(ctx context.Context, i int) error {
		switch i {
		case 1:
			// Range 1 ends once the run took range 0, so the fill of range 0's
			// take is over and range 1's own fill is the one that tries 2.
			return sidecar.await(context.Background(), "step canonical 0-6")
		case 2:
			// The head of range 2 runs on until the delayed try decided (its
			// slot taken and released, or a second start), so the run is live.
			deadline := time.After(pipeWait)
			for {
				if events, _ := lookaheadEvents(reg); len(events) >= 4 {
					return nil
				}
				select {
				case <-deadline:
					mark("timed out")
					return errors.New("the delayed try never decided")
				case <-time.After(time.Millisecond):
				}
			}
		}
		return nil
	}
	sidecar.index = func(ctx context.Context, i int) error {
		if i == 0 {
			// Range 1's own fill tries range 2 while the index is at 0.
			return sidecar.await(ctx, "slot try entered")
		}
		return nil
	}
	progress := hookProgress{step: func(name string) { mark("step " + name) }}
	has := func(event string) bool {
		for _, e := range sidecar.snapshot() {
			if e == event {
				return true
			}
		}
		return false
	}
	locks := func(key string, wait time.Duration) Lock {
		// The try after range 1 finished lasts until the head started range 2.
		return blockingLock{Lock: reg.lock(key, wait), block: func() bool { return has("canonical 1 done") && !has("canonical 2") },
			until: func(ctx context.Context) error {
				mark("slot try entered")
				return sidecar.await(context.Background(), "canonical 2")
			}}
	}
	if _, err := pipeRunner(sidecar, pipeStore(), locks, 3, 1).Run(context.Background(), testInput(), progress); err != nil {
		t.Fatal(err)
	}
	if len(sidecar.beyond) > 0 || len(sidecar.timedOut) > 0 || strings.Contains(strings.Join(sidecar.snapshot(), ","), "timed out") {
		t.Fatalf("beyond or twice: %v; timed out: %v", sidecar.beyond, sidecar.timedOut)
	}
	if held := lookaheadHeld(reg); len(held) > 0 {
		t.Fatalf("slots still held: %v", held)
	}
	if events, _ := lookaheadEvents(reg); len(events) != 4 { // range 1's slot and the unwanted one, each taken and released
		t.Fatalf("look-ahead lock events %v; want two slots taken and released", events)
	}
}

// A4: a run whose lease is lost while a look-ahead holds a slot does not log a
// slot lapse.
func TestALostRunLeaseIsNotLoggedAsASlotLapse(t *testing.T) {
	logs := observeWarnings(t)
	ctx, cancel := context.WithCancelCause(context.Background())
	defer cancel(nil)
	sidecar := newPipe(t, 2, 2)
	sidecar.canonical = func(ctx context.Context, i int) error {
		if i == 1 {
			return sidecar.blockUntilCancelled(ctx, i)
		}
		return nil
	}
	sidecar.index = func(ctx context.Context, i int) error {
		if err := sidecar.await(ctx, "canonical 1"); err != nil {
			return err
		}
		cancel(errLeaseLost)
		<-ctx.Done()
		return ctx.Err()
	}
	if _, err := pipeRunner(sidecar, pipeStore(), newMemLocks().lock, 2, 1).Run(ctx, testInput(), nil); err == nil {
		t.Fatal("a lost run lease ended the run without an error")
	}
	if n := logs.FilterMessage("fork canonical look-ahead slot lapsed during the call").Len(); n > 0 || len(sidecar.timedOut) > 0 {
		t.Fatalf("slot lapse logged %d times for a lost run lease; timed out %v", n, sidecar.timedOut)
	}
}

// hookLock is a lock whose acquisitions and releases first run their hooks.
type hookLock struct {
	Lock
	acquire, release func()
}

func (l hookLock) AcquireWithin(ctx context.Context) (bool, error) {
	l.acquire()
	return l.Lock.AcquireWithin(ctx)
}

func (l hookLock) Release(ctx context.Context) bool {
	l.release()
	return l.Lock.Release(ctx)
}

// A fill whose slot came free after the head started that range stays the one
// trying across the slot's release: a fill meanwhile (take's) tries nothing,
// and after the release the next wanted range starts while the head runs.
func TestOneFillTriesAtATimeAcrossAnUnwantedSlotsRelease(t *testing.T) {
	for _, takeFills := range []bool{true, false} {
		t.Run(fmt.Sprintf("a fill during the release: %v", takeFills), func(t *testing.T) {
			reg := newMemLocks()
			tryEntered, resumeTry := make(chan struct{}), make(chan struct{})
			releaseEntered, resumeRelease := make(chan struct{}), make(chan struct{})
			headRuns, started2 := make(chan struct{}), make(chan struct{})
			var mu sync.Mutex
			attempts, releases := 0, 0
			locks := func(key string, wait time.Duration) Lock {
				return hookLock{Lock: reg.lock(key, wait),
					acquire: func() {
						mu.Lock()
						attempts++
						first := attempts == 1
						mu.Unlock()
						if first { // the delayed try of range 1
							close(tryEntered)
							<-resumeTry
						}
					},
					release: func() {
						mu.Lock()
						releases++
						first := releases == 1
						mu.Unlock()
						if first { // the unwanted slot of range 1
							close(releaseEntered)
							<-resumeRelease
						}
					}}
			}
			canon := func(ctx context.Context, i int) (*visioncanonical.Result, map[string]any, error) {
				switch i {
				case 1:
					select {
					case <-headRuns:
					case <-ctx.Done():
					}
				case 2:
					close(started2)
				}
				return &visioncanonical.Result{}, nil, nil
			}
			pool, cancel := context.WithCancel(context.Background())
			ranges := sixPageRanges(4).Ranges
			a := &lookahead{pool: pool, cancel: cancel, canon: canon, ranges: ranges, parallel: 3,
				slots: SlotLock{Key: CanonicalLookaheadLease, Locks: locks, TTL: time.Minute, RenewEvery: time.Minute},
				count: 1, budget: NewChildBudget(5), docID: "doc", started: make([]bool, len(ranges)), calls: make([]*canonicalCall, len(ranges))}
			a.started[0] = true // range 0 is the index's, done
			// A failed check leaves no goroutine waiting on a gate.
			open := func(gate chan struct{}) {
				select {
				case <-gate:
				default:
					close(gate)
				}
			}
			defer func() {
				open(resumeTry)
				open(resumeRelease)
				open(headRuns)
				cancel()
				a.wg.Wait()
			}()
			go a.fill() // a call's fill: tries range 1
			<-tryEntered
			a.mu.Lock() // take(1): range 1 starts as the head
			a.next = 1
			a.start(1, a.pool, nil, nil, nil, nil)
			a.mu.Unlock()
			open(resumeTry) // the try takes the slot: range 1 is no longer wanted
			<-releaseEntered
			if takeFills {
				a.fill() // take's fill during the release
				mu.Lock()
				n := attempts
				mu.Unlock()
				if n != 1 {
					t.Fatalf("a second fill tried a slot (%d tries) while the first was releasing", n)
				}
			}
			open(resumeRelease)
			select {
			case <-started2:
			case <-time.After(pipeWait):
				t.Fatal("range 2 never started after the unwanted slot was released")
			}
			open(headRuns)
		})
	}
}
