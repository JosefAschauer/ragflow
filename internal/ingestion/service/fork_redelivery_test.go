package service

import (
	"context"
	"errors"
	"os"
	"sync"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/ingestion/testutil"
	documentpkg "ragflow/internal/service/document"
	"ragflow/internal/storage"
	"ragflow/internal/visioncanonical"

	"gorm.io/gorm"
	"gorm.io/gorm/schema"
)

// redeliverySidecar replays the recorded fork result for every range. ranges
// overrides the planned ranges (a non-nil empty slice plans none) and credit
// makes the document a TOC document: every range's index step reports the TOC
// chunk and credit the fork's insert_toc_chunk makes (+1 chunk, 0 tokens).
// enrichment is the plan's enrichment verdict; onIndex runs in every index
// step and onPlan in every plan call, before it answers.
type redeliverySidecar struct {
	canonical  *visioncanonical.Result
	planned    int
	ranges     []visioncanonical.PlanRange
	credit     bool
	enrichment visioncanonical.PlanEnrichment
	onIndex    func()
	onPlan     func(ctx context.Context)
}

// roomySignal is a child-admission signal with room for anything: the test
// sidecars' own calls take nothing, Run's R4 check and its run-end wake use
// it.
type roomySignal struct{}

func (roomySignal) Read() (forkrun.MemReading, error) {
	return forkrun.MemReading{Limit: 1 << 50, Used: 1 << 20, TmpAvail: 1 << 40, Tasks: 1, HostAvail: 1 << 50}, nil
}

var (
	testAdmissionOnce sync.Once
	testAdmissionVal  *forkrun.ChildAdmission
)

// testAdmission is the one child admission the test sidecars share.
func testAdmission() *forkrun.ChildAdmission {
	testAdmissionOnce.Do(func() {
		a, err := forkrun.NewChildAdmission(roomySignal{}, 10*time.Millisecond, time.Second)
		if err != nil {
			panic(err)
		}
		testAdmissionVal = a
	})
	return testAdmissionVal
}

func (s *redeliverySidecar) ChildAdmission() *forkrun.ChildAdmission { return testAdmission() }

func (s *redeliverySidecar) Plan(ctx context.Context, _ visioncanonical.PlanRequest) (*visioncanonical.PlanResult, error) {
	s.planned++
	if s.onPlan != nil {
		s.onPlan(ctx)
	}
	ranges := s.ranges
	if ranges == nil {
		ranges = []visioncanonical.PlanRange{{FromPage: 0, ToPage: 12, Digest: "0123456789abcdef"}, {FromPage: 12, ToPage: 20, Digest: "fedcba9876543210"}}
	}
	return &visioncanonical.PlanResult{QueueSuffix: "common", Refused: []string{}, Ranges: ranges, TOC: s.credit, Enrichment: s.enrichment}, nil
}

func (s *redeliverySidecar) Canonical(context.Context, []byte, visioncanonical.Expected, string) (*visioncanonical.Result, error) {
	return s.canonical, nil
}

func (s *redeliverySidecar) Index(_ context.Context, request visioncanonical.IndexRequest, _ forkrun.IndexAttempt) (*visioncanonical.IndexResult, error) {
	if s.onIndex != nil {
		s.onIndex()
	}
	n := int64(len(request.Chunks))
	result := &visioncanonical.IndexResult{ChunkCount: n, TokenCount: 4 * n, VectorSize: 2048,
		Accounting: visioncanonical.IndexAccounting{TokenCount: 4 * n, ChunkCount: n}}
	if s.credit {
		zero := int64(0)
		result.CacheErrors = &zero
		result.TOC = &visioncanonical.IndexTOC{ID: "0123456789abcdef", ChunkNum: 1}
		result.Credit = map[string]visioncanonical.CreditTotals{"toc": {ChunkNum: 1}}
	}
	return result, nil
}

// ledgerPurger removes the run's ledger, enrichment, decision and inventory
// rows, as forkrun.EnginePurger does last, and records how many range ledger
// rows it found.
type ledgerPurger struct {
	db    *gorm.DB
	found []int64
}

