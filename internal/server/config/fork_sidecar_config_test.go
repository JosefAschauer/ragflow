package config

import (
	"strings"
	"testing"
	"time"

	"github.com/spf13/viper"
)

func parseForkSidecar(t *testing.T, settings map[string]any) ForkSidecarConfig {
	t.Helper()
	v := viper.New()
	for key, value := range settings {
		v.Set(key, value)
	}
	c := &Config{}
	if err := c.parseForkSidecarConfig(v); err != nil {
		t.Fatal(err)
	}
	return c.GetForkSidecarConfig()
}

// The chat endpoint defaults to the stub: nothing reaches the cloud model
// unless the operator sets chat_model: cloud.
func TestForkSidecarChatModelDefaultsToStub(t *testing.T) {
	for name, settings := range map[string]map[string]any{
		"no section":      {},
		"section without": {"fork_sidecar": map[string]any{"python": "/p", "dir": "/d"}},
		"explicit stub":   {"fork_sidecar": map[string]any{"python": "/p", "dir": "/d", "chat_model": "stub"}},
	} {
		if got := parseForkSidecar(t, settings).ChatModel; got != ForkChatModelStub {
			t.Errorf("%s: chat_model = %q, want stub", name, got)
		}
	}
	got := parseForkSidecar(t, map[string]any{"fork_sidecar": map[string]any{"python": "/p", "dir": "/d", "chat_model": "cloud", "chat_stub_url": "http://chat-stub:8080"}})
	if got.ChatModel != ForkChatModelCloud || got.ChatStubURL != "http://chat-stub:8080" || !got.Enabled() {
		t.Fatalf("config = %+v", got)
	}
	if got := parseForkSidecar(t, map[string]any{"fork_sidecar": map[string]any{"python": "/p", "dir": "/d", "chat_model": ""}}); got.ChatModel != "" {
		t.Fatalf("an explicitly empty chat_model must stay empty (and be refused when the runner starts): %q", got.ChatModel)
	}
}

// T3a P1/P2: fork_sidecar.image_model defaults to stub, with or without the
// section, independently of chat_model; any set value is kept as written (the
// constructors refuse all but stub and cloud).
func TestForkSidecarImageModelDefaultsToStub(t *testing.T) {
	for name, settings := range map[string]map[string]any{
		"no section":      {},
		"section without": {"fork_sidecar": map[string]any{"python": "/p", "dir": "/d", "chat_model": "cloud"}},
		"explicit stub":   {"fork_sidecar": map[string]any{"python": "/p", "dir": "/d", "image_model": "stub"}},
	} {
		if got := parseForkSidecar(t, settings).ImageModel; got != ForkChatModelStub {
			t.Errorf("%s: image_model = %q, want stub", name, got)
		}
	}
	for _, value := range []string{"cloud", "bogus", ""} {
		got := parseForkSidecar(t, map[string]any{"fork_sidecar": map[string]any{"python": "/p", "dir": "/d", "image_model": value}})
		if got.ImageModel != value || got.ChatModel != ForkChatModelStub {
			t.Errorf("image_model %q: config image %q chat %q", value, got.ImageModel, got.ChatModel)
		}
	}
}

func parseForkQueryBlock(query any, withPaths bool) (ForkQueryConfig, error) {
	section := map[string]any{"query": query}
	if withPaths {
		section["python"], section["dir"] = "/p", "/d"
	}
	v := viper.New()
	v.Set("fork_sidecar", section)
	c := &Config{}
	err := c.parseForkSidecarConfig(v)
	return c.GetForkSidecarConfig().Query, err
}

