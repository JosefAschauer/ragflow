package document

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"sync"
	"testing"
	"time"

	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/visioncanonical"
)

// The fixture of the plan-before-purge pins (rebase invariant L32): fork-profile
// documents with a completed parse (counters, a COMPLETED ingestion task, a
// ledger row, an inventory row, a source object), exclusive run leases, a
// recording purger, a recording admission worker and task publisher, all
// logging into one order.

type reparseLog struct {
	mu     sync.Mutex
	events []string
}

func (l *reparseLog) add(event string) {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.events = append(l.events, event)
}

func (l *reparseLog) String() string {
	l.mu.Lock()
	defer l.mu.Unlock()
	return strings.Join(l.events, ", ")
}

// reparseLocks are run-lease locks that exclude each other per document, as
// Kvrocks does, logging every acquisition and release.
type reparseLocks struct {
	log      *reparseLog
	mu       sync.Mutex
	held     map[string]string
	n        int
	acquired int
}

type reparseLock struct {
	locks      *reparseLocks
	doc, owner string
}

func (l reparseLock) AcquireWithin(context.Context) (bool, error) {
	l.locks.mu.Lock()
	defer l.locks.mu.Unlock()
	if _, busy := l.locks.held[l.doc]; busy {
		return false, nil
	}
	l.locks.held[l.doc] = l.owner
	l.locks.acquired++
	l.locks.log.add("lease " + l.doc)
	return true, nil
}

func (l reparseLock) Renew(context.Context) bool { return true }

func (l reparseLock) Release(context.Context) bool {
	l.locks.mu.Lock()
	defer l.locks.mu.Unlock()
	if l.locks.held[l.doc] == l.owner {
		delete(l.locks.held, l.doc)
		l.locks.log.add("release " + l.doc)
	}
	return true
}

func (l *reparseLocks) isHeld(doc string) bool {
	l.mu.Lock()
	defer l.mu.Unlock()
	_, held := l.held[doc]
	return held
}

func (l *reparseLocks) heldCount() int {
	l.mu.Lock()
	defer l.mu.Unlock()
	return len(l.held)
}

type reparsePurger struct {
	log     *reparseLog
	docs    []string
	ctxErrs []error
	// onPurge, when set, runs as each purge starts.
	onPurge func(docID string)
}

func (p *reparsePurger) PurgeDocument(ctx context.Context, _, _, docID string) error {
	p.docs = append(p.docs, docID)
	p.ctxErrs = append(p.ctxErrs, ctx.Err())
	if p.onPurge != nil {
		p.onPurge(docID)
	}
	p.log.add("purge " + docID)
	return nil
}

type reparseAdmitCall struct {
	docs     []string
	held     []bool
	deadline time.Time
	ctx      context.Context
	records  []map[string]any
	// raw are the records' doc frames as sent.
	raw []json.RawMessage
}

// reparseAdmitter is the admission worker: it admits every document unless
// refuse names stages for it or invalid answers a code for its records.
type reparseAdmitter struct {
	log     *reparseLog
	locks   *reparseLocks
	calls   []reparseAdmitCall
	refuse  map[string][]string
	invalid func(doc map[string]any) string
	err     error
	block   time.Duration
}

func (a *reparseAdmitter) Admit(ctx context.Context, req visioncanonical.AdmitRequest) (*visioncanonical.AdmitResult, error) {
	call := reparseAdmitCall{ctx: ctx}
	call.deadline, _ = ctx.Deadline()
	for _, d := range req.Documents {
		var record map[string]any
		if err := json.Unmarshal(d.Doc, &record); err != nil {
			return nil, err
		}
		call.docs = append(call.docs, d.Scope.DocID)
		call.held = append(call.held, a.locks.isHeld(d.Scope.DocID))
		call.records = append(call.records, record)
		call.raw = append(call.raw, d.Doc)
	}
	a.calls = append(a.calls, call)
	a.log.add("admit " + strings.Join(call.docs, "+"))
	if a.block > 0 {
		select {
		case <-time.After(a.block):
		case <-ctx.Done():
			return nil, ctx.Err()
		}
	}
	if a.err != nil {
		return nil, a.err
	}
	out := &visioncanonical.AdmitResult{RequestID: req.RequestID}
	for i, docID := range call.docs {
		v := visioncanonical.AdmitVerdict{DocID: docID, Refused: []string{}}
		if a.invalid != nil {
			if code := a.invalid(call.records[i]); code != "" {
				v.Invalid = &code
			}
		}
		if refused := a.refuse[docID]; refused != nil && v.Invalid == nil {
			v.Refused = refused
		}
		out.Verdicts = append(out.Verdicts, v)
	}
	return out, nil
}

func (a *reparseAdmitter) admitted() []string {
	var docs []string
	for _, call := range a.calls {
		docs = append(docs, call.docs...)
	}
	return docs
}

type reparseModels struct{ embeddingErr error }

func (reparseModels) VisionConfig(_ context.Context, _, ref string) (visioncanonical.VisionModelConfig, error) {
	return visioncanonical.VisionModelConfig{Ref: ref, ModelType: visioncanonical.VisionModelType}, nil
}

func (reparseModels) Image2TextConfig(context.Context, string, string) (visioncanonical.ChatModelConfig, error) {
	return visioncanonical.ChatModelConfig{}, errors.New("the reparse fixture has no VLM model")
}

func (reparseModels) ChatConfig(_ context.Context, _, ref string) (visioncanonical.ChatModelConfig, error) {
	return visioncanonical.ChatModelConfig{Ref: ref, ModelType: visioncanonical.ChatModelType}, nil
}

