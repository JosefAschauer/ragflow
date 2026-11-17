package visioncanonical

import (
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"regexp"
	"sort"
	"strings"
	"testing"
)

// TestEnrichRequestCarriesTheSidecarsFields pins the request against the
// sidecar's REQUEST_FIELDS (vision_sidecar/canonical_enrich.py), the one list
// read_enrich_request requires exactly: a field dropped or renamed on either
// side fails here.
func TestEnrichRequestCarriesTheSidecarsFields(t *testing.T) {
	source, err := os.ReadFile("../../vision_sidecar/canonical_enrich.py")
	if err != nil {
		t.Fatal(err)
	}
	block := regexp.MustCompile(`(?s)REQUEST_FIELDS = \((.*?)\)\n`).FindSubmatch(source)
	if block == nil {
		t.Fatal("REQUEST_FIELDS not found in canonical_enrich.py")
	}
	var want []string
	for _, m := range regexp.MustCompile(`"([a-z_]+)"`).FindAllSubmatch(block[1], -1) {
		want = append(want, string(m[1]))
	}
	data, err := json.Marshal(EnrichRequest{})
	if err != nil {
		t.Fatal(err)
	}
	var fields map[string]json.RawMessage
	if err := json.Unmarshal(data, &fields); err != nil {
		t.Fatal(err)
	}
	var got []string
	for k := range fields {
		got = append(got, k)
	}
	sort.Strings(got)
	sort.Strings(want)
	if strings.Join(got, ",") != strings.Join(want, ",") || len(want) != 18 {
		t.Fatalf("request fields\n got %v\nwant %v", got, want)
	}
}

// TestEnrichRequestLaneUnresolvableGolden pins review r1 F1's wire shape against
// the golden the sidecar admits (vision_sidecar/testdata/
// go_enrich_request_lane_unresolvable.json, read by test_canonical_enrich.py):
// Go decodes it into exactly its fields, admits it, and encodes the lane as the
// sidecar reads it: no slot, cap 0, vlm_unresolvable true.
func TestEnrichRequestLaneUnresolvableGolden(t *testing.T) {
	data, err := os.ReadFile("../../vision_sidecar/testdata/go_enrich_request_lane_unresolvable.json")
	if err != nil {
		t.Fatal(err)
	}
	decoder := json.NewDecoder(strings.NewReader(string(data)))
	decoder.DisallowUnknownFields()
	var request EnrichRequest
	if err := decoder.Decode(&request); err != nil {
		t.Fatal(err)
	}
	if !request.VLMUnresolvable || request.VLMModelConfig != nil || request.VLMCallCap != 0 || !validEnrichRequest(request, enrichLimits()) {
		t.Fatalf("golden request %+v (admitted %v)", request, validEnrichRequest(request, enrichLimits()))
	}
	encoded, err := json.Marshal(request)
	if err != nil {
		t.Fatal(err)
	}
	var got, want map[string]json.RawMessage
	if err := json.Unmarshal(encoded, &got); err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(data, &want); err != nil {
		t.Fatal(err)
	}
	if len(got) != len(want) {
		t.Fatalf("fields: Go %d, golden %d", len(got), len(want))
	}
	for _, key := range []string{"vlm_model_config", "vlm_call_cap", "vlm_unresolvable", "vlm_dry_run"} {
		if string(got[key]) != string(want[key]) {
			t.Errorf("%s: Go %s, golden %s", key, got[key], want[key])
		}
	}
}

func enrichRequest() EnrichRequest {
	scope := Scope{TenantID: "t1", KBID: "kb1", DocID: "doc1", Generation: "g1"}
	return EnrichRequest{Schema: EnrichSchema, RequestID: "enrich-row-1", Scope: scope, Profile: Profile, Task: json.RawMessage(`{}`),
		Collection: "ragflow_t1", ObjectKeys: [][2]string{{"kb1", "crop.jpg"}}, EmbeddingBatchSize: 16, DocBulkSize: 4, ParseGeneration: "g1"}
}

func enrichLimits() Limits {
	return Limits{MaxRequestBytes: 1 << 20, MaxResultBytes: 1 << 20, MaxSourceBytes: 1 << 20, MaxObjectBytes: 1 << 20,
		MaxTotalObjectBytes: 1 << 20, MaxChunks: 10, MaxObjects: 10, MaxIdentifierBytes: 255, MaxJSONDepth: 32, MaxNumberBytes: 64,
		MaxStderrBytes: 1 << 10, Timeout: 1}
}

