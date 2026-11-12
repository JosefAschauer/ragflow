package forkrun

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"net/http"
	"strings"
	"time"

	"go.uber.org/zap"

	"ragflow/internal/common"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"
	"ragflow/internal/forkquery/worker"
	"ragflow/internal/ingestion/forkindex"
	"ragflow/internal/visioncanonical"
)

// EnrichBudget bounds one enrichment call: canonical_bootstrap.BUDGETS["enrich"]
// (3 h) with the index call's margin, so the sidecar's own deadline fires first.
const EnrichBudget = 3*time.Hour + time.Minute

// EnrichSidecar runs enrichment mode; ProcessSidecar implements it, tests
// substitute recorded calls.
type EnrichSidecar interface {
	Enrich(ctx context.Context, request visioncanonical.EnrichRequest, attempt EnrichAttempt) (*EnrichCall, error)
}

// EnrichAttempt is what the enrichment gateway admits for one row, before the
// document's point ids are read: the scope, the stamp's generation and version,
// the lane's model, the document's inventory, the dataset's vision collection
// (admitted only when it exists) and the store routes.
type EnrichAttempt struct {
	Collection, KBID, DocID, TaskID string
	Generation, ExpectedVersion     string
	// VLM is the lane's model, nil while the lane is off.
	VLM *forkindex.ChatModel
	// ObjectKeys are the document's inventoried objects.
	ObjectKeys [][2]string
	// VisionCollection is the dataset's vision collection name; the attempt
	// admits it when it exists, with the dataset's recorded settings.
	VisionCollection string
	Recorded         func(ctx context.Context) (map[string]string, error)
	Record           func(ctx context.Context, snapshot map[string]string) error
	// SettingsGeneration is the generation the parse read; CurrentGeneration
	// reads the current one (the settings fence).
	SettingsGeneration int64
	CurrentGeneration  func(ctx context.Context) (int64, error)
	// The gateway's enrichment routes (forkindex.Gateway).
	Document     func(ctx context.Context) (forkindex.EnrichmentDocument, error)
	WriteVersion func(ctx context.Context, version string) (int64, error)
	Decisions    forkindex.DecisionStore
	ObjectExists func(ctx context.Context, bucket, key string) (bool, error)
	PutObject    func(ctx context.Context, bucket, key string, body []byte) error
	GetObject    func(ctx context.Context, bucket, key string) ([]byte, error)
}

// EnrichCall is one enrichment call's account: the validated result (nil when
// the call failed), the call's error, the gateway's first refusal and backend
// failure, the stamp it wrote and the call cap the request sent.
type EnrichCall struct {
	Result  *visioncanonical.EnrichResult
	Err     error
	Refusal error
	Backend string
	Stamp   string
	CapUsed int
}

// EnrichInput is one enrichment row and its document's loaded context.
type EnrichInput struct {
	Row     *entity.Task
	Verdict EnrichmentVerdict
	Doc     *entity.Document
	KB      *entity.Knowledgebase
	Tenant  *entity.Tenant
}

