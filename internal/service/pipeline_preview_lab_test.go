package service

import (
	"context"
	"errors"
	"runtime/debug"
	"strings"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	pipelinepkg "ragflow/internal/ingestion/pipeline"
	"ragflow/internal/license"
)

func previewGateCanvases() map[string]entity.UserCanvas {
	// The dataflow row carries no ingestion component, so only the category
	// gate can refuse it; the mixed row is refused by the component gate.
	empty := entity.JSONMap{"components": map[string]any{}}
	file := entity.JSONMap{"components": map[string]any{"file": map[string]any{"obj": map[string]any{"component_name": "File"}}}}
	return map[string]entity.UserCanvas{
		"agent":    {ID: "gate-agent", UserID: "user-1", CanvasCategory: "agent_canvas", DSL: empty},
		"dataflow": {ID: "gate-flow", UserID: "user-1", CanvasCategory: "dataflow_canvas", DSL: empty},
		"mixed":    {ID: "gate-mixed", UserID: "user-1", CanvasCategory: "agent_canvas", DSL: file},
	}
}

func seedPreviewGateCanvases(t *testing.T) context.Context {
	t.Helper()
	db := setupServiceTestDB(t)
	if err := db.AutoMigrate(&entity.UserCanvas{}, &entity.UserCanvasVersion{}, &entity.UserTenant{}); err != nil {
		t.Fatal(err)
	}
	previous := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previous })
	for _, cv := range previewGateCanvases() {
		if err := db.Create(&cv).Error; err != nil {
			t.Fatal(err)
		}
	}
	return serviceTestContext(t, "user-1", "user-1")
}

// agentbotLogsGate calls AgentbotLogs and reports whether the call passed the
// preview gate. The unit tier has no Kvrocks client, so a call that passes the
// gate panics in the Kvrocks read that follows it; that panic, located in the
// kvrocks package, is the "passed" signal, and so is CodeSuccess. Any other
// return (CodeForbidden from the gate, CodeDataError from a canvas that did not
// load) did not pass.
func agentbotLogsGate(t *testing.T, ctx context.Context, agentID string) (code common.ErrorCode, passed bool) {
	t.Helper()
	defer func() {
		if r := recover(); r != nil {
			stack := string(debug.Stack())
			if !strings.Contains(stack, "internal/engine/kvrocks") {
				t.Fatalf("AgentbotLogs panicked outside the Kvrocks read: %v\n%s", r, stack)
			}
			passed = true
		}
	}()
	_, code, _ = NewBotService(nil).AgentbotLogs(ctx, agentID, "m1")
	return code, code == common.CodeSuccess
}

// TestAgentbotLogs_PreviewGateOpenForCanvasRows pins P-S1 (gate parity only;
// the array-vs-map decode defect is RC-646): agentbot logs of an agent,
// dataflow or mixed canvas row pass the preview gate.
func TestAgentbotLogs_PreviewGateOpenForCanvasRows(t *testing.T) {
	ctx := seedPreviewGateCanvases(t)
	for name, cv := range previewGateCanvases() {
		if code, passed := agentbotLogsGate(t, ctx, cv.ID); !passed {
			t.Errorf("%s: AgentbotLogs refused by the preview gate (code %d)", name, code)
		}
	}
}

// TestRunAgent_RejectsIngestionCanvases pins P-S2: RunAgent keeps both
// upstream gates: a dataflow canvas and an agent canvas holding an ingestion
// component answer ErrFeatureDisabled (R2).
func TestRunAgent_RejectsIngestionCanvases(t *testing.T) {
	ctx := seedPreviewGateCanvases(t)
	for _, name := range []string{"dataflow", "mixed"} {
		cv := previewGateCanvases()[name]
		_, err := NewAgentService().RunAgent(ctx, cv.ID, "", "", "hi", nil)
		if !errors.Is(err, license.ErrFeatureDisabled) {
			t.Errorf("%s: RunAgent err = %v, want ErrFeatureDisabled", name, err)
		}
	}
}

// TestLabPipelinePreviewEnabled_RefusesBuiltins pins G9: canvas rows are
// served; a built-in registry id is not (R4).
func TestLabPipelinePreviewEnabled_RefusesBuiltins(t *testing.T) {
	registry, err := pipelinepkg.DefaultRegistry()
	if err != nil || len(registry.Refs()) == 0 {
		t.Fatalf("registry: %v", err)
	}
	if LabPipelinePreviewEnabled(registry.Refs()[0]) {
		t.Fatal("a built-in pipeline id must stay refused")
	}
	if !LabPipelinePreviewEnabled("a-canvas-row-id") {
		t.Fatal("a canvas row id must be served")
	}
}
