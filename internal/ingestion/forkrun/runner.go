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
	"strings"

	"ragflow/internal/entity"
	"ragflow/internal/visioncanonical"
)

// ErrNotAdmitted reports a document that needs a fork stage not yet ported to
// the Go lifecycle. The run fails closed; the message names the stages.
var ErrNotAdmitted = errors.New("fork profile: stage not admitted")

// Sidecar runs the three sidecar modes. The production implementation is
// ProcessSidecar; tests substitute recorded results.
type Sidecar interface {
	Plan(ctx context.Context, request visioncanonical.PlanRequest) (*visioncanonical.PlanResult, error)
	Canonical(ctx context.Context, request []byte, expected visioncanonical.Expected) (*visioncanonical.Result, error)
	Index(ctx context.Context, request visioncanonical.IndexRequest, attempt IndexAttempt) (*visioncanonical.IndexResult, error)
}

// IndexAttempt is what the index stage may write for one range; the Indexer
// serves it through a forkindex gateway and fills GatewayURL.
type IndexAttempt struct {
	Collection, KBID, DocID, TaskID string
	DocEnabled                      bool
	// Status reads the document's status live when the fork's insert asks.
	Status  func(ctx context.Context) (string, error)
	Chunks  []json.RawMessage
	Objects [][2]string
}

// Store is the durable state the runner owns in SQL and object storage.
type Store interface {
	Profile(ctx context.Context, kbID string) (*entity.ForkDatasetProfile, error)
	DocumentConfig(ctx context.Context, docID string) (*entity.ForkDocumentConfig, error)
	// Ledger returns the document's existing range rows (a prior fork run).
	Ledger(ctx context.Context, docID string) ([]*entity.Task, error)
	CreateLedger(ctx context.Context, rows []*entity.Task) error
	CompleteRange(ctx context.Context, taskID string) error
	// RecordObject inventories an object before it is stored, so a purge can
	// always find it.
	RecordObject(ctx context.Context, docID, kbID, taskID, bucket, key string) error
	PutObject(ctx context.Context, bucket, key string, data []byte) error
	SourceBytes(ctx context.Context, doc *entity.Document) ([]byte, error)
	// DocumentStatus re-reads the document's status ("1" enabled, "0" disabled).
	DocumentStatus(ctx context.Context, docID string) (string, error)
}

// Purger removes everything a prior fork run of the document left behind.
type Purger interface {
	PurgeDocument(ctx context.Context, tenantID, kbID, docID string) error
}

// Models resolves the dataset's embedding model to the fork's model_config.
type Models interface {
	EmbeddingConfig(ctx context.Context, tenantID, embdID string) (visioncanonical.IndexModelConfig, error)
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
}

// Input is one ingestion task's loaded context.
type Input struct {
	Task   *entity.IngestionTask
	Doc    *entity.Document
	KB     *entity.Knowledgebase
	Tenant *entity.Tenant
}

// Output is what the run contributes to upstream's PipelineResult.
type Output struct {
	ChunkCount int
	TokenCount int
	// Metadata is the fork's document-metadata delta of all ranges, folded in
	// range order with the fork's merge rule; nil when no range wrote any.
	Metadata map[string]any
}

