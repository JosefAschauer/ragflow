package main

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/entity/models"
	"ragflow/internal/forkmode"
	"ragflow/internal/server"
)

// initForkMode installs fork_sidecar.embedding_runtime_endpoints for the
// HuggingFace driver (C2): through the real configuration loader, a listed
// loopback runtime is reached with ALLOW_ANY_HOST unset. Without the install
// the strict SSRF check refuses it.
func TestInitForkModeInstallsRuntimeEndpoints(t *testing.T) {
	t.Cleanup(server.SaveConfig())
	t.Cleanup(forkmode.Set(true))
	t.Cleanup(models.SetRuntimeEndpoints(nil))
	t.Setenv(common.EnvDocEngine, "")
	t.Setenv(common.EnvAllowAnyHost, "")
	calls := 0
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls++
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(map[string]any{"data": [][]float64{{0.5, 1}}})
	}))
	t.Cleanup(srv.Close)
	conf := "general:\n  doc_engine: qdrant\nfork_sidecar:\n  embedding_runtime_endpoints: [\"" + srv.Listener.Addr().String() + "\"]\n"
	path := filepath.Join(t.TempDir(), "service_conf.yaml")
	if err := os.WriteFile(path, []byte(conf), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := server.Init(path); err != nil {
		t.Fatalf("server.Init: %v", err)
	}
	initForkMode()
	driver := models.NewHuggingFaceModel(map[string]string{"default": "https://router.example/v1"}, models.URLSuffix{Embedding: "hf-inference/models"})
	name, base := "acme/unknown-embedder", srv.URL
	profile := "jina_v4_retrieval"
	got, err := driver.Embed(context.Background(), &name, models.EmbedRequest{Texts: []string{"t"}},
		&models.APIConfig{BaseURL: &base, Profile: &profile}, nil, nil)
	if err != nil {
		t.Fatalf("embed through the installed list: %v", err)
	}
	if len(got) != 1 || calls != 1 {
		t.Fatalf("vectors %d, calls %d", len(got), calls)
	}
}
