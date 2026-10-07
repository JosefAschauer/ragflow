package visioncanonical

import (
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

// TestValidateIndexResultCredit pins the optional credit field: the final
// per-phase totals of the fork's credit_task_chunks, only for the phases the
// index path uses, exact keys, non-negative integers. It is not an accounting
// input: the result's accounting still has to equal token_count and chunk_count.
func TestValidateIndexResultCredit(t *testing.T) {
	limits := testLimits()
	good := recordedIndexResult(t)
	with := func(credit string) string {
		return strings.Replace(good, `"vector_size"`, `"credit":`+credit+`,"vector_size"`, 1)
	}
	got, err := validateIndexResult([]byte(with(`{"toc":{"chunk_num":1,"token_num":0}}`)), recordedIndexRequest(), 6, testLimits())
	if err != nil || got.Credit["toc"] != (CreditTotals{ChunkNum: 1}) || got.ChunkCount != 6 || got.Accounting.ChunkCount != 6 {
		t.Fatalf("credit result = %+v, %v; want the toc total carried beside unchanged accounting", got, err)
	}
	if got, err := validateIndexResult([]byte(good), recordedIndexRequest(), 6, limits); err != nil || got.Credit != nil {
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
		if _, err := validateIndexResult([]byte(with(credit)), recordedIndexRequest(), 6, limits); !errors.Is(err, ErrResult) {
			t.Errorf("%s: err = %v, want ErrResult", name, err)
		}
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
