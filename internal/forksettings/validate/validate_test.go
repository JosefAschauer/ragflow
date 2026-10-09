package validate

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"ragflow/internal/forkquery/worker"
)

// The test binary doubles as a fake validator speaking fork-validate.v1 when
// FAKE_VALIDATE_WORKER is set; the body's "fake" key selects the answer.
func TestMain(m *testing.M) {
	if os.Getenv("FAKE_VALIDATE_WORKER") == "worker" {
		os.Exit(fakeWorker())
	}
	os.Exit(m.Run())
}

func readFrame(r io.Reader) ([]byte, error) {
	var header [4]byte
	if _, err := io.ReadFull(r, header[:]); err != nil {
		return nil, err
	}
	body := make([]byte, binary.BigEndian.Uint32(header[:]))
	_, err := io.ReadFull(r, body)
	return body, err
}

func writeFrame(w io.Writer, body []byte) {
	frame := make([]byte, 4+len(body))
	binary.BigEndian.PutUint32(frame, uint32(len(body)))
	copy(frame[4:], body)
	_, _ = w.Write(frame)
}

func fakeWorker() int {
	start, err := readFrame(os.Stdin)
	if err != nil || string(start) != `{"type":"start"}` {
		return 2
	}
	writeFrame(os.Stdout, []byte(`{"type":"ready","protocol":"fork-validate.v1","import_seconds":0.1,"rss_bytes":1}`))
	fmt.Fprintln(os.Stderr, "canonical-validate: ready import_seconds=0.10 rss_mib=1 max_rss_mib=1")
	for {
		body, err := readFrame(os.Stdin)
		if err != nil {
			return 0
		}
		var req struct {
			RequestID string `json:"request_id"`
			Kind      string `json:"kind"`
			Body      string `json:"body"`
		}
		_ = json.Unmarshal(body, &req)
		raw, _ := base64.StdEncoding.DecodeString(req.Body)
		var fake struct {
			Fake string `json:"fake"`
		}
		_ = json.Unmarshal(raw, &fake)
		head := `{"type":"result","request_id":"` + req.RequestID + `","kind":"` + req.Kind + `",`
		var answer string
		switch fake.Fake {
		case "message":
			answer = head + `"ok":false,"stage":"request","message":"Field: <name> - Message: <x> - Value: <y>"}`
		case "model message":
			answer = head + `"ok":false,"stage":"model","message":"m"}`
		case "refusal":
			answer = head + `"ok":false,"stage":"ext","refused_key":"tenant_id","reason":"unknown_field"}`
		case "error":
			answer = head + `"ok":false,"error":{"type":"builtins.UnicodeDecodeError","repr":"r","str":"s","code":null}}`
		case "boundary":
			answer = `{"type":"result","request_id":"` + req.RequestID + `","kind":null,"ok":false,"boundary":"output_nonfinite"}`
		case "encoding":
			answer = head + `"ok":false,"boundary":"output_encoding"}`
		case "document":
			answer = head + `"ok":true,"body":{"enabled":1,"progress":1.0},"model":{"name":null,"chunk_method":"naive",` +
				`"pipeline_id":null,"enabled":1,"chunk_count":100000000000000000000000,"token_count":null,"progress":1.0,` +
				`"meta_fields":{},"parser_config_reset_keys":null,"parser_config":{"ext":{"a":1}}}}`
		case "wrong kind":
			answer = strings.Replace(head, `"kind":"`+req.Kind+`"`, `"kind":"document_update"`, 1) +
				`"ok":false,"stage":"model","message":"m"}`
		case "ok without ext":
			answer = head + `"ok":true,"dump":{}}`
		case "stage for another kind":
			answer = head + `"ok":false,"stage":"model","message":"m"}`
		case "extra key":
			answer = head + `"ok":true,"dump":{},"ext":{},"extra":1}`
		case "ok boundary":
			answer = head + `"ok":true,"boundary":"x"}`
		default: // echo the request frame as the dump
			answer = head + `"ok":true,"dump":` + string(body) + `,"ext":{}}`
		}
		writeFrame(os.Stdout, []byte(answer))
	}
}

