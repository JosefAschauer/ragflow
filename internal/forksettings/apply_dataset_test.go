package forksettings

import (
	"reflect"
	"testing"
)

// TestDocumentParserIDPortsGetParser pins the get_parser port
// (file_service.py:736-745) per file family and dataset method: the file type
// first, then the case-sensitive suffix, else the dataset's method; the
// dataset id and the result are Go ids.
func TestDocumentParserIDPortsGetParser(t *testing.T) {
	for _, method := range []string{"general", "book", "knowledge_graph", "tag"} {
		for _, tc := range []struct{ docType, name, want string }{
			{"visual", "photo.png", "picture"},
			{"aural", "talk.mp3", "audio"},
			{"doc", "deck.ppt", "presentation"},
			{"doc", "deck.pptx", "presentation"},
			{"doc", "deck.pages", "presentation"},
			{"doc", "mail.msg", "email"},
			{"doc", "mail.eml", "email"},
			{"doc", "report.xlsx", method},
			{"pdf", "paper.pdf", method},
		} {
			if got := DocumentParserID(tc.docType, tc.name, method); got != tc.want {
				t.Errorf("DocumentParserID(%q, %q, %q) = %q, want %q", tc.docType, tc.name, method, got, tc.want)
			}
		}
	}
	if got := DocumentParserID("doc", "a.txt", "naive"); got != "general" {
		t.Errorf("legacy dataset id naive = %q, want the Go id general", got)
	}
}

// TestDocumentParserIDSelectorEdges pins the exact Python semantics R2-2
// names: re.search is case-sensitive, .dps/.dpt are not presentations there,
// `$` matches before one trailing newline (not two), and the file type wins
// over the suffix.
func TestDocumentParserIDSelectorEdges(t *testing.T) {
	for _, tc := range []struct{ docType, name, want string }{
		{"doc", "X.PPT", "book"},
		{"doc", "a.EML", "book"},
		{"doc", "a.dps", "book"},
		{"doc", "a.dpt", "book"},
		{"doc", "a.eml\n", "email"},
		{"doc", "a.pptx\n", "presentation"},
		{"doc", "a.eml\n\n", "book"},
		{"doc", "a.eml.txt", "book"},
		{"visual", "slide.pptx", "picture"},
		{"aural", "mail.eml", "audio"},
	} {
		if got := DocumentParserID(tc.docType, tc.name, "book"); got != tc.want {
			t.Errorf("DocumentParserID(%q, %q) = %q, want %q", tc.docType, tc.name, got, tc.want)
		}
	}
}

// TestDatasetConfigForDocumentReplacesTheRow pins the target config: the
// dataset's snapshot replaces the row (document-only and imported keys go),
// the row's table-column keys stay when it holds them, and every vision key
// stays exactly as the row has it: held true, false or null kept, absent
// stays absent although the dataset sets it. The enrichment keys are vision
// keys, so the apply never changes them.
func TestDatasetConfigForDocumentReplacesTheRow(t *testing.T) {
	dataset := map[string]any{
		"layout_recognize": "DeepDOC", "chunk_token_num": 512,
		"table_column_mode": "off", "table_column_roles": map[string]any{"a": "key"},
		"enable_vision_rag": true, "vision_topk": 8, "vision_rrf_k": 60, "vision_page_dpi": 144,
		"artifact_enrichment_enabled": true, "artifact_enrichment_vlm_model": "vlm-dataset",
	}
	stored := map[string]any{
		"layout_recognize": "Docling", "doc_only": "drop me", "imported_key": map[string]any{"x": 1},
		"table_column_mode": "auto",
		"enable_vision_rag": false, "vision_topk": nil, "vision_rrf_k": 30,
		"artifact_enrichment_enabled": false,
	}
	got, reset := DatasetConfigForDocument(stored, dataset)
	want := map[string]any{
		"layout_recognize": "DeepDOC", "chunk_token_num": 512,
		"table_column_mode": "auto", "table_column_roles": map[string]any{"a": "key"},
		"enable_vision_rag": false, "vision_topk": nil, "vision_rrf_k": 30,
		"artifact_enrichment_enabled": false,
	}
	if reset || !reflect.DeepEqual(got, want) {
		t.Fatalf("target = %s reset=%t, want %s", mustJSON(t, got), reset, mustJSON(t, want))
	}
	got["table_column_roles"].(map[string]any)["a"] = "value"
	if dataset["table_column_roles"].(map[string]any)["a"] != "key" {
		t.Fatal("target shares state with the dataset config")
	}
	got, _ = DatasetConfigForDocument(map[string]any{"table_column_roles": map[string]any{"b": "value"}}, dataset)
	if !reflect.DeepEqual(got["table_column_roles"], map[string]any{"b": "value"}) || got["table_column_mode"] != "off" {
		t.Fatalf("held roles / unheld mode = %v / %v; want the row's roles and the dataset's mode", got["table_column_roles"], got["table_column_mode"])
	}
}

