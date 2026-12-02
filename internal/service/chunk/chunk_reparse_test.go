package chunk

import (
	"context"
	"errors"
	"strings"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/permission"
	"ragflow/internal/service"
	"ragflow/internal/service/document"
	"ragflow/internal/storage"
	"ragflow/internal/visioncanonical"
)

// The E2 route (ChunkService.Parse) with the real PrepareForkReparse (rebase
// invariant L32): one guard over the request's fork-profile documents, one
// admission, then the loop with the token; a refusal changes no document.

type parseAdmitter struct {
	calls  [][]string
	refuse map[string][]string
	err    error
}

func (a *parseAdmitter) Admit(_ context.Context, req visioncanonical.AdmitRequest) (*visioncanonical.AdmitResult, error) {
	var docs []string
	out := &visioncanonical.AdmitResult{RequestID: req.RequestID}
	for _, d := range req.Documents {
		docs = append(docs, d.Scope.DocID)
		refused := a.refuse[d.Scope.DocID]
		if refused == nil {
			refused = []string{}
		}
		out.Verdicts = append(out.Verdicts, visioncanonical.AdmitVerdict{DocID: d.Scope.DocID, Refused: refused})
	}
	a.calls = append(a.calls, docs)
	if a.err != nil {
		return nil, a.err
	}
	return out, nil
}

type parseModels struct{}

func (parseModels) VisionConfig(_ context.Context, _, ref string) (visioncanonical.VisionModelConfig, error) {
	return visioncanonical.VisionModelConfig{Ref: ref, ModelType: visioncanonical.VisionModelType}, nil
}

func (parseModels) Image2TextConfig(context.Context, string, string) (visioncanonical.ChatModelConfig, error) {
	return visioncanonical.ChatModelConfig{}, errors.New("the parse fixture has no VLM model")
}

func (parseModels) ImageDefaultConfig(context.Context, string, *string, string) (visioncanonical.ChatModelConfig, error) {
	return visioncanonical.ChatModelConfig{}, errors.New("the parse fixture has no image model")
}

func (parseModels) ChatConfig(_ context.Context, _, ref string) (visioncanonical.ChatModelConfig, error) {
	return visioncanonical.ChatModelConfig{Ref: ref, ModelType: visioncanonical.ChatModelType}, nil
}

func (parseModels) EmbeddingConfig(context.Context, string, string) (visioncanonical.IndexModelConfig, error) {
	return visioncanonical.IndexModelConfig{ModelType: "embedding"}, nil
}

type parseLock struct {
	held map[string]bool
	doc  string
}

func (l parseLock) AcquireWithin(context.Context) (bool, error) {
	if l.held[l.doc] {
		return false, nil
	}
	l.held[l.doc] = true
	return true, nil
}
func (l parseLock) Renew(context.Context) bool { return true }
func (l parseLock) Release(context.Context) bool {
	delete(l.held, l.doc)
	return true
}

type parsePurger struct{ docs []string }

func (p *parsePurger) PurgeDocument(_ context.Context, _, _, docID string) error {
	p.docs = append(p.docs, docID)
	return nil
}

type startedParse struct {
	doc  string
	opts document.StartParseOptions
}

type parseFixture struct {
	svc      *ChunkService
	admitter *parseAdmitter
	purger   *parsePurger
	held     map[string]bool
	started  []startedParse
}

const parseSource = "%PDF-1.7 parse source"

