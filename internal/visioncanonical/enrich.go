package visioncanonical

import (
	"bytes"
	"context"
	"encoding/json"
	"path/filepath"
	"slices"
	"unicode/utf8"

	"ragflow/internal/forkquery/worker"
)

// EnrichSchema selects the sidecar's enrichment mode: the fork's
// TaskHandler._run_artifact_enrichment for one document, with every store
// mutation sent through the Go gateway (vision_sidecar/canonical_enrich.py).
const EnrichSchema = "fork-enrich.v1"

// VLMModelType is the model_type of the residual-VLM lane's model config.
const VLMModelType = "image2text"

// ImageModelType is the model_type of the tenant's image model in a parse
// request: the fork's figure path asks for LLMType.VISION, whose value is
// "vision" (figure_parser.py:131); the same capability bit as image2text.
const ImageModelType = "vision"

// EnrichRequest is enrichment mode's request: exactly canonical_enrich.py
// REQUEST_FIELDS. Task is the fork task dict of the enrichment row (sentinel
// pages); ObjectKeys every inventoried object of the document (the member crops
// the lane and the panels read), non-nil; VisionModelConfig is set exactly when
// the fork's vision group writer runs for the document (is_vision_enabled_for_doc);
// VLMModelConfig is the lane's model (model_type image2text), nil while the lane
// is off or its model is unresolvable, and VLMCallCap the per-run call cap (0
// without a slot). VLMUnresolvable marks a lane whose dataset model Go refused
// (the rows make get_model_config_by_id raise): the slot is nil, and the sidecar
// lets the fork's lookup fail, so the fork's own code fails the lane only when
// the document has abstain candidates.
// ParseGeneration is the row's parse generation, which the gateway serves as
// process_begin_at.
type EnrichRequest struct {
	Schema             string             `json:"schema"`
	RequestID          string             `json:"request_id"`
	Scope              Scope              `json:"scope"`
	Profile            string             `json:"profile"`
	Task               json.RawMessage    `json:"task"`
	Collection         string             `json:"collection"`
	ModelConfig        IndexModelConfig   `json:"model_config"`
	GatewayURL         string             `json:"gateway_url"`
	Settings           worker.Settings    `json:"settings"`
	ObjectKeys         [][2]string        `json:"object_keys"`
	EmbeddingBatchSize int                `json:"embedding_batch_size"`
	DocBulkSize        int                `json:"doc_bulk_size"`
	VisionModelConfig  *VisionModelConfig `json:"vision_model_config"`
	VLMModelConfig     *ChatModelConfig   `json:"vlm_model_config"`
	VLMCallCap         int                `json:"vlm_call_cap"`
	VLMUnresolvable    bool               `json:"vlm_unresolvable"`
	VLMDryRun          bool               `json:"vlm_dry_run"`
	ParseGeneration    string             `json:"parse_generation"`
}

// The outcomes enrichment mode reports (canonical_enrich.py OUTCOMES).
const (
	EnrichDone       = "done"
	EnrichAbandoned  = "abandoned"
	EnrichLaneFailed = "lane_failed"
	EnrichLeaseLost  = "lease_lost"
	EnrichDryRun     = "dry_run"
)

// EnrichVLMStats are the lane's counters: real calls, decisions reused from the
// store, error decisions, whether the cap stopped the lane, the candidates
// discovery found, and the error decisions by the facts of their call: the
// model was unavailable, it rejected the request (HTTP 4xx other than 408 and
// 429), or the call returned a reply the lane could not use. Errors minus the
// three are the lane's local errors.
type EnrichVLMStats struct {
	Calls             int64 `json:"calls"`
	Reused            int64 `json:"reused"`
	Errors            int64 `json:"errors"`
	StoppedAtCap      bool  `json:"stopped_at_cap"`
	Candidates        int64 `json:"candidates"`
	ErrorsUnavailable int64 `json:"errors_unavailable"`
	ErrorsRejected    int64 `json:"errors_rejected"`
	ErrorsUnusable    int64 `json:"errors_unusable"`
}

