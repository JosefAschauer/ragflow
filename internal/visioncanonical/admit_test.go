package visioncanonical

import (
	"context"
	"encoding/json"
	"errors"
	"strconv"
	"strings"
	"testing"
	"time"

	"ragflow/internal/forkquery/worker"
)

func admitRequest(ids ...string) AdmitRequest {
	req := AdmitRequest{RequestID: "a-1"}
	for _, id := range ids {
		req.Documents = append(req.Documents, AdmitDocument{Scope: AdmitScope{TenantID: "t1", KBID: "kb1", DocID: id},
			Doc: json.RawMessage(`{"id":"` + id + `"}`), KBParserConfig: json.RawMessage(`{}`), ChunkingConfig: json.RawMessage(`{}`)})
	}
	return req
}

const (
	admittedVerdict = `{"doc_id":"d1","invalid":null,"refused":[],"vision":false,"vision_settings":null,"toc":true}`
	// The labdata §7.1 case: a refusal beside the vision stage's settings (plan v2.1 A2).
	refusedVisionVerdict = `{"doc_id":"d2","invalid":null,"refused":["visual_graph"],"vision":true,"vision_settings":` +
		visionSettingsJSON + `,"toc":false}`
	invalidVerdict = `{"doc_id":"d3","invalid":"source_name","refused":[],"vision":false,"vision_settings":null,"toc":false}`
)

func admitAnswer(verdicts ...string) string {
	return `{"type":"result","request_id":"a-1","verdicts":[` + strings.Join(verdicts, ",") + `]}`
}

