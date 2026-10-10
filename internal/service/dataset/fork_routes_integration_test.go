//go:build integration

package dataset

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"ragflow/internal/entity"
	"ragflow/internal/forkquery/worker"
	"ragflow/internal/forksettings"
	"ragflow/internal/forksettings/validate"
)

// useRealValidator installs the real validator pool of the lab runtime (as
// internal/forksettings/validate's integration test runs it): environment
// FORK_VALIDATE_PYTHON and FORK_VALIDATE_SIDECAR, in a container with the
// ingestor's read-only mounts.
func useRealValidator(t *testing.T) {
	t.Helper()
	python, sidecar := os.Getenv("FORK_VALIDATE_PYTHON"), os.Getenv("FORK_VALIDATE_SIDECAR")
	if python == "" || sidecar == "" {
		t.Skip("FORK_VALIDATE_PYTHON and FORK_VALIDATE_SIDECAR name the lab runtime")
	}
	pool, err := validate.NewPool(worker.Config{Executable: python, Args: []string{"-B", filepath.Join(sidecar, "canonical_validate.py")},
		Env: []string{"PATH=/usr/bin:/bin"}, Dir: sidecar, Workers: 1, StartupBudget: 120 * time.Second,
		MaxRSSBytes: 1 << 30, RSSInterval: 100 * time.Millisecond, StopGrace: 5 * time.Second,
		RestartBackoff: time.Second, MaxRestartBackoff: 10 * time.Second})
	if err != nil {
		t.Fatal(err)
	}
	pool.Start()
	t.Cleanup(pool.Stop)
	useForkValidator(t, validate.Bounded{Client: validate.New(pool), Timeout: 150 * time.Second})
}

// TestIntegrationForkDatasetRoutesWithTheRealValidator runs the create and
// update routes on the fork's own dumps: the full ParserConfig dump (nested
// model defaults) through the create block and create_with_name, top-level
// ext, parser_config.ext flattened on update, the strict-type message (101)
// and the echoed fork id of the stored Go id as no change.
func TestIntegrationForkDatasetRoutesWithTheRealValidator(t *testing.T) {
	useRealValidator(t)
	svc, db := forkCreateService(t)
	contentType := "application/json"

	_, err := svc.CreateForkDataset(t.Context(), "tenant-1", &contentType, []byte(`{"name":"x","parser_config":{"chunk_token_num":512.0}}`))
	if r := routeError(t, err); r.Code != 101 || r.Message !=
		"Field: <parser_config.chunk_token_num> - Message: <Input should be a valid integer> - Value: <512.0>" {
		t.Fatalf("strict float = %+v", r)
	}
	if countRows(t, db, &entity.Knowledgebase{}) != 0 {
		t.Fatal("a refused create wrote")
	}

	result, err := svc.CreateForkDataset(t.Context(), "tenant-1", &contentType, []byte(
		`{"name":"int-ds","chunk_method":"naive","parser_config":{"chunk_token_num":512,"raptor":{"use_raptor":true},"ext":{"toc_extraction":true}},"ext":{"description":"from ext"}}`))
	if err != nil {
		t.Fatalf("create = %v", err)
	}
	kbID := result["id"].(string)
	stored, _ := forksettings.DecodeConfig([]byte(forkProfileText(t, kbID)))
	raptor, _ := stored["raptor"].(map[string]any)
	if stored["chunk_token_num"].(interface{ String() string }).String() != "512" || raptor["use_raptor"] != true ||
		stored["toc_extraction"] != true || stored["ext"] != nil || stored["llm_id"] != "llm-default" || stored["layout_recognize"] == nil {
		t.Fatalf("profile config = %v", stored)
	}
	if kb := kbRow(t, db, kbID); kb.ParserID != "general" || kb.Description == nil || *kb.Description != "from ext" {
		t.Fatalf("knowledgebase = %+v", kb)
	}

	if _, err := svc.UpdateForkDataset(t.Context(), kbID, "tenant-1", &contentType, []byte(
		`{"chunk_method":"naive","parser_config":{"chunk_token_num":256,"ext":{"image_context_size":3}}}`)); err != nil {
		t.Fatalf("update = %v", err)
	}
	// parser_config.ext is flattened into the top level (raptor keeps the
	// model's own raptor.ext, as the fork stores it).
	text := forkProfileText(t, kbID)
	updated, _ := forksettings.DecodeConfig([]byte(text))
	if !strings.Contains(text, `"chunk_token_num":256`) || !strings.Contains(text, `"image_context_size":3`) || updated["ext"] != nil ||
		!strings.Contains(text, `"toc_extraction":true`) {
		t.Fatalf("updated config = %s", text)
	}
	if kb := kbRow(t, db, kbID); kb.ParserID != "general" {
		t.Fatalf("the echoed naive changed the parser to %q", kb.ParserID)
	}
}