// fork_sidecar.query is opt-in, defaults absent keys, and fails start-up on any
// invalid value (plan q1d3 v2 A4).
func TestForkQueryConfig(t *testing.T) {
	if q, err := parseForkQueryBlock(nil, true); err != nil || q.Enabled() {
		t.Fatalf("absent block: %+v %v", q, err)
	}
	q, err := parseForkQueryBlock(map[string]any{"workers": 2, "endpoints": []any{"model-egress:18080"}}, true)
	if err != nil || !q.Enabled() || q.Workers != 2 || q.Queue != 4 || q.Timeout != 600*time.Second ||
		q.StartupBudget != 120*time.Second || q.MaxRSSBytes != 3072<<20 || q.MaxContentLength != 1_000_000_000 ||
		len(q.Endpoints) != 1 || q.Endpoints[0] != (ForkEndpoint{Host: "model-egress", Port: 18080}) {
		t.Fatalf("defaults: %+v %v", q, err)
	}
	q, err = parseForkQueryBlock(map[string]any{"workers": 1, "queue": 0, "startup_budget": "30s", "timeout": "5m",
		"max_rss_mib": 2048, "max_content_length": 1024, "endpoints": []any{"a:1", "b.c:65535"}}, true)
	if err != nil || q.Queue != 0 || q.StartupBudget != 30*time.Second || q.Timeout != 5*time.Minute ||
		q.MaxRSSBytes != 2048<<20 || q.MaxContentLength != 1024 || len(q.Endpoints) != 2 {
		t.Fatalf("explicit: %+v %v", q, err)
	}
	for name, block := range map[string]any{
		"not a mapping":            "x",
		"unknown key":              map[string]any{"wokers": 1},
		"workers a string":         map[string]any{"workers": "1"},
		"workers negative":         map[string]any{"workers": -1},
		"queue negative":           map[string]any{"queue": -1},
		"timeout an integer":       map[string]any{"timeout": 600},
		"timeout garbage":          map[string]any{"timeout": "ten minutes"},
		"timeout zero":             map[string]any{"timeout": "0s"},
		"startup budget negative":  map[string]any{"startup_budget": "-1s"},
		"max_rss_mib zero":         map[string]any{"max_rss_mib": 0},
		"max_content_length zero":  map[string]any{"max_content_length": 0},
		"endpoints a string":       map[string]any{"endpoints": "a:1"},
		"endpoint without port":    map[string]any{"endpoints": []any{"model-egress"}},
		"endpoint upper-case host": map[string]any{"endpoints": []any{"Model-Egress:18080"}},
		"endpoint port zero":       map[string]any{"endpoints": []any{"a:0"}},
		"endpoint port padded":     map[string]any{"endpoints": []any{"a:080"}},
		"endpoint port too large":  map[string]any{"endpoints": []any{"a:65536"}},
		"endpoint twice":           map[string]any{"endpoints": []any{"a:1", "a:1"}},
		"endpoint underscore":      map[string]any{"endpoints": []any{"a_b:1"}},
		"workers without endpoint": map[string]any{"workers": 1},
	} {
		if _, err := parseForkQueryBlock(block, true); err == nil {
			t.Errorf("%s: admitted", name)
		}
	}
	// Workers without the sidecar paths fail too (not a silent fallback to upstream's route).
	if _, err := parseForkQueryBlock(map[string]any{"workers": 1, "endpoints": []any{"a:1"}}, false); err == nil {
		t.Errorf("workers without python/dir admitted")
	}
	// A disabled block needs no paths.
	if _, err := parseForkQueryBlock(map[string]any{"workers": 0}, false); err != nil {
		t.Errorf("disabled block: %v", err)
	}
}

func parseForkAdmitBlock(admit any, withPaths bool) (ForkAdmitConfig, error) {
	section := map[string]any{"admit": admit}
	if withPaths {
		section["python"], section["dir"] = "/p", "/d"
	}
	v := viper.New()
	v.Set("fork_sidecar", section)
	c := &Config{}
	err := c.parseForkSidecarConfig(v)
	return c.GetForkSidecarConfig().Admit, err
}

// fork_sidecar.admit (plan-before-purge v2 §2.2.3, §4.5): an absent block or
// workers 0 admits nothing; a present block defaults absent keys; an invalid
// value fails start-up, as query.
func TestParseForkAdmitConfig(t *testing.T) {
	if got := parseForkSidecar(t, map[string]any{}).Admit; got != (ForkAdmitConfig{}) || got.Enabled() {
		t.Fatalf("no fork_sidecar: %+v", got)
	}
	if a, err := parseForkAdmitBlock(nil, true); err != nil || a != (ForkAdmitConfig{}) || a.Enabled() {
		t.Fatalf("absent block: %+v %v", a, err)
	}
	a, err := parseForkAdmitBlock(map[string]any{}, true)
	if err != nil || !a.Enabled() || a != (ForkAdmitConfig{Workers: defaultForkAdmitWorkers,
		Queue: defaultForkAdmitQueue, StartupBudget: defaultForkAdmitStartupBudget,
		Timeout: defaultForkAdmitTimeout, MaxRSSBytes: defaultForkAdmitMaxRSSMiB << 20}) {
		t.Fatalf("defaults: %+v %v", a, err)
	}
	// The plan's workers and queue defaults.
	if a.Workers != 1 || a.Queue != 8 {
		t.Fatalf("plan defaults: %+v", a)
	}
	// The step 0 sizing (measurements.md M4).
	if a.StartupBudget != 81*time.Second || a.Timeout != 10*time.Second || a.MaxRSSBytes != 2240<<20 {
		t.Fatalf("step 0 sizing: %+v", a)
	}
	a, err = parseForkAdmitBlock(map[string]any{"workers": 2, "queue": 0, "startup_budget": "45s",
		"timeout": "15s", "max_rss_mib": 1024}, true)
	if err != nil || a != (ForkAdmitConfig{Workers: 2, Queue: 0, StartupBudget: 45 * time.Second,
		Timeout: 15 * time.Second, MaxRSSBytes: 1024 << 20}) {
		t.Fatalf("explicit: %+v %v", a, err)
	}
	if a, err = parseForkAdmitBlock(map[string]any{"workers": 0}, true); err != nil || a.Enabled() {
		t.Fatalf("workers 0: %+v %v", a, err)
	}
	for name, block := range map[string]any{
		"not a mapping":           "x",
		"unknown key":             map[string]any{"wokers": 1},
		"endpoints":               map[string]any{"endpoints": []any{"a:1"}},
		"max_content_length":      map[string]any{"max_content_length": 1024},
		"max_rss_bytes":           map[string]any{"max_rss_bytes": 1 << 30},
		"workers a string":        map[string]any{"workers": "1"},
		"workers negative":        map[string]any{"workers": -1},
		"queue negative":          map[string]any{"queue": -1},
		"timeout an integer":      map[string]any{"timeout": 10},
		"timeout zero":            map[string]any{"timeout": "0s"},
		"timeout garbage":         map[string]any{"timeout": "ten seconds"},
		"startup budget negative": map[string]any{"startup_budget": "-1s"},
		"max_rss_mib zero":        map[string]any{"max_rss_mib": 0},
	} {
		if _, err := parseForkAdmitBlock(block, true); err == nil {
			t.Errorf("%s: admitted", name)
		}
	}
	// Workers without the sidecar paths fail start-up, by default or explicitly.
	for name, block := range map[string]any{"default": map[string]any{}, "explicit": map[string]any{"workers": 1}} {
		if _, err := parseForkAdmitBlock(block, false); err == nil {
			t.Errorf("%s workers without python/dir admitted", name)
		}
	}
	if _, err := parseForkAdmitBlock(map[string]any{"workers": 0}, false); err != nil {
		t.Errorf("disabled block: %v", err)
	}
}

