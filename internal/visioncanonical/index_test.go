package visioncanonical

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"strings"
	"testing"
)

// recordedIndexResult is the result the real sidecar returned in the Gate C+B
// lab trial (run 1) for six canonical rows.
func recordedIndexResult(t *testing.T) string {
	t.Helper()
	data, err := os.ReadFile("../../docs/develop/audits/go_applier_20261003/run1/index-result.json")
	if err != nil {
		t.Fatal(err)
	}
	return strings.TrimSpace(string(data))
}

func recordedIndexRequest() IndexRequest {
	return IndexRequest{Schema: IndexSchema, RequestID: "idx-docling-1", Profile: "fork-python-v1",
		Scope: Scope{TenantID: "trial-tenant", KBID: "trial-kb", DocID: "docling_outline", Generation: "pin"}}
}

// TestValidateIndexResult pins the index-mode result contract against the
// recorded sidecar output: exact fields, accounting equal to the fork's handler
// tail, chunk_count equal to the distinct ids Go sent.
func TestValidateIndexResult(t *testing.T) {
	limits := testLimits()
	good := recordedIndexResult(t)
	got, err := validateIndexResult([]byte(good), recordedIndexRequest(), 6, limits)
	if err != nil || got.TokenCount != 24 || got.ChunkCount != 6 || got.VectorSize != 2048 {
		t.Fatalf("recorded result = %+v, %v", got, err)
	}
	if _, err := validateIndexResult([]byte(good), recordedIndexRequest(), 5, limits); !errors.Is(err, ErrResult) {
		t.Fatalf("chunk_count against 5 distinct ids sent: err = %v, want rejection", err)
	}
	for name, bad := range map[string]string{
		"foreign scope":       strings.Replace(good, `"doc_id":"docling_outline"`, `"doc_id":"other"`, 1),
		"accounting mismatch": strings.Replace(good, `"accounting":{"token_count":24`, `"accounting":{"token_count":25`, 1),
		"accounting duration": strings.Replace(good, `"duration":0`, `"duration":1`, 1),
		"case variant field":  strings.Replace(good, `"vector_size"`, `"Vector_size"`, 1),
		"extra field":         strings.Replace(good, `"vector_size"`, `"extra":1,"vector_size"`, 1),
		"no vectors for rows": strings.Replace(good, `"vector_size":2048`, `"vector_size":0`, 1),
		"negative tokens":     strings.Replace(strings.Replace(good, `"token_count":24`, `"token_count":-1`, 2), `"token_count":24`, `"token_count":-1`, 1),
		"empty event":         strings.Replace(good, `{"texts":1,"outcome":"ok"}`, `{"texts":0,"outcome":"ok"}`, 1),
		"event extra key":     strings.Replace(good, `{"texts":1,"outcome":"ok"}`, `{"texts":1,"outcome":"ok","x":1}`, 1),
		"duplicate execution": strings.Replace(good, `{"program":"uname","count":1}`, `{"program":"fc-list","count":1}`, 1),
		"null events":         strings.Replace(good, `"embedding_events":[{"texts":1,"outcome":"ok"},{"texts":6,"outcome":"ok"}]`, `"embedding_events":null`, 1),
	} {
		if _, err := validateIndexResult([]byte(bad), recordedIndexRequest(), 6, limits); !errors.Is(err, ErrResult) {
			t.Errorf("%s: err = %v, want ErrResult", name, err)
		}
	}
	zero := `{"schema":"fork-index.v1","request_id":"idx-docling-1","scope":{"tenant_id":"trial-tenant","kb_id":"trial-kb","doc_id":"docling_outline","generation":"pin"},"profile":"fork-python-v1","token_count":0,"vector_size":0,"chunk_count":0,"embedding_events":[],"accounting":{"token_count":0,"chunk_count":0,"duration":0}}`
	if _, err := validateIndexResult([]byte(zero), recordedIndexRequest(), 0, limits); err != nil {
		t.Fatalf("zero-row result: %v", err)
	}
}

// withTOC adds the chat model's fields to the recorded result: the cache error
// count the request requires and the given extra fields.
func withTOC(good, extra string) string {
	return strings.Replace(good, `"vector_size"`, extra+`"cache_errors":0,"vector_size"`, 1)
}

