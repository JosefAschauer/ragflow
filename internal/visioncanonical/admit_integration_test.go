//go:build integration

package visioncanonical

import (
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"testing"
	"time"

	"ragflow/internal/forkquery/worker"
)

// TestAdmitPoolThroughTheRealWorker runs Go's admit frames through the real
// admission worker on the worker pool and compares each verdict with plan
// mode's (canonical.py, one process per plan) for the same records (plan v2
// §4.7, v2.1 A2.2 and A5.4). It must run in a container with the lab app's
// read-only mounts (/sidecar, /lab-python, /lab-assets, /lab-hf), as the
// sidecar's isolation requires. Environment:
//
//	FORK_ADMIT_PYTHON   the lab interpreter (/lab-python/bin/python)
//	FORK_ADMIT_SIDECAR  the sidecar directory (/sidecar)
//	FORK_ADMIT_PDF      the 30-page fixture (internal/ingestion/forkrun/testdata/thirty-pages.pdf)
func TestAdmitPoolThroughTheRealWorker(t *testing.T) {
	python, sidecar, fixture := os.Getenv("FORK_ADMIT_PYTHON"), os.Getenv("FORK_ADMIT_SIDECAR"), os.Getenv("FORK_ADMIT_PDF")
	if python == "" || sidecar == "" || fixture == "" {
		t.Skip("FORK_ADMIT_PYTHON, FORK_ADMIT_SIDECAR and FORK_ADMIT_PDF name the lab runtime")
	}
	pdf, err := os.ReadFile(fixture)
	if err != nil {
		t.Fatal(err)
	}
	pool, err := NewAdmitPool(worker.Config{Executable: python, Args: []string{"-B", filepath.Join(sidecar, "canonical_admit.py")},
		Env: []string{"PATH=/usr/bin:/bin"}, Dir: sidecar, Workers: 1, Queue: 4, StartupBudget: 180 * time.Second,
		MaxRSSBytes: 2240 << 20, RSSInterval: 100 * time.Millisecond, StopGrace: 5 * time.Second,
		RestartBackoff: time.Second, MaxRestartBackoff: 10 * time.Second})
	if err != nil {
		t.Fatal(err)
	}
	pool.Start()
	t.Cleanup(pool.Stop)
	planCommand := Command{Executable: python, Args: []string{"-B", filepath.Join(sidecar, "canonical.py")}, Dir: sidecar}
	planLimits := Limits{MaxRequestBytes: 1 << 26, MaxResultBytes: 1 << 20, MaxSourceBytes: 1 << 26, MaxObjectBytes: 1,
		MaxTotalObjectBytes: 1, MaxChunks: 1, MaxObjects: 1, MaxIdentifierBytes: 255, MaxJSONDepth: 64, MaxNumberBytes: 4300,
		MaxStderrBytes: 1 << 16, Timeout: 170 * time.Second}
	sum := sha256.Sum256(pdf)
	source := Source{Name: "thirty-pages.pdf", SHA256: hex.EncodeToString(sum[:]), BytesB64: base64.StdEncoding.EncodeToString(pdf)}

	records := func(docID, name string, kb map[string]any) (json.RawMessage, json.RawMessage, json.RawMessage) {
		parserConfig := map[string]any{"layout_recognize": "DeepDOC"}
		doc, _ := json.Marshal(map[string]any{"id": docID, "kb_id": "kb1", "name": name, "type": "pdf", "parser_id": "naive",
			"parser_config": parserConfig, "size": len(pdf), "location": name})
		chunking, _ := json.Marshal(map[string]any{"id": docID, "kb_id": "kb1", "parser_id": "naive", "parser_config": parserConfig,
			"size": len(pdf), "content_hash": "", "language": "English", "embd_id": "jina@HuggingFace", "tenant_id": "t1",
			"img2txt_id": "", "asr_id": "", "llm_id": "chat@Factory"})
		kbJSON, _ := json.Marshal(kb)
		return doc, kbJSON, chunking
	}
	admitDoc := func(docID, name string, kb map[string]any) AdmitDocument {
		doc, kbJSON, chunking := records(docID, name, kb)
		return AdmitDocument{Scope: AdmitScope{TenantID: "t1", KBID: "kb1", DocID: docID}, Doc: doc, KBParserConfig: kbJSON,
			ChunkingConfig: chunking}
	}
	call := func(req AdmitRequest) (*AdmitResult, time.Duration) {
		ctx, cancel := context.WithTimeout(context.Background(), 200*time.Second)
		defer cancel()
		began := time.Now()
		result, err := CallAdmit(ctx, pool, req)
		if err != nil {
			t.Fatalf("%s: %v", req.RequestID, err)
		}
		return result, time.Since(began)
	}

	vision := map[string]any{"enable_vision_rag": true, "vision_retrieval_id": "jina@default@HuggingFace"}
	for _, visualGraph := range []bool{true, false} {
		kb := map[string]any{"visual_graph_enabled": visualGraph}
		for key, value := range vision {
			kb[key] = value
		}
		result, _ := call(AdmitRequest{RequestID: "a-vg", Documents: []AdmitDocument{admitDoc("doc1", "thirty-pages.pdf", kb)}})
		got := result.Verdicts[0]
		doc, kbJSON, chunking := records("doc1", "thirty-pages.pdf", kb)
		ctx, cancel := context.WithTimeout(context.Background(), 200*time.Second)
		plan, err := CallPlan(ctx, planCommand, PlanRequest{Schema: PlanSchema, RequestID: "plan-1", Profile: Profile,
			Scope: Scope{TenantID: "t1", KBID: "kb1", DocID: "doc1", Generation: "g1"}, Source: source, Doc: doc,
			KBParserConfig: kbJSON, ChunkingConfig: chunking, CompositeModels: map[string]string{}}, planLimits)
		cancel()
		if err != nil {
			t.Fatalf("plan (visual_graph %v): %v", visualGraph, err)
		}
		if got.Invalid != nil || !reflect.DeepEqual(got.Refused, plan.Refused) || got.Vision != plan.Vision ||
			!reflect.DeepEqual(got.VisionSettings, plan.VisionSettings) || got.TOC != plan.TOC {
			t.Errorf("visual_graph %v: admit %+v, plan refused=%v vision=%v settings=%+v toc=%v", visualGraph, got, plan.Refused,
				plan.Vision, plan.VisionSettings, plan.TOC)
		}
		wantRefused := []string{}
		if visualGraph {
			wantRefused = []string{"visual_graph"}
		}
		// The refused verdict keeps the vision stage's settings (v2.1 A2).
		if !reflect.DeepEqual(got.Refused, wantRefused) || !got.Vision || got.VisionSettings == nil ||
			got.VisionSettings.RetrievalID != "jina@default@HuggingFace" || got.VisionSettings.Quantization != "none" {
			t.Errorf("visual_graph %v: verdict %+v", visualGraph, got)
		}
	}

	// A5.4: a renamed document is answered invalid in the same frame as a judged one; the same worker answers the
	// next frame at once (a replacement worker needs the whole start-up, about 27 s: measurements.md M4).
	result, _ := call(AdmitRequest{RequestID: "a-names", Documents: []AdmitDocument{admitDoc("doc2", "a/b.pdf", map[string]any{}),
		admitDoc("doc3", "thirty-pages.pdf", map[string]any{})}})
	if v := result.Verdicts[0]; v.Invalid == nil || *v.Invalid != "source_name" || len(v.Refused) != 0 || v.Vision || v.TOC {
		t.Errorf("renamed document: %+v", v)
	}
	if v := result.Verdicts[1]; !v.Admitted() || v.Vision {
		t.Errorf("valid document beside it: %+v", v)
	}
	result, elapsed := call(AdmitRequest{RequestID: "a-after", Documents: []AdmitDocument{admitDoc("doc4", "thirty-pages.pdf", map[string]any{})}})
	if !result.Verdicts[0].Admitted() || elapsed > 5*time.Second {
		t.Errorf("next frame after an invalid document: %+v in %v (a worker restart?)", result.Verdicts[0], elapsed)
	}
}
