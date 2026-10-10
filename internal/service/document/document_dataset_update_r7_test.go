package document

import (
	"encoding/json"
	"reflect"
	"strings"
	"testing"

	"ragflow/internal/common"
)

// updateDatasetDocumentBody runs a PATCH body through the request decoding
// and the service, as the handler does.
func updateDatasetDocumentBody(t *testing.T, body string) error {
	t.Helper()
	_, err := updateDatasetDocumentBodyCode(t, body)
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

// TestUpdateDatasetDocumentTypeAndParserConfigErrorsJoinTheFieldErrors pins
// fix round 7 item 2's handler half: a body's type errors and parser_config
// errors are lines of the same message as its other field errors, in
// UpdateDocumentReq's field order (name, chunk_method, pipeline_id, enabled,
// chunk_count, token_count, progress, parser_config, meta_fields). The texts
// are production's (ragflow_test, _normalize_legacy_raptor_config then
// UpdateDocumentReq(**json.loads(body)) and format_validation_error_message,
// 2026-10-10; probes in the session scratchpad fdfix/). parser_config is
// checked by the Go validator, so only bodies both validators refuse alike
// are listed (the Go validator keeps unknown keys and reports its first
// error).
func TestUpdateDatasetDocumentTypeAndParserConfigErrorsJoinTheFieldErrors(t *testing.T) {
	for body, want := range map[string]string{
		"{\"enabled\": \"x\", \"progress\": 2}":                                           "Field: <enabled> - Message: <Input should be a valid integer> - Value: <x>\nField: <progress> - Message: <Input should be less than or equal to 1> - Value: <2>",
		"{\"name\": 5, \"chunk_method\": \"bogus\"}":                                      "Field: <name> - Message: <Input should be a valid string> - Value: <5>\nField: <chunk_method> - Message: <`chunk_method` bogus doesn't exist> - Value: <bogus>",
		"{\"chunk_count\": \"abc\", \"token_count\": -1, \"meta_fields\": {\"a\": null}}": "Field: <chunk_count> - Message: <Input should be a valid integer> - Value: <abc>\nField: <token_count> - Message: <Input should be greater than or equal to 0> - Value: <-1>\nField: <meta_fields> - Message: <The type is not supported: None> - Value: <{'a': None}>",
		"{\"parser_config\": \"x\", \"progress\": 5}":                                     "Field: <progress> - Message: <Input should be less than or equal to 1> - Value: <5>\nField: <parser_config> - Message: <Input should be a valid dictionary or instance of ParserConfig> - Value: <x>",
		"{\"progress\": \"x\", \"chunk_method\": 5}":                                      "Field: <chunk_method> - Message: <Input should be a valid string> - Value: <5>\nField: <progress> - Message: <Input should be a valid number> - Value: <x>",
		"{\"meta_fields\": \"x\", \"enabled\": 2}":                                        "Field: <enabled> - Message: <Input should be less than or equal to 1> - Value: <2>\nField: <meta_fields> - Message: <Input should be a valid dictionary> - Value: <x>",
		"{\"enabled\": true}":                                                             "Field: <enabled> - Message: <Input should be a valid integer> - Value: <True>",
		"{\"enabled\": 1.5}":                                                              "Field: <enabled> - Message: <Input should be a valid integer> - Value: <1.5>",
		"{\"chunk_count\": \"3\"}":                                                        "Field: <chunk_count> - Message: <Input should be a valid integer> - Value: <3>",
		"{\"progress\": \"0.5\"}":                                                         "Field: <progress> - Message: <Input should be a valid number> - Value: <0.5>",
		"{\"name\": 5}":                                                                   "Field: <name> - Message: <Input should be a valid string> - Value: <5>",
		"{\"pipeline_id\": 5, \"enabled\": 2}":                                            "Field: <pipeline_id> - Message: <Input should be a valid string> - Value: <5>\nField: <enabled> - Message: <Input should be less than or equal to 1> - Value: <2>",
		"{\"parser_config\": [1], \"chunk_count\": -1}":                                   "Field: <chunk_count> - Message: <Input should be greater than or equal to 0> - Value: <-1>\nField: <parser_config> - Message: <Input should be a valid dictionary or instance of ParserConfig> - Value: <[1]>",
		"{\"meta_fields\": [1], \"token_count\": \"x\", \"name\": [1], \"chunk_method\": \"bogus\", \"pipeline_id\": 1, \"enabled\": \"y\", \"chunk_count\": -1, \"progress\": 9, \"parser_config\": {\"chunk_token_num\": \"z\"}}": "Field: <name> - Message: <Input should be a valid string> - Value: <[1]>\nField: <chunk_method> - Message: <`chunk_method` bogus doesn't exist> - Value: <bogus>\nField: <pipeline_id> - Message: <Input should be a valid string> - Value: <1>\nField: <enabled> - Message: <Input should be a valid integer> - Value: <y>\nField: <chunk_count> - Message: <Input should be greater than or equal to 0> - Value: <-1>\nField: <token_count> - Message: <Input should be a valid integer> - Value: <x>\nField: <progress> - Message: <Input should be less than or equal to 1> - Value: <9>\nField: <parser_config.chunk_token_num> - Message: <Input should be a valid integer> - Value: <z>\nField: <meta_fields> - Message: <Input should be a valid dictionary> - Value: <[1]>",
		"{\"enabled\": 2.0}":     "Field: <enabled> - Message: <Input should be a valid integer> - Value: <2.0>",
		"{\"chunk_count\": 1.0}": "Field: <chunk_count> - Message: <Input should be a valid integer> - Value: <1.0>",
		"{\"progress\": true}":   "Field: <progress> - Message: <Input should be a valid number> - Value: <True>",
		"{\"enabled\": \"1\"}":   "Field: <enabled> - Message: <Input should be a valid integer> - Value: <1>",
		"{\"parser_config\": {\"delimiter\": \"\"}, \"enabled\": 2, \"meta_fields\": {\"a\": null}}": "Field: <enabled> - Message: <Input should be less than or equal to 1> - Value: <2>\nField: <parser_config.delimiter> - Message: <String should have at least 1 character> - Value: <>\nField: <meta_fields> - Message: <The type is not supported: None> - Value: <{'a': None}>",
		"{\"parser_config\": {\"raptor\": {\"max_token\": 0}}}":                                      "Field: <parser_config.raptor.max_token> - Message: <Input should be greater than or equal to 1> - Value: <0>",
		"{\"parser_config\": {\"tag_kb_ids\": [1]}}":                                                 "Field: <parser_config.tag_kb_ids.0> - Message: <Input should be a valid string> - Value: <1>",
		"{\"parser_config\": {\"pages\": [[1, \"x\"]]}}":                                             "Field: <parser_config.pages.0.1> - Message: <Input should be a valid integer> - Value: <x>",
		"{\"parser_config\": {\"graphrag\": {\"method\": \"x\"}}}":                                   "Field: <parser_config.graphrag.method> - Message: <Input should be 'light', 'general' or 'ner'> - Value: <x>",
		"{\"parser_config\": {\"raptor\": {\"prompt\": \"   \"}}}":                                   "Field: <parser_config.raptor.prompt> - Message: <String should have at least 1 character> - Value: <   >",
		"{\"parser_config\": {\"graphrag\": {\"entity_types\": [1]}}}":                               "Field: <parser_config.graphrag.entity_types.0> - Message: <Input should be a valid string> - Value: <1>",
	} {
		if err := updateDatasetDocumentBody(t, body); err == nil || err.Error() != want {
			t.Errorf("%.70s:\n err  %v\n want %q", body, err, want)
		}
	}
}

// UpdateDocumentReq's max_length=65535 on name, chunk_method and pipeline_id
// counts code points, runs before chunk_method's validator (which pydantic
// then skips) and joins the other field errors in the model's order, with
// RetCode.DATA_ERROR (review_f_d_fix finding 5, round-7 N3). The texts are
// production's (ragflow_test, UpdateDocumentReq(**req) and
// format_validation_error_message, 2026-10-10; probe in the session
// scratchpad r9/probe/).
func TestUpdateDatasetDocumentMaxLengthIsTheForks(t *testing.T) {
	line := func(field, value string) string {
		return "Field: <" + field + "> - Message: <String should have at most 65535 characters> - Value: <" +
			strings.Repeat(value, 125) + "...>"
	}
	body := func(fields ...string) string {
		var b strings.Builder
		b.WriteString("{")
		for i := 0; i < len(fields); i += 2 {
			if i > 0 {
				b.WriteString(", ")
			}
			b.WriteString(`"` + fields[i] + `": ` + fields[i+1])
		}
		b.WriteString("}")
		return b.String()
	}
	str := func(s string, n int) string { return `"` + strings.Repeat(s, n) + `"` }
	for _, tc := range []struct{ name, body, want string }{
		{"name", body("name", str("a", 65536)), line("name", "a")},
		{"chunk_method skips its validator", body("chunk_method", str("a", 65536)), line("chunk_method", "a")},
		{"pipeline_id", body("pipeline_id", str("a", 65536)), line("pipeline_id", "a")},
		{"two-byte characters", body("name", str("é", 65536)), line("name", "é")},
		{"four-byte characters", body("name", str("😀", 65536)), line("name", "😀")},
		{"chunk_method at the bound reaches its validator", body("chunk_method", str("a", 65535)),
			"Field: <chunk_method> - Message: <`chunk_method` " + strings.Repeat("a", 65535) + " doesn't exist> - Value: <" + strings.Repeat("a", 125) + "...>"},
		{"model order", body("progress", "5", "pipeline_id", str("p", 70000), "enabled", "2", "chunk_method", str("c", 70000), "name", str("n", 70000)),
			line("name", "n") + "\n" + line("chunk_method", "c") + "\n" + line("pipeline_id", "p") + "\n" +
				"Field: <enabled> - Message: <Input should be less than or equal to 1> - Value: <2>\n" +
				"Field: <progress> - Message: <Input should be less than or equal to 1> - Value: <5>"},
	} {
		code, err := updateDatasetDocumentBodyCode(t, tc.body)
		if err == nil || err.Error() != tc.want || code != common.CodeDataError {
			got := ""
			if err != nil {
				got = err.Error()
			}
			t.Errorf("%s: code %v, err %.300q\nwant code %v, err %.300q", tc.name, code, got, common.CodeDataError, tc.want)
		}
	}
	// At the bound UpdateDocumentReq admits the value (the name then meets
	// the route's own 255-byte check, the pipeline id its lookup).
	for _, b := range []string{body("name", str("a", 65535)), body("name", str("é", 65535)), body("name", str("😀", 65535)),
		body("pipeline_id", str("a", 65535))} {
		if _, err := updateDatasetDocumentBodyCode(t, b); err != nil && strings.Contains(err.Error(), "Field: <") {
			t.Errorf("%.40s…: err = %.200q, want no field error", b, err.Error())
		}
	}
}

func updateDatasetDocumentBodyCode(t *testing.T, body string) (common.ErrorCode, error) {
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
	_, code, err := testDocumentService(t).UpdateDatasetDocument(t.Context(), "tenant-1", "kb-1", "doc-1", &req, present)
	return code, err
}
