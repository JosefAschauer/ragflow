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

// The fork's jina retrieval runtime behind the HuggingFace driver (fork-owned;
// rebase prompt L66). HuggingFaceModel.Embed calls jinaRuntimeRoot first; when
// it selects the runtime, embedRuntime posts the runtime's /embed contract
// (the vendored HuggingFaceRetrievalRuntimeClient, rag/llm/
// huggingface_retrieval_runtime.py) over runtimeClient. When it does not, the
// hosted router path runs unchanged.

package models

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"strings"
	"sync/atomic"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/forkmode"
)

// jinaRetrievalProfile and jinaRuntimeModels are the vendored
// retrieval_runtime_profile.py's JINA_V4_RETRIEVAL_PROFILE and
// _JINA_V4_RETRIEVAL_MODEL_NAMES.
const jinaRetrievalProfile = "jina_v4_retrieval"

var jinaRuntimeModels = map[string]struct{}{
	"jinaai/jina-embeddings-v4":                {},
	"jinaai/jina-embeddings-v4-vllm-retrieval": {},
}

// runtimeTimeout is the vendored client's DEFAULT_TIMEOUT_SECONDS.
const runtimeTimeout = 120 * time.Second

func stringOf(p *string) string {
	if p == nil {
		return ""
	}
	return *p
}

// runtimeModelName is the name the runtime branch tests and sends: the
// config's RuntimeModelName when set, else the row's model name, cut at the
// first "___" and otherwise raw.
func runtimeModelName(modelName string, cfg *APIConfig) string {
	name := modelName
	if cfg != nil && stringOf(cfg.RuntimeModelName) != "" {
		name = *cfg.RuntimeModelName
	}
	name, _, _ = strings.Cut(name, "___")
	return name
}

// jinaRuntimeRoot is should_use_remote_huggingface_runtime over the instance's
// own base_url (never the driver's catalog default), gated on fork mode
// decided on. use without a root is the vendored client's refusal.
func jinaRuntimeRoot(modelName string, cfg *APIConfig) (root string, use bool, err error) {
	if !forkmode.On() || cfg == nil {
		return "", false, nil
	}
	root = strings.TrimRight(strings.TrimSpace(stringOf(cfg.BaseURL)), "/")
	profile := strings.ToLower(strings.TrimSpace(stringOf(cfg.Profile)))
	name := strings.ToLower(strings.TrimSpace(runtimeModelName(modelName, cfg)))
	_, known := jinaRuntimeModels[name]
	use = profile == jinaRetrievalProfile || (root != "" && known)
	if use && root == "" {
		return "", false, errors.New("HuggingFace runtime URL cannot be empty when using the Jina retrieval profile.")
	}
	return root, use, nil
}

