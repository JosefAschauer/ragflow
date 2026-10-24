package forkanswer

import (
	"context"
	"encoding/json"
	"errors"
	"reflect"
	"sort"
	"strings"
	"testing"

	"ragflow/internal/forkquery/route"
	"ragflow/internal/forkquery/worker"
)

func sortedKeys(t *testing.T, raw []byte) []string {
	t.Helper()
	var m map[string]json.RawMessage
	if err := json.Unmarshal(raw, &m); err != nil {
		t.Fatalf("%s: %v", raw, err)
	}
	keys := make([]string, 0, len(m))
	for k := range m {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	return keys
}

// A-C2: the start frame is exactly START_FIELDS (canonical_answer.py), its
// database exactly DATABASE_FIELDS: no password travels.
func TestStartFrame(t *testing.T) {
	start := Start{GatewayURL: "http://127.0.0.1:9384",
		Allow:    []worker.Endpoint{{Host: "127.0.0.1", Port: 9384}, {Host: "model-egress", Port: 18080}},
		Qdrant:   worker.QdrantSettings{SparseModel: "token", SparseVocabSize: 1 << 32, TextIndexTokenizer: "multilingual"},
		Database: Database{Host: "mysql-go", Port: 3306, Name: "ragflow_go", User: "golab_answer", MaxConnections: 4}}
	frame, err := start.Frame()
	if err != nil {
		t.Fatal(err)
	}
	want := `{"allow":[["127.0.0.1",9384],["model-egress",18080]],` +
		`"database":{"host":"mysql-go","port":3306,"name":"ragflow_go","user":"golab_answer","max_connections":4},` +
		`"gateway_url":"http://127.0.0.1:9384",` +
		`"settings":{"qdrant":{"sparse_model":"token","sparse_vocab_size":4294967296,"text_index_tokenizer":"multilingual"}},"type":"start"}`
	if string(frame) != want {
		t.Errorf("start frame %s\nwant %s", frame, want)
	}
	if start.Protocol() != "fork-answer.v1" || start.Name() != "canonical-answer" {
		t.Errorf("contract %s %s", start.Protocol(), start.Name())
	}
}

// The answer frame is exactly ANSWER_FIELDS, without documents; the client's
// body and the stored conversation keep their bytes' values (numbers exact,
// no HTML escaping).
func TestAnswerFrameEncode(t *testing.T) {
	frame := &AnswerFrame{Type: "answer", RequestID: "a-1", Token: "tok", ChatID: "c", SessionID: "s", MessageID: "m",
		TenantIDs: []string{"t1"}, KBs: []route.FrameKB{{ID: "kb", ParserConfig: json.RawMessage(`{"x":1}`)}},
		Conversation: Conversation{ID: "s", DialogID: "c", Name: "n", UserID: "u",
			Message: json.RawMessage(`[{"role":"user","content":"<think> & 9007199254740993"}]`), Reference: json.RawMessage(`[]`)},
		Request: json.RawMessage(`{"question":"<b>","n":9007199254740993,"f":1.50}`)}
	body, err := frame.Encode()
	if err != nil {
		t.Fatal(err)
	}
	want := []string{"chat_id", "conversation", "kbs", "message_id", "request", "request_id", "session_id", "tenant_ids", "token", "type"}
	if got := sortedKeys(t, body); !reflect.DeepEqual(got, want) {
		t.Errorf("answer keys %v\nwant %v", got, want)
	}
	for _, part := range []string{`"request":{"question":"<b>","n":9007199254740993,"f":1.50}`,
		`"content":"<think> & 9007199254740993"`, `"conversation":{"id":"s","dialog_id":"c","name":"n","user_id":"u",`} {
		if !strings.Contains(string(body), part) {
			t.Errorf("answer frame %s\nlacks %s", body, part)
		}
	}
}

// The terminal frames of ANSWER.md decode; every other shape is malformed.
func TestDecodeTerminal(t *testing.T) {
	good := map[string]string{
		"final":           `{"type":"final","request_id":"a","seq":4,"data":null,"persist":{"message":{"id":"m"},"reference":{}},"rerank_fallback":[],"retire":false}`,
		"final fallback":  `{"type":"final","request_id":"a","seq":1,"data":{"x":1},"persist":null,"rerank_fallback":[{"kind":"cross_encoder","error":"e"}],"retire":true}`,
		"error":           `{"type":"error","request_id":"a","seq":2,"phase":"generate","data":{"code":500},"http_status":null,"persist":null,"rerank_fallback":[],"retire":true}`,
		"error setup":     `{"type":"error","request_id":"a","seq":1,"phase":"setup","data":{"code":401},"http_status":401,"persist":null,"rerank_fallback":[],"retire":false}`,
		"refused":         `{"type":"refused","request_id":"a","seq":3,"retire":true}`,
		"boundary":        `{"type":"boundary","request_id":"a","seq":1,"code":"kb_scope","retire":false}`,
		"boundary detail": `{"type":"boundary","request_id":"a","seq":1,"code":"schema_divergent","detail":"knowledgebase.x","retire":true}`,
	}
	for name, frame := range good {
		got, err := DecodeTerminal([]byte(frame))
		if err != nil {
			t.Errorf("%s: %v", name, err)
			continue
		}
		if !strings.HasPrefix(name, got.Type) {
			t.Errorf("%s: type %q", name, got.Type)
		}
	}
	final, _ := DecodeTerminal([]byte(good["final"]))
	if final.Persist == nil || string(final.Persist.Message) != `{"id":"m"}` || final.Seq != 4 {
		t.Errorf("final %+v", final)
	}
	if e, _ := DecodeTerminal([]byte(good["error setup"])); e.HTTPStatus == nil || *e.HTTPStatus != 401 {
		t.Errorf("error %+v", e)
	}
	bad := map[string]string{
		"unknown key":          `{"type":"final","request_id":"a","seq":1,"data":null,"persist":null,"rerank_fallback":[],"retire":false,"extra":1}`,
		"missing retire":       `{"type":"final","request_id":"a","seq":1,"data":null,"persist":null,"rerank_fallback":[]}`,
		"missing persist":      `{"type":"final","request_id":"a","seq":1,"data":null,"rerank_fallback":[],"retire":false}`,
		"refused with data":    `{"type":"refused","request_id":"a","seq":1,"data":null,"retire":true}`,
		"error phase":          `{"type":"error","request_id":"a","seq":1,"phase":"other","data":null,"http_status":null,"persist":null,"rerank_fallback":[],"retire":false}`,
		"boundary no code":     `{"type":"boundary","request_id":"a","seq":1,"code":"","retire":false}`,
		"event":                `{"type":"event","request_id":"a","seq":1,"data":null}`,
		"persist key":          `{"type":"final","request_id":"a","seq":1,"data":null,"persist":{"message":{},"reference":{},"x":1},"rerank_fallback":[],"retire":false}`,
		"persist no reference": `{"type":"final","request_id":"a","seq":1,"data":null,"persist":{"message":{}},"rerank_fallback":[],"retire":false}`,
		"fallback kind":        `{"type":"final","request_id":"a","seq":1,"data":null,"persist":null,"rerank_fallback":[{"kind":"x","error":"e"}],"retire":false}`,
		"fallback null":        `{"type":"final","request_id":"a","seq":1,"data":null,"persist":null,"rerank_fallback":null,"retire":false}`,
		"trailing":             `{"type":"refused","request_id":"a","seq":1,"retire":true} {}`,
		"retire type":          `{"type":"refused","request_id":"a","seq":1,"retire":"yes"}`,
		"retire null":          `{"type":"final","request_id":"a","seq":1,"data":null,"persist":null,"rerank_fallback":[],"retire":null}`,
	}
	for name, frame := range bad {
		if _, err := DecodeTerminal([]byte(frame)); !errors.Is(err, ErrMalformedFrame) {
			t.Errorf("%s: %v, want ErrMalformedFrame", name, err)
		}
		if err := CheckTerminal([]byte(frame)); err == nil {
			t.Errorf("%s: CheckTerminal admitted it", name)
		}
	}
}

// fakeStreamer replays scripted frames.
type fakeStreamer struct {
	events   []string
	terminal string
	sent     []byte
}

func (f *fakeStreamer) Stream(_ context.Context, request []byte, onEvent func([]byte) error) ([]byte, error) {
	f.sent = request
	for _, e := range f.events {
		if err := onEvent([]byte(e)); err != nil {
			return nil, err
		}
	}
	return []byte(f.terminal), nil
}

// The Answerer hands each event's data bytes on unchanged and decodes the
// terminal frame; a malformed event is a protocol error.
func TestPoolAnswerer(t *testing.T) {
	pool := &fakeStreamer{events: []string{`{"type":"event","request_id":"a-1","seq":1,"data":{"answer":"<think>","n":9007199254740993, "f": 1.50}}`},
		terminal: `{"type":"final","request_id":"a-1","seq":2,"data":null,"persist":null,"rerank_fallback":[],"retire":false}`}
	var got []string
	terminal, err := PoolAnswerer{Pool: pool}.Stream(context.Background(), &AnswerFrame{Type: "answer", RequestID: "a-1"},
		func(e *Event) error { got = append(got, string(e.Data)); return nil })
	if err != nil {
		t.Fatal(err)
	}
	if want := []string{`{"answer":"<think>","n":9007199254740993, "f": 1.50}`}; !reflect.DeepEqual(got, want) {
		t.Errorf("event data %q, want %q", got, want)
	}
	if terminal.Type != "final" || !strings.Contains(string(pool.sent), `"request_id":"a-1"`) {
		t.Errorf("terminal %+v, sent %s", terminal, pool.sent)
	}
	pool.events = []string{`{"type":"event","request_id":"a-1","seq":1,"data":{},"extra":1}`}
	if _, err := (PoolAnswerer{Pool: pool}).Stream(context.Background(), &AnswerFrame{Type: "answer", RequestID: "a-1"},
		func(*Event) error { return nil }); !errors.Is(err, worker.ErrProtocol) {
		t.Errorf("malformed event: %v, want ErrProtocol", err)
	}
}
