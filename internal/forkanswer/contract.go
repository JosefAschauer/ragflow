// Package forkanswer owns the answer workers' wire contract
// (vision_sidecar/ANSWER.md, fork-answer.v1): the start frame, the answer
// frame, the strict decoders of the frames a worker streams back, and the
// Answerer a chat turn runs through the answer worker pool.
package forkanswer

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"sort"
	"strconv"
	"strings"
	"time"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forkquery/route"
	"ragflow/internal/forkquery/worker"
)

// Protocol is the answer worker's wire version (ANSWER.md).
const Protocol = "fork-answer.v1"

// Database is where the worker's SELECT-only user connects (ANSWER.md
// "start"). No password travels: the worker reads it from its secret file.
type Database struct {
	Host           string `json:"host"`
	Port           int    `json:"port"`
	Name           string `json:"name"`
	User           string `json:"user"`
	MaxConnections int    `json:"max_connections"`
}

// Start is the answer worker's start frame (ANSWER.md "start"): the query
// start frame's keys plus database.
type Start struct {
	GatewayURL string
	Allow      []worker.Endpoint
	Qdrant     worker.QdrantSettings
	Database   Database
}

func (s Start) Frame() ([]byte, error) {
	return json.Marshal(map[string]any{"type": "start", "gateway_url": s.GatewayURL, "allow": s.Allow,
		"settings": worker.Settings{Qdrant: s.Qdrant}, "database": s.Database})
}

func (Start) Protocol() string { return Protocol }

func (Start) Name() string { return "canonical-answer" }

// Conversation is the stored session after Go's turn-start writes: message
// already ends with the question.
type Conversation struct {
	ID        string          `json:"id"`
	DialogID  string          `json:"dialog_id"`
	Name      string          `json:"name"`
	UserID    string          `json:"user_id"`
	Message   json.RawMessage `json:"message"`
	Reference json.RawMessage `json:"reference"`
}

// AnswerFrame is the answer frame (ANSWER.md "answer"): exactly its keys,
// no documents (the delegation Go registers is the document scope).
type AnswerFrame struct {
	Type         string          `json:"type"`
	RequestID    string          `json:"request_id"`
	Token        string          `json:"token"`
	ChatID       string          `json:"chat_id"`
	SessionID    string          `json:"session_id"`
	MessageID    string          `json:"message_id"`
	TenantIDs    []string        `json:"tenant_ids"`
	KBs          []route.FrameKB `json:"kbs"`
	Conversation Conversation    `json:"conversation"`
	// Request is the client's body as received.
	Request json.RawMessage `json:"request"`
	// TenantDefaults is the dialog tenant's default models (never inside
	// Request, which is the client's body).
	TenantDefaults TenantDefaults `json:"tenant_defaults"`
	// DialogColumns is the text of the dialog columns Go's refusals read,
	// from the same read (ANSWER.md "dialog_columns").
	DialogColumns DialogColumns `json:"dialog_columns"`
}

// DialogColumns is the frame value of dao.DialogColumnTexts: each column's
// text as the row holds it, null for SQL NULL. The worker decodes each the
// way the fork's model reads the column.
type DialogColumns struct {
	PromptConfig   *string `json:"prompt_config"`
	LLMSetting     *string `json:"llm_setting"`
	MetaDataFilter *string `json:"meta_data_filter"`
	KBIDs          *string `json:"kb_ids"`
}

// DialogColumnsOf is the frame value of the dialog read's column texts.
func DialogColumnsOf(texts dao.DialogColumnTexts) DialogColumns {
	return DialogColumns{PromptConfig: texts.PromptConfig, LLMSetting: texts.LLMSetting,
		MetaDataFilter: texts.MetaDataFilter, KBIDs: texts.KBIDs}
}

// TenantDefaults is a tenant's default models as the fork's tenant columns
// name them, from its owner user_tenant row (dao.TenantDefaultModels), where
// upstream's v1.0.0-rc3 migrate moved them (ANSWER.md "tenant_defaults").
type TenantDefaults struct {
	TenantID string             `json:"tenant_id"`
	Values   map[string]*string `json:"values"`
}