func (p *ledgerPurger) PurgeDocument(ctx context.Context, _, _, docID string) error {
	var n int64
	if err := p.db.WithContext(ctx).Model(&entity.Task{}).Where("doc_id = ? AND task_type = ''", docID).Count(&n).Error; err != nil {
		return err
	}
	p.found = append(p.found, n)
	if err := p.db.WithContext(ctx).Where("doc_id = ?", docID).Delete(&entity.ForkObjectInventory{}).Error; err != nil {
		return err
	}
	if err := p.db.WithContext(ctx).Where("doc_id = ?", docID).Delete(&entity.ForkEnrichmentDecision{}).Error; err != nil {
		return err
	}
	return p.db.WithContext(ctx).Where("doc_id = ? AND task_type IN ?", docID, []string{"", forkrun.EnrichmentTaskType}).Delete(&entity.Task{}).Error
}

type redeliveryModels struct{}

func (redeliveryModels) EmbeddingConfig(context.Context, string, string) (visioncanonical.IndexModelConfig, error) {
	return visioncanonical.IndexModelConfig{LLMFactory: "HuggingFace", LLMName: "m", ModelType: "embedding", APIBase: "http://egress:1", MaxTokens: 1}, nil
}

func (redeliveryModels) VisionConfig(context.Context, string, string) (visioncanonical.VisionModelConfig, error) {
	return visioncanonical.VisionModelConfig{}, errors.New("the redelivery fixture has no vision model")
}

func (redeliveryModels) Image2TextConfig(_ context.Context, _, id string) (visioncanonical.ChatModelConfig, error) {
	return visioncanonical.ChatModelConfig{Ref: id, LLMFactory: "OpenRouter", LLMName: "vlm-model", ModelType: visioncanonical.VLMModelType,
		APIBase: "https://api.cloud.example/v1", MaxTokens: 8192}, nil
}

func (redeliveryModels) ImageDefaultConfig(context.Context, string, *string, string) (visioncanonical.ChatModelConfig, error) {
	return visioncanonical.ChatModelConfig{}, errors.New("the redelivery fixture has no image model")
}

func (redeliveryModels) ChatConfig(_ context.Context, _, ref string) (visioncanonical.ChatModelConfig, error) {
	return visioncanonical.ChatModelConfig{Ref: ref, LLMFactory: "OpenAI-API-Compatible", LLMName: "chat-model", ModelType: visioncanonical.ChatModelType,
		APIBase: "https://api.cloud.example/v1", MaxTokens: 16384}, nil
}

// redeliveryCache is the LLM cache a TOC document needs; the fake sidecar never reads it.
type redeliveryCache struct{}

func (redeliveryCache) Get(context.Context, string) (string, error)              { return "", nil }
func (redeliveryCache) Set(context.Context, string, string, time.Duration) error { return nil }

// countingDocStateSvc applies counts with the real document service and keeps
// metadata in memory (the metadata store is the doc engine).
type countingDocStateSvc struct {
	lockingDocStateSvc
}

func (countingDocStateSvc) ApplyDocCounts(ctx context.Context, docID, kbID string, chunkNum, tokenNum int, duration float64) error {
	return documentpkg.NewDocumentService().ApplyDocCounts(ctx, docID, kbID, chunkNum, tokenNum, duration)
}

// recordedForkResult is forkrun's recorded Docling result, validated against
// the expectation it was recorded under (its provenance included).
func recordedForkResult(t *testing.T) *visioncanonical.Result {
	t.Helper()
	raw, err := os.ReadFile("../forkrun/testdata/fork_canonical_docling_outline.json")
	if err != nil {
		t.Fatal(err)
	}
	result, err := visioncanonical.ValidateResult(raw, visioncanonical.Expected{
		RequestID:    "pin-docling_outline",
		Scope:        visioncanonical.Scope{TenantID: "trial-tenant", KBID: "trial-kb", DocID: "docling_outline", Generation: "pin"},
		SourceSHA256: "a6ddce95158f9da3fc86e7d69646c686ed38569fd3bbcd6b2df21b2495adb68d",
		Provenance: visioncanonical.Provenance{ForkCommit: "2d3c63ea42b5af9d77ff2f73c1a30854a5b4ffae",
			ManifestSHA256: "e7050632f5620965066563704023567804ed6ee5788dc5b3bf21d33b3bf8ca12"},
		FreshDocument: true,
	}, forkrun.SidecarLimits(time.Minute))
	if err != nil {
		t.Fatalf("validate recorded result: %v", err)
	}
	return result
}

