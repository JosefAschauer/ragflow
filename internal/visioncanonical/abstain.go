package visioncanonical

import (
	"bytes"
	"context"
	"encoding/json"
	"net/url"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"unicode/utf8"

	"ragflow/internal/forkquery/worker"
	"ragflow/internal/pyvalue"
)

// AbstainSchema selects the sidecar's abstain mode: the library calls of the
// fork's abstain export and A/B scripts (vision_sidecar/canonical_abstain.py,
// ABSTAIN.md; wp9_u11_design.md §3.5).
const AbstainSchema = "fork-abstain.v1"

// The abstain ops.
const (
	AbstainOpExport = "export"
	AbstainOpAB     = "ab"
)

// abstainIdentifier is the sidecar's identifier() (canonical.py): the request
// id, the scope ids, the parse generation and the object keys.
var abstainIdentifier = regexp.MustCompile(`^[A-Za-z0-9_.:-]{1,128}$`)

// abstainHost is the host the sidecar's _model_endpoint admits.
var abstainHost = regexp.MustCompile(`^[A-Za-z0-9.-]{1,253}$`)

// AbstainExportScope is an export call's scope: one DONE document.
type AbstainExportScope struct {
	TenantID string `json:"tenant_id"`
	KBID     string `json:"kb_id"`
	DocID    string `json:"doc_id"`
}

// AbstainABScope is an A/B call's scope: the dataset.
type AbstainABScope struct {
	TenantID string `json:"tenant_id"`
	KBID     string `json:"kb_id"`
}

// AbstainRequest is one of AbstainExportRequest and AbstainABRequest.
type AbstainRequest interface {
	op() string
	valid(l Limits) bool
	frame() ([]byte, error)
	checkResult(data []byte, l Limits) (*AbstainResult, error)
}

// AbstainExportRequest is the export op's request (design §3.5, exact
// fields): the configs the fork's export reads for the document
// (forkrun.PlanConfigs of the fork profile and the document's config,
// Decision 16), the document's name and its parse generation (the newest
// task's pipeline_log_id, Decision 3).
// ParserConfig and KBParserConfig are JSON objects.
type AbstainExportRequest struct {
	RequestID       string
	Scope           AbstainExportScope
	GatewayURL      string
	Settings        worker.Settings
	ParserConfig    json.RawMessage
	KBParserConfig  json.RawMessage
	Name            string
	ParseGeneration string
}

// AbstainABRequest is the A/B op's request (design §3.5, exact fields).
// ModelID and Language are the command's flags as typed; VLMModelConfig is
// the resolved slot (Ref = pyvalue.Strip(ModelID)), nil when the model strips
// to empty or Go refused it (VLMUnresolvable). ObjectKeys are the admitted
// crop keys (the dataset's inventory, bucket = the KB). Records are the
// labelled records as U6 read them (pyvalue values), spliced into the frame
// as pyvalue.JSONDumps writes them.
type AbstainABRequest struct {
	RequestID       string
	Scope           AbstainABScope
	GatewayURL      string
	ModelID         string
	Language        string
	VLMModelConfig  *ChatModelConfig
	VLMUnresolvable bool
	ObjectKeys      [][2]string
	Records         []*pyvalue.Dict
}

// AbstainResult is a validated abstain result: Records for an export (the
// document's candidate records); Decisions (candidate_key → decision, in the
// sidecar's order), ABResult and AllLaneOff for an A/B. Every value is in
// pyvalue's domain, so floats and key order survive to the store write.
type AbstainResult struct {
	Records    []*pyvalue.Dict
	Decisions  *pyvalue.Dict
	ABResult   *pyvalue.Dict
	AllLaneOff bool
}

// CallAbstain runs abstain mode for one request. The frame is built field by
// field and the A/B's records are spliced in verbatim (design §3.5): a
// labelled record with NaN or ±Infinity crosses as Python carries it, which
// json.Marshal over the envelope would refuse.
func CallAbstain(ctx context.Context, command Command, request AbstainRequest, limits Limits) (*AbstainResult, error) {
	if ctx == nil || request == nil || !filepath.IsAbs(command.Executable) ||
		(command.Dir != "" && !filepath.IsAbs(command.Dir)) || !limits.valid() {
		return nil, ErrConfig
	}
	if !request.valid(limits) {
		return nil, ErrRequest
	}
	data, err := request.frame()
	if err != nil || len(data) > limits.MaxRequestBytes {
		return nil, ErrLimit
	}
	output, err := runProcess(ctx, command, data, limits.MaxResultBytes, limits.MaxStderrBytes, limits.Timeout)
	if err != nil {
		return nil, err
	}
	result, err := request.checkResult(output, limits)
	if err != nil {
		return nil, err
	}
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	return result, nil
}

