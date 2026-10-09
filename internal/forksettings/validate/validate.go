// Package validate is the Go caller of the fork settings validator
// (vision_sidecar/VALIDATE.md, fork-validate.v1; Gate F plan v2 §F1): the
// fork's own request models run on the raw body of a dataset create, a dataset
// update or a document PATCH in a long-lived worker pool
// (internal/forkquery/worker). The worker answers the fork's message or the
// validated dump; the route shell (authentication, ownership, codes, order,
// storage) stays with the caller.
package validate

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"strconv"
	"sync/atomic"

	"ragflow/internal/forkquery/worker"
)

// Protocol is the validator's wire version (VALIDATE.md).
const Protocol = "fork-validate.v1"

// The request bounds (VALIDATE.md "validate", a lab deviation: the fork admits
// bodies up to its MAX_CONTENT_LENGTH). The worker refuses larger fields with
// the same numbers; a request over them is ErrRequest before the pool.
const (
	// MaxContentType bounds the Content-Type header's raw bytes (the worker
	// counts the characters of their Latin-1 decoding: the same number).
	MaxContentType = 1024
	// MaxDatasetID bounds the path's dataset id in bytes.
	MaxDatasetID = 512
	// frameReserve covers every request-frame byte beside the body's base64:
	// the fixed keys and request id (under 200 bytes) plus ContentType and
	// DatasetID at their bounds under JSON's widest escape (6 bytes per raw
	// byte; a Latin-1 rune is at most 2 UTF-8 bytes, a control 6 escaped).
	frameReserve = 16 << 10
	// MaxBody bounds the raw body so that its base64 form and the envelope fit
	// worker.MaxRequestFrame (12 570 624 bytes, a multiple of 3).
	MaxBody = (worker.MaxRequestFrame - frameReserve) / 4 * 3
)

// Kind names the route whose request model validates the body.
type Kind string

const (
	DatasetCreate  Kind = "dataset_create"  // POST /datasets: CreateDatasetReq, full dump
	DatasetUpdate  Kind = "dataset_update"  // PUT /datasets/<id>: UpdateDatasetReq, partial dump
	DocumentUpdate Kind = "document_update" // PATCH …/documents/<id>: UpdateDocumentReq
)

// Stages of a fork message (ok false with a message).
const (
	// StageRequest: validate_and_parse_json_request's message on a dataset
	// route (the fork answers it with code 101 before any store read).
	StageRequest = "request"
	// StageExt: the lab's top-level ext rule (F-SET-8): a refused key or the
	// formatted message of the admitted keys' validation.
	StageExt = "ext"
	// StageName: the document route's explicit null-name refusal (102, before
	// the ownership checks).
	StageName = "name"
	// StageModel: UpdateDocumentReq's message (102, after the ownership checks).
	StageModel = "model"
)

// Contract is the validator's start frame and identity on the worker frames.
type Contract struct{}

func (Contract) Frame() ([]byte, error) { return []byte(`{"type":"start"}`), nil }

func (Contract) Protocol() string { return Protocol }

func (Contract) Name() string { return "canonical-validate" }

// NewPool is a worker pool of validators: cfg's process, bounds and budgets,
// with the validator's contract and answer check.
func NewPool(cfg worker.Config) (*worker.Pool, error) {
	cfg.Start = Contract{}
	cfg.CheckAnswer = CheckAnswer
	return worker.NewPool(cfg)
}

// Request is one route's input as the route received it.
type Request struct {
	Kind Kind
	// ContentType is the Content-Type header's raw bytes as net/http holds
	// them (not necessarily UTF-8), nil when the request had none. Validate
	// sends their Latin-1 decoding, one rune per byte, as the fork's Quart
	// decodes header bytes and echoes them in its message.
	ContentType *string
	// Body is the raw request body, decoded by the worker as the fork does.
	Body []byte
	// DatasetID is the path's dataset id (DatasetUpdate only; the fork injects
	// it into the model and strips it from the dump).
	DatasetID string
}

