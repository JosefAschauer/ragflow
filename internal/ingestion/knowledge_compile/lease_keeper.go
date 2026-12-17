//
//  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
//
//  Licensed under the Apache License, Version 2.0 (the "License");
//  you may not use this file except in compliance with the License.
//  You may obtain a copy of the License at
//
//      http://www.apache.org/licenses/LICENSE-2.0
//
//  Unless required by applicable law or agreed to in writing, software
//  distributed under the License is distributed on an "AS IS" BASIS,
//  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
//  See the License for the specific language governing permissions and
//  limitations under the License.
//

package knowledge_compile

import (
	"context"
	"errors"
	"fmt"
	"sync"
	"time"

	"go.uber.org/zap"

	"ragflow/internal/common"
)

// leaseTouchBound bounds one touch and one release: a touch waits on the row lock
// of the dataset, which a compile worker's write or a rebuild can hold.
const leaseTouchBound = 30 * time.Second

// leaseTouchBackoff is the pause before a failed touch is retried.
const leaseTouchBackoff = 2 * time.Second

type keptLease struct {
	datasetID string
	token     string
	// confirmed is the expiry the last confirmed touch (or the take) gave the
	// lease. The expiry timer is armed from it.
	confirmed time.Time
	timer     *time.Timer
}

// DeleteLeaseKeeper keeps the delete leases of one delete alive and tells the
// delete when one is lost. The delete creates it before its first external step
// and derives every context of that work from the returned leaseCtx, so a lost
// lease cancels the work with the cause ErrDatasetLeaseLost.
//
// Ticks renew each lease every RestoreLeaseTTL/3. A lease lost or lapsed cancels
// leaseCtx. A database error is retried and does not cancel by itself; an
// independent timer per lease cancels leaseCtx at the last confirmed expiry minus
// RestoreLeaseTTL/6, so a touch that hangs cannot let a lease lapse uncancelled.
type DeleteLeaseKeeper struct {
	leaseCtx context.Context
	cancel   context.CancelCauseFunc
	tickCtx  context.Context
	stopTick context.CancelFunc

	// Seams: the real functions in production.
	touch    func(ctx context.Context, datasetID, token string, ttl time.Duration) (time.Time, bool, error)
	end      func(ctx context.Context, datasetID, token string) error
	now      func() time.Time
	ttl      time.Duration
	interval time.Duration
	backoff  time.Duration

	mu       sync.Mutex
	leases   []*keptLease
	started  bool
	stopped  bool
	released bool
	done     chan struct{}
}

// NewDeleteLeaseKeeper returns a keeper and the context every external step of
// the delete runs on.
func NewDeleteLeaseKeeper(parent context.Context) (*DeleteLeaseKeeper, context.Context) {
	leaseCtx, cancel := context.WithCancelCause(parent)
	tickCtx, stopTick := context.WithCancel(leaseCtx)
	k := &DeleteLeaseKeeper{
		leaseCtx: leaseCtx,
		cancel:   cancel,
		tickCtx:  tickCtx,
		stopTick: stopTick,
		touch:    touchDatasetLease,
		end:      EndRestoreLease,
		now:      time.Now,
		ttl:      RestoreLeaseTTL,
		interval: RestoreLeaseTTL / 3,
		backoff:  leaseTouchBackoff,
		done:     make(chan struct{}),
	}
	return k, leaseCtx
}

func (k *DeleteLeaseKeeper) lost(datasetID string) {
	k.cancel(fmt.Errorf("%w: %s", ErrDatasetLeaseLost, datasetID))
}

// expire is the expiry timer's callback. Stopping a timer does not stop a callback
// that already started, so it checks stopped under k.mu: after halt (and so after
// Finish returned) it must not cancel leaseCtx. It cancels while holding k.mu;
// nothing derived from leaseCtx takes k.mu synchronously, so this cannot deadlock.
func (k *DeleteLeaseKeeper) expire(datasetID string) {
	k.mu.Lock()
	defer k.mu.Unlock()
	if k.stopped {
		return
	}
	k.lost(datasetID)
}

// armTimer (re)arms the expiry timer of l. The caller holds k.mu.
func (k *DeleteLeaseKeeper) armTimer(l *keptLease) {
	wait := l.confirmed.Add(-k.ttl / 6).Sub(k.now())
	if l.timer != nil {
		l.timer.Stop()
	}
	datasetID := l.datasetID
	l.timer = time.AfterFunc(wait, func() { k.expire(datasetID) })
}

