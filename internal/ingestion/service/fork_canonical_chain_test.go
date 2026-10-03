package service

import (
	"context"
	"os"
	"reflect"
	"testing"
	"time"

	"ragflow/internal/entity"
	taskpkg "ragflow/internal/ingestion/task"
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

// TestForkCanonicalDoclingOutlineReachesDocumentMetadata runs the retained
// isolated-container Docling result (go_applier_20261003/result-go-docling1003.json)
// through Go validation, the fork canonical stage and the upstream document-state
// finalizer: the fork's outline lands next to stored system fields.
func TestForkCanonicalDoclingOutlineReachesDocumentMetadata(t *testing.T) {
	raw, err := os.ReadFile("testdata/fork_canonical_docling_outline.json")
	if err != nil {
		t.Fatal(err)
	}
	scope := visioncanonical.Scope{TenantID: "trial-tenant", KBID: "trial-kb", DocID: "docling_outline", Generation: "pin"}
	result, err := visioncanonical.ValidateResult(raw, visioncanonical.Expected{
		RequestID: "pin-docling_outline", Scope: scope,
		SourceSHA256:  "a6ddce95158f9da3fc86e7d69646c686ed38569fd3bbcd6b2df21b2495adb68d",
		Provenance:    visioncanonical.Provenance{ForkCommit: "3ce39fb67e231f572526e019041b60dc4eddc273", ManifestSHA256: "900d5a67046f6918b975284e493d313d15088378efaf4d4ea585174777a49e11"},
		FreshDocument: true,
	}, visioncanonical.Limits{MaxRequestBytes: 1 << 24, MaxResultBytes: 1 << 26, MaxSourceBytes: 1 << 24,
		MaxObjectBytes: 1 << 25, MaxTotalObjectBytes: 1 << 25, MaxChunks: 10000, MaxObjects: 2048,
		MaxIdentifierBytes: 255, MaxJSONDepth: 64, MaxNumberBytes: 4300, MaxStderrBytes: 4096, Timeout: time.Minute})
	if err != nil {
		t.Fatalf("validate retained result: %v", err)
	}
	name := "outline-fixture.pdf"
	taskCtx := &taskpkg.TaskContext{
		IngestionTask: &entity.IngestionTask{ID: "task-1", DocumentID: scope.DocID},
		Doc:           entity.Document{ID: scope.DocID, KbID: scope.KBID, Name: &name},
		KB:            entity.Knowledgebase{ID: scope.KBID, TenantID: scope.TenantID},
		Tenant:        entity.Tenant{ID: scope.TenantID},
	}
	stage, err := taskpkg.NewPipelineExecutor(taskCtx, "fork-canonical", 0)
	if err != nil {
		t.Fatal(err)
	}
	var rows int
	puts := 0
	stage.WithObjectPutFunc(func(context.Context, string, string, []byte) error { puts++; return nil }).
		WithInsertFunc(func(_ context.Context, chunks []map[string]any, _, _ string) ([]string, error) {
			rows += len(chunks)
			return nil, nil
		})
	pipelineResult, err := stage.ApplyForkCanonical(t.Context(), result, time.Now())
	if err != nil {
		t.Fatal(err)
	}
	if rows != 6 || puts != 6 || pipelineResult.ChunkCount != 6 {
		t.Fatalf("rows=%d puts=%d count=%d, want 6 each", rows, puts, pipelineResult.ChunkCount)
	}

	svc := &lockingDocStateSvc{stubDocStateSvc: stubDocStateSvc{metaData: map[string]any{"_version": float64(3), "author": "stored"}}}
	(&docStateUpdater{docSvc: svc}).apply(t.Context(), pipelineResult)
	outline, ok := svc.metaData["outline"].([]any)
	if !ok || len(outline) != 3 {
		t.Fatalf("outline = %#v", svc.metaData["outline"])
	}
	titles := make([]any, 0, 3)
	for _, entry := range outline {
		titles = append(titles, entry.(map[string]any)["title"])
	}
	if !reflect.DeepEqual(titles, []any{"Introduction", "Method", "Results"}) {
		t.Fatalf("titles = %v", titles)
	}
	if svc.metaData["_version"] != float64(3) || svc.metaData["author"] != "stored" {
		t.Fatalf("stored fields lost: %#v", svc.metaData)
	}
}
