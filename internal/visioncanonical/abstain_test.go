package visioncanonical

import (
	"bytes"
	"encoding/json"
	"errors"
	"os"
	"strings"
	"testing"

	"ragflow/internal/forkquery/worker"
	"ragflow/internal/pyvalue"
)

// abstainFrames is vision_sidecar/testdata/abstain_frames.json
// (harness/wp9_abstain_frames.py), the frames the Python reader is pinned on.
type abstainFrames struct {
	Accepted []struct {
		Name      string  `json:"name"`
		Request   string  `json:"request"`
		Endpoints [][]any `json:"endpoints"`
	} `json:"accepted"`
	Refused []struct {
		Name    string `json:"name"`
		Request string `json:"request"`
		Code    string `json:"code"`
	} `json:"refused"`
	Results []struct {
		Name    string `json:"name"`
		Request string `json:"request"`
		Result  string `json:"result"`
	} `json:"results"`
	InvalidResults []struct {
		Name    string `json:"name"`
		Request string `json:"request"`
		Result  string `json:"result"`
		Reason  string `json:"reason"`
	} `json:"invalid_results"`
}

func loadAbstainFrames(t *testing.T) abstainFrames {
	t.Helper()
	raw, err := os.ReadFile("../../vision_sidecar/testdata/abstain_frames.json")
	if err != nil {
		t.Fatal(err)
	}
	var f abstainFrames
	if err := json.Unmarshal(raw, &f); err != nil {
		t.Fatal(err)
	}
	return f
}

var errFrame = errors.New("frame refused by the decoder")

// decodeAbstainFrame reads a frame as Go's request types hold it: exactly the
// op's fields, none null except the slot, each fixed field strictly decoded,
// the records as pyvalue values.
func decodeAbstainFrame(text string) (AbstainRequest, error) {
	value, err := pyvalue.JSONLoads(text, 64, pyvalue.SurrogatePass)
	if err != nil {
		return nil, errFrame
	}
	frame, ok := value.(*pyvalue.Dict)
	if !ok {
		return nil, errFrame
	}
	op, _ := frame.Get("op")
	schema, _ := frame.Get("schema")
	fields := map[any][]string{
		AbstainOpExport: {"schema", "request_id", "op", "scope", "gateway_url", "settings", "parser_config", "kb_parser_config", "name", "parse_generation"},
		AbstainOpAB:     {"schema", "request_id", "op", "scope", "gateway_url", "model_id", "language", "vlm_model_config", "vlm_unresolvable", "object_keys", "records"},
	}[op]
	if fields == nil || schema != AbstainSchema || frame.Len() != len(fields) {
		return nil, errFrame
	}
	decode := func(name string, into any) error {
		v, ok := frame.Get(name)
		if !ok || (v == nil && name != "vlm_model_config") {
			return errFrame
		}
		d := json.NewDecoder(strings.NewReader(pyvalue.JSONDumps(v)))
		d.DisallowUnknownFields()
		if d.Decode(into) != nil {
			return errFrame
		}
		return nil
	}
	var requestID, gateway string
	if decode("request_id", &requestID) != nil || decode("gateway_url", &gateway) != nil {
		return nil, errFrame
	}
	if op == AbstainOpExport {
		// The configs stay the frame's own bytes (a repeated key or an overflowing
		// number reaches the request check, as Go's own raw configs would).
		r := &AbstainExportRequest{RequestID: requestID, GatewayURL: gateway,
			ParserConfig: rawField([]byte(text), "parser_config"), KBParserConfig: rawField([]byte(text), "kb_parser_config")}
		for name, into := range map[string]any{"scope": &r.Scope, "settings": &r.Settings, "name": &r.Name,
			"parse_generation": &r.ParseGeneration} {
			if decode(name, into) != nil {
				return nil, errFrame
			}
		}
		return r, nil
	}
	r := &AbstainABRequest{RequestID: requestID, GatewayURL: gateway}
	for name, into := range map[string]any{"scope": &r.Scope, "model_id": &r.ModelID, "language": &r.Language,
		"vlm_model_config": &r.VLMModelConfig, "vlm_unresolvable": &r.VLMUnresolvable, "object_keys": &r.ObjectKeys} {
		if decode(name, into) != nil {
			return nil, errFrame
		}
	}
	records, _ := frame.Get("records")
	list, ok := records.([]any)
	if !ok {
		return nil, errFrame
	}
	for _, item := range list {
		record, ok := item.(*pyvalue.Dict)
		if !ok {
			return nil, errFrame
		}
		r.Records = append(r.Records, record)
	}
	return r, nil
}

