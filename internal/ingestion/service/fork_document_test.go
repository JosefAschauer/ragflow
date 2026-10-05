package service

import (
	"context"
	"errors"
	"reflect"
	"strings"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	taskpkg "ragflow/internal/ingestion/task"
	"ragflow/internal/ingestion/testutil"
	"ragflow/internal/visioncanonical"
)

// lockingDocStateSvc is a document-state service that serialises like the real
// one and keeps the metadata the finalizer writes.
type lockingDocStateSvc struct {
	stubDocStateSvc
	locked bool
}

func (s *lockingDocStateSvc) WithDocumentMetadataLock(ctx context.Context, docID string, fn func(context.Context) error) error {
	s.locked = true
	defer func() { s.locked = false }()
	return fn(ctx)
}

func (s *lockingDocStateSvc) SetDocumentMetadata(ctx context.Context, docID string, meta map[string]any) error {
	if !s.locked {
		panic("metadata written outside the document metadata lock")
	}
	s.metaData = meta
	return nil
}

// TestForkRunOutlineReachesDocumentMetadata pins L7/L19: a fork run's folded
// outline delta reaches the document through upstream's document-state
// finalizer, under the metadata lock, next to the stored system fields; the
// counts are the run's absolute counts.
func TestForkRunOutlineReachesDocumentMetadata(t *testing.T) {
	outline := []any{
		map[string]any{"title": "Introduction", "level": 1},
		map[string]any{"title": "Method", "level": 1},
		map[string]any{"title": "Results", "level": 1},
	}
	name := "outline-fixture.pdf"
	begin := time.Now().Add(-3 * time.Second)
	taskCtx := &taskpkg.TaskContext{Doc: entity.Document{ID: "docling_outline", KbID: "trial-kb", Name: &name, ProcessBeginAt: &begin}}
	result := forkPipelineResult(taskCtx, &forkrun.Output{ChunkCount: 6, TokenCount: 24, Metadata: map[string]any{"outline": outline}}, time.Now())
	if result.ChunkCount != 6 || result.TokenConsumption != 24 || result.Duration < 3 || result.DocName != name || result.CompiledVariants != nil {
		t.Fatalf("pipeline result = %+v", result)
	}

	svc := &lockingDocStateSvc{stubDocStateSvc: stubDocStateSvc{metaData: map[string]any{"_version": float64(3), "author": "stored"}}}
	(&docStateUpdater{docSvc: svc}).apply(t.Context(), result)
	got, ok := svc.metaData["outline"].([]any)
	if !ok || len(got) != 3 {
		t.Fatalf("outline = %#v", svc.metaData["outline"])
	}
	titles := make([]any, 0, 3)
	for _, entry := range got {
		titles = append(titles, entry.(map[string]any)["title"])
	}
	if !reflect.DeepEqual(titles, []any{"Introduction", "Method", "Results"}) {
		t.Fatalf("titles = %v", titles)
	}
	if svc.metaData["_version"] != float64(3) || svc.metaData["author"] != "stored" {
		t.Fatalf("stored fields lost: %#v", svc.metaData)
	}
}

// refusingSidecar stands in for the sidecar's plan mode: it reports a stage the
// Go lifecycle does not admit, which only the fork runner turns into an error.
type refusingSidecar struct{ planned int }

func (s *refusingSidecar) Plan(context.Context, visioncanonical.PlanRequest) (*visioncanonical.PlanResult, error) {
	s.planned++
	return &visioncanonical.PlanResult{Ranges: []visioncanonical.PlanRange{}, Refused: []string{"vision"}, QueueSuffix: "common"}, nil
}
func (s *refusingSidecar) Canonical(context.Context, []byte, visioncanonical.Expected) (*visioncanonical.Result, error) {
	return nil, errors.New("not reached")
}
func (s *refusingSidecar) Index(context.Context, visioncanonical.IndexRequest, forkrun.IndexAttempt) (*visioncanonical.IndexResult, error) {
	return nil, errors.New("not reached")
}

type sourceStore struct{ forkrun.SQLStore }

func (sourceStore) SourceBytes(context.Context, *entity.Document) ([]byte, error) {
	return []byte("%PDF"), nil
}

// TestDefaultRunDocumentTaskRoutesForkProfileDatasets pins L19: a dataset with
// the fork profile runs the fork runner (never the canvas pipeline), and a
// custom pipeline in such a dataset is refused.
func TestDefaultRunDocumentTaskRoutesForkProfileDatasets(t *testing.T) {
	db := testutil.SetupTestDB(t)
	t.Cleanup(testutil.ReplaceDBForTest(t, db))
	_, kbID, docID, taskID := testutil.SeedTestData(t, db, testutil.WithTenantID("tenant-1"), testutil.WithKBID("kb-1"),
		testutil.WithDocID("doc-1"), testutil.WithTaskID("task-1"))
	if err := db.Create(&entity.ForkDatasetProfile{KbID: kbID, Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Model(&entity.Document{}).Where("id = ?", docID).Update("size", len("%PDF")).Error; err != nil {
		t.Fatal(err)
	}
	sidecar := &refusingSidecar{}
	ingestor := newUnitIngestor("test", 1, []string{"pdf"})
	ingestor.fork = &forkrun.Runner{Sidecar: sidecar, Store: sourceStore{forkrun.SQLStore{DB: db}}}
	logID := "log-1"
	task := &entity.IngestionTask{ID: taskID, DocumentID: docID, DatasetID: kbID, Status: common.RUNNING, PipelineLogID: &logID}

	err := ingestor.defaultRunDocumentTask(context.Background(), task)
	if !errors.Is(err, forkrun.ErrNotAdmitted) || sidecar.planned != 1 {
		t.Fatalf("err = %v, plans = %d; want the fork runner's refusal", err, sidecar.planned)
	}

	if err := db.Model(&entity.Document{}).Where("id = ?", docID).Update("pipeline_id", "canvas-1").Error; err != nil {
		t.Fatal(err)
	}
	err = ingestor.defaultRunDocumentTask(context.Background(), task)
	if err == nil || !strings.Contains(err.Error(), "custom pipelines are refused") || sidecar.planned != 1 {
		t.Fatalf("canvas pipeline in a fork dataset: err = %v, plans = %d", err, sidecar.planned)
	}
}
