// Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

package main

import (
	"testing"

	"github.com/spf13/viper"

	"ragflow/internal/common"
	"ragflow/internal/server/bootstrap"
	"ragflow/internal/server/config"
)

// Not the product defaults (9380/9381), so naming from a default port fails.
const (
	configuredAPIPort   = 29380
	configuredAdminPort = 29381
)

func portTestConfig(t *testing.T, names map[string]string) *config.Config {
	t.Helper()
	cfg := &config.Config{}
	v := viper.New()
	for mode, name := range names {
		v.Set(mode+".name", name)
	}
	cfg.ParseServerNames(v)
	if err := cfg.SetAPIServerHTTPPort(configuredAPIPort); err != nil {
		t.Fatal(err)
	}
	if err := cfg.SetAdminHTTPPort(configuredAdminPort); err != nil {
		t.Fatal(err)
	}
	return cfg
}

// TestApplyServerPort pins the --port handling of runServer for the serving
// modes: --port sets the mode's HTTP port and the api/admin name embeds it;
// without --port the name embeds the configured port; other modes ignore it.
func TestApplyServerPort(t *testing.T) {
	intp := func(v int) *int { return &v }
	cases := []struct {
		name          string
		mode          string
		port          *int
		configNames   map[string]string
		wantName      string
		wantAPIPort   int
		wantAdminPort int
	}{
		{name: "api with --port", mode: "api", port: intp(19380),
			wantName: "api_server_19380", wantAPIPort: 19380, wantAdminPort: configuredAdminPort},
		{name: "api without --port", mode: "api",
			wantName: "api_server_29380", wantAPIPort: configuredAPIPort, wantAdminPort: configuredAdminPort},
		{name: "admin with --port", mode: "admin", port: intp(19381),
			wantName: "admin_server_19381", wantAPIPort: configuredAPIPort, wantAdminPort: 19381},
		{name: "admin without --port", mode: "admin",
			wantName: "admin_server_29381", wantAPIPort: configuredAPIPort, wantAdminPort: configuredAdminPort},
		{name: "ingestor with --port", mode: "ingestor", port: intp(19382),
			wantName: "ingestor_server", wantAPIPort: configuredAPIPort, wantAdminPort: configuredAdminPort},
		{name: "ingestor without --port", mode: "ingestor",
			wantName: "ingestor_server", wantAPIPort: configuredAPIPort, wantAdminPort: configuredAdminPort},
		{name: "api with --port and configured name", mode: "api", port: intp(19383),
			configNames: map[string]string{"api": "api_named"},
			wantName:    "api_named", wantAPIPort: 19383, wantAdminPort: configuredAdminPort},
	}
	t.Run("standalone without --port", func(t *testing.T) {
		cfg := portTestConfig(t, nil)
		args := &bootstrap.ServerArgs{}
		got, err := applyServerPort(cfg, common.ServerTypeStandalone, args, "ragflow_standalone")
		if err != nil {
			t.Fatalf("applyServerPort: %v", err)
		}
		if got != "ragflow_standalone" || args.Name != nil {
			t.Errorf("server name = %q, arguments.Name = %v; want ragflow_standalone and nil", got, args.Name)
		}
		if p := cfg.GetAPIServerConfig().HTTPPort; p != configuredAPIPort {
			t.Errorf("API HTTP port = %d, want %d", p, configuredAPIPort)
		}
		if p := cfg.GetAdminServerConfig().HTTPPort; p != configuredAdminPort {
			t.Errorf("admin HTTP port = %d, want %d", p, configuredAdminPort)
		}
	})
	// The tag applies --port to both setters in standalone; pinned as kept.
	t.Run("standalone with --port", func(t *testing.T) {
		cfg := portTestConfig(t, nil)
		args := &bootstrap.ServerArgs{Port: intp(19384)}
		got, err := applyServerPort(cfg, common.ServerTypeStandalone, args, "ragflow_standalone")
		if err != nil {
			t.Fatalf("applyServerPort: %v", err)
		}
		if got != "ragflow_standalone" || args.Name != nil {
			t.Errorf("server name = %q, arguments.Name = %v; want ragflow_standalone and nil", got, args.Name)
		}
		if p := cfg.GetAPIServerConfig().HTTPPort; p != 19384 {
			t.Errorf("API HTTP port = %d, want 19384", p)
		}
		if p := cfg.GetAdminServerConfig().HTTPPort; p != 19384 {
			t.Errorf("admin HTTP port = %d, want 19384", p)
		}
	})
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			cfg := portTestConfig(t, tc.configNames)
			mode := tc.mode
			args := &bootstrap.ServerArgs{Mode: &mode, Port: tc.port}
			serverType := bootstrap.GetServerType(args)
			temp := bootstrap.TempServerName(serverType, args.Name)

			got, err := applyServerPort(cfg, serverType, args, temp)
			if err != nil {
				t.Fatalf("applyServerPort: %v", err)
			}
			if got != tc.wantName {
				t.Errorf("server name = %q, want %q", got, tc.wantName)
			}
			if args.Name == nil {
				t.Errorf("arguments.Name = nil, want %q", tc.wantName)
			} else if *args.Name != tc.wantName {
				t.Errorf("arguments.Name = %q, want %q", *args.Name, tc.wantName)
			}
			if p := cfg.GetAPIServerConfig().HTTPPort; p != tc.wantAPIPort {
				t.Errorf("API HTTP port = %d, want %d", p, tc.wantAPIPort)
			}
			if p := cfg.GetAdminServerConfig().HTTPPort; p != tc.wantAdminPort {
				t.Errorf("admin HTTP port = %d, want %d", p, tc.wantAdminPort)
			}
		})
	}
}
