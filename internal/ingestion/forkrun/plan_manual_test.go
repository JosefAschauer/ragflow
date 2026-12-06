//go:build manual

package forkrun

import (
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"os"
	"reflect"
	"testing"
	"time"

	"ragflow/internal/visioncanonical"
)

// TestManualPlanThroughTheRealSidecar runs Go's own plan request through the
// real sidecar (canonical.py, fork queue_tasks) with the production caller. It
// runs inside the isolated sidecar container (see the Gate D2/D3 audit):
// FORKRUN_SIDECAR_PYTHON and FORKRUN_SIDECAR_DIR locate the sidecar,
// FORKRUN_RESULT_OUT receives the validated results.
func TestManualPlanThroughTheRealSidecar(t *testing.T) {
	python, dir, out := os.Getenv("FORKRUN_SIDECAR_PYTHON"), os.Getenv("FORKRUN_SIDECAR_DIR"), os.Getenv("FORKRUN_RESULT_OUT")
	if python == "" || dir == "" || out == "" {
		t.Fatal("FORKRUN_SIDECAR_PYTHON, FORKRUN_SIDECAR_DIR and FORKRUN_RESULT_OUT are required")
	}
	pdf, err := os.ReadFile("testdata/thirty-pages.pdf")
	if err != nil {
		t.Fatal(err)
	}
	sum := sha256.Sum256(pdf)
	src := visioncanonical.Source{Name: "thirty-pages.pdf", SHA256: hex.EncodeToString(sum[:]), BytesB64: base64.StdEncoding.EncodeToString(pdf)}
	in := testInput()
	in.Doc.Name = &src.Name
	in.Doc.Size = int64(len(pdf))
	scope := visioncanonical.Scope{TenantID: in.Tenant.ID, KBID: in.KB.ID, DocID: in.Doc.ID, Generation: *in.Task.PipelineLogID}
	sidecar := &ProcessSidecar{Admission: permissiveAdmission(), Command: visioncanonical.Command{Executable: python, Args: []string{"-B", dir + "/canonical.py"}, Dir: dir},
		Limits: Limits{Plan: visioncanonical.Limits{MaxRequestBytes: 1 << 26, MaxResultBytes: 1 << 20, MaxSourceBytes: 1 << 26,
			MaxObjectBytes: 1, MaxTotalObjectBytes: 1, MaxChunks: 1, MaxObjects: 1, MaxIdentifierBytes: 255, MaxJSONDepth: 64,
			MaxNumberBytes: 4300, MaxStderrBytes: 1 << 16, Timeout: 170 * time.Second}}}
	results := map[string]*visioncanonical.PlanResult{}
	for name, parserConfig := range map[string]map[string]any{
		"admitted": {"layout_recognize": "DeepDOC"},
		"toc":      {"layout_recognize": "DeepDOC", "toc_extraction": true},
	} {
		result, err := sidecar.Plan(context.Background(), planRequest(in, scope, src, parserConfig, map[string]any{}, 0))
		if err != nil {
			t.Fatalf("%s: %v", name, err)
		}
		results[name] = result
	}
	got := [][2]int64{}
	for _, r := range results["admitted"].Ranges {
		got = append(got, [2]int64{r.FromPage, r.ToPage})
	}
	if !reflect.DeepEqual(got, [][2]int64{{0, 12}, {12, 24}, {24, 30}}) || len(results["admitted"].Refused) != 0 {
		t.Fatalf("admitted plan = %+v", results["admitted"])
	}
	if len(results["toc"].Ranges) != 1 || len(results["toc"].Refused) != 0 || !results["toc"].TOC {
		t.Fatalf("toc plan = %+v", results["toc"])
	}
	data, _ := json.MarshalIndent(results, "", " ")
	if err := os.WriteFile(out, data, 0o644); err != nil {
		t.Fatal(err)
	}
}
