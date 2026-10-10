package forksettings

import (
	"encoding/json"
	"reflect"
	"strings"
	"testing"
)

func mustJSON(t *testing.T, v any) string {
	t.Helper()
	b, err := json.Marshal(v)
	if err != nil {
		t.Fatal(err)
	}
	return string(b)
}

// TestDatasetParserConfigFillsLLMIDOnlyWhenUnset pins create_with_name's
// llm_id rule (knowledgebase_service.py:499-502): the tenant's llm_id is
// stored only when neither llm_id nor tenant_llm_id is truthy.
func TestDatasetParserConfigFillsLLMIDOnlyWhenUnset(t *testing.T) {
	env := ProductionEnv()
	cases := []struct {
		name      string
		requested map[string]any
		wantLLM   any
		wantSet   bool
	}{
		{"no model keys", map[string]any{}, "tenant-chat", true},
		{"llm_id set", map[string]any{"llm_id": "own"}, "own", true},
		{"tenant_llm_id set", map[string]any{"tenant_llm_id": json.Number("7")}, nil, false},
		{"tenant_llm_id zero is unset", map[string]any{"tenant_llm_id": json.Number("0")}, "tenant-chat", true},
		{"empty llm_id is unset", map[string]any{"llm_id": ""}, "tenant-chat", true},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			got, err := DatasetParserConfig("naive", tc.requested, "tenant-chat", env)
			if err != nil {
				t.Fatal(err)
			}
			v, ok := got["llm_id"]
			if ok != tc.wantSet || (ok && v != tc.wantLLM) {
				t.Fatalf("llm_id = %#v (present %v), want %#v (present %v)", v, ok, tc.wantLLM, tc.wantSet)
			}
			want, err := GetParserConfig("naive", tc.requested, env)
			if err != nil {
				t.Fatal(err)
			}
			delete(got, "llm_id")
			delete(want, "llm_id")
			if !reflect.DeepEqual(got, want) {
				t.Fatalf("config besides llm_id differs from get_parser_config:\n%s\n%s", mustJSON(t, got), mustJSON(t, want))
			}
		})
	}
}

// TestDatasetParserConfigIsIdempotent pins what makes the backfill safe to run
// twice: on its own output the config is unchanged, and stored values win
// over the defaults (a partial stored config keeps its values).
func TestDatasetParserConfigIsIdempotent(t *testing.T) {
	env := ProductionEnv()
	stored := map[string]any{
		"chunk_token_num": json.Number("1024"),
		"raptor":          map[string]any{"use_raptor": false},
		"parent_child":    map[string]any{"use_parent_child": true, "children_delimiter": "##"},
	}
	first, err := DatasetParserConfig("naive", stored, "m", env)
	if err != nil {
		t.Fatal(err)
	}
	if first["chunk_token_num"] != json.Number("1024") || first["raptor"].(map[string]any)["use_raptor"] != false ||
		first["children_delimiter"] != "##" {
		t.Fatalf("stored values lost: %s", mustJSON(t, first))
	}
	second, err := DatasetParserConfig("naive", first, "other", env)
	if err != nil {
		t.Fatal(err)
	}
	if mustJSON(t, first) != mustJSON(t, second) {
		t.Fatalf("second run changed the config:\n%s\n%s", mustJSON(t, first), mustJSON(t, second))
	}
	if _, err := DatasetParserConfig("audio", nil, "m", env); err == nil {
		t.Fatal("audio has no fork defaults (F-SET-11); want an error")
	}
}

// TestUploadSnapshotShallowMergesOverride pins file_service.py:593: the
// upload's form keys replace the dataset's top-level values ({**kb, **o}),
// they do not merge into them, and the snapshot shares no state with the
// dataset config.
func TestUploadSnapshotShallowMergesOverride(t *testing.T) {
	dataset := map[string]any{
		"layout_recognize":   "DeepDOC",
		"table_column_roles": map[string]any{"a": "key", "b": "value"},
		"raptor":             map[string]any{"use_raptor": true},
	}
	got := UploadSnapshot(dataset, map[string]any{"table_column_roles": map[string]any{"a": "value"}, "table_column_mode": "auto"})
	want := map[string]any{
		"layout_recognize":   "DeepDOC",
		"table_column_roles": map[string]any{"a": "value"},
		"table_column_mode":  "auto",
		"raptor":             map[string]any{"use_raptor": true},
	}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("snapshot = %s, want %s", mustJSON(t, got), mustJSON(t, want))
	}
	got["raptor"].(map[string]any)["use_raptor"] = false
	if dataset["raptor"].(map[string]any)["use_raptor"] != true {
		t.Fatal("snapshot shares state with the dataset config")
	}
	if got := UploadSnapshot(nil, nil); got == nil || len(got) != 0 {
		t.Fatalf("snapshot of an empty dataset config = %#v, want {}", got)
	}
}

