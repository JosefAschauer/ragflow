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
	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/engine/kvrocks"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode"
	"ragflow/internal/forkprofile"
	forkworker "ragflow/internal/forkquery/worker"
	"ragflow/internal/ingestion/forkindex"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/ingestion/knowledge_compile"
	pipelinepkg "ragflow/internal/ingestion/pipeline"
	taskpkg "ragflow/internal/ingestion/task"
	"ragflow/internal/server"
	"ragflow/internal/server/config"
	servicepkg "ragflow/internal/service"
	documentpkg "ragflow/internal/service/document"
	"ragflow/internal/storage"
	"ragflow/internal/visioncanonical"

	"gorm.io/gorm"
)

// forkProfileOf returns the dataset's fork profile, or nil (rebase invariant L18).
func forkProfileOf(ctx context.Context, kbID string) (*entity.ForkDatasetProfile, error) {
	return forkprofile.Of(ctx, dao.DB, kbID)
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
	if sidecar.ChatModel != config.ForkChatModelStub && sidecar.ChatModel != config.ForkChatModelCloud {
		return nil, fmt.Errorf("fork profile: fork_sidecar.chat_model %q is neither stub nor cloud", sidecar.ChatModel)
	}
	if sidecar.ImageModel != config.ForkChatModelStub && sidecar.ImageModel != config.ForkChatModelCloud {
		return nil, fmt.Errorf("fork profile: fork_sidecar.image_model %q is neither stub nor cloud", sidecar.ImageModel)
	}
	if sidecar.IndexSlots > forkrun.MaxSlots || sidecar.VisionSlots > forkrun.MaxSlots || sidecar.CanonicalLookaheadSlots > forkrun.MaxSlots {
		return nil, fmt.Errorf("fork profile: fork_sidecar.index_slots %d, vision_slots %d and canonical_lookahead_slots %d must not exceed %d",
			sidecar.IndexSlots, sidecar.VisionSlots, sidecar.CanonicalLookaheadSlots, forkrun.MaxSlots)
	}
	if sidecar.ChildSampleInterval <= 0 {
		return nil, errors.New("fork profile: fork_sidecar.child_sample_interval is required (the child admission's sampling cadence)")
	}
	// The child admission over the ingestor's own cgroup (rebase invariant
	// L26); its wake clock is the runner's lock renewal period.
	const lockTTL, lockRenewEvery = 5 * time.Minute, time.Minute
	admission, err := forkrun.NewCgroupAdmission("/sys/fs/cgroup", "/tmp", "/proc/meminfo", sidecar.ChildSampleInterval, lockRenewEvery)
	if err != nil {
		return nil, fmt.Errorf("fork profile: %w", err)
	}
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
	// max_tokens falls back to the catalog the vendored fork loads, not to the Go
	// server's provider catalog.
	catalog, err := forkrun.LoadFactoryCatalog(sidecar.Dir, manifest)
	if err != nil {
		return nil, err
	}
	identity, err := forkrun.EnrichmentCodeIdentity(sidecar.Dir, manifest)
	if err != nil {
		return nil, err
	}
	objects := storage.GetStorageFactory().GetStorage()
	docEngine := engine.Get()
	if objects == nil || docEngine == nil {
		return nil, errors.New("fork profile: object storage and the document engine are required")
	}
	qdrant := cfg.GetQdrantConfig()
	documents := documentpkg.NewDocumentService()
	process := &forkrun.ProcessSidecar{
		Command: visioncanonical.Command{Executable: sidecar.Python, Args: []string{"-B", filepath.Join(sidecar.Dir, "canonical.py")},
			Env: sidecar.Env, Dir: sidecar.Dir},
		Limits:     forkrun.ProcessLimits(),
		Admission:  admission,
		QdrantURL:  qdrant.Endpoint(),
		HTTPClient: &http.Client{Timeout: 120 * time.Second},
		State:      forkindex.SQLStateStore{DB: dao.DB, DAO: dao.NewSystemSettingsDAO()},
		Tasks:      forkindex.SQLTaskCheckpoint{DB: dao.DB, DAO: dao.NewTaskDAO()},
		RemoveObj: func(ctx context.Context, bucket, key string) error {
			return objects.Remove(ctx, bucket, key)
		},
		// One key of the tenant lock or the vision lease each; the slotted lock
		// bounds the wait (rebase invariant L26).
		CollectionLock: func(key string, wait time.Duration) forkrun.Lock {
			return kvrocks.Get().NewLock(key, "", 5*time.Minute, wait)
		},
		VisionLock: func(key string, wait time.Duration) forkrun.Lock {
			return kvrocks.Get().NewLock(key, "", 5*time.Minute, wait)
		},
		IndexSlots: sidecar.IndexSlots, VisionSlots: sidecar.VisionSlots,
		LockTTL: lockTTL, LockRenewEvery: lockRenewEvery, StopTimeout: 150 * time.Second,
	}
	return &forkrun.Runner{
		Sidecar:            process,
		Enricher:           process,
		Enrichment:         forkrun.EnrichmentRows{DB: dao.DB},
		EnrichmentIdentity: identity,
		VLMCallCap:         sidecar.EnrichmentVLMCallCap,
		Store:              forkrun.SQLStore{DB: dao.DB, Objects: objects, SourceAddress: documents.GetDocumentStorageAddress},
		Purger:             forkrun.EnginePurger{DB: dao.DB, Engine: docEngine, Objects: objects},
		Models:             NewForkModels(catalog),
		ChatMode:           sidecar.ChatModel,
		ImageMode:          sidecar.ImageModel,
		ChatStubURL:        sidecar.ChatStubURL,
		LLMCache:           kvrocksLLMCache{},
		Provenance:         visioncanonical.Provenance{ForkCommit: head.SourceHead, ManifestSHA256: hex.EncodeToString(sum[:])},
		EmbeddingBatchSize: 16,
		DocBulkSize:        4,
		QdrantTextSparse:   forkworker.QdrantSettings(sidecar.QdrantTextSparse),
		// The large-source gate, a single lock on one key, as the vision lease
		// (rebase invariant L26).
		LargeSourceLock: func(key string, wait time.Duration) forkrun.Lock {
			return kvrocks.Get().NewLock(key, "", 5*time.Minute, wait)
		},
		LockTTL: lockTTL, LockRenewEvery: lockRenewEvery,
		// One key of the look-ahead slotted lock, tried once (rebase invariant L26).
		CanonicalParallel: sidecar.CanonicalParallel, LookaheadSlots: sidecar.CanonicalLookaheadSlots,
		LookaheadLock: func(key string, wait time.Duration) forkrun.Lock {
			return kvrocks.Get().NewLock(key, "", 5*time.Minute, wait)
		},
		// The process's child budget, over every fork run of this ingestor.
		Children: forkrun.NewChildBudget(sidecar.CanonicalLookaheadChildren),
	}, nil
}

