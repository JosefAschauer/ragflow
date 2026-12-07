// Package forkrun runs one fork-profile document through the vendored fork's
// own parse path, with Go as the only durable mutation applier (rebase
// invariants L19–L21). The sidecar computes the parse-task split (plan mode),
// each range's canonical chunks and objects (canonical mode) and embeds and
// writes each range's points through the validating forkindex gateway (index
// mode). Go stores objects, writes the range ledger and folds the result into
// upstream's PipelineResult for docState.apply.
package forkrun

import (
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"

	"go.uber.org/zap"

	"ragflow/internal/common"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"
	"ragflow/internal/forkquery/worker"
	"ragflow/internal/ingestion/forkindex"
	"ragflow/internal/utility"
	"ragflow/internal/visioncanonical"
)

// ErrNothingToParse is the fork's verdict on a document it plans no parse task
// for (task_service.py queue_tasks, invariant 170). The text is the fork's
// progress_msg without its HH:MM:SS prefix, which the terminal event carries as
// its own timestamp.
var ErrNothingToParse = errors.New("Nothing to parse: the document has no readable pages or rows in the configured range.") //nolint:staticcheck // the fork's message, verbatim

// ErrNotAdmitted reports a document that needs a fork stage not yet ported to
// the Go lifecycle. The run fails closed; the message names the stages.
var ErrNotAdmitted = errors.New("fork profile: stage not admitted")

// Sidecar runs the three sidecar modes. The production implementation is
// ProcessSidecar; tests substitute recorded results. Canonical's workdir is
// the call's own Docling working directory (canonicalWorkdir), which the
// runner removes when the call returns.
type Sidecar interface {
	Plan(ctx context.Context, request visioncanonical.PlanRequest) (*visioncanonical.PlanResult, error)
	Canonical(ctx context.Context, request []byte, expected visioncanonical.Expected, workdir string) (*visioncanonical.Result, error)
	Index(ctx context.Context, request visioncanonical.IndexRequest, attempt IndexAttempt) (*visioncanonical.IndexResult, error)
}

// IndexAttempt is what the index stage may write for one range; the Indexer
// serves it through a forkindex gateway and fills GatewayURL.
type IndexAttempt struct {
	// TenantID is the tenant Collection is derived from (TenantCollection).
	TenantID                        string
	Collection, KBID, DocID, TaskID string
	DocEnabled                      bool
	// Status reads the document's status live when the fork's insert asks.
	Status  func(ctx context.Context) (string, error)
	Chunks  []json.RawMessage
	Objects [][2]string
	// Vision is nil for a range without vision.
	Vision *VisionAttempt
	// Chat is nil for a range that builds no TOC.
	Chat *ChatAttempt
	// SettingsGeneration is the dataset's settings generation the run read
	// with its configuration; CurrentGeneration reads the current one. The
	// index call compares them under the tenant lock (ErrSettingsChanged).
	SettingsGeneration int64
	CurrentGeneration  func(ctx context.Context) (int64, error)
	// VisionGeneration is the dataset's vision generation the run read with
	// SettingsGeneration (one statement, P-RC267 D2); Vision.Collection is of
	// this generation.
	VisionGeneration int32
}

// ChatAttempt is what the gateway admits of a range's TOC step: the tenant
// chat model (whose bare name binds the LLM cache key) and the shared cache's
// store, already namespaced by the chat mode inside the gateway.
type ChatAttempt struct {
	Model forkindex.ChatModel
	Get   func(ctx context.Context, key string) (string, error)
	Set   func(ctx context.Context, key, value string, ttl time.Duration) error
}

// LLMCache is the shared LLM answer cache (Kvrocks); a missing key reads as "".
type LLMCache interface {
	Get(ctx context.Context, key string) (string, error)
	Set(ctx context.Context, key, value string, ttl time.Duration) error
}

// VisionAttempt is what the gateway admits of a range's vision step: the
// dataset's vision collection, the range as the fork's task carries it (0-based
// from, so pages (FromPage, ToPage]), the create-time settings snapshot, the
// object store routes and the settings record. The range's canonical objects
// (IndexAttempt.Objects) are the objects the sidecar may read.
type VisionAttempt struct {
	Collection       string
	FromPage, ToPage int
	// PageUnits is whether the fork renders page units for the document
	// (pageUnits: PDF and VISUAL). Without them the range is the fork's
	// non-PDF sentinel and the vision step has region units only.
	PageUnits bool
	Settings  map[string]string
	// PutObject inventories the object and then stores it (idempotent per key);
	// GetObject reads one canonical object.
	PutObject func(ctx context.Context, bucket, key string, body []byte) error
	GetObject func(ctx context.Context, bucket, key string) ([]byte, error)
	// Recorded returns the dataset's recorded create-time settings (nil when
	// none) and Record stores a snapshot.
	Recorded func(ctx context.Context) (map[string]string, error)
	Record   func(ctx context.Context, snapshot map[string]string) error
}

// Store is the durable state the runner owns in SQL and object storage.
type Store interface {
	Profile(ctx context.Context, kbID string) (*entity.ForkDatasetProfile, error)
	// ProfileSnapshot is Profile with the dataset's vision generation, read in
	// the same statement as the profile's settings generation (P-RC267 D2):
	// the run start, the enrichment backfill and the visual-graph input read
	// it. No profile or no knowledgebase row is a nil profile.
	ProfileSnapshot(ctx context.Context, kbID string) (*entity.ForkDatasetProfile, int32, error)
	// TenantDefaults is the tenant's default models (dao.TenantDefaultModels).
	TenantDefaults(ctx context.Context, tenantID string) (*entity.UserTenant, error)
	DocumentConfig(ctx context.Context, docID string) (*entity.ForkDocumentConfig, error)
	// Ledger returns the document's existing range rows (a prior fork run).
	Ledger(ctx context.Context, docID string) ([]*entity.Task, error)
	// PurgeOpen reports whether the document has a purge-open row (a purge
	// that failed after it opened).
	PurgeOpen(ctx context.Context, docID string) (bool, error)
	CreateLedger(ctx context.Context, rows []*entity.Task) error
	CompleteRange(ctx context.Context, taskID string) error
	// RecordObject inventories an object before it is stored, so a purge can
	// always find it.
	RecordObject(ctx context.Context, docID, kbID, taskID, bucket, key string) error
	PutObject(ctx context.Context, bucket, key string, data []byte) error
	// GetObject reads a stored object (the range's canonical objects, for the
	// sidecar's vision step).
	GetObject(ctx context.Context, bucket, key string) ([]byte, error)
	// VisionSettings returns the dataset's recorded create-time vision settings
	// (nil when none were recorded) and RecordVisionSettings stores a snapshot
	// of a run that read the dataset's settings at settingsGeneration; a newer
	// generation is the verdict ErrSettingsChanged and nothing is stored
	// (RC-544).
	VisionSettings(ctx context.Context, kbID string) (map[string]string, error)
	RecordVisionSettings(ctx context.Context, kbID string, settingsGeneration int64, snapshot map[string]string) error
	// SettingsGeneration re-reads the dataset's settings generation (the
	// index calls' settings fence).
	SettingsGeneration(ctx context.Context, kbID string) (int64, error)
	SourceBytes(ctx context.Context, doc *entity.Document) ([]byte, error)
	// DocumentStatus re-reads the document's status ("1" enabled, "0" disabled).
	DocumentStatus(ctx context.Context, docID string) (string, error)
	// ObjectInventory lists the (bucket, key) objects inventoried for the
	// document; ObjectExists asks object storage whether one exists.
	ObjectInventory(ctx context.Context, docID string) ([][2]string, error)
	ObjectExists(ctx context.Context, bucket, key string) (bool, error)
}