func (m reparseModels) EmbeddingConfig(context.Context, string, string) (visioncanonical.IndexModelConfig, error) {
	return visioncanonical.IndexModelConfig{LLMFactory: "HuggingFace", LLMName: "m", ModelType: "embedding"}, m.embeddingErr
}

// sizedStorage is fakeUploadStorage that reports object sizes
// (storage.ObjectSizer); sizes overrides a stored object's reported size.
type sizedStorage struct {
	*fakeUploadStorage
	sizes map[string]int64
}

func (s *sizedStorage) ObjectSize(_ context.Context, bucket, name string) (int64, bool, error) {
	if size, ok := s.sizes[s.key(bucket, name)]; ok {
		return size, true, nil
	}
	data, ok := s.objects[s.key(bucket, name)]
	return int64(len(data)), ok, nil
}

const reparseSource = "%PDF-1.7 fork source"

type reparseFixture struct {
	t         *testing.T
	db        *gorm.DB
	svc       *DocumentService
	log       *reparseLog
	locks     *reparseLocks
	purger    *reparsePurger
	admitter  *reparseAdmitter
	publisher *recordingTaskPublisher
	store     *sizedStorage
	adm       *forkrun.Admissions
}

func newReparseFixture(t *testing.T) *reparseFixture {
	t.Helper()
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	log := &reparseLog{}
	f := &reparseFixture{t: t, db: db, log: log, publisher: &recordingTaskPublisher{},
		locks:  &reparseLocks{log: log, held: map[string]string{}},
		purger: &reparsePurger{log: log},
		store:  &sizedStorage{fakeUploadStorage: newFakeUploadStorage(), sizes: map[string]int64{}}}
	f.admitter = &reparseAdmitter{log: log, locks: f.locks, refuse: map[string][]string{}}
	if err := db.Create(&entity.Tenant{ID: "tenant-1", LLMID: "chat@cloud@OpenAI", EmbdID: "embd-1", ParserIDs: "naive"}).Error; err != nil {
		t.Fatal(err)
	}
	// The fork convention: the owner's user id is the tenant id.
	ensureTestTenantOwner(t, "tenant-1", "tenant-1")
	f.svc = testDocumentService(t)
	f.svc.ingestionTaskSvc.SetTaskPublisher(f.publisher)
	f.adm = &forkrun.Admissions{Admitter: f.admitter, Store: forkrun.SQLStore{DB: db}, Objects: f.store,
		SourceAddress: f.svc.GetDocumentStorageAddress, Models: reparseModels{}, ChatMode: "stub", ChatStubURL: "http://stub:1"}
	previousLocks, previousPurgers, previousAdmitters, previousBudget := forkrun.RunLocks, forkrun.Purgers, forkrun.Admitters, forkrun.AdmitBudget
	forkrun.RunLocks = func(docID, _ string) (forkrun.Lock, error) {
		f.locks.mu.Lock()
		defer f.locks.mu.Unlock()
		f.locks.n++
		return reparseLock{locks: f.locks, doc: docID, owner: fmt.Sprint(f.locks.n)}, nil
	}
	forkrun.Purgers = func() (forkrun.Purger, error) { return f.purger, nil }
	forkrun.Admitters = func() (*forkrun.Admissions, error) { return f.adm, nil }
	t.Cleanup(func() {
		forkrun.RunLocks, forkrun.Purgers, forkrun.Admitters, forkrun.AdmitBudget = previousLocks, previousPurgers, previousAdmitters, previousBudget
	})
	return f
}

// forkDataset adds a dataset of tenant-1 with the fork profile.
func (f *reparseFixture) forkDataset(kbID string) {
	f.t.Helper()
	insertTestKB(f.t, kbID, "tenant-1", 0, 0, 0)
	if err := f.db.Create(&entity.ForkDatasetProfile{KbID: kbID, Profile: entity.ForkProfileV1,
		ParserConfig: entity.JSONMap{"layout_recognize": "DeepDOC"}}).Error; err != nil {
		f.t.Fatal(err)
	}
}

// document adds a parsed document to kbID: counters (also on the dataset), a
// COMPLETED ingestion task, a ledger row, an inventory row and its source.
func (f *reparseFixture) document(docID, kbID string) {
	f.t.Helper()
	name, location, status := docID+".pdf", docID+".pdf", "1"
	for _, row := range []any{
		&entity.Document{ID: docID, KbID: kbID, ParserID: "naive", ParserConfig: entity.JSONMap{"from": "row"}, TokenNum: 30, ChunkNum: 10,
			Suffix: ".pdf", Type: "pdf", Name: &name, Location: &location, Size: int64(len(reparseSource)), Status: &status, Progress: 1},
		&entity.Task{ID: "range-" + docID, DocID: docID},
		&entity.ForkObjectInventory{DocID: docID, Bucket: kbID, Key: "obj-" + docID, KbID: kbID, TaskID: "range-" + docID},
	} {
		if err := f.db.Create(row).Error; err != nil {
			f.t.Fatal(err)
		}
	}
	if err := f.db.Model(&entity.Knowledgebase{}).Where("id = ?", kbID).Updates(map[string]any{
		"doc_num": gorm.Expr("doc_num + 1"), "token_num": gorm.Expr("token_num + 30"), "chunk_num": gorm.Expr("chunk_num + 10")}).Error; err != nil {
		f.t.Fatal(err)
	}
	insertTestIngestionTaskWithStatus(f.t, "it-"+docID, "tenant-1", docID, kbID, common.COMPLETED)
	if err := f.store.Put(context.Background(), kbID, location, []byte(reparseSource)); err != nil {
		f.t.Fatal(err)
	}
}