const redeliveryBaseChunks, redeliveryBaseTokens = 5, 50

// redeliveryFixture is a fork-profile document queued for its first run beside
// another document that gives the knowledge base a non-zero baseline.
type redeliveryFixture struct {
	db       *gorm.DB
	ingestor *Ingestor
	purger   *ledgerPurger
	kbID     string
	docID    string
	taskID   string
}

func newRedeliveryFixture(t *testing.T, sidecar *redeliverySidecar) *redeliveryFixture {
	t.Helper()
	db := testutil.SetupTestDB(t)
	t.Cleanup(testutil.ReplaceDBForTest(t, db))
	_, kbID, docID, taskID := testutil.SeedTestData(t, db, testutil.WithTenantID("trial-tenant"), testutil.WithKBID("trial-kb"),
		testutil.WithDocID("docling_outline"), testutil.WithTaskID("task-1"))
	source := []byte("%PDF-fixture")
	other := "other.pdf"
	for _, step := range []func() error{
		func() error {
			return db.Create(&entity.ForkDatasetProfile{KbID: kbID, Profile: entity.ForkProfileV1}).Error
		},
		func() error {
			return db.Model(&entity.Document{}).Where("id = ?", docID).Update("size", len(source)).Error
		},
		func() error {
			return db.Create(&entity.Document{ID: "doc-other", KbID: kbID, Name: &other, ParserID: "naive", Type: "pdf",
				ParserConfig: entity.JSONMap{}, ChunkNum: redeliveryBaseChunks, TokenNum: redeliveryBaseTokens}).Error
		},
		func() error {
			return db.Model(&entity.Knowledgebase{}).Where("id = ?", kbID).
				Updates(map[string]any{"doc_num": 2, "chunk_num": redeliveryBaseChunks, "token_num": redeliveryBaseTokens}).Error
		},
		func() error {
			return db.Model(&entity.IngestionTask{}).Where("id = ?", taskID).Update("status", common.SCHEDULED).Error
		},
	} {
		if err := step(); err != nil {
			t.Fatal(err)
		}
	}
	objects := storage.NewMemoryStorage()
	if err := objects.Put(t.Context(), kbID, "doc_store/"+docID, source); err != nil {
		t.Fatal(err)
	}
	useRunLocks(t, func(string, string) (forkrun.Lock, error) { return fakeForkLock{acquire: true, renew: true}, nil })

	purger := &ledgerPurger{db: db}
	ingestor := newUnitIngestor("test-redelivery", 1, []string{"pdf"})
	ingestor.fork = &forkrun.Runner{Sidecar: sidecar, Purger: purger, Models: redeliveryModels{},
		Store: forkrun.SQLStore{DB: dao.DB, Objects: objects, SourceAddress: func(_ context.Context, doc *entity.Document) (string, string, error) {
			return doc.KbID, *doc.Location, nil
		}},
		EmbeddingBatchSize: 16, DocBulkSize: 4, ChatMode: "stub", ImageMode: "stub", ChatStubURL: "http://chat-stub:8080",
		LLMCache: redeliveryCache{},
		// The current vendor's provenance (vision_sidecar/manifest.json).
		Provenance: visioncanonical.Provenance{ForkCommit: "d0cfeec3800d8eb0a584a7ab3424deb4bb0b8ccb",
			ManifestSHA256: "2b505a549674094e20db97bb4ec00ffaba81f13536f845b49f5be3ea7946a8a6"}}
	ingestor.docState = &docStateUpdater{docSvc: &countingDocStateSvc{}}
	return &redeliveryFixture{db: db, ingestor: ingestor, purger: purger, kbID: kbID, docID: docID, taskID: taskID}
}

// TestForkRedeliveryAfterCountsDoesNotDoubleCount pins the double-count window
// (Gate D6 scenario 7a, rebase invariants L16 and L24): a worker that dies
// after the run applied the document's counts and before completeTask leaves
// the task RUNNING; the redelivered run takes the counts back out of the
// knowledge base, purges the first run's ledger, runs again and applies its
// counts once. The knowledge base keeps a non-zero baseline from another
// document, so a double subtraction or a double addition both show. The index
// step of a TOC document reports one TOC chunk per range with the credit the fork
// makes (invariant 170, +1 chunk and 0 tokens): Go counts those chunks in the
// absolute counts of the run and has no chunk_credit column, so a redelivery
// neither adds the TOC chunks twice nor loses them.
func TestForkRedeliveryAfterCountsDoesNotDoubleCount(t *testing.T) {
	for name, tocChunks := range map[string]int{"without a TOC": 0, "with a TOC chunk per range": 2} {
		t.Run(name, func(t *testing.T) {
			sidecar := &redeliverySidecar{canonical: recordedForkResult(t), credit: tocChunks > 0}
			f := newRedeliveryFixture(t, sidecar)
			runRedelivery(t, f, sidecar, tocChunks)
		})
	}
}