// TestEnrichRequestValidation pins what Go refuses before the process: the
// collection and generation of the scope, the dataset's object keys, a cap
// without a lane and a lane model that is not image2text.
func TestEnrichRequestValidation(t *testing.T) {
	vlm := &ChatModelConfig{Ref: "62812a38b00c11f1b27127838a5dd4f4", LLMFactory: "OpenRouter", LLMName: "vlm", ModelType: VLMModelType,
		APIBase: "http://chat-stub:8080", MaxTokens: 1, Mode: ChatModeStub}
	if !validEnrichRequest(enrichRequest(), enrichLimits()) {
		t.Fatal("the base request is refused")
	}
	// The object keys are the document's whole inventory: MaxObjects bounds a range's parse and index objects, not
	// this list (the request byte bound does).
	inventory := enrichRequest()
	for i := 0; i <= enrichLimits().MaxObjects; i++ {
		inventory.ObjectKeys = append(inventory.ObjectKeys, [2]string{"kb1", fmt.Sprintf("crop-%d", i)})
	}
	if !validEnrichRequest(inventory, enrichLimits()) {
		t.Fatalf("an inventory of %d keys is refused", len(inventory.ObjectKeys))
	}
	withLane := enrichRequest()
	withLane.VLMModelConfig, withLane.VLMCallCap = vlm, 3
	if !validEnrichRequest(withLane, enrichLimits()) {
		t.Fatal("a lane request is refused")
	}
	unresolvable := enrichRequest()
	unresolvable.VLMUnresolvable = true
	if !validEnrichRequest(unresolvable, enrichLimits()) {
		t.Fatal("an unresolvable lane without a slot is refused")
	}
	for name, mutate := range map[string]func(*EnrichRequest){
		"other collection":         func(r *EnrichRequest) { r.Collection = "ragflow_t2" },
		"other generation":         func(r *EnrichRequest) { r.ParseGeneration = "g2" },
		"foreign bucket":           func(r *EnrichRequest) { r.ObjectKeys = [][2]string{{"kb2", "crop.jpg"}} },
		"repeated key":             func(r *EnrichRequest) { r.ObjectKeys = [][2]string{{"kb1", "a"}, {"kb1", "a"}} },
		"nil keys":                 func(r *EnrichRequest) { r.ObjectKeys = nil },
		"cap without a lane":       func(r *EnrichRequest) { r.VLMCallCap = 1 },
		"negative cap":             func(r *EnrichRequest) { r.VLMModelConfig, r.VLMCallCap = vlm, -1 },
		"chat model type lane":     func(r *EnrichRequest) { c := *vlm; c.ModelType = ChatModelType; r.VLMModelConfig = &c },
		"lane without a mode":      func(r *EnrichRequest) { c := *vlm; c.Mode = ""; r.VLMModelConfig = &c },
		"unresolvable with a slot": func(r *EnrichRequest) { r.VLMUnresolvable, r.VLMModelConfig, r.VLMCallCap = true, vlm, 3 },
		"unresolvable with a cap":  func(r *EnrichRequest) { r.VLMUnresolvable, r.VLMCallCap = true, 1 },
	} {
		r := enrichRequest()
		mutate(&r)
		if validEnrichRequest(r, enrichLimits()) {
			t.Errorf("%s: admitted", name)
		}
	}
}

func enrichResult(mutate func(map[string]any)) []byte {
	result := map[string]any{"schema": EnrichSchema, "request_id": "enrich-row-1",
		"scope": map[string]any{"tenant_id": "t1", "kb_id": "kb1", "doc_id": "doc1", "generation": "g1"}, "profile": Profile,
		"outcome": "done", "progress_msg": "Done", "stamp_version": "7", "stats": map[string]any{"chunks": 2, "unplaced": 0, "groups": 1,
			"vlm_groups": 0, "vision_written": 0, "ordinary_written": 1, "gc_removed": 0, "stamps_cleared": 0,
			"vlm": map[string]any{"calls": 0, "reused": 0, "errors": 0, "stopped_at_cap": false, "candidates": 0,
				"errors_unavailable": 0, "errors_rejected": 0, "errors_unusable": 0}}}
	if mutate != nil {
		mutate(result)
	}
	data, _ := json.Marshal(result)
	return data
}

