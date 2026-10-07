package config

import (
	"testing"

	"github.com/spf13/viper"
)

func parseForkSidecar(t *testing.T, settings map[string]any) ForkSidecarConfig {
	t.Helper()
	v := viper.New()
	for key, value := range settings {
		v.Set(key, value)
	}
	c := &Config{}
	c.parseForkSidecarConfig(v)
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