func runRedelivery(t *testing.T, f *redeliveryFixture, sidecar *redeliverySidecar, tocChunks int) {
	t.Helper()
	db, ingestor, purger := f.db, f.ingestor, f.purger
	kbID, docID, taskID := f.kbID, f.docID, f.taskID
	const baseChunks, baseTokens = redeliveryBaseChunks, redeliveryBaseTokens
	counts := func() (doc, kb entity.Document) {
		t.Helper()
		var k entity.Knowledgebase
		if err := db.First(&doc, "id = ?", docID).Error; err != nil {
			t.Fatal(err)
		}
		if err := db.First(&k, "id = ?", kbID).Error; err != nil {
			t.Fatal(err)
		}
		return doc, entity.Document{ChunkNum: k.ChunkNum, TokenNum: k.TokenNum}
	}
	completedRanges := func() int64 {
		var n int64
		if err := db.Model(&entity.Task{}).Where("doc_id = ? AND task_type = '' AND progress = 1", docID).Count(&n).Error; err != nil {
			t.Fatal(err)
		}
		return n
	}

	first := &fakeTaskHandle{msg: common.TaskMessage{TaskID: taskID, TaskType: common.TaskTypeIngestionTask}}
	ingestor.handleAndExecute(first)
	doc, kb := counts()
	n, tokens := doc.ChunkNum, doc.TokenNum
	if first.acks.Load() != 1 || n == 0 || kb.ChunkNum != baseChunks+n || kb.TokenNum != baseTokens+tokens || completedRanges() != 2 {
		t.Fatalf("first run: acks=%d doc=%d/%d kb=%d/%d ranges=%d", first.acks.Load(), n, tokens, kb.ChunkNum, kb.TokenNum, completedRanges())
	}

	// Absolute counts: the run's accounting totals (two ranges of six rows, four
	// tokens each) plus the TOC chunk of each range that reported one, and no
	// tokens for it.
	if n != int64(12+tocChunks) || tokens != 48 {
		t.Fatalf("document counts %d/%d, want the accounting totals %d/48", n, tokens, 12+tocChunks)
	}

	// The worker died after the counts were applied and before completeTask.
	if err := db.Model(&entity.IngestionTask{}).Where("id = ?", taskID).Update("status", common.RUNNING).Error; err != nil {
		t.Fatal(err)
	}
	redelivered := &fakeTaskHandle{msg: common.TaskMessage{TaskID: taskID, TaskType: common.TaskTypeIngestionTask}}
	ingestor.handleAndExecute(redelivered)

	doc, kb = counts()
	if sidecar.planned != 2 || len(purger.found) != 1 || purger.found[0] != 2 || completedRanges() != 2 || redelivered.acks.Load() != 1 {
		t.Fatalf("second pass: planned=%d purged ledgers=%v ranges=%d acks=%d; want a second full run after purging the first ledger",
			sidecar.planned, purger.found, completedRanges(), redelivered.acks.Load())
	}
	if doc.ChunkNum != n || doc.TokenNum != tokens || kb.ChunkNum != baseChunks+n || kb.TokenNum != baseTokens+tokens {
		t.Fatalf("after redelivery doc=%d/%d kb=%d/%d; want doc %d/%d and kb %d/%d (one application)",
			doc.ChunkNum, doc.TokenNum, kb.ChunkNum, kb.TokenNum, n, tokens, baseChunks+n, baseTokens+tokens)
	}
}