// TestCheckAdmitResult pins the admit result contract (plan v2 §4.5, v2.1 A2.2 and A5.4): one verdict per
// requested id in order, unique refusals, vision ⇔ settings with exactly the four keys (also beside a refusal),
// the not-judged shape of an invalid document, unknown fields refused.
func TestCheckAdmitResult(t *testing.T) {
	req := admitRequest("d1", "d2", "d3")
	got, err := CheckAdmitResult(req, []byte(admitAnswer(admittedVerdict, refusedVisionVerdict, invalidVerdict)))
	if err != nil || len(got.Verdicts) != 3 {
		t.Fatalf("good answer: %+v %v", got, err)
	}
	if v := got.Verdicts[0]; !v.Admitted() || !v.TOC || v.Vision || v.VisionSettings != nil {
		t.Errorf("admitted verdict = %+v", v)
	}
	if v := got.Verdicts[1]; v.Admitted() || !v.Vision || v.VisionSettings == nil || v.VisionSettings.Quantization != "int8" ||
		len(v.Refused) != 1 || v.Refused[0] != "visual_graph" {
		t.Errorf("refused vision verdict = %+v", v)
	}
	if v := got.Verdicts[2]; v.Admitted() || v.Invalid == nil || *v.Invalid != "source_name" {
		t.Errorf("invalid verdict = %+v", v)
	}
	// The longest parser label the worker can emit (64-byte parser id, 128 four-byte characters) is a label.
	long := `"parser:` + strings.Repeat("p", 64) + "/" + strings.Repeat("\U0001F600", 128) + `"`
	if _, err := CheckAdmitResult(admitRequest("d1"), []byte(admitAnswer(strings.Replace(admittedVerdict, `"refused":[]`,
		`"refused":[`+long+`]`, 1)))); err != nil {
		t.Errorf("longest label: %v", err)
	}
	if _, err := CheckAdmitResult(admitRequest("d1"), []byte(admitAnswer(strings.Replace(admittedVerdict, `"refused":[]`,
		`"refused":[`+strings.TrimSuffix(long, `"`)+`x"]`, 1)))); err == nil {
		t.Error("a label a byte longer than the longest was accepted")
	}

	settings := `"vision_settings":` + visionSettingsJSON
	for name, verdicts := range map[string][]string{
		"missing verdict":      {admittedVerdict, refusedVisionVerdict},
		"extra verdict":        {admittedVerdict, refusedVisionVerdict, invalidVerdict, invalidVerdict},
		"order":                {refusedVisionVerdict, admittedVerdict, invalidVerdict},
		"another id":           {admittedVerdict, refusedVisionVerdict, strings.Replace(invalidVerdict, `"d3"`, `"d9"`, 1)},
		"vision no settings":   {admittedVerdict, strings.Replace(refusedVisionVerdict, settings, `"vision_settings":null`, 1), invalidVerdict},
		"settings no vision":   {admittedVerdict, strings.Replace(refusedVisionVerdict, `"vision":true`, `"vision":false`, 1), invalidVerdict},
		"settings key missing": {admittedVerdict, strings.Replace(refusedVisionVerdict, settings, `"vision_settings":{}`, 1), invalidVerdict},
		"fifth settings key": {admittedVerdict, strings.Replace(refusedVisionVerdict, `"vision_quantization":"int8"`,
			`"vision_quantization":"int8","extra":"x"`, 1), invalidVerdict},
		"non-string setting": {admittedVerdict, strings.Replace(refusedVisionVerdict, `"vision_quantization":"int8"`,
			`"vision_quantization":8`, 1), invalidVerdict},
		"settings outside the vision scope": {admittedVerdict, strings.Replace(refusedVisionVerdict, `"vision_quantization":"int8"`,
			`"vision_quantization":"pq"`, 1), invalidVerdict},
		"settings key missing, sparse off": {admittedVerdict, strings.Replace(refusedVisionVerdict, settings,
			`"vision_settings":{"vision_quantization":"none","vision_sparse_mode":"off","vision_retrieval_id":"m@i@p"}`, 1), invalidVerdict},
		"settings value null, sparse off": {admittedVerdict, strings.Replace(refusedVisionVerdict, settings,
			`"vision_settings":{"vision_quantization":"none","vision_sparse_mode":"off","vision_sparse_model_id":null,"vision_retrieval_id":"m@i@p"}`, 1), invalidVerdict},
		"vision_settings missing": {admittedVerdict, strings.Replace(admittedVerdict, `,"vision_settings":null`, ``, 1), invalidVerdict},
		"unknown verdict key":     {admittedVerdict, refusedVisionVerdict, strings.Replace(invalidVerdict, `"toc":false`, `"toc":false,"x":1`, 1)},
		"duplicate refusal": {admittedVerdict, strings.Replace(refusedVisionVerdict, `["visual_graph"]`,
			`["visual_graph","visual_graph"]`, 1), invalidVerdict},
		"empty refusal":            {admittedVerdict, strings.Replace(refusedVisionVerdict, `["visual_graph"]`, `[""]`, 1), invalidVerdict},
		"padded refusal":           {admittedVerdict, strings.Replace(refusedVisionVerdict, `["visual_graph"]`, `[" raptor"]`, 1), invalidVerdict},
		"refused null":             {strings.Replace(admittedVerdict, `"refused":[]`, `"refused":null`, 1), refusedVisionVerdict, invalidVerdict},
		"toc null":                 {strings.Replace(admittedVerdict, `"toc":true`, `"toc":null`, 1), refusedVisionVerdict, invalidVerdict},
		"toc not a bool":           {strings.Replace(admittedVerdict, `"toc":true`, `"toc":1`, 1), refusedVisionVerdict, invalidVerdict},
		"vision not a bool":        {strings.Replace(admittedVerdict, `"vision":false`, `"vision":"false"`, 1), refusedVisionVerdict, invalidVerdict},
		"doc_id null":              {strings.Replace(admittedVerdict, `"doc_id":"d1"`, `"doc_id":null`, 1), refusedVisionVerdict, invalidVerdict},
		"invalid beside a refusal": {admittedVerdict, refusedVisionVerdict, strings.Replace(invalidVerdict, `"refused":[]`, `"refused":["raptor"]`, 1)},
		"invalid beside vision": {admittedVerdict, refusedVisionVerdict, strings.Replace(invalidVerdict,
			`"vision":false,"vision_settings":null`, `"vision":true,`+settings, 1)},
		"invalid beside toc":   {admittedVerdict, refusedVisionVerdict, strings.Replace(invalidVerdict, `"toc":false`, `"toc":true`, 1)},
		"invalid not a code":   {admittedVerdict, refusedVisionVerdict, strings.Replace(invalidVerdict, `"source_name"`, `"Source Name"`, 1)},
		"invalid not a string": {admittedVerdict, refusedVisionVerdict, strings.Replace(invalidVerdict, `"source_name"`, `1`, 1)},
	} {
		if _, err := CheckAdmitResult(req, []byte(admitAnswer(verdicts...))); err == nil {
			t.Errorf("%s: admitted", name)
		}
	}
	for name, answer := range map[string]string{
		"another request":   strings.Replace(admitAnswer(admittedVerdict, refusedVisionVerdict, invalidVerdict), `"a-1"`, `"a-2"`, 1),
		"not a result":      strings.Replace(admitAnswer(admittedVerdict, refusedVisionVerdict, invalidVerdict), `"result"`, `"fatal"`, 1),
		"extra frame key":   strings.Replace(admitAnswer(admittedVerdict, refusedVisionVerdict, invalidVerdict), `"type"`, `"x":1,"type"`, 1),
		"duplicate key":     strings.Replace(admitAnswer(admittedVerdict, refusedVisionVerdict, invalidVerdict), `"toc":true`, `"toc":true,"toc":true`, 1),
		"verdicts null":     `{"type":"result","request_id":"a-1","verdicts":null}`,
		"no verdicts":       `{"type":"result","request_id":"a-1","verdicts":[]}`,
		"verdict not a map": `{"type":"result","request_id":"a-1","verdicts":[1,2,3]}`,
	} {
		if _, err := CheckAdmitResult(req, []byte(answer)); err == nil {
			t.Errorf("%s: admitted", name)
		}
	}
}