// TestDecodeConfigKeepsFloatTokens pins the value model of stored configs: a
// float token stays a float token through a decode and a write.
func TestDecodeConfigKeepsFloatTokens(t *testing.T) {
	got, err := DecodeConfig([]byte(`{"graphrag":{"retry_backoff_seconds":2.0},"n":12345678901234567890}`))
	if err != nil {
		t.Fatal(err)
	}
	if s := mustJSON(t, got); !strings.Contains(s, `2.0`) || !strings.Contains(s, `12345678901234567890`) {
		t.Fatalf("round trip lost number tokens: %s", s)
	}
	for _, empty := range []string{"", "  ", "null"} {
		if got, err := DecodeConfig([]byte(empty)); err != nil || len(got) != 0 {
			t.Fatalf("DecodeConfig(%q) = %v, %v; want {}", empty, got, err)
		}
	}
	if _, err := DecodeConfig([]byte(`[1]`)); err == nil {
		t.Fatal("a non-object config must be an error")
	}
}

// TestProjectListedMetadata pins document_api.py:936-937: only a truthy
// metadata is replaced by its JSON schema.
func TestProjectListedMetadata(t *testing.T) {
	config := map[string]any{"metadata": []any{map[string]any{"key": "author", "description": "who"}}}
	ProjectListedMetadata(config)
	schema, ok := config["metadata"].(map[string]any)
	if !ok || schema["type"] != "object" {
		t.Fatalf("metadata = %s, want an object schema", mustJSON(t, config["metadata"]))
	}
	for _, falsy := range []any{[]any{}, map[string]any{}, nil, false} {
		config := map[string]any{"metadata": falsy}
		ProjectListedMetadata(config)
		if !reflect.DeepEqual(config["metadata"], falsy) {
			t.Fatalf("falsy metadata %#v was projected to %#v", falsy, config["metadata"])
		}
	}
	absent := map[string]any{}
	ProjectListedMetadata(absent)
	if _, ok := absent["metadata"]; ok {
		t.Fatal("absent metadata was added")
	}
}

func decodeForTest(t *testing.T, text string) map[string]any {
	t.Helper()
	v, err := DecodeConfig([]byte(text))
	if err != nil {
		t.Fatal(err)
	}
	return v
}

// TestCreateDatasetBlockOrder pins create_dataset's request block
// (dataset_api_service.py:320-348; no golden helper): language None is
// removed; auto_metadata_config is mapped into parser_config; parser_config's
// ext is flattened; then the ext values are set, so an admitted ext
// parser_config arrives unflattened and an ext key wins over the body's.
func TestCreateDatasetBlockOrder(t *testing.T) {
	req := decodeForTest(t, `{"name":"a","language":null,"description":"body","parser_config":{"chunk_token_num":1,"ext":{"x":2}},
		"auto_metadata_config":{"enabled":false,"fields":[{"name":"f","type":"string"}]}}`)
	if err := CreateDatasetBlock(req, decodeForTest(t, `{"description":"ext"}`)); err != nil {
		t.Fatal(err)
	}
	if got := mustJSON(t, req); got != `{"description":"ext","name":"a","parser_config":{"chunk_token_num":1,"enable_metadata":false,"metadata":[{"description":null,"examples":null,"name":"f","restrict_values":false,"type":"string"}],"x":2}}` {
		t.Fatalf("req = %s", got)
	}

	req = decodeForTest(t, `{"name":"a","parser_config":{"ext":{"x":2}}}`)
	if err := CreateDatasetBlock(req, decodeForTest(t, `{"parser_config":{"ext":{"y":3}}}`)); err != nil {
		t.Fatal(err)
	}
	if got := mustJSON(t, req); got != `{"name":"a","parser_config":{"ext":{"y":3}}}` {
		t.Fatalf("ext parser_config = %s; want it set after the flattening, unflattened", got)
	}

	req = decodeForTest(t, `{"name":"a","language":"English"}`)
	if err := CreateDatasetBlock(req, nil); err != nil || req["language"] != "English" {
		t.Fatalf("a set language = %v, %v", req["language"], err)
	}
}

// TestVisionKeysChanged pins the lab's interim vision refusal's comparison:
// the 19 VISION_PARSER_CONFIG_KEYS under Python ==, absent as None, other keys
// ignored.
func TestVisionKeysChanged(t *testing.T) {
	stored := decodeForTest(t, `{"enable_vision_rag":true,"vision_page_dpi":150,"chunk_token_num":1,"vision_topk":null}`)
	for _, c := range []struct {
		next string
		want []string
	}{
		{`{"enable_vision_rag":1,"vision_page_dpi":150.0,"chunk_token_num":9}`, nil},
		{`{"enable_vision_rag":true,"vision_page_dpi":200}`, []string{"vision_page_dpi"}},
		{`{"vision_page_dpi":150,"vision_quantization":"int8"}`, []string{"enable_vision_rag", "vision_quantization"}},
	} {
		if got := VisionKeysChanged(stored, decodeForTest(t, c.next)); !reflect.DeepEqual(got, c.want) {
			t.Errorf("VisionKeysChanged(%s) = %v, want %v", c.next, got, c.want)
		}
	}
}
