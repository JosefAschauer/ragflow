package forkrun

import (
	"context"
	"errors"
	"sync/atomic"
	"testing"
	"time"
)

type flakyLock struct{ renew atomic.Bool }

func (l *flakyLock) AcquireWithin(context.Context) (bool, error) { return true, nil }
func (l *flakyLock) Renew(context.Context) bool                  { return l.renew.Load() }
func (l *flakyLock) Release(context.Context) bool                { return true }

// TestLostLeaseIsNotAUserStop pins that a lease lost under a running call is
// reported as errLeaseLost, which upstream must not map to STOPPED.
func TestLostLeaseIsNotAUserStop(t *testing.T) {
	lock := &flakyLock{}
	held, release, err := hold(context.Background(), lock, 30*time.Millisecond, 10*time.Millisecond)
	if err != nil {
		t.Fatal(err)
	}
	defer release()
	select {
	case <-held.Done():
	case <-time.After(2 * time.Second):
		t.Fatal("the lease was never reported lost")
	}
	got := leaseError(held, held.Err())
	if !errors.Is(got, errLeaseLost) || errors.Is(got, context.Canceled) {
		t.Fatalf("lost lease error = %v; want errLeaseLost without context.Canceled", got)
	}
	if plain := leaseError(context.Background(), context.Canceled); !errors.Is(plain, context.Canceled) {
		t.Fatal("a real cancellation must stay context.Canceled")
	}
}

func TestHeldLeaseKeepsRenewing(t *testing.T) {
	lock := &flakyLock{}
	lock.renew.Store(true)
	held, release, err := hold(context.Background(), lock, 30*time.Millisecond, 10*time.Millisecond)
	if err != nil {
		t.Fatal(err)
	}
	time.Sleep(100 * time.Millisecond)
	if held.Err() != nil {
		t.Fatalf("a renewing lease was cancelled: %v", context.Cause(held))
	}
	release()
	if held.Err() == nil {
		t.Fatal("release must end the held context")
	}
}
