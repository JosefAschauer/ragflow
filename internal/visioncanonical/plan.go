package visioncanonical

import (
	"bytes"
	"context"
	"encoding/json"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"unicode/utf8"
)

// PlanSchema selects the sidecar's plan mode: the vendored fork's own
// queue_tasks computes the document's parse-task split and admission verdict.
const PlanSchema = "fork-plan.v1"

// PlanRequest is the plan-mode request. Doc, KBParserConfig, ChunkingConfig
// and CompositeModels are the fork-shaped records queue_tasks reads; Go builds
// them from its own tables and never reinterprets them here.
type PlanRequest struct {
	Schema          string            `json:"schema"`
	RequestID       string            `json:"request_id"`
	Profile         string            `json:"profile"`
	Scope           Scope             `json:"scope"`
	Source          Source            `json:"source"`
	Doc             json.RawMessage   `json:"doc"`
	KBParserConfig  json.RawMessage   `json:"kb_parser_config"`
	ChunkingConfig  json.RawMessage   `json:"chunking_config"`
	CompositeModels map[string]string `json:"composite_models"`
	// VisionGeneration is the caller's ProfileSnapshot vision generation: the
	// fork stamps every task row it queues with it (task_service.queue_tasks
	// reads it through KnowledgebaseService.get_vision_state).
	VisionGeneration int32 `json:"vision_generation"`
}

// PlanRange is one fork parse task: the page (or row) range and its digest.
type PlanRange struct {
	FromPage int64  `json:"from_page"`
	ToPage   int64  `json:"to_page"`
	Digest   string `json:"digest"`
}

// SparseModelSPLADE is the only learned-sparse model the lab provisions
// (canonical_index.py SPLADE_MODEL).
const SparseModelSPLADE = "naver/splade-v3-distilbert"

// VisionSettings are the effective vision settings the fork resolves for a
// document: exactly the ones that change the vision collection's schema or the
// stored vectors, which the gateway records per dataset. The sparse model id is
// empty while sparse is off.
type VisionSettings struct {
	Quantization  string `json:"vision_quantization"`
	SparseMode    string `json:"vision_sparse_mode"`
	SparseModelID string `json:"vision_sparse_model_id"`
	RetrievalID   string `json:"vision_retrieval_id"`
}

// Map is the snapshot the gateway records and compares.
func (v VisionSettings) Map() map[string]string {
	return map[string]string{"vision_quantization": v.Quantization, "vision_sparse_mode": v.SparseMode,
		"vision_sparse_model_id": v.SparseModelID, "vision_retrieval_id": v.RetrievalID}
}

// PlanEnrichment is the fork's artifact-enrichment verdict for the document,
// computed by plan mode from the fork's own functions (vision_rag.py) on the
// raw document and dataset configs. Enabled is is_artifact_enrichment_enabled_for_doc;
// ExpectedVersion is expected_artifact_enrichment_version, the stamp a finished
// enrichment writes (the enqueue skips a document whose stored version equals
// it); VLMModel is artifact_enrichment_vlm_model_for_doc, the dataset's pick as
// stored ("" while the residual-VLM lane is off): a 32-hex tenant_model id when
// Enabled, otherwise the plan carries RefusalEnrichmentVLMModel (the fork
// accepts any string there and still parses a document whose enrichment is
// off); VisionForDoc is the raw is_vision_enabled_for_doc the fork's vision
// group writer gates on, which differs from PlanResult.Vision for a document
// type the sidecar does not render.
type PlanEnrichment struct {
	Enabled         bool   `json:"enabled"`
	ExpectedVersion string `json:"expected_version"`
	VLMModel        string `json:"vlm_model"`
	VisionForDoc    bool   `json:"vision_for_doc"`
}

