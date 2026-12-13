package forksettings

import (
	"reflect"
	"testing"
)

// P3: every writer of a fork config stores the knowledge-compilation group
// binding so that the binding read (TemplateGroupIDs, which forkprofile's
// ReadCompileBinding calls) returns the written ids. The writers are pure,
// so the stored value is their output.

type bindingShape struct {
	name string
	cfg  func() map[string]any
	want []any
}

// bindingShapes are the shapes an entry accepts for the key: a scalar, a
// list, the legacy ext form, and the body the frontend sends (the scalar the
// group select stores under parser_config, with its sibling settings).
func bindingShapes() []bindingShape {
	const key = "compilation_template_group_id"
	return []bindingShape{
		{"scalar", func() map[string]any { return map[string]any{key: "g1"} }, []any{"g1"}},
		{"list", func() map[string]any { return map[string]any{key: []any{"g1", "g2"}} }, []any{"g1", "g2"}},
		{"ext form", func() map[string]any { return map[string]any{"ext": map[string]any{key: "g1"}} }, []any{"g1"}},
		{"ext list", func() map[string]any { return map[string]any{"ext": map[string]any{key: []any{"g1", "g2"}}} }, []any{"g1", "g2"}},
		{"frontend body", func() map[string]any {
			return map[string]any{key: "g1", "chunk_token_num": 256, "layout_recognize": "DeepDOC"}
		}, []any{"g1"}},
	}
}

func wantStoredIDs(t *testing.T, writer string, stored map[string]any, want []any) {
	t.Helper()
	if got := TemplateGroupIDs(stored); !reflect.DeepEqual(got, want) {
		t.Fatalf("%s stored %#v: TemplateGroupIDs = %#v, want %#v", writer, stored, got, want)
	}
}

func TestRC650X2P3_WritersStoreTheBinding(t *testing.T) {
	env := ProductionEnv()
	for _, shape := range bindingShapes() {
		t.Run("dataset create/"+shape.name, func(t *testing.T) {
			stored, err := DatasetParserConfig("naive", shape.cfg(), "tenant-chat", env)
			if err != nil {
				t.Fatal(err)
			}
			wantStoredIDs(t, "DatasetParserConfig", stored, shape.want)
		})
		t.Run("upload snapshot/"+shape.name, func(t *testing.T) {
			wantStoredIDs(t, "UploadSnapshot", UploadSnapshot(shape.cfg(), nil), shape.want)
		})
		t.Run("upload snapshot with an override/"+shape.name, func(t *testing.T) {
			wantStoredIDs(t, "UploadSnapshot", UploadSnapshot(shape.cfg(), map[string]any{"table_column_mode": "x"}), shape.want)
		})
		t.Run("bulk apply/"+shape.name, func(t *testing.T) {
			target, _ := DatasetConfigForDocument(map[string]any{"chunk_token_num": 7}, shape.cfg())
			wantStoredIDs(t, "DatasetConfigForDocument", target, shape.want)
		})
		t.Run("dataset update/"+shape.name, func(t *testing.T) {
			req := map[string]any{"parser_config": shape.cfg()}
			if err := DatasetParserConfigBlock(req, map[string]any{"chunk_token_num": 7}); err != nil {
				t.Fatal(err)
			}
			wantStoredIDs(t, "DatasetParserConfigBlock", req["parser_config"].(map[string]any), shape.want)
		})
		t.Run("document patch/"+shape.name, func(t *testing.T) {
			stored := map[string]any{"chunk_token_num": 7}
			write := patchWrite(t, shape.cfg(), stored)
			after, written, err := ApplyConfigWrite(stored, write)
			if err != nil || !written {
				t.Fatalf("ApplyConfigWrite = %v, %v", written, err)
			}
			wantStoredIDs(t, "document PATCH", after, shape.want)
			wantStoredIDs(t, "document PATCH planned config", write.Config, shape.want)
		})
		t.Run("locked re-derivation/"+shape.name, func(t *testing.T) {
			// Planned from one stored config, applied to the row the writer
			// locked, which a concurrent write changed in between.
			write := patchWrite(t, shape.cfg(), map[string]any{"chunk_token_num": 7})
			locked := map[string]any{"chunk_token_num": 9, "other": "kept"}
			after, written, err := ApplyConfigWrite(locked, write)
			if err != nil || !written {
				t.Fatalf("ApplyConfigWrite = %v, %v", written, err)
			}
			wantStoredIDs(t, "locked re-derivation", after, shape.want)
			if after["other"] != "kept" {
				t.Fatalf("the locked row's own keys were dropped: %#v", after)
			}
		})
	}
}

// A document that stores the binding in the legacy ext form keeps it
// readable through a PATCH that sets an unrelated key, which removes `ext`.
func TestRC650X2P3_PatchKeepsALegacyExtBinding(t *testing.T) {
	stored := map[string]any{"ext": map[string]any{"compilation_template_group_id": "g1"}, "chunk_token_num": 7}
	write := patchWrite(t, map[string]any{"chunk_token_num": 256}, stored)
	after, written, err := ApplyConfigWrite(stored, write)
	if err != nil || !written {
		t.Fatalf("ApplyConfigWrite = %v, %v", written, err)
	}
	wantStoredIDs(t, "document PATCH", after, []any{"g1"})
}

// patchWrite plans a document PATCH of parserConfig over stored and returns
// its config write.
func patchWrite(t *testing.T, parserConfig, stored map[string]any) ConfigWrite {
	t.Helper()
	doc := DocumentRow{ParserID: "naive", Name: "a.pdf"}
	plan, err := PlanDocumentPatch(map[string]any{"parser_config": parserConfig}, doc, stored, ProductionEnv(),
		func(string) ([]string, error) { return nil, nil })
	if err != nil || plan.Refusal != nil {
		t.Fatalf("plan = %+v, %v", plan, err)
	}
	for _, s := range plan.Steps {
		if s.Kind == StepWriteConfig {
			return s.Write
		}
	}
	t.Fatalf("no config write in %+v", plan.Steps)
	return ConfigWrite{}
}
