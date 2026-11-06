package forksettings

import (
	"reflect"
	"testing"
)

// The stored child-chunking shapes of RC-119 (rc119_parent_child_design.md
// §2); "" marks a key the stored config lacks.
func rc119Shapes() map[string]map[string]any {
	pc := func(on bool, d string) map[string]any {
		return map[string]any{"use_parent_child": on, "children_delimiter": d}
	}
	return map[string]map[string]any{
		"ON":    {"parent_child": pc(true, "\n"), "enable_children": true, "children_delimiter": "\n", "chunk_token_num": 512},
		"OFF":   {"parent_child": pc(false, "\n"), "enable_children": false, "children_delimiter": "", "chunk_token_num": 512},
		"OFF0":  {"parent_child": pc(false, "\n"), "children_delimiter": "", "chunk_token_num": 512},
		"TCM":   {"parent_child": pc(true, "\n"), "enable_children": false, "children_delimiter": "", "chunk_token_num": 512},
		"ASTRO": {"enable_children": true, "children_delimiter": "\n", "chunk_token_num": 512},
		"OFF5":  {"parent_child": pc(false, "\n"), "enable_children": true, "children_delimiter": "", "chunk_token_num": 512},
	}
}

// chunkingKeys answers the three child-chunking keys of cfg, absent ones
// left out.
func chunkingKeys(cfg map[string]any) map[string]any {
	out := map[string]any{}
	for _, k := range childChunkingKeys {
		if v, ok := cfg[k]; ok {
			out[k] = v
		}
	}
	return out
}

func runDatasetBlock(t *testing.T, incoming, stored map[string]any) map[string]any {
	t.Helper()
	req := map[string]any{"parser_config": deepCopy(incoming)}
	if err := DatasetParserConfigBlock(req, deepCopy(stored).(map[string]any)); err != nil {
		t.Fatal(err)
	}
	return req["parser_config"].(map[string]any)
}

// TestDatasetBlockEchoLeavesChunkingKeys pins the RC-119 echo guard: the
// stored config sent back with one unrelated key changed keeps the three
// chunking keys of every stored shape (TCM stays off, ASTRO stays on) and
// still applies the other key.
func TestDatasetBlockEchoLeavesChunkingKeys(t *testing.T) {
	for name, stored := range rc119Shapes() {
		echo := deepCopy(stored).(map[string]any)
		echo["chunk_token_num"] = 256
		got := runDatasetBlock(t, echo, stored)
		if !reflect.DeepEqual(chunkingKeys(got), chunkingKeys(stored)) {
			t.Errorf("%s echo: chunking keys %#v; want the stored %#v", name, chunkingKeys(got), chunkingKeys(stored))
		}
		if got["chunk_token_num"] != 256 {
			t.Errorf("%s echo: chunk_token_num %v; want the request's 256", name, got["chunk_token_num"])
		}
	}
	astro := runDatasetBlock(t, rc119Shapes()["ASTRO"], rc119Shapes()["ASTRO"])
	if astro["children_delimiter"] != "\n" {
		t.Errorf("ASTRO echo: children_delimiter %q; want \"\\n\" (child chunking stays on)", astro["children_delimiter"])
	}
}

// TestDatasetBlockParentChildEqualToStoredOverTCM pins the design's F4 cell
// and its byte-only siblings: a parent_child-only body equal to the stored one
// is an echo, so the stored keys stay as they are (a TCM row stays off until
// the data repair; OFF0 and OFF5 gain no enable_children).
func TestDatasetBlockParentChildEqualToStoredOverTCM(t *testing.T) {
	shapes := rc119Shapes()
	for _, name := range []string{"TCM", "OFF0", "OFF5"} {
		stored := shapes[name]
		pc := deepCopy(stored["parent_child"]).(map[string]any)
		got := runDatasetBlock(t, map[string]any{"parent_child": pc}, stored)
		if !reflect.DeepEqual(chunkingKeys(got), chunkingKeys(stored)) {
			t.Errorf("%s x pc = stored: chunking keys %#v; want the stored %#v", name, chunkingKeys(got), chunkingKeys(stored))
		}
	}
}