func testPool(t *testing.T) *worker.Pool {
	t.Helper()
	self, err := filepath.Abs(os.Args[0])
	if err != nil {
		t.Fatal(err)
	}
	pool, err := NewPool(worker.Config{Executable: self, Env: []string{"FAKE_VALIDATE_WORKER=worker"}, Dir: t.TempDir(),
		Workers: 1, StartupBudget: 10 * time.Second, MaxRSSBytes: 1 << 40, RSSInterval: 20 * time.Millisecond,
		StopGrace: time.Second, RestartBackoff: 20 * time.Millisecond, MaxRestartBackoff: 100 * time.Millisecond})
	if err != nil {
		t.Fatal(err)
	}
	pool.Start()
	t.Cleanup(pool.Stop)
	return pool
}

func validate(t *testing.T, c *Client, req Request) (*Answer, error) {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	return c.Validate(ctx, req)
}

func ptr(s string) *string { return &s }

// The request frame carries the raw body bytes untouched (8.0 stays 8.0, invalid
// UTF-8 survives), the header as sent (null when absent) and the path id on an
// update only.
func TestRequestFrame(t *testing.T) {
	c := New(testPool(t))
	for _, tc := range []struct {
		req  Request
		path string
		ct   string
	}{
		{Request{Kind: DatasetCreate, ContentType: ptr("application/json"), Body: []byte(`{"name":"x","n":8.0}`)}, `{}`, `"application/json"`},
		{Request{Kind: DatasetUpdate, Body: []byte("\xff{"), DatasetID: "abc"}, `{"dataset_id":"abc"}`, `null`},
		{Request{Kind: DatasetUpdate, ContentType: ptr(""), Body: nil}, `{"dataset_id":""}`, `""`},
		// The header crosses as the Latin-1 decoding of its raw bytes (quart/asgi.py), one rune per byte.
		{Request{Kind: DatasetCreate, ContentType: ptr("text/pl\xe9")}, `{}`, `"text/plé"`},
		{Request{Kind: DatasetCreate, ContentType: ptr("text/pl\xc3\xa9")}, `{}`, `"text/plÃ©"`},
		// The bound is on the raw bytes: 1024 of them cross as 1024 runes (2048 UTF-8 bytes).
		{Request{Kind: DatasetCreate, ContentType: ptr(strings.Repeat("\xff", MaxContentType))}, `{}`,
			`"` + strings.Repeat("ÿ", MaxContentType) + `"`},
		{Request{Kind: DatasetCreate, ContentType: ptr("a\x00<\x7f\x80\xff")}, `{}`, `"a\u0000\u003c` + "\x7f\u0080ÿ" + `"`},
	} {
		a, err := validate(t, c, tc.req)
		if err != nil {
			t.Fatal(err)
		}
		var frame map[string]json.RawMessage
		if err := json.Unmarshal(a.Dump, &frame); err != nil {
			t.Fatal(err)
		}
		var body string
		_ = json.Unmarshal(frame["body"], &body)
		raw, _ := base64.StdEncoding.DecodeString(body)
		if !bytes.Equal(raw, tc.req.Body) || string(frame["path"]) != tc.path || string(frame["content_type"]) != tc.ct ||
			string(frame["type"]) != `"validate"` || string(frame["kind"]) != `"`+string(tc.req.Kind)+`"` {
			t.Errorf("frame %s for %+v", a.Dump, tc.req)
		}
		if len(frame) != 6 {
			t.Errorf("frame keys %d", len(frame))
		}
		if !a.OK || a.Kind != tc.req.Kind || string(a.Ext) != `{}` {
			t.Errorf("answer %+v", a)
		}
	}
	first, _ := validate(t, c, Request{Kind: DatasetCreate})
	second, _ := validate(t, c, Request{Kind: DatasetCreate})
	if bytes.Equal(first.Dump, second.Dump) {
		t.Errorf("request ids repeat")
	}
}