// Enrich runs the fork's artifact enrichment of one row (design §3.1 step 4):
// the configs the parse planned with, the embedding and (for a document the
// fork's vision writer runs on) vision models, the lane's VLM, the document's
// inventory; then one enrichment call. An error is a failure before the call.
func (r *Runner) Enrich(ctx context.Context, in EnrichInput) (*EnrichCall, error) {
	if r.Enricher == nil {
		return nil, errors.New("fork profile: no enrichment sidecar is configured")
	}
	doc, kb, v := in.Doc, in.KB, in.Verdict
	profile, err := r.Store.Profile(ctx, kb.ID)
	if err != nil {
		return nil, fmt.Errorf("fork profile: %w", err)
	}
	if profile == nil || profile.Profile != entity.ForkProfileV1 {
		return nil, errors.New("fork profile: dataset has no fork profile")
	}
	docConfig, err := r.Store.DocumentConfig(ctx, doc.ID)
	if err != nil {
		return nil, fmt.Errorf("fork profile: document config: %w", err)
	}
	parserConfig, kbParserConfig := PlanConfigs(profile, docConfig)
	needs := modelNeeds{}
	if v.VisionForDoc {
		needs.vision = true
		needs.settings = &visioncanonical.VisionSettings{RetrievalID: effectiveVisionRef(parserConfig, kbParserConfig)}
	}
	defaults, err := r.Store.TenantDefaults(ctx, in.Tenant.ID)
	if err != nil {
		return nil, fmt.Errorf("fork profile: tenant default models: %w", err)
	}
	models, err := admitModels(ctx, r.Models, r.ChatMode, r.ChatStubURL, in.Tenant.ID, kb, defaults.LLMID, needs)
	if err != nil {
		return nil, err
	}
	var vlm *visioncanonical.ChatModelConfig
	capUsed, unresolvable := 0, false
	if v.VLMModel != "" {
		model, err := r.Models.Image2TextConfig(ctx, in.Tenant.ID, v.VLMModel)
		switch {
		case errors.Is(err, ErrVLMModelRefused):
			// The fork's lookup raises for these rows and its lane treats the model as
			// unresolvable (artifact_enrichment.py:1157-1163): the run still writes the
			// deterministic groups and fails the lane only when there are candidates.
			unresolvable = true
		case err != nil:
			return nil, fmt.Errorf("fork profile: enrichment lane model: %w", err)
		case model.Ref != v.VLMModel || model.ModelType != visioncanonical.VLMModelType:
			return nil, fmt.Errorf("fork profile: enrichment lane model resolved to %q (%s), not %q", model.Ref, model.ModelType, v.VLMModel)
		default:
			if model, err = ChatEndpoint(model, r.ChatMode, r.ChatStubURL); err != nil {
				return nil, err
			}
			if r.ChatMode == visioncanonical.ChatModeCloud {
				if err := r.requireChatKey(); err != nil {
					return nil, err
				}
			}
			vlm, capUsed = &model, r.VLMCallCap
		}
	}
	inventory, err := r.Store.ObjectInventory(ctx, doc.ID)
	if err != nil {
		return nil, fmt.Errorf("fork profile: object inventory: %w", err)
	}
	for _, key := range inventory {
		if key[0] != kb.ID {
			return nil, fmt.Errorf("fork profile: inventoried object %s/%s is outside the dataset's bucket", key[0], key[1])
		}
	}
	scope := visioncanonical.Scope{TenantID: in.Tenant.ID, KBID: kb.ID, DocID: doc.ID, Generation: v.Generation}
	task := forkTask(Input{Doc: doc, KB: kb, Tenant: in.Tenant, Defaults: defaults}, scope, visioncanonical.Source{Name: docName(doc)}, in.Row.ID,
		visioncanonical.PlanRange{FromPage: EnrichmentPage, ToPage: EnrichmentPage}, parserConfig, kbParserConfig, int(doc.Size))
	taskJSON, err := json.Marshal(task)
	if err != nil {
		return nil, err
	}
	collection := TenantCollection(in.Tenant.ID)
	request := visioncanonical.EnrichRequest{Schema: visioncanonical.EnrichSchema, RequestID: "enrich-" + in.Row.ID, Scope: scope,
		Profile: visioncanonical.Profile, Task: taskJSON, Collection: collection, ModelConfig: models.embedding,
		Settings: worker.Settings{Qdrant: r.QdrantTextSparse}, ObjectKeys: inventory, EmbeddingBatchSize: r.EmbeddingBatchSize,
		DocBulkSize: r.DocBulkSize, VLMModelConfig: vlm, VLMCallCap: capUsed, VLMUnresolvable: unresolvable,
		ParseGeneration: v.Generation}
	if models.vision != nil {
		model := models.vision.model
		request.VisionModelConfig = &model
	}
	docID, kbID, rowID := doc.ID, kb.ID, in.Row.ID
	attempt := EnrichAttempt{Collection: collection, KBID: kbID, DocID: docID, TaskID: rowID, Generation: v.Generation,
		ExpectedVersion: v.ExpectedVersion, ObjectKeys: inventory, VisionCollection: collection + "_" + kbID + "_vision",
		Recorded: func(ctx context.Context) (map[string]string, error) { return r.Store.VisionSettings(ctx, kbID) },
		Record: func(ctx context.Context, snapshot map[string]string) error {
			return r.Store.RecordVisionSettings(ctx, kbID, snapshot)
		},
		SettingsGeneration: v.SettingsGeneration,
		CurrentGeneration:  func(ctx context.Context) (int64, error) { return r.Store.SettingsGeneration(ctx, kbID) },
		Document: func(ctx context.Context) (forkindex.EnrichmentDocument, error) {
			return r.Enrichment.LiveDocument(ctx, docID)
		},
		WriteVersion: func(ctx context.Context, version string) (int64, error) {
			return r.Enrichment.WriteVersion(ctx, docID, version)
		},
		Decisions:    forkindex.SQLDecisionStore{DB: r.Enrichment.DB},
		ObjectExists: r.Store.ObjectExists,
		PutObject: func(ctx context.Context, bucket, key string, body []byte) error {
			if err := r.Store.RecordObject(ctx, docID, kbID, rowID, bucket, key); err != nil {
				return fmt.Errorf("inventory object %s/%s: %w", bucket, key, err)
			}
			return r.Store.PutObject(ctx, bucket, key, body)
		},
		GetObject: r.Store.GetObject}
	if vlm != nil {
		attempt.VLM = &forkindex.ChatModel{Name: vlm.LLMName, Mode: r.ChatMode, InputLimit: maxIndexRequest}
	}
	call, err := r.Enricher.Enrich(ctx, request, attempt)
	if call != nil {
		call.CapUsed = capUsed
	}
	return call, err
}