// AbstainModelEndpoint is the slot's host:port as the sidecar's
// _model_endpoint(config, ("http", "https")) derives it: an http or https
// api_base with a plain host name, lowercased as urlsplit's hostname is; the
// URL's port as an int (`08080` is 8080), else, when absent or 0
// (`port or default`), 443 for https and 80 for http. The A/B's endpoint guard
// compares it with fork_sidecar.abstain.endpoints (pin A1, AB-1b).
func AbstainModelEndpoint(m ChatModelConfig) (string, bool) {
	u, err := url.Parse(m.APIBase)
	if err != nil || (u.Scheme != "http" && u.Scheme != "https") {
		return "", false
	}
	host := strings.ToLower(u.Hostname())
	if !abstainHost.MatchString(host) {
		return "", false
	}
	port := 0
	if text := u.Port(); text != "" {
		if port, err = strconv.Atoi(text); err != nil || port < 0 || port > 65535 {
			return "", false
		}
	}
	if port == 0 {
		port = 80
		if u.Scheme == "https" {
			port = 443
		}
	}
	return host + ":" + strconv.Itoa(port), true
}

type frameField struct {
	name  string
	value any
	raw   []byte
}

// buildFrame writes {"name":value,...} in the given order: each value through
// json.Marshal, a raw value as it is.
func buildFrame(fields []frameField) ([]byte, error) {
	var b bytes.Buffer
	b.WriteByte('{')
	for i, f := range fields {
		if i > 0 {
			b.WriteByte(',')
		}
		key, _ := json.Marshal(f.name)
		b.Write(key)
		b.WriteByte(':')
		if f.raw != nil {
			b.Write(f.raw)
			continue
		}
		value, err := json.Marshal(f.value)
		if err != nil {
			return nil, err
		}
		b.Write(value)
	}
	b.WriteByte('}')
	return b.Bytes(), nil
}

func (AbstainExportRequest) op() string { return AbstainOpExport }

func (r AbstainExportRequest) frame() ([]byte, error) {
	return buildFrame([]frameField{{name: "schema", value: AbstainSchema}, {name: "request_id", value: r.RequestID},
		{name: "op", value: AbstainOpExport}, {name: "scope", value: r.Scope}, {name: "gateway_url", value: r.GatewayURL},
		{name: "settings", value: r.Settings}, {name: "parser_config", value: r.ParserConfig},
		{name: "kb_parser_config", value: r.KBParserConfig}, {name: "name", value: r.Name},
		{name: "parse_generation", value: r.ParseGeneration}})
}

// valid admits what read_abstain_request admits of an export request: the
// identifiers, an http gateway URL, both configs JSON objects without a
// duplicate key or a non-finite number at any depth (the reader's _pairs and
// finite_tree).
func (r AbstainExportRequest) valid(l Limits) bool {
	return abstainIdentifier.MatchString(r.RequestID) && abstainIdentifier.MatchString(r.Scope.TenantID) &&
		abstainIdentifier.MatchString(r.Scope.KBID) && abstainIdentifier.MatchString(r.Scope.DocID) &&
		gatewayURL(r.GatewayURL) && jsonObject(r.ParserConfig, l) && jsonObject(r.KBParserConfig, l) &&
		abstainIdentifier.MatchString(r.ParseGeneration)
}

func (AbstainABRequest) op() string { return AbstainOpAB }

func (r AbstainABRequest) frame() ([]byte, error) {
	records := make([]any, len(r.Records))
	for i, record := range r.Records {
		records[i] = record
	}
	keys := r.ObjectKeys
	if keys == nil {
		keys = [][2]string{}
	}
	return buildFrame([]frameField{{name: "schema", value: AbstainSchema}, {name: "request_id", value: r.RequestID},
		{name: "op", value: AbstainOpAB}, {name: "scope", value: r.Scope}, {name: "gateway_url", value: r.GatewayURL},
		{name: "model_id", value: r.ModelID}, {name: "language", value: r.Language},
		{name: "vlm_model_config", value: r.VLMModelConfig}, {name: "vlm_unresolvable", value: r.VLMUnresolvable},
		{name: "object_keys", value: keys}, {name: "records", raw: []byte(pyvalue.JSONDumps(records))}})
}