func parseForkValidateBlock(validate any, withPaths bool) (ForkValidateConfig, error) {
	section := map[string]any{"validate": validate}
	if withPaths {
		section["python"], section["dir"] = "/p", "/d"
	}
	v := viper.New()
	v.Set("fork_sidecar", section)
	c := &Config{}
	err := c.parseForkSidecarConfig(v)
	return c.GetForkSidecarConfig().Validate, err
}

// fork_sidecar.validate (Gate F plan v2 §F1, F24): an absent block starts no
// validator; a present block defaults absent keys by admit's sizing rule on the
// measured validator; an invalid value fails start-up, as admit.
func TestParseForkValidateConfig(t *testing.T) {
	if v, err := parseForkValidateBlock(nil, true); err != nil || v != (ForkValidateConfig{}) || v.Enabled() {
		t.Fatalf("absent block: %+v %v", v, err)
	}
	v, err := parseForkValidateBlock(map[string]any{}, true)
	if err != nil || v != (ForkValidateConfig{Workers: 1, Queue: 8, StartupBudget: 30 * time.Second,
		Timeout: 10 * time.Second, MaxRSSBytes: 128 << 20}) {
		t.Fatalf("defaults: %+v %v", v, err)
	}
	v, err = parseForkValidateBlock(map[string]any{"workers": 2, "queue": 1, "startup_budget": "45s",
		"timeout": "5s", "max_rss_mib": 256}, true)
	if err != nil || v != (ForkValidateConfig{Workers: 2, Queue: 1, StartupBudget: 45 * time.Second,
		Timeout: 5 * time.Second, MaxRSSBytes: 256 << 20}) {
		t.Fatalf("explicit: %+v %v", v, err)
	}
	for name, block := range map[string]any{
		"not a mapping": "x",
		"unknown key":   map[string]any{"endpoints": []any{"a:1"}},
		"timeout zero":  map[string]any{"timeout": "0s"},
	} {
		if _, err := parseForkValidateBlock(block, true); err == nil {
			t.Errorf("%s: admitted", name)
		}
	}
	if _, err := parseForkValidateBlock(map[string]any{}, false); err == nil {
		t.Error("workers without python/dir admitted")
	}
}

// fork_sidecar.qdrant_text_sparse defaults to production's triple (the running
// fork's service_conf.yaml qdrant section: sparse_model 'token',
// sparse_vocab_size 4294967296, text_index_tokenizer 'multilingual'), whether
// the section or the block is absent; production's values may be spelled out;
// an unknown key, a wrong type or any other value fails start-up (the sidecar
// admits only these).
func TestForkQdrantTextSparseConfig(t *testing.T) {
	production := ForkQdrantTextSparse{SparseModel: "token", SparseVocabSize: 4294967296, TextIndexTokenizer: "multilingual"}
	for name, settings := range map[string]map[string]any{
		"no section": {},
		"no block":   {"fork_sidecar": map[string]any{"python": "/p", "dir": "/d"}},
		"empty block": {"fork_sidecar": map[string]any{"python": "/p", "dir": "/d",
			"qdrant_text_sparse": map[string]any{}}},
		"spelled out": {"fork_sidecar": map[string]any{"python": "/p", "dir": "/d",
			"qdrant_text_sparse": map[string]any{"sparse_model": "token", "sparse_vocab_size": 4294967296, "text_index_tokenizer": "multilingual"}}},
	} {
		if got := parseForkSidecar(t, settings).QdrantTextSparse; got != production {
			t.Errorf("%s: %+v, want %+v", name, got, production)
		}
	}
	for name, block := range map[string]any{
		"not a mapping":   "token",
		"unknown key":     map[string]any{"sparse_modle": "token"},
		"model not text":  map[string]any{"sparse_model": 1},
		"size not int":    map[string]any{"sparse_vocab_size": "4294967296"},
		"size zero":       map[string]any{"sparse_vocab_size": 0},
		"tokenizer bool":  map[string]any{"text_index_tokenizer": true},
		"size float text": map[string]any{"sparse_vocab_size": 4294967296.0},
		"other model":     map[string]any{"sparse_model": "builtin"},
		"model empty":     map[string]any{"sparse_model": ""},
		"model cased":     map[string]any{"sparse_model": "Token"},
		"other size":      map[string]any{"sparse_vocab_size": 1024},
		"size 2**32+1":    map[string]any{"sparse_vocab_size": 4294967297},
		"other tokenizer": map[string]any{"text_index_tokenizer": "word"},
		"tokenizer cased": map[string]any{"text_index_tokenizer": "Multilingual"},
	} {
		v := viper.New()
		v.Set("fork_sidecar", map[string]any{"python": "/p", "dir": "/d", "qdrant_text_sparse": block})
		if err := (&Config{}).parseForkSidecarConfig(v); err == nil {
			t.Errorf("%s: accepted", name)
		}
	}
}