// Answer is the validator's result for one request. Exactly one outcome is
// set: OK (Dump and Ext, or DocumentBody and Model), a fork Message (with its
// Stage), an ext refusal (RefusedKey), or an exception that reaches the fork's
// app error handler (Error). Values stay raw JSON so numbers keep the worker's
// spelling (8.0 stays a float); decode them with json.Decoder.UseNumber.
type Answer struct {
	Kind Kind
	OK   bool
	// Dump is the dataset route's validated dump (by alias; create:
	// exclude_unset=False, update: exclude_unset=True, path id stripped), never
	// with an `ext` key.
	Dump json.RawMessage
	// Ext holds the validated values of the admitted top-level `ext` keys; the
	// caller applies them after its auto_metadata_config mapping (ext wins).
	Ext json.RawMessage
	// DocumentBody is the document route's raw body after the fork's RAPTOR
	// normaliser: what the route reads keys from and merges into storage.
	DocumentBody json.RawMessage
	// Model is what the document route reads from the validated model.
	Model *DocumentModel

	Stage   string
	Message string

	RefusedKey string
	// Reason is unknown_field or reserved_field.
	Reason string

	Error *ForkError
}

// DocumentModel is UpdateDocumentReq's attributes the PATCH route reads.
type DocumentModel struct {
	Name                  *string         `json:"name"`
	ChunkMethod           *string         `json:"chunk_method"`
	PipelineID            *string         `json:"pipeline_id"`
	Enabled               *json.Number    `json:"enabled"`
	ChunkCount            *json.Number    `json:"chunk_count"`
	TokenCount            *json.Number    `json:"token_count"`
	Progress              *json.Number    `json:"progress"`
	MetaFields            json.RawMessage `json:"meta_fields"`
	ParserConfigResetKeys []string        `json:"parser_config_reset_keys"`
	// ParserConfig is nil when the body set none; Ext is the validated
	// parser_config.ext.
	ParserConfig *struct {
		Ext json.RawMessage `json:"ext"`
	} `json:"parser_config"`
}

// ForkError is an exception the fork's route does not catch (QUERY.md's error
// shape): the caller applies the app handler's mapping (server_error_response).
type ForkError struct {
	Type string          `json:"type"`
	Repr string          `json:"repr"`
	Str  string          `json:"str"`
	Code json.RawMessage `json:"code"`
}

// BoundaryError is the worker's refusal of a request it cannot answer as the
// fork (a non-finite number or a lone surrogate in the result:
// output_nonfinite, output_encoding; a malformed request frame). Never a fork
// answer: the caller fails the request by name.
type BoundaryError struct{ Code string }

func (e *BoundaryError) Error() string { return "fork validator: boundary " + e.Code }

// ErrRequest reports a request this client does not send.
var ErrRequest = errors.New("fork validator: invalid request")

// Caller is the worker pool (*worker.Pool).
type Caller interface {
	Call(ctx context.Context, request []byte) ([]byte, error)
}

// Client sends validate frames to a pool.
type Client struct {
	pool Caller
	seq  atomic.Uint64
}

// New is a client of pool (from NewPool).
func New(pool Caller) *Client { return &Client{pool: pool} }

type requestFrame struct {
	Type        string            `json:"type"`
	RequestID   string            `json:"request_id"`
	Kind        Kind              `json:"kind"`
	ContentType *string           `json:"content_type"`
	Body        string            `json:"body"`
	Path        map[string]string `json:"path"`
}