// Add registers a lease as soon as it is taken. An empty token (no database) is
// ignored. The first Add starts the renewal goroutine.
func (k *DeleteLeaseKeeper) Add(datasetID, token string) {
	if token == "" {
		return
	}
	k.mu.Lock()
	defer k.mu.Unlock()
	if k.stopped {
		return
	}
	l := &keptLease{datasetID: datasetID, token: token, confirmed: k.now().Add(k.ttl)}
	replaced := false
	for i, existing := range k.leases {
		if existing.datasetID == datasetID {
			if existing.timer != nil {
				existing.timer.Stop()
			}
			k.leases[i] = l
			replaced = true
			break
		}
	}
	if !replaced {
		k.leases = append(k.leases, l)
	}
	k.armTimer(l)
	if !k.started {
		k.started = true
		go k.run()
	}
}

func (k *DeleteLeaseKeeper) snapshot() []*keptLease {
	k.mu.Lock()
	defer k.mu.Unlock()
	return append([]*keptLease(nil), k.leases...)
}

func (k *DeleteLeaseKeeper) run() {
	defer close(k.done)
	ticker := time.NewTicker(k.interval)
	defer ticker.Stop()
	for {
		select {
		case <-k.tickCtx.Done():
			return
		case <-ticker.C:
			for _, l := range k.snapshot() {
				if !k.renew(l) {
					return
				}
			}
		}
	}
}

// renew touches one lease until it is confirmed, found lost, or the keeper
// stops. A database error is retried after a pause; the expiry timer is what
// ends a run of errors. It reports false when the goroutine should end.
func (k *DeleteLeaseKeeper) renew(l *keptLease) bool {
	for {
		ctx, cancel := context.WithTimeout(k.tickCtx, leaseTouchBound)
		expires, ok, err := k.touch(ctx, l.datasetID, l.token, k.ttl)
		cancel()
		if k.tickCtx.Err() != nil {
			return false
		}
		switch {
		case err != nil:
			common.Warn("delete lease keeper: touch failed, retrying",
				zap.String("dataset_id", l.datasetID), zap.Error(err))
			select {
			case <-k.tickCtx.Done():
				return false
			case <-time.After(k.backoff):
			}
		case !ok:
			k.lost(l.datasetID)
			return false
		default:
			k.mu.Lock()
			l.confirmed = expires
			if !k.stopped {
				k.armTimer(l)
			}
			k.mu.Unlock()
			return true
		}
	}
}

// halt stops the renewal goroutine, joins it and stops every expiry timer.
func (k *DeleteLeaseKeeper) halt() {
	k.stopTick()
	k.mu.Lock()
	started := k.started
	k.stopped = true
	k.mu.Unlock()
	if started {
		<-k.done
	}
	k.mu.Lock()
	for _, l := range k.leases {
		if l.timer != nil {
			l.timer.Stop()
		}
	}
	k.mu.Unlock()
}

// Finish ends renewal and confirms every lease once, synchronously, before the
// delete's row transaction. After it no touch runs again. A lease the keeper
// already found lost, lapsed, or whose token changed returns ErrDatasetLeaseLost:
// a lapse is refused here, never re-armed. A database error is returned as is.
func (k *DeleteLeaseKeeper) Finish(ctx context.Context) error {
	k.halt()
	if cause := context.Cause(k.leaseCtx); errors.Is(cause, ErrDatasetLeaseLost) {
		return cause
	}
	for _, l := range k.snapshot() {
		touchCtx, cancel := context.WithTimeout(ctx, leaseTouchBound)
		_, ok, err := k.touch(touchCtx, l.datasetID, l.token, k.ttl)
		cancel()
		if err != nil {
			return err
		}
		if !ok {
			return fmt.Errorf("%w: %s", ErrDatasetLeaseLost, l.datasetID)
		}
	}
	return nil
}

// Release stops the keeper if it still runs and ends every registered lease, on
// a context detached from ctx and bounded at 30 seconds: the failure exits that
// call it often run with a cancelled context, and a lease left behind blocks the
// dataset until it lapses. Errors are joined and logged; callers ignore them.
// It is idempotent and safe after Finish.
func (k *DeleteLeaseKeeper) Release(ctx context.Context) error {
	k.halt()
	k.mu.Lock()
	if k.released {
		k.mu.Unlock()
		return nil
	}
	k.released = true
	k.mu.Unlock()
	endCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), leaseTouchBound)
	defer cancel()
	var errs []error
	for _, l := range k.snapshot() {
		if err := k.end(endCtx, l.datasetID, l.token); err != nil {
			common.Warn("delete lease keeper: release failed",
				zap.String("dataset_id", l.datasetID), zap.Error(err))
			errs = append(errs, fmt.Errorf("release the delete lease of %s: %w", l.datasetID, err))
		}
	}
	k.cancel(context.Canceled)
	return errors.Join(errs...)
}