// TestValidateIndexResultCredit pins the optional credit field: the final
// per-phase totals of the fork's credit_task_chunks, only for the phases the
// index path uses, exact keys, non-negative integers. It is not an accounting
// input: the result's accounting still has to equal token_count and chunk_count.
// The fork credits a phase only through insert_toc_chunk, so a credit comes with
// the toc field that reports that chunk.
func TestValidateIndexResultCredit(t *testing.T) {
	limits := testLimits()
	good := recordedIndexResult(t)
	toc := `"toc":{"id":"0123456789abcdef","chunk_num":1,"token_num":0},`
	with := func(credit string) string { return withTOC(good, toc+`"credit":`+credit+`,`) }
	got, err := validateIndexResult([]byte(with(`{"toc":{"chunk_num":1,"token_num":0}}`)), chatIndexRequest(), 6, limits)
	if err != nil || got.Credit["toc"] != (CreditTotals{ChunkNum: 1}) || got.ChunkCount != 6 || got.Accounting.ChunkCount != 6 {
		t.Fatalf("credit result = %+v, %v; want the toc total carried beside unchanged accounting", got, err)
	}
	if got, err := validateIndexResult([]byte(good), recordedIndexRequest(), 6, limits); err != nil || got.Credit != nil || got.TOC != nil {
		t.Fatalf("no credit field: %+v, %v", got, err)
	}
	for name, credit := range map[string]string{
		"null":            `null`,
		"empty":           `{}`,
		"chunking phase":  `{"chunking":{"chunk_num":1,"token_num":0}}`,
		"raptor phase":    `{"raptor":{"chunk_num":1,"token_num":0}}`,
		"case variant":    `{"TOC":{"chunk_num":1,"token_num":0}}`,
		"extra key":       `{"toc":{"chunk_num":1,"token_num":0,"duration":0}}`,
		"missing key":     `{"toc":{"chunk_num":1}}`,
		"negative chunks": `{"toc":{"chunk_num":-1,"token_num":0}}`,
		"negative tokens": `{"toc":{"chunk_num":1,"token_num":-1}}`,
		"fractional":      `{"toc":{"chunk_num":1.5,"token_num":0}}`,
		"string":          `{"toc":{"chunk_num":"1","token_num":0}}`,
		"list":            `[{"chunk_num":1,"token_num":0}]`,
		"null total":      `{"toc":null}`,
		"duplicate phase": `{"toc":{"chunk_num":1,"token_num":0},"toc":{"chunk_num":2,"token_num":0}}`,
	} {
		if _, err := validateIndexResult([]byte(with(credit)), chatIndexRequest(), 6, limits); !errors.Is(err, ErrResult) {
			t.Errorf("%s: err = %v, want ErrResult", name, err)
		}
	}
	// A credit without the toc field that reports the chunk is not the fork's.
	alone := strings.Replace(good, `"vector_size"`, `"credit":{"toc":{"chunk_num":1,"token_num":0}},"cache_errors":0,"vector_size"`, 1)
	if _, err := validateIndexResult([]byte(alone), chatIndexRequest(), 6, limits); !errors.Is(err, ErrResult) {
		t.Errorf("credit without toc: err = %v, want ErrResult", err)
	}
}