// NewForkModels returns the fork's model resolution over the vendored fork's
// factory catalog: the one forkrun.Models of the run (the ingestor) and of the
// re-parse admission (the API, rebase invariant L32).
func NewForkModels(catalog *forkrun.FactoryCatalog) forkrun.Models {
	return forkModels{vision: forkrun.VisionModelResolver{DB: dao.DB, CatalogMaxTokens: catalog.MaxTokens},
		chat: forkrun.ChatModelResolver{DB: dao.DB, CatalogMaxTokens: catalog.MaxTokens}}
}

// forkModels maps upstream's resolved embedding model to the fork's
// model_config. A configured API key fails closed: the sidecar receives no
// credential yet (the lab's local Jina takes none).
type forkModels struct {
	vision forkrun.VisionModelResolver
	chat   forkrun.ChatModelResolver
}

// ChatConfig resolves the tenant's llm_id as the fork's TOC build does; it never
// carries a credential.
func (m forkModels) ChatConfig(ctx context.Context, tenantID, ref string) (visioncanonical.ChatModelConfig, error) {
	return m.chat.ChatConfig(ctx, tenantID, ref)
}

// Image2TextConfig resolves the dataset's artifact_enrichment_vlm_model (a
// tenant_model id with the image2text bit) as the fork's
// get_model_config_by_id(tenant, IMAGE2TEXT, id) does; it never carries a
// credential.
func (m forkModels) Image2TextConfig(ctx context.Context, tenantID, id string) (visioncanonical.ChatModelConfig, error) {
	return m.chat.Image2TextConfig(ctx, tenantID, id)
}