// Purger removes everything a prior fork run of the document left behind.
type Purger interface {
	PurgeDocument(ctx context.Context, tenantID, kbID, docID string) error
}

// Models resolves the dataset's models to the fork's credential-free configs.
type Models interface {
	EmbeddingConfig(ctx context.Context, tenantID, embdID string) (visioncanonical.IndexModelConfig, error)
	// VisionConfig resolves a vision_retrieval_id (model@instance@provider).
	VisionConfig(ctx context.Context, tenantID, ref string) (visioncanonical.VisionModelConfig, error)
	// ChatConfig resolves a chat model reference (the tenant's llm_id for a TOC,
	// the document's effective id for the LLM extras) as the fork's
	// resolve_model_config(tenant, CHAT, ref) does, without a credential and with
	// the resolved (cloud) endpoint.
	ChatConfig(ctx context.Context, tenantID, ref string) (visioncanonical.ChatModelConfig, error)
	// Image2TextConfig resolves the dataset's artifact_enrichment_vlm_model (a
	// tenant_model id with the image2text capability, the fork's
	// get_model_config_by_id(tenant, IMAGE2TEXT, id)) without a credential;
	// the chat mode is applied by the caller.
	Image2TextConfig(ctx context.Context, tenantID, id string) (visioncanonical.ChatModelConfig, error)
	// ImageDefaultConfig resolves the tenant's image default (tenant_img2txt_id,
	// img2txt_id) the way the fork's figure description asks for its VISION model
	// (ChatModelResolver.ImageDefaultConfig), without a credential; the chat mode is
	// applied by the caller. ErrImageModelUnresolvable marks a default the fork
	// raises on.
	ImageDefaultConfig(ctx context.Context, tenantID string, tenantModelID *string, name string) (visioncanonical.ChatModelConfig, error)
}

// Progress receives run progress; nil drops it.
type Progress interface {
	Total(ctx context.Context, steps int)
	// Step reports one finished step; name is unique within the run.
	Step(ctx context.Context, name, message string)
}

// Runner is the fork-profile document runner.
type Runner struct {
	Sidecar    Sidecar
	Store      Store
	Purger     Purger
	Models     Models
	Provenance visioncanonical.Provenance
	// EmbeddingBatchSize and DocBulkSize are the fork's EMBEDDING_BATCH_SIZE
	// and DOC_BULK_SIZE (production 16 and 4).
	EmbeddingBatchSize, DocBulkSize int
	// QdrantTextSparse is fork_sidecar.qdrant_text_sparse, the text sparse
	// triple every index request carries (index mode sets it for the whole call).
	QdrantTextSparse worker.QdrantSettings
	// ChatMode is fork_sidecar.chat_model ("stub" or "cloud") and ChatStubURL
	// fork_sidecar.chat_stub_url. They decide the endpoint of every chat-shaped
	// slot but the figure description's (the TOC, the LLM extras, the
	// enrichment lane) and the cache namespace of a document with TOC; LLMCache
	// is that cache's store. ImageMode is fork_sidecar.image_model, the
	// endpoint mode of the figure description's image slot alone (its stub
	// endpoint is ChatStubURL too).
	ChatMode, ImageMode, ChatStubURL string
	LLMCache                         LLMCache
	// ChatKeyFile is the chat model's key secret (default ChatKeyPath). Cloud mode
	// refuses a document with TOC before any work unless it holds a non-empty key;
	// stub mode never reads it.
	ChatKeyFile string
	// ImageKeyFile is the image model's key secret (default ImageKeyPath).
	// `image_model: cloud` refuses a document that describes figures before any
	// work unless it holds a non-empty key; stub mode never reads it. The chat
	// key is not read for it (the image model may sit at another endpoint).
	ImageKeyFile string
	// Enricher runs a document's artifact enrichment (enrich.go), Enrichment
	// holds the enrichment rows and the document state its gateway reads, and
	// VLMCallCap is fork_sidecar.enrichment_vlm_call_cap, sent with every lane.
	Enricher   EnrichSidecar
	Enrichment EnrichmentRows
	VLMCallCap int
	// EnrichmentIdentity is the enrichment code identity of the sidecar this
	// runner starts (EnrichmentCodeIdentity): a failed row with a child code
	// re-runs once under a new one (unit 4 design §7.1).
	EnrichmentIdentity string
	// LargeSourceLock returns the lock on the lab-wide large-source gate
	// (LargeSourceLease), waiting up to wait; LockTTL and LockRenewEvery renew
	// it. A document above largeSource is not read without it.
	LargeSourceLock         func(key string, wait time.Duration) Lock
	LockTTL, LockRenewEvery time.Duration
	// CanonicalParallel (fork_sidecar.canonical_parallel, K) is how many
	// of a document's ranges have their canonical call running or done ahead
	// of the index: the range the index needs next and up to K-1 after it.
	// Each look-ahead call holds a slot of the lab-wide lock
	// CanonicalLookaheadLease (LookaheadLock, LookaheadSlots slots:
	// fork_sidecar.canonical_lookahead_slots, C). K <= 1, C == 0 or no
	// lock is the sequential run (lookahead.go).
	CanonicalParallel, LookaheadSlots int
	LookaheadLock                     func(key string, wait time.Duration) Lock
	// Children is the process's child budget (fork_sidecar.
	// canonical_lookahead_children, B, budget.go): every run enters it, and a
	// look-ahead call needs room in it. Nil is the sequential run.
	Children *ChildBudget
}

// ChatKeyPath is the chat model key's secret mount, in the ingestor's own
// container (the sidecar is its child, L22) and the path the sidecar reads.
const ChatKeyPath = "/run/secrets/chat-model-api-key"

// ImageKeyPath is the image model key's secret mount, read the same way
// (canonical_index.IMAGE_KEY_FILE).
const ImageKeyPath = "/run/secrets/image-model-api-key"

// Input is one ingestion task's loaded context.
type Input struct {
	Task   *entity.IngestionTask
	Doc    *entity.Document
	KB     *entity.Knowledgebase
	Tenant *entity.Tenant
	// Defaults is the tenant's default models, its owner membership (the
	// run's entry reads it through the Store).
	Defaults *entity.UserTenant
}

// Output is what the run contributes to upstream's PipelineResult.
type Output struct {
	ChunkCount int
	TokenCount int
	// MetadataWrites are the fork's document-metadata writes of all ranges, in
	// range order and within a range in call order; the fork run replays them
	// onto the stored record (ReplayMetadata). Nil when no range wrote any.
	MetadataWrites []MetadataWrite
	// Enrichment is the plan's artifact-enrichment verdict and
	// SettingsGeneration the profile's settings generation the run read: the
	// enrichment row the run creates records both.
	Enrichment         visioncanonical.PlanEnrichment
	SettingsGeneration int64
	// VisionGeneration is the dataset's vision generation the run read with
	// SettingsGeneration (P-RC267 D2), set on every Output the run returns:
	// its ledger rows, its vision collection and its enrichment row carry
	// it. Nil is a run that reported none.
	VisionGeneration *int32
}

