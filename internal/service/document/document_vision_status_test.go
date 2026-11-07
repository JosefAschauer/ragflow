package document

import (
	"context"
	"encoding/json"
	"errors"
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
	// failPath, when set, restricts fail to requests whose path contains it.
	failPath string
	// healAfterFail clears fail once a request has been refused.
	healAfterFail bool
	// onRequest runs under the lock on every non-exists request, before the
	// fail decision (a test hook for racing events).
	onRequest func()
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
		if rec.onRequest != nil {
			rec.onRequest()
		}
		if rec.fail && (rec.failPath == "" || strings.Contains(r.URL.Path, rec.failPath)) {
			if rec.healAfterFail {
				rec.fail = false
			}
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
	ensureTestTenantOwner(t, "tenant-1", "tenant-1")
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
		result, code, err := svc.BatchUpdateDocumentStatus(documentTestContextFor(t.Context(), "tenant-1"), "kb-1", step.status, []string{"doc-1"})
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
	if _, code, err := svc.BatchUpdateDocumentStatus(documentTestContextFor(t.Context(), "tenant-1"), "kb-1", "0", []string{"doc-1"}); err != nil || code != common.CodeSuccess {
		t.Fatalf("code %v err %v", code, err)
	}
	if len(rec.writes) != 0 {
		t.Fatalf("a plain dataset wrote vision payloads: %v", rec.writes)
	}
}

// docStatusError is the per-document error a batch status toggle reported.
func docStatusError(result map[string]interface{}, docID string) string {
	entry, _ := result[docID].(map[string]string)
	return entry["error"]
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
	result, code, err := svc.BatchUpdateDocumentStatus(documentTestContextFor(t.Context(), "tenant-1"), "kb-1", "0", []string{"doc-1"})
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
	if result, code, err := svc.BatchUpdateDocumentStatus(documentTestContextFor(t.Context(), "tenant-1"), "kb-1", "0", []string{"doc-1"}); err == nil ||
		code != common.CodeServerError || !strings.HasPrefix(docStatusError(result, "doc-1"), "Vision availability update failed") {
		t.Fatalf("failing toggle = %v, %v, %v; want the vision failure", result, code, err)
	}
	rec.mu.Lock()
	rec.fail = false
	rec.mu.Unlock()
	result, code, err := svc.BatchUpdateDocumentStatus(documentTestContextFor(t.Context(), "tenant-1"), "kb-1", "0", []string{"doc-1"})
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
	ensureTestTenantOwner(t, "tenant-1", "tenant-1")
	insertTestKB(t, "kb-1", "tenant-1", 1, 0, 0)
	insertTestDoc(t, "doc-1", "kb-1", 0, 0)
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-1", Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	rec := &visionRecorder{fail: true}
	svc := testDocumentService(t)
	svc.docEngine = newVisionStatusEngine(t, rec)
	if _, code, err := svc.BatchUpdateDocumentStatus(documentTestContextFor(t.Context(), "tenant-1"), "kb-1", "0", []string{"doc-1"}); err != nil || code != common.CodeSuccess {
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
	// The real caller reads the document per request: a retry that only works
	// with a stale in-memory status proves nothing.
	doc = entity.Document{}
	if err := dao.DB.First(&doc, "id = ?", "doc-1").Error; err != nil {
		t.Fatal(err)
	}
	if doc.Status == nil || *doc.Status != "1" {
		t.Fatalf("re-read status %v, want 1 restored", doc.Status)
	}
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

func recordedVisionAvailability(rec *visionRecorder, pathPart string) []float64 {
	rec.mu.Lock()
	defer rec.mu.Unlock()
	var out []float64
	for i, p := range rec.paths {
		if strings.Contains(p, pathPart) {
			out = append(out, rec.writes[i]["payload"].(map[string]any)["available_int"].(float64))
		}
	}
	return out
}

// TestDocumentStatusTogglePartialVisionFailureRestoresTheWrittenCollection pins
// the vision restore: the per-dataset collection took the toggle, the legacy one
// failed, and the restore writes the previous availability back to the
// per-dataset collection. The legacy restore fails again and the batch error
// reports it.
func TestDocumentStatusTogglePartialVisionFailureRestoresTheWrittenCollection(t *testing.T) {
	seedVisionStatusDoc(t, true)
	rec := &visionRecorder{fail: true, failPath: "ragflow_tenant-1_vision"}
	svc := testDocumentService(t)
	svc.docEngine = newVisionStatusEngine(t, rec)
	result, code, err := svc.BatchUpdateDocumentStatus(documentTestContextFor(t.Context(), "tenant-1"), "kb-1", "0", []string{"doc-1"})
	if err == nil || code != common.CodeServerError {
		t.Fatalf("code %v err %v", code, err)
	}
	entry, _ := result["doc-1"].(map[string]string)
	if !strings.Contains(entry["error"], "vision availability restore failed") {
		t.Fatalf("result %v, want the failed restore reported", result)
	}
	got := recordedVisionAvailability(rec, "ragflow_tenant-1_kb-1_vision")
	if len(got) != 2 || got[0] != 0 || got[1] != 1 {
		t.Fatalf("per-dataset availability writes %v, want the toggle 0 then the restore 1", got)
	}
	if got := documentStatus(t); got != "1" {
		t.Fatalf("status %s, want 1 restored", got)
	}
}

// TestDocumentStatusToggleRevertSurvivesACancelledRequest pins R2-1: the request
// context is cancelled while the vision store is written; the restore still runs.
func TestDocumentStatusToggleRevertSurvivesACancelledRequest(t *testing.T) {
	for _, path := range []string{"batch", "single"} {
		t.Run(path, func(t *testing.T) {
			seedVisionStatusDoc(t, true)
			ctx, cancel := context.WithCancel(t.Context())
			defer cancel()
			rec := &visionRecorder{fail: true, healAfterFail: true, onRequest: cancel}
			engine := newVisionStatusEngine(t, rec)
			svc := testDocumentService(t)
			svc.docEngine = engine
			var err error
			if path == "batch" {
				_, _, err = svc.BatchUpdateDocumentStatus(documentTestContextFor(ctx, "tenant-1"), "kb-1", "0", []string{"doc-1"})
			} else {
				var doc entity.Document
				var kb entity.Knowledgebase
				if e := dao.DB.First(&doc, "id = ?", "doc-1").Error; e != nil {
					t.Fatal(e)
				}
				if e := dao.DB.First(&kb, "id = ?", "kb-1").Error; e != nil {
					t.Fatal(e)
				}
				err = svc.updateDocumentStatusOnly(ctx, &doc, &kb, 0)
			}
			if err == nil {
				t.Fatal("the toggle reported success")
			}
			if ctx.Err() == nil {
				t.Fatal("the request context was not cancelled")
			}
			if got := documentStatus(t); got != "1" {
				t.Fatalf("status %s after a cancelled request, want 1 restored", got)
			}
			if got := lastTextAvailability(t, engine); got != 1 {
				t.Fatalf("text availability %v, want 1 restored", got)
			}
			if got := recordedVisionAvailability(rec, "_vision"); len(got) != 2 || got[0] != 1 || got[1] != 1 {
				t.Fatalf("vision writes %v, want the restore of both collections to 1", got)
			}
		})
	}
}

// TestDocumentStatusToggleRevertReportsAFailedStatusRestore pins that a failed
// SQL restore is part of the returned error, not only logged.
func TestDocumentStatusToggleRevertReportsAFailedStatusRestore(t *testing.T) {
	seedVisionStatusDoc(t, true)
	rec := &visionRecorder{fail: true, onRequest: func() {
		if err := dao.DB.Exec("DROP TABLE document").Error; err != nil {
			panic(err)
		}
	}}
	svc := testDocumentService(t)
	svc.docEngine = newVisionStatusEngine(t, rec)
	result, _, err := svc.BatchUpdateDocumentStatus(documentTestContextFor(t.Context(), "tenant-1"), "kb-1", "0", []string{"doc-1"})
	if err == nil {
		t.Fatal("the toggle reported success")
	}
	entry, _ := result["doc-1"].(map[string]string)
	if !strings.Contains(entry["error"], "status restore failed") {
		t.Fatalf("result %v, want the failed status restore reported", result)
	}
}

// TestDocumentStatusToggleRevertKeepsAConcurrentToggle pins R2-2: the SQL restore
// applies only while the status is still the value this request wrote, and the
// stores are then left to the request that changed it.
func TestDocumentStatusToggleRevertKeepsAConcurrentToggle(t *testing.T) {
	seedVisionStatusDoc(t, true)
	rec := &visionRecorder{fail: true, onRequest: func() {
		if err := dao.DB.Exec("UPDATE document SET status = '2' WHERE id = 'doc-1'").Error; err != nil {
			panic(err)
		}
	}}
	engine := newVisionStatusEngine(t, rec)
	svc := testDocumentService(t)
	svc.docEngine = engine
	if result, code, err := svc.BatchUpdateDocumentStatus(documentTestContextFor(t.Context(), "tenant-1"), "kb-1", "0", []string{"doc-1"}); err == nil ||
		code != common.CodeServerError || !strings.HasPrefix(docStatusError(result, "doc-1"), "Vision availability update failed") {
		t.Fatalf("toggle = %v, %v, %v; want the vision failure", result, code, err)
	}
	if got := documentStatus(t); got != "2" {
		t.Fatalf("status %s, want the concurrent toggle's 2 left alone", got)
	}
	if len(engine.updateValues) != 1 {
		t.Fatalf("text updates %v, want only the toggle (no restore over the other request)", engine.updateValues)
	}
}

type failingTextEngine struct {
	*visionStatusEngine
	failCalls map[int]bool
	calls     int
}

func (e *failingTextEngine) UpdateChunks(ctx context.Context, condition map[string]interface{}, newValue map[string]interface{}, index, kb string) error {
	e.calls++
	if e.failCalls[e.calls] {
		return errors.New("text store down")
	}
	return e.visionStatusEngine.UpdateChunks(ctx, condition, newValue, index, kb)
}

// TestDocumentStatusToggleRestoresOnTextFailure pins that the text-failure and
// nil-engine branches of the batch path and the text failure of the single path
// use the same revert as the vision branch.
func TestDocumentStatusToggleRestoresOnTextFailure(t *testing.T) {
	t.Run("batch text failure", func(t *testing.T) {
		seedVisionStatusDoc(t, true)
		engine := &failingTextEngine{visionStatusEngine: newVisionStatusEngine(t, &visionRecorder{}), failCalls: map[int]bool{1: true}}
		svc := testDocumentService(t)
		svc.docEngine = engine
		result, _, err := svc.BatchUpdateDocumentStatus(documentTestContextFor(t.Context(), "tenant-1"), "kb-1", "0", []string{"doc-1"})
		entry, _ := result["doc-1"].(map[string]string)
		if err == nil || !strings.HasPrefix(entry["error"], "Document store update failed") {
			t.Fatalf("err %v result %v", err, result)
		}
		if got := documentStatus(t); got != "1" {
			t.Fatalf("status %s, want 1 restored", got)
		}
		if got := lastTextAvailability(t, engine.visionStatusEngine); got != 1 {
			t.Fatalf("text availability %v, want the restore to 1 (earlier batches may be written)", got)
		}
	})
	t.Run("batch text failure and failed restore", func(t *testing.T) {
		seedVisionStatusDoc(t, true)
		engine := &failingTextEngine{visionStatusEngine: newVisionStatusEngine(t, &visionRecorder{}), failCalls: map[int]bool{1: true, 2: true}}
		svc := testDocumentService(t)
		svc.docEngine = engine
		result, _, _ := svc.BatchUpdateDocumentStatus(documentTestContextFor(t.Context(), "tenant-1"), "kb-1", "0", []string{"doc-1"})
		entry, _ := result["doc-1"].(map[string]string)
		if !strings.Contains(entry["error"], "text availability restore failed") {
			t.Fatalf("result %v, want the failed restore reported", result)
		}
	})
	t.Run("batch nil engine", func(t *testing.T) {
		seedVisionStatusDoc(t, true)
		svc := testDocumentService(t)
		result, _, err := svc.BatchUpdateDocumentStatus(documentTestContextFor(t.Context(), "tenant-1"), "kb-1", "0", []string{"doc-1"})
		entry, _ := result["doc-1"].(map[string]string)
		if err == nil || !strings.Contains(entry["error"], "document engine not initialized") {
			t.Fatalf("err %v result %v", err, result)
		}
		if got := documentStatus(t); got != "1" {
			t.Fatalf("status %s, want 1 restored", got)
		}
	})
	t.Run("single text failure", func(t *testing.T) {
		seedVisionStatusDoc(t, false)
		engine := &failingTextEngine{visionStatusEngine: newVisionStatusEngine(t, &visionRecorder{}), failCalls: map[int]bool{1: true}}
		svc := testDocumentService(t)
		svc.docEngine = engine
		var doc entity.Document
		var kb entity.Knowledgebase
		if err := dao.DB.First(&doc, "id = ?", "doc-1").Error; err != nil {
			t.Fatal(err)
		}
		if err := dao.DB.First(&kb, "id = ?", "kb-1").Error; err != nil {
			t.Fatal(err)
		}
		if err := svc.updateDocumentStatusOnly(t.Context(), &doc, &kb, 0); err == nil {
			t.Fatal("the toggle reported success")
		}
		if got := documentStatus(t); got != "1" {
			t.Fatalf("status %s, want 1 restored", got)
		}
		if got := lastTextAvailability(t, engine.visionStatusEngine); got != 1 {
			t.Fatalf("text availability %v, want the restore to 1", got)
		}
	})
}
