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
	"reflect"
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
	g, err := New(Attempt{TenantID: testTenant, Collection: testCollection, KBID: "kb1", DocID: "doc1", TaskID: "task1", DocEnabled: true,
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

// testInputLimit is far above the 32-bytes-per-token formula the first version
// bounded the route with, so the pins below fail if a model-derived bound returns.
const testInputLimit = 1 << 20

func stubChat() *ChatModel {
	return &ChatModel{Name: "chat-model", Mode: ChatModeStub, InputLimit: testInputLimit}
}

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
		h := newCacheHarness(t, &ChatModel{Name: "chat-model", Mode: mode, InputLimit: testInputLimit})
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
	cloud := newCacheHarness(t, &ChatModel{Name: "chat-model", Mode: ChatModeCloud, InputLimit: testInputLimit})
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
		"other model, get":     {http.MethodGet, frame("other-model", "s", "u", "{}"), 403},
		"other model, put":     {http.MethodPut, frame("other-model", "s", "u", "{}", "v"), 403},
		"model prefix":         {http.MethodGet, frame("chat-mod", "s", "u", "{}"), 403},
		"truncated":            {http.MethodGet, frame("chat-model", "s", "u", "{}")[:20], 403},
		"too few parts":        {http.MethodGet, frame("chat-model", "s", "u"), 403},
		"put as get":           {http.MethodPut, frame("chat-model", "s", "u", "{}"), 403},
		"get as put":           {http.MethodGet, frame("chat-model", "s", "u", "{}", "v"), 403},
		"trailing bytes":       {http.MethodGet, append(frame("chat-model", "s", "u", "{}"), 0), 403},
		"empty body":           {http.MethodGet, nil, 403},
		"invalid utf-8":        {http.MethodGet, frame("chat-model", "\xff\xfe", "u", "{}"), 403},
		"lone surrogate":       {http.MethodGet, frame("chat-model", "\xed\xa0\x80", "u", "{}"), 403},
		"length beyond body":   {http.MethodGet, append([]byte{0xff, 0xff, 0xff, 0xff}, "chat-model"...), 403},
		"post":                 {http.MethodPost, frame("chat-model", "s", "u", "{}"), 405},
		"delete":               {http.MethodDelete, frame("chat-model", "s", "u", "{}"), 405},
		"body above the cap":   {http.MethodGet, bytes.Repeat([]byte("x"), testInputLimit+16+1), 413},
		"body at the cap":      {http.MethodGet, bytes.Repeat([]byte("x"), testInputLimit+16), 403}, // admitted by size, malformed by shape
		"inputs above the cap": {http.MethodGet, frame("chat-model", strings.Repeat("s", testInputLimit), "u", "{}"), 413},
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
	// The inputs are bounded together on a write too, where the body also holds the answer.
	if status, _ := h.put(t, "chat-model", strings.Repeat("s", testInputLimit), "u", "{}", "v"); status != 413 {
		t.Errorf("put with inputs above the cap = %d, want 413", status)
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
	if len(h.gateway.CacheRefusals()) == 0 {
		t.Fatal("refusals must be counted")
	}
	if err := h.gateway.Refusal(); err != nil {
		t.Fatalf("cache refusals must not be the attempt's first refusal: %v", err)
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

// The fork hashes the raw prompts and caches whatever answer it gets, so the
// route bounds the inputs by the index request cap and the answer by the
// transport limit only: an input far above the old 32-bytes-per-token bound and
// a long answer are both admitted and stored.
func TestLLMCacheAdmitsWhatTheForkCaches(t *testing.T) {
	h := newCacheHarness(t, stubChat())
	if h.gateway.cacheValueLimit != maxRequestBytes {
		t.Fatalf("answer limit %d, want the transport limit %d", h.gateway.cacheValueLimit, maxRequestBytes)
	}
	big := strings.Repeat("c", 300_000) // one chunk longer than any model-derived bound of the old route
	status, answer := h.get(t, "chat-model", big, big, "{}")
	if status != 200 || answer["hit"] != false {
		t.Fatalf("large inputs: get = %d %v", status, answer)
	}
	long := strings.Repeat("é", 2<<20) // 4 MiB answer, over any token-derived bound
	if status, answer := h.put(t, "chat-model", big, big, "{}", long); status != 200 || answer["stored"] != true || h.cache.values["forkllm:stub:"+LLMCacheKey("chat-model", big, big, "{}")] != long {
		t.Fatalf("long answer: put = %d %v", status, answer)
	}
	if refusals := h.gateway.CacheRefusals(); len(refusals) != 0 {
		t.Fatalf("refusals = %v", refusals)
	}
}

// An answer beyond the transport limit is an error: refused with 413, counted
// under its own reason, never stored and never reported as stored.
func TestLLMCacheAnswerBeyondTheTransportLimitIsACountedError(t *testing.T) {
	h := newCacheHarness(t, stubChat())
	h.gateway.cacheValueLimit = 1 << 20
	h.get(t, "chat-model", "s", "big", "{}")
	h.get(t, "chat-model", "s", "fit", "{}")
	status, answer := h.put(t, "chat-model", "s", "big", "{}", strings.Repeat("x", 1<<20+1))
	if status != 413 || answer["stored"] == true || len(h.cache.values) != 0 {
		t.Fatalf("over-limit put = %d %v, store %v", status, answer, h.cache.values)
	}
	if got := h.gateway.CacheRefusals(); !reflect.DeepEqual(got, map[string]int{CacheValueLarge: 1}) {
		t.Fatalf("refusals = %v", got)
	}
	if status, answer := h.put(t, "chat-model", "s", "fit", "{}", strings.Repeat("x", 1<<20)); status != 200 || answer["stored"] != true {
		t.Fatalf("at-limit put = %d %v", status, answer)
	}
	// The limit is in bytes, not characters.
	h.get(t, "chat-model", "s", "bytes", "{}")
	if status, _ := h.put(t, "chat-model", "s", "bytes", "{}", strings.Repeat("é", 1<<19+1)); status != 413 {
		t.Fatalf("a value of %d bytes was admitted under a %d byte limit", 2*(1<<19+1), 1<<20)
	}
}

// Cache failures are counted by reason and never become the attempt's first
// refusal, so a later refusal of another route is the one the task reports.
func TestLLMCacheRefusalsAreCountedApartFromTheFirstRefusal(t *testing.T) {
	h := newCacheHarness(t, stubChat())
	h.get(t, "chat-model", "s", "u", "{}")
	h.get(t, "other-model", "s", "u", "{}")              // the sidecar names a wrong model
	h.put(t, "chat-model", "s", "never-read", "{}", "v") // a write without a miss
	h.call(t, http.MethodGet, frame("chat-model", "s"))  // a malformed frame
	h.call(t, http.MethodPost, frame("chat-model", "s", "u", "{}"))
	h.cache.getErr = errors.New("down")
	h.get(t, "chat-model", "s", "other", "{}")
	want := map[string]int{CacheModel: 1, CacheNoMiss: 1, CacheFrame: 1, CacheMethod: 1, CacheStoreFailed: 1}
	if got := h.gateway.CacheRefusals(); !reflect.DeepEqual(got, want) {
		t.Fatalf("cache refusals = %v, want %v", got, want)
	}
	if refusal := h.gateway.Refusal(); refusal != nil {
		t.Fatalf("a cache failure became the attempt's first refusal: %v", refusal)
	}
	// A refusal of another route is then the first one.
	req, _ := http.NewRequest(http.MethodGet, h.server.URL+"/not-a-route", nil)
	resp, err := h.server.Client().Do(req)
	if err != nil {
		t.Fatal(err)
	}
	resp.Body.Close()
	if refusal := h.gateway.Refusal(); refusal == nil {
		t.Fatal("the refusal of an unknown route must be recorded")
	}
	// The returned map is a copy.
	h.gateway.CacheRefusals()[CacheModel] = 99
	if h.gateway.CacheRefusals()[CacheModel] != 1 {
		t.Fatal("CacheRefusals shares its map")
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
		"no mode":        {Name: "m", InputLimit: 1},
		"unknown mode":   {Name: "m", InputLimit: 1, Mode: "live"},
		"no name":        {InputLimit: 1, Mode: ChatModeStub},
		"no input limit": {Name: "m", Mode: ChatModeStub},
		"negative":       {Name: "m", InputLimit: -1, Mode: ChatModeStub},
	} {
		_, err := New(Attempt{TenantID: testTenant, Collection: testCollection, KBID: "kb1", DocID: "doc1", TaskID: "task1", Chat: chat},
			"http://qdrant.invalid", http.DefaultClient, nil, nil, nil, nil)
		if err == nil {
			t.Errorf("%s: admitted", name)
		}
	}
}