// snapshot is every row the re-parse may change, in a stable order.
func (f *reparseFixture) snapshot() string {
	f.t.Helper()
	var docs []entity.Document
	var kbs []entity.Knowledgebase
	var tasks []entity.IngestionTask
	var ledger []entity.Task
	var inventory []entity.ForkObjectInventory
	for _, q := range []struct {
		dest  any
		order string
	}{{&docs, "id"}, {&kbs, "id"}, {&tasks, "id"}, {&ledger, "id"}, {&inventory, "doc_id, object_key"}} {
		if err := f.db.Order(q.order).Find(q.dest).Error; err != nil {
			f.t.Fatal(err)
		}
	}
	out, err := json.Marshal([]any{docs, kbs, tasks, ledger, inventory})
	if err != nil {
		f.t.Fatal(err)
	}
	return string(out)
}

// assertUntouched asserts that nothing of the re-parse happened: every row
// byte-equal, nothing purged, nothing enqueued, no lease left.
func (f *reparseFixture) assertUntouched(before string) {
	f.t.Helper()
	if after := f.snapshot(); after != before {
		f.t.Errorf("rows changed:\nbefore %s\nafter  %s", before, after)
	}
	if len(f.purger.docs) != 0 || len(f.publisher.messages) != 0 || f.locks.heldCount() != 0 {
		f.t.Errorf("purged %v, enqueued %d, leases left %v; want none", f.purger.docs, len(f.publisher.messages), f.locks.held)
	}
}

func (f *reparseFixture) ingest(docIDs ...string) (common.ErrorCode, error) {
	return f.svc.Ingest(f.t.Context(), "tenant-1", &IngestDocumentRequest{DocIDs: docIDs, Run: "1", Delete: true})
}

func (f *reparseFixture) startParse(ctx context.Context, docID string, opts StartParseOptions) error {
	f.t.Helper()
	doc, err := f.svc.documentDAO.GetByID(ctx, f.db, docID)
	if err != nil {
		f.t.Fatal(err)
	}
	kb, err := f.svc.kbDAO.GetByID(ctx, f.db, doc.KbID)
	if err != nil {
		f.t.Fatal(err)
	}
	return f.svc.StartParseDocuments(ctx, doc, kb, "tenant-1", opts)
}

// TestForkReparseRefusalLeavesTheDocumentUntouched pins L32 at E1: a refused
// re-parse with delete answers the refusal by document and stage and changes
// nothing.
func TestForkReparseRefusalLeavesTheDocumentUntouched(t *testing.T) {
	f := newReparseFixture(t)
	f.forkDataset("kb-1")
	f.document("doc-1", "kb-1")
	f.admitter.refuse["doc-1"] = []string{"visual_graph"}
	before := f.snapshot()
	code, err := f.ingest("doc-1")
	if code != common.CodeDataError || !errors.Is(err, forkrun.ErrNotAdmitted) ||
		err.Error() != "document doc-1: fork profile: stage not admitted: visual_graph" {
		t.Fatalf("Ingest = %v, %v; want CodeDataError naming doc-1 and visual_graph", code, err)
	}
	f.assertUntouched(before)
}

// TestStartParseRefusalUnderTheGuardPurgesNothing pins the clear's own slot: a
// re-parse without a token is admitted inside the clear, under the lease the
// clear just took, before the purge; a process without an admission refuses.
func TestStartParseRefusalUnderTheGuardPurgesNothing(t *testing.T) {
	f := newReparseFixture(t)
	f.forkDataset("kb-1")
	f.document("doc-1", "kb-1")
	f.admitter.refuse["doc-1"] = []string{"raptor"}
	before := f.snapshot()
	err := f.startParse(t.Context(), "doc-1", StartParseOptions{RerunWithDelete: true})
	if !errors.Is(err, forkrun.ErrNotAdmitted) || !strings.Contains(err.Error(), "document doc-1") {
		t.Fatalf("StartParseDocuments = %v; want the refusal", err)
	}
	if len(f.admitter.calls) != 1 || !f.admitter.calls[0].held[0] {
		t.Fatalf("admission calls %+v; want one, under the document's lease", f.admitter.calls)
	}
	f.assertUntouched(before)

	forkrun.Admitters = func() (*forkrun.Admissions, error) { return nil, forkrun.ErrAdmissionNotConfigured }
	err = f.startParse(t.Context(), "doc-1", StartParseOptions{RerunWithDelete: true})
	if !errors.Is(err, forkrun.ErrAdmissionNotConfigured) || !errors.Is(err, forkrun.ErrNotAdmitted) {
		t.Fatalf("StartParseDocuments without an admission = %v; want ErrAdmissionNotConfigured", err)
	}
	f.assertUntouched(before)
}

// TestForkReparseAdmittedPurgesThenEnqueues pins the admitted order: guard,
// admission, purge, the old task gone, the new task enqueued, then release.
func TestForkReparseAdmittedPurgesThenEnqueues(t *testing.T) {
	f := newReparseFixture(t)
	f.forkDataset("kb-1")
	f.document("doc-1", "kb-1")
	f.publisher = &recordingTaskPublisher{}
	f.svc.ingestionTaskSvc.SetTaskPublisher(publishLogger{f.publisher, f.log})
	if code, err := f.ingest("doc-1"); code != common.CodeSuccess || err != nil {
		t.Fatalf("Ingest = %v, %v", code, err)
	}
	if got := f.log.String(); got != "lease doc-1, admit doc-1, purge doc-1, enqueue, release doc-1" {
		t.Fatalf("order = %s", got)
	}
	if _, err := f.svc.ingestionTaskDAO.GetByID(t.Context(), f.db, "it-doc-1"); err == nil {
		t.Fatal("the old ingestion task survived the re-parse")
	}
	if len(f.publisher.messages) != 1 {
		t.Fatalf("enqueued %d tasks, want 1", len(f.publisher.messages))
	}
}