// Requests this client does not send are refused before the pool.
func TestRequestRefusedLocally(t *testing.T) {
	c := New(callFunc(func([]byte) ([]byte, error) { t.Fatal("pool called"); return nil, nil }))
	for _, req := range []Request{
		{Kind: "dataset_delete"},
		{Kind: DatasetCreate, DatasetID: "x"},
		{Kind: DocumentUpdate, DatasetID: "x"},
		{Kind: DatasetCreate, Body: make([]byte, MaxBody+1)},
		{Kind: DatasetCreate, ContentType: ptr(strings.Repeat("a", MaxContentType+1))},
		{Kind: DatasetUpdate, DatasetID: strings.Repeat("a", MaxDatasetID+1)},
	} {
		if _, err := validate(t, c, req); !errors.Is(err, ErrRequest) {
			t.Errorf("%+v: %v", req.Kind, err)
		}
	}
}

// A body of exactly MaxBody with the content type and dataset id at their
// bounds, each byte escaped to six by JSON, fits a request frame and reaches the
// worker; one byte more is ErrRequest. The number is the worker's MAX_BODY
// (test_canonical_validate.FrameTests.test_bounds_equal_the_go_client).
func TestBodyBoundFitsTheFrame(t *testing.T) {
	if MaxBody != 12570624 || MaxBody%3 != 0 || MaxContentType != 1024 || MaxDatasetID != 512 {
		t.Fatalf("bounds %d %d %d", MaxBody, MaxContentType, MaxDatasetID)
	}
	var sent int
	pool := testPool(t)
	c := New(callFunc(func(frame []byte) ([]byte, error) {
		sent = len(frame)
		return pool.Call(context.Background(), frame)
	}))
	req := Request{Kind: DatasetUpdate, ContentType: ptr(strings.Repeat("<", MaxContentType)), Body: make([]byte, MaxBody),
		DatasetID: strings.Repeat("\x00", MaxDatasetID)}
	a, err := validate(t, c, req)
	if err != nil || !a.OK || sent > worker.MaxRequestFrame {
		t.Fatalf("body at MaxBody: frame %d bytes, %v", sent, err)
	}
	req.Body = make([]byte, MaxBody+1)
	if _, err := validate(t, c, req); !errors.Is(err, ErrRequest) {
		t.Errorf("body at MaxBody+1: %v", err)
	}
}

type callFunc func([]byte) ([]byte, error)

func (f callFunc) Call(_ context.Context, request []byte) ([]byte, error) { return f(request) }

func body(fake string) []byte { return []byte(`{"fake":"` + fake + `"}`) }

// Each fork outcome is an Answer; a boundary refusal is an error by name.
func TestOutcomes(t *testing.T) {
	c := New(testPool(t))
	a, err := validate(t, c, Request{Kind: DatasetCreate, Body: body("message")})
	if err != nil || a.OK || a.Stage != StageRequest || a.Message != "Field: <name> - Message: <x> - Value: <y>" {
		t.Errorf("message: %+v %v", a, err)
	}
	a, err = validate(t, c, Request{Kind: DatasetCreate, Body: body("refusal")})
	if err != nil || a.OK || a.Stage != StageExt || a.RefusedKey != "tenant_id" || a.Reason != "unknown_field" {
		t.Errorf("refusal: %+v %v", a, err)
	}
	a, err = validate(t, c, Request{Kind: DocumentUpdate, Body: body("error")})
	if err != nil || a.OK || a.Error == nil || a.Error.Type != "builtins.UnicodeDecodeError" || string(a.Error.Code) != "null" {
		t.Errorf("error: %+v %v", a, err)
	}
	_, err = validate(t, c, Request{Kind: DatasetCreate, Body: body("boundary")})
	var boundary *BoundaryError
	if !errors.As(err, &boundary) || boundary.Code != "output_nonfinite" {
		t.Errorf("boundary: %v", err)
	}
	_, err = validate(t, c, Request{Kind: DocumentUpdate, Body: body("encoding")})
	if !errors.As(err, &boundary) || boundary.Code != "output_encoding" {
		t.Errorf("encoding boundary: %v", err)
	}
	a, err = validate(t, c, Request{Kind: DocumentUpdate, Body: body("document")})
	if err != nil || !a.OK || string(a.DocumentBody) != `{"enabled":1,"progress":1.0}` || a.Model == nil {
		t.Fatalf("document: %+v %v", a, err)
	}
	m := a.Model
	if *m.ChunkMethod != "naive" || m.Name != nil || m.ChunkCount.String() != "100000000000000000000000" ||
		m.Progress.String() != "1.0" || string(m.ParserConfig.Ext) != `{"a":1}` || m.TokenCount != nil {
		t.Errorf("model %+v", m)
	}
	a, err = validate(t, c, Request{Kind: DocumentUpdate, Body: body("model message")})
	if err != nil || a.Stage != StageModel {
		t.Errorf("model message: %+v %v", a, err)
	}
}

