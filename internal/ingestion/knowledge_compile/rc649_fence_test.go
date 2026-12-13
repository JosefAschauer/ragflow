package knowledge_compile

import (
	"context"
	"errors"
	"reflect"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	kccommon "ragflow/internal/ingestion/component/knowledge_compiler/common"
	"ragflow/internal/service/nav"
)

// U4 (RC-649 U-fence, RC-652; rc649_fix_design_20261211.md §2.4): both
// commitWikiContributions calls in processBatch run under the claim-fenced
// write lock. Worker 1 is held after the last fenced write before the commit
// (its lock already released, the commit not started); worker 2 takes the
// dataset over meanwhile. A worker whose claim is gone must then write no
// contribution.
//
// The :874 retraction-only exit is reached only when d1's stored contribution
// is absent or page-less: a stored page of a deleted document is an affected
// key, which sends the batch on to the merge path and the :1287 commit.

const (
	fenceDoc    = "d1"
	fenceTenant = "tenant"
	fenceV1     = "version one body"
	fenceV2     = "version two body"
	fenceWait   = 20 * time.Second
)

// commitHold blocks the first WithDatasetLock that returns after arm(), once
// per test, outside the inner lock. Only the first arming worker is held.
type commitHold struct {
	mu      sync.Mutex
	armed   bool
	fired   bool
	held    chan struct{}
	release chan struct{}
	opened  sync.Once
}

func newCommitHold(t *testing.T) *commitHold {
	h := &commitHold{held: make(chan struct{}), release: make(chan struct{})}
	t.Cleanup(h.open)
	return h
}

func (h *commitHold) arm() {
	h.mu.Lock()
	defer h.mu.Unlock()
	if !h.fired {
		h.armed = true
	}
}

// after runs once the inner lock has been released.
func (h *commitHold) after() {
	h.mu.Lock()
	if !h.armed || h.fired {
		h.mu.Unlock()
		return
	}
	h.fired = true
	h.mu.Unlock()
	close(h.held)
	<-h.release
}

func (h *commitHold) open() { h.opened.Do(func() { close(h.release) }) }

// waitHeld fails the test unless worker 1 reached the hold.
func (h *commitHold) waitHeld(t *testing.T, done <-chan error) {
	t.Helper()
	select {
	case <-h.held:
	case err := <-done:
		t.Fatalf("fixture: worker 1 returned (%v) without reaching the hold", err)
	case <-time.After(fenceWait):
		t.Fatal("fixture: worker 1 never reached the hold")
	}
}

// fenceFakeScheduler embeds the concrete fake (through exitScheduler, for
// expireLease and row) so every optional method the consumer asserts stays
// visible.
type fenceFakeScheduler struct {
	*exitScheduler
	hold *commitHold
}

func newFenceFakeScheduler(hold *commitHold) *fenceFakeScheduler {
	return &fenceFakeScheduler{exitScheduler: &exitScheduler{FakeScheduler: NewFakeScheduler()}, hold: hold}
}

func (s *fenceFakeScheduler) WithDatasetLock(ctx context.Context, datasetID string, fn func(claimToken string) error) error {
	err := s.exitScheduler.WithDatasetLock(ctx, datasetID, fn)
	if s.hold != nil {
		s.hold.after()
	}
	return err
}

func (s *fenceFakeScheduler) inflight(kb string) int {
	s.FakeScheduler.mu.Lock()
	defer s.FakeScheduler.mu.Unlock()
	return len(s.rows[kb].inflight)
}

// fenceReader serves d1's wiki page and the two optional Wiki loaders; it
// reports no merged page, so a missing contribution stays page-less.
type fenceReader struct {
	*fakeReader
	pages []kccommon.Product
}

func (r *fenceReader) LoadDocumentWikiPagesBySlugs(context.Context, string, string, []string) ([]kccommon.Product, error) {
	return r.pages, nil
}

func (r *fenceReader) LoadMergedWikiPages(context.Context, string, string) ([]kccommon.Product, error) {
	return nil, nil
}