// TenantDefaultsOf is the frame value of the tenant's owner row.
func TenantDefaultsOf(tenantID string, owner *entity.UserTenant) TenantDefaults {
	text := func(value string) *string { return &value }
	return TenantDefaults{TenantID: tenantID, Values: map[string]*string{
		"llm_id": text(owner.LLMID), "tenant_llm_id": owner.TenantLLMID,
		"embd_id": text(owner.EmbdID), "tenant_embd_id": owner.TenantEmbdID,
		"asr_id": text(owner.ASRID), "tenant_asr_id": owner.TenantASRID,
		"img2txt_id": text(owner.Img2TxtID), "tenant_img2txt_id": owner.TenantImg2TxtID,
		"rerank_id": text(owner.RerankID), "tenant_rerank_id": owner.TenantRerankID,
		"tts_id": owner.TTSID, "tenant_tts_id": owner.TenantTTSID,
		"ocr_id": owner.OCRID, "tenant_ocr_id": owner.TenantOCRID,
	}}
}

// Encode is the frame's bytes. Raw values keep their numbers; strings are not
// HTML-escaped.
func (f *AnswerFrame) Encode() ([]byte, error) {
	var buf bytes.Buffer
	encoder := json.NewEncoder(&buf)
	encoder.SetEscapeHTML(false)
	if err := encoder.Encode(f); err != nil {
		return nil, err
	}
	return bytes.TrimSuffix(buf.Bytes(), []byte("\n")), nil
}

// Event is one event frame (ANSWER.md "event"); Data is the route's payload
// data as the worker wrote it.
type Event struct {
	Type      string          `json:"type"`
	RequestID string          `json:"request_id"`
	Seq       int64           `json:"seq"`
	Data      json.RawMessage `json:"data"`
}

// Persist is the shadow state the fork's stream would save: the session's
// last message and last reference.
type Persist struct {
	Message   json.RawMessage `json:"message"`
	Reference json.RawMessage `json:"reference"`
}

// Terminal is the one terminal frame of an answer (ANSWER.md "Terminal
// frames"): final, error, refused or boundary; the fields of the other kinds
// stay zero.
type Terminal struct {
	Type           string                 `json:"type"`
	RequestID      string                 `json:"request_id"`
	Seq            int64                  `json:"seq"`
	Retire         bool                   `json:"retire"`
	Data           json.RawMessage        `json:"data"`
	Persist        *Persist               `json:"persist"`
	Phase          string                 `json:"phase"`
	HTTPStatus     *int                   `json:"http_status"`
	Code           string                 `json:"code"`
	Detail         string                 `json:"detail"`
	RerankFallback []route.RerankFallback `json:"rerank_fallback"`
}

// ErrMalformedFrame reports a streamed frame outside the contract.
var ErrMalformedFrame = errors.New("forkanswer: malformed frame")

// terminalKeys are each terminal kind's keys besides type, request_id, seq
// and retire: required, then optional.
var terminalKeys = map[string]struct{ required, optional []string }{
	"final":    {required: []string{"data", "persist", "rerank_fallback"}},
	"error":    {required: []string{"phase", "data", "http_status", "persist", "rerank_fallback"}},
	"refused":  {},
	"boundary": {required: []string{"code"}, optional: []string{"detail"}},
}

