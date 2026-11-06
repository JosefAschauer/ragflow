package forksettings

import (
	"fmt"
	"reflect"
	"strings"
	"testing"
)

// stepNames are a plan's steps as short names: reset(parser=..,pipeline=..),
// write, write(defaults <method>), trigger.
func stepNames(steps []Step) []string {
	names := make([]string, 0, len(steps))
	for _, s := range steps {
		switch s.Kind {
		case StepReset:
			var fields []string
			if s.Reset.ParserID != nil {
				fields = append(fields, "parser="+*s.Reset.ParserID)
			}
			if s.Reset.PipelineID != nil {
				fields = append(fields, "pipeline="+*s.Reset.PipelineID)
			}
			names = append(names, "reset("+strings.Join(fields, ",")+")")
		case StepWriteConfig:
			if s.Write.DefaultsFor != "" {
				names = append(names, "write(defaults "+s.Write.DefaultsFor+")")
			} else {
				names = append(names, "write")
			}
		case StepEnrichmentTrigger:
			names = append(names, "trigger")
		default:
			names = append(names, fmt.Sprintf("step %d", s.Kind))
		}
	}
	return names
}

// TestPlanOrdersTheResetBeforeTheConfigWrite pins register RC-120's plan
// order: every reset shape runs its resets before the config writes (a reset
// that fails leaves the config the retry plans the same reset from), each
// group keeping its own order; plans without a reset are unchanged.
func TestPlanOrdersTheResetBeforeTheConfigWrite(t *testing.T) {
	const ocr = `"parser_config":{"ocr_override":{"scan_policy":"force"}}`
	for _, c := range []struct {
		name     string
		body     string
		pipeline string
		stored   string
		want     []string
	}{
		{name: "C: config-triggered", body: `{` + ocr + `}`, want: []string{"reset()", "write"}},
		{name: "P + parser_config", body: `{"pipeline_id":"","parser_config":{"chunk_token_num":9}}`,
			want: []string{"reset(pipeline=)", "write"}},
		{name: "M + parser_config", body: `{"chunk_method":"book","parser_config":{"chunk_token_num":9}}`,
			want: []string{"reset(parser=book,pipeline=)", "write"}},
		{name: "same method + C on a pipeline document", body: `{"chunk_method":"naive",` + ocr + `}`, pipeline: "p-1",
			want: []string{"reset(pipeline=)", "reset()", "write"}},
		{name: "M without parser_config", body: `{"chunk_method":"book"}`,
			want: []string{"reset(parser=book,pipeline=)", "write(defaults book)"}},
		{name: "M + an empty parser_config over an empty row: the writes keep their order", body: `{"chunk_method":"book","parser_config":{}}`,
			want: []string{"reset(parser=book,pipeline=)", "write", "write(defaults book)"}},
		{name: "no reset: config only", body: `{"parser_config":{"chunk_token_num":9}}`, stored: `{"chunk_token_num":7}`,
			want: []string{"write", "trigger"}},
		{name: "no reset: same method", body: `{"chunk_method":"naive","parser_config":{"chunk_token_num":9}}`, stored: `{"chunk_token_num":7}`,
			want: []string{"write", "trigger"}},
	} {
		t.Run(c.name, func(t *testing.T) {
			stored := `{}`
			if c.stored != "" {
				stored = c.stored
			}
			doc := DocumentRow{ParserID: "naive", PipelineID: c.pipeline, Name: "a.pdf", Type: "pdf"}
			plan, err := PlanDocumentPatch(decoded(t, c.body), doc, decoded(t, stored), ProductionEnv(),
				func(string) ([]string, error) { return nil, nil })
			if err != nil || plan.Refusal != nil {
				t.Fatalf("plan = %+v, %v", plan, err)
			}
			if got := stepNames(plan.Steps); !reflect.DeepEqual(got, c.want) {
				t.Fatalf("steps = %v; want %v", got, c.want)
			}
		})
	}
}