// effectiveVisionRef is the vision_retrieval_id of the fork's
// _effective_vision_parser_config (task_executor.py:427): the dataset's value
// when it is set, else the document's.
func effectiveVisionRef(parserConfig, kbParserConfig map[string]any) string {
	ref := parserConfig["vision_retrieval_id"]
	if kbRef, ok := kbParserConfig["vision_retrieval_id"]; ok && kbRef != nil {
		ref = kbRef
	}
	text, _ := ref.(string)
	return text
}

// enrichmentCheckpoint refuses the task checkpoint route on an enrichment
// attempt: the row's chunk_ids is Go's verdict, and the fork's enrichment run
// never checkpoints.
type enrichmentCheckpoint struct{}

var errEnrichmentCheckpoint = errors.New("forkindex: an enrichment row has no chunk checkpoint")

func (enrichmentCheckpoint) ChunkIDs(context.Context, string) (*string, error) {
	return nil, errEnrichmentCheckpoint
}

func (enrichmentCheckpoint) SetChunkIDs(context.Context, string, *string) error {
	return errEnrichmentCheckpoint
}

// Enrich runs one enrichment call (design Q4 ordering): the document's text
// and vision point ids, then the tenant lock, the settings fence and the
// gateway for the call. The gateway is stopped after the call and never
// compensated: the fork's run converges by re-running (design §3). Errors are
// failures before the call; the call's own outcome is in EnrichCall. The
// child admission is taken from before the point reads until the call
// returned, so it outlives the tenant lock; its size and parent bytes are
// the request (one call per document). A child killed while it was the
// cgroup is the permanent refusal, returned as the error.
func (p *ProcessSidecar) Enrich(ctx context.Context, request visioncanonical.EnrichRequest, attempt EnrichAttempt) (*EnrichCall, error) {
	if (attempt.VLM != nil) != (request.VLMModelConfig != nil) {
		return nil, errors.New("enrich: the request and the attempt disagree on the VLM model")
	}
	size := marshalledLen(request)
	grant, command, err := p.admit(ctx, childTake{Kind: "enrich", DocID: attempt.DocID, N: size, ParentBytes: size})
	if err != nil {
		return nil, err
	}
	defer grant.Release()
	client, err := qdrant.NewClient(p.QdrantURL, p.HTTPClient)
	if err != nil {
		return nil, err
	}
	enrichment := forkindex.EnrichmentAttempt{Generation: attempt.Generation, ExpectedVersion: attempt.ExpectedVersion,
		VLM: attempt.VLM, DryRun: request.VLMDryRun}
	scope := qdrant.Scope{DatasetID: attempt.KBID, DocID: attempt.DocID}
	if enrichment.TextChunkIDs, err = documentPointIDs(ctx, client, attempt.Collection, scope, true); err != nil {
		return nil, fmt.Errorf("enrich: text points: %w", err)
	}
	gatewayAttempt := forkindex.Attempt{Collection: attempt.Collection, KBID: attempt.KBID, DocID: attempt.DocID,
		TaskID: attempt.TaskID, DocEnabled: true, ObjectKeys: attempt.ObjectKeys, Enrichment: &enrichment}
	var vision *VisionAttempt
	exists, err := client.CollectionExists(ctx, attempt.VisionCollection)
	if err != nil {
		return nil, fmt.Errorf("enrich: vision collection check: %w", err)
	}
	if exists {
		// The fork's GC deletes stale groups from an existing vision collection
		// whether or not the document is vision-on: the attempt admits it with
		// the dataset's recorded settings (S2 hand-off F4).
		recorded, err := attempt.Recorded(ctx)
		if err != nil {
			return nil, fmt.Errorf("enrich: recorded vision settings: %w", err)
		}
		if len(recorded) == 0 {
			return nil, ErrVisionSettingsUnrecorded
		}
		if enrichment.VisionPointIDs, err = documentPointIDs(ctx, client, attempt.VisionCollection, scope, false); err != nil {
			return nil, fmt.Errorf("enrich: vision points: %w", err)
		}
		gatewayAttempt.VisionCollection, gatewayAttempt.VisionSettings = attempt.VisionCollection, recorded
		vision = &VisionAttempt{Collection: attempt.VisionCollection, Settings: recorded, Recorded: attempt.Recorded, Record: attempt.Record}
	}

	held, release, err := p.tenantLock(attempt.Collection).Exclusive(ctx)
	if err != nil {
		return nil, fmt.Errorf("collection lock: %w", err)
	}
	defer release()
	if err := checkSettingsGeneration(held, IndexAttempt{SettingsGeneration: attempt.SettingsGeneration,
		CurrentGeneration: attempt.CurrentGeneration}); err != nil {
		return nil, leaseError(held, err)
	}
	gateway, err := forkindex.New(gatewayAttempt, p.QdrantURL, p.HTTPClient, p.State, enrichmentCheckpoint{}, p.RemoveObj,
		func() bool { return held.Err() != nil })
	if err != nil {
		return nil, err
	}
	gateway.Document, gateway.WriteVersion, gateway.Decisions = attempt.Document, attempt.WriteVersion, attempt.Decisions
	gateway.LeaseAlive = func() bool { return ctx.Err() == nil }
	gateway.ObjectExists, gateway.PutObject, gateway.GetObject = attempt.ObjectExists, attempt.PutObject, attempt.GetObject
	if vision != nil {
		gateway.VisionSettings = p.visionSettingsGate(vision)
	}
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		return nil, err
	}
	server := &http.Server{Handler: gateway, ReadHeaderTimeout: 10 * time.Second, ReadTimeout: 2 * time.Minute}
	served := make(chan struct{})
	go func() {
		defer close(served)
		_ = server.Serve(listener)
	}()
	request.GatewayURL = "http://" + listener.Addr().String()

	result, callErr := visioncanonical.CallEnrich(held, command, request, p.Limits.Enrich)
	stopCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), p.StopTimeout)
	defer cancel()
	stopErr := gateway.Stop(stopCtx)
	if server.Shutdown(stopCtx) != nil {
		_ = server.Close()
	}
	<-served
	if refusal := grant.Refusal(); refusal != nil {
		return nil, refusal
	}
	call := &EnrichCall{Result: result, Err: leaseError(held, callErr), Refusal: gateway.Refusal(), Backend: gateway.BackendFailure(),
		Stamp: gateway.Stamp()}
	if stopErr != nil {
		call.Err = errors.Join(call.Err, fmt.Errorf("stop gateway: %w", stopErr))
	}
	if call.Refusal != nil {
		common.Warn("fork enrichment gateway refused a sidecar request", zap.String("task_id", attempt.TaskID),
			zap.String("doc_id", attempt.DocID), zap.Error(call.Refusal))
	}
	if call.Backend != "" {
		common.Warn("fork enrichment gateway check failed on a backend", zap.String("task_id", attempt.TaskID),
			zap.String("doc_id", attempt.DocID), zap.String("failure", call.Backend))
	}
	return call, nil
}

