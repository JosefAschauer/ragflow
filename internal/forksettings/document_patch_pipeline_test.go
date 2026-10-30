package forksettings

import "testing"

// TestDocumentPatchSameMethodClearsAStoredPipeline pins the chunk-method
// dialog's save (D24 slice B, D12) on the PATCH path: the same method with a
// config edit on a document that stores a pipeline_id resets only the
// pipeline (the parser stays); without a stored pipeline nothing is reset.
func TestDocumentPatchSameMethodClearsAStoredPipeline(t *testing.T) {
	const body = `{"chunk_method":"naive","parser_config":{"chunk_token_num":256}}`
	for _, c := range []struct {
		name, pipeline string
		wantReset      bool
	}{
		{name: "stored pipeline", pipeline: "p1", wantReset: true},
		{name: "no stored pipeline", pipeline: "", wantReset: false},
	} {
		t.Run(c.name, func(t *testing.T) {
			doc := DocumentRow{ParserID: "naive", PipelineID: c.pipeline, Name: "a.pdf"}
			plan, err := PlanDocumentPatch(decoded(t, body), doc, decoded(t, `{"chunk_token_num":7}`), ProductionEnv(),
				func(string) ([]string, error) { return nil, nil })
			if err != nil || plan.Refusal != nil {
				t.Fatalf("plan = %+v, %v", plan, err)
			}
			var resets []Reset
			for _, s := range plan.Steps {
				if s.Kind == StepReset {
					resets = append(resets, s.Reset)
				}
			}
			if !c.wantReset {
				if len(resets) != 0 {
					t.Fatalf("resets = %+v; want none", resets)
				}
				return
			}
			if len(resets) != 1 || resets[0].ParserID != nil || resets[0].PipelineID == nil || *resets[0].PipelineID != "" {
				t.Fatalf("resets = %+v; want one reset clearing only the pipeline", resets)
			}
		})
	}
}