// Run parses, embeds and indexes the document with the fork's code. A prior
// run's output is purged only once this run's plan admitted the document and
// its models resolved (rebase invariant L32). A document above largeSource is
// read and run under the large-source gate, waiting up to LargeSourceWait
// (one large Go payload at a time, operator decision 2026-11-09). Every
// child of the run is admitted by the process's child admission at its
// entry (admission.go); the run checks R4 before the purge and wakes the
// admission when it returns, its source and copies being garbage then.
func (r *Runner) Run(ctx context.Context, in Input, progress Progress) (*Output, error) {
	if in.Task == nil || in.Task.PipelineLogID == nil || *in.Task.PipelineLogID == "" {
		return nil, errors.New("fork profile: task has no run identity")
	}
	doc, kb := in.Doc, in.KB
	if err := refuseCustomPipeline(doc); err != nil {
		return nil, err
	}
	admission := r.admission()
	if admission == nil {
		return nil, errNoChildExclusion
	}
	// The record's state before every run: the measurement reads it.
	admission.Dump()
	profile, visionGeneration, err := r.Store.ProfileSnapshot(ctx, kb.ID)
	if err != nil {
		return nil, fmt.Errorf("fork profile: %w", err)
	}
	if profile == nil || profile.Profile != entity.ForkProfileV1 {
		return nil, errors.New("fork profile: dataset has no fork profile")
	}
	if in.Defaults, err = r.Store.TenantDefaults(ctx, in.Tenant.ID); err != nil {
		return nil, fmt.Errorf("fork profile: tenant default models: %w", err)
	}
	gated, release, err := holdLargeSource(ctx, doc, r.LargeSourceLock, LargeSourceWait, r.LockTTL, r.LockRenewEvery)
	if err != nil {
		return nil, err
	}
	defer release()
	// The gate's context is a child of ctx: a lost gate ends a call with a
	// bare context.Canceled, which must not read as a user stop.
	out, err := r.run(gated, in, profile, visionGeneration, progress, admission)
	admission.RunEnded()
	return out, leaseError(gated, err)
}

// admission is the process's child admission the sidecar carries (nil on a
// sidecar without one).
func (r *Runner) admission() *ChildAdmission {
	owner, ok := r.Sidecar.(interface{ ChildAdmission() *ChildAdmission })
	if !ok {
		return nil
	}
	return owner.ChildAdmission()
}