// TestEnrichResultValidation pins the result shape the sidecar's
// serialize_enrich_result writes: done exactly with a stamp, dry_run only for a
// dry run, every count and the vlm block present and non-negative.
func TestEnrichResultValidation(t *testing.T) {
	limits := enrichLimits()
	if r, err := validateEnrichResult(enrichResult(nil), enrichRequest(), limits); err != nil || *r.StampVersion != "7" || r.Stats.OrdinaryWritten != 1 {
		t.Fatalf("done result: %+v, %v", r, err)
	}
	lane := enrichResult(func(m map[string]any) {
		m["outcome"], m["stamp_version"] = "lane_failed", nil
		m["stats"].(map[string]any)["vlm"] = map[string]any{"calls": 3, "reused": 1, "errors": 2, "stopped_at_cap": true, "candidates": 5,
			"errors_unavailable": 1, "errors_rejected": 0, "errors_unusable": 1}
	})
	if r, err := validateEnrichResult(lane, enrichRequest(), limits); err != nil || !r.Stats.VLM.StoppedAtCap || r.Stats.VLM.Calls != 3 ||
		r.Stats.VLM.ErrorsUnavailable != 1 || r.Stats.VLM.ErrorsUnusable != 1 {
		t.Fatalf("lane result: %+v, %v", r, err)
	}
	dry := enrichRequest()
	dry.VLMDryRun = true
	if _, err := validateEnrichResult(enrichResult(func(m map[string]any) { m["outcome"], m["stamp_version"] = "dry_run", nil }), dry, limits); err != nil {
		t.Fatalf("dry run result: %v", err)
	}
	for name, data := range map[string][]byte{
		"done without stamp":  enrichResult(func(m map[string]any) { m["stamp_version"] = nil }),
		"stamp on abandoned":  enrichResult(func(m map[string]any) { m["outcome"] = "abandoned" }),
		"dry run on a run":    enrichResult(func(m map[string]any) { m["outcome"], m["stamp_version"] = "dry_run", nil }),
		"unknown outcome":     enrichResult(func(m map[string]any) { m["outcome"] = "partial" }),
		"bad stamp":           enrichResult(func(m map[string]any) { m["stamp_version"] = "7\n" }),
		"stats key missing":   enrichResult(func(m map[string]any) { delete(m["stats"].(map[string]any), "gc_removed") }),
		"negative count":      enrichResult(func(m map[string]any) { m["stats"].(map[string]any)["groups"] = -1 }),
		"stopped_at_cap as 0": enrichResult(func(m map[string]any) { m["stats"].(map[string]any)["vlm"].(map[string]any)["stopped_at_cap"] = 0 }),
		"extra key":           enrichResult(func(m map[string]any) { m["chunks"] = []any{} }),
		"vlm key missing":     enrichResult(func(m map[string]any) { delete(m["stats"].(map[string]any)["vlm"].(map[string]any), "errors_unusable") }),
		"vlm key extra":       enrichResult(func(m map[string]any) { m["stats"].(map[string]any)["vlm"].(map[string]any)["errors_local"] = 0 }),
		"facts above errors":  enrichResult(func(m map[string]any) { m["stats"].(map[string]any)["vlm"].(map[string]any)["errors_rejected"] = 1 }),
		"other request":       enrichResult(func(m map[string]any) { m["request_id"] = "enrich-row-2" }),
		"message too long":    enrichResult(func(m map[string]any) { m["progress_msg"] = strings.Repeat("x", 4097) }),
	} {
		if _, err := validateEnrichResult(data, enrichRequest(), limits); !errors.Is(err, ErrResult) {
			t.Errorf("%s: %v; want ErrResult", name, err)
		}
	}
	if _, err := validateEnrichResult(enrichResult(nil), dry, limits); !errors.Is(err, ErrResult) {
		t.Errorf("done on a dry run: %v; want ErrResult", err)
	}
}

// TestFailureCodeReadsTheProcessCode pins the typed process failure: it is
// ErrProcess for errors.Is, keeps the text, and FailureCode reads the code
// through wrapping; a failure without a code has none.
func TestFailureCodeReadsTheProcessCode(t *testing.T) {
	err := fmt.Errorf("enrich: %w", &ProcessError{Code: "document_stale"})
	if !errors.Is(err, ErrProcess) || FailureCode(err) != "document_stale" ||
		err.Error() != "enrich: canonical transport: processor failed: document_stale" {
		t.Fatalf("err %v, code %q", err, FailureCode(err))
	}
	if FailureCode(ErrProcess) != "" || FailureCode(errors.New("canonical transport: processor failed: document_stale")) != "" {
		t.Fatal("a failure without a typed code reported one")
	}
}