// ImageDefaultConfig resolves the tenant's image default as the fork's figure
// description does (get_tenant_default_model_by_type(tenant, VISION)); it never
// carries a credential.
func (m forkModels) ImageDefaultConfig(ctx context.Context, tenantID string, tenantModelID *string, name string) (visioncanonical.ChatModelConfig, error) {
	return m.chat.ImageDefaultConfig(ctx, tenantID, tenantModelID, name)
}

// kvrocksLLMCache is the fork's shared LLM answer cache on Kvrocks (the lab's
// store; keys are namespaced by chat mode by the gateway).
type kvrocksLLMCache struct{}

func (kvrocksLLMCache) Get(ctx context.Context, key string) (string, error) {
	client := kvrocks.Get()
	if client == nil {
		return "", errors.New("fork profile: no Kvrocks client for the LLM cache")
	}
	return client.Get(ctx, key)
}

func (kvrocksLLMCache) Set(ctx context.Context, key, value string, ttl time.Duration) error {
	client := kvrocks.Get()
	if client == nil || !client.Set(ctx, key, value, ttl) {
		return errors.New("fork profile: LLM cache write failed")
	}
	return nil
}

// VisionConfig resolves the dataset's vision_retrieval_id through the
// provider-instance tables, as the fork does; it never carries a credential.
func (m forkModels) VisionConfig(ctx context.Context, tenantID, ref string) (visioncanonical.VisionModelConfig, error) {
	return m.vision.VisionConfig(ctx, tenantID, ref)
}

func (forkModels) EmbeddingConfig(ctx context.Context, tenantID, embdID string) (visioncanonical.IndexModelConfig, error) {
	target, err := servicepkg.NewModelFactory().ResolveForkIndexModel(ctx, tenantID, entity.ModelTypeEmbedding, embdID)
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
		APIBase: *target.APIConfig.BaseURL, MaxTokens: target.ContextLength}, nil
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
// document through upstream's docState.apply (rebase invariant L19). The
// runner refuses a custom pipeline first (forkrun.refuseCustomPipeline). A
// successful run leaves the vision generation it wrote its output in for the
// DONE gate (pendingVisionStamp); a run that reported none fails.
func (e *Ingestor) runForkDocument(ctx context.Context, ingestionTask *entity.IngestionTask, docTaskCtx *taskpkg.TaskContext) error {
	e.clearPendingVisionStamp(ingestionTask.ID)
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
	stamp, err := runStamp(out)
	if err != nil {
		return err
	}
	e.createEnrichmentRow(ctx, ingestionTask, docTaskCtx.Doc.ID, out, stamp)
	// The fork's metadata writes are replayed by the run itself, with the fork's
	// rule per writer (P-PARSERS T2 D4); upstream's merge is not used for them.
	if err := replayForkMetadata(ctx, e.docState.docSvc, docTaskCtx.Doc.ID, out.MetadataWrites); err != nil {
		common.Warn(fmt.Sprintf("failed to replay fork document metadata: %v", err))
	}
	// The post-run compile writes on the compile store and fills this delivery's
	// attempt record before each write, so a failure, a stop or a panic past this
	// point can discard exactly what the attempt wrote. Every fork delivery has
	// a slot (the handler opens it after the claim): a missing one is a defect,
	// and the document then settles without compile variants.
	compiled := taskpkg.ForkCompileResult{}
	if slot := e.forkCompileSlotOf(ingestionTask.ID); slot == nil {
		common.Warn(fmt.Sprintf("COMPILE-NO-SLOT: task %s document %s has no compile slot; skipping its compile", ingestionTask.ID, docTaskCtx.Doc.ID))
	} else {
		compiled, err = forkCompileDocument(ctx, taskpkg.ForkCompileInput{DB: dao.DB, Source: engine.Get(),
			Compile: engine.CompileStore(engine.Get()), Tenant: &docTaskCtx.Tenant, KB: &docTaskCtx.KB, Doc: &docTaskCtx.Doc}, &slot.rec)
		if err != nil {
			return err
		}
		if compiled.CompileErr != nil {
			common.Warn(fmt.Sprintf("COMPILE-FAILED: task %s document %s: %v", ingestionTask.ID, docTaskCtx.Doc.ID, compiled.CompileErr))
			e.discardForkCompileDetached(ctx, ingestionTask.ID)
			compiled = taskpkg.ForkCompileResult{}
		}
	}
	result := forkPipelineResult(docTaskCtx, out, start)
	result.CompiledVariants, result.CompiledTaskTypes = compiled.Variants, compiled.TaskTypes
	e.stagePendingCompileEvent(ingestionTask.ID, docTaskCtx.Tenant.ID, result)
	if err := e.docState.apply(ctx, result); err != nil {
		return err
	}
	e.setPendingVisionStamp(ingestionTask.ID, stamp)
	return nil
}