// run is Run after the gate: it reads the source and runs the document.
// visionGeneration is the vision generation read with profile: the run's
// ledger rows, vision collection and Output carry it.
func (r *Runner) run(ctx context.Context, in Input, profile *entity.ForkDatasetProfile, visionGeneration int32, progress Progress,
	admission *ChildAdmission) (*Output, error) {
	doc, kb := in.Doc, in.KB
	scope := visioncanonical.Scope{TenantID: in.Tenant.ID, KBID: kb.ID, DocID: doc.ID, Generation: *in.Task.PipelineLogID}

	source, err := r.Store.SourceBytes(ctx, doc)
	if err != nil {
		return nil, fmt.Errorf("fork profile: read source: %w", err)
	}
	// The fork's task and digest carry the document row's size; it must be
	// the stored source's size.
	if doc.Size != int64(len(source)) {
		return nil, fmt.Errorf("fork profile: document size %d differs from the stored source (%d bytes)", doc.Size, len(source))
	}
	// The holder is the one owner of the encoded source from here on: the
	// requests read it through it, the admission's release step may drop it
	// while a take of this run waits (restored before the child spawns).
	holder := newSourceHolder(doc, r.Store, source)
	ctx = withAdmissionCall(ctx, admissionCall{holder: holder})
	docConfig, err := r.Store.DocumentConfig(ctx, doc.ID)
	if err != nil {
		return nil, fmt.Errorf("fork profile: document config: %w", err)
	}
	parserConfig, kbParserConfig := PlanConfigs(profile, docConfig)

	src, err := holder.src(ctx)
	if err != nil {
		return nil, err
	}
	plan, err := r.Sidecar.Plan(ctx, planRequest(in, scope, src, parserConfig, kbParserConfig, visionGeneration))
	if err != nil {
		return nil, fmt.Errorf("fork profile: plan: %w", err)
	}
	if len(plan.Refused) > 0 {
		return nil, fmt.Errorf("%w: %s", ErrNotAdmitted, strings.Join(plan.Refused, ", "))
	}
	// The run-only checks (this process's environment and the plan's ranges),
	// the admission's R4 for the run's child kinds at the document's size and
	// the model checks the request shares (admitModels) come before anything
	// is purged or written. A plan with no range resolves no model, as the
	// fork fails such a document before any model is used.
	var models admittedModels
	if len(plan.Ranges) > 0 {
		if err := r.runOnlyChecks(plan, doc.Type); err != nil {
			return nil, err
		}
		if err := r.checkAdmission(ctx, admission, in, scope, holder, plan, parserConfig, kbParserConfig, visionGeneration); err != nil {
			return nil, err
		}
		if models, err = admitModels(ctx, r.Models, r.endpointModes(), scope.TenantID, kb,
			tenantImageDefault(in.Defaults), modelNeeds{vision: plan.Vision, settings: plan.VisionSettings, toc: plan.TOC,
				figures: plan.FigureDescription, extras: plan.LLMExtras, chatLLMID: plan.ChatLLMID}); err != nil {
			return nil, err
		}
		// The image key is a run-only check, as the chat key's: the API never
		// mounts it (T1 design D8). It comes before the run's purge.
		if models.image != nil && models.image.Mode == visioncanonical.ChatModeCloud {
			if err := RequireImageKey(r.ImageKeyFile); err != nil {
				return nil, err
			}
		}
		if models.imageUnresolvable != "" {
			common.Warn("fork figure descriptions skipped: image model not resolvable", zap.String("doc_id", doc.ID),
				zap.String("reason", models.imageUnresolvable))
		}
	}

	// A prior fork run of this document (a rerun, a redelivery) leaves points,
	// objects, metadata and ledger rows; this run starts from nothing, as the
	// fork's rerun does, once its own plan admitted the document. A purge that
	// failed after it opened (a purge-open row) is finished here too, so the
	// row goes with this run's purge (VG design §8 row 4).
	prior, err := r.Store.Ledger(ctx, doc.ID)
	if err != nil {
		return nil, fmt.Errorf("fork profile: read ledger: %w", err)
	}
	purgeOpen := false
	if len(prior) == 0 {
		if purgeOpen, err = r.Store.PurgeOpen(ctx, doc.ID); err != nil {
			return nil, fmt.Errorf("fork profile: read purge-open row: %w", err)
		}
	}
	if len(prior) > 0 || purgeOpen {
		if err := r.Purger.PurgeDocument(ctx, scope.TenantID, scope.KBID, scope.DocID); err != nil {
			return nil, fmt.Errorf("fork profile: purge prior run: %w", err)
		}
	}
	if len(plan.Ranges) == 0 {
		// The fork's queue_tasks resets the document's counts to zero and fails the
		// document with this message when it queues no task (0 pages, an unreadable
		// PDF, an empty range, an empty table), writing no task row and seeding no
		// counter. Go ends the run the same way: no ledger, and the failed task
		// carries this text as its terminal message. The fork deletes the prior
		// output first, so a prior run is purged above. The document's counts are
		// already zero, with the knowledge base moved by the same delta: the run
		// start took them out (L16, resetDocumentForRun).
		return nil, ErrNothingToParse
	}

	ledger := make([]*entity.Task, len(plan.Ranges))
	for i, rng := range plan.Ranges {
		digest := rng.Digest
		ledger[i] = &entity.Task{ID: ledgerID(in.Task.ID, scope.Generation, i, rng), DocID: doc.ID,
			FromPage: rng.FromPage, ToPage: rng.ToPage, Digest: &digest, VisionGeneration: visionGeneration}
	}
	if err := r.Store.CreateLedger(ctx, ledger); err != nil {
		return nil, fmt.Errorf("fork profile: write ledger: %w", err)
	}
	vision, chat, modelConfig := models.vision, models.chat, models.embedding
	if progress != nil {
		progress.Total(ctx, 2*len(plan.Ranges))
	}

	out := &Output{Enrichment: plan.Enrichment, SettingsGeneration: profile.SettingsGeneration, VisionGeneration: &visionGeneration}
	canonical := func(ctx context.Context, i int) (*visioncanonical.Result, []MetadataWrite, error) {
		return r.canonicalRange(ctx, in, scope, holder, ledger[i].ID, plan.Ranges[i], parserConfig, kbParserConfig, models.imageSlot(),
			models.extrasChat, visionGeneration)
	}
	// Canonical calls may run ahead (lookahead.go); the index stays in range
	// order under ctx, and so do the Steps, the ledger, the counts and the metadata writes.
	// The run counts in the child budget until every look-ahead child is
	// reaped: its leave is deferred before ahead.stop, so it runs after it.
	leave := r.Children.enter()
	defer leave()
	ahead := r.lookahead(ctx, doc, plan.Ranges, canonical)
	defer ahead.stop()
	fail := func(err error) error {
		if ahead == nil {
			return err
		}
		return ahead.fail(err)
	}
	for i, rng := range plan.Ranges {
		var chunks *visioncanonical.Result
		var metadata []MetadataWrite
		if ahead == nil {
			if chunks, metadata, err = canonical(ctx, i); err != nil {
				return nil, rangeError(rng, err)
			}
		} else if chunks, metadata, err = ahead.take(i); err != nil {
			return nil, err
		}
		if progress != nil {
			progress.Step(ctx, fmt.Sprintf("canonical %d-%d", rng.FromPage, rng.ToPage), fmt.Sprintf("Page(%d~%d): %d chunks%s%s",
				rng.FromPage+1, rng.ToPage, len(chunks.Chunks), figureReport(models), extrasReport(chunks)))
		}
		if ahead != nil {
			// An origin recorded since take admits no further index.
			if err := ahead.admit(); err != nil {
				return nil, err
			}
		}
		src, err := holder.src(ctx)
		if err != nil {
			return nil, fail(err)
		}
		task := forkTask(in, scope, src, ledger[i].ID, rng, parserConfig, kbParserConfig, holder.size, visionGeneration)
		indexed, err := r.indexRange(ctx, in, scope, src, task, ledger[i].ID, rng, chunks, modelConfig, vision, chat, profile.SettingsGeneration,
			visionGeneration)
		if err != nil {
			return nil, fail(rangeError(rng, err))
		}
		if err := r.Store.CompleteRange(ctx, ledger[i].ID); err != nil {
			return nil, fail(fmt.Errorf("fork profile: complete range: %w", err))
		}
		// Logged whether or not progress is reported.
		skips := regionSkipReport(in, ledger[i].ID, indexed)
		if progress != nil {
			progress.Step(ctx, fmt.Sprintf("index %d-%d", rng.FromPage, rng.ToPage),
				fmt.Sprintf("Page(%d~%d): indexed %d chunks%s%s%s", rng.FromPage+1, rng.ToPage, indexed.ChunkCount, tocReport(indexed),
					cacheReport(in, ledger[i].ID, indexed), skips))
		}
		out.ChunkCount += int(indexed.Accounting.ChunkCount)
		out.TokenCount += int(indexed.Accounting.TokenCount)
		if indexed.TOC != nil {
			// The fork counts a TOC chunk it inserted as one chunk and no tokens
			// (insert_toc_chunk); the result passed the gateway's TOC id check.
			out.ChunkCount += int(indexed.TOC.ChunkNum)
			out.TokenCount += int(indexed.TOC.TokenNum)
		}
		out.MetadataWrites = append(out.MetadataWrites, metadata...)
	}
	return out, nil
}

// checkAdmission is R4 before the purge (design 3.5): for the run's child
// kinds at the document's size, the one every range's child presents
// (canonical: the base64 source; index: that plus the chunk cap), with the
// parent bytes of each path (canonical 3.75 x the source plus the largest
// task; index 1 x) and the canonical tmpfs copy. Evidence refuses before any
// fork output is touched; an estimate that fails is logged and the children
// run cold; "fits now" is never checked here.
func (r *Runner) checkAdmission(ctx context.Context, admission *ChildAdmission, in Input, scope visioncanonical.Scope, holder *sourceHolder,
	plan *visioncanonical.PlanResult, parserConfig, kbParserConfig map[string]any, visionGeneration int32) error {
	src, err := holder.src(ctx)
	if err != nil {
		return err
	}
	var largestTask int64
	for i, rng := range plan.Ranges {
		taskJSON, err := json.Marshal(forkTask(in, scope, src, ledgerID(in.Task.ID, scope.Generation, i, rng), rng, parserConfig, kbParserConfig,
			holder.size, visionGeneration))
		if err != nil {
			return err
		}
		largestTask = max(largestTask, int64(len(taskJSON)))
	}
	n := holder.bytes
	if err := admission.Check("canonical", scope.DocID, n, canonicalParentBytes(n+largestTask), canonicalTmpBytes(n), true); err != nil {
		return err
	}
	// The index take's n and durability as the entry presents them: the
	// source only for a vision range; the chunk bytes are bounded by the cap
	// here.
	var b64 int64
	if plan.Vision {
		b64 = n
	}
	indexN, indexParent := indexSize(b64, maxResult, largestTask)
	return admission.Check("index", scope.DocID, indexN, indexParent, 0, b64 > 0)
}