// fenceWriter adds scoped page deletion and a hook after ProjectWikiGraph.
type fenceWriter struct {
	*fakeWriter
	onGraph func()
}

func (w *fenceWriter) ProjectWikiGraph(ctx context.Context, tenant, kb string) error {
	if err := w.fakeWriter.ProjectWikiGraph(ctx, tenant, kb); err != nil {
		return err
	}
	if w.onGraph != nil {
		w.onGraph()
	}
	return nil
}

func (w *fenceWriter) DeleteMergedWikiPages(context.Context, string, string, []string) error {
	return nil
}

// fenceNav is the process-global nav double, with a hook after RemoveDoc.
type fenceNav struct {
	recordingNavService
	mu       sync.Mutex
	onRemove func()
}

func (n *fenceNav) UpsertDoc(ctx context.Context, input nav.UpsertDocInput) error {
	n.mu.Lock()
	defer n.mu.Unlock()
	return n.recordingNavService.UpsertDoc(ctx, input)
}

func (n *fenceNav) RemoveDoc(ctx context.Context, tenant, kb, docID string) error {
	n.mu.Lock()
	err := n.recordingNavService.RemoveDoc(ctx, tenant, kb, docID)
	n.mu.Unlock()
	if err == nil && n.onRemove != nil {
		n.onRemove()
	}
	return err
}

func setFenceNav(t *testing.T, onRemove func()) {
	t.Helper()
	previous := nav.GetNavService()
	nav.SetNavService(&fenceNav{onRemove: onRemove})
	t.Cleanup(func() { nav.SetNavService(previous) })
}

// recordingStore records every Put and Delete on the in-memory store;
// onPut and onDelete, when set, run before the write is applied.
type recordingStore struct {
	inner    *memoryWikiContributionStore
	mu       sync.Mutex
	ops      []string
	onPut    func()
	onDelete func()
}

func newRecordingStore() *recordingStore {
	return &recordingStore{inner: &memoryWikiContributionStore{items: map[string]wikiDocumentContribution{}}}
}

func (s *recordingStore) Get(ctx context.Context, tenantID, datasetID, documentID string) (wikiDocumentContribution, bool, error) {
	return s.inner.Get(ctx, tenantID, datasetID, documentID)
}

func (s *recordingStore) GetMany(ctx context.Context, tenantID, datasetID string, documentIDs []string) (map[string]wikiDocumentContribution, error) {
	return s.inner.GetMany(ctx, tenantID, datasetID, documentIDs)
}

func (s *recordingStore) Put(ctx context.Context, tenantID, datasetID string, contribution wikiDocumentContribution) error {
	s.mu.Lock()
	s.ops = append(s.ops, "put "+contribution.DocumentID)
	s.mu.Unlock()
	if s.onPut != nil {
		s.onPut()
	}
	return s.inner.Put(ctx, tenantID, datasetID, contribution)
}

func (s *recordingStore) Delete(ctx context.Context, tenantID, datasetID, documentID string) error {
	s.mu.Lock()
	s.ops = append(s.ops, "delete "+documentID)
	s.mu.Unlock()
	if s.onDelete != nil {
		s.onDelete()
	}
	return s.inner.Delete(ctx, tenantID, datasetID, documentID)
}

func (s *recordingStore) ClearDataset(ctx context.Context, tenantID, datasetID string) error {
	return s.inner.ClearDataset(ctx, tenantID, datasetID)
}

func (s *recordingStore) recorded() []string {
	s.mu.Lock()
	defer s.mu.Unlock()
	return append([]string(nil), s.ops...)
}

// seed stores a contribution without recording it.
func (s *recordingStore) seed(kb string, contribution wikiDocumentContribution) {
	s.inner.mu.Lock()
	defer s.inner.mu.Unlock()
	s.inner.items[kb+"\x00"+contribution.DocumentID] = contribution
}