// TestDatasetConfigForDocumentOCRReset pins reset check (b): the normalised
// ocr_override of the row and the target differ, a removal included; absent,
// null and explicit inherit are one value, as are case, whitespace and
// duplicate-language variants.
func TestDatasetConfigForDocumentOCRReset(t *testing.T) {
	inherit := map[string]any{"mode": "inherit"}
	explicit := map[string]any{"mode": "explicit", "languages": []any{"en", "de"}, "scan_policy": "force"}
	for _, tc := range []struct {
		name        string
		row, set    any // nil: key absent
		rowSet, has bool
		want        bool
	}{
		{"absent vs absent", nil, nil, false, false, false},
		{"absent vs inherit", nil, inherit, false, true, false},
		{"null vs absent", nil, nil, true, false, false},
		{"inherit vs null", inherit, nil, true, true, false},
		{"case and whitespace", map[string]any{"mode": " Explicit ", "languages": []any{" en", "de", "en"}, "scan_policy": "FORCE"}, explicit, true, true, false},
		{"explicit vs same", explicit, explicit, true, true, false},
		{"mode changed", inherit, explicit, true, true, true},
		{"languages changed", explicit, map[string]any{"mode": "explicit", "languages": []any{"en"}, "scan_policy": "force"}, true, true, true},
		{"removed", explicit, nil, true, false, true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			stored, dataset := map[string]any{}, map[string]any{}
			if tc.rowSet {
				stored["ocr_override"] = tc.row
			}
			if tc.has {
				dataset["ocr_override"] = tc.set
			}
			if _, got := DatasetConfigForDocument(stored, dataset); got != tc.want {
				t.Fatalf("reset = %t, want %t", got, tc.want)
			}
		})
	}
}

// TestDatasetConfigForDocumentTemplateGroupReset pins reset check (c) with
// the fork's _compilation_template_group_id_changed: top level and legacy
// ext, a string and a one-item list, duplicates and blanks are one value;
// order matters (the fork compares lists); a removal is a change.
func TestDatasetConfigForDocumentTemplateGroupReset(t *testing.T) {
	const key = "compilation_template_group_id"
	for _, tc := range []struct {
		name         string
		row, dataset map[string]any
		want         bool
	}{
		{"none", map[string]any{}, map[string]any{}, false},
		{"top level vs ext", map[string]any{key: []any{"g1"}}, map[string]any{"ext": map[string]any{key: []any{"g1"}}}, false},
		{"string vs list", map[string]any{key: "g1"}, map[string]any{key: []any{"g1"}}, false},
		{"duplicates and blanks", map[string]any{key: []any{"g1", " g1 ", "", "g2"}}, map[string]any{key: []any{"g1", "g2"}}, false},
		{"empty vs absent", map[string]any{key: []any{}}, map[string]any{}, false},
		{"reordered", map[string]any{key: []any{"g1", "g2"}}, map[string]any{key: []any{"g2", "g1"}}, true},
		{"changed", map[string]any{key: []any{"g1"}}, map[string]any{key: []any{"g2"}}, true},
		{"removed", map[string]any{key: []any{"g1"}}, map[string]any{}, true},
		{"removed from ext", map[string]any{"ext": map[string]any{key: "g1"}}, map[string]any{}, true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if _, got := DatasetConfigForDocument(tc.row, tc.dataset); got != tc.want {
				t.Fatalf("reset = %t, want %t", got, tc.want)
			}
		})
	}
}
