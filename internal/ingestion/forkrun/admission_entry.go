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
	// releases counts the release steps: a read-back publishes its bytes
	// only when no release landed during its store read.
	releases uint64
	// hookAfterRead runs outside mu between the store read and the publish
	// (an interleaving pin's hook; nil in production).
	hookAfterRead func()
}

// newSourceHolder encodes source once; the caller drops its own reference.
func newSourceHolder(doc *entity.Document, store Store, source []byte) *sourceHolder {
	sum := sha256.Sum256(source)
	b64 := base64.StdEncoding.EncodeToString(source)
	return &sourceHolder{doc: doc, store: store, name: docName(doc), sha: hex.EncodeToString(sum[:]), size: len(source),
		bytes: int64(len(b64)), b64: b64}
}

// src is the source as every request carries it, read back when it was
// released; the caller gets the bytes fill returned, so a release landing
// after the read cannot hand it an empty source (astra r1 F4).
func (h *sourceHolder) src(ctx context.Context) (visioncanonical.Source, error) {
	b64, err := h.fill(ctx)
	if err != nil {
		return visioncanonical.Source{}, err
	}
	return visioncanonical.Source{Name: h.name, SHA256: h.sha, BytesB64: b64}, nil
}

// resident is the source only while it is resident: a look-ahead call
// built while the run's take is released must not read it back before its
// tryOnce (astra r1 F5b), so it misses instead.
func (h *sourceHolder) resident() (visioncanonical.Source, bool) {
	h.mu.Lock()
	defer h.mu.Unlock()
	if h.b64 == "" {
		return visioncanonical.Source{}, false
	}
	return visioncanonical.Source{Name: h.name, SHA256: h.sha, BytesB64: h.b64}, true
}

func (h *sourceHolder) release() {
	h.mu.Lock()
	defer h.mu.Unlock()
	h.b64 = ""
	h.releases++
}

// fill is the encoded source, read back from the store when it was
// released; the stored source must still be the one the run planned. The
// store read runs outside mu: the admission's release step takes mu under
// its own lock and must never wait on a store read (sol r2 R2-4). The bytes
// read are published under mu unless a release landed meanwhile (the
// release stays effective), and returned to the caller either way.
func (h *sourceHolder) fill(ctx context.Context) (string, error) {
	h.mu.Lock()
	b64, releases := h.b64, h.releases
	h.mu.Unlock()
	if b64 != "" {
		return b64, nil
	}
	source, err := h.store.SourceBytes(ctx, h.doc)
	if err != nil {
		return "", fmt.Errorf("fork profile: read source back: %w", err)
	}
	sum := sha256.Sum256(source)
	if len(source) != h.size || hex.EncodeToString(sum[:]) != h.sha {
		return "", errors.New("fork profile: the stored source changed while the run waited")
	}
	b64 = base64.StdEncoding.EncodeToString(source)
	if h.hookAfterRead != nil {
		h.hookAfterRead()
	}
	h.mu.Lock()
	defer h.mu.Unlock()
	if h.b64 == "" && h.releases == releases {
		h.b64 = b64
	}
	return b64, nil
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
			b64, err := h.fill(ctx)
			if err != nil {
				return err
			}
			h.mu.Lock()
			defer h.mu.Unlock()
			refill(b64)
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

// The takes the entries present, one builder per kind, shared with the
// runner's pre-purge check and the test sidecars (sol r1 F10): plan n = the
// base64 source; canonical n = the document's base64 source (on the
// context); index n = the base64 source a vision range carries plus
// maxResult, a text index the cap alone (not durable: it identifies no
// document, sol r1 F4); enrich and visual graph the request.
func planTake(request visioncanonical.PlanRequest) childTake {
	n := int64(len(request.Source.BytesB64))
	return childTake{Kind: "plan", DocID: request.Scope.DocID, N: n, ParentBytes: n, Durable: true}
}

func canonicalTake(docID string, n, request int64, workdir string) childTake {
	return childTake{Kind: "canonical", DocID: docID, N: n, ParentBytes: canonicalParentBytes(request), TmpBytes: canonicalTmpBytes(n),
		Workdir: workdir, Durable: true}
}

// indexSize is the index take's n and parent bytes for a source of b64
// bytes (0: a text index) with chunk and task bytes.
func indexSize(b64, chunks, task int64) (n, parent int64) {
	return b64 + maxResult, b64 + chunks + task
}

func indexTake(docID string, request visioncanonical.IndexRequest) childTake {
	var b64, chunks int64
	if request.Source != nil {
		b64 = int64(len(request.Source.BytesB64))
	}
	for _, chunk := range request.Chunks {
		chunks += int64(len(chunk))
	}
	n, parent := indexSize(b64, chunks, int64(len(request.Task)))
	return childTake{Kind: "index", DocID: docID, N: n, ParentBytes: parent, Durable: b64 > 0}
}

func requestTake(kind, id string, request any) childTake {
	size := marshalledLen(request)
	return childTake{Kind: kind, DocID: id, N: size, ParentBytes: size, Durable: true}
}
