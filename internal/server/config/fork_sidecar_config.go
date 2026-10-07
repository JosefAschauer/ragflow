package config

import "github.com/spf13/viper"

// ForkSidecarConfig locates the fork's Python sidecar, which the ingestor runs
// as a local child process per call (rebase invariant L24). All paths are
// absolute and trusted configuration; Env is the child's whole environment.
type ForkSidecarConfig struct {
	Python string   `mapstructure:"python"`
	Dir    string   `mapstructure:"dir"`
	Env    []string `mapstructure:"env"`
	// ChatModel selects the chat endpoint of a document with TOC extraction:
	// "stub" (the default) sends the configured local stub's URL, "cloud" keeps
	// the tenant chat model's own base_url. Nothing calls the cloud model unless
	// the operator sets "cloud" explicitly.
	ChatModel string `mapstructure:"chat_model"`
	// ChatStubURL is the stub chat server's http base URL (stub mode).
	ChatStubURL string `mapstructure:"chat_stub_url"`
}

// Chat endpoint modes of ForkSidecarConfig.ChatModel.
const (
	ForkChatModelStub  = "stub"
	ForkChatModelCloud = "cloud"
)

// Enabled reports whether the sidecar is configured.
func (f ForkSidecarConfig) Enabled() bool { return f.Python != "" && f.Dir != "" }

func (c *Config) parseForkSidecarConfig(v *viper.Viper) {
	c.forkSidecar = ForkSidecarConfig{ChatModel: ForkChatModelStub}
	if !v.IsSet("fork_sidecar") {
		return
	}
	sub := v.Sub("fork_sidecar")
	if sub == nil {
		return
	}
	c.forkSidecar.Python = sub.GetString("python")
	c.forkSidecar.Dir = sub.GetString("dir")
	c.forkSidecar.Env = sub.GetStringSlice("env")
	c.forkSidecar.ChatModel = ForkChatModelStub
	if sub.IsSet("chat_model") {
		c.forkSidecar.ChatModel = sub.GetString("chat_model")
	}
	c.forkSidecar.ChatStubURL = sub.GetString("chat_stub_url")
}

// GetForkSidecarConfig returns the fork sidecar configuration.
func (c *Config) GetForkSidecarConfig() ForkSidecarConfig {
	return c.forkSidecar
}
