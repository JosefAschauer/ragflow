package task

import (
	"context"
	"encoding/json"
	"reflect"
	"strings"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/component/globals"
)

// TestNewPipelineExecutor_AcceptsDebugTaskContext verifies the preview
// contract: a TaskContext with an empty KB.ID is valid because a preview
// carries no knowledgebase. KB.ID == "" never occurs in ingestion, which
// always supplies a KB.
func TestNewPipelineExecutor_AcceptsDebugTaskContext(t *testing.T) {
	ctx := makeTaskCtx()
	ctx.KB = entity.Knowledgebase{ID: ""}
	ctx.Doc.KbID = ""
	if _, err := NewPipelineExecutor(ctx, "flow-1", 0, testPipelineDeps()); err != nil {
		t.Fatalf("debug TaskContext rejected: %v", err)
	}
}

// TestBuildLogDSL_PreviewKeepsOutputs locks the preview (ResultSink) branch:
// buildLogDSL calls ResultSink.SetResult with the FULL result DSL (business
// data in obj.params.outputs), while the DSL it returns for persistence still
// carries no business data. A preview never persists, so the outputs only
// travel to Redis via SetResult.
func TestBuildLogDSL_PreviewKeepsOutputs(t *testing.T) {
	const dsl = `{"components": {"a": {"obj": {"component_name": "my.Parser", "params": {}}, "downstream": ["b"]}}}`
	output := map[string]any{
		"a": map[string]any{"chunks": []any{map[string]any{"text": "hello"}}, "_elapsed_time": 0.35},
	}

	cap := &capturingSink{}
	exec := &PipelineExecutor{progressSink: cap}
	logDSL := exec.buildLogDSL(dsl, output)

	// The ResultSink preview must carry the full outputs (business data).
	if cap.got == nil {
		t.Fatal("buildLogDSL must call ResultSink.SetResult for a dry-run (ResultSink) sink")
	}
	caps, _ := cap.got["components"].(map[string]any)
	ca, _ := caps["a"].(map[string]any)
	caObj, _ := ca["obj"].(map[string]any)
	caParams, _ := caObj["params"].(map[string]any)
	if _, ok := caParams["outputs"]; !ok {
		t.Error("dry-run preview DSL must carry obj.params.outputs (business data)")
	}

	// Persisted copy returned by buildLogDSL still must NOT carry business data.
	var parsed map[string]any
	if err := json.Unmarshal([]byte(logDSL), &parsed); err != nil {
		t.Fatalf("persisted log DSL must be valid JSON: %v", err)
	}
	pc, _ := parsed["components"].(map[string]any)
	pa, _ := pc["a"].(map[string]any)
	paObj, _ := pa["obj"].(map[string]any)
	paParams, _ := paObj["params"].(map[string]any)
	if _, ok := paParams["outputs"]; ok {
		t.Error("persisted log DSL must NOT carry business data even when a ResultSink preview exists")
	}
}

// TestIsPreviewRun_KnowledgebaseSignal pins the preview signal (P-T1): the
// preview constructor's empty KB marks a preview; a context shaped like
// LoadFromIngestionTask's (a loaded knowledgebase) does not.
func TestIsPreviewRun_KnowledgebaseSignal(t *testing.T) {
	if !NewDebugTaskContext("t1", "canvas-1", "doc.pdf", nil).isPreviewRun() {
		t.Fatal("NewDebugTaskContext must be a preview run")
	}
	if makeTaskCtx().isPreviewRun() {
		t.Fatal("an ingestion-shaped context (KB loaded) must not be a preview run")
	}
}

// TestExecute_PreviewSkipsResolvedPipelinePersist pins S3 (P-T2): a preview
// context that carries an ingestion task with a pipeline log id (the shape
// under which persistResolvedPipeline would write) still writes nothing to the
// pipeline log, inserts no chunk and returns its chunks.
func TestExecute_PreviewSkipsResolvedPipelinePersist(t *testing.T) {
	restore := setupPipelineExecutorTestDB(t)
	defer restore()
	logID := "preview-log-1"
	if err := dao.DB.Create(&entity.PipelineOperationLog{
		ID:              logID,
		DocumentID:      "doc-1",
		TenantID:        "tenant-1",
		KbID:            "kb-1",
		ParserID:        "naive",
		DocumentName:    "doc.pdf",
		DocumentSuffix:  ".pdf",
		DocumentType:    "pdf",
		SourceFrom:      "local",
		OperationStatus: string(entity.TaskStatusRunning),
		TaskType:        string(entity.PipelineTaskTypeParse),
	}).Error; err != nil {
		t.Fatalf("seed pipeline log: %v", err)
	}

	taskCtx := NewDebugTaskContext("tenant-1", "canvas-1", "doc.pdf", []byte("page one"))
	taskCtx.IngestionTask = &entity.IngestionTask{PipelineLogID: &logID}
	exec := mustNewPipelineExecutor(t, taskCtx, "canvas-1", 0)
	exec.purgeTaskState = func(context.Context, string) error { return nil }
	exec.WithLoadDSLFunc(func(context.Context, string) (string, string, error) {
		return "dsl", "canvas-1", nil
	})
	exec.WithRunPipelineFunc(func(_ context.Context, dsl string) (map[string]any, string, error) {
		return map[string]any{"chunks": []map[string]any{{"id": "c1", "text": "one"}}}, dsl, nil
	})
	inserted := false
	exec.WithInsertFunc(func(context.Context, []map[string]any, string, string) ([]string, error) {
		inserted = true
		return nil, nil
	})

	result, err := exec.Execute(t.Context())
	if err != nil {
		t.Fatalf("Execute: %v", err)
	}
	if result == nil || len(result.Chunks) != 1 {
		t.Fatalf("preview result chunks = %#v, want 1 chunk", result)
	}
	if inserted {
		t.Fatal("a preview run must not insert chunks")
	}
	var run entity.PipelineOperationLog
	if err := dao.DB.First(&run, "id = ?", logID).Error; err != nil {
		t.Fatalf("load pipeline log: %v", err)
	}
	if run.PipelineID != nil || run.PipelineVersionID != nil {
		t.Fatalf("a preview run wrote the resolved pipeline onto the log: pipeline=%v version=%v", run.PipelineID, run.PipelineVersionID)
	}
}