// embedRuntime posts texts to root + "/embed" and checks the answer: one
// vector per text, each of the model's declared size.
func (h *HuggingFaceModel) embedRuntime(ctx context.Context, root, modelName string, request EmbedRequest, apiConfig *APIConfig, embeddingConfig *EmbeddingConfig, modelUsage *common.ModelUsage) ([]EmbeddingData, error) {
	if len(request.Images) > 0 || len(request.Urls) > 0 {
		return nil, errors.New("HuggingFace runtime /embed takes text only")
	}
	if len(request.Texts) == 0 {
		return []EmbeddingData{}, nil
	}
	name := runtimeModelName(modelName, apiConfig)
	mode := "passage"
	if request.Query {
		mode = "query"
	}
	payload, err := json.Marshal(map[string]any{"model": name, "inputs": request.Texts, "mode": mode, "task": "retrieval"})
	if err != nil {
		return nil, err
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, root+"/embed", bytes.NewReader(payload))
	if err != nil {
		return nil, err
	}
	req.Header.Set("Content-Type", "application/json")
	if key := stringOf(apiConfig.ApiKey); key != "" && key != "x" {
		req.Header.Set("Authorization", "Bearer "+key)
	}
	resp, err := runtimeClient.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(resp.Body)
	if err != nil {
		return nil, err
	}
	if resp.StatusCode != http.StatusOK {
		return nil, &APIStatusError{Status: resp.StatusCode, Body: string(body)}
	}

	var parsed struct {
		Data            json.RawMessage `json:"data"`
		Usage           json.RawMessage `json:"usage"`
		PromptEvalCount json.RawMessage `json:"prompt_eval_count"`
	}
	if err := json.Unmarshal(body, &parsed); err != nil {
		return nil, fmt.Errorf("HuggingFace runtime /embed: unexpected response: %w", err)
	}
	if len(parsed.Data) == 0 || string(parsed.Data) == "null" {
		return nil, errors.New("HuggingFace runtime /embed: response has no data")
	}
	// Pointers, because encoding/json decodes a JSON null into a float64 as 0
	// and into a slice as nil; both are refused here.
	var raw [][]*float64
	if err := json.Unmarshal(parsed.Data, &raw); err != nil {
		return nil, fmt.Errorf("HuggingFace runtime /embed: data is not a list of vectors: %w", err)
	}
	vectors := make([][]float64, len(raw))
	for i, rawVector := range raw {
		if rawVector == nil {
			return nil, fmt.Errorf("HuggingFace runtime /embed: vector %d is null", i)
		}
		vector := make([]float64, len(rawVector))
		for j, value := range rawVector {
			if value == nil {
				return nil, fmt.Errorf("HuggingFace runtime /embed: vector %d has a null at %d", i, j)
			}
			vector[j] = *value
		}
		vectors[i] = vector
	}
	if len(vectors) != len(request.Texts) {
		return nil, fmt.Errorf("HuggingFace runtime /embed: %d vectors for %d inputs", len(vectors), len(request.Texts))
	}
	want := 0
	if embeddingConfig != nil && embeddingConfig.Dimension > 0 {
		want = embeddingConfig.Dimension
	} else if pm := GetProviderManager(); pm != nil {
		if m := pm.GetModelByNameOrAlias(name); m != nil && m.MaxDimension != nil {
			want = *m.MaxDimension
		}
	}
	if want == 0 && len(vectors) > 0 {
		want = len(vectors[0])
	}
	for i, vector := range vectors {
		if len(vector) != want {
			return nil, fmt.Errorf("HuggingFace runtime /embed: vector %d has %d dimensions, want %d", i, len(vector), want)
		}
	}

	usage, err := runtimeUsage(parsed.Usage, parsed.PromptEvalCount)
	if err != nil {
		return nil, err
	}
	recordResponseUsage(modelUsage, "", usage, "embedding")

	out := make([]EmbeddingData, len(vectors))
	for i, vector := range vectors {
		out[i] = EmbeddingData{Index: i, Embedding: vector}
	}
	return out, nil
}

// runtimeUsage follows the vendored usage_tokens branch for branch: a usage
// object gives total_tokens, else prompt_tokens, else 0, and the top-level
// prompt_eval_count is then never read; without a usage object the top-level
// prompt_eval_count counts.
func runtimeUsage(usageRaw, promptEvalCount json.RawMessage) (*TokenUsage, error) {
	trimmed := bytes.TrimSpace(usageRaw)
	if len(trimmed) > 0 && trimmed[0] == '{' {
		var usage struct {
			PromptTokens *float64 `json:"prompt_tokens"`
			TotalTokens  *float64 `json:"total_tokens"`
		}
		if err := json.Unmarshal(trimmed, &usage); err != nil {
			return nil, fmt.Errorf("HuggingFace runtime /embed: usage: %w", err)
		}
		prompt := 0
		if usage.PromptTokens != nil {
			prompt = int(*usage.PromptTokens)
		}
		total := 0
		if usage.TotalTokens != nil {
			total = int(*usage.TotalTokens)
		}
		if total == 0 {
			total = prompt
		}
		return &TokenUsage{PromptTokens: prompt, TotalTokens: total}, nil
	}
	count := 0
	if len(promptEvalCount) > 0 && string(promptEvalCount) != "null" {
		var n float64
		if err := json.Unmarshal(promptEvalCount, &n); err != nil {
			return nil, fmt.Errorf("HuggingFace runtime /embed: prompt_eval_count: %w", err)
		}
		count = int(n)
	}
	return &TokenUsage{PromptTokens: count, TotalTokens: count}, nil
}