// documentPointIDs reads the external ids (payload id) of every point of the
// document in the collection; for the text collection without the document's
// group points and compiled products (the fork loader's must_not on
// artifact_group_kind and compile_kwd, artifact_enrichment.py:165), which the
// gateway would otherwise treat as members.
func documentPointIDs(ctx context.Context, client *qdrant.Client, collection string, scope qdrant.Scope, text bool) ([]string, error) {
	var ids []string
	var offset any
	for {
		page, err := client.ScrollPoints(ctx, collection, scope, qdrant.ScrollOptions{Offset: offset, Limit: 256,
			PayloadFields: []string{"id", "artifact_group_kind", "compile_kwd"}})
		if err != nil {
			return nil, err
		}
		for _, point := range page.Points {
			if text && (truthyPayload(point.Payload["artifact_group_kind"]) || truthyPayload(point.Payload["compile_kwd"])) {
				continue
			}
			id, ok := point.Payload["id"].(string)
			if !ok || id == "" {
				return nil, fmt.Errorf("point %v of document %s has no payload id", point.ID, scope.DocID)
			}
			ids = append(ids, id)
		}
		if page.NextOffset == nil {
			return ids, nil
		}
		if len(page.Points) == 0 || fmt.Sprint(page.NextOffset) == fmt.Sprint(offset) {
			return nil, errors.New("nonadvancing Qdrant scroll cursor")
		}
		offset = page.NextOffset
	}
}