// valid admits what read_abstain_request admits of an A/B request: the
// identifiers and gateway URL; the slot rule (Decision 12): a refused model
// has no slot, a model that strips to empty has neither, any other model has
// exactly one, and a slot is an image2text chat slot whose ref is the stripped
// model and whose endpoint derives; the object keys in the KB's bucket without
// repeats; at least one record, each with a str candidate_key and
// crop_member_ids a permutation of canonical.member_ids (D18, D23).
func (r AbstainABRequest) valid(l Limits) bool {
	if !abstainIdentifier.MatchString(r.RequestID) || !abstainIdentifier.MatchString(r.Scope.TenantID) ||
		!abstainIdentifier.MatchString(r.Scope.KBID) || !gatewayURL(r.GatewayURL) {
		return false
	}
	model := pyvalue.Strip(r.ModelID)
	switch m := r.VLMModelConfig; {
	case r.VLMUnresolvable:
		if m != nil || model == "" {
			return false
		}
	case m == nil:
		if model != "" {
			return false
		}
	default:
		if m.Ref != model || !validAbstainSlot(m) {
			return false
		}
	}
	seen := make(map[[2]string]bool, len(r.ObjectKeys))
	for _, key := range r.ObjectKeys {
		if key[0] != r.Scope.KBID || !abstainIdentifier.MatchString(key[1]) || seen[key] {
			return false
		}
		seen[key] = true
	}
	if len(r.Records) == 0 {
		return false
	}
	for _, record := range r.Records {
		if _, ok := AbstainRecordKey(record); !ok {
			return false
		}
	}
	return true
}

// validAbstainSlot is _read_vlm_slot's shape check of a slot: image2text, a
// known chat mode, ref a non-empty str of at most 512 characters, factory,
// model name and api_base non-empty strs of any content (no identifier cap or
// whitespace rule: the sidecar applies neither), profile and runtime name at
// most 512 characters, max_tokens not negative, and an endpoint that derives.
func validAbstainSlot(m *ChatModelConfig) bool {
	if m.ModelType != VLMModelType || (m.Mode != ChatModeStub && m.Mode != ChatModeCloud) ||
		m.Ref == "" || utf8.RuneCountInString(m.Ref) > maxChatOptionalRunes ||
		m.LLMFactory == "" || m.LLMName == "" || m.APIBase == "" || m.MaxTokens < 0 {
		return false
	}
	for _, optional := range []*string{m.Profile, m.RuntimeModelName} {
		if optional != nil && utf8.RuneCountInString(*optional) > maxChatOptionalRunes {
			return false
		}
	}
	_, ok := AbstainModelEndpoint(*m)
	return ok
}

// AbstainRecordKey is a labelled record's candidate_key when the record passes
// the A/B's record-shape guard (D18, D23): a non-empty str candidate_key, a
// dict canonical, and crop_member_ids a list of str whose code-point sort (=
// Python's str sort) equals canonical.member_ids.
func AbstainRecordKey(record *pyvalue.Dict) (string, bool) {
	if record == nil {
		return "", false
	}
	k, _ := record.Get("candidate_key")
	key, isText := k.(string)
	if !isText || key == "" {
		return "", false
	}
	c, _ := record.Get("canonical")
	canonical, isDict := c.(*pyvalue.Dict)
	m, _ := record.Get("crop_member_ids")
	crop, isList := m.([]any)
	if !isDict || !isList {
		return key, false
	}
	sorted := make([]string, len(crop))
	for i, id := range crop {
		s, ok := id.(string)
		if !ok {
			return key, false
		}
		sorted[i] = s
	}
	sort.Strings(sorted)
	want := make([]any, len(sorted))
	for i, s := range sorted {
		want[i] = s
	}
	members, _ := canonical.Get("member_ids")
	return key, pyvalue.Equal(any(want), members)
}

func gatewayURL(s string) bool {
	u, err := url.Parse(s)
	return err == nil && u.Scheme == "http" && u.Hostname() != "" && (u.Path == "" || u.Path == "/")
}

func jsonObject(raw json.RawMessage, l Limits) bool {
	var m map[string]json.RawMessage
	return inspectJSON(raw, l) == nil && json.Unmarshal(raw, &m) == nil && m != nil
}