// A result frame of the wrong shape ends the worker (CheckAnswer); an answer
// for another kind is a protocol error.
func TestMalformedAnswers(t *testing.T) {
	pool := testPool(t)
	c := New(pool)
	for _, tc := range []struct {
		fake string
		kind Kind
	}{
		{"ok without ext", DatasetCreate},
		{"stage for another kind", DatasetUpdate},
		{"extra key", DatasetCreate},
		{"ok boundary", DatasetCreate},
		{"wrong kind", DatasetCreate},
	} {
		if _, err := validate(t, c, Request{Kind: tc.kind, Body: body(tc.fake)}); !errors.Is(err, worker.ErrProtocol) {
			t.Errorf("%s: %v, want ErrProtocol", tc.fake, err)
		}
	}
	if _, err := validate(t, c, Request{Kind: DatasetCreate}); err != nil {
		t.Errorf("after malformed answers: %v", err)
	}
}

func TestCheckAnswer(t *testing.T) {
	head := `{"type":"result","request_id":"v-1",`
	for _, tc := range []struct {
		frame string
		ok    bool
	}{
		{head + `"kind":"dataset_update","ok":true,"dump":{},"ext":{}}`, true},
		{head + `"kind":"dataset_update","ok":true,"dump":[],"ext":{}}`, false},
		{head + `"kind":"dataset_update","ok":true,"dump":{},"ext":null}`, false},
		{head + `"kind":"dataset_update","ok":false,"stage":"request","message":"m"}`, true},
		{head + `"kind":"dataset_update","ok":false,"stage":"request","message":""}`, false},
		{head + `"kind":"dataset_update","ok":false,"stage":"name","message":"m"}`, false},
		{head + `"kind":"document_update","ok":false,"stage":"ext","message":"m"}`, false},
		{head + `"kind":"document_update","ok":false,"stage":"ext","refused_key":"k","reason":"unknown_field"}`, false},
		{head + `"kind":"dataset_create","ok":false,"stage":"ext","refused_key":"k","reason":"other"}`, false},
		{head + `"kind":"dataset_create","ok":false,"stage":"ext","refused_key":"k","reason":"reserved_field"}`, true},
		{head + `"kind":"dataset_create","ok":false,"error":{"type":"t","repr":"r","str":"s","code":401}}`, true},
		{head + `"kind":"dataset_create","ok":false,"error":{"type":"t","repr":"r","str":"s"}}`, false},
		{head + `"kind":null,"ok":false,"boundary":"kind"}`, true},
		{head + `"kind":null,"ok":false,"boundary":"Kind!"}`, false},
		{head + `"kind":null,"ok":true,"boundary":"kind"}`, false},
		{head + `"kind":null,"ok":false,"stage":"request","message":"m"}`, false},
		{head + `"kind":"dataset_delete","ok":false,"boundary":"kind"}`, false},
		{head + `"ok":false,"boundary":"kind"}`, false},
		{head + `"kind":"document_update","ok":true,"body":{},"model":{"name":null}}`, false},
		// Value types (Go's decoder alone admits null for a string or bool and a quoted json.Number).
		{head + `"kind":"dataset_update","ok":null,"stage":"request","message":"m"}`, false},
		{head + `"kind":"dataset_update","ok":0,"stage":"request","message":"m"}`, false},
		{head + `"kind":"dataset_update","ok":false,"stage":null,"message":"m"}`, false},
		{head + `"kind":"dataset_create","ok":false,"stage":"ext","refused_key":null,"reason":"unknown_field"}`, false},
		{head + `"kind":"dataset_create","ok":false,"stage":"ext","refused_key":1,"reason":"unknown_field"}`, false},
		{head + `"kind":"dataset_create","ok":false,"error":{"type":null,"repr":null,"str":null,"code":null}}`, false},
		{head + `"kind":"dataset_create","ok":false,"error":{"type":"t","repr":"r","str":null,"code":null}}`, false},
		{head + `"kind":"dataset_create","ok":false,"error":{"type":"t","repr":"r","str":"s","code":"401"}}`, true},
		{head + `"kind":"dataset_create","ok":false,"error":{"type":"t","repr":"r","str":"s","code":true}}`, true},
		{head + `"kind":"dataset_create","ok":false,"error":{"type":"t","repr":"r","str":"s","code":null}}`, true},
		{head + `"kind":"dataset_create","ok":false,"error":{"type":"t","repr":"r","str":"s","code":{}}}`, false},
		{head + `"kind":"dataset_create","ok":false,"error":{"type":"t","repr":"r","str":"s","code":[401]}}`, false},
		{head + `"kind":null,"ok":false,"boundary":null}`, false},
		{docModel(`"meta_fields":[]`), false},
		{docModel(`"meta_fields":"x"`), false},
		{docModel(`"meta_fields":{"k":["a",1]}`), true},
		{docModel(`"enabled":"1"`), false},
		{docModel(`"chunk_count":"5"`), false},
		{docModel(`"progress":true`), false},
		{docModel(`"token_count":-1.5e3`), true},
		{docModel(`"name":1`), false},
		{docModel(`"pipeline_id":"p"`), true},
		{docModel(`"parser_config_reset_keys":[null]`), false},
		{docModel(`"parser_config_reset_keys":{}`), false},
		{docModel(`"parser_config":[]`), false},
		{head + `"kind":"document_update","ok":true,"body":{},"model":{"name":null,"chunk_method":null,"pipeline_id":null,` +
			`"enabled":null,"chunk_count":null,"token_count":null,"progress":null,"meta_fields":null,` +
			`"parser_config_reset_keys":null,"parser_config":{"ext":[]}}}`, false},
		{head + `"kind":"document_update","ok":true,"body":{},"model":{"name":null,"chunk_method":null,"pipeline_id":null,` +
			`"enabled":null,"chunk_count":null,"token_count":null,"progress":null,"meta_fields":null,` +
			`"parser_config_reset_keys":["a"],"parser_config":{"ext":{}}}}`, true},
	} {
		if err := CheckAnswer([]byte(tc.frame)); (err == nil) != tc.ok {
			t.Errorf("%s: %v", tc.frame, err)
		}
	}
}

// docModel is a document success frame whose model has every attribute null
// except the one given.
func docModel(field string) string {
	model := map[string]string{}
	for _, key := range modelKeys {
		model[key] = "null"
	}
	name, value, _ := strings.Cut(field, ":")
	model[strings.Trim(name, `"`)] = value
	parts := make([]string, 0, len(modelKeys))
	for _, key := range modelKeys {
		parts = append(parts, `"`+key+`":`+model[key])
	}
	return `{"type":"result","request_id":"v-1","kind":"document_update","ok":true,"body":{},"model":{` +
		strings.Join(parts, ",") + `}}`
}

func TestContract(t *testing.T) {
	frame, err := Contract{}.Frame()
	if err != nil || string(frame) != `{"type":"start"}` || (Contract{}).Protocol() != "fork-validate.v1" ||
		(Contract{}).Name() != "canonical-validate" {
		t.Errorf("contract %s %v", frame, err)
	}
}
