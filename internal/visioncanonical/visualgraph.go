package visioncanonical

import (
	"bytes"
	"context"
	"encoding/json"
	"math"
	"path/filepath"
	"strings"
	"unicode/utf8"

	"ragflow/internal/forkquery/worker"
)

// VisualGraphSchema selects the sidecar's visual-graph mode: the fork's
// TaskHandler._run_visual_graph for one dataset, with every Qdrant mutation
// sent through the Go gateway and the build lease answered by its vg-lease
// routes (vision_sidecar/canonical_vg.py).
const VisualGraphSchema = "fork-vg.v1"

// VisualGraphTaskType is the task_type of the build's task dict.
const VisualGraphTaskType = "visual_graph"

// The result statuses visual-graph mode reports (canonical_vg.py STATUSES).
const (
	VisualGraphOK    = "ok"
	VisualGraphError = "error"
)

// maxVisualGraphErrorRunes is canonical_vg.py MAX_ERROR.
const maxVisualGraphErrorRunes = 4096

// VisualGraphScope is the dataset a build runs for (canonical_vg.py reads
// exactly these three fields). VisionGeneration is the build's ProfileSnapshot
// vision generation: the build reads and writes the vision collection of that
// generation (KnowledgebaseService.get_vision_generation answers it).
type VisualGraphScope struct {
	TenantID         string `json:"tenant_id"`
	KBID             string `json:"kb_id"`
	VisionGeneration int32  `json:"vision_generation"`
}

// VisualGraphTask is the fork task dict of the build (canonical_vg.py
// TASK_FIELDS): the build row's id, the dataset, the language its tokenizer
// uses and the dataset's parser_config.
type VisualGraphTask struct {
	ID             string         `json:"id"`
	TenantID       string         `json:"tenant_id"`
	KBID           string         `json:"kb_id"`
	TaskType       string         `json:"task_type"`
	Language       string         `json:"language"`
	KBParserConfig map[string]any `json:"kb_parser_config"`
}

// VisualGraphRequest is visual-graph mode's request: exactly canonical_vg.py
// REQUEST_FIELDS. VisionModelConfig is set exactly when the dataset's
// parser_config asks the build for the vision model (VisualGraphNeedsVision).
type VisualGraphRequest struct {
	Schema            string             `json:"schema"`
	RequestID         string             `json:"request_id"`
	Scope             VisualGraphScope   `json:"scope"`
	Profile           string             `json:"profile"`
	Task              VisualGraphTask    `json:"task"`
	Collection        string             `json:"collection"`
	ModelConfig       IndexModelConfig   `json:"model_config"`
	VisionModelConfig *VisionModelConfig `json:"vision_model_config"`
	GatewayURL        string             `json:"gateway_url"`
	Settings          worker.Settings    `json:"settings"`
}

// VisualGraphResult is the validated visual-graph result (unit plan D-e):
// Error is set exactly when Status is error; RowsByFamily counts the rows the
// store accepted per family; LeaseLost reports that the fork saw its build
// lease lost; ImageEncodes counts images handed to the vision encoder (the
// acceptance expects 0).
type VisualGraphResult struct {
	Schema       string           `json:"schema"`
	Status       string           `json:"status"`
	Error        string           `json:"error,omitempty"`
	RowsByFamily map[string]int64 `json:"rows_by_family"`
	LeaseLost    bool             `json:"lease_lost"`
	ImageEncodes int64            `json:"image_encodes"`
}

// VisualGraphNeedsVision is the handler's branch (task_handler.py:652, the
// sidecar's vision_needed): the vision slot is needed when
// visual_graph_align_k or visual_graph_text_vision_budget is above 0.
func VisualGraphNeedsVision(parserConfig map[string]any) bool {
	return forkCount(parserConfig["visual_graph_align_k"]) > 0 ||
		forkCount(parserConfig["visual_graph_text_vision_budget"]) > 0
}

// forkCount is the fork's max(0, int(v or 0)), 0 when int() raises: a falsy
// value is 0, a bool is 0 or 1, a number is truncated toward zero, a string is
// parsed as a base-10 integer (surrounding whitespace, a sign and single
// underscores between digits admitted) and anything else is 0.
func forkCount(value any) int64 {
	var n int64
	switch v := value.(type) {
	case bool:
		if v {
			n = 1
		}
	case float64:
		if !math.IsInf(v, 0) && !math.IsNaN(v) && math.Abs(v) < 1<<62 {
			n = int64(v)
		}
	case json.Number:
		if i, err := v.Int64(); err == nil {
			n = i
		} else if f, err := v.Float64(); err == nil && math.Abs(f) < 1<<62 {
			n = int64(f)
		}
	case int:
		n = int64(v)
	case int64:
		n = v
	case string:
		n = pythonInt(v)
	}
	return max(0, n)
}

