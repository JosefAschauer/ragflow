package forkanswer

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"reflect"
	"sort"
	"strings"
	"testing"
	"time"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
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
	want := []string{"chat_id", "conversation", "dialog_columns", "kbs", "message_id", "request", "request_id", "session_id",
		"tenant_defaults", "tenant_ids", "token", "type"}
	if got := sortedKeys(t, body); !reflect.DeepEqual(got, want) {
		t.Errorf("answer keys %v\nwant %v", got, want)
	}
	for _, part := range []string{`"request":{"question":"<b>","n":9007199254740993,"f":1.50}`,
		`"content":"<think> & 9007199254740993"`, `"conversation":{"id":"s","dialog_id":"c","name":"n","user_id":"u",`,
		`"dialog_columns":{"prompt_config":null,"llm_setting":null,"meta_data_filter":null,"kb_ids":null}`} {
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

func (f *fakeStreamer) Stream(_ context.Context, request []byte, onFrame func([]byte) error) ([]byte, error) {
	f.sent = request
	for _, e := range f.events {
		if err := onFrame([]byte(e)); err != nil {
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
		func(e *Event) error { got = append(got, string(e.Data)); return nil }, noActivity)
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
		func(*Event) error { return nil }, noActivity); !errors.Is(err, worker.ErrProtocol) {
		t.Errorf("malformed event: %v, want ErrProtocol", err)
	}
}

func noActivity(*Activity) error { return nil }

const (
	boundFrame    = `{"type":"bound","request_id":"a-1","seq":1,"idle_timeout":615.5,"keepalive_interval":15}`
	aliveFrame    = `{"type":"alive","request_id":"a-1","seq":3}`
	eventFrame    = `{"type":"event","request_id":"a-1","seq":2,"data":{}}`
	drainingFinal = `{"type":"draining","request_id":"a-1","seq":4,"kind":"final","data":null,"persist":null,"rerank_fallback":[{"kind":"multimodal","error":"x"}]}`
	finalFrame    = `{"type":"final","request_id":"a-1","seq":5,"data":null,"persist":null,"rerank_fallback":[],"retire":false}`
)

// inv-199a: the liveness frames reach onActivity decoded, in the protocol's
// order; events still reach onEvent.
func TestPoolAnswererLivenessFrames(t *testing.T) {
	pool := &fakeStreamer{events: []string{boundFrame, eventFrame, aliveFrame, drainingFinal}, terminal: finalFrame}
	var got []string
	var activities []*Activity
	terminal, err := PoolAnswerer{Pool: pool}.Stream(context.Background(), &AnswerFrame{Type: "answer", RequestID: "a-1"},
		func(*Event) error { got = append(got, "event"); return nil },
		func(a *Activity) error { got = append(got, a.Type); activities = append(activities, a); return nil })
	if err != nil || terminal.Type != "final" {
		t.Fatalf("terminal %+v, %v", terminal, err)
	}
	if want := []string{"bound", "event", "alive", "draining"}; !reflect.DeepEqual(got, want) {
		t.Fatalf("frames %v, want %v", got, want)
	}
	if b := activities[0]; b.IdleTimeout != 615500*time.Millisecond || b.Keepalive != 15*time.Second {
		t.Errorf("bound %+v", b)
	}
	d := activities[2].Draining
	if d == nil || d.Type != "final" || !d.Retire || len(d.RerankFallback) != 1 || d.Seq != 4 {
		t.Errorf("draining terminal %+v", d)
	}
}

// L8: a liveness frame outside the contract or out of order ends the worker
// as a protocol violation.
func TestPoolAnswererLivenessProtocol(t *testing.T) {
	cells := map[string][]string{
		"bound extra key":       {`{"type":"bound","request_id":"a-1","seq":1,"idle_timeout":1,"keepalive_interval":15,"x":1}`},
		"bound negative":        {`{"type":"bound","request_id":"a-1","seq":1,"idle_timeout":-1,"keepalive_interval":15}`},
		"bound huge":            {`{"type":"bound","request_id":"a-1","seq":1,"idle_timeout":1e10,"keepalive_interval":15}`},
		"bound string":          {`{"type":"bound","request_id":"a-1","seq":1,"idle_timeout":"1","keepalive_interval":15}`},
		"bound null":            {`{"type":"bound","request_id":"a-1","seq":1,"idle_timeout":null,"keepalive_interval":15}`},
		"keepalive zero":        {`{"type":"bound","request_id":"a-1","seq":1,"idle_timeout":1,"keepalive_interval":0}`},
		"second bound":          {boundFrame, boundFrame},
		"alive before bound":    {aliveFrame},
		"alive extra key":       {boundFrame, `{"type":"alive","request_id":"a-1","seq":2,"x":1}`},
		"alive after draining":  {boundFrame, drainingFinal, aliveFrame},
		"event after draining":  {drainingFinal, eventFrame},
		"second draining":       {drainingFinal, drainingFinal},
		"draining with retire":  {`{"type":"draining","request_id":"a-1","seq":1,"kind":"final","data":null,"persist":null,"rerank_fallback":[],"retire":true}`},
		"draining refused kind": {`{"type":"draining","request_id":"a-1","seq":1,"kind":"refused"}`},
		"draining no fallback":  {`{"type":"draining","request_id":"a-1","seq":1,"kind":"final","data":null,"persist":null}`},
		"draining extra key":    {`{"type":"draining","request_id":"a-1","seq":1,"kind":"boundary","code":"x","data":null}`},
		"unknown frame":         {`{"type":"progress","request_id":"a-1","seq":1}`},
	}
	for name, frames := range cells {
		pool := &fakeStreamer{events: frames, terminal: finalFrame}
		_, err := PoolAnswerer{Pool: pool}.Stream(context.Background(), &AnswerFrame{Type: "answer", RequestID: "a-1"},
			func(*Event) error { return nil }, noActivity)
		if !errors.Is(err, worker.ErrProtocol) {
			t.Errorf("%s: %v, want ErrProtocol", name, err)
		}
	}
}

// Each draining kind decodes as the terminal of that kind (r3 F3): the
// values Go answers from on a drain timeout.
func TestDecodeDrainingKinds(t *testing.T) {
	cells := map[string]string{
		"final":    `{"type":"draining","request_id":"a","seq":2,"kind":"final","data":{"answer":"<think>a&b</think> "},"persist":null,"rerank_fallback":[]}`,
		"error":    `{"type":"draining","request_id":"a","seq":1,"kind":"error","phase":"setup","data":{"code":102},"http_status":200,"persist":null,"rerank_fallback":[]}`,
		"boundary": `{"type":"draining","request_id":"a","seq":1,"kind":"boundary","code":"output_limit"}`,
	}
	for kind, frame := range cells {
		a, err := DecodeDraining([]byte(frame))
		if err != nil {
			t.Fatalf("%s: %v", kind, err)
		}
		if a.Draining.Type != kind || !a.Draining.Retire || a.Draining.RequestID != "a" {
			t.Errorf("%s: %+v", kind, a.Draining)
		}
		// The data bytes Go relays are the worker's (no HTML escaping).
		if kind == "final" && string(a.Draining.Data) != "{\"answer\":\"<think>a&b</think>\u2028\"}" {
			t.Errorf("draining data %s", a.Draining.Data)
		}
	}
}

// TestTenantDefaultsGolden pins the tenant_defaults frame value against the
// golden the sidecar's test reads too (vision_sidecar/testdata/
// answer_tenant_defaults.json, test_canonical_answer.TenantDefaultsTests):
// the owner row's fourteen fork columns, a nil pointer as null.
func TestTenantDefaultsGolden(t *testing.T) {
	raw, err := os.ReadFile("../../vision_sidecar/testdata/answer_tenant_defaults.json")
	if err != nil {
		t.Fatal(err)
	}
	var golden struct {
		Owner          map[string]*string `json:"owner"`
		TenantDefaults json.RawMessage    `json:"tenant_defaults"`
	}
	if err := json.Unmarshal(raw, &golden); err != nil {
		t.Fatal(err)
	}
	text := func(key string) string {
		if golden.Owner[key] == nil {
			return ""
		}
		return *golden.Owner[key]
	}
	owner := &entity.UserTenant{LLMID: text("llm_id"), TenantLLMID: golden.Owner["tenant_llm_id"],
		EmbdID: text("embd_id"), TenantEmbdID: golden.Owner["tenant_embd_id"],
		ASRID: text("asr_id"), TenantASRID: golden.Owner["tenant_asr_id"],
		Img2TxtID: text("img2txt_id"), TenantImg2TxtID: golden.Owner["tenant_img2txt_id"],
		RerankID: text("rerank_id"), TenantRerankID: golden.Owner["tenant_rerank_id"],
		TTSID: golden.Owner["tts_id"], TenantTTSID: golden.Owner["tenant_tts_id"],
		OCRID: golden.Owner["ocr_id"], TenantOCRID: golden.Owner["tenant_ocr_id"]}
	got, err := json.Marshal(TenantDefaultsOf("tenant-1", owner))
	if err != nil {
		t.Fatal(err)
	}
	var want, have any
	if err := json.Unmarshal(golden.TenantDefaults, &want); err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(got, &have); err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(have, want) {
		t.Fatalf("tenant_defaults\n got %s\nwant %s", got, golden.TenantDefaults)
	}
	if len(golden.Owner) != 14 {
		t.Fatalf("golden owner has %d columns, want the fork's 14", len(golden.Owner))
	}
}

// TestDialogColumnsGolden (RC-250 P9) pins the dialog_columns frame value
// against the golden the sidecar's tests read too (vision_sidecar/testdata/
// answer_dialog_columns.json, test_canonical_answer.DialogColumnsTests): the
// column texts as the dialog read returns them (a float, an integer above
// 2^53, a JSON-encoded string, NULL, "", a duplicate kb id) reach the encoded
// frame byte for byte, NULL as null.
func TestDialogColumnsGolden(t *testing.T) {
	raw, err := os.ReadFile("../../vision_sidecar/testdata/answer_dialog_columns.json")
	if err != nil {
		t.Fatal(err)
	}
	var golden struct {
		Cases []struct {
			Name          string             `json:"name"`
			DialogColumns map[string]*string `json:"dialog_columns"`
		} `json:"cases"`
	}
	if err := json.Unmarshal(raw, &golden); err != nil {
		t.Fatal(err)
	}
	if len(golden.Cases) != 2 {
		t.Fatalf("golden has %d cases, want 2", len(golden.Cases))
	}
	for _, c := range golden.Cases {
		t.Run(c.Name, func(t *testing.T) {
			texts := dao.DialogColumnTexts{PromptConfig: c.DialogColumns["prompt_config"], LLMSetting: c.DialogColumns["llm_setting"],
				MetaDataFilter: c.DialogColumns["meta_data_filter"], KBIDs: c.DialogColumns["kb_ids"]}
			body, err := (&AnswerFrame{DialogColumns: DialogColumnsOf(texts)}).Encode()
			if err != nil {
				t.Fatal(err)
			}
			var frame struct {
				DialogColumns map[string]*string `json:"dialog_columns"`
			}
			if err := json.Unmarshal(body, &frame); err != nil {
				t.Fatal(err)
			}
			if len(frame.DialogColumns) != 4 || len(c.DialogColumns) != 4 {
				t.Fatalf("frame %s; golden %v: want the four columns", body, c.DialogColumns)
			}
			for name, want := range c.DialogColumns {
				got, ok := frame.DialogColumns[name]
				if !ok || (got == nil) != (want == nil) || (got != nil && *got != *want) {
					t.Errorf("%s: frame %s, want %v", name, body, want)
				}
			}
		})
	}
}
