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
	"path/filepath"
	"reflect"
	"strings"
	"sync"
	"testing"
	"time"

	"go.uber.org/zap"
	"go.uber.org/zap/zaptest/observer"

	"ragflow/internal/common"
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
	// The plan's chat_llm_id: the documents here set no parser_config.llm_id, so
	// it is the tenant's (P-PARSERS T2 U9: the TOC resolves it).
	plan.TOC, plan.ChatLLMID = true, tocChatRef
	return plan
}

func tocStore() *fakeStore {
	return &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1,
		ParserConfig: entity.JSONMap{"toc_extraction": true}}, objects: map[string][]byte{}, defaults: entity.UserTenant{LLMID: tocChatRef}}
}

func tocInput() Input {
	in := testInput()
	language := "English"
	in.KB.Language = &language
	return in
}

func tocRunner(sidecar *fakeSidecar, store *fakeStore, models *fakeModels, cache LLMCache) *Runner {
	runner := testRunner(sidecar, store, &fakePurger{})
	runner.Models = models
	runner.ChatMode, runner.ChatStubURL, runner.LLMCache = "stub", stubURL, cache
	return runner
}

// keyFile returns the path of a chat key file holding content, or of a file that
// does not exist when present is false.
func keyFile(t *testing.T, content string, present bool) string {
	t.Helper()
	path := filepath.Join(t.TempDir(), "chat-model-api-key")
	if present {
		must(t, os.WriteFile(path, []byte(content), 0o600))
	}
	return path
}

type recordedProgress struct{ steps []string }

func (p *recordedProgress) Total(context.Context, int) {}
func (p *recordedProgress) Step(_ context.Context, name, message string) {
	p.steps = append(p.steps, name+"|"+message)
}

