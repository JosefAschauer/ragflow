// Package forkquery is the delegation-bound read gateway of the fork's query
// worker (Gate Q1, vision_sidecar/QUERY.md). Go registers one delegation per
// retrieval request; the worker's every store read arrives here carrying the
// delegation's token, and the gateway admits only the request shapes the fork's
// retrieval core was recorded sending (q1a/inventory.md S1-S25 and the scroll
// continuation of q1a/continuation.md), scoped to the delegation's datasets and
// documents, the document-metadata reads of the fork's answer path (S26-S28
// on ragflow_doc_meta_<tenant>, w2c_audit.md), scoped to the datasets only,
// and the answer path's section reads (S29/S30, s3c_design.md), scoped like
// the retrieval reads. A refused request is answered HTTP 403 with
// X-Lab-Refusal and kept in the delegation's refusal ledger, so Go fails the
// response even when the worker answered code 0.
package forkquery

import (
	"context"
	"crypto/rand"
	"encoding/base64"
	"errors"
	"fmt"
	"regexp"
	"sort"
	"sync"
	"time"

	"ragflow/internal/dao"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"

	"gorm.io/gorm"
)

// Dataset is one delegated dataset and the tenant that owns it.
type Dataset struct {
	ID       string
	TenantID string
	// VisionGeneration is the dataset row's vision_generation as the route
	// read it for this request: the frame row carries the same value, so the
	// worker names the collection the registry admits (P-RC267 D3).
	VisionGeneration int32
}

// Delegation is the scope of one retrieval request, built by Go after it
// authorized the request.
type Delegation struct {
	// UserID is the requesting user; Recheck re-evaluates dataset access for it.
	UserID string
	// TenantIDs are the datasets' owner tenants, distinct (the worker's
	// tenant_ids). The retrieval route orders them by first appearance over the
	// datasets in id order, the fork's order; the registry checks membership only.
	TenantIDs []string
	// Datasets are the request's datasets in request order.
	Datasets []Dataset
	// Vision is true when the request runs the fork's vision branch. It admits
	// every name the fork probes for the delegated tenants and datasets: for
	// each (tenant, dataset) pair the per-dataset collection at the dataset's
	// VisionGeneration (qdrant.VisionName; search.py _vision_collection_names),
	// and no other generation's, and the legacy ragflow_<tenant>_vision.
	Vision bool
	// VisualGraph is true when the vision branch may expand visual-graph
	// neighbours: a delegated dataset has visual_graph_enabled truthy (the
	// fork's master gate, search.py _expand_visual_neighbors). It admits the
	// relation scroll (S24); it needs Vision. The by-id vision read (S25)
	// needs only Vision: the answer path's group hydration sends it too.
	VisualGraph bool
	// Documents are the allowed document ids, or nil when the request is not
	// restricted to documents. A non-nil list is non-empty.
	Documents []string
	// Deadline ends the delegation: later requests are refused.
	Deadline time.Time
}

// Recheck failures. Their texts carry no ids.
var (
	ErrUnknownDelegation = errors.New("forkquery: unknown delegation")
	ErrDelegationExpired = errors.New("forkquery: delegation expired")
	ErrAccessRevoked     = errors.New("forkquery: dataset access revoked")
	ErrDocumentGone      = errors.New("forkquery: delegated document no longer exists")
)

// idPattern admits the ids Go generates (hex uuids) and the lab's named
// tenants; no "_" keeps ragflow_<tenant>_<kb>_vision unambiguous.
var idPattern = regexp.MustCompile(`^[A-Za-z0-9-]{1,64}$`)

// ledgerRetention keeps an expired delegation's ledger readable until Release.
// Register drops delegations whose deadline passed longer ago than this.
const ledgerRetention = time.Hour

// maxLedger bounds the refusal ledger of one delegation.
const maxLedger = 256

// maxChains bounds the scroll chains of one delegation that have a page in
// flight or wait for a continuation. The fork's worker continues at most one
// chain per scroll site at a time (q1a/continuation.md); a first page that
// would open one more is refused as RefusalContinuation.
const maxChains = 64

type collectionKind int

const (
	textCollection collectionKind = iota + 1
	visionCollection
	// docMetaCollection is a tenant's ragflow_doc_meta_<tenant>: one point per
	// document holding its metadata fields and outline (payload id, kb_id),
	// read by the fork's DocMetadataService.
	docMetaCollection
)

// delegation is a registered Delegation with its derived scope and the
// gateway's per-token state.
type delegation struct {
	Delegation
	kbs         map[string]struct{}
	docs        map[string]struct{} // nil when unrestricted
	collections map[string]collectionKind

	mu       sync.Mutex
	refusals []string
	// admitted counts the requests the gateway admitted to the backend per
	// shape name (<kind>_<action>), and object_missing the object reads
	// answered 404 without one; read by the chat turn's log (W2d C5).
	admitted map[string]int
	// chains maps a scroll chain (chainKey: the SHA-256 of the collection and
	// the first request's canonical body) to its run: a generation and the
	// next_page_offset values this gateway returned on that run and no
	// continuation has used yet. A chain is kept while a page of it is in
	// flight or an offset is pending; at most maxChains are kept.
	chains map[string]*chainRun
	// chainGen numbers the runs of every chain of the delegation.
	chainGen uint64
}

