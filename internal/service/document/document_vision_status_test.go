package document

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"
)

// visionStatusEngine is the text engine plus a Qdrant vision store backed by a
// recording server, as the Qdrant doc engine provides it.
type visionStatusEngine struct {
	sourceAvailabilityDocEngine
	client *qdrant.Client
}

func (e *visionStatusEngine) VisionStore() *qdrant.Client { return e.client }

type visionRecorder struct {
	mu     sync.Mutex
	writes []map[string]any
	paths  []string
	fail   bool
}

func newVisionStatusEngine(t *testing.T, rec *visionRecorder) *visionStatusEngine {
	t.Helper()
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		rec.mu.Lock()
		defer rec.mu.Unlock()
		if strings.HasSuffix(r.URL.Path, "/exists") {
			_ = json.NewEncoder(w).Encode(map[string]any{"status": "ok", "result": map[string]any{"exists": true}})
			return
		}
		if rec.fail {
			http.Error(w, "down", http.StatusInternalServerError)
			return
		}
		var body map[string]any
		_ = json.NewDecoder(r.Body).Decode(&body)
		rec.paths = append(rec.paths, r.URL.Path)
		rec.writes = append(rec.writes, body)
		_ = json.NewEncoder(w).Encode(map[string]any{"status": "ok", "result": map[string]any{"status": "completed"}})
	}))
	t.Cleanup(server.Close)
	client, err := qdrant.NewClient(server.URL, nil)
	if err != nil {
		t.Fatal(err)
	}
	return &visionStatusEngine{client: client}
}

func seedVisionStatusDoc(t *testing.T, forkProfile bool) {
	t.Helper()
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertTestKB(t, "kb-1", "tenant-1", 1, 99, 7)
	insertTestDoc(t, "doc-1", "kb-1", 99, 7)
	if forkProfile {
		if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-1", Profile: entity.ForkProfileV1}).Error; err != nil {
			t.Fatal(err)
		}
	}
}

// TestDocumentStatusToggleMirrorsToVisionPoints pins R2-13 at the call site:
// disabling and re-enabling a fork-profile document writes available_int on
// its vision points after the text update, and never changes its counts.
func TestDocumentStatusToggleMirrorsToVisionPoints(t *testing.T) {
	seedVisionStatusDoc(t, true)
	rec := &visionRecorder{}
	engine := newVisionStatusEngine(t, rec)
	svc := testDocumentService(t)
	svc.docEngine = engine
	for _, step := range []struct{ status, want string }{{"0", "0"}, {"1", "1"}} {
		before := len(rec.writes)
		result, code, err := svc.BatchUpdateDocumentStatus(t.Context(), "tenant-1", "kb-1", step.status, []string{"doc-1"})
		if err != nil || code != common.CodeSuccess {
			t.Fatalf("toggle to %s: code %v err %v result %v", step.status, code, err, result)
		}
		if len(rec.writes)-before != 2 {
			t.Fatalf("toggle to %s wrote %d vision payloads, want 2 (per-dataset and legacy)", step.status, len(rec.writes)-before)
		}
		payload := rec.writes[len(rec.writes)-1]["payload"].(map[string]any)
		if len(payload) != 1 || payload["available_int"].(float64) != map[string]float64{"0": 0, "1": 1}[step.want] {
			t.Fatalf("vision payload %v, want only available_int=%s", payload, step.want)
		}
		if !strings.Contains(rec.paths[len(rec.paths)-2], "ragflow_tenant-1_kb-1_vision") || !strings.Contains(rec.paths[len(rec.paths)-1], "ragflow_tenant-1_vision") {
			t.Fatalf("vision write paths %v", rec.paths)
		}
	}
	if len(engine.updateValues) != 2 {
		t.Fatalf("text availability updates = %d, want 2", len(engine.updateValues))
	}
	var doc entity.Document
	if err := dao.DB.First(&doc, "id = ?", "doc-1").Error; err != nil {
		t.Fatal(err)
	}
	if doc.ChunkNum != 7 || doc.TokenNum != 99 {
		t.Fatalf("counts after toggles: chunk_num %d token_num %d, want 7 / 99 (vision never changes them)", doc.ChunkNum, doc.TokenNum)
	}
}

// TestDocumentStatusToggleSkipsVisionForPlainDatasets pins that only
// fork-profile datasets reach the vision store.
func TestDocumentStatusToggleSkipsVisionForPlainDatasets(t *testing.T) {
	seedVisionStatusDoc(t, false)
	rec := &visionRecorder{}
	svc := testDocumentService(t)
	svc.docEngine = newVisionStatusEngine(t, rec)
	if _, code, err := svc.BatchUpdateDocumentStatus(t.Context(), "tenant-1", "kb-1", "0", []string{"doc-1"}); err != nil || code != common.CodeSuccess {
		t.Fatalf("code %v err %v", code, err)
	}
	if len(rec.writes) != 0 {
		t.Fatalf("a plain dataset wrote vision payloads: %v", rec.writes)
	}
}

// TestDocumentStatusToggleReportsVisionFailure pins the fork's per-document
// error (document_api.py:2216-2222): the failure is reported, the status stays
// changed, and the text update had already happened.
func TestDocumentStatusToggleReportsVisionFailure(t *testing.T) {
	seedVisionStatusDoc(t, true)
	rec := &visionRecorder{fail: true}
	engine := newVisionStatusEngine(t, rec)
	svc := testDocumentService(t)
	svc.docEngine = engine
	result, code, err := svc.BatchUpdateDocumentStatus(t.Context(), "tenant-1", "kb-1", "0", []string{"doc-1"})
	if err == nil || code != common.CodeServerError {
		t.Fatalf("code %v err %v, want a partial failure", code, err)
	}
	entry, _ := result["doc-1"].(map[string]string)
	if !strings.HasPrefix(entry["error"], "Vision availability update failed") {
		t.Fatalf("result %v", result)
	}
	if len(engine.updateValues) != 1 {
		t.Fatal("the text update must precede the vision update")
	}
	var doc entity.Document
	if err := dao.DB.First(&doc, "id = ?", "doc-1").Error; err != nil || doc.Status == nil || *doc.Status != "0" {
		t.Fatalf("status %v err %v, want 0 kept", doc.Status, err)
	}
}