func (r *Runner) canonicalRange(ctx context.Context, in Input, scope visioncanonical.Scope, holder *sourceHolder, taskID string,
	rng visioncanonical.PlanRange, parserConfig, kbParserConfig map[string]any, image imageSlot,
	chat *visioncanonical.ChatModelConfig, visionGeneration int32) (*visioncanonical.Result, []MetadataWrite, error) {
	requestID := "canonical-" + taskID
	build := func(src visioncanonical.Source) ([]byte, error) {
		taskJSON, err := json.Marshal(forkTask(in, scope, src, taskID, rng, parserConfig, kbParserConfig, holder.size, visionGeneration))
		if err != nil {
			return nil, err
		}
		return json.Marshal(visioncanonical.Request{Schema: visioncanonical.Schema, RequestID: requestID, Scope: scope,
			Profile: visioncanonical.Profile, Source: src, Task: taskJSON, ImageModelConfig: image.config,
			ImageModelUnresolvable: image.unresolvable, ChatModelConfig: chat})
	}
	var src visioncanonical.Source
	if tryOnceOf(ctx) {
		// A look-ahead never reads a released source back: the release step
		// stays effective and the look-ahead misses (astra r1 F5b).
		resident, ok := holder.resident()
		if !ok {
			return nil, nil, fmt.Errorf("canonical: %w", errNoHeadroom)
		}
		src = resident
	} else {
		var err error
		if src, err = holder.src(ctx); err != nil {
			return nil, nil, err
		}
	}
	request, err := build(src)
	if err != nil {
		return nil, nil, err
	}
	ctx = withAdmissionCall(ctx, admissionCall{n: holder.bytes, holder: holder, rebuild: build})
	workdir := canonicalWorkdir(taskID)
	result, err := r.Sidecar.Canonical(ctx, request, visioncanonical.Expected{RequestID: requestID, Scope: scope,
		SourceSHA256: holder.sha, Provenance: r.Provenance, FreshDocument: true}, workdir)
	// The child is reaped and its process group killed (visioncanonical.Call)
	// on every outcome, so nothing writes the directory any more; a killed
	// child never cleans up after itself.
	if removeErr := os.RemoveAll(workdir); removeErr != nil {
		common.Warn("fork canonical working directory not removed", zap.String("task_id", taskID), zap.Error(removeErr))
	}
	if err != nil {
		return nil, nil, fmt.Errorf("canonical: %w", err)
	}
	// Objects are inventoried before they are stored, so a purge after any
	// failure finds every object this run may have written.
	for _, object := range result.Objects {
		data, err := base64.StdEncoding.DecodeString(object.BytesB64)
		if err != nil {
			return nil, nil, fmt.Errorf("object %s/%s: %w", object.Bucket, object.Key, err)
		}
		if err := ctx.Err(); err != nil {
			return nil, nil, err
		}
		if err := r.Store.RecordObject(ctx, scope.DocID, scope.KBID, taskID, object.Bucket, object.Key); err != nil {
			return nil, nil, fmt.Errorf("inventory object %s/%s: %w", object.Bucket, object.Key, err)
		}
		if err := r.Store.PutObject(ctx, object.Bucket, object.Key, data); err != nil {
			return nil, nil, fmt.Errorf("store object %s/%s: %w", object.Bucket, object.Key, err)
		}
	}
	metadata, err := decodeMetadataWrites(result.DocumentMetadataWrites)
	if err != nil {
		return nil, nil, fmt.Errorf("document metadata writes: %w", err)
	}
	return result, metadata, nil
}

// canonicalWorkRoot holds every canonical call's Docling working directory: the
// /tmp tmpfs the ingestor shares with its sidecar children. Tests move it.
var canonicalWorkRoot = "/tmp/docling"

// canonicalWorkdir is the Docling working directory of range taskID's
// canonical call (FORK_CANONICAL_WORKDIR): one per call, so two calls never
// share the fork's working copy of one source name. The sidecar accepts only
// /tmp/docling/ and the 32-hex range task id (canonical_bootstrap.canonical_workdir).
func canonicalWorkdir(taskID string) string { return filepath.Join(canonicalWorkRoot, taskID) }

// visionRun is the document's vision step: the fork's effective settings and
// the resolved vision model, the same for every range.
type visionRun struct {
	settings map[string]string
	model    visioncanonical.VisionModelConfig
}

// runOnlyChecks are the checks only the run can make: the plan's ranges (the
// vision gateway's range cap for a document with page units; a document
// without them has the fork's one sentinel range, bounded by its chunk count)
// and this process's environment (the LLM cache and, in cloud mode, the chat
// key file, which only the ingestor mounts). They run before anything is
// purged or written.
func (r *Runner) runOnlyChecks(plan *visioncanonical.PlanResult, docType string) error {
	if plan.Vision && pageUnits(docType) {
		for _, rng := range plan.Ranges {
			if rng.ToPage-rng.FromPage > forkindex.MaxVisionRangePages {
				return fmt.Errorf("fork profile: range %d-%d exceeds the vision gateway's %d pages", rng.FromPage, rng.ToPage, forkindex.MaxVisionRangePages)
			}
		}
	}
	if plan.TOC && r.LLMCache == nil {
		return errors.New("fork profile: a TOC document needs the LLM cache")
	}
	// The LLM extras use no cache in parse mode (P-PARSERS T2 D6); in cloud mode
	// they need the chat key as the TOC does.
	if (plan.TOC || plan.LLMExtras) && r.ChatMode == visioncanonical.ChatModeCloud {
		if err := r.requireChatKey(); err != nil {
			return err
		}
	}
	return nil
}

// modelNeeds is what a verdict (the plan's, or the admission worker's) asks of
// the models: the vision model named by the vision settings, the tenant's image
// default for figure description, and for a TOC and for the LLM chunk extras
// (keywords, questions, metadata) the chat model of the document's effective
// id (chatLLMID, the verdict's chat_llm_id: the document's
// parser_config.llm_id, else the tenant's; P-PARSERS T2 D1, U9).
type modelNeeds struct {
	vision    bool
	settings  *visioncanonical.VisionSettings
	toc       bool
	figures   bool
	extras    bool
	chatLLMID string
}

// imageDefault is the tenant's image default as the fork reads it for figure
// description: tenant_img2txt_id and img2txt_id. The zero value is "none", for
// the callers that never describe figures.
type imageDefault struct {
	tenantModelID *string
	name          string
}

// tenantImageDefault is the tenant row's image default.
func tenantImageDefault(defaults *entity.UserTenant) imageDefault {
	return imageDefault{tenantModelID: defaults.TenantImg2TxtID, name: defaults.Img2TxtID}
}

// endpointModes are the lab's endpoint modes admitModels applies:
// fork_sidecar.chat_model for the chat slots (TOC, extras),
// fork_sidecar.image_model for figure description, and the stub endpoint both
// use in stub mode.
type endpointModes struct{ chat, image, stubURL string }

func (r *Runner) endpointModes() endpointModes {
	return endpointModes{chat: r.ChatMode, image: r.ImageMode, stubURL: r.ChatStubURL}
}

// admittedModels are the resolved model configs a run uses. image is the
// tenant's image model with the lab's endpoint, for a document that describes
// figures; imageUnresolvable is the reason a default the fork raises on is
// skipped instead (T1 design D4), "" otherwise.
type admittedModels struct {
	vision            *visionRun
	chat              *visioncanonical.ChatModelConfig
	extrasChat        *visioncanonical.ChatModelConfig
	image             *visioncanonical.ChatModelConfig
	imageUnresolvable string
	embedding         visioncanonical.IndexModelConfig
}

// imageSlot is a parse request's image slot: Go's decision for figure
// description (a config, the unresolvable flag, or neither).
type imageSlot struct {
	config       *visioncanonical.ChatModelConfig
	unresolvable bool
}