func parseForkAnswerBlock(answer any, withPaths, withQuery bool) (ForkAnswerConfig, error) {
	section := map[string]any{"answer": answer}
	if withPaths {
		section["python"], section["dir"] = "/p", "/d"
	}
	if withQuery {
		section["query"] = map[string]any{"workers": 1, "endpoints": []any{"model-egress:18080"}}
	}
	v := viper.New()
	v.Set("fork_sidecar", section)
	c := &Config{}
	err := c.parseForkSidecarConfig(v)
	return c.GetForkSidecarConfig().Answer, err
}

// A-C1: fork_sidecar.answer (w2d_design.md §4.1 A3): an absent block starts no
// answer worker; a present block defaults absent keys by the §6.3 sizing; an
// invalid value, a missing requirement or answer workers without query
// workers fail start-up by name.
func TestParseForkAnswerConfig(t *testing.T) {
	if got := parseForkSidecar(t, map[string]any{}).Answer; got.Enabled() || got.Endpoints != nil || got.DBUser != "" {
		t.Fatalf("no fork_sidecar: %+v", got)
	}
	if a, err := parseForkAnswerBlock(nil, true, true); err != nil || a.Enabled() || a.Queue != 0 {
		t.Fatalf("absent block: %+v %v", a, err)
	}
	enabled := map[string]any{"workers": 1, "endpoints": []any{"model-egress:18080", "openrouter.ai:443"}, "db_user": "golab_answer"}
	a, err := parseForkAnswerBlock(enabled, true, true)
	if err != nil || !a.Enabled() || a.Workers != 1 || a.Queue != 2 || a.StartupBudget != 120*time.Second ||
		a.Timeout != 3600*time.Second || a.QueueTimeout != 900*time.Second || a.DrainTimeout != 120*time.Second ||
		a.MaxRSSBytes != 3456<<20 || a.DBUser != "golab_answer" || a.DBMaxConnections != 4 ||
		len(a.Endpoints) != 2 || a.Endpoints[1] != (ForkEndpoint{Host: "openrouter.ai", Port: 443}) {
		t.Fatalf("defaults: %+v %v", a, err)
	}
	a, err = parseForkAnswerBlock(map[string]any{"workers": 2, "queue": 0, "startup_budget": "60s", "timeout": "5m",
		"queue_timeout": "30s", "drain_timeout": "10s", "max_rss_mib": 4096, "endpoints": []any{"a:1"}, "db_user": "U_1",
		"db_max_connections": 64}, true, true)
	if err != nil || a.Workers != 2 || a.Queue != 0 || a.StartupBudget != time.Minute || a.Timeout != 5*time.Minute ||
		a.QueueTimeout != 30*time.Second || a.DrainTimeout != 10*time.Second ||
		a.MaxRSSBytes != 4096<<20 || a.DBUser != "U_1" || a.DBMaxConnections != 64 {
		t.Fatalf("explicit: %+v %v", a, err)
	}
	with := func(key string, value any) map[string]any {
		block := map[string]any{}
		for k, v := range enabled {
			block[k] = v
		}
		if value == nil {
			delete(block, key)
		} else {
			block[key] = value
		}
		return block
	}
	for name, tc := range map[string]struct {
		block any
		want  string
	}{
		"not a mapping":              {"x", "must be a mapping"},
		"unknown key":                {with("max_content_length", 1), "max_content_length: unknown key"},
		"db_max_connections 65":      {with("db_max_connections", 65), "db_max_connections: 65 out of range 1-64"},
		"db_max_connections 0":       {with("db_max_connections", 0), "db_max_connections"},
		"db_user not an identifier":  {with("db_user", "golab-answer"), "db_user"},
		"db_user too long":           {with("db_user", strings.Repeat("u", 33)), "db_user"},
		"db_user not a string":       {with("db_user", 1), "db_user"},
		"no endpoints":               {with("endpoints", nil), "endpoints: at least one"},
		"no db_user":                 {with("db_user", nil), "db_user: the SELECT-only"},
		"bad endpoint":               {with("endpoints", []any{"Model:1"}), "endpoints"},
		"workers negative":           {with("workers", -1), "workers"},
		"timeout zero":               {with("timeout", "0s"), "timeout"},
		"queue_timeout zero":         {with("queue_timeout", "0s"), "queue_timeout"},
		"drain_timeout not a string": {with("drain_timeout", 120), "drain_timeout"},
		"max_rss_mib zero":           {with("max_rss_mib", 0), "max_rss_mib"},
	} {
		_, err := parseForkAnswerBlock(tc.block, true, true)
		if err == nil || !strings.Contains(err.Error(), "fork_sidecar.answer: "+tc.want) {
			t.Errorf("%s: %v, want fork_sidecar.answer: %s", name, err, tc.want)
		}
	}
	if _, err := parseForkAnswerBlock(enabled, true, false); err == nil || !strings.Contains(err.Error(), "needs fork_sidecar.query") {
		t.Errorf("workers without query workers: %v", err)
	}
	if _, err := parseForkAnswerBlock(enabled, false, false); err == nil || !strings.Contains(err.Error(), "fork_sidecar.answer: workers 1 needs fork_sidecar.python") {
		t.Errorf("workers without python/dir: %v", err)
	}
	// A disabled block needs neither paths, query, endpoints nor db_user.
	if _, err := parseForkAnswerBlock(map[string]any{"workers": 0}, false, false); err != nil {
		t.Errorf("disabled block: %v", err)
	}
}