// Run parses, embeds and indexes the document with the fork's code.
func (r *Runner) Run(ctx context.Context, in Input, progress Progress) (*Output, error) {
	if in.Task == nil || in.Task.PipelineLogID == nil || *in.Task.PipelineLogID == "" {
		return nil, errors.New("fork profile: task has no run identity")
	}
	doc, kb := in.Doc, in.KB
	profile, err := r.Store.Profile(ctx, kb.ID)
	if err != nil {
		return nil, fmt.Errorf("fork profile: %w", err)
	}
	if profile == nil || profile.Profile != entity.ForkProfileV1 {
		return nil, errors.New("fork profile: dataset has no fork profile")
	}
	scope := visioncanonical.Scope{TenantID: in.Tenant.ID, KBID: kb.ID, DocID: doc.ID, Generation: *in.Task.PipelineLogID}

	// A prior fork run of this document (a rerun, a redelivery) leaves points,
	// objects, metadata and ledger rows; start from nothing, as the fork's
	// rerun does.
	prior, err := r.Store.Ledger(ctx, doc.ID)
	if err != nil {
		return nil, fmt.Errorf("fork profile: read ledger: %w", err)
	}
	if len(prior) > 0 {
		if err := r.Purger.PurgeDocument(ctx, scope.TenantID, scope.KBID, scope.DocID); err != nil {
			return nil, fmt.Errorf("fork profile: purge prior run: %w", err)
		}
	}

	source, err := r.Store.SourceBytes(ctx, doc)
	if err != nil {
		return nil, fmt.Errorf("fork profile: read source: %w", err)
	}
	// The fork's task and digest carry the document row's size; it must be
	// the stored source's size.
	if doc.Size != int64(len(source)) {
		return nil, fmt.Errorf("fork profile: document size %d differs from the stored source (%d bytes)", doc.Size, len(source))
	}
	sum := sha256.Sum256(source)
	src := visioncanonical.Source{Name: docName(doc), SHA256: hex.EncodeToString(sum[:]), BytesB64: base64.StdEncoding.EncodeToString(source)}
	docConfig, err := r.Store.DocumentConfig(ctx, doc.ID)
	if err != nil {
		return nil, fmt.Errorf("fork profile: document config: %w", err)
	}
	parserConfig := map[string]any(profile.ParserConfig)
	if docConfig != nil {
		parserConfig = map[string]any(docConfig.ParserConfig)
	}
	kbParserConfig := map[string]any(profile.ParserConfig)
	if parserConfig == nil {
		parserConfig = map[string]any{}
	}
	if kbParserConfig == nil {
		kbParserConfig = map[string]any{}
	}

	plan, err := r.Sidecar.Plan(ctx, planRequest(in, scope, src, parserConfig, kbParserConfig))
	if err != nil {
		return nil, fmt.Errorf("fork profile: plan: %w", err)
	}
	if len(plan.Refused) > 0 {
		return nil, fmt.Errorf("%w: %s", ErrNotAdmitted, strings.Join(plan.Refused, ", "))
	}
	if len(plan.Ranges) == 0 {
		// The fork queues no task for a source it cannot page (0 pages, an
		// unreadable PDF, an empty table) and leaves the document running
		// forever. Reporting it done would hide a broken input: fail instead.
		return nil, errors.New("fork profile: the fork planned no parse task (0 pages or rows, or an unreadable source)")
	}

	ledger := make([]*entity.Task, len(plan.Ranges))
	for i, rng := range plan.Ranges {
		digest := rng.Digest
		ledger[i] = &entity.Task{ID: ledgerID(in.Task.ID, scope.Generation, i, rng), DocID: doc.ID,
			FromPage: rng.FromPage, ToPage: rng.ToPage, Digest: &digest}
	}
	if err := r.Store.CreateLedger(ctx, ledger); err != nil {
		return nil, fmt.Errorf("fork profile: write ledger: %w", err)
	}
	modelConfig, err := r.Models.EmbeddingConfig(ctx, scope.TenantID, embeddingID(kb))
	if err != nil {
		return nil, fmt.Errorf("fork profile: embedding model: %w", err)
	}
	if progress != nil {
		progress.Total(ctx, 2*len(plan.Ranges))
	}

	out := &Output{}
	for i, rng := range plan.Ranges {
		task := forkTask(in, scope, src, ledger[i].ID, rng, parserConfig, kbParserConfig, len(source))
		chunks, metadata, err := r.canonicalRange(ctx, scope, src, task, ledger[i].ID)
		if err != nil {
			return nil, fmt.Errorf("fork profile: range %d-%d: %w", rng.FromPage, rng.ToPage, err)
		}
		if progress != nil {
			progress.Step(ctx, fmt.Sprintf("canonical %d-%d", rng.FromPage, rng.ToPage), fmt.Sprintf("Page(%d~%d): %d chunks", rng.FromPage+1, rng.ToPage, len(chunks.Chunks)))
		}
		indexed, err := r.indexRange(ctx, in, scope, task, ledger[i].ID, chunks, modelConfig)
		if err != nil {
			return nil, fmt.Errorf("fork profile: range %d-%d: %w", rng.FromPage, rng.ToPage, err)
		}
		if err := r.Store.CompleteRange(ctx, ledger[i].ID); err != nil {
			return nil, fmt.Errorf("fork profile: complete range: %w", err)
		}
		if progress != nil {
			progress.Step(ctx, fmt.Sprintf("index %d-%d", rng.FromPage, rng.ToPage), fmt.Sprintf("Page(%d~%d): indexed %d chunks", rng.FromPage+1, rng.ToPage, indexed.ChunkCount))
		}
		out.ChunkCount += int(indexed.Accounting.ChunkCount)
		out.TokenCount += int(indexed.Accounting.TokenCount)
		if metadata != nil {
			out.Metadata = foldMetadata(out.Metadata, metadata)
		}
	}
	return out, nil
}