// publishLogger logs each enqueue into the fixture's order.
type publishLogger struct {
	*recordingTaskPublisher
	log *reparseLog
}

func (p publishLogger) PublishTaskMessage(subject string, msg common.TaskMessage) error {
	p.log.add("enqueue")
	return p.recordingTaskPublisher.PublishTaskMessage(subject, msg)
}

// TestForkReparseRefusesTheWholeBatchFirst pins Q2 at E1: one admission call
// carries the batch, and a refusal of its second document changes neither.
func TestForkReparseRefusesTheWholeBatchFirst(t *testing.T) {
	f := newReparseFixture(t)
	f.forkDataset("kb-1")
	f.document("doc-1", "kb-1")
	f.document("doc-2", "kb-1")
	f.admitter.refuse["doc-2"] = []string{"visual_graph"}
	before := f.snapshot()
	code, err := f.ingest("doc-1", "doc-2")
	if code != common.CodeDataError || !errors.Is(err, forkrun.ErrNotAdmitted) || !strings.Contains(err.Error(), "document doc-2") ||
		strings.Contains(err.Error(), "document doc-1") {
		t.Fatalf("Ingest = %v, %v; want doc-2 refused", code, err)
	}
	if len(f.admitter.calls) != 1 || strings.Join(f.admitter.calls[0].docs, ",") != "doc-1,doc-2" {
		t.Fatalf("admission calls %+v; want one call with both documents", f.admitter.calls)
	}
	f.assertUntouched(before)
}

// TestForkReparseHoldsOneGuardAcrossAdmissionAndClears pins #5: both leases are
// taken once, before the admission, held through every clear (which reuse them)
// and released only when the request returns. The leases are taken in document
// id order (GuardDocumentsByID's ORDER BY), not in insertion or request order.
func TestForkReparseHoldsOneGuardAcrossAdmissionAndClears(t *testing.T) {
	f := newReparseFixture(t)
	f.forkDataset("kb-1")
	f.document("doc-2", "kb-1")
	f.document("doc-1", "kb-1")
	if code, err := f.ingest("doc-2", "doc-1"); code != common.CodeSuccess || err != nil {
		t.Fatalf("Ingest = %v, %v", code, err)
	}
	want := "lease doc-1, lease doc-2, admit doc-2+doc-1, purge doc-2, purge doc-1, release doc-1, release doc-2"
	if got := f.log.String(); got != want || f.locks.acquired != 2 {
		t.Fatalf("order = %s (%d acquisitions)\nwant    %s (2)", got, f.locks.acquired, want)
	}
	if call := f.admitter.calls[0]; !call.held[0] || !call.held[1] {
		t.Fatalf("admitted without the leases: %v", call.held)
	}
}

// TestForkReparseAdmissionDeadlineCoversEveryDataset pins #6: one absolute
// deadline for the whole request, shared by every dataset's call.
func TestForkReparseAdmissionDeadlineCoversEveryDataset(t *testing.T) {
	f := newReparseFixture(t)
	f.forkDataset("kb-1")
	f.forkDataset("kb-2")
	f.document("doc-1", "kb-1")
	f.document("doc-2", "kb-2")
	// The first call ends well inside the budget, the second cannot.
	forkrun.AdmitBudget = 600 * time.Millisecond
	f.admitter.block = 350 * time.Millisecond
	before := f.snapshot()
	code, err := f.ingest("doc-1", "doc-2")
	if code != common.CodeExceptionError || !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("Ingest = %v, %v; want the request's deadline", code, err)
	}
	if len(f.admitter.calls) != 2 || f.admitter.calls[0].deadline.IsZero() || !f.admitter.calls[0].deadline.Equal(f.admitter.calls[1].deadline) {
		t.Fatalf("admission calls %+v; want two calls under one deadline", f.admitter.calls)
	}
	f.assertUntouched(before)
}

// TestForkReparseGuardOutlivesTheAdmissionDeadline pins that the guard is taken
// on the request's context: once the admission's deadline context is cancelled,
// the leases still hold and the purges run under live contexts.
func TestForkReparseGuardOutlivesTheAdmissionDeadline(t *testing.T) {
	f := newReparseFixture(t)
	f.forkDataset("kb-1")
	f.document("doc-1", "kb-1")
	if code, err := f.ingest("doc-1"); code != common.CodeSuccess || err != nil {
		t.Fatalf("Ingest = %v, %v", code, err)
	}
	if f.admitter.calls[0].ctx.Err() == nil {
		t.Fatal("the admission context outlived the admission")
	}
	if len(f.purger.ctxErrs) != 1 || f.purger.ctxErrs[0] != nil {
		t.Fatalf("purge contexts %v; want one live purge under the guard", f.purger.ctxErrs)
	}
}

// TestForkReparseAdmissionFailureFailsClosed pins that an admission error that
// is not a refusal answers the route's start-parse code and changes nothing.
func TestForkReparseAdmissionFailureFailsClosed(t *testing.T) {
	f := newReparseFixture(t)
	f.forkDataset("kb-1")
	f.document("doc-1", "kb-1")
	f.admitter.err = errors.New("worker: crashed")
	before := f.snapshot()
	code, err := f.ingest("doc-1")
	if code != common.CodeExceptionError || err == nil || errors.Is(err, forkrun.ErrNotAdmitted) {
		t.Fatalf("Ingest = %v, %v; want CodeExceptionError", code, err)
	}
	f.assertUntouched(before)
}

