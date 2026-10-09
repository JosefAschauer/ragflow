package forksettings

import (
	"testing"
)

// Port branches the golden corpus does not reach (mutation-test survivors).

func TestEmptyParentChildSetsNoChildrenDelimiter(t *testing.T) {
	// get_parser_config: `elif pc:` — an empty parent_child (here on a method
	// without defaults, so nothing fills it) leaves children_delimiter unset.
	got, err := GetParserConfig("tag", map[string]any{"parent_child": map[string]any{}}, ProductionEnv())
	if err != nil {
		t.Fatal(err)
	}
	if v, ok := got["children_delimiter"]; ok {
		t.Fatalf("children_delimiter = %#v, want unset", v)
	}
}

func TestPropagationWithoutPreviousWritesNullValues(t *testing.T) {
	// previous_parser_config None: every present vision key is wanted, also a
	// null one, which then overwrites a document's value. With a previous {}
	// a null key compares equal ({}.get(k) is None) and is not wanted.
	config := map[string]any{"vision_retrieval_id": nil}
	docs := []ListedDocument{{ID: "d1", ParserConfig: map[string]any{"vision_retrieval_id": "m@i@P"}}}
	run := func(previous map[string]any, hasPrevious bool) (written map[string]map[string]any) {
		written = map[string]map[string]any{}
		err := PropagateVisionSettings(config, previous, hasPrevious,
			func() ([]ListedDocument, error) { return docs, nil },
			func(id string, changed map[string]any) error { written[id] = changed; return nil })
		if err != nil {
			t.Fatal(err)
		}
		return written
	}
	if got := run(nil, false); len(got) != 1 || !pyEqual(got["d1"], map[string]any{"vision_retrieval_id": nil}) {
		t.Fatalf("previous None: wrote %v, want d1 {vision_retrieval_id: null}", got)
	}
	if got := run(map[string]any{}, true); len(got) != 0 {
		t.Fatalf("previous {}: wrote %v, want nothing", got)
	}
}