// TestLabPreparePreviewInputs pins the preview run inputs (P-T3): a preview
// gets binary, name, file_type, the chunk cap and the parser page cap; a
// persist run gets neither binary nor caps and its parserConfig is unchanged.
func TestLabPreparePreviewInputs(t *testing.T) {
	const dsl = `{"components": {"Parser:A": {"obj": {"component_name": "Parser", "params": {}}}}}`
	body := []byte("%PDF-1.4 preview")

	preview := &PipelineExecutor{taskCtx: NewDebugTaskContext("t1", "canvas-1", "doc.pdf", body)}
	inputs := map[string]any{"file": body}
	cfg := preview.labPreparePreviewInputs(dsl, inputs, map[string]any{})
	if b, _ := inputs["binary"].([]byte); string(b) != string(body) {
		t.Fatalf("preview binary = %#v, want the uploaded bytes", inputs["binary"])
	}
	if inputs["name"] != "doc.pdf" || inputs["file_type"] != "pdf" {
		t.Fatalf("preview name/file_type = %v/%v", inputs["name"], inputs["file_type"])
	}
	if inputs[globals.DebugChunkCapKey] != DebugChunkCapDefault {
		t.Fatalf("preview chunk cap = %v, want %d", inputs[globals.DebugChunkCapKey], DebugChunkCapDefault)
	}
	cpn, _ := cfg["Parser:A"].(map[string]any)
	fam, _ := cpn["pdf"].(map[string]any)
	if !reflect.DeepEqual(fam["pages"], []any{[]any{1, debugPageCapPages}}) {
		t.Fatalf("preview page cap = %#v, want [[1, %d]]", cfg, debugPageCapPages)
	}

	persistCtx := makeTaskCtx()
	persistCtx.File = body
	persist := &PipelineExecutor{taskCtx: persistCtx}
	pInputs := map[string]any{"file": body}
	pCfg := persist.labPreparePreviewInputs(dsl, pInputs, map[string]any{})
	if _, has := pInputs["binary"]; has {
		t.Fatal("a persist run must not receive preview binary")
	}
	if _, has := pInputs[globals.DebugChunkCapKey]; has {
		t.Fatal("a persist run must not receive the preview chunk cap")
	}
	if len(pCfg) != 0 || len(pInputs) != 1 {
		t.Fatalf("persist inputs/config changed: inputs=%v cfg=%v", pInputs, pCfg)
	}
}

// TestLoadDSLFromCanvas_PreviewUsesLatestVersion pins the loader the preview
// depends on (P-T6): a preview context (empty PipelineVersionID) on a
// dataflow_canvas runs the newest version row, not the user_canvas draft
// column. No U9 code changes the loader; the pin records the dependency.
func TestLoadDSLFromCanvas_PreviewUsesLatestVersion(t *testing.T) {
	teardown := setupVersionTestDB(t)
	defer teardown()
	db := dao.DB
	if err := db.Create(&entity.UserCanvas{
		ID:             "flow-p",
		CanvasCategory: "dataflow_canvas",
		Title:          strPtr("flow"),
		DSL:            entity.JSONMap{"components": []any{map[string]any{"id": "stale-draft"}}},
	}).Error; err != nil {
		t.Fatalf("seed canvas: %v", err)
	}
	seedVersion(t, db, "flow-p", "v-old", entity.JSONMap{"components": []any{map[string]any{"id": "old"}}}, 100)
	seedVersion(t, db, "flow-p", "v-new", entity.JSONMap{"components": []any{map[string]any{"id": "new"}}}, 200)

	taskCtx := NewDebugTaskContext("tenant-1", "flow-p", "doc.pdf", []byte("x"))
	exec := mustNewPipelineExecutor(t, taskCtx, "flow-p", 0)
	dsl, _, err := exec.loadDSLFromCanvas(context.Background(), "flow-p")
	if err != nil {
		t.Fatalf("loadDSLFromCanvas: %v", err)
	}
	if !strings.Contains(dsl, "\"id\":\"new\"") || strings.Contains(dsl, "stale-draft") {
		t.Fatalf("preview loaded %s, want the newest version row", dsl)
	}
}
