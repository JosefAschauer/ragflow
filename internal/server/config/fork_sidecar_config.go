package config

import "github.com/spf13/viper"

// ForkSidecarConfig locates the fork's Python sidecar, which the ingestor runs
// as a local child process per call (rebase invariant L24). All paths are
// absolute and trusted configuration; Env is the child's whole environment.
type ForkSidecarConfig struct {
	Python string   `mapstructure:"python"`
	Dir    string   `mapstructure:"dir"`
	Env    []string `mapstructure:"env"`
}

// Enabled reports whether the sidecar is configured.
func (f ForkSidecarConfig) Enabled() bool { return f.Python != "" && f.Dir != "" }

func (c *Config) parseForkSidecarConfig(v *viper.Viper) {
	c.forkSidecar = ForkSidecarConfig{}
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
}

// GetForkSidecarConfig returns the fork sidecar configuration.
func (c *Config) GetForkSidecarConfig() ForkSidecarConfig {
	return c.forkSidecar
}