// TestAdmitContract pins the worker kind on the shared frames; the pool's configuration check accepts it.
func TestAdmitContract(t *testing.T) {
	c := AdmitContract{}
	frame, err := c.Frame()
	if err != nil || string(frame) != `{"type":"start"}` || c.Protocol() != "fork-admit.v1" || c.Name() != "canonical-admit" {
		t.Fatalf("contract = %s %v %q %q", frame, err, c.Protocol(), c.Name())
	}
	pool, err := NewAdmitPool(worker.Config{Executable: "/lab-python/bin/python", Args: []string{"-B", "/sidecar/canonical_admit.py"},
		Dir: "/sidecar", Workers: 1, Queue: 8, StartupBudget: 81 * time.Second, MaxRSSBytes: 2240 << 20,
		RSSInterval: time.Second, StopGrace: 5 * time.Second, RestartBackoff: time.Second, MaxRestartBackoff: 30 * time.Second})
	if err != nil || pool == nil {
		t.Fatalf("NewAdmitPool: %v", err)
	}
	pool.Stop()
}

type fakeAdmitPool struct {
	frames [][]byte
	answer func(frame []byte) ([]byte, error)
}

func (f *fakeAdmitPool) Call(_ context.Context, frame []byte) ([]byte, error) {
	f.frames = append(f.frames, frame)
	return f.answer(frame)
}

// TestCallAdmit pins the request the client sends and the errors it returns: the exact frame, requests the worker
// would end on refused before the pool, pool errors as they are, a mismatched answer as ErrProtocol.
func TestCallAdmit(t *testing.T) {
	pool := &fakeAdmitPool{answer: func([]byte) ([]byte, error) { return []byte(admitAnswer(admittedVerdict, invalidVerdict)), nil }}
	req := admitRequest("d1", "d3")
	got, err := CallAdmit(context.Background(), pool, req)
	if err != nil || len(got.Verdicts) != 2 || !got.Verdicts[0].Admitted() {
		t.Fatalf("CallAdmit = %+v %v", got, err)
	}
	var frame map[string]json.RawMessage
	if json.Unmarshal(pool.frames[0], &frame) != nil || !hasExactly(frame, "type", "request_id", "profile", "documents") ||
		string(frame["type"]) != `"admit"` || string(frame["profile"]) != `"fork-python-v1"` {
		t.Fatalf("frame = %s", pool.frames[0])
	}
	var documents []map[string]json.RawMessage
	if json.Unmarshal(frame["documents"], &documents) != nil || len(documents) != 2 ||
		!hasExactly(documents[0], "scope", "doc", "kb_parser_config", "chunking_config") ||
		string(documents[0]["scope"]) != `{"tenant_id":"t1","kb_id":"kb1","doc_id":"d1"}` {
		t.Fatalf("documents = %s", frame["documents"])
	}

	for name, mutate := range map[string]func(r *AdmitRequest){
		"request id":     func(r *AdmitRequest) { r.RequestID = "a 1" },
		"no documents":   func(r *AdmitRequest) { r.Documents = nil },
		"too many":       func(r *AdmitRequest) { *r = admitRequest(manyIDs(MaxAdmitDocuments + 1)...) },
		"mixed dataset":  func(r *AdmitRequest) { r.Documents[1].Scope.KBID = "kb2" },
		"mixed tenant":   func(r *AdmitRequest) { r.Documents[1].Scope.TenantID = "t2" },
		"duplicate id":   func(r *AdmitRequest) { r.Documents[1].Scope.DocID = "d1" },
		"scope grammar":  func(r *AdmitRequest) { r.Documents[1].Scope.DocID = "d/1" },
		"null record":    func(r *AdmitRequest) { r.Documents[1].KBParserConfig = json.RawMessage(`null`) },
		"non-object doc": func(r *AdmitRequest) { r.Documents[1].Doc = json.RawMessage(`[]`) },
	} {
		pool.frames = nil
		r := admitRequest("d1", "d3")
		mutate(&r)
		if _, err := CallAdmit(context.Background(), pool, r); !errors.Is(err, ErrRequest) || len(pool.frames) != 0 {
			t.Errorf("%s: %v, %d frames sent", name, err, len(pool.frames))
		}
	}
	if _, err := CallAdmit(context.Background(), pool, admitRequest(manyIDs(MaxAdmitDocuments)...)); errors.Is(err, ErrRequest) {
		t.Errorf("a full frame is refused: %v", err)
	}

	pool.answer = func([]byte) ([]byte, error) { return nil, worker.ErrBusy }
	if _, err := CallAdmit(context.Background(), pool, req); !errors.Is(err, worker.ErrBusy) {
		t.Errorf("pool error = %v", err)
	}
	pool.answer = func([]byte) ([]byte, error) { return []byte(admitAnswer(invalidVerdict, admittedVerdict)), nil }
	if _, err := CallAdmit(context.Background(), pool, req); !errors.Is(err, worker.ErrProtocol) {
		t.Errorf("mismatched answer = %v", err)
	}
}

func manyIDs(n int) []string {
	ids := make([]string, n)
	for i := range ids {
		ids[i] = "d" + strconv.Itoa(i)
	}
	return ids
}
