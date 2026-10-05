package forkrun

import (
	"context"
	"errors"
	"time"

	"ragflow/internal/engine/kvrocks"
)

// Lock is the part of a Kvrocks DistributedLock a lease needs.
type Lock interface {
	AcquireWithin(ctx context.Context) (bool, error)
	Renew(ctx context.Context) bool
	Release(ctx context.Context) bool
}

// ErrLeaseUnavailable reports that another holder has the lease.
var ErrLeaseUnavailable = errors.New("fork profile: lease held elsewhere")

// errLeaseLost is the cancellation cause when renewal stopped succeeding.
var errLeaseLost = errors.New("fork profile: lease lost")

// A fork-profile document's run lease ("forkrun_<doc_id>", rebase invariant
// L24) is held by its run and by every purge of its output, so a purge never
// removes what a live run still writes.
const (
	RunLeaseTTL   = 5 * time.Minute
	RunLeaseRenew = time.Minute
)

// RunLocks returns the lock behind a document's run lease. Tests replace it.
var RunLocks = func(docID, owner string) (Lock, error) {
	client := kvrocks.Get()
	if client == nil {
		return nil, errors.New("fork profile: no Kvrocks client for the run lease")
	}
	return client.NewLock("forkrun_"+docID, owner, RunLeaseTTL, time.Second), nil
}

// HoldRunLease takes the document's run lease; ErrLeaseUnavailable means a run
// or purge of the document holds it.
func HoldRunLease(ctx context.Context, docID, owner string) (context.Context, func(), error) {
	lock, err := RunLocks(docID, owner)
	if err != nil {
		return nil, nil, err
	}
	return hold(ctx, lock, RunLeaseTTL, RunLeaseRenew)
}

// HoldLease acquires lock and renews it until release is called; the returned
// context is cancelled with a lease-lost cause when the lease may have expired.
func HoldLease(ctx context.Context, lock Lock, ttl, renewEvery time.Duration) (context.Context, func(), error) {
	return hold(ctx, lock, ttl, renewEvery)
}

// LeaseLost reports whether ctx (or its error chain) ended because a lease was
// lost: the work stops without a terminal status, for redelivery, and is never
// recorded as a user stop.
func LeaseLost(ctx context.Context, err error) bool {
	return errors.Is(context.Cause(ctx), errLeaseLost) || errors.Is(err, errLeaseLost)
}

// hold acquires lock and keeps it renewed until release is called. Renewal
// failures are tolerated until the lease could have expired; then the returned
// context is cancelled with errLeaseLost, so the work under it stops.
func hold(ctx context.Context, lock Lock, ttl, renewEvery time.Duration) (context.Context, func(), error) {
	acquired, err := lock.AcquireWithin(ctx)
	if err != nil {
		return nil, nil, err
	}
	if !acquired {
		return nil, nil, ErrLeaseUnavailable
	}
	held, cancel := context.WithCancelCause(ctx)
	stop := make(chan struct{})
	done := make(chan struct{})
	go func() {
		defer close(done)
		ticker := time.NewTicker(renewEvery)
		defer ticker.Stop()
		renewed := time.Now()
		for {
			select {
			case <-stop:
				return
			case <-held.Done():
				return
			case <-ticker.C:
				if lock.Renew(context.WithoutCancel(ctx)) {
					renewed = time.Now()
				} else if time.Since(renewed) >= ttl-renewEvery {
					cancel(errLeaseLost)
					return
				}
			}
		}
	}()
	release := func() {
		close(stop)
		<-done
		lock.Release(context.WithoutCancel(ctx))
		cancel(nil)
	}
	return held, release, nil
}
