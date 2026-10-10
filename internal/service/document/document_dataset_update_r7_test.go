package document

import (
	"encoding/json"
	"reflect"
	"strings"
	"testing"
)

// updateDatasetDocumentBody runs a PATCH body through the request decoding
// and the service, as the handler does.
func updateDatasetDocumentBody(t *testing.T, body string) error {
	t.Helper()
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertTestKB(t, "kb-1", "tenant-1", 1, 10, 5)
	insertTestDoc(t, "doc-1", "kb-1", 10, 5)
	var req UpdateDatasetDocumentRequest
	if err := json.Unmarshal([]byte(body), &req); err != nil {
		t.Fatal(err)
	}
	var raw map[string]json.RawMessage
	if err := json.Unmarshal([]byte(body), &raw); err != nil {
		t.Fatal(err)
	}
	present := map[string]bool{}
	for key := range raw {
		present[key] = true
	}
	_, _, err := testDocumentService(t).UpdateDatasetDocument(t.Context(), "tenant-1", "kb-1", "doc-1", &req, present)
	return err
}

// The texts are production's (ragflow_test, UpdateDocumentReq(**json.loads(body))
// and format_validation_error_message, 2026-10-10): pydantic reports every
// failing field in the model's field order, joined by "\n"; chunk_method is
// checked as sent (no strip, `audio` valid); the empty string is refused only
// afterwards by validate_chunk_method; null passes.
func TestUpdateDatasetDocumentFieldErrorsAreTheForks(t *testing.T) {
	ge := "Input should be greater than or equal to 0"
	for body, want := range map[string]string{
		`{"meta_fields": {"a": [null]}, "progress": -0.5, "token_count": -2, "chunk_count": -1, "enabled": -1, "chunk_method": " qa"}`: "Field: <chunk_method> - Message: <`chunk_method`  qa doesn't exist> - Value: < qa>\n" +
			"Field: <enabled> - Message: <" + ge + "> - Value: <-1>\n" +
			"Field: <chunk_count> - Message: <" + ge + "> - Value: <-1>\n" +
			"Field: <token_count> - Message: <" + ge + "> - Value: <-2>\n" +
			"Field: <progress> - Message: <" + ge + "> - Value: <-0.5>\n" +
			"Field: <meta_fields> - Message: <The type is not supported in list: [None]> - Value: <{'a': [None]}>",
		`{"progress": 2, "chunk_method": "bogus", "meta_fields": {"a": null}, "enabled": 3}`: "Field: <chunk_method> - Message: <`chunk_method` bogus doesn't exist> - Value: <bogus>\n" +
			"Field: <enabled> - Message: <Input should be less than or equal to 1> - Value: <3>\n" +
			"Field: <progress> - Message: <Input should be less than or equal to 1> - Value: <2>\n" +
			"Field: <meta_fields> - Message: <The type is not supported: None> - Value: <{'a': None}>",
		`{"enabled": 2}`:             "Field: <enabled> - Message: <Input should be less than or equal to 1> - Value: <2>",
		`{"chunk_count": -1}`:        "Field: <chunk_count> - Message: <" + ge + "> - Value: <-1>",
		`{"chunk_method": " naive"}`: "Field: <chunk_method> - Message: <`chunk_method`  naive doesn't exist> - Value: < naive>",
		`{"chunk_method": "naive "}`: "Field: <chunk_method> - Message: <`chunk_method` naive  doesn't exist> - Value: <naive >",
		`{"chunk_method": "   "}`:    "Field: <chunk_method> - Message: <`chunk_method`     doesn't exist> - Value: <   >",
		`{"chunk_method": ""}`:       "`chunk_method` (empty string) is not valid",
		// R1: json.loads keeps the last meta_fields; it is validated.
		`{"meta_fields":{"ok":"y"},"meta_fields":{"bad":{"n":1}}}`: "Field: <meta_fields> - Message: <The type is not supported: {'n': 1}> - Value: <{'bad': {'n': 1}}>",
	} {
		if err := updateDatasetDocumentBody(t, body); err == nil || err.Error() != want {
			t.Errorf("%.70s:\n err  %v\n want %q", body, err, want)
		}
	}
	for _, body := range []string{
		`{"chunk_method": "audio"}`,
		`{"chunk_method": null}`,
		`{"meta_fields":{"bad":{"n":1}},"meta_fields":{"ok":"y"}}`,
		`{"meta_fields":{"ok":"y"},"META_FIELDS":{"bad":{"n":1}}}`,
	} {
		if err := updateDatasetDocumentBody(t, body); err != nil && (strings.Contains(err.Error(), "chunk_method") || strings.Contains(err.Error(), "Field: <")) {
			t.Errorf("%s: err = %v, want no validation error", body, err)
		}
	}
}

// R1: the stored meta_fields are the validated ones: the last exact
// "meta_fields" value, as json.loads and pydantic (which ignores
// "META_FIELDS") keep it, never encoding/json's merge of every match.
func TestUpdateDatasetDocumentRequestMetaFieldsIsTheLastExactKey(t *testing.T) {
	for body, want := range map[string]map[string]any{
		`{"meta_fields":{"bad":{"n":1}},"meta_fields":{"ok":"y"}}`: {"ok": "y"},
		`{"meta_fields":{"ok":"y"},"META_FIELDS":{"bad":{"n":1}}}`: {"ok": "y"},
		`{"META_FIELDS":{"bad":{"n":1}},"meta_fields":{"ok":"y"}}`: {"ok": "y"},
		`{"Meta_Fields":{"bad":{"n":1}}}`:                          nil,
		`{"meta_fields":{"bad":1},"meta_fields":null}`:             nil,
	} {
		var req UpdateDatasetDocumentRequest
		if err := json.Unmarshal([]byte(body), &req); err != nil {
			t.Fatalf("%s: %v", body, err)
		}
		if !reflect.DeepEqual(req.MetaFields, want) {
			t.Errorf("%s: MetaFields = %#v, want %#v", body, req.MetaFields, want)
		}
	}
}