// forkPipelineResult is the run's contribution to upstream's document-state
// finalizer: absolute counts and the duration from process_begin_at. The
// document metadata is the run's own (replayForkMetadata). The compile variants
// are the caller's (runForkDocument sets them after the post-run compile).
func forkPipelineResult(docTaskCtx *taskpkg.TaskContext, out *forkrun.Output, start time.Time) *taskpkg.PipelineResult {
	duration := time.Since(start).Seconds()
	if begin := docTaskCtx.Doc.ProcessBeginAt; begin != nil {
		duration = max(time.Since(*begin).Seconds(), 0)
	}
	docName := ""
	if docTaskCtx.Doc.Name != nil {
		docName = *docTaskCtx.Doc.Name
	}
	return &taskpkg.PipelineResult{DocID: docTaskCtx.Doc.ID, KbID: docTaskCtx.Doc.KbID,
		ChunkCount: out.ChunkCount, TokenConsumption: out.TokenCount, Duration: duration, DocName: docName}
}

// forkCompileDocument is the post-run compile; a variable so that the pins
// replace it with a recording fake.
var forkCompileDocument = taskpkg.CompileForkDocument

// forkCompileDeleter removes compiled rows by id on the compile store: the
// discard and the stale delete go through it. A variable so that the pins
// observe the deletes (the global engine can be installed only under the
// integration tag).
var forkCompileDeleter = func(ctx context.Context, tenantID, kbID string, ids []string) error {
	return taskpkg.DeleteForkCompileIDs(ctx, engine.CompileStore(engine.Get()), tenantID, kbID, ids)
}

// forkCompileDiscardTimeout bounds the discard and the stale delete, which run
// on a context detached from the task's.
const forkCompileDiscardTimeout = 5 * time.Second

// forkCompileSlot is one delivery's compile state: leaseCtx is the run lease's
// context (cancelled by a lost lease or a root cancel, never by a user stop)
// and rec what the delivery's compile attempted to write.
type forkCompileSlot struct {
	leaseCtx context.Context
	rec      taskpkg.ForkCompileRecord
}

// openForkCompileSlot creates the delivery's slot for taskID, replacing any
// existing entry (with the lease lost, a newer delivery owns the task), and
// returns the close that removes the entry only while it is still this slot.
func (e *Ingestor) openForkCompileSlot(taskID string, leaseCtx context.Context) (closeSlot func()) {
	slot := &forkCompileSlot{leaseCtx: leaseCtx}
	e.forkCompileMu.Lock()
	if e.forkCompileSlots == nil {
		e.forkCompileSlots = make(map[string]*forkCompileSlot)
	}
	e.forkCompileSlots[taskID] = slot
	e.forkCompileMu.Unlock()
	return func() {
		e.forkCompileMu.Lock()
		defer e.forkCompileMu.Unlock()
		if e.forkCompileSlots[taskID] == slot {
			delete(e.forkCompileSlots, taskID)
		}
	}
}

func (e *Ingestor) forkCompileSlotOf(taskID string) *forkCompileSlot {
	e.forkCompileMu.Lock()
	defer e.forkCompileMu.Unlock()
	return e.forkCompileSlots[taskID]
}