// fork_sidecar.symbol_map_dirs lists GET /api/v1/symbol_maps' directories in
// order; a relative entry fails start-up.
func TestForkSidecarSymbolMapDirs(t *testing.T) {
	got := parseForkSidecar(t, map[string]any{"fork_sidecar": map[string]any{
		"symbol_map_dirs": []any{"/lab-assets/rag/res/symbol_maps", "/config/symbol_maps"}}})
	if strings.Join(got.SymbolMapDirs, ",") != "/lab-assets/rag/res/symbol_maps,/config/symbol_maps" {
		t.Fatalf("symbol_map_dirs = %v", got.SymbolMapDirs)
	}
	if got := parseForkSidecar(t, map[string]any{}); got.SymbolMapDirs != nil {
		t.Fatalf("no section: symbol_map_dirs = %v, want none", got.SymbolMapDirs)
	}
	v := viper.New()
	v.Set("fork_sidecar", map[string]any{"symbol_map_dirs": []any{"config/symbol_maps"}})
	if err := (&Config{}).parseForkSidecarConfig(v); err == nil || !strings.Contains(err.Error(), "not an absolute path") {
		t.Fatalf("relative symbol map dir: err = %v", err)
	}
}

// fork_sidecar.enrichment_vlm_call_cap defaults to 0 (no residual-VLM call
// without the operator's raise) and fails start-up on a negative or non-integer
// value.
func TestForkSidecarEnrichmentVLMCallCap(t *testing.T) {
	if got := parseForkSidecar(t, map[string]any{"fork_sidecar": map[string]any{"python": "/p", "dir": "/d"}}); got.EnrichmentVLMCallCap != 0 {
		t.Fatalf("default cap = %d, want 0", got.EnrichmentVLMCallCap)
	}
	if got := parseForkSidecar(t, map[string]any{"fork_sidecar": map[string]any{"python": "/p", "dir": "/d", "enrichment_vlm_call_cap": 10}}); got.EnrichmentVLMCallCap != 10 {
		t.Fatalf("cap = %d, want 10", got.EnrichmentVLMCallCap)
	}
	for _, bad := range []any{-1, "10", 2.5} {
		v := viper.New()
		v.Set("fork_sidecar", map[string]any{"python": "/p", "dir": "/d", "enrichment_vlm_call_cap": bad})
		if err := (&Config{}).parseForkSidecarConfig(v); err == nil {
			t.Fatalf("cap %v accepted", bad)
		}
	}
}

// fork_sidecar.index_slots and vision_slots default to 1 (one index call per
// tenant collection, one vision range lab-wide) and fail start-up below 1 or
// on a non-integer value.
func TestForkSidecarSlots(t *testing.T) {
	for _, block := range []map[string]any{nil, {"python": "/p", "dir": "/d"}} {
		raw := map[string]any{}
		if block != nil {
			raw["fork_sidecar"] = block
		}
		if got := parseForkSidecar(t, raw); got.IndexSlots != 1 || got.VisionSlots != 1 {
			t.Fatalf("default slots = %d, %d; want 1, 1", got.IndexSlots, got.VisionSlots)
		}
	}
	got := parseForkSidecar(t, map[string]any{"fork_sidecar": map[string]any{"python": "/p", "dir": "/d", "index_slots": 3, "vision_slots": 2}})
	if got.IndexSlots != 3 || got.VisionSlots != 2 {
		t.Fatalf("slots = %d, %d; want 3, 2", got.IndexSlots, got.VisionSlots)
	}
	for _, key := range []string{"index_slots", "vision_slots"} {
		for _, bad := range []any{0, -1, "3", 2.5} {
			v := viper.New()
			v.Set("fork_sidecar", map[string]any{"python": "/p", "dir": "/d", key: bad})
			if err := (&Config{}).parseForkSidecarConfig(v); err == nil {
				t.Fatalf("%s %v accepted", key, bad)
			}
		}
	}
}

