package forkindex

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
	"strings"
	"sync"
	"testing"
	"time"
)

// frame is the cache route's body: each part with a 4-byte big-endian length.
func frame(parts ...string) []byte {
	var out bytes.Buffer
	for _, part := range parts {
		var size [4]byte
		binary.BigEndian.PutUint32(size[:], uint32(len(part)))
		out.Write(size[:])
		out.WriteString(part)
	}
	return out.Bytes()
}

type memCache struct {
	mu      sync.Mutex
	values  map[string]string
	ttls    map[string]time.Duration
	getErr  error
	setErr  error
	gets    []string
	setKeys []string
}

func newMemCache() *memCache {
	return &memCache{values: map[string]string{}, ttls: map[string]time.Duration{}}
}

func (m *memCache) Get(_ context.Context, key string) (string, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.gets = append(m.gets, key)
	return m.values[key], m.getErr
}

func (m *memCache) Set(_ context.Context, key, value string, ttl time.Duration) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.setErr != nil {
		return m.setErr
	}
	m.values[key], m.ttls[key] = value, ttl
	m.setKeys = append(m.setKeys, key)
	return nil
}

type cacheHarness struct {
	gateway *Gateway
	server  *httptest.Server
	cache   *memCache
	cancel  bool
}

func newCacheHarness(t *testing.T, chat *ChatModel) *cacheHarness {
	t.Helper()
	h := &cacheHarness{cache: newMemCache()}
	g, err := New(Attempt{Collection: testCollection, KBID: "kb1", DocID: "doc1", TaskID: "task1", DocEnabled: true,
		Chunks: []Chunk{{ID: "89ec5e71634ee480"}}, Chat: chat},
		"http://qdrant.invalid", http.DefaultClient, &memState{rows: map[string]StateRow{}}, &memTasks{ids: map[string]*string{}},
		nil, func() bool { return h.cancel })
	if err != nil {
		t.Fatal(err)
	}
	g.LLMCacheGet, g.LLMCacheSet = h.cache.Get, h.cache.Set
	h.gateway = g
	h.server = httptest.NewServer(g)
	t.Cleanup(h.server.Close)
	return h
}

func stubChat() *ChatModel { return &ChatModel{Name: "chat-model", MaxTokens: 100, Mode: ChatModeStub} }

// call sends method /llm_cache with the body and returns the status and the decoded answer.
func (h *cacheHarness) call(t *testing.T, method string, body []byte) (int, map[string]any) {
	t.Helper()
	req, _ := http.NewRequest(method, h.server.URL+"/llm_cache", bytes.NewReader(body))
	resp, err := h.server.Client().Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	raw, _ := io.ReadAll(resp.Body)
	var answer map[string]any
	_ = json.Unmarshal(raw, &answer)
	return resp.StatusCode, answer
}

func (h *cacheHarness) get(t *testing.T, name, system, user, conf string) (int, map[string]any) {
	return h.call(t, http.MethodGet, frame(name, system, user, conf))
}

func (h *cacheHarness) put(t *testing.T, name, system, user, conf, value string) (int, map[string]any) {
	return h.call(t, http.MethodPut, frame(name, system, user, conf, value))
}

// The key is the fork's: the fixture holds keys computed by the vendored
// set_llm_cache/get_llm_cache in the lab image (vision_sidecar/testdata).
func TestLLMCacheKeyMatchesTheFork(t *testing.T) {
	raw, err := os.ReadFile("../../../vision_sidecar/testdata/llm_cache_keys.json")
	if err != nil {
		t.Fatal(err)
	}
	var cases []struct {
		Name    string `json:"name"`
		LLMName string `json:"llm_name"`
		System  string `json:"system"`
		User    string `json:"user"`
		GenConf string `json:"gen_conf"`
		Key     string `json:"key"`
	}
	if err := json.Unmarshal(raw, &cases); err != nil || len(cases) < 8 {
		t.Fatalf("fixture: %d cases, %v", len(cases), err)
	}
	for _, c := range cases {
		if got := LLMCacheKey(c.LLMName, c.System, c.User, c.GenConf); got != c.Key {
			t.Errorf("%s: key = %s, fork key = %s", c.Name, got, c.Key)
		}
	}
	// Non-ASCII inputs and the dict-ordered gen_conf text are in the fixture.
	var nonASCII, reordered bool
	for _, c := range cases {
		nonASCII = nonASCII || strings.ContainsRune(c.System, '你')
		reordered = reordered || strings.HasPrefix(c.GenConf, "{'top_p'")
	}
	if !nonASCII || !reordered {
		t.Fatal("the fixture must cover non-ASCII text and a reordered gen_conf")
	}
}