// enrichVLMStatKeys is stats.vlm's exact key set (canonical_enrich.py
// VLM_STAT_KEYS; golden vision_sidecar/testdata/enrich_resource_wire.json).
var enrichVLMStatKeys = []string{"calls", "reused", "errors", "stopped_at_cap", "candidates", "errors_unavailable",
	"errors_rejected", "errors_unusable"}

// EnrichStats are the run's counts (canonical_enrich.py STAT_KEYS and vlm).
type EnrichStats struct {
	Chunks          int64          `json:"chunks"`
	Unplaced        int64          `json:"unplaced"`
	Groups          int64          `json:"groups"`
	VLMGroups       int64          `json:"vlm_groups"`
	VisionWritten   int64          `json:"vision_written"`
	OrdinaryWritten int64          `json:"ordinary_written"`
	GCRemoved       int64          `json:"gc_removed"`
	StampsCleared   int64          `json:"stamps_cleared"`
	VLM             EnrichVLMStats `json:"vlm"`
}

// EnrichResult is the validated enrichment-mode result. StampVersion is set
// exactly when Outcome is done; Go cross-checks it with the stamp its gateway
// wrote.
type EnrichResult struct {
	Schema       string      `json:"schema"`
	RequestID    string      `json:"request_id"`
	Scope        Scope       `json:"scope"`
	Profile      string      `json:"profile"`
	Outcome      string      `json:"outcome"`
	ProgressMsg  string      `json:"progress_msg"`
	StampVersion *string     `json:"stamp_version"`
	Stats        EnrichStats `json:"stats"`
	Executed     []Execution `json:"executed,omitempty"`
}

// exactKeys is exactObject for an envelope with a nullable field
// (stamp_version): exactly the fields, a null value admitted.
func exactKeys(data []byte, fields ...string) bool {
	var m map[string]json.RawMessage
	if json.Unmarshal(data, &m) != nil || m == nil || len(m) != len(fields) {
		return false
	}
	for _, field := range fields {
		if _, ok := m[field]; !ok {
			return false
		}
	}
	return true
}

// maxEnrichProgressRunes is the sidecar's bound on progress_msg.
const maxEnrichProgressRunes = 4096

// CallEnrich runs enrichment mode for one document. Its writes happen through
// the gateway at request.GatewayURL; the result reports the outcome and counts.
func CallEnrich(ctx context.Context, command Command, request EnrichRequest, limits Limits) (*EnrichResult, error) {
	if ctx == nil || !filepath.IsAbs(command.Executable) || (command.Dir != "" && !filepath.IsAbs(command.Dir)) || !limits.valid() {
		return nil, ErrConfig
	}
	if !validEnrichRequest(request, limits) {
		return nil, ErrRequest
	}
	data, err := json.Marshal(request)
	if err != nil || len(data) > limits.MaxRequestBytes {
		return nil, ErrLimit
	}
	output, err := runProcess(ctx, command, data, limits.MaxResultBytes, limits.MaxStderrBytes, limits.Timeout)
	if err != nil {
		return nil, err
	}
	result, err := validateEnrichResult(output, request, limits)
	if err != nil {
		return nil, err
	}
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	return result, nil
}