func (m admittedModels) imageSlot() imageSlot {
	return imageSlot{config: m.image, unresolvable: m.imageUnresolvable != ""}
}

// extrasReport is the canonical step's note of the chunks a chat extra
// skipped because its model call failed (P-PARSERS T2 U12, a lab addition: the
// fork skips them silently and the document still ends DONE), "" when none
// did; it names each extra with failures and the range's chunk count.
func extrasReport(result *visioncanonical.Result) string {
	f := result.ExtrasFailures
	if f == nil {
		return ""
	}
	var parts []string
	for _, extra := range []struct {
		name  string
		count int
	}{{"keywords", f.Keywords}, {"questions", f.Questions}, {"metadata", f.Metadata}} {
		if extra.count > 0 {
			parts = append(parts, fmt.Sprintf("%s %d", extra.name, extra.count))
		}
	}
	if len(parts) == 0 {
		return ""
	}
	return fmt.Sprintf("; model call failed, chunks without the extra: %s of %d", strings.Join(parts, ", "), len(result.Chunks))
}

// figureReport is the canonical step's note for a skipped figure description.
func figureReport(m admittedModels) string {
	if m.imageUnresolvable == "" {
		return ""
	}
	return "; figure descriptions skipped: image model not resolvable"
}

// admitModels resolves the models a document needs, the same way for the run
// (after its plan, when it has ranges) and for a re-parse request (after the
// admission worker's verdict, AdmitDocuments): the vision model of the vision
// settings, the chat model of the document's effective id (the verdict's
// chat_llm_id: parser_config.llm_id, else the tenant's llm_id) with the lab's
// endpoint in modes.chat for a TOC and, resolved again, for the LLM chunk
// extras (the fork's TOC step and extras read the same overwritten task llm_id,
// task_handler.py:995-996, P-PARSERS T2 U9), the tenant's image default with
// the lab's endpoint in modes.image for figure description, and the dataset's
// embedding model. A failure is the document's:
// nothing is purged or written before it. An image default the fork raises on
// is no failure: the document parses without descriptions, as in the fork.
func admitModels(ctx context.Context, models Models, modes endpointModes, tenantID string, kb *entity.Knowledgebase,
	image imageDefault, needs modelNeeds) (admittedModels, error) {
	var out admittedModels
	if needs.vision {
		if needs.settings == nil {
			return out, errors.New("fork profile: the plan marks the document as vision without settings")
		}
		ref := needs.settings.RetrievalID
		model, err := models.VisionConfig(ctx, tenantID, ref)
		if err != nil {
			return out, fmt.Errorf("fork profile: vision model: %w", err)
		}
		if model.Ref != ref || model.ModelType != visioncanonical.VisionModelType {
			return out, fmt.Errorf("fork profile: vision model resolved to %q (%s), not %q", model.Ref, model.ModelType, ref)
		}
		out.vision = &visionRun{settings: needs.settings.Map(), model: model}
	}
	if needs.toc {
		model, err := models.ChatConfig(ctx, tenantID, needs.chatLLMID)
		if err != nil {
			return out, fmt.Errorf("fork profile: chat model: %w", err)
		}
		if model.Ref != needs.chatLLMID || model.ModelType != visioncanonical.ChatModelType {
			return out, fmt.Errorf("fork profile: chat model resolved to %q (%s), not %q", model.Ref, model.ModelType, needs.chatLLMID)
		}
		if model, err = ChatEndpoint(model, modes.chat, modes.stubURL); err != nil {
			return out, err
		}
		if err := slotCheck(model); err != nil {
			return out, err
		}
		out.chat = &model
	}
	if needs.extras {
		// The extras resolve the document's effective id (P-PARSERS T2 D1), not the
		// tenant's: an id the verdict could not carry was refused by name already.
		model, err := models.ChatConfig(ctx, tenantID, needs.chatLLMID)
		if err != nil {
			return out, fmt.Errorf("fork profile: extras chat model: %w", err)
		}
		if model.Ref != needs.chatLLMID || model.ModelType != visioncanonical.ChatModelType {
			return out, fmt.Errorf("fork profile: extras chat model resolved to %q (%s), not %q", model.Ref, model.ModelType, needs.chatLLMID)
		}
		if model, err = ChatEndpoint(model, modes.chat, modes.stubURL); err != nil {
			return out, err
		}
		if err := slotCheck(model); err != nil {
			return out, err
		}
		out.extrasChat = &model
	}
	if needs.figures {
		// The verdict and this name come from the same tenant row; an empty name
		// means it changed between the two reads.
		if image.name == "" {
			return out, errors.New("fork profile: the document describes figures but the tenant has no image default")
		}
		model, err := models.ImageDefaultConfig(ctx, tenantID, image.tenantModelID, image.name)
		switch {
		case errors.Is(err, ErrImageModelUnresolvable):
			out.imageUnresolvable = err.Error()
		case err != nil:
			return out, fmt.Errorf("fork profile: image model: %w", err)
		case model.Ref != image.name || model.ModelType != visioncanonical.ImageModelType:
			return out, fmt.Errorf("fork profile: image model resolved to %q (%s), not %q", model.Ref, model.ModelType, image.name)
		default:
			if model, err = ChatEndpoint(model, modes.image, modes.stubURL); err != nil {
				return out, err
			}
			if err := slotCheck(model); err != nil {
				return out, err
			}
			out.image = &model
		}
	}
	embedding, err := models.EmbeddingConfig(ctx, tenantID, embeddingID(kb))
	if err != nil {
		return out, fmt.Errorf("fork profile: embedding model: %w", err)
	}
	out.embedding = embedding
	return out, nil
}

// requireChatKey refuses cloud mode without a non-empty chat key before any work:
// the sidecar would otherwise send the document text to the tenant's real
// endpoint with a placeholder and lose the TOC silently. The key is never read
// into an error text.
func (r *Runner) requireChatKey() error {
	return RequireChatKey(r.ChatKeyFile)
}

// RequireImageKey is the image_model: cloud key check of the image model's secret at
// path ("" means ImageKeyPath): readable and not blank. The key is never read
// into an error text.
func RequireImageKey(path string) error {
	if path == "" {
		path = ImageKeyPath
	}
	data, err := os.ReadFile(path)
	if err != nil {
		return fmt.Errorf("fork profile: fork_sidecar.image_model is cloud but the image key file %s is not readable (%s)", path, errors.Unwrap(err))
	}
	if strings.TrimSpace(string(data)) == "" {
		return fmt.Errorf("fork profile: fork_sidecar.image_model is cloud but the image key file %s is empty", path)
	}
	return nil
}

// RequireChatKey is the cloud-mode key check over the secret at path (""
// means ChatKeyPath): readable and not blank. The key is never read into an
// error text.
func RequireChatKey(path string) error {
	if path == "" {
		path = ChatKeyPath
	}
	data, err := os.ReadFile(path)
	if err != nil {
		return fmt.Errorf("fork profile: fork_sidecar.chat_model is cloud but the chat key file %s is not readable (%s)", path, errors.Unwrap(err))
	}
	if strings.TrimSpace(string(data)) == "" {
		return fmt.Errorf("fork profile: fork_sidecar.chat_model is cloud but the chat key file %s is empty", path)
	}
	return nil
}