func TestLLMCacheValueCapFormula(t *testing.T) {
	// 32 bytes per token plus 1 KiB; the fork's 8192 when the model sets no limit.
	for tokens, want := range map[int]int{100: 100*32 + 1024, 8192: 8192*32 + 1024, 0: 8192*32 + 1024, -1: 8192*32 + 1024} {
		if got := LLMCacheValueCap(tokens); got != want {
			t.Errorf("cap(%d) = %d, want %d", tokens, got, want)
		}
	}
}

func TestLLMCacheMissThenPutThenHit(t *testing.T) {
	h := newCacheHarness(t, stubChat())
	status, answer := h.get(t, "chat-model", "sys", "usr", "{'temperature': 0.0}")
	if status != 200 || answer["hit"] != false || answer["value"] != "" {
		t.Fatalf("first get = %d %v", status, answer)
	}
	status, answer = h.put(t, "chat-model", "sys", "usr", "{'temperature': 0.0}", "the answer é")
	if status != 200 || answer["stored"] != true {
		t.Fatalf("put = %d %v", status, answer)
	}
	key := "forkllm:stub:" + LLMCacheKey("chat-model", "sys", "usr", "{'temperature': 0.0}")
	if h.cache.values[key] != "the answer é" || h.cache.ttls[key] != 24*time.Hour || len(h.cache.values) != 1 {
		t.Fatalf("store = %v ttls = %v; want one value under %s with a 24 hour TTL set by Go", h.cache.values, h.cache.ttls, key)
	}
	status, answer = h.get(t, "chat-model", "sys", "usr", "{'temperature': 0.0}")
	if status != 200 || answer["hit"] != true || answer["value"] != "the answer é" {
		t.Fatalf("second get = %d %v", status, answer)
	}
	// Another input is another key: a miss.
	if _, answer = h.get(t, "chat-model", "sys", "usr2", "{'temperature': 0.0}"); answer["hit"] != false {
		t.Fatalf("other user prompt = %v", answer)
	}
}

func TestLLMCacheNamespacesFollowTheChatMode(t *testing.T) {
	for mode, prefix := range map[string]string{ChatModeStub: "forkllm:stub:", ChatModeCloud: "forkllm:cloud:"} {
		h := newCacheHarness(t, &ChatModel{Name: "chat-model", MaxTokens: 100, Mode: mode})
		h.get(t, "chat-model", "s", "u", "{}")
		h.put(t, "chat-model", "s", "u", "{}", "v")
		want := prefix + LLMCacheKey("chat-model", "s", "u", "{}")
		if len(h.cache.values) != 1 || h.cache.values[want] != "v" || len(h.cache.gets) != 1 || h.cache.gets[0] != want {
			t.Errorf("%s: gets %v values %v; want key %s", mode, h.cache.gets, h.cache.values, want)
		}
	}
	// A stub answer never serves a cloud run.
	stub := newMemCache()
	stub.values["forkllm:stub:"+LLMCacheKey("chat-model", "s", "u", "{}")] = "stub answer"
	cloud := newCacheHarness(t, &ChatModel{Name: "chat-model", MaxTokens: 100, Mode: ChatModeCloud})
	cloud.cache.values = stub.values
	if _, answer := cloud.get(t, "chat-model", "s", "u", "{}"); answer["hit"] != false {
		t.Fatalf("a cloud run read the stub namespace: %v", answer)
	}
}

func TestLLMCachePutNeedsAMissOfThisAttempt(t *testing.T) {
	h := newCacheHarness(t, stubChat())
	if status, _ := h.put(t, "chat-model", "s", "u", "{}", "v"); status != 403 || len(h.cache.setKeys) != 0 {
		t.Fatalf("put without a get = %d, writes %v", status, h.cache.setKeys)
	}
	// A hit is not a miss: a key that is already stored cannot be overwritten.
	h.cache.values["forkllm:stub:"+LLMCacheKey("chat-model", "s", "hit", "{}")] = "stored"
	if _, answer := h.get(t, "chat-model", "s", "hit", "{}"); answer["hit"] != true {
		t.Fatal("expected a hit")
	}
	if status, _ := h.put(t, "chat-model", "s", "hit", "{}", "overwrite"); status != 403 || h.cache.values["forkllm:stub:"+LLMCacheKey("chat-model", "s", "hit", "{}")] != "stored" {
		t.Fatalf("put over a hit = %d", status)
	}
	// A miss on one key does not open another.
	h.get(t, "chat-model", "s", "miss", "{}")
	if status, _ := h.put(t, "chat-model", "s", "other", "{}", "v"); status != 403 {
		t.Fatalf("put for a key that never missed = %d", status)
	}
	// The miss is the attempt's own: a second attempt must miss itself.
	second := newCacheHarness(t, stubChat())
	if status, _ := second.put(t, "chat-model", "s", "miss", "{}", "v"); status != 403 {
		t.Fatalf("put admitted by another attempt's miss = %d", status)
	}
	if status, answer := h.put(t, "chat-model", "s", "miss", "{}", "v"); status != 200 || answer["stored"] != true {
		t.Fatalf("put after the miss = %d %v", status, answer)
	}
}

