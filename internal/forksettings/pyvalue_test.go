package forksettings

import (
	"encoding/json"
	"errors"
	"strings"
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
	// want "" is int()'s ValueError/TypeError, "overflow" its OverflowError.
	cases := []struct {
		v    any
		want string
	}{
		{"4096", "4096"}, {" 12\t\n", "12"}, {"\v12\f", "12"}, {"\U000000a012\U00003000", "12"}, {"\U000000857", "7"},
		{"\x1c12\x1f", ""}, {"1_000", "1000"}, {"1\U000020002", ""},
		{"+5", "5"}, {"-0", "0"}, {"007", "7"},
		{"_1", ""}, {"1_", ""}, {"1__0", ""}, {"1.5", ""}, {"", ""}, {"x", ""},
		// Unicode decimal digits (category Nd), also mixed with ASCII ones.
		{"\U0000ff11\U0000ff12", "12"}, {"\U00000661\U00000662\U00000663", "123"}, {"\U0000ff112", "12"},
		{"1_\U0000ff12", "12"}, {"\U0000ff11_\U0000ff12", "12"}, {"-\U0000ff11\U0000ff12", "-12"},
		{"\U0001d7cf\U0001d7d0", "12"}, {"\U000000b2", ""}, {"\U00002460", ""},
		// Unbounded, like Python's int.
		{"9223372036854775808", "9223372036854775808"}, {json.Number("9223372036854775808"), "9223372036854775808"},
		{json.Number("1e20"), "100000000000000000000"},
		{json.Number("2.7"), "2"}, {json.Number("-2.7"), "-2"}, {json.Number("12"), "12"}, {json.Number("1e-400"), "0"},
		// Python's json reads 1e400 as inf.
		{json.Number("1e400"), "overflow"}, {json.Number("-1e400"), "overflow"},
		{true, "1"}, {false, "0"}, {nil, ""}, {[]any{}, ""},
	}
	for _, c := range cases {
		got, err := pyInt(c.v)
		switch {
		case c.want == "overflow":
			if !errors.Is(err, ErrOverflow) {
				t.Errorf("pyInt(%#v) = %v, %v; want ErrOverflow", c.v, got, err)
			}
		case c.want == "":
			if !errors.Is(err, errPyValue) {
				t.Errorf("pyInt(%#v) = %v, %v; want errPyValue", c.v, got, err)
			}
		case err != nil || got.String() != c.want:
			t.Errorf("pyInt(%#v) = %v, %v; want %s", c.v, got, err, c.want)
		}
	}
}

func TestPyIntLiteralDigitLimit(t *testing.T) {
	// sys.get_int_max_str_digits() is 4300: digits count, leading zeros
	// included; a sign, whitespace and underscores do not.
	cases := []struct {
		s  string
		ok bool
	}{
		{strings.Repeat("1", 4300), true},
		{strings.Repeat("1_", 4299) + "1", true},
		{" " + strings.Repeat("1", 4300), true},
		{"-" + strings.Repeat("1", 4300), true},
		{strings.Repeat("1", 4301), false},
		{strings.Repeat("0", 4300) + "1", false},
		{strings.Repeat("1_", 4300) + "1", false},
	}
	for _, c := range cases {
		if _, ok := pyIntLiteral(c.s); ok != c.ok {
			t.Errorf("pyIntLiteral(%d chars) ok = %v, want %v", len(c.s), ok, c.ok)
		}
	}
}

func TestPyLowerIsStrLower(t *testing.T) {
	// str.lower: the full mapping (U+0130) and Final_Sigma, case-ignorable
	// characters skipped on both sides.
	cases := [][2]string{
		{"\U00000130", "i\U00000307"},
		{"KELV\U00000130N", "kelvi\U00000307n"},
		{"new.G\U00000130F", "new.gi\U00000307f"},
		{"\U000003a3", "\U000003c3"},
		{"A\U000003a3", "a\U000003c2"},
		{"A\U000003a3B", "a\U000003c3b"},
		{"A'\U000003a3", "a'\U000003c2"},
		{"A\U000003a3'B", "a\U000003c3'b"},
		{"a\U00000345\U000003a3", "a\U00000345\U000003c2"},
		{"1\U000003a3", "1\U000003c3"},
		{"\U000003a3\U00000391\U000003a3.", "\U000003c3\U000003b1\U000003c2."},
		{"\U0000038c\U000003a3\U0000039f\U000003a3", "\U000003cc\U000003c3\U000003bf\U000003c2"},
		{"INT8", "int8"},
	}
	for _, c := range cases {
		in, want := c[0], c[1]
		if got := pyLower(in); got != want {
			t.Errorf("pyLower(%q) = %q, want %q", in, got, want)
		}
	}
}

func TestPyStripIsStrStrip(t *testing.T) {
	cases := map[string]string{"\x1c a \x1f": "a", "\u0085a ": "a", " \t a b \n": "a b", "": ""}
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
	merged := deepMerge(base, custom)
	merged["a"].(map[string]any)["x"] = "changed"
	merged["a"].(map[string]any)["y"].([]any)[0] = "changed"
	if base["a"].(map[string]any)["x"] != json.Number("1") || custom["a"].(map[string]any)["y"].([]any)[0] != "v" {
		t.Fatalf("deepMerge shares state with its arguments: base %v custom %v", base, custom)
	}
}