// TestDatasetBlockOffStoresAFullParentChild pins the RC-119 off object and
// its delimiter order (request, stored object's non-empty one, "\n"): the
// recursive merge no longer keeps a stored use_parent_child true.
func TestDatasetBlockOffStoresAFullParentChild(t *testing.T) {
	shapes := rc119Shapes()
	on2 := deepCopy(shapes["ON"]).(map[string]any)
	on2["parent_child"] = map[string]any{"use_parent_child": true, "children_delimiter": "\n\n"}
	emptyDelim := deepCopy(shapes["ON"]).(map[string]any)
	emptyDelim["parent_child"] = map[string]any{"use_parent_child": true, "children_delimiter": ""}
	nonObject := deepCopy(shapes["ON"]).(map[string]any)
	nonObject["parent_child"] = "\n\n"
	pageOff := map[string]any{"enable_children": false, "children_delimiter": "\n"}
	sdkOff := map[string]any{"parent_child": map[string]any{"use_parent_child": false}}
	cases := []struct {
		name     string
		incoming map[string]any
		stored   map[string]any
		delim    string
	}{
		{"ON x page-off", pageOff, shapes["ON"], "\n"},
		{"ON (stored delimiter \\n\\n) x SDK off", sdkOff, on2, "\n\n"},
		{"ASTRO x page-off (fallback)", pageOff, shapes["ASTRO"], "\n"},
		{"TCM x page-off", pageOff, shapes["TCM"], "\n"},
		{"TCM x SDK off", sdkOff, shapes["TCM"], "\n"},
		{"ASTRO x SDK off (fallback)", sdkOff, shapes["ASTRO"], "\n"},
		{"request delimiter |", map[string]any{"parent_child": map[string]any{"use_parent_child": false, "children_delimiter": "|"}}, on2, "|"},
		{"stored empty delimiter (fallback)", sdkOff, emptyDelim, "\n"},
		{"stored non-object parent_child (fallback)", sdkOff, nonObject, "\n"},
	}
	for _, c := range cases {
		got := runDatasetBlock(t, c.incoming, c.stored)
		want := map[string]any{"parent_child": map[string]any{"use_parent_child": false, "children_delimiter": c.delim},
			"enable_children": false, "children_delimiter": ""}
		if !reflect.DeepEqual(chunkingKeys(got), want) {
			t.Errorf("%s: chunking keys %#v; want %#v", c.name, chunkingKeys(got), want)
		}
	}
}

// TestDatasetBlockPageOnAndOffUnchanged pins the settings page's bodies over
// every stored shape: on is on with its delimiter, off clears
// children_delimiter and enable_children (the runtime result as before
// RC-119).
func TestDatasetBlockPageOnAndOffUnchanged(t *testing.T) {
	for name, stored := range rc119Shapes() {
		on := runDatasetBlock(t, map[string]any{"enable_children": true, "children_delimiter": "##",
			"parent_child": map[string]any{"use_parent_child": true, "children_delimiter": "##"}}, stored)
		wantOn := map[string]any{"parent_child": map[string]any{"use_parent_child": true, "children_delimiter": "##"},
			"enable_children": true, "children_delimiter": "##"}
		if !reflect.DeepEqual(chunkingKeys(on), wantOn) {
			t.Errorf("%s x page-on: %#v; want %#v", name, chunkingKeys(on), wantOn)
		}
		off := runDatasetBlock(t, map[string]any{"enable_children": false, "children_delimiter": "\n"}, stored)
		if off["children_delimiter"] != "" || off["enable_children"] != false {
			t.Errorf("%s x page-off: %#v; want children_delimiter \"\" and enable_children false", name, chunkingKeys(off))
		}
	}
}
