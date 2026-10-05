package forkrun

import (
	"context"
	"errors"
	"time"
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
