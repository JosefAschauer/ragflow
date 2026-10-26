package forksettings

import (
	"encoding/json"
	"errors"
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
	// F-SET-11: audio gets the base defaults; an unknown method is the
	// fork's ValueError.
	if audio, err := DatasetParserConfig("audio", nil, "m", env); err != nil || audio["llm_id"] != "m" || audio["vision_topk"] != json.Number("20") {
		t.Fatalf("audio = %v, %v; want the base defaults", audio, err)
	}
	if _, err := DatasetParserConfig("general", nil, "m", env); !errors.Is(err, ErrUnknownChunkMethod) ||
		!strings.Contains(err.Error(), "Unknown chunk method 'general'.") {
		t.Fatalf("general = %v; want ErrUnknownChunkMethod with the fork's message", err)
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
// (dataset_api_service.py:440-461; no golden helper): language None is
// removed; the ext envelope is checked first (a refusal leaves req as it
// is); auto_metadata_config's set fields are mapped into parser_config, and
// a config that sets none leaves it alone (create only); parser_config's ext
// is flattened; then the accepted ext values are set as floats.
func TestCreateDatasetBlockOrder(t *testing.T) {
	req := decodeForTest(t, `{"name":"a","language":null,"parser_config":{"chunk_token_num":1,"ext":{"x":2}},
		"auto_metadata_config":{"metadata":[{"key":"f"}],"built_in_metadata":null}}`)
	if refusal, err := CreateDatasetBlock(req, decodeForTest(t, `{"similarity_threshold":1}`)); refusal != "" || err != nil {
		t.Fatal(refusal, err)
	}
	if got := mustJSON(t, req); got != `{"name":"a","parser_config":{"chunk_token_num":1,"metadata":[{"key":"f"}],"x":2},"similarity_threshold":1.0}` {
		t.Fatalf("req = %s", got)
	}

	req = decodeForTest(t, `{"name":"a","auto_metadata_config":{"metadata":[{"key":"f"}]}}`)
	refusal, err := CreateDatasetBlock(req, decodeForTest(t, `{"description":"ext"}`))
	if err != nil || refusal != "'ext' may only set similarity_threshold, vector_similarity_weight; refused: description" {
		t.Fatalf("ext refusal = %q, %v", refusal, err)
	}
	if got := mustJSON(t, req); got != `{"auto_metadata_config":{"metadata":[{"key":"f"}]},"name":"a"}` {
		t.Fatalf("a refused ext changed req: %s", got)
	}

	req = decodeForTest(t, `{"name":"a","auto_metadata_config":{"metadata":null,"built_in_metadata":null}}`)
	if refusal, err := CreateDatasetBlock(req, nil); refusal != "" || err != nil {
		t.Fatal(refusal, err)
	}
	if got := mustJSON(t, req); got != `{"name":"a"}` {
		t.Fatalf("an auto_metadata_config without fields = %s; want no parser_config", got)
	}

	req = decodeForTest(t, `{"name":"a","language":"English"}`)
	if _, err := CreateDatasetBlock(req, nil); err != nil || req["language"] != "English" {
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
