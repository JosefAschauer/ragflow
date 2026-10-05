package service

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"

	agentruntime "ragflow/internal/agent/runtime"
	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/engine/kvrocks"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkindex"
	"ragflow/internal/ingestion/forkrun"
	pipelinepkg "ragflow/internal/ingestion/pipeline"
	taskpkg "ragflow/internal/ingestion/task"
	"ragflow/internal/server"
	servicepkg "ragflow/internal/service"
	documentpkg "ragflow/internal/service/document"
	"ragflow/internal/storage"
	"ragflow/internal/visioncanonical"
)

// Fork sidecar bounds. Sources follow the fork's DOC_MAXIMUM_SIZE
// (MAX_CONTENT_LENGTH, 128 MiB); budgets follow canonical_bootstrap.BUDGETS (the
// fork's own build_chunks and task timeouts) with margin for process start and
// teardown, so the sidecar's own deadline always fires first.
const (
	forkMaxSource       = 128 << 20
	forkMaxRequest      = (forkMaxSource+2)/3*4 + 8<<20 // base64 source plus the envelope, as canonical.py MAX_INPUT
	forkCanonicalBudget = 80*time.Minute + time.Minute
	forkIndexBudget     = 3*time.Hour + time.Minute
	forkPlanBudget      = 150*time.Second + 20*time.Second
)

func forkLimits(timeout time.Duration) visioncanonical.Limits {
	return visioncanonical.Limits{MaxRequestBytes: forkMaxRequest, MaxResultBytes: 64 << 20, MaxSourceBytes: forkMaxSource,
		MaxObjectBytes: 32 << 20, MaxTotalObjectBytes: 64 << 20, MaxChunks: 10000, MaxObjects: 2048,
		MaxIdentifierBytes: 255, MaxJSONDepth: 64, MaxNumberBytes: 4300, MaxStderrBytes: 64 << 10, Timeout: timeout}
}

// forkProfileOf returns the dataset's fork profile, or nil (rebase invariant L18).
func forkProfileOf(ctx context.Context, kbID string) (*entity.ForkDatasetProfile, error) {
	return dao.NewForkProfileDAO().Get(ctx, dao.DB, kbID)
}

// forkRunner builds the fork-profile runner once from the server
// configuration (rebase invariants L19-L21, L24).
func (e *Ingestor) forkRunner() (*forkrun.Runner, error) {
	e.forkOnce.Do(func() {
		if e.fork != nil {
			return
		}
		e.fork, e.forkErr = newForkRunner()
	})
	return e.fork, e.forkErr
}

func newForkRunner() (*forkrun.Runner, error) {
	cfg := server.GetConfig()
	if cfg == nil || !cfg.GetForkSidecarConfig().Enabled() {
		return nil, errors.New("fork profile: fork_sidecar is not configured")
	}
	sidecar := cfg.GetForkSidecarConfig()
	manifest, err := os.ReadFile(filepath.Join(sidecar.Dir, "manifest.json"))
	if err != nil {
		return nil, fmt.Errorf("fork profile: read sidecar manifest: %w", err)
	}
	var head struct {
		SourceHead string `json:"source_head"`
	}
	if err := json.Unmarshal(manifest, &head); err != nil || head.SourceHead == "" {
		return nil, errors.New("fork profile: sidecar manifest has no source_head")
	}
	sum := sha256.Sum256(manifest)
	objects := storage.GetStorageFactory().GetStorage()
	docEngine := engine.Get()
	if objects == nil || docEngine == nil {
		return nil, errors.New("fork profile: object storage and the document engine are required")
	}
	qdrant := cfg.GetQdrantConfig()
	documents := documentpkg.NewDocumentService()
	return &forkrun.Runner{
		Sidecar: &forkrun.ProcessSidecar{
			Command: visioncanonical.Command{Executable: sidecar.Python, Args: []string{"-B", filepath.Join(sidecar.Dir, "canonical.py")},
				Env: sidecar.Env, Dir: sidecar.Dir},
			Limits:     forkrun.Limits{Plan: forkLimits(forkPlanBudget), Canonical: forkLimits(forkCanonicalBudget), Index: forkLimits(forkIndexBudget)},
			QdrantURL:  qdrant.Endpoint(),
			HTTPClient: &http.Client{Timeout: 120 * time.Second},
			State:      forkindex.SQLStateStore{DB: dao.DB, DAO: dao.NewSystemSettingsDAO()},
			Tasks:      forkindex.SQLTaskCheckpoint{DB: dao.DB, DAO: dao.NewTaskDAO()},
			RemoveObj: func(ctx context.Context, bucket, key string) error {
				return objects.Remove(ctx, bucket, key)
			},
			CollectionLock: func(collection string) forkrun.Lock {
				// Contention waits up to a whole index call instead of failing the
				// document (the lock covers the call; D5 narrows it to schema steps).
				return kvrocks.Get().NewLock("forkindex_"+collection, "", 5*time.Minute, forkIndexBudget)
			},
			LockTTL: 5 * time.Minute, LockRenewEvery: time.Minute, StopTimeout: 150 * time.Second,
		},
		Store:              forkrun.SQLStore{DB: dao.DB, Objects: objects, SourceAddress: documents.GetDocumentStorageAddress},
		Purger:             forkrun.EnginePurger{DB: dao.DB, Engine: docEngine, Objects: objects},
		Models:             forkModels{},
		Provenance:         visioncanonical.Provenance{ForkCommit: head.SourceHead, ManifestSHA256: hex.EncodeToString(sum[:])},
		EmbeddingBatchSize: 16,
		DocBulkSize:        4,
	}, nil
}