func TestTOCIndexRequestIsWhatTheSidecarReads(t *testing.T) {
	sidecar := &fakeSidecar{plan: tocPlan(), canonical: recordedDocling(t)}
	store := tocStore()
	store.visionGeneration = wireGeneration // the golden's case is at gN, N≠0
	runner := tocRunner(sidecar, store, &fakeModels{}, newMemLLMCache())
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
		runner.ChatKeyFile = keyFile(t, "k-"+mode+"\n", true)
		if _, err := runner.Run(context.Background(), tocInput(), nil); err != nil {
			t.Fatalf("%s: %v", mode, err)
		}
		if !reflect.DeepEqual(models.chatAsked, []string{"trial-tenant|" + tocChatRef}) || len(models.asked) != 0 {
			t.Fatalf("%s: chat lookups %v, vision lookups %v; want one chat lookup for llm_id", mode, models.chatAsked, models.asked)
		}
		for i, request := range sidecar.requests {
			chat := request.ChatModelConfig
			if chat == nil || chat.Ref != tocChatRef || chat.LLMName != "chat-model" || chat.APIBase != wantBase || chat.ModelType != "chat" || chat.MaxTokens != 16384 || chat.Mode != mode {
				t.Fatalf("%s range %d chat config = %+v", mode, i, chat)
			}
			attempt := sidecar.indexed[i].Chat
			if attempt == nil || attempt.Model != (forkindex.ChatModel{Name: "chat-model", Mode: mode, InputLimit: maxIndexRequest}) || attempt.Get == nil || attempt.Set == nil {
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

// A TOC chunk the fork inserted (the result's toc field) is one more chunk of the
// document and no more tokens; a range whose TOC step produced none adds nothing.
// chunk_count of the result stays the canonical rows'.
func TestRunnerCountsTheTOCChunkOfEachRangeThatHasOne(t *testing.T) {
	for name, c := range map[string]struct {
		toc    map[int]bool
		chunks int
	}{
		"no range has a TOC chunk": {map[int]bool{}, 0},
		"the first range":          {map[int]bool{0: true}, 1},
		"the second range":         {map[int]bool{1: true}, 1},
		"both ranges":              {map[int]bool{0: true, 1: true}, 2},
	} {
		t.Run(name, func(t *testing.T) {
			sidecar := &fakeSidecar{plan: tocPlan(), canonical: recordedDocling(t), tocRanges: c.toc}
			progress := &recordedProgress{}
			out, err := tocRunner(sidecar, tocStore(), &fakeModels{}, newMemLLMCache()).Run(context.Background(), tocInput(), progress)
			if err != nil {
				t.Fatal(err)
			}
			canonical := len(sidecar.requests) * len(recordedDocling(t).Chunks)
			if out.ChunkCount != canonical+c.chunks || out.TokenCount != 4*canonical {
				t.Fatalf("counts %d chunks, %d tokens; want the canonical %d chunks plus %d TOC chunks and no tokens for them", out.ChunkCount, out.TokenCount, canonical, c.chunks)
			}
			withTOC := 0
			for _, step := range progress.steps {
				if strings.HasPrefix(step, "index ") && strings.Contains(step, ", TOC chunks: 1") {
					withTOC++
				}
			}
			if withTOC != c.chunks {
				t.Fatalf("%d index steps report a TOC chunk, want %d: %v", withTOC, c.chunks, progress.steps)
			}
		})
	}
	// A document without a chat model never has one, whatever a sidecar says.
	sidecar := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t), tocRanges: map[int]bool{0: true}}
	out, err := tocRunner(sidecar, visionStore(), &fakeModels{}, newMemLLMCache()).Run(context.Background(), testInput(), nil)
	if err != nil || out.ChunkCount != 2*len(recordedDocling(t).Chunks) {
		t.Fatalf("a range without a chat model counted a TOC chunk: %+v, %v", out, err)
	}
}

// The plan names no refusal for TOC: a plan with the flag set and nothing refused
// resolves the chat model and indexes every range; a refusal of any other stage
// still ends the run before any resolution.
func TestRunnerAdmitsTOCWhenThePlanRefusesNothing(t *testing.T) {
	sidecar := &fakeSidecar{plan: tocPlan(), canonical: recordedDocling(t)}
	models := &fakeModels{}
	if _, err := tocRunner(sidecar, tocStore(), models, newMemLLMCache()).Run(context.Background(), tocInput(), nil); err != nil {
		t.Fatal(err)
	}
	if len(sidecar.requests) != 2 || len(models.chatAsked) != 1 {
		t.Fatalf("index calls %d, chat lookups %v", len(sidecar.requests), models.chatAsked)
	}
	plan := tocPlan()
	plan.Refused = []string{"raptor"}
	sidecar = &fakeSidecar{plan: plan, canonical: recordedDocling(t)}
	models = &fakeModels{}
	store := tocStore()
	_, err := tocRunner(sidecar, store, models, newMemLLMCache()).Run(context.Background(), tocInput(), nil)
	if !errors.Is(err, ErrNotAdmitted) || len(sidecar.requests) != 0 || len(models.chatAsked) != 0 || len(store.ledger) != 0 {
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
		runner.ChatKeyFile = keyFile(t, "a-key", true)
		store.defaults.LLMID = c.llmID
		_, err := runner.Run(context.Background(), tocInput(), nil)
		if err == nil || (c.want != nil && !errors.Is(err, c.want)) || len(store.ledger) != 0 || len(sidecar.canonCall) != 0 || len(sidecar.requests) != 0 {
			t.Errorf("%s: err = %v, ledger = %d, canonical = %d, index = %d; want a refusal before any work", name, err, len(store.ledger), len(sidecar.canonCall), len(sidecar.requests))
		}
	}
}

// Cloud mode needs a non-empty chat key in this container before any work: the
// sidecar would otherwise send the document text to the tenant's endpoint with a
// placeholder and lose the TOC silently. Stub mode never reads the file.
func TestRunnerCloudModeRefusesWithoutAChatKeyBeforeAnyWork(t *testing.T) {
	for name, path := range map[string]string{
		"absent":      keyFile(t, "", false),
		"empty":       keyFile(t, "", true),
		"blank":       keyFile(t, " \n\t\n", true),
		"a directory": t.TempDir(),
	} {
		store := tocStore()
		sidecar := &fakeSidecar{plan: tocPlan(), canonical: recordedDocling(t)}
		models := &fakeModels{}
		runner := tocRunner(sidecar, store, models, newMemLLMCache())
		runner.ChatMode, runner.ChatKeyFile = "cloud", path
		_, err := runner.Run(context.Background(), tocInput(), nil)
		if err == nil || !strings.Contains(err.Error(), "chat key file") || len(models.chatAsked) != 0 || len(store.ledger) != 0 ||
			len(sidecar.canonCall) != 0 || len(sidecar.requests) != 0 {
			t.Errorf("%s: err = %v, chat lookups %v, ledger %d, canonical %d, index %d; want a refusal before any work", name, err,
				models.chatAsked, len(store.ledger), len(sidecar.canonCall), len(sidecar.requests))
		}
	}
	// Unset, the key is the secret mount of the ingestor's container (absent here).
	if _, err := func() (*Output, error) {
		runner := tocRunner(&fakeSidecar{plan: tocPlan(), canonical: recordedDocling(t)}, tocStore(), &fakeModels{}, newMemLLMCache())
		runner.ChatMode = "cloud"
		return runner.Run(context.Background(), tocInput(), nil)
	}(); err == nil || !strings.Contains(err.Error(), ChatKeyPath) {
		t.Errorf("unset key file: err = %v, want a refusal naming %s", err, ChatKeyPath)
	}
	// A key makes the same run proceed.
	sidecar := &fakeSidecar{plan: tocPlan(), canonical: recordedDocling(t)}
	runner := tocRunner(sidecar, tocStore(), &fakeModels{}, newMemLLMCache())
	runner.ChatMode, runner.ChatKeyFile = "cloud", keyFile(t, "sk-live", true)
	if _, err := runner.Run(context.Background(), tocInput(), nil); err != nil {
		t.Fatalf("cloud with a key: %v", err)
	}
	// Stub mode never touches the file: a missing one changes nothing.
	sidecar = &fakeSidecar{plan: tocPlan(), canonical: recordedDocling(t)}
	runner = tocRunner(sidecar, tocStore(), &fakeModels{}, newMemLLMCache())
	runner.ChatKeyFile = keyFile(t, "", false)
	if _, err := runner.Run(context.Background(), tocInput(), nil); err != nil {
		t.Fatalf("stub with no key file: %v", err)
	}
}

// The range's LLM cache failures (the sidecar's swallowed errors and the
// gateway's refusals) reach the log and the range's progress event, so an
// acceptance run can read them; a clean TOC range reports a zero count.
func TestRunnerReportsLLMCacheFailures(t *testing.T) {
	core, logs := observer.New(zap.WarnLevel)
	previous := common.Logger
	common.Logger = zap.New(core)
	t.Cleanup(func() { common.Logger = previous })

	indexSteps := func(progress *recordedProgress) []string {
		var out []string
		for _, step := range progress.steps {
			if strings.HasPrefix(step, "index ") {
				out = append(out, step)
			}
		}
		return out
	}
	sidecar := &fakeSidecar{plan: tocPlan(), canonical: recordedDocling(t), cacheErrors: 3,
		cacheRefusals: map[string]int{forkindex.CacheModel: 1, forkindex.CacheValueLarge: 2}}
	progress := &recordedProgress{}
	if _, err := tocRunner(sidecar, tocStore(), &fakeModels{}, newMemLLMCache()).Run(context.Background(), tocInput(), progress); err != nil {
		t.Fatal(err)
	}
	steps := indexSteps(progress)
	if len(steps) != 2 {
		t.Fatalf("index steps = %v", progress.steps)
	}
	for _, step := range steps {
		if !strings.HasSuffix(step, ", LLM cache errors: 3, LLM cache refusals: model_name=1 value_too_large=2") {
			t.Errorf("step %q does not carry the cache failures", step)
		}
	}
	entries := logs.FilterMessage("fork index LLM cache failures").All()
	if len(entries) != 2 {
		t.Fatalf("%d cache warnings, want one per range", len(entries))
	}
	fields := entries[0].ContextMap()
	if id, _ := fields["task_id"].(string); id == "" || fields["doc_id"] != tocInput().Doc.ID || fields["cache_errors"] != int64(3) {
		t.Fatalf("warning fields = %v; want the range task id, the document id and the count", fields)
	}

	// Gateway refusals alone (no sidecar-side error) are logged too.
	logs.TakeAll()
	refused := &fakeSidecar{plan: tocPlan(), canonical: recordedDocling(t), cacheRefusals: map[string]int{forkindex.CacheTooLarge: 1}}
	if _, err := tocRunner(refused, tocStore(), &fakeModels{}, newMemLLMCache()).Run(context.Background(), tocInput(), &recordedProgress{}); err != nil {
		t.Fatal(err)
	}
	if got := logs.FilterMessage("fork index LLM cache failures").Len(); got != 2 {
		t.Fatalf("%d warnings for refusals without errors, want 2", got)
	}

	// And the sidecar's errors alone.
	logs.TakeAll()
	failed := &fakeSidecar{plan: tocPlan(), canonical: recordedDocling(t), cacheErrors: 2}
	if _, err := tocRunner(failed, tocStore(), &fakeModels{}, newMemLLMCache()).Run(context.Background(), tocInput(), &recordedProgress{}); err != nil {
		t.Fatal(err)
	}
	if got := logs.FilterMessage("fork index LLM cache failures").Len(); got != 2 {
		t.Fatalf("%d warnings for errors without refusals, want 2", got)
	}

	// A clean TOC range reports zero and logs nothing.
	logs.TakeAll()
	progress = &recordedProgress{}
	clean := &fakeSidecar{plan: tocPlan(), canonical: recordedDocling(t)}
	if _, err := tocRunner(clean, tocStore(), &fakeModels{}, newMemLLMCache()).Run(context.Background(), tocInput(), progress); err != nil {
		t.Fatal(err)
	}
	for _, step := range indexSteps(progress) {
		if !strings.HasSuffix(step, ", LLM cache errors: 0") {
			t.Errorf("a clean range must report a zero count: %q", step)
		}
	}
	if logs.Len() != 0 {
		t.Fatalf("a clean range logged %v", logs.All())
	}
	// A range without a chat model says nothing about the cache.
	progress = &recordedProgress{}
	plain := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}
	if _, err := tocRunner(plain, visionStore(), &fakeModels{}, newMemLLMCache()).Run(context.Background(), testInput(), progress); err != nil {
		t.Fatal(err)
	}
	if strings.Contains(strings.Join(progress.steps, "\n"), "LLM cache") {
		t.Fatalf("a range without TOC reports the cache: %v", progress.steps)
	}
}