// TestValidateIndexResultTOC pins the toc field: the TOC chunk's id and the
// fork's credit (+1 chunk, 0 tokens), only for a request with a chat model, equal
// to the credit totals, beside a chunk_count that stays the canonical rows'.
func TestValidateIndexResultTOC(t *testing.T) {
	limits := testLimits()
	good := recordedIndexResult(t)
	credit := `"credit":{"toc":{"chunk_num":1,"token_num":0}},`
	toc := func(fields string) string { return withTOC(good, `"toc":`+fields+`,`+credit) }
	ok := `{"id":"0123456789abcdef","chunk_num":1,"token_num":0}`
	got, err := validateIndexResult([]byte(toc(ok)), chatIndexRequest(), 6, limits)
	if err != nil || got.TOC == nil || *got.TOC != (IndexTOC{ID: "0123456789abcdef", ChunkNum: 1}) || got.ChunkCount != 6 || got.Accounting.ChunkCount != 6 {
		t.Fatalf("toc result = %+v, %v; want the TOC beside the canonical count", got, err)
	}
	// A request with a chat model and no TOC chunk (every chat failure) has none.
	if got, err := validateIndexResult([]byte(withTOC(good, "")), chatIndexRequest(), 6, limits); err != nil || got.TOC != nil {
		t.Fatalf("no toc: %+v, %v", got, err)
	}
	for name, raw := range map[string]string{
		"null":                    `null`,
		"empty object":            `{}`,
		"missing id":              `{"chunk_num":1,"token_num":0}`,
		"extra key":               `{"id":"0123456789abcdef","chunk_num":1,"token_num":0,"x":1}`,
		"case variant":            `{"ID":"0123456789abcdef","chunk_num":1,"token_num":0}`,
		"short id":                `{"id":"0123456789abcde","chunk_num":1,"token_num":0}`,
		"long id":                 `{"id":"0123456789abcdef0","chunk_num":1,"token_num":0}`,
		"uppercase id":            `{"id":"0123456789ABCDEF","chunk_num":1,"token_num":0}`,
		"non-hex id":              `{"id":"0123456789abcdeg","chunk_num":1,"token_num":0}`,
		"id a number":             `{"id":1234567890123456,"chunk_num":1,"token_num":0}`,
		"two chunks":              `{"id":"0123456789abcdef","chunk_num":2,"token_num":0}`,
		"zero chunks":             `{"id":"0123456789abcdef","chunk_num":0,"token_num":0}`,
		"tokens":                  `{"id":"0123456789abcdef","chunk_num":1,"token_num":3}`,
		"fractional":              `{"id":"0123456789abcdef","chunk_num":1.0,"token_num":0}`,
		"duplicate id":            `{"id":"0123456789abcdef","id":"fedcba9876543210","chunk_num":1,"token_num":0}`,
		"a list":                  `[]`,
		"a string":                `"0123456789abcdef"`,
		"credit differs":          ok,
		"two chunks credited too": ok,
		"tokens credited too":     ok,
		"credit tokens":           ok,
		"credit multi-keys":       ok,
	} {
		data := toc(raw)
		switch name {
		case "credit differs":
			data = strings.Replace(data, `"credit":{"toc":{"chunk_num":1,`, `"credit":{"toc":{"chunk_num":2,`, 1)
		case "two chunks credited too":
			data = strings.Replace(strings.Replace(data, `"chunk_num":1,"token_num":0}`, `"chunk_num":2,"token_num":0}`, 2), `"chunk_num":1`, `"chunk_num":2`, 1)
		case "tokens credited too":
			data = strings.ReplaceAll(data, `"token_num":0}`, `"token_num":4}`)
		case "credit tokens":
			data = strings.Replace(data, `"token_num":0}},"cache_errors"`, `"token_num":4}},"cache_errors"`, 1)
		case "credit multi-keys":
			data = strings.Replace(data, credit, `"credit":{"toc":{"chunk_num":1,"token_num":0},"raptor":{"chunk_num":0,"token_num":0}},`, 1)
		}
		if _, err := validateIndexResult([]byte(data), chatIndexRequest(), 6, limits); !errors.Is(err, ErrResult) {
			t.Errorf("%s: err = %v, want ErrResult", name, err)
		}
	}
	// A toc field needs a credit field, and no request without a chat model carries either.
	noCredit := withTOC(good, `"toc":`+ok+`,`)
	if _, err := validateIndexResult([]byte(noCredit), chatIndexRequest(), 6, limits); !errors.Is(err, ErrResult) {
		t.Errorf("toc without credit: err = %v, want ErrResult", err)
	}
	plain := strings.Replace(good, `"vector_size"`, `"toc":`+ok+`,`+credit+`"vector_size"`, 1)
	if _, err := validateIndexResult([]byte(plain), recordedIndexRequest(), 6, limits); !errors.Is(err, ErrResult) {
		t.Errorf("toc for a request without a chat model: err = %v, want ErrResult", err)
	}
}

func visionIndexRequest() IndexRequest {
	r := recordedIndexRequest()
	source := Source{Name: "doc.pdf", SHA256: "0e4e0ac2ec3b5ad3f07bc6f5bb8b8d0b0d4fb0ad7c8cb8e2b0db7f7a1e7c7e4d", BytesB64: "JVBERi0="}
	profile := "jina-v4"
	r.Task = []byte(`{}`)
	r.Source = &source
	r.ObjectKeys = [][2]string{{"trial-kb", "chunk-1"}}
	r.VisionModelConfig = &VisionModelConfig{Ref: "jina@default@HuggingFace", LLMFactory: "HuggingFace", LLMName: "jina",
		ModelType: VisionModelType, APIBase: "http://egress:8080", MaxTokens: 8192, Profile: &profile}
	return r
}