// discardForkCompileDetached deletes the rows this delivery's compile attempt
// added (NewIDs) and resets its record. Nothing of the document's earlier
// generation is touched. It does nothing without a slot or recorded ids, and
// when the slot's lease context is done: a lost lease or a root cancel means a
// newer delivery may own the document, so the rows stay for it.
func (e *Ingestor) discardForkCompileDetached(ctx context.Context, taskID string) {
	slot := e.forkCompileSlotOf(taskID)
	if slot == nil || len(slot.rec.NewIDs) == 0 {
		return
	}
	if err := slot.leaseCtx.Err(); err != nil {
		common.Warn(fmt.Sprintf("DISCARD-SKIPPED: task %s: the run lease context is done (%v); leaving %d compiled rows for the redelivery", taskID, err, len(slot.rec.NewIDs)))
		return
	}
	rec := slot.rec
	slot.rec = taskpkg.ForkCompileRecord{}
	dctx, cancel := context.WithTimeout(context.WithoutCancel(ctx), forkCompileDiscardTimeout)
	defer cancel()
	if err := forkCompileDeleter(dctx, rec.TenantID, rec.KbID, rec.NewIDs); err != nil {
		common.Warn(fmt.Sprintf("DISCARD-FAILED: task %s dataset %s: %v", taskID, rec.KbID, err))
	}
}

// keepForkCompileRows hands the attempt's rows to the DONE generation: once the
// task has settled DONE they are the document's current rows, so a later panic
// in the settle path must not discard them. StaleIDs stay for the K11 delete.
func (e *Ingestor) keepForkCompileRows(taskID string) {
	if slot := e.forkCompileSlotOf(taskID); slot != nil {
		slot.rec.NewIDs = nil
	}
}

// deleteForkCompileStale deletes the rows of the document's earlier generation
// that the finished compile did not rewrite (StaleIDs), after the task settled
// DONE. The completion's event committed with COMPLETED first; on a successful
// non-empty delete the caller enqueues the D, C pair that re-scopes the document
// to the rows left (enqueueStaleRepair, design B2 (b')), and the worker notify
// waits for both. It runs under the discard's fence; a failure leaves the stale
// rows searchable. It returns true only when StaleIDs was non-empty and the
// delete succeeded: no slot, nothing to delete, a skipped delete and a failed
// delete all return false.
func (e *Ingestor) deleteForkCompileStale(ctx context.Context, taskID string) bool {
	slot := e.forkCompileSlotOf(taskID)
	if slot == nil || len(slot.rec.StaleIDs) == 0 {
		return false
	}
	if err := slot.leaseCtx.Err(); err != nil {
		common.Warn(fmt.Sprintf("STALE-DELETE-SKIPPED: task %s: the run lease context is done (%v)", taskID, err))
		return false
	}
	rec := slot.rec
	slot.rec.StaleIDs = nil
	dctx, cancel := context.WithTimeout(context.WithoutCancel(ctx), forkCompileDiscardTimeout)
	defer cancel()
	if err := forkCompileDeleter(dctx, rec.TenantID, rec.KbID, rec.StaleIDs); err != nil {
		common.Warn(fmt.Sprintf("STALE-DELETE-FAILED: task %s dataset %s: %v", taskID, rec.KbID, err))
		return false
	}
	return true
}

// staleRepairTimeout bounds the stale repair pair's transaction. It is above the
// lab's 50 s lock wait, so MySQL answers first; the stale delete it repairs is
// itself detached from the task's context.
const staleRepairTimeout = 60 * time.Second