// newForkParseFixture is fork dataset kb-1 of user-1 with documents doc-1 and
// doc-2 (completed output, a COMPLETED task each), served by the real
// PrepareForkReparse; the start-parse step only records its calls.
func newForkParseFixture(t *testing.T) *parseFixture {
	t.Helper()
	db := setupChunkTestDB(t)
	if err := db.AutoMigrate(&entity.ForkDatasetProfile{}, &entity.ForkDocumentConfig{}, &entity.ForkObjectInventory{}, &entity.Tenant{}, &entity.UserTenant{}); err != nil {
		t.Fatal(err)
	}
	pushChunkTestDB(t, db)
	insertChunkTestKB(t, "kb-1", "user-1")
	objects := storage.NewMemoryStorage()
	for _, row := range []any{
		&entity.Tenant{ID: "user-1", ParserIDs: "naive"},
		&entity.ForkDatasetProfile{KbID: "kb-1", Profile: entity.ForkProfileV1},
	} {
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	// The owner row insertChunkTestKB created holds the tenant's default models.
	if err := db.Model(&entity.UserTenant{}).Where("tenant_id = ? AND role = ?", "user-1", "owner").
		Updates(map[string]any{"llm_id": "chat@cloud@OpenAI", "embd_id": "embd"}).Error; err != nil {
		t.Fatal(err)
	}
	for _, id := range []string{"doc-1", "doc-2"} {
		name, location, status := id+".pdf", id+".pdf", "1"
		if err := db.Create(&entity.Document{ID: id, KbID: "kb-1", ParserID: "naive", ParserConfig: entity.JSONMap{}, Type: "pdf",
			Name: &name, Location: &location, Size: int64(len(parseSource)), Status: &status, ChunkNum: 7, TokenNum: 9}).Error; err != nil {
			t.Fatal(err)
		}
		insertChunkTestIngestionTask(t, "it-"+id, "user-1", id, "kb-1", common.COMPLETED)
		if err := objects.Put(context.Background(), "kb-1", location, []byte(parseSource)); err != nil {
			t.Fatal(err)
		}
	}
	f := &parseFixture{admitter: &parseAdmitter{refuse: map[string][]string{}}, purger: &parsePurger{}, held: map[string]bool{}}
	adm := &forkrun.Admissions{Admitter: f.admitter, Store: forkrun.SQLStore{DB: db}, Objects: objects, Models: parseModels{},
		SourceAddress: func(_ context.Context, doc *entity.Document) (string, string, error) {
			return doc.KbID, *doc.Location, nil
		}}
	previousLocks, previousPurgers, previousAdmitters := forkrun.RunLocks, forkrun.Purgers, forkrun.Admitters
	forkrun.RunLocks = func(docID, _ string) (forkrun.Lock, error) { return parseLock{held: f.held, doc: docID}, nil }
	forkrun.Purgers = func() (forkrun.Purger, error) { return f.purger, nil }
	forkrun.Admitters = func() (*forkrun.Admissions, error) { return adm, nil }
	t.Cleanup(func() {
		forkrun.RunLocks, forkrun.Purgers, forkrun.Admitters = previousLocks, previousPurgers, previousAdmitters
	})
	f.svc = &ChunkService{kbDAO: dao.NewKnowledgebaseDAO(), documentDAO: dao.NewDocumentDAO(),
		checkDatasetAccessFunc: func(string) error { return nil },
		startParseDocumentsFunc: func(_ context.Context, doc *entity.Document, _ *entity.Knowledgebase, opts document.StartParseOptions) error {
			f.started = append(f.started, startedParse{doc: doc.ID, opts: opts})
			return nil
		}}
	return f
}

func (f *parseFixture) parse(t *testing.T) (common.ErrorCode, error) {
	ctx := permission.WithIdentity(t.Context(), "user-1", "user-1")
	_, code, err := f.svc.Parse(ctx, "kb-1", &service.ParseFileRequest{DocumentIDs: []string{"doc-1", "doc-2"}})
	return code, err
}

// TestForkReparseRefusesTheWholeBatchFirst pins Q2 at E2: one admission call
// carries the batch, a refusal of one document answers CodeDataError and no
// document of the request is started, purged or left leased.
func TestForkReparseRefusesTheWholeBatchFirst(t *testing.T) {
	f := newForkParseFixture(t)
	f.admitter.refuse["doc-2"] = []string{"raptor"}
	code, err := f.parse(t)
	if code != common.CodeDataError || !errors.Is(err, forkrun.ErrNotAdmitted) || !strings.Contains(err.Error(), "document doc-2") {
		t.Fatalf("Parse = %v, %v; want doc-2 refused", code, err)
	}
	if len(f.admitter.calls) != 1 || strings.Join(f.admitter.calls[0], ",") != "doc-1,doc-2" {
		t.Fatalf("admission calls %v; want one with both documents", f.admitter.calls)
	}
	if len(f.started) != 0 || len(f.purger.docs) != 0 || len(f.held) != 0 {
		t.Fatalf("started %v, purged %v, leases %v; want none", f.started, f.purger.docs, f.held)
	}
}

// TestForkReparseAdmissionFailureFailsClosed pins E2's answer to an admission
// error that is not a refusal: the route's start-parse code, nothing started.
func TestForkReparseAdmissionFailureFailsClosed(t *testing.T) {
	f := newForkParseFixture(t)
	f.admitter.err = errors.New("worker: crashed")
	code, err := f.parse(t)
	if code != common.CodeServerError || err == nil || errors.Is(err, forkrun.ErrNotAdmitted) || !strings.Contains(err.Error(), "worker: crashed") {
		t.Fatalf("Parse = %v, %v; want CodeServerError carrying the admission error", code, err)
	}
	if len(f.started) != 0 || len(f.held) != 0 {
		t.Fatalf("started %v, leases %v; want none", f.started, f.held)
	}
}

// TestForkReparseThroughParsePassesTheToken pins that every clear of the batch
// receives the request's token, so none admits again, and that the leases are
// held while the documents start and released after.
func TestForkReparseThroughParsePassesTheToken(t *testing.T) {
	f := newForkParseFixture(t)
	held := func() int { return len(f.held) }
	var heldDuring []int
	start := f.svc.startParseDocumentsFunc
	f.svc.startParseDocumentsFunc = func(ctx context.Context, doc *entity.Document, kb *entity.Knowledgebase, opts document.StartParseOptions) error {
		heldDuring = append(heldDuring, held())
		return start(ctx, doc, kb, opts)
	}
	if code, err := f.parse(t); code != common.CodeSuccess || err != nil {
		t.Fatalf("Parse = %v, %v", code, err)
	}
	if len(f.started) != 2 {
		t.Fatalf("started %v", f.started)
	}
	for i, s := range f.started {
		if !s.opts.RerunWithDelete || !s.opts.Admission.Admits(s.doc) || heldDuring[i] != 2 {
			t.Fatalf("start %d = %+v (leases held %d); want a re-parse with delete under the token and both leases", i, s, heldDuring[i])
		}
	}
	if len(f.held) != 0 {
		t.Fatalf("leases left %v", f.held)
	}
}

// TestParseRefusalKeepsAQueuedTask pins that a refused E2 batch never reaches a
// queued task: it keeps its id and status.
func TestParseRefusalKeepsAQueuedTask(t *testing.T) {
	f := newForkParseFixture(t)
	if err := dao.DB.Model(&entity.IngestionTask{}).Where("id = ?", "it-doc-2").Update("status", common.CREATED).Error; err != nil {
		t.Fatal(err)
	}
	f.admitter.refuse["doc-1"] = []string{"raptor"}
	if code, err := f.parse(t); code != common.CodeDataError || !errors.Is(err, forkrun.ErrNotAdmitted) {
		t.Fatalf("Parse = %v, %v; want doc-1's refusal", code, err)
	}
	var task entity.IngestionTask
	if err := dao.DB.Where("id = ?", "it-doc-2").First(&task).Error; err != nil || task.Status != common.CREATED {
		t.Fatalf("queued task = %+v, %v; want it CREATED", task, err)
	}
}