func (s *recordingStore) snapshot() map[string]wikiDocumentContribution {
	s.inner.mu.Lock()
	defer s.inner.mu.Unlock()
	out := make(map[string]wikiDocumentContribution, len(s.inner.items))
	for k, v := range s.inner.items {
		out[k] = v
	}
	return out
}

func (s *recordingStore) stored(t *testing.T, kb string) (wikiDocumentContribution, bool) {
	t.Helper()
	got, ok, err := s.inner.Get(t.Context(), fenceTenant, kb, fenceDoc)
	if err != nil {
		t.Fatal(err)
	}
	return got, ok
}

// fenceProduct is d1's single wiki page with the given body.
func fenceProduct(content string) kccommon.Product {
	p := wikiContributionTestProduct("alpha", content, "c1")
	p.DocID = fenceDoc
	p.Meta["source_doc_ids"] = []string{fenceDoc}
	return p
}

// fenceContribution is the contribution a completion of d1 with content stores.
func fenceContribution(content string) wikiDocumentContribution {
	return buildWikiDocumentContribution(fenceDoc, []kccommon.Product{fenceProduct(content)})
}

type fenceWorker struct {
	consumer  *Consumer
	writer    *fenceWriter
	factories *atomic.Int32
}

// newFenceWorker builds one worker's consumer. content is what its reader
// returns for d1 ("" for none); onGraph runs after its ProjectWikiGraph.
func newFenceWorker(sched Claimer, store wikiContributionStore, content string, onGraph func()) *fenceWorker {
	var products []kccommon.Product
	if content != "" {
		products = []kccommon.Product{fenceProduct(content)}
	}
	w := &fenceWorker{writer: &fenceWriter{fakeWriter: &fakeWriter{}, onGraph: onGraph}, factories: &atomic.Int32{}}
	w.consumer = NewConsumer(sched,
		WithReader(&fenceReader{fakeReader: &fakeReader{products: products}, pages: products}),
		WithWriter(w.writer),
		WithDeduperFactory(func(context.Context, string) (Deduper, error) {
			w.factories.Add(1)
			return NewNoopDeduper(), nil
		}),
		withWikiContributionStore(store),
		WithHeartbeat(time.Hour),
	)
	return w
}

// start runs processBatch for cr in a goroutine.
func (w *fenceWorker) start(t *testing.T, kb string, cr ClaimResult) <-chan error {
	done := make(chan error, 1)
	ctx := t.Context()
	go func() { done <- w.consumer.processBatch(ctx, cr.TenantID, kb, cr.Token, cr.Entries, nil) }()
	return done
}

func waitWorker(t *testing.T, done <-chan error) error {
	t.Helper()
	select {
	case err := <-done:
		return err
	case <-time.After(fenceWait):
		t.Fatal("worker 1 did not return after the release")
		return nil
	}
}

func fencePublish(t *testing.T, p interface {
	Publish(context.Context, string, string, string, string, []string, []string) error
}, kb string, ev EventType) {
	t.Helper()
	if err := p.Publish(t.Context(), fenceTenant, kb, fenceDoc, string(ev), []string{"wiki"}, []string{kccommon.TaskTypeWiki}); err != nil {
		t.Fatal(err)
	}
}

func fenceClaim(t *testing.T, c Claimer, kb string, wantEntries int) ClaimResult {
	t.Helper()
	cr, ok, err := c.Claim(t.Context(), kb)
	if err != nil || !ok || len(cr.Entries) != wantEntries {
		t.Fatalf("fixture: Claim(%s) = %v ok %v err %v; want %d entries", kb, pairs(cr.Entries), ok, err, wantEntries)
	}
	return cr
}

