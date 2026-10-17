//go:build manual

package labdata

import (
	"encoding/json"
	"net/http"
	"os"
	"testing"
	"time"

	"ragflow/internal/engine/qdrant"
)

// TestManualDeleteTextVectors runs the PB-3 remedy B vector delete
// (fq21_remedy_b_plan.md Q6, step D) on the lab Qdrant. It runs only when
// FQ21B_CONFIRM equals the selection file's sha256 (a blanket --test-manual
// skips it), in the pinned builder image on the lab network
// (ragflow-go-lab_qdrant-go-private) with FQ21B_SELECTION the selection file
// (mounted read-only), LAB_TARGETS_FILE the docker-inspect identification of
// the lab containers and FQ21B_MODE either dry-run (reads and checks only,
// writes nothing) or apply, which needs FQ21B_STATE_DIR writable for the
// journal.
func TestManualDeleteTextVectors(t *testing.T) {
	confirm := os.Getenv("FQ21B_CONFIRM")
	if confirm == "" {
		t.Skip("FQ21B_CONFIRM (the selection sha256) is required")
	}
	mode := os.Getenv("FQ21B_MODE")
	if mode != "dry-run" && mode != "apply" {
		t.Fatalf("FQ21B_MODE must be dry-run or apply, not %q", mode)
	}
	sel, err := LoadTextVectorSelection(os.Getenv("FQ21B_SELECTION"))
	if err != nil {
		t.Fatalf("FQ21B_SELECTION: %v", err)
	}
	if sel.SHA256 != confirm {
		t.Fatalf("FQ21B_CONFIRM does not equal the selection sha256 %s", sel.SHA256)
	}
	targets, err := LoadLabTargets(os.Getenv("LAB_TARGETS_FILE"))
	if err != nil {
		t.Fatalf("LAB_TARGETS_FILE: %v", err)
	}
	local, err := LocalAddrs()
	if err != nil {
		t.Fatal(err)
	}
	if err := targets.Verify(local); err != nil {
		t.Fatal(err)
	}
	if err := ProveTCP(t.Context(), targets.Qdrant, "6333"); err != nil {
		t.Fatalf("lab qdrant: %v", err)
	}
	client, err := qdrant.NewClient("http://"+targets.Qdrant.Alias+":6333", &http.Client{Transport: LabTransport(targets.Qdrant), Timeout: 2 * time.Minute})
	if err != nil {
		t.Fatal(err)
	}
	report, err := DeleteTextVectors(t.Context(), TextVectorDeleteConfig{Selection: sel, Store: client,
		StateDir: os.Getenv("FQ21B_STATE_DIR"), DryRun: mode == "dry-run", Log: t.Logf})
	summary, _ := json.Marshal(report)
	t.Logf("selection %s on %s (qdrant %s, %s): %s", sel.SHA256, sel.Collection, targets.Qdrant.IP, targets.Qdrant.Container, summary)
	if err != nil {
		t.Fatalf("%s failed: %v", mode, err)
	}
}