// rangeError names the failed range. The fork's message, when the sidecar
// reported one, follows the pages and precedes the chain that ends in the
// boundary code, so the terminal event shows what the fork's task log shows.
func rangeError(rng visioncanonical.PlanRange, err error) error {
	if message := visioncanonical.FailureMessage(err); message != "" {
		return fmt.Errorf("fork profile: range %d-%d: %s: %w", rng.FromPage, rng.ToPage, message, err)
	}
	return fmt.Errorf("fork profile: range %d-%d: %w", rng.FromPage, rng.ToPage, err)
}

// regionSkipReport is the progress text of a vision range whose fork skipped
// region images it could not read, logged as a warning; "" when none was
// skipped.
func regionSkipReport(in Input, rangeTaskID string, result *visioncanonical.IndexResult) string {
	if result == nil || result.VisionRegionSkips == nil || result.VisionRegionSkips.Skipped == 0 {
		return ""
	}
	skips := result.VisionRegionSkips
	docID := ""
	if in.Doc != nil {
		docID = in.Doc.ID
	}
	note := fmt.Sprintf(", region images skipped: %d (%d without text)", skips.Skipped, skips.SkippedWithoutText)
	common.Warn("fork index region images skipped", zap.String("task_id", rangeTaskID), zap.String("doc_id", docID),
		zap.Int64("candidates", skips.Candidates), zap.Int64("skipped", skips.Skipped),
		zap.Int64("skipped_without_text", skips.SkippedWithoutText), zap.String("report", strings.TrimPrefix(note, ", ")))
	return note
}

// tocReport is the progress text of a range that inserted a TOC chunk; "" otherwise.
func tocReport(result *visioncanonical.IndexResult) string {
	if result == nil || result.TOC == nil {
		return ""
	}
	return fmt.Sprintf(", TOC chunks: %d", result.TOC.ChunkNum)
}

// cacheReport logs the range's LLM cache failures (the sidecar's swallowed
// errors and the gateway's refusals) and returns the text the range's progress
// event carries so an acceptance run can read them; "" for a range without a
// chat model. A clean range reports a zero count.
func cacheReport(in Input, rangeTaskID string, result *visioncanonical.IndexResult) string {
	if result == nil || result.CacheErrors == nil {
		return ""
	}
	note := fmt.Sprintf(", LLM cache errors: %d", *result.CacheErrors)
	reasons := make([]string, 0, len(result.CacheRefusals))
	for reason, count := range result.CacheRefusals {
		reasons = append(reasons, fmt.Sprintf("%s=%d", reason, count))
	}
	sort.Strings(reasons)
	if len(reasons) > 0 {
		note += ", LLM cache refusals: " + strings.Join(reasons, " ")
	}
	if *result.CacheErrors > 0 || len(reasons) > 0 {
		docID := ""
		if in.Doc != nil {
			docID = in.Doc.ID
		}
		common.Warn("fork index LLM cache failures", zap.String("task_id", rangeTaskID), zap.String("doc_id", docID),
			zap.Int64("cache_errors", *result.CacheErrors), zap.Strings("refusals", reasons))
	}
	return note
}

func (r *Runner) indexRange(ctx context.Context, in Input, scope visioncanonical.Scope, src visioncanonical.Source, task map[string]any,
	taskID string, rng visioncanonical.PlanRange, canonical *visioncanonical.Result, modelConfig visioncanonical.IndexModelConfig,
	vision *visionRun, chat *visioncanonical.ChatModelConfig, generation int64, visionGeneration int32) (*visioncanonical.IndexResult, error) {
	taskJSON, err := json.Marshal(task)
	if err != nil {
		return nil, err
	}
	// The fork reads the document's status when a task's insert starts
	// (_apply_document_availability): the gateway reads it live at that
	// moment through Status; the load-time value only seeds it.
	docEnabled := in.Doc.Status == nil || *in.Doc.Status != "0"
	docID := in.Doc.ID
	status := func(ctx context.Context) (string, error) { return r.Store.DocumentStatus(ctx, docID) }
	objects := make([][2]string, 0, len(canonical.Objects))
	for _, object := range canonical.Objects {
		objects = append(objects, [2]string{object.Bucket, object.Key})
	}
	collection := TenantCollection(scope.TenantID)
	request := visioncanonical.IndexRequest{Schema: visioncanonical.IndexSchema, RequestID: "index-" + taskID, Scope: scope,
		Profile: visioncanonical.Profile, Task: taskJSON, Chunks: canonical.Chunks, Collection: collection,
		ModelConfig: modelConfig, EmbeddingBatchSize: r.EmbeddingBatchSize, DocBulkSize: r.DocBulkSize,
		Settings: worker.Settings{Qdrant: r.QdrantTextSparse}}
	attempt := IndexAttempt{TenantID: scope.TenantID, Collection: collection, KBID: scope.KBID, DocID: scope.DocID,
		TaskID: taskID, DocEnabled: docEnabled, Status: status, Chunks: canonical.Chunks, Objects: objects,
		SettingsGeneration: generation, CurrentGeneration: func(ctx context.Context) (int64, error) {
			return r.Store.SettingsGeneration(ctx, scope.KBID)
		}, VisionGeneration: visionGeneration}
	if vision != nil {
		// A range with vision carries the source, the objects the sidecar may
		// read and the vision model, all three or none.
		model := vision.model
		source := src
		request.Source, request.ObjectKeys, request.VisionModelConfig = &source, objects, &model
		if attempt.Vision, err = r.visionAttempt(scope, taskID, in.Doc.Type, rng, vision, visionGeneration, generation); err != nil {
			return nil, err
		}
	}
	if chat != nil {
		// Every range of a document with TOC builds one TOC chunk with the tenant's
		// chat model; the cache route is bound to that model's bare name.
		model := *chat
		request.ChatModelConfig = &model
		attempt.Chat = &ChatAttempt{Model: forkindex.ChatModel{Name: model.LLMName, Mode: r.ChatMode, InputLimit: maxIndexRequest},
			Get: r.LLMCache.Get, Set: r.LLMCache.Set}
	}
	result, err := r.Sidecar.Index(ctx, request, attempt)
	if err != nil {
		return nil, fmt.Errorf("index: %w", err)
	}
	return result, nil
}

// visionAttempt is what the gateway may do for the range's vision step: the
// dataset's vision collection of the run's vision generation. Put
// inventories each object before it is stored (idempotent per key), so the
// purge finds it after any failure; Get serves the canonical objects this run
// stored; Record stores the settings snapshot only while the dataset is still
// at the run's settings generation.
func (r *Runner) visionAttempt(scope visioncanonical.Scope, taskID, docType string, rng visioncanonical.PlanRange, vision *visionRun,
	visionGeneration int32, settingsGeneration int64) (*VisionAttempt, error) {
	collection, err := qdrant.VisionName(scope.TenantID, scope.KBID, int64(visionGeneration))
	if err != nil {
		return nil, err
	}
	return &VisionAttempt{
		Collection: collection,
		FromPage:   int(rng.FromPage), ToPage: int(rng.ToPage),
		PageUnits: pageUnits(docType),
		Settings:  vision.settings,
		PutObject: func(ctx context.Context, bucket, key string, body []byte) error {
			if err := r.Store.RecordObject(ctx, scope.DocID, scope.KBID, taskID, bucket, key); err != nil {
				return fmt.Errorf("inventory object %s/%s: %w", bucket, key, err)
			}
			return r.Store.PutObject(ctx, bucket, key, body)
		},
		GetObject: r.Store.GetObject,
		Recorded: func(ctx context.Context) (map[string]string, error) {
			return r.Store.VisionSettings(ctx, scope.KBID)
		},
		Record: func(ctx context.Context, snapshot map[string]string) error {
			return r.Store.RecordVisionSettings(ctx, scope.KBID, settingsGeneration, snapshot)
		},
	}, nil
}

