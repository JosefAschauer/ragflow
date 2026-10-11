package config

import (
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
