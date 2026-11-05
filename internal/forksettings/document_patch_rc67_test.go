package forksettings

import "testing"

// TestDocumentPatchResetDropsTheEnrichmentTrigger pins inv-224 (RC-67, fork
// document_api.py `if not reparse_needed`): a PATCH that changes parser_config
// and resets the document queues no enrichment backfill (the reset wipes the
// chunks it would enrich); the same config change without a reset does.
func TestDocumentPatchResetDropsTheEnrichmentTrigger(t *testing.T) {
	for _, c := range []struct {
		name, body, pipeline string
		wantReset            bool
	}{
		{name: "template-group change", body: `{"parser_config":{"compilation_template_group_id":["g1"]}}`, wantReset: true},
		{name: "OCR-override change", body: `{"parser_config":{"ocr_override":{"mode":"explicit","languages":["de"],"scan_policy":"auto"}}}`, wantReset: true},
		{name: "pipeline_id", body: `{"pipeline_id":"p1","parser_config":{"chunk_token_num":256}}`, wantReset: true},
		{name: "different chunk_method", body: `{"chunk_method":"book","parser_config":{"chunk_token_num":256}}`, wantReset: true},
		{name: "same chunk_method on a pipeline document", body: `{"chunk_method":"naive","parser_config":{"chunk_token_num":256}}`,
			pipeline: "p1", wantReset: true},
		{name: "config change without a reset", body: `{"parser_config":{"chunk_token_num":256}}`, wantReset: false},
	} {
		t.Run(c.name, func(t *testing.T) {
			doc := DocumentRow{ParserID: "naive", PipelineID: c.pipeline, Name: "a.pdf"}
			plan, err := PlanDocumentPatch(decoded(t, c.body), doc, decoded(t, `{"chunk_token_num":7}`), ProductionEnv(),
				func(string) ([]string, error) { return nil, nil })
			if err != nil || plan.Refusal != nil {
				t.Fatalf("plan = %+v, %v", plan, err)
			}
			resets, triggers, writes := 0, 0, 0
			for _, s := range plan.Steps {
				switch s.Kind {
				case StepReset:
					resets++
				case StepEnrichmentTrigger:
					triggers++
				case StepWriteConfig:
					writes++
				}
			}
			if writes == 0 {
				t.Fatalf("no config write in %+v", plan.Steps)
			}
			if (resets > 0) != c.wantReset {
				t.Fatalf("resets = %d, want reset %v", resets, c.wantReset)
			}
			if wantTrigger := !c.wantReset; (triggers == 1) != wantTrigger || triggers > 1 {
				t.Fatalf("enrichment triggers = %d with reset %v; want %v", triggers, c.wantReset, wantTrigger)
			}
		})
	}
}