// chainRun is the current run of one scroll chain.
type chainRun struct {
	gen     uint64
	offsets map[string]struct{}
}

// Registry holds the live delegations. It is safe for concurrent use; a
// delegation's Deadline is read and written under mu only (Extend moves it).
type Registry struct {
	db  *gorm.DB
	now func() time.Time

	mu      sync.Mutex
	entries map[string]*delegation
}

// NewRegistry builds a registry reading MySQL through db (document existence,
// the fork object inventory and the release recheck).
func NewRegistry(db *gorm.DB) *Registry {
	return &Registry{db: db, now: time.Now, entries: map[string]*delegation{}}
}

// Register validates d and returns a fresh token for it.
func (r *Registry) Register(d Delegation) (string, error) {
	entry, err := r.build(d)
	if err != nil {
		return "", err
	}
	raw := make([]byte, 32)
	if _, err := rand.Read(raw); err != nil {
		return "", fmt.Errorf("forkquery: token: %w", err)
	}
	token := base64.RawURLEncoding.EncodeToString(raw)
	r.mu.Lock()
	defer r.mu.Unlock()
	now := r.now()
	for key, old := range r.entries {
		if now.Sub(old.Deadline) > ledgerRetention {
			delete(r.entries, key)
		}
	}
	r.entries[token] = entry
	return token, nil
}

func (r *Registry) build(d Delegation) (*delegation, error) {
	if d.UserID == "" {
		return nil, errors.New("forkquery: delegation without user")
	}
	if !d.Deadline.After(r.now()) {
		return nil, errors.New("forkquery: delegation deadline already passed")
	}
	if len(d.Datasets) == 0 || len(d.TenantIDs) == 0 {
		return nil, errors.New("forkquery: delegation without datasets")
	}
	if d.VisualGraph && !d.Vision {
		return nil, errors.New("forkquery: visual graph without the vision branch")
	}
	tenants := map[string]struct{}{}
	for _, tenant := range d.TenantIDs {
		if _, dup := tenants[tenant]; dup || !idPattern.MatchString(tenant) {
			return nil, errors.New("forkquery: tenant ids must be valid and distinct")
		}
		tenants[tenant] = struct{}{}
	}
	e := &delegation{Delegation: d, kbs: map[string]struct{}{}, collections: map[string]collectionKind{},
		chains: map[string]*chainRun{}}
	owners := map[string]struct{}{}
	for _, ds := range d.Datasets {
		if !idPattern.MatchString(ds.ID) {
			return nil, errors.New("forkquery: invalid dataset id")
		}
		if _, ok := tenants[ds.TenantID]; !ok {
			return nil, errors.New("forkquery: dataset tenant outside the delegation's tenants")
		}
		if _, dup := e.kbs[ds.ID]; dup {
			return nil, errors.New("forkquery: duplicate dataset")
		}
		e.kbs[ds.ID] = struct{}{}
		owners[ds.TenantID] = struct{}{}
	}
	if len(owners) != len(tenants) {
		return nil, errors.New("forkquery: tenant ids must be exactly the datasets' tenants")
	}
	if d.Documents != nil {
		if len(d.Documents) == 0 {
			return nil, errors.New("forkquery: document restriction must be nil or non-empty")
		}
		e.docs = map[string]struct{}{}
		for _, doc := range d.Documents {
			if !idPattern.MatchString(doc) {
				return nil, errors.New("forkquery: invalid document id")
			}
			e.docs[doc] = struct{}{}
		}
	}
	// Named lab ids can make two derived names coincide (tenant "doc" with
	// dataset "meta" against tenant "vision"): such a delegation would admit one
	// kind's shapes on the other's collection, so it is refused.
	add := func(name string, kind collectionKind) error {
		if _, dup := e.collections[name]; dup {
			return errors.New("forkquery: derived collection names collide")
		}
		e.collections[name] = kind
		return nil
	}
	for _, tenant := range d.TenantIDs {
		if err := add("ragflow_"+tenant, textCollection); err != nil {
			return nil, err
		}
		if err := add("ragflow_doc_meta_"+tenant, docMetaCollection); err != nil {
			return nil, err
		}
		if !d.Vision {
			continue
		}
		if err := add(qdrant.LegacyVisionName(tenant), visionCollection); err != nil {
			return nil, err
		}
		for _, ds := range d.Datasets {
			name, err := qdrant.VisionName(tenant, ds.ID, int64(ds.VisionGeneration))
			if err != nil {
				return nil, err
			}
			if err := add(name, visionCollection); err != nil {
				return nil, err
			}
		}
	}
	// Copies: the caller's slices must not change the registered scope.
	e.TenantIDs = append([]string(nil), d.TenantIDs...)
	e.Datasets = append([]Dataset(nil), d.Datasets...)
	if d.Documents != nil {
		e.Documents = append([]string(nil), d.Documents...)
	}
	return e, nil
}

