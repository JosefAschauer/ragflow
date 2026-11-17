//
//  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
//
//  Licensed under the Apache License, Version 2.0 (the "License");
//  you may not use this file except in compliance with the License.
//  You may obtain a copy of the License at
//
//      http://www.apache.org/licenses/LICENSE-2.0
//
//  Unless required by applicable law or agreed to in writing, software
//  distributed under the License is distributed on an "AS IS" BASIS,
//  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
//  See the License for the specific language governing permissions and
//  limitations under the License.
//

package models

// The jina runtime branch of the HuggingFace driver (huggingface_runtime.go).
// Fork mode and the runtime endpoint list are process-wide: no test here calls
// t.Parallel.

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"sync"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/forkmode"
)

type hfRuntimeGolden struct {
	Model     string `json:"model"`
	Dimension int    `json:"dimension"`
	Predicate []struct {
		Pins    []string `json:"pins"`
		Profile *string  `json:"profile"`
		Model   string   `json:"model"`
		BaseURL string   `json:"base_url"`
		Use     bool     `json:"use"`
	} `json:"predicate"`
	Cases []struct {
		Name          string          `json:"name"`
		Model         *string         `json:"model"`
		Query         bool            `json:"query"`
		Key           string          `json:"key"`
		Texts         []string        `json:"texts"`
		Request       json.RawMessage `json:"request"`
		Authorization *string         `json:"authorization"`
		Response      json.RawMessage `json:"response"`
		Tokens        int             `json:"tokens"`
	} `json:"cases"`
}

func loadHFRuntimeGolden(t *testing.T) hfRuntimeGolden {
	t.Helper()
	raw, err := os.ReadFile(filepath.Join(findRepoRoot(), "vision_sidecar", "testdata", "hf_runtime_embed_golden.json"))
	if err != nil {
		t.Fatal(err)
	}
	var golden hfRuntimeGolden
	if err := json.Unmarshal(raw, &golden); err != nil {
		t.Fatal(err)
	}
	return golden
}

// runtimeCall is one request a test server received.
type runtimeCall struct {
	Path          string
	Body          []byte
	Authorization []string
}

type runtimeServer struct {
	*httptest.Server
	mu    sync.Mutex
	calls []runtimeCall
}

func (s *runtimeServer) Calls() []runtimeCall {
	s.mu.Lock()
	defer s.mu.Unlock()
	return append([]runtimeCall(nil), s.calls...)
}

// newRuntimeServer answers every request with respond after recording it.
func newRuntimeServer(t *testing.T, respond func(w http.ResponseWriter, r *http.Request, body []byte)) *runtimeServer {
	t.Helper()
	s := &runtimeServer{}
	s.Server = httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body, _ := io.ReadAll(r.Body)
		s.mu.Lock()
		s.calls = append(s.calls, runtimeCall{Path: r.URL.Path, Body: body, Authorization: r.Header.Values("Authorization")})
		s.mu.Unlock()
		respond(w, r, body)
	}))
	t.Cleanup(s.Close)
	return s
}

// answerJSON answers with a fixed JSON value.
func answerJSON(status int, value any) func(http.ResponseWriter, *http.Request, []byte) {
	return func(w http.ResponseWriter, _ *http.Request, _ []byte) {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(status)
		_ = json.NewEncoder(w).Encode(value)
	}
}

// answerVectors answers one vector of dim per input with the given usage.
func answerVectors(dim int, extra map[string]any) func(http.ResponseWriter, *http.Request, []byte) {
	return func(w http.ResponseWriter, _ *http.Request, body []byte) {
		var req struct {
			Inputs []string `json:"inputs"`
		}
		_ = json.Unmarshal(body, &req)
		data := make([][]float64, len(req.Inputs))
		for i := range data {
			data[i] = make([]float64, dim)
			data[i][0] = float64(i)
		}
		resp := map[string]any{"data": data}
		for k, v := range extra {
			resp[k] = v
		}
		answerJSON(http.StatusOK, resp)(w, nil, nil)
	}
}

func hostPort(s *httptest.Server) string { return s.Listener.Addr().String() }

// runtimeTest fixes fork mode on, ALLOW_ANY_HOST unset, no catalog, and the
// endpoint list to the given servers.
func runtimeTest(t *testing.T, listed ...*runtimeServer) {
	t.Helper()
	t.Setenv(common.EnvAllowAnyHost, "")
	t.Cleanup(forkmode.Set(true))
	withCatalog(t, false)
	endpoints := make([]string, 0, len(listed))
	for _, s := range listed {
		endpoints = append(endpoints, hostPort(s.Server))
	}
	t.Cleanup(SetRuntimeEndpoints(endpoints))
}