// enqueueStaleRepair enqueues the document's D, C pair after a successful stale
// delete: the delete removed rows the committed doc_completed's consumer would
// otherwise still read, so D strips the document's contribution and C
// rebuilds it from the rows left (design B2 (b')). It is OnlyIfScheduled (the
// completion's EnsureScheduled created the row) and NoRearm (a failed dataset
// stays failed). The transaction holds nothing else. A failure is logged and
// never fails the run; the returned after, never nil, wakes the workers once
// the pair committed.
func (e *Ingestor) enqueueStaleRepair(ctx context.Context, task *entity.IngestionTask, event pendingDocumentCompileEvent) func() {
	rctx, cancel := context.WithTimeout(context.WithoutCancel(ctx), staleRepairTimeout)
	defer cancel()
	after := func() {}
	err := dao.DB.WithContext(rctx).Transaction(func(tx *gorm.DB) error {
		var err error
		after, err = knowledge_compile.EnqueueTx(tx, event.tenantID, task.DatasetID, []knowledge_compile.BacklogEntry{
			{DocID: task.DocumentID, EventType: string(knowledge_compile.EventTypeDeleted)},
			{DocID: task.DocumentID, EventType: string(knowledge_compile.EventTypeCompleted), Variants: event.variants, TaskTypes: event.taskTypes},
		}, knowledge_compile.EnqueueOptions{OnlyIfScheduled: true, NoRearm: true})
		return err
	})
	if err != nil {
		common.Warn(fmt.Sprintf("STALE-REPAIR-FAILED: task %s dataset %s: %v", task.ID, task.DatasetID, err))
		return func() {}
	}
	return after
}

// forkSweepInterval paces the purge sweep for fork-profile documents (rebase
// invariant L24) and the enrichment marker pass; tests shorten it.
var forkSweepInterval = 30 * time.Second

// leaseForkRun takes the per-document run lease for a fork-profile document.
// It returns the context the run must use, derived from parent (cancelled
// with a lease-lost cause when the lease may have expired), and its release.
// forkrun.ErrLeaseUnavailable means another delivery or a purge holds the
// lease; any other error means the lease could not be checked. Other datasets
// run unleased on parent.
func (e *Ingestor) leaseForkRun(parent context.Context, task *entity.IngestionTask) (context.Context, func(), error) {
	if dao.DB == nil {
		return parent, func() {}, nil
	}
	profile, err := forkProfileOf(parent, task.DatasetID)
	if err != nil {
		return nil, nil, fmt.Errorf("read fork profile: %w", err)
	}
	if profile == nil {
		return parent, func() {}, nil
	}
	return forkrun.HoldRunLease(parent, task.DocumentID, fmt.Sprintf("%s:%s:%d", e.id, task.ID, time.Now().UnixNano()))
}

// startForkSweeps starts the fork's purge and visual-graph sweeps; both read
// fork tables, so off fork mode neither starts.
func (e *Ingestor) startForkSweeps() {
	if !forkmode.Enabled() {
		return
	}
	e.startForkPurgeSweep()
	e.startForkVisualGraphSweep()
}

// startForkPurgeSweep purges fork-profile documents whose run ended FAILED or
// STOPPED and left ledger rows, at startup and then periodically: the fork
// marks such a document failed first and purges it at settle
// (_purge_document_chunks), never leaving a partial index searchable. It also
// re-runs every purge that failed after it opened (a purge-open row), so the
// dataset's visual-graph builds are unblocked. Each pass then sweeps the
// enrichment rows (sweepForkEnrichment) and the STOPPING tasks of fork-profile
// datasets (sweepForkStoppingTasks).
func (e *Ingestor) startForkPurgeSweep() {
	db := dao.DB
	if db == nil {
		return
	}
	e.forkSweepWg.Add(1)
	go func() {
		defer e.forkSweepWg.Done()
		e.sweepForkPurges(db)
		e.sweepForkEnrichment(db)
		e.sweepForkStoppingTasks(db)
		ticker := time.NewTicker(forkSweepInterval)
		defer ticker.Stop()
		for {
			select {
			case <-e.ctx.Done():
				return
			case <-ticker.C:
				e.sweepForkPurges(db)
				e.sweepForkEnrichment(db)
				e.sweepForkStoppingTasks(db)
			}
		}
	}()
}

// sweepForkStoppingTasks finalizes the STOPPING tasks of fork-profile datasets
// under their documents' run leases (finalizeStoppingTask). The startup pass
// skips a task whose lease is held, and a crashed holder's lease outlives it
// for up to forkrun.RunLeaseTTL, so without this pass such a task would stay
// STOPPING when no delivery comes.
func (e *Ingestor) sweepForkStoppingTasks(db *gorm.DB) {
	if e.ingestionTaskSvc == nil {
		return
	}
	var tasks []*entity.IngestionTask
	err := db.WithContext(e.ctx).
		Where("status = ? AND dataset_id IN (SELECT kb_id FROM fork_dataset_profile)", common.STOPPING).
		Order("create_time ASC").Find(&tasks).Error
	if err != nil {
		if !errors.Is(err, context.Canceled) {
			common.Warn(fmt.Sprintf("fork stopping sweep: %v", err))
		}
		return
	}
	for _, task := range tasks {
		if e.ctx.Err() != nil {
			return
		}
		if err := e.finalizeStoppingTask(e.ctx, task); err != nil {
			common.Warn(fmt.Sprintf("fork stopping sweep: %v", err))
		}
	}
}

