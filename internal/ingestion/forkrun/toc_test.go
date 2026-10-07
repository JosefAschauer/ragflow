package forkrun

import (
	"bytes"
	"context"
	"encoding/binary"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"reflect"
	"strings"
	"sync"
	"testing"
	"time"

	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkindex"
	"ragflow/internal/visioncanonical"
)

// goldenTOCRequest is the index request of a TOC range as the real runner sends
// it, shared with the sidecar's tests like goldenIndexRequest.
const goldenTOCRequest = "../../../vision_sidecar/testdata/go_toc_index_request.json"

const (
	tocChatRef = "chat-model@default@OpenAI-API-Compatible"
	stubURL    = "http://chat-stub:8080"
)

type memLLMCache struct {
	mu     sync.Mutex
	values map[string]string
	ttl    map[string]time.Duration
}

func newMemLLMCache() *memLLMCache {
	return &memLLMCache{values: map[string]string{}, ttl: map[string]time.Duration{}}
}

func (m *memLLMCache) Get(_ context.Context, key string) (string, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.values[key], nil
}

func (m *memLLMCache) Set(_ context.Context, key, value string, ttl time.Duration) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.values[key], m.ttl[key] = value, ttl
	return nil
}

func tocPlan() *visioncanonical.PlanResult {
	plan := twoRanges()
	plan.TOC = true
	return plan
}

func tocStore() *fakeStore {
	return &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1,
		ParserConfig: entity.JSONMap{"toc_extraction": true}}, objects: map[string][]byte{}}
}

func tocInput() Input {
	in := testInput()
	language := "English"
	in.KB.Language = &language
	in.Tenant.LLMID = tocChatRef
	return in
}

func tocRunner(sidecar *fakeSidecar, store *fakeStore, models *fakeModels, cache LLMCache) *Runner {
	runner := testRunner(sidecar, store, &fakePurger{})
	runner.Models = models
	runner.ChatMode, runner.ChatStubURL, runner.LLMCache = "stub", stubURL, cache
	return runner
}