// lookup returns the token's delegation, or the refusal code. An expired
// delegation records the refusal in its own ledger.
func (r *Registry) lookup(token string) (*delegation, string) {
	r.mu.Lock()
	e, ok := r.entries[token]
	now := r.now()
	var deadline time.Time
	if ok {
		deadline = e.Deadline
	}
	r.mu.Unlock()
	if !ok {
		return nil, RefusalTokenUnknown
	}
	if !now.Before(deadline) {
		e.record(RefusalTokenExpired)
		return nil, RefusalTokenExpired
	}
	return e, ""
}

func (e *delegation) record(code string) {
	e.mu.Lock()
	defer e.mu.Unlock()
	if len(e.refusals) < maxLedger {
		e.refusals = append(e.refusals, code)
	}
}

func (e *delegation) admit(name string) {
	e.mu.Lock()
	defer e.mu.Unlock()
	if e.admitted == nil {
		e.admitted = map[string]int{}
	}
	e.admitted[name]++
}

// Admitted returns the counts of the requests the gateway admitted under
// token by shape name, plus chains_pending, the scroll chains still kept
// (w2d_design.md R-8); an empty map for an unknown or untouched token.
func (r *Registry) Admitted(token string) map[string]int {
	out := map[string]int{}
	r.mu.Lock()
	e, ok := r.entries[token]
	r.mu.Unlock()
	if !ok {
		return out
	}
	e.mu.Lock()
	defer e.mu.Unlock()
	for name, n := range e.admitted {
		out[name] = n
	}
	if len(e.chains) > 0 {
		out["chains_pending"] = len(e.chains)
	}
	return out
}

// Refused returns the refusal codes recorded for token, in order; nil for an
// unknown token or a delegation without refusals.
func (r *Registry) Refused(token string) []string {
	r.mu.Lock()
	e, ok := r.entries[token]
	r.mu.Unlock()
	if !ok {
		return nil
	}
	e.mu.Lock()
	defer e.mu.Unlock()
	if len(e.refusals) == 0 {
		return nil
	}
	return append([]string(nil), e.refusals...)
}

// Extend moves the delegation's deadline to deadline (a fork chat turn's
// sliding silence bound, inv-199a); every reader sees the new value. An
// unknown or released token is a no-op.
func (r *Registry) Extend(token string, deadline time.Time) {
	r.mu.Lock()
	defer r.mu.Unlock()
	if e, ok := r.entries[token]; ok {
		e.Deadline = deadline
	}
}

// remaining is the time left before the delegation's deadline on the
// registry's clock.
func (r *Registry) remaining(e *delegation) time.Duration {
	r.mu.Lock()
	defer r.mu.Unlock()
	return e.Deadline.Sub(r.now())
}

// Release forgets the delegation; its token is refused from now on.
func (r *Registry) Release(token string) {
	r.mu.Lock()
	defer r.mu.Unlock()
	delete(r.entries, token)
}

// Recheck re-evaluates the delegation's authorization before Go releases the
// response (plan v2.1 R8): the deadline, KnowledgebaseDAO.AccessibleE for every
// dataset and the delegation's user, and that every delegated document still
// exists in a delegated dataset. A database error is returned wrapped, never
// as a denial.
func (r *Registry) Recheck(ctx context.Context, token string) error {
	r.mu.Lock()
	e, ok := r.entries[token]
	now := r.now()
	var deadline time.Time
	if ok {
		deadline = e.Deadline
	}
	r.mu.Unlock()
	if !ok {
		return ErrUnknownDelegation
	}
	if !now.Before(deadline) {
		return ErrDelegationExpired
	}
	kbDAO := dao.NewKnowledgebaseDAO()
	for _, ds := range e.Datasets {
		ok, err := kbDAO.AccessibleE(ctx, r.db, ds.ID, e.UserID)
		if err != nil {
			return fmt.Errorf("forkquery: access recheck: %w", err)
		}
		if !ok {
			return ErrAccessRevoked
		}
	}
	if e.Documents == nil {
		return nil
	}
	kbIDs := make([]string, 0, len(e.kbs))
	for kb := range e.kbs {
		kbIDs = append(kbIDs, kb)
	}
	sort.Strings(kbIDs)
	var found []string
	if err := r.db.WithContext(ctx).Model(&entity.Document{}).Where("id IN ? AND kb_id IN ?", e.Documents, kbIDs).
		Pluck("id", &found).Error; err != nil {
		return fmt.Errorf("forkquery: document recheck: %w", err)
	}
	present := make(map[string]struct{}, len(found))
	for _, id := range found {
		present[id] = struct{}{}
	}
	for doc := range e.docs {
		if _, ok := present[doc]; !ok {
			return ErrDocumentGone
		}
	}
	return nil
}