// K1: worker 1 (content v1) is held after its graph projection; worker 2
// claims the folded batch and commits v2. Released, worker 1 is superseded and
// the store keeps worker 2's contribution.
func TestRC649K1CommitAfterTakeoverIsFenced(t *testing.T) {
	setFenceNav(t, nil)
	hold := newCommitHold(t)
	sched := newFenceFakeScheduler(hold)
	store := newRecordingStore()
	const kb = "kb-k1"
	fencePublish(t, sched, kb, EventTypeCompleted)
	cr1 := fenceClaim(t, sched, kb, 1)
	done := newFenceWorker(sched, store, fenceV1, hold.arm).start(t, kb, cr1)
	hold.waitHeld(t, done)

	sched.expireLease(kb)
	fencePublish(t, sched, kb, EventTypeCompleted)
	cr2 := fenceClaim(t, sched, kb, 2)
	if err := newFenceWorker(sched, store, fenceV2, nil).consumer.processBatch(t.Context(), cr2.TenantID, kb, cr2.Token, cr2.Entries, nil); err != nil {
		t.Fatalf("worker 2: %v", err)
	}
	snapshot := store.snapshot()
	if got, ok := store.stored(t, kb); !ok || len(got.Pages) != 1 || !reflect.DeepEqual(got, fenceContribution(fenceV2)) {
		t.Fatalf("fixture: after worker 2 the store holds %+v (ok %v), want d1's v2 contribution", got, ok)
	}

	hold.open()
	err := waitWorker(t, done)
	if !errors.Is(err, errClaimSuperseded) {
		t.Errorf("worker 1 returned %v, want errClaimSuperseded", err)
	}
	if after := store.snapshot(); !reflect.DeepEqual(after, snapshot) {
		t.Errorf("worker 1 changed the store after the takeover: %+v, want %+v", after, snapshot)
	}
}

// K2: a delete-only batch over a page-less stored contribution takes the :874
// exit. Worker 1 is held after its navigation removal; worker 2 claims the
// folded batch (a completion of d1) and stores v2. Released, worker 1 is
// superseded and deletes nothing.
func TestRC649K2DeleteOnlyCommitAfterTakeoverIsFenced(t *testing.T) {
	hold := newCommitHold(t)
	setFenceNav(t, hold.arm)
	sched := newFenceFakeScheduler(hold)
	store := newRecordingStore()
	const kb = "kb-k2"
	store.seed(kb, wikiDocumentContribution{DocumentID: fenceDoc})
	fencePublish(t, sched, kb, EventTypeDeleted)
	cr1 := fenceClaim(t, sched, kb, 1)
	w1 := newFenceWorker(sched, store, "", nil)
	done := w1.start(t, kb, cr1)
	hold.waitHeld(t, done)

	sched.expireLease(kb)
	fencePublish(t, sched, kb, EventTypeCompleted)
	cr2 := fenceClaim(t, sched, kb, 2)
	if err := newFenceWorker(sched, store, fenceV2, nil).consumer.processBatch(t.Context(), cr2.TenantID, kb, cr2.Token, cr2.Entries, nil); err != nil {
		t.Fatalf("worker 2: %v", err)
	}
	if got, ok := store.stored(t, kb); !ok || !reflect.DeepEqual(got, fenceContribution(fenceV2)) {
		t.Fatalf("fixture: after worker 2 the store holds %+v (ok %v), want d1's v2 contribution", got, ok)
	}

	hold.open()
	err := waitWorker(t, done)
	if !errors.Is(err, errClaimSuperseded) {
		t.Errorf("worker 1 returned %v, want errClaimSuperseded", err)
	}
	if got, ok := store.stored(t, kb); !ok || !reflect.DeepEqual(got, fenceContribution(fenceV2)) {
		t.Errorf("after worker 1 the store holds %+v (ok %v), want d1's v2 contribution", got, ok)
	}
	if n := w1.factories.Load(); n != 0 {
		t.Errorf("worker 1 called its deduper factory %d times, want 0 (the :874 exit)", n)
	}
}