func TestTOCIndexRequestIsWhatTheSidecarReads(t *testing.T) {
	sidecar := &fakeSidecar{plan: tocPlan(), canonical: recordedDocling(t)}
	runner := tocRunner(sidecar, tocStore(), &fakeModels{}, newMemLLMCache())
	if _, err := runner.Run(context.Background(), tocInput(), nil); err != nil {
		t.Fatal(err)
	}
	request := sidecar.requests[0]
	request.GatewayURL = "http://gateway:8080"
	got, err := json.MarshalIndent(request, "", " ")
	if err != nil {
		t.Fatal(err)
	}
	if os.Getenv("FORKRUN_UPDATE_GOLDEN") == "1" {
		if err := os.WriteFile(goldenTOCRequest, append(got, '\n'), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	want, err := os.ReadFile(goldenTOCRequest)
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(append(got, '\n'), want) {
		t.Fatalf("the TOC index request differs from %s (the sidecar's reader is pinned against that file)", goldenTOCRequest)
	}
	var wire struct {
		Chat map[string]any `json:"chat_model_config"`
	}
	if json.Unmarshal(got, &wire) != nil || wire.Chat == nil {
		t.Fatalf("no chat_model_config in %s", got)
	}
	for _, banned := range []string{"id", "api_key", "api_key_payload"} {
		if _, present := wire.Chat[banned]; present {
			t.Fatalf("the chat config carries %s", banned)
		}
	}
}

// Every range of a document with TOC carries the tenant's chat model and may use
// the cache route; the model is resolved once, before the ledger.
func TestRunnerTOCRangesCarryTheChatModel(t *testing.T) {
	for mode, wantBase := range map[string]string{"stub": stubURL, "cloud": "https://api.cloud.example/v1"} {
		cache := newMemLLMCache()
		sidecar := &fakeSidecar{plan: tocPlan(), canonical: recordedDocling(t)}
		models := &fakeModels{}
		runner := tocRunner(sidecar, tocStore(), models, cache)
		runner.ChatMode = mode
		if _, err := runner.Run(context.Background(), tocInput(), nil); err != nil {
			t.Fatalf("%s: %v", mode, err)
		}
		if !reflect.DeepEqual(models.chatAsked, []string{"trial-tenant|" + tocChatRef}) || len(models.asked) != 0 {
			t.Fatalf("%s: chat lookups %v, vision lookups %v; want one chat lookup for llm_id", mode, models.chatAsked, models.asked)
		}
		for i, request := range sidecar.requests {
			chat := request.ChatModelConfig
			if chat == nil || chat.Ref != tocChatRef || chat.LLMName != "chat-model" || chat.APIBase != wantBase || chat.ModelType != "chat" || chat.MaxTokens != 16384 {
				t.Fatalf("%s range %d chat config = %+v", mode, i, chat)
			}
			attempt := sidecar.indexed[i].Chat
			if attempt == nil || attempt.Model != (forkindex.ChatModel{Name: "chat-model", MaxTokens: 16384, Mode: mode}) || attempt.Get == nil || attempt.Set == nil {
				t.Fatalf("%s range %d chat attempt = %+v", mode, i, attempt)
			}
		}
		// The callbacks are the runner's cache.
		attempt := sidecar.indexed[0].Chat
		if err := attempt.Set(context.Background(), "k", "v", time.Hour); err != nil {
			t.Fatal(err)
		}
		if got, _ := attempt.Get(context.Background(), "k"); got != "v" || cache.ttl["k"] != time.Hour {
			t.Fatalf("%s: cache callbacks do not reach the runner's cache", mode)
		}
	}
}

func TestRunnerNonTOCRangesCarryNoChatModel(t *testing.T) {
	sidecar := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}
	models := &fakeModels{}
	runner := tocRunner(sidecar, visionStore(), models, newMemLLMCache())
	if _, err := runner.Run(context.Background(), testInput(), nil); err != nil {
		t.Fatal(err)
	}
	for i, request := range sidecar.requests {
		raw, _ := json.Marshal(request)
		if request.ChatModelConfig != nil || sidecar.indexed[i].Chat != nil || !bytes.Contains(raw, []byte(`"chat_model_config":null`)) {
			t.Fatalf("range %d carries a chat model: %+v / %+v", i, request.ChatModelConfig, sidecar.indexed[i].Chat)
		}
	}
	if len(models.chatAsked) != 0 {
		t.Fatalf("a document without TOC resolved the chat model: %v", models.chatAsked)
	}
}

// TOC stays refused for execution: a plan that names the stage in Refused ends
// the run before any resolution or index call, whatever its toc flag says.
func TestRunnerStillRefusesTOCByName(t *testing.T) {
	plan := tocPlan()
	plan.Refused = []string{"toc"}
	sidecar := &fakeSidecar{plan: plan, canonical: recordedDocling(t)}
	models := &fakeModels{}
	store := tocStore()
	_, err := tocRunner(sidecar, store, models, newMemLLMCache()).Run(context.Background(), tocInput(), nil)
	if !errors.Is(err, ErrNotAdmitted) || !strings.Contains(err.Error(), "toc") || len(sidecar.requests) != 0 || len(models.chatAsked) != 0 || len(store.ledger) != 0 {
		t.Fatalf("err = %v, index calls = %d, chat lookups = %v, ledger = %d", err, len(sidecar.requests), models.chatAsked, len(store.ledger))
	}
}

// The chat model is resolved before the ledger is written: each failure ends the
// run with nothing written and no sidecar work.
func TestRunnerRefusesTOCBeforeTheLedger(t *testing.T) {
	other := visioncanonical.ChatModelConfig{Ref: "other@default@OpenAI-API-Compatible", ModelType: "chat", APIBase: "https://x/v1"}
	embedding := visioncanonical.ChatModelConfig{Ref: tocChatRef, ModelType: "embedding", APIBase: "https://x/v1"}
	noBase := visioncanonical.ChatModelConfig{Ref: tocChatRef, ModelType: "chat", LLMName: "m"}
	cases := map[string]struct {
		models *fakeModels
		mode   string
		stub   string
		cache  LLMCache
		llmID  string
		want   error
	}{
		"resolver refusal":       {&fakeModels{chatErr: ErrChatLegacyModel}, "stub", stubURL, newMemLLMCache(), tocChatRef, ErrChatLegacyModel},
		"other model":            {&fakeModels{chat: &other}, "stub", stubURL, newMemLLMCache(), tocChatRef, nil},
		"wrong model type":       {&fakeModels{chat: &embedding}, "stub", stubURL, newMemLLMCache(), tocChatRef, nil},
		"stub without a url":     {&fakeModels{}, "stub", "", newMemLLMCache(), tocChatRef, nil},
		"stub url not http":      {&fakeModels{}, "stub", "https://stub", newMemLLMCache(), tocChatRef, nil},
		"cloud without base url": {&fakeModels{chat: &noBase}, "cloud", stubURL, newMemLLMCache(), tocChatRef, nil},
		"unknown mode":           {&fakeModels{}, "live", stubURL, newMemLLMCache(), tocChatRef, nil},
		"no mode":                {&fakeModels{}, "", stubURL, newMemLLMCache(), tocChatRef, nil},
		"no cache":               {&fakeModels{}, "stub", stubURL, nil, tocChatRef, nil},
	}
	for name, c := range cases {
		store := tocStore()
		sidecar := &fakeSidecar{plan: tocPlan(), canonical: recordedDocling(t)}
		runner := tocRunner(sidecar, store, c.models, c.cache)
		runner.ChatMode, runner.ChatStubURL = c.mode, c.stub
		in := tocInput()
		in.Tenant.LLMID = c.llmID
		_, err := runner.Run(context.Background(), in, nil)
		if err == nil || (c.want != nil && !errors.Is(err, c.want)) || len(store.ledger) != 0 || len(sidecar.canonCall) != 0 || len(sidecar.requests) != 0 {
			t.Errorf("%s: err = %v, ledger = %d, canonical = %d, index = %d; want a refusal before any work", name, err, len(store.ledger), len(sidecar.canonCall), len(sidecar.requests))
		}
	}
}

func TestChatEndpointAppliesTheChatMode(t *testing.T) {
	cloud := visioncanonical.ChatModelConfig{Ref: "r", LLMName: "m", APIBase: "https://api.cloud.example/v1"}
	got, err := ChatEndpoint(cloud, "stub", "http://chat-stub:8080")
	if err != nil || got.APIBase != "http://chat-stub:8080" || got.LLMName != "m" || got.Ref != "r" {
		t.Fatalf("stub = %+v, %v; want the stub URL and the tenant's own model name", got, err)
	}
	got, err = ChatEndpoint(cloud, "cloud", "")
	if err != nil || got.APIBase != "https://api.cloud.example/v1" {
		t.Fatalf("cloud = %+v, %v; want the resolved https base_url kept", got, err)
	}
	if got, err = ChatEndpoint(visioncanonical.ChatModelConfig{APIBase: "http://llm.local:11434/v1"}, "cloud", ""); err != nil || got.APIBase != "http://llm.local:11434/v1" {
		t.Fatalf("cloud http = %+v, %v", got, err)
	}
	for name, c := range map[string]struct{ base, mode, stub string }{
		"stub empty url":  {"https://x", "stub", ""},
		"stub https url":  {"https://x", "stub", "https://chat-stub"},
		"stub no host":    {"https://x", "stub", "http://"},
		"stub unparsable": {"https://x", "stub", "http://[::1"},
		"cloud ftp":       {"ftp://x/v1", "cloud", ""},
		"cloud no scheme": {"api.cloud.example/v1", "cloud", ""},
		"cloud empty":     {"", "cloud", ""},
		"cloud file":      {"file:///etc/passwd", "cloud", ""},
		"unknown mode":    {"https://x", "Stub", stubURL},
		"empty mode":      {"https://x", "", stubURL},
	} {
		if _, err := ChatEndpoint(visioncanonical.ChatModelConfig{APIBase: c.base}, c.mode, c.stub); err == nil {
			t.Errorf("%s: admitted", name)
		}
	}
}

// ProcessSidecar carries the chat model to the gateway: the route is bound to
// the attempt's model and namespaced by the chat mode, and the request and
// attempt must agree on having a chat model.
func TestProcessSidecarWiresTheLLMCacheRoute(t *testing.T) {
	p := &ProcessSidecar{QdrantURL: "http://qdrant.invalid", HTTPClient: http.DefaultClient, State: noState{}, Tasks: noTasks{}}
	cache := newMemLLMCache()
	attempt := IndexAttempt{Collection: "ragflow_t1", KBID: "kb1", DocID: "doc1", TaskID: "task1", DocEnabled: true,
		Chunks: []json.RawMessage{json.RawMessage(`{"id":"89ec5e71634ee480"}`)},
		Chat:   &ChatAttempt{Model: forkindex.ChatModel{Name: "chat-model", MaxTokens: 100, Mode: "cloud"}, Get: cache.Get, Set: cache.Set}}
	gateway, err := p.newGateway(attempt, func() bool { return false })
	if err != nil {
		t.Fatal(err)
	}
	server := httptest.NewServer(gateway)
	defer server.Close()
	frame := func(parts ...string) io.Reader {
		var out bytes.Buffer
		for _, part := range parts {
			var size [4]byte
			binary.BigEndian.PutUint32(size[:], uint32(len(part)))
			out.Write(size[:])
			out.WriteString(part)
		}
		return &out
	}
	for _, step := range []struct {
		method string
		parts  []string
	}{{http.MethodGet, []string{"chat-model", "s", "u", "{}"}}, {http.MethodPut, []string{"chat-model", "s", "u", "{}", "answer"}}} {
		req, _ := http.NewRequest(step.method, server.URL+"/llm_cache", frame(step.parts...))
		resp, err := server.Client().Do(req)
		if err != nil || resp.StatusCode != 200 {
			t.Fatalf("%s: %v %v", step.method, resp, err)
		}
		resp.Body.Close()
	}
	key := "forkllm:cloud:" + forkindex.LLMCacheKey("chat-model", "s", "u", "{}")
	if cache.values[key] != "answer" || cache.ttl[key] != forkindex.LLMCacheTTL {
		t.Fatalf("cache = %v, ttl = %v", cache.values, cache.ttl)
	}
	// An attempt without a chat model has no route.
	attempt.Chat = nil
	gateway, err = p.newGateway(attempt, func() bool { return false })
	if err != nil {
		t.Fatal(err)
	}
	if gateway.LLMCacheGet != nil || gateway.LLMCacheSet != nil {
		t.Fatal("an attempt without a chat model got cache callbacks")
	}
	// The request and the attempt disagree.
	chat := &visioncanonical.ChatModelConfig{}
	if _, err := p.Index(context.Background(), visioncanonical.IndexRequest{ChatModelConfig: chat}, IndexAttempt{}); err == nil {
		t.Fatal("a request with a chat model and an attempt without one was admitted")
	}
	if _, err := p.Index(context.Background(), visioncanonical.IndexRequest{}, IndexAttempt{Chat: &ChatAttempt{}}); err == nil {
		t.Fatal("an attempt with a chat model and a request without one was admitted")
	}
}