// DecodeTerminal decodes a terminal frame strictly: its kind's exact key set,
// every value of its type, nothing trailing.
func DecodeTerminal(frame []byte) (*Terminal, error) {
	var keys map[string]json.RawMessage
	if err := json.Unmarshal(frame, &keys); err != nil {
		return nil, fmt.Errorf("%w: %v", ErrMalformedFrame, err)
	}
	var kind string
	if err := json.Unmarshal(keys["type"], &kind); err != nil {
		return nil, fmt.Errorf("%w: no type", ErrMalformedFrame)
	}
	shape, ok := terminalKeys[kind]
	if !ok {
		return nil, fmt.Errorf("%w: %q is not a terminal frame", ErrMalformedFrame, kind)
	}
	if err := exactKeys(keys, append([]string{"type", "request_id", "seq", "retire"}, shape.required...), shape.optional); err != nil {
		return nil, err
	}
	if retire := string(bytes.TrimSpace(keys["retire"])); retire != "true" && retire != "false" {
		return nil, fmt.Errorf("%w: retire %s is not a boolean", ErrMalformedFrame, retire)
	}
	var t Terminal
	if err := strictDecode(frame, &t); err != nil {
		return nil, err
	}
	switch {
	case t.RequestID == "" || t.Seq < 1:
		return nil, fmt.Errorf("%w: request_id or seq", ErrMalformedFrame)
	case kind == "error" && t.Phase != "setup" && t.Phase != "generate":
		return nil, fmt.Errorf("%w: phase %q", ErrMalformedFrame, t.Phase)
	case kind == "boundary" && t.Code == "":
		return nil, fmt.Errorf("%w: boundary without code", ErrMalformedFrame)
	case (kind == "final" || kind == "error") && t.RerankFallback == nil:
		return nil, fmt.Errorf("%w: rerank_fallback is not a list", ErrMalformedFrame)
	case t.Persist != nil && (t.Persist.Message == nil || t.Persist.Reference == nil):
		return nil, fmt.Errorf("%w: persist without message or reference", ErrMalformedFrame)
	}
	for _, f := range t.RerankFallback {
		if f.Kind != "multimodal" && f.Kind != "cross_encoder" {
			return nil, fmt.Errorf("%w: rerank_fallback kind %q", ErrMalformedFrame, f.Kind)
		}
	}
	return &t, nil
}

// CheckTerminal is the answer pool's terminal check (worker.Config.CheckTerminal).
func CheckTerminal(frame []byte) error {
	_, err := DecodeTerminal(frame)
	return err
}

// DecodeEvent decodes an event frame strictly.
func DecodeEvent(frame []byte) (*Event, error) {
	var keys map[string]json.RawMessage
	if err := json.Unmarshal(frame, &keys); err != nil {
		return nil, fmt.Errorf("%w: %v", ErrMalformedFrame, err)
	}
	if err := exactKeys(keys, []string{"type", "request_id", "seq", "data"}, nil); err != nil {
		return nil, err
	}
	var e Event
	if err := strictDecode(frame, &e); err != nil {
		return nil, err
	}
	if e.Type != "event" || e.RequestID == "" || e.Seq < 1 {
		return nil, fmt.Errorf("%w: not an event", ErrMalformedFrame)
	}
	return &e, nil
}

func exactKeys(keys map[string]json.RawMessage, required, optional []string) error {
	allowed := map[string]bool{}
	for _, key := range optional {
		allowed[key] = true
	}
	for _, key := range required {
		if _, ok := keys[key]; !ok {
			return fmt.Errorf("%w: missing %s", ErrMalformedFrame, key)
		}
		allowed[key] = true
	}
	var extra []string
	for key := range keys {
		if !allowed[key] {
			extra = append(extra, key)
		}
	}
	if len(extra) > 0 {
		sort.Strings(extra)
		return fmt.Errorf("%w: unknown keys %s", ErrMalformedFrame, strings.Join(extra, ", "))
	}
	return nil
}

func strictDecode(frame []byte, into any) error {
	decoder := json.NewDecoder(bytes.NewReader(frame))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(into); err != nil {
		return fmt.Errorf("%w: %v", ErrMalformedFrame, err)
	}
	if _, err := decoder.Token(); err != io.EOF {
		return fmt.Errorf("%w: trailing data", ErrMalformedFrame)
	}
	return nil
}

// Activity is one liveness frame of a turn (ANSWER.md "bound", "alive",
// "draining"), in the order the worker wrote it.
type Activity struct {
	// Type is "bound", "alive" or "draining".
	Type string
	// IdleTimeout is a bound frame's silence bound (0: the turn is never cut)
	// and Keepalive its keepalive interval.
	IdleTimeout time.Duration
	Keepalive   time.Duration
	// Draining is a draining frame's terminal as of the drain: the kind as
	// Type and Retire set (Go answers from it only after killing the worker).
	Draining *Terminal
}