// validEnrichRequest admits what the sidecar's read_enrich_request admits of
// the Go-built fields: the scope and its collection, the generation, the
// dataset's object keys without repeats, the vision slot's config, the lane's
// image2text config and a cap only with a lane, and an unresolvable lane only
// without a slot or a cap.
func validEnrichRequest(r EnrichRequest, l Limits) bool {
	if r.Schema != EnrichSchema || r.Profile != Profile || !identifier(r.RequestID, l) || !validScope(r.Scope, l) ||
		r.Collection != "ragflow_"+r.Scope.TenantID || r.ParseGeneration != r.Scope.Generation || len(r.Task) == 0 ||
		r.ObjectKeys == nil || r.VLMCallCap < 0 ||
		r.EmbeddingBatchSize < 1 || r.EmbeddingBatchSize > 1024 || r.DocBulkSize < 1 || r.DocBulkSize > 1024 {
		return false
	}
	seen := make(map[[2]string]bool, len(r.ObjectKeys))
	for _, key := range r.ObjectKeys {
		if key[0] != r.Scope.KBID || !identifier(key[1], l) || seen[key] {
			return false
		}
		seen[key] = true
	}
	if m := r.VisionModelConfig; m != nil && (m.ModelType != VisionModelType || !identifier(m.Ref, l) || m.MaxTokens < 0) {
		return false
	}
	if m := r.VLMModelConfig; m == nil {
		return r.VLMCallCap == 0
	}
	if r.VLMUnresolvable {
		return false
	}
	vlm := *r.VLMModelConfig
	vlm.ModelType = ChatModelType
	return r.VLMModelConfig.ModelType == VLMModelType && validChatField(&vlm, l)
}

// validateEnrichResult checks the result's envelope and values: the request's
// identity, a known outcome (dry_run only for a dry run), done exactly with a
// stamp of the version pattern, a bounded message and non-negative counts.
func validateEnrichResult(data []byte, request EnrichRequest, limits Limits) (*EnrichResult, error) {
	if err := inspectJSON(data, limits); err != nil {
		return nil, ErrResult
	}
	fields := []string{"schema", "request_id", "scope", "profile", "outcome", "progress_msg", "stamp_version", "stats"}
	if raw := rawField(data, "executed"); raw != nil {
		fields = append(fields, "executed")
		if !validExecuted(raw) {
			return nil, ErrResult
		}
	}
	stats := rawField(data, "stats")
	if !exactKeys(data, fields...) || !exactObject(rawField(data, "scope"), "tenant_id", "kb_id", "doc_id", "generation") ||
		!exactObject(stats, "chunks", "unplaced", "groups", "vlm_groups", "vision_written", "ordinary_written", "gc_removed",
			"stamps_cleared", "vlm") ||
		!exactObject(rawField(stats, "vlm"), enrichVLMStatKeys...) {
		return nil, ErrResult
	}
	decoder := json.NewDecoder(bytes.NewReader(data))
	decoder.DisallowUnknownFields()
	var result EnrichResult
	if decoder.Decode(&result) != nil {
		return nil, ErrResult
	}
	if result.Schema != EnrichSchema || result.RequestID != request.RequestID || result.Scope != request.Scope ||
		result.Profile != request.Profile || utf8.RuneCountInString(result.ProgressMsg) > maxEnrichProgressRunes {
		return nil, ErrResult
	}
	outcomes := []string{EnrichDone, EnrichAbandoned, EnrichLaneFailed, EnrichLeaseLost}
	if request.VLMDryRun {
		outcomes = []string{EnrichDryRun}
	}
	if !slices.Contains(outcomes, result.Outcome) {
		return nil, ErrResult
	}
	if (result.Outcome == EnrichDone) != (result.StampVersion != nil) ||
		(result.StampVersion != nil && !enrichmentVersionPattern.MatchString(*result.StampVersion)) {
		return nil, ErrResult
	}
	s := result.Stats
	for _, n := range []int64{s.Chunks, s.Unplaced, s.Groups, s.VLMGroups, s.VisionWritten, s.OrdinaryWritten, s.GCRemoved,
		s.StampsCleared, s.VLM.Calls, s.VLM.Reused, s.VLM.Errors, s.VLM.Candidates, s.VLM.ErrorsUnavailable, s.VLM.ErrorsRejected,
		s.VLM.ErrorsUnusable} {
		if n < 0 {
			return nil, ErrResult
		}
	}
	if v := s.VLM; v.ErrorsUnavailable+v.ErrorsRejected+v.ErrorsUnusable > v.Errors {
		return nil, ErrResult
	}
	return &result, nil
}
