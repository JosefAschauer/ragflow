//go:build manual

package forkrun

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"ragflow/internal/entity"
	"ragflow/internal/visioncanonical"
)

// recordIn is the indexed run's exact scope: its document, dataset and
// tenant rows, the tenant's default models (its owner user_tenant row,
// dao.TenantDefaultModels) and its run identity, read from the lab's SQL
// (Gate D6 plan v3.1, self-consistency oracle).
type recordIn struct {
	Doc                          entity.Document
	KB                           entity.Knowledgebase
	Tenant                       entity.Tenant
	Defaults                     entity.UserTenant
	TaskID, Generation           string
	ParserConfig, KbParserConfig map[string]any
	Source                       string
}

// recordedRange is what one range sent to the index stage and to storage.
type recordedRange struct {
	LedgerID string            `json:"ledger_id"`
	FromPage int64             `json:"from_page"`
	ToPage   int64             `json:"to_page"`
	Chunks   []json.RawMessage `json:"chunks"`
	Objects  []recordedObject  `json:"objects"`
	indexed  bool
}

type recordedObject struct {
	Bucket string `json:"bucket"`
	Key    string `json:"key"`
	Size   int    `json:"size"`
	SHA256 string `json:"sha256"`
}

// recordingSidecar runs plan and canonical through the real sidecar and
// records what the index stage would receive, without indexing.
type recordingSidecar struct {
	inner  *ProcessSidecar
	ranges []recordedRange
}

func (s *recordingSidecar) Plan(ctx context.Context, request visioncanonical.PlanRequest) (*visioncanonical.PlanResult, error) {
	return s.inner.Plan(ctx, request)
}

func (s *recordingSidecar) Canonical(ctx context.Context, request []byte, expected visioncanonical.Expected, workdir string) (*visioncanonical.Result, error) {
	return s.inner.Canonical(ctx, request, expected, workdir)
}

func (s *recordingSidecar) Index(_ context.Context, request visioncanonical.IndexRequest, attempt IndexAttempt) (*visioncanonical.IndexResult, error) {
	for i := range s.ranges {
		if s.ranges[i].LedgerID == attempt.TaskID {
			s.ranges[i].Chunks = request.Chunks
			s.ranges[i].indexed = true
		}
	}
	n := int64(len(request.Chunks))
	return &visioncanonical.IndexResult{ChunkCount: n, TokenCount: 0, VectorSize: 1,
		Accounting: visioncanonical.IndexAccounting{ChunkCount: n}}, nil
}

// recordingStore serves the scope and records ledger rows and object puts; it
// never touches the lab's SQL rows or storage.
type recordingStore struct {
	in      recordIn
	sidecar *recordingSidecar
	source  []byte
}

func (s *recordingStore) Profile(context.Context, string) (*entity.ForkDatasetProfile, error) {
	return &entity.ForkDatasetProfile{KbID: s.in.KB.ID, Profile: entity.ForkProfileV1, ParserConfig: s.in.KbParserConfig}, nil
}

// ProfileSnapshot is Profile at vision generation 0, the generation of every
// recorded document.
func (s *recordingStore) ProfileSnapshot(ctx context.Context, kbID string) (*entity.ForkDatasetProfile, int32, error) {
	profile, err := s.Profile(ctx, kbID)
	return profile, 0, err
}
func (s *recordingStore) TenantDefaults(context.Context, string) (*entity.UserTenant, error) {
	defaults := s.in.Defaults
	return &defaults, nil
}
func (s *recordingStore) DocumentConfig(context.Context, string) (*entity.ForkDocumentConfig, error) {
	return &entity.ForkDocumentConfig{DocID: s.in.Doc.ID, KbID: s.in.KB.ID, ParserConfig: s.in.ParserConfig}, nil
}
func (s *recordingStore) Ledger(context.Context, string) ([]*entity.Task, error) { return nil, nil }
func (s *recordingStore) PurgeOpen(context.Context, string) (bool, error)        { return false, nil }
func (s *recordingStore) CreateLedger(_ context.Context, rows []*entity.Task) error {
	for _, row := range rows {
		s.sidecar.ranges = append(s.sidecar.ranges, recordedRange{LedgerID: row.ID, FromPage: row.FromPage, ToPage: row.ToPage})
	}
	return nil
}
func (s *recordingStore) CompleteRange(context.Context, string) error { return nil }
func (s *recordingStore) RecordObject(context.Context, string, string, string, string, string) error {
	return nil
}

// PutObject records an object under the range being processed: objects are
// stored in a range's canonical stage, before that range is indexed.
func (s *recordingStore) PutObject(_ context.Context, bucket, key string, data []byte) error {
	sum := sha256.Sum256(data)
	for i := range s.sidecar.ranges {
		if !s.sidecar.ranges[i].indexed {
			s.sidecar.ranges[i].Objects = append(s.sidecar.ranges[i].Objects,
				recordedObject{Bucket: bucket, Key: key, Size: len(data), SHA256: hex.EncodeToString(sum[:])})
			return nil
		}
	}
	return fmt.Errorf("object %s/%s stored after every range was indexed", bucket, key)
}
func (s *recordingStore) GetObject(context.Context, string, string) ([]byte, error) {
	return nil, errors.New("the recording runs no vision step")
}
func (s *recordingStore) VisionSettings(context.Context, string) (map[string]string, error) {
	return nil, errors.New("the recording runs no vision step")
}
func (s *recordingStore) SettingsGeneration(context.Context, string) (int64, error) { return 0, nil }
func (s *recordingStore) RecordVisionSettings(context.Context, string, int64, map[string]string) error {
	return errors.New("the recording runs no vision step")
}
func (s *recordingStore) SourceBytes(context.Context, *entity.Document) ([]byte, error) {
	return s.source, nil
}
func (s *recordingStore) ObjectInventory(context.Context, string) ([][2]string, error) {
	return nil, nil
}
func (s *recordingStore) ObjectExists(context.Context, string, string) (bool, error) {
	return false, nil
}
func (s *recordingStore) DocumentStatus(context.Context, string) (string, error) {
	if s.in.Doc.Status == nil {
		return "1", nil
	}
	return *s.in.Doc.Status, nil
}