// TestIndexVisionFieldsAreAllOrNone pins that the request validation admits a
// range with vision only when all three vision fields are set and sane, and a
// text-only range only when all three are null (the sidecar refuses a mix).
func TestIndexVisionFieldsAreAllOrNone(t *testing.T) {
	limits := testLimits()
	if !validVisionFields(recordedIndexRequest(), limits) || !validVisionFields(visionIndexRequest(), limits) {
		t.Fatal("text-only and vision requests must be admitted")
	}
	empty := visionIndexRequest()
	empty.ObjectKeys = [][2]string{}
	if !validVisionFields(empty, limits) {
		t.Fatal("a vision range without canonical objects carries [] and must be admitted")
	}
	for name, mutate := range map[string]func(*IndexRequest){
		"source only": func(r *IndexRequest) {
			*r = recordedIndexRequest()
			r.Source = &Source{Name: "a", SHA256: "b", BytesB64: "x"}
		},
		"keys only": func(r *IndexRequest) { *r = recordedIndexRequest(); r.ObjectKeys = [][2]string{} },
		"config only": func(r *IndexRequest) {
			*r = recordedIndexRequest()
			r.VisionModelConfig = visionIndexRequest().VisionModelConfig
		},
		"no source":        func(r *IndexRequest) { r.Source = nil },
		"no keys":          func(r *IndexRequest) { r.ObjectKeys = nil },
		"no config":        func(r *IndexRequest) { r.VisionModelConfig = nil },
		"empty source":     func(r *IndexRequest) { r.Source.BytesB64 = "" },
		"no source name":   func(r *IndexRequest) { r.Source.Name = "" },
		"no source digest": func(r *IndexRequest) { r.Source.SHA256 = "" },
		"oversized source": func(r *IndexRequest) { r.Source.BytesB64 = strings.Repeat("A", (limits.MaxSourceBytes+2)/3*4+1) },
		"embedding type":   func(r *IndexRequest) { r.VisionModelConfig.ModelType = "embedding" },
		"legacy ref":       func(r *IndexRequest) { r.VisionModelConfig.Ref = "jina@HuggingFace" },
		"bare ref":         func(r *IndexRequest) { r.VisionModelConfig.Ref = "jina" },
		"no api base":      func(r *IndexRequest) { r.VisionModelConfig.APIBase = "" },
		"no factory":       func(r *IndexRequest) { r.VisionModelConfig.LLMFactory = "" },
		"negative tokens":  func(r *IndexRequest) { r.VisionModelConfig.MaxTokens = -1 },
		"foreign bucket":   func(r *IndexRequest) { r.ObjectKeys = [][2]string{{"other-kb", "chunk-1"}} },
		"duplicate key":    func(r *IndexRequest) { r.ObjectKeys = [][2]string{{"trial-kb", "a"}, {"trial-kb", "a"}} },
		"empty key":        func(r *IndexRequest) { r.ObjectKeys = [][2]string{{"trial-kb", ""}} },
		"too many keys": func(r *IndexRequest) {
			r.ObjectKeys = nil
			for i := 0; i <= limits.MaxObjects; i++ {
				r.ObjectKeys = append(r.ObjectKeys, [2]string{"trial-kb", fmt.Sprintf("chunk-%d", i)})
			}
		},
	} {
		r := visionIndexRequest()
		mutate(&r)
		if validVisionFields(r, limits) {
			t.Errorf("%s: admitted", name)
		}
	}
	data, err := json.Marshal(visionIndexRequest())
	if err != nil || !strings.Contains(string(data), `"vision_model_config":{"ref":"jina@default@HuggingFace"`) ||
		!strings.Contains(string(data), `"runtime_model_name":null`) || strings.Contains(string(data), `"id"`) || strings.Contains(string(data), "api_key") {
		t.Fatalf("vision request wire = %s, %v", data, err)
	}
	nilProfile := visionIndexRequest()
	nilProfile.VisionModelConfig.Profile = nil
	if data, _ := json.Marshal(nilProfile); !strings.Contains(string(data), `"profile":null`) {
		t.Fatalf("a nil profile must be sent as null (the key is required): %s", data)
	}
	text, _ := json.Marshal(recordedIndexRequest())
	for _, key := range []string{`"source":null`, `"object_keys":null`, `"vision_model_config":null`} {
		if !strings.Contains(string(text), key) {
			t.Errorf("text-only request lacks %s: %s", key, text)
		}
	}
}