// K3: without a takeover both commits write and the batch is acked.
func TestRC649K3CommitsWithoutTakeover(t *testing.T) {
	setFenceNav(t, nil)
	acked := func(t *testing.T, sched *fenceFakeScheduler, kb string) {
		t.Helper()
		state, _, msg, _ := sched.row(t, kb)
		if state != DatasetStateCompleted || sched.inflight(kb) != 0 {
			t.Errorf("state %q (error %q), inflight %d; want completed and empty", state, msg, sched.inflight(kb))
		}
	}
	t.Run("completion commits at the merge path", func(t *testing.T) {
		sched := newFenceFakeScheduler(nil)
		store := newRecordingStore()
		const kb = "kb-k3a"
		fencePublish(t, sched, kb, EventTypeCompleted)
		w := newFenceWorker(sched, store, fenceV1, nil)
		w.consumer.processClaim(t.Context(), fenceClaim(t, sched, kb, 1))
		if got, ok := store.stored(t, kb); !ok || !reflect.DeepEqual(got, fenceContribution(fenceV1)) {
			t.Errorf("store holds %+v (ok %v), want d1's v1 contribution", got, ok)
		}
		if w.writer.projectWikiGraphCalls != 1 {
			t.Errorf("ProjectWikiGraph calls %d, want 1 (the merge path)", w.writer.projectWikiGraphCalls)
		}
		acked(t, sched, kb)
	})
	t.Run("delete-only commits at the retraction exit", func(t *testing.T) {
		sched := newFenceFakeScheduler(nil)
		store := newRecordingStore()
		const kb = "kb-k3b"
		store.seed(kb, wikiDocumentContribution{DocumentID: fenceDoc})
		fencePublish(t, sched, kb, EventTypeDeleted)
		w := newFenceWorker(sched, store, "", nil)
		w.consumer.processClaim(t.Context(), fenceClaim(t, sched, kb, 1))
		if got, ok := store.stored(t, kb); ok {
			t.Errorf("store still holds %+v, want d1 removed", got)
		}
		if n := w.factories.Load(); n != 0 {
			t.Errorf("deduper factory calls %d, want 0 (the :874 exit)", n)
		}
		acked(t, sched, kb)
	})
}

// K4: worker 1 holds the third claim (attempts at the cap). While it is held
// the lease expires and the next Claim goes terminal, clearing the token.
// Released, worker 1 is superseded and stores nothing.
func TestRC649K4TerminalMidBatchFencesCommit(t *testing.T) {
	setFenceNav(t, nil)
	hold := newCommitHold(t)
	sched := newFenceFakeScheduler(hold)
	store := newRecordingStore()
	const kb = "kb-k4"
	fencePublish(t, sched, kb, EventTypeCompleted)
	for i := 1; i < maxClaimAttempts; i++ {
		fenceClaim(t, sched, kb, 1)
		sched.expireLease(kb)
	}
	cr1 := fenceClaim(t, sched, kb, 1)
	if _, attempts, _, _ := sched.row(t, kb); attempts != maxClaimAttempts {
		t.Fatalf("fixture: attempts %d, want %d", attempts, maxClaimAttempts)
	}
	done := newFenceWorker(sched, store, fenceV1, hold.arm).start(t, kb, cr1)
	hold.waitHeld(t, done)

	sched.expireLease(kb)
	if cr, ok, err := sched.Claim(t.Context(), kb); err != nil || ok {
		t.Fatalf("fixture: Claim at the cap = %v ok %v err %v, want not acquired", pairs(cr.Entries), ok, err)
	}
	if state, _, _, _ := sched.row(t, kb); state != DatasetStateFailed {
		t.Fatalf("fixture: state %q after the cap, want failed", state)
	}

	hold.open()
	err := waitWorker(t, done)
	if !errors.Is(err, errClaimSuperseded) {
		t.Errorf("worker 1 returned %v, want errClaimSuperseded", err)
	}
	if got, ok := store.stored(t, kb); ok {
		t.Errorf("worker 1 stored %+v after the terminal transition, want nothing", got)
	}
	if ops := store.recorded(); len(ops) != 0 {
		t.Errorf("store writes %v, want none", ops)
	}
}
