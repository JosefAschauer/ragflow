package forksettings

import (
	"encoding/json"
	"testing"
)

// Python semantics the golden corpus does not reach; each expectation is
// CPython 3.13's (production's interpreter).

func TestPyEqualIsPythonEquality(t *testing.T) {
	n := func(s string) json.Number { return json.Number(s) }
	cases := []struct {
		a, b any
		want bool
	}{
		{true, n("1"), true},     // True == 1
		{true, n("1.0"), true},   // True == 1.0
		{false, n("0"), true},    // False == 0
		{n("1"), n("1.0"), true}, // 1 == 1.0
		{n("0.1"), n("0.10"), true},
		{n("9007199254740993"), n("9007199254740992.0"), false}, // exact int/float comparison
		{"1", n("1"), false},
		{nil, false, false},
		{nil, nil, true},
		{[]any{n("1")}, []any{true}, true},
		{map[string]any{"a": n("1")}, map[string]any{"a": n("1.0")}, true},
		{map[string]any{"a": nil}, map[string]any{}, false},
		{[]any{}, map[string]any{}, false},
	}
	for _, c := range cases {
		if got := pyEqual(c.a, c.b); got != c.want {
			t.Errorf("pyEqual(%#v, %#v) = %v, want %v", c.a, c.b, got, c.want)
		}
		if got := pyEqual(c.b, c.a); got != c.want {
			t.Errorf("pyEqual(%#v, %#v) = %v, want %v (symmetry)", c.b, c.a, got, c.want)
		}
	}
}

func TestTruthyIsPythonBool(t *testing.T) {
	cases := []struct {
		v    any
		want bool
	}{
		{nil, false}, {false, false}, {true, true},
		{json.Number("0"), false}, {json.Number("0.0"), false}, {json.Number("-0.0"), false},
		{json.Number("1e-300"), true}, {json.Number("-1"), true},
		{"", false}, {"0", true}, {" ", true},
		{[]any{}, false}, {[]any{nil}, true},
		{map[string]any{}, false}, {map[string]any{"a": nil}, true},
	}
	for _, c := range cases {
		if got := truthy(c.v); got != c.want {
			t.Errorf("truthy(%#v) = %v, want %v", c.v, got, c.want)
		}
	}
}

func TestPyIntIsPythonInt(t *testing.T) {
	cases := []struct {
		v    any
		want int64
		ok   bool
	}{
		{"4096", 4096, true}, {" 12\t\n", 12, true}, {"\v12\f", 12, true}, {" 12　", 12, true},
		{"\x1c12\x1f", 0, false}, {"1_000", 1000, true},
		{"+5", 5, true}, {"-0", 0, true}, {"007", 7, true},
		{"_1", 0, false}, {"1_", 0, false}, {"1__0", 0, false}, {"1.5", 0, false}, {"", 0, false}, {"x", 0, false},
		{json.Number("2.7"), 2, true}, {json.Number("-2.7"), -2, true}, {json.Number("12"), 12, true},
		{true, 1, true}, {false, 0, true}, {nil, 0, false}, {[]any{}, 0, false},
	}
	for _, c := range cases {
		got, ok := pyInt(c.v)
		if ok != c.ok || (ok && got != c.want) {
			t.Errorf("pyInt(%#v) = %d, %v; want %d, %v", c.v, got, ok, c.want, c.ok)
		}
	}
}

func TestPyStripIsStrStrip(t *testing.T) {
	cases := map[string]string{"\x1c a \x1f": "a", "\u0085a ": "a", " \t a b \n": "a b", "": ""}
	for in, want := range cases {
		if got := pyStrip(in); got != want {
			t.Errorf("pyStrip(%q) = %q, want %q", in, got, want)
		}
	}
}

func TestPathSuffixIsPurePosixPathSuffix(t *testing.T) {
	cases := map[string]string{
		"b.pdf": ".pdf", "dir/b.pdf": ".pdf", "x.tar.gz": ".gz", "a.": "", ".bashrc": "", "b": "",
		"dir.d/b": "", "a/b.pdf/": ".pdf", "a/b.pdf/.": ".pdf", "..": "", "": "",
	}
	for in, want := range cases {
		if got := pathSuffix(in); got != want {
			t.Errorf("pathSuffix(%q) = %q, want %q", in, got, want)
		}
	}
}

func TestFixedParserNameMatchesBeforeAFinalNewline(t *testing.T) {
	// re.search(r"\.(ppt|pptx|pages)$", name): `$` also matches before one
	// final newline, not before two.
	refused := func(name string) bool {
		r, err := validateChunkMethod(DocumentRow{Type: "doc", Name: name}, "naive")
		if err != nil {
			t.Fatal(err)
		}
		return r != nil
	}
	if !refused("a.pptx\n") || !refused("a.eml\n") {
		t.Fatal("a fixed-parser name with a final newline must keep its parser")
	}
	if refused("a.pptx\n\n") || refused("a.pptx.txt") {
		t.Fatal("only one final newline is matched")
	}
}

func TestDeepMergeLeavesItsArgumentsUnchanged(t *testing.T) {
	base := map[string]any{"a": map[string]any{"x": json.Number("1")}}
	custom := map[string]any{"a": map[string]any{"y": []any{"v"}}}
	merged := DeepMerge(base, custom)
	merged["a"].(map[string]any)["x"] = "changed"
	merged["a"].(map[string]any)["y"].([]any)[0] = "changed"
	if base["a"].(map[string]any)["x"] != json.Number("1") || custom["a"].(map[string]any)["y"].([]any)[0] != "v" {
		t.Fatalf("DeepMerge shares state with its arguments: base %v custom %v", base, custom)
	}
}
