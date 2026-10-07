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

func documentStatus(t *testing.T) string {
	t.Helper()
	var doc entity.Document
	if err := dao.DB.First(&doc, "id = ?", "doc-1").Error; err != nil || doc.Status == nil {
		t.Fatalf("status %v err %v", doc.Status, err)
	}
	return *doc.Status
}

func lastTextAvailability(t *testing.T, engine *visionStatusEngine) any {
	t.Helper()
	if len(engine.updateValues) == 0 {
		t.Fatal("no text availability update")
	}
	return engine.updateValues[len(engine.updateValues)-1]["available_int"]
}

// TestDocumentStatusToggleReportsVisionFailure pins that a vision failure is
// reported per document and undone: the status and the text availability return
// to their previous values (the fork keeps the status changed, F-V-2), and the
// text update had happened before the vision update.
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
	if len(engine.updateValues) != 2 || engine.updateValues[0]["available_int"] != 0 {
		t.Fatalf("text updates %v, want the toggle to 0 then the restore", engine.updateValues)
	}
	if got := lastTextAvailability(t, engine); got != 1 {
		t.Fatalf("text availability after the failure = %v, want the previous 1", got)
	}
	if got := documentStatus(t); got != "1" {
		t.Fatalf("status %s, want 1 restored", got)
	}
}

// TestDocumentStatusToggleRetryAfterVisionRecovery pins the repair path: the
// retry of a failed toggle is not an equal-status no-op, so it writes the vision
// points once the store is back.
func TestDocumentStatusToggleRetryAfterVisionRecovery(t *testing.T) {
	seedVisionStatusDoc(t, true)
	rec := &visionRecorder{fail: true}
	engine := newVisionStatusEngine(t, rec)
	svc := testDocumentService(t)
	svc.docEngine = engine
	if _, _, err := svc.BatchUpdateDocumentStatus(t.Context(), "tenant-1", "kb-1", "0", []string{"doc-1"}); err == nil {
		t.Fatal("the failing toggle reported success")
	}
	rec.mu.Lock()
	rec.fail = false
	rec.mu.Unlock()
	result, code, err := svc.BatchUpdateDocumentStatus(t.Context(), "tenant-1", "kb-1", "0", []string{"doc-1"})
	if err != nil || code != common.CodeSuccess {
		t.Fatalf("retry: code %v err %v result %v", code, err, result)
	}
	if len(rec.writes) != 2 {
		t.Fatalf("retry wrote %d vision payloads, want 2", len(rec.writes))
	}
	if payload := rec.writes[1]["payload"].(map[string]any); payload["available_int"].(float64) != 0 {
		t.Fatalf("vision payload %v, want available_int 0", payload)
	}
	if got := documentStatus(t); got != "0" {
		t.Fatalf("status %s, want 0", got)
	}
}

// TestDocumentStatusToggleSkipsVisionForEmptyDocuments pins the fork's batch
// guard (document_api.py:2192): a document without chunks reaches neither store.
func TestDocumentStatusToggleSkipsVisionForEmptyDocuments(t *testing.T) {
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertTestKB(t, "kb-1", "tenant-1", 1, 0, 0)
	insertTestDoc(t, "doc-1", "kb-1", 0, 0)
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-1", Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	rec := &visionRecorder{fail: true}
	svc := testDocumentService(t)
	svc.docEngine = newVisionStatusEngine(t, rec)
	if _, code, err := svc.BatchUpdateDocumentStatus(t.Context(), "tenant-1", "kb-1", "0", []string{"doc-1"}); err != nil || code != common.CodeSuccess {
		t.Fatalf("code %v err %v: a document without chunks must not need the vision store", code, err)
	}
}

// TestUpdateDocumentStatusOnly pins the single-document path: the vision points
// follow the text availability unconditionally, a failure restores the status
// and the text availability, and the retry after recovery succeeds.
func TestUpdateDocumentStatusOnly(t *testing.T) {
	seedVisionStatusDoc(t, true)
	rec := &visionRecorder{fail: true}
	engine := newVisionStatusEngine(t, rec)
	svc := testDocumentService(t)
	svc.docEngine = engine
	var doc entity.Document
	if err := dao.DB.First(&doc, "id = ?", "doc-1").Error; err != nil {
		t.Fatal(err)
	}
	var kb entity.Knowledgebase
	if err := dao.DB.First(&kb, "id = ?", "kb-1").Error; err != nil {
		t.Fatal(err)
	}
	err := svc.updateDocumentStatusOnly(t.Context(), &doc, &kb, 0)
	if err == nil || !strings.Contains(err.Error(), "vision availability update failed") {
		t.Fatalf("err %v, want the vision failure", err)
	}
	if got := documentStatus(t); got != "1" {
		t.Fatalf("status %s after the failure, want 1 restored", got)
	}
	if got := lastTextAvailability(t, engine); got != 1 {
		t.Fatalf("text availability %v after the failure, want 1", got)
	}
	rec.mu.Lock()
	rec.fail = false
	rec.mu.Unlock()
	if err := svc.updateDocumentStatusOnly(t.Context(), &doc, &kb, 0); err != nil {
		t.Fatalf("retry: %v", err)
	}
	if len(rec.writes) != 2 {
		t.Fatalf("retry wrote %d vision payloads, want 2", len(rec.writes))
	}
	if got := documentStatus(t); got != "0" {
		t.Fatalf("status %s after the retry, want 0", got)
	}
	// A toggle to the status the document already has changes nothing.
	doc.Status = sptr("0")
	before := len(rec.writes)
	if err := svc.updateDocumentStatusOnly(t.Context(), &doc, &kb, 0); err != nil || len(rec.writes) != before {
		t.Fatalf("equal-status toggle: err %v writes %d -> %d", err, before, len(rec.writes))
	}
}