// Validate runs the fork's request model for req. A pool error (busy, not
// started, deadline, crash, protocol, memory: worker.Err*) or a boundary
// refusal is returned as an error; every fork outcome is an Answer.
func (c *Client) Validate(ctx context.Context, req Request) (*Answer, error) {
	path := map[string]string{}
	switch req.Kind {
	case DatasetUpdate:
		path["dataset_id"] = req.DatasetID
	case DatasetCreate, DocumentUpdate:
		if req.DatasetID != "" {
			return nil, fmt.Errorf("%w: %s takes no path id", ErrRequest, req.Kind)
		}
	default:
		return nil, fmt.Errorf("%w: kind %q", ErrRequest, req.Kind)
	}
	if len(req.Body) > MaxBody {
		return nil, fmt.Errorf("%w: body of %d bytes over %d", ErrRequest, len(req.Body), MaxBody)
	}
	if req.ContentType != nil && len(*req.ContentType) > MaxContentType {
		return nil, fmt.Errorf("%w: content type of %d bytes over %d", ErrRequest, len(*req.ContentType), MaxContentType)
	}
	if len(req.DatasetID) > MaxDatasetID {
		return nil, fmt.Errorf("%w: dataset id of %d bytes over %d", ErrRequest, len(req.DatasetID), MaxDatasetID)
	}
	var contentType *string
	if req.ContentType != nil {
		decoded := latin1(*req.ContentType)
		contentType = &decoded
	}
	frame, err := json.Marshal(requestFrame{Type: "validate", RequestID: "v-" + strconv.FormatUint(c.seq.Add(1), 10),
		Kind: req.Kind, ContentType: contentType, Body: base64.StdEncoding.EncodeToString(req.Body), Path: path})
	if err != nil {
		return nil, err
	}
	if len(frame) > worker.MaxRequestFrame {
		// Unreachable within the bounds above; never the pool's frame-size error.
		return nil, fmt.Errorf("%w: request frame of %d bytes over %d", ErrRequest, len(frame), worker.MaxRequestFrame)
	}
	raw, err := c.pool.Call(ctx, frame)
	if err != nil {
		return nil, err
	}
	if err := CheckAnswer(raw); err != nil {
		return nil, fmt.Errorf("%w: %v", worker.ErrProtocol, err)
	}
	var a resultFrame
	if err := json.Unmarshal(raw, &a); err != nil {
		return nil, fmt.Errorf("%w: %v", worker.ErrProtocol, err)
	}
	if a.Boundary != nil {
		return nil, &BoundaryError{Code: *a.Boundary}
	}
	if a.Kind == nil || *a.Kind != req.Kind {
		return nil, fmt.Errorf("%w: answer for another kind", worker.ErrProtocol)
	}
	answer := &Answer{Kind: req.Kind, OK: a.OK, Dump: a.Dump, Ext: a.Ext, DocumentBody: a.Body, Model: a.Model,
		Error: a.Error}
	if a.Stage != nil {
		answer.Stage = *a.Stage
	}
	if a.Message != nil {
		answer.Message = *a.Message
	}
	if a.RefusedKey != nil {
		answer.RefusedKey, answer.Reason = *a.RefusedKey, *a.Reason
	}
	return answer, nil
}

// latin1 is the Latin-1 decoding of raw: one rune (U+0000-U+00FF) per byte.
func latin1(raw string) string {
	runes := make([]rune, len(raw))
	for i := 0; i < len(raw); i++ {
		runes[i] = rune(raw[i])
	}
	return string(runes)
}

// resultFrame is a result frame as CheckAnswer admits it.
type resultFrame struct {
	Kind       *Kind           `json:"kind"`
	OK         bool            `json:"ok"`
	Dump       json.RawMessage `json:"dump"`
	Ext        json.RawMessage `json:"ext"`
	Body       json.RawMessage `json:"body"`
	Model      *DocumentModel  `json:"model"`
	Stage      *string         `json:"stage"`
	Message    *string         `json:"message"`
	RefusedKey *string         `json:"refused_key"`
	Reason     *string         `json:"reason"`
	Error      *ForkError      `json:"error"`
	Boundary   *string         `json:"boundary"`
}

