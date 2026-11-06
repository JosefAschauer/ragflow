package forksettings

import (
	"os"
	"reflect"
	"regexp"
	"slices"
	"testing"
)

// TestVisualGraphKeysChanged pins marker writer (c)'s compare: a changed
// visual_graph_* key, turning the visual graph on, or a key dropped from the
// config is a change; Python-equal values (1 and 1.0, true and 1) and an
// unrelated key are not.
func TestVisualGraphKeysChanged(t *testing.T) {
	stored := decodeForTest(t, `{"visual_graph_enabled":true,"visual_graph_align_k":8,"visual_graph_scope":"dataset","chunk_token_num":1}`)
	for _, c := range []struct {
		next string
		want []string
	}{
		{`{"visual_graph_enabled":1,"visual_graph_align_k":8.0,"visual_graph_scope":"dataset","chunk_token_num":9}`, nil},
		{`{"visual_graph_enabled":true,"visual_graph_align_k":4,"visual_graph_scope":"dataset"}`, []string{"visual_graph_align_k"}},
		{`{"visual_graph_enabled":true,"visual_graph_align_k":8}`, []string{"visual_graph_scope"}},
		{`{"visual_graph_enabled":true,"visual_graph_align_k":8,"visual_graph_scope":"dataset","visual_graph_text_vision_budget":2000}`,
			[]string{"visual_graph_text_vision_budget"}},
	} {
		if got := VisualGraphKeysChanged(stored, decodeForTest(t, c.next)); !reflect.DeepEqual(got, c.want) {
			t.Errorf("VisualGraphKeysChanged(%s) = %v, want %v", c.next, got, c.want)
		}
	}
	if got := VisualGraphKeysChanged(stored, decodeForTest(t, `{"visual_graph_enabled":true,"visual_graph_align_k":8,"visual_graph_scope":"dataset","chunk_token_num":1,"visual_graph_neighbor_k":5}`)); got != nil {
		t.Errorf("a retrieval-only key changed = %v, want nil (no rebuild)", got)
	}
	off := decodeForTest(t, `{"chunk_token_num":1}`)
	if got := VisualGraphKeysChanged(off, decodeForTest(t, `{"chunk_token_num":1,"visual_graph_enabled":true}`)); !reflect.DeepEqual(got, []string{"visual_graph_enabled"}) {
		t.Errorf("turning the visual graph on = %v, want [visual_graph_enabled]", got)
	}
}

// TestVisualGraphKeysAreTheForkParserConfigFields pins the key list to the
// visual_graph_* fields of the vendored ParserConfig.
func TestVisualGraphKeysAreTheForkParserConfigFields(t *testing.T) {
	src, err := os.ReadFile("../../vision_sidecar/vendor/api/utils/validation_utils.py")
	if err != nil {
		t.Fatal(err)
	}
	class := regexp.MustCompile(`(?s)\nclass ParserConfig\(Base\):\n(.*?)\nclass `).FindSubmatch(src)
	if class == nil {
		t.Fatal("ParserConfig not found in validation_utils.py")
	}
	var fields []string
	for _, m := range regexp.MustCompile(`(?m)^    (visual_graph_\w+):`).FindAllSubmatch(class[1], -1) {
		fields = append(fields, string(m[1]))
	}
	slices.Sort(fields)
	if !slices.Equal(fields, visualGraphParserConfigKeys) {
		t.Fatalf("ParserConfig visual_graph_* fields = %v; visualGraphParserConfigKeys = %v", fields, visualGraphParserConfigKeys)
	}
}

// TestVisualGraphRetrievalOnlyKeysAreNotBuildInputs pins the exclusion: no
// key skipped by VisualGraphKeysChanged is read by the fork's build code, and
// each one is read by retrieval.
func TestVisualGraphRetrievalOnlyKeysAreNotBuildInputs(t *testing.T) {
	build, err := os.ReadFile("../../vision_sidecar/vendor/rag/visual_graph.py")
	if err != nil {
		t.Fatal(err)
	}
	handler, err := os.ReadFile("../../vision_sidecar/vendor/rag/svr/task_executor_refactor/task_handler.py")
	if err != nil {
		t.Fatal(err)
	}
	search, err := os.ReadFile("../../vision_sidecar/vendor/rag/nlp/search.py")
	if err != nil {
		t.Fatal(err)
	}
	for key := range visualGraphRetrievalOnlyKeys {
		word := regexp.MustCompile(`\b` + key + `\b`)
		if word.Match(build) || word.Match(handler) {
			t.Errorf("%s is read by the build; it must mark the dataset due", key)
		}
		if !word.Match(search) {
			t.Errorf("%s is not read by retrieval either; drop it from the exclusion", key)
		}
		if !slices.Contains(visualGraphParserConfigKeys, key) {
			t.Errorf("%s is not a ParserConfig visual_graph_* field", key)
		}
	}
}
