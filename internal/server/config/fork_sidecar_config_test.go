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