// TestCallIndexRequestCapBoundary pins the cap on the whole serialized request:
// a request of exactly MaxRequestBytes is sent, one byte more is refused before
// any process starts.
func TestCallIndexRequestCapBoundary(t *testing.T) {
	limits := testLimits()
	request := visionIndexRequest()
	request.Collection = "ragflow_" + request.Scope.TenantID
	request.Task = []byte(`{"p":""}`)
	base, err := json.Marshal(request)
	if err != nil {
		t.Fatal(err)
	}
	limits.MaxRequestBytes = len(base) + 100
	request.Task = []byte(`{"p":"` + strings.Repeat("x", 100) + `"}`)
	if data, _ := json.Marshal(request); len(data) != limits.MaxRequestBytes {
		t.Fatalf("fixture is %d bytes, want %d", len(data), limits.MaxRequestBytes)
	}
	command := Command{Executable: "/bin/true"}
	if _, err := CallIndex(context.Background(), command, request, limits); errors.Is(err, ErrLimit) || errors.Is(err, ErrRequest) {
		t.Fatalf("request at the cap: err = %v, want it sent", err)
	}
	request.Task = []byte(`{"p":"` + strings.Repeat("x", 101) + `"}`)
	if _, err := CallIndex(context.Background(), command, request, limits); !errors.Is(err, ErrLimit) {
		t.Fatalf("request one byte over the cap: err = %v, want ErrLimit", err)
	}
	request.VisionModelConfig = nil
	if _, err := CallIndex(context.Background(), command, request, limits); !errors.Is(err, ErrRequest) {
		t.Fatalf("a half-set vision request: err = %v, want ErrRequest", err)
	}
}

// A request with a bad chat model is refused before any process starts.
func TestCallIndexRefusesABadChatModel(t *testing.T) {
	limits := testLimits()
	request := chatIndexRequest()
	request.Collection = "ragflow_" + request.Scope.TenantID
	request.Task = []byte(`{}`)
	command := Command{Executable: "/bin/true"}
	if _, err := CallIndex(context.Background(), command, request, limits); errors.Is(err, ErrRequest) || errors.Is(err, ErrLimit) {
		t.Fatalf("a sane chat request: err = %v, want it sent", err)
	}
	request.ChatModelConfig.ModelType = "embedding"
	if _, err := CallIndex(context.Background(), command, request, limits); !errors.Is(err, ErrRequest) {
		t.Fatalf("a chat model of type embedding: err = %v, want ErrRequest", err)
	}
}

func chatIndexRequest() IndexRequest {
	r := recordedIndexRequest()
	profile, runtime, tools := "p", "gpt-x-rt", true
	r.ChatModelConfig = &ChatModelConfig{Ref: "gpt-x@default@OpenAI-API-Compatible", LLMFactory: "OpenAI-API-Compatible", LLMName: "gpt-x",
		ModelType: ChatModelType, APIBase: "https://api.cloud.example/v1", MaxTokens: 8192, Profile: &profile, RuntimeModelName: &runtime, IsTools: &tools, Mode: ChatModeStub}
	return r
}

