package forkrun

import (
	"context"
	"errors"
	"fmt"
	"strconv"
	"time"

	"ragflow/internal/engine/kvrocks"
)

// Visual-graph Kvrocks keys, all keyed by the dataset:
//   - forkvg_<kb>: the build lease, held for the whole dataset build;
//   - forkvg_fence_<kb>: the publication fence, held briefly by a build
//     mutation and by a purge's token bump;
//   - forkvg_detach_<kb>: the detach mutex, held around one document's owner
//     detach inside a purge;
//   - forkvg_bump_pending_<kb>: the count of purges waiting to bump the token;
//     the gateway refuses build mutations while it is above zero.
const (
	vgFenceTTL       = 2 * time.Minute
	vgBumpPendingTTL = 3 * time.Minute
)

// The fence and detach waits are bounded on their own, whatever deadline the
// caller's context has (the sweep and Runner.Run have none). A build
// mutation's fence wait is shorter: the mutation is one request of the fork's
// Qdrant client, which gives up after vgForkClientTimeout, so its fence wait
// plus its bounded token read and forward (vgBuildForwardTimeout) stay below
// that. Tests shorten them.
var (
	vgFenceWait      = 2 * time.Minute
	vgBuildFenceWait = 15 * time.Second
	vgDetachWait     = 2 * time.Minute
)

// vgForkClientTimeout is the fork-vg.v1 child's Qdrant client timeout
// (vision_sidecar/canonical_index.py, QdrantConnection timeout); a Go test
// reads the literal there.
const vgForkClientTimeout = 60 * time.Second

// vgKvrocks returns the client behind the visual-graph keys. Tests replace it.
var vgKvrocks = kvrocks.Get

func vgClient() (*kvrocks.Client, error) {
	client := vgKvrocks()
	if client == nil || !client.IsAlive() {
		return nil, errors.New("fork profile: no Kvrocks client for the visual-graph keys")
	}
	return client, nil
}

// VGLocks returns the lock behind a dataset's visual-graph build lease. Tests
// replace it.
var VGLocks = func(kbID, owner string) (Lock, error) {
	client, err := vgClient()
	if err != nil {
		return nil, err
	}
	return client.NewLock("forkvg_"+kbID, owner, RunLeaseTTL, time.Second), nil
}

// VGFenceLocks returns a dataset's publication fence lock, as purges, the
// sweep's snapshot and publication and dataset delete take it. Tests replace
// it.
var VGFenceLocks = func(kbID, owner string) (Lock, error) {
	return vgFenceLock(kbID, owner, vgFenceWait)
}

// vgBuildFenceLocks returns the same fence lock with a build mutation's wait.
// Tests replace it.
var vgBuildFenceLocks = func(kbID, owner string) (Lock, error) {
	return vgFenceLock(kbID, owner, vgBuildFenceWait)
}

func vgFenceLock(kbID, owner string, wait time.Duration) (Lock, error) {
	client, err := vgClient()
	if err != nil {
		return nil, err
	}
	return client.NewLock("forkvg_fence_"+kbID, owner, vgFenceTTL, wait), nil
}

// VGDetachLocks returns a dataset's detach mutex, a renewed lease (RunLeaseTTL,
// RunLeaseRenew). Tests replace it.
var VGDetachLocks = func(kbID, owner string) (Lock, error) {
	client, err := vgClient()
	if err != nil {
		return nil, err
	}
	return client.NewLock("forkvg_detach_"+kbID, owner, RunLeaseTTL, vgDetachWait), nil
}

func vgBumpPendingKey(kbID string) string { return "forkvg_bump_pending_" + kbID }

// RaiseBumpPending counts one more purge of the dataset waiting to bump its
// token and refreshes the count's TTL, so a dead purge's increment lapses.
// Tests replace it.
var RaiseBumpPending = func(ctx context.Context, kbID string) error {
	client, err := vgClient()
	if err != nil {
		return err
	}
	if _, err := client.AddCounter(ctx, vgBumpPendingKey(kbID), 1, vgBumpPendingTTL); err != nil {
		return fmt.Errorf("fork profile: raise visual-graph bump-pending: %w", err)
	}
	return nil
}

// LowerBumpPending takes back one RaiseBumpPending, on success and on failure
// alike. Other purges' increments stay counted. Tests replace it.
var LowerBumpPending = func(ctx context.Context, kbID string) error {
	client, err := vgClient()
	if err != nil {
		return err
	}
	if _, err := client.AddCounter(ctx, vgBumpPendingKey(kbID), -1, vgBumpPendingTTL); err != nil {
		return fmt.Errorf("fork profile: lower visual-graph bump-pending: %w", err)
	}
	return nil
}

// BumpPending reports whether a purge of the dataset waits to bump its token.
// A Kvrocks error is returned, never read as "none pending". Tests replace it.
var BumpPending = func(ctx context.Context, kbID string) (bool, error) {
	client, err := vgClient()
	if err != nil {
		return false, err
	}
	value, err := client.Get(ctx, vgBumpPendingKey(kbID))
	if err != nil {
		return false, fmt.Errorf("fork profile: read visual-graph bump-pending: %w", err)
	}
	if value == "" {
		return false, nil
	}
	count, err := strconv.ParseInt(value, 10, 64)
	if err != nil {
		return false, fmt.Errorf("fork profile: visual-graph bump-pending is not a count: %q", value)
	}
	return count > 0, nil
}

// holdSplit acquires lock within waitCtx and keeps it renewed for holdCtx's
// life. Ending waitCtx after acquisition leaves the hold alone. When renewal
// fails past ttl-renewEvery, the returned context is cancelled with
// errLeaseLost (LeaseLost reports it).
func holdSplit(waitCtx, holdCtx context.Context, lock Lock, ttl, renewEvery time.Duration) (context.Context, func(), error) {
	acquired, err := lock.AcquireWithin(waitCtx)
	if err != nil {
		return nil, nil, err
	}
	if !acquired {
		return nil, nil, ErrLeaseUnavailable
	}
	held, cancel := context.WithCancelCause(holdCtx)
	background := context.WithoutCancel(holdCtx)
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
				if lock.Renew(background) {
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
		lock.Release(background)
		cancel(nil)
	}
	return held, release, nil
}