var (
	boundaryCode = regexp.MustCompile(`^[a-z_]{1,64}$`)
	// Each outcome's exact key set beside type, request_id, kind and ok.
	outcomes = map[string][]string{
		"dataset ok":  {"dump", "ext"},
		"document ok": {"body", "model"},
		"message":     {"stage", "message"},
		"refusal":     {"stage", "refused_key", "reason"},
		"error":       {"error"},
		"boundary":    {"boundary"},
	}
	modelKeys = []string{"name", "chunk_method", "pipeline_id", "enabled", "chunk_count", "token_count", "progress",
		"meta_fields", "parser_config_reset_keys", "parser_config"}
	errorKeys = []string{"type", "repr", "str", "code"}
	// The JSON types each model attribute may take.
	modelTypeSet = map[string][]byte{
		"name": {'n', 's'}, "chunk_method": {'n', 's'}, "pipeline_id": {'n', 's'},
		"enabled": {'n', '0'}, "chunk_count": {'n', '0'}, "token_count": {'n', '0'}, "progress": {'n', '0'},
		"meta_fields": {'n', 'o'}, "parser_config_reset_keys": {'n', 'a'}, "parser_config": {'n', 'o'},
	}
)

// CheckAnswer validates a result frame's whole shape (VALIDATE.md "result");
// the pool ends a worker whose frame it rejects.
func CheckAnswer(answer []byte) error {
	var top map[string]json.RawMessage
	if err := json.Unmarshal(answer, &top); err != nil {
		return err
	}
	var kind *Kind
	var ok bool
	if json.Unmarshal(top["kind"], &kind) != nil || !is(top["ok"], 'b') || json.Unmarshal(top["ok"], &ok) != nil {
		return errors.New("kind or ok malformed")
	}
	outcome := ""
	switch {
	case ok && kind != nil && *kind == DocumentUpdate:
		outcome = "document ok"
	case ok && kind != nil:
		outcome = "dataset ok"
	case has(top, "boundary"):
		outcome = "boundary"
	case has(top, "error"):
		outcome = "error"
	case has(top, "refused_key"):
		outcome = "refusal"
	default:
		outcome = "message"
	}
	if kind == nil && outcome != "boundary" {
		return errors.New("only a boundary answer may lack the kind")
	}
	if ok != (outcome == "dataset ok" || outcome == "document ok") {
		return fmt.Errorf("ok %v on a %s answer", ok, outcome)
	}
	if kind != nil && *kind != DatasetCreate && *kind != DatasetUpdate && *kind != DocumentUpdate {
		return fmt.Errorf("unknown kind %q", *kind)
	}
	want := append([]string{"type", "request_id", "kind", "ok"}, outcomes[outcome]...)
	if err := exactKeys(top, want); err != nil {
		return fmt.Errorf("%s answer: %w", outcome, err)
	}
	dataset := kind != nil && *kind != DocumentUpdate
	switch outcome {
	case "dataset ok":
		return objects(top, "dump", "ext")
	case "document ok":
		if err := objects(top, "body", "model"); err != nil {
			return err
		}
		var model map[string]json.RawMessage
		_ = json.Unmarshal(top["model"], &model)
		if err := exactKeys(model, modelKeys); err != nil {
			return fmt.Errorf("model: %w", err)
		}
		if err := modelTypes(model); err != nil {
			return fmt.Errorf("model: %w", err)
		}
		var m DocumentModel
		if err := json.Unmarshal(top["model"], &m); err != nil {
			return fmt.Errorf("model: %w", err)
		}
		if m.ParserConfig != nil {
			var pc map[string]json.RawMessage
			if json.Unmarshal(model["parser_config"], &pc) != nil || exactKeys(pc, []string{"ext"}) != nil ||
				objects(pc, "ext") != nil {
				return errors.New("model parser_config is not {ext: object}")
			}
		}
		return nil
	case "message":
		var stage, message string
		if !is(top["stage"], 's') || !is(top["message"], 's') || json.Unmarshal(top["stage"], &stage) != nil ||
			json.Unmarshal(top["message"], &message) != nil || message == "" {
			return errors.New("message answer malformed")
		}
		if dataset && stage != StageRequest && stage != StageExt || !dataset && stage != StageName && stage != StageModel {
			return fmt.Errorf("stage %q for kind %s", stage, *kind)
		}
		return nil
	case "refusal":
		var stage, key, reason string
		if !is(top["stage"], 's') || !is(top["refused_key"], 's') || !is(top["reason"], 's') ||
			json.Unmarshal(top["stage"], &stage) != nil || json.Unmarshal(top["refused_key"], &key) != nil ||
			json.Unmarshal(top["reason"], &reason) != nil || !dataset || stage != StageExt ||
			reason != "unknown_field" && reason != "reserved_field" {
			return errors.New("ext refusal malformed")
		}
		return nil
	case "error":
		var e map[string]json.RawMessage
		if json.Unmarshal(top["error"], &e) != nil || exactKeys(e, errorKeys) != nil || !is(e["type"], 's') ||
			!is(e["repr"], 's') || !is(e["str"], 's') || !is(e["code"], 'n', 'b', 's', '0') {
			return errors.New("error answer malformed")
		}
		var fe ForkError
		return json.Unmarshal(top["error"], &fe)
	default:
		var code string
		if !is(top["boundary"], 's') || json.Unmarshal(top["boundary"], &code) != nil || !boundaryCode.MatchString(code) {
			return errors.New("boundary code malformed")
		}
		return nil
	}
}