// PlanResult is the fork's split, in queue_tasks order, and the stages the
// document needs that are not admitted yet (fail closed). Vision is the
// per-document predicate: the fork runs its vision step for the document's
// ranges, with VisionSettings as its effective settings (nil otherwise). TOC is
// the fork's per-document predicate for building a table-of-contents chunk in
// each range (task_handler.py:1003). Enrichment is the artifact-enrichment
// verdict the parse run records for the follow-up. FigureDescription is the
// fork's per-document predicate for asking the tenant's VISION default
// (canonical.describes_figures): the parse then needs the tenant's image model.
// LLMExtras is whether the document runs a chunk extra that calls the chat
// model (keywords, questions, metadata; canonical.llm_extras), and ChatLLMID
// the chat model those extras and a TOC resolve: the document's parser_config.llm_id,
// else the tenant's, as a string of at most 512 characters ("" when there is
// none or the sidecar could not carry it; the latter is refused as
// RefusalChatLLMID).
type PlanResult struct {
	Schema            string          `json:"schema"`
	RequestID         string          `json:"request_id"`
	Scope             Scope           `json:"scope"`
	Profile           string          `json:"profile"`
	Ranges            []PlanRange     `json:"ranges"`
	Refused           []string        `json:"refused"`
	QueueSuffix       string          `json:"queue_suffix"`
	Vision            bool            `json:"vision"`
	VisionSettings    *VisionSettings `json:"vision_settings"`
	TOC               bool            `json:"toc"`
	Enrichment        PlanEnrichment  `json:"enrichment"`
	FigureDescription bool            `json:"figure_description"`
	LLMExtras         bool            `json:"llm_extras"`
	ChatLLMID         string          `json:"chat_llm_id"`
}

// RefusalChatLLMID is the plan refusal of an extras document whose effective
// chat model id is no string of at most 512 characters
// (canonical_plan.admission). RefusalTagKB refuses a dataset with tag sets.
const (
	RefusalChatLLMID = "chat_llm_id"
	RefusalTagKB     = "tag_kb"
)

// maxChatLLMIDRunes is the verdicts' bound on chat_llm_id, in characters (the
// chat slot's ref bound).
const maxChatLLMIDRunes = 512

// RefusalEnrichmentVLMModel is the plan refusal of an enrichment-enabled
// document whose dataset names a VLM model that is not a tenant_model id
// (canonical_plan.admission). A result with Enabled, a non-empty VLMModel of
// another shape and no such refusal is ErrResult.
const RefusalEnrichmentVLMModel = "artifact_enrichment_vlm_model"

var (
	digestPattern = regexp.MustCompile(`^[0-9a-f]{16}$`)
	// enrichmentVersionPattern is the shape of expected_artifact_enrichment_version
	// ("7", "7.vlm1.<10 hex>", "7.hp1"), bounded by the 32-char column. Go's $
	// is end of text (RE2): a trailing newline is refused.
	enrichmentVersionPattern = regexp.MustCompile(`^[0-9A-Za-z.]{1,32}$`)
	// tenantModelID is the 32-hex id the lane resolves (Image2TextConfig).
	tenantModelID = regexp.MustCompile(`^[0-9a-f]{32}$`)
)