// maxBoundSeconds bounds a bound frame's durations to what a time.Duration
// holds with room for the turn's arithmetic.
const maxBoundSeconds = 1e9

// DecodeBound decodes a bound frame strictly: idle_timeout a number of
// seconds >= 0, keepalive_interval > 0.
func DecodeBound(frame []byte) (*Activity, error) {
	var keys map[string]json.RawMessage
	if err := json.Unmarshal(frame, &keys); err != nil {
		return nil, fmt.Errorf("%w: %v", ErrMalformedFrame, err)
	}
	if err := exactKeys(keys, []string{"type", "request_id", "seq", "idle_timeout", "keepalive_interval"}, nil); err != nil {
		return nil, err
	}
	// Pointers: a null value is refused, never read as 0 (no bound).
	var b struct {
		Type        string   `json:"type"`
		RequestID   string   `json:"request_id"`
		Seq         int64    `json:"seq"`
		IdleTimeout *float64 `json:"idle_timeout"`
		Keepalive   *float64 `json:"keepalive_interval"`
	}
	if err := strictDecode(frame, &b); err != nil {
		return nil, err
	}
	switch {
	case b.Type != "bound" || b.RequestID == "" || b.Seq < 1:
		return nil, fmt.Errorf("%w: not a bound frame", ErrMalformedFrame)
	case b.IdleTimeout == nil || !(*b.IdleTimeout >= 0 && *b.IdleTimeout <= maxBoundSeconds):
		return nil, fmt.Errorf("%w: idle_timeout", ErrMalformedFrame)
	case b.Keepalive == nil || !(*b.Keepalive > 0 && *b.Keepalive <= maxBoundSeconds):
		return nil, fmt.Errorf("%w: keepalive_interval", ErrMalformedFrame)
	}
	return &Activity{Type: "bound", IdleTimeout: seconds(*b.IdleTimeout), Keepalive: seconds(*b.Keepalive)}, nil
}

func seconds(s float64) time.Duration { return time.Duration(s * float64(time.Second)) }

// DecodeAlive decodes an alive frame strictly.
func DecodeAlive(frame []byte) (*Activity, error) {
	var keys map[string]json.RawMessage
	if err := json.Unmarshal(frame, &keys); err != nil {
		return nil, fmt.Errorf("%w: %v", ErrMalformedFrame, err)
	}
	if err := exactKeys(keys, []string{"type", "request_id", "seq"}, nil); err != nil {
		return nil, err
	}
	var a struct {
		Type      string `json:"type"`
		RequestID string `json:"request_id"`
		Seq       int64  `json:"seq"`
	}
	if err := strictDecode(frame, &a); err != nil {
		return nil, err
	}
	if a.Type != "alive" || a.RequestID == "" || a.Seq < 1 {
		return nil, fmt.Errorf("%w: not an alive frame", ErrMalformedFrame)
	}
	return &Activity{Type: "alive"}, nil
}

// DecodeDraining decodes a draining frame strictly: kind final, error or
// boundary, and exactly that terminal kind's values (no retire).
func DecodeDraining(frame []byte) (*Activity, error) {
	var keys map[string]json.RawMessage
	if err := json.Unmarshal(frame, &keys); err != nil {
		return nil, fmt.Errorf("%w: %v", ErrMalformedFrame, err)
	}
	var kind, typ string
	if json.Unmarshal(keys["type"], &typ) != nil || typ != "draining" {
		return nil, fmt.Errorf("%w: not a draining frame", ErrMalformedFrame)
	}
	if json.Unmarshal(keys["kind"], &kind) != nil || (kind != "final" && kind != "error" && kind != "boundary") {
		return nil, fmt.Errorf("%w: draining kind", ErrMalformedFrame)
	}
	if _, ok := keys["retire"]; ok {
		return nil, fmt.Errorf("%w: unknown keys retire", ErrMalformedFrame)
	}
	// The terminal of that kind, as the worker would write it after a drain
	// that never ends: the same strict decoder.
	delete(keys, "kind")
	keys["type"] = json.RawMessage(strconv.Quote(kind))
	keys["retire"] = json.RawMessage("true")
	var buf bytes.Buffer
	encoder := json.NewEncoder(&buf)
	encoder.SetEscapeHTML(false)
	if err := encoder.Encode(keys); err != nil {
		return nil, fmt.Errorf("%w: %v", ErrMalformedFrame, err)
	}
	t, err := DecodeTerminal(bytes.TrimSuffix(buf.Bytes(), []byte("\n")))
	if err != nil {
		return nil, err
	}
	// Data is relayed as bytes: the worker's own, never the re-encoding
	// (which escapes U+2028/U+2029).
	if t.Data != nil {
		t.Data = keys["data"]
	}
	return &Activity{Type: "draining", Draining: t}, nil
}

