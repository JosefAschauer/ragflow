package visioncanonical

import (
	"bytes"
	"context"
	"encoding/json"
	"path/filepath"
	"regexp"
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
}

// PlanRange is one fork parse task: the page (or row) range and its digest.
type PlanRange struct {
	FromPage int64  `json:"from_page"`
	ToPage   int64  `json:"to_page"`
	Digest   string `json:"digest"`
}

// PlanResult is the fork's split, in queue_tasks order, and the stages the
// document needs that are not admitted yet (fail closed).
type PlanResult struct {
	Schema      string      `json:"schema"`
	RequestID   string      `json:"request_id"`
	Scope       Scope       `json:"scope"`
	Profile     string      `json:"profile"`
	Ranges      []PlanRange `json:"ranges"`
	Refused     []string    `json:"refused"`
	QueueSuffix string      `json:"queue_suffix"`
}

var digestPattern = regexp.MustCompile(`^[0-9a-f]{16}$`)

// CallPlan runs plan mode for one document and returns the validated result.
func CallPlan(ctx context.Context, command Command, request PlanRequest, limits Limits) (*PlanResult, error) {
	if ctx == nil || !filepath.IsAbs(command.Executable) || (command.Dir != "" && !filepath.IsAbs(command.Dir)) || !limits.valid() {
		return nil, ErrConfig
	}
	if request.Schema != PlanSchema || !identifier(request.RequestID, limits) || !validScope(request.Scope, limits) {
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

func validatePlanResult(data []byte, request PlanRequest, limits Limits) (*PlanResult, error) {
	if err := inspectJSON(data, limits); err != nil {
		return nil, ErrResult
	}
	if !exactObject(data, "schema", "request_id", "scope", "profile", "ranges", "refused", "queue_suffix") {
		return nil, ErrResult
	}
	var envelope struct {
		Scope  json.RawMessage   `json:"scope"`
		Ranges []json.RawMessage `json:"ranges"`
	}
	if json.Unmarshal(data, &envelope) != nil || !exactObject(envelope.Scope, "tenant_id", "kb_id", "doc_id", "generation") {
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
	seen := make(map[string]bool, len(result.Refused))
	for _, stage := range result.Refused {
		if !identifier(stage, limits) || seen[stage] {
			return nil, ErrResult
		}
		seen[stage] = true
	}
	return &result, nil
}

func validScope(s Scope, l Limits) bool {
	return identifier(s.TenantID, l) && identifier(s.KBID, l) && identifier(s.DocID, l) && identifier(s.Generation, l)
}