// CallPlan runs plan mode for one document and returns the validated result.
func CallPlan(ctx context.Context, command Command, request PlanRequest, limits Limits) (*PlanResult, error) {
	if ctx == nil || !filepath.IsAbs(command.Executable) || (command.Dir != "" && !filepath.IsAbs(command.Dir)) || !limits.valid() {
		return nil, ErrConfig
	}
	if request.Schema != PlanSchema || !identifier(request.RequestID, limits) || !validScope(request.Scope, limits) ||
		request.VisionGeneration < 0 {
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
	result, err := validatePlanResult(output, request, limits)
	if err != nil {
		return nil, err
	}
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	return result, nil
}

// maxRefusalLabelBytes is the longest refusal label the fork's admission()
// can emit, in plan and admit mode alike: "parser:" + a parser id
// (canonical_plan.check_doc: at most 64 ASCII bytes) + "/" + a layout label
// (canonical_plan._label: at most 128 characters of up to 4 UTF-8 bytes). A
// label the sidecar can legitimately emit is never a result error.
const maxRefusalLabelBytes = len("parser:") + 64 + len("/") + 128*4

// refusalLabel reports whether stage is a refusal label the sidecar can emit.
func refusalLabel(stage string) bool {
	return identifier(stage, Limits{MaxIdentifierBytes: maxRefusalLabelBytes})
}

func validatePlanResult(data []byte, request PlanRequest, limits Limits) (*PlanResult, error) {
	if err := inspectJSON(data, limits); err != nil {
		return nil, ErrResult
	}
	if !planEnvelope(data) {
		return nil, ErrResult
	}
	var envelope struct {
		Scope          json.RawMessage   `json:"scope"`
		Ranges         []json.RawMessage `json:"ranges"`
		VisionSettings json.RawMessage   `json:"vision_settings"`
		Enrichment     json.RawMessage   `json:"enrichment"`
	}
	if json.Unmarshal(data, &envelope) != nil || !exactObject(envelope.Scope, "tenant_id", "kb_id", "doc_id", "generation") ||
		!exactObject(envelope.Enrichment, "enabled", "expected_version", "vlm_model", "vision_for_doc") {
		return nil, ErrResult
	}
	if !isNull(envelope.VisionSettings) && !exactObject(envelope.VisionSettings, "vision_quantization", "vision_sparse_mode",
		"vision_sparse_model_id", "vision_retrieval_id") {
		return nil, ErrResult
	}
	for _, r := range envelope.Ranges {
		if !exactObject(r, "from_page", "to_page", "digest") {
			return nil, ErrResult
		}
	}
	decoder := json.NewDecoder(bytes.NewReader(data))
	decoder.DisallowUnknownFields()
	var result PlanResult
	if decoder.Decode(&result) != nil {
		return nil, ErrResult
	}
	if result.Schema != PlanSchema || result.RequestID != request.RequestID || result.Scope != request.Scope ||
		result.Profile != request.Profile || result.Ranges == nil || result.Refused == nil ||
		(result.QueueSuffix != "common" && result.QueueSuffix != "resume") {
		return nil, ErrResult
	}
	for _, r := range result.Ranges {
		if r.FromPage < 0 || r.ToPage <= r.FromPage || !digestPattern.MatchString(r.Digest) {
			return nil, ErrResult
		}
	}
	if result.Vision != (result.VisionSettings != nil) || (result.VisionSettings != nil && !validVisionSettings(*result.VisionSettings, limits)) {
		return nil, ErrResult
	}
	if !validEnrichment(result.Enrichment, result.Refused, limits) || utf8.RuneCountInString(result.ChatLLMID) > maxChatLLMIDRunes {
		return nil, ErrResult
	}
	seen := make(map[string]bool, len(result.Refused))
	for _, stage := range result.Refused {
		if !refusalLabel(stage) || seen[stage] {
			return nil, ErrResult
		}
		seen[stage] = true
	}
	return &result, nil
}

// validEnrichment admits the verdict shapes the fork's functions produce: the
// version within the column; the model "" or an identifier (the dataset's pick
// as stored, any string in the fork); and, when the lane would run (Enabled with
// a model), either a tenant_model id or the named refusal beside it.
func validEnrichment(e PlanEnrichment, refused []string, l Limits) bool {
	if !enrichmentVersionPattern.MatchString(e.ExpectedVersion) || (e.VLMModel != "" && !identifier(e.VLMModel, l)) {
		return false
	}
	if e.Enabled && e.VLMModel != "" && !tenantModelID.MatchString(e.VLMModel) && !slices.Contains(refused, RefusalEnrichmentVLMModel) {
		return false
	}
	return true
}

// planEnvelope requires exactly the plan result's keys; only vision_settings
// may be null.
func planEnvelope(data []byte) bool {
	var m map[string]json.RawMessage
	if json.Unmarshal(data, &m) != nil || len(m) != 14 {
		return false
	}
	for _, field := range []string{"schema", "request_id", "scope", "profile", "ranges", "refused", "queue_suffix", "vision", "toc",
		"enrichment", "figure_description", "llm_extras", "chat_llm_id"} {
		if v, ok := m[field]; !ok || isNull(v) {
			return false
		}
	}
	_, ok := m["vision_settings"]
	return ok
}

func isNull(raw json.RawMessage) bool { return bytes.Equal(bytes.TrimSpace(raw), []byte("null")) }

// validVisionSettings admits the lab's vision scope: quantization none, int8
// or binary; sparse off (no model id) or sentence_transformers with the
// provisioned SPLADE model; a model@instance@provider reference.
func validVisionSettings(v VisionSettings, l Limits) bool {
	switch v.Quantization {
	case "none", "int8", "binary":
	default:
		return false
	}
	switch v.SparseMode {
	case "off":
		if v.SparseModelID != "" {
			return false
		}
	case "sentence_transformers":
		if v.SparseModelID != SparseModelSPLADE {
			return false
		}
	default:
		return false
	}
	return identifier(v.RetrievalID, l) && strings.Count(v.RetrievalID, "@") >= 2
}

func validScope(s Scope, l Limits) bool {
	return identifier(s.TenantID, l) && identifier(s.KBID, l) && identifier(s.DocID, l) && identifier(s.Generation, l)
}