type noPurge struct{}

func (noPurge) PurgeDocument(context.Context, string, string, string) error { return nil }

type recordModels struct{}

func (recordModels) EmbeddingConfig(context.Context, string, string) (visioncanonical.IndexModelConfig, error) {
	return visioncanonical.IndexModelConfig{LLMFactory: "HuggingFace", LLMName: "recording", ModelType: "embedding", APIBase: "http://none:1", MaxTokens: 1}, nil
}

func (recordModels) VisionConfig(context.Context, string, string) (visioncanonical.VisionModelConfig, error) {
	return visioncanonical.VisionModelConfig{}, errors.New("the recording runs no vision step")
}

func (recordModels) Image2TextConfig(context.Context, string, string) (visioncanonical.ChatModelConfig, error) {
	return visioncanonical.ChatModelConfig{}, errors.New("the recording has no VLM model")
}

func (recordModels) ImageDefaultConfig(context.Context, string, *string, string) (visioncanonical.ChatModelConfig, error) {
	return visioncanonical.ChatModelConfig{}, errors.New("the recording has no image model")
}

func (recordModels) ChatConfig(context.Context, string, string) (visioncanonical.ChatModelConfig, error) {
	return visioncanonical.ChatModelConfig{}, errors.New("the recording runs no chat model")
}

// TestManualRecordTheIndexedRun reproduces an indexed lab run's plan and
// canonical calls through the real sidecar with the run's exact scope, twice,
// and writes what each range sent to the index stage and to storage. The Gate
// D6 audit compares the recordings with each other (determinism) and with the
// lab's Qdrant points and MinIO objects (self-consistency). Environment:
// FORKRUN_SIDECAR_PYTHON, FORKRUN_SIDECAR_DIR (with manifest.json),
// FORKRUN_RECORD_IN (recordIn JSON), FORKRUN_RECORD_OUT (directory), and optionally
// FORKRUN_SIDECAR_ENV (space-separated NAME=VALUE pairs: the sidecar's whole environment).
func TestManualRecordTheIndexedRun(t *testing.T) {
	python, dir, inPath, out := os.Getenv("FORKRUN_SIDECAR_PYTHON"), os.Getenv("FORKRUN_SIDECAR_DIR"),
		os.Getenv("FORKRUN_RECORD_IN"), os.Getenv("FORKRUN_RECORD_OUT")
	if python == "" || dir == "" || inPath == "" || out == "" {
		t.Fatal("FORKRUN_SIDECAR_PYTHON, FORKRUN_SIDECAR_DIR, FORKRUN_RECORD_IN and FORKRUN_RECORD_OUT are required")
	}
	raw, err := os.ReadFile(inPath)
	if err != nil {
		t.Fatal(err)
	}
	var in recordIn
	if err := json.Unmarshal(raw, &in); err != nil {
		t.Fatal(err)
	}
	source, err := os.ReadFile(in.Source)
	if err != nil {
		t.Fatal(err)
	}
	manifest, err := os.ReadFile(filepath.Join(dir, "manifest.json"))
	if err != nil {
		t.Fatal(err)
	}
	var head struct {
		SourceHead string `json:"source_head"`
	}
	if err := json.Unmarshal(manifest, &head); err != nil {
		t.Fatal(err)
	}
	sum := sha256.Sum256(manifest)
	for run := 1; run <= 2; run++ {
		sidecar := &recordingSidecar{inner: &ProcessSidecar{Admission: permissiveAdmission(), Command: visioncanonical.Command{Executable: python,
			Args: []string{"-B", filepath.Join(dir, "canonical.py")}, Dir: dir, Env: strings.Fields(os.Getenv("FORKRUN_SIDECAR_ENV"))},
			Limits: ProcessLimits()}}
		runner := &Runner{Sidecar: sidecar, Store: &recordingStore{in: in, sidecar: sidecar, source: source}, Purger: noPurge{},
			Models: recordModels{}, EmbeddingBatchSize: 16, DocBulkSize: 4, QdrantTextSparse: productionTextSparse,
			Provenance: visioncanonical.Provenance{ForkCommit: head.SourceHead, ManifestSHA256: hex.EncodeToString(sum[:])}}
		if in.Doc.Size != int64(len(source)) {
			t.Fatalf("source has %d bytes, the document row %d", len(source), in.Doc.Size)
		}
		generation := in.Generation
		doc, kb, tenant := in.Doc, in.KB, in.Tenant
		_, err := runner.Run(context.Background(), Input{
			Task:   &entity.IngestionTask{ID: in.TaskID, DocumentID: doc.ID, DatasetID: kb.ID, PipelineLogID: &generation},
			Doc:    &doc,
			KB:     &kb,
			Tenant: &tenant,
		}, nil)
		if err != nil {
			t.Fatalf("run %d: %v", run, err)
		}
		data, _ := json.MarshalIndent(sidecar.ranges, "", " ")
		if err := os.WriteFile(filepath.Join(out, fmt.Sprintf("record-%d.json", run)), data, 0o644); err != nil {
			t.Fatal(err)
		}
	}
}