// is reports whether raw is a JSON value of one of the given types: 'n' null,
// 'b' boolean, 's' string, '0' number, 'o' object, 'a' array (by its first
// byte; json.Unmarshal has checked the whole value). Go's decoder alone admits
// null for a string or bool and a quoted number for a json.Number.
func is(raw json.RawMessage, types ...byte) bool {
	raw = bytes.TrimLeft(raw, " \t\r\n")
	if len(raw) == 0 {
		return false
	}
	var t byte
	switch c := raw[0]; {
	case c == 'n':
		t = 'n'
	case c == 't' || c == 'f':
		t = 'b'
	case c == '"':
		t = 's'
	case c == '-' || c >= '0' && c <= '9':
		t = '0'
	case c == '{':
		t = 'o'
	case c == '[':
		t = 'a'
	}
	return t != 0 && bytes.IndexByte(types, t) >= 0
}

// modelTypes checks each document-model value's JSON type (the attributes'
// types in UpdateDocumentReq).
func modelTypes(model map[string]json.RawMessage) error {
	for key, types := range modelTypeSet {
		if !is(model[key], types...) {
			return fmt.Errorf("%s has the wrong type", key)
		}
	}
	var keys []json.RawMessage
	if is(model["parser_config_reset_keys"], 'a') {
		if err := json.Unmarshal(model["parser_config_reset_keys"], &keys); err != nil {
			return err
		}
		for _, key := range keys {
			if !is(key, 's') {
				return errors.New("parser_config_reset_keys holds a non-string")
			}
		}
	}
	return nil
}

func has(m map[string]json.RawMessage, key string) bool {
	_, ok := m[key]
	return ok
}

func exactKeys(m map[string]json.RawMessage, want []string) error {
	if len(m) != len(want) {
		return fmt.Errorf("keys %d, want %v", len(m), want)
	}
	for _, key := range want {
		if !has(m, key) {
			return fmt.Errorf("missing %q", key)
		}
	}
	return nil
}

// objects checks that each key holds a JSON object.
func objects(m map[string]json.RawMessage, keys ...string) error {
	for _, key := range keys {
		var v map[string]json.RawMessage
		if err := json.Unmarshal(m[key], &v); err != nil || v == nil {
			return fmt.Errorf("%s is not an object", key)
		}
	}
	return nil
}