// truthyPayload is Python truthiness for a payload value: the fork's
// belt-and-suspenders skip (`if chunk.get("artifact_group_kind") or
// chunk.get("compile_kwd")`).
func truthyPayload(value any) bool {
	switch v := value.(type) {
	case nil:
		return false
	case string:
		return v != ""
	case bool:
		return v
	case []any:
		return len(v) > 0
	case map[string]any:
		return len(v) > 0
	case json.Number:
		return v.String() != "0" && v.String() != "0.0"
	case float64:
		return v != 0
	default:
		return true
	}
}

// documentStaleCode is the sidecar's exit code when the version stamp found the
// document no longer current (the gateway's 409 {"stale": true}).
const documentStaleCode = "document_stale"

// ClassifyEnrichment turns one enrichment run into the row's terminal write, in
// the order of design §3.1 step 5: (i) a run whose lease ended writes nothing
// (nil: the message is left for redelivery and the 0.01 row resumed), whatever
// the sidecar said; (ii) a gateway refusal is the refused row whatever the exit
// code, and so is the admission's ErrChildTooLarge; (iii) any other failure
// before or of the call is retryable, read from the
// gateway's backend failure, whatever the exit code, and the process result (a
// document_stale exit abandons); (iv) done requires
// the stamp the gateway wrote, and any other disagreement is a stamp mismatch;
// abandoned and lane_failed take their cause from the outcome and the lane's
// counts, never from the message.
func ClassifyEnrichment(leaseLost bool, call *EnrichCall, setupErr error, duration float64) *EnrichmentTerminal {
	if leaseLost {
		return nil
	}
	failed := func(msg, cause string) *EnrichmentTerminal {
		return &EnrichmentTerminal{Progress: -1, Message: msg, Cause: cause, Duration: duration}
	}
	if errors.Is(setupErr, ErrChildTooLarge) {
		// The admission's one permanent refusal: terminal, never re-queued, no
		// retry budget burnt (r3 F2).
		return failed("admission: "+setupErr.Error(), EnrichmentRefused)
	}
	if setupErr != nil {
		return failed("setup: "+setupErr.Error(), EnrichmentRetryable)
	}
	if call == nil {
		return failed("sidecar: no call was made", EnrichmentRetryable)
	}
	if call.Refusal != nil {
		msg := call.Refusal.Error()
		if !strings.HasPrefix(msg, "gateway refused: ") {
			msg = "gateway refused: " + msg
		}
		return failed(msg, EnrichmentRefused)
	}
	if call.Err != nil {
		switch code := visioncanonical.FailureCode(call.Err); {
		case code == documentStaleCode:
			return failed("abandoned: reparsed (the version stamp found the document stale)", EnrichmentAbandoned)
		case call.Backend != "":
			return failed("backend: "+call.Backend, EnrichmentRetryable)
		case code != "":
			return failed("sidecar: "+code, EnrichmentRetryable)
		default:
			return failed("sidecar: "+call.Err.Error(), EnrichmentRetryable)
		}
	}
	if call.Backend != "" {
		// The fork's lane catches every exception as a lane failure
		// (task_handler.py), so a backend failure behind an exit 0 is the
		// transient, not the lane's model.
		return failed("backend: "+call.Backend, EnrichmentRetryable)
	}
	result := call.Result
	stamped := result.StampVersion != nil && call.Stamp != "" && *result.StampVersion == call.Stamp
	if (result.Outcome == visioncanonical.EnrichDone) != stamped || (result.Outcome != visioncanonical.EnrichDone && call.Stamp != "") {
		return failed(fmt.Sprintf("stamp mismatch: outcome %s, the gateway wrote %q", result.Outcome, call.Stamp), EnrichmentRefused)
	}
	switch result.Outcome {
	case visioncanonical.EnrichDone:
		return &EnrichmentTerminal{Progress: 1, Message: result.ProgressMsg, Duration: duration}
	case visioncanonical.EnrichAbandoned:
		return failed("abandoned: "+result.ProgressMsg, EnrichmentAbandoned)
	case visioncanonical.EnrichLaneFailed:
		vlm := result.Stats.VLM
		cause := LaneUnresolvableModel
		switch {
		case vlm.Errors > 0:
			cause = LaneError
		case vlm.StoppedAtCap:
			cause = LaneCapped
		}
		t := failed(fmt.Sprintf("lane: %s (calls %d, reused %d, errors %d, candidates %d, cap %d)", cause, vlm.Calls, vlm.Reused,
			vlm.Errors, vlm.Candidates, call.CapUsed), EnrichmentLaneFailed)
		t.Lane = &EnrichmentLane{Cause: cause, CapUsed: call.CapUsed}
		return t
	default:
		// lease_lost while Go's lease held, or an outcome this kind never asks for.
		return failed("sidecar: outcome "+result.Outcome+" while the run lease is held", EnrichmentRetryable)
	}
}