// TestForkReparseQueuedTaskSupersededOnlyAfterAdmission pins that a queued
// task is superseded only after its document was admitted: refused, the task
// keeps its id and status.
func TestForkReparseQueuedTaskSupersededOnlyAfterAdmission(t *testing.T) {
	f := newReparseFixture(t)
	f.forkDataset("kb-1")
	f.document("doc-1", "kb-1")
	if err := f.db.Model(&entity.IngestionTask{}).Where("id = ?", "it-doc-1").Update("status", common.CREATED).Error; err != nil {
		t.Fatal(err)
	}
	f.admitter.refuse["doc-1"] = []string{"visual_graph"}
	before := f.snapshot()
	if err := f.startParse(t.Context(), "doc-1", StartParseOptions{RerunWithDelete: true}); !errors.Is(err, forkrun.ErrNotAdmitted) {
		t.Fatalf("StartParseDocuments = %v", err)
	}
	f.assertUntouched(before)
	task, err := f.svc.ingestionTaskDAO.GetByID(t.Context(), f.db, "it-doc-1")
	if err != nil || task.Status != common.CREATED {
		t.Fatalf("queued task = %+v, %v; want it CREATED", task, err)
	}
}

// TestForkReparseRefusesACustomPipelineBeforeThePurge pins #3 at the request.
func TestForkReparseRefusesACustomPipelineBeforeThePurge(t *testing.T) {
	f := newReparseFixture(t)
	f.forkDataset("kb-1")
	f.document("doc-1", "kb-1")
	if err := f.db.Model(&entity.Document{}).Where("id = ?", "doc-1").Update("pipeline_id", "canvas-1").Error; err != nil {
		t.Fatal(err)
	}
	before := f.snapshot()
	code, err := f.ingest("doc-1")
	if code != common.CodeDataError || !strings.Contains(err.Error(), "document doc-1: fork profile: stage not admitted: custom pipelines are refused") {
		t.Fatalf("Ingest = %v, %v", code, err)
	}
	if len(f.admitter.calls) != 0 {
		t.Fatalf("the worker judged a custom-pipeline document: %+v", f.admitter.calls)
	}
	f.assertUntouched(before)
}

// TestForkReparseRefusesAMissingOrResizedSource pins #9: the source object the
// run will read is statted before anything is purged.
func TestForkReparseRefusesAMissingOrResizedSource(t *testing.T) {
	cases := map[string]struct {
		prepare func(f *reparseFixture)
		reason  string
	}{
		"missing": {func(f *reparseFixture) { delete(f.store.objects, f.store.key("kb-1", "doc-1.pdf")) },
			"fork profile: the source object is missing"},
		"resized": {func(f *reparseFixture) { f.store.sizes["kb-1/doc-1.pdf"] = 7 },
			fmt.Sprintf("fork profile: the source object is 7 bytes, the document row says %d", len(reparseSource))},
		"empty": {func(f *reparseFixture) {
			f.store.sizes["kb-1/doc-1.pdf"] = 0
			if err := f.db.Model(&entity.Document{}).Where("id = ?", "doc-1").Update("size", 0).Error; err != nil {
				f.t.Fatal(err)
			}
		}, "fork profile: the source object's 0 bytes are outside 1-134217728"},
		"over the sidecar's bound": {func(f *reparseFixture) {
			f.store.sizes["kb-1/doc-1.pdf"] = 128<<20 + 1
			if err := f.db.Model(&entity.Document{}).Where("id = ?", "doc-1").Update("size", 128<<20+1).Error; err != nil {
				f.t.Fatal(err)
			}
		}, "fork profile: the source object's 134217729 bytes are outside 1-134217728"},
		"no size from the backend": {func(f *reparseFixture) { f.adm.Objects = f.store.fakeUploadStorage },
			"fork profile: storage backend cannot report object size"},
	}
	for name, tc := range cases {
		t.Run(name, func(t *testing.T) {
			f := newReparseFixture(t)
			f.forkDataset("kb-1")
			f.document("doc-1", "kb-1")
			tc.prepare(f)
			before := f.snapshot()
			code, err := f.ingest("doc-1")
			if code != common.CodeDataError || err == nil || err.Error() != "document doc-1: "+tc.reason {
				t.Fatalf("Ingest = %v, %v; want %q", code, err, tc.reason)
			}
			f.assertUntouched(before)
		})
	}
}

// TestUpstreamReparseNeverAdmits pins §3: a dataset without a fork profile
// never reaches the worker and keeps upstream's re-parse.
func TestUpstreamReparseNeverAdmits(t *testing.T) {
	f := newReparseFixture(t)
	ensureTestTenantOwner(t, "tenant-1", "tenant-1")
	insertTestKB(t, "kb-plain", "tenant-1", 1, 30, 10)
	f.document("doc-1", "kb-plain")
	if code, err := f.ingest("doc-1"); code != common.CodeSuccess || err != nil {
		t.Fatalf("Ingest = %v, %v", code, err)
	}
	if len(f.admitter.calls) != 0 || len(f.purger.docs) != 0 || f.locks.acquired != 0 || len(f.publisher.messages) != 1 {
		t.Fatalf("admissions %d, purges %v, leases %d, enqueued %d; want upstream's re-parse only",
			len(f.admitter.calls), f.purger.docs, f.locks.acquired, len(f.publisher.messages))
	}
}

