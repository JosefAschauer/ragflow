package visioncanonical

import (
	"encoding/json"
	"os"
	"regexp"
	"sort"
	"strings"
	"testing"
	"time"
)

// pythonTuple reads the quoted names of a Python tuple or set assignment in
// vision_sidecar/canonical_vg.py.
func pythonTuple(t *testing.T, name string) []string {
	t.Helper()
	source, err := os.ReadFile("../../vision_sidecar/canonical_vg.py")
	if err != nil {
		t.Fatal(err)
	}
	block := regexp.MustCompile(`(?s)\n` + name + ` = [({](.*?)[)}]\n`).FindSubmatch(source)
	if block == nil {
		t.Fatalf("%s not found in canonical_vg.py", name)
	}
	var names []string
	for _, m := range regexp.MustCompile(`"([a-z_]+)"`).FindAllSubmatch(block[1], -1) {
		names = append(names, string(m[1]))
	}
	sort.Strings(names)
	return names
}

func jsonKeys(t *testing.T, v any) []string {
	t.Helper()
	data, err := json.Marshal(v)
	if err != nil {
		t.Fatal(err)
	}
	var fields map[string]json.RawMessage
	if err := json.Unmarshal(data, &fields); err != nil {
		t.Fatal(err)
	}
	var keys []string
	for k := range fields {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	return keys
}

// TestVisualGraphWireFieldsMatchTheSidecar pins the request, task and result
// field sets against canonical_vg.py REQUEST_FIELDS, TASK_FIELDS and
// RESULT_FIELDS (plus the optional error), which the sidecar requires exactly.
func TestVisualGraphWireFieldsMatchTheSidecar(t *testing.T) {
	for _, tc := range []struct {
		name string
		v    any
		want []string
	}{
		{"REQUEST_FIELDS", VisualGraphRequest{}, pythonTuple(t, "REQUEST_FIELDS")},
		{"TASK_FIELDS", VisualGraphTask{}, pythonTuple(t, "TASK_FIELDS")},
		{"RESULT_FIELDS", VisualGraphResult{Error: "x"}, append(pythonTuple(t, "RESULT_FIELDS"), "error")},
	} {
		want := append([]string(nil), tc.want...)
		sort.Strings(want)
		if got := jsonKeys(t, tc.v); strings.Join(got, ",") != strings.Join(want, ",") {
			t.Fatalf("%s\n got %v\nwant %v", tc.name, got, want)
		}
	}
	if got := jsonKeys(t, VisualGraphScope{}); strings.Join(got, ",") != "kb_id,tenant_id,vision_generation" {
		t.Fatalf("scope fields %v", got)
	}
}

// TestVisualGraphNeedsVisionIsTheForksCount pins the slot rule against the
// fork's max(0, int(v or 0)) for each JSON shape a parser_config value takes.
func TestVisualGraphNeedsVisionIsTheForksCount(t *testing.T) {
	for _, tc := range []struct {
		value any
		want  int64
	}{
		{nil, 0}, {false, 0}, {true, 1}, {float64(8), 8}, {8.9, 8}, {-3.0, 0}, {json.Number("2000"), 2000},
		{json.Number("2.5"), 2}, {"8", 8}, {" 8 ", 8}, {"+8", 8}, {"-8", 0}, {"1_000", 1000}, {"8.0", 0}, {"x", 0},
		{"", 0}, {"_1", 0}, {"1__0", 0}, {[]any{}, 0}, {[]any{1.0}, 0}, {map[string]any{"a": 1.0}, 0},
	} {
		if got := forkCount(tc.value); got != tc.want {
			t.Errorf("forkCount(%#v) = %d, want %d", tc.value, got, tc.want)
		}
	}
	for _, tc := range []struct {
		config map[string]any
		want   bool
	}{
		{map[string]any{}, false},
		{map[string]any{"visual_graph_align_k": 8.0}, true},
		{map[string]any{"visual_graph_text_vision_budget": "2000"}, true},
		{map[string]any{"visual_graph_align_k": 0.0, "visual_graph_text_vision_budget": "0"}, false},
	} {
		if got := VisualGraphNeedsVision(tc.config); got != tc.want {
			t.Errorf("VisualGraphNeedsVision(%v) = %v", tc.config, got)
		}
	}
}

func vgTestLimits() Limits {
	return Limits{MaxRequestBytes: 1 << 20, MaxResultBytes: 1 << 20, MaxSourceBytes: 1, MaxObjectBytes: 1,
		MaxTotalObjectBytes: 1, MaxChunks: 1, MaxObjects: 1, MaxIdentifierBytes: 255, MaxJSONDepth: 32,
		MaxNumberBytes: 64, MaxStderrBytes: 1 << 10, Timeout: time.Second}
}

func validVGRequest() VisualGraphRequest {
	profile := "p"
	return VisualGraphRequest{Schema: VisualGraphSchema, RequestID: "vg-b1", Profile: Profile,
		Scope: VisualGraphScope{TenantID: "t1", KBID: "kb1", VisionGeneration: 17},
		Task: VisualGraphTask{ID: "b1", TenantID: "t1", KBID: "kb1", TaskType: VisualGraphTaskType, Language: "English",
			KBParserConfig: map[string]any{"visual_graph_align_k": 8.0, "vision_retrieval_id": "jina@default@HuggingFace"}},
		Collection: "ragflow_t1",
		VisionModelConfig: &VisionModelConfig{Ref: "jina@default@HuggingFace", LLMFactory: "HuggingFace", LLMName: "jina",
			ModelType: VisionModelType, APIBase: "http://egress:1", MaxTokens: 1, Profile: &profile}}
}

// TestVisualGraphRequestValidation pins what Go refuses before the process:
// each cell is one read_vg_request refusal of a Go-built field.
func TestVisualGraphRequestValidation(t *testing.T) {
	if !validVisualGraphRequest(validVGRequest(), vgTestLimits()) {
		t.Fatal("the valid request is refused")
	}
	for name, edit := range map[string]func(r *VisualGraphRequest){
		"schema":              func(r *VisualGraphRequest) { r.Schema = IndexSchema },
		"task of another kb":  func(r *VisualGraphRequest) { r.Task.KBID = "kb2" },
		"task type":           func(r *VisualGraphRequest) { r.Task.TaskType = "graphrag" },
		"no language":         func(r *VisualGraphRequest) { r.Task.Language = "" },
		"no parser_config":    func(r *VisualGraphRequest) { r.Task.KBParserConfig = nil },
		"foreign collection":  func(r *VisualGraphRequest) { r.Collection = "ragflow_t2" },
		"slot not needed":     func(r *VisualGraphRequest) { r.Task.KBParserConfig = map[string]any{} },
		"slot missing":        func(r *VisualGraphRequest) { r.VisionModelConfig = nil },
		"slot ref differs":    func(r *VisualGraphRequest) { r.VisionModelConfig.Ref = "other@default@HuggingFace" },
		"slot without a ref":  func(r *VisualGraphRequest) { delete(r.Task.KBParserConfig, "vision_retrieval_id") },
		"slot model type":     func(r *VisualGraphRequest) { r.VisionModelConfig.ModelType = "embedding" },
		"empty request id":    func(r *VisualGraphRequest) { r.RequestID = "" },
		"task without an id":  func(r *VisualGraphRequest) { r.Task.ID = "" },
		"language over bound": func(r *VisualGraphRequest) { r.Task.Language = strings.Repeat("a", 65) },
		"negative generation": func(r *VisualGraphRequest) { r.Scope.VisionGeneration = -1 },
	} {
		r := validVGRequest()
		model := *r.VisionModelConfig
		r.VisionModelConfig = &model
		edit(&r)
		if validVisualGraphRequest(r, vgTestLimits()) {
			t.Errorf("%s: admitted", name)
		}
	}
	r := validVGRequest()
	r.Task.KBParserConfig = map[string]any{}
	r.VisionModelConfig = nil
	if !validVisualGraphRequest(r, vgTestLimits()) {
		t.Fatal("a request without the slot and no vision need is refused")
	}
}

// TestVisualGraphResultValidation pins serialize_vg_result's envelope on the Go
// side: one cell per refusal and the two admitted shapes.
func TestVisualGraphResultValidation(t *testing.T) {
	for name, tc := range map[string]struct {
		data string
		ok   bool
	}{
		"ok":              {`{"schema":"fork-vg.v1","status":"ok","rows_by_family":{"entity:text_chunk":3},"lease_lost":false,"image_encodes":0}`, true},
		"error":           {`{"schema":"fork-vg.v1","status":"error","error":"boom","rows_by_family":{},"lease_lost":true,"image_encodes":2}`, true},
		"ok with error":   {`{"schema":"fork-vg.v1","status":"ok","error":"x","rows_by_family":{},"lease_lost":false,"image_encodes":0}`, false},
		"error without":   {`{"schema":"fork-vg.v1","status":"error","rows_by_family":{},"lease_lost":false,"image_encodes":0}`, false},
		"unknown status":  {`{"schema":"fork-vg.v1","status":"done","rows_by_family":{},"lease_lost":false,"image_encodes":0}`, false},
		"schema":          {`{"schema":"fork-index.v1","status":"ok","rows_by_family":{},"lease_lost":false,"image_encodes":0}`, false},
		"extra field":     {`{"schema":"fork-vg.v1","status":"ok","rows_by_family":{},"lease_lost":false,"image_encodes":0,"x":1}`, false},
		"missing field":   {`{"schema":"fork-vg.v1","status":"ok","rows_by_family":{},"image_encodes":0}`, false},
		"null families":   {`{"schema":"fork-vg.v1","status":"ok","rows_by_family":null,"lease_lost":false,"image_encodes":0}`, false},
		"negative rows":   {`{"schema":"fork-vg.v1","status":"ok","rows_by_family":{"a":-1},"lease_lost":false,"image_encodes":0}`, false},
		"empty family":    {`{"schema":"fork-vg.v1","status":"ok","rows_by_family":{"":1},"lease_lost":false,"image_encodes":0}`, false},
		"negative images": {`{"schema":"fork-vg.v1","status":"ok","rows_by_family":{},"lease_lost":false,"image_encodes":-1}`, false},
		"long error": {`{"schema":"fork-vg.v1","status":"error","error":"` + strings.Repeat("e", 4097) +
			`","rows_by_family":{},"lease_lost":false,"image_encodes":0}`, false},
	} {
		_, err := validateVisualGraphResult([]byte(tc.data), vgTestLimits())
		if (err == nil) != tc.ok {
			t.Errorf("%s: err %v, want ok=%v", name, err, tc.ok)
		}
	}
}

// TestCallVisualGraphRefusesBeforeTheProcess pins that an invalid request or a
// relative command never starts a process.
func TestCallVisualGraphRefusesBeforeTheProcess(t *testing.T) {
	r := validVGRequest()
	r.VisionModelConfig = nil
	if _, err := CallVisualGraph(t.Context(), Command{Executable: "/nonexistent/python"}, r, vgTestLimits()); err != ErrRequest {
		t.Fatalf("invalid request: %v", err)
	}
	if _, err := CallVisualGraph(t.Context(), Command{Executable: "python"}, validVGRequest(), vgTestLimits()); err != ErrConfig {
		t.Fatalf("relative command: %v", err)
	}
}