// withCatalog installs the real provider catalog (true) or none (false) and
// restores the previous one.
func withCatalog(t *testing.T, install bool) {
	t.Helper()
	previous := GetProviderManager()
	t.Cleanup(func() { setProviderManager(previous) })
	if !install {
		setProviderManager(nil)
		return
	}
	dir := t.TempDir()
	if err := os.WriteFile(filepath.Join(dir, "huggingface.json"), readProviderConfig(t, "huggingface.json"), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := InitProviderManager(dir); err != nil {
		t.Fatal(err)
	}
}

func newHFDriver(defaultURL string) *HuggingFaceModel {
	return NewHuggingFaceModel(map[string]string{"default": defaultURL},
		URLSuffix{Chat: "chat/completions", Models: "models", Embedding: "hf-inference/models"})
}

func runtimeConfig(baseURL, key string) *APIConfig {
	return &APIConfig{BaseURL: strPtr(baseURL), ApiKey: strPtr(key)}
}

func embedOnce(t *testing.T, driver *HuggingFaceModel, model string, req EmbedRequest, cfg *APIConfig, embCfg *EmbeddingConfig, usage *common.ModelUsage) ([]EmbeddingData, error) {
	t.Helper()
	var name *string
	if model != "" {
		name = &model
	}
	return driver.Embed(context.Background(), name, req, cfg, embCfg, usage)
}

func decodedEqual(t *testing.T, label string, got []byte, want []byte) {
	t.Helper()
	var g, w any
	if err := json.Unmarshal(got, &g); err != nil {
		t.Fatalf("%s: decode got %q: %v", label, got, err)
	}
	if err := json.Unmarshal(want, &w); err != nil {
		t.Fatalf("%s: decode want: %v", label, err)
	}
	if !reflect.DeepEqual(g, w) {
		t.Fatalf("%s:\n got %s\nwant %s", label, got, want)
	}
}

// Golden predicate cells (E1-E6): jinaRuntimeRoot answers each as the
// vendored should_use_remote_huggingface_runtime does.
func TestHFRuntimeGoldenPredicate(t *testing.T) {
	t.Cleanup(forkmode.Set(true))
	golden := loadHFRuntimeGolden(t)
	if len(golden.Predicate) != 6 {
		t.Fatalf("predicate cells = %d, want 6", len(golden.Predicate))
	}
	for _, cell := range golden.Predicate {
		t.Run(strings.Join(cell.Pins, "_"), func(t *testing.T) {
			cfg := &APIConfig{BaseURL: strPtr(cell.BaseURL), Profile: cell.Profile}
			_, use, err := jinaRuntimeRoot(cell.Model, cfg)
			if err != nil {
				t.Fatal(err)
			}
			if use != cell.Use {
				t.Fatalf("use = %v, want %v", use, cell.Use)
			}
		})
	}
}

// Golden cases (R1-R3, A1-A3, E12, S7): the request body equals the golden
// request (decoded), the Authorization header the golden one, Embed returns
// the golden vectors in order and records the golden token count.
func TestHFRuntimeGoldenCases(t *testing.T) {
	golden := loadHFRuntimeGolden(t)
	if len(golden.Cases) != 6 {
		t.Fatalf("cases = %d, want 6", len(golden.Cases))
	}
	for _, c := range golden.Cases {
		t.Run(c.Name, func(t *testing.T) {
			srv := newRuntimeServer(t, func(w http.ResponseWriter, _ *http.Request, _ []byte) {
				w.Header().Set("Content-Type", "application/json")
				_, _ = w.Write(c.Response)
			})
			runtimeTest(t, srv)
			model := golden.Model
			if c.Model != nil {
				model = *c.Model
			}
			usage := &common.ModelUsage{}
			got, err := embedOnce(t, newHFDriver("https://router.example/v1"), model,
				EmbedRequest{Texts: c.Texts, Query: c.Query}, runtimeConfig(srv.URL, c.Key), nil, usage)
			if err != nil {
				t.Fatal(err)
			}
			calls := srv.Calls()
			if len(calls) != 1 || calls[0].Path != "/embed" {
				t.Fatalf("calls = %+v", calls)
			}
			decodedEqual(t, "request", calls[0].Body, c.Request)
			if c.Authorization == nil {
				if len(calls[0].Authorization) != 0 {
					t.Fatalf("Authorization = %q, want none", calls[0].Authorization)
				}
			} else if !reflect.DeepEqual(calls[0].Authorization, []string{*c.Authorization}) {
				t.Fatalf("Authorization = %q, want %q", calls[0].Authorization, *c.Authorization)
			}
			var resp struct {
				Data [][]float64 `json:"data"`
			}
			if err := json.Unmarshal(c.Response, &resp); err != nil {
				t.Fatal(err)
			}
			if len(got) != len(resp.Data) {
				t.Fatalf("vectors = %d, want %d", len(got), len(resp.Data))
			}
			for i := range got {
				if got[i].Index != i || !reflect.DeepEqual(got[i].Embedding, resp.Data[i]) {
					t.Fatalf("vector %d differs (index %d)", i, got[i].Index)
				}
				if len(got[i].Embedding) != golden.Dimension {
					t.Fatalf("vector %d has %d dimensions", i, len(got[i].Embedding))
				}
			}
			if usage.TotalTokens != c.Tokens {
				t.Fatalf("total tokens = %d, want %d", usage.TotalTokens, c.Tokens)
			}
		})
	}
}

// E2: a name with case and space and a base_url with a trailing slash go to
// root + "/embed".
func TestHFRuntimeNormalisesNameAndRoot(t *testing.T) {
	srv := newRuntimeServer(t, answerVectors(4, nil))
	runtimeTest(t, srv)
	if _, err := embedOnce(t, newHFDriver("https://router.example/v1"), " JinaAI/Jina-Embeddings-V4 ",
		EmbedRequest{Texts: []string{"t"}}, runtimeConfig(srv.URL+"/", ""), nil, nil); err != nil {
		t.Fatal(err)
	}
	if calls := srv.Calls(); len(calls) != 1 || calls[0].Path != "/embed" {
		t.Fatalf("calls = %+v", calls)
	}
}

// E4: a base_url with another model stays on the hosted path: the key is
// required, and with one the request is the hosted router's.
func TestHFRuntimeOtherModelTakesHostedPath(t *testing.T) {
	srv := newRuntimeServer(t, answerJSON(http.StatusOK, map[string]any{"data": []any{map[string]any{"embedding": []float64{1, 2}, "index": 0}}}))
	runtimeTest(t, srv)
	t.Setenv(common.EnvAllowAnyHost, "true") // the hosted path's own client; T2 pins its refusal
	driver := newHFDriver("https://router.example/v1")
	if _, err := embedOnce(t, driver, "BAAI/bge-m3", EmbedRequest{Texts: []string{"t"}}, runtimeConfig(srv.URL, ""), nil, nil); err == nil || !strings.Contains(err.Error(), "api key is required") {
		t.Fatalf("empty key: err = %v, want api key is required", err)
	}
	got, err := embedOnce(t, driver, "BAAI/bge-m3", EmbedRequest{Texts: []string{"t"}}, runtimeConfig(srv.URL, "k"), nil, nil)
	if err != nil {
		t.Fatal(err)
	}
	calls := srv.Calls()
	if len(got) != 1 || len(calls) != 1 || calls[0].Path != "/hf-inference/models/BAAI/bge-m3" {
		t.Fatalf("got %+v, calls %+v", got, calls)
	}
	decodedEqual(t, "hosted body", calls[0].Body, []byte(`{"inputs":["t"]}`))
	if !reflect.DeepEqual(calls[0].Authorization, []string{"Bearer k"}) {
		t.Fatalf("Authorization = %q", calls[0].Authorization)
	}
}

// E5: an empty instance base_url with a jina-v4 name stays on the hosted
// path, even when the driver's own URL map points at a listed runtime.
func TestHFRuntimeEmptyInstanceURLTakesHostedPath(t *testing.T) {
	srv := newRuntimeServer(t, answerVectors(4, nil))
	runtimeTest(t, srv)
	_, err := embedOnce(t, newHFDriver(srv.URL), "jinaai/jina-embeddings-v4", EmbedRequest{Texts: []string{"t"}}, runtimeConfig("", ""), nil, nil)
	if err == nil || !strings.Contains(err.Error(), "api key is required") {
		t.Fatalf("err = %v, want api key is required", err)
	}
	if calls := srv.Calls(); len(calls) != 0 {
		t.Fatalf("calls = %+v", calls)
	}
}

// E6: the jina_v4_retrieval profile selects the runtime for any model name;
// an unknown name's vectors are checked for one uniform size.
func TestHFRuntimeProfileSelectsRuntime(t *testing.T) {
	srv := newRuntimeServer(t, answerVectors(4, nil))
	runtimeTest(t, srv)
	cfg := runtimeConfig(srv.URL, "")
	cfg.Profile = strPtr(" Jina_V4_Retrieval ")
	got, err := embedOnce(t, newHFDriver("https://router.example/v1"), "acme/unknown-embedder", EmbedRequest{Texts: []string{"a", "b"}}, cfg, nil, nil)
	if err != nil {
		t.Fatal(err)
	}
	calls := srv.Calls()
	if len(got) != 2 || len(calls) != 1 || calls[0].Path != "/embed" {
		t.Fatalf("got %d vectors, calls %+v", len(got), calls)
	}
	decodedEqual(t, "request", calls[0].Body, []byte(`{"model":"acme/unknown-embedder","inputs":["a","b"],"mode":"passage","task":"retrieval"}`))
}

// E7: a profile without a base_url is the vendored client's refusal, never sent.
func TestHFRuntimeProfileWithoutURLIsRefused(t *testing.T) {
	runtimeTest(t)
	t.Setenv(common.EnvAllowAnyHost, "true")
	srv := newRuntimeServer(t, answerVectors(4, nil))
	cfg := runtimeConfig("", "k")
	cfg.Profile = strPtr("jina_v4_retrieval")
	_, err := embedOnce(t, newHFDriver(srv.URL), "acme/unknown-embedder", EmbedRequest{Texts: []string{"t"}}, cfg, nil, nil)
	if err == nil || err.Error() != "HuggingFace runtime URL cannot be empty when using the Jina retrieval profile." {
		t.Fatalf("err = %v", err)
	}
	if calls := srv.Calls(); len(calls) != 0 {
		t.Fatalf("calls = %+v", calls)
	}
}

// E8: the "___" suffix is cut from the model sent.
func TestHFRuntimeCutsFactorySuffix(t *testing.T) {
	srv := newRuntimeServer(t, answerVectors(4, nil))
	runtimeTest(t, srv)
	if _, err := embedOnce(t, newHFDriver("https://router.example/v1"), "jinaai/jina-embeddings-v4___HuggingFace", EmbedRequest{Texts: []string{"t"}}, runtimeConfig(srv.URL, ""), nil, nil); err != nil {
		t.Fatal(err)
	}
	calls := srv.Calls()
	if len(calls) != 1 {
		t.Fatalf("calls = %+v", calls)
	}
	decodedEqual(t, "request", calls[0].Body, []byte(`{"model":"jinaai/jina-embeddings-v4","inputs":["t"],"mode":"passage","task":"retrieval"}`))
}

// E10: RuntimeModelName decides the predicate and is the model sent.
func TestHFRuntimeRuntimeModelNameWins(t *testing.T) {
	srv := newRuntimeServer(t, answerVectors(4, nil))
	runtimeTest(t, srv)
	cfg := runtimeConfig(srv.URL, "")
	cfg.RuntimeModelName = strPtr("jinaai/jina-embeddings-v4")
	if _, err := embedOnce(t, newHFDriver("https://router.example/v1"), "acme/row-name", EmbedRequest{Texts: []string{"t"}}, cfg, nil, nil); err != nil {
		t.Fatal(err)
	}
	calls := srv.Calls()
	if len(calls) != 1 {
		t.Fatalf("calls = %+v", calls)
	}
	decodedEqual(t, "request", calls[0].Body, []byte(`{"model":"jinaai/jina-embeddings-v4","inputs":["t"],"mode":"passage","task":"retrieval"}`))
}

// E11: with fork mode off, and with fork mode never decided, a jina-v4 row
// with a base_url stays on the hosted path.
func TestHFRuntimeNeedsForkModeDecidedOn(t *testing.T) {
	if forkmode.On() || !forkmode.Enabled() {
		t.Fatalf("precondition: fork mode must be unset at the start of this test (On=%v Enabled=%v); a test leaked its mode", forkmode.On(), forkmode.Enabled())
	}
	srv := newRuntimeServer(t, answerVectors(4, nil))
	t.Setenv(common.EnvAllowAnyHost, "")
	withCatalog(t, false)
	t.Cleanup(SetRuntimeEndpoints([]string{hostPort(srv.Server)}))
	driver := newHFDriver("https://router.example/v1")
	check := func(label string) {
		_, err := embedOnce(t, driver, "jinaai/jina-embeddings-v4", EmbedRequest{Texts: []string{"t"}}, runtimeConfig(srv.URL, ""), nil, nil)
		if err == nil || !strings.Contains(err.Error(), "api key is required") {
			t.Fatalf("%s: err = %v, want the hosted path's api key is required", label, err)
		}
	}
	check("unset")
	restore := forkmode.Set(false)
	check("off")
	restore()
	if calls := srv.Calls(); len(calls) != 0 {
		t.Fatalf("calls = %+v", calls)
	}
}

// E13a/E13b: a nil APIConfig or a nil BaseURL reads as empty: the hosted
// path's key error, no panic.
func TestHFRuntimeNilConfigTakesHostedPath(t *testing.T) {
	runtimeTest(t)
	driver := newHFDriver("https://router.example/v1")
	for name, cfg := range map[string]*APIConfig{"E13a nil config": nil, "E13b nil base url": {ApiKey: strPtr("")}} {
		_, err := embedOnce(t, driver, "jinaai/jina-embeddings-v4", EmbedRequest{Texts: []string{"t"}}, cfg, nil, nil)
		if err == nil || !strings.Contains(err.Error(), "api key is required") {
			t.Fatalf("%s: err = %v", name, err)
		}
	}
}

// E13c: a nil ApiKey on the runtime branch sends without Authorization.
func TestHFRuntimeNilKeySendsNoAuthorization(t *testing.T) {
	srv := newRuntimeServer(t, answerVectors(4, nil))
	runtimeTest(t, srv)
	if _, err := embedOnce(t, newHFDriver("https://router.example/v1"), "jinaai/jina-embeddings-v4", EmbedRequest{Texts: []string{"t"}}, &APIConfig{BaseURL: strPtr(srv.URL)}, nil, nil); err != nil {
		t.Fatal(err)
	}
	if calls := srv.Calls(); len(calls) != 1 || len(calls[0].Authorization) != 0 {
		t.Fatalf("calls = %+v", calls)
	}
}

// S1: a vector count other than the input count is an error.
func TestHFRuntimeRefusesWrongCount(t *testing.T) {
	srv := newRuntimeServer(t, answerJSON(http.StatusOK, map[string]any{"data": [][]float64{{1, 2}}}))
	runtimeTest(t, srv)
	_, err := embedOnce(t, newHFDriver("https://router.example/v1"), "acme/unknown-embedder", EmbedRequest{Texts: []string{"a", "b"}}, profiled(srv.URL), nil, nil)
	if err == nil || !strings.Contains(err.Error(), "1 vectors for 2 inputs") {
		t.Fatalf("err = %v", err)
	}
}

func profiled(baseURL string) *APIConfig {
	cfg := runtimeConfig(baseURL, "")
	cfg.Profile = strPtr("jina_v4_retrieval")
	return cfg
}

// S2: jina-v4 vectors of 1024 are refused against the catalog's 2048.
func TestHFRuntimeRefusesCatalogDimensionMismatch(t *testing.T) {
	srv := newRuntimeServer(t, answerVectors(1024, nil))
	runtimeTest(t, srv)
	withCatalog(t, true)
	_, err := embedOnce(t, newHFDriver("https://router.example/v1"), "jinaai/jina-embeddings-v4", EmbedRequest{Texts: []string{"t"}}, runtimeConfig(srv.URL, ""), nil, nil)
	if err == nil || !strings.Contains(err.Error(), "has 1024 dimensions, want 2048") {
		t.Fatalf("err = %v", err)
	}
}

// S3: ragged vectors of an unknown model are refused.
func TestHFRuntimeRefusesRaggedVectors(t *testing.T) {
	srv := newRuntimeServer(t, answerJSON(http.StatusOK, map[string]any{"data": [][]float64{{1, 2, 3}, {1, 2}}}))
	runtimeTest(t, srv)
	_, err := embedOnce(t, newHFDriver("https://router.example/v1"), "acme/unknown-embedder", EmbedRequest{Texts: []string{"a", "b"}}, profiled(srv.URL), nil, nil)
	if err == nil || !strings.Contains(err.Error(), "vector 1 has 2 dimensions, want 3") {
		t.Fatalf("err = %v", err)
	}
}

// S4: an explicit EmbeddingConfig.Dimension wins over the catalog.
func TestHFRuntimeRefusesConfiguredDimensionMismatch(t *testing.T) {
	srv := newRuntimeServer(t, answerVectors(2048, nil))
	runtimeTest(t, srv)
	withCatalog(t, true)
	_, err := embedOnce(t, newHFDriver("https://router.example/v1"), "jinaai/jina-embeddings-v4", EmbedRequest{Texts: []string{"t"}}, runtimeConfig(srv.URL, ""), &EmbeddingConfig{Dimension: 1024}, nil)
	if err == nil || !strings.Contains(err.Error(), "has 2048 dimensions, want 1024") {
		t.Fatalf("err = %v", err)
	}
}

// S5: a non-200 answer is an *APIStatusError with its status and body.
func TestHFRuntimeStatusError(t *testing.T) {
	srv := newRuntimeServer(t, func(w http.ResponseWriter, _ *http.Request, _ []byte) {
		w.WriteHeader(http.StatusBadRequest)
		_, _ = w.Write([]byte(`{"detail":"Model mismatch"}`))
	})
	runtimeTest(t, srv)
	_, err := embedOnce(t, newHFDriver("https://router.example/v1"), "jinaai/jina-embeddings-v4", EmbedRequest{Texts: []string{"t"}}, runtimeConfig(srv.URL, ""), nil, nil)
	var status *APIStatusError
	if !errors.As(err, &status) || status.Status != http.StatusBadRequest || !strings.Contains(status.Body, "Model mismatch") {
		t.Fatalf("err = %#v", err)
	}
}

// S6: images or URLs are refused before anything is sent (/embed is text-only).
func TestHFRuntimeRefusesImagesAndURLs(t *testing.T) {
	srv := newRuntimeServer(t, answerVectors(4, nil))
	runtimeTest(t, srv)
	for name, req := range map[string]EmbedRequest{
		"images": {Texts: []string{"t"}, Images: [][]byte{{1}}},
		"urls":   {Texts: []string{"t"}, Urls: []string{"http://img"}},
	} {
		if _, err := embedOnce(t, newHFDriver("https://router.example/v1"), "jinaai/jina-embeddings-v4", req, runtimeConfig(srv.URL, ""), nil, nil); err == nil || !strings.Contains(err.Error(), "text only") {
			t.Fatalf("%s: err = %v", name, err)
		}
	}
	if calls := srv.Calls(); len(calls) != 0 {
		t.Fatalf("calls = %+v", calls)
	}
}

// S7 (cell 2; cells 1, 3, 4 are golden cases): a usage object with only
// prompt_tokens counts them.
func TestHFRuntimeUsagePromptTokensOnly(t *testing.T) {
	srv := newRuntimeServer(t, answerVectors(4, map[string]any{"usage": map[string]any{"prompt_tokens": 5}}))
	runtimeTest(t, srv)
	usage := &common.ModelUsage{}
	if _, err := embedOnce(t, newHFDriver("https://router.example/v1"), "acme/unknown-embedder", EmbedRequest{Texts: []string{"t"}}, profiled(srv.URL), nil, usage); err != nil {
		t.Fatal(err)
	}
	if usage.TotalTokens != 5 || usage.InputTokens != 5 {
		t.Fatalf("usage = %+v", usage)
	}
}

// S8: data missing, a string, or a list of non-numbers is an error.
func TestHFRuntimeRefusesMalformedData(t *testing.T) {
	for name, resp := range map[string]any{
		"missing":     map[string]any{"model": "m"},
		"string":      map[string]any{"data": "abc"},
		"non-numbers": map[string]any{"data": [][]string{{"a"}}},
		// encoding/json would decode these as 0 and as an empty vector.
		"null coordinate": map[string]any{"data": []any{[]any{0.5, nil}}},
		"null vector":     map[string]any{"data": []any{nil}},
	} {
		t.Run(name, func(t *testing.T) {
			srv := newRuntimeServer(t, answerJSON(http.StatusOK, resp))
			runtimeTest(t, srv)
			got, err := embedOnce(t, newHFDriver("https://router.example/v1"), "jinaai/jina-embeddings-v4", EmbedRequest{Texts: []string{"t"}}, runtimeConfig(srv.URL, ""), nil, nil)
			if err == nil || got != nil {
				t.Fatalf("got %v, err %v", got, err)
			}
		})
	}
}

// S9: no texts is an empty result without a request.
func TestHFRuntimeEmptyTextsSendsNothing(t *testing.T) {
	srv := newRuntimeServer(t, answerVectors(4, nil))
	runtimeTest(t, srv)
	got, err := embedOnce(t, newHFDriver("https://router.example/v1"), "jinaai/jina-embeddings-v4", EmbedRequest{}, runtimeConfig(srv.URL, ""), nil, nil)
	if err != nil || got == nil || len(got) != 0 {
		t.Fatalf("got %v, err %v", got, err)
	}
	if calls := srv.Calls(); len(calls) != 0 {
		t.Fatalf("calls = %+v", calls)
	}
}

// T1: a listed loopback endpoint is reached with ALLOW_ANY_HOST unset.
func TestHFRuntimeListedEndpointIsReached(t *testing.T) {
	srv := newRuntimeServer(t, answerVectors(4, nil))
	runtimeTest(t, srv)
	if os.Getenv(common.EnvAllowAnyHost) != "" {
		t.Fatal("ALLOW_ANY_HOST must be unset")
	}
	if _, err := embedOnce(t, newHFDriver("https://router.example/v1"), "jinaai/jina-embeddings-v4", EmbedRequest{Texts: []string{"t"}}, runtimeConfig(srv.URL, ""), nil, nil); err != nil {
		t.Fatal(err)
	}
	if calls := srv.Calls(); len(calls) != 1 {
		t.Fatalf("calls = %+v", calls)
	}
}

func requireNonPublic(t *testing.T, label string, err error, srv *runtimeServer) {
	t.Helper()
	if err == nil || !strings.Contains(err.Error(), "non-public address") {
		t.Fatalf("%s: err = %v, want a non-public refusal", label, err)
	}
	if calls := srv.Calls(); len(calls) != 0 {
		t.Fatalf("%s: calls = %+v", label, calls)
	}
}

// T2: the hosted path to a listed endpoint is still refused as non-public.
func TestHFRuntimeListDoesNotExemptHostedPath(t *testing.T) {
	srv := newRuntimeServer(t, answerVectors(4, nil))
	runtimeTest(t, srv)
	_, err := embedOnce(t, newHFDriver("https://router.example/v1"), "BAAI/bge-m3", EmbedRequest{Texts: []string{"t"}}, runtimeConfig(srv.URL, "k"), nil, nil)
	requireNonPublic(t, "hosted", err, srv)
}

// T3: a list naming another endpoint does not exempt this one.
func TestHFRuntimeUnlistedEndpointIsRefused(t *testing.T) {
	srv := newRuntimeServer(t, answerVectors(4, nil))
	runtimeTest(t)
	t.Cleanup(SetRuntimeEndpoints([]string{"model-egress:18080"}))
	_, err := embedOnce(t, newHFDriver("https://router.example/v1"), "jinaai/jina-embeddings-v4", EmbedRequest{Texts: []string{"t"}}, runtimeConfig(srv.URL, ""), nil, nil)
	requireNonPublic(t, "unlisted", err, srv)
}

// T4: a list never set exempts nothing.
func TestHFRuntimeUnsetListExemptsNothing(t *testing.T) {
	srv := newRuntimeServer(t, answerVectors(4, nil))
	runtimeTest(t)
	previous := runtimeEndpoints.Swap(nil)
	t.Cleanup(func() { runtimeEndpoints.Store(previous) })
	_, err := embedOnce(t, newHFDriver("https://router.example/v1"), "jinaai/jina-embeddings-v4", EmbedRequest{Texts: []string{"t"}}, runtimeConfig(srv.URL, ""), nil, nil)
	requireNonPublic(t, "unset", err, srv)
}

// T5: the same host on another port is not listed.
func TestHFRuntimeOtherPortIsRefused(t *testing.T) {
	listed := newRuntimeServer(t, answerVectors(4, nil))
	other := newRuntimeServer(t, answerVectors(4, nil))
	runtimeTest(t, listed)
	_, err := embedOnce(t, newHFDriver("https://router.example/v1"), "jinaai/jina-embeddings-v4", EmbedRequest{Texts: []string{"t"}}, runtimeConfig(other.URL, ""), nil, nil)
	requireNonPublic(t, "other port", err, other)
}

// T6: the URL host is case-folded and loses one trailing dot before the list
// is consulted. The client dials the test listener for any host name.
func TestHFRuntimeKeyFoldsCaseAndTrailingDot(t *testing.T) {
	srv := newRuntimeServer(t, answerVectors(4, nil))
	runtimeTest(t)
	_, port, _ := net.SplitHostPort(hostPort(srv.Server))
	t.Cleanup(SetRuntimeEndpoints([]string{net.JoinHostPort("localhost", port)}))
	previousLookup := common.LookupHost
	common.LookupHost = func(string) ([]string, error) { return []string{"127.0.0.1"}, nil }
	t.Cleanup(func() { common.LookupHost = previousLookup })
	dialer := &net.Dialer{}
	base := &http.Transport{DialContext: func(ctx context.Context, network, _ string) (net.Conn, error) {
		return dialer.DialContext(ctx, network, hostPort(srv.Server))
	}}
	previousClient := runtimeClient
	runtimeClient = newRuntimeClient(base)
	t.Cleanup(func() { runtimeClient = previousClient })
	if _, err := embedOnce(t, newHFDriver("https://router.example/v1"), "jinaai/jina-embeddings-v4", EmbedRequest{Texts: []string{"t"}}, runtimeConfig("http://LOCALHOST.:"+port, ""), nil, nil); err != nil {
		t.Fatal(err)
	}
	if calls := srv.Calls(); len(calls) != 1 {
		t.Fatalf("calls = %+v", calls)
	}
}

// T7: a redirect is refused, even to another listed endpoint.
func TestHFRuntimeRefusesRedirect(t *testing.T) {
	target := newRuntimeServer(t, answerVectors(4, nil))
	first := newRuntimeServer(t, func(w http.ResponseWriter, r *http.Request, _ []byte) {
		http.Redirect(w, r, target.URL+"/embed", http.StatusFound)
	})
	runtimeTest(t, first, target)
	_, err := embedOnce(t, newHFDriver("https://router.example/v1"), "jinaai/jina-embeddings-v4", EmbedRequest{Texts: []string{"t"}}, runtimeConfig(first.URL, ""), nil, nil)
	if err == nil || !strings.Contains(err.Error(), "embedding runtime redirect refused") {
		t.Fatalf("err = %v", err)
	}
	if calls := target.Calls(); len(calls) != 0 {
		t.Fatalf("redirect target calls = %+v", calls)
	}
}

// T8: the key function's default ports and its zone refusal.
func TestHFRuntimeEndpointKey(t *testing.T) {
	for raw, want := range map[string]string{
		"https://H./embed":           "h:443",
		"http://h/embed":             "h:80",
		"http://Model-Egress.:18080": "model-egress:18080",
		"http://[FE80::1]:1/embed":   "[fe80::1]:1",
		"http://[fe80::1%25eth0]:1/": "",
		"ftp://h/x":                  "",
	} {
		u, err := url.Parse(raw)
		if err != nil {
			t.Fatalf("%s: %v", raw, err)
		}
		got, ok := runtimeEndpointKey(u)
		if ok != (want != "") || got != want {
			t.Fatalf("%s: key %q (ok %v), want %q", raw, got, ok, want)
		}
	}
}

// W1: the EmbeddingModel wrapper batches 20 texts into two driver calls (16
// + 4) and re-indexes them 0..19.
func TestHFRuntimeThroughEmbeddingModelBatches(t *testing.T) {
	srv := newRuntimeServer(t, answerVectors(4, nil))
	runtimeTest(t, srv)
	t.Setenv("TOKENIZER_EMBEDDING_BATCH_SIZE", "")
	name := "jinaai/jina-embeddings-v4"
	model := NewEmbeddingModel(newHFDriver("https://router.example/v1"), &name, runtimeConfig(srv.URL, ""), 0)
	texts := make([]string, 20)
	for i := range texts {
		texts[i] = "text"
	}
	got, err := model.Embed(context.Background(), EmbedRequest{Texts: texts}, nil, nil)
	if err != nil {
		t.Fatal(err)
	}
	if calls := srv.Calls(); len(calls) != 2 {
		t.Fatalf("driver calls = %d, want 2", len(calls))
	}
	if len(got) != 20 {
		t.Fatalf("vectors = %d", len(got))
	}
	for i := range got {
		if got[i].Index != i {
			t.Fatalf("vector %d has index %d", i, got[i].Index)
		}
	}
}