type forkPurgeCandidate struct {
	DocID, KbID, TenantID string
	ProcessDuration       float64
}

// forkPurgeCandidates returns the fork-profile documents to purge, optionally
// only docID: those with ledger rows and a FAILED or STOPPED ingestion task,
// and those with a purge-open row, whatever their ingestion tasks (VG design
// §10, §8 row 4). A successful purge, the run's own included, deletes the
// purge-open row, so a document parsed since is not selected again.
func forkPurgeCandidates(ctx context.Context, db *gorm.DB, docID string) ([]forkPurgeCandidate, error) {
	query := `SELECT d.id AS doc_id, d.kb_id AS kb_id, kb.tenant_id AS tenant_id, d.process_duration AS process_duration
		FROM document d
		JOIN knowledgebase kb ON kb.id = d.kb_id
		JOIN fork_dataset_profile p ON p.kb_id = d.kb_id
		WHERE ((EXISTS (SELECT 1 FROM task t WHERE t.doc_id = d.id AND t.task_type = '')
				AND EXISTS (SELECT 1 FROM ingestion_task it WHERE it.document_id = d.id AND it.status IN (?, ?)))
			OR EXISTS (SELECT 1 FROM task v WHERE v.doc_id = d.id AND v.task_type = ?))`
	args := []any{common.FAILED, common.STOPPED, dao.VisualGraphPurgingTaskType}
	if docID != "" {
		query += ` AND d.id = ?`
		args = append(args, docID)
	}
	var candidates []forkPurgeCandidate
	err := db.WithContext(ctx).Raw(query, args...).Scan(&candidates).Error
	return candidates, err
}

func (e *Ingestor) sweepForkPurges(db *gorm.DB) {
	candidates, err := forkPurgeCandidates(e.ctx, db, "")
	if err != nil {
		if !errors.Is(err, context.Canceled) {
			common.Warn(fmt.Sprintf("fork purge sweep: %v", err))
		}
		return
	}
	if len(candidates) == 0 {
		return
	}
	runner, err := e.forkRunner()
	if err != nil {
		common.Warn(fmt.Sprintf("fork purge sweep: %v", err))
		return
	}
	for _, c := range candidates {
		if err := e.purgeForkDocument(db, runner, c); err != nil && !errors.Is(err, forkrun.ErrLeaseUnavailable) {
			common.Warn(fmt.Sprintf("fork purge of document %s: %v (retried next sweep)", c.DocID, err))
		}
	}
}

// purgeForkDocument purges one document under its run lease. Under the lease
// it re-checks that the document is still a candidate, since a rerun may have
// completed since the sweep read it; then it zeroes the counters with the
// knowledge-base delta (ApplyDocCounts) before the purge removes the ledger,
// so a failed count update leaves the document a candidate for the next sweep.
func (e *Ingestor) purgeForkDocument(db *gorm.DB, runner *forkrun.Runner, c forkPurgeCandidate) error {
	held, release, err := forkrun.HoldRunLease(e.ctx, c.DocID, fmt.Sprintf("%s:sweep:%d", e.id, time.Now().UnixNano()))
	if err != nil {
		return err
	}
	defer release()
	current, err := forkPurgeCandidates(held, db, c.DocID)
	if err != nil {
		return err
	}
	if len(current) == 0 {
		return nil
	}
	c = current[0]
	if err := documentpkg.NewDocumentService().ApplyDocCounts(held, c.DocID, c.KbID, 0, 0, c.ProcessDuration); err != nil {
		return err
	}
	return runner.Purger.PurgeDocument(held, c.TenantID, c.KbID, c.DocID)
}
