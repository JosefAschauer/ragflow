package forkrun

import (
	"context"
	"errors"
	"fmt"
	"time"

	"go.uber.org/zap"

	"ragflow/internal/common"
	"ragflow/internal/entity"
)

// LargeSourceLease is the lab-wide large-source gate (operator decision
// 2026-11-09: one large document at a time). Every fork path that reads a
// source above largeSource (Run, EnrichmentBackfill.Queue) holds it, one
// holder, from before the read until it drops the source; the order is run
// lease (L24), then this gate, then the vision runtime lease, then the tenant
// lock (rebase invariant L26).
const LargeSourceLease = "fork_large_source"

// LargeSourceWait bounds a run's wait for the gate. The broker's redelivery
// window (about 14 minutes) is far shorter than a large run, so the run waits
// inside its own lease; the task heartbeat keeps the message alive.
const LargeSourceWait = 48 * time.Hour

// largeSource is the source size above which a read takes the gate (the
// sources the bound admitted before maxSource was raised). Tests lower it.
var largeSource int64 = 128 << 20

// ErrLargeSourceBusy reports that the large-source gate stayed with another
// document: a run waited LargeSourceWait for it, a backfill tried it once (or
// no gate is configured). Nothing of the fork's output was written. It wraps
// neither errLeaseLost nor ErrNotAdmitted.
var ErrLargeSourceBusy = errors.New("fork profile: another large document held the large-source gate for 48 h; re-run")

// holdLargeSource takes the gate for a document above largeSource through
// locks (the lock on one key, waiting up to its wait; 0 tries once), waiting up
// to wait and renewed every renewEvery within ttl. A smaller document returns
// ctx and a no-op release. The returned context is a child of ctx, cancelled
// with errLeaseLost when the gate lapses: the caller reports its errors
// through leaseError on it. ErrLeaseUnavailable becomes ErrLargeSourceBusy; a
// stop or a lost parent lease keeps its own error.
func holdLargeSource(ctx context.Context, doc *entity.Document, locks func(key string, wait time.Duration) Lock,
	wait, ttl, renewEvery time.Duration) (context.Context, func(), error) {
	if doc.Size <= largeSource {
		return ctx, func() {}, nil
	}
	if locks == nil {
		return nil, nil, errNoLargeSourceGate
	}
	if wait > 0 {
		common.Info("fork profile: large source waits for the large-source gate", zap.String("doc_id", doc.ID),
			zap.Int64("size", doc.Size), zap.String("gate", LargeSourceLease))
	}
	gate := SlotLock{Key: LargeSourceLease, Locks: locks, Wait: wait, TTL: ttl, RenewEvery: renewEvery}
	held, release, err := gate.Shared(ctx, 1)
	if errors.Is(err, ErrLeaseUnavailable) {
		return nil, nil, ErrLargeSourceBusy
	}
	if err != nil {
		return nil, nil, fmt.Errorf("large-source gate: %w", err)
	}
	return held, release, nil
}

// errNoLargeSourceGate is a large document on a path without a gate.
var errNoLargeSourceGate = errors.New("fork profile: no large-source gate is configured")