// TestDeleteOnlyIngestNeverAdmits pins that removing parse results without a
// re-parse is never admitted: it purges as before.
func TestDeleteOnlyIngestNeverAdmits(t *testing.T) {
	f := newReparseFixture(t)
	f.forkDataset("kb-1")
	f.document("doc-1", "kb-1")
	f.admitter.refuse["doc-1"] = []string{"visual_graph"}
	code, err := f.svc.Ingest(t.Context(), "tenant-1", &IngestDocumentRequest{DocIDs: []string{"doc-1"}, Run: "0", Delete: true})
	if code != common.CodeSuccess || err != nil {
		t.Fatalf("Ingest = %v, %v", code, err)
	}
	if len(f.admitter.calls) != 0 || fmt.Sprint(f.purger.docs) != "[doc-1]" {
		t.Fatalf("admissions %d, purges %v; want no admission and the purge", len(f.admitter.calls), f.purger.docs)
	}
}

// TestAdmissionTokenCoversOnlyItsDocuments pins that a token admits its own
// documents only: another document is admitted on its own, under its own lease.
func TestAdmissionTokenCoversOnlyItsDocuments(t *testing.T) {
	f := newReparseFixture(t)
	f.forkDataset("kb-1")
	f.document("doc-a", "kb-1")
	f.document("doc-b", "kb-1")
	ctx := t.Context()
	docA, _ := f.svc.documentDAO.GetByID(ctx, f.db, "doc-a")
	kb, _ := f.svc.kbDAO.GetByID(ctx, f.db, "kb-1")
	guard, token, err := f.svc.PrepareForkReparse(ctx, []*entity.Document{docA}, map[string]*entity.Knowledgebase{"kb-1": kb})
	if err != nil || !token.Admits("doc-a") {
		t.Fatalf("PrepareForkReparse = %v, %v", token, err)
	}
	guard.Release()
	f.admitter.refuse["doc-b"] = []string{"visual_graph"}
	before := f.snapshot()
	if err := f.startParse(ctx, "doc-b", StartParseOptions{RerunWithDelete: true, Admission: token}); !errors.Is(err, forkrun.ErrNotAdmitted) {
		t.Fatalf("doc-b under doc-a's token = %v; want its own refusal", err)
	}
	if got := f.admitter.admitted(); strings.Join(got, ",") != "doc-a,doc-b" || !f.admitter.calls[1].held[0] {
		t.Fatalf("admitted %v (held %v); want doc-b admitted on its own under its lease", got, f.admitter.calls[1].held)
	}
	f.assertUntouched(before)
}

// TestAdmissionTokenGapUnderTheBatchGuardAdmitsOrRefuses pins A3: a document
// held through an enclosing guard but missing from the token is admitted in
// its clear before the purge, and a refusal keeps it.
func TestAdmissionTokenGapUnderTheBatchGuardAdmitsOrRefuses(t *testing.T) {
	f := newReparseFixture(t)
	f.forkDataset("kb-1")
	f.document("doc-a", "kb-1")
	f.document("doc-b", "kb-1")
	ctx := t.Context()
	docA, _ := f.svc.documentDAO.GetByID(ctx, f.db, "doc-a")
	kb, _ := f.svc.kbDAO.GetByID(ctx, f.db, "kb-1")
	first, tokenA, err := f.svc.PrepareForkReparse(ctx, []*entity.Document{docA}, map[string]*entity.Knowledgebase{"kb-1": kb})
	if err != nil {
		t.Fatal(err)
	}
	first.Release()
	guard, err := forkrun.GuardDocumentsByID(ctx, []string{"doc-a", "doc-b"})
	if err != nil {
		t.Fatal(err)
	}
	defer guard.Release()
	f.admitter.refuse["doc-b"] = []string{"visual_graph"}
	before := f.snapshot()
	err = f.startParse(forkrun.WithGuard(ctx, guard), "doc-b", StartParseOptions{RerunWithDelete: true, Admission: tokenA})
	if !errors.Is(err, forkrun.ErrNotAdmitted) || !strings.Contains(err.Error(), "document doc-b") {
		t.Fatalf("StartParseDocuments(doc-b) = %v; want doc-b refused", err)
	}
	if len(f.admitter.calls) != 2 || !f.admitter.calls[1].held[0] {
		t.Fatalf("admission calls %+v; want doc-b admitted under the enclosing lease", f.admitter.calls)
	}
	if after := f.snapshot(); after != before || len(f.purger.docs) != 0 {
		t.Fatalf("doc-b changed (purged %v)", f.purger.docs)
	}
}

// TestForkReparseRenamedDocumentIsRefusedByName pins A5: a name the shared
// name rule rejects (set by the unvalidated rename) is refused by document and
// code before anything is purged.
func TestForkReparseRenamedDocumentIsRefusedByName(t *testing.T) {
	f := newReparseFixture(t)
	f.forkDataset("kb-1")
	f.document("doc-1", "kb-1")
	if code, err := f.svc.UpdateDocument(t.Context(), "doc-1", &UpdateDocumentRequest{Name: sptr("a/b.pdf")}); err != nil {
		t.Fatalf("rename = %v, %v", code, err)
	}
	f.admitter.invalid = func(doc map[string]any) string {
		if strings.Contains(fmt.Sprint(doc["name"]), "/") {
			return "source_name"
		}
		return ""
	}
	before := f.snapshot()
	code, err := f.ingest("doc-1")
	if code != common.CodeDataError || err == nil || err.Error() != "document doc-1: fork profile: request not admissible: source_name" {
		t.Fatalf("Ingest = %v, %v", code, err)
	}
	f.assertUntouched(before)
}

