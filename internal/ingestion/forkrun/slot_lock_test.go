package forkrun

import (
	"context"
	"errors"
	"reflect"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

// Rebase invariant L26 (operator decision 2026-11-08): the tenant lock and the
// vision lease are slotted locks. Shared holds one slot, exclusive holds the
// writer intent and then every slot.

func shortSlotPoll(t *testing.T) {
	t.Helper()
	previous := slotPoll
	slotPoll = 5 * time.Millisecond
	t.Cleanup(func() { slotPoll = previous })
}

func slotLock(reg *memLocks, wait time.Duration) SlotLock {
	return SlotLock{Key: "k", Locks: reg.lock, Wait: wait, TTL: time.Minute, RenewEvery: time.Minute}
}

func (r *memLocks) heldKeys() map[string]bool {
	r.mu.Lock()
	defer r.mu.Unlock()
	out := map[string]bool{}
	for key, held := range r.held {
		if held {
			out[key] = true
		}
	}
	return out
}

func waitHeld(t *testing.T, reg *memLocks, key string) {
	t.Helper()
	deadline := time.Now().Add(5 * time.Second)
	for !reg.heldKeys()[key] {
		if time.Now().After(deadline) {
			t.Fatalf("%s never held: %v", key, reg.heldKeys())
		}
		time.Sleep(time.Millisecond)
	}
}

func allSlots() map[string]bool {
	keys := map[string]bool{}
	for slot := range MaxSlots {
		keys[SlotKey("k", slot)] = true
	}
	return keys
}

// With one slot, Shared is the single lock on the base key: no intent, no
// other slot.
func TestSharedWithOneSlotIsTheBaseLock(t *testing.T) {
	reg := newMemLocks()
	_, release, err := slotLock(reg, time.Second).Shared(context.Background(), 1)
	if err != nil {
		t.Fatal(err)
	}
	release()
	if got := reg.snapshot(); !reflect.DeepEqual(got, []string{"acquire k", "release k"}) {
		t.Fatalf("events = %v", got)
	}
}

// Two shared holders of two slots hold at once; a third waits, fails when the
// wait ends, and takes the slot a holder frees.
func TestSharedSlotsHoldTwoAndTheThirdWaits(t *testing.T) {
	shortSlotPoll(t)
	reg := newMemLocks()
	ctx := context.Background()
	_, releaseA, err := slotLock(reg, time.Second).Shared(ctx, 2)
	if err != nil {
		t.Fatal(err)
	}
	_, releaseB, err := slotLock(reg, time.Second).Shared(ctx, 2)
	if err != nil {
		t.Fatal(err)
	}
	if got := reg.heldKeys(); !reflect.DeepEqual(got, map[string]bool{"k": true, "k#1": true}) {
		t.Fatalf("held = %v; want both slots", got)
	}
	if _, _, err := slotLock(reg, 50*time.Millisecond).Shared(ctx, 2); !errors.Is(err, ErrLeaseUnavailable) {
		t.Fatalf("third shared holder: err = %v; want ErrLeaseUnavailable", err)
	}
	third := make(chan error, 1)
	var releaseC func()
	go func() {
		var err error
		_, releaseC, err = slotLock(reg, 5*time.Second).Shared(ctx, 2)
		third <- err
	}()
	time.Sleep(30 * time.Millisecond)
	releaseB()
	if err := <-third; err != nil {
		t.Fatalf("third shared holder after a release: %v", err)
	}
	releaseA()
	releaseC()
	if got := reg.heldKeys(); len(got) != 0 {
		t.Fatalf("held after release = %v", got)
	}
}

// An exclusive holder waits for the shared holders, then holds every slot.
// While it waits, its intent keeps new shared holders out although a slot is
// free (F4); while it holds, no shared holder gets a slot.
func TestExclusiveWaitsForSharedHoldersThenExcludesThem(t *testing.T) {
	shortSlotPoll(t)
	reg := newMemLocks()
	ctx := context.Background()
	_, releaseA, err := slotLock(reg, time.Second).Shared(ctx, 3)
	if err != nil {
		t.Fatal(err)
	}
	_, releaseB, err := slotLock(reg, time.Second).Shared(ctx, 3)
	if err != nil {
		t.Fatal(err)
	}
	type hold struct {
		held    context.Context
		release func()
		err     error
	}
	exclusive := make(chan hold, 1)
	go func() {
		held, release, err := slotLock(reg, 5*time.Second).Exclusive(ctx)
		exclusive <- hold{held, release, err}
	}()
	waitHeld(t, reg, "k#intent")
	if _, _, err := slotLock(reg, 50*time.Millisecond).Shared(ctx, 3); !errors.Is(err, ErrLeaseUnavailable) {
		t.Fatalf("shared holder behind a pending exclusive: err = %v; want ErrLeaseUnavailable", err)
	}
	if reg.heldKeys()["k#2"] {
		t.Fatal("a shared holder took slot 2 while the intent was held")
	}
	select {
	case got := <-exclusive:
		t.Fatalf("exclusive acquired beside two shared holders: %v", got.err)
	default:
	}
	releaseA()
	releaseB()
	got := <-exclusive
	if got.err != nil {
		t.Fatal(got.err)
	}
	if held := reg.heldKeys(); !reflect.DeepEqual(held, allSlots()) {
		t.Fatalf("exclusive holds %v; want every slot and no intent", held)
	}
	if _, _, err := slotLock(reg, 50*time.Millisecond).Shared(ctx, 3); !errors.Is(err, ErrLeaseUnavailable) {
		t.Fatalf("shared holder beside an exclusive: err = %v", err)
	}
	got.release()
	if held := reg.heldKeys(); len(held) != 0 {
		t.Fatalf("held after release = %v", held)
	}
}

// F3: the exclusive hold covers every slot whatever slot count a process runs
// with, so shared holders on slots 1 and 2 of another process exclude it. A
// partial acquire leaves nothing held.
func TestExclusiveCoversEverySlotAndAPartialAcquireHoldsNothing(t *testing.T) {
	shortSlotPoll(t)
	reg := newMemLocks()
	ctx := context.Background()
	_, release0, err := slotLock(reg, time.Second).Shared(ctx, 3)
	if err != nil {
		t.Fatal(err)
	}
	_, release1, err := slotLock(reg, time.Second).Shared(ctx, 3)
	if err != nil {
		t.Fatal(err)
	}
	_, release2, err := slotLock(reg, time.Second).Shared(ctx, 3)
	if err != nil {
		t.Fatal(err)
	}
	release0()
	if got := reg.heldKeys(); !reflect.DeepEqual(got, map[string]bool{"k#1": true, "k#2": true}) {
		t.Fatalf("held = %v; want slots 1 and 2", got)
	}
	if _, _, err := slotLock(reg, 100*time.Millisecond).Exclusive(ctx); !errors.Is(err, ErrLeaseUnavailable) {
		t.Fatalf("exclusive beside shared holders on slots 1 and 2: err = %v; want ErrLeaseUnavailable", err)
	}
	if got := reg.heldKeys(); !reflect.DeepEqual(got, map[string]bool{"k#1": true, "k#2": true}) {
		t.Fatalf("held after the failed exclusive = %v; want its intent and slot 0 released", got)
	}
	release1()
	release2()
}

// lapsingLock is a lock whose renewal fails once renew is false.
type lapsingLock struct {
	Lock
	renew *atomic.Bool
}

func (l lapsingLock) Renew(context.Context) bool { return l.renew.Load() }

// F5: a slot that lapses while the exclusive holder still waits for a later
// one cancels the acquisition as a lost lease and releases everything taken.
func TestASlotLapsingDuringTheAcquisitionCancelsTheHold(t *testing.T) {
	reg := newMemLocks()
	ctx := context.Background()
	other := reg.lock("k#3", 0)
	if ok, _ := other.AcquireWithin(ctx); !ok {
		t.Fatal("slot 3 not taken")
	}
	renew := &atomic.Bool{}
	lock := SlotLock{Key: "k", Wait: 5 * time.Second, TTL: 60 * time.Millisecond, RenewEvery: 20 * time.Millisecond,
		Locks: func(key string, wait time.Duration) Lock {
			if key == "k" {
				return lapsingLock{Lock: reg.lock(key, wait), renew: renew}
			}
			return reg.lock(key, wait)
		}}
	start := time.Now()
	_, _, err := lock.Exclusive(ctx)
	if !LeaseLost(ctx, err) {
		t.Fatalf("err = %v; want a lost lease", err)
	}
	if time.Since(start) > 2*time.Second {
		t.Fatal("the acquisition waited on after slot 0 lapsed")
	}
	if got := reg.heldKeys(); !reflect.DeepEqual(got, map[string]bool{"k#3": true}) {
		t.Fatalf("held = %v; want only the other holder's slot 3", got)
	}
}

// F5: any slot lapsing under a complete exclusive hold cancels its one
// context with the lost-lease cause.
func TestAnyLapsedSlotCancelsTheExclusiveHold(t *testing.T) {
	reg := newMemLocks()
	renew := &atomic.Bool{}
	renew.Store(true)
	lock := SlotLock{Key: "k", Wait: time.Second, TTL: 60 * time.Millisecond, RenewEvery: 20 * time.Millisecond,
		Locks: func(key string, wait time.Duration) Lock {
			if key == "k#5" {
				return lapsingLock{Lock: reg.lock(key, wait), renew: renew}
			}
			return reg.lock(key, wait)
		}}
	held, release, err := lock.Exclusive(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	time.Sleep(100 * time.Millisecond)
	if held.Err() != nil {
		t.Fatal("the hold ended while every slot renewed")
	}
	renew.Store(false)
	select {
	case <-held.Done():
	case <-time.After(5 * time.Second):
		t.Fatal("slot 5 lapsed and the hold went on")
	}
	if !LeaseLost(held, nil) {
		t.Fatalf("cause = %v; want a lost lease", context.Cause(held))
	}
	release()
	if got := reg.heldKeys(); len(got) != 0 {
		t.Fatalf("held after release = %v", got)
	}
}

// keyLog records the keys a lock factory was asked for.
type keyLog struct {
	mu   sync.Mutex
	keys map[string]bool
}

func (k *keyLog) wrap(locks func(string, time.Duration) Lock) func(string, time.Duration) Lock {
	k.keys = map[string]bool{}
	return func(key string, wait time.Duration) Lock {
		k.mu.Lock()
		k.keys[key] = true
		k.mu.Unlock()
		return locks(key, wait)
	}
}

func (k *keyLog) exclusive(t *testing.T, base string) {
	t.Helper()
	k.mu.Lock()
	defer k.mu.Unlock()
	if !k.keys[IntentKey(base)] || !k.keys[SlotKey(base, MaxSlots-1)] {
		t.Fatalf("lock keys %v; want the intent and every slot of %s", k.keys, base)
	}
}

// U3: enrichment holds the tenant lock exclusive.
func TestEnrichHoldsTheTenantLockExclusive(t *testing.T) {
	q := &enrichQdrant{pages: map[string][][]map[string]any{"ragflow_t1": {{textPoint("aaaaaaaaaaaaaaa1", nil)}}}}
	var written []string
	request, attempt := enrichRequestAttempt(&written)
	sidecar := enrichProcess(t, "stamp", q)
	var log keyLog
	sidecar.CollectionLock = log.wrap(sidecar.CollectionLock)
	if call, err := sidecar.Enrich(context.Background(), request, attempt); err != nil || call.Err != nil {
		t.Fatalf("call %+v, %v", call, err)
	}
	log.exclusive(t, "forkindex_ragflow_t1")
}

// U3: the visual-graph build holds the tenant lock exclusive.
func TestVisualGraphHoldsTheTenantLockExclusive(t *testing.T) {
	e := newVGEnv(t)
	var log keyLog
	e.sidecar.CollectionLock = log.wrap(e.sidecar.CollectionLock)
	run, err := e.run(context.Background(), acquireStep(), upsertStep(1, "doc1"),
		vgStep{Op: "result", Status: "ok", Rows: map[string]int64{"entity:text_chunk": 1}})
	if err != nil {
		t.Fatal(err)
	}
	wantOutcome(t, run, VisualGraphSuccess)
	log.exclusive(t, "forkindex_ragflow_t1")
}
