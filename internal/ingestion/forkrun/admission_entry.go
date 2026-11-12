package forkrun

import (
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"sync"

	"ragflow/internal/entity"
	"ragflow/internal/visioncanonical"
)

// What the runner puts on a call's context for the entry's admission take
// (p5_u2_fewer_workers_design.md v3.2, 3.3 and 3.5): the document-level
// size of a canonical call (its request is marshalled bytes the entry does
// not decode), the run's source holder (the payload the release step may
// drop while the take waits) and, for a canonical call, how to rebuild its
// request after a restore. A look-ahead call carries tryOnce (lookahead.fill).

type admissionCallKey struct{}

type tryOnceKey struct{}

type admissionCall struct {
	n       int64
	holder  *sourceHolder
	rebuild func(src visioncanonical.Source) ([]byte, error)
}

func withAdmissionCall(ctx context.Context, call admissionCall) context.Context {
	return context.WithValue(ctx, admissionCallKey{}, call)
}

func admissionCallOf(ctx context.Context) admissionCall {
	call, _ := ctx.Value(admissionCallKey{}).(admissionCall)
	return call
}

func withTryOnce(ctx context.Context) context.Context {
	return context.WithValue(ctx, tryOnceKey{}, true)
}

func tryOnceOf(ctx context.Context) bool { v, _ := ctx.Value(tryOnceKey{}).(bool); return v }

// errNoCanonicalSize is a canonical call whose context carries no size: the
// runner is the only caller and always sets it.
var errNoCanonicalSize = errors.New("fork admission: a canonical call needs its document size on the context")

// sourceHolder is the one owner of a run's encoded source: the run and its
// entries read the source through it, the admission's release step drops it
// while the run's take waits, and it is read back (Store.SourceBytes, the
// same bytes by size and digest) before the child spawns, or on demand by a
// look-ahead call built meanwhile.
type sourceHolder struct {
	mu    sync.Mutex
	doc   *entity.Document
	store Store
	name  string
	sha   string
	size  int
	// bytes is what the holder costs resident: the base64 encoding.
	bytes int64
	b64   string
}

// newSourceHolder encodes source once; the caller drops its own reference.
func newSourceHolder(doc *entity.Document, store Store, source []byte) *sourceHolder {
	sum := sha256.Sum256(source)
	b64 := base64.StdEncoding.EncodeToString(source)
	return &sourceHolder{doc: doc, store: store, name: docName(doc), sha: hex.EncodeToString(sum[:]), size: len(source),
		bytes: int64(len(b64)), b64: b64}
}

// src is the source as every request carries it, read back when released.
func (h *sourceHolder) src(ctx context.Context) (visioncanonical.Source, error) {
	if err := h.restore(ctx); err != nil {
		return visioncanonical.Source{}, err
	}
	h.mu.Lock()
	defer h.mu.Unlock()
	return visioncanonical.Source{Name: h.name, SHA256: h.sha, BytesB64: h.b64}, nil
}

func (h *sourceHolder) release() {
	h.mu.Lock()
	defer h.mu.Unlock()
	h.b64 = ""
}

// restore reads the source back when it was released; the stored source
// must still be the one the run planned.
func (h *sourceHolder) restore(ctx context.Context) error {
	h.mu.Lock()
	defer h.mu.Unlock()
	if h.b64 != "" {
		return nil
	}
	source, err := h.store.SourceBytes(ctx, h.doc)
	if err != nil {
		return fmt.Errorf("fork profile: read source back: %w", err)
	}
	sum := sha256.Sum256(source)
	if len(source) != h.size || hex.EncodeToString(sum[:]) != h.sha {
		return errors.New("fork profile: the stored source changed while the run waited")
	}
	h.b64 = base64.StdEncoding.EncodeToString(source)
	return nil
}

// payload is the holder as a take's payload; drop and refill handle the
// entry's own copy of the source (its request) beside the holder's.
func (h *sourceHolder) payload(drop func(), refill func(b64 string)) *Payload {
	return &Payload{Bytes: h.bytes,
		Release: func() {
			drop()
			h.release()
		},
		Restore: func(ctx context.Context) error {
			if err := h.restore(ctx); err != nil {
				return err
			}
			h.mu.Lock()
			defer h.mu.Unlock()
			refill(h.b64)
			return nil
		}}
}

// ChildAdmission is the process's child admission, which Runner.Run checks
// before the purge and wakes when it returns.
func (p *ProcessSidecar) ChildAdmission() *ChildAdmission { return p.Admission }

// admit takes the admission for one child and returns the per-call command
// with the child's supervisor; the grant's Release is deferred first by the
// caller so it runs last.
func (p *ProcessSidecar) admit(ctx context.Context, take childTake) (*ChildGrant, visioncanonical.Command, error) {
	take.TryOnce = tryOnceOf(ctx)
	grant, err := p.Admission.Admit(ctx, take)
	if err != nil {
		return nil, visioncanonical.Command{}, err
	}
	command := p.Command
	command.Supervise = grant.Supervise()
	return grant, command, nil
}

// marshalledLen is the request's length as the boundary marshals it (R of
// the enrich and visual-graph calls, whose requests carry no source).
func marshalledLen(request any) int64 {
	data, err := json.Marshal(request)
	if err != nil {
		return 0
	}
	return int64(len(data))
}

// Parent bytes per path (r2 F6): canonical 3.75 x R (the clone, the
// unmarshalled base64 string, the decoded source, the re-encoding); plan,
// index, enrich and visual graph 1 x R (the marshal inside the boundary
// call). The Docling copy a canonical child writes to tmpfs is the decoded
// source, 0.75 x the base64 length.
func canonicalParentBytes(request int64) int64 { return request * 15 / 4 }

func canonicalTmpBytes(b64 int64) int64 { return b64 * 3 / 4 }