// TestIndexChatField pins the chat_model_config request field: null without TOC,
// otherwise a credential-free chat config of the right type; optional keys are
// omitted when unset and the key is always present on the wire.
func TestIndexChatField(t *testing.T) {
	limits := testLimits()
	if !validChatField(nil, limits) || !validChatField(chatIndexRequest().ChatModelConfig, limits) {
		t.Fatal("no chat model and a sane chat model must be admitted")
	}
	for name, mutate := range map[string]func(*ChatModelConfig){
		"embedding type":      func(m *ChatModelConfig) { m.ModelType = "embedding" },
		"vision type":         func(m *ChatModelConfig) { m.ModelType = VisionModelType },
		"no type":             func(m *ChatModelConfig) { m.ModelType = "" },
		"no ref":              func(m *ChatModelConfig) { m.Ref = "" },
		"no factory":          func(m *ChatModelConfig) { m.LLMFactory = "" },
		"no name":             func(m *ChatModelConfig) { m.LLMName = "" },
		"no api base":         func(m *ChatModelConfig) { m.APIBase = "" },
		"negative tokens":     func(m *ChatModelConfig) { m.MaxTokens = -1 },
		"no mode":             func(m *ChatModelConfig) { m.Mode = "" },
		"unknown mode":        func(m *ChatModelConfig) { m.Mode = "live" },
		"newline in base":     func(m *ChatModelConfig) { m.APIBase = "https://x\n/v1" },
		"oversized reference": func(m *ChatModelConfig) { m.Ref = strings.Repeat("r", 513) },
		"oversized profile":   func(m *ChatModelConfig) { long := strings.Repeat("p", 513); m.Profile = &long },
		"oversized runtime":   func(m *ChatModelConfig) { long := strings.Repeat("é", 513); m.RuntimeModelName = &long },
	} {
		r := chatIndexRequest()
		mutate(r.ChatModelConfig)
		if validChatField(r.ChatModelConfig, limits) {
			t.Errorf("%s: admitted", name)
		}
	}
	// The sidecar's string rules (canonical_index._read_chat_config): the empty
	// string and surrounding spaces are fork-valid for these fields, the bounds are
	// in characters, and the mode is either of the two.
	for name, mutate := range map[string]func(*ChatModelConfig){
		"empty profile":       func(m *ChatModelConfig) { empty := ""; m.Profile = &empty },
		"empty runtime name":  func(m *ChatModelConfig) { empty := ""; m.RuntimeModelName = &empty },
		"padded runtime name": func(m *ChatModelConfig) { padded := " rt "; m.RuntimeModelName = &padded },
		"padded model name":   func(m *ChatModelConfig) { m.LLMName = " gpt-x " },
		"padded factory":      func(m *ChatModelConfig) { m.LLMFactory = " Factory " },
		"512 character name":  func(m *ChatModelConfig) { long := strings.Repeat("é", 512); m.Profile = &long },
		"512 character ref":   func(m *ChatModelConfig) { m.Ref = strings.Repeat("r", 512) },
		"multibyte ref":       func(m *ChatModelConfig) { m.Ref = strings.Repeat("é", 512) },
		"cloud mode":          func(m *ChatModelConfig) { m.Mode = ChatModeCloud },
	} {
		r := chatIndexRequest()
		mutate(r.ChatModelConfig)
		if !validChatField(r.ChatModelConfig, limits) {
			t.Errorf("%s: refused, but the sidecar admits it", name)
		}
	}
	wire, err := json.Marshal(chatIndexRequest())
	if err != nil || !strings.Contains(string(wire), `"chat_model_config":{"ref":"gpt-x@default@OpenAI-API-Compatible"`) ||
		strings.Contains(string(wire), `"id"`) || strings.Contains(string(wire), "api_key") {
		t.Fatalf("chat request wire = %s, %v", wire, err)
	}
	minimal := chatIndexRequest()
	minimal.ChatModelConfig.Profile, minimal.ChatModelConfig.RuntimeModelName, minimal.ChatModelConfig.IsTools = nil, nil, nil
	wire, _ = json.Marshal(minimal)
	var decoded struct {
		Chat map[string]any `json:"chat_model_config"`
	}
	if json.Unmarshal(wire, &decoded) != nil || len(decoded.Chat) != 7 {
		t.Fatalf("unset optional keys must be omitted: %s", wire)
	}
	if wire, _ := json.Marshal(recordedIndexRequest()); !strings.Contains(string(wire), `"chat_model_config":null`) {
		t.Fatalf("a request without TOC must send null: %s", wire)
	}
}

// TestValidateIndexResultCacheErrors pins cache_errors: present exactly for a
// request with a chat model, a non-negative integer.
func TestValidateIndexResultCacheErrors(t *testing.T) {
	limits := testLimits()
	good := recordedIndexResult(t)
	with := func(value string) string {
		return strings.Replace(good, `"vector_size"`, `"cache_errors":`+value+`,"vector_size"`, 1)
	}
	got, err := validateIndexResult([]byte(with("0")), chatIndexRequest(), 6, limits)
	if err != nil || got.CacheErrors == nil || *got.CacheErrors != 0 {
		t.Fatalf("chat result = %+v, %v", got, err)
	}
	if got, err := validateIndexResult([]byte(with("3")), chatIndexRequest(), 6, limits); err != nil || *got.CacheErrors != 3 {
		t.Fatalf("counted errors = %+v, %v", got, err)
	}
	for name, c := range map[string]struct {
		result  string
		request IndexRequest
	}{
		"missing for a chat request": {good, chatIndexRequest()},
		"present without a chat":     {with("0"), recordedIndexRequest()},
		"negative":                   {with("-1"), chatIndexRequest()},
		"fractional":                 {with("1.5"), chatIndexRequest()},
		"string":                     {with(`"0"`), chatIndexRequest()},
		"null":                       {with("null"), chatIndexRequest()},
		"duplicate key":              {strings.Replace(with("0"), `"vector_size"`, `"cache_errors":0,"vector_size"`, 1), chatIndexRequest()},
	} {
		if _, err := validateIndexResult([]byte(c.result), c.request, 6, limits); !errors.Is(err, ErrResult) {
			t.Errorf("%s: err = %v, want ErrResult", name, err)
		}
	}
}