func TestChatEndpointAppliesTheChatMode(t *testing.T) {
	cloud := visioncanonical.ChatModelConfig{Ref: "r", LLMName: "m", APIBase: "https://api.cloud.example/v1"}
	got, err := ChatEndpoint(cloud, "stub", "http://chat-stub:8080")
	if err != nil || got.APIBase != "http://chat-stub:8080" || got.LLMName != "m" || got.Ref != "r" || got.Mode != "stub" {
		t.Fatalf("stub = %+v, %v; want the stub URL and the tenant's own model name", got, err)
	}
	got, err = ChatEndpoint(cloud, "cloud", "")
	if err != nil || got.APIBase != "https://api.cloud.example/v1" || got.Mode != "cloud" {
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
	attempt := IndexAttempt{CurrentGeneration: noSettingsChange, TenantID: "t1", Collection: "ragflow_t1", KBID: "kb1", DocID: "doc1", TaskID: "task1", DocEnabled: true,
		Chunks: []json.RawMessage{json.RawMessage(`{"id":"89ec5e71634ee480"}`)},
		Chat:   &ChatAttempt{Model: forkindex.ChatModel{Name: "chat-model", Mode: "cloud", InputLimit: maxIndexRequest}, Get: cache.Get, Set: cache.Set}}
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
