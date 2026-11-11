package forkrun

import (
	"context"
	"errors"
	"fmt"
	"sync"
	"time"

	"go.uber.org/zap"

	"ragflow/internal/common"
)

// ChildExclusion is the ingestor's process-local exclusion over its sidecar
// children (operator decision 2026-11-11, "exclusive now, adaptive later":
// a large document's parse run is exclusive, no other child of the process
// overlaps its source read or its own children). One per process, on the
// one ProcessSidecar: every spawn entry (Plan, Canonical, Index, Enrich,
// VisualGraph) holds it shared around its child, before any Kvrocks lease,
// and Runner.Run holds it exclusive around a document above largeSource,
// after the large-source gate and before the source read (rebase invariant
// L26). A pending exclusive blocks new shared takes, so the children in
// flight drain and the large run starts next; a cancelled pending exclusive
// clears that preference at once. The large run's own children pass under
// the owner its context carries. A wait ends with the caller's context: a
// lost lease is errLeaseLost alone (never a user stop), any other end keeps
// the context error with its cause.
type ChildExclusion struct {
	mu sync.Mutex
	// changed is closed and replaced on every state change; waiters block on
	// the channel they read under mu.
	changed chan struct{}
	holders []*childHolder
	owner   *exclusiveOwner
	// pending are the documents whose exclusive take is waiting.
	pending []string
}

type childHolder struct{ kind, docID string }

// exclusiveOwner identifies one exclusive hold; the context Exclusive returns
// carries it, and a shared take under it passes while that hold lasts.
type exclusiveOwner struct{ docID string }

type exclusiveOwnerKey struct{}

// errNoChildExclusion is a spawn entry, or a large document's run, on a
// sidecar without the exclusion.
var errNoChildExclusion = errors.New("fork profile: no child exclusion is configured")

func NewChildExclusion() *ChildExclusion {
	return &ChildExclusion{changed: make(chan struct{})}
}

// Shared holds the exclusion shared for one child of kind for docID, from
// before the child starts until release; a take under the current owner's
// context passes at once.
func (e *ChildExclusion) Shared(ctx context.Context, kind, docID string) (func(), error) {
	if e == nil {
		return nil, errNoChildExclusion
	}
	e.mu.Lock()
	defer e.mu.Unlock()
	if owner, _ := ctx.Value(exclusiveOwnerKey{}).(*exclusiveOwner); owner != nil && owner == e.owner {
		return func() {}, nil
	}
	var since time.Time
	for e.owner != nil || len(e.pending) > 0 {
		if since.IsZero() {
			since = time.Now()
			common.Info("fork profile: child waits for the exclusive large run", zap.String("doc_id", docID),
				zap.String("kind", kind), zap.String("large_doc_id", e.largeDocID()))
		}
		if err := e.wait(ctx); err != nil {
			return nil, err
		}
	}
	if !since.IsZero() {
		common.Info("fork profile: child waited for the exclusive large run", zap.String("doc_id", docID),
			zap.String("kind", kind), zap.Float64("wait_seconds", time.Since(since).Seconds()))
	}
	holder := &childHolder{kind: kind, docID: docID}
	e.holders = append(e.holders, holder)
	return sync.OnceFunc(func() {
		e.mu.Lock()
		defer e.mu.Unlock()
		for i, h := range e.holders {
			if h == holder {
				e.holders = append(e.holders[:i], e.holders[i+1:]...)
				break
			}
		}
		e.broadcast()
	}), nil
}

// Exclusive holds the exclusion exclusive for docID's run once every shared
// holder released, blocking new shared takes meanwhile. The returned context
// carries the owner: a shared take under it passes.
func (e *ChildExclusion) Exclusive(ctx context.Context, docID string) (context.Context, func(), error) {
	if e == nil {
		return nil, nil, errNoChildExclusion
	}
	e.mu.Lock()
	defer e.mu.Unlock()
	e.pending = append(e.pending, docID)
	if len(e.holders) > 0 {
		kinds := make([]string, 0, len(e.holders))
		for _, h := range e.holders {
			kinds = append(kinds, h.kind)
		}
		common.Info("fork profile: large run waits for children to return", zap.String("doc_id", docID),
			zap.Int("children", len(e.holders)), zap.Strings("kinds", kinds))
	}
	for e.owner != nil || len(e.holders) > 0 {
		if err := e.wait(ctx); err != nil {
			e.dropPending(docID)
			e.broadcast()
			return nil, nil, err
		}
	}
	e.dropPending(docID)
	owner := &exclusiveOwner{docID: docID}
	e.owner = owner
	return context.WithValue(ctx, exclusiveOwnerKey{}, owner), sync.OnceFunc(func() {
		e.mu.Lock()
		defer e.mu.Unlock()
		e.owner = nil
		e.broadcast()
	}), nil
}

// wait blocks, with mu released, until the state changes or ctx ends; mu is
// held again on return. A lost lease is reported alone, so no caller reads
// it as a user stop; any other end keeps the context error with its cause
// (a preempted look-ahead reads as cancelled and preempted).
func (e *ChildExclusion) wait(ctx context.Context) error {
	changed := e.changed
	e.mu.Unlock()
	defer e.mu.Lock()
	select {
	case <-changed:
		return nil
	case <-ctx.Done():
		cause := context.Cause(ctx)
		switch err := ctx.Err(); {
		case errors.Is(cause, errLeaseLost):
			return cause
		case cause == err:
			return err
		default:
			return fmt.Errorf("%w (%w)", err, cause)
		}
	}
}

func (e *ChildExclusion) broadcast() {
	close(e.changed)
	e.changed = make(chan struct{})
}

func (e *ChildExclusion) dropPending(docID string) {
	for i, d := range e.pending {
		if d == docID {
			e.pending = append(e.pending[:i], e.pending[i+1:]...)
			return
		}
	}
}

// largeDocID is the document a shared take waits for: the owner, else the
// first pending exclusive. mu is held.
func (e *ChildExclusion) largeDocID() string {
	if e.owner != nil {
		return e.owner.docID
	}
	return e.pending[0]
}