// TestValidateIndexResultAcceptsTheSidecarsTOCResult pins the result of a TOC range
// as the sidecar produced it on the real fork step (the lab test of
// test_canonical_index_toc.py regenerates the file and fails when it differs): a
// TOC chunk beside the canonical chunk_count, its credit, and the cache error count.
func TestValidateIndexResultAcceptsTheSidecarsTOCResult(t *testing.T) {
	result, err := os.ReadFile("../../vision_sidecar/testdata/go_toc_index_result.json")
	if err != nil {
		t.Fatal(err)
	}
	raw, err := os.ReadFile("../../vision_sidecar/testdata/go_toc_index_request.json")
	if err != nil {
		t.Fatal(err)
	}
	var request IndexRequest
	if err := json.Unmarshal(raw, &request); err != nil {
		t.Fatal(err)
	}
	got, err := validateIndexResult(result, request, 6, testLimits())
	if err != nil {
		t.Fatal(err)
	}
	if got.TOC == nil || got.TOC.ID != "a9aed32582c7b506" || got.TOC.ChunkNum != 1 || got.TOC.TokenNum != 0 || got.ChunkCount != 6 ||
		got.Accounting.ChunkCount != 6 || got.CacheErrors == nil || *got.CacheErrors != 0 {
		t.Fatalf("result = %+v", got)
	}
	// The same result for a request without a chat model is not the fork's.
	request.ChatModelConfig = nil
	if _, err := validateIndexResult(result, request, 6, testLimits()); !errors.Is(err, ErrResult) {
		t.Fatalf("a TOC result for a request without a chat model: err = %v, want ErrResult", err)
	}
}