// TestForkRunWithNoParseTaskFailsLikeTheFork pins the zero-range document
// (invariant 170): the fork resets the document's counts to zero and fails it
// with "Nothing to parse"; Go fails the task (upstream's failed-run state, with
// the same text as the terminal event), writes no ledger row and moves the
// knowledge base by the same delta.
func TestForkRunWithNoParseTaskFailsLikeTheFork(t *testing.T) {
	sidecar := &redeliverySidecar{canonical: recordedForkResult(t), ranges: []visioncanonical.PlanRange{}}
	f := newRedeliveryFixture(t, sidecar)
	// A previous run left counts on the document, as a rerun finds it.
	if err := f.db.Model(&entity.Document{}).Where("id = ?", f.docID).Updates(map[string]any{"chunk_num": 3, "token_num": 30}).Error; err != nil {
		t.Fatal(err)
	}
	if err := f.db.Model(&entity.Knowledgebase{}).Where("id = ?", f.kbID).
		Updates(map[string]any{"chunk_num": redeliveryBaseChunks + 3, "token_num": redeliveryBaseTokens + 30}).Error; err != nil {
		t.Fatal(err)
	}
	ledgerRows := func() int64 {
		var n int64
		if err := f.db.Model(&entity.Task{}).Where("doc_id = ?", f.docID).Count(&n).Error; err != nil {
			t.Fatal(err)
		}
		return n
	}
	before := ledgerRows()
	handle := &fakeTaskHandle{msg: common.TaskMessage{TaskID: f.taskID, TaskType: common.TaskTypeIngestionTask}}
	f.ingestor.handleAndExecute(handle)

	var task entity.IngestionTask
	if err := f.db.First(&task, "id = ?", f.taskID).Error; err != nil {
		t.Fatal(err)
	}
	var doc entity.Document
	if err := f.db.First(&doc, "id = ?", f.docID).Error; err != nil {
		t.Fatal(err)
	}
	if handle.acks.Load() != 1 || task.Status != common.FAILED || ledgerRows() != before || sidecar.planned != 1 {
		t.Fatalf("acks=%d task status=%v task rows %d (was %d) planned=%d; want a settled failed task and no new task row",
			handle.acks.Load(), task.Status, ledgerRows(), before, sidecar.planned)
	}
	events, err := dao.NewIngestionTaskLogDAO().ListLogsByPipelineLogID(t.Context(), f.db, *task.PipelineLogID)
	if err != nil {
		t.Fatal(err)
	}
	var terminal []string
	for _, event := range events {
		if event.EventType == dao.EventTypeTerminal {
			terminal = append(terminal, event.Message)
		}
	}
	if want := "Task failed: " + forkrun.ErrNothingToParse.Error(); len(terminal) != 1 || terminal[0] != want {
		t.Fatalf("terminal events = %q, want exactly %q", terminal, want)
	}
	var kb entity.Knowledgebase
	if err := f.db.First(&kb, "id = ?", f.kbID).Error; err != nil {
		t.Fatal(err)
	}
	// reset_chunk_counts(doc, 0, 0): the run start (L16) took the document's counts
	// out of the knowledge base, back to the other document's baseline.
	if doc.ChunkNum != 0 || doc.TokenNum != 0 || kb.ChunkNum != redeliveryBaseChunks || kb.TokenNum != redeliveryBaseTokens {
		t.Fatalf("counts after a zero-range run: doc %d/%d kb %d/%d; want doc 0/0 and kb %d/%d",
			doc.ChunkNum, doc.TokenNum, kb.ChunkNum, kb.TokenNum, redeliveryBaseChunks, redeliveryBaseTokens)
	}
}

// TestGoTaskTableHasNoChunkCredit pins that Go keeps no per-phase chunk credit
// (invariant 170 adds task.chunk_credit on the Python side only): Go applies
// absolute counts per run (ApplyDocCounts, redelivery test above), so neither
// the entity nor the migrated table carries the column.
func TestGoTaskTableHasNoChunkCredit(t *testing.T) {
	db := testutil.SetupTestDB(t)
	if db.Migrator().HasColumn(&entity.Task{}, "chunk_credit") {
		t.Fatal("the Go task table has a chunk_credit column; Go applies absolute counts and must not mirror the fork's credit ledger")
	}
	parsed, err := schema.Parse(&entity.Task{}, &sync.Map{}, schema.NamingStrategy{})
	if err != nil {
		t.Fatal(err)
	}
	if field := parsed.LookUpField("chunk_credit"); field != nil {
		t.Fatalf("entity.Task declares %s", field.Name)
	}
}