// pageUnits is whether the fork's vision step renders page units for a
// document of this type: _render_vision_units renders PDF and VISUAL
// documents only (task_executor.py:1059); any other type gets region units
// from its chunks' images, under vision_adaptive_scope.
func pageUnits(docType string) bool {
	return docType == string(utility.FileTypePDF) || docType == string(utility.FileTypeVISUAL)
}

// forkParserID is the parser id the fork's own code keys on: Go stores a naive
// dataset's documents under the builtin pipeline id ("general"), and the fork
// decides its naive-only stages (the TOC step) on "naive", the id upstream's
// alias table maps to "general".
func forkParserID(in Input) string {
	return entity.LegacyParserID(in.Doc.ParserID)
}

// PlanConfigs is the configuration a fork run plans with: the document's
// fork_document_config when it has one, else the profile's, and the profile's
// as the dataset's (never the upstream document row's parser_config).
func PlanConfigs(profile *entity.ForkDatasetProfile, docConfig *entity.ForkDocumentConfig) (parserConfig, kbParserConfig map[string]any) {
	parserConfig = map[string]any(profile.ParserConfig)
	if docConfig != nil {
		parserConfig = map[string]any(docConfig.ParserConfig)
	}
	kbParserConfig = map[string]any(profile.ParserConfig)
	if parserConfig == nil {
		parserConfig = map[string]any{}
	}
	if kbParserConfig == nil {
		kbParserConfig = map[string]any{}
	}
	return parserConfig, kbParserConfig
}

// planRecords are the fork's queue_tasks records of a document, shared by plan
// mode (planRequest) and the admission worker (admitDocument): doc,
// kb_parser_config and chunking_config. The name is the document row's, which
// the run's source carries too.
func planRecords(in Input, parserConfig, kbParserConfig map[string]any) (docJSON, kbJSON, chunkingJSON json.RawMessage) {
	doc := map[string]any{"id": in.Doc.ID, "kb_id": in.KB.ID, "name": docName(in.Doc), "type": in.Doc.Type,
		"parser_id": forkParserID(in), "parser_config": parserConfig, "size": in.Doc.Size, "location": stringValue(in.Doc.Location)}
	chunking := map[string]any{"id": in.Doc.ID, "kb_id": in.KB.ID, "parser_id": forkParserID(in), "parser_config": parserConfig,
		"size": in.Doc.Size, "content_hash": stringValue(in.Doc.ContentHash), "language": stringValue(in.KB.Language),
		"embd_id": in.KB.EmbdID, "tenant_id": in.Tenant.ID, "img2txt_id": in.Defaults.Img2TxtID,
		"asr_id": in.Defaults.ASRID, "llm_id": in.Defaults.LLMID}
	docJSON, _ = json.Marshal(doc)
	kbJSON, _ = json.Marshal(kbParserConfig)
	chunkingJSON, _ = json.Marshal(chunking)
	return docJSON, kbJSON, chunkingJSON
}

// planRequest builds the fork's queue_tasks inputs from Go's records.
// visionGeneration is the caller's snapshot (the run's or the backfill's
// ProfileSnapshot read), never the KB row's field: the fork stamps every
// task row it queues with it (task_service.queue_tasks).
func planRequest(in Input, scope visioncanonical.Scope, src visioncanonical.Source, parserConfig, kbParserConfig map[string]any,
	visionGeneration int32) visioncanonical.PlanRequest {
	docJSON, kbJSON, chunkingJSON := planRecords(in, parserConfig, kbParserConfig)
	return visioncanonical.PlanRequest{Schema: visioncanonical.PlanSchema, RequestID: "plan-" + in.Task.ID + "-" + scope.Generation,
		Profile: visioncanonical.Profile, Scope: scope, Source: src, Doc: docJSON, KBParserConfig: kbJSON,
		ChunkingConfig: chunkingJSON, CompositeModels: map[string]string{}, VisionGeneration: visionGeneration}
}

// forkTask is the fork worker's task dict for one range (TaskService.get_task
// joins task, document, dataset and tenant, and selects the task row's
// vision_generation stamp). visionGeneration is the run's snapshot or the
// enrichment verdict's, never the KB row's field.
func forkTask(in Input, scope visioncanonical.Scope, src visioncanonical.Source, taskID string, rng visioncanonical.PlanRange,
	parserConfig, kbParserConfig map[string]any, size int, visionGeneration int32) map[string]any {
	return map[string]any{"id": taskID, "doc_id": in.Doc.ID, "kb_id": in.KB.ID, "tenant_id": in.Tenant.ID,
		"generation": scope.Generation, "name": src.Name, "type": in.Doc.Type, "size": size,
		"location": stringValue(in.Doc.Location), "parser_id": forkParserID(in), "from_page": rng.FromPage,
		"to_page": rng.ToPage, "language": stringValue(in.KB.Language), "pagerank": in.KB.Pagerank, "llm_id": in.Defaults.LLMID,
		"embd_id": in.KB.EmbdID, "tenant_embd_id": stringValue(in.KB.TenantEmbdID), "tenant_llm_id": stringValue(in.Defaults.TenantLLMID),
		"img2txt_id": in.Defaults.Img2TxtID, "asr_id": in.Defaults.ASRID,
		"parser_config": parserConfig, "kb_parser_config": kbParserConfig, "vision_generation": visionGeneration}
}

// embeddingID is the dataset's bound embedding model, as the fork's
// _bind_embedding_model and upstream's datasetEmbeddingID resolve it:
// tenant_embd_id first, then embd_id.
func embeddingID(kb *entity.Knowledgebase) string {
	if kb.TenantEmbdID != nil && strings.TrimSpace(*kb.TenantEmbdID) != "" {
		return *kb.TenantEmbdID
	}
	return kb.EmbdID
}

// ledgerID is the range's fork task id: stable for a run and range, new for
// every run. Configured page ranges may overlap or repeat (the fork gives each
// task its own uuid), so the range's ordinal and bounds are all part of it.
func ledgerID(ingestionTaskID, generation string, ordinal int, rng visioncanonical.PlanRange) string {
	sum := sha256.Sum256([]byte(fmt.Sprintf("%s\x00%s\x00%d\x00%d\x00%d", ingestionTaskID, generation, ordinal, rng.FromPage, rng.ToPage)))
	return hex.EncodeToString(sum[:16])
}

func docName(doc *entity.Document) string {
	if doc.Name == nil {
		return ""
	}
	return *doc.Name
}

func stringValue(s *string) string {
	if s == nil {
		return ""
	}
	return *s
}