// AG-6 (Go half), AB-1b: every frame the sidecar's reader admits is a valid Go
// request whose slot endpoint is the sidecar's endpoints() pair (host case,
// zero-padded and zero ports included); every frame it refuses is refused by
// Go's decoder or request check, the repeated-key and overflowing configs by
// the request check itself. The one exception is the settings triple: Go's
// check does not re-validate it and CallAbstain forwards the caller's
// settings, so this is not parity; a wrong triple fails closed in the
// sidecar's read_settings (qdrant_settings).
func TestAbstainFramesAgreeWithTheSidecarReader(t *testing.T) {
	frames := loadAbstainFrames(t)
	l := testLimits()
	for _, f := range frames.Accepted {
		r, err := decodeAbstainFrame(f.Request)
		if err != nil || !r.valid(l) {
			t.Errorf("%s: refused (%v)", f.Name, err)
			continue
		}
		if ab, isAB := r.(*AbstainABRequest); isAB {
			want := len(f.Endpoints) == 2
			endpoint, ok := "", false
			if ab.VLMModelConfig != nil {
				endpoint, ok = AbstainModelEndpoint(*ab.VLMModelConfig)
			}
			if ok != want || (want && endpoint != f.Endpoints[1][0].(string)+":"+jsonNumber(f.Endpoints[1][1])) {
				t.Errorf("%s: endpoint %q %v, want %v", f.Name, endpoint, ok, f.Endpoints)
			}
		}
	}
	for _, f := range frames.Refused {
		if f.Code == "qdrant_settings" {
			continue
		}
		r, err := decodeAbstainFrame(f.Request)
		if err == nil && r.valid(l) {
			t.Errorf("%s: admitted, the sidecar refuses it with %s", f.Name, f.Code)
		}
		if (f.Code == "duplicate_json_key" || f.Name == "kb_parser_config overflow") && err != nil {
			t.Errorf("%s: refused by the test decoder, not by the request check", f.Name)
		}
	}
}

func jsonNumber(v any) string {
	b, _ := json.Marshal(v)
	return string(b)
}

// AG-8, AG-8b: the A/B frame carries the records as the bytes pyvalue.JSONDumps
// writes for the values read, equal to the sidecar frame's records (NaN and
// ±Infinity by name, 1.0, a big int, non-ASCII text); json.Marshal never runs
// over them, so the frame builds within the limits.
func TestAbstainABFrameSplicesTheRecords(t *testing.T) {
	frames := loadAbstainFrames(t)
	for _, f := range frames.Accepted {
		if !strings.HasPrefix(f.Name, "ab") {
			continue
		}
		r, err := decodeAbstainFrame(f.Request)
		if err != nil {
			t.Fatal(err)
		}
		data, err := r.frame()
		if err != nil {
			t.Fatalf("%s: %v", f.Name, err)
		}
		const marker = `"records": `
		want := strings.TrimSuffix(f.Request[strings.Index(f.Request, marker)+len(marker):], "}")
		got := string(data[bytes.Index(data, []byte(`"records":`))+len(`"records":`) : len(data)-1])
		if got != want {
			t.Errorf("%s: records\n got %s\nwant %s", f.Name, got, want)
		}
		if f.Name == "ab nonfinite record" && !strings.Contains(got, `"note": [NaN, Infinity, -Infinity]`) {
			t.Errorf("non-finite values not carried: %s", got)
		}
		if f.Name == "ab stub slot" && !strings.Contains(got, `"score": 1.0, "big": 100000000000000000000`) {
			t.Errorf("1.0 or the big int not carried: %s", got)
		}
		// The rest of the frame is the request's fixed fields, in the reader's order.
		head, err := pyvalue.JSONLoads(string(data), 64, pyvalue.SurrogatePass)
		if err != nil {
			t.Fatalf("%s: the frame does not load: %v", f.Name, err)
		}
		if keys := strings.Join(head.(*pyvalue.Dict).Keys(), ","); keys != "schema,request_id,op,scope,gateway_url,model_id,language,vlm_model_config,vlm_unresolvable,object_keys,records" {
			t.Errorf("%s: keys %s", f.Name, keys)
		}
	}
}