// runtimeEndpoints is the operator's allow-list of runtime endpoints
// (fork_sidecar.embedding_runtime_endpoints, canonical "host:port" keys),
// installed once at start by SetRuntimeEndpoints. Unset (nil) is empty: no
// endpoint is exempt from the strict SSRF check.
var runtimeEndpoints atomic.Pointer[map[string]struct{}]

// SetRuntimeEndpoints installs the allow-list of jina runtime endpoints, each
// a canonical "host:port" (lowercase host without a trailing dot, decimal
// port; the config parse canonicalises). It returns a func that restores the
// previous list. Tests use the restore; they must not run in parallel with
// tests that embed through the runtime branch.
func SetRuntimeEndpoints(endpoints []string) (restore func()) {
	set := make(map[string]struct{}, len(endpoints))
	for _, endpoint := range endpoints {
		set[endpoint] = struct{}{}
	}
	previous := runtimeEndpoints.Swap(&set)
	return func() { runtimeEndpoints.Store(previous) }
}

func runtimeEndpointListed(key string) bool {
	set := runtimeEndpoints.Load()
	if set == nil {
		return false
	}
	_, ok := (*set)[key]
	return ok
}

// runtimeEndpointKey is the allow-list key of a request URL: the host
// lowercased with one trailing dot removed, and the URL's port, or 80/443 by
// scheme. A host with an IPv6 zone has no key (zone names are case-sensitive),
// nor has an empty host or a port-less URL of another scheme.
func runtimeEndpointKey(u *url.URL) (string, bool) {
	host := u.Hostname()
	if host == "" || strings.Contains(host, "%") {
		return "", false
	}
	host = strings.TrimSuffix(strings.ToLower(host), ".")
	port := u.Port()
	if port == "" {
		switch strings.ToLower(u.Scheme) {
		case "http":
			port = "80"
		case "https":
			port = "443"
		default:
			return "", false
		}
	}
	return net.JoinHostPort(host, port), true
}

// runtimeEndpointTransport checks every request (each redirect hop included)
// before sending: a listed endpoint passes the scheme check only, any other
// URL the strict check the hosted path uses (ALLOW_ANY_HOST honoured).
type runtimeEndpointTransport struct{ base http.RoundTripper }

func (t *runtimeEndpointTransport) RoundTrip(req *http.Request) (*http.Response, error) {
	if key, ok := runtimeEndpointKey(req.URL); ok && runtimeEndpointListed(key) {
		if err := common.AssertURLSchemeSafe(req.URL.String()); err != nil {
			return nil, err
		}
	} else if _, _, err := common.AssertURLSafe(req.URL.String()); err != nil {
		return nil, err
	}
	return t.base.RoundTrip(req)
}

var errRuntimeRedirect = errors.New("embedding runtime redirect refused")

// newRuntimeClient builds the runtime branch's client over base: 120 s per
// call, no redirect followed.
func newRuntimeClient(base http.RoundTripper) *http.Client {
	return &http.Client{
		Timeout:   runtimeTimeout,
		Transport: common.NewProviderLoggingTransport(&runtimeEndpointTransport{base: base}),
		CheckRedirect: func(*http.Request, []*http.Request) error {
			return errRuntimeRedirect
		},
	}
}

// runtimeBaseTransport is a clone of the default transport with the SSRF
// client's pool and handshake settings. Its response-header timeout is not
// set: the client's 120 s timeout bounds the whole call.
func runtimeBaseTransport() http.RoundTripper {
	t, ok := http.DefaultTransport.(*http.Transport)
	if !ok {
		return &http.Transport{Proxy: http.ProxyFromEnvironment}
	}
	clone := t.Clone()
	clone.MaxIdleConns = 100
	clone.MaxIdleConnsPerHost = 10
	clone.IdleConnTimeout = 90 * time.Second
	clone.TLSHandshakeTimeout = 30 * time.Second
	return clone
}

var runtimeClient = newRuntimeClient(runtimeBaseTransport())