// pythonInt is int(s) for a str in base 10, 0 when it raises.
func pythonInt(s string) int64 {
	s = strings.TrimSpace(s)
	negative := false
	if s != "" && (s[0] == '+' || s[0] == '-') {
		negative = s[0] == '-'
		s = s[1:]
	}
	if s == "" || s[0] == '_' || s[len(s)-1] == '_' || strings.Contains(s, "__") {
		return 0
	}
	var n int64
	for _, r := range s {
		switch {
		case r == '_':
		case r >= '0' && r <= '9':
			if n > (math.MaxInt64-9)/10 {
				return 0
			}
			n = n*10 + int64(r-'0')
		default:
			return 0
		}
	}
	if negative {
		return -n
	}
	return n
}

// CallVisualGraph runs visual-graph mode for one dataset. Its writes happen
// through the gateway at request.GatewayURL; the result reports the build's
// status and counts.
func CallVisualGraph(ctx context.Context, command Command, request VisualGraphRequest, limits Limits) (*VisualGraphResult, error) {
	if ctx == nil || !filepath.IsAbs(command.Executable) || (command.Dir != "" && !filepath.IsAbs(command.Dir)) || !limits.valid() {
		return nil, ErrConfig
	}
	if !validVisualGraphRequest(request, limits) {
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
	result, err := validateVisualGraphResult(output, limits)
	if err != nil {
		return nil, err
	}
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	return result, nil
}

// validVisualGraphRequest admits what read_vg_request admits of the Go-built
// fields: the scope, the task dict of that scope, the tenant collection, a
// language, a parser_config, and the vision slot exactly when the parser_config
// needs it, whose ref is the dataset's vision_retrieval_id.
func validVisualGraphRequest(r VisualGraphRequest, l Limits) bool {
	t := r.Task
	if r.Schema != VisualGraphSchema || r.Profile != Profile || !identifier(r.RequestID, l) ||
		!identifier(r.Scope.TenantID, l) || !identifier(r.Scope.KBID, l) || r.Scope.VisionGeneration < 0 || t.TenantID != r.Scope.TenantID ||
		t.KBID != r.Scope.KBID || t.TaskType != VisualGraphTaskType || !identifier(t.ID, l) || t.Language == "" ||
		utf8.RuneCountInString(t.Language) > 64 || t.KBParserConfig == nil || r.Collection != "ragflow_"+r.Scope.TenantID {
		return false
	}
	m := r.VisionModelConfig
	if VisualGraphNeedsVision(t.KBParserConfig) != (m != nil) {
		return false
	}
	if m == nil {
		return true
	}
	ref, _ := t.KBParserConfig["vision_retrieval_id"].(string)
	return m.ModelType == VisionModelType && identifier(m.LLMFactory, l) && identifier(m.LLMName, l) &&
		identifier(m.APIBase, l) && identifier(m.Ref, l) && strings.Count(m.Ref, "@") >= 2 && m.MaxTokens >= 0 &&
		ref != "" && ref == m.Ref
}

// validateVisualGraphResult checks the result's envelope and values
// (serialize_vg_result): exactly the result fields, error exactly with status
// error and bounded, named families with non-negative counts.
func validateVisualGraphResult(data []byte, limits Limits) (*VisualGraphResult, error) {
	if err := inspectJSON(data, limits); err != nil {
		return nil, ErrResult
	}
	fields := []string{"schema", "status", "rows_by_family", "lease_lost", "image_encodes"}
	hasError := rawField(data, "error") != nil
	if hasError {
		fields = append(fields, "error")
	}
	if !exactKeys(data, fields...) {
		return nil, ErrResult
	}
	decoder := json.NewDecoder(bytes.NewReader(data))
	decoder.DisallowUnknownFields()
	var result VisualGraphResult
	if decoder.Decode(&result) != nil || result.Schema != VisualGraphSchema || result.RowsByFamily == nil {
		return nil, ErrResult
	}
	switch result.Status {
	case VisualGraphOK:
		if hasError {
			return nil, ErrResult
		}
	case VisualGraphError:
		if !hasError || utf8.RuneCountInString(result.Error) > maxVisualGraphErrorRunes {
			return nil, ErrResult
		}
	default:
		return nil, ErrResult
	}
	if result.ImageEncodes < 0 {
		return nil, ErrResult
	}
	for family, n := range result.RowsByFamily {
		if family == "" || n < 0 {
			return nil, ErrResult
		}
	}
	return &result, nil
}