// AG-7, AB-14: the result frames validate into pyvalue values in the
// sidecar's order; an extra key, a missing or non-bool all_lane_off, a decision
// for a key not sent, more decisions than records and another request id are
// refused.
func TestAbstainResultValidation(t *testing.T) {
	frames := loadAbstainFrames(t)
	l := testLimits()
	for _, f := range frames.Results {
		r, err := decodeAbstainFrame(f.Request)
		if err != nil {
			t.Fatal(err)
		}
		result, err := r.checkResult([]byte(f.Result), l)
		if err != nil {
			t.Errorf("%s: %v", f.Name, err)
			continue
		}
		switch f.Name {
		case "export":
			if len(result.Records) != 1 || strings.Join(result.Records[0].Keys(), ",") != "candidate_key,canonical,reason,page_num,crop_img_ids,crop_member_ids,ocr_preview,label,labeler,labeled_at,generator_version,exported_at" {
				t.Errorf("export records %v", result.Records)
			}
		case "ab":
			if pyvalue.JSONDumps(result.Decisions) != `{"k1": "merge", "k2": "no_crop"}` || result.AllLaneOff ||
				pyvalue.JSONDumps(result.ABResult) != `{"p1_only": {"n": 2}, "p1_vlm": {"n": 2, "false_merge_rate": null, "coverage": 0.5}, "deltas": {"coverage": 0.5}}` {
				t.Errorf("ab result %s %s %v", pyvalue.JSONDumps(result.Decisions), pyvalue.JSONDumps(result.ABResult), result.AllLaneOff)
			}
		case "ab lane_off":
			if !result.AllLaneOff {
				t.Error("all_lane_off lost")
			}
		}
	}
	for _, f := range frames.InvalidResults {
		r, err := decodeAbstainFrame(f.Request)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := r.checkResult([]byte(f.Result), l); !errors.Is(err, ErrResult) {
			t.Errorf("%s (%s): %v, want ErrResult", f.Name, f.Reason, err)
		}
	}
	// A non-finite value in a result never parses (the sidecar writes allow_nan=False).
	r, _ := decodeAbstainFrame(frames.Results[2].Request)
	bad := strings.Replace(frames.Results[2].Result, `"deltas":{"coverage":0.5}`, `"deltas":{"coverage":NaN}`, 1)
	if bad == frames.Results[2].Result {
		t.Fatal("the NaN edit did not apply")
	}
	if _, err := r.checkResult([]byte(bad), l); !errors.Is(err, ErrResult) {
		t.Errorf("NaN result: %v", err)
	}
}

// CallAbstain refuses an invalid request before any process and an untrusted
// command configuration.
func TestCallAbstainRefusesBeforeTheProcess(t *testing.T) {
	r := &AbstainABRequest{RequestID: "abstain-ab-kb-1", Scope: AbstainABScope{"t", "kb"}, GatewayURL: "http://127.0.0.1:1",
		ModelID: "m", Language: "English"}
	if _, err := CallAbstain(t.Context(), Command{Executable: "/bin/false"}, r, testLimits()); !errors.Is(err, ErrRequest) {
		t.Fatalf("no slot for a model: %v, want ErrRequest", err)
	}
	export := &AbstainExportRequest{RequestID: "abstain-export-kb-doc-1", Scope: AbstainExportScope{"t", "kb", "doc"},
		GatewayURL: "http://127.0.0.1:1", Settings: worker.Settings{}, ParserConfig: json.RawMessage(`{}`),
		KBParserConfig: json.RawMessage(`{}`), Name: "x.pdf", ParseGeneration: "log-1"}
	if _, err := CallAbstain(t.Context(), Command{Executable: "relative"}, export, testLimits()); !errors.Is(err, ErrConfig) {
		t.Fatalf("relative executable: %v, want ErrConfig", err)
	}
}

// TestAbstainModelEndpointIsTheSharedRule pins P-PARSERS T2 pin EP5 on the
// abstain reader: AbstainModelEndpoint is ModelEndpoint(base, http, https)
// formatted as host:port, so a bracket in the userinfo is refused and an
// embedded tab is removed (net/url.Parse refused it), giving the same
// host:port as without it.
func TestAbstainModelEndpointIsTheSharedRule(t *testing.T) {
	for base, want := range map[string]string{
		"http://chat-stub:8080/v1":     "chat-stub:8080",
		"http://chat-\tstub:8080/v1":   "chat-stub:8080",
		"https://API.Example.com/v1":   "api.example.com:443",
		"http://a[@chat-stub:8080/v1":  "",
		"http://[v1.foo]:8080/v1":      "v1.foo:8080",
		"http://u／x@chat-stub:8080/v1": "",
	} {
		got, ok := AbstainModelEndpoint(ChatModelConfig{APIBase: base})
		if ok != (want != "") || got != want {
			t.Errorf("AbstainModelEndpoint(%q) = %q %v, want %q", base, got, ok, want)
		}
	}
}
