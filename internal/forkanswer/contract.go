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
	"strings"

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

// NewPool is the answer worker pool: cfg with the answer contract and its
// terminal check.
func NewPool(cfg worker.Config, start Start) (*worker.Pool, error) {
	cfg.Start = start
	cfg.CheckTerminal = CheckTerminal
	return worker.NewPool(cfg)
}

// Answerer runs one chat turn in an answer worker: the answer frame in, its
// events to onEvent as they arrive, the terminal frame out. An error is the
// lab's (busy, deadline, crash, protocol, memory, or onEvent's own), never a
// fork answer.
type Answerer interface {
	Stream(ctx context.Context, frame *AnswerFrame, onEvent func(*Event) error) (*Terminal, error)
}

// Streamer is the answer worker pool (*worker.Pool).
type Streamer interface {
	Stream(ctx context.Context, request []byte, onEvent func(frame []byte) error) ([]byte, error)
}

var _ Streamer = (*worker.Pool)(nil)

// PoolAnswerer is the Answerer over the answer worker pool.
type PoolAnswerer struct{ Pool Streamer }

var _ Answerer = PoolAnswerer{}

func (a PoolAnswerer) Stream(ctx context.Context, frame *AnswerFrame, onEvent func(*Event) error) (*Terminal, error) {
	body, err := frame.Encode()
	if err != nil {
		return nil, err
	}
	terminal, err := a.Pool.Stream(ctx, body, func(raw []byte) error {
		event, err := DecodeEvent(raw)
		if err != nil {
			// A malformed event ends the worker as any protocol violation does.
			return fmt.Errorf("%w: %v", worker.ErrProtocol, err)
		}
		return onEvent(event)
	})
	if err != nil {
		return nil, err
	}
	return DecodeTerminal(terminal)
}