// TestStartParseHooksRunInTheirSlots pins the three hooks a caller can pass:
// BeforePurge inside the clear after the refusals, the guard and the admission
// and before the purge and the supersede; Publish after the clear and before the
// enqueue; AfterEnqueue after the enqueue. A hook error changes nothing after
// it; a refusal runs no hook.
func TestStartParseHooksRunInTheirSlots(t *testing.T) {
	hooks := func(f *reparseFixture, beforeErr, publishErr error) StartParseOptions {
		return StartParseOptions{RerunWithDelete: true,
			BeforePurge: func(ctx context.Context) error {
				task, err := f.svc.ingestionTaskDAO.GetByID(ctx, f.db, "it-doc-1")
				f.log.add(fmt.Sprintf("before-purge(task %s, %v)", task.Status, err))
				return beforeErr
			},
			Publish: func(context.Context) error {
				f.log.add("publish")
				return publishErr
			},
			AfterEnqueue: func(context.Context) error {
				f.log.add("after-enqueue")
				return nil
			}}
	}
	t.Run("admitted", func(t *testing.T) {
		f := newReparseFixture(t)
		f.forkDataset("kb-1")
		f.document("doc-1", "kb-1")
		if err := f.db.Model(&entity.IngestionTask{}).Where("id = ?", "it-doc-1").Update("status", common.CREATED).Error; err != nil {
			t.Fatal(err)
		}
		f.svc.ingestionTaskSvc.SetTaskPublisher(publishLogger{f.publisher, f.log})
		if err := f.startParse(t.Context(), "doc-1", hooks(f, nil, nil)); err != nil {
			t.Fatal(err)
		}
		want := "lease doc-1, admit doc-1, before-purge(task CREATED, <nil>), purge doc-1, release doc-1, publish, enqueue, after-enqueue"
		if got := f.log.String(); got != want {
			t.Fatalf("order = %s\nwant    %s", got, want)
		}
	})
	t.Run("before-purge error", func(t *testing.T) {
		f := newReparseFixture(t)
		f.forkDataset("kb-1")
		f.document("doc-1", "kb-1")
		before := f.snapshot()
		if err := f.startParse(t.Context(), "doc-1", hooks(f, errors.New("hash write failed"), nil)); err == nil || err.Error() != "hash write failed" {
			t.Fatalf("err = %v", err)
		}
		f.assertUntouched(before)
		if strings.Contains(f.log.String(), "publish") {
			t.Fatalf("published after a failed clear: %s", f.log)
		}
	})
	t.Run("publish error", func(t *testing.T) {
		f := newReparseFixture(t)
		f.forkDataset("kb-1")
		f.document("doc-1", "kb-1")
		if err := f.startParse(t.Context(), "doc-1", hooks(f, nil, errors.New("row write failed"))); err == nil || err.Error() != "row write failed" {
			t.Fatalf("err = %v", err)
		}
		if len(f.publisher.messages) != 0 {
			t.Fatal("enqueued after a failed publish")
		}
	})
	t.Run("refused", func(t *testing.T) {
		f := newReparseFixture(t)
		f.forkDataset("kb-1")
		f.document("doc-1", "kb-1")
		f.admitter.refuse["doc-1"] = []string{"visual_graph"}
		if err := f.startParse(t.Context(), "doc-1", hooks(f, nil, nil)); !errors.Is(err, forkrun.ErrNotAdmitted) {
			t.Fatalf("err = %v", err)
		}
		if got := f.log.String(); strings.Contains(got, "before-purge") || strings.Contains(got, "publish") {
			t.Fatalf("a hook ran for a refused document: %s", got)
		}
	})
	t.Run("running task", func(t *testing.T) {
		f := newReparseFixture(t)
		ensureTestTenantOwner(t, "tenant-1", "tenant-1")
		insertTestKB(t, "kb-plain", "tenant-1", 1, 30, 10)
		f.document("doc-1", "kb-plain")
		if err := f.db.Model(&entity.IngestionTask{}).Where("id = ?", "it-doc-1").Update("status", common.RUNNING).Error; err != nil {
			t.Fatal(err)
		}
		if err := f.startParse(t.Context(), "doc-1", hooks(f, nil, nil)); err == nil || !strings.Contains(err.Error(), "RUNNING") {
			t.Fatalf("err = %v", err)
		}
		if got := f.log.String(); got != "" {
			t.Fatalf("a hook ran past the RUNNING refusal: %s", got)
		}
	})
}

// patch runs the dataset-document PATCH of doc-1 with the given fields present.
func (f *reparseFixture) patch(req *UpdateDatasetDocumentRequest, present ...string) (common.ErrorCode, error) {
	fields := map[string]bool{}
	for _, field := range present {
		fields[field] = true
	}
	_, code, err := f.svc.UpdateDatasetDocument(f.t.Context(), "tenant-1", "kb-1", "doc-1", req, fields)
	return code, err
}

// TestForkPatchRefusedParserChangeChangesNothing pins §2.9: a PATCH that would
// reset a fork-profile document to a parser the lab refuses writes nothing:
// not its name, metadata or parser_config, not the reset, no purge.
func TestForkPatchRefusedParserChangeChangesNothing(t *testing.T) {
	f := newReparseFixture(t)
	f.forkDataset("kb-1")
	f.document("doc-1", "kb-1")
	f.admitter.refuse["doc-1"] = []string{"parser:book/DeepDOC"}
	before := f.snapshot()
	code, err := f.patch(&UpdateDatasetDocumentRequest{ChunkMethod: sptr("book"), Name: sptr("renamed.pdf"),
		MetaFields: map[string]any{"author": "x"}, ParserConfig: map[string]any{"pages": []any{[]any{1, 2}}}},
		"chunk_method", "name", "meta_fields", "parser_config")
	if code != common.CodeDataError || !errors.Is(err, forkrun.ErrNotAdmitted) ||
		err.Error() != "document doc-1: fork profile: stage not admitted: parser:book/DeepDOC" {
		t.Fatalf("PATCH = %v, %v", code, err)
	}
	f.assertUntouched(before)
}