// fork_sidecar.canonical_parallel (K) defaults to 1,
// canonical_lookahead_slots (C) to 0, the sequential run, and
// canonical_lookahead_children (B) to 5; K and B fail start-up below 1, C
// below 0, each on a non-integer value.
func TestForkSidecarCanonicalLookahead(t *testing.T) {
	for _, block := range []map[string]any{nil, {"python": "/p", "dir": "/d"}} {
		raw := map[string]any{}
		if block != nil {
			raw["fork_sidecar"] = block
		}
		if got := parseForkSidecar(t, raw); got.CanonicalParallel != 1 || got.CanonicalLookaheadSlots != 0 || got.CanonicalLookaheadChildren != 5 {
			t.Fatalf("default K, C, B = %d, %d, %d; want 1, 0, 5", got.CanonicalParallel, got.CanonicalLookaheadSlots, got.CanonicalLookaheadChildren)
		}
	}
	for _, want := range [][3]int{{3, 2, 7}, {1, 0, 1}} {
		got := parseForkSidecar(t, map[string]any{"fork_sidecar": map[string]any{"python": "/p", "dir": "/d",
			"canonical_parallel": want[0], "canonical_lookahead_slots": want[1], "canonical_lookahead_children": want[2]}})
		if got.CanonicalParallel != want[0] || got.CanonicalLookaheadSlots != want[1] || got.CanonicalLookaheadChildren != want[2] {
			t.Fatalf("K, C, B = %d, %d, %d; want %v", got.CanonicalParallel, got.CanonicalLookaheadSlots, got.CanonicalLookaheadChildren, want)
		}
	}
	for key, bads := range map[string][]any{"canonical_parallel": {0, -1, "3", 2.5}, "canonical_lookahead_slots": {-1, "3", 2.5},
		"canonical_lookahead_children": {0, -1, "3", 2.5}} {
		for _, bad := range bads {
			v := viper.New()
			v.Set("fork_sidecar", map[string]any{"python": "/p", "dir": "/d", key: bad})
			if err := (&Config{}).parseForkSidecarConfig(v); err == nil {
				t.Fatalf("%s %v accepted", key, bad)
			}
		}
	}
}

func parseForkEvalBlocks(section map[string]any) (ForkSidecarConfig, error) {
	v := viper.New()
	v.Set("fork_sidecar", section)
	c := &Config{}
	err := c.parseForkSidecarConfig(v)
	return c.GetForkSidecarConfig(), err
}

// fork_sidecar.eval_store (wp9_design.md §3.4, pins C2/C3): an absolute root;
// the fork's three overrides relative to it, confined inside it; defaults in
// the fork's layout; runs under eval_runs.
func TestParseForkEvalStoreConfig(t *testing.T) {
	got, err := parseForkEvalBlocks(map[string]any{})
	if err != nil || got.EvalStore != (ForkEvalStoreConfig{}) || got.EvalStore.Enabled() {
		t.Fatalf("absent block: %+v %v", got.EvalStore, err)
	}
	got, err = parseForkEvalBlocks(map[string]any{"eval_store": map[string]any{"dir": "/ragflow-go/eval-store/"}})
	want := ForkEvalStoreConfig{Dir: "/ragflow-go/eval-store", FeedbackPath: "/ragflow-go/eval-store/eval_citation_feedback.jsonl",
		GoldSetDir: "/ragflow-go/eval-store/gold_sets", ArtifactGoldDir: "/ragflow-go/eval-store/artifact_gold",
		RunsDir: "/ragflow-go/eval-store/eval_runs"}
	if err != nil || got.EvalStore != want || !got.EvalStore.Enabled() {
		t.Fatalf("defaults (C3): %+v %v", got.EvalStore, err)
	}
	got, err = parseForkEvalBlocks(map[string]any{"eval_store": map[string]any{"dir": "/s", "feedback_path": "sub/fb.jsonl",
		"gold_set_dir": "./g/", "artifact_gold_dir": "a/../b"}})
	want = ForkEvalStoreConfig{Dir: "/s", FeedbackPath: "/s/sub/fb.jsonl", GoldSetDir: "/s/g", ArtifactGoldDir: "/s/b", RunsDir: "/s/eval_runs"}
	if err != nil || got.EvalStore != want {
		t.Fatalf("overrides inside the root (C3): %+v %v", got.EvalStore, err)
	}
	for _, key := range []string{"feedback_path", "gold_set_dir", "artifact_gold_dir"} {
		for _, value := range []any{"/ragflow-go/logs/x", "../x", "a/../../x", "..", ".", "", 3} {
			_, err := parseForkEvalBlocks(map[string]any{"eval_store": map[string]any{"dir": "/s", key: value}})
			if err == nil || !strings.Contains(err.Error(), "fork_sidecar.eval_store: "+key) {
				t.Errorf("%s = %v (C2): err = %v", key, value, err)
			}
		}
	}
	for name, block := range map[string]any{
		"not a mapping": "x",
		"no dir":        map[string]any{"feedback_path": "f"},
		"relative dir":  map[string]any{"dir": "eval-store"},
		"dir not text":  map[string]any{"dir": 1},
		"unknown key":   map[string]any{"dir": "/s", "runs_dir": "r"},
	} {
		if _, err := parseForkEvalBlocks(map[string]any{"eval_store": block}); err == nil ||
			!strings.Contains(err.Error(), "fork_sidecar.eval_store") {
			t.Errorf("%s: err = %v", name, err)
		}
	}
}