// TestValidateIndexResultVisionRegionSkips pins vision_region_skips (P2b
// P10d-val, P10c-empty): present exactly for a request with a vision model and
// at least one chunk (the vision step ran), the three counts as non-negative
// integers with skipped_without_text <= skipped <= candidates.
func TestValidateIndexResultVisionRegionSkips(t *testing.T) {
	limits := testLimits()
	good := recordedIndexResult(t)
	with := func(value string) string {
		return strings.Replace(good, `"vector_size"`, `"vision_region_skips":`+value+`,"vector_size"`, 1)
	}
	got, err := validateIndexResult([]byte(with(`{"candidates":2,"skipped":1,"skipped_without_text":1}`)), visionIndexRequest(), 6, limits)
	if err != nil || got.VisionRegionSkips == nil || *got.VisionRegionSkips != (RegionSkips{Candidates: 2, Skipped: 1, SkippedWithoutText: 1}) {
		t.Fatalf("vision result = %+v, %v", got, err)
	}
	if got, err := validateIndexResult([]byte(with(`{"candidates":0,"skipped":0,"skipped_without_text":0}`)), visionIndexRequest(), 6, limits); err != nil || *got.VisionRegionSkips != (RegionSkips{}) {
		t.Fatalf("zero counts = %+v, %v", got, err)
	}
	zero := `{"schema":"fork-index.v1","request_id":"idx-docling-1","scope":{"tenant_id":"trial-tenant","kb_id":"trial-kb","doc_id":"docling_outline","generation":"pin"},"profile":"fork-python-v1","token_count":0,"vector_size":0,"chunk_count":0,"embedding_events":[],"accounting":{"token_count":0,"chunk_count":0,"duration":0}}`
	// An empty range returns before the vision step: no field, and the field is refused there.
	if _, err := validateIndexResult([]byte(zero), visionIndexRequest(), 0, limits); err != nil {
		t.Fatalf("empty vision range without the field: %v", err)
	}
	withZero := strings.Replace(zero, `"vector_size"`, `"vision_region_skips":{"candidates":0,"skipped":0,"skipped_without_text":0},"vector_size"`, 1)
	if _, err := validateIndexResult([]byte(withZero), visionIndexRequest(), 0, limits); !errors.Is(err, ErrResult) {
		t.Fatalf("empty vision range with the field: err = %v, want ErrResult", err)
	}
	for name, c := range map[string]struct {
		result  string
		request IndexRequest
	}{
		"missing for a vision range": {good, visionIndexRequest()},
		"present without vision":     {with(`{"candidates":1,"skipped":0,"skipped_without_text":0}`), recordedIndexRequest()},
		"extra key":                  {with(`{"candidates":1,"skipped":0,"skipped_without_text":0,"x":0}`), visionIndexRequest()},
		"missing key":                {with(`{"candidates":1,"skipped":0}`), visionIndexRequest()},
		"skipped over candidates":    {with(`{"candidates":1,"skipped":2,"skipped_without_text":0}`), visionIndexRequest()},
		"without text over skipped":  {with(`{"candidates":3,"skipped":1,"skipped_without_text":2}`), visionIndexRequest()},
		"negative":                   {with(`{"candidates":-1,"skipped":-1,"skipped_without_text":-1}`), visionIndexRequest()},
		"negative without text":      {with(`{"candidates":1,"skipped":0,"skipped_without_text":-1}`), visionIndexRequest()},
		"fractional":                 {with(`{"candidates":1.5,"skipped":0,"skipped_without_text":0}`), visionIndexRequest()},
		"string":                     {with(`{"candidates":"1","skipped":0,"skipped_without_text":0}`), visionIndexRequest()},
		"null":                       {with("null"), visionIndexRequest()},
		"null count":                 {with(`{"candidates":null,"skipped":0,"skipped_without_text":0}`), visionIndexRequest()},
		"not an object":              {with("[1,0,0]"), visionIndexRequest()},
	} {
		if _, err := validateIndexResult([]byte(c.result), c.request, 6, limits); !errors.Is(err, ErrResult) {
			t.Errorf("%s: err = %v, want ErrResult", name, err)
		}
	}
}

// TestValidateIndexResultAcceptsTheSidecarsVisionResult pins the result of an
// EPUB vision range as the sidecar produced it on the real fork's vision step
// (P2b P10e; test_canonical_index_vision.P2bLabTests regenerates the file and
// fails when it differs): one of two region images skipped, the skipped one
// without text. Go decodes the field to the same bytes.
func TestValidateIndexResultAcceptsTheSidecarsVisionResult(t *testing.T) {
	result, err := os.ReadFile("../../vision_sidecar/testdata/go_vision_index_result.json")
	if err != nil {
		t.Fatal(err)
	}
	var echo struct {
		RequestID  string `json:"request_id"`
		Scope      Scope  `json:"scope"`
		ChunkCount int64  `json:"chunk_count"`
	}
	if err := json.Unmarshal(result, &echo); err != nil {
		t.Fatal(err)
	}
	request := visionIndexRequest()
	request.RequestID, request.Scope = echo.RequestID, echo.Scope
	got, err := validateIndexResult(result, request, echo.ChunkCount, testLimits())
	if err != nil {
		t.Fatal(err)
	}
	if got.VisionRegionSkips == nil || *got.VisionRegionSkips != (RegionSkips{Candidates: 2, Skipped: 1, SkippedWithoutText: 1}) {
		t.Fatalf("vision_region_skips = %+v", got.VisionRegionSkips)
	}
	wire, err := json.Marshal(got.VisionRegionSkips)
	if err != nil {
		t.Fatal(err)
	}
	var compact bytes.Buffer
	if err := json.Compact(&compact, rawField(result, "vision_region_skips")); err != nil || compact.String() != string(wire) {
		t.Fatalf("Go encodes %s, the sidecar wrote %s (%v)", wire, compact.String(), err)
	}
	// The same result for a request without vision is not the fork's.
	request.VisionModelConfig = nil
	if _, err := validateIndexResult(result, request, echo.ChunkCount, testLimits()); !errors.Is(err, ErrResult) {
		t.Fatalf("a vision result for a request without vision: err = %v, want ErrResult", err)
	}
}