// An empty stored value is a miss (the fork's `if not bin`), so the write that
// regenerates it is admitted.
func TestLLMCacheEmptyStoredValueIsAMiss(t *testing.T) {
	h := newCacheHarness(t, stubChat())
	key := "forkllm:stub:" + LLMCacheKey("chat-model", "s", "u", "{}")
	h.cache.values[key] = ""
	if _, answer := h.get(t, "chat-model", "s", "u", "{}"); answer["hit"] != false || answer["value"] != "" {
		t.Fatalf("get of an empty value = %v", answer)
	}
	if status, answer := h.put(t, "chat-model", "s", "u", "{}", "regenerated"); status != 200 || answer["stored"] != true || h.cache.values[key] != "regenerated" {
		t.Fatalf("put after the empty miss = %d %v", status, answer)
	}
}

func TestLLMCacheRefusals(t *testing.T) {
	h := newCacheHarness(t, stubChat())
	h.get(t, "chat-model", "s", "u", "{}")
	cases := map[string]struct {
		method string
		body   []byte
		want   int
	}{
		"other model, get":   {http.MethodGet, frame("other-model", "s", "u", "{}"), 403},
		"other model, put":   {http.MethodPut, frame("other-model", "s", "u", "{}", "v"), 403},
		"model prefix":       {http.MethodGet, frame("chat-mod", "s", "u", "{}"), 403},
		"truncated":          {http.MethodGet, frame("chat-model", "s", "u", "{}")[:20], 403},
		"too few parts":      {http.MethodGet, frame("chat-model", "s", "u"), 403},
		"put as get":         {http.MethodPut, frame("chat-model", "s", "u", "{}"), 403},
		"get as put":         {http.MethodGet, frame("chat-model", "s", "u", "{}", "v"), 403},
		"trailing bytes":     {http.MethodGet, append(frame("chat-model", "s", "u", "{}"), 0), 403},
		"empty body":         {http.MethodGet, nil, 403},
		"invalid utf-8":      {http.MethodGet, frame("chat-model", "\xff\xfe", "u", "{}"), 403},
		"lone surrogate":     {http.MethodGet, frame("chat-model", "\xed\xa0\x80", "u", "{}"), 403},
		"length beyond body": {http.MethodGet, append([]byte{0xff, 0xff, 0xff, 0xff}, "chat-model"...), 403},
		"post":               {http.MethodPost, frame("chat-model", "s", "u", "{}"), 405},
		"delete":             {http.MethodDelete, frame("chat-model", "s", "u", "{}"), 405},
		"body above the cap": {http.MethodGet, bytes.Repeat([]byte("x"), llmCacheBodyCap(100)+1), 413},
		"body at the cap":    {http.MethodGet, bytes.Repeat([]byte("x"), llmCacheBodyCap(100)), 403}, // admitted by size, malformed by shape
	}
	for name, c := range cases {
		before := len(h.cache.setKeys)
		if status, _ := h.call(t, c.method, c.body); status != c.want {
			t.Errorf("%s: status %d, want %d", name, status, c.want)
		}
		if len(h.cache.setKeys) != before {
			t.Errorf("%s: wrote to the store", name)
		}
	}
	// The inputs never travel in the URL: a query without a body is refused.
	req, _ := http.NewRequest(http.MethodGet, h.server.URL+"/llm_cache?key=0123456789abcdef", nil)
	resp, err := h.server.Client().Do(req)
	if err != nil {
		t.Fatal(err)
	}
	resp.Body.Close()
	if resp.StatusCode != 403 {
		t.Fatalf("query-only get = %d", resp.StatusCode)
	}
	if err := h.gateway.Refusal(); err == nil {
		t.Fatal("refusals must be recorded")
	}
}

func TestLLMCacheRouteIsOnlyForAnAttemptWithAChatModel(t *testing.T) {
	h := newCacheHarness(t, nil)
	if status, _ := h.get(t, "chat-model", "s", "u", "{}"); status != 403 {
		t.Fatalf("get without a chat model = %d", status)
	}
	if status, _ := h.put(t, "chat-model", "s", "u", "{}", "v"); status != 403 || len(h.cache.values) != 0 {
		t.Fatalf("put without a chat model = %d", status)
	}
	// And without the store callbacks.
	h = newCacheHarness(t, stubChat())
	h.gateway.LLMCacheGet, h.gateway.LLMCacheSet = nil, nil
	if status, _ := h.get(t, "chat-model", "s", "u", "{}"); status != 403 {
		t.Fatalf("get without a store = %d", status)
	}
}

