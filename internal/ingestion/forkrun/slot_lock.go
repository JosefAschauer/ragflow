package forkrun

import (
	"context"
	"errors"
	"fmt"
	"strconv"
	"sync"
	"time"
)

// MaxSlots is the slot count every exclusive holder takes, whatever slot
// count its own process is configured with (fork_sidecar.index_slots), so an
// exclusive holder excludes the shared holders of every process (operator
// decision 2026-11-08, rebase invariant L26).
const MaxSlots = 8

// SlotKey is the Kvrocks key of slot i of a slotted lock: slot 0 is the base
// key itself, slot i > 0 is key#i.
func SlotKey(key string, slot int) string {
	if slot == 0 {
		return key
	}
	return key + "#" + strconv.Itoa(slot)
}

// IntentKey is the writer-intent key of a slotted lock. An exclusive holder
// takes it before the slots; while it is held no shared holder takes a slot.
func IntentKey(key string) string { return key + "#intent" }

// slotPoll is the shared holders' poll interval while every slot is taken or
// the writer intent is held. Tests shorten it.
var slotPoll = 100 * time.Millisecond

// SlotLock is a lock of up to MaxSlots holders on one base key. Shared holds
// one slot of the first n; Exclusive holds the intent and then all MaxSlots
// slots. With one slot, Shared is the single lock on the base key.
type SlotLock struct {
	Key string
	// Locks returns the lock on one key of the set, waiting up to wait for it
	// (0 tries once).
	Locks func(key string, wait time.Duration) Lock
	// Wait bounds the whole acquisition.
	Wait            time.Duration
	TTL, RenewEvery time.Duration
}

// Shared holds one of the first slots slots of the lock. With one slot it is
// the single lock on the base key, waiting up to Wait. With more, it waits
// while the writer intent is held, tries the slots without blocking and polls
// until Wait ends. ErrLeaseUnavailable means no slot came free in time.
func (s SlotLock) Shared(ctx context.Context, slots int) (context.Context, func(), error) {
	if slots < 1 || slots > MaxSlots {
		return nil, nil, fmt.Errorf("slot lock %s: %d slots (1 to %d)", s.Key, slots, MaxSlots)
	}
	if slots == 1 {
		return hold(ctx, s.Locks(s.Key, s.Wait), s.TTL, s.RenewEvery)
	}
	deadline := time.Now().Add(s.Wait)
	for {
		lock, err := s.trySlot(ctx, slots)
		if err != nil {
			return nil, nil, err
		}
		if lock != nil {
			set := newLockSet(ctx, s.TTL, s.RenewEvery)
			set.add(lock)
			return set.held, set.release, nil
		}
		if !time.Now().Before(deadline) {
			return nil, nil, ErrLeaseUnavailable
		}
		select {
		case <-ctx.Done():
			return nil, nil, ctx.Err()
		case <-time.After(min(slotPoll, time.Until(deadline))):
		}
	}
}

// trySlot takes the first free slot of the first slots slots without
// blocking. It holds the writer intent while it tries, so a slot is never
// taken while an exclusive holder has announced itself, and returns nil when
// the intent or every slot is held.
func (s SlotLock) trySlot(ctx context.Context, slots int) (Lock, error) {
	intent := s.Locks(IntentKey(s.Key), 0)
	ok, err := intent.AcquireWithin(ctx)
	if err != nil || !ok {
		return nil, err
	}
	defer intent.Release(context.WithoutCancel(ctx))
	for slot := range slots {
		lock := s.Locks(SlotKey(s.Key, slot), 0)
		ok, err := lock.AcquireWithin(ctx)
		if err != nil {
			return nil, err
		}
		if ok {
			return lock, nil
		}
	}
	return nil, nil
}

// Exclusive takes the writer intent, then slots 0 to MaxSlots-1 in ascending
// order, then releases the intent: no shared holder of any process runs
// beside it. Every key is renewed from the moment it is taken; the returned
// context is cancelled with the lost-lease cause when any of them lapses.
// ErrLeaseUnavailable means the keys stayed held for the whole Wait; a
// partial acquire releases what it took.
func (s SlotLock) Exclusive(ctx context.Context) (context.Context, func(), error) {
	return s.exclusiveSplit(ctx, ctx)
}