// fork_sidecar.probe (wp9_design.md §3.3): query's pool keys without
// max_content_length plus the fork's job constants; needs the sidecar, the
// query workers and the evaluation stores.
func TestParseForkProbeConfig(t *testing.T) {
	base := func(probe any) map[string]any {
		return map[string]any{"python": "/p", "dir": "/d", "query": map[string]any{"workers": 1, "endpoints": []any{"m:1"}},
			"eval_store": map[string]any{"dir": "/s"}, "probe": probe}
	}
	got, err := parseForkEvalBlocks(base(nil))
	if err != nil || got.Probe.Enabled() || got.Probe.Workers != 0 || got.Probe.Endpoints != nil {
		t.Fatalf("absent block: %+v %v", got.Probe, err)
	}
	got, err = parseForkEvalBlocks(base(map[string]any{"workers": 1, "endpoints": []any{"model-egress:18080"}}))
	p := got.Probe
	if err != nil || !p.Enabled() || p.Workers != 1 || p.Queue != 2 || p.StartupBudget != 120*time.Second ||
		p.Timeout != 120*time.Second || p.MaxRSSBytes != 2048<<20 || len(p.Endpoints) != 1 ||
		p.Endpoints[0] != (ForkEndpoint{Host: "model-egress", Port: 18080}) || p.CoverageTopK != 10 ||
		p.CoverageMaxQueries != 0 || p.CoverageCoveredRank != 3 || p.EvalTopK != 10 {
		t.Fatalf("defaults: %+v %v", p, err)
	}
	got, err = parseForkEvalBlocks(base(map[string]any{"workers": 1, "queue": 0, "startup_budget": "30s", "timeout": "1m",
		"max_rss_mib": 1024, "endpoints": []any{"a:1"}, "coverage_top_k": 5, "coverage_max_queries": 2,
		"coverage_covered_rank": 1, "eval_top_k": 7}))
	p = got.Probe
	if err != nil || p.Workers != 1 || p.Queue != 0 || p.StartupBudget != 30*time.Second || p.Timeout != time.Minute ||
		p.MaxRSSBytes != 1024<<20 || p.CoverageTopK != 5 || p.CoverageMaxQueries != 2 || p.CoverageCoveredRank != 1 ||
		p.EvalTopK != 7 {
		t.Fatalf("explicit: %+v %v", p, err)
	}
	for name, block := range map[string]any{
		"not a mapping":          "x",
		"unknown key":            map[string]any{"workers": 1, "endpoints": []any{"a:1"}, "max_content_length": 1},
		"no endpoints":           map[string]any{"workers": 1},
		"timeout zero":           map[string]any{"timeout": "0s"},
		"coverage_top_k zero":    map[string]any{"coverage_top_k": 0},
		"max_queries negative":   map[string]any{"coverage_max_queries": -1},
		"covered_rank zero":      map[string]any{"coverage_covered_rank": 0},
		"eval_top_k not integer": map[string]any{"eval_top_k": "10"},
		"endpoint not host:port": map[string]any{"workers": 1, "endpoints": []any{"A:1"}},
		"two workers":            map[string]any{"workers": 2, "endpoints": []any{"a:1"}},
	} {
		if _, err := parseForkEvalBlocks(base(block)); err == nil || !strings.Contains(err.Error(), "fork_sidecar.probe") {
			t.Errorf("%s: err = %v", name, err)
		}
	}
	enabled := map[string]any{"workers": 1, "endpoints": []any{"a:1"}}
	for name, drops := range map[string][]string{"without python/dir": {"python", "query"}, "without query": {"query"},
		"without eval_store": {"eval_store"}} {
		section := base(enabled)
		for _, drop := range drops {
			delete(section, drop)
		}
		if _, err := parseForkEvalBlocks(section); err == nil || !strings.Contains(err.Error(), "fork_sidecar.probe: workers 1 needs") {
			t.Errorf("%s: err = %v", name, err)
		}
	}
	section := base(map[string]any{"workers": 0})
	delete(section, "query")
	if _, err := parseForkEvalBlocks(section); err != nil {
		t.Errorf("a disabled probe block needs nothing: %v", err)
	}
}

