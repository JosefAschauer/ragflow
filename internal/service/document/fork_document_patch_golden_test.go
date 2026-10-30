package document

import (
	"encoding/json"
	"os"
	"reflect"
	"strings"
	"testing"

	"ragflow/internal/forksettings"
)

// The shared document PATCH goldens (D24 slice B, D5): each file is the exact
// PATCH body the ported fork dialogs send, rendered by the Jest pins under
// web/src/pages/dataset/dataset/fork-profile/. Here each body runs through
// UpdateForkDocument (fake validator) against a stored document whose parser
// is Go's general and whose fork row holds artifact keys, a legacy ext, empty
// pages and no task_page_size.

const goldenStoredForkRow = `{"chunk_token_num":128,"pages":[],` +
	`"artifact_enrichment_enabled":true,"artifact_enrichment_vlm_model":"vlm-a@def@OpenAI-API-Compatible",` +
	`"artifact_heading_prefix_enabled":false,"ext":{"legacy_ext_key":"kept"}}`

func readDocumentPatchGolden(t *testing.T, name string) (string, map[string]any) {
	t.Helper()
	raw, err := os.ReadFile("testdata/fork_document_patch_" + name + ".json")
	if err != nil {
		t.Fatalf("golden %s: %v (written by the web Jest pins)", name, err)
	}
	body, err := forksettings.DecodeConfig(raw)
	if err != nil {
		t.Fatalf("golden %s: %v", name, err)
	}
	return strings.TrimSpace(string(raw)), body
}

// submittedKeys is the golden's parser_config as the merge sees it: the
// top-level keys and the ext keys folded under them (top level wins).
func submittedKeys(body map[string]any) map[string]any {
	parserConfig, _ := body["parser_config"].(map[string]any)
	flat := map[string]any{}
	if ext, ok := parserConfig["ext"].(map[string]any); ok {
		for k, v := range ext {
			flat[k] = v
		}
	}
	for k, v := range parserConfig {
		if k != "ext" {
			flat[k] = v
		}
	}
	return flat
}

func resetKeys(body map[string]any) map[string]bool {
	keys := map[string]bool{}
	list, _ := body["parser_config_reset_keys"].([]any)
	for _, k := range list {
		if s, ok := k.(string); ok {
			keys[s] = true
		}
	}
	return keys
}

func TestForkDocumentPatchGoldens(t *testing.T) {
	stored, err := forksettings.DecodeConfig([]byte(goldenStoredForkRow))
	if err != nil {
		t.Fatal(err)
	}
	for _, c := range []struct {
		golden string
		// method is the body's chunk_method ("" when the body has none);
		// reset: the PATCH resets and purges the document.
		method       string
		reset        bool
		parserAfter  string
		dialogValues bool
	}{
		{golden: "same_method", method: "naive", reset: false, parserAfter: "general", dialogValues: true},
		{golden: "book", method: "book", reset: true, parserAfter: "book", dialogValues: true},
		{golden: "enrichment_override", method: "", reset: false, parserAfter: "general"},
	} {
		t.Run(c.golden, func(t *testing.T) {
			raw, body := readDocumentPatchGolden(t, c.golden)
			if got, _ := body["chunk_method"].(string); got != c.method {
				t.Fatalf("golden chunk_method = %q; want %q", got, c.method)
			}
			for _, k := range []string{"pipeline_id", "parser_id", "parse_type"} {
				if _, ok := body[k]; ok {
					t.Fatalf("golden carries %s: %s", k, raw)
				}
			}
			f := forkPatchFixture(t, goldenStoredForkRow)
			if _, err := f.forkPatch(raw); err != nil {
				t.Fatalf("PATCH = %v", err)
			}
			log := f.log.String()
			if c.reset != strings.Contains(log, "purge doc-1") || (!c.reset && log != "") {
				t.Fatalf("reset log = %q; want reset %v", log, c.reset)
			}
			doc, err := f.svc.documentDAO.GetByID(t.Context(), f.db, "doc-1")
			if err != nil || doc.ParserID != c.parserAfter {
				t.Fatalf("document = %+v, %v; want parser %s", doc, err, c.parserAfter)
			}

			row, err := forksettings.DecodeConfig([]byte(f.forkRow()))
			if err != nil {
				t.Fatal(err)
			}
			if _, ok := row["ext"]; ok {
				t.Fatalf("legacy ext kept: %v", row)
			}
			if row["legacy_ext_key"] != "kept" {
				t.Fatalf("legacy ext not folded into the row: %v", row)
			}
			submitted, resets := submittedKeys(body), resetKeys(body)
			for k, v := range submitted {
				if _, isObject := v.(map[string]any); isObject || resets[k] {
					continue
				}
				if !reflect.DeepEqual(row[k], v) {
					t.Errorf("row[%s] = %#v; want the submitted %#v", k, row[k], v)
				}
			}
			for k := range resets {
				if _, ok := row[k]; ok {
					t.Errorf("reset key %s kept: %v", k, row[k])
				}
			}
			for _, k := range []string{"artifact_enrichment_enabled", "artifact_enrichment_vlm_model", "artifact_heading_prefix_enabled"} {
				if _, sent := submitted[k]; sent || resets[k] {
					continue
				}
				if !reflect.DeepEqual(row[k], stored[k]) {
					t.Errorf("stored artifact key %s = %#v; want %#v kept", k, row[k], stored[k])
				}
			}
			if !c.dialogValues {
				return
			}
			// The chunk-method dialog's own writes (fill-if-absent defaults,
			// the page range, the context sizes from the window).
			if row["task_page_size"] != json.Number("12") {
				t.Errorf("task_page_size = %#v; want 12", row["task_page_size"])
			}
			if !reflect.DeepEqual(row["pages"], []any{[]any{json.Number("1"), json.Number("100000")}}) {
				t.Errorf("pages = %#v; want [[1,100000]]", row["pages"])
			}
			window, ok := row["image_table_context_window"]
			if !ok {
				t.Errorf("row has no image_table_context_window: %v", row)
			}
			for _, k := range []string{"image_context_size", "table_context_size"} {
				if row[k] != window {
					t.Errorf("%s = %#v; want the window %#v", k, row[k], window)
				}
			}
		})
	}
}
