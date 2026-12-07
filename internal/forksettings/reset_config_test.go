package forksettings

import (
	"reflect"
	"testing"
)

// Gate F slice F-g: the PATCH's admission judges the configuration a
// re-parse reads after the PATCH (DocumentPlan.Config), which Precheck hands
// to CheckReset.

func decoded(t *testing.T, text string) map[string]any {
	t.Helper()
	m, err := DecodeConfig([]byte(text))
	if err != nil {
		t.Fatal(err)
	}
	return m
}

// TestPlanConfigIsTheConfigAfterEveryWrite pins DocumentPlan.Config: the
// merge with the validated ext and the enrichment-key reset (a removed key is
// absent), the method defaults under the stored keys (F-SET-1), the stored
// config when the plan writes nothing, nil on a refusal; stored is never
// changed; Precheck passes Config to CheckReset.
func TestPlanConfigIsTheConfigAfterEveryWrite(t *testing.T) {
	doc := DocumentRow{ParserID: "naive", Name: "a.pdf", ChunkNum: 3, TokenNum: 9}
	for _, c := range []struct {
		name, stored, body string
		want               func(t *testing.T) map[string]any
	}{
		{name: "merge and reset keys",
			stored: `{"chunk_token_num":7,"artifact_enrichment_enabled":true,"keep":{"x":1.0}}`,
			body: `{"parser_config":{"keep":{"y":2.0},"ocr_override":{"scan_policy":"force"}},` +
				`"parser_config_reset_keys":["artifact_enrichment_enabled"]}`,
			want: func(t *testing.T) map[string]any {
				return decoded(t, `{"chunk_token_num":7,"keep":{"x":1.0,"y":2.0},"ocr_override":{"scan_policy":"force"}}`)
			}},
		{name: "method defaults under the stored keys", stored: `{"chunk_token_num":7}`, body: `{"chunk_method":"book"}`,
			want: func(t *testing.T) map[string]any {
				defaults, err := GetParserConfig("book", nil, ProductionEnv())
				if err != nil {
					t.Fatal(err)
				}
				defaults["chunk_token_num"] = decoded(t, `{"n":7}`)["n"]
				return defaults
			}},
		{name: "no write", stored: `{"chunk_token_num":7}`, body: `{"pipeline_id":""}`,
			want: func(t *testing.T) map[string]any { return decoded(t, `{"chunk_token_num":7}`) }},
	} {
		t.Run(c.name, func(t *testing.T) {
			stored := decoded(t, c.stored)
			plan, err := PlanDocumentPatch(decoded(t, c.body), doc, stored, ProductionEnv(), func(string) ([]string, error) { return nil, nil })
			if err != nil || plan.Refusal != nil {
				t.Fatalf("plan = %+v, %v", plan, err)
			}
			if want := c.want(t); !reflect.DeepEqual(plan.Config, want) {
				t.Fatalf("Config = %v\nwant     %v", plan.Config, want)
			}
			if !reflect.DeepEqual(stored, decoded(t, c.stored)) {
				t.Fatalf("stored changed to %v", stored)
			}
			r := &docRecorder{calls: []any{}}
			if refusal, err := plan.Precheck(r); refusal != nil || err != nil {
				t.Fatalf("Precheck = %v, %v", refusal, err)
			}
			if len(r.checked) != 1 || !reflect.DeepEqual(r.checked[0], plan.Config) {
				t.Fatalf("CheckReset got %v; want the plan's Config", r.checked)
			}
			// Config is the plan's own map: changing it never reaches stored.
			plan.Config["probe"] = true
			if _, ok := stored["probe"]; ok {
				t.Fatal("Config aliases stored")
			}
		})
	}

	plan, err := PlanDocumentPatch(decoded(t, `{"name":"a.docx","parser_config":{"chunk_token_num":1}}`), doc,
		decoded(t, `{"chunk_token_num":7}`), ProductionEnv(), func(string) ([]string, error) { return nil, nil })
	if err != nil || plan.Refusal == nil || plan.Config != nil {
		t.Fatalf("refusing plan = %+v, %v; want a refusal without Config", plan, err)
	}
}

// writeJournal is a docRecorder that also records, per config write, whether
// ApplyConfigWrite wrote anything.
type writeJournal struct {
	docRecorder
	written []bool
}

func (w *writeJournal) WriteParserConfig(c ConfigWrite) error {
	_, written, err := ApplyConfigWrite(w.stored, c)
	if err != nil {
		return err
	}
	w.written = append(w.written, written)
	return w.docRecorder.WriteParserConfig(c)
}

// TestEmptyParserConfigPlansANoOpWrite pins RC-540 (the golden's declared
// journals): a present but empty parser_config over a stored empty config
// makes PlanDocumentPatch plan the merged-config write, and that write (the
// first after the reset) changes nothing; the fork's empty carry writes
// nothing. A method switch then writes the method defaults.
func TestEmptyParserConfigPlansANoOpWrite(t *testing.T) {
	doc := DocumentRow{ParserID: "naive", Name: "a.pdf"}
	for _, c := range []struct {
		name, body string
		want       []bool
	}{
		{"pipeline_id with an empty parser_config", `{"pipeline_id":"p1","parser_config":{}}`, []bool{false}},
		{"method switch with an empty parser_config", `{"chunk_method":"book","parser_config":{}}`, []bool{false, true}},
	} {
		t.Run(c.name, func(t *testing.T) {
			r := &writeJournal{docRecorder: docRecorder{calls: []any{}, stored: map[string]any{}, row: doc}}
			plan, err := PlanDocumentPatch(decoded(t, c.body), doc, map[string]any{}, ProductionEnv(), r.docsNamed(nil))
			if err != nil || plan.Refusal != nil {
				t.Fatalf("plan = %+v, %v", plan, err)
			}
			if refusal, err := plan.Execute(r); refusal != nil || err != nil {
				t.Fatalf("Execute = %v, %v", refusal, err)
			}
			if !reflect.DeepEqual(r.written, c.want) {
				t.Fatalf("writes made a change %v; want %v (the first write is the no-op of the empty merge)", r.written, c.want)
			}
		})
	}
}