func TestLLMCacheValueCapIsASilentNonWrite(t *testing.T) {
	h := newCacheHarness(t, stubChat()) // max_tokens 100: cap 4224
	limit := LLMCacheValueCap(100)
	h.get(t, "chat-model", "s", "big", "{}")
	h.get(t, "chat-model", "s", "fit", "{}")
	if status, answer := h.put(t, "chat-model", "s", "big", "{}", strings.Repeat("x", limit+1)); status != 200 || answer["stored"] != false || len(h.cache.values) != 0 {
		t.Fatalf("over-cap put = %d %v, store %v; want a silent non-write", status, answer, h.cache.values)
	}
	if status, answer := h.put(t, "chat-model", "s", "fit", "{}", strings.Repeat("x", limit)); status != 200 || answer["stored"] != true || len(h.cache.values) != 1 {
		t.Fatalf("at-cap put = %d %v", status, answer)
	}
	// The cap is in bytes: multi-byte text counts its UTF-8 length.
	h.get(t, "chat-model", "s", "bytes", "{}")
	if _, answer := h.put(t, "chat-model", "s", "bytes", "{}", strings.Repeat("é", limit/2+1)); answer["stored"] != false {
		t.Fatalf("a value of %d bytes was stored under a %d byte cap", 2*(limit/2+1), limit)
	}
}

func TestLLMCachePutIsUnderTheMutationFence(t *testing.T) {
	h := newCacheHarness(t, stubChat())
	h.get(t, "chat-model", "s", "u", "{}")
	h.cancel = true
	if status, _ := h.put(t, "chat-model", "s", "u", "{}", "v"); status != 409 || len(h.cache.values) != 0 {
		t.Fatalf("put of a cancelled attempt = %d", status)
	}
	// Reads stay open after cancellation, like the Qdrant reads.
	if status, _ := h.get(t, "chat-model", "s", "u", "{}"); status != 200 {
		t.Fatalf("get of a cancelled attempt = %d", status)
	}
	h.cancel = false
	if err := h.gateway.Stop(context.Background()); err != nil {
		t.Fatal(err)
	}
	if status, _ := h.put(t, "chat-model", "s", "u", "{}", "v"); status != 409 || len(h.cache.values) != 0 {
		t.Fatalf("put of a stopped attempt = %d", status)
	}
}

func TestLLMCacheStoreFailures(t *testing.T) {
	h := newCacheHarness(t, stubChat())
	h.cache.getErr = errors.New("down")
	if status, _ := h.get(t, "chat-model", "s", "u", "{}"); status != 500 {
		t.Fatalf("get with the store down = %d", status)
	}
	// A failed read is no miss, so no write is admitted for it.
	h.cache.getErr = nil
	if status, _ := h.put(t, "chat-model", "s", "u", "{}", "v"); status != 403 {
		t.Fatalf("put after a failed get = %d", status)
	}
	h.get(t, "chat-model", "s", "u", "{}")
	h.cache.setErr = errors.New("down")
	if status, _ := h.put(t, "chat-model", "s", "u", "{}", "v"); status != 500 {
		t.Fatalf("put with the store down = %d", status)
	}
}

// The store is shared across tenants, as in production: another tenant's entry
// is a hit (fork parity); only the attempt's own misses can be written.
func TestLLMCacheReadsOtherTenantsEntries(t *testing.T) {
	h := newCacheHarness(t, stubChat())
	h.cache.values["forkllm:stub:"+LLMCacheKey("chat-model", "s", "shared", "{}")] = "written by another tenant"
	if _, answer := h.get(t, "chat-model", "s", "shared", "{}"); answer["hit"] != true || answer["value"] != "written by another tenant" {
		t.Fatalf("shared entry = %v", answer)
	}
}

func TestNewRefusesAnInvalidChatModel(t *testing.T) {
	for name, chat := range map[string]*ChatModel{
		"no mode":      {Name: "m", MaxTokens: 1},
		"unknown mode": {Name: "m", MaxTokens: 1, Mode: "live"},
		"no name":      {MaxTokens: 1, Mode: ChatModeStub},
		"negative":     {Name: "m", MaxTokens: -1, Mode: ChatModeStub},
	} {
		_, err := New(Attempt{Collection: testCollection, KBID: "kb1", DocID: "doc1", TaskID: "task1", Chat: chat},
			"http://qdrant.invalid", http.DefaultClient, nil, nil, nil, nil)
		if err == nil {
			t.Errorf("%s: admitted", name)
		}
	}
}