func (r *Runner) canonicalRange(ctx context.Context, scope visioncanonical.Scope, src visioncanonical.Source, task map[string]any, taskID string) (*visioncanonical.Result, map[string]any, error) {
	taskJSON, err := json.Marshal(task)
	if err != nil {
		return nil, nil, err
	}
	requestID := "canonical-" + taskID
	request, err := json.Marshal(visioncanonical.Request{Schema: visioncanonical.Schema, RequestID: requestID, Scope: scope,
		Profile: visioncanonical.Profile, Source: src, Task: taskJSON})
	if err != nil {
		return nil, nil, err
	}
	result, err := r.Sidecar.Canonical(ctx, request, visioncanonical.Expected{RequestID: requestID, Scope: scope,
		SourceSHA256: src.SHA256, Provenance: r.Provenance, FreshDocument: true})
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
	var metadata map[string]any
	if result.DocumentMetadata != nil {
		if metadata, err = decodeNumberPreserving(result.DocumentMetadata); err != nil {
			return nil, nil, fmt.Errorf("document metadata: %w", err)
		}
	}
	return result, metadata, nil
}

func (r *Runner) indexRange(ctx context.Context, in Input, scope visioncanonical.Scope, task map[string]any, taskID string,
	canonical *visioncanonical.Result, modelConfig visioncanonical.IndexModelConfig) (*visioncanonical.IndexResult, error) {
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
	collection := "ragflow_" + scope.TenantID
	request := visioncanonical.IndexRequest{Schema: visioncanonical.IndexSchema, RequestID: "index-" + taskID, Scope: scope,
		Profile: visioncanonical.Profile, Task: taskJSON, Chunks: canonical.Chunks, Collection: collection,
		ModelConfig: modelConfig, EmbeddingBatchSize: r.EmbeddingBatchSize, DocBulkSize: r.DocBulkSize}
	result, err := r.Sidecar.Index(ctx, request, IndexAttempt{Collection: collection, KBID: scope.KBID, DocID: scope.DocID,
		TaskID: taskID, DocEnabled: docEnabled, Status: status, Chunks: canonical.Chunks, Objects: objects})
	if err != nil {
		return nil, fmt.Errorf("index: %w", err)
	}
	return result, nil
}

// planRequest builds the fork's queue_tasks inputs from Go's records.
func planRequest(in Input, scope visioncanonical.Scope, src visioncanonical.Source, parserConfig, kbParserConfig map[string]any) visioncanonical.PlanRequest {
	doc := map[string]any{"id": in.Doc.ID, "kb_id": in.KB.ID, "name": src.Name, "type": in.Doc.Type,
		"parser_id": in.Doc.ParserID, "parser_config": parserConfig, "size": in.Doc.Size, "location": stringValue(in.Doc.Location)}
	chunking := map[string]any{"id": in.Doc.ID, "kb_id": in.KB.ID, "parser_id": in.Doc.ParserID, "parser_config": parserConfig,
		"size": in.Doc.Size, "content_hash": stringValue(in.Doc.ContentHash), "language": stringValue(in.KB.Language),
		"embd_id": in.KB.EmbdID, "tenant_id": in.Tenant.ID, "img2txt_id": in.Tenant.Img2TxtID,
		"asr_id": in.Tenant.ASRID, "llm_id": in.Tenant.LLMID}
	docJSON, _ := json.Marshal(doc)
	kbJSON, _ := json.Marshal(kbParserConfig)
	chunkingJSON, _ := json.Marshal(chunking)
	return visioncanonical.PlanRequest{Schema: visioncanonical.PlanSchema, RequestID: "plan-" + in.Task.ID + "-" + scope.Generation,
		Profile: visioncanonical.Profile, Scope: scope, Source: src, Doc: docJSON, KBParserConfig: kbJSON,
		ChunkingConfig: chunkingJSON, CompositeModels: map[string]string{}}
}

// forkTask is the fork worker's task dict for one range (TaskService.get_task
// joins task, document, dataset and tenant).
func forkTask(in Input, scope visioncanonical.Scope, src visioncanonical.Source, taskID string, rng visioncanonical.PlanRange,
	parserConfig, kbParserConfig map[string]any, size int) map[string]any {
	return map[string]any{"id": taskID, "doc_id": in.Doc.ID, "kb_id": in.KB.ID, "tenant_id": in.Tenant.ID,
		"generation": scope.Generation, "name": src.Name, "type": in.Doc.Type, "size": size,
		"location": stringValue(in.Doc.Location), "parser_id": in.Doc.ParserID, "from_page": rng.FromPage,
		"to_page": rng.ToPage, "language": stringValue(in.KB.Language), "pagerank": in.KB.Pagerank, "llm_id": in.Tenant.LLMID,
		"embd_id": in.KB.EmbdID, "tenant_embd_id": stringValue(in.KB.TenantEmbdID), "tenant_llm_id": stringValue(in.Tenant.TenantLLMID),
		"img2txt_id": in.Tenant.Img2TxtID, "asr_id": in.Tenant.ASRID,
		"parser_config": parserConfig, "kb_parser_config": kbParserConfig}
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
