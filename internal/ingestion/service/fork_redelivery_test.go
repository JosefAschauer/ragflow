package service

import (
	"context"
	"errors"
	"os"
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
)

// redeliverySidecar replays the recorded fork result for every range.
type redeliverySidecar struct {
	canonical *visioncanonical.Result
	planned   int
}

func (s *redeliverySidecar) Plan(context.Context, visioncanonical.PlanRequest) (*visioncanonical.PlanResult, error) {
	s.planned++
	return &visioncanonical.PlanResult{QueueSuffix: "common", Refused: []string{}, Ranges: []visioncanonical.PlanRange{
		{FromPage: 0, ToPage: 12, Digest: "0123456789abcdef"}, {FromPage: 12, ToPage: 20, Digest: "fedcba9876543210"}}}, nil
}

func (s *redeliverySidecar) Canonical(context.Context, []byte, visioncanonical.Expected) (*visioncanonical.Result, error) {
	return s.canonical, nil
}

func (s *redeliverySidecar) Index(_ context.Context, request visioncanonical.IndexRequest, _ forkrun.IndexAttempt) (*visioncanonical.IndexResult, error) {
	n := int64(len(request.Chunks))
	return &visioncanonical.IndexResult{ChunkCount: n, TokenCount: 4 * n, VectorSize: 2048,
		Accounting: visioncanonical.IndexAccounting{TokenCount: 4 * n, ChunkCount: n}}, nil
}

// ledgerPurger removes the run's ledger and inventory rows, as
// forkrun.EnginePurger does last, and records how many ledger rows it found.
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
	return p.db.WithContext(ctx).Where("doc_id = ? AND task_type = ''", docID).Delete(&entity.Task{}).Error
}

type redeliveryModels struct{}

func (redeliveryModels) EmbeddingConfig(context.Context, string, string) (visioncanonical.IndexModelConfig, error) {
	return visioncanonical.IndexModelConfig{LLMFactory: "HuggingFace", LLMName: "m", ModelType: "embedding", APIBase: "http://egress:1", MaxTokens: 1}, nil
}

func (redeliveryModels) VisionConfig(context.Context, string, string) (visioncanonical.VisionModelConfig, error) {
	return visioncanonical.VisionModelConfig{}, errors.New("the redelivery fixture has no vision model")
}

// countingDocStateSvc applies counts with the real document service and keeps
// metadata in memory (the metadata store is the doc engine).
type countingDocStateSvc struct {
	lockingDocStateSvc
}

func (countingDocStateSvc) ApplyDocCounts(ctx context.Context, docID, kbID string, chunkNum, tokenNum int, duration float64) error {
	return documentpkg.NewDocumentService().ApplyDocCounts(ctx, docID, kbID, chunkNum, tokenNum, duration)
}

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
		Provenance: visioncanonical.Provenance{ForkCommit: "3ce39fb67e231f572526e019041b60dc4eddc273",
			ManifestSHA256: "900d5a67046f6918b975284e493d313d15088378efaf4d4ea585174777a49e11"},
		FreshDocument: true,
	}, forkrun.SidecarLimits(time.Minute))
	if err != nil {
		t.Fatalf("validate recorded result: %v", err)
	}
	return result
}

// TestForkRedeliveryAfterCountsDoesNotDoubleCount pins the double-count window
// (Gate D6 scenario 7a, rebase invariants L16 and L24): a worker that dies
// after the run applied the document's counts and before completeTask leaves
// the task RUNNING; the redelivered run takes the counts back out of the
// knowledge base, purges the first run's ledger, runs again and applies its
// counts once. The knowledge base keeps a non-zero baseline from another
// document, so a double subtraction or a double addition both show.
func TestForkRedeliveryAfterCountsDoesNotDoubleCount(t *testing.T) {
	db := testutil.SetupTestDB(t)
	t.Cleanup(testutil.ReplaceDBForTest(t, db))
	_, kbID, docID, taskID := testutil.SeedTestData(t, db, testutil.WithTenantID("trial-tenant"), testutil.WithKBID("trial-kb"),
		testutil.WithDocID("docling_outline"), testutil.WithTaskID("task-1"))
	source := []byte("%PDF-fixture")
	const baseChunks, baseTokens = 5, 50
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
				ParserConfig: entity.JSONMap{}, ChunkNum: baseChunks, TokenNum: baseTokens}).Error
		},
		func() error {
			return db.Model(&entity.Knowledgebase{}).Where("id = ?", kbID).
				Updates(map[string]any{"doc_num": 2, "chunk_num": baseChunks, "token_num": baseTokens}).Error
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

	sidecar := &redeliverySidecar{canonical: recordedForkResult(t)}
	purger := &ledgerPurger{db: db}
	ingestor := newUnitIngestor("test-redelivery", 1, []string{"pdf"})
	ingestor.fork = &forkrun.Runner{Sidecar: sidecar, Purger: purger, Models: redeliveryModels{},
		Store: forkrun.SQLStore{DB: dao.DB, Objects: objects, SourceAddress: func(_ context.Context, doc *entity.Document) (string, string, error) {
			return doc.KbID, *doc.Location, nil
		}},
		EmbeddingBatchSize: 16, DocBulkSize: 4,
		Provenance: visioncanonical.Provenance{ForkCommit: "3ce39fb67e231f572526e019041b60dc4eddc273",
			ManifestSHA256: "900d5a67046f6918b975284e493d313d15088378efaf4d4ea585174777a49e11"}}
	ingestor.docState = &docStateUpdater{docSvc: &countingDocStateSvc{}}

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
