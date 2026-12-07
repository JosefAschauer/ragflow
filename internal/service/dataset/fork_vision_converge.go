package dataset

import (
	"context"
	"errors"
	"fmt"
	"sync"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/forksettings"

	"go.uber.org/zap"
)

// The vision quantization converge (RC-357, invariant 292; P-RC267 U8 R1,
// R4): after a committed settings save, a detached worker brings the current
// generation's vision collection to the dataset row's mode. The rule is
// forksettings.ConvergeVisionQuantization; this file runs it.

// forkVisionConvergeStore is the part of the Qdrant vision store the converge
// reads and writes; *qdrant.Client implements it.
type forkVisionConvergeStore interface {
	VisionQuantizationState(ctx context.Context, collection string) (string, bool, error)
	SetVisionQuantization(ctx context.Context, collection, mode string) error
}

var _ forkVisionConvergeStore = (*qdrant.Client)(nil)

var (
	// forkVisionConvergeSlots bounds the converges that run at once, as
	// prod's four-worker executor. A submitted converge waits for a slot
	// without a bound; the route's deadline counts from the submit.
	forkVisionConvergeSlots = make(chan struct{}, 4)
	// forkVisionConvergeCallTimeout bounds each call of a pass: the row read,
	// the state read and the write (prod's Qdrant client timeout). Tests
	// shorten it.
	forkVisionConvergeCallTimeout = 10 * time.Second
	// forkVisionConvergeDeadline is how long the update route waits for its
	// converge, counted from the submit. Tests shorten it.
	forkVisionConvergeDeadline = forksettings.ConvergeDeadline
	// forkVisionConverges counts the running converges; tests drain it.
	forkVisionConverges sync.WaitGroup
)

// forkVisionConvergeHandle is a submitted converge. outcome is written once,
// before done closes.
type forkVisionConvergeHandle struct {
	submittedAt time.Time
	done        chan struct{}
	outcome     forksettings.ConvergeOutcome
}

// submitForkVisionConverge starts the converge of the dataset on a context
// that keeps ctx's values but is never cancelled and has no deadline: nothing
// stops it before an end state, and a process exit drops it (the next save
// converges). It never fails. A panic anywhere in the goroutine after the
// slot is taken (the rule, the end-state log) ends UNKNOWN with "unexpected
// error: <value>" (P-RC267 U8 R1, lead ruling L2); done closes, the slot is
// freed and the wait group is released on every path.
func submitForkVisionConverge(ctx context.Context, store forkVisionConvergeStore, kbID string) *forkVisionConvergeHandle {
	handle := &forkVisionConvergeHandle{submittedAt: time.Now(), done: make(chan struct{})}
	detached := context.WithoutCancel(ctx)
	forkVisionConverges.Add(1)
	go func() {
		defer forkVisionConverges.Done()
		forkVisionConvergeSlots <- struct{}{}
		defer func() { <-forkVisionConvergeSlots }()
		defer close(handle.done)
		var outcome forksettings.ConvergeOutcome
		defer func() {
			if r := recover(); r != nil {
				outcome = forksettings.ConvergeOutcome{State: forksettings.ConvergeUnknown, Mode: outcome.Mode, Read: outcome.Read,
					Reason: fmt.Sprintf("unexpected error: %v", r)}
				handle.outcome = outcome
				logForkVisionConvergeRecovered(kbID, outcome)
				return
			}
			handle.outcome = outcome
		}()
		outcome = runForkVisionConverge(detached, store, kbID)
		logForkVisionConvergeEnd(kbID, outcome)
	}()
	return handle
}

// logForkVisionConvergeEnd logs an end state other than CONVERGED at ERROR.
func logForkVisionConvergeEnd(kbID string, outcome forksettings.ConvergeOutcome) {
	if outcome.State == forksettings.ConvergeConverged {
		return
	}
	common.Error("RC-357: the vision quantization converge ended "+outcome.State, errors.New(outcome.Reason),
		zap.String("dataset", kbID), zap.String("state", outcome.State), zap.String("mode", outcome.Mode),
		zap.String("read", outcome.Read), zap.String("reason", outcome.Reason))
}

// logForkVisionConvergeRecovered logs a recovered panic's UNKNOWN end. The
// panic may have come from the logger itself, so a second one here is
// dropped: the outcome is already on the handle, and the process lives.
func logForkVisionConvergeRecovered(kbID string, outcome forksettings.ConvergeOutcome) {
	defer func() { _ = recover() }()
	logForkVisionConvergeEnd(kbID, outcome)
}

// wait returns the outcome when the converge has finished by deadline after
// the submit, else nil. "Finished" is read once, after the wait, and the
// answer comes from that one read (prod astra A1). It never cancels the
// converge.
func (h *forkVisionConvergeHandle) wait(deadline time.Duration) *forksettings.ConvergeOutcome {
	timer := time.NewTimer(time.Until(h.submittedAt.Add(deadline)))
	defer timer.Stop()
	select {
	case <-h.done:
	case <-timer.C:
	}
	select {
	case <-h.done:
		outcome := h.outcome
		return &outcome
	default:
		return nil
	}
}

// runForkVisionConverge runs the rule for the dataset: the row from one
// statement on dao.DB, the collection named only by qdrant.VisionName of the
// row's generation (read again on every pass), each call under its own
// timeout.
func runForkVisionConverge(ctx context.Context, store forkVisionConvergeStore, kbID string) forksettings.ConvergeOutcome {
	return forksettings.ConvergeVisionQuantization(
		func() (forksettings.ConvergeRow, bool, error) {
			callCtx, cancel := context.WithTimeout(ctx, forkVisionConvergeCallTimeout)
			defer cancel()
			tenantID, generation, config, found, err := dao.NewForkProfileDAO().VisionConvergeRow(callCtx, kbID)
			return forksettings.ConvergeRow{TenantID: tenantID, Generation: int64(generation), Config: config}, found, err
		},
		func(row forksettings.ConvergeRow) (string, error) {
			return qdrant.VisionName(row.TenantID, kbID, row.Generation)
		},
		func(collection string) (string, bool, error) {
			callCtx, cancel := context.WithTimeout(ctx, forkVisionConvergeCallTimeout)
			defer cancel()
			return store.VisionQuantizationState(callCtx, collection)
		},
		func(collection, mode string) error {
			callCtx, cancel := context.WithTimeout(ctx, forkVisionConvergeCallTimeout)
			defer cancel()
			err := store.SetVisionQuantization(callCtx, collection, mode)
			if err != nil {
				common.Warn("RC-357: writing the vision quantization failed; reading again",
					zap.String("dataset", kbID), zap.String("collection", collection), zap.String("mode", mode), zap.Error(err))
			}
			return err
		},
	)
}
