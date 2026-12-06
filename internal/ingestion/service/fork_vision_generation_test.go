package service

import (
	"context"
	"testing"

	"go.uber.org/zap"
	"go.uber.org/zap/zapcore"
	"go.uber.org/zap/zaptest/observer"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/visioncanonical"
)

// TestForkParseStampsTheEnrichmentRowWithTheRunsVisionGeneration pins P4
// (P-RC267 U3, G2 from a parse run): the row of a parse whose dataset is at
// vision generation 4 carries 4 in its verdict and its column, the run's
// Output.VisionGeneration.
func TestForkParseStampsTheEnrichmentRowWithTheRunsVisionGeneration(t *testing.T) {
	sidecar := &redeliverySidecar{canonical: recordedForkResult(t),
		enrichment: visioncanonical.PlanEnrichment{Enabled: true, ExpectedVersion: "7", VisionForDoc: true}}
	f := newRedeliveryFixture(t, sidecar)
	if err := f.db.Model(&entity.Knowledgebase{}).Where("id = ?", f.kbID).Update("vision_generation", 4).Error; err != nil {
		t.Fatal(err)
	}
	f.ingestor.enrichmentPublisher = &recordingTaskPublisher{}
	f.ingestor.handleAndExecute(&fakeTaskHandle{msg: common.TaskMessage{TaskID: f.taskID, TaskType: common.TaskTypeIngestionTask}})
	rows := enrichmentRowsOf(t, f.db, f.docID)
	if len(rows) != 1 {
		t.Fatalf("enrichment rows = %d, want 1", len(rows))
	}
	v, err := forkrun.DecodeEnrichmentVerdict(&rows[0])
	if err != nil {
		t.Fatal(err)
	}
	if v.VisionGeneration != 4 || rows[0].VisionGeneration != 4 {
		t.Fatalf("verdict generation %d, stamp %d; want 4", v.VisionGeneration, rows[0].VisionGeneration)
	}
}

// TestCreateEnrichmentRowRefusesAnOutputWithoutAVisionGeneration pins P4's
// nil cell: an Output without a vision generation creates no row and logs
// the row-not-created warning.
func TestCreateEnrichmentRowRefusesAnOutputWithoutAVisionGeneration(t *testing.T) {
	f := newRedeliveryFixture(t, &redeliverySidecar{canonical: recordedForkResult(t)})
	prevLogger := common.Logger
	defer func() { common.Logger = prevLogger }()
	core, logs := observer.New(zapcore.WarnLevel)
	common.Logger = zap.New(core)
	var task entity.IngestionTask
	if err := f.db.First(&task, "id = ?", f.taskID).Error; err != nil {
		t.Fatal(err)
	}
	pipeline := "log-nil"
	task.PipelineLogID = &pipeline
	f.ingestor.createEnrichmentRow(t.Context(), &task, f.docID, &forkrun.Output{
		Enrichment: visioncanonical.PlanEnrichment{Enabled: true, ExpectedVersion: "7"}})
	if rows := enrichmentRowsOf(t, f.db, f.docID); len(rows) != 0 {
		t.Fatalf("enrichment rows = %d, want none", len(rows))
	}
	warned := logs.FilterMessageSnippet("the row was not created").All()
	if len(warned) != 1 || warned[0].ContextMap()["doc_id"] != f.docID {
		t.Fatalf("warnings %+v; want one row-not-created warning for the document", logs.All())
	}
}

// TestVGSweepArmsTheBuildAtTheInputsVisionGeneration pins P9b (sol F1, G5
// handoff): the build row the sweep arms carries the input's vision
// generation, after the create and after a re-arm, not 0 or the
// knowledgebase row's.
func TestVGSweepArmsTheBuildAtTheInputsVisionGeneration(t *testing.T) {
	f := newVGFixture(t, vgOn())
	if err := f.db.Model(&entity.Knowledgebase{}).Where("id = ?", vgKB).Update("vision_generation", 7).Error; err != nil {
		t.Fatal(err)
	}
	generation := int32(4)
	f.sweep.prepare = func(_ context.Context, kb *entity.Knowledgebase) (forkrun.VisualGraphInput, error) {
		return forkrun.VisualGraphInput{TenantID: kb.TenantID, KBID: kb.ID, VisionGeneration: generation}, nil
	}
	stamp := func() int32 {
		var stamps []int32
		if err := f.db.Model(&entity.Task{}).Where("id = ?", dao.VisualGraphBuildID(vgKB)).Pluck("vision_generation", &stamps).Error; err != nil ||
			len(stamps) != 1 {
			t.Fatalf("build row stamp %v, %v", stamps, err)
		}
		return stamps[0]
	}
	for i, want := range []int32{4, 5} {
		generation = want
		f.mark()
		if step, ended := f.step(); step != vgStepBuilt || ended != dao.VisualGraphEndedSuccess {
			t.Fatalf("build %d: step %s ended %s", i, step, ended)
		}
		if got := stamp(); got != want {
			t.Fatalf("build %d: stamp %d; want %d", i, got, want)
		}
	}
}