// forkModels maps upstream's resolved embedding model to the fork's
// model_config. A configured API key fails closed: the sidecar receives no
// credential yet (the lab's local Jina takes none).
type forkModels struct{}

func (forkModels) EmbeddingConfig(ctx context.Context, tenantID, embdID string) (visioncanonical.IndexModelConfig, error) {
	target, err := servicepkg.NewModelSolver().ResolveModelConfig(ctx, tenantID, entity.ModelTypeEmbedding, embdID)
	if err != nil {
		return visioncanonical.IndexModelConfig{}, err
	}
	if target.APIConfig == nil || target.APIConfig.BaseURL == nil || *target.APIConfig.BaseURL == "" {
		return visioncanonical.IndexModelConfig{}, fmt.Errorf("embedding model %s has no base URL", embdID)
	}
	if target.APIConfig.ApiKey != nil && strings.TrimSpace(*target.APIConfig.ApiKey) != "" {
		return visioncanonical.IndexModelConfig{}, fmt.Errorf("embedding model %s has an API key; the fork sidecar takes none yet", embdID)
	}
	return visioncanonical.IndexModelConfig{LLMFactory: target.ProviderName, LLMName: target.ModelName, ModelType: "embedding",
		APIBase: *target.APIConfig.BaseURL, MaxTokens: target.MaxTokens}, nil
}

// forkProgress forwards run progress to the task's progress sink.
type forkProgress struct {
	sink   *progressSink
	taskID string
	docID  string
}

func (p forkProgress) Total(ctx context.Context, steps int) {
	p.sink.OnComponentTotal(ctx, p.taskID, steps)
}

func (p forkProgress) Step(ctx context.Context, name, message string) {
	p.sink.OnComponentProgress(ctx, pipelinepkg.ProgressEvent{TaskID: p.taskID, DocumentID: p.docID, Component: name,
		Message: message, Phase: int(agentruntime.PhaseExit)})
}

// runForkDocument runs a fork-profile document. Claim, lease, cancel polling,
// terminal status, pipeline log and ack stay upstream; the result reaches the
// document through upstream's docState.apply (rebase invariant L19).
func (e *Ingestor) runForkDocument(ctx context.Context, ingestionTask *entity.IngestionTask, docTaskCtx *taskpkg.TaskContext) error {
	if strings.TrimSpace(docTaskCtx.PipelineID) != "" {
		return errors.New("fork profile: custom pipelines are refused in fork-profile datasets")
	}
	runner, err := e.forkRunner()
	if err != nil {
		return err
	}
	start := time.Now()
	pipelineLogID := ""
	if ingestionTask.PipelineLogID != nil {
		pipelineLogID = *ingestionTask.PipelineLogID
	}
	sink := newProgressSink(ctx, e.ingestionTaskSvc, pipelineLogID)
	defer sink.Close()
	sink.bindDocument(docTaskCtx.Doc.ID)
	out, err := runner.Run(ctx, forkrun.Input{Task: ingestionTask, Doc: &docTaskCtx.Doc, KB: &docTaskCtx.KB, Tenant: &docTaskCtx.Tenant},
		forkProgress{sink: sink, taskID: ingestionTask.ID, docID: docTaskCtx.Doc.ID})
	sink.Close()
	if err != nil {
		return err
	}
	result := forkPipelineResult(docTaskCtx, out, start)
	e.stagePendingCompileEvent(ingestionTask.ID, docTaskCtx.Tenant.ID, result)
	e.docState.apply(ctx, result)
	return nil
}

// forkPipelineResult is the run's contribution to upstream's document-state
// finalizer: absolute counts, the duration from process_begin_at and the
// folded document-metadata delta. There are no compile variants.
func forkPipelineResult(docTaskCtx *taskpkg.TaskContext, out *forkrun.Output, start time.Time) *taskpkg.PipelineResult {
	duration := time.Since(start).Seconds()
	if begin := docTaskCtx.Doc.ProcessBeginAt; begin != nil {
		duration = max(time.Since(*begin).Seconds(), 0)
	}
	docName := ""
	if docTaskCtx.Doc.Name != nil {
		docName = *docTaskCtx.Doc.Name
	}
	return &taskpkg.PipelineResult{DocID: docTaskCtx.Doc.ID, KbID: docTaskCtx.Doc.KbID, Metadata: out.Metadata,
		ChunkCount: out.ChunkCount, TokenConsumption: out.TokenCount, Duration: duration, DocName: docName}
}