// abstainEnvelope is the identity part of a result.
type abstainEnvelope struct {
	Schema    string          `json:"schema"`
	RequestID string          `json:"request_id"`
	Op        string          `json:"op"`
	Scope     json.RawMessage `json:"scope"`
}

// validateAbstainResult checks a result's envelope: exactly the op's fields,
// the request's identity (schema, request_id, op, scope), then decodes the
// op's values into pyvalue's domain. Non-finite numbers never pass (the
// sidecar writes allow_nan=False; encoding/json refuses the literals).
func validateAbstainResult(data []byte, op, requestID string, scope any, l Limits, extra ...string) (*abstainEnvelope, error) {
	if err := inspectJSON(data, l); err != nil {
		return nil, ErrResult
	}
	fields := append([]string{"schema", "request_id", "op", "scope"}, extra...)
	if !exactKeys(data, fields...) {
		return nil, ErrResult
	}
	var envelope abstainEnvelope
	if json.Unmarshal(data, &envelope) != nil || envelope.Schema != AbstainSchema || envelope.RequestID != requestID ||
		envelope.Op != op {
		return nil, ErrResult
	}
	want, _ := json.Marshal(scope)
	var gotScope, wantScope map[string]any
	if json.Unmarshal(envelope.Scope, &gotScope) != nil || json.Unmarshal(want, &wantScope) != nil ||
		len(gotScope) != len(wantScope) {
		return nil, ErrResult
	}
	for k, v := range wantScope {
		if gotScope[k] != v {
			return nil, ErrResult
		}
	}
	return &envelope, nil
}

func loadField(data []byte, name string, l Limits) (any, error) {
	raw := rawField(data, name)
	if raw == nil {
		return nil, ErrResult
	}
	value, err := pyvalue.JSONLoads(string(raw), l.MaxJSONDepth, pyvalue.SurrogateRefuse)
	if err != nil {
		return nil, ErrResult
	}
	return value, nil
}

// checkResult: an export's records, a list of dicts.
func (r AbstainExportRequest) checkResult(data []byte, l Limits) (*AbstainResult, error) {
	if _, err := validateAbstainResult(data, AbstainOpExport, r.RequestID, r.Scope, l, "records"); err != nil {
		return nil, err
	}
	value, err := loadField(data, "records", l)
	if err != nil {
		return nil, err
	}
	list, ok := value.([]any)
	if !ok {
		return nil, ErrResult
	}
	records := make([]*pyvalue.Dict, len(list))
	for i, item := range list {
		if records[i], ok = item.(*pyvalue.Dict); !ok {
			return nil, ErrResult
		}
	}
	return &AbstainResult{Records: records}, nil
}

// checkResult: an A/B's decisions (str values, keys among the sent records'
// candidate_keys, at most one per record), ab_result (a dict) and
// all_lane_off (a bool).
func (r AbstainABRequest) checkResult(data []byte, l Limits) (*AbstainResult, error) {
	if _, err := validateAbstainResult(data, AbstainOpAB, r.RequestID, r.Scope, l, "decisions", "ab_result",
		"all_lane_off"); err != nil {
		return nil, err
	}
	// Exactly true or false: encoding/json reads null into a bool as false.
	var flag bool
	switch string(bytes.TrimSpace(rawField(data, "all_lane_off"))) {
	case "true":
		flag = true
	case "false":
	default:
		return nil, ErrResult
	}
	value, err := loadField(data, "decisions", l)
	if err != nil {
		return nil, err
	}
	decisions, ok := value.(*pyvalue.Dict)
	if !ok || decisions.Len() > len(r.Records) {
		return nil, ErrResult
	}
	sent := make(map[string]bool, len(r.Records))
	for _, record := range r.Records {
		key, _ := AbstainRecordKey(record)
		sent[key] = true
	}
	for _, key := range decisions.Keys() {
		if v, _ := decisions.Get(key); !sent[key] {
			return nil, ErrResult
		} else if _, isText := v.(string); !isText {
			return nil, ErrResult
		}
	}
	value, err = loadField(data, "ab_result", l)
	if err != nil {
		return nil, err
	}
	abResult, ok := value.(*pyvalue.Dict)
	if !ok {
		return nil, ErrResult
	}
	return &AbstainResult{Decisions: decisions, ABResult: abResult, AllLaneOff: flag}, nil
}