// streamFrames are the answer protocol's frames besides events and the
// terminal frames (worker.Config.StreamFrames).
var streamFrames = []string{"bound", "alive", "draining"}

// NewPool is the answer worker pool: cfg with the answer contract, its
// terminal check and its liveness frames.
func NewPool(cfg worker.Config, start Start) (*worker.Pool, error) {
	cfg.Start = start
	cfg.CheckTerminal = CheckTerminal
	cfg.StreamFrames = streamFrames
	return worker.NewPool(cfg)
}

// Answerer runs one chat turn in an answer worker: the answer frame in, its
// events to onEvent and its liveness frames to onActivity as they arrive,
// the terminal frame out. An error is the lab's (busy, deadline, crash,
// protocol, memory, or a callback's own), never a fork answer.
type Answerer interface {
	Stream(ctx context.Context, frame *AnswerFrame, onEvent func(*Event) error, onActivity func(*Activity) error) (*Terminal, error)
}

// Streamer is the answer worker pool (*worker.Pool).
type Streamer interface {
	Stream(ctx context.Context, request []byte, onFrame func(frame []byte) error) ([]byte, error)
}

var _ Streamer = (*worker.Pool)(nil)

// PoolAnswerer is the Answerer over the answer worker pool.
type PoolAnswerer struct{ Pool Streamer }

var _ Answerer = PoolAnswerer{}

// Stream relays the turn's frames in the protocol's order (ANSWER.md
// "Frames"): at most one bound, before any alive; nothing but the terminal
// after draining. A frame out of that order or malformed ends the worker as
// any protocol violation does.
func (a PoolAnswerer) Stream(ctx context.Context, frame *AnswerFrame, onEvent func(*Event) error, onActivity func(*Activity) error) (*Terminal, error) {
	body, err := frame.Encode()
	if err != nil {
		return nil, err
	}
	bound, draining := false, false
	terminal, err := a.Pool.Stream(ctx, body, func(raw []byte) error {
		var head struct {
			Type string `json:"type"`
		}
		_ = json.Unmarshal(raw, &head) // the pool has decoded the frame's head
		var activity *Activity
		var err error
		switch {
		case draining:
			err = fmt.Errorf("%w: %q frame after draining", ErrMalformedFrame, head.Type)
		case head.Type == "event":
			var event *Event
			if event, err = DecodeEvent(raw); err == nil {
				return onEvent(event)
			}
		case head.Type == "bound" && bound:
			err = fmt.Errorf("%w: a second bound frame", ErrMalformedFrame)
		case head.Type == "bound":
			bound = true
			activity, err = DecodeBound(raw)
		case head.Type == "alive" && !bound:
			err = fmt.Errorf("%w: alive before bound", ErrMalformedFrame)
		case head.Type == "alive":
			activity, err = DecodeAlive(raw)
		case head.Type == "draining":
			draining = true
			activity, err = DecodeDraining(raw)
		default:
			err = fmt.Errorf("%w: %q frame", ErrMalformedFrame, head.Type)
		}
		if err != nil {
			return fmt.Errorf("%w: %v", worker.ErrProtocol, err)
		}
		return onActivity(activity)
	})
	if err != nil {
		return nil, err
	}
	return DecodeTerminal(terminal)
}