// TestForkPatchAdmitsTheWouldBeDocument pins that the PATCH admits the document
// as it will be re-parsed: the new parser, the dropped pipeline and the new
// name, with the configuration the run uses (the profile's), under the lease.
func TestForkPatchAdmitsTheWouldBeDocument(t *testing.T) {
	f := newReparseFixture(t)
	f.forkDataset("kb-1")
	f.document("doc-1", "kb-1")
	if err := f.db.Model(&entity.Document{}).Where("id = ?", "doc-1").Update("pipeline_id", "canvas-1").Error; err != nil {
		t.Fatal(err)
	}
	code, err := f.patch(&UpdateDatasetDocumentRequest{ChunkMethod: sptr("book"), Name: sptr("renamed.pdf"),
		ParserConfig: map[string]any{"from": "patch"}}, "chunk_method", "name", "parser_config")
	if code != common.CodeSuccess || err != nil {
		t.Fatalf("PATCH = %v, %v", code, err)
	}
	if len(f.admitter.calls) != 1 || !f.admitter.calls[0].held[0] {
		t.Fatalf("admission calls %+v; want one under the lease", f.admitter.calls)
	}
	record := f.admitter.calls[0].records[0]
	config, _ := json.Marshal(record["parser_config"])
	if record["parser_id"] != "book" || record["name"] != "renamed.pdf" || string(config) != `{"layout_recognize":"DeepDOC"}` {
		t.Fatalf("admitted record %v; want parser book, the new name and the profile's configuration", record)
	}
}

// TestForkPatchRefusesACustomPipelineBeforeAnyWrite pins #3 at the PATCH.
func TestForkPatchRefusesACustomPipelineBeforeAnyWrite(t *testing.T) {
	f := newReparseFixture(t)
	f.forkDataset("kb-1")
	f.document("doc-1", "kb-1")
	// A canvas the caller may use, so the refusal is the fork's, not the
	// canvas dependency check's.
	insertTestCanvas(t, "canvas-1", "tenant-1")
	before := f.snapshot()
	parseType := 2
	code, err := f.patch(&UpdateDatasetDocumentRequest{ParseType: &parseType, PipelineID: sptr("canvas-1"), Name: sptr("renamed.pdf")},
		"parse_type", "pipeline_id", "name")
	if code != common.CodeDataError || err == nil || !strings.Contains(err.Error(), "custom pipelines are refused") {
		t.Fatalf("PATCH = %v, %v", code, err)
	}
	if len(f.admitter.calls) != 0 {
		t.Fatalf("the worker judged a custom pipeline: %+v", f.admitter.calls)
	}
	f.assertUntouched(before)
}

// TestForkPatchAdmittedPurgesThenResets pins the admitted PATCH: guard,
// admission, then today's writes, purge and reset.
func TestForkPatchAdmittedPurgesThenResets(t *testing.T) {
	f := newReparseFixture(t)
	f.forkDataset("kb-1")
	f.document("doc-1", "kb-1")
	code, err := f.patch(&UpdateDatasetDocumentRequest{ChunkMethod: sptr("book")}, "chunk_method")
	if code != common.CodeSuccess || err != nil {
		t.Fatalf("PATCH = %v, %v", code, err)
	}
	if got := f.log.String(); got != "lease doc-1, admit doc-1, purge doc-1, release doc-1" {
		t.Fatalf("order = %s", got)
	}
	doc, err := f.svc.documentDAO.GetByID(t.Context(), f.db, "doc-1")
	if err != nil || doc.ParserID != "book" || doc.TokenNum != 0 || doc.ChunkNum != 0 || doc.Progress != 0 {
		t.Fatalf("document after the reset = %+v, %v", doc, err)
	}
}

// TestForkPatchWithoutResetNeverAdmits pins that only a PATCH that resets a
// fork-profile document's parser is admitted.
func TestForkPatchWithoutResetNeverAdmits(t *testing.T) {
	f := newReparseFixture(t)
	f.forkDataset("kb-1")
	f.document("doc-1", "kb-1")
	if code, err := f.patch(&UpdateDatasetDocumentRequest{Name: sptr("renamed.pdf")}, "name"); code != common.CodeSuccess || err != nil {
		t.Fatalf("rename PATCH = %v, %v", code, err)
	}
	if code, err := f.patch(&UpdateDatasetDocumentRequest{MetaFields: map[string]any{"author": "x"}}, "meta_fields"); code != common.CodeSuccess || err != nil {
		t.Fatalf("metadata PATCH = %v, %v", code, err)
	}
	if code, err := f.patch(&UpdateDatasetDocumentRequest{ChunkMethod: sptr("naive")}, "chunk_method"); code != common.CodeSuccess || err != nil {
		t.Fatalf("same-parser PATCH = %v, %v", code, err)
	}
	if len(f.admitter.calls) != 0 || len(f.purger.docs) != 0 {
		t.Fatalf("admissions %d, purges %v; want none", len(f.admitter.calls), f.purger.docs)
	}

	plain := newReparseFixture(t)
	ensureTestTenantOwner(t, "tenant-1", "tenant-1")
	insertTestKB(t, "kb-1", "tenant-1", 1, 30, 10)
	plain.document("doc-1", "kb-1")
	if code, err := plain.patch(&UpdateDatasetDocumentRequest{ChunkMethod: sptr("book")}, "chunk_method"); code != common.CodeSuccess || err != nil {
		t.Fatalf("upstream parser PATCH = %v, %v", code, err)
	}
	if len(plain.admitter.calls) != 0 {
		t.Fatalf("an upstream document was admitted: %+v", plain.admitter.calls)
	}
}