// exclusiveSplit is Exclusive acquiring within waitCtx and holding for
// holdCtx's life, as holdSplit: ending waitCtx after acquisition leaves the
// hold alone.
func (s SlotLock) exclusiveSplit(waitCtx, holdCtx context.Context) (context.Context, func(), error) {
	set := newLockSet(holdCtx, s.TTL, s.RenewEvery)
	acquireCtx, stopAcquire := context.WithCancelCause(waitCtx)
	defer stopAcquire(nil)
	stopLapse := context.AfterFunc(set.held, func() { stopAcquire(context.Cause(set.held)) })
	defer stopLapse()
	deadline := time.Now().Add(s.Wait)
	take := func(key string) (Lock, error) {
		lock := s.Locks(key, max(time.Until(deadline), 0))
		ok, err := lock.AcquireWithin(acquireCtx)
		if err != nil {
			return nil, err
		}
		if !ok {
			return nil, ErrLeaseUnavailable
		}
		set.add(lock)
		return lock, nil
	}
	fail := func(err error) (context.Context, func(), error) {
		lost := errors.Is(context.Cause(set.held), errLeaseLost)
		set.release()
		if lost {
			return nil, nil, errLeaseLost
		}
		return nil, nil, err
	}
	intent, err := take(IntentKey(s.Key))
	if err != nil {
		return fail(err)
	}
	for slot := range MaxSlots {
		if _, err := take(SlotKey(s.Key, slot)); err != nil {
			return fail(err)
		}
	}
	set.drop(intent)
	if set.held.Err() != nil {
		return fail(context.Cause(set.held))
	}
	return set.held, set.release, nil
}

// lockSet renews a set of held locks under one context, which is cancelled
// with errLeaseLost when any of them could have expired.
type lockSet struct {
	held            context.Context
	cancel          context.CancelCauseFunc
	ttl, renewEvery time.Duration

	mu    sync.Mutex
	locks []*setLock

	stop, done chan struct{}
	once       sync.Once
}

type setLock struct {
	lock    Lock
	renewed time.Time
}

func newLockSet(holdCtx context.Context, ttl, renewEvery time.Duration) *lockSet {
	held, cancel := context.WithCancelCause(holdCtx)
	s := &lockSet{held: held, cancel: cancel, ttl: ttl, renewEvery: renewEvery, stop: make(chan struct{}), done: make(chan struct{})}
	go s.renew()
	return s
}

func (s *lockSet) renew() {
	defer close(s.done)
	background := context.WithoutCancel(s.held)
	ticker := time.NewTicker(s.renewEvery)
	defer ticker.Stop()
	for {
		select {
		case <-s.stop:
			return
		case <-s.held.Done():
			return
		case <-ticker.C:
		}
		s.mu.Lock()
		locks := append([]*setLock(nil), s.locks...)
		s.mu.Unlock()
		for _, entry := range locks {
			renewed := entry.lock.Renew(background)
			s.mu.Lock()
			if renewed {
				entry.renewed = time.Now()
			}
			lapsed := !renewed && time.Since(entry.renewed) >= s.ttl-s.renewEvery && s.holds(entry)
			s.mu.Unlock()
			if lapsed {
				s.cancel(errLeaseLost)
				return
			}
		}
	}
}

// holds reports whether entry is still in the set; s.mu is held.
func (s *lockSet) holds(entry *setLock) bool {
	for _, e := range s.locks {
		if e == entry {
			return true
		}
	}
	return false
}

// add renews lock from now on.
func (s *lockSet) add(lock Lock) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.locks = append(s.locks, &setLock{lock: lock, renewed: time.Now()})
}

// drop stops renewing lock and releases it.
func (s *lockSet) drop(lock Lock) {
	s.mu.Lock()
	for i, e := range s.locks {
		if e.lock == lock {
			s.locks = append(s.locks[:i], s.locks[i+1:]...)
			break
		}
	}
	s.mu.Unlock()
	lock.Release(context.WithoutCancel(s.held))
}

// release stops renewal and releases every lock in the reverse order of
// acquisition.
func (s *lockSet) release() {
	s.once.Do(func() {
		close(s.stop)
		<-s.done
		s.mu.Lock()
		locks := s.locks
		s.locks = nil
		s.mu.Unlock()
		background := context.WithoutCancel(s.held)
		for i := len(locks) - 1; i >= 0; i-- {
			locks[i].lock.Release(background)
		}
		s.cancel(nil)
	})
}
