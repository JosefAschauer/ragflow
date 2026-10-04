package config

import (
	"testing"

	"github.com/spf13/viper"
)

// TestQdrantConfigUsesTheForksKeys pins rebase invariant L17: the `qdrant`
// section takes the fork's keys and defaults, and `url` overrides host/port.
func TestQdrantConfigUsesTheForksKeys(t *testing.T) {
	config := &Config{}
	if err := config.ParseDocEngineConfig(viper.New()); err != nil {
		t.Fatal(err)
	}
	if got := config.GetQdrantConfig().Endpoint(); got != "http://qdrant:6333" {
		t.Fatalf("default endpoint = %q, want the fork's http://qdrant:6333", got)
	}
	if got := config.GetQdrantConfig().Timeout; got != 10 {
		t.Fatalf("default timeout = %d, want the fork's 10", got)
	}

	v := viper.New()
	v.Set("qdrant", map[string]interface{}{"host": "qdrant-go", "http_port": 7333, "https": true, "timeout": 30})
	if err := config.ParseDocEngineConfig(v); err != nil {
		t.Fatal(err)
	}
	if got := config.GetQdrantConfig().Endpoint(); got != "https://qdrant-go:7333" {
		t.Fatalf("endpoint = %q", got)
	}

	v.Set("qdrant", map[string]interface{}{"url": "http://override:1", "host": "ignored"})
	if err := config.ParseDocEngineConfig(v); err != nil {
		t.Fatal(err)
	}
	if got := config.GetQdrantConfig().Endpoint(); got != "http://override:1" {
		t.Fatalf("url override endpoint = %q", got)
	}
}

func TestQdrantEnvironmentTypeIsAccepted(t *testing.T) {
	t.Setenv("DOC_ENGINE", "qdrant")
	config := &Config{}
	if err := config.GetEnvironments(); err != nil {
		t.Fatal(err)
	}
	if got := config.DocEngineType(); got != "qdrant" {
		t.Fatalf("doc engine = %q, want qdrant", got)
	}
}
