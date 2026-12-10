//go:build integration

package document

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"ragflow/internal/forkquery/worker"
	"ragflow/internal/forksettings/validate"
)

// useRealDocumentValidator installs the lab runtime's validator (environment
// FORK_VALIDATE_PYTHON and FORK_VALIDATE_SIDECAR) for the test.
func useRealDocumentValidator(t *testing.T) {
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
	useDocumentValidator(t, validate.Bounded{Client: validate.New(pool), Timeout: 150 * time.Second})
}

// TestIntegrationForkDocumentPatchGoldensWithTheRealValidator admits the
// document dialogs' shared PATCH goldens (written from the rendered web body)
// with the real validator.
func TestIntegrationForkDocumentPatchGoldensWithTheRealValidator(t *testing.T) {
	useRealDocumentValidator(t)
	contentType := "application/json"
	for _, name := range []string{"same_method", "book", "enrichment_override"} {
		t.Run(name, func(t *testing.T) {
			raw, _ := readDocumentPatchGolden(t, name)
			f := forkPatchFixture(t, goldenStoredForkRow)
			if _, err := f.svc.UpdateForkDocument(t.Context(), "tenant-1", "kb-1", "doc-1", &contentType, []byte(raw)); err != nil {
				t.Fatalf("PATCH = %v", err)
			}
			t.Logf("stored row: %s", f.forkRow())
		})
	}
}

// TestIntegrationForkPatchWithTheRealValidator runs the PATCH on the fork's
// own answer (the lab runtime's validator; environment FORK_VALIDATE_PYTHON
// and FORK_VALIDATE_SIDECAR): the legacy RAPTOR normaliser's body merged into
// the fork row with parser_config.ext over it, and the model's message after
// the ownership checks.
func TestIntegrationForkPatchWithTheRealValidator(t *testing.T) {
	useRealDocumentValidator(t)

	f := forkPatchFixture(t, `{"chunk_token_num":7,"raptor":{"use_raptor":false}}`)
	contentType := "application/json"
	if _, err := f.svc.UpdateForkDocument(t.Context(), "tenant-1", "kb-1", "doc-1", &contentType,
		[]byte(`{"parser_config":{"raptor":{"use_raptor":true,"threshold":0.2},"ext":{"image_context_size":3}}}`)); err != nil {
		t.Fatalf("PATCH = %v", err)
	}
	row := f.forkRow()
	for _, want := range []string{`"clustering_threshold":0.2`, `"use_raptor":true`, `"image_context_size":3`, `"chunk_token_num":7`} {
		if !strings.Contains(row, want) {
			t.Fatalf("row %s lacks %s", row, want)
		}
	}
	_, err := f.svc.UpdateForkDocument(t.Context(), "tenant-1", "kb-1", "doc-1", &contentType, []byte(`{"enabled":2}`))
	if r := forkRouteError(t, err); r.Code != 102 || !strings.Contains(r.Message, "Field: <enabled>") {
		t.Fatalf("model message = %+v", r)
	}
	_, err = f.svc.UpdateForkDocument(t.Context(), "tenant-2", "kb-1", "doc-1", &contentType, []byte(`{"enabled":2}`))
	if r := forkRouteError(t, err); r.Message != "you don't own the dataset" {
		t.Fatalf("ownership before the model's message = %+v", r)
	}
}

// TestIntegrationForkPatchRefusesAChunkMethodOutsideTheForkSet pins PLAN RV-4
// on the fork PATCH route: upstream's registry accepts "general" on an
// upstream-profile dataset, while a fork dataset's document PATCH keeps its
// worker's chunk_method vocabulary, so the real validator refuses the value
// with the model's field message.
func TestIntegrationForkPatchRefusesAChunkMethodOutsideTheForkSet(t *testing.T) {
	useRealDocumentValidator(t)

	f := forkPatchFixture(t, `{"chunk_token_num":7,"raptor":{"use_raptor":false}}`)
	contentType := "application/json"
	_, err := f.svc.UpdateForkDocument(t.Context(), "tenant-1", "kb-1", "doc-1", &contentType, []byte(`{"chunk_method":"general"}`))
	if r := forkRouteError(t, err); r.Code != 102 || !strings.Contains(r.Message, "Field: <chunk_method>") ||
		!strings.Contains(r.Message, "`chunk_method` general doesn't exist") {
		t.Fatalf("chunk_method refusal = %+v", r)
	}
}