// fork_sidecar.abstain: endpoints only; an absent block admits none.
func TestParseForkAbstainConfig(t *testing.T) {
	got, err := parseForkEvalBlocks(map[string]any{})
	if err != nil || got.Abstain.Endpoints != nil {
		t.Fatalf("absent block: %+v %v", got.Abstain, err)
	}
	got, err = parseForkEvalBlocks(map[string]any{"abstain": map[string]any{"endpoints": []any{"chat-stub:18090"}}})
	if err != nil || len(got.Abstain.Endpoints) != 1 || got.Abstain.Endpoints[0] != (ForkEndpoint{Host: "chat-stub", Port: 18090}) {
		t.Fatalf("endpoints: %+v %v", got.Abstain, err)
	}
	for name, block := range map[string]any{
		"not a mapping": "x",
		"unknown key":   map[string]any{"endpoints": []any{"a:1"}, "vlm_endpoints": []any{"b:2"}},
		"bad endpoint":  map[string]any{"endpoints": []any{"a"}},
	} {
		if _, err := parseForkEvalBlocks(map[string]any{"abstain": block}); err == nil ||
			!strings.Contains(err.Error(), "fork_sidecar.abstain") {
			t.Errorf("%s: err = %v", name, err)
		}
	}
}

// fork_sidecar.child_sample_interval (the child admission's sampling
// cadence) has no default: absent it stays zero (the ingestor refuses to
// start the fork runner); present it must be a positive duration string.
func TestForkSidecarChildSampleInterval(t *testing.T) {
	if got := parseForkSidecar(t, map[string]any{"fork_sidecar": map[string]any{"python": "/p", "dir": "/d"}}); got.ChildSampleInterval != 0 {
		t.Fatalf("child_sample_interval defaulted to %v", got.ChildSampleInterval)
	}
	if got := parseForkSidecar(t, map[string]any{"fork_sidecar": map[string]any{"python": "/p", "dir": "/d", "child_sample_interval": "200ms"}}); got.ChildSampleInterval != 200*time.Millisecond {
		t.Fatalf("child_sample_interval = %v; want 200ms", got.ChildSampleInterval)
	}
	for _, bad := range []any{"0s", "-1s", 200, "fast", ""} {
		v := viper.New()
		v.Set("fork_sidecar", map[string]any{"python": "/p", "dir": "/d", "child_sample_interval": bad})
		if err := (&Config{}).parseForkSidecarConfig(v); err == nil || !strings.Contains(err.Error(), "child_sample_interval") {
			t.Fatalf("child_sample_interval %v: err = %v; want refused by name", bad, err)
		}
	}
}

// fork_sidecar.embedding_runtime_endpoints (C1), read from YAML as the
// service_conf loader reads it: absent or [] is empty; each entry is
// canonicalised (host lowercased, one trailing dot removed, decimal port);
// an entry without a port, with port 0 or an IPv6 zone, and a scalar value,
// fail by the key's name.
func TestForkSidecarEmbeddingRuntimeEndpoints(t *testing.T) {
	parse := func(value string) ([]string, error) {
		v := viper.New()
		v.SetConfigType("yaml")
		body := "fork_sidecar:\n  python: /p\n  dir: /d\n"
		if value != "" {
			body += "  embedding_runtime_endpoints: " + value + "\n"
		}
		if err := v.ReadConfig(strings.NewReader(body)); err != nil {
			t.Fatal(err)
		}
		c := &Config{}
		err := c.parseForkSidecarConfig(v)
		return c.GetForkSidecarConfig().EmbeddingRuntimeEndpoints, err
	}
	for _, c := range []struct {
		name, value string
		want        []string
	}{
		{"absent", "", nil},
		{"empty list", "[]", []string{}},
		{"canonicalised", `["Model-Egress.:18080"]`, []string{"model-egress:18080"}},
		{"port re-rendered", `["h:018080"]`, []string{"h:18080"}},
	} {
		got, err := parse(c.value)
		if err != nil {
			t.Fatalf("%s: %v", c.name, err)
		}
		if len(got) != len(c.want) || (len(got) > 0 && strings.Join(got, ",") != strings.Join(c.want, ",")) {
			t.Fatalf("%s: endpoints = %q; want %q", c.name, got, c.want)
		}
	}
	for name, value := range map[string]string{
		"no port":   `["model-egress"]`,
		"port zero": `["h:0"]`,
		"scalar":    `"h:1"`,
		"zone":      `["[fe80::1%eth0]:1"]`,
	} {
		got, err := parse(value)
		if err == nil || !strings.Contains(err.Error(), "fork_sidecar.embedding_runtime_endpoints") {
			t.Fatalf("%s: endpoints %q, err = %v; want refused by name", name, got, err)
		}
	}
}
